# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs <node> set k=v ...` as an action over a session's holder. Where the node's block states a `set` program in
its root's image, each value is read as the row's own value, or in the unit written after it (`_in_unit`), held
where the block holds it (`within`, a range row's bound), judged by a dry compose of the root with the held values
in place, whose refusal is said in the block's words (`refused`) or the kernel's line (`_judged`). The root is
judged as it runs: the live image a set by a new image or a variant a set chose handed the holder (`Holder.live`),
else the generation's declaration. A row a loop, the frame sync or a declaration owns on the node's link is refused
(`owned`, the loop read from the claim of the row that holds the link's session). Each value is then set through the
holder row by row, each said with the value in effect in the block's words of that row's commit (`said`) beside the
value asked (`_set`). A row from which the node's block derives staged values (`imaged`, the NXS Hub's frame sync)
is set by a new image: under nxsd the root composed again with the value is brought up on that image, which holds
until the next compose (`_set_imaged`). A word the node's block sets beside its rows (`beside`) is set by the block
(`set_beside`), and a row set that took is handed to the block where it keeps the value beyond the commit (`taken`).
A row the generation's variants move (a camera's `mode`) brings the root up on the image the generation holds of the
value, or where a set by a new image runs, on that image with the value laid over it (`_set_followed`). The followed
values a set brought up last until the next activation, which the store's record of the activation keeps
(`generations.record_activation`). A node whose block states none takes the tool's own set where it reaches an NXS
Pod: the pod's personality parameters and its device's over its client. No value is written to the declaration: a
value kept is the declaration's, edited, then `nxs compose`."""

from __future__ import annotations

import argparse
import dataclasses
import functools
import itertools
import math
import re
import zlib
from decimal import Decimal
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from nxs import blocks, consumers, generations, holder_roots, roots, store, term
from nxs._generated_constants import NxsMap
from nxs.actions import programs
from nxs.actions.address import Address, NoAddress, boxed, resolve, spoken
from nxs.actions.roots import (DONE, FAILED, PRINTED, REBOOT, REFUSED, claimed, elsewhere, own_claim, say_ended,
                               worst)
from nxs.actions.session import Session
from nxs.description import DescriptionError, parse, present
from nxs.finding import Finding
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
    status = DONE
    for beside, run in _runs(rig, found.node, given):
        status = _set_beside(session, rig, found, run) if beside else _set_rows(session, rig, found, run)
        if status != DONE:
            break

    return status


def _runs(rig: schema.Rig, node: str, given: Sequence[Tuple[str, str]]) -> List[Tuple[bool, List[Tuple[str, str]]]]:
    """`given` cut into runs in its order, each of words the node's block sets beside its rows (`beside`) or of
    its rows: whether the run is beside them, and its pairs."""
    words = tuple(getattr(blocks.find(rig.graph.nodes[node].type), "beside", tuple)())

    return [(beside, list(run)) for beside, run in itertools.groupby(given, key=lambda pair: pair[0] in words)]


def _set_rows(session: Session, rig: schema.Rig, found: Address, given: Sequence[Tuple[str, str]]) -> int:
    """The rows of `given` of the node `found` names, read in their units (`_in_unit`) and set (`_set_found`)."""
    asked = _in_unit(rig, found.node, given, session.say)
    if asked is None:
        return REFUSED

    return _set_found(session, rig, found, asked)


def _set_beside(session: Session, rig: schema.Rig, found: Address, given: Sequence[Tuple[str, str]]) -> int:
    """Each word of `given` that the block of the node `found` names sets beside its rows, set by the block
    (`set_beside`, handed a `blocks.Beside`) and its line said: REFUSED with the block's refusal said, and where
    the root runs elsewhere."""
    block = blocks.find(rig.graph.nodes[found.node].type)
    if (refused := elsewhere(found.root, session.holder.read().get(found.root))) is not None:
        session.say(refused)
        return REFUSED
    live = session.holder.live(found.root)
    composed = live if live is not None else _dry(rig.graph, found, {})
    resource = _riding(composed, found.node)
    where = f"{composed.name}/{spoken(composed, resource)}" if resource is not None else composed.name
    loop = _loop(composed, resource) if resource is not None else None
    cells = functools.partial(_cells, session, found)
    for word, value in given:
        try:
            session.say(block.set_beside(blocks.Beside(found.node, word, value, composed, live, where, loop, cells)))
        except blocks.Refused as refused:
            return _refusal(session, block, found, refused)

    return DONE


def _cells(session: Session, found: Address, rows: Sequence[str], array: int) -> Optional[Dict[str, int]]:
    """The word of the cell array `array` (0 LIVE) of each row of `rows` of the node `found` names, read from the
    open root one row at a time (`Owner.cells`), by row name. None where a read does not end 0 or the holder
    holds no such root."""
    words: Dict[str, int] = {}
    try:
        held = session.holder.root_owner(found.root)
        for row in rows:
            ended = held.cells(found.node, row, 1, array)
            if ended.rc != 0 or not ended.values:
                return None
            words[row] = int(ended.values[0])
    except LookupError:
        return None

    return words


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
        return _set_imaged(session, rig, generation, found, asked, imaged)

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
    records = rg.read_image(generation.root(found.root).image, found.root)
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
    """Each value of `asked` judged on the root as it runs (`_verdict`), then set through the holder row by row
    (`_set`). REFUSED with its refusal said where the judgement refuses a value."""
    block = blocks.find(rig.graph.nodes[found.node].type)
    try:
        held, composed = _verdict(rig.graph, found, asked, session.holder.live(found.root))
    except blocks.Refused as refused:
        return _refusal(session, block, found, refused)
    units = _units(rig, found.node, asked)

    return _set(session, block, composed, found, {key: (value, *held[key], units[key]) for key, value in asked.items()})


def _verdict(graph: Any, found: Address, asked: Mapping[str, int],
             live: Any) -> Tuple[Dict[str, Tuple[int, Optional[str]]], roots.Composed]:
    """The whole judgement of a set of `asked` through the `set` program of the node `found` names, on its root
    as it runs at `live`, the composed root of the live image the holder runs (`Holder.live`), else at the
    declaration `graph` states. Each value is held where its block holds it (`within`). The dry compose lays the held
    values over the values the root runs. No loop or declaration may own a row of `asked` on the root as it
    runs, with no value of the set laid over (`_owned`). The values held with the bound each was held to, and
    the dry compose. `blocks.Refused` where any of them refuses."""
    block = blocks.find(graph.nodes[found.node].type)
    within = getattr(block, "within", None)
    held = {key: within(found.node, key, value) if within is not None else (value, None)
            for key, value in asked.items()}
    kept = {key: value for key, (value, _bound) in held.items()}
    composed = _dry(graph, found, kept, _base(live))
    running = live if live is not None else _dry(graph, found, {})
    with blocks.asking(_asked(found, kept, running.view.composition.values)):
        owned = _owned(block, running, found.node, tuple(asked))
    if owned is not None:
        raise owned

    return held, composed


def _base(live: Any, otherwise: roots.Composition = roots.Composition()) -> roots.Composition:
    """The composition a set's dry compose lays its values over: that of `live`, the composed root of the live
    image the holder runs (`Holder.live`), else `otherwise`."""
    return live.view.composition if live is not None else otherwise


def _set_imaged(session: Session, rig: schema.Rig, generation: generations.Generation, found: Address,
                asked: Mapping[str, int], imaged: Sequence[str]) -> int:
    """Each value of `asked`, rows the node's block sets by a new image of its root (`imaged`): the root
    composed again with them, as the dry compose judges them, laid over the values of the live image the
    holder runs (`Holder.live`), else with the root facts its owner reads here. That root is handed to the
    holder and brought up on its image, then judged (`_brought`). REFUSED for a row the block sets no other
    way, and with no nxsd, which alone keeps the image until the next compose."""
    other = [key for key in asked if key not in imaged]
    if other:
        session.say(Finding(found.node, f"a run sets {' and '.join(imaged)} by a new image; {', '.join(other)} "
                                         f"is a row of the declaration",
                            [f"nodes.{found.node}.parameters.{other[0]}, then nxs compose"]))
        return REFUSED
    if not session.resident:
        session.say(_unkept(found, asked))
        return REFUSED
    base = _base(session.holder.live(found.root), holder_roots.composition(rig, found.root, {}))
    composed = _judged(session, rig, found, asked, base, imaged=True)
    if composed is None:
        return REFUSED
    if (refused := elsewhere(found.root, session.holder.read().get(found.root))) is not None:
        session.say(refused)
        return REFUSED

    return _counted_up(session, rig, generation, found, asked, composed)


def _set_followed(session: Session, rig: schema.Rig, generation: generations.Generation, found: Address,
                  asked: Mapping[str, int], followed: Sequence[str]) -> int:
    """Each value of `asked`, rows the generation's variants move (`followed`, a camera's `mode`): the root
    handed the root composed at its followed values with `asked` in place (`_followed_root`) and brought up
    on its image, then judged (`_counted_up`), so no SET request reaches a node that refuses the row while it
    streams. A set whose root keeps its image records the followed values it moved in the store's record of the
    activation (`generations.record_activation`), so they last across a load until the next activation
    (`holder_roots.chosen_moved`); any other records nothing. REFUSED for a row beside them that is not
    followed, and for values the generation holds no image of. The image the root runs already brings nothing
    up (`_already`)."""
    if _unfollowed(session, found, asked, followed):
        return REFUSED
    read = session.holder.read().get(found.root)
    if (refused := elsewhere(found.root, read)) is not None:
        session.say(refused)
        return REFUSED
    moved, (image, lacks) = _moved(rig, generation, found, asked, read)
    if image is None:
        session.say(lacks)
        return REFUSED
    wanted = _followed_root(session, rig, generation, found, asked, moved, image)
    if wanted is None:
        return REFUSED
    crc = zlib.crc32(wanted.image) & 0xFFFFFFFF
    same = read is not None and read.snapshot.parsed_crc == read.snapshot.wanted_crc == crc
    if same and holder_roots.runs_at(rig, found.node, read.values.get(found.node, {}), asked):
        return _already(session, rig, wanted, found, asked)
    if not session.resident and (held := claimed(found.root, generation.root(found.root))) is not None:
        session.say(held)
        return REFUSED

    return _counted_up(session, rig, generation, found, asked, wanted,
                       lambda: generations.record_activation(generation, found.root, moved))


def _counted_up(session: Session, rig: schema.Rig, generation: generations.Generation, found: Address,
                asked: Mapping[str, int], composed: roots.Composed, record: Callable[[], None] = lambda: None) -> int:
    """The root `found` names handed the image of `composed` and brought up on it inside one hold, since the image
    makes the same bring-up due for the root's own thread, then judged (`_brought`): DONE where it holds the set,
    else FAILED, a stop for a boot as `say_ended` ends it. The root keeps the image and `record` runs where the set
    holds or its steps are done or printed. Any other end hands back the image it ran before and brings it up."""
    before, kept = None, False
    try:
        with session.holder.quiet(found.root):
            before = session.holder.image(found.root, composed)
            end = session.holder.up(found.root)
        if end.state == "REBOOT":
            status = say_ended(session, generation, found.root, found.root, end, "bring-up", False)
        else:
            status = DONE if _brought(session, rig, found, asked, composed, end) else FAILED
        if status in (DONE, REBOOT, PRINTED):
            record()
            kept = True
    finally:
        if not kept and before is not None:
            with session.holder.quiet(found.root):
                session.holder.image(found.root, before)
                back = session.holder.up(found.root)
    if not kept and (back.steps or back.state == "REBOOT" or back.rc != 0):
        # The image handed back stops on its own: its steps and its line are the set's to say.
        status = worst([status, say_ended(session, generation, found.root, found.root, back, "bring-up", False)])

    return status


def _unfollowed(session: Session, found: Address, asked: Mapping[str, int], followed: Sequence[str]) -> bool:
    """Whether `asked` holds a row beside the followed ones (`followed`), which a set runs on its own, said."""
    other = [key for key in asked if key not in followed]
    if other:
        session.say(Finding(found.node, f"{', '.join(key for key in asked if key in followed)} runs by the "
                                         f"image its generation holds of the value; set {', '.join(other)} "
                                         f"on its own"))

    return bool(other)


def _moved(rig: schema.Rig, generation: generations.Generation, found: Address, asked: Mapping[str, int],
           read: Any) -> Tuple[Dict[str, Dict[str, int]], Tuple[Optional[bytes], Optional[Finding]]]:
    """The followed values of the root `found` names that leave its own image, `asked` on its node over what the
    holder `read` and what a set chose (`holder_roots.chosen_moved`), and the image `generation` holds of them."""
    moved = holder_roots.chosen_moved(generation, rig, generation.root(found.root),
                                      read.values if read is not None else {}, {found.node: asked})

    return moved, _followed_image(generation, found, moved)


def _followed_image(generation: generations.Generation, found: Address,
                    moved: Mapping[str, Mapping[str, int]]) -> Tuple[Optional[bytes], Optional[Finding]]:
    """The image of the root `found` names that `generation` holds at the followed values `moved`: the root's
    own for none. None with the finding that names what the generation lacks and `nxs compose`."""
    if not moved:
        return generation.root(found.root).image, None
    try:
        image = generation.image_at(found.root, moved)
    except LookupError as refused:
        return None, Finding(found.root, str(refused), ["nxs compose"])
    lacks = None if image is not None else f"generation {generation.id} {generation.lacks(found.root, moved)}"

    return image, None if lacks is None else Finding(found.root, lacks, ["nxs compose"])


def _followed_root(session: Session, rig: schema.Rig, generation: generations.Generation, found: Address,
                   asked: Mapping[str, int], moved: Mapping[str, Mapping[str, int]],
                   image: bytes) -> Optional[roots.Composed]:
    """The root `found` names composed with the followed values `moved` and `asked` laid over the values of the
    live image the holder runs (`Holder.live`). With no live image they are laid over the root facts its owner
    reads here, as `nxs compose` composes a variant (`holder_roots.composition`). The compose runs at `image`,
    the generation's image of them, where the root runs an image of `generation` or none, so two sets in a row
    name the generation's images. Over a live image of a set by a new image it runs at that compose's image, so
    the values that set brought stay. None where the compose refuses, the refusal said."""
    live = session.holder.live(found.root)
    base = _base(live, holder_roots.composition(rig, found.root, {}))
    laid = {node: dict(rows) for node, rows in base.values.items()}
    for node, rows in moved.items():
        laid.setdefault(node, {}).update(rows)
    composed = _judged(session, rig, found, asked, dataclasses.replace(base, values=laid), base, imaged=True)
    imaged = live is not None and zlib.crc32(live.image) & 0xFFFFFFFF not in generation.crcs(found.root)

    return composed if composed is None or imaged else dataclasses.replace(composed, image=image)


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
    """Whether the bring-up on the image of `composed`, which ended as `end`, holds the set. On a root with
    camera links a bring-up that ended 0 holds it: its delivery check counted each link at the rate it runs
    and said the rate it verified to this command (`delivery.deliver`). One that did not end 0 has each link
    counted again (`delivery.counted`): where the links delivered frames and lack the rate, what each
    delivered and the set to run instead (`_instead`) are said, else the bring-up's report. A root with no
    camera link says the rows' own lines where it ended 0, else its report."""
    from nxs.camera import delivery

    rates = delivery.rates_of(composed)
    if rates and end.rc == 0:
        return True
    held = delivery.counted(found.root, rates) if rates else {}
    lacking = [link for link, (_rate, _fps, ok) in held.items() if not ok]
    if lacking and any(fps for _rate, fps, _ok in held.values()):
        session.say(delivery.said(found.root, held, _instead(rig, found, asked, held)))
        return False
    if end.rc != 0:
        session.say(f"{found.node}: {', '.join(asked)} not set: {end.report}")
        return False
    block, units = blocks.find(rig.graph.nodes[found.node].type), _units(rig, found.node, asked)
    for key, value in asked.items():
        session.say(_said(block, composed, found.node, key, value, units[key]))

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
    scale, facts = 10 ** -present(row).exponent, holder_roots.composition(rig, found.root, {}).facts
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


def _units(rig: schema.Rig, node: str, asked: Mapping[str, int]) -> Dict[str, str]:
    """The unit each row of `asked` of `node` reads in, as a set's line writes it after the value."""
    rows = {row.name: row for row in rig.graph.nodes[node].description.rows}

    return {key: f" {rows[key].unit}" if rows[key].unit else "" for key in asked}


def _judged(session: Session, rig: schema.Rig, found: Address, asked: Mapping[str, int],
            base: roots.Composition = roots.Composition(), running: Optional[roots.Composition] = None,
            imaged: bool = False) -> Optional[roots.Composed]:
    """The dry compose of `asked` on the root `found` names (`_dry`). None where it refuses them, the refusal
    said (`_refusal`)."""
    try:
        return _dry(rig.graph, found, asked, base, running, imaged)
    except blocks.Refused as refused:
        _refusal(session, blocks.find(rig.graph.nodes[found.node].type), found, refused)
        return None


def _dry(graph: Any, found: Address, asked: Mapping[str, int], base: roots.Composition = roots.Composition(),
         running: Optional[roots.Composition] = None, imaged: bool = False) -> roots.Composed:
    """The dry compose of the root `found` names in the declaration `graph` states, at the composition `base`
    with `asked` laid over its node's values, as the judgement of that set on the root the port runs at
    `running`, `base` for None (`_asked`). A set by a new image (`imaged`) is judged at `base`'s root facts, any
    other through the node's `set` program. `blocks.Refused` where the compose refuses."""
    root = next(r for r in roots.roots(graph) if r.name == found.root)
    laid = {node: dict(rows) for node, rows in base.values.items()}
    laid.setdefault(found.node, {}).update(asked)
    with blocks.asking(_asked(found, asked, (running or base).values, base.facts if imaged else None)):
        return roots.compose(graph, root, dataclasses.replace(base, values=laid))


def _asked(found: Address, asked: Mapping[str, int], running: Mapping[str, Mapping[str, int]],
           facts: Optional[Mapping[str, Any]] = None) -> blocks.Asked:
    """The set of `asked` on the node `found` names, as the composes and the refusals that judge it read it, laid
    over the values `running` of the root the port runs, with its whole judgement on a declaration (`_whole`)."""
    judge = functools.partial(_whole, found, dict(asked), facts) if asked else None

    return blocks.Asked(found.node, dict(asked), running, judge)


def _whole(found: Address, asked: Mapping[str, int], facts: Optional[Mapping[str, Any]], graph: Any) -> None:
    """The whole judgement of a set of `asked` on the node `found` names, on the declaration `graph` states, as
    the set's own path takes it with no live value, since a compose ends every live set. A set by a new image
    takes the dry compose at the root facts `facts` its own judgement read. Any other takes the judgement of the
    node's `set` program (`_verdict`). `blocks.Refused` where that path refuses the set."""
    if facts is not None:
        _dry(graph, found, asked, roots.Composition(facts=facts))
    else:
        _verdict(graph, found, asked, None)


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
        if (kept := _taken(block, composed, found.node, key, effect, session.holder.live(found.root))) is not None:
            session.say(kept)

    return DONE


def _taken(block: Any, composed: roots.Composed, node: str, key: str, effect: int, live: Any) -> Optional[str]:
    """The block's line of a set of the row `key` of `node` that took at `effect` (`taken`, handed the row, the
    value in effect, the node's resource as `<root>/<member>`, the root and the root of the live image the
    holder runs, `live`), where it keeps the value beyond the commit; None where it states none or keeps
    nothing."""
    taken, resource = getattr(block, "taken", None), _riding(composed, node)
    if taken is None or resource is None:
        return None

    return taken(key, effect, f"{composed.name}/{spoken(composed, resource)}", composed, live)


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
    """The block's refusal of the first row of `keys` that a loop on the node's link writes, or a declaration
    holds, on the root `composed` (`owned`, handed the link as `<root>/<resource>`, where the loop runs,
    `_loop`, and the root); None for none."""
    owned, resource = getattr(block, "owned", None), _riding(composed, node)
    if owned is None or resource is None:
        return None
    link, loop = f"{composed.name}/{spoken(composed, resource)}", _loop(composed, resource)

    return next((refused for refused in (owned(node, key, link, loop, composed) for key in keys)
                 if refused is not None), None)


def refusal_now(block: Any, composed: roots.Composed, node: str, row: str) -> Optional[str]:
    """The line a set of the row `row` of `node` prints now whatever its value: the fact of the block's refusal
    of a row a loop on the node's link writes (`_owned`), which the set says before any write. None where no
    check that reads no value refuses the row."""
    refused = _owned(block, composed, node, (row,))

    return str(refused) if refused is not None else None


def _loop(composed: roots.Composed, resource: str) -> Optional[str]:
    """Where a loop runs on `resource`: the line of the process that holds the claim of the root's consumer
    row that serves the resource, the row that holds its session, else of the link's own claim, which a
    pipeline that opens the link itself holds (`own_claim`); None where no such claim is held."""
    claims = [row.claim for row in map(consumers.row_of, composed.consumers) if row.resource == resource and row.claim]
    own = own_claim(composed, resource)
    for claim in (*claims, *([own] if own else [])):
        if (held := consumers.claim_holder(claim)) is not None:
            return held or store.NO_LINE

    return None


def loop_at(block: Any, composed: roots.Composed, node: str) -> Optional[str]:
    """Where a loop runs on the resource the node `node` stands behind (`_loop`), as a set judges it: None for no
    loop, for a node behind no resource, and where the block's `loops`, handed the node, its link as
    `<root>/<resource>` and the root, answers that no loop runs on the link."""
    resource = _riding(composed, node)
    loop = _loop(composed, resource) if resource is not None else None
    loops = getattr(block, "loops", None)
    if loop is None or loops is None:
        return loop

    return loop if loops(node, f"{composed.name}/{spoken(composed, resource)}", composed) else None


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
