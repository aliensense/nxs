#!/usr/bin/env python3
# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""mapspike: the pod bus under the host's commits at frame rate (R-10.13).
A bench tool beside `nxs`, not one of its commands. Once a frame period it
commits each pod's exposure and gain rows at its camera door as the kernel
driver does, the exposure and the gain moving inside the ranges the camera
door serves. It reads `STATE` and `DESCRIPTOR_EPOCH` in one read, since a
`COMMIT` written while `BUSY` or `INERT` is ignored and an epoch that moved
names other rows, writes the rows' `STAGED` cells, adjacent rows in one
write, reads the `RUN_MS` the door painted for the staged set, writes
`COMMIT` 1, sends nothing for `RUN_MS` and reads `STATE` once, before any
other transaction, the other pod's commit included. A transaction the camera door does not acknowledge
is a collision: the host holds the wire, so it counts against the head.
Once a second the spike reads the pod's pod door at its own alias, to show
the pod answers throughout. The run ends with the counts the gate judges:
commits, transactions not acknowledged, commits that failed or that the
door was too busy to take, applies that ended `FAULT` or stayed `BUSY` past
their bound, each commit's apply latency from its write to `READY`, and the
pod door's reads.
"""

from __future__ import annotations

import argparse
import dataclasses
import errno
import sys
import time
from typing import Callable, Dict, List, Optional, Tuple

from nxs import _libnxs
from nxs._generated_constants import NxsMap
from nxs.personality._libnxs_map import STATES, Door, find_row, identity_fact

MAP = NxsMap.MapReg
STATE_READY, STATE_BUSY, STATE_FAULT = (NxsMap.MapState.READY, NxsMap.MapState.BUSY,
                                        NxsMap.MapState.FAULT)
#: The errnos a transaction the camera door did not acknowledge comes back with.
#: EREMOTEIO is Linux's; a workstation's errno module lacks it.
BUSY_ERRNOS = {getattr(errno, "EREMOTEIO", 121), errno.ENXIO, errno.EIO, errno.EAGAIN, errno.ETIMEDOUT}


@dataclasses.dataclass(frozen=True)
class Head:
    """One pod's two aliases on the port's bus, its exposure and gain rows,
    the `STAGED` cell of row 0 and the epoch the rows were read at, and the
    ranges the camera door serves for them."""

    link: str
    map_addr: int
    camera_map_addr: int
    exposure_row: int
    gain_row: int
    staged_base: int
    epoch: int
    exposure_min_us: int
    exposure_max_us: int
    gain_min_mdb: int
    gain_max_mdb: int
    gain_step_mdb: int


@dataclasses.dataclass
class Counts:
    commits: int = 0
    naks: int = 0
    failed: int = 0
    faults: int = 0
    skipped: int = 0
    map_reads: int = 0
    map_errors: int = 0
    latencies_ms: List[float] = dataclasses.field(default_factory=list)


def read_head(bus, link: str, map_addr: int, camera_map_addr: int) -> Head:
    """The camera door's identity, rows and ranges, refused when no camera
    door answers there or it serves no exposure or gain row."""
    with Door(bus, camera_map_addr) as door:
        boot = door.header()
        fact = identity_fact(boot["id"], boot["release"])
        if fact is not None:
            raise SystemExit(f"mapspike: link {link}: no camera door at {camera_map_addr:#04x} ({fact})")
        if boot["state"] == NxsMap.MapState.INERT:
            raise SystemExit(f"mapspike: link {link}: the camera door is INERT; bring the port up first")
        rows = door.rows()
        exposure = find_row(rows, NxsMap.ParamId.EXPOSURE_US)
        gain = find_row(rows, NxsMap.ParamId.GAIN_MDB)
        if exposure is None or gain is None:
            raise SystemExit(f"mapspike: link {link}: the camera door serves no exposure or gain row")
        cells = door.cells(rows)
        staged, epoch = door.cell_reg("staged", 0), door.u8(MAP.DESCRIPTOR_EPOCH)
    return Head(link, map_addr, camera_map_addr, exposure, gain, staged, epoch, cells[exposure]["min"],
                cells[exposure]["max"], cells[gain]["min"], cells[gain]["max"], cells[gain]["step"])


def write(bus, head: Head, register: int, payload: bytes, counts: Counts) -> bool:
    """One write of the commit, the staging or `COMMIT`; False when the door
    did not take it, which counts the commit failed."""
    try:
        bus.write(head.camera_map_addr, register.to_bytes(2, "big") + payload)
    except OSError as exc:
        if exc.errno not in BUSY_ERRNOS:
            raise
        counts.naks += 1
        counts.failed += 1
        return False
    return True


def read_state(bus, head: Head, counts: Counts, epoch: bool = False) -> int:
    """`STATE` as the driver reads it, once, with `DESCRIPTOR_EPOCH` in the
    same read when `epoch`: a NAK and a value outside the four count as
    BUSY, and the NAK against the head; an epoch other than the head's
    counts as BUSY too, since the indices may name other rows."""
    pointer = int(MAP.STATE).to_bytes(2, "big")
    length = MAP.DESCRIPTOR_EPOCH - MAP.STATE + 1 if epoch else 1
    try:
        cells = bus.read(head.camera_map_addr, pointer, length)
    except OSError as exc:
        if exc.errno not in BUSY_ERRNOS:
            raise
        counts.naks += 1
        return STATE_BUSY
    if epoch and cells[-1] != head.epoch:
        return STATE_BUSY
    return cells[0] if cells[0] in STATES else STATE_BUSY


def stagings(head: Head, staged: Dict[int, int]) -> List[Tuple[int, bytes]]:
    """The `STAGED` writes of a commit: one per run of adjacent rows, each
    its first cell's register and the values back to back."""
    out: List[Tuple[int, bytes]] = []
    for row in sorted(staged):
        value = (int(staged[row]) & 0xFFFFFFFF).to_bytes(4, "little")
        if out and out[-1][0] + len(out[-1][1]) == head.staged_base + 4 * row:
            out[-1] = (out[-1][0], out[-1][1] + value)
        else:
            out.append((head.staged_base + 4 * row, value))
    return out


def painted_s(bus, head: Head, counts: Counts) -> float:
    """`RUN_MS` as the door painted it for the staged set, in seconds; 0
    when the read is cut, so the `STATE` read follows the commit at once."""
    pointer = int(MAP.RUN_MS).to_bytes(2, "big")
    try:
        return int.from_bytes(bus.read(head.camera_map_addr, pointer, 2), "little") / 1000
    except OSError as exc:
        if exc.errno not in BUSY_ERRNOS:
            raise
        counts.naks += 1
        return 0.0


def settle(bus, head: Head, counts: Counts, sleep: Callable[[float], None],
           painted_s: float) -> int:
    """`STATE` read once after `painted_s` of silence: BUSY then stands."""
    if painted_s:
        sleep(painted_s)
    return read_state(bus, head, counts)


def commit(bus, head: Head, staged: Dict[int, int], counts: Counts, clock: Callable[[], float],
           sleep: Callable[[float], None]) -> None:
    """One commit as the driver makes it: `STATE` and the epoch read once,
    the staging writes, `RUN_MS` read, `COMMIT` 1 written, nothing for
    `RUN_MS`, then `STATE` read once before any other transaction. A door
    BUSY or INERT before the write, or of another epoch, takes no commit
    and counts it failed; a staging write cut is discarded with `COMMIT` 2;
    an apply that ends other than READY counts a fault. The latency is the
    `COMMIT` write's to the door's READY."""
    if read_state(bus, head, counts, epoch=True) not in (STATE_READY, STATE_FAULT):
        counts.failed += 1
        return
    for register, payload in stagings(head, staged):
        if not write(bus, head, register, payload, counts):
            write(bus, head, MAP.COMMIT, bytes([NxsMap.COMMIT_DISCARD]), counts)
            return
    painted = painted_s(bus, head, counts)
    if not write(bus, head, MAP.COMMIT, bytes([NxsMap.COMMIT_APPLY]), counts):
        return
    counts.commits += 1
    start = clock()
    state = settle(bus, head, counts, sleep, painted)
    counts.latencies_ms.append((clock() - start) * 1000.0)
    if state != STATE_READY:
        counts.faults += 1


def frame_rows(head: Head, frame: int) -> Dict[int, int]:
    """The exposure and the gain `frame` commits to `head`, each running its range."""
    span = max(1, head.exposure_max_us - head.exposure_min_us)
    step = max(1, head.gain_step_mdb)
    steps = (head.gain_max_mdb - head.gain_min_mdb) // step + 1

    return {head.exposure_row: head.exposure_min_us + (frame * 37) % span,
            head.gain_row: head.gain_min_mdb + ((frame * 3) % steps) * step}


def read_pod_doors(bus, heads: List[Head], counts: Dict[str, Counts]) -> None:
    """One read of each pod's NXS Pod door, an error counted against its head."""
    for head in heads:
        counts[head.link].map_reads += 1
        try:
            bus.read(head.map_addr, bytes(2), 1)
        except OSError:
            counts[head.link].map_errors += 1


def locked(bus) -> bool:
    """Whether the bus's lock libnxs keeps was taken in one try: False while another process holds it."""
    try:
        bus.lock(0)
    except OSError as exc:
        if exc.errno != errno.EBUSY:
            raise
        return False
    return True


def run(bus, heads: List[Head], period_s: float, seconds: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep) -> Dict[str, Counts]:
    """Commit to every head once a `period_s` for `seconds`, the exposure and
    the gain running their ranges, each commit's apply waited out before the
    next transaction, and the pod door read once a second. Each frame takes
    the bus's lock in one try and frees it after its transactions; a frame
    whose lock another process holds sends nothing and counts skipped."""
    counts = {h.link: Counts() for h in heads}
    start = due = clock()
    frame = 0
    last_map = start
    while (now := clock()) - start < seconds:
        if not locked(bus):
            for c in counts.values():
                c.skipped += 1
        else:
            try:
                for head in heads:
                    commit(bus, head, frame_rows(head, frame), counts[head.link], clock, sleep)
                if now - last_map >= 1.0:
                    last_map = now
                    read_pod_doors(bus, heads, counts)
            finally:
                bus.unlock()
        frame += 1
        due += period_s
        now = clock()
        if due < now:
            due += ((now - due) // period_s + 1) * period_s
        sleep(due - now)
    return counts


def verdict(c: Counts) -> Tuple[bool, str]:
    """R-10.13 on one head: no transaction unacknowledged, no failed commit,
    no fault, every pod door read answered."""
    lat = sorted(c.latencies_ms) or [0.0]
    p50, worst = lat[len(lat) // 2], lat[-1]
    ok = c.commits > 0 and c.naks == 0 and c.failed == 0 and c.faults == 0 and c.map_errors == 0
    return ok, (f"{c.commits} commits, {c.naks} not acknowledged, "
                f"{c.failed} failed, {c.faults} faults, {c.skipped} skipped, "
                f"apply {p50:.1f} ms p50 / {worst:.1f} ms max, NXS Pod door reads {c.map_reads - c.map_errors}"
                f"/{c.map_reads}")


def _composed(name: str):
    """The root `name` of the declaration at the default path, composed (`roots.compose`);
    SystemExit for a declaration that does not load or compose, or that declares no such port."""
    from nxs import roots
    from nxs.blocks import Refused
    from nxs.suite import default_config_path, schema

    path = default_config_path()
    try:
        rig = schema.load(path)
        return roots.compose(rig.graph, _root(rig, name, path))
    except (schema.DeclarationError, Refused) as exc:
        raise SystemExit(f"mapspike: {exc}") from exc


def _root(rig, name: str, path: str):
    """The root of `rig` named `name`; SystemExit naming the declaration at `path` for none."""
    found = {root.name: root for root in rig.roots}.get(name)
    if found is None:
        raise SystemExit(f"mapspike: {path} declares no port {name}")
    return found


def _pods(name: str, wanted: Optional[List[str]]) -> Tuple[List[Tuple[str, int, int]], Optional[str]]:
    """The NXS Pod links of the root `name`, those `wanted` names where given, each as its name, the
    NXS Pod door the port laws give (`PortLaws.addresses`) and the camera door the solve settles;
    and the bus of the root's connector. SystemExit for a root with none."""
    from nxs.camera import PortView, settled
    from nxs.camera.lone import LoneHead

    composed = _composed(name)
    view = composed.view
    port = PortView.of(view)
    # The port laws of the block the root's connector takes: the NXS Hub's, else a lone head's.
    laws = port.nxs_hub.laws if port.nxs_hub is not None else LoneHead()
    pods = [(link.name, int(laws.addresses(port, link.name).pod),
             int(composed.attributes[link.pod.node][link.pod.port][settled.DOOR]))
            for link in port.links if link.pod is not None and (not wanted or link.name in wanted)]
    if not pods:
        raise SystemExit(f"mapspike: {name} has no NXS Pod link to commit to")
    return pods, view.node(view.root.owner).description.laws.bus(view.root.port)


def _spike(bus, args, pods: List[Tuple[str, int, int]]) -> Dict[str, Counts]:
    """Each pod's camera door read and shown, then the run's counts by link."""
    heads = [read_head(bus, link, alias, door) for link, alias, door in pods]
    for h in heads:
        print(f"{args.port}/{h.link}: camera door at {h.camera_map_addr:#04x}, NXS Pod door at {h.map_addr:#04x}, "
              f"exposure {h.exposure_min_us}..{h.exposure_max_us} us, "
              f"gain {h.gain_min_mdb}..{h.gain_max_mdb} mdB")
    print(f"committing at {args.fps:g} fps for {args.seconds:g} s")
    return run(bus, heads, 1.0 / args.fps, args.seconds)


def _fact(exc: OSError) -> str:
    """A bus error by its device; a camera door's refusal is its own sentence."""
    return f"{exc.filename}: {exc.strerror}" if exc.strerror else str(exc)


def _judged(port: str, link: str, c: Counts) -> bool:
    """Print link `link`'s counts with its verdict; whether it passed."""
    ok, line = verdict(c)
    print(f"{port}/{link}: {line}: {'pass' if ok else 'FAIL'}")
    return ok


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="mapspike",
                                     description="Commit at each NXS Pod's camera door once a frame.")
    parser.add_argument("port", help="the camera port, as the declaration names it (cam0)")
    parser.add_argument("--fps", type=float, default=50.0, help="commits per second per head (50)")
    parser.add_argument("--seconds", type=float, default=60.0, help="how long to run (60)")
    parser.add_argument("--link", action="append", help="a link to commit to (every NXS Pod link)")
    parser.add_argument("--bus", help="the port's I2C bus (the port's own)")
    args = parser.parse_args(argv)

    pods, bus_path = _pods(args.port, args.link)
    bus = _libnxs.Bus.open(args.bus or bus_path)
    try:
        counts = _spike(bus, args, pods)
    except OSError as exc:
        raise SystemExit(f"mapspike: {_fact(exc)}") from exc
    finally:
        bus.close()
    return int(not all([_judged(args.port, link, c) for link, c in counts.items()]))


if __name__ == "__main__":
    sys.exit(main())
