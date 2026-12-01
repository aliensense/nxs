# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The camera family's C++ sources a node's build takes from the family: the owner side of a link's frames
port, which a node that serves a frames output builds from its one source list. The camera family's wheel
carries the directory, and `nxs.camera.node_build` hands it to the node's build by its CMake variable."""

from __future__ import annotations

from pathlib import Path

#: The owner side of a link's frames port: its directory, and the CMake variable a node's build reads it from.
FRAMES_PORT = Path(__file__).resolve().parent / "frames_port"
FRAMES_PORT_DIR = "NXS_FRAMES_PORT_DIR"
#: The source list in it, which a node's build includes.
FRAMES_PORT_LIST = "frames_port.cmake"
#: The family's sources a node that serves a frames output builds beside its own, as `nxs.camera.node_build` hands
#: them to its build.
SHARED = ((FRAMES_PORT_DIR, FRAMES_PORT),)
