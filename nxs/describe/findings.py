# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The rig's findings: what the declaration at a path and the generation
composed from it say against each other. The declaration's own findings
come first (`check.check_declaration`), then a current generation an
earlier release recorded, then a declaration edited past its generation."""

from __future__ import annotations

from typing import List, Optional

from nxs import generations as kept
from nxs.finding import Finding
from nxs.suite import release_key


def findings(generation: Optional[kept.Generation], path: str) -> List[Finding]:
    """Every finding of the declaration at `path` against `generation`, None for none."""
    from nxs.check import check_declaration

    found = list(check_declaration(path))
    if generation is None:
        return found
    if (earlier := unread(generation)) is not None:
        fact, _, command = earlier.partition("\n  - ")
        return found + [Finding("", fact, [command])]
    if differs(generation, path):
        found.append(Finding("", f"declaration differs from generation {generation.id}: nxs compose",
                             [f"leave generation {generation.id} running"]))
    return found


def differs(generation: kept.Generation, path: str) -> bool:
    """Whether the declaration at `path` reads and is not the one `generation` recorded."""
    try:
        with open(path, "rb") as fh:
            return fh.read() != generation.declaration()
    except OSError:
        return False


def unread(generation: Optional[kept.Generation]) -> Optional[str]:
    """The line of `generation` where this release does not read it (`generations.earlier_line`): an earlier
    release recorded it (`generations.earlier`), or its recorded declaration states no release or one before
    `release_key.FIRST`. None for none and where this release reads it."""
    import yaml

    if generation is None:
        return None
    if (found := kept.earlier(generation=generation)) is not None:
        return found
    try:
        doc = yaml.safe_load(generation.declaration())
    except (OSError, yaml.YAMLError):
        return None

    return kept.earlier_line(generation) if isinstance(doc, dict) and release_key.earlier(doc) else None


__all__ = ["differs", "findings", "unread"]
