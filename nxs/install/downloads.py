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


def directory() -> Path:
    """The directory the kept downloads sit in, made where the store lacks it."""
    return store.ensure_dir(store.state_dir() / _SUBDIR)


def kept(name) -> Path | None:
    """The kept download `name`; None where none is kept."""
    path = directory() / name
    return path if path.is_file() else None


def fetch(url, name, replaces, say) -> Path:
    """The download `name`: the kept copy where there is one, else `url` fetched whole, its `fetching` line
    said, and kept in place of the kept files the glob `replaces` matches. OSError where the fetch fails, and
    nothing is kept then."""
    found = kept(name)
    if found is not None:
        return found
    say(f"fetching {url}")
    return _landed(name, replaces, lambda part: urllib.request.urlretrieve(url, str(part)))


def keep(source, name, replaces) -> Path:
    """Keep the file `source` as `name` in place of the kept files the glob `replaces` matches. Keeping the kept
    file itself copies nothing."""
    target = directory() / name
    if Path(source).resolve() == target.resolve():
        _drop(name, replaces)
        return target
    return _landed(name, replaces, lambda part: shutil.copyfile(source, part))


def forget(name) -> None:
    """Drop the kept download `name`, a copy that turned out wrong."""
    (directory() / name).unlink(missing_ok=True)


def _landed(name: str, replaces: str, write) -> Path:
    """`name` written whole by `write` into a part file, then renamed in place, and the other kept files the
    glob `replaces` matches dropped. A write that fails leaves no part file."""
    target = directory() / name
    part = target.with_name(f".{name}.part")
    try:
        write(part)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    _drop(name, replaces)
    return target


def _drop(name: str, replaces: str) -> None:
    """Drop the kept files the glob `replaces` matches, `name` aside."""
    stale = [path for path in directory().glob(replaces) if path.name != name] if replaces else []
    for path in stale:
        path.unlink(missing_ok=True)


__all__ = ["directory", "fetch", "forget", "keep", "kept"]
