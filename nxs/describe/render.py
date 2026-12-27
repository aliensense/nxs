# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The text of `nxs describe`'s documents: what a person reads of the
rig and of a root (`lines`), of the kept generations (`generations`), and
of a type (`render`). A root's lines are
the kernel's, which name no part: its bring-up under way, each resource's
state and next step, the values its compose settled, a stopped bring-up,
a reboot, another owner, the findings. A block's report lines stand in them: a node that rides no
resource says its lines under the root, and the nodes that ride a resource
say theirs in its line, the farthest one's before the state and the others
after it, from the far end in, and a parked resource's state holds what a
riding block notes of it (`PARKED`). A block with no report is printed by its
name, its type, its state and its values. The chip sections a block reports
(`SECTIONS`) follow the resources, then each CSI output a node's graph row
states, with its lanes and lane rate."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

#: How a down resource is taken up again: once it locks, else at its next run.
JOINING = "joining when the link locks"
#: The field of a riding block's report that says, inside its resource's state, what the block is while
#: its root's down parks the resource: `parked (declared test,podsen)`.
PARKED = "parked"
#: The field of a block's report that states its chip sections (`nxs.blocks.SECTIONS`).
SECTIONS = "sections"
#: The next read under a bring-up in hand: nxsd's journal of this boot, which logs each step it runs.
JOURNAL = "journalctl -u nxsd -b"


def lines(doc: Mapping[str, Any], settled: Optional[Mapping[str, str]] = None) -> List[str]:
    """The text of a `rig` document (it names `roots`) or of a `root` document, each root's settled line
    (`describe_settled.lines`) of `settled` after its nodes."""
    said = settled or {}
    if "roots" in doc:
        return _rig(doc, said)
    root = doc["root"]
    if doc.get("bringing_up") is not None:
        return _bringing_up(root, doc["bringing_up"])
    owned = [f"{root}: owned by {doc['owner']}: read-only"] if doc.get("here") is False else []

    return (owned + _nodes(root, doc) + _sections(root, doc) + _outputs(root, doc)
            + ([said[root]] if root in said else []) + _ends(root, doc))


def _bringing_up(root: str, bringing_up: Mapping[str, Any]) -> List[str]:
    """A bring-up in hand: its age and the step nxsd is at, with nxsd's journal, which logs each step, as the
    next read."""
    step = bringing_up.get("step")
    at = f" ({step})" if step else ""

    return [f"{root}: nxsd is bringing the port up, started {_age(bringing_up.get('since_ms', 0))} ago{at}",
            f"  - {JOURNAL}"]


def generations(doc: Mapping[str, Any]) -> List[str]:
    """The text of a `generations` document: one line per kept generation, the current one marked, with
    its date, its declaration's hash, its NXS Pods' firmware builds, each root's verdict and the rows each
    root holds an image of."""
    if not doc["generations"]:
        return ["no generation: nxs compose records the first"]
    out = []
    for row in doc["generations"]:
        firmware = ", ".join(sorted(set((row.get("firmware") or {}).values()))) or "none"
        verdicts = ", ".join(f"{root} {verdict}" for root, verdict in sorted(row["roots"].items()))
        rows = sorted((row.get("rows") or {}).items())
        held = "".join(f"  {root} rows {_rows_text(links)}" for root, links in rows)
        out.append(f"{'*' if row['current'] else ' '} {row['generation']:>3}  {row['date']}  "
                   f"declaration {row['declaration'][:8]}  firmware {firmware}"
                   + (f"  {verdicts}" if verdicts else "") + held)

    return out


def _rows_text(rows: Mapping[str, Sequence[str]]) -> str:
    """A root's row images by the links each moves, as one line: `A mode7, mode0; B mode7; A+B mode7`."""
    return "; ".join(f"{links} {', '.join(names)}" for links, names in rows.items())


def _nodes(root: str, doc: Mapping[str, Any]) -> List[str]:
    """The root's nodes and resources: the lines of each node that rides no
    resource, each resource's line, then each node whose block states no
    report."""
    nodes = doc.get("nodes") or {}
    resources = doc.get("resources") or {}
    out = [f"{root}: {line}" for entry in nodes.values() if not entry.get("resource")
           for line in entry.get("lines") or ()]
    out += [line for name, resource in resources.items()
            for line in _resource_lines(root, _spoken(name, resources), resource,
                                        [entry for entry in nodes.values() if entry.get("resource") == name])]

    return out + [_bare(name, entry) for name, entry in nodes.items() if "lines" not in entry]


def _sections(root: str, doc: Mapping[str, Any]) -> List[str]:
    """Each chip section a node's block reports (field `SECTIONS`), its title after the root's name, then one
    row per value it holds, its name and its text."""
    return [line for entry in (doc.get("nodes") or {}).values()
            for held in (entry.get("report") or {}).get(SECTIONS, ())
            for line in (f"{root}: {held['title']}", *(f"  {name} {text}" for name, text in held["rows"]))]


def _outputs(root: str, doc: Mapping[str, Any]) -> List[str]:
    """Each CSI output a node's graph row states (`csi_outputs`), one line each: `cam0: receiver csi.csi 2 lanes at
    2400 Mbps`, a field compose knows none of as unknown."""
    from nxs.records.graph_ports import settled

    return [f"{root}: {name} {port} {settled(held['lanes'], held['rate_mbps'])}"
            for name, entry in (doc.get("nodes") or {}).items()
            for port, held in (entry.get("csi_outputs") or {}).items()]


def _ends(root: str, doc: Mapping[str, Any]) -> List[str]:
    """What ends the root's text: a reboot it waits for, its stopped
    bring-up with the refusal's next steps, then each finding."""
    out = [f"{root}: reboot needed"] if doc.get("state") == "reboot" else []
    if (ended := doc.get("ended")) is not None:
        stopped = f"{root}: the last bring-up by nxsd stopped {_age(ended.get('age_ms', 0))} ago: {ended['refusal']}"
        out += stopped.split("\n")

    return out + [line for finding in doc.get("findings") or () for line in finding["text"].split("\n")]


def _rig(doc: Mapping[str, Any], settled: Mapping[str, str]) -> List[str]:
    """The rig: its verdict, each finding marked and headed by its place where it names one, then each root's
    lines, then the lines of each pod node its block reads now by its name, as a root's node that rides no
    resource says them, then the Cyphal devices."""
    findings = doc.get("findings") or ()
    out = [f"declaration: OUT OF TUNE ({len(findings)} finding(s))" if findings else "declaration: IN TUNE"]
    for finding in findings:
        placed = f"{finding['where']}: {finding['fact']}" if finding.get("where") else finding["fact"]
        out += [f"  ! {placed}", *(f"  - {alternative}" for alternative in finding["alternatives"])]
    for name, root in doc["roots"].items():
        out += lines(dict(root, root=name), settled)
    out += [f"{name}: {line}" for name, entry in (doc.get("nodes") or {}).items() for line in entry["lines"]]
    out += device_lines(doc.get("devices") or ())
    for name, box in (doc.get("subsystems") or {}).items():
        out += box_lines(name, box)
    return out


def device_lines(devices: Sequence[Mapping[str, Any]]) -> List[str]:
    """The `devices:` section of the rig: each Cyphal device by its route, then `ok` with its serial and its
    firmware or `NO ANSWER`, and a `! ` line for each way it deviates from its declaration. None for no
    device."""
    out = ["devices:"] if devices else []
    for device in devices:
        read = f"ok  serial {device['serial']}  fw {device['fw']}" if device["ok"] else "NO ANSWER"
        out += [f"  {device['name']}  {device['route']}  {read}",
                *(f"    ! {name}: {fact}" for name, fact in device["deviations"].items())]

    return out


def box_lines(name: str, box: Mapping[str, Any], ports: bool = False) -> List[str]:
    """A subsystem line: its name and type, each inner node under it, and with `ports` each outward port
    by the inner end it shows."""
    shown = [f"  port {port}: {end}" for port, end in box["ports"].items()] if ports else []

    return [f"subsystem {name}: {box['type']}", *(f"  node {node}" for node in box["nodes"]), *shown]


def _resource_lines(root: str, spoken: str, resource: Mapping[str, Any],
                    riding: Sequence[Mapping[str, Any]]) -> List[str]:
    """A resource's line: the farthest riding node's words, its state, the
    other riding nodes' words from the far end in, then its link errors'
    total where it is above 0; then the next steps its why states under its
    first line."""
    words = [" ".join(entry.get("lines") or ()) for entry in reversed(riding)]
    lead, tail = (words[:1], words[1:]) if words else ([], [])
    noted = next((note for entry in reversed(riding) if (note := (entry.get("report") or {}).get(PARKED))), None)

    errors = [f"errors {resource['errors']}"] if resource.get("errors") else []
    steps = (resource.get("refusal") or "").split("\n")[1:]

    return [f"{root}/{spoken}: " + ", ".join(word for word in (*lead, _state(root, resource, noted), *tail, *errors)
                                             if word), *steps]


def _state(root: str, resource: Mapping[str, Any], noted: Any = None) -> str:
    """A resource's state in words: up, down with why (the first line of its
    refusal) and how it is taken up again, parked by its root's down, with
    the words a riding block notes of it (`PARKED`), or parked down until
    `nxs up`."""
    state, why = resource["state"], (resource.get("refusal") or "").split("\n")[0]
    if state == "parked":
        return f"down ({why}), parked: nxs up {root}" if why else ("parked" + (f" ({noted})" if noted else ""))
    if state == "down":
        return f"down ({why}), {JOINING}" if why else f"down, {JOINING}"
    return state


def _bare(name: str, entry: Mapping[str, Any]) -> str:
    """A node whose block states no report: its name, type, state and values."""
    values = "".join(f", {value} {number}" for value, number in entry.get("values", {}).items())

    return f"{name}: {entry['type']}, {entry['state']}{values}"


def _spoken(name: str, resources: Mapping[str, Any]) -> str:
    """A resource as a line names it: its member where no other resource of the root has it, else its name."""
    member = name.rpartition(".")[2]

    return member if sum(other.rpartition(".")[2] == member for other in resources) == 1 else name


def _age(ms: int) -> str:
    return f"{int(ms) // 1000} s"


def render(doc: Dict[str, Any]) -> str:
    """The document as lines a person reads: the type and the product it
    names, each port, each connector with its members under it, each pin,
    each parameter with what it admits."""
    lines = [f"{doc['type']}: {doc['product']}" if doc.get("product") else doc["type"]]
    by_name = {port["name"]: port for port in doc["ports"]}
    members = {name for port in doc["ports"] for name in port.get("members", ())}
    for port in doc["ports"]:
        if port["name"] in members:
            continue
        if "members" not in port:
            lines.append(_port_line(port, "  "))
            continue
        lines.append(f"  connector {port['name']}")
        lines += [_port_line(by_name[name], "    ") for name in port["members"]]
    for bus in doc.get("buses") or ():
        attributes = bus.get("attributes") or {}
        stated = (f", {', '.join(f'{attr} in {row}' for attr, row in attributes.items())}"
                  if attributes else "")
        lines.append(f"  port {bus['name']}: {bus['type']} {bus['direction']}, a bus by its "
                     f"device's name{stated}")
    for pin in doc["pins"]:
        lines.append(f"  pin {pin}")
    for param in doc["parameters"]:
        unit = f" {param['unit']}" if param.get("unit") else ""
        if not param["applicable"]:
            lines.append(f"  parameter {param['name']}: {param.get('finding', 'not declared')} "
                         f"({param['kind']})")
            continue
        if "values" in param:
            admits = ", ".join(param["values"])
        elif "minimum" in param:
            admits = f"{param['minimum']}..{param['maximum']}"
            if param.get("step"):
                admits += f" by {param['step']}"
        else:
            admits = "any value"
        note = ", read-only" if param.get("read_only") else ""
        lines.append(f"  parameter {param['name']}: {admits}{unit}, default {param['default']} "
                     f"({param['kind']}{note})")
    for output in doc.get("outputs") or ():
        lines.append(f"  output {output['name']}: {output['unit']}" if output.get("unit")
                     else f"  output {output['name']}")
    for readout in doc.get("readouts") or ():
        lines.append(f"  readout {readout['name']}: {readout['value']} (read-only)")
    if not doc.get("live", True):
        lines.append("  parameters: the NXS Pod's own, read from a live NXS Pod")
    return "\n".join(lines) + "\n"


def subsystem(doc: Mapping[str, Any]) -> str:
    """A subsystem type's document as lines a person reads: the type and its summary, each outward port with
    its type, its direction and the inner end it shows, each outward parameter with the inner row it sets,
    and each inner node with its type."""
    lines = [f"{doc['type']}: {doc['summary']}",
             *(f"  port {port['name']}: {port['type']} {port['direction']}, {port['end']}" for port in doc["ports"]),
             *(f"  parameter {param['name']}: {param['row']}" for param in doc["parameters"]),
             *(f"  node {node['name']}: {node['type']}" for node in doc["nodes"])]

    return "\n".join(lines) + "\n"


def _port_line(port: Dict[str, Any], indent: str) -> str:
    """A port of the document as a line: its type, its direction, the types
    it feeds besides its own and the row that states each attribute."""
    feeds = f", feeds {' or '.join(port['feeds'])}" if port.get("feeds") else ""
    attributes = port.get("attributes") or {}
    stated = (f" ({', '.join(f'{attr} in {row}' for attr, row in attributes.items())})"
              if attributes else "")
    return f"{indent}port {port['name']}: {port['type']} {port['direction']}{feeds}{stated}"


__all__ = ["JOINING", "box_lines", "lines", "render", "subsystem"]
