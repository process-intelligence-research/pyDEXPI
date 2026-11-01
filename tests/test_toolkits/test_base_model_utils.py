"""This test module contains tests for the base_model_utils module"""

import pkgutil
from enum import Enum

import pytest
from pydantic import BaseModel, Field

from pydexpi.pydexpi_classes import (
    ActuatingElectricalLocation,
    ActuatingSystem,
    Diagram,
    EquipmentTagNameLabel,
    PipingNetworkSegment,
    PipingNodePosition,
    ProcessEquipment,
    PyDexpiBaseModel,
    SensingLocation,
    Static,
)
from pydexpi.pydexpi_classes.core.diagram import FillStyle
from pydexpi.toolkits import base_model_utils as bmt


# Abstract mock classes for testing purposes
class AbstractMockItem(PyDexpiBaseModel):
    """Abstract mock item for testing attribute categorization.

    This class provides a minimal structure for testing DEXPI base model
    utilities without the complexity of real DEXPI classes.

    Attributes
    ----------
    uri : str
        The URI identifier for this mock item.
    """

    uri: str = "https://pyDEXPI.org/schemas/abstract/mockItem.py"


class AbstractMockTestModel(PyDexpiBaseModel):
    """Abstract mock model for testing base_model_utils functions.

    This class contains various types of attributes (composition, data, and reference)
    to test the attribute categorization functionality in the base_model_utils module.

    Attributes
    ----------
    uri : str
        The URI identifier for this mock model.
    items : list[AbstractMockItem]
        Compositional attribute containing a list of mock items.
    required_field1 : str
        Required data attribute for testing.
    required_field2 : AbstractMockItem
        Required reference attribute for testing.
    required_field3 : int
        Required field without category specification.
    optional_field1 : float | None
        Optional data attribute for testing.
    optional_field2 : AbstractMockItem | None
        Optional reference attribute for testing.
    optional_field3 : str | None
        Optional field without category specification.
    reference1 : AbstractMockItem | None
        First reference attribute for testing.
    reference2 : AbstractMockItem | None
        Second reference attribute for testing.
    """

    uri: str = "https://pyDEXPI.org/schemas/abstract/mockTestModel.py"

    # Compositional attributes:
    items: list[AbstractMockItem] = Field(
        default_factory=list, json_schema_extra={"attribute_category": "composition"}
    )
    other_items: list[AbstractMockItem] = Field(
        default_factory=list, json_schema_extra={"attribute_category": "composition"}
    )

    # Data attributes:
    required_field1: str = Field(..., json_schema_extra={"attribute_category": "data"})
    required_field2: AbstractMockItem = Field(
        ..., json_schema_extra={"attribute_category": "reference"}
    )
    required_field3: int
    optional_field1: float | None = Field(None, json_schema_extra={"attribute_category": "data"})
    optional_field2: AbstractMockItem | None = Field(
        None, json_schema_extra={"attribute_category": "reference"}
    )
    optional_field3: str | None = None

    # Reference attributes:
    reference1: AbstractMockItem | None = Field(
        None, json_schema_extra={"attribute_category": "reference"}
    )
    reference2: AbstractMockItem | None = Field(
        None, json_schema_extra={"attribute_category": "reference"}
    )


class InheritedMockTestModel(AbstractMockTestModel):
    """Inherited mock model to test attribute categorization in subclasses.

    This class inherits from AbstractMockTestModel and adds additional attributes
    to verify that the base_model_utils functions correctly handle inherited fields.

    Attributes
    ----------
    additional_items : list[AbstractMockItem]
        Additional compositional attribute for testing inheritance.
    additional_data : str | None
        Additional data attribute for testing inheritance.
    additional_reference : AbstractMockItem | None
        Additional reference attribute for testing inheritance.
    """

    additional_items: list[AbstractMockItem] = Field(
        default_factory=list, json_schema_extra={"attribute_category": "composition"}
    )


@pytest.fixture
def mock_test_object_factory():
    """Factory function for creating mock test objects.

    Returns
    -------
    callable
        A factory function that creates AbstractMockTestModel instances.
    """

    def _create_mock_test_object() -> AbstractMockTestModel:
        """Create a mock test object with the expected attributes.

        Returns
        -------
        AbstractMockTestModel
            A mock test object instance.
        """
        return AbstractMockTestModel(
            required_field1="Test String",
            required_field2=AbstractMockItem(),
            required_field3=42,
        )

    return _create_mock_test_object


def test_get_composition_attributes(mock_test_object_factory):
    """Test function to retrieve composition attributes.

    Parameters
    ----------
    mock_test_object_factory : callable
        Factory function for creating mock test objects.
    """
    # Define the expected set of composition attributes based on our mock model
    attributes = bmt.get_composition_attributes(mock_test_object_factory())
    # Check if all composition attributes were found
    comp_attrs = {"items", "other_items"}
    assert set(attributes) == comp_attrs


def test_get_reference_attributes(mock_test_object_factory):
    """Test function to retrieve reference attributes.

    Parameters
    ----------
    mock_test_object_factory : callable
        Factory function for creating mock test objects.
    """
    attributes = bmt.get_reference_attributes(mock_test_object_factory())
    # Define the expected set of reference attributes based on our mock model
    ref_attrs = {"required_field2", "optional_field2", "reference1", "reference2"}
    # Check if all reference attributes were found
    assert set(attributes) == ref_attrs


def test_get_data_attributes(mock_test_object_factory):
    """Test function to retrieve data attributes.

    Parameters
    ----------
    mock_test_object_factory : callable
        Factory function for creating mock test objects.
    """
    attributes = bmt.get_data_attributes(mock_test_object_factory())
    # Define the expected set of data attributes based on our mock model
    data_attrs = {"required_field1", "optional_field1"}
    # Check if all data attributes were found
    assert set(attributes) == data_attrs


def test_get_attributes_with_category(mock_test_object_factory):
    """Test the function get_attributes_with_category.

    This test is mostly covered by implementation functions with data, composition, and reference,
    but provides additional coverage for edge cases.

    Parameters
    ----------
    mock_test_object_factory : callable
        Factory function for creating mock test objects.
    """
    assert bmt._get_attributes_with_category(mock_test_object_factory(), "data")
    assert not bmt._get_attributes_with_category(mock_test_object_factory(), "something else")


def test_get_composition_attributes_from_class():
    """Test retrieval of composition attribute names from the class (schema-level)."""
    assert bmt.get_composition_attributes_from_class(AbstractMockTestModel) == {
        "items",
        "other_items",
    }


def test_get_reference_attributes_from_class():
    """Test retrieval of reference attribute names from the class (schema-level)."""
    assert bmt.get_reference_attributes_from_class(AbstractMockTestModel) == {
        "required_field2",
        "optional_field2",
        "reference1",
        "reference2",
    }


def test_get_data_attributes_from_class():
    """Test retrieval of data attribute names from the class (schema-level)."""
    assert bmt.get_data_attributes_from_class(AbstractMockTestModel) == {
        "required_field1",
        "optional_field1",
    }


def test_get_dexpi_class_from_uri() -> None:
    pns = PipingNetworkSegment()
    assert bmt.get_dexpi_class_from_uri(pns.uri) == PipingNetworkSegment

    equipment = ProcessEquipment()
    assert bmt.get_dexpi_class_from_uri(equipment.uri) == ProcessEquipment

    actuating_system = ActuatingSystem()
    assert bmt.get_dexpi_class_from_uri(actuating_system.uri) == ActuatingSystem

    # Caching must not turn a failed lookup into a remembered negative result:
    # the second call has to scan again and raise again.
    for _ in range(2):
        with pytest.raises(AttributeError):
            bmt.get_dexpi_class_from_uri("http://example.com/NonExistentClass")


@pytest.mark.parametrize("no_uri", [None, 5, True], ids=["none", "number", "boolean"])
def test_get_dexpi_class_from_uri_refuses_what_is_no_uri(no_uri) -> None:
    """Most of what ``pydexpi_classes`` exports declares no URI, and ``None`` matched the first
    such name: the enumeration ``AreaUnit`` was "the class" of a JSON object without one."""
    with pytest.raises(AttributeError, match="not a DEXPI class"):
        bmt.get_dexpi_class_from_uri(no_uri)  # type: ignore[arg-type]


@pytest.fixture()
def cleared_class_from_uri_cache():
    """Give the test a cold URI cache, and leave one behind for whoever is next."""
    bmt.get_dexpi_class_from_uri.cache_clear()
    yield
    bmt.get_dexpi_class_from_uri.cache_clear()


def test_get_dexpi_class_from_uri_is_cached(cleared_class_from_uri_cache) -> None:
    """Repeated lookups of one URI scan the class namespace once.

    Unlike the package mapping, identity proves nothing here -- the class object
    is the same whether or not the lookup was cached -- so the counters are the
    only available instrument. The fixture makes them deterministic.
    """
    uri = PipingNetworkSegment().uri

    assert bmt.get_dexpi_class_from_uri(uri) is PipingNetworkSegment
    assert bmt.get_dexpi_class_from_uri(uri) is PipingNetworkSegment

    info = bmt.get_dexpi_class_from_uri.cache_info()
    assert (info.hits, info.misses) == (1, 1)


def test_attribute_is_required() -> None:
    """Test the function attribute_is_required."""
    assert bmt.attribute_is_required(AbstractMockTestModel, "required_field1")
    assert bmt.attribute_is_required(AbstractMockTestModel, "required_field2")
    assert bmt.attribute_is_required(AbstractMockTestModel, "required_field3")

    assert not bmt.attribute_is_required(AbstractMockTestModel, "optional_field1")
    assert not bmt.attribute_is_required(AbstractMockTestModel, "optional_field2")
    assert not bmt.attribute_is_required(AbstractMockTestModel, "optional_field3")


def test_attribute_is_required_inherited() -> None:
    """Test the function attribute_is_required for inherited classes."""
    assert bmt.attribute_is_required(InheritedMockTestModel, "required_field1")
    assert bmt.attribute_is_required(InheritedMockTestModel, "required_field2")
    assert bmt.attribute_is_required(InheritedMockTestModel, "required_field3")

    assert not bmt.attribute_is_required(InheritedMockTestModel, "optional_field1")
    assert not bmt.attribute_is_required(InheritedMockTestModel, "optional_field2")
    assert not bmt.attribute_is_required(InheritedMockTestModel, "optional_field3")

    # Fields with defaults/default_factory are not required
    assert not bmt.attribute_is_required(InheritedMockTestModel, "additional_items")


def test_absent_required_attributes() -> None:
    """Required attributes holding no value, as a lenient load leaves them:
    set to None past validation, or missing from ``__dict__`` altogether."""
    item = AbstractMockItem()
    valid = AbstractMockTestModel(required_field1="a", required_field2=item, required_field3=1)
    assert bmt.absent_required_attributes(valid) == []

    # As the loader builds an object whose document omits them; optional ones are not reported.
    lenient = AbstractMockTestModel.model_construct(
        required_field1=None, required_field2=item, required_field3=None, optional_field1=None
    )
    assert bmt.absent_required_attributes(lenient) == ["required_field1", "required_field3"]

    missing = AbstractMockTestModel.model_construct(required_field1="a", required_field3=1)
    assert bmt.absent_required_attributes(missing) == ["required_field2"]


def test_resolve_enum_member():
    """Test resolve_enum_member for both int and str input."""

    class Color(Enum):
        RED = "red"
        GREEN = "green"
        BLUE = "blue"

    # By index (int)
    assert bmt.resolve_enum_member(Color, 0) == Color.RED
    assert bmt.resolve_enum_member(Color, 1) == Color.GREEN
    assert bmt.resolve_enum_member(Color, 2) == Color.BLUE

    # By string (name)
    assert bmt.resolve_enum_member(Color, "red") == Color.RED
    assert bmt.resolve_enum_member(Color, "green") == Color.GREEN
    assert bmt.resolve_enum_member(Color, "blue") == Color.BLUE

    # By string (value as string)
    with pytest.raises(ValueError):
        bmt.resolve_enum_member(Color, "NOT_A_COLOR")

    # By int as string
    assert bmt.resolve_enum_member(Color, "0") == Color.RED
    assert bmt.resolve_enum_member(Color, "1") == Color.GREEN
    assert bmt.resolve_enum_member(Color, "2") == Color.BLUE

    # Out of range index
    with pytest.raises(IndexError):
        bmt.resolve_enum_member(Color, 10)

    # Negative index. Python list indexing would count from the end and return
    # Color.BLUE, which is a silent wrong answer, so it must raise instead.
    for negative in (-1, "-1", " -1 ", -3):
        with pytest.raises(IndexError):
            bmt.resolve_enum_member(Color, negative)

    # A non-integer, non-member value is still a ValueError, and None is still
    # a TypeError. Both are already handled by the parser call sites.
    with pytest.raises(ValueError):
        bmt.resolve_enum_member(Color, "nonsense")
    with pytest.raises(TypeError):
        bmt.resolve_enum_member(Color, None)


def test_resolve_enum_member_rejects_negative_fill_style():
    """A Proteus ``Filled="-1"`` must not silently resolve to a real FillStyle.

    ``-1`` is a conventional "true" in several legacy CAD exporters. Before the
    guard it resolved by wrap-around to the last member of the enum,
    ``FillStyle.TRANSPARENT`` -- the semantic opposite of "filled" -- and
    recorded nothing in the ``ErrorRegistry``.

    The four call sites in ``parser_modules.py`` catch ``IndexError`` and fall
    back to their default, so raising here is what makes the failure visible.
    """
    with pytest.raises(IndexError):
        bmt.resolve_enum_member(FillStyle, "-1")

    # The valid indices around it are unaffected.
    assert bmt.resolve_enum_member(FillStyle, "0") == FillStyle.HATCH
    assert bmt.resolve_enum_member(FillStyle, "1") == FillStyle.SOLID


@pytest.fixture()
def cleared_package_mapping_cache():
    """Force the next mapping build to actually run, and leave no stale state behind.

    Cleared on the way out as well as on the way in, so that no later test
    inherits a mapping that was built while ``pkgutil`` was patched.
    """
    bmt.get_dexpi_package_mapping.cache_clear()
    yield
    bmt.get_dexpi_package_mapping.cache_clear()


def test_get_dexpi_package_mapping_contents() -> None:
    """Class names map to the dotted DEXPI package paths used by DEXPI XML.

    These are the values that, after the import-prefix rewrite, become the
    ``type="..."`` attributes in ``data/reference_pid.xml``. Stating them here
    makes a mapping regression fail in a fast unit test rather than only in the
    integration test that re-exports the whole reference P&ID.
    """
    mapping = bmt.get_dexpi_package_mapping()

    assert mapping["EngineeringModel"] == "Core.EngineeringModel"
    assert mapping["PlantModel"] == "Plant.PlantModel"
    assert mapping["Tank"] == "Plant.ProcessEquipment.Tank"
    assert mapping["PipingNetworkSegment"] == "Plant.Piping.PipingNetworkSegment"
    assert mapping["Color"] == "Core.Diagram.Color"

    # Data types and enums are included, not only conceptual classes.
    assert mapping["MultiLanguageString"] == "Core.DataTypes.MultiLanguageString"
    assert mapping["LengthUnit"] == "Core.PhysicalQuantities.LengthUnit"

    assert "NotADexpiClassName" not in mapping


def test_get_dexpi_package_mapping_is_built_once() -> None:
    """The mapping is built once per process and shared.

    Rebuilding per call -- which is what made DEXPI XML export tens of times
    slower than it needed to be -- would hand back a new object every time.
    """
    assert bmt.get_dexpi_package_mapping() is bmt.get_dexpi_package_mapping()


def test_get_dexpi_package_mapping_is_read_only() -> None:
    """Callers share one object, so mutating it is refused rather than silently lost."""
    mapping = bmt.get_dexpi_package_mapping()

    with pytest.raises(TypeError):
        mapping["Tank"] = "Nonsense.Tank"  # type: ignore[index]

    assert mapping["Tank"] == "Plant.ProcessEquipment.Tank"
    # A caller that genuinely needs a mutable mapping can still take a copy.
    assert dict(mapping)["Tank"] == "Plant.ProcessEquipment.Tank"


def test_get_dexpi_package_mapping_walks_packages_once(
    monkeypatch: pytest.MonkeyPatch, cleared_package_mapping_cache
) -> None:
    """Repeated calls must not re-run ``pkgutil.walk_packages``.

    The identity check above proves the result is shared; this one names the
    actual defect -- the package tree was walked, and every module under it
    imported and scanned, once per serialized object.
    """
    walks = 0
    real_walk_packages = pkgutil.walk_packages

    def counting_walk_packages(*args, **kwargs):
        nonlocal walks
        walks += 1
        return real_walk_packages(*args, **kwargs)

    monkeypatch.setattr(bmt.pkgutil, "walk_packages", counting_walk_packages)

    bmt.get_dexpi_package_mapping()
    # More than one: walk_packages recurses into each subpackage of
    # pydexpi.pydexpi_classes. The absolute count is an implementation detail of
    # the package layout; what matters is that it stops growing.
    walks_for_one_build = walks
    assert walks_for_one_build > 0, "expected the first call to walk the package tree"

    for _ in range(3):
        bmt.get_dexpi_package_mapping()

    assert walks == walks_for_one_build


def test_get_inheritance_from_dexpi_class() -> None:
    """Test get_inheritance_from_dexpi_class returns correct class hierarchy."""
    labels = bmt.get_inheritance_from_dexpi_class(PipingNetworkSegment)

    # The result should be a list of types
    assert isinstance(labels, list)
    assert all(isinstance(label, type) for label in labels)

    # The class itself should be present
    assert PipingNetworkSegment in labels
    assert ActuatingElectricalLocation in labels
    assert SensingLocation in labels

    # Base sentinel classes should not be present
    assert PyDexpiBaseModel not in labels
    assert BaseModel not in labels
    from abc import ABC

    assert ABC not in labels

    # Test with another class to verify parent classes are included
    equipment_labels = bmt.get_inheritance_from_dexpi_class(ProcessEquipment)
    assert ProcessEquipment in equipment_labels

    # Test with the mock class defined in this test module
    mock_labels = bmt.get_inheritance_from_dexpi_class(AbstractMockTestModel)
    assert AbstractMockTestModel in mock_labels

    # Test that an inherited mock class includes both child and parent class names
    inherited_labels = bmt.get_inheritance_from_dexpi_class(InheritedMockTestModel)
    assert InheritedMockTestModel in inherited_labels
    assert AbstractMockTestModel in inherited_labels


def test_type_from_name() -> None:
    """Test type_from_name retrieves correct class from name string."""
    # Test with conceptual types
    assert bmt.type_from_name("PipingNetworkSegment") == PipingNetworkSegment
    assert bmt.type_from_name("ProcessEquipment") == ProcessEquipment
    assert bmt.type_from_name("ActuatingSystem") == ActuatingSystem

    # Test with graphics types
    assert bmt.type_from_name("Diagram") == Diagram
    assert bmt.type_from_name("EquipmentTagNameLabel") == EquipmentTagNameLabel
    assert bmt.type_from_name("PipingNodePosition") == PipingNodePosition
    assert bmt.type_from_name("Static") == Static

    # Test with base types
    assert bmt.type_from_name("PyDexpiBaseModel") == PyDexpiBaseModel


def test_is_graphics_type() -> None:
    """Test is_graphics_type correctly identifies graphics/diagram types."""
    # Test with conceptual types (should return False)
    assert not bmt.is_graphics_type(PipingNetworkSegment)
    assert not bmt.is_graphics_type("PipingNetworkSegment")
    assert not bmt.is_graphics_type(ProcessEquipment)
    assert not bmt.is_graphics_type("ProcessEquipment")
    assert not bmt.is_graphics_type(ActuatingSystem)
    assert not bmt.is_graphics_type("ActuatingSystem")

    # Test with graphics/diagram types (should return True)
    assert bmt.is_graphics_type(Diagram)
    assert bmt.is_graphics_type("Diagram")
    assert bmt.is_graphics_type(EquipmentTagNameLabel)
    assert bmt.is_graphics_type("EquipmentTagNameLabel")
    assert bmt.is_graphics_type(PipingNodePosition)
    assert bmt.is_graphics_type("PipingNodePosition")
    assert bmt.is_graphics_type(Static)
    assert bmt.is_graphics_type("Static")


def test_is_generated_id() -> None:
    """is_generated_id recognises exactly the shape make_id mints."""
    from pydexpi.pydexpi_classes.pydexpi_classes import make_id

    assert bmt.is_generated_id(make_id())
    assert bmt.is_generated_id("id_" + "0" * 32)

    # Source ids, near misses and non-strings are not generated ids.
    assert not bmt.is_generated_id("PipingNode-1")
    assert not bmt.is_generated_id("id_" + "A" * 32)  # uppercase hex is not what make_id writes
    assert not bmt.is_generated_id("id_" + "0" * 31)
    assert not bmt.is_generated_id("id_" + "0" * 32 + "\n")
    assert not bmt.is_generated_id(None)
    assert not bmt.is_generated_id(42)
