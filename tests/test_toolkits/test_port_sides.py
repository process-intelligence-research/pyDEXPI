"""The side of its own symbol a drawn port lies on, read off the symbol and not off a line.

``pydexpi.toolkits.port_sides.PortSides`` is the one reader of that side. It is pinned here on
synthetic drawings, one per case of its rule, and against the drawn legs of the corpus: a
reading that disagreed with a verified drawing would put a pipe's port on the wrong side of a
nozzle.
"""

import warnings
from pathlib import Path

import pytest

from pydexpi.loaders.public import load_xml_file
from pydexpi.pydexpi_classes.core import diagram
from pydexpi.pydexpi_classes.pydexpi_classes import (
    PipingNetworkSegment,
    PipingNode,
    PipingNodePosition,
    Tank,
)
from pydexpi.toolkits import routing
from pydexpi.toolkits.diagram_toolkit import Bounds
from pydexpi.toolkits.port_sides import PortSides, sides_at
from tests.conftest import on_both_reference_pids
from tests.fixtures.shapes import arrowhead_shape, block_shape, bubble_shape

DATA = Path(__file__).resolve().parents[2] / "data"


def port(x: float, y: float) -> PipingNodePosition:
    return PipingNodePosition(node=PipingNode(), position=diagram.Point(x=x, y=y))


def symbol(shape: diagram.Shape, x: float = 0.0, y: float = 0.0) -> diagram.Static:
    return diagram.Static(
        elements=[
            diagram.ShapeUsage(
                shape=shape,
                isMirrored=False,
                position=diagram.Point(x=x, y=y),
                rotation=0.0,
                scaleX=1.0,
                scaleY=1.0,
            )
        ]
    )


def sheet(*groups) -> diagram.Diagram:
    return diagram.Diagram(
        represents=Tank(),
        groups=list(groups),
        name="sheet",
        minX=0,
        minY=0,
        maxX=100,
        maxY=100,
        backgroundColor=diagram.Color(r=255, g=255, b=255),
    )


class TestTheSidesAPointLiesOn:
    BOX = Bounds(0.0, 0.0, 40.0, 20.0)

    @pytest.mark.parametrize(
        ("point", "sides"),
        [
            ((0.0, 5.0), ["left"]),
            ((40.0, 10.0), ["right"]),
            ((12.0, 0.0), ["top"]),
            ((12.0, 20.0), ["bottom"]),
            ((0.0, 0.0), ["left", "top"]),
            ((40.0, 20.0), ["right", "bottom"]),
            ((20.0, 10.0), []),
            ((-3.0, 10.0), []),
            ((0.0, 25.0), []),
        ],
    )
    def test_one_in_the_run_of_a_side_two_at_a_corner_none_inside_or_off_it(self, point, sides):
        assert sides_at(self.BOX, point, 1e-6) == sides

    def test_a_box_without_width_has_a_port_on_two_opposite_sides(self):
        """A flange drawn as one line, as the Proteus training case ``C03V04`` draws them."""
        assert sides_at(Bounds(5.0, 0.0, 5.0, 8.0), (5.0, 4.0), 1e-6) == ["left", "right"]

    def test_the_tolerance_is_the_callers(self):
        assert sides_at(self.BOX, (0.01, 5.0), 1e-6) == []
        assert sides_at(self.BOX, (0.01, 5.0), 0.04) == ["left"]


class TestAPortOnItsOwnSymbol:
    def a_block(self):
        """A 40 x 20 block about (50, 50) with a port in the run of each side, one at a
        corner and one inside it."""
        ports = {
            "left": port(30.0, 45.0),
            "right": port(70.0, 55.0),
            "top": port(42.0, 40.0),
            "bottom": port(58.0, 60.0),
            "corner": port(30.0, 40.0),
            "inside": port(50.0, 50.0),
        }
        group = diagram.RepresentationGroup(
            represents=Tank(),
            groups=[symbol(block_shape(40.0, 20.0), 50.0, 50.0)],
            nodePositions=list(ports.values()),
        )
        return sheet(group), group, ports

    def test_its_axis_is_the_normal_of_the_side_it_lies_on(self):
        drawing, group, ports = self.a_block()
        sides = PortSides(drawing)

        assert sides.symbol_group(ports["left"]) is group
        assert {name: sides.axis(ports[name]) for name in ("left", "right", "top", "bottom")} == {
            "left": (-1, 0),
            "right": (1, 0),
            "top": (0, -1),
            "bottom": (0, 1),
        }

    def test_whatever_the_line_drawn_to_it_does(self):
        """A line that reaches the left side's port from above runs along the block's edge;
        the port's axis is still the side's."""
        drawing, _group, ports = self.a_block()

        assert PortSides(drawing).axis(ports["left"], drawn=(0, -1)) == (-1, 0)

    def test_at_a_corner_and_inside_the_symbol_the_drawn_leg_stands(self):
        drawing, _group, ports = self.a_block()
        sides = PortSides(drawing)

        for name in ("corner", "inside"):
            assert sides.axis(ports[name]) is None
            assert sides.axis(ports[name], drawn=(0, 1)) == (0, 1)

    def test_a_port_on_a_circle_has_the_side_it_is_seen_from(self):
        """Inside the box, on the outline: where a bubble's port is placed off the middle of
        a side."""
        third_down_the_left = port(50.0 - (8.0**2 - 3.0**2) ** 0.5, 47.0)
        group = diagram.RepresentationGroup(
            represents=Tank(),
            groups=[symbol(bubble_shape(16.0, 16.0), 50.0, 50.0)],
            nodePositions=[third_down_the_left],
        )

        assert PortSides(sheet(group)).axis(third_down_the_left, drawn=(0, 1)) == (-1, 0)

    def test_the_tolerance_is_relative_to_the_symbols_size(self):
        """A drawing in metres has symbols a hundredth across: a thousandth of a unit off the
        side is on it for a block 40 wide and off it for one 0.04 wide."""
        large = port(30.001, 50.0)
        small = port(0.019, 0.02)
        big_block = diagram.RepresentationGroup(
            represents=Tank(),
            groups=[symbol(block_shape(40.0, 20.0), 50.0, 50.0)],
            nodePositions=[large],
        )
        small_block = diagram.RepresentationGroup(
            represents=Tank(),
            groups=[symbol(block_shape(0.04, 0.02), 0.04, 0.02)],
            nodePositions=[small],
        )
        sides = PortSides(sheet(big_block, small_block))

        assert sides.axis(large) == (-1, 0)
        assert sides.axis(small) is None

    def test_a_nozzles_port_is_on_the_nozzles_symbol_not_on_its_vessels(self):
        """Imported drawings nest ``RG(vessel) -> RG(nozzle) -> RG(node)``."""
        tip = port(72.0, 50.0)
        node = diagram.RepresentationGroup(represents=PipingNode(), nodePositions=[tip])
        nozzle = diagram.RepresentationGroup(
            represents=Tank(), groups=[symbol(block_shape(4.0, 2.0), 70.0, 50.0), node]
        )
        vessel = diagram.RepresentationGroup(
            represents=Tank(), groups=[symbol(block_shape(40.0, 60.0), 50.0, 50.0), nozzle]
        )
        sides = PortSides(sheet(vessel))

        assert sides.symbol_group(tip) is nozzle
        assert sides.axis(tip) == (1, 0)

    def test_a_port_of_no_symbol_keeps_its_drawn_leg(self):
        """An open end in a pipe's drawing; and a flow arrow beside it is nobody's symbol."""
        open_end = port(10.0, 10.0)
        pipe = diagram.RepresentationGroup(
            represents=Tank(),
            groups=[diagram.PipeFlowArrow(elements=symbol(arrowhead_shape(), 10.0, 10.0).elements)],
            nodePositions=[open_end],
        )
        sides = PortSides(sheet(pipe))

        assert sides.symbol_group(open_end) is None
        assert sides.axis(open_end, drawn=(1, 0)) == (1, 0)

    def test_the_climb_to_a_symbol_stops_at_a_piping_segment(self):
        """Past a segment the nearest symbol is another object's."""
        end = port(30.0, 45.0)
        node = diagram.RepresentationGroup(represents=PipingNode(), nodePositions=[end])
        segment = diagram.RepresentationGroup(
            represents=PipingNetworkSegment(),
            groups=[symbol(block_shape(40.0, 20.0), 50.0, 50.0), node],
        )

        assert PortSides(sheet(segment)).symbol_group(end) is None


def agreement(model) -> tuple[int, int, int]:
    """Over every line end on a port that lies on a side of its own symbol: how many, at how
    many the drawn leg runs along that side's normal, and at how many along another axis."""
    sides = PortSides(model.diagram)
    sided = agree = differ = 0
    for line, _holder in routing.iter_connector_lines(model.diagram):
        polyline = routing.polyline_of(line)
        for role, end in (("source", line.source), ("target", line.target)):
            own = sides.axis(end) if end is not None else None
            if own is None:
                continue
            sided += 1
            drawn = routing.port_axis(polyline, role)
            agree += drawn == own
            differ += drawn is not None and drawn != own
    return sided, agree, differ


@on_both_reference_pids
def test_every_such_port_of_the_reference_drawing_has_the_side_its_line_leaves_by(
    loaded_example_dexpi,
):
    """49 of the drawing's 70 line ends are on a port that lies on a side of its own symbol,
    and at every one the verified drawing's line leaves along that side's normal: the side
    and the drawn leg give the same axis."""
    assert agreement(loaded_example_dexpi) == (49, 49, 0)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("dexpi_training_test_cases/C01V04-VER.EX01.xml", (49, 39, 0)),
        ("dexpi_training_test_cases/C02V03-VER.EX02.xml", (14, 8, 0)),
        # Its flanges are drawn as one line each: a box without width, on two sides of which
        # a port lies at once, so three ends of eight are read and none against its line.
        ("dexpi_training_test_cases/C03V04-VER.EX02.xml", (3, 2, 0)),
    ],
    ids=["C01V04", "C02V03", "C03V04"],
)
def test_no_drawn_leg_of_the_proteus_drawings_runs_against_its_ports_side(path, expected):
    """The rest have no leg to read an axis from: a line end drawn as one point."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = load_xml_file(DATA / path)

    assert agreement(model) == expected


def test_where_they_differ_the_drawn_leg_is_the_one_at_fault():
    """The vendor export starts seven pipes with a leg under a thousandth of a unit long,
    which reads as "down" or "up" beside a component that faces right."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = load_xml_file(DATA / "exports" / "xvisual" / "pump_example_v2.xml", strict=False)
    sides = PortSides(model.diagram)

    wrong = []
    for line, _holder in routing.iter_connector_lines(model.diagram):
        polyline = routing.polyline_of(line)
        if line.source is None or sides.axis(line.source) is None:
            continue
        drawn = routing.port_axis(polyline, "source")
        if drawn is not None and drawn != sides.axis(line.source):
            first_leg = abs(polyline[1][1] - polyline[0][1])
            wrong.append((sides.axis(line.source), drawn[0], first_leg < 1e-3))

    assert wrong == [((1, 0), 0, True)] * 7
