"""Tests for ActuatingElectricalSystemNotEmpty rule."""

from pydexpi.pydexpi_classes.pydexpi_classes import (
    ActuatingElectricalSystem,
    ElectronicFrequencyConverter,
)
from pydexpi.validation.engine import LevelOfRecommendation
from pydexpi.validation.rules.actuating_electrical_system_not_empty import (
    ActuatingElectricalSystemNotEmpty,
)


class TestActuatingElectricalSystemNotEmpty:
    """Tests for ActuatingElectricalSystemNotEmpty rule."""

    def test_empty_actuating_electrical_system_fails_validation(self):
        """ActuatingElectricalSystem with no electronicFrequencyConverter fails validation."""
        system = ActuatingElectricalSystem(electronicFrequencyConverter=None)
        rule = ActuatingElectricalSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert "no electronicFrequencyConverter" in issues[0].short_description
        assert system.id in issues[0].affected_component_ids

    def test_actuating_electrical_system_with_converter_passes(self):
        """ActuatingElectricalSystem with electronicFrequencyConverter passes validation."""
        converter = ElectronicFrequencyConverter()
        system = ActuatingElectricalSystem(electronicFrequencyConverter=converter)
        rule = ActuatingElectricalSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 0

    def test_rule_metadata(self):
        """Rule has correct metadata."""
        rule = ActuatingElectricalSystemNotEmpty()

        assert rule.id == "pydexpi_actuating_electrical_system_not_empty"
        assert rule.name == "ActuatingElectricalSystem not empty"
        assert rule.level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert rule.applies_to == ActuatingElectricalSystem
        assert rule.source is None
