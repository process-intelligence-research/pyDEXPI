"""Flow arrows: reading where an arrow lies on its line, which way the flow runs along a
line, how far an arrow reaches, and the arrow an id names.

The geometry is ``pydexpi.toolkits.flow_arrows``.
"""

import math
from typing import ClassVar

import pytest

from pydexpi.pydexpi_classes.core import diagram
from pydexpi.pydexpi_classes.pydexpi_classes import (
    MaterialPort,
    Pipe,
    PipingNode,
    PipingNodePosition,
    PortDirection,
    PortNodePosition,
    SignalConveyingFunction,
    Stream,
    Tank,
)
from pydexpi.toolkits import flow_arrows
from pydexpi.toolkits.diagram_toolkit import PIPE_LINE_STROKE
from tests.fixtures.shapes import arrowhead_shape


def line_through(*points) -> diagram.ConnectorLine:
    return diagram.ConnectorLine(
        innerPoints=[diagram.Point(x=x, y=y) for x, y in points], stroke=PIPE_LINE_STROKE
    )


def arrow_at(x: float, y: float, rotation: float = 0.0) -> diagram.PipeFlowArrow:
    return diagram.PipeFlowArrow(
        elements=[
            diagram.ShapeUsage(
                shape=arrowhead_shape(),
                isMirrored=False,
                position=diagram.Point(x=x, y=y),
                rotation=rotation,
                scaleX=1.0,
                scaleY=1.0,
            )
        ]
    )


def drawing(line, *arrows) -> diagram.Diagram:
    """A sheet holding one drawing: the line and its arrows, as a segment's or a stream's."""
    holder = diagram.RepresentationGroup(
        represents=Tank(), groups=[diagram.Static(elements=[line]), *arrows]
    )
    return diagram.Diagram(
        represents=Tank(),
        groups=[holder],
        name="sheet",
        minX=0,
        minY=0,
        maxX=100,
        maxY=100,
        backgroundColor=diagram.Color(r=255, g=255, b=255),
    )


def reroute(line, *points) -> None:
    line.innerPoints = [diagram.Point(x=x, y=y) for x, y in points]


class TestPoseOnLine:
    LINE: ClassVar[list] = [(0.0, 0.0), (10.0, 0.0), (10.0, 20.0)]

    @pytest.mark.parametrize(
        ("end", "distance", "expected"),
        [
            ("target", 0.0, ((10.0, 20.0), 90.0)),
            ("target", 5.0, ((10.0, 15.0), 90.0)),
            ("source", 0.0, ((0.0, 0.0), 0.0)),
            ("source", 4.0, ((4.0, 0.0), 0.0)),
            # At the corner: the leg on the side of the end it was reached from.
            ("source", 10.0, ((10.0, 0.0), 0.0)),
            ("source", 12.0, ((10.0, 2.0), 90.0)),
        ],
    )
    def test_a_distance_along_the_line_from_one_end(self, end, distance, expected):
        assert flow_arrows.pose_on_line(self.LINE, end, distance) == expected

    def test_a_distance_is_held_to_half_the_line(self):
        """An arrow nearer one end stays nearer it, however short the line has become."""
        assert flow_arrows.pose_on_line(self.LINE, "target", 100.0) == ((10.0, 5.0), 90.0)
        assert flow_arrows.pose_on_line(self.LINE, "source", 100.0) == ((10.0, 5.0), 90.0)

    def test_a_lateral_offset_is_to_the_right_of_the_way_the_line_runs(self):
        # Y runs down the sheet: right of +x is +y, right of +y is -x.
        assert flow_arrows.pose_on_line(self.LINE, "source", 4.0, 0.5)[0] == (4.0, 0.5)
        assert flow_arrows.pose_on_line(self.LINE, "target", 5.0, 0.5)[0] == pytest.approx(
            (9.5, 15.0)
        )

    def test_a_line_without_length_has_no_pose(self):
        assert flow_arrows.pose_on_line([(1.0, 1.0), (1.0, 1.0)], "target", 0.0) is None
        assert flow_arrows.pose_on_line([], "target", 0.0) is None


class TestBind:
    def test_an_arrow_is_bound_to_the_line_it_lies_on(self):
        line = line_through((0, 0), (10, 0), (10, 20))
        sheet = drawing(line, arrow_at(10, 17, 90))

        (binding,) = flow_arrows.bind(sheet)

        assert binding.line is line
        assert (binding.end, binding.distance, binding.on_end_leg) == ("target", 3.0, True)
        assert (binding.offset, binding.lateral) == (0.0, 0.0)

    def test_an_arrow_on_another_leg_than_its_nearer_ends(self):
        """Nearer the target along the line, yet on the leg the source starts."""
        line = line_through((0, 0), (0, 30), (5, 30))
        sheet = drawing(line, arrow_at(0, 20, 90))

        (binding,) = flow_arrows.bind(sheet)

        assert (binding.end, binding.distance, binding.on_end_leg) == ("target", 15.0, False)

    def test_an_arrow_pointing_against_its_line_keeps_that(self):
        (binding,) = flow_arrows.bind(drawing(line_through((0, 0), (10, 0)), arrow_at(6, 0, 180)))

        assert binding.offset == 180.0

    def test_an_arrow_beside_its_line_is_bound_within_the_tolerance_and_not_beyond(self):
        near = flow_arrows.FLOW_ARROW_TOLERANCE / 2
        (binding,) = flow_arrows.bind(drawing(line_through((0, 0), (10, 0)), arrow_at(6, near)))
        assert binding.lateral == pytest.approx(near)

        far = flow_arrows.FLOW_ARROW_TOLERANCE * 2
        assert flow_arrows.bind(drawing(line_through((0, 0), (10, 0)), arrow_at(6, far))) == []

    def test_an_arrow_belongs_to_the_lines_of_its_own_drawing_only(self):
        """Another drawing's line through the same point is not its line; a line nested in its
        own drawing is, as a segment's pipe is drawn in a group of the segment's."""
        nested = line_through((0, 0), (10, 0))
        own = diagram.RepresentationGroup(
            represents=Tank(),
            groups=[
                arrow_at(6, 0),
                diagram.RepresentationGroup(
                    represents=Tank(), groups=[diagram.Static(elements=[nested])]
                ),
            ],
        )
        other = diagram.RepresentationGroup(
            represents=Tank(), groups=[diagram.Static(elements=[line_through((6, -5), (6, 5))])]
        )
        sheet = drawing(line_through((50, 50), (60, 50)))
        sheet.groups = [other, own]

        (binding,) = flow_arrows.bind(sheet)

        assert binding.line is nested

    def test_a_drawing_without_an_arrow_binds_nothing(self):
        assert flow_arrows.bind(drawing(line_through((0, 0), (10, 0)))) == []
        assert flow_arrows.bind(None) == []

    def test_a_round_trip_through_bind_and_pose_is_exact(self):
        """What `bind` reads, `pose_on_line` gives back: an arrow is never moved for rounding."""
        line = line_through((1.5, 2.25), (40.125, 2.25), (40.125, 77.0), (3.0, 77.0))
        for x, y, rotation in [(12.0, 2.25, 0.0), (40.125, 30.0, 90.0), (20.0, 77.0, 180.0)]:
            sheet = drawing(line, arrow_at(x, y, rotation))
            (binding,) = flow_arrows.bind(sheet)
            point, angle = flow_arrows.pose_on_line(
                list(binding.polyline), binding.end, binding.distance, binding.lateral
            )
            assert math.dist(point, (x, y)) < 1e-12
            assert (angle + binding.offset) % 360 == rotation


def a_drawn_pipe(*, against: bool = False, open_end: str | None = None):
    """A pipe from one node to another and its line from (0, 0) to (10, 0), held by the
    pipe's own drawing: ``(sheet, pipe, line)``.

    `against` draws the line from the pipe's target node to its source node. `open_end` leaves
    that end of the line on a position that draws no node, as an open-ended pipe has."""
    source, target = PipingNode(), PipingNode()
    pipe = Pipe(sourceNode=source, targetNode=target)
    first, last = (target, source) if against else (source, target)
    ends = {
        "source": PipingNodePosition(node=first, position=diagram.Point(x=0.0, y=0.0)),
        "target": PipingNodePosition(node=last, position=diagram.Point(x=10.0, y=0.0)),
    }
    if open_end is not None:
        ends[open_end].node = None
    line = diagram.ConnectorLine(
        source=ends["source"], target=ends["target"], stroke=PIPE_LINE_STROKE
    )
    holder = diagram.RepresentationGroup(represents=pipe, groups=[diagram.Static(elements=[line])])
    sheet = drawing(line_through((50, 50), (60, 50)))
    sheet.groups.append(holder)
    return sheet, pipe, line


class TestTheFlowAlongALine:
    """A line runs from its source to its target; what it draws says which way the flow
    runs."""

    def test_a_pipes_line_drawn_from_its_source_node_to_its_target_node_runs_with_the_flow(self):
        sheet, _pipe, line = a_drawn_pipe()

        assert flow_arrows.flow_along(line, sheet.groups[-1]) == 1

    def test_drawn_the_other_way_it_runs_against_it(self):
        sheet, _pipe, line = a_drawn_pipe(against=True)

        assert flow_arrows.flow_along(line, sheet.groups[-1]) == -1

    def test_swapping_the_pipes_ends_turns_the_flow_round_under_the_line(self):
        """A pipe whose ends are swapped: the line stays as drawn."""
        sheet, pipe, line = a_drawn_pipe()

        pipe.sourceNode, pipe.targetNode = pipe.targetNode, pipe.sourceNode

        assert flow_arrows.flow_along(line, sheet.groups[-1]) == -1

    @pytest.mark.parametrize("open_end", ["source", "target"])
    def test_one_end_that_draws_a_node_is_enough(self, open_end):
        sheet, _pipe, line = a_drawn_pipe(open_end=open_end)

        assert flow_arrows.flow_along(line, sheet.groups[-1]) == 1

    def test_a_connections_line_is_read_by_its_two_ports(self):
        out_port = MaterialPort.model_construct(nominalDirection=PortDirection.OUTLET)
        in_port = MaterialPort.model_construct(nominalDirection=PortDirection.INLET)
        stream = Stream.model_construct(source=out_port, target=in_port)
        line = diagram.ConnectorLine(
            source=PortNodePosition(port=in_port, position=diagram.Point(x=0.0, y=0.0)),
            target=PortNodePosition(port=out_port, position=diagram.Point(x=10.0, y=0.0)),
            stroke=PIPE_LINE_STROKE,
        )
        holder = diagram.RepresentationGroup(
            represents=stream, groups=[diagram.Static(elements=[line])]
        )

        assert flow_arrows.flow_along(line, holder) == -1
        line.source, line.target = line.target, line.source
        assert flow_arrows.flow_along(line, holder) == 1

    def test_a_delegations_line_runs_the_way_its_connection_does(self):
        """Into the block for an inlet, super port to delegate; out of it for anything else."""
        outer = MaterialPort.model_construct(nominalDirection=PortDirection.INLET)
        inner = MaterialPort.model_construct(
            nominalDirection=PortDirection.INLET, superReference=outer
        )
        line = diagram.ConnectorLine(
            source=PortNodePosition(port=outer, position=diagram.Point(x=0.0, y=0.0)),
            target=PortNodePosition(port=inner, position=diagram.Point(x=10.0, y=0.0)),
            stroke=PIPE_LINE_STROKE,
        )
        holder = diagram.RepresentationGroup(
            represents=inner, groups=[diagram.Static(elements=[line])]
        )

        assert flow_arrows.flow_along(line, holder) == 1
        inner.nominalDirection = PortDirection.OUTLET
        assert flow_arrows.flow_along(line, holder) == -1

    def test_the_model_does_not_say_for_a_free_line_a_signal_line_or_ends_that_disagree(self):
        sheet, pipe, line = a_drawn_pipe()
        holder = sheet.groups[-1]

        free = line_through((0, 0), (10, 0))
        assert flow_arrows.flow_along(free, holder) == 0
        signal = diagram.RepresentationGroup(
            represents=SignalConveyingFunction(), groups=[diagram.Static(elements=[line])]
        )
        assert flow_arrows.flow_along(line, signal) == 0
        # Both ends draw the node the flow leaves: one says with it, the other against.
        line.target.node = pipe.sourceNode
        assert flow_arrows.flow_along(line, holder) == 0

    def test_bind_reads_it_for_each_arrow(self):
        sheet, _pipe, line = a_drawn_pipe(against=True)
        sheet.groups[-1].groups.append(arrow_at(8.0, 0.0))

        (binding,) = flow_arrows.bind(sheet)

        assert (binding.line is line, binding.flow) == (True, -1)


class TestTheFootprint:
    def test_the_arrowhead_reaches_its_length_behind_its_tip_and_nothing_ahead(self):
        (usage,) = arrow_at(5.0, 5.0).elements

        assert flow_arrows.footprint(usage) == pytest.approx((3.0, 0.0))

    @pytest.mark.parametrize("rotation", [0.0, 90.0, 180.0, 270.0])
    def test_whichever_way_it_points(self, rotation):
        (usage,) = arrow_at(5.0, 5.0, rotation).elements

        assert flow_arrows.footprint(usage) == pytest.approx((3.0, 0.0))

    def test_and_at_the_scale_it_is_drawn_at(self):
        (usage,) = arrow_at(5.0, 5.0).elements
        usage.scaleX = usage.scaleY = 0.5

        assert flow_arrows.footprint(usage) == pytest.approx((1.5, 0.0))


class TestAnArrowByItsId:
    def test_by_its_usage_and_by_its_group(self):
        group = arrow_at(2.0, 0.0)
        group.elements.append(arrow_at(8.0, 0.0).elements[0])
        sheet = drawing(line_through((0, 0), (10, 0)), group)
        first, second = group.elements

        assert [entry[0] for entry in flow_arrows.arrow_of(sheet, first.id)] == [first]
        assert [entry[0] for entry in flow_arrows.arrow_of(sheet, group.id)] == [first, second]
        ((_usage, held_by, holder),) = flow_arrows.arrow_of(sheet, second.id)
        assert (held_by is group, holder is sheet.groups[0]) == (True, True)

    def test_no_other_id_names_one(self):
        sheet = drawing(line_through((0, 0), (10, 0)), arrow_at(2.0, 0.0))

        assert flow_arrows.arrow_of(sheet, sheet.groups[0].id) == []
        assert flow_arrows.arrow_of(sheet, "nothing") == []
