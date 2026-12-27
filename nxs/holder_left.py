# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What took each resource of a root down last, as its holder keeps it (`nxs.holder`) from the lines the
kernel says of the root: the failed step, or its loss under the running root. The holder starts a root's
record again at each bring-up it asks, with a new `Left`."""

from __future__ import annotations

import dataclasses
import re
from typing import Dict, Optional, Set

from nxs import blocks

#: The kernel's line of a resource's step that failed, the bring-up going on without that resource.
_FAILED = re.compile(r"^(?P<schedule>[a-z-]+) (?P<index>\d+): (?P<step>.+) failed \((?P<cause>.*)\), going on$")
#: The kernel's line that then takes the resource down, by the name its image's resource row states.
_LEFT = re.compile(r"^(?P<resource>\S+): down, going on without it$")
#: The kernel's line of each resource it takes down, with why.
_DOWN = re.compile(r"^(?P<resource>\S+): down, (?P<why>.+)$")
#: The why of the take-down a failed step makes, said after its `_LEFT` line, and of a resource lost under
#: the running root, its readiness read clear.
_STEPPED, _LOST = "a step failed", "not ready"
#: A cause that is a bare code, `errno ENODEV (19)`.
_CODE = re.compile(r"^errno \w+ \((?P<code>\d+)\)$")


@dataclasses.dataclass
class Left:
    """What took each resource of a root down last, by its name: the failed step (`steps`), else its loss under
    the running root (`lost`); and the step a line named last, which the take-down line behind it means."""

    steps: Dict[str, blocks.StepEnded] = dataclasses.field(default_factory=dict)
    lost: Set[str] = dataclasses.field(default_factory=set)
    failed: Optional[blocks.StepEnded] = None

    def heard(self, line: str) -> None:
        """Take the kernel's `line`: the step a resource's failed step names (`_FAILED`), and at each line that
        takes a resource down what did: that step at the failed step's line (`_LEFT`), else its loss where its
        readiness read clear (`_LOST`), else nothing. The failed step's own take-down line after `_LEFT`
        (`_STEPPED`) changes nothing."""
        if (failed := _FAILED.match(line)) is not None:
            code = _CODE.match(failed["cause"])
            self.failed = blocks.StepEnded(failed["step"], int(code["code"]) if code else 0,
                                           "" if code else failed["cause"], failed["schedule"], int(failed["index"]))
        elif (left := _LEFT.match(line)) is not None:
            self._took_down(left["resource"], self.failed, False)
        elif (down := _DOWN.match(line)) is not None and down["why"] != _STEPPED:
            self._took_down(down["resource"], None, down["why"] == _LOST)

    def forget(self, resource: str) -> None:
        """Keep nothing of `resource`, which a bring-up or a join runs again."""
        self.steps.pop(resource, None)
        self.lost.discard(resource)

    def _took_down(self, resource: str, step: Optional[blocks.StepEnded], lost: bool) -> None:
        """Keep what took `resource` down last, in place of what took it down before."""
        self.forget(resource)
        if step is not None:
            self.steps[resource] = step
        if lost:
            self.lost.add(resource)


__all__ = ["Left"]
