# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A camera's block: a camera door, a bare head, or no plan, as its
personality and the settled names at its `csi` port say.

The camera reads its link's facts at its own port the root reaches it
through (`nxs.camera.settled`). A `door` there makes it a door, which runs
the personality the door serves. With no door and the root staged, it is a
bare head the camera family's engine runs at its `address`, staged with
its action inputs. A head's steps, programs and inputs are
`nxs.camera.head_steps`'s, at its declared `mode` row, else the mode the
port's law gives its link (`nxs.camera.port.running_mode`). With
`staged` 0 a door keeps its programs and states no image, no fill and no
file, and a bare head plans nothing. A camera that states its image names
it among its files on every root, whether or not the root's owner owns it.
A camera whose store holds an image of its personality that does not read
as its own (`personalities.unread`) refuses where it states its image.
A run's step on the camera prints by its link, the member of the resource
the step serves (`said`), and a set's value the laws refuse prints in the
words of `set`, headed by its root (`refused`). A set's value past a range
row's bounds commits at the bound (`within`). A set of a row the image
processor's auto exposure writes on the link is refused (`owned`). The
reason a door's last commit ended FAULT is the block's record's
(`door_fault`), which its runner keeps."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

from nxs._generated_constants import NxsMap
from nxs.blocks import SECTIONS, Refused, Report, Said, Seen, member, section
from nxs.camera import head_steps, settled
from nxs.camera.facts import mode_label
from nxs.camera.head import head
from nxs.camera.laws import CHROMACITIES, chromacity
from nxs.camera.personalities import Personality, install_hint, unread
from nxs.camera.pod_source import fault_reason, fault_text
from nxs.camera.port import PortView, running_mode
from nxs.compose import Plan
from nxs.description import Description, display
from nxs.image_program import load
from nxs.personality.records import camera_map_info
from nxs.records.context import Value, camera_values
from nxs.records.fields import ACTIONS
from nxs.roots import Solved, planned_in

#: The runners of a camera door and of a bare head.
DOOR_RUNNER, BARE_RUNNER = "door", "camera"
#: The mode row a head is staged at.
MODE_ROW = "mode"
#: The rate row, in mfps.
RATE_ROW = "fps"
#: The rows a camera serves that a freeze takes from the live port: its mode and its rate.
SERVED = (MODE_ROW, RATE_ROW)
#: The part with no colour filter: its formats state no phase.
MONO = CHROMACITIES[1]
#: The camera slice's value of its head's last probe, a `ProbeVerdict` code (`records.context.camera_values`).
PROBE = "probe"
#: The camera slice's value of its door's state, a `MapState` code.
STATE = "state"
#: Where a camera's rows commit, in the guides' words: its camera door, or a bare head.
AT_DOOR, AT_HEAD = "camera door", "head"
#: A bare head's turns by their entry, each a camera action below the rows (`NxsMap.FIRST_ROW_ENTRY`).
TURNS = {code: name for name, code in ACTIONS.items()}
#: The report's fields of a camera in a parked resource's state, and of what its root settled at its ports.
PARKED, SETTLED = "parked", "settled"
#: What parts a refusal's place at a node's row: `nodes.<node>` before it, the row after it.
ROWS_AT = ".parameters."
#: The released words a set takes beside the camera's rows, each the row it commits and the unit its value
#: is read in. The rate row and the mode row are `fps` and `mode` already.
FORMS = {"gain_db": ("gain", "dB")}
#: The rows the image processor's auto exposure writes on every frame, each by its word in the refusal.
LOOPED = {"exposure": "exposure", "gain": "gain"}
#: The row that takes the loop off a link.
AUTO_EXPOSURE = "auto_exposure"
#: The report's field of a door whose last commit ended FAULT: its errno and the reason the host reads it as.
FAULT = "fault"
#: Where a camera door's block record (`WireDoor`'s `BuildCheck`) holds the errno of its last FAULT.
DOOR_ERROR_AT = 5
#: Where a bare head's block record, the camera engine's state (`cam::EngineRecord`), holds the door's
#: state and the errno of its last FAULT.
ENGINE_STATE_AT, ENGINE_ERROR_AT = 68, 72


class CameraBlock:
    """The block of a camera node, over the personality this host holds."""

    def __init__(self, personality: Personality) -> None:
        self._personality = personality

    def describe(self) -> Description:
        """The personality's description."""
        return self._personality.description

    def slice_values(self, description: Description) -> Tuple[Value, ...]:
        """The values the camera's slice packs, as its door's runner packs them: the door's `state` and
        `probe`, then each value `description` names (`records.context.camera_values`)."""
        return camera_values([(value.name, int(value.width)) for value in description.values])

    def options(self, view):
        """The rows a declaration may set on the camera: what its laws narrow
        (`options(view)`), none where its laws bind no such law."""
        narrow = getattr(self._personality.laws, "options", None)
        return dict(narrow(view)) if narrow is not None else {}

    def compose(self, solved: Solved) -> Optional[Plan]:
        """The camera's plan in the root `solved` reads, None where it plans nothing."""
        link = solved.attributes.get(solved.through, {})
        staged = int(solved.facts.get(settled.STAGED, 1)) != 0
        if link.get(settled.DOOR):
            return self._door(solved, link, staged)
        if not staged or settled.ADDRESS not in link:
            return None
        return self._bare(solved, link)

    def report(self, seen: Seen) -> Report:
        """The camera's mode and rate as the root saw them, each it saw; its words in its resource's line
        (`_words`), and inside a parked resource's state the part it is declared as (field `parked`); its
        head's last probe by its verdict's name in lower case (field `probe`), none where no probe judged
        it since the head's boot or upload; each value the root's compose settled at its own ports
        (field `settled`, `{port, name, value}`); and its door's section and its last FAULT
        (`_door_fields`)."""
        probe = int(seen.values.get(PROBE, NxsMap.ProbeVerdict.UNKNOWN))
        named = NxsMap.ProbeVerdict._NAMES.get(probe) if probe != NxsMap.ProbeVerdict.UNKNOWN else None
        state = seen.resource.state if seen.resource is not None else None
        fields: Dict[str, Any] = {PROBE: named.lower()} if named is not None else {}
        if state == "parked":
            fields[PARKED] = f"declared {self._compatible()}"
        if seen.settled:
            fields[SETTLED] = [{"port": port, "name": name, "value": value}
                               for port, values in seen.settled.items() for name, value in values.items()]
        fields.update(self._door_fields(seen))

        return Report(lines=self._words(seen.values) if state in (None, "up") else (),
                      rows={row: int(seen.values[row]) for row in SERVED if row in seen.values}, fields=fields)

    def said(self, step: Said) -> Optional[str]:
        """A step of the camera in the guides' words, by its link, the member of the resource it serves
        (`blocks.member`): a row's commit, `link B: trigger 1 on its camera door at 0x35`, and a bare
        head's turn, `link A: configure (the host runs the sensor image)`. None for a step that serves no
        resource, a door's turn and a camera its port settles no door and no address for, which the bench
        alone reads."""
        where = _where(step.attributes)
        if step.resource is None or where is None:
            return None
        link = member(step.resource)
        at = step.program - NxsMap.FIRST_ROW_ENTRY
        if at >= 0:
            name, unit = self._labels().get(at, (f"row {at}", ""))
            value = f"{step.value} {unit}" if unit else f"{step.value}"
            return f"link {link}: {name} {value} on its {where[0]} at {where[1]:#04x}"
        if where[0] == AT_HEAD and step.program in TURNS:
            return f"link {link}: {TURNS[step.program]} (the host runs the sensor image)"
        return None

    def refused(self, refusal: Refused, root: str) -> Optional[str]:
        """A dry compose's refusal of a set on the camera in the words `set` prints: the root before the
        law's fact, and each alternative given at the refused row as `<row> <value>`, `fps 154`. None for a
        refusal placed at no row of the camera, which the kernel's line says."""
        node, sep, row = refusal.where.partition(ROWS_AT)
        if not sep or not node.startswith("nodes.") or not row:
            return None
        head = f"{refusal.where}: "
        alternatives = [f"{row} {text[len(head):]}" if text.startswith(head) else text
                        for text in refusal.alternatives]

        return "\n".join([f"{root}: {refusal.fact}", *(f"  - {text}" for text in alternatives)])

    def within(self, node: str, row: str, value: int) -> Tuple[int, Optional[str]]:
        """The value a set of the row `row` of the camera `node` commits for `value`, and the bound it was
        held to (`minimum` or `maximum`), None where it commits as asked. A range row holds a value past
        its range at the bound, as the camera clamps it, so a negative never reaches an unsigned row's
        cell, which the camera would read near its maximum. Refused for an enum value off the row's list,
        naming the values it takes."""
        served = self._personality.description.row(row)
        if not served.is_range:
            if value not in served.values:
                where = f"nodes.{node}{ROWS_AT}{row}"
                raise Refused(f"{where}: {row} takes {', '.join(str(v) for v in served.values)}, not {value}",
                              [f"{where}: {v}" for v in served.values], where=where)
            return value, None
        if value < int(served.values[0]):
            return int(served.values[0]), "minimum"
        if value > int(served.values[1]):
            return int(served.values[1]), "maximum"

        return value, None

    def owned(self, node: str, row: str, link: str, loop: Optional[str]) -> Optional[Refused]:
        """The refusal of a set of the row `row` of the camera `node` on the link `link` (`cam0/A`) where the
        image processor's auto exposure writes it, which would print success and be gone at the next
        frame. `loop` is where the loop runs, as the set's caller reads it (`the capture session of nxsd's
        camera node (pid 2210)`), None where no loop runs on the link. Its alternative takes the loop off
        the link. None for a row the loop does not write and a link no loop runs on."""
        if loop is None or row not in LOOPED:
            return None

        return Refused(f"{link}: the image processor's auto exposure sets {LOOPED[row]} on this link, in {loop}",
                       [f"nxs {node} set {AUTO_EXPOSURE}=off"])

    def already(self, link: str, row: str, value: str) -> str:
        """The line of a set of the row `row` at `value` that the link `link` (`cam0/B`) runs already, which
        brings nothing up: `cam0/B: the link runs this mode, so mode is mode6_1920x1080_raw10 already`."""
        return f"{link}: the link runs this {row}, so {row} is {value} already"

    def forms(self) -> Mapping[str, Tuple[str, str]]:
        """The words a set takes beside the camera's rows (`FORMS`): `gain_db`, the gain row in decibels."""
        return FORMS

    def stream(self, mode: str) -> Mapping[str, Any]:
        """What the camera states at a stream place that runs its mode `mode` (`stream`)."""
        return stream(self._personality.description, mode)

    def _door(self, solved: Solved, link: Mapping[str, int], staged: bool) -> Plan:
        """The camera door at the link's `door`: the personality it serves where the root is staged,
        and its fills, before its programs."""
        if staged:
            self._refuse_unread(solved)
        at = head(self._personality, self._mode(solved))
        fills = head_steps.fills(at, link, solved.asked, head_steps.DOOR) if staged else {}
        return Plan(runner=DOOR_RUNNER, address=int(link[settled.DOOR]), image=self._image() if staged else None,
                    programs=tuple(head_steps.programs(at, link, head_steps.DOOR)), fills=dict(fills),
                    files=self._files() if staged else {})

    def _bare(self, solved: Solved, link: Mapping[str, int]) -> Plan:
        """The bare head at the link's `address`, its image opened by its camera map. Refused for
        an image that carries none."""
        self._refuse_unread(solved)
        self._refuse_unopened(solved.node)
        at = head(self._personality, self._mode(solved))
        fills = head_steps.fills(at, link, solved.asked, head_steps.BARE)
        programs = tuple(head_steps.programs(at, link, head_steps.BARE))
        return Plan(runner=BARE_RUNNER, address=int(link[settled.ADDRESS]), image=self._image(),
                    staging=tuple(head_steps.action_inputs(at, link)), programs=programs, fills=dict(fills),
                    files=self._files())

    def _mode(self, solved: Solved) -> str:
        """The mode the camera runs: its declared one, else the one its port's law gives it (`running_mode`)."""
        return running_mode(solved, solved.node, solved.declared, self._personality.description.row(MODE_ROW))

    def _image(self) -> tuple:
        return self._personality.name, int(self._personality.crc)

    def _compatible(self) -> str:
        return str(self._personality.description.identity.compatible)

    def _door_fields(self, seen: Seen) -> Dict[str, Any]:
        """The door's section, `link <L> camera door @0x<door>` for a camera door and `link <L> head
        @0x<address>` for a bare head: its `state` by name, a FAULT's with its errno and reason
        (`_state_text`), and its `mode` by label (field `sections`). A FAULT the block's record keeps the
        errno of states it with its reason (field `fault`, `{error, reason}`). Neither field for a camera
        its port settles no door and no address for, and no section with none of the two values."""
        where = _where(seen.settled)
        if where is None or seen.resource is None:
            return {}
        state, error = _door_state(seen, where[0])
        mode = seen.values.get(MODE_ROW)
        rows = [(STATE, _state_text(state, error)),
                (MODE_ROW, None if mode is None else display(self._personality.description.row(MODE_ROW), int(mode)))]
        door = section(f"link {member(seen.resource.name)} {where[0]} @{int(where[1]):#04x}", rows)
        fields: Dict[str, Any] = {SECTIONS: [door]} if door is not None else {}
        if _faulted(state, error):
            fields[FAULT] = {"error": error, "reason": fault_reason(error)}
        return fields

    def _words(self, values: Mapping[str, int]) -> Tuple[str, ...]:
        """The camera in its resource's line: its part, the mode the root read by its label, and the rate
        it read, `framos,imx900 1920x1080 RAW10 30.0 fps`; its part alone where the root read no mode."""
        if MODE_ROW not in values or self._personality.laws is None:
            return (self._compatible(),)
        mode = display(self._personality.description.row(MODE_ROW), int(values[MODE_ROW]))
        rate = f" {int(values[RATE_ROW]) / 1000:.1f} fps" if RATE_ROW in values else ""

        return (f"{self._compatible()} {mode_label(self._personality.laws.facts(), mode)}{rate}",)

    def _labels(self) -> Dict[int, Tuple[str, str]]:
        """Each row the personality's camera map serves, its name and unit by its index."""
        info = camera_map_info(load(self._personality.image).trailer) or {}
        return {index: (str(row.name), str(row.unit or "")) for index, row in enumerate(info.get("rows") or [])}

    def _files(self) -> Mapping[Any, bytes]:
        """The personality's image by name and CRC-32."""
        return {self._image(): bytes(self._personality.image)}

    def _refuse_unread(self, solved: Solved) -> None:
        """Refuse the image of a personality whose store holds one of its name that does not read as
        the camera's, at the camera's link as the declaration connects it, with the personality's
        install where the fact takes it (`personalities.unread`)."""
        name = self._personality.name
        found = unread(name)
        if found is None:
            return
        place = _place(solved)
        raise Refused(f"{place}: {found.fact}", [install_hint(name)] if found.install else [], where=place)

    def _refuse_unopened(self, node: str) -> None:
        """Refuse a head the host's camera engine cannot open: one whose image carries no camera map."""
        if camera_map_info(load(self._personality.image).trailer) is not None:
            return
        name = self._personality.name
        raise Refused(f"{node}: {name} carries no camera map in its image, and a head with no NXS Pod needs one",
                      [f"a build of {name} compiled from its source", f"nxs personality check {name}"], where=node)


def _where(attributes: Mapping[str, Mapping[str, Any]]) -> Optional[Tuple[str, int]]:
    """Where a camera's rows commit, by what its port settled: its camera door at the door's address,
    else a bare head at its address; None for neither."""
    for link in attributes.values():
        if link.get(settled.DOOR):
            return AT_DOOR, int(link[settled.DOOR])
        if settled.ADDRESS in link:
            return AT_HEAD, int(link[settled.ADDRESS])
    return None


def door_fault(runner: str, record: Optional[bytes]) -> Tuple[Optional[int], int]:
    """The door's state and the errno of its last commit that ended FAULT, 0 after one that ended
    READY, as the block's record `record` keeps them. A bare head's record, the camera engine's state,
    holds both (`ENGINE_STATE_AT`, `ENGINE_ERROR_AT`). A camera door's holds the errno alone
    (`DOOR_ERROR_AT`), its state None. (None, 0) for no record and one too short to hold them."""
    state_at, error_at = (ENGINE_STATE_AT, ENGINE_ERROR_AT) if runner == BARE_RUNNER else (None, DOOR_ERROR_AT)
    if record is None or len(record) <= error_at:
        return None, 0
    return (None if state_at is None else record[state_at]), record[error_at]


def _door_state(seen: Seen, where: str) -> Tuple[Optional[int], int]:
    """The state of the camera's door and the errno of its last FAULT: a bare head's both from its
    block's record where it keeps one, a camera door's state from its slice (`door_fault`)."""
    record = seen.record() if seen.record is not None else None
    kept, error = door_fault(BARE_RUNNER if where == AT_HEAD else DOOR_RUNNER, record)
    return (kept if kept is not None else seen.values.get(STATE)), error


def _faulted(state: Optional[int], error: int) -> bool:
    """Whether the door reads FAULT with the errno its record keeps."""
    return state is not None and int(state) == NxsMap.MapState.FAULT and error != 0


def _state_text(state: Optional[int], error: int) -> Optional[str]:
    """A door's state by name, a FAULT's with its errno and reason in the door's words
    (`pod_source.fault_text`), `FAULT, ERROR 19: no sensor answered at the personality's address`;
    None for no state."""
    if state is None:
        return None
    name = NxsMap.MapState._NAMES.get(int(state), str(state))
    return f"{name}, {fault_text(error)}" if _faulted(state, error) else name


def _place(solved: Solved) -> str:
    """Where a camera's line names it: the link its port's declaration connects it on
    (`PortView`), else its node."""
    view = planned_in(solved)
    links = PortView.of(view).links if view is not None else ()
    link = next((link.name for link in links if link.camera is not None and link.camera.node == solved.node), None)
    return f"link {link}" if link is not None else solved.node


def stream(description: Description, mode: str, part: Optional[str] = None) -> Dict[str, Any]:
    """A camera's stream description at a place that runs its mode `mode` and settles the part
    `part`, the part its facts declare where None, from the description its block gives
    (`settled.STREAM_FACTS` but the control, which is the link's): its compatible, its formats for
    that part and `mode`."""
    return {settled.STREAM_COMPATIBLE: description.identity.compatible,
            settled.STREAM_FORMATS: formats(description.laws, part), settled.STREAM_MODE: mode}


def formats(laws: Any, part: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every mode of the facts `laws` bind, in the facts' order, as `settled.FORMAT_FIELDS` names
    it: the mode's geometry and bits, the Bayer order its capture row names on a part with a colour
    filter (`part`, the part the facts declare where None), the rate ceiling of the camera's laws
    (`fps_ceiling`) and the longest exposure of the mode's booted capture row
    (`CaptureMode.exposure_ceiling_us`). A record leaves out each field the camera states no value
    for. Empty for laws that bind no facts."""
    bound = getattr(laws, "facts", None)
    if bound is None:
        return []
    facts = bound()
    phases, exposures = _phases(facts, part), _exposures(facts)
    ceiling = getattr(laws, "fps_ceiling", None)
    out = []
    for name, mode in facts.modes.items():
        geometry = mode["geometry"]
        key = (int(geometry["width"]), int(geometry["height"]), int(geometry["bit_depth"]))
        rate = round(float(ceiling(name)), 3) if ceiling is not None else None
        record = zip(settled.FORMAT_FIELDS, (name, *key, phases.get(key), rate, exposures.get(key)))
        out.append({field: value for field, value in record if value is not None})
    return out


def _phases(facts: Any, part: Optional[str]) -> Dict[tuple, str]:
    """The Bayer order each capture row of `facts` names, by geometry and depth; none on a part
    with no colour filter (`part`, the part the facts declare where None), whatever its rows name."""
    if chromacity(facts, declared=part) == MONO:
        return {}
    table = (facts.raw("capture") or {}).get("table") or []
    return {(int(row["width"]), int(row["height"]), int(row["bit_depth"])): str(row["pixel_phase"]) for row in table}


def _exposures(facts: Any) -> Dict[tuple, int]:
    """The longest exposure of each capture row the host path books for `facts`, by geometry and
    depth: the number the host's capture table computes (`table.exposure_ceilings`)."""
    # Imported here: the host's capture table imports the camera package, which imports this module.
    from nxs.host.table import exposure_ceilings

    return exposure_ceilings(facts)
