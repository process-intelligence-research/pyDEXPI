"""Tests for MeasuringSystemNotEmpty rule."""

from pydexpi.pydexpi_classes.pydexpi_classes import (
    MeasuringElement,
    MeasuringSystem,
    SensorwellReference,
    Transmitter,
)
from pydexpi.validation.engine import LevelOfRecommendation
from pydexpi.validation.rules.measuring_system_not_empty import MeasuringSystemNotEmpty


class TestMeasuringSystemNotEmpty:
    """Tests for MeasuringSystemNotEmpty rule."""

    def test_empty_measuring_system_fails_validation(self):
        """MeasuringSystem with no components fails validation."""
        system = MeasuringSystem(measuringElement=None, sensorwellReference=None, transmitter=None)
        rule = MeasuringSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert "no components" in issues[0].short_description
        assert system.id in issues[0].affected_component_ids

    def test_measuring_system_with_measuring_element_passes(self):
        """MeasuringSystem with measuringElement passes validation."""
        element = MeasuringElement()
        system = MeasuringSystem(measuringElement=element)
        rule = MeasuringSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 0

    def test_measuring_system_with_sensorwell_reference_passes(self):
        """MeasuringSystem with sensorwellReference passes validation."""
        sensorwell = SensorwellReference()
        system = MeasuringSystem(sensorwellReference=sensorwell)
        rule = MeasuringSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 0

    def test_measuring_system_with_transmitter_passes(self):
        """MeasuringSystem with transmitter passes validation."""
        transmitter = Transmitter()
        system = MeasuringSystem(transmitter=transmitter)
        rule = MeasuringSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 0

    def test_measuring_system_with_multiple_components_passes(self):
        """MeasuringSystem with multiple components passes validation."""
        element = MeasuringElement()
        transmitter = Transmitter()
        system = MeasuringSystem(measuringElement=element, transmitter=transmitter)
        rule = MeasuringSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 0

    def test_rule_metadata(self):
        """Rule has correct metadata."""
        rule = MeasuringSystemNotEmpty()

        assert rule.id == "pydexpi_measuring_system_not_empty"
        assert rule.name == "MeasuringSystem not empty"
        assert rule.level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert rule.applies_to == MeasuringSystem
        assert rule.source is None
