# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The words of a failed probe, one table for both connectors of an NXS
Pod: the `mikrobus` socket's Click and the `head`'s camera. A row is keyed
on the connector, the door's `PROBE` verdict and whether the probe latched
an address. A probe on SPI latches none, and an empty socket reads MISMATCH
there, so its words say both checks."""

from __future__ import annotations

from typing import Optional, Tuple

from nxs._generated_constants import NxsMap

_V = NxsMap.ProbeVerdict
_CLICK_ABSENT = "see that the Click is installed and pushed down"
_CLICK_WRONG = "the one the declaration names"
_HEAD_SILENT = "no head answers"
_HEAD_WRONG = "the head on "


def fact(connector: str, verdict: int, what: str, where: str, addr: Optional[int] = None,
         link: Optional[str] = None) -> Optional[Tuple[str, str]]:
    """A failed probe's `(fact, step)`, None for a verdict that names no
    failure. `what` names the personality, `where` the connector as the
    caller names the NXS Pod (`its socket`, `the NXS Pod's socket`, `its
    head connector`, `NXS Pod nxs-pod-cam1-a`). `addr` is the address the
    probe latched, None for none. `link` names the head's link, None where
    the caller names none."""
    if connector == "head":
        return _head(verdict, what, where, addr, link)
    if verdict == _V.SILENT:
        return f"no Click answers in {where}", _CLICK_ABSENT
    if verdict != _V.MISMATCH:
        return None
    if not addr:
        return (f"no Click answers in {where}, or it is not {_CLICK_WRONG}",
                f"{_CLICK_ABSENT}, and that it is {_CLICK_WRONG}")
    return (f"the Click in {where} answers at {addr:#04x} and fails the probe of {what}",
            f"see that the Click is {_CLICK_WRONG}")


def _head(verdict: int, what: str, where: str, addr: Optional[int],
          link: Optional[str]) -> Optional[Tuple[str, str]]:
    """The head's rows of `fact`."""
    if verdict == _V.SILENT:
        at = f" at {addr:#04x}" if addr else ""
        step = f"check the cable and power on link {link}" if link else "check the cable and power of the head"
        return f"{_HEAD_SILENT}{at} on {where}", step
    if verdict == _V.MISMATCH:
        return f"{_HEAD_WRONG}{where} answers and fails the probe of {what}", f"see that the head is {_CLICK_WRONG}"
    return None
