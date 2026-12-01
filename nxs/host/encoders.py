# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A host's encoder rows, the key `encoders` of `host.yaml`: one row per GStreamer element by its name, in
the order the host states them. A row states its codec, its element chain as a template, the session
encodings it takes from a device buffer, whether it encodes in hardware and the width multiple it encodes.
Both readers of `host.yaml` read the key here (`nxs.host.packages`,
`nxs.host.schema`)."""

from __future__ import annotations

import dataclasses
import string
from typing import Any, FrozenSet, Mapping, Tuple

#: The codecs a row encodes, each with the encoded stream it makes, a word of the camera family's encodings.
CODECS: Mapping[str, str] = {"h264": "h264", "jpeg": "mjpeg"}
#: The holes a chain names, each filled from the encoder's session and its rows: the frame's size, the rate,
#: the H.264 rate in kbit/s and in bit/s, and the JPEG quality.
HOLES = ("width", "height", "fps", "bitrate_kbps", "bitrate_bps", "jpeg_quality")
#: The keys of a row, and the ones it must name.
KEYS = ("codec", "chain", "takes", "hardware", "width_multiple")
REQUIRED = ("codec", "chain", "takes", "hardware")


@dataclasses.dataclass(frozen=True)
class EncoderRow:
    """One encoder a host states: its element, its codec, its chain as a template of `HOLES`, the session
    encodings it takes from a device buffer, whether it encodes in hardware and the width multiple it
    encodes."""

    element: str
    codec: str
    chain: str
    takes: Tuple[str, ...]
    hardware: bool
    width_multiple: int = 1


def rows(raw: Any) -> Tuple[EncoderRow, ...]:
    """The rows of the key `encoders` as read, in their order; none for no key. ValueError naming the key a
    row refuses, from `encoders`."""
    if raw is None:
        return ()
    if not isinstance(raw, Mapping) or not all(isinstance(name, str) and name for name in raw):
        raise ValueError(f"encoders {raw!r} is no mapping of encoder elements to their rows")
    return tuple(_row(str(element), row) for element, row in raw.items())


def holes(chain: str) -> FrozenSet[str]:
    """The holes `chain` names."""
    return frozenset(name for _text, name, _spec, _conversion in string.Formatter().parse(chain) if name)


def _row(element: str, raw: Any) -> EncoderRow:
    where = f"encoders.{element}"
    _keys(where, raw)
    for key, (holds, what) in _VALUES.items():
        if key in raw and not holds(raw[key]):
            raise ValueError(f"{where}.{key} {raw[key]!r} is no {what}")
    unfilled = sorted(holes(raw["chain"]) - set(HOLES))
    if unfilled:
        raise ValueError(f"{where}.chain names the hole {', '.join(unfilled)}; a chain names {', '.join(HOLES)}")
    return EncoderRow(element=element, codec=raw["codec"], chain=raw["chain"], takes=tuple(raw["takes"]),
                      hardware=raw["hardware"], width_multiple=raw.get("width_multiple", 1))


def _keys(where: str, raw: Any) -> None:
    """Refuse a row that is no mapping, lacks a key it must name or names one a row has not."""
    if not isinstance(raw, Mapping):
        raise ValueError(f"{where} is no mapping of the keys {', '.join(KEYS)}")
    lacking = next((key for key in REQUIRED if key not in raw), None)
    if lacking is not None:
        raise ValueError(f"{where} names no {lacking!r}; the keys of a row are {', '.join(KEYS)}")
    stray = next((key for key in raw if key not in KEYS), None)
    if stray is not None:
        raise ValueError(f"{where} names {stray!r}; the keys of a row are {', '.join(KEYS)}")


def _positive(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _chain(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        holes(value)
    except ValueError:
        return False
    return True


#: Each key's check and what its value is.
_VALUES = {
    "codec": (lambda value: value in CODECS, f"codec ({', '.join(CODECS)})"),
    "chain": (_chain, "chain of elements"),
    "takes": (lambda value: isinstance(value, list) and bool(value) and all(isinstance(w, str) and w for w in value),
              "list of session encodings"),
    "hardware": (lambda value: isinstance(value, bool), "true or false"),
    "width_multiple": (_positive, "width multiple (a positive number)"),
}

__all__ = ["CODECS", "EncoderRow", "HOLES", "KEYS", "REQUIRED", "holes", "rows"]
