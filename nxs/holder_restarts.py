# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The joins of a root's links whose devices restarted, as the root's holder starts them (`nxs.holder`). A join on a
receiver that starts a port's links together ends the programs of the live link too, so a device that keeps
restarting has a bounded number of them."""

from __future__ import annotations

import dataclasses
import time
from typing import Any, Callable, Dict, List, Optional

from nxs import holder_roots, roots
from nxs.finding import Finding
from nxs.suite import schema

#: The joins of one link a restart starts within `WITHIN_S` at most.
JOINS, WITHIN_S = 3, 600


@dataclasses.dataclass
class Restarts:
    """When the holder had each link of a root joined for a device that restarted, by the link's resource row. The
    holder starts it again at each bring-up a command asks and at each activation."""

    joins: Dict[int, List[float]] = dataclasses.field(default_factory=dict)

    def join(self, rig: schema.Rig, composed: Any, root: Any, out: int,
             say: Callable[[Finding], None]) -> Optional[str]:
        """Report each link of the root `composed`, which `root` runs, silent that has a device behind it no run
        configured (`holder_roots.restarted`): the machine joins it as a silent link's, and the join's end takes
        the report. A link of the bits `out` is down and has a rise of its own. A link joined `JOINS` times within
        `WITHIN_S` waits, which `say` takes once at its last join. The name of a link that waits, None for none:
        its follow is asked again (`holder_roots.Untold`)."""
        waits = None
        for index in holder_roots.restarted(rig, composed, root.values()):
            if out & (1 << index):
                continue
            now = time.monotonic()
            recent = [at for at in self.joins.get(index, ()) if now - at < WITHIN_S]
            if len(recent) >= JOINS:
                waits = index
                continue
            self.joins[index] = [*recent, now]
            root.open_root().report(index, True)
            if len(recent) == JOINS - 1:
                say(_last_join(composed, index))

        return _name(composed, waits) if waits is not None else None


def _name(composed: Any, index: int) -> str:
    """The resource row `index` of the root `composed` as a line names it, `<root>/<resource>`."""
    return next(f"{composed.name}/{name}" for name, end in roots.resources(composed).items()
                if composed.resources[end] == index)


def _last_join(composed: Any, index: int) -> Finding:
    """The finding of a link whose joins are used up. The step is the whole root's bring-up: a join leaves a link alone
    that is up."""
    fact = (f"joined {JOINS} times in {WITHIN_S // 60} min for a device that restarted, so the next join waits for the "
            f"end of that time")

    return Finding(_name(composed, index), fact, [f"nxs up {composed.name}"])
