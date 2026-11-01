"""The geometry of a nozzle's stub and label, read off the sheet."""

import pytest

from pydexpi.pydexpi_classes.core import diagram
from pydexpi.pydexpi_classes.plant import processEquipment
from pydexpi.toolkits import nozzle_drawing
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from tests.conftest import on_both_reference_pids


def _stub_shape(reach: float = 5.0) -> diagram.Shape:
    """NOZZLE_SHAPE's geometry: a flange at x = `reach` and a stub from it back to the origin."""
    stroke = diagram.Stroke(
        color=diagram.Color(r=0, g=0, b=0), dashStyle=diagram.DashStyle.SOLID, width=0.4
    )
    return diagram.Shape(
        id="TestStub",
        name="TEST_STUB",
        symbolRegistrationNumber="test",
        primitives=[
            diagram.PolyLine(
                points=[diagram.Point(x=reach, y=-2.5), diagram.Point(x=reach, y=2.5)],
                stroke=stroke,
            ),
            diagram.PolyLine(
                points=[diagram.Point(x=reach, y=0), diagram.Point(x=0, y=0)], stroke=stroke
            ),
        ],
    )


def _empty_shape() -> diagram.Shape:
    return diagram.Shape(id="Empty", name="EMPTY", symbolRegistrationNumber="test", primitives=[])


def _drawn_nozzles(model):
    return [
        stub
        for nozzle in get_all_instances_in_model(model, processEquipment.Nozzle)
        if (stub := nozzle_drawing.read_stub(model, nozzle)) is not None
    ]


@on_both_reference_pids
def test_every_nozzle_of_the_reference_pid_is_read_with_its_side(loaded_example_dexpi):
    stubs = _drawn_nozzles(loaded_example_dexpi)

    assert len(stubs) == 19
    assert {stub.turn for stub in stubs} == {0.0}
    assert {stub.shape.id for stub in stubs} == {"Shape19", "Shape24"}
    assert sum(stub.label is not None for stub in stubs) == 19
    sides = {stub.nozzle.id: stub.side for stub in stubs}
    assert sides["Nozzle5"] == "top"
    assert sides["Nozzle6"] == "bottom"
    assert sides["Nozzle18"] == "left"
    assert sides["Nozzle8"] == "right"
    # The manhole draws no node: its side is its rotation's, its length its shape's.
    assert sides["Nozzle19"] == "left"


def test_stub_length_is_the_shapes_reach_along_its_own_x():
    assert nozzle_drawing.stub_length(_stub_shape(5.0), 0.8) == 4.0
    assert nozzle_drawing.stub_length(_empty_shape(), 2.0) == 0.0


def _box_owner(x0: float, y0: float, x1: float, y1: float) -> diagram.RepresentationGroup:
    box = diagram.Shape(
        id="Box",
        name="BOX",
        symbolRegistrationNumber="test",
        primitives=[
            diagram.PolyLine(
                points=[
                    diagram.Point(x=x0, y=y0),
                    diagram.Point(x=x1, y=y0),
                    diagram.Point(x=x1, y=y1),
                    diagram.Point(x=x0, y=y1),
                    diagram.Point(x=x0, y=y0),
                ],
                stroke=diagram.Stroke(
                    color=diagram.Color(r=0, g=0, b=0),
                    dashStyle=diagram.DashStyle.SOLID,
                    width=0.2,
                ),
            )
        ],
    )
    usage = diagram.ShapeUsage(
        shape=box,
        position=diagram.Point(x=0, y=0),
        rotation=0.0,
        isMirrored=False,
        scaleX=1.0,
        scaleY=1.0,
    )
    return diagram.RepresentationGroup(
        represents=processEquipment.Tank(),
        groups=[diagram.Static(elements=[usage])],
        nodePositions=[],
    )


@pytest.mark.parametrize(
    ("point", "side"),
    [
        ((20.0, 5.0), "right"),
        ((24.0, 5.0), "right"),
        ((-4.0, 2.0), "left"),
        ((3.0, -4.0), "top"),
        ((15.0, 12.0), "bottom"),
    ],
)
def test_nozzle_side_is_the_side_of_the_owner_the_node_lies_on_or_beyond(point, side):
    assert nozzle_drawing.nozzle_side(_box_owner(0, 0, 20, 10), point) == side


def test_an_owner_drawn_with_no_measurable_symbol_faces_away_from_its_position():
    placeholder = diagram.ShapeUsage(
        shape=_empty_shape(),
        position=diagram.Point(x=100, y=100),
        rotation=0.0,
        isMirrored=False,
        scaleX=1.0,
        scaleY=1.0,
    )
    owner = diagram.RepresentationGroup(
        represents=processEquipment.Tank(),
        groups=[diagram.Static(elements=[placeholder])],
        nodePositions=[],
    )

    assert nozzle_drawing.nozzle_side(owner, (100, 90)) == "top"
    assert nozzle_drawing.nozzle_side(owner, (90, 102)) == "left"
    assert nozzle_drawing.nozzle_side(owner, (100, 100)) == "right"


@pytest.mark.parametrize(
    ("point", "side"),
    [((20.0, 5.0), "right"), ((0.0, 5.0), "left"), ((5.0, 10.0), "bottom"), ((24.0, 5.0), None)],
)
def test_outline_side_is_none_off_the_outline(point, side):
    assert nozzle_drawing.outline_side(_box_owner(0, 0, 20, 10), point) == side
