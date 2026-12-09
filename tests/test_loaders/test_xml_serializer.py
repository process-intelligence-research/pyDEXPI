from datetime import datetime
from io import BytesIO

import pytest
from lxml import etree

import pydexpi
from pydexpi.loaders.xml_parsing import parse_xml_string
from pydexpi.loaders.xml_serializer import (
    _WHOLE_TOKENS,
    DexpiXmlDeserializationElement,
    DexpiXmlImport,
    DexpiXmlModelMetadata,
    DexpiXmlSerializationElement,
    DexpiXmlSerializer,
    _apply_schema_safe_ids,
    _set_references,
    schema_safe_ids,
)
from pydexpi.pydexpi_classes._spec_info import DEXPI_SPEC_VERSION, MODEL_URIS
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Chamber,
    Color,
    EngineeringModel,
    Note,
    Nozzle,
    PipingNetworkSegment,
    PipingNetworkSystem,
    PlantModel,
    QuantityRange,
    Tank,
    Undefined,
)
from pydexpi.toolkits import base_model_utils as bmt
from tests.test_loaders.helpers import normalize_file


class TestDexpiXmlDeserializationElement:
    def test_helpers_and_type_parsing(self):
        """Test internal helpers for reference ID extraction, datetime- and attribute parsing."""
        element = DexpiXmlDeserializationElement.load_from_string(
            '<Object id="obj-1" type="Core/EngineeringModel" />', top_level=False
        )

        assert element.get_id() == "obj-1"
        assert element.get_dexpi_class() == "EngineeringModel"
        assert element._extract_reference_ids("#a b #c") == ["a", "b", "c"]

        parsed_datetime = element._parse_xsd_datetime("2024-01-02T03:04:05Z")
        assert parsed_datetime == datetime.fromisoformat("2024-01-02T03:04:05+00:00")

        bool_data = etree.Element("Boolean")
        bool_data.text = "true"
        assert element._parse_attribute(bool_data) is True

        string_data = etree.Element("String")
        assert element._parse_attribute(string_data) == ""

    def test_get_reference_attributes_handles_single_and_list(self, monkeypatch):
        """Test that get_reference_attributes correctly distinguishes between single and list reference attributes based on loader metadata."""
        xml = parse_xml_string(
            """
<Object id="obj-1" type="Core/EngineeringModel">
  <References property="OriginatingSystemName" objects="#single-id" />
  <References property="ShapeCatalogues" objects="#a #b" />
</Object>
""".strip()
        )
        element = DexpiXmlDeserializationElement(xml)

        monkeypatch.setattr(
            element,
            "_is_list_field",
            lambda field_name: field_name == "shapeCatalogues",
        )

        references = element.get_reference_attributes()

        assert references["originatingSystemName"] == "single-id"
        assert references["shapeCatalogues"] == ["a", "b"]

    def test_package_return_type_raises_for_multiple_non_list_values(self):
        """Test _package_return_type raises ValueError for multiple values and a non-list field.

        This would indicate an internal error."""
        element = DexpiXmlDeserializationElement(
            parse_xml_string('<Object type="Core/EngineeringModel" />')
        )

        with pytest.raises(ValueError):
            element._package_return_type(["first", "second"], is_list_field=False)


class TestDexpiXmlSerializationElement:
    def test_basic_type_dispatch_and_data_serialization(self):
        """Test that DexpiXmlSerializationElement correctly dispatches types to XML tags."""
        metadata = DexpiXmlModelMetadata()

        object_element = DexpiXmlSerializationElement(metadata=metadata)
        object_element.set_id("root-id")
        object_element.set_dexpi_class(
            base_class="PyDexpiBaseModel",
            class_name="EngineeringModel",
            class_uri=EngineeringModel.uri,
        )
        assert object_element.get_element().tag == "Object"
        assert object_element.get_element().get("id") == "root-id"
        assert object_element.get_element().get("type") is not None

        aggregate_element = DexpiXmlSerializationElement(metadata=metadata)
        aggregate_element.set_dexpi_class(
            base_class="PyDexpiDataTypeBaseModel",
            class_name="Color",
            class_uri=Color.uri,
        )
        assert aggregate_element.get_element().tag == "AggregatedDataValue"

        undefined_element = DexpiXmlSerializationElement(metadata=metadata)
        undefined_element.set_dexpi_class(
            base_class="Undefined",
            class_name="Undefined",
            class_uri=Undefined.uri,
        )
        assert undefined_element.get_element().tag == "Undefined"

        serialized_enum = object_element._serialize_data_value(QuantityRange.NORMAL)
        assert serialized_enum.tag == "DataReference"
        assert serialized_enum.get("data") is not None
        assert serialized_enum.get("data").endswith(".Normal")

        serialized_nested = object_element._serialize_data_value(aggregate_element)
        assert serialized_nested is aggregate_element.get_element()

    def test_export_to_string_returns_unicode_xml(self):
        """Test export_to_string returns a unicode XML string with serialized child data."""
        metadata = DexpiXmlModelMetadata()
        element = DexpiXmlSerializationElement(metadata=metadata)
        element.set_id("obj-1")
        element.set_data_attributes({"originatingSystemName": "SystemA"})

        xml_string = element.export_to_string()

        assert isinstance(xml_string, str)
        assert "<Object" in xml_string
        # Written as the schema's id-pattern allows: no hyphen.
        assert 'id="obj_1"' in xml_string
        assert "<Data" in xml_string
        assert 'property="OriginatingSystemName"' in xml_string
        assert "<String>SystemA</String>" in xml_string

    def test_export_writes_carriage_returns_as_character_references(self):
        """A CR in element text is emitted as ``&#13;``, not as a literal CR.

        A literal CR would be rewritten to LF by the parser on the way back in --
        XML 1.0 requires it -- so the value would come back altered.
        """
        element = DexpiXmlSerializationElement(metadata=DexpiXmlModelMetadata())
        element.set_id("obj-1")
        element.set_data_attributes({"originatingSystemName": "line1\r\nline2"})

        xml_string = element.export_to_string()

        assert "<String>line1&#13;\nline2</String>" in xml_string
        assert "\r" not in xml_string
        assert etree.fromstring(xml_string).find(".//String").text == "line1\r\nline2"

    def test_carriage_return_escaping_does_not_touch_escaped_ampersands(self):
        """A user string that reads ``&#13;`` stays data, it does not become a CR.

        lxml escapes the ampersand on the way out (``&amp;#13;``), so the five literal
        characters round-trip as data rather than collapsing into a character
        reference. Any change that emits the string unescaped breaks here.
        """
        element = DexpiXmlSerializationElement(metadata=DexpiXmlModelMetadata())
        element.set_data_attributes({"originatingSystemName": "&#13;"})

        xml_string = element.export_to_string(top_level=False)

        assert "<String>&amp;#13;</String>" in xml_string
        assert etree.fromstring(xml_string).find(".//String").text == "&#13;"

    def test_data_attribute_rejects_unrepresentable_control_characters(self):
        """The message names the attribute, the object and the code point."""
        element = DexpiXmlSerializationElement(metadata=DexpiXmlModelMetadata())
        element.set_id("obj-1")

        with pytest.raises(ValueError) as excinfo:
            element.set_data_attributes({"originatingSystemName": "a\x0bb"})

        message = str(excinfo.value)
        assert "originatingSystemName" in message
        assert "obj-1" in message
        assert "U+000B" in message

    def test_set_id_rejects_control_characters_but_allows_carriage_returns(self):
        """An id is an attribute, so CR is escapable there; C0 controls still are not.

        The guard against over-rejecting: the two halves of the problem are different
        problems and must not be collapsed into one blanket ban.
        """
        element = DexpiXmlSerializationElement(metadata=DexpiXmlModelMetadata())

        with pytest.raises(ValueError, match=r"U\+000B"):
            element.set_id("a\x0bb")

        element.set_id("a\rb")
        assert 'id="a&#13;b"' in element.export_to_string(top_level=False)

    @pytest.mark.parametrize(
        ("metadata", "expected"),
        [
            pytest.param(DexpiXmlModelMetadata(name="a\x00b"), "name", id="name"),
            pytest.param(DexpiXmlModelMetadata(uri="a\x00b"), "uri", id="uri"),
            pytest.param(
                DexpiXmlModelMetadata(
                    imports=[DexpiXmlImport("a\x00b", "Core", "https://example.org")]
                ),
                "prefix",
                id="import-prefix",
            ),
            pytest.param(
                DexpiXmlModelMetadata(imports=[DexpiXmlImport("Core", "Core", "a\x00b")]),
                "source",
                id="import-source",
            ),
        ],
    )
    def test_export_rejects_control_characters_in_document_metadata(self, metadata, expected):
        """Export metadata is caller-supplied too, so it gets the same guard.

        A bad character here corrupts the root element of every exported document
        while the model data is blameless -- the hardest version to diagnose.
        """
        element = DexpiXmlSerializationElement(metadata=metadata)
        with pytest.raises(ValueError, match=expected):
            element.export_to_string()


class TestDexpiXmlSerializer:
    def test_load_from_string_raises_when_model_has_no_object_tag(self):
        """Test load_from_string raises ValueError when  XML data does not contain an Object element."""
        serializer = DexpiXmlSerializer()

        with pytest.raises(ValueError):
            serializer.load_from_string('<Model name="m" uri="u"></Model>')

    def test_byte_stream_string_wrappers_agree(self):
        """Test that the string, bytes and stream entry points load the same model."""
        document = '<Model name="m" uri="u"><Object id="m1" type="Core/EngineeringModel" /></Model>'
        serializer = DexpiXmlSerializer()

        from_string = serializer.load_from_string(document)
        from_bytes = serializer.load_from_bytes(document.encode("utf-8"))
        from_stream = serializer.load_from_stream(BytesIO(document.encode("utf-8")))

        assert type(from_string) is type(from_bytes) is type(from_stream)
        assert from_string.id == from_bytes.id == from_stream.id == "m1"

    def test_bytes_honour_the_declared_encoding(self):
        """Test that bytes are decoded by what the document declares, not by an assumption.

        Decoding to a string first would have to guess an encoding, and guessing UTF-8 here
        produces mojibake rather than an error.
        """
        document = (
            '<?xml version="1.0" encoding="ISO-8859-1"?>'
            '<Model name="café" uri="u"><Object id="m1" type="Core/EngineeringModel" /></Model>'
        )
        serializer = DexpiXmlSerializer()

        model = serializer.load_from_bytes(document.encode("iso-8859-1"))

        assert model.id == "m1"

    def test_export_wrappers(self, monkeypatch):
        """Test that the byte and stream export wrappers encode the string serialization."""
        serializer = DexpiXmlSerializer()
        monkeypatch.setattr(serializer, "export_to_string", lambda _m: "<x/>")

        assert serializer.export_to_bytes(object()) == b"<x/>"

        out_stream = BytesIO()
        serializer.export_to_stream(object(), out_stream)
        assert out_stream.getvalue() == b"<x/>"

    def test_validate_xml_schema_success_and_invalid(self, dexpi_xsd, tmp_path):
        valid_xml = tmp_path / "valid.xml"
        valid_xml.write_text(
            """
<Model name="test" uri="https://example.org">
  <Import prefix="Core" source="https://data.dexpi.org/models/2.0.0/Core.xml" />
  <Object id="m1" type="Core/EngineeringModel" />
</Model>
""".strip(),
            encoding="utf-8",
        )

        DexpiXmlSerializer.validate_xml_schema(valid_xml, dexpi_xsd)

        invalid_xml = tmp_path / "invalid.xml"
        invalid_xml.write_text("<Model><Object /></Model>", encoding="utf-8")
        with pytest.raises(etree.DocumentInvalid):
            DexpiXmlSerializer.validate_xml_schema(invalid_xml, dexpi_xsd)

    def test_export_does_not_rebuild_package_mapping_per_object(self, simple_dexpi_model_factory):
        """Regression guard: export does not rebuild the package mapping per object.

        Exporting consults the class-name -> package-path mapping once per
        serialized object. Rebuilding that mapping on every lookup -- a full
        walk and import of every module under ``pydexpi.pydexpi_classes`` --
        made export of the reference P&ID take seconds rather than a tenth of
        one. The unit tests in ``test_base_model_utils`` prove the mapping is
        cached; this proves the exporter actually benefits from it.

        Compares cache counters before and after rather than clearing the cache
        first, so the test is independent of whether an earlier test already
        warmed it and leaves no global state behind. A cold cache costs one
        miss -- the single build the caching exists to permit -- so the miss
        budget is one, not zero; the regression looked like a miss per serialized
        object. The hits assertion stops the test passing vacuously if export
        ever stops consulting the mapping.

        The coupling to ``cache_info`` is deliberate: swapping the caching
        mechanism should break this loudly rather than silently drop the guard.
        """
        model = simple_dexpi_model_factory()
        before = bmt.get_dexpi_package_mapping.cache_info()

        exported = DexpiXmlSerializer().export_to_string(model)

        after = bmt.get_dexpi_package_mapping.cache_info()
        assert after.misses - before.misses <= 1, "the package mapping was rebuilt during export"
        assert after.hits - before.hits > 10, "expected many lookups; the guard would be vacuous"
        assert exported.count('type="') > 10

    def test_integration_test(self, dexpi_xsd, data_dir, tmp_path):
        """The reference P&ID loads and exports back to the same document, now declaring 2.0.1.

        `data/reference_pid.xml` is a DEXPI 2.0 document: it imports the 2.0.0 Core and Plant
        models. pyDEXPI writes what its classes are, DEXPI 2.0.1, so the export imports the 2.0.1
        models (Process too) and is otherwise the same document. Before the 2.0.1 regeneration
        this test passed the 2.0.0 imports in by hand to compare whole documents.
        """
        xml_path = str(data_dir)
        xml_filename = "reference_pid.xml"

        new_xml_filename = "exported_reference_pid.xml"

        serializer = DexpiXmlSerializer()
        dexpi_model = serializer.load(xml_path, xml_filename)
        serializer.save(dexpi_model, dir_path=tmp_path, filename=new_xml_filename)

        serializer.validate_xml_schema(tmp_path / new_xml_filename, dexpi_xsd)

        root1 = normalize_file(tmp_path / new_xml_filename)
        root2 = normalize_file(xml_path + "/" + xml_filename)
        imports1 = _pop_imports(root1)
        imports2 = _pop_imports(root2)
        assert imports2 == {
            "Core": "https://data.dexpi.org/models/2.0.0/Core.xml",
            "Plant": "https://data.dexpi.org/models/2.0.0/Plant.xml",
        }
        assert imports1 == MODEL_URIS
        string1 = etree.tostring(root1)
        string2 = etree.tostring(root2)
        assert string1 == string2


def _pop_imports(root: etree._Element) -> dict[str, str]:
    """Remove a document's ``<Import>`` elements and return them as ``{prefix: source}``."""
    imports = {}
    for element in root.findall("Import"):
        imports[element.get("prefix")] = element.get("source")
        root.remove(element)
    return imports


class TestDexpiVersion:
    """The DEXPI version pyDEXPI writes is the generated one, never a hand-kept constant."""

    def test_spec_version_is_the_generated_one(self):
        assert pydexpi.DEXPI_SPEC_VERSION == DEXPI_SPEC_VERSION == "2.0.1"

    def test_default_imports_are_the_generated_model_uris(self):
        imports = DexpiXmlModelMetadata().imports
        assert [(i.prefix, i.package, i.source) for i in imports] == [
            ("Core", "Core", "https://data.dexpi.org/models/2.0.1/Core.xml"),
            ("Plant", "Plant", "https://data.dexpi.org/models/2.0.1/Plant.xml"),
            ("Process", "Process", "https://data.dexpi.org/models/2.0.1/Process.xml"),
        ]
        assert {i.prefix: i.source for i in imports} == MODEL_URIS
        # Every model URI names the version the classes are.
        assert all(f"/{DEXPI_SPEC_VERSION}/" in uri for uri in MODEL_URIS.values())

    def test_default_imports_are_fresh_per_document(self):
        """A caller editing one document's imports must not change the next one's."""
        first = DexpiXmlModelMetadata()
        first.imports.append(DexpiXmlImport("X", "X", "urn:x"))
        assert len(DexpiXmlModelMetadata().imports) == len(MODEL_URIS)

    def test_an_exported_document_declares_2_0_1(self, simple_dexpi_model_factory):
        root = parse_xml_string(DexpiXmlSerializer().export_to_string(simple_dexpi_model_factory()))
        assert {i.get("prefix"): i.get("source") for i in root.findall("Import")} == MODEL_URIS

    def test_a_process_diagram_class_is_typed_in_its_2_0_1_package(self):
        """PortNodePosition is new in 2.0.1's Process.Diagram package, so it is written as
        Process/Diagram.PortNodePosition: the package mapping reads the generated module."""
        assert bmt.get_dexpi_package_mapping()["PortNodePosition"] == (
            "Process.Diagram.PortNodePosition"
        )
        element = DexpiXmlSerializationElement(metadata=DexpiXmlModelMetadata())
        assert element._create_dexpi_xml_type("PortNodePosition") == (
            "Process/Diagram.PortNodePosition"
        )


class TestUnderscoreAttributeNames:
    """DEXPI attribute names containing an underscore must survive a round trip.

    The generated classes lowercase the first letter of *every* underscore-separated segment, so
    `ChEBI_Identifier` becomes `chEBI_identifier`. A converter that only touches the first
    character maps it to `chEBI_Identifier`, which matches no field: the attribute is dropped on
    import and written back under the wrong name on export.
    """

    def _underscore_fields(self):
        """Every (class, field) pair in the DEXPI model whose field name contains an underscore."""
        import inspect

        from pydexpi import pydexpi_classes as classes

        found = []
        for name in dir(classes):
            candidate = getattr(classes, name)
            if not inspect.isclass(candidate) or not hasattr(candidate, "model_fields"):
                continue
            found.extend((candidate, field) for field in candidate.model_fields if "_" in field)
        return found

    def test_case_conversion_is_reversible_for_every_underscore_field(self):
        """The two converters are exact inverses over the whole model, not just a special case."""
        deserialization_element = DexpiXmlDeserializationElement(
            parse_xml_string('<Object type="Core/EngineeringModel" />')
        )

        fields = self._underscore_fields()
        assert fields, "no underscore-bearing fields found; this test has lost its subject"

        for _model_class, field in fields:
            # No class: the derivation alone, which a renamed field such as Role.uri_ bypasses.
            dexpi_name = bmt.dexpi_attribute_name(None, field)
            assert deserialization_element._pascal_to_camel_case(dexpi_name) == field

    def test_chebi_and_iupac_identifiers_survive_export_and_import(self, tmp_path):
        """A PureMaterialComponent keeps both identifiers through export and back."""
        from pydexpi.pydexpi_classes.pydexpi_classes import (
            ProcessModel,
            PureMaterialComponent,
        )

        component = PureMaterialComponent(
            id="co2",
            chEBI_identifier="CHEBI:16526",
            iUPAC_identifier="carbon dioxide",
        )
        model = EngineeringModel(
            id="model-1",
            conceptualModel=ProcessModel(id="process-1", materialComponents=[component]),
        )

        serializer = DexpiXmlSerializer()
        exported = serializer.export_to_string(model)

        # Written under the DEXPI spelling, so other tools can read it back.
        assert '<Data property="ChEBI_Identifier">' in exported
        assert '<Data property="IUPAC_Identifier">' in exported

        reloaded = serializer.load_from_string(exported)
        (roundtripped,) = reloaded.conceptualModel.materialComponents
        assert roundtripped.chEBI_identifier == "CHEBI:16526"
        assert roundtripped.iUPAC_identifier == "carbon dioxide"
        assert serializer.loader.error_registry.get_errors() == []


class TestSchemaSafeIds:
    """The schema's ``id-pattern`` is ``[A-Za-z_][A-Za-z_0-9]*``.

    A Proteus file names its objects ``<ClassName>-<n>`` and the parser keeps those ids, so
    every exported document from a Proteus-sourced model was invalid against the schema that
    ships with this repository.
    """

    def test_a_legal_id_is_left_alone(self):
        """Documents that were valid are written exactly as before."""
        ids = ["PlantModel1", "id_0f3c", "_private"]

        assert schema_safe_ids(ids) == {name: name for name in ids}

    @pytest.mark.parametrize(
        ("original", "exported"),
        [
            ("Tank-1", "Tank_1"),
            ("Piping-Network-System-1", "Piping_Network_System_1"),
            ("1Tank", "id_1Tank"),
            ("-1", "_1"),
            ("a b", "a_b"),
        ],
        ids=["hyphen", "several hyphens", "leading digit", "leading hyphen to _", "space"],
    )
    def test_an_illegal_id_is_mapped(self, original, exported):
        """An illegal character becomes ``_``, keeping the id recognisably the upstream one;
        an id that would not start legally is prefixed."""
        assert schema_safe_ids([original]) == {original: exported}

    def test_two_ids_cannot_collide(self):
        """``Tank-1`` and ``Tank_1`` both want ``Tank_1``; the one that was already legal
        keeps it, whichever order they appear in."""
        mapping = schema_safe_ids(["Tank-1", "Tank_1"])

        assert mapping["Tank_1"] == "Tank_1"
        assert mapping["Tank-1"] == "Tank_1_2"
        assert len(set(mapping.values())) == 2

    def test_mapping_an_id_twice_is_stable(self):
        assert schema_safe_ids(["Tank-1", "Tank-1"]) == {"Tank-1": "Tank_1"}


class TestExportedIdsAreSchemaSafe:
    def _model(self):
        """A tank whose chamber the model also references, with Proteus-style ids."""
        chamber = Chamber(id="Chamber-1")
        tank = Tank(id="Tank-1", tagName="T-1", chambers=[chamber])
        return EngineeringModel(
            id="EngineeringModel-1",
            conceptualModel=PlantModel(id="PlantModel-1", taggedPlantItems=[tank]),
        )

    def test_ids_and_references_are_rewritten_together(self, tmp_path, dexpi_xsd):
        serializer = DexpiXmlSerializer()
        exported = serializer.export_to_string(self._model())

        assert 'id="Tank_1"' in exported and "Tank-1" not in exported
        written = tmp_path / "model.xml"
        written.write_text(exported, encoding="utf-8")
        DexpiXmlSerializer.validate_xml_schema(written, dexpi_xsd)

        tree = parse_xml_string(exported)
        ids = {element.get("id") for element in tree.iter() if element.get("id")}
        references = {
            token[1:]
            for element in tree.iter()
            for token in (element.get("objects") or "").split()
            if token.startswith("#")
        }
        assert references <= ids, "a reference to an id that is not in the document"

    def test_the_model_keeps_its_own_ids(self):
        """The rewrite belongs to this serialization format, not to the model: a Proteus id
        is kept for traceability and is what the model still carries afterwards."""
        model = self._model()

        DexpiXmlSerializer().export_to_string(model)

        assert model.id == "EngineeringModel-1"
        assert model.conceptualModel.taggedPlantItems[0].id == "Tank-1"

    def test_a_reload_wires_the_copy_up(self):
        serializer = DexpiXmlSerializer()

        reloaded = serializer.load_from_string(serializer.export_to_string(self._model()))

        (tank,) = reloaded.conceptualModel.taggedPlantItems
        assert tank.id == "Tank_1"
        assert [chamber.id for chamber in tank.chambers] == ["Chamber_1"]
        assert serializer.loader.error_registry.get_errors() == []

    @staticmethod
    def _piped(first: str = "N 1", second: str = "N 2") -> EngineeringModel:
        """A segment from one nozzle to another, the nozzles' ids as given."""
        source, target = Nozzle(id=first), Nozzle(id=second)
        segment = PipingNetworkSegment(id="S 1", sourceItem=source, targetItem=target)
        return EngineeringModel(
            id="M1",
            conceptualModel=PlantModel(
                id="PM1",
                taggedPlantItems=[Tank(id="T 1", nozzles=[source, target])],
                pipingNetworkSystems=[PipingNetworkSystem(id="P1", segments=[segment])],
            ),
        )

    @pytest.mark.parametrize("canonical", [False, True], ids=["ids kept", "ids canonicalized"])
    @pytest.mark.parametrize("first", ["N 1", "N\t1", "N\u00a01", " N1 "])
    def test_a_reference_to_an_id_holding_whitespace_is_mapped_as_one(
        self, first, canonical, tmp_path, dexpi_xsd
    ):
        """#87: ``objects`` separates its references by whitespace, so such an id was written
        as two references and read back as two."""
        serializer = DexpiXmlSerializer(id_canonicalization=canonical)
        exported = serializer.export_to_string(self._piped(first))

        assert 'objects="#N_2"' in exported and _WHOLE_TOKENS not in exported
        written = tmp_path / "model.xml"
        written.write_text(exported, encoding="utf-8")
        DexpiXmlSerializer.validate_xml_schema(written, dexpi_xsd)
        reloaded = serializer.load_from_string(exported)
        assert serializer.loader.error_registry.get_errors() == []
        (system,) = reloaded.conceptualModel.pipingNetworkSystems
        (tank,) = reloaded.conceptualModel.taggedPlantItems
        # by id: canonicalization orders the nozzles by their ids, and NBSP sorts after "N 2"
        nozzles = {nozzle.id: nozzle for nozzle in tank.nozzles}
        assert system.segments[0].sourceItem is nozzles[schema_safe_ids([first])[first]]
        assert system.segments[0].targetItem is nozzles["N_2"]

    def test_an_id_without_whitespace_is_written_as_before(self):
        """Only a reference holding whitespace is kept whole; every other document is written
        byte for byte as before, its ``objects`` joined and split as they were."""
        exported = DexpiXmlSerializer().export_to_string(self._piped("N-1", "N2"))
        assert '<References objects="#N_1" property="SourceItem"/>' in exported
        assert '<References objects="#N2" property="TargetItem"/>' in exported

    def test_a_reference_to_a_missing_id_holding_whitespace_is_one_unresolved_reference(self):
        """An id no object of the document has is written as it is (``N-1`` below), unless it
        holds whitespace: it then takes an id of its own, which no object has either."""
        tank = Tank(id="T1", referencedNotes=[Note(id="X 1"), Note(id="X-1")], nozzles=[])
        model = EngineeringModel(
            id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank, Tank(id="X_1")])
        )
        exported = DexpiXmlSerializer().export_to_string(model)

        assert 'objects="#X_1_2 #X-1"' in exported

    def test_two_unresolved_references_do_not_share_an_id(self):
        """``X 1`` would map onto ``X_1``, which another unresolved reference names."""
        tank = Tank(id="T1", referencedNotes=[Note(id="X 1"), Note(id="X_1")])
        model = EngineeringModel(
            id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank])
        )
        exported = DexpiXmlSerializer().export_to_string(model)

        assert 'objects="#X_1_2 #X_1"' in exported

    def test_held_tokens_are_mapped_whole_beside_others_and_name_references(self):
        """A list of references: an id holding whitespace whose mapping meets an id that was
        legal (``N 1`` and ``N_1``), a legal id, and a name reference."""
        document = parse_xml_string(
            '<Model><Object id="N 1"/><Object id="N_1"/><Object id="Nb"/>'
            '<References property="P"/></Model>'
        )
        (reference,) = document.iter("References")
        _set_references(reference, ["#N 1", "#Nb", "#N_1", "Core/SomeName"])

        _apply_schema_safe_ids(document)

        assert [element.get("id") for element in document.iter("Object")] == ["N_1_2", "N_1", "Nb"]
        assert reference.get("objects") == "#N_1_2 #Nb #N_1 Core/SomeName"
        assert dict(reference.attrib) == {"property": "P", "objects": reference.get("objects")}

    def test_a_fragment_is_written_as_before_and_its_element_kept(self):
        """A fragment keeps its ids, a reference to one holding whitespace included; the tokens
        held whole stay on its element for a document written of it later."""
        element = DexpiXmlSerializer().serializer.serialize(self._piped())
        fragment = element.export_to_string(top_level=False)
        assert 'objects="#N 1"' in fragment and _WHOLE_TOKENS not in fragment
        assert 'objects="#N_1"' in element.export_to_string()

    def test_a_name_reference_is_not_touched(self):
        """``objects`` can also carry a name reference, which names no id and is left as it
        is. pyDEXPI writes only ``#id`` tokens, so this is asserted on the rewrite itself."""
        document = parse_xml_string(
            '<Model><Object id="Tank-1">'
            '<Reference objects="#Tank-1 Core/SomeName"/>'
            "</Object></Model>"
        )

        _apply_schema_safe_ids(document)

        (reference,) = document.iter("Reference")
        assert reference.get("objects") == "#Tank_1 Core/SomeName"
