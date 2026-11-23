# the configurations build.py can build and package. every name has to be unique
#
# a configuration is a dict with
#   name      the name given to build.py, <toolchain>-<type>-<features...> unless the
#             configuration is a special one. the build directory is build-<name> in the
#             repository root
#   platform  windows, linux or macos. build.py refuses a configuration made for another host
#   options   the meson setup arguments. every option of this project and of the subprojects
#             the platform uses is written out, nothing is left to a default
#   files     what goes into bin/ of a package. relative to the build directory, or
#             absolute. on windows meson.build copies the uhd, libusb and vcpkg dlls into
#             the build directory
#
# a package always gets the whole assets folder and build-info.json next to bin/

from pathlib import Path

windows_share = "S:/temp/3rdparty"
# the dependencies vcpkg installs into this repository, see docs/readme/building-windows.md
windows_vcpkg = (Path(__file__).resolve().parent.parent / "vcpkg_installed" / "x64-windows").as_posix()
linux_share = "/mnt/largeshare/temp/3rdparty"

configs = [
    {
        "name": "msvc-release-usrp",
        "platform": "windows",
        "options": [
            "--buildtype=release",
            "-Db_ndebug=true",
            "-Db_lto=true",
            "-Db_vscrt=static_from_buildtype",
            "-Dbuild_scg=true",
            "-Dbuild_scgserver=true",
            "-Dbuild_scg_lint=true",
            "-Dhave_ssp=true",
            f"-Dcmake_prefix_path={windows_vcpkg}",
            "-Ddevenv_paths=[]",
            "-DSSG:build_tests=false",
            "-DSSG:use_oneapi=true",
            "-DSSG:have_usrp=true",
            "-DSSG:have_sidekiq=false",
            f"-DIntelOneAPI:oneAPIDevPath={windows_share}/Intel oneAPI",
            "-DIntelOneAPI:StaticInstructionSet=all",
            f"-DUHD:SgxExtRoot={windows_share}/sgx-ext-20260901",
            f"-DBoost:SgxExtRoot={windows_share}/sgx-ext-20260901",
            f"-DLibUSB:SgxExtRoot={windows_share}/sgx-ext-20240726",
        ],
        "files": [
            "scg.exe",
            "scgserver.exe",
            "scglint.exe",
            "uhd.dll",
            "libusb-1.0.dll",
            "mosquitto.dll",
            "libssl-3-x64.dll",
            "libcrypto-3-x64.dll",
            "pthreadVC3.dll",
        ],
    },
    {
        "name": "msvc-debug-usrp",
        "platform": "windows",
        "options": [
            "--buildtype=debug",
            "-Db_ndebug=false",
            "-Db_lto=false",
            "-Db_vscrt=static_from_buildtype",
            "-Dbuild_scg=true",
            "-Dbuild_scgserver=true",
            "-Dbuild_scg_lint=true",
            "-Dhave_ssp=true",
            f"-Dcmake_prefix_path={windows_vcpkg}",
            "-Ddevenv_paths=[]",
            "-DSSG:build_tests=false",
            "-DSSG:use_oneapi=true",
            "-DSSG:have_usrp=true",
            "-DSSG:have_sidekiq=false",
            f"-DIntelOneAPI:oneAPIDevPath={windows_share}/Intel oneAPI",
            "-DIntelOneAPI:StaticInstructionSet=all",
            f"-DUHD:SgxExtRoot={windows_share}/sgx-ext-20260901",
            f"-DBoost:SgxExtRoot={windows_share}/sgx-ext-20260901",
            f"-DLibUSB:SgxExtRoot={windows_share}/sgx-ext-20240726",
        ],
        "files": [
            "scg.exe",
            "scg.pdb",
            "scgserver.exe",
            "scgserver.pdb",
            "scglint.exe",
            "scglint.pdb",
            "uhd.dll",
            "libusb-1.0.dll",
            "mosquitto.dll",
            f"{windows_vcpkg}/debug/bin/mosquitto.pdb",
            "libssl-3-x64.dll",
            f"{windows_vcpkg}/debug/bin/libssl-3-x64.pdb",
            "libcrypto-3-x64.dll",
            f"{windows_vcpkg}/debug/bin/libcrypto-3-x64.pdb",
            "pthreadVC3d.dll",
        ],
    },
    # uhd, boost and libusb come from the system packages on linux, their subprojects are
    # windows only
    {
        "name": "gcc-release-usrp",
        "platform": "linux",
        "options": [
            "--buildtype=release",
            "-Db_ndebug=true",
            "-Db_lto=true",
            "-Dbuild_scg=true",
            "-Dbuild_scgserver=true",
            "-Dbuild_scg_lint=true",
            "-Dhave_ssp=true",
            "-Ddevenv_paths=[]",
            "-DSSG:build_tests=false",
            "-DSSG:use_oneapi=true",
            "-DSSG:have_usrp=true",
            "-DSSG:have_sidekiq=false",
            "-DIntelOneAPI:oneAPIDevPath=/opt/intel/oneapi",
            "-DIntelOneAPI:StaticInstructionSet=all",
        ],
        "files": [
            "scg",
            "scgserver",
            "scglint",
        ],
    },
    {
        "name": "gcc-debug-usrp",
        "platform": "linux",
        "options": [
            "--buildtype=debug",
            "-Db_ndebug=false",
            "-Db_lto=false",
            "-Dbuild_scg=true",
            "-Dbuild_scgserver=true",
            "-Dbuild_scg_lint=true",
            "-Dhave_ssp=true",
            "-Ddevenv_paths=[]",
            "-DSSG:build_tests=false",
            "-DSSG:use_oneapi=true",
            "-DSSG:have_usrp=true",
            "-DSSG:have_sidekiq=false",
            "-DIntelOneAPI:oneAPIDevPath=/opt/intel/oneapi",
            "-DIntelOneAPI:StaticInstructionSet=all",
        ],
        "files": [
            "scg",
            "scgserver",
            "scglint",
        ],
    },
    # the sidekiq library is built with gcc 13, so CC and CXX have to name it in the
    # environment before the first setup, for gcc-release-sidekiq and gcc-debug-sidekiq
    {
        "name": "gcc-release-sidekiq",
        "platform": "linux",
        "options": [
            "--buildtype=release",
            "-Db_ndebug=true",
            "-Db_lto=true",
            "-Dbuild_scg=true",
            "-Dbuild_scgserver=true",
            "-Dbuild_scg_lint=true",
            "-Dhave_ssp=true",
            "-Ddevenv_paths=[]",
            "-DSSG:build_tests=false",
            "-DSSG:use_oneapi=true",
            "-DSSG:have_usrp=false",
            "-DSSG:have_sidekiq=true",
            "-DIntelOneAPI:oneAPIDevPath=/opt/intel/oneapi",
            "-DIntelOneAPI:StaticInstructionSet=all",
            f"-DSidekiq:SgxExtRoot={linux_share}/sgx-ext-20250120",
        ],
        "files": [
            "scg",
            "scgserver",
            "scglint",
        ],
    },
    {
        "name": "gcc-debug-sidekiq",
        "platform": "linux",
        "options": [
            "--buildtype=debug",
            "-Db_ndebug=false",
            "-Db_lto=false",
            "-Dbuild_scg=true",
            "-Dbuild_scgserver=true",
            "-Dbuild_scg_lint=true",
            "-Dhave_ssp=true",
            "-Ddevenv_paths=[]",
            "-DSSG:build_tests=false",
            "-DSSG:use_oneapi=true",
            "-DSSG:have_usrp=false",
            "-DSSG:have_sidekiq=true",
            "-DIntelOneAPI:oneAPIDevPath=/opt/intel/oneapi",
            "-DIntelOneAPI:StaticInstructionSet=all",
            f"-DSidekiq:SgxExtRoot={linux_share}/sgx-ext-20250120",
        ],
        "files": [
            "scg",
            "scgserver",
            "scglint",
        ],
    },
    # the sisi configurations are named after the system they are built for, not after the
    # naming rule above. both radios are in, so CC and CXX have to name gcc 13 as for
    # gcc-release-sidekiq
    {
        "name": "sisi-release",
        "platform": "linux",
        "options": [
            "--buildtype=release",
            "-Db_ndebug=true",
            "-Db_lto=true",
            "-Dbuild_scg=true",
            "-Dbuild_scgserver=true",
            "-Dbuild_scg_lint=true",
            "-Dhave_ssp=true",
            "-Ddevenv_paths=[]",
            "-DSSG:build_tests=false",
            "-DSSG:use_oneapi=true",
            "-DSSG:have_usrp=false",
            "-DSSG:have_sidekiq=true",
            "-DIntelOneAPI:oneAPIDevPath=/opt/intel/oneapi",
            "-DIntelOneAPI:StaticInstructionSet=all",
            f"-DSidekiq:SgxExtRoot={linux_share}/sgx-ext-20250120",
        ],
        "files": [
            "scg",
            "scgserver",
            "scglint",
        ],
    },
    {
        "name": "sisi-debug",
        "platform": "linux",
        "options": [
            "--buildtype=debug",
            "-Db_ndebug=false",
            "-Db_lto=false",
            "-Dbuild_scg=true",
            "-Dbuild_scgserver=true",
            "-Dbuild_scg_lint=true",
            "-Dhave_ssp=true",
            "-Ddevenv_paths=[]",
            "-DSSG:build_tests=false",
            "-DSSG:use_oneapi=true",
            "-DSSG:have_usrp=false",
            "-DSSG:have_sidekiq=true",
            "-DIntelOneAPI:oneAPIDevPath=/opt/intel/oneapi",
            "-DIntelOneAPI:StaticInstructionSet=all",
            f"-DSidekiq:SgxExtRoot={linux_share}/sgx-ext-20250120",
        ],
        "files": [
            "scg",
            "scgserver",
            "scglint",
        ],
    },
    {
        "name": "clang-release",
        "platform": "macos",
        "options": [
            "--buildtype=release",
            "-Db_ndebug=true",
            "-Db_lto=true",
            "-Dbuild_scg=true",
            "-Dbuild_scgserver=true",
            "-Dbuild_scg_lint=true",
            "-Dhave_ssp=true",
            "-Ddevenv_paths=[]",
            "-DSSG:build_tests=false",
            "-DSSG:use_oneapi=false",
            "-DSSG:have_usrp=false",
            "-DSSG:have_sidekiq=false",
        ],
        "files": [
            "scg",
            "scgserver",
            "scglint",
        ],
    },
    {
        "name": "clang-debug",
        "platform": "macos",
        "options": [
            "--buildtype=debug",
            "-Db_ndebug=false",
            "-Db_lto=false",
            "-Dbuild_scg=true",
            "-Dbuild_scgserver=true",
            "-Dbuild_scg_lint=true",
            "-Dhave_ssp=true",
            "-Ddevenv_paths=[]",
            "-DSSG:build_tests=false",
            "-DSSG:use_oneapi=false",
            "-DSSG:have_usrp=false",
            "-DSSG:have_sidekiq=false",
        ],
        "files": [
            "scg",
            "scgserver",
            "scglint",
        ],
    }
]
