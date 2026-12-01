# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The ROS 2 package `nxs_ros2`, the camera node nxsd runs per link, the
encoded node and the Foxglove launch, which the wheel carries as source:
the `ros2` node of `nxs install` builds it with colcon and records the ROS 2
environment it built in, and `nxs ros2 --package` builds it and prints the
setup file that puts it on the ament path. The nodes link libnxs where the
tool keeps it and the host's image_transport, so the binary is built where it
runs, one prefix per distribution under the operator's data directory. A
build runs again only when the sources, the tool's version, the libnxs it
links, the headers it includes, or the optional packages the ament path
lacks change, the library and the headers by their content. What the
build shares with the `gstreamer` node's is `nxs.camera.node_build`'s."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional

from nxs.camera import node_build
# The ROS 2 packages the H.264 copy and the Foxglove launch need: the build
# goes on without them and leaves both out (`extras.ros2_costs`).
from nxs.extras import OPTIONAL_ROS_PACKAGES

PackageError = node_build.PackageError

PACKAGE = "nxs_ros2"
#: The header of libnxs's C ABI, as a program includes it: the camera node's, and one of the operator's own.
C_ABI_HEADER = "redbrain/nxs/nxs.h"
#: The ROS 2 packages the build needs.
ROS_PACKAGES = ("image_transport",)
COLCON_PACKAGE = "python3-colcon-common-extensions"
#: The C++ compiler the node is built with, by the commands that name one and the package that installs it.
COMPILERS, COMPILER_PACKAGE = ("c++", "g++"), "g++"
#: The build's load on a host that runs cameras beside it: one package at a time, two compile jobs.
BUILD_WORKERS, BUILD_MAKEFLAGS = "1", "-j2"
#: The file in the prefix naming what its build was made from.
STAMP = "nxs_ros2.stamp"
#: The file beside it naming the optional packages the build's ament path
#: lacked, one a line: a build runs again when the set changes.
LACKS = "nxs_ros2.lacks"
#: The `ros2` node's record beside the builds: the ROS 2 environment its
#: install built in, which `nxs compose` writes into nxsd's unit.
RECORD = "node.json"
#: The version the source's package.xml carries until the build writes the tool's.
SOURCE_VERSION = "<version>0.0.0</version>"
#: The node, as `nxs.camera.node_build` takes it: its sources under `sdk/ros2/nxs_ros2/`, marked by their
#: package.xml.
NODE = node_build.SourceNode(name="ros2", tree="ros2", package=PACKAGE, marker="package.xml", subject=PACKAGE,
                             header=C_ABI_HEADER, tools=((COMPILERS, COMPILER_PACKAGE), (("colcon",), COLCON_PACKAGE)),
                             modules={})


def shared() -> node_build.Shared:
    """The camera family's sources the camera node builds beside its own: the owner side of the frames port,
    which it serves its link's frames through. The camera family's wheel carries them, which the node's wheel
    requires."""
    from nxs.camera.sources import SHARED

    return SHARED


def prefix(environ: Mapping[str, str]) -> Path:
    """Where the build of the sourced distribution lands."""
    return node_build.build_root(NODE, environ) / environ.get("ROS_DISTRO", "ros2")


def install_prefix(environ: Mapping[str, str]) -> Path:
    """The ament prefix the build of the sourced distribution installs."""
    return prefix(environ) / "install"


def ament_marker(prefix: str, package: str = PACKAGE) -> Path:
    """The file of the ament index of `prefix` that says it installs `package`."""
    return Path(prefix) / "share" / "ament_index" / "resource_index" / "packages" / package


def ament_prefix(package: str, environ=None) -> Optional[str]:
    """The ament prefix that installs `package`, from `AMENT_PREFIX_PATH`; None where no prefix on the path
    carries it."""
    environ = os.environ if environ is None else environ
    for found in (environ.get("AMENT_PREFIX_PATH") or "").split(os.pathsep):
        if found and ament_marker(found, package).is_file():
            return found
    return None


def built(environ: Mapping[str, str]) -> bool:
    """Whether the sourced distribution's prefix holds a build of the package."""
    return ament_marker(str(install_prefix(environ))).is_file()


def current(environ: Mapping[str, str]) -> bool:
    """Whether the sourced distribution's build is this tool's: its stamp
    (`STAMP`) is the one a build by this tool writes now (`stamp`). A
    missing stamp is no build of this tool's."""
    now = stamp()
    return now is not None and _read(prefix(environ) / STAMP) == now


def stamp() -> Optional[str]:
    """The stamp a build by this tool writes now: its sources, its version,
    and the libnxs it links and the headers it includes (`node_build.digest`).
    None where it builds nothing here."""
    from nxs._generated_constants import NXS_VERSION

    try:
        return node_build.digest(NODE, [NXS_VERSION], *node_build.linked(NODE), shared=shared())
    except PackageError:
        return None


def record_path(environ: Optional[Mapping[str, str]] = None) -> Path:
    """The `ros2` node's record for the operator whose environment is `environ`."""
    return node_build.build_root(NODE, os.environ if environ is None else environ) / RECORD


def write_record(environment: Mapping[str, str]) -> None:
    """Record the ROS 2 environment the `ros2` node's install built in."""
    path = record_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"environment": dict(environment)}, indent=2, sort_keys=True) + "\n")


def recorded(path: Optional[Path] = None) -> Optional[Dict[str, str]]:
    """The ROS 2 environment the `ros2` node's install recorded, at `path` where it is given, else at this
    operator's record (`record_path`); None where the node is not installed or its record names no
    distribution."""
    try:
        doc = json.loads((record_path() if path is None else path).read_text())
    except (OSError, ValueError):
        return None
    environment = doc.get("environment") if isinstance(doc, dict) else None
    if not isinstance(environment, dict) or not all(isinstance(v, str) for v in environment.values()):
        return None
    return dict(environment) if environment.get("ROS_DISTRO") and environment.get("AMENT_PREFIX_PATH") else None


def missing(environ: Mapping[str, str], which: Callable[[str], Optional[str]] = shutil.which,
            run=subprocess.run) -> List[str]:
    """The packages to install before the build (`node_build.missing`): the
    C++ compiler, colcon, and the required ROS 2 packages the ament path
    lacks (`ROS_PACKAGES`, never `OPTIONAL_ROS_PACKAGES`)."""
    distro = environ.get("ROS_DISTRO", "<distro>")
    ros = [apt_name(name, distro) for name in ROS_PACKAGES if ament_prefix(name, environ) is None]
    return node_build.missing(NODE, which, run, extra=ros)


def apt_name(package: str, distro: str) -> str:
    """The apt package of the ROS 2 package `package` for `distro`:
    `ros-jazzy-image-transport` for `image_transport`."""
    return f"ros-{distro}-{package.replace('_', '-')}"


def lacks(environ: Mapping[str, str]) -> List[str]:
    """The optional packages (`OPTIONAL_ROS_PACKAGES`) the ament path does
    not hold, by their ROS names."""
    return [name for name in OPTIONAL_ROS_PACKAGES if ament_prefix(name, environ) is None]


def build(environ: Optional[Mapping[str, str]] = None, run=subprocess.run,
          which: Callable[[str], Optional[str]] = shutil.which, out=sys.stderr, *, source_step: str) -> Path:
    """Build the package for the sourced distribution unless the prefix holds
    this build already: its stamp and the optional packages the ament path
    lacks (`LACKS`) both unchanged. The setup file that sources it. colcon's
    lines go to `out`. `source_step` is the host's step that sources its ROS 2
    (the `ros2` node's `cli.source_step`), named where the shell sourced none. The build runs one package at a time with two compile jobs
    (`BUILD_WORKERS`, `BUILD_MAKEFLAGS`), so the camera nodes that run
    beside it keep their CPU.

    Raises:
        PackageError: No ROS 2 is sourced, a package the build needs is
            missing (with the install line), or colcon failed.
    """
    environ = dict(os.environ if environ is None else environ)
    if not environ.get("AMENT_PREFIX_PATH") or not environ.get("ROS_DISTRO"):
        raise PackageError(f"{PACKAGE} builds for a sourced ROS 2, and this shell has none\n  - {source_step}")
    lacking = missing(environ, which, run)
    if lacking:
        raise node_build.needs(NODE, lacking)
    from nxs._generated_constants import NXS_VERSION

    source = node_build.source_dir(NODE)
    root = prefix(environ)
    linked = node_build.linked(NODE)
    setup = root / "install" / "setup.bash"
    stamp = node_build.digest(NODE, [NXS_VERSION], *linked, shared=shared())
    absent = "".join(f"{name}\n" for name in lacks(environ))
    if setup.is_file() and _read(root / STAMP) == stamp and _read(root / LACKS) == absent:
        return setup
    staged = root / "src" / PACKAGE
    shutil.rmtree(staged, ignore_errors=True)
    shutil.copytree(source, staged)
    manifest = staged / "package.xml"
    # A package version is M.N.P: a release candidate builds as its release.
    manifest.write_text(manifest.read_text().replace(
        SOURCE_VERSION, f"<version>{NXS_VERSION.split('rc')[0]}</version>"))
    argv = ["colcon", "--log-base", str(root / "log"), "build", "--base-paths", str(root / "src"),
            "--build-base", str(root / "build"), "--install-base", str(root / "install"),
            "--merge-install", "--parallel-workers", BUILD_WORKERS,
            "--cmake-args", "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_TESTING=OFF",
            *node_build.cmake_args(*linked), *node_build.shared_args(shared())]
    done = run(argv, cwd=str(root), env={**environ, "MAKEFLAGS": BUILD_MAKEFLAGS}, stdout=out, stderr=out,
               check=False)
    if done.returncode != 0:
        # `nxs install` discards colcon's lines: the step prints the compiler's from colcon's log.
        raise PackageError(f"colcon did not build {PACKAGE} (exit {done.returncode})\n"
                           f"  - cat {root / 'log' / 'latest_build' / PACKAGE / 'stderr.log'}")
    (root / STAMP).write_text(stamp)
    (root / LACKS).write_text(absent)
    return setup


def _read(path: Path) -> Optional[str]:
    try:
        return path.read_text()
    except OSError:
        return None
