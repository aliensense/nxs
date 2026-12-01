# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The VALUES record: a block's output values as its status program
writes them, one `VALUE_ROW_SIZE` row each in the `ValueField` layout of
constants/nxs_map.yaml. A row names the value, the program parameter the
program stores it in, its first bit and its width. An NXS Hub program that
offers ports carries the record, and a graph image carries its program's,
so the executor reads a link's `gmsl.<link>.locked` by name."""

from __future__ import annotations

import dataclasses
import struct
from typing import List, Optional, Sequence, Tuple

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.records.fields import RecordError, _check_list

VALUES = NxsDriverImage.TrailerRecord.VALUES
#: A camera's output values: its line and its frame period in ns, its mode, its
#: gain in mdB, its exposure in µs, and its door's state. A cam image's VALUES
#: record names each of them its door serves as a row.
CAMERA_VALUES = ("line_time", "frame_period", "mode", "gain", "exposure", "state")

#: One row: name, parameter, bit, width, then the reserved tail.
_ROW = struct.Struct("<16sBBB13x")
assert _ROW.size == NxsMap.VALUE_ROW_SIZE
assert struct.calcsize("<16s") == NxsMap.ValueField.PARAM
#: Bytes of the name field; a name keeps its last byte NUL.
_NAME_LEN = NxsMap.ValueField.PARAM - NxsMap.ValueField.NAME
#: The bits a program parameter holds.
_PARAM_BITS = 32


@dataclasses.dataclass(frozen=True)
class Value:
    """One output value: its name, the program parameter that holds it,
    its first bit and its width in bits."""

    name: str
    param: int
    bit: int
    width: int = 1

    def of(self, params: Sequence[int]) -> Optional[int]:
        """The value as a run's parameters hold it, None for a run that
        returned none past the value's parameter."""
        if self.param >= len(params):
            return None
        return (int(params[self.param]) >> self.bit) & ((1 << self.width) - 1)


def encode_values(values: Sequence[Value], what: str = "values", cells: bool = False) -> bytes:
    """The VALUES payload: the values in declaration order,
    `VALUES_MAX` at most, each name once. With `cells`, a value's parameter
    is a header cell of a device's door, as a pod's own trailer names it."""
    _check_list([s.name for s in values], NxsMap.VALUES_MAX, what, "values, a block names",
                "named twice, and a value's name is unique in its block")
    return b"".join(_encode_row(s, what, cells) for s in values)


def decode_values(payload: bytes) -> List[Value]:
    """The VALUES payload back to its values."""
    if len(payload) % _ROW.size:
        raise RecordError(f"VALUES record of {len(payload)} B is not whole {_ROW.size}-byte rows")
    values = []
    for pos in range(0, len(payload), _ROW.size):
        raw, param, bit, width = _ROW.unpack_from(payload, pos)
        try:
            name = raw.rstrip(b"\0").decode("ascii")
        except UnicodeDecodeError:
            raise RecordError(f"VALUES row {raw!r} carries a byte past ASCII") from None
        values.append(Value(name, param, bit, width))
    return values


def declared(program_values: Sequence[Tuple[str, str, int, int]], params: Sequence,
             what: str) -> List[Value]:
    """A program's `VALUES` declaration, `(name, parameter, bit, width)`
    each, against its parameter table `params` (each with `name`, `values`
    and `param_type`): the parameter named and declared, the field inside
    32 bits and inside the parameter's declared span."""
    index = {p.name: i for i, p in enumerate(params)}
    out = []
    for entry in program_values:
        if not isinstance(entry, (list, tuple)) or len(entry) != 4:
            raise RecordError(f"{what}: a value is (name, parameter, bit, width), got {entry!r}")
        name, param, bit, width = entry
        where = f"{what} {name}"
        if param not in index:
            raise RecordError(f"{where}: the program declares no parameter {param!r}")
        declared_param = params[index[param]]
        values = [int(v) for v in declared_param.values]
        top = values[1] if declared_param.param_type == "range" else max(values)
        if (1 << (int(bit) + int(width))) - 1 > top:
            raise RecordError(f"{where}: bits {bit}..{int(bit) + int(width) - 1} of {param!r} "
                              f"reach past its declared {top}")
        out.append(Value(str(name), index[param], int(bit), int(width)))
    return out


def lines(payload: bytes) -> List[str]:
    """The lines `nxs personality records` prints under a VALUES record."""
    return [f"{s.name}: parameter {s.param} bits {s.bit}..{s.bit + s.width - 1}"
            for s in decode_values(payload)]


def _encode_row(value: Value, what: str, cells: bool) -> bytes:
    where = f"{what} {value.name}"
    try:
        name = str(value.name).encode("ascii")
    except UnicodeEncodeError:
        raise RecordError(f"{where}: a value's name is ASCII") from None
    if not name or len(name) >= _NAME_LEN:
        raise RecordError(f"{where}: a value's name takes 1 to {_NAME_LEN - 1} characters")
    _check_place(value, where, cells)
    if not 1 <= int(value.width) <= _PARAM_BITS or not 0 <= int(value.bit):
        raise RecordError(f"{where}: a value is 1 to {_PARAM_BITS} bits wide")
    if int(value.bit) + int(value.width) > _PARAM_BITS:
        raise RecordError(f"{where}: bits {value.bit}..{value.bit + value.width - 1} run past "
                          f"the parameter's {_PARAM_BITS}")
    return _ROW.pack(name, int(value.param), int(value.bit), int(value.width))


def _check_place(value: Value, where: str, cells: bool) -> None:
    """Refuse a value's parameter past an image's, or with `cells` a header cell past the header."""
    if cells and not 0 <= int(value.param) < NxsMap.MAP_LATCH_SIZE:
        raise RecordError(f"{where}: cell {value.param:#06x} lies past the header")
    if not cells and not 0 <= int(value.param) < NxsDriverImage.MAX_PARAMS:
        raise RecordError(f"{where}: parameter {value.param} past the "
                          f"{NxsDriverImage.MAX_PARAMS} an image declares")
