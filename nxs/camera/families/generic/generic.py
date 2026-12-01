# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The table-only family: what a part gets when no law family fits it.
Modes are fixed at their declared rate, every control is a direct register
write clamped by the `controls:` table, and nothing is derived: no frame
law, no exposure arithmetic, no trigger. `sync_capability` is always
free-run. The `standby` control is the stream gate: it states its two
values, and the family starts and stops the stream with it."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from nxs.camera import (SEN, ApplyLaw, Facts, FamilyRecords, LawFamily, MipiContract, RegSpec, camera_options,
                        control_register, decode_presence, encode_presence, expect, record_register, to_int, w)
from nxs.finding import InfeasibleConfig

#: The families whose public modules this law family imports, which no description of its own names
#: (`scripts/check-node-imports.py`).
FAMILIES = ("nxs.camera",)
#: The controls the apply writes; a table without all three derives no
#: apply law.
APPLY_CONTROLS = ("exposure", "frame_length", "gain")

#: Controls the kernel scales rather than writes verbatim: gain is register
#: steps per dB (form 1), given by a control's `num`/`den`.
SCALED_CONTROLS = ("gain",)
#: The control that gates the stream (the kernel vocabulary's `standby`
#: row): its `standby` and `streaming` values are the register's two states.
STREAM_GATE = "standby"

#: The facts key of each timing slot of a MODES row: a mode's fixed rate.
MODE_TIMING = (None,) * 9 + ("fps",)
#: The facts' `limits` the LAWS payload carries, `(key, bit, format)`: the
#: slowest rate.
LAW_FIELDS = (("min_fps", 6, "q"),)


class Generic:
    """One facts file's table-only surface; `surface()` names what it offers."""

    def __init__(self, facts: Facts) -> None:
        self._d = facts

    def facts(self) -> Facts:
        return self._d

    def default_mode(self) -> str:
        """The default operating mode the facts declare."""
        return str(self._d.raw("default_mode"))

    def _controls(self) -> Dict[str, Dict[str, Any]]:
        return {str(k): v for k, v in (self._d.raw("controls") or {}).items()}

    def _declared_fps(self, mode: str) -> float:
        fps = (self._d.modes[mode].get("timing") or {}).get("fps")
        if fps is None:
            raise InfeasibleConfig(
                f"{self._d.compatible} declares no fps for {mode} "
                "(timing.fps): a table-only part runs its modes at a fixed rate")
        return float(fps)

    def export_mipi_contract(self, mode: str, fps: Optional[float] = None) -> MipiContract:
        """The MIPI contract of a mode, at its declared rate unless `fps` is given."""
        return self._d.mipi_contract(mode, self._declared_fps(mode) if fps is None else fps)

    def fps_ceiling(self, mode: str) -> float:
        """A fixed mode's only rate."""
        return self._declared_fps(mode)

    def fps_floor(self) -> float:
        return float(self._d.limits.get("min_fps", 1))

    def line_time_ns(self, mode: str) -> int:
        """One line of `mode` in ns: its capture row's `line_length` pixel clocks
        at `capture.pix_clk_hz` (`_line_times_ns`). A mode whose capture row
        states no line, or a table with no pixel clock, states no line: refused."""
        line_ns = int(self._line_times_ns()[self._d.program_modes().index(mode)])
        if not line_ns:
            raise InfeasibleConfig(
                f"{self._d.compatible} {mode} states no line_length in its capture row "
                "at capture.pix_clk_hz: the periods are counted in its lines")
        return line_ns

    def frame_length_floor(self, mode: str) -> int:
        """The shortest frame of `mode` in lines: the frame-length control's floor
        where the table declares one, else the lines of its one rate's frame."""
        frame = self._controls().get("frame_length")
        if frame is not None:
            return to_int(frame["min"])
        return round(1e9 / (self._declared_fps(mode) * self.line_time_ns(mode)))

    def sync_capability(self) -> Tuple[bool, str]:
        """A table-only part free-runs under a port trigger."""
        sync = self._d.raw("sync") or {}
        return False, str(sync.get("text", "no trigger input declared"))

    def _alive_reg(self) -> Optional[int]:
        prog = self._d.raw("program") or {}
        if prog.get("alive_reg"):
            return self._d.reg(str(prog["alive_reg"]))
        meta = self._d.raw("meta") or {}
        if meta.get("device_id_reg") is not None:
            return to_int(meta["device_id_reg"])
        return None

    def expect_alive(self, timeout_ms: int = 1500,
                     soft: bool = False) -> List[Dict[str, Any]]:
        """Poll the sensor answering on its alive register."""
        return [expect(SEN, self._alive_reg(), 0x00, mask=0x00,
                       timeout_ms=timeout_ms, poll_ms=20,
                       comment="sensor answers", soft=soft)]

    def law_readback(self, readings: Dict[str, int]) -> Dict[str, str]:
        return {}

    def _write(self, name: str, value: int, comment: str) -> List[Dict[str, Any]]:
        spec = self._d.registers[name]
        addr = to_int(spec["addr"])
        width = int(spec.get("width", 1))
        chunks = [(value >> (8 * i)) & 0xFF for i in range(width)]
        if str(spec.get("order", "le")) == "be":
            chunks.reverse()
        return [w(SEN, addr + i, byte, comment=comment if i == 0 else None)
                for i, byte in enumerate(chunks)]

    def _stream_gate(self) -> Optional[Dict[str, Any]]:
        """The `standby` control, the stream gate (the schema requires its
        two values). A value outside the control's range, or wider than its
        register, is refused: a write masks to the register's width, and a
        gate that lands on the wrong value leaves the part where it was."""
        control = self._controls().get(STREAM_GATE)
        if control is None or "standby" not in control or "streaming" not in control:
            return None
        spec = self._d.registers[str(control["reg"])]
        top = (1 << (8 * int(spec.get("width", 1)))) - 1
        low, high = max(to_int(control["min"]), 0), min(to_int(control["max"]), top)
        for state in ("standby", "streaming"):
            value = to_int(control[state])
            if not low <= value <= high:
                raise InfeasibleConfig(
                    f"{self._d.compatible}: the stream gate's {state} value {value} is "
                    f"outside {control['reg']}'s {low}..{high}")
        if to_int(control["standby"]) == to_int(control["streaming"]):
            raise InfeasibleConfig(
                f"{self._d.compatible}: the stream gate's standby and streaming values "
                f"are both {to_int(control['standby'])}, so it gates nothing")
        return control

    def start(self) -> List[Dict[str, Any]]:
        """The stream gate's streaming value."""
        return self._gate_write("streaming", "stream on")

    def stop(self) -> List[Dict[str, Any]]:
        """The stream gate's standby value."""
        return self._gate_write("standby", "stream off")

    def _gate_write(self, state: str, comment: str) -> List[Dict[str, Any]]:
        """The stream gate's register written to its `state` value."""
        gate = self._stream_gate()
        return self._write(str(gate["reg"]), to_int(gate[state]), comment=comment)

    def _line_times_ns(self) -> Tuple[int, ...]:
        """One line period per pod mode, from the capture row of the
        mode's geometry: `line_length` pixel clocks at `pix_clk_hz`. A
        mode without such a row gets 0, which the camera map record
        refuses."""
        cap = self._d.raw("capture") or {}
        pix_clk_hz = to_int(cap.get("pix_clk_hz", 0))
        rows = {(to_int(r["width"]), to_int(r["height"]), to_int(r["bit_depth"])): r
                for r in cap.get("table") or []}
        times = []
        for name in self._d.program_modes():
            geo = self._d.modes[name]["geometry"]
            row = rows.get((to_int(geo["width"]), to_int(geo["height"]), to_int(geo["bit_depth"])), {})
            length = row.get("line_length")
            times.append(round(to_int(length) * 1e9 / pix_clk_hz) if length and pix_clk_hz else 0)
        return tuple(times)

    def apply_law(self) -> ApplyLaw:
        """The constants of the personality's `apply` action for a
        table-only part: the exposure, frame-length and gain controls
        written as the table clamps them, the gain scaled by its num/den
        over the capture stack's factor, under the group-hold control when
        the table declares one. The exposure register counts whatever the
        datasheet says it counts, so the frame itself is the exposure's
        ceiling. The line times are the capture rows' (`_line_times_ns`)."""
        controls = self._controls()
        regs = self._d.registers
        exposure, frame, gain = (controls[name] for name in APPLY_CONTROLS)
        cap_gain = (self._d.raw("capture") or {}).get("gain") or {}
        num, den = to_int(gain.get("num", 1)), to_int(gain.get("den", 1))
        # The staged gain is in the capture stack's unit, `factor` per dB, and
        # `num/den` is register steps per dB: reg = value x num / (den x factor).
        factor = to_int(cap_gain.get("factor", 1))
        reg_max = to_int(gain["max"])
        hold = controls.get("group_hold")
        return ApplyLaw(
            hold=RegSpec.of(regs, str(hold["reg"])) if hold else None,
            frame_length=RegSpec.of(regs, str(frame["reg"])),
            shutter=RegSpec.of(regs, str(exposure["reg"])),
            gain=RegSpec.of(regs, str(gain["reg"])),
            frame_length_min=to_int(frame["min"]), frame_length_max=to_int(frame["max"]),
            frame_length_floors=(to_int(frame["min"]),), line_times_ns=self._line_times_ns(),
            exposure_min=to_int(exposure["min"]), exposure_margin=0, shs_floor=0,
            shutter_inverted=False,
            gain_num=num, gain_den=den * factor, gain_reg_max=reg_max,
            gain_min=max(0, to_int(cap_gain.get("min", 0))),
            gain_max=(to_int(cap_gain["max"]) if "max" in cap_gain
                      else reg_max * den * factor // num),
            gain_step=max(1, to_int(cap_gain.get("step", 1))),
            gain_factor=factor,
            stream_gate=self._stream_gate() is not None)

    def options(self, view) -> Dict[str, Any]:
        """What the family narrows on its camera's rows: the rate row takes
        the one rate the declared mode's table sets (`camera_options`)."""
        return camera_options(view, self._d, lambda mode: (self.fps_ceiling(mode),) * 2)

    def surface(self) -> Dict[str, Callable[..., Any]]:
        names = ["facts", "default_mode", "export_mipi_contract",
                 "fps_ceiling", "fps_floor", "line_time_ns", "frame_length_floor",
                 "sync_capability", "law_readback", "options"]
        if self._alive_reg() is not None:
            names.append("expect_alive")
        gate = self._stream_gate()
        if gate is not None:
            names += ["start", "stop"]
        if set(APPLY_CONTROLS) <= set(self._controls()):
            names.append("apply_law")
        return {n: getattr(self, n) for n in names}

    def control_rows(self) -> List[Tuple[str, str, int, Tuple[int, ...]]]:
        """One kernel row per declared control: gain scaled by its
        `num`/`den` (register steps per dB) up to `max`, the stream gate
        with its standby and streaming values, the rest verbatim."""
        rows: List[Tuple[str, str, int, Tuple[int, ...]]] = []
        gate = self._stream_gate()
        for name, control in self._controls().items():
            kernel = name.replace("_", "-")
            if gate is not None and name == STREAM_GATE:
                rows.append((kernel, str(gate["reg"]), 0,
                             (to_int(gate["standby"]), to_int(gate["streaming"]))))
            elif name in SCALED_CONTROLS:
                rows.append((kernel, str(control["reg"]), 1,
                             (to_int(control.get("num", 1)),
                              to_int(control.get("den", 1)),
                              to_int(control["max"]))))
            else:
                rows.append((kernel, str(control["reg"]), 0, ()))
        return rows


def bind(facts: Facts) -> Generic:
    """The family bound to a chip's facts."""
    return Generic(facts)


def _encode_laws(cam) -> bytes:
    """The LAWS payload: the slowest rate where the limits state one."""
    return encode_presence(LAW_FIELDS, cam.limits, f"{cam.name} limits")


def _decode_laws(payload: bytes):
    """The limits the LAWS payload carries; a table-only part states no
    mode's own waits."""
    return decode_presence(LAW_FIELDS, payload, "LAWS"), []


def _decode_facts(doc: Dict[str, Any], rows) -> None:
    """The `controls:` table the control rows give back, each row's register
    under its control's name: gain with its dB law, the stream gate with
    its two values, the rest clamped to the register's full range."""
    controls: Dict[str, Any] = {}
    for name, addr, width, order, _form, params in rows:
        reg = control_register(name)
        doc["registers"][reg] = record_register(addr, width, order)
        key = name.replace("-", "_")
        if name == "gain":
            controls[key] = {"reg": reg, "min": 0, "max": params[2],
                             "num": params[0], "den": params[1]}
        elif name == STREAM_GATE:
            controls[key] = {"reg": reg, "min": min(params[:2]), "max": max(params[:2]),
                             "standby": params[0], "streaming": params[1]}
        else:
            controls[key] = {"reg": reg, "min": 0, "max": (1 << (8 * width)) - 1}
    if controls:
        doc["controls"] = controls


#: The family's part of the cam trailer: its id, a mode's fixed rate, its
#: slowest rate and the `controls:` table its rows give back.
RECORDS = FamilyRecords(name="generic", laws_id=LawFamily.GENERIC, encode_laws=_encode_laws,
                        decode_laws=_decode_laws, decode_facts=_decode_facts, mode_timing=MODE_TIMING)


def records() -> FamilyRecords:
    """The family's part of the cam trailer (`RECORDS`)."""
    return RECORDS
