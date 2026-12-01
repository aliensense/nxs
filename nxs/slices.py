# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The one judge of a value past its block's slice of the port Context
(`unsliced`). `nxs.compose` judges each root's rows by it before it writes
the image, and a family judges the rows it composes alike."""

from __future__ import annotations

from typing import Mapping, Optional, Sequence

from nxs._generated_constants import NxsMap
from nxs.records import context as rc
from nxs.records import programs as rp
from nxs.records import resources as rres


def unsliced(slices: Mapping[str, rc.Block], programs: Sequence[rp.GraphProgram],
             resources: Sequence[rres.Resource]) -> Optional[str]:
    """The first value a program watches, then the first resource's
    readiness, that ends past its block's slice, as a finding that names
    the program or the resource; None where each is inside. The executor
    packs a block's values in their order while they fit
    `CONTEXT_SLICE_VALUES_SIZE` bytes and reads a value past them as clear.
    A block whose values `slices` does not hold is not judged."""
    by_index = {block.index: block for block in slices.values()}
    judged = [(p.watch_block, p.watch_value, f"{by_index[p.block].name if p.block in by_index else p.block} {p.name}")
              for p in programs if p.watch_block is not None]
    judged += [(r.block, r.ready, f"resource {r.name}") for r in resources if r.ready is not None]
    found = (_past(by_index.get(index), row, what) for index, row, what in judged)
    return next((finding for finding in found if finding is not None), None)


def _past(block: Optional[rc.Block], row: Optional[int], what: str) -> Optional[str]:
    """The finding for `block`'s value `row` where it ends past the slice, None where it does not."""
    if block is None or row is None or not 0 <= row < len(block.values):
        return None
    bits = NxsMap.CONTEXT_SLICE_VALUES_SIZE * 8
    end = sum(s.width for s in block.values[:row + 1])
    if end <= bits:
        return None
    return f"{what}: {block.values[row].name} ends at bit {end} of {block.name}'s slice, which keeps {bits} bits"


__all__ = ["unsliced"]
