# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""A QB's bench on the Jetson's fixture machine (`bench`), with the real scan and fake buses.

An NXS Hub answers on cam0's bus, and the QB's CSI cable reaches cam1, whose bus answers the QB's own
deserializer. The QB lists two USB serial ports, its text log first (`LOG_PORT`, a pseudo-terminal the real
libnxs opens, where nothing beats) and its Cyphal port (`PORT`) at node 125, which serves its output rows and its
generation. Each camera bus records what it takes, each serial port what the tool did on it, and the log port's
far end the bytes the tool sent there."""

import errno
import fcntl
import glob
import io
import os
import sys

import pytest

from conformance.tests.conftest import machine  # noqa: F401 (the fixture registers by import)

#: The QB's two CSI rows as it serves them: link A on virtual channel 1, link B on 0, 1920x1080 RAW10 RGGB at
#: 60 fps on two lanes at 2400 Mbps, each 22 bytes of fields and its reserved bytes 0.
CSI_ROWS = (bytes.fromhex("0101002b00008007380460ea000060ea0000020a6009").ljust(32, b"\0"),
            bytes.fromhex("0100002b01008007380460ea000060ea0000020a6009").ljust(32, b"\0"))
#: The QB's USB serial ports as udev names them: its text log, then its Cyphal port, and the node-ID it beats at.
LOG_PORT, PORT = "usb-Aliensense_QB-if00", "usb-Aliensense_QB-if02"
NODE_ID = 125
#: The log port's rate on its pseudo-terminal, a rate of every termios table: a Mac's pseudo-terminal refuses any
#: rate outside it (its IOSSIOSPEED answers ENOTTY), where a USB serial device takes the transport's own.
LOG_PORT_BAUD = 115200
GENERATION = bytes.fromhex("3fa9c2d1") + bytes(12)
#: The bench's declaration before generate: the NXS Hub on cam0, as the scan writes it, and nothing on cam1.
KEPT = {"nxs": "1.4", "nodes": {"host": {"type": "jetson"}, "nxs-hub-cam0": {"type": "maxim,max96792a"}},
        "connections": {"nxs-hub-cam0.csi": ["host.cam0"]}}


def usb_video_rows() -> bytes:
    """Three USB video rows, a picture, a depth picture and boxes' picture, as the QB serves them first."""
    from nxs._generated_constants import NxsMap
    from nxs.records.outputs import OutputRow, encode_rows

    Door, Payload = NxsMap.OutputDoor, NxsMap.OutputPayload
    return encode_rows([OutputRow(door=Door.USB_VIDEO, index=k, payload=payload, format=1, width=1280, height=720,
                                  rate_min_mfps=30000, rate_max_mfps=30000)
                        for k, payload in enumerate((Payload.PICTURE, Payload.DEPTH, Payload.PICTURE))])


def _nxs_hub_on(connector: str) -> dict:
    """A declaration of an NXS Hub alone on `connector`, whose devices answer on that connector's bus."""
    return {"nxs": "1.4", "nodes": {"host": {"type": "jetson"}, f"nxs-hub-{connector}": {"type": "maxim,max96792a"}},
            "connections": {f"nxs-hub-{connector}.csi": [f"host.{connector}"]}}


class Buses:
    """The machine's camera buses: cam0's answers an NXS Hub, cam1's the QB's own deserializer where the QB's cable
    reaches it, else nothing. Each bus records each open, read and write it takes, by its connector."""

    def __init__(self, qb_on_cam1: bool) -> None:
        from conformance.tests.machine import Devices

        self._devices = {"cam0": Devices(_nxs_hub_on("cam0")),
                         "cam1": Devices(_nxs_hub_on("cam1")) if qb_on_cam1 else None}
        self._seen = {"cam0": [], "cam1": []}

    def open(self, cls, path: str):
        from conformance.tests.machine import CONNECTORS

        bus = os.path.basename(os.path.realpath(path)).rsplit("-", 1)[-1]
        connector = CONNECTORS[int(bus)] if bus.isdigit() else bus
        self._seen[connector].append(("open",))
        devices = self._devices[connector]

        def read(addr, header, length):
            self._seen[connector].append(("read", addr))
            return devices.read(addr, header, length) if devices is not None else -errno.ENXIO

        def write(addr, data):
            self._seen[connector].append(("write", addr))
            return devices.write(addr, data) if devices is not None else -errno.ENXIO

        return cls.scripted(read, write, path)

    def seen(self, connector: str) -> list:
        """What the bus of `connector` took, in order."""
        return list(self._seen[connector])


class Recorded:
    """A Cyphal link the tool opened, each call it made recorded in `calls` under the port's name."""

    def __init__(self, link, port: str, calls: list) -> None:
        self._link, self._port, self._calls = link, port, calls
        self._calls.append((port, "open"))

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def listen(self, window_ms):
        self._calls.append((self._port, "listen"))
        return self._link.listen(window_ms)

    def get_info(self, node_id):
        self._calls.append((self._port, "get_info"))
        return self._link.get_info(node_id)

    def access(self, node_id, name, value=None):
        self._calls.append((self._port, f"read {name}" if value is None else f"write {name}"))
        return self._link.access(node_id, name, value)

    def register_names(self, node_id):
        self._calls.append((self._port, "list"))
        return self._link.register_names(node_id)

    def close(self) -> None:
        self._calls.append((self._port, "close"))
        self._link.close()


class Bench:
    """The machine, the QB's Cyphal node, the camera buses, each call the tool made on a serial port, each client
    the tool opened to an NXS device, and the bytes the log port's far end read."""

    def __init__(self, entered, node, buses: Buses, calls: list, clients: list, log_end: int) -> None:
        self._entered, self._node, self._buses = entered, node, buses
        self._calls, self._clients, self._log_end = calls, clients, log_end

    @property
    def machine(self):
        return self._entered

    @property
    def node(self):
        return self._node

    @property
    def clients(self):
        return list(self._clients)

    def seen(self, connector: str) -> list:
        return self._buses.seen(connector)

    def calls(self, port: str) -> list:
        """What the tool did on the serial port `port`, in order."""
        return [call for named, call in self._calls if named == port]

    def logged(self) -> bytes:
        """Every byte the tool sent on the log port."""
        try:
            return os.read(self._log_end, 4096)
        except BlockingIOError:
            return b""


@pytest.fixture
def bench(machine, monkeypatch, tmp_path):  # noqa: F811 (the fixture by import)
    """`bench(qb=True, declared=None)`: the Jetson's fixture machine with its boot files of another table and an
    operator with no terminal and no root, the module's node package installed beside the tree's, an NXS Hub on
    cam0's bus, and the QB on its USB with its cable on cam1 where `qb` says so, else nothing on cam1 and no USB
    serial device. `declared` is the declaration that stands at the machine's path, None for none."""
    from nxs import _libnxs, packages, suite
    from nxs.personality import cyphal_node, transports
    from nxs.personality._libnxs_cyphal import RegisterValue
    from nxs.host import boot
    from nxs.install import privileged
    from nxs.personality.buses import BY_ID
    from nxs.tests.conftest import _TREE_PACK, tree_entries
    from nxs.tests.cyphaldevice import ScriptedBus, TestCyphalNode

    from conformance.tests import machine as fixture

    monkeypatch.setattr(boot, "compiled", lambda name, source: b"dtbo:" + source)
    monkeypatch.setattr(privileged, "is_root", lambda: False)
    monkeypatch.setattr(sys, "stdin", io.StringIO())
    monkeypatch.setattr(cyphal_node, "LISTEN_MS", 200)
    made = []

    def lay(qb: bool = True, declared=None) -> Bench:
        entered = machine("jetson")
        entered.lay_boot()
        path = tmp_path / "machine" / "config" / "suite.yaml"
        if declared is not None:
            entered.declare(declared)
        suite.use_config_path(str(path))
        monkeypatch.setattr(packages, "_read", lambda: (*_TREE_PACK, *tree_entries("module"), *fixture.offered()))
        packages.reset_cache()
        buses = Buses(qb_on_cam1=qb)
        # A function: Python 3.10 calls a bound method that is wrapped here without the class.
        monkeypatch.setattr(_libnxs.Bus, "open", classmethod(lambda cls, path: buses.open(cls, path)))

        node = TestCyphalNode(NODE_ID, cyphal_node.POD_NAME, bytes(range(0x40, 0x50)))
        natural8 = lambda data: RegisterValue("natural8", tuple(data))  # noqa: E731
        node.set("aliensense.nxs.outputs.0", natural8(usb_video_rows() + b"".join(CSI_ROWS)), mutable=False,
                 persistent=False)
        node.set("aliensense.nxs.generation", natural8(GENERATION), mutable=False, persistent=False)
        qb_bus = ScriptedBus(node)
        log_end, log_tty = os.openpty()
        fcntl.fcntl(log_end, fcntl.F_SETFL, fcntl.fcntl(log_end, fcntl.F_GETFL) | os.O_NONBLOCK)
        made.append((qb_bus, log_end, log_tty))
        calls, clients = [], []
        real = transports.open_cyphal

        def opened(transport, **kwargs):
            port = os.path.basename(str(kwargs.get("port") or ""))
            if port == LOG_PORT:
                # The pseudo-terminal by its descriptor's name, which the tests' device guard lets a test open.
                link = real(transport, **{**kwargs, "port": f"/dev/fd/{log_tty}", "baud": LOG_PORT_BAUD})
                return Recorded(link, port, calls)
            return Recorded(qb_bus.open(transport, **kwargs), port, calls)

        monkeypatch.setattr(transports, "open_cyphal", opened)
        monkeypatch.setattr(transports, "open_client",
                            lambda transport, **kwargs: clients.append((transport, kwargs)))
        listed = glob.glob
        usb = [f"{BY_ID}/{LOG_PORT}", f"{BY_ID}/{PORT}"] if qb else []
        monkeypatch.setattr(glob, "glob", lambda pattern, *args, **kwargs:
                            usb if str(pattern) == f"{BY_ID}/usb-*" else listed(pattern, *args, **kwargs))
        return Bench(entered, node, buses, calls, clients, log_end)

    yield lay
    for qb_bus, log_end, log_tty in made:
        qb_bus.close()
        os.close(log_end)
        os.close(log_tty)


def said(typed) -> list:
    """The lines a command typed on the machine said."""
    return typed.said.splitlines()
