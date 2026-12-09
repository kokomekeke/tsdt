"""The terminal window of the commander."""

import collections
import datetime
import re
import threading
from pathlib import Path
from dataclasses import dataclass

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.content import Content
from textual.css.query import NoMatches
from textual.scrollbar import ScrollBar, ScrollBarRender
from textual.containers import Horizontal, Vertical
from textual.widgets import (
    Button, Checkbox, DataTable, Footer, Header, Input, RichLog, Select, Static
)

import messages
from messages import MessageError
from mqtt import MqttConnection
from picker import FilePicker, path_from_file_url
import sweep
import ublox
from sweepscreen import SweepScreen
from ublox import UBXDecoder

LOG_FILE = "scgcommander.log"
LOG_PAYLOAD_LIMIT = 256
TICK_S = 0.25

SEVERITY_STYLE = {
    "error": "red", "warning": "yellow", "info": "",
    "debug": "dim", "trace": "dim"
}
TEST_STATUS_STYLE = {"TEST_RUNNING": "bold", "TEST_FAILED": "red"}

FIELD_PLACEHOLDER = {
    "scenario_url": "scenario_url, file:///path/tsd.json",
    "start_time": "start_time, 2026-09-02T14:30:00+02:00 or +90s, +5m, +1h",
    "test_id": "test_id",
}


class AsciiScrollBarRender(ScrollBarRender):
    """Render scrollbar thumbs as spaces."""
    VERTICAL_BARS = [" "] * 8
    HORIZONTAL_BARS = [" "] * 8


ScrollBar.renderer = AsciiScrollBarRender


class ReflowLog(RichLog):
    """Keep entries and redraw them when the widget width changes."""

    def __init__(self, max_lines, **kwargs):
        super().__init__(max_lines=max_lines, **kwargs)
        self.entries = collections.deque(maxlen=max_lines)
        self.written_width = None

    def add(self, line):
        self.entries.append(line)
        self.write(line)

    def clear_entries(self):
        self.entries.clear()
        self.clear()

    def on_resize(self, event):
        if event.size.width == self.written_width:
            return
        self.written_width = event.size.width
        self.clear()
        for line in self.entries:
            self.write(line)


class TsdInput(Input):
    """Scenario URL input with Ctrl+O file picker."""
    BINDINGS = [("ctrl+o", "pick_tsd", "pick tsd")]

    def action_pick_tsd(self):
        self.app.pick_tsd()


@dataclass
class TrackedTest:
    test_id: str
    start: datetime.datetime | None = None
    status: str | None = None
    status_timestamp: str = ""
    start_sent: bool = False


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _local_clock(t):
    return t.astimezone().strftime("%H:%M:%S")


def _local_date_clock(t):
    return t.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _duration(seconds):
    seconds = int(abs(seconds))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h:02}:{m:02}:{s:02}"


def _server_time(text):
    """Server timestamps are ISO-8601 UTC; other values are displayed as-is."""
    try:
        t = datetime.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    if t.tzinfo is None:
        return None
    return t


class CommanderApp(App):
    CSS_PATH = "app.tcss"
    TITLE = "scgcommander"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        ("ctrl+q", "quit", "quit"),
        ("ctrl+s", "send", "send command"),
        ("ctrl+l", "clear_log", "clear log"),
        ("ctrl+r", "sweep", "sweep"),
        ("ctrl+x", "sweep_cancel", "stop sweep"),
    ]

    def __init__(self, config):
        super().__init__()
        self.config = config
        self.tests = {}
        self.signal = None
        self.signal_received = None
        self.connected = False
        self.log_file = None
        self.thread_id = None
        self.pick_dir = None
        self.ubx_decoder = None
        self.ublox_raw_logging = False
        self.ublox_ubx = False
        self.ublox_thread = None
        self.ublox_stop = threading.Event()
        self.ublox_row_id = 0
        self.ublox_row_ids = collections.deque()
        # the test id whose raw log is open now, so a republished TEST_RUNNING does
        # not rotate the same test's capture twice
        self.ublox_logged_test = None
        # a running sweep: the runs still to send, the scenario duration (for the setup
        # start_time budget), the extra pause before the next run, and the id of the run we
        # are waiting on. sweep_started tracks whether we have already sent that run's
        # TEST_START (which we do once it reports TEST_READY, not before).
        self.sweep_queue = collections.deque()
        self.sweep_duration_s = 0.0
        self.sweep_lead_factor = sweep.PREP_LEAD_FACTOR
        self.sweep_delay = datetime.timedelta()
        self.sweep_active_id = None
        self.sweep_started = False
        self.mqtt = MqttConnection(
            config,
            on_message=lambda *a: self._on_app_thread(self._message, *a),
            on_state=lambda *a: self._on_app_thread(self._connection_state, *a),
            on_publish=self._file_log_publish,
        )

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True, icon="*")

        with Horizontal(id="top"):
            with Vertical(id="status"):
                signal = Static(id="signal")
                signal.border_title = "signal status"
                yield signal

                table = DataTable(id="tests", cursor_type="none")
                table.border_title = "tests"
                yield table

                with Vertical(id="ublox"):
                    with Horizontal(id="ublox-port"):
                        port = Input(
                            placeholder="/dev/ttyACM0",
                            value="/dev/ttyACM0",
                            id="serial-port",
                            compact=True,
                        )
                        port.border_title = "serial port"
                        yield port
                        yield Button("connect", id="ublox-connect", compact=True)
                        yield Button("disconnect", id="ublox-disconnect", compact=True)
                    with Horizontal(id="ublox-opts"):
                        yield Checkbox("save to file", value=False, id="ublox-save")
                        yield Checkbox("enable UBX", value=False, id="ublox-ubx")

                    sentences = DataTable(id="sentences", cursor_type="none")
                    sentences.border_title = "u-blox sentences"
                    yield sentences

            log = ReflowLog(
                5000, id="log", wrap=True, min_width=1,
                markup=False, highlight=False
            )
            log.border_title = "log"
            yield log

        with Vertical(id="editor") as editor:
            editor.border_title = "command"
            with Horizontal(id="editor-row"):
                yield Select(
                    [(c, c) for c in messages.COMMANDS],
                    value="TEST_SETUP",
                    allow_blank=False,
                    compact=True,
                    id="command",
                )
                for field in ("scenario_url", "start_time", "test_id"):
                    kind = TsdInput if field == "scenario_url" else Input
                    yield kind(
                        placeholder=FIELD_PLACEHOLDER[field],
                        id=f"field-{field}",
                        classes="field",
                        compact=True,
                    )
                yield Button("sweep", id="sweep-open", compact=True)
                yield Button("stop sweep", id="sweep-stop", compact=True)
                yield Button("send", id="send", compact=True)
            yield Static(id="preview")

        yield Footer()

    def on_mount(self):
        self.thread_id = threading.get_ident()
        try:
            self.log_file = open(LOG_FILE, "w", encoding="utf-8")
        except OSError as e:
            self.log_line(
                f"could not open {LOG_FILE}, logging to the window only: {e}",
                "yellow",
            )

        table = self.query_one("#tests", DataTable)
        table.add_column("test id", key="id")
        table.add_column("status", key="status")
        table.add_column("start", key="start")
        table.add_column("countdown", key="countdown")
        table.add_column("start sent", key="start_sent")
        table.add_column("status time", key="status_time")

        table = self.query_one("#sentences", DataTable)
        table.add_column("timestamp", key="timestamp")
        table.add_column("sentence", key="sentence")

        c = self.config
        self.log_line(f"command topic: {c.command_topic}")
        self.log_line(f"signal log topic: {c.signal_log_topic}")
        self.log_line(f"test log topic: {c.test_log_topic}")
        self.log_line(f"error log topic: {c.error_log_topic}")

        for arrow, text in ((".down-arrow", "v"), (".up-arrow", "^")):
            self.query_one(f"#command {arrow}", Static).update(text)

        self._show_fields()
        self._update_signal()
        self.set_interval(TICK_S, self._tick)
        self.mqtt.start()

    def on_unmount(self):
        self.ublox_stop.set()
        if self.ubx_decoder is not None:
            try:
                self.ubx_decoder.close()
            except Exception:
                pass
        if self.ublox_thread is not None:
            self.ublox_thread.join(timeout=1.0)
        self.mqtt.stop()
        if self.log_file is not None:
            self.log_file.close()
            self.log_file = None

    # Threads and logging

    def _on_app_thread(self, fn, *args):
        """Run fn on the app thread; drop calls made while the app is closing."""
        if threading.get_ident() == self.thread_id:
            fn(*args)
            return
        try:
            self.call_from_thread(fn, *args)
        except RuntimeError:
            pass

    def log_line(self, text, style=""):
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        line = Text(f"{stamp} ", style="dim")
        line.append(text, style=style)
        self.query_one("#log", ReflowLog).add(line)
        self._file_log(text)

    def _file_log(self, text):
        if self.log_file is None:
            return
        stamp = datetime.datetime.now().isoformat(timespec="milliseconds")
        self.log_file.write(f"{stamp} {text}\n")
        self.log_file.flush()

    def _file_log_mqtt(self, direction, topic, payload, qos, retain):
        shown = payload if len(payload) <= LOG_PAYLOAD_LIMIT else "[hidden]"
        self._file_log(
            f"mqtt {direction} [{topic}] qos {qos} retain {int(retain)} "
            f"({len(payload)} bytes): {shown}"
        )

    def _file_log_publish(self, topic, payload, qos):
        self._on_app_thread(self._file_log_mqtt, "out", topic, payload, qos, False)

    # MQTT

    def _connection_state(self, connected, text):
        self.connected = connected
        self.sub_title = text
        self.log_line(text, "" if connected else "yellow")

    def _message(self, topic, payload, qos, retain):
        text = payload.decode("utf-8", errors="replace")
        self._file_log_mqtt("in", topic, text, qos, retain)

        kinds = []
        if topic == self.config.test_log_topic:
            kinds.append((messages.parse_test_status, self._test_status))
        if topic == self.config.signal_log_topic:
            kinds.append((messages.parse_signal_status, self._signal_status))
        if topic == self.config.error_log_topic:
            kinds.append((messages.parse_session_log, self._session_log))

        errors = []
        for parse, handle in kinds:
            try:
                msg = parse(text)
            except MessageError as e:
                errors.append(str(e))
                continue
            handle(msg)
            return
        self.log_line(
            f"unreadable message on {topic}: {'; '.join(errors)}: {text}",
            "yellow",
        )

    def _test_status(self, msg):
        test = self.tests.get(msg.test_id)
        if test is None:
            test = self._add_test(msg.test_id)
        test.status = msg.test_status
        test.status_timestamp = msg.timestamp
        self._update_test_row(test)
        self.log_line(
            f"test {msg.test_id}: {msg.test_status}",
            TEST_STATUS_STYLE.get(msg.test_status, ""),
        )
        # A sweep run is started by a TEST_START, but only once the server has prepared it
        # and reports TEST_READY; sending it earlier makes the server reject it because it
        # "cannot be prepared in time".
        if msg.test_status == "TEST_READY":
            self._sweep_start_ready(msg.test_id)
        # A test starts playing at TEST_RUNNING; rotate the raw capture so each run's
        # received bytes go to their own file, named after the test.
        if msg.test_status == "TEST_RUNNING":
            self._rotate_ublox_for_test(msg.test_id)
        # A sweep sends the next run only once the current one is done, so the runs play
        # strictly in turn.
        if msg.test_status in ("TEST_COMPLETED", "TEST_FAILED"):
            self._sweep_advance(msg.test_id)

    def _signal_status(self, msg):
        changed = self.signal is None or self.signal.type != msg.type
        self.signal = msg
        self.signal_received = _now()
        self._update_signal()
        if changed:
            self.log_line(f"signal: {msg.type}")

    def _session_log(self, msg):
        where = (
            msg.subsystem if msg.session_id is None
            else f"{msg.subsystem} test {msg.session_id}"
        )
        self.log_line(
            f"[{msg.severity}] {where}: {msg.message}",
            SEVERITY_STYLE.get(msg.severity, ""),
        )
        # A setup the server refuses (e.g. the start_time lead is too short) is reported
        # only as an error on the log topic, with no TEST_FAILED, so the sweep would wait
        # forever for a TEST_READY that never comes. The refused run never gets a status, so
        # catch its error here and stop the sweep with the reason the server gave.
        if (
            msg.severity == "error"
            and self.sweep_active_id is not None
            and msg.session_id == self.sweep_active_id
            and not self.sweep_started
        ):
            test = self.tests.get(self.sweep_active_id)
            if test is None or test.status is None:
                self.log_line(
                    f"sweep stopped: the server refused run {self.sweep_active_id} "
                    f"(setup lead too short?): {msg.message}",
                    "red",
                )
                self._sweep_reset()

    # Signal panel

    def _update_signal(self):
        widget = self.query_one("#signal", Static)
        if self.signal is None:
            widget.update(Text("no status received yet", style="dim"))
            return

        age_s = (_now() - self.signal_received).total_seconds()
        stale = age_s > 2 * self.config.status_update_period_s
        t = Text()
        t.append(self.signal.type, style="bold")
        sent = _server_time(self.signal.timestamp)
        t.append(
            f"\nsent {_local_date_clock(sent) if sent else self.signal.timestamp}",
            style="dim",
        )
        t.append(
            f"\nreceived {int(age_s)} s ago",
            style="yellow" if stale else "dim",
        )
        if stale:
            t.append("  stale", style="yellow")
        widget.update(t)

    # Test panel

    def _add_test(self, test_id):
        test = TrackedTest(test_id)
        self.tests[test_id] = test
        table = self.query_one("#tests", DataTable)
        table.add_row(*self._test_cells(test), key=test_id)
        return test

    def _test_cells(self, test):
        status = Text(
            test.status or "-", style=TEST_STATUS_STYLE.get(test.status, "")
        )
        start = _local_date_clock(test.start) if test.start else "-"
        stamp = _server_time(test.status_timestamp)
        status_time = _local_clock(stamp) if stamp else test.status_timestamp
        return (
            test.test_id, status, start, self._countdown(test),
            "yes" if test.start_sent else "no", status_time,
        )

    def _countdown(self, test):
        if test.start is None or test.status in messages.FINAL_TEST_STATUSES:
            return Text("-", style="dim")
        left_s = (test.start - _now()).total_seconds()
        if left_s >= 0:
            style = "yellow" if left_s < 60 and not test.start_sent else ""
            return Text(f"T-{_duration(left_s)}", style=style)
        return Text(f"T+{_duration(left_s)}", style="yellow")

    def _update_test_row(self, test):
        table = self.query_one("#tests", DataTable)
        keys = ("id", "status", "start", "countdown", "start_sent", "status_time")
        for key, value in zip(keys, self._test_cells(test)):
            table.update_cell(test.test_id, key, value)

    def _tick(self):
        # The main panels live on the base screen; a modal (the sweep dialog or the file
        # picker) on top of them, or a teardown in progress, makes them unqueryable. The
        # tick only refreshes those panels, so skip it rather than crash the timer.
        if len(self.screen_stack) > 1:
            return
        try:
            table = self.query_one("#tests", DataTable)
        except NoMatches:
            return
        for test in self.tests.values():
            table.update_cell(test.test_id, "countdown", self._countdown(test))
        self._update_signal()
        self._fit_status_column()

    def _fit_status_column(self):
        table = self.query_one("#tests", DataTable)
        width = table.virtual_size.width + 1 + table.styles.scrollbar_size_vertical
        status = self.query_one("#status")
        if status.styles.width is None or status.styles.width.value != width:
            status.styles.width = width

    # Command editor

    def _command(self):
        return self.query_one("#command", Select).value

    def _ublox_log_paths(self, label=None):
        """Fresh capture path(s) that never overwrite an earlier one.

        The file name carries the test id when one is given (an idle capture otherwise). In
        UBX mode the capture is split into three folders, nmea/ ubx/ combined/; otherwise a
        single combined file goes directly in ublox_logs/. Returns a {stream: path} mapping.
        """
        base = Path(__file__).resolve().parent / "ublox_logs"
        date_part = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        safe = "idle" if not label else re.sub(r"[^A-Za-z0-9._-]+", "_", str(label))
        if self.ublox_ubx:
            dirs = {"nmea": base / "nmea", "ubx": base / "ubx", "combined": base / "combined"}
        else:
            dirs = {"combined": base}
        index = 0
        while True:
            suffix = "" if index == 0 else f"_{index:03d}"
            candidates = {
                name: d / f"{date_part}_{safe}{suffix}.bin" for name, d in dirs.items()
            }
            if not any(p.exists() for p in candidates.values()):
                return candidates
            index += 1

    def _enable_ubx(self, decoder):
        """Turn on the UBX messages on the receiver; log the outcome, never raise."""
        try:
            n = decoder.enable_messages()
            self.log_line(f"u-blox: enabled {n} UBX message types (RAM)")
        except Exception as e:
            self.log_line(f"u-blox: could not enable UBX messages: {e}", "yellow")

    def _enable_ubx_extras(self, decoder):
        """Enable MON-HW/MON-RF/SEC-SIG for the receiver's protocol version; never raise.

        The set is chosen from the version reported by MON-VER (polled on connect). If no
        version arrived, all three are tried and the receiver NAKs the unsupported ones.
        """
        if decoder is not self.ubx_decoder:
            return  # disconnected or reconnected since this was scheduled
        try:
            version = decoder.protocol_version
            messages = ublox.version_messages(version)
            n = decoder.enable_messages(messages)
            names = ", ".join(ublox.message_label(c, m) for c, m in messages)
            vtext = (
                f"protocol {sweep.format_number(version)}"
                if version is not None else "version unknown, trying all"
            )
            self.log_line(f"u-blox: enabled {n} status message(s) for {vtext}: {names}")
        except Exception as e:
            self.log_line(f"u-blox: could not enable status messages: {e}", "yellow")

    def _rotate_ublox_for_test(self, test_id):
        """Open a fresh raw capture for a test that has just started running.

        Driven by the TEST_RUNNING status rather than by sending a command, so a sweep
        that sends every setup up front still rotates once per run, at the moment the run
        actually starts. The bytes of the capture being closed are logged, which confirms
        the previous run's raw data (including UBX/CFG frames) reached the file.
        """
        decoder = self.ubx_decoder
        if not self.ublox_raw_logging or decoder is None:
            return
        if self.ublox_logged_test == test_id:
            return
        paths = self._ublox_log_paths(test_id)
        try:
            old = decoder.restart_raw_logging(paths)
        except Exception as e:
            self.log_line(f"u-blox log rotation failed for {test_id}: {e}", "red")
            return
        self.ublox_logged_test = test_id
        # Re-send the UBX enables at the start of each run, in case the receiver dropped them.
        if self.ublox_ubx:
            self._enable_ubx(decoder)
            self._enable_ubx_extras(decoder)
        prev = (old or {}).get("combined", 0)
        where = paths["combined"].parent.parent if self.ublox_ubx else paths["combined"]
        self.log_line(
            f"u-blox raw log for test {test_id}: {where} "
            f"(previous capture {prev} bytes)"
        )

    @on(Button.Pressed, "#ublox-connect")
    def connect_ublox(self):
        """Open the serial port, optionally start raw logging, then start the reader."""
        port = self.query_one("#serial-port", Input).value.strip()
        save_to_file = self.query_one("#ublox-save", Checkbox).value
        ubx_mode = self.query_one("#ublox-ubx", Checkbox).value

        if not port:
            self.log_line("u-blox: serial port is empty", "yellow")
            return
        if self.ublox_thread is not None and self.ublox_thread.is_alive():
            self.log_line("u-blox: already connected or still disconnecting", "yellow")
            return

        try:
            decoder = UBXDecoder(port)
        except Exception as e:
            self.log_line(f"u-blox connection failed: {e}", "red")
            return

        self.ubx_decoder = decoder
        self.ublox_raw_logging = save_to_file
        self.ublox_ubx = ubx_mode
        self.ublox_logged_test = None
        self.ublox_stop.clear()

        # Open the first capture before starting the reader thread, so no
        # serial bytes received after Connect can be missed by the raw logger.
        if save_to_file:
            try:
                paths = self._ublox_log_paths()
                decoder.start_raw_logging(paths)
                started = paths["combined"].parent.parent if ubx_mode else paths["combined"]
                self.log_line(f"u-blox raw logging started: {started}")
            except Exception as e:
                self.ublox_raw_logging = False
                self.ubx_decoder = None
                try:
                    decoder.close()
                    decoder.close_raw_log()
                except Exception:
                    pass
                self.log_line(f"u-blox raw logging failed: {e}", "red")
                return

        self.ublox_thread = threading.Thread(
            target=self._ublox_reader,
            args=(decoder,),
            daemon=True,
            name="ublox-reader",
        )
        self.ublox_thread.start()
        self.log_line(f"u-blox reader started on {port}")
        if save_to_file:
            self.log_line("u-blox raw binary logging enabled")
        if ubx_mode:
            self._enable_ubx(decoder)
            # Ask for the protocol version, then enable the version-appropriate status
            # messages once the reply has had time to arrive.
            decoder.poll_version()
            self.set_timer(1.5, lambda: self._enable_ubx_extras(decoder))

    @on(Button.Pressed, "#ublox-disconnect")
    def disconnect_ublox(self):
        """Stop the reader; its finally block closes the active raw log."""
        decoder = self.ubx_decoder
        if decoder is None:
            self.log_line("u-blox: not connected", "yellow")
            return
        self.ublox_stop.set()
        try:
            decoder.close()
        except Exception as e:
            self.log_line(f"u-blox close error: {e}", "yellow")
        self.log_line("u-blox disconnect requested")

    def _ublox_reader(self, decoder):
        """Read decoded messages away from the Textual UI thread."""
        try:
            while not self.ublox_stop.is_set():
                sentence = decoder.get(timeout=0.2)
                if sentence is None:
                    continue
                self._on_app_thread(self._display_sentence, sentence)
        except Exception as e:
            if not self.ublox_stop.is_set():
                self._on_app_thread(
                    self.log_line, f"u-blox read error: {e}", "red"
                )
        finally:
            try:
                decoder.close()
            except Exception:
                pass
            closed_bytes = None
            try:
                closed_bytes = decoder.close_raw_log()
            except Exception:
                pass
            self._on_app_thread(self._ublox_disconnected, decoder, closed_bytes)

    def _display_sentence(self, sentence):
        """Append a sentence and retain only the newest 100 rows."""
        text = str(sentence)
        # Keep a text-log trail of UBX frames, which include the CFG messages, so the log
        # file records them alongside the raw .bin capture. NMEA stays in the table only, and
        # the bulky RXM raw-measurement frames are left to the .bin, to keep the text log
        # readable.
        if text.startswith("UBX") and not text.startswith("UBX RXM"):
            self._file_log(f"u-blox {text}")
        try:
            table = self.query_one("#sentences", DataTable)
        except NoMatches:
            # a modal is on top of the main screen; the frame is already logged above
            return
        # The .bin capture and the file log are the real record. A display problem must
        # never propagate: it runs on the app thread (via call_from_thread) and would crash
        # the whole app, stopping the capture and the per-test rotation, as a markup-looking
        # raw frame once did for a full evening of runs.
        try:
            self.ublox_row_id += 1
            row_id = str(self.ublox_row_id)
            timestamp = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
            # Pass Text, not str: a raw chunk (binary bytes mis-framed from a stray '$') can
            # contain unbalanced [..], which the DataTable would parse as Rich markup and
            # crash on. Text renders the characters literally; unprintable bytes become dots.
            cell = Text("".join(ch if ch.isprintable() or ch == " " else "." for ch in text[:200]))
            table.add_row(Text(timestamp), cell, key=row_id)
            self.ublox_row_ids.append(row_id)
            if len(self.ublox_row_ids) > 100:
                table.remove_row(self.ublox_row_ids.popleft())
        except Exception as e:
            self._file_log(f"u-blox: could not display a sentence ({type(e).__name__}: {e})")

    def _ublox_disconnected(self, decoder, closed_bytes=None):
        """Clear the active decoder only if this is still the current connection."""
        if self.ubx_decoder is decoder:
            self.ubx_decoder = None
            self.ublox_raw_logging = False
            self.ublox_ubx = False
            self.ublox_logged_test = None
        if closed_bytes:
            summary = ", ".join(f"{name} {n}" for name, n in closed_bytes.items())
            self.log_line(f"u-blox raw log closed ({summary} bytes)")
        self.log_line("u-blox reader stopped", "yellow")

    @on(Select.Changed, "#command")
    def _show_fields(self):
        fields = messages.COMMANDS[self._command()]
        for widget in self.query(".field"):
            widget.display = widget.id.removeprefix("field-") in fields
        self._update_preview()

    @on(Input.Changed, ".field")
    def _update_preview(self):
        widget = self.query_one("#preview", Static)
        try:
            command, extras = self._build_command()
        except MessageError as e:
            widget.update(Text(str(e), style="yellow"))
            return
        widget.update(Text(messages.command_payload(command, extras), style="dim"))

    def _build_command(self):
        """Read the editor; resolve relative start time at call time."""
        command = self._command()
        extras = {}
        for field in messages.COMMANDS[command]:
            value = self.query_one(f"#field-{field}", Input).value.strip()
            if not value:
                raise MessageError(f"{field} is empty")
            if field == "start_time":
                value = messages.format_start_time(messages.parse_start_time(value))
            extras[field] = value
        return command, extras

    @on(Input.Submitted, ".field")
    @on(Button.Pressed, "#send")
    def action_send(self):
        try:
            command, extras = self._build_command()
        except MessageError as e:
            self.log_line(f"not sent: {e}", "yellow")
            return
        if not self._send(command, extras):
            return
        if command == "TEST_SETUP":
            self._track_setup(extras)
        elif command == "TEST_START":
            test = self.tests.get(extras["test_id"])
            if test is not None:
                test.start_sent = True
                self._update_test_row(test)

    @on(Button.Pressed, "#sweep-open")
    def _open_sweep(self):
        self.action_sweep()

    def action_sweep(self):
        """Open the sweep dialog, prefilled with the scenario in the editor."""
        url = self.query_one("#field-scenario_url", Input).value.strip()
        self.push_screen(SweepScreen(url), self._sweep_scheduled)

    @on(Button.Pressed, "#sweep-stop")
    def action_sweep_cancel(self):
        """Stop a running sweep: cancel the active run and drop the queued ones."""
        active = self.sweep_active_id
        remaining = len(self.sweep_queue)
        if active is None and remaining == 0:
            self.log_line("no sweep running", "yellow")
            return
        if active is not None and self.connected:
            self._send("TEST_CANCEL", {"test_id": active})
        self._sweep_reset()
        note = f"cancelled {active}, " if active is not None else ""
        self.log_line(f"sweep cancelled: {note}dropped {remaining} queued run(s)", "yellow")

    def _sweep_scheduled(self, plan):
        """Start a sweep: set up the first run now, the rest as each one finishes.

        Each run is a TEST_SETUP; its TEST_START is sent only once the server reports the
        run TEST_READY. The next run is only set up once the current one reaches a final
        status, so the runs play strictly one after another.
        """
        if plan is None or not plan.runs:
            return
        if not self.connected:
            self.log_line(
                f"sweep not sent, no connection: {len(plan.runs)} runs prepared on disk",
                "yellow",
            )
            return
        if self.sweep_active_id is not None or self.sweep_queue:
            self.log_line(
                "a sweep is already running; cancel its tests before starting another",
                "yellow",
            )
            return
        self.sweep_queue = collections.deque(plan.runs)
        self.sweep_duration_s = plan.duration_s
        self.sweep_lead_factor = plan.lead_factor
        self.sweep_delay = datetime.timedelta(minutes=plan.delay_minutes)
        self.sweep_active_id = None
        self.sweep_started = False
        self.log_line(
            f"sweep started: {len(plan.runs)} runs, one after another "
            f"({plan.runs[0].test_id} .. {plan.runs[-1].test_id})"
        )
        self._sweep_send_next()

    def _sweep_send_next(self):
        """Send TEST_SETUP for the next queued run; its TEST_START waits for TEST_READY.

        The start_time is set far enough ahead (a multiple of the scenario duration) that
        the server can finish preparing the run, or it would reject it as unpreparable.
        """
        if not self.sweep_queue:
            return
        run = self.sweep_queue.popleft()
        start_time = sweep.setup_start_time(
            self.sweep_duration_s, _now(), self.sweep_lead_factor
        )
        extras = {
            "scenario_url": run.scenario_url,
            "start_time": messages.format_start_time(start_time),
            "test_id": run.test_id,
        }
        if not self._send("TEST_SETUP", extras):
            self.log_line("sweep stopped: could not send TEST_SETUP (no connection)", "yellow")
            self._sweep_reset()
            return
        self._track_setup(extras)
        self.sweep_active_id = run.test_id
        self.sweep_started = False
        plays_at = start_time.astimezone().strftime("%H:%M:%S")
        self.log_line(
            f"sweep run {run.test_id} ({sweep.combo_label(run.combo)}): "
            f"setup sent, plays at ~{plays_at}, {len(self.sweep_queue)} run(s) left"
        )

    def _sweep_start_ready(self, ready_id):
        """The active sweep run is prepared (TEST_READY): send its TEST_START once."""
        if ready_id != self.sweep_active_id or self.sweep_started:
            return
        if not self._send("TEST_START", {"test_id": ready_id}):
            self.log_line("sweep stopped: could not send TEST_START (no connection)", "yellow")
            self._sweep_reset()
            return
        self.sweep_started = True
        test = self.tests.get(ready_id)
        if test is not None:
            test.start_sent = True
            self._update_test_row(test)
        self.log_line(f"sweep run {ready_id}: ready, start sent")

    def _sweep_advance(self, finished_id):
        """A sweep run finished; set up the next one, or report the sweep is done."""
        if finished_id != self.sweep_active_id:
            return
        self.sweep_active_id = None
        self.sweep_started = False
        if not self.sweep_queue:
            self.log_line("sweep finished: all runs played")
            return
        delay_s = self.sweep_delay.total_seconds()
        if delay_s > 0:
            self.log_line(f"next sweep run in {sweep.format_number(delay_s)} s")
            self.set_timer(delay_s, self._sweep_send_next)
        else:
            self._sweep_send_next()

    def _sweep_reset(self):
        self.sweep_queue.clear()
        self.sweep_active_id = None
        self.sweep_started = False

    def _track_setup(self, extras):
        """Track a new setup unless the server already holds an active test."""
        test_id = extras["test_id"]
        start = messages.parse_start_time(extras["start_time"])
        test = self.tests.get(test_id)
        if test is None:
            test = self._add_test(test_id)
        elif test.status is not None and test.status not in (
            "TEST_COMPLETED", "TEST_FAILED"
        ):
            self.log_line(
                f"test {test_id} is already known, the server will ignore this setup",
                "yellow",
            )
            return
        test.start = start
        test.status = None
        test.status_timestamp = ""
        test.start_sent = False
        self._update_test_row(test)

    def _send(self, command, extras):
        payload = messages.command_payload(command, extras)
        if not self.mqtt.publish(payload):
            self.log_line(f"not sent, no connection: {payload}", "yellow")
            return False
        self.log_line(f"sent: {payload}")
        return True

    def action_clear_log(self):
        self.query_one("#log", ReflowLog).clear_entries()

    def format_title(self, title, sub_title):
        if not sub_title:
            return Content(title)
        return Content.assemble(
            Content(title), (" - ", "dim"), Content(sub_title).stylize("dim")
        )

    # TSD picker

    def pick_tsd(self):
        start = self.pick_dir
        current = path_from_file_url(
            self.query_one("#field-scenario_url", Input).value
        )
        if current is not None and current.parent.is_dir():
            start = current.parent
        if start is None or not start.is_dir():
            start = Path.cwd()
        self.push_screen(
            FilePicker(start.resolve(), "pick a tsd"), self._tsd_picked
        )

    def _tsd_picked(self, path):
        if path is None:
            return
        path = Path(path).resolve()
        if path.drive.startswith("\\\\"):
            self.log_line(
                f"a network path cannot be sent as a file url: {path}", "yellow"
            )
            return
        self.pick_dir = path.parent
        field = self.query_one("#field-scenario_url", Input)
        field.value = path.as_uri()
        field.focus()
