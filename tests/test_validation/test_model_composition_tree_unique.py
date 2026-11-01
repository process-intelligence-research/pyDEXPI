import copy

from pydexpi.loaders.public import load_xml_file
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel
from pydexpi.toolkits import model_toolkit
from pydexpi.validation import validate
from pydexpi.validation.rules.model_composition_tree_unique import ModelCompositionTreeUnique
from pydexpi.validation.rules.model_references_in_composition_tree import (
    ModelReferencesInCompositionTree,
)
from tests.test_pydexpi_classes.test_base_models import _process_model


def test_validate_returns_no_issues_for_valid_model(simple_dexpi_model_factory):
    """Valid model should produce no issues."""
    rule = ModelCompositionTreeUnique()
    model = simple_dexpi_model_factory()

    issues = rule.validate(model)

    assert issues == []


def test_find_duplicates_detects_repeated_instance(simple_dexpi_model_factory):
    """Duplicate helper should flag the same object when seen twice."""
    rule = ModelCompositionTreeUnique()
    model = simple_dexpi_model_factory()
    duplicated_object = model.conceptualModel.pipingNetworkSystems[0]
    model.conceptualModel.pipingNetworkSystems.append(duplicated_object)

    duplicates = rule._find_duplicates(model, set(), {})

    assert any(duplicate is duplicated_object for duplicate in duplicates.values())
    assert len(duplicates) >= 1


def _process_engineering_model() -> EngineeringModel:
    """A process model, so the model carries the mandatory Stream-Port reference cycle."""
    return EngineeringModel(id="model-1", conceptualModel=_process_model())


def test_the_same_stream_composed_twice_is_reported_once():
    """Duplicates are found by identity, so the cycle is never compared field by field."""
    rule = ModelCompositionTreeUnique()
    model = _process_engineering_model()
    stream = model.conceptualModel.processConnections[0]
    model.conceptualModel.processConnections.append(stream)

    issues = rule.validate(model)

    assert [issue.affected_component_ids for issue in issues] == [["stream-1"]]


def test_a_stray_same_id_copy_is_reported_without_crashing():
    """A deep copy of a stream composed beside it used to be compared with ``==``.

    That followed Stream -> Port -> Stream until ``RecursionError``. The copy is a different
    object with the same id, so the document would carry ``stream-1`` twice: that is a
    duplicate. Its ports, which are not in the tree, are what the reference rule reports.
    """
    model = _process_engineering_model()
    stream = model.conceptualModel.processConnections[0]
    model.conceptualModel.processConnections.append(copy.deepcopy(stream))

    issues = validate(model)

    duplicates = [
        issue.affected_component_ids
        for issue in issues
        if issue.applied_rule_id == ModelCompositionTreeUnique.id
    ]
    assert duplicates == [["stream-1"]]
    missing = sorted(
        issue.affected_component_ids[0]
        for issue in issues
        if issue.applied_rule_id == ModelReferencesInCompositionTree.id
    )
    assert missing == ["port-in", "port-out"]


def test_a_copied_plant_item_is_reported_by_id(reference_pid_xml):
    """A same-id copy of a tagged plant item would write every id in its subtree twice.

    The DEXPI XML schema rejects that document (``xs:ID`` is unique document-wide), so the rule
    reports the item and each object composed under it, although none is the same Python object.
    """
    model = load_xml_file(reference_pid_xml)
    items = model.conceptualModel.taggedPlantItems
    exchanger = next(item for item in items if item.id == "PlateHeatExchanger1")
    expected = {o.id for o in model_toolkit.get_all_instances_in_model(exchanger)}
    assert ModelCompositionTreeUnique().validate(model) == []

    items.append(copy.deepcopy(exchanger))

    reported = [
        issue.affected_component_ids[0] for issue in ModelCompositionTreeUnique().validate(model)
    ]
    assert len(reported) == len(expected) == 11
    assert set(reported) == expected


def test_the_tennessee_eastman_export_shares_four_ids(data_dir):
    """The raw Semantum export reuses ``QualifiedValue1``-``4`` across 55 distinct objects.

    Each shared id is one issue, however many objects share it.
    """
    path = (
        data_dir
        / "dexpi_process_examples"
        / "Tennessee Eastman - Semantum export"
        / "TennesseeEastman-vpd-enriched.xml"
    )
    model = load_xml_file(path, strict=False)

    issues = ModelCompositionTreeUnique().validate(model)

    assert sorted(issue.affected_component_ids[0] for issue in issues) == [
        "QualifiedValue1",
        "QualifiedValue2",
        "QualifiedValue3",
        "QualifiedValue4",
    ]
