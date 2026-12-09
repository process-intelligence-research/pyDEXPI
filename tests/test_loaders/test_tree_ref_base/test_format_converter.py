"""Test the format converter"""

import json
import typing
from datetime import datetime
from typing import Any

import pytest
from lxml import etree

from pydexpi.loaders.conversion import document_ids, made_up_ids
from pydexpi.loaders.field_types import datetime_fields
from pydexpi.loaders.json_serializer import (
    JsonDeserializationElement,
    JsonSerializationElement,
    JsonSerializer,
)
from pydexpi.loaders.public import load_json_string, load_xml_bytes, load_xml_file
from pydexpi.loaders.tree_ref_base.format_converter import FormatConverter
from pydexpi.loaders.xml_serializer import (
    DexpiXmlDeserializationElement,
    DexpiXmlImport,
    DexpiXmlModelMetadata,
    DexpiXmlSerializationElement,
    DexpiXmlSerializer,
)
from pydexpi.pydexpi_classes import PyDexpiBaseModel, PyDexpiDataTypeBaseModel, pydexpi_classes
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


def test_the_direct_route_keeps_a_date_time(dexpi_xsd, tmp_path):
    """The same round trip on the DEXPI 2.0.1 release's reference P&ID (#38).

    The two reference P&IDs differ in three things, and this route is blind to two of them: it
    builds no model, so a nozzle's class and a symbol's registration number are text it copies.
    The third is the release's ``ExportDateTime``, the one ``DateTime`` value in either document:
    JSON holds it as a string, and the DEXPI XML writer reads it as the date and time its field
    takes, as the validated route does.
    """
    converted, source = _xml_json_xml("2.0.1", dexpi_xsd, tmp_path)

    assert source.count(b"<DateTime>2026-09-30T09:00:00</DateTime>") == 1
    assert converted == source


def _export_date_time(xml: str) -> list[bytes]:
    root = etree.fromstring(xml.encode())
    return [
        etree.tostring(value, with_tail=False)
        for value in root.iterfind(".//Data[@property='ExportDateTime']/*")
    ]


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        # As pyDEXPI's JSON writes a date and time, `str(datetime)`.
        ("2026-09-30 09:00:00", b"<DateTime>2026-09-30T09:00:00</DateTime>"),
        ("2026-09-30T09:00:00", b"<DateTime>2026-09-30T09:00:00</DateTime>"),
        ("2026-09-30T09:00:00+02:00", b"<DateTime>2026-09-30T09:00:00+02:00</DateTime>"),
        # No date and time: kept as the text it is, where the validated route refuses it.
        ("last Tuesday", b"<String>last Tuesday</String>"),
    ],
)
def test_the_direct_route_writes_a_json_date_time_to_xml_as_one(written, expected) -> None:
    """JSON -> DEXPI XML without a model: a ``DateTime`` attribute is written ``<DateTime>`` in
    ``xs:dateTime`` form, where it was written ``<String>`` as JSON spells it (#38)."""
    document = json.loads(JsonSerializer().export_to_string(load_xml_file(REFERENCE_PIDS["2.0.1"])))
    document["data"]["exportDateTime"] = written
    json_deser_element = JsonDeserializationElement.load_from_string(json.dumps(document))
    to_xml = FormatConverter[DexpiXmlSerializationElement, DexpiXmlSerializationElement](
        serialization_element_factory=_create_xml_factory("2.0.1")
    )

    converted = to_xml.convert_deser_to_ser(json_deser_element).export_to_string()

    assert _export_date_time(converted) == [expected]


def test_the_direct_route_writes_a_date_time_as_the_validated_route() -> None:
    """The JSON the validated route writes, taken to DEXPI XML by either route (#38)."""
    model = load_xml_file(REFERENCE_PIDS["2.0.1"])
    json_text = JsonSerializer().export_to_string(model)
    to_xml = FormatConverter[DexpiXmlSerializationElement, DexpiXmlSerializationElement](
        serialization_element_factory=_create_xml_factory("2.0.1")
    )

    direct = to_xml.convert_deser_to_ser(
        JsonDeserializationElement.load_from_string(json_text)
    ).export_to_string()
    validated = DexpiXmlSerializer().export_to_string(load_json_string(json_text))

    assert _export_date_time(direct) == _export_date_time(validated)
    assert _export_date_time(direct) == [b"<DateTime>2026-09-30T09:00:00</DateTime>"]


def test_the_fields_that_hold_a_date_time_are_the_ones_a_datetime_can_sit_in() -> None:
    """`datetime_fields` is what the DEXPI XML writer reads a date and time by. It names every field
    a `datetime` can sit in, whatever a regeneration adds, and none a string can."""

    def members(annotation) -> set:
        arguments = typing.get_args(annotation)
        if not arguments:
            return {annotation}
        return set().union(*(members(argument) for argument in arguments))

    generated = [
        cls
        for cls in vars(pydexpi_classes).values()
        if isinstance(cls, type) and issubclass(cls, (PyDexpiBaseModel, PyDexpiDataTypeBaseModel))
    ]
    found = {cls.__name__: set(datetime_fields(cls)) for cls in generated}
    expected = {
        cls.__name__: {
            name
            for name, annotation in typing.get_type_hints(cls).items()
            if name in cls.model_fields and datetime in members(annotation)
        }
        for cls in generated
    }

    assert found == expected
    assert {name: fields for name, fields in found.items() if fields} == {
        "EngineeringModel": {"exportDateTime"}
    }


@pytest.mark.parametrize(
    "written", ["2026-09-30 09:00:00", "2026-10-03T12:00:00Z", "2026-09-30", "noon"]
)
def test_the_direct_route_keeps_a_json_date_time_as_written_in_json(written) -> None:
    """JSON -> JSON without a model writes a date and time as the document spells it: only the
    DEXPI XML writer reads it as one, where XML has a type for it (#38)."""
    document = json.loads(JsonSerializer().export_to_string(load_xml_file(REFERENCE_PIDS["2.0.1"])))
    document["data"]["exportDateTime"] = written
    source = json.dumps(document)

    converted = (
        FormatConverter(JsonSerializationElement)
        .convert_deser_to_ser(JsonDeserializationElement.load_from_string(source))
        .export_to_string()
    )

    assert json.loads(converted)["data"]["exportDateTime"] == written
    assert (
        JsonDeserializationElement.load_from_string(source).get_data_attributes()["exportDateTime"]
        == written
    )


def _validated_json(source: bytes) -> str:
    """The validated conversion of DEXPI XML to JSON, as ``pydexpi convert`` writes it."""
    model = load_xml_bytes(source)
    omit_ids = made_up_ids(model, document_ids(source, xml=True))
    return JsonSerializer(omit_ids=omit_ids).export_to_string(model)


def _direct_json(source: bytes) -> str:
    element = DexpiXmlDeserializationElement.load_from_string(source.decode("utf-8"))
    return (
        FormatConverter(JsonSerializationElement).convert_deser_to_ser(element).export_to_string()
    )


@pytest.mark.parametrize("version", REFERENCE_PIDS)
def test_validated_and_direct_conversion_agree(version) -> None:
    """Converting through a model and converting directly write the same JSON (#54): the ids
    the load made up are left out, as the source has those objects."""
    source = REFERENCE_PIDS[version].read_bytes()

    assert json.loads(_validated_json(source)) == json.loads(_direct_json(source))


def test_the_validated_conversion_is_the_same_on_every_run(reference_pid_xml) -> None:
    source = reference_pid_xml.read_bytes()

    assert _validated_json(source) == _validated_json(source)


@pytest.mark.parametrize("version", REFERENCE_PIDS)
def test_the_validated_conversion_to_xml_agrees_with_the_direct_one(
    version, dexpi_xsd, tmp_path
) -> None:
    """JSON to DEXPI XML too, up to the order of a model's ``Components`` elements, which the
    validated route writes in the order of its class's fields (#54); the 2.0.1 release's
    ``ExportDateTime`` included (#38)."""
    source = _direct_json(REFERENCE_PIDS[version].read_bytes())
    model = load_json_string(source)
    validated = DexpiXmlSerializer(
        omit_ids=made_up_ids(model, document_ids(source.encode(), xml=False))
    ).export_to_string(model)
    element = JsonDeserializationElement.load_from_string(source)
    direct = (
        FormatConverter(lambda: DexpiXmlSerializationElement(metadata=DexpiXmlModelMetadata()))
        .convert_deser_to_ser(element)
        .export_to_string()
    )

    written = []
    for name, text in (("validated", validated), ("direct", direct)):
        path = tmp_path / f"{name}.xml"
        path.write_text(text, encoding="utf-8")
        DexpiXmlSerializer.validate_xml_schema(path, dexpi_xsd)
        written.append(etree.tostring(normalize_file(path)))
    assert written[0] == written[1]
