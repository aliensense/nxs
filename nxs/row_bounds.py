# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The bounds of one consumer row in libnxs (`nxs_resident.h`): its entries of command line and environment,
and their text, as the resident counts them. The binding refuses a row past them, and compose names the row
that does not fit before any image is written."""

from __future__ import annotations

from typing import Optional, Sequence

#: Entries of a row's argv and env together, their NULLs included, and bytes of their text, NULs included.
ARGS, TEXT = 32, 2048


def room(name: str, argv: Sequence[str], env: Sequence[str]) -> Optional[str]:
    """Why the row `name` does not fit the header's bounds on its command line `argv` and its environment lines
    `env`, as libnxs counts them: its entries with both NULLs past `ARGS`, or its text with each NUL past `TEXT`.
    None where it fits."""
    entries = len(argv) + len(env) + 2
    if entries > ARGS:
        return f"{name}: {entries} entries of command line and environment, past the {ARGS} a row holds"
    text = sum(len(line.encode()) + 1 for line in (*argv, *env))
    if text > TEXT:
        return f"{name}: {text} bytes of command line and environment, past the {TEXT} a row holds"

    return None


__all__ = ["ARGS", "TEXT", "room"]
