# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The NXS Module's block: the owner block over the module's facts, an `nxs.camera.OwnerPackage`.

The module's `mezz.i2c` takes the role of its end of a connection: the
module owns a root at `mezz` where that port feeds an NXS Hub's bus, and is
a device on a host's bus where the host feeds it (`OwnerBlock.name`). Its
executor runs the root's image, so no host is the module, holds its bus or
flashes its NXS Pods, and the module places no program of its own. A
trigger source drawn into its NXS Hub's mezzanine trigger is a block of its
root that the module runs (`runs`). It describes the module as its own
records do (`description_pod`): the
compatible every NXS device answers with, the whole port table, the
identity pins a live module takes, and no device read until one answers. A
module typed by its module personality gets the same block over the
description the personality's image gives the module (`ModuleFacts.running`).
A module no root reaches is brought to a generation by `converge`, through
the personality family's public module. A module on a host's USB that
serves the rows of its outputs is seeded by `nxs generate` with its
NXS Hub and the cable from the NXS Hub's `csi` output to the host
connector the rows fit (`seeded`). A root the module owns runs on the
module at the far end of the command's route (`ModuleBlock.deliver`): each
image the graph names, then the graph image, goes into the module's store,
and `ACTIVATE` runs the graph image's socket."""

from __future__ import annotations

import errno
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from nxs._generated_constants import NxsMap, Personality, VmStates
from nxs.camera import OwnerBlock, OwnerPackage, cable_connector, converge_held
from nxs.camera.described import Ways
from nxs.description import Description, ModuleKind
from nxs.personality import MODULE_PINS, NODE_ID, POD_COMPATIBLE, errno_name, exc_detail, pod_product, port_rows
from nxs.generations import View
from nxs.laws import Found
import nxs.personality.family as personality_family
from nxs.personality.records_device import MODULE_CAPTURE, MODULE_PORTS
from nxs.records.identity import IdentityHead
from nxs.records.outputs import decode_rows
from nxs.records.ports import Port

#: The bare NXS Module's type.
TYPE = "nxs-module"
#: The connector the NXS Hub's output joins, with its lanes and its stream places, one for each
#: virtual channel it captures: the receiver's `mezz_lanes` and `mezz_vcs`.
MEZZ, LANES, STREAMS = "mezz", 2, 2
#: The connector and its members as the module's records state them: its `mezz.i2c` a bus that takes
#: either end, so the module is a device where a host's bus feeds it and the master where it feeds a bus.
MEZZ_PORTS = tuple(port for port in MODULE_PORTS if port.name.split(".")[0] == MEZZ)
#: The module's other ports, in its records' order: the `csi` connector a head's adapter joins, its serial
#: link, its CAN bus, its USB port and the `i2c` bus a host masters.
OWN_PORTS = tuple(port for port in MODULE_PORTS if port not in MEZZ_PORTS)
#: The node types the module runs as blocks of a root it owns: the trigger source, whose pulse the
#: module's timer makes on its `mezz.trigger` line.
RUNS = ("trigger-source",)
#: The NXS Hub on the module's mezzanine, by its type, and its output a host's connector takes: its rows
#: `<output>_lanes` and `<output>_rate` settle the cable.
NXS_HUB, NXS_HUB_OUTPUT = "maxim,max96792a", "csi"
#: The format the module hands each part out in, by its `SensorPart` code.
ENCODINGS = {Personality.SensorPart.COLOUR: "rgb8", Personality.SensorPart.MONO: "mono8"}
#: How long a compose waits for the module's schedule to end, and how often it reads `VM_STATE` meanwhile: a
#: bring-up of two links runs for up to a minute on the module's own thread.
SCHEDULE_TIMEOUT_S, SCHEDULE_POLL_S = 120.0, 0.5
#: Where the module's log is read where the route carries none, as over I²C: its Cyphal diagnostic record.
LOG_HINT = "yakut sub 8184:uavcan.diagnostic.record.1.1 (the NXS Module's log names the step)"


@dataclass(frozen=True)
class Connector:
    """A camera connector the module states: its name, its lanes, its stream places, its rows and its
    ports."""

    name: str
    lanes: int
    streams_max: int
    rows: Tuple[Any, ...]
    ports: Tuple[Any, ...]


class ModuleFacts:
    """The NXS Module as an owner of camera connectors: one connector at its receiver's limits,
    no program, no pod it flashes, and no host it is."""

    name = TYPE
    #: The suffixes of the rows a mode at the `mezz` receiver is judged by, each `mezz_<suffix>`: the root's
    #: compose refuses a module that states none of them (`OwnerBlock.refuse`).
    capture_rows = MODULE_CAPTURE

    def bus(self, connector: str) -> Optional[str]:
        """None: no consumer on a host opens the module's bus."""
        del connector
        return None

    def frames(self) -> Optional[Tuple[str, Optional[str]]]:
        """None: no frame library on a host takes the module's streams."""
        return None

    def encoding(self, part: int) -> str:
        """The format the module hands part `part` out in, mono8 for a monochrome part, else rgb8."""
        return ENCODINGS.get(int(part), ENCODINGS[Personality.SensorPart.COLOUR])

    def order(self, part: int) -> Tuple[str, ...]:
        """The one format the module hands part `part` out in (`encoding`)."""
        return (self.encoding(part),)

    def encoders(self) -> Tuple[Any, ...]:
        """None: the module is no host, and states no encoder row."""
        return ()

    def restart_ms(self) -> Optional[int]:
        """None: no consumer on a host restarts the module's output."""
        return None

    def starts_port_together(self) -> bool:
        """False: the module starts each stream alone."""
        return False

    def gate_settle_ms(self) -> Optional[int]:
        """None, as on every owner that starts no port together."""
        return None

    def link_owner_depth(self) -> Optional[int]:
        """None: no link owner on a host opens a session of the module's."""
        return None

    def needs_stand_in(self) -> bool:
        """False: the module takes no stand-in."""
        return False

    def claims(self) -> bool:
        """False: no machine that runs the tool is the module."""
        return False

    def connectors(self) -> Tuple[Connector, ...]:
        """The `mezz` connector with the rows its records state of the receiver, its limits and its
        capture rows, and the module's own ports."""
        return (Connector(MEZZ, LANES, STREAMS, port_rows(), MEZZ_PORTS),)

    def rows(self) -> Mapping[str, int]:
        """None of its own beside the connector's."""
        return {}

    def runs(self, node_type: str) -> bool:
        """Whether the module runs a node of `node_type` that feeds a block of its root (`RUNS`)."""
        return node_type in RUNS

    def identity(self) -> IdentityHead:
        """The NXS device's compatible, printed as the NXS Module."""
        return IdentityHead(compatible=POD_COMPATIBLE, product=pod_product(ModuleKind.MODULE))

    def ports(self) -> Tuple[Port, ...]:
        """Its ports beside `mezz`: `csi` and its members, `serial`, `can`, `usb` and `i2c`."""
        return OWN_PORTS

    def pins(self) -> Tuple[str, ...]:
        """Its address, its serial and the firmware it runs, as a live NXS device's, and the node-ID it answers
        at on its serial link."""
        return MODULE_PINS

    def live(self) -> bool:
        """False: the tool states the module from its records until it answers."""
        return False

    def program_names(self) -> Tuple[str, ...]:
        """None: the module's executor runs the root's image alone."""
        return ()

    def programs(self, composed, view=None) -> Mapping[str, Any]:
        """None for any root, whatever the generation's view."""
        del composed, view
        return {}

    def hold(self, composed) -> None:
        """None: this machine holds no bus of a root the module owns."""
        del composed

    def loads_generation(self) -> bool:
        """False: the module runs the root images its store holds and reads no generation."""
        return False

    def masters(self) -> bool:
        """False: the module flashes no NXS Pod."""
        return False

    def masters_resources(self, composed) -> bool:
        """True: a root the module owns is a connector whose bus the module sources, so it masters
        the root's resources."""
        del composed
        return True

    def booted(self, composed) -> Sequence[Any]:
        """Nothing: no boot of this machine serves a root the module owns."""
        del composed
        return ()

    def running(self, personality: Description) -> OwnerBlock:
        """The module's block as it runs the module personality `personality`, the description its
        image gives the module: the module's block over these facts, described as `personality`."""
        return ModuleBlock(RunningFacts(personality))


def seeded(device: Any) -> Tuple[List[Found], List[str]]:
    """The module and its NXS Hub as a new declaration states them, from `device`, an NXS device on the host's
    USB that serves its output rows (`nxs.personality.generate_sweep.Described`): the module on the host's serial
    port, pinned at the node-ID it beats at, its `mezz` mastering the NXS Hub's bus, and the NXS Hub's output on
    the connector the rows fit (`nxs.camera.cable_connector`) at their lanes and lane rate, each named for that
    connector. None, with a line, where the rows hold no camera stream. `blocks.Refused` where no connector or
    several fit, its next step the declaration `device` names or this type's description."""
    fitted = cable_connector(decode_rows(device.outputs), device.owner, device.held, device.named, device.port,
                             Ways(device.declaration, TYPE))
    if fitted is None:
        return [], [f"{device.route.describe()}: serves no csi output row of a camera; no camera port is seeded "
                    f"from it"]
    connector = fitted.connector
    module, nxs_hub = f"{TYPE}-{connector}", f"nxs-hub-{connector}"
    rows = {f"{NXS_HUB_OUTPUT}_lanes": fitted.lanes, f"{NXS_HUB_OUTPUT}_rate": fitted.rate_mbps}
    joined = {f"{device.host}.{device.port}": (f"{module}.serial",), f"{module}.{MEZZ}.i2c": (f"{nxs_hub}.{MEZZ}.i2c",)}
    return ([Found(module, TYPE, {NODE_ID: device.route.node_id}, joined),
             Found(nxs_hub, NXS_HUB, rows, {f"{nxs_hub}.{NXS_HUB_OUTPUT}.csi": (f"{device.host}.{connector}.csi",)})],
            [f"{module} on {device.route.describe()} describes {fitted.streams} camera streams; its cable reaches "
             f"{device.host}.{connector}"])


class ModuleBlock(OwnerBlock):
    """The NXS Module's block: the owner block over the module's facts, which brings a module no root
    reaches to a generation."""

    @property
    def family(self) -> str:
        """The personality family, whose files law keeps the models the module's personalities run: the
        view of a generation `converge` is handed holds them, and the module's programs read none."""
        return personality_family.__name__

    #: The NXS Module `node`, the declaration's node that no root reaches, brought to the
    #: generation its view shows of it: its node-ID, its model, its personality and its rows over
    #: the route the declaration names, its firmware left as it runs.
    #: The family's one binding does it (`nxs.camera.converge_held`). 0, or a negative errno.
    converge = staticmethod(converge_held)
    #: The module and its NXS Hub a new declaration states of a module on the host's USB that serves the
    #: rows of its outputs, with the cable to the connector they fit (`seeded`).
    described = staticmethod(seeded)

    def deliver(self, owner: str, composed: Any, route: Any, say: Callable[[str], None]) -> int:
        """Run the root `composed`, which the module `owner` owns, on the module at the far end of `route`, the
        command line's route to it, each line said through `say`: each image the graph names, then the graph
        image, put into the module's store, and `ACTIVATE` of the socket the graph image lands in, its verdict
        read once `VM_STATE` leaves RUNNING (`_scheduled`). A module that runs a module personality runs it again
        once the schedule is up, since the schedule parks it (`_ran_again`). 0 where the schedule is up, else a
        negative errno: ENODEV where nothing answers on the route or the device there is no NXS Module."""
        from nxs.personality import open_device

        client = open_device(route)
        if client is None:
            say(f"{owner}: no answer on {route.describe()}")
            return -errno.ENODEV
        try:
            ended = _delivered(client, owner, composed, route, say)
            if ended != 0 or not isinstance(self._package, RunningFacts):
                return ended
            return _ran_again(client, owner, composed, route, say)
        finally:
            client.close()


class RunningFacts(ModuleFacts):
    """The NXS Module as it runs a module personality: the module's facts, its description the one
    the personality's image gives the module (`OwnerPackage.description`)."""

    def __init__(self, personality: Description) -> None:
        self._personality = personality

    def description(self) -> Description:
        """The module as the personality it runs describes it."""
        return self._personality


def _delivered(client: Any, owner: str, composed: Any, route: Any, say: Callable[[str], None]) -> int:
    """`ModuleBlock.deliver` over the module `client` reaches: 0 where the schedule is up, -ENODEV where the device
    answers as no NXS Module, -EIO where the schedule refused or a call to the device failed, the identity read
    included, its line said with the route's `describe` under it."""
    try:
        if (refused := _not_a_module(owner, client)) is not None:
            say(refused)
            return -errno.ENODEV
        return 0 if _scheduled(client, owner, composed, route, say) else -errno.EIO
    except (OSError, RuntimeError, TimeoutError) as failed:
        say(f"{composed.name}: the schedule on {owner} failed: {exc_detail(failed)}")
        say(f"  - {_command(route, 'describe')}")
        return -errno.EIO


def _ran_again(client: Any, owner: str, composed: Any, route: Any, say: Callable[[str], None]) -> int:
    """The module personality the module `client` reaches run again once the schedule of the root `composed` is up
    (`vm_run`), since the schedule parks it: 0, else -EIO with the call's failure and the route's `describe`."""
    try:
        client.vm_run()
    except (OSError, RuntimeError, TimeoutError) as failed:
        say(f"{composed.name}: up on {owner}, and {owner} does not run its personality again: {exc_detail(failed)}")
        say(f"  - {_command(route, 'describe')}")
        return -errno.EIO

    return 0


def _not_a_module(owner: str, client: Any) -> Optional[str]:
    """Why the device `client` reaches runs no schedule: it answers as another kind of NXS device. None for an
    NXS Module, and where the transport serves no kind (Cyphal), whose device refuses a schedule itself."""
    kind = client.read_module_kind()
    if kind is None or kind == NxsMap.ModuleKind.MODULE:
        return None
    word = NxsMap.ModuleKind._NAMES.get(kind, str(kind)).lower().replace("_", " ")

    return f"nodes.{owner}: the device on the route answers as a {word}, and a schedule runs on an NXS Module alone"


def _scheduled(client: Any, owner: str, composed: Any, route: Any, say: Callable[[str], None]) -> bool:
    """Whether the root `composed` is up on the module `client` reaches: each image its graph names put into the
    module's store, then its graph image, each in the socket the module picks (`store_image`), and `ACTIVATE` of
    the graph image's socket, which starts that root alone. A graph image the store holds whose last run ended 0
    (its socket RUNNING) is left as it runs."""
    from nxs.personality import store_image

    name = composed.name

    def said(line: str) -> None:
        say(f"{name}: {line}")

    for (file, _crc), data in sorted(composed.files.items()):
        socket, uploaded = store_image(client, data, said)
        if uploaded:
            said(f"{file} uploaded to {owner}'s {_socket_name(socket)} socket")
    socket, uploaded = store_image(client, composed.image, said)
    if not uploaded and getattr(client.read_socket(socket), "state", None) == NxsMap.SocketState.RUNNING:
        said(f"{owner} runs this graph image, left as it runs")
        return True
    if uploaded:
        said(f"graph image {len(composed.image)} B uploaded to {owner}'s {_socket_name(socket)} socket")
    client.activate(socket)

    return _verdict(client, owner, name, route, say)


def _verdict(client: Any, owner: str, name: str, route: Any, say: Callable[[str], None]) -> bool:
    """Whether the schedule of the root `name` an `ACTIVATE` started ended up: `VM_ERROR` read once `VM_STATE`
    leaves RUNNING, after the device log's lines the route carried, each indented. A refusal names its errno, then
    the route's `describe`, and the Cyphal log where the route carried no line."""
    if not _ended(client):
        say(f"{name}: the schedule on {owner} did not end within {SCHEDULE_TIMEOUT_S:.0f} s")
        return False
    logged = client.read_log()
    for line in logged:
        say(f"  {line}")
    code = client.read_error_code()
    if code == 0:
        say(f"{name}: up on {owner}")
        return True
    say(f"{name}: the schedule on {owner} refused: {errno_name(code)} ({code})")
    say(f"  - {_command(route, 'describe')}")
    if not logged:
        say(f"  - {LOG_HINT}")

    return False


def _ended(client: Any) -> bool:
    """Whether the module's `VM_STATE` left RUNNING within `SCHEDULE_TIMEOUT_S`, read every `SCHEDULE_POLL_S`."""
    deadline = time.monotonic() + SCHEDULE_TIMEOUT_S
    while client.read_vm_state() == VmStates.VmState.RUNNING:
        if time.monotonic() >= deadline:
            return False
        time.sleep(SCHEDULE_POLL_S)

    return True


def _command(route: Any, action: str) -> str:
    """The command line of `action` over `route`, as the operator types it."""
    if route.transport == "i2c":
        return f"nxs -t i2c -b {route.bus} -a {route.address:#04x} {action}"
    if route.transport == "cyphal-serial":
        return f"nxs -t cyphal-serial -p {route.port} {action}"

    return f"nxs -t cyphal-can -p {route.iface} --remote-node-id {route.node_id} {action}"


def _socket_name(socket: int) -> str:
    """A store socket's `StoreSocket` name, `IMAGE_0`."""
    return NxsMap.StoreSocket._NAMES.get(socket, str(socket))


#: The NXS Module's package, the facts its block is over.
FACTS: OwnerPackage = ModuleFacts()
#: The NXS Module's block.
BLOCK = ModuleBlock(FACTS)
