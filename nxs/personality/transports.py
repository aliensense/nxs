"""The client registry: `open_client()` hands out the library's pod client
for every wire, and `open_cyphal()` the library's Cyphal link that reaches
any node on it. The defaults a command's transport flags take from the
environment are the kernel's (`nxs.route_defaults`)."""
from nxs.personality.client import NxsClient


def open_client(transport: str, **kwargs) -> NxsClient:
    """Construct the client of one pod. `transport` is "i2c", "cyphal-serial"
    or "cyphal-can"; kwargs go to the opener (bus/address for I2C,
    port/baud for serial, can_iface/can_mtu for CAN, and the node-IDs)."""
    kind = transport.lower()
    if kind in ("i2c", "smbus"):
        from nxs.personality._libnxs_pod import I2cPod
        return I2cPod.open_i2c(**kwargs)
    if kind in ("cyphal-serial", "cyphal"):
        from nxs.personality._libnxs_pod import CyphalPod
        return CyphalPod.open_serial(**kwargs)
    if kind == "cyphal-can":
        from nxs.personality._libnxs_pod import CyphalPod
        return CyphalPod.open_can(**kwargs)
    raise ValueError(f"unknown transport: {transport!r}")


def open_cyphal(transport: str, **kwargs):
    """Open one Cyphal link of the host (`nxs.personality._libnxs_cyphal.CyphalLink`):
    `transport` is "cyphal-can" or "cyphal-serial", and kwargs are a
    route's (`LinkSpec.client_kwargs`); a node-ID among them is a call's,
    not the link's."""
    from nxs.personality._libnxs_cyphal import CyphalLink

    kind = transport.lower()
    if kind == "cyphal-can":
        return CyphalLink.open_can(**kwargs)
    if kind == "cyphal-serial":
        return CyphalLink.open_serial(**kwargs)
    raise ValueError(f"no Cyphal link over {transport!r}")

