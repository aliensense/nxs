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
`converge`, in the declaration's order, and each Cyphal device after them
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
import dataclasses
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from nxs import blocks, generations, holder, holder_resident, owner
from nxs.actions import plan, roots
from nxs._libnxs_context import Verdict
from nxs.actions.session import Session
from nxs.finding import Finding
from nxs.install.offer import offer
from nxs._generated_constants import CyphalDefaults
from nxs.records.describer import DEVICE
from nxs.suite import declaration_directory, default_config_path, schema

#: The status of each answer a session gives a root step.
_STEPPED = {"done": roots.DONE, "printed": roots.PRINTED, "failed": roots.FAILED}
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
    current (`generations.collect`), else without it. A generation nothing activated, as `--pod` records and
    as a compose nxsd refuses leaves, is no rollback's target and pushes no kept one out."""
    now = generations.current(recorded.path.parent)
    if now is not None and now.id == recorded.id:
        generations.collect(store=recorded.path.parent)
    else:
        generations.discard(recorded)


def realize(session: Session, generation: generations.Generation, args: argparse.Namespace) -> int:
    """`generation` activated by the session's holder, or with `--pod NAME` the one node or device NAME names
    converged: the worst status of what ran."""
    pod = getattr(args, "only_pod", None)
    if pod is not None:
        return _one_pod(session, generation, pod)
    # A change of the host's own entry boots first: the roots come up on the entry it installs.
    entry = _entry(session, getattr(args, "fdt", None))

    return entry if entry != roots.DONE else _activate(session, generation, route(args))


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
    is offered (`install.offer`); the current one where it holds the same, its line said; None with the refusal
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
    now = generations.current(staged.store)
    if generations.same(staged, now):
        say(f"generation {now.id} stands: nothing changed")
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


def _entry(session: Session, fdt: Optional[str]) -> int:
    """The host's own step of its boot entry, before any root's (`roles.entry_change`): done where it changes
    nothing, the reboot once the session took its root step, each of its lines said, and where this boot wrote
    the entry it wants, else the step's status. Failed, its refusal said, where the entry booted and no camera
    bus came up, or the camera kernel package it needs is missing."""
    from nxs.discovery import hosts
    from nxs.finding import InfeasibleConfig

    package = hosts.claiming()
    if package is None:
        return roots.DONE
    from nxs.host import roles

    try:
        change = roles.entry_change(package, fdt)
    except InfeasibleConfig as refused:
        session.say(Finding("", f"host: {refused.reason}", refused.alternatives))
        return roots.FAILED
    if change is None:
        return roots.DONE
    if not roles.lacked(change):
        return _waits(session, package, change)
    stepped = _STEPPED[session.root(roles.entry_step(change))]
    if stepped != roots.DONE:
        return stepped
    for line in change.lines:
        session.say(f"host: {line}")

    return _reboot(session)


def _waits(session: Session, package: Any, change: Any) -> int:
    """An entry change whose packages stand: the reboot where a path it wants waits for the next boot, each
    said, else done."""
    from nxs.host import roles

    waits = [path for path in change.wanted if roles.took(package, change, path) is False]
    for path in waits:
        session.say(f"host: {path} waits for the next boot")

    return _reboot(session) if waits else roots.DONE


def _reboot(session: Session) -> int:
    """The stop of the host's own step for the next boot: its line said, `host: reboot needed`, as a port's is."""
    session.say(f"host: {REBOOT_NEEDED}")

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
    its line said where every root ended done."""
    found = plan.target(session.say, rollback)
    if found is None:
        return roots.FAILED
    status = _activate(session, found, routed)
    if status == roots.DONE:
        session.say(f"generation {found.id} activated")

    return status


def _activate(session: Session, generation: generations.Generation,
              routed: Optional[schema.LinkSpec] = None) -> int:
    """`generation` activated by the session's holder, each root here that stopped for a boot and did not run
    brought up again, then each node no root reaches converged: the worst status of its roots and of those
    nodes, each said. A root that runs elsewhere is delivered over the command's route `routed` where the roots
    that run elsewhere have one owner, which one route reaches (`_elsewhere`). Failed, with each pin's line said
    and the current generation left, where a root's pin refuses the activation (`holder.PinRefused`)."""
    try:
        ended = session.holder.activate(generation)
    except holder.PinRefused as refused:
        for finding in refused.findings:
            session.say(finding)
        return roots.FAILED
    reads = session.holder.read()
    for name in generation.roots():
        if name not in ended and _waits_for_boot(reads.get(name)):
            # A root that stopped for a boot runs again, so the root steps that boot needs are taken again.
            ended[name] = session.holder.up(name)
    if len({read.owner for read in reads.values() if not read.here}) > 1:
        routed = None
    status = roots.worst([_ends(session, generation, name, reads.get(name), ended.get(name), routed)
                          for name in generation.roots()])

    return roots.worst([status, _converge(session, generation), _cyphal(session, generation)])


def _one_pod(session: Session, generation: generations.Generation, name: str) -> int:
    """`compose --pod NAME`: the node no root reaches that `name` names brought to `generation` by its block's
    `converge`, and no root activated. Failed, its line said, where a root reaches the node, naming the root, and
    where no such pod is declared."""
    reaching = next((root for root in generation.roots() if name in generation.root(root).slices), None)
    if reaching is not None:
        session.say(Finding("nxs compose", f"{name} stands in the root {reaching}, and --pod converges an NXS Pod "
                                           f"no root reaches", ["nxs compose"]))
        return roots.FAILED
    if not any(node.name == name for node, _block in _convergent(generation)) and not _devices(generation, name):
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
    one refuses, every pod tried. The blocks share the run's serials (`seen`), so a second pod that answers
    with one board's serial is refused before it writes. A device that describes a root's streams (`_describing`)
    is sent nothing, its one line said: it runs the graph it stores, which the declaration does not hold."""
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

    return status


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
    command's route `routed` or refused (`_elsewhere`), done where it did not move, else its line said and its root steps taken. A bring-up that stopped for a boot takes its
    steps first and says its line once each is done, else ends on the steps' status: what the boot would
    take is not in place. With no nxsd the rows that need it are said after, whether the root moved or not,
    since nothing else starts them. Failed, its finding said, where the generation holds no image of the
    root's values (`Holder.lacked`), with nxsd and with none alike."""
    if read is not None and not read.here:
        return _elsewhere(session, generation, name, read, routed)
    if (lacked := session.holder.lacked().get(name)) is not None:
        session.say(lacked)
        return roots.FAILED
    status = roots.DONE
    if end is not None and end.state == "REBOOT":
        # The boot takes what the root steps install: the reboot is said once each step is done.
        status = _root_steps(session, name)
        if status == roots.DONE:
            status = roots.say_ended(session, generation, name, name, end, "bring-up", True)
    elif end is not None:
        ended = roots.say_ended(session, generation, name, name, end, "bring-up", True)
        status = roots.worst([ended, _root_steps(session, name)])
    if not session.resident and (named := roots.needs_line(name, generation.root(name))) is not None:
        session.say(named)

    return status


def _elsewhere(session: Session, generation: generations.Generation, name: str, read: holder.RootRead,
               routed: Optional[schema.LinkSpec]) -> int:
    """The root `name` of `generation` whose owner runs on another machine: handed with `routed` to its owner's
    block where the command names a route and that block delivers a root over one (`deliver`), done where the
    block ends 0, else failed, its lines said by the block. Else refused, naming the owner node's type
    (`roots.elsewhere`)."""
    deliver = _delivery(generation, read.owner) if routed is not None else None
    if deliver is None:
        session.say(roots.elsewhere(name, read))
        return roots.REFUSED

    return roots.DONE if deliver(read.owner, generation.root(name), routed, session.say) == 0 else roots.FAILED


def _delivery(generation: generations.Generation, node: str) -> Optional[Callable[..., int]]:
    """The `deliver` of the block of the node `node` of `generation`'s declaration, None for a block that states
    none."""
    declared = schema.load(str(generation.declaration_file())).graph.nodes[node]

    return getattr(blocks.find(declared.type), "deliver", None)


def _waits_for_boot(read: Optional[holder.RootRead]) -> bool:
    """Whether the root `read` reads runs here and its last bring-up stopped for a boot."""
    return read is not None and read.here and read.record is not None and read.record.verdict == Verdict.REBOOT


def _root_steps(session: Session, name: str) -> int:
    """Each root step the programs of the root `name` stated at its last call, taken by the session: the worst
    status of their answers, done for none."""
    return roots.worst([_STEPPED[session.root(step)] for step in session.holder.staged(name)])


__all__ = ["compose", "keeps", "realize", "record", "record_aside", "route", "settle", "unbooted"]
