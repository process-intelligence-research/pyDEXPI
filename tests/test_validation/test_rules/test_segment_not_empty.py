"""Tests for SegmentNotEmpty rule."""

from pydexpi.pydexpi_classes.plant.piping import PipingNetworkSegment
from pydexpi.validation.engine import LevelOfRecommendation
from pydexpi.validation.rules.segment_not_empty import SegmentNotEmpty


class TestSegmentNotEmpty:
    """Tests for SegmentNotEmpty rule."""

    def test_empty_segment_fails_validation(self):
        """Segment with no items or connections fails validation."""
        segment = PipingNetworkSegment(items=[], connections=[])
        rule = SegmentNotEmpty()
        issues = rule.validate(segment)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert "no items or connections" in issues[0].short_description
        assert segment.id in issues[0].affected_component_ids

    def test_segment_with_items_passes_validation(self, single_item_segment):
        """Segment with items passes validation."""
        rule = SegmentNotEmpty()
        issues = rule.validate(single_item_segment)

        assert len(issues) == 0

    def test_segment_with_connections_passes_validation(self, single_connection_segment):
        """Segment with connections passes validation."""
        rule = SegmentNotEmpty()
        issues = rule.validate(single_connection_segment)

        assert len(issues) == 0

    def test_segment_with_items_and_connections_passes_validation(self, basic_segment):
        """Segment with both items and connections passes validation."""
        rule = SegmentNotEmpty()
        issues = rule.validate(basic_segment)

        assert len(issues) == 0

    def test_rule_metadata(self):
        """Rule has correct metadata."""
        rule = SegmentNotEmpty()

        assert rule.id == "pydexpi_segment_not_empty"
        assert rule.name == "Segment not empty"
        assert rule.level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert rule.applies_to == PipingNetworkSegment
        assert rule.source is None
