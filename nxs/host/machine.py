# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What a host package's `host.yaml` asks of the machine: whether the machine is the package's (`claim`), and the
release of its system (`release`). A loaded package asks through these (`nxs.host.package`), and so does an
install, which reads the `host.yaml` of a package that is not installed yet (`nxs.install.served`)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping, Optional

#: A host package's file of facts.
MANIFEST = "host.yaml"
#: The device-tree file whose NUL-separated entries a `claim.compatible` entry is one of.
COMPATIBLE = Path("proc") / "device-tree" / "compatible"


def on(machine: Path, path: Any) -> Path:
    """The file `path` of the machine rooted at `machine`."""
    return machine / str(path).lstrip("/")


def read(machine: Path, path: Any) -> str:
    """The text of the machine's file `path`, "" where none can be read."""
    try:
        return on(machine, path).read_bytes().decode(errors="replace")
    except OSError:
        return ""


def claims(claim: Mapping[str, Any], machine: Path) -> bool:
    """Whether every entry of a package's `claim` holds on `machine`."""
    compatible = claim.get("compatible")
    if compatible and not set(compatible) & set(read(machine, COMPATIBLE).split("\x00")):
        return False
    return "file" not in claim or on(machine, claim["file"]).exists()


def release(stated: Optional[Mapping[str, Any]], machine: Path) -> Optional[str]:
    """The release of the machine's system, by the file and the pattern a package's `release` states; None where
    it states none or none matches. Two groups or more are joined with dots."""
    if stated is None:
        return None
    found = re.search(stated["pattern"], read(machine, stated["file"]), re.MULTILINE)
    return ".".join(found.groups()) if found else None
