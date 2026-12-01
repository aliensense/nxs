# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A device's convergence to its declaration entry (`converge_pod`), the
program of a device that serves the NXS Device Interface, an NXS Pod's and
an NXS Module's alike. Compiles the panel, opens the management link,
verifies identity and every other link, then DFU, commission, the model
partition, deploy, and the device's own rows, skipping what already
matches. The cam personalities this host holds are its caller's to hand in
(`cameras`), since the camera family is no import of a device's programs."""
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from nxs._generated_constants import CyphalDefaults, NxsMap, RunnerStates
from nxs.personality.client import SupportsTimeSync, estimate_and_push, exc_detail, running_socket, store_sockets
from nxs.personality.drift import (CLICK_SOCKET, HEAD_SOCKET, PodDrift, click_sockets, detect_pod_drift,
                                   firmware_drift, held_sockets, socket_names)
from nxs.personality.models import converge_model
from nxs.suite.schema import PodSpec
from nxs.suite.views import declared_rows, pod_door, rows_drift
from nxs.personality.state import SuiteState
from nxs.personality.status import close_client, firmware_target
from nxs.image_program import dump
from nxs.personality.firmware import Mismatch, Skew, contract_verdict, kept_firmware, push_verdict
from nxs.time_sync import await_driver_up, park
from nxs import discovery

#: The cam personalities this host holds, by name, as the caller hands them in.
Cameras = Callable[[], Iterable[str]]

#: The next steps for a pod whose socket holds an image this host's store
#: does not hold: `compose` keeps it, so neither its refusal nor `describe`
#: names `nxs compose`.
KEPT_IMAGE_ALTERNATIVES = ("nxs install <directory>", "nxs generate")


@dataclass
class PodReport:
    """One pod's converge result: `actions` done to the device, `notes`
    observations independent of drift. `converged` derives from `actions` alone."""
    name: str
    link: str
    ok: bool = True
    actions: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    error: str = ""

    def lines(self) -> List[str]:
        """The pods step's lines of the report: the device and its route, then each action, each note and
        the error of a device that failed."""
        out = [f"{'✓' if self.ok else '✗'} {self.name} ({self.link})"]
        out += [f"    {line}" for line in (*self.actions, *self.notes)]

        return out + ([f"    {self.error}"] if not self.ok else [])


def panel_hash(panel: list) -> str:
    """Digest of the panel as deployed: each sensor's personality, its config
    and the image this tool compiled for it. A tool that compiles the same
    intent into another image redeploys it."""
    payload = [{"personality": spec.personality, "config": spec.config,
                "image": hashlib.sha256(compiled.bytecode).hexdigest()}
               for spec, compiled in panel]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()).hexdigest()


def converge_pod(pod: PodSpec, state: SuiteState, *, dry_run: bool,
                 opener, firmware_dir: str,
                 personalities_dir: Optional[str], cameras: Cameras,
                 seen_serials: Optional[dict] = None, ran: bool = False,
                 models=(), builds: Optional[Mapping[str, str]] = None) -> PodReport:
    """The device `pod` brought to its declaration entry over the route `opener` opens first, its
    report answered: its identity, its firmware from `firmware_dir` (a generation's `builds` by pod
    where given), then its node-ID, the model `models` names, its panel, its head and its rows.
    `cameras` answers the cam personalities this host holds, which a head's images are judged by.
    `seen_serials` holds the silicon each earlier pod of the run reported, and `ran` says the pod's
    firmware is its port's schedule's."""
    report = PodReport(name=pod.name, link=pod.links[0].describe())
    would = "would " if dry_run else ""
    staged = _staged_pod(pod, personalities_dir, firmware_dir, builds, report)
    if staged is None:
        return report
    panel, target = staged

    transport = mgmt_link = None
    try:
        transport, mgmt_link, notes, error = _open_pod(pod, opener)
        if transport is None:
            report.ok = False
            report.error = error
            return report
        report.link = mgmt_link.describe()
        report.notes.extend(notes)
        if (_identified(pod, state, transport, mgmt_link, report, opener, seen_serials, dry_run)
                and _firmware_converged(pod, state, transport, report, target, would, dry_run, ran)):
            _converge_pod(pod, state, transport, mgmt_link, report, panel, target,
                          models, would, dry_run, opener, personalities_dir, cameras)
    except Exception as e:
        _failed_on(report, e, mgmt_link)
    finally:
        close_client(transport)
    return report


def _staged_pod(pod: PodSpec, personalities_dir: Optional[str], firmware_dir: str,
                builds: Optional[Mapping[str, str]], report: PodReport) -> Optional[Tuple[list, tuple]]:
    """The pod's panel compiled and its firmware target, staged before any hardware is touched: a malformed
    personality file fails this pod's report, never the whole run. None once the report names the failure."""
    try:
        panel = [(spec, discovery.load_click_personality(spec.personality, personalities_dir)().compile(spec.config))
                 for spec in pod.sensors]
        target = firmware_target(pod, firmware_dir, builds)
    except Exception as e:
        report.ok = False
        report.error = str(e) or type(e).__name__
        return None

    return panel, target


def _failed_on(report: PodReport, e: Exception, mgmt_link) -> None:
    """The pod's report failed by `e`, raised over `mgmt_link` (None before a link answered): the client's
    return tells a layout no push reaches and the wrong door, as `nxs up` words them."""
    from nxs.camera.pod_source import client_refusal

    report.ok = False
    code = -e.errno if isinstance(e, OSError) and e.errno else None
    refused = client_refusal(code, mgmt_link.bus, mgmt_link.address) if mgmt_link else None
    report.error = f"{refused.fact} — {refused.step}" if refused else f"{type(e).__name__}: {e}"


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
                  target, models, would: str, dry_run: bool, opener,
                  personalities_dir: Optional[str], cameras: Cameras) -> None:
    """Converge an identified pod on its firmware: its node-ID, its model,
    each socket to what its node declares, then its own rows, and the time
    discipline's seed."""
    pin, _image_path, image = target
    _commission(pod, mgmt_link, transport, report, would, opener)
    # The model before the panel: a personality whose model is absent does not run.
    if not converge_model(transport, report, models, would, dry_run):
        return
    if panel:
        digest = panel_hash(panel)
        drift = detect_pod_drift(pod, panel, transport, state, digest, pin, image)
        _converge_panel(pod, state, transport, report, panel, digest,
                        drift, would, dry_run)
    else:
        # A socket no click feeds is empty: a running personality or a
        # populated store is drift to repair.
        _converge_empty_panel(pod, state, transport, report, would,
                              dry_run, cameras, personalities_dir)
    if pod.carries_head and pod.head is None:
        # A head no camera joins is empty by the same law: its cam
        # personalities are cleared. A declared head is the port's
        # schedule's to upload.
        _converge_empty_head(transport, report, would, dry_run, cameras)
    converge_rows(pod, transport, report, would, dry_run)
    _seed_time_sync(transport, report, dry_run)
    if not report.actions:
        report.actions.append("converged")


def _seed_time_sync(transport, report, dry_run: bool) -> None:
    """Seed the time discipline on the first converge. A failed seed is a
    note, not a pod failure: nxsd's pusher seeds it again. It is no action,
    since the time sync runs on every compose and would leave `converged`
    unreachable."""
    if dry_run or not isinstance(transport, SupportsTimeSync):
        return
    try:
        if (bound := estimate_and_push(transport)) is not None:
            report.notes.append(f"time sync seeded (±{bound} µs)")
    except Exception as e:
        report.notes.append(f"time sync not seeded ({exc_detail(e)}) "
                            f"— nxsd's pusher retries it")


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
    probe (a serial link can throw) so a dead pod never leaks a handle."""
    try:
        if transport.probe():
            return True
    except Exception:
        pass
    try:
        transport.close()
    except Exception:
        pass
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
    if not (drift.personality or drift.shape):
        _converge_in_place(transport, report, panel, drift, would, dry_run)
        return

    names = [compiled.name for _, compiled in panel]
    report.actions.append(f"{would}deploy panel: {', '.join(names)}")
    if dry_run:
        return

    # Read before anything stops: the CLICK socket holds one personality,
    # so a panel of more refuses the deploy with the pod as it runs, and so
    # does a store a session holds.
    if len(panel) > PANEL_ROOM:
        report.ok = False
        report.error = (f"the store has room for {PANEL_ROOM} of the panel's "
                        f"{len(panel)} personalities")
        return
    held = click_sockets(transport)
    # Parked before the store changes: the runner's verdict must not outlive
    # the personality it judged.
    park(transport)
    for socket in held:
        transport.delete(socket)
    transport.upload_image(dump(panel[0][1]))
    transport.save()
    # The personality runs from its store socket, as it does at boot: the
    # socket names it to every process, where an image run from RAM is
    # known to its uploader alone.
    transport.activate(_landed(transport, panel[0][1].name))
    _panel_verdict(transport, report, names, await_driver_up(transport), panel[0][0].node)
    state.record(pod.name, panel_hash=digest)


def _converge_in_place(transport, report, panel, drift: PodDrift, would: str, dry_run: bool) -> None:
    """Converge a panel the store holds as declared: param-only drift is
    retuned in place, and the declared panel over a Click nothing answers
    stays stored, under the Click's note (`_panel_verdict`), its params
    retuned as well."""
    if drift.click_absent:
        _panel_verdict(transport, report, [compiled.name for _, compiled in panel],
                       RunnerStates.RunnerState.PROBE_FAILED, panel[0][0].node)
    for name, (desired, live) in sorted(drift.params.items()):
        report.actions.append(f"{would}retune {name} {live}→{desired}")
        if not dry_run:
            transport.set_param(name, desired)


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
        if running is not None and running.name in names:
            report.actions.append(f"active: {running.name}")
        else:
            report.ok = False
            report.error = (f"the NXS Pod runs {running.name if running is not None else 'no stored image'} "
                            f"from its store, none of the panel's {', '.join(names)}")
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


#: The click personalities a pod's store holds: its CLICK socket's one.
PANEL_ROOM = 1


def _landed(transport, name: str) -> int:
    """The store socket a saved sampling image of `name` landed in: an NXS
    Pod's CLICK socket, an NXS Module's IMAGE socket of its name."""
    infos, _stale = store_sockets(transport)
    return next((socket for socket, info in infos.items()
                 if info.model == "loop" and name.startswith(info.name)), NxsMap.StoreSocket.CLICK)


def _clear_click(transport) -> None:
    """Empty the CLICK socket where it holds an image, and leave the CAMERA
    socket's: it is the camera steps'."""
    for socket in click_sockets(transport):
        transport.delete(socket)


def _converge_empty_panel(pod: PodSpec, state: SuiteState, transport,
                          report, would: str, dry_run: bool, cameras: Cameras,
                          personalities_dir: Optional[str] = None):
    """Converge a declared-empty panel: stop the personality and clear the
    CLICK socket when either is present; record the empty panel hash. A
    name the pod reports beside an empty CLICK socket is its camera's, unless it
    runs a sampling image, one `upload` program's load into RAM. The runner
    judges the panel beside the socket: a runner that holds an image no
    socket holds and no host named (`RAM_IMAGE`), running or parked in
    PROBE_FAILED, is drift as well. A socket that holds a personality this
    host's store lacks refuses the pod (`_kept_images`)."""
    from nxs.personality.status import RAM_IMAGE, running_personality

    running = running_personality(transport)
    sockets = click_sockets(transport)
    if not sockets and not (running == RAM_IMAGE or (running and _runs_sampling(transport))):
        return
    if _kept_images(transport, sockets, CLICK_SOCKET, report, cameras, personalities_dir):
        return
    ran = f", the NXS Pod runs {running}" if running else ""
    report.actions.append(f"{would}clear panel (declared empty{ran})")
    if dry_run:
        return
    park(transport)
    transport.vm_reset()
    _clear_click(transport)
    state.record(pod.name, panel_hash=panel_hash([]))


def _converge_empty_head(transport, report, would: str, dry_run: bool, cameras: Cameras) -> None:
    """Converge a head no camera joins: empty the CAMERA socket, naming the
    cam personality it holds. A cam personality this host's store lacks
    refuses the pod (`_kept_images`). The head streams on until the port's
    next bring-up."""
    sockets = held_sockets(transport, HEAD_SOCKET)
    if not sockets or _kept_images(transport, sockets, HEAD_SOCKET, report, cameras):
        return
    held = ", ".join(name for name in socket_names(transport, sockets) if name) or "a cam personality"
    report.actions.append(f"{would}clear head (declared empty, the NXS Pod holds {held})")
    if dry_run:
        return
    for socket in sockets:
        transport.delete(socket)


def _kept_images(transport, sockets: List[int], connector: str, report, cameras: Cameras,
                 personalities_dir: Optional[str] = None) -> bool:
    """Whether a connector's sockets hold an image this host's store does not
    hold, which `compose` cannot put back and so does not erase: the pod's
    report then refuses with the fact and its alternatives. A socket that
    names no image is cleared as before."""
    lost = lost_images(socket_names(transport, sockets), connector, cameras, personalities_dir)
    if not lost:
        return False
    kind = "cam" if connector == HEAD_SOCKET else "click"
    install, generate = KEPT_IMAGE_ALTERNATIVES
    refusal = (f"its {connector} socket holds {', '.join(lost)}, which this host's store does not hold, "
               f"and compose erases no image it cannot put back (declare the part with its {kind} "
               f"personality installed, {install}, or {generate})")
    report.ok = False
    report.error = f"{report.error}\n    {refusal}" if report.error else refusal
    return True


def lost_images(names, socket: str, cameras: Cameras, personalities_dir: Optional[str] = None) -> List[str]:
    """The names among `names`, a socket's images, that this host's store
    does not hold: images `compose` cannot put back, so it does not erase
    them and refuses on the pod (`_kept_images`). A head's names are judged
    by the cam personalities `cameras` answers."""
    return [name for name in names if name and not _store_holds(name, socket, cameras, personalities_dir)]


def _store_holds(name: str, socket: str, cameras: Cameras, personalities_dir: Optional[str] = None) -> bool:
    """Whether this host's store holds the personality a pod's store
    directory names by its first 8 bytes: a cam personality by its name or
    its compatible among `cameras`, a click personality by its key or its
    class name."""
    known = list(cameras()) if socket == HEAD_SOCKET else _click_names(personalities_dir)
    wanted = name.lower()
    return any(key.lower() == wanted or (len(name) == 8 and key.lower().startswith(wanted))
               for key in known)


def _click_names(personalities_dir: Optional[str]) -> List[str]:
    """Every click personality this host can compile, by its key and by the
    class name its image carries."""
    names = []
    for key in discovery.known_click_personalities(personalities_dir):
        names.append(key)
        try:
            names.append(discovery.load_click_personality(key, personalities_dir).__name__)
        except Exception:
            # A personality that does not load is known by its key alone.
            pass
    return names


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


def converge_rows(pod: PodSpec, transport, report, would: str, dry_run: bool):
    """Commit the rows the pod node declares where the pod serves another
    value, through its pod door, then persist them (`STORE_PERSIST`), so
    they hold across a power cycle. The drifting rows of one owner and one
    kind are one commit: the pod judges a commit whole, the CAN rates as
    the pair it leaves in effect. A row the pod serves none of fails the
    pod, naming the rows it serves; a commit the pod does not apply fails
    it, naming the rows and the pod's reason; a route that reaches no pod
    door leaves the rows with a note."""
    drift = rows_drift(pod, transport)
    if drift is None:
        names = ", ".join(sorted(declared_rows(pod)))
        report.notes.append(f"rows {names}: an NXS Pod's parameters commit through its NXS Pod door, and "
                            f"{report.link} reaches none")
        return
    if _unserved(drift, report) or not drift:
        return
    if dry_run:
        for name, (want, live) in sorted(drift.items()):
            report.actions.append(f"{would}set {name} {live}→{want}")
        return
    if _rows_committed(transport, report, drift):
        transport.commission()


def _unserved(drift: Mapping[str, Tuple[int, Optional[int]]], report) -> bool:
    """Whether a row of `drift` is one the pod serves none of: the pod's report failed, naming them."""
    unknown = sorted(name for name, (_want, live) in drift.items() if live is None)
    if unknown:
        report.ok = False
        report.error = (f"{', '.join(unknown)}: the NXS Pod serves no such row "
                        f"(nxs describe nxs-pod on the NXS Pod names the rows it serves)")
        return True

    return False


def _rows_committed(transport, report, drift: Mapping[str, Tuple[int, Optional[int]]]) -> bool:
    """Whether the pod applied each commit of the rows of `drift` through its pod door, one per owner and
    kind; the report fails at the first row the door serves none of, or commit it does not apply."""
    from nxs.personality._libnxs_map import find_row

    with pod_door(transport) as door:
        rows, owners = door.rows(), door.owners()
        commits: Dict[Tuple[int, int], Dict[int, int]] = {}
        for name, (want, _live) in sorted(drift.items()):
            index = find_row(rows, name)
            if index is None:
                report.ok = False
                report.error = f"{name} {want}: the NXS Pod door serves no row {name}"
                return False
            commits.setdefault((owners[index], int(rows[index].kind)), {})[index] = int(want)
        for (_owner, kind), staged in commits.items():
            if not _committed(door, rows, kind, staged, drift, report):
                return False

    return True


def _committed(door, rows, kind: int, staged: Mapping[int, int], drift: Mapping[str, Tuple[int, Optional[int]]],
               report) -> bool:
    """Whether the pod applied the commit of the rows `staged` of one kind, each set said; the report fails,
    naming the rows and the pod's reason, where it did not."""
    from nxs.personality._libnxs_map import MapRefused, MapState
    from nxs.camera.pod_source import door_text

    named = ", ".join(f"{rows[index].name} {value}" for index, value in staged.items())
    try:
        state, error = door.commit(staged, kind)
    except MapRefused as exc:
        report.ok = False
        report.error = f"{named}: {exc}"
        return False
    if state != MapState.READY:
        report.ok = False
        report.error = f"{named}: the NXS Pod did not apply the commit ({door_text(state, error)})"
        return False
    # A row reads as set once the pod applied its commit, never before.
    for index, value in staged.items():
        name = rows[index].name
        report.actions.append(f"set {name} {drift[name][1]}→{value}")

    return True
