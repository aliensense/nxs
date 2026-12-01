# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The port laws of a camera connector that takes a head with no NXS Hub: one
link, `A`, on virtual channel 0, the head at its own line and on the
connector's own bus, where nothing translates, with no pulse, no pair and no
window. A declared rate is judged as compose judges it: inside the head's
range, else refused with the range and the whole rates at its ends, and a
table-only head at its mode's one rate. The connector runs the head on the
lanes `timing.port_lanes` picks, and `timing.lane_refusal` refuses a mode
that drives another count, as `nxs up` does. Its reads of a camera's laws go
through `PortView.camera_laws` and write no LAW row."""

from __future__ import annotations

import inspect
from fractions import Fraction
from typing import Any, FrozenSet, Iterator, List, Mapping, Optional, Tuple

from nxs._generated_constants import NxsDevices
from nxs.blocks import Refused
from nxs.camera.facts import MipiContract, mode_label, to_int
from nxs.camera.laws import CameraLaws, family_for, serves_camera_door
from nxs.camera.port_laws import Addresses, PortLaws, PortProbe, Served
from nxs.camera.port import Link, PortView
from nxs.camera.timing import FPS_DEFAULT, RateRange, SyncRates, lane_refusal, mode_lanes, port_lanes
from nxs.personality.description_pod import ADDRESS
from nxs.records.fields import MODE_PARAM
from nxs.suite.options import BlockView

#: The one link of a connector's head.
LINK = "A"
#: The camera row a declared rate sits in, in mfps.
RATE_ROW = "fps"
#: Rates this close to an end (relative to the ceiling) are inside: a declared rate is a decimal,
#: a law's rate a float.
RATE_TOLERANCE = 1e-3
#: An NXS Pod's door where its address pin names none, and the camera door, its own or an NXS
#: Camera's: nothing translates on the connector's own bus.
POD_DOOR, CAMERA_DOOR = int(NxsDevices.RBDevice.NXS), int(NxsDevices.RBDevice.NXS_CAM)
#: The laws that bind a head's range: its frame law, an NXS Camera's rate row, its mode's table.
DATASHEET_FRAME, RATE_ROW_LAW, MODE_TABLE = "datasheet frame", "rate row", "mode table"


class LoneHead(PortLaws):
    """The laws of a lone head on its owner's connector: one link."""

    def links(self) -> Tuple[str, ...]:
        """The one link."""
        return (LINK,)

    def refuse(self, port: PortView) -> None:
        """Refuse a rate outside the head's range, and a table-only head's at its mode's one
        rate, at the camera's rate row. Then refuse a mode that
        drives other lanes than the connector runs it on (`lane_refusal`), at the owner's lanes row."""
        for link, laws in _cameras(port):
            _judged(port, link, laws)
            _refuse_lanes(port, link, laws)

    def modes(self, port: PortView) -> Mapping[str, str]:
        """The mode the head runs where none is declared: its laws' default."""
        return {link.name: str(laws.default_mode()) for link, laws in _cameras(port)
                if MODE_PARAM not in link.camera.declared}

    def lines(self, port: PortView) -> Mapping[str, int]:
        """The head's own line, where its laws state one."""
        found = {link.name: _own_line(laws, port.mode(link.name)) for link, laws in _cameras(port)}
        return {name: line for name, line in found.items() if line is not None}

    def rates(self, port: PortView) -> Mapping[str, int]:
        """The rate the head runs in mfps, 0 for a table-only head's mode's own."""
        return {link.name: _mfps(*_judged(port, link, laws)) for link, laws in _cameras(port)}

    def range(self, port: PortView, link: str, mode: str) -> RateRange:
        """The rates the head runs `mode` at (`_range`): no frame gap row judges a lone head."""
        return _range(_link(port, link), port.camera_laws(link), mode)

    def frame_lengths(self, port: PortView) -> Mapping[str, int]:
        """The frame length the head's frame law takes at its rate (`_frame_length`), 0 where it binds none."""
        return {link.name: _frame_length(laws, port.mode(link.name), *_judged(port, link, laws))
                for link, laws in _cameras(port)}

    def pulsed(self, port: PortView) -> FrozenSet[str]:
        """None: a lone head has no generator to pulse it."""
        del port
        return frozenset()

    def channels(self, port: PortView) -> Mapping[str, int]:
        """The head's virtual channel on the connector, 0."""
        return {link.name: 0 for link in port.links if not link.left_out and link.camera is not None}

    def addresses(self, port: PortView, link: str) -> Addresses:
        """Where the owner reaches the head: an NXS Pod where it straps with the camera door
        above it, an NXS Camera at the camera door, a bare head at its address pin, else its
        facts' address."""
        found = _link(port, link)
        laws = port.camera_laws(link) if found.camera is not None else None
        door = _nxs_camera(found, laws)
        pod = int(found.pod.pins.get(ADDRESS, POD_DOOR)) if found.pod is not None else None
        camera = CAMERA_DOOR if found.pod is not None or door else None
        return Addresses(pod=pod, camera=camera, head=_head(found, laws, door))

    def stands_in(self, port: PortView) -> bool:
        """False: one link has no pair."""
        del port
        return False

    def caps(self, port: PortView, link: str) -> Mapping[str, Any]:
        """A viewer's caps of the head's stream: its mode's geometry and data type, and the rate
        it runs; none for a link with no camera laws."""
        found = next(((l, laws) for l, laws in _cameras(port) if l.name == link), None)
        if found is None:
            return {}
        mode = port.mode(link)
        facts = found[1].facts()
        entry = facts.modes[mode]
        return {"width": int(entry["geometry"]["width"]), "height": int(entry["geometry"]["height"]),
                "framerate": _fraction(_judged(port, *found)[1]), "crop_bottom": 0, "mode": mode,
                "sensor": facts.compatible, "data_type": str(entry["mipi"]["data_type"])}

    def probe(self) -> Optional[PortProbe]:
        """None: a lone head has no window to open."""
        return None

    def serves(self, port: PortView) -> Tuple[Served, ...]:
        """The one head the connector's declaration names, extending the product's set where the store
        holds its facts."""
        from nxs.camera.personalities import shipped

        return tuple(Served(laws.facts(), not shipped(laws.facts())) for _link, laws in _cameras(port))

    def lane_ceiling(self, lanes: int, mipi: MipiContract) -> Optional[float]:
        """None: no lane law of a block stands between the head and the connector."""
        del lanes, mipi
        return None

    def sync_rates(self, view: BlockView) -> SyncRates:
        """None and no refusal: no NXS Hub's trigger laws run a port with no deserializer (`PortLaws.sync_rates`)."""
        return PortLaws.sync_rates(self, view)


def _refuse_lanes(port: PortView, link: Link, laws: CameraLaws) -> None:
    """Refuse link `link`'s head where its mode drives other lanes than the connector runs it on, at
    the owner's lanes row (`lane_refusal`); none where the owner states no lanes row."""
    lanes = port.lanes()
    if lanes is None:
        return
    facts, mode = laws.facts(), port.mode(link.name)
    ran = port_lanes(mode_lanes(facts, mode), lanes.stated, lanes.offered, lanes.default)
    refused = lane_refusal(facts, mode, ran, lanes.row, lanes.offered, lanes.others)
    if refused is not None:
        where = f"nodes.{port.owner}.parameters.{lanes.row}"
        raise Refused(f"{where}: {refused[0]}", refused[1], where=where)


def _cameras(port: PortView) -> Iterator[Tuple[Link, CameraLaws]]:
    """Each link the composition brings up with a camera that publishes laws, with those laws."""
    for link in port.links:
        laws = port.camera_laws(link.name) if link.camera is not None and not link.left_out else None
        if laws is not None:
            yield link, laws


def _link(port: PortView, name: str) -> Link:
    return next(link for link in port.links if link.name == name)


def _range(link: Link, laws: CameraLaws, mode: str) -> RateRange:
    """The rates the head runs `mode` at: from its laws' floor to its ceiling where its frame law
    or an NXS Camera's rate row binds them, else its mode's table's one rate."""
    ceiling, floor = float(laws.fps_ceiling(mode)), float(rate_floor(laws, mode))
    if hasattr(laws, "frame_length"):
        return RateRange(floor=floor, ceiling=ceiling, binds=DATASHEET_FRAME)
    if _nxs_camera(link, laws):
        return RateRange(floor=floor, ceiling=ceiling, binds=RATE_ROW_LAW)
    return RateRange(floor=ceiling, ceiling=ceiling, binds=MODE_TABLE)


def rate_floor(laws: CameraLaws, mode: str) -> float:
    """The laws' rate floor, at `mode` where the floor law takes one."""
    floor = laws.fps_floor
    return floor(mode=mode) if "mode" in inspect.signature(floor).parameters else floor()


def _judged(port: PortView, link: Link, laws: CameraLaws) -> Tuple[RateRange, float]:
    """The head's range and the rate it runs: the declared one inside the range, the table's one
    rate on a table-only head, `FPS_DEFAULT` held inside the range where none is declared.
    `Refused` for a declared rate outside the range."""
    mode = port.mode(link.name)
    rates = _range(link, laws, mode)
    declared = link.camera.declared.get(RATE_ROW)
    if declared is None:
        return rates, min(max(FPS_DEFAULT, rates.floor), rates.ceiling)
    fps = int(declared) / 1000
    slack = RATE_TOLERANCE * rates.ceiling
    if rates.floor - slack <= fps <= rates.ceiling + slack:
        return rates, rates.ceiling if rates.floor == rates.ceiling else fps
    raise _refused(link, laws, mode, fps, rates)


def _refused(link: Link, laws: CameraLaws, mode: str, fps: float, rates: RateRange) -> Refused:
    """The refusal of `fps` at the camera's rate row: a table-only head's one rate, else
    the range and the whole rates at its ends."""
    where = f"nodes.{link.camera.node}.parameters.{RATE_ROW}"
    facts = laws.facts()
    if rates.floor == rates.ceiling:
        return _at(where, f"{facts.compatible} runs {mode} at {rates.ceiling:g} fps only", [f"{rates.ceiling:g}"])
    low, high = rates.ends()
    return _at(where, f"{fps:g} fps is outside {mode_label(facts, mode)}'s {rates.text()} ({rates.basis()})",
               [f"{high}", f"{low:g}"])


def _at(where: str, fact: str, values: List[str]) -> Refused:
    return Refused(f"{where}: {fact}", [f"{where}: {value}" for value in values], where=where)


def _mfps(rates: RateRange, fps: float) -> int:
    """`fps` in mfps, 0 on a table-only head, whose mode keeps its own."""
    return 0 if rates.binds == MODE_TABLE else round(fps * 1000)


def _frame_length(laws: CameraLaws, mode: str, rates: RateRange, fps: float) -> int:
    """The frame `laws`' frame law takes at `fps` held to the ceiling: a rate `RATE_TOLERANCE` takes past
    the ceiling runs the ceiling's frame, the datasheet's floor. 0 where the laws bind no frame law."""
    return int(laws.frame_length(min(fps, rates.ceiling), mode)) if hasattr(laws, "frame_length") else 0


def _own_line(laws: CameraLaws, mode: str) -> Optional[int]:
    line = laws.line_length(mode) if hasattr(laws, "line_length") else None
    return int(line) if line is not None else None


def _nxs_camera(link: Link, laws: Optional[CameraLaws]) -> bool:
    """Whether the link's head is an NXS Camera: no NXS Pod rides the link, and its laws' family
    serves the camera door."""
    return link.pod is None and laws is not None and serves_camera_door(family_for(laws.facts()))


def _head(link: Link, laws: Optional[CameraLaws], nxs_camera: bool) -> Optional[int]:
    """Where the head answers: its address pin, an NXS Camera's camera door, its facts' address."""
    if link.camera is None:
        return None
    if ADDRESS in link.camera.pins:
        return int(link.camera.pins[ADDRESS])
    if nxs_camera:
        return CAMERA_DOOR
    meta = (laws.facts().raw("meta") or {}) if laws is not None else {}
    return to_int(meta["i2c_addr"]) if meta.get("i2c_addr") is not None else None


def _fraction(fps: float) -> List[int]:
    value = Fraction(str(round(float(fps), 3))).limit_denominator(1000)
    return [value.numerator, value.denominator]
