# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The family and node packages in the tool's environment that another build installed (`nxs.install.run`). Such
a package carries the name of a wheel of the release and came from a wheel file. Its RECORD holds a file of that
wheel with another hash, or does not hold it, as an earlier build of the same version leaves after an upgrade of
the tool. The install replaces each, named or not. A package installed from a directory stays the operator's."""

from __future__ import annotations

import base64
import hashlib
import importlib.metadata
import io
import tarfile
import zipfile
from typing import Dict, Set

from nxs import packages
from nxs.install import strays
from nxs.install.release import Release


def other_builds(found: Release) -> Set[str]:
    """The slugs of the nodes of `found` whose package in the tool's environment another build installed. The
    release's tarball is read only where the environment holds a package of its from a wheel file."""
    held: Dict[str, importlib.metadata.Distribution] = {}
    for dist in strays.environment():
        held.setdefault(str(dist.metadata["Name"] or "").lower().replace("_", "-"), dist)
    named = ((node, packages.PREFIX + node.slug) for node in found.nodes.values())
    wheeled = [(node, held[name]) for node, name in named
               if name in held and strays.origin(held[name]) == "archive_info"]
    if not wheeled:
        return set()
    with tarfile.open(found.path) as tar:
        return {node.slug for node, dist in wheeled if _differs(dist, tar.extractfile(node.member).read())}


def _differs(dist: importlib.metadata.Distribution, wheel: bytes) -> bool:
    """Whether a file the wheel `wheel` installs is recorded by `dist` with another hash, or not at all."""
    recorded = {str(path): path.hash.value for path in dist.files or () if path.hash and path.hash.mode == "sha256"}
    with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
        return any(recorded.get(name) != _digest(archive.read(name)) for name in archive.namelist()
                   if not name.endswith("/") and not name.split("/", 1)[0].endswith((".dist-info", ".data")))


def _digest(data: bytes) -> str:
    """A file's hash as RECORD writes it: its SHA-256, URL-safe base64, unpadded."""
    return base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()


__all__ = ["other_builds"]
