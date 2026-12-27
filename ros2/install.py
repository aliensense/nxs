# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The `ros2` node's `install` program, on a host whose frames come through
a frame library, where nxsd runs the `nxs_ros2` camera node per camera link.

The host is the host block that claims the machine (`blocks.claiming`),
and ROS 2's recipe is the `ros2.yaml` its package ships, else the node's
own, Ubuntu's, in `node.yaml`.

1. ROS 2 where the recipe's setup file is absent and the shell sourced
   none: the apt source package for the OS release's codename and the
   distribution's packages, or the operator's command the recipe names.
2. The camera node's build packages the build's probe misses, where the
   host has apt, then the optional Foxglove ones the ament path lacks.
3. The camera node built in that ROS 2 (`ros2_package.build`), and the
   ROS environment it built in recorded, which each consumer row of the
   node carries.

Each refusal names `nxs install` to run next: the program runs before the
`gstreamer` node's, and an install of every node makes one it ended early
whole. With no node named, a host whose package names no ROS 2, in a shell
that sourced none, is no refusal: one line says the node is not installed
and how to install it, and the install goes on to the `gstreamer` node."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

import yaml
from nxs.store import load_yaml

from nxs import blocks, extras
from nxs.camera import node_build
from nxs.install import downloads
from nxs.install import privileged as root
from nxs.install.privileged import RootRefused
from nxs.install.refusal import InstallError
from nxs.version import tool_version

from . import ros2_package

#: The node's name, as `nxs install` takes it.
NAME = "ros2"
#: The file that names the OS release's codename (`UBUNTU_CODENAME`, else `VERSION_CODENAME`).
OS_RELEASE_FILE = "/etc/os-release"
#: The node's own ROS 2 recipe, Ubuntu's, for a host whose package ships none.
RECIPE = load_yaml((Path(__file__).resolve().parent / "node.yaml").read_text())["ros2"]
#: The file a host package ships its own ROS 2 recipe in, beside its `host.yaml`.
HOST_RECIPE = "ros2.yaml"
#: Each key of a ROS 2 recipe and what it holds: one text, else a list of words.
RECIPE_KEYS = {"setup": str, "source": str, "packages": list, "build": list, "optional": list, "command": list,
               "installer": list}
#: The environment a sourced ROS 2 distribution sets, in the record's order: the two every sourced shell has,
#: then the ones the shell sets (a workspace overlay, the middleware, the discovery).
ROS_ENVIRONMENT_REQUIRED = ("ROS_DISTRO", "AMENT_PREFIX_PATH")
ROS_ENVIRONMENT_KEYS = ROS_ENVIRONMENT_REQUIRED + (
    "ROS_VERSION", "ROS_PYTHON_VERSION", "PYTHONPATH", "LD_LIBRARY_PATH", "COLCON_PREFIX_PATH",
    "RMW_IMPLEMENTATION", "ROS_DOMAIN_ID", "ROS_LOCALHOST_ONLY", "ROS_AUTOMATIC_DISCOVERY_RANGE",
    "ROS_STATIC_PEERS", "ROS_DISCOVERY_SERVER", "ROS_SUPER_CLIENT", "FASTRTPS_DEFAULT_PROFILES_FILE",
    "FASTDDS_DEFAULT_PROFILES_FILE", "FASTDDS_BUILTIN_TRANSPORTS", "CYCLONEDDS_URI")


def install(say: Callable[[str], None], named: bool) -> None:
    """Install the node, its build's start said in one line and its end in
    another, and in a third the Foxglove packages its ROS 2 lacks. A machine no host package claims, and a host
    that names no frame library, installs nothing, a refusal where the node
    is `named`. A host whose package names no ROS 2, in a shell that sourced
    none, installs nothing either: a refusal where the node is `named`, else
    one line that names the install's next step (`_not_installed`).
    InstallError where the node cannot install."""
    host = _framed_host(named)
    if host is None:
        return
    row = recipe(host)
    shell = ros_environment()
    if not named and not shell and not _names_ros2(host):
        say(_not_installed(_no_distro(host, row, host.release()), row))
        return
    distro = _distro(host, row, shell)
    try:
        _ros2(host, row, distro, say, sourced=bool(shell))
    except RootRefused as exc:
        raise InstallError(f"the {NAME} node's packages: {exc}", "nxs install") from exc
    environ = _environ(row, distro, shell)
    say(node_build.building_line(ros2_package.NODE))
    _build(row, distro, environ, say)
    ros2_package.write_record(ros_environment(environ))
    say(node_build.installed_line(ros2_package.NODE, tool_version(), distro))
    lacking = ros2_package.lacks(environ)
    if lacking:
        say(f"{NAME}: the camera node is built without {', '.join(lacking)}: {extras.ros2_costs(lacking)} "
            f"on this host")


def _framed_host(named: bool):
    """The host block that claims the machine, where its package names a frame library; else None, and
    InstallError naming what it lacks where the node is `named`."""
    host = _host()
    if host is not None and host.frames() is not None:
        return host
    if named:
        lacks = f"the {host.name} host names no frame library" if host is not None else (
            "no host package claims this machine")
        raise InstallError(f"{lacks}, so the {NAME} node has nothing to install", "nxs install")
    return None


def _build(row: Mapping[str, Any], distro: str, environ: Dict[str, str], say: Callable[[str], None]) -> None:
    """The camera node built in the ROS 2 of `environ` (`ros2_package.build`), after the build packages of
    recipe `row` its probe misses where the host has apt. InstallError where a step refuses."""
    try:
        if node_build.has_apt():
            _build_packages(row, distro, environ, say)
        ros2_package.build(environ, out=subprocess.DEVNULL, source_step=_source_step(row))
    except ros2_package.PackageError as exc:
        raise InstallError(exc.fact, *exc.steps) from None


def state() -> Optional[Dict[str, object]]:
    """The node on this host as the host page reads it: whether its install
    recorded a ROS 2 environment, its distribution, and whether the camera
    node is built there."""
    found = ros2_package.recorded()
    built = {"distro": found["ROS_DISTRO"], "built": ros2_package.built({**os.environ, **found})} if found else None
    host = _host()
    if host is None or host.frames() is None:
        return None
    return {"installed": False} if built is None else {"installed": True, **built}


def page_line(node: Mapping[str, Any], lacking: Sequence[str] = ()) -> str:
    """The text of the node's row on the host page from its `state` and the Foxglove packages its ROS 2 lacks
    (`lacks`): whether it is installed, for which distribution, whether the camera node is built, and
    what a build without those packages leaves out."""
    if not node["installed"]:
        return "not installed"
    line = f"installed for {node['distro']}" + ("" if node["built"] else ", its camera node not built")

    return line + (f", without {', '.join(lacking)} ({extras.ros2_costs(lacking)})" if lacking else "")


def lacks() -> List[str]:
    """The Foxglove packages the ROS 2 environment the install recorded
    lacks (`ros2_package.lacks`): the camera node is built without them.
    Empty where no environment is recorded."""
    recorded = ros2_package.recorded()
    return [] if recorded is None else ros2_package.lacks({**os.environ, **recorded})


def recipe(host) -> Mapping[str, Any]:
    """ROS 2's recipe on `host`: the `ros2.yaml` its package ships, else the node's own (`RECIPE`).
    InstallError, naming the file, where the package's does not read as YAML or is of another shape
    (`_misshapen`)."""
    path = Path(host.directory) / HOST_RECIPE
    if not path.is_file():
        return RECIPE
    try:
        found = load_yaml(path.read_text())
    except yaml.YAMLError as exc:
        raise InstallError(f"{path}: does not read as YAML: {str(exc).splitlines()[0]}",
                           "correct it, then nxs install") from None
    why = _misshapen(found)
    if why is not None:
        raise InstallError(f"{path}: {why}", "correct it, then nxs install")

    return found


def _misshapen(found: Any) -> Optional[str]:
    """Why `found`, a recipe as YAML reads it, is no ROS 2 recipe: no mapping, a key no recipe takes or a key
    that holds another shape than `RECIPE_KEYS` states. None for a recipe, a key that holds null included."""
    if not isinstance(found, dict):
        return f"not a mapping of the keys {', '.join(RECIPE_KEYS)}"
    for key, value in found.items():
        if key not in RECIPE_KEYS:
            return f"names {key!r}, and a ROS 2 recipe takes {', '.join(RECIPE_KEYS)}"
        if value is not None and not _holds(value, RECIPE_KEYS[key]):
            return f"{key} is {value!r}, and it takes " + ("one text" if RECIPE_KEYS[key] is str else "a list of words")
    return None


def _holds(value: Any, kind: type) -> bool:
    """Whether `value` is one text where `kind` is `str`, else a list of texts."""
    return isinstance(value, str) if kind is str else isinstance(value, list) and all(
        isinstance(word, str) for word in value)


def ros_environment(environ=None) -> Dict[str, str]:
    """The ROS 2 environment a shell carries, by key in the record's order;
    empty when the shell sourced no distribution."""
    environ = os.environ if environ is None else environ
    if any(not environ.get(key) for key in ROS_ENVIRONMENT_REQUIRED):
        return {}
    # A record holds one line per value: a value with a line break has no form there.
    return {key: environ[key] for key in ROS_ENVIRONMENT_KEYS
            if environ.get(key) and "\n" not in environ[key]}


def os_codename(path: str = OS_RELEASE_FILE) -> Optional[str]:
    """The codename of the OS release the host runs, `noble`; None where
    the file names none."""
    try:
        text = Path(path).read_text()
    except OSError:
        return None
    fields = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    value = fields.get("UBUNTU_CODENAME") or fields.get("VERSION_CODENAME") or ""
    return value.strip().strip('"') or None


def _host():
    """The host package of the host block that claims this machine, None where none claims it."""
    host = blocks.claiming()
    laws = host.describe().laws if host is not None else None

    return laws if hasattr(laws, "frames") else None


def _releases(host) -> Mapping[str, Any]:
    """The OS releases the host's system package serves, each with the ROS 2 it runs; none for no package."""
    found = host.system_package()

    return dict(found.releases or {}) if found is not None else {}


def _formatted(words, distro: str, codename: str = "") -> List[str]:
    """Each word of a recipe's list with the distribution and the codename in its holes."""
    return [str(word).format(distro=distro, codename=codename) for word in words or ()]


def _setup(row: Mapping[str, Any], distro: str) -> Optional[str]:
    """The setup file of the distribution `distro` the recipe names, None for none."""
    return str(row["setup"]).format(distro=distro) if row.get("setup") else None


def _source_step(row: Mapping[str, Any]) -> str:
    """The step that sources the host's ROS 2, the distribution unnamed where the setup file's path holds one."""
    return f"source {_setup(row, '<distro>') or '/opt/ros/<distro>/setup.bash'}"


def _distro(host, row: Mapping[str, Any], shell: Optional[Dict[str, str]]) -> str:
    """The ROS 2 distribution the node builds in: the one the shell sourced,
    else the one the host's system package names for the host's OS release.
    InstallError where neither names one."""
    release = host.release()
    named = (_releases(host).get(release) or {}).get("ros2") if release is not None else None
    distro = shell["ROS_DISTRO"] if shell else (str(named) if named else None)
    if distro is None:
        raise _no_distro(host, row, release)
    return distro


def _names_ros2(host) -> bool:
    """Whether the host's system package names a ROS 2 distribution for any OS release."""
    return any((row or {}).get("ros2") for row in _releases(host).values())


def _not_installed(refused: InstallError, row: Mapping[str, Any]) -> str:
    """The line of an install with no node named where the node `refused` for want of a ROS 2: the node is not
    installed, why, and the step that installs it."""
    return f"{NAME}: not installed, since {refused}: {_source_step(row)}, then nxs install {NAME}"


def _no_distro(host, row: Mapping[str, Any], release: Optional[str]) -> InstallError:
    """The refusal of a host whose system package names no ROS 2 for its OS release `release`."""
    # A host without a system package names no distribution: the shell's is the only one.
    releases = sorted(_releases(host))
    if release is None and releases:
        fact = (f"the {host.name} host's OS release does not read, and its host package names ROS 2 "
                f"per release ({', '.join(releases)})")
    else:
        fact = f"the {host.name} host package " + (
            f"names no ROS 2 for the OS release {release}" if release is not None
            else "names no ROS 2 distribution, and the shell sourced none")
    return InstallError(fact, f"{_source_step(row)}, then nxs install")


def _ros2(host, row: Mapping[str, Any], distro: str, say: Callable[[str], None], sourced: bool) -> None:
    """ROS 2 `distro` on `host` where its setup file is absent and the shell
    `sourced` none. ROS 2 is said installed once its apt step has run, or
    once the host's own command ended. InstallError names a refusal,
    RootRefused an apt step that failed."""
    setup = _setup(row, distro)
    if setup is None and not sourced:
        raise InstallError(f"the {host.name} host package names no ROS 2 install program",
                           f"{_source_step(row)}, then nxs install")
    if not sourced and not os.path.isfile(setup):
        _install_absent(host, row, distro, setup, say)


def _install_absent(host, row: Mapping[str, Any], distro: str, setup: str, say: Callable[[str], None]) -> None:
    """ROS 2 `distro` where its setup file `setup` is absent: from the apt
    source package the recipe names for the OS release's codename
    (`_install_apt`), else by the recipe's own command (`_run`)."""
    codename = os_codename()
    source = _formatted([row["source"]], distro, codename or "<codename>")[0] if row.get("source") else None
    command = _formatted(row.get("command"), distro)
    if source and codename is None:
        # The source package is built per codename: no fetch names one, and the network is no step.
        raise InstallError(f"{OS_RELEASE_FILE} names no codename", f"{_source_step(row)}, then nxs install")
    if source:
        _install_apt(row, distro, source, say)
    elif command:
        _run(command, _formatted(row.get("installer"), distro))
    else:
        raise InstallError(f"no ROS 2 {distro} at {setup}, and the {host.name} host package installs none",
                           f"install ROS 2 {distro}, then nxs install")
    say(f"installed ROS 2 {distro}")


def _install_apt(row: Mapping[str, Any], distro: str, source: str, say: Callable[[str], None]) -> None:
    """The apt source package at `source`, then the recipe's ROS 2 packages of
    `distro` from it. InstallError where the source package does not fetch."""
    name = source.rsplit("/", 1)[-1]
    try:
        deb = downloads.fetch(source, name, "", say)
    except OSError as exc:
        raise InstallError(f"{name} does not fetch: {exc}",
                           "connect the host to the network, then nxs install") from exc
    root.run(["apt-get", "install", "-y", str(deb)])
    root.run(["apt-get", "update"])
    root.run(["apt-get", "install", "-y", *_formatted(row.get("packages"), distro)])


def _run(command: List[str], installer: List[str]) -> None:
    """The operator's install command, at the terminal: its output and its
    questions are the person's. InstallError where it fails: one that does
    not run names the `installer` of its program, one that ran and failed
    names itself, then `nxs install`, since the command installs ROS 2 and
    builds no camera node, and the install it ended early lacks the nodes
    after it."""
    argv = [os.path.expanduser(word) for word in command]
    try:
        done = subprocess.run(argv, check=False)
    except OSError as exc:
        raise InstallError(f"{command[0]} does not run: {exc}", f"{' '.join(installer)}, then nxs install") from exc
    if done.returncode != 0:
        raise InstallError(f"{' '.join(command)} exited {done.returncode}",
                           f"{' '.join(command)}, then nxs install")


def _environ(row: Mapping[str, Any], distro: str, shell: Optional[Dict[str, str]]) -> Dict[str, str]:
    """The environment the build runs in: this process's where the shell
    sourced ROS 2, else this process's with the distribution's setup file
    sourced over it. InstallError where that sets no ROS 2."""
    setup = _setup(row, distro)
    environ = dict(os.environ) if shell else _sourced(setup)
    if environ is None:
        raise InstallError(f"{setup} sets no ROS 2 environment", "source it, then nxs install")
    return environ


def _build_packages(row: Mapping[str, Any], distro: str, environ: Dict[str, str],
                    say: Callable[[str], None]) -> None:
    """The camera node's build packages the recipe names that the build's own
    probe misses in `environ` (`ros2_package.missing`), in one apt step
    (`node_build.install_packages`). Then the optional ones it names that
    the ament path lacks, in a step whose failure is said and leaves the
    build to go on without them."""
    node_build.install_packages(ros2_package.NODE, _formatted(row.get("build"), distro),
                                set(ros2_package.missing(environ)), "nxs install")
    optional = _formatted(row.get("optional"), distro)
    lacking = {ros2_package.apt_name(name, distro) for name in ros2_package.lacks(environ)} if optional else set()
    if lacking & set(optional):
        try:
            root.run(["apt-get", "install", "-y", *(name for name in optional if name in lacking)])
        except RootRefused as exc:
            say(f"{NAME}: {exc}")


def _sourced(setup: Optional[str]) -> Optional[Dict[str, str]]:
    """This process's environment with the ROS 2 setup file `setup` sourced
    over it; None where the file is absent or sets no ROS 2."""
    if not setup or not os.path.isfile(setup):
        return None
    done = subprocess.run(["bash", "-c", 'source "$1" >/dev/null 2>&1 && env -0', "nxs", setup],
                          capture_output=True, check=False)
    if done.returncode != 0:
        return None
    environ = dict(line.split("=", 1) for line in done.stdout.decode(errors="replace").split("\0") if "=" in line)
    return environ if environ.get("ROS_DISTRO") and environ.get("AMENT_PREFIX_PATH") else None
