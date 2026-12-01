"""Descriptor-driven ROS 2 bridge, the engine behind `nxs ros2`: `plan_publications`
groups device-served field descriptors onto standard ROS 2 messages by semantic,
fillers map decoded values onto them, and `Ros2Bridge` is the only rclpy surface."""

import atexit
import contextlib
import fcntl
import gc
import hashlib
import heapq
import itertools
import logging
import os
import queue
import signal
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from nxs.finding import LockRefused
from nxs.version import RELEASE, RELEASE_VALUE, is_earlier_interface, reads_release, release_text

import yaml

from nxs import store
from nxs.personality.client import PUSH_INTERVAL_S, SupportsTimeSync, estimate_and_push
from nxs._generated_constants import GpsTime
from .semantics import (
    ACCEL_AXES, COVARIANCE_TYPE_DIAGONAL_KNOWN, COVARIANCE_TYPE_UNKNOWN,
    FIX_TYPES_WITH_FIX, FIX_TYPES_WITH_TIME, GEO_POSITION, GEO_VELOCITY,
    GYRO_AXES, HOST_CLOCK_FLOOR_UNIX_S, MAG_AXES, NAVSAT_SERVICE_ALL,
    NAVSAT_STATUS_FIX, NAVSAT_STATUS_NO_FIX, Publication, Sem,
    UNKNOWN_VARIANCE, PodPlan, epoch_binding, fields_by_semantic, fill_imu,
    fill_mag, fill_mapped, fill_navsat, fill_pressure, fill_publication,
    fill_scalar, fill_temperature, fill_text, fill_twist,
    load_map, navsat_status_from_fix_type, plan_publications,
    resolve_msg_type, sanitize_ros_name, set_nested_attr,
    stamp_from_us, utc_from_itow)

# Re-exported so bridge consumers keep one import site; the names live in
# a leaf module the CLI and launch surfaces can read without the bridge.
from nxs.stamp_modes import (STAMP_ARRIVAL, STAMP_DEVICE, STAMP_ITOW,
                             STAMP_MODES, STAMP_SYNCED)

#: The names the bridge module answers to, wherever they live.
__all__ = [
    "ACCEL_AXES", "COVARIANCE_TYPE_DIAGONAL_KNOWN", "COVARIANCE_TYPE_UNKNOWN",
    "FIX_TYPES_WITH_FIX", "FIX_TYPES_WITH_TIME", "GEO_POSITION",
    "GEO_VELOCITY", "GYRO_AXES", "GpsTime", "HOST_CLOCK_FLOOR_UNIX_S",
    "MAG_AXES", "NAVSAT_SERVICE_ALL", "NAVSAT_STATUS_FIX",
    "NAVSAT_STATUS_NO_FIX", "Publication", "READ_RETRY_BACKOFF_S", "READ_RETRY_MAX_S",
    "Ros2Bridge", "STAMP_ARRIVAL", "STAMP_DEVICE", "STAMP_ITOW",
    "STAMP_MODES", "STAMP_SYNCED", "Sem", "UNKNOWN_VARIANCE", "PodPlan",
    "acquire_run_lock", "build_viz_rviz_config", "epoch_binding",
    "fields_by_semantic", "fill_imu", "fill_mag", "fill_mapped",
    "fill_navsat", "fill_pressure", "fill_publication", "fill_scalar",
    "fill_temperature", "fill_text", "fill_twist", "format_plan",
    "load_map", "navsat_status_from_fix_type",
    "plan_publications", "resolve_msg_type", "run_bridge",
    "sanitize_ros_name", "set_nested_attr",
    "stamp_from_us", "utc_from_itow",
]

#: The logger nxsd's journal carries the bridge's lines under, the module's name.
log = logging.getLogger(__name__)


def foreign_release(client) -> Optional[int]:
    """The `RELEASE` a pod serves when this SDK does not read it, another
    MAJOR or an earlier interface's; None for a release of this SDK's MAJOR,
    when the transport serves none, or when the read fails."""
    reader = getattr(client, "release", None)
    if reader is None:
        return None
    try:
        version = reader()
    except (OSError, RuntimeError, NotImplementedError):
        return None
    if version is None or (reads_release(version, RELEASE_VALUE) and not is_earlier_interface(version)):
        return None
    return int(version)


def build_viz_rviz_config(pods: List[PodPlan],
                          topic_base: str) -> str:
    """Write a temporary RViz config for `viz:=true`: the shipped base plus one
    `rviz_imu_plugin/Imu` display per given pod on its `imu` topic
    (`PodPlan.topic`). Returns the file's path."""
    base_path = os.path.join(os.path.dirname(__file__), "launch", "nxs_bridge.rviz")
    with open(base_path) as f:
        cfg = yaml.safe_load(f)
    displays = cfg["Visualization Manager"]["Displays"]
    for pod in pods:
        displays.append({
            "Class": "rviz_imu_plugin/Imu",
            "Name": f"Imu {sanitize_ros_name(pod.frame_id)}",
            "Enabled": True,
            "Topic": {
                "Value": "/" + pod.topic(topic_base, "imu"),
                "Depth": 10,
                "Reliability Policy": "Best Effort",
            },
            "Box properties": {"Enable box": True},
            "Axes properties": {"Enable axes": True},
            "Acceleration properties": {"Enable acceleration": True},
        })
    out = tempfile.NamedTemporaryFile(mode="w", suffix=".rviz",
                                      prefix="nxs_bridge_", delete=False)
    with out:
        yaml.safe_dump(cfg, out, sort_keys=False)
    # The launch process outlives RViz's read of the config, so its
    # exit is the earliest safe point to remove the file.
    atexit.register(_unlink_quiet, out.name)
    return out.name


def _unlink_quiet(path: str):
    try:
        os.unlink(path)
    except OSError:
        pass


def format_plan(plans: List[PodPlan], topic_base: str) -> str:
    """The --plan table: one block per pod, one line per topic."""
    rows = []
    for plan in plans:
        rows.append((None, plan))
        for pub in plan.publications:
            topic = plan.topic(topic_base, pub.topic)
            fields = " ".join(dict.fromkeys(pub.bindings.values()))
            rows.append(((topic, pub.msg_type, fields), plan))
    width_t = max((len(r[0][0]) for r in rows if r[0]), default=0)
    width_m = max((len(r[0][1]) for r in rows if r[0]), default=0)
    lines = []
    for row, plan in rows:
        if row is None:
            # The sanitized name is what the runtime uses for the node, namespace,
            # and frame_id: preview the real ROS surface.
            epoch = "  [epoch-capable]" if plan.epoch else ""
            lines.append(f"{sanitize_ros_name(plan.frame_id)}:{epoch}")
        else:
            topic, msg_type, fields = row
            lines.append(f"  {topic:<{width_t}}  {msg_type:<{width_m}}"
                         f"  {fields}".rstrip())
    return "\n".join(lines)


class _RclpyRuntime:
    """The one place rclpy is imported: owns rclpy init/shutdown once per
    process and a node per pod, so each pod shows as its own node."""

    def __init__(self):
        import rclpy
        from rclpy.qos import qos_profile_sensor_data
        self._rclpy = rclpy
        rclpy.init()
        self._qos = qos_profile_sensor_data
        self._nodes = []

    def create_node(self, name: str, namespace: str):
        node = self._rclpy.create_node(name, namespace=namespace)
        self._nodes.append(node)
        return node

    def create_publisher(self, node, msg_cls, topic: str):
        return node.create_publisher(msg_cls, topic, self._qos)

    def now_stamp(self) -> Tuple[int, int]:
        # Every node shares the process clock; the first one answers.
        sec, nanosec = self._nodes[0].get_clock().now().seconds_nanoseconds()
        return sec, nanosec

    def shutdown(self):
        if self._rclpy is None:
            return
        for node in self._nodes:
            node.destroy_node()
        self._nodes = []
        # Under `ros2 launch`, rclpy's SIGINT handler shuts the context
        # down before this runs; a second shutdown raises RCLError.
        if self._rclpy.ok():
            self._rclpy.shutdown()
        self._rclpy = None


@dataclass
class _Channel:
    publication: Publication
    msg_cls: type
    publisher: object
    has_header: bool
    # Publish-path caches: one reused message instance per channel, and
    # the dotted paths resolved once to (parent, leaf) pairs.
    msg: object = None
    setters: Dict[str, tuple] = field(default_factory=dict)
    last_vals: Dict[str, object] = field(default_factory=dict)


@dataclass(eq=False, repr=False)
class _StreamHealth:
    """One pod's sample continuity as the bridge publishes it: the samples
    its sequence numbers say the stream lost, a device stamp that jumped
    over one sample, and a synced stamp that moved against the device
    clock. Each event is logged as it happens, and `summary()` counts them."""

    _frame: str
    _seq: Optional[int] = None
    _device_us: Optional[int] = None
    _stamp_ns: Optional[int] = None
    _period_us: Optional[float] = None
    _lost: int = 0
    _late: int = 0
    _steps: int = 0

    def observe(self, sample, stamp: Tuple[int, int], synced: bool) -> None:
        """Account for `sample`, published at `stamp`, `synced` when the stamp
        is the device clock's projection rather than the arrival time."""
        seq = int(sample.count)
        device_us = sample.timestamp_us
        stamp_ns = stamp[0] * 1_000_000_000 + stamp[1]
        if self._seq is not None:
            missing = (seq - self._seq - 1) & 0xFFFF
            if missing and self._is_loss(seq, missing, device_us):
                self._lost += missing
                log.warning("%s: %d samples lost (seq %d to %d)", self._frame, missing, self._seq, seq)
            elif missing:
                # A personality load restarts the count, maybe at another rate.
                self._period_us = None
                log.warning("%s: the sample count restarted (seq %d to %d)", self._frame, self._seq, seq)
            elif device_us is not None and self._device_us is not None:
                self._observe_step(device_us - self._device_us,
                                   stamp_ns - self._stamp_ns if synced and self._stamp_ns is not None else None)
        self._seq, self._device_us, self._stamp_ns = seq, device_us, stamp_ns

    def _is_loss(self, seq: int, missing: int, device_us: Optional[int]) -> bool:
        """A forward gap of `missing` the device clock confirms: a loss of n
        samples spans about n + 1 periods, and a span far below or far above
        it is a restart (LOSS_SPAN_MIN, LOSS_SPAN_MAX). A 16-bit count cannot
        tell a wrap from a restart, the clock can. Without a learned period,
        a count that steps back is a restart."""
        if self._period_us is None or device_us is None or self._device_us is None:
            return seq > self._seq
        periods = (device_us - self._device_us) / ((missing + 1) * self._period_us)
        return LOSS_SPAN_MIN <= periods <= LOSS_SPAN_MAX

    def _observe_step(self, device_step_us: int, stamp_step_ns: Optional[int]) -> None:
        """One consecutive pair: the device's cadence learned from it, a jump
        past two periods logged, and the projection's move against it."""
        if device_step_us <= 0:
            return
        if self._period_us is None:
            self._period_us = float(device_step_us)
        elif device_step_us > 2 * self._period_us:
            self._late += 1
            log.warning("%s: the device stamp jumped %.1f ms over one sample (its period is %.2f ms)",
                        self._frame, device_step_us / 1000, self._period_us / 1000)
        else:
            self._period_us += (device_step_us - self._period_us) / 64
        if stamp_step_ns is not None and abs(stamp_step_ns / 1000 - device_step_us) > STAMP_STEP_US:
            self._steps += 1
            log.warning("%s: the synced stamp moved %.2f ms against the device clock",
                        self._frame, (stamp_step_ns / 1000 - device_step_us) / 1000)

    def summary(self) -> Optional[str]:
        """The counts as one line, or None when the stream stayed whole."""
        if not (self._lost or self._late or self._steps):
            return None
        return (f"{self._frame}: {self._lost} samples lost, {self._late} device stamps jumped, "
                f"{self._steps} synced stamps moved")


class Ros2Bridge:
    """Publishes decoded samples for a set of pod plans. `runtime` defaults to
    the rclpy wrapper (ImportError without ROS 2); `resolver` turns a message
    type string into a class, and a bridge with no publishable topic refuses."""

    def __init__(self, pods: List[PodPlan], *, topic_base: str = "nxs",
                 stamp_mode: str = STAMP_SYNCED,
                 time_syncs: Optional[list] = None, runtime=None,
                 resolver: Callable = resolve_msg_type):
        self._pods = pods
        self._stamp_mode = stamp_mode
        # itow's documented fallback is the synced projection, so both
        # modes take the sync path on samples without a usable epoch.
        self._sync_stamps = stamp_mode in (STAMP_SYNCED, STAMP_ITOW)
        self._time_syncs = time_syncs
        self._runtime = runtime if runtime is not None else _RclpyRuntime()
        self._channels: List[List[_Channel]] = []
        self._frames = [sanitize_ros_name(u.frame_id) for u in pods]
        self._health = [_StreamHealth(u.frame_id) for u in pods]
        self._epochs = [u.epoch for u in pods]
        if stamp_mode == STAMP_ITOW:
            # Epoch-less pods warn once here and never take the itow path.
            for pod, epoch in zip(pods, self._epochs):
                if epoch is None:
                    log.warning("%s: no epoch binding (TIME_OF_WEEK + "
                                "FIX_TYPE semantics); stamping on the "
                                "synced projection", pod.frame_id)
        # One warned flag per pod per fallback kind.
        self._stamp_warned: Dict[str, List[bool]] = {}
        total = 0
        for pod in pods:
            resolved = []
            for pub in pod.publications:
                try:
                    resolved.append((pub, resolver(pub.msg_type)))
                except (ImportError, AttributeError) as e:
                    log.error("%s: cannot resolve %s (%s) — topic dropped",
                              pod.frame_id, pub.msg_type, e)
            if not resolved:
                self._channels.append([])
                continue
            # One node per pod, in its namespace (`PodPlan.namespace`); publishers
            # use relative topics resolved under it (`/<base>/<port>/<link>/imu`).
            namespace = pod.namespace(topic_base)
            node = self._runtime.create_node(
                sanitize_ros_name(pod.name or pod.frame_id), namespace)
            channels = [_Channel(
                publication=pub, msg_cls=msg_cls,
                publisher=self._runtime.create_publisher(
                    node, msg_cls, sanitize_ros_name(pub.topic)),
                has_header=hasattr(msg_cls(), 'header'))
                for pub, msg_cls in resolved]
            self._channels.append(channels)
            total += len(channels)
        if total == 0:
            self._runtime.shutdown()
            raise SystemExit("nxs ros2: no publishable topics — are the "
                             "ROS message packages installed?")

    def publish(self, pod_idx: int, sample) -> int:
        """Map one decoded sample onto the pod's topics. Returns the
        number of messages published (fillers may suppress)."""
        frame = self._frames[pod_idx]
        stamp, synced = self._stamp(pod_idx, sample)
        self._health[pod_idx].observe(sample, stamp, synced)
        published = 0
        for ch in self._channels[pod_idx]:
            out = fill_publication(ch.publication, sample.values)
            if out is None:
                continue
            if ch.msg is None:
                ch.msg = ch.msg_cls()
            msg = ch.msg
            if ch.has_header:
                msg.header.frame_id = frame
                msg.header.stamp.sec = stamp[0]
                msg.header.stamp.nanosec = stamp[1]
            for path, value in out.items():
                # Skip unchanged values on the reused message: constant fields
                # cost a numpy-backed convert per assignment.
                if ch.last_vals.get(path) == value:
                    continue
                ch.last_vals[path] = value
                cached = ch.setters.get(path)
                if cached is None:
                    parent = msg
                    parts = path.split('.')
                    for part in parts[:-1]:
                        parent = getattr(parent, part)
                    cached = (parent, parts[-1])
                    ch.setters[path] = cached
                setattr(cached[0], cached[1], value)
            ch.publisher.publish(msg)
            published += 1
        return published

    def shutdown(self):
        for health in self._health:
            if (line := health.summary()) is not None:
                log.warning("%s", line)
        self._runtime.shutdown()

    def pod_frame(self, pod_idx: int) -> str:
        return self._pods[pod_idx].frame_id

    def _stamp(self, pod_idx: int, sample) -> Tuple[Tuple[int, int], bool]:
        """The sample's stamp, and whether it follows the device clock (a
        synced projection, the device time or a GNSS epoch) rather than the
        arrival time."""
        if self._stamp_mode == STAMP_ITOW \
                and (epoch := self._epochs[pod_idx]) is not None:
            stamp = self._stamp_from_itow(epoch, sample)
            if stamp is not None:
                return stamp, True
            self._warn_stamp_fallback(pod_idx, "no valid GNSS epoch in "
                                                "the stream",
                                      "the synced projection")
        if self._sync_stamps and sample.timestamp_us is not None:
            sync = self._time_syncs[pod_idx] if self._time_syncs else None
            if sync is not None:
                stamp = sync.project_to_realtime(sample.timestamp_us)
                if stamp is not None:
                    return stamp, True
            self._warn_arrival(pod_idx, "no time-sync observation yet")
        elif self._stamp_mode == STAMP_DEVICE \
                and sample.timestamp_us is not None:
            return stamp_from_us(sample.timestamp_us), True
        elif self._stamp_mode != STAMP_ARRIVAL:
            self._warn_arrival(pod_idx, "transport carries no wire "
                                         "timestamp")
        return self._runtime.now_stamp(), False

    def _stamp_from_itow(self, epoch: Tuple[str, str],
                         sample) -> Optional[Tuple[int, int]]:
        """UTC (sec, nanosec) from the message's own GNSS epoch, or None
        when the fix isn't time-solved (FIX_TYPES_WITH_TIME) or the host
        clock can't resolve the GPS week."""
        tow_name, fix_name = epoch
        values = sample.values or {}
        itow_s = values.get(tow_name)
        fix = values.get(fix_name)
        if itow_s is None or fix is None \
                or int(fix) not in FIX_TYPES_WITH_TIME:
            return None
        utc = utc_from_itow(float(itow_s), time.time())
        if utc is None:
            return None

        return stamp_from_us(round(utc * 1_000_000))

    def _warn_arrival(self, pod_idx: int, reason: str):
        self._warn_stamp_fallback(pod_idx, reason, "arrival")

    def _warn_stamp_fallback(self, pod_idx: int, reason: str, to: str):
        """One warning per pod per fallback kind; a mode that degrades two ways
        reports both."""
        warned = self._stamp_warned.get(to)
        if warned is None:
            warned = [False] * len(self._pods)
            self._stamp_warned[to] = warned
        if not warned[pod_idx]:
            warned[pod_idx] = True
            log.warning("%s: %s; stamping on %s",
                        self._pods[pod_idx].frame_id, reason, to)


SILENT_POD_WARN_S = 5.0
#: A synced stamp that moves this far against the device clock between two consecutive samples
#: is a re-anchor of the projection, not the sensor's cadence.
STAMP_STEP_US = 1000
#: The fewest of a forward gap's n + 1 periods the device clock moves over a loss of its n samples:
#: a count restarted at once moves it about one period, far below.
LOSS_SPAN_MIN = 0.5
#: The most of a forward gap's n + 1 periods the device clock moves over a loss of its n samples: a
#: clock span several times the gap's periods cannot be a loss of that gap, and is a count that
#: restarted after a pause, as a personality load's, a short way past the old one.
LOSS_SPAN_MAX = 2.0
_held_run_locks: Dict[str, int] = {}


def acquire_run_lock(tokens, names=None):
    """Take the single-instance locks for a streaming bridge run: one
    exclusive `flock` file per bridged pod, keyed by its link, released by
    the kernel when the process ends, so a suite bridge and a `--pod`
    bridge of the same pod meet on one file. Returns the held fds, in
    token order; SystemExit names the holding bridge by its pid."""
    names = list(names) if names is not None else [None] * len(tokens)
    held, taken = [], []
    for token, name in sorted(zip(tokens, names), key=lambda pair: pair[0]):
        key = hashlib.sha1(token.encode()).hexdigest()[:12]
        if key in _held_run_locks:
            held.append(_held_run_locks[key])
            continue
        path = _run_lock_path(key)
        try:
            fd = _open_run_lock(path)
        except (LockRefused, OSError) as exc:
            _give_back(taken)
            raise SystemExit(_unopened(path, exc)) from None
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            try:
                holder = os.read(fd, 32).decode(errors="replace").strip()
            except OSError:
                holder = ""
            os.close(fd)
            _give_back(taken)
            raise SystemExit(_lock_refusal(holder, name)) from None
        os.ftruncate(fd, 0)
        os.write(fd, str(os.getpid()).encode())
        _held_run_locks[key] = fd
        taken.append(key)
        held.append(fd)
    return held


def _give_back(taken) -> None:
    """Release the run locks this call took, by key: a refused run holds nothing."""
    for key in taken:
        os.close(_held_run_locks.pop(key))


def _unopened(path: str, exc: Exception) -> str:
    """The refusal of a run lock `path` that does not open: the store's own
    where it refuses the file (`finding.LockRefused`)."""
    if isinstance(exc, LockRefused):
        return exc.text
    return f"nxs ros2: the bridge lock {path} does not open: {exc.strerror or exc}\n  - ls -l {path}"


def _run_lock_path(key: str) -> str:
    """A pod's run lock, in the state store the daemon and the operator
    share: a world-writable sticky directory refuses root another user's
    file (`fs.protected_regular`), and the store's group directory does not.
    Its directory is made as the lock opens, below the store's root
    (`store.open_lock`)."""
    return str(store.state_dir() / "ros2" / f"{key}.lock")


def _open_run_lock(path: str) -> int:
    """The lock file's descriptor, opened as every lock file of the store
    is (`store.open_lock`)."""
    return store.open_lock(path)


def _lock_refusal(holder: str, name) -> str:
    """The refusal for a pod another bridge serves, by the pid its lock
    holds. A bridge beside nxsd is refused before any lock
    (`cli.cmd_ros2`)."""
    who = f" (pid {holder})" if holder else ""

    return f"nxs ros2: another bridge{who} serves {name or 'these NXS Pods'}\n  - stop it first"


#: The wait after a pod's first stream error, doubled after each one in a row up to
#: READ_RETRY_MAX_S: a read of a stuck bus times out on the controller other pods share.
READ_RETRY_BACKOFF_S = 2.0
READ_RETRY_MAX_S = 30.0
SYNC_PING_INTERVAL_S = 1.0
#: How long the publisher waits for a sample while it holds none.
IDLE_WAIT_S = 0.5


def _monotonic_ns() -> int:
    """The host's `CLOCK_MONOTONIC`, the clock a sample's `host_ns` reads."""
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC)


class _Pacer:
    """The samples the publisher holds until their release, earliest first.

    A sample leaves the stream a hold past its arrival, or later by the bus
    transfer the reading thread runs then. The publisher sends it one hold
    later still, from a thread that runs no transfer, so the samples go out
    spaced as they arrived. A sample with no arrival goes out at once."""

    def __init__(self) -> None:
        self._held: List[Tuple[int, int, int, object]] = []
        self._order = itertools.count()

    def add(self, idx: int, sample, now_ns: int) -> None:
        host_ns = getattr(sample, "host_ns", None)
        hold_ns = getattr(sample, "hold_ns", None)
        release = now_ns if host_ns is None or hold_ns is None else host_ns + 2 * hold_ns
        heapq.heappush(self._held, (release, next(self._order), idx, sample))

    def wait_s(self, now_ns: int) -> Optional[float]:
        """Seconds to the next release, 0 when one is due; None while it holds none."""
        if not self._held:
            return None

        return max(0, self._held[0][0] - now_ns) / 1e9

    def take(self, now_ns: int) -> Optional[Tuple[int, object]]:
        """The next `(idx, sample)` due by `now_ns`, else None."""
        if not self._held or self._held[0][0] > now_ns:
            return None
        _release, _order, idx, sample = heapq.heappop(self._held)

        return idx, sample


def _discipline(clients: list, bridge: Ros2Bridge, detached: List[bool],
                stop: threading.Event, failing: Optional[List[bool]] = None) -> None:
    """The time discipline of a bridged run: each pod's sync ping and its
    offset push, each on its own cadence, warned once per fault while the
    recording still runs. It runs on a thread of its own: a push waits for
    the pod's echo, and the publisher never waits on the bus. A pod whose
    stream fails (`failing`) is left alone until its stream answers again."""
    failing = failing if failing is not None else [False] * len(clients)
    last_ping = last_push = time.monotonic()
    ping_warned = [False] * len(clients)
    push_warned = [False] * len(clients)
    while not stop.wait(max(0.0, min(last_ping + SYNC_PING_INTERVAL_S,
                                     last_push + PUSH_INTERVAL_S) - time.monotonic())):
        now = time.monotonic()
        if now - last_ping >= SYNC_PING_INTERVAL_S:
            last_ping = now
            for i, client in enumerate(clients):
                if failing[i]:
                    continue
                try:
                    client.time_sync_ping()
                    ping_warned[i] = False
                except Exception as e:
                    # The silent-pod warning only fires when samples stop; an RPC
                    # path that dies while samples keep flowing would never trip it.
                    if not ping_warned[i]:
                        ping_warned[i] = True
                        log.warning("%s: time-sync ping failed (%s) — "
                                    "timestamps will drift until it "
                                    "recovers", bridge.pod_frame(i), e)
        # Star-topology discipline: push each pod's offset down on
        # the shared cadence so devices stay synced while it runs.
        if now - last_push >= PUSH_INTERVAL_S:
            last_push = now
            for i, client in enumerate(clients):
                if not isinstance(client, SupportsTimeSync) or detached[i] or failing[i]:
                    continue
                try:
                    estimate_and_push(client, pings=0)
                    push_warned[i] = False
                except Exception as e:
                    # Against a standing refusal the device's validity window lapses
                    # and discipline is gone, so say it once.
                    if not push_warned[i]:
                        push_warned[i] = True
                        log.warning("%s: time-sync push failed (%s) — "
                                    "device discipline lapses if this "
                                    "persists", bridge.pod_frame(i), e)


def _publish(q: queue.Queue, threads: list, clients: list, bridge: "Ros2Bridge", pacer: "_Pacer",
             stop: threading.Event, count: Optional[int]) -> int:
    """The publisher's loop of `run_bridge`: each sample published at its
    release until `count` samples, every reader's end, or `stop`; the samples
    bridged."""
    samples = 0
    last_seen = [time.monotonic()] * len(clients)
    warned = [False] * len(clients)
    bound_shown = [False] * len(clients)
    while (count is None or samples < count) and not stop.is_set():
        wait = pacer.wait_s(_monotonic_ns())
        try:
            idx, sample = q.get(timeout=IDLE_WAIT_S if wait is None else wait)
            pacer.add(idx, sample, _monotonic_ns())
        except queue.Empty:
            if wait is None:
                if not any(th.is_alive() for th in threads) and q.empty():
                    break
                now = time.monotonic()
                for i, seen in enumerate(last_seen):
                    if not warned[i] and now - seen > SILENT_POD_WARN_S:
                        warned[i] = True
                        log.warning("%s: no samples for %.0f s",
                                    bridge.pod_frame(i), now - seen)
                continue
        due = pacer.take(_monotonic_ns())
        if due is None:
            continue
        idx, sample = due
        bridge.publish(idx, sample)
        samples += 1
        last_seen[idx] = time.monotonic()
        warned[idx] = False
        # One-shot sync banner, deferred until the estimator has a bound;
        # transports without a time surface observe on the sample polls.
        if not bound_shown[idx]:
            if bound := clients[idx].get_time_sync().bound_us():
                bound_shown[idx] = True
                print(f"time sync {bridge.pod_frame(idx)}: "
                      f"±{bound / 1000.0:.2f} ms", flush=True)
    return samples


@contextlib.contextmanager
def _stopping(stop: threading.Event):
    """SIGINT and SIGTERM set `stop` for the block, on the main thread, the
    handlers before it back after it; elsewhere the block runs as it is."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    before = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    for sig in before:
        signal.signal(sig, lambda signum, frame: stop.set())
    try:
        yield
    finally:
        for sig, handler in before.items():
            signal.signal(sig, handler)


def run_bridge(clients: list, bridge: Ros2Bridge,
               count: Optional[int] = None,
               queue_size: int = 1024) -> int:
    """Fan samples from every client into the bridge until `count` samples are
    bridged, every source ends, or a stop signal lands. One reader thread per
    client feeds a bounded queue, the calling thread publishes each sample at
    its release (`_Pacer`), and a thread of its own keeps the time discipline.
    On the main thread SIGINT and SIGTERM end the loop at its next wait
    (`_stopping`): an exception raised inside the queue's wait would leave
    its lock released twice."""
    # The default 5 ms GIL switch interval quantizes every handoff between
    # the reader threads and the publisher; a sub-millisecond one interleaves them.
    prev_switch = sys.getswitchinterval()
    sys.setswitchinterval(0.0005)
    q: queue.Queue = queue.Queue(maxsize=queue_size)
    stop = threading.Event()
    # A pod back on another interface (a firmware it rebooted into) is left alone from then on:
    # its bytes are another map, and a time-sync push would write at an address of that map.
    detached = [False] * len(clients)
    # The pods whose stream fails, which the time discipline leaves alone.
    failing = [False] * len(clients)

    def read(idx: int, client):
        # A reader outlives transient transport faults: an error disarms the
        # iterator and the retry re-arms the stream; a clean end ends the reader.
        failures = 0
        while not stop.is_set():
            try:
                for sample in client.iter_samples(timeout=0.5):
                    failures = 0
                    failing[idx] = False
                    if stop.is_set():
                        break
                    while not stop.is_set():
                        try:
                            q.put((idx, sample), timeout=0.2)
                            break
                        except queue.Full:
                            continue
                if not stop.is_set():
                    return
            except Exception as e:
                if (foreign := foreign_release(client)) is not None:
                    detached[idx] = True
                    log.warning("%s: speaks the host interface of release %s now, this nxs speaks %s: "
                                "detached, nxs compose upgrades it", bridge.pod_frame(idx),
                                release_text(foreign), RELEASE)
                    return
                wait = min(READ_RETRY_BACKOFF_S * 2 ** failures, READ_RETRY_MAX_S)
                failures += 1
                failing[idx] = True
                log.warning("%s: sample stream error: %s — retrying in %g s",
                            bridge.pod_frame(idx), e, wait)
                stop.wait(wait)

    threads = [threading.Thread(target=read, args=(i, c), daemon=True,
                                name=f"nxs-ros2-{i}")
               for i, c in enumerate(clients)]
    for th in threads:
        th.start()
    sync = threading.Thread(target=_discipline, args=(clients, bridge, detached, stop, failing),
                            daemon=True, name="nxs-ros2-sync")
    sync.start()

    pacer = _Pacer()
    # A full collection visits every object the process holds, and the
    # publisher waits it out: the objects alive when the bridge starts are
    # moved out of the collector's reach while it runs.
    gc.freeze()
    try:
        with _stopping(stop):
            samples = _publish(q, threads, clients, bridge, pacer, stop, count)
    finally:
        gc.unfreeze()
        sys.setswitchinterval(prev_switch)
        stop.set()
        sync.join(timeout=2.0)
        for i, client in enumerate(clients):
            # The pod overwrites what the host leaves unread past its queue.
            if lost := getattr(client, "lost_samples", None):
                log.warning("%s: the NXS Pod overwrote %d samples before the host read them",
                            bridge.pod_frame(i), lost)
            try:
                client.stop_stream()
            except Exception:
                pass
        for th in threads:
            th.join(timeout=2.0)
    return samples
