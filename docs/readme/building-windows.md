# BUILDING ON WINDOWS

MSVC, meson and vcpkg. The options these commands pass are in
[build-options.md](build-options.md).

## vcpkg

Pick a location, `C:\tools` works, and install it from its git repository. This is
unironically the official method.

~~~bat
git clone https://github.com/microsoft/vcpkg.git
cd vcpkg
.\bootstrap-vcpkg.bat
~~~

Put the vcpkg directory on `PATH`. Then, from the root of this repository, `vcpkg install`
reads `vcpkg.json` and writes the dependencies into `vcpkg_installed`.

## Debug build

From the project root:

~~~bat
meson setup build-msvc -DSSG:have_usrp=true -DSSG:use_oneapi=true -Dcmake_prefix_path=%cd%\vcpkg_installed\x64-windows
meson compile -C build-msvc
~~~

The build copies `mosquitto.dll` and the dlls it loads from `vcpkg_installed` next to the
executables, the same way it copies the uhd and libusb ones, so the programs start from a
plain shell. A debug build takes them from `debug/bin`, a release build from `bin`,
because the two hold libraries built against different runtimes. `cmake_prefix_path` has
to name the `vcpkg_installed/x64-windows` directory and nothing else.

`tools/build.py` builds the configurations in `tools/build_configs.py` the same way, see
[tools/README.md](../../tools/README.md).

## Dependency snapshot

When a new dependency is added, upload the updated `vcpkg_installed` directory to
`S:\temp\3rdparty\scg_vcpkg_deps` so that the next person does not have to build it all
again.
