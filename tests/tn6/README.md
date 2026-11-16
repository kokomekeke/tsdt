# TN6 TESTS

The tests of the TN6 plan that are done with the radios and a Signal Hound BB60D: RF-01,
WF-02, WF-03 and WF-04. Each one is a directory of tsds and rids, and `capture.py` plays
them through `scgserver` and records the radio output as a waterfall.

All of them use `config.json` and transmit on channel 0 of `r0`, handler `A1` of the
Sidekiq `B15Y`. The analyzer is connected there and nowhere else. Every rid sets
`gains_db` to 10 on both channels, except WF-03, which sets 47 on channel 0.

`start_ahead_s` is 15 s. Configuring the Sidekiq takes 6 to 9 s on the stage machine, a
part whose pipeline starts later than that plays late. Steps that configure the radio
differently are 15 s apart at least, so each of them is its own part with its own lead.

## Running

On the stage machine, with Spike closed, since the analyzer can only be opened by one
program at a time.

~~~bash
python tests/tn6/capture.py tests/tn6/wf02 \
    --scgserver build-sidekiq/scgserver \
    --bb-api /usr/lib/libbb_api.so \
    --out ~/tn6
~~~

`--run <name>` does only the named run of `runs.json`, and can be given more than once.

The broker named in `config.json` runs inside the script, on port 18830, so no mosquitto
is needed and nothing else on the network sees the commands. The server runs in the
output directory and leaves its log there.

## A test directory

| file | what it is |
|---|---|
| `runs.json` | the runs, each a tsd and the analyzer settings it is recorded with |
| `tsd-*.json` | the tsds. a step names its rid by file name, the script makes it an absolute url |
| `rid-*.json` | the rids |

Analyzer settings of a run:

| key | mode | what it is |
|---|---|---|
| `mode` | | `iq` streams samples and computes the spectra here, `sweep` lets the analyzer sweep |
| `center_hz` | both | centre of the capture |
| `ref_level_dbm` | both | reference level, gain and attenuation are automatic |
| `downsample` | iq | the 40 MS/s stream is divided by this, a power of 2 |
| `bandwidth_hz` | iq | filter of the stream, has to fit the decimated rate |
| `fft_size` | iq | bins of a row |
| `averages` | iq | spectra averaged into a row, taken from the start of the row |
| `row_period_s` | iq | time between rows |
| `span_hz` | sweep | width of the sweep |
| `rbw_hz` | sweep | resolution bandwidth |
| `sweep_time_s` | sweep | time the analyzer spends on one sweep, one sweep is one row |

## What a run writes

`<out>/<test>_<utc time>/` has `info.json` with the scgserver version, the commit and the
config, `scgserver.log`, and a directory per run:

| file | what it is |
|---|---|
| `waterfall.f32` | float32 little endian, row major, `rows` x `bins`, dBm per bin |
| `row_times.f64` | float64 little endian, utc epoch seconds of each row |
| `waterfall.json` | rows, bins, frequency of the first bin, bin width, analyzer settings, every test status |
| `waterfall.png` | the waterfall from 2 s before the tsd to 2 s after it, in iq mode only the band the analyzer filter passes. each pixel is the maximum of the rows and bins it covers, the dashed lines are the start and the end of the tsd |
| `tsd.json` | the tsd that was sent |
| `messages.jsonl` | everything the server published during the run |

~~~python
import json, numpy as np
m = json.load(open("waterfall.json"))
w = m["waterfall"]
power = np.fromfile("waterfall.f32", "<f4").reshape(w["rows"], w["bins"])
times = np.fromfile("row_times.f64", "<f8")
freqs = w["first_bin_hz"] + w["bin_hz"] * np.arange(w["bins"])
~~~

In iq mode a bin reads the power of a tone in it. The power density of noise is the bin
minus `10 * log10(enbw_hz)`, with `enbw_hz` from the analyzer section of `waterfall.json`.
This relies on `10 * log10(I^2 + Q^2)` of a bb_api 32 bit float sample being dBm, which is
worth checking once against a known tone. In sweep mode a bin is the power in `rbw_hz`.
No cable or attenuator loss is taken off anywhere.

The rows start before the test does. `start_time` and the `TEST_RUNNING` status in
`waterfall.json` put the scenario on the time axis. The row times come from the clock of
the pc, through the api in iq mode and from the script in sweep mode.

## The tests

### RF-01, SSR1 and SSR33

| run | what it shows |
|---|---|
| `coverage` | a sweep of 1150 to 1610 MHz while the radio is retuned to one carrier after the other, a 4 s cw every 20 s: 1176.45, 1207.14, 1227.60, the glonass G2 channels k = -7, 0, +6, 1268.52, 1278.75, 1561.098, 1575.42 and the glonass G1 channels k = -7, 0, +6 |
| `tuning` | a cw at L1 stepped by 1 kHz every 2 s, five steps, with bins of about 10 Hz |
| `bandwidth` | noise 10 kHz, 1 MHz and 20 MHz wide at L1 |

### WF-02, SSR29, SSR30 and SSR34

| run | what it shows |
|---|---|
| `types` | cw, noise, a chirp and a pulse one after the other, then the parameters one at a time: cw power in 10 dB steps of `power_dbm`, noise 1, 5 and 10 MHz wide, a cw of 0.5 s and one of 1.5 s |
| `chirp-slow` | 1 MHz in 1 s, 1 MHz/s, rows of 10 ms |
| `chirp-fast` | 20 MHz in 1 ms, then 1568 to 1578 MHz in 0.5 ms, both 20 MHz/ms, rows of 50 us |

Start and stop of a chirp are `center_frequency_hz` -/+ `span_hz` / 2, the slope is
`span_hz` / `sweep_time_s`.

### WF-03, SSR35

One run per band, `l1`, `g1` and `b1i`. Noise 20 MHz wide on the centre of the band,
`power_dbm` stepped from -34 to -84 by 10, every 3 s, then 3 s of nothing for the noise
floor of the analyzer. Channel 0 runs at `gains_db` 47. The NV100 datasheet gives a tx gain
range of 0 to 48 dB and a typical output of +5 dBm. The analyzer reference level is
+10 dBm so the strongest step does not overload it.

`power_dbm` is the level relative to full scale, it is not calibrated to the power at the
radio output, see `TsdTransform.cpp`. The test shows the density measured at each step,
which is what has to cover -100 to -50 dBm/Hz. At gain 47 the strongest step comes out
around -79 dBm/Hz. A Sidekiq on its own cannot reach -50 dBm/Hz over 20 MHz, that part
needs the amplifier chain, and the analyzer then needs an attenuator in front of it, it
takes +20 dBm at most.

### WF-04, SSR32

One run, `dynamics`. The type changes every 5 s, cw, noise, chirp, pulse, while a gain
update moves the gain of the channel from 0 up to 20 dB over 10 s and back down to 0 over
the next 10 s, in 0.25 s steps. Then 5 s of nothing, then a cw stepped down by 10 dB of
output every 3 s.

## Known problems

The signal status goes to `none` for a moment between two sources that follow each other
without a gap.
