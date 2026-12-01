"""`nxs ros2`: what the bridge addresses, the host node-IDs a shared CAN iface needs, and the run."""

import errno
import os
import signal
import sys

#: The bridge's last line when a stop signal ends it.
STOPPED = "nxs ros2: stopped by a signal"


def _stop_at_once(signum, frame) -> None:
    """A stop before the bridge's loop runs (`run_bridge`): one line, and the
    process ends where it stands. It holds no stream yet, and an exception
    raised inside an import or a lock's wait would print an interpreter's
    traceback."""
    del signum, frame
    os.write(2, f"{STOPPED}\n".encode())
    os._exit(130)


if __name__ == "__main__":
    # nxsd's stop may land inside the imports below: the handler stands before them.
    signal.signal(signal.SIGTERM, _stop_at_once)
    signal.signal(signal.SIGINT, _stop_at_once)

import time  # noqa: E402 (after the stop's handler)

from nxs._generated_constants import CyphalDefaults  # noqa: E402
from nxs.personality.click_facts import is_decodable  # noqa: E402
from nxs.stamp_modes import STAMP_ITOW, STAMP_MODES, STAMP_SYNCED  # noqa: E402
from nxs.personality.capabilities import configure_stream  # noqa: E402
import nxs.personality.transports as transports  # noqa: E402

#: The line a running bridge names the NXS Pods it serves with.
SERVING = "nxs ros2: serving"
#: How the bridge's last line begins where no declared NXS Pod serves an output: each serves no output
#: descriptors, runs no personality or does not answer. The line ends in the counts.
NOTHING_TO_BRIDGE = "nxs ros2: no NXS Pod serves output descriptors, nothing to bridge"
#: The run's last line where a pod's refusal counts toward neither: a pod not settled, or one whose
#: transport refused to open it or whose bus did not open for another error than no answer. nxsd's
#: hold tries the bridge again.
NO_BRIDGEABLE = "nxs ros2: no bridgeable NXS Pods"
#: What a skipped pod counts toward in NOTHING_TO_BRIDGE: one that answers and serves no output, and
#: one that does not answer.
SERVES_NONE, SILENT = "serves none", "silent"
#: The errnos of a bus that opens to no answer: no device acknowledges, the transfer times out or it
#: fails on the wire. EREMOTEIO is Linux's; a workstation's errno module lacks it.
NO_ANSWER_ERRNOS = (errno.ENXIO, getattr(errno, "EREMOTEIO", 121), errno.ETIMEDOUT, errno.EIO)
#: How long the plan waits for a pod's runner to settle and for its output descriptors: a pod
#: restarting its personality after a camera run serves them within seconds.
DESCRIPTOR_ATTEMPTS = 12
DESCRIPTOR_RETRY_S = 0.5
#: The daemon's program, as the holder's lock names the process that holds the roots, and the pid that line ends on.
NXSD, PID = "nxsd", "(pid "
#: What names the descriptor of a consumer row the holder started (`nxs_consumer.h`).
CONSUMER_FD = "NXS_CONSUMER_FD"
#: The setup file of a ROS 2 distribution, the distribution unnamed.
ROS2_SETUP = "/opt/ros/<distro>/setup.bash"
#: The fact of a pod whose runner runs no personality.
RUNS_NONE = "runs no personality — upload and run a personality first"


_DEVICE_FLAGS = {'-t', '--transport', '-b', '--bus', '-p', '--port',
                 '-a', '--addr', '--baud', '--remote-node-id'}


def source_step() -> str:
    """The step that sources ROS 2, by its distribution's setup file (`ROS2_SETUP`)."""
    return f"source {ROS2_SETUP}"


def _device_flags_given(argv=None) -> bool:
    """True when the command line addresses a device explicitly; those flags
    select ad-hoc single-device mode even when a declaration exists."""
    argv = sys.argv[1:] if argv is None else argv
    return any(a.split('=', 1)[0] in _DEVICE_FLAGS for a in argv)

def _allocate_can_local_ids(targets):
    """Give each additional cyphal-can client on a shared iface its own local
    node-ID: the first keeps HOST_NODE_ID, later ones count down past declaration IDs."""
    used = {kw.get('remote_node_id') for _, tr, kw in targets
            if tr == 'cyphal-can'}
    seen = set()
    next_id = CyphalDefaults.HOST_NODE_ID - 1
    for _, tr, kw in targets:
        if tr != 'cyphal-can':
            continue
        iface = kw.get('can_iface')
        if iface in seen:
            while next_id in used:
                next_id -= 1
            if next_id <= 0:
                raise SystemExit("nxs ros2: no free host node-IDs left "
                                 "for a shared CAN iface")
            kw['local_node_id'] = next_id
            used.add(next_id)
        seen.add(iface)
    return targets

def _ros2_targets(args, argv=None, pods=None):
    """Resolve what `ros2` bridges: `(suite_mode, [(name, transport, kwargs)],
    links)`, where a None transport opens via the global flags and `links`
    names the camera link each declared pod rides (`pod_links`). A pod is
    bridged over its first route, and ``pods`` defaults to the NXS Pods of
    the declaration on disk (`nxs.suite.declared_pods`)."""
    from .semantics import pod_links
    from nxs.suite import declaration_pod, declared_pods, default_config_path
    from nxs.suite.schema import DeclarationError

    path = default_config_path()
    if getattr(args, 'pod', None):
        link = declaration_pod(args.pod).links[0]
        return False, [(args.pod, link.transport, link.client_kwargs())], pod_links(declared_pods(path))
    if pods is not None or (os.path.exists(path) and not _device_flags_given(argv)):
        if pods is None:
            try:
                pods = declared_pods(path)
            except (DeclarationError, OSError) as e:
                raise SystemExit(f"nxs ros2: {e}") from None
        if not pods:
            raise SystemExit(f"nxs ros2: no NXS Pods in {path}")
        targets = [(u.name, u.links[0].transport, u.links[0].client_kwargs())
                   for u in pods]
        return True, _allocate_can_local_ids(targets), pod_links(pods)
    return False, [(None, None, None)], {}


def runner_skip(client, what: str):
    """Why the plan leaves out a pod that answers, by the runner state read on
    the route the bridge serves it by, on the settle bound
    (`pod_probe.settled_runner`): None where its personality measures, else
    `(fact, idle)`. A runner with no personality running reads RUNS_NONE and
    is `idle`, counted with the pods that serve no descriptors toward
    NOTHING_TO_BRIDGE. PROBE_FAILED reads by its probe's verdict
    (`_probe_failed_skip`). A runner still PROBING at the bound is not
    settled and not `idle`, so nxsd's plane tries again."""
    import nxs.personality.pod_probe as pod_probe
    from nxs._generated_constants import RunnerStates

    state = RunnerStates.RunnerState
    runner, verdict = pod_probe.settled_runner(client)
    if runner == state.MEASURING:
        return None
    if runner == state.PROBE_FAILED:
        return _probe_failed_skip(client, what, verdict)
    if runner in (state.NO_DRIVER, state.LOADING):
        return RUNS_NONE, True
    if runner == state.PROBING:
        return (f"its personality still probes after {pod_probe.SETTLE_ATTEMPTS} reads — "
                f"retry once its probe settles", False)
    return f"its runner reads state {runner}, which this nxs version does not know — update nxs", False


def _probe_failed_skip(client, what: str, verdict):
    """`(fact, idle)` of a runner in PROBE_FAILED at the bound, by its probe's
    `verdict`, in the words `pod_probe.verdict_fact` gives the socket,
    `what` naming the personality. Passed: its first sample has not come, so
    it is not settled and not `idle`. Failed: `idle`. A route with no door
    reads the generic words, `idle` as well, since nxsd reads no verdict
    there and tries such a pod again on its clock. A verdict that names no
    failure reads the generic words and is not `idle`."""
    import nxs.personality.pod_probe as pod_probe

    fact, step = pod_probe.verdict_fact(client, verdict, what, "its socket")

    return f"{fact} — {step}", verdict is None or verdict in pod_probe.FAILED


def _ros2_lock_tokens(args, targets):
    """One run-lock token per bridged target, keyed on the resolved link kwargs
    (suite and --pod) or the global device flags (ad-hoc). The host node-ID
    a shared CAN iface allots is the run's, not the link's, so a suite run
    and a --pod run of one pod share a token."""
    adhoc = [(f, getattr(args, f, None))
             for f in ('transport', 'port', 'bus', 'addr',
                       'remote_node_id')]
    return [f"{tr or 'flags'}:{sorted(k for k in kw.items() if k[0] != 'local_node_id') if kw else adhoc}"
            for _, tr, kw in targets]


def cmd_ros2(args, opener=None, argv=None, open_target=None):
    """`nxs ros2`, the one entry of the host's sample bridge: its setup
    files, a plan, or a bridge (`bridge`). nxsd runs that bridge on its
    host, so a bridge of the operator's beside it is refused in one line."""
    if getattr(args, 'launch_file', False) or getattr(args, 'package', False):
        return _print_setup(args)
    if not args.plan:
        _refuse_beside_nxsd()

    return bridge(args, opener, argv, open_target=open_target)


def _refuse_beside_nxsd() -> None:
    """End the run where nxsd holds this host's roots, as the holder's lock names it (`store.HOLDER_LOCK`), and
    the run is no consumer row nxsd started (`CONSUMER_FD`): the daemon runs the host's one sample bridge."""
    from nxs import store

    if CONSUMER_FD in os.environ:
        return
    line = store.holder_of(store.run_dir() / store.HOLDER_LOCK) or ""
    if line.split(" ", 1)[0] == NXSD:
        raise SystemExit(f"nxs ros2: nxsd (pid {line.rsplit(PID, 1)[-1].rstrip(')')}) runs this host's NXS Pod "
                         f"bridge, so a bridge of your own needs sudo systemctl stop nxsd first")


def bridge(args, opener=None, argv=None, pods=None, open_target=None):
    """Bridge decoded samples onto ROS 2 topics: the whole suite by
    default (the NXS Pods `pods` names, else the declaration's), one pod
    with --pod, or an ad-hoc flag-addressed device, which
    `open_target(args)` opens (the command line hands its pod action's).
    The opener defaults to the one `nxs.personality.transports` holds at the call."""
    suite_mode, targets, links = _ros2_targets(args, argv, pods=pods)
    run_lock = _hold_run_lock(args, targets)  # noqa: F841 (held for process lifetime)
    _refuse_single_device_flags(args, suite_mode)
    plans, clients, personalities = _plan_targets(
        args, targets, links, suite_mode, opener or transports.open_client, open_target)
    _refuse_collision(plans, clients, personalities, args.topic_base)
    if args.plan:
        from .bridge import format_plan

        print(format_plan(plans, args.topic_base))
        _close_all(clients)
        return 0

    return _serve(args, plans, clients)


def _print_setup(args) -> int:
    """`--launch-file` prints the shipped launch file's path, `--package`
    builds the nxs_ros2 package and prints its setup file."""
    if getattr(args, 'launch_file', False):
        print(os.path.join(os.path.dirname(__file__), 'launch', 'bridge.launch.py'))
        return 0
    from .ros2_package import PackageError, build
    try:
        print(build(source_step=source_step()))
    except PackageError as e:
        raise SystemExit(f"nxs ros2: {e}") from None

    return 0


def _hold_run_lock(args, targets):
    """The run lock of every bridged target, which the process holds for its
    life; a `--plan` publishes nothing and takes none."""
    if getattr(args, 'plan', False):
        return None
    from .bridge import acquire_run_lock

    return acquire_run_lock(_ros2_lock_tokens(args, targets), [name for name, _, _ in targets])


def _refuse_single_device_flags(args, suite_mode) -> None:
    """`--map` and `--frame-id` name one device: a suite run refuses them."""
    if args.map and suite_mode:
        raise SystemExit("nxs ros2: --map applies to a single device — "
                         "use --pod or the transport flags")
    if args.frame_id and suite_mode:
        raise SystemExit("nxs ros2: suite NXS Pods take their frame_id from "
                         "their names in the declaration; --frame-id needs "
                         "--pod or the transport flags")


def _refuse(suite_mode, label, reason, client=None) -> None:
    """Leave out a target, its client closed: a suite run skips it with a
    line, a single device ends the command."""
    if client is not None:
        try:
            client.close()
        except Exception:
            pass
    if suite_mode:
        print(f"nxs ros2: {label}: {reason} — skipped", file=sys.stderr)
        return
    raise SystemExit(f"nxs ros2: {label}: {reason}")


def _plan_targets(args, targets, links, suite_mode, opener, open_target):
    """Each target that answers and serves a personality that runs, as its
    plan, its client and its personality's name. With none, the run ends on
    NOTHING_TO_BRIDGE where every target serves no output or does not
    answer, else on NO_BRIDGEABLE."""
    clients, plans, personalities, counted = [], [], {}, []
    for name, transport, kwargs in targets:
        client, silent = _open_answering(args, name or 'device', transport, kwargs, opener, open_target, suite_mode)
        if client is None:
            counted += [SILENT] if silent else []
            continue
        plan, personality, idle = _plan_pod(args, name, client, links, suite_mode)
        counted += [idle] if idle else []
        if plan is None:
            continue
        personalities[name] = personality
        plans.append(plan)
        clients.append(client)
    if not plans:
        _end_with_no_plan(suite_mode, targets, counted)

    return plans, clients, personalities


def _end_with_no_plan(suite_mode, targets, counted) -> None:
    """The run's end where no target is planned: NOTHING_TO_BRIDGE where
    every declared pod is `counted` (SERVES_NONE or SILENT), so nxsd waits
    for a change, else NO_BRIDGEABLE, a run its hold tries again."""
    if suite_mode and targets and len(counted) == len(targets):
        raise SystemExit(_nothing_to_bridge(counted))
    raise SystemExit(NO_BRIDGEABLE)


def _nothing_to_bridge(counted) -> str:
    """NOTHING_TO_BRIDGE with how many pods answer and serve none and how
    many do not answer, in words."""
    said = [f"{n} {one if n == 1 else many}" for n, one, many in (
        (counted.count(SERVES_NONE), "answers and serves none", "answer and serve none"),
        (counted.count(SILENT), "does not answer", "do not answer")) if n]

    return f"{NOTHING_TO_BRIDGE} ({', '.join(said)})"


def _open_answering(args, label, transport, kwargs, opener, open_target, suite_mode):
    """`(client, silent)`: the target's client where its pod answers a probe,
    else None after the refusal, `silent` where the pod does not answer: its
    bus or port does not open for an errno of no answer (NO_ANSWER_ERRNOS),
    or it answers no probe. A pod a bring-up resets mid-read answers with a
    bus error and is skipped like one that answers nothing. A bus that does
    not open for another error, no permission or no such bus, and a
    transport that refuses the target's arguments or does not load are no
    answer of the pod."""
    try:
        client = open_target(args) if transport is None else opener(transport, **kwargs)
    except OSError as e:
        _refuse(suite_mode, label, str(e))
        return None, e.errno in NO_ANSWER_ERRNOS
    except (ValueError, ImportError, RuntimeError) as e:
        _refuse(suite_mode, label, str(e))
        return None, False
    try:
        answered = client.probe()
    except OSError:
        answered = False
    if not answered:
        _refuse(suite_mode, label, "no probe answer", client)
        return None, True

    return client, False


def _plan_pod(args, name, client, links, suite_mode):
    """`(plan, personality, counted)` of a pod that answered: the plan None
    after the refusal, `counted` what the refusal counts toward in
    NOTHING_TO_BRIDGE, SERVES_NONE or SILENT for a pod that stopped
    answering, None for neither."""
    label = name or 'device'
    try:
        personality, skip, fields = _read_pod(client)
    except OSError as e:
        _refuse(suite_mode, label, f"stopped answering ({e.strerror or e})", client)
        return None, "", SILENT
    if refusal := skip or _fields_refusal(fields):
        reason, idle = refusal
        _refuse(suite_mode, label, reason, client)
        return None, personality, SERVES_NONE if idle else None

    return _pod_plan(args, name, personality, fields, links), personality, None


def _personality_name(client) -> str:
    """The pod's personality name, read up to three times 0.2 s apart; empty
    where it names none."""
    personality = ""
    for _attempt in range(3):
        personality = client.read_personality_name()
        if personality:
            break
        time.sleep(0.2)

    return personality


def _read_pod(client):
    """`(personality, skip, fields)`: the runner's skip (`runner_skip`) where
    its personality does not measure, else the output descriptors."""
    personality = _personality_name(client)
    # A pod's stored personality serves its descriptors whether it runs or not.
    if skip := runner_skip(client, personality.lower() or "its personality"):
        return personality, skip, None
    # A pod restarting its personality after a camera run serves its
    # facts files seconds later: the read waits for them.
    fields = None
    for attempt in range(DESCRIPTOR_ATTEMPTS):
        fields = client.read_outputs()
        if fields or attempt + 1 == DESCRIPTOR_ATTEMPTS:
            break
        time.sleep(DESCRIPTOR_RETRY_S)

    return personality, None, fields


def _fields_refusal(fields):
    """`(reason, idle)` for output descriptors the bridge cannot plan, None
    for ones it can. A pod that serves none is idle."""
    if fields is None:
        return (f"its output descriptors changed during each of {DESCRIPTOR_ATTEMPTS} "
                f"reads — retry once its personality settles", 0)
    if not fields:
        return "serves no output descriptors — upload and run a personality first", 1
    if not is_decodable(fields):
        return "declares an output type this nxs version can't decode — update nxs", 0

    return None


def _pod_plan(args, name, personality, fields, links):
    """The pod's publications, frame and link as one `PodPlan`."""
    from .bridge import PodPlan, epoch_binding, load_map, plan_publications

    pubs = load_map(args.map) if args.map else plan_publications(fields)
    frame = args.frame_id or name or personality or 'nxs'
    port, link = links.get(name, (None, None))

    return PodPlan(name=name, frame_id=frame, publications=pubs,
                   epoch=epoch_binding(fields), port=port, link=link)


def _refuse_collision(plans, clients, personalities, topic_base) -> None:
    """End the run where two plans, or a plan and a camera, publish one topic."""
    from .semantics import topic_collision
    from nxs.suite import default_config_path

    collision = topic_collision(plans, topic_base)
    if not collision:
        return
    _close_all(clients)
    topic, first, second, rel = collision
    if first is None:
        raise SystemExit(f"nxs ros2: {second.name}'s personality {personalities[second.name]} names "
                         f"an output {rel}, and {second.port}/{second.link}'s camera publishes {topic}: "
                         f"rename the output in {personalities[second.name]}'s source")
    raise SystemExit(f"nxs ros2: {first.name} and {second.name} both publish {rel} on {topic}: "
                     f"rename one of the two nodes in the declaration ({default_config_path()})")


def _close_all(clients) -> None:
    """Close every planned client."""
    for client in clients:
        client.close()


def _make_bridge(args, plans, clients):
    """The ROS 2 bridge of the plans; without ROS 2 the run ends on the line
    that names what to install."""
    from .bridge import Ros2Bridge

    try:
        return Ros2Bridge(plans, topic_base=args.topic_base,
                          stamp_mode=args.stamp,
                          time_syncs=[c.get_time_sync() for c in clients])
    except ImportError:
        _close_all(clients)
        from nxs.extras import install_line

        raise SystemExit(f"nxs ros2 needs: {install_line('ros2')}, inside a sourced ROS 2 "
                         f"environment ({source_step()})") from None


def _print_publications(plans, topic_base) -> None:
    """The SERVING line naming the bridged pods, then each topic it publishes."""
    if names := [plan.name for plan in plans if plan.name]:
        print(f"{SERVING} {', '.join(names)}", flush=True)
    for plan in plans:
        for pub in plan.publications:
            print(f"publishing {plan.topic(topic_base, pub.topic)}"
                  f"  [{pub.msg_type}]")


def _serve(args, plans, clients) -> int:
    """Stream every planned pod onto its topics until the count or a stop."""
    bridge = _make_bridge(args, plans, clients)
    _print_publications(plans, args.topic_base)
    if args.stamp in (STAMP_SYNCED, STAMP_ITOW):
        # Warm-start the estimators; itow's documented fallback is the synced
        # projection. The per-pod bound banner prints from run_bridge.
        for client in clients:
            client.time_sync_ping()
    samples = _stream(args, clients, bridge)
    print(f"{samples} sample(s) bridged")

    return 0


def _stream(args, clients, bridge) -> int:
    """Start each pod's stream and run the bridge; the streams stop, the
    clients close and the bridge shuts down on any way out."""
    from .bridge import run_bridge

    samples = 0
    try:
        for client in clients:
            client.start_stream(configure_stream(client, args.hz))
        samples = run_bridge(clients, bridge, count=args.count)
    finally:
        _stop_all(clients)
        bridge.shutdown()

    return samples


def _stop_all(clients) -> None:
    """Stop and close every client, whatever each step raises."""
    for client in clients:
        for step in (client.stop_stream, client.close):
            try:
                step()
            except Exception:
                pass

def add_ros2_parser(sub) -> None:
    """Register `nxs ros2`."""
    p_ros2 = sub.add_parser('ros2', help='Bridge decoded samples onto '
                                         'ROS 2 topics')
    p_ros2.add_argument('--pod', default=None, metavar='NAME',
                        help='Bridge one declared NXS Pod by its name (default: every '
                             'declared NXS Pod)')
    p_ros2.add_argument('--hz', type=int, default=None,
                        help='Target per NXS Pod output rate in Hz (as '
                             '`view`)')
    p_ros2.add_argument('-n', '--count', type=int, default=None,
                        help='Stop after N samples total (default: run '
                             'until interrupted)')
    p_ros2.add_argument('--topic-base', default='nxs',
                        help='Leading topic namespace (default: nxs)')
    p_ros2.add_argument('--frame-id', default=None,
                        help='header.frame_id for a single device '
                             '(default: the NXS Pod name, else the personality '
                             'name)')
    p_ros2.add_argument('--stamp', choices=list(STAMP_MODES),
                        default=STAMP_SYNCED,
                        help='header.stamp source: the device clock '
                             'projected onto host time via two-way sync '
                             '(synced, default), the raw device '
                             'microsecond clock (device), ROS time '
                             'on arrival, or the GNSS in-message epoch '
                             'mapped to UTC (itow; epoch-capable personalities '
                             'only, gated on fix validity, falls back to '
                             'synced)')
    p_ros2.add_argument('--map', metavar='FILE', default=None,
                        help='Explicit mapping YAML replacing the '
                             'semantic auto-map (single device only)')
    p_ros2.add_argument('--plan', action='store_true',
                        help='Print the topic plan and exit without '
                             'publishing (no ROS required)')
    p_ros2.add_argument('--launch-file', action='store_true',
                        help='Print the path to the shipped ROS 2 launch '
                             'file and exit: ros2 launch "$(nxs ros2 '
                             '--launch-file)"')
    p_ros2.add_argument('--package', action='store_true',
                        help='Build the nxs_ros2 package (the camera node, '
                             'the encoded copies and the Foxglove launch) for the sourced ROS 2 '
                             'once, and print its setup file: source "$(nxs '
                             'ros2 --package)"')


def main(argv=None) -> int:
    """The pod bridge nxsd runs as a process of its own, `python -m
    aliensense_nxs_ros2.cli <suite.yaml> [<NXS Pod> ...]`: `nxs ros2`'s bridge on the
    declaration at the path the daemon names, the generation's file it
    validated, never the one an operator edits. Each NXS Pod named after it
    is left out with a line that says so: one the daemon reads on a down or
    parked link, which answers no read, so NXS Pods that serve nothing beside
    it still end the bridge on NOTHING_TO_BRIDGE. Every line it prints, its log lines among them, reaches
    the daemon's journal. A SIGTERM ends it as a SIGINT does: one line before
    the bridge's loop runs (`_stop_at_once`), and once it runs the loop ends
    at its next wait, the pods' streams stopped on the way out (`run_bridge`)."""
    import argparse
    import logging

    from nxs.suite import declared_pods, use_config_path
    from nxs.suite.schema import DeclarationError

    paths = sys.argv[1:] if argv is None else list(argv)
    if not paths:
        raise SystemExit("usage: python -m aliensense_nxs_ros2.cli <suite.yaml> [<NXS Pod> ...]")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    signal.signal(signal.SIGTERM, _stop_at_once)
    signal.signal(signal.SIGINT, _stop_at_once)
    use_config_path(paths[0])
    try:
        declared = declared_pods(paths[0])
    except (DeclarationError, OSError) as e:
        raise SystemExit(f"nxs ros2: {e}") from None
    for name in paths[1:]:
        print(f"nxs ros2: {name}: its camera link is down or parked — skipped", file=sys.stderr)
    try:
        parser = argparse.ArgumentParser(prog="nxs")
        add_ros2_parser(parser.add_subparsers(dest="command"))
        return bridge(parser.parse_args(["ros2"]), argv=[],
                      pods=[pod for pod in declared if pod.name not in paths[1:]])
    except KeyboardInterrupt:
        print(STOPPED, file=sys.stderr)
        return 130


if __name__ == "__main__":
    # The module's own copy, the one `nxs.cli` imports, runs the bridge.
    from aliensense_nxs_ros2.cli import main as _main

    sys.exit(_main())
