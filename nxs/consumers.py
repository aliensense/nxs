# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The shape of a consumer row and of a need. A block's plan states its
consumer rows (`Plan.consumers`): a process the holder starts while the
row's resource is up and each of its needs reads nonzero, hands the values
of its inputs as they move and ends with SIGTERM, then SIGKILL past its
grace. A row read back from a generation is a mapping of the same fields
(`row_of`). A row's claim is a lock file under the store's run directory,
which the process that opens the row's resource takes (`nxs_claim_take`):
a bring-up beside a claim another process holds is refused with that
holder's line (`claim_refusal`)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, Mapping, Optional, Tuple

from nxs import row_bounds, store

#: The claims' directory under the store's run directory.
CLAIMS = "claims"


@dataclasses.dataclass(frozen=True)
class Need:
    """A value a row reads: a node's value of the row's own root, or of the root `root`."""

    node: str
    value: str
    root: Optional[str] = None


@dataclasses.dataclass(frozen=True)
class Consumer:
    """One consumer row: its name in its root, its command line and the environment lines added to the
    holder's, the resource it serves (None for the whole root), its needs and its inputs, its claim's name,
    the schedule its root runs for the resource at a reported error, the starts that may end by themselves
    before a frame in a row, the bound from a start to the first open and from SIGTERM to SIGKILL."""

    name: str
    argv: Tuple[str, ...]
    env: Mapping[str, str] = dataclasses.field(default_factory=dict)
    resource: Optional[str] = None
    needs: Tuple[Need, ...] = ()
    inputs: Tuple[Need, ...] = ()
    claim: Optional[str] = None
    on_error: Optional[str] = None
    restarts: int = 2
    open_ms: int = 8192
    grace_ms: int = 8192


def row_of(row: Any) -> Consumer:
    """`row` as a `Consumer`: a row read back from a generation, a mapping of its fields, or a row as is."""
    if isinstance(row, Consumer):
        return row
    fields = dict(row)
    fields["argv"] = tuple(fields.get("argv") or ())
    fields["env"] = dict(fields.get("env") or {})
    for key in ("needs", "inputs"):
        fields[key] = tuple(need if isinstance(need, Need) else Need(**need) for need in fields.get(key) or ())

    return Consumer(**fields)


def env_lines(row: Consumer) -> Tuple[str, ...]:
    """The environment lines of `row` as the holder hands them, `KEY=value`."""
    return tuple(f"{key}={value}" for key, value in row.env.items())


def room_refusal(rows: Tuple[Consumer, ...]) -> Optional[str]:
    """The first of `rows` past a row's bounds in libnxs, named with its size and the bound
    (`row_bounds.room`); None where each fits."""
    return next((past for row in rows if (past := row_bounds.room(row.name, row.argv, env_lines(row)))), None)


def claim_path(name: str) -> Path:
    """The claim `name`'s lock file, `<run>/claims/<name>`, its directory made owner-only where missing."""
    claims = store.run_dir() / CLAIMS
    if not claims.is_dir():
        claims.mkdir(mode=0o700, exist_ok=True)

    return claims / name


def claim_refusal(root: str, resource: Optional[str], row: Consumer) -> Optional[str]:
    """The refusal of a bring-up of `resource` of the root `root` (None for the whole root) while another
    process holds the claim of `row`: `<root>/<resource> is held by <line>: stop it, then run this again`,
    None where the row states no claim or nothing holds it."""
    if row.claim is None:
        return None
    holder = store.holder_of(claim_path(row.claim))
    if holder is None:
        return None
    subject = f"{root}/{resource}" if resource else root

    return f"{subject} is held by {holder or 'a process that wrote no line'}: stop it, then run this again"


__all__ = ["CLAIMS", "Consumer", "Need", "claim_path", "claim_refusal", "env_lines", "room_refusal", "row_of"]
