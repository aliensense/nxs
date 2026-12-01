# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The encoder program's plan: an encoder node settled on its host's rows (`settle`), and the pipeline that
encodes its link's frames.

A row is a candidate only where the machine's GStreamer holds each element of its chain
(`nxs.camera.encodings.present`); a row with an absent element is skipped, in one line naming it where its
codec is one the encoder may settle to. The codec,
the rate and the quality are the node's declared rows, and the streams the inputs drawn on its `encoded`
output take narrow the codec. The plan's first line is the choice's CPU line where it has one. Its pipeline
is `nxssrc` on the link, then the row's chain with its holes filled. Both forms of the start end in one
function, `settled`.

By hand, the start reads the declaration, and takes the link, the session's size and rate and the camera's
order of encodings as arguments (`Session`):

    python3 -m aliensense_nxs_gstreamer.program suite.yaml enc --link cam0/A --width 1920 --height 1080 --fps 30 \
        --order rgb8,nv12

From the encoder block's row (`consumer`), it reads no declaration: the row states the node, the stream, the
pipeline and the plan's lines that compose settled, after `ROW`. Where the link's root holds its owner's row,
the start's `nxssrc` waits for that owner (`OWNED`). The start says the lines, binds the socket of
the node's `encoded` output and runs the program `nxs-encoder` on the pipeline, handed the listener
(`nxs.camera.listener.serve`) and, under a holder, the holder's descriptor, on which the program reports its
open and its frames.
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, FrozenSet, Mapping, Optional, Sequence, Tuple

from nxs.camera import listener
from nxs.camera.encodings import CODECS, elements, present
from nxs.camera.family import taken
from nxs.description import display

from . import settle
from .encoder import BLOCK, ENCODED_OUTPUT, PIXELS_PER_BIT

#: The bits a kbit/s counts.
BITS_PER_KBIT = 1000
#: The program's name, which its listener's lock line names.
PROGRAM = "nxs-encoder"
#: The first argument of a start from the encoder block's row.
ROW = "--row"
#: The property that keeps `nxssrc` waiting for the link's owner, never opening the link alone.
OWNED = "owned=true"


@dataclasses.dataclass(frozen=True)
class Session:
    """What the program is handed beside the declaration: the link `nxssrc` reads, the session's size and rate,
    and the camera's encodings in its order."""

    port: str
    link: str
    width: int
    height: int
    fps: int
    order: Tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class Plan:
    """The settled encoder: the lines the program prints first, the session's encoding, the row, the stream it
    makes and the pipeline description that makes it."""

    lines: Tuple[str, ...]
    encoding: str
    row: Any
    stream: str
    pipeline: str


def plan(graph, node: str, host: str, rows: Sequence[Any], held: FrozenSet[str], session: Session) -> Plan:
    """The encoder `node` of the declared `graph` settled on `host`'s `rows` (`settled`): its rows as declared,
    and the streams the inputs drawn on its output take (`nxs.camera.family.taken`)."""
    return settled(node, host, rows, held, session, graph.nodes[node].values, taken(graph, (node, ENCODED_OUTPUT)))


def settled(node: str, host: str, rows: Sequence[Any], held: FrozenSet[str], session: Session,
            declared: Mapping[str, int], outputs: Optional[Sequence[str]]) -> Plan:
    """The encoder `node` settled on `host`'s `rows`, each a candidate where `held` holds its elements, with its
    rows `declared` and `outputs` the streams the inputs on its output take, None for none stated: the one
    function both forms of the start end in. Refused (`nxs.blocks.Refused`) where no row takes the session."""
    lacked = tuple((row, element) for row in rows if (element := _absent(row, held)))
    usable = tuple(row for row in rows if not _absent(row, held))
    encoder = settle.Encoder(node, host, usable, codec=_word(declared, "codec"), outputs=outputs, absent=lacked)
    skipped = tuple(f"{node}: the {host} host's row {row.element} is skipped, since this machine's GStreamer "
                    f"holds no {element}" for row, element in encoder.skipped)
    encoding = settle.session(f"{session.port}/{session.link}", session.order, session.width, (encoder,))
    choice = encoder.choose(encoding, session.width)
    chain = choice.row.chain.format(**_holes(declared, session))

    return Plan(lines=((choice.line,) if choice.line else ()) + skipped, encoding=encoding, row=choice.row,
                stream=CODECS[choice.row.codec],
                pipeline=f"nxssrc port={session.port} link={session.link} ! {chain}")


def _absent(row: Any, held: FrozenSet[str]) -> Optional[str]:
    """The first element of the row's chain `held` lacks, None where it holds every one."""
    return next((element for element in elements(row.chain) if element not in held), None)


def _value(declared: Mapping[str, int], name: str) -> int:
    """The block's row `name` as declared, else its default."""
    return declared.get(name, BLOCK.describe().row(name).default)


def _word(declared: Mapping[str, int], name: str) -> str:
    """A named row's word as declared, else its default's."""
    return display(BLOCK.describe().row(name), _value(declared, name))


def _holes(declared: Mapping[str, int], session: Session) -> dict:
    """The values a chain's holes take: the session's size and rate, the declared rate, an eighth of a bit a
    pixel where it is unset, and the declared quality."""
    kbps = _value(declared, "bitrate") or max(
        1, session.width * session.height * session.fps // PIXELS_PER_BIT // BITS_PER_KBIT)

    return {"width": session.width, "height": session.height, "fps": session.fps, "bitrate_kbps": kbps,
            "bitrate_bps": kbps * BITS_PER_KBIT, "jpeg_quality": _value(declared, "jpeg_quality")}


def main(argv: Optional[Sequence[str]] = None, popen: Callable[..., Any] = subprocess.Popen) -> int:
    """The start, by hand or from a row (`ROW`): the plan's lines, then the program on its pipeline; the
    program's exit status, an interrupt's and a SIGTERM's too, 1 for a program not built, a plan the
    declaration or the rows refuse, or an output another process serves."""
    from . import install

    given = list(sys.argv[1:] if argv is None else argv)
    from_row = given[:1] == [ROW]
    args = _row_parser().parse_args(given[1:]) if from_row else _parser().parse_args(given)
    built = install.encoder_path(os.environ)
    if not built.is_file():
        print(f"{args.node}: the encoder program is not built on this host\n  - nxs install {install.NAME}",
              file=sys.stderr)
        return 1
    started = (tuple(args.lines), args.stream, args.pipeline) if from_row else _by_hand(args)
    if started is None:
        return 1
    lines, stream, pipeline = started
    if from_row:
        pipeline = _served(pipeline)
    for line in lines:
        print(line)
    # An output that is no terminal holds the lines in its buffer, behind the program's own.
    sys.stdout.flush()

    return _run(built, args.node, stream, pipeline, popen)


def _by_hand(args: argparse.Namespace) -> Optional[Tuple[Tuple[str, ...], str, str]]:
    """The plan of a start by hand, its lines, stream and pipeline, on the declaration and this host's rows;
    None, said, where the declaration or the rows refuse it."""
    from nxs.blocks import Refused
    from nxs.camera.encodings import host_rows
    from nxs.suite import schema
    from nxs.suite.schema_base import DeclarationError

    host, rows = host_rows()
    try:
        found = plan(schema.load(args.declaration).graph, args.node, host, rows,
                     present({element for row in rows for element in elements(row.chain)}), _session(args))
    except (Refused, DeclarationError) as refused:
        print(refused, file=sys.stderr)
        return None

    return found.lines, found.stream, found.pipeline


def _served(pipeline: str) -> str:
    """`pipeline` with its `nxssrc` told to wait for the link's owner (`OWNED`), where the current generation's
    root of its port holds the row that claims its link (`listener.owned`); as it is otherwise."""
    source, bar, rest = pipeline.partition(" ! ")
    words = dict(word.partition("=")[::2] for word in source.split()[1:])
    if not source.startswith("nxssrc ") or not listener.owned(words.get("port", ""), words.get("link", "")):
        return pipeline

    return f"{source} {OWNED}{bar}{rest}"


def _run(built: Path, node: str, stream: str, pipeline: str, popen: Callable[..., Any]) -> int:
    """The program on `pipeline`, making `stream`, handed the listener of the node's output (`listener.serve`),
    which closes at its end."""
    return listener.serve(node, ENCODED_OUTPUT, PROGRAM,
                          lambda fd: [str(built), listener.FRAMES_FD, str(fd), node, ENCODED_OUTPUT, stream, pipeline],
                          f"{node}.{ENCODED_OUTPUT}", popen)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=f"python3 -m {__name__}", description="Run an encoder node's program.")
    parser.add_argument("declaration", help="the declaration, suite.yaml")
    parser.add_argument("node", help="the encoder node")
    parser.add_argument("--link", required=True, help="the link nxssrc reads, <port>/<link>")
    parser.add_argument("--width", type=int, required=True, help="the session's width")
    parser.add_argument("--height", type=int, required=True, help="the session's height")
    parser.add_argument("--fps", type=int, required=True, help="the session's rate")
    parser.add_argument("--order", required=True, help="the camera's encodings in its order, rgb8,nv12")
    return parser


def _row_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=f"python3 -m {__name__} {ROW}",
                                     description="Run an encoder node's program as its row states it.")
    parser.add_argument("node", help="the encoder node")
    parser.add_argument("stream", help="the stream it makes, h264 or mjpeg")
    parser.add_argument("pipeline", help="the pipeline compose settled")
    parser.add_argument("lines", nargs="*", help="the lines the start says first")
    return parser


def _session(args: argparse.Namespace) -> Session:
    port, _, link = args.link.partition("/")

    return Session(port=port, link=link, width=args.width, height=args.height, fps=args.fps,
                   order=tuple(args.order.split(",")))


__all__ = ["Plan", "ROW", "Session", "main", "plan", "settled"]

if __name__ == "__main__":
    sys.exit(main())
