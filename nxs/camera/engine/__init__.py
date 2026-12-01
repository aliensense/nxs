# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The camera engine: register reads and writes over I2C through libnxs's bus
handle (``CamI2c``), which raises `nxs.finding.I2CHandlerError` on a transfer
the bus refuses."""

from .i2c import CamI2c

__all__ = ["CamI2c"]
