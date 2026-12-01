# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A camera door, a pod's or an NXS Camera's: the cells and the
description of the NXS Device Interface. An NXS Camera is a head that
programs its own sensor and serves one door, at `RBDevice::NXS_CAM` on a
connector's own bus or at its link's camera alias behind an NXS Hub. It
reads `MODULE_KIND` 3, and its description's first trailer is its camera
personality: its identity, its ports, its rows and its mode table."""

from __future__ import annotations

from typing import Optional, Sequence, Tuple

from nxs._generated_constants import NxsDevices
from nxs.version import reads_release, release_text, spoken_layouts
from nxs._generated_constants import NxsMap as Map

#: Where a camera door answers on its own bus: an NXS Camera's on a connector.
ADDRESS = int(NxsDevices.RBDevice.NXS_CAM)


class NoTrailer(ValueError):
    """A camera door whose description carries no trailer, so no camera
    personality's rows to compare. The message names the door."""


def signature(records: Sequence[Tuple[int, bytes]]) -> Tuple[bytes, bytes]:
    """What a personality's records make a door serve: the PARAMS rows and
    the mode-table rows."""
    from nxs.personality.records import camera_map_mode_rows
    from nxs.records.fields import PARAMS

    by_type = {int(t): bytes(p) for t, p in records}
    return by_type.get(PARAMS, b""), camera_map_mode_rows(records)


def served(door) -> Tuple[bytes, bytes]:
    """What a camera door serves: its camera personality's rows as their
    record holds them, the owner bits cleared, and its mode-table rows.
    NoTrailer for a door whose description carries no trailer."""
    from nxs.personality._libnxs_map import without_owner

    trailers = door.trailers()
    if not trailers:
        raise NoTrailer(f"camera door @{door.address:#04x} serves no trailer")
    rows, modes = signature(trailers[0])
    return without_owner(rows), modes


def answers(door) -> bool:
    """Whether a camera door this tool speaks answers at the client's
    address: its identity, in a layout version this tool knows, since a
    driver refuses another (Interface Description §2)."""
    from nxs.personality._libnxs_map import identity_fact

    try:
        boot = door.header()
    except OSError:
        return False
    return identity_fact(boot["id"], boot["release"]) is None


def is_nxs_camera(door) -> bool:
    """Whether the door is an NXS Camera's: it reads `MODULE_KIND` 3, the
    FIXED class, where a pod's doors read 1."""
    try:
        return int(door.header()["module_kind"]) == Map.ModuleKind.FIXED
    except OSError:
        return False


def foreign_layout(door) -> Optional[str]:
    """The line for a camera door whose identity answers in a layout version
    this tool does not speak, the camera door of a release 1.2 NXS Pod as
    the library's layout classifier tells it, in the door's own fact
    (`firmware_refusal` with no declaration read and no strap known); None
    for any other answer, or none."""
    from nxs.personality.device_errors import WRONG_DOOR, firmware_refusal

    try:
        boot = door.header()
    except OSError:
        return None
    if boot["id"] != Map.MAP_ID_VALUE or reads_release(boot["release"]):
        return None
    if door.wrong_door():
        return firmware_refusal(WRONG_DOOR, reached=door.address).fact
    return (f"camera door @{door.address:#04x} id {boot['id']:#04x} of release "
            f"{release_text(boot['release'])}, {spoken_layouts()}")


def serves(door, records: Sequence[Tuple[int, bytes]]) -> bool:
    """Whether the door serves the rows and the mode table of these records."""
    return served(door) == signature(records)


def firmware_text(fw: Sequence[int]) -> str:
    """A firmware version as a line names it, `v1.3.0`: an NXS Camera's
    bitstream version, a pod's pod firmware."""
    return "v" + ".".join(str(int(part)) for part in fw)


def named(door) -> Optional[Tuple[str, str]]:
    """`(compatible, line)` of the NXS Camera whose camera door `door` is, open on its bus: the
    compatible its description names, '' when the description does not read or the door's layout
    is one this tool does not speak, with the line `generate` prints; None for a pod's door.
    OSError where the door does not answer a read."""
    from nxs.description import DescriptionError
    from nxs.personality.description_pod import from_door

    if not answers(door):
        foreign = foreign_layout(door)
        return ("", f"an NXS Camera: {foreign}") if foreign else None
    if not is_nxs_camera(door):
        return None
    line = map_line(door)
    try:
        described = from_door(door)
    except DescriptionError as exc:
        return "", f"an NXS Camera: {line}; {exc}"

    return described.type, f"an NXS Camera {firmware_text(described.identity.fw)}: {line}"


def door_part(door) -> Optional[str]:
    """The part of the sensor on the head a camera door serves, the `LIVE`
    cell of its `PART` row in any state of the door: `color` or `mono`
    (`laws.served_part`), None for UNKNOWN and for a door that serves no
    `PART` row. The one read of the part: `describe`'s line, the presence
    probe and the seed all take it from here."""
    from nxs.camera.laws import served_part

    part = door.served(Map.ParamId.PART)
    return served_part(part) if part is not None else None


def map_line(door) -> str:
    """The camera door as `describe` names it: its identity, its rows, its
    state, the mode in effect, the stream and the part of the sensor on the
    head (`door_part`, `unknown` where it gives none), the mode and the
    stream the `LIVE` cell of the `MODE` row once a run configured the head
    and of the `STREAM` row."""
    boot = door.header()
    state = Map.MapState._NAMES.get(boot["state"], str(boot["state"]))
    served = {pid: door.served(pid) for pid in (Map.ParamId.MODE, Map.ParamId.STREAM)}
    mode = ("no mode" if boot["state"] == Map.MapState.INERT or served[Map.ParamId.MODE] is None
            else f"mode {served[Map.ParamId.MODE]}")
    stream = "streaming" if served[Map.ParamId.STREAM] else "standby"
    part = door_part(door) or "unknown"
    return (f"camera door @{door.address:#04x} id {boot['id']:#04x} release {release_text(boot['release'])}, "
            f"{boot['param_count']} rows, {state}, {mode}, {stream}, part {part}")

