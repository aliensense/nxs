# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What a compose says of one NXS Pod, and the form of its steps. A step reads the NXS Pod with nothing held, and only
what it writes runs inside the hold of the port's bus (`Writer`): a program that reads samples on that bus waits for a
hold, its queue bridges a third of a second at 250 Hz, and reading an NXS Pod's values alone takes half of that."""

import contextlib
import errno
import time
from dataclasses import dataclass, field
from typing import Callable, ContextManager, Iterator, List, Optional, Tuple

from nxs._generated_constants import NxsMap
from nxs.personality.client import DeviceRefused
from nxs.personality.served_name import TypeUnread


@dataclass
class PodReport:
    """One pod's converge result: `actions` done to the device, `notes`
    observations independent of drift. `converged` derives from `actions` alone."""
    name: str
    link: str
    ok: bool = True
    actions: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    error: str = ""

    def lines(self) -> List[str]:
        """The pods step's lines of the report: the device and its route, then each action, each note and
        the error of a device that failed."""
        out = [f"{'✓' if self.ok else '✗'} {self.name} ({self.link})"]
        out += [f"    {line}" for line in (*self.actions, *self.notes)]

        return out + ([f"    {self.error}"] if not self.ok else [])

    def fail(self, e: Exception, link) -> None:
        """The report failed by `e`, raised over `link` (None before a link answered): the client's return tells a
        layout no push reaches and the wrong door, as `nxs up` words them. A type that did not read says so itself
        (`TypeUnread`)."""
        from nxs.camera.pod_source import client_refusal

        self.ok = False
        if isinstance(e, TypeUnread):
            self.error = str(e)
            return
        code = -e.errno if isinstance(e, OSError) and e.errno else None
        refused = client_refusal(code, link.bus, link.address) if link else None
        if refused:
            self.error = f"{refused.fact} — {refused.step}"
        elif link and code in SILENCES:
            # A join of its link by nxsd is one cause.
            self.error = f"it stopped answering on {link.describe()} ({e.strerror}) — nxs compose"
        else:
            self.error = f"{type(e).__name__}: {e}"

    def take(self, look: "PodReport") -> None:
        """What `look`, a step's own report, says, added to this one."""
        self.actions += look.actions
        self.notes += look.notes
        if not look.ok:
            self.ok, self.error = False, look.error


#: What a transfer ends in that nothing answers, as a negative errno: EREMOTEIO (121) from a Linux adapter, ENXIO or EIO
#: from others.
SILENCES = (-121, -errno.ENXIO, -errno.EIO)
#: How often and how far apart, in seconds, an NXS Pod is read whose load goes on: it follows one within 100 ms.
FOLLOW_TRIES = 6
FOLLOW_S = 0.02


class Moved(Exception):
    """The NXS Pod is no longer what the convergence read before the hold it writes in."""


class Writer:
    """The steps of one NXS Pod's convergence and the holds they write in. A step reads with nothing held. So each hold
    begins with a look at what its decision was made on, and a value read off one Click never lands in another that a
    program loaded meanwhile."""

    def __init__(self, transport, within: Callable[[], ContextManager[None]], dry_run: bool) -> None:
        self._transport = transport
        self._within = within
        self._dry_run = dry_run
        self._stood: Optional[Tuple] = None

    def run(self, report: PodReport, step: Callable[[PodReport, str, bool], object]):
        """What `step` answers, a step that says into the report it is given what it does, "would " before each action
        of a dry run. It runs dry first, and again inside `hold` where that look found something to write or failed.
        The look alone is the answer of a dry run, and of a pod that stands as declared."""
        self.look()
        found = PodReport(name=report.name, link=report.link)
        answer = step(found, "would ", True)
        if self._dry_run or (found.ok and not found.actions):
            report.take(found)
            return answer
        with self.hold():
            return step(report, "", False)

    def look(self) -> None:
        """Keep what the pod is before a step reads it: what it was before the convergence's first step, until a hold
        wrote. The count of its changes reads 0 while a load goes on, so that is waited out. A pod that never loaded
        what it stores reads 0 for good, and it stands as it is."""
        if self._stood is not None or self._dry_run:
            return
        for _again in range(FOLLOW_TRIES):
            self._stood = _standing(self._transport)
            _build, epoch, click = self._stood
            if epoch != 0 or click is None:
                return
            time.sleep(FOLLOW_S)

    @contextlib.contextmanager
    def hold(self) -> Iterator[None]:
        """The hold a step writes in, after its `look`. Moved where the pod is another by now, with nothing written."""
        with self._within():
            now = _standing(self._transport)
            if now != self._stood:
                raise Moved()
            self._stood = None
            yield


def _standing(transport) -> Tuple:
    """What tells one state of an NXS Pod from another: its firmware's build, the count of changes of its description,
    and its CLICK socket's state and CRC-32, which tell a pod that restarted and counts anew."""
    try:
        held = transport.read_socket(NxsMap.StoreSocket.CLICK)
        click = None if held is None else (held.state, held.crc)
    except DeviceRefused as refused:
        click = ("refused", refused.code)

    return transport.read_fw_version(), transport.read_descriptor_epoch(), click
