# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The node packages in the tool's environment that the release at hand does not carry (`nxs.install.run`): the
install leaves exactly the release's node packages of the kinds it installs. A node package is a distribution
`aliensense-nxs-<slug>` with an entry point in `nxs.nodes`, a node's kind, or in `nxs.families`, a family's. Its
wheel installer's record of where it came from (`DIRECT_URL`) tells the install's own wheels from the operator's:
a package installed from a wheel file, as the install installs one, is uninstalled. One the operator installed
from a directory of their own stays. One whose distribution records neither refuses the install before any
change, the refusal naming the command that uninstalls it."""

from __future__ import annotations

import dataclasses
import importlib.metadata
import json
from typing import Callable, Iterable, List, Mapping, Optional, Sequence

from nxs import packages
from nxs.install import wheels
from nxs.install.refusal import InstallError

#: The record a wheel installer writes of where a distribution came from (PEP 610): `archive_info` for a wheel
#: file, `dir_info` for a directory.
DIRECT_URL = "direct_url.json"
#: The kinds of node package, by the entry point group each registers in.
NODE, FAMILY = "node", "family"


@dataclasses.dataclass(frozen=True)
class Stray:
    """A node package the install uninstalls: its distribution's name, its slug and its version."""

    name: str
    slug: str
    version: str


def environment() -> Iterable[importlib.metadata.Distribution]:
    """The distributions of the tool's environment."""
    return importlib.metadata.distributions()


def strays(carried: Mapping[str, object], taken: Sequence, release: str) -> List[Stray]:
    """The node packages of the environment, of the kinds of the nodes `taken` (`install.Node`), whose slug the
    release `release` does not carry among `carried` (its nodes by slug), and that came from a wheel file.

    Raises:
        InstallError: In one line, such a package whose distribution records no wheel or directory it came
            from; nothing is installed or uninstalled.
    """
    kinds = {NODE if node.types else FAMILY for node in taken}
    found = {}
    for dist in environment():
        name = str(dist.metadata["Name"] or "").lower().replace("_", "-")
        if name in found or _kind(dist, name, carried) not in kinds:
            continue
        came = origin(dist)
        if came == "dir_info":
            continue
        if came != "archive_info":
            raise InstallError(f"{name} {dist.version} is installed beside the tool, the release {release} does "
                               f"not carry it, and its distribution records no wheel it came from: "
                               f"{' '.join([*wheels.uninstaller(), name])}")
        found[name] = Stray(name=name, slug=name[len(packages.PREFIX):], version=str(dist.version))
    return [found[name] for name in sorted(found)]


def _kind(dist: importlib.metadata.Distribution, name: str, carried: Mapping[str, object]) -> Optional[str]:
    """The kind of node package `dist` named `name` is, by the entry point group it registers in; None for a
    distribution that is no node package or one the release carries among `carried`."""
    if not name.startswith(packages.PREFIX) or name[len(packages.PREFIX):] in carried:
        return None
    groups = {ep.group for ep in dist.entry_points}
    return NODE if packages.GROUP in groups else FAMILY if packages.FAMILIES in groups else None


def uninstall(found: Sequence[Stray], log: Callable[[str], None]) -> None:
    """Uninstall the node packages `found` from the tool's environment, each said in one line."""
    if not found:
        return
    wheels.uninstall([stray.name for stray in found])
    for stray in found:
        log(f"uninstalled {stray.slug} {stray.version}")


def origin(dist: importlib.metadata.Distribution) -> str:
    """Where the wheel installer recorded `dist` came from: `archive_info` for a wheel file, `dir_info` for a
    directory, "" where it recorded neither or the record does not read."""
    try:
        record = json.loads(dist.read_text(DIRECT_URL) or "")
    except ValueError:
        return ""
    if not isinstance(record, dict):
        return ""
    return next((key for key in ("archive_info", "dir_info") if key in record), "")
