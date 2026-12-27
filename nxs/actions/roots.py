# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs up` and `nxs down` of the roots a session's holder holds: the root
a token addresses, or every root of the current generation, brought up on
the image the holder handed it or parked. Each root ends in one line and
one status, and the action in the worst of them (`worst`). A resource in
the token names what the line reports. Each root step a call staged is
taken by the session before the root's line, which asks the reboot once
each is done (`say_ended`). `nxs up <root>/<resource>` asks the
join of that resource alone (`Holder.up`): on a root up or degraded on the
image it holds, in this boot, the kernel runs the resource's join where it
is down or parked and touches no resource that is up, and on any other
root it runs the root's whole bring-up. A park is the root's.
With no nxsd a root's consumer rows do not start, and one line after the
root's own names them, and a bring-up beside a row's claim that another
process holds is refused with that holder's line (`claimed`), as is one
whose files name a fact of this machine that moved since its compose, a
frame library the installed host package lays at another path
(`Holder.outdated`). A degraded
bring-up says one line for each resource it left down, the fact the blocks
behind it report of the step that took it down, and one that stopped with
every resource down says `no link came up` with each fact (`down_lines`).
Under nxsd a park answers once the root's consumers have ended, and one
that names the consumers their stop grace left running ends 1."""

from __future__ import annotations

import argparse
import errno
from typing import Any, Callable, Iterable, List, Mapping, Optional, Sequence, Tuple

from nxs import blocks, consumers, generations, holder, owner, store
from nxs.actions import silence
from nxs.actions.address import NoAddress, resolve, spoken
from nxs.actions.session import Session
from nxs.finding import Finding
from nxs.records.fields import RecordError
from nxs.roots import resources
from nxs.suite import schema

#: The exit statuses of an action: done, failed, refused, a boot needed, a root step printed.
DONE, FAILED, REFUSED, REBOOT, PRINTED = 0, 1, 2, 3, 4
#: The status of each answer a session gives a root step.
_STEPPED = {"done": DONE, "printed": PRINTED, "failed": FAILED}
#: The statuses that outweigh any other, the heaviest first.
_HEAVIEST = (REBOOT, REFUSED, FAILED)
#: The line and the status of each verdict a root's call ends in when nothing stopped it.
_ENDED = {"UP": ("up, generation {id}", DONE), "DEGRADED": ("degraded, generation {id}", DONE),
          "PARKED": ("parked", DONE), "REBOOT": ("reboot needed", REBOOT)}
#: What follows a resource's fact in the line of a bring-up that went on without it.
WITHOUT = "the port comes up without it"
#: The fact of a resource left down with no step named that took it down.
UNNAMED = "the bring-up left it down"
#: The fact of a bring-up that stopped with every resource down.
NONE_UP = "no link came up"
#: What follows the consumers a park's wait left running in its line.
OUTLIVED = "past the stop grace"

#: A call on one root of a holder: the holder, the root's name and the bit of each resource the token names (0 for
#: the root), to how it ended.
Call = Callable[[holder.Holder, str, int], owner.Ended]


def up(session: Session, args: argparse.Namespace) -> int:
    """`nxs up [<root>[/<resource>]]`: each addressed root brought up, every root of the current generation
    where none is named, its consumer rows named where no nxsd starts them. A token that names a resource asks
    that resource's join alone (`Holder.up`)."""
    return _each(session, args.target, "bring-up", lambda held, root, resources: held.up(root, resources), True)


def down(session: Session, args: argparse.Namespace) -> int:
    """`nxs down [<root>]`: each addressed root parked, every root of the current generation where none is
    named, its line said once its consumers have ended (`Holder.down`)."""
    return _each(session, args.target, "park", lambda held, root, _resources: held.down(root), False)


def worst(codes: Iterable[int]) -> int:
    """One exit status for several roots: a boot needed over a refusal over a failure over any other status,
    else done."""
    held = tuple(codes)

    return next((code for code in _HEAVIEST if code in held), next((code for code in held if code), DONE))


def ended(subject: str, end: owner.Ended, generation: int, what: str) -> Tuple[str, int]:
    """The line about `subject` and the status of a root's call `end` (its `what`, the bring-up or the park),
    on the generation numbered `generation`: its verdict's line, else where it stopped. A park whose wait
    left consumers running names them after its verdict and fails."""
    line, status = _ENDED.get(end.state, (None, FAILED))
    if line is None or (end.rc != 0 and status != REBOOT):
        return f"{subject}: the {what} stopped: {end.report}", FAILED
    if end.left:
        runs = "runs" if len(end.left) == 1 else "run"
        return f"{subject}: {line.format(id=generation)}, {_listed(end.left)} still {runs} {OUTLIVED}", FAILED

    return f"{subject}: {line.format(id=generation)}", status


def _listed(names: Sequence[str]) -> str:
    """`names` as a line lists them: `a`, `a and b`, `a, b and c`."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def down_lines(session: Session, generation: generations.Generation, root: str, subject: str,
               end: owner.Ended) -> List[str]:
    """The lines of the bring-up `end` of the root `root` past its own line, `subject` the name that line
    reports. A degraded one says each resource it left down (`_facts`), `<root>/<resource>: <fact>: the
    port comes up without it` with the next step its block states under it, else `nxs describe <root>`. One
    that stopped with every resource down says `no link came up` with `nxs describe <root>` under it, then
    each resource's fact with its block's next step."""
    composed = generation.root(root)
    downed = [bit for bit in composed.resources.values() if end.record.down & (1 << bit)]
    if end.rc == 0 and end.state == "DEGRADED":
        return [str(Finding(where, f"{fact}: {WITHOUT}", steps or [f"nxs describe {root}"]))
                for where, fact, steps in _facts(session, generation, root, end.record)]
    if end.rc != 0 and downed and len(downed) == len(composed.resources):
        return [str(Finding(subject, NONE_UP, [f"nxs describe {root}"])),
                *(str(Finding(*said)) for said in _facts(session, generation, root, end.record))]

    return []


def _facts(session: Session, generation: generations.Generation, root: str,
           record: Any) -> List[Tuple[str, str, Tuple[str, ...]]]:
    """Each resource of the root `root` that its Context `record` reads down and not parked, as a line names
    it (`<root>/<resource>`), with its fact and the next steps under it: the first fact a block behind it
    reports of the step that took it down (`Holder.left`, `blocks.first_fact`), else that step in the
    kernel's words (`_stepped`) with none."""
    composed = generation.root(root)
    rig = schema.load(str(generation.declaration_file()))
    left, values = session.holder.left(root), session.holder.read()[root].values
    out = []
    for name, held in resources(composed).items():
        bit = 1 << composed.resources[held]
        if record.down & bit and not record.parked & bit:
            seen = blocks.ResourceSeen(name, "down", 0, 0, None)
            facts = [line for node in composed.behind(*held)
                     for line in _reported(rig, composed, node, seen, left.get(name), values, session.resident)]
            out.append((f"{root}/{spoken(composed, name)}", *(blocks.first_fact(facts) or
                                                               (_stepped(left.get(name)), ()))))

    return out


def _reported(rig: schema.Rig, composed: Any, node: str, resource: blocks.ResourceSeen,
              ended: Optional[blocks.StepEnded], values: Mapping[str, Mapping[str, int]],
              resident: bool) -> Tuple[str, ...]:
    """The lines the block of `node` reports of its resource left down at the step `ended`, none for a
    block that reports nothing."""
    declared = rig.graph.nodes[node]
    report = getattr(blocks.find(declared.type), "report", None)
    if report is None:
        return ()
    seen = blocks.Seen(node, declared.values, "none", dict(values.get(node, {})), 0, resource, ended, {},
                       lambda _peer: None, lambda _file, _crc: None, resident, composed.attributes.get(node, {}),
                       composed.name)

    return tuple(report(seen).lines)


def _stepped(ended: Optional[blocks.StepEnded]) -> str:
    """The step `ended` as the kernel names it, its schedule, its index and its cause; `UNNAMED` for none."""
    if ended is None:
        return UNNAMED
    cause = ended.refusal or f"errno {errno.errorcode.get(ended.errno, ended.errno)} ({ended.errno})"

    return f"its {ended.schedule} schedule failed at step {ended.index} ({ended.step}): {cause}"


def elsewhere(root: str, read: Optional[holder.RootRead]) -> Optional[Finding]:
    """The refusal of the root `root` as a holder `read` it where its owner runs on another machine, naming
    the one word to change, the owner node's type; None where it runs here or the holder holds no such root."""
    if read is None or read.here:
        return None

    return Finding(root, f"its owner {read.owner} runs on another machine", [f"nodes.{read.owner}.type"])


def needs_line(root: str, composed) -> Optional[str]:
    """The line that names the consumer rows of the root `root` (`composed`), which start under nxsd alone,
    by their names in the image's order, of a fresh compose and of a generation alike (`consumers.row_of`); None
    for a root with none."""
    names = [consumers.row_of(row).name for row in composed.consumers]
    if not names:
        return None

    return f"{root}: {_listed(names)} {'needs' if len(names) == 1 else 'need'} nxsd: sudo systemctl start nxsd"


def claimed(root: str, composed) -> Optional[str]:
    """The refusal of a bring-up of the root `root` (`composed`) while another process holds the claim of one
    of its consumer rows, its resource named as a line names it, or of one of its links, which a pipeline that
    opens the link itself holds (`own_claim`); None where nothing holds one."""
    for row in map(consumers.row_of, composed.consumers):
        resource = spoken(composed, row.resource) if row.resource else None
        if (refused := consumers.claim_refusal(root, resource, row)) is not None:
            return refused
    owned = ((name, own_claim(composed, name)) for name in resources(composed))

    return next((refused for refused in (consumers.link_refusal(f"{root}/{spoken(composed, name)}", claim)
                                         for name, claim in owned if claim) if refused is not None), None)


def own_claim(composed, resource: str) -> Optional[str]:
    """The claim of the link whose resource `resource` the root `composed` holds, which a pipeline that opens the
    link itself takes, as the block that owns this machine names it (its `claim`); None where it names none."""
    named = getattr(blocks.claiming(), "claim", None)

    return named(composed, resource) if callable(named) else None


def _each(session: Session, token: Optional[str], what: str, call: Call, needs: bool) -> int:
    """`call` on each root `token` addresses: the worst of their statuses, a refusal where no generation is
    current or the token addresses no root."""
    generation = generations.current()
    if generation is None:
        session.say(generations.left_behind() or Finding("", "no generation is current", ["nxs compose"]))
        return REFUSED
    try:
        targets = _targets(generation, token)
    except NoAddress as refused:
        session.say(Finding("", str(refused), refused.alternatives))
        return REFUSED
    except LookupError as refused:
        session.say(Finding("", str(refused), generation.roots()))
        return REFUSED
    reads = session.holder.read()

    return worst([_one(session, generation, reads.get(target[0]), target, what, call, needs) for target in targets])


def _targets(generation: generations.Generation, token: Optional[str]) -> List[Tuple[str, str, int]]:
    """Each root `token` addresses with the name its line reports and the bit of the resource it names, as the
    root's image numbers its resource rows: every root of `generation` by its own name and no bit for no
    token, else the token's root, named with its resource and that resource's bit where the token names one.
    NoAddress for a token nothing answers to, LookupError for a node no root reaches."""
    if token is None:
        return [(name, name, 0) for name in generation.roots()]
    found = resolve(token, generation, schema.load(str(generation.declaration_file())).graph)
    if found.root is None:
        raise LookupError(f"{token}: no root reaches it")
    if not found.resource:
        return [(found.root, found.root, 0)]
    composed = generation.root(found.root)

    return [(found.root, f"{found.root}/{found.resource}",
             1 << composed.resources[resources(composed)[found.resource]])]


def _one(session: Session, generation: generations.Generation, read: Optional[holder.RootRead],
         target: Tuple[str, str, int], what: str, call: Call, needs: bool) -> int:
    """`call` on the root of `target` (its name, the name its line reports and the bits of the resources it
    names) as the holder `read` it: its line and its status, a refusal where its owner runs on another machine
    or the holder holds no such root, and for a bring-up where the root's files name a fact of this machine
    that moved since its compose (`Holder.outdated`)."""
    root, subject, bits = target
    try:
        if (refused := _refusal(session, generation, read, root, needs)) is not None:
            session.say(refused)
            return REFUSED
        end = call(session.holder, root, bits)
    except LookupError as refused:
        session.say(str(refused))
        return REFUSED
    except RecordError as refused:
        # A stored image the reader refuses, read by the root's checks or kept by its load: its line, and the
        # next root follows.
        session.say(str(refused))
        return FAILED
    status = say_ended(session, generation, root, subject, end, what, needs)
    if needs and not session.resident and (named := needs_line(root, generation.root(root))) is not None:
        session.say(named)

    return status


def _refusal(session: Session, generation: generations.Generation, read: Optional[holder.RootRead], root: str,
             needs: bool) -> Optional[str]:
    """The line that refuses a call on the root `root` before it runs, or None: its owner runs on another
    machine or the holder holds no such root, and for a bring-up (`needs`) its files name a fact of this machine
    that moved since its compose, or another program holds a resource it needs."""
    if (refused := elsewhere(root, read)) is not None:
        return refused
    if not needs:
        return None
    if (moved := session.holder.outdated(root)) is not None:
        return moved

    return None if session.resident else claimed(root, generation.root(root))


def say_ended(session: Session, generation: generations.Generation, root: str, subject: str, end: owner.Ended,
              what: str, downs: bool) -> int:
    """Take each root step the call `end` staged by the session (`Session.root`), then say how the call (its
    `what`) of the root `root` ended (`_said`): the worst of its status and the steps' answers. A call that
    needs a boot says its line once each step is done, else ends on the steps' status with no line, since what
    the boot would take is not in place."""
    taken = worst([step_taken(session, step) for step in end.steps])
    if end.state == "REBOOT" and taken != DONE:
        return taken

    return worst([_said(session, generation, root, subject, end, what, downs), taken])


def step_taken(session: Session, step: owner.RootStep) -> int:
    """The status of the session's answer to the root step `step` (`Session.root`), each boot file the step
    lands recorded with the step's own digest as landed in this boot where it is done (`store.boot_file_landed`)."""
    answer = session.root(step)
    for path, digest in step.lands if answer == "done" else ():
        store.boot_file_landed(path, digest)

    return _STEPPED[answer]


def _said(session: Session, generation: generations.Generation, root: str, subject: str, end: owner.Ended,
          what: str, downs: bool) -> int:
    """Say how the call `end` (its `what`) of the root `root` ended, its line about `subject`, then, for a
    bring-up where `downs`, the lines of each resource it left down (`down_lines`): its status. Those lines
    name each resource from the root's own stored image: where the reader refuses it, the call's line and the
    refusal are said, and the status is failed. A bring-up that stopped while a block of the root does not answer
    ends in what that block says of it (`silence.stopped`), and the holder tells the step's own line
    (`Holder.tell`)."""
    line, status = ended(subject, end, generation.id, what)
    try:
        if downs and (silent := silence.stopped(session.holder, generation, root, end)) is not None:
            session.holder.tell(f"{root}: {end.report}")
            session.say(silent)
            return status
        said = down_lines(session, generation, root, subject, end) if downs else []
    except RecordError as refused:
        session.say(line)
        session.say(str(refused))
        return worst([status, FAILED])
    # A bring-up that stopped with every resource down says `no link came up` in place of its report.
    for one in said if said and end.rc != 0 else [line, *said]:
        session.say(one)

    return status


__all__ = ["DONE", "FAILED", "OUTLIVED", "PRINTED", "REBOOT", "REFUSED", "WITHOUT", "claimed", "down", "down_lines",
           "elsewhere", "ended", "needs_line", "own_claim", "say_ended", "step_taken", "up", "worst"]
