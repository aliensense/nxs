# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The automatic flow of a QB on a Jetson's USB, on the Jetson's fixture machine with its real scan and fake buses
(`qb_bench`): `nxs generate cam1` seeds the declaration, then `nxs compose` with no flag composes cam1's
receive-only port. The QB answers as an NXS device at node 125 from the test library's Cyphal node and serves its
five output rows, three USB video rows before its two CSI rows, all in one outputs register. The CSI rows are the
QB's own bytes. The scan finds a plain NXS Hub on cam0. The compose reads the rows over the by-id port the seed
names, writes cam1's passive boot files and ends on the reboot. It sends the QB nothing: the QB runs the graph it
stores. The seed draws no topic for cam1, and `nxs describe` prints cam1 whether the QB answers or not. No command
of the flow opens cam1's bus."""

import sys

import pytest
import yaml

from conformance.tests import stages
from hosts.jetson.tests.qb_bench import (GENERATION, NODE_ID, PORT, bench, machine,  # noqa: F401 (fixtures by import)
                                         said)


def test_generate_then_compose_with_no_flag_composes_cam1_and_sends_the_qb_nothing(bench, tmp_path):  # noqa: F811
    from nxs import generations
    from nxs.personality.buses import BY_ID

    on = bench()
    seeded = stages.typed(["generate", "cam1"])
    composed = stages.typed(["compose"])

    assert seeded.rc == 0, seeded.said
    assert (f"nxs-module-cam1 on serial {BY_ID}/{PORT} node {NODE_ID} describes 2 camera streams; its cable "
            f"reaches host.cam1") in said(seeded), seeded.said
    doc = yaml.safe_load((tmp_path / "machine" / "config" / "suite.yaml").read_text())
    assert doc["connections"]["nxs-hub-cam1.csi.csi"] == ["host.cam1.csi"]
    assert doc["connections"][f"host.{PORT}"] == ["nxs-module-cam1.serial"]
    assert composed.rc == 3 and "cam1: reboot needed" in said(composed), composed.said
    cam1 = generations.current().root("cam1")
    assert cam1.consumers == ()
    assert (cam1.facts["described_by"], cam1.facts["described_generation"]) == ("nxs-module-cam1", GENERATION.hex())
    assert on.clients == [] and on.node.counters() == (0, 0)
    assert ("nxs-module-cam1: describes the streams of cam1 and runs its own graph; compose sends it nothing"
            in said(composed)), composed.said
    change = _change(on.machine, "cam1")
    assert change.installed == change.wanted, sorted(change.wanted)
    assert _change(on.machine, "cam0") is None, "cam0's NXS Hub carries no camera, so its port boots no file"
    assert not [end for end in doc["connections"] if end.startswith("host.cam1.frames")]
    assert on.seen("cam1") == [], composed.said


def _change(entered, port: str):
    """The boot-table change of the current generation's port `port`, as the machine stands now, None for a port that
    boots no file."""
    from nxs import generations
    from nxs.host import roles
    from nxs.host.solved import HostSolved

    generation = generations.current()
    view = generations.View.of(generation, "host", entered.host.family)
    solved = HostSolved.of(generation.root(port), port, entered.package, view)
    return roles.boot_change(entered.package, solved)


@pytest.mark.parametrize("answers", [True, False])
def test_describe_prints_cam1_whether_the_qb_answers_or_not(bench, answers):  # noqa: F811
    on = bench()
    assert stages.typed(["generate", "cam1"]).rc == 0
    stages.typed(["compose"])
    on.node.set_silent(not answers)

    described = stages.typed(["describe"])
    port = stages.typed(["describe", "cam1"])

    for typed in (described, port):
        assert "Traceback" not in typed.said, typed.said
        assert "cam1" in typed.said, typed.said
    assert on.seen("cam1") == []


def test_a_holder_at_its_start_refuses_cam1_where_the_qb_holds_another_generation(bench, monkeypatch):  # noqa: F811
    """The holder reads the QB's hash over the route the generation's declaration names: a QB that holds
    another generation than cam1 pins refuses cam1 alone, in one line."""
    from nxs import generations, holder
    from nxs.personality._libnxs_cyphal import RegisterValue

    on = bench()
    assert stages.typed(["generate", "cam1"]).rc == 0
    stages.typed(["compose"])
    other = bytes.fromhex("81c2e0aa") + bytes(12)
    on.node.set("aliensense.nxs.generation", RegisterValue("natural8", tuple(other)), mutable=False,
                persistent=False)
    monkeypatch.setattr(sys, "argv", ["/usr/bin/nxs", "compose"])
    lines = []
    held = holder.Holder.take(lines.append)
    try:
        current = generations.current()
        held.load(current)
    finally:
        held.close()

    assert [str(line) for line in lines if " pins " in str(line)] == [
        f"cam1: nxs-module-cam1 holds generation 81c2e0aa, and generation {current.id} pins 3fa9c2d1\n"
        f"  - nxs compose"]
    assert on.seen("cam1") == []


@pytest.mark.parametrize("answers", [True, False])
def test_describe_judges_cam1s_boot_table_by_the_generation_compose_wrote(bench, monkeypatch, answers):  # noqa: F811
    """Once the machine booted the files compose installed, `nxs describe` and `nxs describe cam1` name no boot
    table and no `nxs compose`, whether the QB answers or not: the boot table is judged from the generation's
    entries, and no device is read for it. A cam1 overlay changed by hand is named with `nxs compose`."""
    from nxs import store

    on = bench()
    assert stages.typed(["generate", "cam1"]).rc == 0
    assert stages.typed(["compose"]).rc == 3
    monkeypatch.setattr(store, "boot_id", lambda: "the next boot")
    on.node.set_silent(not answers)

    for typed in (stages.typed(["describe"]), stages.typed(["describe", "cam1"])):
        assert "boot table" not in typed.said and "nxs compose" not in typed.said, typed.said

    overlay = next(path for path in _change(on.machine, "cam1").wanted if "cam1" in path)
    on.machine.package.on_machine(overlay).write_bytes(b"dtbo:another table")
    described = stages.typed(["describe"])
    assert f"  ! nodes.host.parameters.cam1_lanes: {overlay} holds another boot table than the generation's" in (
        said(described)), described.said
    assert "  - nxs compose" in said(described)


def test_up_on_the_booted_generation_opens_no_cam1_bus(bench, monkeypatch):  # noqa: F811
    """Once the machine booted the files compose installed, `nxs up` brings the generation up and holds no bus of
    cam1, whose NXS Hub the QB's module drives."""
    from nxs import store

    on = bench()
    assert stages.typed(["generate", "cam1"]).rc == 0
    assert stages.typed(["compose"]).rc == 3
    monkeypatch.setattr(store, "boot_id", lambda: "the next boot")

    typed = stages.typed(["up"])

    assert "Traceback" not in typed.said, typed.said
    assert on.seen("cam1") == [], typed.said


def test_freeze_on_the_seeded_declaration_opens_no_cam1_bus(bench):  # noqa: F811
    """`nxs generate --freeze --dry-run` reads each root this machine owns once and holds no bus of cam1."""
    on = bench()
    assert stages.typed(["generate", "cam1"]).rc == 0

    typed = stages.typed(["generate", "--freeze", "--dry-run"])

    assert "Traceback" not in typed.said, typed.said
    assert typed.rc == 0, typed.said
    assert on.seen("cam1") == [], typed.said
    assert on.calls(PORT)[9:] == [], typed.said
