"""A stroke is as wide in the SVG as the model says, in the units of the drawing.

Its width and its dashes are lengths on the sheet. They must scale with the sheet when it is
shown larger or smaller, and must not scale with the symbol a `ShapeUsage` draws.
"""

import math

import pytest

from pydexpi.exports.svg_export import DrawDiagram, DrawShapeUsage
from pydexpi.loaders.public import load_xml_file
from pydexpi.pydexpi_classes import (
    Color,
    DashStyle,
    Point,
    PolyLine,
    Shape,
    ShapeUsage,
    Stroke,
)
from tests.test_exports.test_svg_dangling_represents import REFERENCE

WIDTH = 0.5


def _usage(scale_x: float, scale_y: float, *, mirrored: bool = False) -> ShapeUsage:
    stroke = Stroke(color=Color(r=0, g=0, b=0), dashStyle=DashStyle.DASH, width=WIDTH)
    line = PolyLine(points=[Point(x=0.0, y=0.0), Point(x=10.0, y=5.0)], stroke=stroke)
    return ShapeUsage(
        shape=Shape(name="LINE", symbolRegistrationNumber="LINE", primitives=[line]),
        position=Point(x=20.0, y=30.0),
        rotation=0.0,
        scaleX=scale_x,
        scaleY=scale_y,
        isMirrored=mirrored,
    )


def _line(usage: ShapeUsage, *, pretty: bool = False):
    return DrawShapeUsage(usage, pretty=pretty).draw_svg(return_element=True).find(".//polyline")


@pytest.mark.parametrize("pretty", [False, True])
def test_no_stroke_is_kept_from_scaling_with_the_drawing(pretty):
    """A browser would read the width of a non-scaling stroke as screen pixels."""
    model = load_xml_file(REFERENCE)
    diagram = model.diagram[0] if isinstance(model.diagram, list) else model.diagram
    svg = DrawDiagram(diagram, pretty=pretty).draw_svg()
    assert "stroke-dasharray" in svg
    assert "vector-effect" not in svg


@pytest.mark.parametrize("pretty", [False, True])
@pytest.mark.parametrize(
    ("scale_x", "scale_y"), [(1.0, 1.0), (4.0, 4.0), (0.25, 0.25), (8.0, 2.0), (-2.0, 2.0)]
)
def test_a_symbols_scale_does_not_change_its_line_width(scale_x, scale_y, pretty):
    line = _line(_usage(scale_x, scale_y), pretty=pretty)
    drawn = float(line.get("stroke-width")) * math.sqrt(abs(scale_x * scale_y))
    assert drawn == pytest.approx(WIDTH * (0.3 if pretty else 1.0))


def test_the_dashes_keep_their_length_with_the_width():
    dashes = [float(d) for d in _line(_usage(4.0, 4.0)).get("stroke-dasharray").split(",")]
    assert [d * 4.0 for d in dashes] == pytest.approx([10 * WIDTH, 2 * WIDTH])


@pytest.mark.parametrize(("scale_x", "scale_y"), [(0.0, 0.0), (0.0, 1.0)])
def test_a_scale_of_zero_is_still_accepted(scale_x, scale_y):
    DrawShapeUsage(_usage(scale_x, scale_y)).draw_svg()
