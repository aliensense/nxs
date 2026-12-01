"""The bytecode emitter and its allocators: registers, the 64-bit work buffer, labels, traced reads."""

from __future__ import annotations

import struct
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from nxs._generated_constants import OpErrors
from nxs.opcodes import Op
from nxs.personality.dsl.errors import CompileError
from nxs.personality.dsl.fields import REG_ADDR_MAX_8
from nxs.personality.dsl.rewrite import YIELDING, Keep, Rewrite, plain


# ── Register allocator ──────────────────────────────────────

class _RegAlloc:
    """Maps named variables to VM register indices (r0..r7). Pinned names
    allocate from r7 down and survive `reset()`; scratch names allocate from
    r0 up and are released at `reset()` or at the exit of their `scope()`."""

    # Firmware register-file size.
    VM_NUM_REGS = 8

    def __init__(self):
        self._map: Dict[str, int] = {}
        self._next = 0
        self._pinned: Dict[str, int] = {}
        self._pin_next = self.VM_NUM_REGS - 1

    def pin(self, name: str) -> int:
        """Bind `name` to a register that survives `reset()`. Pinned names
        allocate from r7 down, scratch from r0 up, so the binding holds across
        the configure() to measure() boundary."""
        if name in self._pinned:
            return self._pinned[name]
        if name in self._map:
            raise CompileError(f"'{name}' is already in use as a scratch "
                               f"variable — declare persistent() before "
                               f"first use")
        if self._pin_next < self._next:
            raise CompileError(f"Out of VM registers (max {self.VM_NUM_REGS}), "
                               f"cannot pin '{name}'")
        self._pinned[name] = self._pin_next
        self._pin_next -= 1
        return self._pinned[name]

    def get(self, name: str) -> int:
        """Allocate or look up a register for `name`. Inside a `scope()` the
        binding is released at scope exit; outside, it lasts until `reset()`."""
        if name in self._pinned:
            return self._pinned[name]
        if name not in self._map:
            if self._next > self._pin_next:
                raise CompileError(f"Out of VM registers (max {self.VM_NUM_REGS}), "
                                   f"cannot allocate '{name}'")
            self._map[name] = self._next
            self._next += 1
        return self._map[name]

    @contextmanager
    def scope(self):
        """Open a scratch-register scope: names allocated via `get` inside the
        block are released at exit. Nests. Every framing helper body must run
        inside one, or chained helpers exhaust the 8-register file."""
        mark = len(self._map)
        try:
            yield self
        finally:
            # Names added inside the scope are the tail of the insertion-ordered
            # map; drop everything since the mark.
            for k in list(self._map.keys())[mark:]:
                del self._map[k]
            # Recompute _next so the freed slots become available again.
            self._next = max(self._map.values(), default=-1) + 1

    def reset(self):
        """Drop all scratch bindings at the configure() to measure() boundary.
        Pinned names survive."""
        self._map.clear()
        self._next = 0


# ── Work-buffer allocator (64-bit slots) ────────────────────

class WideRef:
    """A 64-bit value living at a work-buffer offset, returned by configure()
    coefficient reads (`self.cN`) and produced by wide intermediates."""

    def __init__(self, off: int):
        self._off = off

    @property
    def off(self) -> int:
        return self._off


class _WorkAlloc:
    """Free-list allocator of 8-byte slots in the VM's 64-bit work buffer.
    Persistent values are held; anonymous intermediates are freed once their
    consuming op runs."""

    SLOT = 8

    def __init__(self, size: int):
        self._free = list(range(0, size - self.SLOT + 1, self.SLOT))

    def alloc(self) -> int:
        if not self._free:
            raise CompileError(
                "out of VM work-buffer slots — the compensation formula needs "
                "more 64-bit scratch than the work buffer holds")
        return self._free.pop(0)

    def free(self, off: int) -> None:
        if off not in self._free:
            self._free.append(off)
            self._free.sort()


# ── Bytecode emitter ────────────────────────────────────────

#: The data bytes a register opcode moves, from its operands past the register.
_REG_PAYLOAD = {
    Op.REG_WRITE: lambda tail: 1,
    Op.REG_READ: lambda tail: 1,
    Op.REG_WRITE_BURST: lambda tail: tail[1],
    Op.REG_WRITE_BURST_IMM: lambda tail: tail[0],
    Op.REG_READ_BURST: lambda tail: tail[0],
}

#: `OP_CRC8`'s style operand for a `Crc` feedback style.
CRC8_STYLE = {"standard": 0, "input-lsb": 1}


class _Emitter:
    """Accumulates instructions, each its bytes and the labels its branch
    slots name, with label support; `build` lays them out."""

    #: The compact emission: a frame CRC in one `CRC8`, a run value's constant
    #: as an immediate, no yield in a loop of a fixed count, adjacent column
    #: dispatches on one parameter as one (the NXS Hub's `Variants`), and the
    #: rewrite pass `build` runs (`nxs.personality.dsl.rewrite`). The equivalence test
    #: clears it to compile the plain emission it runs the compact one against.
    COMPACT = True

    # A backward branch next to a yielding opcode needs no inserted yield.
    _YIELDABLE_OPCODES = YIELDING

    def __init__(self, reg_addr_max: int = REG_ADDR_MAX_8, bound=None):
        self._instructions: List[Tuple[bytes, Tuple[str, ...]]] = []
        self._size = 0
        self._labels: Dict[str, int] = {}
        # Offsets of the branches that close a loop of a fixed count.
        self._bounded: set = set()
        # Where an offset taken during emission lies in the built program.
        self._placed: Callable[[int], int] = lambda offset: offset
        # Opcode of the most recently emitted instruction (None at start).
        self._last_op: Optional[int] = None
        # Labels placed but unbound; resolved on the next emit.
        self._pending_labels: list = []
        # label name → opcode of the first instruction at the label.
        self._label_op: Dict[str, int] = {}
        # Highest register address the bound bus frames (the I²C profile's
        # addr_bytes decides).
        self._reg_addr_max = reg_addr_max
        # The `_Bound` that takes each instruction's wait or transfer; None
        # for a program whose run no door bounds.
        self._bound = bound

    def label(self, name: str):
        self._labels[name] = self._current_offset()
        self._pending_labels.append(name)

    def emit(self, *args: int):
        self._on_emit(args[0])
        if args[0] == Op.REG_XFER and self._bound is not None:
            self._bound.xfer(args[3])
        self._append(bytes(args))

    def emit_u16(self, opcode: int, val: int):
        self._on_emit(opcode)
        if self._bound is not None and opcode in (Op.SLEEP_MS, Op.SLEEP_US):
            self._bound.wait(val * 1000 if opcode == Op.SLEEP_MS else val)
        self._append(struct.pack("<BH", opcode, val))

    def check_reg(self, reg: int) -> int:
        """`reg` when the bound bus frames it; a register past the profile's
        address width is a CompileError."""
        if not 0 <= reg <= self._reg_addr_max:
            if self._reg_addr_max == REG_ADDR_MAX_8:
                raise CompileError(
                    f"register 0x{reg:X} exceeds the 8-bit address limit; a "
                    f"16-bit register map declares "
                    f"I2C_PROFILE = I2cProfile(addr_bytes=2)")
            raise CompileError(
                f"register 0x{reg:X} exceeds the 16-bit address limit")
        return reg

    def emit_reg(self, opcode: int, reg: int, *tail: int):
        """Emit a register opcode: 8-bit opcode, 16-bit little-endian register
        operand, then single-byte operands. The register must fit the bound
        bus's address width (8 bits unless the I²C profile widens it)."""
        self.check_reg(reg)
        self._on_emit(opcode)
        if self._bound is not None:
            self._bound.xfer(self._reg_bytes() + _REG_PAYLOAD[opcode](tail))
        self._append(struct.pack("<BH", opcode, reg) + bytes(tail))

    def _reg_bytes(self) -> int:
        """The register address's bytes on the wire."""
        return 1 if self._reg_addr_max == REG_ADDR_MAX_8 else 2

    def emit_u32(self, opcode: int, reg: int, val: int):
        self._on_emit(opcode)
        self._append(struct.pack("<BBL", opcode, reg, val))

    def emit_cmp(self, opcode: int, reg: int, imm: int, dst: int):
        self._on_emit(opcode)
        self._append(struct.pack("<BBLB", opcode, reg, imm, dst))

    def emit_jmp(self, opcode: int, label: str, reg: Optional[int] = None,
                 bounded: bool = False):
        """Emit a jump to `label`, its offset set at `build`. A backward branch
        with no yieldable opcode at its source or target gets an implicit yield
        first, bounding STOP latency to one loop tick. `bounded` marks the
        branch that closes a loop of a fixed count over the sample buffer,
        whose steps stay far below the VM's budget between scheduling points:
        the compact emission gives it no yield."""
        if bounded and self.COMPACT:
            self._bounded.add(self._size)
        elif label in self._labels:
            target_op = self._label_op.get(label)
            if (self._last_op not in self._YIELDABLE_OPCODES and
                    target_op not in self._YIELDABLE_OPCODES):
                # SLEEP_US(0) yields to the runner without blocking on DRDY,
                # which a stream-personality inner loop has no semantic for.
                self.emit_u16(Op.SLEEP_US, 0)

        self._on_emit(opcode)
        if reg is not None:
            placeholder = struct.pack("<BBh", opcode, reg, 0)
        else:
            placeholder = struct.pack("<Bh", opcode, 0)
        self._append(placeholder, (label,))

    def emit_select(self, reg: int, labels: list):
        """Emit `SELECT reg` over `labels`: one 16-bit offset per label, each
        relative to the instruction's start, as the jumps are."""
        self._on_emit(Op.SELECT)
        placeholder = struct.pack("<BBB", Op.SELECT, reg, 2 * len(labels)) + bytes(2 * len(labels))
        self._append(placeholder, tuple(labels))

    def _append(self, data: bytes, targets: Tuple[str, ...] = ()):
        self._instructions.append((data, targets))
        self._size += len(data)

    def _on_emit(self, opcode: int):
        for name in self._pending_labels:
            self._label_op[name] = opcode
        self._pending_labels.clear()
        self._last_op = opcode

    def build(self, keep: Optional[Keep] = None) -> bytes:
        """The program laid out. Given what the rewrite keeps, the rewrite
        pass runs first unless `COMPACT` is cleared, and `placed` maps an
        offset taken during emission into the result."""
        program = plain(self._instructions, self._labels)
        if keep is None or not self.COMPACT:
            self._placed = lambda offset: offset
            return program
        rewrite = Rewrite(self._instructions, self._labels, keep, self._bounded)
        rewrite.run()
        program, self._placed = rewrite.layout()
        return program

    def placed(self, offset: int) -> int:
        """Where `offset`, taken during emission, lies in the built program."""
        return self._placed(offset)

    def _current_offset(self) -> int:
        return self._size


class _TraceReadValue:
    """Sentinel returned by a width-1 read during configure() tracing. Any use
    raises: configure() reads are compile-time mocks, so runtime conditionals
    and read-modify-write belong in measure()."""
    __slots__ = ("_reg",)

    def __init__(self, reg):
        self._reg = reg

    def _fail(self, *_args):
        raise CompileError(
            f"a register read in configure() returns a compile-time mock, not "
            f"the live value (register 0x{self._reg:02X}); a runtime "
            f"conditional or read-modify-write belongs in measure().")

    __index__ = __bool__ = _fail
    __eq__ = __ne__ = __lt__ = __le__ = __gt__ = __ge__ = _fail
    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = _fail
    __and__ = __rand__ = __or__ = __ror__ = __xor__ = __rxor__ = _fail
    __lshift__ = __rshift__ = __invert__ = _fail
    __hash__ = None
    __str__ = __repr__ = __format__ = _fail


# Bus kind tags. The AST compiler picks the opcode family by these when the
# personality writes `self.read(...)` in a measure loop.
BUS_REGISTER = "register"
BUS_STREAM = "stream"

# Physical bus name to the integer code stored in the NXS `bus` param.
_BUS_NAME_TO_CODE = {'i2c': 0, 'spi': 1}
_BUS_CODE_TO_NAME = {v: k for k, v in _BUS_NAME_TO_CODE.items()}

# `OP_ERROR` operand codes: the byte lands in the VM's error field, `ERROR_CODE`
# mirrors it, and `nxs describe` names it.
OpErrorCode = OpErrors.OpErrorCode


@dataclass
class TracedSlice:
    """Trace-side handle on a `sample_buf` slice produced by `read_n` /
    `read_until`; carries the buffer offset and length for `.expect()`."""
    personality: Any
    buf_off: int
    length: int

    def expect(self, expected: bytes) -> None:
        """Emit a byte-by-byte compare of `expected` against the slice, jumping
        to `OP_ERROR OpErrorCode.MISMATCH` on the first mismatch. Raises
        CompileError if `expected` is empty or longer than the slice."""
        if isinstance(expected, (bytes, bytearray)):
            expected_bytes = bytes(expected)
        else:
            raise CompileError(
                f"TracedSlice.expect: expected must be bytes, got "
                f"{type(expected).__name__}")
        if len(expected_bytes) == 0:
            raise CompileError("TracedSlice.expect: expected cannot be empty")
        if len(expected_bytes) > self.length:
            raise CompileError(
                f"TracedSlice.expect: expected ({len(expected_bytes)} B) "
                f"longer than slice ({self.length} B)")

        em = self.personality._emitter
        L_FAIL = self.personality._fresh_label("ex_fail")
        L_DONE = self.personality._fresh_label("ex_done")

        # Scoped scratch: the LOAD_U8/CMP_EQ temporaries die with the chain.
        with self.personality._regs.scope():
            byte_r = self.personality._regs.get("__byte_tmp")
            match_r = self.personality._regs.get("__match_tmp")
            for i, want in enumerate(expected_bytes):
                em.emit(Op.LOAD_U8, byte_r, self.buf_off + i)
                em.emit_cmp(Op.CMP_EQ, byte_r, want, match_r)
                em.emit_jmp(Op.JZ, L_FAIL, match_r)
            em.emit_jmp(Op.JMP, L_DONE)
            em.label(L_FAIL)
            em.emit(Op.ERROR, OpErrorCode.MISMATCH)
            em.label(L_DONE)


# ── AST compiler for measure_loop ───────────────────────────

def _load_spec_byte(width: int, signed: bool, endian: str) -> int:
    """Compose an `OP_LOAD` spec byte: low 3 bits = width (1-4), bit 3 =
    little-endian, bit 4 = sign-extend. Unsigned big-endian equals `width`."""
    if endian not in ("big", "little"):
        raise CompileError(
            f"read(endian={endian!r}): must be 'big' or 'little'")
    return width | (0x08 if endian == "little" else 0) | (0x10 if signed else 0)


def _emit_store_bytes(em: _Emitter, regs: _RegAlloc, reg: int, off: int,
                      width: int, byte_order: str) -> None:
    """Store `width` low bytes of r[reg] into sample_buf[off..], MSB-first
    for big-endian. STORE_U8 writes the low byte, so each higher byte is
    shifted down into a scratch register first."""
    tmp = regs.get("__store_scratch")
    for i in range(width):
        shift = 8 * (width - 1 - i) if byte_order == 'big' else 8 * i
        if shift == 0:
            em.emit(Op.STORE_U8, off + i, reg)
        else:
            em.emit(Op.SHR, reg, shift, tmp)
            em.emit(Op.STORE_U8, off + i, tmp)


