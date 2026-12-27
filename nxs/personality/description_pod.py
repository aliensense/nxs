# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""Where a pod answers and what it reports of itself: the address it
straps, the host's leaf I²C buses, and the sweep of one bus at a set of
addresses, each asked as the pod door's probe asks. The aliases the
installed NXS Hub packs present a pod at are the camera family's sweep's
(`camera.scan.pod_addresses`). The pod's block names its runner library,
`RUNNER_LIBRARY` at `library_path()`, as a host names its frame library
(`nxs.device_library`). It holds what a device answers with beside the
kernel's `nxs.description`: the identity pins a declaration asserts on a
device, the NXS Pod and NXS Module classes by type, and a live device read
through one of its doors."""

from __future__ import annotations

import glob
import os
import re
import sys
from dataclasses import dataclass, replace
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

from nxs._generated_constants import NxsDevices, NxsMap
from nxs.personality import transports
from nxs.personality.capabilities import stated_bus
from nxs.description import (REQUIRED, Description, DescriptionError, device_ports, device_values, from_records,
                             of_type, offered)
from nxs.personality.pins import CHROMACITY, HOST_ADDRESS, is_camera
from nxs.personality.served_name import Served, TypeUnread, served
from nxs.device_library import RUNNER_LIBRARY, library_path  # noqa: F401
from nxs.records.present import RowPresentation
from nxs.records.identity import IdentityHead
from nxs.records.parameters import Parameter

#: The register-map address every pod straps; its camera map is one above it.
STRAPPED = (int(NxsDevices.RBDevice.NXS),)

# Kernel adapter name of an i2c-mux child, e.g. "i2c-2-mux (chan_id 1)";
# group 1 is the parent adapter number.
_MUX_CHILD_NAME = re.compile(r"^i2c-(\d+)-mux\b")


@dataclass
class Answer:
    """A pod that answered, with what it reported of itself (blank where a
    read raised), and the bus and address an I²C sweep found it at. `click_bus` is the bus its Click runs
    on where the Click's personality does not start with it (`capabilities.stated_bus`)."""

    serial: str = ""
    fw_version: str = ""
    personality: str = ""
    #: Why the Click it runs has no `personality` here, "" where it has one or runs none.
    unread: str = ""
    click_bus: str = ""
    bus: str = ""
    address: Optional[int] = None


def i2c_buses() -> List[str]:
    """Every probeable I2C device node, one per underlying bus, preferring a
    stable udev alias over the enumerated name. Mux parents are excluded: a
    probe on one lands on whichever child channel the mux selects."""
    by_node = {}
    for path in sorted(glob.glob("/dev/i2c-*"), key=lambda p: (not os.path.islink(p), p)):
        by_node.setdefault(os.path.realpath(path), path)
    buses = sorted(by_node.values())
    mux_parents = set()
    for bus in buses:
        if m := _MUX_CHILD_NAME.match(_adapter_name(bus)):
            mux_parents.add(f"i2c-{m.group(1)}")

    return [b for b in buses if os.path.basename(os.path.realpath(b)) not in mux_parents]


def _reported(transport) -> Answer:
    """What the pod on the open `transport` reports of itself, up to the first read that raises."""
    answer = Answer()
    try:
        raw = transport.read_serial()
        answer.serial = raw.hex() if raw else ""
        answer.fw_version = transport.read_fw_version() or ""
        answer.personality = answered_type(transport)
        answer.click_bus = stated_bus(transport)
    except TypeUnread as unread:
        answer.unread = str(unread)
    except Exception:
        pass

    return answer


def inspect(transport, answers: Optional[Callable[[object], bool]] = None) -> Optional[Answer]:
    """What answered on an open transport, `answers(transport)` deciding
    presence (one probe by default); None when nothing did. What the pod
    reports of itself is best-effort: a read that raises leaves its field
    blank. The transport is closed either way."""
    try:
        try:
            alive = answers(transport) if answers is not None else transport.probe()
        except Exception:
            return None
        if not alive:
            return None
        return _reported(transport)
    finally:
        try:
            transport.close()
        except Exception:
            pass


def answering(bus: str, addresses: Iterable[int], opener=None) -> List[Answer]:
    """The pods answering on one I2C bus at `addresses` (the strap and the
    installed NXS Hub packs' pod aliases, `camera.scan.pod_addresses`), each
    asked as the pod door's probe asks (`nxs.personality._libnxs_map.pod_answers`): a pod's probe can
    land inside its own transfer and NAK once. A bus that does not open
    ends the sweep with one line naming why. The opener defaults to the one
    `nxs.personality.transports` holds at the call."""
    from nxs.personality._libnxs_map import pod_answers

    opener = opener or transports.open_client
    found = []
    for address in addresses:
        try:
            transport = opener("i2c", bus=bus, address=address)
        except Exception as e:
            # The bus is unusable and the next address will not fare better; name
            # the reason, since it reads like "no board here" otherwise.
            print(f"scan: {bus}: {e}", file=sys.stderr)
            break
        answer = inspect(transport, pod_answers)
        if answer is not None:
            answer.bus, answer.address = bus, int(address)
            found.append(answer)
    return found


def serial_at(bus, address: int) -> Optional[str]:
    """The serial of the NXS Pod answering at `address` on the open bus
    `bus` the caller keeps, in hex, `?` where it reads none; None where no
    pod answers there or its probe or read fails."""
    from nxs.personality import _libnxs_pod

    try:
        pod = _libnxs_pod.I2cPod.on_bus(bus, address)
    except OSError:
        return None
    try:
        if not pod.probe():
            return None
        serial = pod.read_serial()
        return bytes(serial).hex() if serial else "?"
    except Exception:
        # A pod that answers its probe and then fails its read is passed over as one that does not answer.
        return None
    finally:
        pod.close()


def _adapter_name(bus: str) -> str:
    """The kernel adapter name behind a `/dev/i2c-N` node ('' when
    unreadable, e.g. off-Linux)."""
    node = os.path.basename(os.path.realpath(bus))
    try:
        with open(f"/sys/class/i2c-dev/{node}/device/name", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


# ── a device's description ─────────────────────────────────────────────

ModuleKind = NxsMap.ModuleKind

#: The compatible of every NXS pod; its identity and its rows are read live.
POD_COMPATIBLE = "aliensense,nxs"
#: The identity fields a declaration pins on a block; `node_id` is where a Cyphal device answers.
ADDRESS, SERIAL, FIRMWARE, NODE_ID = "address", "serial", "firmware", "node_id"
#: The pins a live device takes: its address, its serial and the firmware it runs.
POD_PINS = (ADDRESS, SERIAL, FIRMWARE)
#: The pins an NXS Module takes: a live device's, and the node-ID it answers at on its serial link.
MODULE_PINS = (*POD_PINS, NODE_ID)
#: The bare NXS Module's type, the class a module personality runs on.
MODULE_TYPE = "nxs-module"
#: Bytes of the `SERIAL` region, the chip's UID96.
_UID_LEN = 12
#: The type a declaration names an NXS Pod by.
POD_TYPE = "nxs-pod"
#: The pod modules a declaration names by type, by the class each is and the
#: records its own trailer serves: `nxs-pod` a pod with a head or none,
#: `nxs-module` a compute module running the NXS map.
POD_TYPES = {POD_TYPE: (ModuleKind.POD, "pod_records"), MODULE_TYPE: (ModuleKind.MODULE, "module_records")}


def from_door(door, records: Optional[Sequence[Tuple[int, bytes]]] = None) -> Description:
    """A live device's description through one of its doors: the firmware
    version from the header, the serial from the `DEVICE` region, and the
    records its trailers carry. A driver door describes its block by its
    description's first trailer (`door_records`), as `from_records` reads
    it. A main door serves its personalities' trailers and the device's own
    trailer last, which names the device in its `IDENTITY` and carries its
    ports and values: the door's address, and the rows it serves, each
    reading as its trailer's PRESENTATION record says, else in its own
    unit, with the port rows of its class (`_served_port_rows`).
    `records` are a driver door's records where the caller read them.
    DescriptionError for a main door whose last trailer names no device."""
    header = door.header()
    major, minor = header["fw"]
    fw = (int(major), int(minor), int(header["fw_patch"]))
    device = door.region(NxsMap.RegionType.DEVICE)
    serial = bytes(door.read(device["base"], _UID_LEN)) if device is not None else bytes(_UID_LEN)
    if int(header["door"]) == NxsMap.Door.DRIVER:
        return _from_driver_door(door, records, fw, serial)
    return _from_main_door(door, header, fw, serial)


def _from_driver_door(door, records: Optional[Sequence[Tuple[int, bytes]]], fw: Tuple[int, int, int],
                      serial: bytes) -> Description:
    """A driver door's description: its first trailer's records, with the
    firmware and the serial the door serves."""
    if records is None:
        records = door_records(door)
    try:
        described = pinned(from_records(records))
    except ValueError as exc:
        raise DescriptionError(f"the camera door @{door.address:#04x} serves a description "
                               f"that does not read: {exc}") from None
    return replace(described, identity=replace(described.identity, fw=fw, serial=serial))


def _from_main_door(door, header, fw: Tuple[int, int, int], serial: bytes) -> Description:
    """A main door's description: the device its own trailer names, the rows
    it serves and the port rows of its class."""
    from nxs.personality import records as records_mod
    from nxs.records.fields import RecordError
    from nxs.records.identity import own_identity

    trailers = door.trailers()
    own = trailers[-1] if trailers else []
    try:
        head = own_identity(own)
    except RecordError as exc:
        raise DescriptionError(f"the door @{door.address:#04x} names no device: {exc}") from None
    identity = replace(head, address=int(door.address), fw=fw, serial=serial)
    read = [{r.name: p for r, p in zip(records_mod.param_rows(t), records_mod.presentation(t))}
            for t in trailers]
    shown = [replace(row, present=(read[owner].get(row.name) if owner < len(read) else None)
                                 or RowPresentation(unit=row.unit, exponent=0))
             for row, owner in zip(door.rows(), door.owners())]
    rows = _served_port_rows(header.get("module_kind"), shown, f"the door @{door.address:#04x}")
    return Description(identity=identity, ports=device_ports(own), rows=rows,
                       pins=POD_PINS, values=device_values(own))


def pinned(described: Description) -> Description:
    """`described`, read from an image's records, with the pins a
    declaration asserts on it: `address` where its identity has an address
    and no row of its own takes that name (a serializer's, the address the
    graph moves it to from the one it straps), and a camera head's
    `required`, `chromacity` and `host_address` (`is_camera`)."""
    own = described.identity.address and all(row.name != ADDRESS for row in described.rows)
    camera = (REQUIRED, CHROMACITY, HOST_ADDRESS) if is_camera(described.ports) else ()
    return replace(described, pins=((ADDRESS,) if own else ()) + camera)


def _served_port_rows(module_kind: Optional[int], served: Sequence[Parameter],
                      where: str) -> Tuple[Parameter, ...]:
    """The rows a device of the class `module_kind` serves at `where`, with
    the port rows its class states (`port_rows`), which hold whether the
    device answers or not. A served row named as a port row is that row
    where it takes the same values; DescriptionError names the row, both
    values and the class's type where it does not."""
    node_type = next((name for name, (kind, _records) in POD_TYPES.items() if kind == module_kind), None)
    stated = port_rows(node_type) if node_type is not None else ()
    by_name = {row.name: row for row in served}
    for row in stated:
        theirs = by_name.get(row.name)
        if theirs is not None and (theirs.is_range, tuple(theirs.values), theirs.default) != (
                row.is_range, tuple(row.values), row.default):
            raise DescriptionError(f"{node_type}: {where} serves {row.name} {offered(theirs)}, and "
                                   f"{node_type} states {offered(row)}")
    return (*served, *(row for row in stated if row.name not in by_name))


def door_records(door) -> List[Tuple[int, bytes]]:
    """The records a camera door describes its block by: its description's
    first trailer, a pod's camera personality's or an NXS Camera's own,
    byte for byte as the compiler wrote it. DescriptionError for a door
    that serves no trailer or one that does not read."""
    from nxs.personality._libnxs_map import MapRefused

    try:
        trailers = door.trailers()
    except (MapRefused, ValueError) as exc:
        raise DescriptionError(f"the camera door @{door.address:#04x} serves a description that "
                               f"does not read: {exc}") from None
    if not trailers or not trailers[0]:
        raise DescriptionError(f"the camera door @{door.address:#04x} serves no description")
    return trailers[0]


def pod_product(module_kind: int) -> str:
    """The product name a device's class prints: an NXS Module's names it,
    every other class the NXS Pod."""
    return "NXS Module" if module_kind == ModuleKind.MODULE else "NXS Pod"


def pod_from_records(node_type: str = POD_TYPE) -> Description:
    """A pod or an NXS Module as its own trailer's records describe it
    (`records_device`): its ports and its values, the pins a live device
    takes, its port rows (`port_rows`), and none of its own rows until it
    answers."""
    from nxs.personality.records_device import module_records, pod_records

    module_kind, records = POD_TYPES[node_type]
    own = {"pod_records": pod_records, "module_records": module_records}[records]()
    return Description(identity=IdentityHead(compatible=POD_COMPATIBLE,
                                             product=pod_product(module_kind)),
                       ports=device_ports(own), rows=port_rows(node_type),
                       pins=MODULE_PINS if node_type == MODULE_TYPE else POD_PINS, live=False,
                       values=device_values(own))


def port_rows(node_type: str = MODULE_TYPE) -> Tuple[Parameter, ...]:
    """The rows a pod class of `POD_TYPES`, the NXS Module by default, states
    of its ports, its records' in `records_device.PORT_ROWS`: the module's
    receiver limits, whether its bare records, a module personality's image
    or its door (`_served_port_rows`) describe the module; none for an NXS Pod."""
    from nxs.personality.records_device import PORT_ROWS

    return PORT_ROWS.get(POD_TYPES[node_type][1], ())


def running_click(client) -> Optional[str]:
    """The type of the click personality a pod runs, among those this host holds; None for another."""
    from nxs.discovery import click_personality_for

    return click_personality_for(served(client))


def answered_type(client) -> str:
    """The type a sweep names the click personality a pod runs by: the one this host holds, else the one the
    image names, else its name; "" where the pod runs none. TypeUnread where the read of its type failed: its 8
    letters may be another one's."""
    from nxs.discovery import click_personality_for

    runs = served(client)
    if runs.unread:
        raise TypeUnread(runs)

    return (click_personality_for(runs) or runs.type or runs.name) if runs.name else ""


def whole_name(client) -> str:
    """The name of the click personality a pod runs: whole where the pod serves it whole or this host holds
    the personality, else as its type spells it (`Served.spelled`); "" where it runs none."""
    runs = served(client)

    return known_name(runs) or runs.spelled()


def known_name(runs: Served) -> str:
    """The whole name of the click personality `runs` where this host knows it: served whole, or carried by the
    personality of its type this host holds; "" where it does not."""
    from nxs.discovery import carried_name, click_personality_for

    if not runs.cut:
        return runs.name
    held = click_personality_for(runs)

    return (carried_name(held) if held is not None else None) or ""


def running_row(client, name: str) -> Optional[Parameter]:
    """The row `name` of the click personality a pod runs, from that
    personality's description; None where no installed personality is the
    one the pod runs, or it has no such row."""
    from nxs.description import UnknownType

    try:
        module = running_click(client)
        return of_type(module).row(name) if module else None
    except (KeyError, UnknownType, DescriptionError):
        return None
