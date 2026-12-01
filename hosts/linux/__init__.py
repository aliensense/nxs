# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The generic Linux host package: its facts in `host.yaml`, claimed where no other host package claims the
machine, and its system file under `system/`. Its block is the host's block over them."""

from nxs.host.block import host_block

BLOCK = host_block(__file__)
