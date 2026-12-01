# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The encodings a `frames` stream may carry in a drawing, the camera family's one table of them,
each a ROS image encoding or an encoded stream. A host's frames port carries the ones its frame
formats have an id for (the C ABI's `nxs_frame_format`), an owner hands each part out in one of them
(`OwnerFacts.encoding`), and an encoder's output is one of the encoded streams (`ENCODED`). The host
this tool runs on hands an encoder its rows as data (`host_rows`), and a frames offer hands them as plain
mappings (`offered_rows`). An encoder row is a candidate only where the machine's GStreamer holds each element
of its chain (`elements`, `present`), which the composition states as the root fact `ELEMENTS`."""

from __future__ import annotations

import subprocess
from typing import Any, Callable, FrozenSet, Iterable, Mapping, Sequence, Tuple

from nxs.host.encoders import CODECS, EncoderRow

#: One plane of 8-bit pixels, a monochrome sensor's or a colour frame's luma.
MONO8 = "mono8"
#: One plane of 16-bit pixels, little-endian, the pixel's value in its low bits.
MONO16 = "mono16"
#: One plane of three 8-bit channels a pixel, red first.
RGB8 = "rgb8"
#: The luma plane, then the interleaved chroma plane of half its rows.
NV12 = "nv12"
#: The colour mosaic, red at the first pixel, each pixel's top 8 bits.
BAYER_RGGB8 = "bayer_rggb8"
#: That mosaic at 16 bits a pixel, little-endian.
BAYER_RGGB16 = "bayer_rggb16"
#: One plane of four 8-bit channels a pixel, red first: a shared device buffer's alone.
RGBA8 = "rgba8"
#: The encoded streams, an encoder's outputs, each the stream of a codec a host encodes
#: (`nxs.host.encoders.CODECS`): an H.264 stream, one access unit a frame, and a stream of JPEG
#: images, one a frame.
ENCODED: Tuple[str, ...] = tuple(CODECS.values())
H264, MJPEG = ENCODED
#: The encodings.
ENCODINGS: Tuple[str, ...] = (MONO8, MONO16, RGB8, NV12, BAYER_RGGB8, BAYER_RGGB16, RGBA8, *ENCODED)
#: The root fact of the elements of the owner's encoder rows the machine's GStreamer holds, by name, sorted.
ELEMENTS = "elements"
#: The command that answers whether GStreamer's registry holds an element, by its presence alone: the exists
#: form also judges the version an element's library states against GStreamer's own, and refuses a vendor's.
INSPECT = ("gst-inspect-1.0",)


def elements(chain: str) -> Tuple[str, ...]:
    """The elements of a chain: the first word of each link that is no caps."""
    words = (link.split()[0] for link in chain.split("!") if link.split())

    return tuple(word for word in words if "/" not in word)


def present(names: Iterable[str], run: Callable[..., Any] = subprocess.run) -> FrozenSet[str]:
    """The elements of `names` GStreamer's registry holds (`gst-inspect-1.0 <name>` answers 0); none where the
    machine has no GStreamer tools."""
    try:
        return frozenset(name for name in names
                         if run([*INSPECT, name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                check=False).returncode == 0)
    except FileNotFoundError:
        return frozenset()


def held(rows: Sequence[EncoderRow]) -> Tuple[str, ...]:
    """The elements of `rows`' chains the machine's GStreamer holds, sorted: the fact `ELEMENTS` states."""
    return tuple(sorted(present({element for row in rows for element in elements(row.chain)})))


def host_rows() -> Tuple[str, Tuple[EncoderRow, ...]]:
    """The host this tool runs on, by its package's name, and the encoder rows its `host.yaml` states, in its
    order; no name and no row where no host package claims this machine (`nxs.discovery.hosts.claiming`)."""
    from nxs.discovery import hosts

    found = hosts.claiming()

    return (found.name, found.encoders()) if found is not None else ("", ())


def offered_rows(offered: Sequence[Mapping[str, Any]]) -> Tuple[EncoderRow, ...]:
    """The encoder rows a frames offer states as plain mappings (`nxs.camera.frames_offer`), in their order."""
    return tuple(EncoderRow(**row) for row in offered)
