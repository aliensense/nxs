# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The frames slice of the C ABI (`nxs.h`): a link's capture record, its
frame timing, the frame library a host package names (`load`), the session
that hands out each frame of its capture node through that library, and
the session attached to the frames a link's owner serves (`attach`), and
the first frame of a session opened here under the port's first-frame rule
(`Frames.first`, `nxs_frames_first` of `nxs_consumer.h`). The
record's keys are the host's frame library's: libnxs reads its head alone,
and a host's frame source stages a key over the record's own before it
opens (`Capture.stage`)."""

from __future__ import annotations

import ctypes
import errno
import os
from typing import Any, Dict, Optional, Tuple

from nxs import _libnxs as _base
from nxs.personality import _libnxs_device

_NAME_LEN = 32
#: `NXS_PATH_LEN`: a file path a capture record names.
_PATH_LEN = 128
#: `NXS_CAPTURE_TEXT_LEN`: the bytes of a capture record's lines, the terminator included.
_TEXT_LEN = 1792
#: `nxs_frame_format`: the image a session hands its frames in.
FRAME_MONO8 = 0
FRAME_RGB8 = 1
FRAME_NV12 = 2
FRAME_BAYER_RGGB8 = 3
FRAME_BAYER_RGGB16 = 4
#: A shared device buffer of four channels a pixel, which no session opens in.
FRAME_RGBA8 = 5
#: One plane of 16-bit samples, little-endian, which no shipped frame library hands out.
FRAME_MONO16 = 6
#: The encoded streams of a device's outputs, which no session opens in.
FRAME_MJPEG = 7
FRAME_H264 = 8
#: Each format's ROS encoding, as the camera node publishes it, and the
#: format a session opens in for each encoding: the formats a host's frames
#: input carries, MONO16 and the encoded streams not among them.
ENCODINGS = {FRAME_MONO8: "mono8", FRAME_RGB8: "rgb8", FRAME_NV12: "nv12",
             FRAME_BAYER_RGGB8: "bayer_rggb8", FRAME_BAYER_RGGB16: "bayer_rggb16", FRAME_RGBA8: "rgba8"}
FORMATS = {name: value for value, name in ENCODINGS.items()}
#: `nxs_frames_memory`: what an attached session's frames are, a copy in
#: shared memory or the owner's device buffer.
FRAMES_COPIES = 0
FRAMES_DEVICE = 1
#: The bytes of the lines the first-frame rule says, its terminator included (`nxs::cam::FIRST_LINE_LEN` twice).
_SAID_LEN = 1024
#: The errnos with which an attached session's `nxs_frames_next` says the
#: owner refused its seat: its line is the thread's refusal.
_SEAT_REFUSALS = (errno.ENOSPC, errno.ENOTSUP, errno.EPROTO)


class OpenRefused(OSError):
    """A frame session's open that a named part of the capture stack refused,
    its line the message: the host's ISP, a capture node of another depth.
    Its errno may be one a node that is gone answers too."""


class StreamChanged(OSError):
    """An attached session's owner sent its stream: the first time, or once
    more after it started again. The stream's size, format and timing may
    have changed, and a frame of the earlier stream stays readable until
    its release."""


class Capture(ctypes.Structure):
    """`nxs_capture`: a link's capture record. The head libnxs reads is the
    port, the link, and the bus, the camera block and the graph image a
    session's own exposure loop sets. `text` holds the record's `key=value`
    lines whole, the host's frame library's to read."""

    _fields_ = [("port", ctypes.c_char * _NAME_LEN), ("link", ctypes.c_char * _NAME_LEN),
                ("bus", ctypes.c_char * _NAME_LEN), ("camera", ctypes.c_char * _NAME_LEN),
                ("graph", ctypes.c_char * _PATH_LEN), ("text", ctypes.c_char * _TEXT_LEN)]

    def keys(self) -> Dict[str, str]:
        """The record's keys and their values as the tool wrote them, the
        first line of a key holding it."""
        out: Dict[str, str] = {}
        for line in self.text.decode(errors="replace").splitlines():
            key, sep, value = line.partition("=")
            if sep and key not in out:
                out[key] = value.rstrip()
        return out

    def stage(self, key: str, value: Any) -> None:
        """Hand the library `key` at `value` in place of the record's own
        line of it, the other lines as they were.

        Raises:
            ValueError: A key or a value that is no one line, or a record
                past its field with the line.
        """
        line = f"{key}={value}"
        if not key or "=" in key or "\n" in line or "\0" in line:
            raise ValueError(f"{line!r} is no record line")
        kept = [held for held in self.text.decode().splitlines() if held.partition("=")[0] != key]
        text = "\n".join([*kept, line]) + "\n"
        if len(text.encode()) >= _TEXT_LEN:
            raise ValueError(f"{self.port.decode()}/{self.link.decode()}: the record with {line!r} is past "
                             f"its {_TEXT_LEN - 1} bytes")
        self.text = text.encode()


assert ctypes.sizeof(Capture) == 2048


class Frame(ctypes.Structure):
    """`nxs_frame`: one frame's device buffer, its format, and what the
    sensor took it with; `timestamp_ns` is the start of frame on
    `CLOCK_MONOTONIC`."""

    _fields_ = [("fd", ctypes.c_int), ("width", ctypes.c_uint32), ("height", ctypes.c_uint32),
                ("pitch", ctypes.c_uint32), ("index", ctypes.c_uint64),
                ("timestamp_ns", ctypes.c_uint64), ("exposure_ns", ctypes.c_uint64),
                ("gain", ctypes.c_float), ("format", ctypes.c_uint32)]


def _declare_frames(lib: ctypes.CDLL) -> None:
    lib.nxs_frames_load.restype = ctypes.c_int
    lib.nxs_frames_load.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
    lib.nxs_frames_supported.restype = ctypes.c_int
    lib.nxs_frames_supported.argtypes = []
    lib.nxs_capture_of.restype = ctypes.c_int
    lib.nxs_capture_of.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(Capture)]
    lib.nxs_frames_open.restype = ctypes.c_void_p
    lib.nxs_frames_open.argtypes = [ctypes.POINTER(Capture), ctypes.c_uint32, ctypes.POINTER(ctypes.c_int)]
    lib.nxs_frames_open_link.restype = ctypes.c_void_p
    lib.nxs_frames_open_link.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_int),
                                         ctypes.c_char_p, ctypes.c_size_t]
    lib.nxs_frames_attach.restype = ctypes.c_void_p
    lib.nxs_frames_attach.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_int)]
    lib.nxs_frames_last_refusal.restype = None
    lib.nxs_frames_last_refusal.argtypes = [ctypes.POINTER(_base._Refusal)]
    lib.nxs_frames_next.restype = ctypes.c_int
    lib.nxs_frames_next.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.POINTER(Frame)]
    lib.nxs_frames_first.restype = ctypes.c_int
    lib.nxs_frames_first.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(Frame),
                                     ctypes.c_char_p, ctypes.c_size_t]
    lib.nxs_frame_copy.restype = ctypes.c_int
    lib.nxs_frame_copy.argtypes = [ctypes.c_void_p, ctypes.POINTER(Frame), ctypes.c_void_p,
                                   ctypes.c_size_t]
    lib.nxs_frame_release.restype = ctypes.c_int
    lib.nxs_frame_release.argtypes = [ctypes.c_void_p, ctypes.POINTER(Frame)]
    lib.nxs_frames_close.restype = None
    lib.nxs_frames_close.argtypes = [ctypes.c_void_p]


_base._DECLARERS.append(_declare_frames)
if _base._lib is not None:
    _declare_frames(_base._lib)


def frame_bytes(frame: Frame, format: int) -> int:
    """The bytes `nxs_frame_copy` writes for `frame` in `format`:
    `pitch × height`, half as much again for NV12's chroma rows."""
    plane = int(frame.pitch) * int(frame.height)
    return plane + plane // 2 if int(format) == FRAME_NV12 else plane


def load(name: str, data_dir: Optional[str] = None) -> None:
    """Load the frame library `name` into libnxs: the file of that name
    beside libnxs where one lies there, else the name for the dynamic linker.
    `data_dir` is the directory the host package names for the library's
    data files, None for a library that reads none. Loading the loaded
    library again is a no-op.

    Raises:
        LibraryMissing: libnxs is not installed for this platform.
        OSError: The library does not load, exports no frame source, refuses
            the data directory, or another one is loaded.
    """
    lib = _base._load()
    # A frame library runs a camera block's program through libnxs, a
    # camera door's through the runner library.
    _libnxs_device.load_runners()
    beside = _base.library_path().parent / name
    target = str(beside) if beside.is_file() else name
    rc = lib.nxs_frames_load(target.encode(), data_dir.encode() if data_dir is not None else None)
    if rc != 0:
        raise OSError(-rc, f"{name}: {_libnxs_device.load_fact(target, rc)} loading the frame library")


def supported() -> bool:
    """Whether a frame library is loaded into libnxs (`load`)."""
    try:
        return _base._load().nxs_frames_supported() != 0
    except _base.LibraryMissing:
        return False


def _record_error(rc: int, port: str, link: str) -> OSError:
    if rc == -errno.ENOENT:
        return FileNotFoundError(f"{port}/{link}: no capture record (nxs up {port})")
    return OSError(-rc, f"{port}/{link}: {os.strerror(-rc)} reading its capture record")


def capture_of(port: str, link: str) -> Capture:
    """The link's capture record, as `nxs up` wrote it.

    Raises:
        FileNotFoundError: The link was never brought up on this host.
        OSError: A record the tool did not write.
    """
    capture = Capture()
    rc = _base._load().nxs_capture_of(port.encode(), link.encode(), ctypes.byref(capture))
    if rc != 0:
        raise _record_error(rc, port, link)
    return capture


def started(capture_file: str, format: int, name: str) -> Tuple["Frames", Tuple[str, ...]]:
    """The session of the link the capture file `capture_file` names, opened as the file names the port's start
    (`nxs_frames_open_link`): behind the port's gate where the file names a lone start. Returns the session and
    the start's lines, each other camera that did not park among them.

    Raises:
        FileNotFoundError: The capture file does not read.
        OpenRefused: The capture stack refused the open, its line the message.
        OSError: The start refused, its line the message: `EBUSY` beside a link that streams.
    """
    lib = _base._load()
    err = ctypes.c_int(0)
    said = ctypes.create_string_buffer(_SAID_LEN)
    handle = lib.nxs_frames_open_link(capture_file.encode(), int(format), ctypes.byref(err), said, _SAID_LEN)
    lines = tuple(said.value.decode(errors="replace").splitlines())
    if handle:
        return Frames._of(lib, handle), lines
    if lines:
        raise OSError(err.value, f"{name}: {lines[0]}")
    refusal = _refusal_line(lib)
    if refusal:
        raise OpenRefused(err.value, f"{name}: {refusal}")
    if err.value == errno.ENOENT:
        raise FileNotFoundError(errno.ENOENT, f"{capture_file}: no capture file nxs compose wrote")
    raise OSError(err.value, f"{name}: {os.strerror(err.value)}")


def _refusal_line(lib: ctypes.CDLL) -> str:
    """The library's line of the part that refused, where it names one, on this thread; "" for none."""
    why = _base._Refusal()
    lib.nxs_frames_last_refusal(ctypes.byref(why))

    return why.reason.decode(errors="replace")


class Frames:
    """One frame session on a link's capture node, opened on its record in
    `format` (`FRAME_*`): `next()` waits for a frame, `copy()` reads its
    image out, and `release()` hands the frame's buffer back. `attach`
    hands out a session of the same calls on the frames a link's owner
    serves."""

    def __init__(self, capture: Capture, format: int, name: str = "") -> None:
        self._lib = _base._load()
        err = ctypes.c_int(0)
        self._handle: Optional[int] = self._lib.nxs_frames_open(ctypes.byref(capture), int(format),
                                                               ctypes.byref(err))
        if not self._handle:
            self._handle = None
            line = _refusal_line(self._lib)
            if line:
                raise OpenRefused(err.value, f"{name or 'frames'}: {line}")
            raise OSError(err.value, f"{name or 'frames'}: {os.strerror(err.value)}")

    @classmethod
    def _of(cls, lib: ctypes.CDLL, handle: int) -> "Frames":
        """The session behind `handle`, which the library handed out."""
        session = cls.__new__(cls)
        session._lib = lib
        session._handle = handle

        return session

    def next(self, timeout_ns: int = 2_000_000_000) -> Frame:
        """The next frame, the caller's until `release(frame)`.

        Raises:
            TimeoutError: No frame within the timeout; on an attached
                session, no owner serves the link this second.
            BlockingIOError: The caller holds the session's depth of frames.
            BrokenPipeError: The capture stack ended the stream; on an
                attached session, nobody serves the link any more.
            StreamChanged: An attached session's owner sent its stream.
            OpenRefused: The owner refused an attached session's seat, its
                line the message; every later call answers the same.
            OSError: A frame the stack could not hand over.
        """
        frame = Frame()
        rc = self._lib.nxs_frames_next(self._handle, timeout_ns, ctypes.byref(frame))
        if rc == -errno.ETIMEDOUT:
            raise TimeoutError("no frame within the timeout")
        self._check(rc)

        return frame

    def first(self, capture_file: str, bound_ns: int) -> Tuple[Optional[Frame], Tuple[str, ...]]:
        """The first frame of a session opened here, under the port's
        first-frame rule on the link's capture file: a silent first wait
        restarts the port's output under the session once. Each silence
        ends at `bound_ns`. Returns the frame, None where a silence passed,
        and the lines the restart said.

        Raises:
            FileNotFoundError: The capture file does not read.
            OSError: As `next` raises, a timeout aside.
        """
        frame = Frame()
        said = ctypes.create_string_buffer(_SAID_LEN)
        rc = self._lib.nxs_frames_first(self._handle, capture_file.encode(), bound_ns, ctypes.byref(frame), said,
                                        _SAID_LEN)
        lines = tuple(said.value.decode(errors="replace").splitlines())
        if rc == -errno.ENOENT:
            raise FileNotFoundError(errno.ENOENT, f"{capture_file}: no capture file nxs compose wrote")
        if rc != -errno.ETIMEDOUT:
            self._check(rc)

        return (frame if rc == 0 else None), lines

    def _check(self, rc: int) -> None:
        """Raise the error `rc` of a call on the session names, nothing for 0."""
        if rc == -errno.EAGAIN:
            raise BlockingIOError(errno.EAGAIN, "every frame of the session's depth is held: release one")
        if rc == -errno.EPIPE:
            raise BrokenPipeError("the capture stack ended the stream")
        if rc == -errno.ESTALE:
            raise StreamChanged(errno.ESTALE, "the link's owner sent its stream")
        if -rc in _SEAT_REFUSALS and (line := _refusal_line(self._lib)):
            raise OpenRefused(-rc, line)
        if rc != 0:
            raise OSError(-rc, os.strerror(-rc))

    def copy(self, frame: Frame, dst) -> None:
        """Copy the frame's whole image in its format into `dst` (a writable
        buffer of at least `frame_bytes` bytes, of any shape)."""
        length = memoryview(dst).nbytes
        rc = self._lib.nxs_frame_copy(self._handle, ctypes.byref(frame),
                                      (ctypes.c_ubyte * length).from_buffer(dst), length)
        if rc != 0:
            raise OSError(-rc, os.strerror(-rc))

    def release(self, frame: Frame) -> None:
        """Hand the frame's buffer back to the session."""
        rc = self._lib.nxs_frame_release(self._handle, ctypes.byref(frame))
        if rc != 0:
            raise OSError(-rc, os.strerror(-rc))

    def close(self) -> None:
        if self._handle is not None:
            self._lib.nxs_frames_close(self._handle)
            self._handle = None

    def __enter__(self) -> "Frames":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


def attach(port: str, link: str, memory: int) -> Frames:
    """A seat of `memory` (`FRAMES_COPIES`, `FRAMES_DEVICE`) on the frames
    the link's owner serves. The call never waits for the owner: the
    session's `next` does.

    Raises:
        LibraryMissing: libnxs is not installed for this platform.
        FileNotFoundError: Nobody serves the link.
        OpenRefused: A refusal libnxs names in a line, the message: a lone
            consumer holds the link (`EBUSY`).
        OSError: Another refusal: `EACCES`, `EINVAL`.
    """
    lib = _base._load()
    err = ctypes.c_int(0)
    handle = lib.nxs_frames_attach(port.encode(), link.encode(), int(memory), ctypes.byref(err))
    if handle:
        return Frames._of(lib, handle)
    if err.value == errno.ENOENT:
        raise FileNotFoundError(errno.ENOENT, f"{port}/{link}: nobody serves the link")
    line = _refusal_line(lib)
    if line:
        raise OpenRefused(err.value, line)
    raise OSError(err.value, f"{port}/{link}: {os.strerror(err.value)}")
