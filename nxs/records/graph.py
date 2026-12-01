# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The records of a graph image and the ENTRIES record of a program of
the SCHEDULE model. A graph image is the records of one rig under an empty
program section: GRAPH_SOURCE names the declaration it compiles,
GRAPH_BLOCKS its blocks (`nxs.records.blocks`), GRAPH_RESOURCES the ports
of its blocks that programs touch (`nxs.records.resources`), GRAPH_SCHEDULES
its schedules by name (`nxs.records.schedules`), GRAPH_PROGRAMS each block's
programs (`nxs.records.programs`) and GRAPH_CONNECTIONS the copies and laws
its composition stages between its blocks (`nxs.records.connections`). Each
`vm` block's program is an image of the owner's store, which names its
entries in ENTRIES and its value outputs in VALUES (`nxs.records.values`).
The layouts are in constants/nxs_map.yaml."""

from __future__ import annotations

import dataclasses
import hashlib
import struct
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.records import blocks as rb
from nxs.records import programs as rp
from nxs.records import resources as rres
from nxs.records import connections as records_connections
from nxs.records import schedules as rsch
from nxs.records.fields import RecordError, _row_name, _u

TrailerRecord = NxsDriverImage.TrailerRecord
ParamKind = NxsDriverImage.ParamKind

GRAPH_SOURCE = TrailerRecord.GRAPH_SOURCE
ENTRIES = TrailerRecord.ENTRIES
GRAPH_CONNECTIONS = TrailerRecord.GRAPH_CONNECTIONS
GRAPH_PROGRAMS = TrailerRecord.GRAPH_PROGRAMS
GRAPH_BLOCKS = TrailerRecord.GRAPH_BLOCKS
GRAPH_RESOURCES = TrailerRecord.GRAPH_RESOURCES
GRAPH_SCHEDULES = TrailerRecord.GRAPH_SCHEDULES
#: The records of a graph image, in the order its trailer holds them.
GRAPH_RECORDS = (GRAPH_SOURCE, GRAPH_BLOCKS, GRAPH_RESOURCES, GRAPH_SCHEDULES, GRAPH_PROGRAMS,
                 GRAPH_CONNECTIONS)
#: The records a graph image cannot run without.
_REQUIRED = (GRAPH_SOURCE, GRAPH_BLOCKS, GRAPH_SCHEDULES, GRAPH_PROGRAMS)

NONE = NxsMap.GRAPH_NONE

_SOURCE = struct.Struct("<16s")
_ENTRY = struct.Struct("<B16s15x")
assert _SOURCE.size == NxsMap.GRAPH_SOURCE_SIZE
assert _ENTRY.size == NxsMap.ENTRY_ROW_SIZE
_NAME_LEN = 16

#: An image of the owner's store by `(name, CRC-32 of its bytes)`, None where the solver holds none.
ImageOf = Callable[[str, int], Optional[bytes]]


def declaration_digest(declaration: bytes) -> bytes:
    """The digest GRAPH_SOURCE carries: the first 16 bytes of the SHA-256
    of `declaration`, the text a root's image composes from
    (`nxs.roots.source`). The record holds no part of that text."""
    return hashlib.sha256(bytes(declaration)).digest()[:NxsMap.GRAPH_DIGEST_SIZE]


@dataclasses.dataclass(frozen=True)
class GraphSource:
    """The declaration a graph image compiles, by its digest."""

    digest: bytes


def encode_source(source: GraphSource, what: str = "graph") -> bytes:
    """The GRAPH_SOURCE payload."""
    digest = bytes(source.digest)
    if len(digest) != NxsMap.GRAPH_DIGEST_SIZE:
        raise RecordError(f"{what}: a declaration digest is {NxsMap.GRAPH_DIGEST_SIZE} B, "
                          f"got {len(digest)}")
    return _SOURCE.pack(digest)


def decode_source(payload: bytes) -> GraphSource:
    """The GRAPH_SOURCE payload back."""
    if len(payload) != _SOURCE.size:
        raise RecordError(f"GRAPH_SOURCE record of {len(payload)} B, the record is "
                          f"{_SOURCE.size} B")
    return GraphSource(digest=bytes(_SOURCE.unpack(payload)[0]))


# ── a program's entries ───────────────────────────────────────────────

def entry_names(program) -> Dict[int, str]:
    """A program's entries by value, from its ENTRIES, `program` an image
    read back (`CompiledDriver`); none for a program that names none."""
    payload = next((bytes(p) for t, p in program.trailer if int(t) == ENTRIES), None)
    return decode_entries(payload) if payload is not None else {}


def encode_entries(entries: Mapping[int, str], what: str = "hub") -> bytes:
    """The ENTRIES payload: each entry and its name, by entry,
    `ENTRIES_MAX` at most, each name once."""
    if len(entries) > NxsMap.ENTRIES_MAX:
        raise RecordError(f"{what}: {len(entries)} entries, an NXS Hub program names "
                          f"{NxsMap.ENTRIES_MAX} at most")
    names = [str(n) for n in entries.values()]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise RecordError(f"{what}: entry {', '.join(twice)} named twice")
    return b"".join(_ENTRY.pack(_u(entry, 8, f"{what} entry"), _row_name(name, _NAME_LEN, f"{what} entry {entry}"))
                    for entry, name in sorted((int(p), n) for p, n in entries.items()))


def decode_entries(payload: bytes) -> Dict[int, str]:
    """The ENTRIES payload back: each entry's name by its value."""
    if len(payload) % _ENTRY.size:
        raise RecordError(f"ENTRIES record of {len(payload)} B is not whole {_ENTRY.size}-byte rows")
    entries: Dict[int, str] = {}
    for pos in range(0, len(payload), _ENTRY.size):
        entry, name = _ENTRY.unpack_from(payload, pos)
        try:
            entries[entry] = name.rstrip(b"\0").decode("ascii")
        except UnicodeDecodeError:
            raise RecordError("ENTRIES name carries a byte past ASCII") from None
    return entries


# ── the composition ──────────────────────────────────────────────────

@dataclasses.dataclass(frozen=True)
class GraphRecords:
    """A graph image's records read back."""

    source: GraphSource
    blocks: Tuple[rb.GraphBlock, ...]
    resources: Tuple[rres.Resource, ...]
    schedules: Tuple[rsch.Schedule, ...]
    programs: Tuple[rp.GraphProgram, ...]
    connections: Tuple[records_connections.Connection, ...]

    def block(self, index: int) -> Optional[rb.GraphBlock]:
        return next((b for b in self.blocks if b.block == index), None)

    def schedule(self, name: str) -> Optional[int]:
        """The index of the schedule named `name`, None for none."""
        return rsch.index_of(self.schedules, name)

    def resource(self, name: str) -> Optional[int]:
        """The index of the resource named `name`, None for none."""
        return next((i for i, r in enumerate(self.resources) if r.name == name), None)


def read_records(trailer: Mapping[int, bytes]) -> GraphRecords:
    """The records of a graph image's trailer, by record type."""
    return GraphRecords(
        source=decode_source(trailer[GRAPH_SOURCE]),
        blocks=tuple(rb.decode_blocks(trailer[GRAPH_BLOCKS])),
        resources=tuple(rres.decode_resources(trailer.get(GRAPH_RESOURCES, b""))),
        schedules=tuple(rsch.decode_schedules(trailer[GRAPH_SCHEDULES])),
        programs=tuple(rp.decode_programs(trailer[GRAPH_PROGRAMS])),
        connections=tuple(records_connections.decode_connections(trailer.get(GRAPH_CONNECTIONS, b""))))


def graph_trailer(records: Sequence[Tuple[int, bytes]], name: str,
                  image_of: Optional[ImageOf] = None) -> List[Tuple[int, bytes]]:
    """The trailer of a graph image named `name` that carries `records`, in
    record order. RecordError names what refuses: a record that is no GRAPH
    record or comes twice, a missing GRAPH_SOURCE, GRAPH_BLOCKS,
    GRAPH_SCHEDULES or GRAPH_PROGRAMS, a block of a resource the image has
    not, a resource of a block it has not, a step of a block or a resource
    it has not or of another resource than its block's, a program of a
    block, a schedule, a resource or a watched block it has not, and a
    connection of a block it has not. With `image_of`, each `vm` block's image
    the solver holds is read: a step's entry is one the image names, and
    a staged value one its parameter takes."""
    by_type = _by_type(records, name)
    read = read_records(by_type)
    blocks = {b.block: b for b in read.blocks}
    _check_blocks(read, blocks, name)
    for s in read.schedules:
        for i, step in enumerate(s.steps):
            _check_step(read, blocks, step, f"{name} schedule {s.name} step {i}", image_of)
    _check_programs(read, blocks, name)
    _check_connections(read, blocks, name)
    return [(t, by_type[t]) for t in GRAPH_RECORDS if t in by_type]


def _by_type(records: Sequence[Tuple[int, bytes]], name: str) -> Dict[int, bytes]:
    """Each GRAPH record's payload by its type: each once, none of another type, every one a
    graph image cannot run without."""
    by_type: Dict[int, bytes] = {}
    for rec_type, payload in records:
        rec_type = int(rec_type)
        if rec_type not in GRAPH_RECORDS:
            raise RecordError(
                f"{name}: record {TrailerRecord._NAMES.get(rec_type, rec_type)} is no GRAPH record")
        if rec_type in by_type:
            raise RecordError(f"{name}: two {TrailerRecord._NAMES[rec_type]} records")
        by_type[rec_type] = bytes(payload)
    for required in _REQUIRED:
        if required not in by_type:
            raise RecordError(f"{name}: no {TrailerRecord._NAMES[required]} record")
    return by_type


def _check_connections(read: GraphRecords, blocks: Mapping[int, rb.GraphBlock], name: str) -> None:
    for connection in read.connections:
        if connection.producer not in blocks or connection.consumer not in blocks:
            raise RecordError(f"{name}: connection {records_connections._text(connection)} names a block the "
                              f"image has not")


def _check_blocks(read: GraphRecords, blocks: Mapping[int, rb.GraphBlock], name: str) -> None:
    for b in read.blocks:
        if b.resource is not None and b.resource >= len(read.resources):
            raise RecordError(f"{name}: block {b.name} belongs to resource {b.resource}, past the "
                              f"{len(read.resources)} the image carries")
    for r in read.resources:
        if r.block not in blocks:
            raise RecordError(f"{name}: resource {r.name} is a port of block {r.block}, which the "
                              f"image has not")


def _check_programs(read: GraphRecords, blocks: Mapping[int, rb.GraphBlock], name: str) -> None:
    for p in read.programs:
        where = f"{name}: program {p.name}"
        _check_program(read, blocks, where, p)
        _check_runs(blocks, where, p)


def _check_program(read: GraphRecords, blocks: Mapping[int, rb.GraphBlock], where: str,
                   p: rp.GraphProgram) -> None:
    """One program row's indices against the image's blocks, schedules and resources."""
    if p.block not in blocks:
        raise RecordError(f"{where} names block {p.block}, which the image has not")
    if p.schedule is not None and p.schedule >= len(read.schedules):
        raise RecordError(f"{where} runs schedule {p.schedule}, past the "
                          f"{len(read.schedules)} the image carries")
    if p.resource is not None and p.resource >= len(read.resources):
        raise RecordError(f"{where} acts for resource {p.resource}, past the "
                          f"{len(read.resources)} the image carries")
    if p.watch_block is not None and p.watch_block not in blocks:
        raise RecordError(f"{where} watches block {p.watch_block}, which the image has not")


def _check_runs(blocks: Mapping[int, rb.GraphBlock], where: str, p: rp.GraphProgram) -> None:
    """A row of neither a schedule nor an entry commits the rows a caller
    stages, which only a block of a registered runner takes: the executor's
    reader refuses it on a `vm` or an `owner` block, and so does the writer.
    The writer alone refuses a witness of no debounce and no limit and a
    followed program past `CONTEXT_POLICIES_MAX`
    (`nxs.records.programs.encode_programs`), images the reader takes: the
    stricter side is the writer."""
    if p.schedule is None and p.entry is None and blocks[p.block].runner in (rb.VM, rb.OWNER):
        raise RecordError(f"{where} of block {blocks[p.block].name} runs neither a schedule nor an entry, "
                          f"which only a block of a registered runner takes")


def _accepts(param, value: int) -> bool:
    values = [int(v) for v in param.values]
    if param.param_type == "range":
        return values[0] <= int(value) <= values[1]
    return int(value) in values


def _check_step(read: GraphRecords, blocks: Mapping[int, rb.GraphBlock], step: rsch.Step,
                where: str, image_of: Optional[ImageOf]) -> None:
    block = _step_block(read, blocks, step, where)
    if block.runner != rb.VM or not block.image or image_of is None:
        return
    data = image_of(block.image, block.image_crc)
    if data is not None:
        _check_image_step(block, step, where, data)


def _step_block(read: GraphRecords, blocks: Mapping[int, rb.GraphBlock], step: rsch.Step,
                where: str) -> rb.GraphBlock:
    """The block a step runs, held to the image's blocks and resources."""
    block = blocks.get(int(step.block))
    if block is None:
        raise RecordError(f"{where}: block {step.block} is none the image's GRAPH_BLOCKS holds")
    if step.resource != NONE and step.resource >= len(read.resources):
        raise RecordError(f"{where}: resource {step.resource} past the {len(read.resources)} the "
                          f"image carries")
    if block.resource is not None and step.resource != block.resource:
        raise RecordError(f"{where}: a step of block {block.name} acts for its resource "
                          f"{read.resources[block.resource].name}")
    if step.overrides and step.at is not None:
        raise RecordError(f"{where}: a step stages an override or runs at another address, not both")
    return block


def _check_image_step(block: rb.GraphBlock, step: rsch.Step, where: str, data: bytes) -> None:
    """A `vm` step held to the image its block runs: an entry it names, a value its parameter takes."""
    from nxs.image_program import load

    program = load(data)
    entries = entry_names(program)
    if entries and step.entry not in entries:
        raise RecordError(f"{where}: entry {step.entry} is none {block.image} names "
                          f"({', '.join(f'{p} {n}' for p, n in sorted(entries.items()))})")
    if step.overrides and entries:
        if step.index >= len(program.params):
            raise RecordError(f"{where}: parameter {step.index} past {block.image}'s "
                              f"{len(program.params)}")
        param = program.params[step.index]
        if not _accepts(param, step.value):
            raise RecordError(f"{where}: {param.name} takes {list(param.values)}, not {step.value}")


# The printer, `nxs personality records`' lines (`nxs.records.graph_text`).
from nxs.records.graph_text import record_lines, step_text  # noqa: E402,F401
