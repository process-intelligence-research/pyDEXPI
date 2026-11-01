"""Tests for the enum-value and attribute-name labels."""

import inspect
import re
import subprocess
import sys
from enum import Enum

import pytest

import pydexpi.pydexpi_classes.pydexpi_classes as generated
from pydexpi.exports.table_export import format_string
from pydexpi.exports.table_locale import LABELS
from pydexpi.pydexpi_classes.core.physicalQuantities import (
    PressureAbsoluteUnit,
    PressureGaugeUnit,
    RatioUnit,
    TemperatureUnit,
    VolumeFlowRateUnit,
)
from pydexpi.pydexpi_classes.pydexpi_classes import (
    ConfidentialityClassification,
    FailActionClassification,
    GmpRelevanceClassification,
    MeasuredQuantity,
    NominalDiameterStandardClassification,
    NominalPressureStandardClassification,
    PhysicalQuantityUnit,
)
from pydexpi.toolkits.base_model_utils import get_data_attributes_from_class
from pydexpi.toolkits.display_labels import (
    ATTRIBUTE_LABEL_OVERRIDES,
    ENUM_VALUE_LABEL_OVERRIDES,
    attribute_label,
    enum_value_label,
    humanize_attribute_name,
)
from pydexpi.toolkits.quantity_format import unit_symbol


def _generated_enums() -> list[type[Enum]]:
    """Every enum the generated classes declare."""
    return [
        cls
        for _, cls in inspect.getmembers(generated, inspect.isclass)
        if issubclass(cls, Enum) and cls.__module__ == generated.__name__
    ]


def _unit_members() -> list[Enum]:
    return [m for cls in _generated_enums() if issubclass(cls, PhysicalQuantityUnit) for m in cls]


def _value_members() -> list[Enum]:
    return [
        m for cls in _generated_enums() if not issubclass(cls, PhysicalQuantityUnit) for m in cls
    ]


def _data_attribute_names() -> set[str]:
    """Every data attribute name the generated classes declare."""
    names: set[str] = set()
    for _, cls in inspect.getmembers(generated, inspect.isclass):
        if issubclass(cls, generated.PyDexpiBaseModel | generated.PyDexpiDataTypeBaseModel):
            names |= get_data_attributes_from_class(cls)
    return names


class TestEnumValueLabelUnits:
    """Units are labelled with their symbol, the pressure reference spelled out."""

    def test_temperature(self):
        assert enum_value_label(TemperatureUnit.DEGREECELSIUS) == "°C"

    def test_volume_flow_rate(self):
        assert enum_value_label(VolumeFlowRateUnit.METRECUBEDPERHOUR) == "m³/h"

    def test_gauge_and_absolute_pressure_differ(self):
        """The two share the value ``"Bar"`` and compare equal as strings; the cache must not
        hand one the other's label, whichever is asked first."""
        assert PressureGaugeUnit.BAR == PressureAbsoluteUnit.BAR
        assert enum_value_label(PressureGaugeUnit.BAR) == "barg"
        assert enum_value_label(PressureAbsoluteUnit.BAR) == "bara"
        assert enum_value_label(PressureGaugeUnit.BAR) == "barg"

    @pytest.mark.parametrize("unit", _unit_members(), ids=str)
    def test_every_unit_is_its_qualified_symbol(self, unit):
        """No second unit table: every unit label with a symbol is exactly ``unit_symbol``."""
        symbol = unit_symbol(unit, qualify_pressure_reference=True)
        if symbol:
            assert enum_value_label(unit) == symbol

    @pytest.mark.parametrize("unit", _unit_members(), ids=str)
    def test_every_unit_label_says_something(self, unit):
        """A label stands alone, so unlike a symbol beside a value it is never empty."""
        assert enum_value_label(unit).strip()

    def test_a_unit_without_a_symbol_is_labelled_by_name(self):
        """``RatioUnit.Fraction`` (DEXPI 2.0.1) has no symbol: a value renders bare, the
        unit's label is its name."""
        assert unit_symbol(RatioUnit.FRACTION) == ""
        assert enum_value_label(RatioUnit.FRACTION) == "Fraction"


class TestEnumValueLabelValues:
    """Other enum values are sentence-cased."""

    @pytest.mark.parametrize(
        ("member", "label"),
        [
            (FailActionClassification.FAILCLOSE, "Fail close"),
            (FailActionClassification.FAILRETAINPOSITION, "Fail retain position"),
            (
                ConfidentialityClassification.NONCONFIDENTIALINFORMATION,
                "Non-confidential information",
            ),
            (GmpRelevanceClassification.GMPRELEVANTFUNCTION, "GMP relevant function"),
            (GmpRelevanceClassification.NONGMPRELEVANTFUNCTION, "Non-GMP relevant function"),
            (MeasuredQuantity.PRESSUREDIFFERENCE, "Pressure difference"),
            (MeasuredQuantity.AUDIOVISUAL, "Audiovisual"),
            (NominalDiameterStandardClassification.DIN2448OBJECTDN100, "DIN 2448 DN 100"),
            (NominalDiameterStandardClassification.ISO6708OBJECTDN1000, "ISO 6708 DN 1000"),
            (NominalDiameterStandardClassification.NPS2ARTEFACT, "NPS 2"),
            (NominalDiameterStandardClassification.NPS1_1_PER_2ARTEFACT, "NPS 1 1/2"),
            (NominalDiameterStandardClassification.NPS3_PER_4ARTEFACT, "NPS 3/4"),
            (NominalPressureStandardClassification.CLASS150LBSARTEFACT, "Class 150 lbs"),
            (NominalPressureStandardClassification.CLASS1000KPAARTEFACT, "Class 1000 kPa"),
            (NominalPressureStandardClassification.CLASS16BARARTEFACT, "Class 16 bar"),
            (NominalPressureStandardClassification.EN1333PN16ARTEFACT, "EN 1333 PN 16"),
            (NominalPressureStandardClassification.EN1333PN2_COMMA_5ARTEFACT, "EN 1333 PN 2.5"),
        ],
        ids=str,
    )
    def test_label(self, member, label):
        assert enum_value_label(member) == label

    @pytest.mark.parametrize("member", _value_members(), ids=str)
    def test_every_value_reads_as_a_sentence(self, member):
        """A regenerated enum with a new encoding or acronym turns this red rather than showing
        an underscore or a lowercase first letter to a user."""
        label = enum_value_label(member)
        assert label
        assert label == label.strip()
        assert "  " not in label
        assert "_" not in label
        assert label[0].isupper() or label[0].isdigit()

    @pytest.mark.parametrize(
        "enum_class", [NominalDiameterStandardClassification, NominalPressureStandardClassification]
    )
    def test_designations_drop_modelling_words(self, enum_class):
        for member in enum_class:
            assert not re.search(r"\b(Object|Artefact|object|artefact)\b", enum_value_label(member))

    def test_overrides_name_real_members(self):
        for enum_class, value in ENUM_VALUE_LABEL_OVERRIDES:
            assert value in {m.value for m in enum_class}

    def test_non_dexpi_enum(self):
        """An enum with non-string values is labelled from its member name."""

        class Mode(Enum):
            FAST_START = 1

        assert enum_value_label(Mode.FAST_START) == "Fast start"

    def test_rejects_non_enum(self):
        with pytest.raises(TypeError, match="enum member"):
            enum_value_label("FailClose")  # type: ignore[arg-type]


class TestAttributeLabel:
    """Attribute names are sentence-cased, with a few curated overrides."""

    @pytest.mark.parametrize(
        ("name", "label"),
        [
            ("designPressure", "Design pressure"),
            ("nominalDiameterRepresentation", "Nominal diameter representation"),
            ("tagName", "Tag name"),
            ("pipingComponentName", "Component name"),
            ("pipingComponentNumber", "Component number"),
            ("caseUID", "Case UID"),
            ("chEBI_identifier", "ChEBI identifier"),
            ("referenceDataURI", "Reference data URI"),
        ],
    )
    def test_label(self, name, label):
        assert attribute_label(name) == label

    def test_overrides_name_real_attributes(self):
        """A regeneration that renames an attribute must not leave a dead override behind."""
        assert set(ATTRIBUTE_LABEL_OVERRIDES) <= _data_attribute_names()

    def test_every_attribute_reads_as_a_sentence(self):
        """No split acronyms ("Case u i d") and no underscores for any generated attribute."""
        for name in sorted(_data_attribute_names()):
            label = attribute_label(name)
            assert label[0].isupper(), name
            assert "_" not in label, name
            assert not re.search(r"\b[a-z] [a-z]\b", label), (name, label)


class TestHumanizeAttributeName:
    """The override-free casing is the table export's header casing."""

    def test_format_string_delegates(self):
        for name in sorted(_data_attribute_names()):
            assert format_string(name) == humanize_attribute_name(name)

    def test_overrides_do_not_reach_the_table_export(self):
        """Table headers are translation keys: the override applies to attribute_label only."""
        assert format_string("pipingComponentName") == "Piping component name"
        assert "Piping component name" in LABELS["de"]

    def test_acronyms_are_lowercased(self):
        """The historical header casing, which the translation keys are built on."""
        assert humanize_attribute_name("caseUID") == "Case u i d"

    def test_empty(self):
        assert humanize_attribute_name("") == ""


def test_public_exports():
    import pydexpi

    assert pydexpi.enum_value_label is enum_value_label
    assert pydexpi.attribute_label is attribute_label


def test_does_not_import_the_exports_package():
    """The labels are for model-level code; pydexpi.exports pulls in pandas."""
    code = (
        "import sys\n"
        "import pydexpi.toolkits.display_labels\n"
        "assert 'pydexpi.exports' not in sys.modules\n"
        "assert 'pandas' not in sys.modules\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True, timeout=120)
