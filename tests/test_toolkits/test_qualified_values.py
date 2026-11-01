"""The shared binding validator, ``pydexpi.toolkits.qualified_values``."""

from __future__ import annotations

import math
from collections import Counter

import pytest

from pydexpi.pydexpi_classes.pydexpi_classes import (
    Composition,
    Compressing,
    Distilling,
    Heater,
    LengthUnit,
    MeasuringProcessVariable,
    ParticleSizeUnit,
    PhysicalQuantity,
    PhysicalQuantityVector,
    PressureAbsoluteUnit,
    PressureGaugeUnit,
    ProcessStep,
    QualifiedValue,
    RatioUnit,
    TemperatureUnit,
    Undefined,
)
from pydexpi.toolkits import qualified_values as qv
from pydexpi.toolkits.qualified_values import (
    FRACTION_FULL_SCALE,
    FRACTION_SUM_RTOL,
    BindingError,
    binding_of,
    check_fractions,
    check_value,
    coerce_value,
    iter_bindings,
    resolve_unit_for_binding,
    validate_value,
)


def _vector(values, unit=RatioUnit.PERCENT):
    return PhysicalQuantityVector(values=values, unit=unit)


class TestBindings:
    def test_every_binding_shape_in_the_generated_classes(self):
        """The binding kinds DEXPI 2.0.1 uses, counted per (class, attribute), inheritance in.

        The plan's census counts each declaring class once (194 / 18 / 4 / 2 / 1, and 217
        unit-bound data attributes); here every subclass inheriting a property counts too.
        """
        shapes = Counter((b.category, b.value_types, b.unit_type is None) for b in iter_bindings())
        assert shapes == {
            ("composition", ("PhysicalQuantity", "Undefined"), False): 941,
            ("composition", ("PhysicalQuantityVector", "Undefined"), False): 2,
            ("composition", ("float", "Undefined"), True): 21,
            ("composition", ("int", "Undefined"), True): 4,
            ("data", (), False): 523,
            ("reference", ("PhysicalQuantity", "Undefined"), True): 1,
        }

    def test_the_fraction_bindings(self):
        for attribute in ("massFractions", "moleFractions"):
            binding = binding_of(Composition, attribute)
            assert binding.value_types == ("PhysicalQuantityVector", "Undefined")
            assert binding.unit_type is RatioUnit
            assert binding.is_fraction
            assert binding.describe() == "PhysicalQuantityVector[RatioUnit] | Undefined"
        assert not binding_of(Composition, "moleFlow").is_fraction

    def test_a_data_attribute_is_bound_by_unit_only(self):
        binding = binding_of(Heater, "designHeatTransferCoefficient") or next(
            b for b in iter_bindings() if b.category == "data"
        )
        assert binding.category == "data"
        assert binding.value_types == ()
        assert binding.unit_type is not None
        assert binding.describe().startswith("PhysicalQuantity[")

    def test_unbound_properties_have_no_binding(self):
        assert binding_of(QualifiedValue, "value") is None
        assert binding_of(Composition, "display") is None
        assert binding_of(Composition, "noSuchField") is None


class TestShape:
    def test_a_vector_where_a_scalar_is_bound(self):
        [problem] = check_value(Composition, "moleFlow", _vector([1.0]))
        assert problem.kind == "shape"
        assert "Composition.moleFlow is bound to PhysicalQuantity[MoleFlowRateUnit]" in (
            problem.message
        )
        assert "PhysicalQuantityVector" in problem.message

    def test_a_scalar_where_a_vector_is_bound(self):
        """The specification's own MassFractions example makes this mistake (erratum 1)."""
        value = PhysicalQuantity(value=19.0, unit=RatioUnit.PERCENT)
        [problem] = check_value(Composition, "massFractions", value)
        assert problem.kind == "shape"

    def test_integer_and_double_are_distinct(self):
        """``NumberOfStages`` is an Integer: a Double would be written as ``<Double>``."""
        assert check_value(Compressing, "numberOfStages", 3) == []
        [problem] = check_value(Compressing, "numberOfStages", 3.0)
        assert "an Integer" in problem.message and "a Double" in problem.message

    def test_a_whole_number_where_a_double_is_bound(self):
        """``refluxRatio`` is a Double; JSON from other tools carries 5.0 as ``5``, which is a
        lossless Double and not a binding violation. A bool is never a number."""
        assert binding_of(Distilling, "refluxRatio").value_types == ("float", "Undefined")
        assert check_value(Distilling, "refluxRatio", 5) == []
        assert check_value(Distilling, "refluxRatio", QualifiedValue(value=5)) == []
        [problem] = check_value(Distilling, "refluxRatio", True)
        assert problem.kind == "shape"

    def test_undefined_is_admitted_everywhere(self):
        for binding in iter_bindings():
            if binding.category == "data":
                continue
            assert check_value(binding.owner, binding.attribute, Undefined()) == []

    def test_a_qualified_value_is_unwrapped(self):
        wrapped = QualifiedValue(value=_vector([1.0]))
        assert check_value(Composition, "moleFlow", wrapped) == check_value(
            Composition, "moleFlow", wrapped.value
        )

    def test_a_missing_value_is_not_this_checks(self):
        assert check_value(Composition, "moleFlow", QualifiedValue.model_construct()) == []


class TestUnit:
    def test_the_bound_enum_or_below(self):
        heater_temperature = next(
            b for b in iter_bindings() if b.unit_type is TemperatureUnit and b.owner is Heater
        )
        good = PhysicalQuantity(value=1.0, unit=TemperatureUnit.DEGREECELSIUS)
        assert check_value(Heater, heater_temperature.attribute, good) == []

    def test_gauge_where_absolute_is_bound(self):
        """The Tennessee Eastman export's three process-step pressures."""
        assert binding_of(ProcessStep, "pressure").unit_type is PressureAbsoluteUnit
        value = PhysicalQuantity(value=1.0, unit=PressureGaugeUnit.KILOPASCAL)
        [problem] = check_value(ProcessStep, "pressure", value)
        assert problem.kind == "unit"
        assert "bound to PressureAbsoluteUnit" in problem.message
        assert "PressureGaugeUnit.Kilopascal" in problem.message

    def test_a_missing_or_unrecognised_unit_is_not_this_checks(self):
        """Pydantic rejects both on construction; only ``model_construct`` gets one here."""
        missing = PhysicalQuantity.model_construct(value=1.0)
        stray = PhysicalQuantity.model_construct(value=1.0, unit="Furlong")
        assert check_value(ProcessStep, "pressure", missing) == []
        assert check_value(ProcessStep, "pressure", stray) == []

    def test_a_data_attribute_unit(self):
        binding = next(
            b for b in iter_bindings() if b.category == "data" and b.unit_type is LengthUnit
        )
        wrong = PhysicalQuantity(value=1.0, unit=ParticleSizeUnit.MILLIMETRE)
        [problem] = check_value(binding.owner, binding.attribute, wrong)
        assert problem.kind == "unit"
        assert check_value(binding.owner, binding.attribute, None) == []
        assert check_value(binding.owner, binding.attribute, Undefined()) == []

    def test_anything_but_a_quantity_in_a_quantity_data_attribute(self):
        """Reachable only through ``model_construct``, and a shape problem, not a silent pass."""
        binding = next(
            b for b in iter_bindings() if b.category == "data" and b.unit_type is LengthUnit
        )
        vector = PhysicalQuantityVector.model_construct(values=[1.0], unit=LengthUnit.METRE)
        for value in (vector, 1.0):
            [problem] = check_value(binding.owner, binding.attribute, value)
            assert problem.kind == "shape"
            assert "bound to PhysicalQuantity[LengthUnit]" in problem.message

    def test_the_reference_binding_is_checked_on_the_referenced_value(self):
        binding = binding_of(MeasuringProcessVariable, "measuredVariableReference")
        assert (binding.category, binding.unit_type) == ("reference", None)
        [problem] = check_value(
            MeasuringProcessVariable, "measuredVariableReference", QualifiedValue(value=2.0)
        )
        assert problem.kind == "shape"


class TestResolveUnit:
    def test_a_bare_literal_within_the_bound_enum(self):
        """Unambiguous within the binding: a gauge-bound property cannot hold absolute Bar."""
        binding = next(b for b in iter_bindings() if b.unit_type is PressureGaugeUnit)
        assert resolve_unit_for_binding(binding.owner, binding.attribute, "Bar") is (
            PressureGaugeUnit.BAR
        )

    def test_a_qualified_spelling_against_the_whole_hierarchy_then_the_binding(self):
        assert (
            resolve_unit_for_binding(ProcessStep, "pressure", "PressureAbsoluteUnit.Bar")
            is PressureAbsoluteUnit.BAR
        )
        with pytest.raises(BindingError, match="bound to PressureAbsoluteUnit"):
            resolve_unit_for_binding(ProcessStep, "pressure", "PressureGaugeUnit.Bar")

    def test_never_inferred(self):
        with pytest.raises(BindingError, match="Cannot resolve the unit"):
            resolve_unit_for_binding(ProcessStep, "pressure", "Furlong")
        with pytest.raises(BindingError, match="Cannot resolve the unit"):
            resolve_unit_for_binding(ProcessStep, "pressure", "Metre")


class TestFractions:
    def test_full_scales(self):
        assert dict(FRACTION_FULL_SCALE) == {
            RatioUnit.FRACTION: 1.0,
            RatioUnit.PERCENT: 100.0,
            RatioUnit.PARTSPERTHOUSAND: 1e3,
            RatioUnit.PARTSPERMILLION: 1e6,
            RatioUnit.PARTSPERBILLION: 1e9,
        }
        assert set(FRACTION_FULL_SCALE) == set(RatioUnit), "a RatioUnit literal without a scale"
        assert FRACTION_SUM_RTOL == 1e-6

    @pytest.mark.parametrize(
        ("values", "unit"),
        [
            ([0.25, 0.75], RatioUnit.FRACTION),
            ([25.0, 75.0], RatioUnit.PERCENT),
            ([999_000.0, 1_000.0], RatioUnit.PARTSPERMILLION),
            ([33.333333, 33.333333, 33.333334], RatioUnit.PERCENT),
        ],
    )
    def test_a_vector_at_full_scale(self, values, unit):
        assert check_fractions(_vector(values, unit)) == []

    def test_never_normalised_and_the_sum_is_stated(self):
        [problem] = check_fractions(_vector([25.0, 70.0]), label="F")
        assert problem.kind == "fraction"
        assert "F sums to 95, not 100 (RatioUnit.Percent)" in problem.message
        assert "never normalised" in problem.message

    def test_just_outside_the_tolerance(self):
        assert check_fractions(_vector([50.0, 50.0 + 0.99e-4])) == []
        assert check_fractions(_vector([50.0, 50.0 + 1.01e-4]))

    def test_another_literals_full_scale_is_named_never_applied(self):
        """Tennessee Eastman: fractions summing to 1, labelled Percent."""
        vector = _vector([0.9999, 0.0001])
        [problem] = check_fractions(vector)
        assert "full scale of RatioUnit.Fraction" in problem.message
        assert vector.unit is RatioUnit.PERCENT
        assert vector.values == [0.9999, 0.0001]

    def test_bounds_within_the_tolerance(self):
        """The bounds take the sum's tolerance: a ``-1e-12`` left by a subtraction is no more a
        defect than a sum ``1e-12`` off; one beyond the tolerance still is."""
        tiny = FRACTION_SUM_RTOL / 1e6
        assert check_fractions(_vector([-tiny, 1.0], RatioUnit.FRACTION)) == []
        assert check_fractions(_vector([1.0 + tiny, -tiny], RatioUnit.FRACTION)) == []
        [problem, *_] = check_fractions(_vector([-1e-3, 1.001], RatioUnit.FRACTION))
        assert "outside [0, 1]" in problem.message

    def test_out_of_range_and_not_finite(self):
        problems = check_fractions(_vector([-1.0, 101.0, math.nan, math.inf]))
        assert [p.message.split(" value ")[1].split(" ")[0] for p in problems] == [
            "0",
            "1",
            "2",
            "3",
        ]

    def test_unknown_values(self):
        """``Undefined`` is a fraction not known: the known ones must not exceed the full scale."""
        assert check_fractions(_vector([Undefined(), 40.0, None])) == []
        [problem] = check_fractions(_vector([Undefined(), 60.0, 50.0]))
        assert "known values sum to 110" in problem.message

    def test_only_ratio_vectors(self):
        assert check_fractions(Undefined()) == []
        assert check_fractions(PhysicalQuantity(value=1.0, unit=RatioUnit.PERCENT)) == []

    def test_check_value_applies_them_unless_asked_not_to(self):
        off = _vector([1.0], RatioUnit.FRACTION)
        off.values = [0.5]
        assert check_value(Composition, "moleFractions", off, fractions=False) == []
        [problem] = check_value(Composition, "moleFractions", off)
        assert problem.kind == "fraction"
        assert check_value(Composition, "moleFlow", PhysicalQuantity.model_construct()) == []


class TestCoerceAndValidate:
    def test_a_quantity_from_json(self):
        value = coerce_value(ProcessStep, "pressure", {"value": 3, "unit": "Bar"})
        assert value == PhysicalQuantity(value=3.0, unit=PressureAbsoluteUnit.BAR)

    def test_a_fraction_vector_from_json(self):
        value = coerce_value(
            Composition, "moleFractions", {"values": [0.2, 0.8], "unit": "Fraction"}
        )
        assert value.values == [0.2, 0.8]
        assert value.unit is RatioUnit.FRACTION
        with pytest.raises(BindingError, match=r"sums to 0.9,"):
            coerce_value(Composition, "moleFractions", {"values": [0.2, 0.7], "unit": "Fraction"})

    def test_numbers(self):
        assert coerce_value(Compressing, "numberOfStages", 3.0) == 3
        assert type(coerce_value(Compressing, "numberOfStages", 3.0)) is int
        with pytest.raises(BindingError):
            coerce_value(Compressing, "numberOfStages", 2.5)
        double = next(b for b in iter_bindings() if b.value_types == ("float", "Undefined"))
        assert type(coerce_value(double.owner, double.attribute, 2)) is float

    def test_undefined(self):
        assert isinstance(coerce_value(ProcessStep, "pressure", None), Undefined)
        assert isinstance(coerce_value(ProcessStep, "pressure", {"undefined": True}), Undefined)

    def test_wrong_kind_and_no_binding(self):
        with pytest.raises(BindingError, match="is not one of its kinds"):
            coerce_value(Composition, "moleFractions", {"value": 1, "unit": "Fraction"})
        with pytest.raises(BindingError, match="has no binding"):
            coerce_value(Composition, "display", 1.0)

    def test_validate_value_raises_with_every_problem(self):
        with pytest.raises(BindingError) as error:
            validate_value(Composition, "moleFractions", _vector([-1.0, 200.0]))
        assert len(error.value.problems) == 2
        assert isinstance(error.value, ValueError)

    @pytest.mark.parametrize("number", [math.nan, math.inf, -math.inf])
    def test_a_built_value_is_finite(self, number):
        """A value built from input is never a NaN or an infinity: it is held to that
        where it is built, in a quantity and as a bare Double alike."""
        double = next(b for b in iter_bindings() if b.value_types == ("float", "Undefined"))
        for owner, attribute, raw in [
            (ProcessStep, "pressure", {"value": number, "unit": "Bar"}),
            (double.owner, double.attribute, number),
        ]:
            with pytest.raises(BindingError, match="takes a finite number") as error:
                coerce_value(owner, attribute, raw)
            assert [problem.kind for problem in error.value.problems] == ["finite"]
        # A fraction vector says so in its own words, as it did before.
        with pytest.raises(BindingError, match=r"value 0 is .*, not a finite number"):
            coerce_value(
                Composition, "moleFractions", {"values": [number, 0.5], "unit": "Fraction"}
            )

    def test_a_loaded_value_that_is_not_finite_is_no_binding_problem(self):
        """``xs:double`` admits NaN and INF, so a document may hold one, and the MANDATORY rule,
        which reads :func:`check_value`, has nothing to report about its shape or unit."""
        loaded = PhysicalQuantity(value=math.nan, unit=PressureAbsoluteUnit.BAR)
        assert check_value(ProcessStep, "pressure", loaded) == []
        # And a value of the right type is taken unchanged, but building one still refuses it.
        with pytest.raises(BindingError, match="takes a finite number"):
            coerce_value(ProcessStep, "pressure", loaded)

    @pytest.mark.parametrize("number", [math.nan, math.inf, -math.inf], ids=repr)
    def test_a_vector_is_searched_value_by_value(self, number):
        """No binding reaches this branch today: the only vector bindings are fraction vectors,
        which :func:`check_fractions` refuses first in its own words. It is what a vector binding
        of another kind would rely on, so it is pinned directly."""
        binding = binding_of(ProcessStep, "pressure")
        vector = _vector([1.0, number], PressureAbsoluteUnit.BAR)
        assert qv._not_finite(binding, vector).kind == "finite"
        assert qv._not_finite(binding, _vector([1.0, 2.0], PressureAbsoluteUnit.BAR)) is None


def test_the_module_names_what_it_exports():
    for name in qv.__all__:
        assert hasattr(qv, name), name
