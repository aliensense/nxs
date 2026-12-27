# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs install`: the order of its steps (hosts spec C5).

1. Find the release: `--from` a tarball or a bundle directory, else the kept copy, else the release page of the
   tool's version (`release.find`).
2. Check the release is the tool's version and build and serves the system this machine runs (`served`), then
   ask the license once. A refusal up to here leaves the host as it was.
3. Give back to the environment's owner each path of the tool's environment another user owns, as root's caches,
   in one privileged act (`venv`), so pip removes what it replaces. Where a package of another build changes or
   leaves, stop nxsd of an earlier install's unit, with no line, so no row it starts reads a replaced package
   (`unit.stop`). Install the family wheels, then the node
   wheels named with the ones they require, or every wheel, one line each (`wheels.install`), and every other wheel whose package another build installed, said as replaced
   (`builds`). Each wheel's commands, `nxs-camera` among them, are linked beside the `nxs` command where it runs
   from another directory than the environment's own, as pipx's `~/.local/bin`. A node whose
   binary has no build for this machine is said in one line and still installed, for composing. Then each node
   package of the kinds installed that the release does not carry leaves the tool's environment with its
   commands' links, one `uninstalled` line each (`strays`).
4. Land the manifest, the firmware, the models and the profiles under /opt/aliensense, one privileged act
   (`land`, `privileged.apply`), whose last step records the release file's sha256. A named install lands only
   where the store holds another release, and no install lands the release file that record names again.
5. Run the host's `install` program, the system package of the host package that claims this machine,
   from the bundle directory `--from` names where it holds the file, then the `install` program of every
   installed block that has one (`programs.run_installs`), the `ros2` and `gstreamer` nodes' with every wheel
   alone.
6. Install the nodes the tool builds on the machine, `ros2` then `gstreamer`, with every wheel or where named.
   Named alone with their packages installed, they read no release. A named node whose package is not
   installed takes its wheel from the release in step 3, and one whose package is installed takes none. With
   every wheel a node's program runs once, in step 5 where its block states it, else here, and a named node's
   runs here. A node's package is imported where the node runs.
7. Say each root of the current generation whose capture file names a frame library the installed host
   package lays at another path, with `nxs compose` under it (`_outdated`). Lay the shell's tab completion
   where it differs, with no line (`completion.write`).
8. Write nxsd's unit for the operator, enable it and restart nxsd on it, one privileged act (`unit.write`), so
   nxsd starts on what the steps before installed. An install of the source nodes alone, their packages
   installed, reads no release and writes neither.

`nxs compose` asks before it installs a node its declaration names (`nxs.install.offer`)."""

from __future__ import annotations

import errno
import importlib
import importlib.util
import os
import platform
import sys
import tarfile
import zipfile
from typing import Callable, Dict, List, Optional, Sequence, Set

from nxs.discovery import ASSET_NAME
from nxs.install import builds, completion, downloads, land, privileged, programs, served, strays, unit, venv
from nxs.install import wheels as tool_wheels
from nxs.install.cli import add_parser as add_install_parser
from nxs.install.cli import command as cmd_install
from nxs.install.privileged import Refused, RootRefused
from nxs.install.refusal import InstallError
from nxs.install.release import Node, find
from nxs.install.served import INSTALL
from nxs.version import tool_version

#: The families the family wheels register in `nxs.families`, each a name `nxs install` accepts and a wheel of
#: the release, installed before the node wheels.
FAMILIES = ("camera", "personality", "sensor")
#: The release's node of ROS 2, its own wheel: ROS 2 and the camera node package `nxs_ros2` built in it.
ROS2 = "ros2"
#: The release's node of GStreamer, its own wheel: the element `nxssrc` built from the sources it carries.
GSTREAMER = "gstreamer"
#: The nodes `nxs install` builds on the machine, each a name that alone reads no release: `ros2`, then
#: `gstreamer`. Each installs after the steps, with every wheel or where it is named.
SOURCE_NODES = (ROS2, GSTREAMER)
#: The machines a node wheel carries a build of its binaries for, each a directory of its package.
MACHINES = ("aarch64", "x86_64")
#: The assets tarballs the downloads directory keeps one of.
ASSETS_GLOB = ASSET_NAME.replace("<version>", "*")


def asset_name(version: str) -> str:
    return ASSET_NAME.replace("<version>", version)


def run(names: Sequence[str] = (), source: Optional[str] = None, assume_yes: bool = False,
        say: Callable[[str], None] = print, retry: Optional[str] = None) -> None:
    """Install the release's wheels `names` take with the ones they require, every wheel with none named, in the
    order of steps the module names, then the nodes the tool carries as source (`_source_nodes`), which named
    alone with their packages installed read no release. `retry` is the command the license's refusal names, the
    install's own where none is given. InstallError, RootRefused and Refused name what refuses."""
    wheels = [name for name in names if name not in SOURCE_NODES or not _has_package(name)]
    if names and not wheels:
        _source_nodes(names, say)
        return
    found = find(source, fetch=True)
    nodes = _taken(found, wheels, assume_yes, retry or " ".join(["nxs install", *names, "--yes"]))
    _replace(found, nodes, say)
    forget_packages()
    if not wheels or not land.holds(found):
        _landed(found, say)
    programs.run_installs(say, source, leave=SOURCE_NODES if names else ())
    _source_nodes(names, say)
    _outdated(say)
    completion.write()
    unit.write(say)


def _outdated(say: Callable[[str], None]) -> None:
    """Each root of the current generation whose capture file names a frame library the installed host
    package lays at another path, said with `nxs compose` under it, the refusal nxsd's load and `nxs up` give
    it (`holder_roots.outdated_roots`). Before the boot a compose stopped for, the generation that waits for
    it is judged, since that boot runs it."""
    from nxs import generations, holder_roots

    for finding in holder_roots.outdated_roots(generations.waiting()):
        say(str(finding))


def _replace(found, nodes: Sequence[Node], say: Callable[[str], None]) -> None:
    """The wheels of `nodes`, and of each node of `found` another build installed, into the tool's environment
    once its paths are given back to its owner (`venv.give_back`), then the node packages the release does not
    carry uninstalled. nxsd stops first where a package is replaced or uninstalled (`unit.stop`)."""
    leaving = strays.strays(found.nodes, nodes, found.version)
    replacing = builds.other_builds(found)
    venv.give_back(say)
    if replacing or leaving:
        unit.stop(say)
    _wheels(found, [*nodes, *(found.nodes[slug] for slug in sorted(replacing) if found.nodes[slug] not in nodes)],
            say, replacing)
    strays.uninstall(leaving, say)


def _taken(found, names: Sequence[str], assume_yes: bool, retry: str) -> List[Node]:
    """The wheels of `found` the install takes, every wheel where `names` names none, once the release reads as
    this tool's and serves this machine (`served.refuse_unserved`), is kept for compose's question on an offline
    machine too, and its license is accepted. InstallError names a name no wheel answers to, with the release's
    wheels and the source nodes."""
    found.check()
    unknown = next((name for name in names if found.node(name) is None), None)
    if unknown is not None:
        raise InstallError(f"no node {unknown} in the release {found.version} (its nodes: "
                           f"{', '.join(sorted({*found.nodes, *SOURCE_NODES}))})", "nxs install")
    nodes = found.named(names) if names else [found.nodes[slug] for slug in sorted(found.nodes)]
    served.refuse_unserved(found, nodes)
    downloads.keep(found.path, asset_name(tool_version()), ASSETS_GLOB)
    _accepted(found.license, assume_yes, retry)
    return nodes


def _accepted(text: Optional[str], assume_yes: bool, retry: str) -> None:
    """The license `text` accepted once, by `assume_yes` or by the person at the terminal; nothing for a
    release with none or one accepted before. InstallError where neither gives it."""
    if not text or os.path.exists(os.path.join(land.ROOT, land.LICENSE_MARKER)) or assume_yes:
        return
    print(text)
    if not sys.stdin.isatty():
        raise InstallError("the license needs your yes", retry)
    if input("Accept the license? [y/N] ").strip().lower() not in ("y", "yes"):
        raise InstallError("the license is not accepted", retry)


def _wheels(found, nodes: Sequence[Node], say: Callable[[str], None], replacing: Set[str]) -> None:
    """The wheels of `nodes` into the tool's environment, the family wheels first, those of `replacing` said as
    replaced (`builds.other_builds`), then each node whose binary has no build for this machine said in one
    line."""
    if not nodes:
        return
    tool_wheels.install(found, sorted(nodes, key=lambda node: (node.slug not in FAMILIES, node.slug)), say,
                        replacing)
    machine = platform.machine()
    for node in _unbuilt(found, nodes, machine):
        say(f"{node.slug} {node.version} carries no build for {machine}, installed for composing")


def _unbuilt(found, nodes: Sequence[Node], machine: str) -> List[Node]:
    """The nodes of `nodes`, by slug, whose wheel carries builds of its binaries and none for `machine`."""
    unbuilt = []
    with tarfile.open(found.path) as tar:
        for node in sorted(nodes, key=lambda n: n.slug):
            package = "aliensense_nxs_" + node.slug.replace("-", "_")
            with zipfile.ZipFile(tar.extractfile(node.member)) as wheel:
                builds = {parts[1] for parts in (name.split("/") for name in wheel.namelist())
                          if len(parts) > 2 and parts[0] == package and parts[1] in MACHINES}
            unbuilt += [node] if builds and machine not in builds else []
    return unbuilt


def _landed(found, say: Callable[[str], None]) -> None:
    """The release's files landed under /opt/aliensense in one privileged act, then said in one line; the line
    alone where this very release file landed whole before (`land.landed`), by this tool or by the one command
    a refusal named. InstallError with the act's one command where no terminal can ask for root."""
    if not land.landed(found):
        said: List[str] = []
        applied = privileged.apply(land.land(found, say), said.append)
        if not applied.done:
            raise InstallError(said[0], applied.command)
    say(f"installed the assets {found.version} under {land.ROOT}")


def _source_nodes(names: Sequence[str], log: Callable[[str], None]) -> None:
    """The nodes the tool builds on the machine, `ros2`, then `gstreamer`, each the body of its block's `install`
    program, which refuses where the node is named and the host has no frames for it. A node `names` names runs
    here, named. With none named, a node runs here only where no block's program ran it (`_ran_as_block`). A
    node's package is imported only where the node runs (`_program`)."""
    for node in SOURCE_NODES:
        if node in names or (not names and not _ran_as_block(node)):
            install = _program(node)
            if install is not None:
                install(log, named=bool(names))


def _has_package(node: str) -> bool:
    """Whether the source node `node`'s package is installed."""
    return importlib.util.find_spec(f"aliensense_nxs_{node}") is not None


def _program(node: str) -> Optional[Callable[..., None]]:
    """The body of the source node `node`'s `install` program, from its package; None where the package is not
    installed."""
    if not _has_package(node):
        return None
    return importlib.import_module(f"aliensense_nxs_{node}.install").install


def _ran_as_block(node_type: str) -> bool:
    """Whether `programs.run_installs` ran the node's `install` program: an installed wheel's entry point names
    its block, and the block states one."""
    from nxs import blocks

    return callable(getattr(blocks.find(node_type), "install", None))


def forget_packages() -> None:
    """Forget what the tool read of the installed packages: the entry points and roots, and the family and
    physics modules and the descriptions read from them (`discovery.forget_modules`)."""
    from nxs import discovery, packages

    importlib.invalidate_caches()
    packages.reset_cache()
    discovery.forget_modules()


def typed_profile(text: str, host: str) -> str:
    """A rig profile's text with its host node typed as `host`'s package (`land.typed`), every installed host
    package's type an owner type (`discovery.hosts.installed`)."""
    from nxs.discovery import hosts

    return land.typed(text, host, set(hosts.installed()))


# ── the release compose's question reads ─────────────────────────────

class Release:
    """The release compose's question reads (`nxs.install.offer`): the tarball `release.find` read, and the node
    of it that offers a type."""

    def __init__(self, found) -> None:
        self._found = found

    def check(self) -> None:
        """InstallError where the tarball is not this tool's release (`release.Release.check`)."""
        self._found.check()

    def offering(self, node_type: str) -> Optional[Node]:
        """The node whose entry point offers `node_type`; None for none."""
        return next((n for n in self._found.nodes.values() if node_type in n.types), None)

    @property
    def version(self) -> Optional[str]:
        return self._found.version

    @property
    def nodes(self) -> Dict[str, Node]:
        return self._found.nodes


def release(log: Callable[[str], None] = print, fetch: bool = True) -> Release:
    """The release compose's question reads: the kept copy of this tool's, else the one fetched from the release
    page and kept, where `fetch` allows (`release.find`). InstallError where none reads."""
    del log  # `find` says its `fetching` line itself.
    return Release(find(None, fetch))


def _host_package():
    """The package of the host that claims this machine (`discovery.hosts.claiming`) where it lists the `install`
    program; None otherwise."""
    from nxs.discovery import hosts

    found = hosts.claiming()
    return found if found is not None and INSTALL in found.program_names() else None


def install_kernel_package(source: Optional[str] = None, log: Callable[[str], None] = print) -> None:
    """`nxs host run install`: the `install` program of the host the tool runs on, the one `nxs install` runs
    (`host.roles.install_program`), its system package from the bundle directory `source` names or its release
    page. InstallError where its package runs no `install` program, and where the program refuses."""
    from nxs.host import roles
    from nxs.owner import Run

    package = _host_package()
    if package is None:
        raise InstallError("this host's package runs no install program, so it names no kernel package",
                           "nxs describe host")
    if (code := roles.install_program(package)(Run(resource=None, value=0), package, log, source)) < 0:
        raise InstallError(f"{package.name}: its install program refused with {errno.errorcode.get(-code, code)}",
                           "nxs install")


def runs_kernel_package() -> bool:
    """Whether the host package that claims this machine runs an `install` program."""
    return _host_package() is not None


# ── the command line ─────────────────────────────────────────────────────

def _refuse(prefix: str, fact: str, *alternatives: str, say: Optional[Callable[[str], None]] = None) -> None:
    """`fact` after `prefix`, the command's head, and bare where `prefix` is empty, as a declaration's refusal
    prints; each alternative on a line of its own under it. To `say`, an action's answer, else on stderr as
    `nxs install` prints it."""
    head = f"{prefix}: " if prefix else ""
    text = "\n".join([f"{head}{fact}", *(f"  - {alt}" for alt in alternatives)])
    if say is None:
        print(text, file=sys.stderr)
    else:
        say(text)


def attempt(step: Callable[[], None], say: Optional[Callable[[str], None]] = None) -> int:
    """Run an install step: 0 when it ran, 1 with its refusal said, to `say` where an action runs the step."""
    try:
        step()
    except InstallError as exc:
        _refuse("nxs install", str(exc), *exc.alternatives, say=say)
        return 1
    except (RootRefused, Refused, tarfile.TarError, OSError) as exc:
        _refuse("nxs install", str(exc), say=say)
        return 1
    return 0


def is_path(argument: str) -> bool:
    """Whether an argument of `nxs install` names a directory or a file on disk: a path that exists or one with
    a separator. A node's name or type carries neither, and the source nodes and the families are names
    whatever directory of that name the shell stands beside (`./ros2` names the directory)."""
    if argument in (*SOURCE_NODES, *FAMILIES):
        return False
    return os.path.exists(argument) or "/" in argument or os.sep in argument


__all__ = ["FAMILIES", "ROS2", "Release", "add_install_parser", "attempt", "cmd_install",
           "forget_packages", "install_kernel_package", "is_path", "release", "run", "runs_kernel_package",
           "tool_version", "typed_profile"]
