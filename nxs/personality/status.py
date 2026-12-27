"""The pod rows of a bare `nxs describe`, read on demand: `up`, `degraded`
(another declared link is silent), or `down`; the drift kinds (`personality`,
`shape`, `config`, `rows`, `fw`), `-` for none, `?` when unknown; the sync,
serial and calibration verdicts; the personality and its outputs; and the
firmware a pod converges to, which `nxs compose` flashes and the drift column
judges."""
import os
import sys
from dataclasses import dataclass, field
from typing import List, Mapping, Optional, Tuple

from nxs._generated_constants import NxsMap, RunnerStates
from nxs.personality.client import exc_detail
from nxs.personality.description_pod import whole_name
from nxs.personality.drift import CLICK_SOCKET, HEAD_SOCKET, detect_pod_drift, held_sockets, socket_names
from nxs.suite.schema import SuiteConfig, PodSpec
from nxs.personality.state import SuiteState
from nxs._generated_constants import VmStates
from nxs.personality import transports

_VM_STATES = {v: n.lower() for v, n in VmStates.VmState._NAMES.items()}


@dataclass
class PodStatus:
    name: str
    link: str
    up: bool = False
    degraded: bool = False
    personality: str = ""
    vm_state: str = ""
    fw_version: str = ""
    serial_ok: str = ""
    drift: str = ""
    sync: str = ""
    cal: str = ""
    samples: Optional[int] = None
    serial: str = ""
    outputs: List[str] = field(default_factory=list)
    #: The release of the earlier host interface the pod serves, None for one this tool reads: no read
    #: past an earlier interface's version means anything.
    earlier_interface: Optional[int] = None
    #: The cam personalities the pod's store holds, by their store directory names.
    cameras: List[str] = field(default_factory=list)
    #: The click personalities the pod's store holds, by their store directory names.
    clicks: List[str] = field(default_factory=list)
    #: Not read: nxsd's time push holds the route `link` names.
    held: bool = False


def collect_status(cfg: SuiteConfig, state: SuiteState,
                   opener=None, personalities_dir: "str | None" = None,
                   pods: Optional[List[PodSpec]] = None) -> List[PodStatus]:
    """One row per declared pod, or per pod of `pods`, read now. The
    opener defaults to the one `nxs.personality.transports` holds at the call."""
    opener = opener or transports.open_client
    rows = []
    for pod in cfg.pods if pods is None else pods:
        row = PodStatus(name=pod.name, link=pod.links[0].describe())
        transport = _answering(pod, row, opener)
        row.up = transport is not None
        row.degraded = row.degraded and row.up
        row.earlier_interface = _try(lambda: earlier_interface(transport), None) if row.up else None
        if row.up and row.earlier_interface is None:
            _read_row(row, pod, state, transport, personalities_dir)
        close_client(transport)
        rows.append(row)
    return rows


def _answering(pod: PodSpec, row: PodStatus, opener):
    """The transport of the pod's first declared link that answers, its
    route into `row`. Every link is probed: another one staying silent
    marks the row degraded. None where no link answers."""
    transport = None
    for link in pod.links:
        candidate, answered = _probe(link, opener)
        if answered and transport is None:
            transport = candidate
            row.link = link.describe()
            continue
        if not answered:
            row.degraded = True
        close_client(candidate)
    return transport


def _probe(link, opener):
    """(the client, whether it answers) for one declared link. A permission
    error, a busy port or a missing dependency would read as an unplugged
    board, so each prints why on stderr."""
    candidate = None
    try:
        candidate = opener(link.transport, **link.client_kwargs())
        answered = candidate.probe()
        # probe() answers False for a refused bus as well as for
        # absent hardware; the transport kept which it was.
        if not answered and (reason := candidate.probe_failure_detail()):
            print(f"status: {link.describe()}: {reason}", file=sys.stderr)
    except Exception as e:
        answered = False
        print(f"status: {link.describe()}: {exc_detail(e)}", file=sys.stderr)
    return candidate, answered


def _read_row(row: PodStatus, pod: PodSpec, state: SuiteState, transport,
              personalities_dir) -> None:
    """The reads of a pod that answers, into `row`. Each field is read
    independently: one failing read leaves that column blank without
    blanking the others."""
    row.personality = _try(lambda: running_personality(transport), "") or "-"
    row.vm_state = _vm_verdict(transport)
    row.fw_version = _try(transport.read_fw_version, "") or "-"
    row.sync = _sync_verdict(transport)
    row.serial = _try(lambda: (transport.read_serial() or b"").hex(), "")
    row.serial_ok = _try(lambda: _serial_verdict(pod, transport), "-")
    row.drift = _try(lambda: _drift_verdict(pod, state, transport,
                                            personalities_dir), "?")
    row.cal = _try(lambda: _calib_verdict(transport), "-")
    row.samples = _try(transport.read_sample_count, None)
    row.outputs = _try(lambda: [o["name"] for o in transport.read_outputs() or []], [])
    row.cameras = _try(lambda: socket_names(transport, held_sockets(transport, HEAD_SOCKET)), [])
    row.clicks = _try(lambda: socket_names(transport, held_sockets(transport, CLICK_SOCKET)), [])


def close_client(transport) -> None:
    """Close a pod's client, if one opened; a close that fails changes no
    row and no report."""
    if transport is None:
        return
    try:
        transport.close()
    except Exception:
        pass


#: What a pod runs where its runner holds an image no socket holds and no host named.
RAM_IMAGE = "an image loaded into RAM"


def running_personality(transport) -> str:
    """The personality a pod's runner holds, by what the pod serves: the
    name it reports, else `RAM_IMAGE` where the runner holds one no store
    socket runs, "" where it holds none."""
    from nxs.personality.client import running_socket

    name = whole_name(transport)
    if name:
        return name
    runner = _try(lambda: transport.read_runner_state(), RunnerStates.RunnerState.NO_DRIVER)
    if runner == RunnerStates.RunnerState.NO_DRIVER:
        return ""
    return "" if _try(lambda: running_socket(transport), None) is not None else RAM_IMAGE


def earlier_interface(transport) -> Optional[int]:
    """The release of the earlier host interface the pod serves, which `nxs
    compose` upgrades and no other read of this tool decodes; None for any
    other pod."""
    from nxs.version import is_earlier_interface

    reader = getattr(transport, "release", None)
    if reader is None:
        return None
    release = reader()
    return release if release is not None and is_earlier_interface(release) else None


def _try(fn, default):
    """Run a best-effort metadata read; a raised read yields `default`
    rather than aborting the rest of the row."""
    try:
        return fn()
    except Exception:
        return default


def _serial_verdict(pod, transport) -> str:
    """`MISMATCH` where the declaration pins another serial than the pod
    reports, `-` where the pod serves none, else `ok`: the serial of a pod
    without a pin is information, never a finding."""
    raw = transport.read_serial()
    if raw is None:
        return "-"
    return "MISMATCH" if pod.serial and raw.hex() != pod.serial else "ok"


def _vm_verdict(transport) -> str:
    """The VM column: the VM's own state, except where the runner tells more:
    `no-probe` for a runner parked in PROBE_FAILED, whose VM the pod idles,
    `no-click` there where the probe heard nothing in the socket
    (`pod_probe.probe_verdict`), and `probing` while a running VM is still
    trying or while PROBE_FAILED stands beside a passed verdict, which has
    not settled (`pod_probe.settling`)."""
    from nxs.personality.pod_probe import probe_verdict, settling

    # Wrapped so the attribute lookup happens inside the guard too: a
    # transport with no runner surface keeps the plain VM verdict.
    runner = _try(lambda: transport.read_runner_state(), None)
    if runner == RunnerStates.RunnerState.PROBE_FAILED:
        verdict = probe_verdict(transport)
        if settling(runner, verdict):
            return "probing"
        return "no-click" if verdict == NxsMap.ProbeVerdict.SILENT else "no-probe"
    label = _VM_STATES.get(_try(transport.read_vm_state, -1), "?")
    if label == "running" and runner == RunnerStates.RunnerState.PROBING:
        return "probing"

    return label


def _calib_verdict(transport) -> str:
    """Solved-calibration verdict from the device's record: `ok` (every solved
    bucket bound to the running sensor), `unguarded` (solved, no identity),
    `STALE` (a bucket solved for another sensor), `-` (nothing solved, or a sensor whose name does not read)."""
    from nxs._generated_constants import Calibration as CalConstants
    from nxs.personality.client import SupportsCalibration, active_driver_tag
    from nxs.personality.served_name import TypeUnread
    if not isinstance(transport, SupportsCalibration):
        return "-"
    record = transport.read_calibration()
    # Costs nothing on an untagged record: `active_driver_tag` short-circuits
    # rather than peeking the device for a comparison that cannot matter.
    try:
        guards = _solved_guards(record, active_driver_tag(transport, record))
    except TypeUnread:
        return "-"
    if CalConstants.BucketGuard.STALE in guards:
        return _stale(transport)
    if not guards:
        return "-"

    return "unguarded" if CalConstants.BucketGuard.UNGUARDED in guards else "ok"


def _solved_guards(record, active_tag: int) -> set:
    """The guard of each bucket of `record` that was solved: one bound to a sensor, or one that changes a value."""
    from nxs._generated_constants import Calibration as CalConstants
    from nxs.personality.click_facts import IDENTITY_M

    buckets = [(record.bucket_guard(v, active_tag), tuple(record.m[v]) != IDENTITY_M or any(record.b[v]))
               for v in range(3)]
    buckets.append((record.bucket_guard(len(record.personality_tags), active_tag), bool(record.encoder_zero)))

    return {guard for guard, touched in buckets if touched or guard != CalConstants.BucketGuard.UNGUARDED}


def _stale(transport) -> str:
    """The verdict on a bucket no name of the running sensor stamped: `STALE`, `-` where its whole name does not
    read here, since the bucket may be its own."""
    from nxs.personality.served_name import served

    return "STALE" if served(transport).is_spelt() else "-"


class DriftVerdict(str):
    """The drift column: the drift kinds joined by `+`, `-` for none. It
    carries whether the store holds the declared panel over a Click nothing
    answers (`PodDrift.click_absent`), which no kind names."""

    _click_absent: bool

    def __new__(cls, kinds: str, click_absent: bool) -> "DriftVerdict":
        self = super().__new__(cls, kinds)
        self._click_absent = click_absent
        return self

    @property
    def click_absent(self) -> bool:
        return self._click_absent


def click_absent(row: PodStatus) -> bool:
    """Whether the row's drift verdict reads the declared panel over a Click
    nothing answers; false for a row drift did not read."""
    return isinstance(row.drift, DriftVerdict) and row.drift.click_absent


def firmware_target(pod, firmware_dir: Optional[str] = None,
                    builds: Optional[Mapping[str, str]] = None
                    ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """The firmware `pod` converges to: the pin (its own, else the assets'
    release), the image's path in `firmware_dir`, and the build identity
    the image carries; all None when nothing pins it, and for an NXS Module,
    whose firmware this nxs leaves as it runs. Under a generation's
    `builds` by pod, a pod's recorded build is its image, `<build>.bin`,
    and a pod it records none of takes no assets' release. Raises
    FileNotFoundError, naming the store, when no image matches the pin."""
    from nxs.personality.declared_firmware import FIRMWARE_DIR

    if pod.nxs_module:
        return None, None, None
    store = firmware_dir or FIRMWARE_DIR
    if builds is not None and builds.get(pod.name):
        return _recorded_target(pod, store, builds[pod.name])

    return _pinned_target(pod, store, builds)


def _recorded_target(pod, store: str, build: str) -> Tuple[str, str, Optional[str]]:
    """The firmware target of a pod whose generation records its build: the image `<build>.bin` in `store`,
    its pin the pod's own, else the image's version."""
    from nxs.personality.declared_firmware import image_identity, read_image_version

    path = os.path.join(store, f"{build}.bin")

    return pod.firmware or "%d.%d.%d" % read_image_version(path), path, image_identity(path)


def _pinned_target(pod, store: str, builds: Optional[Mapping[str, str]]
                   ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """The firmware target of a pod's pin, its own, else the assets' release where no generation's `builds`
    are given: the image in `store` of that pin and of this tool's build for the assets' release; all None
    for no pin."""
    from nxs.discovery import tool_build_identity
    from nxs.personality.declared_firmware import find_image, image_identity

    pin = pod.firmware or (None if builds is not None else assets_pin(store))
    if not pin:
        return None, None, None
    path = find_image(store, pin, None if pod.firmware else tool_build_identity())

    return pin, path, image_identity(path)


def assets_pin(firmware_dir: str) -> Optional[str]:
    """The firmware pin a pod without one takes: the tool's own release,
    when the installed assets hold that image; None otherwise, and the
    pod's firmware is left as it runs."""
    from nxs.discovery import tool_base_version
    from nxs.personality.declared_firmware import find_image

    base = tool_base_version()
    if base is None:
        return None
    try:
        find_image(firmware_dir, base)
    except (FileNotFoundError, OSError, ValueError):
        return None
    return base


def _drift_verdict(pod, state: SuiteState, transport, personalities_dir) -> str:
    """The drift column (`DriftVerdict`), `?` where drift does not read."""
    from nxs.discovery import compiled_click
    from nxs.personality.converge import panel_hash

    try:
        # The firmware the switch would flash to, judged as the switch judges it: a
        # pod runs the pinned image when it reports the build the image carries.
        try:
            pin, _path, image = firmware_target(pod)
        except (FileNotFoundError, OSError, ValueError):
            pin, image = None, None
        panel = [(spec, compiled_click(spec.personality, spec.config, personalities_dir))
                 for spec in pod.sensors]
        drift = detect_pod_drift(pod, panel, transport, state,
                                  panel_hash(panel), pin, image)
    except Exception:
        return "?"
    return DriftVerdict("+".join(drift.kinds()) if drift.any() else "-", drift.click_absent)



def _sync_verdict(transport) -> str:
    """`±<bound>µs` while the pod holds a fresh discipline, `-` otherwise."""
    from nxs.personality.client import SupportsTimeSync

    if not isinstance(transport, SupportsTimeSync):
        return "-"
    try:
        (_offset, bound_us, _rate, _window, _source,
         valid) = transport.read_time_sync()
    except Exception:
        return "-"
    return f"±{bound_us}µs" if valid else "-"
