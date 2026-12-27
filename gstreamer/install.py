# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The `gstreamer` node's `install` program, on a host whose frames come through a frame library: the element
`nxssrc` built from its sources in `nxs_gst/` with CMake, against the host's GStreamer development files and the
libnxs the tool loads, after one apt step for the build's packages the host lacks. The plugin lands in the
operator's own plugin directory, `~/.local/share/gstreamer-1.0/plugins`, which GStreamer reads for every pipeline
with no variable set.

A build runs again only when the sources, the tool's version, the libnxs and the camera library it links, the
headers it includes or the host's GStreamer change, the libraries and the headers by their content. What the build
shares with the `ros2` node's is `nxs.camera.node_build`'s.

GStreamer scans a plugin directory's subdirectories too, so a link or a directory named `nxs` beside the plugin
would register a second plugin of that name. Each install removes a link there and leaves `libgstnxs.so` the one
plugin named `nxs`."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional
from nxs.store import load_yaml

from nxs import blocks
from nxs.camera import node_build
from nxs.host.package import HostPackage
from nxs.install.refusal import InstallError
from nxs.version import tool_version

PackageError = node_build.PackageError

#: The node's own directory: its facts, and the element's sources in `nxs_gst/`.
PACKAGE_DIR = Path(__file__).resolve().parent
FACTS = load_yaml((PACKAGE_DIR / "node.yaml").read_text())
NAME = str(FACTS["type"])
#: The plugin's file: GStreamer names the plugin `nxs` by it.
PLUGIN = str(FACTS["plugin"])
#: The oldest GStreamer the element builds against.
FLOOR = str(FACTS["gstreamer"])
#: The element the plugin registers.
ELEMENT = "nxssrc"
#: The name GStreamer would read a second `nxs` plugin under, as a subdirectory of the plugin directory.
LINK = "nxs"
AGAIN = f"nxs install {NAME}"
#: The camera ABI's header the element includes, which the wheel carries beside libnxs.
CAMERA_ABI_HEADER = "redbrain/nxs/nxs_camera.h"
#: The GStreamer development files the element builds against, by pkg-config module, and the package that
#: installs each.
GST_MODULES = {"gstreamer-1.0": "libgstreamer1.0-dev", "gstreamer-base-1.0": "libgstreamer1.0-dev",
               "gstreamer-video-1.0": "libgstreamer-plugins-base1.0-dev",
               "gstreamer-allocators-1.0": "libgstreamer-plugins-base1.0-dev"}
#: The tools the build runs, each by the commands that name it, and the package that installs it.
BUILD_TOOLS = ((("cmake",), "cmake"), (("c++",), "g++"))
#: The file beside the build naming what it was made from and the GStreamer it was made for.
STAMP = "nxs_gst.stamp"
#: The encoder program the build makes beside the element, and the directory of the build's root it lands in.
ENCODER = "nxs-encoder"
ENCODER_DIR = "bin"
#: The most lines of a failed build step's output its refusal carries, and the lines that state an error: the
#: compiler's and the linker's `error:`, CMake's `CMake Error`.
ERROR_LINES = 8
ERROR = re.compile(r"error:|^CMake Error")
#: The node as `nxs.camera.node_build` builds it: its sources `nxs_gst/`, marked by their CMakeLists.txt.
NODE = node_build.SourceNode(name=NAME, tree="gstreamer", package="nxs_gst", marker="CMakeLists.txt",
                             subject=ELEMENT, header=CAMERA_ABI_HEADER, tools=BUILD_TOOLS, modules=GST_MODULES)


def install(say: Callable[[str], None], named: bool) -> None:
    """Install the node, its start said in one line and its end in another: the build's packages the host
    lacks (`_build_packages`), then the element built and installed for the operator (`build`). A host whose
    frames come through no frame library, or a machine no host package claims, installs nothing, a refusal
    where the node is `named`. InstallError where the node cannot install."""
    lacks = _lacks_frames(_claiming())
    if lacks is not None:
        if named:
            raise InstallError(f"{lacks}, so the {NAME} node has no frames to hand on", "nxs install")
        return
    say(node_build.building_line(NODE))
    try:
        _build_packages()
        version = build(out=subprocess.DEVNULL)
    except PackageError as exc:
        raise InstallError(exc.fact, *exc.steps) from None
    say(node_build.installed_line(NODE, tool_version(), f"GStreamer {release_of(version)}"))


def build(environ: Optional[Mapping[str, str]] = None, run=subprocess.run,
          which: Callable[[str], Optional[str]] = shutil.which, out=sys.stderr) -> str:
    """Build the element and install its plugin unless this build is installed already, leaving it the one
    plugin named `nxs`; the GStreamer it is built for. CMake's lines go to `out`.

    Raises:
        PackageError: A package the build needs is missing (with the install line), the host's GStreamer is
            older than the floor, no libnxs is installed, or CMake failed.
    """
    environ = dict(os.environ if environ is None else environ)
    version = _buildable(run, which)
    from nxs._generated_constants import NXS_VERSION

    from nxs.camera.sources import SHARED

    root, plugins = node_build.build_root(NODE, environ), plugin_dir(environ)
    linked = node_build.linked(NODE)
    digest = node_build.digest(NODE, [NXS_VERSION, version], *linked, shared=SHARED)
    if not (plugins / PLUGIN).is_file() or (_record(root / STAMP) or {}).get("digest") != digest:
        _cmake(root, plugins, NXS_VERSION, linked, run, environ, out)
        (root / STAMP).write_text(json.dumps({"digest": digest, "gstreamer": version}) + "\n")
    link = plugins / LINK
    if link.is_symlink():
        link.unlink()
    return version


def installed(environ: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """The GStreamer the installed plugin was built for, `1.24.2`; None where no plugin of this node's build is
    installed."""
    environ = os.environ if environ is None else environ
    record = _record(node_build.build_root(NODE, environ) / STAMP)
    if record is None or not (plugin_dir(environ) / PLUGIN).is_file():
        return None
    return str(record.get("gstreamer") or "") or None


def state() -> Optional[Dict[str, object]]:
    """The node on this host as `nxs describe host` reads it: whether `nxssrc` is installed, and the GStreamer it
    is built for; None where no host package claims this machine or its host names no frame library."""
    if _lacks_frames(_claiming()) is not None:
        return None
    version = installed()

    return {"installed": False} if version is None else {"installed": True, "gstreamer": version}


def page_line(node: Mapping[str, object]) -> str:
    """The text of the node's row on the host page from its `state`: whether `nxssrc` is installed, and the GStreamer
    series it is built for."""
    if not node["installed"]:
        return "not installed"

    return f"nxssrc installed for GStreamer {release_of(str(node['gstreamer']))}"


def encoder_path(environ: Mapping[str, str]) -> Path:
    """Where the build puts the encoder program."""
    return node_build.build_root(NODE, environ) / ENCODER_DIR / ENCODER


def plugin_dir(environ: Mapping[str, str]) -> Path:
    """The operator's own GStreamer plugin directory, which GStreamer reads beside the system's."""
    return node_build.data_dir(environ) / "gstreamer-1.0" / "plugins"


def gstreamer_version(run=subprocess.run) -> Optional[str]:
    """The host's GStreamer as pkg-config names it, `1.24.2`; None where pkg-config finds none."""
    try:
        done = run(["pkg-config", "--modversion", next(iter(GST_MODULES))], capture_output=True, text=True,
                   check=False)
    except OSError:
        return None
    return (done.stdout.strip() or None) if done.returncode == 0 else None


def release_of(version: str) -> str:
    """A GStreamer version as its release series: `1.24` of `1.24.2`."""
    return ".".join(version.split(".")[:2])


def _build_packages() -> None:
    """The build's packages its probe misses (`node_build.missing`), in one apt step as root where the host has
    apt and dpkg (`node_build.install_packages`). Elsewhere the build names what it misses itself."""
    if node_build.has_apt():
        lacking = node_build.missing(NODE)
        node_build.install_packages(NODE, lacking, lacking, AGAIN)


def _buildable(run, which: Callable[[str], Optional[str]]) -> str:
    """The host's GStreamer, where the build's packages are in place and it is the floor or later.
    PackageError otherwise."""
    lacking = node_build.missing(NODE, which, run)
    if lacking:
        raise node_build.needs(NODE, lacking)
    version = gstreamer_version(run)
    if version is None:
        raise PackageError(f"pkg-config names no version of {next(iter(GST_MODULES))}")
    if _series(version) < _series(FLOOR):
        raise PackageError(f"{ELEMENT} builds against GStreamer {FLOOR} or later, and this host has {version}\n"
                           f"  - {AGAIN}")
    return version


def _cmake(root: Path, plugins: Path, version: str, linked, run, environ: Mapping[str, str], out) -> None:
    """CMake's configure, build and install of the element under `root`, its plugin into `plugins` and the encoder
    program into `root`'s `ENCODER_DIR`, built with the camera family's owner side of the frames port. PackageError
    at the first step that fails."""
    from nxs.camera.sources import SHARED

    build_dir = root / "build"
    shutil.rmtree(build_dir, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    steps = [["cmake", "-S", str(node_build.source_dir(NODE)), "-B", str(build_dir), "-DCMAKE_BUILD_TYPE=Release",
              f"-DNXSSRC_VERSION={version}", f"-DNXS_ENCODER_DIR={root / ENCODER_DIR}",
              *node_build.cmake_args(*linked), *node_build.shared_args(SHARED)],
             ["cmake", "--build", str(build_dir)],
             ["cmake", "--install", str(build_dir), "--prefix", str(plugins)]]
    for argv in steps:
        done = run(argv, env=environ, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
        if out != subprocess.DEVNULL:
            out.write(done.stdout or "")
        if done.returncode != 0:
            raise _refused(done.returncode, argv[1], build_dir, done.stdout or "")


def _refused(code: int, step: str, build_dir: Path, printed: str) -> PackageError:
    """The refusal of the build step `step` that exited `code`, with the error lines it printed (`_errors`)."""
    fact = f"cmake did not build {ELEMENT} (exit {code} at {step}); its build is under {build_dir}"
    said = _errors(printed)
    if said:
        fact += ", and it printed:" + "".join(f"\n    {line}" for line in said)

    return PackageError(fact)


def _errors(printed: str) -> List[str]:
    """The last `ERROR_LINES` lines of a failed step's output that state an error, else its last lines."""
    lines = [line.rstrip() for line in printed.splitlines() if line.strip()]
    errors = [line for line in lines if ERROR.search(line)]

    return (errors or lines)[-ERROR_LINES:]


def _claiming() -> Optional[HostPackage]:
    """The host package whose block claims this machine (`blocks.claiming`), None where no host's block does."""
    block = blocks.claiming()
    laws = block.describe().laws if block is not None else None

    return laws if isinstance(laws, HostPackage) else None


def _lacks_frames(host) -> Optional[str]:
    """Why this machine hands the node no frames: no host package claims it, or its host names no frame library;
    None where its host names one."""
    if host is None:
        return "no host package claims this machine"

    return f"the {host.name} host names no frame library" if host.frames() is None else None


def _series(version: str) -> tuple:
    return tuple(int(part) for part in version.split(".")[:2])


def _record(path: Path) -> Optional[Dict[str, object]]:
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None
