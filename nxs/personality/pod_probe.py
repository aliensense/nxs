# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""An NXS Pod's sampling probe as its client reads it: the door's `PROBE`
verdict, whether the runner has settled, and the fact of a run parked in
PROBE_FAILED, in the words of `probe_words`."""

from __future__ import annotations

import time
from typing import Optional

from nxs import probe_words
from nxs._generated_constants import NxsMap, RunnerStates
from nxs.personality.capabilities import SupportsSocketPeek
from nxs.personality.client import RUNNING_SOCKET, STALE_PEEKS, DeviceRefused, peek_socket


#: The probe verdicts of a sensor that answered its identity check (`ProbeVerdict`): a passed probe.
PASSED = (NxsMap.ProbeVerdict.ANSWERS, NxsMap.ProbeVerdict.CONSISTENT, NxsMap.ProbeVerdict.IDENTIFIED)
#: The probe verdicts of a failed probe: no device answered, or another part did.
FAILED = (NxsMap.ProbeVerdict.SILENT, NxsMap.ProbeVerdict.MISMATCH)
#: The bound a runner that has not settled is read again on: SETTLE_ATTEMPTS reads SETTLE_RETRY_S
#: apart. A Click at 1 Hz sends its first sample inside it.
SETTLE_ATTEMPTS = 12
SETTLE_RETRY_S = 0.5
#: How long after its boot an NXS Pod may answer before its runner's first report. The firmware powers the sensor
#: (150 ms), reads its store and starts the runner, which reports every 100 ms from then on.
FIRST_REPORT_S = 2.0


def probe_verdict(t) -> Optional[int]:
    """The NXS Pod door's `PROBE` verdict, None for a client with no door or
    a read that fails."""
    if getattr(t, "address", None) is None:
        return None
    try:
        with t.door(t.address) as door:
            return int(door.header()["probe"])
    except (OSError, RuntimeError):
        return None


def settling(runner: int, verdict: Optional[int]) -> bool:
    """Whether a runner has not settled: PROBING or LOADING, or PROBE_FAILED
    beside a passed `verdict`, which a later attempt that passes leaves until
    its first sample."""
    state = RunnerStates.RunnerState
    return runner in (state.PROBING, state.LOADING) or (runner == state.PROBE_FAILED and verdict in PASSED)


def settled_runner(t) -> tuple:
    """`(runner, verdict)`: the runner state, read again on the settle bound
    while it has not settled (`settling`) or has not reported since the boot
    (`_unreported`). `verdict` is the door's `PROBE` where the runner reads
    PROBE_FAILED (`probe_verdict`), else None."""
    state = RunnerStates.RunnerState
    for attempt in range(SETTLE_ATTEMPTS):
        runner = t.read_runner_state()
        verdict = probe_verdict(t) if runner == state.PROBE_FAILED else None
        if not (settling(runner, verdict) or _unreported(t, runner)) or attempt + 1 == SETTLE_ATTEMPTS:
            break
        time.sleep(SETTLE_RETRY_S)

    return runner, verdict


def _unreported(t, runner: int) -> bool:
    """Whether the runner reads NO_DRIVER beside a CLICK socket that holds an image, on an NXS Pod up for less than
    `FIRST_REPORT_S` by its own clock: the boot runs that image, and the cells read NO_DRIVER until the runner's
    first report. Later the runner reported it, so the image does not run. An NXS Pod that serves no clock may
    have booted a moment ago. An image the NXS Pod refuses to describe (`STALE_PEEKS`) never runs, at a boot either."""
    if runner != RunnerStates.RunnerState.NO_DRIVER or not isinstance(t, SupportsSocketPeek):
        return False
    try:
        info, held = peek_socket(t, NxsMap.StoreSocket.CLICK)
    except DeviceRefused as refused:
        if refused.code not in STALE_PEEKS:
            raise
        return False
    if info is None and not held:
        return False
    up_us = t.read_device_time_us()

    return up_us is None or up_us < FIRST_REPORT_S * 1e6


def not_settled_fact(what: str) -> tuple:
    """The `(fact, step)` of a runner whose probe passed and whose first
    sample has not come, `what` naming the personality."""
    return f"its probe passed and {what} has not measured yet", "retry once it measures"


def _click_addr(t) -> int:
    """The address the Click's probe latched, 0 where the active slot names
    none, as on SPI."""
    if not isinstance(t, SupportsSocketPeek):
        return 0
    info, _held = peek_socket(t, RUNNING_SOCKET)
    return info.i2c_addr if info is not None else 0


def probe_failed_fact(t, what: str = "the personality", socket: str = "the NXS Pod's socket") -> tuple:
    """Why a personality parked in PROBE_FAILED, as `(fact, step)`, by the
    door's `PROBE` read now (`verdict_fact`)."""
    return verdict_fact(t, probe_verdict(t), what, socket)


def verdict_fact(t, verdict: Optional[int], what: str, socket: str = "the NXS Pod's socket") -> tuple:
    """Why a personality parked in PROBE_FAILED, as `(fact, step)`, from
    what the NXS Pod serves alone: the door's `PROBE` `verdict` a caller
    already read, so the words and the caller's judgement stand on one
    read, and the address its probe latched. A failed verdict takes the
    words of `probe_words`, the socket named `socket`. A passed verdict has
    not settled: its first sample has not come (`not_settled_fact`). A
    client with no door, or one that does not read, says no sensor answered."""
    if verdict in PASSED:
        return not_settled_fact(what)
    said = probe_words.fact("mikrobus", verdict, what, socket, _click_addr(t))
    if said is not None:
        return said

    return (f"no sensor answered {what}", "check the cabling and the personality's bus and address parameters")
