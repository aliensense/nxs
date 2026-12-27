# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The lines `nxs personality records` prints under the records of a graph
image and an NXS Hub image: each GRAPH record, ENTRIES and VALUES, and one
schedule's step as the executor's log names it, `<block> <entry>`."""

from __future__ import annotations

from typing import List, Mapping, Optional, Sequence, Tuple

from nxs.records import (blocks as records_blocks, programs as records_programs, resources as records_resources,
                         connections as records_connections, graph_ports as records_graph_ports)
from nxs.records import schedules as records_schedules
from nxs.records.graph import (GRAPH_BLOCKS, GRAPH_PROGRAMS, GRAPH_RESOURCES, GRAPH_SCHEDULES, GRAPH_SOURCE, ENTRIES,
                               NONE, TrailerRecord, decode_entries, decode_source)

#: Each block's entries by name where its image names them, by block index.
Entries = Mapping[int, Mapping[int, str]]


def entry_text(block: int, entry: int, programs: Sequence[records_programs.GraphProgram] = (),
               entries: Optional[Entries] = None) -> str:
    """The name of block `block`'s entry `entry`: its program's of one
    entry, else the entry its image names, else the number."""
    named = records_programs.entry_name(programs, block, entry)
    if named is None:
        named = (entries or {}).get(block, {}).get(entry)
    return named if named else str(entry)


def step_text(step: records_schedules.Step, blocks: Sequence[str] = (),
              programs: Sequence[records_programs.GraphProgram] = (),
              entries: Optional[Entries] = None) -> str:
    """One step as the executor's log names it: the block's name, the
    entry's name, an override as `(+index=value)` and `soft`. `blocks` names
    each block by index (`records_blocks.block_names`)."""
    block = (blocks[step.block] if 0 <= step.block < len(blocks) and blocks[step.block]
             else f"block {step.block}")
    text = f"{block} {entry_text(step.block, step.entry, programs, entries)}"
    if step.overrides:
        text += f" (+{step.index}={step.value})"
    if step.soft:
        text += " soft"
    return text


def record_lines(rec_type: int, payload: bytes, trailer: Sequence[Tuple[int, bytes]] = (),
                 entries: Optional[Entries] = None) -> Optional[List[str]]:
    """The lines `nxs personality records` prints under a GRAPH,
    ENTRIES or VALUES record, None for another record. `trailer` lends
    a schedule's steps the blocks' and the programs' names, and `entries`
    the names each `vm` block's image gives its entries. RecordError for a
    record this codec cannot read."""
    rec_type = int(rec_type)
    blocks, resources, programs, schedules = _lent(trailer)
    if rec_type == GRAPH_SOURCE:
        return [f"declaration {decode_source(payload).digest.hex()}"]
    if rec_type == GRAPH_SCHEDULES:
        return _schedule_lines(payload, blocks, programs, entries)
    if rec_type == GRAPH_RESOURCES:
        return records_resources.resource_lines(payload, blocks)
    if rec_type == ENTRIES:
        return [f"{entry} {name}" for entry, name in sorted(decode_entries(payload).items())]
    if rec_type == records_connections.GRAPH_CONNECTIONS:
        return records_connections.lines(payload, blocks)
    if rec_type == records_graph_ports.GRAPH_PORTS:
        return records_graph_ports.lines(payload, blocks)
    if rec_type == GRAPH_PROGRAMS:
        return records_programs.program_lines(payload, blocks, resources, schedules)
    if rec_type == GRAPH_BLOCKS:
        return records_blocks.block_lines(payload, resources)
    if rec_type == TrailerRecord.VALUES:
        from nxs.records import values as records_values

        return records_values.lines(payload)
    return None


def _lent(trailer: Sequence[Tuple[int, bytes]]) -> Tuple[List[str], List[str],
                                                         List[records_programs.GraphProgram], List[str]]:
    """What `trailer` lends the lines: the blocks' and the resources' names, the programs and
    the schedules' names, each empty where the trailer carries no such record."""
    by_type = {int(t): bytes(p) for t, p in trailer}
    blocks = (records_blocks.block_names(records_blocks.decode_blocks(by_type[GRAPH_BLOCKS]))
              if GRAPH_BLOCKS in by_type else [])
    resources = ([r.name for r in records_resources.decode_resources(by_type[GRAPH_RESOURCES])]
                 if GRAPH_RESOURCES in by_type else [])
    programs = (records_programs.decode_programs(by_type[GRAPH_PROGRAMS])
                if GRAPH_PROGRAMS in by_type else [])
    schedules = ([s.name for s in records_schedules.decode_schedules(by_type[GRAPH_SCHEDULES])]
                 if GRAPH_SCHEDULES in by_type else [])
    return blocks, resources, programs, schedules


def _schedule_lines(payload: bytes, blocks: Sequence[str], programs: Sequence[records_programs.GraphProgram],
                    entries: Optional[Entries]) -> List[str]:
    """Each schedule of a GRAPH_SCHEDULES record and its steps, `no step` for a schedule of none."""
    return [f"{s.name}: " + (", ".join(step_text(step, blocks, programs, entries) for step in s.steps)
                             or "no step")
            for s in records_schedules.decode_schedules(payload)]


__all__ = ["NONE", "Entries", "entry_text", "record_lines", "step_text"]
