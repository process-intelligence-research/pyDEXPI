"""Tests for InstrumentationLoopFunctionNotEmpty rule."""

from pydexpi.pydexpi_classes.pydexpi_classes import (
    InstrumentationLoopFunction,
    ProcessInstrumentationFunction,
)
from pydexpi.validation.engine import LevelOfRecommendation
from pydexpi.validation.rules.instrumentation_loop_function_not_empty import (
    InstrumentationLoopFunctionNotEmpty,
)


class TestInstrumentationLoopFunctionNotEmpty:
    """Tests for InstrumentationLoopFunctionNotEmpty rule."""

    def test_empty_loop_function_fails_validation(self):
        """InstrumentationLoopFunction with no ProcessInstrumentationFunctions fails validation."""
        loop_function = InstrumentationLoopFunction(processInstrumentationFunctions=[])
        rule = InstrumentationLoopFunctionNotEmpty()
        issues = rule.validate(loop_function)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert "no ProcessInstrumentationFunctions" in issues[0].short_description
        assert loop_function.id in issues[0].affected_component_ids

    def test_loop_function_with_one_function_passes_validation(self):
        """InstrumentationLoopFunction with one ProcessInstrumentationFunction passes validation."""
        pif = ProcessInstrumentationFunction()
        loop_function = InstrumentationLoopFunction(processInstrumentationFunctions=[pif])
        rule = InstrumentationLoopFunctionNotEmpty()
        issues = rule.validate(loop_function)

        assert len(issues) == 0

    def test_loop_function_with_multiple_functions_passes_validation(self):
        """InstrumentationLoopFunction with multiple ProcessInstrumentationFunctions passes validation."""
        pif1 = ProcessInstrumentationFunction()
        pif2 = ProcessInstrumentationFunction()
        loop_function = InstrumentationLoopFunction(processInstrumentationFunctions=[pif1, pif2])
        rule = InstrumentationLoopFunctionNotEmpty()
        issues = rule.validate(loop_function)

        assert len(issues) == 0

    def test_rule_metadata(self):
        """Rule has correct metadata."""
        rule = InstrumentationLoopFunctionNotEmpty()

        assert rule.id == "pydexpi_instrumentation_loop_function_not_empty"
        assert rule.name == "InstrumentationLoopFunction not empty"
        assert rule.level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert rule.applies_to == InstrumentationLoopFunction
        assert rule.source is None
