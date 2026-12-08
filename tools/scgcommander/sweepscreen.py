"""The sweep dialog: pick one or more fields of a scenario's rid and step each over a range.

The dialog reads the tsd of a TEST_SETUP and the rids its steps reference, offers their
numeric fields, and lets the user add a row per parameter, each with its own start/end/step.
On schedule it writes one scenario copy for every combination of the parameters' values (the
cartesian product) and hands the app a list of sweep.RunPlan to send. The originals are only
read.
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

import sweep
from picker import FilePicker

MAX_RUNS = 500
PREVIEW_VALUES = 16


def _show_current(value):
    """A short display of a parameter's current value for the dropdown."""
    if isinstance(value, list):
        return ", ".join(sweep.format_number(v) for v in value)
    return sweep.format_number(value)


class AxisRow(Horizontal):
    """One swept parameter: a parameter select, its start/end/step, and a remove button."""

    def __init__(self, options=()):
        super().__init__(classes="sweep-row axis-row")
        self._options = list(options)

    def compose(self) -> ComposeResult:
        param = Select(
            self._options, prompt="load a scenario first", allow_blank=True,
            classes="axis-param", compact=True,
        )
        param.border_title = "parameter to step"
        yield param
        for cls, title, placeholder in (
            ("axis-start", "start", "-40"),
            ("axis-end", "end", "40"),
            ("axis-step", "step", "10"),
        ):
            box_in = Input(
                placeholder=placeholder, classes=f"axis-num {cls}", compact=True,
            )
            box_in.border_title = title
            yield box_in
        yield Button("remove", classes="axis-remove", compact=True)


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

            # One row per swept parameter; the runs are every combination of their values.
            yield Vertical(AxisRow(), id="sweep-axes")

            with Horizontal(classes="sweep-row"):
                yield Button("add parameter", id="sweep-add", compact=True)

            with Horizontal(classes="sweep-row"):
                gap = Input(
                    placeholder="0", value="0", id="sweep-gap",
                    classes="sweep-num", compact=True,
                )
                gap.border_title = "extra pause between runs (min)"
                yield gap
                lead = Input(
                    placeholder="1.5", value="1.5", id="sweep-lead",
                    classes="sweep-num", compact=True,
                )
                lead.border_title = "setup lead (x duration)"
                yield lead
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
        self.scenario = None
        self.params = []
        if not url:
            self._set_axis_options()
            self._refresh()
            return
        try:
            scenario = sweep.load_scenario(url)
            params = sweep.scenario_parameters(scenario)
        except sweep.SweepError as e:
            self._set_axis_options()
            self._refresh(error=str(e))
            return

        self.scenario = scenario
        self.params = params
        self._set_axis_options(default_first=True)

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

    # Parameter rows ----------------------------------------------------------

    def _axis_options(self):
        return [(f"{p.label} = {_show_current(p.current)}", p.label) for p in self.params]

    def _default_label(self):
        """gains_db[*] if a rid has one, else the first parameter."""
        if not self.params:
            return None
        return next(
            (p.label for p in self.params if p.label.endswith("gains_db[*]")),
            self.params[0].label,
        )

    def _set_axis_options(self, default_first=False):
        """Refresh every row's parameter dropdown, keeping valid selections."""
        options = self._axis_options()
        labels = {label for _, label in options}
        prompt = "choose a parameter" if self.params else "load a scenario first"
        default = self._default_label()
        for i, row in enumerate(self.query(AxisRow)):
            select = row.query_one(".axis-param", Select)
            previous = select.value
            select.set_options(options)
            select.prompt = prompt
            if previous not in (Select.BLANK, None) and previous in labels:
                select.value = previous
            elif default_first and i == 0 and default is not None:
                select.value = default

    @on(Button.Pressed, "#sweep-add")
    def _add_axis(self):
        self.query_one("#sweep-axes", Vertical).mount(AxisRow(self._axis_options()))
        self.call_after_refresh(self._refresh)

    @on(Button.Pressed, ".axis-remove")
    def _remove_axis(self, event):
        if len(self.query(AxisRow)) <= 1:
            self._refresh(error="keep at least one parameter row")
            return
        row = event.button
        while row is not None and not isinstance(row, AxisRow):
            row = row.parent
        if row is not None:
            row.remove()
            self.call_after_refresh(self._refresh)

    # Preview -----------------------------------------------------------------

    @on(Select.Changed, ".axis-param")
    @on(Input.Changed, ".axis-num")
    @on(Input.Changed, ".sweep-num")
    def _on_change(self):
        self._refresh()

    def _read_axes(self):
        """Read every configured parameter row into a list[sweep.Axis], or raise."""
        if self.scenario is None:
            raise sweep.SweepError("load a scenario first")
        axes = []
        seen = set()
        for row in self.query(AxisRow):
            label = row.query_one(".axis-param", Select).value
            if label is Select.BLANK or not label:
                continue
            param = sweep.find_parameter(self.scenario, label)

            def number(cls, name):
                text = row.query_one(cls, Input).value.strip()
                if not text:
                    raise sweep.SweepError(f"{param.label}: {name} is empty")
                try:
                    return float(text)
                except ValueError:
                    raise sweep.SweepError(f"{param.label}: {name} is not a number: {text}")

            start = number(".axis-start", "start")
            end = number(".axis-end", "end")
            step = number(".axis-step", "step")
            try:
                values = sweep.sweep_values(start, end, step)
            except sweep.SweepError as e:
                raise sweep.SweepError(f"{param.label}: {e}")
            if param.label in seen:
                raise sweep.SweepError(f"{param.label} is stepped by more than one row")
            seen.add(param.label)
            axes.append(sweep.Axis(param.tokens, param.label, values))

        if not axes:
            raise sweep.SweepError("choose at least one parameter to step")

        total = 1
        for axis in axes:
            total *= len(axis.values)
        if total > MAX_RUNS:
            raise sweep.SweepError(f"{total} runs is too many (limit {MAX_RUNS})")
        return axes

    def _read_form(self):
        """Return (axes, out_dir, prefix, delay, lead_factor) or raise."""
        axes = self._read_axes()

        def number(fid, name):
            text = self.query_one(fid, Input).value.strip()
            if not text:
                raise sweep.SweepError(f"{name} is empty")
            try:
                return float(text)
            except ValueError:
                raise sweep.SweepError(f"{name} is not a number: {text}")

        delay = number("#sweep-gap", "extra pause between runs")
        if delay < 0:
            raise sweep.SweepError("the pause between runs cannot be negative")
        lead_factor = number("#sweep-lead", "setup lead")
        if lead_factor <= 0:
            raise sweep.SweepError("the setup lead must be positive")

        out_dir = self.query_one("#sweep-out", Input).value.strip()
        if not out_dir:
            raise sweep.SweepError("output directory is empty")
        prefix = self.query_one("#sweep-prefix", Input).value
        return axes, out_dir, prefix, delay, lead_factor

    def _refresh(self, error=None):
        widget = self.query_one("#sweep-preview", Static)
        if error:
            widget.update(Text(error, style="red"))
            return
        try:
            axes, out_dir, prefix, delay, lead_factor = self._read_form()
        except sweep.SweepError as e:
            widget.update(Text(str(e), style="yellow"))
            return

        total = 1
        for axis in axes:
            total *= len(axis.values)
        duration = self.scenario.duration_s()
        lead_s = lead_factor * duration + sweep.PREP_LEAD_MARGIN_S
        # each run waits its lead before playing, then plays for its duration, then the
        # pause before the next is set up. a rough wall-clock estimate:
        per_run_min = lead_s / 60.0 + duration / 60.0 + delay
        est_min = total * per_run_min

        t = Text()
        t.append(f"{total} runs", style="bold")
        plural = "s" if len(axes) != 1 else ""
        t.append(
            f"  (every combination of {len(axes)} parameter{plural}), run one after another\n"
        )
        for axis in axes:
            shown = ", ".join(sweep.format_number(v) for v in axis.values[:PREVIEW_VALUES])
            if len(axis.values) > PREVIEW_VALUES:
                shown += f", ... (+{len(axis.values) - PREVIEW_VALUES} more)"
            t.append(f"  {axis.label}: {len(axis.values)} values [{shown}]\n", style="dim")
        t.append(
            f"each run: TEST_SETUP (start_time ~{sweep.format_number(lead_s)} s ahead), "
            f"TEST_START to authorize it on TEST_READY, then it plays at its start_time\n",
            style="dim",
        )
        t.append(
            f"so each run waits ~{sweep.format_number(lead_s)} s before it plays "
            f"(it is scheduled, not stuck); lower the lead to wait less\n",
            style="dim",
        )
        t.append(
            f"the next run is set up {sweep.format_number(delay)} min after the previous "
            f"one finishes\n",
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
            axes, out_dir, prefix, delay, lead_factor = self._read_form()
            runs = sweep.generate_grid_runs(self.scenario, axes, out_dir, prefix)
        except sweep.SweepError as e:
            self._refresh(error=str(e))
            return
        except OSError as e:
            self._refresh(error=f"could not write the copies: {e}")
            return
        self.dismiss(
            sweep.SweepPlan(runs, self.scenario.duration_s(), delay, lead_factor)
        )

    @on(Button.Pressed, "#sweep-cancel")
    def action_close(self):
        self.dismiss(None)
