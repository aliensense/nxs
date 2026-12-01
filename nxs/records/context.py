# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""How a port's Context (`nxs.h`, The port Context) holds a block: its
slice is its index in the graph image's GRAPH_BLOCKS, and the slice packs
the block's output values, each a `Value` of its width in bits from bit
0 of the slice's `VALUES`. A camera door's slice starts with its door's
`state`, `CAMERA_STATE_BITS` wide, and its `probe`, `CAMERA_PROBE_BITS` wide. The binding reads the slices by it
(`nxs._libnxs_context`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

from nxs._generated_constants import NxsMap

CAMERA_STATE_BITS = NxsMap.CAMERA_STATE_BITS
CAMERA_PROBE_BITS = NxsMap.CAMERA_PROBE_BITS


@dataclass(frozen=True)
class Value:
    """One output value of a block as its slice packs it: its name and
    its width in bits."""

    name: str
    width: int


@dataclass(frozen=True)
class Block:
    """A block of a port's image: the port, its name, its slice (its index
    in the image's GRAPH_BLOCKS) and its values in its `VALUES` order."""

    port: str
    name: str
    index: int
    values: Tuple[Value, ...] = ()

    def value(self, packed: bytes, name: str, count: Optional[int] = None) -> Optional[int]:
        """Value `name` in a slice's `packed` bytes, None for a value the
        block does not name inside the slice, or past the first `count`
        values a slice holds."""
        at = 0
        for index, value in enumerate(self.values):
            if at + value.width > 8 * len(packed) or (count is not None and index >= count):
                return None
            if value.name == name:
                return (int.from_bytes(packed, "little") >> at) & ((1 << value.width) - 1)
            at += value.width
        return None


def camera_values(rows: Sequence[Tuple[str, int]]) -> Tuple[Value, ...]:
    """A camera's values as its slice packs them: its door's `state` and
    `probe`, then each `(name, width)` its personality's `VALUES` names."""
    return ((Value("state", CAMERA_STATE_BITS), Value("probe", CAMERA_PROBE_BITS))
            + tuple(Value(n, int(w)) for n, w in rows))


__all__ = ["Block", "CAMERA_PROBE_BITS", "CAMERA_STATE_BITS", "Value", "camera_values"]
