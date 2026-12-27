# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The records of a graph image and the ENTRIES record of a program of
the SCHEDULE model. A graph image is the records of one rig under an empty
program section: GRAPH_SOURCE names the declaration it compiles,
GRAPH_BLOCKS its blocks (`nxs.records.blocks`), GRAPH_RESOURCES the ports
of its blocks that programs touch (`nxs.records.resources`), GRAPH_SCHEDULES
its schedules by name (`nxs.records.schedules`), GRAPH_PROGRAMS each block's
programs (`nxs.records.programs`), GRAPH_CONNECTIONS the copies and laws
its composition stages between its blocks (`nxs.records.connections`) and
GRAPH_PORTS the lanes and lane rate of each CSI output of its blocks
(`nxs.records.graph_ports`). Each `vm` block's program is an image of the
owner's store, which names its entries in ENTRIES and its value outputs in
VALUES (`nxs.records.values`). The layouts are in constants/nxs_map.yaml."""

from __future__ import annotations

import dataclasses
import hashlib
import struct
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.records import blocks as rb
from nxs.records import graph_ports as rgp
from nxs.records import programs as rp
from nxs.records import resources as rres
from nxs.records import connections as records_connections
from nxs.records import schedules as rsch
from nxs.records.fields import RecordError, _check_graph_count, _row_name, _u
from nxs.records.stages import _check_staging

TrailerRecord = NxsDriverImage.TrailerRecord
ParamKind = NxsDriverImage.ParamKind
ExecutionModel = NxsDriverImage.ExecutionModel

GRAPH_SOURCE = TrailerRecord.GRAPH_SOURCE
ENTRIES = TrailerRecord.ENTRIES
GRAPH_CONNECTIONS = TrailerRecord.GRAPH_CONNECTIONS
GRAPH_PROGRAMS = TrailerRecord.GRAPH_PROGRAMS
GRAPH_BLOCKS = TrailerRecord.GRAPH_BLOCKS
GRAPH_RESOURCES = TrailerRecord.GRAPH_RESOURCES
GRAPH_SCHEDULES = TrailerRecord.GRAPH_SCHEDULES
GRAPH_PORTS = TrailerRecord.GRAPH_PORTS
#: The records of a graph image, in the order its trailer holds them.
GRAPH_RECORDS = (GRAPH_SOURCE, GRAPH_BLOCKS, GRAPH_RESOURCES, GRAPH_SCHEDULES, GRAPH_PROGRAMS,
                 GRAPH_CONNECTIONS, GRAPH_PORTS)
#: The records a graph image cannot run without.
_REQUIRED = (GRAPH_SOURCE, GRAPH_BLOCKS, GRAPH_SCHEDULES, GRAPH_PROGRAMS)

NONE = NxsMap.GRAPH_NONE

_SOURCE = struct.Struct("<16s")
_ENTRY = struct.Struct("<B16s15x")
assert _SOURCE.size == NxsMap.GRAPH_SOURCE_SIZE
assert _ENTRY.size == NxsMap.ENTRY_ROW_SIZE
_NAME_LEN = 16
#: The name field of a block, a resource, a schedule and a program row.
_ROW_NAME_LEN = NxsMap.BLOCK_NAME_LEN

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
    ports: Tuple[rgp.GraphPort, ...] = ()

    def block(self, index: int) -> Optional[rb.GraphBlock]:
        return next((b for b in self.blocks if b.block == index), None)

    def schedule(self, name: str) -> Optional[int]:
        """The index of the schedule named `name`, None for none."""
        return rsch.index_of(self.schedules, name)

    def resource(self, name: str) -> Optional[int]:
        """The index of the resource named `name`, None for none."""
        return next((i for i, r in enumerate(self.resources) if r.name == name), None)


def _read_records(trailer: Mapping[int, bytes], name: Optional[str] = None) -> GraphRecords:
    """The records of a graph image's trailer, each type once, by record type, held to the rules the kernel's
    parse holds: the writer and the reader share these checks, each from one function. RecordError, naming
    the image `name` where one is given, for a record every graph image carries that it lacks, a table past
    its most rows, no block, a block index past a port Context, blocks out of rising order, a name that fills
    its field, no runner, staging or an entry parameter past a block's list, a block of a resource the image
    has not, a resource of a block it has not, a schedule past its most steps, a step of a block or a resource
    it has not or of another resource than its block's, a program of a schedule and an entry, of an event or
    an edge no kind names, of a block, a schedule, a resource or a watched block it has not or a watched block
    of no value, one that escalates past the rows or to its own, more followed programs than a port Context
    follows, a connection of a block it has not or of a kind no `ConnectionKind` names, and a CSI output of a
    block it has not."""
    at = f"{name}: " if name is not None else ""
    if missing := [TrailerRecord._NAMES[required] for required in _REQUIRED if required not in trailer]:
        raise RecordError(at + ", ".join(f"no {record} record" for record in missing))
    read = GraphRecords(
        source=decode_source(trailer[GRAPH_SOURCE]),
        blocks=tuple(rb.decode_blocks(trailer[GRAPH_BLOCKS])),
        resources=tuple(rres.decode_resources(trailer.get(GRAPH_RESOURCES, b""))),
        schedules=tuple(rsch.decode_schedules(trailer[GRAPH_SCHEDULES])),
        programs=tuple(rp.decode_programs(trailer[GRAPH_PROGRAMS])),
        connections=tuple(records_connections.decode_connections(trailer.get(GRAPH_CONNECTIONS, b""))),
        ports=tuple(rgp.decode_ports(trailer.get(GRAPH_PORTS, b""))))
    blocks = {b.block: b for b in read.blocks}
    _check_blocks(read, blocks, at)
    rsch._check_fit(read.schedules, f"{at}GRAPH_SCHEDULES")
    for s in read.schedules:
        _row_name(s.name, _ROW_NAME_LEN, f"{at}schedule {s.name}", allow_empty=True)
        for i, step in enumerate(s.steps):
            _step_block(read, blocks, step, _step_where(name, s, i))
    _check_programs(read, blocks, at)
    _check_connections(read, blocks, at)
    _check_ports(read, blocks, at)

    return read


def read_image(image: bytes, name: Optional[str] = None) -> GraphRecords:
    """The records of the graph image of bytes `image`, read in its trailer's order: the one reader of an
    image's graph records. RecordError, naming the image `name` where one is given, for an image
    the loader refuses, with its reason, for a graph record it carries twice, and for each refusal the records'
    own reader (`_read_records`) and their decoders make, as the device refuses the image. An image of another
    model than a schedule's, past a schedule's cap (`nxs.image.image_cap`, the writer's), of a format this
    release does not read (`nxs.image.format_refusal`) or with a section before its trailer
    (`_check_sections`) is refused too."""
    where = f"{name}: " if name is not None else ""
    program = _graph_program(bytes(image), where)
    trailer = [(int(t), bytes(p)) for t, p in program.trailer]
    types = [t for t, _ in trailer if t in GRAPH_RECORDS]
    if (twice := next((t for t in types if types.count(t) > 1), None)) is not None:
        raise RecordError(f"{where}two {TrailerRecord._NAMES[twice]} records")
    try:
        return _read_records(dict(trailer), name)
    except RecordError as exc:
        # A decoder knows no image: its refusal takes the name here, once.
        if str(exc).startswith(where):
            raise
        raise RecordError(f"{where}{exc}") from None


def loads(image: bytes) -> bool:
    """Whether the loader reads the bytes `image` as an image at all, as it reads none that a power cut left empty or
    cut. An image it reads may still be refused by its records (`read_image`)."""
    from nxs.image_model import CompileError
    from nxs.image_program import load

    try:
        load(image)
    except (ValueError, CompileError):
        return False

    return True


def _graph_program(image: bytes, where: str) -> Any:
    """The program the loader reads from the graph image of bytes `image`. RecordError after `where` for an
    image the loader refuses, with its reason, of a format this release does not read
    (`nxs.image.format_refusal`), of another model than a schedule's, with a section before its trailer
    (`_check_sections`) or past a schedule's cap (`nxs.image.image_cap`, the writer's)."""
    from nxs.image import REBUILD_HINT, format_refusal, image_cap
    from nxs.image_model import CompileError
    from nxs.image_program import load

    def rebuilt(refusal: Any) -> str:
        # A loader's refusal names the upload that rebuilds a personality: a compose rebuilds a root's image.
        return str(refusal).replace(REBUILD_HINT, "rebuild it: nxs compose")

    try:
        program = load(image)
    except (ValueError, CompileError) as exc:
        raise RecordError(f"{where}{rebuilt(exc)}") from None
    if (refused := format_refusal(image[4], image[5])) is not None:
        raise RecordError(f"{where}{rebuilt(refused)}")
    if int(program.model) != ExecutionModel.SCHEDULE:
        raise RecordError(f"{where}a {ExecutionModel._NAMES.get(int(program.model), program.model)} image, and a "
                          f"graph image is a SCHEDULE image")
    _check_sections(program, where)
    if len(image) > image_cap(program.model):
        raise RecordError(f"{where}a {len(image)} B image, past the {image_cap(program.model)} B a SCHEDULE image "
                          f"takes")

    return program


def _check_sections(program: Any, at: str) -> None:
    """Refuse a graph image that carries a section before its trailer: a parameter, an output, a bus profile,
    a probe value or address, or a seal. A graph image is its records under an empty program section:
    `nxs.image.compose_graph` writes none and `read_image` reads none. RecordError names the section, after
    `at`."""
    stated = (("parameter", program.params), ("output", program.output_fields), ("bus profile", program.bus_config),
              ("probe value", program.who_am_i_values), ("probe address", program.i2c_addrs))
    for what, held in stated:
        if held:
            raise RecordError(f"{at}a graph image carries no {what}, and this one states {len(held)}")
    if program.flags & NxsDriverImage.IMAGE_FLAG_SEALED:
        raise RecordError(f"{at}a graph image carries no seal, and this one is sealed")


def graph_trailer(records: Sequence[Tuple[int, bytes]], name: str,
                  image_of: Optional[ImageOf] = None) -> List[Tuple[int, bytes]]:
    """The trailer of a graph image named `name` that carries `records`, in
    record order. RecordError names what refuses: a record that is no GRAPH
    record or comes twice, and each refusal of the records' reader
    (`_read_records`). With `image_of`, each `vm` block's image the solver
    holds is read: a step's entry is one the image names, and a staged
    value one its parameter takes."""
    by_type = _by_type(records, name)
    read = _read_records(by_type, name)
    if image_of is not None:
        blocks = {b.block: b for b in read.blocks}
        for s in read.schedules:
            for i, step in enumerate(s.steps):
                _check_image_of(blocks[int(step.block)], step, _step_where(name, s, i), image_of)
    return [(t, by_type[t]) for t in GRAPH_RECORDS if t in by_type]


def _step_where(name: Optional[str], schedule: rsch.Schedule, index: int) -> str:
    """The words a refusal of step `index` of `schedule` opens with, the image `name` first where one is given."""
    return f"{name + ' ' if name is not None else ''}schedule {schedule.name} step {index}"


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


def _check_connections(read: GraphRecords, blocks: Mapping[int, rb.GraphBlock], at: str) -> None:
    _check_graph_count(len(read.connections), NxsMap.GRAPH_CONNECTIONS_MAX, "connections", f"{at}GRAPH_CONNECTIONS")
    for connection in read.connections:
        records_connections._check_kind(connection.kind, f"{at}connection {records_connections._text(connection)}")
        if connection.producer not in blocks or connection.consumer not in blocks:
            raise RecordError(f"{at}connection {records_connections._text(connection)} names a block the "
                              f"image has not")


def _check_ports(read: GraphRecords, blocks: Mapping[int, rb.GraphBlock], at: str) -> None:
    for port in read.ports:
        if port.block not in blocks:
            raise RecordError(f"{at}CSI output {port.name} is an output of block {port.block}, which the "
                              f"image has not")


def _check_blocks(read: GraphRecords, blocks: Mapping[int, rb.GraphBlock], at: str) -> None:
    rb._check_count(len(read.blocks), f"{at}GRAPH_BLOCKS")
    rb._check_order([b.block for b in read.blocks], f"{at}GRAPH_BLOCKS")
    for b in read.blocks:
        where = f"{at}block {b.name}"
        rb._check_index(b.block, where)
        rb._check_names(b, where)
        _check_staging(b.staging, NxsDriverImage.MAX_PARAMS, where)
        rb._check_entry_param(b.entry_param, where)
        if b.resource is not None and b.resource >= len(read.resources):
            raise RecordError(f"{at}block {b.name} belongs to resource {b.resource}, past the "
                              f"{len(read.resources)} the image carries")
    _check_graph_count(len(read.resources), NxsMap.GRAPH_RESOURCES_MAX, "resources", f"{at}GRAPH_RESOURCES")
    for r in read.resources:
        _row_name(r.name, _ROW_NAME_LEN, f"{at}resource {r.name}", allow_empty=True)
        if r.block not in blocks:
            raise RecordError(f"{at}resource {r.name} is a port of block {r.block}, which the "
                              f"image has not")


def _check_programs(read: GraphRecords, blocks: Mapping[int, rb.GraphBlock], at: str) -> None:
    rp._check_fit(read.programs, f"{at}GRAPH_PROGRAMS")
    for index, p in enumerate(read.programs):
        where = f"{at}program {p.name}"
        _row_name(p.name, _ROW_NAME_LEN, where, allow_empty=True)
        rp._check_row(p, where)
        rp._check_escalation(p, index, len(read.programs), where)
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
    reader refuses it on a `vm` or an `owner` block, and so does this one."""
    if p.schedule is None and p.entry is None and blocks[p.block].runner in (rb.VM, rb.OWNER):
        raise RecordError(f"{where} of block {blocks[p.block].name} runs neither a schedule nor an entry, "
                          f"which only a block of a registered runner takes")


def _accepts(param, value: int) -> bool:
    values = [int(v) for v in param.values]
    if param.param_type == "range":
        return values[0] <= int(value) <= values[1]
    return int(value) in values


def _check_image_of(block: rb.GraphBlock, step: rsch.Step, where: str, image_of: ImageOf) -> None:
    """A step of a `vm` block held to the image `image_of` serves of its block, where it serves one."""
    if block.runner != rb.VM or not block.image:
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
