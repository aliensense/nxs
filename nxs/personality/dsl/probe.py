"""The probe's strength: what a passed probe() proves of its device, from the register values it asserts."""

from __future__ import annotations

from typing import Iterable, Optional, Tuple

from nxs._generated_constants import NxsDriverImage
from nxs.opcodes import Op
from nxs.personality.dsl.compiled import ExecutionModel, ProbeAssertion
from nxs.personality.dsl.emit import BUS_REGISTER, OpErrorCode
from nxs.personality.dsl.errors import CompileError

#: `PROBE_STRENGTH` names to the `ProbeStrength` the image header carries.
PROBE_STRENGTHS = {name.lower(): number
                   for number, name in NxsDriverImage.ProbeStrength._NAMES.items()}
#: The strengths whose probe asserts a register value.
_ASSERTING = frozenset({"signature", "id"})


class _ProbePhase:
    """The probe half of `compile()`: the identity prologue, the register
    values the probe asserts, and the strength the class declares for them."""

    def _probe_strength(self, model: int, asserted: Tuple[ProbeAssertion, ...]) -> int:
        """The `ProbeStrength` of the class's `PROBE_STRENGTH`. A personality
        a pod runs declares one, and an `id` or `signature` probe asserts a
        register value where a `presence` probe asserts none. A schedule,
        which an owner runs, and a native head, which runs no probe, prove
        presence alone."""
        cls = type(self)
        declared = getattr(cls, "PROBE_STRENGTH", None)
        runs_probe = model != ExecutionModel.SCHEDULE and not getattr(cls, "NATIVE", False)
        if declared is None:
            if runs_probe:
                raise CompileError(
                    f"{cls.__name__}: the personality states what its probe can know: "
                    f"PROBE_STRENGTH = 'presence', 'signature' or 'id'")
            return NxsDriverImage.ProbeStrength.PRESENCE
        if declared not in PROBE_STRENGTHS:
            raise CompileError(
                f"{cls.__name__}: PROBE_STRENGTH = {declared!r} names no probe strength: "
                f"'presence', 'signature' or 'id'")
        if runs_probe and (declared in _ASSERTING) != bool(asserted):
            what = (", ".join(f"0x{a.register:02X} = 0x{a.value:02X}" for a in asserted)
                    or "no register value")
            raise CompileError(
                f"{cls.__name__}: PROBE_STRENGTH = {declared!r}, and probe() asserts {what}: "
                f"an 'id' or 'signature' probe asserts a register value, a 'presence' probe none")

        return PROBE_STRENGTHS[declared]

    def _assert_in_probe(self, reg: int, value: int, mask: int, device: Optional[int]) -> None:
        """Record a register value a check or a poll of the probe asserts
        under `mask` at `device` (None for the personality's own), for its
        strength."""
        if self._trace_phase == "probe":
            self._assert_read(device, reg, (value,), mask, self._read_width())

    def _assert_read(self, device: Optional[int], reg: int, values: Iterable[int], mask: int,
                     width: int) -> None:
        """Record one read the probe asserts: `values` are its alternatives."""
        group = self._probe_assertions[-1].group + 1 if self._probe_assertions else 0
        self._probe_assertions.extend(ProbeAssertion(device, int(reg), int(v), int(mask), width, group)
                                      for v in values)

    def _read_width(self) -> int:
        """The bytes `REG_READ` and `POLL_REG` read: the I2C profile's
        `data_width`, a byte on any other bus."""
        return self._i2c_profile().data_width if "i2c" in getattr(self, "BUSES", ()) else 1

    def _emit_who_am_i_prologue(self):
        """Emit the runtime identity checks: read ``WHO_AM_I_REG`` and OP_ERROR
        with ``WHO_AM_I_MISMATCH`` unless the value is in ``WHO_AM_I_VALUES``,
        then a bracketed check per ``I2C_COMPANIONS`` entry with an anchor."""
        if self.BUS_KIND != BUS_REGISTER:
            return
        values = list(getattr(type(self), 'WHO_AM_I_VALUES', None) or [])
        if values:
            self._emit_primary_who_am_i(values)
        self._emit_companion_checks()

    def _emit_primary_who_am_i(self, values):
        reg = int(getattr(type(self), 'WHO_AM_I_REG', 0) or 0)
        is_frame = getattr(self, 'FRAME', None) is not None

        SCRATCH_READ = 6
        SCRATCH_MATCH = 7
        em = self._emitter
        # CMP_EQ compares the whole read, so the assertion's mask covers its width.
        width = self._read_width()

        if is_frame:
            # The value is compared against the frame's data field; it must fit
            # that field's width.
            width = self.FRAME.data_byte_width()
            limit = (1 << (8 * width)) - 1
            for v in values:
                if not isinstance(v, int) or v < 0 or v > limit:
                    raise CompileError(
                        f"{type(self).__name__}: WHO_AM_I_VALUES entry {v!r} "
                        f"doesn't fit the {width}-byte frame data field.")
            self._emit_frame_read(reg, SCRATCH_READ)
        else:
            # OP_REG_READ is an 8-bit read; values must fit a byte.
            for v in values:
                if not isinstance(v, int) or v < 0 or v > 0xFF:
                    raise CompileError(
                        f"{type(self).__name__}: WHO_AM_I_VALUES entry {v!r} "
                        f"doesn't fit in a byte (OP_REG_READ is 8-bit).")
            em.emit_reg(Op.REG_READ, reg, SCRATCH_READ)

        pass_label = "__whoami_ok"
        self._assert_read(None, reg, values, (1 << (8 * width)) - 1, width)
        for v in values:
            em.emit_cmp(Op.CMP_EQ, SCRATCH_READ, v, SCRATCH_MATCH)
            em.emit_jmp(Op.JNZ, pass_label, SCRATCH_MATCH)
        em.emit(Op.ERROR, OpErrorCode.WHO_AM_I_MISMATCH)
        em.label(pass_label)

    def _emit_companion_checks(self):
        """Bracketed identity check per companion die: retarget, read, compare,
        restore the primary. The ERROR path needs no restore; the VM halts."""
        companions = getattr(type(self), 'I2C_COMPANIONS', None) or {}
        if not companions:
            return
        SCRATCH_READ = 6
        SCRATCH_MATCH = 7
        em = self._emitter
        for dev in sorted(companions):
            spec = companions[dev]
            values = list(spec.get('who_am_i_values') or [])
            if not values:
                continue  # documented opt-out (who_am_i_skip_reason)
            em.emit(Op.I2C_TARGET, int(spec['addr']))
            em.emit_reg(Op.REG_READ, int(spec['who_am_i_reg']), SCRATCH_READ)
            width = self._read_width()
            self._assert_read(int(spec['addr']), spec['who_am_i_reg'], values,
                              (1 << (8 * width)) - 1, width)
            pass_label = f"__whoami_ok_{dev}"
            for v in values:
                em.emit_cmp(Op.CMP_EQ, SCRATCH_READ, v, SCRATCH_MATCH)
                em.emit_jmp(Op.JNZ, pass_label, SCRATCH_MATCH)
            em.emit(Op.ERROR, OpErrorCode.COMPANION_MISMATCH)
            em.label(pass_label)
            em.emit(Op.I2C_TARGET, 0)
