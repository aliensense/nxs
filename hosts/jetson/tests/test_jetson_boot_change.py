# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Jetson's own boot entry on its fixture machine (`conformance.tests.machine`): a changed boot table lands in
extlinux.conf through `sudo -n` and waits for the next boot, the rig's declaration on its booted board changes no
boot, `--fdt` names the device tree the generated label boots, a generated label that booted with no camera bus
stops compose, a Jetson that boots no camera bus gets the mux under the generated label first, and the fake
machine's kernel command line is the DEFAULT label's APPEND (`fakes.cmdline`)."""

from pathlib import Path

import pytest
import yaml

from conformance.tests import boots, stages
from conformance.tests.conftest import board, machine  # noqa: F401 (the fixtures register by import)
from hosts.jetson.tests import fakes
from hosts.jetson.tests.fakes import EXTLINUX, MUX, STOCK

#: The Jetson rig's declaration, which rig runs boot.
RIG = Path(__file__).resolve().parent / "rig.yaml"
#: A device tree of the Orin NX module, which an operator names with `--fdt`.
ORIN_NX = "/boot/dtb/kernel_tegra234-p3768-0000+p3767-0000-nv.dtb"


def test_a_changed_jetson_boot_table_lands_through_sudo_n_and_waits_for_the_next_boot(board, monkeypatch):
    from nxs import store

    entered, log = board("jetson")
    with stages.tree_nodes():
        composed = stages.typed(["compose"])
        change = boots.change(entered)
        described = stages.typed(["describe"])

    assert change.installed == change.wanted and EXTLINUX in change.wanted, composed.said
    assert any(line.startswith("-n sh ") and line.endswith("/acts/jetson-boot-cam0/apply.sh")
               for line in log.read_text().splitlines())
    assert composed.rc == 3 and "cam0: reboot needed" in composed.said.splitlines(), composed.said
    assert f"{EXTLINUX} waits for the next boot" in described.said
    assert "holds another boot table" not in described.said
    # The next boot booted the files this one wrote: the machine lacks nothing of the port.
    monkeypatch.setattr(store, "boot_id", lambda: "the next boot")
    with stages.tree_nodes():
        rebooted = stages.typed(["describe"])
    assert "waits for the next boot" not in rebooted.said and "boot table" not in rebooted.said, rebooted.said


def test_the_rigs_declaration_composed_on_its_booted_board_changes_no_boot(board, monkeypatch):
    """The rig's declaration composed, the board booted on the files the compose landed, then composed again:
    the second compose stages no root step and leaves every boot file as the first wrote it."""
    from nxs import store

    entered, log = board("jetson")
    entered.declare(yaml.safe_load(RIG.read_text()))
    with stages.tree_nodes():
        first = stages.typed(["compose"])
    assert "cam0: reboot needed" in first.said.splitlines(), first.said
    written = {path: entered.package.on_machine(path).read_bytes() for path in boots.change(entered).wanted}
    steps = log.read_text().splitlines()
    monkeypatch.setattr(store, "boot_id", lambda: "the next boot")
    with stages.tree_nodes():
        second = stages.typed(["compose"])
        again = boots.change(entered)
    assert log.read_text().splitlines() == steps, second.said
    assert "reboot needed" not in second.said and "another boot table" not in second.said, second.said
    assert (again.act.files, again.act.commands) == ({}, ()), again.act
    assert {path: entered.package.on_machine(path).read_bytes() for path in again.wanted} == written


def _label(entered) -> str:
    """The generated label of the machine's extlinux.conf, its lines after its LABEL line."""
    return entered.package.on_machine(EXTLINUX).read_text().split("LABEL aliensense_gen\n")[1].split("\nLABEL ")[0]


def test_compose_fdt_names_the_device_tree_the_generated_label_boots(board):
    entered, _log = board("jetson")
    boots.lay(entered, ORIN_NX)
    with stages.tree_nodes():
        stages.typed(["compose"])
        named = stages.typed(["compose", "--fdt", ORIN_NX])
    assert f"      FDT {ORIN_NX}\n" in _label(entered), named.said
    assert named.rc == 3, named.said


def test_compose_fdt_of_no_file_refuses_and_writes_nothing(board):
    entered, _log = board("jetson")
    with stages.tree_nodes():
        refused = stages.typed(["compose", "--fdt", "/no/such.dtb"])
    said = "\n".join((refused.said, refused.refused))
    assert refused.rc == 1 and "--fdt /no/such.dtb: no such file" in said, said
    assert entered.package.on_machine(EXTLINUX).read_text() == STOCK


def test_compose_stops_where_the_generated_label_booted_and_no_camera_bus_came_up(board):
    """The generated label booted, by the marker on the kernel's command line, and the machine holds no camera
    bus: another reboot boots the same, so compose stops and names `--fdt`."""
    entered, _log = board("jetson")
    with stages.tree_nodes():
        stages.typed(["compose"])
    assert "      FDT /boot/dtb/kernel_tegra234-test.dtb\n" in _label(entered)
    for bus in ("cam0", "cam1"):
        entered.package.on_machine(f"/dev/i2c-{bus}").unlink()
    boots.lay(entered, "/proc/cmdline", b"root=PARTUUID=abc rw aliensense_label=aliensense_gen\n")
    with stages.tree_nodes():
        stopped = stages.typed(["compose"])
    said = "\n".join((stopped.said, stopped.refused))
    assert "host: the boot entry aliensense_gen booted without its overlays" in said, said
    assert "  - nxs compose --fdt <dtb>" in said.splitlines(), said


@pytest.mark.parametrize("declared", ["no camera", "a camera port"])
def test_a_jetson_that_boots_no_camera_bus_gets_the_mux_under_the_generated_label_first(board, declared):
    """A stock JetPack image boots no camera bus: compose lays the camera kernel package's mux overlay under
    aliensense_gen with or without a declared camera, says so, and ends on the reboot."""
    entered, _log = board("jetson")
    boots.fresh(entered, declared)
    with stages.tree_nodes():
        composed = stages.typed(["compose"])
    lines = composed.said.splitlines()
    assert ("host: camera bus mux installed under aliensense_gen (FDT /boot/dtb/kernel_tegra234-test.dtb)"
            in lines), composed.said
    assert composed.rc == 3 and not [line for line in lines if "does not open" in line], composed.said
    assert entered.package.loader().state()["overlays"] == [MUX]


@pytest.mark.parametrize("entry, line", [
    (None, None),
    (STOCK, "${cbootargs} root=PARTUUID=abc rw"),
    ("DEFAULT other\n\nLABEL primary\n      APPEND root=PARTUUID=abc\nLABEL other\n      APPEND  quiet   rw\n",
     "quiet rw"),
    ("DEFAULT primary\n\nLABEL primary\n      LINUX /boot/Image\n", None),
], ids=["no entry", "the stock entry", "the second label, its spacing folded", "a label with no APPEND"])
def test_the_fake_kernel_command_line_is_the_default_labels_append(tmp_path, entry, line):
    laid = tmp_path / EXTLINUX.lstrip("/")
    if entry is not None:
        laid.parent.mkdir(parents=True)
        laid.write_text(entry)
    assert fakes.cmdline(lambda path: tmp_path / path.lstrip("/")) == line
