# RSG protocol harness

One static binary that checks an RSG against the SISI command sequence on Ubuntu 24. No Docker, Postgres, or Keycloak. Copy this directory onto the machine, point the RSG at the broker, and run it. Send back the zip it prints.

## Ports

The binary listens on every interface:

| Port | What |
|---|---|
| 1883 | MQTT, anonymous, no TLS. The RSG subscribes to `cmd/tms` and publishes `tm/sg` and `tm/sg/test`. |
| 8090 | HTTP. The RSG downloads the scenario and its RID files from the URL in `TEST_SETUP`. |

Open both in the firewall. `scenario_url` is this machine's LAN IPv4. Pass `--advertise <ip>` when the address it picks is the wrong one.

## Run

```bash
./rsg-harness
```

That gives the RSG five minutes (`--prepare 5m`) to fetch the scenario and report `TEST_READY`. The test is scheduled that far ahead. Step lengths stay in the scenario file; this program does not change them. If `TEST_READY` has not arrived when the scheduled start passes, the run fails and does not start.

```bash
./rsg-harness --prepare 5m --scenario l1-jamming-urban
```

`--scenario` is the file name in `scenarios/` without `.json`. Edit those files (or replace them) and run again. A file that does not parse fails before `TEST_SETUP`, and the error is in the report.

`--tolerance` (default 5s) is how far `TEST_RUNNING`, `TEST_COMPLETED`, and the interference window may sit from the schedule.

## Vehicle logger

Off unless you pass a receiver:

```bash
./rsg-harness --vdl 192.168.1.50:10110 --vdl-profile generic
```

`--vdl-profile` is `generic` (NMEA only) or `ublox`. `--ublox-configure` writes the u-blox detection messages into the receiver's RAM; leave it off unless you want that.

## What to send back

The program prints a PASS/FAIL line per check and the path of `rsg-harness-<timestamp>.zip`. That zip is the whole run: the checklist, every MQTT payload, every scenario and RID download, and the log of what the harness decided. Exit status is 0 only when every check passed.
