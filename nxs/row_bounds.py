# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The bounds of one consumer row in libnxs (`nxs_resident.h`): its entries of command line and environment,
and their text, as the resident counts them. The binding refuses a row past them, and compose names the row
that does not fit before any image is written."""

from __future__ import annotations

from typing import Optional, Sequence

#: Entries of a row's argv and env together, their NULLs included, and bytes of their text, NULs included.
ARGS, TEXT = 32, 2048
#: A row's bounds by default, in ms: from a start to its first open, and from SIGTERM to SIGKILL. The open
#: bound is the largest value the row's 16-bit field holds, since 0 there means no bound. It outlasts a start
#: that rejoins a streaming sibling on a host that starts a port's links together (`PortStart.h`: the bus's
#: wait, the leavers', the join's settles and the gate's, 33 s on a Modalix) with the consumer's own start.
OPEN_MS, GRACE_MS = 65535, 8192


def room(name: str, argv: Sequence[str], env: Sequence[str], open_ms: int = OPEN_MS) -> Optional[str]:
    """Why the row `name` does not fit the header's bounds on its command line `argv`, its environment lines
    `env` and its open bound `open_ms`, as libnxs counts them: its entries with both NULLs past `ARGS`, its text
    with each NUL past `TEXT`, or a bound past `OPEN_MS`, which its field would wrap. None where it fits."""
    if open_ms > OPEN_MS:
        return f"{name}: an open bound of {open_ms} ms, past the {OPEN_MS} ms a row holds"
    entries = len(argv) + len(env) + 2
    if entries > ARGS:
        return f"{name}: {entries} entries of command line and environment, past the {ARGS} a row holds"
    text = sum(len(line.encode()) + 1 for line in (*argv, *env))
    if text > TEXT:
        return f"{name}: {text} bytes of command line and environment, past the {TEXT} a row holds"

    return None


__all__ = ["ARGS", "GRACE_MS", "OPEN_MS", "TEXT", "room"]
