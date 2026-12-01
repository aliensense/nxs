# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The GRAPH_RESOURCES record of a graph image: the ports of its blocks that
programs touch, one `RESOURCE_ROW_SIZE` row each in the `ResourceField`
layout of constants/nxs_map.yaml. A step, a program and a block name a
resource by its row; the row names the block whose port it is, the port's
name, whether the declaration pins it required, and the `VALUES` row of
its block that is its readiness. The executor takes a resource down, and
confines a run to one, by its row."""

from __future__ import annotations

import dataclasses
import struct
from typing import List, Optional, Sequence

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.records.fields import RecordError, _row_name, _u

GRAPH_RESOURCES = NxsDriverImage.TrailerRecord.GRAPH_RESOURCES
NONE = NxsMap.GRAPH_NONE

#: One resource row: its index, its block, the required pin, the readiness row, the name.
_RESOURCE = struct.Struct("<BBBB4x32s24x")
assert _RESOURCE.size == NxsMap.RESOURCE_ROW_SIZE
assert struct.calcsize("<BBBB4x") == NxsMap.ResourceField.NAME
_NAME_LEN = NxsMap.BLOCK_NAME_LEN


@dataclasses.dataclass(frozen=True)
class Resource:
    """One resource of a graph image: the block whose port it is, the port's
    name (`gmsl.A`), whether the declaration pins it required, and the
    `VALUES` row of the block whose value is its readiness (None for a
    resource without one, which a failed step alone takes down)."""

    block: int
    name: str
    required: bool = False
    ready: Optional[int] = None


def encode_resources(resources: Sequence[Resource], what: str = "graph") -> bytes:
    """The GRAPH_RESOURCES payload, `GRAPH_RESOURCES_MAX` rows at most, each
    name once."""
    if len(resources) > NxsMap.GRAPH_RESOURCES_MAX:
        raise RecordError(f"{what}: {len(resources)} resources, a graph carries "
                          f"{NxsMap.GRAPH_RESOURCES_MAX} at most")
    names = [str(r.name) for r in resources]
    if len(set(names)) != len(names):
        raise RecordError(f"{what}: a resource is named once")
    out = bytearray()
    for index, r in enumerate(resources):
        where = f"{what} resource {r.name}"
        ready = NONE if r.ready is None else _u(r.ready, 8, f"{where} readiness")
        if ready == NONE and r.ready is not None:
            raise RecordError(f"{where}: {NONE} stands for none")
        out += _RESOURCE.pack(index, _u(r.block, 8, f"{where} block"), 1 if r.required else 0, ready,
                              _row_name(r.name, _NAME_LEN, where))
    return bytes(out)


def decode_resources(payload: bytes) -> List[Resource]:
    """The GRAPH_RESOURCES payload back to its rows, each at its own index."""
    if len(payload) % _RESOURCE.size:
        raise RecordError(f"GRAPH_RESOURCES record of {len(payload)} B is not whole "
                          f"{_RESOURCE.size}-byte rows")
    out = []
    for pos in range(0, len(payload), _RESOURCE.size):
        index, block, required, ready, name = _RESOURCE.unpack_from(payload, pos)
        if index != pos // _RESOURCE.size or required > 1:
            raise RecordError(f"GRAPH_RESOURCES row {pos // _RESOURCE.size} is not its own")
        try:
            text = name.rstrip(b"\0").decode("ascii")
        except UnicodeDecodeError:
            raise RecordError("GRAPH_RESOURCES name carries a byte past ASCII") from None
        out.append(Resource(block=block, name=text, required=bool(required),
                            ready=None if ready == NONE else ready))
    return out


def resource_lines(payload: bytes, block_names: Sequence[str] = ()) -> List[str]:
    """The lines `nxs personality records` prints under a GRAPH_RESOURCES record."""
    out = []
    for index, r in enumerate(decode_resources(payload)):
        owner = block_names[r.block] if r.block < len(block_names) else f"block {r.block}"
        text = f"{index} {owner} {r.name}"
        if r.required:
            text += ", required"
        if r.ready is not None:
            text += f", ready at value {r.ready}"
        out.append(text)
    return out


__all__ = ["GRAPH_RESOURCES", "NONE", "Resource", "decode_resources", "encode_resources",
           "resource_lines"]
