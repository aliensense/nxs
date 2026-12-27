# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The documents of `nxs describe` in the kernel's words: the rig, a root
with its resources and its nodes, a node, a type and the kept generations.
A root is read from what its holder reads of it (`holder.RootRead`): its
verdict and each resource's bit from its Context with its link errors'
total, each node's slice and
values, and each node's facts from its block's report (`blocks.reported`)
over what the root saw of it, and each CSI output the graph image its root
runs states a row for, its lanes and lane rate (`csi_outputs`). A type is what
a node of it offers a declaration, from its description alone. Every
object is open: a reader ignores a key it does not know."""

from __future__ import annotations

import dataclasses
import hashlib
from typing import Any, Collection, Dict, Mapping, Optional, Sequence, Tuple

from nxs import _libnxs_context as context
from nxs import _libnxs_graph as libgraph
from nxs import _libnxs_root as libroot
from nxs import blocks, ports, store
from nxs import generations as kept
from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.describe.findings import STOPPED_NEXT, differs
from nxs.describe.findings import findings as rig_findings
from nxs.describe.findings import not_running, unread
from nxs.description import (Description, direction_word, display, named_values, number, port_type_word,
                             unit_of)
from nxs.description import of_type as description_of
from nxs.description_connectors import members
from nxs.personality.description_pod import POD_TYPES
from nxs.finding import Finding, as_data
from nxs.roots import Root, RootView, resources
from nxs.roots import resources as resources_of
from nxs.suite import schema
from nxs.suite.nodes import end_text
from nxs.suite.options import BlockView, Option, options_for

ParamId = NxsMap.ParamId
PortDirection = NxsMap.PortDirection
PortType = NxsMap.PortType
#: A row's kind as the document names it.
ROW_KINDS = {value: name.lower() for value, name in NxsDriverImage.ParamKind._NAMES.items()}
#: A root's state by its Context's verdict, and a node's by its slice's state.
VERDICTS = {value: name.lower() for value, name in context.Verdict._NAMES.items()}
SLICES = {value: name.lower() for value, name in context.SliceState._NAMES.items()}
#: A node's state in the `graph` document by its slice's state in a root: read is present, silent absent.
GRAPH_STATES = {"read": "present", "silent": "absent"}
#: The root states a root is well in.
WELL = ("up", "parked")
#: The keys of a root's node that its own document carries.
NODE_KEPT = ("resource", "state", "values", "age_ms", "report", "csi_outputs")
#: The works of a root's snapshot that are a bring-up in hand.
BRINGING = (libroot.Work.UP, libroot.Work.BRING, libroot.Work.REJOIN)
#: The why of a resource lost under its running root (`holder.RootRead.lost`).
LOST = "the link went down"


def rig(generation: Optional[kept.Generation], reads: Mapping[str, Any], resident: bool, path: str,
        live: Optional[Mapping[str, Any]] = None, silent: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The `rig` document: the declaration at `path` by its hash and whether
    it differs from the one `generation` recorded, whether nxsd holds the
    roots, each root of `generation` as `reads` read it on its `live` root
    where one is given (`root`), without `nxs`, each
    Cyphal device the declaration declares as it answers now, and every
    finding. A generation an earlier release recorded is its finding
    alone: none of its roots, nodes or subsystems is read. `silent` is the
    silence of each root one of whose blocks does not answer, whose finding
    stands for every node of that root: none behind that block is read."""
    from nxs.schemas import RELEASE

    declared = _bytes(path)
    found = rig_findings(generation, path)
    read = generation if generation is not None and unread(generation) is None else None
    silent = silent or {}
    roots = _rig_roots(read, reads, resident, live or {}, silent)
    found += [each.finding for each in silent.values()]
    found += [each for name, entry in roots.items() if name not in silent
              for each in not_running(read, name, entry, reads[name])]
    unjudged = {node for name in silent for node in read.root(name).tree}
    nodes = {node.name: _alone(node, block, resident, found) if node.name not in unjudged else
             {"type": node.module, "lines": []} for node, block in _read_now(read)}
    found += _losses(path, read, resident, unjudged)
    devices = _devices(path, found)
    doc = {"nxs": RELEASE, "ok": not found and all(entry["ok"] for entry in roots.values()),
           "declaration": _declaration(generation, path, declared),
           "resident": resident, "roots": roots, "findings": as_data(found)}

    return {**doc, **_rig_parts(generation, read, path, roots, nodes, devices)}


def _rig_roots(read: Optional[kept.Generation], reads: Mapping[str, Any], resident: bool,
               live: Mapping[str, Any], silent: Mapping[str, Any]) -> Dict[str, Any]:
    """Each root of `read` as `reads` read it on its `live` root, without `nxs`; none where no generation is
    read. The finding of a root's silent block is the rig's, and stands in no root's entry."""
    roots = {name: _root(read, name, reads[name], resident, live=live.get(name), silent=silent.get(name))
             for name in reads} if read else {}
    for name, entry in roots.items():
        del entry["nxs"]
        if name in silent:
            entry["findings"] = []

    return roots


def _declaration(generation: Optional[kept.Generation], path: str, declared: Optional[bytes]) -> Dict[str, Any]:
    """The declaration at `path` by the hash of its bytes `declared`, and whether it differs from the one
    `generation` recorded."""
    return {"path": path, "sha256": hashlib.sha256(declared).hexdigest() if declared else None,
            "differs": generation is not None and differs(generation, path)}


def _rig_parts(generation: Optional[kept.Generation], read: Optional[kept.Generation], path: str,
               roots: Mapping[str, Any], nodes: Mapping[str, Any], devices: list) -> Dict[str, Any]:
    """The `rig` document's parts that stand only where they hold something: the generation, the drawing, the
    lone nodes, the Cyphal devices and the subsystems."""
    parts: Dict[str, Any] = {}
    if generation is not None:
        parts["generation"] = generation.id
    if (drawn := _graph(path, roots)) is not None:
        parts["graph"] = drawn
    if nodes:
        parts["nodes"] = nodes
    if devices:
        parts["devices"] = devices
    if held := subsystems_of(read):
        parts["subsystems"] = held

    return parts


def _graph(path: str, roots: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The `graph` document of the declaration at `path`: each node in the file's order, its parameters as
    written and its state, and each connection as a line of the declaration writes it, from its keyed end to
    the end it lists. A node a root reads is present, one that is silent absent; the host node is present
    where its block says this machine is it (`here`); every other node is unknown. None where the
    declaration does not load."""
    try:
        graph = schema.load(path).graph
    except (OSError, schema.DeclarationError):
        return None
    read = {name: GRAPH_STATES.get(node["state"], "unknown") for entry in roots.values()
            for name, node in entry["nodes"].items()}
    host = graph.host()
    here = getattr(blocks.find(host.type), "here", None) if host is not None else None
    if here is not None and here(host):
        read[host.name] = "present"
    nodes = [{"name": node.name, "type": node.type, "parameters": {str(k): v for k, v in node.parameters.items()},
              "state": read.get(node.name, "unknown"), "findings": []} for node in graph.nodes.values()]
    lines = list(dict.fromkeys(edge.line for edge in graph.edges))

    return {"nodes": nodes, "connections": [{"from": end_text(a), "to": end_text(b)} for a, b in lines]}


def subsystems_of(generation: Optional[kept.Generation]) -> Dict[str, Dict[str, Any]]:
    """Each subsystem line of `generation`'s declaration by its name (`Graph.boxes`): its type, its inner
    nodes' names and each outward port by the inner end it shows. {} for none and no generation."""
    from nxs.suite import subsystems

    if generation is None:
        return {}
    written = schema.read_declaration(str(generation.declaration_file()))

    return {box.name: box_document(box) for box in subsystems.boxes(written, subsystems.named(written))}


def box_document(box) -> Dict[str, Any]:
    """A subsystem line (`subsystems.Box`) as a document's entry: its type, its inner nodes and its ports."""
    return {"type": box.type, "nodes": list(box.nodes), "ports": dict(box.ports)}


def root(generation: kept.Generation, name: str, read: Any, resident: bool,
         detailed: Optional[str] = None, live: Any = None, silent: Any = None) -> Dict[str, Any]:
    """`_root` as a document of its own, where the finding of a port that does not run (`findings.not_running`) is the root's: in
    the `rig` document it is the rig's. A stopped bring-up the holder tells of stands as `ended`, with its reason and
    its step, and no finding says it again."""
    doc = _root(generation, name, read, resident, detailed, live, silent)
    if silent is None and "ended" not in doc:
        doc["findings"] = [*doc["findings"], *as_data(not_running(generation, name, doc, read))]

    return doc


def _root(generation: kept.Generation, name: str, read: Any, resident: bool,
          detailed: Optional[str] = None, live: Any = None, silent: Any = None) -> Dict[str, Any]:
    """The `root` document of the root `name` of `generation` as `read`
    (`holder.RootRead`) read it: its owner, its state from its Context's
    verdict, each resource by its bit, and each node below the owner with
    its block's report. `resident` is whether nxsd holds the root. `live` is
    the composed root of the live image the holder runs (`Holder.live`),
    where it runs one: each node's `csi_outputs` are read from its image,
    else from the generation's. The node `detailed` alone is read further
    (`_seen`), on `live`. `silent` is the silence of a block of the root that
    does not answer: its finding is the root's one finding, since nobody can
    judge what stands behind it, and its fact the refusal of a bring-up that
    stopped there. RecordError, naming the root, for a stored image a reader
    refuses."""
    from nxs.schemas import RELEASE

    _readable(generation, name)
    composed = generation.root(name)
    record = read.record
    resources = _resources(composed, record)
    declaration = schema.load(str(generation.declaration_file()))
    findings: list = []
    nodes = {node: _node(generation, declaration, composed, node, read, resources, resident, findings,
                         node == detailed, live)
             for node in composed.tree if node != read.owner}
    for node, held in csi_outputs((live or composed).image, name).items():
        if node in nodes:
            nodes[node]["csi_outputs"] = held
    ends = _snapshot(read.snapshot, silent)
    findings = findings if silent is None else [silent.finding]
    whys = {**_stopped(composed, record, ends), **_whys(generation, declaration, composed, read, resources, resident)}
    whys = _silenced(whys, resources, silent)
    state = VERDICTS.get(record.verdict, "none") if record is not None else "none"
    doc = {"nxs": RELEASE, "root": name, "owner": read.owner, "here": read.here,
           "ok": state in WELL and not findings, "state": state,
           "resources": {resource: _resource(seen, read, whys.get(resource)) for resource, seen in resources.items()},
           "nodes": nodes, "consumers": {}, "findings": as_data(findings), "generation": generation.id}
    if record is not None and record.image_crc:
        doc["image_crc"] = record.image_crc
    return {**doc, **ends}


def _readable(generation: kept.Generation, name: str) -> None:
    """RecordError, naming the root `name`, for a stored image a reader refuses: read first by the root's
    name, so the refusal names the root before any other reader meets the image."""
    from nxs.records import graph as rg

    rg.read_image(generation.root(name).image, name)


def csi_outputs(image: bytes, name: Optional[str] = None) -> Dict[str, Dict[str, Dict[str, int]]]:
    """Each CSI output the graph image `image` states a GRAPH_PORTS row for, by its block's node and its port:
    its `lanes` and its `rate_mbps`. {} for an image without the record. RecordError, naming the root `name`
    where one is given, for a row of a block the image has not."""
    from nxs.records import graph as rg

    found = rg.read_image(image, name)
    names = {block.block: block.name for block in found.blocks}
    out: Dict[str, Dict[str, Dict[str, int]]] = {}
    for port in found.ports:
        out.setdefault(names[port.block], {})[port.name] = {"lanes": port.lanes, "rate_mbps": port.rate_mbps}

    return out


def _snapshot(snapshot: Any, silent: Any = None) -> Dict[str, Any]:
    """What a root's holder holds of its bring-ups (`holder.RootRead.snapshot`): `bringing_up`, the age and the
    step of a bring-up in hand, and `ended`, the age, the errno, the step and the refusal of the last one where
    it was refused: the fact of the block it stopped at where that one is `silent`, else the step's own line.
    {} with no snapshot, as a store's look reads none. Its times are on the clock of `context.now_us`, the one
    the holder steps its roots at."""
    if snapshot is None:
        return {}
    now = context.now_us()
    out: Dict[str, Any] = {}
    if snapshot.work in BRINGING:
        out["bringing_up"] = {"since_ms": max(0, now - snapshot.since_us) // 1000,
                              "step": snapshot.step.decode(errors="replace")}
    if snapshot.refused_rc != 0:
        last = libgraph._graph_report(snapshot.last)
        why = silent.finding.fact if silent is not None and silent.stopped else f"{last}\n  - {STOPPED_NEXT}"
        out["ended"] = {"age_ms": max(0, now - snapshot.ended_us) // 1000, "rc": int(snapshot.refused_rc),
                        "step": last.what, "refusal": why}

    return out


def node(generation: Optional[kept.Generation], address: Any, read: Any, resident: bool = False,
         live: Any = None) -> Dict[str, Any]:
    """The `node` document of the declared node `address` names: its type,
    the values the declaration states for it and the programs it offers;
    where `read` reads its root, the root, its resource, its state, values
    and its block's report as the root document names them; where no root
    reaches it, its block's report and lines read now (`status`), under nxsd
    where `resident`. Its block's sets are judged on `live`, the composed root
    of the live image the holder runs, where it runs one (`root`). RecordError,
    naming the root, for a stored image a reader refuses."""
    if generation is not None and address.root is not None:
        _readable(generation, address.root)
    doc = {**declared_node(generation, address.node), "findings": []}
    if address.root is None:
        return {**doc, **_alone_in(generation, address.node, resident)}
    if read is None:
        return doc
    entry = root(generation, address.root, read, False, address.node, live)
    doc["root"] = address.root
    doc.update({key: value for key, value in entry["nodes"].get(address.node, {}).items() if key in NODE_KEPT})
    doc["findings"] = entry["findings"]
    return doc



def declared_node(generation: Optional[kept.Generation], name: str) -> Dict[str, Any]:
    """The keys of the `node` document of the declared node `name` that read no device: its type, the values
    the declaration states for it and the programs it offers."""
    from nxs.actions import programs
    from nxs.schemas import RELEASE

    declaration = schema.load(str(generation.declaration_file())) if generation is not None else None
    found = declaration.graph.nodes.get(name) if declaration is not None else None

    return {"nxs": RELEASE, "node": name, "type": found.type if found else "",
            "declared": {str(k): v for k, v in (found.parameters or {}).items()} if found else {},
            "programs": [program(p) for p in programs.offered(name).values()]}


def generations() -> Dict[str, Any]:
    """The `generations` document: each kept generation, the oldest first,
    the current one marked, with its date, its declaration's hash, the
    release that recorded it, each root's verdict at its last activation, and
    what its blocks state it records of their nodes (`recorded`)."""
    from nxs.schemas import RELEASE

    now = kept.current()
    rows = []
    for generation in kept.every():
        record = generation.record()
        rows.append({"generation": generation.id, "current": now is not None and now.id == generation.id,
                     "date": record.get("date", ""),
                     "declaration": (record.get("declaration") or {}).get("sha256", ""),
                     "roots": {name: kept.activation(generation, name).get("verdict", "")
                               for name in generation.roots()},
                     **({"release": record["release"]} if record.get("release") else {}),
                     **recorded(generation)})
    return {"nxs": RELEASE, "generations": rows}


def recorded(generation: kept.Generation) -> Dict[str, Any]:
    """What `generation` records of its nodes as their blocks state it, through the optional member
    `recorded(node, composed, view)` asked of each node of each root, then of each declared node no root
    reaches with no root (`holder_resident.unreached`): `firmware`, the build each NXS Pod is flashed to by
    its node, and `rows`, the rows a root holds an image of beside the declared one by its root and the links
    they move. Each key is left out where no block states it, and both where the generation's declaration no
    longer loads."""
    from nxs import holder_resident
    from nxs.suite import schema
    from nxs.suite.schema_base import DeclarationError

    try:
        graph = schema.load(str(generation.declaration_file())).graph
    except (OSError, DeclarationError):
        return {}
    firmware, rows = _rooted_records(generation, graph)
    for pod, block in holder_resident.unreached(generation):
        said = _recorded_of(generation, None, pod, block)
        firmware.update({pod.name: said["firmware"]} if said.get("firmware") else {})

    return {**({"firmware": firmware} if firmware else {}), **({"rows": rows} if rows else {})}


def _rooted_records(generation: kept.Generation, graph: Any) -> Tuple[Dict[str, str], Dict[str, Any]]:
    """What `generation` records of the declared nodes its roots reach (`recorded`): the firmware by node and
    the rows by root."""
    firmware: Dict[str, str] = {}
    rows: Dict[str, Any] = {}
    for name in generation.roots():
        composed = generation.root(name)
        for node in (n for n in composed.tree if n in graph.nodes):
            said = _recorded_of(generation, composed, node, blocks.find(graph.nodes[node].type))
            firmware.update({node: said["firmware"]} if said.get("firmware") else {})
            rows.update({name: dict(said["rows"])} if said.get("rows") else {})

    return firmware, rows


def _recorded_of(generation: kept.Generation, composed: Any, node: Any, block: Any) -> Mapping[str, Any]:
    """What the block `block` of `node` states `generation` records of it in the root `composed` (None for a
    node no root reaches, then the declaration's node), its view of the family the block names (`family`),
    none for a block that states no `recorded`."""
    answer = getattr(block, "recorded", None)
    if answer is None:
        return {}
    member = node if composed is not None else node.name

    return answer(node, composed, kept.View.of(generation, member, getattr(block, "family", "")))


def _read_now(generation: Optional[kept.Generation]) -> Any:
    """Each declared pod node of `generation` whose block reads it now (`status`), with its block: those no
    root reaches in the declaration's order, then those a root reaches, whose Clicks no root reads; none with
    no generation."""
    from nxs import holder_resident

    if generation is None:
        return ()
    pods = [*holder_resident.unreached(generation),
            *((node, block) for node, block, _root in holder_resident.reached(generation))]

    return ((node, block) for node, block in pods if callable(getattr(block, "status", None)))


def _losses(path: str, generation: Optional[kept.Generation], resident: bool, unjudged: Collection[str]) -> list:
    """The finding of each image the next compose takes from an NXS Pod for good, by the declaration at `path` that it
    reads, the one `generation` recorded or an edited one: the compose stands under the way to keep it. None for a
    declaration that does not load, for a pod that does not answer, which have findings of their own, and for the
    nodes `unjudged` behind a silent block."""
    from nxs.actions import plan

    try:
        rig = schema.load(path)
        composed = [generation.root(name) for name in generation.roots()] if generation is not None else []
        lost = list(plan.losses(rig, composed, resident, silent=False))
    except (OSError, schema.DeclarationError):
        return []

    return [Finding(f"nodes.{one.where}", f"nxs compose {one.fact}", [*one.alternatives, "nxs compose"])
            for one in lost if one.where not in unjudged]


def _devices(path: str, findings: list) -> list:
    """The entry of each Cyphal device the declaration at `path` declares as it answers now
    (`devices.document`), its findings added to `findings`; none for a declaration that does not load,
    which the rig's findings name."""
    from nxs.suite import declared_devices
    from nxs.personality import cyphal_devices as devices

    try:
        declared = declared_devices(path)
    except (schema.DeclarationError, OSError):
        return []
    entries = []
    for device in declared:
        entry, found = devices.document(device)
        entries.append(entry)
        findings.extend(found)

    return entries


def _alone(node: Any, block: Any, resident: bool, findings: list) -> Dict[str, Any]:
    """The pod node `node` as its block `block` reads it now, under nxsd where `resident`: its
    type, its report's fields and the lines its block says, its findings added to `findings`."""
    said = block.status(node, resident)
    findings.extend(said.findings)

    return {"type": node.module, **({"report": dict(said.fields)} if said.fields else {}), "lines": list(said.lines)}


def _alone_in(generation: Optional[kept.Generation], name: str, resident: bool) -> Dict[str, Any]:
    """The report and the lines of the node `name` where no root reaches it and its block reads it now, with
    the findings they state; {} for any other node."""
    found: list = []
    said = next((_alone(node, block, resident, found) for node, block in _read_now(generation) if node.name == name),
                {})
    kept_keys = {key: value for key, value in said.items() if key in ("report", "lines")}

    return {**kept_keys, **({"findings": as_data(found)} if found else {})}


def _bytes(path: str) -> Optional[bytes]:
    """The bytes of the file at `path`, None where none reads."""
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def _resources(composed: Any, record: Optional[context.ContextRecord]) -> Dict[str, blocks.ResourceSeen]:
    """Each resource of `composed` as its Context's bits read it: parked,
    down or up, and parked where the verdict is refused, since the kernel
    parks the port after a bring-up it stopped; none where no Context or
    no verdict stands."""
    if record is None or record.verdict == context.Verdict.NONE:
        return {}
    stopped = record.verdict == context.Verdict.REFUSED
    out = {}
    for name, end in resources(composed).items():
        bit = 1 << composed.resources[end]
        state = "parked" if record.parked & bit else ("down" if record.down & bit else "up")
        out[name] = blocks.ResourceSeen(name, "parked" if stopped and state == "up" else state, 0, 0, None)
    return out


def _silenced(whys: Mapping[str, str], resources: Mapping[str, blocks.ResourceSeen], silent: Any) -> Dict[str, str]:
    """`whys` beside the `silent` block of the root, None for a root whose blocks answer: where the last bring-up
    stopped on the bus, the block's fact for each resource with a why and each one down, since a step behind that
    block failed with it."""
    if silent is None or not silent.stopped:
        return dict(whys)

    return {name: silent.finding.fact for name, seen in resources.items() if name in whys or seen.state == "down"}


def _stopped(composed: Any, record: Optional[context.ContextRecord], ends: Mapping[str, Any]) -> Dict[str, str]:
    """Each resource the kernel parked after a stopped bring-up, by name, with that bring-up's line (`ended`)
    as its why: of a refused verdict, neither down nor parked by its bits. {} where the snapshot holds none."""
    if (ended := ends.get("ended")) is None or record is None or record.verdict != context.Verdict.REFUSED:
        return {}
    line = ended["refusal"].split("\n")[0]

    return {name: line for name, end in resources(composed).items()
            if not (record.parked | record.down) & (1 << composed.resources[end])}


def _resource(seen: blocks.ResourceSeen, read: Any, why: Optional[str] = None) -> Dict[str, Any]:
    """A resource's entry: its state, its why where one is given (`_whys`), and where its holder's link
    errors' total (`holder.RootRead.errors`) is above 0 that total and when its sum started, in seconds since
    the epoch."""
    errors = (getattr(read, "errors", None) or {}).get(seen.name, 0)
    since = {"errors": errors, "errors_since": read.errors_since} if errors else {}

    return {"state": seen.state, **({"refusal": why} if why else {}), **since}


def _whys(generation: kept.Generation, declaration: Any, composed: Any, read: Any,
          resources: Mapping[str, blocks.ResourceSeen], resident: bool) -> Dict[str, str]:
    """Each down resource's why, by name: `LOST` where its loss under the running root took it down last
    (`holder.RootRead.lost`), else the first fact a block behind it reports of the failed step that did
    (`holder.RootRead.left`), with that block's next steps under it, as a finding's text. A resource nothing
    the holder heard took down, or that no block reports of, has none."""
    left, lost = getattr(read, "left", None) or {}, getattr(read, "lost", None) or frozenset()
    out = {name: LOST for name in lost if name in resources and resources[name].state == "down"}
    for name, end in resources_of(composed).items():
        ended, seen = left.get(name), resources.get(name)
        if ended is None or seen is None or seen.state != "down":
            continue
        lines = [line for node in composed.behind(*end)
                 for line in _left(generation, declaration, composed, node, read, seen, ended, resident)]
        if (said := blocks.first_fact(lines)) is not None:
            out[name] = str(Finding("", *said))
    return out


def _left(generation: kept.Generation, declaration: Any, composed: Any, name: str, read: Any,
          resource: blocks.ResourceSeen, ended: blocks.StepEnded, resident: bool) -> Tuple[str, ...]:
    """The lines the block of the node `name` reports of its resource left down at the step `ended`."""
    declared = declaration.graph.nodes[name]
    seen = blocks.Seen(name, declared.values, "none", dict(read.values.get(name, {})), 0, resource, ended, {},
                       lambda _peer: None, lambda file, crc: _file(generation, file, crc), resident,
                       composed.attributes.get(name, {}), composed.name)

    return tuple(blocks.reported(blocks.find(declared.type), seen, declared.description.rows).lines)


def _riding(composed: Any, node: str) -> Optional[str]:
    """The resource the node `node` stands behind, None for none."""
    return next((name for name, end in resources(composed).items() if node in composed.behind(*end)),
                None)


def _node(generation: kept.Generation, declaration: Any, composed: Any, name: str, read: Any,
          resources: Mapping[str, blocks.ResourceSeen], resident: bool, findings: list,
          detailed: bool = False, live: Any = None) -> Dict[str, Any]:
    """The node `name` of the root as `read` read it, its block's report
    given, its findings added to `findings`. Its block reads the files of
    `generation`, the generation the root was read from, and, where it is
    `detailed`, its cells, its sets' refusals and its loop (`_seen`), judged as
    a set is (`_judged`)."""
    declared = declaration.graph.nodes[name]
    held = composed.slices.get(name)
    found = read.record.slice(held) if held is not None and read.record is not None else context.ContextSlice()
    resource = _riding(composed, name)
    entry: Dict[str, Any] = {"type": declared.type, "state": SLICES.get(found.state, "none"),
                             "values": dict(read.values.get(name, {}))}
    if found.read:
        entry["age_ms"] = max(0, (context.now_us() - found.at) // 1000)
    if resource is not None:
        entry["resource"] = resource
    seen = blocks.Seen(name, declared.values, entry["state"], entry["values"], entry.get("age_ms", 0),
                       resources.get(resource) if resource else None, None, {}, lambda _peer: None,
                       lambda file, crc: _file(generation, file, crc), resident, composed.attributes.get(name, {}),
                       composed.name, lambda: _record(composed, name))
    block = blocks.find(declared.type)
    if detailed:
        seen = _seen(seen, block, _judged(composed, declaration, read, live), name, read)
    report = blocks.reported(block, seen, declared.description.rows)
    if report.fields:
        entry["report"] = dict(report.fields)
    if callable(getattr(block, "report", None)):
        # A block that reports says its own lines, none among them; the text prints one that does not.
        entry["lines"] = list(report.lines)
    findings.extend(report.findings)
    return entry


def _judged(composed: Any, declaration: Any, read: Any, live: Any) -> Any:
    """The root a set of a row of the node a describe names is judged on: `live`, the root of the live image the
    holder runs, else `composed`, read back from the generation, with the view a compose of `declaration` starts
    from, as a set with no live image is judged."""
    if live is not None:
        return live

    return dataclasses.replace(composed, view=RootView.of(declaration.graph, Root(read.owner, composed.name)))


def _seen(seen: blocks.Seen, block: Any, composed: Any, name: str, read: Any) -> blocks.Seen:
    """`seen` of the node `name` a command names, read further: the reader of the cells of the rows its block
    names through the root's (`holder.RootRead.cells`), by row name, the line a set of a row of its block `block` prints now
    (`actions.values.refusal_now`), and where a loop runs on its resource as a set judges it
    (`actions.values.loop_at`). A root with no reader reads no cell."""
    from nxs.actions import values

    reader = getattr(read, "cells", None)

    def cells(rows: Sequence[str], array: int) -> Optional[Dict[str, int]]:
        words = reader(name, tuple(rows), array) if reader is not None and rows else None
        return dict(zip(rows, words)) if words is not None else None

    return dataclasses.replace(seen, cells=cells, refusal=lambda row: values.refusal_now(block, composed, name, row),
                               loop=values.loop_at(block, composed, name), followed=_followed(composed, name))


def _followed(composed: Any, name: str) -> Dict[str, Tuple[int, ...]]:
    """The values each row of the node `name` the root `composed` follows takes in its generation's images, the
    variants' and the root's own image's, by row in ascending order; empty where it follows none of its rows."""
    taken: Dict[str, set] = {}
    for values in (*composed.variants.values(), composed.own_values):
        for row, value in (values.get(name) or {}).items():
            taken.setdefault(row, set()).add(int(value))

    return {row: tuple(sorted(found)) for row, found in taken.items()}


def _record(composed: Any, node: str) -> Optional[bytes]:
    """The bytes the runner of the node `node`'s block keeps as the block's record this boot, as libnxs
    keeps it for the root's image (`store.block_record`); None for a node the image names no block of."""
    from nxs.image_program import load
    from nxs.records import graph as rg

    rows = rg.read_image(composed.image, composed.name).blocks
    block = next((row for row in rows if row.name == node), None)

    return store.block_record(load(composed.image).name, block.block, block.image_crc) if block is not None else None


def _file(generation: kept.Generation, name: str, crc: Optional[int]) -> Optional[bytes]:
    """The plan file `name` of CRC-32 `crc` of `generation`, or with no CRC the file a family's law wrote at
    the relative name `name`; None for none."""
    if crc is not None:
        return generation.find(name, crc)
    path = generation.named(name)

    return path.read_bytes() if path is not None else None


def of_type(node_type: str, view: Optional[BlockView] = None) -> Dict[str, Any]:
    """The `describe` document of a node type (`description.of_type`), its
    rows' options those of the block alone, or of the block at a declared
    node's place where `view` gives it (`nxs.suite.views`). The running
    host's own type lists each Cyphal link the host has as a port
    (`nxs.personality.buses.links`)."""
    from nxs.discovery import hosts
    from nxs.personality import buses

    description = description_of(node_type)
    claimed = hosts.claiming() if description.buses is not None else None
    if claimed is not None and node_type == claimed.name:
        description = description.with_buses(buses.links())
    doc = type_document(description, options_for(view if view is not None else BlockView(description)))
    doc["programs"] = [program(p) for p in _type_programs(node_type).values()]
    return doc


def subsystem(found) -> Dict[str, Any]:
    """The `describe` document of a subsystem type (`nxs.suite.subsystems.Subsystem`): its summary, each
    outward port with the type and the direction of the inner end it shows, each outward parameter with
    the inner row it sets, and its inner nodes. DescriptionError for an outward port no inner node has."""
    from nxs.schemas import RELEASE

    return {"nxs": RELEASE, "type": found.type, "summary": found.summary,
            "ports": [_outward(found, name, end) for name, end in found.ports.items()],
            "parameters": [{"name": name, "row": row} for name, row in found.parameters.items()],
            "nodes": [{"name": name, "type": node["type"]} for name, node in found.nodes.items()]}


def _outward(found, name: str, end: str) -> Dict[str, str]:
    """An outward port of the subsystem `found` as the inner end `end` (`<node>.<port>`) states it."""
    from nxs.description import DescriptionError

    inner, _dot, port_name = end.partition(".")
    node = found.nodes[inner]
    port = description_of(node["type"], node["parameters"]).port(port_name)
    if port is None:
        raise DescriptionError(f"{found.type}: ports.{name}: {end} is no port of {node['type']}")

    return {"name": name, "type": port_type_word(port.type), "direction": direction_word(port.direction), "end": end}


def _type_programs(node_type: str) -> Mapping[str, Any]:
    """The programs a node of the type offers wherever it stands: an NXS
    Pod's or an NXS Module's, which the contract gives every one. Every
    other block's programs come from its place, its port's graph image."""
    from nxs.actions import programs

    return programs.pod_programs() if node_type in POD_TYPES else {}


def program(offered) -> Dict[str, str]:
    """A program a node offers, as the documents name it: its name, its
    brief, and whether its root's image or the tool runs it."""
    return {"name": offered.name, "brief": offered.brief, "runs": offered.runs}


def type_document(description: Description, options: Mapping[str, Option]) -> Dict[str, Any]:
    """The `type` document of a description: its rows' options those of
    `options`, and no program, which a node's place gives it."""
    from nxs.schemas import RELEASE

    doc = {"nxs": RELEASE, "type": description.type,
           "name": description.name, "product": description.identity.product,
           "live": description.live, "pins": list(description.pins),
           "ports": [_port(description, port) for port in description.ports],
           "parameters": [_parameter(row, options.get(row.name) or Option())
                          for row in description.rows], "programs": []}
    if description.outputs:
        doc["outputs"] = [{"name": row.name, "unit": row.unit} for row in description.outputs]
    if description.readouts:
        doc["readouts"] = [{"name": name, "value": value} for name, value in description.readouts]
    forms = getattr(description.buses, "forms", ()) if description.buses is not None else ()
    if forms:
        doc["buses"] = [{"name": name, "type": port_type_word(kind), "direction": direction_word(way),
                         **({"attributes": {attr: f"<port>_{attr}" for attr in attrs}} if attrs else {})}
                        for name, kind, way, attrs in forms]
    return doc


def _port(description: Description, port) -> Dict[str, Any]:
    entry: Dict[str, Any] = {"name": port.name, "type": port_type_word(port.type),
                             "direction": direction_word(port.direction)}
    if port.type == PortType.CONNECTOR:
        entry["members"] = [member.name for member in members(description, port.name)]
    fed = list(dict.fromkeys(port_type_word(t) for t in ports.fed(port.type)))
    if port.direction != PortDirection.INPUT and len(fed) > 1:
        entry["feeds"] = fed
    attributes = description.attribute_words(port.name)
    if attributes:
        entry["attributes"] = {attr: row.name for attr, row in attributes.items()}
    return entry


def _parameter(row, option: Option) -> Dict[str, Any]:
    entry: Dict[str, Any] = {"name": row.name, "kind": ROW_KINDS.get(int(row.kind), str(row.kind)),
                             "default": display(row, row.default), "applicable": option.applicable}
    if int(row.id) != ParamId.CUSTOM:
        entry["id"] = ParamId._NAMES.get(int(row.id), str(row.id))
    unit = unit_of(row)
    if unit and row.present.labels is None:
        entry["unit"] = unit
    values = option.values if option.values is not None else named_values(row, option.span)
    if values is None and not row.is_range and option.span is None:
        values = row.values
    span = option.span if option.span is not None else (
        tuple(row.values) if row.is_range and values is None else None)
    if values is not None:
        entry["values"] = [display(row, v) for v in values]
    elif span is not None:
        lo, hi, step = span
        entry["minimum"], entry["maximum"] = display(row, lo), display(row, hi)
        if step > 1:
            entry["step"] = number(row, step)
    if row.is_read_only:
        entry["read_only"] = True
    if option.finding:
        entry["finding"] = option.finding
    return entry


__all__ = ["box_document", "declared_node", "generations", "node", "of_type", "program", "rig", "root", "subsystem",
           "subsystems_of", "type_document"]
