"""Test the format converter"""

import json
from typing import Any

import pytest
from lxml import etree

from pydexpi.loaders.json_serializer import (
    JsonDeserializationElement,
    JsonSerializationElement,
    JsonSerializer,
)
from pydexpi.loaders.public import load_xml_file
from pydexpi.loaders.tree_ref_base.format_converter import FormatConverter
from pydexpi.loaders.xml_serializer import (
    DexpiXmlDeserializationElement,
    DexpiXmlImport,
    DexpiXmlModelMetadata,
    DexpiXmlSerializationElement,
    DexpiXmlSerializer,
)
from tests.conftest import REFERENCE_PIDS
from tests.test_loaders.helpers import normalize_file

#: The model version each reference P&ID's ``<Import>`` URIs name.
_DECLARED_MODELS = {"2.0": "2.0.0", "2.0.1": "2.0.1"}


def _create_xml_factory(version: str = "2.0"):
    """Create a factory for XML serialization elements with deterministic metadata."""

    def xml_serializer_element_factory() -> DexpiXmlSerializationElement:
        # The imports of the reference P&ID these tests convert, so the converted document
        # compares whole with it: DEXPI 2.0's declares the 2.0.0 models, and the 2.0.1 release's
        # the 2.0.1 ones. The converter builds no model, so it keeps whichever the factory gives
        # it; pyDEXPI's own default declares 2.0.1.
        models = f"https://data.dexpi.org/models/{_DECLARED_MODELS[version]}"
        metadata = DexpiXmlModelMetadata(
            imports=[
                DexpiXmlImport("Core", "Core", f"{models}/Core.xml"),
                DexpiXmlImport("Plant", "Plant", f"{models}/Plant.xml"),
            ]
        )
        return DexpiXmlSerializationElement(metadata=metadata, indent=2)

    return xml_serializer_element_factory


class DummyDataTypeDeserializationElement:
    """Small test double for a tree-ref data-type deserialization element."""

    def __init__(self, name: str, data: dict[str, Any] | None = None) -> None:
        self.name = name
        self.data = data or {}

    def get_dexpi_class(self) -> str:
        return self.name

    def get_data_attributes(self) -> dict[str, Any]:
        return dict(self.data)


class DummyDeserializationElement(DummyDataTypeDeserializationElement):
    """Small test double for a tree-ref deserialization element."""

    def __init__(
        self,
        name: str,
        element_id: str | None = None,
        composition: dict[str, Any] | None = None,
        reference: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(name=name, data=data)
        self.element_id = element_id
        self.composition = composition or {}
        self.reference = reference or {}

    def get_id(self) -> str | None:
        return self.element_id

    def get_composition_attributes(self) -> dict[str, Any]:
        return dict(self.composition)

    def get_reference_attributes(self) -> dict[str, Any]:
        return dict(self.reference)


class DummySerializationElement:
    """Small test double for a tree-ref serialization element."""

    def __init__(self) -> None:
        self.state: dict[str, Any] = {}

    def set_id(self, element_id: str | None) -> None:
        if element_id is not None:
            self.state["id"] = element_id

    def set_dexpi_class(self, base_class: str, class_name: str, class_uri: str) -> None:
        self.state["base_class"] = base_class
        self.state["class_name"] = class_name
        self.state["class_uri"] = class_uri

    def set_comp_attributes(self, attributes: dict[str, Any]) -> None:
        self.state["composition"] = attributes

    def set_reference_pointers(self, attributes: dict[str, Any]) -> None:
        self.state["reference"] = attributes

    def set_data_attributes(self, attributes: dict[str, Any]) -> None:
        self.state["data"] = attributes

    def export_to_string(self) -> str:
        def to_builtin(value: Any) -> Any:
            if isinstance(value, DummySerializationElement):
                return {key: to_builtin(item) for key, item in value.state.items()}
            if isinstance(value, list):
                return [to_builtin(item) for item in value]
            return value

        return json.dumps({key: to_builtin(value) for key, value in self.state.items()})


def test_convert_deser_to_ser_preserves_core_fields_for_json() -> None:
    """Test conversion preserves IDs, class URIs, references, composition, and data attributes."""

    converter = FormatConverter(JsonSerializationElement)

    deser = JsonDeserializationElement.load_from_dict(
        {
            "id": "root",
            "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/EngineeringModel",
            "composition": {
                "containedObjects": [
                    {
                        "id": "child-1",
                        "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/ConceptualModel",
                    }
                ]
            },
            "reference": {"source": "stream-1", "targets": ["stream-2", "stream-3"]},
            "data": {"label": "Main Model", "count": 2, "isActive": True},
        }
    )

    ser = converter.convert_deser_to_ser(deser)
    serialized = json.loads(ser.export_to_string())

    assert serialized["id"] == "root"
    assert serialized["uri"] == "https://pyDEXPI.org/schemas/pydexpi_2_0/EngineeringModel"
    assert serialized["reference"] == {"source": "stream-1", "targets": ["stream-2", "stream-3"]}
    assert serialized["composition"]["containedObjects"][0]["id"] == "child-1"
    assert serialized["data"] == {"label": "Main Model", "count": 2, "isActive": True}


def test_convert_deser_to_ser_skips_none_and_empty_when_json_not_explicit() -> None:
    """Test conversion respects JSON serializer behavior for None and empty list values."""

    converter = FormatConverter(lambda: JsonSerializationElement(explicit=False))

    deser = JsonDeserializationElement.load_from_dict(
        {
            "id": "root",
            "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/EngineeringModel",
            "composition": {"containedObjects": []},
            "reference": {"source": None, "targets": []},
            "data": {"label": None, "values": []},
        }
    )

    ser = converter.convert_deser_to_ser(deser)
    serialized = json.loads(ser.export_to_string())

    assert "composition" not in serialized
    assert "reference" not in serialized
    assert "data" not in serialized


def test_convert_deser_to_ser_with_separate_dt_factory_in_xml() -> None:
    """Test conversion can use a dedicated data-type serialization factory for XML output."""

    xml_factory = _create_xml_factory()
    converter = FormatConverter(
        serialization_element_factory=xml_factory,
        dt_serialization_element_factory=xml_factory,
    )

    deser = JsonDeserializationElement.load_from_dict(
        {
            "id": "root",
            "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/EngineeringModel",
            "data": {
                "name": "Plant A",
                "color": {
                    "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/Color",
                    "r": 255,
                    "g": 10,
                    "b": 0,
                },
            },
        }
    )

    ser = converter.convert_deser_to_ser(deser)
    xml_out = ser.export_to_string()

    assert "<Model" in xml_out
    assert "<Object" in xml_out
    assert 'property="Name"' in xml_out
    assert 'property="Color"' in xml_out
    assert "<AggregatedDataValue" in xml_out


def test_base_class_and_uri_for_main_data_type_and_undefined() -> None:
    """Test internal base-class detection resolves expected categories and URIs."""

    converter = FormatConverter(JsonSerializationElement)

    main_base, main_uri = converter._base_class_and_uri("EngineeringModel")
    data_base, data_uri = converter._base_class_and_uri("Color")
    undefined_base, undefined_uri = converter._base_class_and_uri("Undefined")

    assert main_base == "PyDexpiBaseModel"
    assert main_uri.endswith("EngineeringModel")
    assert data_base == "PyDexpiDataTypeBaseModel"
    assert data_uri.endswith("Color")
    assert undefined_base == "Undefined"
    assert undefined_uri.endswith("Undefined")


def test_base_class_and_uri_raises_for_unknown_class() -> None:
    """Test unknown DEXPI class names raise an informative AttributeError."""

    converter = FormatConverter(JsonSerializationElement)

    with pytest.raises(AttributeError, match="VendorSuperActuator"):
        converter._base_class_and_uri("VendorSuperActuator")


def test_convert_deser_to_ser_with_dummy_classes() -> None:
    """Test the converter with plain dummy classes instead of real serializer implementations."""

    converter = FormatConverter(
        serialization_element_factory=DummySerializationElement,
        dt_serialization_element_factory=DummySerializationElement,
    )

    deser = DummyDeserializationElement(
        name="EngineeringModel",
        element_id="root-1",
        composition={"children": []},
        reference={"source": "ref-1"},
        data={
            "label": "Dummy model",
            "count": 3,
        },
    )

    ser = converter.convert_deser_to_ser(deser)
    result = json.loads(ser.export_to_string())

    assert result["id"] == "root-1"
    assert result["class_name"] == "EngineeringModel"
    assert result["base_class"] == "PyDexpiBaseModel"
    assert result["reference"] == {"source": "ref-1"}
    assert result["composition"] == {"children": []}
    assert result["data"]["label"] == "Dummy model"
    assert result["data"]["count"] == 3


def _xml_json_xml(version: str, dexpi_xsd, tmp_path) -> tuple[bytes, bytes]:
    """One reference P&ID through the converter, XML -> JSON -> XML: the result and the source,
    both normalized. The result is checked against the schema on the way."""

    to_json = FormatConverter(JsonSerializationElement)

    xml_serializer_element_factory = _create_xml_factory(version)

    to_xml = FormatConverter[DexpiXmlSerializationElement, DexpiXmlSerializationElement](
        serialization_element_factory=xml_serializer_element_factory
    )

    # Load the example DEXPI XML file into a deserialization element
    xml_path = REFERENCE_PIDS[version]
    with open(xml_path, encoding="utf-8") as f:
        xml_content = f.read()

    xml_deser_element = DexpiXmlDeserializationElement.load_from_string(xml_content)

    # Convert the deserialization element to a serialization element (JSON)
    json_ser_element = to_json.convert_deser_to_ser(xml_deser_element)
    json_str = json_ser_element.export_to_string()

    # Go back from JSON serialization element to deserialization element
    json_deser_element = JsonDeserializationElement.load_from_string(json_str)

    # Convert the JSON deserialization element back to a serialization element (XML)
    xml_ser_element = to_xml.convert_deser_to_ser(json_deser_element)
    xml_str = xml_ser_element.export_to_string()

    # Save to temp path
    xml_output_path = tmp_path / "output.xml"
    with open(xml_output_path, "w", encoding="utf-8") as f:
        f.write(xml_str)

    # The converter bypasses pydantic validation, so assert the output is still schema-valid
    DexpiXmlSerializer.validate_xml_schema(xml_output_path, dexpi_xsd)

    root1 = normalize_file(xml_output_path)
    root2 = normalize_file(xml_path)
    return etree.tostring(root1), etree.tostring(root2)


def test_xml_json_roundtrip(dexpi_xsd, tmp_path):
    """Integration test for converting between DEXPI XML and JSON formats using FormatConverter.

    On DEXPI 2.0's reference P&ID, which holds no ``DateTime`` value; the test below is the DEXPI
    2.0.1 release's, which does.
    """
    converted, source = _xml_json_xml("2.0", dexpi_xsd, tmp_path)

    assert converted == source


@pytest.mark.xfail(
    strict=True,
    reason="JSON has no date-time type, so the direct route writes the release's "
    "ExportDateTime back to XML as <String>2026-09-30 09:00:00</String>, where the source says "
    "<DateTime>2026-09-30T09:00:00</DateTime>. Everything else of the document round-trips.",
)
def test_the_direct_route_keeps_a_date_time(dexpi_xsd, tmp_path):
    """The same round trip on the DEXPI 2.0.1 release's reference P&ID.

    The two reference P&IDs differ in three things, and this route is blind to two of them: it
    builds no model, so a nozzle's class and a symbol's registration number are text it copies.
    The third is the release's ``ExportDateTime``, the one ``DateTime`` value in either document.
    """
    converted, source = _xml_json_xml("2.0.1", dexpi_xsd, tmp_path)

    assert converted == source


def test_the_direct_route_loses_nothing_but_the_date_time(dexpi_xsd, tmp_path):
    """What the xfail above stands for, exactly: one element, and no other byte."""
    converted, source = _xml_json_xml("2.0.1", dexpi_xsd, tmp_path)

    assert converted != source
    assert source.count(b"<DateTime>2026-09-30T09:00:00</DateTime>") == 1
    assert converted.count(b"<String>2026-09-30 09:00:00</String>") == 1
    assert (
        converted.replace(
            b"<String>2026-09-30 09:00:00</String>", b"<DateTime>2026-09-30T09:00:00</DateTime>"
        )
        == source
    )


@pytest.mark.skip(
    reason="The two conversion routes do not agree yet. Building a pyDEXPI model mints a "
    "fresh uuid for every object the source did not identify, so the validated route emits "
    "1612 ids where the converter emits 298, and its output differs between runs. Whether "
    "the routes should agree, and which one is correct, is undecided. This test "
    "is written to pass once they are reconciled, so un-skipping it is the acceptance "
    "criterion."
)
def test_validated_and_direct_conversion_agree(reference_pid_xml) -> None:
    """Test converting via a pyDEXPI model and converting directly yield the same JSON."""

    xml_path = reference_pid_xml

    # Validated route: parse into a pyDEXPI model, then serialize it back out.
    validated = json.loads(JsonSerializer().export_to_string(load_xml_file(xml_path)))

    # Direct route: translate the element tree without ever building a model.
    with open(xml_path, encoding="utf-8") as f:
        xml_deser_element = DexpiXmlDeserializationElement.load_from_string(f.read())
    converter = FormatConverter(JsonSerializationElement)
    direct = json.loads(converter.convert_deser_to_ser(xml_deser_element).export_to_string())

    assert direct == validated
