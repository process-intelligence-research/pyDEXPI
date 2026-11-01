"""pyDEXPI's own shapes, built from the classes, for synthetic drawings in the tests.

A process block, an instrumentation bubble, a flow arrowhead and the empty placeholder, with the
ids and registration numbers the saved documents in ``tests/fixtures/built`` use.
"""

from __future__ import annotations

import re

from pydexpi.pydexpi_classes.core import diagram
from pydexpi.toolkits.diagram_toolkit import PIPE_LINE_STROKE
from pydexpi.toolkits.process_drawing import (
    BLOCK_SHAPE_PREFIX,
    BLOCK_SYMBOL_REGISTRATION,
    BUBBLE_SHAPE_PREFIX,
    BUBBLE_SYMBOL_REGISTRATION,
)


def _size_text(value: float) -> str:
    return re.sub(r"[^0-9A-Za-z]", "p", f"{value:.6g}")


def block_shape(width: float, height: float) -> diagram.Shape:
    """A `width` x `height` rectangle about the origin."""
    shape_id = f"{BLOCK_SHAPE_PREFIX}_{_size_text(width)}x{_size_text(height)}"
    w, h = width / 2.0, height / 2.0
    corners = [(-w, -h), (w, -h), (w, h), (-w, h), (-w, -h)]
    return diagram.Shape(
        id=shape_id,
        name=shape_id.removeprefix("pyDEXPI_"),
        symbolRegistrationNumber=BLOCK_SYMBOL_REGISTRATION,
        primitives=[
            diagram.PolyLine(
                points=[diagram.Point(x=x, y=y) for x, y in corners],
                stroke=PIPE_LINE_STROKE.model_copy(deep=True),
            )
        ],
    )


def bubble_shape(width: float, height: float) -> diagram.Shape:
    """A `width` x `height` ellipse about the origin."""
    shape_id = f"{BUBBLE_SHAPE_PREFIX}_{_size_text(width)}x{_size_text(height)}"
    return diagram.Shape(
        id=shape_id,
        name=shape_id.removeprefix("pyDEXPI_"),
        symbolRegistrationNumber=BUBBLE_SYMBOL_REGISTRATION,
        primitives=[
            diagram.Ellipse(
                center=diagram.Point(x=0.0, y=0.0),
                horizontalSemiAxis=width / 2.0,
                verticalSemiAxis=height / 2.0,
                rotation=0.0,
                fillStyle=diagram.FillStyle.TRANSPARENT,
                stroke=PIPE_LINE_STROKE.model_copy(deep=True),
            )
        ],
    )


def arrowhead_shape() -> diagram.Shape:
    """A filled triangle 3 long and 2 wide, its tip at the origin, pointing along +x."""
    return diagram.Shape(
        id="pyDEXPI_FlowArrowhead",
        name="FlowArrowhead",
        symbolRegistrationNumber="pyDEXPI flow arrowhead",
        primitives=[
            diagram.Polygon(
                points=[
                    diagram.Point(x=0.0, y=0.0),
                    diagram.Point(x=-3.0, y=-1.0),
                    diagram.Point(x=-3.0, y=1.0),
                ],
                fillStyle=diagram.FillStyle.SOLID,
                stroke=PIPE_LINE_STROKE.model_copy(deep=True),
            )
        ],
    )


def placeholder_shape() -> diagram.Shape:
    """A shape without primitives: the placeholder for a symbol that is not known."""
    return diagram.Shape(
        id="pyDEXPI_PlaceholderShape",
        name="Placeholder",
        symbolRegistrationNumber="pyDEXPI placeholder",
        primitives=[],
    )
