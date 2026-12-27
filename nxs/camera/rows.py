# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A camera's rows as its `node` document reports them (`report.rows`),
which a camera node declares as its ROS 2 parameters: each row of the
camera's description in the form `nxs <port>/<link> set` takes it, its
value and its range in effect at the camera's door, whether a run sets it,
and the line a set of it prints now whatever its value (`Seen.refusal`).
The host's `auto_exposure` row follows them, `on` while a loop runs on the
link (`Seen.loop`). The door is read once per cell array, its served rows
alone (`Seen.cells`). A door that does not answer leaves each value null
and each range the description's."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.blocks import Seen
from nxs.camera.lone import rate_floor
from nxs.description import Description, display, present

ParamId = NxsMap.ParamId
ParamKind = NxsDriverImage.ParamKind

#: A row's value type, in the form a set takes it.
INTEGER, DOUBLE, STRING = "integer", "double", "string"
#: The cell arrays a door serves, by their index.
LIVE, MIN, MAX, STEP = 0, 1, 2, 3
#: The rate row's unit in the document, and its milli-frames a second in one frame a second.
RATE_UNIT, MFPS_PER_FPS = "fps", 1000
#: The document's kind of a row by its `ParamKind`.
KINDS = {value: name.lower() for value, name in ParamKind._NAMES.items()}
#: Why no run sets a row, where another step sets it, by the row's name.
SET_BY = {"trigger": "the NXS Hub's frame sync sets it", "line_time": "the graph sets it from the pair's line"}
#: Why no run sets a row the device serves, the run state, and a run row the declaration states.
SERVED_BY_DEVICE = "the device serves it"
RUN_STATE = "the run state: nxs up and nxs down set it"
DECLARED = "the declaration sets it, and nxs compose applies it"
#: The host's image processor row at a camera link, which takes the loop off the link, and its values.
AUTO_EXPOSURE, OFF, ON = "auto_exposure", "off", "on"


def rows(description: Description, served: Sequence[str], seen: Seen, laws: Any) -> List[Dict[str, Any]]:
    """Each row of `description` in its order, then `auto_exposure`. `served` are the rows the camera's
    door holds cells of, in their order, which `seen.cells` reads. The rate row takes the lawful range of
    `laws` at the mode the door runs, else at the mode the root read (`_rate_range`)."""
    cells = _cells(seen, served)
    entries = [_entry(row, cells.get(row.name), seen.followed.get(row.name)) for row in description.rows]
    _rate_range(entries, description, seen, laws)
    entries.append({"name": AUTO_EXPOSURE, "kind": KINDS[int(ParamKind.APPLY)], "unit": "", "type": STRING,
                    "values": [OFF, ON], "value": ON if seen.loop is not None else OFF, "read_only": False})
    for entry in entries:
        entry["note"] = (seen.refusal(entry["name"]) if seen.refusal is not None else None) or ""

    return entries


def _cells(seen: Seen, served: Sequence[str]) -> Dict[str, Tuple[int, int, int, int]]:
    """Each served row's LIVE, MIN, MAX and STEP words by name, from one read of each array; empty where an
    array does not read whole."""
    if seen.cells is None or not served:
        return {}
    arrays = [seen.cells(served, array) for array in (LIVE, MIN, MAX, STEP)]
    if any(words is None or any(name not in words for name in served) for words in arrays):
        return {}

    return {name: tuple(int(words[name]) for words in arrays) for name in served}


def _entry(row: Any, cell: Optional[Tuple[int, int, int, int]], followed: Optional[Sequence[int]]) -> Dict[str, Any]:
    """One row's entry without its note: the set's form, its range or its values, the value `cell` holds,
    and why no run sets it."""
    reason = _read_only(row)
    named = present(row).labels is not None and (reason is not None or int(row.id) == ParamId.MODE)
    entry = _form_of(row, named)
    if row.is_range:
        entry.update(_range(row, cell))
    else:
        entry["values"] = _values(row, followed, named)
    entry["value"] = _shown(row, cell[0], named) if cell is not None else None
    entry["read_only"] = reason is not None
    if reason is not None:
        entry["reason"] = reason

    return entry


def _form_of(row: Any, named: bool) -> Dict[str, Any]:
    """A row's name, its kind, its unit and its value type in the form a set takes it: a name for a `named` row,
    frames a second for the rate, else a whole number."""
    rate = int(row.id) == ParamId.FRAME_RATE_MFPS

    return {"name": row.name, "kind": KINDS.get(int(row.kind), str(int(row.kind))),
            "unit": RATE_UNIT if rate else str(row.unit or ""),
            "type": STRING if named else (DOUBLE if rate else INTEGER)}


def _range(row: Any, cell: Optional[Tuple[int, int, int, int]]) -> Dict[str, Any]:
    """A range row's minimum, maximum and step in the set's form: the door's cells where `cell` holds them, else
    the description's; a step under 1 reads 1."""
    low, high, step = ([_signed(row, word) for word in cell[1:]] if cell is not None
                       else [int(value) for value in row.values[:3]])

    return {"minimum": _form(row, low), "maximum": _form(row, high), "step": _form(row, max(1, step))}


def _values(row: Any, followed: Optional[Sequence[int]], named: bool) -> List[Any]:
    """An enum row's values in the set's form, those `followed` names alone where it names any."""
    taken = set(followed) if followed else None

    return [_shown(row, value, named) for value in row.values if taken is None or value in taken]


def _read_only(row: Any) -> Optional[str]:
    """Why no run of the tool sets the row, None for a row a set takes: a row the device serves, the run
    state, a row another step sets, and any run row but the mode, the declaration's."""
    if row.is_read_only:
        return SERVED_BY_DEVICE
    if int(row.kind) == ParamKind.GATE:
        return RUN_STATE
    if row.name in SET_BY:
        return SET_BY[row.name]
    if int(row.kind) == ParamKind.RUN and int(row.id) != ParamId.MODE:
        return DECLARED

    return None


def _rate_range(entries: List[Dict[str, Any]], description: Description, seen: Seen, laws: Any) -> None:
    """The rate row's range: the lawful range of `laws` at the mode the door runs, else at the mode the root
    read; the door's or the description's where neither names a mode or the laws bind no range."""
    rate = _with_id(entries, description, ParamId.FRAME_RATE_MFPS)
    mode = _mode(entries, description, seen)
    if rate is None or mode is None or laws is None:
        return
    try:
        rate["minimum"], rate["maximum"] = float(rate_floor(laws, mode)), float(laws.fps_ceiling(mode))
    except (AttributeError, KeyError, LookupError, ValueError):
        return


def _mode(entries: Sequence[Dict[str, Any]], description: Description, seen: Seen) -> Optional[str]:
    """The mode the door runs by name, else the one the root read; None for neither."""
    entry = _with_id(entries, description, ParamId.MODE)
    if entry is None:
        return None
    if entry["value"] is not None:
        return str(entry["value"])
    if entry["name"] not in seen.values:
        return None

    return display(description.row(entry["name"]), int(seen.values[entry["name"]]))


def _with_id(entries: Sequence[Dict[str, Any]], description: Description, row_id: int) -> Optional[Dict[str, Any]]:
    """The entry of the description's row of the standard id `row_id`, None for none."""
    return next((entry for entry, row in zip(entries, description.rows) if int(row.id) == row_id), None)


def _shown(row: Any, raw: int, named: bool) -> Any:
    """A value in the set's form: its name, the rate in frames a second, else the whole number in the row's
    unit."""
    return display(row, raw) if named else _form(row, _signed(row, raw))


def _form(row: Any, value: int) -> Any:
    """A number in the row's unit in the set's form: the rate in frames a second."""
    if int(row.id) == ParamId.FRAME_RATE_MFPS:
        return int(value) / MFPS_PER_FPS

    return int(value)


def _signed(row: Any, word: int) -> int:
    """A cell's u32 word as the row's value: two's complement for a signed row."""
    return word - (1 << 32) if row.is_signed and word & 0x80000000 else word


__all__ = ["AUTO_EXPOSURE", "DOUBLE", "INTEGER", "STRING", "rows"]
