# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""`nxs check` and the findings `nxs describe` prints: validate the declaration against the blocks' facts
without touching a register. The shipped schema judges its shape, its loader its graph's laws, and then
every finding of the loaded rig (`check`): each node placed nowhere (in no root's tree and on no route of
the host), each declared value its block's options refuse, each root's compose refusals and, where the owner
is booted here, its owner's findings. A finding names the node it is about (`nodes.<name>...`)."""

from __future__ import annotations

import os
from typing import List

from nxs import blocks, root_consumers, roots
from nxs.finding import Finding


def shape_findings(path: str) -> list:
    """The declaration's schema findings (shape only), on the document the
    parser reads (`read_declaration`); read failures and malformed YAML are
    findings too."""
    from nxs import schemas
    from nxs.suite.schema import DeclarationError, read_declaration

    try:
        raw = read_declaration(path)
    except DeclarationError as e:
        return [Finding("", str(e))]
    if raw is None:
        return [Finding("", f"{path}: empty declaration")]
    return schemas.findings(raw, schemas.SUITE, where=path)


def _declaration_finding(error) -> Finding:
    """A loader refusal as a finding: its fact names the YAML path first."""
    where, sep, fact = error.fact.partition(": ")
    if not sep:
        where, fact = "", error.fact
    return Finding(where, fact, error.alternatives)


def check(rig, booted: bool = True) -> List[Finding]:
    """Every finding of the loaded declaration `rig`: its loader's (its laws' one refusal among them), each
    node placed nowhere, each row its block's options refuse unless a compose refusal names that place,
    each root's compose refusals and, where `booted`, its owner's findings against this machine as booted."""
    from nxs.suite import views

    judged: List[Finding] = []
    for root in (root for root in rig.roots if _composes(rig, root)):
        composed, refused = _composed(rig, root)
        judged += _booted(rig, root, composed) if composed is not None and booted else refused
    named = {finding.where for finding in judged}
    offered = [finding for finding in views.findings(rig) if finding.where not in named]
    return [*rig.findings, *_unconnected(rig), *offered, *judged]


def _composes(rig, root) -> bool:
    """Whether `root` is composed: every block of its tree is found (views names a claim that raised at
    the node's type), and its owner's block names a root at its port, as `compile_roots` asks."""
    try:
        for name in roots.tree(rig.graph, root, roots.Composition()):
            blocks.find(rig.graph.nodes[name].type)
    except Exception:        # noqa: BLE001 (views.findings names whatever the claim raised)
        return False
    view = roots.RootView(rig.graph, root, roots.tree(rig.graph, root, roots.Composition()), roots.Composition())
    named = getattr(blocks.find(rig.graph.nodes[root.owner].type), "name", None)
    return not callable(named) or named(root.port, view) is not None


def _composed(rig, root):
    """`root` composed dry and no finding, or None and its refusal and each in `also`, at their places."""
    try:
        return roots.compose(rig.graph, root), []
    except blocks.Refused as refused:
        return None, [Finding(r.where, r.fact, r.alternatives) for r in (refused, *refused.also)]


def _booted(rig, root, composed) -> List[Finding]:
    """The owner block's `booted(composed)`, unread; none where it states none or `here` fails."""
    owner = rig.graph.nodes[root.owner]
    block = blocks.find(owner.type)
    asked = getattr(block, "booted", None)
    return list(asked(composed)) if callable(asked) and block.here(owner) else []


def _unconnected(rig) -> List[Finding]:
    """Each node in no root's tree, no consumer of a root (`root_consumers.drawn`), owning no unconnected
    port (`roots.unconnected`) and reached by the converge by no route of the host (`pods.converged`)."""
    from nxs.personality import pods

    placed = {root.owner for root in roots.unconnected(rig.graph)}
    for root in rig.roots:
        view = roots.RootView(rig.graph, root, roots.tree(rig.graph, root, roots.Composition()), roots.Composition())
        placed |= {*view.tree, *root_consumers.drawn(view)}
    placed |= set(pods.converged(rig.graph, rig.roots, rig.path))
    return [Finding(f"nodes.{name}", f"no root's tree holds {name}: no connection reaches it from an owner",
                    [f"drop nodes.{name}"]) for name in rig.graph.nodes if name not in placed]


def check_declaration(path: str) -> list:
    """Every finding for the declaration at `path`: the loader's refusal, else the shipped schema's
    findings, else every finding of the loaded rig (`check`). Empty means IN TUNE."""
    from nxs.suite.schema import DeclarationError, load

    if not os.path.exists(path):
        return [Finding("", f"no declaration at {path}")]
    try:
        rig = load(path)
    except DeclarationError as e:
        return [_declaration_finding(e)]
    except OSError as e:
        return [Finding("", f"{path}: {e.strerror or e}")]

    return shape_findings(path) or check(rig)


def loaded_declaration(path: str) -> tuple:
    """The declaration at `path` judged by the one check `nxs compose`,
    `nxs describe` and nxsd's read of a generation share: the strict parser
    (`suite.schema.load`) with the first finding of its laws, then the
    shipped schema (`shape_findings`). The parser's refusal is the one a
    user reads, since it names the key or value at fault; the schema judges
    only a file the parser loads. `(rig, [])` where both pass, else
    `(None, the findings)`."""
    from nxs.suite.schema import DeclarationError, load

    try:
        rig = load(path)
    except DeclarationError as e:
        return None, [_declaration_finding(e)]
    except OSError as e:
        return None, [Finding("", f"{path}: {e.strerror or e}")]
    findings = list(rig.findings[:1]) or shape_findings(path)
    return (None, findings) if findings else (rig, [])
