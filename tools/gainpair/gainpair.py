#!/usr/bin/env python3
# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""gainpair: a synced pair's two gains, sampled once a frame.

A bench tool beside `nxs`, not one of its commands. Once a frame period at the
port's rate it takes the bus lock every tool run shares in one attempt, reads
the leading head's gain and the following head's from their capture nodes'
gain control, as each head's kernel driver holds it, and prints a line
whenever either changes. A frame another run holds the bus in is skipped.

A sample is in step when the following head holds the leading head's gain, or
the gain the leading head held at the sample before. The executor's tick in
nxsd copies the leader's gain along the image's value connection once a tick,
so while the leader's loop moves its gain every frame the follower holds the
last tick's gain for up to a tick. At the end the tool prints the samples, the
leader's changes, the samples the follower trails within a tick's frames in, and the
samples out of step, with the longest out-of-step stretch (from its first
sample to the first in-step one, or to the run's end) and the widest gap
among them in dB.

The heads are the pair of the declaration's root of the port, composed:
the two cameras its value connection joins, the leader's `gain` into the
follower's `gain_in`, else the port's first two camera links (a pair a
declared gain locks). Each head is at the address the solve settles for
its link (the port laws' `addresses`), the gain's dB step is the
leader's capture gain factor and the rate is the one the solve settles.
`--leader` and `--follower` replace the capture node addresses. The nodes
are the host's V4L2 subdevices (`Heads`).
"""

from __future__ import annotations

import argparse
import dataclasses
import math
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from nxs._generated_constants import NxsMap
from nxs._libnxs_root import TICK_US
from nxs.camera import PortView, settled

#: The rate a port runs at when its composition settles none.
DEFAULT_FPS = 30.0
#: A bare head's capture node control that holds its gain.
NODE_GAIN = "gain"
#: The facts' law of a sensor's analog gain, which a pair's two heads share.
GAIN_LAW = "gain_reg_per_db"


@dataclasses.dataclass(frozen=True)
class Pair:
    """The heads of a synced pair that follows its leader: the two links,
    each head's address on the port's bus, and the gain one step is, in dB.
    `mapped` heads are pods: the addresses are their camera maps and the
    gain is the GAIN row in millidecibels. Otherwise they are the heads'
    capture nodes and the kernel driver's gain control."""

    leader: str
    follower: str
    leader_addr: int
    follower_addr: int
    db_per_step: float
    mapped: bool = False


@dataclasses.dataclass(frozen=True)
class Sample:
    """Both heads' gain control values, `t` seconds into the run."""

    t: float
    slot: int
    leader: int
    follower: int


@dataclasses.dataclass(frozen=True)
class Run:
    """What a run saw: the samples it took, the frames it skipped, and the
    second it ended at."""

    samples: Tuple[Sample, ...]
    skipped: int
    ended: float


@dataclasses.dataclass(frozen=True)
class Summary:
    """A run's figures: samples, skipped frames, the leader's changes, the
    samples the follower trails the leader within a tick's frames in, and the samples
    out of step with the longest stretch of them in ms and the widest gap
    among them in dB."""

    samples: int
    skipped: int
    changes: int
    behind: int
    out_of_step: int
    after_gaps: int
    longest_out_of_step_ms: float
    max_out_of_step_db: float


class Heads:
    """The gain of a port's heads by address, read only, where the follower
    reaches them: behind pods (`mapped`) the gain row of the camera door at
    the address, the bus opened through the library at the first read and
    the row found once; on bare heads the gain control of the capture node
    at the address (`nxs.host.capture_node`). Each is kept until `close`, and
    so is the bus, which also gives the lock every tool run shares
    (`acquire_now`)."""

    def __init__(self, bus: str, mapped: bool = False) -> None:
        self._bus = bus
        self._mapped = mapped
        self._handle = None
        self._nodes: Dict[int, Any] = {}
        self._gain_rows: Dict[int, int] = {}

    def _node(self, addr: int):
        node = self._nodes.get(addr)
        if node is not None:
            return node
        if self._mapped:
            from nxs.personality._libnxs_map import Door, find_row

            node = Door(self._opened(), addr)
            index = find_row(node.rows(), NxsMap.ParamId.GAIN_MDB)
            if index is None:
                node.close()
                raise OSError(f"the camera door @{addr:#04x} serves no gain row")
            self._gain_rows[addr] = index
        else:
            from nxs.host import capture_node

            path = capture_node.find_subdev(self._bus, addr)
            if path is None:
                raise LookupError(f"no capture node is bound at {addr:#04x} on {self._bus}: the booted overlay "
                                  f"names none there, or its driver did not probe")
            node = capture_node.Subdev(path)
        self._nodes[addr] = node
        return node

    def acquire_now(self) -> bool:
        """Whether this run holds the bus's lock every tool run shares (`nxs_bus_lock`), taken in one attempt;
        False while another run holds it."""
        try:
            self._opened().lock(0.0)
        except OSError:
            return False

        return True

    def release(self) -> None:
        """Give the bus's lock back."""
        self._opened().unlock()

    def get(self, addr: int) -> Optional[int]:
        """The gain the head at `addr` holds: behind a pod its live cell, read
        once, since the wire is idle while the host reads (ADR 0039)."""
        node = self._node(addr)
        if not self._mapped:
            return int(node.get(NODE_GAIN))
        return int.from_bytes(node.read(node.cell_reg("live", self._gain_rows[addr]), 4), "little")

    def close(self) -> None:
        for node in self._nodes.values():
            node.close()
        self._nodes.clear()
        self._gain_rows.clear()
        if self._handle is not None:
            self._handle.close()
            self._handle = None

    def _opened(self):
        """The bus through the library, opened at the first need."""
        from nxs import _libnxs

        if self._handle is None:
            self._handle = _libnxs.Bus.open(self._bus)

        return self._handle


def plan_for(composed) -> Tuple[Pair, Optional[str], float]:
    """The heads of the followed pair of the root `composed` holds (`roots.Composed`, read through
    the view it was composed from), the bus of the root's connector and the rate the solve settles
    the leader at. SystemExit for a port with no pair the tool samples."""
    view = composed.view
    port = PortView.of(view)
    lead, follow = _pair(view, port)
    heads = [int(_settled(composed, link)[settled.ADDRESS]) for link in (lead, follow)]
    laws = port.camera_laws(lead.name)
    _refuse(lead, follow, heads, laws)
    plan = Pair(leader=lead.name, follower=follow.name, leader_addr=heads[0], follower_addr=heads[1],
                db_per_step=1.0 / int((laws.facts().raw("capture") or {}).get("gain", {}).get("factor", 1)))
    rate = int(_settled(composed, lead).get(settled.RATE_MFPS, 0)) / 1000.0
    owner = view.node(view.root.owner).description.laws
    return plan, owner.bus(view.root.port), float(rate or DEFAULT_FPS)


def _pair(view, port: PortView) -> Tuple[Any, Any]:
    """The leader's and the follower's links: the cameras the declaration's value connection joins,
    else the port's first two camera links. SystemExit for a port of fewer."""
    cameras = {link.camera.node: link for link in port.links if link.camera is not None}
    joined = [(cameras[edge.source[0]], cameras[edge.target[0]]) for edge in view.graph.value_connections
              if edge.source[0] in cameras and edge.target[0] in cameras]
    pair = joined[0] if joined else tuple(cameras.values())[:2]
    if len(pair) < 2:
        raise SystemExit(f"gainpair: {view.root.name} runs no pair")
    return pair


def _settled(composed, link) -> Dict[str, Any]:
    """What the solve settled for link `link`, at its camera's end."""
    return dict(composed.attributes.get(link.camera.node, {}).get(link.camera.port, {}))


def _refuse(lead, follow, heads: List[int], laws) -> None:
    """SystemExit for a pair whose gains do not follow as one: two sensor kinds, each with its own
    gain register; heads at one address, where a write to the follower reaches the leader; a
    sensor with no gain law; an NXS Pod beside a bare head, whose gains take two NXS Pods."""
    kind = lead.camera.description.identity.compatible
    if follow.camera.description.identity.compatible != kind:
        raise SystemExit(f"gainpair: links {lead.name} and {follow.name} run two sensor kinds, "
                         f"each with its own gain register and law")
    if heads[0] == heads[1]:
        raise SystemExit(f"gainpair: both heads answer at {heads[0]:#04x}, so a write to link "
                         f"{follow.name}'s head reaches link {lead.name}'s")
    if laws is None or laws.facts().limits.get(GAIN_LAW) is None:
        raise SystemExit(f"gainpair: {kind} states no analog gain law")
    if (lead.pod is None) != (follow.pod is None):
        pod, bare = sorted((lead, follow), key=lambda link: link.pod is None)
        raise SystemExit(f"gainpair: link {pod.name}'s head is behind an NXS Pod and link {bare.name}'s "
                         f"is not, so their gains take two NXS Pods")


def _declared(name: str):
    """The root `name` of the declaration at the default path, composed (`roots.compose`).
    SystemExit for a declaration that does not load, a port it does not declare and a root that
    does not compose."""
    from nxs import roots
    from nxs.blocks import Refused
    from nxs.suite import default_config_path, schema

    path = default_config_path()
    try:
        rig = schema.load(path)
        root = next((root for root in rig.roots if root.name == name), None)
        if root is None:
            raise SystemExit(f"gainpair: {path} declares no port {name}")
        return roots.compose(rig.graph, root)
    except (schema.DeclarationError, Refused) as exc:
        raise SystemExit(f"gainpair: {exc}") from exc


def _read_pair(controls, plan: Pair) -> Optional[Tuple[int, int]]:
    """Both heads' gain in one hold of the bus lock (`Heads.acquire_now`); None for a frame another run holds
    the bus in."""
    if not controls.acquire_now():
        return None
    try:
        return controls.get(plan.leader_addr), controls.get(plan.follower_addr)
    finally:
        controls.release()


def change_line(taken: Sample, plan: Pair) -> str:
    """`t=12.345 A=21.4dB B=21.4dB`: both heads' gain at a sample."""
    return (f"t={taken.t:.3f} {plan.leader}={taken.leader * plan.db_per_step:.1f}dB "
            f"{plan.follower}={taken.follower * plan.db_per_step:.1f}dB")


def sample(controls, plan: Pair, period_s: float, seconds: float,
           clock: Callable[[], float] = time.monotonic,
           sleep: Callable[[float], None] = time.sleep,
           out: Callable[[str], None] = print) -> Run:
    """Sample both heads once a `period_s` on the monotonic `clock` for
    `seconds` (a slot a read overran is skipped, never made up), printing a
    `change_line` to `out` whenever either head's gain changes. Ctrl+C ends
    the run early. OSError: a capture node's."""
    start = due = clock()
    samples: List[Sample] = []
    skipped = slot = 0
    shown: Optional[Tuple[int, int]] = None
    try:
        while (now := clock()) - start < seconds:
            got = _read_pair(controls, plan)
            if got is None:
                skipped += 1
            else:
                samples.append(Sample(now - start, slot, *got))
                if got != shown:
                    out(change_line(samples[-1], plan))
                    shown = got
            due += period_s
            slot += 1
            now = clock()
            if due < now:
                missed = math.ceil((now - due) / period_s)
                due += missed * period_s
                slot += missed
            sleep(due - now)
    except KeyboardInterrupt:
        pass
    return Run(tuple(samples), skipped, clock() - start)


def lag_frames(fps: float) -> int:
    """The frames a follower may run behind its leader: the executor copies
    the leader's gain into the follower's door once a tick (`TICK_US`), so at
    `fps` a change reaches the follower within that many frames."""
    return max(1, math.ceil(TICK_US * fps / 1e6))


def summarize(run: Run, plan: Pair, lag: int = 1) -> Summary:
    """The run's figures. A sample is in step when the follower holds the
    leader's gain; behind when it holds the leader's gain of one of the `lag`
    samples before it, in slots with no skipped frame between; out of step
    when it holds neither and those slots are all there, or the run began
    within them. After a skipped slot within that reach a sample that differs
    from its leader is not judged (a missing frame's leader gain is unknown)
    and counted apart. An out-of-step stretch lasts from its first sample to
    the first in-step one, or to the run's end."""
    changes = behind = out_of_step = after_gaps = widest = 0
    longest = 0.0
    since: Optional[float] = None
    samples = run.samples
    for i, s in enumerate(samples):
        if i > 0 and s.leader != samples[i - 1].leader:
            changes += 1
        if s.follower != s.leader:
            trails = _trails(samples, i, lag)
            if trails:
                behind += 1
            elif trails is None:
                after_gaps += 1
                continue
            else:
                out_of_step += 1
                widest = max(widest, abs(s.leader - s.follower))
                since = s.t if since is None else since
                continue
        if since is not None:
            longest = max(longest, s.t - since)
            since = None
    if since is not None:
        longest = max(longest, run.ended - since)
    return Summary(samples=len(run.samples), skipped=run.skipped, changes=changes,
                   behind=behind, out_of_step=out_of_step, after_gaps=after_gaps,
                   longest_out_of_step_ms=longest * 1000.0,
                   max_out_of_step_db=widest * plan.db_per_step)


def _trails(samples: Tuple[Sample, ...], i: int, lag: int) -> Optional[bool]:
    """Whether sample `i`'s follower holds the leader's gain of one of the
    `lag` samples before it, in slots with no skipped frame between: True
    when it does, None when it does not and a skipped slot cut that reach,
    False otherwise."""
    reach: List[Sample] = []
    gap = False
    j = i - 1
    while j >= 0 and len(reach) < lag:
        if samples[j].slot != samples[j + 1].slot - 1:
            gap = True
            break
        reach.append(samples[j])
        j -= 1
    if any(w.leader == samples[i].follower for w in reach):
        return True
    return None if gap else False


def summary_line(summary: Summary, plan: Pair) -> str:
    """`summary: 1797 samples, 3 skipped, A changed 24 times, B behind within
    the tick 22 times, out of step 0 samples (longest 0.0 ms, max 0.0 dB)`."""
    changed = "time" if summary.changes == 1 else "times"
    behind = "time" if summary.behind == 1 else "times"
    out = "sample" if summary.out_of_step == 1 else "samples"
    return (f"summary: {summary.samples} samples, {summary.skipped} skipped, "
            f"{plan.leader} changed {summary.changes} {changed}, "
            f"{plan.follower} behind within the tick {summary.behind} {behind}, "
            f"out of step {summary.out_of_step} {out} "
            f"(longest {summary.longest_out_of_step_ms:.1f} ms, "
            f"max {summary.max_out_of_step_db:.1f} dB)"
            + (f", {summary.after_gaps} after skipped slots not judged" if summary.after_gaps else ""))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gainpair", description="Sample a synced pair's two gains once a frame.")
    parser.add_argument("port", help="the camera port, as the declaration names it (cam0)")
    parser.add_argument("--seconds", type=float, default=60.0, help="how long to sample (60)")
    parser.add_argument("--bus", help="the port's I2C bus (the port's own)")
    parser.add_argument("--leader", type=lambda s: int(s, 0),
                        help="the leading head's capture node address (0x33)")
    parser.add_argument("--follower", type=lambda s: int(s, 0),
                        help="the following head's capture node address (0x35)")
    args = parser.parse_args(argv)

    plan, bus_path, fps = plan_for(_declared(args.port))
    plan = dataclasses.replace(
        plan,
        leader_addr=plan.leader_addr if args.leader is None else args.leader,
        follower_addr=plan.follower_addr if args.follower is None else args.follower)
    print(f"sampling {args.port}: {plan.leader} at {plan.leader_addr:#04x}, "
          f"{plan.follower} at {plan.follower_addr:#04x}, "
          f"{fps:g} fps for {args.seconds:g} s")
    controls = Heads(args.bus or bus_path, mapped=plan.mapped)
    try:
        run = sample(controls, plan, 1.0 / fps, args.seconds)
    except (LookupError, OSError) as exc:
        raise SystemExit(f"gainpair: {exc.filename}: {exc.strerror}" if isinstance(exc, OSError)
                         and exc.filename else f"gainpair: {exc}") from exc
    finally:
        controls.close()
    print(summary_line(summarize(run, plan, lag_frames(fps)), plan))
    return 0


if __name__ == "__main__":
    sys.exit(main())
