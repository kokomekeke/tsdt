"""The sweep dialog: pick a field of a scenario's rid and step it over a range.

The dialog reads the tsd of a TEST_SETUP and the rids its steps reference, offers their
numeric fields, and on schedule writes one scenario copy per value and hands the app a
list of sweep.RunPlan to send. The originals are only read.
"""

from __future__ import annotations

import datetime
from pathlib import Path

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Select, Static

import messages
import sweep
from messages import MessageError
from picker import FilePicker

MAX_RUNS = 500
PREVIEW_VALUES = 16


def _local(t):
    return t.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _show_current(value):
    """A short display of a parameter's current value for the dropdown."""
    if isinstance(value, list):
        return ", ".join(sweep.format_number(v) for v in value)
    return sweep.format_number(value)


class SweepScreen(ModalScreen):
    """Collects a sweep and returns a list[sweep.RunPlan], or None when cancelled."""

    BINDINGS = [
        ("escape", "close", "close"),
        ("ctrl+o", "browse", "pick tsd"),
    ]

    def __init__(self, scenario_url=""):
        super().__init__()
        self.initial_url = scenario_url or ""
        self.scenario = None
        self.params = []

    def compose(self) -> ComposeResult:
        with Vertical(id="sweep") as box:
            box.border_title = "parameter sweep"

            with Horizontal(classes="sweep-row"):
                url = Input(
                    value=self.initial_url,
                    placeholder="scenario tsd, file:///path/tsd.json",
                    id="sweep-url",
                    compact=True,
                )
                url.border_title = "scenario (tsd)"
                yield url
                yield Button("browse", id="sweep-browse", compact=True)
                yield Button("load", id="sweep-load", compact=True)

            param = Select(
                [], prompt="load a scenario first", allow_blank=True,
                id="sweep-param", compact=True,
            )
            param.border_title = "parameter to step"
            yield param

            with Horizontal(classes="sweep-row"):
                for fid, title, placeholder, value in (
                    ("sweep-start", "start", "-40", ""),
                    ("sweep-end", "end", "40", ""),
                    ("sweep-step", "step", "10", ""),
                ):
                    box_in = Input(
                        placeholder=placeholder, value=value, id=fid,
                        classes="sweep-num", compact=True,
                    )
                    box_in.border_title = title
                    yield box_in

            with Horizontal(classes="sweep-row"):
                gap = Input(
                    placeholder="1", value="1", id="sweep-gap",
                    classes="sweep-num", compact=True,
                )
                gap.border_title = "delay before next start (min)"
                yield gap
                first = Input(
                    placeholder="+1m or ISO 8601", value="+1m", id="sweep-first",
                    classes="sweep-num", compact=True,
                )
                first.border_title = "first start"
                yield first
                prefix = Input(
                    placeholder="gain", value="", id="sweep-prefix",
                    classes="sweep-num", compact=True,
                )
                prefix.border_title = "test id prefix"
                yield prefix

            out = Input(placeholder="output directory", id="sweep-out", compact=True)
            out.border_title = "output directory (copies are written here)"
            yield out

            yield Static(id="sweep-preview")

            with Horizontal(id="sweep-buttons"):
                yield Button("schedule", id="sweep-go", variant="primary", compact=True)
                yield Button("cancel", id="sweep-cancel", compact=True)

    def on_mount(self):
        if self.initial_url.strip():
            self._load()
        else:
            self._refresh()

    # Loading the scenario ----------------------------------------------------

    @on(Button.Pressed, "#sweep-load")
    @on(Input.Submitted, "#sweep-url")
    def _load(self):
        url = self.query_one("#sweep-url", Input).value.strip()
        select = self.query_one("#sweep-param", Select)
        self.scenario = None
        self.params = []
        if not url:
            select.set_options([])
            select.prompt = "load a scenario first"
            self._refresh()
            return
        try:
            scenario = sweep.load_scenario(url)
            params = sweep.scenario_parameters(scenario)
        except sweep.SweepError as e:
            select.set_options([])
            select.prompt = "load a scenario first"
            self._refresh(error=str(e))
            return

        self.scenario = scenario
        self.params = params
        select.set_options((f"{p.label} = {_show_current(p.current)}", p.label) for p in params)
        gain = next((p.label for p in params if p.label.endswith("gains_db[*]")), None)
        select.value = gain or params[0].label

        out = self.query_one("#sweep-out", Input)
        if not out.value.strip():
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            out.value = str(scenario.tsd_path.parent / "sweeps" / stamp)
        if not self.query_one("#sweep-prefix", Input).value.strip():
            self.query_one("#sweep-prefix", Input).value = scenario.tsd_path.stem + "-"
        self._refresh()

    @on(Button.Pressed, "#sweep-browse")
    def action_browse(self):
        start = Path.cwd()
        current = sweep.file_url_to_path(self.query_one("#sweep-url", Input).value)
        if current is not None and current.parent.is_dir():
            start = current.parent
        self.app.push_screen(FilePicker(start.resolve(), "pick a tsd"), self._picked)

    def _picked(self, path):
        if path is None:
            return
        field = self.query_one("#sweep-url", Input)
        field.value = Path(path).resolve().as_uri()
        self._load()

    # Preview -----------------------------------------------------------------

    @on(Select.Changed, "#sweep-param")
    @on(Input.Changed, ".sweep-num")
    def _on_change(self):
        self._refresh()

    def _read_form(self):
        """Return (param, values, out_dir, prefix, first_start, gap) or raise."""
        if self.scenario is None:
            raise sweep.SweepError("load a scenario first")
        label = self.query_one("#sweep-param", Select).value
        if label is Select.BLANK or not label:
            raise sweep.SweepError("choose a parameter")
        param = sweep.find_parameter(self.scenario, label)

        def number(fid, name):
            text = self.query_one(fid, Input).value.strip()
            if not text:
                raise sweep.SweepError(f"{name} is empty")
            try:
                return float(text)
            except ValueError:
                raise sweep.SweepError(f"{name} is not a number: {text}")

        start = number("#sweep-start", "start")
        end = number("#sweep-end", "end")
        step = number("#sweep-step", "step")
        delay = number("#sweep-gap", "delay before next start")
        if delay <= 0:
            raise sweep.SweepError("the delay before next start must be positive")
        values = sweep.sweep_values(start, end, step)
        if len(values) > MAX_RUNS:
            raise sweep.SweepError(f"{len(values)} runs is too many (limit {MAX_RUNS})")

        first_text = self.query_one("#sweep-first", Input).value.strip()
        try:
            first_start = messages.parse_start_time(first_text)
        except MessageError as e:
            raise sweep.SweepError(str(e))

        out_dir = self.query_one("#sweep-out", Input).value.strip()
        if not out_dir:
            raise sweep.SweepError("output directory is empty")
        prefix = self.query_one("#sweep-prefix", Input).value
        return param, values, out_dir, prefix, first_start, delay

    def _refresh(self, error=None):
        widget = self.query_one("#sweep-preview", Static)
        if error:
            widget.update(Text(error, style="red"))
            return
        try:
            param, values, out_dir, prefix, first_start, delay = self._read_form()
        except sweep.SweepError as e:
            widget.update(Text(str(e), style="yellow"))
            return

        duration = self.scenario.duration_s()
        shown = ", ".join(sweep.format_number(v) for v in values[:PREVIEW_VALUES])
        if len(values) > PREVIEW_VALUES:
            shown += f", ... (+{len(values) - PREVIEW_VALUES} more)"
        # rough wall-clock estimate: the first run's lead, then each run is its duration
        # plus the delay before the next one is set up
        now = datetime.datetime.now(datetime.timezone.utc)
        lead_min = max(0.0, (first_start - now).total_seconds() / 60.0)
        est_min = lead_min + len(values) * (duration / 60.0 + delay)

        t = Text()
        t.append(f"{len(values)} runs", style="bold")
        t.append(f"  ({param.label}), run one after another\n")
        t.append(f"values: {shown}\n", style="dim")
        t.append(
            f"first run starts {_local(first_start)}; each next run is set up "
            f"{sweep.format_number(delay)} min after the previous one finishes\n",
            style="dim",
        )
        t.append(
            f"test duration {sweep.format_number(duration)} s per run, "
            f"~{est_min:.0f} min total\n",
            style="dim",
        )
        t.append(f"copies written under {out_dir}", style="dim")
        widget.update(t)

    # Finishing ---------------------------------------------------------------

    @on(Button.Pressed, "#sweep-go")
    def _schedule(self):
        try:
            param, values, out_dir, prefix, first_start, delay = self._read_form()
            runs = sweep.generate_runs(
                self.scenario, param.tokens, values, out_dir, prefix
            )
        except sweep.SweepError as e:
            self._refresh(error=str(e))
            return
        except OSError as e:
            self._refresh(error=f"could not write the copies: {e}")
            return
        self.dismiss(sweep.SweepPlan(runs, first_start, delay))

    @on(Button.Pressed, "#sweep-cancel")
    def action_close(self):
        self.dismiss(None)
