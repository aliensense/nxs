# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The runner libraries the families bring (ADR 0047): a family's import
names the shared library that runs the blocks of its kinds, and the kernel
keeps the list."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Tuple

from nxs import packages

#: The runner libraries the families named, in their order, each once, with the family that named it.
_LIBRARIES: Dict[Path, Tuple[str]] = {}


def library(path) -> None:
    """Record `path` as the runner library of the family that registers
    (`packages.registrant`). A path another family named stays that
    family's (`packages.held_elsewhere`)."""
    family = packages.registrant()
    if not packages.held_elsewhere(_LIBRARIES, Path(path), family):
        _LIBRARIES[Path(path)] = (family,)


def libraries() -> Tuple[Path, ...]:
    """The runner libraries the families named, in the order they named
    them, every family imported first (`packages.load_families`)."""
    packages.load_families()
    return tuple(_LIBRARIES)


def forget(family: str) -> None:
    """Drop every runner library `family` named (`packages.drop`)."""
    packages.drop(family, _LIBRARIES)


__all__ = ["forget", "libraries", "library"]
