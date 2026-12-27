# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs personality check|records`: the host half of the personality command
group. `check` reads and checks a personality as the store's install does
(`nxs.personality.store`); `records` prints the trailer a personality
compiles to, or with `--rom` the ROM a FIXED device serves for it."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Dict, Optional

from nxs import discovery
from nxs.discovery import CLICK
from nxs.personality.store import PersonalityError, _bench, _refusing, describe, discard, findings, locate


#: The line the group's `install` answers with: the store's copy is `nxs install`'s.
INSTALL_LINE = "nxs personality: a personality installs with nxs install <directory>"


def add_parser(sub) -> None:
    """The `personality` group on the command line's subparsers."""
    p = sub.add_parser("personality",
                       help="A personality on the host: check one before "
                            "nxs install copies it into the store")
    add_host_commands(p.add_subparsers(dest="personality_cmd", required=True, metavar="COMMAND"))


def add_host_commands(ps) -> None:
    """The host commands of the `personality` group, on its subparsers:
    `check` and `records` need no pod. `install`, listed nowhere, answers
    with the `nxs install` line."""
    p_check = ps.add_parser('check', help='Validate a personality before '
                                          'installing it')
    p_check.add_argument('path', help='A personality directory, one file of a '
                                      'pair, or a .tar.gz')
    p_check.add_argument('-o', '--output', metavar='FILE', default=None,
                         help='Also compile it to this .nxs image, with no device (the '
                              'producer for a file server)')
    p_check.add_argument('--param', '--config', nargs='*', metavar='KEY=VALUE', dest='config',
                         help='The parameters it compiles with (sample_rate=250 accel_fs=8)')
    ps.add_parser('install', add_help=False).add_argument('rest', nargs=argparse.REMAINDER)
    p_records = ps.add_parser('records', help='Print the trailer records a '
                                              'personality compiles to')
    p_records.add_argument('path', help='A personality directory, one file of a pair, '
                                        'a compiled .nxs, or an installed name')
    shown = p_records.add_mutually_exclusive_group()
    shown.add_argument('--hex', action='store_true', help="Add each record's bytes as hex")
    shown.add_argument('--rom', choices=('c', 'hex'),
                       help="Print a personality's ROM, the header's constants, the region "
                            "table and the description a FIXED device serves byte for byte at one "
                            "personality's driver door, as a C header (c) or a hex dump (hex). Its "
                            "cells region holds 256 rows. A personality that serves samples is refused")


def run_host_command(args) -> int:
    if args.personality_cmd == 'check':
        return cmd_check(args.path, getattr(args, 'output', None), getattr(args, 'config', None))
    if args.personality_cmd == 'records':
        if getattr(args, 'rom', None):
            return cmd_rom(args.path, args.rom)
        return cmd_records(args.path, args.hex)
    print(INSTALL_LINE, file=sys.stderr)
    return 2


@_refusing
def cmd_check(path: str, output: Optional[str] = None, params=None) -> int:
    """`nxs personality check <path> [-o FILE]`: the findings, then the image `run upload` of the same
    source sends, past its admission (`admitted_image`) for either kind, written to `output`."""
    from nxs.personality.run_facts import print_run_facts, streamless_line
    from nxs.personality.personality_cli import CompileFailed, admitted_image, check_image, write_image

    if path.endswith(discovery.IMAGE_SUFFIX) and os.path.isfile(path):
        return check_image(path, output)
    personality = locate(path)
    try:
        problems = findings(personality)
        print(describe(personality))
        for problem in problems:
            print(f"  {problem}")
        if problems:
            return 1
        try:
            built = admitted_image(personality.py_path or path, params)
        except CompileFailed as e:
            print(f"  {e}")
            return 1
        if (refusal := streamless_line(personality.name, built[0])) is not None:
            print(f"  {refusal}")
            return 1
        print_run_facts(personality, built[0])
        print("  ok" + (f" — bench proof: nxs <nxs-pod> run upload {personality.name}, then the "
                        f"validation contract" if personality.kind == CLICK else
                        f" — bench proof: {_bench(personality)}"))
        if output is not None:
            write_image(*built, output)
        return 0
    finally:
        discard(personality)


# ── records ──────────────────────────────────────────────────────────

#: Bytes per line of a `--hex` dump.
_HEX_ROW = 32


def _trailer_of(path: str):
    """`(name, trailer bytes, probe strength)` of a personality: compiled from its source (a
    directory, one file of a cam pair, an installed name), or read from a
    compiled image. PersonalityError names one that does not resolve, does
    not compile, or is an image that does not read."""
    from nxs.discovery import source as personality_source
    from nxs.image import trailer_bytes
    from nxs.image_program import load

    token = path
    located = None
    if os.path.isdir(path) or path.endswith(discovery.PACKED_SUFFIXES):
        located = locate(path)
        if located.py_path is None:
            discard(located)
            raise PersonalityError(f"{located.name}.py: missing beside {located.yaml_path} "
                                   f"(the behaviour that compiles)")
        token = located.py_path
    try:
        try:
            source = personality_source.resolve(token)
            if source.form == personality_source.FORM_IMAGE:
                read = load(source.image)
                return source.name, trailer_bytes(read.trailer), read.probe_strength
            compiled, _img = personality_source.compile_source(source, {})
        except (personality_source.ResolveError, personality_source.CompileFailed, ValueError) as e:
            raise PersonalityError(str(e)) from None
    finally:
        if located is not None:
            discard(located)
    return source.name, trailer_bytes(compiled.trailer), compiled.probe_strength


def _plain(value) -> str:
    """A decoded value as one line: mappings as `{k: v}`, lists as `[a, b]`,
    booleans and None as words."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "none"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k}: {_plain(v)}" for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_plain(v) for v in value) + "]"
    return str(value)


def _output_line(row) -> str:
    """One OUTPUTS row as `nxs personality records` prints it: name,
    semantic, type, position, unit, scale and offset, and the byte order."""
    from nxs._generated_constants import FieldSemantics
    from nxs.personality.dsl.fields import FIELD_TYPES

    semantic = FieldSemantics.FieldSemantic._NAMES.get(row.semantic, row.semantic)
    type_name = FIELD_TYPES[row.type] if row.type < len(FIELD_TYPES) else row.type
    width = f" {row.count} B" if row.is_string else (f" x{row.count}" if row.count != 1 else "")
    offset = f", offset {row.offset:g}" if row.offset else ""
    order = ", big-endian" if row.is_big_endian else ""
    return (f"{row.name} {semantic} {type_name}{width} at {row.at}"
            f"{' ' + row.unit if row.unit else ''}, scale {row.scale:g}{offset}{order}")


def _port_line(port) -> str:
    """One PORTS row as `nxs personality records` prints it: name, type and
    direction."""
    from nxs.personality.dsl.fields import PortDirection, PortType

    return (f"{port.name} {PortType._NAMES.get(port.type, port.type)} "
            f"{PortDirection._NAMES.get(port.direction, port.direction)}")


def _present_line(name: str, entry) -> str:
    """One PRESENTATION entry as `nxs personality records` prints it: the
    row's name, the unit a value shows in, the exponent, and the value
    names."""
    line = " ".join([name] + ([entry.unit] if entry.unit else []))
    if entry.exponent:
        line += f", exponent {entry.exponent}"
    if entry.labels is not None:
        line += " {" + ", ".join(entry.labels) + "}"
    return line


@_refusing
def cmd_records(path: str, hex_dump: bool = False) -> int:
    """The trailer of a personality as the pod serves it: every record with
    its type, its length and its bytes' place in the trailer, the PARAMS,
    PRESENTATION, OUTPUTS and PORTS rows, the camera law, a graph image's
    records and an NXS Hub program's entries decoded, and with `hex_dump` each
    record's bytes."""
    from nxs._generated_constants import NxsDriverImage
    from nxs.image import parse_trailer
    from nxs.personality.records import RecordError

    name, trailer, strength = _trailer_of(path)
    try:
        records = parse_trailer(trailer)
    except ValueError as e:
        raise PersonalityError(f"{name}: {e}") from None
    strength_name = NxsDriverImage.ProbeStrength._NAMES.get(int(strength), str(strength)).lower()
    print(f"{name}: probe {strength_name}, {len(records)} records, {len(trailer)} B trailer")
    entries = _entry_names({int(t): bytes(p) for t, p in records})
    pos = 1
    for rec_type, payload in records:
        start = pos + 3
        end = start + len(payload)
        pos = end
        label = NxsDriverImage.TrailerRecord._NAMES.get(int(rec_type), "unknown")
        print(f"  {label} ({int(rec_type)})  {len(payload)} B at {start}..{end}")
        if hex_dump:
            for row in range(0, len(payload), _HEX_ROW):
                print(f"    {payload[row:row + _HEX_ROW].hex()}")
        try:
            _print_decoded(rec_type, payload, records, entries)
        except RecordError as e:
            print(f"    {e}")
    return 0


def _print_decoded(rec_type, payload: bytes, records, entries) -> None:
    """One record decoded under its line: the PARAMS, PRESENTATION, OUTPUTS
    and PORTS rows numbered, the camera law, and a graph image's or an
    NXS Hub program's records as `record_lines` gives them."""
    from nxs.personality.records import CAMERA_MAP, OUTPUTS, PARAMS, PORTS, PRESENTATION
    from nxs.records.output_rows import decode_outputs
    from nxs.personality import records as records_mod
    from nxs.records.graph import record_lines
    from nxs.records.ports import decode_ports

    kind = int(rec_type)
    if kind == PARAMS:
        _print_numbered(map(_param_line, records_mod.param_rows(records)))
    elif kind == PRESENTATION:
        _print_numbered(_present_lines(payload, records))
    elif kind == OUTPUTS:
        _print_numbered(map(_output_line, decode_outputs(payload)))
    elif kind == PORTS:
        _print_numbered(map(_port_line, decode_ports(payload)))
    elif kind == CAMERA_MAP:
        _print_camera_map(payload)
    else:
        for line in record_lines(rec_type, payload, records, entries) or ():
            print(f"    {line}")


def _present_lines(payload: bytes, records):
    """The PRESENTATION entries as their lines, each under its PARAMS row's name."""
    from nxs.personality import records as records_mod
    from nxs.records.present import decode_presentation

    rows = records_mod.param_rows(records)
    for i, entry in enumerate(decode_presentation(payload, len(rows))):
        yield _present_line(rows[i].name, entry)


def _print_numbered(lines) -> None:
    """Rows under their record, each led by its index."""
    for i, line in enumerate(lines):
        print(f"    {i} {line}")


def _param_line(row) -> str:
    """One PARAMS row as `nxs personality records` prints it: name, id, kind,
    the range or the values, the unit, the default and the flags."""
    from nxs._generated_constants import NxsMap, NxsDriverImage

    span = (f"{row.values[0]}..{row.values[1]} step {row.values[2]}"
            if row.is_range else "{" + ", ".join(map(str, row.values)) + "}")
    flags = "".join(text for on, text in (
        (row.is_read_only, ", read-only"),
        (row.is_graph, ", the graph's")) if on)
    return (f"{row.name} {NxsMap.ParamId._NAMES.get(row.id, row.id)} "
            f"{NxsDriverImage.ParamKind._NAMES.get(row.kind, row.kind)} {span}"
            f"{' ' + row.unit if row.unit else ''}, default {row.default}{flags}")


def _print_camera_map(payload: bytes) -> None:
    """The camera law a CAMERA_MAP record carries: a list of rows under its
    key, one row a line, and every other value on its key's line."""
    from nxs.personality.records_family import _decode_camera_map

    for key, value in _decode_camera_map(payload).items():
        if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            print(f"    {key}:")
            for entry in value:
                print(f"      {_plain(entry)}")
        else:
            print(f"    {key}: {_plain(value)}")


def _entry_names(records: Dict[int, bytes]) -> Dict[int, Dict[int, str]]:
    """The entries each `vm` block of a graph image's records names, by the block's index: those of the
    program its row's image names, as this host holds it (`discovery.source.resolve`); none for a block
    whose image nothing here holds or builds, whose steps print by number."""
    from nxs.discovery import source
    from nxs.image_program import load
    from nxs.records import blocks as rb
    from nxs.records.graph import entry_names

    known: Dict[int, Dict[int, str]] = {}
    for row in (b for b in rb.decode_blocks(records.get(rb.GRAPH_BLOCKS, b"")) if b.runner == rb.VM):
        try:
            found = source.resolve(row.image)
            program = load(found.image if found.image is not None else source.compile_source(found, {})[1])
        except Exception:        # noqa: BLE001 (a program this host does not hold or cannot build)
            continue
        if program.name == row.image:
            known[row.block] = dict(entry_names(program))
    return known


@_refusing
def cmd_rom(path: str, form: str) -> int:
    """The ROM of a personality (`rom.regions`), the bytes a FIXED device
    serves for it: a C header for `c`, a hex dump for `hex`."""
    from nxs.version import VERSION
    from nxs.description import DescriptionError, from_records
    from nxs.image import parse_trailer
    from nxs.personality import rom

    name, trailer, _strength = _trailer_of(path)
    try:
        records = parse_trailer(trailer)
        cells = rom.regions(records)
        compatible = from_records(records).type
    except (rom.RomError, DescriptionError, ValueError) as e:
        raise PersonalityError(f"{name}: {e}") from None
    emit = rom.c_header if form == "c" else rom.hex_dump
    print(emit(name, compatible, cells, VERSION), end="")
    return 0
