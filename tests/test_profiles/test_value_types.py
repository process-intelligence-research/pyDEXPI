"""The checks of one value against what a profile's property holds."""

from datetime import datetime

import pytest

from pydexpi.profiles.value_types import (
    BuiltinType,
    DataTypeValue,
    EnumerationValue,
    UndefinedValue,
    UnionValue,
    ValueMismatch,
)
from pydexpi.pydexpi_classes.pydexpi_classes import (
    FailActionClassification,
    LengthUnit,
    MultiLanguageString,
    PhysicalQuantity,
    Undefined,
)

NOW = datetime(2026, 12, 7, 12, 0)


@pytest.mark.parametrize(
    ("name", "good", "bad"),
    [
        ("String", "text", 1),
        ("AnyURI", "https://example.org", None),
        ("Boolean", True, 1),
        ("DateTime", NOW, "2026-12-07"),
        ("Integer", 3, True),
        ("Integer", -3, 3.0),
        ("UnsignedByte", 255, 256),
        ("UnsignedByte", 0, -1),
        ("Double", 1.5, "1.5"),
        ("Double", 2, False),
        ("Double", -0.5, float("nan")),
        ("Double", 1e308, float("inf")),
        # A StrEnum member is a str, but not the text it would be stored and digested as.
        ("String", "Millimetre", LengthUnit.MILLIMETRE),
        ("AnyURI", "https://example.org", LengthUnit.MILLIMETRE),
    ],
)
def test_builtin_types(name, good, bad):
    kind = BuiltinType(name)
    accepted = kind.accept(good)
    assert accepted == good and type(accepted) is (float if name == "Double" else type(good))
    with pytest.raises(ValueMismatch, match=f"{kind.describe()} is expected"):
        kind.accept(bad)


def test_undefined_and_data_types():
    assert UndefinedValue().accept(Undefined()) == Undefined()
    with pytest.raises(ValueMismatch, match=r"Undefined\(\) is expected"):
        UndefinedValue().accept(None)
    text = DataTypeValue(MultiLanguageString)
    assert text.describe() == "a MultiLanguageString"
    with pytest.raises(ValueMismatch, match="a MultiLanguageString is expected, not 'x'"):
        text.accept("x")
    length = DataTypeValue(PhysicalQuantity, LengthUnit)
    assert length.accept(PhysicalQuantity(value=1.0, unit=LengthUnit.METRE)).value == 1.0


def test_a_standard_enumeration_takes_its_members_and_their_dexpi_literals():
    kind = EnumerationValue(FailActionClassification)
    assert kind.accept("FailOpen") is FailActionClassification.FAILOPEN
    assert kind.accept(FailActionClassification.FAILCLOSE) is FailActionClassification.FAILCLOSE
    with pytest.raises(ValueMismatch, match="Did you mean 'FailOpen'"):
        kind.accept("FailOpn")
    with pytest.raises(ValueMismatch, match="a FailActionClassification member is expected"):
        kind.accept(LengthUnit.METRE)


def test_a_union_reports_the_member_a_value_nearly_fits():
    kind = UnionValue((UndefinedValue(), EnumerationValue(FailActionClassification)))
    with pytest.raises(ValueMismatch, match="'FailOpn' is no literal") as raised:
        kind.accept("FailOpn")
    assert raised.value.near
    with pytest.raises(ValueMismatch, match="Undefined\\(\\) or a FailActionClassification"):
        kind.accept(3)
