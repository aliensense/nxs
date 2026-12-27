# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The shape of a consumer row and of a need. A block's plan states its
consumer rows (`Plan.consumers`): a process the holder starts while the
row's resource is up and each of its needs reads nonzero, hands the values
of its inputs as they move and ends with SIGTERM, then SIGKILL past its
grace. A row read back from a generation is a mapping of the same fields
(`row_of`). A row's claim is a lock file under the store's run directory,
which the process that opens the row's resource takes (`nxs_claim_take`,
or `store.take` at `claim_path`): a bring-up beside a claim another
process holds is refused with that holder's line (`claim_refusal`)."""

from __future__ import annotations

import dataclasses
import errno
import os
import stat
from pathlib import Path
from typing import Any, Mapping, Optional, Tuple

from nxs import row_bounds, store
from nxs.finding import LockRefused

#: The claims' directory under the store's run directory.
CLAIMS = "claims"
#: A claim file's mode, the operator's alone, as libnxs makes it (`Claim.cpp`).
CLAIM_MODE = 0o600
#: The refusal of a claim to a user other than the claims' maker, in libnxs's words.
ANOTHER_USERS = "the store's claims are another user's: run the pipeline as the user who runs nxs"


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
    open_ms: int = row_bounds.OPEN_MS
    grace_ms: int = row_bounds.GRACE_MS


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
    return next((past for row in rows if (past := row_bounds.room(row.name, row.argv, env_lines(row), row.open_ms))),
                None)


def claim_path(name: str) -> Path:
    """The claim `name`'s lock file for a take, `<run>/claims/<name>`, its directory made owner-only where
    missing. A take never makes `<run>`, the tool's holder's to make, so the user's who runs nxs:
    FileNotFoundError where it is missing, nothing made. PermissionError in `ANOTHER_USERS`'s words, before
    anything is made, where the claims' directory, else `<run>` where the claims' is missing, is another user's
    than this process's effective user, root's included. The store's own directory is its group's, so its owner
    decides nothing. Both directories are judged where they stand, no link followed: a link or anything that is
    no directory at either is `LockRefused` in the store's words, before anything is made."""
    run = store.state_dir() / store.RUN_DIR
    claims = run / CLAIMS
    lock = claims / name
    run_owner = _owner(run, lock)
    if run_owner is None:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(run))
    owner = _owner(claims, lock)
    if (run_owner if owner is None else owner) != os.geteuid():
        raise PermissionError(errno.EACCES, ANOTHER_USERS, str(claims))
    if owner is None:
        # Another take may make it first, as libnxs's take allows: a link laid there meanwhile is the lock's to refuse.
        claims.mkdir(mode=0o700, exist_ok=True)

    return lock


def _owner(path: Path, lock: Path) -> Optional[int]:
    """The user id that owns the directory `path` where it stands, no link followed, None where none stands.
    `LockRefused` for the lock file `lock` where `path` is a link or no directory."""
    try:
        found = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(found.st_mode):
        raise LockRefused(errno.ENOTDIR, str(lock), store.LINKED_DIR, str(path))

    return found.st_uid


def take_claim(name: str, line: str) -> int:
    """The claim `name` taken with `line` (`store.take`), its file made and kept at `CLAIM_MODE`: the descriptor,
    which holds the claim until it closes."""
    return store.take(claim_path(name), line, CLAIM_MODE)


def claim_holder(name: str) -> Optional[str]:
    """The line of the process that holds the claim `name` (`store.holder_of`), None where it is free or no
    file stands. A read makes nothing, whoever reads, and keeps the file at `CLAIM_MODE`."""
    return store.holder_of(store.state_dir() / store.RUN_DIR / CLAIMS / name, CLAIM_MODE)


def claim_refusal(root: str, resource: Optional[str], row: Consumer) -> Optional[str]:
    """The refusal of a bring-up of `resource` of the root `root` (None for the whole root) while another
    process holds the claim of `row`: `<root>/<resource> is held by <line>: stop it, then run this again`,
    None where the row states no claim or nothing holds it."""
    if row.claim is None:
        return None
    holder = claim_holder(row.claim)
    if holder is None:
        return None

    return held_line(f"{root}/{resource}" if resource else root, holder)


def link_claim(port: str, link: str) -> str:
    """The claim of the link `link` of the port `port`, `<port>-<link>`, by the names its capture file states:
    the one name a camera node's row, `nxssrc` and a root's bring-up give the link's claim."""
    return "-".join((port, link))


def link_refusal(subject: str, claim: str) -> Optional[str]:
    """The refusal of a bring-up of `subject` while another process holds the link's claim `claim`, in
    `claim_refusal`'s words; None where nothing holds it."""
    holder = claim_holder(claim)

    return held_line(subject, holder) if holder is not None else None


def take_failure(subject: str, failed: Exception) -> str:
    """The line of a take or read of a claim on `subject` that failed with `failed`, in libnxs's words: the
    holder's line for `store.Held` (`held_line`), the fact and repair of a `LockRefused`, `ANOTHER_USERS` for a
    PermissionError, else `<subject>: the link's claim did not take (<error>)`."""
    if isinstance(failed, store.Held):
        return held_line(subject, failed.holder)
    if isinstance(failed, LockRefused):
        return failed.text
    if isinstance(failed, PermissionError):
        return f"{subject}: {ANOTHER_USERS}"

    return f"{subject}: the link's claim did not take ({getattr(failed, 'strerror', None) or failed})"


def held_line(subject: str, holder: str) -> str:
    """The line that refuses a start on `subject` while the process `holder` names holds its claim:
    `<subject> is held by <holder>: stop it, then run this again`."""
    return f"{subject} is held by {holder or store.NO_LINE}: stop it, then run this again"


__all__ = ["ANOTHER_USERS", "CLAIMS", "CLAIM_MODE", "Consumer", "Need", "claim_holder", "claim_path",
           "claim_refusal", "env_lines", "held_line", "link_claim", "link_refusal", "room_refusal", "row_of",
           "take_claim", "take_failure"]
