# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A block's base staging in a graph image: the `GraphStageField` rows that
follow the GRAPH_BLOCKS table, each block's `STAGE_COUNT` of them in block
order. A row stages one entry of the block's description's parameter list
(a `vm` block's program parameters, the owner's declared inputs in order)
at its value, and every run of the block's programs stages it."""

from __future__ import annotations

import struct
from typing import Sequence, Tuple

from nxs._generated_constants import NxsMap
from nxs.records.fields import RecordError, _u

#: One staging row: the parameter, three reserved bytes, the value.
_STAGE = struct.Struct("<B3xI")
assert _STAGE.size == NxsMap.GRAPH_STAGE_SIZE
assert struct.calcsize("<B3x") == NxsMap.GraphStageField.VALUE

#: Bytes of one staging row.
STAGE_SIZE = _STAGE.size

#: One staged parameter: its index in the block's parameter list and its value.
Stage = Tuple[int, int]


def encode_stages(staging: Sequence[Stage], params_max: int, what: str = "block") -> bytes:
    """The staging rows of one block, in order, each parameter below
    `params_max`, the entries of the block's parameter list."""
    _check_staging(staging, params_max, what)
    return b"".join(_STAGE.pack(int(index), _u(value, 32, f"{what} staged value")) for index, value in staging)


def _check_staging(staging: Sequence[Stage], params_max: int, what: str) -> None:
    """Refuse more staged parameters than the block's list holds, or one past it, on write and in the graph
    records' reader (`nxs.records.graph`), as the kernel's parse does."""
    if len(staging) > params_max:
        raise RecordError(f"{what}: {len(staging)} staged parameters, its list holds "
                          f"{params_max} at most")
    for index, _value in staging:
        if not 0 <= int(index) < params_max:
            raise RecordError(f"{what}: staged parameter {index} past the {params_max} its list "
                              f"holds")


def decode_stages(payload: bytes, pos: int, count: int) -> Tuple[Stage, ...]:
    """`count` staging rows of `payload` from `pos`, as `(index, value)` pairs."""
    if pos + count * STAGE_SIZE > len(payload):
        raise RecordError("GRAPH_BLOCKS record truncated inside a block's staging")
    return tuple(_STAGE.unpack_from(payload, pos + i * STAGE_SIZE) for i in range(count))


__all__ = ["STAGE_SIZE", "Stage", "decode_stages", "encode_stages"]
