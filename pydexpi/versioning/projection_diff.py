"""An object-level diff of two Git projections, matched by their tokens.

:func:`pydexpi.versioning.model_to_projection` gives each object a token that is stable across
revisions when its id is trusted. Matching the two texts by those tokens reports an XML export's
re-minted objects as unchanged, where :func:`pydexpi.diff.id_diff` reports them as removed and
added.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

_HEADER = re.compile(r"^([A-Za-z_]\w*@[0-9a-f]{12})(?:  (.*))?$")


def _decode_label(label: str) -> str:
    """Reverse :func:`pydexpi.versioning.projection._escape_label`: ``\\\\`` to a backslash and
    ``\\n`` to a newline, scanned once so the two never confuse each other. A lone backslash is
    kept, so an unescaped label is read as-is."""
    out: list[str] = []
    i = 0
    while i < len(label):
        char = label[i]
        if char == "\\" and i + 1 < len(label) and label[i + 1] in "\\n":
            out.append("\\" if label[i + 1] == "\\" else "\n")
            i += 1
        else:
            out.append(char)
        i += 1
    return "".join(out)


@dataclass
class ProjectedObject:
    """One block of a projection: its key (``Class@token``), label and attribute lines."""

    key: str
    label: str
    attributes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class AttributeChange:
    """An attribute line that differs; ``None`` when the attribute is absent on that side."""

    name: str
    old: str | None
    new: str | None


@dataclass(frozen=True)
class ModifiedObject:
    """An object present in both texts whose attributes or connections differ.

    ``connections_removed`` and ``connections_added`` hold the segment's own connection lines
    as ``source -> target``, for a segment whose endpoints changed.
    """

    label: str
    changes: tuple[AttributeChange, ...]
    connections_removed: tuple[str, ...] = ()
    connections_added: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProjectionDiff:
    """What differs between two projections. Objects are listed by label, sorted by key.

    ``connectivity_added`` and ``connectivity_removed`` hold the connection lines of segments
    that are not present in both texts, so they cannot be attached to a modified object.
    """

    added: tuple[str, ...]
    removed: tuple[str, ...]
    modified: tuple[ModifiedObject, ...]
    connectivity_added: tuple[str, ...]
    connectivity_removed: tuple[str, ...]

    @property
    def has_changes(self) -> bool:
        return bool(
            self.added
            or self.removed
            or self.modified
            or self.connectivity_added
            or self.connectivity_removed
        )


def _parse(text: str) -> tuple[dict[str, ProjectedObject], list[str]]:
    objects: dict[str, ProjectedObject] = {}
    connectivity: list[str] = []
    section = ""
    current: ProjectedObject | None = None
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:]
            current = None
        elif section == "connectivity":
            if line:
                connectivity.append(line)
        elif line.startswith("  ") and current is not None:
            current.attributes[line[2:].split(" ", 1)[0]] = line[2:]
        else:
            match = _HEADER.match(line)
            current = None
            if match:
                key, tag = match.group(1), match.group(2)
                label = f"{key.split('@', 1)[0]} ({_decode_label(tag)})" if tag else key
                current = ProjectedObject(key=key, label=label)
                objects[key] = current
    return objects, connectivity


def _body(line: str) -> str:
    """A connectivity line without its readable annotation: the part that identifies it."""
    return line.partition("  # ")[0]


def _readable(line: str, labels: dict[str, str]) -> tuple[str, str, str]:
    """A connectivity line as (segment token, endpoints as read, whole line as read)."""
    body, _, display = line.partition("  # ")
    segment, _, endpoints = body.partition("  ")
    if display:
        display = _decode_label(display)
        label, _, shown = display.partition(": ")
        return segment, shown, f"{label}  {shown}"
    return segment, _show(endpoints, labels), body


def _show(endpoints: str, labels: dict[str, str]) -> str:
    """Replace object tokens in an endpoint pair by their labels, where the text has them."""
    source, _, target = endpoints.partition(" -> ")
    return f"{labels.get(source, source)} -> {labels.get(target, target)}"


def diff_projections(old: str, new: str) -> ProjectionDiff:
    """Compare two projections (see :func:`pydexpi.versioning.model_to_projection`).

    Objects are matched by token. An object whose token is in one text only is added or removed;
    one in both is modified when an attribute line differs. A connectivity line whose segment is
    a token present in both texts is attached to that segment's :class:`ModifiedObject`, so a
    rewired segment appears under the object it belongs to. Other connectivity lines are listed
    on their own, as one removed and one added line for each change.
    """
    old_objects, old_connectivity = _parse(old)
    new_objects, new_connectivity = _parse(new)
    shared = old_objects.keys() & new_objects.keys()
    labels = {key: obj.label for key, obj in {**old_objects, **new_objects}.items()}

    old_lines = {_body(line): line for line in old_connectivity}
    new_lines = {_body(line): line for line in new_connectivity}
    removed_connectivity = Counter(_body(line) for line in old_connectivity) - Counter(
        _body(line) for line in new_connectivity
    )
    added_connectivity = Counter(_body(line) for line in new_connectivity) - Counter(
        _body(line) for line in old_connectivity
    )
    attached_removed: dict[str, list[str]] = {}
    attached_added: dict[str, list[str]] = {}
    loose_removed: list[str] = []
    loose_added: list[str] = []
    for lines, source, attached, loose in (
        (removed_connectivity, old_lines, attached_removed, loose_removed),
        (added_connectivity, new_lines, attached_added, loose_added),
    ):
        for body in lines.elements():
            segment, endpoints, whole = _readable(source[body], labels)
            if segment in shared:
                attached.setdefault(segment, []).append(endpoints)
            else:
                loose.append(whole)

    modified = []
    for key in sorted(shared):
        before, after = old_objects[key].attributes, new_objects[key].attributes
        changes = tuple(
            AttributeChange(name, before.get(name), after.get(name))
            for name in sorted(before.keys() | after.keys())
            if before.get(name) != after.get(name)
        )
        connections_removed = tuple(sorted(attached_removed.get(key, ())))
        connections_added = tuple(sorted(attached_added.get(key, ())))
        if changes or connections_removed or connections_added:
            modified.append(
                ModifiedObject(
                    label=new_objects[key].label,
                    changes=changes,
                    connections_removed=connections_removed,
                    connections_added=connections_added,
                )
            )

    return ProjectionDiff(
        added=tuple(
            new_objects[key].label for key in sorted(new_objects.keys() - old_objects.keys())
        ),
        removed=tuple(
            old_objects[key].label for key in sorted(old_objects.keys() - new_objects.keys())
        ),
        modified=tuple(modified),
        connectivity_added=tuple(sorted(loose_added)),
        connectivity_removed=tuple(sorted(loose_removed)),
    )
