"""A line's stroke is read from its lines, never from a symbol drawn on it."""

from pydexpi.pydexpi_classes import (
    Color,
    Point,
    Shape,
    Tank,
)

# --- A line's stroke is never a symbol's ---------------------------------------------


def _black(width):
    from pydexpi.pydexpi_classes import DashStyle, Stroke

    return Stroke(color=Color(r=0, g=0, b=0), dashStyle=DashStyle.SOLID, width=width)


def test_a_line_stroke_skips_symbols():
    from pydexpi.pydexpi_classes import PolyLine, RepresentationGroup, ShapeUsage, Static
    from pydexpi.toolkits.style_toolkit import line_stroke

    shape = Shape(
        name="Arrow",
        symbolRegistrationNumber="test",
        primitives=[PolyLine(points=[Point(x=0, y=0), Point(x=1, y=0)], stroke=_black(0.2))],
    )
    usage = ShapeUsage(
        shape=shape, position=Point(x=0, y=0), rotation=0, scaleX=1, scaleY=1, isMirrored=False
    )
    group = RepresentationGroup(
        represents=Tank(tagName="T1"), nodePositions=[], groups=[Static(elements=[usage])]
    )

    assert line_stroke(group) is None

    line = PolyLine(points=[Point(x=0, y=0), Point(x=2, y=0)], stroke=_black(0.5))
    group.groups.append(Static(elements=[line]))

    assert line_stroke(group).width == 0.5
