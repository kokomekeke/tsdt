# TOOLS

The programs here are not built with the project, they are the things used to run it
and check it. One of them lives on the share rather than in the repository.

## build.py

Builds and packages the configurations listed in `build_configs.py`. Each one has a
unique name, the platform it is for, every meson option it sets, and the files that go
into a package. A new configuration is a new entry in that list.

~~~bash
python tools/build.py -b msvc-debug-usrp     # incremental build
python tools/build.py -p msvc-release-usrp   # clean build, then a package folder
python tools/build.py -a msvc-release-usrp   # the same, zipped
~~~

- `-b`, `--build` builds in `build-<config>`. It sets the directory up when it is missing
  and sets it up again when the configuration changed. It replaces `meson compile`.
- `-p`, `--package` removes `build-<config>`, builds it, and makes
  `package/<utc time>_<config>` with `bin/`, the whole `assets` folder and `build-info.json`.
- `-a`, `--archive` is `--package` that leaves only `package/<utc time>_<config>.zip`.

`bin/` gets exactly the `files` of the configuration, the dlls the programs need on
windows among them.

Every build writes `build-info.json` into its build directory: the commit, the compiler,
the resolved options and the dependency versions.

Before building, every `wrap-git` in `subprojects` is compared with its checkout. A
checkout at another commit is brought to the wrap's revision with
`meson subprojects update`, and the build directory is set up again. A checkout with local
changes stops the build.

On windows the paths on `S:` need the drive to be opened first.
On linux the share is expected at `/mnt/largeshare`, and every configuration with the Sidekiq radio

## rsg-harness

The conformance harness for the SISI interface, a binary with the json schemas it checks
against. It is on the share:

~~~
largeshare/temp/sisi/rsg-harness
~~~

It used to be committed under `assets/rsg-harness` and was removed from the history, so a
clone does not have it.

## mosquitto broker

A broker in a container, for running `scgserver` and `scgcommander` against something.

~~~bash
cd mosquitto-broker
docker compose up
~~~

Anonymous, on 1883, no TLS. `mosquitto_pub -t test/topic -m "hello world"` is enough to
see that it is up.

## mqtt client mocker

`mqtt_client_mocker` is a python client that sends and reads the messages of the
protocol, with a streamlit interface. It was written to try the message flow without the
server. [Its own README](mqtt_client_mocker/README.md) has the details.

## linux build container

`docker` holds the Dockerfile and the compose file for a container that builds the
project on linux, for when the host does not have the dependencies.
