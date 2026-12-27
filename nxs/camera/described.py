# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The stream places of a connector whose streams another device describes: one place for each
`CSI` row of payload `CAMERA` the device's output rows state (`nxs.records.outputs`), in the rows'
order. The caller hands the rows in as a root fact (`OUTPUTS`). A place's virtual channel is the
row's index, its door 0 and its control passive, its part mono where the row states no Bayer order,
its one format the row's size, bits and order, its rate the row's highest, its compatible the
describing device's and its address the one the NXS Hub's package gives the row's link. Its
passive node's mode table is that one format (`mode_table`). A row states no line time, so a
described place settles no timed stream. The rows are held to the cable the solve settles
(`refuse`). Before any compose, `cable_connector` names the host connector a described device's cable reaches, from the
rows the device serves and the host's connector rows."""

from __future__ import annotations

import dataclasses
from typing import Any, Collection, Dict, List, Mapping, Optional, Sequence, Tuple

from nxs import blocks
from nxs._generated_constants import NxsMap
from nxs.camera import settled
from nxs.records.fields import PARTS, PIXEL_PHASES, data_type_name, mode_entry
from nxs.records.outputs import OutputRow, decode_rows, encode_rows

#: The root fact the caller hands a described device's output rows in, the hex of their bytes.
OUTPUTS = "outputs"
#: The field of a row each NXS Hub row of its cable's lanes and lane rate states, by the row name's last word.
SENDS = {"lanes": "lanes", "rate": "rate_mbps"}


@dataclasses.dataclass(frozen=True)
class Cable:
    """The cable a described port's streams arrive on, as its refusals name it: the describing device, the
    NXS Hub and its own port on the cable, the connector whose rows the NXS Hub states for that output, the
    owner's connector, the lanes and the lane rate the solve settles on the cable, and the places the owner's
    connector captures (None where it states no `vcs` row)."""

    device: str
    nxs_hub: str
    port: str
    rows: str
    connector: str
    lanes: int
    rate_mbps: int
    captures: Optional[int]


def csi_rows(facts: Mapping[str, Any]) -> Optional[Tuple[OutputRow, ...]]:
    """The `CSI` rows among the output rows the root facts `facts` hand in, in their order; None where they
    hand in none."""
    held = facts.get(OUTPUTS)
    if held is None:
        return None
    return tuple(row for row in decode_rows(bytes.fromhex(str(held))) if row.door == NxsMap.OutputDoor.CSI)


def camera_rows(facts: Mapping[str, Any]) -> Optional[Tuple[OutputRow, ...]]:
    """The `CSI` rows of payload `CAMERA` among the output rows the root facts `facts` hand in, in
    their order; None where they hand in none."""
    rows = csi_rows(facts)
    return None if rows is None else tuple(row for row in rows if row.payload == NxsMap.OutputPayload.CAMERA)


def refuse(rows: Sequence[OutputRow], cable: Cable) -> None:
    """Refuse at the cable the `CSI` rows `rows` where the cable does not carry them: a row of another payload
    than a camera's, two rows of two lane counts or two lane rates, more streams than the owner's connector
    captures, and rows at other lanes or another lane rate than the solve settles. `blocks.Refused`, naming
    the row and the way out."""
    where, own = f"connections.{cable.nxs_hub}.{cable.port}", [f"compose {cable.device} from its own declaration"]
    other = next((k for k, row in enumerate(rows) if row.payload != NxsMap.OutputPayload.CAMERA), None)
    if other is not None:
        payload = NxsMap.OutputPayload._NAMES.get(rows[other].payload, str(rows[other].payload)).lower()
        raise blocks.Refused(f"{where}: {cable.device}'s row {other} sends a {payload} on the csi output, and a "
                             f"host takes a camera's stream there", own, where=where)
    for field, unit in (("lanes", " lanes"), ("rate_mbps", " Mbps")):
        stated = [getattr(row, field) for row in rows]
        k = next((k for k, value in enumerate(stated) if value != stated[0]), None)
        if k is not None:
            raise blocks.Refused(f"{where}: {cable.device}'s rows 0 and {k} state {stated[0]} and {stated[k]}{unit} "
                                 f"for one output", own, where=where)
    if cable.captures is not None and len(rows) > cable.captures:
        raise blocks.Refused(f"{where}: {cable.nxs_hub} carries {len(rows)} camera links on {len(rows)} virtual "
                             f"channels, and {cable.connector} captures {cable.captures}", own, where=where)
    if rows:
        _held(rows[0], cable, where)


def _held(row: OutputRow, cable: Cable, where: str) -> None:
    """Refuse a row whose lanes or lane rate are not the cable's, the lanes first in the line. Its way out names
    each of the two the row does not share with the cable (`_owned`)."""
    sends = f"{where}: {cable.device} sends {row.lanes} lanes at {row.rate_mbps} Mbps, and {cable.connector} settles"
    off = {word: (getattr(row, field), getattr(cable, field)) for word, field in SENDS.items()
           if getattr(row, field) != getattr(cable, field)}
    if off:
        settled_at = f"{cable.lanes}" if "lanes" in off else f"{cable.rate_mbps} Mbps"
        raise blocks.Refused(f"{sends} {settled_at}", [_owned(cable, off)], where=where)


def _owned(cable: Cable, off: Mapping[str, Tuple[int, int]]) -> List[str]:
    """The lines of one way out of a row the describing device sends off the cable, by each of `off` (`lanes`,
    `rate`) at the value the row sends and the one the cable settles, in order of preference. First the NXS
    Hub's row `<rows>_<word>` of each at the row's value, then the device's own compose with each of those rows
    at the cable's. The host reads the rows from the device (`describing`), so the device's own declaration
    states them."""
    rows = {f"{cable.rows}_{word}": values for word, values in off.items()}

    return [" and ".join(f"nodes.{cable.nxs_hub}.parameters.{row}: {sent}" for row, (sent, _at) in rows.items()),
            f"compose {cable.device} from its own declaration with its NXS Hub's "
            + " and ".join(f"{row}: {at}" for row, (_sent, at) in rows.items())]


def sent_at(facts: Mapping[str, Any], rows: Mapping[str, int]) -> Dict[str, Any]:
    """The root facts `facts` with each `CSI` row of the output rows they hand in sent at the values `rows`
    names by the NXS Hub's row (`csi_lanes: 2`, `csi_rate: 2400`, `SENDS`): what the describing device hands in
    once its own compose declares them."""
    held = decode_rows(bytes.fromhex(str(facts[OUTPUTS])))
    fields = {SENDS[name.rpartition("_")[2]]: value for name, value in rows.items()}
    sent = [dataclasses.replace(row, **fields) if row.door == NxsMap.OutputDoor.CSI else row for row in held]

    return {**facts, OUTPUTS: encode_rows(sent).hex()}


def link(row: OutputRow) -> Optional[str]:
    """The letter of the link row `row`'s stream comes from, A for source 0; None for none."""
    return None if row.source == NxsMap.OUTPUT_NONE else chr(ord("A") + row.source)


def form(row: OutputRow) -> Dict[str, Any]:
    """The one format row `row` runs, as `settled.FORMAT_FIELDS` names it: named for its size and
    data type, with its Bayer order where it states one and its highest rate as its top rate."""
    phase = PIXEL_PHASES[row.phase] if row.phase < len(PIXEL_PHASES) else None
    record = {"name": f"{row.width}x{row.height}_{data_type_name(row.format).lower()}", "width": row.width,
              "height": row.height, "bits": row.bits, "phase": phase, "fps_max": row.rate_max_mfps / 1000}
    return {field: value for field, value in record.items() if value is not None}


def mode_table(row: OutputRow) -> bytes:
    """The mode table of a described place's passive node: one `ModeEntry` row of the format `row`
    runs, the default mode, value 0, with the row's lanes, lane rate, data type, highest rate and
    Bayer order."""
    return mode_entry(row.width, row.height, row.lanes, row.rate_mbps, row.format, NxsMap.MODE_FLAG_DEFAULT,
                      row.rate_max_mfps, 0, row.phase)


def places(rows: Tuple[OutputRow, ...], compatible: str, addresses: Mapping[str, int]) -> Dict[str, Any]:
    """The names each place of `rows` settles at the owner's connector member, with the connector's
    `vcs`, a row for each link letter through the last a row names: `compatible` is the describing
    device's, and `addresses` the address the NXS Hub's package gives each link (0 for one it gives none)."""
    letters = [ord(name) - ord("A") for row in rows if (name := link(row)) is not None]
    out: Dict[str, Any] = {"vcs": 1 + max(letters, default=-1)}
    for k, row in enumerate(rows):
        record = form(row)
        part = "mono" if "phase" not in record else "color"
        stated = {settled.STREAM_VC: row.index, settled.STREAM_DOOR: 0, settled.STREAM_PART: PARTS[part],
                  settled.STREAM_ADDRESS: int(addresses.get(link(row) or "", 0)),
                  settled.STREAM_COMPATIBLE: compatible, settled.STREAM_FORMATS: [record],
                  settled.STREAM_MODE: record["name"], settled.STREAM_CONTROL: settled.CONTROL_PASSIVE,
                  settled.RATE_MFPS: row.rate_max_mfps}
        out.update({f"{name}{k}": value for name, value in stated.items()})
    return out


@dataclasses.dataclass(frozen=True)
class Ways:
    """The next steps a refusal of a described device's connector names: the declaration at `declaration`, to
    declare the device in by hand, and the describing device's type, whose description states what it sends."""

    declaration: str
    device: str

    @property
    def declare(self) -> List[str]:
        """The step of a connector the declaration holds: declare the device in it, then compose."""
        return [f"declare it in {self.declaration}, then nxs compose"]

    @property
    def describe(self) -> List[str]:
        """The step of rows no connector takes: the command that describes the device's type."""
        return [f"nxs describe {self.device}"]


@dataclasses.dataclass(frozen=True)
class Fit:
    """The host connector a described device's cable reaches, the lanes and the lane rate its rows state, and
    the camera streams they describe."""

    connector: str
    lanes: int
    rate_mbps: int
    streams: int


def cable_connector(rows: Sequence[OutputRow], owner: Any, held: Collection[str], named: Optional[str],
                    where: str, ways: Ways) -> Optional[Fit]:
    """The connector of the host whose description is `owner` that the cable of the `CSI` camera rows `rows`
    reaches: the one `named`, else the one connector whose rows take the rows' lanes, lane rate and virtual
    channels and that `held` does not name, the connectors the declaration names a node at. None where `rows`
    hold no `CSI` row of a camera. `blocks.Refused` at `where` for two or more such connectors, naming the
    command for each in its line, for none, and for a named connector that holds a node, is no connector or
    does not take the rows, with both numbers. `blocks.Undecided` where every connector holds a node or no
    free one takes the rows. Each refusal but the first names its next step among `ways`: the host's
    description for no such connector, the declaration for a held one, the device's description for rows
    no connector takes."""
    cameras = [row for row in rows if row.door == NxsMap.OutputDoor.CSI and row.payload == NxsMap.OutputPayload.CAMERA]
    if not cameras:
        return None
    taken = {port.name: owner.attributes(f"{port.name}.csi") for port in owner.ports
             if port.type == NxsMap.PortType.CONNECTOR and "lanes" in owner.attributes(f"{port.name}.csi")}
    if named is not None and named not in taken:
        raise blocks.Refused(f"{where}: the host has no camera connector {named}, and it has {_and(taken)}",
                             [f"nxs describe {owner.type}"], where=where)
    chosen = (_named(cameras, taken, held, named, where, ways) if named is not None
              else _only(cameras, taken, held, where, ways))
    return Fit(chosen, cameras[0].lanes, cameras[0].rate_mbps, len(cameras))


def _named(rows: Sequence[OutputRow], taken: Mapping[str, Mapping[str, Any]], held: Collection[str], named: str,
           where: str, ways: Ways) -> str:
    """`named`, where it is a connector of `taken` that `held` does not name and that takes `rows`."""
    if named in held:
        raise blocks.Refused(f"{where}: {named} holds what the declaration names", ways.declare, where=where)
    why = _misfit(rows, taken[named], named)
    if why is not None:
        raise blocks.Refused(f"{where}: {why}", ways.describe, where=where)
    return named


def _only(rows: Sequence[OutputRow], taken: Mapping[str, Mapping[str, Any]], held: Collection[str], where: str,
          ways: Ways) -> str:
    """The one connector of `taken` that `held` does not name and that takes `rows`."""
    judged = {name: _misfit(rows, attributes, name) for name, attributes in taken.items() if name not in held}
    fits = [name for name, why in judged.items() if why is None]
    if len(fits) == 1:
        return fits[0]
    if fits:
        raise blocks.Refused(f"{where}: its csi output fits {_and(fits)}, and no host senses which one its cable "
                             f"reaches: {', or '.join(f'nxs generate {name}' for name in fits)}", where=where)
    if not judged:
        raise blocks.Undecided(f"{where}: every camera connector holds what the declaration names", ways.declare,
                               where=where)
    raise blocks.Undecided(f"{where}: no free camera connector takes its csi output: {'; '.join(judged.values())}",
                           ways.describe, where=where)


def _misfit(rows: Sequence[OutputRow], attributes: Mapping[str, Any], connector: str) -> Optional[str]:
    """Why the connector `connector`, whose CSI input's rows are `attributes`, does not take the first row of
    `rows` it does not take, both numbers in the line; None where it takes every row."""
    return next((why for why in (_row_misfit(row, attributes, connector) for row in rows) if why is not None), None)


def _row_misfit(row: OutputRow, attributes: Mapping[str, Any], connector: str) -> Optional[str]:
    """Why `connector` does not take `row`'s lanes, its lane rate or its virtual channel; None where it does."""
    lanes, rate, channels = attributes["lanes"], attributes.get("rate_mbps"), attributes.get("vcs")
    if not _takes(lanes, row.lanes):
        return f"{connector} takes {_spelled(lanes)} lanes, and the device sends {row.lanes}"
    if rate is not None and not _takes(rate, row.rate_mbps):
        return f"{connector} takes {_spelled(rate)} Mbps, and the device sends {row.rate_mbps} Mbps"
    if channels is not None and row.index >= max(channels.values):
        return (f"{connector} captures virtual channels 0 to {max(channels.values) - 1}, and the device sends on "
                f"{row.index}")
    return None


def _takes(row: Any, value: int) -> bool:
    """Whether the row `row` takes `value`: within its span, else among its values."""
    return row.values[0] <= value <= row.values[1] if row.is_range else value in row.values


def _spelled(row: Any) -> str:
    """The values the row `row` takes as a line names them: `100 to 2400`, `2 or 4`."""
    return f"{row.values[0]} to {row.values[1]}" if row.is_range else " or ".join(str(v) for v in row.values)


def _and(names: Collection[str]) -> str:
    """`names` joined as a line names them: `cam0`, `cam0 and cam1`, `cam0, cam1 and cam2`."""
    listed: List[str] = list(names)
    return listed[0] if len(listed) == 1 else f"{', '.join(listed[:-1])} and {listed[-1]}"


__all__ = ["Cable", "Fit", "OUTPUTS", "Ways", "cable_connector", "camera_rows", "csi_rows", "form", "link", "mode_table",
           "places", "refuse", "sent_at"]
