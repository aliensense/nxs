"""Host-to-device clock discipline: the offset estimator and the push loop that keeps it fresh."""

import math
import threading
import time
from collections import deque
from typing import Callable, Optional, Tuple

from nxs._generated_constants import RunnerStates


#: One read of a device's clock between two of the host's: the host's monotonic ns before and after it, the device's µs.
Exchange = Tuple[int, int, int]


def host_monotonic_ns() -> int:
    """The host's `CLOCK_MONOTONIC`, which the library stamps with. On a Mac `time.monotonic_ns` reads another clock."""
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC)


def bracketed(read_us: Callable[[], Optional[int]]) -> Optional[Exchange]:
    """The exchange a device-clock read makes, None where it answers None. All of `read_us` counts as the device's
    time: a wait of its own inside it, for a bus another program holds, moves the offset by half of itself."""
    t0 = host_monotonic_ns()
    device_us = read_us()
    t1 = host_monotonic_ns()

    return None if device_us is None else (t0, t1, device_us)


#: A realtime-skew bracket this narrow places the reading within the jitter the estimator holds.
SKEW_BRACKET_NS = 50_000
#: Tries at a narrow bracket; the narrowest stands when none closes.
SKEW_TRIES = 4
#: How long one skew reading serves: the clocks drift apart only under an NTP slew, at ppm.
SKEW_REFRESH_NS = 1_000_000_000


class TimeSyncEstimator:
    """Device-clock to host-clock offset estimator: the RFC 5905 clock filter
    over two-way observations (minimum-RTT exchange in a sliding window wins).
    Two exchanges in a row that agree with each other, and that no clock could
    give after the ones before them, are a device that restarted. The filter
    starts anew from them."""

    WINDOW_S = 30.0
    RATE_WINDOW_S = 120.0
    MIN_DRIFT_BASELINE_S = 5.0
    MAX_DRIFT = 500e-6  # beyond ±500 ppm it's a glitch, not oscillator drift
    # The most one clock moves against the host's: its own drift, and an NTP slew of the host's beside it.
    SAME_CLOCK_RATE = 2 * MAX_DRIFT
    # The device's clock is read in whole microseconds.
    CLOCK_STEP_NS = 1000
    # Drift refresh cadence in observation time; the two window scans cost
    # milliseconds, so never pay them per projected sample.
    DRIFT_REFRESH_NS = 250_000_000
    # Observation spacing floor, so high-rate observers do not grow the window
    # unboundedly. One inside the floor is kept only when it improves the RTT.
    MIN_OBS_SPACING_NS = 50_000_000
    # The observations held, as the library holds them: the rate window at the spacing floor.
    CAPACITY = 2400

    def __init__(self):
        self._lock = threading.Lock()
        self._drift_cache = 0.0
        self._drift_fit_ns = -10**18  # first observation always refits
        self._obs: deque = deque(maxlen=self.CAPACITY)  # (host_mid_ns, offset_ns, rtt_ns)
        # Best (minimum-RTT) exchange within WINDOW_S of the newest observation,
        # maintained on observe() so a projection never rescans the deque.
        self._recent_best = None
        # The exchange from which on one may be the best (`_is_nearer_locked`).
        self._since_ns = -10**18
        # The last exchange, where it fits no clock that was kept.
        self._doubted = None
        # Host CLOCK_REALTIME less CLOCK_MONOTONIC, and the monotonic time it was read at.
        self._skew_ns: Optional[int] = None
        self._skew_at_ns = 0

    def exchange(self, make: Callable[[], Optional[Exchange]]) -> bool:
        """Observe one two-way exchange as `make` makes it. A doubted one is made
        once more at once, which tells a device that restarted from a value read
        wrong. False where `make` answers None."""
        for _ in range(2):
            made = make()
            if made is None:
                return False
            if self.observe(*made):
                break

        return True

    def observe(self, t0_ns: int, t1_ns: int, device_us: int) -> bool:
        """Record one two-way exchange: request sent at `t0_ns`, device clock
        read `device_us`, reply landed at `t1_ns`. Exchanges inside
        MIN_OBS_SPACING_NS are dropped unless they improve the round trip.
        False for one that comes from another clock: a value read wrong looks
        the same, so nothing moves until the next exchange agrees with it."""
        mid = (t0_ns + t1_ns) // 2
        entry = (mid, mid - device_us * 1000, t1_ns - t0_ns)
        horizon = mid - int(self.RATE_WINDOW_S * 1e9)
        with self._lock:
            if not self._settle_locked(entry):
                return False
            if (self._obs
                    and mid - self._obs[-1][0] < self.MIN_OBS_SPACING_NS
                    and entry[2] >= self._obs[-1][2]):
                return True
            self._obs.append(entry)
            while self._obs and self._obs[0][0] < horizon:
                self._obs.popleft()
            # The rate that is asked here is fitted with `entry` in it: the one before may agree with it by chance.
            if self._recent_best is not None and self._is_nearer_locked(entry):
                self._since_ns = mid
            cut = max(self._since_ns, mid - int(self.WINDOW_S * 1e9))
            self._recent_best = min(
                (o for o in self._obs if o[0] >= cut), key=lambda o: o[2])

        return True

    def _is_nearer_locked(self, entry: Tuple[int, int, int]) -> bool:
        """Whether `entry` lies nearer to the truth than the projection for
        certain: they differ by more than its round trip, and it can be wrong by
        half of that. The fitted rate is behind there, as while NTP slews the
        host's clock, and the best exchange is carried on by that rate. One that
        differs by less proves nothing of the kind, since a delay on one side
        puts it off by nearly half its round trip."""
        return abs(self._offset_locked(entry[0]) - entry[1]) > entry[2] + self.CLOCK_STEP_NS

    def _offset_locked(self, at_ns: int) -> float:
        """The offset the projection takes at `at_ns`."""
        best = self._recent_best
        return best[1] + self._drift_locked() * (at_ns - best[0])

    def _settle_locked(self, entry: Tuple[int, int, int]) -> bool:
        """Whether `entry` belongs to the clock that is kept. The second in a row
        of one other clock makes that clock the kept one, and so does any once
        no exchange was kept for `WINDOW_S`."""
        # The best exchange tells: a slow one agrees with nearly any clock.
        if not self._obs or not self._is_another_clock(entry, self._recent_best):
            self._doubted = None
            return True
        doubted, self._doubted = self._doubted, entry
        if doubted is None or self._is_another_clock(entry, doubted):
            if entry[0] - self._obs[-1][0] <= self.WINDOW_S * 1e9:
                return False
            doubted = entry
        self._obs.clear()
        self._obs.append(doubted)
        self._recent_best = doubted
        self._doubted = None

        return True

    @classmethod
    def _is_another_clock(cls, entry: Tuple[int, int, int], kept: Tuple[int, int, int]) -> bool:
        """Whether no one clock gives both exchanges. The device reads its clock
        between the request and the reply, so each exchange holds the offset
        within half its round trip."""
        reach = (entry[2] + kept[2]) / 2 + cls.SAME_CLOCK_RATE * (entry[0] - kept[0]) + cls.CLOCK_STEP_NS
        return abs(entry[1] - kept[1]) > reach

    def project_mono_ns(self, device_us: int) -> Optional[int]:
        """Host CLOCK_MONOTONIC nanoseconds for a device timestamp, or
        None before the first observation."""
        with self._lock:
            if not self._obs:
                return None
            best = self._recent_best
            drift = self._drift_locked()
        dev_ns = device_us * 1000
        approx = dev_ns + best[1]
        return int(approx + drift * (approx - best[0]))

    def project_to_realtime(self, device_us: int) -> Optional[Tuple[int, int]]:
        """`(sec, nanosec)` of host CLOCK_REALTIME for a device timestamp, or
        None before the first observation."""
        mono = self.project_mono_ns(device_us)
        if mono is None:
            return None
        return divmod(mono + self._realtime_skew_ns(), 1_000_000_000)

    def _realtime_skew_ns(self) -> int:
        """Host CLOCK_REALTIME less CLOCK_MONOTONIC. The realtime clock is
        read between two monotonic reads, so a preemption between them widens
        the bracket instead of moving the skew; the narrowest of a few tries
        stands, and a reading is kept for `SKEW_REFRESH_NS`."""
        if self._skew_ns is not None and host_monotonic_ns() - self._skew_at_ns < SKEW_REFRESH_NS:
            return self._skew_ns
        width = None
        for _ in range(SKEW_TRIES):
            m0 = host_monotonic_ns()
            realtime = time.time_ns()
            m1 = host_monotonic_ns()
            if width is None or m1 - m0 < width:
                width = m1 - m0
                self._skew_ns = realtime - (m0 + m1) // 2
                self._skew_at_ns = m1
            if width <= SKEW_BRACKET_NS:
                break
        return self._skew_ns

    def ready(self) -> bool:
        with self._lock:
            return bool(self._obs)

    def bound_us(self) -> Optional[float]:
        """The most the projection can be wrong by at the newest observation, in
        µs. Each observation holds the offset within half its round trip, and no
        two clocks part faster than SAME_CLOCK_RATE, whatever their rates did
        before. So the projection's distance from one observation, half of its
        round trip and what the clocks may have parted since bound the error.
        The tightest stands, unless the newest observation refutes it: that one
        needs no rate, and the clocks parted faster there. None before the first
        observation."""
        with self._lock:
            if not self._obs:
                return None
            newest = self._obs[-1][0]
            offset = self._offset_locked(newest)
            bound = float("inf")
            for mid, seen, rtt in reversed(self._obs):
                parted = self.SAME_CLOCK_RATE * (newest - mid) + self.CLOCK_STEP_NS
                if parted >= bound:
                    break
                bound = min(bound, abs(offset - seen) + rtt / 2 + parted)
            _, seen, rtt = self._obs[-1]
            apart, half = abs(offset - seen), rtt / 2 + self.CLOCK_STEP_NS
            return (apart + half if apart - half > bound else bound) / 1000

    def rate_ppb(self) -> int:
        """The fitted device clock rate error in parts per billion; 0 until the
        fit's baseline exists."""
        with self._lock:
            return int(self._drift_locked() * 1e9)

    def _drift_locked(self) -> float:
        """Slope between the best exchanges of the window's oldest and newest
        thirds (0.0 until the baseline exists), refitted after DRIFT_REFRESH_NS."""
        if len(self._obs) < 4:
            return 0.0
        if self._obs[-1][0] - self._drift_fit_ns < self.DRIFT_REFRESH_NS:
            return self._drift_cache
        self._drift_fit_ns = self._obs[-1][0]
        span = self._obs[-1][0] - self._obs[0][0]
        if span < self.MIN_DRIFT_BASELINE_S * 1e9:
            self._drift_cache = 0.0
            return 0.0
        third = span // 3
        old = min((o for o in self._obs if o[0] <= self._obs[0][0] + third),
                  key=lambda o: o[2])
        new = min((o for o in self._obs if o[0] >= self._obs[-1][0] - third),
                  key=lambda o: o[2])
        if new[0] == old[0]:
            self._drift_cache = 0.0
            return 0.0
        drift = (new[1] - old[1]) / (new[0] - old[0])
        self._drift_cache = max(-self.MAX_DRIFT, min(self.MAX_DRIFT, drift))
        return self._drift_cache

PUSH_INTERVAL_S = 1.0

SYNC_LOST_PUSHES = 10

DRIVER_UP_TIMEOUT_S = 5.0

DRIVER_UP_POLL_S = 0.2

def await_driver_up(client, timeout_s: float = DRIVER_UP_TIMEOUT_S,
                    poll_s: float = DRIVER_UP_POLL_S) -> int:
    """Block until the runner settles after `vm_run()`, and return its state.
    `vm_run()` returns on the accept, not on the probe; settling is `MEASURING`
    or `PROBE_FAILED`, and a timeout returns the last state read."""
    state = RunnerStates.RunnerState
    deadline = time.monotonic() + timeout_s
    while True:
        current = client.read_runner_state()
        if current in (state.MEASURING, state.PROBE_FAILED):
            return current
        if time.monotonic() >= deadline:
            return current
        time.sleep(poll_s)

#: How long a STOP may take to park the runner. The library's stop waits
#: 2 s for the park; a personality inside a long step (a `poll` with its own
#: timeout) takes that step's time, and a STOP lost on the wire needs another.
PARK_TIMEOUT_S = 10.0

def park(client, timeout_s: float = PARK_TIMEOUT_S) -> None:
    """STOP until the runner parks; TimeoutError for one that does not. A
    parked runner holds no verdict and reloads nothing on its own."""
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            client.vm_stop()
            return
        except TimeoutError:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"the runner did not park in {timeout_s:g} s") from None

def run_driver(client) -> int:
    """Run the loaded personality and return the state its own run settles
    in. From the accept of a RUN until the pod begins the probe, the runner
    still reads the verdict of the personality that ran before, so it is
    parked first."""
    park(client)
    client.vm_run()
    return await_driver_up(client)

def activate_driver(client, socket: int) -> int:
    """Run the image store socket `socket` holds and return the state its
    run settles in. An ACTIVATE ends in a RUN of the image it loads, so the
    runner is parked first, as `run_driver` parks it."""
    park(client)
    client.activate(socket)
    return await_driver_up(client)

#: How long a push waits for the time-sync mirror to catch up with it. The samples of a stream wait behind it.
PUSH_ECHO_TIMEOUT_S = 0.1

PUSH_ECHO_POLL_S = 0.01

def estimate_and_push(client, pings: int = 8,
                      interval_s: float = PUSH_INTERVAL_S):
    """Refresh the client's estimator with a ping burst and push the result,
    valid for `SYNC_LOST_PUSHES` cycles of `interval_s`. Returns the pushed
    bound in µs, or None when the transport serves no time surface. The
    library's client runs the round on its own estimator."""
    round_ = getattr(client, "time_sync_round", None)
    if round_ is not None:
        # A round the pod did not answer raises: the caller decides whether a deaf link ends it or is
        # ridden out.
        return int(round_(pings, interval_s).bound_us)
    burst = _ping_burst(client, pings)
    if burst is None:
        return None
    estimator, device_us, (sec, nanosec) = burst
    offset_us = sec * 1_000_000 + nanosec // 1000 - device_us
    bound_us = math.ceil(estimator.bound_us())
    rate_ppb = estimator.rate_ppb()
    valid_for_us = int(SYNC_LOST_PUSHES * interval_s * 1_000_000)
    client.push_time_sync(offset_us, bound_us, rate_ppb, valid_for_us)
    return _await_echo(client, bound_us, rate_ppb, valid_for_us)

def _ping_burst(client, pings: int):
    """`(estimator, device_us, (sec, nanosec))` after a burst of `pings`:
    the client's estimator, the device time read, and that time projected
    to realtime. None where a ping went unanswered, the device serves no
    time, or the estimator cannot project yet."""
    for _ in range(pings):
        if not client.time_sync_ping():
            return None
    estimator = client.get_time_sync()
    device_us = client.read_device_time_us()
    if device_us is None or not estimator.ready():
        return None
    projected = estimator.project_to_realtime(device_us)
    if projected is None:
        return None
    return estimator, device_us, projected

def _await_echo(client, bound_us: int, rate_ppb: int, valid_for_us: int) -> int:
    """Wait until the pod's mirror echoes the pushed discipline; returns
    `bound_us`, at once for a transport that mirrors none."""
    # The record applies on the comm thread, not in the transaction carrying
    # it, so poll the echo. Offset legitimately differs on a servo re-anchor.
    deadline = time.monotonic() + PUSH_ECHO_TIMEOUT_S
    while True:
        echoed = client.read_time_sync()
        if echoed is None:
            return bound_us
        _, echoed_bound, echoed_rate, echoed_window, _, echoed_valid = echoed
        if (echoed_valid and echoed_bound == bound_us
                and echoed_rate == rate_ppb and echoed_window == valid_for_us):
            return bound_us
        if time.monotonic() >= deadline:
            raise TimeoutError("push not applied (mirror mismatch)")
        time.sleep(PUSH_ECHO_POLL_S)
