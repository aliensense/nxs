# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The GRAPH_BLOCKS record of a graph image, its only list of blocks: one
`BLOCK_ROW_SIZE` row per block in the `BlockField` layout of
constants/nxs_map.yaml, in rising index, then each block's base staging in
`GraphStageField` rows in the table's order (`nxs.records.stages`). A row names
the block's index (its slice of the port Context), its name, the resource
it belongs to, the address it answers at, the runner of its programs by
name (`vm`, `owner`, or a runner the owner's executor registered), its
image and that image's build. No row has a fixed role. Every `processing`
row of one root names the root's one image and its CRC-32."""

from __future__ import annotations

import dataclasses
import struct
from typing import List, Optional, Sequence, Tuple

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.records.fields import RecordError, _row_name, _u, _u_none
from nxs.records.stages import STAGE_SIZE, decode_stages, encode_stages

GRAPH_BLOCKS = NxsDriverImage.TrailerRecord.GRAPH_BLOCKS
NONE = NxsMap.GRAPH_NONE
#: The runners the executor runs itself: a program image at the block's address, the owner's callback.
VM, OWNER = "vm", "owner"
#: The runner a device registers for the blocks of a processing root, each row naming the root's one image.
PROCESSING = "processing"

#: One block row: index, resource, address, stage rows, entry parameter, the register retry
#: ladder (retries, then the pause in milliseconds), the name, the runner, the image, its CRC, tail.
_BLOCK = struct.Struct("<BBBBBBH32s32s32sI20x")
assert _BLOCK.size == NxsMap.BLOCK_ROW_SIZE
assert struct.calcsize("<BBB") == NxsMap.BlockField.STAGE_COUNT
assert struct.calcsize("<BBBBB") == NxsMap.BlockField.RETRIES
assert struct.calcsize("<BBBBBB") == NxsMap.BlockField.RETRY_DELAY_MS
assert struct.calcsize("<BBBBBBH") == NxsMap.BlockField.NAME
assert struct.calcsize("<BBBBB3x32s32s32s") == NxsMap.BlockField.IMAGE_CRC
_NAME_LEN = NxsMap.BLOCK_NAME_LEN
_PARAMS_MAX = NxsDriverImage.MAX_PARAMS


@dataclasses.dataclass(frozen=True)
class GraphBlock:
    """One block of a graph image: its index, its name, its runner by name,
    the address it answers at, the resource it belongs to (None for none),
    its image and that image's build, its base staging as `(index, value)`
    pairs, and the parameter a `vm` block's step stages its entry into
    (None for a block whose runner reads the entry). `retries` and
    `retry_delay_ms` are the register retry ladder a `vm` block's runs take,
    0 and 0 for the host VM's own."""

    block: int
    name: str
    runner: str
    addr: int = 0
    resource: Optional[int] = None
    image: str = ""
    image_crc: int = 0
    staging: Tuple[Tuple[int, int], ...] = ()
    entry_param: Optional[int] = None
    retries: int = 0
    retry_delay_ms: int = 0


def _back(value: int) -> Optional[int]:
    return None if value == NONE else int(value)


def _text(raw: bytes, what: str) -> str:
    try:
        return raw.rstrip(b"\0").decode("ascii")
    except UnicodeDecodeError:
        raise RecordError(f"{what} carries a byte past ASCII") from None


def encode_blocks(blocks: Sequence[GraphBlock], what: str = "graph") -> bytes:
    """The GRAPH_BLOCKS payload: the rows in rising index, each block and
    each name once, then each block's base staging in that order."""
    indices = [int(b.block) for b in blocks]
    if indices != sorted(set(indices)):
        raise RecordError(f"{what}: the blocks are each named once, in rising index")
    names = [b.name for b in blocks]
    if len(set(names)) != len(names):
        raise RecordError(f"{what}: a block is named once")
    if len(blocks) > NxsMap.CONTEXT_SLICES_MAX:
        raise RecordError(f"{what}: {len(blocks)} blocks, a port Context holds {NxsMap.CONTEXT_SLICES_MAX} at most")
    _check_processing(blocks, what)
    rows = bytearray()
    stages = bytearray()
    for b in blocks:
        where = f"{what} block {b.name or b.block}"
        if not 0 <= int(b.block) < NxsMap.CONTEXT_SLICES_MAX:
            raise RecordError(f"{where}: index {b.block} past the {NxsMap.CONTEXT_SLICES_MAX} slices "
                              f"a port Context holds")
        # A step stages its entry into the parameter, an entry of the block's list.
        if b.entry_param is not None and not 0 <= int(b.entry_param) < _PARAMS_MAX:
            raise RecordError(f"{where}: entry parameter {b.entry_param} past the {_PARAMS_MAX} "
                              f"parameters its list holds")
        rows += _BLOCK.pack(int(b.block), _u_none(b.resource, 8, f"{where} resource"),
                            _u(b.addr, 7, f"{where} address"), len(b.staging),
                            _u_none(b.entry_param, 8, f"{where} entry parameter"),
                            _u(b.retries, 8, f"{where} retries"), _u(b.retry_delay_ms, 16, f"{where} retry delay"),
                            _row_name(b.name, _NAME_LEN, f"{where} name"),
                            _row_name(b.runner, _NAME_LEN, f"{where} runner"),
                            _row_name(b.image, _NAME_LEN, f"{where} image", allow_empty=True),
                            _u(b.image_crc, 32, f"{where} image CRC"))
        stages += encode_stages(b.staging, _PARAMS_MAX, where)
    return bytes(rows + stages)


def _check_processing(blocks: Sequence[GraphBlock], what: str) -> None:
    """Refuse a `PROCESSING` row that names no image, and two such rows of one root that name two
    images by name and CRC-32: a root's processing rows name its one order image."""
    rows = [b for b in blocks if b.runner == PROCESSING]
    for b in rows:
        if not b.image:
            raise RecordError(f"{what}: processing block {b.name} names no image: a root's processing rows "
                              f"name one")
        first = rows[0]
        if (b.image, int(b.image_crc)) != (first.image, int(first.image_crc)):
            raise RecordError(f"{what}: processing blocks {first.name} and {b.name} name two images, "
                              f"{first.image} {int(first.image_crc):#010x} and {b.image} {int(b.image_crc):#010x}: "
                              f"a root's processing rows name one")


def decode_blocks(payload: bytes) -> List[GraphBlock]:
    """The GRAPH_BLOCKS payload back: each block with its base staging. The
    rows end where the bytes left are the staging the rows so far count: a
    row is longer than any staging, so no other split fits."""
    heads = []
    pos = 0
    staged = 0
    while pos < len(payload) and pos + staged * STAGE_SIZE != len(payload):
        if pos + _BLOCK.size > len(payload):
            raise RecordError(f"GRAPH_BLOCKS record of {len(payload)} B is not its rows and their "
                              f"staging")
        fields = _BLOCK.unpack_from(payload, pos)
        heads.append(fields)
        pos += _BLOCK.size
        staged += fields[3]
    blocks = []
    for index, resource, addr, count, entry, retries, delay_ms, name, runner, image, crc in heads:
        staging = decode_stages(payload, pos, count)
        pos += count * STAGE_SIZE
        blocks.append(GraphBlock(block=index, name=_text(name, "GRAPH_BLOCKS name"),
                                 runner=_text(runner, "GRAPH_BLOCKS runner"), addr=addr,
                                 resource=_back(resource), image=_text(image, "GRAPH_BLOCKS image"),
                                 image_crc=crc, staging=staging, entry_param=_back(entry), retries=retries,
                                 retry_delay_ms=delay_ms))
    if pos != len(payload):
        raise RecordError(f"GRAPH_BLOCKS record of {len(payload)} B is not its rows and their staging")
    return blocks


def block_names(blocks: Sequence[GraphBlock]) -> List[str]:
    """Each block's name by its index, an empty name for an index the table skips."""
    out = [""] * (max((b.block for b in blocks), default=-1) + 1)
    for b in blocks:
        out[b.block] = b.name
    return out


def block_lines(payload: bytes, resources: Sequence[str] = ()) -> List[str]:
    """The lines `nxs personality records` prints under a GRAPH_BLOCKS record."""
    out = []
    for b in decode_blocks(payload):
        text = f"{b.block} {b.name}: {b.runner} at {b.addr:#04x}"
        if b.resource is not None:
            text += (f", resource {resources[b.resource]}" if b.resource < len(resources)
                     else f", resource {b.resource}")
        if b.image:
            text += f", image {b.image} {b.image_crc:#010x}"
        if b.entry_param is not None:
            text += f", entry parameter {b.entry_param}"
        if b.staging:
            text += ", staged " + ", ".join(f"{i}={v}" for i, v in b.staging)
        out.append(text)
    return out


__all__ = ["GRAPH_BLOCKS", "GraphBlock", "NONE", "OWNER", "PROCESSING", "VM", "block_lines", "block_names",
           "decode_blocks", "encode_blocks"]
