"""Tests for SystemNotEmpty rule."""

from pydexpi.pydexpi_classes.pydexpi_classes import PipingNetworkSystem
from pydexpi.validation.engine import LevelOfRecommendation
from pydexpi.validation.rules.piping_system_not_empty import PipingSystemNotEmpty


class TestSystemNotEmpty:
    """Tests for SystemNotEmpty rule."""

    def test_empty_system_fails_validation(self):
        """System with no segments fails validation."""
        system = PipingNetworkSystem(segments=[])
        rule = PipingSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert "no segments" in issues[0].short_description
        assert system.id in issues[0].affected_component_ids

    def test_system_with_segments_passes_validation(self, single_item_segment):
        """System with segments passes validation."""
        system = PipingNetworkSystem(segments=[single_item_segment])
        rule = PipingSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 0

    def test_system_with_multiple_segments_passes_validation(
        self, single_item_segment, basic_segment
    ):
        """System with multiple segments passes validation."""
        system = PipingNetworkSystem(segments=[single_item_segment, basic_segment])
        rule = PipingSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 0

    def test_rule_metadata(self):
        """Rule has correct metadata."""
        rule = PipingSystemNotEmpty()

        assert rule.id == "pydexpi_piping_system_not_empty"
        assert rule.name == "System not empty"
        assert rule.level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert rule.applies_to == PipingNetworkSystem
        assert rule.source is None
