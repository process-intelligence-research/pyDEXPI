"""Tests for SegmentReferenceNodesAndItemsMatch rule."""

import pytest

from pydexpi.pydexpi_classes.plant import piping
from pydexpi.validation.engine import LevelOfRecommendation
from pydexpi.validation.rules import SegmentReferenceNodesAndItemsMatch


class TestSegmentReferenceNodesAndItemsMatch:
    """Tests for SegmentReferenceNodesAndItemsMatch rule."""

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
    def test_valid_segments(self, segment_fixture, request):
        """All valid segment fixtures pass validation."""
        segment = request.getfixturevalue(segment_fixture)
        rule = SegmentReferenceNodesAndItemsMatch()
        issues = rule.validate(segment)

        assert len(issues) == 0

    def test_segment_with_source_node_not_in_source_item(self):
        """Segment with sourceNode not in sourceItem fails validation."""
        node_not_in_item = piping.PipingNode()
        valve = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])

        segment = piping.PipingNetworkSegment(
            items=[valve],
            connections=[],
            sourceItem=valve,
            sourceNode=node_not_in_item,
            targetItem=valve,
        )

        rule = SegmentReferenceNodesAndItemsMatch()
        issues = rule.validate(segment)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.MANDATORY
        assert "sourceNode" in issues[0].long_description
