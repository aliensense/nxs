# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The GRAPH_PORTS record of a graph image: one `GRAPH_PORT_ROW_SIZE` row for
each CSI output of its blocks, in the `GraphPortField` layout of
constants/nxs_map.yaml, `GRAPH_PORTS_MAX` rows at most. A row names the
block by its index in the image's GRAPH_BLOCKS, the output's lanes, its lane
rate in Mbps and the output port's name. A lanes or rate field compose does
not know reads 0. `find` gives the row of a block's output by the port's
name, and the executor reads none. An image without the record has no
row."""

from __future__ import annotations

import dataclasses
from typing import List, Optional, Sequence

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.records.fields import RecordError, _row_name, _u, layout_struct

GRAPH_PORTS = NxsDriverImage.TrailerRecord.GRAPH_PORTS
Field = NxsMap.GraphPortField
#: Bytes of the port's name; a name keeps its last byte NUL.
NAME_LEN = NxsMap.GRAPH_PORT_ROW_SIZE - Field.NAME
#: One row: the block, the lanes, the lane rate and the name, the reserved bytes 0.
ROW = layout_struct(NxsMap.GRAPH_PORT_ROW_SIZE, (
    (Field.BLOCK, "B"), (Field.LANES, "B"), (Field.RATE_MBPS, "H"), (Field.NAME, f"{NAME_LEN}s")))


@dataclasses.dataclass(frozen=True)
class GraphPort:
    """One CSI output of a block of a graph image: the block's index, the output port's name (`csi.csi`), its
    lanes and its lane rate in Mbps, 0 for a value compose does not know."""

    block: int
    name: str
    lanes: int = 0
    rate_mbps: int = 0


def encode_ports(ports: Sequence[GraphPort], what: str = "graph") -> bytes:
    """The GRAPH_PORTS payload, `GRAPH_PORTS_MAX` rows at most, each block's output once. RecordError names a
    row past the bound, an output twice, and a field past its width."""
    if len(ports) > NxsMap.GRAPH_PORTS_MAX:
        raise RecordError(f"{what}: {len(ports)} CSI outputs, a graph image carries {NxsMap.GRAPH_PORTS_MAX} at "
                          f"most")
    _once(ports, what)
    out = bytearray()
    for port in ports:
        where = f"{what} CSI output {port.name}"
        out += ROW.pack(_u(port.block, 8, f"{where} block"), _u(port.lanes, 8, f"{where} lanes"),
                        _u(port.rate_mbps, 16, f"{where} rate"), _row_name(port.name, NAME_LEN, where))
    return bytes(out)


def _once(ports: Sequence[GraphPort], what: str) -> None:
    """RecordError for a block's output stated twice."""
    ends = [(int(port.block), str(port.name)) for port in ports]
    twice = next((end for end in ends if ends.count(end) > 1), None)
    if twice is not None:
        raise RecordError(f"{what}: block {twice[0]}'s CSI output {twice[1]} comes twice")


def decode_ports(payload: bytes) -> List[GraphPort]:
    """The GRAPH_PORTS payload back to its rows. RecordError names a record of no whole number of rows, one past
    `GRAPH_PORTS_MAX` rows, a name that is not ASCII, fills its field or carries a byte after its NUL, and a
    block's output twice."""
    if len(payload) % ROW.size:
        raise RecordError(f"GRAPH_PORTS record of {len(payload)} B is not whole {ROW.size}-byte rows")
    if len(payload) // ROW.size > NxsMap.GRAPH_PORTS_MAX:
        raise RecordError(f"GRAPH_PORTS record of {len(payload) // ROW.size} rows, a graph image carries "
                          f"{NxsMap.GRAPH_PORTS_MAX} at most")
    out = []
    for at in range(0, len(payload), ROW.size):
        block, lanes, rate, name = ROW.unpack_from(payload, at)
        if 0 not in name:
            raise RecordError(f"GRAPH_PORTS row {at // ROW.size}: its name fills its {NAME_LEN} B")
        raw, _, after = name.partition(b"\0")
        if after.strip(b"\0"):
            raise RecordError(f"GRAPH_PORTS row {at // ROW.size}: its name carries a byte after its NUL")
        try:
            text = raw.decode("ascii")
        except UnicodeDecodeError:
            raise RecordError(f"GRAPH_PORTS row {at // ROW.size}: its name carries a byte past ASCII") from None
        out.append(GraphPort(block=block, name=text, lanes=lanes, rate_mbps=rate))
    _once(out, "graph")
    return out


def find(ports: Sequence[GraphPort], block: int, name: str) -> Optional[GraphPort]:
    """The row of block `block`'s output `name`, None for none."""
    return next((port for port in ports if port.block == block and port.name == name), None)


def settled(lanes: int, rate_mbps: int) -> str:
    """An output's lanes and lane rate as a line says them, `2 lanes at 2400 Mbps`; a 0, which compose knows
    none of, as `lanes unknown` or `rate unknown`."""
    if lanes and rate_mbps:
        return f"{lanes} lanes at {rate_mbps} Mbps"

    return f"{f'{lanes} lanes' if lanes else 'lanes unknown'}, {f'{rate_mbps} Mbps' if rate_mbps else 'rate unknown'}"


def lines(payload: bytes, blocks: Sequence[str] = ()) -> List[str]:
    """The lines `nxs personality records` prints under a GRAPH_PORTS record, each block by the name `blocks`
    gives its index: `nxs-hub1 csi.csi 2 lanes at 2400 Mbps`."""
    return [f"{_named(port.block, blocks)} {port.name} {settled(port.lanes, port.rate_mbps)}"
            for port in decode_ports(payload)]


def _named(block: int, blocks: Sequence[str]) -> str:
    return blocks[block] if 0 <= block < len(blocks) and blocks[block] else f"block {block}"


__all__ = ["GRAPH_PORTS", "NAME_LEN", "ROW", "GraphPort", "decode_ports", "encode_ports", "find", "lines", "settled"]
