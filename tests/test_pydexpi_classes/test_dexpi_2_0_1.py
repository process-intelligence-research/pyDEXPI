"""The generated classes are DEXPI 2.0.1, attributed, and deviate only where declared.

pyDEXPI-builder generates them from the DEXPI 2.0.1 release (AGENTS.md, *Generated classes*).
These tests pin what a regeneration must keep: the version the classes say they are, the
attribution the CC BY 4.0 licence of the specification requires, and the three declared
deviations, which ``NOTICE`` lists for the distribution and has to keep listing.
"""

import inspect
from enum import Enum
from pathlib import Path

import pytest

import pydexpi
from pydexpi.pydexpi_classes import _spec_info, pydexpi_classes
from pydexpi.pydexpi_classes.pydexpi_classes import (
    ListOfMaterialComponents,
    PhysicalQuantity,
    PhysicalQuantityVector,
    Port,
    QualifiedValue,
    Undefined,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

#: Every class and enumeration the generated module defines, the base models it imports aside.
GENERATED = [
    cls
    for cls in vars(pydexpi_classes).values()
    if inspect.isclass(cls) and cls.__module__ == pydexpi_classes.__name__
]


def _extra(cls: type, field: str) -> dict:
    return cls.model_fields[field].json_schema_extra or {}


def test_the_classes_are_dexpi_2_0_1():
    assert _spec_info.DEXPI_SPEC_VERSION == pydexpi.DEXPI_SPEC_VERSION == "2.0.1"
    assert _spec_info.MODEL_URIS == {
        "Core": "https://data.dexpi.org/models/2.0.1/Core.xml",
        "Plant": "https://data.dexpi.org/models/2.0.1/Plant.xml",
        "Process": "https://data.dexpi.org/models/2.0.1/Process.xml",
    }


def test_594_classes_and_enumerations():
    """The count the builder's inventory reports for DEXPI 2.0.1 (584 for 2.0)."""
    enums = [cls for cls in GENERATED if issubclass(cls, Enum)]
    assert (len(GENERATED), len(enums)) == (594, 92)


@pytest.mark.parametrize("module", [pydexpi_classes, _spec_info, pydexpi.pydexpi_classes])
def test_the_generated_modules_carry_the_attribution(module):
    """CC BY 4.0 requires the source, the licence and an indication of the changes."""
    doc = " ".join((module.__doc__ or "").split())
    assert "DEXPI Specification 2.0.1, (c) 2026 DEXPI (DEXPI e.V.)" in doc
    assert "CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)" in doc
    assert "https://gitlab.com/dexpi/Specification/-/releases/V2.0.1" in doc
    assert "QV-VALUE-UNION, PORT-SUBREFERENCE, COMPONENT-ORDER" in doc


def test_notice_names_every_deviation_the_classes_carry():
    """The distribution's attribution lists the changes; a new deviation must reach it."""
    deviations = {
        _extra(cls, field)["spec_deviation"]
        for cls in GENERATED
        if not issubclass(cls, Enum)
        for field in cls.model_fields
        if "spec_deviation" in _extra(cls, field)
    }
    assert deviations == {"QV-VALUE-UNION", "PORT-SUBREFERENCE", "COMPONENT-ORDER"}

    notice = (REPO_ROOT / "NOTICE").read_text(encoding="utf-8")
    assert "DEXPI Specification 2.0.1, (c) 2026 DEXPI (DEXPI e.V.)" in notice
    for deviation in deviations:
        assert deviation in notice


class TestDeclaredDeviations:
    def test_qualified_value_takes_every_bound_value_type(self):
        """QV-VALUE-UNION: vectors, integers and Undefined, and still required."""
        field = QualifiedValue.model_fields["value"]
        assert field.is_required()
        assert _extra(QualifiedValue, "value")["spec_deviation"] == "QV-VALUE-UNION"
        for value in (
            1.5,
            3,
            Undefined(),
            PhysicalQuantity(value=1.0, unit="PressureGaugeUnit.Bar"),
            PhysicalQuantityVector(values=[0.25, 0.75], unit="RatioUnit.Fraction"),
        ):
            assert QualifiedValue(value=value).value == value

    def test_an_integer_stays_an_integer(self):
        """Compressing.numberOfStages is bound to Integer; it must not come back a float."""
        assert type(QualifiedValue(value=3).value) is int

    def test_port_sub_reference_is_a_reference(self):
        """PORT-SUBREFERENCE: a delegated port is owned by its own step's ports."""
        extra = _extra(Port, "subReference")
        assert extra["attribute_category"] == "reference"
        assert extra["spec_deviation"] == "PORT-SUBREFERENCE"
        assert _extra(Port, "superReference")["attribute_category"] == "reference"

    def test_material_components_are_ordered(self):
        """COMPONENT-ORDER: a Composition's fraction vectors are indexed by this order."""
        extra = _extra(ListOfMaterialComponents, "component")
        assert extra["is_ordered"] is True
        assert extra["spec_deviation"] == "COMPONENT-ORDER"


def _material_model():
    """A DEXPI 2.0.1 material state: its type composed, the composition composed in that."""
    composition = pydexpi_classes.Composition(
        moleFractions=[
            QualifiedValue(
                value=PhysicalQuantityVector(values=[0.25, 0.75], unit="RatioUnit.Fraction")
            )
        ],
        massFlow=[QualifiedValue(value=Undefined())],
    )
    state_type = pydexpi_classes.MaterialStateType(
        description=pydexpi_classes.MultiLanguageString(),
        identifier="MST-1",
        label="Feed",
        composition=composition,
    )
    state = pydexpi_classes.MaterialState(
        description="Feed", identifier="MS-1", label="Feed", state=state_type
    )
    compressing = pydexpi_classes.Compressing(
        identifier="C-1",
        method=next(iter(pydexpi_classes.CompressionMethod)),
        numberOfStages=[QualifiedValue(value=3)],
    )
    return pydexpi_classes.EngineeringModel(
        conceptualModel=pydexpi_classes.ProcessModel(
            materialStates=[state], processSteps=[compressing]
        )
    )


@pytest.mark.parametrize("serializer_name", ["DexpiXmlSerializer", "JsonSerializer"])
def test_a_2_0_1_material_state_round_trips(serializer_name):
    """What 2.0 could not hold -- a nested composition, a fraction vector, an integer and an
    Undefined value -- survives both formats with nothing reported."""
    from pydexpi.loaders.json_serializer import JsonSerializer
    from pydexpi.loaders.xml_serializer import DexpiXmlSerializer

    serializer = {"DexpiXmlSerializer": DexpiXmlSerializer, "JsonSerializer": JsonSerializer}[
        serializer_name
    ]()
    loaded = serializer.load_from_string(serializer.export_to_string(_material_model()))
    assert serializer.get_loading_errors() == []

    model = loaded.conceptualModel
    composition = model.materialStates[0].state.composition
    fractions = composition.moleFractions[0].value
    assert isinstance(fractions, PhysicalQuantityVector)
    assert fractions.values == [0.25, 0.75]
    assert fractions.unit is pydexpi_classes.RatioUnit.FRACTION
    assert isinstance(composition.massFlow[0].value, Undefined)
    stages = model.processSteps[0].numberOfStages[0].value
    assert (type(stages), stages) == (int, 3)
