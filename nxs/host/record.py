# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The one writer of a link's capture record, the `key=value` file a frame library opens the link's session
with, and the path a reader finds it at.

A record's lines have four sources. The capture stack's numbering (`camera_id`) is what the host's `up` read
and hands the writer, with the capture node a V4L2 session opens. The mode, the rate and the bus, graph and
camera names are the `HostSolved`'s: the place's settled mode as a row of the port's capture table, its rate,
and the entry's names. The host's own lines are its package's `frames.record`, and the subdevice is the one
the package's machine registers at the stream's address. The image's lines and the camera's exposure and gain ranges are the camera's, read
from the link's camera description. What a set of `auto_exposure=off` holds is the port's file of holds
beside its records (`holding`), which every write renders, so a bring-up keeps it and a set writes the
record again (`again`). What else a run changed (a pair's lock, a test pattern, the capture stack's run) is
handed by the program that changed it. What a root whose frame sync
paces its port hands each link whose head takes the pulse (`paced`): the trigger frame and the timing facts
from the camera's laws, and a synced pair's part in its gain. A link whose head takes no pulse free-runs,
and its record is a free-running link's. In free run the declared gain and exposure hold each link of a port
the host owns, as a set holds them (`parts`). The records' locks are also the loops a host's frame library
runs (`loops`)."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Tuple

from nxs import blocks, store
from nxs.host import template
from nxs.host.capture_node import VIDEO4LINUX, find_subdev

if TYPE_CHECKING:
    from nxs.host.package import HostPackage
    from nxs.host.solved import HostSolved
    from nxs.host.table import CaptureMode

#: The state store's directory of the capture records, beside the port's graph image.
CAPTURE_DIR = "capture"
#: The record's key for its own path, which a host's exposure loop reads at each step, and the key of the
#: package's `frames.record` that says whether the record names it.
RECORD = "record"
#: The hole of a package's record line that names the state store, and the one that names the link's capture
#: id.
STATE, CAMERA_ID = "state", "camera_id"
#: The keys of what a set holds: the exposure in us and the gain in dB.
HELD_EXPOSURE_US, HELD_GAIN_DB = "exposure_us", "gain_db"
#: A link's part in a synced pair: its loop's lock follows the other link's gain, holds a declared one, or
#: leads the pair with no lock.
FOLLOWER, LOCKED, LEADER = "follower", "locked", "leader"
#: The keys of a synced pair's timing: the trigger frame the capture stack's duration takes, the chart's
#: timing facts a frame consumer stamps by, and the exposure the pulse pins.
FRAME_NS, READOUT_DELAY_NS, EXPOSURE_OFFSET_NS, PINNED_US = ("frame_ns", "readout_delay_ns", "exposure_offset_ns",
                                                            "exposure_us")
#: The timing's key of the rate in mfps the port's frame sync paces, the record's rate on every pulsed link of it.
PACED_MFPS = "paced_mfps"
#: The record's key for the sensor test pattern a `set` started.
TEST_PATTERN = "test_pattern"
#: The record's key for the capture stack's run that numbered the link's id: a frame library refuses an id
#: another run numbered.
CAPTURE_RUN = "capture_run"
#: The record's key for the capture node a V4L2 session opens, `/dev/video<N>`.
CAPTURE_NODE = "capture_node"
#: The record's line of a port the host does not own: the host writes neither the exposure nor the gain.
PASSIVE = "passive=1"
#: A test pattern's codes that turn it off, as the set records them.
PATTERN_OFF = ("", "0")
#: Nanoseconds in a second.
NS_PER_S = 1_000_000_000
#: The ports of a synced pair's gain connection: the leader's gain into the follower's.
GAIN, GAIN_IN = "gain", "gain_in"
#: The suffix of a port's file beside its records that holds each link whose loop a set of `auto_exposure=off`
#: holds off, with the values its record holds: `<port>.held`.
HELD = ".held"


def write(package: HostPackage, solved: HostSolved, link: str, camera_id: int, held: Mapping[str, float] | None = None,
          lock: str | None = None, gain_db: float | None = None, pattern: str | None = None,
          run: str | None = None, timing: Mapping[str, int] | None = None, node: str | None = None) -> Path | None:
    """Write the capture record of `link` of the port `solved` reads, as the capture stack numbers it
    (`camera_id`), staged and renamed over the old one so a reader sees a whole record. `held` is what a free
    run's declared gain and exposure hold, under the port's file of holds, which wins where it names the link
    (`holding`), so a set's value stays through a bring-up until the next compose ends it, `lock`
    the link's part in a pair (`FOLLOWER`, `LOCKED` at `gain_db`, `LEADER`), with the host's lines of a part
    (`frames.pair`), `pattern` the test pattern a set started, `run` the capture stack's run and `timing` a
    synced pair's timing, whose pinned exposure is the window, none where it pins none. `node` is the capture
    node a V4L2 session opens (`CAPTURE_NODE`). The record's path; None, and no record, where the port carries
    no such link or its table no row of the link's mode. It runs under the records' lock (`_holds_locked`), so a
    set that writes the record again in another process, staged at the same name, waits for it."""
    with _holds_locked():
        return _write(package, solved, link, camera_id, held=held, lock=lock, gain_db=gain_db, pattern=pattern,
                      run=run, timing=timing, node=node)


def _write(package: HostPackage, solved: HostSolved, link: str, camera_id: int, held: Mapping[str, float] | None = None,
           lock: str | None = None, gain_db: float | None = None, pattern: str | None = None,
           run: str | None = None, timing: Mapping[str, int] | None = None, node: str | None = None) -> Path | None:
    """`write`, under the records' lock."""
    found = _link_row(solved, link)
    if found is None:
        return None
    place, index, row = found
    target = path(solved.port, link)
    stood = holding(solved.port, link)
    held = stood if stood is not None else held
    fps, rate = _rate(solved, place, row, (timing or {}).get(PACED_MFPS))
    window = _window_lines(solved, row, fps, held, timing)
    camera = _camera(solved, place)
    lines = [f"camera_id={int(camera_id)}", *_node(node), f"sensor_mode={index}", f"width={row.width}",
             f"height={row.height}"]
    lines += _own(package, camera_id) + rate + _timing(timing) + window + _image(camera, row.bit_depth)
    lines += _names(package, solved, place, link) + _ranges(camera, windowed=bool(window))
    lines += _part(held, lock, gain_db) + (_pair(package) if lock is not None else []) + _pattern(pattern)
    lines += _tail(package, target, run)
    store.ensure_dir(target.parent)
    _replace(target, ("\n".join(lines) + "\n").encode())

    return target


def again(package: HostPackage, solved: HostSolved, link: str) -> Path | None:
    """The capture record of `link` written again from the port `solved` reads, the image the port runs, with
    what a set holds now (`holding`). Its capture id, capture node, capture stack's run and test pattern are the
    standing record's, and its part in a pair the port's (`HostSolved.paced`). None, with nothing written, where
    no record stands. It runs under the records' lock (`_holds_locked`), so the record renders the hold that
    stands when it is written."""
    with _holds_locked():
        return _again(package, solved, link)


def _again(package: HostPackage, solved: HostSolved, link: str) -> Path | None:
    """`again`, under the records' lock."""
    try:
        standing = dict(line.split("=", 1) for line in path(solved.port, link).read_text().splitlines() if "=" in line)
    except OSError:
        return None
    found = _link_row(solved, link)
    if found is None:
        return None

    return _write(package, solved, link, int(standing["camera_id"]), pattern=standing.get(TEST_PATTERN),
                  run=standing.get(CAPTURE_RUN), node=standing.get(CAPTURE_NODE), **solved.paced.get(found[0], {}))


def holding(port: str, link: str) -> Dict[str, float] | None:
    """What link `link` of `port`'s record holds while a set holds its loop off: the exposure in us and the
    gain in dB (`HELD_EXPOSURE_US`, `HELD_GAIN_DB`), empty where the record holds the lock alone. None while
    the loop runs free."""
    found = holds(port).get(str(link))

    return None if found is None else {str(key): float(value) for key, value in found.items()}


def hold(port: str, link: str, values: Mapping[str, float] | None) -> None:
    """Hold link `link` of `port`'s loop off at `values` (`holding`), or free it for None. The port's file is
    changed under the records' lock (`_holds_locked`) and written whole by the store's writer, so two sets at
    once keep both holds, and removed where it holds no link."""
    with _holds_locked():
        found = holds(port)
        if values is None:
            found.pop(str(link), None)
        else:
            found[str(link)] = {str(key): float(value) for key, value in values.items()}
        _held_written(port, found)


def move(port: str, link: str, key: str, value: float,
         declared: Mapping[str, float] | None = None) -> Dict[str, float] | None:
    """Move the one value `key` link `link` of `port` is held at to `value`, under the records' lock
    (`_holds_locked`), so a set of the other value in another process keeps its move: the values the link is
    held at now. A link no set holds is held at `declared`, what a free run's declared gain and exposure hold
    there (`parts`), with the value moved. None, with nothing written, where the link is held at no values
    (`holding`) and nothing is declared."""
    with _holds_locked():
        found = holds(port)
        standing = found.get(str(link)) or declared
        if not standing:
            return None
        found[str(link)] = {str(name): float(held) for name, held in {**standing, str(key): value}.items()}
        _held_written(port, found)

    return {str(name): float(held) for name, held in found[str(link)].items()}


def held_ports() -> List[str]:
    """The ports where a set holds a link's loop off, by name."""
    return sorted(found.name[:-len(HELD)] for found in _records().glob(f"*{HELD}"))


def holds(port: str) -> Dict[str, Dict[str, float]]:
    """Each link the port's file of holds names, with its values; empty for no file and one that does not
    read."""
    try:
        found = json.loads((_records() / f"{port}{HELD}").read_text())
    except (OSError, ValueError):
        return {}

    return dict(found) if isinstance(found, dict) else {}


@contextlib.contextmanager
def _holds_locked():
    """The records' directory locked exclusive with `flock`, the next taker waiting for it: a change of a port's
    holds and a record written again run under it. The directory itself is locked, so no lock file is made,
    whose first open two processes would race."""
    fd = os.open(store.ensure_dir(_records()), os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _held_written(port: str, found: Mapping[str, Mapping[str, float]]) -> None:
    """The port's file of holds written whole as `found` by the store's writer (`store.write_store_file`), or
    removed where `found` holds no link."""
    target = _records() / f"{port}{HELD}"
    if not found:
        target.unlink(missing_ok=True)
        return
    store.write_store_file(target, json.dumps(found, sort_keys=True) + "\n")


def _link_row(solved: HostSolved, link: str) -> tuple[int, int, CaptureMode] | None:
    """The place of `link` on the port `solved` reads, and the index and row of its mode in the port's
    table; None where the port carries no such link or its table no row of the link's mode."""
    place = next((k for k, name in solved.links.items() if name == link), None)
    found = solved.mode(place) if place is not None else None
    return None if found is None else (place, *found)


def _window_lines(solved: HostSolved, row: CaptureMode, fps: float, held: Mapping[str, float] | None,
                  timing: Mapping[str, int] | None) -> List[str]:
    """The record's exposure window: a synced pair's pinned exposure, which the pulse sets whatever a set holds,
    else what a set holds, else none on a direct port or under a pulse that pins none, else the row's own at
    `fps`."""
    return _pinned(timing) or _held_window(held) or ([] if timing or solved.direct else _window(row, fps))


def _tail(package: HostPackage, target: Path, run: str | None) -> List[str]:
    """The record's last lines: its own path where the package's record names it, and the capture
    stack's run."""
    return ([f"{RECORD}={target}"] if package.record().get(RECORD) else []) + ([f"{CAPTURE_RUN}={run}"] if run else [])


def lay(solved: HostSolved) -> Path:
    """Lay the root's graph image the port's records name (`graph`), staged and renamed over the old one: its
    path."""
    target = graph(solved.port)
    store.ensure_dir(target.parent)
    _replace(target, solved.graph)

    return target


def path(port, link) -> Path:
    """The path of the capture record of `link` on `port`."""
    return _records() / f"{port}-{link}"


def graph(port) -> Path:
    """The graph image the port runs, which a session runs its camera's program in, beside the records."""
    return _records() / f"{port}.nxs"


def _records() -> Path:
    """The state store's directory of the capture records."""
    return store.state_dir() / CAPTURE_DIR


def _rate(solved: HostSolved, place: int, row: CaptureMode, paced: Optional[int] = None) -> tuple[float, List[str]]:
    """The rate the link runs in fps: the rate in mfps its port's frame sync paces (`paced`), else the one the
    root settled for its place, else its table row's own; and its lines as the capture stack's frame duration
    takes it, `fps_num` over `fps_den`, a fractional rate to the nearest thousandth."""
    settled = paced or solved.rate(place)
    fps = settled / 1000 if settled else float(row.default_fps if row.default_fps is not None else row.max_fps)
    held = Fraction(str(round(fps, 3))).limit_denominator(1000)

    return fps, [f"fps_num={held.numerator}", f"fps_den={held.denominator}"]


def _node(node: str | None) -> List[str]:
    """The capture node's line, none for no node."""
    return [] if node is None else [f"{CAPTURE_NODE}={node}"]


def _own(package: HostPackage, camera_id: int) -> List[str]:
    """The host's own lines, in its `frames.record`'s order, a `$state` hole the state store and a
    `$camera_id` hole the link's capture id."""
    values = {STATE: str(store.state_dir()), CAMERA_ID: str(int(camera_id))}
    return [f"{key}={template.render(str(value), values)}" for key, value in package.record().items() if key != RECORD]


def _replace(target: Path, data: bytes) -> None:
    """`data` at `target`, staged and renamed over the old file."""
    staged = target.with_name(target.name + ".tmp")
    staged.write_bytes(data)
    os.replace(staged, target)


def _timing(timing: Mapping[str, int] | None) -> List[str]:
    """A synced pair's lines after its rate: the trigger frame, then the chart's timing facts."""
    if not timing:
        return []
    lines = [f"{FRAME_NS}={int(timing[FRAME_NS])}"] if timing.get(FRAME_NS) is not None else []

    return lines + ["triggered=1"] + [f"{key}={int(timing[key])}" for key in (READOUT_DELAY_NS, EXPOSURE_OFFSET_NS)
                                      if timing.get(key) is not None]


def _pinned(timing: Mapping[str, int] | None) -> List[str]:
    """Both ends of the exposure's window at the exposure a synced pair's pulse pins; none for no pin."""
    pinned = (timing or {}).get(PINNED_US)
    return [] if pinned is None else [f"exposure_min_us={float(pinned):g}", f"exposure_max_us={float(pinned):g}"]


def _held_window(held: Mapping[str, float] | None) -> List[str]:
    """Both ends of the exposure's window at the exposure a set holds; none where it holds none."""
    exposure = (held or {}).get(HELD_EXPOSURE_US)
    if exposure is None:
        return []
    return [f"exposure_min_us={round(exposure)}", f"exposure_max_us={round(exposure)}"]


def _window(row: CaptureMode, fps: float) -> List[str]:
    """The exposure's window behind an NXS Hub: the table row's own range inside the frame of the rate the
    link runs, as the capture stack's source takes it."""
    ceiling = min(row.exposure_ceiling_us(), row.exposure_ceiling_us(fps))
    return [f"exposure_min_us={float(row.min_exp_us):g}", f"exposure_max_us={float(ceiling):g}"]


def _camera(solved: HostSolved, place: int) -> Any:
    """The description of the camera at the place, None where no block describes its compatible."""
    block = blocks.find(solved.placed[place].get("compatible", ""))
    return block.describe() if block is not None else None


def black_level(solved: HostSolved, place: int, bit_depth: int) -> int:
    """The black level of the sensor at the place at `bit_depth`, as its facts state it; 0 where they state
    none."""
    return _black(_camera(solved, place), bit_depth)


def _black(camera: Any, bit_depth: int) -> int:
    """The camera's sensor's black level at `bit_depth`, 0 where its facts state none."""
    facts = getattr(getattr(camera, "laws", None), "facts", None)
    black = ((facts().raw("program") or {}).get("blklevel") or {}).get(bit_depth) if facts is not None else None

    return int(black or 0)


def _image(camera: Any, bit_depth: int) -> List[str]:
    """The image's lines: the mode's bits a pixel and the sensor's black level at that depth."""
    black = _black(camera, bit_depth)

    return [f"bit_depth={int(bit_depth)}"] + ([f"black_level={black}"] if black else [])


def _names(package: HostPackage, solved: HostSolved, place: int, link: str) -> List[str]:
    """The port's bus on the machine, the graph image, the camera's node, the capture node the machine
    registers at the stream's address, where it registers one, and the image a passive node's head runs,
    laid beside the record, where its camera block runs one. A port the host does not own says `PASSIVE`
    and names no image."""
    bus = str(package.on_machine(solved.connector.bus))
    stream = next(stream for stream in solved.streams if stream.index == place)
    node = find_subdev(bus, int(stream.addr), str(package.on_machine(VIDEO4LINUX)))
    lines = [f"bus={bus}", f"graph={graph(solved.port)}", f"camera={solved.camera(place)}"]
    lines += [f"subdev={node}"] if node is not None else []
    if not solved.owned:
        return lines + [PASSIVE]
    if place not in solved.images:
        return lines
    image = path(solved.port, link).with_suffix(".nxs")
    store.ensure_dir(image.parent)
    _replace(image, solved.images[place])

    return lines + [f"image={image}"]


def _ranges(camera: Any, windowed: bool) -> List[str]:
    """The camera's exposure range in us, left out where the record states its own window, and its gain
    range in mdB, each in the row's own unit."""
    keys = ([] if windowed else [("exposure", "exposure_min_us", "exposure_max_us")]) + [
        ("gain", "gain_min_mdb", "gain_max_mdb")]
    lines = []
    for name, low, high in keys:
        row = camera.row(name) if camera is not None else None
        lines += [f"{low}={int(row.values[0])}", f"{high}={int(row.values[1])}"] if row is not None else []

    return lines


def _part(held: Mapping[str, float] | None, lock: str | None, gain_db: float | None) -> List[str]:
    """The link's part in a pair, or the lock of a link a set holds off with the gain it holds."""
    if lock == FOLLOWER:
        return ["ae_lock=1"]
    if lock == LOCKED:
        return ["ae_lock=1", f"gain_db={float(gain_db or 0.0):g}"]
    if held is None:
        return []
    gain = held.get(HELD_GAIN_DB)

    return ["ae_lock=1"] + ([f"gain_db={gain:g}"] if gain is not None else [])


def _pair(package: HostPackage) -> List[str]:
    """The host's lines of a link's part in a pair, in its `frames.pair`'s order."""
    return [f"{key}={value}" for key, value in package.pair().items()]


def _pattern(code: Optional[str]) -> List[str]:
    """The test pattern a set started, none where its code turns it off."""
    return [] if code is None or code.strip() in PATTERN_OFF else [f"{TEST_PATTERN}={code}"]


def paced(composed: Any, solved: HostSolved) -> Dict[int, Dict[str, Any]]:
    """What the root `composed` hands each stream place's record, by the place: a pulsed link's `timing` where
    its frame sync paces the port (`_timings`), and each link's part in its gain (`parts`)."""
    cameras = {place: (solved.camera(place), str(solved.placed.get(place, {}).get("compatible", "")))
               for place in solved.links}
    out = _timings(composed, solved)
    for place, part in parts(composed, cameras).items():
        out.setdefault(place, {}).update(part)

    return out


def _timings(composed: Any, solved: HostSolved) -> Dict[int, Dict[str, Any]]:
    """Each pulsed link's `timing` by its place, where the root `composed`'s frame sync paces the port (the
    root fact `sync_up`): its timing facts (`_timing_of`) with the rate the sync paces (`PACED_MFPS`). None
    for a place whose mode the port's table carries no row of, nor for a link whose head takes no pulse,
    which free-runs at the rate the root settled for it, and none in free run."""
    from nxs.camera import settled

    if not composed.facts.get(settled.SYNC_UP):
        return {}
    found = {place: link_facts(composed, solved.camera(place)) for place in solved.links}
    pulsed = [place for place in solved.links if found[place].get(settled.PULSED)]
    rate = next((int(found[place][settled.RATE_MFPS]) for place in pulsed), None)

    return {place: {"timing": {**_timing_of(solved, place, found[place]), **({PACED_MFPS: rate} if rate else {})}}
            for place in pulsed if solved.mode(place) is not None}


def parts(composed: Any, cameras: Mapping[int, tuple]) -> Dict[int, Dict[str, Any]]:
    """The part each stream place's link plays in its gain, by the place, as the root `composed` settles it:
    under its frame sync a synced pair's `lock` (`_locks`), in free run the gain and the exposure a declaration
    holds (`_held`) on a port the host owns (`_owned`). `cameras` gives each place's camera node and
    compatible."""
    from nxs.camera import settled

    found = _found(composed, cameras)
    if composed.facts.get(settled.SYNC_UP):
        return _locks(composed, cameras, found)

    return _held(found) if _owned(composed) else {}


def _found(composed: Any, cameras: Mapping[int, tuple]) -> Dict[int, Dict[str, Any]]:
    """The link facts of each place of `cameras` on the root `composed`."""
    return {place: dict(link_facts(composed, node)) for place, (node, _kind) in cameras.items()}


def _owned(composed: Any) -> bool:
    """Whether the host owns the port of the root `composed`. A port it does not own has records that say
    `PASSIVE`: the host writes neither the exposure nor the gain there, and they run no loop."""
    from nxs.camera import settled

    return int(composed.facts.get(settled.OWNED, 1)) != 0


def _held(found: Mapping[int, Mapping[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """What a declaration holds on each free-running link, by its place, from its link facts `found`: the
    declared gain and exposure, as a set holds them, where both are declared and the exposure is not 0, which
    holds none. A held link's record locks its loop with no line of a synced pair (`frames.pair`)."""
    from nxs.camera import settled

    return {place: {"held": {HELD_EXPOSURE_US: int(facts.get(settled.EXPOSURE_US, 0)),
                             HELD_GAIN_DB: int(facts[settled.GAIN_MDB]) / 1000}}
            for place, facts in found.items()
            if facts.get(settled.GAIN_MDB) is not None and facts.get(settled.EXPOSURE_US)}


def places(composed: Any) -> Dict[int, Any]:
    """The stream places of the root `composed` that compose writes a capture record for, by the place
    (`boot_table.Place`): each whose output carries a link's stream, as `HostSolved.links` names them. A
    link the composition leaves out carries none."""
    from nxs.host import boot_table
    from nxs.host.boot_records import NO_STREAM

    return {place.index: place for place in boot_table.places(composed)
            if place.vc is not None and int(place.vc) != NO_STREAM}


def loops(composed: Any, cameras: Mapping[int, tuple]) -> List[int]:
    """The places of `cameras` whose capture record leaves the frame library's exposure loop running, as
    `parts` judges the root `composed`: each whose link is neither a follower, nor locked, nor held, none on
    a port the host does not own, whose records say `PASSIVE`."""
    if not _owned(composed):
        return []
    found = parts(composed, cameras)

    return [place for place in cameras
            if found.get(place, {}).get("lock") not in (FOLLOWER, LOCKED) and "held" not in found.get(place, {})]


def looped(composed: Any) -> List[str]:
    """The camera nodes of the root `composed` whose capture record leaves the frame library's exposure loop
    running (`loops`), in their places' order."""
    placed = places(composed)
    cameras = {index: (place.camera, place.compatible) for index, place in placed.items()}

    return [placed[index].camera for index in loops(composed, cameras)]


def gain_parts(composed: Any) -> Dict[str, Tuple[str, Mapping[str, Any]]]:
    """Each camera node of the root `composed` that compose writes a capture record for, with its link and
    the part the link plays in its gain as the records hold it (`parts`), empty for a link that plays none."""
    placed = places(composed)
    found = parts(composed, {index: (place.camera, place.compatible) for index, place in placed.items()})

    return {place.camera: (place.link, found.get(index, {})) for index, place in placed.items()}


def declared_gain(composed: Any) -> Optional[tuple]:
    """The declared gain as the records of the root `composed` lock or hold it, whether or not the host owns
    the port: the node that declares it (`solve.declaring`), the links it locks or holds by their camera
    node, and the gain in dB. None where that node declares no gain or the gain locks no link."""
    from nxs.camera import settled
    from nxs.camera.port import PortView
    from nxs.camera.solve import GAIN_ROW, declaring

    peer = declaring(PortView.of(composed.view))
    if peer is None or GAIN_ROW not in peer.declared:
        return None
    placed = places(composed)
    cameras = {index: (place.camera, place.compatible) for index, place in placed.items()}
    found = _found(composed, cameras)
    locked = _locked(composed, cameras, found)
    if not locked:
        return None

    return (peer.node, {placed[index].camera: placed[index].link for index in locked},
            int(found[locked[0]][settled.GAIN_MDB]) / 1000)


def _locked(composed: Any, cameras: Mapping[int, tuple], found: Mapping[int, Mapping[str, Any]]) -> List[int]:
    """The places of `cameras` a declared gain locks under the frame sync of the root `composed` (`_locks`), or
    holds in free run (`_held`), whether or not the host owns the port; `found` gives their link facts."""
    from nxs.camera import settled

    held = _locks(composed, cameras, found) if composed.facts.get(settled.SYNC_UP) else _held(found)

    return [index for index, part in held.items() if part.get("lock") == LOCKED or "held" in part]


def uncopied(composed: Any) -> Optional[Tuple[str, str, List[str]]]:
    """The leader and the follower of the gain connection of the root `composed` where nothing copies the gain,
    with the nodes of the two that sit behind no camera door. The executor reads the one's gain at its door and
    commits the other's at its own. None for a root with no such connection, a pair with a door each, one whose
    gain a declared gain locks or holds (`_locked`), which needs no copy, and a camera the composition leaves out."""
    from nxs.camera import settled

    follow = _follow(composed) or ()
    cameras = {index: (place.camera, place.compatible) for index, place in places(composed).items()}
    found = _found(composed, cameras)
    held = _locked(composed, cameras, found)
    runs = {camera: index in held or bool(found[index].get(settled.DOOR)) for index, (camera, _) in cameras.items()}
    bare = [camera for camera in follow if not runs[camera]]

    return (*follow, bare) if bare else None


def link_facts(composed: Any, camera: Optional[str]) -> Mapping[str, Any]:
    """The link facts the root `composed` settled at the camera node `camera`'s own end, none for no camera."""
    from nxs.camera import settled

    return next((facts for facts in composed.attributes.get(camera or "", {}).values() if settled.LINE_NS in facts),
                {})


def _timing_of(solved: HostSolved, place: int, found: Mapping[str, Any]) -> Dict[str, int]:
    """A paced link's timing, from its camera's laws at the line the root settled (`found`): the trigger frame
    the capture stack's duration takes, at its rate to the thousandth, the readout delay, and where the pulse
    sets the exposure the sensor's offset and the exposure it pins, that frame less the shutter margin inside
    the capture row's ceiling."""
    from nxs.host.table import EXPOSURE_MARGIN_LINES

    mode = solved.placed[place]["mode"]
    laws = _at_line(blocks.find(solved.placed[place]["compatible"]).describe().laws, mode, found)
    line, clock = int(laws.line_length(mode)), int(laws.line_clock_hz())
    frame = _trigger_frame(laws, mode)
    rate = Fraction(str(round(float(laws.rate(frame, mode)), 3))).limit_denominator(1000)
    timing = {FRAME_NS: round(NS_PER_S * rate.denominator / rate.numerator),
              **_law(laws, "readout_delay_ns", mode, line, 1, READOUT_DELAY_NS)}
    if ((laws.facts().raw("trigger") or {}).get("timing") or {}).get("pulse_width_is_exposure"):
        timing.update(_law(laws, "trigger_exposure_offset_us", mode, line, 1000, EXPOSURE_OFFSET_NS))
        ceiling = int(solved.mode(place)[1].exposure_ceiling_us())
        timing[PINNED_US] = min(ceiling, int((frame - EXPOSURE_MARGIN_LINES) * line * 1e6 / clock))

    return timing


def _at_line(laws: Any, mode: str, found: Mapping[str, Any]) -> Any:
    """`laws` at the line the root settled for the link (`line_ns`), where it is not the mode's own."""
    from nxs.camera import settled

    line_ns = found.get(settled.LINE_NS)
    if line_ns is None or int(laws.line_time_ns(mode)) == int(line_ns):
        return laws

    return laws.at_lines({mode: round(int(line_ns) * int(laws.line_clock_hz()) / NS_PER_S)})


def _trigger_frame(laws: Any, mode: str) -> int:
    """The frame the trigger conversion fixes for `mode`, in lines: its recommended frame, else its declared one."""
    law = getattr(laws, "recommended_frame_length", None)
    if law is not None:
        return int(law(mode))
    timing = laws.facts().modes[mode]["timing"]

    return int(timing.get("vmax") or timing.get("min_frame_length"))


def _law(laws: Any, name: str, mode: str, line: int, scale: int, key: str) -> Dict[str, int]:
    """`{key: value}` of the law `name` at `mode` and `line`, scaled to ns; none where the laws state none."""
    from nxs.finding import InfeasibleConfig

    try:
        return {key: int(round(float(getattr(laws, name)(mode, line)) * scale))}
    except (AttributeError, InfeasibleConfig):
        return {}


def _locks(composed: Any, cameras: Mapping[int, tuple],
           found: Mapping[int, Mapping[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """The part each link of a synced pair plays in its gain, by its place: both `LOCKED` at the gain the
    root settled where one is declared, else the leader and the follower of the pair's gain connection
    (`_leads`). `cameras` gives each place's camera node and compatible, `found` its link facts. None for a
    port no gain locks (`solve.locks_pair`: a link that takes no pulse, a lone link, two sensor kinds)."""
    from nxs.camera import settled
    from nxs.camera.solve import locks_pair

    places = list(cameras)
    if not locks_pair([(str(cameras[place][1]), bool(found[place].get(settled.PULSED))) for place in places]):
        return {}
    if (gain := found[places[0]].get(settled.GAIN_MDB)) is not None:
        return {place: {"lock": LOCKED, "gain_db": int(gain) / 1000} for place in places}

    return _leads(composed, cameras, found)


def _leads(composed: Any, cameras: Mapping[int, tuple],
           found: Mapping[int, Mapping[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """The `LEADER` and the `FOLLOWER` of a synced pair's gain connection (`_follow`), by their places, the
    pair given as `_locks` has it. None for two heads at one address, a head behind no door, whose gain nothing
    copies, and a pair whose gains no connection joins."""
    from nxs.camera import settled

    places = list(cameras)
    if len({found[place].get(settled.ADDRESS) for place in places}) < 2 \
            or not all(found[place].get(settled.DOOR) for place in places):
        return {}
    follow = _follow(composed)
    by_camera = {cameras[place][0]: place for place in places}
    if follow is None or not set(follow) <= set(by_camera):
        return {}

    return {by_camera[follow[0]]: {"lock": LEADER}, by_camera[follow[1]]: {"lock": FOLLOWER}}


def _follow(composed: Any) -> Optional[tuple]:
    """The nodes of the root's gain connection, the leader's `gain` into the follower's `gain_in`, as its image
    holds it; None for none."""
    from nxs.records.graph import read_image

    records = read_image(composed.image, composed.name)
    names = {block.block: block.name for block in records.blocks}

    return next(((names.get(c.producer), names.get(c.consumer)) for c in records.connections
                 if c.producer_port == GAIN and c.consumer_port == GAIN_IN), None)
