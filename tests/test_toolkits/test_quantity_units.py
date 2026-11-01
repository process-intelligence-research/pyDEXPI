"""Tests for the attribute -> unit enum map, derived from the generated binding metadata."""

import pytest

from pydexpi.pydexpi_classes import (
    LengthUnit,
    MassConcentrationUnit,
    ParticleSizeUnit,
    PhysicalQuantity,
    PhysicalQuantityUnit,
    PressureAbsoluteUnit,
    PressureGaugeUnit,
    PressureUnit,
    RatioUnit,
    RotationalFrequencyUnit,
)
from pydexpi.pydexpi_classes.unit_resolution import iter_unit_members
from pydexpi.toolkits.base_model_utils import get_data_attributes
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.toolkits.quantity_units import (
    _UNIT_ENUM_WIDENING,
    QUANTITY_UNIT_ENUMS,
    legal_units,
    quantity_attribute_names,
    resolve_unit_for_attribute,
    spec_unit_bindings,
    unit_enum_for_attribute,
)

#: The seven particle sizes the hand-curated DEXPI 2.0 map gave ParticleSizeUnit; the
#: specification binds every one to LengthUnit.
PARTICLE_SIZES = (
    "lowerLimitDesignOutputParticleSize",
    "lowerLimitPermeableParticleDiameter",
    "minimumParticleSize",
    "upperLimitDesignInputParticleSize",
    "upperLimitDesignOutputParticleSize",
    "upperLimitDesignParticleSize",
    "upperLimitPermeableParticleDiameter",
)


class TestMapIntegrity:
    def test_covers_every_quantity_typed_attribute(self):
        """Derived from the same walk, so this holds by construction -- and pins the 82."""
        assert set(quantity_attribute_names()) == set(QUANTITY_UNIT_ENUMS)
        assert len(QUANTITY_UNIT_ENUMS) == 82

    def test_every_name_is_bound_to_one_unit_enum(self):
        """Keying by name loses nothing only while no name is bound to two enums. A
        regeneration that broke that would make the map widen silently; this says so."""
        assert {
            name: enums for name, enums in spec_unit_bindings().items() if len(enums) != 1
        } == {}

    def test_the_map_is_the_binding_metadata_but_for_the_declared_widening(self):
        for name, (bound,) in spec_unit_bindings().items():
            assert QUANTITY_UNIT_ENUMS[name] is _UNIT_ENUM_WIDENING.get(bound, bound), name

    def test_the_only_widening_is_the_pressure_reference(self):
        """The one override of the specification: both pressure leaves to their parent."""
        assert {
            PressureAbsoluteUnit: PressureUnit,
            PressureGaugeUnit: PressureUnit,
        } == _UNIT_ENUM_WIDENING
        widened = {
            name for name, (bound,) in spec_unit_bindings().items() if bound in _UNIT_ENUM_WIDENING
        }
        assert widened == {
            name for name, unit_enum in QUANTITY_UNIT_ENUMS.items() if unit_enum is PressureUnit
        }
        assert len(widened) == 8

    def test_only_qualified_value_is_unbound(self):
        """QualifiedValue.value's binding belongs to the property it qualifies."""
        unbound = {
            name
            for name, enums in spec_unit_bindings().items()
            if enums == frozenset({PhysicalQuantityUnit})
        }
        assert unbound == {"value"}
        assert QUANTITY_UNIT_ENUMS["value"] is PhysicalQuantityUnit

    @pytest.mark.parametrize("name", PARTICLE_SIZES)
    def test_particle_sizes_are_lengths_as_the_specification_binds_them(self, name):
        """The curated DEXPI 2.0 map said ParticleSizeUnit; the specification says LengthUnit."""
        assert QUANTITY_UNIT_ENUMS[name] is LengthUnit

    @pytest.mark.parametrize(
        "name",
        ["lowerLimitAllowableSolidsConcentration", "upperLimitAllowableSolidsConcentration"],
    )
    def test_solids_concentrations_are_ratios_as_the_specification_binds_them(self, name):
        """The curated DEXPI 2.0 map said MassConcentrationUnit; the specification binds both
        FilterUnit attributes to PercentageUnit (2.0) and RatioUnit (2.0.1)."""
        assert QUANTITY_UNIT_ENUMS[name] is RatioUnit
        assert QUANTITY_UNIT_ENUMS[name] is not MassConcentrationUnit

    @pytest.mark.parametrize("name", ["efficiency", "inclination"])
    def test_percentages_are_ratios_since_2_0_1(self, name):
        """DEXPI 2.0.1 renamed PercentageUnit to RatioUnit and added four literals."""
        assert QUANTITY_UNIT_ENUMS[name] is RatioUnit
        assert {unit.value for unit in legal_units(name)} == {
            "Fraction",
            "PartsPerBillion",
            "PartsPerMillion",
            "PartsPerThousand",
            "Percent",
        }

    def test_every_entry_maps_to_a_unit_enum(self):
        for attribute_name, unit_enum in QUANTITY_UNIT_ENUMS.items():
            assert issubclass(unit_enum, PhysicalQuantityUnit), attribute_name

    def test_discovery_finds_the_unevaluated_forward_ref(self):
        """QualifiedValue.value is still a ForwardRef after class construction, so the
        discovery walk has to match on annotation text rather than resolved types."""
        assert "value" in quantity_attribute_names()

    def test_physical_quantity_unit_itself_is_not_matched_as_a_quantity(self):
        """PhysicalQuantity.unit is annotated PhysicalQuantityUnit, whose name contains
        "PhysicalQuantity" as a prefix -- a substring match would wrongly pick it up."""
        assert "unit" not in quantity_attribute_names()

    def test_only_the_shared_parent_is_used_for_pressures(self):
        """Mapping a pressure to a leaf would make a bare "Bar" a silent guess between
        gauge and absolute."""
        pressures = {
            name for name, unit_enum in QUANTITY_UNIT_ENUMS.items() if unit_enum is PressureUnit
        }
        assert pressures
        assert not {PressureAbsoluteUnit, PressureGaugeUnit} & set(QUANTITY_UNIT_ENUMS.values())


class TestAgainstReferenceModel:
    def test_map_agrees_with_the_units_the_reference_model_carries(self, loaded_example_dexpi):
        """Every unit in data/reference_pid must fall inside its attribute's mapped enum.

        Independent evidence for the bound dimensions: the reference model pins 18 of
        the mapped attribute names, including the pressures and the rotational speeds.
        """
        checked = 0
        for instance in get_all_instances_in_model(loaded_example_dexpi):
            for name, value in get_data_attributes(instance).items():
                if not isinstance(value, PhysicalQuantity):
                    continue
                scope = unit_enum_for_attribute(name)
                assert scope is not None, name
                assert value.unit in set(iter_unit_members(scope)), (
                    f"{name} carries {type(value.unit).__name__}.{value.unit.value}, "
                    f"which is outside the mapped {scope.__name__}"
                )
                checked += 1
        assert checked >= 18


class TestLegalUnits:
    def test_returns_the_mapped_enum_subtree(self):
        assert [unit.value for unit in legal_units("insulationThickness")] == [
            unit.value for unit in LengthUnit
        ]

    def test_pressure_offers_both_leaves(self):
        units = legal_units("upperLimitDesignPressure")
        assert {type(unit) for unit in units} == {PressureAbsoluteUnit, PressureGaugeUnit}

    def test_unknown_attribute_yields_nothing(self):
        assert legal_units("tagName") == []


class TestResolveUnitForAttribute:
    def test_bare_literal_is_narrowed_to_the_attribute_dimension(self):
        """ "Millimetre" belongs to both LengthUnit and ParticleSizeUnit."""
        assert resolve_unit_for_attribute("insulationThickness", "Millimetre") is (
            LengthUnit.MILLIMETRE
        )
        # A LengthUnit since the map follows the specification's binding; the curated map
        # resolved it to ParticleSizeUnit.MILLIMETRE.
        assert resolve_unit_for_attribute("minimumParticleSize", "Millimetre") is (
            LengthUnit.MILLIMETRE
        )

    def test_a_qualified_particle_size_unit_is_still_accepted(self):
        """The map narrows only bare literals, so the correction rejects nothing."""
        assert resolve_unit_for_attribute("minimumParticleSize", "ParticleSizeUnit.Millimetre") is (
            ParticleSizeUnit.MILLIMETRE
        )

    def test_a_ratio_literal_resolves_on_a_ratio_attribute(self):
        assert resolve_unit_for_attribute("inclination", "PartsPerMillion") is (
            RatioUnit.PARTSPERMILLION
        )

    def test_rotational_speed_is_narrowed_away_from_number_per_time_interval(self):
        unit = resolve_unit_for_attribute("designRotationalSpeed", "ReciprocalMinute")
        assert unit is RotationalFrequencyUnit.RECIPROCALMINUTE

    def test_pressure_stays_ambiguous_and_says_how_to_qualify(self):
        with pytest.raises(ValueError) as excinfo:
            resolve_unit_for_attribute("upperLimitDesignPressure", "Bar")
        message = str(excinfo.value)
        assert "upperLimitDesignPressure" in message
        assert "PressureAbsoluteUnit.Bar" in message
        assert "PressureGaugeUnit.Bar" in message

    @pytest.mark.parametrize(
        "spelling",
        ["PressureAbsoluteUnit.Bar", {"__enum__": "PressureAbsoluteUnit", "name": "BAR"}],
    )
    def test_qualified_spellings_are_never_narrowed(self, spelling):
        """The map is a convenience, not a constraint: an explicit class always wins, so a
        curation mistake here can never reject a unit the model itself permits."""
        assert resolve_unit_for_attribute("upperLimitDesignPressure", spelling) is (
            PressureAbsoluteUnit.BAR
        )

    def test_wrong_dimension_is_rejected_with_the_attribute_named(self):
        with pytest.raises(ValueError, match="insulationThickness"):
            resolve_unit_for_attribute("insulationThickness", "Kilowatt")

    def test_unmapped_attribute_falls_back_to_the_whole_hierarchy(self):
        assert resolve_unit_for_attribute("notAnAttribute", "Kilowatt").value == "Kilowatt"
