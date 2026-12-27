# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The name a device serves for a personality, and the personality it names.
The I²C store directory serves a name's first 8 bytes, and Cyphal the whole
name. Two personalities may share their first 8 letters: the type the running
image's `IDENTITY` record names tells them apart."""

import itertools
import zlib
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from nxs._generated_constants import NxsMap
from nxs.image import NAME_CHARS_MAX

#: The bytes of a name a store directory's entry holds.
SHOWN = NxsMap.STORE_ENTRY_SIZE - NxsMap.StoreEntry.NAME


def cuts_names(client) -> bool:
    """Whether the store entries `client` reads carry a name's first `SHOWN` bytes alone: over I²C, where it has
    an address. Cyphal serves each name whole."""
    return getattr(client, "address", None) is not None


def names_personality(served: str, name: str) -> bool:
    """Whether the name a device serves names the personality `name`: the whole name, or its first `SHOWN`
    bytes. A served name shorter than that is a whole one. The C++ twin is `names_personality`
    (`src/personality/client/I2cPod.cpp`)."""
    return bool(served) and served in (name, name[:SHOWN])


class TypeUnread(RuntimeError):
    """The type of the click personality a pod runs did not read, and its cut name may be the declared one's: the
    tool cannot say whether it is."""

    def __init__(self, runs: "Served"):
        super().__init__(f"the type of its Click {runs.name} does not read: {runs.unread} — run again, and "
                         f"nxs <nxs-pod> run reboot where it stays")


@dataclass(frozen=True)
class Served:
    """The name a pod serves for the click personality it runs, "" where it runs none or names none."""

    name: str
    #: Whether the name may be a longer one's first `SHOWN` bytes.
    cut: bool = False
    #: The type the running image's `IDENTITY` record names, read where the name may be cut; "" where it is not known.
    type: str = ""
    #: Why the read of that type failed, "" where it did not: a read that failed is no answer.
    unread: str = ""

    def names(self, name: str, *types: str) -> bool:
        """Whether this is the personality `name`, of one of `types`. A name that may be cut names none while its
        type is not known: it may be another one's of the same first letters."""
        if not self.cut:
            return bool(name) and self.name == name
        return names_personality(self.name, name) and bool(self.type) and self.type in types

    def spelled(self) -> str:
        """The name as the type of the image spells it where it may be cut: the type itself, as a class with no
        facts file of its own names it, or the PascalCase a class is named by. Else the name as it is served."""
        whole = (self.type, "".join(part[:1].upper() + part[1:] for part in self.type.split("_")))
        return next((name for name in whole if self.cut and names_personality(self.name, name)), self.name)

    def is_spelt(self) -> bool:
        """Whether `spellings` holds the whole name: it is served whole, or its type spells the letters served."""
        letters = self.type.replace("_", "")
        return not self.cut or (letters[:SHOWN].lower() == self.name.lower() and len(letters) <= NAME_CHARS_MAX)

    def spellings(self) -> List[str]:
        """Every name the running image's header may carry: `spelled`, and where it may be cut the served letters
        with the rest of the type's in either case, since a class spells its type's letters as it likes. The C++
        twin is `SampleStream::running_tag`."""
        if not self.cut or not self.is_spelt():
            return [self.spelled()]
        rest = itertools.product(*({c.lower(), c.upper()} for c in self.type.replace("_", "")[SHOWN:]))
        return [self.spelled(), *(self.name + "".join(end) for end in rest)]


def served(client) -> Served:
    """What the pod `client` reaches serves of the click personality it runs. The store directory cuts a name
    of an image in a socket, and the client names one in RAM whole."""
    from nxs.personality.client import running_socket

    name = client.read_personality_name() or ""
    if len(name) != SHOWN or not cuts_names(client):
        return Served(name)
    socket = running_socket(client)

    return Served(name) if socket is None else stored(client, socket, name)


def stored(client, socket: int, name: str) -> Served:
    """The `name` the entry of the store socket `socket` serves over the route of `client`. Where it may be cut,
    its type is known for the image that runs alone, whose records the pod serves, and `unread` says why it is
    not."""
    if len(name) != SHOWN or not cuts_names(client):
        return Served(name)

    from nxs.personality.client import DeviceRefused, exc_detail
    from nxs.records.fields import RecordError

    try:
        return Served(name, True, _type_of(client.read_personality_info(socket)))
    except (RecordError, ValueError):
        return Served(name, True, unread="its records arrived damaged")
    except (DeviceRefused, OSError) as lost:
        return Served(name, True, unread=getattr(lost, "strerror", None) or exc_detail(lost))


def _type_of(trailer: bytes) -> str:
    """The type the `IDENTITY` record of an image's `trailer` names, "" for a whole trailer that carries none.
    ValueError or RecordError for one that arrived damaged, which says nothing of the image. A bus that floats high
    reads 0xFF, which is no record's kind."""
    from nxs.image import parse_trailer
    from nxs.records.fields import IDENTITY
    from nxs.records.identity import own_identity

    records = parse_trailer(trailer)
    kinds = {int(kind) for kind, _payload in records}
    if 0xFF in kinds:
        raise ValueError("its trailer carries a record of kind 0xFF")

    return own_identity(records).compatible if IDENTITY in kinds else ""


def _by_image(client, panel: Sequence[Tuple]) -> Optional[Tuple]:
    """The entry of `panel` whose image is the one the pod runs from its CLICK socket, by the CRC-32 that socket serves:
    one read, where the type in the image's description takes a hundred. A socket marked RUNNING holds what runs, since
    an image run from RAM marks none. None for any other state, for a socket that serves no CRC-32 or another one, and
    for a name that is not the entry's: the name and the type then tell, so a CRC-32 that arrives damaged costs a read
    and never a wrong answer."""
    from nxs.image_program import dump
    from nxs.personality.client import DeviceRefused, SupportsSocketPeek

    if not isinstance(client, SupportsSocketPeek):
        return None
    try:
        held = client.read_socket(NxsMap.StoreSocket.CLICK)
    except DeviceRefused:
        return None
    if held is None or held.state != NxsMap.SocketState.RUNNING or held.model != "loop" or not held.crc:
        return None

    return next((entry for entry in panel
                 if names_personality(held.name, entry[1].name) and zlib.crc32(dump(entry[1])) == held.crc), None)


def running_entry(client, panel: Sequence[Tuple]) -> Optional[Tuple]:
    """The `(spec, compiled)` of `panel`, a pod's declared clicks with their compiled personalities, that the
    pod runs; None where it runs none of them. One whose image the pod's CLICK socket runs is told by that image's
    CRC-32 alone (`_by_image`), any other by its name and its type. TypeUnread where its name may be one of theirs
    and its type did not read."""
    from nxs.records.identity import own_identity

    if (entry := _by_image(client, panel)) is not None:
        return entry
    runs = served(client)
    if runs.unread and any(names_personality(runs.name, compiled.name) for _spec, compiled in panel):
        raise TypeUnread(runs)

    return next((entry for entry in panel
                 if runs.names(entry[1].name, own_identity(entry[1].trailer).compatible)), None)
