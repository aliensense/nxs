# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs <node> set k=v ...` as an action over a session's holder. Where
the node's block states a `set` program in its root's image, each value is
read as the row's own value, or in the unit written after it (`_in_unit`),
held where the block holds it (`within`, a range row's bound), judged by a
dry compose of the root with the held values in place, whose refusal is
said in the block's words (`refused`) or the kernel's line (`_judged`),
refused where a loop on the node's link writes the row (`owned`, the loop
read from the claim of the row that holds the link's session), then set through the holder row by row, each said with the value in
effect in the block's words of that row's commit (`said`) beside the value
asked (`_set`). A row from which the node's block derives staged values
(`imaged`, the NXS Hub's frame sync) is set by a new image: under nxsd the
root composed again with the value is brought up on that image, which
holds until the next compose (`_set_imaged`). A row the generation's
variants move (a camera's `mode`) brings the root up on the image the
generation holds of the value (`_set_followed`). A node whose
block states none takes the tool's own set where it reaches an NXS Pod:
the pod's personality parameters and its device's over its client. No
value is written to the declaration: a value kept is the declaration's,
edited, then `nxs compose`."""

from __future__ import annotations

import argparse
import dataclasses
import math
import re
import zlib
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from nxs import blocks, consumers, generations, holder, roots, store, term
from nxs._generated_constants import NxsMap
from nxs.actions import programs
from nxs.actions.address import Address, NoAddress, boxed, resolve, spoken
from nxs.actions.roots import DONE, FAILED, REBOOT, REFUSED, elsewhere
from nxs.actions.session import Session
from nxs.description import DescriptionError, parse, present
from nxs.finding import Finding
from nxs.image_program import load
from nxs.records import graph as rg
from nxs.roots import resources
from nxs.suite import schema

#: The SI prefixes a set's unit may carry where its row's own unit carries another, by their power of ten.
PREFIXES = {"n": -9, "u": -6, "m": -3, "": 0, "k": 3}
#: A set's value: a number, then the unit it is written in, none for the row's own.
NUMBER = re.compile(r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(\S*)")
#: The unit a node's rate row reads in, and how many lower rates a lacking check tries for the set to name.
RATE_UNIT, TRIES = "fps", 8


def set_values(session: Session, args: argparse.Namespace) -> int:
    """`nxs <node> set k=v ...`: each of `args.values` set on the node
    `args.node` (None for the NXS Pod the tool's flags address), in order,
    the first that fails ending the run."""
    token = args.node
    given = pairs(list(args.values or []), token or "", session.say)
    if given is None:
        return REFUSED
    rig, found = _set_by(token, [key for key, _value in given])
    if found is None:
        return _unsettable(session, token, given, args, rig)
    asked = _in_unit(rig, found.node, given, session.say)
    if asked is None:
        return REFUSED

    return _set_found(session, rig, found, asked)


def _unsettable(session: Session, token: Optional[str], given: Sequence[Tuple[str, str]], args: argparse.Namespace,
                rig: Optional[schema.Rig]) -> int:
    """A set of a token no node with a `set` answers: refused where it names a subsystem line, else the tool's
    own set (`_today`)."""
    if (fact := boxed(token, rig.graph if rig is not None else None)) is not None:
        session.say(f"{token}: {fact}")
        return REFUSED

    return _today(token, given, args)


def _set_found(session: Session, rig: schema.Rig, found: Address, asked: Mapping[str, int]) -> int:
    """The values `asked` of the node `found` names, set by the way its rows take them: a followed row by
    the image the generation holds of it, an imaged row by a new image, else through its `set` program."""
    generation = generations.current()
    followed = [row for node, row in generation.root(found.root).follows if node == found.node]
    if any(key in followed for key in asked):
        return _set_followed(session, rig, generation, found, asked, followed)
    imaged = getattr(blocks.find(rig.graph.nodes[found.node].type), "imaged", tuple)()
    if any(key in imaged for key in asked) or not _states_set(generation, found):
        return _set_imaged(session, rig, found, asked, imaged)

    return _commit(session, rig, found, asked)


def alone(args: argparse.Namespace) -> bool:
    """Whether `nxs <node> set` runs no root's `set` program and no new image: the node's block states neither."""
    keys = [str(text).partition("=")[0].strip() for text in args.values or ()]

    return _set_by(args.node, keys)[1] is None


def _set_by(token: Optional[str], keys: Sequence[str]) -> Tuple[Optional[schema.Rig], Optional[Address]]:
    """The current generation's declaration and the node `token` names, where that node's block states a `set`
    program in its root's image or sets rows by a new image (`imaged`), a root's name taken as its node that
    sets every row of `keys` so (`_imaging`); the node None where it states neither, or no node answers."""
    generation = generations.current() if token is not None else None
    rig = schema.load(str(generation.declaration_file())) if generation is not None else None

    return rig, _settable(token, generation, rig, keys)


def _settable(token: Optional[str], generation: Optional[generations.Generation], rig: Optional[schema.Rig],
              keys: Sequence[str]) -> Optional[Address]:
    """The node `token` names in `rig` where its block states a `set` program or sets rows by a new image, None
    where it states neither or no node answers."""
    found = _addressed(token, generation, rig, keys)
    if found is None or found.node is None or found.root is None:
        return None
    if not _states_set(generation, found) and not hasattr(blocks.find(rig.graph.nodes[found.node].type), "imaged"):
        return None

    return found


def _addressed(token: Optional[str], generation: Optional[generations.Generation], rig: Optional[schema.Rig],
               keys: Sequence[str]) -> Optional[Address]:
    """What `token` names in `rig`, a root's name taken as its node that sets every row of `keys` by a new image
    (`_imaging`); None where nothing answers."""
    try:
        found = resolve(token, generation, rig.graph) if rig is not None else None
    except NoAddress:
        return None
    if found is not None and found.node is None and found.root is not None:
        return _imaging(rig, generation, found, keys)

    return found


def _imaging(rig: schema.Rig, generation: generations.Generation, found: Address,
             keys: Sequence[str]) -> Optional[Address]:
    """The node of the root `found` names whose block sets every row of `keys` by a new image (`imaged`), as
    its address; None for none. A root's name sets the frame sync of the NXS Hub on its port so."""
    for node in (name for name in generation.root(found.root).tree if name in rig.graph.nodes):
        imaged = getattr(blocks.find(rig.graph.nodes[node].type), "imaged", tuple)()
        if keys and all(key in imaged for key in keys):
            return dataclasses.replace(found, node=node)

    return None


def pairs(texts: Sequence[str], node: str, say=None) -> Optional[List[Tuple[str, str]]]:
    """Each `k=v` as `(k, v)` in order. A text that names no key or no
    value is said through `say` and answers None, or SystemExit with no `say`."""
    out = []
    for text in texts:
        key, sep, value = str(text).partition("=")
        if not sep or not key.strip() or not value.strip():
            line = f"nxs {node + ' ' if node else ''}set: {text!r} names no value; a set is <key>=<value>"
            if say is None:
                raise SystemExit(line)
            say(line)
            return None
        out.append((key.strip(), value.strip()))
    return out


def _states_set(generation: generations.Generation, found: Address) -> bool:
    """Whether the block of the node `found` names states a `set` program in its root's image."""
    records = rg.read_records({int(t): bytes(p) for t, p in load(generation.root(found.root).image).trailer})
    index = next((block.block for block in records.blocks if block.name == found.node), None)

    return any(row.block == index and row.name == "set" for row in records.programs)


def _in_unit(rig: schema.Rig, node: str, given: Sequence[Tuple[str, str]], say) -> Optional[Dict[str, int]]:
    """Each value of `given` as its row's own value (`_value`), by its row's name; a word the node's block
    takes beside its rows (`forms`, `gain_db`) is read as its row in its unit (`_formed`). None, its refusal
    said, for a row the node lacks, a read-only row or a value the row does not take."""
    rows = {row.name: row for row in rig.graph.nodes[node].description.rows}
    forms = getattr(blocks.find(rig.graph.nodes[node].type), "forms", dict)()
    out: Dict[str, int] = {}
    for key, text in (_formed(word, text, forms) for word, text in given):
        row = rows.get(key)
        if row is None:
            say(f"{node}: no row {key} (its rows: {', '.join(rows)})")
            return None
        if row.is_read_only:
            say(f"{node}: {key} is read only")
            return None
        try:
            out[key] = _value(row, text)
        except DescriptionError as refused:
            say(f"{node}: {refused}")
            return None

    return out


def _formed(key: str, text: str, forms: Mapping[str, Tuple[str, str]]) -> Tuple[str, str]:
    """`(key, text)` as its row reads it: a word of `forms` as the row it names, its bare number written in
    the word's unit (`gain_db=6` as `gain=6dB`); any other key as given."""
    if key not in forms:
        return key, text
    row, unit = forms[key]
    found = NUMBER.fullmatch(text.strip())

    return row, f"{text}{unit}" if found is not None and not found[2] else text


def _value(row: Any, text: str) -> int:
    """The row's own value `text` names: one of the row's names, else a number in the unit written after it,
    the row's own where it names none (`set gain=6000` is 6000 mdB, `gain=6dB` the same). A row named by
    the unit it reads in (`fps`, `sync_fps`) reads a bare number in that unit. DescriptionError for a text that names
    no value, a unit the row does not read in and a number finer than the row's own unit."""
    found = NUMBER.fullmatch(text.strip())
    power = _power(row, found[2]) if found is not None else None
    if found is None or power is None:
        return parse(row, text)

    return parse(dataclasses.replace(row, present=None), format(Decimal(found[1]).scaleb(power), "f"))


def _power(row: Any, unit: str) -> Optional[int]:
    """The power of ten that takes a number in `unit` to the row's own unit: its presentation's for the unit
    it reads in, a prefix's for the row's own unit under another SI prefix (`4ms` on a row in `us`). For
    no unit, 0, but the presentation's for a row named by the unit it reads in, as the last word of its
    name (`fps`, `sync_fps`). None for a unit the row does not read in."""
    shown = present(row)
    if not unit:
        return -shown.exponent if row.name.rpartition("_")[2] == shown.unit else 0
    if unit == shown.unit:
        return -shown.exponent

    return next((PREFIXES[given] - PREFIXES[own] for own in PREFIXES for given in PREFIXES
                 if row.unit.startswith(own) and unit.startswith(given) and row.unit[len(own):]
                 and unit[len(given):] == row.unit[len(own):]), None)


def _commit(session: Session, rig: schema.Rig, found: Address, asked: Mapping[str, int]) -> int:
    """Each value of `asked` held where its block holds it (`within`), judged by a dry compose of the root
    with the held values, then set through the holder row by row (`_set`). REFUSED with its refusal said
    where the block or the dry compose refuses a value."""
    block = blocks.find(rig.graph.nodes[found.node].type)
    within = getattr(block, "within", None)
    try:
        held = {key: within(found.node, key, value) if within is not None else (value, None)
                for key, value in asked.items()}
    except blocks.Refused as refused:
        return _refusal(session, block, found, refused)
    composed = _judged(session, rig, found, {key: value for key, (value, _bound) in held.items()})
    if composed is None:
        return REFUSED
    if (owned := _owned(block, composed, found.node, tuple(asked))) is not None:
        return _refusal(session, block, found, owned)
    units = _units(rig, found.node, asked)

    return _set(session, block, composed, found, {key: (value, *held[key], units[key]) for key, value in asked.items()})


def _set_imaged(session: Session, rig: schema.Rig, found: Address, asked: Mapping[str, int],
                imaged: Sequence[str]) -> int:
    """Each value of `asked`, rows the node's block sets by a new image of its root (`imaged`): the root
    composed again with them, as the dry compose judges them with the root facts its owner reads here,
    handed to the holder and brought up on that image, then judged (`_brought`). REFUSED for a row the
    block sets no other way, and with no nxsd, which alone keeps the image until the next compose."""
    other = [key for key in asked if key not in imaged]
    if other:
        session.say(Finding(found.node, f"a run sets {' and '.join(imaged)} by a new image; {', '.join(other)} "
                                         f"is a row of the declaration",
                            [f"nodes.{found.node}.parameters.{other[0]}, then nxs compose"]))
        return REFUSED
    if not session.resident:
        session.say(_unkept(found, asked))
        return REFUSED
    composed = _judged(session, rig, found, asked, _facts(rig, found.root))
    if composed is None:
        return REFUSED
    if (refused := elsewhere(found.root, session.holder.read().get(found.root))) is not None:
        session.say(refused)
        return REFUSED
    before = session.holder.image(found.root, composed)
    if _brought(session, rig, found, asked, composed, session.holder.up(found.root)):
        return DONE
    session.holder.image(found.root, before)
    session.holder.up(found.root)

    return FAILED


def _set_followed(session: Session, rig: schema.Rig, generation: generations.Generation, found: Address,
                  asked: Mapping[str, int], followed: Sequence[str]) -> int:
    """Each value of `asked`, rows the generation's variants move (`followed`, a camera's `mode`): the root
    handed the generation's image of its values with `asked` in place (`_followed_image`) and brought up on
    it, then judged (`_brought`), so no SET request reaches a node that refuses the row while it streams.
    REFUSED for a row beside them that is not followed, and for values the generation holds no image of.
    The image the root runs already brings nothing up (`_already`)."""
    other = [key for key in asked if key not in followed]
    if other:
        session.say(Finding(found.node, f"{', '.join(key for key in asked if key in followed)} runs by the "
                                         f"image its generation holds of the value; set {', '.join(other)} "
                                         f"on its own"))
        return REFUSED
    read = session.holder.read().get(found.root)
    if (refused := elsewhere(found.root, read)) is not None:
        session.say(refused)
        return REFUSED
    composed, (image, lacks) = generation.root(found.root), _followed_image(rig, generation, found, asked, read)
    if image is None:
        session.say(lacks)
        return REFUSED
    if read is not None and read.snapshot.parsed_crc == read.snapshot.wanted_crc == zlib.crc32(image) & 0xFFFFFFFF:
        return _already(session, rig, composed, found, asked)
    wanted = dataclasses.replace(composed, image=image)
    before = session.holder.image(found.root, wanted)
    if _brought(session, rig, found, asked, wanted, session.holder.up(found.root)):
        return DONE
    session.holder.image(found.root, before)
    session.holder.up(found.root)

    return FAILED


def _followed_image(rig: schema.Rig, generation: generations.Generation, found: Address, asked: Mapping[str, int],
                    read: Any) -> Tuple[Optional[bytes], Optional[Finding]]:
    """The image of the root `found` names that `generation` holds for its Context's values as the holder
    `read` them, with `asked` in place on its node: the root's own where no followed value leaves the
    one its own image runs (`holder.moved_values`). None with the finding that names what the generation lacks and
    `nxs compose`."""
    composed = generation.root(found.root)
    values = {node: dict(rows) for node, rows in (read.values if read is not None else {}).items()}
    values.setdefault(found.node, {}).update(asked)
    moved = holder.moved_values(rig, composed, values)
    if not moved:
        return composed.image, None
    try:
        image = generation.image_at(found.root, moved)
    except LookupError as refused:
        return None, Finding(found.root, str(refused), ["nxs compose"])
    lacks = None if image is not None else f"generation {generation.id} {generation.lacks(found.root, moved)}"

    return image, None if lacks is None else Finding(found.root, lacks, ["nxs compose"])


def _already(session: Session, rig: schema.Rig, composed: roots.Composed, found: Address,
             asked: Mapping[str, int]) -> int:
    """DONE, one line for each row of `asked` that the image the root `composed` runs holds at its value
    already: in the words of the node's block where it states them (`already`, handed the node's link as
    `<root>/<member>`), else naming the node and the root."""
    units = _units(rig, found.node, asked)
    words = getattr(blocks.find(rig.graph.nodes[found.node].type), "already", None)
    resource = _riding(composed, found.node)
    link = f"{composed.name}/{spoken(composed, resource)}" if resource is not None else composed.name
    for key, value in asked.items():
        value_word = f"{_word(rig, found.node, key, value)}{units[key]}"
        said = words(link, key, value_word) if words is not None else None
        session.say(said if said is not None else
                    f"{found.node}: the root runs this {key}, so {key} is {value_word} already")

    return DONE


def _brought(session: Session, rig: schema.Rig, found: Address, asked: Mapping[str, int], composed: roots.Composed,
             end: Any) -> bool:
    """Whether the bring-up on the image of `composed`, which ended as `end`, holds the set: the delivery
    check holds each camera link of the root to the rate it runs there (`delivery.counted`) and its words
    are said, the rows' own lines where the root has no such link. A check whose links delivered frames
    and lack the rate says what each delivered and the set to run instead (`_instead`), and a bring-up
    that does not end 0 its report."""
    from nxs.camera import delivery

    held = delivery.counted(found.root, rates) if (rates := delivery.rates_of(composed)) else {}
    lacking = [link for link, (_rate, _fps, ok) in held.items() if not ok]
    if lacking and any(fps for _rate, fps, _ok in held.values()):
        session.say(delivery.said(found.root, held, _instead(rig, found, asked, held)))
        return False
    if end.rc != 0 or lacking:
        session.say(f"{found.node}: {', '.join(asked)} not set: {end.report}")
        return False
    block, units = blocks.find(rig.graph.nodes[found.node].type), _units(rig, found.node, asked)
    for line in [delivery.said(found.root, held)] if held else [
            _said(block, composed, found.node, key, value, units[key]) for key, value in asked.items()]:
        session.say(line)

    return True


def _instead(rig: schema.Rig, found: Address, asked: Mapping[str, int],
             held: Mapping[str, Tuple[int, Optional[float], bool]]) -> Optional[str]:
    """The set to run in place of `asked` where a link did not deliver the rate: the node's row in
    `RATE_UNIT` at the highest whole rate under the one asked, at or under the lowest delivered, that a dry
    compose of the root takes, trying `TRIES` rates at the most, the other rows asked as they were. None
    for a node with no such row, and where no rate tried is taken."""
    node = rig.graph.nodes[found.node]
    row = next((r for r in node.description.rows if present(r).unit == RATE_UNIT), None)
    delivered = [fps for _rate, fps, _ok in held.values() if fps]
    if row is None or not delivered:
        return None
    scale, facts = 10 ** -present(row).exponent, _facts(rig, found.root)
    running = asked.get(row.name, node.values.get(row.name, row.default))
    top = min(math.floor(min(delivered)), math.ceil(running / scale) - 1)
    root = next(r for r in roots.roots(rig.graph) if r.name == found.root)
    for rate in range(top, max(top - TRIES, 0), -1):
        try:
            roots.compose(rig.graph, root, roots.Composition(values={found.node: {**asked, row.name: rate * scale}},
                                                             facts=facts))
        except blocks.Refused:
            continue
        words = [f"{key}={_word(rig, found.node, key, value)}" for key, value in asked.items() if key != row.name]
        return f"nxs {found.node} set {' '.join([*words, f'{row.name}={rate}'])}"

    return None


def _word(rig: schema.Rig, node: str, key: str, value: int) -> str:
    """The value `value` of the row `key` of `node` as a set takes it back: its label, else the number."""
    labels = present(rig.graph.nodes[node].description.row(key)).labels

    return labels[value] if labels is not None and 0 <= value < len(labels) else str(value)


def _unkept(found: Address, asked: Mapping[str, int]) -> str:
    """The one line of a set by a new image with no nxsd: the rows, the declaration that keeps a value and
    `nxs compose`."""
    keys = ", ".join(asked)
    where = ", ".join(f"nodes.{found.node}.parameters.{key}" for key in asked)

    return (f"{found.node}: {keys} {'runs' if len(asked) == 1 else 'run'} by a new image of the root {found.root}, "
            f"which nxsd alone keeps until the next compose: state {where} in the declaration, then nxs compose")


def _facts(rig: schema.Rig, root: str) -> Mapping[str, Any]:
    """The root facts a compose of the root `root` states, its owner's block's as it reads them here (`plan.here`)."""
    from nxs.actions import plan

    return next((composition.facts for (_owner, name), composition in plan.here(rig).items() if name == root), {})


def _units(rig: schema.Rig, node: str, asked: Mapping[str, int]) -> Dict[str, str]:
    """The unit each row of `asked` of `node` reads in, as a set's line writes it after the value."""
    rows = {row.name: row for row in rig.graph.nodes[node].description.rows}

    return {key: f" {rows[key].unit}" if rows[key].unit else "" for key in asked}


def _judged(session: Session, rig: schema.Rig, found: Address, asked: Mapping[str, int],
            facts: Mapping[str, Any] = MappingProxyType({})) -> Optional[roots.Composed]:
    """The dry compose of the root `found` names with `asked` on its node and the root facts `facts`, None
    where it refuses them, the refusal said (`_refusal`)."""
    root = next(r for r in roots.roots(rig.graph) if r.name == found.root)
    try:
        return roots.compose(rig.graph, root, roots.Composition(values={found.node: dict(asked)}, facts=facts))
    except blocks.Refused as refused:
        _refusal(session, blocks.find(rig.graph.nodes[found.node].type), found, refused)
        return None


def _refusal(session: Session, block: Any, found: Address, refused: blocks.Refused) -> int:
    """REFUSED, `refused` said in the block's words (`refused`, handed the refusal and the root it was judged
    in), the kernel's line where the block states none or answers None."""
    words = getattr(block, "refused", None)
    line = words(refused, found.root) if words is not None else None
    session.say(line if line is not None else Finding("", str(refused), refused.alternatives))

    return REFUSED


def _set(session: Session, block: Any, composed: roots.Composed, found: Address,
         asked: Mapping[str, Tuple[int, int, Optional[str], str]]) -> int:
    """Set each row of `asked` (the value asked, the value held, the bound it was held to and the row's own
    unit) through the holder in order, each said with the value in effect (`_said`) and the value asked
    beside it (`_beside`): the status of the first that did not end done, else DONE."""
    if (refused := elsewhere(found.root, session.holder.read().get(found.root))) is not None:
        session.say(refused)
        return REFUSED
    for key, (value, held, bound, unit) in asked.items():
        try:
            end = session.holder.set(found.root, found.node, {key: held})
        except LookupError as refused:
            session.say(str(refused))
            return REFUSED
        if (failed := _failed(session, found, key, end)) is not None:
            return failed
        effect = end.values[0] if end.values else held
        session.say(_said(block, composed, found.node, key, effect, unit) + _beside(value, effect, unit, bound))

    return DONE


def _failed(session: Session, found: Address, key: str, end: Any) -> Optional[int]:
    """The status of a set of the row `key` that did not end done, said: the reboot it needs, else its failure;
    None for one that ended done."""
    if end.state == "REBOOT":
        session.say(f"{found.node}: reboot needed")
        return REBOOT
    if end.rc != 0:
        session.say(f"{found.node}: {key} not set: {end.report}")
        return FAILED

    return None


def _said(block: Any, composed: roots.Composed, node: str, key: str, effect: int, unit: str) -> str:
    """The row `key` of `node` at the value in effect in its block's words of that row's commit (`said`,
    handed the commit as a step at the row's entry), else `<node>: <row> <value>[ <unit>]`."""
    words = getattr(block, "said", None)
    step = blocks.Said(node, "", NxsMap.FIRST_ROW_ENTRY + list(composed.rows[node]).index(key), effect,
                       _riding(composed, node), False, composed.attributes.get(node, {}), None, composed.name)
    line = words(step) if words is not None else None

    return line if line is not None else f"{node}: {key} {effect}{unit}"


def _owned(block: Any, composed: roots.Composed, node: str, keys: Sequence[str]) -> Optional[blocks.Refused]:
    """The block's refusal of the first row of `keys` that a loop on the node's link writes (`owned`, handed
    the link as `<root>/<resource>` and where the loop runs, `_loop`); None for none."""
    owned, resource = getattr(block, "owned", None), _riding(composed, node)
    if owned is None or resource is None:
        return None
    link, loop = f"{composed.name}/{spoken(composed, resource)}", _loop(composed, resource)

    return next((refused for refused in (owned(node, key, link, loop) for key in keys) if refused is not None), None)


def _loop(composed: roots.Composed, resource: str) -> Optional[str]:
    """Where a loop runs on `resource`: the line of the process that holds the claim of the root's consumer
    row that serves the resource, the row that holds its session; None where no such claim is held."""
    for row in (consumers.row_of(row) for row in composed.consumers):
        held = store.holder_of(consumers.claim_path(row.claim)) if row.resource == resource and row.claim else None
        if held is not None:
            return held or "a process that wrote no line"

    return None


def _riding(composed: roots.Composed, node: str) -> Optional[str]:
    """The resource `node` stands behind (`Composed.behind`), None for none."""
    return next((name for name, end in resources(composed).items() if node in composed.behind(*end)), None)


def _beside(value: int, effect: int, unit: str, bound: Optional[str]) -> str:
    """What follows the value in effect: the value asked and the bound it was held to, else the value asked
    where it differs from the one in effect, else nothing."""
    if bound is not None:
        return f" ({value}{unit} asked, clamped to the row's {bound})"

    return f" ({value}{unit} asked)" if effect != value else ""




def _today(token: Optional[str], given: Sequence[Tuple[str, str]], args: argparse.Namespace) -> int:
    """The tool's own set of an NXS Pod's parameters over its client: the declared pod `token` reaches (its
    node or the one that carries it, `programs.reached`), the one the tool's flags address for none. A token
    that reaches no pod is refused: its rows are the declaration's."""
    pod = programs.reached(token).pod
    if token is not None and pod is None:
        keys = ", ".join(key for key, _ in given)
        term.refusal(f"{token}: a run sets no parameter of it ({keys}); its rows are the declaration's",
                     f"nodes.{token}.parameters.<row>, then nxs compose")
        return REFUSED

    return _pod(pod, given, args)


def _pod(pod: Optional[str], given: Sequence[Tuple[str, str]], args: argparse.Namespace) -> int:
    """The pod's parameters over its own client, its personality's or its
    device's, in order. A declared pod gets its suite-managed note once its
    first write landed: by name from `cmd_set`, by flags here
    (`warn_if_suite_managed`)."""
    from nxs.personality.flagged_pod import warn_if_suite_managed, with_pod
    from nxs.personality.pod_cli import cmd_set

    def write(t, ns) -> int:
        for index, (key, value) in enumerate(given):
            rc = cmd_set(t, argparse.Namespace(**{**vars(ns), "param": key, "value": value}))
            if rc:
                return rc
            if index == 0 and ns.pod is None:
                warn_if_suite_managed(ns)
        return 0
    return with_pod(args, pod, "set", write)


__all__ = ["alone", "pairs", "set_values"]
