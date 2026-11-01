"""pydexpi_composition_fractions: a composition's fractions sum to their unit's full scale.

RECOMMENDED (physics, not the specification's type) and object-scoped. Its corpus pins say what
it finds: the Tennessee Eastman export labels fractions summing to 1 as Percent, and six of the
bpmn2dexpi export's twelve vectors -- whose values it rounds to three decimals -- miss 100 % by
0.001, which is a thousand times the tolerance.
"""

import warnings
from pathlib import Path

import pytest

from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Composition,
    PhysicalQuantity,
    PhysicalQuantityVector,
    QualifiedValue,
    RatioUnit,
    Undefined,
)
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.validation.engine import LevelOfRecommendation, RuleScope
from pydexpi.validation.rules.composition_fractions import CompositionFractions
from tests.conftest import DATA_DIR

RULE = CompositionFractions()
PROCESS = DATA_DIR / "dexpi_process_examples"
CO2 = PROCESS / "CO2 sequestration plant - Oslo"
TE = PROCESS / "Tennessee Eastman - Semantum export"
BPMN = DATA_DIR / "exports" / "bpmn2dexpi" / "process-model-dexpi.xml"


def _composition(*vectors, attribute="moleFractions") -> Composition:
    return Composition(
        id="C",
        **{
            attribute: [
                QualifiedValue(id=f"V{n}", value=vector) for n, vector in enumerate(vectors)
            ]
        },
    )


def _issues(path: Path) -> list:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = DexpiXmlSerializer(strict=False).load_from_string(path.read_text(encoding="utf-8"))
    return [
        issue
        for obj in get_all_instances_in_model(model)
        if isinstance(obj, Composition)
        for issue in RULE.validate(obj)
    ]


def test_a_recommended_object_scoped_rule():
    assert RULE.level_of_recommendation is LevelOfRecommendation.RECOMMENDED
    assert RULE.scope is RuleScope.OBJECT
    assert RULE.applies_to is Composition


@pytest.mark.parametrize("attribute", ["moleFractions", "massFractions"])
def test_one_issue_per_vector_off_its_full_scale(attribute):
    good = PhysicalQuantityVector(values=[0.5, 0.5], unit=RatioUnit.FRACTION)
    off = PhysicalQuantityVector(values=[0.5, 0.4], unit=RatioUnit.FRACTION)
    [issue] = RULE.validate(_composition(good, off, attribute=attribute))
    assert issue.affected_component_ids == ["C", "V1"]
    assert attribute in issue.short_description
    assert "sums to 0.9, not 1 (RatioUnit.Fraction)" in issue.long_description


def test_what_it_leaves_alone():
    """Undefined vectors, a wrong shape (the binding rule's), and the flows."""
    composition = Composition(
        id="C",
        moleFractions=[
            QualifiedValue(value=Undefined()),
            QualifiedValue(value=PhysicalQuantity(value=5.0, unit=RatioUnit.PERCENT)),
        ],
    )
    assert RULE.validate(composition) == []


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        # 46 values in ppm, 2 of them Undefined: the 44 known sum to 85.0 ppm, within 1e6.
        pytest.param(CO2 / "CO2TerminalExample.xml", 0, id="co2"),
        pytest.param(CO2 / "CO2TerminalExample-corrected.xml", 0, id="co2-corrected"),
        pytest.param(TE / "TennesseeEastman-vpd-enriched.xml", 1, id="te"),
        pytest.param(BPMN, 6, id="bpmn"),
    ],
)
def test_the_process_files(path, expected):
    assert len(_issues(path)) == expected


def test_te_labels_fractions_as_percent():
    """``Composition1``'s mole fractions sum to 1 and say Percent: the literal is named, never
    applied."""
    [issue] = _issues(TE / "TennesseeEastman-vpd-enriched.xml")
    assert issue.affected_component_ids[0] == "Composition1"
    assert "sums to 1, not 100 (RatioUnit.Percent)" in issue.long_description
    assert "full scale of RatioUnit.Fraction" in issue.long_description


def test_bpmn_rounds_its_fractions():
    """All twelve vectors read in full now; six sum to 100.001 or 99.999 %."""
    issues = _issues(BPMN)
    sums = sorted(issue.long_description.split(" sums to ")[1].split(",")[0] for issue in issues)
    assert sums == ["100.001"] * 5 + ["99.999"]
