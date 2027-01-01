"""Generic XML comparison: the baselines that know nothing about DEXPI.

Each method returns the number of differences it reports between two XML files. None of them
normalizes anything, so ids, coordinates and serialization order all count as changes -- which is
the point of measuring them.
"""

import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from difflib import SequenceMatcher, unified_diff
from pathlib import Path


def changed_lines(old: Iterable[str], new: Iterable[str]) -> int:
    """Count the added and removed lines of a unified diff.

    A changed line whose own text starts with ``--`` or ``++`` reads like a file header and is
    not counted; every published count was taken this way.
    """
    return sum(
        line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
        for line in unified_diff(list(old), list(new), lineterm="")
    )


def raw_line_diff(old: Path, new: Path) -> int:
    """Lines added or removed in a plain text diff of the two files."""
    with old.open(encoding="utf-8") as old_file, new.open(encoding="utf-8") as new_file:
        return changed_lines(old_file.readlines(), new_file.readlines())


def _label(element: ET.Element) -> str:
    return " ".join([element.tag, *(f"{k}={v}" for k, v in sorted(element.attrib.items()))])


def sequence_aligned_diff(old: Path, new: Path) -> int:
    """Elements added or removed when the two files are aligned as element sequences.

    ``SequenceMatcher`` is called directly because ``unified_diff`` hard-codes ``autojunk=True``,
    which drops the very frequent value elements from the alignment and inflates the count.
    """
    old_labels = [_label(element) for element in ET.parse(old).getroot().iter()]
    new_labels = [_label(element) for element in ET.parse(new).getroot().iter()]
    matcher = SequenceMatcher(None, old_labels, new_labels, autojunk=False)
    return sum(
        (i2 - i1) + (j2 - j1) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal"
    )


def apted_diff(old: Path, new: Path) -> int:
    """Node edits (insert, delete, rename) of the optimal APTED tree mapping.

    The strongest generic baseline and by far the slowest: about an hour for one pair of the
    benchmark's files. Needs the ``bench`` extra.
    """
    import apted

    class Node:
        __slots__ = ("children", "label")

        def __init__(self, element: ET.Element) -> None:
            self.label = _label(element)
            self.children = [Node(child) for child in element]

    class Config(apted.Config):
        def rename(self, node1: Node, node2: Node) -> int:
            return int(node1.label != node2.label)

        def children(self, node: Node) -> list[Node]:
            return node.children

    mapping = apted.APTED(
        Node(ET.parse(old).getroot()), Node(ET.parse(new).getroot()), Config()
    ).compute_edit_mapping()
    return sum(a is None or b is None or a.label != b.label for a, b in mapping)


#: The methods in report order, by the key they are stored under.
METHODS: dict[str, Callable[[Path, Path], int]] = {
    "raw_xml": raw_line_diff,
    "tree_edit": sequence_aligned_diff,
    "apted": apted_diff,
}

#: Measured only when asked for, because of their runtime.
OPT_IN_METHODS = frozenset({"apted"})
