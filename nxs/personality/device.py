# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A device no root reaches brought to a generation (`converge_device`),
the program an NXS Pod's and an NXS Module's block call from `converge`,
read now (`status_device`), the program an NXS Pod's block calls from `status`,
frozen into the declaration (`freeze_device`), which it calls from `freeze`,
and its time push as a consumer row (`time_push`), which an NXS Pod's block
hands the holder from `resident`:
the device's convergence (`converge_pod`) over the firmware and the models
the generation keeps, read through the view its node is handed. The
generation's own copy of a build is flashed, never the installed one, and
a generation that keeps no build flashes no release. An NXS Module's block
delivers a root it owns through the client of the device at the far end of
a route (`open_device`) and an image put in that device's store
(`store_image`)."""

from __future__ import annotations

import contextlib
import errno
import zlib
from pathlib import PurePosixPath
from typing import Any, Callable, ContextManager, Dict, List, Mapping, Optional, Tuple

from nxs import description, discovery
from nxs._generated_constants import NxsMap
from nxs.personality import transports
from nxs.blocks import Frozen
from nxs.personality.client import DeviceRefused, save_removing_first, store_sockets
from nxs.personality._libnxs_cyphal import DEFAULT_BAUD, DEFAULT_CAN_MTU, HOST_NODE_ID
from nxs.consumers import Consumer
from nxs.image import MODEL_NAMES
from nxs.personality.converge import converge_pod
from nxs.personality.description_pod import whole_name
from nxs.image_program import load
from nxs.personality.records_model import Model
from nxs.personality.served_name import TypeUnread, names_personality, running_entry, stored
from nxs.personality.state import SuiteState
from nxs.personality.status import PodStatus, collect_status
from nxs.records.fields import RecordError
from nxs.records.identity import own_identity
from nxs.suite import default_state_path
from nxs.suite import write
from nxs.suite.schema import LinkSpec, PodSpec, SuiteConfig
from nxs.suite.views import declared_values, live_values, rows_drift

#: The folders of a generation the personality family's files law keeps a device's builds and models in.
FIRMWARE, MODELS = "firmware", "models"
#: The program of an NXS Pod's time push, and its row's name.
TIME_PUSH, TIME_ROW = "nxs-time-push", "time"
#: The node-ID a read beside the resident's time push takes on a CAN bus, where the push holds the host's: the
#: host's own less one, which no NXS Pod takes (they take 0 to 125).
BESIDE_NODE_ID = HOST_NODE_ID - 1


def converge_device(pod: PodSpec, view, say: Callable[[str], None], dry: bool,
                    seen: Optional[Dict[str, str]] = None, scheduled: bool = False,
                    within: Callable[[], ContextManager[None]] = contextlib.nullcontext) -> int:
    """The device `pod`, a declared NXS Pod or NXS Module, brought to the generation `view` shows of it
    over its first route that answers (`converge_pod`), its report said through `say` as the pods step
    prints it, and the state file it records in saved. `seen` holds the serial each earlier device of the
    run answered with, by serial. A device a root's schedule flashes is `scheduled`: a build that drifted
    from its pin is refused, and never flashed a second time. Its transfers alone run inside `within()`, the
    hold of the port's bus it stands on. 0, or -EIO where the device failed."""
    kept = sorted(path for name, path in view.files.items() if PurePosixPath(name).parts[0] == FIRMWARE)
    state = SuiteState.load(default_state_path())
    report = converge_pod(pod, state, dry_run=dry, opener=transports.open_client,
                          firmware_dir=str(kept[0].parent) if kept else "", personalities_dir=None,
                          seen_serials=seen, ran=scheduled, models=_models(pod, view),
                          builds=None if kept else {}, within=within)
    if not dry:
        saved(state, say)
    for line in report.lines():
        say(line)

    return 0 if report.ok else -errno.EIO


def status_device(pod: PodSpec, resident: bool = False) -> PodStatus:
    """What the device `pod`, a declared NXS Pod, reads now over its first route that
    answers (`collect_status`): its state, its personality and outputs, its firmware, its serial and
    calibration verdicts, and its drift judged against the state file. Under nxsd (`resident`) its time push
    holds the route it times the pod over: a CAN route is read at `BESIDE_NODE_ID`, and a pod timed over its
    serial port is not read, its row `held` with that route."""
    over = timed(pod) if resident else None
    if over is not None and over.transport == "cyphal-serial":
        return PodStatus(name=pod.name, link=over.describe(), held=True)
    beside = {"opener": beside_push} if resident else {}
    (row,) = collect_status(SuiteConfig(pods=[pod]), SuiteState.load(default_state_path()), **beside)

    return row


def freeze_device(pod: PodSpec, dry: bool = False) -> Frozen:
    """The device `pod`, a declared NXS Pod no root reaches, as `nxs generate --freeze` adopts it over its first
    route that answers: the live values of the click personality it runs into its click's node, and the pod's
    own declared rows at the values it serves into its node. Each value that changed is a line under
    `✓ <pod>: froze`, `would freeze` on a `dry` run, else the pod is `unchanged`. A pod that runs no
    personality of its panel, or another revision of one, or whose Click's type does not read, refuses the whole
    freeze in `✗ <pod>: failed` with the reason under it. A pod nothing answers on fails with that reason and
    refuses nothing."""
    try:
        panel = [(spec, discovery.compiled_click(spec.personality, spec.config)) for spec in pod.sensors]
    except Exception as exc:        # noqa: BLE001 (why the declared panel does not compile is the pod's reason)
        return _failed(pod, str(exc) or type(exc).__name__)
    client = answering(pod)
    if client is None:
        return _failed(pod, f"no response on {' or '.join(route.describe() for route in pod.links)}", refuses=False)
    with contextlib.closing(client):
        try:
            runs = running_entry(client, panel)
        except TypeUnread as unread:
            return _failed(pod, str(unread))
        refusal = _unfrozen(client, runs)
        if refusal is not None:
            return _failed(pod, refusal)
        lines, rows = _panel_frozen(client, runs)
        drift = _served_drift(pod, client)

    return _frozen(pod, lines, rows, drift, dry)


def _panel_frozen(client, runs: Tuple[Any, Any]) -> Tuple[List[str], Dict[str, Dict[str, Any]]]:
    """The live values of the click personality `client` runs, `runs` its declared click and its compiled
    personality, into its click's node: a line for each value that changed, and the node's values where one
    did."""
    spec, compiled = runs
    live = _shown(spec.personality, live_values(client.read_capabilities(), compiled))
    desired = _shown(spec.personality, declared_values(compiled))
    lines = [f"{name}: {desired[name]}→{live[name]}" for name in sorted(desired) if desired[name] != live[name]]

    return lines, {spec.node: live} if lines and spec.node else {}


def _served_drift(pod: PodSpec, client) -> Dict[str, Tuple[int, int]]:
    """The pod's own declared rows it serves at another value, by name: (declared, served)."""
    return {name: values for name, values in sorted((rows_drift(pod, client) or {}).items())
            if values[1] is not None}


def _frozen(pod: PodSpec, lines: List[str], rows: Dict[str, Dict[str, Any]], drift: Mapping[str, Tuple[int, int]],
            dry: bool) -> Frozen:
    """The freeze of `pod`: its panel's `lines` and `rows`, then its own rows at the values it serves."""
    lines = [*lines, *(f"{name}: {want}→{served}" for name, (want, served) in drift.items())]
    if drift:
        rows[pod.name] = {name: served for name, (_want, served) in drift.items()}
    verb = "unchanged" if not lines else "would freeze" if dry else "froze"

    return Frozen((f"✓ {pod.name}: {verb}", *(f"    {line}" for line in lines)), rows=rows)


def _failed(pod: PodSpec, reason: str, refuses: bool = True) -> Frozen:
    """The freeze of `pod` that failed for `reason`, refusing the whole freeze where `refuses`."""
    return Frozen((f"✗ {pod.name}: failed", f"    {reason}"), ok=False, refuses=refuses)


def answering(pod: PodSpec, opener=None):
    """The client of `pod`'s first route that answers a probe, in declared order, opened by `opener`
    (`open_device`); None where none answers."""
    return next((client for route in pod.links if (client := open_device(route, opener)) is not None), None)


def open_device(route: LinkSpec, opener=None):
    """The client of the device at the far end of `route`, once it answers a probe; None where the route does
    not open or nothing answers there. `opener` opens it, `transports.open_client` where None. The caller closes it."""
    try:
        client = (opener or transports.open_client)(route.transport, **route.client_kwargs())
    except (OSError, ValueError, RuntimeError):
        return None
    if client.probe():
        return client
    client.close()

    return None


def store_image(client, image: bytes, say: Callable[[str], None]) -> Tuple[int, bool]:
    """Put `image` in the store of the device `client` reaches, in the socket the device picks for it (the map's
    `SAVE`): the socket that holds it, and whether it was uploaded. An image a socket holds by its model and its
    CRC-32 is not uploaded again. The store writes a replacement beside the image it replaces, and where it has
    no room for both the old image goes first (`save_removing_first`), its line said through `say`. A socket that
    may hold another image is never emptied, and the refusal names it (`_no_room`). DeviceRefused for any other
    refusal of the save, RuntimeError where no socket holds the image after it."""
    held = _holding(client, image)
    if held is not None:
        return held, False
    own = load(image)
    replaced, unsure = _replaced(client, own)
    client.upload_image(image)
    try:
        client.save()
    except DeviceRefused as refused:
        if refused.code == errno.ENOSPC and unsure and not replaced:
            raise DeviceRefused(refused.code, _no_room(unsure, own.name)) from refused
        if refused.code != errno.ENOSPC or len(replaced) != 1:
            raise
        save_removing_first(client, replaced[0], say)
    landed = _holding(client, image)
    if landed is None:
        raise RuntimeError(f"the store holds no {own.name} after its save")

    return landed, True


def _replaced(client, own) -> Tuple[List[int], Dict[int, str]]:
    """The store sockets that hold the image of its model and name the loaded image `own` replaces, then the name
    of each that may hold it or another image of the same first `SHOWN` letters. A route that serves whole names
    leaves none of those. Over I²C the type of an image that runs says which one it is, and nothing says it of
    another."""
    certain: List[int] = []
    unsure: Dict[int, str] = {}
    for socket, info in store_sockets(client)[0].items():
        if info.model != MODEL_NAMES.get(own.model) or not names_personality(info.name, own.name):
            continue
        entry = stored(client, socket, info.name)
        if entry.names(own.name, _type_of(own)):
            certain.append(socket)
        elif entry.cut and not entry.type:
            unsure[socket] = info.name

    return certain, unsure


def _type_of(image) -> str:
    """The type the loaded `image` names in its `IDENTITY` record, "" where it names none, as a graph image does."""
    try:
        return own_identity(image.trailer).compatible
    except RecordError:
        return ""


def _no_room(unsure: Mapping[int, str], name: str) -> str:
    """The refusal of a save of the image `name` where the sockets `unsure` may hold the one it replaces: each
    socket, and the compose over the route that serves whole names, whose save empties the right one."""
    held = " and ".join(f"{shown} in the {NxsMap.StoreSocket._NAMES[socket]} socket"
                        for socket, shown in unsure.items())

    return (f"no room: {held} may be another image of a longer name, which I²C cuts — "
            f"nxs -t cyphal-serial -p <port> compose empties it where it is an older {name}")


def _holding(client, image: bytes) -> Optional[int]:
    """The store socket whose directory entry names the model of `image` and whose CRC-32 is the image's, None
    for none. A stored image that does not run serves no trailer, so the entry and its CRC-32 are what the store
    says of it."""
    model, crc = MODEL_NAMES.get(load(image).model), zlib.crc32(image)

    return next((socket for socket, info in store_sockets(client)[0].items()
                 if info.crc == crc and info.model == model), None)


def _unfrozen(client, runs: Optional[Tuple[Any, Any]]) -> Optional[str]:
    """Why the NXS Pod `client` reaches cannot be frozen into its declaration, `runs` the declared click it runs
    with its compiled personality: it runs nothing, a personality its panel does not name, or a revision of
    it that serves another parameter set. None where it can."""
    if runs is None:
        active = whole_name(client)
        if not active:
            return "no active personality to freeze"
        return (f"active personality {active} is not declared for this NXS Pod — declare it in the declaration "
                f"(or redeploy with `nxs compose`) before freezing")
    compiled = runs[1]
    live, desired = live_values(client.read_capabilities(), compiled), declared_values(compiled)
    if set(live) == set(desired):
        return None
    detail = [f"{side}: {', '.join(names)}" for side, names in (("device-only", sorted(set(live) - set(desired))),
                                                                  ("host-only", sorted(set(desired) - set(live))))
              if names]

    return (f"device parameter set does not match the compiled {compiled.name} personality ({'; '.join(detail)}) "
            f"— the NXS Pod runs a different personality revision; redeploy with `nxs compose` before freezing")


def _shown(personality: str, values: Mapping[str, Any]) -> Dict[str, Any]:
    """A click's values as its declaration writes them, by parameter name (`write.token`); a value of a row its
    description does not have, or of a personality nothing describes, as it is."""
    try:
        block = description.of_type(personality)
    except (description.UnknownType, description.DescriptionError):
        return dict(values)
    out = {}
    for name, raw in values.items():
        try:
            out[name] = write.token(block.row(name), int(raw))
        except (KeyError, TypeError, ValueError):
            out[name] = raw
    return out


def beside_push(transport: str, **kwargs):
    """The client of one route of a pod, opened beside the resident's time push: at `BESIDE_NODE_ID` on CAN."""
    own = {"local_node_id": BESIDE_NODE_ID} if transport == "cyphal-can" else {}

    return transports.open_client(transport, **kwargs, **own)


def timed(pod: PodSpec):
    """The Cyphal route `pod`'s time push runs over, its first; None for a pod with none."""
    return next((route for route in pod.links if route.transport in ("cyphal-can", "cyphal-serial")), None)


def time_push(pod: PodSpec) -> Tuple[Consumer, ...]:
    """The consumer row of the time push of `pod`, a declared NXS Pod no root reaches: `nxs-time-push` over
    its first Cyphal route, at the host's node-ID and the tool's CAN payload and serial baud, else over its
    first I²C route with a bus, at its address, each round under the bus's lock. None for a pod with neither."""
    route = timed(pod)
    if route is not None:
        opened = (("--can", str(route.iface), "--mtu", str(DEFAULT_CAN_MTU)) if route.transport == "cyphal-can"
                  else ("--serial", str(route.port), "--baud", str(route.baud or DEFAULT_BAUD)))
        ids = ("--local", str(HOST_NODE_ID), "--remote", str(route.node_id))
        return (Consumer(TIME_ROW, (TIME_PUSH, *opened, *ids)),)
    for route in pod.links:
        if route.transport == "i2c" and route.bus:
            return (Consumer(TIME_ROW, (TIME_PUSH, "--i2c", str(route.bus), "--addr", f"0x{route.address:02X}")),)
    return ()


def _models(pod: PodSpec, view) -> List[Dict[str, str]]:
    """Each model a personality on `pod`'s socket runs, by its name, its SHA-256 and the file of its
    bytes `view` keeps; a model the generation keeps no bytes of is left out, and so is a personality
    that does not load, which the device's convergence refuses with its panel."""
    out = []
    for sensor in pod.sensors:
        try:
            model = getattr(discovery.load_click_personality(sensor.personality), "MODEL", None)
        except Exception:       # noqa: BLE001 (the convergence names a personality that does not load)
            continue
        path = view.files.get(f"{MODELS}/{model.name}-{model.sha256}") if isinstance(model, Model) else None
        if path is not None:
            out.append({"name": str(model.name), "sha256": model.sha256, "path": str(path)})
    return out


def saved(state: SuiteState, say: Callable[[str], None]) -> None:
    """The state file `state` written where a device recorded something; a write that fails is said through
    `say`, since the device converged and the next compose records its serial again."""
    try:
        state.save()
    except OSError as e:
        say(f"could not persist suite state to {state.path} ({e}); the next compose records the serials again")
