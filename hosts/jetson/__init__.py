# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Jetson host package: its facts in `host.yaml`, its overlay's templates under `boot/`, the slot
function they read (`slots`), and its system files under `system/`. Its block is the host's block over
them."""

from nxs.host.block import host_block

BLOCK = host_block(__file__)
