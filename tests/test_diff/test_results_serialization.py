"""The DiffResult is a versioned, machine-readable artifact.

These tests pin the serialization contract: a diff dumps to plain JSON, reads back, and dumps to
the same payload again; values are written in the shared wire form; and the metadata travelling
with a result (format version, matching, order tracking) says how to read it.
"""

from __future__ import annotations

import datetime
import json

import pytest

from pydexpi.diff import (
    DIFF_FORMAT_VERSION,
    AddedObject,
    AttributeChange,
    DiffResult,
    ModifiedObject,
    MovedObject,
    PyDexpiDiffEngine,
    RemovedObject,
    TagEquality,
    id_diff,
)
from pydexpi.pydexpi_classes.pydexpi_classes import (
    PhysicalQuantity,
    PressureAbsoluteUnit,
)


@pytest.fixture()
def edited_pair(loaded_example_dexpi):
    """The reference P&ID and a copy with data, reference, metadata and graphics edits."""
    old = loaded_example_dexpi
    new = old.model_copy(deep=True)
    new.conceptualModel.taggedPlantItems[0].tagName = "RENAMED"
    new.exportDateTime = datetime.datetime(2030, 1, 1, 12, 0)
    del new.conceptualModel.taggedPlantItems[-1]
    new.diagram.groups.reverse()
    return old, new


def _json(payload) -> str:
    return json.dumps(payload, sort_keys=True)


def test_dump_is_plain_json(edited_pair):
    """A diff of real models, live references included, dumps to plain JSON."""
    diff = id_diff(*edited_pair, track_order=True)
    json.dumps(diff.model_dump(mode="json"))
    # Python mode writes the wire form too, so it never walks into live reference cycles.
    json.dumps(diff.model_dump())


def test_round_trip_is_stable(edited_pair):
    """dump -> validate -> dump gives the identical payload."""
    payload = id_diff(*edited_pair, track_order=True).model_dump(mode="json")
    again = DiffResult.model_validate(payload).model_dump(mode="json")
    assert _json(again) == _json(payload)
    # And through a JSON string, as it would cross a process boundary.
    assert _json(DiffResult.model_validate_json(json.dumps(payload)).model_dump(mode="json")) == (
        _json(payload)
    )


def test_serialization_is_deterministic(edited_pair):
    """Two diffs of the same pair serialize identically."""
    first = id_diff(*edited_pair, track_order=True).model_dump(mode="json")
    second = id_diff(*edited_pair, track_order=True).model_dump(mode="json")
    assert _json(first) == _json(second)


def test_metadata_travels_with_the_result(edited_pair):
    """Format version, matching and order tracking are part of the payload."""
    payload = id_diff(*edited_pair, track_order=True).model_dump(mode="json")
    assert payload["format_version"] == DIFF_FORMAT_VERSION == "3"
    assert payload["matching"] == "id"
    assert payload["track_order"] is True


def test_format_2_payload_reads_back_as_not_computed(simple_dexpi_model_factory):
    """A format-2 payload has no connectivity section; it reads as None, not as no change."""
    model = simple_dexpi_model_factory()
    payload = id_diff(model, model).model_dump(mode="json")
    payload.pop("connectivity")
    payload["format_version"] = "2"
    result = DiffResult.model_validate(payload)
    assert result.format_version == "2"
    assert result.connectivity is None


def test_matching_is_labelled_not_named(simple_dexpi_model_factory):
    """The strategy is labelled id / tag / custom, never by a callable's name."""
    model = simple_dexpi_model_factory()
    assert id_diff(model, model).matching == "id"
    assert PyDexpiDiffEngine(TagEquality()).diff(model, model).matching == "tag"
    assert PyDexpiDiffEngine(lambda a, b: a.id == b.id).diff(model, model).matching == "custom"


def test_payload_has_no_timestamp_of_its_own(simple_dexpi_model_factory):
    """Nothing nondeterministic is added: an empty diff is exactly its metadata and four lists."""
    model = simple_dexpi_model_factory()
    assert id_diff(model, model).model_dump(mode="json") == {
        "format_version": "3",
        "matching": "id",
        "track_order": False,
        "moved_objects": [],
        "added_objects": [],
        "removed_objects": [],
        "modified_objects": [],
        "connectivity": {"added": [], "removed": [], "rewired": []},
    }


class TestValueWireForm:
    """AttributeChange values are live in memory and written in the shared wire form."""

    def test_reference_is_written_as_an_id(self, simple_pns_factory):
        target = simple_pns_factory().items[0]
        change = AttributeChange(
            attribute_name="sourceItem", old_value=None, new_value=target, category="reference"
        )
        assert change.new_value is target  # live in memory
        assert change.model_dump(mode="json")["new_value"] == target.id

    def test_reference_list_is_written_as_sorted_ids(self, simple_pns_factory):
        items = simple_pns_factory().items
        change = AttributeChange(
            attribute_name="refs",
            old_value=[],
            new_value=list(reversed(items)),
            category="reference",
        )
        assert change.model_dump(mode="json")["new_value"] == sorted(item.id for item in items)

    def test_composition_reorder_keeps_its_order(self):
        change = AttributeChange(
            attribute_name="groups",
            old_value=["b", "a"],
            new_value=["a", "b"],
            category="composition",
        )
        assert change.model_dump(mode="json")["old_value"] == ["b", "a"]

    def test_data_values_use_the_value_codec(self):
        quantity = PhysicalQuantity(value=10.0, unit=PressureAbsoluteUnit.BAR)
        change = AttributeChange(
            attribute_name="designPressure", old_value=None, new_value=quantity
        )
        dumped = change.model_dump(mode="json")["new_value"]
        assert dumped["dexpi_class"] == "PhysicalQuantity"
        assert dumped["data"]["data"]["value"] == 10.0

    def test_enum_and_datetime(self):
        change = AttributeChange(
            attribute_name="x",
            old_value=PressureAbsoluteUnit.BAR,
            new_value=datetime.datetime(2026, 1, 2, 3, 4, 5),
        )
        dumped = change.model_dump(mode="json")
        assert dumped["old_value"] == PressureAbsoluteUnit.BAR.value
        assert dumped["new_value"] == "2026-01-02T03:04:05"


class TestEntriesStayCompatible:
    """The Pydantic entries keep the dataclass-era construction and behaviour."""

    def test_keyword_construction_and_attribute_access(self):
        added = AddedObject(object_id="p-1", object_type="Pump", tag="P-101")
        assert (added.object_id, added.object_type, added.tag) == ("p-1", "Pump", "P-101")

    def test_entries_are_frozen(self):
        removed = RemovedObject(object_id="p-1", object_type="Pump")
        with pytest.raises(ValueError, match="frozen"):
            removed.object_id = "p-2"

    def test_hand_built_entry_is_classified_by_class(self):
        """Without a location, the domain comes from the class -- MetaData included."""
        assert AddedObject(object_id="1", object_type="Pump").domain == "conceptual"
        assert AddedObject(object_id="1", object_type="PipingNodePosition").domain == "graphics"
        assert AddedObject(object_id="1", object_type="MetaData").domain == "metadata"

    def test_has_properties_on_hand_built_results(self):
        result = DiffResult(
            modified_objects=[
                ModifiedObject(object_id_1="1", object_id_2="1", object_type="Diagram")
            ],
            moved_objects=[MovedObject(object_id_1="2", object_id_2="2", object_type="Pump")],
        )
        assert result.has_changes
        assert result.has_semantic_changes
        assert result.has_graphic_changes
        assert not result.has_metadata_changes
