"""The compile phase of a personality: probe and configure traced, the measure loop compiled, the image assembled."""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.opcodes import Op
from nxs.personality.profiles import I2cProfile, SpiProfile
from nxs.personality.dsl.compiled import CompiledDriver, ExecutionModel
from nxs.personality.dsl.emit import (BUS_REGISTER, Keep, _BUS_CODE_TO_NAME, _BUS_NAME_TO_CODE,
                          _RegAlloc, _WorkAlloc)
from nxs.personality.dsl.errors import CompileError
from nxs.personality.dsl.fields import (MAX_PARAMS, MAX_PATCH_SITES, MAX_TRAILER_SIZE, STREAM_LABELS,
                            STREAM_ROW, ParamDescriptor, PatchEntry, VM_HOST_PROGRAM_SIZE,
                            VM_MAX_PROGRAM_SIZE, resolve_field_offsets)
from nxs.personality.dsl.loop import _ASTCompiler
from nxs.personality.dsl.bound import _Bound
from nxs.personality.dsl.probe import _ProbePhase
from nxs.records.fields import ACTION_PARAM

#: The standard ids of the rows a pod reads by their id: the mount rotation
#: of a sampling personality's sensor, which its compensation reads.
POD_READ_IDS = frozenset({NxsMap.ParamId.MOUNT_ORIENTATION})


class _CompilePhase(_ProbePhase):
    """The `compile()` half of `ClickPersonality`: the image from the traced probe and
    configure and the compiled measure loop."""

    def compile(self, config: Optional[dict] = None) -> CompiledDriver:
        """Compile the personality into VM bytecode. `config` is the sensor
        configuration dict (from YAML) passed to configure(); None means {}."""
        if self.BUS_KIND is None:
            raise CompileError(
                f"{type(self).__name__} inherits ClickPersonality directly; "
                "use RegisterClickPersonality or StreamClickPersonality as the base class.")

        if config is None:
            config = {}
        # Canonicalise enum-string parameters to their integer codes first, so
        # `bus=spi` from the CLI compares against the declared int set.
        if isinstance(config.get('bus'), str):
            config['bus'] = _BUS_NAME_TO_CODE.get(
                config['bus'].lower().strip(), config['bus'])
        self._config = config

        cls = type(self)
        model = int(getattr(cls, 'EXECUTION_MODEL', ExecutionModel.LOOP))
        # Entries and a schedule execute once: probe, configure, halt.
        runs_once = model != ExecutionModel.LOOP

        self._bound = _Bound()
        self._emitter = self._new_emitter()
        self._regs = _RegAlloc()
        self._work = _WorkAlloc(_ASTCompiler.VM_WORK_BUF_SIZE)
        self._output_fields = []
        self._params = {}
        self._rows = {}
        self._patch_entries = []
        self._trace_phase = None
        self._patch_accum = {}
        self._budget_spans = []
        self._probe_assertions = []

        # Snapshot the declared `_read_responses`: tracing pops from the lists,
        # and each re-trace in _finalize_patches refills from this template.
        self._read_responses_template = {
            reg: list(vals) for reg, vals in self._read_responses.items()
        }

        # Entry 0: emit the WHO_AM_I check from class attributes before any
        # probe() body; a Python `assert` in probe() compiles to nothing.
        self._validate_class()
        self._validate_model()
        self._validate_companions()
        self._emit_who_am_i_prologue()
        # A native head's run parameters come from its facts and a host's parameters
        # from its package's data: neither runs a probe or a configure.
        if runs_once and getattr(cls, 'NATIVE', False):
            self._declare_native_params()
        self._declare_block_rows()

        # Entry 1: Trace probe()
        if hasattr(self, "probe"):
            self._trace_phase = "probe"
            self.probe()
        probe_end = self._emitter._current_offset()
        # The patch pass traces probe() again, so the assertions are the first trace's.
        probe_assertions = tuple(self._probe_assertions)
        probe_strength = self._probe_strength(model, probe_assertions)

        # Entry 2: trace configure(). The measure variant is selected first:
        # selection stamps the chosen value into `config`, which configure() reads.
        measure_fn = self._select_measure_fn(config)

        gated = getattr(self, "_gate_from_facts", False)
        if hasattr(self, "configure"):
            self._trace_phase = "configure"
            self._bound.end_probe()
            if gated:
                self._configure_gated(config)
            else:
                self.configure(config)
        self._trace_phase = None
        configure_end = self._emitter._current_offset()
        # A table-only part that declares no action and stages no apply takes one from its stream
        # gate, recompiled with the gate's arms; a class that stages the apply declares its own.
        if (model == ExecutionModel.ENTRIES and not gated and ACTION_PARAM not in self._params
                and not getattr(cls, 'NATIVE', False)
                and all(p.kind != "apply" for p in self._params.values())
                and self._facts_stream_gate() is not None):
            self._gate_from_facts = True
            return self.compile(config)

        # Entry 3: AST-compile measure(); a cam personality halts instead
        # (its one pass is probe, configure, release the bus).
        if runs_once:
            self._emitter.emit(Op.HALT)
        elif measure_fn is not None:
            self._regs.reset()
            trigger = getattr(measure_fn, "_trigger", "drdy")
            sample_rate = getattr(measure_fn, "_sample_rate", 250)

            # "from_config" reads trigger and sample_rate from config dict
            if trigger == "from_config":
                trigger = config.get("trigger", "drdy")
            # Always allow config to override sample_rate
            sample_rate = config.get("sample_rate", sample_rate)

            ast_compiler = _ASTCompiler(
                self._emitter, self._regs, trigger, sample_rate, self.BUS_KIND,
                frame=getattr(self, 'FRAME', None),
                personality=self,
                drdy_base_hz=getattr(measure_fn, "_drdy_base_hz", 0))
            ast_compiler.compile_function(measure_fn)

        # Each offset taken during emission moves to where the rewritten
        # program holds it.
        em = self._emitter
        bytecode = em.build(self._keep(probe_end, runs_once))
        probe_end, configure_end = em.placed(probe_end), em.placed(configure_end)
        for pe in self._patch_entries:
            pe.offset = em.placed(pe.offset)
        self._budget_spans = [(label, em.placed(start), em.placed(end))
                              for label, start, end in self._budget_spans]
        budget = self._budget_lines(probe_end, configure_end, len(bytecode))

        # Finalize patch map: build full value_map for each patch entry
        # by compiling the personality with each valid parameter value
        finalized_patches = self._finalize_patches(config)

        # Over the program cap the compile fails with the budget, never a
        # truncated program. An image the host runs has its own.
        cap = VM_HOST_PROGRAM_SIZE if model == ExecutionModel.SCHEDULE else VM_MAX_PROGRAM_SIZE
        if len(bytecode) > cap:
            report = "\n".join(f"  {label:<40} {size:>5} B"
                               for label, size in budget)
            raise CompileError(
                f"{cls.__name__}: {len(bytecode)} B of bytecode exceeds the "
                f"{cap} B VM program limit; the budget:\n"
                f"{report}")

        # Auto-declare the runtime `bus` parameter on every register personality from its
        # `BUSES` tuple; the first entry is the default. No bytecode is patched.
        # A cam personality binds the pod bus and carries no bus switch.
        if (self.BUS_KIND == BUS_REGISTER and 'bus' not in self._params
                and not runs_once):
            buses = getattr(self, 'BUSES', None)
            if not buses:
                raise CompileError(
                    f"{type(self).__name__}: BUSES class attribute is "
                    f"empty or missing. Declare which physical buses "
                    f"the sensor supports, e.g. BUSES = ('spi',) for a "
                    f"SPI-only part.")
            bus_values = []
            for name in buses:
                code = _BUS_NAME_TO_CODE.get(name.lower())
                if code is None:
                    raise CompileError(
                        f"{type(self).__name__}: BUSES contains unknown "
                        f"entry {name!r}. Valid entries: "
                        f"{sorted(_BUS_NAME_TO_CODE.keys())}")
                if code not in bus_values:
                    bus_values.append(code)
            default_bus = bus_values[0]
            # A `BUS = '<name>'` class attribute (the one-line Communication
            # Profile selector) overrides the BUSES-order default.
            declared = getattr(self, 'BUS', None)
            if declared is not None:
                code = _BUS_NAME_TO_CODE.get(str(declared).lower().strip())
                if code is None or code not in bus_values:
                    raise CompileError(
                        f"{type(self).__name__}: BUS = {declared!r} must name "
                        f"one of BUSES {buses}")
                default_bus = code
            current_bus = default_bus
            if 'bus' in config:
                raw = config['bus']
                if isinstance(raw, str):
                    raw = _BUS_NAME_TO_CODE.get(raw.lower().strip(), raw)
                if raw not in bus_values:
                    bus_labels = [_BUS_CODE_TO_NAME[c] for c in bus_values]
                    raise CompileError(
                        f"Parameter 'bus' = {config['bus']!r} not "
                        f"supported by {type(self).__name__}. "
                        f"Valid values: {bus_labels}")
                current_bus = raw
            self._params['bus'] = ParamDescriptor(
                name='bus', param_type='enum',
                values=bus_values,
                default=default_bus,
                current=current_bus,
                unit='',
                labels=tuple(_BUS_CODE_TO_NAME[c] for c in bus_values),
            )

        # Auto-inject a runtime `reset_active` parameter when the personality overrides
        # the mikroBUS reset polarity; the pod bus has no reset line.
        reset_active = str(getattr(self, 'RESET_ACTIVE', 'low')).lower().strip()
        if reset_active not in ('low', 'high'):
            raise CompileError(
                f"{type(self).__name__}: RESET_ACTIVE must be 'low' or "
                f"'high', got {getattr(self, 'RESET_ACTIVE')!r}")
        if (reset_active == 'high' and 'reset_active' not in self._params
                and not runs_once):
            self._params['reset_active'] = ParamDescriptor(
                name='reset_active', param_type='enum',
                values=[0, 1], default=1, current=1, unit='', labels=("low", "high"))

        # A sampling personality carries the stream row in standby, whatever the config says: a GATE
        # commit of it starts and parks the sampling. A cam personality's comes from its law family.
        if model == ExecutionModel.LOOP:
            if STREAM_ROW in self._params:
                raise CompileError(
                    f"{cls.__name__}: {STREAM_ROW!r} is the row the compiler adds, the "
                    f"GATE row that starts and parks the sampling; name the parameter "
                    f"otherwise")
            self._params[STREAM_ROW] = ParamDescriptor(
                name=STREAM_ROW, param_type='enum', values=[0, 1], default=0,
                current=0, unit='', kind='gate', labels=STREAM_LABELS)
            if len(self._params) > MAX_PARAMS:
                raise CompileError(
                    f"{cls.__name__}: {len(self._params)} parameters with the "
                    f"{STREAM_ROW!r} row the compiler adds, and an image carries "
                    f"{MAX_PARAMS} at most")

        who_am_i_values = [
            int(v) & 0xFF
            for v in getattr(cls, 'WHO_AM_I_VALUES', []) or []
        ][:16]
        skip_reason = getattr(cls, 'WHO_AM_I_SKIP_REASON', None)
        if skip_reason is not None:
            skip_reason = str(skip_reason).strip() or None
        # The WHO_AM_I rule applies only to register personalities that declare
        # WHO_AM_I_VALUES somewhere in their MRO; stream personalities have no probe.
        who_am_i_declared = any(
            'WHO_AM_I_VALUES' in c.__dict__ for c in cls.__mro__
        )
        if self.BUS_KIND == BUS_REGISTER and who_am_i_declared:
            if not who_am_i_values and not skip_reason:
                raise CompileError(
                    f"{cls.__name__}: WHO_AM_I_VALUES = [] requires a "
                    f"non-empty WHO_AM_I_SKIP_REASON attribute explaining "
                    f"why this personality opts out of the WHO_AM_I probe. "
                    f"Either declare a real WHO_AM_I check (`WHO_AM_I_REG`, "
                    f"`WHO_AM_I_VALUES`), define a synthetic `probe()` "
                    f"that reads any register and asserts a known "
                    f"reset-state value, or document the opt-out:\n"
                    f"  WHO_AM_I_SKIP_REASON = \"...\"")
            if who_am_i_values and skip_reason:
                raise CompileError(
                    f"{cls.__name__}: WHO_AM_I_SKIP_REASON is set but "
                    f"WHO_AM_I_VALUES is non-empty. The skip reason "
                    f"only applies when opting out "
                    f"(WHO_AM_I_VALUES = []). Remove "
                    f"WHO_AM_I_SKIP_REASON or empty WHO_AM_I_VALUES.")
        # A run/enum parameter that patches no bytecode is a no-op `set`.
        # Injected runtime parameters (bus, reset_active) are exempt.
        patched = {pe.param_name for pe in finalized_patches}
        for name, p in self._params.items():
            if (name in self._patch_accum and p.kind == "run"
                    and p.param_type == "enum" and name not in patched
                    and name not in self._params_used):
                raise CompileError(
                    f"parameter {name!r} is declared run/enum but patches no "
                    f"bytecode; a `set {name}` would re-run identical bytecode. "
                    f"Tag a write with param=({name!r}, ...), dispatch on it "
                    f"with select(), or remove the declaration.")

        # An apply parameter needs a runtime consumer: the PWM pair, an output field's scale_param, the
        # program, or the pod, which consumes a row of a standard id. Any other is a no-op set.
        apply_consumers = {"pwm_freq", "pwm_duty"}
        scale_refs = {f.get("scale_param") for f in self._output_fields
                      if f.get("scale_param")}
        for name, p in self._params.items():
            if (p.kind == "apply" and name not in apply_consumers
                    and name not in scale_refs and name not in self._params_used
                    and p.id not in POD_READ_IDS):
                raise CompileError(
                    f"parameter {name!r} is kind='apply' but nothing reads it at "
                    f"runtime (not PWM, not an output scale_param, not the "
                    f"program through param(), not a row the NXS Pod reads by its "
                    f"id); a `set {name}` would be a no-op. Use kind='run', or "
                    f"reference it.")

        output_fields = resolve_field_offsets(list(self._output_fields))
        params = list(self._params.values())
        trailer = self._trailer(model, params, output_fields)

        return CompiledDriver(
            bytecode=bytecode,
            sample_size=self._sample_size,
            name=cls.__name__,
            config=config,
            output_fields=output_fields,
            # A host image is run by nothing: its rows are its PARAMS record alone.
            params=params,
            patch_map=finalized_patches,
            who_am_i_reg=int(getattr(cls, 'WHO_AM_I_REG', 0) or 0),
            who_am_i_values=who_am_i_values,
            i2c_addrs=[
                int(a) & 0x7F
                for a in getattr(cls, 'I2C_ADDRS', []) or []
            ][:8],
            who_am_i_skip_reason=skip_reason,
            bus_config=self._build_bus_config(cls, config),
            model=model,
            budget=budget,
            probe_len=probe_end,
            probe_strength=probe_strength,
            probe_assertions=probe_assertions,
            trailer=trailer,
            run_bound_ms=self._bound.by_kind(),
        )

    def _keep(self, probe_end: int, runs_once: bool) -> Keep:
        """What the rewrite keeps and takes of the program: every patch site's
        instruction, the probe's end, the entry of a camera run past its probe,
        the values a run stages each parameter with, by its index (an enum's
        declared values, a range's from its low end to its high end, and for
        the part the pod stages from its probe, every part it names besides; a
        runner refuses any other), the bits a register read can set (the I²C
        profile's value width on an I²C bus, a byte on another), and whether
        the program runs once."""
        from nxs.records.fields import PART_PARAM, PARTS

        values: Dict[int, Sequence[int]] = {}
        for index, p in enumerate(self._params.values()):
            if p.param_type == "range":
                values[index] = range(int(p.values[0]), int(p.values[1]) + 1)
            else:
                parts = set(PARTS.values()) if p.name == PART_PARAM else set()
                values[index] = tuple(sorted({int(v) for v in p.values} | parts))
        width = self._read_width()
        return Keep(sites=tuple((pe.offset, pe.size) for pe in self._patch_entries),
                    probe_end=probe_end, values=values,
                    read_mask=(1 << 8 * width) - 1 if self.BUS_KIND == BUS_REGISTER else 0,
                    merge_sleeps=runs_once)

    def _trailer(self, model: int, params: list, output_fields: list) -> list:
        """The records the compiler writes: the IDENTITY head of every image
        but a cam personality's, whose facts file writes its own, the PARAMS
        rows and the PRESENTATION record of a sampling personality's whole
        table and of an NXS Hub or host program's public parameters, the OUTPUTS
        rows of a personality that declares output fields, the PORTS rows of
        every image, and the ENTRIES and VALUES rows of an NXS Hub program
        that offers ports and names its entries and its output values. A
        cam personality's other records come from its facts file at upload
        and precede these. Over `MAX_TRAILER_SIZE` the compile fails with
        each record's size."""
        from nxs.records.fields import RecordError

        name = type(self).__name__
        try:
            trailer = self._trailer_head(model, name)
            # A cam personality's rows are its law's, its facts file's records.
            rows = self._trailer_rows(model, params, name)
            trailer += _row_records(rows, name)
            trailer += _table_records(type(self), model, rows, params, output_fields, name)
            trailer += self._trailer_nxs_hub(model, params, name)
        except RecordError as exc:
            raise CompileError(str(exc)) from None
        _within_cap(trailer, name)
        return trailer

    def _trailer_head(self, model: int, name: str) -> list:
        """The IDENTITY head of every image but a cam personality's, whose facts file writes its own."""
        from nxs.records.fields import IDENTITY
        from nxs.records.identity import encode_identity_head

        if model != ExecutionModel.ENTRIES:
            return [(IDENTITY, encode_identity_head(self._identity(), f"{name} identity"))]
        return []

    def _trailer_rows(self, model: int, params: list, name: str) -> list:
        """The PARAMS rows of a sampling personality's whole table and of an NXS Hub or host program's public
        parameters with its own rows; none for any other image."""
        from nxs.records.parameters import click_rows

        if model == ExecutionModel.LOOP:
            return click_rows(params, name)
        if model == ExecutionModel.SCHEDULE:
            return click_rows([p for p in params if p.public] + list(self._rows.values()), name)
        return []

    def _trailer_nxs_hub(self, model: int, params: list, name: str) -> list:
        """The ENTRIES and VALUES rows of an NXS Hub program that offers ports and names its entries and its
        output values."""
        cls = type(self)
        records = []
        entries = dict(getattr(cls, "ENTRIES", None) or {})
        if model == ExecutionModel.SCHEDULE and entries and cls.PORTS:
            records.append(self._nxs_hub_entries(entries, name))
        return records + _value_records(cls, model, params, name)

    def _identity(self):
        """The IDENTITY head this image carries: the first address the class
        declares, else 0, under the names `_identity_names` gives."""
        from nxs.records.identity import IdentityHead

        addrs = getattr(type(self), "I2C_ADDRS", None) or []
        compatible, product = self._identity_names()
        return IdentityHead(address=int(addrs[0]) & 0x7F if addrs else 0,
                            compatible=compatible, product=product)

    def _identity_names(self) -> Tuple[str, str]:
        """`(compatible, product)` of the image: a click personality's
        compatible is its name and its product empty."""
        from nxs.personality.dsl.facts import personality_name

        return personality_name(type(self)), ""

    def _nxs_hub_entries(self, entries: Dict[str, int], name: str):
        """The ENTRIES record of an NXS Hub program's `ENTRIES`: a name for each
        value its `entry` parameter declares, one value per name. RecordError
        names the mismatch."""
        from nxs.records.fields import RecordError
        from nxs.records.graph import ENTRIES, encode_entries

        param = self._params.get("entry")
        if param is None:
            raise RecordError(f"{name}: ENTRIES names entries, and the program declares no "
                              f"'entry' parameter to select them")
        values = sorted(int(v) for v in entries.values())
        declared = [int(v) for v in param.values]
        if param.param_type == "range":
            declared = list(range(declared[0], declared[1] + 1))
        if values != sorted(declared):
            raise RecordError(f"{name}: ENTRIES names the entries {values}, and 'entry' takes "
                              f"{sorted(declared)}")
        return ENTRIES, encode_entries({int(v): str(k) for k, v in entries.items()},
                                       f"{name} entries")

    def _build_bus_config(self, cls, config: dict) -> Optional[list]:
        """Assemble the bus_config trailer: one register-access profile per
        entry in ``BUSES`` (from ``SPI_PROFILE`` / ``I2C_PROFILE`` or the
        conventional defaults). None for a stream personality."""
        if self.BUS_KIND == BUS_REGISTER:
            profiles = []
            seen = set()
            for name in getattr(cls, 'BUSES', ('i2c', 'spi')):
                key = str(name).lower()
                if key in seen:
                    continue
                seen.add(key)
                if key == 'i2c':
                    profiles.append(self._i2c_profile_dict(cls))
                elif key == 'spi':
                    profiles.append(self._spi_profile_dict(cls))
            return profiles or None
        return None

    @staticmethod
    def _spi_profile_dict(cls) -> dict:
        """One SPI register-access profile dict for the NXS trailer, from the
        personality's ``SPI_PROFILE`` descriptor (conventional wire-shape defaults
        when the personality declares none)."""
        prof = getattr(cls, 'SPI_PROFILE', None)
        if not isinstance(prof, SpiProfile):
            prof = SpiProfile()
        if prof.auto_inc == 'none':
            raise CompileError(
                "SpiProfile(auto_inc='none'): parts without auto-increment "
                "are not supported; use 'implicit' or 'msb'")
        max_hz = int(prof.max_hz) if prof.max_hz else 0
        spi_mode = (prof.mode & 0x03) | (0x04 if prof.bit_order == 'lsb' else 0)
        return {
            'kind': 'spi', 'max_hz': max_hz, 'spi_mode': spi_mode,
            'addr_bytes': prof.addr_bytes, 'rw_read_level': prof.rw_read_level,
            'dummy_bytes': prof.dummy_bytes, 'auto_inc': prof.auto_inc,
        }

    @staticmethod
    def _i2c_profile_dict(cls) -> dict:
        """One I²C register-access profile dict for the NXS trailer, from the
        personality's ``I2C_PROFILE`` descriptor (conventional defaults when the
        personality declares none)."""
        prof = getattr(cls, 'I2C_PROFILE', None)
        if not isinstance(prof, I2cProfile):
            prof = I2cProfile()
        if prof.pec == 'crc8':
            raise CompileError(
                "I2cProfile(pec='crc8'): SMBus PEC is not applied by "
                "firmware; a part needing it would run with no error "
                "checking, so it is rejected rather than silently dropped")
        if prof.auto_inc == 'none':
            raise CompileError(
                "I2cProfile(auto_inc='none'): parts without auto-increment "
                "are not supported; use 'implicit' or 'msb'")
        max_hz = int(prof.max_hz) if prof.max_hz else 0
        return {'kind': 'i2c', 'max_hz': max_hz,
                'auto_inc': prof.auto_inc, 'pec': prof.pec,
                'addr_bytes': prof.addr_bytes, 'data_width': prof.data_width,
                'byte_order': prof.byte_order}

    def _refuse_no_i2c_addrs(self):
        """Refuse a personality an NXS Pod binds at an I²C address that declares no `I2C_ADDRS`: a camera
        head, and a Click whose `BUSES` name I²C. The pod refuses a camera image that carries no address, and
        a Click on I²C with none binds no bus. A native head, an NXS Hub program the host runs and a Click on
        SPI or a stream declare none."""
        cls = type(self)
        if getattr(cls, 'I2C_ADDRS', None):
            return
        model = int(getattr(cls, 'EXECUTION_MODEL', ExecutionModel.LOOP))
        buses = {str(bus).lower() for bus in getattr(cls, 'BUSES', ()) or ()}
        if (self.BUS_KIND != BUS_REGISTER or 'i2c' not in buses or model == ExecutionModel.SCHEDULE
                or getattr(cls, 'NATIVE', False)):
            return
        raise CompileError(f"{cls.__name__}: declares no I2C_ADDRS, and an NXS Pod {self._i2c_addrs_step()}")

    def _i2c_addrs_step(self) -> str:
        """What a pod does with an I²C Click's address, and the declaration that gives one."""
        return ("binds an I2C Click only at an address its image carries: declare each address its straps "
                "select, I2C_ADDRS = [0x68, 0x69], or BUSES = ('spi',) for a part on SPI alone")

    def _companion_addr(self, dev, lineno=None):
        """Resolve a `dev=` name to its declared companion address; an unknown
        name is a CompileError."""
        companions = getattr(type(self), 'I2C_COMPANIONS', None) or {}
        spec = companions.get(dev)
        if spec is None:
            where = f" (line {lineno})" if lineno else ""
            raise CompileError(
                f"dev={dev!r} names no declared companion{where}; "
                f"I2C_COMPANIONS declares {sorted(companions) or 'none'}.")
        return int(spec['addr'])

    def _validate_companions(self):
        """Structural checks on ``I2C_COMPANIONS``: the personality must be I2C-only,
        and each companion needs an identity anchor or a documented skip."""
        companions = getattr(type(self), 'I2C_COMPANIONS', None) or {}
        if not companions:
            return
        name = type(self).__name__
        if tuple(getattr(self, 'BUSES', ())) != ('i2c',):
            raise CompileError(
                f"{name}: I2C_COMPANIONS requires BUSES = ('i2c',) — a "
                f"non-I2C bind cannot retarget a slave address.")
        primaries = set(getattr(type(self), 'I2C_ADDRS', None) or [])
        for dev, spec in companions.items():
            if not isinstance(dev, str) or not dev.isidentifier():
                raise CompileError(
                    f"{name}: companion name {dev!r} must be an identifier.")
            if not isinstance(spec, dict):
                raise CompileError(
                    f"{name}: I2C_COMPANIONS[{dev!r}] must be a dict with "
                    f"'addr' and identity fields.")
            addr = spec.get('addr')
            if not isinstance(addr, int) or not 1 <= addr <= 0x7F:
                raise CompileError(
                    f"{name}: companion {dev!r} addr must be a 7-bit I2C "
                    f"address (1..0x7F), got {addr!r}.")
            if addr in primaries:
                raise CompileError(
                    f"{name}: companion {dev!r} addr 0x{addr:02X} is also a "
                    f"primary strap candidate in I2C_ADDRS — a companion is "
                    f"a different die, not a strap alternative.")
            values = list(spec.get('who_am_i_values') or [])
            if values:
                wai_reg = spec.get('who_am_i_reg')
                if not isinstance(wai_reg, int) or not 0 <= wai_reg <= 0xFF:
                    raise CompileError(
                        f"{name}: companion {dev!r} who_am_i_reg must be "
                        f"0..0xFF, got {wai_reg!r}.")
                for v in values:
                    if not isinstance(v, int) or not 0 <= v <= 0xFF:
                        raise CompileError(
                            f"{name}: companion {dev!r} who_am_i value {v!r} "
                            f"doesn't fit in a byte (OP_REG_READ is 8-bit).")
            elif not spec.get('who_am_i_skip_reason'):
                raise CompileError(
                    f"{name}: companion {dev!r} declares no who_am_i_values "
                    f"and no who_am_i_skip_reason — same audit contract as "
                    f"the primary's WHO_AM_I_SKIP_REASON.")

    def _finalize_patches(self, config: dict) -> List[PatchEntry]:
        """Build complete value maps by compiling with each parameter value."""
        if not self._patch_entries:
            return []

        # Group sites per parameter. A direct REG_WRITE clobbers, so two parameters
        # can't share a register; RMW sites pass reg=None and skip that check.
        sites_by_param: Dict[str, List[PatchEntry]] = {}
        reg_owner: Dict[int, str] = {}
        for entry in self._patch_entries:
            lst = sites_by_param.setdefault(entry.param_name, [])
            if any(s.offset == entry.offset for s in lst):
                continue  # same site re-recorded
            if entry.reg is not None:
                owner = reg_owner.get(entry.reg)
                if owner is not None and owner != entry.param_name:
                    raise CompileError(
                        f"parameters {owner!r} and {entry.param_name!r} both patch "
                        f"register 0x{entry.reg:02X}; a shared register can't be "
                        f"driven by two parameters — compose it from one parameter.")
                reg_owner[entry.reg] = entry.param_name
            lst.append(PatchEntry(
                offset=entry.offset,
                param_name=entry.param_name,
                value_map=dict(entry.value_map),  # keep a pre-filled map (poll rate)
                reg=entry.reg,
                size=entry.size,
            ))

        for param_name, lst in sites_by_param.items():
            if len(lst) > MAX_PATCH_SITES:
                raise CompileError(
                    f"parameter {param_name!r} patches {len(lst)} bytecode sites; "
                    f"the image carries at most {MAX_PATCH_SITES} per parameter.")

        # For each declared parameter, compile with each valid value to get the
        # patch byte at every one of the parameter's sites.
        for param_name, param in self._params.items():
            if param_name not in sites_by_param:
                continue
            if param.param_type != "enum":
                continue

            sites = sites_by_param[param_name]
            if all(s.value_map for s in sites):
                continue  # already built directly (poll-rate SLEEP_MS patch)
            # The re-trace runs from a fresh emitter, so its offsets differ in
            # absolute value but keep emission order; map records by rank.
            ordered_sites = sorted(sites, key=lambda s: s.offset)
            ref_offsets = None
            for val in param.values:
                alt_config = dict(config)
                alt_config[param_name] = val
                # Mini-compile: re-trace configure() with this value, keeping
                # patches for this parameter only.
                orig_bound = self._bound
                self._bound = _Bound()
                alt_emitter = self._new_emitter()
                alt_regs = _RegAlloc()
                alt_patches: List[tuple] = []
                alt_records_target = param_name

                def _alt_recorder(pn, cv, bv, off, size=1, reg=None,
                                  _target=alt_records_target):
                    if pn == _target:
                        alt_patches.append((cv, bv, off))

                # Swap emitter/regs, the config, and the patch recorder pointer.
                orig_em = self._emitter
                orig_regs_obj = self._regs
                orig_params = self._params
                orig_rows = self._rows
                orig_accum = self._patch_accum
                orig_fields = self._output_fields
                orig_recorder = self._patch_recorder_fn
                orig_read_responses = self._read_responses
                orig_config = self._config
                orig_spans = self._budget_spans
                orig_work = self._work

                self._emitter = alt_emitter
                self._regs = alt_regs
                self._params = {}
                self._rows = {}
                self._patch_accum = {}
                self._output_fields = []
                self._patch_recorder_fn = _alt_recorder
                self._config = alt_config
                self._budget_spans = []
                self._work = _WorkAlloc(_ASTCompiler.VM_WORK_BUF_SIZE)
                # Refill read-response queue from the personality's template
                # so probe() reads the declared WHO_AM_I etc. again.
                self._read_responses = {
                    reg: list(vals)
                    for reg, vals in self._read_responses_template.items()
                }

                try:
                    if hasattr(self, "probe"):
                        self._trace_phase = "probe"
                        self.probe()
                    if hasattr(self, "configure"):
                        self._trace_phase = "configure"
                        self._bound.end_probe()
                        self.configure(alt_config)
                    self._trace_phase = None
                finally:
                    self._emitter = orig_em
                    self._regs = orig_regs_obj
                    self._params = orig_params
                    self._rows = orig_rows
                    self._patch_accum = orig_accum
                    self._output_fields = orig_fields
                    self._patch_recorder_fn = orig_recorder
                    self._read_responses = orig_read_responses
                    self._config = orig_config
                    self._budget_spans = orig_spans
                    self._bound = orig_bound
                    self._work = orig_work

                # Records for this value, in emission order (re-trace offset).
                recs = sorted(((bv, off) for cv, bv, off in alt_patches
                               if cv == val), key=lambda r: r[1])
                # One record per site; a mismatch means the tagged write is
                # conditional on the value.
                if len(recs) != len(ordered_sites):
                    raise CompileError(
                        f"parameter {param_name!r} value {val!r} produces "
                        f"{len(recs)} patch record(s) but the parameter has "
                        f"{len(ordered_sites)} site(s); tag a write that runs "
                        f"for every value.")
                # Re-trace offsets must be identical across values; a moving
                # shape means value-dependent bytecode the sites can't track.
                these_offsets = tuple(off for _bv, off in recs)
                if ref_offsets is None:
                    ref_offsets = these_offsets
                elif these_offsets != ref_offsets:
                    raise CompileError(
                        f"parameter {param_name!r} patch sites move between values "
                        f"({list(ref_offsets)} vs {list(these_offsets)}); "
                        f"configure() must emit the same bytecode shape for "
                        f"every value of a patched parameter.")
                for site, (bv, _off) in zip(ordered_sites, recs):
                    site.value_map[val] = bv

        # Flatten: sites ordered by offset within each parameter (matches the
        # deterministic wire order in image._write_param).
        result: List[PatchEntry] = []
        for lst in sites_by_param.values():
            result.extend(sorted(lst, key=lambda s: s.offset))
        return result


def _row_records(rows: list, name: str) -> list:
    """The PARAMS record of `rows`, the value lists of its rows and its PRESENTATION record; none for no
    rows."""
    from nxs.records.fields import PARAMS, PRESENTATION
    from nxs.records.parameters import encode_presentation_rows, encode_rows, row_value_records

    if not rows:
        return []
    return [(PARAMS, encode_rows(rows, f"{name} parameters")), *row_value_records(rows, f"{name} parameters"),
            (PRESENTATION, encode_presentation_rows(rows, f"{name} parameters"))]


def _table_records(cls, model: int, rows: list, params: list, output_fields: list, name: str) -> list:
    """The OUTPUTS rows of a personality that declares output fields, the PORTS rows of every image, the
    instance calibration of a sampling personality with a mount orientation, and the MODEL it runs."""
    from nxs.personality.records_calibration import IMU, INSTANCE_CAL, encode_instance_cal
    from nxs.personality.records_model import encode_model
    from nxs.records.output_rows import encode_outputs, field_rows
    from nxs.records.fields import MODEL, OUTPUTS, PORTS
    from nxs.records.ports import encode_ports

    records = []
    if output_fields:
        records.append((OUTPUTS, encode_outputs(field_rows(output_fields, params), f"{name} outputs")))
    records.append((PORTS, encode_ports(tuple(cls.PORTS), f"{name} ports")))
    if model == ExecutionModel.LOOP and any(row.id == NxsMap.ParamId.MOUNT_ORIENTATION for row in rows):
        records.append((INSTANCE_CAL, encode_instance_cal(IMU, f"{name} calibration")))
    if cls.MODEL is not None:
        records.append((MODEL, encode_model(cls.MODEL, f"{name} model")))
    return records


def _value_records(cls, model: int, params: list, name: str) -> list:
    """The VALUES record of an NXS Hub program that offers ports and names its output values."""
    values = tuple(getattr(cls, "VALUES", None) or ())
    if model == ExecutionModel.SCHEDULE and values and cls.PORTS:
        from nxs.records import values as rs

        return [(rs.VALUES, rs.encode_values(rs.declared(values, params, f"{name} values"), f"{name} values"))]
    return []


def _within_cap(trailer: list, name: str) -> None:
    """CompileError, with each record's size, for a trailer past `MAX_TRAILER_SIZE`."""
    size = 1 + sum(3 + len(payload) for _, payload in trailer)
    if size > MAX_TRAILER_SIZE:
        records = NxsDriverImage.TrailerRecord._NAMES
        raise CompileError(
            f"{name}: a {size} B descriptor trailer, past the {MAX_TRAILER_SIZE} B "
            f"limit: " + ", ".join(f"{records[t]} {len(p)} B" for t, p in trailer))
