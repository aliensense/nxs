# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The lines of an addressed `nxs describe <nxs-pod>` that read one record
of the pod each: its identity, its VM's state, its socket peek and session,
its time sync and an NXS Module's schedule."""

from __future__ import annotations

import sys
from typing import Optional, Tuple

from nxs._generated_constants import NxsMap, RunnerStates, VmStates
from nxs.personality.client import (RUNNING_SOCKET, SupportsSocketPeek, SupportsTimeSync, peek_socket, running_socket,
                        socket_ended_up, store_sockets)

#: The SCHEDULE-kind store sockets, each a root an NXS Module runs.
SCHEDULE_SOCKETS = (NxsMap.StoreSocket.SCHEDULE, NxsMap.StoreSocket.SCHEDULE_1)


def peek_store(t) -> Tuple[Optional[str], Optional[str], Optional[tuple], bool]:
    """What the socket peek reads of a pod: its latched mikroBUS I²C
    address, what holds the store where the peek is refused, the store's
    sockets (`store_sockets`) and whether a socket runs. The address rides
    the socket peek (GetDriverInfo over Cyphal, `CLICK_ADDR` over I²C), and
    the store's sockets the directory. None and False on a transport that
    peeks no socket; no sockets where the peek is refused."""
    if not isinstance(t, SupportsSocketPeek):
        return None, None, None, False
    info, refused = peek_socket(t, RUNNING_SOCKET)
    i2c = f"0x{info.i2c_addr:02X}" if info is not None and info.i2c_addr != 0 else None
    if refused:
        return i2c, "calibration procedure or firmware push", None, False
    return i2c, None, store_sockets(t), running_socket(t) is not None


def print_identity(serial: bytes, fw: Optional[str]) -> None:
    """The `Serial:` and `FW:` lines, each where the pod serves its value."""
    if serial and any(serial):
        print(f"  Serial:       {serial.hex()}")
    if fw:
        print(f"  FW:           {fw}")


def vm_text(status: int, state: int) -> str:
    """The `VM:` value: the VM's state and its status byte with the flags
    it raises, `idle` for none."""
    flags = []
    if status & 0x80: flags.append('running')
    if status & 0x01: flags.append('sample_ready')
    if status & 0x02: flags.append('error')
    return f"{VmStates.VmState._NAMES.get(state, '?')} (0x{status:02X}: {', '.join(flags) or 'idle'})"


def print_session(held: Optional[str], store: Optional[str]) -> None:
    """The `Session:` line where a session holds the store, then the
    `Store:` line where the store was read."""
    if held:
        print(f"  Session:      held ({held})")
    if store is not None:
        print(f"  Store:        {store}")


def print_time_sync(t) -> None:
    """The `Sync:` line of a pod that serves the time-sync record: the
    bound, offset, rate, window and source of a valid sync, `-` for none."""
    if not isinstance(t, SupportsTimeSync):
        return
    # Firmware without the time-sync record refuses the mirror
    # read; status stays useful without the line.
    try:
        (offset_us, bound_us, rate_ppb, valid_for_us, source,
         valid) = t.read_time_sync()
    except (RuntimeError, OSError, TimeoutError):
        return
    if not valid:
        print("  Sync:         -")
        return
    sync_sources = {0: 'none/stale', 1: 'host',
                    2: 'ring-master', 3: 'gnss'}
    src = sync_sources.get(source, f"?({source})")
    print(f"  Sync:         ±{bound_us} µs  "
          f"(offset {offset_us:+} µs, "
          f"rate {rate_ppb / 1000:+.0f} ppm, "
          f"window {valid_for_us / 1_000_000:.0f} s, "
          f"source {src})")


def print_schedule(client, log=print) -> None:
    """The `Schedule:` line of an addressed `nxs describe` on an NXS Module, each
    root's last verdict it serves (`schedule_status`). Nothing for a pod, for a
    store that holds no schedule, and for one that cannot be read."""
    if not isinstance(client, SupportsSocketPeek) or not hasattr(client, "read_module_kind"):
        return
    try:
        kind = client.read_module_kind()
        schedule = schedule_status(client) if kind in (None, NxsMap.ModuleKind.MODULE) else None
    except (OSError, RuntimeError, ValueError):
        return
    if schedule is not None:
        log(f"  Schedule:         {schedule}")


def schedule_status(client) -> Optional[str]:
    """The module's roots as it serves them, for `nxs describe`: each
    SCHEDULE-kind socket's root and how its last run ended, from the
    socket's state and the VM cells, which follow the root the last
    `ACTIVATE` named. None for a store that holds no schedule."""
    roots = [status for socket in SCHEDULE_SOCKETS if (status := _root_status(client, socket)) is not None]

    return ", ".join(roots) if roots else None


def _root_status(client, socket: int) -> Optional[str]:
    """The root SCHEDULE-kind socket `socket` holds and how its last run ended; None for an empty one."""
    from nxs.personality.device_errors import errno_name

    # A socket whose image is of another format version holds no schedule this tool reads.
    held = client.read_socket(socket)
    if held is None:
        return None
    if socket_ended_up(client, socket):
        verdict = "up"
    elif (client.read_vm_state() == VmStates.VmState.RUNNING
          and client.read_runner_state() != RunnerStates.RunnerState.MEASURING):
        verdict = "running"
    elif (code := client.read_error_code()) != 0:
        verdict = f"refused: {errno_name(code)} ({code})"
    else:
        verdict = "not run since the NXS Module booted"
    return f"{held.name}: {verdict}"


def streams(t) -> bool:
    """Whether the sampling personality's stream row reads 1."""
    from nxs.personality.dsl.fields import STREAM_ROW

    return any(p['name'] == STREAM_ROW and p['current'] == 1 for p in t.read_capabilities() or [])


def said_stopped(t, args, value: int, streamed: bool, refused: Exception, flags: str) -> bool:
    """Whether a refused set of `args.param` to `value` landed and left the
    stream row, 1 before it (`streamed`), at 0: then its line, the set that
    starts the sampling, and a declared pod's note, all said."""
    from nxs.personality.dsl.fields import STREAM_ROW
    from nxs.suite.nodes import note_named_change

    current = {p['name']: p['current'] for p in t.read_capabilities() or []}
    if not streamed or current.get(args.param) != value or current.get(STREAM_ROW) != 0:
        return False
    print(f"nxs set: {args.param}: {refused}\n  - nxs {flags} set {STREAM_ROW}=1", file=sys.stderr)
    note_named_change(args, t)
    return True
