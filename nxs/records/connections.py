# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The GRAPH_CONNECTIONS record of a graph image: every connection its
composition stages between two of its blocks, one `CONNECTION_ROW_SIZE` row each
in the `ConnectionField` layout of constants/nxs_map.yaml. A row names the block
that produces and its port, the block that consumes and its port, and its
`ConnectionKind`: a value the executor copies or a law. A block is its index
in the image's GRAPH_BLOCKS."""

from __future__ import annotations

import dataclasses
import struct
from typing import Dict, List, Optional, Sequence

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.records.fields import RecordError

GRAPH_CONNECTIONS = NxsDriverImage.TrailerRecord.GRAPH_CONNECTIONS
ConnectionKind = NxsMap.ConnectionKind
#: The port a law connection names at both ends: the laws a block publishes, and the code that reads them.
LAWS = "laws"

#: One row: producer, its port, consumer, its port, the kind, the reserved byte.
_ROW = struct.Struct("<B14sB14sBx")
assert _ROW.size == NxsMap.CONNECTION_ROW_SIZE
assert struct.calcsize("<B14s") == NxsMap.ConnectionField.CONSUMER
assert struct.calcsize("<B14sB14s") == NxsMap.ConnectionField.KIND
#: Bytes of a port's name; a name of this length carries no NUL.
NAME_LEN = NxsMap.ConnectionField.CONSUMER - NxsMap.ConnectionField.PRODUCER_PORT


@dataclasses.dataclass(frozen=True)
class Connection:
    """One connection between two blocks of a graph image: the producing
    block and its port, the consuming block and its port, its `ConnectionKind`."""

    producer: int
    producer_port: str
    consumer: int
    consumer_port: str
    kind: int


def into(connections: Sequence[Connection], consumer: int, port: str) -> Optional[Connection]:
    """The connection into `consumer`'s port `port`, None when none feeds it."""
    return next((r for r in connections if r.consumer == consumer and r.consumer_port == port), None)


def encode_connections(connections: Sequence[Connection], what: str = "graph") -> bytes:
    """The GRAPH_CONNECTIONS payload, `GRAPH_CONNECTIONS_MAX` rows at most, each
    connection once and each value input fed once."""
    if len(connections) > NxsMap.GRAPH_CONNECTIONS_MAX:
        raise RecordError(f"{what}: {len(connections)} connections, a graph carries "
                          f"{NxsMap.GRAPH_CONNECTIONS_MAX} at most")
    if len(set(connections)) != len(connections):
        twice = next(r for r in connections if connections.count(r) > 1)
        raise RecordError(f"{what}: the connection {_text(twice)} comes twice")
    fed: Dict[tuple, Connection] = {}
    for connection in connections:
        end = (connection.consumer, connection.consumer_port)
        if connection.kind == ConnectionKind.VALUE and end in fed:
            raise RecordError(f"{what}: {_text(connection)} feeds an input {_text(fed[end])} feeds, "
                              f"and a value input takes one source")
        if connection.kind == ConnectionKind.VALUE:
            fed[end] = connection
    return b"".join(_encode_row(r, what) for r in connections)


def decode_connections(payload: bytes) -> List[Connection]:
    """The GRAPH_CONNECTIONS payload back to its rows."""
    if len(payload) % _ROW.size:
        raise RecordError(f"GRAPH_CONNECTIONS record of {len(payload)} B is not whole "
                          f"{_ROW.size}-byte rows")
    out = []
    for pos in range(0, len(payload), _ROW.size):
        producer, out_port, consumer, in_port, kind = _ROW.unpack_from(payload, pos)
        try:
            names = [p.rstrip(b"\0").decode("ascii") for p in (out_port, in_port)]
        except UnicodeDecodeError:
            raise RecordError("GRAPH_CONNECTIONS row carries a byte past ASCII") from None
        out.append(Connection(producer, names[0], consumer, names[1], kind))
    return out


def lines(payload: bytes, blocks: Sequence[str] = ()) -> List[str]:
    """The lines `nxs personality records` prints under a GRAPH_CONNECTIONS
    record, each block by the name `blocks` gives its index."""
    return [_text(r, blocks) for r in decode_connections(payload)]


def _text(connection: Connection, blocks: Sequence[str] = ()) -> str:
    def name(index: int) -> str:
        return blocks[index] if 0 <= index < len(blocks) and blocks[index] else f"block {index}"

    kind = ConnectionKind._NAMES.get(connection.kind, str(connection.kind)).lower()
    return (f"{name(connection.producer)} {connection.producer_port} -> "
            f"{name(connection.consumer)} {connection.consumer_port} ({kind})")


def _encode_row(connection: Connection, what: str) -> bytes:
    where = f"{what} connection {connection.producer_port} -> {connection.consumer_port}"
    if connection.kind not in ConnectionKind._NAMES:
        raise RecordError(f"{where}: kind {connection.kind} is no ConnectionKind")
    names = []
    for block, port in ((connection.producer, connection.producer_port), (connection.consumer, connection.consumer_port)):
        if not 0 <= int(block) < NxsMap.CONTEXT_SLICES_MAX:
            raise RecordError(f"{where}: block {block} past the {NxsMap.CONTEXT_SLICES_MAX} "
                              f"a port Context holds")
        try:
            name = str(port).encode("ascii")
        except UnicodeEncodeError:
            raise RecordError(f"{where}: {port!r} is not ASCII") from None
        if not name or len(name) > NAME_LEN:
            raise RecordError(f"{where}: a connection names a port in 1 to {NAME_LEN} characters, "
                              f"and {port!r} takes {len(name)}")
        names.append(name)
    return _ROW.pack(int(connection.producer), names[0], int(connection.consumer), names[1], int(connection.kind))


__all__ = ["GRAPH_CONNECTIONS", "LAWS", "NAME_LEN", "Connection", "ConnectionKind", "decode_connections",
           "encode_connections", "into", "lines"]
