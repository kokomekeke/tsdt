"""Parameter sweeps: repeat a test with one rid value stepped over a range.

A sweep reads the tsd named by a TEST_SETUP and the rids its steps reference, finds the
numeric fields in those rids (gains_db, power_dbm, and so on), and steps one or more of
them, each from a start to an end by its own step. The runs are the full cartesian product
of the chosen parameters: every combination of their values becomes its own test. For each
combination the referenced rids are copied with those fields changed, a tsd copy is written
next to them pointing at the copies, and a TEST_SETUP/TEST_START pair is scheduled for it.

The originals are never modified, only read. The copies live under an output directory and
are read back by the server through their file:// urls, so this assumes the server shares
the filesystem, which is the same assumption the file:// scenario urls already make.

Everything here is pure except generate_grid_runs, which writes the copies. The app drives
the mqtt and the u-blox side; this module only builds files and the schedule.
"""

from __future__ import annotations

import copy
import datetime
import itertools
import json
import re
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path


class SweepError(Exception):
    pass


class _AllElements:
    """The token for 'every element of this numeric list', e.g. gains_db[*]."""

    def __repr__(self):
        return "[*]"


ALL = _AllElements()

# a path into the json is a tuple of tokens: a str for a dict key, an int for a list
# index, or ALL for every element of a numeric list.
Token = "str | int"  # documentation only


def _clean_text(text):
    """Drop invisible format characters (BOM, zero-width and bidi marks) and trim.

    A url pasted into the field can carry a leading BOM or zero-width space that str.strip
    does not remove; that would make urlparse see no scheme and the url look non-local.
    """
    return "".join(ch for ch in str(text) if unicodedata.category(ch) != "Cf").strip()


def file_url_to_path(url):
    """Local path of a file url or a plain path; None only for a real remote url.

    Accepts file:///path, file://localhost/path, and a plain filesystem path typed
    without a scheme. Only a genuine remote host (file://host/share, http://...) gives
    None.
    """
    text = _clean_text(url)
    if not text:
        return None
    parts = urllib.parse.urlparse(text)
    scheme = parts.scheme.lower()

    if scheme == "file":
        if parts.netloc and parts.netloc.lower() != "localhost":
            return None  # file://host/share, a real remote path
        return Path(urllib.request.url2pathname(parts.path))
    if scheme == "":
        return Path(text).expanduser()  # a plain path, no scheme
    if len(scheme) == 1:
        return Path(text)  # a Windows drive letter such as c:\... read as a scheme
    return None  # http(s), smb, ... — not a local file


def _strip_json_comments(text):
    """Remove // line and /* */ block comments, leaving comments inside strings alone.

    The scenario files carry // comments, and the server reads them, so the sweep must
    too. The pass is string-aware because a file:// url inside the json contains // that
    must not be mistaken for a comment.
    """
    out = []
    i = 0
    n = len(text)
    in_string = False
    escape = False
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            i += 1
        elif ch == '"':
            in_string = True
            out.append(ch)
            i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] not in "\r\n":
                i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def load_json(path):
    """Read a json file, tolerating // and /* */ comments like the server does."""
    text = Path(path).read_text(encoding="utf-8-sig")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return json.loads(_strip_json_comments(text))


def _is_number(value):
    # bool is an int in python; a gain is never true or false, so exclude it
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def path_label(tokens):
    """A readable path such as radio_settings[0].gains_db[*]."""
    out = ""
    for t in tokens:
        if t is ALL:
            out += "[*]"
        elif isinstance(t, int):
            out += f"[{t}]"
        else:
            out += ("." if out else "") + str(t)
    return out


def get_value(obj, tokens):
    cur = obj
    for t in tokens:
        if t is ALL:
            return list(cur)
        cur = cur[t]
    return cur


def has_value(obj, tokens):
    try:
        get_value(obj, tokens)
        return True
    except (KeyError, IndexError, TypeError):
        return False


def set_value(obj, tokens, value):
    """Set the leaf named by tokens. ALL sets every element of the list it ends on."""
    if not tokens:
        raise SweepError("empty parameter path")
    *parents, last = tokens
    cur = obj
    for t in parents:
        cur = cur[t]
    if last is ALL:
        for i in range(len(cur)):
            cur[i] = value
    else:
        cur[last] = value


def _collect(obj, tokens, out):
    if _is_number(obj):
        out.append(tokens)
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
            _collect(value, tokens + (key,), out)
    elif isinstance(obj, list):
        if obj and all(_is_number(x) for x in obj):
            for i in range(len(obj)):
                out.append(tokens + (i,))
            if len(obj) > 1:
                out.append(tokens + (ALL,))
        else:
            for i, value in enumerate(obj):
                _collect(value, tokens + (i,), out)


@dataclass
class Parameter:
    tokens: tuple
    label: str
    current: object


def numeric_parameters(obj):
    """Every numeric field of obj, as Parameters, in document order.

    A numeric list such as gains_db yields one Parameter per index and, when it has more
    than one element, an extra [*] Parameter that steps every element together.
    """
    tokens_list = []
    _collect(obj, (), tokens_list)
    params = []
    for tokens in tokens_list:
        params.append(Parameter(tokens, path_label(tokens), get_value(obj, tokens)))
    return params


def format_number(value):
    """-40.0 -> '-40', 2.5 -> '2.5'; keeps sweep ids and labels short."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


@dataclass
class Axis:
    """One swept parameter: the json path of a field, its label, and its stepped values.

    A sweep is a list of these; the runs are the cartesian product of the axes' values.
    """
    tokens: tuple
    label: str
    values: list


def combo_label(combo):
    """A readable 'gains_db[*]=10, power_dbm=-5' for a {label: value} combo."""
    return ", ".join(f"{label}={format_number(v)}" for label, v in combo.items())


def sweep_values(start, end, step):
    """Inclusive values from start to end by step. -40, 40, 10 gives nine values.

    The end is included when it falls on a step, within a small tolerance for the rounding
    of floats. Values are rounded to kill noise like 39.999999999.
    """
    if step == 0:
        raise SweepError("step is zero")
    if (end - start) * step < 0:
        raise SweepError("step points away from the end")

    span = end - start
    count = int(round(span / step + 1e-9))
    # guard against a float span that rounds to just under a whole number of steps
    if abs((start + count * step) - end) > abs(step) * 1e-6 and \
            abs((start + (count + 1) * step) - end) <= abs(step) * 1e-6:
        count += 1

    # round to kill float noise; floats stay floats so json writes 10.0 like the rid
    return [round(start + i * step, 9) for i in range(count + 1)]


@dataclass
class Scenario:
    tsd_path: Path
    tsd: dict
    # original rid file:// url -> {"path": Path, "obj": dict}
    rids: dict = field(default_factory=dict)

    def duration_s(self):
        total = 0.0
        for step in self.tsd.get("steps", []):
            try:
                total += float(step.get("duration_seconds", 0) or 0)
            except (TypeError, ValueError):
                pass
        return total


def load_scenario(tsd_url):
    """Read the tsd and every rid its steps reference. Originals are only read."""
    tsd_path = file_url_to_path(tsd_url)
    if tsd_path is None:
        parts = urllib.parse.urlparse(_clean_text(tsd_url))
        raise SweepError(
            f"not a local scenario path (scheme={parts.scheme!r}, "
            f"host={parts.netloc!r}): {tsd_url}"
        )
    if not tsd_path.is_file():
        raise SweepError(f"the scenario file does not exist: {tsd_path}")
    try:
        tsd = load_json(tsd_path)
    except (OSError, json.JSONDecodeError) as e:
        raise SweepError(f"could not read the scenario {tsd_path.name}: {e}") from e
    if not isinstance(tsd, dict) or "steps" not in tsd:
        raise SweepError(
            "this is not a tsd (no 'steps'); point the sweep at a tsd, not a rid"
        )

    rids = {}
    for step in tsd.get("steps", []):
        url = step.get("interference") if isinstance(step, dict) else None
        if not url:
            continue
        if url in rids:
            continue
        rid_path = file_url_to_path(url)
        if rid_path is None:
            raise SweepError(f"a step references a non-local rid url: {url}")
        if not rid_path.is_file():
            raise SweepError(f"a referenced rid does not exist: {rid_path}")
        try:
            obj = load_json(rid_path)
        except (OSError, json.JSONDecodeError) as e:
            raise SweepError(f"could not read the rid {rid_path.name}: {e}") from e
        rids[url] = {"path": rid_path, "obj": obj}

    if not rids:
        raise SweepError("the tsd has no rid to sweep (every step is quiet)")
    return Scenario(tsd_path, tsd, rids)


def scenario_parameters(scenario):
    """Numeric parameters across all referenced rids, each label listed once."""
    seen = {}
    for info in scenario.rids.values():
        for param in numeric_parameters(info["obj"]):
            seen.setdefault(param.label, param)
    if not seen:
        raise SweepError("no numeric field was found in the referenced rids")
    return list(seen.values())


def find_parameter(scenario, label):
    for param in scenario_parameters(scenario):
        if param.label == label:
            return param
    raise SweepError(f"no parameter named {label}")


_CLEAN = re.compile(r"[^A-Za-z0-9._-]+")


def _clean_id(text):
    cleaned = _CLEAN.sub("_", text).strip("_")
    return cleaned or "x"


def make_test_id(prefix, combo, index, used):
    """A unique test id from the prefix and the combo's values, e.g. prefix + '10_-5'."""
    base = prefix + "_".join(format_number(v) for v in combo.values())
    test_id = _clean_id(base)
    if test_id in used:
        test_id = _clean_id(f"{base}_{index:02d}")
    while test_id in used:
        test_id = f"{test_id}_"
    used.add(test_id)
    return test_id


@dataclass
class RunPlan:
    test_id: str
    scenario_url: str
    combo: dict          # {parameter label: value} for this run
    tsd_path: Path


# The server accepts a TEST_SETUP only if its start_time is at least
# gnss_prepare_rate * duration + start_ahead_s ahead of now, or it reports the test
# "cannot be prepared in time". It then PLAYS the run at start_time - start_ahead_s; the
# TEST_START only authorizes it (it does not trigger playback), so start_time is what times
# the run. gnss_prepare_rate is about 1.0 in practice, so a lead factor just above 1 is
# enough; the default keeps a safety margin above it. A larger factor only makes the run
# wait longer before it plays. The margin covers start_ahead_s (tens of seconds).
PREP_LEAD_FACTOR = 1.5
PREP_LEAD_MARGIN_S = 30.0


def setup_start_time(duration_s, now, factor=PREP_LEAD_FACTOR, margin_s=PREP_LEAD_MARGIN_S):
    """The start_time a TEST_SETUP should carry so the server can prepare it in time.

    start_time = now + factor * duration + margin. The run plays a little before start_time
    (by the server's start_ahead), so the lead is also how long the run waits before it
    begins; keep factor just above the server's gnss_prepare_rate.
    """
    lead = factor * max(float(duration_s), 0.0) + margin_s
    return now + datetime.timedelta(seconds=lead)


@dataclass
class SweepPlan:
    """What the dialog hands the app: the runs plus the scenario's duration.

    The runs play strictly one after another. For each run the app sends a TEST_SETUP whose
    start_time is far enough ahead for preparation to finish (see setup_start_time), waits
    for TEST_READY, then sends TEST_START to actually begin it. The next run is only set up
    once the current one reaches a final status, after an optional extra pause of
    delay_minutes.
    """
    runs: list
    duration_s: float
    delay_minutes: float = 0.0
    lead_factor: float = PREP_LEAD_FACTOR


def generate_grid_runs(scenario, axes, out_dir, prefix):
    """Write one scenario copy per parameter combination; return the runs, in order.

    axes is a list of Axis, each holding the json path of a field and the values to step it
    over. The runs are the full cartesian product of the axes' values: every combination
    becomes its own test, with each axis's field set in whichever referenced rids contain
    it. The first axis varies slowest, the last fastest (itertools.product order). The start
    time of each run is decided later, by the app, when it is sent, so there is no timing
    here.
    """
    if not axes:
        raise SweepError("no parameter chosen to sweep")
    for axis in axes:
        if not axis.values:
            raise SweepError(f"{axis.label} has no values")
        touched = any(has_value(info["obj"], axis.tokens) for info in scenario.rids.values())
        if not touched:
            raise SweepError(f"{path_label(axis.tokens)} is in none of the referenced rids")

    out_dir = Path(out_dir)
    runs = []
    used_ids = set()

    for index, values in enumerate(itertools.product(*[axis.values for axis in axes])):
        combo = {axis.label: value for axis, value in zip(axes, values)}
        test_id = make_test_id(prefix, combo, index, used_ids)
        run_dir = out_dir / test_id
        run_dir.mkdir(parents=True, exist_ok=True)

        rid_url_map = {}
        used_names = set()
        for url, info in scenario.rids.items():
            obj = copy.deepcopy(info["obj"])
            for axis, value in zip(axes, values):
                if has_value(obj, axis.tokens):
                    set_value(obj, axis.tokens, value)
            name = _unique_name(info["path"].name, used_names)
            dest = run_dir / name
            dest.write_text(json.dumps(obj, indent=4), encoding="utf-8")
            rid_url_map[url] = dest.as_uri()

        tsd_obj = copy.deepcopy(scenario.tsd)
        for step in tsd_obj.get("steps", []):
            if isinstance(step, dict):
                url = step.get("interference")
                if url in rid_url_map:
                    step["interference"] = rid_url_map[url]
        tsd_name = _unique_name(scenario.tsd_path.name, used_names)
        tsd_dest = run_dir / tsd_name
        tsd_dest.write_text(json.dumps(tsd_obj, indent=4), encoding="utf-8")

        runs.append(RunPlan(test_id, tsd_dest.as_uri(), combo, tsd_dest))

    return runs


def _unique_name(name, used):
    if name not in used:
        used.add(name)
        return name
    stem = Path(name).stem
    suffix = Path(name).suffix
    i = 1
    while True:
        candidate = f"{stem}_{i}{suffix}"
        if candidate not in used:
            used.add(candidate)
            return candidate
        i += 1
