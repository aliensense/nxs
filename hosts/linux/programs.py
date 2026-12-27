# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The generic Linux host's own statements beside its roles. Its frame library, the camera family's plain V4L2
session, runs no exposure loop, so a link's exposure and gain are each set's (`HostBlock.runs_loop`)."""

#: The plain V4L2 session writes neither the exposure nor the gain.
NO_EXPOSURE_LOOP = True
