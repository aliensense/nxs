# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Sony image-sensor family: standby-wrapped programs over STANDBY and
XMSTA, REGHOLD-wrapped live parameters, and the frame, exposure, and gain laws,
every constant read from the facts file or stated by the family's
datasheet with its section.

The frame-length law a mode is judged by is the datasheet's recommended
frame V_TR: the register list's row `sony.vmax`, else
`timing.min_frame_length`, else the rows plus the blanking delta from
`timing.delta_kind` through the wait-register formula, or from
`limits.min_frame_length_delta`. A rate is the law at the mode's own line
length: VMAX = INCK / (HMAX x fps), the same arithmetic the capture stack's
frame-rate control runs; the fastest is V_TR's, the slowest the longest
frame the register holds or the capture stack's `capture.framerate.min_fps`.
Exposure needs the shutter register, `integration_offset_us`,
`min_integration_lines`, and a floor (`shs_floor`, or the `shs_floor_regs`
waits); a fast-trigger frame's output delay needs a `fast` preset, the
`fast_trigger` chart and its waits; gain needs `gain_max`, gain in
dB `gain_reg_per_db`; the black level per bit depth is `program.blklevel`.
Programs need their sleep set under `program:`; a parameter whose facts are
absent is not offered."""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Tuple

from nxs.camera import FRAME_LAWS, SEN, ApplyLaw, Facts, MipiContract, RegSpec, camera_options, to_int, w
from nxs.finding import InfeasibleConfig

from .sony_imx_laws import FREERUN, _LawMixin, _require_positive
# The family's part of the cam trailer, and the trigger slots and VINT_EN
# bits its kernel control rows and its records share.
from .sony_imx_records import RECORDS, TRIGGER_SLOTS, VINT_BITS

#: The families whose public modules this law family imports, which no description of its own names
#: (`scripts/check-node-imports.py`).
FAMILIES = ("nxs.camera",)
#: The shutter register by shutter kind: SHS on the global-shutter parts,
#: SHR0 on the rolling-shutter ones.
SHUTTER_REGS = ("SHS", "SHR0")
#: The trigger registers a preset writes, in program order; a preset names
#: their values by the lower-case register name.
TRIGGER_REGS = ("TRIGMODE", "VINT_EN")
#: VINT_EN (the family datasheet's V-interrupt enable register): bit0
#: VINT_EN, bit1 VINT_EN_NOR (`VINT_BITS`), bits [7:2] the readout mode's field.
VINT_MODE_SHIFT = 2
#: The kernel control row of each register whose control takes fixed
#: parameters, `(control, register, form, parameters)`.
FIXED_ROWS = {
    "REGHOLD": ("group-hold", "REGHOLD", 1, (1, 0)),
    "HMAX": ("line-length", "HMAX", 0, ()),
    "STANDBY": ("standby", "STANDBY", 0, (1, 0)),
    "XMSTA": ("start", "XMSTA", 0, (0,)),
    "BLKLEVEL": ("black-level", "BLKLEVEL", 0, ()),
}


class SonyImx(_LawMixin):
    """One facts file's laws; `surface()` names what it offers."""

    def __init__(self, facts: Facts) -> None:
        self._d = facts

    # --- facts ------------------------------------------------------------
    def facts(self) -> Facts:
        return self._d

    def default_mode(self) -> str:
        """The default operating mode the facts declare."""
        return str(self._d.raw("default_mode"))

    def _timing(self, mode: str) -> Dict[str, Any]:
        return self._d.modes[mode]["timing"]

    def _inck(self) -> int:
        return int(self._d.limits["inck_hz"])

    def _program(self, key: str) -> Optional[Dict[str, Any]]:
        return (self._d.raw("program") or {}).get(key)

    def _has(self, *regs: str) -> bool:
        return all(r in self._d.registers for r in regs)

    def _shutter_reg(self) -> Optional[str]:
        return next((r for r in SHUTTER_REGS if self._has(r)), None)

    def _trigger_presets(self) -> Dict[str, Dict[str, Any]]:
        trig = self._d.raw("trigger") or {}
        return {str(k): v for k, v in trig.items()
                if isinstance(v, dict) and "trigmode" in v}

    def _sync_roles(self) -> Dict[str, int]:
        roles = (self._d.raw("sync") or {}).get("syncsel") or {}
        return {str(k): to_int(v) for k, v in roles.items()}

    def _exposure_facts(self) -> bool:
        limits = self._d.limits
        floor = ("shs_floor" in limits
                 or ("shs_floor_regs" in limits and "captured_waits" in limits))
        return (self._shutter_reg() is not None
                and "integration_offset_us" in limits
                and "min_integration_lines" in limits and floor)

    def _delta_formula_facts(self) -> bool:
        limits = self._d.limits
        return "captured_waits" in limits and "frame_length_delta_const" in limits

    def _fast_trigger(self) -> Optional[Dict[str, Any]]:
        """The fast-trigger timing chart (`limits.fast_trigger`), or None."""
        chart = self._d.limits.get("fast_trigger")
        return chart if isinstance(chart, dict) else None

    def _mode_waits(self, mode: str) -> Dict[str, int]:
        """The wait registers a mode's output delay counts: the mode's own
        (`timing.waits`), else the captured set when the mode's frame follows
        from it.

        Raises:
            InfeasibleConfig: For a mode with neither (one declared whole
                runs waits the captured set does not state).
        """
        timing = self._timing(mode)
        own = timing.get("waits")
        if isinstance(own, dict):
            return {str(k): to_int(v) for k, v in own.items()}
        if timing.get("delta_kind") is None:
            raise InfeasibleConfig(
                f"{self._d.compatible} {mode}: its frame does not follow from the "
                f"captured waits and it declares none, so the laws carry no "
                f"output delay for it")
        return {str(k): to_int(v)
                for k, v in self._d.limits["captured_waits"].items()}

    def _chart_waits(self, mode: str, regs: List[str]) -> int:
        """The sum, in lines, of the chart's named waits at a mode."""
        waits = self._mode_waits(mode)
        missing = [reg for reg in regs if reg not in waits]
        if missing:
            raise InfeasibleConfig(
                f"{self._d.compatible} {mode}: its waits state no {missing}, "
                f"which the fast-trigger chart counts")
        return sum(waits[reg] for reg in regs)

    def _output_delay_facts(self) -> bool:
        chart = self._fast_trigger()
        waits = self._d.limits.get("captured_waits") or {}
        return (chart is not None and "fast" in self._trigger_presets()
                and all(reg in waits for reg in chart["output_delay_regs"])
                and all(reg in waits for reg in chart.get("exposure_regs", ())))

    def _gain_db_law(self) -> Optional[Tuple[int, int]]:
        """Register steps per dB as (numerator, denominator)."""
        law = self._d.limits.get("gain_reg_per_db")
        if law is None:
            return None
        if isinstance(law, (list, tuple)):
            return int(law[0]), int(law[1])
        return int(law), 1

    # --- register writes --------------------------------------------------
    def _write(self, name: str, value: int, comment: Optional[str] = None,
               sleep_ms: int = 0) -> List[Dict[str, Any]]:
        """One write per byte of a register, in address order by its declared
        width and byte order; the settle rides the last byte."""
        spec = self._d.registers[name]
        addr = to_int(spec["addr"])
        width = int(spec.get("width", 1))
        value = int(value)
        if not 0 <= value < (1 << (8 * width)):
            raise InfeasibleConfig(
                f"{name} {value} does not fit its {width}-byte register")
        chunks = [(value >> (8 * i)) & 0xFF for i in range(width)]
        if str(spec.get("order", "le")) == "be":
            chunks.reverse()
        steps = []
        for i, byte in enumerate(chunks):
            steps.append(w(SEN, addr + i, byte,
                           sleep_ms=sleep_ms if i == width - 1 else 0,
                           comment=comment if i == 0 else None))
        return steps

    def _hold(self, steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """A live change under REGHOLD: the bytes land in one frame."""
        return (self._write("REGHOLD", 1, comment="REGHOLD") + steps
                + self._write("REGHOLD", 0))

    def _trigger_writes(self, trigger: str,
                        mode: Optional[str] = None) -> List[Dict[str, Any]]:
        """TRIGMODE and VINT_EN for a preset. A mode that declares
        `timing.vint_mode` (the readout mode's VINT_EN[7:2] field from its
        register list) gets the preset's two interrupt bits under it; a
        mode without one takes the preset value whole."""
        presets = self._trigger_presets()
        if trigger not in presets:
            raise InfeasibleConfig(
                f"{self._d.compatible} has no {trigger!r} trigger mode",
                alternatives=[f"trigger {p}" for p in presets])
        preset = presets[trigger]
        steps: List[Dict[str, Any]] = []
        for reg in TRIGGER_REGS:
            steps += self._write(reg, self._trigger_value(reg, preset, mode),
                                 comment=f"{reg} {trigger}")
        return steps

    def _trigger_value(self, reg: str, preset: Dict[str, Any],
                       mode: Optional[str]) -> int:
        value = to_int(preset[reg.lower()])
        if reg != "VINT_EN":
            return value
        field = self._timing(mode or self.default_mode()).get("vint_mode")
        if field is None:
            return value
        return (int(field) << VINT_MODE_SHIFT) | (value & VINT_BITS)

    # --- laws -------------------------------------------------------------
    def export_mipi_contract(self, mode: str,
                             fps: Optional[float] = None) -> MipiContract:
        """The MIPI contract of a mode; `fps` defaults to the mode's own
        ceiling (the datasheet frame at its line length)."""
        m = self._d.modes[mode]
        geo = m["geometry"]
        if fps is None:
            fps = self.fps_ceiling(mode)
        return MipiContract(
            lanes=int(geo["lanes"]),
            rate_mbps=int(geo["rate_mbps"]),
            data_type=str(m["mipi"]["data_type"]),
            bit_depth=int(geo["bit_depth"]),
            width=int(geo["width"]),
            height=int(geo["height"]),
            fps=float(fps),
            trigger_input=m["mipi"].get("trigger_input"),
            embedded_lines=int(m["mipi"].get("embedded_lines", 0)),
        )

    def vmax_capacity(self) -> int:
        """The longest frame the register holds: `limits.vmax_max` where
        the datasheet bounds it, else the register's width."""
        declared = self._d.limits.get("vmax_max")
        if declared is not None:
            return to_int(declared)
        width = int(self._d.registers["VMAX"].get("width", 1))
        return (1 << (8 * width)) - 1

    def fps_ceiling(self, mode: str) -> float:
        """The highest free-run rate: the timing law at the mode's
        recommended frame V_TR and its line, INCK / (HMAX x V_TR)."""
        hmax = int(self._timing(mode)["hmax"])
        return self._inck() / (hmax * self.recommended_frame_length(mode))

    def fps_floor(self, mode: Optional[str] = None) -> float:
        """The lowest free-run rate: the timing law at the longest frame
        the register holds, raised to the capture stack's minimum rate
        (`capture.framerate.min_fps`, the vendor driver's)."""
        mode = mode or self.default_mode()
        hmax = int(self._timing(mode)["hmax"])
        floor = self._inck() / (hmax * self.vmax_capacity())
        framerate = (self._d.raw("capture") or {}).get("framerate") or {}
        if framerate.get("min_fps") is not None:
            floor = max(floor, float(framerate["min_fps"]))
        return floor

    def vmax_for_fps(self, fps: float, hmax: int) -> int:
        """VMAX for a frame rate at a line length."""
        _require_positive("fps", fps)
        return round(self._inck() / (hmax * fps))

    def line_time_us(self, hmax: int) -> float:
        """One line period in microseconds at the given HMAX."""
        return hmax * 1e6 / self._inck()

    # --- the frame laws other blocks read (`nxs.camera.laws.FRAME_LAWS`) ------
    def line_length(self, mode: str) -> Optional[int]:
        """The line `mode` runs at this view, HMAX in cycles of
        `line_clock_hz`; None for a mode whose timing states none, and for
        a mode the facts do not declare."""
        hmax = ((self._d.modes.get(mode) or {}).get("timing") or {}).get("hmax")
        return int(hmax) if hmax is not None else None

    def line_clock_hz(self) -> int:
        """The clock a line length counts, INCK (`limits.inck_hz`)."""
        return self._inck()

    def line_time_ns(self, mode: str) -> int:
        """One line of `mode` at this view, in nanoseconds."""
        return round(self.line_time_us(int(self._timing(mode)["hmax"])) * 1000)

    def frame_length(self, fps: float, mode: str) -> int:
        """The frame length a free-run rate takes at `mode`'s line: VMAX
        (`vmax_for_fps`)."""
        return self.vmax_for_fps(fps, int(self._timing(mode)["hmax"]))

    def rate(self, frame_length: int, mode: str) -> float:
        """The free-run rate a frame length runs at `mode`'s line,
        INCK / (HMAX x VMAX)."""
        return self._inck() / (int(self._timing(mode)["hmax"]) * int(frame_length))

    def frame_length_floor(self, mode: str) -> int:
        """The shortest frame `mode` runs, its recommended frame V_TR
        (`recommended_frame_length`)."""
        return self.recommended_frame_length(mode)

    def check_frame_length(self, frame_length: int, mode: str) -> None:
        """The frame-length law on a frame length of `mode`
        (`validate_vmax`).

        Raises:
            InfeasibleConfig: If the frame is outside the law.
        """
        self.validate_vmax(int(frame_length), mode)

    def frame_length_delta_formula(self, kind: str) -> int:
        """Minimum blanking from the captured wait registers:
        GMRWT + 2*GMRWT2 + GMTWT + GSDLY + C(kind)."""
        waits = self._d.limits["captured_waits"]
        const = int(self._d.limits["frame_length_delta_const"][kind])
        return (int(waits["GMRWT"]) + 2 * int(waits["GMRWT2"])
                + int(waits["GMTWT"]) + int(waits["GSDLY"]) + const)

    def _color(self) -> bool:
        """Whether the part is the colour variant (`meta.chromacity`,
        colour when undeclared)."""
        return str((self._d.raw("meta") or {}).get("chromacity", "color")) == "color"

    def _frame_length_delta(self, mode: str,
                            color: Optional[bool] = None) -> Tuple[int, str]:
        """The native blanking delta of a mode and the fact it came from;
        `color` overrides the part's declared chromacity."""
        kind = self._timing(mode).get("delta_kind")
        if kind:
            return self.frame_length_delta_formula(str(kind)), f"formula[{kind}]"
        table = self._d.limits.get("min_frame_length_delta")
        if isinstance(table, dict):
            bits = int(self._d.modes[mode]["geometry"]["bit_depth"])
            if color is None:
                color = self._color()
            key = f"{'color' if color else 'mono'}{bits}"
            return int(table[key]), f"min_frame_length_delta[{key}]"
        if table is not None:
            return int(table), "min_frame_length_delta"
        raise InfeasibleConfig(
            f"{self._d.compatible} declares no frame-length law for {mode} "
            "(timing.min_frame_length, timing.delta_kind, or "
            "limits.min_frame_length_delta)")

    def _native_minimum(self, mode: str, color: Optional[bool] = None) -> int:
        timing = self._timing(mode)
        if timing.get("min_frame_length") is not None:
            return int(timing["min_frame_length"])
        height = int(self._d.modes[mode]["geometry"]["height"])
        return height + self._frame_length_delta(mode, color)[0]

    def _recommended(self, mode: str, color: Optional[bool] = None) -> Tuple[int, str]:
        """V_TR of a mode and the fact that states it: the register list's
        row with its section, else the declared frame, else the rows plus
        the blanking law (`color` picks the variant of a blanking table)."""
        row = self._d.modes[mode].get("sony") or {}
        if row.get("vmax") is not None:
            return int(row["vmax"]), f"datasheet {row['section']}"
        timing = self._timing(mode)
        if timing.get("min_frame_length") is not None:
            return int(timing["min_frame_length"]), "the declared min_frame_length"
        height = int(self._d.modes[mode]["geometry"]["height"])
        delta, law = self._frame_length_delta(mode, color)
        return height + delta, f"active {height} + {law} {delta}"

    def recommended_frame_length(self, mode: str) -> int:
        """The frame length V_TR a mode's register list notes: the
        datasheet row's (`sony.vmax`), else a declared
        `timing.min_frame_length`, else rows plus the blanking law. The
        datasheet guarantees the imaging characteristics at it."""
        return self._recommended(mode)[0]

    #: The frame length the fast-trigger program fixes for a mode is its
    #: recommended frame V_TR, which reads the whole picture: the free-run floor.
    trigger_frame_length = frame_length_floor

    def data_output_delay_lines(self, mode: str, hmax: int) -> int:
        """How many lines late a fast-trigger frame's valid pixels arrive,
        rounded up to whole lines: t_TGDLY of the chart (`limits.fast_trigger`,
        datasheet 20.7.3: a fixed time, whole lines and the output-delay
        waits) at the line `hmax`, the waits the mode's. A capture window
        of the mode's rows ends in that many lines of filler.

        Raises:
            InfeasibleConfig: For a mode whose waits the laws do not know.
        """
        chart = self._fast_trigger()
        lines = (int(chart["output_delay_lines"])
                 + self._chart_waits(mode, list(chart["output_delay_regs"])))
        return lines + math.ceil(float(chart["output_delay_us"]) / self.line_time_us(hmax))

    def trigger_output_delay_us(self, mode: str, hmax: int) -> float:
        """t_TGDLY at the line `hmax`: the chart's fixed time plus its whole
        lines and the mode's output-delay waits, counted from the pulse's
        end edge (datasheet 20.7.3)."""
        chart = self._fast_trigger()
        lines = (int(chart["output_delay_lines"])
                 + self._chart_waits(mode, list(chart["output_delay_regs"])))
        return float(chart["output_delay_us"]) + lines * self.line_time_us(hmax)

    def trigger_exposure_offset_us(self, mode: str, hmax: int) -> float:
        """What the sensor adds to the pulse's low time under fast trigger:
        the chart's exposure waits at the line `hmax` plus the integration
        offset (datasheet 20.7.3)."""
        chart = self._fast_trigger()
        lines = self._chart_waits(mode, list(chart.get("exposure_regs") or []))
        return lines * self.line_time_us(hmax) + float(self._d.limits["integration_offset_us"])

    def trigger_exposure_us(self, pulse_low_us: float, hmax: int, mode: str) -> float:
        """The exposure a fast-trigger pulse low for `pulse_low_us` gives at
        the line `hmax`: the pulse plus the sensor's offset."""
        _require_positive("pulse_low_us", pulse_low_us)
        return float(pulse_low_us) + self.trigger_exposure_offset_us(mode, hmax)

    def readout_delay_ns(self, mode: str, hmax: int) -> int:
        """From the exposure's end to the first valid line out, in
        nanoseconds: t_TGDLY less the exposure's tail, both counted from the
        pulse's end edge (datasheet 20.7.3). A frame consumer takes it off
        the sensor's start-of-frame stamp."""
        delay = (self.trigger_output_delay_us(mode, hmax)
                 - self.trigger_exposure_offset_us(mode, hmax))
        return round(delay * 1000)

    def validate_vmax(self, vmax: int, mode: str, color: Optional[bool] = None) -> None:
        """The frame-length law: no shorter than the mode's recommended
        frame V_TR (`_recommended`, whose fact the refusal names), no
        longer than the register holds.

        Raises:
            InfeasibleConfig: If VMAX is outside the law.
        """
        minimum, source = self._recommended(mode, color)
        if vmax < minimum:
            raise InfeasibleConfig(
                f"VMAX {vmax} < {minimum} (the recommended frame of {mode}, {source}): "
                "the frame comes up short below the minimum vertical blanking",
                alternatives=[f"vmax {minimum} (the recommended frame, {source})"])
        capacity = self.vmax_capacity()
        if vmax > capacity:
            raise InfeasibleConfig(
                f"VMAX {vmax} exceeds the register's {capacity}",
                alternatives=[f"vmax {capacity} (the longest frame)"])

    def shs_floor(self) -> int:
        """Minimum shutter value: the `shs_floor` constant, else the sum of
        the `shs_floor_regs` waits."""
        limits = self._d.limits
        if "shs_floor" in limits:
            return int(limits["shs_floor"])
        waits = limits["captured_waits"]
        return sum(int(waits[r]) for r in limits["shs_floor_regs"])

    def shs_for_exposure_us(self, exposure_us: float, hmax: int, vmax: int) -> int:
        """Shutter value for an integration time (free-run; the shutter is
        inert under fast trigger): lines = (us - offset) / 1H, SHS = VMAX -
        lines, floored at the wait sum and capped one line short of the frame."""
        offset = float(self._d.limits["integration_offset_us"])
        min_lines = int(self._d.limits["min_integration_lines"])
        lines = round((exposure_us - offset) / self.line_time_us(hmax))
        lines = max(min_lines, min(lines, vmax - min_lines))
        return max(self.shs_floor(), vmax - lines)

    def _apply_facts(self) -> bool:
        cap_gain = (self._d.raw("capture") or {}).get("gain") or {}
        return (self._has("REGHOLD", "VMAX", "GAIN") and self._exposure_facts()
                and self._gain_db_law() is not None and "gain_max" in self._d.limits
                and "max" in cap_gain)

    def apply_law(self) -> ApplyLaw:
        """The constants of the personality's `apply` action: VMAX, the
        shutter and GAIN under REGHOLD. The frame is bounded by the running
        mode's recommended frame and the register's capacity, the exposure
        by the integration minimum and the shutter floor, and the gain by
        the dB law over the capture stack's factor, in the capture stack's
        unit."""
        limits = self._d.limits
        cap_gain = self._d.raw("capture")["gain"]
        num, den = self._gain_db_law()
        factor = int(cap_gain.get("factor", 1))
        regs = self._d.registers
        modes = self._d.program_modes()
        floors = tuple(self.recommended_frame_length(m) for m in modes)
        # Each mode's line at its HMAX, the period `run_timing` starts it at.
        line_times = tuple(round(self.line_time_us(int(self._timing(m)["hmax"])) * 1000)
                           for m in modes)
        floor = self.shs_floor()
        min_lines = int(limits["min_integration_lines"])
        return ApplyLaw(
            hold=RegSpec.of(regs, "REGHOLD"), frame_length=RegSpec.of(regs, "VMAX"),
            shutter=RegSpec.of(regs, self._shutter_reg()), gain=RegSpec.of(regs, "GAIN"),
            frame_length_min=min(floors), frame_length_max=self.vmax_capacity(),
            frame_length_floors=floors, line_times_ns=line_times,
            exposure_min=min_lines, exposure_margin=max(min_lines, floor),
            shs_floor=floor, shutter_inverted=True,
            gain_num=num, gain_den=den * factor, gain_reg_max=self._gain_max(),
            gain_min=max(0, int(cap_gain.get("min", 0))), gain_max=int(cap_gain["max"]),
            gain_step=max(1, int(cap_gain.get("step", 1))), gain_factor=factor,
            stream_gate=self._has("STANDBY"))

    # --- readings ---------------------------------------------------------
    def law_readback(self, readings: Dict[str, int]) -> Dict[str, str]:
        """Derived parameter values from raw probe readings: fps from the timing
        registers, exposure from the shutter where the law is declared."""
        derived: Dict[str, str] = {}
        hmax, vmax = readings.get("hmax"), readings.get("vmax")
        if not (hmax and vmax):
            return derived
        inck = self._inck()
        derived["fps"] = f"{inck / (hmax * vmax):.2f}"
        shs = readings.get("shs")
        if shs is not None and "integration_offset_us" in self._d.limits:
            offset = float(self._d.limits["integration_offset_us"])
            exposure_us = max(vmax - shs, 0) * hmax / inck * 1e6 + offset
            derived["exposure"] = f"{exposure_us:.0f} us"
        return derived

    def sync_capability(self) -> Tuple[bool, str]:
        """Whether the sensor takes the NXS Hub's frame-sync pulse, and how."""
        return self._d.declared_sync("")

    def options(self, view) -> Dict[str, Any]:
        """What the family narrows on its camera's rows: the rate row spans
        the declared mode's free-run rates, from the driver's floor to the
        datasheet frame V_TR (`camera_options`)."""
        return camera_options(view, self._d,
                            lambda mode: (self.fps_floor(mode), self.fps_ceiling(mode)))

    # --- the offered surface ---------------------------------------------
    def surface(self) -> Dict[str, Callable[..., Any]]:
        """Name -> bound callable for every law, program, and parameter whose
        facts the facts file declares."""
        names = ["facts", "default_mode", "export_mipi_contract",
                 "fps_ceiling", "fps_floor", "vmax_for_fps", "vmax_capacity",
                 "validate_vmax", "recommended_frame_length",
                 "trigger_frame_length", "line_time_us",
                 "law_readback", "options", *FRAME_LAWS]
        if self._adbit_facts():
            names.append("adbit_monosel")
        if self._program("init_inck_hz") is not None:
            names.append("check_inck")
        names += self._stream_names(self._d.raw("program") or {})
        names += self._delay_names() + self._live_names()
        if self._d.raw("test_pattern"):
            names.append("law_test_pattern")
        if "takes_trigger" in (self._d.raw("sync") or {}):
            names.append("sync_capability")
        if self._apply_facts():
            names.append("apply_law")
        return {name: getattr(self, name) for name in names}

    def _stream_names(self, prog: Dict[str, Any]) -> List[str]:
        """The surface over STANDBY: the alive poll, the stop, and with XMSTA
        the programs that start the sensor."""
        if not self._has("STANDBY"):
            return []
        names = ["expect_alive"]
        if "stop_ms" in prog:
            names.append("stop")
        if self._has("XMSTA"):
            names += self._started_names(prog)
        return names

    def _started_names(self, prog: Dict[str, Any]) -> List[str]:
        """The programs that end on the master start, each where its
        program's sleeps and registers are declared."""
        names = []
        if "start" in prog:
            names.append("start")
        if "restart" in prog:
            names.append("restart_stream")
        if "timing_start" in prog and self._has("HMAX", "VMAX"):
            names.append("law_timing_start")
        names += self._trigger_names(prog)
        if self._sync_roles() and "sync_switch" in prog and self._has("SYNCSEL"):
            names.append("law_sync")
        return names

    def _trigger_names(self, prog: Dict[str, Any]) -> List[str]:
        """The trigger programs: a switch between presets, and the fast
        trigger where a `fast` preset and its program are declared."""
        presets = self._trigger_presets()
        if not (presets and self._has(*TRIGGER_REGS)):
            return []
        names = []
        if "trigger_switch" in prog:
            names.append("law_trigger")
        if "fast" in presets and "fast_trigger" in prog and self._has("VMAX"):
            names.append("law_fast_trigger")
        return names

    def _delay_names(self) -> List[str]:
        """The blanking formula and the fast-trigger delay laws."""
        names = []
        if self._delta_formula_facts():
            names.append("frame_length_delta_formula")
        if self._output_delay_facts():
            names += ["data_output_delay_lines", "trigger_output_delay_us"]
            if "integration_offset_us" in self._d.limits:
                names += ["trigger_exposure_offset_us", "trigger_exposure_us",
                          "readout_delay_ns"]
        return names

    def _live_names(self) -> List[str]:
        """The live parameters under REGHOLD: the rate, the exposure and the gain."""
        if not self._has("REGHOLD"):
            return []
        names = []
        if self._has("VMAX"):
            names.append("law_fps")
        if self._exposure_facts():
            names += ["shs_floor", "shs_for_exposure_us", "law_exposure"]
        if self._has("GAIN") and "gain_max" in self._d.limits:
            names.append("law_gain")
            if self._gain_db_law() is not None:
                names += ["law_gain_db", "gain_db_max"]
        return names

    # --- the kernel control table ----------------------------------------
    def control_rows(self) -> List[Tuple[str, str, int, Tuple[int, ...]]]:
        """(control, register, form, parameters) for every control the
        facts file has the facts for; the host's contract generator reads
        them."""
        rows = self._fixed_rows("REGHOLD") + self._gain_rows() + self._exposure_rows()
        rows += self._frame_rows() + self._fixed_rows("HMAX", "STANDBY", "XMSTA")
        rows += self._trigger_rows() + self._sync_rows() + self._test_pattern_rows()
        return rows + self._fixed_rows("BLKLEVEL")

    def _fixed_rows(self, *regs: str) -> List[Tuple[str, str, int, Tuple[int, ...]]]:
        """The rows of the registers `regs` the facts declare, each a
        control of fixed parameters (`FIXED_ROWS`)."""
        return [FIXED_ROWS[reg] for reg in regs if self._has(reg)]

    def _gain_rows(self) -> List[Tuple[str, str, int, Tuple[int, ...]]]:
        """The gain row, the register law in dB over the capture table's gain factor."""
        law = self._gain_db_law()
        if law is None or "gain_max" not in self._d.limits or not self._has("GAIN"):
            return []
        # The capture stack hands the kernel dB x the capture table's gain
        # factor (`use_decibel_gain`), so the register law divides it out:
        # reg = value x (steps per dB) / factor. Without the factor a 13.9
        # dB request landed as 139 dB, clamped to the register's 48 dB,
        # and auto-exposure hunted between the clamp and the floor.
        factor = int(((self._d.raw("capture") or {}).get("gain") or {}).get("factor", 1))
        return [("gain", "GAIN", 1, (law[0], law[1] * factor, self._gain_max()))]

    def _exposure_rows(self) -> List[Tuple[str, str, int, Tuple[int, ...]]]:
        """The exposure row: the integration offset, the shutter floor and the minimum lines."""
        if not self._exposure_facts():
            return []
        limits = self._d.limits
        offset_ns = round(float(limits["integration_offset_us"]) * 1000)
        return [("exposure", self._shutter_reg(), 1,
                 (offset_ns, self.shs_floor(), int(limits["min_integration_lines"])))]

    def _frame_rows(self) -> List[Tuple[str, str, int, Tuple[int, ...]]]:
        """The frame-length row: the default mode's blanking past its active lines."""
        if not self._has("VMAX"):
            return []
        mode = self.default_mode()
        height = int(self._d.modes[mode]["geometry"]["height"])
        return [("frame-length", "VMAX", 1, (self._native_minimum(mode) - height,))]

    def _trigger_rows(self) -> List[Tuple[str, str, int, Tuple[int, ...]]]:
        """TRIGMODE and VINT_EN over the trigger slots. The kernel writes
        whole registers: VINT_EN carries the default mode's field over each
        preset's interrupt bits."""
        presets = self._trigger_presets()
        if not (all(slot in presets for slot in TRIGGER_SLOTS) and self._has(*TRIGGER_REGS)):
            return []
        return [(control, reg, 0, tuple(self._trigger_value(reg, presets[slot], None) for slot in TRIGGER_SLOTS))
                for control, reg in (("trigger", "TRIGMODE"), ("vint-en", "VINT_EN"))]

    def _sync_rows(self) -> List[Tuple[str, str, int, Tuple[int, ...]]]:
        """The SYNCSEL row, where the sync facts name both roles."""
        roles = self._sync_roles()
        if not ({"master", "slave"} <= set(roles) and self._has("SYNCSEL")):
            return []
        return [("sync-sel", "SYNCSEL", 0, (roles["master"], roles["slave"]))]

    def _test_pattern_rows(self) -> List[Tuple[str, str, int, Tuple[int, ...]]]:
        """The test-pattern row, where one register enables the pattern."""
        tp = self._d.raw("test_pattern")
        if not (tp and len(tp.get("enable") or {}) == 1):
            return []
        (reg, on), = tp["enable"].items()
        off = tp["disable"][reg]
        return [("test-pattern", str(reg), 0, (to_int(off), to_int(on), self._d.reg(str(tp["select"]))))]


def bind(facts: Facts) -> SonyImx:
    """The family bound to a chip's facts."""
    return SonyImx(facts)


def records():
    """The family's part of the cam trailer (`FamilyRecords`)."""
    return RECORDS
