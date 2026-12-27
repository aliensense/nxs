# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A generation's roots as its declaration places them, read with no root
open: the owner node of each root and whether it runs here (`runs_here`),
the roots whose owner runs elsewhere (`elsewhere`), the values that move a
root off its own image (`moved_values`), a set's and each its devices read
that somebody chose (`chosen_moved`, `chosen`), the root composed at a
variant's values (`variant_root`), the store that answers an image
a root's owner asks by its name and CRC (`found_image`), the programs a
root's owner block runs for it (`programs`), and the refusals of a
root before it opens: a describing device that holds another generation
hash than the root pins (`pinned`) and a file whose fact of this machine
moved since its compose (`outdated`), and the refusals of a generation
before an activation takes it (`activatable`). The holder (`nxs.holder`)
reads them at each load and activation, and an action reads them with no
holder. An activation empties the values a set chose (`end_chosen`)."""

from __future__ import annotations

import dataclasses
from types import MappingProxyType
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from nxs import blocks, generations, roots
from nxs.finding import Finding
from nxs.personality import pods, transports
from nxs.records import describer
from nxs.suite import schema

#: The bytes of a generation hash a line prints.
PRINTED = 4


def owner_node(composed: Any) -> str:
    """The owner node of the root `composed`: the one its tree reaches from none."""
    return next(name for name, (above, _port) in composed.tree.items() if above is None)


def _own(rig: schema.Rig, composed: Any, node: str, row: str) -> Any:
    """The value of the followed row `row` of `node` the root `composed`'s own image runs: the one its settle
    laws state (`Composed.own_values`), else the declaration's, else its description's default."""
    stated = composed.own_values.get(node, {})
    if row in stated:
        return stated[row]
    found = rig.graph.nodes[node]

    return found.values[row] if row in found.values else found.description.row(row).default


def moved_values(rig: schema.Rig, composed: Any,
                 values: Mapping[str, Mapping[str, int]]) -> Dict[str, Dict[str, int]]:
    """The value of each followed row of `composed` that `values` (by node and row) holds off the one
    its own image runs (`_own`), by node and row: the values whose variant the root wants, {} for its
    own image."""
    moved: Dict[str, Dict[str, int]] = {}
    for node, row in composed.follows:
        value = values.get(node, {}).get(row)
        if value is not None and value != _own(rig, composed, node, row):
            moved.setdefault(node, {})[row] = value

    return moved


def composed_at(rig: schema.Rig, composed: Any, live: Any) -> Dict[str, Dict[str, int]]:
    """The followed values that leave the own image of the root `composed` of a generation, as the root `live`
    composed from it by a set states them: what `chosen_moved` answers while the root runs at them."""
    return moved_values(rig, composed, live.view.composition.values)


class Untold(Exception):
    """A followed value moved, and its device does not say yet whether somebody chose it: ask at the next look."""


def chosen(rig: schema.Rig, node: str, values: Mapping[str, int]) -> Optional[bool]:
    """Whether the values `values` a look read of `node` are ones somebody chose: what the node's block answers
    (`chosen`), None where the device does not say yet. True for a block that states no `chosen`: each value its
    device reads was committed."""
    judge = getattr(block_of(rig, node), "chosen", None)

    return True if judge is None else judge(values)


def configured(rig: schema.Rig, node: str, values: Mapping[str, int]) -> bool:
    """Whether the values `values` a look read of `node` say that a run configured the device: what its block
    answers (`configured`), True for a block that states none and for a device that gave no answer."""
    says = getattr(block_of(rig, node), "configured", None)

    return says is None or says(values)


def restarted(rig: schema.Rig, composed: Any, values: Mapping[str, Mapping[str, int]]) -> Tuple[int, ...]:
    """The resource rows of the root `composed` with a device behind them that answered a look and says that no run
    configured it (`configured`): it restarted while its link held."""
    return tuple(sorted(index for end, index in composed.resources.items()
                        if any(not configured(rig, node, values.get(node, {})) for node in composed.behind(*end))))


def runs_at(rig: schema.Rig, node: str, values: Mapping[str, int], asked: Mapping[str, int]) -> bool:
    """Whether the values `values` a look read leave `node` at `asked`: no row reads another, and the node's block
    says that a run configured the device (`configured`), as each does whose block states none."""
    return all(values.get(row, value) == value for row, value in asked.items()) and configured(rig, node, values)


def chosen_moved(generation: generations.Generation, rig: schema.Rig, composed: Any,
                 values: Mapping[str, Mapping[str, int]], asked: Mapping[str, Mapping[str, int]] = MappingProxyType({}),
                 follows: bool = False) -> Dict[str, Dict[str, int]]:
    """The followed values that leave the own image (`moved_values`) of the root `composed` of `generation`, whose
    Context holds `values`. A followed row takes the value a set chose, which the store's record of the activation
    keeps by node and row until the next activation, or the settle of the boot the generation waited for
    (`generations.activation`). A value of the Context that differs from it counts where somebody chose it
    (`chosen`). One whose device does not say yet raises Untold in a follow (`follows`), which is asked again, and
    stands anywhere else. The values `asked` lie over both. A key of the record that holds no rows names no node's
    values."""
    laid = {node: dict(rows) for node, rows in generations.activation(generation, composed.name).items()
            if isinstance(rows, Mapping)}
    for node, row in composed.follows:
        value = values.get(node, {}).get(row)
        if value is None or value == laid.get(node, {}).get(row, _own(rig, composed, node, row)):
            continue
        said = chosen(rig, node, values[node])
        if said is None and follows:
            raise Untold(node)
        if said is not False:
            laid.setdefault(node, {})[row] = value
    for node, rows in asked.items():
        laid.setdefault(node, {}).update(rows)

    return moved_values(rig, composed, laid)


def end_chosen(generation: generations.Generation) -> None:
    """Empty the store's record of the activation of each root of `generation` that keeps values a set chose
    (`chosen_moved`): an activation ends every set."""
    for name in generation.roots():
        if generations.activation(generation, name):
            generations.record_activation(generation, name, {})


def composition(rig: schema.Rig, name: str, moved: Mapping[str, Mapping[str, int]]) -> roots.Composition:
    """The composition of the root `name` at the followed values `moved`, over the root facts its owner's block
    reads here (`plan.here`): as `nxs compose` composes a variant."""
    from nxs.actions import plan

    facts = next((found.facts for (_owner, root), found in plan.here(rig).items() if root == name), {})

    return roots.Composition(values={node: dict(rows) for node, rows in moved.items()}, facts=facts)


def variant_root(rig: schema.Rig, name: str, moved: Mapping[str, Mapping[str, int]], image: bytes) -> roots.Composed:
    """The root `name` composed at the followed values `moved` (`composition`), at `image`, the generation's image
    of them: the root a set hands, its view standing, so its programs and its readers see the variant."""
    root = next(found for found in roots.roots(rig.graph) if found.name == name)

    return dataclasses.replace(roots.compose(rig.graph, root, composition(rig, name, moved)), image=image)


class PinRefused(Exception):
    """An activation refused before it named its generation current: the finding of each root here whose
    describing device holds another generation hash than the root pins (`pinned`)."""

    def __init__(self, findings: Sequence[Finding]) -> None:
        super().__init__("\n".join(str(finding) for finding in findings))
        self._findings = tuple(findings)

    @property
    def findings(self) -> Tuple[Finding, ...]:
        return self._findings


def activatable(generation: generations.Generation) -> schema.Rig:
    """The rig of `generation`, where an activation here can take it, with nothing changed: PinRefused for each
    root here whose pin a describing device refuses (`pinned`), and RecordError, naming the root,
    for an image of it the reader refuses: its own and each variant image the generation keeps."""
    from nxs.records.graph import read_image

    rig = schema.load(str(generation.declaration_file()))
    refused = [found for name in generation.roots()
               if runs_here(rig, owner_node(generation.root(name)))
               if (found := pinned(generation, generation.root(name))) is not None]
    if refused:
        raise PinRefused(refused)
    for name in generation.roots():
        composed = generation.root(name)
        read_image(composed.image, name)
        for values in (composed.variants or {}).values():
            try:
                image = generation.image_at(name, values)
            except LookupError:
                # The owner loads no variant from the generation: it hands none.
                break
            if image is not None:
                read_image(image, name)

    return rig


def found_image(generation: generations.Generation, rig: schema.Rig, nodes: Sequence[str], name: str,
                crc: int) -> Optional[bytes]:
    """The image `name` of CRC-32 `crc` the owner of the root of `nodes` asks its store: the plan file
    `generation` holds, else the file a block of one of `nodes` keeps of it (`kept` of the node's family
    view, as `programs` builds it). None for neither."""
    found = generation.find(name, crc)
    for node in nodes if found is None else ():
        block = block_of(rig, node)
        family, keeps = getattr(block, "family", None), getattr(block, "kept", None)
        path = keeps(generations.View.of(generation, node, family)).get((name, crc)) if family and keeps else None
        if path is not None:
            return path.read_bytes()

    return found


def programs(block: Any, generation: generations.Generation, composed: Any, node: str) -> Any:
    """The programs `block` runs for the root `composed`: a block that names the family whose law lays its
    files (`family`) takes the view of `generation` its owner node `node` is handed."""
    family = getattr(block, "family", None)
    if family is None:
        return block.programs(composed)

    return block.programs(composed, view=generations.View.of(generation, node, family))


def pinned(generation: generations.Generation, composed: Any) -> Optional[Finding]:
    """The finding that refuses the root `composed` of `generation` where the device that describes its
    streams, the one its facts name (`describer.DEVICE`), answers on a Cyphal route of the generation's
    declaration with another generation hash than the root pins (`describer.GENERATION`). None for a root
    composed at no read, and where the device holds the pinned hash or answers on no route: its stream then
    arrives or not."""
    name = composed.facts.get(describer.DEVICE)
    if name is None:
        return None
    device = next((one for one in pods.of(schema.load(str(generation.declaration_file()))) if one.name == name), None)
    if device is None:
        return None
    served = next((found[1] for route in device.links if route.transport in describer.CYPHAL
                   if (found := describer.answered(route, transports.open_cyphal)) is not None), None)
    pins = bytes.fromhex(str(composed.facts.get(describer.GENERATION, "")))
    if served is None or served == pins:
        return None

    return Finding(composed.name, f"{name} holds generation {served[:PRINTED].hex()}, and generation "
                                  f"{generation.id} pins {pins[:PRINTED].hex()}", ["nxs compose"])


def outdated(generation: generations.Generation, rig: schema.Rig, name: str) -> Optional[Finding]:
    """The refusal of the root `name` of `generation`, `rig` its declaration, where a file its compose wrote
    names a fact of this machine that moved since, as the root's owner block judges it (`outdated(composed,
    directory)`, the fact or None), with `nxs compose` under it. None where nothing moved, and where the block
    judges nothing."""
    composed = generation.root(name)
    judged = getattr(block_of(rig, owner_node(composed)), "outdated", None)
    fact = judged(composed, generation.path) if callable(judged) else None

    return None if fact is None else Finding(name, fact, ["nxs compose"])


def outdated_roots(generation: Optional[generations.Generation] = None) -> Tuple[Finding, ...]:
    """The refusal of each root of `generation` whose owner runs here, the current generation where none is
    given, whose files name a fact of this machine that moved since its compose (`outdated`); none where no
    generation is current or an earlier release recorded it (`describe.findings.unread`)."""
    from nxs.describe import findings

    generation = generation or generations.current()
    if generation is None or findings.unread(generation) is not None:
        return ()
    rig = schema.load(str(generation.declaration_file()))

    return tuple(found for name in generation.roots() if runs_here(rig, owner_node(generation.root(name)))
                 if (found := outdated(generation, rig, name)) is not None)


def elsewhere(generation: generations.Generation) -> Dict[str, str]:
    """Each root of `generation` whose owner runs on another machine, as its declaration places it, with that
    owner node's name. It reads no holder, so a run whose holder loaded no root reads it all the same."""
    rig = schema.load(str(generation.declaration_file()))
    owners = {name: owner_node(generation.root(name)) for name in generation.roots()}

    return {name: node for name, node in owners.items() if not runs_here(rig, node)}


def runs_here(rig: schema.Rig, node: str) -> bool:
    """Whether the owner node `node` of `rig` runs on this machine, as its block answers."""
    declared = rig.graph.nodes[node]

    return bool(blocks.find(declared.type).here(declared))


def block_of(rig: schema.Rig, node: str) -> Optional[Any]:
    """The block of the declared node `node`, None for a name the declaration lacks."""
    declared = rig.graph.nodes.get(node)

    return blocks.find(declared.type) if declared is not None else None


__all__ = ["PRINTED", "PinRefused", "Untold", "activatable", "block_of", "chosen", "chosen_moved", "composed_at",
           "composition", "configured", "elsewhere", "end_chosen", "found_image", "moved_values", "outdated",
           "outdated_roots", "owner_node", "pinned", "programs", "restarted", "runs_at", "runs_here", "variant_root"]
