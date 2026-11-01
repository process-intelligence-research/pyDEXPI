import copy

from pydexpi.pydexpi_classes.plant import processEquipment
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel
from pydexpi.validation import validate
from pydexpi.validation.rules.model_references_in_composition_tree import (
    ModelReferencesInCompositionTree,
)
from tests.test_pydexpi_classes.test_base_models import _process_model


def test_validate_returns_no_issues_for_example_model(loaded_example_dexpi):
    """Valid example model should produce no missing-reference issues."""
    rule = ModelReferencesInCompositionTree()

    issues = rule.validate(loaded_example_dexpi)

    assert issues == []


def test_validate_returns_no_issues_for_valid_model(simple_dexpi_model_factory):
    """Valid model should produce no issues."""
    rule = ModelReferencesInCompositionTree()
    model = simple_dexpi_model_factory()

    issues = rule.validate(model)

    assert issues == []


def test_validate_reports_missing_reference(simple_dexpi_model_factory):
    """Rule should report a reference that points outside the composition tree."""
    rule = ModelReferencesInCompositionTree()
    model = simple_dexpi_model_factory()
    segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    orphan_nozzle = processEquipment.Nozzle(id="orphan_nozzle")
    segment.targetItem = orphan_nozzle

    issues = rule.validate(model)

    assert len(issues) == 1
    issue = issues[0]
    assert issue.applied_rule_id == rule.id
    assert issue.affected_component_ids == ["orphan_nozzle"]
    assert "Missing reference found" in issue.short_description


def test_a_reference_to_a_stray_same_id_copy_is_reported():
    """Membership is by identity: a reference to a copy outside the tree is a missing reference.

    On a process model the copy used to be compared with ``==``, which followed the
    Stream -> Port -> Stream cycle until ``RecursionError``.
    """
    rule = ModelReferencesInCompositionTree()
    model = EngineeringModel(id="model-1", conceptualModel=_process_model())
    outlet = model.conceptualModel.processSteps[0].ports[0]
    outlet.connectorReference = copy.deepcopy(outlet.connectorReference)

    issues = rule.validate(model)

    assert [issue.affected_component_ids for issue in issues] == [["stream-1"]]


def test_a_missing_object_is_reported_once():
    """Two references to one missing object make one issue, not two."""
    rule = ModelReferencesInCompositionTree()
    model = EngineeringModel(id="model-1", conceptualModel=_process_model())
    ports = [step.ports[0] for step in model.conceptualModel.processSteps]
    stray = copy.deepcopy(ports[0].connectorReference)
    for port in ports:
        port.connectorReference = stray

    assert [issue.affected_component_ids for issue in rule.validate(model)] == [["stream-1"]]
    # The whole default validator gets through it too.
    assert any(issue.applied_rule_id == rule.id for issue in validate(model))
