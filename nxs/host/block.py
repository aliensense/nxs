# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The host's block over its package, and the one line a host package's `__init__.py` calls
(`BLOCK = host_block(__file__)`). It is an owner's block: it overrides what a host states otherwise, its
description, its claim, its plan's entries, its files and its programs, and states the facts every host
shares. The members that run after compose, `hold`, `programs` and `booted`, take the root's `Composed`, and
a root read back from a generation takes the generation's view beside it.

The camera family's files law asks the block for the files it lays of a root: the port's entry at
`host/<root>.json`, which a root read back reads (`HostSolved.of`), and, where the package names no loader,
its boot files under `host/<root>/`."""

from __future__ import annotations

import dataclasses
import fnmatch
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Mapping, Optional, Sequence

from nxs import _libnxs, blocks, owner
from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.camera import connector, encodings, frames_offer, settled
from nxs.camera.frames_offer import FRAMES
from nxs.camera.owner_block import OwnerBlock
from nxs.description import Description, PortDirection, PortType
from nxs.description_connectors import csi_input
from nxs.personality.description_pod import SERIAL
from nxs.host import capture_node, roles
from nxs.host import page as host_page
from nxs.host.buses import connector_ports
from nxs.host.connectors import rows_of
from nxs.host.package import HostPackage
from nxs.host import solved as host_solved
from nxs.host.solved import HostSolved
from nxs.laws import Found, Laid
from nxs.personality.buses import bus_port
from nxs.records.identity import IdentityHead
from nxs.records.parameters import Parameter, fixed_row, named_row
from nxs.records.ports import Port
from nxs.records.present import RowPresentation

if TYPE_CHECKING:
    from nxs.blocks import Report
    from nxs.compose import Plan, Program
    from nxs.finding import Finding
    from nxs.roots import Composed
    from nxs.suite.options import Option

#: The node a first declaration names the host by.
HOST_NODE = "host"
#: The suffix of a connector's row that names who drives the NXS Hub behind it.
DRIVER = "driver"
#: The directory of the generation a host lays a root's files under.
HOST_FILES = "host"
#: The suffix of each frames output's row of encodings.
ENCODING = "encoding"
#: The camera links a connector's stream places carry, by place: an NXS Hub's link names.
LINKS = "ABCDEFGH"
#: The member of a package's programs that says its locked capture session holds the record's values
#: (`HostBlock.holds_record`).
LOCK_HOLDS_RECORD = "LOCK_HOLDS_RECORD"
#: The member of a package's programs that says its frame library runs no exposure loop (`HostBlock.runs_loop`).
NO_EXPOSURE_LOOP = "NO_EXPOSURE_LOOP"


class HostBlock(OwnerBlock):
    """A host's block: its description, its options, its plan, its claim, its hold, its programs and its
    report."""

    def __init__(self, package: HostPackage, module: ModuleType | None):
        super().__init__(package)
        self._module = module

    @property
    def fallback(self) -> bool:
        """Whether the host claims any machine no other host claims."""
        return self._package.fallback

    def describe(self) -> Description:
        """The host's description: per connector its ports, its frames outputs (`frames_outputs`) where the
        package names a frame library, and its rows, then the host rows, the bus ports, the pin `serial`, and
        the package as its laws. Each frames output states the encodings the frame library makes in its row
        `<output>_encoding`, named by the description's attribute rule, and where the library opens a link's
        capture node from its record, the node a declaration pins in its row `<output>_node`."""
        package = self._package
        stated = package.connectors()
        encodings = package.encodings()
        outputs = {found.name: frames_outputs(found) if encodings else () for found in stated}
        described = Description(IdentityHead(compatible=package.name, product=package.product()), ports=tuple(
            port for found in stated for port in (*connector_ports(found.name), *outputs[found.name])),
                                pins=(SERIAL,), buses=_BusPorts(package.spec.buses or ()), laws=package,
                                here=self.here)
        rows = (*(row for found in stated for row in (*rows_of(found), *(
            row for port in outputs[found.name] for row in self._output_rows(described, port.name, encodings)))),
                *(fixed_row(name, value) for name, value in package.rows().items()))

        return dataclasses.replace(described, rows=rows)

    def options(self, view) -> Mapping[str, Option]:
        """The rows a declaration may set on the host at its place in the graph, by row name: a connector's
        `<connector>_driver` names who drives the NXS Hub behind it, so a connector no NXS Hub's CSI output
        feeds takes none (`csi_input`). Every other row is as the description offers it."""
        from nxs.suite.options import Option

        out = {}
        for row in view.description.rows:
            connector_name, _, attribute = row.name.rpartition("_")
            stream = csi_input(view.description, connector_name)
            if stream is None or attribute != DRIVER:
                continue
            if not _streams(view.peer_view(stream)):
                out[row.name] = Option(applicable=False,
                                       finding=f"no NXS Hub feeds {connector_name}, so nothing there is driven")
        return out

    def compose(self, solved) -> Plan | None:
        """The connector's plan for the root `solved` reads, its entries the package's programs on the root
        in the package's order: `setup` before the links, `up` after them, once for each camera link behind an
        NXS Hub and then for the port (`roles.up`). It offers each frames output of the root's connector to its
        consumers from the package's facts (`frames_offer.offers`)."""
        names = dict(enumerate(name for name in self._package.program_names() if name in roles.ON_ROOT))
        entry = {name: (index,) for index, name in names.items()}
        up = entry.get("up", ())
        plan = connector.plan(solved, entry.get("setup", ()), up, names, per_link=up)

        return dataclasses.replace(plan, offers=frames_offer.offers(solved, self._package))

    def here(self, node) -> bool:
        """Whether this machine is the host node `node`: the package's claim, then the node's serial pin."""
        pinned = node.pins.get(SERIAL)
        return self._package.claims() and (pinned is None or pinned == self._package.serial())

    def facts(self) -> Mapping[str, Any]:
        """The root facts this machine holds, which the compose action states where the host is here: the
        elements of the package's encoder rows its GStreamer holds (`encodings.ELEMENTS`), none for no row."""
        rows = self._package.encoders()
        return {encodings.ELEMENTS: list(encodings.held(rows))} if rows else {}

    def programs(self, composed: Composed, view=None) -> Mapping[str, Program]:
        """The host's programs for the root `composed`, by program row name, its port read through the
        generation's `view` where the root holds none."""
        solved = HostSolved.of(composed, composed.name, self._package, view)
        return roles.programs(self._package, solved, self._module)

    def files(self, view, composed: Composed) -> Laid:
        """What the host lays of the root `composed` read through its `view`: the port's entry, and where the
        package names no loader its boot files. Where the root's boot table is refused, no file and the
        refusal's line; none where its table carries no row, which the activation names again."""
        try:
            found = host_solved.entry(dataclasses.replace(composed, view=view))
        except blocks.Refused as exc:
            return Laid(refused=(str(exc),))
        except SystemExit:
            return Laid()
        laid = {host_solved.ENTRY_FILE.format(root=composed.name): json.dumps(found, sort_keys=True).encode()}
        if self._package.loader() is None:
            solved = HostSolved.from_inputs(self._package, found["port"], {"ports": [found]})
            laid.update({f"{HOST_FILES}/{composed.name}/{name}": data
                         for name, data in self._package.files(solved).items()})

        return Laid(files=laid)

    @property
    def install(self) -> Optional[Program]:
        """The host's `install` program where its package lists the role and claims this machine, None where
        not: `roles.install_program`, which `nxs host run install` runs too. Its lines go to the run's `log`,
        its system package from the run's option `source`. A host package of another machine, installed beside
        this one's, lays nothing here."""
        if roles.INSTALL not in self._package.program_names() or not self._package.claims():
            return None
        body = roles.install_program(self._package)

        return lambda run: body(run, self._package, run.log, run.options.get(owner.SOURCE))

    def loads_generation(self) -> bool:
        """A host loads each root's images, its variants among them, from the generation."""
        return True

    def masters_resources(self, composed: Composed) -> bool:
        """Whether the host masters the resources of the root `composed`, as the solve settled it
        (`settled.OWNED`): False where another node masters the bus of the NXS Hub its connector takes."""
        return bool(composed.facts.get(settled.OWNED, 1))

    def hold(self, composed: Composed) -> Any:
        """The camera bus of the root `composed`'s port, open (`HostPackage.hold`); where the host does not master
        the root's resources (`masters_resources`), a bus that reaches no device: the module of a device that
        describes the connector's streams drives that bus, and the host opens none of it."""
        if not self.masters_resources(composed):
            return _libnxs.Bus.scripted(None, None)

        return super().hold(composed)

    def holds_record(self) -> bool:
        """Whether the host's capture session, its loop locked, holds the exposure window and the gain its link's
        capture record states, 0 dB where it states none: the package's programs state `LOCK_HOLDS_RECORD`. A
        hold of the loop then writes the values in effect into the record."""
        return bool(getattr(self._module, LOCK_HOLDS_RECORD, False))

    def runs_loop(self) -> bool:
        """Whether the host's frame library runs an image processor's exposure loop on the links its records
        leave free: True unless the package's programs state `NO_EXPOSURE_LOOP`."""
        return not getattr(self._module, NO_EXPOSURE_LOOP, False)

    def write_again(self, composed: Composed, link: str, live: Optional[Composed] = None) -> Optional[Path]:
        """The capture record of the link `link` of the root `composed`'s port written again with what a set
        holds now (`record.again`), from the image the port runs: `live`, the root of the image a set brought
        the port up on (`Holder.live`), else the root as the current generation holds it. Its path, None where
        no record stands."""
        from nxs.host import record

        solved = HostSolved.of(live, live.name, self._package) if live is not None else self._now(composed)

        return record.again(self._package, solved, link)

    def fresh(self) -> Found:
        """The host as a first declaration writes it: the node `host` of the host's type."""
        return Found(HOST_NODE, self._package.name)

    def booted(self, composed, view=None) -> Sequence[Finding]:
        """What this machine, as booted, lacks of the root `composed`: a finding at the host node's lanes row
        for each file the loader wants that the running boot did not take (`boot.took`), one the installed
        file differs from naming the command that installs it (`_installs`). The files wanted are those of
        the root as the current generation holds it (`_generation`), so the check reads what compose wrote and
        no device. None with no loader, and for a port that boots no file (`roles.boot_change`)."""
        from nxs.finding import Finding

        if self._package.loader() is None:
            return ()
        composed, view = self._generation(composed, view)
        solved = HostSolved.of(composed, composed.name, self._package, view)
        change = roles.boot_change(self._package, solved)
        if change is None:
            return ()
        where = f"nodes.{_owner(composed)}.parameters.{solved.port}{settled.LANES_ROW}"

        return tuple(Finding(where, _lacked(path, change), _installs(path, change)) for path in change.wanted
                     if roles.took(self._package, change, path) is False)

    def report(self, seen) -> Report:
        """The port of the root `seen` was read in, as its generation's entry (`host/<root>.json`) holds it,
        booted on this machine: its bus, the lanes and modes the loader's state reads for it, and the capture
        numbering and the tuning of the package's own `report(package, solved, seen)`, as fields and as the
        port's lines (`port_lines`). Nothing where the generation holds no entry of the root."""
        from nxs.blocks import Report

        laid = seen.file(host_solved.ENTRY_FILE.format(root=seen.root), None) if seen.root else None
        if laid is None:
            return Report()
        entry = json.loads(laid)
        solved = HostSolved.from_inputs(self._package, entry["port"], {"ports": [entry]})
        loader = self._package.loader()
        booted = ((loader.state() if loader is not None else {}).get("ports") or {}).get(solved.port, {})
        own = getattr(self._module, "report", None)
        found = dict(own(self._package, solved, seen)) if own is not None else {}
        modes = list(booted.get("modes") or ())
        fields = {"bus": solved.connector.bus, "booted_lanes": booted.get("lanes"), "booted_modes": len(modes),
                  "sensors_in_table": sorted({c for m in modes for c in m["pool"]}),
                  "capture_ids": dict(found.get("capture_ids") or {}), "tuning": found.get("tuning"), "modes": modes}

        return Report(lines=tuple(port_lines(solved.port, fields)), fields=fields)

    def page(self) -> tuple[list[tuple[str, str]], dict]:
        """The host page `nxs describe host` prints of this machine, its rows and its document
        (`nxs.host.page`), the boot entry as the package's loader reads it."""
        loader, nodes = self._package.loader(), host_page.nodes_of(self._package)

        return host_page.rows(self._package, nodes, loader), host_page.document(self._package, nodes, loader)

    def _output_rows(self, described: Description, output: str, encodings: Sequence[str]) -> tuple[Parameter, ...]:
        """The rows of the frames output `output`: its encodings, then its capture node where the package's
        frame library opens one from the record."""
        prefix = described.attribute_prefix(output)
        node = (_node_row(f"{prefix}{capture_node.NODE}"),) if self._package.opens_capture_node() else ()

        return (named_row(f"{prefix}{ENCODING}", encodings), *node)


    def _now(self, composed) -> HostSolved:
        """The port of the root `composed` as the current generation holds it (`_generation`)."""
        current, view = self._generation(composed, None)

        return HostSolved.of(current, current.name, self._package, view)

    def _generation(self, composed, view) -> tuple:
        """The root `composed` as the current generation holds it, with that generation's view of the host, where
        no view is handed in and the generation lays a port entry of a root of that name: its settled facts, a
        described device's rows among them, are the ones compose wrote the boot files from. Else `composed`
        and `view` as handed."""
        from nxs import generations

        current = generations.current() if view is None else None
        if current is None or composed.name not in current.roots():
            return composed, view
        held = generations.View.of(current, _owner(composed), self.family)
        if host_solved.ENTRY_FILE.format(root=composed.name) not in held.files:
            return composed, view

        return current.root(composed.name), held


class _BusPorts:
    """The bus ports a host's machine offers by their devices' names, where a name matches one of its package's
    `buses` patterns, and the forms of those ports (`bus_port.forms`) of a type a pattern offers, which the
    host's `describe` document lists."""

    def __init__(self, patterns: Sequence[str]) -> None:
        self._patterns = tuple(patterns)
        # A pattern offers the type of the port its first device would be, its wildcard read as `0`.
        offered = {found[0].type for found in (bus_port(pattern.replace("*", "0")) for pattern in self._patterns)
                   if found is not None}
        self._forms = tuple(form for form in bus_port.forms if form[1] in offered)

    def __call__(self, name: str) -> Optional[Any]:
        """The bus port the machine offers under `name`, None where no pattern matches it."""
        offered = any(fnmatch.fnmatchcase(name, pattern) for pattern in self._patterns)
        return bus_port(name) if offered else None

    @property
    def forms(self) -> tuple:
        """The forms of the bus ports offered: the form's name, the port's type and direction, and its
        attributes."""
        return self._forms


def frames_outputs(connector) -> tuple[Port, ...]:
    """The frames outputs of `connector`: `<connector>.frames` for one camera with no NXS Hub, then
    `<connector>.frames.<link>` for the camera link of each of its stream places."""
    names = (f"{connector.name}.{FRAMES}",
             *(f"{connector.name}.{FRAMES}.{link}" for link in LINKS[:connector.streams_max]))

    return tuple(Port(name, PortType.FRAMES, PortDirection.OUTPUT) for name in names)


def _node_row(name: str) -> Parameter:
    """The row `name` of a capture node's number, any of the `capture_node.NODES` a machine numbers."""
    return Parameter(name=name, unit="", id=NxsMap.ParamId.CUSTOM, kind=NxsDriverImage.ParamKind.RUN,
                     values=(0, capture_node.NODES - 1, 1), default=0, is_range=True,
                     present=RowPresentation(unit="", exponent=0))


def port_lines(name: str, port: Mapping[str, Any]) -> list[str]:
    """The lines of one port: its lanes, its booted modes and capture ids, then a line per mode."""
    lanes = port["booted_lanes"]
    lines = [f"{name}: {port['bus']} — "
             + (f"{lanes}-lane, {port['booted_modes']} booted modes for "
                f"{', '.join(port['sensors_in_table']) or 'no sensor'}"
                if port["booted_modes"] else "device tree silent")
             + (f"; capture ids {port['capture_ids']}" if port["capture_ids"]
                else "; no capture ids read" if port["booted_modes"] else "")
             + (f"; tuning {port['tuning']}" if port.get("tuning") else "")]
    for m in port["modes"]:
        lines.append(f"  mode{m['index']:<3} {m['width']}x{m['height']} RAW{m['bit_depth']} "
                     f"{m['lanes']}-lane vc{m['vc']} <= {m['max_fps']:g} fps  "
                     f"{', '.join(m['pool'])}")

    return lines


def _owner(composed) -> str:
    """The owner node of the root `composed`: the one its tree reaches from none."""
    return next(node for node, (above, _member) in composed.tree.items() if above is None)


def _lacked(path: str, change) -> str:
    """Why the running boot lacks the wanted file at `path`: another file stands there, or this boot wrote it."""
    if change.installed.get(path) != change.wanted[path]:
        return f"{path} holds {roles.ANOTHER_TABLE}"

    return f"{path} waits for the next boot"


def _installs(path: str, change) -> tuple[str, ...]:
    """The command that installs the wanted file at `path` where another file stands there: the staged act's
    where the stage holds the change's act (`privileged.staged_command`), else `nxs compose`, which stages it;
    none where the file stands."""
    from nxs.install import privileged

    if change.installed.get(path) == change.wanted[path]:
        return ()

    return (privileged.staged_command(change.act) or "nxs compose",)


def _streams(peer) -> bool:
    """Whether `peer` feeds a connector from a CSI output, an NXS Hub's; False for no peer."""
    port = peer.description.port(peer.port) if peer is not None else None
    return port is not None and port.type == PortType.CSI


def host_block(init_file: str) -> HostBlock:
    """The block of the host package whose `__init__.py` is `init_file`, its Python imported under the name
    of the module that file is."""
    python = next((name for name, module in list(sys.modules.items())
                   if getattr(module, "__file__", None) == init_file), None)
    package = HostPackage.of(Path(init_file).parent, python=python)
    return HostBlock(package, package.module("programs"))
