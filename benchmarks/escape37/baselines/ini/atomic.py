"""
Atomic (per-line) diff over the INI projection.

This is the single source of truth for the *atomic* layer of dexpidiff: the
section-aware, per-line comparison of two INI projections. Everything that
reports "which projection lines changed" builds on :func:`atomic_change_lines`;
the human-readable ``---``/``+++`` text report (:func:`diff_sections`) and the
CLI's ``-a``/``--atomic`` output are just different projections of it.

A DEXPI document is first projected to INI (see :mod:`.projection`). The
atomic diff operates on that projection: section headers (``[a.b.c]``) group
lines, and a line is a projection record (a bare name, or a ``key = value``
attribute). Lines that are pure identifiers (``id`` / ``id=...``) and blank
lines are dropped up front -- they are noise, not signal.
"""

from __future__ import annotations

import difflib
from pathlib import Path

# A changed projection line: (kind, text) where kind is ``"-"`` (removed in the
# new revision) or ``"+"`` (added in the new revision).
AtomicLine = tuple[str, str]


def file_to_sections_ordered(filename: Path) -> tuple[list[str], dict[str, list[str]]]:
    """
    Read an INI projection and split it into sections.

    A section begins whenever a ``[section]`` header appears.

    Returns:
      - ordered list of section names (in file order),
      - dict mapping section name -> list of lines.

    Pure identifier lines (``id`` / ``id=...``) and blank lines are skipped --
    they carry no engineering signal.
    """
    sections: dict[str, list[str]] = {}
    order: list[str] = []
    current_section: str | None = None

    for raw_line in filename.read_text(encoding="utf-8").split("\n"):
        line = raw_line.strip()
        # skip id attributes and empty lines
        if line.startswith("id") or len(line) == 0:
            continue
        # new section begins
        if line.startswith("["):
            current_section = line.lstrip("[").rstrip("]")
            sections[current_section] = []
            order.append(current_section)
        else:
            if current_section is None:
                # Document begins without a section -> synthetic first section
                current_section = "__NO_SECTION__"
                sections[current_section] = []
                order.append(current_section)
            sections[current_section].append(line)

    return order, sections


def atomic_change_lines(file1: str, file2: str, *, level: int = -1) -> list[AtomicLine]:
    """
    Core atomic comparison: the per-line change set between two INI revisions.

    Walks the sections of ``file1`` (in order) followed by any sections only
    present in ``file2`` (in ``file2`` order), diffs each section's lines with
    ``difflib.unified_diff``, and yields every changed line as ``(kind, text)``
    -- ``kind`` is ``"-"`` for a line removed in the new revision and ``"+"``
    for a line added. Context lines are dropped; only the +/- records survive.

    ``level`` limits the comparison to sections of hierarchy depth <= ``level``
    (``-1`` = no limit), matching the CLI's ``--depth``/``--toplevel``.

    This is the single source of truth: both the human-readable report
    (:func:`diff_sections`) and the evaluation's atomic metric are built from
    these same lines, so they can never disagree about *what changed*.
    """
    order1, sec1 = file_to_sections_ordered(Path(file1))
    order2, sec2 = file_to_sections_ordered(Path(file2))

    seen = set(order1)
    final_order = order1 + [s for s in order2 if s not in seen]

    changes: list[AtomicLine] = []
    for section in final_order:
        if level != -1 and len(section.split(".")) > level:
            continue
        text1 = sec1.get(section, [])
        text2 = sec2.get(section, [])
        for line in difflib.unified_diff(text1, text2, fromfile="", tofile="", lineterm=""):
            # Drop the --- / +++ file headers. A removed line whose *content*
            # starts with another ``-`` (e.g. ``--foo``) would read as ``---``;
            # the CLI report has always treated that as a header, so mirror it
            # here to keep the two projections byte-for-byte in agreement.
            if line.startswith("---") or line.startswith("+++"):
                continue
            if line.startswith("-"):
                changes.append(("-", line[1:]))
            elif line.startswith("+"):
                changes.append(("+", line[1:]))
    return changes


def diff_sections(
    file1: str,
    file2: str,
    *,
    show_unchanged: bool = False,
    level: int = -1,
    display1: str | None = None,
    display2: str | None = None,
) -> str:
    """
    Human-readable, section-grouped atomic diff as a single text block.

    Prints a ``---``/``+++`` header (using ``display1``/``display2`` when given,
    e.g. so an XML input converted to a temp INI still reports its original
    name) followed by, for each changed section, an ``===== [ section ] =====``
    header and that section's unified diff. With ``show_unchanged=True`` the
    sections that are identical are also listed with a ``(no changes)`` marker.

    ``level`` limits the report to sections of hierarchy depth <= ``level``
    (``-1`` = no limit).
    """
    order1, sec1 = file_to_sections_ordered(Path(file1))
    order2, sec2 = file_to_sections_ordered(Path(file2))

    # Final order:
    #   1. all sections from file1 in file1 order
    #   2. sections only in file2, in file2 order
    seen = set(order1)
    final_order = order1 + [s for s in order2 if s not in seen]

    output: list[str] = []
    # display names default to the actual file paths
    output.append(f"--- {display1 if display1 is not None else file1}")
    output.append(f"+++ {display2 if display2 is not None else file2}")

    for section in final_order:
        section_level = len(section.split("."))
        if level != -1 and section_level > level:
            continue

        text1 = sec1.get(section, [])
        text2 = sec2.get(section, [])

        diff = difflib.unified_diff(text1, text2, fromfile="", tofile="", lineterm="")

        diff_list = [
            line for line in diff if not line.startswith("---") and not line.startswith("+++")
        ]

        if show_unchanged and (not diff_list):
            output.append(f"\n===== [ {section} ] =====")
            output.append("(no changes)")
        elif diff_list != []:
            output.append(f"\n===== [ {section} ] ====")
            output.extend(diff_list)

    return "\n".join(output)
