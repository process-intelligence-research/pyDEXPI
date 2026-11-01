"""Tests for SegmentLinearOrder: the Proteus segment convention, at RECOMMENDED level.

One linear run, listed in flow order, with a PipeTee or PropertyBreak only at its ends. These
were part of the MANDATORY ``SegmentConnectivity`` until DEXPI 2.0.1 made the opposite
multiplicities of ``PipingConnection.SourceItem`` / ``TargetItem`` unlimited; DEXPI never
ordered a segment's lists.
"""

import pytest

from pydexpi.pydexpi_classes.plant import piping
from pydexpi.toolkits.piping_toolkit import DexpiCorruptPipingSegmentException, segment_chain
from pydexpi.validation.engine import LevelOfRecommendation, RuleScope
from pydexpi.validation.rules import SegmentConnectivity, SegmentLinearOrder


def _valve():
    return piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])


def _pipe(source=None, target=None):
    return piping.Pipe(sourceItem=source, targetItem=target)


def _descriptions(issues) -> list[str]:
    return [issue.long_description for issue in issues]


class TestMetadata:
    def test_it_is_recommended_and_object_scoped(self):
        rule = SegmentLinearOrder()

        assert rule.id == "pydexpi_segment_linear_order"
        assert rule.level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert rule.scope is RuleScope.OBJECT

    def test_its_source_names_the_convention_and_why_it_is_not_dexpi(self):
        source = SegmentLinearOrder.source

        assert "Proteus segment convention" in source
        assert "Not DEXPI 2.0.1" in source
        assert "not ordered" in source


class TestValidSegments:
    @pytest.mark.parametrize(
        "segment_fixture",
        [
            "single_item_segment",
            "single_connection_segment",
            "single_connection_no_source_or_target_segment",
            "basic_segment",
        ],
    )
    def test_the_fixtures_pass(self, segment_fixture, request):
        assert SegmentLinearOrder().validate(request.getfixturevalue(segment_fixture)) == []

    def test_an_empty_segment_is_left_to_segment_not_empty(self, empty_segment):
        assert SegmentLinearOrder().validate(empty_segment) == []

    @pytest.mark.parametrize("edge_type", [piping.PropertyBreak, piping.PipeTee])
    def test_an_edge_only_item_at_either_end_passes(self, edge_type):
        for at_start in (True, False):
            edge = edge_type(nodes=[piping.PipingNode(), piping.PipingNode()])
            valve1, valve2 = _valve(), _valve()
            items = [edge, valve1, valve2] if at_start else [valve1, valve2, edge]
            connections = [_pipe(items[0], items[1]), _pipe(items[1], items[2])]
            segment = piping.PipingNetworkSegment(
                items=items, connections=connections, sourceItem=items[0], targetItem=items[-1]
            )

            assert SegmentLinearOrder().validate(segment) == []


class TestNotOneRun:
    def test_an_item_with_two_incoming_connections(self):
        valve1, valve2, valve3 = _valve(), _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2, valve3],
            connections=[_pipe(valve1, valve3), _pipe(valve2, valve3)],
            sourceItem=valve1,
            targetItem=valve3,
        )

        issues = SegmentLinearOrder().validate(segment)

        assert any("multiple incoming connections" in text for text in _descriptions(issues))
        assert any("start point" in text for text in _descriptions(issues))
        assert all(
            issue.level_of_recommendation == LevelOfRecommendation.RECOMMENDED for issue in issues
        )

    def test_an_item_with_two_outgoing_connections(self):
        valve1, valve2, valve3 = _valve(), _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2, valve3],
            connections=[_pipe(valve1, valve2), _pipe(valve1, valve3)],
            sourceItem=valve1,
            targetItem=valve2,
        )

        issues = SegmentLinearOrder().validate(segment)

        assert any("multiple outgoing connections" in text for text in _descriptions(issues))
        assert any(valve1.id in issue.affected_component_ids for issue in issues)

    def test_a_closed_loop_has_no_start_point(self):
        valve1, valve2 = _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2],
            connections=[_pipe(valve1, valve2), _pipe(valve2, valve1)],
        )

        issues = SegmentLinearOrder().validate(segment)

        assert any("start point" in text for text in _descriptions(issues))
        assert any("end point" in text for text in _descriptions(issues))

    def test_a_loop_beside_the_run(self):
        """Every item has one way in and out and the ends are single, yet the loop is not on
        the run: what only walking the run finds."""
        valve1, valve2, valve3, valve4 = _valve(), _valve(), _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2, valve3, valve4],
            connections=[_pipe(valve1, valve2), _pipe(valve3, valve4), _pipe(valve4, valve3)],
            sourceItem=valve1,
            targetItem=valve2,
        )

        (issue,) = SegmentLinearOrder().validate(segment)

        assert issue.short_description == "Piping Network Segment is not one linear run"

    def test_not_one_run_is_reported_alone(self):
        """Order and edge items only mean something on one run."""
        valve1, tee, valve2, valve3 = _valve(), piping.PipeTee(nodes=[]), _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve3, tee, valve1, valve2],
            connections=[_pipe(valve1, tee), _pipe(tee, valve2), _pipe(tee, valve3)],
            sourceItem=valve1,
            targetItem=valve2,
        )

        issues = SegmentLinearOrder().validate(segment)

        assert issues
        assert not any("unsorted" in issue.short_description for issue in issues)
        assert not any("middle" in issue.short_description for issue in issues)


class TestOrderAndEdges:
    def test_items_out_of_flow_order(self):
        valve1, valve2, valve3 = _valve(), _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve3, valve2],
            connections=[_pipe(valve1, valve2), _pipe(valve2, valve3)],
            sourceItem=valve1,
            targetItem=valve3,
        )

        (issue,) = SegmentLinearOrder().validate(segment)

        assert "sorted" in issue.long_description
        assert issue.level_of_recommendation == LevelOfRecommendation.RECOMMENDED

    def test_connections_out_of_flow_order(self, basic_segment):
        basic_segment.connections.reverse()

        (issue,) = SegmentLinearOrder().validate(basic_segment)

        assert "unsorted" in issue.short_description

    def test_a_tee_and_a_property_break_in_the_middle(self):
        valve1, valve2 = _valve(), _valve()
        prop_break = piping.PropertyBreak(nodes=[piping.PipingNode(), piping.PipingNode()])
        pipe_tee = piping.PipeTee(nodes=[piping.PipingNode(), piping.PipingNode()])
        segment = piping.PipingNetworkSegment(
            items=[valve1, prop_break, pipe_tee, valve2],
            connections=[
                _pipe(valve1, prop_break),
                _pipe(prop_break, pipe_tee),
                _pipe(pipe_tee, valve2),
            ],
            sourceItem=valve1,
            targetItem=valve2,
        )

        issues = SegmentLinearOrder().validate(segment)

        assert len(issues) == 2
        assert all(
            issue.level_of_recommendation == LevelOfRecommendation.RECOMMENDED for issue in issues
        )
        messages = _descriptions(issues)
        assert any("Property Break" in message for message in messages)
        assert any("Pipe Tee" in message for message in messages)
        affected = {i for issue in issues for i in issue.affected_component_ids}
        assert {prop_break.id, pipe_tee.id} <= affected


class TestTheSplit:
    """Each defect lands in exactly one of the two rules."""

    def test_order_alone_is_not_mandatory(self, basic_segment):
        basic_segment.items.reverse()
        basic_segment.connections.reverse()

        assert SegmentConnectivity().validate(basic_segment) == []
        assert [
            issue.applied_rule_id for issue in SegmentLinearOrder().validate(basic_segment)
        ] == ["pydexpi_segment_linear_order"]

    def test_a_wrong_end_is_not_this_rules(self):
        valve1, valve2, other = _valve(), _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2],
            connections=[_pipe(valve1, valve2)],
            sourceItem=valve1,
            targetItem=other,
        )

        assert SegmentLinearOrder().validate(segment) == []
        assert SegmentConnectivity().validate(segment)


@pytest.mark.parametrize(
    "shape",
    ["linear", "branch", "join", "loop", "loop beside", "listed twice"],
)
def test_it_calls_a_segment_one_run_exactly_when_segment_chain_can_walk_it(shape):
    """The rule reports exactly the segments segment_chain cannot walk."""
    a, b, c, d = _valve(), _valve(), _valve(), _valve()
    items, connections = {
        "linear": ([a, b, c], [_pipe(a, b), _pipe(b, c)]),
        "branch": ([a, b, c], [_pipe(a, b), _pipe(a, c)]),
        "join": ([a, b, c], [_pipe(a, c), _pipe(b, c)]),
        "loop": ([a, b], [_pipe(a, b), _pipe(b, a)]),
        "loop beside": ([a, b, c, d], [_pipe(a, b), _pipe(c, d), _pipe(d, c)]),
        "listed twice": ([a, b, b], [_pipe(a, b)]),
    }[shape]
    # model_construct: a list holding one item twice is what the shape is about.
    segment = piping.PipingNetworkSegment.model_construct(
        items=items, connections=connections, id="segment"
    )
    try:
        segment_chain(segment)
        walkable = True
    except DexpiCorruptPipingSegmentException:
        walkable = False

    order_free = [
        issue
        for issue in SegmentLinearOrder().validate(segment)
        if "unsorted" not in issue.short_description
    ]

    assert walkable == (not order_free)


class TestTheReferenceDrawing:
    def test_every_segment_passes_both_rules(self, loaded_example_dexpi):
        segments = [
            segment
            for system in loaded_example_dexpi.conceptualModel.pipingNetworkSystems
            for segment in system.segments
        ]

        assert len(segments) == 23
        for rule in (SegmentConnectivity(), SegmentLinearOrder()):
            assert [issue for s in segments for issue in rule.validate(s)] == []

    def test_reversed_lists_are_only_a_recommendation(self, loaded_example_dexpi):
        """The drawing with every list reversed is still DEXPI: nothing MANDATORY. The
        segments whose order that changes -- a list of two or more -- are reported, at
        RECOMMENDED level, and no others."""
        segments = [
            segment
            for system in loaded_example_dexpi.conceptualModel.pipingNetworkSystems
            for segment in system.segments
        ]
        for segment in segments:
            segment.items.reverse()
            segment.connections.reverse()
        reordered = {s.id for s in segments if len(s.items) > 1 or len(s.connections) > 1}

        flagged = {
            s.id
            for s in segments
            for issue in SegmentLinearOrder().validate(s)
            if "unsorted" in issue.short_description
        }

        assert [i for s in segments for i in SegmentConnectivity().validate(s)] == []
        assert flagged == reordered
        assert len(flagged) == 8
