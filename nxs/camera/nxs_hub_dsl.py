"""NXS Hub personalities: the program of a device on the host's own bus, run by the host executor one entry at a time."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple, Union
from nxs.store import load_yaml

from nxs._generated_constants import NxsMap
from nxs.opcodes import Op
from nxs.camera.dsl import CamPersonality
from nxs.personality.dsl.compiled import ExecutionModel
from nxs.personality.dsl.errors import CompileError
from nxs.personality.dsl.fields import Port, Show
from nxs.personality.dsl.loop import _ASTCompiler
from nxs.version import RELEASE

WAIT_CMD = "CMD_WAIT_MILLIS"

#: The most reads a gate's wait takes after one alternative of a ladder.
LADDER_TRIES_MAX = 255
#: The manifest of an NXS Hub pack, beside its chips' folders.
PACK_MANIFEST = "nxs-hub.yaml"


class _Manifest(NamedTuple):
    """What an NXS Hub's manifest names a program by: its product, for the deserializers its
    `hooks_for` names."""

    product: str = ""
    hooks_for: Tuple[str, ...] = ()


def pack_manifest(path: Path) -> _Manifest:
    """The product and the deserializers the NXS Hub pack's manifest at `path` names. CompileError where its
    `nxs` key names no release, or another release than this tool's: a pack is built for one release."""
    raw = load_yaml(path.read_text()) or {}
    stated = raw.get("nxs")
    if stated is None:
        raise CompileError(f"{path}: states no nxs release")
    if str(stated) != RELEASE:
        raise CompileError(f"{path}: is built for nxs {stated}; this nxs is {RELEASE}")

    return _Manifest(str(raw.get("product") or ""), tuple(str(c) for c in raw.get("hooks_for") or ()))


#: Engine steps, the dicts `emit_steps` transcribes.
Steps = Sequence[Dict[str, Any]]
#: A branch of an entry: engine steps, or a callable that emits its own verbs.
Block = Union[Steps, Callable[[], None]]


def _int(value: Any) -> int:
    return int(str(value), 0)


def _reg16(step: Dict[str, Any]) -> int:
    reg = _int(step["reg"])
    offset = step.get("offset")
    return (reg << 8) | _int(offset) if offset is not None else reg


def _wait_ms(step: Dict[str, Any]) -> int:
    if "ms" in step:
        return _int(step["ms"])
    args = step.get("args") or [1, 0]
    return _int(args[-1])


def _is_expect(step: Dict[str, Any]) -> bool:
    return "expect" in step or "poll" in step


def _int_in(value: Any, low: int, high: float) -> bool:
    """Whether `value` is an integer, never a bool, from `low` to `high`."""
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _gates(steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The hard polled expects of a retry block's steps, in order."""
    return [s for s in steps if _is_expect(s) and not s.get("soft") and int(s.get("timeout_ms") or 0)]


def _steps(verb: str, name: str, steps: Any) -> List[Dict[str, Any]]:
    """`steps` as a list of engine steps; anything else is a CompileError
    naming the verb's argument."""
    if not isinstance(steps, (list, tuple)) or not all(isinstance(s, dict) for s in steps):
        raise CompileError(
            f"{verb}: {name} takes a list of engine steps, the dicts emit_steps transcribes")
    return list(steps)


def _leaves(step: Dict[str, Any], plain: bool, dev: Optional[str], held: str) -> bool:
    """Whether a step leaves the companion `held`'s bracket: anything but a
    write to it or a wait."""
    return not (plain and dev == held) and step.get("cmd") != WAIT_CMD


def _rungs(alternatives: Any, gate: Any) -> List[List[Dict[str, Any]]]:
    """A ladder's alternatives as lists of engine steps; a CompileError for
    an empty ladder or a gate that is no `(reg, mask, value)` condition."""
    if not isinstance(alternatives, (list, tuple)) or not alternatives:
        raise CompileError("ladder: alternatives is a non-empty list of step lists")
    rungs = [_steps("ladder", f"alternative {i}", alt) for i, alt in enumerate(alternatives)]
    if not isinstance(gate, (list, tuple)) or len(gate) != 3:
        raise CompileError(f"ladder: gate is a (reg, mask, value) condition, got {gate!r}")

    return rungs


def _block(prog: "NxsHubDevice", verb: str, name: str, block: Any) -> Optional[Callable[[], None]]:
    """`block` as something `prog` emits: a callable as it is, engine steps
    as their emission, nothing (an empty list) as None."""
    if callable(block):
        return block
    steps = _steps(verb, name, block)
    return None if not steps else lambda: prog.emit_steps(steps)


class NxsHubDevice(CamPersonality):
    """Base class for an NXS Hub personality: a deserializer, or a serializer
    reached through its window. The program has the camera shape (a probe,
    a configure of `select()` blocks, no measure loop) and compiles to a
    HUB-kind image the host executor runs against the device's own bus
    address, with the run's parameters staged; a pod refuses the kind.

    An NXS Hub program is run once per entry: `configure()` dispatches on a
    `entry` parameter, and each entry's block dispatches on the run's other
    parameters (the link, the lane count, the data type). The host schedules the
    port's graph and stages one entry after another. A device fact a
    entry needs arrives as a parameter. An entry branches on a read of the
    NXS Hub's own registers alone (`when`, `ladder`): a read through the
    serializer that the far end refuses faults the run, and the VM has no
    branch on a refusal. `store_reg` hands a field the entry read to the
    schedule in the run's parameters, `store_fields` several fields packed in
    one.

    `emit_steps` transcribes an NXS Hub's engine steps (the `w`, `raw`,
    `expect`, `wait_ms` and `retry` dicts its law modules and blobs build)
    into the program, so an entry is authored from the same rows the host
    engine replays: `DEVICE_ALIAS` names the alias that is this device,
    `COMPANION_ALIASES` maps every other alias a step may name to a
    declared companion.

    `ENTRIES` maps each entry's name to the value of the `entry` parameter that
    selects it. A program that offers ports, the node a graph image
    composes against, carries them as its ENTRIES record, so a graph's
    schedules name entries the program runs and its report names a failed
    entry. A device the NXS Hub reaches through its window offers no port, and
    its entries stay its own."""

    EXECUTION_MODEL = ExecutionModel.SCHEDULE
    #: An NXS Hub program declares its device's ports; a device the NXS Hub reaches
    #: through its window, a serializer, is no node of the graph and offers none.
    PORTS: Tuple[Port, ...] = ()
    #: Each entry's name, 15 characters at most, to the value of `entry` that selects it.
    ENTRIES: Dict[str, int] = {}
    #: The block's output values as its status program writes them, each
    #: `(name, parameter, bit, width)`: a program that offers ports carries
    #: them as its VALUES record, and the executor reads them by name.
    VALUES: Tuple[Tuple[str, str, int, int], ...] = ()
    #: A link's worst-case settle is seconds long and the host image has
    #: the whole program budget: the sleep unrolls past the pod's cap.
    SLEEP_MAX_UNROLLED_MS = 10_000
    #: The engine alias of this device (`ADR_DESERIALIZER`, `ADR_SERIALIZER`).
    DEVICE_ALIAS = ""
    #: Engine alias -> companion name in `I2C_COMPANIONS`.
    COMPANION_ALIASES: Dict[str, str] = {}

    def declare_parameter(self, name: str, values: list, default: Any,
                          param_type: str = "enum", unit: str = "", kind: str = "run",
                          id: int = NxsMap.ParamId.CUSTOM, show: Optional[Show] = None,
                          labels: Optional[Sequence[str]] = None, public: bool = False,
                          read: bool = True):
        """An NXS Hub program's parameter: a run parameter its schedules
        stage, which stays out of the image's PARAMS record unless `public`
        makes it a parameter the graph sets by name; `read=False` declares one no
        entry reads (`ClickPersonality.declare_parameter`). A public one is a
        row of the program's own, never a camera map's custom row
        (`CamPersonality.declare_parameter`)."""
        super(CamPersonality, self).declare_parameter(name, values, default, param_type=param_type, unit=unit,
                                                      kind=kind, id=id, show=show, labels=labels, public=public,
                                                      read=read)

    def _identity_names(self) -> Tuple[str, str]:
        """`(compatible, product)` of an NXS Hub program: its device's compatible,
        the facts beside its module, and the product the pack's `nxs-hub.yaml`
        beside the chip's folder names for the deserializers its `hooks_for`
        names. A program with no facts beside it is named by its class."""
        facts = self._pair_facts()
        compatible = facts.compatible if facts is not None else type(self).__name__
        manifest = self._pack_manifest()
        product = manifest.product if compatible in manifest.hooks_for else ""

        return compatible, product

    def _pack_manifest(self) -> _Manifest:
        """The product and the deserializers of the pack's manifest beside the
        chip's folder (`<pack>/nxs-hub.yaml`), none for a module outside a pack."""
        path = self._facts_path()
        manifest = path.parent.parent / PACK_MANIFEST if path is not None else None
        if manifest is None or not manifest.is_file():
            return _Manifest()

        return pack_manifest(manifest)

    def emit_steps(self, steps: List[Dict[str, Any]]) -> None:
        """Emit engine steps in order: a write as `write` (a byte list as a
        burst) followed by its settle, a raw write as `write_raw` to its
        companion, an expect as `poll` (or `check` when it has no window),
        a wait as `sleep_ms`, a read as a read into scratch, a retry block
        as `retry` around its writes with its last hard expect as the
        condition. A run of writes to one companion, waits among them,
        rides one `I2C_TARGET` bracket. A step naming a device this program
        does not declare is a CompileError."""
        held: Optional[str] = None
        for step in steps:
            held = self._emit_held(step, held)
        if held is not None:
            self._emitter.emit(Op.I2C_TARGET, 0)

    def _emit_held(self, step: Dict[str, Any], held: Optional[str]) -> Optional[str]:
        """Emit one of `emit_steps`'s steps with the companion `held` in its
        open bracket, and return the companion held after it: a step that
        leaves the companion closes the bracket, a write to another opens its
        own."""
        em = self._emitter
        plain = "device" in step
        dev = self._dev(step["device"]) if plain else None
        if held is not None and _leaves(step, plain, dev, held):
            em.emit(Op.I2C_TARGET, 0)
            held = None
        if plain and dev is not None and held is None:
            em.emit(Op.I2C_TARGET, self._companion_addr(dev))
            held = dev
        if plain and held is not None:
            self._emit_write(step, bracketed=True)
        else:
            self._emit_step(step)

        return held

    def steps_of(self, cfg, name: str) -> List[Dict[str, Any]]:
        """The steps of sequence `name` of a composed plan. A best-effort
        sequence is a CompileError: the host engine ends one whose device
        does not answer with a note, and the image has no note, since a
        refused transaction faults the run."""
        if cfg.is_best_effort(name):
            raise CompileError(
                f"{type(self).__name__}: sequence {name!r} is best effort, and an NXS Hub image "
                f"cannot note a device that does not answer; a refused transaction faults "
                f"the run")
        return cfg.steps_of(name)

    def select_bit(self, param_name: str, bit: int, on: Callable[[], None],
                   off: Optional[Callable[[], None]] = None) -> None:
        """Dispatch on one bit of a declared parameter: `up` emits once for
        the declared values with the bit set, `down` (nothing by default)
        once for the rest. The shape of a per-link fact packed into one
        param."""
        values = [int(v) for v in self._dispatch_values("select_bit", param_name)]
        groups = {frozenset(v for v in values if v & bit): on,
                  frozenset(v for v in values if not v & bit): off or (lambda: None)}
        self.select_grouped(param_name, {g: b for g, b in groups.items() if g})

    def write_raw(self, dev: str, data: bytes) -> None:
        """Write `data` to the declared companion `dev` as one transaction
        with no register framing: `MEMCPY_IMM` stages the bytes in the
        sample buffer and `BUS_WRITE_RAW` sends them, inside the
        companion's `I2C_TARGET` bracket. The shape of a part whose
        register address is one byte under the NXS Hub's two-byte profile, the
        carrier's port expander: the first byte is its register. The raw
        write takes no retry ladder, so a refusal faults the run at once."""
        if self._trace_phase != "configure":
            raise CompileError("write_raw() belongs in configure()")
        if not isinstance(data, (bytes, bytearray)):
            raise CompileError(f"write_raw: data is bytes, got {type(data).__name__}")
        if not 1 <= len(data) <= _ASTCompiler.VM_SAMPLE_BUF_SIZE:
            raise CompileError(
                f"write_raw: {len(data)} B; a raw write stages 1 to "
                f"{_ASTCompiler.VM_SAMPLE_BUF_SIZE} B in the sample buffer")
        addr = self._companion_addr(dev)
        em = self._emitter
        em.emit(Op.I2C_TARGET, addr)
        em.emit(Op.MEMCPY_IMM, 0, len(data), *data)
        em.emit(Op.BUS_WRITE_RAW, 0, len(data))
        em.emit(Op.I2C_TARGET, 0)

    def when(self, reg: int, mask: int, value: int, then: Block = (),
             else_: Block = ()) -> None:
        """Read the NXS Hub's own register `reg` once and run `then` when
        `(read & mask) == value`, `else_` otherwise (`else` is a Python
        keyword). Each is a list of engine steps, as `emit_steps` takes
        them, or a callable that emits its own verbs. Compiles to
        `REG_READ`, `AND` and `CMP_EQ`, then a jump past the branch that
        does not run."""
        if self._trace_phase != "configure":
            raise CompileError("when() belongs in configure()")
        self._condition("when", reg, mask, value)
        then = _block(self, "when", "then", then)
        else_ = _block(self, "when", "else_", else_)
        if then is None and else_ is None:
            raise CompileError(f"when(0x{reg:X}): neither then nor else_ holds a step")
        em = self._emitter
        uid = self._fresh_label("when")
        other, end = f"{uid}_else", f"{uid}_end"
        with self._regs.scope():
            got = self._regs.get(f"__when_{uid}")
            self._emit_test(reg, mask, value, got)
            if then is None:
                em.emit_jmp(Op.JNZ, end, got)
            else:
                em.emit_jmp(Op.JZ, other if else_ is not None else end, got)
        if then is not None:
            then()
            if else_ is not None:
                em.emit_jmp(Op.JMP, end)
                em.label(other)
        if else_ is not None:
            else_()
        em.label(end)

    def modify(self, reg: int, clear_bits: int = 0, set_bits: int = 0, dev=None) -> None:
        """Read the byte at `reg`, clear `clear_bits`, then set `set_bits`
        and write it back: one field of a register changed, the others left
        as they read (a field takes its whole mask as `clear_bits` and its
        value as `set_bits`). `dev` names a declared companion. Compiles to
        `REG_READ`, `AND`, `OR`, a `STORE_U8` into the sample buffer and a
        `REG_WRITE_BURST` of that byte, since a plain write carries an
        immediate value alone."""
        if self._trace_phase != "configure":
            raise CompileError("modify() belongs in configure()")
        self._emitter.check_reg(reg)
        self._register_value("modify", "clear_bits", clear_bits)
        self._register_value("modify", "set_bits", set_bits)
        if not clear_bits and not set_bits:
            raise CompileError(f"modify(0x{reg:X}): neither clear_bits nor set_bits names a bit")
        addr = self._companion_addr(dev) if dev is not None else None
        em = self._emitter
        with self._regs.scope():
            got = self._regs.get("__modify")
            if addr is not None:
                em.emit(Op.I2C_TARGET, addr)
            em.emit_reg(Op.REG_READ, reg, got)
            if clear_bits:
                em.emit_cmp(Op.AND, got, (~clear_bits) & 0xFF, got)
            if set_bits:
                em.emit_cmp(Op.OR, got, set_bits, got)
            em.emit(Op.STORE_U8, 0, got)
            em.emit_reg(Op.REG_WRITE_BURST, reg, 0, 1)
            if addr is not None:
                em.emit(Op.I2C_TARGET, 0)

    def ladder(self, alternatives: Sequence[Steps], gate: Tuple[int, int, int],
               tries: int, delay_ms: int) -> None:
        """Run the alternatives' steps one after another until the gate
        holds. After each alternative the program reads the NXS Hub's own
        register of `gate`, a `(reg, mask, value)` condition, up to
        `tries` times with `delay_ms` before each read, and leaves the
        ladder at the first read whose masked value equals `value`. When
        no alternative passes, the ladder ends without a fault: the entry
        hands the gate to the schedule with `store_reg`, or faults the run with
        `check`. Every read follows a `SLEEP_MS`, which resets the VM's
        runaway count, so a gate of any length runs."""
        if self._trace_phase != "configure":
            raise CompileError("ladder() belongs in configure()")
        rungs = _rungs(alternatives, gate)
        reg, mask, value = gate
        self._condition("ladder", reg, mask, value)
        if not _int_in(tries, 1, LADDER_TRIES_MAX):
            raise CompileError(f"ladder: tries must be 1..{LADDER_TRIES_MAX}, got {tries!r}")
        if not _int_in(delay_ms, 1, math.inf):
            raise CompileError(
                f"ladder: delay_ms must be 1 or more, got {delay_ms!r}; every read of the "
                f"gate follows a sleep")
        em = self._emitter
        uid = self._fresh_label("ladder")
        done = f"{uid}_done"
        for i, steps in enumerate(rungs):
            self.emit_steps(steps)
            with self._regs.scope():
                left = self._regs.get(f"__ladder_left_{uid}") if tries > 1 else None
                got = self._regs.get(f"__ladder_got_{uid}")
                read = f"{uid}_read{i}"
                if left is not None:
                    em.emit_u32(Op.LOAD_IMM, left, tries)
                    em.label(read)
                self.sleep_ms(delay_ms)
                self._emit_test(reg, mask, value, got)
                em.emit_jmp(Op.JNZ, done, got)
                if left is not None:
                    em.emit_cmp(Op.SUB, left, 1, left)
                    em.emit_jmp(Op.JNZ, read, left)
        em.label(done)

    def store_fields(self, param: str, fields: Sequence[Tuple[int, int, int]], keep: int = 0) -> None:
        """Read each `(reg, mask, at)` field of the NXS Hub's own registers and
        record the fields packed as run parameter `param`: a field's masked
        bits move down to start at bit `at`, no two fields share a bit, and
        the packed value is their sum, plus the bits `keep` masks of the
        parameter's value as staged, which no field touches. How an entry
        hands several status bits to the schedule in one parameter, beside
        counts the parameter carries on. Compiles to `REG_READ`, `AND` and a
        shift per field, `ADD_REG` from the second field on, `PARAM_LOAD`,
        `AND` and `ADD_REG` for the kept bits, then one `PARAM_STORE`. The
        parameter's declared values cover every packed value."""
        if self._trace_phase != "configure":
            raise CompileError("store_fields() belongs in configure()")
        if not isinstance(fields, (list, tuple)) or not fields:
            raise CompileError("store_fields: fields is a non-empty list of (reg, mask, at) fields")
        if not _int_in(keep, 0, 0xFFFFFFFF):
            raise CompileError(f"store_fields: keep is a 32-bit mask, got {keep!r}")
        placed, taken = self._placed_fields(fields)
        if taken & keep:
            raise CompileError(f"store_fields({param!r}): keep 0x{keep:X} covers a bit a field lands on")
        taken |= keep
        p, index = self._run_param(param, "store_fields")
        covered, declared = self._covers(p, taken)
        if not covered:
            raise CompileError(
                f"store_fields({param!r}): the fields pack to 0..{taken}, and the parameter "
                f"declares {declared}")
        self._emit_fields(placed, keep, index)

    def _placed_fields(self, fields: Sequence[Any]) -> Tuple[List[Tuple[int, int, int, int]], int]:
        """`store_fields`'s fields as `(reg, mask, low, at)`, `low` the
        mask's first bit, and the packed bits they take; a CompileError for
        a field that is no `(reg, mask, at)`, keeps no bit, runs past bit 31
        or lands on another's bit."""
        taken, placed = 0, []
        for field in fields:
            if not isinstance(field, (list, tuple)) or len(field) != 3:
                raise CompileError(f"store_fields: a field is (reg, mask, at), got {field!r}")
            reg, mask, at = field
            self._emitter.check_reg(reg)
            self._register_value("store_fields", "mask", mask)
            if mask == 0:
                raise CompileError(f"store_fields(0x{reg:X}): mask 0 keeps no bit")
            if not _int_in(at, 0, 31):
                raise CompileError(f"store_fields(0x{reg:X}): at must be 0..31, got {at!r}")
            low = (mask & -mask).bit_length() - 1
            bits = (mask >> low) << at
            if bits >> 32:
                raise CompileError(f"store_fields(0x{reg:X}): the field at bit {at} runs past bit 31")
            if bits & taken:
                raise CompileError(
                    f"store_fields(0x{reg:X}): the field at bit {at} lands on a bit another "
                    f"field holds")
            taken |= bits
            placed.append((reg, mask, low, at))

        return placed, taken

    def _emit_fields(self, placed: List[Tuple[int, int, int, int]], keep: int, index: int) -> None:
        """Each placed field read, masked and shifted to its bit, summed with
        the staged value's `keep` bits, then stored to the parameter at `index`."""
        em = self._emitter
        with self._regs.scope():
            acc = self._regs.get("__fields_acc")
            got = self._regs.get("__fields_got")
            for i, (reg, mask, low, at) in enumerate(placed):
                dst = got if i else acc
                em.emit_reg(Op.REG_READ, reg, dst)
                em.emit_cmp(Op.AND, dst, mask, dst)
                if low > at:
                    em.emit(Op.SHR, dst, low - at, dst)
                elif at > low:
                    em.emit(Op.SHL, dst, at - low, dst)
                if i:
                    em.emit(Op.ADD_REG, acc, got, acc)
            if keep:
                em.emit(Op.PARAM_LOAD, got, index)
                em.emit_cmp(Op.AND, got, keep, got)
                em.emit(Op.ADD_REG, acc, got, acc)
            em.emit(Op.PARAM_STORE, index, acc)

    def _covers(self, p, top: int) -> Tuple[bool, Any]:
        """Whether the parameter `p` declares every value from 0 to `top`,
        and its declared values as a refusal names them."""
        if p.param_type == "range":
            lo, hi = self._param_bounds(p)
            return lo == 0 and hi >= top, f"{lo}..{hi}"
        values = {int(v) for v in p.values}

        return top < len(values) and set(range(top + 1)) <= values, sorted(values)

    def store_reg(self, reg: int, mask: int, shift: int, param: str) -> None:
        """Read the NXS Hub's own register `reg` and record `(read & mask) >>
        shift` as run parameter `param`, which the run's report returns:
        how an entry hands a lock bit or a status to the schedule. Compiles to
        `REG_READ`, `AND`, `SHR` and `PARAM_STORE`. The parameter's
        declared values cover every value the field takes, 0 to
        `mask >> shift`."""
        if self._trace_phase != "configure":
            raise CompileError("store_reg() belongs in configure()")
        self._emitter.check_reg(reg)
        self._register_value("store_reg", "mask", mask)
        bits = 8 * self._i2c_profile().data_width
        if not _int_in(shift, 0, bits - 1):
            raise CompileError(f"store_reg: shift must be 0..{bits - 1}, got {shift!r}")
        top = mask >> shift
        if top == 0:
            raise CompileError(
                f"store_reg(0x{reg:X}): mask 0x{mask:X} shifted by {shift} keeps no bit, so "
                f"{param!r} would always read 0")
        p, index = self._run_param(param, "store_reg")
        covered, declared = self._covers(p, top)
        if not covered:
            raise CompileError(
                f"store_reg({param!r}): the field reads 0..{top}, and the parameter declares "
                f"{declared}")
        em = self._emitter
        with self._regs.scope():
            got = self._regs.get("__store_reg")
            em.emit_reg(Op.REG_READ, reg, got)
            em.emit_cmp(Op.AND, got, mask, got)
            if shift:
                em.emit(Op.SHR, got, shift, got)
            em.emit(Op.PARAM_STORE, index, got)

    def _register_value(self, verb: str, name: str, operand: Any) -> None:
        """Refuse an operand past the register value the profile declares."""
        bits = 8 * self._i2c_profile().data_width
        if not _int_in(operand, 0, (1 << bits) - 1):
            raise CompileError(
                f"{verb}: {name} {operand!r} does not fit the {bits}-bit register value "
                f"the profile declares")

    def _condition(self, verb: str, reg: int, mask: int, value: int) -> None:
        """Refuse a condition a read cannot meet as written: a register past
        the profile's address width, a mask or value past its value width,
        or a value with a bit outside the mask."""
        self._emitter.check_reg(reg)
        self._register_value(verb, "mask", mask)
        self._register_value(verb, "value", value)
        if value & ~mask:
            raise CompileError(
                f"{verb}(0x{reg:X}): value 0x{value:X} has bits outside mask 0x{mask:X}, so "
                f"the masked read never equals it")

    def _emit_test(self, reg: int, mask: int, value: int, got: int) -> None:
        """r[got] = 1 when the NXS Hub's register `reg` reads `value` under
        `mask`, else 0."""
        em = self._emitter
        em.emit_reg(Op.REG_READ, reg, got)
        em.emit_cmp(Op.AND, got, mask, got)
        em.emit_cmp(Op.CMP_EQ, got, value, got)

    def _dev(self, alias: str) -> Optional[str]:
        if alias == self.DEVICE_ALIAS:
            return None
        name = self.COMPANION_ALIASES.get(alias)
        if name is None:
            raise CompileError(
                f"{type(self).__name__}: a step names {alias}, which is neither "
                f"DEVICE_ALIAS {self.DEVICE_ALIAS!r} nor in COMPANION_ALIASES")
        return name

    def _emit_step(self, step: Dict[str, Any]) -> None:
        if "retry" in step:
            self._emit_retry(step)
        elif "device" in step:
            self._emit_write(step)
        elif "raw" in step:
            self._emit_raw(step)
        elif _is_expect(step):
            self._emit_expect(step)
        elif "read" in step:
            self.read(_reg16(step), dev=self._dev(step["read"]))
        elif step.get("cmd") == WAIT_CMD:
            self.sleep_ms(_wait_ms(step))
        else:
            raise CompileError(f"emit_steps: cannot transcribe {step!r}")

    def _emit_raw(self, step: Dict[str, Any]) -> None:
        """A raw write goes to a companion: the NXS Hub's own register framing
        is the two-byte profile."""
        dev = self._dev(step["raw"])
        if dev is None:
            raise CompileError(
                f"emit_steps: a raw write goes to a declared companion, and {step['raw']} is "
                f"this device")
        self.write_raw(dev, bytes(_int(v) & 0xFF for v in step["value"]))
        settle = int(step.get("sleep_ms") or 0)
        if settle:
            self.sleep_ms(settle)

    def _emit_write(self, step: Dict[str, Any], bracketed: bool = False) -> None:
        """A write step; `bracketed` when `emit_steps` holds the companion's
        bracket open, so the write names no device of its own."""
        dev = None if bracketed else self._dev(step["device"])
        reg = _reg16(step)
        value = step["value"]
        if isinstance(value, list):
            self._write_burst(reg, bytes(_int(v) & 0xFF for v in value), dev=dev)
        else:
            self.write(reg, _int(value) & 0xFF, dev=dev)
        settle = int(step.get("sleep_ms") or 0)
        if settle:
            self.sleep_ms(settle)

    def _emit_expect(self, step: Dict[str, Any], soft: Optional[bool] = None) -> None:
        dev = self._dev(step.get("expect") or step.get("poll"))
        reg = _reg16(step)
        value = _int(step["value"]) & 0xFF
        mask = _int(step.get("mask", 0xFF)) & 0xFF
        timeout = int(step.get("timeout_ms") or 0)
        ne = str(step.get("op", "eq")) == "ne"
        if timeout:
            self.poll(reg, mask, value, timeout, int(step.get("poll_ms") or 50),
                      ne=ne, soft=bool(step.get("soft")) if soft is None else soft, dev=dev)
        elif ne:
            raise CompileError("emit_steps: an unpolled expect with op ne has no verb")
        else:
            self.check(reg, value, mask, dev=dev)

    def _emit_retry(self, step: Dict[str, Any]) -> None:
        """A retry block gates on its last hard polled expect; the block's
        other hard polled expects wait softly inside it and are asserted
        once after the block, so a condition that never holds still faults
        naming its register. An expect without a window stays a check. A
        block that goes on past its last miss (`on_fail: continue`) is a
        CompileError: the image's retry faults there."""
        inner, gate, others = self._retry_gate(step)
        self.retry(int(step["retry"]), int(step.get("delay_ms") or 0),
                   lambda: self._emit_retry_body(inner, gate, others),
                   until=(_reg16(gate), _int(gate.get("mask", 0xFF)) & 0xFF,
                          _int(gate["value"]) & 0xFF),
                   timeout_ms=int(gate.get("timeout_ms") or 1),
                   poll_ms=int(gate.get("poll_ms") or 50))
        for s in others:
            self._emit_expect(s, soft=False)

    def _retry_gate(self, step: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Any],
                                                         List[Dict[str, Any]]]:
        """A retry block's steps, the gate it retries on and its other hard
        polled expects (`_emit_retry`)."""
        on_fail = str(step.get("on_fail", "abort"))
        if on_fail != "abort":
            raise CompileError(
                f"emit_steps: a retry block with on_fail {on_fail!r} goes on past its last "
                f"miss, and the image's retry faults there; an entry that goes on is a "
                f"ladder() whose gate store_reg() hands to the schedule")
        inner = list(step["steps"])
        gates = _gates(inner)
        if not gates:
            raise CompileError("emit_steps: a retry block needs a hard expect to gate on")
        gate = gates[-1]
        alias = gate.get("expect") or gate.get("poll")
        if self._dev(alias) is not None:
            raise CompileError(
                f"emit_steps: a retry must gate on the primary's register, not {alias}")
        others = [s for s in gates if s is not gate]

        return inner, gate, others

    def _emit_retry_body(self, inner: List[Dict[str, Any]], gate: Dict[str, Any],
                         others: List[Dict[str, Any]]) -> None:
        """A retry block's steps but its gate, the other hard expects as soft waits."""
        for s in inner:
            if s is gate:
                continue
            if s in others:
                self._emit_expect(s, soft=True)
            else:
                self._emit_step(s)
