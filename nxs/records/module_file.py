# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The file an NXS Module's description rides on store socket `FILE_3`: the
generation the description belongs to, the module's output rows and the copy
of the declaration it composed from, `FILE_MAX` bytes at most. The file is
`GENERATION_SIZE` bytes of the generation, a u16 LE row count, a u16 LE
reserved and written 0, the rows in the `OutputRowField` layout, then the
declaration to the end. The device serves the three parts as they stand and
computes nothing. The tool writes the rows in the order it is handed them,
the order the module block states its outputs, and sorts none. A socket that
holds no file holds no generation, no output and no declaration."""

from __future__ import annotations

import dataclasses
import struct
from typing import Optional, Sequence, Tuple

from nxs._generated_constants import NxsMap
from nxs.records.fields import RecordError
from nxs.records.outputs import OutputRow, decode_rows, encode_rows

#: The store socket the file rides.
SOCKET = NxsMap.StoreSocket.FILE_3
#: The bytes the file takes at most, the module's `file_3_max`.
FILE_MAX = 131072
#: The generation, the row count and the reserved u16 before the rows.
HEAD = struct.Struct(f"<{NxsMap.GENERATION_SIZE}sHH")


@dataclasses.dataclass(frozen=True)
class ModuleFile:
    """The parts the file holds: the generation, the output rows in the file's order and the declaration's bytes."""

    generation: bytes
    outputs: Tuple[OutputRow, ...]
    declaration: bytes


def encode(generation: bytes, rows: Sequence[OutputRow], declaration: bytes) -> bytes:
    """The file of `generation`, `rows` in their order and `declaration`. RecordError for a generation of
    another length, for a row `outputs.encode_rows` refuses and for a file past `FILE_MAX`."""
    if len(generation) != NxsMap.GENERATION_SIZE:
        raise RecordError(f"module file: a generation of {len(generation)} B, and the file holds "
                          f"{NxsMap.GENERATION_SIZE}")
    data = HEAD.pack(bytes(generation), len(rows), 0) + encode_rows(rows) + bytes(declaration)
    _hold(len(data))

    return data


def decode(data: Optional[bytes]) -> Optional[ModuleFile]:
    """The parts of the file `data`, None for no file. The reserved u16 is read past. RecordError for a file
    past `FILE_MAX`, one shorter than its head, one that counts more rows than a device describes and one
    whose rows pass its end."""
    if data is None:
        return None
    _hold(len(data))
    if len(data) < HEAD.size:
        raise RecordError(f"module file: {len(data)} B, shorter than its {HEAD.size} B head")
    generation, count, _reserved = HEAD.unpack_from(data)
    if count > NxsMap.DEVICE_OUTPUTS_MAX:
        raise RecordError(f"module file: {count} rows, a device describes {NxsMap.DEVICE_OUTPUTS_MAX} at most")
    end = HEAD.size + count * NxsMap.OUTPUT_ROW_SIZE
    if end > len(data):
        raise RecordError(f"module file: {count} rows end at {end} B, past its {len(data)} B")

    return ModuleFile(generation, tuple(decode_rows(data[HEAD.size:end])), bytes(data[end:]))


def _hold(size: int) -> None:
    """Refuse a file of `size` bytes past `FILE_MAX`, naming both numbers."""
    if size > FILE_MAX:
        raise RecordError(f"module file: {size} B, past the {FILE_MAX} B socket {SOCKET} holds")


__all__ = ["FILE_MAX", "HEAD", "ModuleFile", "SOCKET", "decode", "encode"]
