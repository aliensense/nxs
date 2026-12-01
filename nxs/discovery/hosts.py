# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The host packages installed here, read through their blocks. A host's block is the one whose description
offers the machine's buses by their device's name (`Description.buses`), and its description's laws are its
package (`nxs.host.package.HostPackage`)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from nxs import blocks, packages


def installed() -> Dict[str, Any]:
    """Each installed host package by its name, in the entry points' order, once."""
    found: Dict[str, Any] = {}
    for entry in packages.entry_points():
        package = _package(blocks.find(entry.name))
        if package is not None:
            found.setdefault(package.name, package)

    return found


def claiming() -> Optional[Any]:
    """The package of the host whose block claims this machine (`blocks.claiming`); None where no block claims
    it, or where the one that does is no host's."""
    return _package(blocks.claiming())


def _package(block: Any) -> Optional[Any]:
    """The host package `block` states, None for no block or a block that is no host's."""
    described = block.describe() if block is not None else None

    return described.laws if described is not None and described.buses is not None else None
