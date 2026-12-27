# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0
"""`nxs generate`: the rig as the bench finds it, written down.

The block that owns this machine (`blocks.claiming`) starts the declaration where none stands. Each NXS
device on a USB serial port that describes its outputs is read first, with the cable to the connector its output
reaches (`generate_sweep.described`), so no connector is judged before it and the scan holds no bus of a connector
such a device drives. Every scan law of each root is asked on one hold of the root, pass after pass, until a pass
adds nothing (`generate_passes.scanned`). A new declaration is written once, and a kept one is never touched: the
run names what answers and it lacks. Every run but a dry one writes what answered to hardware.yaml
beside the declaration. Each Cyphal device a heartbeat names is read, kept and listed: a new declaration
seeds it as a node, and a run on a kept one names each it lacks (`generate_sweep.devices`). `--freeze`
writes each node of the declaration with the rows it serves after one status pass (`freeze`).
"""
from __future__ import annotations

import copy
import dataclasses
import os
import shutil
import tempfile
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

from nxs import blocks, generate_draw, generate_ran, generate_resident, laws
from nxs.personality import generate_sweep
from nxs.finding import Finding, LockRefused
from nxs.suite import generate_passes, land, release_key, schema, write

#: The comment on the type line of a node a new declaration states and the scan cannot identify.
UNVERIFIED = "unverified: the personality cannot identify its head"
#: The head of hardware.yaml, which every run but a dry one writes again.
HARDWARE_HEADER = ("# Written by `nxs generate`. What is connected:\n"
                   "# regenerate it after a re-cable, and do not hand-edit it.\n"
                   "# What you want of the rig lives in suite.yaml beside it.\n")

def generate(config_path: str, dry_run: bool = False, beside: Optional[generate_resident.Beside] = None,
             connector: Optional[str] = None) -> Dict[str, Any]:
    """Every scan law of each root of the block this machine is (`blocks.claiming`) asked, and the
    declaration at `config_path` written with what they find (`_scanned`); a dry run writes nothing.
    `beside` reads what runs beside the run, the command line's; None for nothing
    (`generate_resident.ALONE`). `connector` names the connector a described device's cable reaches, None
    for the one its output fits. Returns the report and what was written. Refused where no installed
    package claims this machine, and before any read where the host offers no connector `connector`
    (`generate_sweep.connector_named`)."""
    return _asked(config_path, dry_run, beside, connector, False)


def again(config_path: str, beside: Optional[generate_resident.Beside] = None) -> Dict[str, Any]:
    """The declaration at `config_path` written again from the rig, as `generate` writes a new one. The file
    that stands there is read no more than a missing one, and gives way to the new one where the scan
    changes the document it starts from. `nxs generate --draw` writes a file of the form before the graph
    so. Returns and refuses as `generate` does."""
    return _asked(config_path, False, beside, None, True)


def _asked(config_path: str, dry_run: bool, beside: Optional[generate_resident.Beside], connector: Optional[str],
           anew: bool) -> Dict[str, Any]:
    """The scan of `generate` over the block this machine is, `anew` over the file that stands there."""
    owner = blocks.claiming()
    if owner is None:
        raise blocks.Refused("no installed host package claims this machine", ["nxs install"])
    generate_sweep.connector_named(owner, connector)

    return _scanned(config_path, dry_run, owner, beside or generate_resident.ALONE, connector, anew)


def _stands(path: str) -> bool:
    """Whether a declaration stands at `path`: a file that is not empty."""
    return os.path.exists(path) and os.path.getsize(path) > 0


def _scanned(path: str, dry_run: bool, owner, beside: generate_resident.Beside,
             connector: Optional[str] = None, anew: bool = False) -> Dict[str, Any]:
    """The declaration at `path`, else the release key and the node of `owner`, the block this machine is, laid
    over with each device that describes its outputs and that it lacks (`generate_sweep.described`), its cable
    on `connector` where the command line names one, then with what every scan law finds until a pass adds nothing
    (`generate_passes.scanned`), after nxsd's bring-ups end, each root's bus held for the scan
    (`generate_resident`), the laws told which roots run (`laws.beside`, as `beside` reads them). A new
    declaration takes the NXS Pods on the buses no root holds besides (`_swept`)
    and what the running roots of the current generation run (`generate_ran.ran`, as `beside` reads them), and
    is written once. A kept one is never written, and a described device it lacks is said in a line. A run but
    a dry one writes what answered on the roots to hardware.yaml beside it (`_answered`), before the sweep. Each
    Cyphal device heard (`generate_sweep.devices`) is said in a line and listed, a new declaration takes it as a
    node, and a kept one that lacks it names it."""
    kept = not anew and _stands(path)
    fresh = getattr(owner, "fresh", lambda: laws.Found(owner.describe().name, owner.describe().type))()
    doc = schema.read_declaration(path) if kept else _new(fresh)
    start = copy.deepcopy(doc)
    settled = beside.settled()
    read = generate_sweep.described(fresh.node, owner, doc, connector, path, kept)
    generate_passes.lay(doc, read.lacked)
    with laws.beside(beside.running):
        scan = _first_scan(path, doc, dry_run, (*settled, *booted(owner), *read.lines))
        hardware = None if dry_run else _answered(path, _from_nothing(path, fresh, read.found, doc) if kept else doc)
    routes, held = _declared(path) if kept else ((), ())
    heard, said = generate_sweep.devices(routes, keep=not dry_run)
    scan, seeded = (scan, []) if kept else _seeded(doc, scan, fresh, owner, dry_run, heard, beside)
    declared = [_declares(held, device) for device in heard]
    scan = _heard(scan, said, heard, declared, kept)
    changed = doc != start
    _new_written(doc, path, scan, changed, dry_run, kept)
    result = generate_passes.outcome(path, scan, doc["nodes"], kept=kept, changed=changed, dry_run=dry_run,
                                     hardware=hardware)
    result["devices"] = len(seeded)
    result["probe"]["devices"] = [_device_entry(device, named) for device, named in zip(heard, declared)]

    return result


def _first_scan(path: str, doc, dry_run: bool, before: Sequence[str]) -> generate_passes.Scan:
    """What every scan law finds over `doc` until a pass adds nothing (`generate_passes.scanned`), after the
    lines `before` it: nxsd's bring-ups', the owner's boot's and each described device's."""
    scan = generate_passes.scanned(doc, lambda read: schema.parse(read, path), dry_run, generate_resident.taken)

    return scan._replace(lines=(*before, *scan.lines))


def _seeded(doc, scan: generate_passes.Scan, fresh: laws.Found, owner, dry_run: bool,
            heard: Sequence[generate_sweep.Device],
            beside: generate_resident.Beside) -> Tuple[generate_passes.Scan, List[laws.Found]]:
    """A new declaration `doc` with the NXS Pods on the buses no root holds (`_swept`), each Cyphal device
    `heard` as a node, and what the running roots run (`generate_ran.ran`): the scan, and the device nodes."""
    scan = _swept(doc, scan, fresh.node, owner, dry_run)
    seeded = generate_sweep.device_nodes(fresh.node, owner, heard, doc["nodes"])
    generate_passes.lay(doc, seeded)

    return scan._replace(lines=(*scan.lines, *generate_ran.ran(doc, beside.running))), seeded


def _heard(scan: generate_passes.Scan, said: Sequence[str], heard: Sequence[generate_sweep.Device],
           declared: Sequence[bool], kept: bool) -> generate_passes.Scan:
    """The scan with the sweep's lines, a line for each Cyphal device `heard`, and on a kept declaration a
    line for each one it lacks."""
    return scan._replace(lines=(*scan.lines, *said, *map(generate_sweep.device_line, heard),
                                *(_undeclared(device) for device, named in zip(heard, declared) if kept and not named)))


def _new_written(doc, path: str, scan: generate_passes.Scan, changed: bool, dry_run: bool, kept: bool) -> None:
    """A new declaration `doc` written to `path` with its drawing, where the scan `changed` it on a run but a
    dry one; a kept declaration is never written. It is laid over no file: one that stands there and is
    written again gives way to it."""
    if changed and not (dry_run or kept):
        save(doc, path, dict.fromkeys(scan.unverified, UNVERIFIED), anew=True)
        generate_draw.seeded(path)


def _declared(path: str) -> Tuple[List[Any], List[Any]]:
    """The routes of the NXS Pods and the Cyphal devices of the kept declaration at `path`, and its Cyphal
    devices (`personality.pods`); none where it does not load, which the scan's own lines name."""
    from nxs.personality import pods

    try:
        rig = schema.load(path)
        held = pods.devices(rig.graph, rig.roots, rig.path)
        routes = [route for spec in (*pods.of(rig), *held) for route in spec.links]
    except (ValueError, LookupError, OSError):     # a refused declaration, a type nothing describes, no file
        return [], []
    return routes, held


def _declares(held, device: generate_sweep.Device) -> bool:
    """Whether a Cyphal device of the kept declaration's `held` is `device`: by its serial pin or its route."""
    return any(spec.serial == device.node.serial or any(route.identity() == device.route.identity()
                                                        for route in spec.links) for spec in held)


def _undeclared(device: generate_sweep.Device) -> str:
    """The line of a device a kept declaration does not have, with the describe of its type."""
    return (f"{device.node.name} on {device.route.describe()} answers and is not declared — "
            f"nxs describe {device.node.name} (the node a declaration names it by)")


def _device_entry(device: generate_sweep.Device, declared: bool) -> Dict[str, Any]:
    """`device` as the `generate` document lists it under `devices`."""
    major, minor = device.node.software

    return {"route": device.route.describe(), "type": device.node.name, "serial": device.node.serial,
            "fw": f"{major}.{minor}", "declared": declared}


def booted(owner) -> Tuple[str, ...]:
    """The lines of a host `owner` whose camera connectors' buses stand nowhere
    (`HostPackage.boots_no_camera_bus`), since the boot entry that starts them has not booted: the fact and the
    next command, which takes the host's boot step for them. None for a host that states no camera connector,
    or that boots one's bus."""
    if not getattr(owner.describe().laws, "boots_no_camera_bus", lambda: False)():
        return ()

    return ("no camera bus is booted", "  - nxs compose")


def _new(fresh: laws.Found) -> Dict[str, Any]:
    """A new declaration's document: the release key and the node `fresh` of the block this machine is."""
    return {release_key.KEY: release_key.stated(), "nodes": {fresh.node: {"type": fresh.type}}}


def _swept(doc, scan: generate_passes.Scan, host: str, owner, dry_run: bool) -> generate_passes.Scan:
    """`doc` laid over with the NXS Pods on the buses no root of `owner` holds (`generate_sweep.seeded`), and
    `scan` with the sweep's lines."""
    swept, said = generate_sweep.seeded(host, owner, dry_run)
    generate_passes.lay(doc, swept)

    return scan._replace(lines=(*scan.lines, *said))


def _from_nothing(path: str, fresh: laws.Found, described: Sequence[laws.Found], kept) -> Dict[str, Any]:
    """The document a scan of the roots from nothing finds beside the kept declaration at `path`, whose document
    is `kept`, laid first with the `described` devices' nodes: what answers, whatever the declaration names. No
    bus is swept. No bus of a connector a described device drives is held, nor of one whose NXS Hub `kept` gives
    to such a device's module (`generate_passes.unmastered`), where that device is not read."""
    doc = _new(fresh)
    generate_passes.lay(doc, described)
    generate_passes.scanned(doc, lambda read: schema.parse(read, path), taken=generate_resident.taken,
                            skip=generate_passes.unmastered(schema.parse(kept, path)))

    return doc


def _answered(path: str, doc) -> str:
    """What answered, the nodes and the connections of `doc`, written to hardware.yaml beside the
    declaration at `path` under its header. Answers the file's path."""
    target = schema.hardware_path(path)
    land(target, HARDWARE_HEADER + write.render({key: doc[key] for key in ("nodes", "connections") if doc.get(key)}))

    return target


def save(doc, path: str, notes: Optional[Mapping[str, str]] = None, anew: bool = False) -> None:
    """`doc` saved with the `notes` on its nodes' type lines (`write.save`) and landed at `path` whole, through
    the root helper where this user may not write there (`suite.land`). The document is laid over a copy
    of the file in a directory of its own, so its comments stay and the file itself is written once. `anew`
    lays it over nothing: the file that stands there gives way to a new one."""
    with tempfile.TemporaryDirectory() as scratch:
        staged = os.path.join(scratch, os.path.basename(path))
        if os.path.exists(path) and not anew:
            shutil.copyfile(path, staged)
        write.save(doc, staged, notes)
        with open(staged, encoding="utf-8") as f:
            land(path, f.read())


def freeze(rig) -> List[str]:
    """Write each node of the loaded declaration `rig` with the rows it serves (`suite.write.set_rows`),
    one status pass of each root this machine owns (`generate_passes.frozen`), and with what each NXS Pod
    adopts (`_adopted`), once. Answers the lines: each node a root's pass changes with its
    rows, then the file written (`_written`), then each NXS Pod's lines. A node that refuses the
    freeze leaves the file as it is, and its lines alone are said."""
    return _freeze(rig, dry_run=False)[0]


def _freeze(rig, dry_run: bool) -> Tuple[List[str], int]:
    """The lines of the freeze of `rig` (`freeze`), writing nothing on a `dry_run`, and its status: 1 where an
    NXS Pod did not freeze, else 0."""
    doc, lines = _frozen(rig)
    adopted = list(_adopted(rig, dry_run))
    said = [line for one in adopted for line in one.lines]
    status = 0 if all(one.ok for one in adopted) else 1
    if any(one.refuses for one in adopted):
        return said, 1
    for one in adopted:
        for node, rows in one.rows.items():
            write.set_rows(doc, node, {**(doc["nodes"][node].get("parameters") or {}), **rows})
    if dry_run:
        return [*lines, f"dry run: would write {rig.path}", *said], status
    save(doc, rig.path)

    return [*lines, _written(rig), *said], status


def _frozen(rig) -> Tuple[Any, List[str]]:
    """The document of `rig` with each node set to the rows it serves, and the line of each node that
    changes (`_rows_line`)."""
    doc = schema.read_declaration(rig.path)
    before = copy.deepcopy(doc)
    generate_passes.frozen(rig, doc)
    changed = [name for name, node in doc["nodes"].items() if node != before["nodes"].get(name)]

    return doc, [_rows_line(name, doc["nodes"][name].get("parameters") or {}) for name in changed]


def _adopted(rig, dry_run: bool):
    """What each declared pod node of `rig` adopts, where its block states `freeze` (`blocks.Frozen`), in the
    declaration's order: each one no root reaches, and the Click of each one a root reaches (`_reached`). That root's
    pass wrote the pod's own rows (`_frozen`), and a Click that does not freeze refuses none of the ports' values."""
    from nxs.personality import pods

    reached = _reached(rig)
    for node in pods.of(rig):
        inside = node.name in reached
        block = blocks.find(node.module)
        if (inside and not node.sensors) or not callable(getattr(block, "freeze", None)):
            continue
        if inside:
            yield dataclasses.replace(block.freeze(dataclasses.replace(node, rows={}), dry_run), refuses=False)
        else:
            yield block.freeze(node, dry_run)


def _reached(rig) -> FrozenSet[str]:
    """The nodes of `rig` a root reaches."""
    from nxs import roots

    return frozenset(name for root in rig.roots for name in roots.tree(rig.graph, root, roots.Composition()))


def _written(rig) -> str:
    """The line of the file a freeze wrote: the camera ports frozen into it where the declaration's host
    states a camera connector, else the file."""
    host = rig.graph.host()
    block = blocks.find(host.type) if host is not None else None
    stated = getattr(getattr(block.describe(), "laws", None), "connectors", tuple)() if block is not None else ()

    return f"froze the camera ports into {rig.path}" if stated else f"froze {rig.path}"


def _rows_line(node: str, rows: Dict[str, Any]) -> str:
    """A node's line of a freeze: its name, then each row and its value."""
    return f"{node}: " + ", ".join(f"{row} {value}" for row, value in rows.items())


def document(outcome) -> dict:
    """The keys of `outcome` that the `nxs generate --json` document carries: the scan in the kernel's
    words, beside the files written or kept, its two lists and the Cyphal devices heard."""
    return {**outcome["kernel"], "hardware": outcome["hardware"], "seeded": outcome["seeded"], "kept": outcome["kept"],
            "undeclared": outcome["undeclared"], "mismatched": outcome["mismatched"], **outcome["probe"]}


def _draw(path: str, beside: Optional[generate_resident.Beside]) -> int:
    """`nxs generate --draw` of the declaration at `path` (`generate_draw.draw`), a write that fails said in
    one line: the system's, or the root helper's where sudo refuses."""
    from nxs.install.privileged import RootRefused

    try:
        return generate_draw.draw(path, beside)
    except (OSError, RootRefused) as exc:   # an unwritable path, a full disk, a sudo that refuses
        raise SystemExit(f"nxs generate: {exc}")


def cmd_generate(args, beside: Optional[generate_resident.Beside] = None) -> int:
    """`nxs generate`, its run reading what runs beside it through `beside`, the command line's; None for
    nothing (`generate`)."""
    from nxs.suite import default_config_path, stray_declaration

    config_path = getattr(args, "config", None) or default_config_path()
    stray = stray_declaration(config_path)
    if stray:
        raise SystemExit(f"nxs generate: {stray}")
    if getattr(args, "draw", False):
        return _draw(config_path, beside)
    dry_run = bool(getattr(args, "dry_run", False))
    try:
        if getattr(args, "freeze", False):
            lines, status = _freeze(schema.load(config_path), dry_run)
            print("\n".join(lines))
            return status
        result = generate(config_path, dry_run=dry_run, beside=beside, connector=getattr(args, "connector", None))
    except LockRefused:             # the tool's entry point prints it with its repair
        raise
    except blocks.Refused as exc:   # its next steps under its line, as every action prints a refusal
        raise SystemExit(Finding("", f"nxs generate: {exc}", exc.alternatives))
    except Exception as exc:        # a silent tree, an unwritable path, no owner here
        raise SystemExit(f"nxs generate: {exc}")
    if getattr(args, "json", False):
        import json

        from nxs.schemas import RELEASE
        print(json.dumps({"nxs": RELEASE, "manifest": config_path, "dry_run": dry_run, **document(result)},
                         indent=2))
        return 0
    print(result["report"], end="")

    return 0
