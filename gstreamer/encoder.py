# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The `gstreamer` node's block type `encoder`: a camera's frames in, an encoded stream out. Its `frames`
input states the session encodings it takes in its order of preference, NV12 first, the one every hardware
row of a shipped host takes from a device buffer. Its `encoded` output states the encoded streams. Its row
`codec` is `auto`, which compose settles to the host's first hardware row that takes the session, or the
codec it pins (`settle`). `bitrate` and `jpeg_quality` read as the camera node's parameters of the same
names: `bitrate` 0 is an eighth of a bit a pixel. Drawn on a host's frames output, the block is a consumer of
that link's root, and its row starts the encoder program (`consumer`)."""

from __future__ import annotations

from typing import Dict, Optional

from nxs._generated_constants import NxsMap
from nxs.camera.encodings import CODECS, ENCODED, MONO8, NV12, RGB8
from nxs.description import Description
from nxs.records.identity import IdentityHead
from nxs.records.parameters import Parameter, ParamId, ParamKind, named_row
from nxs.records.ports import Port
from nxs.records.present import RowPresentation

PortType, PortDirection = NxsMap.PortType, NxsMap.PortDirection
#: The node type a declaration names the block by.
TYPE = "encoder"
#: The input that takes a camera's frames and the output that serves the encoded stream.
FRAMES, ENCODED_OUTPUT = "frames", "encoded"
#: The codec row's word for the codec compose settles.
AUTO = "auto"
#: The codec row's words: the settled codec, then each codec a host encodes.
CODEC_WORDS = (AUTO, *CODECS)
#: The session encodings the input takes, in its order of preference.
TAKES = (NV12, RGB8, MONO8)
#: The H.264 rate a 32-bit row in bit/s carries, in kbit/s.
BITRATE_MAX_KBPS = (2 ** 32 - 1) // 1000
#: The pixels an unset rate spends one bit on: `bitrate` 0 is an eighth of a bit a pixel.
PIXELS_PER_BIT = 8
#: The JPEG quality, lowest, highest and unset.
JPEG_QUALITY_MIN, JPEG_QUALITY_MAX, JPEG_QUALITY_DEFAULT = 1, 100, 85


def _span(name: str, unit: str, floor: int, top: int, default: int) -> Parameter:
    """A row that takes any whole value from `floor` to `top`."""
    return Parameter(name=name, unit=unit, id=ParamId.CUSTOM, kind=ParamKind.RUN, values=(floor, top, 1),
                     default=default, is_range=True, present=RowPresentation(unit=unit, exponent=0))


class EncoderBlock:
    """The block of the type `encoder`: its ports, its rows and its row as a consumer of a root."""

    def describe(self) -> Description:
        """The block's description: the `frames` input, the `encoded` output and the rows."""
        rows = (named_row(f"{FRAMES}_encoding", TAKES), named_row(f"{ENCODED_OUTPUT}_encoding", ENCODED),
                named_row("codec", CODEC_WORDS), _span("bitrate", "kbps", 0, BITRATE_MAX_KBPS, 0),
                _span("jpeg_quality", "", JPEG_QUALITY_MIN, JPEG_QUALITY_MAX, JPEG_QUALITY_DEFAULT))

        return Description(IdentityHead(compatible=TYPE, product=TYPE),
                           ports=(Port(FRAMES, PortType.FRAMES, PortDirection.INPUT),
                                  Port(ENCODED_OUTPUT, PortType.FRAMES, PortDirection.OUTPUT)), rows=rows)

    def options(self, _view) -> Dict[str, object]:
        """The choices a declaration may set beyond the rows: none."""
        return {}

    def compose(self, solved) -> Optional[object]:
        """The block's plan as a consumer of the root `solved` is planned in: the encoder program's row
        (`consumer.plan`), None where its frames come from no link of the root."""
        from . import consumer

        return consumer.plan(solved)


BLOCK = EncoderBlock()
