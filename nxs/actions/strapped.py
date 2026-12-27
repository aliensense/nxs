# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0
"""A pod program for a declared NXS Pod behind an NXS Hub's link whose port is not up. Only a bring-up maps
a link's aliases, so the program reaches the NXS Pod where it straps, inside the scan's isolation of its link
(`camera.scan.strapped`), and the links are given back after it. The root's bus is held for the program as
`nxs generate` holds it (`generate_resident.taken`). A port nxsd runs is refused: holding a link off would drop its
streams, and `nxs down <port>` ends them."""

from __future__ import annotations

import argparse
import copy
import sys
from typing import Callable, Optional

from nxs import blocks, generate_resident, roots

#: The line of a declared NXS Pod that does not answer on a port nxsd runs.
STREAMS = ("{}: {} does not answer at the link's aliases, and no link is held off while the port streams; "
           "nxs down {}, then this command again")


def run(args: argparse.Namespace, program: Callable[[object, argparse.Namespace], int]) -> Optional[int]:
    """`program(client, args)`'s status on the NXS Pod `args.pod` names, at the address it straps, where the
    declaration places it behind a link of a port that is not up; 1 with one line where nxsd runs the port
    or the link keeps the program from running, and 1 for a program that passed where a link does not lock
    again once the links are given back. None where the pod rides no link of a declared root, or the
    link's lock does not read, which leaves the pod's own refusal."""
    from nxs import _libnxs_context as context
    from nxs.actions import resident
    from nxs.camera import scan
    from nxs.suite import default_config_path, schema

    pod = getattr(args, "pod", None)
    if pod is None:
        return None
    path = default_config_path()
    rig = schema.parse(schema.read_declaration(path), path)
    root = next((one for one in rig.roots if pod in roots.tree(rig.graph, one, roots.Composition())), None)
    if root is None:
        return None
    composed = roots.compose(rig.graph, root)
    view = roots.RootView(rig.graph, root, composed.tree, roots.Composition())
    label = scan.link_of(view, pod)
    if label is None:
        return None
    if context.read(root.name).verdict in resident.RUNS:
        print(STREAMS.format(label, pod, root.port), file=sys.stderr)
        return 1
    hold = blocks.find(rig.graph.nodes[root.owner].type).hold(composed)
    try:
        with generate_resident.taken(root.name, hold):
            reached = scan.strapped(view, hold, pod, lambda address: _ran(hold, address, args, program))
    finally:
        hold.close()
    if reached is None:
        return None
    status, lines = reached
    for line in lines:
        print(line, file=sys.stderr)

    # A line said is a failure: what kept the program from running, or a link the push left unlocked.
    return status or int(bool(lines))


def _ran(hold, address: int, args: argparse.Namespace, program: Callable[[object, argparse.Namespace], int]) -> int:
    """`program`'s status on the NXS Pod at `address` on `hold`, its target that address."""
    from nxs.personality._libnxs_pod import I2cPod

    client = I2cPod.on_bus(hold, address)
    at = copy.copy(args)
    at.addr = address
    try:
        return program(client, at)
    finally:
        client.close()


__all__ = ["STREAMS", "run"]
