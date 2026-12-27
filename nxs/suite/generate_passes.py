# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The passes of `nxs generate` (ADR 0047): every scan law of each root asked, pass after pass, until a
pass adds nothing to the declaration's document, and the rows each node serves after one status pass.

A pass parses the document, composes each root and each owner's unconnected port, opens the root
behind an owner of its image on the hold the owner's block opened for it in the first pass, and asks
every scan law (`laws.found`). What the laws find is laid into the document (`suite.write`). A root
keeps one hold for the whole run, and the caller writes the document once, at the fixed point."""

from __future__ import annotations

import contextlib
import copy
from typing import (Any, Callable, Collection, ContextManager, Dict, FrozenSet, Iterator, List, Mapping, NamedTuple,
                    Optional, Sequence, Set, Tuple)

from nxs import blocks, laws, roots
from nxs.finding import Finding, InfeasibleConfig, as_data
from nxs.owner import Owner
from nxs.suite import write

#: The most passes a scan of the declaration runs: one that still changes it after them is refused.
PASSES_MAX = 8
#: How a scan holds a hold it opened, by the root's name: a context the scan keeps until it returns.
Taken = Callable[[str, Any], ContextManager[None]]


def _untaken(root: str, hold: Any) -> ContextManager[None]:
    """A hold kept as it opened."""
    return contextlib.nullcontext()


class Held(NamedTuple):
    """A root of the scan: its name, its owner, its tree's nodes in the last pass's declaration, and each
    held port of the compose its hold was opened for."""

    root: str
    owner: str
    nodes: Tuple[str, ...]
    resources: Tuple[Tuple[str, str], ...]


class Scan(NamedTuple):
    """What the passes of a scan answer (`scanned`)."""

    #: The last pass's lines, each found node's and each refusal's.
    lines: Tuple[str, ...]
    #: The names of the roots the scan held.
    names: Tuple[str, ...]
    #: The last pass's mismatches.
    mismatched: Tuple[laws.Mismatch, ...]
    #: What answers and the declaration lacks: a port it names no tree at, else a node (`_lacked`).
    undeclared: Tuple[str, ...]
    #: The nodes a scan law of any pass cannot identify (`laws.Unverified`).
    unverified: Tuple[str, ...] = ()
    #: The nodes a scan law of any pass found, each once.
    found: Tuple[str, ...] = ()
    #: Each declared root of the last pass, then each root it held beside them (`Held`).
    held: Tuple[Held, ...] = ()


def scanned(doc, parse: Callable[[Any], Any], dry_run: bool = False, taken: Taken = _untaken,
            skip: Collection[str] = frozenset()) -> Scan:
    """Lay every scan law's nodes into `doc`, pass after pass, each pass reading the rig `parse`
    makes of it, until a pass changes nothing. The lines are every pass's, each once: a node a pass
    lays is read otherwise by the next, as a declared NXS Pod at its link's aliases, so the line it was
    found with stays. A `dry_run` asks the laws as a dry run (`laws.dry`).
    Each hold opened is held by `taken` (the root's name and the hold) until the scan returns, then
    closed. No root `skip` names is read (`unmastered`). Refused naming the nodes still changing after
    `PASSES_MAX` passes."""
    opened: Dict[str, Any] = {}
    ends: Dict[str, Tuple[Tuple[str, str], ...]] = {}
    start, declared, undeclared, unverified, named = set(doc.get("nodes") or {}), None, {}, {}, {}
    said: Dict[str, None] = {}
    with contextlib.ExitStack() as holds:
        if dry_run:
            holds.enter_context(laws.dry())
        for _ in range(PASSES_MAX):
            before, rig = copy.deepcopy(doc), parse(doc)
            declared = {root.name for root in rig.roots} if declared is None else declared
            found, refused, where = _pass(rig, opened, ends, holds, taken, skip)
            undeclared.update(dict.fromkeys(_lacked(found, where, start, declared)))
            unverified.update(dict.fromkeys(one.node for one in found if isinstance(one, laws.Unverified)))
            named.update(where)
            said.update(dict.fromkeys(line for one in found for line in one.lines))
            lay(doc, found)
            if doc == before:
                lines = (*said, *refused)
                return Scan(lines, tuple(opened), tuple(one for one in found if isinstance(one, laws.Mismatch)),
                            tuple(undeclared), tuple(unverified), tuple(named), _held(rig, ends))
    moved = sorted(n for n in doc["nodes"] if doc["nodes"][n] != before["nodes"].get(n))
    raise blocks.Refused(f"the scan laws still change {', '.join(moved)} after {PASSES_MAX} passes")


def _held(rig, ends: Mapping[str, Tuple[Tuple[str, str], ...]]) -> Tuple[Held, ...]:
    """Each declared root of `rig`, then each root a hold was opened for beside them, with its tree's
    nodes in `rig` and the held ports of the compose its hold was opened for (`ends`)."""
    stated = [*rig.roots, *(root for root in roots.unconnected(rig.graph) if root.name in ends)]

    return tuple(Held(root.name, root.owner, tuple(roots.tree(rig.graph, root, roots.Composition())),
                      ends.get(root.name, ())) for root in stated)


def _lacked(found: Sequence[laws.Found], where: Mapping[str, str], start: Set[str],
            declared: Set[str]) -> Iterator[str]:
    """What of `found` the declaration lacks, its `start` nodes before the scan: the root a node was
    found at (`where`) where the declaration roots no tree there (`declared`), else the node."""
    for one in found:
        if one.node not in start and not isinstance(one, laws.Mismatch):
            yield where[one.node] if where[one.node] not in declared else one.node


def lay(doc, found: Sequence[laws.Found]) -> None:
    """Lay each node of `found` into `doc` with its parameters and its connections."""
    for one in found:
        write.add_node(doc, one.node, one.type, dict(one.parameters))
        for source, targets in one.connections.items():
            write.connect(doc, source, list(targets))


def _pass(rig, opened: Dict[str, Any], ends: Dict[str, Tuple[Tuple[str, str], ...]],
          holds: contextlib.ExitStack, taken: Taken,
          skip: Collection[str]) -> Tuple[List[laws.Found], List[str], Dict[str, str]]:
    """What every scan law finds in each root of `rig`, its roots then its owners' unconnected ports
    (`roots.unconnected`), but those `skip` names, each read once on its hold behind an owner of its image, the
    line of each root whose compose refuses, which the pass leaves out, and the root each found node was found at.
    A hold opened is kept in `opened` by its image's name, held by `taken` until `holds` closes, and the
    held ports of its compose in `ends` by the root's name.
    An unconnected port that refuses, or whose hold does not open (`_opened`), is no root and says nothing. Its
    owner runs no program there (`_programs`), so a port nothing was found on builds no boot table. A root this
    machine does not own, or whose resources its owner does not master, is not read (`_read_here`)."""
    found: List[laws.Found] = []
    refused: List[str] = []
    where: Dict[str, str] = {}
    for root in _roots(rig, skip):
        block = blocks.find(rig.graph.nodes[root.owner].type)
        try:
            read = _read_here(rig, root, block)
        except blocks.Refused as refusal:
            refused += [str(refusal)] if root in rig.roots else []
            continue
        if read is None:
            continue
        composed, programs = read
        if composed.name not in opened:
            hold = _opened(block, composed, root in rig.roots)
            if hold is None:
                continue
            opened[composed.name] = hold
            ends[root.name] = tuple(sorted(composed.resources, key=composed.resources.get))
            holds.callback(opened[composed.name].close)
            holds.enter_context(taken(root.name, opened[composed.name]))
        hold = opened[composed.name]
        view = roots.RootView(rig.graph, root, composed.tree, roots.Composition())
        answered = laws.found(view, Owner(composed, hold, programs, transient=True), hold)
        found += answered
        where.update({one.node: root.name for one in answered})
    return found, refused, where


def _read_here(rig, root: roots.Root, block: Any) -> Optional[Tuple[roots.Composed, Mapping[str, Any]]]:
    """The root `root` of `rig` composed for the scan to read on a hold of this machine, with the programs its
    owner's `block` runs there (`_programs`); None where this machine is not its owner, or where the owner does
    not master its resources: a connector whose NXS Hub the module of a device that describes its streams
    drives. The scan opens no bus there and asks no law. `blocks.Refused` where the compose refuses."""
    owner = rig.graph.nodes[root.owner]
    if not block.here(owner):
        return None
    composed = roots.compose(rig.graph, root)
    if not _masters(block, composed):
        return None

    return composed, _programs(block, composed, root in rig.roots)


def _opened(block: Any, composed: roots.Composed, declared: bool) -> Optional[Any]:
    """The hold the owner's `block` opens of the root `composed`; None where its bus does not open
    (`InfeasibleConfig`) on a port no declaration roots a tree at, which a machine that boots no camera bus
    shows. A declared root's raises."""
    try:
        return block.hold(composed)
    except InfeasibleConfig:
        if declared:
            raise
        return None


def _roots(rig, skip: Collection[str]) -> List[roots.Root]:
    """The roots of `rig`, then its owners' unconnected ports (`roots.unconnected`), but those `skip` names."""
    return [root for root in (*rig.roots, *roots.unconnected(rig.graph)) if root.name not in skip]


def _masters(block: Any, composed: roots.Composed) -> bool:
    """Whether the owner's `block` masters the resources of the root `composed` (`masters_resources`), which a
    block that states nothing of it does."""
    masters = getattr(block, "masters_resources", None)

    return masters is None or masters(composed)


def unmastered(rig) -> FrozenSet[str]:
    """The names of the declared roots of `rig` this machine owns and whose resources the owner does not
    master: the connectors whose NXS Hub the module of a device that describes its streams drives. A scan of
    what answers beside the declaration `rig` reads skips them (`scanned`), whether the device answers or not. A
    root whose compose refuses is not among them: the scan of `rig` names it."""
    return frozenset(root.name for root in rig.roots if _unmastered(rig, root))


def _unmastered(rig, root: roots.Root) -> bool:
    """Whether `root` of `rig` is a root this machine owns whose resources its owner does not master."""
    owner = rig.graph.nodes[root.owner]
    block = blocks.find(owner.type)
    try:
        return block.here(owner) and not _masters(block, roots.compose(rig.graph, root))
    except blocks.Refused:
        return False


def _programs(block: Any, composed: roots.Composed, declared: bool) -> Mapping[str, Any]:
    """The programs the owner's `block` runs on the root `composed` while the scan reads it: none on a port no
    declaration roots a tree at, where no scan law has found one yet. `blocks.Refused` with the refusal's text
    where the root's boot table carries no row, which a host names in a `SystemExit` (`host.boot_table`)."""
    if not declared:
        return {}
    try:
        return block.programs(composed)
    except SystemExit as refusal:
        raise blocks.Refused(str(refusal.code)) from refusal


def outcome(path: str, scan: Scan, nodes: Mapping[str, Any], *, kept: bool, changed: bool, dry_run: bool,
            hardware: Optional[str] = None) -> Dict[str, Any]:
    """What `nxs generate` reports of the `scan` of the declaration at `path`, in the shape of its
    probe's outcome: the report of the scan's lines and the lines that end it (`_end`), the roots'
    names, the file written or kept, what answers and a kept declaration lacks or types otherwise, and
    the scan in the kernel's words (`_kernel`). `nodes` is the document's nodes, `kept` whether a
    declaration stood there, which the run never writes, `changed` whether the scan changed the
    document, and `hardware` the hardware file written."""
    ended = _end(path, len(nodes), (kept, changed, dry_run), scan)
    seeded = path if changed and not (dry_run or kept) else None
    return {"report": "".join(f"{line}\n" for line in (*scan.lines, *ended)),
            "hardware": hardware, "roots": list(scan.names), "seeded": seeded,
            "kept": path if kept else None, "ports": 0, "pods": 0, "devices": 0,
            "undeclared": list(scan.undeclared) if kept else [],
            "mismatched": [_entry(one) for one in scan.mismatched], "unnamed": [],
            "probe": {"devices": []},
            "kernel": _kernel(path, scan, nodes, seeded is not None)}


def _kernel(path: str, scan: Scan, nodes: Mapping[str, Any], written: bool) -> Dict[str, Any]:
    """The `generate` document's keys in the kernel's words: the declaration at `path` and whether the
    run `written` it, each root of the scan with its owner and its nodes, each of the document's `nodes`
    with its type, its parameters and whether a scan law found it, each held port a root's hold was
    opened on, and the scan's findings (`_findings`)."""
    return {"rig": {"path": path, "written": written},
            "roots": [{"root": one.root, "owner": one.owner, "nodes": list(one.nodes)} for one in scan.held],
            "nodes": [{"node": name, "type": node.get("type"), "parameters": dict(node.get("parameters") or {}),
                       "found": name in scan.found} for name, node in nodes.items()],
            "resources": [{"root": one.root, "node": node, "port": port}
                          for one in scan.held for node, port in one.resources],
            "findings": _findings(path, scan)}


def _findings(path: str, scan: Scan) -> List[Dict[str, Any]]:
    """Each of the scan's lines as a finding, a line with the `  - ` lines under it as one, then each
    mismatch with the edit of the declaration at `path` as its alternative."""
    said: List[str] = []
    for line in scan.lines:
        if line.startswith("  - ") and said:
            said[-1] += f"\n{line}"
        else:
            said.append(line)

    edits = (Finding(one.where, _fact(one), _edit(path, one)[1:]) for one in scan.mismatched)

    return [*as_data(said), *(one.to_dict() for one in edits)]


def _end(path: str, nodes: int, state: Tuple[bool, bool, bool], scan: Scan) -> Tuple[str, ...]:
    """The lines that end the report, by the `state` of the scan (kept, changed, dry run): a kept
    declaration's (`_kept`), the file written or that a dry run would write, else that the scan
    found nothing. Each mismatch's fact and edit (`_edit`) end it in place of `next: nxs compose`."""
    kept, changed, dry_run = state
    edits = tuple(line for one in scan.mismatched for line in _edit(path, one))
    if kept:
        return _kept(path, scan.undeclared, edits)
    if changed:
        written = f"dry run: would write {path} ({nodes} node(s))" if dry_run else f"wrote {path} ({nodes} node(s))"
        return (written if dry_run or edits else f"{written}; next: nxs compose", *edits)

    return edits or ("nothing found; nothing written",)


def _kept(path: str, undeclared: Sequence[str], edits: Tuple[str, ...]) -> Tuple[str, ...]:
    """The lines that end a run against the kept declaration at `path`: what answers and it does not
    declare, then each mismatch's `edits`, else the next command."""
    lacks = (f"kept {path}; {', '.join(undeclared)} answers and is not declared — declare it in {path}, "
             f"then nxs compose",) if undeclared else ()

    return (*lacks, *edits) or (f"kept {path}; next: nxs compose",)


def _edit(path: str, one: laws.Mismatch) -> Tuple[str, str]:
    """A mismatch's line and the edit of the declaration at `path` that takes the type that answers."""
    return f"{one.where}: {_fact(one)}", f"set nodes.{one.node}.type: {one.answers} in {path}, then nxs compose"


def _fact(one: laws.Mismatch) -> str:
    """A mismatch's fact, without its place."""
    return f"MISMATCH: declared {one.type}, answers as {one.answers}"


def _entry(one: laws.Mismatch) -> Dict[str, str]:
    """A mismatch as `nxs generate --json` lists it: its place, its node, the declared type and the type
    that answers."""
    return {"link": one.where, "node": one.node, "declared": one.type, "answers": one.answers}


def served(rig, root: roots.Root, values: Mapping[str, Mapping[str, int]]) -> Dict[str, Dict[str, int]]:
    """Each node of `root`'s tree in `rig` with the rows it serves at their raw values, by row name:
    its block's report (`blocks.reported`) of what one status pass read, `values` by node and value
    name. A node that serves no row is left out."""
    view = roots.RootView(rig.graph, root, roots.tree(rig.graph, root, roots.Composition()), roots.Composition())

    def seen(name: str) -> blocks.Seen:
        own = values.get(name, {})
        at = lambda port: view.peer(name, port)
        return blocks.Seen(name, rig.graph.nodes[name].values, "read" if own else "none", own, 0, None, None, {},
                           lambda port: seen(at(port).node) if at(port) is not None else None,
                           lambda file, crc: None, False)

    out = {name: dict(blocks.reported(blocks.find(node.type, node.parameters), seen(name), node.description.rows).rows)
           for name, node in ((name, rig.graph.nodes[name]) for name in view.tree)}
    return {name: rows for name, rows in out.items() if rows}


def frozen(rig, doc) -> None:
    """Set each node of `doc`, the document of the loaded declaration `rig`, to the rows it serves
    (`served`) after one status pass of each root this machine owns, on one hold its owner's block
    opens and closes. A row no node serves stays as the document has it."""
    for root in rig.roots:
        owner = rig.graph.nodes[root.owner]
        block = blocks.find(owner.type)
        if not block.here(owner):
            continue
        composed = roots.compose(rig.graph, root)
        with contextlib.closing(block.hold(composed)) as hold:
            running = Owner(composed, hold, block.programs(composed), transient=True)
            values = running.values(running.status().record)
        for name, rows in served(rig, root, values).items():
            held = doc["nodes"][name].get("parameters") or {}
            write.set_rows(doc, name, {**held, **tokens(rig, name, rows)})


def tokens(rig, node: str, rows: Mapping[str, int]) -> Dict[str, Any]:
    """The rows `rows` the node `node` of `rig` serves at raw values, each as the declaration writes it."""
    row = rig.graph.nodes[node].description.row

    return {name: write.token(row(name), raw) for name, raw in rows.items()}


__all__ = ["PASSES_MAX", "Held", "Scan", "frozen", "lay", "outcome", "scanned", "served", "tokens", "unmastered"]
