"""suite.yaml: load the declaration, a graph of blocks and the connections
between their ports (`nxs.suite.nodes`), to a `Rig`, its graph and its roots
judged by every family's declaration laws (`load`). A pod as the pod step
drives it is one board (`PodSpec`), and its `links` the routes that reach it
(`nxs.personality.pods`); management flows over the first link that answers.
Validation is strict and names the YAML path."""
import os
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional, Tuple

import yaml

from nxs import blocks, roots
from nxs.finding import Finding
from nxs.roots import Root
from nxs.suite.nodes import Graph
from nxs.suite.schema_base import DeclarationError, _parse_int, _require_keys

__all__ = [
    "DeviceSpec", "FACTS", "LinkSpec", "DeclarationError",
    "SensorSpec", "SuiteConfig", "TRANSPORTS", "PodSpec", "Rig",
    "hardware_path", "load", "parse",
    "load_suite_config", "normalize_serial", "parse_route", "read_declaration",
    "parse_suite_config", "stable_path",
    "_parse_int", "_require_keys",
]

TRANSPORTS = ("i2c", "cyphal-can", "cyphal-serial")
#: The alternative every disagreement with hardware.yaml names.
GENERATE_ALTERNATIVE = "nxs generate (writes what answers on the port)"

_LINK_KEYS = {
    "i2c": {"required": {"bus", "address"}, "optional": set()},
    "cyphal-can": {"required": {"iface", "node_id"}, "optional": set()},
    "cyphal-serial": {"required": {"port"}, "optional": {"baud", "node_id"}},
}


def stable_path(path: Optional[str]) -> Optional[str]:
    """A device path resolved to its underlying node, so a udev alias and the
    kernel's enumerated node name the same link."""
    return os.path.realpath(path) if path else path


@dataclass
class LinkSpec:
    transport: str
    bus: Optional[str] = None
    address: Optional[int] = None
    iface: Optional[str] = None
    node_id: Optional[int] = None
    port: Optional[str] = None
    baud: Optional[int] = None
    ## i2c route form ("cam0/A"): resolved to bus+address against ports.
    link_ref: Optional[str] = None
    ## The camera connector whose bus the route rides ("cam0"): its bus is
    ## the host's fact, resolved at load.
    connector: Optional[str] = None

    def client_kwargs(self) -> dict:
        """Constructor kwargs for `open_client(self.transport, **kwargs)`."""
        if self.transport == "i2c":
            return {"bus": self.bus, "address": self.address}
        if self.transport == "cyphal-can":
            return {"can_iface": self.iface, "remote_node_id": self.node_id}
        if self.transport == "cyphal-serial":
            kwargs = {"port": self.port}
            if self.baud is not None:
                kwargs["baud"] = self.baud
            if self.node_id is not None:
                kwargs["remote_node_id"] = self.node_id
            return kwargs
        return {}

    def describe(self) -> str:
        if self.transport == "i2c":
            return f"i2c {self.bus or self.link_ref or self.connector}@0x{self.address:02X}"
        if self.transport == "cyphal-can":
            return f"can {self.iface} node {self.node_id}"
        if self.transport == "cyphal-serial":
            return f"serial {self.port}" + (f" node {self.node_id}" if self.node_id is not None else "")
        return self.transport

    def identity(self) -> tuple:
        """The fields that address a device, with device paths resolved; baud
        and other tuning fields are excluded. The bus a pod's link or a
        connector rides is the host's fact, filled at load: until then the
        port's name stands for it, so two pods strapped alike behind two
        NXS Hubs are two routes."""
        if self.transport == "i2c":
            place = stable_path(self.bus) if self.bus else (
                self.link_ref.split("/", 1)[0] if self.link_ref else self.connector)
            return ("i2c", place, self.address)
        if self.transport == "cyphal-can":
            return ("cyphal-can", self.iface, self.node_id)
        if self.transport == "cyphal-serial":
            return ("cyphal-serial", stable_path(self.port))
        return (self.transport,)


@dataclass
class SensorSpec:
    """A click on a pod's socket: its personality and its declared parameters,
    served values by parameter name, the configuration it compiles with, and
    the Click's node name, empty where the declaration names none."""
    personality: str
    config: dict = field(default_factory=dict)
    node: str = ""


@dataclass
class PodSpec:
    """A pod node as the pod step drives it: its routes, the clicks on its
    socket (an empty list keeps the store empty of click personalities),
    its identity pins, and the pod's own rows it declares, served values by
    parameter name. A pod that carries a head (`carries_head`) names the
    camera type joined to it under `head`, None where no camera joins it,
    which keeps the store empty of cam personalities. An NXS Module
    (`nxs_module`) takes no firmware pin: this nxs leaves its firmware as it
    runs."""
    name: str
    module: str
    links: List[LinkSpec]
    sensors: List[SensorSpec] = field(default_factory=list)
    serial: Optional[str] = None
    firmware: Optional[str] = None
    rows: dict = field(default_factory=dict)
    carries_head: bool = False
    head: Optional[str] = None
    nxs_module: bool = False


@dataclass
class DeviceSpec:
    """A Cyphal device node as the device step drives it: its routes from
    this host, the type its `GetInfo` name gives, its serial pin, the
    unique ID's hex, and the registers it declares, served values by row
    name."""
    name: str
    type: str
    links: List[LinkSpec]
    serial: Optional[str] = None
    registers: dict = field(default_factory=dict)


@dataclass
class SuiteConfig:
    name: str = ""
    pods: List[PodSpec] = field(default_factory=list)
    #: The Cyphal devices this host reaches.
    devices: List[DeviceSpec] = field(default_factory=list)
    ports: dict = field(default_factory=dict)  # name -> PortSpec
    #: The declared graph the ports and the pods derive from.
    graph: Any = None
    #: The file the declaration was read from, empty for one parsed from text.
    source: str = ""


#: The facts a declaration holds of its families' laws (`nxs.laws`), each a field of `SuiteConfig`.
FACTS = ("pods", "devices", "ports")


def normalize_serial(text, where: str, width: int = 12) -> str:
    """Lowercased hex digits of a serial `width` bytes long, the 12-byte
    UID96 by default and a Cyphal device's 16-byte unique ID, separators
    stripped. Only YAML strings are accepted: a bare `<digits>e<digits>`
    UID resolves as a float."""
    digits = 2 * width
    if not isinstance(text, str):
        raise DeclarationError(
            f"{where}: serial parsed as a YAML number, not a string — an "
            f"unquoted <digits>e<digits> UID reads as scientific notation; "
            f"quote it: serial: \"<{digits} hex digits>\"")
    raw = text.replace(":", "").replace("-", "").strip().lower()
    if len(raw) != digits or any(c not in "0123456789abcdef" for c in raw):
        what = "the 12-byte UID96" if width == 12 else f"the {width}-byte unique ID"
        raise DeclarationError(f"{where}: serial must be {what} as {digits} hex digits, got {text!r}")
    return raw


def parse_node_id(raw, where: str) -> int:
    """A pod's Cyphal node id, 0 to 125, refused at `where` otherwise."""
    node_id = _parse_int(raw, where)
    if not 0 <= node_id <= 125:
        raise DeclarationError(f"{where}: {node_id} out of range 0-125")

    return node_id


def parse_route(raw, where: str) -> LinkSpec:
    """One route to a pod, `{transport, ...}` as the derivation states it."""
    if not isinstance(raw, dict) or "transport" not in raw:
        raise DeclarationError(f"{where}: link needs a 'transport' key "
                               f"(one of {list(TRANSPORTS)})")
    transport = raw["transport"]
    if transport not in TRANSPORTS:
        raise DeclarationError(f"{where}.transport: unknown transport {transport!r} "
                               f"(one of {list(TRANSPORTS)})")
    keys = _LINK_KEYS[transport]
    _require_keys(raw, {"transport"} | keys["required"] | keys["optional"], where)
    missing = keys["required"] - set(raw)
    if missing:
        raise DeclarationError(f"{where}: {transport} link needs {sorted(missing)}")

    link = LinkSpec(transport=transport)
    _route_fields(link, raw, where)
    return link


def _route_fields(link: LinkSpec, raw: dict, where: str) -> None:
    """`link` set to the fields the route `raw` states for its transport."""
    if link.transport == "i2c":
        _i2c_route(link, raw, where)
    elif link.transport == "cyphal-can":
        link.iface = str(raw["iface"])
        link.node_id = parse_node_id(raw["node_id"], f"{where}.node_id")
    elif link.transport == "cyphal-serial":
        _serial_route(link, raw, where)


def _i2c_route(link: LinkSpec, raw: dict, where: str) -> None:
    """`link` set to the bus and the 7-bit address an I2C route states."""
    link.bus = str(raw["bus"])
    link.address = _parse_int(raw["address"], f"{where}.address")
    if not 0x08 <= link.address <= 0x77:
        raise DeclarationError(f"{where}.address: 0x{link.address:X} is not a usable 7-bit I2C "
                               f"address (0x08-0x77)")


def _serial_route(link: LinkSpec, raw: dict, where: str) -> None:
    """`link` set to the port, and the baud and the node id where they are stated, of a Cyphal/serial route."""
    link.port = str(raw["port"])
    if "baud" in raw:
        link.baud = _parse_int(raw["baud"], f"{where}.baud")
    if "node_id" in raw:
        link.node_id = parse_node_id(raw["node_id"], f"{where}.node_id")


def parse_suite_config(raw: dict, where: str = "suite.yaml") -> SuiteConfig:
    """Validate a loaded declaration into a `SuiteConfig`: the graph's own
    laws, then every family's declaration laws (`nxs.laws`), whose facts
    it holds. A law's `blocks.Refused` reads as the loader's refusal, and
    so does a fact the declaration does not hold (`FACTS`), naming the
    family whose law derives it."""
    from nxs import laws
    from nxs.suite.nodes import parse_graph

    if not isinstance(raw, dict):
        raise DeclarationError(f"{where}: not a mapping")
    graph = parse_graph(raw, where)
    facts = _derived(graph, where)
    unheld = next((fact for fact in facts if fact not in FACTS), None)
    if unheld is not None:
        raise DeclarationError(f"{where}: fact {unheld}: {laws.holder(unheld)} derives it, and a declaration "
                               f"holds {', '.join(FACTS[:-1])} and {FACTS[-1]} alone")
    return SuiteConfig(name=graph.name, graph=graph, **facts)


def _read_yaml(path: str) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f)
    except OSError as e:
        raise DeclarationError(f"{path}: {e.strerror or e}") from None
    except (yaml.YAMLError, UnicodeDecodeError) as e:
        raise DeclarationError(f"{path}: not valid YAML ({e})") from None


#: The keys whose empty value reads as no value: the suite's, the connections' and a node's parameters.
_EMPTY_AS_ABSENT = ("suite", "connections")


def read_declaration(path: str) -> Any:
    """The document of the declaration at `path` as every check reads it, the
    shipped schema (`check.shape_findings`) and the parser alike: an empty
    `suite:`, `connections:` or node `parameters:` reads as none.

    Raises:
        DeclarationError: The file does not read, or is no YAML.
    """
    raw = _read_yaml(path)
    if not isinstance(raw, dict):
        return raw
    doc = {key: value for key, value in raw.items() if not (key in _EMPTY_AS_ABSENT and value is None)}
    if isinstance(doc.get("nodes"), dict):
        doc["nodes"] = {name: ({key: value for key, value in spec.items() if not (key == "parameters" and value is None)}
                               if isinstance(spec, dict) else spec)
                        for name, spec in doc["nodes"].items()}
    return doc


@dataclass(frozen=True)
class Rig:
    """A loaded declaration: its path, its declared graph, its roots in the declaration's order and
    every finding of its laws."""

    path: str
    graph: Graph
    roots: Tuple[Root, ...]
    findings: Tuple[Finding, ...]


def load(path: str) -> Rig:
    """The declaration at `path` read (`read_declaration`), parsed and judged by its laws; DeclarationError if not."""
    return parse(read_declaration(path), path)


def parse(doc: Any, path: str) -> Rig:
    """The declaration `doc`, read from `path`, as a rig: its graph (`nodes.parse_graph`), the
    roots of that graph (`roots.roots`) and the finding of a declaration law that refuses it.
    DeclarationError, naming `path`, for a document that is no declaration, and for a graph or a
    root that the graph's own laws refuse."""
    from nxs.suite.nodes import parse_graph

    graph = parse_graph(_mapping(doc, path), path)
    findings = _findings(graph, path)
    return Rig(path=os.path.abspath(path), graph=graph, roots=_roots(graph), findings=findings)


def _mapping(doc: Any, path: str) -> dict:
    """`doc` where it is a mapping. DeclarationError for none and for any other document."""
    if doc is None:
        raise DeclarationError(f"{path}: empty declaration")
    if not isinstance(doc, dict):
        raise DeclarationError(f"{path}: not a mapping")
    return doc


def _findings(graph: Graph, where: str) -> Tuple[Finding, ...]:
    """The finding of the declaration law that refuses `graph` (`laws.derive`), built from its
    refusal's place, fact and alternatives; none where every law holds."""
    from nxs import laws

    try:
        laws.derive(graph, where)
    except blocks.Refused as refused:
        return (Finding(refused.where, refused.fact, refused.alternatives),)
    return ()


def _derived(graph: Graph, where: str) -> dict:
    """The facts every family's declaration law derives of `graph` (`laws.derive`)."""
    from nxs import laws

    return _judged(lambda: laws.derive(graph, where))


def _roots(graph: Graph) -> Tuple[Root, ...]:
    """The roots of `graph` in their order (`roots.roots`)."""
    return _judged(lambda: tuple(roots.roots(graph)))


def _judged(judge: Callable[[], Any]) -> Any:
    """What `judge` answers. Its `blocks.Refused` reads as the loader's refusal, alternatives kept."""
    try:
        return judge()
    except blocks.Refused as refused:
        raise DeclarationError(str(refused), refused.alternatives) from None


def load_suite_config(path: str) -> SuiteConfig:
    """Load and validate the declaration at `path`. The hardware file
    beside it is `nxs generate`'s report and is never read here. Every
    read or parse failure raises `DeclarationError`."""
    raw = read_declaration(path)
    if raw is None:
        raise DeclarationError(f"{path}: empty declaration")
    if not isinstance(raw, dict):
        raise DeclarationError(f"{path}: not a mapping")
    cfg = parse_suite_config(raw, where=path)
    cfg.source = os.path.abspath(path)
    return cfg


def acting_refusal(path: str, acts: bool = False) -> Optional[DeclarationError]:
    """The refusal of the declaration at `path` for an action on the rig, when
    its host node is another host's package (`acting_host`, `acts` as there);
    None when it runs here, when there is none, and when it does not load
    (the action's own load names that)."""
    from nxs.suite.nodes import acting_host

    if not os.path.isfile(path):
        return None
    try:
        graph = load_suite_config(path).graph
    except (DeclarationError, OSError):
        return None
    try:
        acting_host(graph, path, acts)
    except DeclarationError as refused:
        return refused
    return None


def hardware_path(declaration: str) -> str:
    """The generated hardware file that belongs to a declaration."""
    return os.path.join(os.path.dirname(declaration) or ".", "hardware.yaml")
