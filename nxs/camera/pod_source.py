# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""An NXS Pod as the source of its sensor facts file. The camera
personality a pod holds carries the descriptor trailer; this module reads
it over the bus and decodes it. The facts a pod served are kept in the
state store by the pod's place in the current generation: the root whose
tree holds the pod and the pod's node name (`place`, `cache_facts`)."""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, NamedTuple, Optional, Tuple

import yaml

from nxs import generations, store
from nxs.personality.client import ERRNO_ENODATA, STALE_PEEKS, DeviceRefused, SupportsCameraRun, SupportsSocketPeek
from nxs._generated_constants import NxsDevices, NxsMap
from nxs.personality.device_errors import FirmwareRefusal
from nxs.personality.records import ParamMap
from nxs.records.fields import ContractError
from nxs.personality.pods import LINK_PORT

from .facts import Facts

#: The store socket that holds a pod's camera personality.
CAMERA = NxsMap.StoreSocket.CAMERA


@dataclasses.dataclass(frozen=True)
class PodPersonality:
    """The cam personality a pod holds: its store socket, the image name
    the pod reports, the trailer's CRC-32, the facts file it decodes to
    (None when a caller's cache was already current), and how its `mode`
    and `trigger` parameters are staged."""

    socket: int
    name: str
    crc: int
    facts: Optional[Facts]
    params: "ParamMap"

    @property
    def modes(self) -> Dict[str, int]:
        """Mode name -> the `mode` parameter value that selects it."""
        return dict(self.params.modes)

    @property
    def compatible(self) -> str:
        return self.facts.compatible if self.facts is not None else ""

    def summary(self) -> str:
        """`cam personality <name> (<compatible>), N modes`."""
        n = len(self.modes)
        return (f"cam personality {self.name} ({self.compatible}), "
                f"{n} mode{'s' if n != 1 else ''}")


#: The state store's directory of the facts the pods served.
CACHE_DIR = "pod-facts"


class Place(NamedTuple):
    """Where a declared pod stands in the current generation: the root whose tree holds it, its node, and
    the link it rides, the NXS Hub's link port above it (`gmsl.A` is `A`), None for none."""

    root: str
    node: str
    link: Optional[str]


def place(node: str) -> Optional[Place]:
    """The place of the pod `node` in the current generation; None where no generation stands or no
    root holds it."""
    now = generations.current()
    root = next((name for name in now.roots() if node in now.root(name).tree), None) if now is not None else None
    if root is None:
        return None
    tree, above, link = now.root(root).tree, node, None
    while link is None and above is not None:
        above, port = tree[above]
        link = port[len(LINK_PORT):] if port is not None and port.startswith(LINK_PORT) else None

    return Place(root, node, link)


def cache_path(root: str, node: str) -> Path:
    """`<state store>/pod-facts/<root>-<node>.yaml`."""
    return store.ensure_dir(store.state_dir() / CACHE_DIR) / f"{root}-{node}.yaml"


def cache_facts(root: str, node: str, facts: Facts,
                socket: int, crc: int, params: Optional[ParamMap] = None,
                name: Optional[str] = None,
                image_crc: Optional[int] = None, nxs_hub=None) -> Path:
    """Write the facts file a pod served, with the store socket it lives in, the
    trailer CRC-32 a refresh compares, the staging facts of its parameters, and
    the image's CRC-32 when the upload knew it. A tree facts file is encoded
    with `nxs_hub`, the NXS Hub the staged trailer was built with, so the cached
    rows are the pod's. Returns the file written."""
    from nxs.camera.trailer import decode_trailer, encode_trailer, mode_values
    from nxs.personality.records import param_map

    if facts.from_pod:
        doc = _facts_doc(facts)
    else:
        records = encode_trailer(facts, nxs_hub=nxs_hub)
        doc = decode_trailer(records)
        params = params or param_map(records)
    if params is None:
        params = ParamMap(None, mode_values(facts), None, {})
    record: Dict[str, Any] = {
        "name": facts.name,
        "personality": {
            "name": str(name or facts.name), "socket": int(socket),
            "crc": int(crc), "compatible": facts.compatible,
            "mode_index": params.mode_index,
            "modes": {str(k): int(v) for k, v in params.modes.items()},
            "trigger_index": params.trigger_index,
            "triggers": {str(k): int(v) for k, v in params.triggers.items()},
        },
        "facts": doc,
    }
    if image_crc is not None:
        record["personality"]["image_crc"] = int(image_crc)
    path = cache_path(root, node)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(yaml.safe_dump(record, sort_keys=False), encoding="utf-8")
    os.replace(tmp, path)
    return path


def _facts_doc(facts: Facts) -> Dict[str, Any]:
    """The mapping behind a decoded facts file, as `Facts.from_data`
    took it."""
    return {key: facts.raw(key) for key in _SECTIONS
            if facts.raw(key) is not None}


_SECTIONS = ("meta", "registers", "default_mode", "modes", "limits", "trigger",
             "sync", "test_pattern", "program", "controls", "capture", "status")


def socket_model(client, socket: int) -> Optional[str]:
    """The execution model's name, `'loop'` or `'entries'`, or None for an
    empty socket, from the socket's store entry; None too on a transport
    that reads none."""
    if not isinstance(client, SupportsSocketPeek):
        return None
    info = client.read_socket(socket)
    if info is None:
        return None
    model = getattr(info, "model", None)
    return str(model) if model else None


def socket_name(socket: int) -> str:
    """A store socket's `StoreSocket` name, `CAMERA`."""
    return NxsMap.StoreSocket._NAMES.get(socket, str(socket))


class UnreadableSocket(RuntimeError):
    """A store socket holds a cam personality whose trailer this nxs
    cannot decode, the socket `socket`."""

    def __init__(self, socket: int, why: str) -> None:
        super().__init__(f"the {socket_name(socket)} socket holds a cam personality this nxs cannot "
                         f"read ({why})")
        self.socket = socket


class StaleSocket(UnreadableSocket):
    """A store socket whose image the pod refuses to describe, one of
    STALE_PEEKS: `what` says which (`of another format version`), and a
    reinstall replaces the image in place."""

    def __init__(self, socket: int, what: str, reason: str) -> None:
        RuntimeError.__init__(self, f"the {socket_name(socket)} socket: {reason}")
        self.socket = socket
        self.what = what


def read_pod_personality(client, known_crc: Optional[int] = None
                          ) -> Optional[PodPersonality]:
    """The cam personality in the pod's CAMERA socket, read over an open
    client, when its descriptor trailer carries an IDENTITY record. With
    `known_crc`, a trailer of that CRC-32 is not decoded and the returned
    personality carries no facts file: the caller's cache is current. None
    when the socket holds no running cam personality or the transport
    cannot read trailers; UnreadableSocket when its trailer does not decode;
    StaleSocket when the pod refuses to describe its image."""
    if not isinstance(client, SupportsCameraRun) or _camera_model(client) != "entries":
        return None
    trailer = _identity_trailer(client)
    if trailer is None:
        return None
    return _trailer_personality(client, *trailer, known_crc)


def _camera_model(client) -> Optional[str]:
    """The CAMERA socket's execution model (`socket_model`); StaleSocket
    when the pod refuses to describe its image."""
    try:
        return socket_model(client, CAMERA)
    except DeviceRefused as exc:
        if exc.code not in STALE_PEEKS:
            raise
        raise StaleSocket(CAMERA, STALE_PEEKS[exc.code], str(exc)) from exc


def _identity_trailer(client) -> Optional[Tuple[bytes, list]]:
    """The CAMERA socket's descriptor trailer and its records, where they
    carry an IDENTITY record; None where they carry none or the pod serves
    no trailer."""
    from nxs.image import parse_trailer
    from nxs.personality import records

    try:
        data = client.read_personality_info(CAMERA)
    except DeviceRefused:
        return None
    parsed = parse_trailer(data) if len(data) > 1 else []
    return (data, parsed) if any(int(t) == records.IDENTITY for t, _ in parsed) else None


def _trailer_personality(client, data: bytes, parsed: list, known_crc: Optional[int]) -> PodPersonality:
    """The cam personality a CAMERA socket's trailer describes, its facts
    file left undecoded where the trailer's CRC-32 is `known_crc`;
    UnreadableSocket when the trailer does not decode."""
    from nxs.camera import trailer as cam_trailer
    from nxs.personality import records

    crc = records.trailer_crc(data)
    info = client.read_socket(CAMERA) if isinstance(client, SupportsSocketPeek) else None
    name = _entry_text(info, "name")
    try:
        params = records.param_map(parsed)
        if known_crc is not None and crc == known_crc:
            return PodPersonality(socket=CAMERA, name=name, crc=crc, facts=None, params=params)
        facts = cam_trailer.facts_from_trailer(data)
    except ContractError as exc:
        raise UnreadableSocket(CAMERA, str(exc)) from exc
    return PodPersonality(socket=CAMERA, name=name or facts.name, crc=crc, facts=facts, params=params)


def _entry_text(info, field: str) -> str:
    """A field of a socket's store entry as text, empty for none."""
    return str(getattr(info, field, "") or "")


def stored_pod_personalities(client) -> List[Tuple[int, str]]:
    """The cam personality the pod's CAMERA socket stores and does not run,
    as its `STORE_DIRECTORY` entry names it: `(socket, name)`, the name's
    first 8 bytes. The pod serves no trailer of a personality it does not
    run, so the directory is all a host reads of one. Empty on a transport
    that serves no camera run or no socket peek."""
    if not isinstance(client, SupportsCameraRun) or not isinstance(client, SupportsSocketPeek):
        return []
    info = None
    try:
        info = client.read_socket(CAMERA)
        if info is None or _entry_text(info, "model") != "entries":
            return []
        client.read_personality_info(CAMERA)
    except DeviceRefused as exc:
        if exc.code == ERRNO_ENODATA and info is not None:
            return [(CAMERA, _entry_text(info, "name"))]
    return []


def stored_text(socket: int, name: str) -> str:
    """A stored personality that does not run, in the words `describe` prints."""
    return f"{name or 'a cam personality'} ({socket_name(socket)} socket, stored, not running)"


#: The mode `door_state` names before a run set one.
NO_MODE = 0xFF
#: How far above its pod door a pod's camera door answers.
CAMERA_DOOR_STEP = NxsDevices.RBDevice.NXS_CAM - NxsDevices.RBDevice.NXS


def door_state(client) -> Tuple[int, int, int]:
    """The pod door's `STATE` and `ERROR` as its header serves them, and
    the mode in effect: BUSY while a commit runs, READY after one the pod
    applied or before any, FAULT with the errno of one it refused or that
    failed (Interface Description §6.4). The mode is the `LIVE` cell of the
    camera personality's `MODE` row once a run configured the camera, which
    its camera door tells by leaving INERT; `NO_MODE` before, and while the
    camera door does not answer."""
    from nxs.personality._libnxs_map import MapState, ParamId

    with client.door(client.address) as door:
        head = door.header()
        served = door.served(ParamId.MODE)
    mode = NO_MODE if served is None else served
    if mode != NO_MODE:
        try:
            with client.door(client.address + CAMERA_DOOR_STEP) as camera:
                if camera.state() == MapState.INERT:
                    mode = NO_MODE
        except OSError:
            mode = NO_MODE
    return int(head["state"]), int(head["error"]), int(mode)


def head_verdict(client) -> Optional[int]:
    """The camera door's `PROBE` verdict, the head's in the last configure;
    None for a client with no camera door or a read that fails."""
    if not isinstance(client, SupportsCameraRun) or getattr(client, "address", None) is None:
        return None
    try:
        with client.door(client.address + CAMERA_DOOR_STEP) as door:
            return int(door.header()["probe"])
    except (OSError, RuntimeError):
        return None


def door_text(state: int, error: int, mode: int = NO_MODE) -> str:
    """The door's state in its own words: `door READY, mode 1`, `door READY,
    no mode` before a run set one, `door BUSY`, and `door FAULT, ERROR 19:
    <reason>` with the errno the door holds and the reason the host reads
    it as."""
    from nxs.personality._libnxs_map import MapState

    name = MapState._NAMES.get(int(state), str(int(state)))
    if int(state) == MapState.FAULT:
        return f"door {name}, {fault_text(error)}"
    if int(state) == MapState.BUSY:
        return f"door {name}"
    return f"door {name}, " + ("no mode" if int(mode) == NO_MODE else f"mode {int(mode)}")


def fault_text(error: int) -> str:
    """A door's FAULT errno in the door's words, `ERROR 19: <reason>`
    (`fault_reason`)."""
    return f"ERROR {int(error)}: {fault_reason(error)}"


def fault_reason(error: int) -> str:
    """The reason the host reads a door's FAULT errno as (`COMMIT_ERR_REASON`)."""
    from nxs.personality.device_errors import COMMIT_ERR_REASON, err_reason

    return err_reason(int(error), COMMIT_ERR_REASON)


#: The address a pod answers at before any alias is programmed: link A's.
NATIVE_POD_ADDR = 0x30


def declared_pod(bus: Optional[str], address: Optional[int]) -> Tuple[Optional[str], Optional[int]]:
    """The declared NXS Pod a host reaches at `address` on `bus`: its node's
    name and the address its `address` row straps, the door the row names.
    (None, None) where no declaration names one, or the declaration does not
    load."""
    from nxs.personality.description_pod import ADDRESS
    from nxs.suite import schema
    from nxs.personality import pods

    if bus is None or address is None:
        return None, None
    rig = _declared_rig()
    if rig is None:
        return None, None
    route = schema.LinkSpec(transport="i2c", bus=bus, address=address).identity()
    for pod in pods.of(rig):
        if any(own.identity() == route for own in pod.links):
            return pod.name, int(rig.graph.nodes[pod.name].pins.get(ADDRESS, pods.STRAPPED))
    return None, None


def _declared_rig():
    """The machine's declaration, None where none stands, it does not load, or it carries findings."""
    from nxs.suite import default_config_path, schema

    path = default_config_path()
    try:
        rig = schema.load(path) if os.path.exists(path) else None
    except (schema.DeclarationError, OSError):
        return None
    return None if rig is None or rig.findings else rig


def camera_door_at(bus: Optional[str], address: Optional[int]) -> Optional[int]:
    """The address the camera door of a release 1.2 NXS Pod straps, where a
    command reached it at `address` on `bus`; its NXS Pod door is one below
    (`firmware_refusal`). A declared NXS Pod at that route gives its
    `address` row, and a bus no camera connector of this machine's host
    block rides is a host bus, where the door straps `address` itself. None
    on a camera connector's bus no declaration routes to there: behind an
    NXS Hub the address is an alias."""
    if bus is None or address is None:
        return None
    name, strap = declared_pod(bus, address)
    if name is not None:
        return strap
    return None if _camera_bus(bus) else address


def _camera_bus(bus: str) -> bool:
    """Whether a camera connector of the host block that claims this machine rides `bus`."""
    from nxs.discovery import hosts

    claimed = hosts.claiming()
    wanted = os.path.realpath(bus)

    return claimed is not None and any(connector.bus and os.path.realpath(str(connector.bus)) == wanted
                                       for connector in claimed.connectors())


def client_refusal(code: Optional[int], bus: str, address: int) -> Optional[FirmwareRefusal]:
    """The firmware step's refusal (`firmware_refusal`) for the client's own
    return `code` at `address` on `bus`: the wrong door's names the row of
    the declared NXS Pod there (`declared_pod`), else the camera door it
    straps (`camera_door_at`), or where none is known the address the
    command reached. None for any other return."""
    from nxs.personality.device_errors import CLIENT_REFUSALS, WRONG_DOOR, firmware_refusal

    if code not in CLIENT_REFUSALS:
        return None
    if code != WRONG_DOOR:
        return firmware_refusal(code)
    return firmware_refusal(code, *declared_pod(bus, address), door=camera_door_at(bus, address), reached=address)


def wrong_door(client) -> bool:
    """Whether the library's layout classifier tells the camera door of a
    release 1.2 NXS Pod at the I²C address `client` reaches. That door
    answers no probe, and its identity read returns `WRONG_DOOR`."""
    from nxs.personality.device_errors import WRONG_DOOR

    try:
        client.release()
    except Exception as e:
        return getattr(e, "errno", None) == -WRONG_DOOR
    return False


def camera_door_refusal(link, opener) -> Optional[FirmwareRefusal]:
    """The wrong door's refusal (`client_refusal`) where the library's
    layout classifier tells the camera door of a release 1.2 NXS Pod at
    the I²C route `link` (a declaration's), opened by `opener`
    (`wrong_door`). None for any other answer."""
    from nxs.personality.device_errors import WRONG_DOOR

    if link.transport != "i2c":
        return None
    try:
        client = opener(link.transport, **link.client_kwargs())
    except Exception:
        return None
    try:
        wrong = wrong_door(client)
    finally:
        client.close()
    return client_refusal(WRONG_DOOR, link.bus, link.address) if wrong else None
