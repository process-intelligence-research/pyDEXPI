"""Tests for pydexpi.loaders.tree_ref_base.loader."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import pytest
from pydantic import ValidationError

import pydexpi.pydexpi_classes as pydexpi_package_classes
import pydexpi.pydexpi_classes.pydexpi_classes as pydexpi_model_classes
import pydexpi.toolkits.base_model_utils as bmu
from pydexpi.loaders.error_registry import ErrorRegistry, InternalParserError, SourceLocation
from pydexpi.loaders.tree_ref_base.loader import (
    ElementBuilder,
    LocatableDeserializationElement,
    TreeReferenceLoader,
)


@dataclass
class DummyModel:
    """Simple object used to stand in for pyDEXPI classes."""

    id: str | None = None
    child: Any = None
    optional_ref: Any = None
    data_value: Any = None


@dataclass
class DummyDataType:
    """Simple data-type object for nested data attribute coverage."""

    payload: str = "payload"


@dataclass
class DummyElement:
    """Tree-reference element used to drive loader behavior."""

    element_id: str | None
    class_name: str
    comp_attrs: dict[str, Any]
    ref_attrs: dict[str, Any]
    data_attrs: dict[str, Any]

    def get_id(self) -> str | None:
        """Return element id."""
        return self.element_id

    def get_dexpi_class(self) -> str:
        """Return mapped class name."""
        return self.class_name

    def get_composition_attributes(self) -> dict[str, Any]:
        """Return compositional attributes."""
        return self.comp_attrs

    def get_reference_attributes(self) -> dict[str, Any]:
        """Return reference attributes."""
        return self.ref_attrs

    def get_data_attributes(self) -> dict[str, Any]:
        """Return data attributes."""
        return self.data_attrs

    @classmethod
    def load_from_string(cls, data: str) -> DummyElement:
        """Create element from serialized payload (unused in tests)."""
        raise NotImplementedError(data)


def _configure_dummy_class_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch class lookup paths used by loader and builder."""
    monkeypatch.setattr(pydexpi_model_classes, "DummyModel", DummyModel, raising=False)
    monkeypatch.setattr(pydexpi_package_classes, "DummyModel", DummyModel, raising=False)
    monkeypatch.setattr(pydexpi_model_classes, "DummyDataType", DummyDataType, raising=False)
    monkeypatch.setattr(pydexpi_package_classes, "DummyDataType", DummyDataType, raising=False)


def _configure_field_maps_without_required_refs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Configure helper functions for DummyModel with optional references only."""
    monkeypatch.setattr(
        bmu,
        "get_composition_attributes_from_class",
        lambda _class_type: ["child"],
    )
    monkeypatch.setattr(
        bmu,
        "get_data_attributes_from_class",
        lambda _class_type: ["data_value"],
    )
    monkeypatch.setattr(
        bmu,
        "get_reference_attributes_from_class",
        lambda _class_type: ["optional_ref"],
    )
    monkeypatch.setattr(bmu, "attribute_is_required", lambda _class_type, _field: False)


class TestElementBuilder:
    """Tests for ElementBuilder compose and reference behavior."""

    def test_compose_registers_object_and_marks_composed(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Compose should create object, register it, and expose parsed object."""
        _configure_dummy_class_resolution(monkeypatch)
        _configure_field_maps_without_required_refs(monkeypatch)

        element = DummyElement("root-1", "DummyModel", {}, {}, {})
        registry: dict[str, DummyModel] = {}
        builder = ElementBuilder(element, registry, ErrorRegistry())

        builder.compose()

        parsed = builder.get_parsed_object()
        assert isinstance(parsed, DummyModel)
        assert parsed.id == "root-1"
        assert registry["root-1"] is parsed
        assert builder.get_element_id() == "root-1"

    def test_establish_references_requires_compose_first(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Reference pass should fail before compose."""
        _configure_dummy_class_resolution(monkeypatch)
        element = DummyElement("root-1", "DummyModel", {}, {}, {})
        builder = ElementBuilder(element, {}, ErrorRegistry())

        with pytest.raises(InternalParserError, match="before object has been composed"):
            builder.establish_references()

    def test_establish_references_sets_optional_reference(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Reference pass should resolve optional refs from registry after compose."""
        _configure_dummy_class_resolution(monkeypatch)
        _configure_field_maps_without_required_refs(monkeypatch)

        target = DummyModel(id="ref-1")
        registry: dict[str, DummyModel] = {"ref-1": target}
        element = DummyElement("root-1", "DummyModel", {}, {"optional_ref": "ref-1"}, {})
        errors = ErrorRegistry()
        builder = ElementBuilder(element, registry, errors)

        builder.compose()
        builder.establish_references()

        parsed = builder.get_parsed_object()
        assert isinstance(parsed, DummyModel)
        assert parsed.optional_ref is target
        assert errors.get_errors() == []

    def test_establish_references_logs_missing_optional_reference(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Missing optional ref should be logged and field should remain unchanged."""
        _configure_dummy_class_resolution(monkeypatch)
        _configure_field_maps_without_required_refs(monkeypatch)

        element = DummyElement("root-1", "DummyModel", {}, {"optional_ref": "missing"}, {})
        errors = ErrorRegistry()
        builder = ElementBuilder(element, {}, errors)

        builder.compose()
        builder.establish_references()

        parsed = builder.get_parsed_object()
        assert isinstance(parsed, DummyModel)
        assert parsed.optional_ref is None
        logged = errors.get_errors()
        assert len(logged) == 1
        assert "during reference pass" in logged[0].message


class TestTreeReferenceLoader:
    """Tests for TreeReferenceLoader orchestration behavior."""

    def test_reset_clears_registries(self) -> None:
        """Reset should clear object and element registries."""
        loader = TreeReferenceLoader[DummyElement]()
        loader.object_registry["x"] = DummyModel(id="x")
        loader.element_registry["x"] = DummyElement("x", "DummyModel", {}, {}, {})

        loader.reset()

        assert loader.object_registry == {}
        assert loader.element_registry == {}

    def test_load_composes_tree_and_establishes_optional_reference(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Load should compose children first and resolve optional refs in second pass."""
        _configure_dummy_class_resolution(monkeypatch)
        _configure_field_maps_without_required_refs(monkeypatch)
        loader = TreeReferenceLoader[DummyElement]()

        child = DummyElement("child-1", "DummyModel", {}, {}, {})
        root = DummyElement(
            "root-1",
            "DummyModel",
            {"child": child},
            {"optional_ref": "child-1"},
            {},
        )

        loaded = loader.load(root)

        assert isinstance(loaded, DummyModel)
        assert loaded.id == "root-1"
        assert isinstance(loaded.child, DummyModel)
        assert loaded.child.id == "child-1"
        assert loaded.optional_ref is loader.object_registry["child-1"]
        assert loader.error_registry.get_errors() == []

    def test_load_decodes_nested_data_types(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Load should unpack nested data-type elements through the data helper."""
        _configure_dummy_class_resolution(monkeypatch)
        loader = TreeReferenceLoader[DummyElement]()

        nested_data = DummyElement(None, "DummyDataType", {}, {}, {"payload": "decoded"})
        root = DummyElement("root-1", "DummyModel", {}, {}, {"data_value": nested_data})

        monkeypatch.setattr(bmu, "get_composition_attributes_from_class", lambda _class_type: [])

        def _data_fields(class_type: type[Any]) -> list[str]:
            if class_type is DummyModel:
                return ["data_value"]
            if class_type is DummyDataType:
                return ["payload"]
            return []

        monkeypatch.setattr(bmu, "get_data_attributes_from_class", _data_fields)
        monkeypatch.setattr(bmu, "get_reference_attributes_from_class", lambda _class_type: [])
        monkeypatch.setattr(bmu, "attribute_is_required", lambda _class_type, _field: False)

        loaded = loader.load(root)

        assert isinstance(loaded, DummyModel)
        assert isinstance(loaded.data_value, DummyDataType)
        assert loaded.data_value.payload == "decoded"
        assert loader.error_registry.get_errors() == []

    def test_extend_dependencies_with_required_refs_propagates_to_dependencies(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Required references should be copied to dependent builders."""
        _configure_dummy_class_resolution(monkeypatch)
        _configure_field_maps_without_required_refs(monkeypatch)

        loader = TreeReferenceLoader[DummyElement]()
        root = ElementBuilder(DummyElement("root-1", "DummyModel", {}, {}, {}), {}, ErrorRegistry())
        child = ElementBuilder(
            DummyElement("child-1", "DummyModel", {}, {}, {}), {}, ErrorRegistry()
        )

        monkeypatch.setattr(
            root,
            "get_required_reference_attributes",
            lambda: {"optional_ref": "child-1"},
        )
        monkeypatch.setattr(child, "get_required_reference_attributes", dict)

        collected: dict[ElementBuilder, list[ElementBuilder]] = {root: [], child: []}
        loader._extend_dependencies_with_required_refs(collected)

        assert collected[root] == [child]

    def test_extract_composition_chain_logs_cycle_warning(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Cycle fallback branch should log warning and still return all builders."""
        _configure_dummy_class_resolution(monkeypatch)
        _configure_field_maps_without_required_refs(monkeypatch)

        loader = TreeReferenceLoader[DummyElement]()
        a = ElementBuilder(DummyElement("a", "DummyModel", {}, {}, {}), {}, ErrorRegistry())
        b = ElementBuilder(DummyElement("b", "DummyModel", {}, {}, {}), {}, ErrorRegistry())

        cycle_graph: dict[ElementBuilder, list[ElementBuilder]] = {a: [b], b: [a]}
        chain = loader._extract_composition_chain(cycle_graph)

        assert len(chain) == 2
        warnings = loader.error_registry.get_errors()
        assert len(warnings) == 1
        assert "Cyclic dependency detected" in warnings[0].message


@dataclass
class LocatableDummyElement(DummyElement):
    """Tree-reference element that can report where it came from."""

    location: SourceLocation = field(default_factory=SourceLocation)

    def get_source_location(self) -> SourceLocation:
        """Return the configured location."""
        return self.location


class TestSourceLocationPlumbing:
    """Test that element locations reach the errors registered against them."""

    def test_element_without_the_hook_still_loads(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that the location capability stayed optional rather than becoming required."""
        _configure_dummy_class_resolution(monkeypatch)
        _configure_field_maps_without_required_refs(monkeypatch)

        registry = ErrorRegistry()
        element = DummyElement("plain-1", "DummyModel", {}, {"missing_ref": "absent"}, {})
        builder = ElementBuilder(element, {}, registry)

        assert not isinstance(element, LocatableDeserializationElement)
        assert builder._source_location == SourceLocation()

        builder.compose()
        builder.establish_references()

        errors = registry.get_errors()
        assert errors
        assert all(error.element is None for error in errors)
        assert all(error.xpath is None for error in errors)
        assert all(error.line is None for error in errors)
        assert all(error.column is None for error in errors)

    def test_element_with_the_hook_locates_its_errors(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that a locatable element stamps its location onto every error it produces."""
        _configure_dummy_class_resolution(monkeypatch)
        _configure_field_maps_without_required_refs(monkeypatch)

        registry = ErrorRegistry()
        location = SourceLocation(element="Object", xpath="/Model/Object[2]", line=42)
        element = LocatableDummyElement(
            "located-1", "DummyModel", {}, {"missing_ref": "absent"}, {}, location=location
        )
        builder = ElementBuilder(element, {}, registry)

        builder.compose()
        builder.establish_references()

        errors = registry.get_errors()
        assert errors
        assert all(error.element == "Object" for error in errors)
        assert all(error.xpath == "/Model/Object[2]" for error in errors)
        assert all(error.line == 42 for error in errors)


class _RaisingModel:
    """Base for stand-in classes whose constructor fails in a specific way."""

    exception: Exception

    def __init__(self, **_kwargs: Any) -> None:
        raise type(self).exception


class ValueErrorModel(_RaisingModel):
    """Stands in for a class whose validator rejects the input with a plain ValueError."""

    exception = ValueError("tag name must not be empty")


class TypeErrorModel(_RaisingModel):
    """Stands in for a class called with an argument of the wrong type."""

    exception = TypeError("unexpected keyword argument")


class AttributeErrorModel(_RaisingModel):
    """Stands in for an implementation bug surfacing during instantiation."""

    exception = AttributeError("'NoneType' object has no attribute 'nodes'")


class ValidationErrorModel:
    """Stands in for a Pydantic model rejecting the input with a ValidationError."""

    def __init__(self, **_kwargs: Any) -> None:
        raise ValidationError.from_exception_data("ValidationErrorModel", [])


def _configure_raising_class(monkeypatch: pytest.MonkeyPatch, class_type: type) -> None:
    """Resolve the name "DummyModel" to a class that fails on instantiation."""
    monkeypatch.setattr(pydexpi_model_classes, "DummyModel", class_type, raising=False)
    monkeypatch.setattr(pydexpi_package_classes, "DummyModel", class_type, raising=False)


class TestInstantiationErrorHandling:
    """Which exceptions from `class_type(**kwargs)` are registered and which propagate.

    The loader's contract is degrade-and-continue: a malformed document should populate the
    ErrorRegistry rather than abort the load. That only holds for exceptions that actually
    indicate bad input. An AttributeError points at a bug in pyDEXPI itself, so converting it
    into a registry entry would hide the defect behind a plausible-looking parse error.
    """

    @pytest.mark.parametrize(
        ("class_type", "expected_fragment"),
        [
            (ValueErrorModel, "tag name must not be empty"),
            (TypeErrorModel, "unexpected keyword argument"),
            (ValidationErrorModel, "validation error"),
        ],
        ids=["value-error", "type-error", "validation-error"],
    )
    def test_bad_input_is_registered_and_composition_continues(
        self,
        monkeypatch: pytest.MonkeyPatch,
        class_type: type,
        expected_fragment: str,
    ) -> None:
        """Input-shaped failures are recorded, and the builder still completes its pass."""
        _configure_raising_class(monkeypatch, class_type)
        _configure_field_maps_without_required_refs(monkeypatch)

        element = DummyElement("root-1", "DummyModel", {}, {}, {})
        errors = ErrorRegistry()
        builder = ElementBuilder(element, {}, errors)

        builder.compose()

        # compose() returned rather than raised, and marked itself composed — so a caller
        # iterating over sibling elements carries on to the next one.
        assert builder.get_parsed_object() is None

        logged = errors.get_errors()
        assert len(logged) == 1
        assert "Error instantiating object root-1" in logged[0].message
        assert expected_fragment in logged[0].message.lower()

    def test_attribute_error_propagates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An implementation bug must stay visible instead of becoming a registry entry."""
        _configure_raising_class(monkeypatch, AttributeErrorModel)
        _configure_field_maps_without_required_refs(monkeypatch)

        element = DummyElement("root-1", "DummyModel", {}, {}, {})
        errors = ErrorRegistry()
        builder = ElementBuilder(element, {}, errors)

        with pytest.raises(AttributeError, match="has no attribute 'nodes'"):
            builder.compose()

        assert errors.get_errors() == []

    def test_load_survives_a_failing_element(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A ValueError on one element does not abort the load of the rest of the tree."""
        _configure_dummy_class_resolution(monkeypatch)
        _configure_field_maps_without_required_refs(monkeypatch)

        # Only the child resolves to the failing class; the root stays a DummyModel.
        monkeypatch.setattr(pydexpi_model_classes, "FailingModel", ValueErrorModel, raising=False)
        monkeypatch.setattr(pydexpi_package_classes, "FailingModel", ValueErrorModel, raising=False)

        loader = TreeReferenceLoader[DummyElement]()
        child = DummyElement("child-1", "FailingModel", {}, {}, {})
        root = DummyElement("root-1", "DummyModel", {"child": child}, {}, {})

        loaded = loader.load(root)

        # The root was still built, and the failure is recoverable from the registry.
        assert isinstance(loaded, DummyModel)
        assert loaded.id == "root-1"
        messages = [entry.message for entry in loader.error_registry.get_errors()]
        assert any("Error instantiating object child-1" in message for message in messages)


class TestRegisteredFailuresAreQuiet:
    """A failure that reaches the ErrorRegistry must not also reach a consumer's log.

    `logging.NullHandler()` on the package root only silences consumers that have *not*
    configured logging; it does not stop propagation. A consumer that calls
    `logging.basicConfig()` sees everything pyDEXPI emits at their default level, so
    logging a handled, registered, recoverable condition at WARNING or above would put a
    traceback in their log once per malformed element. See CONTRIBUTING.md.
    """

    def test_registered_failure_logs_at_debug_and_nothing_louder(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The traceback stays available at DEBUG and invisible above it."""
        _configure_raising_class(monkeypatch, ValueErrorModel)
        _configure_field_maps_without_required_refs(monkeypatch)

        element = DummyElement("root-1", "DummyModel", {}, {}, {})
        errors = ErrorRegistry()
        builder = ElementBuilder(element, {}, errors)

        with caplog.at_level(logging.DEBUG, logger="pydexpi"):
            builder.compose()

        # The failure did happen and is on the caller-facing channel.
        assert len(errors.get_errors()) == 1

        pydexpi_records = [r for r in caplog.records if r.name.startswith("pydexpi")]

        # Nothing a consumer would see at their default level.
        assert [r for r in pydexpi_records if r.levelno >= logging.WARNING] == []

        # But the traceback is recoverable by turning DEBUG on.
        debug_records = [r for r in pydexpi_records if r.levelno == logging.DEBUG]
        assert any(
            "Error instantiating object root-1" in r.getMessage() and r.exc_info
            for r in debug_records
        )


class TestWhatADiscardedObjectTakesAlong:
    """The entry for an object that is not built names the built objects composed under it.

    Those objects were composed before their parent, as every child is, and nothing holds them
    once the parent is refused. Before, only the parent was named, so the loss of a child showed
    nowhere: a strict load of bpmn2dexpi lost twelve ``Composition`` s that way
    (``test_process_model_loading.py`` pins the corpus).
    """

    @staticmethod
    def _load(monkeypatch: pytest.MonkeyPatch, root: DummyElement) -> list[str]:
        _configure_dummy_class_resolution(monkeypatch)
        _configure_field_maps_without_required_refs(monkeypatch)
        monkeypatch.setattr(pydexpi_model_classes, "FailingModel", ValueErrorModel, raising=False)
        monkeypatch.setattr(pydexpi_package_classes, "FailingModel", ValueErrorModel, raising=False)
        loader = TreeReferenceLoader[DummyElement]()
        loader.load(DummyElement("top", "DummyModel", {"child": root}, {}, {}))
        # Without the reference pass's own note on each object that was not built.
        return [
            entry.message
            for entry in loader.error_registry.get_errors()
            if "in reference pass is None" not in entry.message
        ]

    def test_a_refused_object_names_what_was_built_under_it(self, monkeypatch) -> None:
        """Named by the id the document gives; an object without one is counted by class."""
        grandchild = DummyElement(None, "DummyModel", {}, {}, {})
        child = DummyElement("child-1", "DummyModel", {"child": grandchild}, {}, {})
        sibling = DummyElement("child-2", "DummyModel", {}, {}, {})
        parent = DummyElement("parent-1", "FailingModel", {"child": [child, sibling]}, {}, {})

        (message,) = self._load(monkeypatch, parent)

        assert message.startswith("Error instantiating object parent-1: ")
        assert message.endswith(
            "\nNot loaded with it: the 3 object(s) composed under it -- DummyModel 'child-1'; "
            "DummyModel 'child-2'; 1 DummyModel without an id."
        )

    def test_an_object_that_was_not_built_is_named_by_its_own_entry(self, monkeypatch) -> None:
        """The walk stops at a child refused itself, whose entry names what it took along."""
        grandchild = DummyElement("grandchild-1", "DummyModel", {}, {}, {})
        child = DummyElement("child-1", "FailingModel", {"child": grandchild}, {}, {})
        parent = DummyElement("parent-1", "FailingModel", {"child": child}, {}, {})

        of_child, of_parent = self._load(monkeypatch, parent)

        assert of_child.startswith("Error instantiating object child-1: ")
        assert of_child.endswith(
            "\nNot loaded with it: the 1 object(s) composed under it -- DummyModel 'grandchild-1'."
        )
        assert of_parent.startswith("Error instantiating object parent-1: ")
        assert "Not loaded with it" not in of_parent

    def test_an_object_of_an_unknown_class_names_them_too(self, monkeypatch) -> None:
        child = DummyElement("child-1", "DummyModel", {}, {}, {})
        parent = DummyElement("parent-1", "NoSuchClass", {"child": child}, {}, {})

        messages = self._load(monkeypatch, parent)

        unknown, not_composed = messages
        assert (
            unknown == "Unknown DEXPI class: NoSuchClass. Object parent-1 cannot be instantiated."
        )
        assert not_composed == (
            "Cannot compose object for element parent-1 due to unknown DEXPI class. Not loaded "
            "with it: the 1 object(s) composed under it -- DummyModel 'child-1'."
        )

    def test_a_field_the_class_does_not_have_names_what_is_under_it(self, monkeypatch) -> None:
        """An ignored composition field loses its objects just the same."""
        stray = DummyElement("stray-1", "DummyModel", {}, {}, {})
        parent = DummyElement("parent-1", "DummyModel", {"children": [stray]}, {}, {})

        (message,) = self._load(monkeypatch, parent)

        assert message == (
            "Field 'children' is not a valid compositional attribute for class DummyModel and "
            "will be ignored. Not loaded with it: the 1 object(s) composed under it -- "
            "DummyModel 'stray-1'."
        )

    def test_nothing_is_added_when_nothing_built_is_lost(self, monkeypatch) -> None:
        (message,) = self._load(monkeypatch, DummyElement("parent-1", "FailingModel", {}, {}, {}))

        assert message == "Error instantiating object parent-1: tag name must not be empty"

    def test_a_long_list_names_the_first_ten_and_counts_the_rest(self, monkeypatch) -> None:
        children = [DummyElement(f"child-{n}", "DummyModel", {}, {}, {}) for n in range(1, 14)]
        parent = DummyElement("parent-1", "FailingModel", {"child": children}, {}, {})

        (message,) = self._load(monkeypatch, parent)

        assert "the 13 object(s) composed under it -- DummyModel 'child-1'; " in message
        assert message.endswith("DummyModel 'child-10'; 3 more with an id.")
