# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The Jetson's own boot entry on its fixture machine (`conformance.tests.machine`): a changed boot table lands in
extlinux.conf through `sudo -n` and waits for the next boot, the rig's declaration on its booted board changes no
boot, another lane rate behind an NXS Hub changes it once, `--fdt` names the device tree the generated label boots,
a generated label that booted with no camera bus stops compose, a Jetson that boots no camera bus gets the mux under
the generated label first, and the fake machine's kernel command line is the DEFAULT label's APPEND
(`fakes.cmdline`)."""

import signal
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
    """The machine boots before the compose, so the tool and libnxs read its boot's id, which tells the boot the
    compose wrote in from the next one, and the case reads no kernel's."""
    from nxs import store

    entered, log = board("jetson")
    entered.boot()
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


def test_another_lane_rate_behind_an_nxs_hub_asks_for_one_reboot(board):
    """The boot table holds the clock of the lane rate the receiver is timed at: a compose at the booted rate asks
    no reboot, and one at another rate asks it."""
    entered, _log = board("jetson")
    with stages.tree_nodes():
        stages.typed(["compose"])
    entered.boot()
    slower = boots.rig_01("jetson")
    slower["nodes"]["nxs-hub-cam0"]["parameters"]["csi_rate"] = 1200
    with stages.tree_nodes():
        booted = stages.typed(["compose"])
        entered.declare(slower)
        changed = stages.typed(["compose"])

    assert "reboot needed" not in booted.said and "another boot table" not in booted.said, booted.said
    assert changed.rc == 3 and "cam0: reboot needed" in changed.said.splitlines(), changed.said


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


#: The refusal of a generated label that booted and brought up no camera bus.
BARE = "host: the boot entry aliensense_gen booted without its overlays"


def _boot(entered, monkeypatch) -> None:
    """The machine boots, then another program dates extlinux.conf again: its file is newer than the boot."""
    import os
    import time

    from nxs import store

    began = time.time()
    monkeypatch.setattr(store, "boot_started", lambda: began)
    entered.boot()
    if (entry := entered.package.on_machine(EXTLINUX)).is_file():
        os.utime(entry, (began + 0.001, began + 0.001))


def _booted_bare(board, monkeypatch):
    """The machine in a boot after the one that wrote the generated label, that label booted, by the marker on the
    kernel's command line, and no camera bus up."""
    entered, _log = board("jetson")
    boots.lay(entered, ORIN_NX)
    _boot(entered, monkeypatch)
    stages.typed(["compose"])
    boots.fresh(entered, "a camera port")
    boots.lay(entered, "/proc/cmdline", b"root=PARTUUID=abc rw aliensense_label=aliensense_gen\n")
    _boot(entered, monkeypatch)

    return entered


def test_compose_stops_where_the_generated_label_booted_and_no_camera_bus_came_up(board, monkeypatch):
    """The generated label booted and the machine holds no camera bus: another reboot boots the same, so compose
    stops and names `--fdt`."""
    with stages.tree_nodes():
        entered = _booted_bare(board, monkeypatch)
        assert "      FDT /boot/dtb/kernel_tegra234-test.dtb\n" in _label(entered)
        stopped = stages.typed(["compose"])
    said = "\n".join((stopped.said, stopped.refused))
    assert stopped.rc == 1 and BARE in said, said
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


def _runs_and_waits(entered, monkeypatch) -> None:
    """Generation 1 runs on the machine's booted entry, and a compose of the declaration moved to cam1 with `--fdt`
    stops for the reboot: generation 2 waits for it."""
    from nxs import generations, store

    monkeypatch.setattr(store, "boot_id", lambda: "00000000-0000-4000-8000-000000000001")
    boots.lay(entered, ORIN_NX)
    stages.typed(["compose"])
    entered.declare(boots.moved(boots.rig_01("jetson"), "cam1"))
    named = stages.typed(["compose", "--fdt", ORIN_NX])
    assert named.rc == 3 and named.said.splitlines()[-1] == "host: reboot needed", named.said
    assert (generations.current().id, generations.waiting().id) == (1, 2), named.said


@pytest.mark.parametrize("edited", [False, True], ids=["same", "edited"])
def test_a_plain_compose_after_compose_fdt_stops_on_the_same_reboot(board, monkeypatch, edited):
    """The entry `--fdt` wrote waits for the reboot, and a plain compose wants no change of it. It ends on that
    reboot all the same and moves no root: the same declaration leaves generation 2 waiting, an edited one takes its
    place."""
    from nxs import generations

    entered, _log = board("jetson")
    with stages.tree_nodes():
        _runs_and_waits(entered, monkeypatch)
        if edited:
            entered.declare(boots.both(boots.rig_01("jetson")))
        again = stages.typed(["compose"])
    waits = 3 if edited else 2
    assert again.rc == 3 and again.said.splitlines()[-1] == "host: reboot needed", again.said
    assert not [line for line in again.said.splitlines() if line.startswith("cam")], again.said
    assert (generations.current().id, generations.waiting().id) == (1, waits), again.said
    assert [one.id for one in generations.every()] == [1, waits], again.said


def test_compose_fdt_after_a_bare_boot_names_its_generation_to_wait(board, monkeypatch):
    """The generated label booted with no camera bus, and `--fdt` names another device tree, as the refusal of a
    plain compose asks. The entry lands and its generation waits for the reboot."""
    from nxs import generations

    with stages.tree_nodes():
        _booted_bare(board, monkeypatch)
        named = stages.typed(["compose", "--fdt", ORIN_NX])
    assert named.rc == 3 and named.said.splitlines()[-1] == "host: reboot needed", named.said
    assert generations.waiting() is not None, named.said


def test_a_plain_compose_after_fdt_mended_a_bare_boot_stops_on_the_reboot(board, monkeypatch):
    """`--fdt` wrote the label in this boot, which has not booted it, so a plain compose does not say that it booted
    bare. It ends on the reboot, and the generation still waits. A boot of that label that brings up no camera bus
    again is refused, though another program dates the file again in it."""
    from nxs import generations

    with stages.tree_nodes():
        entered = _booted_bare(board, monkeypatch)
        named = stages.typed(["compose", "--fdt", ORIN_NX])
        again = stages.typed(["compose"])
        waits = generations.waiting()
        _boot(entered, monkeypatch)
        bare = stages.typed(["compose"])
    assert named.rc == 3 and named.said.splitlines()[-1] == "host: reboot needed", named.said
    assert again.rc == 3 and again.said.splitlines()[-2:] == [f"host: {EXTLINUX} waits for the next boot",
                                                              "host: reboot needed"], again.said
    assert waits is not None and generations.waiting() is None and generations.current().id == waits.id, bare.said
    assert bare.rc == 1 and BARE in bare.said, bare.said


def test_an_interrupt_after_fdt_mended_a_bare_boot_names_the_wait_and_is_what_the_person_sees(board, monkeypatch):
    from nxs import actions, generations

    with stages.tree_nodes():
        _booted_bare(board, monkeypatch)
        take = actions._root
        monkeypatch.setattr(actions, "_root", lambda step: take(step) and (_ for _ in ()).throw(KeyboardInterrupt()))
        ended = stages.typed(["compose", "--fdt", ORIN_NX])
    assert ended.rc == 128 + signal.SIGINT and "Traceback" not in ended.said, ended.said
    assert generations.waiting() is not None


def test_a_label_run_by_hand_after_a_bare_boot_is_refused_from_the_second_boot_on(board, monkeypatch):
    """The step was printed in one boot and run by hand in the next, and another program dates the file again in
    every boot. The boot it landed in cannot tell and asks one reboot more, and the next bare boot is refused."""
    from nxs.host import roles

    with stages.tree_nodes():
        entered = _booted_bare(board, monkeypatch)
        change = entered.package.loader().entry(ORIN_NX)
        roles.entry_step(change)
        _boot(entered, monkeypatch)
        boots.lay(entered, EXTLINUX, change.wanted[EXTLINUX])
        ended = [stages.typed(["compose"])]
        for _ in range(2):
            _boot(entered, monkeypatch)
            ended.append(stages.typed(["compose"]))
    assert [one.rc for one in ended] == [3, 1, 1] and BARE in ended[1].said, [one.said for one in ended]


def test_a_bare_boot_of_a_label_no_record_names_is_refused_after_one_reboot_more(board, monkeypatch):
    """The store's records of the boot files are gone, and another program dates extlinux.conf again in every boot, so
    nothing tells whether the boot read the label. Compose asks one reboot more, and the next bare boot is refused.
    Describe reads that judgement and records nothing."""
    from nxs import store

    def records():
        return sorted(path.read_bytes() for path in (store.state_dir() / "boot-files").iterdir())

    with stages.tree_nodes():
        entered = _booted_bare(board, monkeypatch)
        stages.typed(["compose", "--fdt", ORIN_NX])
        _boot(entered, monkeypatch)
        for record in (store.state_dir() / "boot-files").iterdir():
            record.unlink()
        stages.typed(["describe"])
        assert records() == []
        ended = [stages.typed(["compose"])]
        for _ in range(2):
            _boot(entered, monkeypatch)
            ended.append(stages.typed(["compose"]))
    assert [one.rc for one in ended] == [3, 1, 1] and BARE in ended[1].said, [one.said for one in ended]
