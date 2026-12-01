# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""One root as the camera family's laws read it: its owner, the NXS Hub its
connector takes (none on a lone head), its links in the NXS Hub's port order
with the peers along each, the output the owner takes, each link's mode and
each camera's laws.

The view reads the declared graph through the root's `RootView`, so a link
the composition leaves out keeps its blocks and says it is left out. A
multiplexed CSI-2 stream into the owner's connector comes from an NXS Hub,
whose GMSL inputs are the links, each named for its letter. One sensor's
stream comes from a head, or an NXS Pod that carries one, as the one link
`A`. A block that carries a head takes one sensor's stream in."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional, Tuple

from nxs._generated_constants import NxsMap
from nxs.blocks import Peer
from nxs.camera.laws import CameraLaws
from nxs.camera.timing import connector_lanes, gap_row
from nxs.description import display, present
from nxs.records.fields import MODE_PARAM
from nxs.roots import RootView, Solved, planned_in

PortDirection, PortType = NxsMap.PortDirection, NxsMap.PortType
#: The name of the one link of a connector that takes a head with no NXS Hub.
LONE_LINK = "A"


@dataclass(frozen=True)
class Link:
    """One link of a port: its name, the port of the NXS Hub it rides, the
    peers along it, and whether the composition leaves it out."""

    name: str
    port: str
    source: Optional[Peer]
    pod: Optional[Peer]
    camera: Optional[Peer]
    left_out: bool


@dataclass(frozen=True)
class Lanes:
    """The owner's lanes row of a root's connector (`<connector>_lanes`): the count the composition
    or the declaration states there (None for none), the counts the row offers, its default, and
    the counts each other connector of the owner offers, by connector."""

    row: str
    stated: Optional[int]
    offered: Tuple[int, ...]
    default: int
    others: Mapping[str, Tuple[int, ...]]


@dataclass(frozen=True)
class Feed:
    """What feeds an input of the NXS Hub: the block at the line's other end, and whether a cable of two
    connectors carries the line."""

    source: Peer
    cabled: bool


class PortView:
    """A root of the camera family, read through its `RootView`."""

    def __init__(self, view: RootView, nxs_hub: Optional[Peer], through: Optional[str],
                 links: Tuple[Link, ...]) -> None:
        self._view = view
        self._nxs_hub = nxs_hub
        self._through = through
        self._links = links

    @classmethod
    def of(cls, view: RootView) -> PortView:
        """The camera family's view of the root `view` reads: no NXS Hub and no link where the
        owner's connector takes no camera stream."""
        top = _feeding(view)
        if top is None:
            return cls(view, None, None, ())
        if _type(top) == PortType.CSI:
            links = tuple(_link(view, top.node, port.name) for port in top.description.ports
                          if _is_link(view, top.node, port))
            return cls(view, top, _connector(top), links)
        member = next(port for _node, port in _members(view) if view.peer(view.root.owner, port) == top)
        return cls(view, None, None, (Link(LONE_LINK, member, None, *_carried(view, top), top.left_out),))

    @property
    def owner(self) -> str:
        """The root's owner node."""
        return self._view.root.owner

    @property
    def connector(self) -> str:
        """The owner's connector the root takes, as a refusal heads a link of it (`cam0/A`)."""
        return self._view.root.port

    @property
    def nxs_hub(self) -> Optional[Peer]:
        """The NXS Hub the owner's connector takes, None on a lone head."""
        return self._nxs_hub

    @property
    def links(self) -> Tuple[Link, ...]:
        """The port's links, in the NXS Hub's port order."""
        return self._links

    @property
    def through(self) -> Optional[str]:
        """The NXS Hub's output the owner takes."""
        return self._through

    def mode(self, link: str) -> str:
        """The mode link `link`'s camera runs: its declared one, else the one the port laws give it."""
        declared = _declared_mode(self._link(link).camera)
        return declared if declared is not None else self.laws().modes(self)[link]

    def camera_laws(self, link: str) -> Optional[CameraLaws]:
        """The laws of link `link`'s camera, None for a link with no camera. The read is the NXS
        Hub's, a LAW row of the image; on a lone head it writes none."""
        camera = self._link(link).camera
        if camera is None:
            return None
        return self._view.laws(self._nxs_hub.node if self._nxs_hub is not None else None, camera)

    def settled(self, port: str) -> Mapping[str, Any]:
        """What the solve settled on the connection at the NXS Hub's own `port`, by attribute (`lanes`
        and `rate_mbps` on a CSI output): {} where nothing is connected there or the root takes no
        NXS Hub. It is the typed solve's answer, which a settle law reads while it settles
        (`RootView.settled`), and a host can settle a rate below the NXS Hub's row."""
        if self._nxs_hub is None:
            return {}
        end = (self._nxs_hub.node, port)
        return next((dict(edge.solved) for edge in self._view.graph.edges if end in (edge.source, edge.target)), {})

    def feed(self, port: str) -> Optional[Feed]:
        """What feeds the NXS Hub's input `port`: None where nothing does or the root takes no NXS Hub."""
        if self._nxs_hub is None:
            return None
        end = (self._nxs_hub.node, port)
        edge = next((edge for edge in self._view.graph.edges if edge.target == end), None)
        return None if edge is None else Feed(self._view.peer(*end), edge.cable is not None)

    def frame_gap(self) -> Tuple[str, Optional[int]]:
        """The owner's frame gap row of the root's connector, as a declaration names it, and its value
        in microseconds; None where the owner states no such row (`timing.gap_row`)."""
        return gap_row(self._view)

    def lanes(self) -> Optional[Lanes]:
        """The owner's lanes row of the root's connector, with the counts each other connector of the
        owner offers; None where the owner states no such row."""
        owner = self._view.node(self.owner)
        name = f"{self._view.root.port}_lanes"
        row = next((row for row in owner.description.rows if row.name == name), None)
        if row is None:
            return None
        stated = owner.values.get(name)
        others = {connector: offered for connector, offered in connector_lanes(owner.description).items()
                  if connector != self._view.root.port}
        return Lanes(row=name, stated=None if stated is None else int(stated),
                     offered=tuple(int(v) for v in row.values), default=int(row.default), others=others)

    def laws(self) -> Any:
        """The port laws (`PortLaws`): the NXS Hub's, else a lone head's."""
        from nxs.camera.lone import LoneHead

        return self._nxs_hub.laws if self._nxs_hub is not None else LoneHead()

    def _link(self, name: str) -> Link:
        """The link named `name`."""
        return next(link for link in self._links if link.name == name)


def running_mode(solved: Solved, camera: str, declared: Mapping[str, int], row: Any) -> str:
    """The mode the camera node `camera` runs, staged by the block `solved` reads: what `PortView.mode`
    answers for the link it rides. Where no compose plans `solved` or no link carries the camera, no
    law answers: its `mode` row `row`'s value in `declared` by name, else `row`'s default."""
    view = planned_in(solved)
    if view is not None:
        port = PortView.of(view)
        link = next((link.name for link in port.links if link.camera is not None and link.camera.node == camera),
                    None)
        if link is not None:
            return port.mode(link)
    return display(row, int(declared.get(MODE_PARAM, row.default)))


def _members(view: RootView) -> Tuple[Tuple[str, str], ...]:
    """Each `(owner, port)` of the root's connector: its members, else the port itself."""
    owner = view.root.owner
    return tuple((owner, port.name) for port in view.graph.nodes[owner].description.ports
                 if port.name == view.root.port or port.name.startswith(f"{view.root.port}."))


def _feeding(view: RootView) -> Optional[Peer]:
    """The block whose camera stream feeds the owner's connector, as declared; None for none."""
    for owner, port in _members(view):
        peer = view.peer(owner, port)
        if peer is not None and _type(peer) in (PortType.CSI, PortType.CSI_SENSOR):
            return peer
    return None


def _type(peer: Peer) -> int:
    """The type of the peer's own port."""
    return int(peer.description.port(peer.port).type)


def _connector(peer: Peer) -> str:
    """The connector the peer's own port is a member of, the port itself for one of no connector."""
    head = peer.port.rpartition(".")[0]
    port = peer.description.port(head) if head else None
    return head if port is not None and port.type == PortType.CONNECTOR else peer.port


def _is_link(view: RootView, nxs_hub: str, port: Any) -> bool:
    """Whether the NXS Hub's `port` is a GMSL input a source feeds."""
    return (port.type == PortType.GMSL and port.direction == PortDirection.INPUT
            and view.peer(nxs_hub, port.name) is not None)


def _link(view: RootView, nxs_hub: str, port: str) -> Link:
    """The link behind the NXS Hub's `port`: its source, and what the source carries. A source that
    carries no head (a GMSL camera) is the link's camera."""
    source = view.peer(nxs_hub, port)
    pod, camera = _carried(view, _head_peer(view, source)) if head_input(source) else (None, source)
    return Link(port.rpartition(".")[2], port, source, pod, camera, source.left_out)


def _carried(view: RootView, peer: Optional[Peer]) -> Tuple[Optional[Peer], Optional[Peer]]:
    """The NXS Pod and the camera at a head's place: a block that carries a head is the pod, with
    the camera it carries; any other block is the camera."""
    if peer is None or head_input(peer) is None:
        return None, peer
    return peer, _head_peer(view, peer)


def head_input(peer: Peer) -> Optional[str]:
    """The block's input of one sensor's stream, None for a block that carries no head."""
    return next((port.name for port in peer.description.ports
                 if port.type == PortType.CSI_SENSOR and port.direction == PortDirection.INPUT), None)


def _head_peer(view: RootView, peer: Peer) -> Optional[Peer]:
    """The block connected to the head input of `peer`, None for none."""
    return view.peer(peer.node, head_input(peer))


def _declared_mode(camera: Optional[Peer]) -> Optional[str]:
    """The name of the mode the camera declares, None for a camera that declares none."""
    if camera is None or MODE_PARAM not in camera.declared:
        return None
    row = camera.description.row(MODE_PARAM)
    return present(row).labels[list(row.values).index(int(camera.declared[MODE_PARAM]))]
