"""Tests for the validation engine module."""

import contextlib

import pytest

from pydexpi.pydexpi_classes.plant import piping
from pydexpi.pydexpi_classes.pydexpi_classes import PlantTrain, PyDexpiBaseModel
from pydexpi.validation.engine import (
    LevelOfRecommendation,
    RuleScope,
    ValidationEngine,
    ValidationIssue,
    rule_scope,
)


class MockValidationRule:
    """Mock validation rule for testing."""

    id: str
    name: str
    description: str
    level_of_recommendation: LevelOfRecommendation
    source: str | None
    applies_to: type[PyDexpiBaseModel]

    def __init__(
        self,
        applies_to: type[PyDexpiBaseModel],
        issues: list[ValidationIssue] | None = None,
        rule_id: str = "mock_rule",
        rule_name: str = "Mock Rule",
        rule_description: str = "Mock validation rule for testing",
        level_of_recommendation: LevelOfRecommendation = LevelOfRecommendation.MANDATORY,
        scope: RuleScope | None = None,
    ):
        """Initialize the mock validation rule.

        Parameters
        ----------
        applies_to : type[PyDexpiBaseModel]
            The type of pyDEXPI object this rule applies to.
        issues : list[ValidationIssue] | None, optional
            The list of issues to return when validate is called, by default None.
        rule_id : str, optional
            The ID of the rule, by default "mock_rule".
        rule_name : str, optional
            The name of the rule, by default "Mock Rule".
        rule_description : str, optional
            The description of the rule, by default "Mock validation rule for testing".
        level_of_recommendation : LevelOfRecommendation, optional
            The level of recommendation, by default LevelOfRecommendation.MANDATORY.
        scope : RuleScope | None, optional
            The scope to declare. When None (the default) the attribute is not set
            at all, standing in for a rule written before `scope` existed or
            outside this repository -- which is the case the MODEL default exists
            to handle, so it has to be constructible.
        """
        self.applies_to = applies_to
        self.issues = issues or []
        self.id = rule_id
        self.name = rule_name
        self.description = rule_description
        self.level_of_recommendation = level_of_recommendation
        self.source = None
        if scope is not None:
            self.scope = scope

    def validate(self, obj: PyDexpiBaseModel) -> list[ValidationIssue]:
        """Return the predefined list of issues.

        Parameters
        ----------
        obj : PyDexpiBaseModel
            The pyDEXPI object to validate (not used in this mock).

        Returns
        -------
        list[ValidationIssue]
            The predefined list of validation issues.
        """
        return self.issues


class TestValidationIssue:
    """Tests for the ValidationIssue dataclass."""

    def test_validation_issue_creation(self):
        """Test that ValidationIssue can be created with all required fields."""
        issue = ValidationIssue(
            short_description="Test issue",
            long_description="Test message with more details",
            applied_rule_id="test_rule",
            level_of_recommendation=LevelOfRecommendation.MANDATORY,
            affected_component_ids=["test_id"],
        )
        assert issue.short_description == "Test issue"
        assert issue.long_description == "Test message with more details"
        assert issue.applied_rule_id == "test_rule"
        assert issue.level_of_recommendation == LevelOfRecommendation.MANDATORY
        assert issue.affected_component_ids == ["test_id"]


class TestValidationEngine:
    """Tests for the ValidationEngine class."""

    def test_initialization_with_no_rules(self):
        """Test that ValidationEngine can be initialized with an empty list of rules."""
        engine = ValidationEngine([])
        assert engine.rules == {}
        assert engine.rules_by_type == {}

    def test_initialization_with_single_rule(self):
        """Test that ValidationEngine can be initialized with a single rule."""
        rule = MockValidationRule(applies_to=piping.Pipe)
        engine = ValidationEngine([rule])
        assert engine.rules == {rule.id: rule}
        assert piping.Pipe in engine.rules_by_type
        assert rule in engine.rules_by_type[piping.Pipe]

    def test_initialization_with_multiple_rules(self):
        """Test that ValidationEngine can be initialized with multiple rules."""
        rule1 = MockValidationRule(applies_to=piping.Pipe, rule_id="rule1")
        rule2 = MockValidationRule(applies_to=piping.BallValve, rule_id="rule2")
        engine = ValidationEngine([rule1, rule2])
        assert engine.rules == {"rule1": rule1, "rule2": rule2}
        assert piping.Pipe in engine.rules_by_type
        assert piping.BallValve in engine.rules_by_type
        assert rule1 in engine.rules_by_type[piping.Pipe]
        assert rule2 in engine.rules_by_type[piping.BallValve]

    def test_rules_stored_as_attribute(self):
        """Test that rules are stored as an attribute on the engine."""
        rule1 = MockValidationRule(applies_to=piping.Pipe, rule_id="rule1")
        rule2 = MockValidationRule(applies_to=piping.BallValve, rule_id="rule2")
        engine = ValidationEngine([rule1, rule2])
        assert engine.rules == {"rule1": rule1, "rule2": rule2}

    def test_initialization_raises_value_error_for_duplicate_ids(self):
        """Test ValidationEngine raises ValueError when rules have duplicate ids."""
        rule1 = MockValidationRule(applies_to=piping.Pipe, rule_id="duplicate_id")
        rule2 = MockValidationRule(applies_to=piping.BallValve, rule_id="duplicate_id")
        with pytest.raises(ValueError, match="Duplicate rule id 'duplicate_id' found"):
            ValidationEngine([rule1, rule2])

    def test_validate_with_no_rules(self, simple_plant_model_factory):
        """Test that validate returns an empty list when there are no rules."""
        engine = ValidationEngine([])
        model = simple_plant_model_factory()
        issues = engine.validate(model)
        assert issues == []

    def test_validate_with_no_matching_rules(self, simple_plant_model_factory):
        """Test that validate returns an empty list when no rules match any objects."""
        # Create a rule that applies to a type not in the model
        rule = MockValidationRule(
            applies_to=PlantTrain,
            issues=[
                ValidationIssue(
                    short_description="Test issue",
                    long_description="Test issue details",
                    applied_rule_id="mock_rule",
                    level_of_recommendation=LevelOfRecommendation.MANDATORY,
                    affected_component_ids=["id"],
                )
            ],
        )
        engine = ValidationEngine([rule])
        model = simple_plant_model_factory()
        issues = engine.validate(model)
        # The rule only applies to objects of exact type PyDexpiBaseModel,
        # not subclasses, so we expect no issues
        assert len(issues) == 0

    def test_validate_with_single_matching_rule(self, simple_plant_model_factory):
        """Test that validate returns issues from a matching rule."""
        expected_issue = ValidationIssue(
            short_description="Pipe issue",
            long_description="Pipe validation issue details",
            applied_rule_id="mock_rule",
            level_of_recommendation=LevelOfRecommendation.RECOMMENDED,
            affected_component_ids=["pipe_id"],
        )
        rule = MockValidationRule(applies_to=piping.Pipe, issues=[expected_issue])
        engine = ValidationEngine([rule])
        model = simple_plant_model_factory()
        issues = engine.validate(model)
        # The simple_plant_model_factory creates multiple pipes
        # Each pipe will generate the same issue
        assert len(issues) > 0
        assert all(issue == expected_issue for issue in issues)

    def test_validate_with_multiple_issues_per_rule(self, simple_plant_model_factory):
        """Test that validate collects multiple issues from a single rule."""
        expected_issues = [
            ValidationIssue(
                short_description="Issue 1",
                long_description="Issue 1 details",
                applied_rule_id="mock_rule",
                level_of_recommendation=LevelOfRecommendation.MANDATORY,
                affected_component_ids=["id1"],
            ),
            ValidationIssue(
                short_description="Issue 2",
                long_description="Issue 2 details",
                applied_rule_id="mock_rule",
                level_of_recommendation=LevelOfRecommendation.RECOMMENDED,
                affected_component_ids=["id2"],
            ),
        ]
        rule = MockValidationRule(applies_to=piping.Pipe, issues=expected_issues)
        engine = ValidationEngine([rule])
        model = simple_plant_model_factory()
        issues = engine.validate(model)
        # Each pipe in the model will generate both issues
        assert len(issues) >= len(expected_issues)
        # Check that the first two issues match
        assert issues[0] == expected_issues[0]
        assert issues[1] == expected_issues[1]

    def test_validate_with_multiple_rules(self, simple_plant_model_factory):
        """Test that validate collects issues from multiple rules."""
        pipe_issue = ValidationIssue(
            short_description="Pipe issue",
            long_description="Pipe issue details",
            applied_rule_id="pipe_rule",
            level_of_recommendation=LevelOfRecommendation.MANDATORY,
            affected_component_ids=["pipe_id"],
        )
        valve_issue = ValidationIssue(
            short_description="Valve issue",
            long_description="Valve issue details",
            applied_rule_id="valve_rule",
            level_of_recommendation=LevelOfRecommendation.RECOMMENDED,
            affected_component_ids=["valve_id"],
        )
        pipe_rule = MockValidationRule(
            applies_to=piping.Pipe, issues=[pipe_issue], rule_id="pipe_rule"
        )
        valve_rule = MockValidationRule(
            applies_to=piping.BallValve, issues=[valve_issue], rule_id="valve_rule"
        )
        engine = ValidationEngine([pipe_rule, valve_rule])
        model = simple_plant_model_factory()
        issues = engine.validate(model)
        # Should have issues from both pipes and valves
        assert len(issues) > 0
        # Count how many of each type of issue we got
        pipe_issues_count = sum(1 for issue in issues if issue.short_description == "Pipe issue")
        valve_issues_count = sum(1 for issue in issues if issue.short_description == "Valve issue")
        assert pipe_issues_count > 0
        assert valve_issues_count > 0

    def test_extract_rules_by_type_with_inheritance(self):
        """Test that _extract_rules_by_type handles inheritance correctly.

        The implementation adds inherited rules to types that already have their own rules.
        If a subclass has a rule, it will also inherit rules from its base classes.
        """
        # Create a rule that applies to PipingConnection (base class)
        base_rule = MockValidationRule(applies_to=piping.PipingConnection, rule_id="base_rule")
        # Create a rule that applies to Pipe (subclass)
        derived_rule = MockValidationRule(applies_to=piping.Pipe, rule_id="derived_rule")
        engine = ValidationEngine([base_rule, derived_rule])

        # Pipe should have both rules (its own + inherited from PipingConnection)
        # because Pipe is a subclass of PipingConnection and both have rules
        assert piping.Pipe in engine.rules_by_type
        pipe_rules = engine.rules_by_type[piping.Pipe]
        assert len(pipe_rules) == 2
        assert base_rule in pipe_rules
        assert derived_rule in pipe_rules

        # PipingConnection should only have its own rule
        assert piping.PipingConnection in engine.rules_by_type
        connection_rules = engine.rules_by_type[piping.PipingConnection]
        assert base_rule in connection_rules
        assert derived_rule not in connection_rules

    def test_parent_rule_applies_to_subclass_without_own_rule(self):
        """Test that a rule for a parent class applies to a subclass that doesn't have its own rule."""
        # Create a rule that applies to PipingConnection (base class)
        base_rule = MockValidationRule(applies_to=piping.PipingConnection, rule_name="base_rule")
        engine = ValidationEngine([base_rule])

        # Pipe should have the base rule because it is a subclass of PipingConnection
        assert piping.Pipe in engine.rules_by_type
        pipe_rules = engine.rules_by_type[piping.Pipe]
        assert len(pipe_rules) == 1
        assert base_rule in pipe_rules

    def test_validate_with_inherited_rules(self, simple_plant_model_factory):
        """Test that validate applies inherited rules when both types have rules.

        Inheritance only works when a subclass already has its own rule defined.
        """
        connection_issue = ValidationIssue(
            short_description="Connection issue",
            long_description="Connection issue details",
            applied_rule_id="connection_rule",
            level_of_recommendation=LevelOfRecommendation.OPTIONAL,
            affected_component_ids=["connection_id"],
        )
        pipe_issue = ValidationIssue(
            short_description="Pipe issue",
            long_description="Pipe issue details",
            applied_rule_id="pipe_rule",
            level_of_recommendation=LevelOfRecommendation.RECOMMENDED,
            affected_component_ids=["pipe_id"],
        )
        # Create rules for both base class and derived class
        connection_rule = MockValidationRule(
            applies_to=piping.PipingConnection,
            issues=[connection_issue],
            rule_id="connection_rule",
        )
        pipe_rule = MockValidationRule(
            applies_to=piping.Pipe,
            issues=[pipe_issue],
            rule_id="pipe_rule",
        )
        engine = ValidationEngine([connection_rule, pipe_rule])
        model = simple_plant_model_factory()
        issues = engine.validate(model)

        # Should get both types of issues for pipes (their own + inherited)
        assert len(issues) > 0
        connection_issues = [i for i in issues if i.short_description == "Connection issue"]
        pipe_issues = [i for i in issues if i.short_description == "Pipe issue"]
        assert len(connection_issues) > 0
        assert len(pipe_issues) > 0

    def test_add_rule_successfully_adds_new_rule(self):
        """Test add_rule successfully adds a new rule to the engine."""
        rule1 = MockValidationRule(applies_to=piping.Pipe, rule_id="rule1")
        engine = ValidationEngine([rule1])

        rule2 = MockValidationRule(applies_to=piping.BallValve, rule_id="rule2")
        engine.add_rule(rule2)

        assert len(engine.rules) == 2
        assert "rule2" in engine.rules
        assert engine.rules["rule2"] is rule2
        assert piping.BallValve in engine.rules_by_type
        assert rule2 in engine.rules_by_type[piping.BallValve]

    def test_add_rule_updates_rules_by_type(self):
        """Test add_rule updates rules_by_type correctly."""
        rule1 = MockValidationRule(applies_to=piping.Pipe, rule_id="rule1")
        engine = ValidationEngine([rule1])

        assert piping.Pipe in engine.rules_by_type
        assert len(engine.rules_by_type[piping.Pipe]) == 1

        rule2 = MockValidationRule(applies_to=piping.Pipe, rule_id="rule2")
        engine.add_rule(rule2)

        assert len(engine.rules_by_type[piping.Pipe]) == 2
        assert rule1 in engine.rules_by_type[piping.Pipe]
        assert rule2 in engine.rules_by_type[piping.Pipe]

    def test_add_rule_raises_value_error_for_duplicate_key(self):
        """Test add_rule raises ValueError when rule id already exists."""
        rule1 = MockValidationRule(applies_to=piping.Pipe, rule_id="rule1")
        engine = ValidationEngine([rule1])

        rule2 = MockValidationRule(applies_to=piping.BallValve, rule_id="rule1")
        with pytest.raises(ValueError, match="Rule with id 'rule1' already exists"):
            engine.add_rule(rule2)

    def test_add_rule_does_not_modify_engine_on_error(self):
        """Test add_rule does not modify engine state when ValueError is raised."""
        rule1 = MockValidationRule(applies_to=piping.Pipe, rule_id="rule1")
        engine = ValidationEngine([rule1])

        original_rules_count = len(engine.rules)
        original_rules_by_type = engine.rules_by_type.copy()

        rule2 = MockValidationRule(applies_to=piping.BallValve, rule_id="rule1")
        with contextlib.suppress(ValueError):
            engine.add_rule(rule2)

        assert len(engine.rules) == original_rules_count
        assert engine.rules_by_type == original_rules_by_type

    def test_remove_rule_successfully_removes_existing_rule(self):
        """Test remove_rule successfully removes an existing rule from the engine."""
        rule1 = MockValidationRule(applies_to=piping.Pipe, rule_id="rule1")
        rule2 = MockValidationRule(applies_to=piping.BallValve, rule_id="rule2")
        engine = ValidationEngine([rule1, rule2])

        engine.remove_rule("rule1")

        assert len(engine.rules) == 1
        assert "rule1" not in engine.rules
        assert "rule2" in engine.rules

    def test_remove_rule_updates_rules_by_type(self):
        """Test remove_rule updates rules_by_type correctly."""
        rule1 = MockValidationRule(applies_to=piping.Pipe, rule_id="rule1")
        rule2 = MockValidationRule(applies_to=piping.Pipe, rule_id="rule2")
        engine = ValidationEngine([rule1, rule2])

        assert len(engine.rules_by_type[piping.Pipe]) == 2

        engine.remove_rule("rule1")

        assert len(engine.rules_by_type[piping.Pipe]) == 1
        assert rule1 not in engine.rules_by_type[piping.Pipe]
        assert rule2 in engine.rules_by_type[piping.Pipe]

    def test_remove_rule_raises_value_error_for_nonexistent_key(self):
        """Test remove_rule raises ValueError when rule id does not exist."""
        rule1 = MockValidationRule(applies_to=piping.Pipe, rule_id="rule1")
        engine = ValidationEngine([rule1])

        with pytest.raises(ValueError, match="Rule with id 'nonexistent' does not exist"):
            engine.remove_rule("nonexistent")

    def test_remove_rule_does_not_modify_engine_on_error(self):
        """Test remove_rule does not modify engine state when ValueError is raised."""
        rule1 = MockValidationRule(applies_to=piping.Pipe, rule_id="rule1")
        engine = ValidationEngine([rule1])

        original_rules_count = len(engine.rules)
        original_rules_by_type = engine.rules_by_type.copy()

        with contextlib.suppress(ValueError):
            engine.remove_rule("nonexistent")

        assert len(engine.rules) == original_rules_count
        assert engine.rules_by_type == original_rules_by_type


class TestRuleScope:
    """Reading a rule's declared scope, and what happens when it declares none."""

    def test_a_declared_scope_is_returned(self):
        rule = MockValidationRule(PlantTrain, scope=RuleScope.OBJECT)

        assert rule_scope(rule) is RuleScope.OBJECT

    def test_an_undeclared_scope_defaults_to_model(self):
        """The conservative direction: a rule nobody declared object-local is
        reported as unchecked rather than run on a single object."""
        rule = MockValidationRule(PlantTrain)

        assert not hasattr(rule, "scope")
        assert rule_scope(rule) is RuleScope.MODEL

    def test_an_unknown_scope_raises_when_the_engine_is_built(self):
        """Not at validate time, and not silently degraded to MODEL -- a typo
        would otherwise become a rule that is quietly never checked."""
        rule = MockValidationRule(PlantTrain)
        rule.scope = "objct"

        with pytest.raises(ValueError, match="unknown scope"):
            ValidationEngine([rule])


class TestValidateObjects:
    """The object-scoped entry point."""

    @staticmethod
    def _issue(rule_id: str) -> ValidationIssue:
        return ValidationIssue(
            short_description="mock",
            long_description="mock",
            applied_rule_id=rule_id,
            level_of_recommendation=LevelOfRecommendation.MANDATORY,
            affected_component_ids=[],
        )

    def test_object_scoped_rules_run_and_model_scoped_rules_are_reported(self):
        local = MockValidationRule(
            PlantTrain, [self._issue("local")], rule_id="local", scope=RuleScope.OBJECT
        )
        whole = MockValidationRule(
            PlantTrain, [self._issue("whole")], rule_id="whole", scope=RuleScope.MODEL
        )
        engine = ValidationEngine([local, whole])

        result = engine.validate_objects([PlantTrain()])

        assert [issue.applied_rule_id for issue in result.issues] == ["local"]
        assert [rule.id for rule in result.unchecked_rules] == ["whole"]
        assert [rule.id for rule in result.checked_rules] == ["local"]
        assert result.all_rules_checked is False

    def test_an_undeclared_rule_is_reported_unchecked_and_never_runs(self):
        undeclared = MockValidationRule(PlantTrain, [self._issue("undeclared")])
        engine = ValidationEngine([undeclared])

        result = engine.validate_objects([PlantTrain()])

        assert result.issues == []
        assert [rule.id for rule in result.unchecked_rules] == ["mock_rule"]

    def test_validate_still_runs_every_rule_regardless_of_scope(self):
        """The no-behaviour-change guard: `scope` is read only by the scoped path,
        so adding it cannot alter what a whole-model validation reports."""
        undeclared = MockValidationRule(PlantTrain, [self._issue("undeclared")])
        engine = ValidationEngine([undeclared])

        assert len(engine.validate(PlantTrain())) == 1

    def test_repeated_objects_are_validated_once(self):
        rule = MockValidationRule(PlantTrain, [self._issue("local")], scope=RuleScope.OBJECT)
        engine = ValidationEngine([rule])
        train = PlantTrain()

        result = engine.validate_objects([train, train, train])

        assert len(result.issues) == 1
        assert result.validated_object_ids == (train.id,)

    def test_objects_with_no_applicable_rule_contribute_nothing(self):
        """A graphical object reaching the scope costs a dict miss, which is why
        the caller does not have to filter them out."""
        rule = MockValidationRule(PlantTrain, [self._issue("local")], scope=RuleScope.OBJECT)
        engine = ValidationEngine([rule])

        result = engine.validate_objects([piping.PipingNetworkSegment()])

        assert result.issues == []
        assert [rule_ref.id for rule_ref in result.checked_rules] == ["mock_rule"]

    def test_only_the_given_objects_are_validated_not_their_children(self):
        """Unlike validate(), which walks the composition tree from its argument."""
        rule = MockValidationRule(
            piping.PipingNetworkSegment, [self._issue("seg")], scope=RuleScope.OBJECT
        )
        engine = ValidationEngine([rule])
        system = piping.PipingNetworkSystem(segments=[piping.PipingNetworkSegment()])

        assert engine.validate_objects([system]).issues == []
        assert len(engine.validate(system)) == 1

    def test_unchecked_mandatory_rules_filters_by_level(self):
        mandatory = MockValidationRule(PlantTrain, rule_id="m", scope=RuleScope.MODEL)
        optional = MockValidationRule(
            PlantTrain,
            rule_id="o",
            level_of_recommendation=LevelOfRecommendation.OPTIONAL,
            scope=RuleScope.MODEL,
        )
        engine = ValidationEngine([mandatory, optional])

        result = engine.validate_objects([PlantTrain()])

        assert [rule.id for rule in result.unchecked_rules] == ["m", "o"]
        assert [rule.id for rule in result.unchecked_mandatory_rules] == ["m"]

    def test_add_rule_and_remove_rule_keep_both_indexes_consistent(self):
        engine = ValidationEngine([])
        rule = MockValidationRule(PlantTrain, [self._issue("late")], scope=RuleScope.OBJECT)

        engine.add_rule(rule)
        assert len(engine.validate_objects([PlantTrain()]).issues) == 1

        engine.remove_rule(rule.id)
        after = engine.validate_objects([PlantTrain()])
        assert after.issues == []
        assert after.checked_rules == ()

    def test_a_rule_with_an_invalid_scope_does_not_enter_the_engine(self):
        """add_rule must reject before it mutates. Leaving the rule in `self.rules`
        while the scoped indexes still described the old set would make later
        scoped validation omit it silently."""
        engine = ValidationEngine([])
        bad = MockValidationRule(PlantTrain, rule_id="bad")
        bad.scope = "objct"

        with pytest.raises(ValueError, match="unknown scope"):
            engine.add_rule(bad)

        assert "bad" not in engine.rules
        assert engine.validate_objects([PlantTrain()]).unchecked_rules == ()
