"""Tests for OperatedValveReferenceNotEmpty rule."""

from pydexpi.pydexpi_classes.pydexpi_classes import (
    OperatedValve,
    OperatedValveReference,
)
from pydexpi.validation.engine import LevelOfRecommendation
from pydexpi.validation.rules.operated_valve_reference_not_empty import (
    OperatedValveReferenceNotEmpty,
)


class TestOperatedValveReferenceNotEmpty:
    """Tests for OperatedValveReferenceNotEmpty rule."""

    def test_empty_valve_reference_fails_validation(self):
        """OperatedValveReference with no valve fails validation."""
        valve_ref = OperatedValveReference(valve=None)
        rule = OperatedValveReferenceNotEmpty()
        issues = rule.validate(valve_ref)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert "no valve reference" in issues[0].short_description
        assert valve_ref.id in issues[0].affected_component_ids

    def test_valve_reference_with_valve_passes_validation(self):
        """OperatedValveReference with a valve passes validation."""
        valve = OperatedValve()
        valve_ref = OperatedValveReference(valve=valve)
        rule = OperatedValveReferenceNotEmpty()
        issues = rule.validate(valve_ref)

        assert len(issues) == 0

    def test_rule_metadata(self):
        """Rule has correct metadata."""
        rule = OperatedValveReferenceNotEmpty()

        assert rule.id == "pydexpi_operated_valve_reference_not_empty"
        assert rule.name == "OperatedValveReference not empty"
        assert rule.level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert rule.applies_to == OperatedValveReference
        assert rule.source is None
