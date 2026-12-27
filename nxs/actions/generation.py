# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs compose` and `nxs compose --rollback [N]`: a generation recorded
and activated by a session's holder. On a camera host a compose first
makes the system declaration's directory for its group where it does not
stand (`suite.declaration_directory`). A compose offers an install for a
type nothing describes, loads the declaration, solves it and records it
(`record`, `nxs.actions.plan`); a declaration that records what the
current generation holds records nothing, and the current one stands.
Under nxsd the tool records, and nxsd is handed the generation's number
alone. A compose records a generation of the host's own declaration alone
(`keeps`): the tool realizes another file `-c` names from a generation it
stages aside for the run, in a holder of its own. The holder then activates the generation: each root that moved
runs, one line each, with the line of each resource its bring-up left
down as `nxs up` says them (`nxs.actions.roots.say_ended`), and each root step its
programs stated goes to the session, which takes it or prints it. A root
that stopped for a boot runs again, moved or not, so a compose of no change
takes its root steps again. A root whose owner runs on another machine is
refused, unless the command line names a route to one device and the root's
owner, the one owner of the roots that run elsewhere, has a block that
delivers a root over a route (`deliver`): the compose hands that block the
root of the generation and its route. Each
node no root reaches is then brought to the generation by its block's
`converge`, in the declaration's order, then each NXS Pod a root here
reaches whose link is up, inside that root's bus hold, as its Click's
personality lands nowhere else, and each Cyphal device after them
by its registers (`nxs.personality.cyphal_devices.step`). Before the roots the host takes its own step of
its boot entry (`roles.entry_change`): `--fdt PATH` names the base device
tree the generated entry boots, refused where no file stands there, and a
generated entry that booted with no camera bus stops the compose. A device
that describes a root's streams runs the graph it stores: compose reads it
and sends it nothing. `--pod NAME` converges the
one node no root reaches or the one device that NAME names and activates
no root. A rollback
activates an earlier generation, a root that runs elsewhere delivered over
the command's route as a compose delivers it. A dry run is the plan's, and takes no
holder."""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import functools
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Tuple

from nxs import _libnxs_context as context
from nxs import blocks, generations, holder, holder_resident, holder_roots, owner
from nxs.actions import plan, resident, roots
from nxs.actions.session import Session
from nxs.finding import Finding
from nxs.install.offer import offer
from nxs._generated_constants import CyphalDefaults
from nxs.records import graph as rg
from nxs.records.describer import DEVICE
from nxs.roots import resources
from nxs.suite import declaration_directory, default_config_path, schema

#: The line the host's own step stops on for the next boot, after its head.
REBOOT_NEEDED = "reboot needed"
#: Each transport of the route flags, with the flag that names its device and the route that flag gives.
_ROUTES: Dict[str, Tuple[str, Callable[[argparse.Namespace], Dict[str, Any]]]] = {
    "i2c": ("bus", lambda args: {"bus": args.bus, "address": args.addr}),
    "cyphal-serial": ("port", lambda args: {"port": args.port, "baud": getattr(args, "baud", None)}),
    "cyphal-can": ("port", lambda args: {"iface": args.port, "node_id": CyphalDefaults.DEFAULT_NODE_ID
                                         if getattr(args, "remote_node_id", None) is None else args.remote_node_id})}


def compose(session: Session, args: argparse.Namespace) -> int:
    """`nxs compose [--dry-run [--out DIR]] [--rollback [N]] [--pod NAME] [--yes]`: the worst status of the
    generation's roots, 1 where the offer, the declaration, the solve, a files law, the generation
    `args.generation` names, the rollback's target, a root's pin or the pod `--pod` names refuses, 2 for `--out`
    with no dry run (each refusal said)."""
    if args.out is not None and (not args.dry_run or args.rollback is not None):
        session.say("nxs compose: --out writes a dry run's images: it takes --dry-run and no --rollback")
        return roots.REFUSED
    if args.dry_run:
        return plan.plan(session, args)
    if args.rollback is not None:
        return _rollback(session, args.rollback, route(args))
    generation = _recorded(session, args)
    if generation is None:
        return roots.FAILED
    try:
        return realize(session, generation, args)
    finally:
        if getattr(args, "generation", None) is None:
            # It recorded the generation itself: nothing else settles it.
            settle(generation)


def settle(recorded: generations.Generation) -> None:
    """The store after the compose that recorded `recorded` ended: the last kept where its activation named it
    current or its stop for the host's reboot named it to wait (`generations.collect`), else without it. A
    generation nothing activated, as `--pod` records and as a compose nxsd refuses leaves, is no rollback's
    target and pushes no kept one out."""
    base = recorded.path.parent
    if recorded in (generations.current(base), generations.waiting(base)):
        generations.collect(store=base)
    else:
        generations.discard(recorded)


@contextlib.contextmanager
def settling(recorded: generations.Generation, fdt: Optional[str]) -> Iterator[None]:
    """The tool's side of the compose with `fdt` that recorded `recorded`, which the `with` body runs at nxsd or in
    this process: the store settled after it (`settle`). nxsd may have stopped inside the request, or Ctrl-C ended
    the body before nxsd heard of the step's end. So the host is asked here too, as `_install_entry` asks it: where
    its boot entry lacked the change before the body and holds it after, `recorded` is named to wait first."""
    lacked = _entry_lacks(fdt)
    try:
        yield
    finally:
        base = recorded.path.parent
        try:
            if lacked and generations.waiting(base) != recorded and not _entry_lacks(fdt):
                generations.wait(recorded.id, base)
        finally:
            settle(recorded)


def _entry_lacks(fdt: Optional[str]) -> bool:
    """Whether the boot entry of this machine's host lacks what a compose with `fdt` wants of it (`roles.stands`),
    false where no host package claims the machine."""
    from nxs.discovery import hosts

    package = hosts.claiming()
    if package is None:
        return False
    from nxs.host import roles

    return not roles.stands(package, fdt)


def realize(session: Session, generation: generations.Generation, args: argparse.Namespace) -> int:
    """`generation` activated by the session's holder, the host's own entry step taken once the activation checked
    the generation and before it names it current (`_activate`), or with `--pod NAME` the one node or device NAME
    names converged: the worst status of what ran."""
    pod = getattr(args, "only_pod", None)
    if pod is not None:
        return _one_pod(session, generation, pod)
    fdt = getattr(args, "fdt", None)

    return _activate(session, generation, route(args), lambda: _entry(session, fdt, generation))


def route(args: argparse.Namespace) -> Optional[schema.LinkSpec]:
    """The route to one device the command line names: `-t i2c` with `-b`, `-t cyphal-serial` or `-t cyphal-can`
    with `-p`, a flag's environment default counted (`_ROUTES`). None where it names none."""
    transport = getattr(args, "transport", None)
    named = _ROUTES.get(transport)
    if named is None or not getattr(args, named[0], None):
        return None

    return schema.LinkSpec(transport=transport, **named[1](args))


def keeps(args: argparse.Namespace) -> bool:
    """Whether a compose of `args` records its generation: the run's own declaration, and a `-c` that names the
    host's own (`suite.host_config_path`). The daemon runs no other file, so a compose of one records none."""
    import os

    from nxs.suite import host_config_path

    return args.config is None or os.path.abspath(args.config) == os.path.abspath(host_config_path())


def record(say: Callable[[str], None], args: argparse.Namespace) -> Optional[generations.Generation]:
    """The generation of the declaration `args.config` names (the run's own where None), recorded and not yet
    current, until its compose ends (`settle`), once the install of the types it names that nothing describes
    is offered (`install.offer`); the one it compares against where it holds the same, its line said: the
    generation that waits for the boot a compose stopped for, else the current one; None with the refusal
    said where the offer, the declaration, the solve or a files law refuses. A device that describes a port's
    streams is read here, before the settle (`plan.here`). The system declaration's directory is made first
    where the run reads that declaration and the directory does not stand (`suite.declaration_directory`), its
    line said."""
    return record_aside(say, args, None)


def record_aside(say: Callable[[str], None], args: argparse.Namespace,
                 store: Optional[Path]) -> Optional[generations.Generation]:
    """`record` into `store`, a store of the run's own, where it is not None: the generation of a declaration
    the host does not keep (`keeps`), which the machine's store never holds."""
    staged = _staged(say, args)
    if staged is None:
        return None
    if store is not None:
        staged = dataclasses.replace(staged, store=store)
    # Before the reboot a compose stopped for, the generation that waits for it is the last one composed.
    now = generations.waiting(staged.store) or generations.current(staged.store)
    if generations.same(staged, now):
        say(f"generation {now.id} stands: the declaration did not change")
        return now

    return generations.commit(staged, current=False)


def _staged(say: Callable[[str], None], args: argparse.Namespace) -> Optional[generations.Staged]:
    """The generation the declaration `args` names stages, None with the refusal said where the offer, the
    declaration, the solve or a files law refuses."""
    if not _offered(say, args):
        return None
    rig = plan.load(say, args.config)
    compiled = plan.solve(rig, say) if rig is not None else None

    return plan.stage(rig, compiled, say) if compiled is not None else None


def _offered(say: Callable[[str], None], args: argparse.Namespace) -> bool:
    """Whether the declaration `args` names goes on to its solve: an fdt this host boots, the system
    declaration's directory made where it does not stand, and the install of the types it names offered."""
    if (refused := _fdt_refusal(getattr(args, "fdt", None))) is not None:
        say(refused)
        return False
    if (made := declaration_directory(args.config or default_config_path())) is not None:
        say(made)

    return offer(args.config or default_config_path(), assume_yes=bool(args.yes), say=say) == 0


def _entry(session: Session, fdt: Optional[str], generation: Optional[generations.Generation] = None) -> int:
    """The host's own step of its boot entry, before any root's (`roles.entry_change`): done where it changes nothing
    and none waits, the reboot once the session took its root step (`_install_entry`), where this boot wrote the entry
    it wants, and where a generation waits for the next boot (`generations.waits_here`), else the step's status. A stop
    for the reboot names `generation` to wait for it, in the place of the one that waited; a compose with no generation
    (`unbooted`) names none. Failed, its refusal said, where the entry booted and no camera bus came up, or the camera
    kernel package it needs is missing."""
    from nxs.discovery import hosts
    from nxs.finding import InfeasibleConfig

    package, change = hosts.claiming(), None
    if package is not None:
        from nxs.host import roles

        try:
            change = roles.entry_change(package, fdt)
        except InfeasibleConfig as refused:
            session.say(Finding("", f"host: {refused.reason}", refused.alternatives))
            return roots.FAILED
        if change is not None and roles.lacked(change):
            return _install_entry(session, package, change, fdt, generation)
    waits = _waits(package, change)
    if not waits and (generation is None or not generations.waits_here(generation.path.parent)):
        return roots.DONE
    if generation is not None:
        session.holder.wait(generation)

    return _reboot(session, generation, waits)


def _install_entry(session: Session, package: Any, change: Any, fdt: Optional[str],
                   generation: Optional[generations.Generation]) -> int:
    """The root step that installs `change`, the entry's change for `fdt`, taken by the session: the reboot once
    done, else the step's status. However the step ends, by an exception too, `generation` is named to wait before
    anything is said or run where the step is done, as the reboot is then asked, or the entry stands
    (`roles.stands`, the change asked again), as the next boot boots it."""
    from nxs.host import roles

    stepped = None
    try:
        stepped = roots.step_taken(session, roles.entry_step(change))
    finally:
        if generation is not None and (stepped == roots.DONE or roles.stands(package, fdt)):
            session.holder.wait(generation)

    return stepped if stepped != roots.DONE else _reboot(session, generation, change.lines)


def _waits(package: Any, change: Any) -> List[str]:
    """A line for each path the entry change `change` wants that waits for the next boot, none for no change."""
    if change is None:
        return []
    from nxs.host import roles

    verdicts = roles.judged(package, change)

    return [f"{path} waits for the next boot" for path, taken in verdicts.items() if taken is False]


def _reboot(session: Session, generation: Optional[generations.Generation], lines: Iterable[str]) -> int:
    """The stop of the host's own step for the next boot, once `generation` waits for it: the sets end from the root
    each port runs (`_live`), as no root moves, then `lines` are said, and `host: reboot needed` last, since a person
    who reads it may cut the power."""
    if generation is not None:
        _end_sets(generation, _live(session))
    for line in (*lines, REBOOT_NEEDED):
        session.say(f"host: {line}")

    return roots.REBOOT


def unbooted(session: Session, args: argparse.Namespace) -> Optional[int]:
    """`nxs compose` where no declaration stands at the path the run reads (`plan.declared`) and the host of this
    machine boots none of its camera connectors' buses (`HostPackage.boots_no_camera_bus`): the host's own step
    of its boot entry (`_entry`), its status. `--fdt` is refused first where it names no device tree on the
    machine, and the system declaration's directory is made as `record` makes it, so the declaration can be
    written there before the reboot. None where a declaration stands, where a bus stands or the host states no
    connector, and where the host stages nothing for its buses, which is said in one line: the declaration's
    load then refuses, naming `nxs generate`."""
    from nxs.discovery import hosts

    package = hosts.claiming()
    if plan.declared(args.config) or package is None or not package.boots_no_camera_bus():
        return None
    fdt = getattr(args, "fdt", None)
    if (refused := _fdt_refusal(fdt)) is not None:
        session.say(refused)
        return roots.FAILED
    if (made := declaration_directory(args.config or default_config_path())) is not None:
        session.say(made)
    status = _entry(session, fdt)
    if status != roots.DONE:
        return status
    session.say(f"host: no camera bus is booted, and the {package.name} host stages no boot change for its buses")

    return None


def _fdt_refusal(fdt: Optional[str]) -> Optional[Finding]:
    """The refusal of `--fdt` naming `fdt` on this machine's host (`roles.fdt_refusal`), None for none: a
    compose that names no fdt reads no host package."""
    if fdt is None:
        return None
    from nxs.discovery import hosts
    from nxs.host import roles

    package = hosts.claiming()

    return roles.fdt_refusal(package, fdt) if package is not None else None


def _recorded(session: Session, args: argparse.Namespace) -> Optional[generations.Generation]:
    """The kept generation `args.generation` names, which the tool recorded before it sent the request;
    `record`'s where it names none. None with its line said where no generation of that number is kept."""
    number = getattr(args, "generation", None)
    if number is None:
        return record(session.say, args)
    found = next((one for one in generations.every() if one.id == number), None)
    if found is None:
        session.say(Finding("nxs", f"no generation {number} is kept", ["nxs compose"]))

    return found


def _rollback(session: Session, rollback: int, routed: Optional[schema.LinkSpec]) -> int:
    """The generation `--rollback` names activated, a root that runs elsewhere delivered over `routed` (`_activate`),
    its line said where every root ended done. While a generation waits for the next boot (`generations.waits_here`) it
    ends on that reboot and moves nothing, since that boot runs the generation that waits; read here, under the action
    lock, so a compose that ran before it has named its own."""
    if generations.waits_here():
        session.say(f"host: {REBOOT_NEEDED}")
        return roots.REBOOT
    found = plan.target(session.say, rollback)
    if found is None:
        return roots.FAILED
    status = _activate(session, found, routed)
    if status == roots.DONE:
        session.say(f"generation {found.id} activated")

    return status


class _Stopped(Exception):
    """The status a step before an activation stops it on."""

    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status


def _activate(session: Session, generation: generations.Generation, routed: Optional[schema.LinkSpec] = None,
              entry: Optional[Callable[[], int]] = None) -> int:
    """`generation` activated by the session's holder, each root here that stopped for a boot and did not run
    brought up again, then each pod node converged (`_converge`): the worst status of its roots and of those
    nodes, each said. A root that runs elsewhere is delivered over the command's route `routed` where the roots
    that run elsewhere have one owner, which one route reaches (`_elsewhere`). Failed, with each pin's line said
    and the current generation left, where a root's pin refuses the activation (`holder_roots.PinRefused`). An
    activation undoes every set: what a set keeps outside a root's image ends (`_end_sets`) once the holder
    takes the generation and before it moves, so a refused activation ends none. A compose's step of the host's
    own entry, `entry`, runs there first: a refused generation changes no boot entry, and a status of it other
    than done ends the activation with nothing moved. A step whose entry landed named the generation to wait for the
    boot that needs it (`_entry`); one printed or failed keeps no generation."""
    def before() -> None:
        # A change of the host's own entry boots first: the roots come up on the entry it installs.
        if entry is not None and (status := entry()) != roots.DONE:
            raise _Stopped(status)
        _end_sets(generation)

    try:
        ended = session.holder.activate(generation, before)
    except holder_roots.PinRefused as refused:
        for finding in refused.findings:
            session.say(finding)
        return roots.FAILED
    except _Stopped as stopped:
        return stopped.status
    reads = session.holder.read()
    tried = _up_again(session, generation, reads, ended)
    if len({read.owner for read in reads.values() if not read.here}) > 1:
        routed = None
    status = roots.worst([_ends(session, generation, name, reads.get(name), ended.get(name), routed)
                          for name in generation.roots()])

    return roots.worst([tried, status, _converge(session, generation), _cyphal(session, generation)])


def _up_again(session: Session, generation: generations.Generation, reads: Mapping[str, holder.RootRead],
              ended: Dict[str, Any]) -> int:
    """Each root of `generation` the activation did not run and whose last bring-up stopped brought up again: one that
    waits for a boot takes the root steps that boot needs again, its end put into `ended`, and a refused one is tried
    once more (`_retried`), as `describe` promises under its refusal. A parked root stays parked. The worst status of
    those tried once more."""
    tried = []
    for name in generation.roots():
        verdict = _verdict(reads.get(name)) if name not in ended else None
        if verdict == context.Verdict.REBOOT:
            ended[name] = session.holder.up(name)
        elif verdict == context.Verdict.REFUSED:
            tried.append(_retried(session, generation, name, reads))

    return roots.worst(tried)


def _retried(session: Session, generation: generations.Generation, name: str,
             reads: Mapping[str, holder.RootRead]) -> int:
    """The refused root `name`, whose image this command did not move, brought up once more and its end said: its
    status, but done where it is refused again. That failure is older than the command, and a script that composes
    another port's change goes on. The root is left with one line where a program holds one of its links, as `nxs up`
    leaves it (`roots.claimed`), and where another try may stop the streams of other roots (`_beside`)."""
    composed = generation.root(name)
    if not session.resident and (held := roots.claimed(name, composed)) is not None:
        session.say(held)
        return roots.DONE
    if running := _beside(composed, name, reads):
        session.say(Finding(name, f"refused at {reads[name].owner}'s own step, and another try may stop the streams of "
                                  f"{' and '.join(running)}", [f"nxs up {name}"]))
        return roots.DONE
    status = roots.say_ended(session, generation, name, name, session.holder.up(name), "bring-up", True)

    return roots.DONE if status == roots.FAILED else status


def _beside(composed: Any, name: str, reads: Mapping[str, holder.RootRead]) -> List[str]:
    """The roots that run beside the root `name` (`composed`), whose streams another bring-up of it may stop: the
    host's own step refused it, and that step may stop a service every port reads through. None for any other root."""
    read = reads.get(name)
    if _verdict(read) != context.Verdict.REFUSED or _refused_by(composed, name, read) != read.owner:
        return []

    return [other for other, one in reads.items()
            if _verdict(one) in (context.Verdict.UP, context.Verdict.DEGRADED)]


def _refused_by(composed: Any, name: str, read: holder.RootRead) -> Optional[str]:
    """The node whose step refused the last bring-up of the root `name` (`composed`). None where the root keeps no
    report of a refusal, as after a boot: an empty report names the block 0, which is the host's."""
    if read.snapshot is None or read.snapshot.last.rc == 0:
        return None

    return next((row.name for row in rg.read_image(composed.image, name).blocks
                 if row.block == read.snapshot.last.block), None)


def _live(session: Session) -> Callable[[str], Any]:
    """The reader of the root each port runs: the holder's (`Holder.live`) where it loaded a generation, else, as
    in a compose's own process, the current generation's root at the values a set chose (`_chosen`), read from
    the store with no bus opened, since the running boot may lack the generation's buses."""
    current = generations.current()
    if session.holder.generation is not None or current is None:
        return session.holder.live
    try:
        rig = schema.load(str(current.declaration_file()))
    except schema.DeclarationError:
        return session.holder.live

    return lambda port: _chosen(current, rig, port)


def _chosen(current: generations.Generation, rig: schema.Rig, port: str) -> Optional[Any]:
    """The root `port` of `current` composed at the followed values a set chose (`holder_roots.chosen_moved`), at
    the generation's image of them, as a load hands it: None where no set chose one, where the generation holds no
    image of them, and where that root does not compose here, as the holder's `live` answers for it."""
    moved = holder_roots.chosen_moved(current, rig, current.root(port), {})
    try:
        image = current.image_at(port, moved) if moved else None
    except LookupError:
        image = None
    if image is None:
        return None
    try:
        return holder_roots.variant_root(rig, port, moved, image)
    except (Exception, SystemExit):
        # The holder keeps this failure as the root's finding (`Holder._give_variant`): it runs no variant.
        return None


def _end_sets(generation: generations.Generation, live: Callable[[str], Any] = lambda _port: None) -> None:
    """End what a set keeps outside its root's image: each block of the current generation's declaration, else
    of `generation`'s, that states `end_sets` is handed the current generation, whose roots it writes again, and
    `live`, the reader of the root a port runs where the roots do not move next (`Holder.live`). Where
    the current declaration no longer loads (`DeclarationError`), as one whose image runs at another value, the
    blocks come from `generation`'s."""
    current = generations.current() or generation
    try:
        rig = schema.load(str(current.declaration_file()))
    except schema.DeclarationError:
        rig = schema.load(str(generation.declaration_file()))
    found = (blocks.find(node.type) for node in rig.graph.nodes.values())
    for block in {id(block): block for block in found if block is not None}.values():
        ended = getattr(block, "end_sets", None)
        if ended is not None:
            ended(current, live)


def _one_pod(session: Session, generation: generations.Generation, name: str) -> int:
    """`compose --pod NAME`: the pod node that `name` names brought to `generation` by its block's `converge`,
    one a root reaches once its link is up (`_reached`), and no root activated. Failed, its line said, where no
    such pod is declared."""
    pods = [node.name for node, _block in _convergent(generation)] + [
        node.name for node, block, _root in holder_resident.reached(generation) if hasattr(block, "converge")]
    if name not in pods and not _devices(generation, name):
        session.say(f"nxs compose: no NXS Pod named {name!r} in the declaration")
        return roots.FAILED

    return roots.worst([_converge(session, generation, name), _cyphal(session, generation, name)])


def _convergent(generation: generations.Generation):
    """Each pod node of `generation`'s declaration that no root reaches whose block states `converge`, with its
    block, in the declaration's order."""
    return ((node, block) for node, block in holder_resident.unreached(generation) if hasattr(block, "converge"))


def _converge(session: Session, generation: generations.Generation, only: Optional[str] = None) -> int:
    """Each pod node of `generation`'s declaration that no root reaches, or the one `only` names, brought to it
    by its block's `converge` in the declaration's order, its lines said by the block: done, else failed where
    one refuses, every pod tried. Then each pod a root here reaches (`_reached`). The blocks share the run's
    serials (`seen`), so a second pod that answers with one board's serial is refused before it writes. A device
    that describes a root's streams (`_describing`) is sent nothing, its one line said: it runs the graph it
    stores, which the declaration does not hold."""
    seen: Dict[str, str] = {}
    status = roots.DONE
    describing = _describing(generation)
    for node, block in _convergent(generation):
        if only not in (None, node.name):
            continue
        if node.name in describing:
            session.say(f"{node.name}: describes the streams of {describing[node.name]} and runs its own graph; "
                        f"compose sends it nothing")
            continue
        view = generations.View.of(generation, node.name, block.family)
        if block.converge(node, view, session.say, False, seen) != 0:
            status = roots.FAILED

    return roots.worst([status, _reached(session, generation, seen, only)])


def _reached(session: Session, generation: generations.Generation, seen: Dict[str, str],
             only: Optional[str] = None) -> int:
    """Each pod node a root here reaches whose block states `converge`, or the one `only` names, brought to
    `generation` by that `converge` once the resource it stands behind is up, inside the root's bus hold
    (`Holder.holding`). A root this holder does not hold, as a `--pod` run with no nxsd meets, is judged by
    its stored Context and held by no one. Under nxsd the bring-ups those roots have in hand end first
    (`resident.brought_up`), as after a start of the machine. Its root's schedule flashes the pod, so a build
    that drifted is refused, not flashed (`scheduled`). A pod whose resource is not up is left, its one line said, and the one
    `only` names is refused. A root whose owner runs on another machine, as the declaration places it
    (`holder_roots.elsewhere`), is not reached, whatever this machine's stored Context of it reads, and the pod
    `only` names behind one is refused, naming the root. Done, else failed where one refuses, every pod tried."""
    status = roots.DONE
    away = holder_roots.elsewhere(generation)
    reached = list(holder_resident.reached(generation))
    behind = {root for node, block, root in reached if not _passed_over(node.name, block, root in away, only)}
    reads = (resident.brought_up(session.holder, sorted(behind), session.say) if session.resident
             else session.holder.read())
    for node, block, root in reached:
        if only == node.name and root in away:
            session.say(Finding(node.name, f"it stands in the root {root}, whose owner {away[root]} runs on another "
                                           f"machine, and --pod converges an NXS Pod a root here reaches",
                                ["nxs compose"]))
            return roots.REFUSED
        if _passed_over(node.name, block, root in away, only):
            continue
        status = roots.worst([status, _land(session, generation, seen, (node, block, root), reads, only)])

    return status


def _passed_over(name: str, block: Any, away: bool, only: Optional[str]) -> bool:
    """Whether `_reached` passes over the pod `name`: `only` names another, its block states no `converge`, or
    its root's owner runs on another machine (`away`)."""
    return only not in (None, name) or not hasattr(block, "converge") or away


def _land(session: Session, generation: generations.Generation, seen: Dict[str, str], reached: Tuple[Any, Any, str],
          reads: Mapping[str, holder.RootRead], only: Optional[str]) -> int:
    """The pod of `reached` (its node, its block and the root that reaches it) brought to `generation` by its
    block's `converge`, which takes the root's bus hold (`_bus`) around what it writes: done, else failed.
    A pod whose resource is not up is left, its one line said: refused where `only` names it, else done. A bus
    hold that is not taken, as another program's hold past the wait leaves it, fails the pod alone, its one
    line said."""
    (node, block, root), read = reached, reads.get(reached[2])
    record = context.read(root) if read is None else read.record
    resource, up = _behind(generation.root(root), record, node.name)
    if not up:
        # The line of a port that waits for a boot stands already, and it is all there is for a pod with no Click.
        if only is not None or node.sensors or not _boots_first(record):
            session.say(Finding(node.name, f"its link {resource} is not up, so compose lands no personality on it",
                                [_raises(generation.root(root), root, record, reads)]))
        return roots.REFUSED if only is not None else roots.DONE
    view = generations.View.of(generation, node.name, block.family)
    try:
        ended = block.converge(node, view, session.say, False, seen, scheduled=True,
                               within=functools.partial(_bus, session, root, read))
    except blocks.Busy as busy:
        session.say(Finding(node.name, f"compose could not hold the bus of its root {root} ({busy}), so it lands no "
                                       f"personality on it", ["nxs compose"]))
        return roots.FAILED

    return roots.DONE if ended == 0 else roots.FAILED


@contextlib.contextmanager
def _bus(session: Session, root: str, read: Optional[holder.RootRead]) -> Iterator[None]:
    """The bus of the root `root` held across the `with` body (`Holder.holding`), where `read` says that this holder
    holds that root. Busy where another program's hold outlasts the wait."""
    with contextlib.ExitStack() as held:
        if read is not None:
            try:
                held.enter_context(session.holder.holding(root))
            except OSError as busy:
                raise blocks.Busy(busy.strerror) from None
        yield


def _raises(composed: Any, root: str, record: Optional[context.ContextRecord],
            reads: Mapping[str, holder.RootRead]) -> str:
    """What brings up a link of the root `root` (`composed`), whose Context is `record`, and lands the personality
    behind it. A compose alone does neither before the boot a port waits for, leaves a parked port or link parked, and
    leaves a refused port alone whose next try may stop others (`_beside`)."""
    if _boots_first(record):
        return "reboot, then nxs compose"
    parked = record is not None and (record.verdict == context.Verdict.PARKED or record.parked)

    return f"nxs up {root}, then nxs compose" if parked or _beside(composed, root, reads) else "nxs compose"


def _boots_first(record: Optional[context.ContextRecord]) -> bool:
    """Whether the root whose Context is `record` waits for a boot."""
    return record is not None and record.verdict == context.Verdict.REBOOT


def _behind(composed: Any, record: Optional[context.ContextRecord], node: str) -> Tuple[Optional[str], bool]:
    """The resource of the root `composed` the node `node` stands behind, None for none, and whether its
    Context `record` holds it up: the root runs, up or degraded, and the resource's bit reads neither parked
    nor down. A root that stopped for a boot runs nothing."""
    for name, end in resources(composed).items():
        if node in composed.behind(*end):
            bit = 1 << composed.resources[end]
            runs = record is not None and record.verdict in (context.Verdict.UP, context.Verdict.DEGRADED)
            return name, runs and not (record.parked | record.down) & bit

    return None, False


def _describing(generation: generations.Generation) -> Dict[str, str]:
    """Each node that describes the streams of a root of `generation`, the one its facts name
    (`describer.DEVICE`), with that root's name."""
    facts = {name: generation.root(name).facts for name in generation.roots()}

    return {str(held[DEVICE]): name for name, held in facts.items() if DEVICE in held}


def _devices(generation: generations.Generation, only: Optional[str] = None) -> list:
    """The Cyphal devices of `generation`'s declaration that its host reaches, or the one `only` names."""
    from nxs.suite import declared_devices

    return [device for device in declared_devices(str(generation.declaration_file())) if only in (None, device.name)]


def _cyphal(session: Session, generation: generations.Generation, only: Optional[str] = None) -> int:
    """Each Cyphal device of `generation`'s declaration, or the one `only` names, converged by its registers
    after the NXS Pods (`devices.step`), its lines said: done, else failed where one fails, every device tried."""
    from nxs.personality import cyphal_devices as devices

    return roots.worst([roots.FAILED if devices.step(device, session.say) != 0 else roots.DONE
                        for device in _devices(generation, only)])


def _ends(session: Session, generation: generations.Generation, name: str, read: Optional[holder.RootRead],
          end: Optional[owner.Ended], routed: Optional[schema.LinkSpec]) -> int:
    """How the root `name` ended its activation: where its owner runs on another machine, delivered over the
    command's route `routed` or refused (`_elsewhere`), done where it did not move, else its line said and its
    root steps taken (`roots.say_ended`). With no nxsd the rows that need it are said after, whether the root
    moved or not, since nothing else starts them. Failed, its finding said, where the generation holds no image
    of the root's values (`Holder.lacked`), with nxsd and with none alike. Failed where the holder holds no such
    root: one whose hold the activation refused, whose line the holder said (`Holder._refusing`)."""
    if read is not None and not read.here:
        return _elsewhere(session, generation, name, read, routed)
    if (lacked := session.holder.lacked().get(name)) is not None:
        session.say(lacked)
        return roots.FAILED
    if read is None:
        return roots.FAILED
    status = roots.DONE
    if end is not None:
        status = roots.say_ended(session, generation, name, name, end, "bring-up", True)
    if not session.resident and (named := roots.needs_line(name, generation.root(name))) is not None:
        session.say(named)

    return status


def _elsewhere(session: Session, generation: generations.Generation, name: str, read: holder.RootRead,
               routed: Optional[schema.LinkSpec]) -> int:
    """The root `name` of `generation` whose owner runs on another machine: handed with `routed` to its owner's
    block where the command names a route and that block delivers a root over one (`deliver`), done where the
    block ends 0, else failed, its lines said by the block. Else refused, naming the owner node's type
    (`roots.elsewhere`). A line of the delivery whose reader is gone is dropped (`owner.passed_over`), as inside a
    root's run here."""
    deliver = _delivery(generation, read.owner) if routed is not None else None
    if deliver is None:
        session.say(roots.elsewhere(name, read))
        return roots.REFUSED

    said = owner.passed_over(session.say)

    return roots.DONE if deliver(read.owner, generation.root(name), routed, said) == 0 else roots.FAILED


def _delivery(generation: generations.Generation, node: str) -> Optional[Callable[..., int]]:
    """The `deliver` of the block of the node `node` of `generation`'s declaration, None for a block that states
    none."""
    declared = schema.load(str(generation.declaration_file())).graph.nodes[node]

    return getattr(blocks.find(declared.type), "deliver", None)


def _verdict(read: Optional[holder.RootRead]) -> Optional[int]:
    """The verdict of the root `read` reads, None for one that runs elsewhere, is not held or never ran."""
    return read.record.verdict if read is not None and read.here and read.record is not None else None


__all__ = ["compose", "keeps", "realize", "record", "record_aside", "route", "settle", "settling",
           "unbooted"]
