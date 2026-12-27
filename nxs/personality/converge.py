# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A device's convergence to its declaration entry (`converge_pod`), the
program of a device that serves the NXS Device Interface, an NXS Pod's and
an NXS Module's alike. Compiles the panel, opens the management link,
verifies identity and every other link, then DFU, commission, the model
partition, deploy, and the device's own rows, skipping what already
matches."""
import contextlib
import errno
import functools
import os
import time
import zlib
from pathlib import Path
from typing import Callable, ContextManager, List, Mapping, Optional, Tuple

from nxs._generated_constants import CyphalDefaults, NxsMap, RunnerStates
from nxs.blocks import Busy
from nxs.personality.client import SupportsTimeSync, estimate_and_push, exc_detail, running_socket, store_sockets
from nxs.personality.drift import (HEAD_SOCKET, PodDrift, click_sockets, detect_pod_drift, firmware_drift,
                                   held_sockets, panel_hash)
from nxs.personality.models import converge_model
from nxs.personality.pod_report import Moved, PodReport, Writer
from nxs.personality.pod_rows import converge_rows
from nxs.personality.served_name import cuts_names, names_personality
from nxs.suite.schema import PodSpec, SensorSpec
from nxs.personality.state import SuiteState
from nxs.personality.status import close_client, firmware_target
from nxs.image_program import dump
from nxs.personality.firmware import Mismatch, Skew, contract_verdict, kept_firmware, push_verdict
from nxs.time_sync import await_driver_up, park
from nxs import discovery

def converge_pod(pod: PodSpec, state: SuiteState, *, dry_run: bool,
                 opener, firmware_dir: str,
                 personalities_dir: Optional[str],
                 seen_serials: Optional[dict] = None, ran: bool = False,
                 models=(), builds: Optional[Mapping[str, str]] = None,
                 within: Callable[[], ContextManager[None]] = contextlib.nullcontext) -> PodReport:
    """The device `pod` brought to its declaration entry over the route `opener` opens first, its
    report answered: its identity, its firmware from `firmware_dir` (a generation's `builds` by pod
    where given), then its node-ID, the model `models` names, its panel, its head and its rows.
    `seen_serials` holds the silicon each earlier pod of the run reported, and `ran` says the pod's
    firmware is its port's schedule's. Only what a step writes runs inside `within()`, the hold of a
    port's bus (`pod_report.Writer`). A pod that another program changed meanwhile is converged
    once more from its first read. Busy where the hold does not come."""
    report = PodReport(name=pod.name, link=pod.links[0].describe())
    staged = _staged_pod(pod, personalities_dir, firmware_dir, builds, report)
    if staged is None:
        return report
    panel, target = staged

    for again in (True, False):
        try:
            _brought(pod, state, report, panel, target, opener, seen_serials, ran, models, dry_run, within)
            return report
        except Busy as busy:
            if within is not contextlib.nullcontext:
                raise
            report.ok = False
            report.error = f"another program holds its bus ({busy}) — nxs compose"
            return report
        except Moved:
            report.notes.clear()
            if not again:
                report.ok = False
                report.error = "the NXS Pod changed while compose read it — nxs compose"

    return report


def _brought(pod: PodSpec, state: SuiteState, report, panel, target, opener, seen_serials, ran: bool, models,
             dry_run: bool, within) -> None:
    """One convergence of the staged `pod` from its first read, into `report`. Moved where the pod changed between a
    step's reading and its hold: what stands in the report then was done, and the step wrote nothing."""
    would = "would " if dry_run else ""
    transport = mgmt_link = None
    try:
        transport, mgmt_link, notes, error = _open_pod(pod, opener)
        if transport is None:
            report.ok = False
            report.error = error
            return
        report.link = mgmt_link.describe()
        report.notes.extend(notes)
        if (_identified(pod, state, transport, mgmt_link, report, opener, seen_serials, dry_run)
                and _firmware_converged(pod, state, transport, report, target, would, dry_run, ran)):
            _converge_pod(pod, state, transport, mgmt_link, report, panel, target, models, opener,
                          Writer(transport, within, dry_run), dry_run)
    except (Busy, Moved):
        raise
    except Exception as e:
        # A transfer takes the bus's lock for itself, and its refusal says nothing of the pod.
        if isinstance(e, OSError) and e.errno == errno.EBUSY:
            raise Busy(os.strerror(errno.EBUSY)) from None
        report.fail(e, mgmt_link)
    finally:
        close_client(transport)


def _staged_pod(pod: PodSpec, personalities_dir: Optional[str], firmware_dir: str,
                builds: Optional[Mapping[str, str]], report: PodReport) -> Optional[Tuple[list, tuple]]:
    """The pod's panel compiled and its firmware target, staged before any hardware is touched: a malformed
    personality file, a second Click or a rotation its Click does not turn by fails this pod's report, never the
    whole run. None once the report names the failure."""
    try:
        _one_click(pod)
        panel = [(spec, discovery.compiled_click(spec.personality, spec.config, personalities_dir))
                 for spec in pod.sensors]
        for spec, compiled in panel:
            _turns(spec, compiled)
        target = firmware_target(pod, firmware_dir, builds)
    except Exception as e:
        report.ok = False
        report.error = str(e) or type(e).__name__
        return None

    return panel, target


def _one_click(pod: PodSpec) -> None:
    """ValueError for a second Click on the pod's socket, since its store holds one Click personality."""
    if len(pod.sensors) > 1:
        first, second = (spec.node or spec.personality for spec in pod.sensors[:2])
        raise ValueError(f"nodes.{second}: the socket of {pod.name} takes one Click, and {first} is on it — drop "
                         f"{second}")


def _turns(spec: SensorSpec, compiled) -> None:
    """ValueError for a Click declared at a mount rotation that its vectors do not take (`turned`)."""
    from nxs.personality.dsl.fields import CompileError, rotation, turned

    try:
        turned(compiled)
    except CompileError as refused:
        raise ValueError(f"nodes.{spec.node or spec.personality}.parameters.{rotation(compiled).name}: "
                         f"{refused}") from None


def _identified(pod: PodSpec, state: SuiteState, transport, mgmt_link, report, opener,
                seen_serials: Optional[dict], dry_run: bool) -> bool:
    """Whether the pod is the one the declaration names before anything is
    written: its serial, one declared pod per silicon, and every other
    declared link reaching the same board."""
    ok, observed = _check_serial(pod, state, transport, report, dry_run=dry_run)
    if not ok:
        return False
    # Two declared pods observing one silicon would converge the same
    # store with two intents; fail the later pod before it writes.
    reference = observed or pod.serial
    if seen_serials is not None and reference:
        other = seen_serials.get(reference)
        if other is not None and other != pod.name:
            report.ok = False
            report.error = (f"same silicon as NXS Pod {other!r} (serial "
                            f"{reference}) — one board is one NXS Pod; "
                            f"merge their links into one entry")
            return False
        seen_serials[reference] = pod.name
    return _verify_edges(pod, mgmt_link, reference, report, opener)


def _firmware_converged(pod: PodSpec, state: SuiteState, transport, report, target,
                        would: str, dry_run: bool, ran: bool) -> bool:
    """Firmware first: a DFU reboot must land on the current address, and commissioning only stages
    the next-boot node-ID. Whether the pod runs the firmware its convergence needs: a pod of a later
    release than this nxs and its pin runs its own."""
    pin, image_path, image = target
    ok, mismatch = _contract_gate(transport, pin, report)
    if not ok:
        return False
    if (kept := kept_firmware(transport, pin)) is not None:
        report.notes.append(kept)
        return True
    drift = _firmware_drifts(pod, state, transport, pin, image, mismatch)
    if ran and drift:
        # The port's schedule flashes a pod before its convergence, a camera pod's alone: one
        # that still runs another build met a schedule that stopped before its flash, a push it
        # refused, a run of no schedule (`--pod`), or an image that names no build to flash by.
        _schedule_flash_refusal(transport, report, pin, image_path, image)
        return False
    if pin and not _converge_firmware(pod, state, transport, report, image_path, image,
                                      would, dry_run, pin, needs_flash=drift):
        return False
    if mismatch and not dry_run:
        return _contract_after_flash(transport, report)
    return True


def _contract_gate(transport, pin: str, report) -> Tuple[bool, Optional[Mismatch]]:
    """(whether the pod may converge, the contract mismatch it reports): a
    pod of another contract converges only through its pinned firmware."""
    mismatch = contract_verdict(transport, unreadable_is_skew=True)
    if mismatch and not pin:
        # No firmware fixes a release that did not read: the pod's own description shows it.
        step = f"nxs describe {report.name}" if mismatch.skew is Skew.UNREAD else "nxs install"
        report.ok = False
        report.error = f"{mismatch.text}, but no firmware is pinned or installed for it — {step}"
        return False, mismatch
    if mismatch:
        report.actions.append(mismatch.text + " — converging firmware first")
    return True, mismatch


def _firmware_drifts(pod: PodSpec, state: SuiteState, transport, pin: str, image, mismatch) -> bool:
    """Whether the pod runs other firmware than its pin. A contract mismatch is drift whatever the
    versions say: a v1 and a v2 image can report the same `fw`."""
    return bool(pin) and (firmware_drift(pod, state, transport, pin, image) or bool(mismatch))


def _schedule_flash_refusal(transport, report, pin: str, image_path: str, image) -> None:
    """The pod's failure where its port's schedule owns its flash and it
    still runs another build than the one the schedule flashes."""
    report.ok = False
    device = transport.read_fw_version()
    if image is not None and device == image and image.endswith("-dirty"):
        # A dirty build names no identity: the same name proves nothing, and the
        # schedule flashes it at every compose until a clean commit builds the image.
        report.error = (f"runs {device}, a dirty build with no identity: its port's schedule "
                        f"flashes it at every compose — build the firmware from a clean commit")
        return
    runs = f"runs {device or 'an unknown build'}, not {image or pin}"
    report.error = (f"{runs}: its port's schedule flashes it — nxs compose" if image is not None
                    else f"{runs}: its port's schedule flashes it, and {Path(image_path).name} "
                    f"carries no build identity — nxs install")


def _contract_after_flash(transport, report) -> bool:
    """Whether the flashed pod speaks this tool's contract."""
    mismatch = contract_verdict(transport, unreadable_is_skew=True)
    if mismatch:
        report.ok = False
        report.error = (mismatch.text + " after flashing the pinned "
                        "firmware — that image does not speak this "
                        "contract either")
        return False
    return True


def _converge_pod(pod: PodSpec, state: SuiteState, transport, mgmt_link, report, panel,
                  target, models, opener, writer: Writer, dry_run: bool) -> None:
    """Converge an identified pod on its firmware: its node-ID, its model,
    each socket to what its node declares, then its own rows, each written
    in a hold of `writer`, and the time discipline's seed."""
    pin, _image_path, image = target
    writer.run(report, lambda told, would, dry: _commission(pod, mgmt_link, transport, told, would, opener))
    # The model before the panel: a personality whose model is absent does not run.
    if not writer.run(report, lambda told, would, dry: converge_model(transport, told, models, would, dry)):
        return
    if panel:
        _converge_declared(pod, state, transport, report, panel, (pin, image), writer, dry_run)
    else:
        # A socket no click feeds is empty: a running personality or a
        # populated store is drift to repair.
        writer.run(report, functools.partial(_converge_empty_panel, pod, state, transport))
    if pod.carries_head and pod.head is None:
        # A head no camera joins is empty by the same law: its cam
        # personalities are cleared. A declared head is the port's
        # schedule's to upload.
        writer.run(report, functools.partial(_converge_empty_head, transport))
    writer.run(report, functools.partial(converge_rows, pod, transport))
    _seed_time_sync(transport, report, dry_run)
    if not report.actions:
        report.actions.append("converged")


def _converge_declared(pod: PodSpec, state: SuiteState, transport, report, panel, firmware: Tuple[str, Optional[str]],
                       writer: Writer, dry_run: bool) -> None:
    """The declared `panel` of `pod` compared with what it runs, and written in one hold of `writer` where it drifts
    (`_converge_panel`). The comparison is the longest read of a convergence, so no hold spans it."""
    digest = panel_hash(panel)
    writer.look()
    drift = detect_pod_drift(pod, panel, transport, state, digest, *firmware)
    writes = not dry_run and (drift.personality or drift.shape or drift.params)
    with writer.hold() if writes else contextlib.nullcontext():
        _converge_panel(pod, state, transport, report, panel, digest, drift, "would " if dry_run else "", dry_run)


#: How long a seed asks again. Straight after a panel deploy the pod has its store writes and the probe ahead of it.
_SEED_PATIENCE_S = 2.0


def _seed_time_sync(transport, report, dry_run: bool) -> None:
    """Seed the time discipline on the first converge. A failed seed is a
    note, not a pod failure: the next compose seeds it again, and so does the
    pusher or the bridge of an NXS Pod that has one. It is no action,
    since the time sync runs on every compose and would leave `converged`
    unreachable."""
    if dry_run or not isinstance(transport, SupportsTimeSync):
        return
    try:
        if (bound := _pushed_bound(transport, time.monotonic() + _SEED_PATIENCE_S)) is not None:
            report.notes.append(f"time sync seeded (±{bound} µs)")
    except Exception as e:
        report.notes.append(f"time sync not seeded ({exc_detail(e)}): the next nxs compose tries again")


def _pushed_bound(transport, deadline: float) -> Optional[int]:
    """The bound of the first round the pod takes; the TimeoutError of the last one once `deadline` has passed."""
    while True:
        try:
            return estimate_and_push(transport)
        except TimeoutError:
            if time.monotonic() >= deadline:
                raise


def _open_pod(pod: PodSpec, opener):
    """Open the first link that answers, in declared order. Silent links are
    noted; when none answers, the error names every route, or the declared
    camera door of a release 1.2 NXS Pod, which answers no probe."""
    from nxs.camera.pod_source import camera_door_refusal

    notes, down = [], []
    for link in pod.links:
        transport, note = _open_edge(link, opener)
        if transport is not None:
            if note:
                notes.append(note)
            notes.extend(f"edge {d}: down" for d in down)
            return transport, link, notes, ""
        down.append(link.describe() + (f" ({note})" if note else ""))
    # The miss asks the library's classifier before it speaks.
    for link in pod.links:
        if (refused := camera_door_refusal(link, opener)) is not None:
            return None, None, [], f"{refused.fact} — {refused.step}"
    return None, None, [], "no response on " + " or ".join(down)


def _open_edge(link, opener):
    """Open and probe one link, returning `(transport, note)` or `(None,
    reason)`. A silent cyphal-can link is retried at the factory default node-id."""
    transport, failed = _probed(link, opener, link.client_kwargs())
    if transport is not None:
        return transport, ""
    if failed is not None:
        return None, failed
    factory = CyphalDefaults.DEFAULT_NODE_ID
    if link.transport == "cyphal-can" and link.node_id != factory:
        transport, failed = _probed(link, opener, dict(link.client_kwargs(), remote_node_id=factory))
        if transport is not None:
            return transport, f"found at factory node-id {factory}"
        if failed is not None:
            return None, failed
    return None, ""


def _probed(link, opener, kwargs: Mapping[str, object]):
    """`link` opened with `kwargs` and probed: `(transport, None)`, `(None, None)` silent, else `(None, why)`."""
    try:
        transport = opener(link.transport, **kwargs)
    except Exception as e:
        return None, str(e) or type(e).__name__

    return (transport, None) if _probe_or_close(transport) else (None, None)


def _verify_edges(pod: PodSpec, mgmt_link, reference, report,
                  opener) -> bool:
    """Prove every non-management link reaches the same silicon before anything
    is written. A down link is a note; a different serial fails the pod."""
    for link in pod.links:
        if link is mgmt_link:
            continue
        transport, _ = _open_edge(link, opener)
        if transport is None:
            report.notes.append(f"edge {link.describe()}: down")
            continue
        unreadable = None
        try:
            try:
                raw = transport.read_serial()
            except Exception as e:
                # A NACKed transaction is not evidence of a wrong connection; keep the
                # two apart so a transient read never re-pins a good harness.
                raw, unreadable = None, e
            seen = raw.hex() if raw else None
        finally:
            try:
                transport.close()
            except Exception:
                pass
        if unreadable is not None:
            report.ok = False
            report.error = (f"edge {link.describe()}: serial unreadable "
                            f"({unreadable}) — retry; this is not a "
                            f"wrong-connection verdict")
            return False
        if reference is None or seen != reference:
            report.ok = False
            report.error = (f"cannot verify {link.describe()} reaches this "
                            f"board: it reports {seen or 'no serial'}, the "
                            f"management link saw {reference or 'no serial'}")
            return False
        report.notes.append(f"edge {link.describe()}: up")
    return True


def _probe_or_close(transport) -> bool:
    """Probe the transport, closing it on a negative answer *or* a raised
    probe (a serial link can throw) so a dead pod never leaks a handle. Busy
    where another program held the bus past the probe's wait: the pod was
    not asked."""
    held = False
    try:
        if transport.probe():
            return True
        held = transport.probe_failure_detail() == os.strerror(errno.EBUSY)
    except Exception:
        pass
    try:
        transport.close()
    except Exception:
        pass
    if held:
        raise Busy(os.strerror(errno.EBUSY))
    return False


def _check_serial(pod: PodSpec, state: SuiteState, transport, report,
                  *, dry_run: bool):
    """Read the serial of the board behind the management link, returning
    `(ok, serial)`. Where the declaration pins a serial, it is the pod's
    identity, and a board that reports another fails the pod. Without a
    pin the board is fungible: the state file records the serial it
    reports, when the pod first answers and on every change, and the pod
    goes on."""
    raw = transport.read_serial()
    if raw is None:
        if pod.serial:
            report.notes.append("serial pin not verifiable on this transport")
        return True, None
    seen = raw.hex()

    if pod.serial:
        if seen != pod.serial:
            report.ok = False
            report.error = (f"serial mismatch: declaration pins {pod.serial}, "
                            f"device reports {seen} — update the NXS Pod's "
                            f"serial pin in the declaration if this board swap "
                            f"is intended")
            return False, seen
        return True, seen

    recorded = state.pod(pod.name).get("serial")
    if seen == recorded:
        return True, seen
    if not dry_run:
        state.record(pod.name, serial=seen)
    if recorded is None:
        report.actions.append(f"{'would record' if dry_run else 'recorded'} serial {seen}")
    else:
        report.actions.append(f"serial {seen} (was {recorded})")
    return True, seen


def _commission(pod: PodSpec, mgmt_link, transport, report, would: str,
                opener):
    """Persist the declared Cyphal node-id on every CAN link whose device
    differs. A down link converges on a later apply."""
    for link in pod.links:
        if link.transport != "cyphal-can":
            continue
        if link is mgmt_link:
            _commission_edge(link, transport, report, would)
            continue
        edge_transport, _ = _open_edge(link, opener)
        if edge_transport is None:
            continue
        try:
            _commission_edge(link, edge_transport, report, would)
        finally:
            try:
                edge_transport.close()
            except Exception:
                pass


def _commission_edge(link, transport, report, would: str):
    identity = transport.read_identity()
    current = identity.get("node_addr")
    if current == link.node_id:
        return
    if not would:
        transport.commission(node_addr=link.node_id)
    report.actions.append(f"{would}commission node-id {link.node_id} "
                          f"(now {current}; adopts on next power-cycle)")


def _converge_firmware(pod: PodSpec, state: SuiteState, transport, report,
                       image_path: str, image: Optional[str], would: str,
                       dry_run: bool, pin: str, *, needs_flash: bool) -> bool:
    """DFU to `pin` (the pod's own, else the assets' release) when
    `needs_flash` (`PodDrift.fw`) says the device runs something else, and
    judge the push as `run firmware` does: the pod fails unless it boots the
    pushed image, proven by `image`, the build identity the image carries,
    where it carries one."""
    if not needs_flash:
        recorded = state.pod(pod.name)
        if image is not None and not dry_run and (recorded.get("fw_version"),
                                                  recorded.get("build")) != (pin, image):
            # The identity proves the pinned image: `describe`'s rule reads the record, and
            # `compose --dry-run` the build.
            state.record(pod.name, fw_version=pin, build=image)
        return True
    device = transport.read_fw_version()

    report.actions.append(
        f"{would}flash firmware {pin} "
        f"(device reports {device or 'no version'})")
    if dry_run:
        return True

    ok, line, _after, refused = push_verdict(transport, image_path, pin, before=device)
    if not ok:
        report.ok = False
        # A push the pod did not take ends in the firmware step's refusal, as `nxs up` words it.
        report.error = f"{refused.fact} — {refused.step}" if refused else line.removeprefix("✗ ")
        return False
    state.record(pod.name, fw_version=pin, build=image)
    return True


def _converge_panel(pod: PodSpec, state: SuiteState, transport, report,
                    panel, digest: str, drift: PodDrift, would: str,
                    dry_run: bool):
    """Repair proportionately: a wrong or missing personality or a changed panel
    shape redeploys the store; any other panel is converged in place
    (`_converge_in_place`)."""
    if not drift.deploys():
        _converge_in_place(transport, report, panel, drift, would, dry_run)
        return

    from nxs.personality.losses import replaced

    names = [compiled.name for _, compiled in panel]
    report.actions += [would + line for line in replaced(pod, panel, transport, state)]
    report.actions.append(f"{would}deploy panel: {', '.join(names)}")
    if dry_run:
        return

    # Built before the store changes: an image the socket cannot take is
    # refused with the CLICK socket as it holds its personality.
    image = dump(panel[0][1])
    # Read before anything stops: a store a session holds refuses the deploy with the pod as it runs.
    held = click_sockets(transport)
    # Parked before the store changes: the runner's verdict must not outlive
    # the personality it judged.
    park(transport)
    for socket in held:
        transport.delete(socket)
    transport.upload_image(image)
    transport.save()
    # From here the socket holds this host's image, whether or not it starts.
    state.record(pod.name, click_crc=zlib.crc32(image))
    # The personality runs from its store socket, as it does at boot: the
    # socket names it to every process, where an image run from RAM is
    # known to its uploader alone.
    transport.activate(_landed(transport, image))
    _panel_verdict(transport, report, names, await_driver_up(transport), panel[0][0].node)
    state.record(pod.name, panel_hash=digest)


def _converge_in_place(transport, report, panel, drift: PodDrift, would: str, dry_run: bool) -> None:
    """Converge a panel the store holds as declared: param-only drift is
    retuned in place, each at the index the reading found it at, and the
    declared panel over a Click nothing answers stays stored, under the
    Click's note (`_panel_verdict`), its params retuned as well."""
    if drift.click_absent:
        _panel_verdict(transport, report, [compiled.name for _, compiled in panel],
                       RunnerStates.RunnerState.PROBE_FAILED, panel[0][0].node)
    for name, (desired, live) in sorted(drift.params.items()):
        report.actions.append(f"{would}retune {name} {live}→{desired}")
        if not dry_run:
            transport.write_param(drift.indices[name], desired)


def _panel_verdict(transport, report, names: List[str], runner: int, node: str = "") -> None:
    """The verdict on a deployed panel by the state its runner settled in,
    into `report`: the personality the CLICK socket runs where it measures,
    the fact of a failed probe, or the state it stopped in. A runner in
    PROBE_FAILED is read again on the settle bound while its probe's verdict
    reads passed (`pod_probe.settled_runner`): a later attempt that passed
    holds it there until its first sample. A socket nothing answers in is a
    state of the rig, not of the declaration: the NXS Pod comes up without
    its Click, `node`, which a note names."""
    from nxs.personality.pod_probe import settled_runner, verdict_fact

    verdict = None
    if runner == RunnerStates.RunnerState.PROBE_FAILED:
        runner, verdict = settled_runner(transport)
    # The verdict reads the name the store socket serves while it runs.
    socket = running_socket(transport)
    running = transport.read_socket(socket) if socket is not None else None
    if runner == RunnerStates.RunnerState.MEASURING:
        _named_verdict(report, names, running, cuts_names(transport))
    elif runner == RunnerStates.RunnerState.PROBE_FAILED:
        # A failed probe after the deploy's own run is a verdict: the deploy
        # did not realize the declaration.
        # The fact and the note stand on the verdict the settle read.
        fact, step = verdict_fact(transport, verdict, "the deployed personality")
        if verdict == NxsMap.ProbeVerdict.SILENT:
            report.notes.append(f"{node or names[0]}: {fact}: the NXS Pod comes up without it")
            return
        report.ok = False
        report.error = f"{fact} ({step}, then `nxs describe`)"
    else:
        report.ok = False
        report.error = (f"the personality did not come up — runner is "
                        f"{RunnerStates.RunnerState._NAMES.get(runner, runner)}")


def _named_verdict(report, names: List[str], running, cut: bool) -> None:
    """The verdict on a runner that measures, into `report`: the one of the panel's `names` the store's entry
    `running` names, by its first letters where the route `cut` it, or the fact that it names none of them, None
    for a runner on no stored image."""
    served = running.name if running is not None else ""
    active = next((name for name in names if served == name or (cut and names_personality(served, name))), None)
    if active is not None:
        report.actions.append(f"active: {active}")
        return
    report.ok = False
    report.error = (f"the NXS Pod runs {served if running is not None else 'no stored image'} from its store, "
                    f"none of the panel's {', '.join(names)}")


def _landed(transport, image: bytes) -> int:
    """The store socket the saved sampling `image` landed in, by its CRC-32: an
    NXS Module's IMAGE socket, else an NXS Pod's CLICK socket, which a pod
    that serves no CRC-32 names too."""
    infos, _stale = store_sockets(transport)
    crc = zlib.crc32(image)
    return next((socket for socket, info in infos.items() if info.crc == crc), NxsMap.StoreSocket.CLICK)


def _clear_click(transport) -> None:
    """Empty the CLICK socket where it holds an image, and leave the CAMERA
    socket's: it is the camera steps'."""
    for socket in click_sockets(transport):
        transport.delete(socket)


def _converge_empty_panel(pod: PodSpec, state: SuiteState, transport,
                          report, would: str, dry_run: bool):
    """Converge a declared-empty panel: stop the personality and clear the
    CLICK socket when either is present; record the empty panel hash. A
    name the pod reports beside an empty CLICK socket is its camera's, unless it
    runs a sampling image, one `upload` program's load into RAM. The runner
    judges the panel beside the socket: a runner that holds an image no
    socket holds and no host named (`RAM_IMAGE`), running or parked in
    PROBE_FAILED, is drift as well. The socket's image is erased whether or
    not this host's store holds it, and its line names it (`_erased`)."""
    from nxs.personality.status import RAM_IMAGE, running_personality

    running = running_personality(transport)
    sockets = click_sockets(transport)
    if not sockets and not (running == RAM_IMAGE or (running and _runs_sampling(transport))):
        return
    ran = f", the NXS Pod runs {running}" if running else ""
    erased = _erased(transport, sockets, pod.name)
    report.actions.append(f"{would}erase {erased} (declared empty{ran})" if erased
                          else f"{would}clear panel (declared empty{ran})")
    if dry_run:
        return
    park(transport)
    transport.vm_reset()
    _clear_click(transport)
    state.record(pod.name, panel_hash=panel_hash([]))


def _converge_empty_head(transport, report, would: str, dry_run: bool) -> None:
    """Converge a head no camera joins: empty the CAMERA socket, whether or
    not this host's store holds its cam personality, and name what it erases
    (`_erased`). The head streams on until the port's next bring-up."""
    sockets = held_sockets(transport, HEAD_SOCKET)
    if not sockets:
        return
    erased = _erased(transport, sockets, report.name)
    report.actions.append(f"{would}erase {erased} (declared empty)" if erased
                          else f"{would}clear head (declared empty, the NXS Pod holds a cam personality)")
    if dry_run:
        return
    for socket in sockets:
        transport.delete(socket)


def _erased(transport, sockets: List[int], node: str) -> str:
    """What erasing `sockets` of the NXS Pod `node` erases, as its line names
    it: the image's name and the CRC-32 its socket serves, then the node and
    the socket. "" where the NXS Pod describes no image there."""
    from nxs.personality.client import DeviceRefused

    for socket in sockets:
        try:
            info = transport.read_socket(socket)
        except DeviceRefused:
            continue
        if getattr(info, "name", ""):
            checksum = f" 0x{info.crc:08x}" if getattr(info, "crc", None) else ""
            return f"{info.name}{checksum} from {node}'s {NxsMap.StoreSocket._NAMES[socket]} socket"
    return ""


def _runs_sampling(transport) -> bool:
    """Whether the pod's main VM runs a sampling (LOOP) image."""
    from nxs.personality.client import RUNNING_SOCKET, ERRNO_EBUSY, DeviceRefused, SupportsSocketPeek
    from nxs.image import MODEL_NAMES, ExecutionModel

    if not isinstance(transport, SupportsSocketPeek):
        return True
    try:
        info = transport.read_socket(RUNNING_SOCKET)
    except DeviceRefused as exc:
        if exc.code == ERRNO_EBUSY:
            raise
        return False
    return info is not None and info.model == MODEL_NAMES[ExecutionModel.LOOP]
