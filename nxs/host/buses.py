# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A host's camera connector as ports, with the lines its cable carries as
its members. The bus ports a machine offers by their device's name are the
personality family's (`nxs.personality.buses`)."""

from __future__ import annotations

from typing import Tuple

from nxs._generated_constants import NxsMap
from nxs.personality.dsl.fields import Port

PortDirection = NxsMap.PortDirection
PortType = NxsMap.PortType
#: What the solver stages per stream the connection carries, `<connector>.<name><k>` each, stream
#: k in the order of the streams on the feeding output: the virtual channel it solved for the
#: stream, the bus address of the camera door that serves the stream's camera (0 for a camera
#: with none) and the part on that camera's head, a `SensorPart` code.
STREAM_INPUTS = ("vc", "door", "part")


def connector_ports(connector: str) -> Tuple[Port, ...]:
    """A host's camera `connector` as ports: the connector, its CSI input,
    the I²C output the host masters the bus behind it with, and its reset
    output. The connection into it settles the CSI input's attributes in
    the connector's rows, `<connector>_<attribute>`."""
    return (Port(connector, PortType.CONNECTOR, PortDirection.BUS),
            Port(f"{connector}.csi", PortType.CSI, PortDirection.INPUT),
            Port(f"{connector}.i2c", PortType.I2C, PortDirection.OUTPUT),
            Port(f"{connector}.reset", PortType.GPIO, PortDirection.OUTPUT))


def stream_inputs(connector: str, streams: int) -> Tuple[Port, ...]:
    """The value inputs of a host's camera `connector` per stream place,
    `streams` of them, in the order the solver stages them
    (`STREAM_INPUTS`): what the host's programs read of each stream the connection
    into the connector carries."""
    return tuple(Port(f"{connector}.{name}{k}", PortType.VALUE, PortDirection.INPUT)
                 for k in range(int(streams)) for name in STREAM_INPUTS)


__all__ = ["STREAM_INPUTS", "connector_ports", "stream_inputs"]
