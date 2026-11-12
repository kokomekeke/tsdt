"""Plays the tsds of one TN6 test through scgserver and records a waterfall of the radio
output with a Signal Hound BB60D.

    python capture.py <test directory> --scgserver <path> --bb-api <path> --out <directory>

The test directory holds runs.json, the tsds it names and the rids those name. Every run
is one test on the server and one capture. The server is given config.json from next to
this script, and the broker that config names runs inside this process.

Spike has to be closed, the analyzer can only be opened by one program at a time.

Each run writes a directory of its own:

    waterfall.f32    float32 little endian, row major, one row per time slice, dBm per bin
    row_times.f64    float64 little endian, utc epoch seconds of each row
    waterfall.json   what the rows and bins are, the analyzer settings and the test status
    waterfall.png    the waterfall as a picture
    tsd.json         the tsd that was sent, with the rid urls made absolute
    messages.jsonl   every message the server published during the run
"""

import argparse
import ctypes
import datetime
import json
import subprocess
import sys
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "local"))

from helpers.mqttbroker import Broker  # noqa: E402

CONFIG = HERE / "config.json"

# the test starts this long after start_ahead_s has passed, the analyzer is running by then
LEAD_S = 5.0
# the capture goes on this long after the test completed
TAIL_S = 1.0
# a test that has not completed this long after its planned end is given up
TIMEOUT_S = 60.0
# the analyzer is read in blocks of about this length
BLOCK_S = 0.1
# the picture has at most this many rows and bins, each pixel is the maximum of the rows
# and bins it covers, so short and narrow signals stay visible
PNG_ROWS = 2000
PNG_BINS = 2000
# the picture starts this long before the tsd and ends this long after it
PNG_MARGIN_S = 2.0

# bb_api.h
BB_SWEEPING = 0
BB_STREAMING = 4
BB_STREAM_IQ = 0
BB_AUTO_GAIN = -1
BB_AUTO_ATTEN = -1
BB_RBW_SHAPE_NUTTALL = 0
BB_NO_SPUR_REJECT = 0
BB_AVERAGE = 1
BB_LOG_SCALE = 0
BB_DATA_TYPE_32FC = 0


class Analyzer:
    """The calls of bb_api this script makes. A negative status is an error, a positive
    one a warning."""

    def __init__(self, lib_path):
        c_int_p = ctypes.POINTER(ctypes.c_int)
        lib = ctypes.CDLL(lib_path)
        lib.bbGetErrorString.restype = ctypes.c_char_p
        lib.bbGetAPIVersion.restype = ctypes.c_char_p
        lib.bbConfigureRefLevel.argtypes = [ctypes.c_int, ctypes.c_double]
        lib.bbConfigureGainAtten.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
        lib.bbConfigureCenterSpan.argtypes = [ctypes.c_int, ctypes.c_double, ctypes.c_double]
        lib.bbConfigureSweepCoupling.argtypes = [
            ctypes.c_int, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_uint32, ctypes.c_uint32
        ]
        lib.bbConfigureAcquisition.argtypes = [ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32]
        lib.bbConfigureIQCenter.argtypes = [ctypes.c_int, ctypes.c_double]
        lib.bbConfigureIQ.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_double]
        lib.bbConfigureIQDataType.argtypes = [ctypes.c_int, ctypes.c_int]
        lib.bbInitiate.argtypes = [ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32]
        lib.bbQueryIQParameters.argtypes = [
            ctypes.c_int, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)
        ]
        lib.bbQueryTraceInfo.argtypes = [
            ctypes.c_int, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)
        ]
        lib.bbFetchTrace_32f.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
        lib.bbGetIQUnpacked.argtypes = [
            ctypes.c_int, ctypes.c_void_p, ctypes.c_int, c_int_p, ctypes.c_int, ctypes.c_int,
            c_int_p, c_int_p, c_int_p, c_int_p
        ]
        lib.bbGetSerialNumber.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint32)]
        self.lib = lib

        handle = ctypes.c_int(-1)
        self.check("bbOpenDevice", lib.bbOpenDevice(ctypes.byref(handle)))
        self.dev = handle.value
        serial = ctypes.c_uint32()
        self.check("bbGetSerialNumber", lib.bbGetSerialNumber(self.dev, ctypes.byref(serial)))
        self.serial = serial.value
        self.api_version = lib.bbGetAPIVersion().decode()

    def check(self, name, status):
        if status < 0:
            raise RuntimeError(f"{name}: {self.lib.bbGetErrorString(status).decode()}")
        if status > 0:
            print(f"warning, {name}: {self.lib.bbGetErrorString(status).decode()}")

    def level(self, ref_level_dbm):
        self.check("bbConfigureRefLevel", self.lib.bbConfigureRefLevel(self.dev, ref_level_dbm))
        self.check("bbConfigureGainAtten", self.lib.bbConfigureGainAtten(self.dev, BB_AUTO_GAIN, BB_AUTO_ATTEN))

    def start_iq(self, center_hz, downsample, bandwidth_hz):
        """Returns the sample rate and the bandwidth the analyzer settled on."""
        self.check("bbConfigureIQCenter", self.lib.bbConfigureIQCenter(self.dev, center_hz))
        self.check("bbConfigureIQ", self.lib.bbConfigureIQ(self.dev, downsample, bandwidth_hz))
        self.check("bbConfigureIQDataType", self.lib.bbConfigureIQDataType(self.dev, BB_DATA_TYPE_32FC))
        self.check("bbInitiate", self.lib.bbInitiate(self.dev, BB_STREAMING, BB_STREAM_IQ))
        rate = ctypes.c_double()
        bandwidth = ctypes.c_double()
        self.check("bbQueryIQParameters", self.lib.bbQueryIQParameters(self.dev, ctypes.byref(rate), ctypes.byref(bandwidth)))
        return rate.value, bandwidth.value

    def read_iq(self, buf, purge):
        """Fills buf with the next samples. Returns the utc time of the first one and whether
        samples were lost before it."""
        remaining = ctypes.c_int()
        loss = ctypes.c_int()
        sec = ctypes.c_int()
        nano = ctypes.c_int()
        self.check("bbGetIQUnpacked", self.lib.bbGetIQUnpacked(
            self.dev, buf.ctypes.data, len(buf), None, 0, int(purge),
            ctypes.byref(remaining), ctypes.byref(loss), ctypes.byref(sec), ctypes.byref(nano)
        ))
        return sec.value + nano.value * 1e-9, bool(loss.value)

    def start_sweep(self, center_hz, span_hz, rbw_hz, sweep_time_s):
        """Returns the number of bins, the bin width and the frequency of the first bin."""
        self.check("bbConfigureCenterSpan", self.lib.bbConfigureCenterSpan(self.dev, center_hz, span_hz))
        self.check("bbConfigureSweepCoupling", self.lib.bbConfigureSweepCoupling(
            self.dev, rbw_hz, rbw_hz, sweep_time_s, BB_RBW_SHAPE_NUTTALL, BB_NO_SPUR_REJECT
        ))
        self.check("bbConfigureAcquisition", self.lib.bbConfigureAcquisition(self.dev, BB_AVERAGE, BB_LOG_SCALE))
        self.check("bbInitiate", self.lib.bbInitiate(self.dev, BB_SWEEPING, 0))
        n = ctypes.c_uint32()
        bin_hz = ctypes.c_double()
        start_hz = ctypes.c_double()
        self.check("bbQueryTraceInfo", self.lib.bbQueryTraceInfo(self.dev, ctypes.byref(n), ctypes.byref(bin_hz), ctypes.byref(start_hz)))
        return n.value, bin_hz.value, start_hz.value

    def read_sweep(self, trace_min, trace_max):
        self.check("bbFetchTrace_32f", self.lib.bbFetchTrace_32f(self.dev, len(trace_min), trace_min.ctypes.data, trace_max.ctypes.data))

    def stop(self):
        self.check("bbAbort", self.lib.bbAbort(self.dev))

    def close(self):
        self.check("bbCloseDevice", self.lib.bbCloseDevice(self.dev))


class Server:
    """scgserver running in the output directory, so its log and recordings land there."""

    def __init__(self, scgserver, config, broker, out_dir):
        self.config = config
        self.broker = broker
        self.log_path = out_dir / "scgserver.log"
        self.log_file = open(self.log_path, "w", encoding="utf-8", errors="replace")
        self.process = subprocess.Popen(
            [str(scgserver), str(CONFIG)], stdout=self.log_file, stderr=subprocess.STDOUT, cwd=out_dir
        )
        deadline = time.monotonic() + 30.0
        while not broker.is_subscribed(config["mqtt"]["command_topic"]):
            if self.process.poll() is not None:
                raise RuntimeError(f"scgserver exited, see {self.log_path}")
            if time.monotonic() > deadline:
                raise RuntimeError(f"scgserver did not subscribe, see {self.log_path}")
            time.sleep(0.05)

    def send(self, command, extras):
        payload = json.dumps({"command": command, "extras": extras})
        self.broker.publish(self.config["mqtt"]["command_topic"], payload)

    def stop(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.log_file.close()


def utc_string(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def write_tsd(test_dir, name, path):
    """Writes the tsd with the rid names made into absolute urls. Returns its duration."""
    tsd = json.loads((test_dir / name).read_text(encoding="utf-8"))
    for step in tsd["steps"]:
        if step["interference"] is not None:
            step["interference"] = (test_dir / step["interference"]).resolve().as_uri()
    path.write_text(json.dumps(tsd, indent=4), encoding="utf-8")
    return sum(step["duration_seconds"] for step in tsd["steps"])


def test_statuses(broker, mark, topic, test_id):
    out = []
    for _, _, payload in broker.since(mark, topic):
        body = json.loads(payload)
        if body.get("test_id") == test_id:
            out.append(body)
    return out


def capture(read_block, broker, mark, topic, test_id, deadline, run_dir):
    """Reads blocks until the test is over and appends them to the waterfall files.
    read_block returns the rows, the time of each row and whether samples were lost."""
    rows = 0
    losses = 0
    end = None
    timed_out = False
    with open(run_dir / "waterfall.f32", "wb") as wf, open(run_dir / "row_times.f64", "wb") as tf:
        while True:
            block, times, loss = read_block()
            block.astype("<f4").tofile(wf)
            times.astype("<f8").tofile(tf)
            rows += len(block)
            losses += int(loss)
            now = time.monotonic()
            if end is None:
                statuses = test_statuses(broker, mark, topic, test_id)
                if any(s["test_status"] in ("TEST_COMPLETED", "TEST_FAILED") for s in statuses):
                    end = now + TAIL_S
            if end is not None and now > end:
                break
            if now > deadline:
                timed_out = True
                break
    return rows, losses, timed_out


def write_png(run_dir, meta):
    """Draws waterfall.png from the files of the run. It shows PNG_MARGIN_S before the start
    of the tsd to PNG_MARGIN_S after its end, the dashed lines are the start and the end. In
    iq mode only the band the analyzer filter passes is drawn."""
    w = meta["waterfall"]
    a = meta["analyzer"]
    p = np.fromfile(run_dir / "waterfall.f32", "<f4").reshape(w["rows"], w["bins"])
    start = datetime.datetime.fromisoformat(meta["start_time"].replace("Z", "+00:00")).timestamp()
    t = np.fromfile(run_dir / "row_times.f64", "<f8") - start
    f = w["first_bin_hz"] + w["bin_hz"] * np.arange(w["bins"])

    rows = (t >= -PNG_MARGIN_S) & (t <= meta["tsd_duration_s"] + PNG_MARGIN_S)
    bins = np.ones(w["bins"], bool)
    if a["settings"]["mode"] == "iq":
        bins = np.abs(f - a["settings"]["center_hz"]) <= a["iq_bandwidth_hz"] / 2.0
    if not rows.any():
        return
    p = p[rows][:, bins]
    t = t[rows]
    f = f[bins]

    row_step = -(-len(t) // PNG_ROWS)
    bin_step = -(-len(f) // PNG_BINS)
    n_rows = len(t) // row_step * row_step
    n_bins = len(f) // bin_step * bin_step
    p = p[:n_rows, :n_bins].reshape(n_rows // row_step, row_step, n_bins // bin_step, bin_step).max(axis=(1, 3))

    fig, ax = plt.subplots(figsize=(12, 8))
    image = ax.imshow(
        p, aspect="auto", origin="lower", interpolation="nearest", cmap="viridis",
        extent=[f[0] / 1e6, (f[n_bins - 1] + w["bin_hz"]) / 1e6, t[0], t[n_rows - 1]],
        vmin=float(np.median(p)), vmax=float(p.max())
    )
    ax.ticklabel_format(axis="x", useOffset=False)
    for y in (0.0, meta["tsd_duration_s"]):
        ax.axhline(y, color="white", linestyle="--", linewidth=0.8)
    if a["settings"]["mode"] == "iq":
        resolution = f"iq {a['sample_rate_hz'] / 1e6:g} MS/s, bin {w['bin_hz']:.4g} Hz, enbw {a['enbw_hz']:.4g} Hz"
    else:
        resolution = f"sweep, rbw {a['rbw_hz']:.4g} Hz, bin {w['bin_hz']:.4g} Hz"
    ax.set_title(f"{meta['test']} {meta['run']}, {meta['tsd']}, start {meta['start_time']}\n"
                 f"BB60D {a['serial']}, {resolution}, ref level {a['settings']['ref_level_dbm']:g} dBm", fontsize=10)
    ax.set_xlabel("frequency [MHz]")
    ax.set_ylabel("time from start_time [s]")
    fig.colorbar(image, ax=ax, label="dBm per bin")
    fig.tight_layout()
    fig.savefig(run_dir / "waterfall.png", dpi=100)
    plt.close(fig)


def run(analyzer, server, broker, config, test_dir, spec, out_dir):
    run_dir = out_dir / spec["name"]
    run_dir.mkdir()
    duration_s = write_tsd(test_dir, spec["tsd"], run_dir / "tsd.json")
    test_id = f"{test_dir.name}-{spec['name']}-{int(time.time())}"
    lead_s = config["start_ahead_s"] + LEAD_S
    start = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0) + datetime.timedelta(seconds=lead_s + 1.0)
    deadline = time.monotonic() + lead_s + 1.0 + duration_s + TIMEOUT_S
    topic = config["mqtt"]["test_log_topic"]
    a = spec["analyzer"]
    meta = {
        "test": test_dir.name,
        "run": spec["name"],
        "tsd": spec["tsd"],
        "test_id": test_id,
        "start_time": utc_string(start),
        "tsd_duration_s": duration_s,
        "analyzer": {"serial": analyzer.serial, "api_version": analyzer.api_version, "settings": a},
    }

    analyzer.level(a["ref_level_dbm"])
    if a["mode"] == "iq":
        rate, bandwidth = analyzer.start_iq(a["center_hz"], a["downsample"], a["bandwidth_hz"])
        fft_size = a["fft_size"]
        averages = a["averages"]
        row_samples = round(a["row_period_s"] * rate)
        if fft_size * averages > row_samples:
            raise RuntimeError(f"run {spec['name']}: fft_size * averages is longer than a row of {row_samples} samples")
        rows_per_block = max(1, round(BLOCK_S / a["row_period_s"]))
        buf = np.empty(rows_per_block * row_samples, np.complex64)
        window = np.blackman(fft_size).astype(np.float32)
        # 10 * log10(|x|^2) of a bb_api 32fc sample is dBm. dividing by the squared sum of
        # the window makes the bin of a tone read the power of that tone
        norm = float(window.sum()) ** 2
        enbw_bins = fft_size * float(np.sum(window ** 2)) / norm
        first_read = [True]

        def read_block():
            t0, loss = analyzer.read_iq(buf, first_read[0])
            first_read[0] = False
            x = buf.reshape(rows_per_block, row_samples)[:, :fft_size * averages].reshape(rows_per_block, averages, fft_size)
            spectrum = np.fft.fftshift(np.fft.fft(x * window, axis=2), axes=2)
            p = (np.abs(spectrum) ** 2).mean(axis=1) / norm
            times = t0 + np.arange(rows_per_block) * (row_samples / rate)
            return 10.0 * np.log10(np.maximum(p, 1e-30)), times, loss

        bins = fft_size
        bin_hz = rate / fft_size
        first_bin_hz = a["center_hz"] - rate / 2.0
        meta["analyzer"].update({
            "sample_rate_hz": rate,
            "iq_bandwidth_hz": bandwidth,
            "row_samples": row_samples,
            "window": "blackman",
            "enbw_hz": enbw_bins * bin_hz,
        })
    else:
        bins, bin_hz, first_bin_hz = analyzer.start_sweep(a["center_hz"], a["span_hz"], a["rbw_hz"], a["sweep_time_s"])
        trace_min = np.empty(bins, np.float32)
        trace_max = np.empty(bins, np.float32)

        def read_block():
            analyzer.read_sweep(trace_min, trace_max)
            return trace_max[np.newaxis, :].copy(), np.array([time.time()]), False

        meta["analyzer"].update({"rbw_hz": a["rbw_hz"], "detector": "average"})

    mark = broker.mark()
    server.send("TEST_SETUP", {"scenario_url": (run_dir / "tsd.json").as_uri(), "start_time": utc_string(start), "test_id": test_id})
    server.send("TEST_START", {"test_id": test_id})
    try:
        rows, losses, timed_out = capture(read_block, broker, mark, topic, test_id, deadline, run_dir)
    finally:
        analyzer.stop()

    statuses = test_statuses(broker, mark, topic, test_id)
    meta["test_status"] = statuses
    meta["timed_out"] = timed_out
    meta["blocks_with_lost_samples"] = losses
    meta["waterfall"] = {
        "file": "waterfall.f32",
        "row_times": "row_times.f64",
        "rows": rows,
        "bins": bins,
        "first_bin_hz": first_bin_hz,
        "bin_hz": bin_hz,
        "unit": "dBm per bin",
    }
    (run_dir / "waterfall.json").write_text(json.dumps(meta, indent=4), encoding="utf-8")
    write_png(run_dir, meta)
    with open(run_dir / "messages.jsonl", "w", encoding="utf-8") as f:
        for ts, t, payload in broker.since(mark):
            f.write(json.dumps({"topic": t, "payload": payload}) + "\n")

    last = statuses[-1]["test_status"] if statuses else "no status"
    print(f"{spec['name']}: {last}, {rows} rows, {losses} blocks with lost samples, timed out {timed_out}, {run_dir}")


def main():
    parser = argparse.ArgumentParser(description="plays the tsds of a TN6 test and records waterfalls with a BB60D")
    parser.add_argument("test_dir", type=Path, help="directory with runs.json, for example tests/tn6/wf02")
    parser.add_argument("--scgserver", type=Path, required=True, help="the scgserver program")
    parser.add_argument("--bb-api", required=True, help="the bb_api library, libbb_api.so")
    parser.add_argument("--out", type=Path, required=True, help="a directory is made in here for this invocation")
    parser.add_argument("--run", action="append", help="name of a run in runs.json, every run when left out")
    args = parser.parse_args()

    test_dir = args.test_dir.resolve()
    runs = json.loads((test_dir / "runs.json").read_text(encoding="utf-8"))["runs"]
    if args.run is not None:
        unknown = set(args.run) - {r["name"] for r in runs}
        if unknown:
            parser.error(f"no such run: {', '.join(sorted(unknown))}")
        runs = [r for r in runs if r["name"] in args.run]

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = (args.out / f"{test_dir.name}_{stamp}").resolve()
    out_dir.mkdir(parents=True)
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    scgserver = args.scgserver.resolve()
    info = {
        "scgserver_version": subprocess.run([str(scgserver), "--version"], capture_output=True, text=True).stdout.strip(),
        "commit": subprocess.run(["git", "-C", str(HERE), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
        "config": config,
    }
    (out_dir / "info.json").write_text(json.dumps(info, indent=4), encoding="utf-8")

    analyzer = Analyzer(args.bb_api)
    broker = Broker(config["mqtt"]["broker_host"], config["mqtt"]["broker_port"]).start()
    server = None
    try:
        server = Server(scgserver, config, broker, out_dir)
        for spec in runs:
            run(analyzer, server, broker, config, test_dir, spec, out_dir)
    finally:
        if server is not None:
            server.stop()
        broker.stop()
        analyzer.close()


if __name__ == "__main__":
    main()
