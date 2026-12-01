# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs run check`: the conformance checks of the NXS Device Interface at
the door the address names, a pod's pod door or camera door, an NXS
Camera's or a maker's device's, against the description it serves. A door
beside it of the same device, one address up or down with the same
serial, is checked to serve the same camera rows."""

import json
import sys

from nxs._generated_constants import NxsMap


def map_answers_alone(t, args) -> bool:
    """Whether a door of the NXS Device Interface answers at the address
    named where no pod's client does: an NXS Camera's or a maker's
    device's. A door of a layout this tool does not speak answers too, so
    the check names it."""
    from nxs.camera.nxs_camera import answers, foreign_layout

    if args.transport != 'i2c':
        return False
    with t.door(int(args.addr)) as door:
        return answers(door) or foreign_layout(door) is not None


def nxs_camera_refusal(program: str, since: str):
    """The refusal of `program`, which an NXS Camera does not take, for
    `with_pod`: where no pod door answers and a door at the address named,
    or the camera door one above it, reads `MODULE_KIND` 3, the refusal's
    fact names that door and `since`, and its alternative is the check that
    proves the camera (Interface Description §6.12)."""
    def refused(t, args):
        from nxs.camera.nxs_camera import is_nxs_camera

        if args.transport != 'i2c':
            return None
        for address in (int(args.addr), int(args.addr) + 1):
            with t.door(address) as door:
                if is_nxs_camera(door):
                    return (f"the camera door @{address:#04x} on {args.bus} is an NXS Camera's, with "
                            f"no NXS Pod door: it takes no {program}, since {since}\n"
                            f"  - nxs -t i2c -b {args.bus} run check")
        return None
    return refused


def _live_port(cam_door, args):
    """Why the check would race the port's own users, None when the door
    is the check's alone: the camera streams, or nxsd holds the port, its
    followers and capture sessions committing at the door. nxsd holds the
    port where a process holds the roots (`nxs.store.HOLDER_LOCK`) and the port's
    root runs, its Context's verdict up or degraded. The line names the
    park."""
    from nxs import _libnxs_context as context
    from nxs import store
    from nxs.personality.personality_cli import pod_place

    where = pod_place(args)
    port = where[0] if where is not None else "<port>"
    try:
        boot = cam_door.header()
    except OSError:
        return None             # the check names a door that does not answer
    streaming = _streams(cam_door, boot)
    held = (where is not None and store.holder_of(store.run_dir() / store.HOLDER_LOCK) is not None
            and context.read(port).verdict in (context.Verdict.UP, context.Verdict.DEGRADED))
    if not streaming and not held:
        return None
    fact = (f"the door @{cam_door.address:#04x} streams" if streaming
            else f"nxsd holds {port}")
    return f"nxs: {fact}: the check commits on a parked port\n  - nxs down {port}"


def _streams(cam_door, boot) -> bool:
    """Whether a door this tool speaks serves its `STREAM` row on."""
    from nxs.personality._libnxs_map import identity_fact

    if identity_fact(boot["id"], boot["release"]) is not None:
        return False
    try:
        return bool(cam_door.served(NxsMap.ParamId.STREAM))
    except (OSError, ValueError):
        return False            # a description the check itself names


def _beside(t, door):
    """The doors of the same device beside `door`: one address up or down,
    a door this tool speaks, serving the same serial. The caller closes them."""
    from nxs.personality._libnxs_map import identity_fact

    def serial(d):
        device = d.region(NxsMap.RegionType.DEVICE)
        return d.read(device["base"], 12) if device is not None else None

    found = []
    try:
        mine = serial(door)
    except OSError:
        return found
    for address in (door.address - 1, door.address + 1):
        other = t.door(address)
        try:
            head = other.header()
            if identity_fact(head["id"], head["release"]) is None and serial(other) == mine:
                found.append(other)
                continue
        except OSError:
            pass
        other.close()
    return found


def cmd_map(t, args):
    """The `check` program: the conformance checks at the door the address
    names, one line each, under the word of the cells each proves. A live
    port is refused: the camera streams, or nxsd holds the port. libnxs
    takes the bus's lock for each transaction of the check."""
    if args.transport != 'i2c':
        print("nxs: check runs over I²C: a door is a device's I²C address", file=sys.stderr)
        return 2
    address = int(args.addr)
    with t.door(address) as door:
        checked = _checked(t, door, args)
    if checked is None:
        return 2
    report, doors = checked
    if args.json:
        from nxs.schemas import RELEASE

        print(json.dumps({"nxs": RELEASE, "door": address, "doors": doors, **report.to_dict()}, indent=2))
    else:
        _print_report(report, address, args.bus, doors)
    return 0 if report.ok else 1


def _checked(t, door, args):
    """The check's report at `door` and the addresses of the doors beside
    it, None when the port is live, its refusal printed."""
    from nxs.personality.map_check import check

    beside = []
    try:
        refusal = _live_port(door, args)
        if refusal is not None:
            print(refusal, file=sys.stderr)
            return None
        beside = _beside(t, door)
        return check(door, beside, bus=args.bus), [other.address for other in beside]
    finally:
        for other in beside:
            other.close()


def _print_report(report, address, bus, doors):
    """The check's lines: the door, each word and its checks, and the verdict."""
    where = ", ".join(f"{d:#04x}" for d in doors)
    print(f"door @{address:#04x} on i2c {bus}" + (f", beside {where}" if doors else ""))
    for word, checks in report.grouped():
        print(word)
        for line in checks:
            if line.skipped:
                print(f"– {line.name}  skipped: {line.detail}")
            else:
                print(f"{'✓' if line.ok else '✗'} {line.name}  {line.detail}")
    print("ok" if report.ok else f"{sum(not c.ok for c in report.checks)} checks failed")
