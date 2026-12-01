# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The commands a family or a node adds to the tool. Each registers its name, the call that adds its parser and
the call that runs it, and the tool's parser adds every registered command and dispatches to it."""

from __future__ import annotations

import argparse
import dataclasses
from typing import Any, Callable, Dict, Tuple

from nxs import packages


@dataclasses.dataclass(frozen=True)
class Command:
    """One registered command: its name, the call that adds its parser, the call that runs it, and the
    package that registered it."""

    name: Any
    add_parser: Any
    run: Any
    registrant: Any


#: The registered commands by name, each with the package that registered it (`packages.registrant`).
_COMMANDS: Dict[str, Tuple[str, Command]] = {}


def register(name: str, add_parser: Callable[[Any], None], run: Callable[[argparse.Namespace], int]) -> None:
    """Register the command `name` for the package whose module calls this (`packages.registrant`).
    ValueError naming both packages where another holds the name; the same package registering it again
    replaces its own."""
    registrant = packages.registrant()
    if packages.held_elsewhere(_COMMANDS, name, registrant):
        raise ValueError(f"command {name}: {registrant} registers it, and {_COMMANDS[name][0]} holds it")
    _COMMANDS[name] = (registrant, Command(name, add_parser, run, registrant))


def registered() -> tuple[Command, ...]:
    """Every registered command, by name."""
    return tuple(_COMMANDS[name][1] for name in sorted(_COMMANDS))


def forget(registrant: str) -> None:
    """Drop every command the package `registrant` registered (`packages.drop`)."""
    packages.drop(registrant, _COMMANDS)
