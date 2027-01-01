"""The "dexpidiff INI" baseline, frozen.

This is the line-based prototype that preceded ``pydexpi.diff``: a DEXPI model is projected to
INI text (:mod:`.projection`), compared per line (:mod:`.atomic`), and the changed lines are
aggregated into high-level changes with Hensel's hlcAgg (:mod:`.semantic`).

The paper reports its counts next to those of pyDEXPI, so its behaviour must not change: a fix
here would silently move published numbers. Use ``pydexpi.diff`` for everything else.
"""

from benchmarks.escape37.baselines.ini.atomic import atomic_change_lines, diff_sections
from benchmarks.escape37.baselines.ini.projection import write_projection
from benchmarks.escape37.baselines.ini.semantic import format_semantic_diff, hlc_agg

__all__ = [
    "atomic_change_lines",
    "diff_sections",
    "format_semantic_diff",
    "hlc_agg",
    "write_projection",
]
