"""Automatic SVG redline of a P&ID revision.

Renders the new model's diagram and overlays the changes found by the projection diff
(:func:`pydexpi.versioning.diff_projections`): objects added since the old model are drawn in
green, objects removed are drawn in red (spliced from the old model's render), and objects whose
attributes changed are drawn in yellow. The two revisions share the sheet's coordinate space, so
the old render's removed subtrees can be transplanted onto the new render's canvas without any
re-projection.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

from ..versioning._index import _ModelIndex
from ..versioning.projection import _Tokens, model_to_projection
from ..versioning.projection_diff import _parse
from .svg_export import DrawDiagram

GREEN = "#008000"  # added
RED = "#c00000"  # removed
YELLOW = "#d9a400"  # modified

_PRIMITIVES = {
    "polyline",
    "polygon",
    "ellipse",
    "path",
    "line",
    "rect",
    "circle",
    "text",
}


def _paint(element, color: str) -> None:
    """Overwrite the paint attributes of a single primitive so it reads as the redline color."""
    if element.tag == "text":
        element.set("fill", color)
    else:
        element.set("stroke", color)
        fill = element.get("fill")
        if fill is not None and fill != "none":
            element.set("fill", color)


def _recolor_content(content, obj_ids, color_of: dict[str, str]) -> None:
    """Color each changed conceptual object's own primitives.

    A conceptual object renders as a ``<g id=object-id>``; nested objects (e.g. a nozzle inside
    its parent equipment) are themselves object groups, so coloring stops at object-group
    boundaries -- an object's primitives never bleed into a child object's.
    """

    def walk(el, inherited):
        for child in el:
            if child.tag == "g":
                gid = child.get("id")
                color = color_of.get(gid) if gid in obj_ids else inherited
                walk(child, color)
            elif child.tag in _PRIMITIVES and inherited is not None:
                _paint(child, inherited)

    walk(content, None)


def _top_groups(content, object_id: str):
    """The innermost ``<g id=object_id>`` nodes (skip occurrences nested in another)."""
    cands = [e for e in content.iter("g") if e.get("id") == object_id]
    return [c for c in cands if not any(c is not o and c in list(o.iter()) for o in cands)]


def _token_to_id(model) -> dict[str, str]:
    return {
        token: object_id for object_id, token in _Tokens(_ModelIndex(model), "source").of.items()
    }


@dataclass(frozen=True)
class RedlineResult:
    """Where the redline was written and what it colored."""

    path: str
    added: int
    removed: int
    modified: int

    @property
    def has_changes(self) -> bool:
        return self.added or self.removed or self.modified


def redline_svg(
    old_model,
    new_model,
    *,
    output,
    pretty: bool = True,
) -> RedlineResult:
    """Write an SVG redline of the revision ``old_model`` -> ``new_model`` and report it.

    Objects are colored by the *semantic* projection diff -- the conceptual engineering objects
    (equipment, lines, valves, ...), not the graphical building blocks (shapes, labels, node
    positions) that churn on every export. Coloring a conceptual object recolors its entire
    rendered subtree, so a newly added piece of equipment shows in green as a whole. The full
    new diagram is still rendered, so nothing visual is omitted.

    ``output`` is the target file (a directory yields a generated name beside it).
    """
    if old_model.diagram is None or new_model.diagram is None:
        raise ValueError("both models must carry a diagram to draw a redline")

    sem_old = model_to_projection(old_model, include_graphics=False, connection_names=True)
    sem_new = model_to_projection(new_model, include_graphics=False, connection_names=True)
    old_objs, _ = _parse(sem_old)
    new_objs, _ = _parse(sem_new)

    to_old = _token_to_id(old_model)
    to_new = _token_to_id(new_model)
    obj_ids_new = set(_ModelIndex(new_model).objects)

    old_keys, new_keys = set(old_objs), set(new_objs)
    added = {to_new[k] for k in new_keys - old_keys if k in to_new}
    removed = {to_old[k] for k in old_keys - new_keys if k in to_old}
    modified = {
        to_new[k]
        for k in old_keys & new_keys
        if k in to_new and old_objs[k].attributes != new_objs[k].attributes
    }

    # Render the old diagram to splice its removed subtrees from, and to learn the union
    # extent so the new canvas's viewBox covers both revisions.
    old_render = DrawDiagram(old_model.diagram, pretty=pretty)
    old_svg = old_render.draw_svg(return_element=True)

    # Widen the new renderer's *initial* bounds to the union of the two renders' extents,
    # so its viewBox covers both revisions. draw_svg resets live bounds from initial_bounds,
    # so the widening must target the initial bounds, not the live ones.
    new_render = DrawDiagram(new_model.diagram, pretty=pretty)
    old_bounds = old_render.renderer.get_bounds()
    new_bounds = new_render.renderer.get_bounds()
    new_render.renderer.set_initial_bounds(
        min(old_bounds[0][0], new_bounds[0][0]),
        min(old_bounds[0][1], new_bounds[0][1]),
        max(old_bounds[1][0], new_bounds[1][0]),
        max(old_bounds[1][1], new_bounds[1][1]),
    )
    new_svg = new_render.draw_svg(return_element=True)

    new_content = next((g for g in new_svg if g.tag == "g"), None)
    if new_content is None:
        raise ValueError("new model diagram rendered no content group")

    color_of: dict[str, str] = {}
    for oid in modified:
        color_of[oid] = YELLOW
    for oid in added:
        color_of[oid] = GREEN
    _recolor_content(new_content, obj_ids_new, color_of)

    old_content = next((g for g in old_svg if g.tag == "g"), None)
    if old_content is not None:
        for oid in sorted(removed):
            for group in _top_groups(old_content, oid):
                clone = deepcopy(group)
                for el in clone.iter():
                    if el.tag in _PRIMITIVES:
                        _paint(el, RED)
                if clone.get("id") is not None:
                    clone.set("id", "removed-" + clone.get("id"))
                new_content.append(clone)

    out = Path(output)
    if out.is_dir() or not out.suffix:
        out = out / "redline.svg"
    out.parent.mkdir(parents=True, exist_ok=True)
    svg_text = '<?xml version="1.0" encoding="UTF-8"?>' + etree.tostring(
        new_svg, encoding="unicode"
    )
    out.write_text(svg_text, encoding="utf-8")
    return RedlineResult(
        path=str(out), added=len(added), removed=len(removed), modified=len(modified)
    )
