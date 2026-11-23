# SAGAX SCENARIO GENERATOR

The repository has the command line scenario generator, the Sisi generator, and tools related.
They are both here because they share the underlying engine.

| target | what it is |
|---|---|
| `scg` | records, plays back or streams a scenario described by a scenario json |
| `scgserver` | MQTT server, reads commands, prepares and plays tests, publishes status |
| `scglint` | parses and validates scenario, config, rid and tsd json, without hardware |

`tools/scgcommander` is a python terminal client that sends commands to `scgserver` through
the broker, see [tools/README.md](tools/README.md).

## Building

`tools/build.py` builds one of the named configurations in `tools/build_configs.py`, for
example `msvc-release-usrp`, `gcc-debug-sidekiq` or `sisi-release`. Each one sets every
meson option itself.

~~~bash
python tools/build.py -b msvc-debug-usrp     # incremental build in build-msvc-debug-usrp
python tools/build.py -p msvc-release-usrp   # clean build, then a package in package/
python tools/build.py -a msvc-release-usrp   # the same, zipped
~~~

On the SISI machine use:

~~~bash
python3 tools/build.py -b sisi-release
~~~

The dependencies have to be in place first, see the building documents below.
More detailed are docs below.

## Documentation

| document | what it covers |
|---|---|
| [docs/readme/building-windows.md](docs/readme/building-windows.md) | vcpkg and the msvc build |
| [docs/readme/building-linux.md](docs/readme/building-linux.md) | apt packages, oneAPI, UHD, Sidekiq, both builds |
| [docs/readme/build-options.md](docs/readme/build-options.md) | every meson option the build commands pass |
| [docs/readme/scg-cli.md](docs/readme/scg-cli.md) | `scg`, its three modes and what each writes |
| [docs/readme/scgserver.md](docs/readme/scgserver.md) | running the server and the commander against a broker |
| [docs/readme/server-config.md](docs/readme/server-config.md) | every key of a server config |
| [docs/readme/mqtt-protocol.md](docs/readme/mqtt-protocol.md) | the commands read and the messages published |
| [assets/README.md](assets/README.md) | the json files the programs ship with |
| [tools/README.md](tools/README.md) | the build script, the conformance harness, the broker container, the client mocker |
| [tests/local/README.md](tests/local/README.md) | the end to end test suite |
| [docs/public/overview.md](docs/public/overview.md) | what the pipeline is and how a scenario describes one |
| [docs/public/cdr.md](docs/public/cdr.md) | the interference generators the pipeline can build |
