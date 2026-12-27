# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""Whether the release at hand serves the machine it installs on, judged before the install changes anything
(`nxs.install.run`). A host package states the releases of its machine's system it serves
(`system_package.releases` of its `host.yaml`), and it comes inside the release, as does the code that loads one.
So the `host.yaml` of each host package is read out of the release's own wheels here. The one that claims this
machine says whether it serves the system the machine runs. The package's `install` program refuses such a machine
too (`nxs.host.roles.install`), as the last of the steps: by then nxsd is stopped and every package beside the tool
is another release's than before."""

from __future__ import annotations

import io
import re
import tarfile
import zipfile
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from nxs import extras, packages
from nxs.host import machine
from nxs.install import land, strays, system
from nxs.install.release import Node, Release

#: The program of a host package that installs its system package (`host.roles.install`).
INSTALL = "install"
#: A release of the tool, as a distribution's metadata and a store's manifest state it.
_VERSION = re.compile(r"\d+\.\d+\.\d+(rc\d+)?")


def refuse_unserved(found: Release, taken: Sequence[Node]) -> None:
    """Refuse the install of the wheels `taken` of the release `found` on a machine it does not serve.

    Only a host package whose `install` program the install runs is asked: one among `taken`, or one the tool's
    environment holds.

    Raises:
        InstallError: The system the machine runs is none the host package that claims it serves, or does not
            read. Under the line stands the command that brings back the release the host ran, else the system
            the machine needs.
    """
    held = _held()
    asked = [node for node in found.nodes.values() if node in taken or node.slug in held]
    for node, stated in _manifests(found, asked):
        if _installs_a_system_package(stated) and machine.claims(stated["claim"], system.ROOT):
            spec = system.SystemPackage(**stated["system_package"])
            release = system.machine_release(stated["host"], spec, machine.release(stated.get("release"), system.ROOT))
            system.refuse_release(spec, release, _way_out(spec, held.get(node.slug), found.version))


def _installs_a_system_package(stated: Mapping[str, Any]) -> bool:
    """Whether the package `stated` claims a kind of machine, names a system package for it and lists the program
    that installs one."""
    return bool(stated.get("claim") and stated.get("system_package")) and INSTALL in stated.get("programs", ())


def _held() -> Dict[str, str]:
    """The version of each node package in the tool's environment, by slug, but one the operator installed from a
    directory of their own, which no install replaces. One installed by its name, as from a folder of wheels, records
    no file it came from and counts."""
    found: Dict[str, str] = {}
    for dist in strays.environment():
        name = str(dist.metadata["Name"] or "").lower().replace("_", "-")
        if name.startswith(packages.PREFIX) and strays.origin(dist) != "dir_info":
            found.setdefault(name[len(packages.PREFIX):], str(dist.version))
    return found


def _manifests(found: Release, nodes: List[Node]) -> Iterator[Tuple[Node, Mapping[str, Any]]]:
    """What the `host.yaml` of each host package among `nodes` states, read from its wheel in the release. The file
    makes the package a host's: its entry point names a block as every node's does."""
    with tarfile.open(found.path) as tar:
        for node in nodes:
            with zipfile.ZipFile(io.BytesIO(tar.extractfile(node.member).read())) as wheel:
                named = next((name for name in wheel.namelist() if name.endswith(f"/{machine.MANIFEST}")), None)
                if named is not None:
                    yield node, _stated(wheel.read(named))


def _stated(manifest: bytes) -> Mapping[str, Any]:
    """The sections of the `host.yaml` whose bytes are `manifest`; none where it does not read as a mapping, which
    the package's loader refuses by name once it is installed."""
    import yaml
    from nxs.store import load_yaml

    try:
        doc = load_yaml(manifest.decode())
    except (UnicodeDecodeError, yaml.YAMLError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _way_out(spec: system.SystemPackage, held: Optional[str], release: Optional[str]) -> str:
    """The next step under the refusal: the command that brings back the release the host ran before this one, the
    version `held` of its host package, else of its store. Where neither names another release than `release`, the
    systems the machine needs, by the name the package gives each."""
    ran = next((version for version in (held, land.stored_release())
                if version and version != release and _VERSION.fullmatch(version)), None)
    if ran is not None:
        return extras.release_step(ran)
    names = [str(facts.get("name") or system_release) for system_release, facts in sorted(spec.releases.items())]

    return f"this machine needs {' or '.join(names)}"


__all__ = ["INSTALL", "refuse_unserved"]
