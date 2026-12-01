# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0
"""What runs beside `nxs generate`, which the command line hands the run (`generate_resident.Beside`):
the bring-ups nxsd has in hand, which the run waits for before its first read (`settled`), and the
values of each root of the current generation that runs here (`running`). A root runs where its
stored Context reads the verdict `up` or `degraded` (`holder.Holder.look`)."""
from __future__ import annotations

import json
import time
from typing import List, Mapping, Tuple

from nxs import _libnxs_context as context
from nxs import holder, requests

#: How long the run waits for nxsd's bring-ups, in seconds.
WAIT_S = 20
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

    return tuple(f"{root}: nxsd is bringing the port up, waiting for its verdict" for root in said)


def bringing() -> Tuple[str, ...]:
    """The roots nxsd brings up now, by the `bringing_up` of each root its `describe` document names:
    () where no nxsd answers on the socket or it answers no document."""
    out: List[str] = []
    try:
        requests.send("describe", {"json": True}, {}, lambda line, to: out.append(line) if to == "out" else None,
                      lambda text: False, lambda step: "printed")
    except requests.NoResident:
        return ()
    roots = (json.loads("\n".join(out)) if out else {}).get("roots") or {}

    return tuple(name for name, root in roots.items() if "bringing_up" in root)


def running() -> Mapping[str, Mapping[str, Mapping[str, int]]]:
    """Each block's values by node and value name, of each root of the current generation that runs here,
    by root."""
    return {name: read.values for name, read in holder.Holder.look().items()
            if read.here and read.record is not None and read.record.verdict in RUNS}


__all__ = ["POLL_S", "RUNS", "WAIT_S", "bringing", "running", "settled"]
