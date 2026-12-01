# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The camera family's port types (ADR 0047), at the ids the contract gives them: a multiplexed
CSI-2 stream, a GMSL link, whose law refuses a head joined straight to it, and one sensor's CSI-2
stream, which also feeds a CSI input. Each reaches a tree up, from the port it feeds to its source,
so an owner's connector tops the tree of the blocks that feed it. The frames a camera's consumers
take is an output that feeds every input listed for it, whose law holds a source's encoding to the
ones the input it feeds takes (`joins.encoding_into`). Its import registers these types and the
members of a connector whose values the solver settles, and nothing else: a family that takes a
camera type imports this module alone, and the camera family (`nxs.camera.family`) imports it first."""

from nxs import ports
from nxs._generated_constants import NxsMap
from nxs.camera.joins import encoding_into, head_into_link
from nxs.host.buses import STREAM_INPUTS

PortType = NxsMap.PortType

ports.register(ports.contract_type(PortType.CSI, "csi", limits=("lanes", "rate_mbps"), reach=ports.UP))
ports.register(ports.contract_type(PortType.GMSL, "gmsl", limits=("rate_mbps",), misjoin=head_into_link,
                                   reach=ports.UP))
ports.register(ports.contract_type(PortType.CSI_SENSOR, "csi-sensor", limits=("lanes", "rate_mbps"),
                                   reach=ports.UP))
ports.register(ports.contract_type(PortType.FRAMES, "frames", fans_out=True, join=encoding_into))
ports.solver_settles(*STREAM_INPUTS)
