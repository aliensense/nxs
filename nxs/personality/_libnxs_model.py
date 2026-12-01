# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A module's model over libnxs-pod (`nxs_device.h`, A module's model): the model a
pod's model partition holds, the push that writes one and the load of a file
into a FILE socket, the methods the pod client takes (`nxs.personality._libnxs_pod.Pod`)."""

from __future__ import annotations

import ctypes
import hashlib
from typing import Optional, Tuple

from nxs.personality._libnxs_device import _load
from nxs.personality._libnxs_abi import _Model


class ModelPartition:
    """The pod client's model operations. Over I²C the library stages the
    model in the pod door's `FILE` cells and writes it through the model
    session (Interface Description §6.14); over Cyphal both answer ENOTSUP,
    raised as OSError."""

    def read_model(self) -> Optional[Tuple[str, str]]:
        """The model the pod's model partition holds, `(name, sha256)` with
        the hash in hex; None when it holds none, and on a pod with no
        partition."""
        out = _Model()
        self._check(_load().nxs_device_read_model(self._live(), ctypes.byref(out)), "model read")
        name, digest = out.name.decode("ascii", "replace"), bytes(out.sha256)
        return (name, digest.hex()) if name or any(digest) else None

    def push_model(self, name: str, sha256: str, data: bytes) -> None:
        """Write `data` into the pod's model partition as the model `name`
        whose SHA-256 is `sha256`, in hex. The pod refuses with
        DeviceRefused: ENOTSUP with no partition, EIO for bytes that do not
        hash to `sha256`, ENOSPC for a model past the partition."""
        model = _Model()
        model.name = name.encode("ascii")
        model.sha256[:] = bytes.fromhex(sha256)
        self._check(_load().nxs_device_push_model(self._live(), ctypes.byref(model), bytes(data),
                                                len(data)), "model push")

    def upload_to_socket(self, socket: int, name: str, data: bytes) -> None:
        """Load `data` into FILE socket `socket`, 16 to 31, as the file
        `name`. Over Cyphal the pod pulls it by `LOAD_TO_SOCKET`, over I²C
        the library sends it in a file session, whose finish checks its
        SHA-256. The pod refuses with DeviceRefused: ENOENT for a socket
        that takes no file, EFBIG past its ceiling, EINVAL for a file of
        another kind, EIO for bytes that do not hash."""
        file = _Model()
        file.name = name.encode("ascii")
        file.sha256[:] = hashlib.sha256(data).digest()
        self._check(_load().nxs_device_upload_to_socket(self._live(), socket, ctypes.byref(file), bytes(data),
                                                      len(data)), f"load to socket {socket}")
