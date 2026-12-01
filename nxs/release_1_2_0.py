# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""Release 1.2.0's Python names that left, and the one line each answers with. The module imports
nothing, so the top level, `nxs.personality.client` and `nxs.personality.firmware` all read it. The top level puts
`FINDER` first on the import path, so an import of a package or a module that left raises its line too."""

#: Release 1.2.0's names that left, by their 1.2.0 spelling, as `(kind, successor, next)`. A successor
#: takes the 1.2.0 call with its meaning and answers for it, a name of the module or class that reads the
#: row. A name with none raises its retired line, `next` what to read instead. b490d4d32 renamed
#: `peek_slot`'s parameter and `SupportsSlotPeek`'s member for sockets, and ADR 0042 retired the host
#: interface version, whose `PROTO_VERSION` reads 0. A method of `NxsClient` takes no successor, since
#: b490d4d32 took the slot number, the store count, the active slot and the cycle off the device: a
#: socket holds one image, so nothing advances and `cycle` names the `activate` of the client
#: `nxs.personality.transports.open_client` returns, which `NxsClient` does not declare. 0702db044 took
#: `open_client` off the top level, which is the personality DSL, and ruling S3 moved the `nxs.cam` package
#: to `nxs.camera`, so the package's one row answers every name under it. The client and its registry are
#: the personality family's, so the modules `nxs.client` and `nxs.transports` each answer with one row, and
#: `nxs.compiler`'s names live in the families' public modules.
LEFT = {
    "nxs.open_client": ("a name", None, "nxs.personality.transports.open_client"),
    "nxs.cam": ("a package", None, "nxs.camera"),
    "nxs.client": ("a module", None, "nxs.personality (NxsClient)"),
    "nxs.transports": ("a module", None, "nxs.personality (open_client)"),
    "nxs.compiler": ("a module", None, "nxs.sensor, nxs.camera"),
    "nxs.client.ACTIVE_SLOT": ("a name", "RUNNING_SOCKET", None),
    "nxs.client.SupportsSlotPeek": ("a name", None, "nxs.personality.client.SupportsSocketPeek"),
    "nxs.client.peek_slot": ("a name", None, "nxs.personality.client.peek_socket"),
    "nxs.client.SUPPORTED_PROTO_VERSION": ("a name", None, "nxs.personality.client.NxsClient.release()"),
    "nxs.client.NxsClient.cycle": ("a method", None, "nxs.personality.transports.open_client(...).activate(socket)"),
    "nxs.client.NxsClient.delete_slot": ("a method", None, "nxs.personality.client.NxsClient.delete(socket)"),
    "nxs.client.NxsClient.interface_version": ("a method", None, "nxs.personality.client.NxsClient.release()"),
    "nxs.client.NxsClient.read_active_slot": ("a method", None, "nxs.personality.client.running_socket(client)"),
    "nxs.client.NxsClient.read_store_count": ("a method", None, "nxs.personality.client.store_sockets(client)"),
    "nxs.client.NxsClient.save_slot": ("a method", None, "nxs.personality.client.NxsClient.save()"),
}


def answer(dotted: str, plain: str) -> str:
    """The successor that answers for release 1.2.0's name `dotted`
    (`nxs.client.peek_slot`), a name of the module or class that reads the
    row. A row with no successor raises AttributeError with its retired
    line, `<dotted>: <kind> of release 1.2.0; next: <next>`, and a name
    with no row raises it with `plain`, Python's own line for it."""
    kind, successor, _step = LEFT.get(dotted, (None, None, None))
    if successor is not None:
        return successor
    raise AttributeError(plain if kind is None else _retired(dotted))


def _retired(dotted: str) -> str:
    """The retired line of the row `dotted`."""
    kind, _successor, step = LEFT[dotted]

    return f"{dotted}: {kind} of release 1.2.0; next: {step}"


#: The kinds of row the finder answers an import of: a package and a module that left.
_IMPORTED = ("a package", "a module")


class _Finder:
    """The import path's finder of release 1.2.0's packages and modules that left: an import of one, or of
    a module under it, raises ImportError with its retired line. It finds no other module."""

    @staticmethod
    def find_spec(fullname: str, path=None, target=None) -> None:
        """None for a module of no package or module that left; ImportError with the retired line for one
        of it."""
        left = next((name for name, (kind, _successor, _step) in LEFT.items()
                     if kind in _IMPORTED and (fullname == name or fullname.startswith(f"{name}."))), None)
        if left is not None:
            raise ImportError(_retired(left), name=fullname)


#: The finder the top level puts first on `sys.meta_path`.
FINDER = _Finder()
