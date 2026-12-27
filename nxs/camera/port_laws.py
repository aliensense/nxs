# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The interfaces a block's description publishes for the camera family's
laws to read: `PortLaws`, the laws of the block a camera connector takes,
`Served`, a camera that block may present, `Addresses`, where the owner
reaches a link's parts, `PortProbe`, its bus operations at scan time, and
`OwnerFacts`, what an owner of camera connectors offers, with
`OwnerPackage`, what a host package or a module gives `OwnerBlock`. Each
reads the root as `PortView` gives it, or a block's view as the options
hook gives it; a camera's own laws are the registry's (`nxs.camera.laws`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ContextManager, FrozenSet, Mapping, Optional, Protocol, Sequence, Tuple

from nxs.camera.facts import Facts, MipiContract
from nxs.compose import Program
from nxs.finding import Finding
from nxs.records.identity import IdentityHead
from nxs.records.ports import Port
from nxs.roots import Composed

# `PortView` reads `CameraLaws`, which the camera package imports before this module: the port laws'
# annotations name it as a string alone.
if TYPE_CHECKING:
    from nxs.camera.port import PortView


@dataclass(frozen=True)
class Addresses:
    """Where the owner reaches one link's parts on the port's bus: the
    link's source, its NXS Pod's door, its camera's door and its head. A
    part the link does not carry is None."""

    source: Optional[int] = None
    pod: Optional[int] = None
    camera: Optional[int] = None
    head: Optional[int] = None


@dataclass(frozen=True)
class Served:
    """One camera the block a connector takes may present while one boot
    table stands: its facts, and whether it extends the product's set
    (`extends`), facts installed into the store beside the product's."""

    facts: Facts
    extends: bool


class PortProbe(Protocol):
    """The bus operations of the block a camera connector takes, at scan
    time: tool writes on the port's bus, never an entry of an image."""

    def window(self, bus, link: str, address: int) -> ContextManager:
        """The window to link `link` opened on `bus` at the block's settled `address`, closed at exit."""

    def isolate(self, bus, link: str, address: int) -> ContextManager:
        """Every link but `link` held off on `bus` by the block at its settled `address`, yielding whether
        `link` locked alone; the links given back as it found them at exit, an exit by an exception too."""

    def listen(self, bus, link: str, address: int) -> ContextManager:
        """Link `link` at a serializer's strap defaults on `bus` by the block at its settled `address`, as a
        bring-up puts a link to listen, restored at exit. Optional: a block without it leaves the link as
        it runs."""

    def give_back(self, bus, address: int) -> Tuple[str, ...]:
        """The links an isolation on `bus` at the block's settled `address` held off and never gave back, as
        a run killed inside it leaves them, given back as it found them: the links that locked before it and
        do not lock now, () or None for none. Optional: a block without it gives nothing back."""

    def locked(self, bus, address: int) -> Mapping[str, Optional[bool]]:
        """Each link's lock on `bus` at the block's settled `address`, None where the part reports none."""

    def off(self, bus, address: int) -> Tuple[str, ...]:
        """The links the block at its settled `address` on `bus` runs off, as a bring-up of the other links
        leaves a link no declaration names. Optional: a block without it runs every link."""


class PortLaws(Protocol):
    """The laws the block a camera connector takes publishes in
    `description.laws`, each read with the root as `PortView` gives it.
    An NXS Hub pack implements them, and `nxs.camera.lone.LoneHead` for a
    connector that takes a head."""

    def links(self) -> Tuple[str, ...]:
        """Its link ports, in its order."""

    def refuse(self, port: PortView) -> None:
        """Refuse a shape its schedules do not bring up (`blocks.Refused`, naming the link)."""

    def modes(self, port: PortView) -> Mapping[str, str]:
        """The mode each camera with none declared runs, by link."""

    def lines(self, port: PortView) -> Mapping[str, int]:
        """The line each link's head runs beside the others, by link."""

    def rates(self, port: PortView) -> Mapping[str, int]:
        """The rate in mfps by link, 0 for a mode's own."""

    def range(self, port: PortView, link: str, mode: str) -> RateRange:
        """The free-run rates link `link`'s camera runs `mode` at on the port, from the lowest rate the
        host's frame gap row takes whole (`floor_row` naming the row). InfeasibleConfig or
        `blocks.Refused` where the laws run `mode` at no rate there."""

    def frame_lengths(self, port: PortView) -> Mapping[str, int]:
        """The frame length in lines by link, 0 where no rate law fixes the frame."""

    def pulsed(self, port: PortView) -> FrozenSet[str]:
        """The links whose head takes its pulse."""

    def channels(self, port: PortView) -> Mapping[str, int]:
        """Each link's virtual channel on the output `port.through` takes."""

    def addresses(self, port: PortView, link: str) -> Addresses:
        """Where the owner reaches link `link`'s source, NXS Pod door, camera door and head."""

    def stands_in(self, port: PortView) -> bool:
        """Whether a lost link of a pair of one kind takes the other's stream."""

    def caps(self, port: PortView, link: str) -> Mapping[str, Any]:
        """A viewer's caps of link `link`."""

    def probe(self) -> Optional[PortProbe]:
        """Its bus operations at scan time, None for none."""

    def serves(self, port: PortView) -> Tuple[Served, ...]:
        """The cameras the block may present while one boot table stands, in its order."""

    def lane_ceiling(self, lanes: int, mipi: MipiContract) -> Optional[float]:
        """Its lane law: the rate one stream of `mipi`'s geometry fills `lanes` lanes at, None where it has none."""

    def sync_rates(self, view: BlockView) -> SyncRates:
        """The whole rates frame sync runs the cameras of the port `view`'s block shapes at, from the
        lowest rate the host's frame gap row takes whole, and the laws' refusal where they run the
        cameras' modes at no rate. A port law that states none of its own answers with the port laws
        `view`'s block publishes (`description.laws`), which judge its cameras' laws; none where that
        block publishes no port laws of its own."""
        published = view.description.laws
        answer = getattr(type(published), "sync_rates", None)
        if answer is None or published is self:
            return SyncRates()
        return answer(published, view)


class OwnerFacts(Protocol):
    """What `description.laws` of an owner of camera connectors offers the
    family's laws: the bus a consumer's restart opens, the frame library,
    the format of a part and its formats in the camera's order, the
    host's encoder rows, the first frame's wait, and the lone start's
    facts. A link owner is the process that holds a link's capture session."""

    def bus(self, connector: str) -> Optional[str]:
        """The device a consumer's restart opens for `connector`, None for none."""

    def frames(self) -> Optional[Tuple[str, Optional[str]]]:
        """The frame library and its data directory, None for none."""

    def encoding(self, part: int) -> str:
        """The format the owner hands part `part` out in, a word of `encodings.ENCODINGS`."""

    def order(self, part: int) -> Tuple[str, ...]:
        """The formats the owner hands part `part` out in, in the camera's order, `encoding(part)` first."""

    def encoders(self) -> Tuple[Any, ...]:
        """The encoder rows of the owner's host (`nxs.host.encoders.EncoderRow`), in its order; none for none."""

    def restart_ms(self) -> Optional[int]:
        """The first frame's wait before a consumer restarts the output, None for none."""

    def starts_port_together(self) -> bool:
        """Whether the receiver starts a port's channels behind one closing of the output's gate."""

    def gate_settle_ms(self) -> Optional[int]:
        """The lanes' rest after the gate switches, in ms, on an owner that starts a port together;
        None on the others."""

    def needs_stand_in(self) -> bool:
        """Whether a lost link of a pair of one kind takes the other link's stream while it is down."""


class OwnerPackage(OwnerFacts, Protocol):
    """What a host package or an NXS Module gives `OwnerBlock`: its facts,
    whether this machine is that owner, its camera connectors, its rows and
    its programs. Compose places the program rows `program_names()` names.
    The members that run after compose take the root's `Composed`. A
    package offers one of two parts besides. A host package states its own
    description, `description()` read with no argument, and its connectors
    are laid over it. An NXS Module offers `identity`, `ports`, `pins` and
    `live` in its place (its identity, its ports beside its connectors', its
    pins and whether a device answers for it), which `OwnerBlock.describe`
    lays the description from. A package may name `capture_rows`, the
    suffixes of the connector rows its capture is judged by: a root of an
    owner that lacks one is refused naming each it lacks (`OwnerBlock.refuse`).
    It may answer `runs(node_type)`, whether it runs a node of that type
    that feeds a block of its root: such a node is a block of the root."""

    name: str

    def claims(self) -> bool:
        """Whether this machine is that owner (the block's `here()`)."""

    def connectors(self) -> Tuple[Any, ...]:
        """Each camera connector with its rows and its `streams_max`."""

    def rows(self) -> Mapping[str, int]:
        """Its own rows."""

    def program_names(self) -> Tuple[str, ...]:
        """The names of its programs, the rows `OwnerBlock.compose` places."""

    def programs(self, composed: Composed, view=None) -> Mapping[str, Program]:
        """Its programs by program row name, before and after the links, for the root `composed`, a root read
        back from a generation read through the generation's `view` (`generations.View`)."""

    def hold(self, composed: Composed) -> Any:
        """Its hold of the bus of the root `composed`, open, closed by the caller."""

    def masters(self) -> bool:
        """Whether it flashes an NXS Pod: False for an owner that masters no pod."""

    def booted(self, composed: Composed) -> Sequence[Finding]:
        """What this machine, as booted, lacks of the root `composed`; () where the boot holds it.
        It opens no hold."""

    def identity(self) -> IdentityHead:
        """The identity head its description carries: the compatible a declaration's type reads and
        the product it prints."""

    def ports(self) -> Tuple[Port, ...]:
        """Its ports beside its connectors and their members, in its own order."""

    def pins(self) -> Tuple[str, ...]:
        """The identity fields a declaration asserts on it."""

    def live(self) -> bool:
        """Whether its description is read from a device that answers: False for one the tool states
        from its records alone, whose rows a declaration holds until the device answers."""


# The timing laws and the options hook import the camera package, which imports this module, so
# each imports once the names it reads stand; the port laws' annotations resolve against them when
# they are read.
from nxs.camera.timing import RateRange, SyncRates  # noqa: E402
from nxs.suite.options import BlockView  # noqa: E402
