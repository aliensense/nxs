# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What a host program reads at run time of one port: its connector, the owner's staging under the names of
the composed rows, what the solve settled there, its streams, each stream's modes, the declared names, the
lanes its overlay is written for, its capture table with the sensors it pools, whether a camera's own
lanes reach it, each stream's head mode table and a passive node's rows, the mode and camera each stream
place runs, and whether the host owns the port: masters the bus of the NXS Hub its connector takes.

One reading gives it, a port entry in the shape of a host-files row's (`from_inputs`). A live root, whose
view stands, gives its entry through its boot table (`entry`). A root read back from a generation gives the
entry the camera family's files law laid at `host/<root>.json` (`ENTRY_FILE`), read through the
generation's view."""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Mapping

if TYPE_CHECKING:
    from nxs.host.table import CaptureMode, PoolSensor
    from nxs.host.connectors import Connector
    from nxs.host.package import HostPackage
    from nxs.host.streams import Stream

#: The member of a connector a root's camera chain enters through, `<connector>.<member>`.
CSI = "csi"
#: What the solve settles per stream place k at the connector's member, staged as `<connector>.<name><k>`:
#: the place's virtual channel, the door that serves its camera, the part on its head, the address the
#: place's node answers at and its link's rate in mfps.
PLACE_INPUTS = ("vc", "door", "part", "address", "rate_mfps")
#: The connector's staged rows by the settled attribute each takes, `<connector>_<row>`.
CONNECTION_ROWS = {"lanes": "lanes", "rate": "rate_mbps"}
#: The generation's file a root's port entry lies at, by the root's name.
ENTRY_FILE = "host/{root}.json"
#: A stream's phase where its mode has no colour filter, as a camera map's mode table codes it.
NO_PHASE = 0xFF
#: The keys of a stream place in the entry's connector `streams`: a host-files row's, then the camera's
#: compatible and its node, which a row recorded before them lacks.
STREAM_KEYS = ("index", "vc", "door", "part", "link", "mode", "width", "height", "bit_depth", "phase",
               "compatible", "camera")
#: The camera's row of the test pattern a set starts.
PATTERN_ROW = "test_pattern"
#: The entry's key that says the host does not own the port, absent where it does.
OWNED = "owned"
#: A generation's file that is a root's port entry (`ENTRY_FILE`).
_ENTRY = re.compile(r"host/[^/]+\.json")


@dataclasses.dataclass(frozen=True)
class HostSolved:
    """One port of a host, solved."""

    port: Any
    connector: Connector
    staged: Mapping[str, int]
    settled: Mapping[str, int]
    streams: tuple[Stream, ...]
    modes: Mapping[int, tuple[CaptureMode, ...]]
    declared: tuple[str, ...] | None
    #: The lanes the port's overlay is written for: the declared ones, which a port that carries no stream
    #: stages as 0.
    lanes: int = 0
    #: The port's capture table, which a port that carries no stream holds too.
    table: tuple[CaptureMode, ...] = ()
    #: The sensors the port's capture table pools, each with its bus identity and its kernel controls.
    pool: tuple[PoolSensor, ...] = ()
    #: Whether a camera's own lanes reach the connector, with no NXS Hub between.
    direct: bool = False
    #: The compiled mode table of the camera on each stream place's head, by the place.
    heads: Mapping[int, bytes] = dataclasses.field(default_factory=dict)
    #: The rows a passive node offers as its controls, by the stream place.
    controls: Mapping[int, tuple[tuple[int, ...], ...]] = dataclasses.field(default_factory=dict)
    #: The link each stream place carries, by the place.
    links: Mapping[int, str] = dataclasses.field(default_factory=dict)
    #: What each stream place runs, by the place: its link, the mode it settled with that mode's width,
    #: height, bit depth and phase, the camera's compatible and the camera's node (`STREAM_KEYS`).
    placed: Mapping[int, Mapping[str, Any]] = dataclasses.field(default_factory=dict)
    #: The root's graph image, which each record names; none for a row read from its inputs.
    graph: bytes = b""
    #: The image the camera block runs on each passive node's head, by the stream place, where the frame
    #: library runs it: a bare head's.
    images: Mapping[int, bytes] = dataclasses.field(default_factory=dict)
    #: What the root hands each stream place's record, by the place: its frame sync's `timing`, a synced
    #: pair's `lock` and `gain_db`, and the gain and exposure a free run's declaration holds (`held`)
    #: (`record.paced`); none for a row read from its inputs.
    paced: Mapping[int, Mapping[str, Any]] = dataclasses.field(default_factory=dict)
    #: The test pattern each stream place's camera runs, by the place (`patterns`); none for a row read from
    #: its inputs.
    patterns: Mapping[int, str] = dataclasses.field(default_factory=dict)
    #: Whether the host owns the port: False where another node, an NXS Module, masters the bus of the
    #: NXS Hub its connector takes (`settled.OWNED`), so every stream takes the passive node.
    owned: bool = True
    #: The generation's other declared ports on the host, each read from its port entry, whose boot files lie
    #: in the one boot entry beside this port's (`roles.boot_change`); none with no generation's view.
    beside: tuple[HostSolved, ...] = ()

    @classmethod
    def of(cls, composed, port: str, package: HostPackage, view=None) -> HostSolved:
        """The port `port` of `package` as the root `composed` holds it: its entry where its view stands, else
        the one the generation's `view` holds of it, with the generation's declared ports (`declared_ports`)
        and the other ones read from their entries, the root's graph image, each passive node's head image,
        what its frame sync hands each record (`record.paced`) and each camera's test pattern (`patterns`).
        Refused, naming `nxs compose`, where neither stands."""
        from nxs.host import record

        solved = cls.from_inputs(package, port, {"ports": [_entry_of(composed, view)]})
        others = {other: entry for other, entry in _laid(view).items() if other != port}
        solved = dataclasses.replace(solved, graph=bytes(composed.image), images=_images(composed, solved, package),
                                     declared=declared_ports(view, port), beside=tuple(
                                         cls.from_inputs(package, other, {"ports": [entry]})
                                         for other, entry in sorted(others.items())))

        return dataclasses.replace(solved, paced=record.paced(composed, solved), patterns=patterns(composed, solved))

    @classmethod
    def from_inputs(cls, package: HostPackage, port: str, inputs: Mapping[str, Any]) -> HostSolved:
        """The port `port` of `package` from a host-files row's `inputs`: the staging, the connector's settled
        values, the port's capture table with its lanes, its pool and its directness, and each stream's head
        mode table and passive rows, as the row recorded them."""
        from nxs.host.package import HostPackageError

        entry = next((p for p in inputs.get("ports", ()) if p.get("port") == port), None)
        if entry is None:
            raise HostPackageError(f"the row {inputs.get('row')} records no port {port}")
        boot = entry["boot"]
        rows = tuple(_mode(row) for row in boot["table"])
        settled = {name: value for name, value in entry["connector"].items() if _number(value)}
        solved = cls._solved(package, port, entry["staged"], settled, rows, None, bool(entry.get(OWNED, True)))
        nodes = entry.get("nodes", ())
        return dataclasses.replace(solved, lanes=int(boot["connector"]["lanes"]),
                                   pool=tuple(_pooled(sensor) for sensor in boot["pool"]), direct=bool(boot["direct"]),
                                   heads={n["index"]: bytes.fromhex(n["modes"]) for n in nodes if n["modes"]},
                                   controls={n["index"]: tuple(map(tuple, n["rows"])) for n in nodes if n["rows"]},
                                   links={n["index"]: n["link"] for n in nodes if n.get("link")},
                                   placed={s["index"]: s for s in entry["connector"].get("streams", ())})

    def rate(self, place: int) -> int:
        """The rate in mfps the root settled for the link at stream place `place`, 0 for its mode's own."""
        return int(self.staged.get(f"{self.port}.rate_mfps{place}", 0))

    def mode(self, place: int) -> tuple[int, CaptureMode] | None:
        """The row of the port's capture table the stream at place `place` runs, with its index: the row of
        the place's camera at its settled mode's size and depth. None where the table carries no such row,
        or the entry states no camera for the place."""
        from nxs.host.table import table_index

        stated = self.placed.get(place, {})
        index = table_index(self.table, stated.get("compatible", ""), stated.get("width", 0), stated.get("height", 0),
                            stated.get("bit_depth", 0))

        return None if index is None else (index, self.table[index])

    def moded(self, streams: Iterable[Stream]) -> dict[str, tuple[Stream, CaptureMode]]:
        """Each of `streams` a camera link rides, by the link, with its mode's row of the port's capture table
        (`mode`); a stream that carries no link is left out. A RuntimeError names a link that runs no mode or
        a mode the table carries no row for."""
        moded = {}
        for stream in streams:
            name, placed = self.links.get(stream.index), self.placed.get(stream.index, {})
            if name is None:
                continue
            if not placed.get("mode"):
                raise RuntimeError(f"link {name} runs no mode")
            found = self.mode(stream.index)
            if found is None:
                raise RuntimeError(f"link {name}: the port's mode table carries no row for {placed['mode']}")
            moded[name] = (stream, found[1])

        return moded

    def camera(self, place: int) -> str | None:
        """The node of the camera at stream place `place`, None where the entry states none."""
        return self.placed.get(place, {}).get("camera") or None

    def rates(self) -> dict[str, int]:
        """The rate in mfps of each stream's link, by the link's name (`rate`), as the delivery check takes it."""
        return {self.links[stream.index]: self.rate(stream.index) for stream in self.streams
                if stream.index in self.links}

    @classmethod
    def _solved(cls, package: HostPackage, port: str, staged: Mapping[str, int], settled: Mapping[str, int],
                rows: tuple[CaptureMode, ...], declared: tuple[str, ...] | None, owned: bool) -> HostSolved:
        """The port solved: its connector by name, its streams from the staging on a port the host owns or not
        (`owned`), each stream given the port's capture table `rows`."""
        from nxs.host.package import HostPackageError
        from nxs.host.streams import streams

        connector = next((c for c in package.connectors() if c.name == port), None)
        if connector is None:
            raise HostPackageError(f"{package.directory}: the {package.name} host has no connector {port}")
        placed = streams(staged, connector, owned)
        return cls(port=port, connector=connector, staged=staged, settled=settled, streams=placed,
                   modes={stream.index: rows for stream in placed}, declared=declared, table=rows, owned=owned)


def entry(composed) -> dict:
    """The port entry of the live root `composed`, as JSON holds it: the port, the owner's staging under the
    rows' names, the connection the solve settled, each stream's node and the boot table
    (`boot_table.boot_table`), and `owned` false where the host does not own the port (`settled.OWNED`). A
    direct port's connection runs at its camera's lanes and no rate, as its boot table's connector reads
    them."""
    from nxs.camera import settled
    from nxs.host import boot_table
    from nxs.host.boot_records import NO_STREAM, UNCARRIED, nodes

    port = composed.view.root.port
    table = boot_table.boot_table(composed.view, composed)
    found = _settled(composed, port)
    placed = boot_table.places(composed)
    lanes, rate = table.connector.lanes, int(found.get(CONNECTION_ROWS["rate"], 0))
    connection = {"name": port, "bus": table.connector.bus, "lanes": lanes, "rate_mbps": rate,
                  **{name: getattr(table.connector, name) for name in UNCARRIED},
                  "streams": [_stream(place, found) for place in placed if place.vc not in (None, NO_STREAM)]}
    staged = {f"{port}_lanes": lanes, f"{port}_rate": rate, **_places(found, port), **_pinned(composed, port)}
    owned = bool(composed.facts.get(settled.OWNED, 1))
    found = {"port": port, "staged": staged, "connector": connection, "nodes": nodes(placed, owned), "boot": table,
             **({} if owned else {OWNED: False})}

    return json.loads(json.dumps(found, default=_plain))


def declared_ports(view, port: str) -> tuple[str, ...] | None:
    """The ports the generation's `view` lays a port entry of (`ENTRY_FILE`) with `port`, by name: the ports its
    declaration declares on the host. None for no view, which declares every port the boot entry names."""
    return None if view is None else tuple(sorted({*_laid(view), port}))


def _laid(view) -> dict[str, Mapping[str, Any]]:
    """Each port entry the generation's `view` lays (`ENTRY_FILE`), by its port; none for no view."""
    entries = [json.loads(Path(path).read_text()) for name, path in (view.files.items() if view is not None else ())
               if _ENTRY.fullmatch(name)]

    return {entry["port"]: entry for entry in entries}


def patterns(composed, solved: HostSolved) -> dict[int, str]:
    """The test pattern each stream place's camera runs, by the place: the camera's row `PATTERN_ROW` as the
    root's view holds it. None for a place whose camera holds no value there, and none for a root read back
    from a generation, whose view does not stand."""
    if composed.view is None:
        return {}
    held = {place: composed.view.node(camera).values.get(PATTERN_ROW)
            for place in solved.links if (camera := solved.camera(place))}

    return {place: str(value) for place, value in held.items() if value is not None}


def _entry_of(composed, view) -> Mapping[str, Any]:
    """The port entry of the root `composed`: its own where its view stands, else the generation's file of it.
    Where the generation's `view` lays that file, the entry boots the file's table: the table the machine boots,
    which a run moves a link inside and never changes. A compose of a row beside the declared one can top its
    table's rates otherwise (`boot_table._paired`)."""
    from nxs.host.package import HostPackageError

    laid = view.files.get(ENTRY_FILE.format(root=composed.name)) if view is not None else None
    if composed.view is not None:
        found = entry(composed)
        return found if laid is None else {**found, "boot": json.loads(Path(laid).read_text())["boot"]}
    if laid is None:
        raise HostPackageError(f"{composed.name}: the generation holds no port entry of the root, so nxs compose "
                               f"lays it again")

    return json.loads(Path(laid).read_text())


def _images(composed, solved: HostSolved, package: HostPackage) -> dict[int, bytes]:
    """The image the camera block of each passive stream place runs, by the place, where the root lays it and
    the package's frame library runs a passive node's head (`frames.head_image`); none elsewhere, and none on
    a port the host does not own, whose cameras it runs no program on."""
    from nxs.host.streams import Form

    out = {}
    if not package.head_image() or not solved.owned:
        return out
    for stream in solved.streams:
        key = composed.images.get(solved.camera(stream.index) or "")
        if stream.form == Form.PASSIVE and key in composed.files:
            out[stream.index] = bytes(composed.files[key])
    return out


def _settled(composed, port: str) -> Mapping[str, Any]:
    """What the solve settled at the owner's member `<port>.csi` of the root `composed`."""
    owner = next(node for node, (above, _member) in composed.tree.items() if above is None)
    return composed.attributes.get(owner, {}).get(f"{port}.{CSI}", {})


def _stream(place, found: Mapping[str, Any]) -> dict:
    """The stream at the place `place` (`boot_records.Place`) in the entry's shape (`STREAM_KEYS`): the
    format its settled mode names, its phase as a camera map's mode table codes it, and the door the root
    staged for it."""
    from nxs.records.fields import PIXEL_PHASES

    form = next((f for f in place.formats if f.get("name") == place.mode), {})
    phase = PIXEL_PHASES.index(form["phase"]) if form.get("phase") in PIXEL_PHASES else NO_PHASE
    return {"index": place.index, "vc": int(place.vc), "door": int(found.get(f"door{place.index}", 0)),
            "part": place.part, "link": place.link, "mode": place.mode, "width": int(form.get("width", 0)),
            "height": int(form.get("height", 0)), "bit_depth": int(form.get("bits", 0)), "phase": phase,
            "compatible": place.compatible, "camera": place.camera}


def _places(found: Mapping[str, Any], port: str) -> dict:
    """The owner's staging of each stream place of `port`, under the rows' names."""
    staged = {}
    k = 0
    while f"vc{k}" in found:
        staged.update({f"{port}.{name}{k}": int(found[f"{name}{k}"]) for name in PLACE_INPUTS if f"{name}{k}" in found})
        k += 1

    return staged


def _pinned(composed, port: str) -> dict:
    """The capture node the declaration pins on each frames output of `port`, under the row's name
    (`capture_node.row_name`); none where it pins none."""
    from nxs.host.capture_node import NODE

    owner = next(node for node, (above, _member) in composed.tree.items() if above is None)
    values = composed.view.node(owner).values

    return {name: int(value) for name, value in values.items()
            if name.startswith(f"{port}_") and name.endswith(f"_{NODE}")}


def _plain(value: Any) -> Any:
    """`value` as JSON holds it: a record as its fields, bytes as hex."""
    if dataclasses.is_dataclass(value):
        return dataclasses.asdict(value)
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex()
    raise TypeError(f"{type(value).__name__} is no plain value")


def _number(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _pooled(sensor: Mapping[str, Any]) -> PoolSensor:
    """A pooled sensor as the host-files table records it."""
    from nxs.host.table import PoolSensor

    return PoolSensor(**dict(sensor, controls=tuple((name, tuple(row)) for name, row in sensor["controls"])))


def _mode(row: Mapping[str, Any]) -> CaptureMode:
    """A capture table's row as the host-files table records it."""
    from nxs.host.table import CaptureMode

    return CaptureMode(**row)
