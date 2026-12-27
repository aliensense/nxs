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
processor's auto exposure writes on the link is refused (`owned`), but on
a link whose loop a set of the host's `auto_exposure` row holds off, which
the block sets beside its rows (`beside`, `set_auto_exposure`). The
reason a door's last commit ended FAULT is the block's record's
(`door_fault`), which its runner keeps."""

from __future__ import annotations

import dataclasses
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from nxs import blocks, roots
from nxs._generated_constants import NxsMap
from nxs.blocks import SECTIONS, Beside, Refused, Report, Said, Seen, member, section
from nxs.camera import head_steps, rows, settled
from nxs.camera.facts import mode_label
from nxs.camera.head import bound_facts, head
from nxs.camera.laws import (CHROMACITIES, EXPOSURE_ROW, GAIN_ROW, SYNC_RATE_ROW, SYNC_ROW, chromacity, family_for,
                             free_way, serves_camera_door)
from nxs.camera.personalities import Personality, install_hint, unread
from nxs.camera.pod_source import fault_reason, fault_text
from nxs.camera.port import ROWS_AT, InPlace, PortView, composing, listed, running_mode
from nxs.camera.rows import AUTO_EXPOSURE, LIVE, OFF, ON
from nxs.camera.trailer import apply_gap
from nxs.compose import Plan
from nxs.description import Description, display, parse
from nxs.host import record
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
#: The released words a set takes beside the camera's rows, each the row it commits and the unit its value
#: is read in. The rate row and the mode row are `fps` and `mode` already.
FORMS = {"gain_db": ("gain", "dB")}
#: The rows the image processor's auto exposure writes on every frame, each by its word in the refusal.
LOOPED = {"exposure": "exposure", "gain": "gain"}
#: The rows the loop writes on every frame, each with the key its held value has in the link's capture record,
#: the row's units in one of that value's, and the value's unit.
HELD_ROWS = {"exposure": (record.HELD_EXPOSURE_US, 1, "us"), "gain": (record.HELD_GAIN_DB, 1000, "dB")}
#: The report's field of a door whose last commit ended FAULT: its errno and the reason the host reads it as.
FAULT = "fault"
#: The report's field of the camera's rows in the form a set takes them, which a camera node declares.
ROWS = "rows"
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

    #: The value `configured` reads, which a holder follows.
    configured_by = STATE

    def configured(self, values: Mapping[str, int]) -> bool:
        """Whether a run configured the camera whose slice reads `values`: not at a door in INERT, as an NXS Pod's
        camera door reads after a restart. Its rows then serve 0, and no mode runs there."""
        return values.get(STATE) != NxsMap.MapState.INERT

    def chosen(self, values: Mapping[str, int]) -> Optional[bool]:
        """Whether the mode in the camera's slice `values` is one somebody chose, as after a driver's MODE commit:
        None while the door runs a commit. A camera that restarted runs no mode by choice. Behind an NXS Pod its door
        reads INERT then. An NXS Camera reads READY in its default mode, so that mode counts as none of its. A commit
        that ends in FAULT leaves the mode as it was, and the choice with it."""
        if values.get(STATE) == NxsMap.MapState.BUSY:
            return None
        if not self.configured(values):
            return False

        return not self._is_nxs_camera() or values.get(MODE_ROW) != self._personality.description.row(MODE_ROW).default

    def _is_nxs_camera(self) -> bool:
        """Whether the camera serves its own camera door, with no NXS Pod (`laws.serves_camera_door`)."""
        laws = self._personality.laws

        return laws is not None and serves_camera_door(family_for(laws.facts()))

    def report(self, seen: Seen) -> Report:
        """The camera's mode and rate as the root saw them, each it saw; its words in its resource's line
        (`_words`), and inside a parked resource's state the part it is declared as (field `parked`); its
        head's last probe by its verdict's name in lower case (field `probe`), none where no probe judged
        it since the head's boot or upload; each value the root's compose settled at its own ports
        (field `settled`, `{port, name, value}`); its door's section and its last FAULT
        (`_door_fields`); and where a describe names the camera, so its door's cells read (`Seen.cells`),
        each of its rows in the form a set takes it (field `rows`, `nxs.camera.rows`)."""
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
        if seen.cells is not None:
            fields[ROWS] = rows.rows(self._personality.description, self._served(), seen, self._personality.laws)

        return Report(lines=self._words(seen) if state in (None, "up") else (),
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

    def owned(self, node: str, row: str, link: str, loop: Optional[str], composed: Any) -> Optional[Refused]:
        """The refusal of a set of the row `row` of the camera `node` on the link `link` (`cam0/A`) that would
        print success and be gone at the next frame, judged on the root `composed`, as the running generation
        or the holder's live image composed it. A gain a declared gain locks is refused naming it
        (`_declared_gain`), and an exposure the trigger pulse paces names the pulse (`_paced`), whether or not
        a session holds the link. `loop` is where the image processor's auto exposure runs, as the set's
        caller reads it (`the capture session of nxsd's camera node (pid 2210)`), None where no session holds
        the link. Under it a gain on a synced pair's follower names the pair, and a link whose capture record
        runs the loop names the loop (`_looped`). Each refusal offers only its ways out that compose
        (`port.composing`). None for any other set."""
        first = {"gain": _declared_gain, "exposure": _paced}.get(row)
        if first is not None and (refused := first(composed, node)) is not None:
            return refused
        if loop is None or row not in LOOPED:
            return None

        return _looped(composed, node, row, link, f"{link}: the image processor's auto exposure sets {LOOPED[row]} "
                                                  f"on this link, in {loop}")

    def loops(self, node: str, link: str, composed: Any) -> bool:
        """Whether the image processor's loop runs on the camera `node`'s link `link` (`cam0/A`) of the root
        `composed` while a session holds the link, as a set judges it (`loop_runs`)."""
        return loop_runs(composed, node, link)

    def beside(self) -> Tuple[str, ...]:
        """The words a set takes beside the camera's rows: the host's `auto_exposure` row."""
        return (AUTO_EXPOSURE,)

    def beside_refused(self, node: str, word: str, value: str, composed: Any) -> Optional[Refused]:
        """The refusal of a set of the word `word` beside the camera `node`'s rows at `value` on the root
        `composed`, as the set itself refuses it (`_refused`), which judges a way out that runs that set
        (`port.composing`); None where the set is taken."""
        del word
        link = record.gain_parts(composed).get(node, ("", {}))[0]

        return _refused(node, f"{composed.name}/{link}", value, composed)

    def set_beside(self, asked: Beside) -> str:
        """A set of `auto_exposure` on the camera's link (`set_auto_exposure`): its line."""
        return set_auto_exposure(asked)

    def end_sets(self, generation: Any, live: Callable[[str], Any]) -> None:
        """Hand every link a set holds off back to its loop, as `nxs compose` undoes every set, its record written
        from the root `live` reads its port runs (`hand_back`)."""
        hand_back(generation, live)

    def taken(self, row: str, effect: int, link: str, composed: Any, live: Any) -> Optional[str]:
        """A set of the row `row` that took at `effect` on the link `link` whose capture record holds values: the
        value moved there (`hold_set`), its line; None where it keeps nothing. `live` is the root of the image a
        set brought the port up on (`Holder.live`), None where it runs its generation's."""
        return hold_set(row, effect, link, composed, live)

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
        mode = seen.values.get(MODE_ROW) if self.configured(seen.values) else None
        rows = [(STATE, _state_text(state, error)),
                (MODE_ROW, None if mode is None else display(self._personality.description.row(MODE_ROW), int(mode)))]
        door = section(f"link {member(seen.resource.name)} {where[0]} @{int(where[1]):#04x}", rows)
        fields: Dict[str, Any] = {SECTIONS: [door]} if door is not None else {}
        if _faulted(state, error):
            fields[FAULT] = {"error": error, "reason": fault_reason(error)}
        return fields

    def _words(self, seen: Seen) -> Tuple[str, ...]:
        """The camera in its resource's line: its part, the mode the root read by its label, and the rate
        it read, `framos,imx900 1920x1080 RAW10 30.0 fps`, then the declared mode where it reads another; its
        part alone where the root read no mode, and `not configured` behind it for a door in INERT."""
        values = seen.values
        if not self.configured(values):
            return (f"{self._compatible()} not configured",)
        if MODE_ROW not in values or self._personality.laws is None:
            return (self._compatible(),)
        rate = f" {int(values[RATE_ROW]) / 1000:.1f} fps" if RATE_ROW in values else ""
        mode, declared = int(values[MODE_ROW]), int(seen.declared.get(MODE_ROW, values[MODE_ROW]))
        beside = f", declared {self._mode_word(declared)}" if declared != mode else ""

        return (f"{self._compatible()} {self._mode_word(mode)}{rate}{beside}",)

    def _mode_word(self, code: int) -> str:
        """The mode of the code `code` by its label."""
        return mode_label(self._personality.laws.facts(), display(self._personality.description.row(MODE_ROW), code))

    def _served(self) -> Tuple[str, ...]:
        """The rows the personality's camera map serves, in their index order."""
        info = camera_map_info(load(self._personality.image).trailer) or {}
        return tuple(str(row.name) for row in info.get("rows") or [])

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
        """Refuse a head the host's camera engine cannot open: one whose image carries no camera map. The refusal
        names what the personality declares too little of (`trailer.apply_gap`), as `nxs personality check` does,
        and the missing map alone where no facts say so."""
        compiled = load(self._personality.image)
        if camera_map_info(compiled.trailer) is not None:
            return
        name, facts = self._personality.name, bound_facts(self._personality.laws)
        gap = apply_gap(facts, [param.name for param in compiled.params]) if facts is not None else None
        lacks, needs, cure = gap or ("carries no camera map in its image", "one",
                                     f"a build of {name} compiled from its source")
        raise Refused(f"{node}: {name} {lacks}, and a head with no NXS Pod needs {needs}",
                      [cure, f"nxs personality check {name}"], where=node)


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


def _looped(composed: Any, node: str, row: str, link: str, fact: str) -> Optional[Refused]:
    """The refusal of a set of the row `row` of the camera `node` on a link a session holds: a gain on a synced
    pair's follower names the pair (`_followed`), and a link the loop runs on (`loop_runs`) the loop, as `fact`
    says it. Its way out is the declaration that keeps both values on the link (`_keeps`), the camera's
    `auto_exposure` row where it serves one. None for a link the loop does not run on."""
    if row == "gain" and (refused := _followed(composed, node)) is not None:
        return refused
    if not loop_runs(composed, node, link):
        return None

    return Refused(fact, composing(composed.view, [[f"nxs {node} set {AUTO_EXPOSURE}=off", *_keeps(composed, row)]]))


def loop_runs(composed: Any, node: str, link: str) -> bool:
    """Whether the image processor's loop sets the exposure and the gain of the camera `node` on its link `link`
    (`<port>/<link>`) of the root `composed` while a session holds the link: the host's frame library runs one
    and the link's capture record leaves it running (`_no_loop`), and no set of `auto_exposure=off` holds it
    off (`held`)."""
    return _no_loop(composed, node) is None and held(link) is None


def set_auto_exposure(asked: Beside) -> str:
    """`nxs <port>/<link> set auto_exposure=off|on` on the camera link `asked` names: its line. `off` holds the
    loop off the link in the port's file of holds and writes the link's capture record again with `ae_lock=1`
    (`_hold`). Where the host's locked session holds its record's values (`holds_record`), the record also holds
    the exposure and the gain the camera door reads now (`_in_effect`). `on` hands both back to the loop. On a
    link no loop can run on (`_no_loop`) `off` holds already. Refused as `_refused` refuses it."""
    port, _sep, link = asked.where.partition("/")
    refused = _refused(asked.node, asked.where, asked.value, asked.composed)
    if refused is not None:
        raise refused
    if (found := _no_loop(asked.composed, asked.node)) is not None:
        return f"{asked.where}: {found[0]}, so {AUTO_EXPOSURE} is {OFF} already"
    host = blocks.claiming()
    if _word(asked.value) == ON:
        _hold(host, asked, port, link, None)
        return f"{asked.where}: {AUTO_EXPOSURE} {ON}: the image processor's loop sets exposure and gain on this link"
    kept = _in_effect(asked) if host.holds_record() else {}
    _hold(host, asked, port, link, kept)
    at = f", held at {kept[record.HELD_EXPOSURE_US]:g} us and {kept[record.HELD_GAIN_DB]:g} dB" if kept else ""

    return f"{asked.where}: {AUTO_EXPOSURE} {OFF}: the image processor's loop leaves exposure and gain on this link{at}"


def held(where: str) -> Optional[Dict[str, float]]:
    """What the capture record of the link `where` names (`<port>/<link>`) holds while a set holds its loop
    off (`record.holding`), None while the loop runs free."""
    port, _sep, link = where.partition("/")

    return record.holding(port, link)


def hold_set(row: str, effect: int, where: str, composed: Any, live: Any) -> Optional[str]:
    """A set of `exposure` or `gain` that took at `effect` on the link `where` names, whose capture record holds
    values: a set's hold (`held`), or in free run the NXS Hub's declared gain and exposure (`_declared_hold`). The
    value moved there alone (`record.move`), so a set of the other value meanwhile keeps its move, and the record
    written again, so the host's locked session holds the set's value at its next frame, the record of the image
    the port runs (`HostBlock.write_again`, `live`). The next compose hands the link back (`hand_back`). Its
    line; None for another row and a record that holds none."""
    if row not in HELD_ROWS:
        return None
    key, scale, unit = HELD_ROWS[row]
    port, _sep, link = where.partition("/")
    value = max(0.0, effect / scale)
    if record.move(port, link, key, value, _declared_hold(live if live is not None else composed, link)) is None:
        return None
    blocks.claiming().write_again(composed, link, live)

    return f"{where}: {row} {value:g} {unit} held in the link's capture record, whose locked session keeps it"


def _declared_hold(composed: Any, link: str) -> Optional[Dict[str, float]]:
    """What the declared gain and exposure hold the link `link` of the root `composed` at in free run, as its
    capture record states them (`record.gain_parts`), None where they hold it at nothing."""
    return next((dict(part["held"]) for named, part in record.gain_parts(composed).values()
                 if named == link and "held" in part), None)


def hand_back(generation: Any, live: Callable[[str], Any]) -> None:
    """Every link a set holds off handed back to its loop, and its capture record written again from the root
    `generation` holds of its port, where the generation holds one and a record stands: from the root the port
    runs where `live` reads one (`Holder.live`), as a compose that stops for a reboot leaves the ports running."""
    host = blocks.claiming()
    for port in record.held_ports():
        links = list(record.holds(port))
        for link in links:
            record.hold(port, link, None)
        if host is None or port not in generation.roots():
            continue
        for link in links:
            host.write_again(generation.root(port), link, live(port))


def _hold(host: Any, asked: Beside, port: str, link: str, values: Optional[Dict[str, float]]) -> None:
    """Hold the link's loop off at `values`, or hand it back for None, then write its capture record again: the
    record of the image the port runs, a set's own where one brought the port up (`write_again`, `Beside.live`)."""
    record.hold(port, link, values)
    host.write_again(asked.composed, link, asked.live)


def _refused(node: str, where: str, value: str, composed: Any) -> Optional[Refused]:
    """The refusal of `auto_exposure` at `value` on the camera `node`'s link `where` (`<port>/<link>`) of the root
    `composed`: any value on a synced pair's follower, whose gain is its leader's (`record.gain_parts`), before
    the value is read; a value but `off` and `on`; and `on` on a link no loop can run on (`_no_loop`), with the
    declared gain to drop where one locks the link. None for a set that takes."""
    port, _sep, link = where.partition("/")
    parts = record.gain_parts(composed)
    if parts.get(node, ("", {}))[1].get("lock") == record.FOLLOWER:
        leader = next((name for name, part in parts.values() if part.get("lock") == record.LEADER), None)
        return Refused(f"{where}: link {link} takes its gain from link {leader}, so the pair's {AUTO_EXPOSURE} is "
                       f"link {leader}'s", [f"nxs {port}/{leader} set {AUTO_EXPOSURE}={OFF}"])
    word = _word(value)
    if word not in (OFF, ON):
        return Refused(f"{where}: {AUTO_EXPOSURE} takes {OFF} or {ON}, not {value}",
                       composing(composed.view, [f"nxs {node} set {AUTO_EXPOSURE}={OFF}"]))
    found = _no_loop(composed, node)
    if word == OFF or found is None:
        return None

    return Refused(f"{where}: {found[0]}, so {AUTO_EXPOSURE} stays {OFF}", found[1])


def _no_loop(composed: Any, node: str) -> Optional[Tuple[str, List[str]]]:
    """Why no image processor loop runs on the camera `node`'s link of the root `composed`, with the way that
    lets one run, None where one runs while a session holds the link: the host's frame library runs none
    (`HostBlock.runs_loop`), a declared gain locks or holds the link (`record.declared_gain`), whose way drops
    it, or its capture record runs none (`record.looped`)."""
    host = blocks.claiming()
    if host is not None and not host.runs_loop():
        return "no image processor loop runs on this host", []
    if node in record.looped(composed):
        return None
    declared = record.declared_gain(composed)
    if declared is None or node not in declared[1]:
        return "the link's capture record runs no image processor loop", []
    whose = "the camera's" if declared[0] == node else "the NXS Hub's"

    return (f"{whose} declared gain locks the image processor's loop on this link",
            [f"drop nodes.{declared[0]}.parameters.{GAIN_ROW}, then nxs compose"])


def _word(value: str) -> str:
    """A value of `auto_exposure` as a set reads it: trimmed, in lower case."""
    return str(value).strip().lower()


def _in_effect(asked: Beside) -> Dict[str, float]:
    """The exposure in us and the gain in dB the link's camera door reads now, which the loop wrote last: what
    its record holds the link at. Refused where the door does not read them."""
    words = asked.cells(tuple(HELD_ROWS), LIVE)
    if words is None or any(row not in words for row in HELD_ROWS):
        raise Refused(f"{asked.where}: {AUTO_EXPOSURE}={OFF} holds the exposure and gain in effect, and the link's "
                      f"camera door does not read them", [f"nxs describe {asked.where}"])

    return {key: max(0.0, int(words[row]) / scale) for row, (key, scale, _unit) in HELD_ROWS.items()}


def _declared_gain(composed: Any, node: str) -> Optional[Refused]:
    """The refusal of a set of the camera `node`'s gain where a declared gain locks or holds its link on the
    root `composed` (`record.declared_gain`): `cam0: the NXS Hub's declared gain locks links A and B at 20.0
    dB`, and on a lone head, whose camera declares it, `cam0: the camera's declared gain locks the link at
    20.0 dB`, with the declaration's key under it. None where no declared gain locks the link."""
    locked = record.declared_gain(composed)
    if locked is None:
        return None
    declaring, links, db = locked
    named = ("links " if len(links) > 1 else "link ") + " and ".join(links.values())
    held = "the camera's declared gain locks the link" if declaring == node else \
        f"the NXS Hub's declared gain locks {named}"
    shown = f"{db:.1f}" if round(db, 1) == db else f"{db:g}"

    return Refused(f"{composed.name}: {held} at {shown} dB",
                   composing(composed.view, [InPlace(f"nodes.{declaring}.parameters.{GAIN_ROW}, then nxs compose")]))


def _paced(composed: Any, node: str) -> Optional[Refused]:
    """The refusal of a set of the exposure of the camera `node` where the frame sync of the root `composed`
    paces its head, so the next frame undoes it. The NXS Hub's own pulse sets the exposure at its rate, and
    the ways out run the port free (`_free`) or the pulse faster (`_faster`). Under `external` the trigger
    driver's pulse sets it, and no rate of the NXS Hub's is a way out (`_driven`). None for a link the pulse
    does not pace."""
    facts = record.link_facts(composed, node)
    if not composed.facts.get(settled.SYNC_UP) or not facts.get(settled.PULSED):
        return None
    port = PortView.of(composed.view)
    source = getattr(port.laws(), "pulse_source", lambda _port: None)(port)
    if source is not None:
        return _driven(composed, port, *source)
    rate = int(facts[settled.RATE_MFPS])

    return Refused(f"{composed.name}: under frame sync the exposure is the trigger pulse's low time at "
                   f"{rate / 1000:g} fps; a shorter exposure needs a higher rate or less light",
                   composing(composed.view, [_free(port.nxs_hub), *_faster(composed, port.nxs_hub, rate)]))


def _driven(composed: Any, port: PortView, source: str, width: Optional[str]) -> Refused:
    """The refusal of a set of an exposure the trigger driver `source` (`nodes.trigger`) paces under `external`:
    its width's where the driver states one, `width` (`_widthed`), else a line naming the driver, whose one way
    out runs the port free (`_free`). The NXS Hub's own rate sets none of the exposure, so it is no way out."""
    if width is not None:
        return _widthed(composed, port, width)

    return Refused(f"{composed.name}: under external the pulse of {source} paces the exposure, and {source} "
                   f"states no width", composing(composed.view, [_free(port.nxs_hub)]))


def _widthed(composed: Any, port: PortView, width: str) -> Refused:
    """The refusal of a set of an exposure the trigger driver's pulse sets under `external`, naming the
    driver's row that declares its width, `width`, and its value. A rate sets none of it, so its ways out
    run the port free (`_free`) or declare the width, which owns the exposure and so takes the set's place."""
    node, _sep, row = width[len("nodes."):].partition(ROWS_AT)
    us = composed.view.node(node).values.get(row)

    return Refused(f"{composed.name}: under external the exposure is the trigger pulse's width, {width} at {us} us",
                   composing(composed.view, [_free(port.nxs_hub), InPlace(f"{width}, then nxs compose")]))


def _free(nxs_hub: Any) -> List[str]:
    """The way out to free run on the NXS Hub `nxs_hub`: its set, else its declaration (`laws.free_way`)."""
    return [f"nxs {nxs_hub.node} set {SYNC_ROW}=free", f"{free_way(nxs_hub)}, then nxs compose"]


def _faster(composed: Any, nxs_hub: Any, rate: int) -> List[str]:
    """`nxs <nxs-hub> set sync_fps=<fps>` at the fastest rate the laws of the root `composed` take for the
    frame sync of the NXS Hub `nxs_hub`: its row's top where that composes, else the fastest their refusal of it names
    (`port.listed`). None where that rate is not past `rate`, the rate the pulse runs, in mfps."""
    row = nxs_hub.description.row(SYNC_RATE_ROW)
    view, top = composed.view, int(row.values[1])
    laid = {name: dict(values) for name, values in view.composition.values.items()}
    laid.setdefault(nxs_hub.node, {})[SYNC_RATE_ROW] = top
    head = f"nodes.{nxs_hub.node}{ROWS_AT}{SYNC_RATE_ROW}: "
    try:
        with listed():
            roots.compose(view.graph, view.root, dataclasses.replace(view.composition, values=laid))
        fastest = top
    except Refused as refused:
        fastest = max((parse(row, line[len(head):]) for line in refused.alternatives if line.startswith(head)),
                      default=0)

    return [f"nxs {nxs_hub.node} set {SYNC_RATE_ROW}={display(row, fastest)}"] if fastest > rate else []


def _followed(composed: Any, node: str) -> Optional[Refused]:
    """The refusal of a set of the gain of the camera `node` on a synced pair's follower of the root
    `composed`, whose head nxsd sets to the leader's gain every frame (`record.gain_parts`). Its alternatives
    are the NXS Hub's declared gain, which owns the gain and so takes the set's place, and the leader's own gain
    (`_leaders_gain`). None for another link."""
    parts = record.gain_parts(composed)
    leader = next((camera for camera, (_link, part) in parts.items() if part.get("lock") == record.LEADER), None)
    if leader is None or parts[node][1].get("lock") != record.FOLLOWER:
        return None
    nxs_hub = PortView.of(composed.view).nxs_hub.node

    return Refused(f"{composed.name}: link {parts[leader][0]}'s capture session decides the pair's gain and nxsd "
                   f"copies it to link {parts[node][0]}",
                   composing(composed.view, [InPlace(f"nodes.{nxs_hub}.parameters.{GAIN_ROW}, then nxs compose"),
                                             _leaders_gain(composed, leader, parts[leader][0])]))


def _leaders_gain(composed: Any, leader: str, link: str) -> str:
    """The way to the pair's gain by the leader `leader` on its link `link` of the root `composed`: its loop off,
    then a set of its gain, while the loop runs there (`loop_runs`); else the set of its gain alone at the value
    the refused set asks (`blocks.set_asked`), in the row's own unit as a set reads a bare number."""
    asked = blocks.set_asked()
    if loop_runs(composed, leader, f"{composed.name}/{link}") or asked is None or GAIN_ROW not in asked.values:
        return f"nxs {leader} set {AUTO_EXPOSURE}={OFF}, then a set of its gain"

    return f"nxs {leader} set {GAIN_ROW}={asked.values[GAIN_ROW]}"


def _keeps(composed: Any, row: str) -> List[str]:
    """The declarations that keep a link's exposure and gain on the root `composed` with no loop: the gain of
    the node that declares it (`solve.declaring`), alone where it locks the link, else beside its exposure.
    Under a set of the gain (`row`) the declared gain owns what the set asks, so each takes the set's place."""
    from nxs.camera.solve import declaring

    at, kind = f"nodes.{declaring(PortView.of(composed.view)).node}.parameters", InPlace if row == GAIN_ROW else str

    return [kind(f"{at}.{GAIN_ROW}, then nxs compose"),
            kind(f"{at}.{GAIN_ROW} and {at}.{EXPOSURE_ROW}, then nxs compose")]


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
