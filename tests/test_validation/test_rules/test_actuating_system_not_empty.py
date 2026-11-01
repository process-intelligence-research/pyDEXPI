"""Tests for ActuatingSystemNotEmpty rule."""

from pydexpi.pydexpi_classes.pydexpi_classes import (
    ActuatingSystem,
    ControlledActuator,
    OperatedValveReference,
    Positioner,
)
from pydexpi.validation.engine import LevelOfRecommendation
from pydexpi.validation.rules.actuating_system_not_empty import ActuatingSystemNotEmpty


class TestActuatingSystemNotEmpty:
    """Tests for ActuatingSystemNotEmpty rule."""

    def test_empty_actuating_system_fails_validation(self):
        """ActuatingSystem with no components fails validation."""
        system = ActuatingSystem(
            controlledActuator=None, operatedValveReference=None, positioner=None
        )
        rule = ActuatingSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert "no components" in issues[0].short_description
        assert system.id in issues[0].affected_component_ids

    def test_actuating_system_with_controlled_actuator_passes(self):
        """ActuatingSystem with controlledActuator passes validation."""
        actuator = ControlledActuator()
        system = ActuatingSystem(controlledActuator=actuator)
        rule = ActuatingSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 0

    def test_actuating_system_with_operated_valve_reference_passes(self):
        """ActuatingSystem with operatedValveReference passes validation."""
        valve_ref = OperatedValveReference()
        system = ActuatingSystem(operatedValveReference=valve_ref)
        rule = ActuatingSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 0

    def test_actuating_system_with_positioner_passes(self):
        """ActuatingSystem with positioner passes validation."""
        positioner = Positioner()
        system = ActuatingSystem(positioner=positioner)
        rule = ActuatingSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 0

    def test_actuating_system_with_multiple_components_passes(self):
        """ActuatingSystem with multiple components passes validation."""
        actuator = ControlledActuator()
        positioner = Positioner()
        system = ActuatingSystem(controlledActuator=actuator, positioner=positioner)
        rule = ActuatingSystemNotEmpty()
        issues = rule.validate(system)

        assert len(issues) == 0

    def test_rule_metadata(self):
        """Rule has correct metadata."""
        rule = ActuatingSystemNotEmpty()

        assert rule.id == "pydexpi_actuating_system_not_empty"
        assert rule.name == "ActuatingSystem not empty"
        assert rule.level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert rule.applies_to == ActuatingSystem
        assert rule.source is None


class TestMessagesUseDisplayNames:
    """The human message names the object by its display name; the id stays structured."""

    def test_tagged_system_is_named_by_its_number(self):
        system = ActuatingSystem(actuatingSystemNumber="PV4712.02")
        (issue,) = ActuatingSystemNotEmpty().validate(system)

        assert issue.short_description == "Actuating System (PV4712.02) has no components"
        assert issue.long_description.startswith("Actuating System (PV4712.02) does not contain")
        assert issue.affected_component_ids == [system.id]

    def test_generated_id_stays_out_of_the_message(self):
        system = ActuatingSystem()
        (issue,) = ActuatingSystemNotEmpty().validate(system)

        assert system.id not in issue.short_description
        assert system.id not in issue.long_description
        assert issue.short_description == "Actuating System has no components"
        assert issue.affected_component_ids == [system.id]
