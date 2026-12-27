# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A pod's block, reached over its own client: the declared pod by its
name (the transport its declaration names), else the device the command's
route flags address (`-t`, `-b`, `-p`, `-a`). One function runs a pod
program, a read or a set on it: the transport opened, the contract and
firmware gates, the pod's answer, the transport's failures as one line."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Callable, Optional

from nxs import blocks
from nxs.personality import description_pod
from nxs.suite import declaration_pod
from nxs.personality.transports import open_client

#: The programs that must reach a pod off this tool's contract or firmware:
#: `describe` reports the version, `firmware` and `bootloader` carry the
#: firmware, `reboot` swaps it in and `confirm` keeps it from reverting.
GATE_EXEMPT = ("describe", "firmware", "bootloader", "reboot", "confirm")


def with_pod(args: argparse.Namespace, pod: Optional[str], what: str,
             handler: Callable[[object, argparse.Namespace], int], *,
             mutating: bool = False, needs_device: bool = True,
             alone: Optional[Callable[[object, argparse.Namespace], bool]] = None,
             refusal: Optional[Callable[[object, argparse.Namespace], Optional[str]]] = None,
             strapped: Optional[Callable[[argparse.Namespace, Callable], Optional[int]]] = None) -> int:
    """Open the pod `pod` names (else the one `args`'s flags address), hold
    it to this tool's contract and firmware unless `what` is exempt, and run
    `handler(client, args)`. A silent pod is refused before `handler` runs
    where it `needs_device`, unless `alone` says the device answers without
    a pod door (an NXS Camera's door). Where `refusal` gives a refusal's
    text, the device that answers in the pod's place refuses the program
    before a byte reaches it. Where `strapped` answers a status, the
    program ran on the silent pod where it straps. Any other program that
    needs no device tries anyway."""
    args.pod = pod
    t = _opened(args)
    if what not in GATE_EXEMPT:
        _require_supported_version(t, args)
        _require_firmware(t, args)
    if pod is None and mutating:
        warn_if_suite_managed(args)
    if not _answers(t, args, alone) and (silent := _silent(t, args, what, needs_device, refusal,
                                                         strapped, handler)) is not None:
        return silent
    rc = _handled(t, args, handler)
    if t.link_dropped():
        print(f"nxs: {t.disconnect_message()}", file=sys.stderr)
        return 1
    return rc


def _opened(args: argparse.Namespace):
    """The transport `args` opens (`open_transport`); the process ends in one line where it does not open."""
    port_given = getattr(args, "port", None)
    port_was_present = bool(port_given) and os.path.exists(port_given)
    try:
        return open_transport(args)
    except ImportError as e:
        sys.exit(f"nxs: {e}")
    except (OSError, ValueError, RuntimeError) as e:
        if _vanished(args, port_given, port_was_present):
            from nxs.personality.client import LINK_DROP_ADVICE
            sys.exit(f"nxs: {args.port} vanished while opening it — the USB "
                     f"device dropped off the bus. {LINK_DROP_ADVICE}")
        sys.exit(f"nxs: {args.transport}: {e} "
                 f"(check -t/-b/-p or the matching $NXS_* env vars)")
    except KeyboardInterrupt:
        sys.exit(130)


def _vanished(args: argparse.Namespace, port_given: Optional[str], port_was_present: bool) -> bool:
    """Whether the serial port the open failed on stood, or was autodetected, and stands no more."""
    return bool(args.transport == 'cyphal-serial' and args.port
                and (port_was_present or port_given is None)
                and not os.path.exists(args.port))


def _answers(t, args: argparse.Namespace,
             alone: Optional[Callable[[object, argparse.Namespace], bool]]) -> bool:
    """Whether the pod answers its probe, or `alone` says the device answers without a pod door."""
    return t.probe() or (alone is not None and alone(t, args))


def _silent(t, args: argparse.Namespace, what: str, needs_device: bool,
            refusal: Optional[Callable[[object, argparse.Namespace], Optional[str]]],
            strapped: Optional[Callable[[argparse.Namespace, Callable], Optional[int]]] = None,
            handler: Optional[Callable[[object, argparse.Namespace], int]] = None) -> Optional[int]:
    """A silent pod's end: the process ends in `refusal`'s line, else the status of `handler` run where the
    pod straps (`strapped`), else the unanswered link's line; 1 where the program `needs_device`, else None
    once the note that `what` runs anyway is said."""
    from nxs.personality.pod_cli import _not_found_hint, _probe_detail, _unanswered

    refused = refusal(t, args) if refusal is not None else None
    if refused is not None:
        sys.exit(refused)
    if strapped is not None and (status := strapped(args, handler)) is not None:
        return status
    unanswered = _unanswered(t, args)
    if unanswered is not None:
        sys.exit(unanswered)
    if needs_device:
        detail = _probe_detail(t) or (" (check the cabling / power / -t/-b/-p "
                                      "or the $NXS_* env vars)")
        print(f"nxs: NXS Pod not found on {args.transport}{detail}"
              f"{_not_found_hint(args)}", file=sys.stderr)
        return 1
    print(f"nxs: no probe answer on {args.transport}; attempting {what} anyway",
          file=sys.stderr)
    return None


def _handled(t, args: argparse.Namespace, handler: Callable[[object, argparse.Namespace], int]) -> int:
    """`handler(t, args)`'s status, each failure of the firmware or the transport said in one line."""
    from nxs.personality.pod_cli import _unanswered

    try:
        return handler(t, args)
    except TimeoutError as e:
        print(f"ERROR: firmware timed out: {e}", file=sys.stderr)
        return 1
    except RuntimeError as e:
        print(f"ERROR: firmware rejected request: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        unanswered = _unanswered(t, args)
        if unanswered is not None and not t.probe():
            sys.exit(unanswered)
        print(f"ERROR: transport I/O failed: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nnxs: interrupted", file=sys.stderr)
        return 130


def aim(args: argparse.Namespace, node) -> Optional[str]:
    """The pod `node` reaches, by its declared name; a pod no declaration
    names, on a port's link, sets the flags to its bus and alias. None
    leaves the flags as the command gave them."""
    if node.pod is None and node.bus is not None:
        args.transport, args.bus, args.addr = "i2c", node.bus, node.addr
    return node.pod


def warn_if_suite_managed(args):
    """One stderr note when a flag-addressed program or set changes a
    declared pod. Best-effort: a missing or broken declaration never blocks
    the manual path."""
    from nxs.suite.nodes import suite_managed_note

    pod = _declared_at(args)
    if pod is not None:
        print(suite_managed_note(pod), file=sys.stderr)


def _declared_at(args) -> Optional[str]:
    """The declared NXS Pod the route flags of `args` address, None for none."""
    from nxs._generated_constants import CyphalDefaults
    from nxs.personality import pods
    from nxs.suite.schema import LinkSpec

    if args.transport == 'i2c':
        target = LinkSpec(transport='i2c', bus=args.bus, address=args.addr)
    elif args.transport == 'cyphal-can':
        node = (args.remote_node_id if args.remote_node_id is not None
                else CyphalDefaults.DEFAULT_NODE_ID)
        target = LinkSpec(transport='cyphal-can', iface=args.port or 'can0',
                          node_id=node)
    else:
        target = LinkSpec(transport='cyphal-serial', port=args.port)
    # The manual path is never blocked: a declaration that fails in a way the
    # lookup does not name broken reads as none.
    try:
        return pods.at(target)
    except Exception:
        return None


def _require_supported_version(t, args) -> None:
    """Exit if the device's register-map contract differs from this tool's:
    an earlier interface's line ends in the step that updates its firmware,
    `nxs compose` for a declared NXS Pod and `nxs generate`, which declares
    it, for one no declaration names; another MAJOR's line ends in a
    matching nxs. I2C serves `RELEASE`; the Cyphal transports have none and
    are skipped."""
    from nxs.personality.firmware import Skew, contract_verdict

    mm = contract_verdict(t)
    if mm is None:
        return
    if mm.skew is Skew.EARLIER:
        step = "nxs compose" if getattr(args, "pod", None) or _declared_at(args) else "nxs generate"
        sys.exit(f"nxs: the NXS Pod runs firmware of an earlier interface — {step}")
    sys.exit(f"nxs: {mm.text} — use a matching nxs (`nxs describe <nxs-pod>` for details).")


def _require_firmware(t, args) -> None:
    """Exit if the pod runs firmware older than this tool drives; the line
    names the firmware program that ends the mismatch. A pod serving no
    readable identity passes, as with the contract gate."""
    from nxs.personality.client import FirmwareTooOld, require_firmware
    from nxs.personality.pod_cli import _target_flags

    try:
        require_firmware(t, target=_target_flags(args))
    except FirmwareTooOld as e:
        sys.exit(f"nxs: {e}")


def _pick_pod_link(pod):
    """The pod's management link, the first whose device answers a probe in
    declared order, with its open transport; the first link blind when none answers."""
    for link in pod.links:
        transport = None
        try:
            transport = open_client(link.transport, **link.client_kwargs())
            if transport.probe():
                return link, transport
        except Exception:
            pass
        if transport is not None:
            try:
                transport.close()
            except Exception:
                pass
    return pod.links[0], None


def _apply_pod_link(args, link):
    """Sync the display/decision args to a pod's declared link, so a
    command that prints its target shows the real link."""
    args.transport = link.transport
    if link.transport == 'i2c':
        args.bus, args.addr = link.bus, link.address
    elif link.transport == 'cyphal-can':
        args.port, args.remote_node_id = link.iface, link.node_id
    elif link.transport == 'cyphal-serial':
        args.port = link.port
        if link.baud is not None:
            args.baud = link.baud


def _resolve_default_link(args, opener=None):
    """No -b and no $NXS_BUS: the declaration names the bus, and one pod with an
    i2c link supplies bus and address; else the platform's camera buses are swept."""
    from nxs.suite import declared_pods, default_config_path
    from nxs.suite.schema import DeclarationError

    hint = ("no I2C bus given — pass -b/--bus, set $NXS_BUS, or declare "
            "the NXS Pod in suite.yaml and name it (nxs <nxs-pod> run|set …)")
    path = default_config_path()
    links = []
    if os.path.exists(path):
        # A declaration that does not parse never yields to the sweep: the
        # operator's declaration is not bypassed because it is broken.
        try:
            declared = declared_pods(path)
        except (DeclarationError, OSError):
            raise SystemExit(f"nxs: {hint}") from None
        links = [(u.name, l) for u in declared for l in u.links
                 if l.transport == 'i2c']
    if len(links) == 1:
        args.bus, args.addr = links[0][1].bus, links[0][1].address
        return
    if links:
        names = ", ".join(sorted({n for n, _ in links}))
        raise SystemExit(f"nxs: several i2c NXS Pods in {path} ({names}) — "
                         f"name the NXS Pod (nxs <nxs-pod> run|set …) or pass -b/--bus")
    hits, swept, asked = _pods_on_camera_buses(opener)
    if len(hits) == 1:
        args.bus, args.addr = hits[0].bus, hits[0].address
        return
    if hits:
        found = ", ".join(h.describe() for h in hits)
        raise SystemExit(f"nxs: several NXS Pods on the camera buses "
                         f"({found}) — pass -b/--bus and -a/--addr, or "
                         f"declare them in suite.yaml and name one (nxs <nxs-pod> run|set …)")
    if swept:
        hint += f"; nothing answered at {'/'.join(f'{a:#04x}' for a in asked)} on {', '.join(swept)}"
    raise SystemExit(f"nxs: {hint}")


def _pods_on_camera_buses(opener=None):
    """(links of the pods answering on the camera connectors of the host
    block that claims this machine (`blocks.claiming`), the connectors
    swept, the addresses asked on each). A connector whose bus stands on no
    path is passed over. Empty where no host block claims the machine."""
    from nxs.suite.schema import LinkSpec

    host = blocks.claiming()
    laws = host.describe().laws if host is not None else None
    if not hasattr(laws, "connectors"):
        return [], [], ()
    buses = {found.name: found.bus for found in laws.connectors() if os.path.exists(found.bus)}
    asked = _undeclared_pod_addresses()
    hits = []
    for name in sorted(buses):
        hits += [LinkSpec(transport="i2c", bus=buses[name], address=hit.address) for hit
                 in description_pod.answering(buses[name], asked, opener=opener or open_client)]
    return hits, sorted(buses), asked


def _undeclared_pod_addresses():
    """Where a pod no declaration states would answer on a camera bus: where
    the block of the `nxs-pod` type says a pod answers (`answers`), on a bare
    connector."""
    pod = blocks.find(description_pod.POD_TYPE)

    return tuple(sorted({int(answer["address"]) for answer in pod.answers()} if pod is not None else ()))


def open_transport(args):
    """Build a transport from --transport and its flags, or from the
    declared link of the pod a node names (`args.pod`). A missing `--port`
    is autodetected."""
    if getattr(args, 'pod', None):
        return _declared_transport(args)
    # The transport-to-class table lives in open_client(); this assembles the
    # CLI-derived kwargs and delegates.
    if args.transport == 'i2c':
        if args.bus is None:
            _resolve_default_link(args)
        return open_client('i2c', bus=args.bus, address=args.addr)
    cyphal_kwargs = _cyphal_kwargs(args)
    if args.transport == 'cyphal-serial':
        return open_client('cyphal-serial', port=_serial_port(args), baud=args.baud,
                           **cyphal_kwargs)
    if args.transport == 'cyphal-can':
        # --port carries the SocketCAN interface name for CAN (e.g. can0).
        return open_client('cyphal-can', can_iface=(args.port or 'can0'),
                           can_mtu=args.mtu, **cyphal_kwargs)
    raise ValueError("unknown transport")


def _declared_transport(args):
    """The transport of the declared pod `args.pod` names, over its management link, the flags set to it."""
    link, transport = _pick_pod_link(declaration_pod(args.pod))
    _apply_pod_link(args, link)
    if transport is not None:
        return transport
    return open_client(link.transport, **link.client_kwargs())


def _cyphal_kwargs(args) -> dict:
    """The node-IDs the flags give a Cyphal client. A node-ID of None lets each Cyphal client fall back to its
    own default, so only an explicit one is forwarded (i2c ignores it)."""
    cyphal_kwargs = {}
    if getattr(args, 'remote_node_id', None) is not None:
        cyphal_kwargs['remote_node_id'] = args.remote_node_id
    if getattr(args, 'local_node_id', None) is not None:
        cyphal_kwargs['local_node_id'] = args.local_node_id
    return cyphal_kwargs


def _serial_port(args) -> str:
    """`--port`, else the one serial port autodetect finds, set on `args`."""
    if not args.port:
        from nxs.personality.serial_util import autodetect_serial_port
        args.port = autodetect_serial_port()
        if not args.port:
            raise SystemExit(
                "no serial port: autodetect found zero or many — "
                "pass --port explicitly.")
    return args.port


__all__ = ["GATE_EXEMPT", "aim", "open_transport", "warn_if_suite_managed", "with_pod"]
