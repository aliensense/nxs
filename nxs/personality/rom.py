# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A device's ROM of the NXS Device Interface: the cells a personality
fixes, which the device serves byte for byte. They are the header's
constants, the region table and the description at page 0 of the
window: the personality's trailer, then each further trailer of a
compound device. The cells region holds `CAPACITY` rows, and the device
marks itself with `MODULE_KIND` 3, the FIXED class. One personality that
serves no samples is a driver door a host kernel driver owns, as an NXS
Camera is. A compound device, or one that serves samples, is a main
door: its description ends with the device's own trailer, and it lists a
`SAMPLES` region and fixes `OUTPUT_COUNT` and `SAMPLE_SIZE` where a
trailer carries `OUTPUTS`. `nxs personality records --rom` prints a
driver door's cells as a C header or a hex dump; the device embeds them
and implements the behaviour alone."""

from __future__ import annotations

import dataclasses
import re
from typing import List, Sequence, Tuple

from nxs._generated_constants import NxsMap as Map
from nxs._generated_constants import NxsRegisters

MapReg = Map.MapReg
RegionType = Map.RegionType
#: Bytes per line of the hex dump and of a C array.
ROW = 16
#: The rows the ROM's cells region holds, `ROW_CAPACITY`.
CAPACITY = 256


class RomError(ValueError):
    """Records that fix no door: no rows, or more than the ROM holds."""


@dataclasses.dataclass(frozen=True)
class Region:
    """One run of ROM bytes: the cell's name, its map address, its bytes."""

    name: str
    address: int
    data: bytes


def regions(records: Sequence[Tuple[int, bytes]],
            others: Sequence[Sequence[Tuple[int, bytes]]] = ()) -> List[Region]:
    """The ROM a personality's records fix, `others` the further trailers
    of a compound device, the device's own trailer last: the header's
    constants, the region table of `CELLS`, `DESCRIPTION` and `DEVICE` at
    the bases an NXS device uses, and the description. The door follows
    the trailers: `DOOR` 2 for one personality that serves no samples,
    else `DOOR` 1. A main door's trailer that carries `OUTPUTS` adds the
    `SAMPLES` region and fixes `OUTPUT_COUNT` and `SAMPLE_SIZE` from its
    rows. RomError for records that carry no `PARAMS` rows, more rows
    than `CAPACITY`, a description past the window's one page, a main door
    whose last trailer is no device's own with an `IDENTITY`, or more than
    one trailer with `OUTPUTS`, since a door runs one loop."""
    import struct

    from nxs.personality.records import description_bytes, param_rows
    from nxs.records.fields import PARAMS

    if not any(int(t) == PARAMS for t, _ in records):
        raise RomError("its records carry no PARAMS rows, which a ROM serves")
    trailers = [list(records)] + [list(t) for t in others]
    rows = sum(len(param_rows(t)) for t in trailers)
    if rows > CAPACITY:
        raise RomError(f"{rows} rows, past the ROM's {CAPACITY}-row cells region")
    description = description_bytes(trailers)
    if len(description) > Map.DESC_PAGE_SIZE:
        raise RomError(f"a description of {len(description)} B, past the window's one page of "
                       f"{Map.DESC_PAGE_SIZE} B a ROM serves")
    # CELLS takes the host's staging writes and SAMPLES its cursor; the window and DEVICE take none.
    writable = Map.REGION_FLAG_WRITABLE
    table = [(RegionType.CELLS, writable, Map.POD_REGION_CELLS, Map.CELLS_ARRAYS * 4 * CAPACITY),
             (RegionType.DESCRIPTION, 0, MapReg.DESCRIPTION, Map.DESC_PAGE_SIZE),
             (RegionType.DEVICE, 0, Map.REGION_DEVICE, Map.REGION_DEVICE_SIZE)]
    loops = _loops(trailers)
    door = _door(loops, trailers)
    samples = []
    if loops:
        table.append((RegionType.SAMPLES, writable, Map.REGION_SAMPLES, Map.REGION_SAMPLES_SIZE))
        samples = _samples(loops[0])
    entries = b"".join(struct.pack("<BBHH2x", int(kind), flags, base, size) for kind, flags, base, size in table)
    return [Region("MAP_ID", MapReg.MAP_ID, bytes([Map.MAP_ID_VALUE])),
            Region("DOOR", MapReg.DOOR, bytes([door])),
            *samples,
            Region("PARAM_COUNT", MapReg.PARAM_COUNT, struct.pack("<H", rows)),
            Region("ROW_CAPACITY", MapReg.ROW_CAPACITY, struct.pack("<H", CAPACITY)),
            Region("PERSONALITY_COUNT", MapReg.PERSONALITY_COUNT, bytes([len(trailers)])),
            Region("REGION_COUNT", MapReg.REGION_COUNT, bytes([len(table)])),
            Region("MODULE_KIND", MapReg.MODULE_KIND, bytes([Map.ModuleKind.FIXED])),
            Region("RELEASE", MapReg.RELEASE, Map.RELEASE_VALUE.to_bytes(4, "little")),
            Region("DESC_SIZE", MapReg.DESC_SIZE, len(description).to_bytes(4, "little")),
            Region("REGION_TABLE", MapReg.REGION_TABLE, entries),
            Region("DESCRIPTION", MapReg.DESCRIPTION, description)]


def _loops(trailers) -> list:
    """The output fields of each trailer that carries OUTPUTS, one loop each;
    RomError for a record that does not decode."""
    from nxs.records.output_rows import decode_outputs
    from nxs.records.fields import OUTPUTS, RecordError

    try:
        return [decode_outputs(p) for trailer in trailers for t, p in trailer if int(t) == OUTPUTS]
    except RecordError as e:
        raise RomError(str(e)) from None


def _door(loops: list, trailers) -> int:
    """The door the trailers fix: a driver door serves one personality's rows
    and lists three regions alone, any other is a main door, whose last
    trailer is the device's own. RomError for two loops on one door."""
    from nxs.records.fields import RecordError
    from nxs.records.identity import own_identity

    if len(loops) > 1:
        raise RomError(f"{len(loops)} trailers carry OUTPUTS, where a door runs one loop")
    door = Map.Door.MAIN if loops or len(trailers) > 1 else Map.Door.DRIVER
    if door == Map.Door.MAIN:
        if len(trailers) < 2:
            raise RomError("it serves samples, so its ROM is a main door, whose description ends "
                           "with the device's own trailer, which one personality's records do not carry")
        try:
            own_identity(trailers[-1])
        except RecordError as e:
            raise RomError(f"the device's own trailer, the last: {e}") from None
    return door


def _samples(fields) -> List[Region]:
    """The cells a door that serves samples fixes from its loop's fields:
    `OUTPUT_COUNT` and `SAMPLE_SIZE`. RomError for a sample past what a
    sample record carries."""
    from nxs.image_model import FIELD_TYPES, field_width

    sample_size = max((f.at + field_width({"type": FIELD_TYPES[f.type], "count": f.count})
                       for f in fields), default=0)
    if sample_size > NxsRegisters.SAMPLE_RECORD_DATA_MAX:
        raise RomError(f"a sample of {sample_size} B, past the {NxsRegisters.SAMPLE_RECORD_DATA_MAX} B "
                       f"a sample record carries")
    return [Region("OUTPUT_COUNT", MapReg.OUTPUT_COUNT, bytes([len(fields)])),
            Region("SAMPLE_SIZE", MapReg.SAMPLE_SIZE, bytes([sample_size]))]


def _symbol(name: str) -> str:
    """A personality's name as a C identifier."""
    return re.sub(r"[^0-9A-Za-z_]", "_", name)


def _about(name: str, compatible: str, version: str) -> List[str]:
    """What the ROM is and what it leaves to the device, the lines both forms open with."""
    return [f"The ROM of {compatible} ({name}), compiled by nxs {version}.",
            "Serve each cell at its address, byte for byte, the description at page 0 of the window",
            "(the NXS Device Interface manual). Every other cell is the device's: FW_VERSION_* its",
            "version, SERIAL its own serial NUL-padded, and the state, the values and the ranges it",
            "paints at run time."]


def c_header(name: str, compatible: str, rom: Sequence[Region], version: str) -> str:
    """The ROM as a C header: one `uint8_t` array per cell, its address and
    its length beside it, and a table of the cells."""
    symbol = _symbol(name)
    lines = (["/*"] + [f" * {line}" for line in _about(name, compatible, version)]
             + [" */", "#pragma once", "", "#include <stdint.h>", ""])
    for region in rom:
        array = f"nxs_rom_{symbol}_{region.name.lower()}"
        lines.append(f"/* {region.name} at 0x{region.address:04x}, {len(region.data)} B */")
        lines.append(f"static const uint8_t {array}[{len(region.data)}] = {{")
        for at in range(0, len(region.data), ROW):
            chunk = region.data[at:at + ROW]
            lines.append("    " + ", ".join(f"0x{byte:02x}" for byte in chunk) + ",")
        lines.append("};")
        lines.append("")
    lines.append("/* Each cell: its address, its length and its bytes. */")
    lines.append(f"static const struct {{ uint16_t addr; uint16_t len; const uint8_t *bytes; }} "
                 f"nxs_rom_{symbol}[{len(rom)}] = {{")
    for region in rom:
        lines.append(f"    {{0x{region.address:04x}u, {len(region.data)}u, "
                     f"nxs_rom_{symbol}_{region.name.lower()}}},")
    lines.append("};")

    return "\n".join(lines) + "\n"


def hex_dump(name: str, compatible: str, rom: Sequence[Region], version: str) -> str:
    """The ROM as a hex dump: each cell's name, then its bytes 16 a line,
    each line led by its address."""
    lines = [f"# {line}" for line in _about(name, compatible, version)]
    for region in rom:
        lines.append(f"# {region.name}, {len(region.data)} B")
        for at in range(0, len(region.data), ROW):
            chunk = region.data[at:at + ROW]
            lines.append(f"0x{region.address + at:04x}: {chunk.hex(' ')}")

    return "\n".join(lines) + "\n"


__all__ = ["Region", "RomError", "c_header", "hex_dump", "regions"]
