# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The block of an owner of camera connectors, over the package that
states the owner: a host package or an NXS Module. Its description's laws
are the package's `OwnerFacts`.

A connector the package states (`OwnerPackage.connectors`) offers its
`name`, its `lanes`, its stream places `streams_max` and its own `rows`,
each a description's row, which stand in place of the connector's rows of
the same name. Where it offers `ports`, the connector and its members as
the package states them, those stand in place of a host's connector ports
(`connector_ports`), so a package states a member that is a bus
(`PortDirection.BUS`). The owner's runner runs the package's programs by
their entries, each its place in `program_names()`: `BEFORE_LINKS` before
the links and `AFTER_LINKS` after them. A package that states its own
description (`description()`, a host package's) has its connectors laid
over that description, and a package that states its own node as a first
declaration writes it (`fresh()`) answers the block's `fresh`."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from nxs import blocks
from nxs.camera import capture_file, connector
from nxs.camera.port import Way
from nxs.camera.port_laws import OwnerPackage
from nxs.compose import Plan, Program
from nxs.description import Description
from nxs.finding import Finding, InfeasibleConfig
from nxs.host.buses import connector_ports
from nxs.host.connectors import DRIVERS
from nxs.laws import Found
from nxs.records.parameters import fixed_row
from nxs.records.ports import Port, PortDirection, PortType
from nxs.roots import Composed, RootView, Solved, resources

#: The owner's programs of a root's up schedule before its links come up: its files, its buses and its boot
#: table, so the links come up on a booted port.
BEFORE_LINKS = ("setup",)
#: The owner's programs after its links come up, in order: the capture stack set for the port, then its frames
#: counted.
AFTER_LINKS = ("up", "status")


class OwnerBlock:
    """An owner's block: its connectors, its rows and its programs."""

    def __init__(self, package: OwnerPackage) -> None:
        self._package = package

    def describe(self) -> Description:
        """The owner's description: the package's identity, its connectors and their members, then its
        own ports, its rows, its pins and whether a device answers for it. A connector's stream places
        (`vc<k>`, `door<k>`, `part<k>`) are values the solver settles, so none is a port of it. A
        package that states its own description has the connectors laid over it instead: that
        description names the owner's ports and rows, a connector's port or row of one of those names
        stands in its place, and the description's other fields stand."""
        ports: list = []
        rows: Dict[str, Any] = {}
        for stated in self._package.connectors():
            _, offered = connector.describe_connector(stated.name, stated.lanes, stated.streams_max)
            ports += _ports_of(stated)
            rows.update({row.name: row for row in (*offered, *stated.rows)})
        rows.update({name: fixed_row(name, value) for name, value in self._package.rows().items()})
        stated_description = getattr(self._package, "description", None)
        if stated_description is not None:
            base = stated_description()
            return dataclasses.replace(base, ports=_over(base.ports, ports), rows=_over(base.rows, rows.values()),
                                       laws=self._package)
        return Description(self._package.identity(), ports=(*ports, *self._package.ports()),
                           rows=tuple(rows.values()), pins=tuple(self._package.pins()), live=self._package.live(),
                           laws=self._package, here=self.here)

    def options(self, view):
        """The rows a declaration may set on the owner: each as its description offers it, so none
        narrows here."""
        del view
        return {}

    def compose(self, solved: Solved) -> Optional[Plan]:
        """The owner's plan in the root `solved` reads, its program rows named by the package."""
        names = dict(enumerate(self._package.program_names()))
        return connector.plan(solved, _entries(names, BEFORE_LINKS), _entries(names, AFTER_LINKS), names)

    def name(self, port: str, view: RootView) -> Optional[str]:
        """The name of the root at the owner's port `port`, None where it owns no root there: the
        port's own on an owner that masters its NXS Pods and at a connector with nothing connected,
        else the node's at the port. A connector with a bus member (`PortDirection.BUS`) is a root
        only where that member is the source end of a connection in `view`'s graph, and takes the
        name of the node that member feeds, since a cable lands as its members' connections. A
        connector whose NXS Hub the kernel drives is the kernel's to bring up, so no root."""
        stated = next((s for s in self._package.connectors() if s.name == port), None)
        if stated is None or not _sourced(_ports_of(stated), view) or _kernel_driven(port, _ports_of(stated), view):
            return None
        buses = [p.name for p in _ports_of(stated) if p.direction == PortDirection.BUS and p.type != PortType.CONNECTOR]
        peers = (view.peer(view.root.owner, end) for end in (port, *buses))
        peer = None if self._package.masters() else next((p for p in peers if p is not None), None)
        return peer.node if peer is not None else port

    def runs(self, node_type: str) -> bool:
        """Whether the owner runs a node of `node_type` that feeds a block of its root, as the package
        states it (`runs`): such a node is a block of the root the owner runs (`roots.tree`). False for
        a package that states none."""
        stated = getattr(self._package, "runs", None)
        return bool(stated(node_type)) if stated is not None else False

    def ran(self, graph: Any, root: Any, found: Mapping[str, Any]) -> Dict[str, Tuple[str, str]]:
        """Each node of `graph` the owner runs (`runs`) that a line of its own feeds into a member of a
        connector of a block of `found` that the owner's cable at `root`'s port joins, with that block and
        its port: the owner drives its line of the cable with the node's pulse, so the node is a block of
        the root below the block it feeds (`roots.tree`)."""
        joined = {end for cable in graph.cables() if (root.owner, root.port) in cable for end in cable}
        return {low: (node, port) for (low, _out), (node, port) in ((e.source, e.target) for e in graph.edges
                                                                    if e.cable is None)
                if node in found and low not in found and (node, port.rpartition(".")[0]) in joined
                and self.runs(graph.nodes[low].type)}

    def here(self, node) -> bool:
        """Whether this machine is the owner node `node`."""
        del node
        return bool(self._package.claims())

    def loads_generation(self) -> bool:
        """Whether the owner loads images from the generation, as the package states it."""
        return bool(self._package.loads_generation())

    def masters_resources(self, composed: Composed) -> bool:
        """Whether the owner masters the resources of the root `composed`, as the package states it."""
        return bool(self._package.masters_resources(composed))

    def reads_port(self) -> bool:
        """True: the activation reads each root of the owner as the declaration's port of its name,
        its record, the consumers that hold its links and its links' loops."""
        return True

    def hold(self, composed: Composed) -> Any:
        """The package's hold of the bus of the root `composed`."""
        return self._package.hold(composed)

    def claim(self, composed: Composed, resource: str) -> Optional[str]:
        """The claim of the link whose resource `resource` the root `composed` holds, as its capture file names
        it (`capture_file.claim`): the name a pipeline that opens the link itself takes. None for a resource no
        capture file holds."""
        return capture_file.claim(composed.name, composed.resources[resources(composed)[resource]])

    def programs(self, composed: Composed, view=None) -> Mapping[str, Program]:
        """The package's programs for the root `composed`, by program row name, a root read back from a
        generation read through the generation's `view` where one is handed."""
        return self._package.programs(composed) if view is None else self._package.programs(composed, view)

    @property
    def family(self) -> str:
        """The family whose files law lays an owner's files, by its public module (`packages.families`): the
        view of a generation its programs take holds that family's files."""
        # Imported here: the family module imports this one as it registers.
        from nxs.camera import family

        return family.__name__

    def recorded(self, node: str, composed: Composed, view) -> Mapping[str, Any]:
        """What a generation records of the owner of the root `composed`: `rows`, the rows the root holds an
        image of beside the declared one, by the links each moves (`solve.link_row`), none for a root that
        holds no variant, and none for an owner no root reaches (`composed` None), as an NXS Module on its own
        bus is."""
        del node, view
        from nxs.camera.solve import link_row, row_lists

        if composed is None or not composed.variants:
            return {}

        return {"rows": row_lists(link_row(key) for key in composed.variants)}

    def fresh(self) -> Found:
        """The owner's node as a first declaration writes it: the package's own where it states one,
        else the description's name and type."""
        stated = getattr(self._package, "fresh", None)
        if stated is not None:
            return stated()
        described = self.describe()
        return Found(described.name, described.type)

    def booted(self, composed: Composed) -> Sequence[Finding]:
        """What this machine, as booted, lacks of the root `composed`, as the package finds it; ()
        where the boot holds the root. It opens no hold."""
        return self._package.booted(composed)

    def remarks(self, composed: Composed) -> List[str]:
        """The line of a gain connection of the root `composed` that nothing copies (`record.uncopied`): it names
        each camera of the two that sits behind no NXS Pod. The port runs all the same, each camera on its own
        exposure loop."""
        from nxs.host import record

        found = record.uncopied(composed)
        if found is None:
            return []
        leader, follower, bare = found

        return [f"{composed.name}: {follower} does not follow the gain of {leader}: {' and '.join(bare)} "
                f"{'have' if len(bare) > 1 else 'has'} no NXS Pod, so each camera runs its own auto exposure"]

    def outdated(self, composed: Composed, directory: Path) -> Optional[str]:
        """The fact where a capture file of the root `composed` under the generation directory `directory`
        names another frame library than the installed package lays (`OwnerFacts.frames`), as after the
        package was installed at another path; None where each names that library, and for a root with no
        capture file."""
        frames = self._package.frames()
        library = frames[0] if frames is not None else None
        named = next((one for one in capture_file.libraries(directory, composed.name) if one != library), None)
        if named is None:
            return None

        return (f"its capture file names the frame library {named}, and the installed {self._package.name} package "
                f"lays {library or 'none'}")

    def refuse(self, composed: Composed) -> None:
        """Refuse the root `composed` where its owner's capture rows take no frame of the modes its
        stream places run (`table.refuse_capture`), in the declaration's words: the owner's
        rows of the root's connector, each composed camera link whose camera states its laws at its
        place's mode and part (`_judged`), and the table its boot table carries (`boot_table`), a
        described place's stream first (`boot_table.refuse_described`), then the exposure loops the
        links' records leave running (`_refuse_loops`). An owner that states none of
        the rows has nothing to judge, unless its package names the rows it captures by
        (`capture_rows`): that owner is refused naming each it lacks, and its lines name its node.
        `blocks.Refused` at no place. An owner that states the table formats row boots the table, and
        its files law states the boot table's own refusal on that refusal's line, so the judge leaves
        it there."""
        from nxs.host import boot_table, table as tables

        view = composed.view
        rows = tables.HostRows.of(view)
        captured = tuple(getattr(self._package, "capture_rows", ()))
        if captured:
            _refuse_unstated(view, captured)
            rows = dataclasses.replace(rows, owner=view.root.owner)
        if rows == tables.HostRows(rows.connector, owner=rows.owner):
            return
        try:
            boot_table.refuse_described(rows, composed)
            judged = _judged(composed)
            tables.refuse_capture(rows, judged, lambda: boot_table.boot_table(view, composed).table)
            _refuse_loops(rows, composed)
        except InfeasibleConfig as exc:
            raise blocks.Refused(exc.reason, exc.alternatives) from exc
        except blocks.Refused:
            if rows.table_formats is None:
                raise

    def keeps_variant(self, base: Composed, variant: Composed) -> bool:
        """Whether the owner keeps the image of `variant`, a variant of the root `base`: the table of
        `base`'s boot table (`boot_table`) carries a row for the mode of every stream place
        `variant` runs (`_judged`), by the rule `up` refuses a row with (`table.carries`).
        A variant of another bit depth or Bayer phase than the table's boots on no row. The table
        is built only where a place is judged."""
        from nxs.host import boot_table, table as tables

        judged = _judged(variant)
        if not judged:
            return True
        table = boot_table.boot_table(base.view, base).table

        return all(tables.carries(table, link.facts, link.mode) for link in judged)


def _judged(composed: Composed) -> list:
    """Each stream place of the root `composed` that runs a mode on a composed camera link whose
    camera states its laws, as the host's rows judge it (`table.Judged`): its link, its
    camera's facts, its mode, its part and the camera's mode row."""
    from nxs.camera.port import PortView
    from nxs.host import boot_table, table as tables
    from nxs.records.fields import PARTS

    port, parts = PortView.of(composed.view), {code: name for name, code in PARTS.items()}
    cameras = {link.name: link for link in port.links if link.camera is not None and not link.left_out}

    return [tables.Judged(place.link, stated.facts(), place.mode, parts.get(place.part, ""),
                                 f"nodes.{cameras[place.link].camera.node}.parameters.mode")
            for place in boot_table.places(composed) if place.link in cameras and place.mode
            and (stated := port.camera_laws(place.link)) is not None]


def _refuse_loops(rows: Any, composed: Composed) -> None:
    """Refuse the camera links behind the root `composed`'s NXS Hub where the records compose writes for
    them leave more auto-exposure loops running than the owner's rows `rows` run at once
    (`table.refuse_loops`): each link a declared gain does not lock or hold and no gain connection makes a
    follower, on a port the host owns (`record.loops`). Its ways out are those of `_ways` that compose
    (`port.composing`). A root with no NXS Hub runs one camera."""
    from nxs.camera.port import PortView, composing
    from nxs.host import record, table as tables

    port = PortView.of(composed.view)
    if port.nxs_hub is None or rows.exposure_loops is None:
        return
    placed = record.places(composed)
    running = [placed[index].link for index in
               record.loops(composed, {index: (place.camera, place.compatible) for index, place in placed.items()})]
    if len(running) > rows.exposure_loops:
        tables.refuse_loops(rows, running, composing(composed.view, _ways(port.nxs_hub.node, running[0])))


def _ways(nxs_hub: str, first: str) -> List[Way]:
    """The ways out of a refusal of the exposure loops on the port of the NXS Hub `nxs_hub`, each with the
    lines it takes: its frame sync, its declared gain, alone under a frame sync and beside its exposure in
    free run, and the first link that runs a loop, `first`, alone, in free run where the port is synced,
    since frame sync runs a pair."""
    from nxs.camera import laws

    at = f"nodes.{nxs_hub}.parameters"

    return [f"{at}.{laws.SYNC_ROW}: fsync",
            [f"{at}.gain, which locks both cameras", f"{at}.gain and {at}.exposure, which lock both cameras"],
            [f"link {first} alone", f"link {first} alone, with {at}.{laws.SYNC_ROW}: free"]]


def _refuse_unstated(view: RootView, suffixes: Sequence[str]) -> None:
    """Refuse the root `view` reads where its owner's description lacks a row `<port>_<suffix>` of
    `suffixes`, the rows a mode at the root's port is judged by, naming each it lacks."""
    owner, port = view.node(view.root.owner), view.root.port
    stated = {row.name for row in owner.description.rows}
    missing = [f"{port}_{suffix}" for suffix in suffixes if f"{port}_{suffix}" not in stated]
    if not missing:
        return
    named = missing[0] if len(missing) == 1 else f"{', '.join(missing[:-1])} or {missing[-1]}"
    where = f"nodes.{view.root.owner}"
    raise blocks.Refused(f"{where}: states no {named}, the capture rows a mode on {port} is judged by",
                         [f"nxs describe {owner.type}"], where=where)


def _over(base: Sequence[Any], over: Iterable[Any]) -> tuple:
    """`base` with each item of `over` in place of the item of its name, in `base`'s order."""
    by_name = {item.name: item for item in over}
    return tuple(by_name.get(item.name, item) for item in base)


def _ports_of(stated: Any) -> Tuple[Port, ...]:
    """The ports of the stated connector `stated`: those it offers as `ports`, else a host's."""
    return tuple(getattr(stated, "ports", ())) or connector_ports(stated.name)


def _sourced(ports: Sequence[Port], view: RootView) -> bool:
    """Whether each bus member of a connector of `ports` on the root's owner is the source end of a
    connection in `view`'s graph. A connector with no bus member is a root as it always was."""
    buses = [(view.root.owner, p.name) for p in ports if p.direction == PortDirection.BUS
             and p.type != PortType.CONNECTOR]
    return all(any(edge.source == end for edge in view.graph.edges) for end in buses)


def _kernel_driven(port: str, ports: Sequence[Port], view: RootView) -> bool:
    """Whether the kernel drives the peer at the owner's connector `port` of `ports`: the owner's
    `<port>_driver` row, which states who drives the NXS Hub the connector takes, names the kernel
    (`DRIVERS`). A connector with nothing connected at it or at a member takes no NXS Hub."""
    owner = view.root.owner
    if all(view.peer(owner, member.name) is None for member in ports):
        return False
    driver = view.node(owner).values.get(f"{port}_driver")
    return driver is not None and DRIVERS[driver] == "kernel"


def _entries(names: Mapping[int, str], roles) -> tuple:
    """The entries of `names` whose program is one of `roles`, in the order `roles` names them."""
    return tuple(entry for role in roles for entry, name in names.items() if name == role)
