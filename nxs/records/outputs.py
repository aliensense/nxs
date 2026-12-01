# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A device's description of its outputs: one `OUTPUT_ROW_SIZE` row an
output, `DEVICE_OUTPUTS_MAX` at most, the same bytes on every carrier. A
row names the output's door, its place there, its payload, its stream's
format and the ranges it runs at. A row whose door reads `OutputDoor::NONE`
holds no output, so a span that reads 0 describes none. The row layout is
`OutputRowField` in constants/nxs_map.yaml."""

from __future__ import annotations

import dataclasses
import struct
from typing import List, Sequence

from nxs._generated_constants import NxsMap
from nxs.records.fields import RecordError, layout_struct

Field = NxsMap.OutputRowField
NONE = NxsMap.OUTPUT_NONE
#: One row: the fields in their order, the reserved bytes after them as 0.
ROW = layout_struct(NxsMap.OUTPUT_ROW_SIZE, (
    (Field.DOOR, "B"), (Field.INDEX, "B"), (Field.PAYLOAD, "B"), (Field.FORMAT, "B"), (Field.SOURCE, "B"),
    (Field.PHASE, "B"), (Field.WIDTH, "H"), (Field.HEIGHT, "H"), (Field.RATE_MIN_MFPS, "I"),
    (Field.RATE_MAX_MFPS, "I"), (Field.LANES, "B"), (Field.BITS, "B"), (Field.RATE_MBPS, "H")))


@dataclasses.dataclass(frozen=True)
class OutputRow:
    """One output a device sends: its `OutputDoor`, its place at that door, its `OutputPayload`, its
    stream's format, its source link and Bayer order (`OUTPUT_NONE` for none), its size, the range of
    its rate in thousandths a second, and a CSI row's lanes, bits a sample and lane rate."""

    door: int
    index: int
    payload: int
    format: int
    source: int = NONE
    phase: int = NONE
    width: int = 0
    height: int = 0
    rate_min_mfps: int = 0
    rate_max_mfps: int = 0
    lanes: int = 0
    bits: int = 0
    rate_mbps: int = 0


#: The doors whose rows name no format, by the word a refusal names them with: the payload says what they carry.
_NO_FORMAT = {NxsMap.OutputDoor.RECORDS: "records", NxsMap.OutputDoor.BYTES: "bytes"}

#: Each field's name with its struct code, in the row's order.
_FIELDS = tuple(zip((f.name for f in dataclasses.fields(OutputRow)), ROW.format.lstrip("<").replace("x", "")))


def encode_rows(rows: Sequence[OutputRow]) -> bytes:
    """The rows' bytes in order, `DEVICE_OUTPUTS_MAX` at most. RecordError for one more, for a row on
    no door or on a door or payload the contract does not name, for a records or bytes row whose format
    is not 0, and for a field past its width."""
    if len(rows) > NxsMap.DEVICE_OUTPUTS_MAX:
        raise RecordError(f"{len(rows)} output rows, a device describes {NxsMap.DEVICE_OUTPUTS_MAX} at most")
    return b"".join(_encode_row(i, row) for i, row in enumerate(rows))


def decode_rows(data: bytes) -> List[OutputRow]:
    """The outputs a span of rows describes, in order: every row whose door is not `NONE`, the reserved
    bytes ignored. RecordError for a span that is not whole rows and for a records or bytes row whose
    format is not 0."""
    if len(data) % ROW.size:
        raise RecordError(f"{len(data)} B of output rows is not whole {ROW.size}-byte rows")
    rows = [OutputRow(*ROW.unpack_from(data, at)) for at in range(0, len(data), ROW.size)]
    for index, row in enumerate(rows):
        _check_format(index, row)

    return [row for row in rows if row.door != NxsMap.OutputDoor.NONE]


def _check_format(index: int, row: OutputRow) -> None:
    if row.door in _NO_FORMAT and row.format != 0:
        raise RecordError(f"row {index}: a {_NO_FORMAT[row.door]} row's format reads 0, not {row.format}")


def _encode_row(index: int, row: OutputRow) -> bytes:
    if row.door == NxsMap.OutputDoor.NONE:
        raise RecordError(f"row {index}: door 0 holds no output")
    if row.door not in NxsMap.OutputDoor._NAMES:
        raise RecordError(f"row {index}: door {row.door} names no door")
    if row.payload not in NxsMap.OutputPayload._NAMES:
        raise RecordError(f"row {index}: payload {row.payload} names no payload")
    _check_format(index, row)
    values = dataclasses.astuple(row)
    for (name, code), value in zip(_FIELDS, values):
        bits = 8 * struct.calcsize("<" + code)
        if not 0 <= int(value) < 1 << bits:
            raise RecordError(f"row {index}: {name} {value} does not fit {bits} bits")

    return ROW.pack(*values)


__all__ = ["OutputRow", "ROW", "decode_rows", "encode_rows"]
