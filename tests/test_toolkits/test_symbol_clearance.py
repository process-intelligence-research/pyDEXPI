"""Outline crossings, contact, concavity and transforms without model mutation."""

import math

import pytest

from pydexpi.pydexpi_classes.core import diagram as d
from pydexpi.toolkits.symbol_clearance import segment_clears_symbol


def stroke():
    return d.Stroke(color=d.Color(r=0, g=0, b=0), dashStyle=d.DashStyle.SOLID, width=0.25)


def line(points):
    return d.PolyLine(points=[d.Point(x=x, y=y) for x, y in points], stroke=stroke())


def group(primitive):
    return d.Static(elements=[primitive])


@pytest.mark.parametrize(
    "start,end,clear",
    [
        ((0, 1), (-5, 1), True),
        ((0, 1), (5, 1), False),
        ((0, 1), (0, 5), False),
        ((-1, 1), (0, 1), False),
        ((1, 1), (1.5, 1), False),
    ],
)
def test_closed_outline(start, end, clear):
    symbol = group(line([(0, 0), (2, 0), (2, 2), (0, 2), (0, 0)]))
    before = symbol.model_dump_json()
    assert segment_clears_symbol(symbol, start, end) is clear
    assert symbol.model_dump_json() == before


def test_concave_outline_is_not_replaced_by_its_bounding_box():
    symbol = group(line([(0, 0), (4, 0), (4, 4), (3, 4), (3, 1), (1, 1), (1, 4), (0, 4), (0, 0)]))
    assert segment_clears_symbol(symbol, (2, 1), (2, 10)) is True
    assert segment_clears_symbol(symbol, (2, 1), (10, 10)) is False


@pytest.mark.parametrize("end,clear", [((4, 0), True), ((2, 5), False), ((0, 0), False)])
def test_ellipse_refuses_tangent_inward_and_inside(end, clear):
    symbol = group(
        d.Ellipse(
            center=d.Point(x=0, y=0),
            horizontalSemiAxis=2,
            verticalSemiAxis=1,
            fillStyle=d.FillStyle.TRANSPARENT,
            rotation=0,
            stroke=stroke(),
        )
    )
    assert segment_clears_symbol(symbol, (2, 0), end) is clear


@pytest.mark.parametrize(
    "mirror,angle,sx,sy", [(False, 0, 1, 1), (True, 0, 2, 3), (False, 90, 2, 0.5), (True, 45, 2, 1)]
)
def test_usage_transform(mirror, angle, sx, sy):
    usage = d.ShapeUsage(
        shape=d.Shape(
            name="rectangle",
            primitives=[line([(0, 0), (2, 0), (2, 2), (0, 2), (0, 0)])],
            symbolRegistrationNumber="rectangle",
        ),
        position=d.Point(x=20, y=30),
        scaleX=sx,
        scaleY=sy,
        rotation=angle,
        isMirrored=mirror,
    )

    def sheet(x, y):
        x *= sx * (-1 if mirror else 1)
        y *= sy
        a = math.radians(angle)
        return 20 + x * math.cos(a) - y * math.sin(a), 30 + x * math.sin(a) + y * math.cos(a)

    symbol = group(usage)
    assert segment_clears_symbol(symbol, sheet(0, 1), sheet(-5, 1)) is True
    assert segment_clears_symbol(symbol, sheet(0, 1), sheet(5, 1)) is False


def test_missing_or_degenerate_geometry_is_unknown():
    assert segment_clears_symbol(None, (0, 0), (1, 0)) is None
    assert segment_clears_symbol(group(line([(0, 0)])), (0, 0), (1, 0)) is None
    assert segment_clears_symbol(group(line([(0, 0), (1, 0)])), (0, 0), (0, 0)) is None


def test_rounded_port_contact_allows_outward_but_not_along_or_inside():
    symbol = group(line([(0, 0), (2, 0), (2, 2), (0, 2), (0, 0)]))
    assert segment_clears_symbol(symbol, (1, 1.996), (1, 10)) is True
    assert segment_clears_symbol(symbol, (1, 1.996), (1, 1)) is False
    assert segment_clears_symbol(symbol, (1, 2), (10, 2)) is False


def test_nonfinite_symbol_geometry_is_unknown():
    assert segment_clears_symbol(group(line([(0, 0), (float("nan"), 0)])), (0, 0), (1, 1)) is None
