"""Command-response I²C personalities, byte-stream (UART) personalities, and the checksum descriptors."""

from __future__ import annotations

from typing import List, Optional, Tuple

from nxs.opcodes import Op
from nxs.personality.dsl.base import ClickPersonality
from nxs.personality.dsl.emit import BUS_REGISTER, BUS_STREAM, OpErrorCode, TracedSlice
from nxs.personality.dsl.errors import CompileError
from nxs.personality.dsl.loop import _ASTCompiler


class I2cCommandClickPersonality(ClickPersonality):
    """Base class for command-response I²C sensors (a barometer's CONVERT
    and ADC READ): `send_command` writes a raw command, `sleep_ms` waits
    the conversion, `read` fetches the result behind its read opcode, and
    the measure loop compiles as a register personality's does."""

    BUS_KIND = BUS_REGISTER

    # A raw command (bytes, STOP, wait, read) has no SPI equivalent, so I²C
    # is the only legal transport.
    BUSES = ('i2c',)

    def send_command(self, cmd_bytes):
        """Emit MEMCPY_IMM + BUS_WRITE_RAW for a raw I²C command: a single
        command byte (`send_command(0x1E)`) or a bytes-like sequence."""
        cmd = bytes([cmd_bytes]) if isinstance(cmd_bytes, int) else bytes(cmd_bytes)
        self._emitter.emit(Op.MEMCPY_IMM, 0, len(cmd), *cmd)
        self._emitter.emit(Op.BUS_WRITE_RAW, 0, len(cmd))

def _until_delimiter(delim) -> bytes:
    """A `read_until` delim as bytes: an int is one byte."""
    if isinstance(delim, int):
        if not (0 <= delim <= 0xFF):
            raise CompileError(
                f"read_until: delim int must be 0..255, got {delim!r}")
        return bytes([delim])
    if isinstance(delim, (bytes, bytearray)):
        return bytes(delim)
    raise CompileError(
        f"read_until: delim must be int or bytes, got {type(delim).__name__}")


def _check_until(delim_bytes: bytes, limit: int, timeout_ms: Optional[int]) -> None:
    """Refuse a `read_until` the compiled loop cannot run: an empty delim,
    a `limit` past the sample buffer or below the delim, a timeout out of
    range. A delim whose loop passes the VM's program cap is refused by
    the compile's cap."""
    if len(delim_bytes) == 0:
        raise CompileError("read_until: delim cannot be empty")
    if not (0 < limit <= _ASTCompiler.VM_SAMPLE_BUF_SIZE):
        raise CompileError(
            f"read_until: max must be 1..{_ASTCompiler.VM_SAMPLE_BUF_SIZE} "
            f"(the sample buffer), got {limit!r}")
    if len(delim_bytes) > limit:
        raise CompileError(
            f"read_until: delim length ({len(delim_bytes)}) exceeds max ({limit})")
    if timeout_ms is not None and not (0 < timeout_ms <= 0xFFFF):
        raise CompileError(
            f"read_until: timeout_ms must be 1..65535, got {timeout_ms!r}")


def _fallbacks(delim: bytes, progress: int) -> List[Tuple[int, int]]:
    """Each byte that, read at `progress` in place of `delim[progress]`,
    leaves a progress of 2 or more: the length of the longest prefix of
    `delim` that ends the bytes read, by byte, the longest first. A byte
    not named falls back to 1 where it is `delim[0]`, else to 0."""
    found = []
    for byte in sorted(set(delim) - {delim[progress]}):
        read = delim[:progress] + bytes([byte])
        kept = next(k for k in range(progress, -1, -1) if read.endswith(delim[:k]))
        if kept >= 2:
            found.append((kept, byte))

    return [(byte, kept) for kept, byte in sorted(found, reverse=True)]


class StreamClickPersonality(ClickPersonality):
    """Base class for sensors on a byte-stream bus (UART)."""

    BUS_KIND = BUS_STREAM

    def set_baud(self, baud: int = 38400, param: Optional[tuple] = None):
        # UART_CONFIGURE is 5 bytes: [opcode, b0..b3]. Value at offset +1.
        if param is not None:
            offset = self._emitter._current_offset() + 1
            self._patch_recorder_fn(param[0], param[1], baud, offset, size=4)
        self._emitter.emit(Op.UART_CONFIGURE,
                           baud & 0xFF,
                           (baud >> 8) & 0xFF,
                           (baud >> 16) & 0xFF,
                           (baud >> 24) & 0xFF)

    def write(self, val):
        """Write to UART TX: `write(int)` clocks one byte via OP_UART_WRITE;
        `write(bytes)` stages the buffer at sample_buf[0] and clocks it as one
        frame via OP_UART_WRITE_RAW, clobbering sample_buf[0..len) at runtime."""
        if isinstance(val, int):
            if not (0 <= val <= 0xFF):
                raise CompileError(f"write(int): byte must be 0..255, got {val}")
            self._emitter.emit(Op.UART_WRITE, val)
            return
        if isinstance(val, (bytes, bytearray)):
            if len(val) == 0:
                return
            if len(val) > 0xFF:
                raise CompileError(
                    f"write(bytes): max 255 bytes per frame, got {len(val)}. "
                    f"Split into multiple write() calls.")
            self._emitter.emit(Op.MEMCPY_IMM, 0, len(val), *val)
            self._emitter.emit(Op.UART_WRITE_RAW, 0, len(val))
            return
        raise CompileError(
            f"write(): expected int or bytes, got {type(val).__name__}")

    def read(self, count: int) -> bytes:
        self._emitter.emit(Op.UART_READ, count, 0)
        return bytes(count)

    # ── Staged-frame helpers ─────────────────────────────────
    # `stage()` stages a TX frame (recording a patch site), `compute_checksum()`
    # recomputes its checksum at runtime, `send_staged()` clocks it out.

    def stage(self, frame: bytes,
              patch: Optional[tuple] = None) -> None:
        """Stage `frame` at sample_buf[0..len) via OP_MEMCPY_IMM. `patch` =
        `(name, requested_value, encoded_value, frame_offset, size)` records a
        patch site at the frame byte `frame_offset`, `size` bytes wide."""
        if not (0 < len(frame) <= 0xFF):
            raise CompileError(
                f"stage: frame length must be 1..255, got {len(frame)}")
        if patch is not None:
            name, requested, encoded, frame_offset, size = patch
            # MEMCPY_IMM header is 3 bytes (opcode + dst_off + len);
            # the first inline data byte lands at current + 3.
            patch_offset = self._emitter._current_offset() + 3 + frame_offset
            self._patch_recorder_fn(name, requested, encoded,
                                    patch_offset, size=size)
        self._emitter.emit(Op.MEMCPY_IMM, 0, len(frame), *frame)

    def send_staged(self, length: int) -> None:
        """Clock `length` bytes from sample_buf[0..length) out via
        OP_UART_WRITE_RAW. Pairs with `stage()` (and an optional
        intervening `compute_checksum()`)."""
        if not (0 < length <= 0xFF):
            raise CompileError(
                f"send_staged: length must be 1..255, got {length}")
        self._emitter.emit(Op.UART_WRITE_RAW, 0, length)

    # ── Framing helpers ──────────────────────────────────────
    # Each compiles to a bytecode loop over the RISC primitives; the byte cursor
    # lives in a scratch register and `store_sample_n()` commits that many bytes.

    def read_until(self, delim, max: int = _ASTCompiler.VM_SAMPLE_BUF_SIZE,
                   timeout_ms: Optional[int] = None) -> None:
        """Read UART bytes into sample_buf until the `delim` (int or bytes)
        ends them or `max` bytes; `__cursor` holds the count for
        `store_sample_n()`. A delim that overlaps itself is found where it
        ends inside a partial match (`_until_multi`). `timeout_ms`
        (1..65535) raises OP_ERROR TIMEOUT."""
        delim_bytes = _until_delimiter(delim)
        _check_until(delim_bytes, max, timeout_ms)

        em = self._emitter
        L_TOP = self._fresh_label("ru_top")
        L_IDLE = self._fresh_label("ru_idle")
        L_AFTER = self._fresh_label("ru_after_match")
        L_FOUND = self._fresh_label("ru_done")
        L_TIMEOUT = self._fresh_label("ru_timeout") if timeout_ms is not None else None

        # Scoped scratch: every `__*` register below is dead at L_FOUND.
        with self._regs.scope():
            cursor_r = self._regs.get("__cursor")
            avail_r = self._regs.get("__uart_avail_tmp")
            byte_r = self._regs.get("__byte_tmp")
            match_r = self._regs.get("__match_tmp")
            timer_r = self._regs.get("__timer_tmp") if timeout_ms is not None else None

            em.emit_u32(Op.LOAD_IMM, cursor_r, 0)
            if timer_r is not None:
                em.emit_u32(Op.LOAD_IMM, timer_r, 0)
            if len(delim_bytes) == 1:
                # Fast path: single-byte delim, no progress counter needed.
                em.label(L_TOP)
                em.emit(Op.UART_AVAIL, avail_r)
                em.emit_jmp(Op.JZ, L_IDLE, avail_r)
                em.emit(Op.UART_READ_REG, 1, cursor_r)
                em.emit(Op.LOAD_U8_REG, byte_r, cursor_r)
                em.emit_cmp(Op.ADD, cursor_r, 1, cursor_r)
                em.emit_cmp(Op.CMP_EQ, byte_r, delim_bytes[0], match_r)
                em.emit_jmp(Op.JNZ, L_FOUND, match_r)
                em.emit_cmp(Op.CMP_EQ, cursor_r, max, match_r)
                em.emit_jmp(Op.JNZ, L_FOUND, match_r)
                em.emit_jmp(Op.JMP, L_TOP)
            else:
                self._until_multi(delim_bytes, max, (L_TOP, L_IDLE, L_AFTER, L_FOUND),
                                  (cursor_r, avail_r, byte_r, match_r))

            em.label(L_IDLE)
            if timer_r is not None:
                em.emit_cmp(Op.ADD, timer_r, 1, timer_r)
                em.emit_cmp(Op.CMP_EQ, timer_r, timeout_ms, match_r)
                em.emit_jmp(Op.JNZ, L_TIMEOUT, match_r)
            em.emit_u16(Op.SLEEP_MS, 1)                  # tight poll cadence
            em.emit_jmp(Op.JMP, L_TOP)
            if timer_r is not None:
                em.label(L_TIMEOUT)
                em.emit(Op.ERROR, OpErrorCode.TIMEOUT)
            em.label(L_FOUND)

    def _until_multi(self, delim_bytes: bytes, max: int, labels: tuple, regs: tuple) -> None:
        """The loop body of a multi-byte `read_until` delim: `pg` counts the
        delim bytes that end the bytes read. A mismatch at `pg` sets it to
        the length of the longest prefix of the delim that ends the bytes
        read with the new byte (`_until_mismatch`). `labels` is (top, idle,
        after match, found) and `regs` (cursor, avail, byte, match)."""
        em = self._emitter
        L_TOP, L_IDLE, L_AFTER, L_FOUND = labels
        cursor_r, avail_r, byte_r, match_r = regs
        pg_r = self._regs.get("__match_pg")
        em.emit_u32(Op.LOAD_IMM, pg_r, 0)

        em.label(L_TOP)
        em.emit(Op.UART_AVAIL, avail_r)
        em.emit_jmp(Op.JZ, L_IDLE, avail_r)
        em.emit(Op.UART_READ_REG, 1, cursor_r)
        em.emit(Op.LOAD_U8_REG, byte_r, cursor_r)
        em.emit_cmp(Op.ADD, cursor_r, 1, cursor_r)

        # Dispatch on pg; it is always in [0, len(delim_bytes)) so the
        # trailing JMP is defensive only.
        case_labels = [self._fresh_label(f"ru_case_{i}")
                       for i in range(len(delim_bytes))]
        for i, lbl in enumerate(case_labels):
            if i == 0:
                em.emit_jmp(Op.JZ, lbl, pg_r)
            else:
                em.emit_cmp(Op.CMP_EQ, pg_r, i, match_r)
                em.emit_jmp(Op.JNZ, lbl, match_r)
        em.emit_jmp(Op.JMP, L_AFTER)

        for i, lbl in enumerate(case_labels):
            em.label(lbl)
            self._until_case(delim_bytes, i, (L_AFTER, L_FOUND), (byte_r, match_r, pg_r))

        em.label(L_AFTER)
        em.emit_cmp(Op.CMP_EQ, cursor_r, max, match_r)
        em.emit_jmp(Op.JNZ, L_FOUND, match_r)
        em.emit_jmp(Op.JMP, L_TOP)

    def _until_case(self, delim_bytes: bytes, i: int, labels: tuple, regs: tuple) -> None:
        """The body of `pg == i`: the byte that matches `delim_bytes[i]`
        advances `pg`, or ends the read on the last; another falls back
        (`_until_mismatch`). `labels` is (after match, found) and `regs`
        (byte, match, pg)."""
        em = self._emitter
        L_AFTER, L_FOUND = labels
        byte_r, match_r, pg_r = regs
        em.emit_cmp(Op.CMP_EQ, byte_r, delim_bytes[i], match_r)
        if i + 1 == len(delim_bytes):
            em.emit_jmp(Op.JNZ, L_FOUND, match_r)
        else:
            L_advance = self._fresh_label(f"ru_advance_{i}")
            em.emit_jmp(Op.JNZ, L_advance, match_r)
        if i == 0:
            em.emit_jmp(Op.JMP, L_AFTER)
        else:
            self._until_mismatch(delim_bytes, i, L_AFTER, regs)
        if i + 1 < len(delim_bytes):
            em.label(L_advance)
            em.emit_u32(Op.LOAD_IMM, pg_r, i + 1)
            em.emit_jmp(Op.JMP, L_AFTER)

    def _until_mismatch(self, delim_bytes: bytes, i: int, after: str, regs: tuple) -> None:
        """A byte other than `delim_bytes[i]` read at `pg == i > 0`: each
        byte of `_fallbacks` sets its progress, the longest first, then
        `delim_bytes[0]` sets 1 and any other byte 0. A delim with no such
        byte emits the first byte's test alone. `regs` is (byte, match, pg)."""
        em = self._emitter
        byte_r, match_r, pg_r = regs
        kept = [(byte, progress, self._fresh_label(f"ru_fall_{i}_{progress}"))
                for byte, progress in _fallbacks(delim_bytes, i)]
        for byte, _, lbl in kept:
            em.emit_cmp(Op.CMP_EQ, byte_r, byte, match_r)
            em.emit_jmp(Op.JNZ, lbl, match_r)
        em.emit_cmp(Op.CMP_EQ, byte_r, delim_bytes[0], match_r)
        L_reset_zero = self._fresh_label(f"ru_reset_{i}")
        em.emit_jmp(Op.JZ, L_reset_zero, match_r)
        em.emit_u32(Op.LOAD_IMM, pg_r, 1)
        em.emit_jmp(Op.JMP, after)
        em.label(L_reset_zero)
        em.emit_u32(Op.LOAD_IMM, pg_r, 0)
        em.emit_jmp(Op.JMP, after)
        for _, progress, lbl in kept:
            em.label(lbl)
            em.emit_u32(Op.LOAD_IMM, pg_r, progress)
            em.emit_jmp(Op.JMP, after)

    def stamp_frame(self) -> None:
        """Set the pass's acquisition bound to the RX backlog's first-byte
        arrival. Place at the frame-sync point; the bound equals the frame's
        first byte only while the loop drains the backlog every pass."""
        self._emitter.emit(Op.ACQ_FRAME)

    def read_n(self, count: int,
               timeout_ms: Optional[int] = None) -> TracedSlice:
        """Read exactly `count` bytes from UART into sample_buf[0..count),
        yielding via SLEEP_MS until they arrive; `timeout_ms` (1..65535) raises
        OP_ERROR TIMEOUT. Returns a `TracedSlice` for `.expect(...)`."""
        if not (0 < count <= _ASTCompiler.VM_SAMPLE_BUF_SIZE):
            raise CompileError(
                f"read_n: count must be 1..{_ASTCompiler.VM_SAMPLE_BUF_SIZE} "
                f"(the sample buffer), got {count!r}")
        if timeout_ms is not None and not (0 < timeout_ms <= 0xFFFF):
            raise CompileError(
                f"read_n: timeout_ms must be 1..65535, got {timeout_ms!r}")

        em = self._emitter
        L_TOP = self._fresh_label("rn_top")
        L_IDLE = self._fresh_label("rn_idle")
        L_DONE = self._fresh_label("rn_done")
        L_TIMEOUT = self._fresh_label("rn_timeout") if timeout_ms is not None else None

        # Scoped scratch: the cursor, avail, match, and timer slots are dead at
        # L_DONE, so the next helper reuses the same register indices.
        with self._regs.scope():
            cursor_r = self._regs.get("__cursor")
            avail_r = self._regs.get("__uart_avail_tmp")
            match_r = self._regs.get("__match_tmp")
            timer_r = self._regs.get("__timer_tmp") if timeout_ms is not None else None

            em.emit_u32(Op.LOAD_IMM, cursor_r, 0)
            if timer_r is not None:
                em.emit_u32(Op.LOAD_IMM, timer_r, 0)
            em.label(L_TOP)
            em.emit(Op.UART_AVAIL, avail_r)
            em.emit_jmp(Op.JZ, L_IDLE, avail_r)
            em.emit(Op.UART_READ_REG, 1, cursor_r)
            em.emit_cmp(Op.ADD, cursor_r, 1, cursor_r)
            em.emit_cmp(Op.CMP_EQ, cursor_r, count, match_r)
            em.emit_jmp(Op.JNZ, L_DONE, match_r)
            em.emit_jmp(Op.JMP, L_TOP)
            em.label(L_IDLE)
            if timer_r is not None:
                em.emit_cmp(Op.ADD, timer_r, 1, timer_r)
                em.emit_cmp(Op.CMP_EQ, timer_r, timeout_ms, match_r)
                em.emit_jmp(Op.JNZ, L_TIMEOUT, match_r)
            em.emit_u16(Op.SLEEP_MS, 1)
            em.emit_jmp(Op.JMP, L_TOP)
            if timer_r is not None:
                em.label(L_TIMEOUT)
                em.emit(Op.ERROR, OpErrorCode.TIMEOUT)
            em.label(L_DONE)
        return TracedSlice(personality=self, buf_off=0, length=count)

    def store_sample(self) -> None:
        """Commit one fixed-length sample (the compile-time `set_sample_size`
        width); the pairing for a `read_n` record."""
        self._emitter.emit(Op.STORE_SAMPLE)

    def store_sample_n(self) -> None:
        """Commit `__cursor` bytes of sample_buf as one sample: the width an
        immediately preceding `read_until` captured. Intervening `match` /
        `verify_checksum` ops may overwrite `__cursor`."""
        cursor_r = self._regs.get("__cursor")
        self._emitter.emit(Op.STORE_SAMPLE_N, cursor_r)

    def compute_checksum(self, spec: "ChecksumDescriptor",
                         start_off: int, length: int, dst_off: int) -> None:
        """Compile a checksum loop over sample_buf[start_off:start_off+length]
        per `spec` (`ChecksumFletcher`)
        and store the result bytes at sample_buf[dst_off:]. All args immediate."""
        if not isinstance(spec, ChecksumDescriptor):
            raise CompileError(
                f"compute_checksum: spec must be a ChecksumDescriptor "
                f"(ChecksumFletcher), got {type(spec).__name__}")
        if not (0 <= start_off <= 0xFF):
            raise CompileError(
                f"compute_checksum: start_off out of range: {start_off!r}")
        if not (0 < length <= 0xFF):
            raise CompileError(
                f"compute_checksum: length must be 1..255, got {length!r}")
        if not (0 <= dst_off <= 0xFF):
            raise CompileError(
                f"compute_checksum: dst_off out of range: {dst_off!r}")
        spec._emit(self, start_off, length, dst_off)


# ── Checksum descriptors ────────────────────────────────────
# Each compiles to a bytecode loop that runs on the VM, so a patched parameter's
# checksum is right again on the next reload with no per-vendor opcode.

class ChecksumDescriptor:
    """Abstract base; subclasses implement `_emit(personality, start_off, length,
    dst_off)` to inject the checksum bytecode into the personality's emitter."""

    def _emit(self, personality, start_off: int, length: int, dst_off: int) -> None:
        raise NotImplementedError


class ChecksumFletcher(ChecksumDescriptor):
    """Two-byte Fletcher-8: CK_A = sum(byte_i) & 0xFF, CK_B = sum(CK_A after
    each byte) & 0xFF (UBX, TCP/IP, NTP). Writes `[CK_A, CK_B]` at `dst_off`."""

    def _emit(self, personality, start_off: int, length: int, dst_off: int) -> None:
        em = personality._emitter
        L_TOP = personality._fresh_label("ck_fl_top")
        L_DONE = personality._fresh_label("ck_fl_done")

        # Scoped scratch: five registers, dead once the loop finishes; without
        # the scope a probe's read_n + .expect names would push past 8.
        with personality._regs.scope():
            ck_a = personality._regs.get("__ck_a")
            ck_b = personality._regs.get("__ck_b")
            cursor = personality._regs.get("__ck_cursor")
            byte_r = personality._regs.get("__ck_byte")
            match_r = personality._regs.get("__ck_match")

            em.emit_u32(Op.LOAD_IMM, ck_a, 0)
            em.emit_u32(Op.LOAD_IMM, ck_b, 0)
            em.emit_u32(Op.LOAD_IMM, cursor, start_off)
            em.label(L_TOP)
            em.emit(Op.LOAD_U8_REG, byte_r, cursor)
            em.emit(Op.ADD_REG, ck_a, byte_r, ck_a)
            em.emit_cmp(Op.AND, ck_a, 0xFF, ck_a)
            em.emit(Op.ADD_REG, ck_b, ck_a, ck_b)
            em.emit_cmp(Op.AND, ck_b, 0xFF, ck_b)
            em.emit_cmp(Op.ADD, cursor, 1, cursor)
            em.emit_cmp(Op.CMP_EQ, cursor, start_off + length, match_r)
            em.emit_jmp(Op.JZ, L_TOP, match_r, bounded=True)
            em.label(L_DONE)
            em.emit(Op.STORE_U8, dst_off, ck_a)
            em.emit(Op.STORE_U8, dst_off + 1, ck_b)

