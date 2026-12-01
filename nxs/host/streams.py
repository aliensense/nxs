# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A stream's node on a port: a door or passive, its address, its part and its place in the mode table,
read from the owner's staging at the connector. The owner stages per stream place k of a connector its
virtual channel `<connector>.vc<k>`, the door that serves its camera `door<k>` (0 for none), the part on
its head `part<k>` and the address the place's node answers at `address<k>`: the door's for a door, the
camera's for a passive node. On a port whose NXS Hub's bus another node masters, an NXS Module, every stream
takes the passive node, an NXS Pod's at its camera door's address: nothing on this host writes its camera."""

from __future__ import annotations

import dataclasses
import enum
import itertools
from typing import TYPE_CHECKING, Any, Mapping

from nxs.camera.connector import NO_STREAM
from nxs.host.package import HostPackageError

if TYPE_CHECKING:
    from nxs.host.connectors import Connector


class Form(enum.Enum):
    """The form of a stream's node."""

    DOOR = "door"
    PASSIVE = "passive"


@dataclasses.dataclass(frozen=True)
class Stream:
    """One stream of a port: its place, its channel, its node's address and form, and its part."""

    index: Any
    vc: Any
    addr: Any
    form: Form
    part: Any


def streams(staged: Mapping[str, int], connector: Connector, owned: bool = True) -> tuple[Stream, ...]:
    """The streams `staged` places at `connector`, in place order: each place whose virtual channel carries
    a stream, a door's node where the place names a door on a port the host owns (`owned`), else a passive
    node. A place that carries a stream and stages no address is refused with `HostPackageError`, naming the
    key."""
    places = itertools.takewhile(lambda k: f"{connector.name}.vc{k}" in staged, itertools.count())
    return tuple(_stream(staged, connector.name, k, owned) for k in places
                 if int(staged[f"{connector.name}.vc{k}"]) != NO_STREAM)


def _stream(staged: Mapping[str, int], name: str, k: int, owned: bool) -> Stream:
    """The stream of place `k` at connector `name` on a port the host owns or not (`owned`)."""
    address = f"{name}.address{k}"
    if address not in staged:
        raise HostPackageError(f"{name}: stream place {k} carries a stream and its staging states no {address}")
    door = int(staged.get(f"{name}.door{k}", 0))
    return Stream(index=k, vc=int(staged[f"{name}.vc{k}"]), addr=int(staged[address]),
                  form=Form.DOOR if door and owned else Form.PASSIVE, part=int(staged.get(f"{name}.part{k}", 0)))
