"""Tests for the table export translation tables and unit symbols."""

import pytest

from pydexpi.exports import table_locale
from pydexpi.pydexpi_classes.core.physicalQuantities import PhysicalQuantityUnit


def all_unit_enums() -> list[type[PhysicalQuantityUnit]]:
    """Collect every generated unit enum via a recursive subclass walk."""
    found = []
    stack = [PhysicalQuantityUnit]
    while stack:
        cls = stack.pop()
        found.append(cls)
        stack.extend(cls.__subclasses__())
    return found


class TestNormalizeLanguage:
    def test_primary_subtags(self):
        for language in table_locale.SUPPORTED_LANGUAGES:
            assert table_locale.normalize_language(language) == language

    def test_region_tags_reduce_to_primary(self):
        assert table_locale.normalize_language("de-AT") == "de"
        assert table_locale.normalize_language("nl_NL") == "nl"
        assert table_locale.normalize_language("EN-US") == "en"

    def test_unsupported_language_raises(self):
        with pytest.raises(ValueError, match="Unsupported language"):
            table_locale.normalize_language("fr")


class TestLabelTables:
    def test_same_key_set_across_languages(self):
        """Every non-English language must curate exactly the same labels."""
        key_sets = {lang: set(labels) for lang, labels in table_locale.LABELS.items()}
        reference_lang, reference = next(iter(key_sets.items()))
        for lang, keys in key_sets.items():
            assert keys == reference, f"LABELS[{lang!r}] differs from LABELS[{reference_lang!r}]"

    def test_all_non_english_languages_present(self):
        expected = set(table_locale.SUPPORTED_LANGUAGES) - {"en"}
        assert set(table_locale.LABELS) == expected

    def test_translate_label_english_is_identity(self):
        assert table_locale.translate_label("Tag", "en") == "Tag"
        assert table_locale.translate_label("Anything at all", "en") == "Anything at all"

    def test_translate_label_curated(self):
        assert table_locale.translate_label("Nominal diameter", "de") == "Nennweite"
        assert table_locale.translate_label("Design pressure", "nl") == "Ontwerpdruk"
        assert table_locale.translate_label("Tag", "zh") == "位号"

    def test_translate_label_uncurated_falls_back_to_english(self):
        assert table_locale.translate_label("Chamber 1, Nominal diameter", "de") == (
            "Chamber 1, Nominal diameter"
        )

    def test_translations_are_non_empty(self):
        for lang, labels in table_locale.LABELS.items():
            for key, value in labels.items():
                assert value.strip(), f"LABELS[{lang!r}][{key!r}] is empty"


class TestSheetNames:
    def test_all_languages_and_list_types_covered(self):
        list_types = {"equipment", "line", "instrument", "piping component", "valve"}
        assert set(table_locale.SHEET_NAMES) == set(table_locale.SUPPORTED_LANGUAGES)
        for lang, names in table_locale.SHEET_NAMES.items():
            assert set(names) == list_types, f"SHEET_NAMES[{lang!r}] misses list types"

    def test_english_names_match_historical_output(self):
        """The default language must keep producing the pre-i18n sheet names."""
        assert table_locale.SHEET_NAMES["en"] == {
            "equipment": "Equipment",
            "line": "Line",
            "instrument": "Instrument",
            "piping component": "Piping component",
            "valve": "Valve",
        }

    def test_sheet_names_fit_excel_limit(self):
        """Excel rejects worksheet titles longer than 31 characters."""
        for lang, names in table_locale.SHEET_NAMES.items():
            for list_type, name in names.items():
                assert len(name) <= 31, f"SHEET_NAMES[{lang!r}][{list_type!r}] too long"

    def test_get_sheet_name(self):
        assert table_locale.get_sheet_name("equipment", "en") == "Equipment"
        assert table_locale.get_sheet_name("valve", "de") == "Armaturenliste"


class TestUnitSymbols:
    def test_known_symbols(self):
        assert table_locale.UNIT_SYMBOLS["Metre"] == "m"
        assert table_locale.UNIT_SYMBOLS["Millimetre"] == "mm"
        assert table_locale.UNIT_SYMBOLS["Bar"] == "bar"
        assert table_locale.UNIT_SYMBOLS["DegreeCelsius"] == "°C"
        assert table_locale.UNIT_SYMBOLS["MetreCubedPerHour"] == "m³/h"

    def test_unit_symbol_accessor(self):
        from pydexpi.pydexpi_classes import LengthUnit

        assert table_locale.unit_symbol(LengthUnit.METRE) == "m"

    def test_unit_symbol_fallback_is_raw_value(self):
        from enum import Enum

        class FakeUnit(Enum):
            EXOTIC = "ExoticUnit"

        assert table_locale.unit_symbol(FakeUnit.EXOTIC) == "ExoticUnit"

    def test_every_generated_unit_literal_has_a_symbol(self):
        """Regenerating the DEXPI classes must not silently outgrow the map."""
        missing = [
            f"{cls.__name__}.{member.name} = {member.value!r}"
            for cls in all_unit_enums()
            for member in cls
            if member.value not in table_locale.UNIT_SYMBOLS
        ]
        assert not missing, f"Unit literals without a symbol: {sorted(set(missing))}"
