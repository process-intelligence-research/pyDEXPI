"""Tests for the shared JSON wire form of attribute values."""

import datetime
import inspect
import json
import math
import typing

import pytest

from pydexpi.loaders import value_codec
from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.value_codec import (
    UnsupportedValueError,
    encode_ref,
    encode_value,
    is_envelope,
    is_ref,
    spell_non_finite,
)
from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Chamber,
    EngineeringModel,
    Nozzle,
    PhysicalQuantity,
    PhysicalQuantityVector,
    Point,
    PressureAbsoluteUnit,
    PyDexpiBaseModel,
    PyDexpiDataTypeBaseModel,
    RatioUnit,
    Tank,
    Undefined,
)


@pytest.mark.parametrize("value", [None, "P-101", 3, 2.5, True, False])
def test_primitives_pass_through(value):
    """JSON-native values are their own wire form."""
    assert encode_value(value) is value


def test_str_enum_member_becomes_its_value():
    """A StrEnum member is a str, and is written as its value -- what assignment reads back."""
    encoded = encode_value(PressureAbsoluteUnit.BAR)
    assert encoded == PressureAbsoluteUnit.BAR.value
    assert json.loads(json.dumps(encoded)) == PressureAbsoluteUnit.BAR.value


def test_datetime_becomes_iso_and_reads_back_by_assignment():
    """exportDateTime used to be unencodable; now it round-trips through assignment."""
    moment = datetime.datetime(2026, 9, 25, 14, 30, 5)
    encoded = encode_value(moment)
    assert encoded == "2026-09-25T14:30:05"

    model = EngineeringModel()
    model.exportDateTime = encoded
    assert model.exportDateTime == moment


def test_data_type_becomes_an_envelope():
    """A data type such as PhysicalQuantity is enveloped, and carries no id."""
    quantity = PhysicalQuantity(value=10.0, unit=PressureAbsoluteUnit.BAR)
    encoded = encode_value(quantity)

    assert is_envelope(encoded)
    assert encoded["dexpi_class"] == "PhysicalQuantity"
    assert "id" not in encoded["data"]
    json.dumps(encoded)


def test_object_envelope_holds_the_whole_subtree():
    """An object value is written out with its composition, and reads back as an equal object."""
    tank = Tank(id="tank-1", tagName="T-1", nozzles=[Nozzle(id="n-1", subTagName="N1")])
    encoded = encode_value(tank)

    assert encoded["dexpi_class"] == "Tank"
    assert encoded["data"]["id"] == "tank-1"
    rebuilt = JsonSerializer().dict_to_model(encoded["data"])
    assert rebuilt == tank
    assert rebuilt.nozzles[0].subTagName == "N1"


def test_containers_are_encoded_element_wise():
    """Lists, tuples and dicts recurse."""
    quantity = PhysicalQuantity(value=1.0, unit=PressureAbsoluteUnit.BAR)
    encoded = encode_value({"a": [1, quantity], "b": (None, "x")})

    assert encoded["a"][0] == 1
    assert is_envelope(encoded["a"][1])
    assert encoded["b"] == [None, "x"]


def test_unsupported_values_raise_rather_than_stringify():
    """Never a silent str(): an unknown type is refused, and the error names it."""
    with pytest.raises(UnsupportedValueError) as excinfo:
        encode_value(object())
    assert "object" in str(excinfo.value)

    # Nested too: the whole value is refused, not just the offending element.
    with pytest.raises(UnsupportedValueError):
        encode_value([1, {2, 3}])


def test_a_leaf_the_serializer_cannot_write_is_unsupported(monkeypatch):
    """The JSON serializer's TypeError surfaces as the codec's error."""

    def unsupported(value):
        raise TypeError("Unsupported data type: <object>")

    monkeypatch.setattr(value_codec._JSON, "model_to_dict", unsupported)
    with pytest.raises(UnsupportedValueError):
        encode_value(Tank())


def test_unsupported_value_error_is_a_type_error():
    """Callers catching TypeError, as for the serializer, keep working."""
    assert issubclass(UnsupportedValueError, TypeError)


def test_ref_names_the_object_without_copying_it():
    """A reference carries the id and class only."""
    tank = Tank(id="tank-1", tagName="T-1", nozzles=[Nozzle(id="n-1")])
    ref = encode_ref(tank)

    assert ref == {"dexpi_ref": "tank-1", "dexpi_class": "Tank"}
    assert is_ref(ref)
    assert not is_envelope(ref)


def test_envelope_and_ref_are_told_apart():
    """The two object forms are distinguishable, and plain data is neither."""
    envelope = encode_value(Tank(id="tank-1"))
    assert is_envelope(envelope) and not is_ref(envelope)
    for plain in [None, "x", 1, [1], {"id": "tank-1"}, {"dexpi_ref": 7}]:
        assert not is_ref(plain)
        assert not is_envelope(plain)


# ---------------------------------------------------------------------------
# Numbers that are not finite
# ---------------------------------------------------------------------------

NOT_FINITE = [(math.nan, "NaN"), (math.inf, "Infinity"), (-math.inf, "-Infinity")]


def _strict(value):
    """*value* through JSON as a strict parser reads it: no bare NaN or Infinity."""
    return json.loads(json.dumps(value, allow_nan=False))


def _float_slots(annotation) -> bool:
    """Whether a field annotation admits a ``float`` at any depth of its unions and lists."""
    if annotation is float:
        return True
    return any(_float_slots(argument) for argument in typing.get_args(annotation))


def _generated_fields():
    """Every field of every generated class and data type, with its resolved annotation."""
    for _name, cls in inspect.getmembers(pydexpi_classes, inspect.isclass):
        if not issubclass(cls, (PyDexpiBaseModel, PyDexpiDataTypeBaseModel)):
            continue
        hints = typing.get_type_hints(cls)
        for field in cls.model_fields:
            if field in cls.__annotations__:
                yield cls, field, hints[field]


def _members(annotation) -> set:
    arguments = typing.get_args(annotation)
    if not arguments:
        return {annotation}
    return set().union(*(_members(argument) for argument in arguments))


#: The generated fields a float can sit in, declared on their own class: found, not listed.
FLOAT_FIELDS = sorted(
    ((cls, field) for cls, field, annotation in _generated_fields() if _float_slots(annotation)),
    key=lambda found: (found[0].__name__, found[1]),
)


@pytest.mark.parametrize(("number", "token"), NOT_FINITE, ids=["nan", "inf", "-inf"])
def test_a_number_that_is_not_finite_is_written_as_its_token(number, token):
    """JSON has no such number: pydantic's ``model_dump_json`` wrote ``null`` for one."""
    assert encode_value(number) == token
    assert encode_value([1.5, number, None]) == [1.5, token, None]
    assert encode_value({"a": (number,)}) == {"a": [token]}


@pytest.mark.parametrize(("number", "token"), NOT_FINITE, ids=["nan", "inf", "-inf"])
def test_inside_an_envelope_too(number, token):
    """An envelope is the JSON serializer's representation, which keeps the float; the
    codec's own serializer writes the token, at any depth, without a second walk."""
    quantity = PhysicalQuantity(value=number, unit=PressureAbsoluteUnit.BAR)
    chamber = Chamber(id="c-1", upperLimitDesignPressure=quantity)
    tank = Tank(id="tank-1", chambers=[chamber])

    assert encode_value(quantity)["data"]["data"]["value"] == token
    (nested,) = encode_value(tank)["data"]["composition"]["chambers"]
    assert nested["data"]["upperLimitDesignPressure"]["data"]["value"] == token
    vector = PhysicalQuantityVector(values=[0.5, number, Undefined()], unit=RatioUnit.FRACTION)
    assert encode_value(vector)["data"]["data"]["values"][:2] == [0.5, token]
    assert encode_value(Point(x=number, y=2.0))["data"]["data"] == {"x": token, "y": 2.0}


def test_every_encoded_value_is_strict_json():
    """However a value is serialized afterwards, it says the same."""
    values = [number for number, _token in NOT_FINITE]
    tank = Tank(
        id="tank-1",
        chambers=[
            Chamber(
                id="c-1",
                upperLimitDesignPressure=PhysicalQuantity(
                    value=math.nan, unit=PressureAbsoluteUnit.BAR
                ),
            )
        ],
    )
    for value in [*values, values, {"a": values}, tank, Point(x=math.inf, y=-math.inf)]:
        encoded = encode_value(value)
        assert _strict(encoded) == encoded


def test_a_finite_number_is_still_itself():
    for value in [0.0, -0.0, 2.5, 1e308, 5e-324]:
        assert encode_value(value) is value
    assert (
        encode_value(PhysicalQuantity(value=2.5, unit=PressureAbsoluteUnit.BAR))["data"]["data"][
            "value"
        ]
        == 2.5
    )


def test_two_encoded_nans_are_equal():
    """What the diff relies on: a NaN is not equal to itself, its wire
    form is."""
    first = PhysicalQuantity(value=float("nan"), unit=PressureAbsoluteUnit.BAR)
    second = PhysicalQuantity(value=float("nan"), unit=PressureAbsoluteUnit.BAR)

    assert first != second
    assert encode_value(first) == encode_value(second)
    assert encode_value(float("nan")) == encode_value(float("nan"))


def test_spelling_a_wire_value_changes_only_the_floats_that_are_not_finite():
    """``spell_non_finite`` is the part of the codec a value already in wire form needs."""
    held = {"n": float("-inf"), "l": [float("nan"), 1.5, {"deep": math.inf}], "kept": {"x": 1.0}}

    spelled = spell_non_finite(held)

    assert spelled == {
        "n": "-Infinity",
        "l": ["NaN", 1.5, {"deep": "Infinity"}],
        "kept": {"x": 1.0},
    }
    assert spelled == encode_value(held)
    assert spelled["kept"] is held["kept"]
    assert math.isinf(held["n"]), "the value given is not changed in place"
    assert [spell_non_finite(n) for n in (math.nan, math.inf, -math.inf)] == [
        "NaN",
        "Infinity",
        "-Infinity",
    ]


@pytest.mark.parametrize(
    "value",
    [None, True, 3, 2.5, "NaN", [1.0, "Infinity", [2]], {"a": {"b": [0.0, None]}}],
    ids=repr,
)
def test_spelling_a_value_that_holds_none_returns_the_value_itself(value):
    """No copy of a value the codec wrote: a reader may run every value through this."""
    assert spell_non_finite(value) is value


def test_spelling_an_encoded_value_returns_it_unchanged():
    quantity = PhysicalQuantity(value=math.nan, unit=PressureAbsoluteUnit.BAR)
    encoded = encode_value([quantity, Point(x=1.0, y=-math.inf)])

    assert spell_non_finite(encoded) is encoded


def test_encoding_a_wire_value_again_changes_nothing():
    """A diff read back holds wire values, and writes them again unchanged."""
    encoded = encode_value(
        {"q": PhysicalQuantity(value=math.nan, unit=PressureAbsoluteUnit.BAR), "n": -math.inf}
    )

    assert encode_value(encoded) == encoded
    # A float a hand-written value still holds is spelled the same way.
    assert encode_value({"n": float("-inf"), "l": [float("nan")]}) == {
        "n": "-Infinity",
        "l": ["NaN"],
    }


@pytest.mark.parametrize(("number", "token"), NOT_FINITE, ids=["nan", "inf", "-inf"])
@pytest.mark.parametrize(
    ("cls", "field"), FLOAT_FIELDS, ids=[f"{cls.__name__}.{field}" for cls, field in FLOAT_FIELDS]
)
def test_every_field_that_takes_a_float_reads_the_token(cls, field, number, token):
    """The reading side of the wire form is the classes' own validation, so it is held to
    every field a float can sit in, alone or in a list, whatever a regeneration adds."""
    scratch = cls.model_construct()
    in_a_list = typing.get_origin(typing.get_type_hints(cls)[field]) is list

    setattr(scratch, field, [token] if in_a_list else token)

    held = getattr(scratch, field)
    read = held[0] if in_a_list else held
    assert isinstance(read, float)
    assert math.isnan(read) if math.isnan(number) else read == number


def test_no_generated_field_takes_both_a_string_and_a_float():
    """What makes reading a token by its field's type unambiguous: ``"NaN"`` is the text in a
    string field and the number in a float field, and no field is both. A regeneration that
    adds such a field, or an untyped one, fails here: the token would then need a marker."""
    assert len(FLOAT_FIELDS) == 24
    both = [
        f"{cls.__name__}.{field}"
        for cls, field, annotation in _generated_fields()
        if {str, float} <= _members(annotation) or typing.Any in _members(annotation)
    ]
    assert both == []


def test_a_string_that_spells_a_token_stays_a_string():
    """A string is never taken for a number."""
    assert encode_value("Infinity") == "Infinity"
