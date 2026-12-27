# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A node whose package carries its sources and the host builds against libnxs:
the `ros2` node's camera node package `nxs_ros2` and the `gstreamer` node's
element `nxssrc`. Each is a `SourceNode`, the parameter of what the two
share: where its sources sit in its package, where its build lands, the libnxs
and the two include trees its build takes, the family's sources it builds beside
its own, the digest of what a build is made from,
the packages a build misses by their apt names and their install, the line
its install prints, and the state `nxs describe host` reads."""

from __future__ import annotations

import dataclasses
import hashlib
import importlib.metadata
import importlib.util
import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Collection, List, Mapping, Optional, Sequence, Tuple

#: The private tree under the include directory the platform wheel carries
#: beside libnxs: the headers both nodes compile and no program of the
#: operator's builds against. A source tree keeps them beside the frozen ones.
PRIVATE_TREE = "private"
#: The frame consumer laws' header both nodes include, in the private tree.
FRAME_CONSUMER_HEADER = "redbrain/nxs/FrameConsumer.h"
#: The entry point group a node package offers its type in (`nxs.packages.GROUP`).
NODES = "nxs.nodes"
#: The directories of a family's sources a node builds beside its own, each by the CMake variable its build
#: reads it from.
Shared = Tuple[Tuple[str, Path], ...]
#: The prefix of a refusal's line that names a command that helps.
STEP = "  - "


@dataclasses.dataclass(frozen=True)
class SourceNode:
    """A node built on the host: its `name` in the release, which is the
    type its package's `nxs.nodes` entry point offers, the node's directory in a
    source tree and its builds' under the operator's data directory
    (`tree`), the sources' own directory in the node's package (`package`) and the file
    that marks them, the name its refusals and its install line give it
    (`subject`), the frozen header its build includes, the tools it runs, each by
    the commands that name it and the package that installs it, and the
    GStreamer development files it builds against, each by its pkg-config
    module and the package that installs it."""

    name: str
    tree: str
    package: str
    marker: str
    subject: str
    header: str
    tools: Tuple[Tuple[Tuple[str, ...], str], ...]
    modules: Mapping[str, str]


class PackageError(RuntimeError):
    """A node cannot be built here: the fact, then the commands that help,
    one `  - ` line each. A fact may hold indented lines a build printed."""

    @property
    def fact(self) -> str:
        """The refusal's lines before its first command."""
        lines = str(self).split("\n")

        return "\n".join(lines[:next((i for i, line in enumerate(lines) if line.startswith(STEP)), len(lines))])

    @property
    def steps(self) -> List[str]:
        """The commands that help, in order."""
        return [line.removeprefix(STEP) for line in str(self).split("\n") if line.startswith(STEP)]


def source_dir(node: SourceNode) -> Path:
    """The node's sources: in the package of the installed node that offers
    its type (`<package of its entry point>/<package>`), else in the source
    tree beside `nxs` (`<tree>/<package>`).

    Raises:
        PackageError: No installed node package and no source tree carries the sources.
    """
    candidates = (*_packaged(node), Path(__file__).resolve().parents[2] / node.tree / node.package)
    for candidate in candidates:
        if (candidate / node.marker).is_file():
            return candidate
    raise PackageError(f"no installed {node.name} node carries the {node.package} sources "
                       f"(looked under {', '.join(map(str, candidates))})")


def _packaged(node: SourceNode) -> List[Path]:
    """The sources' place in each installed package whose `nxs.nodes` entry point offers the node's type."""
    found = []
    for entry in importlib.metadata.entry_points(group=NODES, name=node.name):
        spec = importlib.util.find_spec(entry.module)
        if spec is not None and spec.origin is not None:
            found.append(Path(spec.origin).resolve().parent / node.package)
    return found


def data_dir(environ: Mapping[str, str]) -> Path:
    """The operator's data directory: `$XDG_DATA_HOME`, else `~/.local/share`."""
    return Path(environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"))


def build_root(node: SourceNode, environ: Mapping[str, str]) -> Path:
    """Where the node's builds and its records land, under the operator's data directory."""
    return data_dir(environ) / "nxs" / node.tree


def linked(node: SourceNode) -> Tuple[Path, Path, Path]:
    """libnxs, the include directory of the node's frozen header and the
    private tree: the library the tool loads, and the two trees the wheel
    carries beside it, else the source tree's include directory for both.

    Raises:
        PackageError: No libnxs is installed for this platform.
    """
    from nxs import _libnxs

    try:
        library = _libnxs.library_path().resolve()
    except _libnxs.LibraryMissing as exc:
        steps = "".join(f"\n  - {step}" for step in _libnxs.steps())
        raise PackageError(f"{node.subject} links libnxs, and this nxs has none ({exc}){steps}") from None
    beside = library.parent / "include"
    if (beside / node.header).is_file():
        return library, beside, beside / PRIVATE_TREE
    tree = Path(__file__).resolve().parents[3] / "include"
    return library, tree, tree


def cmake_args(library: Path, include: Path, private: Path) -> List[str]:
    """The CMake arguments that name libnxs and the two include directories a build takes (`linked`)."""
    return [f"-DNXS_LIBRARY={library}", f"-DNXS_INCLUDE_DIR={include}", f"-DNXS_PRIVATE_INCLUDE_DIR={private}"]


def shared_args(shared: Shared) -> List[str]:
    """The CMake arguments that name the directories of a family's sources a node builds (`Shared`)."""
    return [f"-D{variable}={directory}" for variable, directory in shared]


def digest(node: SourceNode, versions: Sequence[str], library: Path, include: Path, private: Path,
           shared: Shared = ()) -> str:
    """What a build of the node is made from: every source file by path and
    content, its own and the family's it builds (`shared`), `versions` (the
    tool's, and the host's GStreamer for the element), and the libnxs, the
    camera library beside it, the frozen header and the frame consumer laws'
    header the build takes, each by path and content. Two builds of one
    release carry one version and may share an install path, so only the
    content tells them apart."""
    from nxs import device_library

    files = [library, library.with_name(device_library.CAMERA_LIBRARY), include / node.header,
             private / FRAME_CONSUMER_HEADER]
    h = hashlib.sha256("\n".join([*versions, *map(str, files), ""]).encode())
    for path in files:
        h.update(path.read_bytes() if path.is_file() else b"")
    for source in (source_dir(node), *(directory for _variable, directory in shared)):
        for path in sorted(p for p in source.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            h.update(str(path.relative_to(source)).encode() + b"\0" + path.read_bytes())
    return h.hexdigest()


def missing(node: SourceNode, which: Callable[[str], Optional[str]] = shutil.which, run=subprocess.run,
            extra: Sequence[str] = ()) -> List[str]:
    """The packages to install before the node's build, each once: the
    tools it runs, then `extra`, the node's own, then the GStreamer
    development files pkg-config does not find, with pkg-config itself for a
    node that builds against any."""
    out = [package for commands, package in node.tools if not any(which(command) for command in commands)]
    out += extra
    # Without pkg-config the development files cannot be found: each package that carries one is named.
    pkg_config = which("pkg-config")
    if node.modules and not pkg_config:
        out.append("pkg-config")
    out += [package for module, package in node.modules.items()
            if not pkg_config or run(["pkg-config", "--exists", module], check=False).returncode != 0]
    return list(dict.fromkeys(out))


def has_apt() -> bool:
    """Whether the host installs packages through apt and dpkg."""
    return bool(shutil.which("apt-get") and shutil.which("dpkg"))


def install_packages(node: SourceNode, listed: Sequence[str], lacking: Collection[str], again: str) -> None:
    """The packages of `listed`, the host package's for the node, that
    `lacking` names, in one apt step as root where it names any.
    PackageError naming the install to run `again` where sudo refuses it."""
    from nxs.install import privileged as root

    needed = [name for name in listed if name in lacking]
    if not needed:
        return
    try:
        root.run(["apt-get", "install", "-y", *needed])
    except root.RootRefused as exc:
        raise PackageError(f"the {node.name} node's packages: {exc}\n  - {again}") from exc


def needs(node: SourceNode, lacking: Sequence[str]) -> PackageError:
    """The refusal of a build that misses `lacking`, with the line that installs them."""
    return PackageError(f"{node.subject} needs {', '.join(lacking)} to build\n"
                        f"  - sudo apt install -y {' '.join(lacking)}")


def building_line(node: SourceNode) -> str:
    """The line the node's install prints as its build starts, so a build of minutes shows it runs."""
    return f"building {node.subject}"


def installed_line(node: SourceNode, version: str, target: str) -> str:
    """The one line the node's install prints: the node, the tool's
    `version`, and what it built for, `target`."""
    return f"installed {node.name} {version}, {node.subject} for {target}"
