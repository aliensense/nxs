# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The records a port's boot table is made of, as a host and the camera family read a root: the connector
with what the solve settled for it (`Connector`, its `Stream`s), the node the solved graph puts on each
virtual channel (`ChannelNode`), the boot table itself (`BootTable`), each stream place of the owner's
connector (`Place`) and each stream's node (`StreamNode`, `nodes`, `channels`). A stream whose camera block
runs a camera door, an NXS Pod's or an NXS Camera's, takes the door's node at the door's address. Any other
stream, a bare head's, takes a passive node at the address its camera block runs at: the door driver
transfers nothing there and takes its formats from the node's mode table. On a port whose NXS Hub's bus
another node masters, every stream takes the passive node, an NXS Pod's at its door's address. Each stream carries its camera's
whole compiled mode table as its head's image serves it, unjudged. A passive node also carries the rows it
offers as controls, per mode the exposure's and the gain's rows of its camera's map and the mode's own line
(`rows_of`)."""

from __future__ import annotations

import dataclasses
import enum
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

#: The rows of a camera connector the solver settles on the connection into it, `<connector>_<row>` each: its lanes
#: and its lane rate in Mbps, the CSI attributes `lanes` and `rate_mbps`. A host declares them
#: as its capabilities, and the solver stages the solved values into them.
CONNECTION_ROWS = ("lanes", "rate")
#: The virtual channel a stream input stages where the connection carries no stream at that place.
NO_STREAM = 0xFF
#: The CSI attributes the solver settles on the connection into a camera connector that no
#: value carries, by the attribute's name in its type's table.
UNCARRIED = ("clock_mode", "embedded_vc", "pclk_khz")


@dataclasses.dataclass(frozen=True)
class Stream:
    """One stream the connection into a camera connector carries, as the solver
    staged it: its place among the feeding output's streams, its virtual
    channel, the address of the camera door that serves its camera (0 for
    none) and the part on that camera's head (`SensorPart`). The camera
    link that rides the stream, the mode it runs, and that mode's row of
    the port's capture table may follow: its width, height and bit depth,
    and its Bayer phase as a camera map's mode table codes it
    (`PIXEL_PHASES`' index, 0xFF for none). A width of 0 is a stream whose
    mode the table carries no row for, or whose mode was not read."""

    index: int
    vc: int
    door: int
    part: int
    link: Optional[str] = None
    mode: Optional[str] = None
    width: int = 0
    height: int = 0
    bit_depth: int = 0
    phase: int = 0xFF

    @property
    def pixel_phase(self) -> Optional[str]:
        """The Bayer phase the stream's mode runs (`rggb`), None for none."""
        from nxs.records.fields import PIXEL_PHASES

        return PIXEL_PHASES[self.phase] if self.phase < len(PIXEL_PHASES) else None


@dataclasses.dataclass(frozen=True)
class Connector:
    """A camera connector as a host's programs read it from what the
    solver settled for it: the lanes and the lane rate it staged
    (`CONNECTION_ROWS`), the streams it carries in their order
    (`stream_inputs`), and the connection's attributes no value carries
    (`UNCARRIED`): its clock lane's mode (`ClockMode`), the virtual channel its source parks the
    streams' embedded-data lines on, and the pixel clock in kHz its source states to the receiver.
    Each is None where the connection leaves it unstated, which runs as `PortType.CSI` says."""

    name: str
    lanes: int
    rate_mbps: int
    streams: Tuple[Stream, ...]
    clock_mode: Optional[int] = None
    embedded_vc: Optional[int] = None
    pclk_khz: Optional[int] = None
    #: The bus the port's blocks answer on, the port's I²C bus; "" where no port names one.
    bus: str = ""

    @classmethod
    def of(cls, inputs: Mapping[str, int], name: str) -> "Connector":
        """Connector `name` from the host's staged `inputs`, by row and input
        name. RuntimeError naming the row when the solver staged no solved
        connection there."""
        missing = [f"{name}_{row}" for row in CONNECTION_ROWS if f"{name}_{row}" not in inputs]
        if missing:
            raise RuntimeError(f"the solver staged no {missing[0]}: the connection into {name} "
                               f"was not solved")
        streams = []
        k = 0
        while f"{name}.vc{k}" in inputs:
            if int(inputs[f"{name}.vc{k}"]) != NO_STREAM:
                streams.append(Stream(index=k, vc=int(inputs[f"{name}.vc{k}"]),
                                      door=int(inputs[f"{name}.door{k}"]),
                                      part=int(inputs[f"{name}.part{k}"])))
            k += 1
        return cls(name=name, lanes=int(inputs[f"{name}_lanes"]), rate_mbps=int(inputs[f"{name}_rate"]),
                   streams=tuple(streams))

    def with_connection(self, declaration) -> "Connector":
        """This connector with the attributes the solver settled on the connection into it (`UNCARRIED`),
        from the port's `connection`, and the port's bus; an attribute the two ends do not both state stays None."""
        settled = dict(getattr(declaration, "connection", ()) or ())
        return dataclasses.replace(self, bus=str(getattr(declaration, "i2c_bus", "") or ""),
                                   **{name: settled.get(name) for name in UNCARRIED})


@dataclasses.dataclass(frozen=True)
class ChannelNode:
    """The node the solved graph puts on a virtual channel of a camera
    connector: the address the host reaches the channel's camera block at,
    whether the node is a camera map's (a pod's or an NXS Camera's camera
    door, or a passive node) rather than a head the host programs, and the
    compiled mode table of a passive node, any camera's on a port whose NXS
    Hub's bus another node owns, which the host serves with no I²C transfer
    (None for any other)."""

    addr: int
    camera_map: bool = False
    passive: Optional[bytes] = None


@dataclasses.dataclass(frozen=True)
class BootTable:
    """What a host's capture contract for a port is generated from (`nxs.host.boot_table`): the
    connector with what the solver settled for it (`Connector`: its name, its lanes and the
    connection's attributes), the port's capture table and the sensors its rows pool
    (`table.served_table`), the node the solved graph puts on each virtual channel, by channel
    (`ChannelNode`), `direct`, a camera's own lanes on the connector, and `heads`, the pool
    sensors the bare heads' nodes serve (None: the whole pool)."""

    connector: Connector
    table: Tuple[Any, ...]
    pool: Tuple[Any, ...] = ()
    channels: Mapping[int, ChannelNode] = dataclasses.field(default_factory=dict)
    direct: bool = False
    heads: Optional[Tuple[Any, ...]] = None


class Form(enum.IntEnum):
    """The node a stream takes: a camera door's, or a passive node."""

    DOOR = 0
    PASSIVE = 1


@dataclasses.dataclass(frozen=True)
class StreamNode:
    """One stream of a camera connector and its node: its place among the
    feeding output's streams, its virtual channel, the address its node
    sits at, its form, the part on its camera's head (`SensorPart`), the
    link it rides, its camera's whole compiled mode table, the CAMERA_MAP
    mode rows of the head's image (`head_modes`), None where the solved
    graph holds no image of the head, and a passive node's rows
    (`passive_rows`), none for a camera door's node."""

    index: int
    vc: int
    addr: int
    form: Form
    part: int
    link: str
    modes: Optional[bytes] = None
    rows: Tuple[Tuple[int, ...], ...] = ()


@dataclasses.dataclass(frozen=True)
class Place:
    """One stream place `k` of the owner's connector as a host reads it: the virtual channel the
    output carries its stream on (None for a link the composition leaves out), whether the owner
    commands its camera through a door, its part code, the link it rides, the address the owner
    reaches its camera at, the image the camera runs (None where the root holds none), the
    stream description its camera states: its compatible, its formats and the mode it runs, the
    camera's node, and the mode table its node carries where no head image gives one: a described
    stream's one format (`described.mode_table`), None for a camera's place."""

    index: int
    vc: Optional[int]
    door: bool
    part: int
    link: str
    addr: int
    image: Optional[bytes] = None
    compatible: str = ""
    formats: Tuple[Mapping[str, Any], ...] = ()
    mode: str = ""
    camera: str = ""
    modes: Optional[bytes] = None


def nodes(placed, owned: bool = True) -> Tuple[StreamNode, ...]:
    """The node of each place of `placed` (`Place`) whose output carries a stream, in their
    order: a door's form where the owner commands the camera through a door on a port the host
    owns (`owned`), else a passive node with its rows (`passive_rows`). A node carries the place's
    own mode table where it states one, else its head image's."""
    out = []
    for place in placed:
        if place.vc is None or int(place.vc) == NO_STREAM:
            continue
        form = Form.DOOR if place.door and owned else Form.PASSIVE
        modes = place.modes if place.modes is not None else mode_rows(place.image)
        out.append(StreamNode(index=place.index, vc=int(place.vc), addr=int(place.addr), form=form,
                              part=int(place.part), link=place.link, modes=modes,
                              rows=rows_of(place.image) if form == Form.PASSIVE else ()))
    return tuple(out)


def channels(streams: Iterable[StreamNode], passive: bool, where: str) -> Dict[int, Any]:
    """The node each of `streams` (`stream_nodes.StreamNode`) takes on its virtual channel (`ChannelNode`), by
    the channel: at its address, a camera door's a camera map's. Where the port's NXS Hub's bus is
    another node's (`passive`), each camera channel's node is passive, a bare head's too since
    nothing on this host writes it: it carries its camera's whole mode table (`passive_modes`)."""
    return {node.vc: ChannelNode(addr=node.addr, camera_map=node.form == Form.DOOR or passive,
                                 passive=passive_modes(node, where) if passive else None)
            for node in streams}


def passive_modes(node, where: str) -> bytes:
    """The mode table a passive node carries, its stream's. The node carries
    each mode's depth, the sample bits of its data type code, so a code the
    `Csi2DataType` table does not name is refused by the code. SystemExit
    for that, naming the port `where`, and where the port's graph image
    holds no image of the stream's head."""
    from nxs.records.fields import RecordError, depth_of, mode_entries

    if node.modes is None:
        raise SystemExit(f"nxs host: {where}: the passive node of link {node.link} takes its "
                         f"personality's mode table, and the port's graph image holds none")
    try:
        for m in mode_entries(node.modes):
            depth_of(m["data_type"], f"nxs host: {where}: link {node.link} mode {m['value']}")
    except RecordError as exc:
        raise SystemExit(str(exc)) from None
    return node.modes


def rows_of(image: Optional[bytes]) -> Tuple[Tuple[int, ...], ...]:
    """A passive node's rows from its head's `image` (`passive_rows`), none for no image or no camera map."""
    from nxs._generated_constants import NxsMap
    from nxs.image_program import load
    from nxs.personality import records

    info = records.camera_map_info(load(image).trailer) if image is not None else None
    if not info:
        return ()
    wanted = (int(NxsMap.ParamId.EXPOSURE_US), int(NxsMap.ParamId.GAIN_MDB))
    ranged = [row for row in info["rows"] if row.id in wanted]
    out = []
    for index, mode in enumerate(info["modes"]):
        line = int(info["law_modes"][mode["value"]]["line_time_ns"])
        out += [(index, row.id, *row.values[:3], row.default) for row in ranged]
        out.append((index, int(NxsMap.ParamId.LINE_TIME_NS), line, line, 0, line))
    return tuple(out)


def mode_rows(image: Optional[bytes]) -> Optional[bytes]:
    """The CAMERA_MAP mode rows of a head's `image` (`head_modes`), None for no image."""
    from nxs.image_program import load
    from nxs.personality import records

    if image is None:
        return None
    return records.camera_map_mode_rows(load(image).trailer)
