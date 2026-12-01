# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The sensor family's public module, the entry point `sensor` of the group
`nxs.families` (ADR 0047). Its import registers the family's port types
first, the mikroBUS socket a Click personality plugs into and the records a
Click's samples reach their consumers as (`nxs.sensor.port_types`). A
record's size is read from the device when a consumer starts. Its
declaration law refuses records drawn from a node whose Click socket holds
no Click. The family's stream classes live beside it (`nxs.sensor.stream`);
the Click and register base classes and the register tables are the
personality family's DSL core (`nxs.personality.dsl`), which the camera
family shares."""

from nxs import blocks, laws
from nxs._generated_constants import NxsMap
import nxs.sensor.port_types  # noqa: F401 (its import registers the family's port types)


def click_samples(graph, where: str) -> None:
    """The family's declaration law: records drawn from a node with a Click socket are its Click's, so
    a socket that holds no Click is refused, naming the socket and the connection that draws them."""
    for edge in graph.edges:
        port, node = graph.port_of(edge.source), graph.nodes[edge.source[0]]
        socket = node.socket() if port is not None and port.type == NxsMap.PortType.RECORDS else None
        if socket is not None and not any((node.name, socket) in (e.source, e.target) for e in graph.edges):
            place, drawn = f"{where}.connections.{'.'.join(edge.source)}", ".".join(edge.source)
            raise blocks.Refused(f"{place}: {node.name}.{socket} holds no Click, and {drawn} carries its Click's "
                                 f"samples", [f"drop {'.'.join(edge.target)} from connections.{drawn}"], where=place)


laws.declaration(click_samples)
