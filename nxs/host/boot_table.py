# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The boot table a host's capture contract for a port is generated from
(`BootTable`), built over the port's root: the connector with what the
root settled at the owner's connector member, the capture table and the
pool of the cameras the block on the connector serves (`PortLaws.serves`)
that the port's node carries beside the declared ones, at the
port's lanes under that block's lane law, a placed camera's rows on a
port of two camera links topped at the pair's range, the table in the bit
depth the stream places run, of one pixel format where the owner
states its `<connector>_table_formats` row (`table.HostRows`),
and the node each place's stream takes
(`channels`). A host package and the host's files law build a port's
boot table here, never from a declaration."""

from __future__ import annotations

import dataclasses
from typing import Optional, Tuple

from nxs import blocks
from nxs.camera import described, settled
from nxs.camera.port_laws import Served
from nxs.camera.port import PortView
from nxs.camera.lone import LoneHead
from nxs.camera.solve import described_rows, describer
from nxs.finding import InfeasibleConfig
from nxs.records.fields import PIXEL_PHASES, data_type_name, pixel_bits
from nxs.records.outputs import OutputRow

from . import table as tables
from .boot_records import UNCARRIED, BootTable, Connector, Place, channels, nodes

#: The reference clock in kHz a described stream's capture row names: the host drives no sensor there,
#: and a Jetson's channel node states a clock all the same.
DESCRIBED_MCLK_KHZ = 24000


def boot_table(view, composed) -> BootTable:
    """The boot table of the root `composed` (`roots.Composed`) read through its `view`
    (`roots.RootView`). SystemExit names the install where the table carries no row
    (`table.no_modes`), and a passive node whose stream's image holds no mode table
    (`boot_records.channels`)."""
    port = PortView.of(view)
    owner, member = _member(composed)
    at = composed.attributes.get(owner, {}).get(member, {})
    direct = port.nxs_hub is None
    placed = places(composed)
    passive = int(composed.facts.get(settled.OWNED, 1)) == 0
    rows = described_rows(view, port)
    if rows is not None:
        return BootTable(connector=_connector(view, owner, at, direct),
                         table=tuple(_described_mode(place, row) for place, row in zip(placed, rows)),
                         channels=channels(nodes(placed), passive, composed.name))
    laws = port.nxs_hub.laws if port.nxs_hub is not None else LoneHead()
    lanes = None if direct else int(at["lanes"])
    lane_law = laws.lane_ceiling if lanes is not None else None
    served = _pooled(port, laws.serves(port))
    # A camera map's node, a camera door's or a passive port's, carries no register widths.
    bare = () if passive else tuple(place.compatible for place in placed if not place.door)
    depth = tables.placed_depth(placed, served, lanes, lane_law)
    one = tables.HostRows.of(view).table_formats is not None
    pooled = tables.served_pool(served, lanes, depth, lane_law, one_format=one)
    served = _carried(placed, served, pooled, bare)
    table = tables.served_table(served, lanes, depth, lane_law, one_format=one)
    if not table:
        holder = port.nxs_hub.node if port.nxs_hub is not None else view.root.port
        raise SystemExit(tables.no_modes(view.root.port, holder, [place.compatible for place in placed]))
    table = _paired(port, laws, placed, table)
    connector = _connector(view, owner, at, direct)
    pool = tuple(tables.served_pool(served, lanes, depth, lane_law, one_format=one))
    held = channels(nodes(placed, not passive), passive, composed.name)

    return BootTable(connector=connector, table=tuple(table), pool=pool, channels=held, direct=direct,
                     heads=_heads(pool, placed, bare, held, direct))


def _connector(view, owner: str, at, direct: bool) -> Connector:
    """The port's connector with what the root settled at the owner's member `at`. A direct port's solve
    settles no connection lanes: the camera drives the connector at its own."""
    return Connector(name=view.root.port, lanes=int(at[settled.HEAD_LANES] if direct else at["lanes"]),
                     rate_mbps=0, streams=(), bus=str(view.node(owner).description.laws.bus(view.root.port) or ""),
                     **{name: at.get(name) for name in UNCARRIED})


def refuse_described(rows: tables.HostRows, composed) -> None:
    """Refuse a place of the described root `composed` whose stream the owner's rows `rows` take no frame of, in
    the words the host refuses a drawn camera's (`table.refuse_capture`): a data type its data type row takes
    none of, then a colour place at a size its ISP sizes row takes none of. InfeasibleConfig naming the place's
    link, whose way out is the describing device's own compose; nothing for a root no device describes."""
    found = described_rows(composed.view)
    if found is None:
        return
    own = [f"compose {describer(composed.view, PortView.of(composed.view))} from its own declaration"]
    taken = [tables.size_of(value) for value in rows.isp_sizes]
    for row in found:
        where = f"{rows.connector}/{described.link(row)}"
        if rows.data_types and row.format not in rows.data_types:
            raise InfeasibleConfig(f"{where}: a link at {data_type_name(row.format)} opens no frame session, and "
                                   f"{rows.owner}.{rows.connector}_data_type takes "
                                   + ", ".join(data_type_name(code) for code in rows.data_types), alternatives=own)
        if taken and row.phase < len(PIXEL_PHASES) and (row.width, row.height) not in taken:
            raise InfeasibleConfig(f"{where}: a colour link at {row.width}x{row.height} opens no ISP context, and "
                                   f"{rows.owner}.{rows.connector}_isp_sizes takes "
                                   + ", ".join(f"{width}x{height}" for width, height in taken), alternatives=own)


def _described_mode(place: Place, row: OutputRow) -> tables.CaptureMode:
    """The capture row of a described place's one format, under the describing device's compatible. The
    row states no line time and the host drives no control: the line is the width at the CSI stream's
    own pixel clock on the row's lanes, the rates the row's range, the exposure up to the longest frame
    and the gain none. A row of no Bayer order, a mono part's, books the first order, as a drawn mono
    camera's capture row does."""
    wire = pixel_bits(row.format) or row.bits
    phase = PIXEL_PHASES[row.phase] if row.phase < len(PIXEL_PHASES) else PIXEL_PHASES[0]
    longest_us = 1_000_000_000 // max(row.rate_min_mfps, 1)
    return tables.CaptureMode(
        pool=place.compatible, width=row.width, height=row.height, bit_depth=row.bits, pixel_phase=phase,
        line_length=row.width, max_fps=row.rate_max_mfps / 1000, min_exp_us=1, mclk_khz=DESCRIBED_MCLK_KHZ,
        pix_clk_hz=row.rate_mbps * 1_000_000 * row.lanes // wire,
        gain={"factor": 1, "min": 0, "max": 0, "step": 1, "default": 0}, hdr_ratio={"min": 1, "max": 1},
        exposure={"factor": 1_000_000, "max_us": longest_us, "step": 1, "default_us": longest_us},
        framerate={"factor": 1_000_000, "min_fps": row.rate_min_mfps / 1000, "step": 1},
        default_fps=row.rate_max_mfps / 1000, rate_mbps=row.rate_mbps, pixel_bits=wire if wire != row.bits else None)


def _paired(port: PortView, laws, placed: Tuple[Place, ...], table):
    """`table` with each row a placed camera runs on a port of two camera links topped at the ceiling of the
    pair's range at the row's mode (`PortLaws.range`), the lowest over the links that carry the camera:
    the kernel takes a node's top rate as the frame_rate control's maximum, and one camera's ceiling is a
    rate the pair never runs. A lone link's rows and the rows of a pool sensor no link carries keep theirs."""
    links = {link.name for link in port.links if link.camera is not None and not link.left_out}
    if len(links) < 2:
        return table
    ceilings = {}
    for place in (one for one in placed if one.link in links):
        for form in place.formats:
            key = (place.compatible, int(form["width"]), int(form["height"]), int(form["bits"]))
            try:
                ceiling = float(laws.range(port, place.link, str(form["name"])).ceiling)
            except (InfeasibleConfig, blocks.Refused):
                # A mode the pair runs at no rate is refused where a link runs it; its row keeps its own.
                continue
            ceilings[key] = min(ceiling, ceilings.get(key, ceiling))

    return [_topped(row, ceilings.get(row.key)) for row in table]


def _topped(row: tables.CaptureMode, ceiling: Optional[float]) -> tables.CaptureMode:
    """`row` with its top rate at `ceiling` where that is lower, its default never above it."""
    if ceiling is None or ceiling >= row.max_fps:
        return row
    top = round(ceiling, 3)
    default = min(row.default_fps, top) if row.default_fps is not None else None

    return dataclasses.replace(row, max_fps=top, default_fps=default)


def _heads(pool, placed: Tuple[Place, ...], bare: Tuple[str, ...], held, direct: bool):
    """The pool sensors the bare heads' nodes serve (`BootTable.heads`): none where every channel's
    node is a camera map, which carries no widths. A channel the solved
    graph puts no node on takes a bare head's, as a port of no graph does. Beside a bare head's
    place, the cameras that ride camera map nodes alone are left out; None for the whole pool."""
    if all(vc in held and held[vc].camera_map for vc in ((0,) if direct else (0, 1))):
        return ()
    mapped = {place.compatible for place in placed} - set(bare) if bare else set()
    heads = tuple(sensor for sensor in pool if sensor.compatible not in mapped)

    return heads if len(heads) < len(pool) else None


def _pooled(port: PortView, served: Tuple[Served, ...]) -> Tuple[Served, ...]:
    """The cameras a port's table pools: those the block on its connector serves, then the facts of
    each link's camera's laws that no served camera's compatible names, a sensor a pod served
    that no installed personality describes, which the product's set holds."""
    held = {one.facts.compatible for one in served}
    out = list(served)
    for link in port.links:
        laws = port.camera_laws(link.name) if link.camera is not None else None
        facts = getattr(laws, "facts", None)
        if facts is not None and facts().compatible not in held:
            held.add(facts().compatible)
            out.append(Served(facts(), False))
    return tuple(out)


def _carried(placed: Tuple[Place, ...], served: Tuple[Served, ...], pool,
             bare: Tuple[str, ...]) -> Tuple[Served, ...]:
    """The served cameras the port's nodes carry: each bare head's camera rides a node of its own that
    serves its register map (`pool`, the pool of all of `served`; `bare`, the places' cameras a bare
    head's node serves). An installed camera the places do not run whose map no node serves is left
    out (`table.left_out`, the port's table's rule too). A camera map's node, a camera door's or a
    passive port's, carries no register widths and no control table, so its camera takes no map."""
    left = tables.left_out(pool, [place.compatible for place in placed], bare)

    return tuple(one for one in served if one.facts.compatible not in left)


def places(composed) -> Tuple[Place, ...]:
    """The stream places of the root `composed` (`roots.Composed`) at its owner's connector member,
    as the camera family settles them: place k of the composed camera links in the port's link
    order (`PortView.links`), then each camera link the composition leaves out. The link's name and
    the camera's node come from the root's view, the rest from what the root settled there."""
    owner, member = _member(composed)
    at = composed.attributes.get(owner, {}).get(member, {})
    rows = described_rows(composed.view)
    if rows is not None:
        return tuple(_described_place(k, row, at) for k, row in enumerate(rows))
    links = [link for link in PortView.of(composed.view).links if link.camera is not None]
    ordered = [link for link in links if not link.left_out] + [link for link in links if link.left_out]
    out = []
    for k, link in enumerate(ordered):
        if f"{settled.STREAM_COMPATIBLE}{k}" not in at and f"{settled.STREAM_VC}{k}" not in at:
            continue
        door = int(at.get(f"{settled.STREAM_DOOR}{k}", 0))
        vc = at.get(f"{settled.STREAM_VC}{k}")
        out.append(Place(index=k, vc=int(vc) if vc is not None else None, door=bool(door),
                         part=int(at.get(f"{settled.STREAM_PART}{k}", 0)), link=link.name,
                         addr=door or _address(composed, link.camera), image=_image(composed, link.camera.node),
                         compatible=str(at.get(f"{settled.STREAM_COMPATIBLE}{k}", "")),
                         formats=tuple(at.get(f"{settled.STREAM_FORMATS}{k}", ())),
                         mode=str(at.get(f"{settled.STREAM_MODE}{k}", "")), camera=link.camera.node))
    return tuple(out)


def _described_place(k: int, row: OutputRow, at) -> Place:
    """Place `k` of a described port, from what the root settled at the owner's member `at`: the link the
    row names, no camera and no image, and the row's one format as its node's mode table."""
    return Place(index=k, vc=int(at[f"{settled.STREAM_VC}{k}"]), door=False, part=int(at[f"{settled.STREAM_PART}{k}"]),
                 link=described.link(row) or "", addr=int(at[f"{settled.STREAM_ADDRESS}{k}"]),
                 compatible=str(at[f"{settled.STREAM_COMPATIBLE}{k}"]),
                 formats=tuple(at[f"{settled.STREAM_FORMATS}{k}"]), mode=str(at[f"{settled.STREAM_MODE}{k}"]),
                 modes=described.mode_table(row))


def _member(composed) -> Tuple[str, str]:
    """The owner's connector member the root's tree hangs from, as `(owner, port)`; the port is ""
    where nothing hangs from the owner."""
    owner = composed.view.root.owner
    return next((end for end in composed.tree.values() if end[0] == owner), (owner, ""))


def _address(composed, camera) -> int:
    """The address the owner reaches the camera `camera` (a peer) at, as the root settled it at its own port."""
    return int(composed.attributes.get(camera.node, {}).get(camera.port, {}).get(settled.ADDRESS, 0))


def _image(composed, node: str) -> Optional[bytes]:
    """The image node `node` runs, as the root holds it (`Composed.images`); None for none."""
    key = composed.images.get(node)
    return composed.files.get(key) if key is not None else None
