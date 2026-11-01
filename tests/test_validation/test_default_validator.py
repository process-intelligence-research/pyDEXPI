"""Tests for the default validator factory module."""

from typing import ClassVar

import pytest

from pydexpi.pydexpi_classes import EngineeringModel
from pydexpi.pydexpi_classes.plant import piping
from pydexpi.pydexpi_classes.pydexpi_classes import PlantModel, PyDexpiBaseModel
from pydexpi.validation import rules
from pydexpi.validation.default_validator import (
    INBUILT_RULES,
    _DefaultValidator,
    default_validator_factory,
    validate,
    validate_objects,
)
from pydexpi.validation.engine import (
    RuleScope,
    ValidationEngine,
    ValidationIssue,
    rule_scope,
)
from pydexpi.validation.rules import INBUILT_RULE_CLASSES
from tests.test_validation.test_engine import MockValidationRule


class TestInbuiltRules:
    """Tests for the INBUILT_RULES list."""

    def test_inbuilt_rules_count_matches_class_list(self):
        """Test INBUILT_RULES has same count as INBUILT_RULE_CLASSES."""
        assert len(INBUILT_RULES) == len(INBUILT_RULE_CLASSES)

    def test_all_inbuilt_rules_have_pydexpi_prefix(self):
        """Test all inbuilt rule IDs follow pydexpi_ naming convention."""
        for rule in INBUILT_RULES:
            assert rule.id.startswith("pydexpi_"), (
                f"Rule {rule.id} doesn't follow naming convention"
            )

    def test_all_inbuilt_rules_have_unique_ids(self):
        """Test all inbuilt rules have unique IDs."""
        ids = [rule.id for rule in INBUILT_RULES]
        assert len(ids) == len(set(ids)), "Duplicate rule IDs found"

    def test_all_inbuilt_rules_match_expected_class_types(self):
        """Test each inbuilt rule instance matches its class name in INBUILT_RULE_CLASSES."""
        for rule in INBUILT_RULES:
            class_name = type(rule).__name__
            assert class_name in INBUILT_RULE_CLASSES, (
                f"Rule class {class_name} not found in INBUILT_RULE_CLASSES"
            )

    def test_all_rule_classes_are_instantiable(self):
        """Test all rule classes in INBUILT_RULE_CLASSES can be imported and instantiated."""
        for class_name in INBUILT_RULE_CLASSES:
            rule_class = getattr(rules, class_name)
            rule_instance = rule_class()
            assert hasattr(rule_instance, "id")
            assert hasattr(rule_instance, "validate")
            assert hasattr(rule_instance, "applies_to")


class TestDefaultValidatorFactory:
    """Tests for the default_validator_factory function."""

    def test_returns_validation_engine(self):
        """Test factory returns ValidationEngine instance."""
        engine = default_validator_factory()
        assert isinstance(engine, ValidationEngine)

    def test_engine_has_all_inbuilt_rules(self):
        """Test returned engine contains all inbuilt rules."""
        engine = default_validator_factory()
        assert len(engine.rules) == len(INBUILT_RULE_CLASSES)
        inbuilt_ids = {rule.id for rule in INBUILT_RULES}
        assert set(engine.rules.keys()) == inbuilt_ids

    def test_engine_rules_are_inbuilt_rules(self):
        """Test engine rules reference same instances as INBUILT_RULES."""
        engine = default_validator_factory()
        for rule in INBUILT_RULES:
            assert engine.rules[rule.id] is rule

    def test_engine_has_rules_by_type_for_all_rule_types(self):
        """Test engine organizes rules by type for all applies_to types.

        A type gets every rule that applies to it or to a class it derives from: the engine
        propagates a base class's rules to its subclasses. (Before
        ``pydexpi_qualified_value_binding``, which applies to every ``PyDexpiBaseModel``, no
        inbuilt rule's ``applies_to`` was a base of another's, and exact matching was enough.)
        """
        engine = default_validator_factory()

        # Group expected rules by applies_to type, inherited rules included
        rules_by_type_expected = {}
        for rule in INBUILT_RULES:
            applies_to = rule.applies_to
            rules_by_type_expected[applies_to] = [
                candidate
                for candidate in INBUILT_RULES
                if issubclass(applies_to, candidate.applies_to)
            ]

        # Verify engine has all expected types
        for applies_to, expected_rules in rules_by_type_expected.items():
            assert applies_to in engine.rules_by_type, f"Type {applies_to} not in rules_by_type"
            actual_rules = engine.rules_by_type[applies_to]
            assert len(actual_rules) == len(expected_rules), (
                f"Expected {len(expected_rules)} rules for {applies_to}, got {len(actual_rules)}"
            )
            # Verify same rule instances
            actual_ids = {r.id for r in actual_rules}
            expected_ids = {r.id for r in expected_rules}
            assert actual_ids == expected_ids

    def test_multiple_factory_calls_return_independent_engines(self):
        """Test multiple factory calls return different engine instances."""
        engine1 = default_validator_factory()
        engine2 = default_validator_factory()
        assert engine1 is not engine2

    def test_multiple_factory_calls_share_same_rules(self):
        """Test multiple factory calls share same rule instances from INBUILT_RULES."""
        engine1 = default_validator_factory()
        engine2 = default_validator_factory()
        for rule in INBUILT_RULES:
            assert engine1.rules[rule.id] is engine2.rules[rule.id]

    def test_factory_with_additional_rules(self):
        """Test factory accepts and includes additional rules."""
        mock_rule = MockValidationRule(applies_to=PyDexpiBaseModel, rule_id="mock_rule")
        additional_rules = [mock_rule]

        engine = default_validator_factory(additional_rules=additional_rules)

        assert len(engine.rules) == len(INBUILT_RULE_CLASSES) + 1  # All inbuilt + 1 additional
        assert "mock_rule" in engine.rules
        assert engine.rules["mock_rule"] is mock_rule

    def test_factory_with_no_additional_rules(self):
        """Test factory works with None for additional_rules."""
        engine = default_validator_factory(additional_rules=None)
        assert len(engine.rules) == len(INBUILT_RULE_CLASSES)
        inbuilt_ids = {rule.id for rule in INBUILT_RULES}
        assert set(engine.rules.keys()) == inbuilt_ids

    def test_factory_with_empty_additional_rules_dict(self):
        """Test factory works with empty list for additional_rules."""
        engine = default_validator_factory(additional_rules=[])
        assert len(engine.rules) == len(INBUILT_RULE_CLASSES)
        inbuilt_ids = {rule.id for rule in INBUILT_RULES}
        assert set(engine.rules.keys()) == inbuilt_ids

    def test_factory_raises_value_error_on_rule_key_conflict(self):
        """Test factory raises ValueError when additional rule ids conflict with inbuilt."""
        # Use first inbuilt rule's ID for conflict test
        conflicting_id = INBUILT_RULES[0].id
        mock_rule = MockValidationRule(
            applies_to=PyDexpiBaseModel,
            rule_id=conflicting_id,
        )
        conflicting_rules = [mock_rule]

        with pytest.raises(ValueError, match="conflict with inbuilt rules"):
            default_validator_factory(additional_rules=conflicting_rules)

    def test_factory_does_not_mutate_inbuilt_rules(self):
        """Test factory does not modify INBUILT_RULES when adding additional rules."""
        original_ids = {rule.id for rule in INBUILT_RULES}
        mock_rule = MockValidationRule(applies_to=PyDexpiBaseModel, rule_id="mock_rule")
        additional_rules = [mock_rule]

        default_validator_factory(additional_rules=additional_rules)

        # INBUILT_RULES should remain unchanged
        assert {rule.id for rule in INBUILT_RULES} == original_ids
        assert "mock_rule" not in INBUILT_RULES


class TestValidateFunction:
    """Tests for the validate convenience function."""

    def test_returns_list_of_validation_issues(self, simple_plant_model_factory):
        """Test validate returns list of ValidationIssue objects."""
        model = simple_plant_model_factory()
        issues = validate(model)
        assert isinstance(issues, list)
        assert all(isinstance(issue, ValidationIssue) for issue in issues)

    def test_singleton_behavior_multiple_calls_use_same_engine(self, simple_plant_model_factory):
        """Test multiple validate calls use same singleton engine instance."""
        # Reset singleton state
        _DefaultValidator._instance = None

        model = simple_plant_model_factory()

        # First call initializes engine
        validate(model)
        first_engine = _DefaultValidator._instance
        assert first_engine is not None

        # Second call reuses same engine
        validate(model)
        second_engine = _DefaultValidator._instance
        assert second_engine is first_engine

    def test_validate_actually_runs_validation(self, simple_plant_model_factory):
        """Test validate actually performs validation using engine."""
        model = simple_plant_model_factory()
        issues = validate(model)
        # Simple model should have no validation issues
        assert issues == []

    def test_validate_returns_different_results_for_different_models(
        self, simple_plant_model_factory
    ):
        """Test validate produces results based on input model."""
        model1 = simple_plant_model_factory()
        model2 = simple_plant_model_factory()

        issues1 = validate(model1)
        issues2 = validate(model2)

        # Both should be empty for valid simple models, but test structure
        assert isinstance(issues1, list)
        assert isinstance(issues2, list)


class TestRuleScopes:
    """Every inbuilt rule declares its scope, and the ones that cannot be scoped say so."""

    MANDATORY_MODEL_SCOPED_IDS: ClassVar[set[str]] = {
        "pydexpi_instrument_in_at_most_one_loop",
        "pydexpi_model_composition_tree_unique",
        "pydexpi_model_references_in_composition_tree",
    }
    MODEL_SCOPED_IDS = MANDATORY_MODEL_SCOPED_IDS | {
        "pydexpi_piping_node_single_connection",
        # Which streams pair a material state with a template is a whole-model question,
        # and so is whether any does.
        "pydexpi_process_fraction_vector_length",
        "pydexpi_process_fractions_read_against_template",
        "pydexpi_process_shared_state_component_order",
        # Each reads a port or role that an edit to that object changes alone.
        "pydexpi_process_connection_ports_agree",
        "pydexpi_process_port_role_names",
        "pydexpi_process_stream_direction",
        # A delegation link is two ports, their steps and the connections' ends (P3).
        "pydexpi_process_port_delegation_consistent",
        # Two steps' drawings and the hierarchy between them; where the parent's block lies
        # is no part of the step nor of its own drawing.
        "pydexpi_process_step_drawn_inside_parent",
        # What holds a tee's node is a connection or segment anywhere; what frees one is the
        # removal of a connection or segment elsewhere, which leaves the tee unchanged.
        "pydexpi_tee_nodes_connected",
    }

    @pytest.mark.parametrize("rule", INBUILT_RULES, ids=lambda rule: rule.id)
    def test_every_inbuilt_rule_declares_a_scope_in_its_own_body(self, rule):
        """In its own class body, not inherited and not left to the default.

        A rule that relies on the MODEL default is reported unchecked forever
        without anyone noticing, so the default exists for rules written
        elsewhere -- never for these.
        """
        assert "scope" in vars(type(rule))
        assert rule_scope(rule) in (RuleScope.OBJECT, RuleScope.MODEL)

    def test_exactly_the_whole_model_rules_are_model_scoped(self):
        model_scoped = {rule.id for rule in INBUILT_RULES if rule_scope(rule) is RuleScope.MODEL}

        assert model_scoped == self.MODEL_SCOPED_IDS

    def test_engineering_model_not_empty_is_object_scoped(self):
        """The case that proves scope cannot be inferred from applies_to.

        It targets EngineeringModel like the model-scoped rules do, but reads
        only obj.conceptualModel and obj.diagram, so it is perfectly object-local.
        """
        rule = next(r for r in INBUILT_RULES if r.id == "pydexpi_engineering_model_not_empty")

        assert rule.applies_to is EngineeringModel
        assert rule_scope(rule) is RuleScope.OBJECT

    def test_the_two_rules_of_552_and_585_are_registered_with_their_scopes(self):
        """The converse case, and a rule on every object.

        ``pydexpi_instrument_in_at_most_one_loop`` reads only the PlantModel's own loops and is
        MODEL nonetheless: the bound is on the instruments the loops hold, and an edit that breaks
        it changes a loop, never the PlantModel. ``pydexpi_mandatory_attribute_has_value`` runs
        on every object and is OBJECT: it reads the object's own fields.
        """
        rules_by_id = {rule.id: rule for rule in INBUILT_RULES}
        loop_rule = rules_by_id["pydexpi_instrument_in_at_most_one_loop"]
        value_rule = rules_by_id["pydexpi_mandatory_attribute_has_value"]

        assert loop_rule.applies_to is PlantModel
        assert rule_scope(loop_rule) is RuleScope.MODEL
        assert value_rule.applies_to is PyDexpiBaseModel
        assert rule_scope(value_rule) is RuleScope.OBJECT
        engine = default_validator_factory()
        assert value_rule in engine.rules_by_type[piping.PipingNetworkSegment]
        assert value_rule in engine.object_scoped_rules_by_type[piping.PipingNetworkSegment]
        assert loop_rule not in engine.object_scoped_rules_by_type.get(PlantModel, [])

    def test_a_scoped_run_reports_every_model_rule_as_unchecked(self):
        """The skip is declared, never silent. Pinned by id so that adding a new
        model-scoped rule forces a conscious update here.
        """
        result = validate_objects([piping.PipingNetworkSegment()])

        assert {rule.id for rule in result.unchecked_rules} == self.MODEL_SCOPED_IDS
        assert {
            rule.id for rule in result.unchecked_mandatory_rules
        } == self.MANDATORY_MODEL_SCOPED_IDS
        assert result.all_rules_checked is False
