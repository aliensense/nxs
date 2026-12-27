"""Drift detection: compare a pod's live state against its declaration entry.
`apply` consumes the result to repair (declaration wins), `freeze` to adopt
(device wins), `describe` to display."""
import hashlib
import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from nxs._generated_constants import NxsMap, RunnerStates
from nxs.personality.declared_firmware import runs_build
from nxs.suite.schema import PodSpec
from nxs.version import device_proves_patch, device_runs, parse_version
from nxs.personality.served_name import running_entry
from nxs.personality.state import SuiteState
from nxs.suite.views import declared_values, live_values, rows_drift


@dataclass
class PodDrift:
    personality: bool = False
    shape: bool = False
    params: Dict[str, Tuple[object, object]] = field(default_factory=dict)
    #: The index each of the pod's parameters was read at, by name.
    indices: Dict[str, int] = field(default_factory=dict)
    #: The pod's own rows whose served value differs from the declared one,
    #: by name: (declared, live).
    rows: Dict[str, Tuple[object, object]] = field(default_factory=dict)
    fw: bool = False
    #: The declared panel stored and active over a Click nothing answers:
    #: no personality drift, and compose names the Click's absence. Its
    #: parameters are compared as any stored panel's are.
    click_absent: bool = False

    def deploys(self) -> bool:
        """Whether a compose puts the declared panel into the store again, over the image it holds."""
        return self.personality or self.shape

    def any(self) -> bool:
        return self.personality or self.shape or bool(self.params) or bool(self.rows) or self.fw

    def kinds(self) -> List[str]:
        """Render labels, most invasive first."""
        kinds = []
        if self.personality:
            kinds.append("personality")
        if self.shape:
            kinds.append("shape")
        if self.params:
            kinds.append("config")
        if self.rows:
            kinds.append("rows")
        if self.fw:
            kinds.append("fw")
        return kinds


def firmware_drift(pod: PodSpec, state: SuiteState, transport,
                   pin: Optional[str] = None, image: Optional[str] = None) -> bool:
    """True when apply would flash. `image` is the build identity the pinned
    image carries: the pod runs that image exactly when it reports the
    identity and neither is a dirty build, as `run firmware` judges a push.
    Without one, true on a provable mismatch or an unknown version without a
    matching state record. `pin` is the version to hold the pod at; the
    pod's own `firmware` when None."""
    pin = pin or pod.firmware
    if not pin:
        return False
    device = transport.read_fw_version()
    if image is not None:
        return not runs_build(device, image)
    want = parse_version(pin)

    # A full build identity proves the whole triple and decides alone; the
    # state record never overrides what the wire proves.
    runs = device_runs(device, want) if device is not None else None
    if runs is not None and device_proves_patch(device):
        return not runs
    # A legacy identity proves major.minor only; a pair mismatch is a
    # contradiction and flashes.
    if runs is False:
        return True
    # major.minor agrees, or the wire serves nothing. The state record refines
    # to the exact pin: a recorded version other than the pin is drift.
    recorded = state.pod(pod.name).get("fw_version")
    if recorded is not None:
        # Compare parsed versions ("X.Y.0" equals "X.Y"). An unparseable
        # record reflashes.
        try:
            return parse_version(recorded) != want
        except ValueError:
            return True
    # No record: a proven major.minor match converges; flash only when the
    # wire cannot prove even major.minor.
    return runs is None


#: A pod's two connectors, each by the store socket its personality takes.
CLICK_SOCKET = "click"
HEAD_SOCKET = "head"
STORE_SOCKETS = {CLICK_SOCKET: NxsMap.StoreSocket.CLICK, HEAD_SOCKET: NxsMap.StoreSocket.CAMERA}


def click_sockets(transport) -> List[int]:
    """The CLICK socket where it holds an image (`held_sockets`)."""
    return held_sockets(transport, CLICK_SOCKET)


def held_sockets(transport, connector: str) -> List[int]:
    """The store socket of a connector's personality, `[socket]` where it
    holds an image, a CAMERA socket for the head and a CLICK socket for the
    Click; an NXS Module has neither. A socket whose image the pod refuses
    to describe holds one; a transport that cannot peek a socket holds none."""
    from nxs.personality.client import ERRNO_EBUSY, DeviceRefused, SupportsSocketPeek

    if not isinstance(transport, SupportsSocketPeek):
        return []
    socket = STORE_SOCKETS[connector]
    try:
        info = transport.read_socket(socket)
    except DeviceRefused as exc:
        if exc.code == ERRNO_EBUSY:
            raise
        return [socket]
    return [socket] if info is not None else []


def socket_names(transport, sockets: List[int]) -> List[str]:
    """The name each socket's store directory entry gives, its first 8
    bytes; empty for a socket that names none or that the pod refuses to
    describe."""
    from nxs.personality.client import DeviceRefused

    names = []
    for socket in sockets:
        try:
            info = transport.read_socket(socket)
        except DeviceRefused:
            info = None
        names.append(str(getattr(info, "name", "") or ""))
    return names


def _settled(transport) -> Tuple[bool, bool]:
    """`(measures, silent)` of the runner of a declared click personality the
    NXS Pod runs, read on the settle bound (`pod_probe.settled_runner`):
    whether it measures there, and whether it waits in PROBE_FAILED on a
    verdict that nothing answered. One whose probe passed before its first
    sample measures inside the bound. No host starts the runner drift reads,
    so LOADING is a stop and takes no wait."""
    from nxs.personality import pod_probe
    from nxs._generated_constants import NxsMap

    state = RunnerStates.RunnerState
    if transport.read_runner_state() == state.LOADING:
        return False, False
    runner, verdict = pod_probe.settled_runner(transport)

    return runner == state.MEASURING, runner == state.PROBE_FAILED and verdict == NxsMap.ProbeVerdict.SILENT


def panel_hash(panel: list) -> str:
    """Digest of the panel as deployed: each sensor's personality, its config
    and the image this tool compiled for it. A tool that compiles the same
    intent into another image redeploys it."""
    payload = [{"personality": spec.personality, "config": spec.config,
                "image": hashlib.sha256(compiled.bytecode).hexdigest()}
               for spec, compiled in panel]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _stored_as_declared(pod: PodSpec, panel: list, transport, state: SuiteState, expected_hash: str) -> bool:
    """Whether the store holds the declared panel: the CLICK socket holds
    its one personality, and the panel digest the last deploy recorded."""
    return len(click_sockets(transport)) == len(panel) and state.pod(pod.name).get("panel_hash") == expected_hash


def _personality_drift(pod: PodSpec, panel: list, transport, state: SuiteState,
                       expected_hash: str) -> Tuple[bool, bool, object]:
    """`(drift, click_absent, compiled)` of the personality of the compiled
    `panel`, `compiled` the one of it the pod runs. The name is read once the
    runner settled: a runner that just started has not reported its socket.
    Drift is a click personality run or stored where the panel is empty, one
    the panel does not name, or one that does not measure on the settle
    bound: one whose probe failed on a
    part that answered waits in PROBE_FAILED, a stopped one in LOADING, and
    the deploy's own verdict names why it does not come up. A Click nothing
    answers over the declared panel, stored and active, is `click_absent`
    and no drift: the pod's runner probes again every second, so a redeploy
    never brings it in. Over any other panel it is drift."""
    if not panel:
        # A socket no click feeds is empty: a click personality running or
        # stored is personality drift.
        return bool(transport.read_personality_name() or click_sockets(transport)), False, None
    measures, silent = _settled(transport)
    runs = running_entry(transport, panel)
    if runs is None:
        return True, False, None
    if silent:
        absent = _stored_as_declared(pod, panel, transport, state, expected_hash)
        return not absent, absent, runs[1]

    return not measures, False, runs[1]


def panel_drift(pod: PodSpec, panel: list, transport, state: SuiteState,
                expected_hash: str) -> Tuple[PodDrift, object]:
    """What decides whether a compose deploys `panel` (`PodDrift.deploys`), with the personality of it the pod runs."""
    drift = PodDrift()
    drift.personality, drift.click_absent, compiled = _personality_drift(pod, panel, transport, state, expected_hash)
    # A Click nothing answers leaves its declared panel stored, and a parameter tuned by hand still drifts.
    if panel and not (drift.personality or drift.click_absent):
        drift.shape = not _stored_as_declared(pod, panel, transport, state, expected_hash)

    return drift, compiled


def detect_pod_drift(pod: PodSpec, panel: list, transport,
                      state: SuiteState, expected_hash: str,
                      pin: Optional[str] = None, image: Optional[str] = None) -> PodDrift:
    """Compare the pod's live state against its compiled declaration panel.
    `panel` is the compiled `[(SensorSpec, CompiledDriver), ...]` and
    `expected_hash` the declaration's panel digest. `pin` and `image` are
    the firmware the switch converges the pod to, as `firmware_drift` takes
    them."""
    fw, rows = firmware_drift(pod, state, transport, pin, image), rows_drift(pod, transport) or {}
    drift, compiled = panel_drift(pod, panel, transport, state, expected_hash)
    drift.fw, drift.rows = fw, rows
    if drift.deploys() or not panel:
        return drift

    desired = declared_values(compiled)
    served = transport.read_capabilities()
    live = live_values(served, compiled)
    drift.indices = {param["name"]: param["idx"] for param in served if "idx" in param}
    drift.params = {name: (desired[name], live[name])
                    for name in desired.keys() & live.keys()
                    if desired[name] != live[name]}
    return drift
