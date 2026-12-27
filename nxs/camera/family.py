# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The camera family's public module, the entry point `camera` of the group
`nxs.families` (ADR 0047). Its import registers the family's port types
first (`nxs.camera.port_types`), and the personality family's it takes,
the buses and the lines (`nxs.personality.port_types`). It registers the
family's resolvers: a source tree's host package, a cam personality and
the trigger source. An NXS Hub pack's types are found by their entry
points of `nxs.nodes` alone.
It registers how a camera's pins read: the part on its head, and the
address the host reaches a camera behind an NXS Hub at. Its eight
declaration laws are `declared`'s: a follower pair, one driver of a
camera's exposure, one master of an NXS Hub's bus, the streams an owner's
connector takes, a head into a link, the addresses a pod's camera chain
gives it, heads at addresses apart and a bare head's host address. Its
settle law is `settle`, which runs `solve.settle` and settles at a frames
output of a root's consumer what the inputs drawn there take together
(`taken`). Its files, scan and sweep laws are `capture_file.files`,
`scan.scan` and `scan.sweep`. Its runner libraries are libnxs-pod, then
libnxs-camera, each where the tool finds it."""

import dataclasses
import sys
from pathlib import Path
from typing import Any, Iterator, List, Mapping, Optional, Tuple

from nxs import _libnxs, blocks, discovery, laws, root_consumers, runners
from nxs.camera import _libnxs_camera
from nxs.personality import _libnxs_device
from nxs._generated_constants import NxsMap
import nxs.camera.port_types  # noqa: F401 (its import registers the family's port types)
import nxs.personality.port_types  # noqa: F401 (the I²C bus and the GPIO line a camera's ports take)
from nxs.camera import capture_file, declared, scan, solve
from nxs.camera.joins import encodings_of, unshared
from nxs.camera.port import composing
from nxs.personality.pins import CHROMACITY, HOST_ADDRESS
from nxs.personality.description_pod import ADDRESS

PortDirection, PortType = NxsMap.PortDirection, NxsMap.PortType
#: The trigger source's node type: a pulse train on one `gpio` output, `out`, at the rate in
#: milli-frames per second of its row `rate_mfps`, each pulse `width_us` microseconds wide.
TRIGGER_SOURCE = "trigger-source"
#: Its rows as `(name, unit, highest value, default)`: up to 1000 fps, 30 fps unset, and a pulse of
#: up to a second, 100 µs unset.
TRIGGER_ROWS = (("rate_mfps", "mfps", 1_000_000, 30_000), ("width_us", "us", 1_000_000, 100))
#: The source tree's host packages, where a checkout's tool finds a host type no entry point names.
TREE_HOSTS = Path(__file__).resolve().parents[2] / "hosts"
#: The attribute the family settles at a frames output of a root's consumer: the encodings every input
#: drawn there takes, in the first one's order (`taken`).
ENCODING = "encoding"


def host(node_type: str, declared: Mapping[str, Any]):
    """A host type no entry point names, in a source tree: the block its host package states (`BLOCK`),
    the package `hosts/<type>/` run as `hosts.<type>`, as an installed host wheel's entry point names
    it. None for a type no tree host package is."""
    directory = TREE_HOSTS / node_type
    if not (directory / "host.yaml").is_file():
        return None
    name = f"hosts.{node_type}"
    held = sys.modules.get(name)
    if held is None or Path(getattr(held, "__file__", "")) != directory / "__init__.py":
        held = discovery.load_module(name, directory)

    return held.BLOCK


def camera(node_type: str, declared: Mapping[str, Any]):
    """A camera node's block, `CameraBlock` over the personality this host holds of its sensor's
    compatible or its name (`personalities.held`); the cam personality's description where this host
    holds facts that ship no program (`facts_only.described`)."""
    from nxs.camera import facts_only
    from nxs.camera.camera_block import CameraBlock
    from nxs.camera.personalities import held

    personality = held(node_type)
    return CameraBlock(personality) if personality is not None else facts_only.described(node_type)


class TriggerSource:
    """The trigger source's block over its description. A root reaches it only where the root's owner
    runs it (`OwnerBlock.ran`), so a host's image carries none. There the block is one the owner runs,
    staging `rate_mfps` then `width_us`, each its declared value or its row's default."""

    def __init__(self, described: Any) -> None:
        self._described = described

    def describe(self) -> Any:
        """The trigger source's output and its rows."""
        return self._described

    def options(self, _view) -> Mapping[str, Any]:
        """None of its own: each row as its description offers it."""
        return {}

    def compose(self, solved) -> Any:
        """The block the root's owner runs, staging the pulse's rate, then its width."""
        from nxs.compose import Plan

        stated = {row.name: row.default for row in self._described.rows}
        return Plan(runner="owner", staging=tuple((name, int(solved.declared.get(name, stated[name])))
                                                  for name, *_ in TRIGGER_ROWS))


def trigger_source(node_type: str, declared: Mapping[str, Any]):
    """The trigger source's block (`TRIGGER_SOURCE`, `TriggerSource`): its output and its rows, each
    an APPLY range row from 1."""
    from nxs import description as desc
    from nxs.personality.dsl.fields import Port
    from nxs.records.identity import IdentityHead
    from nxs.records.parameters import Parameter, ParamId, ParamKind
    from nxs.records.present import RowPresentation

    if node_type != TRIGGER_SOURCE:
        return None
    rows = tuple(Parameter(name=name, unit=unit, id=ParamId.CUSTOM, kind=ParamKind.APPLY, values=(1, top, 1),
                           default=default, is_range=True, present=RowPresentation(unit=unit, exponent=0))
                 for name, unit, top, default in TRIGGER_ROWS)
    return TriggerSource(desc.Description(IdentityHead(compatible=TRIGGER_SOURCE, product="trigger source"),
                                          ports=(Port("out", PortType.GPIO, PortDirection.OUTPUT),), rows=rows))


def chromacity(value, where: str, block) -> str:
    """A camera's `chromacity` pin as the graph holds it: the part on its head, one of
    `laws.CHROMACITIES`; any other word is refused naming each."""
    from nxs.camera.laws import CHROMACITIES
    from nxs.suite.schema_base import DeclarationError

    del block
    if value not in CHROMACITIES:
        raise DeclarationError(f"{where}: chromacity names the part on the camera's head, "
                               f"{' or '.join(CHROMACITIES)}, got {value!r}",
                               [f"{where}: {part}" for part in CHROMACITIES])
    return value


def host_pin(value, where: str, block) -> int:
    """A camera's `host_address` pin: an I²C address, read as the address pin reads it, by the reader the
    personality family registers for `ADDRESS` (`blocks.pin_reader`)."""
    return blocks.pin_reader(ADDRESS)(value, where, block)


def taken(graph, end) -> Optional[Tuple[str, ...]]:
    """The encodings every input drawn on the frames output at `end` takes, in the first one's order: what the
    frames law holds the output's stream to. None where no input drawn there states its encodings
    (`encodings_of`). `blocks.Refused` naming the output and each input's encodings where they share none
    (`unshared`), so an output never settles an empty list."""
    fed = graph.targets(*end)
    stated = [found[1] for target in fed if (found := encodings_of(graph, target))]
    if not stated:
        return None
    refused = unshared(graph, end, fed, None)
    if refused is not None:
        raise blocks.Refused(refused)

    return tuple(encoding for encoding in stated[0] if all(encoding in each for each in stated))


def settle(view) -> laws.Settled:
    """The family's settle law: `solve.settle`, then at each frames output of the root's consumers
    (`root_consumers.drawn`) what the inputs drawn there take (`taken`), as `ENCODING`. A consumer stands in
    no tree, so this is where its block reads what is drawn on its output. Each refusal of the solve offers
    only its ways out that compose on the root (`port.composing`), beside the other places its pass refused."""
    try:
        found = solve.settle(view)
    except blocks.Refused as refused:
        places = {each.where for each in (refused, *refused.also)}
        for each in (refused, *refused.also):
            each.alternatives = composing(view, each.alternatives, each.where, places - {each.where})
        raise
    outputs = {end: {ENCODING: list(stated)} for end in _consumers_outputs(view)
               if (stated := taken(view.graph, end)) is not None}

    return dataclasses.replace(found, attributes={**found.attributes, **outputs}) if outputs else found


def _consumers_outputs(view) -> List[Tuple[str, str]]:
    """The frames outputs of the root's consumers, each as its node and port."""
    return [(name, port.name) for name in root_consumers.drawn(view) for port in view.node(name).description.ports
            if port.type == PortType.FRAMES and port.direction == PortDirection.OUTPUT]


def runner_libraries() -> Iterator[Path]:
    """libnxs-pod, then libnxs-camera, each where the tool loads it from
    (`_libnxs_device`, `_libnxs_camera`); none it does not find."""
    for where in (_libnxs_device.library_path, _libnxs_camera.camera_library_path):
        try:
            yield where()
        except _libnxs.LibraryMissing:
            # A block of its runner then refuses at the image's load, naming the block and its runner.
            continue


laws.declaration(declared.follower_pair)
laws.declaration(declared.exposure_driver)
laws.declaration(declared.one_master)
laws.declaration(declared.streams_fit)
laws.declaration(declared.head_into_link)
laws.declaration(declared.pod_addressed)
laws.declaration(declared.separable_heads)
laws.declaration(declared.host_addressed)
laws.settle(settle)
laws.files(capture_file.files)
laws.scan(scan.scan)
laws.sweep(scan.sweep)
for library in runner_libraries():
    runners.library(library)
blocks.resolver(host, kept=False)
blocks.resolver(camera)
blocks.resolver(trigger_source)
blocks.pin(CHROMACITY, chromacity)
blocks.pin(HOST_ADDRESS, host_pin)
