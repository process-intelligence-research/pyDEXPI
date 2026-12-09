"""Tests for SegmentConnectivity: a segment starts and ends where it says it does (MANDATORY).

The rule checks only what DEXPI defines -- ``SourceItem`` / ``SourceNode`` and
``TargetItem`` / ``TargetNode`` are where the segment starts and ends -- and reads where that
is from the segment's connections without needing one linear run in flow order. Linearity, list
order and tees mid-run are ``SegmentLinearOrder``'s (RECOMMENDED); its tests are next door.
"""

import pytest

from pydexpi.pydexpi_classes.plant import piping
from pydexpi.validation.engine import LevelOfRecommendation, RuleScope
from pydexpi.validation.rules import SegmentConnectivity


def _valve():
    return piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])


def _tee():
    return piping.PipeTee(nodes=[piping.PipingNode(), piping.PipingNode(), piping.PipingNode()])


def _pipe(source=None, source_node=None, target=None, target_node=None):
    return piping.Pipe(
        sourceItem=source, sourceNode=source_node, targetItem=target, targetNode=target_node
    )


def _fork(*, target_index: int):
    """A nozzle feeds a tee inside the segment, and the tee feeds two outside valves.

    DEXPI-valid since 2.0.1, which lets an item start any number of connections, but not one
    linear run: the segment has one start and two ends. `target_index` picks the end the
    segment declares as its target.
    """
    nozzle, tee, left, right = _valve(), _tee(), _valve(), _valve()
    inlet = _pipe(nozzle, nozzle.nodes[1], tee, tee.nodes[0])
    to_left = _pipe(tee, tee.nodes[1], left, left.nodes[0])
    to_right = _pipe(tee, tee.nodes[2], right, right.nodes[0])
    end = (to_left, to_right)[target_index]
    return piping.PipingNetworkSegment(
        items=[tee],
        connections=[inlet, to_left, to_right],
        sourceItem=nozzle,
        sourceNode=nozzle.nodes[1],
        targetItem=end.targetItem,
        targetNode=end.targetNode,
    )


class TestMetadata:
    def test_it_is_mandatory_and_object_scoped(self):
        rule = SegmentConnectivity()

        assert rule.level_of_recommendation == LevelOfRecommendation.MANDATORY
        assert rule.scope is RuleScope.OBJECT

    def test_its_source_cites_what_dexpi_defines(self):
        """MANDATORY means DEXPI compliance, so the source names the specification text."""
        source = SegmentConnectivity.source

        assert "DEXPI 2.0.1" in source
        assert "SourceItem" in source and "TargetItem" in source
        assert "convention" not in source.lower()


class TestValidSegments:
    @pytest.mark.parametrize(
        "segment_fixture",
        [
            "empty_segment",
            "single_item_segment",
            "single_connection_segment",
            "single_connection_no_source_or_target_segment",
            "basic_segment",
        ],
    )
    def test_the_fixtures_pass(self, segment_fixture, request):
        segment = request.getfixturevalue(segment_fixture)

        assert SegmentConnectivity().validate(segment) == []

    def test_one_rule_instance_validates_segments_independently(self):
        """The rule keeps nothing between calls: a clean segment after a broken one is clean."""
        valve1, valve2, wrong = _valve(), _valve(), _valve()
        broken = piping.PipingNetworkSegment(
            items=[valve1, valve2],
            connections=[_pipe(valve1, valve1.nodes[1], valve2, valve2.nodes[0])],
            sourceItem=wrong,
            targetItem=valve2,
        )
        clean = piping.PipingNetworkSegment(items=[valve1], sourceItem=valve1, targetItem=valve1)
        rule = SegmentConnectivity()

        assert rule.validate(broken)
        assert rule.validate(clean) == []


class TestOneStartAndOneEnd:
    """The checks, and the messages, the rule had before it was narrowed."""

    def test_a_mismatched_source_item(self):
        external_valve, wrong_valve, valve1, valve2 = _valve(), _valve(), _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2],
            connections=[_pipe(external_valve, None, valve1), _pipe(valve1, None, valve2)],
            sourceItem=wrong_valve,
            targetItem=valve2,
        )

        issues = SegmentConnectivity().validate(segment)

        assert [issue.short_description for issue in issues] == [
            "Piping Network Segment sourceItem mismatch"
        ]
        assert "does not match sourceItem of start connection" in issues[0].long_description

    def test_a_mismatched_source_node(self):
        external_valve, valve1, valve2 = _valve(), _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2],
            connections=[
                _pipe(external_valve, external_valve.nodes[1], valve1),
                _pipe(valve1, None, valve2),
            ],
            sourceItem=external_valve,
            sourceNode=piping.PipingNode(),
            targetItem=valve2,
        )

        issues = SegmentConnectivity().validate(segment)

        assert len(issues) == 1
        assert "does not match sourceNode" in issues[0].long_description

    def test_a_mismatched_target_item(self):
        valve1, valve2, external_valve, wrong_valve = _valve(), _valve(), _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2],
            connections=[_pipe(valve1, None, valve2), _pipe(valve2, None, external_valve)],
            sourceItem=valve1,
            targetItem=wrong_valve,
        )

        issues = SegmentConnectivity().validate(segment)

        assert len(issues) == 1
        assert "targetItem" in issues[0].long_description
        assert "does not match" in issues[0].long_description

    def test_a_mismatched_target_node(self):
        valve1, valve2, external_valve = _valve(), _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2],
            connections=[
                _pipe(valve1, None, valve2),
                _pipe(valve2, None, external_valve, external_valve.nodes[0]),
            ],
            sourceItem=valve1,
            targetItem=external_valve,
            targetNode=piping.PipingNode(),
        )

        issues = SegmentConnectivity().validate(segment)

        assert len(issues) == 1
        assert "does not match targetNode" in issues[0].long_description

    def test_a_segment_starting_at_its_own_item_must_name_it(self):
        valve1, valve2, other = _valve(), _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2],
            connections=[_pipe(valve1, None, valve2)],
            sourceItem=other,
            targetItem=valve2,
        )

        issues = SegmentConnectivity().validate(segment)

        assert len(issues) == 1
        assert "does not match start item" in issues[0].long_description

    def test_an_issue_is_mandatory_and_names_the_segment(self):
        valve1, valve2, other = _valve(), _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2],
            connections=[_pipe(valve1, None, valve2)],
            sourceItem=valve1,
            targetItem=other,
        )

        (issue,) = SegmentConnectivity().validate(segment)

        assert issue.level_of_recommendation == LevelOfRecommendation.MANDATORY
        assert issue.applied_rule_id == "pydexpi_segment_connectivity"
        assert issue.affected_component_ids == [segment.id]


class TestNoLinearRunNeeded:
    """What narrowing changed: the ends are read without the convention, and DEXPI-valid segments
    that do not follow it are not MANDATORY issues."""

    def test_list_order_does_not_matter(self, basic_segment):
        basic_segment.items.reverse()
        basic_segment.connections.reverse()

        assert SegmentConnectivity().validate(basic_segment) == []

    def test_a_fork_declaring_one_of_its_ends_passes(self):
        """The old rule stopped at "multiple outgoing connections" and never looked at the
        ends; this segment's are right, so there is nothing MANDATORY to report."""
        assert SegmentConnectivity().validate(_fork(target_index=0)) == []
        assert SegmentConnectivity().validate(_fork(target_index=1)) == []

    def test_a_fork_declaring_no_end_of_it_is_reported(self):
        segment = _fork(target_index=0)
        segment.targetItem, segment.targetNode = segment.items[0], segment.items[0].nodes[1]

        (issue,) = SegmentConnectivity().validate(segment)

        assert issue.short_description == "Piping Network Segment targetItem is none of its ends"
        assert "none of the 2 places its items and connections end" in issue.long_description
        assert issue.level_of_recommendation == LevelOfRecommendation.MANDATORY

    def test_a_fork_needs_the_node_as_well_as_the_item(self):
        segment = _fork(target_index=0)
        segment.targetNode = segment.targetItem.nodes[1]

        (issue,) = SegmentConnectivity().validate(segment)

        # The item is one of the ends, so the summary names the node, which is what fails.
        assert issue.short_description == "Piping Network Segment targetNode is none of its ends"

    def test_a_join_is_held_to_its_starts(self):
        """Two outside valves feed a tee inside the segment: two starts, one end."""
        left, right, tee, sink = _valve(), _valve(), _tee(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[tee],
            connections=[
                _pipe(left, left.nodes[1], tee, tee.nodes[0]),
                _pipe(right, right.nodes[1], tee, tee.nodes[2]),
                _pipe(tee, tee.nodes[1], sink, sink.nodes[0]),
            ],
            sourceItem=right,
            sourceNode=right.nodes[1],
            targetItem=sink,
            targetNode=sink.nodes[0],
        )
        rule = SegmentConnectivity()

        assert rule.validate(segment) == []
        segment.sourceItem, segment.sourceNode = sink, sink.nodes[0]
        assert [issue.short_description for issue in rule.validate(segment)] == [
            "Piping Network Segment sourceItem is none of its starts"
        ]

    def test_a_tee_in_the_middle_is_not_a_mandatory_issue(self):
        valve1, tee, valve2 = _valve(), _tee(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, tee, valve2],
            connections=[_pipe(valve1, None, tee), _pipe(tee, None, valve2)],
            sourceItem=valve1,
            targetItem=valve2,
        )

        assert SegmentConnectivity().validate(segment) == []

    def test_a_closed_loop_may_not_declare_a_start(self):
        """Every item is entered by one of the segment's own pipes, so it starts nowhere."""
        valve1, valve2 = _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2],
            connections=[_pipe(valve1, None, valve2), _pipe(valve2, None, valve1)],
        )
        rule = SegmentConnectivity()

        assert rule.validate(segment) == []
        segment.sourceItem = valve1
        (issue,) = rule.validate(segment)
        assert issue.short_description == "Piping Network Segment sourceItem names no start"

    def test_an_empty_segment_declaring_an_end_is_reported(self, empty_segment):
        empty_segment.targetItem = _valve()

        (issue,) = SegmentConnectivity().validate(empty_segment)

        assert "names no end" in issue.short_description


def _run_with(*extra_items, extra_connections=()):
    """Two outside valves joined through a valve inside the segment, plus `extra_*`."""
    upstream, valve, downstream = _valve(), _valve(), _valve()
    return piping.PipingNetworkSegment(
        items=[valve, *extra_items],
        connections=[
            _pipe(upstream, upstream.nodes[1], valve, valve.nodes[0]),
            _pipe(valve, valve.nodes[1], downstream, downstream.nodes[0]),
            *extra_connections,
        ],
        sourceItem=upstream,
        sourceNode=upstream.nodes[1],
        targetItem=downstream,
        targetNode=downstream.nodes[0],
    )


class TestStrayElements:
    """An element touching nothing else in the segment is not where it starts or ends."""

    def test_a_stray_pipe_does_not_pass_as_an_omitted_end(self):
        """The stray pipe names no item, so it used to agree with a declared end of None."""
        segment = _run_with(extra_connections=[piping.Pipe()])
        segment.sourceItem = segment.sourceNode = None
        segment.targetItem = segment.targetNode = None

        assert sorted(
            issue.short_description for issue in SegmentConnectivity().validate(segment)
        ) == [
            "Piping Network Segment sourceItem mismatch",
            "Piping Network Segment sourceNode mismatch",
            "Piping Network Segment targetItem mismatch",
            "Piping Network Segment targetNode mismatch",
        ]

    @pytest.mark.parametrize("end", ["source", "target"])
    def test_an_orphan_item_does_not_pass_as_the_declared_end(self, end):
        orphan = _valve()
        segment = _run_with(orphan)
        setattr(segment, f"{end}Item", orphan)

        assert [issue.short_description for issue in SegmentConnectivity().validate(segment)] == [
            f"Piping Network Segment {end}Item mismatch"
        ]

    def test_a_stray_pipe_beside_a_run_that_is_right_is_no_mandatory_issue(self):
        assert SegmentConnectivity().validate(_run_with(extra_connections=[piping.Pipe()])) == []

    def test_a_segment_of_strays_alone_keeps_them(self):
        """Two items and no connection: neither is more of an end than the other."""
        valve1, valve2 = _valve(), _valve()
        segment = piping.PipingNetworkSegment(
            items=[valve1, valve2], sourceItem=valve2, targetItem=valve1
        )

        assert SegmentConnectivity().validate(segment) == []


class TestAnOmittedEnd:
    """pyDEXPI reads an omitted (0..1) end as an open end, not as unstated."""

    def test_it_agrees_with_an_end_pipe_that_names_nothing(self):
        segment = _run_with()
        start, end = segment.connections
        start.sourceItem = start.sourceNode = segment.sourceItem = segment.sourceNode = None
        end.targetItem = end.targetNode = segment.targetItem = segment.targetNode = None

        assert SegmentConnectivity().validate(segment) == []

    def test_it_is_a_mismatch_against_an_end_pipe_that_names_an_item(self):
        segment = _run_with()
        segment.sourceItem = segment.sourceNode = None

        assert [issue.short_description for issue in SegmentConnectivity().validate(segment)] == [
            "Piping Network Segment sourceItem mismatch",
            "Piping Network Segment sourceNode mismatch",
        ]


def test_two_nozzles_tagged_alike_are_told_apart():
    """The 2.0.1 reference P&ID's segment S1 changed to end on another vessel's nozzle N1: the
    message names two nozzles tagged N1, and says which is which (#66)."""
    from pydexpi import load_xml_file
    from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
    from tests.conftest import REFERENCE_PIDS

    model = load_xml_file(REFERENCE_PIDS["2.0.1"])
    objects = {obj.id: obj for obj in get_all_instances_in_model(model)}
    segment = objects["PipingNetworkSegment1"]
    segment.targetItem = objects["Nozzle3"]

    issues = SegmentConnectivity().validate(segment)

    message = (
        "Segment targetItem Process Nozzle (N1) Nozzle3 does not match targetItem of end "
        "connection Process Nozzle (N1) Nozzle1."
    )
    assert [issue.long_description for issue in issues] == [message]


def test_the_places_of_a_fork_reading_alike_are_told_apart():
    """A fork whose declared end is none of its two ends, two valves tagged alike (#66)."""
    segment = _fork(target_index=0)
    ends = [
        connection.targetItem
        for connection in segment.connections
        if connection.targetItem is not None and connection.targetItem not in segment.items
    ]
    for valve in ends:
        valve.pipingComponentName = "V1"
    segment.targetItem, segment.targetNode = segment.items[0], segment.items[0].nodes[1]

    (issue,) = SegmentConnectivity().validate(segment)

    assert len(ends) == 2
    for valve in ends:
        assert f"at Ball Valve (V1) {valve.id} node" in issue.long_description


def test_a_start_item_reading_like_the_declared_one_is_told_apart():
    """A segment starting at its own item, declaring another valve tagged alike (#66)."""
    valve1, valve2, other = _valve(), _valve(), _valve()
    valve1.pipingComponentName = other.pipingComponentName = "V1"
    segment = piping.PipingNetworkSegment(
        items=[valve1, valve2],
        connections=[_pipe(valve1, None, valve2)],
        sourceItem=other,
        targetItem=valve2,
    )

    (issue,) = SegmentConnectivity().validate(segment)

    assert issue.long_description == (
        f"Segment sourceItem Ball Valve (V1) {other.id} does not match start item "
        f"Ball Valve (V1) {valve1.id}."
    )
