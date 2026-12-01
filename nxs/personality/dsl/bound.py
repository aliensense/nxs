"""The bound of a cam personality's run per commit kind: its waits, its transfers at the bus rate and one retry ladder."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Tuple

#: The pod bus runs I²C fast mode.
POD_BUS_HZ = 400_000
#: The start, the stop and the controller's setup of one transfer.
XFER_SETUP_US = 20
#: The margin on the transfers alone: the run thread yields to the sensor
#: runner between them, and the far side of the serializer's control channel
#: stretches the clock. A sleep and a poll are bounds by themselves.
XFER_MARGIN_PERCENT = 125


def xfer_us(payload_bytes: int) -> int:
    """The microseconds one I²C transfer of `payload_bytes` takes at the pod
    bus's rate: ten clocks a byte, the address byte included, plus the setup."""
    return (payload_bytes + 1) * 10 * 1_000_000 // POD_BUS_HZ + XFER_SETUP_US


class _Bound:
    """The longest a run of each action takes, summed as a run of the action
    spends it, in microseconds: its sleeps, its polls at their timeout and
    its transfers with the margin. A frame holds the time of one traced
    block: the unconditional part under `None`, and what a nested select
    spends for one value of its parameter under `(parameter, value)`. Two
    selects on one parameter therefore add per value, and a run's worst case
    is the longest value's sum, not the sum of each select's longest block.
    The action dispatch keeps one frame per action; the probe's time belongs
    to the configure action alone, which runs the probe first."""

    def __init__(self) -> None:
        self._frames: List[Dict[Any, int]] = [{}]
        self._actions: Dict[int, Dict[Any, int]] = {}
        self._probe_us = 0

    def wait(self, us: int) -> None:
        """One sleep or one poll's timeout of `us` in the block being traced."""
        frame = self._frames[-1]
        frame[None] = frame.get(None, 0) + us

    def xfer(self, payload_bytes: int) -> None:
        """One transfer of `payload_bytes` in the block being traced, with the margin."""
        self.wait(-(-xfer_us(payload_bytes) * XFER_MARGIN_PERCENT // 100))

    def end_probe(self) -> None:
        """The probe ends here: what the trace spent so far is the probe's."""
        self._probe_us += self._frames[0].pop(None, 0)

    def block(self, param: str, values, run: Callable[[], None], action_param: str) -> None:
        """Trace `run`, one select block of `param` that `values` dispatch
        to, and fold its time into the frame around it, or into the actions'
        frames for the action dispatch."""
        self._frames.append({})
        run()
        frame = self._frames.pop()
        if param == action_param and len(self._frames) == 1:
            for value in values:
                _fold(self._actions.setdefault(int(value), {}), frame, None)
            return
        _fold(self._frames[-1], frame, [(param, int(value)) for value in values])

    def by_kind(self) -> Tuple[int, int, int]:
        """The bound of each commit kind in ms, `ParamKind` order: APPLY the
        apply action, RUN the configure, the timing or the trigger and the
        apply that settles it, GATE the park or the start. Each
        adds its register retry ladder once, the apply's fast one or the
        bring-up one. A program with no action dispatch runs whole on every
        kind."""
        from nxs._generated_constants import Personality
        from nxs.records.fields import ACTIONS

        fast = Personality.MAP_REG_RETRIES * Personality.MAP_REG_RETRY_DELAY_MS
        slow = Personality.CAM_REG_RETRIES * Personality.CAM_REG_RETRY_DELAY_MS
        shared = _worst(self._frames[0])

        def total(name: str) -> int:
            if not self._actions:
                return self._probe_us + shared
            probe = self._probe_us if name == "configure" else 0
            return probe + shared + _worst(self._actions.get(ACTIONS[name], {}))

        apply = _ms(total("apply")) + fast
        run = _ms(max(total("configure"), total("timing"), total("trigger"))) + slow + apply
        gate = _ms(max(total("park"), total("start"))) + slow
        return apply, run, gate


def _ms(us: int) -> int:
    """`us` as whole milliseconds, rounded up."""
    return -(-us // 1000)


def _fold(into: Dict[Any, int], frame: Dict[Any, int], keys) -> None:
    """Add `frame`'s time into `into`: its unconditional part under each of
    `keys`, or under `None` for a block of the action dispatch; the parts a
    nested select keyed stay under their key."""
    for key, us in frame.items():
        targets = (keys or [None]) if key is None else [key]
        for target in targets:
            into[target] = into.get(target, 0) + us


def _worst(frame: Dict[Any, int]) -> int:
    """The longest run of a frame: its unconditional part plus, for each
    parameter a nested select dispatches on, its longest value's."""
    longest: Dict[str, int] = {}
    for key, us in frame.items():
        if key is not None:
            longest[key[0]] = max(longest.get(key[0], 0), us)
    return frame.get(None, 0) + sum(longest.values())
