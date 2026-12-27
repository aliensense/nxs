# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A block's description, read one way for every block: the identity head,
the ports and the rows its image declares or a pod serves live, each row
with how it reads. The tool prints and parses a row's values from the
description alone, and judges a connection by the ports' types, their
directions and the attributes the two ports share. A description names no
kind of block: what a block does follows from its ports and its rows."""

from __future__ import annotations

import dataclasses
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from nxs import ports
from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs.blocks import REQUIRED
from nxs.records.identity import IdentityHead, decode_identity_head
from nxs.records.output_rows import OutputRow
from nxs.records.parameters import Parameter, param_rows
from nxs.records.ports import Port, port_rows
from nxs.records.present import RowPresentation, presentation
from nxs.records.values import Value, decode_values

ExecutionModel, TrailerRecord = NxsDriverImage.ExecutionModel, NxsDriverImage.TrailerRecord
ModuleKind, PortDirection, PortType = NxsMap.ModuleKind, NxsMap.PortDirection, NxsMap.PortType


class DescriptionError(ValueError):
    """A description that does not read, or a text no row takes."""


class UnknownType(LookupError):
    """No block's entry point and no family's resolver describes that type."""


@dataclasses.dataclass(frozen=True)
class Description:
    """What a block is and offers: its identity head, its ports and its
    rows, each row with how it reads. `pins` are the identity fields a
    declaration asserts on it. `live` is False for a pod described from the
    contract alone, its rows unread. `outputs` are what the block publishes,
    and `readouts` the values it serves that fit no row, read-only, each by
    name with its value as text. `values` say where each output value is
    read: a program parameter's bits, a camera door's row, a pod door's
    cell. `laws` are the laws a camera publishes for compile time,
    its physics bound to its facts (`laws.CameraLaws`), None for a block
    that publishes none."""

    identity: IdentityHead
    ports: Tuple[Port, ...] = ()
    rows: Tuple[Parameter, ...] = ()
    pins: Tuple[str, ...] = ()
    live: bool = True
    #: The ports a block offers by name beside its own and their attribute rows: a host's buses by
    #: device name (`nxs.personality.buses.bus_port`). None for a block of its own ports alone.
    buses: Optional[Callable[[str], Optional[Tuple[Port, Tuple[Parameter, ...]]]]] = \
        dataclasses.field(default=None, compare=False)
    outputs: Tuple[OutputRow, ...] = ()
    readouts: Tuple[Tuple[str, str], ...] = ()
    values: Tuple[Value, ...] = ()
    laws: Optional[Any] = dataclasses.field(default=None, compare=False)
    #: Whether the block runs here as a declared node, for a block that owns a rig; None for one that owns none.
    here: Optional[Callable[[Any], bool]] = dataclasses.field(default=None, compare=False)
    #: The inputs that take many sources, by port name.
    collects: Tuple[str, ...] = ()

    @property
    def type(self) -> str:
        """The type a declaration names: the block's compatible."""
        return self.identity.compatible

    @property
    def name(self) -> str:
        return self.identity.name

    def row(self, name: str) -> Parameter:
        """The row `name`; KeyError for a name no row carries."""
        for row in self.rows:
            if row.name == name:
                return row
        raise KeyError(name)

    def port(self, name: str) -> Optional[Port]:
        return next((p for p in self.ports if p.name == name), None)

    def attributes(self, port: str) -> Dict[str, Parameter]:
        """The rows that state a port's attributes, by the attribute's name
        in its type's registered attributes (`nxs.ports`): the row
        named `<prefix><attribute>` (`attribute_prefix`). A rate row drops
        the unit from its name and states it as its unit (`csi_rate`,
        `gmsl_rate`). A row of the prefix that names no attribute of the
        port's type is no attribute."""
        found = self.port(port)
        if found is None:
            return {}
        prefix = self.attribute_prefix(port)
        by_name = {row.name: row for row in self.rows}
        out: Dict[str, Parameter] = {}
        registered = ports.find(int(found.type))
        for attribute in registered.attributes if registered is not None else ():
            for name in (attribute.name, attribute.name.split("_", 1)[0]):
                if prefix + name in by_name:
                    out[attribute.name] = by_name[prefix + name]
                    break
        return out

    def attribute_words(self, port: str) -> Dict[str, Parameter]:
        """A port's attribute rows (`attributes`) by the word the row's name
        gives the attribute, as a line names it: `rate` for `csi_rate`."""
        prefix = self.attribute_prefix(port)
        return {row.name[len(prefix):]: row for row in self.attributes(port).values()}

    def attribute_prefix(self, port: str) -> str:
        """The start of a port's attribute rows' names: a connector's member
        takes its connector's name (`csi.csi` states its lanes in
        `csi_lanes`), any other port its own (`gmsl.A` its rate in
        `gmsl_a_rate`), dots as underscores, in lower case."""
        owner = self.port(port.rpartition(".")[0])
        named = owner.name if owner is not None and owner.type == PortType.CONNECTOR else port
        return named.lower().replace(".", "_") + "_"

    def with_buses(self, names: Sequence[str]) -> "Description":
        """The description with each port of `names` that `buses` offers and
        the block lacks, and the rows that state its attributes; itself for
        a block that offers no bus by name."""
        if self.buses is None:
            return self
        ports, rows = list(self.ports), list(self.rows)
        for name in dict.fromkeys(names):
            found = None if self.port(name) is not None else self.buses(name)
            if found is not None:
                ports.append(found[0])
                rows.extend(r for r in found[1] if all(r.name != have.name for have in rows))
        if len(ports) == len(self.ports):
            return self
        return dataclasses.replace(self, ports=tuple(ports), rows=tuple(rows))


# ── reading ──────────────────────────────────────────────────────────────

def from_records(records: Sequence[Tuple[int, bytes]], pins: Tuple[str, ...] = ()) -> Description:
    """The description an image's trailer records declare: the IDENTITY
    head, the PORTS rows, the PARAMS rows read as the PRESENTATION record
    says, and the VALUES rows. `pins` are the ones the family that reads
    the block gives it; the records name none."""
    from nxs.records.fields import IDENTITY

    by_type = {int(t): bytes(p) for t, p in records}
    if IDENTITY not in by_type:
        raise DescriptionError("the trailer carries no IDENTITY record")
    identity = decode_identity_head(by_type[IDENTITY])
    rows = param_rows(records)
    present = presentation(records)
    if present and len(present) != len(rows):
        raise DescriptionError(f"{len(present)} presentation entries for {len(rows)} rows")
    shown = tuple(dataclasses.replace(row, present=present[i] if present else _own(row))
                  for i, row in enumerate(rows))
    ports = tuple(port_rows(records))
    values = tuple(decode_values(by_type[TrailerRecord.VALUES])) \
        if TrailerRecord.VALUES in by_type else ()
    return Description(identity=identity, ports=ports, rows=shown, pins=pins, values=values)


def is_physical(port: Port) -> bool:
    """Whether a port is a physical connection, whose bytes travel in
    hardware: any type but `VALUE`."""
    return port.type != PortType.VALUE


def physical_ports(ports: Sequence[Port]) -> Tuple[Port, ...]:
    """A block's physical connections among `ports`, its value ports left out."""
    return tuple(port for port in ports if is_physical(port))


def from_compiled(compiled) -> Description:
    """The description of a compiled image (`CompiledDriver`): its trailer's
    records, whatever program the image runs. A compiled graph carries the
    rig's records, and a subsystem's image its drawing, and neither
    describes a block (`image_model.kind`). An image that holds what this
    tool does not read (`image_model.unread`) is refused by name."""
    from nxs.image_model import SOLVER_OUTPUT, SUBSYSTEM, kind, unread

    held = kind(compiled)
    if held == SOLVER_OUTPUT:
        raise DescriptionError(f"{compiled.name} is a compiled graph and describes no block")
    if held == SUBSYSTEM:
        raise DescriptionError(f"{compiled.name} is a subsystem's drawing, which the solver flattens, and "
                               f"describes no block")
    if unread(compiled):
        raise DescriptionError(f"{compiled.name} holds {unread(compiled)}, which this nxs does not read")
    return from_records(compiled.trailer)


def from_image(data: bytes) -> Description:
    """The description of a serialized image."""
    from nxs.image_program import load

    return from_compiled(load(bytes(data)))


#: The rows a block's package states of its ports beside its image's, by the
#: block's type (`register_port_rows`).
_PORT_ROWS: Dict[str, Callable[[], Sequence[Parameter]]] = {}


def register_port_rows(node_type: str, rows: Callable[[], Sequence[Parameter]]) -> None:
    """Register the rows a block's package states of its ports beside the
    ones its image carries: the attributes its facts fix (`fixed_row`), which
    no program stages, such as an NXS Hub output's clock mode. A block's
    description carries them where it is described by type
    (`with_port_rows`), so a connection solves them as it solves any other."""
    _PORT_ROWS[node_type] = rows


def with_port_rows(described: Description) -> Description:
    """`described` with the rows its package states of its ports
    (`register_port_rows`); a row its image carries stands."""
    stated = _PORT_ROWS.get(described.type)
    if stated is None:
        return described
    have = {row.name for row in described.rows}
    added = tuple(row for row in stated() if row.name not in have)
    return dataclasses.replace(described, rows=described.rows + added) if added else described


def device_ports(records: Sequence[Tuple[int, bytes]]) -> Tuple[Port, ...]:
    """The ports a device's own trailer offers, its `PORTS` record."""
    return tuple(port_rows(records))


def device_values(records: Sequence[Tuple[int, bytes]]) -> Tuple[Value, ...]:
    """Where a device serves its output values, its own trailer's `VALUES`
    record: each at the header cell of its door the row names."""
    found = next((bytes(p) for t, p in records if int(t) == TrailerRecord.VALUES), None)
    return tuple(decode_values(found)) if found is not None else ()


def _own(row: Parameter) -> RowPresentation:
    return RowPresentation(unit=row.unit, exponent=0)


def present(row: Parameter) -> RowPresentation:
    """How a row reads: its presentation, else its own unit at exponent 0."""
    return row.present or _own(row)


# ── values ───────────────────────────────────────────────────────────────

def display(row: Parameter, raw: int) -> str:
    """The text a served value shows as: its name where the row names its
    values, else the value times ten to the row's exponent."""
    shown = present(row)
    if shown.labels is not None:
        index = _index(row, int(raw))
        if index is not None and index < len(shown.labels):
            return shown.labels[index]
    return _number(int(raw), shown.exponent)


def parse(row: Parameter, text: Any) -> int:
    """The served value a text names: one of the row's names, else a number
    in the row's display form. DescriptionError for a text that names no
    value, a number that is not finite, or one finer than the row's
    resolution."""
    shown = present(row)
    if isinstance(text, bool) and shown.labels is not None:
        # YAML 1.1 reads an unquoted on, off, yes or no as a boolean.
        picks = [pair[0] if text else pair[1] for pair in _BOOLEAN_WORDS]
        text = next((word for word in picks if word in shown.labels), text)
    word = str(text).strip()
    if shown.labels is not None and word in shown.labels:
        return _value_at(row, shown.labels.index(word))
    try:
        number = Decimal(word)
    except InvalidOperation:
        raise DescriptionError(f"{row.name}: {word!r} names no value; it takes "
                               f"{offered(row)}") from None
    if not number.is_finite():
        raise DescriptionError(f"{row.name}: {word} is not a finite number; it takes "
                               f"{offered(row)}")
    scaled = number.scaleb(-shown.exponent)
    if scaled != scaled.to_integral_value():
        raise DescriptionError(f"{row.name}: {word} is finer than its resolution of "
                               f"{_number(1, shown.exponent)} {shown.unit}".rstrip())
    return int(scaled)


#: The value names YAML 1.1 reads as a boolean, true then false.
_BOOLEAN_WORDS = (("on", "off"), ("yes", "no"), ("true", "false"))


def unit_of(row: Parameter) -> str:
    """The pod a row's values show in."""
    return present(row).unit


def number(row: Parameter, raw: int) -> str:
    """A served value in the row's display form, its names set aside."""
    return _number(int(raw), present(row).exponent)


def named_values(row: Parameter, span: Optional[Tuple[int, int, int]] = None) -> Optional[Tuple[int, ...]]:
    """Every value of a row that names its values, a range's from its min
    by its step (`span` narrows it); None for a row without names."""
    if present(row).labels is None:
        return None
    if not row.is_range:
        return tuple(row.values)
    lo, hi, step = span or (row.values[0], row.values[1], row.values[2])
    return tuple(range(lo, hi + 1, max(1, step)))


def offered(row: Parameter, values: Optional[Sequence[int]] = None,
            span: Optional[Tuple[int, int, int]] = None) -> str:
    """The values a row takes, as a reader sees them: `values` or `span`
    where given, else the row's own; a row that names its values lists
    the names."""
    unit = unit_of(row)
    tail = f" {unit}" if unit else ""
    if values is None:
        values = named_values(row, span)
    if values is None and span is None:
        if row.is_range:
            span = (row.values[0], row.values[1], row.values[2])
        else:
            values = row.values
    if values is not None:
        return _listed(row, list(values), tail)
    return _run(row, span) + tail


def _listed(row: Parameter, values: List[int], tail: str) -> str:
    """`values` as `offered` reads them: a row's names, or numbers where an
    even run of five or more reads as its ends, after a first value off its
    step (a floor a host's row sets below a run of whole rates)."""
    if present(row).labels:
        return ", ".join(display(row, v) for v in values)
    for lead in (0, 1):
        run = values[lead:]
        steps = {b - a for a, b in zip(run, run[1:])}
        if len(run) >= 5 and len(steps) == 1:
            lead_text = "".join(f"{display(row, v)}, " for v in values[:lead])
            return lead_text + _run(row, (run[0], run[-1], steps.pop())) + tail
    return ", ".join(display(row, v) for v in values) + tail


def _run(row: Parameter, span: Tuple[int, int, int]) -> str:
    """An even run `(lo, hi, step)` read as its ends and its step."""
    lo, hi, step = span
    shown = _number(step, present(row).exponent)
    by = f" by {shown}" if step > 1 and shown != "1" else ""
    return f"{display(row, lo)}..{display(row, hi)}{by}"


def _number(raw: int, exponent: int) -> str:
    if exponent == 0:
        return str(raw)
    return format(Decimal(raw).scaleb(exponent).normalize(), "f")


def _index(row: Parameter, raw: int) -> Optional[int]:
    if row.is_range:
        lo, hi, step = row.values
        if lo <= raw <= hi and (raw - lo) % max(1, step) == 0:
            return (raw - lo) // max(1, step)
        return None
    return row.values.index(raw) if raw in row.values else None


def _value_at(row: Parameter, index: int) -> int:
    if row.is_range:
        lo, _hi, step = row.values
        return lo + index * max(1, step)
    return row.values[index]


# ── connections ──────────────────────────────────────────────────────────

def takes(row: Parameter, raw: int) -> bool:
    """Whether a row takes a served value: one of its values, or a value of
    its range on its step."""
    if row.is_range:
        lo, hi, step = row.values
        return lo <= int(raw) <= hi and (int(raw) - lo) % max(1, step) == 0
    return int(raw) in row.values


def largest_common(a: Parameter, b: Parameter) -> Optional[int]:
    """The largest value two rows both take, None where they share none:
    the most lanes both ends run, the lower of two rate ceilings."""
    if not a.is_range:
        both = [int(v) for v in a.values if takes(b, int(v))]
        return max(both) if both else None
    if not b.is_range:
        return largest_common(b, a)
    lo, hi = max(a.values[0], b.values[0]), min(a.values[1], b.values[1])
    return next((v for v in range(hi, lo - 1, -1) if takes(a, v) and takes(b, v)), None)


def _beyond(row: Parameter, raw: int) -> str:
    """Why a row does not take a value, with the arithmetic: past its
    ceiling or below its floor for a range, else the values it takes."""
    unit = f" {unit_of(row)}" if unit_of(row) else ""
    if row.is_range and int(raw) > row.values[1]:
        return f"whose ceiling is {display(row, row.values[1])}{unit}"
    if row.is_range and int(raw) < row.values[0]:
        return f"whose floor is {display(row, row.values[0])}{unit}"
    return f"which takes {offered(row)}"


def solve(a: Description, a_port: str, b: Description, b_port: str,
          a_values: Optional[Mapping[str, int]] = None,
          b_values: Optional[Mapping[str, int]] = None,
          a_name: str = "", b_name: str = "") -> Tuple[Dict[str, int], List[str]]:
    """The attributes a connection from `a_port` of `a` into `b_port` of `b`
    settles, and why it cannot be made (`connect`). Every attribute both
    ports state is solved across the connection. A value the declaration pins on
    one end (`a_values`, `b_values`, by parameter name) stands where the other
    end's row takes it, and pins on both ends agree. An attribute neither
    end pins takes the largest value both rows take: the most lanes both
    ends run, the lower of the two rate ceilings. A pinned value the other
    end does not take is refused with the arithmetic. A limit of the target's
    type (`ports.PortType.limits`) the source states and the target does not
    is refused (`unstated`); any other attribute one end does not state
    settles to nothing. `a_name` and `b_name` are the nodes' names, which a
    refused attribute's rows carry."""
    from nxs.description_ports import port_findings

    findings = port_findings(a, a_port, b, b_port)
    solved: Dict[str, int] = {}
    if findings:
        return solved, findings
    lacking = unstated(a, a_port, b, b_port)
    b_attributes = b.attributes(b_port)
    a_end, b_end = (a, a_port, a_values or {}, a_name), (b, b_port, b_values or {}, b_name)
    for attribute, row_a in a.attributes(a_port).items():
        value, finding = _solve_attribute(a_end, row_a, b_end, b_attributes.get(attribute), lacking)
        if value is not None:
            solved[attribute] = value
        if finding is not None:
            findings.append(finding)
    return solved, findings


def unstated(a: Description, a_port: str, b: Description, b_port: str) -> List[str]:
    """The rows `b_port` of `b` lacks for the limits of its type
    (`ports.PortType.limits`) that `a_port` of `a` states, each by the name
    the row would take on `b` (`attribute_prefix`): `cam0_lanes` for an
    input `cam0` fed by a source that states its lanes."""
    target = b.port(b_port)
    registered = ports.find(int(target.type)) if target is not None else None
    limits = registered.limits if registered is not None else ()
    stated, prefix_a = b.attributes(b_port), a.attribute_prefix(a_port)
    return [b.attribute_prefix(b_port) + row.name[len(prefix_a):] for attribute, row in a.attributes(a_port).items()
            if attribute in limits and attribute not in stated]


def _solve_attribute(a_end: tuple, row_a: Parameter, b_end: tuple, row_b: Optional[Parameter],
                     lacking: List[str]) -> Tuple[Optional[int], Optional[str]]:
    """One attribute the source's row `row_a` states, solved into the
    target's row `row_b`: its value and its finding, each None for none.
    Each end is `(block, port, pins, node name)`. A target with no row draws
    a finding where its row is among `lacking` (`unstated`)."""
    a, a_port, a_values, a_name = a_end
    b, b_port, b_values, b_name = b_end
    word = row_a.name[len(a.attribute_prefix(a_port)):]
    where_a = f"{a_name}.{row_a.name}" if a_name else f"{a_port} {row_a.name}"
    if row_b is None:
        where_port = f"{b_name}.{b_port}" if b_name else b_port
        missing = f"{b.attribute_prefix(b_port)}{word}"
        return None, (f"{word}: {where_a} into {where_port}, which states no {missing}"
                      if missing in lacking else None)
    where_b = f"{b_name}.{row_b.name}" if b_name else f"{b_port} {row_b.name}"
    return _settle(word, (where_a, row_a, a_values.get(row_a.name)), (where_b, row_b, b_values.get(row_b.name)))


def _settle(word: str, a_end: tuple, b_end: tuple) -> Tuple[Optional[int], Optional[str]]:
    """An attribute both ends state, each end `(where, row, pin)`: the value
    it settles to, else the finding with the arithmetic."""
    (where_a, row_a, pin_a), (where_b, row_b, pin_b) = a_end, b_end
    if pin_a is not None and pin_b is not None:
        return _agreed(word, a_end, b_end)
    if pin_a is not None:
        return ((int(pin_a), None) if takes(row_b, pin_a) else
                (None, f"{word}: {where_a} {display(row_a, pin_a)} into {where_b}, {_beyond(row_b, pin_a)}"))
    if pin_b is not None:
        return ((int(pin_b), None) if takes(row_a, pin_b) else
                (None, f"{word}: {where_a}, {_beyond(row_a, pin_b)}, into {where_b} {display(row_b, pin_b)}"))
    common = largest_common(row_a, row_b)
    if common is None:
        return None, f"{word}: {where_a} takes {offered(row_a)} and {where_b} takes {offered(row_b)}, no value both"
    return common, None


def _agreed(word: str, a_end: tuple, b_end: tuple) -> Tuple[Optional[int], Optional[str]]:
    """An attribute both ends pin, each end `(where, row, pin)`: the pin
    where the two agree, else the finding that names both."""
    (where_a, row_a, pin_a), (where_b, row_b, pin_b) = a_end, b_end
    if int(pin_a) == int(pin_b):
        return int(pin_a), None
    return None, f"{word}: {where_a} {display(row_a, pin_a)} into {where_b} {display(row_b, pin_b)}"


def connect(a: Description, a_port: str, b: Description, b_port: str,
            a_values: Optional[Mapping[str, int]] = None,
            b_values: Optional[Mapping[str, int]] = None,
            a_name: str = "", b_name: str = "") -> List[str]:
    """Why `a_port` of `a` cannot feed `b_port` of `b`, [] when it can: the
    ports exist, the source is no input and the target no output, the two
    are of one kind, the target's type takes the source's (`feeds`),
    every attribute both ports state solves across the connection, and the
    target states a row for each limit the source states (`solve`)."""
    return solve(a, a_port, b, b_port, a_values, b_values, a_name, b_name)[1]


def value_unit(described: Description, port: str) -> str:
    """The unit of a value port, the open ASCII unit of the row behind it:
    the row of its name, or the row an input `<row>_in` commits; '' where
    no row stands behind it."""
    for name in (port, port[:-3] if port.endswith("_in") else None):
        row = next((r for r in described.rows if r.name == name), None) if name else None
        if row is not None:
            return row.unit
    return ""


def feeds(source_type: int, target_type: int) -> bool:
    """Whether a port of `source_type` feeds one of `target_type`: its own
    type, or a type its registered type names (`nxs.ports.fed`)."""
    return int(target_type) in ports.fed(source_type)


def port_type_word(port_type: int, beside: Optional[int] = None) -> str:
    """A port type as a declaration spells it (`cyphal-can`): a sensor's stream
    `csi` as an NXS Hub's is, and beside a type of the same word, which stream."""
    registered = ports.find(int(port_type))
    word = "csi" if port_type == PortType.CSI_SENSOR else registered.name if registered is not None else str(port_type)
    if beside is not None and word == port_type_word(beside):
        kind = "one sensor's" if port_type == PortType.CSI_SENSOR else "a multiplexed"
        return f"{kind} {word} stream"
    return word


def direction_word(direction: int) -> str:
    return PortDirection._NAMES.get(int(direction), str(direction)).lower()


# ── by type ──────────────────────────────────────────────────────────────

#: The descriptions read so far, by type; a host's is its package's to keep.
_DESCRIBED: Dict[str, Description] = {}


def of_type(node_type: str, declared: Optional[Mapping[str, Any]] = None) -> Description:
    """The description of a node type (`nxs.blocks.resolve`): its own entry
    point's block, else the one family resolver that claims it, each
    asked with `declared`, the node's parameters as written. A
    description its resolver keeps is read once until `reset_cache`.
    UnknownType when nothing installed or read is of that type, and
    DescriptionError for a refusal a resolver deferred and for a type two
    packages or two resolvers describe."""
    from nxs import blocks

    if node_type in _DESCRIBED:
        return _DESCRIBED[node_type]
    try:
        found = blocks.resolve(node_type, declared)
    except (blocks.Deferred, blocks.Clash) as exc:
        raise DescriptionError(str(exc)) from None
    if found is None:
        raise UnknownType(node_type)
    described, kept = found
    if kept:
        _DESCRIBED[node_type] = described
    return described


def reset_cache() -> None:
    """Forget the descriptions read: the store, the search paths or the
    loaded modules moved (`discovery.forget_modules`)."""
    _DESCRIBED.clear()


__all__ = ["Description", "DescriptionError", "REQUIRED", "UnknownType", "connect", "device_ports",
           "device_values", "direction_word", "display", "feeds", "from_compiled", "from_image", "from_records",
           "named_values", "number", "of_type", "offered", "parse", "port_type_word", "present", "reset_cache",
           "physical_ports", "register_port_rows", "unit_of", "unstated", "value_unit", "with_port_rows"]
