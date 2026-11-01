"""Tests for physical-quantity number and unit formatting."""

import pytest

from pydexpi.exports import table_locale
from pydexpi.pydexpi_classes.core.physicalQuantities import (
    LengthUnit,
    PressureAbsoluteUnit,
    PressureGaugeUnit,
    RatioUnit,
    TemperatureUnit,
)
from pydexpi.toolkits import quantity_format


class TestFloatToStr:
    def test_whole_number_loses_its_decimal_point(self):
        assert quantity_format.float_to_str(60.0) == "60"

    def test_fraction_is_kept(self):
        assert quantity_format.float_to_str(60.5) == "60.5"

    def test_negative_zero_point_five(self):
        assert quantity_format.float_to_str(-0.5) == "-0.5"


class TestUnitSymbol:
    def test_mapped_literal(self):
        assert quantity_format.unit_symbol(LengthUnit.MILLIMETRE) == "mm"
        assert quantity_format.unit_symbol(TemperatureUnit.DEGREECELSIUS) == "°C"

    def test_pressure_reference_is_not_spelled_out_by_default(self):
        """The table export renders the bare symbol; that must not change."""
        assert quantity_format.unit_symbol(PressureGaugeUnit.BAR) == "bar"
        assert quantity_format.unit_symbol(PressureAbsoluteUnit.BAR) == "bar"

    def test_pressure_reference_can_be_spelled_out(self):
        """Gauge and absolute share a value string but not an enum class."""
        assert (
            quantity_format.unit_symbol(PressureGaugeUnit.BAR, qualify_pressure_reference=True)
            == "barg"
        )
        assert (
            quantity_format.unit_symbol(PressureAbsoluteUnit.BAR, qualify_pressure_reference=True)
            == "bara"
        )

    def test_qualifier_leaves_non_pressure_units_alone(self):
        assert (
            quantity_format.unit_symbol(LengthUnit.MILLIMETRE, qualify_pressure_reference=True)
            == "mm"
        )


class TestRatioUnit:
    """DEXPI 2.0.1's RatioUnit, PercentageUnit in 2.0 with ``Percent`` alone."""

    def test_symbols(self):
        assert {unit.value: quantity_format.unit_symbol(unit) for unit in RatioUnit} == {
            "Fraction": "",
            "PartsPerBillion": "ppb",
            "PartsPerMillion": "ppm",
            "PartsPerThousand": "‰",
            "Percent": "%",
        }

    def test_a_fraction_renders_as_the_bare_number(self):
        """A fraction has no symbol, so a value with it is the number alone, no trailing space."""
        symbol = quantity_format.unit_symbol(RatioUnit.FRACTION)
        assert quantity_format.value_with_symbol("0.25", symbol) == "0.25"
        assert quantity_format.value_with_symbol("25", "%") == "25 %"


def test_table_locale_re_exports_the_same_objects():
    """table_locale stays the export-facing home; it must not fork a copy."""
    assert table_locale.UNIT_SYMBOLS is quantity_format.UNIT_SYMBOLS
    assert table_locale.unit_symbol is quantity_format.unit_symbol
    assert table_locale.float_to_str is quantity_format.float_to_str


class TestNumberWithDecimals:
    @pytest.mark.parametrize(
        ("value", "decimals", "expected"),
        [
            (2.675, 2, "2.68"),
            (12.5, 2, "12.50"),
            (3, 0, "3"),
            (2.5, 0, "3"),
            (-2.5, 0, "-3"),
            (-0.001, 2, "0.00"),
            (1e20, 1, "100000000000000000000.0"),
            (1e20, 10, "100000000000000000000.0000000000"),
            (1e28, 0, "10000000000000000000000000000"),
            (9.5e27, 0, "9500000000000000000000000000"),
            (1e300, 2, "1" + "0" * 300 + ".00"),
            (60.0, None, "60"),
            (float("nan"), 2, "nan"),
            (float("inf"), 2, "inf"),
        ],
    )
    def test_rounds_half_away_from_zero_from_what_the_number_reads_as(
        self, value, decimals, expected
    ):
        assert quantity_format.number_with_decimals(value, decimals) == expected

    def test_negative_decimals_are_refused(self):
        with pytest.raises(ValueError, match="-1 decimals"):
            quantity_format.number_with_decimals(1.0, -1)
