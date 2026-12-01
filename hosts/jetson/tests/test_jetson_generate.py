# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs generate` on the Jetson's fixture machine with its real scan and fake buses (`qb_bench`): what it prints,
its status and what each bus saw. A connector nothing answers on says nothing and ends nothing, and a declared port
whose boot table carries no row is a line of the scan. The QB on the USB is read before any connector is judged,
its connector is decided before any scan, and no bus of the connector it drives is opened, on a new declaration,
on a kept one that lacks it and on one that names it."""

import dataclasses

import pytest
import yaml

from conformance.tests import stages
from hosts.jetson.tests.qb_bench import (CSI_ROWS, KEPT, LOG_PORT, NODE_ID, PORT,  # noqa: F401 (fixtures by import)
                                         bench, machine, said, usb_video_rows)

#: A declaration with an NXS Hub on each camera connector.
BOTH = {"nxs": "1.3", "nodes": {"host": {"type": "jetson"}, "nxs-hub-cam0": {"type": "maxim,max96792a"},
                                "nxs-hub-cam1": {"type": "maxim,max96792a"}},
        "connections": {"nxs-hub-cam0.csi": ["host.cam0"], "nxs-hub-cam1.csi": ["host.cam1"]}}
#: A declaration with an NXS Hub on cam1 alone.
ON_CAM1 = {"nxs": "1.3", "nodes": {"host": {"type": "jetson"}, "nxs-hub-cam1": {"type": "maxim,max96792a"}},
           "connections": {"nxs-hub-cam1.csi": ["host.cam1"]}}


def serve_csi(on, **changed) -> None:
    """The QB of the bench `on` serves its CSI rows with the fields `changed`."""
    from nxs.personality._libnxs_cyphal import RegisterValue
    from nxs.records.outputs import decode_rows, encode_rows

    rows = encode_rows([dataclasses.replace(row, **changed) for row in decode_rows(b"".join(CSI_ROWS))])
    on.node.set("aliensense.nxs.outputs.0", RegisterValue("natural8", tuple(usb_video_rows() + rows)), mutable=False,
                persistent=False)


def test_a_kept_declaration_with_nothing_on_cam1_ends_0_and_says_nothing_of_cam1(bench):  # noqa: F811
    bench(qb=False, declared=KEPT)

    typed = stages.typed(["generate"])

    assert typed.rc == 0, typed.said
    assert not [line for line in said(typed) if "cam1" in line], typed.said


def test_no_declaration_with_an_nxs_hub_on_cam0_and_nothing_on_cam1_seeds_cam0(bench, tmp_path):  # noqa: F811
    bench(qb=False)

    typed = stages.typed(["generate"])

    assert typed.rc == 0, typed.said
    doc = yaml.safe_load((tmp_path / "machine" / "config" / "suite.yaml").read_text())
    assert doc["connections"]["nxs-hub-cam0.csi"] == ["host.cam0"], typed.said
    assert not [line for line in said(typed) if "cam1" in line], typed.said


def test_a_declared_port_whose_table_carries_no_row_is_a_line_of_the_scan(bench, monkeypatch,  # noqa: F811
                                                                           tmp_path):
    """With no cam personality installed, the kept NXS Hub on cam0 carries no sensor: the scan says so in its
    lines and the run goes on to its end."""
    from nxs import discovery

    bench(qb=False, declared=KEPT)
    (tmp_path / "no personality").mkdir()
    monkeypatch.setenv(discovery.PERSONALITIES_ENV, str(tmp_path / "no personality"))
    discovery.forget_modules()

    typed = stages.typed(["generate"])

    assert typed.rc == 0, typed.said
    assert "nxs host: no capture modes for cam0: NXS Hub 'nxs-hub-cam0' carries no sensor" in typed.said, typed.said


def test_the_bench_on_its_kept_declaration_names_the_qb_on_cam1_and_opens_no_cam1_bus(bench,  # noqa: F811
                                                                                      tmp_path):
    from nxs.personality.buses import BY_ID

    on = bench(declared=KEPT)
    path = tmp_path / "machine" / "config" / "suite.yaml"
    before = path.read_text()

    typed = stages.typed(["generate"])

    assert typed.rc == 0, typed.said
    assert (f"nxs-module-cam1 on serial {BY_ID}/{PORT} node {NODE_ID} describes 2 camera streams; its cable "
            f"reaches host.cam1") in said(typed), typed.said
    assert (f"nxs-module-cam1 on serial {BY_ID}/{PORT} node {NODE_ID} drives host.cam1 and is not declared — "
            f"declare it in {path}, then nxs compose") in said(typed), typed.said
    assert on.seen("cam1") == [], typed.said
    assert path.read_text() == before
    answered = yaml.safe_load((path.parent / "hardware.yaml").read_text())
    assert answered["connections"][f"host.{PORT}"] == ["nxs-module-cam1.serial"]
    assert answered["connections"]["nxs-hub-cam1.csi.csi"] == ["host.cam1.csi"]


def test_the_bench_with_the_connector_named_seeds_cam0_from_its_scan_and_cam1_from_the_qb(bench,  # noqa: F811
                                                                                          tmp_path):
    on = bench()

    typed = stages.typed(["generate", "cam1"])

    assert typed.rc == 0, typed.said
    doc = yaml.safe_load((tmp_path / "machine" / "config" / "suite.yaml").read_text())
    assert sorted(doc["nodes"]) == ["host", "nxs-hub-cam0", "nxs-hub-cam1", "nxs-module-cam1"], typed.said
    assert doc["connections"]["nxs-hub-cam0.csi"] == ["host.cam0"]
    assert doc["connections"]["nxs-hub-cam1.csi.csi"] == ["host.cam1.csi"]
    assert doc["connections"][f"host.{PORT}"] == ["nxs-module-cam1.serial"]
    assert on.seen("cam1") == [], typed.said


def test_the_bench_with_no_declaration_and_no_word_ends_before_any_scan_naming_the_word(bench,  # noqa: F811
                                                                                        tmp_path):
    on = bench()

    typed = stages.typed(["generate"])

    assert (typed.rc, said(typed)) == (1, [f"nxs generate: {PORT}: its csi output fits cam0 and cam1, and no host "
                                           f"senses which one its cable reaches: nxs generate cam0, or nxs generate "
                                           f"cam1"]), typed.said
    assert (on.seen("cam0"), on.seen("cam1")) == ([], [])
    assert not (tmp_path / "machine" / "config" / "suite.yaml").exists()


def test_a_second_generate_on_the_seeded_declaration_writes_nothing_and_opens_no_cam1_bus(bench,  # noqa: F811
                                                                                         tmp_path):
    path = tmp_path / "machine" / "config" / "suite.yaml"
    on = bench()
    assert stages.typed(["generate", "cam1"]).rc == 0
    seeded = path.read_text()

    typed = stages.typed(["generate"])

    assert typed.rc == 0, typed.said
    assert path.read_text() == seeded
    assert "is not declared" not in typed.said, typed.said
    assert on.seen("cam1") == [], typed.said


def test_the_log_port_listed_first_sees_no_byte_and_the_cyphal_port_is_read(bench):  # noqa: F811
    """The QB's text log port is listed before its Cyphal port. The tool opens the log port with the real libnxs,
    hears no heartbeat there and sends it nothing; on the Cyphal port it asks the node that beats for its
    identity, then reads its output registers up to the first it serves none of, and its generation."""
    on = bench()

    typed = stages.typed(["generate", "cam1"])

    assert typed.rc == 0, typed.said
    assert "scan:" not in typed.said, typed.said
    assert on.logged() == b""
    assert on.calls(LOG_PORT) == ["open", "listen", "close"]
    assert on.calls(PORT) == ["open", "listen", "get_info", "close", "open", "read aliensense.nxs.outputs.0",
                              "read aliensense.nxs.outputs.1", "read aliensense.nxs.generation", "close"]


def test_a_kept_declaration_that_names_the_qb_under_its_own_names_says_it_is_declared(bench,  # noqa: F811
                                                                                       tmp_path):
    """The declaration joins the QB's Cyphal port and cam1 to the QB and its NXS Hub under names of its own: the run
    names nothing undeclared, lays no second NXS Module and opens no bus of cam1."""
    path = tmp_path / "machine" / "config" / "suite.yaml"
    on = bench()
    assert stages.typed(["generate", "cam1"]).rc == 0
    path.write_text(path.read_text().replace("nxs-module-cam1", "qb").replace("nxs-hub-cam1", "qb-hub"))
    kept = path.read_text()

    typed = stages.typed(["generate"])

    assert typed.rc == 0, typed.said
    assert "is not declared" not in typed.said, typed.said
    assert path.read_text() == kept
    assert on.seen("cam1") == [], typed.said

@pytest.mark.parametrize("read", ["silent", "no rows"])
def test_a_second_generate_where_the_qb_is_not_read_opens_no_cam1_bus(bench, read):  # noqa: F811
    """The seeded declaration names the QB on cam1. The QB beats no heartbeat, or serves no output rows, so the run
    reads nothing of it: the scan of what answers, which hardware.yaml holds, still opens no bus of cam1."""
    from nxs.personality._libnxs_cyphal import RegisterValue

    on = bench()
    assert stages.typed(["generate", "cam1"]).rc == 0
    if read == "silent":
        on.node.set_silent(True)
    else:
        on.node.set("aliensense.nxs.outputs.0", RegisterValue("empty", ()), mutable=False, persistent=False)

    typed = stages.typed(["generate"])

    assert typed.rc == 0, typed.said
    assert on.seen("cam1") == [], typed.said

def test_a_machine_that_boots_no_camera_bus_says_so_and_ends_0(bench, monkeypatch, tmp_path):  # noqa: F811
    """Neither connector's bus stands on the machine and none opens: the unconnected ports say nothing, and the run
    says that no camera bus is booted, with the command that boots them."""
    import errno

    from nxs import _libnxs

    bench(qb=False)
    for connector in ("cam0", "cam1"):
        (tmp_path / "machine" / "dev" / f"i2c-{connector}").unlink()

    def absent(cls, path):
        raise FileNotFoundError(errno.ENOENT, "No such file or directory", path)

    monkeypatch.setattr(_libnxs.Bus, "open", classmethod(absent))

    typed = stages.typed(["generate"])

    assert typed.rc == 0, typed.said
    assert said(typed)[:2] == ["no camera bus is booted", "  - nxs compose"], typed.said


@pytest.mark.parametrize("declared, changed, fact", [
    (BOTH, {}, "every camera connector holds what the declaration names"),
    (ON_CAM1, {"lanes": 4},
     "no free camera connector takes its csi output: cam0 takes 2 lanes, and the device sends 4"),
], ids=["every connector declared", "no free connector fits"])
def test_a_kept_declaration_where_no_connector_is_decided_for_the_qb_says_so_and_ends_0(bench, tmp_path,  # noqa: F811
                                                                                        declared, changed, fact):
    """No connector can be decided for the QB on a kept declaration: the run names the QB, the reason and the next
    step in one line, scans the declared roots, writes hardware.yaml and ends 0."""
    from nxs.personality.buses import BY_ID

    on = bench(declared=declared)
    serve_csi(on, **changed)
    path = tmp_path / "machine" / "config" / "suite.yaml"
    before = path.read_text()

    typed = stages.typed(["generate"])

    assert typed.rc == 0, typed.said
    assert (f"nxs-module on serial {BY_ID}/{PORT} node {NODE_ID}: {fact} — declare it in {path}, then "
            f"nxs compose") in said(typed), typed.said
    assert said(typed)[-1].startswith(f"kept {path}; "), typed.said
    assert on.seen("cam1") != [], typed.said
    assert path.read_text() == before
    assert (path.parent / "hardware.yaml").exists()


def test_a_kept_declaration_with_the_connector_named_that_holds_a_node_is_refused(bench, tmp_path):  # noqa: F811
    bench(declared=BOTH)

    typed = stages.typed(["generate", "cam1"])

    path = tmp_path / "machine" / "config" / "suite.yaml"
    assert (typed.rc, said(typed)) == (1, [f"nxs generate: {PORT}: cam1 holds what the declaration names",
                                           f"  - declare it in {path}, then nxs compose"]), typed.said
    assert not (tmp_path / "machine" / "config" / "hardware.yaml").exists()


def test_no_declaration_where_no_connector_takes_the_qb_is_refused_before_any_scan(bench, tmp_path):  # noqa: F811
    on = bench()
    serve_csi(on, rate_mbps=2500)

    typed = stages.typed(["generate"])

    assert typed.rc == 1, typed.said
    assert said(typed)[0].startswith(f"nxs generate: {PORT}: no free camera connector takes its csi output: cam0 "
                                     f"takes 100 to 2400 Mbps, and the device sends 2500 Mbps"), typed.said
    assert said(typed)[1:] == ["  - nxs describe nxs-module"], typed.said
    assert (on.seen("cam0"), on.seen("cam1")) == ([], [])
    assert not (tmp_path / "machine" / "config" / "suite.yaml").exists()
