"""The terminal window of the commander.

Four panels: the log, the last signal status, the tests and the command editor. The mqtt
callbacks arrive on the paho thread and are moved to the app thread before they touch a
widget, see _on_app_thread
"""

import collections
import datetime
import threading
from pathlib import Path
from dataclasses import dataclass

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.content import Content
from textual.scrollbar import ScrollBar, ScrollBarRender
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Footer, Header, Input, RichLog, Select, Static

import messages
from messages import MessageError
from mqtt import MqttConnection
from picker import FilePicker, path_from_file_url
from ublox import UBXDecoder

LOG_FILE = "scgcommander.log"
# a payload longer than this is replaced in the message log of the file
LOG_PAYLOAD_LIMIT = 256
TICK_S = 0.25

# plain text is the default. red marks a failure, yellow something to look at
SEVERITY_STYLE = {"error": "red", "warning": "yellow", "info": "", "debug": "dim", "trace": "dim"}
TEST_STATUS_STYLE = {"TEST_RUNNING": "bold", "TEST_FAILED": "red"}

FIELD_PLACEHOLDER = {
    "scenario_url": "scenario_url, file:///path/tsd.json",
    "start_time": "start_time, 2026-09-02T14:30:00+02:00 or +90s, +5m, +1h",
    "test_id": "test_id",
}


# the window is drawn with ascii characters only. textual draws a few of its own that are
# not, they are replaced here, in app.tcss (the borders) and in picker.py (the tree)


class AsciiScrollBarRender(ScrollBarRender):
    """The ends of the thumb are drawn as spaces instead of the partial blocks"""
    VERTICAL_BARS = [" "] * 8
    HORIZONTAL_BARS = [" "] * 8


ScrollBar.renderer = AsciiScrollBarRender


class ReflowLog(RichLog):
    """A RichLog wraps a line once, at the width it has when the line is written. this one
    keeps the lines and writes them again when its width changes
    """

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
    """The scenario_url field. ctrl+o in it opens the tsd picker, the footer shows the key
    only while the field has the focus
    """
    BINDINGS = [("ctrl+o", "pick_tsd", "pick tsd")]

    def action_pick_tsd(self):
        self.app.pick_tsd()


@dataclass
class TrackedTest:
    """A row of the test panel. start is known only for a test set up from here"""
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
    """The timestamps of the server are iso 8601 utc. anything else is shown as it came"""
    try:
        t = datetime.datetime.fromisoformat(text)
    except ValueError:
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
        self.ublox_thread = None
        self.ublox_stop = threading.Event()
        self.ublox_row_id = 0
        self.ublox_row_ids = collections.deque()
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

                    sentences = DataTable(
                        id="sentences",
                        cursor_type="none"
                    )
                    sentences.border_title = "u-blox sentences"
                    yield sentences

            log = ReflowLog(
                5000,
                id="log",
                wrap=True,
                min_width=1,
                markup=False,
                highlight=False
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
                        compact=True
                    )

                yield Button("send", id="send", compact=True)

            yield Static(id="preview")

        yield Footer()

    def on_mount(self):
        self.thread_id = threading.get_ident()
        try:
            self.log_file = open(LOG_FILE, "w", encoding="utf-8")
        except OSError as e:
            self.log_line(f"could not open {LOG_FILE}, logging to the window only: {e}", "yellow")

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

    # threads and logging

    def _on_app_thread(self, fn, *args):
        """Runs fn on the app thread. a call that comes while the app is closing is dropped"""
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
        self._file_log(f"mqtt {direction} [{topic}] qos {qos} retain {int(retain)} ({len(payload)} bytes): {shown}")

    def _file_log_publish(self, topic, payload, qos):
        self._on_app_thread(self._file_log_mqtt, "out", topic, payload, qos, False)

    # mqtt

    def _connection_state(self, connected, text):
        self.connected = connected
        self.sub_title = text
        self.log_line(text, "" if connected else "yellow")

    def _message(self, topic, payload, qos, retain):
        text = payload.decode("utf-8", errors="replace")
        self._file_log_mqtt("in", topic, text, qos, retain)

        # the topics may be the same, a message is tried as each kind its topic stands for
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
        self.log_line(f"unreadable message on {topic}: {'; '.join(errors)}: {text}", "yellow")

    def _test_status(self, msg):
        test = self.tests.get(msg.test_id)
        if test is None:
            test = self._add_test(msg.test_id)
        test.status = msg.test_status
        test.status_timestamp = msg.timestamp
        self._update_test_row(test)
        self.log_line(f"test {msg.test_id}: {msg.test_status}", TEST_STATUS_STYLE.get(msg.test_status, ""))

    def _signal_status(self, msg):
        changed = self.signal is None or self.signal.type != msg.type
        self.signal = msg
        self.signal_received = _now()
        self._update_signal()
        if changed:
            self.log_line(f"signal: {msg.type}")

    def _session_log(self, msg):
        where = msg.subsystem if msg.session_id is None else f"{msg.subsystem} test {msg.session_id}"
        self.log_line(f"[{msg.severity}] {where}: {msg.message}", SEVERITY_STYLE.get(msg.severity, ""))

    # signal panel

    def _update_signal(self):
        widget = self.query_one("#signal", Static)
        if self.signal is None:
            widget.update(Text("no status received yet", style="dim"))
            return

        age_s = (_now() - self.signal_received).total_seconds()
        # the server repeats the status every status_update_period_s, two missed ones make it stale
        stale = age_s > 2 * self.config.status_update_period_s

        t = Text()
        t.append(self.signal.type, style="bold")
        sent = _server_time(self.signal.timestamp)
        t.append(f"\nsent {_local_date_clock(sent) if sent else self.signal.timestamp}", style="dim")
        t.append(f"\nreceived {int(age_s)} s ago", style="yellow" if stale else "dim")
        if stale:
            t.append("  stale", style="yellow")
        widget.update(t)

    # test panel

    def _add_test(self, test_id):
        test = TrackedTest(test_id)
        self.tests[test_id] = test
        table = self.query_one("#tests", DataTable)
        table.add_row(*self._test_cells(test), key=test_id)
        return test

    def _test_cells(self, test):
        status = Text(test.status or "-", style=TEST_STATUS_STYLE.get(test.status, ""))
        start = _local_date_clock(test.start) if test.start else "-"
        stamp = _server_time(test.status_timestamp)
        status_time = _local_clock(stamp) if stamp else test.status_timestamp
        return (
            test.test_id,
            status,
            start,
            self._countdown(test),
            "yes" if test.start_sent else "no",
            status_time,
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
        table = self.query_one("#tests", DataTable)
        for test in self.tests.values():
            table.update_cell(test.test_id, "countdown", self._countdown(test))
        self._update_signal()
        self._fit_status_column()

    def _fit_status_column(self):
        """The status column is as wide as the test table with its left border and a vertical
        scrollbar, so the table is never cut while the log shrinks. the columns of the
        table grow with their content
        """
        table = self.query_one("#tests", DataTable)
        width = table.virtual_size.width + 1 + table.styles.scrollbar_size_vertical
        status = self.query_one("#status")
        if status.styles.width is None or status.styles.width.value != width:
            status.styles.width = width

    # command editor

    def _command(self):
        return self.query_one("#command", Select).value

    @on(Button.Pressed, "#ublox-connect")
    def connect_ublox(self):
        """Open the configured serial port and start the background reader."""
        port = self.query_one("#serial-port", Input).value.strip()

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
        self.ublox_stop.clear()

        self.ublox_thread = threading.Thread(
            target=self._ublox_reader,
            args=(decoder,),
            daemon=True,
            name="ublox-reader",
        )
        self.ublox_thread.start()
        self.log_line(f"u-blox reader started on {port}")

    @on(Button.Pressed, "#ublox-disconnect")
    def disconnect_ublox(self):
        """Request the reader to stop and close the serial connection."""
        decoder = self.ubx_decoder

        if decoder is None:
            self.log_line("u-blox: not connected", "yellow")
            return

        self.ublox_stop.set()

        # Closing the port should unblock a blocking read in decoder.get().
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
                    self.log_line,
                    f"u-blox read error: {e}",
                    "red",
                )

        finally:
            try:
                decoder.close()
            except Exception:
                pass

            self._on_app_thread(self._ublox_disconnected, decoder)

    def _display_sentence(self, sentence):
        """Append one received sentence and retain only the newest 100 rows."""
        table = self.query_one("#sentences", DataTable)

        self.ublox_row_id += 1
        row_id = str(self.ublox_row_id)
        timestamp = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]

        table.add_row(
            timestamp,
            str(sentence),
            key=row_id,
        )
        self.ublox_row_ids.append(row_id)

        if len(self.ublox_row_ids) > 100:
            oldest_row_id = self.ublox_row_ids.popleft()
            table.remove_row(oldest_row_id)

    def _ublox_disconnected(self, decoder):
        """Clear the active decoder only if this is still the current connection."""
        if self.ubx_decoder is decoder:
            self.ubx_decoder = None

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
        """Reads the editor. a relative start time is resolved at the moment of the call"""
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

    def _track_setup(self, extras):
        """A setup with the id of a test the server still holds is ignored by the server, the
        row keeps the start it has then
        """
        test_id = extras["test_id"]
        start = messages.parse_start_time(extras["start_time"])
        test = self.tests.get(test_id)
        if test is None:
            test = self._add_test(test_id)
        elif test.status is not None and test.status not in ("TEST_COMPLETED", "TEST_FAILED"):
            self.log_line(f"test {test_id} is already known, the server will ignore this setup", "yellow")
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
        return Content.assemble(Content(title), (" - ", "dim"), Content(sub_title).stylize("dim"))

    # tsd picker. the url names a file of this machine, it holds for the server only when the
    # server runs here too

    def pick_tsd(self):
        start = self.pick_dir
        current = path_from_file_url(self.query_one("#field-scenario_url", Input).value)
        if current is not None and current.parent.is_dir():
            start = current.parent
        if start is None or not start.is_dir():
            start = Path.cwd()
        self.push_screen(FilePicker(start.resolve(), "pick a tsd"), self._tsd_picked)

    def _tsd_picked(self, path):
        if path is None:
            return
        path = Path(path).resolve()
        # a unc path becomes file://host/..., which the server does not read
        if path.drive.startswith("\\\\"):
            self.log_line(f"a network path cannot be sent as a file url: {path}", "yellow")
            return
        self.pick_dir = path.parent
        field = self.query_one("#field-scenario_url", Input)
        field.value = path.as_uri()
        field.focus()
