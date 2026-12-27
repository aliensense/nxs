# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The downloads the tool keeps under the state store's `downloads/`: one copy of each file a release or a
system package needs. A file is fetched once and lands whole or not at all. A kept file replaces the files of
another release that a glob names, so the directory holds one release of each."""

from __future__ import annotations

import os
import shutil
import urllib.request
from pathlib import Path

from nxs import store

_SUBDIR = "downloads"
#: How long a fetch waits for the server, at the connection and at each read, in milliseconds. A server that
#: takes the connection and then sends nothing would otherwise hold the install for good.
FETCH_TIMEOUT_MS = 16384


def directory() -> Path:
    """The directory the kept downloads sit in, made where the store lacks it."""
    return store.ensure_dir(store.state_dir() / _SUBDIR)


def kept(name) -> Path | None:
    """The kept download `name`; None where none is kept."""
    path = directory() / name
    return path if path.is_file() else None


def fetch(url, name, replaces, say) -> Path:
    """The download `name`: the kept copy where there is one, else `url` fetched whole, its `fetching` line
    said, and kept in place of the kept files the glob `replaces` matches. OSError where the fetch fails or the server
    sends no byte for `FETCH_TIMEOUT_MS`, and nothing is kept then."""
    found = kept(name)
    if found is not None:
        return found
    say(f"fetching {url}")
    return _landed(name, replaces, lambda part: _retrieve(url, part))


def keep(source, name, replaces) -> Path:
    """Keep the file `source` as `name` in place of the kept files the glob `replaces` matches. Keeping the kept
    file itself copies nothing."""
    target = directory() / name
    if Path(source).resolve() == target.resolve():
        _drop(target, replaces)
        return target
    return _landed(name, replaces, lambda part: shutil.copyfile(source, part))


def forget(name) -> None:
    """Drop the kept download `name`, a copy that turned out wrong, and the folder it leaves empty."""
    (directory() / name).unlink(missing_ok=True)
    _prune(directory() / name)


def _retrieve(url: str, part: Path) -> None:
    """`url` written into `part`. OSError where the server sends no byte for `FETCH_TIMEOUT_MS`."""
    with urllib.request.urlopen(url, None, FETCH_TIMEOUT_MS / 1000) as answer, open(part, "wb") as out:
        shutil.copyfileobj(answer, out)


def _landed(name: str, replaces: str, write) -> Path:
    """`name` written whole by `write` into a part file, then renamed in place, and the other kept files the
    glob `replaces` matches dropped. `name` may name a folder of the downloads, made where it lacks. A write
    that fails leaves no part file, and no folder it made."""
    target = directory() / name
    target.parent.mkdir(exist_ok=True)
    part = target.with_name(f".{target.name}.part")
    try:
        write(part)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
        _prune(part)
    _drop(target, replaces)
    return target


def _drop(kept: Path, replaces: str) -> None:
    """Drop the kept files the glob `replaces` matches, `kept` aside, and a folder a dropped file leaves
    empty."""
    stale = [path for path in directory().glob(replaces) if path != kept] if replaces else []
    for path in stale:
        path.unlink(missing_ok=True)
        _prune(path)


def _prune(path: Path) -> None:
    """Remove the folder of the downloads that holds `path` where it is left empty. The downloads directory
    itself stays."""
    folder = path.parent
    if folder != directory() and not any(folder.iterdir()):
        folder.rmdir()


__all__ = ["directory", "fetch", "forget", "keep", "kept"]
