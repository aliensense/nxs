# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The `ros2` node package: its block, which takes frames and records from
many sources and plans its rows as a consumer of each root they come from
(`consumers.py`), and states the program `install` (`install.py`) that
`nxs install` runs, and the command `nxs ros2`, which it registers at its
import."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional
from nxs.store import load_yaml

from nxs import commands
from nxs._generated_constants import NxsMap
from nxs.compose import Plan
from nxs.description import Description
from nxs.host.page import Node
from nxs.owner import Run, node_install
from nxs.records.identity import IdentityHead
from nxs.records.parameters import named_row
from nxs.records.ports import Port

from . import consumers, install

PortType, PortDirection = NxsMap.PortType, NxsMap.PortDirection

#: The node's facts, beside this module.
NODE_FILE = Path(__file__).resolve().parent / "node.yaml"


class Ros2Block:
    """The block of the `ros2` node: its inputs, its row, its rows as a consumer of each root it takes a
    source from (`consumers`), and the program `install`."""

    def describe(self) -> Description:
        """The node's description: its type, as `node.yaml` names it, its inputs `frames` and `records`, each
        taking many sources, and its row `topic_base`."""
        node_type = str(load_yaml(NODE_FILE.read_text())["type"])
        return Description(IdentityHead(compatible=node_type, product=node_type),
                           ports=(Port(consumers.FRAMES, PortType.FRAMES, PortDirection.INPUT),
                                  Port(consumers.RECORDS, PortType.RECORDS, PortDirection.INPUT)),
                           rows=(named_row(consumers.TOPIC_BASE, consumers.TOPIC_BASES),),
                           collects=(consumers.FRAMES, consumers.RECORDS))

    def options(self, _view) -> Dict[str, object]:
        """The choices a declaration may set beyond the rows: none."""
        return {}

    def compose(self, solved) -> Optional[Plan]:
        """The node's plan in a root it takes a source from: its rows alone (`consumers.plan`)."""
        return consumers.plan(solved)

    def on_host(self) -> Optional[Node]:
        """The node's row of the host page: whether it is installed, for which distribution, and what its ROS 2
        lacks."""
        state = install.state()

        return None if state is None else Node("ros2", install.page_line(state, install.lacks()), state)

    def install(self, _run: Run) -> int:
        """The node's `install` program (`nxs.owner.Program`), as `nxs install` runs every block's: 0 once the
        node installed. InstallError names a refusal by its own text."""
        return node_install(install.install)


def _add_parser(sub) -> None:
    from .cli import add_ros2_parser

    add_ros2_parser(sub)


def _run(args) -> int:
    """`nxs ros2`, its flag-addressed device opened by the opener the command line hands it."""
    from .cli import cmd_ros2

    return cmd_ros2(args, open_target=args.open_target)


BLOCK = Ros2Block()
commands.register("ros2", _add_parser, _run)
