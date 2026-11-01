"""The scoped and whole-model paths must agree about the object-scoped rules.

`ValidationEngine.validate` and `ValidationEngine.validate_objects` dispatch through
one shared helper precisely so they cannot disagree, and these are the tests that
hold that true as either side changes.
"""

from dataclasses import fields

import pytest

from pydexpi.pydexpi_classes.plant import piping
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.validation.default_validator import INBUILT_RULES
from pydexpi.validation.engine import RuleScope, ValidationEngine, rule_scope

MODEL_SCOPED_IDS = {rule.id for rule in INBUILT_RULES if rule_scope(rule) is RuleScope.MODEL}


def _key(issue):
    """Issues are unhashable dataclasses; compare them by their whole content.

    Every field, derived from the dataclass rather than listed, so a new one is
    compared the day it is added. Leaving `long_description` or
    `level_of_recommendation` out would let the scoped path change an issue's
    detail or its severity while this test still passed.
    """
    return tuple(
        tuple(value) if isinstance(value, list) else value
        for value in (getattr(issue, field.name) for field in fields(issue))
    )


@pytest.fixture()
def model_with_defects(loaded_example_dexpi):
    """The reference P&ID with two deliberate, object-local defects.

    Both are the kind an edit produces: a segment whose connections no longer form
    a line, and a system with nothing in it.
    """
    conceptual = loaded_example_dexpi.conceptualModel
    conceptual.pipingNetworkSystems[0].segments[0].connections.append(piping.Pipe())
    conceptual.pipingNetworkSystems.append(piping.PipingNetworkSystem())
    return loaded_example_dexpi


class TestAgreement:
    def test_scoped_over_every_object_equals_whole_model_minus_model_scoped_rules(
        self, model_with_defects
    ):
        """Formulated over the *full* object set deliberately.

        Restricting the whole-model result by `affected_component_ids` instead also
        passes today, but only because every object-scoped rule happens to name the
        object it was given -- an undocumented coupling that would make this test
        fail for the wrong reason the day a rule reports something else.
        """
        engine = ValidationEngine(INBUILT_RULES)
        everything = get_all_instances_in_model(model_with_defects)

        whole = [
            issue
            for issue in engine.validate(model_with_defects)
            if issue.applied_rule_id not in MODEL_SCOPED_IDS
        ]
        scoped = engine.validate_objects(everything)

        assert sorted(map(_key, whole)) == sorted(map(_key, scoped.issues))
        assert whole, "the fixture must actually produce object-scoped issues"

    def test_a_narrow_scope_finds_the_defects_on_the_objects_it_was_given(self, model_with_defects):
        """What a caller that changed two objects asks: those two, not the whole document."""
        engine = ValidationEngine(INBUILT_RULES)
        conceptual = model_with_defects.conceptualModel
        segment = conceptual.pipingNetworkSystems[0].segments[0]
        empty_system = conceptual.pipingNetworkSystems[-1]

        scoped = engine.validate_objects([segment, empty_system])

        # A stray pipe in a segment breaks the run (RECOMMENDED) but not the
        # segment's ends, which are still where it says they are.
        assert {issue.applied_rule_id for issue in scoped.issues} == {
            "pydexpi_segment_linear_order",
            "pydexpi_piping_system_not_empty",
        }
        assert set(scoped.validated_object_ids) == {segment.id, empty_system.id}

    def test_repeated_scoped_runs_are_stable(self, model_with_defects):
        """Rules may keep per-validation state on themselves and the built-in ones are
        process-wide singletons, so a leak between runs would surface here.
        """
        engine = ValidationEngine(INBUILT_RULES)
        segment = model_with_defects.conceptualModel.pipingNetworkSystems[0].segments[0]

        first = engine.validate_objects([segment])
        second = engine.validate_objects([segment])

        assert sorted(map(_key, first.issues)) == sorted(map(_key, second.issues))
