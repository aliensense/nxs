# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What a compose takes from an NXS Pod for good. It erases the image in a socket the declaration leaves empty, and it
puts the declared Click over any other one. Where no compose of this host landed that image, it may be the only copy of
a personality a person wrote. `nxs compose --dry-run` and `nxs describe` name it before (`would_erase`), read with
nothing written, in the words the compose uses as it does it (`erases`)."""

import contextlib
import dataclasses
import errno
import zlib
from typing import Dict, List, Optional, Tuple

from nxs import _libnxs, discovery
from nxs._generated_constants import NxsMap
from nxs.finding import Finding
from nxs.image_program import dump
from nxs.personality import buses
from nxs.personality.client import DeviceRefused
from nxs.personality.description_pod import whole_name
from nxs.personality.device import answering, beside_push, timed
from nxs.personality.drift import panel_drift
from nxs.personality.served_name import names_personality
from nxs.personality.state import SuiteState
from nxs.personality.status import earlier_interface
from nxs.suite import default_state_path
from nxs.suite.schema import LinkSpec, PodSpec

#: How long the look waits for a bus another program holds, in seconds, once for each bus.
BUS_WAIT_S = 1.0


def would_erase(pod: PodSpec, resident: bool = False, tried: Optional[Dict[str, bool]] = None,
                silent: bool = True) -> Tuple[Finding, ...]:
    """A finding for each image a compose of the declared `pod` erases or replaces, with the way to keep it. A pod that
    is not read has one for each socket the compose changes where `silent`, since no line would read as nothing lost.
    `resident` says that nxsd runs, whose time push the look leaves alone. `tried` holds each bus a look of the same
    run found free or held, so a held one is waited for once."""
    lines, why = _looked(pod, resident, {} if tried is None else tried)
    if lines is not None:
        return tuple(Finding(pod.name, f"would {line}", [_keep(pod, line)]) for line in lines)

    return tuple(Finding(pod.name, f"{why}. A compose {does}, and what that holds is not known",
                         [f"nxs describe {pod.name}"]) for does in _changes(pod)) if silent else ()


def erases(pod: PodSpec, transport) -> List[str]:
    """What a compose of `pod` erases or replaces on the device `transport` reaches, in the words of its own lines."""
    from nxs.personality.converge import PodReport, _converge_empty_head, _converge_empty_panel, panel_hash

    report = PodReport(name=pod.name, link="")
    if pod.sensors:
        panel = [(spec, discovery.compiled_click(spec.personality, spec.config)) for spec in pod.sensors]
        state = SuiteState.load(default_state_path())
        if panel_drift(pod, panel, transport, state, panel_hash(panel))[0].deploys():
            report.actions += replaced(pod, panel, transport, state)
    else:
        _converge_empty_panel(pod, None, transport, report, "", True)
    if pod.carries_head and pod.head is None:
        _converge_empty_head(transport, report, "", True)

    return report.actions


def replaced(pod: PodSpec, panel: list, transport, state: SuiteState) -> List[str]:
    """The line of the image in the CLICK socket of `pod` that a deploy of the compiled `panel` replaces, [] for none:
    the socket is empty, or it holds the declared image, one this host landed (`_landed_here`), or one the pod does not
    describe, which has no name."""
    try:
        held = transport.read_socket(NxsMap.StoreSocket.CLICK)
    except DeviceRefused:
        return []
    declared = panel[0][1]
    if not getattr(held, "name", "") or held.crc == zlib.crc32(dump(declared)):
        return []
    if _landed_here(pod, held, declared, state):
        return []
    # Over I²C a socket shows 8 letters of a name. The one that runs is known whole.
    name = whole_name(transport) if held.state == NxsMap.SocketState.RUNNING else held.name
    checksum = f" 0x{held.crc:08x}" if held.crc else ""

    return [f"replace {name or held.name}{checksum} with {declared.name} in {pod.name}'s CLICK socket"]


def _landed_here(pod: PodSpec, held, declared, state: SuiteState) -> bool:
    """Whether a compose of this host landed the image `held`, by the CRC-32 the state file keeps of the last one
    (`click_crc`). A release before 1.4.0 kept none: an image by the declared name then counts as landed where the last
    compose landed a Click there, since each new build of a Click has another CRC-32. One that emptied the socket kept
    the hash of an empty panel."""
    from nxs.personality.converge import panel_hash

    entry = state.pod(pod.name)
    if (landed := entry.get("click_crc")) is not None:
        return held.crc == landed

    return entry.get("panel_hash") not in (None, panel_hash([])) and names_personality(held.name, declared.name)


def _changes(pod: PodSpec) -> List[str]:
    """What a compose does to each socket of `pod` whose image it may take away."""
    declared = ", ".join(spec.personality for spec in pod.sensors)
    found = [f"puts {declared} into its CLICK socket" if declared else
             "empties its CLICK socket, since no Click is declared"]
    if pod.carries_head and pod.head is None:
        found.append("empties its CAMERA socket, since no camera joins its head")

    return found


def _keep(pod: PodSpec, line: str) -> str:
    """The entry of the declaration that keeps the image `line` names: it may be a personality's only copy."""
    if line.startswith("replace "):
        return f"declare that Click on {pod.name}.mikrobus, its personality installed with nxs install, to keep it"
    if " CAMERA socket" in line or "clear head" in line:
        drawn = f"connections.<camera>.csi: [{pod.name}.head], with its camera's node"
    else:
        drawn = f"connections.<click>.mikrobus: [{pod.name}.mikrobus], with its Click's node"

    # The node alone brings the installed personality of that name, which may be another build.
    return f"{drawn}, its personality installed with nxs install, to keep it"


def _looked(pod: PodSpec, resident: bool, tried: Dict[str, bool]) -> Tuple[Optional[List[str]], str]:
    """(`erases` of `pod`, ""), or (None, why the pod is not read)."""
    here = [route for route in pod.links if buses.stands(route)]
    if why := _taken(pod, here, resident, tried):
        return None, why
    client = answering(dataclasses.replace(pod, links=here), beside_push if resident else None)
    if client is None:
        return None, "not read"
    with contextlib.closing(client):
        try:
            if earlier_interface(client) is not None:
                return None, "not read, since it runs an earlier release's firmware"
            return erases(pod, client), ""
        except (OSError, RuntimeError, ValueError):
            return None, "not read"


def _taken(pod: PodSpec, here: List[LinkSpec], resident: bool, tried: Dict[str, bool]) -> str:
    """Why `pod` is not asked over its routes `here`: nxsd has its serial port, or another program its bus. "" where the
    way is free."""
    over = timed(pod) if resident else None
    if over is not None and over.transport == "cyphal-serial":
        return "not read, since nxsd times it over its serial port"
    if not all(_free(route.bus, tried) for route in here if route.transport == "i2c"):
        return "not read, since another program holds its bus"

    return ""


def _free(bus: str, tried: Dict[str, bool]) -> bool:
    """Whether no other program holds the lock of `bus` past `BUS_WAIT_S`, asked once for each `tried`. A bus that does
    not open is free by that, and its read then says that it was not read."""
    if bus not in tried:
        tried[bus] = True
        try:
            with contextlib.closing(_libnxs.Bus.open(bus)) as opened:
                opened.lock(BUS_WAIT_S)
                opened.unlock()
        except OSError as e:
            tried[bus] = e.errno != errno.EBUSY

    return tried[bus]
