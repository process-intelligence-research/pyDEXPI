"""Versioning: models under version control.

``model_to_projection(model)`` renders a model as stable text for review in Git, and
``diff_projections(old, new)`` compares two such texts object by object. See
``docs/mkdocs/versioning.md`` and ADR 0002.
"""

from pydexpi.versioning.projection import PROJECTION_FORMAT_VERSION, IdPolicy, model_to_projection
from pydexpi.versioning.projection_diff import ProjectionDiff, diff_projections

__all__ = [
    "PROJECTION_FORMAT_VERSION",
    "IdPolicy",
    "ProjectionDiff",
    "diff_projections",
    "model_to_projection",
]
