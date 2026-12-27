"""The commands addressed at one NXS pod: what it is, what it runs, and what it takes."""

import os
import sys
import time
from typing import Optional

from nxs._generated_constants import CyphalDefaults, NxsMap, RunnerStates
from nxs.personality.client import (
    ERRNO_EBUSY, DeviceRefused, op_error_name,
    SupportsBitTiming, SupportsCameraRun, SupportsCanTermination, SupportsCommissioning,
    SupportsIdentify, SupportsRecovery)
from nxs import description
from nxs.personality import description_pod
from nxs.personality.description_pod import whole_name
from nxs.personality import params as device_params
from nxs import probe_words
from nxs.personality import pod_status
from nxs.personality.pod_probe import probe_failed_fact, probe_verdict, verdict_fact
from nxs.personality.dsl.fields import SEMANTIC_NAMES
from nxs.personality.faults import print_faults
from nxs.personality.click_facts import sample_width
from nxs.personality.stream_cli import warn_parameters_unread
from nxs.term import status_line


def describe_target(args) -> str:
    """The command's target in the link vocabulary (`i2c /dev/i2c-9@0x30`,
    `can can0 node 125`, `serial /dev/ttyUSB0`)."""
    if args.transport == 'i2c':
        return f"i2c {args.bus}@0x{args.addr:02X}"
    if args.transport == 'cyphal-can':
        node = (args.remote_node_id if args.remote_node_id is not None
                else CyphalDefaults.DEFAULT_NODE_ID)
        return f"can {args.port or 'can0'} node {node}"
    if args.transport == 'cyphal-serial':
        return f"serial {args.port}"
    return args.transport

def _target_flags(args) -> str:
    """What addresses this command's pod on a command line the refusal hands
    back: its node's name (`nxs-pod-cam0-a`), else the flags
    (`-t i2c -b /dev/i2c-9 -a 0x30`)."""
    pod = getattr(args, 'pod', None)
    if pod:
        return str(pod)
    if args.transport == 'i2c':
        return f"-t i2c -b {args.bus} -a 0x{args.addr:02X}"
    if args.transport == 'cyphal-can':
        node = (args.remote_node_id if args.remote_node_id is not None
                else CyphalDefaults.DEFAULT_NODE_ID)
        return f"-t cyphal-can -p {args.port or 'can0'} --remote-node-id {node}"
    return f"-t {args.transport} -p {args.port}"

def _unanswered(t, args):
    """The refusal for a declared pod, named by its node, that does not
    answer at a camera link's alias: the root and the link it rides (its
    node where it rides none), its address and bus, then the next command. A port that is not up has no alias mapped, and `nxs
    compose` brings it up; a port that is up reads its pods in `nxs describe
    <port>`. None for any other address, the pod's own included, which
    answers whatever the port's state, and for a release 1.2 NXS Pod's
    camera door (`wrong_door`): `t` refuses it. The port is up where its
    root's Context holds a verdict of a running root, up or degraded."""
    from nxs import _libnxs_context as context
    from nxs.camera.pod_source import NATIVE_POD_ADDR, wrong_door
    from nxs.personality.personality_cli import pod_place

    where = pod_place(args)
    if where is None or args.addr == NATIVE_POD_ADDR or wrong_door(t):
        return None
    port = where.root
    fact = f"{port}/{where.link or where.node}: no NXS Pod answers at 0x{args.addr:02X} on {args.bus}"
    if context.read(port).verdict not in (context.Verdict.UP, context.Verdict.DEGRADED):
        return f"{fact}, and the port is not up\n  - nxs compose"
    return f"{fact}\n  - nxs describe {port}"

def _probe_detail(t) -> str:
    """The trailing reason suffix when the transport knows why the probe found
    nothing; empty when it does not."""
    getter = getattr(t, "probe_failure_detail", None)
    detail = getter() if getter is not None else None
    return f" — {detail}" if detail else ""

# A restarted Cyphal node reuses its transfer-IDs from zero, and the device
# drops a repeat seen inside libcanard's 2 s timeout, so two nxs runs closer
# than that on one host node-ID read as an absent node.
TID_COLLISION_HINT = (
    "If another nxs command finished less than ~2 s ago, the device may have "
    "discarded this one as a repeated transfer-ID — leave more than 2 s "
    "between commands.")

#: What holds an I²C pod by its `SESSION` cell, as `describe` names it.
_SESSIONS = {NxsMap.Session.UPLOAD: "personality upload", NxsMap.Session.DFU: "firmware push",
             NxsMap.Session.PROCEDURE: "calibration procedure", NxsMap.Session.FILE: "file load"}

def _running_line(name: str, runs_stored: bool, runner_state: int) -> str:
    """The personality the NXS Pod says it runs: the one a store socket
    holds, else, while the runner holds one, an image loaded into RAM, which
    no socket holds; `(none)` for none."""
    if not runs_stored and runner_state != RunnerStates.RunnerState.NO_DRIVER:
        return f"{name or 'an unnamed image'} (loaded into RAM; no socket holds it)"
    return name or "(none)"


def _store_line(infos: dict, stale: list) -> str:
    """The `Store:` value of an addressed status: each socket that holds an
    image, by its `StoreSocket` name, and the image's name."""
    names = NxsMap.StoreSocket._NAMES
    held = [f"{names.get(s, s)} {info.name}" for s, info in sorted(infos.items())]
    held += [f"{names.get(s, s)} an image of another format version" for s in stale]
    return ", ".join(held) or "empty"

def _not_found_hint(args) -> str:
    """The transfer-ID collision note, on Cyphal/CAN only: the deduplication
    lives in libcanard's RX subscriptions, which the serial node does not
    keep, and I²C carries no transfer-IDs."""
    return (f"\n  {TID_COLLISION_HINT}"
            if getattr(args, "transport", "") == "cyphal-can" else "")

def _upload_and_run(t, img):
    from nxs.personality.pod_probe import settled_runner
    from nxs.time_sync import run_driver

    t.upload_image(img)
    # Store and sensor probe finish asynchronously after RUN; the runner state
    # separates "up" from "loaded but the sensor never answered". A later
    # attempt that passed holds PROBE_FAILED until its first sample, so that
    # state is read again on the settle bound.
    state = RunnerStates.RunnerState
    settled = run_driver(t)
    if settled == state.PROBE_FAILED:
        settled, _verdict = settled_runner(t)
    if settled == state.MEASURING:
        print("Uploaded and running.")
        return 0
    if settled == state.PROBE_FAILED:
        fact, step = probe_failed_fact(t)
        print(f"Uploaded, but {fact} — {step}.", file=sys.stderr)
        return 1
    print(f"Uploaded, but the personality did not come up (runner is "
          f"{state._NAMES.get(settled, settled)}) — check the device log.",
          file=sys.stderr)
    return 1

def cmd_upload(t, args):
    """`nxs <pod> run upload`: compile and land a personality of either kind."""
    from nxs.personality.personality_cli import cmd_upload as upload
    return upload(t, args)

def _format_allowed(p) -> str:
    """A parameter's allowed values for display: `lo..hi` for a range,
    `[a, b, c]` for an enum set."""
    vals = p['values']
    if p.get('type') == 'range' and len(vals) >= 2:
        return f"{vals[0]}..{vals[-1]}"
    return '[' + ', '.join(str(v) for v in vals) + ']'

def cmd_caps(t, args):
    """The personality the pod runs and its parameters at their current
    values, the second half of `nxs describe <pod>`. A pod that runs none
    is a state the description names, not a failure. An image loaded into
    RAM whose name this host keeps no record of serves its parameters as
    any other (`running_personality`)."""
    from nxs.personality.status import running_personality

    name = running_personality(t)
    if not name:
        print("No personality loaded.")
        return 0

    print(f"Personality: {name}")
    caps = t.read_capabilities()
    if not caps:
        print("  (no parameters)")
        return 0

    _print_parameters(caps)
    return 0

def _print_parameters(caps) -> None:
    """Each tunable parameter on a line of its own, then the fixed ones on one line. Single-value enums are
    compile-time fixed (e.g. `bus` on a SPI-only chip); they are listed apart from what `describe` shows as
    runtime-tunable."""
    tunable = [p for p in caps if _tunable(p)]
    fixed = [p for p in caps if not _tunable(p)]

    if not tunable:
        print("  (no tunable parameters)")
    for p in tunable:
        print(_parameter_line(p))

    if fixed:
        summary = ', '.join(f"{p['name']}={p['current']}" for p in fixed)
        print(f"  fixed: {summary}")

def _tunable(p) -> bool:
    """Whether a parameter admits more than one value, so a run can set it."""
    return len(p.get('values') or []) > 1

def _parameter_line(p) -> str:
    """A tunable parameter's line: its allowed values, its current and default values, its unit, and `[apply]`
    for one of kind `apply`."""
    applies = "  [apply]" if p.get('kind') == 'apply' else ""
    unit = f"  unit={p['unit']}" if p['unit'] else ""

    return (f"  {p['name']}: {_format_allowed(p)}  "
            f"current={p['current']}  default={p['default']}{unit}{applies}")

def pod_report(t) -> Optional[dict]:
    """The pod's own fields in its `node` document: its identity, the
    personality it runs and its parameters at their current values, each
    with what it admits (`_parameters`); None where the pod does not
    answer."""
    if not t.probe():
        return None
    serial = t.read_serial()
    report = {"serial": serial.hex() if serial and any(serial) else None,
              "firmware": t.read_fw_version() or None,
              "personality": whole_name(t) or None}
    report.update(_parameters(t))
    return report

def _parameters(t) -> dict:
    """The document's `parameters`, read once. The runner's state is read
    first: one parked in PROBE_FAILED serves no parameter, so none is read
    and the key is left out, as `cmd_describe` reads none."""
    if t.read_runner_state() == RunnerStates.RunnerState.PROBE_FAILED:
        return {}
    return {"parameters": [{"name": p["name"], "current": p["current"], "default": p["default"],
                            "unit": p.get("unit") or "", "values": _format_allowed(p)}
                           for p in (t.read_capabilities() or [])]}

def report_status(report: Optional[dict], t) -> int:
    """The exit status of `nxs describe <pod> --json` by `cmd_describe`'s
    rule: 1 where the pod answers and its report carries no parameters,
    which a runner parked in PROBE_FAILED leaves out (`_parameters`), unless
    no Click answers in its socket (`_click_absent`), or where its head
    failed its last configure (`pod_source.head_verdict`)."""
    if report is None:
        return 0
    from nxs.camera.pod_source import head_verdict

    unread = "parameters" not in report and not _click_absent(probe_verdict(t))
    return 1 if unread or _head_failed(head_verdict(t)) else 0


def _no_parameter(t, name: str) -> int:
    """The refusal for a name neither family carries: the personality's
    parameters and the device's, one line each. A pod that answers no
    parameter at all is not refusing the name: no personality runs on it,
    or the one that runs is coming up, and the read is worth another try."""
    caps = t.read_capabilities() or []
    if not caps:
        running = whole_name(t)
        print((f"the personality {running} answers no parameters yet, so none named {name}: "
               f"it is coming up\n  - try again\n  - nxs describe" if running else
               f"no personality runs on the NXS Pod, so none named {name}\n  - nxs compose"),
              file=sys.stderr)
        return 1
    print(f"no parameter {name}", file=sys.stderr)
    for p in caps:
        if len(p.get('values') or []) > 1:
            print(f"  - {p['name']}: {_format_allowed(p)}", file=sys.stderr)
    for p in device_params.PARAMS:
        print(f"  - {p.name}: {p.values}", file=sys.stderr)
    return 1

def cmd_set(t, args):
    """`nxs <pod> set <name>=<value>`: the device's parameter, else the personality's.
    A commit the pod's committer refused says so, with its step (`_commit_refusal`).
    A declared pod named by the command gets its suite-managed note once a write
    landed (`note_named_change`): a refused set changed nothing `compose` reverts."""
    from nxs.suite.nodes import note_named_change

    try:
        if _is_device_param(args.param):
            print(device_params.write(t, args.param, args.value))
            rc = 0
        else:
            rc = _set_personality(t, args)
        if rc == 0:
            note_named_change(args, t)
        return rc
    except (OSError, RuntimeError, device_params.ParamError) as e:
        refused = _commit_refusal(args, e)
        if refused is None and not isinstance(e, device_params.ParamError):
            raise
        line = str(e) if refused is None else f"{args.param}: {refused}"
        print(f"nxs set: {line}", file=sys.stderr)
        return 1

def _commit_refusal(args, exc: Exception) -> Optional[str]:
    """The line and step of a set whose commit the pod's committer refused: the kernel
    door driver's refusal, or a door that read BUSY, whose step reads the port the pod
    rides (else the pod). None for any other failure."""
    from nxs.personality._libnxs_map import driver_refusal
    from nxs.personality.personality_cli import pod_place

    cause = exc.__cause__ if isinstance(exc, device_params.ParamError) else exc
    if isinstance(cause, DeviceRefused) and cause.code == ERRNO_EBUSY:
        where = pod_place(args)
        describe = f"describe {where.root}" if where is not None else f"{_target_flags(args)} describe"
        return f"{cause}\n  - nxs {describe}"
    if isinstance(cause, OSError) and cause.errno is not None:
        return driver_refusal(-cause.errno, "the NXS Pod")
    return None

def _set_personality(t, args) -> int:
    """The personality's parameter set to a value its row takes, then the
    value before and after."""
    try:
        p = t.get_param(args.param)
    except KeyError:
        return _no_parameter(t, args.param)
    value = _personality_value(t, args)
    if value is None:
        print(f"nxs set: {args.param} takes an integer or a name its parameter gives a value, "
              f"not {args.value!r}", file=sys.stderr)
        return 1
    ranged = p.get('type') == 'range' and len(p['values']) >= 2
    if not (p['values'][0] <= value <= p['values'][-1] if ranged else value in p['values']):
        print(f"nxs set: {value} is outside {args.param}'s values {_format_allowed(p)}", file=sys.stderr)
        return 1

    old = p['current']
    streamed = pod_status.streams(t)
    try:
        t.set_param(args.param, value)
    except DeviceRefused as e:
        if not pod_status.said_stopped(t, args, value, streamed, e, _target_flags(args)):
            raise
        return 1
    time.sleep(0.3)
    new = t.get_param(args.param)['current']
    print(f"{args.param}: {old} → {new}")
    return 0

def _personality_value(t, args) -> Optional[int]:
    """The value asked, an integer or a name the parameter's row gives a value; None for neither."""
    try:
        return int(args.value, 0)
    except ValueError:
        row = description_pod.running_row(t, args.param)
    try:
        return description.parse(row, args.value) if row is not None else None
    except description.DescriptionError:
        return None

def _is_device_param(name: str) -> bool:
    """Whether `name` is a device parameter's, `decimation.<subject>`
    included."""
    return name.partition(".")[0] in device_params.names()


def _print_outputs(t, _name: str) -> None:
    """The output fields the loaded personality emits, under `describe`, as
    the pod serves them. A pod serves none while it loads a personality or
    after a failed probe, and `describe` decodes none for it, so it reads
    no parameter here (`cmd_describe` reads them once)."""
    outs = t.read_outputs()
    if not outs:
        print("  Outputs:      none")
        return
    total = sample_width(outs)
    per_sample = ("variable per sample" if total is None
                  else f"{total} byte(s) per sample")
    print(f"  Outputs:      {len(outs)} field(s), {per_sample}")
    print(f"    {'#':>2s}  {'name':<12s}  {'type':<7s}  {'order':<6s}  "
          f"{'semantic':<11s}  {'scale':>12s}  {'offset':>10s}  unit")
    for o in outs:
        sem = SEMANTIC_NAMES.get(o.get('semantic', 0),
                                 f"sem{o.get('semantic', 0)}")
        print(f"    {o['idx']:>2d}  {o['name']:<12s}  {o['type']:<7s}  "
              f"{o['byte_order']:<6s}  {sem:<11s}  {o['scale']:>12.6g}  "
              f"{o['offset']:>10.4g}  {o['unit']}")

def _camera_line(t):
    """The `Camera:` value of an addressed status: the cam personality the
    pod runs and what the pod door says, its state with the mode in
    effect or the errno of a fault. Where none runs, the one the store holds
    as its directory entry names it, else `(none)`.
    None on a wire that serves no camera run, or when the store cannot be
    read; an unreadable CAMERA socket is named."""
    from nxs.camera import pod_source

    if not isinstance(t, SupportsCameraRun):
        return None
    try:
        found = pod_source.read_pod_personality(t)
        if found is None:
            stored = pod_source.stored_pod_personalities(t)
            return pod_source.stored_text(*stored[0]) if stored else "(none)"
        door = pod_source.door_state(t)
    except pod_source.UnreadableSocket as exc:
        return str(exc)
    except (OSError, RuntimeError, ValueError):
        return None
    return f"{found.name} ({pod_source.door_text(*door)})"

def _earlier_interface(t) -> Optional[int]:
    """The release of the earlier host interface the pod serves, which this
    tool reads no further than its version: `nxs compose` upgrades it. None
    for any other pod."""
    from nxs.version import is_earlier_interface

    try:
        release = getattr(t, "release", lambda: None)()
    except (OSError, RuntimeError, NotImplementedError):
        return None
    return release if release is not None and is_earlier_interface(release) else None

def _status_answers(t, args) -> bool:
    """Whether the addressed pod answers its probe and serves an interface
    this tool reads; the refusal printed where it does not."""
    ok = t.probe()
    if not ok:
        print(f"NXS Pod @ {describe_target(args)}: NOT FOUND{_probe_detail(t)}"
              f"{_not_found_hint(args)}")
        return False
    if (earlier := _earlier_interface(t)) is not None:
        from nxs.version import earlier_interface_text
        print(f"NXS Pod @ {describe_target(args)}: host interface of {earlier_interface_text(earlier)}; "
              f"nxs compose upgrades it")
        return False
    return True

def cmd_status(t, args):
    if not _status_answers(t, args):
        return 1

    status = t.read_status()
    state = t.read_vm_state()
    error = t.read_error_code()
    count = t.read_sample_count()
    name = whole_name(t)
    runner_state = t.read_runner_state()
    probe_retries = t.read_probe_retries()
    serial = t.read_serial()
    fw = t.read_fw_version()

    runner_str = RunnerStates.RunnerState._NAMES.get(runner_state, f"?({runner_state})")
    i2c_str, held, sockets, runs_stored = pod_status.peek_store(t)
    store = _store_line(*sockets) if sockets is not None else None
    session = getattr(t, "read_session", lambda: None)()
    held = _SESSIONS.get(session, held)

    print(f"NXS Pod @ {describe_target(args)}")
    pod_status.print_identity(serial, fw)
    print(f"  Personality:  {_running_line(name, runs_stored, runner_state)}")
    print(f"  VM:           {pod_status.vm_text(status, state)}")
    print(f"  Runner:       {runner_str}  retries={probe_retries}")
    if i2c_str:
        print(f"  mikroBUS I²C: {i2c_str}")
    camera = _camera_line(t)
    if camera is not None:
        print(f"  Camera:       {camera}")
    pod_status.print_session(held, store)
    pod_status.print_schedule(t)
    print(f"  Samples:      {count}")
    pod_status.print_time_sync(t)
    print_faults(t)
    if error:
        print(f"  Error:        {op_error_name(error)}")
    if name:
        _print_outputs(t, name)
    return 0

def cmd_describe(t, args) -> int:
    """`nxs describe <nxs-pod>`: its table, then the personality it runs and
    its parameters, then the head's fact where its last configure failed
    its probe, which exits 1. The runner's state is read before any
    parameter. For a runner in PROBE_FAILED no parameter is read, so the
    Click's fact takes their place. An absent Click is a state the report
    states, exit 0 (`_click_absent`); a Click that answers and fails exits 1.
    Otherwise the parameters are read once, and a read that fails is said in
    one warning and exits 1."""
    rc = cmd_status(t, args)
    if rc != 0:
        return rc
    if t.read_runner_state() == RunnerStates.RunnerState.PROBE_FAILED:
        verdict = probe_verdict(t)
        print(_click_fails_its_probe(t, args, verdict))
        rc = 0 if _click_absent(verdict) else 1
    else:
        try:
            rc = cmd_caps(t, args)
        except OSError as e:
            warn_parameters_unread(e)
            rc = 1
    if (head := _head_fails_its_probe(t, args)) is not None:
        print(head)
        return 1
    return rc

def _click_fails_its_probe(t, args, verdict: Optional[int]) -> str:
    """The fact of a Click whose runner parked in PROBE_FAILED, as `run
    upload` and `compose` read it, from the door's `PROBE` `verdict`
    (`verdict_fact`), under the NXS Pod's name with the Click's personality
    after a fact that does not name it, then the next step."""
    pod = getattr(args, 'pod', None) or f"NXS Pod @ {describe_target(args)}"
    name = whole_name(t)
    what = name.lower() if name else "its personality"
    return _fact_lines(pod, verdict_fact(t, verdict, what, "its socket"), what,
                       "take the Click's node out of the declaration")


def _click_absent(verdict: Optional[int]) -> bool:
    """Whether the door's `PROBE` `verdict` says no Click answers in the
    socket, the verdict `compose` brings the NXS Pod up past. On SPI an
    empty socket reads MISMATCH as another part does, so it is no absence."""
    return verdict == NxsMap.ProbeVerdict.SILENT


def _fact_lines(pod: str, said: tuple, what: str, out: str) -> str:
    """A connector's `(fact, step)` under the NXS Pod's name, with its
    personality after a fact that does not name it, and the step that takes
    the connector's node out of the declaration (`out`)."""
    fact, step = said
    named = fact if what in fact else f"{fact} ({what})"
    return f"{pod}: {named}\n  - {step}, or {out}"


def _head_failed(verdict: Optional[int]) -> bool:
    """Whether the head's verdict names a failed probe."""
    return verdict in (NxsMap.ProbeVerdict.SILENT, NxsMap.ProbeVerdict.MISMATCH)


def _head_fails_its_probe(t, args) -> Optional[str]:
    """The head's fact where its last configure failed its probe, under the
    NXS Pod's name with the cam personality and the next step; None where
    the camera door reads no failed probe."""
    from nxs.camera import pod_source

    verdict = pod_source.head_verdict(t)
    if not _head_failed(verdict):
        return None
    try:
        found = pod_source.read_pod_personality(t)
    except (pod_source.UnreadableSocket, OSError, RuntimeError, ValueError):
        found = None
    what = found.name.lower() if found is not None and found.name else "its cam personality"
    pod = getattr(args, 'pod', None) or f"NXS Pod @ {describe_target(args)}"
    said = probe_words.fact("head", verdict, what, "its head connector")
    return _fact_lines(pod, said, what, "take the camera's node out of the declaration")


def cmd_confirm_fw(t, args):
    t.confirm_fw()
    print("Running image confirmed: it survives the next reset.")
    return 0

def _recovery_step(t, args, act: str, done: str) -> int:
    """The client's `act`, reboot or recover, then the line `done`. The
    client's refusal of the target before a write prints as run firmware's."""
    from nxs.camera.pod_source import client_refusal
    if not isinstance(t, SupportsRecovery):
        print(f"{act}: not supported on transport '{args.transport}'", file=sys.stderr)
        return 1
    try:
        getattr(t, act)()
    except OSError as e:
        at = (getattr(args, 'bus', None), getattr(args, 'addr', None))
        if _firmware_refused(args, client_refusal(-e.errno if e.errno else None, *at)):
            return 1
        raise
    print(done)
    return 0

def cmd_recover(t, args):
    return _recovery_step(t, args, "recover", "Device held in MCUboot serial recovery (flash via mcumgr over UART).")

def cmd_reboot(t, args):
    return _recovery_step(t, args, "reboot", "Device rebooting.")

def cmd_identify(t, args):
    if not isinstance(t, SupportsIdentify):
        print(f"identify: not supported on transport '{args.transport}'",
              file=sys.stderr)
        return 1
    t.identify()
    print(f"Identify: status LED lit on {describe_target(args)} (10 s)")
    return 0

def cmd_commission(t, args):
    if not isinstance(t, SupportsCommissioning):
        print(f"commission: not supported on transport '{args.transport}'", file=sys.stderr)
        return 1
    bitrate = None
    term = None
    try:
        if args.can_bitrate is not None:
            bitrate = device_params.parse_can_bitrate(args.can_bitrate)
        if args.can_term is not None:
            term = device_params.parse_can_term(args.can_term)
    except ValueError as e:
        print(f"commission: {e}", file=sys.stderr)
        return 1
    if args.show or (args.node_id is None and not args.subject and not args.save
                     and bitrate is None and term is None):
        ident = t.read_identity()
        print(f"node-id  {ident['node_addr']}")
        # The subject ids are Cyphal registers: the I2C door serves the node
        # id and the CAN link as device rows and no subject.
        if args.transport != 'i2c':
            for name, sid in ident['topics'].items():
                print(f"  {name:<18} {sid}")
        if isinstance(t, SupportsBitTiming):
            print(f"  {'can-bitrate':<18} {device_params.bitrate_line(t)}")
        if isinstance(t, SupportsCanTermination):
            print(f"  {'can-term':<18} {'on' if t.read_can_term() else 'off'}")
        return 0
    topics = {}
    for spec in args.subject:
        name, sep, val = spec.partition('=')
        if not sep:
            print(f"commission: --subject expects NAME=ID, got '{spec}'", file=sys.stderr)
            return 1
        try:
            topics[name] = int(val, 0)
        except ValueError:
            print(f"commission: --subject value must be an integer, got '{val}'",
                  file=sys.stderr)
            return 1
    if topics and args.transport == 'i2c':
        print("commission: the subject ids are Cyphal registers; commission them over the "
              "cyphal-can or cyphal-serial transport", file=sys.stderr)
        return 1
    try:
        t.commission(node_addr=args.node_id, topics=topics or None,
                     can_bitrate=bitrate, can_term=term)
    except (ValueError, RuntimeError) as e:
        print(f"commission: {e}", file=sys.stderr)
        return 1
    if args.node_id is not None or topics or bitrate is not None:
        if term is not None:
            print("committed — termination applied live; the rest at the next reboot")
        else:
            print("committed — reboot to apply")
    elif term is not None:
        print("committed — termination applies live")
    else:
        print("saved")
    return 0

def _confirm(question: str, assume_yes: bool, flag: str = '--yes') -> bool:
    """A yes/no at the terminal, default yes; a script passes `flag`."""
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        print(f"{question} — pass {flag} to answer without a terminal",
              file=sys.stderr)
        return False
    return input(f"{question} [Y/n] ").strip().lower() in ("", "y", "yes")

def _is_downgrade(running, pushed_version: str) -> bool:
    """Whether `running` names a version above the image's. An unreadable
    identity, or one that proves no version, is not a downgrade."""
    from nxs.version import parse_device_version, parse_version
    if running is None:
        return False
    have = parse_device_version(running)
    if have is None:
        return False
    try:
        want = parse_version(pushed_version.split("+", 1)[0])
    except ValueError:
        return False

    return have > want

def _signed_image(path: str):
    """The image at `path` parsed, `(info, None)`, else `(None, refusal)`
    naming the file: one that does not open, is no MCUboot image, or
    outgrows the update slot."""
    from nxs.personality import mcuboot_image
    from nxs._generated_constants import NxsMcuboot
    name = os.path.basename(path)
    try:
        with open(path, 'rb') as f:
            data = f.read()
    except OSError as e:
        return None, f"{name}: {e.strerror}"
    try:
        info = mcuboot_image.parse(data)
    except ValueError as e:
        return None, f"{name}: {e}"
    # The device refuses the first chunk past the slot bound with ENOSPC,
    # but only after a 2.4 s erase and a halted VM; refuse up front.
    if len(data) > NxsMcuboot.UPDATE_IMAGE_MAX_SIZE:
        return None, (f"{name}: {len(data)} bytes is larger than the update slot "
                      f"({NxsMcuboot.UPDATE_IMAGE_MAX_SIZE} bytes)")
    return info, None

def _push_refusal(t, args) -> Optional[str]:
    """Why the addressed device takes no push, None when it does: an NXS
    Module, whose firmware this nxs does not update, or a pod silent at a
    camera link's alias, named with where it should answer and what
    brings it there."""
    from nxs.personality.firmware import is_nxs_module
    if is_nxs_module(t):
        return f"{describe_target(args)} is an NXS Module: this nxs pushes firmware to an NXS Pod alone"
    if not t.probe() and (refusal := _unanswered(t, args)) is not None:
        return refusal
    return None

def _downgrade_declined(name: str, running, version: str, assume_yes: bool) -> bool:
    """Whether the operator declines an image older than the one the pod
    runs. The bootloader installs any validly signed image, so a stale
    wheel would regress a pod silently; this is the one warning."""
    if not _is_downgrade(running, version):
        return False
    print(f"  ! {name} is {version}; the NXS Pod runs {running}")
    if _confirm("install the older image?", assume_yes, '--allow-downgrade'):
        return False
    print("  push cancelled", file=sys.stderr)
    return True

def _firmware_refused(args, refused) -> bool:
    """Print the firmware step's refusal `refused` as `nxs up` prints it,
    the fact after the target's name and its one next command; False for
    None."""
    from nxs.term import refusal
    if refused is None:
        return False
    refusal(f"{describe_target(args)}: {refused.fact}", refused.step)

    return True

def cmd_push_fw(t, args):
    from nxs.personality.firmware import read_identity
    name = os.path.basename(args.firmware)
    info, refusal = _signed_image(args.firmware)
    if refusal is None:
        refusal = _push_refusal(t, args)
    if refusal is not None:
        print(f"  ✗ {refusal}", file=sys.stderr)
        return 1
    running = read_identity(t)
    if _downgrade_declined(name, running, info.version, args.allow_downgrade):
        return 1
    return _pushed(t, args, name, info, running)

def _pushed(t, args, name: str, info, running) -> int:
    """The signed image `info` describes pushed with its progress bar, from the identity the pod ran
    (`running`): 0 where the pod boots into it, else 1 with the push's or the firmware's refusal said."""
    from nxs.personality.firmware import push_verdict

    def progress(done, total):
        frac = done / total if total else 0
        w = 24
        n = round(w * frac)
        bar = "━" * n + "─" * (w - n)
        status_line(f"  {name}  {bar} {frac * 100:3.0f}%")

    progress(0, info.total_size)
    try:
        ok, line, _after, refused = push_verdict(t, args.firmware, info.version,
                                                 progress_cb=progress, before=running)
    except Exception as e:
        print()
        return _push_failed(args, e)
    print()
    if _firmware_refused(args, refused):
        return 1
    print(f"  {line}", file=None if ok else sys.stderr)
    return 0 if ok else 1

def _push_failed(args, e: Exception) -> int:
    """1 for a push that raised `e`, the firmware step's refusal said where the client's return names one."""
    from nxs.camera.pod_source import client_refusal

    # The client's return for the pod at this address tells a layout no push reaches and the wrong door.
    code = -e.errno if isinstance(e, OSError) and e.errno else None
    at = (getattr(args, 'bus', None), getattr(args, 'addr', None))
    if not _firmware_refused(args, client_refusal(code, *at)):
        print(f"  ✗ {e}")
    return 1


def add_commission_parser(sub) -> None:
    """The arguments of a pod's `commission` program."""
    p_comm = sub.add_parser('commission',
                            help='Read/set the persisted node-ID and subject-IDs')
    p_comm.add_argument('--node-id', type=lambda v: int(v, 0), default=None,
                        help='Set the Cyphal node-ID (0-125, 255 for anonymous, or 0xFFFF '
                             'to revert to the default); applies on reboot')
    p_comm.add_argument('--subject', action='append', metavar='NAME=ID', default=[],
                        help='Set a subject-ID, e.g. acceleration=6246 (0 disables, '
                             '0xFFFF reverts to the default; repeatable)')
    p_comm.add_argument('--can-bitrate', metavar='NOM[/DATA]', default=None,
                        help='Set the CAN bit-timing profile in bit/s (bare NOM = Classic '
                             'CAN; 0 reverts to the default); applies on reboot')
    p_comm.add_argument('--can-term', metavar='on|off|default', default=None,
                        help='Set the on-board CAN split termination (default reverts '
                             'to off); applies live')
    p_comm.add_argument('--save', action='store_true',
                        help='Commit the running config (e.g. a decimation change) without changing identity')
    p_comm.add_argument('--show', action='store_true',
                        help='Print the current identity and exit')

