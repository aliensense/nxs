# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The NXS Pod's firmware build: the pinned build, else the tool's release
where the store holds it."""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from nxs.personality import firmware_store as store
from nxs import version as tool


@dataclass(frozen=True)
class Build:
    """A firmware build: its image's CRC-32, its name and its file."""

    crc: int
    name: str
    path: Path


def build_of(pin, where: Optional[Path] = None) -> Optional[Build]:
    """The build the firmware pin `pin` names, else the tool's release, among the images of `where` (the
    assets' store for None); None where it holds neither.

    A pin names the image of its version alone, never the release. The release is the image of
    the tool's own version that carries the tool's build, else one of that version that carries
    none. A build is the identity its image's banner carries, which the pod serves once it runs
    the image, and its CRC-32 is that text's: an image whose banner names none gives no build."""
    found = _image(pin, where if where is not None else Path(store.FIRMWARE_DIR))
    name = store.image_identity(found[1]) if found is not None else None
    if name is None:
        return None

    return Build(zlib.crc32(name.encode("ascii")), name, found[1])


def unbuilt(pin) -> Optional[Tuple[str, Path]]:
    """The version and the image the firmware pin `pin` names, else the tool's release, where that
    image's banner names no build, so no flash step can name it; None where the store holds no
    such image, and where the image names its build (`build_of`)."""
    found = _image(pin, Path(store.FIRMWARE_DIR))
    if found is None or store.image_identity(found[1]) is not None:
        return None

    return found


def _image(pin, where: Path) -> Optional[Tuple[str, Path]]:
    """The version `pin` names, else the tool's own, and the image of it among those of `where`: for the
    release, the one that carries the tool's build, else one that carries none. None where it holds none."""
    version = pin or tool.tool_base_version()
    if version is None:
        return None
    try:
        path = store.find_image(str(where), version, None if pin else tool.tool_build_identity())
    except FileNotFoundError:
        return None

    return version, Path(path)
