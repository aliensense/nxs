# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The pins a camera head takes beside its block's own rows, and whether a
block is a camera head. An NXS Pod's description adds them to the camera it
carries, and the camera family re-exports them."""

from typing import Sequence

from nxs._generated_constants import NxsMap
from nxs.records.ports import Port

PortDirection, PortType = NxsMap.PortDirection, NxsMap.PortType

#: A camera's pin: the part on its head, `color` or `mono` (`laws.chromacity`). Without it the
#: camera takes the part its personality declares.
CHROMACITY = "chromacity"
#: A bare camera's pin behind an NXS Hub: the address the host reaches it at, which its
#: serializer translates to the address the head straps.
HOST_ADDRESS = "host_address"


def is_camera(ports: Sequence[Port]) -> bool:
    """Whether a block is a camera head: it feeds a head output and takes
    no head itself (a pod takes one and carries it on)."""
    heads = [port for port in ports if port.type == PortType.CSI_SENSOR]
    return any(port.direction == PortDirection.OUTPUT for port in heads) and not any(
        port.direction == PortDirection.INPUT for port in heads)


__all__ = ["CHROMACITY", "HOST_ADDRESS", "is_camera"]
