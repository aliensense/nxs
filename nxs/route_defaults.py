# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The defaults the tool's route flags take from the environment: the
transport, the host's Cyphal node-ID and the CAN frame MTU. The command line
reads them with no family loaded, so `nxs --version` and `nxs install` run
whatever family another build left."""
import os
import sys

from nxs._generated_constants import CyphalDefaults


def default_can_mtu() -> int:
    """$NXS_CAN_MTU as the --mtu default, validated against the choices here
    since argparse never checks a default."""
    raw = os.environ.get('NXS_CAN_MTU', '64')
    try:
        value = int(raw, 0)
    except ValueError:
        value = None
    if value not in (8, 64):
        print(f"nxs: ignoring NXS_CAN_MTU={raw!r} (must be 8 or 64); using 64",
              file=sys.stderr)
        return 64
    return value


def default_local_node_id():
    """$NXS_LOCAL_NODE_ID as the --local-node-id default, or None to let the
    transport claim the stock HOST_NODE_ID. Junk is dropped loudly here: an
    uncaught ValueError out of argparse's default would abort every command,
    including the ones that never open a Cyphal node."""
    raw = os.environ.get('NXS_LOCAL_NODE_ID')
    if not raw:
        return None
    try:
        return int(raw, 0)
    except ValueError:
        print(f"nxs: ignoring NXS_LOCAL_NODE_ID={raw!r} (not an integer); "
              f"using {CyphalDefaults.HOST_NODE_ID}", file=sys.stderr)
        return None


def default_transport() -> str:
    """Transport used when -t is omitted: $NXS_TRANSPORT if set, else the
    per-platform default."""
    env = os.environ.get('NXS_TRANSPORT')
    if env:
        return env.strip().lower()
    if sys.platform == 'darwin' or sys.platform == 'win32':
        return 'cyphal-serial'
    return 'i2c'
