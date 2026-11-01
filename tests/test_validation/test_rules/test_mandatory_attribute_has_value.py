"""pydexpi_mandatory_attribute_has_value: no mandatory (1..1) attribute is left empty.

Validation refuses ``None`` for a required field, but a ``strict=False`` load keeps an object whose
document omits one, code that assigns past validation can write ``null``, and the XML loader
keeps a label fragment whose ``Object`` does not resolve. Either way a strict load of a
document written from the object drops it. The rule reports one issue per object, listing its empty
attributes. Its corpus pins say what it finds in the files we have: nothing in any P&ID or any
strict load, and most objects of the process examples, which is why ``strict=False`` exists.
"""

import warnings
from pathlib import Path

import pytest

from pydexpi.loaders.public import load_xml_file, load_xml_string
from pydexpi.pydexpi_classes.pydexpi_classes import (
    PyDexpiBaseModel,
    QualifiedValue,
    Stream,
    Undefined,
)
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.validation.default_validator import validate, validate_objects
from pydexpi.validation.engine import LevelOfRecommendation, RuleScope
from pydexpi.validation.rules.mandatory_attribute_has_value import MandatoryAttributeHasValue
from tests.conftest import DATA_DIR

RULE = MandatoryAttributeHasValue()
PROCESS = DATA_DIR / "dexpi_process_examples"
CO2 = PROCESS / "CO2 sequestration plant - Oslo"
TE = PROCESS / "Tennessee Eastman - Semantum export"
BPMN = DATA_DIR / "exports" / "bpmn2dexpi" / "process-model-dexpi.xml"
CLEAN = [
    *sorted((DATA_DIR / "dexpi_training_test_cases").glob("*.xml")),
    DATA_DIR / "reference_pid.xml",
    *sorted((DATA_DIR / "dexpi_2_0_1").glob("*.xml")),
    *sorted((DATA_DIR / "exports" / "xvisual").glob("*.xml")),
]


def _load(path: Path, strict: bool = True):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return load_xml_file(path, strict=strict)


def _rule_issues(model) -> list:
    return [issue for issue in validate(model) if issue.applied_rule_id == RULE.id]


def _empty_mandatory(obj: PyDexpiBaseModel) -> list[str]:
    """Worked out here rather than by ``absent_required_attributes``, which the rule uses."""
    return [
        name
        for name, field in type(obj).model_fields.items()
        if field.is_required() and obj.__dict__.get(name) is None
    ]


def test_a_mandatory_object_scoped_rule_on_every_object():
    """MANDATORY: DEXPI states the multiplicity. OBJECT: it reads the object's own fields."""
    assert RULE.level_of_recommendation is LevelOfRecommendation.MANDATORY
    assert RULE.scope is RuleScope.OBJECT
    assert RULE.applies_to is PyDexpiBaseModel


def test_the_reference_model_is_clean(loaded_example_dexpi):
    assert _rule_issues(loaded_example_dexpi) == []


class TestAnAttributeEmptiedInPlace:
    """A required attribute set to ``None`` past validation, the state a lenient load leaves:
    one issue per object, found by a scoped run too."""

    @staticmethod
    def _empty(holder, *attributes: str) -> None:
        for attribute in attributes:
            holder.__dict__[attribute] = None

    def test_it_is_one_issue_naming_the_object_and_the_attribute(self, loaded_example_dexpi):
        diagram = loaded_example_dexpi.diagram
        self._empty(diagram, "maxX")

        (issue,) = _rule_issues(loaded_example_dexpi)

        assert issue.affected_component_ids == [diagram.id]
        assert issue.short_description == "Diagram: mandatory attribute maxX has no value"

    def test_every_empty_attribute_of_one_object_is_in_one_issue(self, loaded_example_dexpi):
        self._empty(loaded_example_dexpi.diagram, "maxX", "maxY")

        (issue,) = _rule_issues(loaded_example_dexpi)

        assert issue.short_description == "Diagram: mandatory attributes maxX, maxY have no value"

    def test_a_scoped_run_over_the_object_finds_it(self, loaded_example_dexpi):
        diagram = loaded_example_dexpi.diagram
        self._empty(diagram, "maxX")

        result = validate_objects([diagram])

        assert [issue.applied_rule_id for issue in result.issues] == [RULE.id]


class TestWhatIsAValue:
    def test_undefined_is_a_value(self):
        """DEXPI's statement that the value is knowingly unknown, not an omission."""
        assert RULE.validate(QualifiedValue(value=Undefined())) == []

    def test_an_attribute_missing_from_the_object_is_empty(self):
        """``model_construct`` without it leaves it out of ``__dict__`` altogether."""
        (issue,) = RULE.validate(QualifiedValue.model_construct())

        assert issue.short_description.endswith(": mandatory attribute value has no value")

    def test_an_object_with_nothing_mandatory_is_clean(self):
        assert RULE.validate(PyDexpiBaseModel()) == []


#: (file, objects reported, mandatory attributes empty across them), under strict=False.
PROCESS_FILES = [
    (CO2 / "CO2TerminalExample.xml", 405, 447),
    (CO2 / "CO2TerminalExample-corrected.xml", 416, 459),
    (TE / "TennesseeEastman-vpd-enriched.xml", 159, 167),
    (TE / "TennesseeEastman-vpd-enriched-corrected.xml", 159, 167),
    # The descriptions a lenient load drops: a plain String where DEXPI has a
    # MultiLanguageString, on 12 MaterialStateTypes and 2 MaterialTemplates.
    (BPMN, 14, 14),
]


@pytest.mark.parametrize(
    ("path", "objects", "attributes"),
    [pytest.param(*case, id=case[0].stem) for case in PROCESS_FILES],
)
def test_a_lenient_process_load_reports_every_object_with_an_empty_attribute(
    path, objects, attributes
):
    """One issue per object, in model order, listing exactly the attributes that are empty --
    most of them ``identifier``, which these files omit."""
    model = _load(path, strict=False)
    expected = [
        (obj.id, absent)
        for obj in get_all_instances_in_model(model)
        if (absent := _empty_mandatory(obj))
    ]

    issues = _rule_issues(model)

    assert [issue.affected_component_ids for issue in issues] == [[id_] for id_, _ in expected]
    assert [issue.short_description.partition(": mandatory ")[2] for issue in issues] == [
        f"attribute {absent[0]} has no value"
        if len(absent) == 1
        else f"attributes {', '.join(absent)} have no value"
        for _id, absent in expected
    ]
    assert (len(expected), sum(len(absent) for _id, absent in expected)) == (objects, attributes)


def test_a_required_reference_is_named_with_the_data():
    """A port the CO2 terminal connects to nothing: ``connectorReference`` is mandatory too."""
    model = _load(CO2 / "CO2TerminalExample-corrected.xml", strict=False)

    shorts = {issue.short_description for issue in _rule_issues(model)}

    assert (
        "Material Port (StoringFluids1_XL5): mandatory attributes connectorReference, identifier "
        "have no value"
    ) in shorts


def test_a_strict_load_of_a_process_file_is_clean():
    """In these files, what ``strict=True`` builds holds every mandatory attribute: the objects
    omitting one are dropped. (The Tennessee Eastman files are refused outright under strict.)"""
    model = _load(CO2 / "CO2TerminalExample-corrected.xml")

    # Every stream omits its identifier, so none is built.
    assert not any(isinstance(obj, Stream) for obj in get_all_instances_in_model(model))
    assert _rule_issues(model) == []
    assert _rule_issues(_load(BPMN)) == []


def test_a_strict_xml_load_keeps_a_label_fragment_naming_nothing(reference_pid_xml):
    """Strict is no guarantee: the XML loader keeps a label fragment whose ``Object`` does not
    resolve, and the rule reports the ``AttributeRepresentation`` left without it."""
    reference = '<References objects="#PlantMetaData1" property="Object"/>'
    text = reference_pid_xml.read_text(encoding="utf-8")
    assert reference in text
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = load_xml_string(
            text.replace(reference, reference.replace("PlantMetaData1", "NoSuchThing"), 1)
        )

    (issue,) = _rule_issues(model)

    assert issue.short_description == (
        "Attribute Representation: mandatory attribute object has no value"
    )


@pytest.mark.xfail(
    strict=True,
    reason="the 1..1 'Undefined | X' properties are optional fields, so the rule, which "
    "reads the fields the generated classes mark required, cannot see one left out",
)
def test_an_omitted_1_1_undefinable_property_is_reported():
    """``QualifiedValue.DisplayText`` is 1..1 in DEXPI 2.0.1; ``Undefined`` would be its value."""
    (issue,) = RULE.validate(QualifiedValue.model_construct(value=1.0))

    assert "displayText" in issue.short_description


@pytest.mark.parametrize("path", CLEAN, ids=lambda path: f"{path.parent.name}/{path.stem}")
def test_no_pid_or_native_2_0_1_file_reports_anything(path):
    """The 35 training cases, both reference P&IDs, the synthetic 2.0.1 process model and the
    xvisual exports, at either strictness: none leaves a mandatory attribute empty."""
    for strict in (True, False):
        assert _rule_issues(_load(path, strict)) == [], f"strict={strict}"
