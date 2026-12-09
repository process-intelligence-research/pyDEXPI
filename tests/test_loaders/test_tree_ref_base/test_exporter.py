"""Tests for pydexpi.loaders.tree_ref_base.exporter."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Literal

import pytest

import pydexpi.toolkits.base_model_utils as bmu
from pydexpi.loaders.tree_ref_base.exporter import TreeReferenceExporter, _canonical_sort_key
from pydexpi.pydexpi_classes.pydexpi_classes import PyDexpiDataTypeBaseModel


@dataclass
class DummySerializationElement:
    """Record exporter calls for assertions."""

    id_value: str | None = None
    dexpi_class: tuple[str, str, str] | None = None
    comp_attributes: dict[str, Any] | None = None
    reference_attributes: dict[str, Any] | None = None
    data_attributes: dict[str, Any] | None = None
    child_calls: list[tuple[str, Any]] = field(default_factory=list)

    def set_id(self, id: str | None) -> None:
        self.id_value = id

    def set_dexpi_class(
        self,
        base_class: Literal["PyDexpiBaseModel", "PyDexpiDataTypeBaseModel", "Undefined"],
        class_name: str,
        class_uri: str,
    ) -> None:
        self.dexpi_class = (base_class, class_name, class_uri)

    def set_comp_attributes(self, attributes: dict[str, Any]) -> None:
        self.comp_attributes = attributes

    def set_reference_pointers(self, attributes: dict[str, Any]) -> None:
        self.reference_attributes = attributes

    def set_data_attributes(self, attributes: dict[str, Any]) -> None:
        self.data_attributes = attributes

    def to_string_serialization(self) -> str:
        return "<dummy />"


@dataclass
class DummyDataTypeSerializationElement(DummySerializationElement):
    """Record data-type serializer calls separately when needed."""


@dataclass
class DummyModel:
    """Simple object that mimics a pyDEXPI model for exporter tests."""

    id: str | None = None
    compositionChild: Any = None
    compositionChildren: list[Any] | None = None
    referenceTarget: Any = None
    referenceTargets: list[Any] | None = None
    quantity: Any = None
    quantityList: list[Any] | None = None


class DummyEnum(Enum):
    """Simple enum for primitive data attribute coverage."""

    VALUE = "value"


class DummyNestedDataType(PyDexpiDataTypeBaseModel):
    """Simple nested data object used to exercise recursive data serialization."""

    uri: str = "nested://value"
    nestedValue: str = "nested"


def test_serializer_uses_factories_and_serializes_nested_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Serialize with composition, reference, and data attributes."""

    exporter = TreeReferenceExporter(
        id_canonicalization=True,
        serialization_element_factory=DummySerializationElement,
        dt_element_factory=DummyDataTypeSerializationElement,
    )

    root = DummyModel(
        id="root-1",
        compositionChild=DummyModel(id="child-1"),
        compositionChildren=[DummyModel(id="child-2"), DummyModel(id="child-1")],
        referenceTarget=DummyModel(id="ref-1"),
        referenceTargets=[DummyModel(id="ref-2"), DummyModel(id="ref-1")],
        quantity=DummyNestedDataType(),
        quantityList=[DummyNestedDataType(uri="nested://b"), DummyNestedDataType(uri="nested://a")],
    )

    monkeypatch.setattr(
        bmu,
        "get_composition_attributes",
        lambda obj, standard_fields_only=False: {
            "compositionChild": obj.compositionChild,
            "compositionChildren": obj.compositionChildren,
        },
    )
    monkeypatch.setattr(
        bmu,
        "get_reference_attributes",
        lambda obj, standard_fields_only=False: {
            "referenceTarget": obj.referenceTarget,
            "referenceTargets": obj.referenceTargets,
        },
    )
    monkeypatch.setattr(
        bmu,
        "get_data_attributes",
        lambda obj, standard_fields_only=False: (
            {"quantity": obj.quantity, "quantityList": obj.quantityList}
            if hasattr(obj, "quantity")
            else {"nestedValue": obj.nestedValue}
        ),
    )

    serialized = exporter.serialize(root)

    assert isinstance(serialized, DummySerializationElement)
    assert serialized.id_value == "root-1"
    assert serialized.dexpi_class == ("PyDexpiBaseModel", "DummyModel", "")
    assert [child.id_value for child in serialized.comp_attributes["compositionChildren"]] == [
        "child-1",
        "child-2",
    ]
    assert serialized.reference_attributes["referenceTarget"] == "ref-1"
    assert serialized.reference_attributes["referenceTargets"] == ["ref-1", "ref-2"]
    assert isinstance(serialized.data_attributes["quantity"], DummyDataTypeSerializationElement)
    assert serialized.data_attributes["quantity"].dexpi_class == (
        "PyDexpiDataTypeBaseModel",
        "DummyNestedDataType",
        "nested://value",
    )
    assert [item.id_value for item in serialized.data_attributes["quantityList"]] == [None, None]
    assert {item.dexpi_class[2] for item in serialized.data_attributes["quantityList"]} == {
        "nested://a",
        "nested://b",
    }


def test_id_helpers() -> None:
    """Cover the id helper and the canonical sort key.

    The key of a value without an id is its class and ``repr``, never ``hash()``: that sorted
    floats by their hash rather than their value, and data types by a hash salted per process.
    """

    date_value = datetime(2024, 1, 1, 12, 0, 0)

    assert TreeReferenceExporter._get_id(DummyModel(id="x")) == "x"
    assert _canonical_sort_key(DummyModel(id="y")) == "y"
    assert _canonical_sort_key(DummyEnum.VALUE) == f"DummyEnum:{DummyEnum.VALUE!r}"
    assert _canonical_sort_key(date_value) == f"datetime:{date_value!r}"
    assert sorted([10.0, 9.0, 2.5], key=_canonical_sort_key) == [10.0, 2.5, 9.0]  # by text
