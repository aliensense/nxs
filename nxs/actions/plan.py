# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs compose --dry-run` and `--out DIR`: the declaration loaded, its
roots solved and its generation staged in memory, in the tool, writing
nothing, to no file of the store, to no device and to no holder. The plan
names the generation a compose would record, or the current one that
stands, then each root's image. A dry run, a rollback's too, reads each
NXS Pod whose sockets a compose would change and says what it would erase
or replace there (`losses`). `--out` reads none.
`--out DIR` writes each root's image, each image it names by its CRC-32
and the index (`compile.export`), a root whose owner runs on another
machine among them. A root this machine owns is composed at the facts its
owner's block reads here, a port whose streams a device describes at the
read the current generation keeps of that device, refused where none keeps
one since a plan is composed off no device, and each line a plan states is said. A
rollback's plan names the generation it would activate. The compose action
loads, solves and stages through the same functions (`load`, `solve`,
`stage`, `target`)."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, Optional, Sequence, Tuple

from nxs import blocks, generations, laws, root_consumers, roots, store
from nxs.personality import transports
from nxs.actions.session import Session
from nxs.finding import Finding, InfeasibleConfig
from nxs.install.offer import offer
from nxs.suite import default_config_path, schema, views
from nxs.suite.compile import Compiled, compile_roots, export
from nxs.suite.schema import DeclarationError
from nxs.version import RELEASE, git_version, parse_version

#: Where a plan's and a compose's lines go.
Say = Callable[[str], None]
#: `--rollback` with no number: the generation before the current one.
ROLLBACK_PREVIOUS = -1


def plan(session: Session, args: argparse.Namespace) -> int:
    """`nxs compose --dry-run [--out DIR] [--rollback [N]]`: 0, 1 where the declaration, the solve, a files
    law, the rollback's target or the export directory refuses (its lines said). A type the declaration names
    that nothing installed describes refuses with the `nxs install` line, whatever `--yes` answers
    (`install.offer`)."""
    if args.rollback is not None:
        return _rollback(session.say, args)
    if offer(args.config or default_config_path(), dry_run=True, say=session.say) != 0:
        return 1
    rig = load(session.say, args.config)
    compiled = _solved(rig, session.say, live=False, reads=False) if rig is not None else None
    staged = stage(rig, compiled, session.say) if compiled is not None else None
    if staged is None:
        return 1
    _generation(staged, session.say)
    for name, one in sorted(compiled.items()):
        session.say(_image_line(name, one.composed.image))
    if args.out is not None:
        return _export(compiled, args.out, session.say)

    return _said(rig, [one.composed for one in compiled.values()], args, session.say)


def losses(rig: schema.Rig, composed: Iterable[Any], resident: bool, only: Optional[str] = None,
           silent: bool = True) -> Iterator[Finding]:
    """What a compose of `rig`, or of the one pod `only` names, takes from its NXS Pods for good, a finding for each (a
    block's `would_erase`), and one for a pod that is not read where `silent`. It is the one part of a plan only the
    device knows, so the device is read, and nothing is written. The rig of another machine is that machine's to ask,
    and so is a pod behind a root of `composed` whose owner runs there. `resident` says that nxsd runs."""
    from nxs import holder_roots
    from nxs.personality import pods

    host = rig.graph.host()
    if host is None or not holder_roots.runs_here(rig, host.name):
        return
    away = {member for root in composed if not holder_roots.runs_here(rig, holder_roots.owner_node(root))
            for member in root.slices}
    tried: Dict[str, bool] = {}
    for pod in pods.of(rig):
        asked = getattr(blocks.find(pod.module), "would_erase", None)
        if callable(asked) and pod.name not in away and only in (None, pod.name):
            yield from asked(pod, resident, tried, silent)


def _said(rig: schema.Rig, composed: Iterable[Any], args: argparse.Namespace, say: Say) -> int:
    """Say the `losses` of the run `args` asks: 0, or 1 with the compose's own line where `--pod` names no device of the
    declaration."""
    only = getattr(args, "only_pod", None)
    if only is not None and only not in rig.graph.nodes:
        say(f"nxs compose: no NXS Pod named {only!r} in the declaration")
        return 1
    with store.none_made():
        for finding in losses(rig, composed, store.roots_held(), only):
            say(finding)

    return 0


def load(say: Say, config: Optional[str]) -> Optional[schema.Rig]:
    """The declaration at `config`, the run's own where None (`default_config_path`); None with its refusal
    said where none stands, it does not load or it pins an NXS Module's firmware (`pods.module_firmware_pin`),
    before any device moves."""
    from nxs.personality import pods

    path = config or default_config_path()
    if not declared(path):
        say(Finding("", f"no declaration at {path}", ["nxs generate"]))
        return None
    try:
        rig = schema.load(path)
    except DeclarationError as refused:
        say(str(refused))
        return None
    pinned = pods.module_firmware_pin(rig.graph)
    if pinned is not None:
        say(Finding("nxs compose", pinned))
        return None

    return rig


def declared(config: Optional[str]) -> bool:
    """Whether a declaration stands at `config`, the run's own where None (`default_config_path`): a file that
    holds anything."""
    path = Path(config or default_config_path())

    return path.is_file() and path.stat().st_size > 0


def solve(rig: schema.Rig, say: Say) -> Optional[Dict[str, Compiled]]:
    """Every root of `rig` compiled (`compile.compile_roots`) at the facts read on this machine (`here`), a device
    that describes a port's streams read from the device, by its name, each line its plans state said; None with
    the laws' or the kernel's refusal said, each refusal with its ways out."""
    return _solved(rig, say, live=True)


def _solved(rig: schema.Rig, say: Say, live: bool, reads: bool = True) -> Optional[Dict[str, Compiled]]:
    """`solve`, a describing device read from the device where `live`, else from the current generation's copy,
    and where it keeps none from the device where `reads` (`here`)."""
    try:
        compiled = compile_roots(rig, here(rig, live, reads))
    except InfeasibleConfig as refused:
        say(str(refused))
        return None
    except blocks.Refused as refused:
        say("\n".join(Finding(one.where, one.fact, one.alternatives) for one in (refused, *refused.also)))
        return None
    for line in (line for one in compiled.values() for line in one.composed.lines):
        say(line)
    for finding in views.findings(rig):
        # A declared value its block does not take here: the plan runs without it, so nobody else says so.
        say(finding)

    return compiled


def here(rig: schema.Rig, live: bool = False, reads: bool = True) -> Dict[Tuple[str, str], roots.Composition]:
    """The composition of each root of `rig` that has consumers and whose owner runs on this machine, by its owner
    and name: the facts the owner's block reads here (its `facts`), and on a port whose streams a device describes
    that device's read (`_described`, `live`, `reads`). A root another machine owns states none of the owner's
    facts."""
    stated = {}
    for root in rig.roots:
        owner = rig.graph.nodes[root.owner]
        block = blocks.find(owner.type)
        read = getattr(block, "facts", None)
        view = roots.RootView(rig.graph, root, roots.tree(rig.graph, root, roots.Composition()), roots.Composition())
        facts = read() if callable(read) and root_consumers.drawn(view) and block.here(owner) else None
        found = _described(rig, root, view, live, reads)
        if facts is not None or found:
            stated[(root.owner, root.name)] = roots.Composition(facts={**(facts or {}), **found})

    return stated


def _described(rig: schema.Rig, root: roots.Root, view: roots.RootView, live: bool,
               reads: bool = True) -> Dict[str, str]:
    """The root facts of the device that describes the streams of `root`'s port, where the port draws no camera
    (`solve.describer`): read from the device over its routes where `live`, else the read the current generation
    keeps (`describing.kept`), else, where `reads`, from the device. {} for any other port. A dry run reads no
    streams (`reads` false), so where no generation keeps a read it refuses the port (`blocks.Refused`), naming the
    compose that reads the device. A host without the camera family draws no camera, and so no describer."""
    from nxs import packages
    from nxs.personality import _libnxs_device

    if _libnxs_device.CAMERA_FAMILY not in packages.families():
        return {}

    return _camera_described(rig, root, view, live, reads)


def _camera_described(rig: schema.Rig, root: roots.Root, view: roots.RootView, live: bool,
                      reads: bool) -> Dict[str, str]:
    """`_described` on a host the camera family is installed on."""
    from nxs.camera import describing
    from nxs.camera.port import PortView
    from nxs.camera.solve import describer
    from nxs.personality import pods

    port = PortView.of(view)
    who = describer(view, port)
    if who is None or any(link.camera is not None for link in port.links):
        return {}
    now = None if live else generations.current()
    name = describing.KEPT.format(root=root.name)
    found = describing.kept({name: now.path / name} if now is not None and (now.path / name).is_file() else {},
                            root.name)
    where = f"{root.owner}.{root.port}"
    if found is None and not reads:
        raise blocks.Refused(f"{where}: {who} describes its streams, and a dry run does not read it for them",
                             ["nxs compose"], where=where)
    if found is None:
        device = next((pod for pod in pods.of(rig) if pod.name == who), schema.PodSpec(name=who, module="", links=[]))
        found = describing.read(device, where, transports.open_cyphal)

    return found.facts()


def stage(rig: schema.Rig, compiled: Dict[str, Compiled], say: Say) -> Optional[generations.Staged]:
    """The generation of `rig` and its `compiled` roots with the files its files laws lay, held in memory,
    each line a law refuses said; None with the refusal said where a law refuses the declaration."""
    try:
        gathered = laws.files_of(rig.graph, {name: one.composed for name, one in compiled.items()})
    except InfeasibleConfig as refused:
        say(str(refused))
        return None
    for refused in gathered.refused:
        say(refused.line)
    report = Path(schema.hardware_path(rig.path))

    return generations.stage(Path(rig.path).read_bytes(), report.read_bytes() if report.is_file() else None,
                             compiled, git_version(), files=gathered.files)


def target(say: Say, rollback: int) -> Optional[generations.Generation]:
    """The generation `--rollback` names, the one before the current for ROLLBACK_PREVIOUS; None with its
    refusal said where none is current, none is kept by that number, or an earlier release recorded it
    (`_foreign`)."""
    now = generations.current()
    if now is None:
        say(generations.left_behind("nxs") or Finding("nxs", "no generation to roll back from", ["nxs compose"]))
        return None
    kept = generations.every()
    found = (generations.before(now) if rollback == ROLLBACK_PREVIOUS
             else next((one for one in kept if one.id == rollback), None))
    refused = generations.earlier(generation=now) or (
        _foreign(found) if found is not None else _missing(now, rollback, kept))
    if refused is not None:
        say(f"nxs: {refused}")
        return None

    return found


def _foreign(generation: generations.Generation) -> Optional[str]:
    """The line of `generation` where an earlier release recorded it. Its images fit that release's tool: this one counts
    a port's frames at another place of the bring-up and lays the frame library elsewhere, so a rollback would park the
    port half-way. Every other reader takes such a generation as long as its layout reads, since a host just updated
    runs on one until its first compose."""
    recorded = generation.record().get("release")
    if recorded is not None and parse_version(recorded)[:2] < parse_version(RELEASE)[:2]:
        return generations.earlier_line(generation)

    return generations.earlier(generation=generation)


def _missing(now: generations.Generation, rollback: int, kept: Sequence[generations.Generation]) -> str:
    if rollback == ROLLBACK_PREVIOUS:
        return f"no generation before {now.id} to roll back to"

    return f"no generation {rollback} (kept: {', '.join(str(one.id) for one in kept)})"


def _rollback(say: Say, args: argparse.Namespace) -> int:
    """The plan of a rollback: the generation it would activate, its declaration's hash, each root's image."""
    found = target(say, args.rollback)
    if found is None:
        return 1
    say(f"generation {found.id} would be activated, its declaration "
        f"{(found.record().get('declaration') or {}).get('sha256', '')[:8]}")
    for name in found.roots():
        say(_image_line(name, found.root(name).image))
    try:
        rig = schema.load(str(found.declaration_file()))
    except (OSError, DeclarationError) as refused:
        say(Finding(f"generation {found.id}", f"its declaration does not read: {refused}",
                    ["nxs describe --generations"]))
        return 1

    return _said(rig, [found.root(name) for name in found.roots()], args, say)


def _generation(staged: generations.Staged, say: Say) -> None:
    """The generation a compose of `staged` would record, with the one that runs, or the one the compose compares
    against that stands where it holds the same: the generation that waits for the boot a compose stopped for,
    else the current one (`generation.record`)."""
    now = generations.current()
    if generations.same(staged, compared := generations.waiting() or now):
        say(f"generation {compared.id} would stand: the declaration did not change")
        return
    number = max([one.id for one in generations.every()], default=0) + 1
    say(f"generation {number} would be recorded" + (f" (generation {now.id} runs)" if now is not None else ""))


def _image_line(name: str, image: bytes) -> str:
    return f"{name}: graph image {len(image)} B, sha256 {hashlib.sha256(image).hexdigest()[:16]}"


def _export(compiled: Dict[str, Compiled], out: str, say: Say) -> int:
    """The compiled roots written into `out`, each path said: 0, 1 where the directory cannot be written."""
    try:
        written = export(compiled, Path(out))
    except OSError as refused:
        say(f"nxs compose: {out}: {refused.strerror or refused}")
        return 1
    for path in written:
        say(str(path))

    return 0


__all__ = ["ROLLBACK_PREVIOUS", "declared", "load", "plan", "solve", "stage", "target"]
