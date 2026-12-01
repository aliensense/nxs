# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What the SiMa package's overlays for U-Boot take of the Modalix carrier's
camera connections: the endpoints' clock property, the routing node's sink
ports each stream rides and a stream's monochrome part."""

from __future__ import annotations

from typing import List, Sequence, Tuple

from nxs._generated_constants import NxsMap, Personality

#: The routing node's output port, after a sink port per stream of the NXS Hub's output.
ROUTE_OUTPUT = 4


def clock(connector, indent: str) -> List[str]:
    """The endpoint property the connection's clock lane takes:
    `clock-continuous` where the clock runs between bursts, as it does
    where the connection leaves the mode unstated, none where it stops
    between them (the Linux video-interfaces binding)."""
    return [f"{indent}clock-continuous;"] if connector.clock_mode != NxsMap.ClockMode.NON_CONTINUOUS else []


def routed(port: str, streams: Sequence) -> Tuple:
    """The streams of connector `port`, a staged one (`nxs.host.Stream`) or
    a stream's node (`nxs.host.boot_records.StreamNode`), each riding the
    routing node's sink port of its place. RuntimeError for a stream past
    the routing node's sink ports."""
    for stream in streams:
        if stream.index >= ROUTE_OUTPUT:
            raise RuntimeError(f"stream {stream.index} of {port} is none of the routing "
                               f"node's sink ports 0 to {ROUTE_OUTPUT - 1}")
    return tuple(streams)


def monochrome(stream) -> bool:
    """Whether a stream's camera is the monochrome part, which its node names by its code."""
    return stream.part == Personality.SensorPart.MONO
