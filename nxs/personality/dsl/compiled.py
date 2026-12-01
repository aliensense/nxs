"""What a compile yields: the execution model, the compiled personality, its report, and the measure loop's `Sample`."""

from __future__ import annotations

from nxs.personality.dsl.fields import MAX_PARAMS, MAX_PATCH_SITES, MAX_TRAILER_SIZE, VM_MAX_PROGRAM_SIZE
from nxs.image_model import CompiledDriver, ExecutionModel, ProbeAssertion

__all__ = ["CompiledDriver", "ExecutionModel", "ProbeAssertion", "Sample", "compile_report"]


def compile_report(compiled: CompiledDriver) -> str:
    """The bytecode budget of a compiled personality as text: one line per
    budget entry, the totals, and the caps. A cam personality's report
    names each select() block and its dispatch overhead."""
    lines = []
    for label, size in compiled.budget:
        lines.append(f"  {label:<40} {size:>5} B")
    used = len(compiled.bytecode)
    lines.append(f"  {'bytecode':<40} {used:>5} B of {VM_MAX_PROGRAM_SIZE} "
                 f"({100 * used // VM_MAX_PROGRAM_SIZE}%)")
    sites = {}
    for entry in compiled.patch_map:
        sites[entry.param_name] = sites.get(entry.param_name, 0) + 1
    lines.append(f"  {'params':<40} {len(compiled.params):>5} of {MAX_PARAMS}"
                 + (", patch sites " + ", ".join(
                     f"{name} {n}/{MAX_PATCH_SITES}" for name, n in sites.items())
                    if sites else ""))
    trailer = 1 + sum(3 + len(payload) for _, payload in compiled.trailer)
    lines.append(f"  {'descriptor trailer':<40} {trailer:>5} B of {MAX_TRAILER_SIZE}")
    return "\n".join(lines)


class Sample:
    """Marker returned by measure() to signal 'commit sample buffer'."""

    def __init__(self, raw=None):
        self.raw = raw


