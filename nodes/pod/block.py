# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The NXS Pod's block: its door, its programs at their entries, its fills
in the slots it is asked, its head's steps and its firmware build.

The pod answers at its `alias` pin, a lone pod at its `address` pin else
where it straps. Where its root is staged and a camera joins its `head`,
it runs that camera's personality as this host holds it, staged with its
head's action inputs, and takes its head's steps on the pod
(`head_steps.POD`). Its convergence flashes the build its `firmware` pin
names, else the tool's release, where its owner flashes it, then uploads
its camera. With no camera, or a root not staged, it states its door and
its programs, and no image; with no camera, its camera door as a part
of its link (`<link>.camera`). With `owned` 0 it names no file, and with
`flashed` 0 no flash step. A flash step names its build by the CRC-32 of
the build's identity, and the generation keeps the build's image beside
the root, `firmware/<build>.bin` (`nxs.personality.model_files`), which a
generation's listing names by the pod (`recorded`). A pod no root reaches
is brought to a generation by `converge`, read now by `status`, frozen into
the declaration by `freeze`, and timed by the consumer row `resident` hands
the holder, through the personality family's public module."""

from __future__ import annotations

import dataclasses
from pathlib import Path, PurePosixPath
import re
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple
import zlib

from nxs._generated_constants import NxsDevices, NxsMap
from nxs.blocks import OWN, STEP, Frozen, Peer, Refused, Report, Said, Seen, member, served
from nxs.camera import (FLASHED, OWNED, POD, STAGED, Personality, action_inputs, fills, head_of, held,
                        install_hint, programs, running_mode, slots)
from nxs.compose import Plan, Program, Step
from nxs.description import Description
from nxs.personality import ADDRESS, FIRMWARE, converge_device, pod_from_records, would_erase
from nxs.finding import Finding
from nxs.generations import View
from nxs.records.ports import Port
import nxs.personality.family as personality_family
from nxs.roots import Composed, Solved
from nxs.version import earlier_interface_text

#: Where an NXS Pod answers on a bus nothing translates, in order: the address of its register map's
#: strap. Behind an NXS Hub's link the link's serializer translates an alias to it.
STRAPS = (int(NxsDevices.RBDevice.NXS),)
#: The output of its Click's samples, the sensor family's records. It states no record size: the sample
#: bridge reads the record from the pod when it starts.
SAMPLES = Port("samples", NxsMap.PortType.RECORDS, NxsMap.PortDirection.OUTPUT)
#: The NXS Pod's programs, each at its entry: its camera's actions, then its upload and its firmware.
PROGRAMS = ("configure", "park", "start", "timing", "apply", "trigger", "upload", "firmware")
#: The action inputs, each at its staging index.
ACTION_INPUTS = ("mode", "trigger", "line_time", "frame_period")
#: The node type the block plans, and the runner of its programs.
TYPE, RUNNER = "nxs-pod", "pod"
#: The entries of its upload and its flash.
UPLOAD, FLASH = PROGRAMS.index("upload"), PROGRAMS.index("firmware")
#: The port its camera joins, where its link's facts are settled.
HEAD = "head.csi"
#: The pins of the addresses the host reaches the pod and its camera door at behind an NXS Hub's link.
ALIAS, DOOR = "alias", "door"
#: The runner of its camera door.
CAMERA_DOOR = "door"
#: The camera's row of the mode it runs.
MODE_ROW = "mode"
#: The NXS Hub's link ports, `gmsl.<L>`, and the one link of a pod on a host's connector, which a
#: step that serves no resource prints by.
GMSL, ONE_LINK = "gmsl", "A"
#: The blocks above the pod a refusal's place reads: its link's source, the NXS Hub and the owner.
ABOVE = 3
#: The folder of a generation the personality family's files law keeps each build's image in, and the
#: name a flash step asks it by.
FIRMWARE_DIR = "firmware"
#: The pod runner's own lines of an upload, by its block's name: what the upload replaces, then the
#: upload, and of a flash once the pod answers with the pushed build.
HOLDS = re.compile(r"^\S+: holds (?P<held>.*), uploading (?P<name>\S+)$")
UPLOADED = re.compile(r"^\S+: (?P<name>\S+) uploaded to its camera socket$")
PUSHED = re.compile(r"^\S+: firmware (?P<build>\S+) pushed over (?P<held>.*)$")
#: What an upload replaced, where no line of it came before the upload.
ANOTHER = "another build"
#: The state a pod of an earlier interface says in place of `ok`, and its deviation's close: it answers and runs
#: nothing this tool drives until `nxs compose` upgrades it.
EARLIER_INTERFACE = "EARLIER INTERFACE"
EARLIER_INTERFACE_NOTE = "nxs compose upgrades it"
#: The deviation of a pod a declared link of which is silent.
DEGRADED = "degraded (a declared link is silent)"
#: The library's refusals of the pod's firmware step that no second run changes, by the block that took
#: the step: the camera door of a release 1.2 NXS Pod at the address the step reached, and a push the
#: NXS Pod did not take, with the build it answers (`PodBlock::read_held`, `PodBlock::read_booted`).
AT_CAMERA_DOOR = re.compile(r"^(?P<block>\S+): 0x(?P<address>[0-9a-f]+) answers as the camera door of a "
                            r"release 1\.2 NXS Pod$")
NOT_TAKEN = re.compile(r"^(?P<block>\S+): the NXS Pod answers (?P<build>.+) after the push of firmware "
                       r"0x[0-9a-f]{8}$")
#: The library's refusal before a push whose image another key signed than the NXS Pod's bootloader takes,
#: each key by its kind (`PodBlock::judge_key`).
OTHER_KEY = re.compile(r"^(?P<block>\S+): the NXS Pod's bootloader takes the (?P<takes>\w+) key, and firmware "
                       r"0x[0-9a-f]{8} is signed with the (?P<signed>\w+) key$")
#: A door the step cannot name behind an NXS Hub's link, whose address is an alias.
UNNAMED_DOOR = "<its NXS Pod door>"


class PodBlock:
    """The block of an NXS Pod node."""

    def describe(self) -> Description:
        """The NXS Pod's description, from its own trailer's records, and the output of its Click's samples."""
        described = pod_from_records(TYPE)
        return dataclasses.replace(described, ports=(*described.ports, SAMPLES))

    def answers(self) -> Tuple[Dict[str, int], ...]:
        """Where an NXS Pod answers on a bus nothing translates and no declaration states, by
        presence at each address it straps (`STRAPS`)."""
        return tuple({"address": address} for address in STRAPS)

    def options(self, view):
        """None: the pod states no row of its own until it answers."""
        del view
        return {}

    def compose(self, solved: Solved) -> Optional[Plan]:
        """The NXS Pod's plan in the root `solved` reads: its door alone with no camera at its head or
        a root not staged, else the pod running its camera."""
        camera = solved.peer(HEAD)
        if not _flag(solved, STAGED):
            return _door(solved, None, camera)
        if camera is None or camera.left_out:
            return _door(solved, _build(solved, carries=False), camera)
        return _carrying(solved, camera)

    def kept(self, view: View) -> Dict[Tuple[str, int], Path]:
        """The generation's files the pod's flash steps ask, by the name and key a step names: each
        `firmware/<build>.bin` of `view` by the CRC-32 of its build's identity."""
        out = {}
        for name, path in view.files.items():
            place = PurePosixPath(name)
            if len(place.parts) == 2 and place.parts[0] == FIRMWARE_DIR and place.suffix == ".bin":
                out[(FIRMWARE_DIR, zlib.crc32(place.stem.encode("ascii")))] = path
        return out

    @property
    def family(self) -> str:
        """The family whose files law keeps the builds a flash step names (`kept`), by the name of its
        public module."""
        return personality_family.__name__

    def recorded(self, node: Any, composed: Optional[Composed], view: View) -> Dict[str, str]:
        """What a generation records of the pod `node` in the root `composed`: `firmware`, the build its
        flash steps name among the builds `view` keeps (`kept`), none where no step flashes it. With no
        root, `node` is the declaration's pod node on its own bus, and its build is the kept image its pin
        names (`_pinned`)."""
        if composed is None:
            return _pinned(node, view)
        builds = {crc: path.stem for (_folder, crc), path in self.kept(view).items()}
        named = sorted({builds[crc] for crc in composed.staged(node, FLASH) if crc in builds})

        return {"firmware": named[0]} if named else {}

    #: The NXS Pod `node`, the declaration's pod node that no root reaches, brought to the
    #: generation its view shows of it: its firmware from the generation's own copy, its node-ID,
    #: its model, its panel, its empty head and its rows.
    #: The personality family's program does it (`nxs.personality.converge_device`). 0, or a negative errno.
    converge = staticmethod(converge_device)

    #: What that convergence takes from the NXS Pod `node` for good, erased or replaced, read with nothing written
    #: (`nxs.personality.would_erase`).
    would_erase = staticmethod(would_erase)

    def status(self, node: Any, resident: bool = False) -> Report:
        """What the NXS Pod `node`, a pod node of the declaration, reads now
        (`nxs.personality.status_device`), under nxsd where `resident`: the fields of its report (whether it
        is up, its personality, its VM, its firmware, its sync, serial and calibration verdicts, its drift and
        the personalities its store holds), its lines (`_status_lines`), which the frame that prints the rig's
        pods places under the node's name, and the finding of a silent or a deviating pod (`_silent`)."""
        from nxs.personality import status_device

        read = status_device(node, resident)

        return Report(lines=_status_lines(node, read), findings=_silent(node, read),
                      fields={field.name: getattr(read, field.name) for field in dataclasses.fields(read)})

    def freeze(self, node: Any, dry: bool = False) -> Frozen:
        """The NXS Pod `node`, the declaration's pod node that no root reaches, as `nxs generate --freeze`
        adopts its live tuning into the declaration (`nxs.personality.freeze_device`), a `dry` run naming
        what it would freeze."""
        from nxs.personality import freeze_device

        return freeze_device(node, dry)

    def resident(self, node: Any, view: View) -> Tuple[Any, ...]:
        """The consumer rows the holder hands the resident for the NXS Pod `node`, the declaration's pod node
        that no root reaches: its time push (`nxs.personality.time_push`)."""
        from nxs.personality import time_push

        del view
        return time_push(node)

    def report(self, seen: Seen) -> Report:
        """The pod's own line of a firmware step that took its resource down and that no second run changes
        (`_refused`), and the rows the kernel's default serves (`blocks.served`)."""
        return Report(lines=_refused(seen), rows=served(seen, self.describe().rows))

    def said(self, step: Said) -> Optional[str]:
        """A turn of the pod's camera in the guides' words, by the NXS Pod's link (`_link_of`) and the
        image it runs: `NXS Pod B: configure (imx900)`, and the runner's own lines of an upload and a flash
        (`_own`). None for the steps of its upload, its flash and its head's rows and a pod that runs no
        image, which the bench alone reads."""
        if step.program == OWN:
            return _own(step)
        if step.image is None or not 0 <= step.program < UPLOAD:
            return None
        return f"NXS Pod {_link_of(step.resource)}: {PROGRAMS[step.program]} ({step.image})"


def _refused(seen: Seen) -> Tuple[str, ...]:
    """The pod's line of the firmware step that took its resource down, `NXS Pod <node>: <fact>` in the
    released words, with its one next command under it (`_refusal`); none for any other step, another
    block's step and a resource that runs."""
    resource, ended = seen.resource, seen.ended
    if resource is None or resource.state != "down" or ended is None:
        return ()
    said = _refusal(seen.node, resource.name, ended.refusal)

    return (f"NXS Pod {seen.node}: {said.fact}", f"{STEP}{said.step}") if said is not None else ()


def _refusal(node: str, resource: str, refusal: str) -> Optional[Any]:
    """The firmware step's refusal (`FirmwareRefusal`) of the pod `node` the library's `refusal` words: at
    the camera door of a release 1.2 NXS Pod, its address row with the NXS Pod door one below the address
    the step reached, a door it names by its place behind an NXS Hub's link (`resource`); a push not
    taken, with the build the NXS Pod answers; a push refused for its key, with both keys' kinds. None for
    any other refusal."""
    from nxs.personality import FIRMWARE_REFUSALS, OLD_BUILD, WRONG_DOOR, FirmwareRefusal, firmware_refusal, key_refusal

    door, taken, keyed = AT_CAMERA_DOOR.match(refusal), NOT_TAKEN.match(refusal), OTHER_KEY.match(refusal)
    if taken is not None and taken["block"] == node:
        return firmware_refusal(OLD_BUILD, build=taken["build"])
    if keyed is not None and keyed["block"] == node:
        return key_refusal(keyed["takes"], keyed["signed"])
    if door is None or door["block"] != node:
        return None
    if resource.startswith(f"{GMSL}."):
        wrong = FIRMWARE_REFUSALS[WRONG_DOOR]
        return FirmwareRefusal(wrong.fact, wrong.step.format(node=node, door=UNNAMED_DOOR))
    return firmware_refusal(WRONG_DOOR, pod=node, address=int(door["address"], 16))


def _status_lines(node: Any, read: Any) -> Tuple[str, ...]:
    """The released words of the NXS Pod `node` on its own bus as `read` (`PodStatus`) read it: the route that
    answered with `ok`, its serial, its firmware and its click personality, then its outputs, then a `! ` line
    for each way it deviates from its declaration. A pod that does not answer is its routes and `NO ANSWER`, one
    of an earlier interface `EARLIER INTERFACE` with its firmware, and one nxsd's time push holds is not read."""
    if read.held:
        return (f"not read, nxsd's time row holds {read.link}",)
    if not read.up:
        return (f"{'; '.join(route.describe() for route in node.links)}  NO ANSWER",)
    said = (("serial", read.serial), ("fw", read.fw_version), ("click personality", read.personality))
    known = "".join(f"  {label} {value}" for label, value in said if value and value != "-")
    head = f"{read.link}  {EARLIER_INTERFACE if read.earlier_interface is not None else 'ok'}{known}"
    outputs = (f"outputs: {' '.join(read.outputs)}",) if read.outputs else ()

    return (head, *outputs, *_deviations(node, read))


def _silent(node: Any, read: Any) -> Tuple[Finding, ...]:
    """The finding of the declared NXS Pod `node` that does not answer on any of its routes, with the read that
    judges it again, of one that deviates from its declaration (`_deviations`), with the compose that brings
    it back, and of each Click it draws while it runs no click personality (`_clickless`); none for a pod that
    runs as declared and one nxsd's time push holds."""
    if read.held:
        return ()
    if read.up:
        kinds = [line[2:].split(":")[0] for line in _deviations(node, read)]
        deviates = (Finding(f"nodes.{node.name}", f"{node.name} deviates from its declaration: {', '.join(kinds)}",
                            ["nxs compose"]),) if kinds else ()
        return deviates + _clickless(node, read)
    routes = "; ".join(route.describe() for route in node.links)

    return (Finding(f"nodes.{node.name}", f"{node.name} does not answer on {routes}", [f"nxs describe {node.name}"]),)


def _clickless(node: Any, read: Any) -> Tuple[Finding, ...]:
    """The finding of each Click the declaration draws on the socket of the NXS Pod `node` where `read` reads
    the pod running no click personality, by the Click's node, with the compose that lands it; none for a pod
    of an earlier interface, whose reads mean nothing."""
    if read.earlier_interface is not None or read.personality not in ("", "-"):
        return ()

    fact = f"{node.name} runs no click personality, and the declaration draws {{}} on its mikroBUS socket"

    return tuple(Finding(f"nodes.{click.node or node.name}", fact.format(click.personality), ["nxs compose"])
                 for click in node.sensors)


def _deviations(node: Any, read: Any) -> Tuple[str, ...]:
    """A `! ` line for each way the pod `node` as `read` read it deviates from its declaration: the interface it
    serves alone where it is an earlier one, else a silent declared link, a VM not measuring, drift, a serial its
    pin does not name and a stale calibration. A pod that declares no Click converges to a parked runner, so its
    idle VM agrees, and a calibration guard with no personality running has nothing to compare against."""
    if read.earlier_interface is not None:
        return (f"! interface: {earlier_interface_text(read.earlier_interface)}; {EARLIER_INTERFACE_NOTE}",)
    kinds = (("link", DEGRADED if read.degraded else ""), ("vm", _vm(node, read)),
             ("drift", read.drift if read.drift not in ("", "-") else ""),
             ("serial", read.serial_ok if read.serial_ok == "MISMATCH" else ""), ("cal", _cal(read)))

    return tuple(f"! {kind}: {fact}" for kind, fact in kinds if fact)


def _vm(node: Any, read: Any) -> str:
    """The VM's deviation, its state where it measures nothing, none for the idle VM of a pod that declares no
    Click, whose runner compose parks."""
    parked = not node.sensors and read.vm_state == "idle"

    return read.vm_state if read.vm_state not in ("", "running") and not parked else ""


def _cal(read: Any) -> str:
    """The calibration guard's deviation where a personality runs, none where none runs, since the guard then has
    nothing to compare against."""
    return read.cal if read.cal in ("STALE", "unguarded") and read.personality not in ("", "-") else ""


def _pinned(node: Any, view: View) -> Dict[str, str]:
    """The build a generation keeps for the pod `node` on its own bus: the stem of the image its convergence
    flashes from the generation's own `firmware/` folder, the one its pin names, else the tool's release
    (`firmware.build_of`). None for an NXS Module, for a generation that keeps no build, and for a pin no kept
    build carries."""
    from . import firmware

    kept = [path for name, path in view.files.items() if PurePosixPath(name).parts[0] == FIRMWARE_DIR]
    found = firmware.build_of(node.firmware, kept[0].parent) if kept and not node.nxs_module else None

    return {"firmware": found.path.stem} if found is not None else {}


def _own(step: Said) -> Optional[str]:
    """A line the pod's runner logged of its own, in a compose report's words: an upload by what the
    line before it says the pod held, `cam0/B: NXS Pod nxs-pod-cam0-b holds Imx335, uploading imx900 ... ok`,
    and a flash, `cam0/B: NXS Pod nxs-pod-cam0-b runs <held>, pushing <build> ... ok`. None for what an
    upload replaces, which the bench alone reads, and any other line as the runner logged it."""
    if HOLDS.match(step.line):
        return None
    pod = f"{step.root}/{_link_of(step.resource)}: NXS Pod {step.node}"
    if (m := UPLOADED.match(step.line)) is not None:
        held = HOLDS.match(step.before or "")
        return f"{pod} holds {held['held'] if held is not None else ANOTHER}, uploading {m['name']} ... ok"
    if (m := PUSHED.match(step.line)) is not None:
        return f"{pod} runs {m['held']}, pushing {m['build']} ... ok"
    return step.line


def _link_of(resource: Optional[str]) -> str:
    """The link a pod's step names: the member of the resource it serves (`gmsl.B` is `B`), the one link
    where it serves none."""
    return member(resource) if resource is not None else ONE_LINK


def _door(solved: Solved, build: Optional[Any], camera: Optional[Peer]) -> Plan:
    """The pod's door and its programs, flashed to `build` where one is given, and its camera door as
    a part where no camera joins its head (`_camera_door`)."""
    converged = _converged(build, carries=False)
    return Plan(runner=RUNNER, address=_address(solved), programs=_programs(()), entries=dict(enumerate(PROGRAMS)),
                fills=_fills(solved.asked, {}, converged), parts=_camera_door(solved) if camera is None else ())


def _camera_door(solved: Solved) -> Tuple[Tuple[str, str, int], ...]:
    """The pod's camera door, the part `<link>.camera` of the link it rides, at its `door` pin, else
    one above where the host reaches the pod, as its camera map answers."""
    above = solved.along(solved.through, ABOVE)
    return ((f"{_link(above)}.camera", CAMERA_DOOR, int(solved.pins.get(DOOR, _address(solved) + 1))),)


def _carrying(solved: Solved, camera: Peer) -> Plan:
    """The pod running `camera`'s personality at the mode it runs (`_mode`), its head's steps and inputs."""
    personality = _personality(solved, camera)
    link = solved.attributes.get(HEAD, {})
    at = head_of(personality, _mode(solved, personality, camera))
    build = _build(solved, carries=True)
    steps = fills(at, link, solved.asked, POD)
    files = {(at.name, int(at.crc)): bytes(at.image)} if _flag(solved, OWNED) else {}
    return Plan(runner=RUNNER, address=_address(solved), staging=tuple(action_inputs(at, link)),
                programs=_programs(programs(at, link, POD)), image=(at.name, int(at.crc)),
                fills=_fills(solved.asked, steps, _converged(build, carries=True)),
                files=files, entries=dict(enumerate(PROGRAMS)))


def _flag(solved: Solved, fact: str) -> bool:
    """Whether the root fact `fact` holds, as it does where unstated."""
    return int(solved.facts.get(fact, 1)) != 0


def _address(solved: Solved) -> int:
    """Where the host reaches the pod: its alias, else its address pin, else where it straps."""
    return int(solved.pins.get(ALIAS, solved.pins.get(ADDRESS, STRAPS[0])))


def _programs(heads: Tuple[Program, ...]) -> Tuple[Program, ...]:
    """The pod's programs at their entries, then those its head states on it."""
    own = tuple(Program(name, NxsMap.Event.FORCED, entry=entry, touches=NxsMap.PROGRAM_TOUCH_RESOURCE)
                for entry, name in enumerate(PROGRAMS))
    return own + tuple(heads)


def _personality(solved: Solved, camera: Peer) -> Personality:
    """The personality this host holds of `camera`. Refused where it holds none."""
    compatible = camera.description.identity.compatible
    found = held(compatible)
    if found is None:
        place = _place(solved)
        raise Refused(f"{place}: no personality {compatible} on this host", [install_hint(compatible)], where=place)
    return found


def _mode(solved: Solved, personality: Personality, camera: Peer) -> str:
    """The mode `camera` runs: its declared one, else the one its port's law gives it (`running_mode`)."""
    return running_mode(solved, camera.node, camera.declared, personality.description.row(MODE_ROW))


def _build(solved: Solved, carries: bool) -> Optional[Any]:
    """The build the pod is flashed to, None where its owner flashes it not or the store holds no
    image of it. Refused for a pod that `carries` a camera where the image names no build."""
    # Imported here: the seam test loads this module by its path alone, outside its package.
    from . import firmware

    if not _flag(solved, FLASHED):
        return None
    pin = solved.pins.get(FIRMWARE)
    unnamed = firmware.unbuilt(pin) if carries else None
    if unnamed is not None:
        _refuse_unbuilt(solved, *unnamed)
    return firmware.build_of(pin)


def _refuse_unbuilt(solved: Solved, version: str, path: Path) -> None:
    """Refuse a camera pod whose firmware image at `path` names no build to flash it by."""
    place = _place(solved)
    raise Refused(f"{place}: NXS Pod {solved.node} takes firmware {version} from {Path(path).name}, which carries "
                  f"no build identity, and a schedule flashes an NXS Pod by its build", ["nxs install"], where=place)


def _place(solved: Solved) -> str:
    """The pod's link as a refusal names it, `<connector>/<link>`: the owner's connector above it and
    the NXS Hub's link it rides, the one link of a pod on a host's connector."""
    above = solved.along(solved.through, ABOVE)
    connector = above[-1].port.split(".")[0] if above else solved.node
    return f"{connector}/{_link(above)}"


def _link(above: Sequence[Peer]) -> str:
    """The NXS Hub's link of the blocks `above` the pod, the one link of a pod on a host's connector."""
    links = [peer.port.split(".", 1)[1] for peer in above if peer.port.startswith(f"{GMSL}.")]
    return links[0] if links else ONE_LINK


def _converged(build: Optional[Any], carries: bool) -> Tuple[Step, ...]:
    """The pod brought to its build and its personality: its flash to `build`, then its camera's upload."""
    flash = (Step(FLASH, value=int(build.crc)),) if build is not None else ()
    return flash + ((Step(UPLOAD),) if carries else ())


def _fills(asked, steps: Mapping[str, Tuple[Step, ...]], converged: Tuple[Step, ...]) -> Dict[str, Tuple[Step, ...]]:
    """Each slot asked that the pod takes a step in: its convergence, and in the bring-up its
    convergence before its head's steps, then its head's steps in the other slots."""
    out = {slot: converged + tuple(steps.get(slot, ())) for slot in (slots.CONVERGED, slots.UP) if slot in asked}
    out.update({slot: tuple(taken) for slot, taken in steps.items() if slot not in out})
    return {slot: taken for slot, taken in sorted(out.items()) if taken}


#: The NXS Pod's block, the object its node entry names.
BLOCK = PodBlock()

__all__ = ["ACTION_INPUTS", "BLOCK", "PROGRAMS", "PodBlock", "STRAPS"]
