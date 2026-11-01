"""The geometry of a drawn block flow diagram: ``pydexpi.toolkits.process_drawing``.

Where a port sits on a block's box, which step draws a port, where a drawing belongs, what an
outline is and how far a point lies from it, and the lines of a delegation.
"""

import math

import pytest

from pydexpi.pydexpi_classes.core import diagram
from pydexpi.pydexpi_classes.pydexpi_classes import (
    MaterialPort,
    Mixing,
    PortDirection,
    PortNodePosition,
)
from pydexpi.toolkits.diagram_toolkit import (
    PIPE_LINE_STROKE,
    Bounds,
    get_representation_group_of_object,
)
from pydexpi.toolkits.process_drawing import (
    connection_lines,
    drawing_above,
    drawing_owner_of,
    drawing_owners,
    drawing_step_of,
    drawing_steps,
    drawings_below,
    drawn_ports,
    fraction_on_side,
    outline_distance,
    own_usage,
    point_on_side,
    port_positions,
    side_of,
)
from pydexpi.toolkits.process_toolkit import ports_of
from tests.fixtures import find, information_flow_by_hand, load_fixture
from tests.fixtures.shapes import block_shape, placeholder_shape


def process_document(*, with_information_flow: bool = False):
    """The small saved block flow diagram; with `with_information_flow`, with the measuring
    activity TI-1 in it as well."""
    if with_information_flow:
        return load_fixture("process_document_with_measuring_activity")
    return load_fixture("process_document")


def drawn_document():
    """The same document drawn on a sheet, saved."""
    return load_fixture("drawn_document")


BOX = Bounds(10.0, 20.0, 50.0, 40.0)


def _usage(shape, x=0.0, y=0.0, **fields) -> diagram.ShapeUsage:
    values = {"isMirrored": False, "rotation": 0.0, "scaleX": 1.0, "scaleY": 1.0, **fields}
    return diagram.ShapeUsage(shape=shape, position=diagram.Point(x=x, y=y), **values)


def _group(represents, *elements, positions=()) -> diagram.RepresentationGroup:
    return diagram.RepresentationGroup(
        represents=represents,
        groups=[diagram.Static(elements=list(elements))],
        nodePositions=list(positions),
    )


def _port(direction: PortDirection) -> MaterialPort:
    return MaterialPort.model_construct(
        identifier="p", nominalDirection=direction, connectorReference=None
    )


class TestWhereAPortSits:
    @pytest.mark.parametrize(
        ("side", "fraction", "point"),
        [
            ("left", 0.25, (10.0, 25.0)),
            ("right", 0.5, (50.0, 30.0)),
            ("top", 0.75, (40.0, 20.0)),
            ("bottom", 0.0, (10.0, 40.0)),
        ],
    )
    def test_a_fraction_runs_down_a_vertical_side_and_along_a_horizontal_one(
        self, side, fraction, point
    ):
        assert point_on_side(BOX, side, fraction) == point
        assert side_of(BOX, point) == ("left" if point == (10.0, 40.0) else side)
        if side_of(BOX, point) == side:
            assert fraction_on_side(BOX, side, point) == pytest.approx(fraction)

    def test_a_point_on_no_side_has_none(self):
        assert side_of(BOX, (30.0, 30.0)) is None
        assert side_of(BOX, (10.4, 30.0)) is None
        assert side_of(BOX, (10.4, 30.0), tolerance=0.5) == "left"
        # On the left side's line, but past its end.
        assert side_of(BOX, (10.0, 60.0), tolerance=0.5) is None

    def test_a_degenerate_side_reads_the_middle(self):
        flat = Bounds(0.0, 5.0, 10.0, 5.0)

        assert fraction_on_side(flat, "left", (0.0, 5.0)) == 0.5


class TestWhichStepDrawsAPort:
    def test_a_ports_own_step(self):
        model = process_document()
        reactor = find(model, "R-101")
        (port,) = ports_of(reactor)

        assert drawing_step_of(model, port) is reactor
        assert drawing_steps(model)[id(port)] is reactor
        assert drawn_ports(reactor) == [port]

    def test_a_port_of_an_instrumentation_activity_is_drawn_on_the_activity(self):
        """On no step, and on the activity that owns it: ``drawing_owners`` is where a
        port is drawn, ``drawing_steps`` the steps among them."""
        model = process_document(with_information_flow=True)
        activity = find(model, "TI-1")
        flow = information_flow_by_hand(model, activity, find(model, "R-101"))

        assert drawing_step_of(model, flow.source) is None
        assert drawing_step_of(model, flow.target) is find(model, "R-101")
        assert drawing_owner_of(model, flow.source) is activity
        assert drawing_owner_of(model, flow.target) is find(model, "R-101")
        assert drawn_ports(activity) == [flow.source]
        owners = drawing_owners(model)
        assert {key: owner for key, owner in owners.items() if key in drawing_steps(model)} == (
            drawing_steps(model)
        )
        assert len(owners) == len(drawing_steps(model)) + 1

    def test_a_port_of_a_step_detail_is_drawn_on_the_step(self):
        from pydexpi.pydexpi_classes.pydexpi_classes import (
            Agitating,
            MultiLanguageString,
            SingleLanguageString,
        )

        model = process_document()
        reactor = find(model, "R-101")
        port = _port(PortDirection.INLET)
        detail = Agitating(
            identifier="A-1",
            description=MultiLanguageString(
                singleLanguageStrings=[SingleLanguageString(language="en", value="Agitator")]
            ),
        )
        detail.ports.append(port)
        reactor.processStepDetails.append(detail)

        assert drawing_step_of(model, port) is reactor
        assert drawn_ports(reactor)[-1] is port


class TestDrawnPositions:
    def test_every_port_maps_to_its_positions_with_the_group_holding_them(self):
        model = drawn_document()
        positions = port_positions(model.diagram)
        reactor = find(model, "R-101")
        (port,) = ports_of(reactor)

        ((group, position),) = positions[id(port)]

        assert group.represents is reactor
        assert isinstance(position, PortNodePosition) and position.port is port
        assert sum(len(found) for found in positions.values()) == 4

    def test_a_model_without_a_diagram_has_none(self):
        assert port_positions(None) == {}
        assert connection_lines(None) == []

    def test_connection_lines_are_those_drawn_for_a_process_connection(self):
        model = drawn_document()

        assert [holder.represents.identifier for _line, holder in connection_lines(model.diagram)]
        assert len(connection_lines(model.diagram)) == 2

    def test_own_usage_is_the_symbol_in_the_groups_own_static(self):
        model = drawn_document()
        group = port_positions(model.diagram)[id(ports_of(find(model, "R-101"))[0])][0][0]

        assert own_usage(group).shape.id == "pyDEXPI_ProcessBlock_40x20"
        assert own_usage(diagram.RepresentationGroup(represents=find(model, "R-101"))) is None


class TestWhereADrawingBelongs:
    """``drawing_above`` and ``drawings_below``: where a step's drawing belongs."""

    @staticmethod
    def _steps():
        """A > B > C > D, as steps holding each other, with the hierarchy read off them."""
        d = Mixing(identifier="D")
        c = Mixing(identifier="C", subProcessSteps=[d])
        b = Mixing(identifier="B", subProcessSteps=[c])
        a = Mixing(identifier="A", subProcessSteps=[b])
        parents = {id(b): a, id(c): b, id(d): c}
        return a, b, c, d, lambda step: parents.get(id(step))

    def test_the_nearest_drawn_step_at_or_above_holds_it(self):
        a, b, c, _d, parent_of = self._steps()
        drawn = {id(a): _group(a), id(c): _group(c)}

        assert drawing_above(c, parent_of, drawn) is drawn[id(c)]
        assert drawing_above(b, parent_of, drawn) is drawn[id(a)]
        assert drawing_above(a, parent_of, drawn) is drawn[id(a)]

    def test_nothing_drawn_above_means_the_sheet_which_is_the_callers(self):
        a, b, _c, _d, parent_of = self._steps()

        assert drawing_above(b, parent_of, {}) is None
        assert drawing_above(None, parent_of, {id(a): _group(a)}) is None

    def test_a_hierarchy_that_loops_ends(self):
        a, b, _c, _d, _parent_of = self._steps()
        loop = {id(a): b, id(b): a}

        assert drawing_above(a, lambda step: loop.get(id(step)), {}) is None

    def test_the_drawings_below_are_the_nearest_drawn_ones(self):
        a, _b, c, d, _parent_of = self._steps()
        drawn = {id(c): _group(c), id(d): _group(d)}

        # B is not drawn, so the walk goes on to C; D is below a drawn step, and C's to hold.
        assert drawings_below(a, drawn) == [(c, drawn[id(c)])]
        assert drawings_below(c, drawn) == [(d, drawn[id(d)])]
        assert drawings_below(d, drawn) == []
        assert drawings_below(a, {}) == []

    def test_a_step_listed_under_itself_is_walked_once(self):
        a, b, _c, _d, _parent_of = self._steps()
        b.subProcessSteps.append(a)
        drawn = {id(a): _group(a), id(b): _group(b)}

        assert drawings_below(a, drawn) == [(b, drawn[id(b)])]
        assert drawings_below(a, {}) == []


class TestTheOutline:
    def test_a_block_is_measured_by_its_nearest_edge(self):
        model = process_document()
        group = _group(find(model, "R-101"), _usage(block_shape(40.0, 20.0), x=100.0, y=100.0))

        assert outline_distance(group, (120.0, 100.0)) == 0.0
        assert outline_distance(group, (123.0, 100.0)) == pytest.approx(3.0)
        # Inside, as far as the nearest edge: the top and bottom, 10 away.
        assert outline_distance(group, (100.0, 100.0)) == pytest.approx(10.0)
        assert outline_distance(group, (123.0, 114.0)) == pytest.approx(5.0)

    def test_a_usage_is_measured_placed_scaled_turned_and_mirrored(self):
        model = process_document()
        shape = diagram.Shape(
            name="L",
            symbolRegistrationNumber="L",
            primitives=[
                diagram.PolyLine(
                    points=[diagram.Point(x=0, y=0), diagram.Point(x=10, y=0)],
                    stroke=PIPE_LINE_STROKE,
                )
            ],
        )
        turned = _group(
            find(model, "R-101"), _usage(shape, x=5.0, y=5.0, rotation=90.0, scaleX=2.0)
        )
        mirrored = _group(find(model, "R-101"), _usage(shape, x=5.0, y=5.0, isMirrored=True))

        # Turned a quarter clockwise in the Y-down sheet: from (5, 5) down to (5, 25).
        assert outline_distance(turned, (5.0, 25.0)) == pytest.approx(0.0)
        assert outline_distance(turned, (8.0, 15.0)) == pytest.approx(3.0)
        # Mirrored: from (5, 5) left to (-5, 5).
        assert outline_distance(mirrored, (-5.0, 5.0)) == pytest.approx(0.0)

    def test_a_polygon_closes_and_an_ellipse_is_its_curve(self):
        model = process_document()
        triangle = diagram.Polygon(
            points=[
                diagram.Point(x=0, y=0),
                diagram.Point(x=10, y=0),
                diagram.Point(x=0, y=10),
            ],
            stroke=PIPE_LINE_STROKE,
            fillStyle=diagram.FillStyle.TRANSPARENT,
        )
        circle = diagram.Ellipse(
            center=diagram.Point(x=50, y=50),
            horizontalSemiAxis=10.0,
            verticalSemiAxis=10.0,
            rotation=0.0,
            stroke=PIPE_LINE_STROKE,
            fillStyle=diagram.FillStyle.TRANSPARENT,
        )
        group = _group(find(model, "R-101"), triangle, circle)

        # The closing edge from (0, 10) back to (0, 0).
        assert outline_distance(group, (-2.0, 5.0)) == pytest.approx(2.0)
        assert outline_distance(group, (50.0, 63.0)) == pytest.approx(3.0, abs=1e-3)
        assert outline_distance(group, (50.0, 50.0)) == pytest.approx(10.0, abs=1e-3)

    def test_an_arc_is_measured_between_its_angles(self):
        model = process_document()
        arc = diagram.EllipseArc(
            center=diagram.Point(x=0, y=0),
            horizontalSemiAxis=10.0,
            verticalSemiAxis=10.0,
            rotation=0.0,
            startAngle=0.0,
            endAngle=90.0,
            stroke=PIPE_LINE_STROKE,
        )
        group = _group(find(model, "R-101"), arc)

        assert outline_distance(group, (10.0, 0.0)) == pytest.approx(0.0, abs=1e-9)
        # Opposite the arc: the nearest point of it is one of its two ends.
        assert outline_distance(group, (-10.0, 0.0)) == pytest.approx(math.hypot(10, 10), abs=1e-6)

    def test_an_arc_through_zero_runs_from_its_start_on_to_its_end(self):
        # 270 to 90 is the half through 0, not the half back through 180.
        model = process_document()
        arc = diagram.EllipseArc(
            center=diagram.Point(x=0, y=0),
            horizontalSemiAxis=10.0,
            verticalSemiAxis=10.0,
            rotation=0.0,
            startAngle=270.0,
            endAngle=90.0,
            stroke=PIPE_LINE_STROKE,
        )
        group = _group(find(model, "R-101"), arc)

        assert outline_distance(group, (10.0, 0.0)) == pytest.approx(0.0, abs=1e-9)
        assert outline_distance(group, (-10.0, 0.0)) == pytest.approx(math.hypot(10, 10), abs=1e-6)

    def test_the_rulings_of_a_label_are_not_the_outline(self):
        # A table drawn as a Label is polylines, nested under the object it annotates.
        model = process_document()
        ruling = diagram.PolyLine(
            points=[diagram.Point(x=50, y=0), diagram.Point(x=60, y=0)], stroke=PIPE_LINE_STROKE
        )
        group = diagram.RepresentationGroup(
            represents=find(model, "R-101"),
            groups=[
                diagram.Label(elements=[ruling]),
                diagram.Static(elements=[_usage(block_shape(4.0, 4.0))]),
            ],
        )

        assert outline_distance(group, (55.0, 0.0)) == pytest.approx(53.0)

    def test_labels_other_objects_lines_and_hidden_usages_are_not_the_outline(self):
        model = process_document()
        reactor, separator = find(model, "R-101"), find(model, "S-101")
        text = diagram.Text(
            text="Reactor",
            font="Calibri",
            size=3.0,
            position=diagram.Point(x=0, y=0),
            rotation=0.0,
            alignment=diagram.TextAlignment.CENTERCENTER,
            color=diagram.Color(r=0, g=0, b=0),
        )
        group = diagram.RepresentationGroup(
            represents=reactor,
            groups=[
                diagram.Label(elements=[text]),
                diagram.Static(
                    elements=[
                        text.model_copy(),
                        _usage(block_shape(4.0, 4.0), scaleX=0.0, scaleY=0.0),
                        diagram.ConnectorLine(
                            innerPoints=[diagram.Point(x=0, y=0), diagram.Point(x=9, y=9)],
                            stroke=PIPE_LINE_STROKE,
                        ),
                    ]
                ),
                _group(separator, _usage(block_shape(4.0, 4.0))),
            ],
        )

        assert outline_distance(group, (0.0, 0.0)) is None

    def test_a_placeholder_has_no_outline(self):
        model = process_document()
        group = _group(find(model, "R-101"), _usage(placeholder_shape()))

        assert outline_distance(group, (0.0, 0.0)) is None


def _diamond() -> diagram.Shape:
    """A square on its corner: its box touches it at four points only."""
    return diagram.Shape(
        id="Diamond",
        name="Diamond",
        symbolRegistrationNumber="D",
        primitives=[
            diagram.PolyLine(
                points=[
                    diagram.Point(x=x, y=y)
                    for x, y in [(-10, 0), (0, -10), (10, 0), (0, 10), (-10, 0)]
                ],
                stroke=PIPE_LINE_STROKE,
            )
        ],
    )


class TestOnTheOutline:
    """A port is placed by a side of the box around its symbol, and sits on the symbol."""

    def test_the_side_of_a_port_is_the_one_it_is_seen_from(self):
        from pydexpi.toolkits.process_drawing import port_side

        group = _group(Mixing(identifier="M"), _usage(_diamond(), 100, 100))

        assert port_side(group, (95.0, 95.0)) == "left"  # seen from the left and from the top
        assert port_side(group, (97.0, 93.0)) == "top"  # nearer the top of the box
        assert port_side(group, (105.0, 105.0)) == "right"
        assert port_side(group, (103.0, 107.0)) == "bottom"
        assert port_side(group, (90.0, 100.0)) == "left"  # on the box itself
        # Inside the symbol, outside its box, and a drawing without a symbol: on no side.
        assert port_side(group, (100.0, 100.0)) is None
        assert port_side(group, (70.0, 100.0)) is None
        assert (
            port_side(diagram.RepresentationGroup(represents=Mixing(identifier="M")), (0, 0))
            is None
        )

    def test_a_blocks_ports_read_the_side_of_its_box_as_before(self):
        from pydexpi.toolkits.process_drawing import port_side

        group = _group(Mixing(identifier="M"), _usage(block_shape(40, 20), 100, 100))

        for point in [(80.0, 95.0), (120.0, 108.0), (91.0, 90.0), (119.0, 110.0), (60.0, 100.0)]:
            assert port_side(group, point) == side_of(
                Bounds(80.0, 90.0, 120.0, 110.0), point, tolerance=1.0
            )


class TestDelegationLines:
    def test_the_ends_of_a_delegation_run_the_way_the_flow_does(self):
        from pydexpi.toolkits.process_drawing import delegation_ends

        outer_in, outer_out = _port(PortDirection.INLET), _port(PortDirection.OUTLET)
        inner_in, inner_out = _port(PortDirection.INLET), _port(PortDirection.OUTLET)
        inner_in.__dict__["superReference"] = outer_in
        inner_out.__dict__["superReference"] = outer_out

        assert delegation_ends(inner_in) == (outer_in, inner_in)
        assert delegation_ends(inner_out) == (inner_out, outer_out)
        assert delegation_ends(outer_in) is None

    def test_a_line_held_by_the_drawing_of_a_port_is_a_delegations(self):
        from pydexpi.toolkits.process_drawing import delegation_lines

        model = drawn_document()
        port = ports_of(find(model, "R-101"))[0]
        line = diagram.ConnectorLine(
            innerPoints=[diagram.Point(x=0, y=0), diagram.Point(x=5, y=0)], stroke=PIPE_LINE_STROKE
        )
        drawing = diagram.RepresentationGroup(
            represents=port, groups=[diagram.Static(elements=[line])]
        )
        get_representation_group_of_object(model, find(model, "R-101")).groups.append(drawing)

        assert delegation_lines(model.diagram) == [(line, drawing)]
        assert len(connection_lines(model.diagram)) == 2
        assert delegation_lines(None) == []
