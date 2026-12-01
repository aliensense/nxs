# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The sensor family's public module (ADR 0047), the names a click
personality imports. The click classes and the sample their measure loop
returns, the SPI framing and the checksum a stream verifies, and the
personality family's names a click reads."""

from nxs.personality.dsl.base import ClickPersonality
from nxs.personality.dsl.compiled import Sample
from nxs.personality.dsl.register import RegisterClickPersonality
from nxs.sensor.stream import ChecksumFletcher, I2cCommandClickPersonality, StreamClickPersonality
from nxs.personality.dsl.framing import Crc, SpiFrame
from nxs.personality import (CompiledDriver, CompileError, I2cProfile, Model, Port, PortDirection, PortType,
                             RecordError, Show, SpiProfile, encode_presence, record_fixed, record_number,
                             record_read_table, record_register, record_table, record_uint, record_unpack)

__all__ = [
    "ChecksumFletcher",
    "ClickPersonality",
    "CompileError",
    "CompiledDriver",
    "Crc",
    "I2cCommandClickPersonality",
    "I2cProfile",
    "Model",
    "Port",
    "PortDirection",
    "PortType",
    "RecordError",
    "RegisterClickPersonality",
    "Sample",
    "Show",
    "SpiFrame",
    "SpiProfile",
    "StreamClickPersonality",
    "encode_presence",
    "record_fixed",
    "record_number",
    "record_read_table",
    "record_register",
    "record_table",
    "record_uint",
    "record_unpack",
]
