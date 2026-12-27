# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The camera family's settle law: what the port types of one root settle
for one composition, one function for each name of `nxs.camera.settled`.

The law reads the root through `PortView` and the laws of the block the
owner's connector takes (`PortLaws`): the NXS Hub's, or `LoneHead` on a
connector that takes a head. The laws refuse a shape first. A link's facts
are one mapping, laid at every end along the link: the NXS Hub's link port,
the source's ends, the NXS Pod's and the camera's, and on a lone head the
owner's connector member. The owner's connector names sit at that member,
with each stream place's rate, and the stand-in at the NXS Hub's end of the
owner's connection. A link the composition leaves out settles no wire
attribute: only its camera's stream description takes a place at the owner's
connector. On a port that draws no camera behind an NXS Hub whose bus another
device masters, the output rows that device states settle the places
(`nxs.camera.described`)."""

from __future__ import annotations

import dataclasses
from decimal import Decimal
from typing import (Any, Dict, FrozenSet, Iterable, List, Mapping, NamedTuple, Optional, Protocol, Sequence, Tuple,
                    runtime_checkable)

from nxs import blocks, packages
from nxs._generated_constants import NxsMap
from nxs.camera import camera_block, head, laws, settled
from nxs.camera.described import Cable, camera_rows, csi_rows, places as row_places, refuse as refuse_rows
from nxs.camera.lone import LoneHead
from nxs.camera.port import Link, PortView
from nxs.description import present
from nxs.personality.pins import CHROMACITY, HOST_ADDRESS
from nxs.compose import End
from nxs.laws import Settled
from nxs.records.fields import ACTION_PARAM, FRAME_PERIOD_PARAM, LINE_TIME_PARAM, MODE_PARAM, PARTS, TRIGGER_PARAM
from nxs.records.outputs import OutputRow
from nxs.roots import RootView
from nxs.suite.nodes import DOOR as POD_DOOR
from nxs.suite.options import common_span

ParamId, PortType, PortDirection = NxsMap.ParamId, NxsMap.PortType, NxsMap.PortDirection
#: Names to integers, as a place settles them.
Names = Dict[str, int]
#: The rows a port declares its gain in, in mdB, and its exposure in, in us: the NXS Hub's, and on
#: a lone head the camera's.
GAIN_ROW, EXPOSURE_ROW = laws.GAIN_ROW, laws.EXPOSURE_ROW
#: The trigger value a head converts the NXS Hub's pulse at.
FAST = "fast"


class _Asked(NamedTuple):
    """The port laws and their answers for one root, each asked once."""

    laws: Any
    lines: Mapping[str, int]
    rates: Mapping[str, int]
    frames: Mapping[str, int]
    pulsed: FrozenSet[str]
    channels: Mapping[str, int]


@runtime_checkable
class _Owner(Protocol):
    """An owner's laws of the camera family's kind, as this law reads them (`OwnerPackage.masters`)."""

    def masters(self) -> bool:
        """Whether the owner flashes the NXS Pods it masters."""


def settle(view: RootView) -> Settled:
    """The attributes, the root facts, the copies and the variants the root `view` reads settles.
    `blocks.Refused` for a shape the port laws refuse, under the declared sync a pulsed link whose camera
    does not convert the pulse (`_unconverted`), and a declared gain or exposure a head does not take or the
    port's lock does not fit (`gain`).
    Nothing for a root that holds no camera link and whose owner publishes no laws of the camera
    family's kind (`_owner`): another family's root."""
    port = PortView.of(view)
    if not port.links and _owner(view, port) is None:
        return Settled()
    asked = _ask(port)
    links = tuple(link for link in port.links if not link.left_out)
    cameras = tuple(link for link in links if link.camera is not None)
    _unconverted(port, asked, links)
    gained = gain(view, port, asked, cameras)
    told = {link.name: _link_facts(view, port, asked, link, gained) for link in links}
    attributes = _along(view, links, told)
    timed_link = _timed_stream(asked, cameras, told)
    _at_member(attributes, view, port, asked, cameras, told, timed_link)
    if port.nxs_hub is not None:
        attributes[(port.nxs_hub.node, port.nxs_hub.port)] = stand_in(view, port, asked)
    is_owned = owned(view, port)
    return Settled(attributes=attributes, copies=_copies(view, port, timed_link), variants=variants(port, cameras),
                   own_values=own_values(port, cameras),
                   facts={settled.OWNED: is_owned, settled.FLASHED: flashed(view, port, is_owned),
                          settled.SYNC_UP: sync_up(port)})


def _at_member(attributes: Dict[End, Dict[str, Any]], view: RootView, port: PortView, asked: _Asked,
               cameras: Sequence[Link], told: Mapping[str, Names], timed_link: Optional[Link]) -> None:
    """Lay over `attributes` what settles at the owner's connector member (`_member_names`), nothing where the
    root reaches no member."""
    member = _connector_member(view, port)
    if member is not None:
        attributes.setdefault(member, {}).update(_member_names(view, port, asked, cameras, told, timed_link))


def _along(view: RootView, links: Sequence[Link], told: Mapping[str, Names]) -> Dict[End, Dict[str, Any]]:
    """Each link's facts `told` laid at every end along it (`_ends`), by the end."""
    attributes: Dict[End, Dict[str, Any]] = {}
    for link in links:
        for end in _ends(view, link):
            attributes.setdefault(end, {}).update(told[link.name])
    return attributes


def _ask(port: PortView) -> _Asked:
    """The laws of the block the owner's connector takes, the NXS Hub's or a lone head's, once they
    hold the shape (`PortLaws.refuse`), with what they answer for `port`. Refused in one line for an
    NXS Hub whose block no installed package offers, which publishes no laws."""
    given = port.nxs_hub.laws if port.nxs_hub is not None else LoneHead()
    if given is None:
        where, offered = f"nodes.{port.nxs_hub.node}", port.nxs_hub.description.type
        raise blocks.Refused(f"{where}: no installed package offers the NXS Hub {offered}, whose laws settle the port",
                             [packages.install_alternative(offered)], where=where)
    given.refuse(port)
    return _Asked(given, given.lines(port), given.rates(port), given.frame_lengths(port),
                  frozenset(given.pulsed(port)), given.channels(port))


def _link_facts(view: RootView, port: PortView, asked: _Asked, link: Link, gained: Names) -> Names:
    """Link `link`'s facts: where the owner reaches it and whether its head takes the pulse, and
    with a camera the camera's own facts in its mode, its periods, frame and rate, the gain and the
    exposure."""
    found = {**reached(port, asked, link), **pulsed(asked, link)}
    if link.camera is None:
        return found
    timed_at = periods(view, port, asked, link)
    exposed = exposure(port, link)
    _held_exposure(view, port, link, exposed[settled.EXPOSURE_US], timed_at)
    return {**sent(port, link), **timed_at, **frames(asked, link), **rates(asked, link), **gained, **exposed, **found}


# ── the root facts ───────────────────────────────────────────────────────

def owned(view: RootView, port: PortView) -> int:
    """1 where the root's owner masters the bus of the NXS Hub its connector takes, and on a lone
    head; 0 where another node masters it."""
    if port.nxs_hub is None:
        return 1
    return int(port.owner in _bus_masters(view, port))


def describer(view: RootView, port: PortView) -> Optional[str]:
    """The node that describes the streams of the root's connector: the one that masters the bus
    of the NXS Hub the connector takes, where the owner masters none of it. None on a lone head and
    where the owner masters the bus."""
    if port.nxs_hub is None:
        return None
    masters = _bus_masters(view, port)
    return None if port.owner in masters else next(iter(masters), None)


def _bus_masters(view: RootView, port: PortView) -> List[str]:
    """The node that masters each I²C input of the NXS Hub `port` takes that a source feeds, in its port order."""
    buses = [p.name for p in port.nxs_hub.description.ports
             if p.type == PortType.I2C and p.direction == PortDirection.INPUT]
    fed = [view.graph.source(port.nxs_hub.node, bus) for bus in buses]
    return [_master(view.graph, end)[0] for end in fed if end is not None]


def _master(graph: Any, end: End, seen: FrozenSet[End] = frozenset()) -> End:
    """The end that masters the bus `end` feeds: `end` itself, else, where `end` is a bus port
    another source feeds (an NXS Module's on its host's bus), that source's master."""
    port = graph.port_of(end)
    fed = graph.source(*end) if port is not None and port.direction == PortDirection.BUS else None
    if fed is None or fed in seen:
        return end
    return _master(graph, fed, seen | {end})


def flashed(view: RootView, port: PortView, is_owned: int) -> int:
    """1 where the root is owned and its owner flashes the NXS Pods it masters (`masters()`); 0 for
    an owner whose laws are not the camera family's kind."""
    owner = _owner(view, port)
    return int(bool(is_owned) and owner is not None and owner.masters())


def _owner(view: RootView, port: PortView) -> Optional[_Owner]:
    """The laws the root's owner publishes where they are the camera family's kind, None for an
    owner that publishes none or another family's."""
    published = view.node(port.owner).description.laws
    return published if isinstance(published, _Owner) else None


def sync_up(port: PortView) -> int:
    """1 where the NXS Hub's declared sync paces the whole port: its frame sync declared, no link
    left out and a camera to pace."""
    nxs_hub = port.nxs_hub
    paced = nxs_hub is not None and nxs_hub.declared.get(laws.SYNC_ROW) in laws.SYNC_PACED
    whole = not any(link.left_out for link in port.links)
    return int(paced and whole and any(link.camera is not None for link in port.links))


# ── a link's facts ───────────────────────────────────────────────────────

def _ends(view: RootView, link: Link) -> List[End]:
    """Every end along `link` in the root's tree: the end above each of its blocks and that block's own."""
    found: List[End] = []
    for peer in (link.source, link.pod, link.camera):
        if peer is not None and peer.node in view.tree:
            found += [tuple(view.tree[peer.node]), (peer.node, peer.port)]
    return list(dict.fromkeys(found))


def sent(port: PortView, link: Link) -> Names:
    """The MIPI lanes and data type link `link`'s camera sends in its mode."""
    lanes, data_type = head.mipi(link.camera.description, port.mode(link.name))
    return {settled.HEAD_LANES: int(lanes), settled.HEAD_DATA_TYPE: int(data_type)}


def periods(view: RootView, port: PortView, asked: _Asked, link: Link) -> Names:
    """The line and frame periods of link `link`'s camera at the line the port laws give it, its
    laws read on the NXS Hub's behalf, and on no member's on a lone head. Neither for a camera that
    publishes no laws."""
    reader = port.nxs_hub.node if port.nxs_hub is not None else None
    found = view.laws(reader, link.camera)
    if found is None:
        return {}
    mode = port.mode(link.name)
    line = asked.lines.get(link.name)
    line_ns, frame_ns = head.periods(found.at_lines({mode: line}) if line else found, mode,
                                     int(asked.frames.get(link.name, 0)))
    return {settled.LINE_NS: int(line_ns), settled.FRAME_NS: int(frame_ns)}


def frames(asked: _Asked, link: Link) -> Names:
    """Link `link`'s frame length in lines, 0 where no rate law fixes the frame."""
    return {settled.FRAME_LENGTH: int(asked.frames.get(link.name, 0))}


def rates(asked: _Asked, link: Link) -> Names:
    """Link `link`'s rate in mfps, 0 for its mode's own."""
    return {settled.RATE_MFPS: int(asked.rates.get(link.name, 0))}


def exposure(port: PortView, link: Link) -> Names:
    """The declared exposure in us, the NXS Hub's or on a lone head the camera's; 0 for none."""
    declaring = port.nxs_hub or link.camera
    shown = _scaled(declaring, EXPOSURE_ROW, 0) if EXPOSURE_ROW in declaring.declared else 0
    return {settled.EXPOSURE_US: shown}


def pulsed(asked: _Asked, link: Link) -> Names:
    """1 where the port laws pulse link `link`'s head and its camera converts the pulse."""
    return {settled.PULSED: int(bool(_conversion(asked, link)))}


def _unconverted(port: PortView, asked: _Asked, links: Sequence[Link]) -> None:
    """Refuse, where the declared sync paces the port (`sync_up`), the first link the port laws pulse
    whose camera does not convert the pulse, at the NXS Hub's port of that link."""
    stuck = next((link for link in links if _conversion(asked, link) is False), None) if sync_up(port) else None
    if stuck is not None:
        raise _refused(f"nodes.{port.nxs_hub.node}.ports.{stuck.port}",
                       f"link {stuck.name}'s personality offers no trigger conversion, so its head takes no pulse",
                       [laws.free_way(port.nxs_hub)])


def _conversion(asked: _Asked, link: Link) -> Optional[bool]:
    """Whether link `link`'s camera converts the pulse the port laws give its head (`_converts`);
    None where the laws pulse no camera on it."""
    if link.name not in asked.pulsed or link.camera is None:
        return None
    return _converts(link.camera.description)


def _converts(description: Any) -> bool:
    """Whether a camera converts the NXS Hub's pulse: at the fast value of its trigger row, else of
    its personality's trigger parameter beside its action."""
    rows = {row.name: row for row in description.rows}
    by_row = next((row for row in description.rows if row.id == ParamId.TRIGGER), None)
    if by_row is not None:
        return FAST in (present(by_row).labels or ())
    return ACTION_PARAM in rows and TRIGGER_PARAM in rows and FAST in (present(rows[TRIGGER_PARAM]).labels or ())


def reached(port: PortView, asked: _Asked, link: Link) -> Names:
    """Link `link`'s camera door (0 for none) and the address the owner reaches its camera at: the
    NXS Pod's declared door, else the camera door the port laws give; a camera with no door at its
    `host-address` pin, else where the port laws put its head."""
    found = asked.laws.addresses(port, link.name)
    stated = link.pod.pins.get(POD_DOOR) if link.pod is not None else None
    door = int(stated if stated is not None else found.camera or 0)
    pinned = link.camera.pins.get(HOST_ADDRESS) if link.camera is not None else None
    address = door or (pinned if pinned is not None else found.head)
    return {settled.DOOR: door, settled.ADDRESS: int(address or 0)}


# ── the gain ─────────────────────────────────────────────────────────────

def gain(view: RootView, port: PortView, asked: _Asked, cameras: Sequence[Link]) -> Names:
    """The declared gain in mdB on the node that declares it (`declaring`), held to every head's gain row,
    in free run to a declared exposure as the root `view`'s declaration states both (`_unexposed`) and under
    the frame sync to a pair the lock fits (`_unfit`); none where none is declared."""
    peer = declaring(port)
    if peer is None or not cameras or GAIN_ROW not in peer.declared:
        return {}
    mdb = _scaled(peer, GAIN_ROW, 3)
    where = f"nodes.{peer.node}.parameters.{GAIN_ROW}"
    _held(where, mdb, [link.camera for link in cameras])
    _unexposed(port, dataclasses.replace(peer, declared=dict(view.graph.nodes[peer.node].values)), where)
    _unfit(port, asked, cameras, where)
    return {settled.GAIN_MDB: mdb}


def declaring(port: PortView) -> Optional[blocks.Peer]:
    """The node a port declares its gain and its exposure on: the NXS Hub, else a lone head's camera; None
    for neither. The gain's judge (`gain`) and the capture records' (`nxs.host.record`) read it."""
    cameras = [link.camera for link in port.links if link.camera is not None and not link.left_out]
    return port.nxs_hub or (cameras[0] if cameras else None)


def locks_pair(heads: Sequence[Tuple[str, bool]]) -> bool:
    """Whether one gain locks the camera links of a frame-synced port, each head given as its sensor kind
    (its compatible) and whether it takes the pulse: a pair of one sensor kind whose heads both take it.
    The gain's judge (`_unfit`) and the capture records' (`nxs.host.record`) read it."""
    return len(heads) == 2 and len({kind for kind, _pulsed in heads}) == 1 and all(taken for _kind, taken in heads)


def _unfit(port: PortView, asked: _Asked, cameras: Sequence[Link], where: str) -> None:
    """Refuse at `where` a gain declared where the frame sync paces the port (`sync_up`) on a port the lock
    does not fit (`locks_pair`), naming what does not fit: two sensor kinds, else a head that takes no
    pulse."""
    heads = {link.name: (link.camera.description.identity.compatible, bool(_conversion(asked, link)))
             for link in cameras}
    if not sync_up(port) or locks_pair(list(heads.values())):
        return
    kinds = list(dict.fromkeys(kind for kind, _taken in heads.values()))
    if len(kinds) > 1:
        fact = "under frame sync the gain locks a pair of one sensor kind, and the port runs " + " beside ".join(
            f"link {name}'s {kind}" for name, (kind, _taken) in heads.items())
    else:
        fact = "under frame sync the gain locks a pair whose heads take the pulse, and " + " and ".join(
            f"link {name}'s {kind}" for name, (kind, taken) in heads.items() if not taken) + " takes none"
    raise _refused(where, fact, [laws.free_way(port.nxs_hub)])


def _unexposed(port: PortView, stated: blocks.Peer, where: str) -> None:
    """Refuse at `where` a gain the node `stated` declares in free run beside no exposure or an exposure of
    0, `stated` holding the rows its declaration states and none a live set lays over. In free run the gain
    locks the cameras at the declared exposure, which a frame sync's pulse sets in its place. So a set of a
    lone head's gain, which its declaration does not state, is not judged here."""
    paced = port.nxs_hub is not None and port.nxs_hub.declared.get(laws.SYNC_ROW) in laws.SYNC_PACED
    if GAIN_ROW not in stated.declared or paced or (EXPOSURE_ROW in stated.declared
                                                   and _scaled(stated, EXPOSURE_ROW, 0)):
        return
    exposure = f"nodes.{stated.node}.parameters.{EXPOSURE_ROW}"
    told = "is 0" if EXPOSURE_ROW in stated.declared else "states none"
    raise _refused(where, f"in free run the gain locks the {'cameras' if port.nxs_hub else 'camera'} at a "
                   f"declared exposure, and {exposure} {told}", [exposure])


def _held(where: str, mdb: int, heads: Sequence[blocks.Peer]) -> None:
    """Refuse a gain of `mdb` that a head's gain row does not take, at `where`: a head with no gain
    row, heads whose spans share no gain, and a gain off their shared span."""
    spans = {peer.description.identity.compatible: _gain_span(peer.description) for peer in heads}
    names = sorted(spans)
    lacking = next((name for name in names if spans[name] is None), None)
    if lacking is not None:
        raise _refused(where, f"{lacking} states no gain law", ["drop the key"])
    who = " and ".join(names)
    shared = common_span([spans[name] for name in names])
    if shared is None:
        raise _refused(where, f"{who} take no gain in common", ["drop the key"])
    _on_span(where, mdb, shared, who, len(names))


def _on_span(where: str, mdb: int, span: Tuple[int, int, int], who: str, count: int) -> None:
    """Refuse a gain of `mdb` below, past or between the steps of `span`, the span `who` share."""
    lo, hi, step = span
    if mdb < lo:
        raise _refused(where, f"{_db(mdb)} is below {who}'s {_db(lo)} dB", [f"{where}: {_db(lo)}"])
    if mdb > hi:
        raise _refused(where, f"{_db(mdb)} is past {who}'s {_db(hi)} dB", [f"{where}: {_db(hi)}"])
    if (mdb - lo) % step:
        takes = "takes" if count == 1 else "both take" if count == 2 else "all take"
        places = next(p for p in range(4) if lo % 10 ** (3 - p) == 0 and step % 10 ** (3 - p) == 0)
        below = lo + (mdb - lo) // step * step
        raise _refused(where, f"{_db(mdb)} is not a gain {who} {takes} ({_db(step)} dB steps)",
                       [f"{where}: {v / 1000:.{places}f}" for v in (below, below + step)])


def _gain_span(description: Any) -> Optional[Tuple[int, int, int]]:
    """The `(lo, hi, step)` of a camera's gain row in mdB, None for a camera with none."""
    row = next((row for row in description.rows if row.id == ParamId.GAIN_MDB and row.is_range), None)
    return tuple(int(v) for v in row.values[:3]) if row is not None else None


def _held_exposure(view: RootView, port: PortView, link: Link, us: int, timed_at: Names) -> None:
    """Link `link`'s declared exposure of `us` held to its head (`held_exposure`), at the frame its
    line and frame periods `timed_at` give; nothing for no exposure."""
    if not us:
        return
    declaring = port.nxs_hub or link.camera
    periods_at = (int(timed_at.get(settled.LINE_NS, 0)), int(timed_at.get(settled.FRAME_NS, 0)))
    found = view.laws(port.nxs_hub.node if port.nxs_hub is not None else None, link.camera) if timed_at else None
    held_exposure(f"nodes.{declaring.node}.parameters.{EXPOSURE_ROW}", link.camera.description.identity.compatible,
                  us, _exposure_span(link.camera.description), periods_at, found)


def held_exposure(where: str, who: str, us: int, span: Optional[Sequence[int]], periods_at: Tuple[int, int],
                  found: Any) -> None:
    """Refuse at `where` a declared exposure of `us` that the head `who` does not take: a head with
    no exposure row (`span` None), an exposure off that row's `(lo, hi)`, and one past what the frame
    the head runs leaves past its law's margin. `periods_at` is the head's line and frame in ns (no
    frame bound where either is 0), `found` its laws (`apply_law` states the margin in lines). The
    root solver and the port image's schedule facts both hold an exposure here."""
    if span is None:
        raise _refused(where, f"{who} states no exposure law", ["drop the key"])
    lo, hi = int(span[0]), int(span[1])
    if us < lo:
        raise _refused(where, f"{us} us is below {who}'s {lo} us", [f"{where}: {lo}"])
    if us > hi:
        raise _refused(where, f"{us} us is past {who}'s {hi} us", [f"{where}: {hi}"])
    ceiling = _frame_exposure(periods_at, found)
    if ceiling is not None and us > ceiling:
        raise _refused(where, f"{us} us is past {who}'s {ceiling} us in its frame", [f"{where}: {ceiling}"])


def _frame_exposure(periods_at: Tuple[int, int], found: Any) -> Optional[int]:
    """The longest exposure in us a frame of `periods_at` (its line and frame in ns) leaves: the
    frame's lines less the margin of the laws `found`, at its line, as the head counts it; None where
    no law times the head."""
    line, frame = periods_at
    if not line or not frame:
        return None
    law = getattr(found, "apply_law", None)
    margin = int(law().exposure_margin) if law is not None else 0
    return max(0, frame // line - margin) * line // 1000


def _exposure_span(description: Any) -> Optional[Tuple[int, int]]:
    """The `(lo, hi)` of a camera's exposure row in us, None for a camera with none."""
    row = next((row for row in description.rows if row.id == ParamId.EXPOSURE_US and row.is_range), None)
    return (int(row.values[0]), int(row.values[1])) if row is not None else None


def _db(mdb: int) -> str:
    """A gain in mdB as its decibels print."""
    return f"{mdb / 1000:g}"


def _refused(where: str, fact: str, alternatives: Sequence[str]) -> blocks.Refused:
    """The refusal of `fact` at `where`."""
    return blocks.Refused(f"{where}: {fact}", list(alternatives), where=where)


def _scaled(peer: blocks.Peer, row: str, shift: int) -> int:
    """`peer`'s declared value of `row` as the number its presentation shows, times ten to `shift`."""
    exponent = present(peer.description.row(row)).exponent
    return int(round(Decimal(int(peer.declared[row])).scaleb(exponent + shift)))


# ── the owner's connector ────────────────────────────────────────────────

def _cable(view: RootView, port: PortView) -> Cable:
    """The cable of a described port as its refusals name it (`described.Cable`): the lanes and the lane rate
    the typed solve settles at the owner's connector member, and the places its `vcs` row captures."""
    member = _connector_member(view, port)
    typed = view.settled(member) if member is not None else {}
    owner = view.node(port.owner)
    row = owner.description.attributes(member[1]).get("vcs") if member is not None else None
    return Cable(device=str(describer(view, port)), nxs_hub=port.nxs_hub.node, port=port.nxs_hub.port,
                 rows=str(port.through), connector=f"{port.owner}.{view.root.port}", lanes=int(typed.get("lanes", 0)),
                 rate_mbps=int(typed.get("rate_mbps", 0)),
                 captures=int(owner.values.get(row.name, row.default)) if row is not None else None)


def _member_names(view: RootView, port: PortView, asked: _Asked, cameras: Sequence[Link],
                  told: Mapping[str, Names], timed_link: Optional[Link]) -> Dict[str, Any]:
    """What the root settles at the owner's connector member: the places a described device's rows
    settle (`_described_places`) where it hands rows in, else one place for each of the port's link
    rows, a row for each link letter through its last link's (row 0 is A), with the camera links'
    streams, the timed stream and their stream descriptions and rates. No connection into an owner's
    connector settles a `vcs`."""
    found = _described_places(view, port, asked)
    if found is not None:
        return found
    stated = described(port, asked, cameras, told)
    places = {"vcs": 1 + max((ord(link.name) - ord("A") for link in port.links), default=-1)}
    return {**places, **streams(asked, cameras, told), **timed(asked, timed_link, told), **stated,
            **rated(asked, cameras, told, stated)}


def described_rows(view: RootView, port: Optional[PortView] = None) -> Optional[Tuple[OutputRow, ...]]:
    """The camera rows (`described.camera_rows`) the caller hands in for the root `view` reads, where its
    port (`port`, read from `view` where None) draws no camera and a device describes its streams
    (`describer`); None for any other root."""
    port = port if port is not None else PortView.of(view)
    rows = camera_rows(view.composition.facts)
    if rows is None or any(link.camera is not None for link in port.links) or describer(view, port) is None:
        return None
    return rows


def _described_places(view: RootView, port: PortView, asked: _Asked) -> Optional[Dict[str, Any]]:
    """The places the rows of a described port settle (`described_rows`, `described.places`), at the
    addresses the NXS Hub's package gives each link's head; None for any other port."""
    rows = described_rows(view, port)
    if rows is None:
        return None
    refuse_rows(csi_rows(view.composition.facts), _cable(view, port))
    aliases = getattr(asked.laws, "aliases", None)
    addresses = {name: int(found.head) for name, found in aliases().items()} if callable(aliases) else {}
    return row_places(rows, view.node(describer(view, port)).description.identity.compatible, addresses)


def _connector_member(view: RootView, port: PortView) -> Optional[End]:
    """The owner's connector member the root's tree is reached through, None for a connector that
    takes nothing."""
    return next((tuple(end) for _node, end in view.tree.items() if end[0] == port.owner), None)


def streams(asked: _Asked, cameras: Sequence[Link], told: Mapping[str, Names]) -> Names:
    """Each stream place `k` of the owner's connector, a camera link's each in the port's link
    order: its virtual channel on the output the owner takes, its link's door, its camera's part
    (`part`) and the address its node answers at, the door's or the camera's (`reached`). A place
    whose stream that output does not carry states nothing."""
    out: Names = {}
    for k, link in enumerate(cameras):
        if link.name in asked.channels:
            out.update({f"{settled.STREAM_VC}{k}": int(asked.channels[link.name]),
                        f"{settled.STREAM_DOOR}{k}": told[link.name][settled.DOOR],
                        f"{settled.STREAM_PART}{k}": PARTS[part(link)],
                        f"{settled.STREAM_ADDRESS}{k}": told[link.name][settled.ADDRESS]})
    return out


def part(link: Link) -> str:
    """The part on link `link`'s camera, as its stream place settles it: the camera's `chromacity`
    pin, else the part its facts declare (`laws.chromacity`), colour for a camera whose laws bind no
    facts."""
    pinned = link.camera.pins.get(CHROMACITY)
    bound = getattr(link.camera.laws, "facts", None)
    if bound is None:
        return pinned or laws.CHROMACITIES[0]
    return laws.chromacity(bound(), declared=pinned)


def described(port: PortView, asked: _Asked, cameras: Sequence[Link], told: Mapping[str, Names]) -> Dict[str, Any]:
    """The stream description at each stream place of the owner's connector (`settled.STREAM_FACTS`),
    as the camera's block states it (`camera_block.stream`) for the part the place settles (`part`),
    with the place's control: a composed camera link's at its place where the output the owner takes
    carries its stream, then each camera link the composition leaves out at the next free place, in
    the port's link order, with no virtual channel. The control is a door where the owner reaches
    the camera through one."""
    placed = [(k, link, told[link.name][settled.DOOR]) for k, link in enumerate(cameras) if link.name in asked.channels]
    absent = [link for link in port.links if link.left_out and link.camera is not None]
    placed += [(len(cameras) + i, link, reached(port, asked, link)[settled.DOOR]) for i, link in enumerate(absent)]
    out: Dict[str, Any] = {}
    for k, link, door in placed:
        stated = {**camera_block.stream(link.camera.description, port.mode(link.name), part(link)),
                  settled.STREAM_CONTROL: settled.CONTROL_DOOR if door else settled.CONTROL_PASSIVE}
        out.update({f"{name}{k}": value for name, value in stated.items()})
    return out


def rated(asked: _Asked, cameras: Sequence[Link], told: Mapping[str, Names], stated: Mapping[str, Any]) -> Names:
    """Each composed stream place `k`'s rate in mfps beside its mode (`rate_mfps<k>`), so the block
    that captures reads it with an NXS Hub between: its link's rate, a 0 resolved to the mode's own
    rate (`_own_rate`). None at a place whose camera states no rate for its mode, nor at a link the
    composition leaves out."""
    out: Names = {}
    for k, link in enumerate(cameras):
        if link.name in asked.channels:
            rate = told[link.name][settled.RATE_MFPS] or _own_rate(stated, k)
            if rate:
                out[f"{settled.RATE_MFPS}{k}"] = rate
    return out


def _own_rate(stated: Mapping[str, Any], k: int) -> int:
    """The own rate in mfps of the mode place `k` runs, the `fps_max` the camera states for the
    format its `mode<k>` names in the stream description `stated`; 0 where it states none."""
    mode = stated.get(f"{settled.STREAM_MODE}{k}")
    record = next((r for r in stated.get(f"{settled.STREAM_FORMATS}{k}", ()) if r["name"] == mode), {})
    return int(round(float(record.get("fps_max", 0)) * 1000))


def _timed_stream(asked: _Asked, cameras: Sequence[Link], told: Mapping[str, Names]) -> Optional[Link]:
    """The camera link whose stream rides the lowest channel of the output the owner takes, of
    those with a line period; None for none."""
    carried = [(int(asked.channels[link.name]), k) for k, link in enumerate(cameras)
               if link.name in asked.channels and told[link.name].get(settled.LINE_NS)]
    return cameras[min(carried)[1]] if carried else None


def timed(asked: _Asked, link: Optional[Link], told: Mapping[str, Names]) -> Names:
    """The line and frame periods and the virtual channel of the timed stream's camera (`_timed_stream`)."""
    if link is None:
        return {}
    return {settled.TIMED_LINE_NS: told[link.name][settled.LINE_NS],
            settled.TIMED_FRAME_NS: told[link.name][settled.FRAME_NS],
            settled.TIMED_VC: int(asked.channels[link.name])}


def _copies(view: RootView, port: PortView, link: Optional[Link]) -> Tuple[Tuple[End, End], ...]:
    """The timed stream's camera's line and frame period into the owner's connector's timing inputs."""
    if link is None:
        return ()
    connector = view.root.port
    return (((link.camera.node, LINE_TIME_PARAM), (port.owner, f"{connector}{settled.LINE_TIME_INPUT}")),
            ((link.camera.node, FRAME_PERIOD_PARAM), (port.owner, f"{connector}{settled.PERIOD_INPUT}")))


def stand_in(view: RootView, port: PortView, asked: _Asked) -> Names:
    """1 where the root's owner needs a lost link of a pair of one kind to take the other's stream
    (`OwnerFacts.needs_stand_in`) and the port laws let it."""
    owner = _owner(view, port)
    return {settled.STAND_IN: int(owner is not None and bool(owner.needs_stand_in())
                                  and bool(asked.laws.stands_in(port)))}


# ── the variants ─────────────────────────────────────────────────────────

def variants(port: PortView, cameras: Sequence[Link]) -> Dict[str, Dict[str, Names]]:
    """Each other row a camera's mode row carries: one camera link at it, then every camera link a
    row moves together where it moves more than one, keyed `<links>-<row>` with the links joined by
    `+`, each with its cameras' mode values."""
    tables, at = _at(port, cameras)
    alone = [((name,), row) for name in at for row in tables[name] if row != at[name][1]]
    shared = [row for row in tables[next(iter(at))] if all(row in tables[name] for name in at)] if at else []
    together = [(moved, row) for row in shared
                if len(moved := tuple(name for name in at if at[name][1] != row)) > 1]
    return {_key(moved, row): _moved_to(tables, at, moved, row) for moved, row in alone + together}


def own_values(port: PortView, cameras: Sequence[Link]) -> Dict[str, Names]:
    """Each camera's mode value the root's own image runs, by camera node: the row the port runs it at, the
    port law's pick for a camera that declares none."""
    tables, at = _at(port, cameras)
    return {node: {MODE_PARAM: int(tables[name][row])} for name, (node, row) in at.items() if row in tables[name]}


def _at(port: PortView, cameras: Sequence[Link]) -> Tuple[Dict[str, Dict[str, int]], Dict[str, Tuple[str, str]]]:
    """Each camera link's mode row by link, and the camera node and the row the port runs it at, by link with
    a row of named modes."""
    tables = {link.name: _modes(link.camera) for link in cameras}
    return tables, {link.name: (link.camera.node, port.mode(link.name)) for link in cameras if tables[link.name]}


def _modes(camera: blocks.Peer) -> Dict[str, int]:
    """A camera's mode row: each mode's value by its name, {} for a camera with no named modes."""
    row = next((row for row in camera.description.rows if row.name == MODE_PARAM), None)
    labels = present(row).labels if row is not None else None
    return dict(zip(labels, row.values)) if labels else {}


def _moved_to(tables: Mapping[str, Mapping[str, int]], at: Mapping[str, Tuple[str, str]], moved: Sequence[str],
              row: str) -> Dict[str, Names]:
    """The mode values of the cameras of the links `moved` at `row`, by camera node."""
    return {at[name][0]: {MODE_PARAM: int(tables[name][row])} for name in moved}


def _key(links: Sequence[str], row: str) -> str:
    """A variant's key: the links it moves, joined by `+`, then its row."""
    return f"{'+'.join(sorted(links))}-{row}"


def link_row(key: str) -> Tuple[str, str]:
    """The variant `key` (`_key`) as the links it moves, joined by `+`, and the row it moves them
    to. The first `-` ends the links, so a row's name may hold one."""
    links, _dash, row = key.partition("-")
    return links, row


def row_lists(images: Iterable[Tuple[str, str]]) -> Dict[str, List[str]]:
    """The rows of `(links, row)` images by links (`row_key`), a single link
    before the links that move together."""
    out: Dict[str, List[str]] = {}
    for links, row in images:
        out.setdefault(str(links), []).append(str(row))
    return {links: sorted(out[links]) for links in sorted(out, key=lambda key: (key.count("+"), key))}
