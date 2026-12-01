"""The PORTS record: the typed ports a personality's device offers, one
`PORT_ROW_SIZE` row each, in declaration order. A graph connects a port only
to a port of its type, and a row takes any type a family registers
(`nxs.ports`). The row layout is `PortField` in constants/nxs_map.yaml."""

from __future__ import annotations

import dataclasses
from typing import List, Sequence, Tuple

from nxs import ports
from nxs._generated_constants import NxsMap
from nxs.records.fields import PORTS, RecordError, _check_list, layout_struct

PortType = NxsMap.PortType
PortDirection = NxsMap.PortDirection
#: The names of a clock lane's modes, each at its `ClockMode` value: the
#: labels of a row that states a port's `clock_mode` attribute.
CLOCK_MODE_LABELS = ("continuous", "non-continuous")

@dataclasses.dataclass(frozen=True)
class Port:
    """A typed connection point of a personality's device, one row of the
    PORTS record: a graph connects a port only to a port of its type, and a
    `VALUE` port carries a value the executor copies. A port's attributes, a
    csi port's lanes, are rows of the block named for the port."""
    name: str
    type: int
    direction: int


Field = NxsMap.PortField
#: Bytes of the name field; a name keeps its last byte NUL.
_NAME_LEN = Field.TYPE - Field.NAME
#: One row: name, type, direction, and the reserved bytes after them as 0.
ROW = layout_struct(NxsMap.PORT_ROW_SIZE, (
    (Field.NAME, f"{_NAME_LEN}s"), (Field.TYPE, "B"), (Field.DIRECTION, "B")))


def encode_ports(ports: Sequence[Port], what: str) -> bytes:
    """The PORTS payload: the ports in declaration order, `MAX_PORT_ROWS` at
    most, each name once."""
    _check_list([port.name for port in ports], NxsMap.MAX_PORT_ROWS, what, "ports, a personality declares",
                "declared twice, and a port's name is unique in its personality")
    return b"".join(_encode_row(port, what) for port in ports)


def decode_ports(payload: bytes) -> List[Port]:
    """The PORTS payload back to its ports. A type or direction this tool
    does not know comes back as its number."""
    if len(payload) % ROW.size:
        raise RecordError(f"PORTS record of {len(payload)} B is not whole "
                          f"{ROW.size}-byte rows")
    ports = []
    for pos in range(0, len(payload), ROW.size):
        name, port_type, direction = ROW.unpack_from(payload, pos)
        label = name.rstrip(b"\0")
        try:
            text = label.decode("ascii")
        except UnicodeDecodeError:
            raise RecordError(f"PORTS row {label!r} carries a byte past ASCII in its "
                              f"name") from None
        ports.append(Port(text, port_type, direction))
    return ports


def port_rows(records: Sequence[Tuple[int, bytes]]) -> List[Port]:
    """The ports a trailer's PORTS record declares, none when it carries no
    record."""
    return decode_ports({int(t): bytes(p) for t, p in records}.get(PORTS, b""))


def _check_type(port: Port, where: str) -> None:
    """Refuse a port's type that is no number, or a number no family registers."""
    if not isinstance(port.type, int) or isinstance(port.type, bool):
        raise RecordError(f"{where}: type {port.type!r} is no registered port type")
    if ports.find(port.type) is None:
        raise RecordError(f"{where}: type {port.type:#04x} is no registered port type")


def _encode_row(port: Port, what: str) -> bytes:
    where = f"{what} {port.name}"
    try:
        name = str(port.name).encode("ascii")
    except UnicodeEncodeError:
        raise RecordError(f"{where}: a port's name is ASCII") from None
    if not name or len(name) >= _NAME_LEN:
        raise RecordError(f"{where}: a port's name takes 1 to {_NAME_LEN - 1} characters")
    _check_type(port, where)
    if port.direction not in PortDirection._NAMES:
        raise RecordError(f"{where}: direction {port.direction!r} is not a PortDirection")
    if port.type == PortType.CONNECTOR and port.direction != PortDirection.BUS:
        raise RecordError(f"{where}: a connector is a bus port, and its members carry the directions")
    return ROW.pack(name, port.type, port.direction)
