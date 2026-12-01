# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The personality family's port types (ADR 0047): the buses and the lines a personality's device
answers on, at the ids the contract gives them. An output of an I²C or a Cyphal/CAN bus feeds every
port connected to it. Its import registers these types and nothing else: a family that takes one
imports this module alone, and the personality family (`nxs.personality.family`) imports it first."""

from nxs import ports
from nxs._generated_constants import NxsMap

PortType = NxsMap.PortType

ports.register(ports.contract_type(PortType.I2C, "i2c", fans_out=True))
ports.register(ports.contract_type(PortType.CYPHAL_CAN, "cyphal-can", fans_out=True))
ports.register(ports.contract_type(PortType.CYPHAL_SERIAL, "cyphal-serial"))
ports.register(ports.contract_type(PortType.USB, "usb"))
ports.register(ports.contract_type(PortType.UART, "uart"))
ports.register(ports.contract_type(PortType.GPIO, "gpio"))
