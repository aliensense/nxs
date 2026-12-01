# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A declaration's release, its first key `nxs`: the release's major and minor numbers as text, `nxs: "1.3"`.
The one parse reads it (`nodes.parse_graph`) against the tool's release (`nxs.version.RELEASE`). A file of
the tool's major is read, a later minor among them, as the growth rule reads every document. A file with no
key, or of a release before the first that states one, draws no topic, and `nxs generate --draw` draws it.
A file of another major is refused naming both releases. The key enters no image and no digest."""

from __future__ import annotations

import re
from typing import Any, Mapping, Optional, Tuple

from nxs.suite.schema_base import DeclarationError
from nxs.version import RELEASE

#: The key.
KEY = "nxs"
#: The first release whose declarations state the key and draw their topics.
FIRST = (1, 3)
#: The command that draws a file from before `FIRST` in the current form.
DRAW = "nxs generate --draw"
#: A release as the key states it.
_FORM = re.compile(r"(\d+)\.(\d+)")


def stated() -> str:
    """The key's value a writer states: the tool's release."""
    return RELEASE


def earlier(doc: Mapping[str, Any]) -> bool:
    """Whether the declaration `doc` states no release, or one before `FIRST`: the file `DRAW` draws."""
    release = _release(doc.get(KEY))

    return KEY not in doc or (release is not None and release < FIRST)


def read(doc: Mapping[str, Any], where: str) -> None:
    """Refuse the declaration `doc` read at `where` (DeclarationError, one line) where its key states no release
    this tool reads: none or one before `FIRST`, another major than the tool's, or a value that is no release."""
    if earlier(doc):
        raise DeclarationError(_earlier(where))
    value = doc[KEY]
    release = _release(value)
    if release is None:
        raise DeclarationError(f'{where}.{KEY}: {value!r} is no release: write {KEY}: "{RELEASE}"')
    if release[0] != int(RELEASE.split(".")[0]):
        raise DeclarationError(f"{where}.{KEY}: the declaration is of release {value}, and this tool of {RELEASE}")


def _release(value: Any) -> Optional[Tuple[int, int]]:
    """The major and minor numbers `value` states as a release's text, None for any other value."""
    found = _FORM.fullmatch(value) if isinstance(value, str) else None

    return (int(found[1]), int(found[2])) if found is not None else None


def _earlier(where: str) -> str:
    """The one line of a file from before `FIRST`."""
    return f"{where}: this declaration is from before NXS {FIRST[0]}.{FIRST[1]}.0: {DRAW} draws it"


__all__ = ["DRAW", "FIRST", "KEY", "earlier", "read", "stated"]
