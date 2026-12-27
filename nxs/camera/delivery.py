# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The delivery check's judgement of each link's count: the words that
say what was asked and what it delivered. A count is the frames it got (`delivered`),
their rate (`fps`, None where none), the numbered frames it did not
get (`missing`), whether every frame of its window came numbered
(`numbered`) and the window's long intervals (`long_intervals`, the
first's `first_long_after` and `first_long_ms`).

`deliver` is the check a host's `up` runs, and it says the rate it
verified once. It counts each link in a child of the tool's interpreter
(`nxs.camera.link_count`): on a seat of the frames port where the link's
owner serves it, else on a session of the child's own, since nxsd starts a
root's consumers after its bring-up. On a port whose links start together,
as a Modalix's do, one child counts every link of the port, so every open
joins one closing of the port's gate and every rate is counted from that
one start. The child's waits are bounded and its exit closes what it
opened before the check returns. `judged` holds one count to the rate its
link runs. A set whose bring-up did not end 0 runs the same count after it
(`counted`, at the rates of the composed root, `rates_of`) and says what
each link delivered in the released words (`said`)."""

from __future__ import annotations

import errno
import math
import subprocess
import sys
from typing import Dict, Iterator, List, Mapping, NamedTuple, Optional, Tuple, Union

#: How long the check counts at each link's rate, in seconds.
COUNT_S = 2.0
#: The fewest frames the check reads on a link, whatever its rate.
MIN_FRAMES = 3
#: How far a delivered rate may sit from the rate the link runs.
RATE_TOLERANCE = 0.01
#: The thousandths of a frame per second in one.
MFPS = 1000
#: A nanosecond's part of a second.
NS = 1e-9


def _rate(fps: float) -> str:
    return f"{round(float(fps), 2):g}"


def asked_words(asked: Dict[str, Optional[float]], unpaced: int) -> str:
    """`60 fps asked`, or per link where the links run different rates, a
    link with no rate by the `unpaced` frames it counts."""
    rates = set(asked.values())
    if len(rates) == 1 and None not in rates:
        return f"{_rate(rates.pop())} fps asked"
    return "asked " + ", ".join(
        f"{_rate(rate)} fps on {name}" if rate is not None else f"{unpaced} frames on {name}"
        for name, rate in asked.items())


def delivered_words(name: str, counted, wanted: int, first: bool) -> str:
    """What link `name` delivered, `58.1 delivered on A` for the first link
    and `57.9 on B` after it, with the frames asked that did not come, else
    the numbered frames the count did not get, else where a numbered
    window's long intervals sit (`long_words`)."""
    got, fps = counted.delivered, counted.fps
    if fps is None:
        value = f"{got} of {wanted} frames" if got else "none"
    else:
        value = f"{fps:.1f}"
    text = f"{value} {'delivered on' if first else 'on'} {name}"
    said = _said(counted, wanted) if fps is not None else None
    return f"{text} ({said})" if said else text


def _said(counted, wanted: int) -> str:
    """The parenthesis of a count with a rate: the frames asked that did not
    come, else the numbered frames it did not get, else where its window's
    long intervals sit where every frame of it came numbered; "" for none."""
    got = counted.delivered
    if got < wanted:
        return f"{got} of {wanted} frames"
    if counted.missing:
        return f"{got} of {got + counted.missing} numbered frames"
    return long_words(counted) if counted.numbered and counted.long_intervals else ""


def long_words(counted) -> str:
    """Where a count's long intervals sit in its window, whose frames are
    the ones after the first: `one 115.1 ms interval after frame 12 of
    34`, or for several their count and the first, `2 long intervals, the
    first 115.1 ms after frame 12 of 34`."""
    where = f"{counted.first_long_ms:.1f} ms"
    place = f"after frame {counted.first_long_after} of {counted.delivered - 1}"
    if counted.long_intervals == 1:
        return f"one {where} interval {place}"
    return f"{counted.long_intervals} long intervals, the first {where} {place}"


def deliver(port: str, rates: Mapping[str, int], say) -> int:
    """Hold each link of `port` to its rate in `rates` (mfps by link name, 0 for its mode's own), its
    frames counted by the child (`_frames`). Where every link holds its rate, the rate it verified is said
    (`said`) and the check answers 0. Where a link lacks its rate, each such link is said with the command
    that shows the port, and the check answers `-EIO`. A port with no camera link says nothing and answers 0.
    A restart the child's session made of the port's output is said first, in the child's line."""
    from nxs.finding import Finding

    held, lacking = {}, 0
    for link, rate, fps, words in _counts(port, rates, say):
        held[link] = (rate, fps, words is None)
        if words is not None:
            say(Finding(f"{port}/{link}", words, [f"nxs describe {port}"]))
            lacking += 1
    if lacking:
        return -errno.EIO
    if held:
        say(said(port, held))

    return 0


def judged(count: int, seconds: float, rate_mfps: int) -> str | None:
    """What `count` frames in `seconds` lack of the rate `rate_mfps` in thousandths of a frame per second,
    None where they hold it. A link at its mode's own rate (`rate_mfps` 0) lacks only a frame."""
    asked = f"{_rate(rate_mfps / MFPS)} fps asked" if rate_mfps else "the mode's own rate asked"
    if count <= 0 or seconds <= 0:
        return f"{asked}, none delivered"
    fps = count / seconds
    if not rate_mfps or abs(fps - rate_mfps / MFPS) <= RATE_TOLERANCE * rate_mfps / MFPS:
        return None

    return f"{asked}, {fps:.1f} delivered"


def wanted(rate_mfps: int) -> int:
    """The frames the check reads at `rate_mfps`: the first, which opens the window, then the window's
    `COUNT_S` at the rate, `MIN_FRAMES` at the fewest."""
    return max(MIN_FRAMES, math.ceil(rate_mfps * COUNT_S / MFPS) + 1)


def rates_of(composed) -> Dict[str, int]:
    """The rate in mfps each camera link of the root `composed` runs, 0 for its mode's own, by the link, the
    member of its resource: what the solve settled at the resource's held port; none for a link with no
    camera."""
    from nxs.blocks import member
    from nxs.camera.settled import RATE_MFPS
    from nxs.roots import resources

    held = ((name, composed.attributes.get(node, {}).get(port, {})) for name, (node, port)
            in resources(composed).items())

    return {member(name): int(found[RATE_MFPS]) for name, found in held if RATE_MFPS in found}


def counted(port: str, rates: Mapping[str, int]) -> Dict[str, Tuple[int, Optional[float], bool]]:
    """Each link of `port` held to its rate in `rates` (mfps by link, 0 for its mode's own), its frames read
    through the frames port: the rate asked, the rate delivered (None where no frame came or the read was
    refused) and whether it holds the rate."""
    return {link: (rate, fps, lacks is None) for link, rate, fps, lacks in _counts(port, rates, _quiet)}


def said(port: str, held: Mapping[str, Tuple[int, Optional[float], bool]], instead: Optional[str] = None):
    """The words of a check `counted` answered: the rate the links run and the rate each delivered where
    every link holds it (`cam0: verified 70.0 fps (A 70.0, B 70.0)`), else what was asked and what each
    delivered, the finding naming `instead`, the command to run in its place, or the command that shows
    the port."""
    from nxs.finding import Finding

    asked = {link: rate / MFPS if rate else None for link, (rate, _fps, _ok) in held.items()}
    if all(ok for _rate, _fps, ok in held.values()):
        running = sorted({round(rate, 1) for rate in asked.values() if rate is not None})
        rates = " and ".join(f"{rate:.1f}" for rate in running) + " fps " if running else ""
        each = ", ".join(f"{link} {float(fps or 0):.1f}" for link, (_rate, fps, _ok) in sorted(held.items()))
        return f"{port}: verified {rates}({each})"
    words = [delivered_words(link, _Delivered(wanted(rate) if fps else 0, fps), wanted(rate), first=n == 0)
             for n, (link, (rate, fps, _ok)) in enumerate(held.items())]

    return Finding(port, f"{asked_words(asked, wanted(0))}, {', '.join(words)}", [instead or f"nxs describe {port}"])


class _Delivered(NamedTuple):
    """A count `delivered_words` says: the frames that came and their rate, no frame lost."""

    delivered: int
    fps: Optional[float]
    missing: int = 0
    numbered: bool = False
    long_intervals: int = 0


def _quiet(line: str) -> None:
    """A child's line nobody reads."""


def _counts(port: str, rates: Mapping[str, int], say) -> Iterator[Tuple[str, int, Optional[float], Optional[str]]]:
    """Each link of `port` with its rate in `rates`, the rate its frames came at and what they lack of it
    (`_rated`), the children's other lines handed to `say`. On a port whose links start together
    (`link_count.starts_together`) one child counts every link (`_port_frames`), else each link is counted in a
    child of its own, one after the other (`_count`)."""
    from nxs.camera import link_count

    if len(rates) > 1 and any(link_count.starts_together(port, link) for link in rates):
        frames = _port_frames(port, {link: wanted(rate) for link, rate in rates.items()}, say)
        for link, rate in rates.items():
            yield (link, rate, *_rated(port, link, frames[link], rate))
        return
    for link, rate in rates.items():
        yield (link, rate, *_count(port, link, rate, say))


def _count(port: str, link: str, rate_mfps: int, say) -> Tuple[Optional[float], Optional[str]]:
    """The link's frames counted by a child of its own (`_frames`), held to `rate_mfps` (`_rated`)."""
    try:
        stamps: Union[List[_Stamp], RuntimeError] = list(_frames(port, link, wanted(rate_mfps), say))
    except RuntimeError as exc:
        stamps = exc

    return _rated(port, link, stamps, rate_mfps)


def _rated(port: str, link: str, stamps: Union[List[_Stamp], RuntimeError],
           rate_mfps: int) -> Tuple[Optional[float], Optional[str]]:
    """The rate the link's frames `stamps` came at, None where fewer than two came, and what they lack of
    `rate_mfps`, None where they hold it: the frames after the first, over the span from the first's stamp
    to the last's. A refused read, `stamps` a RuntimeError, delivered none, and is its own words."""
    if isinstance(stamps, RuntimeError):
        return None, str(stamps).removeprefix(f"{port}/{link}: ")
    span = (stamps[-1].pts_ns - stamps[0].pts_ns) * NS if len(stamps) > 1 else 0.0

    return (len(stamps) - 1) / span if span > 0 else None, judged(len(stamps) - 1, span, rate_mfps)


class _Stamp(NamedTuple):
    """A frame the child counted, by its stamp alone."""

    pts_ns: int


def _frames(port: str, link: str, count: int, say) -> List[_Stamp]:
    """The link's next `count` frames counted by the child `nxs.camera.link_count`, each line of its output
    that is no stamp handed to `say`: a restart its session made. A child of a thread that holds the link's
    bus, as the bring-up's step does, is told so and runs under that hold (`link_count.HELD`); it waits for
    no lock this thread holds. Its refusal is a RuntimeError in its lines, and the last line of a child that
    ended otherwise."""
    from nxs.camera import link_count

    told = [link_count.HELD] if link_count.holds_bus(port, link) else []
    done = _spawn([sys.executable, "-m", link_count.__name__, port, link, str(count), *told])
    if done.returncode == link_count.REFUSED:
        raise RuntimeError(done.stderr.strip())
    if done.returncode != 0:
        lines = done.stderr.strip().splitlines()
        raise RuntimeError(lines[-1] if lines else f"{port}/{link}: the count ended {done.returncode}")

    lines = done.stdout.splitlines()
    for line in lines:
        if line and not line.isdigit():
            say(line)

    return [_Stamp(int(line)) for line in lines if line.isdigit()]


def _port_frames(port: str, counts: Mapping[str, int], say) -> Dict[str, Union[List[_Stamp], RuntimeError]]:
    """Each link's next frames, `counts` by link, counted by one child `nxs.camera.link_count` that opens every
    link at once, each line of its output that is no stamp handed to `say`. The child is told of this thread's
    hold of the port's bus as `_frames` tells it. A link the child refused is a RuntimeError in its lines
    (`_refusals`)."""
    from nxs.camera import link_count

    told = [link_count.HELD] if any(link_count.holds_bus(port, link) for link in counts) else []
    asked = [word for link, count in counts.items() for word in (link, str(count))]
    done = _spawn([sys.executable, "-m", link_count.__name__, port, *asked, *told])
    stamps: Dict[str, List[_Stamp]] = {link: [] for link in counts}
    for line in done.stdout.splitlines():
        link, _, stamp = line.partition(" ")
        if link in stamps and stamp.isdigit():
            stamps[link].append(_Stamp(int(stamp)))
        elif line:
            say(line)
    refused = _refusals(port, list(counts), done)

    return {link: refused.get(link, stamps[link]) for link in counts}


def _refusals(port: str, links: List[str], done: subprocess.CompletedProcess) -> Dict[str, RuntimeError]:
    """Each link's refusal in the lines a child of several links left on stderr (`_named`). A child that ended
    otherwise refuses every link it named no refusal for, in its last line."""
    from nxs.camera import link_count

    lines = done.stderr.strip().splitlines()
    found = _named(port, links, lines)
    if done.returncode in (0, link_count.REFUSED):
        return found

    return {link: found.get(link) or RuntimeError(lines[-1] if lines else f"{port}/{link}: the count ended "
                                                  f"{done.returncode}") for link in links}


def _named(port: str, links: List[str], lines: List[str]) -> Dict[str, RuntimeError]:
    """The refusal of each link of `links` in `lines`: the line that names the link, `cam0/A: ...`, and each line
    after it up to the next that names a link."""
    named: Dict[str, List[str]] = {}
    current: Optional[str] = None
    for line in lines:
        current = next((link for link in links if line.startswith(f"{port}/{link}: ")), current)
        if current is not None:
            named.setdefault(current, []).append(line)

    return {link: RuntimeError("\n".join(text)) for link, text in named.items()}


def _spawn(argv: List[str]) -> subprocess.CompletedProcess:
    """`argv` run to its exit, its output read as text."""
    return subprocess.run(argv, capture_output=True, text=True, check=False)
