# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The bus ports a machine offers, named for their device: an I²C adapter
`i2c-<N>` at `/dev/i2c-<N>`, a CAN interface `can<N>`, a serial device
`tty<name>` at `/dev/tty<name>` or a `/dev/serial/by-id/` name. A machine
offers every such port by its name, whether the device is plugged in or not:
whether it answers is `nxs describe`'s to say. The running machine's own
description also lists each SocketCAN interface it has (`links`). A serial
port states its rate in a row named for it, `<port>_baud`."""

from __future__ import annotations

import glob
import os
import re
from pathlib import Path

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.personality.dsl.fields import Port
from nxs.records.parameters import Parameter
from nxs.records.present import RowPresentation

PortDirection = NxsMap.PortDirection
PortType = NxsMap.PortType

#: The rates a Cyphal/serial link runs at, in baud; the transport's default first.
BAUDS = (460800, 9600, 19200, 38400, 57600, 115200, 230400, 921600)
#: The serial device names udev gives under `/dev/serial/by-id/`.
BY_ID = "/dev/serial/by-id"
_I2C = re.compile(r"^i2c-\d+$")
_CAN = re.compile(r"^v?can\d+$")
_TTY = re.compile(r"^tty[A-Za-z0-9_]+$")
_BY_ID = re.compile(r"^(usb|pci|platform)-[A-Za-z0-9_.:+-]+$")
_DEV_I2C = re.compile(r"^/dev/(i2c-\d+)$")
_DEV_TTY = re.compile(r"^/dev/(tty[A-Za-z0-9_]+)$")
#: Where the kernel lists its network interfaces, and a CAN interface's type there (`ARPHRD_CAN`).
SYS_CLASS_NET = Path("/sys/class/net")
_ARPHRD_CAN = "280"


def _is_serial(name: str) -> bool:
    return bool(_TTY.match(name) or _BY_ID.match(name))


def bus_port(name: str) -> tuple[Port, tuple[Parameter, ...]] | None:
    """The port a machine offers under `name` and the rows that state its
    attributes; None for a name that names no bus device."""
    if _I2C.match(name):
        return Port(name, PortType.I2C, PortDirection.OUTPUT), ()
    if _CAN.match(name):
        return Port(name, PortType.CYPHAL_CAN, PortDirection.BUS), ()
    if _is_serial(name):
        return Port(name, PortType.CYPHAL_SERIAL, PortDirection.OUTPUT), (baud_row(name),)
    return None


#: The names `bus_port` offers, as a reader writes them: the form, the port's
#: type and direction, and the attributes its rows state (`nxs describe` lists them).
bus_port.forms = (("i2c-<N>", PortType.I2C, PortDirection.OUTPUT, ()),
                  ("can<N>", PortType.CYPHAL_CAN, PortDirection.BUS, ()),
                  ("tty<name>", PortType.CYPHAL_SERIAL, PortDirection.OUTPUT, ("baud",)))


def _read(path: Path) -> str:
    """The stripped text of a `/sys` attribute, empty where it cannot be read."""
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def can_interfaces(sys_class_net: Path = SYS_CLASS_NET) -> list[tuple[str, bool]]:
    """Every SocketCAN interface `sys_class_net` lists, as `(name, is_up)`:
    an adapter with no kernel driver bound has none, and one never brought
    up carries nothing."""
    return [(entry.parent.name, _read(entry.parent / "operstate") not in ("", "down", "unknown"))
            for entry in sorted(sys_class_net.glob("*/type")) if _read(entry) == _ARPHRD_CAN]


def links() -> tuple[str, ...]:
    """The Cyphal links this machine has, as the ports its own description
    lists: each SocketCAN interface by name, up or not. A serial link is a
    port where a declaration names it."""
    return tuple(name for name, _up in can_interfaces() if _CAN.match(name))


def usb_serial() -> list[str]:
    """The serial devices on this machine's USB, each by the stable name udev gives it under `BY_ID`, in
    order: a device on another bus, a UART or a PCI card, is left out."""
    return sorted(path for path in glob.glob(f"{BY_ID}/usb-*") if _BY_ID.match(Path(path).name))


def stands(route) -> bool:
    """Whether this machine has the bus the route `route` of a device rides (`LinkSpec`): its I²C adapter, its CAN
    interface or its serial port, whatever answers on it. A rig's declaration read on another machine names buses
    that one lacks."""
    if route.transport == "i2c":
        return bool(route.bus) and os.path.realpath(route.bus) in map(os.path.realpath, glob.glob("/dev/i2c-*"))
    if route.transport == "cyphal-can":
        return route.iface in [name for name, _up in can_interfaces()]

    return route.transport == "cyphal-serial" and bool(glob.glob(glob.escape(route.port)))


def baud_row(port: str) -> Parameter:
    """The rate row of a serial port, named for it as an attribute row is."""
    return Parameter(name=f"{port.lower().replace('.', '_')}_baud", unit="Bd",
                     id=NxsMap.ParamId.CUSTOM, kind=NxsDriverImage.ParamKind.APPLY,
                     values=tuple(sorted(BAUDS)), default=BAUDS[0], is_range=False,
                     present=RowPresentation(unit="Bd", exponent=0))


def _serial_route(name: str, rows: dict[str, int]) -> dict[str, object]:
    """The route of a serial port, its rate stated where the declared one
    is not the transport's default."""
    out: dict[str, object] = {"transport": "cyphal-serial",
                              "port": f"/dev/{name}" if _TTY.match(name) else f"{BY_ID}/{name}"}
    baud = rows.get(baud_row(name).name)
    if baud is not None and int(baud) != BAUDS[0]:
        out["baud"] = int(baud)
    return out


def route(name: str, rows: dict[str, int] | None = None) -> dict[str, object]:
    """The route a bus port names, as `schema.parse_route` takes it, less
    the pod's own address or node id; `rows` holds the machine's declared
    values by parameter name. KeyError for a name that names no bus device."""
    if _I2C.match(name):
        return {"transport": "i2c", "bus": f"/dev/{name}"}
    if _CAN.match(name):
        return {"transport": "cyphal-can", "iface": name}
    if _is_serial(name):
        return _serial_route(name, rows or {})
    raise KeyError(name)


def _matched(pattern: re.Pattern, text: str) -> str | None:
    found = pattern.match(text)
    return found.group(1) if found else None


def _serial_port_name(device: str) -> str | None:
    if device.startswith(BY_ID + "/"):
        name = device[len(BY_ID) + 1:]
        return name if _BY_ID.match(name) else None
    return _matched(_DEV_TTY, device)


def port_name(transport: str, device: str) -> str | None:
    """The port a machine offers for a route's device: the name that `route`
    takes back to the device; None for a device no such name reaches."""
    if transport == "cyphal-can":
        return device if _CAN.match(device) else None
    if transport == "i2c":
        return _matched(_DEV_I2C, device)
    return _serial_port_name(device)


__all__ = ["BAUDS", "BY_ID", "SYS_CLASS_NET", "baud_row", "bus_port", "can_interfaces", "links", "port_name",
           "route", "usb_serial"]
