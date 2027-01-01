"""The changes along a series of revisions: each revision compared with the one before it.

:func:`diff_chain` compares adjacent revisions and keeps each comparison's full result, so a
caller can read the history as a table of counts and still look into one transition.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from pydexpi.diff.default_diff import id_diff
from pydexpi.diff.results import DiffResult
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel
from pydexpi.versioning.projection import model_to_projection
from pydexpi.versioning.projection_diff import ProjectionDiff, diff_projections

#: Version of the dictionary :meth:`RevisionChain.to_dict` returns.
CHAIN_FORMAT_VERSION = "1"


@dataclass(frozen=True)
class ChainTransition:
    """One step of a chain: the names of the two revisions, and their diff."""

    old: str
    new: str
    diff: DiffResult | ProjectionDiff

    @property
    def counts(self) -> dict[str, int]:
        """The number of objects added, removed, modified and rewired.

        An object is rewired when it is in both revisions and its connections differ. In a
        projection diff the rewired objects are among the modified ones. A
        :class:`~pydexpi.diff.DiffResult` also counts the objects ``moved`` to another parent;
        a projection diff does not tell moves apart.
        """
        if isinstance(self.diff, ProjectionDiff):
            return {
                "added": len(self.diff.added),
                "removed": len(self.diff.removed),
                "modified": len(self.diff.modified),
                "rewired": sum(
                    bool(entry.connections_added or entry.connections_removed)
                    for entry in self.diff.modified
                ),
            }
        connectivity = self.diff.connectivity
        return {
            "added": len(self.diff.added_objects),
            "removed": len(self.diff.removed_objects),
            "moved": len(self.diff.moved_objects),
            "modified": len(self.diff.modified_objects),
            "rewired": len(connectivity.rewired) if connectivity is not None else 0,
        }


@dataclass(frozen=True)
class RevisionChain:
    """The transitions of a series of revisions, in order."""

    transitions: tuple[ChainTransition, ...]

    @property
    def totals(self) -> dict[str, int]:
        """Each count of :attr:`ChainTransition.counts`, summed over the transitions.

        An object changed in two transitions counts twice: the sum measures the history, not the
        difference between the first and the last revision.
        """
        totals: dict[str, int] = {}
        for transition in self.transitions:
            for kind, count in transition.counts.items():
                totals[kind] = totals.get(kind, 0) + count
        return totals

    @property
    def has_changes(self) -> bool:
        """Whether any transition has a change."""
        return any(transition.diff.has_changes for transition in self.transitions)

    def to_dict(self) -> dict[str, Any]:
        """The counts as plain data, ready for JSON."""
        return {
            "format_version": CHAIN_FORMAT_VERSION,
            "transitions": [
                {"old": transition.old, "new": transition.new, **transition.counts}
                for transition in self.transitions
            ],
            "total": self.totals,
        }


def diff_chain(
    revisions: Iterable[tuple[str, EngineeringModel]],
    *,
    projection: bool = False,
    semantic_only: bool = False,
) -> RevisionChain:
    """Compare each revision of a series with the one before it.

    Parameters
    ----------
    revisions : Iterable[tuple[str, EngineeringModel]]
        The revisions in order, each with the name it is reported by. A generator is read one
        revision at a time, so a long series need not be in memory at once.
    projection : bool, optional
        Compare the Git projections (:func:`pydexpi.versioning.diff_projections`) instead of
        matching objects by id (:func:`pydexpi.diff.id_diff`). Revisions loaded from XML need it,
        because their ids are minted anew on every load. Default is ``False``.
    semantic_only : bool, optional
        Leave out graphics and metadata changes; with ``projection``, leave out the drawing.
        Default is ``False``.

    Returns
    -------
    RevisionChain
        One transition for each pair of adjacent revisions.

    Raises
    ------
    ValueError
        If there are fewer than two revisions.
    """
    steps = (
        _projection_steps(revisions, semantic_only)
        if projection
        else _id_steps(revisions, semantic_only)
    )
    transitions = tuple(steps)
    if not transitions:
        raise ValueError("A chain needs at least two revisions.")
    return RevisionChain(transitions)


def _id_steps(
    revisions: Iterable[tuple[str, EngineeringModel]], semantic_only: bool
) -> Iterator[ChainTransition]:
    for (old_name, old), (new_name, new) in pairwise(revisions):
        diff = id_diff(old, new)
        yield ChainTransition(old_name, new_name, diff.semantic_only() if semantic_only else diff)


def _projection_steps(
    revisions: Iterable[tuple[str, EngineeringModel]], semantic_only: bool
) -> Iterator[ChainTransition]:
    texts = (
        (
            name,
            model_to_projection(
                model,
                include_graphics=not semantic_only,
                connectivity_key="token",
                connection_names=True,
            ),
        )
        for name, model in revisions
    )
    for (old_name, old), (new_name, new) in pairwise(texts):
        yield ChainTransition(old_name, new_name, diff_projections(old, new))
