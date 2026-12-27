# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The step of a convergence that commits an NXS Pod's own rows, the parameters its node declares, through its NXS Pod
door (`converge_rows`)."""

from typing import Dict, Mapping, Optional, Tuple

from nxs.suite.schema import PodSpec
from nxs.suite.views import declared_rows, pod_door, rows_drift


def converge_rows(pod: PodSpec, transport, report, would: str, dry_run: bool):
    """Commit the rows the pod node declares where the pod serves another
    value, through its pod door, then persist them (`STORE_PERSIST`), so
    they hold across a power cycle. The drifting rows of one owner and one
    kind are one commit: the pod judges a commit whole, the CAN rates as
    the pair it leaves in effect. A row the pod serves none of fails the
    pod, naming the rows it serves; a commit the pod does not apply fails
    it, naming the rows and the pod's reason; a route that reaches no pod
    door leaves the rows with a note."""
    drift = rows_drift(pod, transport)
    if drift is None:
        names = ", ".join(sorted(declared_rows(pod)))
        report.notes.append(f"rows {names}: an NXS Pod's parameters commit through its NXS Pod door, and "
                            f"{report.link} reaches none")
        return
    if _unserved(drift, report) or not drift:
        return
    if dry_run:
        for name, (want, live) in sorted(drift.items()):
            report.actions.append(f"{would}set {name} {live}→{want}")
        return
    if _rows_committed(transport, report, drift):
        transport.commission()


def _unserved(drift: Mapping[str, Tuple[int, Optional[int]]], report) -> bool:
    """Whether a row of `drift` is one the pod serves none of: the pod's report failed, naming them."""
    unknown = sorted(name for name, (_want, live) in drift.items() if live is None)
    if unknown:
        report.ok = False
        report.error = (f"{', '.join(unknown)}: the NXS Pod serves no such row "
                        f"(nxs describe nxs-pod on the NXS Pod names the rows it serves)")
        return True

    return False


def _rows_committed(transport, report, drift: Mapping[str, Tuple[int, Optional[int]]]) -> bool:
    """Whether the pod applied each commit of the rows of `drift` through its pod door, one per owner and
    kind; the report fails at the first row the door serves none of, or commit it does not apply."""
    from nxs.personality._libnxs_map import find_row

    with pod_door(transport) as door:
        rows, owners = door.rows(), door.owners()
        commits: Dict[Tuple[int, int], Dict[int, int]] = {}
        for name, (want, _live) in sorted(drift.items()):
            index = find_row(rows, name)
            if index is None:
                report.ok = False
                report.error = f"{name} {want}: the NXS Pod door serves no row {name}"
                return False
            commits.setdefault((owners[index], int(rows[index].kind)), {})[index] = int(want)
        for (_owner, kind), staged in commits.items():
            if not _committed(door, rows, kind, staged, drift, report):
                return False

    return True


def _committed(door, rows, kind: int, staged: Mapping[int, int], drift: Mapping[str, Tuple[int, Optional[int]]],
               report) -> bool:
    """Whether the pod applied the commit of the rows `staged` of one kind, each set said; the report fails,
    naming the rows and the pod's reason, where it did not."""
    from nxs.personality._libnxs_map import MapRefused, MapState
    from nxs.camera.pod_source import door_text

    named = ", ".join(f"{rows[index].name} {value}" for index, value in staged.items())
    try:
        state, error = door.commit(staged, kind)
    except MapRefused as exc:
        report.ok = False
        report.error = f"{named}: {exc}"
        return False
    if state != MapState.READY:
        report.ok = False
        report.error = f"{named}: the NXS Pod did not apply the commit ({door_text(state, error)})"
        return False
    # A row reads as set once the pod applied its commit, never before.
    for index, value in staged.items():
        name = rows[index].name
        report.actions.append(f"set {name} {drift[name][1]}→{value}")

    return True
