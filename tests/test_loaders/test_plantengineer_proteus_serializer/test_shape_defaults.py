"""Tests for the PlantEngineer Shape SymbolRegistrationNumber default."""

from lxml import etree

from pydexpi.loaders.plantengineer_proteus_serializer.shape_defaults import (
    SYMBOL_REGISTRATION_NUMBER_ATTRIBUTE_NAME,
    ensure_shape_symbol_registration_numbers,
)
from pydexpi.loaders.xml_parsing import parse_xml_string


def _symbol_registration_number_values(xml_string: str, shape_id: str) -> list[str]:
    root = parse_xml_string(xml_string)
    shape = next(
        shape
        for shape_catalogue in root.iter("ShapeCatalogue")
        for shape in shape_catalogue.iterchildren(tag=etree.Element)
        if shape.get("ID") == shape_id
    )
    return [
        attribute.get("Value")
        for generic_attributes in shape.findall("GenericAttributes")
        for attribute in generic_attributes.iterchildren(tag=etree.Element)
        if attribute.get("Name") == SYMBOL_REGISTRATION_NUMBER_ATTRIBUTE_NAME
    ]


class TestEnsureShapeSymbolRegistrationNumbers:
    """Tests for ensure_shape_symbol_registration_numbers."""

    def test_injects_empty_default_when_attribute_missing(self) -> None:
        """A shape with no GenericAttributes at all gets a placeholder attribute."""
        xml_string = (
            '<PlantModel><ShapeCatalogue Name="Shapes">'
            '<Equipment ID="shape1" ComponentName="PUMP"><Circle Radius="1" /></Equipment>'
            "</ShapeCatalogue></PlantModel>"
        )

        result = ensure_shape_symbol_registration_numbers(xml_string)

        assert _symbol_registration_number_values(result, "shape1") == [""]

    def test_defaults_valueless_attribute_in_place(self) -> None:
        """A GenericAttribute with the right Name but no Value gets one, not a duplicate."""
        xml_string = (
            '<PlantModel><ShapeCatalogue Name="Shapes">'
            '<PipeFlowArrow ID="shape1" ComponentName="ARROW">'
            '<GenericAttributes Set="DexpiAttributes" Number="1">'
            '<GenericAttribute Name="SymbolRegistrationNumberAssignmentClass" '
            'AttributeURI="http://sandbox.dexpi.org/rdl/SymbolRegistrationNumberAssignmentClass" '
            'Format="string"/>'
            "</GenericAttributes>"
            "</PipeFlowArrow></ShapeCatalogue></PlantModel>"
        )

        result = ensure_shape_symbol_registration_numbers(xml_string)

        assert _symbol_registration_number_values(result, "shape1") == [""]

    def test_injects_into_existing_dexpi_attributes_set(self) -> None:
        """An existing DexpiAttributes set missing the attribute gets it added, not a new set."""
        xml_string = (
            '<PlantModel><ShapeCatalogue Name="Shapes">'
            '<Equipment ID="shape1" ComponentName="PUMP">'
            '<GenericAttributes Set="DexpiAttributes">'
            '<GenericAttribute Name="SomeOtherAttribute" Value="x"/>'
            "</GenericAttributes>"
            "</Equipment></ShapeCatalogue></PlantModel>"
        )

        result = ensure_shape_symbol_registration_numbers(xml_string)

        assert _symbol_registration_number_values(result, "shape1") == [""]
        assert result.count("<GenericAttributes") == 1

    def test_leaves_existing_symbol_registration_number_untouched(self) -> None:
        """A shape that already has the attribute is not modified."""
        xml_string = (
            '<PlantModel><ShapeCatalogue Name="Shapes">'
            '<Equipment ID="shape1" ComponentName="PUMP">'
            '<GenericAttributes Set="DexpiAttributes">'
            '<GenericAttribute Name="SymbolRegistrationNumberAssignmentClass" '
            'Value="ISO10628:2012-2322-A"/>'
            "</GenericAttributes>"
            "</Equipment></ShapeCatalogue></PlantModel>"
        )

        result = ensure_shape_symbol_registration_numbers(xml_string)

        assert _symbol_registration_number_values(result, "shape1") == ["ISO10628:2012-2322-A"]

    def test_leaves_shapes_outside_shape_catalogue_untouched(self) -> None:
        """Elements outside a ShapeCatalogue are not treated as shapes needing the default."""
        xml_string = '<PlantModel><Equipment ID="eq1" ComponentName="PUMP" /></PlantModel>'

        result = ensure_shape_symbol_registration_numbers(xml_string)

        assert "GenericAttributes" not in result
