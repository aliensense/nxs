# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""What the camera family's scan law reads of a device on the hold a root is
open on: an NXS Pod that answers with what it runs and stores, the verdict
its camera door gives its head, and an NXS Camera's door. Each read goes to
the open bus the hold is, and a device that does not answer reads as none.
The scan law imports this module itself: the personality family, which the
camera family builds on, offers none of these reads."""

from __future__ import annotations

from typing import Iterable, NamedTuple, Optional, Tuple

from nxs.personality._libnxs_map import Door, pod_answers
from nxs.personality._libnxs_pod import I2cPod
from nxs.camera import nxs_camera
from nxs.camera.pod_source import (UnreadableSocket, head_verdict, read_pod_personality, socket_name,
                                   stored_pod_personalities, stored_text)
from nxs.personality.description_pod import inspect


class Pod(NamedTuple):
    """An NXS Pod that answered: its address, the cam personality it runs by its compatible, the
    click personality it runs by its name, each None for none, and its lines."""

    address: int
    camera: Optional[str]
    click: Optional[str]
    lines: Tuple[str, ...]


def answering_pod(hold, addresses: Iterable[int]) -> Optional[Pod]:
    """The first NXS Pod of `addresses` that answers on `hold`, asked as the pod door's probe asks so
    one NAK hides no pod, with what it runs and stores; None for none."""
    for address in addresses:
        answer = _answer(hold, address)
        if answer is not None:
            return _runs(hold, address, answer.personality)
    return None


def _answer(hold, address: int):
    """What the NXS Pod at `address` reports of itself (`description_pod.inspect`), None where none answers."""
    try:
        return inspect(I2cPod.on_bus(hold, address), pod_answers)
    except OSError:
        return None


def _runs(hold, address: int, click: str) -> Pod:
    """The NXS Pod at `address` that runs the click personality `click` ('' for none): the cam personality it
    runs, and a line for one it stores and does not run, or for a socket whose personality this nxs cannot
    read, from which it reads none. A pod whose store does not answer runs and stores nothing it names."""
    client = I2cPod.on_bus(hold, address)
    try:
        held = read_pod_personality(client)
        stored = tuple(f"stores {stored_text(socket, name)}" for socket, name in stored_pod_personalities(client))
    except UnreadableSocket as exc:
        return Pod(address, None, click.lower() or None,
                   (f"stores its {socket_name(exc.socket)} socket, which this nxs cannot read",))
    except OSError:
        return Pod(address, None, click.lower() or None, ())
    finally:
        client.close()

    return Pod(address, (held.compatible or None) if held is not None else None, click.lower() or None, stored)


def door_verdict(hold, address: int) -> Optional[int]:
    """The probe verdict the camera door of the NXS Pod at `address` gives its head
    (`NxsMap.ProbeVerdict`), None where it gives none or the pod does not answer."""
    try:
        client = I2cPod.on_bus(hold, address)
    except OSError:
        return None
    try:
        return head_verdict(client)
    finally:
        client.close()


def answering_door(hold, addresses: Iterable[int]) -> Optional[Tuple[str, str]]:
    """`(compatible, line)` of the first NXS Camera whose camera door answers at one of `addresses`
    on `hold` (`nxs_camera.named`); None where none does, or a pod's door does."""
    for address in addresses:
        try:
            with Door(hold, address) as found:
                named = nxs_camera.named(found)
        except OSError:
            continue
        if named is not None:
            return named
    return None
