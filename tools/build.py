import argparse
import configparser
import json
import logging
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from build_configs import configs

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("build")

repo_root = Path(__file__).resolve().parent.parent
package_root = repo_root / "package"

# the options meson resolves are worth keeping, but only these out of the core ones.
# the whole user section is taken, it holds the project and subproject options
core_options = [
    "buildtype",
    "optimization",
    "debug",
    "b_lto",
    "b_ndebug",
    "b_vscrt",
    "default_library",
    "prefer_static",
    "warning_level",
    "cpp_std",
    "c_std",
]

# the prebuilt dependencies are found under a root that is given as an option
dependency_roots = {
    "uhd": "UHD:SgxExtRoot",
    "boost": "Boost:SgxExtRoot",
    "libusb": "LibUSB:SgxExtRoot",
    "sidekiq": "Sidekiq:SgxExtRoot",
    "ipp": "IntelOneAPI:oneAPIDevPath",
    "mkl": "IntelOneAPI:oneAPIDevPath",
}

host_platforms = {
    "Windows": "windows",
    "Linux": "linux",
    "Darwin": "macos",
}


def run(cmd):
    logger.info("RUN: %s", " ".join(cmd))
    subprocess.run(cmd, cwd=repo_root, check=True)


def git(args, cwd):
    return subprocess.check_output(["git"] + args, cwd=cwd).decode().strip()


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, value):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        print(json.dumps(value, indent=2), file=f)
    logger.info("Wrote %s", path)


def find_config(name):
    names = [config["name"] for config in configs]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise RuntimeError(f"configuration names are not unique: {', '.join(duplicates)}")
    if name not in names:
        raise RuntimeError(f"unknown configuration {name}, the known ones are: {', '.join(names)}")

    config = configs[names.index(name)]
    host = host_platforms[platform.system()]
    if config["platform"] != host:
        raise RuntimeError(f"{name} is a {config['platform']} configuration, this host is {host}")

    return config


def update_subprojects():
    # meson fetches a wrapped subproject once and never looks at the wrap again, so a
    # changed revision would be ignored. the checkout of every wrap-git is compared with
    # its revision here, and brought to it with meson when they differ.
    # wraps of a subproject are promoted into this project's subprojects directory, they
    # are checked as well unless this project has a wrap of the same name.
    # returns whether anything was updated
    subprojects = repo_root / "subprojects"
    wraps = {}
    for path in sorted(subprojects.glob("*/subprojects/*.wrap")) + sorted(subprojects.glob("*.wrap")):
        wraps[path.stem] = path

    updated = False
    for name, path in wraps.items():
        wrap = configparser.ConfigParser()
        wrap.read(path, encoding="utf-8")
        if not wrap.has_section("wrap-git"):
            continue

        revision = wrap["wrap-git"]["revision"]
        if not re.fullmatch("[0-9a-f]{40}", revision):
            raise RuntimeError(f"{path} gives {revision} as revision, it has to be a full commit hash")

        # a subproject that is not there yet is fetched by meson setup at the revision
        checkout = subprojects / wrap["wrap-git"].get("directory", name)
        if not checkout.is_dir():
            continue
        if git(["rev-parse", "HEAD"], checkout) == revision:
            continue

        if git(["status", "--porcelain", "--untracked-files=no"], checkout):
            raise RuntimeError(f"{checkout} has local changes and its wrap asks for {revision}, commit or discard them first")

        logger.info("%s is not at %s, updating it", name, revision)
        run(["meson", "subprojects", "update", name])
        if git(["rev-parse", "HEAD"], checkout) != revision:
            raise RuntimeError(f"meson did not bring {checkout} to {revision}")
        updated = True

    return updated


def read_options(directory):
    options = {}
    for option in read_json(directory / "meson-info" / "intro-buildoptions.json"):
        if option["section"] == "user" or option["name"] in core_options:
            options[option["name"]] = option["value"]

    return options


def read_dependencies(directory, options):
    # ssg writes the versions of the prebuilt libraries, meson does not have them
    dependencies = {}
    for name, version in read_json(directory / "subprojects" / "SSG" / "dependencies.json").items():
        dependencies[name] = { "version": version }
        root = options.get(dependency_roots.get(name, ""), "")
        if root:
            dependencies[name]["root"] = root

    # the wrapped subprojects state a version of their own
    projectInfo = read_json(directory / "meson-info" / "intro-projectinfo.json")
    for subproject in projectInfo["subprojects"]:
        if subproject["version"] != "undefined":
            dependencies[subproject["descriptive_name"]] = { "version": subproject["version"] }

    return dependencies


def build(config, clean):
    # the build directory is set up when it is missing, and set up again when the
    # requested arguments differ from the ones in its build-info.json, or a subproject was
    # updated. a build directory without build-info.json had its last build fail, it is
    # set up again too
    directory = repo_root / f"build-{config['name']}"
    requested = list(config["options"])
    if config["platform"] == "windows":
        requested.append("--vsenv")

    if clean and directory.exists():
        logger.info("Removing %s", directory)
        shutil.rmtree(directory)

    updated = update_subprojects()
    infoPath = directory / "build-info.json"
    if not directory.exists():
        run(["meson", "setup", str(directory)] + requested)
    elif updated or not infoPath.is_file() or read_json(infoPath)["requested"] != requested:
        run(["meson", "setup", "--reconfigure", str(directory)] + requested)

    infoPath.unlink(missing_ok=True)
    run(["meson", "compile", "-C", str(directory)])

    meson = directory / "meson-info"
    machine = read_json(meson / "intro-machines.json")["host"]
    compiler = read_json(meson / "intro-compilers.json")["host"]["cpp"]
    options = read_options(directory)
    info = {
        "config": config["name"],
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "commit": {
            "hash": git(["rev-parse", "HEAD"], repo_root),
            "branch": git(["rev-parse", "--abbrev-ref", "HEAD"], repo_root),
            "date": git(["log", "-1", "--format=%cI"], repo_root),
            "subject": git(["log", "-1", "--format=%s"], repo_root),
            "dirty": git(["status", "--porcelain"], repo_root) != "",
        },
        "platform": {
            "name": config["platform"],
            "system": machine["system"],
            "cpu_family": machine["cpu_family"],
            "endian": machine["endian"],
            "compiler": {
                "id": compiler["id"],
                "version": compiler["version"],
            },
            "meson": read_json(meson / "meson-info.json")["meson_version"]["full"],
            "python": sys.version.split()[0],
        },
        "requested": requested,
        "options": options,
        "dependencies": read_dependencies(directory, options),
    }
    write_json(infoPath, info)

    return directory, info


def package(config, archive):
    # the package is made from a clean build. its name starts with the utc time, so that
    # packages made on different machines sort next to each other
    directory, info = build(config, clean=True)

    name = f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{config['name']}"
    packageDir = package_root / name
    binDir = packageDir / "bin"
    binDir.mkdir(parents=True)

    # an absolute entry stays as it is when joined to the build directory
    for entry in config["files"]:
        src = directory / entry
        dst = binDir / src.name
        if not src.is_file():
            raise RuntimeError(f"{src} does not exist. a path on S: needs the drive to be opened first")
        if dst.exists():
            raise RuntimeError(f"{src.name} is listed twice in {config['name']}")
        shutil.copy2(src, dst)
        logger.info("Copied %s -> %s", src, dst)

    shutil.copytree(repo_root / "assets", packageDir / "assets")
    logger.info("Copied %s -> %s", repo_root / "assets", packageDir / "assets")

    info["package"] = name
    info["contents"] = sorted(f"bin/{p.name}" for p in binDir.iterdir()) + ["assets"]
    write_json(packageDir / "build-info.json", info)

    if archive:
        path = shutil.make_archive(str(packageDir), "zip", root_dir=package_root, base_dir=name)
        shutil.rmtree(packageDir)
        logger.info("Wrote %s", path)


def main():
    parser = argparse.ArgumentParser(description="Build or package a configuration from build_configs.py")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("-b", "--build", metavar="CONFIG", help="incremental build in build-CONFIG")
    action.add_argument("-p", "--package", metavar="CONFIG", help="clean build, then a package folder in package/")
    action.add_argument("-a", "--archive", metavar="CONFIG", help="the same as --package, zipped")
    args = parser.parse_args()

    if args.build:
        build(find_config(args.build), clean=False)
    elif args.package:
        package(find_config(args.package), archive=False)
    else:
        package(find_config(args.archive), archive=True)


if __name__ == "__main__":
    main()
