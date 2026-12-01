# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The versions the tool spells: the build it runs from, a declared
version (`MAJOR.MINOR[.PATCH]`) and the version a device's identity proves
(a `git describe` build identity, or a bare `MAJOR.MINOR` pair)."""

from __future__ import annotations

import os
import re
from importlib.metadata import PackageNotFoundError, version as _installed_version
from typing import Optional, Tuple

from nxs._generated_constants import NxsDriverImage



def _installed() -> str:
    """The installed wheel's version, `0.0.0+source` in a checkout."""
    try:
        return _installed_version("aliensense-nxs")
    except PackageNotFoundError:
        return "0.0.0+source"


#: The tool's version, which the package names `nxs.__version__`. Every reader takes it from here at its call.
VERSION = _installed()
#: The release every contract carries, `MAJOR.MINOR` of the product version.
RELEASE = f"{NxsDriverImage.NXS_MAJOR}.{NxsDriverImage.NXS_MINOR}"
#: The release as four bytes in one u32, MAJOR, MINOR and PATCH from the low
#: byte up, then 0: a device's `RELEASE` cell and a Context record's `RELEASE`.
RELEASE_VALUE = (NxsDriverImage.NXS_MAJOR | (NxsDriverImage.NXS_MINOR << 8)
                 | (NxsDriverImage.NXS_PATCH << 16))
#: The first release of the interface this tool speaks, MAJOR and MINOR. A pod
#: of its MAJOR below it, release 1.0, 1.1 or 1.2, speaks an earlier interface:
#: it serves no `RELEASE` cell, its firmware version stands in, and `nxs
#: compose` upgrades it.
CURRENT_INTERFACE = (1, 3)


def tool_version() -> str:
    """This tool's version, the one its release's assets carry."""
    from nxs.version import VERSION

    return str(VERSION).split("+", 1)[0].lstrip("v")


def release_parts(value: int) -> tuple:
    """A `RELEASE` value's (MAJOR, MINOR, PATCH)."""
    return value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF


def release_text(value: int) -> str:
    """A `RELEASE` value as text, `0x000301` as `1.3.0`."""
    return ".".join(str(part) for part in release_parts(value))


def reads_release(value: int, own: int = RELEASE_VALUE) -> bool:
    """Whether a host of release `own` reads a device of release `value`:
    one MAJOR, at any MINOR and PATCH, since a MINOR only grows the layout."""
    return release_parts(value)[0] == release_parts(own)[0]


def is_later_release(value: int, own: int = RELEASE_VALUE) -> bool:
    """Whether a device of release `value` runs a later release of the
    MAJOR of `own`, one a host of `own` reads and never flashes down."""
    return reads_release(value, own) and release_parts(value) > release_parts(own)


def spoken_layouts(own: int = RELEASE_VALUE) -> str:
    """The clause after a refused release that names the releases a host
    of release `own` speaks: its MAJOR, and its own release in full."""
    return (f"a layout this nxs does not speak (it speaks release {release_parts(own)[0]}.x, "
            f"its own {release_text(own)})")


def is_earlier_interface(value: int) -> bool:
    """Whether a `RELEASE` value is an earlier interface's: MAJOR 1 with a
    MINOR below 3, release 1.0, 1.1 or 1.2."""
    major, minor, _ = release_parts(value)
    return major == CURRENT_INTERFACE[0] and minor < CURRENT_INTERFACE[1]


def earlier_interface_text(value: int) -> str:
    """An earlier interface's release as a line names it, `release 1.2, an
    earlier interface`."""
    major, minor, _ = release_parts(value)
    return f"release {major}.{minor}, an earlier interface"


_DEVICE_VERSION_RE = re.compile(
    r"v?(\d+)\.(\d+)(?:\.(\d+))?"
    r"(?:$|-dirty$|-\d+-g[0-9a-f]+(?:-dirty)?$)")


def git_version() -> str:
    """Commit the tool runs from: live `git describe` in a source checkout,
    else the value baked into the wheel, else empty."""
    import subprocess

    pkg_dir = os.path.dirname(os.path.abspath(__file__))
    try:
        out = subprocess.run(
            ['git', '-C', pkg_dir, 'describe', '--tags', '--match', 'v*',
             '--always', '--dirty'],
            capture_output=True, text=True, timeout=2)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        from nxs._build_info import BUILD_GIT_VERSION
        return BUILD_GIT_VERSION
    except ImportError:
        return ''


def parse_version(text: str) -> tuple:
    """'1.2' / '1.2.3' → a 3-tuple with missing parts zeroed."""
    parts = str(text).split(".")
    if not 2 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"bad version {text!r} (expected MAJOR.MINOR[.PATCH])")
    nums = [int(p) for p in parts] + [0]
    return tuple(nums[:3])


def parse_device_version(text) -> Optional[Tuple[int, int, int]]:
    """Version triple proven by a device identity string, or None. Accepts a
    bare "MAJOR.MINOR" pair and a `git describe` build identity; a prerelease
    tag or a bare SHA proves None. Never raises."""
    m = _DEVICE_VERSION_RE.match(str(text))
    if m is None:
        return None

    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def device_proves_patch(text) -> bool:
    """Whether a device identity string pins its patch component: a bare
    "MAJOR.MINOR" pair does not, a full build identity does."""
    m = _DEVICE_VERSION_RE.match(str(text))

    return m is not None and m.group(3) is not None


def device_runs(identity, want: tuple) -> Optional[bool]:
    """Whether a device identity runs version `want`, at the precision the
    identity proves: True/False for a bare pair or a full build identity,
    None when it proves nothing."""
    ver = parse_device_version(identity)
    if ver is None:
        return None
    n = 3 if device_proves_patch(identity) else 2
    return ver[:n] == tuple(want)[:n]


def tool_build() -> Optional[str]:
    """The build this wheel was packed from (`git describe` at the release
    build, `nxs/_build_info.py`); None in a source checkout, which carries
    no such record."""
    try:
        from nxs._build_info import BUILD_GIT_VERSION
    except ImportError:
        return None
    return BUILD_GIT_VERSION or None


def release_tag(version: str) -> str:
    """The tag a tool version was cut from: X.Y.Z is vX.Y.Z, X.Y.ZrcN is
    vX.Y.Z-rcN; ValueError for anything else."""
    m = re.match(r"^(\d+\.\d+\.\d+)(?:rc(\d+))?$", version)
    if m is None:
        raise ValueError(f"not a release version: {version}")
    return f"v{m.group(1)}" + (f"-rc{m.group(2)}" if m.group(2) else "")


def tool_base_version() -> Optional[str]:
    """The release this tool is, as a bare M.N.P; None in a source checkout."""
    base = str(VERSION).split("+", 1)[0].lstrip("v").split("rc", 1)[0]
    return base if base and base != "0.0.0" else None


def tool_build_identity() -> Optional[str]:
    """The build identity the firmware built with this wheel carries: the
    wheel's own build record (`vX.Y.Z-rcN-<count>-g<sha>` on a build between
    tags, the tag on a release build), else the tag its version names
    (`vX.Y.Z-rcN`); None in a source checkout, which records no build."""
    if tool_base_version() is None:
        return None
    if (build := tool_build()) is not None:
        return build
    try:
        return release_tag(str(VERSION).split("+", 1)[0].lstrip("v"))
    except ValueError:
        return None
