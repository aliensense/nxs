# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs describe [<node>|<root>|<type>] [--json]` as an action: the rig,
a root, a node or a type, each as its document (`nxs.describe.document`)
or as the lines a person reads (`nxs.describe.render`). A root is read as
the session's holder reads it, each root it has not loaded as the store
keeps it. Beside a holder another process took, the action takes none: it
names that holder once and reads the stored roots. It ends 1 where a
finding stands, else 0. A type is its description, read in the tool, and
`--graph` draws a declaration or the current generation's in D2
(`nxs.describe.graph`) in the tool, as `--generations` lists the kept
generations. A declared NXS Pod by its name, and a pod the tool's route
flags address, run the pod's own describe over its client
(`nxs.personality.flagged_pod`). Under nxsd a declared NXS Pod is read by its
block's status instead. The resident runs its time push there, a consumer
row (`nxs.personality.time_push`) that holds the host's node-ID on the
pod's Cyphal route and pushes the time, and the pod's own client would
take that node-ID. `host` is the host page of the block that claims the
machine before its node, and the page alone with no declaration. `alone`
says which form reads no root, so the tool runs it itself."""

from __future__ import annotations

import argparse
import dataclasses
import json
from typing import Any, Dict, Mapping, Optional

from nxs import blocks, describe_settled, generations, holder, store
from nxs.actions import address as addresses
from nxs.actions import silence
from nxs.actions.address import Address
from nxs.actions.session import Session
from nxs.describe import document, findings, render
from nxs.finding import as_data
from nxs.suite import schema

#: The statuses: no finding, and a finding that stands.
DONE, FOUND = 0, 1
#: The tool's flags that address one device, each None where the command line names none.
DEVICE_FLAGS = ("bus", "port", "remote_node_id")


def describe(session: Session, args: argparse.Namespace) -> int:
    """The action: the rig with no target, else the node, root or type the target names."""
    from nxs.suite import default_config_path

    if getattr(args, "graph", None):
        return _drawing(session, args)
    if getattr(args, "generations", False):
        return _generations(session)
    if _flagged(args):
        return _flagged_pod(args)
    generation = generations.current()
    target = getattr(args, "target", None)
    if target is None:
        reads = _reads(session)
        silent = _silent(session, generation, reads)
        return _say(session, document.rig(generation, _unread(reads, silent), session.resident,
                                          getattr(args, "config", None) or default_config_path(),
                                          {name: _live(session, name) for name in reads}, silent),
                    describe_settled.lines(generation))

    return _target(session, args, generation, target)


def _target(session: Session, args: argparse.Namespace, generation: Optional[generations.Generation],
            target: str) -> int:
    """The node, root, subsystem or type `target` names, the host page before the host node."""
    found = _found(generation, target)
    page = _host_page(generation, target, found)
    if found is None:
        return _unfound(session, generation, target, page)
    reads = _reads(session)
    silent = _silent(session, generation, {name: read for name, read in reads.items() if name == found.root})
    reads = _unread(reads, silent)
    if found.node is None:
        return _say(session, document.root(generation, found.root, reads[found.root], session.resident,
                                           live=_live(session, found.root), silent=silent.get(found.root)),
                    describe_settled.lines(generation))
    if not silent and not session.resident and _is_pod(generation, found.node):
        return _own_report(session, args, generation, found)

    return _node(session, generation, found, reads, page, silent.get(found.root))


def _silent(session: Session, generation: Optional[generations.Generation],
            reads: Mapping[str, holder.RootRead]) -> Dict[str, silence.Silence]:
    """The silence of each root of `reads` one of whose blocks does not answer (`silence.seen`), by root. It is asked
    before anything behind that block is read."""
    asked = {name: silence.seen(session.holder, generation, read) for name, read in reads.items()}

    return {name: said for name, said in asked.items() if said is not None}


def _unread(reads: Dict[str, holder.RootRead], silent: Mapping[str, silence.Silence]) -> Dict[str, holder.RootRead]:
    """`reads` with no value of a root that is `silent`: each one stored is of a moment when its blocks answered."""
    return {name: dataclasses.replace(read, values={}) if name in silent else read for name, read in reads.items()}


def _live(session: Session, root: str) -> Any:
    """The composed root of the live image the session's holder runs for `root` (`Holder.live`), None where it
    runs the one its generation handed it or holds none."""
    return session.holder.live(root) if session.holder is not None else None


def _unfound(session: Session, generation: Optional[generations.Generation], target: str, page) -> int:
    """A `target` that names no node and no root: the host page alone, a subsystem line, a name an earlier
    generation knew, else a type."""
    if page is not None:
        _say_page(session, page[0])
        if session.json:
            session.say(json.dumps(page[1], indent=2))
        return DONE
    if target in (held := _subsystems(generation)):
        return _box(session, target, held[target])
    if (earlier := _earlier_names(generation, target)) is not None:
        session.say(earlier)
        return FOUND

    return _type(session, target)


def _node(session: Session, generation: Optional[generations.Generation], found: Address,
          reads: Dict[str, holder.RootRead], page, silent: Optional[silence.Silence] = None) -> int:
    """The node `found` names as its document, under the host page where it is the host node. Its block's sets are
    judged on the live image the holder runs, where it runs one (`Holder.live`), as a set is. The finding of its
    root's `silent` block is its one finding, whatever the node: none behind that block can be judged."""
    live = _live(session, found.root)
    doc = document.node(generation, found, reads.get(found.root) if found.root else None, session.resident, live)
    if silent is not None:
        doc["findings"] = as_data([silent.finding])
    if page is not None:
        _say_page(session, page[0])
        doc = {**page[1], **doc}
    if session.json:
        return _say(session, doc)
    listed = with_forms(document.of_type(doc["type"], _placed(generation, found.node)), doc["type"])
    session.say(f"{found.node}: " + render.render(listed).rstrip("\n"))
    for program in doc["programs"]:
        session.say(f"  program {program['name']}: {program['brief']}")
    for line in doc.get("lines", ()):
        session.say(f"{found.node}: {line}")
    if silent is not None:
        session.say(silent.finding)

    return FOUND if doc.get("findings") else DONE


def _placed(generation: generations.Generation, node: str) -> Any:
    """The view of the declared node `node` at its place in `generation`'s declaration (`nxs.suite.views`)."""
    from nxs.suite import views

    return views.views(schema.load(str(generation.declaration_file()))).get(node)


def _host_page(generation: Optional[generations.Generation], target: str,
               found: Optional[Address]) -> Optional[tuple]:
    """The host page of the block that claims this machine (`HostBlock.page`), its rows and its document,
    where `target` names the host: `host`, or the host node of `generation`'s declaration, which stands in the root of
    a camera port where the rig has one. None for any other target."""
    from nxs.host.block import HOST_NODE

    if found is not None:
        host = schema.load(str(generation.declaration_file())).graph.host()
        named = host is not None and found.node == host.name
    else:
        named = target == HOST_NODE
    claimed = blocks.claiming() if named else None

    return claimed.page() if hasattr(claimed, "page") else None


def _say_page(session: Session, rows) -> None:
    """The host page's `rows` as the lines a person reads, none under `--json`."""
    from nxs.host import page as host_page

    if not session.json:
        session.say(host_page.text(rows).rstrip("\n"))


def with_forms(doc: Dict[str, Any], node_type: str) -> Dict[str, Any]:
    """The type document `doc` of `node_type` with each word a set takes beside its rows (the block's
    `forms`, `gain_db`) listed after them, as the parameter of its row in the word's unit."""
    listed = {param["name"]: param for param in doc["parameters"]}
    forms = getattr(blocks.find(node_type), "forms", dict)()
    doc["parameters"] = doc["parameters"] + [{**listed[row], "name": word, "unit": unit}
                                             for word, (row, unit) in forms.items() if row in listed]

    return doc


def alone(args: argparse.Namespace) -> bool:
    """Whether the describe `args` ask reads no root: a drawing, a type, or a pod the route flags address."""
    target = getattr(args, "target", None)

    return bool(getattr(args, "graph", None) or getattr(args, "generations", False)) or _flagged(args) or (
        target is not None and _found(generations.current(), target) is None)


def _generations(session: Session) -> int:
    """`--generations`: each kept generation as its document or its lines (`render.generations`). A current
    generation an earlier release recorded is named with `nxs compose`, 1. Generations the tool does not read are
    named in place of none (`generations.left_behind`)."""
    import sys

    if (earlier := generations.earlier()) is not None:
        print(f"nxs: {earlier}", file=sys.stderr)
        return FOUND
    doc = document.generations()
    if session.json:
        said = [json.dumps(doc, indent=2)]
    else:
        said = [behind] if (behind := generations.left_behind()) is not None else render.generations(doc)
    for line in said:
        session.say(line)

    return DONE


def _drawing(session: Session, args: argparse.Namespace) -> int:
    """`--graph [SUITE] [--images DIR]`: the declaration drawn as D2 (`nxs.describe.graph`). With no path and
    no images, the current generation, the one the last compose recorded: the declaration it holds with the
    value connections of its graph images, whatever generation nxsd runs; the declaration in force alone
    before any compose."""
    import sys

    from nxs.description import DescriptionError
    from nxs.finding import Finding
    from nxs.suite.nodes import DeclarationError

    images = getattr(args, "images", None)
    recorded = not isinstance(args.graph, str) and images is None
    if recorded and (earlier := generations.earlier()) is not None:
        print(f"nxs: {earlier}", file=sys.stderr)
        return FOUND
    generation = generations.current() if recorded else None
    try:
        drawn = _drawn(generation, args.graph, images)
    except (OSError, DeclarationError, DescriptionError, ValueError) as exc:
        session.say(Finding("", str(exc), ["nxs describe"]))
        return FOUND
    session.say(drawn[:-1] if drawn.endswith("\n") else drawn)

    return DONE


def _drawn(generation: Optional[generations.Generation], wanted: Any, images: Optional[str]) -> str:
    """The D2 of `generation` where one is given, else of the declaration `wanted` names (the system one where
    it names none), with the value connections of the graph images in `images` where given."""
    import os

    from nxs.describe import graph
    from nxs.suite import default_config_path

    if generation is not None:
        return _recorded_drawing(generation)
    if images is not None and not os.path.isdir(images):
        raise OSError(f"{images}: no such directory")
    suite = wanted if isinstance(wanted, str) else default_config_path()

    return graph.drawing(suite, images) if images is not None else graph.render(graph.load(suite))


def _recorded_drawing(generation: generations.Generation) -> str:
    """The D2 source of the declaration `generation` was composed from, with the connections of the graph
    images of its roots. A compose records the host's own declaration alone, so a declaration that names no
    graph is named for that file."""
    import os

    from nxs.describe import graph
    from nxs.suite import host_config_path

    rig = schema.load(str(generation.declaration_file()))
    rig.graph.name = rig.graph.name or os.path.basename(host_config_path())
    images = {name: image for name in generation.roots() if (image := generation.image(name)) is not None}

    return graph.render(rig.graph, graph.connections_of(rig, images), graph.connection_notes(rig, images))


def _flagged(args: argparse.Namespace) -> bool:
    """Whether `args` ask the pod the tool's route flags address in place of a target."""
    from nxs.route_defaults import default_transport

    named = [flag for flag in DEVICE_FLAGS if getattr(args, flag, None) is not None]

    return getattr(args, "target", None) is None and bool(
        named or getattr(args, "transport", None) not in (None, default_transport()))


def _flagged_pod(args: argparse.Namespace) -> int:
    """The pod the route flags address, read by its own describe over its client (`pod_cli.cmd_describe`). A
    host whose libraries do not load opens no bus, and refuses."""
    from nxs.actions import libraries_refusal
    from nxs.personality.flagged_pod import with_pod
    from nxs.personality.pod_cli import cmd_describe

    if (refused := libraries_refusal()) is not None:
        return refused

    return with_pod(args, None, "describe", cmd_describe, needs_device=False)


def _is_pod(generation: generations.Generation, node: str) -> bool:
    """Whether the declared node `node` of `generation` is an NXS Pod, which its own client reads (`is_pod`)."""
    found = schema.load(str(generation.declaration_file())).graph.nodes.get(node)

    return found is not None and found.is_pod()


def _own_report(session: Session, args: argparse.Namespace, generation: generations.Generation,
                found: Address) -> int:
    """The declared NXS Pod `found` names, read over its own client as the flag-addressed form reads it
    (`pod_cli.cmd_describe`). Under `--json` its `node` document carries its own fields as its report
    (`pod_cli.pod_report`) and whether it answered, and the action ends as the report does
    (`pod_cli.report_status`)."""
    from nxs.actions import libraries_refusal
    from nxs.personality.flagged_pod import with_pod
    from nxs.personality.pod_cli import cmd_describe, pod_report, report_status

    if (refused := libraries_refusal()) is not None:
        return refused

    def as_document(t, _args: argparse.Namespace) -> int:
        report = pod_report(t)
        doc = {**document.declared_node(generation, found.node),
               **({"state": "read", "report": report} if report is not None else {"state": "silent"})}
        session.say(json.dumps(doc, indent=2))
        return report_status(report, t)

    return with_pod(args, found.node, "describe", as_document if session.json else cmd_describe,
                    needs_device=False)


def _found(generation: Optional[generations.Generation], target: str) -> Optional[Address]:
    """The node or root of `generation` that `target` names, None where none answers to it and where an earlier
    release recorded `generation` (`describe.findings.unread`)."""
    if findings.unread(generation) is not None:
        return None
    graph = schema.load(str(generation.declaration_file())).graph if generation is not None else None
    try:
        return addresses.resolve(target, generation, graph)
    except addresses.NoAddress:
        return None


def _subsystems(generation: Optional[generations.Generation]) -> Dict[str, Dict[str, Any]]:
    """Each subsystem line of `generation`'s declaration (`document.subsystems_of`), none for a declaration file
    that does not read, whose line `describe.findings.unread` states."""
    try:
        return document.subsystems_of(generation)
    except schema.DeclarationError:
        return {}


def _earlier_names(generation: Optional[generations.Generation], target: str) -> Optional[str]:
    """The line of `generation` this host does not read (`describe.findings.unread`) where `target` names one of
    its roots or of its declaration's nodes, and for every target where that declaration's file does not read
    or holds no mapping of nodes, since no name of it then tells its nodes apart; None otherwise."""
    earlier = findings.unread(generation)
    if earlier is None:
        return None
    try:
        document = schema.read_declaration(str(generation.declaration_file()))
    except schema.DeclarationError:
        return earlier
    nodes = document.get("nodes") if isinstance(document, dict) else None

    return earlier if not isinstance(nodes, dict) or target in generation.roots() or target in nodes else None


def _reads(session: Session) -> Dict[str, holder.RootRead]:
    """Each root as the session's holder reads it, the others as the store keeps them. With no holder, the
    holder another process took is named once."""
    if session.holder is None and (line := store.holder_of(store.run_dir() / store.HOLDER_LOCK)):
        session.say(f"{line} holds the roots")
    held = session.holder.read() if session.holder is not None else {}

    return {**holder.Holder.look(), **held}


def _say(session: Session, doc: Dict[str, Any], settled: Optional[Dict[str, str]] = None) -> int:
    """`doc` as JSON or as its lines with each root's `settled` line: 1 where a finding stands in it or in
    one of its roots, and where it is the page of a root whose bring-up stopped for good (`ended`)."""
    if session.json:
        session.say(json.dumps(doc, indent=2))
    else:
        for line in render.lines(doc, settled):
            session.say(line)

    found = (doc["findings"] or any(root["findings"] for root in (doc.get("roots") or {}).values()) or
             ("ended" in doc and "bringing_up" not in doc))

    return FOUND if found else DONE


def _box(session: Session, name: str, box: Dict[str, Any]) -> int:
    """A subsystem line of the current declaration by its name: its type, its inner nodes and its ports."""
    from nxs.schemas import RELEASE

    if session.json:
        session.say(json.dumps({"nxs": RELEASE, "subsystem": name, **box}, indent=2))
    else:
        session.say("\n".join(render.box_lines(name, box, ports=True)))

    return DONE


def _type(session: Session, node_type: str) -> int:
    """A type's description alone, a subsystem type's body (`subsystems.find`), or the refusal of a name
    nothing answers to."""
    from nxs.description import DescriptionError, UnknownType
    from nxs.suite import subsystems

    try:
        held = subsystems.find(node_type)
        doc = document.subsystem(held) if held is not None else document.of_type(node_type)
    except UnknownType:
        return _unknown(node_type)
    except schema.DeclarationError as exc:
        session.say(str(exc))
        return FOUND
    except DescriptionError as exc:
        from nxs import term

        term.refusal(str(exc), "nxs personality check <directory>")
        return FOUND
    if session.json:
        session.say(json.dumps(doc, indent=2))
    else:
        session.say((render.subsystem if held is not None else render.render)(doc).rstrip("\n"))

    return DONE


def _unknown(node_type: str) -> int:
    """The refusal of a name no node, root or installed type answers to, with this host's own describe where a
    host block claims the machine."""
    from nxs import packages, term

    host = blocks.claiming()
    here = [f"nxs describe {host.describe().identity.compatible} (this host)"] if host is not None else []
    term.refusal(f"no node, port or node type {node_type}: no node or port of the declaration "
                 f"and no host package, NXS Hub, NXS Pod, NXS Module or personality of that name",
                 packages.install_alternative(node_type), *here, "nxs describe nxs-pod (an NXS Pod)",
                 *packages.alternatives(node_type),
                 "nxs generate (reads the description of a Cyphal device that answers)")

    return FOUND


__all__ = ["DEVICE_FLAGS", "DONE", "FOUND", "alone", "describe"]
