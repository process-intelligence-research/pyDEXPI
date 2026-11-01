"""pydexpi_composition_fraction_vector_lengths: one composition, one length.

RECOMMENDED and object-scoped: the fraction vectors of one composition are read against the same
list of components, so two of different lengths cannot both be right, and no template is needed
to see it. Its corpus pins say it finds nothing: no file holds a composition with a mass and a
mole vector, or two vectors under one property, so the measurement is that every composition
holds exactly one fraction vector (see ``test_the_process_files``).
"""

import warnings
from pathlib import Path

import pytest

from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Composition,
    PhysicalQuantityVector,
    QualifiedValue,
    RatioUnit,
    Undefined,
)
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.toolkits.process_materials import fraction_lengths
from pydexpi.validation.default_validator import validate
from pydexpi.validation.engine import LevelOfRecommendation, RuleScope
from pydexpi.validation.rules import CompositionFractionVectorLengths
from tests.conftest import DATA_DIR

RULE = CompositionFractionVectorLengths()
PROCESS = DATA_DIR / "dexpi_process_examples"
CO2 = PROCESS / "CO2 sequestration plant - Oslo"
TE = PROCESS / "Tennessee Eastman - Semantum export"
BPMN = DATA_DIR / "exports" / "bpmn2dexpi" / "process-model-dexpi.xml"
SYNTHETIC = DATA_DIR / "dexpi_2_0_1" / "synthetic_process.xml"


def _vector(*values) -> PhysicalQuantityVector:
    return PhysicalQuantityVector(values=list(values), unit=RatioUnit.PERCENT)


def _composition(mass=(), mole=()) -> Composition:
    return Composition(
        id="C",
        massFractions=[QualifiedValue(id=f"M{n}", value=value) for n, value in enumerate(mass)],
        moleFractions=[QualifiedValue(id=f"X{n}", value=value) for n, value in enumerate(mole)],
    )


def _compositions(path: Path) -> list[Composition]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = DexpiXmlSerializer(strict=False).load_from_string(path.read_text(encoding="utf-8"))
    return [obj for obj in get_all_instances_in_model(model) if isinstance(obj, Composition)]


def test_a_recommended_object_scoped_rule():
    assert RULE.level_of_recommendation is LevelOfRecommendation.RECOMMENDED
    assert RULE.scope is RuleScope.OBJECT
    assert RULE.applies_to is Composition
    assert RULE.source


def test_a_mass_and_a_mole_vector_of_different_lengths():
    """The composition of the issue: 2 mass fractions, 3 mole fractions, and no template."""
    composition = _composition(mass=[_vector(40, 60)], mole=[_vector(20, 30, 50)])

    (issue,) = RULE.validate(composition)

    assert issue.affected_component_ids == ["C", "M0", "X0"]
    assert issue.level_of_recommendation is LevelOfRecommendation.RECOMMENDED
    assert (
        "massFractions[0] has 2 values and moleFractions[0] has 3 values" in issue.long_description
    )
    assert "read against the same list of components" in issue.long_description


def test_two_vectors_under_one_property_count_too():
    """A property may hold several values -- one per case, say -- and each is read against the
    same list as the others."""
    composition = _composition(mole=[_vector(50, 50), _vector(20, 30, 50)])

    (issue,) = RULE.validate(composition)

    assert issue.affected_component_ids == ["C", "X0", "X1"]
    assert "moleFractions[0] has 2 values and moleFractions[1] has 3 values" in (
        issue.long_description
    )


@pytest.mark.parametrize(
    "composition",
    [
        _composition(),
        _composition(mole=[_vector(50, 50)]),
        _composition(mass=[_vector(40, 60)], mole=[_vector(20, 80)]),
        # A value that is no vector has no length: nothing to compare it with.
        _composition(mass=[_vector(40, 60)], mole=[Undefined()]),
        # Every value of a vector counts, a fraction not known among them.
        _composition(mass=[_vector(40, 60)], mole=[_vector(20, Undefined())]),
    ],
    ids=["empty", "one-vector", "equal", "undefined-value", "undefined-entry"],
)
def test_what_it_leaves_alone(composition):
    assert RULE.validate(composition) == []


def test_it_runs_with_the_default_validator_and_needs_no_template():
    """Reported on a state no stream pairs with a template, where
    ``pydexpi_process_fraction_vector_length`` has nothing to count against."""
    from pydexpi.pydexpi_classes.pydexpi_classes import (
        EngineeringModel,
        MaterialState,
        MaterialStateType,
        MultiLanguageString,
        ProcessModel,
    )

    composition = _composition(mass=[_vector(40, 60)], mole=[_vector(20, 30, 50)])
    state = MaterialState(
        identifier="MS-1",
        label="MS-1",
        description="MS-1",
        state=MaterialStateType(
            identifier="Overall",
            label="Overall",
            description=MultiLanguageString(),
            composition=composition,
        ),
    )
    model = EngineeringModel(conceptualModel=ProcessModel(materialStates=[state]))

    found = {issue.applied_rule_id for issue in validate(model)}

    assert RULE.id in found
    assert "pydexpi_process_fraction_vector_length" not in found


@pytest.mark.parametrize(
    ("path", "compositions"),
    [
        pytest.param(CO2 / "CO2TerminalExample.xml", 1, id="co2"),
        pytest.param(CO2 / "CO2TerminalExample-corrected.xml", 1, id="co2-corrected"),
        pytest.param(TE / "TennesseeEastman-vpd-enriched.xml", 1, id="te"),
        pytest.param(BPMN, 12, id="bpmn"),
        pytest.param(SYNTHETIC, 3, id="synthetic"),
    ],
)
def test_the_process_files(path, compositions):
    """Nothing to report, and why: every composition of the corpus holds one fraction vector --
    mole fractions in the exports, mass fractions in the synthetic fixture -- never two."""
    found = _compositions(path)

    assert len(found) == compositions
    assert [len(fraction_lengths(composition)) for composition in found] == [1] * compositions
    assert [issue for composition in found for issue in RULE.validate(composition)] == []
