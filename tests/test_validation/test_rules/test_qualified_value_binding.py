"""pydexpi_qualified_value_binding: a value fits the binding of the property that holds it.

MANDATORY, object-scoped, and deliberately narrow: a missing or unrecognised unit is rejected on
construction (no rule reports it; VAL-007 was closed unmerged), fraction sums are
pydexpi_composition_fractions'. Its corpus pins say what it
finds in the files we have: nothing in any P&ID, and three gauge pressures where the Tennessee
Eastman export's process steps are bound to absolute ones.
"""

import warnings
from pathlib import Path

import pytest

from pydexpi.loaders.public import load_xml_file
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Composition,
    Compressing,
    EngineeringModel,
    MaterialState,
    MaterialStateType,
    MeasuringProcessVariable,
    PhysicalQuantity,
    PhysicalQuantityVector,
    PressureAbsoluteUnit,
    PressureGaugeUnit,
    ProcessModel,
    ProcessStep,
    QualifiedValue,
    RatioUnit,
    Undefined,
)
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.validation.default_validator import validate
from pydexpi.validation.engine import LevelOfRecommendation, RuleScope
from pydexpi.validation.rules.qualified_value_binding import QualifiedValueBinding
from tests.conftest import DATA_DIR

RULE = QualifiedValueBinding()
PROCESS = DATA_DIR / "dexpi_process_examples"
CO2 = PROCESS / "CO2 sequestration plant - Oslo"
TE = PROCESS / "Tennessee Eastman - Semantum export"
BPMN = DATA_DIR / "exports" / "bpmn2dexpi" / "process-model-dexpi.xml"
PIDS = [
    *sorted((DATA_DIR / "dexpi_training_test_cases").glob("*.xml")),
    DATA_DIR / "reference_pid.xml",
    *sorted((DATA_DIR / "exports" / "xvisual").glob("*.xml")),
]


def _issues(model) -> list:
    return [issue for obj in get_all_instances_in_model(model) for issue in RULE.validate(obj)]


def _load(path: Path, strict: bool):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return DexpiXmlSerializer(strict=strict).load_from_string(path.read_text(encoding="utf-8"))


def test_a_mandatory_object_scoped_rule():
    assert RULE.level_of_recommendation is LevelOfRecommendation.MANDATORY
    assert RULE.scope is RuleScope.OBJECT
    # A missing or unrecognised unit is said to be left to construction, not to a rule that
    # does not exist (VAL-007 was closed unmerged).
    for text in (RULE.source, RULE.description):
        assert "not reported by this rule" in text and "construction" in text
        assert "VAL-007" not in text


class TestWhatItReports:
    def test_a_vector_where_a_scalar_is_bound(self):
        flow = QualifiedValue(
            id="Flow", value=PhysicalQuantityVector(values=[1.0], unit=RatioUnit.PERCENT)
        )
        composition = Composition(id="C", moleFlow=[flow])
        [issue] = RULE.validate(composition)
        assert issue.affected_component_ids == ["C", "Flow"]
        assert "moleFlow" in issue.short_description
        assert "PhysicalQuantity[MoleFlowRateUnit]" in issue.long_description

    def test_a_gauge_pressure_where_absolute_is_bound(self):
        step = ProcessStep.model_construct(
            id="Step",
            pressure=[
                QualifiedValue(
                    id="P", value=PhysicalQuantity(value=1.0, unit=PressureGaugeUnit.BAR)
                )
            ],
        )
        [issue] = RULE.validate(step)
        assert "(its unit)" in issue.short_description
        assert "PressureGaugeUnit.Bar" in issue.long_description

    def test_a_double_where_an_integer_is_bound(self):
        stages = Compressing.model_construct(
            id="K", numberOfStages=[QualifiedValue(id="N", value=3.0)]
        )
        [issue] = RULE.validate(stages)
        assert issue.affected_component_ids == ["K", "N"]

    def test_the_referenced_value_of_a_reference_binding(self):
        measured = MeasuringProcessVariable.model_construct(
            id="M", measuredVariableReference=QualifiedValue(id="V", value=2.0)
        )
        [issue] = RULE.validate(measured)
        assert issue.affected_component_ids == ["M", "V"]

    def test_what_fits_is_clean(self):
        step = ProcessStep.model_construct(
            id="Step",
            pressure=[
                QualifiedValue(value=PhysicalQuantity(value=1.0, unit=PressureAbsoluteUnit.BAR)),
                QualifiedValue(value=Undefined()),
            ],
        )
        assert RULE.validate(step) == []

    def test_it_does_not_report_what_other_rules_do(self):
        """Missing or unknown units (rejected on construction), and the fraction rule's sums."""
        step = ProcessStep.model_construct(
            id="Step",
            pressure=[
                QualifiedValue(value=PhysicalQuantity.model_construct(value=1.0)),
                QualifiedValue(value=PhysicalQuantity.model_construct(value=1.0, unit="Bar")),
            ],
        )
        off = QualifiedValue(
            value=PhysicalQuantityVector(values=[10.0, 10.0], unit=RatioUnit.PERCENT)
        )
        assert RULE.validate(step) == []
        assert RULE.validate(Composition(id="C", moleFractions=[off])) == []

    def test_it_runs_in_the_default_validator(self):
        flow = QualifiedValue(
            id="Flow", value=PhysicalQuantityVector(values=[1.0], unit=RatioUnit.PERCENT)
        )
        state = MaterialState.model_construct(
            id="S",
            phases=[],
            state=MaterialStateType.model_construct(
                id="T", composition=Composition(id="C", moleFlow=[flow])
            ),
        )
        model = EngineeringModel(conceptualModel=ProcessModel(materialStates=[state]))
        [issue] = [i for i in validate(model) if i.applied_rule_id == RULE.id]
        assert issue.level_of_recommendation is LevelOfRecommendation.MANDATORY
        assert issue.affected_component_ids == ["C", "Flow"]


@pytest.mark.parametrize("path", PIDS, ids=lambda path: path.stem)
def test_no_pid_reports_anything(path):
    """Every P&ID in the corpus: the 35 training cases, the reference P&ID, the vendor exports."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = load_xml_file(path)
    assert _issues(model) == []


@pytest.mark.parametrize(
    ("path", "strict", "expected"),
    [
        pytest.param(CO2 / "CO2TerminalExample.xml", False, 0, id="co2"),
        pytest.param(CO2 / "CO2TerminalExample-corrected.xml", False, 0, id="co2-corrected"),
        pytest.param(BPMN, False, 0, id="bpmn"),
        pytest.param(BPMN, True, 0, id="bpmn-strict"),
        # Three process steps carry PressureGaugeUnit.Kilopascal on `pressure`, which DEXPI binds
        # to PressureAbsoluteUnit. TE is refused under strict.
        pytest.param(TE / "TennesseeEastman-vpd-enriched.xml", False, 3, id="te"),
        pytest.param(TE / "TennesseeEastman-vpd-enriched-corrected.xml", False, 3, id="te-corr"),
    ],
)
def test_the_process_files(path, strict, expected):
    issues = _issues(_load(path, strict))
    assert len(issues) == expected
    for issue in issues:
        assert "pressure is bound to PressureAbsoluteUnit" in issue.long_description
        assert "PressureGaugeUnit.Kilopascal" in issue.long_description
