# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A link's frames counted for the delivery check: `python -m nxs.camera.link_count <port> <link> <count>
[<link> <count> ...] [held]`, a child of the tool's interpreter. Where the link's owner serves its frames the count
takes a copy seat on them. Where nobody serves the link, it opens the link as a lone consumer does: in the frame
library, its data directory and the format the link's capture file in the current generation names, on the record
`nxs up` wrote, behind the port's gate where the file names the port's start (`_frames_abi.started`), and takes its
first frame under the port's first-frame rule (`Frames.first`): a silent first wait restarts the port's output
under the session, and the restart's line is printed. A parent whose
thread holds the link's bus, as a bring-up's step holds it, passes `held` (`holds_bus`): the session's
thread notes that hold until the count ends, so its start's switches and its restart run under the parent's hold
and take no lock.
It prints each frame's stamp in ns on a line of its own, and ends at `count` frames or at the waits a frame
takes passing with none, so an owner that serves no frame holds no bring-up. The seat or
the session closes with it, and its exit ends what the frame library holds in the process, so the owner
that starts next opens the link. A link it cannot read is its line on stderr and exit 2.

Given several links of a port, the count opens every one at once, each on a thread of its own that notes the
parent's hold, so their opens join one start of the port (`_together`). libnxs keeps the threads' switches apart.
Each session stays open until every link's count ended, and each stamp is printed as `<link> <stamp>`."""

from __future__ import annotations

import contextlib
import errno
import sys
import threading
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Sequence, Tuple

from nxs import _libnxs, generations
from nxs._libnxs import LibraryMissing
from nxs.camera import _frames_abi
from nxs.camera.frames import LONE_NEXT_STEP

#: How long one wait for a frame lasts.
WAIT_NS = 2_000_000_000
#: The waits the first frame takes: a seat's owner sends its stream first, and a capture stack starts the
#: stream after the open.
FIRST_WAITS = 3
#: The exit of a link the count could not open or read.
REFUSED = 2
#: The format a capture file that names none opens in, the plain owner's (`link_owner.FORMAT`).
FORMAT = "rgb8"
#: The word a parent whose thread holds the link's bus passes after the counts.
HELD = "held"
#: Keeps two links' threads of one count from loading the frame library at once.
_LOADING = threading.Lock()


def main(argv: Optional[Sequence[str]] = None) -> int:
    """`link_count <port> <link> <count> [<link> <count> ...] [held]`: 0 once every count ends, `REFUSED` with each
    refused link's line on stderr."""
    port, *rest = (sys.argv[1:] if argv is None else argv)
    held = rest[-1:] == [HELD]
    asked = rest[:-1] if held else rest
    counts = {link: int(count) for link, count in zip(asked[0::2], asked[1::2])}
    if len(counts) > 1:
        return _together(port, counts, held)
    ((link, count),) = counts.items()

    return _alone(port, link, count, held)


def _alone(port: str, link: str, count: int, held: bool) -> int:
    """The link's `count` frames counted, each stamp printed: 0, `REFUSED` with its line on stderr."""
    try:
        # The port's start switches the gate at the open, so the parent's hold is noted before it.
        with _noted(port, link, held):
            session, capture_file = _source(port, link, f"{port}/{link}", _printed)
            with session:
                for stamp in _stamps(session, count, capture_file, _printed):
                    _printed(str(stamp))
    except (OSError, LookupError, RuntimeError) as exc:
        print(_refusal(exc, port, link), file=sys.stderr)
        return REFUSED

    return 0


def _together(port: str, counts: Dict[str, int], held: bool) -> int:
    """Every link of `counts` counted at once, each on a thread of its own (`_counted_link`), so their opens join
    one start of the port: 0, `REFUSED` with each refused link's line on stderr. Each link's lines are printed
    once every count ended, in the order of `counts`."""
    ended = threading.Barrier(len(counts))
    said: Dict[str, List[str]] = {link: [] for link in counts}
    refused: Dict[str, str] = {}
    threads = [threading.Thread(target=_counted_link, args=(port, link, count, held, ended, said[link], refused))
               for link, count in counts.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for line in (line for link in counts for line in said[link]):
        _printed(line)
    for link in (link for link in counts if link in refused):
        print(refused[link], file=sys.stderr)

    return REFUSED if refused else 0


def _counted_link(port: str, link: str, count: int, held: bool, ended: threading.Barrier, said: List[str],
                  refused: Dict[str, str]) -> None:
    """Link `link` counted on this thread, the parent's hold noted on it from before its open: its lines into
    `said`, each stamp as `<link> <stamp>`, its refusal's line into `refused`. Its session closes once every
    link's count ended (`ended`), since a channel's stop can end the receiver's other streams."""
    try:
        with contextlib.ExitStack() as opened:
            try:
                opened.enter_context(_noted(port, link, held))
                session, capture_file = _source(port, link, f"{port}/{link}", said.append)
                opened.enter_context(session)
                for stamp in _stamps(session, count, capture_file, said.append):
                    said.append(f"{link} {stamp}")
            finally:
                ended.wait()
    except (OSError, LookupError, RuntimeError) as exc:
        refused[link] = _refusal(exc, port, link)


def _printed(line: str) -> None:
    """`line` printed on a line of its own, at once."""
    print(line, flush=True)


def _refusal(exc: BaseException, port: str, link: str) -> str:
    """The lines of the refusal `exc` on the link: its own, named by the link, and beside a lone holder the
    step that serves every consumer."""
    label = f"{port}/{link}"
    line = (exc.strerror if isinstance(exc, OSError) else None) or str(exc)
    line = line if line.startswith(f"{label}: ") else f"{label}: {line}"
    beside = isinstance(exc, OSError) and exc.errno == errno.EBUSY

    return f"{line}\n{LONE_NEXT_STEP.format(port=port, link=link)}" if beside else line


def _source(port: str, link: str, label: str, say: Callable[[str], None]) -> Tuple[_frames_abi.Frames, Optional[str]]:
    """A copy seat on the frames the link's owner serves, else the link's own session (`_opened`), with the
    capture file the session opened on, None for a seat."""
    try:
        return _frames_abi.attach(port, link, _frames_abi.FRAMES_COPIES), None
    except (LibraryMissing, FileNotFoundError):
        return _opened(port, link, label, say)


def _opened(port: str, link: str, label: str, say: Callable[[str], None]) -> Tuple[_frames_abi.Frames, str]:
    """The link's session in the frame library its capture file names, at the file's format, opened as the file
    names the port's start (`_frames_abi.started`), and the file. The start's lines go to `say`."""
    found = _capture_file(port, link)
    keys = _keys(found)
    library = keys.get("frames")
    if not library:
        raise LookupError("the link's capture file names no frame library")
    with _LOADING:
        _frames_abi.load(library, keys.get("frames_data") or None)
    word = keys.get("format") or FORMAT
    if word not in _frames_abi.FORMATS:
        raise LookupError(f"the link's capture file names the format {word}, which no session opens in")
    session, said = _frames_abi.started(str(found), _frames_abi.FORMATS[word], label)
    for line in said:
        say(f"{label}: {line}")

    return session, str(found)


def _capture_file(port: str, link: str) -> Path:
    """The link's capture file in the current generation, where `nxssrc` reads it too."""
    from nxs.camera.capture_file import CAPTURE

    now = generations.current()
    found = now.named(f"{CAPTURE}/{port}-{link}") if now is not None else None
    if found is None:
        raise LookupError("no capture file: nxs compose writes one per camera link")

    return found


def _keys(found: Path) -> Dict[str, str]:
    """The keys of the capture file `found`."""
    return dict(line.split("=", 1) for line in found.read_text().splitlines() if "=" in line)


def starts_together(port: str, link: str) -> bool:
    """Whether the link's capture file names the port's start, whose opens join one closing of the port's gate:
    its lanes' settle (`settle_ms`). False where no file reads."""
    try:
        return int(_keys(_capture_file(port, link)).get("settle_ms") or 0) > 0
    except (LookupError, OSError, ValueError):
        return False


def holds_bus(port: str, link: str) -> bool:
    """Whether the calling thread holds the bus the link's capture file names, through a handle of its device
    or a note, as the bring-up's step that runs the delivery check holds it. A scripted handle bound to the
    device asks libnxs, so no bus opens. False where no file or no bus is named, or libnxs is missing."""
    try:
        bus = _keys(_capture_file(port, link)).get("bus")
        probe = _libnxs.Bus.scripted(None, None, bus) if bus else None
    except (LookupError, OSError, LibraryMissing):
        return False
    if probe is None:
        return False
    try:
        return probe.held()
    finally:
        probe.close()


@contextlib.contextmanager
def _noted(port: str, link: str, held: bool) -> Iterator[None]:
    """The parent's hold of the bus the link's capture file names noted on this thread while the count runs,
    from before its open; nothing where the parent holds none or the file names no bus."""
    bus = _keys(_capture_file(port, link)).get("bus") if held else None
    if not bus:
        yield
        return
    _libnxs.note_held(bus, True)
    try:
        yield
    finally:
        _libnxs.note_held(bus, False)


def _stamps(session: _frames_abi.Frames, count: int, capture_file: Optional[str],
            say: Callable[[str], None]) -> Iterator[int]:
    """The stamps of the session's next `count` frames, each frame handed back, until a wait with none. The
    first frame's restart lines go to `say`."""
    for n in range(count):
        frame = _next(session, 1) if n else _first(session, capture_file, say)
        if frame is None:
            return
        try:
            yield int(frame.timestamp_ns)
        finally:
            session.release(frame)


def _first(session: _frames_abi.Frames, capture_file: Optional[str],
           say: Callable[[str], None]) -> Optional[_frames_abi.Frame]:
    """The session's first frame: a seat's within `FIRST_WAITS` waits, a session opened on `capture_file`
    under the port's first-frame rule with the same bound, whose restart lines go to `say`."""
    if capture_file is None:
        return _next(session, FIRST_WAITS)
    frame, said = session.first(capture_file, FIRST_WAITS * WAIT_NS)
    for line in said:
        say(line)

    return frame


def _next(session: _frames_abi.Frames, waits: int) -> Optional[_frames_abi.Frame]:
    """The session's next frame within `waits` waits, a seat's owner sending its stream among them; None
    where none comes."""
    for _ in range(waits):
        try:
            return session.next(WAIT_NS)
        except (TimeoutError, _frames_abi.StreamChanged):
            continue

    return None


if __name__ == "__main__":
    sys.exit(main())
