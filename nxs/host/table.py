# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The host capture table, generated from the sensor facts files and free of
any platform: one row per entry of every sensor's ``capture.table`` of the
port's bit depth and Bayer phase, each row's line length from the mode the
pod program runs and its rates the mode's own (the lane law's ceiling on
the port's lanes, FPS_DEFAULT by default), and per sensor the bus identity
and the control rows a generic kernel driver interprets. No declared rate
enters the table: the rate a port runs is a run-time row, so the booted
table holds across a rate change. A platform's contract generator lays
this out in its own device-tree shape, with its own facts of a sensor,
such as the lane polarity on its connector. The timing laws judge a rate
against its connector's frame gap row (`timing.refuse_gap`)."""

from __future__ import annotations

import dataclasses
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from nxs.camera import laws
from nxs.camera.capture_facts import derived_rows
from nxs.finding import InfeasibleConfig
from nxs.records.fields import PIXEL_PHASES, data_type_code, data_type_name, pixel_bits
from nxs.records.identity import IdentityHead
from nxs.camera.facts import mode_label, to_int

#: The register map a node serves when its facts files are silent.
REG_BITS_DEFAULT = 16
VAL_BITS_DEFAULT = 8
#: A control row carries four parameters after address, width, order, form.
CONTROL_PARAMS = 4
#: The bits a frame size's width is shifted by in a sizes row's value (`size_value`).
SIZE_SHIFT = 16

#: Lines kept between the longest exposure a consumer may ask for and the
#: frame: the host driver's shutter minimum, with room to spare.
EXPOSURE_MARGIN_LINES = 32


@dataclasses.dataclass(frozen=True)
class CaptureMode:
    """One capture-side mode: a sensor's table entry with its host facts."""

    pool: str            # the sensor compatible ("vendor,sensor")
    width: int
    height: int
    bit_depth: int
    pixel_phase: str
    line_length: int
    max_fps: float
    min_exp_us: int
    mclk_khz: int
    pix_clk_hz: int
    gain: Dict[str, int]
    hdr_ratio: Dict[str, int]
    exposure: Dict[str, int]
    framerate: Dict[str, Any]
    default_fps: Optional[float] = None   # the rate a consumer without caps gets
    #: Embedded-data lines the sensor emits with each frame. A connector
    #: port's node declares them, an NXS Hub's declares none since the NXS Hub parks
    #: them; the VI faults every frame that carries one it did not expect.
    embedded_lines: int = 0
    #: The sensor gates its clock lane between bursts, and the receiver of
    #: its lanes is configured for it (the kernel's `clock-noncontinuous`).
    clock_noncontinuous: bool = False
    #: The mode's link rate per lane in Mbps, from its geometry; None when
    #: the facts file states none.
    rate_mbps: Optional[int] = None
    #: The bits one pixel takes on the wire, its data type code's
    #: (`Csi2DataType`), where they are not `bit_depth`: 16 for an 8-bit
    #: YUV 4:2:2 stream. None where they are the depth, a RAW stream's.
    pixel_bits: Optional[int] = None

    def csi_pix_clk_hz(self, lanes: int, rate_mbps: Optional[int] = None) -> Optional[int]:
        """The pixel clock of the CSI stream itself: the lanes' bits per
        second over the bits one pixel takes on the wire, at `rate_mbps` a
        lane, the sensor's own link rate by default. None without a rate."""
        rate = rate_mbps or self.rate_mbps
        if rate is None:
            return None
        return int(round(rate * 1_000_000 * int(lanes) / (self.pixel_bits or self.bit_depth)))

    @property
    def key(self) -> tuple:
        return (self.pool, self.width, self.height, self.bit_depth)

    @property
    def model(self) -> str:
        """The model the camera block's description names for the row's
        sensor, `imx335` for `framos,imx335` (`Description.name`)."""
        return IdentityHead(compatible=self.pool).name

    def exposure_ceiling_us(self, rate: Optional[float] = None) -> int:
        """The row's longest exposure: the frame at `rate` (the row's
        default rate when None) less the shutter margin, or the sensor's
        own limit when that is lower. An exposure past the frame makes the
        driver stretch the frame length the pod programmed, and the port's
        framing breaks."""
        if rate is None:
            rate = self.default_fps if self.default_fps is not None else self.max_fps
        line_us = self.line_length * 1e6 / self.pix_clk_hz
        frame_lines = int(self.pix_clk_hz / (self.line_length * float(rate)))
        return min(int(self.exposure["max_us"]),
                   int((frame_lines - EXPOSURE_MARGIN_LINES) * line_us))


def _modes(desc, derive) -> List[CaptureMode]:
    """The capture rows `derive()` gives a facts file, each with its host facts; none for a facts
    file without a capture section. A row's link rate per lane and its bits on the wire come from
    the program mode of its geometry: the rate its geometry states, and the sample bits of its MIPI
    data type where they differ from the depth. The declaration forms derive the rows with the
    NXS Hub (`_rows`), the served forms with the block's lane law (`_served_rows`)."""
    cap = desc.raw("capture")
    if not cap:
        return []
    rates, wire = _geometry_rows(desc)
    return [CaptureMode(
        pool=desc.compatible,
        width=int(entry["width"]), height=int(entry["height"]),
        bit_depth=int(entry["bit_depth"]),
        pixel_phase=str(entry["pixel_phase"]),
        line_length=int(entry["line_length"]),
        max_fps=float(entry["max_fps"]),
        default_fps=(float(entry["default_fps"])
                     if entry.get("default_fps") is not None else None),
        min_exp_us=int(entry["min_exp_us"]),
        mclk_khz=int(cap["mclk_khz"]), pix_clk_hz=int(cap["pix_clk_hz"]),
        gain=dict(cap["gain"]), hdr_ratio=dict(cap["hdr_ratio"]),
        exposure=dict(cap["exposure"]), framerate=dict(cap["framerate"]),
        embedded_lines=int(entry.get("embedded_lines", 0) or 0),
        clock_noncontinuous=bool(cap.get("clock_noncontinuous")),
        rate_mbps=rates.get((int(entry["width"]), int(entry["height"]), int(entry["bit_depth"]))),
        pixel_bits=wire.get((int(entry["width"]), int(entry["height"]), int(entry["bit_depth"]))),
    ) for entry in derive()]


def _geometry_rows(desc) -> Tuple[Dict[Tuple[int, int, int], int], Dict[Tuple[int, int, int], int]]:
    """The link rate per lane each program mode's geometry states, and the bits on the wire of
    each whose MIPI data type's sample bits differ from its depth, by width, height and bit depth."""
    rates, wire = {}, {}
    for mode in (desc.raw("modes") or {}).values():
        geo = mode.get("geometry") or {}
        key = (int(geo["width"]), int(geo["height"]), int(geo["bit_depth"]))
        if geo.get("rate_mbps") is not None:
            rates[key] = int(geo["rate_mbps"])
        bits = _wire_bits(mode, key[2])
        if bits is not None:
            wire[key] = bits
    return rates, wire


def _wire_bits(mode: Dict[str, Any], depth: int) -> Optional[int]:
    """The sample bits of a program mode's MIPI data type where they differ from `depth`, else None."""
    data_type = (mode.get("mipi") or {}).get("data_type")
    bits = pixel_bits(data_type_code(str(data_type))) if data_type is not None else None
    return bits if bits is not None and bits != depth else None


def exposure_ceilings(facts) -> Dict[Tuple[int, int, int], int]:
    """The longest exposure of each capture row a facts file books, at the row's own rate and on
    no NXS Hub (`CaptureMode.exposure_ceiling_us`), by width, height and bit depth: the number a
    camera's formats state as `exposure_max_us` for a mode a row books."""
    return {(row.width, row.height, row.bit_depth): row.exposure_ceiling_us() for row in _rows(None, facts)}


@dataclasses.dataclass(frozen=True)
class HostRows:
    """The rows of a host's connector that judge the modes its camera links run: the connector's name,
    the formats its receiver takes at once (`<connector>_formats`, None where the host states no such
    row), the sizes it takes a colour link at (`<connector>_isp_sizes`, each `size_value`), the CSI-2
    data types its frame library opens a session on (`<connector>_data_type`), each empty where the
    host states no such row, the pixel formats the port's boot table carries (`<connector>_table_formats`,
    None where the host states no such row) and the Bayer phases its frame session serves a colour link
    in (`<connector>_phases`, each its index in `PIXEL_PHASES`, empty where the host states no such row),
    the floor and the ceiling of the frame width and height it captures (`<connector>_width`,
    `<connector>_height`, each empty where the owner states no such row), the auto-exposure loops its
    frame library runs at once (`<connector>_exposure_loops`, None where the host states no such row)
    and the node a line names the rows by, `host` on a host."""

    connector: str
    formats: Optional[int] = None
    isp_sizes: Tuple[int, ...] = ()
    data_types: Tuple[int, ...] = ()
    table_formats: Optional[int] = None
    phases: Tuple[int, ...] = ()
    widths: Tuple[int, ...] = ()
    heights: Tuple[int, ...] = ()
    exposure_loops: Optional[int] = None
    owner: str = "host"

    @classmethod
    def of(cls, view) -> "HostRows":
        """The owner's rows of the root's connector, as the root `view` (`roots.RootView`) composes them:
        the formats row's value, the sizes and data type rows' values, the table formats row's
        value, the phases row's values and the exposure loops row's value, read as the timing laws
        read its frame gap row."""
        owner, connector = view.node(view.root.owner), view.root.port
        stated = {row.name: row for row in owner.description.rows}

        def value(name: str) -> Optional[int]:
            return int(owner.values.get(name, stated[name].default)) if name in stated else None

        def values(name: str) -> Tuple[int, ...]:
            return tuple(int(v) for v in stated[name].values) if name in stated else ()

        return cls(connector, value(f"{connector}_formats"), values(f"{connector}_isp_sizes"),
                   values(f"{connector}_data_type"), value(f"{connector}_table_formats"),
                   values(f"{connector}_phases"), values(f"{connector}_width")[:2],
                   values(f"{connector}_height")[:2], value(f"{connector}_exposure_loops"))

    @classmethod
    def declared(cls, declaration) -> "HostRows":
        """The rows of the host's connector a port's `declaration` carries (`Declaration.formats` and
        the rows beside it), as `up` and the declaration's laws read them."""
        return cls(declaration.name, declaration.formats, tuple(declaration.isp_sizes),
                   tuple(declaration.data_types), declaration.table_formats, tuple(declaration.phases))


@dataclasses.dataclass(frozen=True)
class Judged:
    """One camera link as the host's rows judge it: its name, its camera's facts, the mode it runs, the
    part its head carries (`color` or `mono`), the place that declares its mode, and its camera's
    `set` command where an operator asks the mode (`nxs camera-cam0-a set`), None where the
    declaration runs it."""

    link: str
    facts: Any
    mode: str
    part: str
    where: str
    command: Optional[str] = None


def refuse_capture(rows: HostRows, links: Sequence[Judged], table: Callable[[], Sequence[CaptureMode]]) -> None:
    """Refuse the first of the modes `links` run that the host's rows `rows` take no frame of: a mode
    the port's one-format table leaves out, then a colour link at a Bayer phase the frame session
    serves none in, then a data type the frame library opens no session on, then a frame wider or
    higher than the receiver captures, then more formats than the receiver takes at once, then a
    colour link at a size the ISP opens no context at. `table`
    gives the table the port boots, asked only where a row reads it: a link whose mode it carries no
    row for runs no format, and an ISP size's alternatives are the modes it carries.

    Raises:
        InfeasibleConfig: The fact, naming the link, its value, the row and what the row takes, with
            each mode of the link's camera the rows take; two links' formats with one alternative.
            A left-out mode in the words of the link's `set` command (`_unbooted`), else of the
            declaration (`_unshared`).
    """
    _refuse_table_formats(rows, links, table)
    _refuse_phases(rows, links)
    _refuse_data_types(rows, links)
    _refuse_frames(rows, links)
    _refuse_formats(rows, links, table)
    _refuse_isp_sizes(rows, links, table)


def refuse_loops(rows: HostRows, links: Sequence[str], ways: Sequence[str]) -> None:
    """Refuse the camera links `links` whose capture records leave the host's auto exposure running, where
    the host's `<connector>_exposure_loops` row runs fewer loops at once, naming both numbers, with the ways
    out `ways`. A host that states no such row runs a loop on every link.

    Raises:
        InfeasibleConfig: The fact, with the links, the loops they run and the row's value.
    """
    if rows.exposure_loops is None or len(links) <= rows.exposure_loops:
        return
    raise InfeasibleConfig(
        f"{rows.connector}: auto exposure runs on links {' and '.join(links)}, {len(links)} loops, and "
        f"{rows.owner}.{rows.connector}_exposure_loops is {rows.exposure_loops}", alternatives=list(ways))


def _refuse_table_formats(rows: HostRows, links: Sequence[Judged], table: Callable[[], Sequence[CaptureMode]]) -> None:
    """Refuse a link whose mode the port's table carries no row for where the host states the table
    formats row: the table carries one bit depth and the phase of that depth's row with the longest
    exposure (`table_format`), so a row of another depth or phase boots on no node. A link an
    operator asks the mode of is refused whatever leaves its row out; a declared one where its own
    row is of another format (`_own_format`). A facts file without capture rows has nothing to judge."""
    if rows.table_formats is None or not links:
        return
    booted = table()
    for link in links:
        if carries(booted, link.facts, link.mode):
            continue
        if link.command is not None:
            raise _unbooted(rows.connector, link, booted)
        if (own := _own_format(link.facts, link.mode)) is not None and own != table_format(booted):
            raise _unshared(link, own, table_format(booted))


def _unbooted(port: str, link: Judged, booted: Sequence[CaptureMode]) -> InfeasibleConfig:
    """The refusal of a mode an operator asks that the port's table `booted` carries no row for: the
    table's format, the declaration that would carry the mode where its depth differs, and the
    link's `set` command with each mode the table carries."""
    depth, phase = table_format(booted)
    facts, mode = link.facts, link.mode
    alternatives = []
    if int(facts.modes[mode]["geometry"]["bit_depth"]) != depth:
        carried = f"RAW{depth}"
        alternatives.append(f"mode: {mode} on the camera node of {port}/{link.link} "
                            f"in suite.yaml (every link of the port), then nxs compose and the reboot")
    else:
        carried = f"RAW{depth} {phase}"
    alternatives += [f"{link.command} mode={name}" for name in facts.program_modes()
                     if carries(booted, facts, name)]
    return InfeasibleConfig(
        f"{port}/{link.link}: {mode_label(facts, mode)} boots on no row of this port's "
        f"table (the table carries one pixel format, {carried}, chosen by the declaration)",
        alternatives=alternatives, link=link.link)


def _unshared(link: Judged, own: Tuple[int, str], carried: Tuple[Optional[int], Optional[str]]) -> InfeasibleConfig:
    """The refusal of a declared mode whose own row, of bit depth and phase `own`, cannot share the
    port's table of `carried`, and the mode to declare instead."""
    (depth, phase), (table_depth, table_phase) = own, carried
    if depth != table_depth:
        return InfeasibleConfig(
            f"link {link.link}: {link.mode} (RAW{depth}) cannot share the port's boot table with its "
            f"RAW{table_depth} rows: the capture stack captures every mode of a node in one pixel format",
            alternatives=[f"declare a RAW{table_depth} mode on the link"], link=link.link)
    return InfeasibleConfig(
        f"link {link.link}: {link.mode} ({phase}) cannot share the port's boot table with its {table_phase} rows: "
        f"the capture stack demosaics every mode of a node by one Bayer phase",
        alternatives=[f"declare a {table_phase} mode on the link"], link=link.link)


def _own_format(facts, mode: str) -> Optional[Tuple[int, str]]:
    """The bit depth and the Bayer phase of the capture row of mode `mode` of the camera `facts`
    describe, by its geometry; None for a mode the facts give no row."""
    geo = facts.modes[mode]["geometry"]
    return next(((int(entry["bit_depth"]), str(entry["pixel_phase"]))
                 for entry in (facts.raw("capture") or {}).get("table") or ()
                 if (int(entry["width"]), int(entry["height"]), int(entry["bit_depth"])) ==
                 (int(geo["width"]), int(geo["height"]), int(geo["bit_depth"]))), None)


def _refuse_phases(rows: HostRows, links: Sequence[Judged]) -> None:
    """Refuse a colour link whose mode's row is of a Bayer phase its host's `<connector>_phases` row lacks,
    naming both, with each mode of its camera of a phase the row takes. A monochrome link takes no
    phase, and a mode the facts give no row has nothing to judge."""
    from nxs.host.capture_node import MONO

    if not rows.phases:
        return
    taken = [PIXEL_PHASES[int(value)] for value in rows.phases]
    for link in links:
        own = _own_format(link.facts, link.mode)
        if link.part == MONO or own is None or own[1] in taken:
            continue
        raise InfeasibleConfig(
            f"{rows.connector}/{link.link}: a colour link at {own[1]} opens no frame session, and "
            f"{rows.owner}.{rows.connector}_phases takes " + ", ".join(taken),
            alternatives=[f"{link.where}: {name}" for name in link.facts.program_modes()
                          if (_own_format(link.facts, name) or (0, None))[1] in taken], link=link.link)


def _refuse_data_types(rows: HostRows, links: Sequence[Judged]) -> None:
    """Refuse a link whose mode runs a data type the host's data type row takes no frame of, with
    each mode of its camera that the host's rows take (`_takes`)."""
    if not rows.data_types:
        return
    for link in links:
        code = _data_type(link.facts, link.mode)
        if code in rows.data_types:
            continue
        raise InfeasibleConfig(
            f"{rows.connector}/{link.link}: a link at {data_type_name(code)} opens no frame session, and "
            f"{rows.owner}.{rows.connector}_data_type takes " + ", ".join(data_type_name(t) for t in rows.data_types),
            alternatives=[f"{link.where}: {name}" for name in link.facts.program_modes() if _takes(rows, link, name)])


def _refuse_frames(rows: HostRows, links: Sequence[Judged]) -> None:
    """Refuse a link whose mode runs a frame wider or higher than the owner's width or height row takes,
    naming the frame and the row's floor and ceiling, with each mode of its camera the owner's rows take."""
    for suffix, span, side in (("width", rows.widths, 0), ("height", rows.heights, 1)):
        for link in links if span else ():
            size = _size(link.facts, link.mode)
            if span[0] <= size[side] <= span[-1]:
                continue
            raise InfeasibleConfig(
                f"{rows.connector}/{link.link}: a link at {size[0]}x{size[1]} opens no frame session, and "
                f"{rows.owner}.{rows.connector}_{suffix} takes {span[0]} to {span[-1]}",
                alternatives=[f"{link.where}: {name}" for name in link.facts.program_modes()
                              if _takes(rows, link, name)])


def _refuse_formats(rows: HostRows, links: Sequence[Judged], table: Callable[[], Sequence[CaptureMode]]) -> None:
    """Refuse links whose modes run more formats than the host's receiver takes at once. A format is a
    mode row's data type and size, as the receiver's pixel interfaces take them, a monochrome
    part's code riding the same data type as a Bayer one's; the first two links of other formats
    are named, each with its format as media-ctl names it."""
    from nxs.host.capture_node import MONO, format_text

    if rows.formats is None:
        return
    booted = table()
    runs: Dict[str, Tuple[Optional[str], int, int, int]] = {}
    for link in links:
        geo = link.facts.modes[link.mode]["geometry"]
        index = table_index(booted, link.facts.compatible, int(geo["width"]), int(geo["height"]),
                            int(geo["bit_depth"]))
        if index is not None:
            row = booted[index]
            runs[link.link] = (MONO if link.part == MONO else row.pixel_phase, int(row.bit_depth),
                               int(row.width), int(row.height))
    if len({run[1:] for run in runs.values()}) <= int(rows.formats):
        return
    (a, run_a), (b, run_b) = sorted(runs.items())[:2]
    raise InfeasibleConfig(
        f"{rows.connector}: links {a} and {b} run {format_text(run_a)} and {format_text(run_b)}, and the "
        f"receiver's pixel interfaces share one data type and size", alternatives=["declare one mode on both links"])


def size_value(width: int, height: int) -> int:
    """A frame size as a sizes row's value: the width above the height's 16 bits."""
    return (int(width) << SIZE_SHIFT) | int(height)


def size_of(value: int) -> Tuple[int, int]:
    """The (width, height) a sizes row's value holds (`size_value`)."""
    return int(value) >> SIZE_SHIFT, int(value) & ((1 << SIZE_SHIFT) - 1)


def _refuse_isp_sizes(rows: HostRows, links: Sequence[Judged], table: Callable[[], Sequence[CaptureMode]]) -> None:
    """Refuse a colour link whose mode runs a size the host's ISP opens no colour context at, with each mode
    of its camera at a size the row takes that the port's table carries. A monochrome link takes no
    ISP."""
    from nxs.host.capture_node import MONO

    if not rows.isp_sizes:
        return
    taken = [size_of(value) for value in rows.isp_sizes]
    for link in links:
        geo = link.facts.modes[link.mode]["geometry"]
        if link.part == MONO or (int(geo["width"]), int(geo["height"])) in taken:
            continue
        booted = table()
        alternatives = [f"{link.where}: {name}" for name in link.facts.program_modes()
                        if _size(link.facts, name) in taken and _boots(booted, link.facts, name)]
        raise InfeasibleConfig(
            f"{rows.connector}/{link.link}: a colour link at {geo['width']}x{geo['height']} opens no ISP "
            f"context, and {rows.owner}.{rows.connector}_isp_sizes takes "
            + ", ".join(f"{width}x{height}" for width, height in taken), alternatives=alternatives)


def _size(facts, mode: str) -> Tuple[int, int]:
    """The width and height mode `mode` runs."""
    geo = facts.modes[mode]["geometry"]
    return int(geo["width"]), int(geo["height"])


def carries(table: Sequence[CaptureMode], facts, mode: str) -> bool:
    """Whether `table` carries a row for mode `mode` of the camera `facts` describe, the one rule
    by which the one judge refuses a row (`refuse_capture`) and an owner keeps a variant's image
    (`OwnerBlock.keeps_variant`). A camera whose facts state no capture rows has nothing to judge."""
    return not facts.raw("capture") or _boots(table, facts, mode)


def _boots(table: Sequence[CaptureMode], facts, mode: str) -> bool:
    """Whether `table` carries a row for mode `mode` of the camera `facts` describe."""
    geo = facts.modes[mode]["geometry"]
    width, height, depth = int(geo["width"]), int(geo["height"]), int(geo["bit_depth"])
    return table_index(table, facts.compatible, width, height, depth) is not None


def _data_type(facts, mode: str) -> int:
    """The CSI-2 data type code mode `mode` runs: its MIPI data type, RAW<bit depth> where it names none."""
    entry = facts.modes[mode]
    return data_type_code((entry.get("mipi") or {}).get("data_type") or f"RAW{entry['geometry']['bit_depth']}")


def _takes(rows: HostRows, link: Judged, mode: str) -> bool:
    """Whether the owner's data type row, its width and height rows and, on a colour link, its ISP sizes
    row take mode `mode`, each row it states."""
    from nxs.host.capture_node import MONO

    size = _size(link.facts, mode)
    sized = link.part == MONO or not rows.isp_sizes or size_value(*size) in rows.isp_sizes
    framed = all(not span or span[0] <= side <= span[-1] for span, side in zip((rows.widths, rows.heights), size))
    typed = not rows.data_types or _data_type(link.facts, mode) in rows.data_types
    return typed and sized and framed


def table_format(own: Sequence[CaptureMode],
                 extensions: Sequence[CaptureMode] = (),
                 bit_depth: Optional[int] = None) -> Tuple[Optional[int], Optional[str]]:
    """The bit depth and the Bayer phase a table carries: the depth
    `bit_depth` names, else its last own row's, the row with the longest
    exposure; and the phase of the last own row of that depth. An
    extension's rows count only where no own row does."""
    rows = own or extensions
    depth = bit_depth if bit_depth is not None else (rows[-1].bit_depth if rows else None)
    of_depth = ([m for m in own if m.bit_depth == depth]
                or [m for m in extensions if m.bit_depth == depth])
    return depth, (of_depth[-1].pixel_phase if of_depth else None)


def _run_depth(own: Sequence[CaptureMode], extensions: Sequence[CaptureMode], runs) -> Optional[int]:
    """The depth of the last row of `own`, else of `extensions`, whose key `runs` holds; None for none."""
    rows = [m for m in own if m.key in runs] or [m for m in extensions if m.key in runs]
    return rows[-1].bit_depth if rows else None


def served_table(served: Sequence[Any], lanes: Optional[int] = None, bit_depth: Optional[int] = None,
                 lane_law=None, *, one_format: bool) -> List[CaptureMode]:
    """The capture table of the cameras a port's block serves (`PortLaws.serves`, each a
    `Served`): their rows at `lanes` under the block's lane law `lane_law`, the product's cameras'
    rows in the order of their exposure ceilings and an extension's after them (`_ordered`), of one
    bit depth and Bayer phase where `one_format` (`table_format`), else every row."""
    return _carried(*_served_ordered(served, lanes, lane_law), bit_depth, one_format)


def served_pool(served: Sequence[Any], lanes: Optional[int] = None, bit_depth: Optional[int] = None,
                lane_law=None, *, one_format: bool) -> List["PoolSensor"]:
    """The sensors of the pool of the cameras a port's block serves, in the order of their table
    (`served_table`): each that contributes a row, with its identity and control rows."""
    return _pool({one.facts.compatible: one.facts for one in served},
                 served_table(served, lanes, bit_depth, lane_law, one_format=one_format))


def placed_depth(placed: Sequence[Any], served: Sequence[Any], lanes: Optional[int] = None,
                 lane_law=None) -> Optional[int]:
    """The bit depth a port's stream places run (`boot_records.Place`): the depth of the rows
    of the modes the places run, by each place's compatible and the format its mode names, in the
    served cameras' table at `lanes`; where they run two depths, the row with the longest exposure
    sets it. None where no place runs a mode with a row."""
    runs = {(place.compatible, int(form["width"]), int(form["height"]), int(form["bits"]))
            for place in placed for form in place.formats if form.get("name") == place.mode}
    return _run_depth(*_served_ordered(served, lanes, lane_law), runs)


def _carried(own: Sequence[CaptureMode], extensions: Sequence[CaptureMode],
             bit_depth: Optional[int], one_format: bool) -> List[CaptureMode]:
    """The rows of `own` and `extensions` in the one bit depth and phase a table carries (`table_format`)
    where `one_format`, else every one of them."""
    if not one_format:
        return [*own, *extensions]
    carried = table_format(own, extensions, bit_depth)
    return [m for m in [*own, *extensions] if (m.bit_depth, m.pixel_phase) == carried]


def _rows(nxs_hub, desc, lanes: Optional[int] = None) -> List[CaptureMode]:
    """A facts file's capture rows as the host's table carries them, on a
    port of `lanes` CSI lanes (`nxs.camera.trailer.capture_rows`)."""
    from nxs.camera.trailer import capture_rows

    return _modes(desc, lambda: capture_rows(desc, nxs_hub, lanes))


def _served_rows(served, lanes: Optional[int], lane_law) -> List[CaptureMode]:
    """A served camera's capture rows (`Served.facts`) on a port of `lanes` CSI lanes under the
    block's lane law `lane_law`, derived by the laws of its facts as the product ships them."""
    desc = served.facts

    def derive() -> List[Dict[str, Any]]:
        bound = laws.laws(desc.product())
        return derived_rows(lane_law, desc, bound if bound is not None else laws.bind(desc), lanes)

    return _modes(desc, derive)


def _served_ordered(served: Sequence[Any], lanes: Optional[int],
                    lane_law) -> Tuple[List[CaptureMode], List[CaptureMode]]:
    """The served cameras' rows in the table's order, the product's and the extensions' (`_ordered`)."""
    return _ordered((_served_rows(one, lanes, lane_law), bool(one.extends)) for one in served)


def _ordered(rows: Iterable[Tuple[List[CaptureMode], bool]]) -> Tuple[List[CaptureMode], List[CaptureMode]]:
    """Each sensor's rows, with whether the sensor extends the product's set, as the product's
    rows and the extensions' in the table's order."""
    own: List[CaptureMode] = []
    extensions: List[CaptureMode] = []
    for found, extends in rows:
        if extends:
            extensions += found
            continue
        own += found
    # The capture stack's source validates a consumer's exposure range
    # against the node's last row, whatever mode the consumer names, and
    # hands a mode given no range that row's: the table ends on the row
    # with the longest exposure, so every row's own range passes. The
    # NXS Hub's own sensors' rows come first, so an extension's rows never
    # move an own row's index (a session names a mode by its index).
    return (sorted(own, key=lambda m: (m.exposure_ceiling_us(), m.key)),
            sorted(extensions, key=lambda m: (m.exposure_ceiling_us(), m.key)))


@dataclasses.dataclass(frozen=True)
class PoolSensor:
    """One sensor a node serves: its bus identity and its kernel controls."""

    compatible: str
    i2c_addr: int
    reg_bits: int
    val_bits: int
    #: The clock the driver's frame arithmetic counts a line in, in Hz.
    line_clock_hz: Optional[int]
    #: (control, [addr, width, order, form, p0, p1, p2, p3]) per control.
    controls: Tuple[Tuple[str, Tuple[int, ...]], ...]


def control_table(facts) -> List[Tuple[str, List[int]]]:
    """The kernel control rows of a sensor: for each control its register's
    address, width in bytes, byte order (0 little-endian, 1 big-endian), the
    formula form, and four parameters, from the facts file's registers and
    its family's law parameters. A control the sensor lacks is absent."""
    rows: List[Tuple[str, List[int]]] = []
    for name, reg, form, params in laws.control_rows(facts):
        spec = facts.registers[reg]
        order = 1 if str(spec.get("order", "le")) == "be" else 0
        padded = list(params) + [0] * (CONTROL_PARAMS - len(params))
        rows.append((name, [to_int(spec["addr"]), int(spec.get("width", 1)),
                            order, int(form), *padded]))
    return rows


def _pool(facts: Dict[str, Any], table: Sequence[CaptureMode]) -> List[PoolSensor]:
    """The pool of the sensors of `facts` (by compatible) that contribute a row of `table`, in its order."""
    pool: List[PoolSensor] = []
    for desc in _pooled(facts, table):
        compatible, meta = desc.compatible, desc.raw("meta") or {}
        # The clock the driver's frame arithmetic counts a line in: the one
        # the family's frame laws count it in, else the pixel clock of a
        # table-only part, whose line length counts pixel clocks.
        clock = getattr(laws.laws(desc), "line_clock_hz", None)
        clock_hz = clock() if clock is not None else (desc.raw("capture") or {}).get("pix_clk_hz")
        if meta.get("i2c_addr") is None:
            raise InfeasibleConfig(f"{compatible}: its facts name no meta.i2c_addr, the address the host's "
                                   f"driver reaches the head at")
        pool.append(PoolSensor(
            compatible=desc.compatible,
            i2c_addr=to_int(meta["i2c_addr"]),
            reg_bits=int(meta.get("reg_bits", REG_BITS_DEFAULT)),
            val_bits=int(meta.get("val_bits", VAL_BITS_DEFAULT)),
            line_clock_hz=int(clock_hz) if clock_hz is not None else None,
            controls=tuple((name, tuple(row)) for name, row in control_table(desc)),
        ))
    return pool


def _pooled(facts: Dict[str, Any], table: Sequence[CaptureMode]) -> List[Any]:
    """The facts of each sensor of `facts` (by compatible) that contributes a row of `table`, in its
    order. A head that serves the camera door is that driver's node, never the universal driver's:
    it has no register the host writes, so it joins no pool."""
    ordered: List[str] = []
    for mode in table:
        if mode.pool in facts and mode.pool not in ordered:
            ordered.append(mode.pool)
    return [facts[compatible] for compatible in ordered
            if not laws.serves_camera_door(str((facts[compatible].raw("meta") or {}).get("chip") or ""))]


def register_map(sensor: PoolSensor) -> Tuple[int, int]:
    """A pool sensor's register and value widths, in bits."""
    return int(sensor.reg_bits), int(sensor.val_bits)


def left_out(pool: Sequence[PoolSensor], declared: Sequence[str],
             bare: Optional[Sequence[str]] = None) -> List[str]:
    """The installed cameras of `pool` the port's nodes leave out of its pool and its table: each that
    `declared` (compatibles) does not name and whose register map no node serves. `bare` names the
    declared cameras a bare head's node serves (`declared` where None), each on a node of its own that
    serves its map. A camera map's node, an NXS Pod's or a camera door's, carries no register widths.
    With no camera of `bare` in the pool, a node serves the map of the first declared camera the pool
    holds, else of the pool's first. The boot table leaves out these alone."""
    bare = declared if bare is None else bare
    sensors = {sensor.compatible: sensor for sensor in pool}
    judged = [compatible for compatible in bare if compatible in sensors]
    judged = judged or [compatible for compatible in declared if compatible in sensors][:1] or [
        sensor.compatible for sensor in pool[:1]]
    served = {register_map(sensors[compatible]) for compatible in judged}

    return [sensor.compatible for sensor in pool
            if register_map(sensor) not in served and sensor.compatible not in declared]


def table_index(table: Sequence[CaptureMode], pool: str, width: int,
                height: int, bit_depth: int) -> Optional[int]:
    """The ``modeN`` index a geometry lands on in a table, if present."""
    for i, mode in enumerate(table):
        if mode.key == (pool, int(width), int(height), int(bit_depth)):
            return i
    return None


def no_modes(port: str, holder: str, cameras: Sequence[Optional[str]]) -> str:
    """The refusal of a port `port` whose table carries no row: the NXS Hub `holder` serves no
    sensor, then how to install each of `cameras` (by compatible) and how a pod serves one."""
    from nxs import packages

    return "\n  - ".join(
        [f"nxs host: no capture modes for {port}: NXS Hub {holder!r} carries no sensor, no "
         f"installed cam personality describes one, and no NXS Pod of the port has served one",
         *(packages.install_alternative(camera) for camera in sorted({c for c in cameras if c})),
         "nxs <nxs-pod> run upload <personality> (on the link's NXS Pod)"])
