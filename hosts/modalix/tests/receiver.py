# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The receiver a Modalix port's two links share, as the conformance run on fakes plays it: a model of the counts
the board read, not of the silicon.

The receiver counts the streams it started. Under the shipped kernel's rule (RULE_0004) only virtual channel 0,
link B's, counts. A stream start while the count is empty runs the receiver's init, and a stop runs the receiver's
stop wherever the count is empty after it, a stop of a link it never counted among them: that stop ends every
stream under it. Each init takes a D-PHY reference and each stop gives one back, so an init is cold, with its
`data rate :` line, where no reference was held. Under RULE_0005 every channel counts.

The NXS Hub's mode is the case's: a pull leaves the pair's mode with a link lost, and a construction resets the
NXS Hub into the mode of the links that lock. A cold init in the pair's mode with a link lost faults: one frame, then
none. Every other start streams. The board read each count this model fits (test_receiver); the depths behind them
are inferred, and why a cold init in that mode faults is not explained."""

from __future__ import annotations

from typing import Iterable, List, Set

#: The shipped kernel's rule: the receiver counts link B's channel alone.
RULE_0004 = "0004"
#: The rule that counts every channel's stream.
RULE_0005 = "0005"
#: The link on the receiver's virtual channel 0.
CHANNEL_0 = "B"
#: The NXS Hub's modes: the pair's, the pair's with a link lost, a lone link's.
PAIR = "pair"
PAIR_LOST = "pair with a link lost"
SINGLE = "single"
#: What a stream start gives its consumer.
STREAMS = "streams"
FAULTS = "faults"


class Receiver:
    """The shared receiver under `rule`, its NXS Hub in the pair's mode: its count, its D-PHY references, the
    streams that run, and the cold inits it made (`data_rates`)."""

    def __init__(self, rule: str = RULE_0004) -> None:
        self._rule = rule
        self._counted: Set[str] = set()
        self._depth = 0
        self._streaming: Set[str] = set()
        self._mode = PAIR
        self._data_rates = 0

    def start(self, link: str) -> str:
        """Link `link`'s stream started: STREAMS, or FAULTS for a cold init in the pair's mode with a link lost."""
        cold = not self._counted and self._depth == 0
        if not self._counted:
            self._depth += 1
            self._data_rates += cold
        if self._rule == RULE_0005 or link == CHANNEL_0:
            self._counted.add(link)
        self._streaming.add(link)
        return FAULTS if cold and self._mode == PAIR_LOST else STREAMS

    def stop(self, link: str) -> List[str]:
        """Link `link`'s stream stopped: the links whose stream the stop ends, `link` among them."""
        self._counted.discard(link)
        ended = {link}
        if not self._counted:
            self._depth = max(self._depth - 1, 0)
            ended |= self._streaming
        self._streaming -= ended
        return sorted(ended)

    def pull(self) -> None:
        """A link's coax pulled: the NXS Hub stays in the pair's mode with that link lost."""
        self._mode = PAIR_LOST

    def construct(self, links: Iterable[str]) -> None:
        """The port's construction on `links`, the links that lock: the NXS Hub reset into their mode, then its
        delivery check, each link's stream started and stopped in declared order."""
        ordered = sorted(links)
        self._mode = PAIR if len(ordered) > 1 else SINGLE
        for link in ordered:
            self.start(link)
        for link in ordered:
            self.stop(link)

    @property
    def data_rates(self) -> int:
        """The cold inits so far: the kernel's `data rate :` lines."""
        return self._data_rates

    @property
    def depth(self) -> int:
        """The D-PHY references held, as the model infers them."""
        return self._depth

    @property
    def streaming(self) -> List[str]:
        """The links whose stream runs."""
        return sorted(self._streaming)
