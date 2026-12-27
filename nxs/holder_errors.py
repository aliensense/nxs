# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A root's link errors' total, as its holder keeps it (`nxs.holder`): each count named `ERRORS` in the
slice of a node behind a resource, a count that wraps at its width, added by what it moved since the
holder last read the root's Context, by resource, with the time the sum started. The holder starts a
root's sum again at each bring-up it asks, with a new `Tally`."""

from __future__ import annotations

import dataclasses
import time
from typing import Any, Dict, Optional, Tuple

from nxs import _libnxs_context as context
from nxs.records import graph as rg

#: The value a block's slice counts its link's errors in, a count that wraps at its width.
ERRORS = "errors"


@dataclasses.dataclass
class Tally:
    """A root's link errors' total: when the sum started (0 for none), the Context its counts were last read
    from by its boot and verdict time, each node's count as last read, and the sum by resource."""

    since: float = 0.0
    context: Tuple[bytes, int] = (b"", 0)
    seen: Dict[str, int] = dataclasses.field(default_factory=dict)
    total: Dict[str, int] = dataclasses.field(default_factory=dict)


def tallied(held: Any, record: Optional[context.ContextRecord]) -> None:
    """Add to the link errors' total of `held`, a root its holder holds with its composed root and its
    `Tally`, what each count named `ERRORS` of a node behind a resource moved since the root's Context was
    last read, a count wrapping at its width: from 0 for a Context that starts over, whose sum runs on. The
    sum's start is the first move's time."""
    composed, tally = held.composed, held.tally
    if composed is None or record is None:
        return
    if tally.context != (bytes(record.boot_id), int(record.at)):
        tally.context, tally.seen = (bytes(record.boot_id), int(record.at)), {}
    for node, resource, width in _counts(composed):
        count = record.value(composed.slices[node], ERRORS)
        if count is None:
            continue
        moved = (int(count) - tally.seen.get(node, 0)) & ((1 << width) - 1)
        tally.seen[node] = int(count)
        if moved:
            tally.since = tally.since or time.time()
            tally.total[resource] = tally.total.get(resource, 0) + moved


def _counts(composed: Any) -> Tuple[Tuple[str, str, int], ...]:
    """Each node behind a resource of `composed` whose slice counts `ERRORS`: the node, the resource's name and
    the count's width."""
    names = _resource_names(composed)
    out = []
    for end, index in composed.resources.items():
        for node in composed.behind(*end):
            block = composed.slices.get(node)
            width = next((v.width for v in block.values if v.name == ERRORS), None) if block is not None else None
            if width is not None:
                out.append((node, names[index], int(width)))

    return tuple(out)


def _resource_names(composed: Any) -> Dict[int, str]:
    """The name of each resource row of `composed`'s image, by its index."""
    records = rg.read_image(composed.image, composed.name)

    return dict(enumerate(row.name for row in records.resources))


__all__ = ["ERRORS", "Tally", "tallied"]
