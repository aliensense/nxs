"""Transport-independent NXS client SDK. `NxsClient` is the contract every
transport implements; transports supply the primitives, this layer the shared
procedures: sample decoding, descriptor re-sync, stream dispatch."""
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from nxs._generated_constants import FieldSemantics
from nxs._generated_constants import NxsMap
from nxs._generated_constants import RunnerStates
from nxs.personality.click_facts import is_calibrated, is_decodable, parse_sample

from nxs.personality.device_errors import (
    CALIB_ERR_REASON, CAM_VERDICT_REASON, COMMISSION_ERR_REASON, DFU_ERR_REASON, DeviceRefused,
    ERRNO_EAGAIN, ERRNO_EBADF, ERRNO_EBUSY, ERRNO_ECANCELED, ERRNO_EEXIST, ERRNO_EINVAL,
    ERRNO_ENODATA, ERRNO_ENOENT, ERRNO_ENOTSUP, LOAD_ERR_REASON, PULL_ERR_REASON,
    SESSION_LIVE_REASON, STORE_ERR_REASON, XFER_ERR_REASON, err_reason,
    exc_detail, import_failure_detail, op_error_name,)
from nxs.personality.capabilities import (
    ADDR_UNSET, CAL_VECTORS, CAN_BITRATE_PROFILES,
    CAN_TERM_OFF, CAN_TERM_ON, CAN_TERM_UNSET, COMMISSION_TOPICS,
    CalibrationRecord, CamRunState, NODE_ID_ANONYMOUS, NODE_ID_MAX,
    ROTATION_NAMES, RUNNING_SOCKET, SCALAR_TOPIC_SPAN, SUBJECT_ID_MAX, SupportsBitTiming,
    SupportsCalibration, SupportsCameraRun, SupportsCanTermination,
    SupportsCommissioning, SupportsEgressDecimation, SupportsFaultCounters,
    SupportsIdentify, SupportsRecovery, SupportsSampleFifo, SupportsSocketPeek,
    SupportsTimeSync, rotation_code, rotation_name, validate_can_bitrate, validate_can_term,
    validate_commission, validate_sample_fifo_depth,)
from nxs.personality.running_sensor import active_driver_tag, name_tags
from nxs.personality.firmware import (
    DFU_REBOOT_TIMEOUT_S, FirmwareTooOld, MIN_FIRMWARE, MIN_FIRMWARE_ASSET, Release120Methods,
    await_reachable,
    contract_mismatch, firmware_too_old, parse_fw_identity, push_and_verify,
    read_firmware_version, read_identity, require_firmware, update_verdict,)
from nxs import release_1_2_0
from nxs.time_sync import (
    DRIVER_UP_POLL_S, DRIVER_UP_TIMEOUT_S, PUSH_ECHO_POLL_S,
    PUSH_ECHO_TIMEOUT_S, PUSH_INTERVAL_S, SYNC_LOST_PUSHES,
    Exchange, TimeSyncEstimator, await_driver_up, bracketed,
    estimate_and_push,)

#: The names the client has always answered to, wherever they now live.
__all__ = [
    "RUNNING_SOCKET", "ADDR_UNSET", "CALIB_ERR_REASON", "CAL_READ_ATTEMPTS",
    "CAL_REFRESH_S", "CAL_VECTORS", "CAM_VERDICT_REASON",
    "CAN_BITRATE_PROFILES", "CAN_TERM_OFF", "CAN_TERM_ON", "CAN_TERM_UNSET",
    "COMMISSION_ERR_REASON", "COMMISSION_TOPICS", "CalibrationRecord",
    "CamRunState", "DFU_ERASE_TIMEOUT_S", "DFU_ERR_REASON",
    "DFU_REBOOT_TIMEOUT_S", "DRIVER_UP_POLL_S", "DRIVER_UP_TIMEOUT_S",
    "DeviceRefused", "ERRNO_EAGAIN", "ERRNO_EBADF", "ERRNO_EBUSY", "ERRNO_ECANCELED",
    "ERRNO_EEXIST", "ERRNO_EINVAL", "ERRNO_ENODATA", "ERRNO_ENOENT", "ERRNO_ENOTSUP",
    "FirmwareTooOld", "LOAD_ERR_REASON", "MIN_FIRMWARE",
    "MIN_FIRMWARE_ASSET", "NODE_ID_ANONYMOUS", "NODE_ID_MAX", "NxsClient",
    "PULL_ERR_REASON", "PUSH_ECHO_POLL_S", "PUSH_ECHO_TIMEOUT_S",
    "PUSH_INTERVAL_S", "RESET_SETTLE_TIMEOUT_S", "ROTATION_NAMES",
    "SCALAR_TOPIC_SPAN", "SELECTOR_INACTIVE", "SESSION_LIVE_REASON",
    "STALE_PEEKS", "STORE_CMD_TIMEOUT_S", "STORE_ERR_REASON", "SUBJECT_BUCKETS",
    "SUBJECT_ID_MAX", "SYNC_LOST_PUSHES",
    "Sample", "SupportsBitTiming", "SupportsCalibration",
    "SupportsCameraRun", "SupportsCanTermination", "SupportsCommissioning",
    "SupportsEgressDecimation", "SupportsFaultCounters", "SupportsIdentify",
    "SupportsRecovery", "SupportsSampleFifo", "SupportsSocketPeek",
    "SupportsTimeSync", "TimeSyncEstimator", "XFER_ERR_REASON",
    "active_driver_tag", "await_driver_unloaded", "await_driver_up", "await_reachable",
    "contract_mismatch", "err_reason",
    "estimate_and_push", "exc_detail", "firmware_too_old",
    "import_failure_detail", "op_error_name", "parse_fw_identity",
    "peek_socket", "push_and_verify", "running_socket", "read_firmware_version", "read_identity",
    "require_firmware", "rotation_code", "rotation_name",
    "runner_state_name", "store_sockets", "update_verdict", "validate_can_bitrate",
    "validate_can_term", "validate_commission", "validate_sample_fifo_depth",
]


# RESET is published, not applied inline: the runner clears the VM and the
# staged image on its next dispatch, within two 100 ms heartbeats.
RESET_SETTLE_TIMEOUT_S = 2.0

#: The advice behind a serial link that vanished under the tool.
LINK_DROP_ADVICE = ("A J-Link VCOM can wedge on open or drop under load; prefer a "
                    "dedicated USB-UART adapter (CP210x / FT232) for the host link.")


def await_driver_unloaded(driver_gone, timeout_s=RESET_SETTLE_TIMEOUT_S,
                          poll_s=0.02):
    """Block until `driver_gone` reports the device holds no personality image,
    which is what `store save` would persist; it returns True once the image
    is gone, False while present, None when the device did not answer (never
    counted as gone). Raises TimeoutError after `timeout_s`."""
    deadline = time.monotonic() + timeout_s
    last_err = None
    while time.monotonic() < deadline:
        try:
            if driver_gone() is True:
                return
        except OSError as e:
            last_err = e            # NACK while the runner switches state
        time.sleep(poll_s)
    raise TimeoutError("device did not report the personality unloaded within "
                       f"{timeout_s:g}s" + (f" (last bus error: {last_err})" if last_err else ""))

# Wire sentinel for an inactive selector, shared by the SDK and its transports.
SELECTOR_INACTIVE = 0xFF

# Subject token -> SubjectBucket value for DECIMATION_SELECT; the same tokens
# name the Cyphal decimation.<subject> registers. NONE (0) is not addressable.
SUBJECT_BUCKETS = {
    name.lower(): value
    for value, name in FieldSemantics.SubjectBucket._NAMES.items()
    if name != 'NONE'
}

# DFU `begin` erases the staging slot before answering, 2.69 s at worst: 110
# pages at the STM32G491's 24.47 ms page erase (data sheet, Table 46). The
# begin's bound from its write, libnxs's `DFU_BEGIN_TIMEOUT_MS`.
DFU_ERASE_TIMEOUT_S = 8.192

# The wait libnxs gives a store command on either transport, a save, a delete,
# a store clear, a persist (the commissioning commit) and a calibration save
# (`PodBase::STORE_CMD_TIMEOUT_MS`): the pod answers once its flash write ends.
STORE_CMD_TIMEOUT_S = 32.768

#: The peek refusals that name the image a socket holds, by the pod's errno,
#: as what a pod holds there: the socket is taken, and a reinstall replaces it.
STALE_PEEKS = {ERRNO_ENOTSUP: "of another format version", ERRNO_EBADF: "that does not parse"}

# Retry budget for the epoch-bracketed calibration record read; each attempt
# is a full multi-register pass.
CAL_READ_ATTEMPTS = 5

CAL_REFRESH_S = 2.0
"""Streaming-side probe cadence of the calibration epoch and the `orientation` row, so a running stream
reloads its decode record when either moves underneath it."""

POD_SILENCE_S = 2.0
"""How long an NXS Pod sends no sample before its stream takes it for one that may be another."""

COUNT_SPAN = 1 << 16
"""The numbers a sample's count runs through before it begins again at 0."""

COUNT_LOST_MAX = 1024
"""The most samples lost across that wrap. A count that went back by more than their step began anew."""


def peek_socket(transport, socket: int):
    """`read_socket` that tolerates a held session: `(info, False)`, or
    `(None, True)` when the device refused the peek with EBUSY. Any other
    refusal propagates; only the I2C transport refuses this way."""
    try:
        return transport.read_socket(socket), False
    except DeviceRefused as e:
        if e.code != ERRNO_EBUSY:
            raise
        return None, True


def __getattr__(name: str):
    """A 1.2.0 name that left (`release_1_2_0.LEFT`): its successor, else its retired line."""
    return globals()[release_1_2_0.answer(f"nxs.client.{name}", f"module {__name__!r} has no attribute {name!r}")]


def store_sockets(client) -> Tuple[Dict[int, Any], List[int]]:
    """The store's sockets that hold an image or a file and what each holds,
    by socket, and the sockets whose image the device refuses to describe
    (`STALE_PEEKS`). The listing asks for the 32 socket numbers in turn and
    stops once it has seen the held count an answer serves (`GetDriverInfo`'s
    `sockets_held`). DeviceRefused for any other refusal of a peek."""
    infos: Dict[int, Any] = {}
    stale: List[int] = []
    held: Optional[int] = None
    for socket in range(NxsMap.STORE_TABLE_SOCKETS):
        if held is not None and len(infos) + len(stale) >= held:
            break
        try:
            info = client.read_socket(socket)
        except DeviceRefused as exc:
            if exc.code not in STALE_PEEKS:
                raise
            stale.append(socket)
            continue
        if info is not None:
            infos[socket] = info
            held = getattr(info, "held", None)
    return infos, stale


def running_socket(client) -> Optional[int]:
    """The store socket whose sampling image the main VM runs, as the
    directory marks it: an NXS Pod's CLICK socket, an NXS Module's IMAGE
    socket; None for a transient image, none, or a transport that peeks no
    socket."""
    if not isinstance(client, SupportsSocketPeek):
        return None
    infos, _stale = store_sockets(client)
    return next((socket for socket, info in infos.items()
                 if info.state == NxsMap.SocketState.RUNNING and info.model == "loop"), None)


def save_removing_first(client, socket: int, say: Callable[[str], None]) -> None:
    """Save the loaded image after a save over the image `socket` holds was
    refused with ENOSPC.

    The store writes a replacement beside the image it replaces and has no
    room for both: the old image goes first, then the save lands in the
    socket it empties. A power cut between the two leaves the image
    unstored. The C++ twin is `PodBlock`'s store step
    (`src/personality/client/PodBlock.cpp`). The one line it says goes through `say`.
    DeviceRefused for a refusal of the delete or the second save."""
    say(f"no room beside the image it replaces, emptying socket {socket} first")
    client.delete(socket)
    client.save()


def socket_ended_up(client, socket: int) -> Optional[bool]:
    """Whether the schedule `socket` holds last ended 0, as the module serves
    the socket's state (RUNNING); None where it serves no state."""
    facts = client.read_socket(socket)
    if facts is None or facts.state is None:
        return None
    return facts.state == NxsMap.SocketState.RUNNING


#: One sample as a transport reads it: (count, raw_bytes, timestamp_us, host_ns, hold_ns).
RawSample = Tuple[int, bytes, Optional[int], Optional[int], Optional[int]]


@dataclass
class Sample:
    """One decoded sample. `values` maps field name to physical value, and is
    empty when the personality exposes no descriptors or declares a type this tool
    cannot decode; `raw` always holds the bytes. `host_ns` is its arrival on the
    host's `CLOCK_MONOTONIC` and `hold_ns` how long the stream held it past that,
    both None where the transport keeps no arrival."""
    count: int
    raw: bytes
    values: Dict[str, object] = field(default_factory=dict)
    timestamp_us: Optional[int] = None
    host_ns: Optional[int] = None
    hold_ns: Optional[int] = None

    def __getitem__(self, name: str):
        return self.values[name]

    def get(self, name: str, default=None):
        return self.values.get(name, default)


def runner_state_name(code: int) -> str:
    """The runner state's name, or the bare code for one this SDK does not know."""
    return RunnerStates.RunnerState._NAMES.get(code, str(code))


class _Applied:
    """The calibration a running stream decodes its samples with: the record, the `orientation` code it composes
    and the running sensor's tag.

    A read answers with a value, with the word that there is none, or it raises. Only the first two change what
    the stream holds, since a vector in the sensor's own axes looks as good as a turned one. The epoch and the row
    are both read, since a commit of the row moves no epoch. An epoch counts from the pod's boot, so another pod's
    reads the same number. The calibration is therefore read whole again (`doubt`) at each sign that the pod may
    have changed: its count began anew, it was silent, a read failed. New descriptors are another personality's,
    whose sensor may be another one, so what is held ends with the old ones (`forget`)."""

    def __init__(self, client: "NxsClient", fields: List[dict]):
        self._client = client
        self._held: Optional[Tuple[Optional[CalibrationRecord], int]] = None
        self._refusal: Optional[Exception] = None
        self._epoch: Optional[int] = None
        self._count = 0
        self.doubt()
        if is_calibrated(fields):
            self._look()
        self._heard = time.monotonic()

    def doubt(self) -> None:
        """Have the next look read the calibration whole, and hold what there is until it did."""
        self._doubted, self._due = True, 0.0

    def forget(self) -> None:
        """Hold nothing, and have the next look read the calibration of the personality that runs now."""
        self._held = None
        self.doubt()

    def terms(self, count: int, fields: List[dict]) -> Tuple[Optional[CalibrationRecord], int]:
        """The record and the sensor's tag for the sample `count` of `fields`, as `parse_sample` takes them. Fields
        that no calibration touches, as a pressure or a position, have none read. Where nothing is held it reads
        once more, since one lost answer costs no stream, then raises the refusal."""
        if not is_calibrated(fields):
            return None, 0
        self._follow(count)
        if self._held is None:
            self._look()
        if self._held is None:
            raise self._refusal

        return self._held

    def _follow(self, count: int) -> None:
        """Bring the calibration up to the sample `count`, before that sample's decode."""
        now = time.monotonic()
        anew = count < self._count and (count - self._count) % COUNT_SPAN > COUNT_LOST_MAX
        if anew or now - self._heard > POD_SILENCE_S:
            self.doubt()
        if now >= self._due:
            self._look()
        # A look that waited for a lost answer is no silence of the pod.
        self._count, self._heard = count, time.monotonic()

    def _look(self) -> None:
        """Read the calibration whole where its epoch moved or it is in doubt, and else the row alone."""
        try:
            epoch = None if self._doubted else self._client.read_cal_epoch()
            stands = not self._doubted and epoch == self._epoch
            held = self._client._turned(self._held) if stands else None
            self._held = self._client._stream_calibration() if held is None else held
            self._epoch, self._doubted = epoch, False
        except Exception as refusal:
            self._doubted, self._refusal = True, refusal
            if self._held is None and not self._client._CALIBRATION_SERVED:
                self._held = None, 0
        self._due = time.monotonic() + CAL_REFRESH_S

    @property
    def orientation(self) -> Optional[int]:
        """The code the vectors are turned by, None with no record."""
        return self._held[0].orientation if self._held and self._held[0] else None


class NxsClient(Release120Methods, ABC):
    """The transport-independent NXS control + streaming contract."""

    #: Whether each device of the client serves a calibration, so a stream that cannot read it hands out no sample.
    #: A client written against this interface may serve none, and its stream then goes on uncorrected.
    _CALIBRATION_SERVED = False

    def __init__(self):
        self._streaming = False
        self._spinning = False
        self._sample_handlers: List[Callable[[Sample], None]] = []
        self._poll_fields: Optional[List[dict]] = None
        self._poll_token: int = 0
        self._time_sync = TimeSyncEstimator()
        self._applied: Optional[_Applied] = None

    # ── Context management ────────────────────────────────
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        """Release transport resources. Override where needed; a no-op
        default suits poll/in-memory transports."""

    def link_dropped(self) -> bool:
        """True if a background thread saw a mid-session physical link loss (a
        USB unplug or a wedged serial device). Default False."""
        return False

    def probe_failure_detail(self) -> Optional[str]:
        """Why the last `probe()` found nothing, when the transport knows; None
        when it has nothing to add."""
        return None

    # ── Time sync ─────────────────────────────────────────
    def get_time_sync(self) -> TimeSyncEstimator:
        """The transport's device-to-host clock estimator. I2C feeds it from
        every sample-record poll; Cyphal transports via `time_sync_ping()`."""
        return self._time_sync

    def adopt_time_sync(self, sync: TimeSyncEstimator):
        """Continue an existing estimator on this client, keeping its
        observation history across a transport reopen."""
        self._time_sync = sync

    def read_device_time_us(self) -> Optional[int]:
        """The device's current µs clock, or None where the transport
        serves no time surface (transports with one override)."""
        return None

    def time_exchange(self) -> Optional[Exchange]:
        """The device's clock read between two host stamps, None where no read answers."""
        return bracketed(self.read_device_time_us)

    def time_sync_ping(self) -> bool:
        """One two-way sync exchange (`TimeSyncEstimator.exchange`). False when the
        transport has no time surface."""
        return self._time_sync.exchange(self.time_exchange)

    def disconnect_message(self) -> str:
        """Human-readable reason for a dropped link; only meaningful when
        `link_dropped()` is True."""
        return "link dropped mid-session"

    # ── Liveness ──────────────────────────────────────────
    @abstractmethod
    def probe(self) -> bool:
        """True if the device answers on this transport."""

    def release(self) -> Optional[int]:
        """The `RELEASE` the device serves, MAJOR, MINOR and PATCH from the
        low byte, 1.0.0 for a pod of the first interface, or None where the
        transport has no equivalent. Default None; I2C overrides."""
        return None

    def read_serial(self) -> Optional[bytes]:
        """The board's 12-byte chip UID96, or None where the transport
        has no equivalent. Default None; I2C and Cyphal override."""
        return None

    def read_fw_version(self) -> Optional[str]:
        """The running firmware version ("MAJOR.MINOR") where the transport
        serves it, else None."""
        return None

    def read_fw_confirmed(self) -> Optional[bool]:
        """Whether the running image is confirmed (True) or still in MCUboot's
        TEST state (False); None where the transport serves no such state."""
        return None

    # ── Personality lifecycle ──────────────────────────────────
    @abstractmethod
    def upload_image(self, image: bytes):
        """Stage and load an NXS image into the VM."""

    @abstractmethod
    def vm_run(self):
        """Start the VM (probe → configure → measure)."""

    @abstractmethod
    def vm_stop(self):
        """Halt the VM; the personality stays loaded."""

    @abstractmethod
    def vm_reset(self):
        """Unload the personality entirely."""

    @abstractmethod
    def confirm_fw(self) -> None:
        """Mark the running image good so MCUboot keeps it across the next reset.
        Idempotent; raises DeviceRefused with the errno of a failed trailer write."""

    @abstractmethod
    def push_image(self, bin_path: str, chunk_size: int = 32,
                   progress_cb=None) -> int:
        """Push a signed firmware image (DFU). Returns bytes sent."""

    # ── Parameters ────────────────────────────────────────
    @abstractmethod
    def read_capabilities(self) -> List[dict]:
        """All declared parameter descriptors."""

    @abstractmethod
    def read_decimation(self, subject=None) -> int:
        """The device-wide output decimation factor, or `subject`'s
        per-SI-subject factor when given."""

    @abstractmethod
    def write_decimation(self, value: int, subject=None) -> None:
        """Set the device-wide factor (0 = off, 1 = every sample,
        N = every Nth), or `subject`'s when given."""

    @abstractmethod
    def set_param(self, name: str, value: int):
        """Set a declared parameter by name."""

    def get_param(self, name: str) -> dict:
        """One parameter descriptor by name (searches capabilities)."""
        for p in self.read_capabilities():
            if p["name"] == name:
                return p
        raise KeyError(name)

    # ── Personality store ──────────────────────────────────────
    @abstractmethod
    def save(self):
        """Keep the loaded image in the store socket the device picks for it."""

    @abstractmethod
    def delete(self, socket: int):
        """Empty store socket `socket`."""

    @abstractmethod
    def clear_store(self):
        """Empty every store socket."""

    # ── Status / metadata ─────────────────────────────────
    @abstractmethod
    def read_personality_name(self) -> str: ...
    @abstractmethod
    def read_sample_size(self) -> int: ...
    @abstractmethod
    def read_sample_count(self) -> int: ...
    @abstractmethod
    def read_status(self) -> int: ...
    @abstractmethod
    def read_vm_state(self) -> int: ...
    @abstractmethod
    def read_error_code(self) -> int: ...
    @abstractmethod
    def read_runner_state(self) -> int: ...
    @abstractmethod
    def read_probe_retries(self) -> int: ...

    # ── Output descriptors ────────────────────────────────
    @abstractmethod
    def read_outputs(self) -> Optional[List[dict]]:
        """The device's output-field descriptor set. [] when the device serves
        none, where callers fall back to a local compile; None when the set is
        transiently unreadable, where callers keep what they know."""

    @abstractmethod
    def _descriptor_token(self) -> int:
        """Opaque generation of the current descriptor set; changes when the
        loaded personality changes. A transport without change detection returns a constant."""

    # ── Streaming primitives (transport-specific) ─────────
    @abstractmethod
    def _arm_stream(self, every_nth: int):
        """Begin sample delivery (push transport: arm egress; I2C: enable poll)."""

    @abstractmethod
    def _disarm_stream(self):
        """Stop sample delivery."""

    @abstractmethod
    def _next_raw(self, timeout: float) -> Optional[RawSample]:
        """Next (count, raw_bytes, timestamp_us, host_ns, hold_ns), or None on
        timeout. The last three are None where the transport has none."""

    # ── Streaming procedures (shared) ─────────────────────
    @property
    def lost_samples(self) -> Optional[int]:
        """Samples the device produced for this stream and the transport never
        delivered; None where the transport cannot tell."""
        return None

    def set_output_rate(self, hz):
        """Set a target output rate in Hz (positive, uncapped). The default
        validates then no-ops; the I2C poll transport overrides it to set its cadence."""
        if hz is None or hz <= 0:
            raise ValueError("output rate (Hz) must be positive")

    def start_stream(self, every_nth: int = 1):
        """Begin streaming with the given decimation. Idempotent: a no-op if
        already streaming (change the rate with stop_stream() then start_stream())."""
        if self._streaming:
            return
        self._arm_stream(every_nth)
        self._streaming = True

    def stop_stream(self):
        """Stop streaming. Idempotent: a no-op if not streaming."""
        if not self._streaming:
            return
        self._streaming = False
        self._disarm_stream()

    def iter_samples(self, timeout: float = 1.0,
                     calibrated: bool = True,
                     max_silence_s: Optional[float] = None) -> Iterator[Sample]:
        """Yield decoded `Sample`s until streaming is stopped. ``max_silence_s``
        returns after that long without a sample, and ``calibrated`` composes
        the served calibration record into the values. A stream of vectors or angles
        whose calibration does not read raises instead of handing out a sample."""
        if not self._streaming:
            self.start_stream()
        try:
            token, fields = self._load_fields()
            applied = _Applied(self, fields) if calibrated else None
            self._applied = applied or self._applied
            prev_seq, due = 0, time.monotonic() + CAL_REFRESH_S
            for item in self._raw_samples(timeout, max_silence_s):
                # Descriptors change only on a VM restart, which resets seq, so
                # the RPC-backed token is re-checked on that backward jump, and
                # on the slow clock for a new count that is past the old one.
                count = item[0]
                if token == -1 or count < prev_seq:
                    token, fields = self._refreshed(token, fields, applied)
                elif time.monotonic() >= due:
                    token, fields = self._looked(token, fields, applied)
                    due = time.monotonic() + CAL_REFRESH_S
                prev_seq = count
                yield self._decode(item, fields, applied)
        finally:
            # Best-effort like spin()/host teardown: a disarm that raises
            # on a dead link must not supersede the loop's own exception.
            try:
                self.stop_stream()
            except Exception:
                pass

    def _raw_samples(self, timeout: float, max_silence_s: Optional[float]) -> Iterator[RawSample]:
        """Each raw sample until streaming is stopped, or until `max_silence_s` passed without one."""
        last_sample = time.monotonic()
        while self._streaming:
            item = self._next_raw(timeout)
            if item is not None:
                last_sample = time.monotonic()
                yield item
            elif max_silence_s is not None and time.monotonic() - last_sample >= max_silence_s:
                return

    def poll_sample(self, timeout: float = 0.0) -> Optional[Sample]:
        """Single-sample read for multiplexing several clients in one loop: a
        decoded `Sample`, or None if none arrived within `timeout`. Arms the
        stream on first call and tracks the personality like `iter_samples`."""
        if not self._streaming:
            self.start_stream()
        if self._poll_fields is None:
            self._poll_token, self._poll_fields = self._load_fields()
            self._applied = _Applied(self, self._poll_fields)
        item = self._next_raw(timeout)
        if item is None:
            return None
        self._poll_token, self._poll_fields = self._refreshed(self._poll_token, self._poll_fields, self._applied)
        return self._decode(item, self._poll_fields, self._applied)

    @property
    def stream_orientation(self) -> Optional[int]:
        """The mount rotation the running stream turns its vectors by, a `Rotation` code, or None where no
        stream has read one."""
        return self._applied.orientation if self._applied else None

    def on_sample(self, handler: Callable[[Sample], None]):
        """Register a handler invoked per sample by `spin()`."""
        self._sample_handlers.append(handler)

    def spin(self, timeout: float = 1.0):
        """Block, dispatching each sample to `on_sample` handlers, until
        `stop_spin()` or KeyboardInterrupt."""
        self._spinning = True
        try:
            while self._spinning:
                sample = self.poll_sample(timeout)
                if sample is None:
                    continue
                for handler in self._sample_handlers:
                    handler(sample)
        except KeyboardInterrupt:
            pass
        finally:
            self._spinning = False
            # Disarm so a push transport stops emitting and its RX queue
            # stops growing once spin() returns; best-effort on teardown.
            try:
                self.stop_stream()
            except Exception:
                pass

    def stop_spin(self):
        """Ask a running `spin()` to return."""
        self._spinning = False

    # ── Decode helpers ────────────────────────────────────
    def _load_fields(self) -> Tuple[int, List[dict]]:
        token = self._descriptor_token()
        fields = self._fields_for(token)
        if fields is None:
            # Transiently unreadable at arm: start raw-only under a token
            # no real epoch can match, so the first sample refetches.
            return -1, []
        return token, fields

    def _refreshed_fields(self, token: int,
                          fields: List[dict]) -> Tuple[int, List[dict]]:
        """Descriptor refresh across a personality change, committing the new
        (token, fields) pair only when a complete set was read. An unresolved
        swap keeps the old token and collapses the fields to raw-only."""
        new_token = self._descriptor_token()
        if new_token == token:
            return token, fields
        new_fields = self._fields_for(new_token)
        if new_fields is None:
            return token, []
        return new_token, new_fields

    def _refreshed(self, token: int, fields: List[dict], applied: Optional[_Applied]) -> Tuple[int, List[dict]]:
        """The descriptors as `_refreshed_fields` reads them. New ones end the calibration of the old ones."""
        refreshed = self._refreshed_fields(token, fields)
        if applied and refreshed[0] != token:
            applied.forget()

        return refreshed

    def _looked(self, token: int, fields: List[dict], applied: Optional[_Applied]) -> Tuple[int, List[dict]]:
        """The descriptors at the slow clock of a running stream. No answer keeps them, and 0 is none: it stands for a
        personality still loading, and over CAN and USB for an answer that was lost."""
        try:
            if self._descriptor_token() in (0, token):
                return token, fields
        except Exception:
            return token, fields

        return self._refreshed(token, fields, applied)

    def _fields_for(self, _token: int) -> Optional[List[dict]]:
        fields = self.read_outputs()
        if fields is None:
            return None
        # An undecodable set (a field type newer than this tool) yields
        # raw-only samples rather than crashing the stream.
        return fields if is_decodable(fields) else []

    def _decode(self, item: RawSample, fields: List[dict], applied: Optional[_Applied]) -> Sample:
        count, raw, timestamp_us, host_ns, hold_ns = item
        values = parse_sample(raw, fields, *(applied.terms(count, fields) if applied else ())) if fields else {}
        return Sample(count=count, raw=raw, values=values,
                      timestamp_us=timestamp_us, host_ns=host_ns, hold_ns=hold_ns)

    def _stream_calibration(self) -> Tuple[Optional[CalibrationRecord], int]:
        """What a stream decodes the running personality's samples with: the served record and the running sensor's
        tag, or (None, 0) for a client that serves no record. It raises where a read failed."""
        reader = getattr(self, "read_calibration", None)
        if reader is None:
            return None, 0
        record = reader()

        return record, active_driver_tag(self, record)

    def _turned(self, held: Tuple[Optional[CalibrationRecord], int]
                ) -> Optional[Tuple[Optional[CalibrationRecord], int]]:
        """What a stream holds, `held`, by the code the running personality's `orientation` row holds now, None where
        only a whole read tells: `held` itself for a client that reads no such row beside its record."""
        return held
