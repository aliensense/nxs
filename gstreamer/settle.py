# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The encoder's settle law: the host row an encoder composes on, and the encoding a camera's session
takes. The host's rows come in as data, each as `nxs.host.encoders.EncoderRow` states it, in the order the
host states them.

An encoder's codec `auto` settles to the host's first hardware row that takes the session, a pinned codec
to its own rows, and the inputs drawn on the encoder's output narrow the codecs to the streams they take. A
session no hardware row takes, by its encoding or by a width that is no multiple of the row's, composes on
the host's CPU row of the codec: the codec of the first hardware row, else of the first row. The choice then
carries the line compose prints, which names a hardware row the host states and this machine lacks an
element of. A camera's session takes the first encoding of its own order that every
consumer takes from a device buffer on a hardware row, a consumer with no hardware row taking its CPU rows',
else the first that every consumer takes on any row."""

from __future__ import annotations

import dataclasses
from typing import Any, Optional, Protocol, Sequence, Tuple

from nxs.blocks import Refused
from nxs.camera.encodings import CODECS

from .encoder import AUTO, ENCODED_OUTPUT, FRAMES


@dataclasses.dataclass(frozen=True)
class Choice:
    """An encoder's settled row, and the line compose prints where it is the host's CPU row, None for a
    hardware row."""

    row: Any
    line: Optional[str] = None


class Consumer(Protocol):
    """A consumer of a camera's frames, as the session's settle reads it: its input by `<node>.<port>`, and
    the encodings it takes on any row."""

    @property
    def name(self) -> str:
        """Its input, `<node>.<port>`."""

    @property
    def encodings(self) -> Tuple[str, ...]:
        """The encodings it takes on any row, in its order."""

    def takes(self, encoding: str, width: int, hardware: bool) -> bool:
        """Whether it takes a session of `encoding` and `width`, on a hardware row where `hardware` holds."""


class Input:
    """A consumer that takes the frames as they come, in the encodings its row states."""

    def __init__(self, name: str, encodings: Sequence[str]) -> None:
        self._name = name
        self._encodings = tuple(encodings)

    @property
    def name(self) -> str:
        return self._name

    @property
    def encodings(self) -> Tuple[str, ...]:
        return self._encodings

    def takes(self, encoding: str, width: int, hardware: bool) -> bool:
        """Whether its row states `encoding`."""
        del width, hardware
        return encoding in self._encodings


class Encoder:
    """An encoder node on one host: its name, the host's name and rows, its codec, the streams the inputs
    on its output share, None where none is drawn, and the host's rows this machine lacks an element of,
    each with that element. Refused where those inputs take no stream of the codecs it may settle to."""

    def __init__(self, node: str, host: str, rows: Sequence[Any], codec: str = AUTO,
                 outputs: Optional[Sequence[str]] = None, absent: Sequence[Tuple[Any, str]] = ()) -> None:
        self._node = node
        self._host = host
        self._codec = codec
        self._outputs = None if outputs is None else tuple(outputs)
        self._rows = tuple(row for row in rows if row.codec in self._codecs())
        self._absent = tuple(absent)

    @property
    def name(self) -> str:
        return f"{self._node}.{FRAMES}"

    @property
    def encodings(self) -> Tuple[str, ...]:
        return tuple(dict.fromkeys(encoding for row in self._rows for encoding in row.takes))

    @property
    def skipped(self) -> Tuple[Tuple[Any, str], ...]:
        """The host's rows this machine lacks an element of, each with that element, among the codecs the
        encoder may settle to: a row of another codec is no candidate, so its absence moves no choice."""
        return tuple((row, element) for row, element in self._absent if row.codec in self._codecs())

    def takes(self, encoding: str, width: int, hardware: bool) -> bool:
        """Whether a row takes a session of `encoding` and `width`: a hardware row where `hardware` holds
        and the encoder has one, else any row."""
        rows = self._hardware() if hardware and self._hardware() else self._rows

        return any(_fits(row, encoding, width) for row in rows)

    def choose(self, encoding: str, width: int) -> Choice:
        """The row a session of `encoding` and `width` composes on: the first hardware row that takes it,
        else the CPU row (`_cpu`)."""
        found = next((row for row in self._hardware() if _fits(row, encoding, width)), None)

        return Choice(found) if found is not None else self._cpu(encoding, width)

    def _cpu(self, encoding: str, width: int) -> Choice:
        """The CPU row of the first hardware row's codec, else of the first row's, that takes a session of
        `encoding` and `width`, with its line. Refused where the host states no such row."""
        first = self._hardware() or self._rows
        codec = first[0].codec if first else self._codecs()[0]
        cpu = next((row for row in self._rows if row.codec == codec and not row.hardware
                    and _fits(row, encoding, width)), None)
        if cpu is None:
            raise Refused(f"{self._node}: the {self._host} host states no {codec} row that takes {encoding}")

        return Choice(cpu, f"{self._node}: {codec} composes on the CPU row {cpu.element} of the {self._host} host, "
                           f"since {self._why(codec, encoding, width)}")

    def _codecs(self) -> Tuple[str, ...]:
        """The codecs the encoder may settle to: the pinned one, else every one, narrowed by the outputs."""
        codecs = tuple(CODECS) if self._codec == AUTO else (self._codec,)
        if self._outputs is None:
            return codecs
        narrowed = tuple(codec for codec in codecs if CODECS[codec] in self._outputs)
        if not narrowed:
            raise Refused(f"{self._node}.codec {self._codec} makes {', '.join(CODECS[c] for c in codecs)}, and the "
                          f"inputs of {self._node}.{ENCODED_OUTPUT} take {', '.join(self._outputs)}")

        return narrowed

    def _hardware(self) -> Tuple[Any, ...]:
        return tuple(row for row in self._rows if row.hardware)

    def _why(self, codec: str, encoding: str, width: int) -> str:
        """Why no hardware row of `codec` takes a session of `encoding` and `width`: the first one's
        encodings, else its width multiple; where none is usable, the element this machine lacks for the
        first one the host states, else the host's lack of one."""
        row = next((row for row in self._hardware() if row.codec == codec), None)
        if row is None:
            return self._unusable(codec)
        if encoding not in row.takes:
            return f"its hardware row {row.element} takes {', '.join(row.takes)} and the session is {encoding}"

        return (f"its hardware row {row.element} takes a width that is a multiple of {row.width_multiple} and the "
                f"session is {width} wide")

    def _unusable(self, codec: str) -> str:
        """Why the encoder has no hardware row of `codec`: the element this machine lacks for the host's
        first one, else the host states none."""
        lacked = next(((row, element) for row, element in self._absent if row.hardware and row.codec == codec), None)
        if lacked is None:
            return f"the host states no hardware {codec} row"

        return f"this machine's GStreamer holds no {lacked[1]} for its hardware row {lacked[0].element}"


def session(source: str, order: Sequence[str], width: int, consumers: Sequence[Consumer]) -> str:
    """The encoding a camera's session of `width` takes: the first of the camera's `order`, the one it pins
    alone where it pins one, that every consumer takes on a hardware row, else on any row. Refused where no
    encoding of `order` is one every consumer takes, naming the camera's output `source`, what it makes and
    what each consumer takes: a `linux` host's colour camera, whose session is its mosaic, into an encoder."""
    for hardware in (True, False):
        found = next((encoding for encoding in order
                      if all(consumer.takes(encoding, width, hardware) for consumer in consumers)), None)
        if found is not None:
            return found

    taken = ", and ".join(f"{consumer.name} takes {', '.join(consumer.encodings)}" for consumer in consumers)
    raise Refused(f"{source} makes {', '.join(order)}, and {taken}")


def _fits(row: Any, encoding: str, width: int) -> bool:
    """Whether `row` takes a session of `encoding` and `width`."""
    return encoding in row.takes and width % row.width_multiple == 0


__all__ = ["Choice", "Consumer", "Encoder", "Input", "session"]
