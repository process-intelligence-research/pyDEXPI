"""``pydexpi_instrumentation_system_activity_not_empty``, on synthetic systems and the
corpus.

MANDATORY because the specification states it: ``InstrumentationSystemActivity.
InstrumentationActivities`` has the multiplicity 1..* in DEXPI 2.0.1. The generated class holds
the activities in a plain list, so the class cannot refuse an empty one, and the rule reports it.

**Measured on the corpus** (each file loaded leniently): the CO2 terminal export holds three
systems, of 2, 1 and 1 activities, in both copies, and the synthetic 2.0.1 fixture one system of
one activity; Tennessee Eastman and bpmn2dexpi hold none. Nothing is reported anywhere.
"""

import warnings
from pathlib import Path

import pytest

from pydexpi.loaders.public import load_json_file, load_xml_with_report
from pydexpi.pydexpi_classes.pydexpi_classes import (
    InstrumentationSystemActivity,
    MeasuringProcessVariable,
    MultiLanguageString,
    ProcessModel,
    SingleLanguageString,
)
from pydexpi.validation.default_validator import validate
from pydexpi.validation.engine import LevelOfRecommendation, RuleScope
from pydexpi.validation.rules import InstrumentationSystemActivityNotEmpty
from tests.conftest import DATA_DIR

RULE = "pydexpi_instrumentation_system_activity_not_empty"

PROCESS = DATA_DIR / "dexpi_process_examples"
CO2 = PROCESS / "CO2 sequestration plant - Oslo"
TE = PROCESS / "Tennessee Eastman - Semantum export"


def _text(value: str) -> MultiLanguageString:
    return MultiLanguageString(
        singleLanguageStrings=[SingleLanguageString(language="en", value=value)]
    )


def _system(*activities: str) -> InstrumentationSystemActivity:
    return InstrumentationSystemActivity(
        identifier="TIC-101",
        description=_text("Reactor temperature control"),
        instrumentationActivities=[
            MeasuringProcessVariable(identifier=identifier, description=_text(identifier))
            for identifier in activities
        ],
    )


class TestInstrumentationSystemActivityNotEmpty:
    def test_a_system_holding_nothing_is_reported(self):
        system = _system()
        (issue,) = InstrumentationSystemActivityNotEmpty().validate(system)

        assert issue.applied_rule_id == RULE
        assert issue.level_of_recommendation is LevelOfRecommendation.MANDATORY
        assert issue.affected_component_ids == [system.id]
        assert (
            issue.short_description
            == "Instrumentation System Activity (TIC-101) holds no instrumentation activity"
        )
        # The remedy it gives.
        assert "Add an activity to it" in issue.long_description
        assert "or remove the system." in issue.long_description

    @pytest.mark.parametrize("activities", [("TI-101",), ("TI-101", "TC-101")])
    def test_a_system_holding_an_activity_is_not(self, activities):
        assert InstrumentationSystemActivityNotEmpty().validate(_system(*activities)) == []

    def test_it_is_mandatory_object_scoped_and_cites_the_specification(self):
        """The level follows from the source: a multiplicity the specification states, at the
        tag the generated classes are built from. Object-scoped, since a system composes its
        activities itself, so ``validate_objects`` on the system alone decides it."""
        rule = InstrumentationSystemActivityNotEmpty()

        assert rule.id == RULE
        assert rule.level_of_recommendation is LevelOfRecommendation.MANDATORY
        assert rule.scope is RuleScope.OBJECT
        assert rule.applies_to is InstrumentationSystemActivity
        assert "multiplicity 1..*" in rule.source
        assert "/-/blob/V2.0.1/src/model/Process/Process/Process.py" in rule.source

    def test_the_default_validator_runs_it(self):
        from pydexpi.pydexpi_classes import EngineeringModel

        empty, held = _system(), _system("TI-101")
        model = EngineeringModel(
            conceptualModel=ProcessModel(instrumentationSystemActivities=[empty, held])
        )
        reported = [issue for issue in validate(model) if issue.applied_rule_id == RULE]
        assert [issue.affected_component_ids for issue in reported] == [[empty.id]]

    def test_a_scoped_run_decides_it_for_the_system_alone(self):
        """OBJECT scope is a claim: the rule must be among those a scoped run checks, not
        among those it reports unchecked."""
        from pydexpi.validation.default_validator import validate_objects

        empty = _system()
        result = validate_objects([empty])

        assert [issue.applied_rule_id for issue in result.issues if issue.applied_rule_id == RULE]
        assert RULE not in {rule.id for rule in result.unchecked_rules}


def _load(path: Path):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if path.suffix == ".json":
            return load_json_file(path)
        return load_xml_with_report(path.read_bytes(), strict=False).model


#: Per file: how many activities each of its instrumentation systems holds, in model order.
CORPUS = {
    "co2": (CO2 / "CO2TerminalExample.xml", [2, 1, 1]),
    "co2-corrected": (CO2 / "CO2TerminalExample-corrected.xml", [2, 1, 1]),
    "te": (TE / "TennesseeEastman-vpd-enriched-corrected.xml", []),
    "bpmn": (DATA_DIR / "exports" / "bpmn2dexpi" / "process-model-dexpi.xml", []),
    "synthetic-xml": (DATA_DIR / "dexpi_2_0_1" / "synthetic_process.xml", [1]),
    "synthetic-json": (DATA_DIR / "dexpi_2_0_1" / "synthetic_process.json", [1]),
}


@pytest.mark.parametrize(("path", "held"), CORPUS.values(), ids=CORPUS.keys())
def test_no_corpus_system_is_empty(path, held):
    model = _load(path)
    systems = model.conceptualModel.instrumentationSystemActivities

    assert [len(system.instrumentationActivities) for system in systems] == held
    assert [issue for issue in validate(model) if issue.applied_rule_id == RULE] == []
