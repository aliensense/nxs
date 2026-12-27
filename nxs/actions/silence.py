# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""Whether a block of a root answers, and what it says of itself where it does not (`blocks.unanswered`): its one
finding, headed by the root. A bring-up says where it stopped, and not why: a step of an NXS Pod fails too where the
NXS Hub before it went silent. So after one that stopped, each block that states its silence is asked now, by its own
status, whichever block the step was of. Where they answer, the step's own line stands: it is the only trace of a
device that failed and came back.

A describe under nxsd asks nothing, since it waits for no action: it takes what nxsd's last pass of the root read, once
the root does not run. One pass that failed on a root that runs is no silence: the kernel brings such a root up again
after a second of them, and refuses it where the block stays silent. With no nxsd nobody reads the root any more once
its bring-up ended, so its block is asked now, whatever the stored reading says. Where it cannot be asked (`UNASKABLE`),
nothing is said of it, and the page stands as it is: a describe is what finds out what is wrong."""

from __future__ import annotations

import contextlib
import errno
from typing import Any, Dict, NamedTuple, Optional

from nxs import _libnxs_context as context
from nxs import _libnxs_graph as libgraph
from nxs import blocks, generations
from nxs.describe.document import BRINGING
from nxs.finding import Finding, LockRefused
from nxs.holder import Holder, HolderBusy, RootRead
from nxs.records.fields import ContractError

#: The program that reads a block, and the fault of its transaction that no device acknowledged.
STATUS, UNACKNOWLEDGED = "status", "VM_IO_ERROR"
#: The verdicts of a root that runs, and those of one whose blocks are asked with no nxsd.
RUNNING = (context.Verdict.UP, context.Verdict.DEGRADED)
ASKED = (*RUNNING, context.Verdict.REFUSED)
#: All that says nobody can ask a root now: another process holds the roots, the store takes no lock file, the machine
#: refuses a file, a bus or the root's first step, or the root's hold did not open or its image was refused.
UNASKABLE = (HolderBusy, LockRefused, OSError, ContractError)
#: The errnos of a transfer no device acknowledged, in which a step of an NXS Pod ends.
NO_DEVICE = (errno.ENXIO, getattr(errno, "EREMOTEIO", 121))


class Silence(NamedTuple):
    """The finding of a block that does not answer, and whether the root's last bring-up stopped on the bus, at that
    block or behind it: one that stopped for another reason keeps its own."""

    finding: Finding
    stopped: bool


def stopped(held: Holder, generation: generations.Generation, root: str, end: Any) -> Optional[Finding]:
    """The finding of the block of the root `root` that does not answer now, after its bring-up `end` stopped; None
    after one that ended up, degraded or before a reboot, and where each block answers."""
    if end.rc == 0 or end.state == "REBOOT":
        return None

    return _asked(held, generation, root)


def seen(held: Optional[Holder], generation: generations.Generation, read: RootRead) -> Optional[Silence]:
    """The silence of a block of the root `read`: under `held`, nxsd's holder, of one whose last pass read silent on a
    root that does not run. With none, of one that does not answer now, asked where the root runs, its last bring-up
    refused or its stored Context reads one silent. None while a bring-up is in hand, for a root of another machine
    and for one nobody can ask."""
    if not _judged(read):
        return None
    said, verdict = _last_silent(generation, read), read.record.verdict
    if held is None:
        said = _asked_alone(generation, read.name) if said is not None or verdict in ASKED else None
    elif verdict in RUNNING:
        said = None

    return Silence(said, _on_the_bus(read.snapshot)) if said is not None else None


def _judged(read: RootRead) -> bool:
    """Whether the stored Context of the root `read` can say what holds now: its owner runs here, a Context stands, and
    no bring-up is in hand, which stores it at its end alone."""
    if not read.here or read.record is None:
        return False

    return read.snapshot is None or read.snapshot.work not in BRINGING


def _last_silent(generation: generations.Generation, read: RootRead) -> Optional[Finding]:
    """What the first block the last pass of the root `read` read silent says of it, None where it read none so."""
    slices = generation.root(read.name).slices

    return next((said for node, said in _stating(generation, read.name).items()
                 if read.record.slice(slices[node]).state == context.SliceState.SILENT), None)


def _asked(held: Holder, generation: generations.Generation, root: str) -> Optional[Finding]:
    """What the first block of the root `root` whose status meets no device now says of its silence. None where each
    answers and where nobody can ask."""
    with contextlib.suppress(*UNASKABLE):
        return next((said for node, said in _stating(generation, root).items()
                     if _unacknowledged(held, root, node)), None)

    return None


def _unacknowledged(held: Holder, root: str, node: str) -> bool:
    """Whether the status of the block `node` meets no device now, past its transfers' own retries; False for a block
    with no such program."""
    with contextlib.suppress(LookupError):
        end = held.run(root, node, STATUS, {})
        return end.rc != 0 and end.report.run.error == UNACKNOWLEDGED

    return False


def _asked_alone(generation: generations.Generation, root: str) -> Optional[Finding]:
    """What `_asked` answers on a holder of this moment, whose runs say nothing."""
    with contextlib.suppress(*UNASKABLE), contextlib.closing(Holder.take(lambda _line: None)) as lent:
        lent.load(generation)
        return _asked(lent, generation, root)

    return None


def _stating(generation: generations.Generation, root: str) -> Dict[str, Finding]:
    """What each block of the root `root` that states its silence says of it, by its node, headed by the root."""
    from nxs.suite import schema

    nodes = schema.load(str(generation.declaration_file())).graph.nodes
    words = {node: blocks.unanswered(nodes[node].type) for node in generation.root(root).slices}

    return {node: Finding(root, said[0], [said[1]]) for node, said in words.items() if said is not None}


def _on_the_bus(snapshot: Any) -> bool:
    """Whether the bring-up `snapshot` holds as the last stopped at a transfer no device acknowledged."""
    if snapshot is None or snapshot.refused_rc == 0:
        return False
    last = libgraph._graph_report(snapshot.last)

    return last.run.error == UNACKNOWLEDGED or -last.rc in NO_DEVICE


__all__ = ["Silence", "seen", "stopped"]
