"""The engineering-category report: a ``DiffResult`` grouped by DEXPI class family.

A reviewer reading a diff wants the changes by *what they concern* -- a vessel, a valve, an
instrument loop -- not by *what kind of change* the engine happened to find. This module renders
that view: a text report over a ``DiffResult`` whose sections are the DEXPI 2.0.1 class families
(equipment, actuation, loops, instrumentation, sensors, piping), each object labelled by its tag.

Category classification
-----------------------
Every entry carries its object's class name (``object_type``). The families are the subclasses of
a small set of anchor classes, and those families are pairwise disjoint in DEXPI 2.0.1, so an
anchor-table lookup with the most specific anchors first is unambiguous:

- equipment: everything under ``TaggedPlantItem`` (a nozzle is not one; it is piping).
- actuation: ``ActuatingSystem``, ``ActuatingElectricalSystem`` and their subclasses.
- loops: ``InstrumentationLoopFunction`` and its subclasses.
- instrumentation: ``ProcessInstrumentationFunction`` and its subclasses.
- sensors: ``MeasuringSystem``, ``ProcessSignalGeneratingFunction``, ``Transmitter`` and
  subclasses -- the three are disjoint, none under the others.
- piping: ``PipingNetworkSystem``, ``PipingNetworkSegment``, ``PipingComponent``, ``PipingNode``
  and ``Nozzle`` and their subclasses -- the network's system, segments and components hang
  off different roots, so each is an anchor of its own.

A class outside every family -- the model, its metadata, a process-model step -- is reported
under *Other*, so no change is ever silently dropped.

Depth
-----
The renderer takes a depth, mirroring the depth filter of dexpidiff's INI report:

- ``1``: summary only -- the counts per category and per change kind, like ``-t``.
- ``2``: every changed object, listed under its category and change kind.
- ``3``: the attribute changes in full, ``name: old -> new``, like ``-d N``.

The value of one attribute is rendered in the wire form of
:func:`pydexpi.diff.results._wire_value` (a reference as its target's id, an enum as its value,
a ``datetime`` as ISO 8601), so the report is deterministic on the models it describes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from pydexpi.pydexpi_classes import pydexpi_classes

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pydexpi.diff.results import DiffEntry, DiffResult
    from pydexpi.versioning.projection_diff import ProjectionDiff

#: The report's categories, in the order they appear in it: the INI's top-level section order
#: (EQUIPMENT, ACTUATORS, LOOPS, INSTRUMENTATION, SENSORS, PIPING), the catch-all last.
Category = Literal[
    "Equipment", "Actuation", "Loops", "Instrumentation", "Sensors", "Piping", "Other"
]

#: The anchors per category: every instance of the anchors or a subclass of them is in the category.
_CATEGORY_ANCHORS: dict[str, tuple[type, ...]] = {
    "Equipment": (pydexpi_classes.TaggedPlantItem,),
    "Actuation": (
        pydexpi_classes.ActuatingSystem,
        pydexpi_classes.ActuatingElectricalSystem,
    ),
    "Loops": (pydexpi_classes.InstrumentationLoopFunction,),
    "Instrumentation": (pydexpi_classes.ProcessInstrumentationFunction,),
    "Sensors": (
        pydexpi_classes.MeasuringSystem,
        pydexpi_classes.ProcessSignalGeneratingFunction,
        pydexpi_classes.Transmitter,
    ),
    "Piping": (
        pydexpi_classes.PipingNetworkSystem,
        pydexpi_classes.PipingNetworkSegment,
        pydexpi_classes.PipingComponent,
        pydexpi_classes.PipingNode,
        pydexpi_classes.Nozzle,
    ),
}

#: The report's section order. ``Other`` holds every class outside the families above.
CATEGORIES: tuple[str, ...] = (*_CATEGORY_ANCHORS, "Other")

#: The change kinds, in the order the report lists them within a category.
_CHANGE_KINDS: tuple[tuple[str, str], ...] = (
    ("Added", "+"),
    ("Removed", "-"),
    ("Modified", "~"),
    ("Moved", ">"),
)


def _subclasses(root: type) -> frozenset[str]:
    """The names of *root* and every class below it, by walk of the class graph."""
    found: set[str] = set()

    def visit(cls: type) -> None:
        for sub in cls.__subclasses__():
            if sub.__name__ not in found:
                found.add(sub.__name__)
                visit(sub)

    visit(root)
    return frozenset(found)


#: category -> the class names in it. Precomputed once: the families are fixed.
_CATEGORY_CLASSES: dict[str, frozenset[str]] = {}
for _name, _anchors in _CATEGORY_ANCHORS.items():
    _names: set[str] = set()
    for _anchor in _anchors:
        _names.add(_anchor.__name__)
        _names |= _subclasses(_anchor)
    _CATEGORY_CLASSES[_name] = frozenset(_names)

#: class name -> category. The anchor table is disjoint, so no class has two entries.
_CLASS_CATEGORY: dict[str, str] = {
    _class_name: _category
    for _category, _names in _CATEGORY_CLASSES.items()
    for _class_name in _names
}


def category_of_object_type(object_type: str) -> str:
    """The report category of a class name, ``"Other"`` for one outside every family.

    Parameters
    ----------
    object_type : str
        The class name an entry carries (``entry.object_type``).

    Returns
    -------
    str
        One of :data:`CATEGORIES`.
    """
    return _CLASS_CATEGORY.get(object_type, "Other")


def _name(entry: DiffEntry) -> str:
    """An object's report label: its tag when it has one, else its class name."""
    return f"{entry.object_type} {entry.tag}" if entry.tag else entry.object_type


def _render_value(value: object, ordered: bool = False) -> str:
    """One attribute value as it reads in the report: the wire form, spelled."""
    from pydexpi.diff.results import _wire_value

    return str(_wire_value(value, ordered=ordered))


def render_category_report(result: DiffResult, *, depth: int = 2) -> str:
    """Render *result* as the engineering-category report.

    Parameters
    ----------
    result : DiffResult
        A computed diff. Only the per-object entries are rendered; the connectivity section is
        the diff's own view of the piping and is not repeated here.
    depth : int, default 2
        ``1`` for the summary (counts per category), ``2`` for the changed objects, ``3`` for
        the attribute changes in full. Other values are clamped to the nearest.

    Returns
    -------
    str
        The report, ending in a newline.
    """
    from pydexpi.diff.results import MovedObject

    depth = min(3, max(1, depth))
    total_entries = (
        len(result.added_objects)
        + len(result.removed_objects)
        + len(result.modified_objects)
        + len(result.moved_objects)
    )
    lines: list[str] = [
        "Engineering category report",
        (
            f"  {len(result.added_objects)} added, {len(result.removed_objects)} removed, "
            f"{len(result.modified_objects)} modified, {len(result.moved_objects)} moved"
        ),
    ]
    if total_entries == 0:
        lines.append("No differences.")
        return "\n".join(lines) + "\n"
    # category -> change kind -> the entries of that kind, in the diff's order
    grouped: dict[str, dict[str, list[DiffEntry]]] = {
        category: {kind: [] for kind, _ in _CHANGE_KINDS} for category in CATEGORIES
    }
    for kind, entries in (
        ("Added", result.added_objects),
        ("Removed", result.removed_objects),
        ("Modified", result.modified_objects),
        ("Moved", result.moved_objects),
    ):
        for entry in entries:
            grouped[category_of_object_type(entry.object_type)][kind].append(entry)

    for category in CATEGORIES:
        kinds = grouped[category]
        total = sum(len(entries) for entries in kinds.values())
        if total == 0:
            continue
        if depth == 1:
            parts = [f"{len(entries)} {kind.lower()}" for kind, entries in kinds.items() if entries]
            lines.append(f"{category}: {total} ({', '.join(parts)})")
            continue
        lines.append(f"{category}: {total}")
        for kind, mark in _CHANGE_KINDS:
            entries = kinds[kind]
            if not entries:
                continue
            lines.append(f"  {mark} {kind} ({len(entries)})")
            for entry in entries:
                lines.append(f"      {_name(entry)}")
                if depth != 3:
                    continue
                if isinstance(entry, MovedObject):
                    lines.append(
                        f"        parent: {entry.old_parent_id}.{entry.old_container_attribute}"
                        f" -> {entry.new_parent_id}.{entry.new_container_attribute}"
                    )
                lines.extend(
                    f"        {change.attribute_name}: "
                    f"{_render_value(change.old_value, change.ordered)}"
                    f" -> {_render_value(change.new_value, change.ordered)}"
                    for change in getattr(entry, "changes", ())
                )
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------
# The projection variant
#
# ``pydexpi diff --projection`` produces a :class:`ProjectionDiff` -- a text/token diff, not a
# ``DiffResult`` -- so the category report is re-derived from it: the class of each labelled
# object is read out of its label (``Class (tag)`` or the bare ``Class@token`` key), and a
# connectivity line's category comes from the segment it belongs to.
# ----------------------------------------------------------------------

#: A projection object label, or the segment token of a connectivity line, starts with its
#: class name: an ASCII identifier, optionally followed by the projection token after ``@``.
_CLASS_HEAD = re.compile(r"([A-Za-z_]\w*)")


@dataclass(frozen=True)
class _ProjectionEntry:
    """One changed object of a projection diff, in the report's shape.

    ``label`` is the human name the report prints (``Class (tag)``, a bare ``Class@token`` key,
    or the whole line for a loose connectivity change); ``object_type`` is its class, used only
    to pick the category.
    """

    object_type: str
    label: str
    changes: tuple = ()
    connections_removed: tuple[str, ...] = ()
    connections_added: tuple[str, ...] = ()


def _projection_class(text: str) -> str:
    """The class name a projection label or segment token carries: its leading identifier."""
    match = _CLASS_HEAD.match(text)
    return match.group(1) if match else ""


def _render_projection_value(value: str | None) -> str:
    """One side of an attribute change as it reads in the report: ``(none)`` when absent."""
    return value if value is not None else "(none)"


def render_category_report_projection(result: ProjectionDiff, *, depth: int = 2) -> str:
    """Render a :class:`ProjectionDiff` as the engineering-category report.

    The same report :func:`render_category_report` gives an id diff, re-derived from the
    projection view: objects are grouped by the family of the class their label carries, and a
    loose connectivity change is placed under the family of the segment it belongs to (its token
    names the segment's class). The attribute values are the projection's own text, so the
    report is deterministic on the projections it describes.

    Parameters
    ----------
    result : ProjectionDiff
        A computed projection diff (``pydexpi diff --projection``).
    depth : int, default 2
        ``1`` for the summary (counts per category), ``2`` for the changed objects, ``3`` for
        the attribute changes in full. Other values are clamped to the nearest.

    Returns
    -------
    str
        The report, ending in a newline.
    """
    depth = min(3, max(1, depth))

    # (change kind, entry) in the diff's order: objects first, then loose connectivity.
    items: list[tuple[str, _ProjectionEntry]] = (
        [("Added", _ProjectionEntry(_projection_class(label), label)) for label in result.added]
        + [
            ("Removed", _ProjectionEntry(_projection_class(label), label))
            for label in result.removed
        ]
        + [
            (
                "Modified",
                _ProjectionEntry(
                    _projection_class(modified.label),
                    modified.label,
                    modified.changes,
                    modified.connections_removed,
                    modified.connections_added,
                ),
            )
            for modified in result.modified
        ]
        + [
            # A loose connectivity line is not attached to a kept object; its segment token still
            # names the class, so each is a change of its own under that class.
            (kind, _ProjectionEntry(_projection_class(line.partition("  ")[0]), line))
            for kind, lines in (
                ("Removed", result.connectivity_removed),
                ("Added", result.connectivity_added),
            )
            for line in lines
        ]
    )

    total_entries = len(items)
    lines: list[str] = [
        "Engineering category report",
        (
            f"  {len(result.added)} added, {len(result.removed)} removed, "
            f"{len(result.modified)} modified"
        ),
    ]
    if total_entries == 0:
        lines.append("No differences.")
        return "\n".join(lines) + "\n"

    # category -> change kind -> the entries of that kind, in the diff's order
    grouped: dict[str, dict[str, list[_ProjectionEntry]]] = {
        category: {kind: [] for kind, _ in _CHANGE_KINDS} for category in CATEGORIES
    }
    for kind, entry in items:
        grouped[category_of_object_type(entry.object_type)][kind].append(entry)

    for category in CATEGORIES:
        kinds = grouped[category]
        total = sum(len(entries) for entries in kinds.values())
        if total == 0:
            continue
        if depth == 1:
            parts = [f"{len(entries)} {kind.lower()}" for kind, entries in kinds.items() if entries]
            lines.append(f"{category}: {total} ({', '.join(parts)})")
            continue
        lines.append(f"{category}: {total}")
        for kind, mark in _CHANGE_KINDS:
            kind_entries = kinds[kind]
            if not kind_entries:
                continue
            lines.append(f"  {mark} {kind} ({len(kind_entries)})")
            for entry in kind_entries:
                lines.append(f"      {entry.label}")
                if depth != 3:
                    continue
                lines.extend(
                    f"        {change.name}: {_render_projection_value(change.old)}"
                    f" -> {_render_projection_value(change.new)}"
                    for change in entry.changes
                )
                lines.extend(
                    f"        connects - {endpoints}" for endpoints in entry.connections_removed
                )
                lines.extend(
                    f"        connects + {endpoints}" for endpoints in entry.connections_added
                )
    return "\n".join(lines) + "\n"
