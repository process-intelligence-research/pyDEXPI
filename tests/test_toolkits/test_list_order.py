"""Which lists carry meaning in their order (``pydexpi.toolkits.list_order``)."""

from __future__ import annotations

import inspect

from pydexpi.pydexpi_classes import _base, pydexpi_classes
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Diagram,
    ListOfMaterialComponents,
    MaterialTemplate,
    MultiLanguageString,
    PhysicalQuantityVector,
    PipingNetworkSegment,
    PlantModel,
    PolyLine,
    ProcessModel,
    RepresentationGroup,
)
from pydexpi.toolkits.list_order import (
    ORDERED_BY_CONVENTION,
    is_convention_ordered,
    is_ordered,
    is_spec_ordered,
    spec_ordered_attributes,
)


def test_the_specification_orders_the_drawing_vectors_and_component_lists():
    """By field name, the attributes the generated classes declare ``is_ordered``.

    The drawing's geometry and z-order, a vector's values and -- by the declared deviation
    COMPONENT-ORDER -- a template's component list. Every ``*Label`` and symbol type group
    inherits ``elements`` from ``RepresentationTypeGroup``, and ``Diagram`` inherits ``groups``.
    """
    assert {attribute for _, attribute in spec_ordered_attributes()} == {
        "points",
        "innerPoints",
        "groups",
        "elements",
        "primitives",
        "fragments",
        "values",
        "component",
    }
    declared_by = {
        name
        for name, attribute in spec_ordered_attributes()
        if attribute in ("groups", "values", "component")
    }
    assert declared_by == {
        "RepresentationGroup",
        "Diagram",
        "PhysicalQuantityVector",
        "ListOfMaterialComponents",
    }


def test_the_component_list_is_ordered_by_a_declared_deviation():
    extra = ListOfMaterialComponents.model_fields["component"].json_schema_extra
    assert extra["is_ordered"] is True
    assert extra["spec_deviation"] == "COMPONENT-ORDER"


def test_pydexpi_orders_a_segments_flow_only():
    """Z-order was pyDEXPI's reading until DEXPI 2.0.1 declared ``Groups`` ordered."""
    assert (
        (PipingNetworkSegment, "items"),
        (PipingNetworkSegment, "connections"),
    ) == ORDERED_BY_CONVENTION
    assert is_convention_ordered(PipingNetworkSegment, "items")
    assert not is_spec_ordered(PipingNetworkSegment, "items")
    assert is_spec_ordered(Diagram, "groups")
    assert not is_convention_ordered(Diagram, "groups")


def test_is_ordered():
    assert is_ordered(PolyLine, "points")
    assert is_ordered(PhysicalQuantityVector.model_construct(), "values")
    assert is_ordered(RepresentationGroup, "groups")
    assert is_ordered(PipingNetworkSegment, "connections")
    assert not is_ordered(PlantModel, "taggedPlantItems")
    assert not is_ordered(ProcessModel, "materialComponents")
    assert not is_ordered(MaterialTemplate, "phaseLabel")
    assert not is_ordered(MultiLanguageString, "singleLanguageStrings")
    assert not is_ordered(PolyLine, "noSuchField")


def test_data_type_equality_reads_the_same_metadata():
    """The one unordered list in a data type is a MultiLanguageString's languages.

    ``_base`` cannot import this module (the generated classes import it), so it reads the
    metadata itself; this pins that the two agree.
    """
    unordered = {
        (name, field)
        for name, cls in vars(pydexpi_classes).items()
        if inspect.isclass(cls) and issubclass(cls, pydexpi_classes.PyDexpiDataTypeBaseModel)
        for field, is_unordered in _base._data_type_fields(cls)
        if is_unordered
    }
    assert unordered == {("MultiLanguageString", "singleLanguageStrings")}
    for name, field in unordered:
        assert not is_ordered(getattr(pydexpi_classes, name), field)
