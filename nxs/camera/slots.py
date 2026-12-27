# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The names a camera root's blocks share (ADR 0047). A slot is the steps
one link's blocks take at one point of an order, and an order names a slot
with the port the link's blocks ride. The link source's roles are slots
too, which its own package fills. A schedule name is what an action runs
an image's schedule by. Each block fills the slots of its own plan
(`Plan.fills`)."""

#: A link's NXS Pod brought to its firmware and its personality.
CONVERGED = "converged"
#: A link's head at its first turn, started, and at the frame its port runs.
HEAD_CONFIGURED, HEAD_STARTED, HEAD_RETIMED = "head-configured", "head-started", "head-retimed"
#: A link's head converted to the fast trigger, back to free run, and to free run before a park.
TRIGGER_FAST, TRIGGER_FREE, TRIGGER_PARKED = "trigger-fast", "trigger-free", "trigger-parked"
#: The declared gain on a link's head, and the head in standby.
GAIN, HEAD_PARKED = "gain", "head-parked"
#: A lone head's stream opened and closed, on a port with no NXS Hub.
STREAM_ON, STREAM_OFF = "stream-on", "stream-off"
#: The slot the owner's bring-up names on its connector: the NXS Hub's part, or a lone head's.
UP = "up"
#: The twelve slots.
SLOTS = (CONVERGED, HEAD_CONFIGURED, HEAD_STARTED, HEAD_RETIMED, TRIGGER_FAST, TRIGGER_FREE, TRIGGER_PARKED, GAIN,
         HEAD_PARKED, STREAM_ON, STREAM_OFF, UP)

#: The link source's roles, in the order a link's join runs them: its address, its GMSL link, the
#: head's release, the address translation, the head's reset, and its CSI input.
ROLE_ADDRESS, ROLE_GMSL, ROLE_RELEASE = "source-address", "source-gmsl", "source-release"
ROLE_TRANSLATE, ROLE_RESET, ROLE_CSI = "source-translate", "source-reset", "source-csi"
#: The six roles of a link source.
SOURCE_ROLES = (ROLE_ADDRESS, ROLE_GMSL, ROLE_RELEASE, ROLE_TRANSLATE, ROLE_RESET, ROLE_CSI)

#: The fourteen schedule names: the bring-up, the park, the status read, the reset, the sync, the
#: free run, the gain, the timing, a link's join, its recovery and its listen again while it stays
#: down, the output's gate opened and closed, and a head's reset.
SCHEDULES = ("up", "park", "status", "reset", "sync", "free", "gain", "timing", "join", "recover", "relisten",
             "gate-on", "gate-off", "head-reset")

__all__ = ["CONVERGED", "GAIN", "HEAD_CONFIGURED", "HEAD_PARKED", "HEAD_RETIMED", "HEAD_STARTED", "ROLE_ADDRESS",
           "ROLE_CSI", "ROLE_GMSL", "ROLE_RELEASE", "ROLE_RESET", "ROLE_TRANSLATE", "SCHEDULES", "SLOTS",
           "SOURCE_ROLES", "STREAM_OFF", "STREAM_ON", "TRIGGER_FAST", "TRIGGER_FREE", "TRIGGER_PARKED", "UP"]
