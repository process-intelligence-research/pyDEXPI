"""Tests for physical quantity unit resolution on the generated DEXPI classes."""

import pytest
from pydantic import ValidationError

from pydexpi.pydexpi_classes import (
    HeatTransferCoefficientUnit,
    LengthUnit,
    MultiLanguageString,
    ParticleSizeUnit,
    PhysicalQuantity,
    PhysicalQuantityUnit,
    PressureAbsoluteUnit,
    PressureGaugeUnit,
    PressureUnit,
    SingleLanguageString,
    TubularHeatExchanger,
)
from pydexpi.pydexpi_classes.unit_resolution import (
    iter_unit_enums,
    iter_unit_members,
    qualified_unit_name,
    resolve_unit,
)
from pydexpi.toolkits.base_model_utils import get_data_attributes
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model


class TestIteration:
    def test_walk_reaches_nested_subclasses(self):
        """PressureAbsoluteUnit sits two levels below the root, via PressureUnit."""
        found = set(iter_unit_enums(PhysicalQuantityUnit))
        assert {PhysicalQuantityUnit, PressureUnit, PressureAbsoluteUnit, LengthUnit} <= found

    def test_walk_yields_only_unit_enums(self):
        assert all(issubclass(cls, PhysicalQuantityUnit) for cls in iter_unit_enums(PressureUnit))

    def test_members_are_not_deduplicated_by_value(self):
        """Both pressure enums define "Bar"; the walk must surface both, not one."""
        bars = [unit for unit in iter_unit_members(PressureUnit) if unit.value == "Bar"]
        assert {type(unit) for unit in bars} == {PressureAbsoluteUnit, PressureGaugeUnit}

    def test_intermediate_enums_have_no_members_of_their_own(self):
        assert list(PhysicalQuantityUnit) == []
        assert list(PressureUnit) == []


class TestQualifiedUnitName:
    def test_uses_the_dexpi_xml_data_reference_spelling(self):
        assert qualified_unit_name(PressureGaugeUnit.BAR) == "PressureGaugeUnit.Bar"


class TestResolveUnit:
    def test_member_passes_through(self):
        unit = HeatTransferCoefficientUnit.WATTPERMETRESQUAREDKELVIN
        assert resolve_unit(unit, PhysicalQuantityUnit) is unit

    def test_json_serializer_form(self):
        """The shape JsonSerializer writes for every enum-valued data attribute."""
        raw = {"__enum__": "PressureGaugeUnit", "name": "BAR"}
        assert resolve_unit(raw, PhysicalQuantityUnit) is PressureGaugeUnit.BAR

    @pytest.mark.parametrize("spelling", ["PressureGaugeUnit.Bar", "PressureGaugeUnit.BAR"])
    def test_qualified_string_accepts_value_or_member_name(self, spelling):
        assert resolve_unit(spelling, PhysicalQuantityUnit) is PressureGaugeUnit.BAR

    def test_unique_bare_literal(self):
        unit = resolve_unit("WattPerMetreSquaredKelvin", PhysicalQuantityUnit)
        assert unit is HeatTransferCoefficientUnit.WATTPERMETRESQUAREDKELVIN

    def test_ambiguous_bare_literal_names_every_candidate(self):
        with pytest.raises(ValueError) as excinfo:
            resolve_unit("Bar", PhysicalQuantityUnit)
        message = str(excinfo.value)
        assert "PressureAbsoluteUnit.Bar" in message
        assert "PressureGaugeUnit.Bar" in message

    def test_unknown_bare_literal(self):
        with pytest.raises(ValueError, match="Unknown physical quantity unit 'Furlong'"):
            resolve_unit("Furlong", PhysicalQuantityUnit)

    def test_unknown_enum_class(self):
        with pytest.raises(ValueError, match="Unknown physical quantity unit enum 'SpeedUnit'"):
            resolve_unit("SpeedUnit.Warp", PhysicalQuantityUnit)

    def test_unknown_member_of_a_known_enum(self):
        with pytest.raises(ValueError, match="'LengthUnit' has no unit 'Furlong'"):
            resolve_unit("LengthUnit.Furlong", PhysicalQuantityUnit)

    @pytest.mark.parametrize("raw", [12.5, None, ["Metre"]])
    def test_unhandled_types_pass_through_for_pydantic_to_report(self, raw):
        """Returning these unchanged keeps pydantic's own diagnostics for them."""
        assert resolve_unit(raw, PhysicalQuantityUnit) is raw

    def test_scope_disambiguates_a_shared_literal(self):
        assert (
            resolve_unit("Millimetre", PhysicalQuantityUnit, scope=LengthUnit)
            is LengthUnit.MILLIMETRE
        )
        assert (
            resolve_unit("Millimetre", PhysicalQuantityUnit, scope=ParticleSizeUnit)
            is ParticleSizeUnit.MILLIMETRE
        )

    def test_scope_rejects_a_unit_from_another_dimension(self):
        with pytest.raises(ValueError, match="below 'LengthUnit'"):
            resolve_unit("Kilowatt", PhysicalQuantityUnit, scope=LengthUnit)


class TestPhysicalQuantityValidation:
    """PhysicalQuantity.unit is an empty base enum, so pydantic alone would reject every
    JSON spelling of it with an is_instance_of error."""

    def test_regeneration_guard(self):
        """Fails loudly if a regenerated pydexpi_classes.py drops the base-model hook.

        The validator and serializer live on PyDexpiDataTypeBaseModel inside the generated
        file. Nothing else in the suite would notice their absence quickly.
        """
        assert (
            PhysicalQuantity(value=1.0, unit="PressureGaugeUnit.Bar").unit is PressureGaugeUnit.BAR
        )

    def test_bare_literal(self):
        quantity = PhysicalQuantity(value=12.5, unit="WattPerMetreSquaredKelvin")
        assert quantity.unit is HeatTransferCoefficientUnit.WATTPERMETRESQUAREDKELVIN

    def test_json_serializer_form(self):
        raw = {"__enum__": "HeatTransferCoefficientUnit", "name": "WATTPERMETRESQUAREDKELVIN"}
        quantity = PhysicalQuantity(value=12.5, unit=raw)
        assert quantity.unit is HeatTransferCoefficientUnit.WATTPERMETRESQUAREDKELVIN

    def test_ambiguous_literal_is_rejected(self):
        with pytest.raises(ValidationError, match="Ambiguous physical quantity unit 'Bar'"):
            PhysicalQuantity(value=1.0, unit="Bar")

    def test_bare_number_is_still_rejected(self):
        """Not part of unit resolution: a quantity needs a unit, and pydantic should say so."""
        with pytest.raises(ValidationError):
            TubularHeatExchanger(designHeatTransferCoefficient=12.5)

    def test_assignment_coerces_too(self):
        """validate_assignment=True is what a setattr relies on."""
        exchanger = TubularHeatExchanger()
        exchanger.designHeatTransferCoefficient = {
            "value": 12.5,
            "unit": "WattPerMetreSquaredKelvin",
        }
        assert exchanger.designHeatTransferCoefficient.unit is (
            HeatTransferCoefficientUnit.WATTPERMETRESQUAREDKELVIN
        )


class TestJsonSerialization:
    def test_json_mode_qualifies_the_unit(self):
        quantity = PhysicalQuantity(value=10.0, unit=PressureGaugeUnit.BAR)
        assert quantity.model_dump(mode="json")["unit"] == "PressureGaugeUnit.Bar"

    def test_python_mode_keeps_the_live_member(self):
        """Exports read unit.value off the member; python-mode dumps must not change."""
        quantity = PhysicalQuantity(value=10.0, unit=PressureGaugeUnit.BAR)
        assert quantity.model_dump()["unit"] is PressureGaugeUnit.BAR

    def test_data_types_without_a_unit_are_untouched(self):
        """The wrap serializer runs for every PyDexpiDataTypeBaseModel, not just the two
        with a unit field, so a unit-less one is what exercises its guard."""
        text = MultiLanguageString(
            singleLanguageStrings=[SingleLanguageString(language="en", value="Feed preheater")]
        )
        assert text.model_dump(mode="json") == {
            "singleLanguageStrings": [{"language": "en", "value": "Feed preheater"}]
        }

    def test_excluding_the_unit_is_honoured(self):
        """The handler's field selection wins: re-inserting unit from the live model would
        break pydantic's include/exclude contract."""
        quantity = PhysicalQuantity(value=10.0, unit=PressureGaugeUnit.BAR)
        assert quantity.model_dump(mode="json", exclude={"unit"}) == {"value": 10.0}
        assert quantity.model_dump(mode="json", include={"value"}) == {"value": 10.0}

    def test_every_reference_model_quantity_round_trips(self, loaded_example_dexpi):
        """The dump-then-validate cycle a JSON API performs on every request.

        Without the qualified spelling this fails for every pressure in the model, since
        the bare "Bar" is shared by PressureAbsoluteUnit and PressureGaugeUnit, and it
        fails outright for the rest: PhysicalQuantityUnit has no members to coerce to.

        Deliberately per quantity rather than over the whole EngineeringModel. Pydantic
        has no discriminator on the DEXPI class hierarchy, so a whole-model dump-validate
        cycle degrades every subclass to its annotated base (PlantModel becomes
        ConceptualModel) -- a separate limitation of model_dump as a DEXPI serialization,
        which is why the loaders exist.
        """
        quantities = _quantities(loaded_example_dexpi)
        assert quantities, "reference model should carry quantities"

        for attribute_name, quantity in quantities:
            restored = PhysicalQuantity.model_validate(quantity.model_dump(mode="json"))
            assert restored.unit is quantity.unit, attribute_name
            assert restored.value == quantity.value, attribute_name

    def test_object_round_trips_through_its_own_class(self):
        exchanger = TubularHeatExchanger(
            designHeatTransferCoefficient={"value": 12.5, "unit": "WattPerMetreSquaredKelvin"}
        )
        restored = TubularHeatExchanger.model_validate(exchanger.model_dump(mode="json"))
        assert restored.designHeatTransferCoefficient == exchanger.designHeatTransferCoefficient


def _quantities(model) -> list[tuple[str, PhysicalQuantity]]:
    """Collect (attribute name, quantity) for every PhysicalQuantity in a model."""
    return [
        (name, value)
        for instance in get_all_instances_in_model(model)
        for name, value in get_data_attributes(instance).items()
        if isinstance(value, PhysicalQuantity)
    ]
