# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A link's frames in your own program, without ROS: `nxs.camera.frames`
(this module's `frames`, exported by the package)."""

from __future__ import annotations

import dataclasses
import errno
import itertools
import time
from typing import Any, Iterator, Optional

from nxs import term
from nxs.camera import _frames_abi

#: How long one wait for a frame lasts.
WAIT_NS = 2_000_000_000
#: The step a refusal beside a lone holder of the link names (`nxs::cam::say_lone_next_step`).
LONE_NEXT_STEP = ("  - end it: the link's owner, where the declaration draws one, then serves every consumer "
                  "(nxs-camera {port} {link} where nxsd is stopped)")
#: The refusal of a link nobody serves: its frames are its owner's, and this module starts none.
UNSERVED = ("{port}/{link}: no owner serves the link's frames: where the declaration draws the link's camera node, "
            "start nxsd, or run nxs-camera {port} {link} where nxsd is stopped")


@dataclasses.dataclass(frozen=True)
class Frame:
    """One frame: the image the host's frame library hands as a numpy
    array, HxWx3 uint8 for `rgb8`, else HxW uint8 or uint16, its ROS image
    encoding (`rgb8` behind a capture stack's ISP, `bayer_rggb8` from a
    plain V4L2 node), the frame's stamp in nanoseconds on the monotonic
    clock, and its index in this session. The array is the caller's own
    copy: a frame the caller holds stays whole while later ones land."""

    image: Any
    encoding: str
    pts_ns: int
    index: int


def frames(port: str, link: str, count: Optional[int] = None) -> Iterator[Frame]:
    """Yield a link's frames as they arrive, `count` of them or until the
    caller stops iterating. Needs numpy; the link must be up (`nxs up <port>`).

    The frames are the copies the link's owner serves (`_served`): its
    camera node under nxsd, or the owner `nxs-camera` starts. No session
    opens here. A link nobody serves is the caller's RuntimeError in one
    line (`UNSERVED`), and a refused attach in the refusal's own
    (`_attached`)."""
    served = _attached(port, link)
    if served is None:
        raise RuntimeError(UNSERVED.format(port=port, link=link))
    yield from _served(served, f"{port}/{link}", count)


def _attached(port: str, link: str) -> Optional[_frames_abi.Frames]:
    """A copy seat on the frames the link's owner serves. None where nobody
    serves the link, or nobody can on this host: no libnxs, or no frames
    socket, which libnxs answers `ENOENT` as it does a link with no listener.
    Any other refusal is a RuntimeError in its line, and beside a lone
    holder the line names the step that serves every consumer."""
    from nxs._libnxs import LibraryMissing

    try:
        return _frames_abi.attach(port, link, _frames_abi.FRAMES_COPIES)
    except (LibraryMissing, FileNotFoundError):
        return None
    except OSError as exc:
        line = exc.strerror or str(exc)
        if exc.errno == errno.EBUSY:
            line = f"{line}\n{LONE_NEXT_STEP.format(port=port, link=link)}"
        raise RuntimeError(line) from None


def _served(source: _frames_abi.Frames, label: str, count: Optional[int]) -> Iterator[Frame]:
    """The owner's frames on the attached `source`, ended by `count`, the
    owner's end or its refusal of the seat."""
    try:
        np = _numpy()
        for index, frame in enumerate(itertools.islice(_owner_frames(source, label), count)):
            yield _own_frame(np, source, frame, index)
    finally:
        source.close()


def _owner_frames(source: _frames_abi.Frames, label: str) -> Iterator[_frames_abi.Frame]:
    """The owner's frames as they come. A wait with no frame waits on with
    no bound of its own, since the owner's starter restarts it: said once a
    wait, the first included, and again with its length when frames come.
    After the owner's stream arrives, each frame is read in that stream's
    size and format, which the frame carries. The owner's end and its
    refusal of the seat are RuntimeErrors in their lines."""
    silent_since: Optional[float] = None
    while True:
        asked = time.monotonic()
        try:
            frame = source.next(WAIT_NS)
        except TimeoutError:
            if silent_since is None:
                silent_since = asked
                term.warn(f"{label}: the link's owner serves no frame now: waiting")
            continue
        except _frames_abi.StreamChanged:
            continue
        except OSError as exc:
            raise _owner_fault(label, exc) from None
        if silent_since is not None:
            term.info(f"{label}: frames again after {round(time.monotonic() - silent_since)} s")
            silent_since = None
        yield frame


def _owner_fault(label: str, exc: OSError) -> RuntimeError:
    """The line of the owner's fault `exc` on link `label`: its end, its
    refusal of the seat in the refusal's own line, else the reason."""
    if isinstance(exc, BrokenPipeError):
        return RuntimeError(f"{label}: the link's owner ended")
    if isinstance(exc, _frames_abi.OpenRefused):
        return RuntimeError(exc.strerror)
    return RuntimeError(f"{label}: {exc.strerror or exc}")


def _numpy() -> Any:
    """numpy, which the frames' arrays need."""
    try:
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("nxs.camera.frames needs numpy") from exc

    return np


def _own_frame(np: Any, source: _frames_abi.Frames, frame: _frames_abi.Frame, index: int) -> Frame:
    """The frame's image copied out of the session into an array of the
    caller's own, its rows tight, and the frame handed back to the session."""
    encoding = _frames_abi.ENCODINGS[int(frame.format)]
    buffer = bytearray(_frames_abi.frame_bytes(frame, frame.format))
    try:
        source.copy(frame, buffer)
    finally:
        source.release(frame)
    wide = encoding.endswith("16")
    channels = 3 if encoding == "rgb8" else 1
    height, width = int(frame.height), int(frame.width)
    row = int(frame.pitch) // (2 if wide else 1)
    pixels = np.frombuffer(buffer, dtype="<u2" if wide else np.uint8, count=height * row)
    picture = pixels.reshape(height, row)[:, :width * channels].copy()
    shape = (height, width, channels) if channels > 1 else (height, width)

    return Frame(image=picture.reshape(shape), encoding=encoding, pts_ns=int(frame.timestamp_ns), index=index)
