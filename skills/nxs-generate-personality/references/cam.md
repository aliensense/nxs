# Cam personality reference

The camera half of the `nxs-generate-personality` skill: a CSI-2 image sensor on a camera NXS Pod or on the host's camera connector. Read `SKILL.md` first. Its rules hold here, and its steps run the checks and print the card this file defines.

A cam personality is two files and their tables: `<name>.yaml`, its facts file, the digitized datasheet, and `<name>.py`, the behaviour the NXS Pod in front of the sensor runs once, under the host's bus token, to program the sensor; the register tables the behaviour loads sit beside them. The tool compiles the personality into a cam image. The laws (frame rate, exposure, gain, the camera map's rows, a bare head's control table) are the law families beside the cam personalities (`<family>/<family>.py`, loaded by `nxs.camera.laws`), parameterized by the YAML. The class carries writes, sleeps and polls only.

**Never invent a register value.** Every row of every table comes from the vendor's setting file, in its order, sleeps included. Without one, stop and print the card with `tables    MISSING — provide the vendor setting file`.

## The references

In the Cam Personality Reference, §3 is the facts file, §3.1 what makes a sensor a full citizen, §4 the behaviour class and the law families, §7 the validation gates. The DSL verbs a camera class uses are §4.14 of the Click Personality Reference. The compiler is a black box: `nxs personality check … -o` is the feedback loop.

## The part, the inputs, the family

From `$ARGUMENTS`: the part number and the board it sits on. Two inputs:

1. **The datasheet.** The I²C address; the register address and value widths; the identity register and its value, or without one a register that answers as soon as the core is out of reset; the stream gate; the readout modes with geometry, bit depth, lane count, link rate and top frame rate, and for a `sony_imx` part each mode's row of the register lists (the recommended frame length, the line length, the rate at them, the section); the Bayer origin; the input clock; the timing, shutter and gain registers with their units and ranges; whether the clock lane is gated between bursts; whether the part takes an external trigger. For a part that takes a fast trigger, its timing chart: the data output delay's fixed time, whole lines and wait registers, the wait registers that extend the pulse's exposure, and the edge the chart counts from. Per mode, the wait registers its register list states where they differ from the sensor-wide set.
2. **The vendor setting file.** The register sequence that programs each mode: the vendor driver's mode tables, an application note's setting list, or a capture of a working chain.

A published kernel driver stands in for both inputs when the part has no datasheet in hand: its register defines and their comments carry the addresses, widths, units and ranges, its mode tables are the setting file, and the host's devicetree binding for the sensor carries the lane count, link rate, pixel clock, line length and frame length per mode. Take the facts only from what the source states; a value the source leaves out is `limits_source: driver` with the judgement call in a YAML comment, and a register the source never names does not exist. `meta.provenance` names each file with its repository, tag and licence.

`meta.chip` names the law family:

| Family | When | The family serves |
|---|---|---|
| `generic` | any part whose runtime controls are direct register writes | the controls named in `controls:` clamped to their ranges, the stream gate from the `standby` control, the capture facts; no timing law, so a mode runs at the one rate its table sets |
| `sony_imx` | the registers carry the `sony_imx` vocabulary: `STANDBY`, `XMSTA`, `HMAX`, `VMAX`, a shutter counted from the frame end (`SHS` or `SHR0`), `GAIN`, `REGHOLD`, and for a trigger `TRIGMODE` with `VINT_EN` | the timing law `INCK / (HMAX × VMAX)`, exposure and gain conversions, the standby-wrapped timing program, the trigger conversions, live rate, exposure and gain parameters |
| `native` | a head that programs its own sensor and serves the camera map itself, an NXS Camera without an NXS Pod | no register and no program: `chip: native`, `i2c_addr: 0`, `registers: {}`; the facts carry the map's physical limits under `limits` (`exposure_min_us`, `exposure_margin_us`, `frame_period_max_us`, the gain range in millidecibels, the optional black level, flips and temperature, `stream_gate`) with a `limits_source` per limit, each mode's `timing` (`fps`, `line_time_ns`, `frame_period_min_us`) and a `trigger` block whose `freerun` row names the device's free-run value; the class is `NATIVE = True` with no `probe` or `configure`, and the image is its records. The head serves the camera map alone, its compiled trailer as its description. The host never uploads its personality and names the head by that description, and `nxs personality records <dir> --rom c` prints the ROM the head embeds |

Pick `sony_imx` only when every register of the vocabulary exists on the part under that meaning. A near miss is `generic`. Pick `native` only for a head with no register the host or an NXS Pod writes.

## The files

```
./<name>/<name>.yaml           the facts file
./<name>/<name>.py             the behaviour
./<name>/<name>_init.yaml      the table every mode shares
./<name>/<name>_<mode>.yaml    one table per offered mode
./<name>/<name>_final.yaml     the rows every mode ends on, when the setting file has them
```

`<name>` is lower-case letters, digits and underscores: the part number without its vendor prefix. Every fence below is a fictional part; no value in them is a real device's.

### The facts file, table-only family

```yaml
# cam1.yaml
default_mode: mode_full

meta:
  compatible: acme,cam1
  role: SEN
  chip: generic
  i2c_addr: 0x36
  reg_bits: 16
  val_bits: 8
  device_id_reg: 0x0000
  device_id: 0xC1
  device_id_width: 1
  provenance: ACME CAM1 datasheet r1.2; setting file cam1_settings_v3.txt

registers:
  ID:       {addr: 0x0000, width: 1}
  RUN:      {addr: 0x0100, width: 1}
  GAIN:     {addr: 0x0204, width: 1}
  BLKLEVEL: {addr: 0x0208, width: 2, order: be}

modes:
  mode_full:
    geometry: {width: 1920, height: 1080, bit_depth: 10, lanes: 2, rate_mbps: 800}
    timing: {fps: 30}
    mipi: {data_type: RAW10, embedded_lines: 0}
    table: cam1_mode_full.yaml
  mode_bin:
    geometry: {width: 960, height: 540, bit_depth: 10, lanes: 2, rate_mbps: 800}
    timing: {fps: 60}
    mipi: {data_type: RAW10, embedded_lines: 0}
    table: cam1_mode_bin.yaml

controls:
  standby: {reg: RUN, min: 0, max: 1, standby: 0, streaming: 1}
  gain: {reg: GAIN, min: 0, max: 240, num: 10, den: 3}
  black_level: {reg: BLKLEVEL, min: 0, max: 1023}

sync: {takes_trigger: false, text: "no external trigger input"}

capture:
  mclk_khz: 24000
  pix_clk_hz: 160000000
  clock_noncontinuous: true
  gain: {factor: 10, min: 0, max: 720, step: 1, default: 0}
  hdr_ratio: {min: 1, max: 1}
  exposure: {factor: 1000000, max_us: 33000, step: 1, default_us: 10000}
  framerate: {factor: 1000000, min_fps: 30, step: 1}
  table:
    - {width: 1920, height: 1080, bit_depth: 10, pixel_phase: rggb, line_length: 2400, max_fps: 30, min_exp_us: 15}
    - {width: 960, height: 540, bit_depth: 10, pixel_phase: rggb, line_length: 1200, max_fps: 60, min_exp_us: 8}

status:
  - {name: streaming, reg: RUN, decode: {0x00: standby, 0x01: streaming}, desc: "RUN"}

runtime_forbidden: []
```

- `meta.compatible` is `vendor,part` as a kernel binding would name it, and the socket key a declaration names.
- `modes` lists the modes the setting file programs, in the order the `mode` parameter counts them; `default_mode` is one of them.
- `mipi.embedded_lines` counts the embedded-data lines the sensor emits with each frame, the count the datasheet states, carried on every capture row as `embedded_lines`. The overlay declares them on a connector port and none behind the NXS Hub, which parks that line on another channel; the capture stack faults every frame that carries a line it did not expect.
- `hdr_ratio` is `{min: 1, max: 1}` for a part without an HDR mode.
- `timing.fps` is the rate the mode's table sets. The capture row of the same geometry states `line_length` in clocks of `pix_clk_hz` and `max_fps` equal to it, so `pix_clk_hz / (line_length × max_fps)` is the frame in lines, at or above the height.
- `controls.standby` is the stream gate with its two values. The tables stop short of the setting file's stream start, and the class writes no gate itself: the program's start and park write it from these values.
- Every other control is a register the host writes as it is, clamped to `min..max`; `gain` also states its register steps per dB as `num/den`. A part whose gain law is not linear in dB declares no `gain` control: the capture stack drives exposure alone.
- `capture.gain`, `exposure` and `framerate` are the kernel's ranges: `factor` is the unit denominator (gain in `1/factor` dB, exposure and rate in `1/factor` of their unit), `default` the value a capture opens with.
- `clock_noncontinuous: true` when the datasheet says the clock lane is gated between bursts.
- A personality names no host fact: the host package holds the capture stack's tuning and the connector's lane polarity.
- `provenance` names the documents. `status` probes are what `nxs describe <port>` prints for the chip.
- `meta.chromacity` is the part the facts describe, `color` or `mono`, colour when absent. One personality serves both parts where their register lists agree.
- `signature` lists the datasheet reset values a `signature` probe asserts, each an `addr` and a `value` with its page in a comment. Take registers the part answers in standby and no table writes to another value, so a configured head answers them too. A part with an identity register, or with no readable default, carries none.
- A part whose register names the colour or the monochrome part carries the part probe, a top-level `part:` with `reg`, an optional `mask` and `decode` from each code to `color` or `mono`. A head that answers that register only out of standby adds `wake: {reg, during, after, settle_ms}`. A part with no such register declares no `part:`.

### The facts file, `sony_imx` family

The same file with the family's facts in place of `controls:`:

```yaml
# cam2.yaml
default_mode: mode_full

meta:
  compatible: acme,cam2
  role: SEN
  chip: sony_imx
  i2c_addr: 0x34
  reg_bits: 16
  val_bits: 8
  provenance: ACME CAM2 datasheet r2.0; setting file cam2_settings_v1.txt

registers:
  STANDBY:  {addr: 0x3000, width: 1}
  REGHOLD:  {addr: 0x3001, width: 1}
  XMSTA:    {addr: 0x3002, width: 1}
  HMAX:     {addr: 0x3010, width: 2, order: le}
  VMAX:     {addr: 0x3014, width: 3, order: le}
  SHS:      {addr: 0x3020, width: 3, order: le}
  GAIN:     {addr: 0x3030, width: 2, order: le}
  TRIGMODE: {addr: 0x3040, width: 1}
  VINT_EN:  {addr: 0x3041, width: 1}
  BLKLEVEL: {addr: 0x3050, width: 2, order: le}

# The probe's signature: reset values the part answers in standby
# (datasheet r2.0 5.2, p31) that no table rewrites.
signature:
  - {addr: 0x4004, value: 0x1C}   # PLL_DIV, datasheet r2.0 9.4 p58
  - {addr: 0x4006, value: 0xB0}   # PLL_MUL, datasheet r2.0 9.4 p58

modes:
  mode_full:
    geometry: {width: 1920, height: 1080, bit_depth: 10, lanes: 4, rate_mbps: 1188}
    timing: {hmax: 600, min_frame_length: 1250}
    sony: {vmax: 1250, hmax: 600, max_fps: 96.0, section: "7.3.2"}
    mipi: {data_type: RAW10, trigger_input: XTRIG, embedded_lines: 0}
    table: cam2_mode_full.yaml
  mode_roi:
    geometry: {width: 1280, height: 720, bit_depth: 10, lanes: 4, rate_mbps: 1188}
    timing: {hmax: 600, min_frame_length: 850}
    sony: {vmax: 850, hmax: 600, max_fps: 141.2, section: "7.3.3"}
    mipi: {data_type: RAW10, trigger_input: XTRIG, embedded_lines: 0}
    table: cam2_mode_roi.yaml

limits_source:
  inck_hz: datasheet
  integration_offset_us: datasheet
  min_integration_lines: datasheet
  shs_floor: datasheet
  gain_max: datasheet
  gain_reg_per_db: datasheet

limits:
  inck_hz: 72000000
  integration_offset_us: 1.2
  min_integration_lines: 1
  shs_floor: 8
  gain_max: 300
  gain_reg_per_db: 10

trigger:
  freerun: {trigmode: 0x00, vint_en: 0x01}
  fast:    {trigmode: 0x03, vint_en: 0x00}

sync: {takes_trigger: true, text: "fast trigger on XTRIG"}

program:
  timing_start: {standby_ms: 100, release_ms: 20, start_ms: 200}
  trigger_switch: {standby_ms: 100, release_ms: 20, start_ms: 50}
  fast_trigger: {standby_ms: 100, release_ms: 20, start_ms: 200}
  stop_ms: 100
  start: {release_ms: 20, start_ms: 50}
  wake_ms: 20

capture:
  mclk_khz: 24000
  pix_clk_hz: 144000000
  gain: {factor: 10, min: 0, max: 300, step: 1, default: 0}
  hdr_ratio: {min: 1, max: 1}
  exposure: {factor: 1000000, max_us: 10000, step: 1, default_us: 2000}
  framerate: {factor: 1000000, min_fps: 5, step: 1}
  table:
    - {width: 1920, height: 1080, bit_depth: 10, pixel_phase: rggb, min_exp_us: 10}
    - {width: 1280, height: 720, bit_depth: 10, pixel_phase: rggb, min_exp_us: 10}

status:
  - {name: streaming, reg: STANDBY, decode: {0x00: streaming, 0x01: standby}, desc: "STANDBY"}
  - {name: vmax, reg: VMAX, format: int, desc: "frame length (lines)"}
  - {name: hmax, reg: HMAX, format: int, desc: "line length (clocks)"}

runtime_forbidden: []
```

- Every `limits` entry has a `limits_source`: `datasheet`, or `driver` where the vendor driver is the only public source. A number neither states stays out of the YAML; a bench measurement survives as a comment beside the fact it concerns.
- `inck_hz` is the clock `HMAX` counts, `1H = HMAX / inck_hz`, which is not always the INCK pin's frequency: the datasheet's line-period formula names it.
- A mode's `sony:` row is its line of the datasheet's register lists, copied as printed: `vmax` the recommended frame length V_TR, at which the datasheet guarantees the imaging characteristics, `hmax` the line length, `max_fps` the rate the datasheet states at them, `section` the list that states them. The family reads V_TR from the row (`sony_imx.recommended_frame_length`): the range's ceiling at the port's line, `inck_hz / (line × V_TR)`, the trigger frame under frame sync, and the rate below which `nxs describe <port>/<link>` marks the frame as longer than the datasheet's. A row without `vmax`, `hmax` or `section` is refused at load; a mode without a row takes V_TR from `timing.min_frame_length`.
- A mode's `timing.hmax` is its line in that clock's counts, the row's `hmax`, and `timing.min_frame_length` the frame the datasheet recommends for it, the row's `vmax`. The capture row states neither `line_length` nor `max_fps`: the family derives them, `line_length = hmax × pix_clk_hz / inck_hz`, so that product is a whole number for every offered mode's `hmax` and the derived line length is exact. `pix_clk_hz` is the pixel clock the vendor's capture driver states for the mode's lanes, as printed, never adjusted to fit.
- `trigger` presets carry the full register values of each conversion (`freerun`, `fast`), `mipi.trigger_input` names the pin the pulse arrives on, and `sync.takes_trigger` says the head takes the NXS Hub's pulse. The `trigger` parameter's value of a preset is its registry value, `freerun` 0, `fast` 1, `sequential` 2, whatever the declaration order; another name takes the next value in declaration order. A part without a trigger input has no `trigger:` block, no `trigger_input`, and `takes_trigger: false`. Set `trigger.timing.pulse_width_is_exposure: true` when the datasheet's fast-trigger timing makes the exposure the pulse width plus a fixed offset and ignores the shutter register; the trailer carries it, and under frame sync the host states the exposure as the pulse's low time from it. Leave it out otherwise.
- `limits.fast_trigger` is the fast-trigger timing chart, with `limits_source.fast_trigger: datasheet`. `output_delay_us` and `output_delay_lines` are the fixed part of the data output delay, `output_delay_regs` the wait registers it adds, `exposure_regs` the waits that extend the pulse's exposure. The family counts both from the pulse's end edge. The output delay law crops the triggered viewers, and the readout delay law stamps frames. A datasheet without the chart carries no block: the host crops nothing and stamps without a readout delay, and the card's `trigger` line reads `fast (no timing chart: no readout delay)`. A missing chart is never the NOT EXPRESSIBLE card.
- A mode whose register list states wait registers of its own, a 12-bit list beside a 10-bit sensor-wide set, declares them as `timing.waits`. The output delay reads them. The shutter floor and the frame-length delta read the sensor-wide `captured_waits`.
- `program` carries the settles, in ms after the write, of each standby-wrapped program; `stop_ms` is the park settle. The values come from the vendor's launch script or the datasheet's settling figures; where neither states one, use 200 after standby, 50 after release, 600 after the start. `wake_ms` is the head's wait after its reset release before its first register write, the datasheet's power-on sequence or the vendor driver's wait there, the longer: the serializer pulses the head's reset before the configure of a link's `up` and `join` and waits it out. Without one it waits 40 ms.
- `shs_floor` is the shutter's minimum over the offered modes, `integration_offset_us` the exposure offset, `gain_max` the register ceiling, `gain_reg_per_db` register steps per dB, as a number or as `[numerator, denominator]`.
- A personality names no serializer register: the NXS Hub's program writes the NXS Pod's serializer from the mode's contract.

### The tables

A table is a YAML list: `[reg, value]` (hex or decimal) or `{sleep_ms: N}`. Split the setting file: the prefix every mode shares becomes `<name>_init.yaml`, each mode's remainder its own table, and a suffix every mode ends on (the timing, gain and shutter defaults a vendor writes after each mode) becomes `<name>_final.yaml`, which `_configure` writes once after the mode select; a row of it that a mode's own settings decide stays with the mode. A value the setting file leaves to the mode but the datasheet ties to it (an A/D depth, a black level per bit depth) goes into that mode's table. Keep the vendor's order and its sleeps; consecutive registers compile into one burst on their own. Comment each table with the setting file's own section name. A value wider than `val_bits` is refused at compile: split it into bytes in the register's byte order.

```yaml
# cam1_init.yaml
# cam1_settings_v3.txt, "common init"
- [0x0110, 0x02]
- [0x0111, 0x18]
- [0x0112, 0x00]
- {sleep_ms: 2}
- [0x0120, 0x01]
```

```yaml
# cam1_mode_full.yaml
# cam1_settings_v3.txt, "1920x1080 30 fps"
- [0x0300, 0x07]
- [0x0301, 0x80]
- [0x0302, 0x04]
- [0x0303, 0x38]
- [0x0310, 0x01]
```

```yaml
# cam1_mode_bin.yaml
# cam1_settings_v3.txt, "960x540 60 fps, 2x2 binning"
- [0x0300, 0x03]
- [0x0301, 0xC0]
- [0x0302, 0x02]
- [0x0303, 0x1C]
- [0x0310, 0x03]
```

A `sony_imx` part's tables hold the part in standby (the first row) and end on the mode's line and frame length, which the timing program rewrites from the staged periods:

```yaml
# cam2_init.yaml
# cam2_settings_v1.txt, "common init"
- [0x3000, 0x01]
- [0x3100, 0x02]
- [0x3101, 0x00]
- {sleep_ms: 1}
- [0x3120, 0x0A]
```

```yaml
# cam2_mode_full.yaml
# cam2_settings_v1.txt, "1920x1080 all-pixel"
- [0x3200, 0x00]
- [0x3201, 0x00]
- [0x3010, 0x58]
- [0x3011, 0x02]
- [0x3014, 0xE2]
- [0x3015, 0x04]
- [0x3016, 0x00]
```

```yaml
# cam2_mode_roi.yaml
# cam2_settings_v1.txt, "1280x720 window"
- [0x3200, 0x01]
- [0x3201, 0x00]
- [0x3010, 0x58]
- [0x3011, 0x02]
- [0x3014, 0x52]
- [0x3015, 0x03]
- [0x3016, 0x00]
```

### The class, table-only family

```python
# cam1.py
"""ACME CAM1 cam personality: what the pod runs under the bus token."""

from pathlib import Path

import yaml

from nxs.camera import CamPersonality, I2cProfile

_FACTS = yaml.safe_load(Path(__file__).with_name("cam1.yaml").read_text())
_REG = {name: int(str(spec["addr"]), 0) for name, spec in _FACTS["registers"].items()}
_MODES = [(name, str(mode["table"])) for name, mode in _FACTS["modes"].items()
          if "table" in mode]
#: How long the head gets to answer after its reset line is released.
ALIVE_TIMEOUT_MS = 1500


class Cam1(CamPersonality):
    I2C_ADDRS = [int(str(_FACTS["meta"]["i2c_addr"]), 0)]
    I2C_PROFILE = I2cProfile(addr_bytes=2)
    # The ID register names the part (meta.device_id).
    PROBE_STRENGTH = "id"

    def probe(self):
        self.poll(_REG["ID"], 0xFF, int(str(_FACTS["meta"]["device_id"]), 0),
                  timeout_ms=ALIVE_TIMEOUT_MS, poll_ms=20)

    def configure(self, config):
        self.declare_parameter("mode", values=list(range(len(_MODES))), default=0,
                           kind="run")
        self.write_table(self.load_table("cam1_init.yaml"))
        self.select("mode", {i: (lambda t=table: self.write_table(self.load_table(t)))
                             for i, (_, table) in enumerate(_MODES)})
```

`probe()` polls the identity register with the mask and value the datasheet gives; a part without one, or one that answers a wrong identity until its software reset, polls a register that answers as soon as the core is out of reset, with mask 0 (any ACK). A probe reads and never writes: every action runs the image from its top, so a probe's write reruns on the start and the park, and the compiler refuses it. `configure()` declares `mode` over the offered modes in YAML order, writes the part's software reset register first when the datasheet has one (SMIA parts: `0x0103 = 0x01`), since on a connector the part leaves reset before its clock runs and starts undefined, then the shared table, then one block per mode. Nothing else: the class declares no `action`, so the compiler gives the program one, with the stream gate's streaming value as the start and its standby value as the park. A part whose `controls:` lack `exposure`, `frame_length` or `gain` serves no row on the NXS Pod's camera map. A table-only part that declares all three of `exposure`, `frame_length` and `gain` takes the apply the way the `sony_imx` class below does: `_APPLY = apply_law(_FACTS, "<name>")`, the `action` parameter over `sorted(ACTIONS.values())` with an arm for every value in its `select_grouped` (`lambda: self.stream_gate(False)` as the park, `lambda: self.stream_gate(True)` as the start, `lambda: None` for the timing and the trigger), the `frame_length`, `exposure` and `gain` range parameters declared from `_APPLY`, and `self.apply_block(_APPLY)` as the `apply` arm. It declares `line_time` beside them, a range in `ns` from `min(_APPLY.line_times_ns)` to `max(_APPLY.line_times_ns)` that defaults to the default mode's entry: the NXS Pod converts a commit's microseconds at the line the last run stored. A part with more than one offered mode also declares `frame_period`, a range in `ns` from `_APPLY.frame_length_min * min(_APPLY.line_times_ns)` to `4_000_000_000` that defaults to `_APPLY.frame_length_min` lines at the default mode's line, since the camera map serves the `mode` row only to a program that stages `mode` and `frame_period`. Each mode's block ends by storing what its table runs: `self.store_param(LINE_TIME_PARAM, line_ns)` with the mode's entry of `_APPLY.line_times_ns`, `self.store_param(FRAME_LENGTH_PARAM, round(1e9 / (fps * line_ns)))` with the mode's `timing.fps`, and with `frame_period` declared `self.store_param(FRAME_PERIOD_PARAM, round(1e9 / fps))`. The compiler refuses a program that stages the apply without `action` or `line_time`. `I2cProfile` frames every value the program moves: `addr_bytes` from `reg_bits`, `data_width` and `byte_order` when a value is wider than a byte. A `write` takes a value as wide as `data_width` whole, in `byte_order`, and a parameter patches one byte.

After the alive or identity poll, a `signature` probe `check()`s each `signature` row. The class declares `PROBE_STRENGTH`, what a passed probe proves of the head. It is `id` for an identity register, `signature` for the `signature` rows and `presence` for the acknowledge alone. Declare the strongest the datasheet supports. The compiler refuses a missing strength, an `id` or `signature` probe that asserts no value, and a `presence` probe that asserts one.

### The class, `sony_imx` family

```python
# cam2.py
"""ACME CAM2 cam personality: what the pod runs under the bus token."""

import math
from pathlib import Path

import yaml

from nxs.camera import (ACTION_PARAM, ACTIONS, EXPOSURE_PARAM, FRAME_LENGTH_PARAM, FRAME_PERIOD_PARAM, GAIN_PARAM,
                        LINE_TIME_PARAM, CamPersonality, I2cProfile, apply_law)

_FACTS = yaml.safe_load(Path(__file__).with_name("cam2.yaml").read_text())
_REG = {name: int(str(spec["addr"]), 0) for name, spec in _FACTS["registers"].items()}
#: The probe's signature, `(register, value)`: the datasheet defaults the facts carry.
_SIGNATURE = [(int(str(row["addr"]), 0), int(str(row["value"]), 0))
              for row in _FACTS["signature"]]
#: The apply law: what the `apply` entry writes under REGHOLD, from the
#: family's facts (SHS, VMAX, GAIN and the limits).
_APPLY = apply_law(_FACTS, "cam2")


def _readout_frame(mode):
    # The recommended frame V_TR: the datasheet row's, else the declared one.
    row = mode.get("sony") or {}
    if row.get("vmax") is not None:
        return int(row["vmax"])
    return int(mode["timing"]["min_frame_length"])


_MODES = [(name, str(mode["table"]), _readout_frame(mode))
          for name, mode in _FACTS["modes"].items() if "table" in mode]
_TRIGGER = _FACTS["trigger"]
_SETTLE = _FACTS["program"]
_INCK_HZ = int(_FACTS["limits"]["inck_hz"])
_G = math.gcd(_INCK_HZ, 1_000_000_000)
#: INCK over one gigahertz, reduced: HMAX = line_ns * _NUM / _DEN.
_NUM, _DEN = _INCK_HZ // _G, 1_000_000_000 // _G
_HMAX_MAX = (1 << (8 * int(_FACTS["registers"]["HMAX"]["width"]))) - 1
_VMAX_MAX = (1 << (8 * int(_FACTS["registers"]["VMAX"]["width"]))) - 1
_DEFAULT = _FACTS["modes"][_FACTS["default_mode"]]["timing"]
_LINE_MIN = min(int(_FACTS["modes"][n]["timing"]["hmax"]) for n, *_ in _MODES) * _DEN // _NUM
_LINE_MAX = _HMAX_MAX * _DEN // _NUM
_LINE_DEFAULT = round(int(_DEFAULT["hmax"]) * _DEN / _NUM)
_PERIOD_DEFAULT = _readout_frame(_FACTS["modes"][_FACTS["default_mode"]]) * _LINE_DEFAULT
_PERIOD_MAX = 4_000_000_000
#: How long the head gets to answer after its reset line is released.
ALIVE_TIMEOUT_MS = 1500


class Cam2(CamPersonality):
    I2C_ADDRS = [int(str(_FACTS["meta"]["i2c_addr"]), 0)]
    I2C_PROFILE = I2cProfile(addr_bytes=2)
    # No register names the part: its datasheet defaults do (cam2.yaml).
    PROBE_STRENGTH = "signature"

    def probe(self):
        # Any ACK on STANDBY: the head answers. Then the signature.
        self.poll(_REG["STANDBY"], 0x00, 0x00, timeout_ms=ALIVE_TIMEOUT_MS, poll_ms=20)
        for reg, value in _SIGNATURE:
            self.check(reg, value)

    def configure(self, config):
        self.declare_parameter("mode", values=list(range(len(_MODES))), default=0,
                           kind="run")
        self.declare_parameter("trigger", values=[0, 1], default=0, kind="run")
        self.declare_parameter(ACTION_PARAM, values=sorted(ACTIONS.values()),
                           default=ACTIONS["configure"], kind="run")
        self.declare_parameter(LINE_TIME_PARAM, values=[_LINE_MIN, _LINE_MAX],
                           default=_LINE_DEFAULT, param_type="range", unit="ns",
                           kind="apply")
        self.declare_parameter(FRAME_PERIOD_PARAM, values=[_LINE_MIN, _PERIOD_MAX],
                           default=_PERIOD_DEFAULT, param_type="range", unit="ns",
                           kind="apply")
        self.declare_parameter(FRAME_LENGTH_PARAM, values=[0, _VMAX_MAX], default=0,
                           param_type="range", unit="lines", kind="apply")
        self.declare_parameter(EXPOSURE_PARAM, values=[_APPLY.exposure_min, _VMAX_MAX],
                           default=_APPLY.exposure_min, param_type="range", unit="lines",
                           kind="apply")
        self.declare_parameter(GAIN_PARAM, values=[_APPLY.gain_min, _APPLY.gain_max],
                           default=_APPLY.gain_min, param_type="range", unit="steps",
                           kind="apply")
        configure, park, start, timing, apply, trigger = (
            ACTIONS[a] for a in ("configure", "park", "start", "timing", "apply", "trigger"))
        self.select_grouped(ACTION_PARAM, {frozenset({configure}): self._configure,
                                           frozenset({park}): self._park,
                                           frozenset({start}): self._start,
                                           frozenset({timing}): lambda: None,
                                           frozenset({apply}): lambda: self.apply_block(_APPLY),
                                           frozenset({trigger}): self._freerun_switch})
        self.select_grouped(ACTION_PARAM, {frozenset({configure, timing}): self._timing_start,
                                           frozenset({park, start, apply, trigger}): lambda: None})
        self.select_grouped(ACTION_PARAM, {
            frozenset({configure, trigger}): lambda: self.select("trigger", {0: lambda: None,
                                                                             1: self._fast_for_mode}),
            frozenset({park, start, timing, apply}): lambda: None})

    def _configure(self):
        self.write_table(self.load_table("cam2_init.yaml"))
        self.select("mode", {i: (lambda t=table: self.write_table(self.load_table(t)))
                             for i, (_, table, _) in enumerate(_MODES)})

    def _timing_start(self):
        settle = _SETTLE["timing_start"]
        line = self.param(LINE_TIME_PARAM)
        hmax = (line * _NUM + _DEN // 2) // _DEN
        # HMAX is a whole clock count: the frame follows the quantized line.
        achieved = hmax * _DEN // _NUM
        vmax = (self.param(FRAME_PERIOD_PARAM) + achieved // 2) // achieved
        self.write(_REG["STANDBY"], 0x01)
        self.sleep_ms(int(settle["standby_ms"]))
        self.write(_REG["TRIGMODE"], int(str(_TRIGGER["freerun"]["trigmode"]), 0))
        self.write(_REG["VINT_EN"], int(str(_TRIGGER["freerun"]["vint_en"]), 0))
        self.write_wide(_REG["HMAX"], hmax, 2, byte_order="little")
        self.write_wide(_REG["VMAX"], vmax, 3, byte_order="little")
        self.write(_REG["STANDBY"], 0x00)
        self.sleep_ms(int(settle["release_ms"]))
        self.write(_REG["XMSTA"], 0x00)
        self.sleep_ms(int(settle["start_ms"]))
        self.store_param(LINE_TIME_PARAM, achieved)
        self.store_param(FRAME_LENGTH_PARAM, vmax)

    def _park(self):
        self.write(_REG["STANDBY"], 0x01)
        self.sleep_ms(int(_SETTLE["stop_ms"]))

    def _start(self):
        settle = _SETTLE["start"]
        self.write(_REG["STANDBY"], 0x00)
        self.sleep_ms(int(settle["release_ms"]))
        self.write(_REG["XMSTA"], 0x00)
        self.sleep_ms(int(settle["start_ms"]))

    def _freerun_switch(self):
        # The trigger entry with trigger value 0: a running sensor back to
        # free run. Value 1 is the shared fast conversion that follows. The
        # values are the registry's: freerun 0, fast 1, sequential 2.
        self.select("trigger", {0: lambda: self._trigger("freerun", _SETTLE["trigger_switch"]),
                                1: lambda: None})

    def _fast_for_mode(self):
        self.select("mode", {i: (lambda v=frame: self._fast(v))
                             for i, (_, _, frame) in enumerate(_MODES)})

    def _fast(self, v_tr):
        # Through the free-running preset first: fast trigger entered from a
        # triggered state stalls the part. The trigger frame is the mode's
        # recommended frame V_TR (the `sony:` row's `vmax`).
        self._trigger("freerun", _SETTLE["trigger_switch"])
        self._trigger("fast", _SETTLE["fast_trigger"], vmax=v_tr)
        self.store_param(FRAME_LENGTH_PARAM, v_tr)

    def _trigger(self, preset, settle, vmax=None):
        values = _TRIGGER[preset]
        self.write(_REG["STANDBY"], 0x01)
        self.sleep_ms(int(settle["standby_ms"]))
        self.write(_REG["TRIGMODE"], int(str(values["trigmode"]), 0))
        self.write(_REG["VINT_EN"], int(str(values["vint_en"]), 0))
        if vmax is not None:
            self.write_table([(_REG["VMAX"] + i, (vmax >> (8 * i)) & 0xFF)
                              for i in range(3)])
        self.write(_REG["STANDBY"], 0x00)
        self.sleep_ms(int(settle["release_ms"]))
        self.write(_REG["XMSTA"], 0x00)
        self.sleep_ms(int(settle["start_ms"]))
```

The run parameters are the vocabulary the host stages: `action` (0 the whole program, 1 a standby, 2 a start from standby, 3 the timing program alone, 4 the apply, 5 the trigger conversion of a running sensor), `line_time` and `frame_period` in nanoseconds, `frame_length` in lines, which the timing program stores beside the achieved `line_time`, and `exposure` in lines and `gain` in the capture stack's steps, which the apply writes. The eight parameters take half of the 16 a personality declares at most. A part whose register lists differ between its colour and monochrome parts declares a ninth, `part` (`PART_PARAM` and `PARTS` from `nxs.camera`), over `sorted(PARTS.values())` with `PARTS[meta.chromacity]` as its default, and selects the differing writes on it. The NXS Pod stages the part its probe read before the configure runs, so one image serves both parts. The compiler refuses `part` beside facts without the part probe. The `apply` action is `apply_block(_APPLY)`: the staged frame length, shutter and gain under REGHOLD, each clamped to the family's law from the facts (`apply_law`). An APPLY commit on the NXS Pod's camera map runs it every frame, the NXS Pod converting the rows' microseconds and millidecibels with that law. The trigger entry converts a running sensor between the presets, normal mode first. The timing program is the family's: standby, both registers of the free-run preset, HMAX and VMAX from the staged periods, release, master start, with the `program.timing_start` settles, so a free-running head ends on the free-run preset whatever the tables left. The fast-trigger frame is the mode's own frame; the host's laws hold a synced pair to it. A part without a trigger input drops the `trigger` parameter, the third `select_grouped` and the `_fast*`, `_trigger` and `_freerun_switch` blocks, and its `trigger` entry converts nothing (`frozenset({timing, trigger}): lambda: None`). Its timing program writes no preset either: standby, HMAX, VMAX, release, master start, with no `_TRIGGER` read. A `<name>_final.yaml` is written by `_configure` once after the mode select, so the program carries it once. Register addresses, widths, presets and settles come from the YAML so a fact lives once. The class computes nothing but the timing registers: no `law_*`, `expect_*`, `derive_*` or `export_*` method, the compiler refuses them.

A part with a trigger offset in its datasheet declares `trigger_offset` (`TRIGGER_OFFSET_PARAM` from `nxs.camera`), a range in `ns` of kind `apply`. Each mode's block stores the offset at the line the timing program achieved, as `imx900.py` does. The camera map serves it as the read-only row `trigger_offset`.

**The compiler builds the camera map's rows from the law, and the class writes none.** `exposure` in `us`, `fps` in `mfps` and `gain` in `mdB` come always. `trigger` comes when the head takes a trigger and the program converts a preset, named by its presets, and `stream` when the law has a stream gate. `mode` comes when the program stages `mode` and `frame_period`, named by the offered modes, and `line_time` with it when the program stages `line_time`. `black_level` and `flips` come where the law names their register and the program stages it, `temperature` where the law reads it, and all three where a native head's limits name them. The facts' `limits.inck_hz` feeds the laws on the host and serves no row. The PRESENTATION record beside the rows says how each reads: the rate in fps, the gain in dB, the temperature in degrees. So the class's `declare_parameter` calls declare run values alone, with no `id`, `show` or `labels`. A row-only parameter belongs to an NXS Hub or a host program, never to a camera class. `nxs personality records ./<name>` prints the rows, one per line, with their ranges and defaults, and how each reads.

## The checks

```bash
nxs personality check ./<name> -o <name>.nxs
```

1. `check` judges the shape against the schema and names the file and key of anything wrong, a mode table that is missing included. It passes with `personality <name>: cam · <compatible> · <N> mode(s)`, the probe line and `ok`.
2. The compiler prints the budget: bytes per block, the dispatch overhead per `select()`, the parameters against 16, the trailer. Bytecode sits under 4096 B and the trailer under 8192 B. Over the cap: drop the least useful mode with its table and say so on the card; never trim a table.
3. Arithmetic, by hand, per mode: `lanes × rate_mbps × 10^6 ≥ width × height × bit_depth × fps × 1.15`; the datasheet's top rate is at or above the mode's; table-only, `pix_clk_hz / (line_length × max_fps) ≥ height`; `sony_imx`, `inck_hz / (hmax × vmax)` of the `sony:` row reproduces the row's `max_fps` within 1 %, `timing.hmax` equals the row's `hmax`, and `hmax × pix_clk_hz / inck_hz` is a whole number. A miss is a transcription error in the YAML, never a reason to change a table. For a chart, `output_delay_us + (output_delay_lines + Σ output_delay_regs) × 1H` reproduces the t_TGDLY figure the datasheet prints within one line.
4. Every offered mode has a table, every table row fits `reg_bits` and `val_bits`, and the identity value has `device_id_width` bytes.
5. The probe line, `probe <strength>: asserts <values>`, names every value the probe asserts, each from the datasheet. `check` refuses a `signature` whose every value another shipped personality asserts: assert another default, or declare `presence`.
6. `nxs personality records ./<name>` lists the `PARAMS` rows: `exposure`, `fps`, `gain` and the rows the part offers. A row the facts promise and the list lacks is a YAML or class error.

## The card

Print exactly this card and nothing else:

```
nxs personality: <name> — cam

  files     ./<name>/<name>.py · ./<name>/<name>.yaml
  tables    ./<name>/<name>_init.yaml · ./<name>/<name>_<mode>.yaml[ · …]
  family    <generic|sony_imx|native>
  address   0x<addr> · registers <reg_bits>-bit · values <val_bits>-bit
  probe     <id|signature|presence> · <the check's probe line after the colon>
  modes     <mode> <W>x<H> RAW<n> <lanes>-lane <fps> fps[ · …]
  trigger   freerun[ · fast | fast (no timing chart: no readout delay)]
  budget    <n> B bytecode of 4096 · trailer <n> B of 8192

  nxs personality check ./<name> -o <name>.nxs
  nxs install ./<name>
  nxs compose
  nxs describe <port>
```

`nxs install ./<name>` copies the directory into the host's store, `/opt/aliensense/personalities/<name>/`. Every camera port offers it there, behind an NXS Hub or on the connector. `<fps>` is `timing.fps` for a table-only part and the `sony:` row's `max_fps` for a `sony_imx` one, or `inck_hz / (timing.hmax × timing.min_frame_length)` for a `sony_imx` mode without a row.

The last two lines are the bench. The declaration names a camera node of the personality's type and its mode, and `nxs compose` brings it up. The bring-up counts two seconds of frames and refuses a rate the rig does not deliver, naming the rate delivered. A rate it holds prints `<port>: verified <rate> fps (A <rate>)` once, and that line proves the mode on this rig. `nxs describe <port>` reads each link's rate as the root reads it, and no record keeps the count. The YAML carries no proof.

When the part is not expressible, print the NOT EXPRESSIBLE card of `SKILL.md` instead, write no file, and end the run.
