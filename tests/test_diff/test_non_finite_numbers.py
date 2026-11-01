"""A diff of models that hold a NaN or an infinity.

A NaN is not equal to itself, so the diff reported every attribute holding one as modified between a
model and its own reload -- "from nan to nan" -- while ``model_digest`` and
``canonical_json_equality`` called the two equal, and wrote both values as ``null``. The engine now
compares two unequal values in their wire form, and the wire form is strict JSON that keeps the
number. ``TagEquality``'s fallback, which matches untagged objects by their data, compares the same
way.
"""

from __future__ import annotations

import json
import math

import pytest

from pydexpi.diff import DiffResult, PyDexpiDiffEngine, TagEquality, id_diff, id_equality
from pydexpi.hashing import canonical_json_equality, model_digest
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Chamber,
    Color,
    Diagram,
    EngineeringModel,
    PhysicalQuantity,
    PhysicalQuantityVector,
    PlantModel,
    PressureGaugeUnit,
    QualifiedValue,
    RatioUnit,
    Tank,
)


def test_an_unordered_list_matches_its_elements_as_single_values_are_matched():
    """``_same_multiset`` compares the lists the model does not order. The only one today,
    ``MaterialTemplate.phaseLabel``, holds strings, so no document reaches it with a NaN; it
    matches by ``same_value`` all the same, so that one rule decides, and this holds it to that."""
    from pydexpi.diff.engine import _same_multiset

    first = [quantity(math.nan), quantity(2.0), fresh(math.nan)]
    second = [fresh(math.nan), quantity(math.nan), quantity(2.0)]

    assert first[0] != second[1], "two NaN quantities are not equal"
    assert _same_multiset(first, second)
    assert not _same_multiset(first, [fresh(math.nan), quantity(math.inf), quantity(2.0)])
    assert not _same_multiset(first, second[:2])


def fresh(value: float) -> float:
    """*value* as a float object of its own. ``math.nan`` is one object, and two values that
    are the same object compare equal wherever a comparison looks at identity first, which hid
    the defect: two loads of a document never share one."""
    return float(repr(value))


def quantity(value: float) -> PhysicalQuantity:
    return PhysicalQuantity(value=fresh(value), unit=PressureGaugeUnit.BAR)


def model(pressure: float, max_x: float, low: float = -1.0) -> EngineeringModel:
    """A tank whose chamber holds two quantities, on a sheet whose extent is a plain float."""
    chamber = Chamber(
        id="C1", upperLimitDesignPressure=quantity(pressure), lowerLimitDesignPressure=quantity(low)
    )
    plant = PlantModel(id="P1", taggedPlantItems=[Tank(id="T1", tagName="T-1", chambers=[chamber])])
    sheet = Diagram(
        id="D1",
        name="Sheet",
        represents=plant,
        backgroundColor=Color(r=255, g=255, b=255),
        minX=0.0,
        minY=0.0,
        maxX=fresh(max_x),
        maxY=297.0,
    )
    return EngineeringModel(id="E1", conceptualModel=plant, diagram=sheet)


def changes(diff: DiffResult) -> dict[tuple[str, str], tuple]:
    """``{(object id, attribute): (old, new)}`` of every modified attribute."""
    return {
        (entry.object_id_1, change.attribute_name): (change.old_value, change.new_value)
        for entry in diff.modified_objects
        for change in entry.changes
    }


def strict(payload) -> str:
    return json.dumps(payload, allow_nan=False, sort_keys=True)


@pytest.mark.parametrize("held", [math.nan, math.inf, -math.inf], ids=repr)
def test_a_model_does_not_differ_from_another_holding_the_same(held):
    """Two models built apart hold two float objects: the NaN of one is not the other's."""
    first, second = model(held, held), model(held, held)

    assert first.diagram.maxX is not second.diagram.maxX
    assert not id_diff(first, second).has_changes
    assert model_digest(first) == model_digest(second)
    assert canonical_json_equality(first, second)


def test_nor_for_one_object_of_the_two():
    engine = PyDexpiDiffEngine(id_equality)
    first, second = (
        model(math.nan, math.nan).conceptualModel.taggedPlantItems[0] for _ in range(2)
    )

    assert not engine.diff_objects(first, second).has_changes


def test_objects_without_a_tag_are_still_matched_by_what_they_hold():
    """``TagEquality`` falls back to an object's data where it has no tag: the chamber and the
    sheet were each reported removed and added, for holding a NaN in both models."""
    engine = PyDexpiDiffEngine(TagEquality())
    held = math.nan

    assert not engine.diff(model(held, held), model(held, held)).has_changes
    changed = engine.diff(model(held, held), model(5.0, held))
    assert (len(changed.removed_objects), len(changed.added_objects)) == (1, 1)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (math.nan, 5.0),
        (5.0, math.nan),
        (math.inf, -math.inf),
        (math.nan, math.inf),
        (math.inf, 1.7e308),
    ],
    ids=["nan-5", "5-nan", "inf--inf", "nan-inf", "inf-big"],
)
def test_a_real_change_is_still_one(old, new):
    """In a quantity and in a plain float alike, and nothing else is reported with it."""
    diff = id_diff(model(old, old, low=math.nan), model(new, new, low=math.nan))

    assert set(changes(diff)) == {("C1", "upperLimitDesignPressure"), ("D1", "maxX")}
    old_plain, new_plain = changes(diff)[("D1", "maxX")]
    assert repr(old_plain) == repr(old) and repr(new_plain) == repr(new)


def test_the_payload_is_strict_json_that_keeps_the_numbers():
    diff = id_diff(model(math.nan, math.inf), model(5.0, -math.inf))

    payload = diff.model_dump(mode="json")
    text = strict(payload)

    assert json.loads(diff.model_dump_json()) == payload
    by_attribute = {
        change["attribute_name"]: change
        for entry in payload["modified_objects"]
        for change in entry["changes"]
    }
    pressure = by_attribute["upperLimitDesignPressure"]
    assert pressure["old_value"]["data"]["data"]["value"] == "NaN"
    assert pressure["new_value"]["data"]["data"]["value"] == 5.0
    assert (by_attribute["maxX"]["old_value"], by_attribute["maxX"]["new_value"]) == (
        "Infinity",
        "-Infinity",
    )
    assert "null" not in text.replace('"tag": null', "")


def test_a_payload_read_back_dumps_the_same():
    payload = id_diff(model(math.nan, math.inf), model(5.0, -math.inf)).model_dump(mode="json")

    again = DiffResult.model_validate(json.loads(strict(payload))).model_dump(mode="json")

    assert again == payload


def test_a_vector_is_compared_value_by_value():
    """A fraction not known may be a NaN in a loaded file; position by position, as ever."""

    def held(values) -> QualifiedValue:
        vector = PhysicalQuantityVector(values=list(map(fresh, values)), unit=RatioUnit.FRACTION)
        return QualifiedValue(id="Q1", value=vector)

    engine = PyDexpiDiffEngine(id_equality)
    same = engine.diff_objects(held([math.nan, 0.5]), held([math.nan, 0.5]))
    swapped = engine.diff_objects(held([math.nan, 0.5]), held([0.5, math.nan]))

    assert not same.has_changes
    assert [change.attribute_name for change in swapped.modified_objects[0].changes] == ["value"]
