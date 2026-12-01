# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The values the Modalix's overlay templates take that no fact states as it stands: the connection's lanes
as cells and its link frequency, the capture chain's nodes, the routing node's ports and each stream's node.

The CSI port's capture chain and one raw input per stream's virtual channel are enabled. The NXS Hub's
output reaches the receiver's one input through a routing node, a sink port per stream place and the output
after them. A stream's node is the door driver's on the connector's mux branch at the stream's address,
passive where no camera door serves it or the host does not own the port. It carries its head's whole mode
table at the connector's lanes and rate, so the door binds while no pod answers at it, and a passive node
carries the rows it offers as its controls."""

from __future__ import annotations

from typing import Any, Sequence

from nxs._generated_constants import NxsMap, Personality
from nxs.records.fields import mode_cells

#: The CSI port's capture chain, each node's label before the port's number.
CHAIN = ("csi", "mipi_dphy_rx", "axi_vdma", "v4l2vdma", "v4l2video")
#: The routing node's output port, after a sink port per stream place of the NXS Hub's output.
ROUTE_OUTPUT = 4
#: Where a node property's cells continue on its next line.
CELLS_BREAK = ",\n\t\t\t"


def slots(package, solved) -> tuple[dict[str, str], dict[str, Any]]:
    """The values and the children's rows the overlay of the port `solved` reads takes beyond its facts."""
    del package
    csi, port = solved.connector.boot["csi"], solved.port
    rate, lanes = int(solved.settled.get("rate_mbps", 0)), int(solved.settled.get("lanes", 0))
    values = {"cells": " ".join(str(lane + 1) for lane in range(lanes)),
              "freq": str(rate * 1_000_000 // 2)}
    if solved.settled.get("clock_mode") != NxsMap.ClockMode.NON_CONTINUOUS:
        values["continuous"] = ""
    enabled = [f"{label}{csi}" for label in CHAIN] + [f"raw{csi}{s.vc}in" for s in sorted(solved.streams, key=_vc)]
    route = [{"reg": str(s.index), "end": f"s{s.index}", "remote": f"nxs_{port}_door_s{s.index}", "vc": str(s.vc)}
             for s in solved.streams]
    route.append({"reg": str(ROUTE_OUTPUT), "end": "out", "remote": f"csi{csi}0in", "output": ""})
    return values, {"enabled": [{"label": label} for label in enabled], "route": route,
                    "stream": [_node(solved, stream, rate, lanes) for stream in solved.streams]}


def _node(solved, stream, rate: int, lanes: int) -> dict[str, str]:
    """A stream's node: its address, its form, its part, its head's mode table and a passive node's rows."""
    row = {"index": str(stream.index), "node": f"{stream.addr:x}", "reg": f"{stream.addr:#04x}"}
    if stream.form.value == "passive":
        row["passive"] = ""
    if stream.part == Personality.SensorPart.MONO:
        row["monochrome"] = ""
    modes = mode_cells(solved.heads.get(stream.index, b""), rate, lanes, f"stream {stream.index}")
    for name, cells in (("modes", modes), ("rows", solved.controls.get(stream.index, ()))):
        if cells:
            row[name] = _cells(cells)
    return row


def _cells(rows: Sequence[Sequence[int]]) -> str:
    """A node property's value, one cell tuple a row."""
    return CELLS_BREAK.join(f"<{' '.join(str(cell) for cell in row)}>" for row in rows)


def _vc(stream) -> int:
    return stream.vc
