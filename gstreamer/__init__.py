# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The `gstreamer` node package: its block, which states the program `install` (`install.py`) that
`nxs install` runs."""

from __future__ import annotations

from typing import Dict

from nxs.description import Description
from nxs.owner import Run, node_install
from nxs.records.identity import IdentityHead

from . import install


class GstreamerBlock:
    """The block of the `gstreamer` node: no ports, no options, and the program `install`
    (`nxs.owner.Program`), 0 once `nxssrc` is built and installed. InstallError names a refusal by its
    own text."""

    def describe(self) -> Description:
        """The node's description: its type, as `node.yaml` names it."""
        return Description(IdentityHead(compatible=install.NAME, product=install.NAME))

    def options(self, _view) -> Dict[str, object]:
        """The rows a declaration may set on the node: none."""
        return {}

    def install(self, _run: Run) -> int:
        return node_install(install.install)


BLOCK = GstreamerBlock()
