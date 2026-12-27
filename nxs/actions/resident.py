# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0
"""What nxsd has in hand beside a command. A compose under nxsd waits for the bring-ups of the ports it does not move
(`brought_up`). What runs beside `nxs generate`, which the command line hands the run (`generate_resident.Beside`):
the bring-ups nxsd has in hand, which the run waits for before its first read (`settled`), and the
values of each root of the current generation that runs here (`running`). A root runs where its
stored Context reads the verdict `up` or `degraded` (`holder.Holder.look`)."""
from __future__ import annotations

import json
import time
from typing import Any, Callable, Collection, List, Mapping, Set, Tuple

from nxs import _libnxs_context as context
from nxs import holder, requests
from nxs.finding import Finding
from nxs.describe import document

#: How long the run waits for nxsd's bring-ups, in seconds.
WAIT_S = 20
#: How long a compose waits for them, in seconds: twice what a port with two cameras takes on the slowest host.
COMPOSE_WAIT_S = 120
#: How often the run asks nxsd again while a bring-up is in hand, in seconds.
POLL_S = 0.5
#: The verdicts of a root that runs.
RUNS = (context.Verdict.UP, context.Verdict.DEGRADED)


def settled() -> Tuple[str, ...]:
    """The line of each root nxsd brought up while the run waited, once each, after waiting for those
    bring-ups to end, up to `WAIT_S`: () where no nxsd answers or none brings a root up."""
    said: dict = {}
    deadline = time.monotonic() + WAIT_S
    while (up := bringing()) and time.monotonic() < deadline:
        said.update(dict.fromkeys(up))
        time.sleep(POLL_S)

    return tuple(_waits(root) for root in said)


def brought_up(held: holder.Holder, names: Collection[str],
               say: Callable[[str], None]) -> Mapping[str, holder.RootRead]:
    """Each root as nxsd's holder `held` reads it once the bring-ups its roots `names` have in hand ended, waited for up
    to `COMPOSE_WAIT_S`, the line of each said as its wait begins, and of each that goes on past it. A root's own thread
    brings it up, so the action lock the caller holds keeps none of them back."""
    said: Set[str] = set()
    deadline = time.monotonic() + COMPOSE_WAIT_S
    while True:
        reads = held.read()
        up = [name for name in names if (read := reads.get(name)) is not None and read.snapshot is not None
              and read.snapshot.work in document.BRINGING]
        if not up:
            return reads
        if time.monotonic() >= deadline:
            for name in up:
                say(str(Finding(name, f"nxsd is still bringing the port up after {COMPOSE_WAIT_S} s",
                                [f"nxs describe {name}"])))
            return reads
        for name in up:
            if name not in said:
                said.add(name)
                say(_waits(name))
        time.sleep(POLL_S)


def _waits(root: str) -> str:
    return f"{root}: nxsd is bringing the port up, waiting for its verdict"


def bringing() -> Tuple[str, ...]:
    """The roots nxsd brings up now, by the `bringing_up` of each root its `describe` document names:
    () where no nxsd answers on the socket or it answers no document. Where one root's refusal ends the rig's
    document, each root of the current generation answers for itself."""
    try:
        rig = _described({})
        if "refused" in rig:
            rig = {"roots": {name: _described({"target": name}) for name in holder.Holder.look()}}
    except requests.NoResident:
        return ()

    return tuple(name for name, root in (rig.get("roots") or {}).items() if "bringing_up" in root)


def _described(named: Mapping[str, str]) -> Mapping[str, Any]:
    """The document nxsd's `describe --json` answers for the target `named` states, the rig's where it states
    none: {} where it answers no document."""
    out: List[str] = []
    requests.send("describe", {"json": True, **named}, {}, lambda line, to: out.append(line) if to == "out" else None,
                  lambda text: False, lambda step: "printed")

    return json.loads("\n".join(out)) if out else {}


def running() -> Mapping[str, Mapping[str, Mapping[str, int]]]:
    """Each block's values by node and value name, of each root of the current generation that runs here,
    by root."""
    return {name: read.values for name, read in holder.Holder.look().items()
            if read.here and read.record is not None and read.record.verdict in RUNS}


__all__ = ["COMPOSE_WAIT_S", "POLL_S", "RUNS", "WAIT_S", "bringing", "brought_up", "running", "settled"]
