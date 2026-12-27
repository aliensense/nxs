# AUTO-GENERATED from constants/*.yaml. DO NOT EDIT BY HAND.
# CI regenerates this on every build via
# `python3 scripts/generate-constants.py constants/`.

# ruff: noqa: E501

# The product version: the wheel and the firmware of a release carry it.
NXS_VERSION = "1.4.0"


class NxsRegisters:

    class Reg:
        """
        I²C-target register map addresses.

        The register map is a 256-byte flat space indexed by u8. `Reg::*`
        are the named slots for VM status, command dispatch, driver
        metadata, and the per-descriptor window. Unary `+Reg::X` yields
        the underlying `uint8_t` for index math; comparison overloads let
        callers write `addr == Reg::CMD` without explicit casts on the
        I²C-ingress path that receives raw bytes from the wire.

        The selected-descriptor window (0xC0..0xE9) is an overlay: the
        last selector written — `PARAM_SELECT`, `OUTPUT_SELECT`, or
        `DRIVER_SELECT` — decides whether it exposes a parameter
        descriptor, an output descriptor, or the driver identity.
        `SEL_NAME*`, `SEL_TYPE`, and `SEL_UNIT*` mean the same in the
        param and output views; the `SEL_PARAM_*` and `SEL_OUTPUT_*`
        slots share addresses but are view-specific. The window starts
        at 0xC0 because `SAMPLE_DATA` spans 128 B (matching
        `vm::VM_SAMPLE_BUF_SIZE`). A parameter's value set is paged, not
        windowed: write an index to `SEL_VALUE_INDEX` and read the u32
        at `SEL_VALUE` — 5 bytes serving up to `vm::MAX_PARAM_VALUES`
        values. The driver view serves the loaded driver's name through
        `SEL_NAME_LEN`/`SEL_NAME` (there is no fixed driver-name window;
        a name is per-driver state, not a device-wide cell).

        `SERIAL` (0xF0..0xFB): a read-only 12-byte chip-UID96 window.
        `FW_VERSION_MAJOR`/`FW_VERSION_MINOR` (0xFC..0xFD): the running
        firmware version, mirroring Cyphal's `GetInfo.software_version`.

        A fixed `Reg::*` address is earned only by a device-wide cell every
        host must reach without a driver loaded (`DECIMATION`, `CMD`, the DFU
        window). Per-block and per-descriptor cells are name-addressed through
        the `PARAM_SELECT` window here and `register.Access` over Cyphal, so a
        processing block adds a name, never a new fixed slot — the flat
        256-byte space is the scarce resource that rule protects.
        """
        WHO_AM_I = 0
        STATUS = 1  # bits: SAMPLE_READY / ERROR / RUNNING.
        VM_STATE = 2  # VmState enum.
        ERROR_CODE = 3  # VM error byte synced from `vm_status`: 0 when the VM is healthy, otherwise the operand of the `OP_ERROR` that faulted (`constants/op_error.yaml` names the compiler-emitted values; a driver may raise its own). Every other VM fault leaves it 0 and reports through `VM_STATE`. Host command and DFU results report in `CMD_ERROR` instead.
        SAMPLE_COUNT_LO = 4
        SAMPLE_COUNT_HI = 5
        SAMPLE_SIZE = 6
        NUM_PARAMS = 7
        NUM_OUTPUTS = 8
        DRIVER_NAME_LEN = 9
        STORE_COUNT = 10  # populated slots in the driver store.
        ACTIVE_SLOT = 11  # 0xFF = transient (RAM-only) driver.
        RUNNER_STATE = 12  # RunnerState enum.
        PROBE_RETRIES = 13  # Failed probe attempts since the personality last started, wrapping.
        DECIMATION_LO = 14  # sample decimation factor LE (0=off, 1=every sample, N=every Nth).
        DECIMATION_HI = 15
        CMD = 16  # Single-byte Cmd dispatch. Bit 0x80 is the optional doorbell — host may write `(opcode | 0x80)` to disambiguate `Cmd::LOAD` (opcode 0) from "no command pending". Firmware masks the high bit before dispatch.
        PROGRAM_SIZE_LO = 17  # Bytecode image size, LE low byte. A 2-byte announce opens the upload session: it requires `XFER_TYPE = 0` and no live session, arms `CMD_ERR_PENDING`, and resolves 0 (session open) or EBUSY / EPROTO / EFBIG — the host reads that edge before streaming a single chunk.
        PROGRAM_SIZE_HI = 18
        PARAM_SELECT = 19  # Chooses which param descriptor is exposed. Under the peek view of a camera slot it selects the run parameter `PARAM_SET_VALUE` stages, and the view stays.
        PARAM_SET_VALUE = 20  # 4 bytes (u32 LE): sets the selected parameter of the loaded driver. Under the peek view of a camera slot (`Cmd::PEEK_SLOT` on it, `DRIVER_SELECT` echoing `DRIVER_VIEW_PEEK`) it stages the value for that slot's next `Cmd::CAM_RUN` instead: nothing is patched, the stage holds one value per parameter (eight entries), and reading the window returns the staged value, else the value the slot's last completed run ended with, else the slot's compiled default. The stage is dropped when a different slot is peeked and consumed by the run.
        STORE_SELECT = 24  # Slot for SAVE / DELETE. Under `XFER_TYPE = CALIB` it doubles as the read-back page index: the `PROGRAM_DATA` window then serves calibration-record bytes [page*32 .. page*32+31] of the live record. Under `XFER_TYPE = PERSONALITY_INFO` it is `slot << 5 | page` of the descriptor trailer served (under `PERSONALITY_INFO_HI` the same select names page 32 + page), and the write is async like a command: `CMD_ERROR` reads `CMD_ERR_PENDING` until the page is staged, then 0, ENOENT (empty slot), ENOEXEC (a driver slot), or ENODEV (no camera backend). For `Cmd::CAM_RUN` it is the slot to run.
        PROTO_VERSION = 25  # Read-only. Version of the register-map contract (currently `PROTO_VERSION_VALUE`).
        XFER_TYPE = 26  # Selects the consumer of `PROGRAM_DATA` writes: 0 = VM bytecode (default; NXS upload), 1 = DFU image bytes (forwarded to the DFU sink), 2 = config record (identity commissioning; `PROGRAM_DATA` carries a `CONFIG_RECORD_SIZE`-byte record and `Cmd::STORE_PERSIST` commits it), 3 = time-sync record (a `TIME_SYNC_RECORD_SIZE`-byte volatile record applied as its 20th byte lands; never persisted), 4 = calibration record (168 bytes staged in 32-byte chunks, applied by `Cmd::CALIB_APPLY`), 5 = build identity (read-only `git describe` string, `BUILD_INFO_SIZE` bytes), 6 = personality info (read-only: the descriptor trailer of the camera personality in slot `STORE_SELECT >> 5`, page `STORE_SELECT & 0x1F`, 32 bytes per page), 7 = personality info, second bank (the same select names page 32 + `STORE_SELECT & 0x1F`; the two banks cover a 2048-byte trailer). The `_regs[PROGRAM_DATA..]` window mirrors the current record for read-back in modes 2 and 3; modes 4 to 7 serve their record through the same window page-by-page via `STORE_SELECT`. A write during a live transfer session (an open upload or DFU push) is refused silently — the mode does not move, and the writer detects refusal by reading it back; sessions end at their terminator (`Cmd::LOAD`, `DFU_FINISH`), by `Cmd::XFER_ABORT`, or after `XFER_SESSION_STALE_MS` of holder silence.
        XFER_PHASE = 27  # Read-only transfer phase. During a DFU it is a `DfuPhase` the master polls to pace `DFU_BEGIN`'s erase and detect a rejected write (detail in `CMD_ERROR`). While an on-device calibration procedure runs (started by `Cmd::CAL_GYRO`/`CAL_MAG_START`) it is the `Calibration.CalState` (0 idle, 1 gyro-wait-still, 2 gyro-averaging, 3 mag-collect); the procedure completes when it returns to idle, its verdict in `CMD_ERROR`. DFU and calibration never run at once — a procedure claims the transfer session when its start command is accepted (`Cmd::CAL_GYRO`/`CAL_MAG_START` and their Cyphal equivalents answer `EBUSY` when a contender holds it) and releases it on the edge back to idle, so the contender's gate refuses the overlap. While a camera run is live (`Cmd::CAM_RUN` claims the session the same way) it mirrors `CAM_STATE`: the `Personality.CamRunState` LOADING, PROBING, CONFIGURING, then the terminal DONE / PROBE_FAILED / FAULTED / ABORTED, on whose edge the session releases with the verdict in `CMD_ERROR`. IDLE when nothing is active.
        XFER_ACK = 28  # Read-only single-byte progress counter, untearable under an I²C poll. During a DFU it is the accepted-chunk counter (mod 256): 0 after `DFU_BEGIN`, +1 per committed `PROGRAM_DATA` chunk; the master paces its push on it. While a calibration procedure runs it is the detail: gyro percent averaged, or mag rotation coverage on a 0-14 scale, where 12 is the stopping point at which a host asks the solve (which can still answer EAGAIN and keep the collection open). While a camera run is live it is the low byte of the camera VM's program counter.
        CMD_ERROR = 29  # Read-only result of the most recent host command op: 0 = OK, otherwise the positive errno value. Owned by the command-dispatch path and, while it holds the transfer session, a completing calibration procedure — the `vm_status` heartbeat never writes it, the DFU data path never zeroes it, and a bystander's refused `XFER_TYPE` write is silent — so a pending result cannot be clobbered — with one narrow exception: a command *refused* EBUSY under a held calibration session latches here, and the procedure's verdict landing in the same ~100 ms comm pass overwrites it, reading as the procedure's outcome rather than the refusal (and `ERROR_CODE` stays with VM health). The async ops — `LOAD`, store SAVE / CLEAR_STORE / STORE_PERSIST / PEEK_SLOT, `DFU_BEGIN`, `XFER_ABORT`, the camera ops `CAM_RUN` / `CAM_ABORT`, a `STORE_SELECT` write under `XFER_TYPE = PERSONALITY_INFO`, and a `PROGRAM_SIZE` announce — read `CMD_ERR_PENDING` from enqueue until the deferred handler resolves them; a host polls its own edge. Refusals resolve here too: EBUSY (a transfer session is live), EPROTO (wrong mode for the op), EFBIG (announce exceeds staging), ENODATA (`LOAD` on a short stage), ENOEXEC (`LOAD` parse failure), EAGAIN (the command queue was full and the op was dropped before dispatch — retry).
        DESCRIPTOR_EPOCH = 30  # Read-only descriptor-set generation: 0 until the first driver load, then 1..255 (wrapping past 0), bumped on every driver (re)load. A host caches descriptors against this and re-reads when it changes.
        OUTPUT_SELECT = 31  # Writable. Chooses which output descriptor the SEL window exposes — and switches the window to the output view.
        PROGRAM_DATA = 32  # 32-byte incoming-bytecode window.
        SAMPLE_DATA = 64  # 128-byte latest-sample record window (0x40..0xBF): `latch_time_us u64 | timestamp_us u64 | seq u16 | data[SAMPLE_SIZE]`, all little-endian (offsets `SAMPLE_RECORD_*`). One latched read returns a coherent record; `latch_time_us` is stamped by the I²C target at first byte, so every poll doubles as a two-way time-sync observation. A 2-byte cursor (u16 LE) written after the register pointer, in the transaction that then reads, serves a burst of queued records instead (`SAMPLE_BURST_*`): the records from that FIFO index on, everything before it released.
        SEL_NAME_LEN = 192
        SEL_NAME = 193  # 16 bytes. Driver view: the loaded driver's name.
        SEL_TYPE = 209  # Param view: bits[3:0] param_type (0 = enum, 1 = range), bit[4] set for a parameter of `ParamKind` APPLY, which takes effect in place, and clear for every other kind. Output view: NXS field_type code. Peek view: the slot's `ExecutionModel` (0 a loop, 1 phases).
        SEL_PARAM_DEFAULT = 210  # Param view: 4 bytes (u32 LE).
        SEL_DRIVER_NUM_PARAMS = 211  # Driver/peek view: declared parameter count.
        SEL_DRIVER_NUM_OUTPUTS = 212  # Driver/peek view: declared output count.
        SEL_DRIVER_SLOT = 213  # Peek view: the peeked slot; 0xFF in the live driver view.
        SEL_PARAM_CURRENT = 214  # Param view: 4 bytes (u32 LE).
        SEL_DRIVER_I2C_ADDR = 215  # Peek view: latched mikroBUS I2C address of the active driver (0 = none / stored slot).
        SEL_PARAM_NUM_VALS = 218
        SEL_OUTPUT_SCALE = 210  # Output view: 4 bytes (f32 LE) — the effective scale; full-precision f64 descriptors are served over Cyphal GetOutputInfo.
        SEL_OUTPUT_OFFSET = 214  # Output view: 4 bytes (f32 LE).
        SEL_OUTPUT_BYTE_ORDER = 218  # Output view: sample-data endianness: 0 = big, 1 = little.
        SEL_UNIT_LEN = 219
        SEL_UNIT = 220  # 8 bytes.
        SEL_VALUE_INDEX = 228  # Param view, writable: which declared value `SEL_VALUE` exposes (0..num_values-1). Resets to 0 on `PARAM_SELECT`. In the diag view: which `DiagCounter` `SEL_VALUE` exposes; in the device-parameter view: which `DeviceParam`. Resets to 0 on entering either view.
        SEL_OUTPUT_SEMANTIC = 228  # Output view: semantic category code (0 = generic).
        SEL_VALUE = 229  # Param view: 4 bytes (u32 LE) — values[SEL_VALUE_INDEX]. Diag view: the selected fault counter, u16 zero-extended to u32 LE. Device-parameter view: the selected parameter's value in effect. An out-of-range index reads 0 in every view.
        SEL_OUTPUT_COUNT = 229  # Output view: 2 bytes (u16 LE) — string payload width, 0 for numeric fields.
        SEL_OUTPUT_AT = 231  # Output view: the field's byte position within the sample (gaps are legal).
        DRIVER_SELECT = 233  # Writable. Writing `DRIVER_VIEW_DIAG` switches the SEL window to the diag view (fault counters via `SEL_VALUE_INDEX`/`SEL_VALUE`, indices in `DiagCounter`); writing `DRIVER_VIEW_DEVICE` switches it to the device-parameter view (`SEL_VALUE_INDEX` picks a `DeviceParam`, `PARAM_SET_VALUE` reads and writes its setting, `SEL_VALUE` serves the value in effect); any other write switches to the driver view (name via SEL_NAME_LEN/SEL_NAME). Echoes 1 in the live driver view, `DRIVER_VIEW_PEEK` after Cmd::PEEK_SLOT, `DRIVER_VIEW_DIAG` in the diag view, and `DRIVER_VIEW_DEVICE` in the device-parameter view.
        DECIMATION_SELECT = 234  # Writable per-subject decimation selector: a SubjectBucket value (0..NUM_SUBJECT_BUCKETS-1). Commit is deferred — the host polls until the register echoes the written value; an out-of-range or unbound select echoes `SELECTOR_INACTIVE`. Selecting repaints `DECIMATION_VALUE` with that subject's live factor.
        DECIMATION_VALUE = 235  # 2 bytes (u16 LE), read/write: the selected subject's decimation factor (0 = off, 1 = every device-output sample, N = every Nth), thinning only the Cyphal SI fan-out — the register mirror of `aliensense.nxs.decimation.<subject>`. Both bytes must be written in one transaction. Volatile until `Cmd::STORE_PERSIST` snapshots the live factors.
        CAN_TERM = 237  # RW CAN split-termination selection: 0 = off (the uncommissioned default), 1 = on, 0xFF = revert to the default. A write stages the persisted selection (committed by `Cmd::STORE_PERSIST` / a Cyphal Save) and the comm loop live-applies it on boards with the termination pin; an unsaved change reverts at reboot. Reads mirror the effective state (0 or 1); an out-of-vocabulary write is ignored.
        CAM_STATE = 238  # Read-only `Personality.CamRunState` of the camera run: IDLE until the first `Cmd::CAM_RUN`, then LOADING, PROBING, CONFIGURING, and a terminal DONE / PROBE_FAILED / FAULTED / ABORTED that stands until the next run. Live single-byte state, untearable under an I²C poll.
        CAM_ERROR = 239  # Read-only positive errno of the last camera run's terminal state: 0 after DONE, the probe errno after PROBE_FAILED, ETIMEDOUT / EIO after FAULTED, ECANCELED after ABORTED. The same value `CMD_ERROR` carries on the terminal edge; this one stays readable after the session is released.
        SERIAL = 240  # Read-only 12-byte chip UID96 (STM32 unique ID), MSB-first, app-injected. 0 until set.
        FW_VERSION_MAJOR = 252  # Read-only firmware version major, app-injected from the build's VERSION file — the same value Cyphal serves in `GetInfo.software_version`. 0 until seeded.
        FW_VERSION_MINOR = 253  # Read-only firmware version minor. 0xFE is reserved for a future patch byte.

        _NAMES = {
            0: 'WHO_AM_I',
            1: 'STATUS',
            2: 'VM_STATE',
            3: 'ERROR_CODE',
            4: 'SAMPLE_COUNT_LO',
            5: 'SAMPLE_COUNT_HI',
            6: 'SAMPLE_SIZE',
            7: 'NUM_PARAMS',
            8: 'NUM_OUTPUTS',
            9: 'DRIVER_NAME_LEN',
            10: 'STORE_COUNT',
            11: 'ACTIVE_SLOT',
            12: 'RUNNER_STATE',
            13: 'PROBE_RETRIES',
            14: 'DECIMATION_LO',
            15: 'DECIMATION_HI',
            16: 'CMD',
            17: 'PROGRAM_SIZE_LO',
            18: 'PROGRAM_SIZE_HI',
            19: 'PARAM_SELECT',
            20: 'PARAM_SET_VALUE',
            24: 'STORE_SELECT',
            25: 'PROTO_VERSION',
            26: 'XFER_TYPE',
            27: 'XFER_PHASE',
            28: 'XFER_ACK',
            29: 'CMD_ERROR',
            30: 'DESCRIPTOR_EPOCH',
            31: 'OUTPUT_SELECT',
            32: 'PROGRAM_DATA',
            64: 'SAMPLE_DATA',
            192: 'SEL_NAME_LEN',
            193: 'SEL_NAME',
            209: 'SEL_TYPE',
            210: 'SEL_PARAM_DEFAULT',
            211: 'SEL_DRIVER_NUM_PARAMS',
            212: 'SEL_DRIVER_NUM_OUTPUTS',
            213: 'SEL_DRIVER_SLOT',
            214: 'SEL_PARAM_CURRENT',
            215: 'SEL_DRIVER_I2C_ADDR',
            218: 'SEL_PARAM_NUM_VALS',
            219: 'SEL_UNIT_LEN',
            220: 'SEL_UNIT',
            228: 'SEL_VALUE_INDEX',
            229: 'SEL_VALUE',
            231: 'SEL_OUTPUT_AT',
            233: 'DRIVER_SELECT',
            234: 'DECIMATION_SELECT',
            235: 'DECIMATION_VALUE',
            237: 'CAN_TERM',
            238: 'CAM_STATE',
            239: 'CAM_ERROR',
            240: 'SERIAL',
            252: 'FW_VERSION_MAJOR',
            253: 'FW_VERSION_MINOR',
        }

    class Cmd:
        """
        Command codes written to `Reg::CMD`.
        """
        LOAD = 0  # Parse and activate the staged bytecode as the loaded driver (does not run it). Ends the upload session. Async like SAVE: arms `CMD_ERR_PENDING`, then `CMD_ERROR` reads 0 (driver staged) or +errno — ENODATA when the stage is shorter than the announce (look at the transport), ENOEXEC when the bytes are not a valid driver image (stale wheel, corruption — detail in the device log). "Uploaded" on the host means the device confirmed the parse.
        RUN = 1
        STOP = 2
        RESET = 3
        SAVE = 4  # Save RAM image → store[STORE_SELECT].
        CLEAR_STORE = 6  # Wipe all stored drivers.
        DFU_BEGIN = 8  # Erase the secondary slot and open a DFU staging session.
        DFU_FINISH = 9  # Close the session, mark the swap pending, reboot to apply.
        REBOOT = 10  # Reboot the device (a pending swap applies on next boot).
        STORE_PERSIST = 11  # Validate the staged identity config (the `CONFIG_RECORD_SIZE`-byte record written to `PROGRAM_DATA` under `XFER_TYPE = CONFIG`) and commit it to NVS, together with the live decimation state and the running calibration record. Refuses EPROTO with no live stage — a host persisting a solve wants `Cmd::CALIB_PERSIST`. Async like SAVE: arms `CMD_ERR_PENDING`, then `CMD_ERROR` reads 0 (committed) or a positive errno (e.g. EINVAL for an out-of-range address). Identity changes take effect at the next reboot.
        IDENTIFY = 12  # Hold the status LED lit (~10 s) so an operator can physically locate the pod.
        PEEK_SLOT = 13  # Peek store[STORE_SELECT] without loading it (STORE_SELECT = 0xFF peeks the active driver). Async like SAVE: arms `CMD_ERR_PENDING`, then `CMD_ERROR` reads 0 (peek view valid) or +errno — ENOENT empty/out-of-range slot, EBADF corrupt image, ENOTSUP foreign image version. On success the SEL window switches to the peek view: name via `SEL_NAME_LEN`/`SEL_NAME`, counts via `SEL_DRIVER_NUM_PARAMS`/`SEL_DRIVER_NUM_OUTPUTS`, `SEL_DRIVER_SLOT` echoes the peeked slot, `SEL_TYPE` the image kind (driver or camera), `SEL_DRIVER_I2C_ADDR` the latched mikroBUS address (0 unless peeking the active driver), and `DRIVER_SELECT` echoes `DRIVER_VIEW_PEEK`. The view is a snapshot — re-issue after store mutations. Peeking a camera slot also arms its run-parameter stage (`PARAM_SELECT` / `PARAM_SET_VALUE`); peeking a different slot drops the stage.
        ENTER_RECOVERY = 14  # Arm the MCUboot serial-recovery flag and cold-reset into it. The device then holds in the bootloader until a host completes an mcumgr image upload — there is no timed window to catch. Arms `CMD_ERR_PENDING`: on success the sentinel stays pending until the reset drops the bus (the NACK is the acknowledgement); a failed flag write leaves the device in the application and resolves it to the positive errno. Dispatched independently of the VM handler, like `REBOOT`, so it works on a device whose driver never loaded. The Cyphal equivalent is the `ENTER_RECOVERY` (0xA008) ExecuteCommand.
        XFER_ABORT = 15  # Deliberately close the open transfer session (bytecode upload or DFU push) and cancel any calibration procedure in progress, whichever transport started it. A cancelled procedure applies nothing; the previous record stays, and the engine's verdict (ECANCELED, visible in the Cyphal progress register) is consumed on this bus by the abort's own acknowledgement. `Cmd::CAL_MAG_STOP` is the other way out of a collection and it solves and applies, so it cannot express a cancel. Arms `CMD_ERR_PENDING`; resolves 0 when something was released, ENOENT when there was nothing to do. The abort path for a host giving up mid-transfer — a crashed host needs nothing: an idle session is reclaimable by the next contender after `XFER_SESSION_STALE_MS`.
        CALIB_APPLY = 16  # Validate the staged calibration record (168 bytes written to `PROGRAM_DATA` under `XFER_TYPE = CALIB`) and apply it to the running state; `Cmd::CALIB_PERSIST` persists it. Async like SAVE: arms `CMD_ERR_PENDING`, then `CMD_ERROR` reads 0 (applied), EBUSY while a DFU or a running procedure holds the status registers, or a positive errno (EINVAL for a malformed record).
        CAL_GYRO = 17  # Start the on-device gyro still-average: the device waits for stillness, averages the rates, and applies the bias to the running state (Save persists). `CMD_ERROR` reports acceptance (0; EBUSY during a mag collection or while a transfer session is live; EOPNOTSUPP when the active driver has no gyro vector; ENODEV with no driver); progress reads from `XFER_PHASE`/`XFER_ACK` under `XFER_TYPE = CALIB`, and the completion verdict lands in `CMD_ERROR` when the phase returns to idle.
        CAL_MAG_START = 18  # Start the on-device mag collection: rotate the vehicle while the device accumulates the ellipsoid fit; coverage progress reads from `XFER_ACK` under `XFER_TYPE = CALIB`. `CMD_ERROR` reports acceptance (0; EBUSY during a gyro procedure or while a transfer session is live; EOPNOTSUPP when the active driver has no mag vector; ENODEV with no driver).
        CAL_MAG_STOP = 19  # Close the mag collection: coverage-gate, solve, self-check, and apply on success. `CMD_ERROR` carries the verdict — 0 applied, EAGAIN insufficient coverage/points (the collection stays open and its give-up window restarts), ERANGE degenerate (non-ellipsoid) fit, EBADMSG failed the sphere self-check, EBUSY while a DFU holds the status registers; every failure keeps the previous calibration.
        CALIB_PERSIST = 20  # Commit the running calibration record to NVS, leaving identity untouched — the save a host performs after a solve, when it has no identity record to stage. Snapshots the same live state a full Save does (the calibration bank and the decimation factors), so both save forms persist one consistent set; the Cyphal equivalent is `COMMAND_STORE_PERSISTENT_STATES`. Async like SAVE: arms `CMD_ERR_PENDING`, then `CMD_ERROR` reads 0 (committed), EBUSY while a DFU or a running procedure holds the status registers, ENODEV on a device with no calibration bank, or a positive errno on a validation or write failure.
        CONFIRM_FW = 21  # Confirm the running firmware image so MCUboot keeps it across the next reset instead of reverting to the previous one. The host confirms the image after it has validated it end to end; idempotent on an image that is already confirmed. Arms `CMD_ERR_PENDING`, then `CMD_ERROR` reads 0 (confirmed) or the positive errno of a failed trailer write. Dispatched independently of the VM handler, like `REBOOT`. The Cyphal equivalent is the `CONFIRM_FW` (0xA00E) ExecuteCommand.
        CAM_RUN = 22  # Run the camera personality stored in slot `STORE_SELECT` once on the pod-side bus: a second VM instance loads the slot, runs its probe and configure programs, and halts. The pod is the bus master for the sensor until the run ends; the host stays off the sensor and polls `CAM_STATE`. Claims the transfer session for the run so `XFER_PHASE` mirrors `CAM_STATE` and `XFER_ACK` the program counter's low byte; `CMD_ERROR` carries the verdict on the terminal edge. Values staged for the slot under its peek view are applied to the run's program copy first (the stored image never changes) and consumed; a staged value the parameter does not accept refuses the run with EINVAL. Refused ENOEXEC when the slot holds a driver image, ENOENT when it is empty, EBUSY under another session.
        CAM_ABORT = 23  # Stop a camera run within 50 ms. Arms `CMD_ERR_PENDING`; resolves 0 when a run was stopped, ENOENT when none was live.

        _NAMES = {
            0: 'LOAD',
            1: 'RUN',
            2: 'STOP',
            3: 'RESET',
            4: 'SAVE',
            6: 'CLEAR_STORE',
            8: 'DFU_BEGIN',
            9: 'DFU_FINISH',
            10: 'REBOOT',
            11: 'STORE_PERSIST',
            12: 'IDENTIFY',
            13: 'PEEK_SLOT',
            14: 'ENTER_RECOVERY',
            15: 'XFER_ABORT',
            16: 'CALIB_APPLY',
            17: 'CAL_GYRO',
            18: 'CAL_MAG_START',
            19: 'CAL_MAG_STOP',
            20: 'CALIB_PERSIST',
            21: 'CONFIRM_FW',
            22: 'CAM_RUN',
            23: 'CAM_ABORT',
        }

    class DfuPhase:
        """
        DFU transfer phase, reported in `Reg::XFER_PHASE`.

        The I²C master paces a DFU push on two single-byte registers: it
        writes `Cmd::DFU_BEGIN`, polls `XFER_PHASE` until `READY` (the
        begin-time slot erase has finished), streams chunks to
        `PROGRAM_DATA` while watching `XFER_ACK` count them, writes
        `Cmd::DFU_FINISH`, then reads the terminal phase. `ERROR` (with
        the detail in `CMD_ERROR`) is cleared by the next successful
        write or `DFU_BEGIN`. Both registers are one byte wide, so a poll
        is served in a single ISR transaction and can never observe a
        torn value.
        """
        IDLE = 0
        ERASING = 1
        READY = 2
        WRITING = 3
        FINISHING = 4
        ERROR = 5

        _NAMES = {
            0: 'IDLE',
            1: 'ERASING',
            2: 'READY',
            3: 'WRITING',
            4: 'FINISHING',
            5: 'ERROR',
        }

    class DiagCounter:
        """
        Index namespace of the SEL diag view: `SEL_VALUE_INDEX` picks the counter, `SEL_VALUE` serves it.

        Entered by writing `DRIVER_VIEW_DIAG` to `Reg::DRIVER_SELECT`. Each
        counter is cumulative since boot and saturates at 65535 — these are
        should-be-zero fault counters, so a saturated value stays sticky
        evidence instead of wrapping back to a healthy-looking small number.
        The host reads a delta across its observation window. `CAM_RUNS` is
        a count, not a fault: it wraps past 65535. The served
        value is a snapshot taken at the selector write — it never repaints
        under the reader, so an awaited echo guarantees a tear-free read;
        re-write the index to refresh.
        """
        DRDY_COALESCED = 0  # DRDY edges that arrived while the previous wake was still pending — the VM was busy, that interval's sample was never taken. Counts from the driver load, and only once the loaded driver has begun waiting for data-ready: an idle line's edges miss nothing and never register. Sourced from `vm_status`, so it refreshes at the ~100 ms status cadence.
        INGRESS_REJECTS = 1  # Host commands rejected by the transport arbiter because a session was live on another transport. The reject is silent on the losing bus (its writes are dropped before any register logic); this counter is the wire-visible evidence. I²C reads and the diagnostic-view selectors both bypass the arbiter claim, so the losing I²C host can select the diag view and read it mid-rejection.
        I2C_CMD_QUEUE_OVERFLOWS = 2  # Host writes dropped because the I²C command queue was full (the host sees EAGAIN in `CMD_ERROR` when the dropped item had armed it).
        VM_IO_ERRORS = 3  # Measure-loop I/O errors the VM absorbed — the diag-view copy of `vm_status.vm_io_err_count`, refreshed at the ~100 ms status cadence.
        PROBE_FAILURES = 4  # Probe give-ups — the diag-view copy of `vm_status.probe_failed_count`, refreshed at the ~100 ms status cadence.
        CAM_RUNS = 5  # Camera runs accepted since boot: +1 on each accepted `Cmd::CAM_RUN`, untouched by a refused one, wrapping past 65535. A host reads it before the command and again at the accept's edge: a verdict in `CMD_ERROR` is this run's when the count advanced, the previous run's terminal state otherwise.

        _NAMES = {
            0: 'DRDY_COALESCED',
            1: 'INGRESS_REJECTS',
            2: 'I2C_CMD_QUEUE_OVERFLOWS',
            3: 'VM_IO_ERRORS',
            4: 'PROBE_FAILURES',
            5: 'CAM_RUNS',
        }

    class DeviceParam:
        """
        Index namespace of the device-parameter view: `SEL_VALUE_INDEX` picks the parameter, `PARAM_SET_VALUE` serves and sets it.

        Entered by writing `DRIVER_VIEW_DEVICE` to `Reg::DRIVER_SELECT`.
        Device parameters belong to the pod, not to the loaded
        personality: they survive a personality change, apply live, and
        `Cmd::STORE_PERSIST` commits them with the rest of the savable
        config. Each mirrors a Cyphal register of the same meaning.
        """
        SAMPLE_FIFO_DEPTH = 0  # Records the sample FIFO retains before it overwrites the oldest: 0..`SAMPLE_FIFO_DEPTH_MAX`, where 0 selects what `SAMPLE_FIFO_CAPACITY` holds at the running sample size and a larger setting is clamped to it. `SEL_VALUE` serves the depth in effect. Cyphal: `aliensense.nxs.sample_fifo.depth`.

        _NAMES = {
            0: 'SAMPLE_FIFO_DEPTH',
        }

    STATUS_SAMPLE_READY = 1  # `Reg::STATUS` bit: a fresh sample has landed in `Reg::SAMPLE_DATA`.

    STATUS_ERROR = 2  # `Reg::STATUS` bit: the VM is in an error state (`Reg::ERROR_CODE` carries the detail).

    STATUS_RUNNING = 128  # `Reg::STATUS` bit: the VM is currently in the measuring loop.

    WHO_AM_I_VALUE = 171  # Expected value at `Reg::WHO_AM_I`; lets host tooling probe a bus for an NXS target.

    SERIAL_LEN = 12  # Bytes in the `Reg::SERIAL` window (STM32 UID96 = 96 bits).

    DFU_ACK_TIMEOUT_MS = 1000  # Host-side wait for one DFU chunk's `XFER_ACK` edge before resending.

    XFER_SESSION_STALE_MS = 2000  # Transfer-session inactivity after which the device treats the holder as gone.

    PROGRAM_CHUNK_SIZE = 32  # Bytes per `Reg::PROGRAM_DATA` write window; the upload protocol assumes this matches the master's chunk size.

    SAMPLE_RECORD_LATCH_TIME_OFF = 0  # `Reg::SAMPLE_DATA` record: offset of `latch_time_us` (u64 LE) — the device clock at the I²C latch.

    SAMPLE_RECORD_TIMESTAMP_OFF = 8  # `Reg::SAMPLE_DATA` record: offset of the sample's acquisition `timestamp_us` (u64 LE, device clock).

    SAMPLE_RECORD_SEQ_OFF = 16  # `Reg::SAMPLE_DATA` record: offset of the sample sequence number (u16 LE, wraps at 2^16).

    SAMPLE_RECORD_DATA_OFF = 18  # `Reg::SAMPLE_DATA` record: offset of the sample bytes; `Reg::SAMPLE_SIZE` bytes follow.

    SAMPLE_RECORD_DATA_MAX = 110  # Max sample bytes the record window carries (128-byte window minus the 18-byte header); a driver's I²C-readable sample is capped here.

    SAMPLE_BURST_MAX = 256  # Max bytes one burst read of `Reg::SAMPLE_DATA` serves: the header, then whole records.

    SAMPLE_BURST_NEXT_INDEX_OFF = 8  # Burst header: FIFO index (u16 LE, wraps) of the first record served. It differs from the cursor when that record was overwritten or never existed, and the difference is the host's count of lost records.

    SAMPLE_BURST_COUNT_OFF = 10  # Burst header: records in this burst (u8).

    SAMPLE_BURST_RECORD_SIZE_OFF = 11  # Burst header: bytes per record (u8), `SAMPLE_BURST_REC_DATA_OFF` plus the sample size.

    SAMPLE_BURST_PENDING_OFF = 12  # Burst header: records still queued behind this burst (u16 LE).

    SAMPLE_BURST_RECORDS_OFF = 14  # Burst: offset of the first record.

    SAMPLE_BURST_REC_TIMESTAMP_OFF = 0  # Burst record: acquisition `timestamp_us` (u64 LE, device clock).

    SAMPLE_BURST_REC_SEQ_OFF = 8  # Burst record: sample sequence number (u16 LE).

    SAMPLE_BURST_REC_DATA_OFF = 10  # Burst record: offset of the sample bytes.

    SAMPLE_FIFO_CAPACITY = 2048  # Bytes of sample FIFO storage; the record size divides it into the depth ceiling (85 records of a 14-byte IMU sample).

    SAMPLE_FIFO_DEPTH_MAX = 255  # Largest `DeviceParam::SAMPLE_FIFO_DEPTH` setting; a write past it is ignored. The persisted config keeps the setting in one byte.

    PROTO_VERSION_VALUE = 1  # Current version of the register-map contract, exposed at `Reg::PROTO_VERSION`.

    XFER_TYPE_VM_BYTECODE = 0  # `Reg::XFER_TYPE` value: `Reg::PROGRAM_DATA` writes carry VM bytecode (default).

    XFER_TYPE_DFU_IMAGE = 1  # `Reg::XFER_TYPE` value: `Reg::PROGRAM_DATA` writes carry DFU image bytes.

    XFER_TYPE_CONFIG = 2  # `Reg::XFER_TYPE` value: `Reg::PROGRAM_DATA` carries the identity-config record (commission node/subject addresses, commit with `Cmd::STORE_PERSIST`).

    XFER_TYPE_TIME_SYNC = 3  # `Reg::XFER_TYPE` value: `Reg::PROGRAM_DATA` carries the volatile time-sync record — offset i64 LE, bound u32 LE, rate i32 LE, then validity window u32 LE; the 20th byte applies the discipline immediately (no persist). Reads mirror the live state at the `TIME_SYNC_RECORD_*` offsets.

    TIME_SYNC_RECORD_SIZE = 22  # Time-sync record: 8-byte offset + 4-byte bound + 4-byte rate + 4-byte validity window written by the host; the read mirror appends source and valid bytes.

    TIME_SYNC_RECORD_OFFSET_OFF = 0  # Time-sync record: offset of the i64 LE synced-time offset (µs).

    TIME_SYNC_RECORD_BOUND_OFF = 8  # Time-sync record: offset of the u32 LE error bound (µs).

    TIME_SYNC_RECORD_RATE_OFF = 12  # Time-sync record: offset of the i32 LE clock-rate correction (ppb).

    TIME_SYNC_RECORD_VALID_FOR_OFF = 16  # Time-sync record: offset of the u32 LE validity window (µs). The discipline expires this long after the push applies; the host tools push ten times their refresh cadence. 0 is malformed and leaves the discipline unset.

    TIME_SYNC_RECORD_SOURCE_OFF = 20  # Time-sync record mirror: the discipline source (0 none/stale, 1 host, 2 ring master, 3 GNSS). Ignored on write.

    TIME_SYNC_RECORD_VALID_OFF = 21  # Time-sync record mirror: 1 while a fresh discipline is in effect. Ignored on write.

    XFER_TYPE_CALIB = 4  # `Reg::XFER_TYPE` value: `Reg::PROGRAM_DATA` carries the calibration record (stage in 32-byte chunks, apply with `Cmd::CALIB_APPLY`, read back page-by-page via `Reg::STORE_SELECT`).

    XFER_TYPE_BUILD_INFO = 5  # `Reg::XFER_TYPE` value: the `PROGRAM_DATA` window serves the firmware build identity, read-only.

    BUILD_INFO_SIZE = 64  # Bytes in the build-identity record served through the `PROGRAM_DATA` window under `XFER_TYPE = BUILD_INFO` (two 32-byte pages).

    XFER_TYPE_PERSONALITY_INFO_HI = 7  # `Reg::XFER_TYPE` value: the second page bank of `PERSONALITY_INFO` — `STORE_SELECT`'s five page bits name trailer page 32 + page, so the two banks serve a 2048-byte trailer.

    XFER_TYPE_PERSONALITY_INFO = 6  # `Reg::XFER_TYPE` value: read-only paged access to the descriptor trailer of the camera personality in slot `STORE_SELECT` — the modes, controls, laws and capture facts the host needs to generate a device tree, never the bytecode.

    CONFIG_RECORD_SIZE = 28  # Bytes in the identity-config record exchanged through the `PROGRAM_DATA` window under `XFER_TYPE = CONFIG`.

    CMD_DOORBELL_BIT = 128  # CMD doorbell bit — host ORs this into the opcode so firmware distinguishes `Cmd::LOAD` (0) from "no command pending".

    CMD_OPCODE_MASK = 127  # Mask applied to `Reg::CMD` before dispatch, stripping `CMD_DOORBELL_BIT`.

    CMD_ERR_PENDING = 255  # `Reg::CMD_ERROR` value while an asynchronous store command is in flight.

    SELECTOR_INACTIVE = 255  # Echo value for the inactive selector (`PARAM_SELECT` / `OUTPUT_SELECT`); 0xFF is unambiguous since no driver declares 0xFF params/outputs.

    DRIVER_VIEW_PEEK = 2  # `DRIVER_SELECT` echo while the SEL window shows a peeked stored slot (the live driver view echoes 1).

    DRIVER_VIEW_DIAG = 3  # `DRIVER_SELECT` write/echo value selecting the diag view (fault counters via `SEL_VALUE_INDEX`/`SEL_VALUE`).

    DRIVER_VIEW_DEVICE = 4  # `DRIVER_SELECT` write/echo value selecting the device-parameter view: `SEL_VALUE_INDEX` picks a `DeviceParam`, `PARAM_SET_VALUE` serves and sets its u32 setting, live on write and committed by `Cmd::STORE_PERSIST`; `SEL_VALUE` serves the value in effect.

    DEVICE_PARAM_COUNT = 1  # Number of `DeviceParam` indices the device-parameter view serves.

    DIAG_COUNTER_COUNT = 6  # Number of `DiagCounter` indices the diag view serves.

    SEL_TYPE_PARAM_TYPE_MASK = 15  # Param view: mask isolating `param_type` (0 = enum, 1 = range) in the low nibble of `Reg::SEL_TYPE`.

    SEL_TYPE_KIND_SHIFT = 4  # Param view: bit position within `Reg::SEL_TYPE` of the kind bit, set for a parameter of `ParamKind` APPLY (applied in place) and clear for every other kind; the descriptor window is full, so kind rides a spare bit of `SEL_TYPE` rather than its own register.

class Calibration:

    class Rotation:
        """
        The mount rotation codes, the values of a sampling personality's `MOUNT_ORIENTATION` row, composed onto the calibration.

        Names the physical rotation of the module relative to the vehicle
        body, as the composition R = Rz(yaw) * Ry(pitch) * Rx(roll) with
        each angle in {0, 90, 180, 270} degrees; the 24 distinct proper
        axis-aligned rotations, canonically named with the fewest terms.
        The device recovers body-frame vectors from sensor-frame ones as
        v_body = R * v_sensor, composing R with each vector bucket's
        calibration affine at record-change time. Every value carries its
        row-major 3x3 matrix (entries in {-1, 0, 1}); the generator
        validates det = +1 and emits the ROTATION_MATRIX table for the
        firmware and host appliers. Append only - never renumber.
        """
        NONE = 0
        YAW_90 = 1
        YAW_180 = 2
        YAW_270 = 3
        PITCH_90 = 4
        PITCH_180 = 5
        PITCH_270 = 6
        ROLL_90 = 7
        ROLL_180 = 8
        ROLL_270 = 9
        PITCH_90_YAW_90 = 10
        PITCH_90_YAW_180 = 11
        PITCH_90_YAW_270 = 12
        PITCH_180_YAW_90 = 13
        PITCH_180_YAW_270 = 14
        PITCH_270_YAW_90 = 15
        PITCH_270_YAW_180 = 16
        PITCH_270_YAW_270 = 17
        ROLL_90_YAW_90 = 18
        ROLL_90_YAW_180 = 19
        ROLL_90_YAW_270 = 20
        ROLL_90_PITCH_180 = 21
        ROLL_270_YAW_90 = 22
        ROLL_270_YAW_270 = 23

        _NAMES = {
            0: 'NONE',
            1: 'YAW_90',
            2: 'YAW_180',
            3: 'YAW_270',
            4: 'PITCH_90',
            5: 'PITCH_180',
            6: 'PITCH_270',
            7: 'ROLL_90',
            8: 'ROLL_180',
            9: 'ROLL_270',
            10: 'PITCH_90_YAW_90',
            11: 'PITCH_90_YAW_180',
            12: 'PITCH_90_YAW_270',
            13: 'PITCH_180_YAW_90',
            14: 'PITCH_180_YAW_270',
            15: 'PITCH_270_YAW_90',
            16: 'PITCH_270_YAW_180',
            17: 'PITCH_270_YAW_270',
            18: 'ROLL_90_YAW_90',
            19: 'ROLL_90_YAW_180',
            20: 'ROLL_90_YAW_270',
            21: 'ROLL_90_PITCH_180',
            22: 'ROLL_270_YAW_90',
            23: 'ROLL_270_YAW_270',
        }

        # Row-major 3x3 matrix per code (v_out = M * v_in).
        MATRIX = {
            0: (1, 0, 0, 0, 1, 0, 0, 0, 1),  # NONE
            1: (0, -1, 0, 1, 0, 0, 0, 0, 1),  # YAW_90
            2: (-1, 0, 0, 0, -1, 0, 0, 0, 1),  # YAW_180
            3: (0, 1, 0, -1, 0, 0, 0, 0, 1),  # YAW_270
            4: (0, 0, 1, 0, 1, 0, -1, 0, 0),  # PITCH_90
            5: (-1, 0, 0, 0, 1, 0, 0, 0, -1),  # PITCH_180
            6: (0, 0, -1, 0, 1, 0, 1, 0, 0),  # PITCH_270
            7: (1, 0, 0, 0, 0, -1, 0, 1, 0),  # ROLL_90
            8: (1, 0, 0, 0, -1, 0, 0, 0, -1),  # ROLL_180
            9: (1, 0, 0, 0, 0, 1, 0, -1, 0),  # ROLL_270
            10: (0, -1, 0, 0, 0, 1, -1, 0, 0),  # PITCH_90_YAW_90
            11: (0, 0, -1, 0, -1, 0, -1, 0, 0),  # PITCH_90_YAW_180
            12: (0, 1, 0, 0, 0, -1, -1, 0, 0),  # PITCH_90_YAW_270
            13: (0, -1, 0, -1, 0, 0, 0, 0, -1),  # PITCH_180_YAW_90
            14: (0, 1, 0, 1, 0, 0, 0, 0, -1),  # PITCH_180_YAW_270
            15: (0, -1, 0, 0, 0, -1, 1, 0, 0),  # PITCH_270_YAW_90
            16: (0, 0, 1, 0, -1, 0, 1, 0, 0),  # PITCH_270_YAW_180
            17: (0, 1, 0, 0, 0, 1, 1, 0, 0),  # PITCH_270_YAW_270
            18: (0, 0, 1, 1, 0, 0, 0, 1, 0),  # ROLL_90_YAW_90
            19: (-1, 0, 0, 0, 0, 1, 0, 1, 0),  # ROLL_90_YAW_180
            20: (0, 0, -1, -1, 0, 0, 0, 1, 0),  # ROLL_90_YAW_270
            21: (-1, 0, 0, 0, 0, -1, 0, -1, 0),  # ROLL_90_PITCH_180
            22: (0, 0, -1, 1, 0, 0, 0, -1, 0),  # ROLL_270_YAW_90
            23: (0, 0, 1, -1, 0, 0, 0, -1, 0),  # ROLL_270_YAW_270
        }

    class CalState:
        """
        On-device calibration procedure state.

        The procedure state exposed to hosts: the I2C `PROC_STATE` cell, a
        `ProcState` there (WAITING, RUNNING and COLLECTING by value), and the
        first byte of the Cyphal `calibration.progress` register.
        The companion detail (I2C `PROC_DETAIL`) carries the gyro percent
        averaged or the mag rotation
        coverage on the `MAG_COVERAGE_FULL` scale, `MAG_COVERAGE_ENOUGH`
        being the stopping point; a completed procedure's verdict rides
        `CMD_ERROR` on I2C and the progress record's third byte on Cyphal.
        """
        IDLE = 0
        GYRO_WAIT_STILL = 1  # Waiting for the pod to be held still.
        GYRO_AVERAGING = 2  # Accumulating the at-rest rates.
        MAG_COLLECT = 3  # Accumulating the rotation cloud.

        _NAMES = {
            0: 'IDLE',
            1: 'GYRO_WAIT_STILL',
            2: 'GYRO_AVERAGING',
            3: 'MAG_COLLECT',
        }

    class CalLayout:
        """
        `InstanceCalField::LAYOUT` values of a sampling personality: the layout of the record `MapReg::CALIBRATION` serves.
        """
        IMU = 1  # The encoder zero and the accel, gyro and mag affine buckets, `RECORD_SIZE` bytes.

        _NAMES = {
            1: 'IMU',
        }

    class CalProcedure:
        """
        The procedures a sampling personality of the `IMU` layout names in its `INSTANCE_CAL` record, each at its place, the argument of `Cmd::PROC_START`.
        """
        GYRO = 0  # The gyro still average: it waits for stillness, averages and ends by itself.
        MAG = 1  # The magnetometer collection: it collects until `Cmd::PROC_STOP` solves and applies.

        _NAMES = {
            0: 'GYRO',
            1: 'MAG',
        }

    class BucketGuard:
        """
        How a stored bucket relates to the running sensor.

        The safety verdict of the whole feature: every applier, on the
        device and on the host, asks the record for it rather than
        re-deriving the tag comparison. A zero tag is the deliberate
        escape hatch for a hand-written record - applied, but nothing
        verifies it belongs to this sensor. The host renders the names
        lowercased in `calibrate show` and the suite status column.
        """
        BOUND = 0  # Solved against this sensor; apply it.
        UNGUARDED = 1  # Solved with no identity recorded; apply it, unverified.
        STALE = 2  # Solved against a different sensor; do not apply it.

        _NAMES = {
            0: 'BOUND',
            1: 'UNGUARDED',
            2: 'STALE',
        }

    CAL_RESULT_NONE = 255  # Progress-result byte meaning no procedure has completed since boot.

    MAG_COVERAGE_ENOUGH = 12  # Mag coverage at which a host stops the collection and asks.

    MAG_COVERAGE_FULL = 14  # Top of the mag coverage scale reported in `PROC_DETAIL`.

    RECORD_VERSION = 2  # Layout version of the calibration record (flash and wire).

    NUM_VECTORS = 3  # Vector buckets carrying a full affine (accel, gyro, mag).

    RECORD_SIZE = 256  # Bytes of the calibration record on the wire.

    RECORD_BLOCK_SIZE = 64  # Bytes of one block of the record, the header block then one per vector bucket.

    RECORD_ENCODER_ZERO_OFF = 4  # float32 LE radians inside the header block.

    RECORD_ENCODER_TAG_OFF = 8  # u32 LE personality guard of the encoder zero inside the header block.

    BUCKET_M_OFF = 0  # float32[9] LE row-major M inside a bucket's block.

    BUCKET_B_OFF = 36  # float32[3] LE b inside a bucket's block.

    BUCKET_TAG_OFF = 48  # u32 LE personality guard inside a bucket's block.

class CyphalDefaults:

    class NxsCommand:
        """
        Vendor-specific uavcan.node.ExecuteCommand codes.

        Application range (below the 65519 standard-reserved line). The
        firmware-update trigger reuses the stock `COMMAND_BEGIN_SOFTWARE_UPDATE`;
        the driver pull needs its own code because its post-delivery semantics
        differ — VM load, no reboot. `ENTER_RECOVERY` is fleet-wide: every board
        answers it by arming MCUboot serial recovery and rebooting. The host
        SDK and the firmware both read this table, so a new command moves the
        contract lock.
        """
        LOAD_FROM_FILE = 40960  # Pull an NXS driver via uavcan.file.Read, then load it (no run).
        RUN = 40961  # Start the loaded driver.
        STOP = 40962  # Halt the running driver.
        SAVE = 40963  # Keep the running image in the socket its execution model takes, as the map's `Cmd::SAVE` does (parameter[0] ignored).
        DELETE = 40964  # Empty a store socket (`StoreSocket` in parameter[0]).
        CLEAR_STORE = 40965  # Empty every store socket.
        RESET = 40967  # Unload the driver (distinct from COMMAND_RESTART, which reboots).
        ENTER_RECOVERY = 40968  # Arm MCUboot serial recovery, then reboot and hold there.
        IDENTIFY = 40969  # Hold the status LED lit (~10 s) to physically locate the pod.
        CAL_GYRO = 40970  # Start the on-device gyro still-average (result in the progress register).
        CAL_MAG_START = 40971  # Start the on-device mag collection (rotate the vehicle).
        CAL_MAG_STOP = 40972  # Close the mag collection: gate + solve + self-check + apply.
        CAL_ABORT = 40973  # Drop the procedure in progress without solving; the previous calibration stays.
        CONFIRM_FW = 40974  # Confirm the running image so MCUboot keeps it across the next reset.
        ACTIVATE = 40975  # Run the image store socket parameter[0] holds, as the map's `Cmd::ACTIVATE` does; an NXS Module runs the root of that socket and leaves a root another socket holds running.
        CAL_RELOAD = 40976  # Apply the saved calibration again in place of the calibration in effect, as the map's `Cmd::CALIB_RELOAD` does.
        LOAD_TO_SOCKET = 40977  # Pull a file via uavcan.file.Read into the FILE socket parameter[0] names, 16 to 31; the path follows in parameter[1..], then a NUL and the file's SHA-256, `LOAD_TO_SOCKET_DIGEST_SIZE` bytes; a command with no NUL carries no digest, and a digest of another length is EINVAL. The pull's verdict is the commit, and no `SAVE` follows: ENOENT for a socket the device routes no file to, EFBIG at the first chunk past the socket's `file_<n>_max`, which the device checks as the bytes land, EINVAL from the sink for a file of another kind, EIO at the finish for bytes that do not hash to the digest carried. Each read's transfer CRC, the file's end and the digest carried are the carrier's check; the host compares the CRC-32 `GetDriverInfo` serves for the socket with the CRC-32 of the bytes it sent after the verdict, and a difference is a failed load. The device serves no length of the file: the host knows the length it sent.
        RUN_PROGRAM = 40978  # Run the forced program parameter[0] names on an NXS Module, as the map's `Cmd::RUN_PROGRAM` does. The reply comes once the run ended. A refusal under a live pull leaves `aliensense.nxs.cmd_error` as it was, and any other `STATUS_FAILURE` leaves the step's errno there.

        _NAMES = {
            40960: 'LOAD_FROM_FILE',
            40961: 'RUN',
            40962: 'STOP',
            40963: 'SAVE',
            40964: 'DELETE',
            40965: 'CLEAR_STORE',
            40967: 'RESET',
            40968: 'ENTER_RECOVERY',
            40969: 'IDENTIFY',
            40970: 'CAL_GYRO',
            40971: 'CAL_MAG_START',
            40972: 'CAL_MAG_STOP',
            40973: 'CAL_ABORT',
            40974: 'CONFIRM_FW',
            40975: 'ACTIVATE',
            40976: 'CAL_RELOAD',
            40977: 'LOAD_TO_SOCKET',
            40978: 'RUN_PROGRAM',
        }

        # Values no writer emits and every reader skips or refuses; their numbers stay reserved.
        RETIRED = frozenset({40966})

    DEFAULT_NODE_ID = 125  # Compiled-default Cyphal node-ID, used when the device has no commissioned address in NVS.

    HOST_NODE_ID = 127  # Node-ID the host tooling (nxs / yakut / yukon) claims for its own Cyphal node.

    TEST_REF_NODE_ID = 126  # Node-ID the factory Ref emulator claims for its CAN host-mimic node.

    SAMPLE_SUBJECT_ID = 6144  # Default subject-ID for the sample stream (aliensense.nxs.RawSample), surfaced as uavcan.pub.sample.id.

    STATUS_SUBJECT_ID = 6145  # Default subject-ID for the aliensense.nxs.Status snapshot (uavcan.pub.status.id).

    ACCEL_SUBJECT_ID = 6146  # Default subject-ID for uavcan.si.sample.acceleration.Vector3 (uavcan.pub.acceleration.id). 0 disables the projection.

    GYRO_SUBJECT_ID = 6147  # Default subject-ID for uavcan.si.sample.angular_velocity.Vector3 (uavcan.pub.angular_velocity.id). 0 disables the projection.

    TEMPERATURE_SUBJECT_ID = 6148  # Default subject-ID for uavcan.si.sample.temperature.Scalar (uavcan.pub.temperature.id). 0 disables the projection.

    PRESSURE_SUBJECT_ID = 6149  # Default subject-ID for uavcan.si.sample.pressure.Scalar (uavcan.pub.pressure.id). 0 disables the projection.

    GNSS_SUBJECT_ID = 6150  # Default subject-ID for reg.udral.physics.kinematics.geodetic.PointStateVarTs (uavcan.pub.gnss.id). 0 disables the projection.

    MAGNETIC_FIELD_SUBJECT_ID = 6151  # Default subject-ID for uavcan.si.sample.magnetic_field_strength.Vector3 (uavcan.pub.magnetic_field.id). 0 disables the projection.

    SCALAR_SUBJECT_BASE = 6152  # Base subject-ID for the scalar uavcan.si.sample.*.Scalar block (uavcan.pub.scalar.id).

    OUTPUTS_REGISTER_ROWS = 8  # Output rows (`OutputRowField`) of one read-only register `aliensense.nxs.outputs.<k>`: register k holds rows 8k to 8k + 7.

    OUTPUTS_REGISTER_SIZE = 256  # Bytes of one register `aliensense.nxs.outputs.<k>` at most, `OUTPUTS_REGISTER_ROWS` rows.

    GENERATION_REGISTER_SIZE = 16  # Bytes of the read-only register `aliensense.nxs.generation`: the first 16 bytes of the SHA-256 the tool computes over the generation the device's description belongs to.

    DECLARATION_PAGE_SIZE = 256  # Bytes of one read-only register `aliensense.nxs.declaration.<k>`: page k of the declaration the device holds, a short page the last.

    DECLARATION_PAGES_MAX = 256  # Pages `aliensense.nxs.declaration.<k>` of a declaration at most, so a declaration is 65,536 bytes at most.

    BLOCK_PAGES_MAX = 128  # Pages `aliensense.nxs.block.<k>` of the device's own image at most, `DECLARATION_PAGE_SIZE` bytes each, so the image is `MAX_SCHEDULE_IMAGE_SIZE` bytes at most.

    LOAD_TO_SOCKET_DIGEST_SIZE = 32  # Bytes of the SHA-256 a `LOAD_TO_SOCKET` command carries after the path's NUL: the digest the device holds the pulled bytes to at the finish.

    STEREO_CALIBRATION_SIZE = 256  # Bytes of the read-only register `aliensense.nxs.calibration.stereo`: the stereo calibration the device holds for its camera pair.

    CAN_BITRATE_DEFAULT = 1000000  # Default CAN arbitration bitrate in bit/s, reported by uavcan.can.bitrate when no profile is commissioned.

    CAN_BITRATE_DATA_DEFAULT = 4000000  # Default CAN-FD data-phase bitrate in bit/s, reported by uavcan.can.bitrate when no profile is commissioned.

class NxsDevices:

    class RBDevice:
        """
        System-wide device address registry.

        Device addresses in a pocket clear of common camera /
        GPIO-expander / serializer / EEPROM I²C addresses, used on every
        host link (I²C target and frame address). The NXS pod owns two:
        the pod door at `NXS` and the camera door at `NXS_CAM`
        (`constants/nxs_map.yaml`). Both are strapped on the pod bus
        and never spoken behind an NXS Hub, where each link's serializer
        presents them at link aliases: 0x32 and 0x33 for link A, 0x34 and
        0x35 for link B. The pocket 0x30..0x35 is therefore the pod's.
        """
        NXS = 48  # The pod door: the whole map.
        NXS_CAM = 49  # The camera door: the map's driver-door cells (`constants/nxs_map.yaml`).
        NXS_MODULE = 54  # Reserved: an NXS Module's main door where it answers on an NXS Hub's bus, outside the pod's pocket. No reader takes it.

        _NAMES = {
            48: 'NXS',
            49: 'NXS_CAM',
            54: 'NXS_MODULE',
        }

    DEVICE_ADDRESS_BROADCAST = 255  # Wildcard destination — frames addressed to BROADCAST are accepted by every device on the bus.

class NxsDriverImage:

    class ParamKind:
        """
        How a commit of a parameter runs; the staged rows of one commit share one kind.

        Every image's metadata block and every `PARAMS` row name one of
        these three, the mechanism a commit runs by on any device. `APPLY`
        takes effect in the running state: a click parameter's value lives
        in `Param::current_value` (no bytecode patch), and a consumer
        re-reads it when the param-change counter advances; a camera
        parameter applies within the frame under the sensor's group hold.
        `RUN` re-runs the configure program with the new value: a click
        patches the bytecode operand and restarts the VM (probe +
        configure, a sensor re-init), so the value is baked into the
        bytecode; a camera's run is the mode switch, or the trigger
        conversion its program runs for the trigger row. `GATE` parks or
        starts the stream. Value 3 is retired: a reader refuses the byte.
        """
        APPLY = 0  # A parameter applied in the running state: from `Param::current_value` on a click, within the frame under the sensor's group hold on a camera.
        RUN = 1  # A parameter applied by a run of the configure program: a click's value patched into the bytecode and a VM restart, a camera's mode switch or trigger conversion, for which the device reads BUSY for the whole run.
        GATE = 2  # The stream gate: a run that parks or starts the sensor.

        _NAMES = {
            0: 'APPLY',
            1: 'RUN',
            2: 'GATE',
        }

        # Values no writer emits and every reader skips or refuses; their numbers stay reserved.
        RETIRED = frozenset({3})

    class BusKind:
        """
        Physical bus the driver runs on.

        Tags each per-bus profile in the trailing `bus_config` block, and
        is the value set of the runtime `bus` parameter (I2C vs SPI for
        register drivers, decided at upload time). The image carries one
        profile per bus the chip supports; firmware applies the one whose
        kind matches the selected `bus`. The `BUS_KIND_NONE` sentinel sits
        outside this enum because it is not a valid bus, only an "absent
        trailer" marker.
        """
        I2C = 0
        SPI = 1
        UART = 2

        _NAMES = {
            0: 'I2C',
            1: 'SPI',
            2: 'UART',
        }

    class AutoInc:
        """
        Register auto-increment scheme for burst access.

        `IMPLICIT` — the chip advances its register pointer on continued
        clocking (most parts); a burst just reads N bytes. `MSB` — the
        controller sets the address MSB to enable multi-byte access (ST
        LIS/LSM parts set the I²C sub-address bit 7). `NONE` — the part has
        no auto-increment; multi-byte register access is unsupported.
        """
        IMPLICIT = 0
        MSB = 1
        NONE = 2

        _NAMES = {
            0: 'IMPLICIT',
            1: 'MSB',
            2: 'NONE',
        }

    class Pec:
        """
        I²C packet error checking (SMBus PEC).

        `NONE` — no CRC byte. `CRC8` — an SMBus PEC byte (CRC-8, poly 0x07)
        trails each transaction; the controller appends it on write and
        verifies it on read.
        """
        NONE = 0
        CRC8 = 1

        _NAMES = {
            0: 'NONE',
            1: 'CRC8',
        }

    class ProbeStrength:
        """
        What a passed `probe()` of the personality proves about its device; the header byte after the probe length.

        Every personality has one probe, its identity check, and declares
        what that probe can know. `PRESENCE` asserts an acknowledge alone.
        `SIGNATURE` asserts datasheet reset values that no other shipped
        personality's part satisfies. `ID` asserts a register that names
        the part, a WHO_AM_I or a chip ID. The device serves a passed probe
        as the `ProbeVerdict` of its strength: ANSWERS, CONSISTENT or
        IDENTIFIED. A reader refuses a byte past `ID`.
        """
        PRESENCE = 0  # The probe asserts an acknowledge alone, and a pass says a device answers.
        SIGNATURE = 1  # The probe asserts datasheet reset values no other shipped personality's part shares.
        ID = 2  # The probe asserts a register that names the part.

        _NAMES = {
            0: 'PRESENCE',
            1: 'SIGNATURE',
            2: 'ID',
        }

    class ExecutionModel:
        """
        How an image runs, its program or the body after its trailer; the header byte after the required minor.

        Every image carries one program section, and the header names how the
        image runs.
        `LOOP` is a continuous program that produces records: a click
        personality on the sensor VM against the mikroBUS bus, or a module
        personality on an NXS Module. `ENTRIES` is a commit-driven program
        behind a door: a cam personality, run on a second VM instance bound
        to the pod-side bus, probe the alive check, configure the init
        program plus the mode and trigger blocks the enum params select, and
        no measure loop. The runner never auto-loads an ENTRIES slot and skips
        it when advancing past a probe failure. `SCHEDULE` is a one-shot
        bring-up an owner runs through the host library's executor: an
        NXS Hub program, one entry per run selected by its params; a host's
        description, its ports and its rows with no program; and the
        compiled bring-up of a graph, an NXS Hub program's sealed section
        under the GRAPH records of one rig. `FUNCTION`, `NEURAL` and
        `CALIBRATION` carry an empty program and a body after the descriptor
        trailer, which their `BODY` record measures: a function block's
        relocatable ELF, a neural block's model asset, a calibration table.
        A device's `LOAD` refuses one, and `SAVE` puts it in no socket.
        Whether a device stores and runs
        a model is a question of its `ModuleKind` (`runs_on_pod`): every
        device of the pod map stores the models marked `on_pod`, and an NXS
        Module stores the models marked `on_module` beside them. So a pod
        refuses a SCHEDULE image at upload and at save, and an NXS Module
        takes one and runs it at `Cmd::ACTIVATE` on its own executor,
        as the owner of the buses the schedule names. Where a program
        runs follows from the graph, never from the model. A retired byte
        names no image this format writes: a reader refuses it, and its
        number stays reserved. A model no device stores retires in a new
        product MINOR, and one a device stores in a new MAJOR.
        """
        LOOP = 0  # A continuous program producing records: a click or module personality.
        ENTRIES = 1  # A commit-driven program behind a door: a cam personality.
        SCHEDULE = 2  # A one-shot bring-up an owner runs: an NXS Hub program, a host's description, a compiled graph; an NXS Module stores one and runs it as the owner.
        FUNCTION = 6  # A function block: its body is a relocatable ELF, which an NXS Module runs.
        NEURAL = 7  # A neural block: its body is its model asset, which an NXS Module's NPU runs.
        CALIBRATION = 8  # A calibration table: its body is the table, `CALIBRATION_BODY_SIZE` bytes in the `CalibrationField` layout of constants/nxs_map.yaml, and a block's parameter names it.

        _NAMES = {
            0: 'LOOP',
            1: 'ENTRIES',
            2: 'SCHEDULE',
            6: 'FUNCTION',
            7: 'NEURAL',
            8: 'CALIBRATION',
        }

        # Values no writer emits and every reader skips or refuses; their numbers stay reserved.
        RETIRED = frozenset({3, 4, 5})

        # The values every device of the pod map stores and runs.
        ON_POD = frozenset({0, 1})
        # The values an NXS Module stores and runs beside them.
        ON_MODULE = frozenset({2})

    class TrailerRecord:
        """
        Record types of the descriptor trailer that follows the bus profiles.

        The trailer is host-owned data the firmware stores opaquely and
        serves in a door's description while the personality runs: a count byte,
        then records of `type u8, len u16, bytes`. Unknown types are kept
        and skipped. `IDENTITY` names the block in the head every image
        carries, `CAMERA_HEAD` how a cam personality's head answers, `MODES`
        carries the index of the `mode` param and each mode's value,
        `TRIGGERS` the same for the `trigger` param, `PROGRAM` the family's
        program settings, `STATUS` the status probes a host reads back from
        the sensor (register, format, decode table), `RUN_PARAMS` the run
        parameters a host stages in physical units (index, range, default,
        name, unit), `CAMERA_MAP` the camera law a pod converts a commit's
        physical units with and stages a run by (the run-value indices, the
        gain, frame and exposure law, a line time and frame floor per mode),
        then the mode table the camera door serves; `PARAMS` the parameter
        rows, which the camera door serves verbatim for a cam personality
        (`constants/nxs_map.yaml`); `OUTPUTS` the output descriptor rows;
        `PORTS` the typed ports the personality's device offers;
        `GRAPH_SOURCE` the declaration a graph image compiles;
        `GRAPH_BLOCKS` the blocks of a graph image, what
        runs each one's programs, where it answers, its image and its base
        staging; `GRAPH_RESOURCES` the ports of its blocks that programs
        touch; `GRAPH_SCHEDULES` its schedules by name, each the ordered
        steps of its programs; `GRAPH_PROGRAMS` each block's programs by
        name, the schedule or the entry that runs each, and the event that
        runs it; `ENTRIES` the entries a program of the `SCHEDULE` model
        names;
        `VALUES` a block's value outputs as its status program writes them;
        `GRAPH_CONNECTIONS` the connections the solver stages between a
        graph image's blocks, each value and law from the port that produces
        to the port that consumes; `GRAPH_PORTS` the lanes and the lane rate
        of each CSI output of a graph image's blocks;
        `PRESENTATION` how the rows read: a display unit and a decimal
        exponent per `PARAMS` row, then a name per value of the rows that
        carry names; `MODEL` the model asset a module personality names, its
        name and SHA-256 in the `FileField` layout; `INSTANCE_CAL` the
        calibration a personality takes, its record's layout and size and the
        names of its procedures in the `InstanceCalField` layout; `DRAWING` a
        subsystem's drawing, which the solver flattens and no device reads;
        `BODY` the length and the CRC-32 of the body a `FUNCTION`, a
        `NEURAL` or a `CALIBRATION` image carries after its trailer;
        `BUILT_IN` one built-in block's description in its device's own
        image;
        `VENDOR_BASE`..`VENDOR_BASE + 15` are never interpreted. A new record
        type, or a field retired from a record, moves the format's minor. A
        retired record type (`retired: true`: `SHIPPED`) is written by no
        compiler and skipped by every decoder, and its number stays reserved;
        the firmware reads no record but `PARAMS`, `ROW_VALUES`, `OUTPUTS`,
        `PORTS`, `INSTANCE_CAL`, `CAMERA_MAP` and `BODY`, so retiring another
        moves neither `NXS_MAJOR` nor `NXS_MINOR`.
        """
        MODES = 1
        CONTROLS = 2
        LAWS = 3
        CAPTURE = 4
        INSTANCE_CAL = 5  # the calibration a personality takes, `INSTANCE_CAL_HEAD_SIZE` bytes in the `InstanceCalField` layout of constants/nxs_map.yaml, then its procedures' names in the order `Cmd::PROC_START` takes them
        IDENTITY = 6
        PROGRAM = 7
        TRIGGERS = 8
        STATUS = 10
        RUN_PARAMS = 11  # the VM's run values a host stages for a camera run, in the sensor's units: index, range, default, name, unit. The tool's door; the camera owner converts from the `PARAMS` rows instead
        CAMERA_MAP = 12  # the camera law a pod converts the `PARAMS` rows with: the mode count and the gain factor, the indices of the VM run values a commit stages, the gain range in capture units, the frame-length capacity, the exposure minimum and margin, each mode's line time and frame-length floor, the mode table, the bounds and the part probe, in the `CameraMapField`, `CameraLawField`, `ModeEntry`, `CameraTailField`, `CameraProbeField` and `CameraPartCodeField` layouts of constants/nxs_map.yaml
        PARAMS = 13  # the parameters a personality declares, one `ROW_SIZE` row each in the `RowField` layout of constants/nxs_map.yaml: name, unit, id, type, kind, flags, default, values. The pod door serves every running personality's rows and the camera door the cam personality's, as the record holds them
        OUTPUTS = 14  # the output descriptor rows, 64 bytes each, the `OutputField` layout of `constants/nxs_map.yaml`
        PORTS = 15  # the typed ports a personality's device offers, one 32-byte row each, the `PortField` layout of `constants/nxs_map.yaml`
        CAMERA_HEAD = 17  # how a camera personality's head answers, `CAMERA_HEAD_SIZE` bytes in the `CameraHeadField` layout of constants/nxs_map.yaml: the register widths, the identity and liveness registers, the default mode and the trigger flags
        GRAPH_SOURCE = 16  # a graph image's source, `GRAPH_SOURCE_SIZE` bytes in the `GraphSourceField` layout of `constants/nxs_map.yaml`: the declaration's digest
        BODY = 18  # the body a `FUNCTION`, a `NEURAL` or a `CALIBRATION` image carries, `BODY_RECORD_SIZE` bytes in the `BodyField` layout of constants/nxs_map.yaml: the body's length and its CRC-32. The body starts at the first multiple of `BODY_ALIGN` past the trailer, the pad bytes before it read 0, and it ends the image. Each of the three models carries exactly one, and a reader refuses the record on any other model
        DRAWING = 19  # a subsystem's drawing, compact ASCII JSON of five keys in a fixed order: `summary`, `nodes` the inner blocks by name with each one's type and parameters, `connections` the lines between their ports, `ports` each port the subsystem shows by the inner end it maps to, and `parameters` each parameter it shows by the inner row it sets; each map holds its entries in the order its source states them. It rides a `SCHEDULE` image with an empty program, beside the `IDENTITY` that names the subsystem's type, and a loader refuses it on any other model. The solver flattens it, and no device reads it
        ENTRIES = 20  # the entries a program of the `SCHEDULE` model names, one `ENTRY_ROW_SIZE` row each in the `EntryField` layout: the value that selects the entry and the entry's name; an NXS Hub program and a serializer program carry it
        PRESENTATION = 21  # how the rows read: one `PRESENT_ROW_SIZE` entry per `PARAMS` row in the `PresentField` layout of constants/nxs_map.yaml, then the names of the rows flagged `PRESENT_FLAG_LABELS` in row order, each a count byte and a length-prefixed ASCII name per value of at most `LABEL_CHARS_MAX` characters; the tool prints a row's value from it and knows no device
        MODEL = 22  # the model asset a module personality names, `MODEL_SIZE` bytes in the `FileField` layout of constants/nxs_map.yaml: the asset's name and its SHA-256; the switch converges the NXS Module's model partition to the asset of that hash, and an NXS Module refuses a personality whose model is absent
        VALUES = 23  # a block's value outputs as its status program writes them, one `VALUE_ROW_SIZE` row each in the `ValueField` layout of constants/nxs_map.yaml: the value's name, the program parameter the status program stores it in, its first bit and its width; a program that offers ports carries it
        ROW_VALUES = 24  # The values of one enum row that holds more than 16: the row's index as u16 LE, the value count as u16 LE, then the values as u32 LE in the device's order. A personality carries one per such row, after its `PARAMS`.
        GRAPH_CONNECTIONS = 25  # a graph image's connections, one `CONNECTION_ROW_SIZE` row each in the `ConnectionField` layout of constants/nxs_map.yaml: the producing block and port, the consuming block and port, and the `ConnectionKind`, a copied value or a law; the executor reads a value through the connection that names it
        GRAPH_PROGRAMS = 26  # a graph image's programs, one `PROGRAM_ROW_SIZE` row each in the `ProgramField` layout of constants/nxs_map.yaml: the block that declares each, its name, the schedule or the entry that runs it, and the event that runs it
        GRAPH_BLOCKS = 27  # a graph image's blocks, one `BLOCK_ROW_SIZE` row each in the `BlockField` layout of constants/nxs_map.yaml, then each block's base staging in `GraphStageField` rows, in the table's order: its name, the resource it belongs to, what runs its programs, the address it answers at, its image and its build
        GRAPH_RESOURCES = 28  # a graph image's resources, one `RESOURCE_ROW_SIZE` row each in the `ResourceField` layout of constants/nxs_map.yaml: the ports of its blocks that programs touch, each with its block, its required pin and its readiness value
        GRAPH_SCHEDULES = 29  # a graph image's schedules, a `GraphSchedulesField` head, then each schedule's `ScheduleField` head and its steps in the `GraphStepField` layout of constants/nxs_map.yaml: the schedule's name and the ordered program entries the executor runs by its index
        GRAPH_PORTS = 30  # a graph image's CSI outputs, one `GRAPH_PORT_ROW_SIZE` row each in the `GraphPortField` layout of constants/nxs_map.yaml, `GRAPH_PORTS_MAX` at most: each output's block, its lanes, its lane rate and its port's name, as compose settled them; `nxs describe` names each, and the executor reads none
        BUILT_IN = 31  # one built-in block of the device whose own image carries it: the block's description image, a `SCHEDULE` image with an empty program named by the block's type, which carries its `IDENTITY`, `PORTS`, `PARAMS`, `PRESENTATION` and a `LAWS` record of the `PROCESSING` family. The device's own image, a `SCHEDULE` image, carries one per built-in block. The device's parser keeps the record on any model, as it keeps every trailer record
        VENDOR_BASE = 224

        _NAMES = {
            1: 'MODES',
            2: 'CONTROLS',
            3: 'LAWS',
            4: 'CAPTURE',
            5: 'INSTANCE_CAL',
            6: 'IDENTITY',
            7: 'PROGRAM',
            8: 'TRIGGERS',
            10: 'STATUS',
            11: 'RUN_PARAMS',
            12: 'CAMERA_MAP',
            13: 'PARAMS',
            14: 'OUTPUTS',
            15: 'PORTS',
            17: 'CAMERA_HEAD',
            16: 'GRAPH_SOURCE',
            18: 'BODY',
            19: 'DRAWING',
            20: 'ENTRIES',
            21: 'PRESENTATION',
            22: 'MODEL',
            23: 'VALUES',
            24: 'ROW_VALUES',
            25: 'GRAPH_CONNECTIONS',
            26: 'GRAPH_PROGRAMS',
            27: 'GRAPH_BLOCKS',
            28: 'GRAPH_RESOURCES',
            29: 'GRAPH_SCHEDULES',
            30: 'GRAPH_PORTS',
            31: 'BUILT_IN',
            224: 'VENDOR_BASE',
        }

        # Values no writer emits and every reader skips or refuses; their numbers stay reserved.
        RETIRED = frozenset({9})

    IMAGE_FLAG_SEALED = 1  # Header flag bit; the bytecode section is AES-128-CTR sealed with the firmware's key and preceded by a `SEAL_NONCE_SIZE`-byte nonce.

    IMAGE_FLAG_AUTO = 2  # Header flag bit reserved for a camera personality that configures its sensor at power-on without a host token; not implemented.

    IMAGE_FLAG_KEY_CHECK = 4  # Header flag bit; a sealed section carries the `SEAL_CHECK_SIZE`-byte check value of its key after its nonce.

    KEY_CHECK_MINOR = 4  # The first format minor whose sealed sections carry their key's check value (`IMAGE_FLAG_KEY_CHECK`).

    SEAL_CHECK_SIZE = 4  # Bytes of a sealed section's key check value, stored after its nonce.

    MAX_TRAILER_SIZE = 8192  # Max bytes of the descriptor trailer of a LOOP, an ENTRIES, a FUNCTION, a NEURAL or a CALIBRATION image, count byte included. A SCHEDULE image's trailer takes its whole `MAX_SCHEDULE_IMAGE_SIZE`.

    SEAL_NONCE_SIZE = 16  # Bytes of the CTR nonce stored before a sealed bytecode section.

    POLL_FLAG_NE = 1  # `OP_POLL_REG` flags bit: wait until the masked value differs from the operand.

    POLL_FLAG_SOFT = 2  # `OP_POLL_REG` flags bit: a timeout raises the run's soft-miss flag and continues instead of faulting.

    NXS_MAJOR = 1  # NXS image format major, the product version's major.

    NXS_MINOR = 4  # NXS image format minor, the product version's minor.

    NXS_PATCH = 0  # The product version's patch, the third byte of `RELEASE_VALUE`.

    NXS_MINOR_FIRST = 3  # The first minor of `NXS_MAJOR` whose header layout this firmware reads.

    NXS_HEADER_SIZE = 16  # Bytes of an image's fixed header, which the personality's name follows.

    VM_MAX_PROGRAM_SIZE = 4096  # Max bytecode bytes one driver program may carry.

    VM_HOST_PROGRAM_SIZE = 8192  # Max bytecode bytes an NXS Hub image may carry.

    VM_HOST_PROGRAM_HEADROOM = 2048  # Bytes of `VM_HOST_PROGRAM_SIZE` a shipped NXS Hub image leaves free, a quarter, so the program grows without a buffer change.

    MAX_DRIVER_IMAGE_SIZE = 8192  # Max serialized `.nxs` image size (header + metadata + bytecode).

    MAX_SCHEDULE_IMAGE_SIZE = 32768  # Max serialized schedule image size, the most a SCHEDULE image and its descriptor trailer take.

    MAX_FUNCTION_IMAGE_SIZE = 65536  # Max bytes of a FUNCTION image, its head, trailer, pad and body.

    MAX_NEURAL_IMAGE_SIZE = 2097152  # Max bytes of a NEURAL image, its head, trailer, pad and body.

    MAX_CALIBRATION_IMAGE_SIZE = 1024  # Max bytes of a CALIBRATION image, its head, trailer, pad and body.

    BODY_ALIGN = 64  # The alignment of an image's body in the image: it starts at the first multiple of this past the trailer, and the pad bytes before it read 0.

    BUS_KIND_NONE = 255  # `BusConfig::kind` value for a default-constructed (unset) profile. A parsed profile always carries a real bus kind; absence of profiles is `num_bus_profiles == 0`, not this value on the wire.

    MAX_BUS_PROFILES = 3  # Max per-bus communication profiles in one image (i2c + spi, or uart).

    MAX_PARAMS = 16  # Max parameters one driver image declares, the rows of its `PARAMS` record.

    MAX_PATCH_SITES = 2  # Max bytecode sites one parameter may patch on a runtime set.

    MAX_PARAM_VALUES = 16  # Max enum values (or the [min, max] pair) a single parameter declares.

    MAX_OUTPUTS = 16  # Max output fields one driver image can declare.

    MAX_OUTPUT_ROWS = 16  # Output rows an image declares at most.

class FieldSemantics:

    class FieldSemantic:
        """
        Output-field semantic category codes.

        Carried per output field in the NXS image and exposed through both
        host interfaces (the Cyphal GetOutputInfo service and the I²C
        descriptor window). Lets a consumer categorize a field — "this is the
        accelerometer X axis" — without parsing its name. GENERIC (0) is the
        fallback for anything unrecognized. Append only — never renumber.

        Per-value routing metadata is the single source for the SI
        projection: `si_unit` is the canonical unit the compiler enforces
        (omitted = authored unit, no enforcement), `bucket`/`slot` place the
        field on its standard subject (omitted = NONE, RawSample-only), and
        `group: geodetic` marks the fields the mapper assembles into one
        completeness-gated PointStateVarTs instead of routing by bucket.
        """
        GENERIC = 0
        ACCEL_X = 1
        ACCEL_Y = 2
        ACCEL_Z = 3
        GYRO_X = 4
        GYRO_Y = 5
        GYRO_Z = 6
        MAG_X = 7
        MAG_Y = 8
        MAG_Z = 9
        TEMPERATURE = 10
        PRESSURE = 11
        HUMIDITY = 12
        NMEA = 13
        LATITUDE = 14
        LONGITUDE = 15
        ALTITUDE = 16
        VEL_NORTH = 17
        VEL_EAST = 18
        VEL_DOWN = 19
        POS_H_ACC = 20
        POS_V_ACC = 21
        VEL_S_ACC = 22
        ANGLE = 23
        VOLTAGE = 24
        CURRENT = 25
        DISTANCE = 26
        FORCE = 27
        FREQUENCY = 28
        LUMINANCE = 29
        MASS = 30
        TORQUE = 31
        SPEED = 32
        FLOW = 33
        TIME_OF_WEEK = 34
        FIX_TYPE = 35

        _NAMES = {
            0: 'GENERIC',
            1: 'ACCEL_X',
            2: 'ACCEL_Y',
            3: 'ACCEL_Z',
            4: 'GYRO_X',
            5: 'GYRO_Y',
            6: 'GYRO_Z',
            7: 'MAG_X',
            8: 'MAG_Y',
            9: 'MAG_Z',
            10: 'TEMPERATURE',
            11: 'PRESSURE',
            12: 'HUMIDITY',
            13: 'NMEA',
            14: 'LATITUDE',
            15: 'LONGITUDE',
            16: 'ALTITUDE',
            17: 'VEL_NORTH',
            18: 'VEL_EAST',
            19: 'VEL_DOWN',
            20: 'POS_H_ACC',
            21: 'POS_V_ACC',
            22: 'VEL_S_ACC',
            23: 'ANGLE',
            24: 'VOLTAGE',
            25: 'CURRENT',
            26: 'DISTANCE',
            27: 'FORCE',
            28: 'FREQUENCY',
            29: 'LUMINANCE',
            30: 'MASS',
            31: 'TORQUE',
            32: 'SPEED',
            33: 'FLOW',
            34: 'TIME_OF_WEEK',
            35: 'FIX_TYPE',
        }

    class SubjectBucket:
        """
        The standard subject a semantic output field maps onto.

        The vector and named-scalar spine quantities get a dedicated bucket
        each; the long tail of single-value SI quantities shares SCALAR,
        whose slot is the scalar-kind index (semantic − SCALAR_SEM_FIRST).
        Indexes the device-wide per-subject decimation array. Append only,
        never renumber.
        """
        NONE = 0  # No standard subject: GENERIC, non-SI, and the geodetic group
        ACCELERATION = 1
        ANGULAR_VELOCITY = 2
        MAGNETIC_FIELD = 3
        TEMPERATURE = 4
        PRESSURE = 5
        SCALAR = 6

        _NAMES = {
            0: 'NONE',
            1: 'ACCELERATION',
            2: 'ANGULAR_VELOCITY',
            3: 'MAGNETIC_FIELD',
            4: 'TEMPERATURE',
            5: 'PRESSURE',
            6: 'SCALAR',
        }

    NUM_FIELD_SEMANTICS = 36
    NUM_SUBJECT_BUCKETS = 7
    SCALAR_SEM_FIRST = 23
    SCALAR_SEM_LAST = 33
    NUM_SCALAR_KINDS = 11

    # Canonical SI unit per semantic code; a semantic absent here carries an
    # authored unit (no enforcement).
    FIELD_SEMANTIC_UNIT = {
        1: 'm/s^2',  # ACCEL_X
        2: 'm/s^2',  # ACCEL_Y
        3: 'm/s^2',  # ACCEL_Z
        4: 'rad/s',  # GYRO_X
        5: 'rad/s',  # GYRO_Y
        6: 'rad/s',  # GYRO_Z
        7: 'tesla',  # MAG_X
        8: 'tesla',  # MAG_Y
        9: 'tesla',  # MAG_Z
        10: 'kelvin',  # TEMPERATURE
        11: 'pascal',  # PRESSURE
        14: 'rad',  # LATITUDE
        15: 'rad',  # LONGITUDE
        16: 'm',  # ALTITUDE
        17: 'm/s',  # VEL_NORTH
        18: 'm/s',  # VEL_EAST
        19: 'm/s',  # VEL_DOWN
        20: 'm',  # POS_H_ACC
        21: 'm',  # POS_V_ACC
        22: 'm/s',  # VEL_S_ACC
        23: 'rad',  # ANGLE
        24: 'V',  # VOLTAGE
        25: 'A',  # CURRENT
        26: 'm',  # DISTANCE
        27: 'N',  # FORCE
        28: 'Hz',  # FREQUENCY
        29: 'cd/m^2',  # LUMINANCE
        30: 'kg',  # MASS
        31: 'N*m',  # TORQUE
        32: 'm/s',  # SPEED
        33: 'm^3/s',  # FLOW
        34: 's',  # TIME_OF_WEEK
    }

    # SubjectBucket value per semantic code.
    FIELD_SEMANTIC_BUCKET = {
        0: 0,  # GENERIC -> NONE
        1: 1,  # ACCEL_X -> ACCELERATION
        2: 1,  # ACCEL_Y -> ACCELERATION
        3: 1,  # ACCEL_Z -> ACCELERATION
        4: 2,  # GYRO_X -> ANGULAR_VELOCITY
        5: 2,  # GYRO_Y -> ANGULAR_VELOCITY
        6: 2,  # GYRO_Z -> ANGULAR_VELOCITY
        7: 3,  # MAG_X -> MAGNETIC_FIELD
        8: 3,  # MAG_Y -> MAGNETIC_FIELD
        9: 3,  # MAG_Z -> MAGNETIC_FIELD
        10: 4,  # TEMPERATURE -> TEMPERATURE
        11: 5,  # PRESSURE -> PRESSURE
        12: 0,  # HUMIDITY -> NONE
        13: 0,  # NMEA -> NONE
        14: 0,  # LATITUDE -> NONE
        15: 0,  # LONGITUDE -> NONE
        16: 0,  # ALTITUDE -> NONE
        17: 0,  # VEL_NORTH -> NONE
        18: 0,  # VEL_EAST -> NONE
        19: 0,  # VEL_DOWN -> NONE
        20: 0,  # POS_H_ACC -> NONE
        21: 0,  # POS_V_ACC -> NONE
        22: 0,  # VEL_S_ACC -> NONE
        23: 6,  # ANGLE -> SCALAR
        24: 6,  # VOLTAGE -> SCALAR
        25: 6,  # CURRENT -> SCALAR
        26: 6,  # DISTANCE -> SCALAR
        27: 6,  # FORCE -> SCALAR
        28: 6,  # FREQUENCY -> SCALAR
        29: 6,  # LUMINANCE -> SCALAR
        30: 6,  # MASS -> SCALAR
        31: 6,  # TORQUE -> SCALAR
        32: 6,  # SPEED -> SCALAR
        33: 6,  # FLOW -> SCALAR
        34: 0,  # TIME_OF_WEEK -> NONE
        35: 0,  # FIX_TYPE -> NONE
    }

    # Slot within the routed subject (vector axis / scalar-kind index).
    FIELD_SEMANTIC_SLOT = {
        0: 0,  # GENERIC
        1: 0,  # ACCEL_X
        2: 1,  # ACCEL_Y
        3: 2,  # ACCEL_Z
        4: 0,  # GYRO_X
        5: 1,  # GYRO_Y
        6: 2,  # GYRO_Z
        7: 0,  # MAG_X
        8: 1,  # MAG_Y
        9: 2,  # MAG_Z
        10: 0,  # TEMPERATURE
        11: 0,  # PRESSURE
        12: 0,  # HUMIDITY
        13: 0,  # NMEA
        14: 0,  # LATITUDE
        15: 0,  # LONGITUDE
        16: 0,  # ALTITUDE
        17: 0,  # VEL_NORTH
        18: 0,  # VEL_EAST
        19: 0,  # VEL_DOWN
        20: 0,  # POS_H_ACC
        21: 0,  # POS_V_ACC
        22: 0,  # VEL_S_ACC
        23: 0,  # ANGLE
        24: 1,  # VOLTAGE
        25: 2,  # CURRENT
        26: 3,  # DISTANCE
        27: 4,  # FORCE
        28: 5,  # FREQUENCY
        29: 6,  # LUMINANCE
        30: 7,  # MASS
        31: 8,  # TORQUE
        32: 9,  # SPEED
        33: 10,  # FLOW
        34: 0,  # TIME_OF_WEEK
        35: 0,  # FIX_TYPE
    }

    # DSDL type and wire shape per SubjectBucket value.
    SUBJECT_BUCKET_TYPE = {
        1: 'uavcan.si.sample.acceleration.Vector3.1.0',  # ACCELERATION
        2: 'uavcan.si.sample.angular_velocity.Vector3.1.0',  # ANGULAR_VELOCITY
        3: 'uavcan.si.sample.magnetic_field_strength.Vector3.1.0',  # MAGNETIC_FIELD
        4: 'uavcan.si.sample.temperature.Scalar.1.0',  # TEMPERATURE
        5: 'uavcan.si.sample.pressure.Scalar.1.0',  # PRESSURE
        6: 'uavcan.si.sample.<quantity>.Scalar.1.0',  # SCALAR
    }
    SUBJECT_BUCKET_WIRE_SHAPE = {
        1: 'vector3',  # ACCELERATION
        2: 'vector3',  # ANGULAR_VELOCITY
        3: 'vector3',  # MAGNETIC_FIELD
        4: 'scalar',  # TEMPERATURE
        5: 'scalar',  # PRESSURE
        6: 'scalar_block',  # SCALAR
    }

class GpsTime:

    GPS_EPOCH_UNIX_S = 315964800  # Unix seconds of the GPS epoch (1980-01-06 00:00:00 UTC).

    GPS_UTC_LEAP_S = 18  # GPS−UTC leap-second offset; bump on the next announced leap second.

    GPS_WEEK_S = 604800  # Seconds per GPS week (iTOW rolls over at this bound).

class NxsMcuboot:

    IMAGE_MAGIC = 2532554813  # First word of an MCUboot image header.

    TLV_INFO_MAGIC = 26887  # Magic of the unprotected TLV info word after the image.

    IMAGE_HEADER_SIZE = 32  # Fixed MCUboot image-header length, in bytes.

    TLV_INFO_SIZE = 4  # Length of the TLV info word (magic u16, total u16).

    UPDATE_IMAGE_MAX_SIZE = 221184  # Largest update image the bootloader will swap in, in bytes.

    TLV_KEYHASH = 1  # Type of the unprotected TLV that carries the SHA-256 of the signing key's public half.

    KEYHASH_SIZE = 32  # Bytes of a KEYHASH TLV's value, a SHA-256.

class NxsMap:

    class MapReg:
        """
        The NXS Device Interface, one layout at every door of every device, 16-bit register pointer.

        Every NXS device serves this map at each of its doors, one I²C
        address each. A pod answers at two doors on one peripheral. Its pod
        door is the tool's and the daemon's: it serves every cell. Its camera
        door is the capture stack's door at frame rate: it serves the header,
        the cells of the camera personality's rows re-indexed from 0, the
        description of that personality and its serial, and reads 0 in the
        pod's cells. An NXS Camera serves one door from its own logic, its
        description a ROM. A host kernel driver that knows no sensor builds a
        control from each row of the description at probe and asks for
        changes in the row's unit. The device converts each request to its
        hardware with the law it holds.

        The host hard-codes the header alone, `0x0000` to `0x00FF`, which a
        read latches whole. The header's region table names every other
        region the door serves by type, base and size: the cells, the
        description window, and the pod's samples, store and device regions,
        and a module's description of its outputs.
        The cells region holds five arrays of `ROW_CAPACITY` u32 cells:
        `LIVE`, `MIN`, `MAX`, `STEP` and `STAGED`, row i at offset 4 i of
        each. The addresses below are a pod's, at `POD_ROW_CAPACITY` rows; a
        device of another capacity lays its arrays out from its own table
        entry. The description is read once through the 32 KB window at
        `DESCRIPTION` by `DESC_PAGE`, `DESC_SIZE` bytes in all: one trailer
        per personality the door serves. No descriptor row, mode table or
        output row sits in the map.

        The map is flat and stateless: a 2-byte register pointer, high byte
        first, no selector, so two hosts, a kernel driver and the tool never
        disturb each other. A transaction that writes one pointer byte
        addresses `0x00NN`, so a tool of the first host interface reads the
        ID at 0 and the byte at 0x19, which reads 0 here, and refuses cleanly.
        Multi-byte cells are little-endian. Written bytes auto-increment. A
        commit stages its rows by writing their `STAGED` cells, which marks
        them; the device paints `RUN_MS` for the marked set at each staging
        transaction's stop; `COMMIT` 1 applies the set and `COMMIT` 2 discards
        it. A session, an upload, a firmware update or a model update, is a
        sequence of chunk writes that each carry their own cursor, so nothing
        survives between two transactions. Reserved cells read 0 and ignore
        writes.

        The cells a driver door serves carry `door: driver`, and the
        generators derive the door's predicate, its spans and the kernel
        drivers' header from that flag alone.

        The parameter rows are every personality's rows, the owning
        personality in `ROW_FLAG_OWNER`. A commit names rows of one owner
        and one kind. A pod's cells hold `POD_ROW_CAPACITY` rows; the layout
        allows `ROW_CAPACITY_MAX`.
        """
        MAP_ID = 0  # `MAP_ID_VALUE` at every door of every device.
        DOOR = 1  # `Door`: 1 the device's main door, 2 a driver door a host kernel driver owns.
        STATE = 2  # `MapState`: INERT, READY, BUSY or FAULT, the state of the commit engine both doors share. Live single-byte state, untearable under a host's read.
        ERROR = 3  # Positive errno of the commit that last ended FAULT, in the device's numbering, 0 otherwise. The next accepted `COMMIT` clears it.
        FW_VERSION_MAJOR = 4  # The running firmware's major version, an NXS Camera's bitstream version.
        FW_VERSION_MINOR = 5
        APPLY_COUNT = 10  # Wrapping count of commits that ended READY with a row applied, at either door. A driver reads it before and after a commit to tell its own verdict from the last.
        FAULT_COUNT = 11  # Wrapping count of commits that ended FAULT.
        OUTPUT_COUNT = 12  # Fields of the running loop's sample, the `OUTPUTS` record's rows; 0 without a loop and at the camera door.
        SAMPLE_SIZE = 13  # Bytes of one sample record's data, at most `SAMPLE_RECORD_DATA_MAX`; 0 while no sampling personality runs.
        SAMPLE_COUNT = 14  # u16 LE wrapping count of samples the running personality produced.
        RUN_MS = 16  # u16 LE milliseconds: how long the commit of the staged rows takes, from the `COMMIT` byte to READY, the device's own lateness included. The device paints it at the stop of every transaction that wrote a `STAGED` cell; with nothing staged it reads the time the device ends an empty set's commit in, 9 ms on a pod. The host reads it, writes `COMMIT`, keeps the bus silent that long and reads `STATE` once; BUSY then is the device's failure. A pod computes it from the kinds of the staged rows and `BOUND_LATENESS_MS`. While `STATE` reads BUSY it reads the bound left of the run in flight, the time painted for its set less the time since its `COMMIT` stop, 0 past it: a host that finds BUSY waits it once and reads `STATE` again. At the run's end it reads the marked set's time again.
        PARAM_COUNT = 18  # u16 LE: rows this door serves. The camera door counts the camera personality's rows, the pod door every personality's.
        ROW_CAPACITY = 20  # u16 LE: rows the `CELLS` region holds, at most `ROW_CAPACITY_MAX`; `POD_ROW_CAPACITY` on a pod.
        PERSONALITY_COUNT = 22  # Personalities this door serves, the trailers of its description: 1 at a camera door, 0 while no camera personality runs; at a pod door the running personalities, the served camera personality first, then the running sampling personality, then the pod's own trailer last.
        REGION_COUNT = 23  # Entries of `REGION_TABLE`, at most `REGION_TABLE_MAX`.
        MODULE_KIND = 24  # `ModuleKind`: what the device is, so a tool tells a pod from an NXS Camera or an NXS Module.
        VM_STATE = 26  # `VmState` of the main VM, or on an NXS Module of the schedule of the root the last `Cmd::ACTIVATE` named; 0 at the camera door.
        RUNNER_STATE = 27  # `RunnerState` of the sample runner.
        DESCRIPTOR_EPOCH = 30  # Wrapping count of changes of the description the door serves: 0 until the first load, then +1 on every load, so a host that reads it before and after a description read knows the bytes are one description. The camera door's moves at a load or a clear of the camera personality alone, the NXS Pod door's at a load of any personality. It reads 0 while a load the NXS Pod has not followed moves a personality the door describes: the camera door's alone, any at the NXS Pod door.
        FW_VERSION_PATCH = 31
        CLICK_ADDR = 32  # The latched mikroBUS I²C address of the running sampling personality, 0 while none runs on a mikroBUS device.
        VM_ERROR = 33  # The VM error byte of the main VM: 0 while healthy, else the code the faulting personality left.
        PROBE_RETRIES = 34  # Probe attempts that failed since the sampling personality last started, wrapping past 255. 0 once it measures.
        STATUS = 35  # `STATUS_*` bits, one byte for a cheap poll: a sample is ready, the VM is in error, an NXS Module runs steady, the runner runs.
        CALIBRATION_EPOCH = 36  # The calibration record's change counter, +1 on every apply: a host reads it, `CALIBRATION`, and it again.
        RELEASE = 38  # `RELEASE_VALUE`, u32 LE: the release this device runs, its MAJOR, MINOR and PATCH one byte each from the low byte up, then 0. A host reads a device of its own MAJOR at any MINOR and PATCH and ignores the cells, ids and record types it does not know. It refuses another MAJOR.
        DESC_SIZE = 42  # u32 LE: bytes of the description, every trailer the door serves.
        DESC_PAGE = 46  # u16 LE, read-write: the `DESC_PAGE_SIZE` page of the description the `DESCRIPTION` window serves, 0 at power-on.
        COMMIT = 48  # Write `COMMIT_APPLY` to apply the staged set, `COMMIT_DISCARD` to clear it. Accepted in READY or FAULT: the apply takes the marked rows at the stop, turns BUSY, judges the set, applies it and ends READY or FAULT. Ignored while BUSY or INERT. Reads 0.
        PROBE = 49  # `ProbeVerdict`: how the last run of the door's personality's `probe()` ended. The main door serves the sampling personality's, a driver door the camera personality's. UNKNOWN until the probe runs after a boot or an upload.
        CMD_ARG = 64  # The argument of the next `CMD`: a `StoreSocket` for `DELETE` and `ACTIVATE`, a FILE socket for `FILE_BEGIN` or 0 for the model partition, the procedure's place for `PROC_START`, the socket bit and the program's row for `RUN_PROGRAM`, else 0. Written in the same transaction as `CMD`.
        CMD = 65  # `Cmd` dispatch, taken at the transaction's stop. Bit `CMD_DOORBELL_BIT` is optional.
        CMD_ERROR = 66  # Result of the last command: 0, a positive errno, or `CMD_ERR_PENDING` while it runs.
        CMD_COUNT = 67  # Wrapping count of commands taken, so a host tells its command's result from the previous one's.
        UPLOAD_SIZE = 68  # u16 LE: the size of the image an upload session delivers. Writing it opens the session; `Cmd::LOAD` closes it.
        DFU_PHASE = 70  # `DfuPhase` of the firmware-update or file session.
        DFU_ACK = 71  # Wrapping count of DFU chunks taken, untearable under a poll.
        PROC_STATE = 72  # `ProcState` of the procedure the running personality runs: idle, waiting, running or collecting.
        PROC_DETAIL = 73  # The procedure's progress on the scale its personality's `INSTANCE_CAL` record names: a percent, or the coverage a collection reached.
        SESSION = 74  # `Session`: which session the device holds, so a host knows before it writes: none, an upload, a firmware update or a model update.
        REGION_TABLE = 128  # `REGION_COUNT` entries of `REGION_ENTRY_SIZE` bytes, `RegionField` fields: every region this door serves by type, base and size. A host addresses the regions through it and hard-codes nothing past the header.
        LIVE = 4096  # Cell i at `LIVE + 4 i`: the value of row i in effect, in the row's unit, repainted after every commit; two's complement when signed.
        MIN = 4352  # Cell i at `MIN + 4 i`: the lowest value row i takes in effect; 0 for an enum row.
        MAX = 4608  # Cell i at `MAX + 4 i`: the highest value row i takes in effect; the count minus one for an enum row.
        STEP = 4864  # Cell i at `STEP + 4 i`: the increment of row i in effect; 1 for an enum row, 0 while the row takes no value.
        STAGED = 5120  # Cell i at `STAGED + 4 i`, read-write: the host's request for row i. A write marks the row as staged for the next `COMMIT`, and the device paints `RUN_MS` for the marked set at the transaction's stop. A write of a cell at or past `PARAM_COUNT` stores nothing, and the commit of its set ends FAULT with `EINVAL`.
        SERIAL = 24576  # The device's serial, 12 bytes MSB first: the chip's UID96 on a pod, an NXS Camera's own serial, NUL-padded.
        BUILD_INFO = 24592  # `BUILD_INFO_SIZE` bytes: the firmware's build record, NUL where a device serves none; a main door's alone.
        SEAL_CHECK = 24656  # `SEAL_CHECK_SIZE` bytes: the check value of the key the firmware unseals a sealed section with (`IMAGE_FLAG_KEY_CHECK`), zeros where a device serves none; a main door's alone.
        KEYHASH = 24672  # `KEYHASH_SIZE` bytes: the KEYHASH TLV of the image the firmware runs, the SHA-256 of the key its bootloader took, zeros where a device serves none; a main door's alone.
        TIME_SYNC = 24768  # `TIME_SYNC_RECORD_SIZE` bytes, read-write: the host's clock relation. The device applies the record at the write's stop and serves the relation in effect. A `DEVICE` entry lists it by `REGION_FLAG_TIME_SYNC`.
        CALIBRATION = 24832  # Read-write: the running personality's calibration record in effect, in the layout and of the size its `INSTANCE_CAL` record names. A write patches the staged copy at the written offsets, and `Cmd::CALIB_APPLY` validates it, applies it and bumps `CALIBRATION_EPOCH`. A `DEVICE` entry lists it by `REGION_FLAG_CALIBRATION`.
        DIAG = 25088  # `DIAG_COUNTER_COUNT` u16 LE cells, `DiagCounter` order, read-only; the cells past the named counters read 0. A `DEVICE` entry lists it by `REGION_FLAG_DIAG`.
        CONTEXT = 25344  # `CONTEXT_SERVED_SIZE` bytes, read-only: the head and the first two slices of a port Context the owner wrote, as the device last read them. A `DEVICE` entry lists it by `REGION_FLAG_CONTEXT`.
        SAMPLE_RECORD = 25600  # The latest sample record: `SAMPLE_RECORD_*` offsets. A read latches it at its first byte.
        SAMPLE_BURST = 25856  # The sample queue: a read that writes a u16 LE cursor after the pointer serves `SAMPLE_BURST_*` from that index.
        STORE_DIRECTORY = 26112  # `STORE_SOCKETS_MAX` entries of `STORE_ENTRY_SIZE` bytes, entry i the socket i (`StoreSocket`), `StoreEntry` fields; a socket the device does not have reads EMPTY. The sockets 8 to 31 are entries of `STORE_DIRECTORY_UPPER`.
        STORE_CRC = 26240  # `STORE_TABLE_SOCKETS` u32 LE cells, read-only: cell i the CRC-32 of what socket i holds, an image or a file, 0 for an empty socket and for one the device does not have.
        UPLOAD_CHUNK = 26368  # One chunk of an image upload: `TRANSFER_CURSOR_OFF` u32 LE byte offset, a multiple of `TRANSFER_CHUNK_MAX`, then up to `TRANSFER_CHUNK_MAX` bytes. The device stores the chunk at the stop.
        DFU_CHUNK = 26624  # One chunk of a firmware image or of a file, the same shape. A firmware session is open between `Cmd::DFU_BEGIN` and `Cmd::DFU_FINISH`, a file session between `Cmd::FILE_BEGIN` and `Cmd::FILE_FINISH`.
        FILE = 26880  # `MODEL_SIZE` bytes, read-write, `FileField` fields: the record of the file the model partition holds, and a FILE socket's during a file session `Cmd::FILE_BEGIN` opened on it. A write stages the record the next `Cmd::FILE_FINISH` holds the bytes to.
        STORE_DIRECTORY_UPPER = 27136  # `STORE_TABLE_SOCKETS` less `STORE_SOCKETS_MAX` entries of `STORE_ENTRY_SIZE` bytes, entry i the socket 8 + i (`StoreSocket`), `StoreEntry` fields. A device of `STORE_SOCKETS_MAX` sockets reads 0 here, so its sockets 8 to 31 read EMPTY.
        OUTPUTS = 28672  # `DEVICE_OUTPUTS_MAX` rows of `OUTPUT_ROW_SIZE` bytes, `OutputRowField` fields, read-only: the device's description of its outputs. A row whose door reads `OutputDoor::NONE` holds no output.
        GENERATION = 29184  # `GENERATION_SIZE` bytes, read-only: the first 16 bytes of the SHA-256 the tool computes over the generation the description belongs to, zeros for none.
        DESCRIPTION = 32768  # The `DESCRIPTION` region, `RegionType::DESCRIPTION`: a `DESC_PAGE_SIZE` window onto page `DESC_PAGE` of the description, `DESC_SIZE` bytes in all. The description is one trailer per personality this door serves, in order: a count byte, then records of a 1-byte `TrailerRecord` type, a u16 LE length and the bytes. Rows are numbered from 0 across the trailers in record order. A pod serves the personalities it runs, the pod's own rows as the last trailer; a stored personality that is not running is listed in `STORE_DIRECTORY` alone. An NXS Camera serves a ROM.

        _NAMES = {
            0: 'MAP_ID',
            1: 'DOOR',
            2: 'STATE',
            3: 'ERROR',
            4: 'FW_VERSION_MAJOR',
            5: 'FW_VERSION_MINOR',
            10: 'APPLY_COUNT',
            11: 'FAULT_COUNT',
            12: 'OUTPUT_COUNT',
            13: 'SAMPLE_SIZE',
            14: 'SAMPLE_COUNT',
            16: 'RUN_MS',
            18: 'PARAM_COUNT',
            20: 'ROW_CAPACITY',
            22: 'PERSONALITY_COUNT',
            23: 'REGION_COUNT',
            24: 'MODULE_KIND',
            26: 'VM_STATE',
            27: 'RUNNER_STATE',
            30: 'DESCRIPTOR_EPOCH',
            31: 'FW_VERSION_PATCH',
            32: 'CLICK_ADDR',
            33: 'VM_ERROR',
            34: 'PROBE_RETRIES',
            35: 'STATUS',
            36: 'CALIBRATION_EPOCH',
            38: 'RELEASE',
            42: 'DESC_SIZE',
            46: 'DESC_PAGE',
            48: 'COMMIT',
            49: 'PROBE',
            64: 'CMD_ARG',
            65: 'CMD',
            66: 'CMD_ERROR',
            67: 'CMD_COUNT',
            68: 'UPLOAD_SIZE',
            70: 'DFU_PHASE',
            71: 'DFU_ACK',
            72: 'PROC_STATE',
            73: 'PROC_DETAIL',
            74: 'SESSION',
            128: 'REGION_TABLE',
            4096: 'LIVE',
            4352: 'MIN',
            4608: 'MAX',
            4864: 'STEP',
            5120: 'STAGED',
            24576: 'SERIAL',
            24592: 'BUILD_INFO',
            24656: 'SEAL_CHECK',
            24672: 'KEYHASH',
            24768: 'TIME_SYNC',
            24832: 'CALIBRATION',
            25088: 'DIAG',
            25344: 'CONTEXT',
            25600: 'SAMPLE_RECORD',
            25856: 'SAMPLE_BURST',
            26112: 'STORE_DIRECTORY',
            26240: 'STORE_CRC',
            26368: 'UPLOAD_CHUNK',
            26624: 'DFU_CHUNK',
            26880: 'FILE',
            27136: 'STORE_DIRECTORY_UPPER',
            28672: 'OUTPUTS',
            29184: 'GENERATION',
            32768: 'DESCRIPTION',
        }

        # (start, width) of each cell the driver door serves.
        DRIVER_DOOR_SPANS = (
            (0, 1),  # MAP_ID
            (1, 1),  # DOOR
            (2, 1),  # STATE
            (3, 1),  # ERROR
            (4, 1),  # FW_VERSION_MAJOR
            (5, 1),  # FW_VERSION_MINOR
            (10, 1),  # APPLY_COUNT
            (11, 1),  # FAULT_COUNT
            (16, 2),  # RUN_MS
            (18, 2),  # PARAM_COUNT
            (20, 2),  # ROW_CAPACITY
            (22, 1),  # PERSONALITY_COUNT
            (23, 1),  # REGION_COUNT
            (24, 1),  # MODULE_KIND
            (30, 1),  # DESCRIPTOR_EPOCH
            (31, 1),  # FW_VERSION_PATCH
            (38, 4),  # RELEASE
            (42, 4),  # DESC_SIZE
            (46, 2),  # DESC_PAGE
            (48, 1),  # COMMIT
            (49, 1),  # PROBE
            (128, 128),  # REGION_TABLE
            (4096, 256),  # LIVE
            (4352, 256),  # MIN
            (4608, 256),  # MAX
            (4864, 256),  # STEP
            (5120, 256),  # STAGED
            (24576, 12),  # SERIAL
            (32768, 32768),  # DESCRIPTION
        )

    class MapState:
        """
        `MapReg::STATE` values.
        """
        INERT = 0  # The door serves no rows a commit takes yet: no personality runs at it, or no configure of the served personality has ended DONE. A `COMMIT` is ignored. A pod's main door takes the device's own rows and powers up READY; its driver door reads INERT until a run configures the camera.
        READY = 1  # Configured and no commit in flight.
        BUSY = 2  # A commit runs and the device masters its own bus. The host sends nothing until the painted `RUN_MS` has passed. `RUN_MS` reads the bound left of the run.
        FAULT = 3  # The last commit failed, `MapReg::ERROR` says why. The next accepted `COMMIT` clears it.

        _NAMES = {
            0: 'INERT',
            1: 'READY',
            2: 'BUSY',
            3: 'FAULT',
        }

    class ProbeVerdict:
        """
        `MapReg::PROBE` values: what the last probe of a door's personality learned about the device behind it.

        A personality's probe is its identity check, and its `ProbeStrength`
        in the image header names what a passed probe proves. The device
        maps a passed probe to the verdict of that strength, so a host knows
        whether the head or the click answers as the part the personality
        drives, merely answers, or answers as another part.
        """
        UNKNOWN = 0  # The probe has not run since the boot or since the last upload, or a configure the door took has not ended it yet.
        SILENT = 1  # No device acknowledged a transaction of the probe.
        MISMATCH = 2  # A device acknowledged a transaction of the probe, and the probe failed: the device is another part.
        ANSWERS = 3  # A `PRESENCE` probe passed: a device acknowledged, and the personality cannot tell its part.
        CONSISTENT = 4  # A `SIGNATURE` probe passed: the device's datasheet reset values hold, which no other shipped personality's part shares.
        IDENTIFIED = 5  # An `ID` probe passed: a register that names the part holds the personality's part.

        _NAMES = {
            0: 'UNKNOWN',
            1: 'SILENT',
            2: 'MISMATCH',
            3: 'ANSWERS',
            4: 'CONSISTENT',
            5: 'IDENTIFIED',
        }

    class ModuleKind:
        """
        `MapReg::MODULE_KIND` values: the class of the device, a code a host prints and needs for nothing else. A host describes a door by its description: every trailer's `PORTS`, `ENTRIES` and `VALUES` records carry its device's ports, programs and output values, a pod's own trailer the pod's. A host reads a code it does not know as a device's own class.
        """
        POD = 1  # A device that stores and runs personalities: a `STORE` region, a VM, the trailers of the personalities it runs and its own trailer last. An NXS Pod is one.
        FIXED = 3  # A device that serves its description from its own logic, a ROM, with no store and no VM. An NXS Camera is one.
        MODULE = 4  # A compute module that serves this map and runs schedules on its own executor (`Cmd::ACTIVATE`). An NXS Module is one.

        _NAMES = {
            1: 'POD',
            3: 'FIXED',
            4: 'MODULE',
        }

        # Values no writer emits and every reader skips or refuses; their numbers stay reserved.
        RETIRED = frozenset({2})

    class Door:
        """
        `MapReg::DOOR` values: which door of a device a host reads.
        """
        MAIN = 1  # The device's main door: every region the device serves, and every personality's rows. A pod's pod door.
        DRIVER = 2  # A door one host kernel driver owns: one personality's rows alone, re-indexed from 0, and its description. The personality it serves comes first at the main door, so both doors agree on its rows' indices. A pod's camera door is one, and so is an NXS Camera's one door.

        _NAMES = {
            1: 'MAIN',
            2: 'DRIVER',
        }

    class RegionType:
        """
        `RegionField::TYPE` values: what a region of the table holds.
        """
        NONE = 0  # An unused entry.
        CELLS = 1  # Five arrays of `ROW_CAPACITY` u32 cells: `LIVE`, `MIN`, `MAX`, `STEP`, `STAGED`, each `4 ROW_CAPACITY` bytes, consecutive.
        DESCRIPTION = 2  # The `DESC_PAGE_SIZE` window onto the description.
        SAMPLES = 3  # The latest sample record and the sample queue of a loop.
        STORE = 4  # A pod's personality store: the directory, the upload and DFU chunks, the model.
        DEVICE = 5  # The serial, and at a main door the build record, then the sub-regions the entry's `FLAGS` lists: the time sync, the calibration record, the diagnostics and the Context. A driver door serves the serial alone; a main door that lists none serves the serial and the build.
        OUTPUTS = 6  # A main door's description of the device's own outputs: the output rows and the generation they belong to. A device that lists none describes no output, and a host reads none.

        _NAMES = {
            0: 'NONE',
            1: 'CELLS',
            2: 'DESCRIPTION',
            3: 'SAMPLES',
            4: 'STORE',
            5: 'DEVICE',
            6: 'OUTPUTS',
        }

    class RegionField:
        """
        Byte offsets inside one entry of `MapReg::REGION_TABLE`, `REGION_ENTRY_SIZE` bytes.
        """
        TYPE = 0  # `RegionType`.
        FLAGS = 1  # `REGION_FLAG_*` bits: bit 0 the region takes writes; on a `DEVICE` entry bits 1 to 4 list its sub-regions.
        BASE = 2  # u16 LE: the region's first address, a multiple of 256.
        SIZE = 4  # u16 LE: the region's bytes.

        _NAMES = {
            0: 'TYPE',
            1: 'FLAGS',
            2: 'BASE',
            4: 'SIZE',
        }

    class CellsArray:
        """
        The arrays of a `CELLS` region in their order, each `4 ROW_CAPACITY` bytes: row i's cell of array a sits at the region's `BASE` + 4 (a `ROW_CAPACITY` + i). A host reads the base from the region's `REGION_TABLE` entry and `ROW_CAPACITY` from the header.
        """
        LIVE = 0  # The value of row i in effect, in the row's unit, repainted after every commit; two's complement when signed.
        MIN = 1  # The lowest value row i takes in effect; 0 for an enum row.
        MAX = 2  # The highest value row i takes in effect; the count minus one for an enum row.
        STEP = 3  # The increment of row i in effect; 1 for an enum row, 0 while the row takes no value.
        STAGED = 4  # Read-write: the host's request for row i. A write marks the row as staged for the next `COMMIT`, and the device paints `RUN_MS` for the marked set at the transaction's stop. A write of a cell at or past `PARAM_COUNT` stores nothing, and the commit of its set ends FAULT with `EINVAL`.

        _NAMES = {
            0: 'LIVE',
            1: 'MIN',
            2: 'MAX',
            3: 'STEP',
            4: 'STAGED',
        }

    class RowField:
        """
        Byte offsets inside one row of the `PARAMS` record, `ROW_SIZE` bytes.
        """
        NAME = 0  # ASCII, NUL-padded: the parameter's name, what `nxs set` takes and a custom control carries.
        UNIT = 16  # ASCII, NUL-padded: the unit of every value of the row; fixed per `ParamId` for a standard row, empty for an enum.
        ID = 22  # u16 LE `ParamId`: the standard meaning the host maps to its control, `ParamId::CUSTOM` for a row the host offers by name.
        TYPE = 24  # `ROW_TYPE_*` bits: enum or range, unsigned or signed, an enum's values 16 or 32 bits wide, or in a `ROW_VALUES` record (`ROW_TYPE_LIST`).
        KIND = 25  # `ParamKind`: how a commit of this row runs.
        FLAGS = 26  # `ROW_FLAG_*` bits and the index of the row's trailer in `ROW_FLAG_OWNER`; bit 1 is reserved and reads 0.
        COUNT = 27  # An enum row's value count, at most `ROW_VALUES_MAX`, or `ROW_WIDE_VALUES_MAX` under `ROW_TYPE_WIDE`; 3 for a range row.
        DEFAULT = 28  # u32 LE: the value the row takes when the device configures its sensor.
        VALUES = 32  # An enum row: `COUNT` u16 LE values in the device's order, or u32 LE values under `ROW_TYPE_WIDE`. A range row: min, max and step as u32 LE, then `FRESH_MS` at `ROW_FRESH_MS_AT`, the run values of the device-read bounds at `ROW_BOUND_MIN_AT` and `ROW_BOUND_MAX_AT`, a custom APPLY row's staged run value at `ROW_CUSTOM_RUN_AT`, the rest 0.

        _NAMES = {
            0: 'NAME',
            16: 'UNIT',
            22: 'ID',
            24: 'TYPE',
            25: 'KIND',
            26: 'FLAGS',
            27: 'COUNT',
            28: 'DEFAULT',
            32: 'VALUES',
        }

    class OutputField:
        """
        Byte offsets inside one row of the `OUTPUTS` record, `ROW_SIZE` bytes.
        """
        NAME = 0  # ASCII, NUL-padded: the field's name.
        UNIT = 16  # ASCII, NUL-padded: the unit after scale and offset.
        SEMANTIC = 22  # u16 LE `OutputId`: the standard meaning a bridge promotes to a typed subject, `OutputId::CUSTOM` otherwise.
        TYPE = 24  # `FieldType`: the field's wire type and width.
        FLAGS = 25  # `OUTPUT_FLAG_*` bits: big-endian, a string payload.
        COUNT = 26  # u16 LE: elements of the field, or the width of a string payload.
        AT = 28  # u16 LE: the field's byte position in the sample record's data.
        SCALE = 32  # f64 LE: the factor from the wire value to the unit.
        OFFSET = 40  # f64 LE: the offset after the scale.

        _NAMES = {
            0: 'NAME',
            16: 'UNIT',
            22: 'SEMANTIC',
            24: 'TYPE',
            25: 'FLAGS',
            26: 'COUNT',
            28: 'AT',
            32: 'SCALE',
            40: 'OFFSET',
        }

    class PortField:
        """
        Byte offsets inside one row of the `PORTS` record, `PORT_ROW_SIZE` bytes: a port the personality's device offers.
        """
        NAME = 0  # ASCII, NUL-padded: the port's name, unique in the personality, the name a graph connects (`gmsl.A`).
        TYPE = 16  # `PortType`: a graph connects the port only to a port of its type, and the type says whether a value flows.
        DIRECTION = 17  # `PortDirection`.

        _NAMES = {
            0: 'NAME',
            16: 'TYPE',
            17: 'DIRECTION',
        }

    class PortType:
        """
        `PortField::TYPE` values: what a port connects to, and the attributes a connection of that type solves, the `PortAttributes` table (`attributes` per value: each name and its width in bits). A `VALUE` port carries a value the executor copies while the graph runs; a port of any other type takes a physical connection, whose bytes travel in hardware.

        The solver reads a port's attributes by this table, never by a row's
        name. On every connection it takes the value an end pins and refuses
        two pins that disagree, else it takes the largest value both ends
        offer. The solver stages the solved attributes into both ends'
        staging rows. A bus type solves none: the addresses on a bus are rows
        of the blocks that answer on it. `FEEDS` is the only type rule: an
        output feeds an input of its own type, or of a type its `feeds` names.

        Every id below `PORT_TYPE_FREE_FIRST` is the contract's. A family's
        own type takes an id of `PORT_TYPE_FREE_FIRST` to `PORT_TYPE_FREE_LAST`
        and a name the contract does not hold, and a second family on its id
        or its name is refused.
        """
        CSI = 0  # A MIPI CSI-2 stream: its lanes, the rate of a lane in megabits a second, the virtual channels it carries and its data type; its clock lane's `ClockMode`; the virtual channel an output parks its streams' embedded-data lines on; and the pixel clock in kilohertz an output times its lanes at in place of its cameras' own. The virtual channel of each stream is solved on the physical connection into the host. Where neither end states the clock mode the clock runs continuously, where no output names a channel for them a stream's embedded-data lines ride its own channel, and where no output states a pixel clock the stream keeps its camera's.
        GMSL = 1  # A GMSL link: a serializer's or a GMSL camera's `gmsl` output feeds an NXS Hub's link input. Its attribute is the forward rate in megabits a second.
        I2C = 2  # An I²C bus; the one source connected to a control input masters it.
        CYPHAL_CAN = 3  # A Cyphal/CAN bus.
        CYPHAL_SERIAL = 4  # A Cyphal/serial link.
        USB = 5  # A USB port.
        UART = 6  # A UART.
        CSI_SENSOR = 7  # One sensor's CSI-2 stream: its lanes, the rate of a lane, its data type and its clock lane's `ClockMode`. It feeds a sensor stream input or a CSI input. `describe` prints it as `csi`, the word of a CSI port, and its attributes tell the two apart.
        CLICK = 8  # A mikroBUS socket.
        VALUE = 9  # A value the executor copies from an output into the inputs connected to it: its width in bits, 32 at most. Its unit is the open ASCII unit of the row behind it, the row of its name, or of `<row>_in` the row it commits, and a connection compares two ends' units as text. The block's `VALUES` record lists its value outputs.
        CONNECTOR = 10  # A cable or board connector, a bus port whose members are the lines it carries, the block's ports named `<connector>.<member>`. A connection of two connectors pairs each output or bus member with the input member of the other connector whose type it feeds.
        GPIO = 11  # A logic line such as a reset or a trigger: an output drives the input connected to it.
        FRAMES = 12  # The port a camera's frames reach their consumers through, the camera family's. It solves no attribute, and an output of it feeds every input listed for it.
        RECORDS = 13  # A stream of records of one size, which the stream's ends state as rows. It solves no attribute, and an output of it feeds every input listed for it.
        BYTES = 14  # A stream of bytes whose layout the stream's payload row names, an encoder's output for one. It solves no attribute. It feeds a bytes input or a frames input, since an output that takes frames may take encoded bytes, and an output of it feeds every input listed for it.
        RUN = 15  # An execution port: a node's bus that runs the blocks placed on it, and each such block's place on it. It carries no stream and solves no attribute.

        _NAMES = {
            0: 'CSI',
            1: 'GMSL',
            2: 'I2C',
            3: 'CYPHAL_CAN',
            4: 'CYPHAL_SERIAL',
            5: 'USB',
            6: 'UART',
            7: 'CSI_SENSOR',
            8: 'CLICK',
            9: 'VALUE',
            10: 'CONNECTOR',
            11: 'GPIO',
            12: 'FRAMES',
            13: 'RECORDS',
            14: 'BYTES',
            15: 'RUN',
        }

        # The values a port of each value feeds; itself alone when unnamed.
        FEEDS = {
            0: (0,),  # CSI
            1: (1,),  # GMSL
            2: (2,),  # I2C
            3: (3,),  # CYPHAL_CAN
            4: (4,),  # CYPHAL_SERIAL
            5: (5,),  # USB
            6: (6,),  # UART
            7: (7, 0,),  # CSI_SENSOR
            8: (8,),  # CLICK
            9: (9,),  # VALUE
            10: (10,),  # CONNECTOR
            11: (11,),  # GPIO
            12: (12,),  # FRAMES
            13: (13,),  # RECORDS
            14: (14, 12,),  # BYTES
            15: (15,),  # RUN
        }

        # The PortAttributes table: the attributes a connection of each value solves, (name, width in bits) each.
        ATTRIBUTES = {
            0: (("lanes", 8), ("rate_mbps", 16), ("vcs", 8), ("data_type", 8), ("clock_mode", 8), ("embedded_vc", 8), ("pclk_khz", 32),),  # CSI
            1: (("rate_mbps", 16),),  # GMSL
            2: (),  # I2C
            3: (),  # CYPHAL_CAN
            4: (),  # CYPHAL_SERIAL
            5: (),  # USB
            6: (),  # UART
            7: (("lanes", 8), ("rate_mbps", 16), ("data_type", 8), ("clock_mode", 8),),  # CSI_SENSOR
            8: (),  # CLICK
            9: (("width", 8),),  # VALUE
            10: (),  # CONNECTOR
            11: (),  # GPIO
            12: (),  # FRAMES
            13: (),  # RECORDS
            14: (),  # BYTES
            15: (),  # RUN
        }

    class ClockMode:
        """
        The mode of a CSI or CSI_SENSOR port's clock lane, its `clock_mode` attribute, the fact the Linux video-interfaces binding states as `clock-noncontinuous`.
        """
        CONTINUOUS = 0  # The clock lane runs between bursts.
        NON_CONTINUOUS = 1  # The clock lane stops between bursts.

        _NAMES = {
            0: 'CONTINUOUS',
            1: 'NON_CONTINUOUS',
        }

    class PortDirection:
        """
        `PortField::DIRECTION` values.
        """
        INPUT = 0  # Takes one source.
        OUTPUT = 1  # Feeds the inputs a graph connects to it; a bus output fans out.
        BUS = 2  # A shared bus whose ports are peers, a Cyphal/CAN bus for one.

        _NAMES = {
            0: 'INPUT',
            1: 'OUTPUT',
            2: 'BUS',
        }

    class OutputRowField:
        """
        Byte offsets inside one row of a device's description of its outputs, `OUTPUT_ROW_SIZE` bytes, `DEVICE_OUTPUTS_MAX` rows at most: one output the device sends, its door and its stream.

        The same rows travel on every carrier: the map's `OUTPUTS` cell on
        I²C, the registers `aliensense.nxs.outputs.<k>` on Cyphal.
        A row whose `DOOR` reads `OutputDoor::NONE` holds no output, so a
        span that reads 0 describes none. The ranges are the ones the
        composed graph settles, which the tool computes and the device
        serves.
        """
        DOOR = 0  # `OutputDoor`: how the output leaves the device, `NONE` for no row.
        INDEX = 1  # The output's place at its door: a CSI row's virtual channel, a USB video function's number, the source a record stream names, a bytes port's number.
        PAYLOAD = 2  # `OutputPayload`: what the stream carries.
        FORMAT = 3  # A CSI row's `Csi2DataType`, a USB video row's `nxs_frame_format`. A records row and a bytes row read 0 here and name no format: `PAYLOAD` says what the row carries.
        SOURCE = 4  # The link the stream comes from, 0 the first, `OUTPUT_NONE` for none.
        PHASE = 5  # The Bayer order of a RAW stream as `ModeEntry::PIXEL_PHASE` names it, `OUTPUT_NONE` for none.
        WIDTH = 6  # u16 LE: a picture's pixels a line, a records row's bytes a record; 0 where the output has none.
        HEIGHT = 8  # u16 LE: a picture's lines; 0 where the output has none.
        RATE_MIN_MFPS = 10  # u32 LE: the lowest rate the output runs at, in thousandths of a frame or a record a second.
        RATE_MAX_MFPS = 14  # u32 LE: the highest rate the output runs at, in the same unit.
        LANES = 18  # A CSI row's lanes; 0 on every other row.
        BITS = 19  # A CSI row's bits a sample; 0 on every other row.
        RATE_MBPS = 20  # u16 LE: a CSI row's rate of a lane in megabits a second; 0 on every other row.

        _NAMES = {
            0: 'DOOR',
            1: 'INDEX',
            2: 'PAYLOAD',
            3: 'FORMAT',
            4: 'SOURCE',
            5: 'PHASE',
            6: 'WIDTH',
            8: 'HEIGHT',
            10: 'RATE_MIN_MFPS',
            14: 'RATE_MAX_MFPS',
            18: 'LANES',
            19: 'BITS',
            20: 'RATE_MBPS',
        }

    class OutputDoor:
        """
        `OutputRowField::DOOR` values: how an output leaves the device.
        """
        NONE = 0  # No output: the row is empty.
        CSI = 1  # A CSI-2 output toward the host, through the NXS Hub the device drives.
        USB_VIDEO = 2  # A USB video function.
        RECORDS = 3  # A stream of records of one size.
        BYTES = 4  # A port of bytes whose layout the payload names.

        _NAMES = {
            0: 'NONE',
            1: 'CSI',
            2: 'USB_VIDEO',
            3: 'RECORDS',
            4: 'BYTES',
        }

    class OutputPayload:
        """
        `OutputRowField::PAYLOAD` values: what an output's stream carries. Value 5 is reserved for a pose stream.
        """
        CAMERA = 0  # A camera's frames as the camera sends them.
        PICTURE = 1  # A picture the device made from its cameras' frames.
        BOXES = 2  # Boxes found in a picture, one record each.
        DEPTH = 3  # A depth picture, its samples distances.
        OPAQUE = 4  # Bytes whose layout the device's own documentation names.

        _NAMES = {
            0: 'CAMERA',
            1: 'PICTURE',
            2: 'BOXES',
            3: 'DEPTH',
            4: 'OPAQUE',
        }

    class FrameMarkerField:
        """
        Byte offsets inside the frame marker, `FRAME_MARKER_SIZE` bytes, little-endian: what a device writes into each frame of an output, so a host matches the frame to the device's records by its time and its number.

        The device writes the marker in a JPEG frame's comment segment after
        SOI and in one row after a depth picture's last row. A reader refuses
        a marker of another `FRAME_MARKER_MAGIC`, another `VERSION` or a wrong
        `CRC32`, and one whose reserved bytes or flag bits past bit 0 read
        other than 0, so it ignores no byte it cannot check.
        """
        MAGIC = 0  # u32 LE, `FRAME_MARKER_MAGIC`.
        VERSION = 4  # `FRAME_MARKER_VERSION`, the layout of the bytes after it.
        OUTPUT = 5  # The index of the frame's row in the device's `OUTPUTS`.
        FLAGS = 6  # `FRAME_MARKER_FLAG_*` bits, the other bits 0.
        FRAME = 8  # u32 LE: the camera's frame number; a depth picture's the number of the frame it was made from.
        EXPOSURE_US = 12  # u32 LE: the exposure in microseconds.
        TIME_US = 16  # u64 LE: the frame's time in microseconds, on the clock the device stamps its records with; a depth picture's the time of the frame it was made from.
        CRC32 = 28  # u32 LE: the CRC-32 of bytes 0 to 27.

        _NAMES = {
            0: 'MAGIC',
            4: 'VERSION',
            5: 'OUTPUT',
            6: 'FLAGS',
            8: 'FRAME',
            12: 'EXPOSURE_US',
            16: 'TIME_US',
            28: 'CRC32',
        }

    class PresentField:
        """
        Byte offsets inside one entry of the `PRESENTATION` record, `PRESENT_ROW_SIZE` bytes, one per `PARAMS` row in row order: how the row's values read.
        """
        UNIT = 0  # ASCII, NUL-padded: the unit a value is shown in, `dB` for a row served in `mdB`.
        EXPONENT = 6  # i8: a shown value is the served value times ten to this power, -3 for a row served in thousandths.
        FLAGS = 7  # `PRESENT_FLAG_*` bits: whether the record's tail names this row's values.

        _NAMES = {
            0: 'UNIT',
            6: 'EXPONENT',
            7: 'FLAGS',
        }

    class IdentityField:
        """
        Byte offsets inside the head of the `IDENTITY` record, `IDENTITY_SIZE` bytes, which every image carries: what the block is.
        """
        ADDRESS = 0  # The block's bus address, 0 where it has none.
        FW_MAJOR = 2  # The firmware version the block runs or was built against, 0 where it has none.
        FW_MINOR = 3
        FW_PATCH = 4
        SERIAL_LEN = 5  # Bytes of `SERIAL` in use, 0 for a block without one.
        SERIAL = 8  # The block's serial, raw bytes MSB first.
        COMPATIBLE = 24  # ASCII, NUL-padded: the block's compatible, `acme,des1`.
        PRODUCT = 56  # ASCII, NUL-padded: the product name the tool prints, `NXS Hub`.

        _NAMES = {
            0: 'ADDRESS',
            2: 'FW_MAJOR',
            3: 'FW_MINOR',
            4: 'FW_PATCH',
            5: 'SERIAL_LEN',
            8: 'SERIAL',
            24: 'COMPATIBLE',
            56: 'PRODUCT',
        }

    class FileField:
        """
        Byte offsets inside the `MODEL` record and `MapReg::FILE`, `MODEL_SIZE` bytes: the model asset a module personality names, and the file an NXS Module's model partition or FILE socket holds.
        """
        NAME = 0  # ASCII, NUL-padded: the asset's name as the assets manifest lists it.
        SHA256 = 32  # The asset's SHA-256, raw bytes.

        _NAMES = {
            0: 'NAME',
            32: 'SHA256',
        }

    class ContextField:
        """
        Byte offsets inside the head of a port Context, `CONTEXT_HEAD_SIZE` bytes: the running state of a port's graph, which the executor writes and the owner keeps. `CONTEXT_SLICES_MAX` slices of `ContextSliceField` follow it, one per block by its index, then `CONTEXT_POLICIES_MAX` entries of `ContextPolicyField`, one per program the policy follows, then zeros to `CONTEXT_SIZE`. A resource's state is its readiness value in its block's slice.
        """
        MAGIC = 0  # u32 LE, `CONTEXT_MAGIC`.
        PARKED = 4  # The resources the owner parked, a bit per row of the image's `GRAPH_RESOURCES`: each is down, and the executor's tick reads none of its blocks and runs no program for it. A bring-up keeps them, and `nxs_port_unpark` ends them.
        COUNT = 5  # The slices in use: the image's highest block index plus one.
        VERDICT = 6  # `ContextVerdict`: how the last bring-up ended.
        DOWN = 7  # The resources the executor took down, a bit per row of the image's `GRAPH_RESOURCES`: a step of the resource failed, or its readiness read clear, or the owner parked it. A program on its readiness's rise that ends 0 brings it up.
        PORT = 8  # ASCII, NUL-padded: the port's name.
        GENERATION = 24  # u32 LE: counts the writes of this record, 1 at the first.
        IMAGE_CRC = 28  # u32 LE: the CRC-32 of the graph image the port's last bring-up ran, set with the verdict; 0 before one this boot.
        AT = 32  # u64 LE: the owner's monotonic clock in microseconds at the last verdict, the time a slice's `AT` counts from.
        BOOT_ID = 40  # The owner's boot id, raw bytes; zeros on an NXS Module. A record from another boot is stale.
        RELEASE = 56  # u32 LE: `RELEASE_VALUE`, the release that wrote the record. A reader refuses another MAJOR.MINOR.
        CRC32 = 60  # u32 LE: CRC-32 over the record with this field zero.

        _NAMES = {
            0: 'MAGIC',
            4: 'PARKED',
            5: 'COUNT',
            6: 'VERDICT',
            7: 'DOWN',
            8: 'PORT',
            24: 'GENERATION',
            28: 'IMAGE_CRC',
            32: 'AT',
            40: 'BOOT_ID',
            56: 'RELEASE',
            60: 'CRC32',
        }

    class ContextSliceField:
        """
        Byte offsets inside one block's slice of a port Context, `CONTEXT_SLICE_SIZE` bytes: the output values the block's status program read last. The slices follow the head by block index.
        """
        AT = 0  # u32 LE: when the role read, in milliseconds after the head's `AT`, saturating.
        STATE = 4  # `ContextSliceState`.
        COUNT = 5  # The values `VALUES` holds, the block's first `COUNT` in the order of its `VALUES` record: a read that held fewer of them packs fewer. A reader takes no value past them; 0 for a slice that is not `READ`.
        VALUES = 8  # The block's values in the order of its `VALUES` record, each `ValueField::WIDTH` bits, packed from bit 0 of the first byte up, little-endian; the bits past the last value read 0.

        _NAMES = {
            0: 'AT',
            4: 'STATE',
            5: 'COUNT',
            8: 'VALUES',
        }

    class ContextPolicyField:
        """
        Byte offsets inside one policy entry of a port Context, `CONTEXT_POLICY_SIZE` bytes: where the event of one `WITNESS` program stands, or a program the owner's port look is due to run.
        """
        PROGRAM = 0  # The program's row in the image's `GRAPH_PROGRAMS`, `GRAPH_NONE` for a free entry.
        FLAGS = 1  # `CONTEXT_POLICY_*` bits.
        RUNS = 2  # The runs since the watched value's last edge, saturating.
        FAILS = 3  # The failed runs in a row of a join, the program that brings its resource up on the readiness's rise, saturating at 255. A join that passes and another boot set 0. A count that reached the row's limit starts over when its resource's park ends. The executor parks the resource when they reach the row's `ProgramField::FAILS`.
        VALUE = 4  # u32 LE: the watched value at the last sample.
        EDGE_AT = 8  # u64 LE: the owner's monotonic clock in microseconds at the watched value's last edge, 0 before one.

        _NAMES = {
            0: 'PROGRAM',
            1: 'FLAGS',
            2: 'RUNS',
            3: 'FAILS',
            4: 'VALUE',
            8: 'EDGE_AT',
        }

    class ContextSliceState:
        """
        `ContextSliceField::STATE` values.
        """
        NONE = 0  # No status role read the block since the record was made, or the image has no block at this slice: the values read 0.
        READ = 1  # The values are the ones the block's last status role read.
        SILENT = 2  # The block's last status role failed, its block did not answer: the values read 0.

        _NAMES = {
            0: 'NONE',
            1: 'READ',
            2: 'SILENT',
        }

    class ContextVerdict:
        """
        `ContextField::VERDICT` values: how a port's last bring-up ended.
        """
        NONE = 0  # No bring-up ran since the record was made.
        UP = 1  # Every resource is up.
        DEGRADED = 2  # The port runs with a resource down.
        REFUSED = 3  # The bring-up stopped: a required resource down, or a step that failed.
        REBOOT = 4  # A host step takes effect at the next boot.
        PARKED = 5  # The owner parked the port: its programs scheduled at the park ran, and nothing runs until the next bring-up.

        _NAMES = {
            0: 'NONE',
            1: 'UP',
            2: 'DEGRADED',
            3: 'REFUSED',
            4: 'REBOOT',
            5: 'PARKED',
        }

    class CameraHeadField:
        """
        Byte offsets inside the `CAMERA_HEAD` record, `CAMERA_HEAD_SIZE` bytes, which a camera personality carries beside its `IDENTITY`: how the head answers on its bus and the trigger it takes.
        """
        REG_BITS = 0  # The register address width in bits.
        VAL_BITS = 1  # The register value width in bits.
        DEVICE_ID_REG = 2  # u16 LE: the identity register, 0xFFFF for a head without one.
        DEVICE_ID_WIDTH = 4  # Bytes of the identity value.
        DEVICE_ID = 5  # u16 LE: the identity value.
        ALIVE_REG = 7  # u16 LE: the register a liveness read takes, 0xFFFF for none.
        DEFAULT_MODE = 9  # The `MODE_VALUE` the head runs when the declaration names none.
        FLAGS = 10  # `CAMERA_FLAG_*` bits.

        _NAMES = {
            0: 'REG_BITS',
            1: 'VAL_BITS',
            2: 'DEVICE_ID_REG',
            4: 'DEVICE_ID_WIDTH',
            5: 'DEVICE_ID',
            7: 'ALIVE_REG',
            9: 'DEFAULT_MODE',
            10: 'FLAGS',
        }

    class InstanceCalField:
        """
        Byte offsets inside the head of the `INSTANCE_CAL` record, `INSTANCE_CAL_HEAD_SIZE` bytes: the calibration a personality takes and its procedures. The procedures' names follow the head, each a length byte and its ASCII, a procedure's place its `Cmd::PROC_START` argument.
        """
        RECORD_SIZE = 0  # u16 LE: bytes of the calibration record `MapReg::CALIBRATION` serves.
        LAYOUT = 2  # The record's layout, a family's own code: `Calibration.CalLayout` for a sampling personality's.
        COUNT = 3  # The procedures whose names follow.

        _NAMES = {
            0: 'RECORD_SIZE',
            2: 'LAYOUT',
            3: 'COUNT',
        }

    class GraphSourceField:
        """
        Byte offsets inside the `GRAPH_SOURCE` record, `GRAPH_SOURCE_SIZE` bytes: the declaration a graph image compiles. Each block's image and build are its `GRAPH_BLOCKS` row's.
        """
        DIGEST = 0  # The first 16 bytes of the SHA-256 of the declaration the graph compiles.

        _NAMES = {
            0: 'DIGEST',
        }

    class GraphStageField:
        """
        Byte offsets inside one row of a block's base staging, `GRAPH_STAGE_SIZE` bytes: a run parameter every run of the block's program stages. The rows follow the `GRAPH_BLOCKS` table, each block's `BlockField::STAGE_COUNT` in block order.
        """
        INDEX = 0  # The parameter's index in the block's image.
        VALUE = 4  # u32 LE: its value.

        _NAMES = {
            0: 'INDEX',
            4: 'VALUE',
        }

    class GraphStepField:
        """
        Byte offsets inside one step of a schedule, `GRAPH_STEP_SIZE` bytes: one program entry of one block of the image's `GRAPH_BLOCKS`, which the block's runner runs.
        """
        BLOCK = 0  # The block, its row of `GRAPH_BLOCKS` and its slice of the port Context.
        ENTRY = 1  # The block's program entry, as its runner reads it: an entry of a `vm` block's image, staged into its `BlockField::ENTRY_PARAM`, or an entry of a program the owner or a package runs. The `GRAPH_PROGRAMS` row of the block and the entry names it.
        RESOURCE = 2  # The resource the step acts for, a row of `GRAPH_RESOURCES`; `GRAPH_NONE` for none. A schedule skips the step while its resource is down.
        FLAGS = 3  # `GRAPH_STEP_*` bits, and in `GRAPH_STEP_INDEX` the parameter an override stages, or the kind a package's commit runs as.
        VALUE = 4  # u32 LE: the override's value, the argument of an entry the owner or a package runs, or the address a `GRAPH_STEP_AT` step runs at.

        _NAMES = {
            0: 'BLOCK',
            1: 'ENTRY',
            2: 'RESOURCE',
            3: 'FLAGS',
            4: 'VALUE',
        }

    class EntryField:
        """
        Byte offsets inside one row of the `ENTRIES` record, `ENTRY_ROW_SIZE` bytes: an entry of a program of the `SCHEDULE` model.
        """
        ENTRY = 0  # The value that selects the entry, staged into the program's entry parameter (`BlockField::ENTRY_PARAM`).
        NAME = 1  # ASCII, NUL-padded: the entry's name.

        _NAMES = {
            0: 'ENTRY',
            1: 'NAME',
        }

    class ValueField:
        """
        Byte offsets inside one row of the `VALUES` record, `VALUE_ROW_SIZE` bytes: an output value of a block, as its status program writes it, or a camera door serves it.
        """
        NAME = 0  # ASCII, NUL-padded: the value's name, unique in the block, `gmsl.A.locked` for one of a port's.
        PARAM = 16  # The program parameter the status program stores the value in. A camera's record names the door row instead, whose value is that row's `LIVE` cell in the door's `CELLS` region, and a pod's own trailer names a header cell of its door.
        BIT = 17  # The value's first bit in that parameter.
        WIDTH = 18  # The value's width in bits, 1 to 32.

        _NAMES = {
            0: 'NAME',
            16: 'PARAM',
            17: 'BIT',
            18: 'WIDTH',
        }

    class ConnectionField:
        """
        Byte offsets inside one row of the `GRAPH_CONNECTIONS` record, `CONNECTION_ROW_SIZE` bytes: one connection the solver stages between two blocks of a graph image, from the port that produces to the port that consumes.
        """
        PRODUCER = 0  # The block that produces, its index in `GRAPH_BLOCKS`.
        PRODUCER_PORT = 1  # ASCII, NUL-padded: the producer's port. A value's is its name in the block's `VALUES` (`gmsl.A.locked`), a law's `laws`.
        CONSUMER = 15  # The block that consumes, its index in `GRAPH_BLOCKS`.
        CONSUMER_PORT = 16  # ASCII, NUL-padded: the consumer's port. A value input (`gain_in`, the host's `line_time`), the executor's link policy (`link.A.locked`, `link.A.video`, `link.A.fed`), a law's `laws`.
        KIND = 30  # `ConnectionKind`.

        _NAMES = {
            0: 'PRODUCER',
            1: 'PRODUCER_PORT',
            15: 'CONSUMER',
            16: 'CONSUMER_PORT',
            30: 'KIND',
        }

    class ConnectionKind:
        """
        `ConnectionField::KIND` values: what a connection carries between two blocks.
        """
        VALUE = 1  # A value the executor copies from the producer's output into the consumer's input: the consumer reads it in the producer's Context slice.
        LAW = 2  # A law the producer publishes for compile time, which the consumer's code read while the image composed.

        _NAMES = {
            1: 'VALUE',
            2: 'LAW',
        }

    class BlockField:
        """
        Byte offsets inside one row of the `GRAPH_BLOCKS` record, `BLOCK_ROW_SIZE` bytes: one block of a graph image, what runs its programs, where it answers and its image. The table is the image's only list of blocks, and a row's index is its slice of the port Context. Each block's base staging follows the table in `GraphStageField` rows, in block order.

        No row has a fixed role: the host, an NXS Hub, a serializer, a pod, a
        camera, a click and an NXS Module are rows alike, each named by its
        declaration's node name and run by the runner its row names.
        """
        BLOCK = 0  # The block's index, its slice of the port Context, below `CONTEXT_SLICES_MAX`. The rows come in rising index.
        RESOURCE = 1  # The resource the block belongs to, a row of `GRAPH_RESOURCES`; `GRAPH_NONE` for none. A block of a resource that is down is out of reach: its steps and its status read wait for the resource.
        ADDR = 2  # The bus address the block answers at, 0 for the owner.
        STAGE_COUNT = 3  # Rows of the block's base staging in the `GraphStageField` layout, which follow the table in block order. Each indexes the block's description's parameter list: a `vm` block's program parameters, the owner's declared inputs in order.
        ENTRY_PARAM = 4  # The parameter of a `vm` block's image a step's entry is staged into; `GRAPH_NONE` for a block whose runner reads the entry itself.
        RETRIES = 5  # The register retry ladder a `vm` block's runs take: the further attempts after a failed register transaction. A row of 0 here and 0 in `RETRY_DELAY_MS` runs the host VM's own ladder.
        RETRY_DELAY_MS = 6  # u16 LE: the pause between the ladder's attempts, in milliseconds.
        NAME = 8  # ASCII, NUL-padded: the block's name, its declaration's node name. A step's line and a refusal name the block by it.
        RUNNER = 40  # ASCII, NUL-padded: what runs the block's programs. `vm` runs the block's image at `ADDR` through the owner's bus, and `owner` calls the owner back. Any other name is a package the owner's executor registered under that name, which runs the block's entries itself. A device that runs more than one root picks a root's port by its rows' runners, never by the root's name or its socket.
        IMAGE = 72  # ASCII, NUL-padded: the block's image in the owner's store, the program a `vm` block runs or the image a package hands its device; empty for a block without one. Every `processing` row of one root names the root's one order image, and the tool refuses two.
        IMAGE_CRC = 104  # u32 LE: the CRC-32 of the image's bytes, the number an NXS Pod's `STORE_CRC` serves for the socket that holds it; 0 for a block without an image. A `processing` row names its order image's, as every `processing` row of the root does.

        _NAMES = {
            0: 'BLOCK',
            1: 'RESOURCE',
            2: 'ADDR',
            3: 'STAGE_COUNT',
            4: 'ENTRY_PARAM',
            5: 'RETRIES',
            6: 'RETRY_DELAY_MS',
            8: 'NAME',
            40: 'RUNNER',
            72: 'IMAGE',
            104: 'IMAGE_CRC',
        }

    class ProgramField:
        """
        Byte offsets inside one row of the `GRAPH_PROGRAMS` record, `PROGRAM_ROW_SIZE` bytes: a program of one block of the image by its name, what runs it and its event.
        """
        BLOCK = 0  # The block that declares the program, its row of `GRAPH_BLOCKS`.
        NAME = 1  # ASCII, NUL-padded: the program's name, `up`, `status`, `recover`, `upload`, by which a step's line names an entry.
        SCHEDULE = 33  # The schedule whose steps run the program, its index in `GRAPH_SCHEDULES`; `GRAPH_NONE` for a program of one entry of its block (`ENTRY`).
        EVENT = 34  # `Event`: what runs the program.
        WATCH_BLOCK = 35  # The block whose value the event watches, its row of `GRAPH_BLOCKS`; `GRAPH_NONE` when no value is watched.
        WATCH_VALUE = 36  # The index of the watched value in that block's slice, its `VALUES` row; `GRAPH_NONE` when no value is watched. A resource's readiness is such a value (`ResourceField::READY`): it falls when its block's status reads it clear, and when the executor takes the resource down.
        EDGE = 37  # `ProgramEdge`: the edge of the watched value that runs a `WITNESS` program.
        DEBOUNCE_MS = 38  # u16 LE: how long the watched value holds past its edge before the program runs, and between its runs while the value holds, in milliseconds. A second edge inside it escalates (`ESCALATE`).
        LIMIT = 40  # The runs the policy allows while the value holds past one edge, 0 for no limit; the value going back allows them again.
        TOUCHES = 41  # `PROGRAM_TOUCH_*` bits: what the program holds. The policy runs a program that holds its resource alone; a program that holds the port or the bus is due, and the owner's port look runs it.
        ENTRY = 42  # The block's entry a program without a schedule runs, as `GraphStepField::ENTRY` names it; `GRAPH_NONE` for a program its schedule runs.
        RESOURCE = 43  # The resource the program acts for, a row of `GRAPH_RESOURCES`; `GRAPH_NONE` for none. Its schedule then runs that resource's steps and the untagged ones.
        ESCALATE = 44  # The row of the program a second edge of the watched value inside the debounce makes due, once until the value goes back; `GRAPH_NONE` for none.
        FAILS = 45  # The failed runs in a row after which the executor parks the program's resource, 0 for none. Its policy entry counts them (`ContextPolicyField::FAILS`).

        _NAMES = {
            0: 'BLOCK',
            1: 'NAME',
            33: 'SCHEDULE',
            34: 'EVENT',
            35: 'WATCH_BLOCK',
            36: 'WATCH_VALUE',
            37: 'EDGE',
            38: 'DEBOUNCE_MS',
            40: 'LIMIT',
            41: 'TOUCHES',
            42: 'ENTRY',
            43: 'RESOURCE',
            44: 'ESCALATE',
            45: 'FAILS',
        }

    class Event:
        """
        `ProgramField::EVENT` values: what runs a program.
        """
        FORCED = 0  # On the user's or the owner's ask.
        INITIALIZATION = 1  # At the bring-up, in the table's order.
        PERIODIC = 2  # On every tick of the executor: the block's status read into its slice.
        PARK = 3  # At the park.
        WITNESS = 4  # On the watched value's edge, past its debounce, up to its limit.
        COUNTS = 5  # After the block's `PERIODIC` program, into the same slice: the registers that latch or count until a read. A tick, a status pass and a read run it each time; a held look runs it at the cadence its owner names (`nxs_look_counts`).

        _NAMES = {
            0: 'FORCED',
            1: 'INITIALIZATION',
            2: 'PERIODIC',
            3: 'PARK',
            4: 'WITNESS',
            5: 'COUNTS',
        }

    class ProgramEdge:
        """
        `ProgramField::EDGE` values: the edge of the watched value that runs a `WITNESS` program.
        """
        FALL = 0  # The value goes from nonzero to 0.
        RISE = 1  # The value goes from 0 to nonzero.
        CHANGE = 2  # The value changes.

        _NAMES = {
            0: 'FALL',
            1: 'RISE',
            2: 'CHANGE',
        }

    class ResourceField:
        """
        Byte offsets inside one row of the `GRAPH_RESOURCES` record, `RESOURCE_ROW_SIZE` bytes: a port of a block that programs touch. A step and a program name a resource by its row, and a block belongs to one. The executor takes a resource down, and confines a run to one, by its row.
        """
        RESOURCE = 0  # The resource's row in the table.
        BLOCK = 1  # The block whose port it is, its row of `GRAPH_BLOCKS`.
        REQUIRED = 2  # 1 when the declaration pins the resource required: a bring-up that leaves it down refuses with the failing step's errno. With 0 the port runs degraded and the schedules go on without it.
        READY = 3  # The resource's readiness: the `VALUES` row of `BLOCK` whose value is nonzero while the resource is in reach. `GRAPH_NONE` for a resource without one, which a failed step alone takes down. The executor writes the value 0 in the block's slice when it takes the resource down.
        NAME = 8  # ASCII, NUL-padded: the port's name in its block, `gmsl.A`.

        _NAMES = {
            0: 'RESOURCE',
            1: 'BLOCK',
            2: 'REQUIRED',
            3: 'READY',
            8: 'NAME',
        }

    class GraphPortField:
        """
        Byte offsets inside one row of the `GRAPH_PORTS` record, `GRAPH_PORT_ROW_SIZE` bytes: one CSI output of a block of a graph image, the lanes and the lane rate it runs at.

        Compose writes one row for each output port of type `CSI` of every
        block of the image, connected or not, in the blocks' order, then each
        block's port order. The lanes and the lane rate are the ones the solve
        settled on the output's connection, else the ones the block's own rows
        state. A row of a value compose does not know reads 0 there. The
        executor reads no row: `nxs describe` names each output by its block
        and its port's name.
        """
        BLOCK = 0  # The block whose output it is, its row of `GRAPH_BLOCKS`.
        LANES = 1  # The output's data lanes: 1, 2 or 4, 0 where compose knows none.
        RATE_MBPS = 2  # u16 LE: the rate of one lane in megabits a second, 0 where compose knows none.
        NAME = 16  # ASCII, NUL-padded: the output port's name in its block, as `PortField::NAME` holds it (`csi.csi`, `mezz.csi`).

        _NAMES = {
            0: 'BLOCK',
            1: 'LANES',
            2: 'RATE_MBPS',
            16: 'NAME',
        }

    class GraphSchedulesField:
        """
        Byte offsets inside the head of the `GRAPH_SCHEDULES` record, `GRAPH_SCHEDULES_HEAD_SIZE` bytes. Its schedules follow it, each a `ScheduleField` head and its steps.
        """
        COUNT = 0  # The schedules that follow, `GRAPH_SCHEDULES_MAX` at most.

        _NAMES = {
            0: 'COUNT',
        }

    class ScheduleField:
        """
        Byte offsets inside the head of one schedule of the `GRAPH_SCHEDULES` record, `GRAPH_SCHEDULE_HEAD_SIZE` bytes: the ordered steps of one or more programs of `GRAPH_PROGRAMS`, which the executor runs by the schedule's index. Its steps follow it in the `GraphStepField` layout.
        """
        NAME = 0  # ASCII, NUL-padded: the schedule's name, the one the blocks' packages give it (`up`, `status`, `join`). The executor knows no name; an owner finds a schedule by it.
        STEP_COUNT = 32  # The steps that follow, `GRAPH_STEPS_MAX` at most.

        _NAMES = {
            0: 'NAME',
            32: 'STEP_COUNT',
        }

    class StoreEntry:
        """
        Byte offsets inside one entry of `MapReg::STORE_DIRECTORY` and `MapReg::STORE_DIRECTORY_UPPER`, `STORE_ENTRY_SIZE` bytes.

        An image socket's entry names the image by every field. A FILE
        socket's entry serves `STATE` and `NAME` alone, the file's label,
        and every other byte reads 0: a host reads the kind from the
        socket's number. `SIZE` reads 0 too, since the device serves no
        length for a file and the host knows the length it sent. The zero
        bytes are the room for a later MINOR. A file's identity is its
        socket and the CRC-32 `STORE_CRC` serves for it: a host decides
        present or missing by the CRC-32 alone, never by the label, which is
        for people and may collide.
        """
        STATE = 0  # `SocketState`: empty, held or running.
        MODEL = 1  # The image's `ExecutionModel`.
        SIZE = 2  # u16 LE: the image's size in bytes.
        FORMAT = 4  # The image format's major and minor.
        PARAMS = 6  # The image's parameter row count.
        OUTPUTS = 7  # The image's output row count.
        NAME = 8  # ASCII, NUL-padded: the first 8 bytes of the personality's name, or of a FILE socket's label.

        _NAMES = {
            0: 'STATE',
            1: 'MODEL',
            2: 'SIZE',
            4: 'FORMAT',
            6: 'PARAMS',
            7: 'OUTPUTS',
            8: 'NAME',
        }

    class SocketState:
        """
        `StoreEntry::STATE` values.
        """
        EMPTY = 0
        HELD = 1
        RUNNING = 2  # The socket's image runs: on the main VM, at the camera door, or on an NXS Module the schedule whose last run ended 0. A FILE socket is never RUNNING.

        _NAMES = {
            0: 'EMPTY',
            1: 'HELD',
            2: 'RUNNING',
        }

    class StoreSocket:
        """
        The socket numbers of a device's store, `STORE_TABLE_SOCKETS` of them: the number says the kind.

        Sockets 0 to 15 hold an image the device's store keeps, 16 to 31 a
        file the device routes to its own flash, `STORE_FILE_FIRST` the first.
        Socket i is entry i of `MapReg::STORE_DIRECTORY` below 8, entry
        i - 8 of `MapReg::STORE_DIRECTORY_UPPER` from 8, and cell i of
        `MapReg::STORE_CRC`.

        An NXS Pod has CAMERA and CLICK, and its other sockets read EMPTY.
        An NXS Module has SCHEDULE and IMAGE_0 to IMAGE_4, and a module of
        `STORE_TABLE_SOCKETS` sockets also SCHEDULE_1, IMAGE_5 and the FILE
        sockets it routes. A socket of CAMERA or CLICK takes the one execution
        model it names. A graph image, a SCHEDULE image whose trailer carries
        `GRAPH_SCHEDULES`, takes the SCHEDULE-kind socket, SCHEDULE or
        SCHEDULE_1, that holds an image of its name, else the first empty one.
        On an NXS Module every other image, an NXS Hub program among them,
        takes an IMAGE socket: the one that holds an image of its name, else
        the first empty one. A file reaches a FILE socket by its number alone:
        the Cyphal `LOAD_TO_SOCKET` or `Cmd::FILE_BEGIN` with the socket in
        `CMD_ARG`. The device serves one ceiling row `file_<n>_max` for each
        FILE socket n it routes, and a socket with no row takes no file.
        The carrier checks the transfer of a file: on I²C `Cmd::FILE_FINISH`
        hashes the bytes against the SHA-256 of the staged `FILE` record, and
        on Cyphal each read carries its transfer CRC and the pull ends at the
        file's end. The device checks the length against `file_<n>_max` as
        the bytes land and refuses the first chunk past it with EFBIG. It
        computes the CRC-32 of what landed and serves it as the socket's
        `STORE_CRC` cell and `GetDriverInfo`'s `socket_crc`. It serves no
        length: the host knows the length it sent. The host holds the
        expected CRC-32: after the finish it compares the served value with
        the CRC-32 of the bytes it sent, and a difference is a failed load.
        """
        CAMERA = 0  # An ENTRIES image: the camera personality the camera door serves. An NXS Pod has it.
        CLICK = 1  # A LOOP image: the Click personality the main VM runs. An NXS Pod has it.
        SCHEDULE = 2  # A graph image: an NXS Module's own personality, a graph image its executor runs. An NXS Module has it.
        IMAGE_0 = 3  # An image a graph image's blocks name, which its executor finds by name and CRC-32. An NXS Module has it.
        IMAGE_1 = 4  # As `IMAGE_0`.
        IMAGE_2 = 5  # As `IMAGE_0`.
        IMAGE_3 = 6  # As `IMAGE_0`.
        IMAGE_4 = 7  # As `IMAGE_0`.
        IMAGE_5 = 8  # As `IMAGE_0`, on an NXS Module of `STORE_TABLE_SOCKETS` sockets.
        SCHEDULE_1 = 9  # As `SCHEDULE`, a second graph image, on an NXS Module of `STORE_TABLE_SOCKETS` sockets.
        FILE_0 = 16  # A file the device routes to its own flash, named by a label, its CRC-32 served in `STORE_CRC`. A device that routes it serves `file_0_max`.
        FILE_1 = 17  # As `FILE_0`, its ceiling `file_1_max`.
        FILE_2 = 18  # As `FILE_0`, its ceiling `file_2_max`.
        FILE_3 = 19  # As `FILE_0`, its ceiling `file_3_max`.
        FILE_4 = 20  # As `FILE_0`, its ceiling `file_4_max`.
        FILE_5 = 21  # As `FILE_0`, its ceiling `file_5_max`.
        FILE_6 = 22  # As `FILE_0`, its ceiling `file_6_max`.
        FILE_7 = 23  # As `FILE_0`, its ceiling `file_7_max`.
        FILE_8 = 24  # As `FILE_0`, its ceiling `file_8_max`.
        FILE_9 = 25  # As `FILE_0`, its ceiling `file_9_max`.
        FILE_10 = 26  # As `FILE_0`, its ceiling `file_10_max`.
        FILE_11 = 27  # As `FILE_0`, its ceiling `file_11_max`.
        FILE_12 = 28  # As `FILE_0`, its ceiling `file_12_max`.
        FILE_13 = 29  # As `FILE_0`, its ceiling `file_13_max`.
        FILE_14 = 30  # As `FILE_0`, its ceiling `file_14_max`.
        FILE_15 = 31  # As `FILE_0`, its ceiling `file_15_max`.

        _NAMES = {
            0: 'CAMERA',
            1: 'CLICK',
            2: 'SCHEDULE',
            3: 'IMAGE_0',
            4: 'IMAGE_1',
            5: 'IMAGE_2',
            6: 'IMAGE_3',
            7: 'IMAGE_4',
            8: 'IMAGE_5',
            9: 'SCHEDULE_1',
            16: 'FILE_0',
            17: 'FILE_1',
            18: 'FILE_2',
            19: 'FILE_3',
            20: 'FILE_4',
            21: 'FILE_5',
            22: 'FILE_6',
            23: 'FILE_7',
            24: 'FILE_8',
            25: 'FILE_9',
            26: 'FILE_10',
            27: 'FILE_11',
            28: 'FILE_12',
            29: 'FILE_13',
            30: 'FILE_14',
            31: 'FILE_15',
        }

    class ParamFamily:
        """
        The family byte of a `ParamId`, its high byte: whose table names the id within the family, its low byte.

        A family owns its id space. The kind and the unit stay bound to the
        id within its family, and a host offers a row of a family it does
        not know by the row's name, as it offers a `CUSTOM` row.
        """
        GENERIC = 0  # The meanings any device serves.
        CAMERA = 1  # A camera personality's rows.
        POD = 2  # A pod's own rows: its sample transport and its CAN profile.
        ACTUATOR = 3  # A drive's rows: its setpoints, their limits, its control mode and the quantities it measures.

        _NAMES = {
            0: 'GENERIC',
            1: 'CAMERA',
            2: 'POD',
            3: 'ACTUATOR',
        }

    class ParamId:
        """
        The standard meanings a parameter row may carry, each a `ParamFamily` byte above an id within the family; the unit and the kind are fixed per id and the compiler checks them.
        """
        CUSTOM = 0  # No standard meaning: the host offers the row by its name.
        STREAM = 1  # 0 standby, 1 streaming or sampling; an enum; kind GATE. A personality that serves one has a gate, and every camera personality serves one.
        MODE = 2  # The mode in effect, one of the personality's modes; an enum; kind RUN, accepted in standby only.
        SAMPLE_RATE_HZ = 3  # A sampling personality's rate in hertz; unit `Hz`; kind RUN.
        TEMPERATURE_DC = 4  # The device temperature in deci-degrees Celsius; signed; unit `dC`; read-only; `ROW_UNREAD` before its first reading.
        MOUNT_ORIENTATION = 5  # A sampling personality's row: the mount rotation of the sensor's frame, a `Rotation` code 0..23; kind APPLY.
        ENABLE = 6  # 0 parked in the safe state, 1 enabled: the gate of a device's output stage; an enum; kind GATE.
        STATE = 7  # The personality's state codes, named in `PRESENTATION`; an enum; read-only.
        FAULT = 8  # The device's fault codes, 0 for none, named in `PRESENTATION`; an enum; read-only.
        EXPOSURE_US = 257  # The exposure in microseconds; unit `us`; kind APPLY.
        FRAME_RATE_MFPS = 258  # The frame rate in milli-frames per second, shown in frames per second; unit `mfps`; kind APPLY. The device converts it to the frame period it stages.
        GAIN_MDB = 259  # The gain in millidecibels; unit `mdB`; kind APPLY.
        BLACK_LEVEL_DN = 260  # The black level in digital numbers at the mode's bit depth; unit `DN`; kind APPLY.
        FLIPS = 261  # `FLIP_X` and `FLIP_Y` bits; an enum of 0..3; kind APPLY.
        TEST_PATTERN = 262  # The device's test-pattern codes, 0 first for off; an enum; kind APPLY.
        TRIGGER = 263  # The device's trigger conversions, `TriggerCode` values; an enum; kind RUN.
        LINE_TIME_NS = 264  # The line time in nanoseconds the device runs its lines at, a pair's longest line; unit `ns`; kind RUN; the graph's owner sets it (`ROW_FLAG_GRAPH`).
        FOCUS_POSITION = 265  # A lens's focus in steps; unit `step`; kind APPLY. Reserved.
        APERTURE = 266  # A lens's f-number times 100; unit `f*100`; kind APPLY. Reserved.
        ZOOM = 267  # A lens's magnification times 100; unit `x*100`; kind APPLY. Reserved.
        PART = 268  # The part of the sensor on the head as the device read it, `SensorPart` values; an enum; read-only. A pod reads it with the personality's part probe at boot and at a configure, UNKNOWN until a read names one; an NXS Camera serves its own.
        AUTO_EXPOSURE = 269  # The image processor's automatic exposure: 0 off, 1 on; an enum; kind APPLY.
        AUTO_WHITE_BALANCE = 270  # The image processor's automatic white balance: 0 off, 1 on; an enum; kind APPLY.
        TRIGGER_OFFSET_NS = 271  # What the head adds to the pulse's low time under a pulse-width trigger, in nanoseconds at the mode and the line in effect; unit `ns`; read-only. The personality's run stores it in the run value the row names at `ROW_BOUND_MIN_AT` and `ROW_BOUND_MAX_AT`.
        FIFO_DEPTH = 513  # The device's row: records the sample queue keeps before it overwrites the oldest; unit `rec`; kind APPLY.
        DECIMATION = 514  # The device's rows: `decimation`, the device-wide gate on the sample window and every subject, then one per Cyphal SI subject, `decim.accel`, `decim.gyro`, `decim.mag`, `decim.temp`, `decim.press`, `decim.gnss` and `decim.scalar`; publish every Nth sample, 0 off; kind APPLY.
        CAN_TERMINATION = 515  # The device's row: the CAN split termination, an enum of off, on; kind APPLY.
        CAN_NODE_ID = 516  # A device row: the pod's Cyphal node id, 0..125 static or 255 anonymous. A commit stages it, `Cmd::STORE_PERSIST` keeps it and the next boot runs it; kind APPLY.
        CAN_BITRATE = 517  # A device row: the CAN arbitration bitrate in bit/s, one of the profiles' nominal rates, judged with `CAN_DATA_BITRATE` as a pair at the commit; kind APPLY, the next boot runs it.
        CAN_DATA_BITRATE = 518  # A device row: the CAN data-phase bitrate in bit/s, the nominal rate for Classic CAN and above it for CAN FD; kind APPLY, the next boot runs it.
        POSITION = 769  # A drive's position setpoint in milliradians; signed; unit `mrad`; kind APPLY.
        VELOCITY = 770  # A drive's velocity setpoint in milliradians a second; signed; unit `mrad/s`; kind APPLY.
        TORQUE = 771  # A drive's torque setpoint in millinewton-metres; signed; unit `mN*m`; kind APPLY.
        CURRENT = 772  # A drive's current setpoint in milliamperes; signed; unit `mA`; kind APPLY.
        POSITION_MIN = 773  # The lowest position a drive takes; signed; unit `mrad`; kind APPLY.
        POSITION_MAX = 774  # The highest position a drive takes; signed; unit `mrad`; kind APPLY.
        VELOCITY_LIMIT = 775  # The fastest a drive turns, from 0; unit `mrad/s`; kind APPLY.
        TORQUE_LIMIT = 776  # The most torque a drive applies, from 0; unit `mN*m`; kind APPLY.
        CURRENT_LIMIT = 777  # The most current a drive draws, from 0; unit `mA`; kind APPLY.
        CONTROL_MODE = 778  # What a drive's loop controls: 0 position, 1 velocity, 2 torque, 3 current; an enum; kind RUN.
        POSITION_MEASURED = 785  # The position a drive measures, `POSITION` plus 0x10; signed; unit `mrad`; read-only.
        VELOCITY_MEASURED = 786  # The velocity a drive measures; signed; unit `mrad/s`; read-only.
        TORQUE_MEASURED = 787  # The torque a drive measures; signed; unit `mN*m`; read-only.
        CURRENT_MEASURED = 788  # The current a drive measures; signed; unit `mA`; read-only.

        _NAMES = {
            0: 'CUSTOM',
            1: 'STREAM',
            2: 'MODE',
            3: 'SAMPLE_RATE_HZ',
            4: 'TEMPERATURE_DC',
            5: 'MOUNT_ORIENTATION',
            6: 'ENABLE',
            7: 'STATE',
            8: 'FAULT',
            257: 'EXPOSURE_US',
            258: 'FRAME_RATE_MFPS',
            259: 'GAIN_MDB',
            260: 'BLACK_LEVEL_DN',
            261: 'FLIPS',
            262: 'TEST_PATTERN',
            263: 'TRIGGER',
            264: 'LINE_TIME_NS',
            265: 'FOCUS_POSITION',
            266: 'APERTURE',
            267: 'ZOOM',
            268: 'PART',
            269: 'AUTO_EXPOSURE',
            270: 'AUTO_WHITE_BALANCE',
            271: 'TRIGGER_OFFSET_NS',
            513: 'FIFO_DEPTH',
            514: 'DECIMATION',
            515: 'CAN_TERMINATION',
            516: 'CAN_NODE_ID',
            517: 'CAN_BITRATE',
            518: 'CAN_DATA_BITRATE',
            769: 'POSITION',
            770: 'VELOCITY',
            771: 'TORQUE',
            772: 'CURRENT',
            773: 'POSITION_MIN',
            774: 'POSITION_MAX',
            775: 'VELOCITY_LIMIT',
            776: 'TORQUE_LIMIT',
            777: 'CURRENT_LIMIT',
            778: 'CONTROL_MODE',
            785: 'POSITION_MEASURED',
            786: 'VELOCITY_MEASURED',
            787: 'TORQUE_MEASURED',
            788: 'CURRENT_MEASURED',
        }

    class ModeEntry:
        """
        Byte offsets inside one row of the `CAMERA_MAP` record's mode table, `MODE_ENTRY_SIZE` bytes, N of them after the N law rows.
        """
        WIDTH = 0  # u16 LE active pixels per line.
        HEIGHT = 2  # u16 LE active lines.
        LANES = 5  # CSI-2 lanes the mode drives.
        RATE_MBPS = 6  # u16 LE megabits per second per lane.
        DATA_TYPE = 8  # The CSI-2 data type code of the mode's pixel stream, as the packet header carries it: 0x2B RAW10, 0x1E YUV422_8. The code states the bits of one sample and of one pixel on the wire (`Csi2DataType`).
        FLAGS = 9  # `MODE_FLAG_*` bits.
        FPS_MAX_MILLI = 10  # u32 LE: the fastest frame rate of the mode in thousandths of a frame per second.
        MODE_VALUE = 14  # The value a RUN commit of the `MODE` row names, what the row's `LIVE` reads in the mode.
        PIXEL_PHASE = 15  # The Bayer order of a RAW mode before any flip: 0 RGGB, 1 GRBG, 2 GBRG, 3 BGGR; 0xFF when the capture table names none. Every other value is reserved for the sample order of another data type.

        _NAMES = {
            0: 'WIDTH',
            2: 'HEIGHT',
            5: 'LANES',
            6: 'RATE_MBPS',
            8: 'DATA_TYPE',
            9: 'FLAGS',
            10: 'FPS_MAX_MILLI',
            14: 'MODE_VALUE',
            15: 'PIXEL_PHASE',
        }

    class Csi2DataType:
        """
        The CSI-2 data type codes a mode row's `DATA_TYPE` names, as the packet header carries them, each with the bits of one sample and of one pixel on the wire. A device may state a code the table does not name, and a reader that needs its depth refuses that mode by its code.
        """
        RAW8 = 42  # RAW8: 8-bit samples, one a byte.
        RAW10 = 43  # RAW10: 10-bit samples, four in five bytes.
        RAW12 = 44  # RAW12: 12-bit samples, two in three bytes.
        RAW14 = 45  # RAW14: 14-bit samples, four in seven bytes.
        RAW16 = 46  # RAW16: 16-bit samples, one in two bytes.
        YUV420_8 = 24  # YUV 4:2:0 8-bit: lines of Y alone alternate with lines of U Y V Y, 12 bits a pixel on average.
        YUV422_8 = 30  # YUV 4:2:2 8-bit: U Y V Y, 16 bits a pixel.
        YUV422_10 = 31  # YUV 4:2:2 10-bit: U Y V Y, 20 bits a pixel.
        RGB565 = 34  # RGB565: 16 bits a pixel, its red and blue samples 5 bits each and its green sample 6.
        RGB888 = 36  # RGB888: three 8-bit samples, 24 bits a pixel.

        _NAMES = {
            42: 'RAW8',
            43: 'RAW10',
            44: 'RAW12',
            45: 'RAW14',
            46: 'RAW16',
            24: 'YUV420_8',
            30: 'YUV422_8',
            31: 'YUV422_10',
            34: 'RGB565',
            36: 'RGB888',
        }

        # The bits of one sample, by code.
        SAMPLE_BITS = {
            42: 8,  # RAW8
            43: 10,  # RAW10
            44: 12,  # RAW12
            45: 14,  # RAW14
            46: 16,  # RAW16
            24: 8,  # YUV420_8
            30: 8,  # YUV422_8
            31: 10,  # YUV422_10
            34: 5,  # RGB565
            36: 8,  # RGB888
        }

        # The bits one pixel takes on the wire, by code.
        PIXEL_BITS = {
            42: 8,  # RAW8
            43: 10,  # RAW10
            44: 12,  # RAW12
            45: 14,  # RAW14
            46: 16,  # RAW16
            24: 12,  # YUV420_8
            30: 16,  # YUV422_8
            31: 20,  # YUV422_10
            34: 16,  # RGB565
            36: 24,  # RGB888
        }

    class CameraMapField:
        """
        Byte offsets inside the head of the `CAMERA_MAP` record, `CAMERA_MAP_HEAD_SIZE` bytes. With N its `MODE_COUNT`, N `CameraLawField` rows follow the head, then N `ModeEntry` rows, then the `CameraTailField` tail at `CAMERA_MAP_HEAD_SIZE` + N (`CAMERA_LAW_ROW_SIZE` + `MODE_ENTRY_SIZE`).
        """
        MODE_COUNT = 0  # N, the modes of the record, at most `MODE_TABLE_MAX`.
        GAIN_FACTOR = 1  # u16 LE: the gain's capture units per decibel, never 0.
        RUN_INDICES = 3  # The run-value index of each value a commit stages, 0xFF for none, in this order: the action, the exposure, the frame length, the gain, the trigger, the test pattern, the line time, the mode, the frame period, the black level, the flips and the part.
        GAIN_MIN = 15  # u16 LE: the gain's lowest value in capture units.
        GAIN_MAX = 17  # u16 LE: the gain's highest value in capture units.
        GAIN_STEP = 19  # u16 LE: the gain's increment in capture units.
        FRAME_LENGTH_MAX = 21  # u32 LE: the longest frame in lines.
        EXPOSURE_MIN = 25  # u32 LE: the exposure floor in lines.
        EXPOSURE_MARGIN = 29  # u16 LE: the lines a frame runs past its exposure at least.

        _NAMES = {
            0: 'MODE_COUNT',
            1: 'GAIN_FACTOR',
            3: 'RUN_INDICES',
            15: 'GAIN_MIN',
            17: 'GAIN_MAX',
            19: 'GAIN_STEP',
            21: 'FRAME_LENGTH_MAX',
            25: 'EXPOSURE_MIN',
            29: 'EXPOSURE_MARGIN',
        }

    class CameraLawField:
        """
        Byte offsets inside one law row of the `CAMERA_MAP` record, `CAMERA_LAW_ROW_SIZE` bytes, one per mode in the mode table's order.
        """
        LINE_TIME_NS = 0  # u32 LE: the mode's line time in ns, never 0.
        FRAME_LENGTH_FLOOR = 4  # u32 LE: the mode's shortest frame in lines.

        _NAMES = {
            0: 'LINE_TIME_NS',
            4: 'FRAME_LENGTH_FLOOR',
        }

    class LawFamily:
        """
        The first byte of a `LAWS` record: the law family whose payload follows, the family `meta.chip` names on a camera personality and `PROCESSING` on a block an NXS Module runs.

        The tree's families hold the ids the contract names. A family of its
        own takes an id of `LAW_FAMILY_FREE_FIRST` to `LAW_FAMILY_FREE_LAST`,
        and a second family on its id is refused.
        """
        GENERIC = 1  # The generic family, of facts that name no family: each mode runs at the rate its table sets.
        SONY_IMX = 2  # The Sony IMX family: a mode's rate is a frame length in lines.
        NATIVE = 3  # The NXS Camera's family: the head programs its own sensor and serves the camera map.
        PROCESSING = 4  # The processing family's record: a `PROCESSING_HEAD_SIZE` head in the `ProcessingField` layout, then compact ASCII JSON of the block's laws. No device reads either.

        _NAMES = {
            1: 'GENERIC',
            2: 'SONY_IMX',
            3: 'NATIVE',
            4: 'PROCESSING',
        }

    class ProcessingField:
        """
        Byte offsets inside the head of a `LAWS` record of the `PROCESSING` family, `PROCESSING_HEAD_SIZE` bytes. The rest of the record is compact ASCII JSON of the block's laws.
        """
        FAMILY = 0  # `LawFamily::PROCESSING`.
        TYPE_ID = 1  # The type id of a built-in block in its device's order, 0 in the image of a block that does not come with its device.
        GLUE_INTERFACE = 8  # u32 LE: the glue interface a `FUNCTION` image's body is built against, 0 in any other image.
        STACK_BYTES = 12  # u32 LE: the stack a `FUNCTION` image's body runs on, a multiple of 8, 0 in any other image.

        _NAMES = {
            0: 'FAMILY',
            1: 'TYPE_ID',
            8: 'GLUE_INTERFACE',
            12: 'STACK_BYTES',
        }

    class BodyField:
        """
        Byte offsets inside the `BODY` record, `BODY_RECORD_SIZE` bytes: the body a `FUNCTION`, a `NEURAL` or a `CALIBRATION` image carries after its trailer.
        """
        LENGTH = 0  # u32 LE: the body's bytes, from the first multiple of `BODY_ALIGN` past the trailer to the image's end.
        CRC32 = 4  # u32 LE: the CRC-32 (IEEE) of the body's bytes alone. The CRC-32 of the whole image stays the image's name.

        _NAMES = {
            0: 'LENGTH',
            4: 'CRC32',
        }

    class CalibrationField:
        """
        Byte offsets inside the body of a `CALIBRATION` image, `CALIBRATION_BODY_SIZE` bytes in four blocks of 128: the stereo table a block's parameter names.

        The head block at 0 holds the picture's size and the baseline, the
        blocks at 128 and 256 each hold one eye's table of 96 bytes at the
        block's start, and the block at 384 is reserved. Every byte a field
        does not hold reads 0.
        """
        WIDTH = 0  # u32 LE: the rectified picture's width in pixels.
        HEIGHT = 4  # u32 LE: the rectified picture's height in lines.
        BASELINE_MM = 8  # f32 LE: the baseline between the two eyes in mm.
        EYE_A = 128  # The first eye's block: its table of 96 bytes, which the device reads, then zeros.
        EYE_B = 256  # The second eye's block, in the first eye's layout.

        _NAMES = {
            0: 'WIDTH',
            4: 'HEIGHT',
            8: 'BASELINE_MM',
            128: 'EYE_A',
            256: 'EYE_B',
        }

    class CameraTailField:
        """
        Byte offsets inside the tail of the `CAMERA_MAP` record, after its mode table. A record that ends after the mode table carries no tail, and the device takes its default bounds.
        """
        BOUND_MS = 0  # Three u16 LE: the longest run of an APPLY, a RUN and a GATE commit in ms, in `ParamKind` order.
        PART_COUNT = 6  # The part probe's codes, at most `PART_CODES_MAX`; 0 for no probe, and the record ends here.
        PART_PROBE = 7  # The probe, `CAMERA_PROBE_SIZE` bytes of `CameraProbeField` fields, then `PART_COUNT` codes of `CAMERA_PART_CODE_SIZE` bytes each, `CameraPartCodeField` fields.

        _NAMES = {
            0: 'BOUND_MS',
            6: 'PART_COUNT',
            7: 'PART_PROBE',
        }

    class CameraProbeField:
        """
        Byte offsets inside the part probe of the `CAMERA_MAP` record, `CAMERA_PROBE_SIZE` bytes: the register the probe reads and the register that wakes the head for the read.
        """
        REG = 0  # u16 LE: the register the probe reads.
        REG_WIDTH = 2  # Bytes of the register's value, 1 to 4.
        REG_ORDER = 3  # The value's byte order: 0 least significant first, 1 most significant first.
        MASK = 4  # u32 LE: the bits of the value the codes compare.
        WAKE_REG = 8  # u16 LE: the register that wakes the head, 0xFFFF for none.
        WAKE_WIDTH = 10  # Bytes of the wake register's value.
        WAKE_ORDER = 11  # The wake value's byte order, as `REG_ORDER`.
        WAKE_BEFORE = 12  # u32 LE: the value written to the wake register before the read.
        WAKE_AFTER = 16  # u32 LE: the value written to it after the read.
        SETTLE_MS = 20  # u16 LE: the settle after each wake write, in ms.

        _NAMES = {
            0: 'REG',
            2: 'REG_WIDTH',
            3: 'REG_ORDER',
            4: 'MASK',
            8: 'WAKE_REG',
            10: 'WAKE_WIDTH',
            11: 'WAKE_ORDER',
            12: 'WAKE_BEFORE',
            16: 'WAKE_AFTER',
            20: 'SETTLE_MS',
        }

    class CameraPartCodeField:
        """
        Byte offsets inside one code of the part probe, `CAMERA_PART_CODE_SIZE` bytes.
        """
        VALUE = 0  # u32 LE: the masked value the code matches.
        PART = 4  # The `SensorPart` the value names.

        _NAMES = {
            0: 'VALUE',
            4: 'PART',
        }

    class Cmd:
        """
        `MapReg::CMD` values: what a commit cannot say. The argument is `MapReg::CMD_ARG`, written in the same transaction.
        """
        LOAD = 0  # Close the upload session and run the delivered image as the main VM's personality; a transient image until `SAVE`. An NXS Module stages a schedule image for `SAVE` and runs none.
        SAVE = 1  # Keep the loaded image in its socket (`StoreSocket`), replacing what the socket held. An image whose execution model has a socket on this device takes it. On an NXS Module a graph image takes the SCHEDULE-kind socket that holds an image of its name, else the first empty one, and any other image the IMAGE socket that holds an image of its name, else the first empty one. `CMD_ARG` is 0. `ENOTSUP` for an image this device stores no socket for, `ENOSPC` when every socket of its kind holds another name or the flash cannot hold it beside what it keeps, `ENODATA` with nothing loaded.
        DELETE = 2  # Empty socket `CMD_ARG`, an image's or a file's. `ENOENT` for an empty socket or one the device does not have.
        CLEAR_STORE = 3  # Empty every socket.
        ACTIVATE = 4  # Run the image socket `CMD_ARG` holds: a CLICK image on the main VM, a CAMERA image at the camera door, which then takes its configure from a RUN commit of the `MODE` row, the graph image of a SCHEDULE-kind socket on an NXS Module's executor. An NXS Module starts the root of that socket alone: a root another SCHEDULE-kind socket holds keeps running and is never stopped or started again. `ENOENT` for an empty socket, `EBADF` for an image that does not parse, `EBUSY` while a bring-up runs on the device, the schedule of any socket's root, since `VM_STATE` and `VM_ERROR` hold one verdict. A root that is up does not make the device busy. The schedule runs as the owner of the buses it names, and the main VM parks until the host starts it again: `VM_STATE` reads RUNNING while the schedule runs and IDLE after, `VM_ERROR` holds its result, 0 or the positive errno of the step that refused, both of the root the last `ACTIVATE` named, and the schedule's lines go to the device's log. An NXS Pod has no SCHEDULE socket.
        ABORT = 5  # Stop a commit in flight within 50 ms; `CMD_ERROR` pends until it stopped.
        DFU_BEGIN = 6  # Erase the secondary slot and open the firmware-update session.
        DFU_FINISH = 7  # Close the session, mark the swap pending and reboot to apply.
        REBOOT = 8
        CONFIRM_FW = 9  # Confirm the running firmware so the bootloader keeps it.
        ENTER_RECOVERY = 10  # Arm the bootloader's serial recovery and reset into it.
        STORE_PERSIST = 11  # Keep the identity and the CAN profile the device rows committed, with the running decimation rows and the calibration in effect.
        CALIB_APPLY = 12  # Validate the staged `CALIBRATION` record and apply it.
        CALIB_PERSIST = 13  # Keep the calibration in effect.
        CALIB_RELOAD = 21  # Apply the saved calibration again, the record every bring-up loads, in place of the calibration in effect. The identity record where none is saved. ENODEV with no calibration bank.
        PROC_START = 14  # Start procedure `CMD_ARG` of the running personality, its place in the personality's `INSTANCE_CAL` record. ENOENT for a place past its procedures.
        PROC_STOP = 16  # Close the procedure that collects until a host stops it: it solves and applies, and its verdict is the command's result.
        IDENTIFY = 17  # Hold the status LED lit for about 10 s.
        SESSION_ABORT = 18  # Close an open upload, firmware-update or file session.
        FILE_BEGIN = 19  # Open the file session on the sink `CMD_ARG` names, the model partition for 0 or the FILE socket 16 to 31, and erase it: `DFU_CHUNK` writes, reported through `DFU_PHASE` and `DFU_ACK`. `FILE` reads zeros from here. A FILE socket reads EMPTY from here, and a chunk past its `file_<n>_max` answers EFBIG. ENOTSUP on a device with no model partition and no FILE socket, ENOENT for a socket it routes no file to.
        FILE_FINISH = 20  # Close the file session and hash the sink's bytes against the staged `FILE` cells: 0 for a match, which keeps the cells and the bytes, EIO for a mismatch, which leaves the cells zero. A FILE socket's sink checks the file's head at the finish and refuses a file of another kind with EINVAL. A FILE socket a finish holds serves its entry and the CRC-32 of the bytes that landed in its `STORE_CRC` cell, for the host to compare with its own; one a finish refuses reads EMPTY. ENOTSUP on a device with no model partition and no FILE socket.
        RUN_PROGRAM = 22  # Run one forced program of a root an NXS Module runs, to its end. `CMD_ARG` bit `RUN_PROGRAM_SOCKET_BIT` picks the SCHEDULE-kind socket, clear `SCHEDULE` and set `SCHEDULE_1`, and its bits `RUN_PROGRAM_ROW_MASK` give the program's row in that root's `GRAPH_PROGRAMS`. The device runs the row's schedule for the row's resource. `CMD_ERROR` pends until the run ended, then reads 0 or the positive errno of the step that refused. `ENOENT` for an empty socket, a root that is not up or a row past the table, `EINVAL` for a row that is not a `FORCED` program. `EBUSY` while a bring-up runs, or where a camera's capture did not pause inside its bound. On the I²C map it answers `EBUSY` too while a session holds the device. Over Cyphal a request gets no reply while another transport holds a session, and during a pull of the device it answers `STATUS_FAILURE` and leaves `cmd_error` pending. `VM_STATE` and `VM_ERROR` keep the root the last `ACTIVATE` named. An NXS Pod has no SCHEDULE socket and answers `ENOENT`.

        _NAMES = {
            0: 'LOAD',
            1: 'SAVE',
            2: 'DELETE',
            3: 'CLEAR_STORE',
            4: 'ACTIVATE',
            5: 'ABORT',
            6: 'DFU_BEGIN',
            7: 'DFU_FINISH',
            8: 'REBOOT',
            9: 'CONFIRM_FW',
            10: 'ENTER_RECOVERY',
            11: 'STORE_PERSIST',
            12: 'CALIB_APPLY',
            13: 'CALIB_PERSIST',
            21: 'CALIB_RELOAD',
            14: 'PROC_START',
            16: 'PROC_STOP',
            17: 'IDENTIFY',
            18: 'SESSION_ABORT',
            19: 'FILE_BEGIN',
            20: 'FILE_FINISH',
            22: 'RUN_PROGRAM',
        }

        # Values no writer emits and every reader skips or refuses; their numbers stay reserved.
        RETIRED = frozenset({15})

    class ProcState:
        """
        `MapReg::PROC_STATE` values: where a personality's procedure stands.
        """
        IDLE = 0  # No procedure runs.
        WAITING = 1  # The procedure waits for the condition it runs under, the device held still for one.
        RUNNING = 2  # The procedure runs and ends by itself.
        COLLECTING = 3  # The procedure collects until a host closes it with `Cmd::PROC_STOP`.

        _NAMES = {
            0: 'IDLE',
            1: 'WAITING',
            2: 'RUNNING',
            3: 'COLLECTING',
        }

    class Session:
        """
        `MapReg::SESSION` values.
        """
        NONE = 0
        UPLOAD = 1
        DFU = 2
        PROCEDURE = 3
        FILE = 4

        _NAMES = {
            0: 'NONE',
            1: 'UPLOAD',
            2: 'DFU',
            3: 'PROCEDURE',
            4: 'FILE',
        }

    class DfuPhase:
        """
        `MapReg::DFU_PHASE` values.
        """
        IDLE = 0
        ERASING = 1
        READY = 2
        WRITING = 3
        FINISHING = 4
        ERROR = 5

        _NAMES = {
            0: 'IDLE',
            1: 'ERASING',
            2: 'READY',
            3: 'WRITING',
            4: 'FINISHING',
            5: 'ERROR',
        }

    class DiagCounter:
        """
        The order of the u16 counters at `MapReg::DIAG`.
        """
        DRDY_COALESCED = 0  # Data-ready edges that arrived while the previous wake was pending.
        INGRESS_REJECTS = 1  # Host commands the transport arbiter rejected because a session was open elsewhere.
        QUEUE_OVERFLOWS = 2  # Host writes dropped because the command queue was full.
        VM_IO_ERRORS = 3  # Measure-loop I/O errors the VM absorbed.
        PROBE_FAILURES = 4  # Entries into PROBE_FAILED: one per run whose first probe attempt failed.
        RUNS = 5  # Commits of kind RUN accepted since boot.
        RESET_CAUSE = 6  # The reset cause of this boot as the hardware's flags.
        BUS_HEALS = 7  # Resets of the host-bus peripheral after a transfer the bus cut.
        VM_IO_ERRNO = 8  # The positive errno of the latest measure-loop I/O error the VM absorbed, 0 before the first.
        BUS_HEAL_ERRNO = 9  # The positive errno of the failed transfer that preceded the latest heal, 0 before the first.

        _NAMES = {
            0: 'DRDY_COALESCED',
            1: 'INGRESS_REJECTS',
            2: 'QUEUE_OVERFLOWS',
            3: 'VM_IO_ERRORS',
            4: 'PROBE_FAILURES',
            5: 'RUNS',
            6: 'RESET_CAUSE',
            7: 'BUS_HEALS',
            8: 'VM_IO_ERRNO',
            9: 'BUS_HEAL_ERRNO',
        }

    SERIAL_SIZE = 12  # Bytes of the serial number at `MapReg::SERIAL`.

    MAP_ID_VALUE = 196  # `MapReg::MAP_ID` at every door of every device.

    RELEASE_VALUE = 1025  # The release this device runs, served at `RELEASE`: MAJOR, MINOR and PATCH one byte each from the low byte up, then 0, the product's `VERSION` file.

    MAP_SIZE = 65536  # Bytes the map spans.

    MAP_LATCH_SIZE = 256  # Bytes a read latches at its first byte, the header.

    DESC_PAGE_SIZE = 32768  # Bytes the `DESCRIPTION` window serves per `DESC_PAGE`.

    REGION_ENTRY_SIZE = 8  # Bytes of one `REGION_TABLE` entry.

    REGION_TABLE_MAX = 16  # Entries `REGION_TABLE` holds.

    REGION_FLAG_WRITABLE = 1  # `RegionField::FLAGS` bit 0: the region takes writes.

    REGION_FLAG_TIME_SYNC = 2  # `RegionField::FLAGS` bit of a `DEVICE` entry: the region serves `TIME_SYNC`.

    REGION_FLAG_CALIBRATION = 4  # `RegionField::FLAGS` bit of a `DEVICE` entry: the region serves `CALIBRATION`, the running personality's record.

    REGION_FLAG_DIAG = 8  # `RegionField::FLAGS` bit of a `DEVICE` entry: the region serves `DIAG`.

    REGION_FLAG_CONTEXT = 16  # `RegionField::FLAGS` bit of a `DEVICE` entry: the region serves `CONTEXT`.

    CELLS_ARRAYS = 5  # Arrays of the `CELLS` region, `LIVE` through `STAGED`.

    POD_REGION_CELLS = 4096  # A pod's `CELLS` region base, `MapReg::LIVE`; its size is `CELLS_ARRAYS` × 4 × `POD_ROW_CAPACITY`.

    REGION_DEVICE = 24576  # The `DEVICE` region base of an NXS device, `MapReg::SERIAL`.

    REGION_DEVICE_SIZE = 1024

    REGION_SAMPLES = 25600  # The `SAMPLES` region base of an NXS device, `MapReg::SAMPLE_RECORD`.

    REGION_SAMPLES_SIZE = 512

    REGION_STORE = 26112  # The `STORE` region base of an NXS device, `MapReg::STORE_DIRECTORY`.

    REGION_STORE_SIZE = 2048

    REGION_OUTPUTS = 28672  # The `OUTPUTS` region base of an NXS device, `MapReg::OUTPUTS`.

    REGION_OUTPUTS_SIZE = 1024

    GENERATION_SIZE = 16  # Bytes of `MapReg::GENERATION`, the same bytes the Cyphal register `aliensense.nxs.generation` serves.

    COMMIT_APPLY = 1  # `MapReg::COMMIT` value that applies the staged set.

    COMMIT_DISCARD = 2  # `MapReg::COMMIT` value that clears the staged set and changes nothing else.

    ROW_SIZE = 64  # Bytes of one parameter or output row.

    POD_ROW_CAPACITY = 64  # Rows a pod's `CELLS` region holds, its `ROW_CAPACITY`.

    ROW_CAPACITY_MAX = 1024  # Rows the layout allows a device to declare in `ROW_CAPACITY`.

    OUTPUT_ROW_SIZE = 32  # Bytes of one row of a device's description of its outputs, the `OutputRowField` layout.

    DEVICE_OUTPUTS_MAX = 16  # Outputs a device describes at most, rows of its description of its outputs.

    OUTPUT_NONE = 255  # `OutputRowField::SOURCE` and `PHASE`: the row has none.

    FRAME_MARKER_SIZE = 32  # Bytes of the frame marker, the `FrameMarkerField` layout.

    FRAME_MARKER_MAGIC = 1179867214  # `FrameMarkerField::MAGIC`: the bytes `NXSF` in record order, read as a little-endian u32.

    FRAME_MARKER_VERSION = 1  # `FrameMarkerField::VERSION` of the layout `FrameMarkerField` names.

    FRAME_MARKER_FLAG_MID_EXPOSURE = 1  # `FrameMarkerField::FLAGS` bit: the marker's `TIME_US` is the exposure's middle.

    MAX_OUTPUT_ROWS = 16  # Rows of the running loop's `OUTPUTS` record the device serves, the image's `MAX_OUTPUT_ROWS`.

    PORT_ROW_SIZE = 32  # Bytes of one row of the `PORTS` record.

    MAX_PORT_ROWS = 32  # Port rows an image declares at most: a host's eight camera connectors, each a connector row and its CSI, I²C and reset members.

    PRESENT_ROW_SIZE = 8  # Bytes of one entry of the `PRESENTATION` record, the `PresentField` layout.

    PRESENT_FLAG_LABELS = 1  # `PresentField::FLAGS` bit: the record's tail names this row's values.

    LABEL_CHARS_MAX = 31  # Characters of a value's name in the `PRESENTATION` record at most.

    IDENTITY_SIZE = 64  # Bytes of the `IDENTITY` record, the `IdentityField` layout, which every image carries.

    MODEL_SIZE = 64  # Bytes of the `MODEL` record and of `MapReg::FILE`, the `FileField` layout.

    BODY_RECORD_SIZE = 8  # Bytes of the `BODY` record, the `BodyField` layout.

    PROCESSING_HEAD_SIZE = 16  # Bytes of the head of a `LAWS` record of the `PROCESSING` family, the `ProcessingField` layout; the record's JSON follows it.

    CALIBRATION_BODY_SIZE = 512  # Bytes of a `CALIBRATION` image's body, four blocks of 128 in the `CalibrationField` layout.

    CONTEXT_HEAD_SIZE = 64  # Bytes of a port Context's head, the `ContextField` layout.

    CONTEXT_SLICE_SIZE = 32  # Bytes of one block's slice of a port Context, the `ContextSliceField` layout.

    CONTEXT_SLICE_VALUES_SIZE = 24  # Bytes of a slice's `VALUES`: the values a block keeps, 192 bits at most.

    CONTEXT_SLICES_MAX = 32  # Slices a port Context holds, one per block by its index: the blocks a graph image carries at most.

    CONTEXT_POLICIES_MAX = 32  # Policy entries a port Context holds, `ContextPolicyField`: one per `WITNESS` program of the image with a watched value, and one per program the owner's port look is due to run.

    CONTEXT_POLICY_SIZE = 16  # Bytes of one policy entry of a port Context, the `ContextPolicyField` layout.

    CONTEXT_POLICY_HELD = 1  # `ContextPolicyField::FLAGS`: the watched value holds past its last edge.

    CONTEXT_POLICY_DUE = 2  # `ContextPolicyField::FLAGS`: the program is due and the executor does not run it, since it holds the port or the bus; the owner's port look runs it, and the next bring-up clears the mark.

    CONTEXT_POLICY_ESCALATED = 4  # `ContextPolicyField::FLAGS`: on a row, its `ESCALATE` program came due, and no other edge escalates until the value goes back; on the escalated program's entry, an escalation made it due, and no other one does until a link it escalated for comes up.

    CAMERA_STATE_BITS = 8  # Bits a camera's `state` value takes at the head of its slice's `VALUES`, its door's `STATE` cell; its `probe` follows.

    CAMERA_PROBE_BITS = 8  # Bits a camera's `probe` value takes after its `state` in its slice's `VALUES`, its door's `PROBE` cell; its personality's values follow.

    CONTEXT_SERVED_SIZE = 128  # Bytes of `MapReg::CONTEXT`: a port Context's head then its first two slices.

    CONTEXT_SIZE = 2048  # Bytes of a port Context as its owner keeps it: the head, `CONTEXT_SLICES_MAX` slices, then `CONTEXT_POLICIES_MAX` policy entries, the bytes past them 0.

    CONTEXT_MAGIC = 1129861966  # `ContextField::MAGIC`: the bytes `NSXC` in record order, read as a little-endian u32.

    CAMERA_HEAD_SIZE = 16  # Bytes of the `CAMERA_HEAD` record, the `CameraHeadField` layout.

    CAMERA_FLAG_TAKES_TRIGGER = 1  # `CameraHeadField::FLAGS` bit: the head takes the NXS Hub's trigger.

    CAMERA_FLAG_PULSE_EXPOSURE = 2  # `CameraHeadField::FLAGS` bit: the trigger pulse's width is the exposure.

    INSTANCE_CAL_HEAD_SIZE = 4  # Bytes of the head of the `INSTANCE_CAL` record, the `InstanceCalField` layout.

    GRAPH_SOURCE_SIZE = 16  # Bytes of the `GRAPH_SOURCE` record.

    GRAPH_DIGEST_SIZE = 16  # Bytes of a declaration's digest in the `GRAPH_SOURCE` record.

    GRAPH_STAGE_SIZE = 8  # Bytes of one row of a block's base staging.

    GRAPH_STEP_SIZE = 8  # Bytes of one step of a schedule.

    FIRST_ROW_ENTRY = 16  # The first step entry of a camera block that commits a row: an entry below it is a `CamAction`, and `FIRST_ROW_ENTRY` plus a row's index commits that row at the step's value.

    ENTRY_ROW_SIZE = 32  # Bytes of one row of the `ENTRIES` record.

    VALUE_ROW_SIZE = 32  # Bytes of one row of the `VALUES` record.

    CONNECTION_ROW_SIZE = 32  # Bytes of one row of the `GRAPH_CONNECTIONS` record.

    BLOCK_ROW_SIZE = 128  # Bytes of one row of the `GRAPH_BLOCKS` record.

    RESOURCE_ROW_SIZE = 64  # Bytes of one row of the `GRAPH_RESOURCES` record.

    GRAPH_PORT_ROW_SIZE = 32  # Bytes of one row of the `GRAPH_PORTS` record.

    GRAPH_SCHEDULES_HEAD_SIZE = 4  # Bytes of the head of the `GRAPH_SCHEDULES` record.

    GRAPH_SCHEDULE_HEAD_SIZE = 64  # Bytes of the head of one schedule of the `GRAPH_SCHEDULES` record.

    PROGRAM_ROW_SIZE = 64  # Bytes of one row of the `GRAPH_PROGRAMS` record.

    GRAPH_STEPS_MAX = 64  # Steps one schedule holds at most.

    ENTRIES_MAX = 32  # Entries an NXS Hub program names at most.

    VALUES_MAX = 32  # Values a block names at most.

    GRAPH_CONNECTIONS_MAX = 128  # Connections a graph image carries at most.

    GRAPH_PROGRAMS_MAX = 128  # Programs a graph image carries at most.

    GRAPH_RESOURCES_MAX = 8  # Resources a graph image carries at most.

    GRAPH_PORTS_MAX = 16  # Rows of the `GRAPH_PORTS` record a graph image carries at most.

    GRAPH_SCHEDULES_MAX = 32  # Schedules a graph image carries at most.

    BLOCK_NAME_LEN = 32  # Bytes of a name in a graph record, NUL-padded, the name's NUL inside the field: a block's, a runner's, an image's, a resource's, a program's and a schedule's, 31 characters at most.

    GRAPH_NONE = 255  # A link, a parameter or a trigger value a graph record names as absent.

    GRAPH_STEP_OVERRIDE = 1  # `GraphStepField::FLAGS`: the step stages its value into the parameter `GRAPH_STEP_INDEX` names: the block image's for a `VM` block, the personality's for a camera action.

    GRAPH_STEP_SOFT = 2  # `GraphStepField::FLAGS`: a failure of the step is reported and the schedule goes on.

    GRAPH_STEP_AT = 4  # `GraphStepField::FLAGS`: the step runs its block's program at the address its value names, not at the block's own: a program that moves its block runs where the block answers before it.

    GRAPH_STEP_INDEX = 240  # `GraphStepField::FLAGS` bits 4..7: the parameter an override stages, or the `ParamKind` a door block's commit runs as.

    PROGRAM_TOUCH_RESOURCE = 1  # `ProgramField::TOUCHES`: the program holds the resource its `RESOURCE` names.

    PROGRAM_TOUCH_PORT = 2  # `ProgramField::TOUCHES`: the program holds every resource of the port.

    PROGRAM_TOUCH_BUS = 4  # `ProgramField::TOUCHES`: the program holds the port's bus for its whole run.

    PORT_TYPE_FREE_FIRST = 224  # The first `PortType` id a family's own type takes; every id below it is the contract's.

    PORT_TYPE_FREE_LAST = 254  # The last `PortType` id a family's own type takes.

    LAW_FAMILY_FREE_FIRST = 128  # The first `LawFamily` id a law family of its own takes; every id below it is the contract's.

    LAW_FAMILY_FREE_LAST = 254  # The last `LawFamily` id a law family of its own takes.

    PARAM_FAMILY_FREE_FIRST = 128  # The first `ParamFamily` byte a family outside the tree takes; every family below it is the contract's.

    PARAM_FAMILY_FREE_LAST = 254  # The last `ParamFamily` byte a family outside the tree takes.

    PARAM_FAMILY_SHIFT = 8  # The bits a `ParamId` shifts down to its `ParamFamily` byte; its low byte is the id within the family.

    ROW_FRESH_MS_AT = 44  # Byte offset of `FRESH_MS` in a range row, a u16 LE in the reserved bytes after the min, the max and the step: the window in ms within which the host commits the APPLY row again while the gate is open, else the device parks its GATE row; 0 for no window. An enum row carries none.

    ROW_BOUND_MIN_AT = 46  # Byte offset in a range row of the run value that holds the device-read minimum, stored as its run-value index plus one: 0 names none, and the row's own bound stands. After a run the camera map paints `MIN` from that value, in the row's unit, inside the row's span and the camera law. An enum row carries none.

    ROW_BOUND_MAX_AT = 47  # Byte offset in a range row of the run value that holds the device-read maximum, as `ROW_BOUND_MIN_AT` holds the minimum: the camera map paints `MAX` from it after a run, and a commit clamps under it.

    ROW_CUSTOM_RUN_AT = 48  # Byte offset in a camera personality's custom APPLY range row of the run value its commit stages, stored as its run-value index plus one: 0 names none, and a commit of the row is refused. The camera map writes the committed value, held in the row's range, to that run value with no law, and paints `LIVE` from it after a run. Any other row reads 0 there.

    ROW_NAME_LEN = 16

    ROW_UNIT_LEN = 6

    ROW_VALUES_MAX = 16  # Enum values a row holds as u16.

    ROW_TYPE_RANGE = 1

    ROW_TYPE_SIGNED = 2

    ROW_TYPE_WIDE = 4

    ROW_TYPE_LIST = 8  # The enum's values are in the personality's `ROW_VALUES` record, not inline; `RowField::COUNT` reads 0.

    ROW_WIDE_VALUES_MAX = 8

    ROW_FLAG_READ_ONLY = 1

    ROW_FLAG_GRAPH = 4  # The graph's owner sets the row from the rig's facts, a line time for one; a kernel driver offers it read-only.

    ROW_FLAG_OWNER = 224  # The owner tag in `RowField::FLAGS` bits 5..7: the index of the trailer the row belongs to, the pod's own rows carrying the last trailer's index.

    OUTPUT_FLAG_BIG_ENDIAN = 1

    OUTPUT_FLAG_STRING = 2

    MODE_TABLE_MAX = 16

    MODE_ENTRY_SIZE = 16

    CAMERA_MAP_HEAD_SIZE = 31  # Bytes of the `CAMERA_MAP` record's head, the first law row's offset.

    CAMERA_LAW_ROW_SIZE = 8  # Bytes of one law row of the `CAMERA_MAP` record.

    CAMERA_MAP_TAIL_SIZE = 7  # Bytes of the `CAMERA_MAP` record's tail before its part probe: the bounds and the code count.

    CAMERA_PROBE_SIZE = 22  # Bytes of the part probe before its codes.

    CAMERA_PART_CODE_SIZE = 5  # Bytes of one code of the part probe.

    PART_CODES_MAX = 8  # Codes the part probe of a CAMERA_MAP record names at most.

    MODE_FLAG_DEFAULT = 1

    MODE_FLAG_TRIGGERABLE = 2

    FLIP_X = 1

    FLIP_Y = 2

    ROW_UNREAD = 2147483648  # The `LIVE` a read-only row may serve before its first reading, the one value outside its range: an unsigned read-only row keeps its `MAX` below it.

    STORE_SOCKETS_MAX = 8  # The entries of `STORE_DIRECTORY`, the sockets 0 to 7, and the sockets an NXS Pod's store has room for.

    STORE_TABLE_SOCKETS = 32  # The socket numbers, the `StoreSocket` values a device may have: the cells of `STORE_CRC`, the entries of `STORE_DIRECTORY` and `STORE_DIRECTORY_UPPER`.

    STORE_FILE_FIRST = 16  # The first FILE socket, `StoreSocket::FILE_0`: the sockets below it hold an image the store keeps, those from it a file the device routes.

    STORE_ENTRY_SIZE = 16

    BUILD_INFO_SIZE = 64

    TIME_SYNC_RECORD_SIZE = 32  # The clock relation, written whole; the device applies the bytes before `TIME_SYNC_RECORD_SOURCE_OFF`.

    TIME_SYNC_RECORD_OFFSET_OFF = 0  # i64 LE host minus device offset, microseconds.

    TIME_SYNC_RECORD_BOUND_OFF = 8  # u32 LE error bound, microseconds.

    TIME_SYNC_RECORD_RATE_OFF = 12  # i32 LE clock rate, parts per billion.

    TIME_SYNC_RECORD_VALID_FOR_OFF = 16  # u32 LE validity window, microseconds.

    TIME_SYNC_RECORD_SOURCE_OFF = 20  # u8 served on a read, 0 none or stale, 1 host.

    TIME_SYNC_RECORD_VALID_OFF = 21  # u8 served on a read, 1 while the discipline is fresh.

    DIAG_COUNTER_COUNT = 16

    SAMPLE_RECORD_LATCH_TIME_OFF = 0  # u64 LE microseconds of the device clock when the read latched.

    SAMPLE_RECORD_TIMESTAMP_OFF = 8

    SAMPLE_RECORD_SEQ_OFF = 16

    SAMPLE_RECORD_DATA_OFF = 18

    SAMPLE_RECORD_DATA_MAX = 110

    SAMPLE_BURST_MAX = 256

    SAMPLE_BURST_NEXT_INDEX_OFF = 8

    SAMPLE_BURST_COUNT_OFF = 10

    SAMPLE_BURST_RECORD_SIZE_OFF = 11

    SAMPLE_BURST_PENDING_OFF = 12

    SAMPLE_BURST_RECORDS_OFF = 14

    SAMPLE_BURST_REC_TIMESTAMP_OFF = 0  # Burst record: acquisition `timestamp_us` (u64 LE, device clock).

    SAMPLE_BURST_REC_SEQ_OFF = 8  # Burst record: sample sequence number (u16 LE).

    SAMPLE_BURST_REC_DATA_OFF = 10  # Burst record: offset of the sample bytes; a record is this plus the sample size.

    SAMPLE_FIFO_CAPACITY = 2048  # Bytes of records the sample queue holds.

    TRANSFER_CURSOR_OFF = 0  # u32 LE byte offset of the chunk inside the image, the first cells of a chunk write.

    TRANSFER_DATA_OFF = 4

    TRANSFER_CHUNK_MAX = 128  # Bytes of image data one chunk write carries at most.

    SESSION_STALE_MS = 5000  # An open session with no chunk for this long closes by itself.

    DFU_IMAGE_MAX = 221184  # Bytes the secondary slot holds.

    CMD_DOORBELL_BIT = 128

    CMD_OPCODE_MASK = 127

    CMD_ERR_PENDING = 255

    RUN_PROGRAM_SOCKET_BIT = 128  # The bit of `Cmd::RUN_PROGRAM`'s `CMD_ARG` that picks the SCHEDULE-kind socket: clear for `SCHEDULE`, set for `SCHEDULE_1`.

    RUN_PROGRAM_ROW_MASK = 127  # The bits of `Cmd::RUN_PROGRAM`'s `CMD_ARG` that give the program's row in the root's `GRAPH_PROGRAMS`, which `GRAPH_PROGRAMS_MAX` rows fill.

    STATUS_SAMPLE_READY = 1

    STATUS_ERROR = 2

    STATUS_STEADY = 4  # Set on an NXS Module while every root it runs ended its bring-up 0, the trigger its graph holds was entered, and each camera its capture takes gave one full second with no frame counted missed. Cleared at an `ACTIVATE`, a park, a `RUN_PROGRAM`, a resource taken down, or a second with a missed frame. An NXS Pod reads it 0.

    STATUS_RUNNING = 128

    BOUND_LATENESS_MS = 5  # How late past its bound a run can still be on the device's bus, the transfer in flight at the deadline, a 128-byte burst at 400 kHz rounded up. The device adds it to the longest bound of the staged rows' kinds when it paints `RUN_MS`, so a host reads `STATE` once after the painted time.

    EMPTY_SET_RUN_MS = 9  # `RUN_MS` with nothing staged, in ms: the time a device ends an empty set's commit in, the APPLY floor. It reads so at power-on, after a discard and after every commit, and a host waits it for an empty set's commit.

class OpErrors:

    class OpErrorCode:
        """
        `OP_ERROR` operand values the compiler emits — the byte `ERROR_CODE` carries.

        A faulting `OP_ERROR` stores its operand in the VM's error byte,
        which `ERROR_CODE` mirrors. The compiler emits these four; a
        driver may raise any other value as its own code. The firmware
        maps `TIMEOUT` and `MISMATCH` to the `VmErr` return codes of the
        same name so they log as `VM_TIMEOUT` / `VM_MISMATCH` instead of
        `VM_USER_ERROR`. Every other VM fault leaves the byte 0, so
        `VM_STATE` = 2 with `ERROR_CODE` = 0 is a fault the register map
        cannot classify (`VM_IO_ERRORS` counts the I/O ones).
        """
        TIMEOUT = 17  # `read_until`/`read_n` exceeded `timeout_ms`.
        MISMATCH = 18  # `expect()` byte mismatch.
        WHO_AM_I_MISMATCH = 192  # The WHO_AM_I prologue read matches none of the declared values.
        COMPANION_MISMATCH = 193  # The same check failed on a companion die (`I2C_COMPANIONS`).

        _NAMES = {
            17: 'TIMEOUT',
            18: 'MISMATCH',
            192: 'WHO_AM_I_MISMATCH',
            193: 'COMPANION_MISMATCH',
        }

class Personality:

    class CamRunState:
        """
        State of the camera run the camera door reports through `MapReg::STATE` and the `LIVE` cell of the `MODE` row.

        A run is one pass of the personality's probe and configure programs
        on the second VM instance. IDLE before the first run; a terminal
        state stands until the next commit that runs. A terminal state ends
        the run's commit with its verdict in `MapReg::ERROR`: DONE 0,
        PROBE_FAILED the probe errno, FAULTED the VM fault errno (ETIMEDOUT
        for a hard poll, EIO for a register op past its retries), ABORTED
        ECANCELED.
        """
        IDLE = 0
        LOADING = 1
        PROBING = 2
        CONFIGURING = 3
        DONE = 4
        PROBE_FAILED = 5
        FAULTED = 6
        ABORTED = 7

        _NAMES = {
            0: 'IDLE',
            1: 'LOADING',
            2: 'PROBING',
            3: 'CONFIGURING',
            4: 'DONE',
            5: 'PROBE_FAILED',
            6: 'FAULTED',
            7: 'ABORTED',
        }

    class SensorPart:
        """
        The values of a camera personality's `PART` row: the part of the sensor on the head, colour or monochrome.
        """
        UNKNOWN = 0  # No probe read the part and the facts declare none: a head silent through the probe, or a code its probe names no part for.
        COLOUR = 1  # A colour filter array over the pixels: the part a declaration names `color`.
        MONO = 2  # No colour filter array: the part a declaration names `mono`.

        _NAMES = {
            0: 'UNKNOWN',
            1: 'COLOUR',
            2: 'MONO',
        }

    class TriggerCode:
        """
        The values of a camera's `TRIGGER` row: the trigger conversions a head serves, by their meaning, so a driver names them without the trailer.
        """
        FREERUN = 0  # No trigger: the sensor runs at its frame period.
        FAST = 1  # The trigger pulse's width is the exposure: one frame per pulse, the exposure row set by the pulse.
        SEQUENTIAL = 2  # One frame per trigger pulse at the exposure the row holds.

        _NAMES = {
            0: 'FREERUN',
            1: 'FAST',
            2: 'SEQUENTIAL',
        }

    class CamAction:
        """
        What one camera run does, as the personality's `action` run parameter selects it.

        The host stages the parameter by its name, the image carrying no
        index for it; a personality that declares none runs its whole
        program on every run. PARK leaves the sensor in standby, APPLY
        leaves the stream as it found it, and every other action leaves it
        streaming. APPLY and TRIGGER are the camera map's: the staged frame
        length, exposure and gain under the group hold, and the trigger
        conversion of a running sensor; a mode switch from the camera map
        is a CONFIGURE.
        """
        CONFIGURE = 0  # The whole program: the tables, the timing, the start.
        PARK = 1  # Standby.
        START = 2  # A start from standby.
        TIMING = 3  # The timing program under standby, then the start.
        APPLY = 4  # The staged frame length, exposure and gain under the group hold.
        TRIGGER = 5  # The staged trigger conversion on a running sensor.

        _NAMES = {
            0: 'CONFIGURE',
            1: 'PARK',
            2: 'START',
            3: 'TIMING',
            4: 'APPLY',
            5: 'TRIGGER',
        }

    CAM_REG_RETRIES = 5  # Register-op retries of the camera VM instance before a fault; matches the host engine's write ladder.

    CAM_REG_RETRY_DELAY_MS = 50  # Delay between camera register-op retries.

    MAP_REG_RETRIES = 2  # Register-op retries of a camera door apply before a fault.

    MAP_REG_RETRY_DELAY_MS = 1  # Delay between a camera door apply's register-op retries.

    CAM_ABORT_LATENCY_MS = 50  # Upper bound on the time from `Cmd::ABORT` to the ABORTED state.

    CAM_PART_WAIT_MS = 500  # How long the boot read of the head's part tries a silent head before the doors start.

    CAM_PART_RETRY_MS = 20  # The pause between two tries of the part probe while the head does not answer.

class RunnerStates:

    class RunnerState:
        """
        Driver lifecycle state.

        Sits above `VmState` (IDLE/RUNNING/ERROR). Happy path:
        NO_DRIVER → PROBING → MEASURING.
        """
        NO_DRIVER = 0  # No driver loaded into the VM.
        LOADING = 1  # Driver loaded, VM not running (post-STOP).
        PROBING = 2  # VM running probe + configure; no samples yet.
        MEASURING = 3  # VM in measure loop; sample_count > 0.
        PROBE_FAILED = 5  # The run's first probe attempt failed. An attempt follows every second, and the personality and its slot stay as the run left them.

        _NAMES = {
            0: 'NO_DRIVER',
            1: 'LOADING',
            2: 'PROBING',
            3: 'MEASURING',
            5: 'PROBE_FAILED',
        }

class VmErrs:

    class VmErr:
        """
        Negative return codes of the VM operations and the runner that wraps them.

        `step()` runtime failures (`INVALID_OPCODE`, `PC_OUT_OF_RANGE`,
        `REG_OUT_OF_RANGE`, `IO_ERROR`, `USER_ERROR`, `UART_ERROR`,
        `DRDY_TIMEOUT`, `ADC_ERROR`, `TIMEOUT`, `MISMATCH`, `POLL_TIMEOUT`,
        `PARAM_OUT_OF_RANGE`, `DIV_BY_ZERO`, `NO_STORAGE`) transition
        the VM to `VmState::ERROR` before returning. `step()` precondition
        failures (`NOT_RUNNING` — called while idle) do not touch state;
        they signal "this call wasn't legal in the current state" rather
        than "execution went wrong." `PROGRAM_TOO_LARGE` is returned by
        `load_program()` for a program past the VM's program buffer,
        `VM_MAX_PROGRAM_SIZE` on an NXS Pod and `VM_HOST_PROGRAM_SIZE` on
        the host VM, and by the host VM for a program past the slot that
        keeps it unsealed.

        These are return values, promoted to log names by `vm_err_str()`;
        they never reach the wire (`ERROR_CODE` carries the `OP_ERROR`
        operand). A run reports each as the errno `vm_err_errno()` names:
        the sensor's faults keep their own (a timeout, a bus error, a
        mismatch, an error the personality raised), and every other code is
        the program's, `EFAULT`.
        """
        INVALID_OPCODE = -400
        PC_OUT_OF_RANGE = -401
        REG_OUT_OF_RANGE = -402
        PROGRAM_TOO_LARGE = -403
        NOT_RUNNING = -404
        IO_ERROR = -405
        USER_ERROR = -406
        UART_ERROR = -407
        DRDY_TIMEOUT = -408
        ADC_ERROR = -409  # `OP_ADC_READ`: `AnalogInI::read` failed.
        TIMEOUT = -417  # `read_until`/`read_n` exceeded `timeout_ms`.
        MISMATCH = -418  # `TracedSlice.expect()` byte mismatch.
        SAMPLE_WATCHDOG = -419  # No new sample within 2 × expected period.
        RUNAWAY_LOOP = -420  # `VM_MAX_STEPS_PER_YIELD` instructions without a scheduling point.
        POLL_TIMEOUT = -421  # `OP_POLL_REG` without the soft flag: the masked value never matched within `timeout_ms`.
        PARAM_OUT_OF_RANGE = -422  # `OP_PARAM_LOAD` / `OP_PARAM_STORE` index past `MAX_PARAMS`.
        DIV_BY_ZERO = -423  # `OP_DIVU_REG` with a zero divisor.
        NO_STORAGE = -424  # A sample-commit or 64-bit work opcode on an instance built without the sample ring or the work buffer.
        DEADLINE = -425  # The run reached the deadline `set_deadline` set; the camera map reads it as `ETIME`.

        _NAMES = {
            -400: 'INVALID_OPCODE',
            -401: 'PC_OUT_OF_RANGE',
            -402: 'REG_OUT_OF_RANGE',
            -403: 'PROGRAM_TOO_LARGE',
            -404: 'NOT_RUNNING',
            -405: 'IO_ERROR',
            -406: 'USER_ERROR',
            -407: 'UART_ERROR',
            -408: 'DRDY_TIMEOUT',
            -409: 'ADC_ERROR',
            -417: 'TIMEOUT',
            -418: 'MISMATCH',
            -419: 'SAMPLE_WATCHDOG',
            -420: 'RUNAWAY_LOOP',
            -421: 'POLL_TIMEOUT',
            -422: 'PARAM_OUT_OF_RANGE',
            -423: 'DIV_BY_ZERO',
            -424: 'NO_STORAGE',
            -425: 'DEADLINE',
        }

class VmStates:

    class VmState:
        """
        VM lifecycle state, served raw in the `VM_STATE` register.

        `RUNNING` while a driver executes; a `step()` runtime failure
        (see `VmErr`) moves the VM to `ERROR`; `IDLE` otherwise.
        """
        IDLE = 0
        RUNNING = 1
        ERROR = 2

        _NAMES = {
            0: 'IDLE',
            1: 'RUNNING',
            2: 'ERROR',
        }
