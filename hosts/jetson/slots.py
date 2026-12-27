# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The values the Jetson's overlay templates take that no fact states as it stands: the lanes and the tail
of a direct port, each virtual channel's node, the module node the carrier names, per mode its line clock,
frame rates and lane polarity, and per pooled sensor its control rows.

A channel a stream rides takes its node at the stream's address, a camera door's node for a door's, else a
head the universal driver programs. On a port the host does not own every stream's node is the camera door
driver's passive node: it carries its head's whole mode table and transfers nothing. A channel no stream
rides keeps the template's address. The VC0 node of a direct port is the camera's own, pinned to the clock
its tables assume."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping, Optional

import yaml
from nxs.store import load_yaml

from nxs._generated_constants import NxsMap
from nxs.host.table import REG_BITS_DEFAULT, VAL_BITS_DEFAULT, register_map
from nxs.records.fields import mode_cells

#: A channel's node by whether a camera door serves it: its driver, its compatible and its name's prefix.
NODES = {False: ("universal", "aliensense,universal", "universal"),
         True: ("nxs-csi2", "aliensense,nxs-csi2", "nxs_csi2")}
#: The virtual channel a source states for its embedded lines where it parks them on none.
NO_STREAM = 0xFF
#: The host's facts of each sensor module, by the model its description names.
SENSORS = Path(__file__).with_name("sensors.yaml")
#: The keys an entry of the table takes, the keys its override takes, and the form of the override's digest.
SENSOR_KEYS = frozenset({"tuning", "lane_polarity"})
TUNING_KEYS = frozenset({"override_url", "sha256"})
SHA256 = re.compile(r"[0-9a-f]{64}")


def slots(package, solved) -> tuple[dict[str, str], dict[str, Any]]:
    """The values and the children's rows the overlay of the port `solved` reads takes beyond its facts."""
    del package
    facts, direct = solved.connector.boot, solved.direct
    vc0, vc1 = _channels(solved, facts)
    module = vc0 if direct else vc1
    values = {"lanes": str(solved.lanes), "port_upper": solved.port.upper(),
              "title_suffix": "-Direct" if direct else "", "direct_word": "direct-" if direct else "",
              "direct" if direct else "dual": "", "clock_hz": str(int(solved.table[0].mclk_khz) * 1000),
              "discontinuous": "yes" if solved.settled.get("clock_mode") == NxsMap.ClockMode.NON_CONTINUOUS else "no",
              **_named("module", module), **_named("vc0", vc0)}
    controls = [{"reg": str(n), "sensor": sensor.compatible,
                 **({"inck_hz": str(sensor.line_clock_hz)} if sensor.line_clock_hz is not None else {})}
                for n, sensor in enumerate(solved.pool)]
    # The tails' lines stand by the value `direct` or `dual`, so each joins its one row where it stands.
    return values, {
        "enable": [{}], "second": [{}], "channel0": [vc0], "channel1": [vc1],
        "control": lambda node: [row for row in controls if register_map(solved.pool[int(row["reg"])]) == (
            int(node["reg_bits"]), int(node["val_bits"]))],
        "ctrl": lambda row: _ctrls(solved.pool[int(row["reg"])]),
        "mode": [_mode(index, row, solved, facts) for index, row in enumerate(solved.table)]}


def _channels(solved, facts: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """The VC0 and VC1 nodes' rows: each at the address of the stream that rides it, else at the template's.
    A head's node takes the register widths of the camera that rides it, else of the pool's first."""
    riding = {stream.vc: stream for stream in solved.streams}
    pool, direct = solved.pool, solved.direct
    lead = pool[0].i2c_addr if direct and pool else facts["sensor_addr"]
    places = ((0, facts["node"], facts["csi_ch"], lead),
              (1, facts["vc1_node"], facts["vc1_csi_ch"], facts["vc1_sensor_addr"]))
    rows = [_channel(solved, riding.get(place[0]), place, direct and place[0] == 0) for place in places]
    return rows[0], rows[1]


def _channel(solved, stream, place: tuple, pinned: bool) -> dict[str, str]:
    """The row of the node at `place`, `(vc, letter, ch, template address)`, that `stream` rides, None for
    none: a camera door's for a door's stream or any stream of a port the host does not own, else a head's at
    its camera's register widths; `pinned` to the clock the camera's tables assume."""
    vc, letter, ch, template_addr = place
    passive, door = _door(solved, stream)
    row = {"vc": str(vc), "letter": letter, "ch": str(ch), "door": door,
           "addr": int(stream.addr if stream is not None else template_addr)}
    if passive:
        row.update({"passive": "", "modes": _passive_modes(solved, stream)})
    if not door:
        widths = _riding_widths(solved, stream)
        row.update({"reg_bits": str(widths[0]), "val_bits": str(widths[1]),
                    **({"controls": ""} if solved.pool else {})})
    if pinned:
        row["pinned"] = ""
    return _node(row)


def _door(solved, stream) -> tuple[bool, bool]:
    """(whether `stream`'s node is passive, whether it is a camera door's): passive on a port the host does not
    own, a door's for a stream that rides a door."""
    passive = stream is not None and not solved.owned

    return passive, passive or (stream is not None and stream.form.value == "door")


def _passive_modes(solved, stream) -> str:
    """A passive node's `aliensense,modes` cells, its head's whole mode table: per mode its width, height, bit
    depth and Bayer phase at the connection's lane rate and lanes."""
    rate, lanes = int(solved.settled.get("rate_mbps", 0)), int(solved.settled.get("lanes", 0))
    modes = mode_cells(solved.heads.get(stream.index, b""), rate, lanes, f"stream {stream.index}")

    return " ".join(" ".join(str(cell) for cell in mode) for mode in modes)


def _riding_widths(solved, stream) -> tuple[int, int]:
    """The register widths of the pool sensor of the camera `stream` carries, else of the pool's first, else
    the defaults. The universal driver reads its widths per node at probe, so each node serves one map."""
    camera = solved.placed.get(stream.index, {}).get("compatible") if stream is not None else None
    sensor = next((one for one in solved.pool if one.compatible == camera), solved.pool[0] if solved.pool else None)

    return register_map(sensor) if sensor is not None else (REG_BITS_DEFAULT, VAL_BITS_DEFAULT)


def _node(row: dict[str, Any]) -> dict[str, str]:
    """A channel's row with its node's driver, compatible, name and address in the forms the templates take."""
    driver, compatible, prefix = NODES[row.pop("door")]
    addr = row.pop("addr")
    return {**row, "driver": driver, "compatible": compatible, "sensor_model": driver,
            "node_name": f"{prefix}_{row['letter']}", "addr": f"{addr:x}", "addr2": f"{addr:02x}"}


def _named(prefix: str, node: Mapping[str, str]) -> dict[str, str]:
    """A node's driver, name and address as the values `<prefix>_driver`, `_name`, `_addr` and `_addr2`."""
    return {f"{prefix}_{key}": node[source] for key, source in
            (("driver", "driver"), ("name", "node_name"), ("addr", "addr"), ("addr2", "addr2"))}


def _ctrls(sensor) -> list[dict[str, str]]:
    """A pooled sensor's control rows: its register's address in hex, then the row's other cells."""
    return [{"ctrl_name": name, "cells": " ".join([f"0x{row[0]:x}", *(str(cell) for cell in row[1:])])}
            for name, row in sensor.controls]


def _mode(index: int, mode, solved, facts: Mapping[str, Any]) -> dict[str, str]:
    """A mode block's values: its row's, the line clock the receiver times the lanes with, the frame rates
    in the framerate factor's units, the exposure's range and the lane polarity."""
    rate, exposure, gain, ratio = mode.framerate, mode.exposure, mode.gain, mode.hdr_ratio
    pix_clk_hz, line_length = _line_clock(mode, solved)
    ceiling = mode.exposure_ceiling_us()
    embedded = solved.settled.get("embedded_vc")
    polarity = _polarity(facts.get("lane_polarity"), sensors().get(mode.model, {}).get("lane_polarity"))
    values = {
        "index": index, "pool": mode.pool, "mclk_khz": mode.mclk_khz, "width": mode.width, "height": mode.height,
        "bit_depth": mode.bit_depth, "pixel_phase": mode.pixel_phase, "line_length": line_length,
        "pix_clk_hz": pix_clk_hz, "gain_factor": gain["factor"], "gain_min": gain["min"], "gain_max": gain["max"],
        "gain_step": gain["step"], "gain_default": gain["default"], "hdr_min": ratio["min"], "hdr_max": ratio["max"],
        "fps_factor": rate["factor"], "fps_min": _fps(rate["min_fps"], rate["factor"]),
        "fps_max": _fps(mode.max_fps, rate["factor"]), "fps_step": rate["step"],
        "fps_default": _fps(mode.default_fps if mode.default_fps is not None else mode.max_fps, rate["factor"]),
        "exposure_factor": exposure["factor"], "exposure_min": mode.min_exp_us, "exposure_max": ceiling,
        "exposure_step": exposure["step"],
        # The kernel refuses a control range whose default lies outside it, and takes the first row's at probe.
        "exposure_default": min(max(int(exposure["default_us"]), int(mode.min_exp_us)), ceiling),
        # The channel carries the lines the sensor emits unless the connection parks them on another one.
        "embedded_height": mode.embedded_lines if embedded in (None, NO_STREAM) else 0,
        **({"polarity": polarity} if polarity is not None else {})}
    return {key: str(int(value) if isinstance(value, float) else value) for key, value in values.items()}


def _line_clock(mode, solved) -> tuple[int, int]:
    """The pixel clock and line length a mode's node carries. The receiver derives its lane rate back from the
    clock, so the clock is the CSI stream's at the rate the connection settled, and at the mode's own where it
    settled none. The line is the sensor's, counted in that clock, and never shorter than the picture, which NVIDIA's
    capture stack asks for: the lanes carry one pixel a period, so a slower link stretches the line."""
    csi_hz = mode.csi_pix_clk_hz(solved.lanes, solved.settled.get("rate_mbps"))
    if csi_hz is None:
        return mode.pix_clk_hz, mode.line_length

    return csi_hz, max(int(mode.width), int(round(mode.line_length * csi_hz / mode.pix_clk_hz)))


def _polarity(connector: Optional[int], module: Optional[int]) -> Optional[int]:
    """A mode's lane polarity: the connector's over the module's. A connector that inverts no lane writes 0
    where the module states one, and no property where it states none."""
    if connector is None:
        return module
    if connector:
        return int(connector)

    return 0 if module is not None else None


def _fps(value: float, factor: int) -> str:
    return str(int(round(float(value) * int(factor))))


def sensors(path: Path = SENSORS) -> Mapping[str, Mapping[str, Any]]:
    """The host's facts of each sensor module in the table at `path`, by model, each entry held to its keys.
    RuntimeError naming the file and the model for a table that does not read and an entry it cannot carry."""
    try:
        raw = load_yaml(path.read_text()) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise RuntimeError(f"{path}: {exc}") from None
    if not isinstance(raw, dict):
        raise RuntimeError(f"{path}: not a mapping of camera models")
    for model, entry in raw.items():
        _held(f"{path}: {model}", str(model), entry)

    return raw


def _held(where: str, model: str, entry: Any) -> None:
    """Refuse an entry of the sensor table the table cannot carry, at `where`."""
    if "," in model:
        raise RuntimeError(f"{where}: names a vendor; the table keys the model a camera's description names, "
                           f"{model.split(',', 1)[1]}")
    if not isinstance(entry, dict):
        raise RuntimeError(f"{where}: not a mapping")
    if set(entry) - SENSOR_KEYS:
        raise RuntimeError(f"{where}: unknown keys {sorted(set(entry) - SENSOR_KEYS)}")
    _tuning_held(where, entry.get("tuning"))
    _polarity_held(where, entry.get("lane_polarity"))


def _tuning_held(where: str, override: Any) -> None:
    """Refuse a tuning override that is not an `override_url` and a sha256 of 64 hex digits, at `where`."""
    if override is not None and (not isinstance(override, dict) or set(override) != TUNING_KEYS
                                 or not SHA256.fullmatch(str(override["sha256"]))):
        raise RuntimeError(f"{where}: tuning takes override_url and a sha256 of 64 hex digits")


def _polarity_held(where: str, polarity: Any) -> None:
    """Refuse a lane polarity that is no whole number, at `where`."""
    if polarity is not None and (isinstance(polarity, bool) or not isinstance(polarity, int)):
        raise RuntimeError(f"{where}: lane_polarity {polarity!r} is no whole number")
