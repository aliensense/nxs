# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The SiMa.ai Modalix host package: its facts in `host.yaml`, its overlays' templates under `boot/`, the
slot function they read (`slots`), its boot loader (`boot`) and its system files under `system/`. Its block
is the host's block over them."""

from nxs.host.block import host_block

BLOCK = host_block(__file__)
