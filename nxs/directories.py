# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The directory installers a family adds to the tool's `install`. Each registers the call that says whether
it installs a directory and the call that installs one. The installers are asked in the order they registered,
which is the families' load order, and a family whose module did not import is not asked."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from nxs import packages


@dataclasses.dataclass(frozen=True)
class Installer:
    """One registered directory installer: whether it installs a directory, the call that installs one, and
    the package that registered it."""

    claims: Any
    install: Any
    registrant: Any


#: The registered installers by the package that registered each (`packages.registrant`).
_INSTALLERS: Dict[str, Tuple[str, Installer]] = {}


def register(claims: Callable[[Path], bool], install: Callable[[Path, Callable], int]) -> None:
    """Register a directory installer for the package whose module calls this (`packages.registrant`): `claims`
    says whether it installs a directory, and `install` installs one. The same package registering again
    replaces its own installer and keeps its place."""
    registrant = packages.registrant()
    _INSTALLERS[registrant] = (registrant, Installer(claims, install, registrant))


def claiming(path: Path) -> Optional[Installer]:
    """The first installer, in registration order once the families load, that claims the directory `path`;
    None for none. A family whose module did not import is not asked, whatever it registered before."""
    unloaded = set(packages.families()) - set(packages.load_families())
    return next((held for registrant, held in _INSTALLERS.values()
                 if registrant not in unloaded and held.claims(path)), None)
