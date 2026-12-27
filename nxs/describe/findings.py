# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The rig's findings: what the declaration at a path and the generation
composed from it say against each other. The declaration's own findings
come first (`check.check_declaration`), then a current generation an
earlier release recorded, then a declaration edited past its generation.
A port that nothing brings up is one of its own (`not_running`)."""

from __future__ import annotations

from typing import Any, List, Mapping, Optional

from nxs import _libnxs_context as context
from nxs import generations as kept
from nxs.finding import Finding
from nxs.suite import release_key, schema

#: The next command a stopped bring-up names.
STOPPED_NEXT = "nxs compose"


def findings(generation: Optional[kept.Generation], path: str) -> List[Finding]:
    """Every finding of the declaration at `path` against `generation`, None for none. The host's reboot is one
    where a generation waits for the next boot (`generations.waits_here`)."""
    from nxs.actions.generation import REBOOT_NEEDED
    from nxs.check import check_declaration

    found = list(check_declaration(path)) + ([Finding("host", REBOOT_NEEDED)] if kept.waits_here() else [])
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
    """The line of `generation` where this host does not read it, with the compose that records the
    declaration in force: an earlier release recorded it (`generations.earlier`), its recorded declaration
    states no release or one before `release_key.FIRST` (`generations.earlier_line`), or that declaration
    does not load here (`_unloaded`). None for none and where this host reads it."""
    import yaml

    if generation is None:
        return None
    if (found := kept.earlier(generation=generation)) is not None:
        return found
    try:
        doc = yaml.safe_load(generation.declaration())
    except (OSError, yaml.YAMLError):
        doc = None
    if isinstance(doc, dict) and release_key.earlier(doc):
        return kept.earlier_line(generation)

    return _unloaded(generation)


def _unloaded(generation: kept.Generation) -> Optional[str]:
    """The fact of `generation`'s recorded declaration where it does not load on this host, as once the
    personality or the package of a node type it names is gone, or the file is gone or holds no YAML, in one
    line with `nxs compose` under it; None where it loads."""
    from nxs.suite import schema

    try:
        schema.load(str(generation.declaration_file()))
    except schema.DeclarationError as refused:
        return f"{' '.join(line.strip() for line in refused.fact.splitlines())}\n  - nxs compose"

    return None


def not_running(generation: kept.Generation, name: str, doc: Mapping[str, Any], read: Any) -> List[Finding]:
    """Why nothing brings the port of the root `name` up, `doc` its document and `read` its reading: each bring-up is
    refused, since a file of its compose names a fact of this machine that moved (`holder_roots.outdated`), or the last
    one stopped."""
    from nxs import holder_roots

    if read.here:
        rig = schema.load(str(generation.declaration_file()))
        if (moved := holder_roots.outdated(generation, rig, name)) is not None:
            return [moved]
    if not _stopped_for_good(doc, read):
        return []

    # Where the holder tells of it (`ended`), the port's own lines have the reason, and the step is theirs.
    step = STOPPED_NEXT if "ended" in doc else f"nxs up {name}"

    return [Finding(name, "its last bring-up stopped, so its links are parked", [step])]


def _stopped_for_good(doc: Mapping[str, Any], read: Any) -> bool:
    """Whether the last bring-up of the root `read` was refused, which parks every link, and none is in hand. A port
    that `nxs down` parked is what somebody asked for. The kernel refuses a port whose last link was lost too: its
    snapshot then holds no errno (`ended`), and nxsd brings it up as a lock rises."""
    if read.record is None or read.record.verdict != context.Verdict.REFUSED or "bringing_up" in doc:
        return False

    return read.snapshot is None or "ended" in doc


__all__ = ["STOPPED_NEXT", "differs", "findings", "not_running", "unread"]
