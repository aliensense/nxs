# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The sensor family's port types (ADR 0047), each at the id the contract gives it: the mikroBUS
socket a Click personality plugs into, and the records a Click's samples reach their consumers as.
The records reach no tree and feed every input listed for them. Its import registers these types
and nothing else: a family that takes one imports this module alone, and the sensor family
(`nxs.sensor.family`) imports it first."""

from nxs import ports
from nxs._generated_constants import NxsMap

ports.register(ports.contract_type(NxsMap.PortType.CLICK, "click"))
ports.register(ports.contract_type(NxsMap.PortType.RECORDS, "records", fans_out=True))
