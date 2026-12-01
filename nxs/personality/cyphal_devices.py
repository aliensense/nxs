# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The device step: a Cyphal device converged to its node by its
registers. Each register the node declares is read through
`uavcan.register.Access` and written where the device holds another
value; the writes are then persisted with `uavcan.node.ExecuteCommand`
`COMMAND_STORE_PERSISTENT_STATES` where the device answers it, on every
exit once a write landed, so a run that stops partway leaves no write
volatile. A device that keeps another value than the one written fails,
naming the register.
No schedule, no image and no firmware touch a device. `nxs describe` reads the
same registers and reports the ones that drifted."""

from __future__ import annotations

import dataclasses
import errno
from typing import Any, Callable, Dict, List, Optional, Tuple

from nxs import description
from nxs.personality import description_cyphal
from nxs.personality import transports
from nxs._generated_constants import CyphalDefaults
from nxs.personality import description_pod
from nxs.finding import Finding


@dataclasses.dataclass
class DeviceStatus:
    """A device as `nxs describe` reads it: whether it answers and on which
    route, its unique ID and software version, and the declared registers
    it holds at another value, `(declared, held)` in display form by name."""

    name: str
    route: str
    up: bool = False
    serial: str = ""
    #: `MISMATCH` where the node pins another serial than the device reports, else `ok`.
    serial_ok: str = ""
    fw: str = ""
    drift: Dict[str, Tuple[str, str]] = dataclasses.field(default_factory=dict)
    error: str = ""


def converge(device, state, *, dry_run: bool = False, opener=None):
    """Converge one Cyphal device (`schema.DeviceSpec`): the first route that
    answers, at the node-ID it pins or else the factory default, which the
    step then commissions; its identity against its type and its serial;
    each declared register written where it drifted; the writes stored.
    Returns the device's `nxs.personality.converge.PodReport`. `opener` defaults to
    `nxs.personality.transports.open_cyphal` as held at the call."""
    from nxs.personality.converge import PodReport

    opener = opener or transports.open_cyphal
    report = PodReport(name=device.name, link=device.links[0].describe())
    block = _described(device, report)
    if block is None:
        return report
    link, route, node_id, notes = _open(device, opener)
    if link is None:
        report.ok = False
        report.error = "no response on " + " or ".join(notes)
        return report
    report.link = route.describe()
    report.notes.extend(notes)
    written: List[str] = []
    try:
        _converge_answering(link, route, node_id, (device, state, block), report, dry_run, written)
    except TimeoutError as exc:
        report.ok = False
        report.error = str(exc)
    except OSError as exc:
        report.ok = False
        report.error = f"{route.describe()}: {exc}"
    finally:
        try:
            if written:
                _store(link, node_id, report)
        finally:
            link.close()
    return report


def step(device, say: Callable[[str], None]) -> int:
    """The device step of a compose for the Cyphal device `device` (`schema.DeviceSpec`): converged by its
    registers (`converge`), its report said through `say` in the pods step's words, and the state file it
    records its serial in saved. 0, or -EIO where the device failed."""
    from nxs.personality.device import saved
    from nxs.personality.state import SuiteState
    from nxs.suite import default_state_path

    state = SuiteState.load(default_state_path())
    report = converge(device, state)
    saved(state, say)
    for line in report.lines():
        say(line)

    return 0 if report.ok else -errno.EIO


def _described(device, report):
    """The description of the device's type, the reading of its serial where
    one is kept; None, with the report's refusal, where none is."""
    try:
        return description.of_type(device.type, {description_pod.SERIAL: device.serial})
    except (description.UnknownType, description.DescriptionError):
        report.ok = False
        report.error = f"no description of {device.type} is kept here — nxs generate reads it from the device"
        return None


def _converge_answering(link, route, node_id: int, declared, report, dry_run: bool, written: List[str]) -> None:
    """Converge the device that answers on `link` at `node_id`, `declared`
    its spec, its kept state and its description: its identity, its
    drifted registers and its node-ID. Each register or node-ID written
    joins `written`."""
    device, state, block = declared
    info = link.get_info(node_id)
    if info.name != device.type:
        report.ok = False
        report.error = (f"{route.describe()} answers as {info.name}, and the node declares "
                        f"{device.type}")
        return
    if not _check_serial(device, state, info.unique_id.hex(), report, dry_run):
        return
    drifts = _drifts(link, node_id, device, block, report)
    if drifts is None or not _write(link, node_id, drifts, report, dry_run, written):
        return
    if route.node_id is not None and node_id != route.node_id:
        _commission_found(link, node_id, route.node_id, report, dry_run, written)
    if not report.actions:
        report.actions.append("converged")


def _commission_found(link, node_id: int, declared: int, report, dry_run: bool, written: List[str]) -> None:
    """A device found at the factory default takes its declared node-ID at its
    next start, or the dry run names it; the node-ID written joins `written`."""
    would = "would " if dry_run else ""
    report.actions.append(f"{would}commission node-id {declared} (now {node_id}; adopts on next power-cycle)")
    if not dry_run:
        _commission(link, node_id, declared, report)
        written.append("node-id")


def _drifts(link, node_id: int, device, block, report) -> Optional[List[tuple]]:
    """Each declared register the device holds at another value, `(name,
    row, wanted, live, held)`; None, with the report's refusal, where the
    device serves no such register."""
    drifts = []
    rows = {row.name for row in block.rows}
    for name, want in sorted(device.registers.items()):
        held = link.access(node_id, name)
        if held.value.empty or name not in rows:
            report.ok = False
            report.error = (f"{name}: the device serves no such register (nxs generate reads its "
                            f"registers again)")
            return None
        row = block.row(name)
        live = description_cyphal.register_raw(row, held.value)
        if live != want:
            drifts.append((name, row, int(want), live, held.value))
    return drifts


def _write(link, node_id: int, drifts: List[tuple], report, dry_run: bool, written: List[str]) -> bool:
    """Write each drifted register and read it back, or name it on a dry
    run; False, with the report's refusal, where the device keeps another
    value. Each register written joins `written`."""
    for name, row, want, live, like in drifts:
        before = description.display(row, live) if live is not None else str(like.elements)
        if dry_run:
            report.actions.append(f"would set {name} {before}→{description.display(row, want)}")
            continue
        echo = link.access(node_id, name, description_cyphal.register_value(row, want, like))
        got = description_cyphal.register_raw(row, echo.value)
        if got != want:
            report.ok = False
            kept = description.display(row, got) if got is not None else str(echo.value.elements)
            report.error = f"{name} {description.display(row, want)}: the device keeps {kept}"
            return False
        written.append(name)
        report.actions.append(f"set {name} {before}→{description.display(row, want)}")
    return True


def read_status(device, opener=None) -> DeviceStatus:
    """The device as it answers now: its first route that answers at the
    node-ID it pins, its identity, and every declared register it holds at
    another value. A device that does not answer is down with the routes
    it was asked on."""
    opener = opener or transports.open_cyphal
    status = DeviceStatus(name=device.name, route=device.links[0].describe())
    for route in device.links:
        try:
            link = opener(route.transport, **route.client_kwargs())
        except Exception as exc:        # noqa: BLE001 (a held port reads like a silent device otherwise)
            status.error = f"{route.describe()}: {exc}"
            continue
        try:
            _read_answering(link, route, device, status)
            return status
        except TimeoutError:
            status.error = f"no response on {route.describe()}"
        except (OSError, KeyError, description.UnknownType, description.DescriptionError) as exc:
            status.error = f"{route.describe()}: {exc}"
            return status
        finally:
            link.close()
    return status


def document(device, opener=None) -> Tuple[Dict[str, Any], List[Finding]]:
    """The entry of the Cyphal device `device` in `nxs describe`'s document as it answers now (`read_status`),
    with its findings: a device that does not answer, and one that deviates from its declaration, a register
    it holds at another value or a serial its pin does not name."""
    status = read_status(device, opener)
    deviations = {name: f"{held} (declared {want})" for name, (want, held) in status.drift.items()}
    if status.serial_ok == "MISMATCH":
        deviations["serial"] = "MISMATCH"
    entry = {"name": device.name, "type": device.type, "ok": status.up, "route": status.route,
             "serial": status.serial, "fw": status.fw, "drift": "rows" if status.drift else "-",
             "deviations": deviations, **({} if status.up else {"error": status.error})}
    if not status.up:
        return entry, [Finding(f"nodes.{device.name}", f"{device.name}: {status.error}",
                               [f"nxs describe {device.name}"])]
    if deviations:
        return entry, [Finding(f"nodes.{device.name}",
                               f"{device.name} deviates from its declaration: {', '.join(deviations)}",
                               ["nxs compose"])]
    return entry, []


def _read_answering(link, route, device, status: DeviceStatus) -> None:
    """Read the device that answers on `link` into `status`: its identity
    and each declared register it holds at another value."""
    info = link.get_info(_node_id(route))
    status.up, status.route = True, route.describe()
    status.serial, status.fw = info.unique_id.hex(), f"{info.software[0]}.{info.software[1]}"
    status.serial_ok = "MISMATCH" if device.serial and device.serial != status.serial else "ok"
    block = description.of_type(device.type, {description_pod.SERIAL: device.serial})
    for name, want in sorted(device.registers.items()):
        row = block.row(name)
        live = description_cyphal.register_raw(row, link.access(_node_id(route), name).value)
        if live != want:
            held = description.display(row, live) if live is not None else "none"
            status.drift[name] = (description.display(row, want), held)


def _node_id(route) -> int:
    """The node-ID a route asks: its own, else the factory default, a serial link's peer."""
    return route.node_id if route.node_id is not None else CyphalDefaults.DEFAULT_NODE_ID


def _open(device, opener):
    """`(link, route, node_id, notes)` of the first route that answers: at
    its node-ID, else on a Cyphal/CAN bus at the factory default where a
    node of the device's type answers there. `(None, None, None, reasons)`
    where none answers."""
    down: List[str] = []
    factory = CyphalDefaults.DEFAULT_NODE_ID
    for route in device.links:
        try:
            link = opener(route.transport, **route.client_kwargs())
        except Exception as exc:        # noqa: BLE001 (a held port reads like a silent device otherwise)
            down.append(f"{route.describe()} ({exc})")
            continue
        asked = [_node_id(route)]
        if route.transport == "cyphal-can" and asked[0] != factory:
            asked.append(factory)
        for node_id in asked:
            try:
                info = link.get_info(node_id)
            except (TimeoutError, OSError):
                continue
            if node_id == asked[0] or info.name == device.type:
                notes = [f"found at factory node-id {factory}"] if node_id != asked[0] else []
                return link, route, node_id, notes + [f"edge {d}: down" for d in down]
        link.close()
        down.append(route.describe())
    return None, None, None, down


def _check_serial(device, state, seen: str, report, dry_run: bool) -> bool:
    """Check the device's unique ID. Where the node pins a serial, it is the
    device's identity, and a device that reports another fails. Without a
    pin the device is fungible: the state file records the ID it reports,
    when the device first answers and on every change, and the step goes
    on."""
    if device.serial:
        if seen != device.serial:
            report.ok = False
            report.error = (f"serial mismatch: the node pins {device.serial}, the device reports {seen} "
                            f"— update the node's serial pin if this device swap is intended")
            return False
        return True
    recorded = state.pod(device.name).get("serial")
    if seen == recorded:
        return True
    if not dry_run:
        state.record(device.name, serial=seen)
    if recorded is None:
        report.actions.append(f"{'would record' if dry_run else 'recorded'} serial {seen}")
    else:
        report.actions.append(f"serial {seen} (was {recorded})")
    return True


def _commission(link, node_id: int, declared: int, report) -> None:
    """Write the declared node-ID into `uavcan.node.id`; a device that keeps
    its own is a note, since the route still reaches it where it is."""
    from nxs.personality._libnxs_cyphal import RegisterValue
    from nxs.personality.description_cyphal import CYPHAL_NODE_ID

    held = link.access(node_id, CYPHAL_NODE_ID)
    if held.value.empty:
        report.notes.append(f"{CYPHAL_NODE_ID}: the device serves no such register")
        return
    echo = link.access(node_id, CYPHAL_NODE_ID, RegisterValue(held.value.type, (declared,)))
    if tuple(echo.value.elements) != (declared,):
        report.notes.append(f"{CYPHAL_NODE_ID} {declared}: the device keeps {list(echo.value.elements)}")


def _store(link, node_id: int, report) -> None:
    """Persist the writes: `COMMAND_STORE_PERSISTENT_STATES`. A device that
    answers it with another status keeps its registers its own way, which
    the report notes. One that does not answer fails the report: its writes
    are lost at its next power cycle."""
    from nxs.personality._libnxs_cyphal import COMMAND_STORE_PERSISTENT_STATES, STATUS_SUCCESS

    try:
        status = link.execute(node_id, COMMAND_STORE_PERSISTENT_STATES)
    except (TimeoutError, OSError) as exc:
        fact = ("store persistent states: the device did not answer, and the writes hold until its "
                "next power cycle" if isinstance(exc, TimeoutError) else f"store persistent states: {exc}")
        report.ok = False
        if report.error:
            report.notes.append(fact)
        else:
            report.error = fact
        return
    if status == STATUS_SUCCESS:
        report.actions.append("stored persistent states")
    else:
        report.notes.append(f"store persistent states: the device answers status {status}, and keeps its "
                            f"registers its own way")


__all__ = ["DeviceStatus", "converge", "read_status"]
