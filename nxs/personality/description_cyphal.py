# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A Cyphal device's description, read from the registers it serves: the
mutable ones whose value fits a row are rows, the subjects it publishes
are outputs, the subjects it takes are inputs, and every other register is
a read-only readout. The bounds and the default a register's companions
state (`<name><`, `<name>>`, `<name>=`) are its row's. Between a register's
value and its row's served value the functions here convert, and
`nxs.description` prints and parses the row as it does any other."""

from __future__ import annotations

import math
import re
import struct
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, List, Mapping, Optional, Tuple

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.description import Description, PortDirection, PortType, present
from nxs.personality.description_pod import NODE_ID, SERIAL
from nxs.records.ports import Port
from nxs.records.identity import IdentityHead
from nxs.records.output_rows import OutputRow
from nxs.records.parameters import Parameter
from nxs.records.present import RowPresentation


def describe(node) -> Description:
    """A Cyphal device's description, read from what the device serves
    (`nxs.personality.cyphal_node.CyphalNode`): the identity its `GetInfo` names, the
    compatible its name, the serial its unique ID, the firmware its software
    version and the product the name's last word. Its ports are the bus it
    answers on, `can` or `serial`, and a Cyphal/CAN input named for each
    subject it takes (`uavcan.sub.<name>.id`). Its outputs are the subjects
    it publishes (`uavcan.pub.<name>.id`), each with the type
    `uavcan.pub.<name>.type` names as its unit. Each mutable register whose
    value fits a row is one (`_register_row`); every other register is a
    readout. `uavcan.node.id` is the `node_id` pin's, and the registers that
    state another's bounds and default are that row's."""
    registers = dict(node.registers)
    bus = (Port("serial", PortType.CYPHAL_SERIAL, PortDirection.INPUT) if node.transport == "cyphal-serial"
           else Port("can", PortType.CYPHAL_CAN, PortDirection.BUS))
    ports: List[Port] = [bus]
    rows: List[Parameter] = []
    outputs: List[OutputRow] = []
    readouts: List[Tuple[str, str]] = []
    for name, register in node.registers:
        if _not_described(name):
            continue
        published, taken = _PUBLISHED.match(name), _TAKEN.match(name)
        if published:
            outputs.append(_output_row(published.group(1), registers))
        if taken and all(port.name != taken.group(1) for port in ports):
            ports.append(Port(taken.group(1), PortType.CYPHAL_CAN, PortDirection.INPUT))
        row = _register_row(name, register, registers) if register.mutable else None
        if row is not None:
            rows.append(row)
        else:
            readouts.append((name, register_text(register.value)))
    major, minor = node.software
    identity = IdentityHead(fw=(int(major), int(minor), 0), serial=bytes(node.unique_id),
                            compatible=node.name, product=node.name.rsplit(".", 1)[-1])
    return Description(identity=identity, ports=tuple(ports), rows=tuple(rows), pins=(NODE_ID, SERIAL),
                       outputs=tuple(outputs), readouts=tuple(readouts))


def _not_described(name: str) -> bool:
    """Whether a register is no row and no readout: the node-ID the pin
    names, a hidden one, or one that states another's bound or default."""
    return name == CYPHAL_NODE_ID or name.startswith("*") or name.endswith(_BOUND_SUFFIXES)


def _output_row(subject: str, registers: Mapping[str, Any]) -> OutputRow:
    """The output a published subject is, its unit the type its
    `uavcan.pub.<subject>.type` register names."""
    typed = registers.get(f"uavcan.pub.{subject}.type")
    return OutputRow(name=subject, unit=register_text(typed.value) if typed else "",
                     semantic=0, type=0, count=1, at=0, scale=1.0)


#: The register a Cyphal device's node-ID lives in, which its `node_id` pin names.
CYPHAL_NODE_ID = "uavcan.node.id"
#: The suffixes of the registers that state another register's maximum, minimum and default.
_MAX_SUFFIX, _MIN_SUFFIX, _DEFAULT_SUFFIX = "<", ">", "="
_BOUND_SUFFIXES = (_MAX_SUFFIX, _MIN_SUFFIX, _DEFAULT_SUFFIX)
_PUBLISHED = re.compile(r"^uavcan\.pub\.(.+)\.id$")
_TAKEN = re.compile(r"^uavcan\.sub\.(.+)\.id$")
#: A row's cell, signed and unsigned.
_I32 = (-(1 << 31), (1 << 31) - 1)
_U32 = (0, (1 << 32) - 1)
#: The values each integer variant holds.
_INTEGER_BOUNDS = {"integer8": (-(1 << 7), (1 << 7) - 1), "integer16": (-(1 << 15), (1 << 15) - 1),
                   "integer32": _I32, "integer64": (-(1 << 63), (1 << 63) - 1),
                   "natural8": (0, (1 << 8) - 1), "natural16": (0, (1 << 16) - 1),
                   "natural32": _U32, "natural64": (0, (1 << 64) - 1)}
#: The decimals a real register's row resolves: at least, and at most.
_REAL_DECIMALS = (3, 9)
#: The struct format a real variant rounds through.
_REAL_FORMATS = {"real64": "<d", "real32": "<f", "real16": "<e"}
#: The names a boolean register's row gives its values.
_BOOLEAN_LABELS = ("false", "true")


def _register_row(name: str, register, registers: Mapping[str, Any]) -> Optional[Parameter]:
    """The row a mutable register's value fits, None for one it fits not:
    a string, bytes, an array or an empty value, an integer whose span
    passes the row's 32-bit cell, a real that is no finite number. A
    boolean names its values; an integer spans its variant or the bounds its
    `<name><` and `<name>>` registers state; a real spans the signed cell at
    the decimals its values need, at least three. The default is the
    `<name>=` register's, else the value the device held when read."""
    value = register.value
    if value.type in ("empty", "string", "unstructured") or len(value.elements) != 1:
        return None
    current = value.elements[0]
    lo, hi, default = (_bound(registers, name + suffix, value.type)
                       for suffix in (_MIN_SUFFIX, _MAX_SUFFIX, _DEFAULT_SUFFIX))
    held = current if default is None else default
    common = dict(name=name, unit="", id=NxsMap.ParamId.CUSTOM, kind=NxsDriverImage.ParamKind.APPLY)
    if value.type == "bit":
        return Parameter(**common, values=(0, 1), default=int(bool(held)), is_range=False,
                         present=RowPresentation("", 0, _BOOLEAN_LABELS))
    if value.type in _INTEGER_BOUNDS:
        return _integer_row(common, value.type, lo, hi, held)
    if value.type not in _REAL_FORMATS:
        return None
    return _real_row(common, value.type, (current, lo, hi, default), held)


def _bound(registers: Mapping[str, Any], name: str, variant: str):
    """The single element of register `name` where it is of `variant`, else None."""
    other = registers.get(name)
    if other is None or other.value.type != variant or len(other.value.elements) != 1:
        return None
    return other.value.elements[0]


def _integer_row(common: dict, variant: str, lo, hi, held) -> Optional[Parameter]:
    """An integer register's row: its variant's span or the bounds stated,
    None where that span passes the row's 32-bit cell."""
    signed = variant.startswith("integer")
    lo = _INTEGER_BOUNDS[variant][0] if lo is None else int(lo)
    hi = _INTEGER_BOUNDS[variant][1] if hi is None else int(hi)
    cell = _I32 if signed else _U32
    if not cell[0] <= lo <= hi <= cell[1]:
        return None
    return Parameter(**common, values=(lo, hi, 1), default=min(max(int(held), lo), hi), is_range=True,
                     is_signed=signed, present=RowPresentation("", 0))


def _real_row(common: dict, variant: str, stated: Tuple[Any, Any, Any, Any], held) -> Optional[Parameter]:
    """A real register's row over the signed cell, at the decimals its
    stated values need; None for a value that is no finite number or one
    the cell cannot hold. `stated` is (current, lo, hi, default)."""
    _, lo, hi, _ = stated
    decimals = _real_decimals([float(x) for x in stated if x is not None], variant)
    if decimals is None:
        return None
    lo_raw = _I32[0] if lo is None else _scaled(lo, decimals)
    hi_raw = _I32[1] if hi is None else _scaled(hi, decimals)
    return Parameter(**common, values=(lo_raw, hi_raw, 1),
                     default=min(max(_scaled(held, decimals), lo_raw), hi_raw), is_range=True,
                     is_signed=True, present=RowPresentation("", -decimals))


def _real_decimals(numbers: List[float], variant: str) -> Optional[int]:
    """The decimals a real row resolves `numbers` at: those the numbers
    need, at least three and at most nine, fewer while one passes the
    signed cell. None where a number is no finite one or passes the cell at
    no decimals."""
    if not all(math.isfinite(x) for x in numbers):
        return None
    decimals = min(max([_REAL_DECIMALS[0], *(_decimals(x, variant) for x in numbers)]), _REAL_DECIMALS[1])
    while decimals > 0 and any(abs(_scaled(x, decimals)) > _I32[1] for x in numbers):
        decimals -= 1
    if any(abs(_scaled(x, decimals)) > _I32[1] for x in numbers):
        return None
    return decimals


def _decimals(number: float, variant: str) -> int:
    """The decimals of the shortest text that reads back as `number` at the
    variant's precision."""
    exponent = _shortest(number, variant).as_tuple().exponent
    return max(0, -int(exponent))


def _shortest(number: float, variant: str) -> Decimal:
    packed = struct.pack(_REAL_FORMATS[variant], number)
    for digits in range(1, 18):
        text = f"{number:.{digits}g}"
        if struct.pack(_REAL_FORMATS[variant], float(text)) == packed:
            return Decimal(text)
    return Decimal(repr(number))


def _scaled(number: float, decimals: int) -> int:
    """A real as a row's served value at `decimals`, rounded half to even."""
    return int(Decimal(float(number)).scaleb(decimals).to_integral_value(rounding=ROUND_HALF_EVEN))


def register_raw(row: Parameter, value) -> Optional[int]:
    """A Cyphal register's value (`nxs.personality._libnxs_cyphal.RegisterValue`) as the
    served value of its row: a boolean 0 or 1, an integer as it is, a real
    at the row's decimals, rounded; None for a value the row reads not, of
    another dimension or no finite number."""
    if value.type in ("empty", "string", "unstructured") or len(value.elements) != 1:
        return None
    number = value.elements[0]
    if value.type == "bit":
        return int(bool(number))
    if value.type in _REAL_FORMATS:
        return _scaled(number, -present(row).exponent) if math.isfinite(float(number)) else None
    return int(number)


def register_value(row: Parameter, raw: int, like):
    """The register value of `like`'s variant (the value the device holds)
    that carries the row's served value `raw`."""
    from nxs.personality._libnxs_cyphal import RegisterValue

    if like.type == "bit":
        return RegisterValue("bit", (bool(raw),))
    if like.type in _REAL_FORMATS:
        return RegisterValue(like.type, (float(Decimal(int(raw)).scaleb(present(row).exponent)),))
    return RegisterValue(like.type, (int(raw),))


def register_text(value) -> str:
    """A register's value as a person reads it: a string's text, bytes in
    hex, a bit array's booleans and numbers separated by commas, a real in
    its shortest form."""
    if value.type == "string":
        return str(value.elements)
    if value.type == "unstructured":
        return bytes(value.elements).hex()
    if value.type == "bit":
        return ", ".join(_BOOLEAN_LABELS[int(bool(b))] for b in value.elements)
    if value.type in _REAL_FORMATS:
        return ", ".join(format(_shortest(float(x), value.type), "f") if math.isfinite(float(x)) else str(x)
                         for x in value.elements)
    return ", ".join(str(x) for x in value.elements)


__all__ = ["CYPHAL_NODE_ID", "describe", "register_raw", "register_text", "register_value"]
