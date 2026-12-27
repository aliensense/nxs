# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What `nxs generate` seeds from the buses no root holds: each NXS Pod the
families' sweep finds on a leaf I²C bus (`laws.swept`), and each NXS Pod
heard on a CAN interface that is up. A bus no root holds is no root, so
each such pod is a node on the host's port for its bus, named for the bus
and where it answers (`nxs-pod-i2c-1-30`, `nxs-pod-can0-10`), with the
Click it runs. A bus the host offers no port for is not swept, since a pod
there has nothing to connect to. An NXS Pod on a bare bus that runs
nothing is named by trial (`nxs.sensor.trial`), but where it holds a cam
personality, and a dry run tries none. A Cyphal device a heartbeat names on
a CAN interface that is up or on a declared serial port is read whole and
kept (`devices`), and a new declaration seeds it as a node of its own
(`device_nodes`). An NXS device a heartbeat names on a USB serial port that
serves output rows describes its outputs, and the block that takes such a
device seeds it with the cable to the connector its output reaches
(`described`). One on a USB serial port the host offers no port for is said
in a line and seeds nothing."""

from __future__ import annotations

import dataclasses
import errno
import itertools
import os
import re
from typing import Any, Collection, Dict, FrozenSet, List, Mapping, NamedTuple, Optional, Tuple

from ruamel.yaml.scalarint import HexInt

from nxs import _libnxs, blocks, discovery, laws
from nxs.personality import description_cyphal, description_pod
from nxs.personality import cyphal_node
from nxs.personality import _libnxs_pod
from nxs.personality import transports
from nxs._generated_constants import NxsDevices, NxsMap
from nxs.personality._libnxs_map import pod_answers
from nxs.personality.description_pod import ADDRESS, POD_TYPE, SERIAL, Answer, inspect
from nxs.personality.device_errors import DeviceRefused
from nxs.image import parse_trailer
from nxs.laws import Found
from nxs.personality import buses
from nxs.records.fields import RecordError
from nxs.records.describer import answered
from nxs.records.identity import own_identity
from nxs.sensor import trial
from nxs.suite import write
from nxs.suite.schema import LinkSpec

#: Where an NXS Pod answers on a bus nothing translates: its register map's strap.
STRAP = int(NxsDevices.RBDevice.NXS)
#: The pin of the node-ID an NXS Pod on CAN answers at.
CAN_NODE_ID = "can_node_id"
#: What an NXS Pod that runs no click personality runs, and the bus its node states.
NO_CLICK = ("", "")
#: What a sweep of one bus seeds: its nodes and its lines.
Seeded = Tuple[List[Found], List[str]]


class Device(NamedTuple):
    """A Cyphal device a link's heartbeat named: its route, at the node-ID it beats at, and its reading."""

    route: LinkSpec
    node: cyphal_node.CyphalNode


class Described(NamedTuple):
    """An NXS device on a USB serial port that describes its outputs: the host node, the host's port it
    answers on, its route at the node-ID it beats at, the bytes of its output rows, the host's description,
    the host's ports the declaration names a node at, the connector the command line names, None for none,
    and the declaration's path."""

    host: str
    port: str
    route: LinkSpec
    outputs: bytes
    owner: Any
    held: FrozenSet[str]
    named: Optional[str]
    declaration: str


class Read(NamedTuple):
    """What `described` reads of the NXS devices that describe their outputs: each one's nodes, the nodes of
    each one the declaration does not have, and the lines."""

    found: List[Found]
    lacked: List[Found]
    lines: List[str]


def seeded(host: str, owner: Any, dry_run: bool) -> Seeded:
    """Each NXS Pod on a leaf I²C bus no root of the block `owner` holds and on each CAN interface that is
    up, as nodes on the ports of the host node `host`, and the lines of each bus that did not open and of
    each trial. A `dry_run` tries no NXS Pod."""
    found: List[Found] = []
    lines: List[str] = []
    for bus in _bare(owner):
        more, said = _i2c(host, owner, bus, dry_run)
        found += more
        lines += said
    for iface in (name for name, up in buses.can_interfaces() if up):
        more, said = _can(host, owner, iface)
        found += more
        lines += said
    return found, lines


def _bare(owner: Any) -> List[str]:
    """The leaf I²C buses (`description_pod.i2c_buses`) but the camera connectors' of `owner`, which its
    roots hold."""
    listed = description_pod.i2c_buses()
    if not listed:
        return []
    stated = getattr(owner.describe().laws, "connectors", tuple)()
    held = {os.path.realpath(str(connector.bus)) for connector in stated if getattr(connector, "bus", None)}

    return [bus for bus in listed if os.path.realpath(bus) not in held]


def _port(owner: Any, name: Optional[str]) -> Optional[str]:
    """`name`, where the description of `owner` offers a port of it, its own or a bus by device name."""
    if name is None:
        return None
    described = owner.describe()
    offered = described.port(name) is not None or (described.buses is not None and described.buses(name) is not None)

    return name if offered else None


def _i2c(host: str, owner: Any, bus: str, dry_run: bool) -> Seeded:
    """Each NXS Pod the families' sweep finds on the leaf bus `bus`, opened once, with the Click it runs or
    its trial names (`_i2c_pod`); the line of a bus that does not open. A merged answer, whose serial reads
    `?`, is no NXS Pod, nor one another answer's serials or firmware string show merged (`_merged`)."""
    port = _port(owner, buses.port_name("i2c", os.path.realpath(bus)))
    if port is None:
        return [], []
    try:
        handle = _libnxs.Bus.open(_libnxs_pod._bus_path(bus))
    except OSError as exc:
        return [], [f"scan: {bus}: {os.strerror(exc.errno or errno.EIO)}"]
    found: List[Found] = []
    lines: List[str] = []
    with handle:
        entries = [entry for entry in laws.swept(handle).document.get("nxs_pods", ()) if entry["serial"] != "?"]
        for entry in entries:
            more, said = _i2c_pod(f"{host}.{port}", bus, handle, entry, {one["serial"] for one in entries}, dry_run)
            found += more
            lines += said
    return found, lines


def _i2c_pod(end: str, bus: str, handle, entry: Mapping[str, Any], seen: Collection[str], dry_run: bool) -> Seeded:
    """The NXS Pod of the sweep's `entry` on the open bus `handle` of `bus`, on the host's end `end`: pinned
    to its address where that is not the strap, in hex, and to its serial where that is not all zeros, with
    the Click it runs, else the one its trial names (`_tried`). A Click whose type does not read is a line and no
    node. An answer `_merged` judges several NXS Pods' at once is the `scan:` line of its reason."""
    address = int(entry["addr"])
    label = f"i2c {bus}@{address:#04x}"
    answer = inspect(_libnxs_pod.I2cPod.on_bus(handle, address), pod_answers)
    why = _merged(entry["serial"], seen, answer)
    if why is not None:
        return [], [f"scan: {label}: {why}: several NXS Pods answer there at once"]
    name = f"nxs-pod-{os.path.basename(bus)}-{address:02x}"
    pins: Dict[str, Any] = {ADDRESS: HexInt(address)} if address != STRAP else {}
    if entry["serial"].strip("0"):
        pins[SERIAL] = entry["serial"]
    runs, bus_stated = _ran(answer)
    lines = [f"{label}: {answer.unread}"] if answer is not None and answer.unread else []
    if not runs and not lines:
        (runs, bus_stated), lines = _tried(_libnxs_pod.I2cPod.on_bus(handle, address), label, dry_run)

    return [Found(name, POD_TYPE, pins, {end: (f"{name}.ser.i2c",)}), *discovery.found_click(name, runs, bus_stated)], lines


def _merged(serial: str, seen: Collection[str], answer: Optional[Answer]) -> Optional[str]:
    """Why an answer of `serial` is the open-drain AND of several NXS Pods answering one address at once,
    None for one pod's: a firmware string outside printable ASCII, or a serial that is the AND of two
    others `seen` on its bus."""
    if any(not 0x20 <= ord(c) < 0x7F for c in (answer.fw_version if answer is not None else "")):
        return "its firmware string is not printable ASCII"
    try:
        others = sorted((int(text, 16), text) for text in set(seen) if text != serial)
        mine = int(serial, 16)
    except ValueError:
        return None
    pair = next(((a, b) for (x, a), (y, b) in itertools.combinations(others, 2) if x & y == mine), None)

    return f"serial {serial} is the AND of {pair[0]} and {pair[1]}" if pair is not None else None


def _tried(client, label: str, dry_run: bool) -> Tuple[Tuple[str, str], List[str]]:
    """The click personality the NXS Pod `client` reaches, which runs nothing, is named by trial with the
    bus its node states (`trial.named`), with the trial's lines led by the pod's `label`; none where it holds a cam
    personality (`_camera_held`) or on a `dry_run`, each said in one line. The client is closed."""
    lines: List[str] = []
    try:
        held = _camera_held(client)
        if held:
            return NO_CLICK, [f"{label}: holds the cam personality {held}; no click personality is tried"]
        if dry_run:
            return NO_CLICK, [f"{label}: runs nothing; a run tries every personality"]
        return trial.named(client, label, lines.append), lines
    except (OSError, DeviceRefused) as exc:
        return NO_CLICK, [*lines, f"{label}: the trial failed: {exc}"]
    finally:
        client.close()


def _camera_held(client) -> str:
    """The cam personality the CAMERA socket of the NXS Pod `client` reaches holds: by the compatible its
    trailer names where it runs, else by its store entry's name; "" for none."""
    entry = client.read_socket(NxsMap.StoreSocket.CAMERA)
    if entry is None or getattr(entry, "model", None) != "entries":
        return ""
    try:
        return own_identity(parse_trailer(client.read_personality_info(NxsMap.StoreSocket.CAMERA))).compatible
    except (DeviceRefused, RecordError, ValueError):
        return str(getattr(entry, "name", "") or "a cam personality")


def _can(host: str, owner: Any, iface: str) -> Seeded:
    """Each NXS Pod heard on the CAN interface `iface` (`cyphal_node.heard`), at the node-ID it answers at,
    with the Click it runs; the line of an interface that does not open."""
    port = _port(owner, buses.port_name("cyphal-can", iface))
    if port is None:
        return [], []
    try:
        with transports.open_cyphal("cyphal-can", can_iface=iface) as link:
            heard = [node_id for node_id, info in cyphal_node.heard(link) if info.name == cyphal_node.POD_NAME]
    except OSError as exc:
        return [], [f"scan: {iface}: {os.strerror(exc.errno or errno.EIO)}"]
    found: List[Found] = []
    for node_id in heard:
        name = f"nxs-pod-{iface}-{node_id}"
        runs = _runs(transports.open_client("cyphal-can", can_iface=iface, remote_node_id=node_id))
        found += [Found(name, POD_TYPE, {CAN_NODE_ID: node_id}, {f"{host}.{port}": (f"{name}.can",)}),
                  *discovery.found_click(name, *runs)]
    return found, []


def _runs(client) -> Tuple[str, str]:
    """The click personality the NXS Pod `client` reaches runs (`_ran`); the client is closed."""
    return _ran(inspect(client, pod_answers))


def _ran(answer: Optional[Answer]) -> Tuple[str, str]:
    """The click personality an NXS Pod's `answer` names, in lower case, and the bus its node states;
    `NO_CLICK` for none."""
    return (answer.personality.lower(), answer.click_bus) if answer is not None else NO_CLICK


def devices(serial: Collection[LinkSpec], keep: bool) -> Tuple[List[Device], List[str]]:
    """Each Cyphal device a heartbeat names on every CAN interface that is up and on each Cyphal/serial route
    of `serial`, read whole (`cyphal_node.read`) and kept in the state store where `keep` says so. A node
    whose `GetInfo` names an NXS Pod is no device. The line of a link that does not open, and of a device
    that stops answering."""
    links = [LinkSpec(transport="cyphal-can", iface=name) for name, up in buses.can_interfaces() if up]
    ports = {os.path.realpath(str(route.port)): route for route in serial if route.transport == "cyphal-serial"}
    links += [LinkSpec(transport="cyphal-serial", port=route.port, baud=route.baud) for route in ports.values()]
    found: List[Device] = []
    lines: List[str] = []
    for route in links:
        opened = {key: value for key, value in route.client_kwargs().items() if value is not None}
        try:
            with transports.open_cyphal(route.transport, **opened) as link:
                for node_id, info in cyphal_node.heard(link):
                    if info.name != cyphal_node.POD_NAME:
                        found += _read(link, dataclasses.replace(route, node_id=node_id), keep, lines)
        except (OSError, TimeoutError) as exc:
            lines.append(f"scan: {route.describe()}: {exc}")
    return found, lines


def _read(link, route: LinkSpec, keep: bool, lines: List[str]) -> List[Device]:
    """The device at `route` on the open `link`, read whole and kept where `keep` says so; none, its line added
    to `lines`, where it stops answering."""
    try:
        node = cyphal_node.read(link, int(route.node_id), route.transport)
    except TimeoutError as exc:
        lines.append(f"scan: {route.describe()}: {exc}")
        return []
    if keep:
        cyphal_node.cache(node)

    return [Device(route, node)]


def device_line(device: Device) -> str:
    """The report's line of `device`: its type, its route, its serial and its software version."""
    major, minor = device.node.software

    return f"device {device.node.name} on {device.route.describe()} serial {device.node.serial} fw {major}.{minor}"


def device_nodes(host: str, owner: Any, heard: Collection[Device], taken: Collection[str]) -> List[Found]:
    """Each device of `heard` as a node on the port of the host node `host` for its link: named for its
    product, its link and its node-ID, its type the name its `GetInfo` serves, its `node_id` and `serial`
    pins, and each mutable persistent register a row reads at the value it holds, in display form. A device
    on a link the block `owner` offers no port for is not seeded; a name of `taken` is not taken again."""
    found: List[Found] = []
    names = set(taken)
    for device in heard:
        on = device.route.iface if device.route.transport == "cyphal-can" else str(device.route.port)
        port = _port(owner, buses.port_name(device.route.transport, on))
        if port is None:
            continue
        block = description_cyphal.describe(device.node)
        parameters = {description_pod.NODE_ID: device.route.node_id, description_pod.SERIAL: device.node.serial}
        for row in block.rows:
            register = device.node.register(row.name)
            raw = description_cyphal.register_raw(row, register.value) if register is not None else None
            if register is not None and register.persistent and raw is not None:
                parameters[row.name] = write.token(row, raw)
        name = _device_name(block.identity.product, device.route, names)
        names.add(name)
        found.append(Found(name, device.node.name, parameters, {f"{host}.{port}": (f"{name}.{block.ports[0].name}",)}))
    return found


def _device_name(product: str, route: LinkSpec, taken: Collection[str]) -> str:
    """A device's node name, its product, its link and its node-ID (`esc-can0-10`), made unique among `taken`."""
    on = route.iface if route.transport == "cyphal-can" else os.path.basename(str(route.port))
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", f"{product}-{on}-{route.node_id}").strip("-") or "device"
    name, n = stem, 2
    while name in taken:
        name, n = f"{stem}-{n}", n + 1

    return name


def connector_named(owner: Any, word: Optional[str]) -> None:
    """Refuse the `word` the command line names for a described device's connector where the host block
    `owner` offers no connector of that name: one line names the ones it offers, and the command that
    describes the host follows it. Nothing for no word."""
    if word is None:
        return
    host = owner.describe()
    offered = [port.name for port in host.ports if port.type == NxsMap.PortType.CONNECTOR]
    if word not in offered:
        raise blocks.Refused(f"the host has no camera connector {word}, and it has {_spoken(offered)}",
                             [f"nxs describe {host.type}"])


def _spoken(names: List[str]) -> str:
    """`names` as a line names them: `none`, `cam0`, `cam0 and cam1`, `cam0, cam1 and cam2`."""
    if len(names) < 2:
        return names[0] if names else "none"

    return f"{', '.join(names[:-1])} and {names[-1]}"


def described(host: str, owner: Any, doc: Mapping[str, Any], named: Optional[str], path: str,
              kept: bool = False) -> Read:
    """Each NXS device a heartbeat names on a USB serial port the block `owner` offers a port for, its output
    rows read (`nxs.records.describer`), and the nodes the block that takes a device that describes them
    seeds (`_describing`) beside the host node `host` of the declaration `doc`, before any connector is scanned.
    A device's connector is `named`, the one the command line names, else the one `doc` already gives it
    (`_given`), else the one its rows fit that neither `doc` nor an earlier device's seed names anything on.
    The nodes of a device `doc` has (`_has`) are not among those it lacks. The line of a port that does not
    open, of a device on a port `owner` offers none for (`_unoffered`), of a device whose rows do not read
    (`answered` None) or that serves none, of a device the declaration at `path`, where it is `kept`, lacks
    (`_lacked`), and of one no connector is decided for on it (`_describing`). `blocks.Refused` where the block
    refuses the device's cable."""
    at = path if kept else None
    found: List[Found] = []
    lacked: List[Found] = []
    lines: List[str] = []
    for device in buses.usb_serial():
        port = _port(owner, buses.port_name("cyphal-serial", device))
        heard = _nxs_heard(device, lines)
        if port is None:
            lines += [_unoffered(route, owner) for route in heard]
            continue
        for route in heard:
            read = answered(route, transports.open_cyphal)
            if read is None:
                lines.append(f"{route.describe()}: an NXS device whose output rows do not read; no camera port is "
                             f"seeded from it")
                continue
            given = _given(host, port, doc)
            held = (_held(host, doc) | _held(host, {"connections": _seeded_connections(found)})) - {given}
            more, said = _describing(Described(host, port, route, read[0], owner.describe(), held,
                                               named or given, path), at)
            has = _has(host, port, more, doc)
            found += more
            lacked += [] if has else more
            lines += [*said, *([] if has else _lacked(host, more, route, at))]
    return Read(found, lacked, lines)


def _unoffered(route: LinkSpec, owner: Any) -> str:
    """The line of the NXS device at `route` on a USB serial port the host block `owner` offers no port for."""
    return (f"{route.describe()}: an NXS device on a USB serial port the {owner.describe().type} host package offers "
            f"no port for; no camera port is seeded from it")


def _held(host: str, doc: Mapping[str, Any]) -> FrozenSet[str]:
    """The ports of the host node `host` that a connection of `doc` names."""
    ends = [end for source, targets in (doc.get("connections") or {}).items() for end in (source, *targets)]
    return frozenset(end.split(".")[1] for end in ends if end.split(".")[0] == host and "." in end)


def _seeded_connections(found: Collection[Found]) -> Dict[str, Tuple[str, ...]]:
    """The connections the nodes `found` state, each source end to its target ends."""
    return {source: targets for one in found for source, targets in one.connections.items()}


def _given(host: str, port: str, doc: Mapping[str, Any]) -> Optional[str]:
    """The port of the host node `host` that `doc` already joins to the device on the host's port `port`: the one
    other host port the nodes behind `port` reach through their connections; None for none or several."""
    start, joined = f"{host}.{port}", _joined(doc)
    behind = _behind(host, start, joined)
    ports = {end[len(host) + 1:].split(".")[0] for end, other in joined
             if end.startswith(f"{host}.") and end != start and other.split(".")[0] in behind}

    return next(iter(ports)) if len(ports) == 1 else None


def _joined(doc: Mapping[str, Any]) -> List[Tuple[str, str]]:
    """Each connection of `doc` as a pair of its ends, both ways."""
    pairs = [(source, target) for source, targets in (doc.get("connections") or {}).items() for target in targets]

    return pairs + [(target, source) for source, target in pairs]


def _behind(host: str, start: str, joined: Collection[Tuple[str, str]]) -> FrozenSet[str]:
    """The nodes the end `start` of the host node `host` reaches through the connections `joined`, the host's
    own node left out."""
    behind = frozenset(other.split(".")[0] for end, other in joined if end == start)
    grown = behind
    while grown:
        grown = frozenset(other.split(".")[0] for end, other in joined
                          if end.split(".")[0] in behind and other.split(".")[0] != host) - behind
        behind |= grown

    return behind


def _has(host: str, port: str, found: List[Found], doc: Mapping[str, Any]) -> bool:
    """Whether `doc` has the device on the port `port` of the host node `host` whose nodes `found` holds, its own
    node first: a connection of `doc` names that port, or `doc` names the device's own node."""
    return port in _held(host, doc) or bool(found) and found[0].node in (doc.get("nodes") or {})


def _lacked(host: str, found: List[Found], route: LinkSpec, kept: Optional[str]) -> List[str]:
    """The line of the device whose nodes `found` holds, its own node first, which the declaration kept at `kept`
    does not have: its node, its `route`, the port of the host node `host` its cable reaches and the next
    command. None for a new declaration."""
    if kept is None or not found:
        return []
    reached = sorted(".".join(end.split(".")[:2]) for one in found for targets in one.connections.values()
                     for end in targets if end.split(".")[0] == host)
    return [f"{found[0].node} on {route.describe()} drives {reached[0] if reached else host} and is not declared — "
            f"declare it in {kept}, then nxs compose"]


def _nxs_heard(path: str, lines: List[str]) -> List[LinkSpec]:
    """The route of each NXS device a heartbeat names on the serial port `path`, at its node-ID; the line of a
    port that does not open added to `lines`."""
    route = LinkSpec(transport="cyphal-serial", port=path)
    try:
        with transports.open_cyphal(route.transport, port=path) as link:
            heard = [node_id for node_id, info in cyphal_node.heard(link) if info.name == cyphal_node.POD_NAME]
    except (OSError, TimeoutError) as exc:
        lines.append(f"scan: {route.describe()}: {exc}")
        return []
    return [dataclasses.replace(route, node_id=node_id) for node_id in heard]


def _describing(device: Described, kept: Optional[str]) -> Seeded:
    """The nodes the block of an NXS device type that takes a describing device seeds of `device`
    (`described` of its block), none with a line where the device serves no output rows. On the declaration
    kept at `kept`, a device the block decides no connector for (`blocks.Undecided`) is a line that names the
    device by its type and route, the reason and the next step."""
    if not device.outputs:
        return [], [f"{device.route.describe()}: an NXS device that serves no output rows; no camera port is "
                    f"seeded from it"]
    takes = [(node_type, block.described) for node_type, block in
             ((node_type, blocks.find(node_type)) for node_type in description_pod.POD_TYPES)
             if callable(getattr(block, "described", None))]
    if not takes:
        return [], [f"{device.route.describe()}: no installed package seeds a device that describes its outputs"]
    try:
        return takes[0][1](device)
    except blocks.Undecided as exc:
        if kept is None:
            raise
        return [], [f"{takes[0][0]} on {device.route.describe()}: {exc.fact} — declare it in {kept}, then "
                    f"nxs compose"]


__all__ = ["CAN_NODE_ID", "STRAP", "Described", "Device", "Read", "connector_named", "described", "device_line", "device_nodes",
           "devices", "seeded"]
