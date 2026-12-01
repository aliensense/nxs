# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0
"""`nxs generate` beside nxsd. Before its first read the run waits for the bring-ups nxsd has in hand,
and the seed takes what the roots that run serve: the command line hands the run both reads
(`Beside`, `nxs.actions.resident`). The run holds each root's bus, libnxs's bus lock, from its first
read to its last trial (`taken`), so no step of nxsd lands between its reads and nxsd's steps wait
for its hold in turn. A bus another run holds past the wait ends the run in one line naming the
holder of the roots."""
from __future__ import annotations

import contextlib
import errno
from typing import Any, Callable, Iterator, Mapping, NamedTuple, Tuple

from nxs import blocks, store

#: How long the run waits for a bus another run holds, in seconds.
WAIT_S = 20
#: Who holds a bus where the store's holder lock names no process.
ANOTHER = "another nxs run"


class Beside(NamedTuple):
    """What runs beside the run, each read where the run asks: the line of each bring-up the run waited
    for (`settled`), and each block's values by node and value name of each root that runs here, by root
    (`running`)."""

    settled: Callable[[], Tuple[str, ...]]
    running: Callable[[], Mapping[str, Mapping[str, Mapping[str, int]]]]


#: Nothing runs beside the run: no bring-up to wait for, no root that runs.
ALONE = Beside(tuple, dict)


@contextlib.contextmanager
def taken(root: str, hold: Any) -> Iterator[None]:
    """The bus of `hold`, the root `root`'s, held for the calling thread while the block runs, waited
    for up to `WAIT_S`. A hold that takes no lock runs as it is. Refused naming who holds the bus past
    the wait (`holding`); OSError for a lock that fails otherwise."""
    lock = getattr(hold, "lock", None)
    if lock is None:
        yield
        return
    try:
        lock(WAIT_S)
    except OSError as busy:
        if busy.errno != errno.EBUSY:
            raise
        raise blocks.Refused(f"{holding()} holds every camera bus ({root}) — wait for it") from None
    try:
        yield
    finally:
        hold.unlock()


def holding() -> str:
    """Who holds the roots, as the store's holder lock names it: the program and its pid, `nxsd (pid
    9590)`, else `ANOTHER`."""
    line = store.holder_of(store.run_dir() / store.HOLDER_LOCK)
    if not line:
        return ANOTHER
    program, pid = line.split(" ", 1)[0], line.rpartition("(pid ")[2]

    return f"{program} (pid {pid}" if pid != line else program


__all__ = ["ALONE", "ANOTHER", "Beside", "WAIT_S", "holding", "taken"]
