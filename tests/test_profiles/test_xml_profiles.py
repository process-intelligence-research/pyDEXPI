"""DEXPI profiles in DEXPI XML: ADR 0004, stage 5, X1-X6.

The fixture `example.dexpi.xml` is our own: a plant written with the `Example` and `Graph`
profiles, holding every kind of extension -- a quantity with a unit, a profile literal, a standard
literal, a reference, an ordered composition, a composition whose objects refer back to their
owner, a property of several values, an Undefined value -- and an object of a profile class. It is
what `DexpiXmlSerializer` writes of `fixture_model`, with the attribution pinned.
"""

from __future__ import annotations

import copy
import pickle
import re
from datetime import datetime

import pytest

from pydexpi.attribution import (
    ENV_EXPORT_DATETIME,
    ENV_SYSTEM_NAME,
    ENV_SYSTEM_VERSION,
)
from pydexpi.hashing import model_digest
from pydexpi.loaders import DexpiXmlSerializer, JsonSerializer
from pydexpi.loaders.error_registry import ErrorLevels
from pydexpi.loaders.public import load_xml_string
from pydexpi.profiles import (
    ProfileDefinitionError,
    ProfileError,
    ProfileExportError,
    SchemaRegistry,
    extension_values,
    is_profile_class,
)
from pydexpi.profiles.value_types import ProfileLiteral
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EngineeringModel,
    LengthUnit,
    Nozzle,
    OperationClassification,
    PhysicalQuantity,
    PlantModel,
    ProcessInstrumentationFunction,
    ProcessSignalGeneratingFunction,
    RatioUnit,
    Tank,
    Undefined,
)
from tests.test_profiles.helpers import EXAMPLE, EXAMPLE_URI, FIXTURES, data_property, tiny_profile

GRAPH = FIXTURES / "Graph.xml"
GRAPH_URI = "https://example.org/dexpi/profiles/Graph/1.0"
LEGACY = FIXTURES / "Legacy.xml"
DOCUMENT = FIXTURES / "example.dexpi.xml"
XSD = FIXTURES.parents[2] / "data" / "DEXPI_XML_Schema.xsd"

REGISTRY = SchemaRegistry([EXAMPLE, GRAPH])


@pytest.fixture(autouse=True)
def pinned(monkeypatch):
    """The attribution an export writes, pinned, so that the documents are the same text."""
    monkeypatch.setenv(ENV_SYSTEM_VERSION, "pinned")
    monkeypatch.delenv(ENV_EXPORT_DATETIME, raising=False)
    monkeypatch.delenv(ENV_SYSTEM_NAME, raising=False)


def fixture_model(registry: SchemaRegistry = REGISTRY) -> EngineeringModel:
    """The plant of `example.dexpi.xml`."""
    function = ProcessInstrumentationFunction(id="PIF1")
    first = Nozzle(id="N1", subTagName="N1")
    registry.set(
        first, "Example/NominalDiameter", PhysicalQuantity(value=50.0, unit=LengthUnit.MILLIMETRE)
    )
    registry.set(
        first, "Example/Facing", registry.literal("Example/Profile.FlangeFacing.RaisedFace")
    )
    registry.set(first, "Example/ConnectedInstrument", function)
    second = Nozzle(id="N2", subTagName="N2")
    registry.set(second, "Example/NominalDiameter", Undefined())
    tank = Tank(id="T1", tagName="T-101", nozzles=[first, second])
    registry.set(tank, "Example/DesignCode", "EN 13445")
    registry.set(tank, "Example/Operation", OperationClassification.CONTINUOUSOPERATION)
    registry.set(tank, "Example/Remarks", ["first", "second"])
    records = [
        registry.create(
            "Example/InspectionRecord",
            {
                "Example/InspectionDate": datetime(2026, 3, 1, 9, 30),
                "Example/Inspector": "A. Smith",
            },
            id="IR1",
        ),
        registry.create(
            "Example/InspectionRecord", {"Example/InspectionDate": datetime(2025, 3, 1)}, id="IR2"
        ),
    ]
    registry.set(tank, "Example/InspectionRecords", records)
    attachment = registry.create("Graph/Attachment", {"Graph/Title": "Data sheet"}, id="A1")
    registry.set(attachment, "Graph/AttachedTo", tank)  # a reference back to its owner
    registry.set(tank, "Graph/Attachments", [attachment])
    registry.set(tank, "Graph/Watchers", [function])
    meter = registry.create(
        "Example/FlowMeter", {"Example/MeasuringPrinciple": "Coriolis"}, id="FM1"
    )
    function.processSignalGeneratingFunctions = [
        ProcessSignalGeneratingFunction(id="PSGF1", systems=meter)
    ]
    return EngineeringModel(
        id="M1",
        conceptualModel=PlantModel(
            id="PM1",
            taggedPlantItems=[tank],
            measuringSystems=[meter],
            processInstrumentationFunctions=[function],
        ),
    )


def write(model, registry: SchemaRegistry = REGISTRY, **options) -> str:
    return DexpiXmlSerializer(schema_registry=registry, **options).export_to_string(model)


def read(text: str | bytes, registry: SchemaRegistry | None = REGISTRY, strict: bool = True):
    """The model and the error entries of a load."""
    serializer = DexpiXmlSerializer(schema_registry=registry, strict=strict)
    data = text.encode() if isinstance(text, str) else text
    return serializer.load_from_bytes(data), serializer.get_loading_errors()


def loud(entries, level=None):
    levels = (level,) if level else (ErrorLevels.ERROR, ErrorLevels.CRITICAL)
    return [entry for entry in entries if entry.level in levels]


def text() -> str:
    return DOCUMENT.read_text(encoding="utf-8")


def by_id(model, object_id):
    from pydexpi.profiles.guard import reachable_objects

    return next(obj for obj in reachable_objects(model) if obj.id == object_id)


# -- X1 and X4: the fixture --------------------------------------------------------------------


def test_the_fixture_is_what_the_writer_writes_of_the_model():
    assert write(fixture_model()) == text()


def test_the_fixture_reads_and_is_written_back_byte_for_byte():
    model, entries = read(text())
    assert model is not None, entries
    assert entries == []
    assert write(model) == text()


def test_the_fixture_holds_every_kind_of_extension():
    model, _ = read(text())
    tank, first, second = by_id(model, "T1"), by_id(model, "N1"), by_id(model, "N2")
    function = by_id(model, "PIF1")
    get = REGISTRY.get
    assert type(tank) is Tank and type(first) is Nozzle  # extended objects keep their class
    assert get(first, "Example/NominalDiameter") == PhysicalQuantity(
        value=50.0, unit=LengthUnit.MILLIMETRE
    )
    assert get(second, "Example/NominalDiameter") == Undefined()
    assert get(first, "Example/Facing") == ProfileLiteral(
        REGISTRY.literal("Example/Profile.FlangeFacing.RaisedFace").identity
    )
    assert get(first, "Example/ConnectedInstrument") is function
    assert get(tank, "Example/Operation") is OperationClassification.CONTINUOUSOPERATION
    assert get(tank, "Example/Remarks") == ("first", "second")
    records = get(tank, "Example/InspectionRecords")
    assert [r.id for r in records] == ["IR1", "IR2"]
    assert get(records[0], "Example/InspectionDate") == datetime(2026, 3, 1, 9, 30)
    (attachment,) = get(tank, "Graph/Attachments")
    assert get(attachment, "Graph/AttachedTo") is tank
    assert get(tank, "Graph/Watchers") == (function,)
    meter = by_id(model, "FM1")
    assert (
        is_profile_class(type(meter))
        and meter is function.processSignalGeneratingFunctions[0].systems
    )
    assert get(meter, "Example/MeasuringPrinciple") == "Coriolis"
    # One id space: the objects an extension composes are the model's.
    assert by_id(model, "IR1") is records[0]


def test_the_xml_and_json_models_are_equal_and_digest_alike():
    from_xml, _ = read(text())
    json_serializer = JsonSerializer(schema_registry=REGISTRY)
    from_json = json_serializer.load_from_string(json_serializer.export_to_string(from_xml))
    assert from_json == from_xml
    assert model_digest(from_json) == model_digest(from_xml)


def test_xml_to_json_to_xml_is_the_same_document():
    model, _ = read(text())
    json_serializer = JsonSerializer(schema_registry=REGISTRY)
    again = json_serializer.load_from_string(json_serializer.export_to_string(model))
    assert write(again) == text()
    assert model_digest(again) == model_digest(model)


def test_both_documents_are_valid_dexpi_xml(tmp_path):
    model, _ = read(text())
    written = tmp_path / "written.xml"
    written.write_text(write(model), encoding="utf-8")
    DexpiXmlSerializer.validate_xml_schema(DOCUMENT, XSD)
    DexpiXmlSerializer.validate_xml_schema(written, XSD)


def test_a_copy_and_a_pickle_write_the_same_document():
    model, _ = read(text())
    assert write(copy.deepcopy(model)) == text()
    assert write(pickle.loads(pickle.dumps(model))) == text()


def test_the_document_is_bound_to_the_profiles_it_imports():
    from pydexpi.pydexpi_classes._base import extension_container

    model, _ = read(text())
    assert extension_container(model).profiles == {EXAMPLE_URI, GRAPH_URI}
    # A document importing only one of them is bound to that one (R8).
    one = re.sub(r'<Import prefix="Graph"[^>]*/>', "", text())
    one = re.sub(r'\s*<Components property="Graph/.*?</Components>', "", one, flags=re.S)
    one = re.sub(r'\s*<References objects="#PIF1" property="Graph/[^>]*/>', "", one)
    model, entries = read(one)
    assert entries == []
    assert extension_container(model).profiles == {EXAMPLE_URI}


def test_the_public_loaders_read_it():
    model = load_xml_string(text(), schema_registry=REGISTRY)
    assert write(model) == text()


def test_the_prefix_is_the_documents_own_spelling():
    """A document spelling the profiles with other prefixes reads the same model (X3)."""
    renamed = text().replace('"Example/', '"Ex/').replace('prefix="Example"', 'prefix="Ex"')
    renamed = renamed.replace('"Graph/', '"G/').replace('prefix="Graph"', 'prefix="G"')
    model, entries = read(renamed)
    assert entries == []
    assert write(model) == text()  # written with the registry's prefixes


def test_ids_go_through_the_schema_safe_mapping(tmp_path):
    model = fixture_model()
    by_id(model, "IR1").id = "IR-1"
    by_id(model, "PIF1").id = "PIF-1"
    written = write(model)
    assert 'id="IR_1"' in written and 'objects="#PIF_1"' in written
    assert 'id="IR-1"' not in written and "#PIF-1" not in written
    path = tmp_path / "ids.xml"
    path.write_text(written, encoding="utf-8")
    DexpiXmlSerializer.validate_xml_schema(path, XSD)
    reread, entries = read(written)
    assert entries == []
    assert REGISTRY.get(by_id(reread, "N1"), "Example/ConnectedInstrument") is by_id(
        reread, "PIF_1"
    )


def test_an_extension_reference_to_an_id_holding_whitespace_reads_back(tmp_path):
    """#87: the id is mapped as one token, in a reference of several too."""
    model = fixture_model()
    by_id(model, "PIF1").id = "PIF 1"
    by_id(model, "T1").id = "T\t1"
    written = write(model)
    assert 'objects="#PIF_1"' in written and 'objects="#T_1"' in written
    assert "PIF 1" not in written and "pydexpiWholeObjects" not in written
    path = tmp_path / "ids.xml"
    path.write_text(written, encoding="utf-8")
    DexpiXmlSerializer.validate_xml_schema(path, XSD)
    reread, entries = read(written)
    assert entries == []
    function = by_id(reread, "PIF_1")
    assert REGISTRY.get(by_id(reread, "N1"), "Example/ConnectedInstrument") is function
    assert REGISTRY.get(by_id(reread, "T_1"), "Graph/Watchers") == (function,)
    assert REGISTRY.get(by_id(reread, "A1"), "Graph/AttachedTo") is by_id(reread, "T_1")


# -- X2: spellings -----------------------------------------------------------------------------


def short_forms(document: str) -> str:
    """The document with every class and extension property in its short form."""
    return re.sub(r'(type|property)="(Example|Graph)/[\w.]*\.(\w+)"', r'\1="\2/\3"', document)


def test_the_short_forms_read_the_same_model():
    short = short_forms(text())
    assert 'property="Example/NominalDiameter"' in short and 'type="Example/FlowMeter"' in short
    model, entries = read(short)
    assert entries == []
    assert write(model) == text()


def test_a_bare_name_on_an_object_of_a_profile_class_is_its_property():
    """DEXPI writes a class's own properties bare, as DISC does on its profile classes."""
    bare = (
        text()
        .replace(
            'property="Example/Profile.FlowMeter.MeasuringPrinciple"',
            'property="MeasuringPrinciple"',
        )
        .replace('property="Graph/Profile.Attachment.AttachedTo"', 'property="AttachedTo"')
    )
    assert 'property="MeasuringPrinciple"' in bare and 'property="AttachedTo"' in bare
    model, entries = read(bare)
    assert entries == []
    assert write(model) == text()  # written in the full form


def test_a_bare_name_is_a_standard_field_first():
    """A bare name an object's standard class has stays the standard field, on a profile class
    too; a bare name a class extension injects is no property of the class's own."""
    bare = (
        text()
        .replace(
            '<Object id="FM1" type="Example/Profile.FlowMeter">',
            '<Object id="FM1" type="Example/Profile.FlowMeter"><Data property="MeasuringSystemNumber">'
            "<String>FT-1</String></Data>",
        )
        .replace(
            'property="Example/Profile.ProcessEquipmentExtension.DesignCode"',
            'property="DesignCode"',
        )
    )
    model, entries = read(bare, strict=False)
    assert by_id(model, "FM1").measuringSystemNumber == "FT-1"
    (warning,) = [e for e in entries if "DesignCode" in e.message]
    assert "not a valid data attribute" in warning.message
    assert "'Example/Profile.ProcessEquipmentExtension.DesignCode'" in warning.message
    assert REGISTRY.get(by_id(model, "T1"), "Example/DesignCode") is None


AMBIGUOUS = tiny_profile(
    '<ClassExtension name="EquipmentCodes" baseType="Plant/ProcessEquipment.ProcessEquipment">'
    f"{data_property('Code')}</ClassExtension>"
    '<ClassExtension name="TankCodes" baseType="Plant/ProcessEquipment.Tank">'
    f"{data_property('Code')}</ClassExtension>"
    '<ConcreteClass name="Base" superTypes="Plant/Instrumentation.FlowDetector">'
    f"{data_property('Label')}</ConcreteClass>"
    '<ConcreteClass name="Derived" superTypes="/Base">'
    f"{data_property('Label')}</ConcreteClass>",
    name="Codes",
)


def ambiguous_document(property_name: str = "Codes/Code", obj: str = "") -> str:
    uri = SchemaRegistry([AMBIGUOUS]).profiles[0].uri
    return (
        '<Model name="m" uri="http://example.org/m">'
        '<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>'
        '<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>'
        f'<Import prefix="Codes" source="{uri}"/>'
        '<Object id="M1" type="Core/EngineeringModel"><Components property="ConceptualModel">'
        '<Object id="PM1" type="Plant/PlantModel"><Components property="TaggedPlantItems">'
        f'<Object id="T1" type="Plant/ProcessEquipment.Tank"><Data property="{property_name}">'
        "<String>X</String></Data></Object></Components>"
        f"{obj}</Object></Components></Object></Model>"
    )


def test_an_ambiguous_short_form_is_refused_by_a_strict_load_naming_the_full_forms():
    registry = SchemaRegistry([AMBIGUOUS])
    model, entries = read(ambiguous_document(), registry)
    assert model is None
    (error,) = loud(entries, ErrorLevels.ERROR)
    assert "Codes/Profile.EquipmentCodes.Code" not in error.message  # no Package here
    assert "Codes/EquipmentCodes.Code" in error.message and "Codes/TankCodes.Code" in error.message
    assert error.line == 1 and error.object_id == "T1"
    with pytest.raises(ValueError, match="names more than one property"):
        load_xml_string(ambiguous_document(), schema_registry=registry)


def test_an_ambiguous_short_form_is_reported_and_left_out_by_a_lenient_load():
    registry = SchemaRegistry([AMBIGUOUS])
    model, entries = read(ambiguous_document(), registry, strict=False)
    (error,) = loud(entries)
    assert "names more than one property" in error.message
    assert '<Data property="Codes/Code">' in error.content
    assert len(extension_values(by_id(model, "T1"))) == 0
    full, entries = read(ambiguous_document("Codes/TankCodes.Code"), registry)
    assert entries == [] and registry.get(by_id(full, "T1"), "Codes/TankCodes.Code") == "X"


def test_an_ambiguous_bare_name_on_a_profile_class_names_the_full_forms():
    registry = SchemaRegistry([AMBIGUOUS])
    derived = (
        '<Components property="MeasuringSystems"><Object id="D1" type="Codes/Derived">'
        '<Data property="Label"><String>L</String></Data></Object></Components>'
    )
    model, entries = read(ambiguous_document("Codes/TankCodes.Code", derived), registry)
    assert model is None
    (error,) = loud(entries, ErrorLevels.ERROR)
    assert "Codes/Base.Label" in error.message and "Codes/Derived.Label" in error.message


def test_an_ambiguous_short_class_is_refused_and_reported():
    registry = SchemaRegistry([AMBIGUOUS])
    duplicate = tiny_profile(
        '<Package name="A"><ConcreteClass name="Meter" superTypes="Plant/Instrumentation.FlowDetector"/></Package>'
        '<Package name="B"><ConcreteClass name="Meter" superTypes="Plant/Instrumentation.FlowDetector"/></Package>',
        name="Dup",
    )
    registry = SchemaRegistry([duplicate])
    uri = registry.profiles[0].uri
    document = (
        '<Model name="m" uri="http://example.org/m">'
        '<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>'
        '<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>'
        f'<Import prefix="Dup" source="{uri}"/>'
        '<Object id="M1" type="Core/EngineeringModel"><Components property="ConceptualModel">'
        '<Object id="PM1" type="Plant/PlantModel"><Components property="MeasuringSystems">'
        '<Object id="X1" type="Dup/Meter"/></Components></Object></Components></Object></Model>'
    )
    model, entries = read(document, registry)
    assert model is None
    messages = " ".join(e.message for e in loud(entries))
    assert "Dup/A.Meter" in messages and "Dup/B.Meter" in messages
    model, entries = read(document, registry, strict=False)
    assert model is not None and model.conceptualModel.measuringSystems == []
    assert any("names more than one class" in e.message for e in loud(entries))
    model, entries = read(document.replace("Dup/Meter", "Dup/B.Meter"), registry)
    assert entries == [] and is_profile_class(type(model.conceptualModel.measuringSystems[0]))


def test_a_name_reference_with_a_dexpi_prefix_stays_standard_reading():
    """``property="Plant/...TagName"`` is standard reading's, as before profiles: its derived
    field is no field, reported as such, and nothing more; a type with a prefix no profile's
    is read by its last segment."""
    document = (
        text()
        .replace('property="TagName"', 'property="Plant/ProcessEquipment.Tank.TagName"', 1)
        .replace('type="Plant/ProcessEquipment.Tank"', 'type="Vendor/Equipment.Tank"')
    )
    model, entries = read(document)
    assert model is not None and loud(entries) == []
    (warning,) = [e for e in entries if "TagName" in e.message]
    assert "not a valid data attribute" in warning.message
    assert type(by_id(model, "T1")) is Tank and by_id(model, "T1").tagName is None


# -- X3: imports -------------------------------------------------------------------------------


def unbound(document: str, source: str) -> str:
    return document.replace(f'source="{EXAMPLE_URI}"', f'source="{source}"')


def test_an_unversioned_source_is_refused_by_a_strict_load_naming_the_uri():
    document = unbound(text(), "https://example.org/dexpi/profiles/Example")
    model, entries = read(document)
    assert model is None
    (critical,) = loud(entries)
    assert critical.level == ErrorLevels.CRITICAL and EXAMPLE_URI in critical.message
    assert critical.line is not None


def test_an_unversioned_source_is_bound_by_a_lenient_load_with_a_warning():
    document = unbound(text(), "https://example.org/dexpi/profiles/Example")
    model, entries = read(document, strict=False)
    assert loud(entries) == []
    (warning,) = [e for e in entries if e.level == ErrorLevels.WARNING]
    assert EXAMPLE_URI in warning.message and "names no version" in warning.message
    assert write(model) == text()


def test_an_unknown_source_is_refused_by_a_strict_load():
    document = unbound(text(), "https://example.org/dexpi/profiles/Elsewhere/3.0")
    model, entries = read(document)
    assert model is None
    (critical,) = loud(entries)
    assert "names no DEXPI model and no profile the schema registry holds" in critical.message


def test_an_unknown_source_is_reported_value_by_value_by_a_lenient_load():
    document = unbound(text(), "https://example.org/dexpi/profiles/Elsewhere/3.0")
    model, entries = read(document, strict=False)
    errors = loud(entries)
    # The import; each value spelled Example/ on an object built (not IR1's, IR2's, FM1's); and
    # each type spelled Example/, reported and read by its last segment, as before profiles.
    (notice,) = [e for e in errors if "is reported, a value left out" in e.message]
    assert notice.element == "Import" and notice.line is not None
    values = [
        e
        for e in errors
        if "whose <Import>" in e.message and "its type" not in e.message and "Example/" in e.message
    ]
    types = [e for e in errors if "its type 'Example/" in e.message]
    assert len(values) == len(re.findall(r'property="Example/', document)) - 4
    assert len(types) == 1 and "read as standard" in types[0].message  # FM1; IR1, IR2 unbuilt
    assert any("Unknown DEXPI class: FlowMeter" in e.message for e in errors)
    assert all(e.line is not None for e in values + types)
    assert len(extension_values(by_id(model, "N1"))) == 0
    assert REGISTRY.get(by_id(model, "T1"), "Graph/DesignCode") is None
    assert len(REGISTRY.get(by_id(model, "T1"), "Graph/Attachments")) == 1  # Graph is read
    assert model.conceptualModel.measuringSystems == []


def test_a_type_spelled_with_an_unknown_import_is_refused_or_reported():
    """S3: a type is a use of its prefix, as a property name is (X3); read by its last segment,
    as before, but reported."""
    registry = SchemaRegistry([AMBIGUOUS])
    document = (
        '<Model name="m" uri="http://example.org/m">'
        '<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>'
        '<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>'
        '<Import prefix="Q" source="http://unknown.example/Q/1"/>'
        '<Object id="M1" type="Core/EngineeringModel"><Components property="ConceptualModel">'
        '<Object id="PM1" type="Plant/PlantModel"><Components property="TaggedPlantItems">'
        '<Object id="T1" type="Q/Pkg.Tank"/></Components></Object></Components></Object></Model>'
    )
    model, entries = read(document, registry)
    assert model is None and "names use its prefix" in loud(entries)[0].message
    model, entries = read(document, registry, strict=False)
    assert type(by_id(model, "T1")) is Tank
    assert any("its type 'Q/Pkg.Tank'" in e.message for e in loud(entries))
    # Without a registry, as before profiles: a Tank, and nothing reported.
    model, entries = read(document, None)
    assert type(by_id(model, "T1")) is Tank and entries == []


def test_without_a_registry_a_document_reads_as_before_profiles():
    """M2: without a registry nothing is bound and nothing is refused; each name of a profile
    takes the standard path, which reports it as before profiles, a WARNING."""
    for strict in (True, False):
        model, entries = read(text(), registry=None, strict=strict)
        assert model is not None and by_id(model, "T1").tagName == "T-101"
        # The flow meter, of a class pyDEXPI does not know, is reported as before; nothing
        # names a profile or a registry, and nothing refuses the document.
        assert not [e for e in entries if e.level == ErrorLevels.CRITICAL]
        assert not [e for e in entries if "schema registry" in e.message or "profile" in e.message]
        assert any(
            e.message
            == "Field 'example/Profile.ProcessEquipmentExtension.DesignCode' is not a valid "
            "data attribute for class Tank and will be ignored."
            for e in entries
        )
        assert all(len(extension_values(o)) == 0 for o in (by_id(model, "T1"), by_id(model, "N1")))


def test_prefixed_names_without_any_import_read_as_before_profiles():
    """M2: a prefix the document does not import is bound to no profile: its names take the
    standard path, as before profiles, whatever registry reads it."""
    document = re.sub(r'<Import prefix="(Example|Graph)"[^>]*/>', "", text())
    with_registry, entries = read(document, registry=REGISTRY)
    assert with_registry is not None
    _, standard_entries = read(document, registry=None)
    assert [(e.level, e.message) for e in entries] == [
        (e.level, e.message) for e in standard_entries
    ]
    assert by_id(with_registry, "T1").tagName == "T-101"


def test_an_import_that_spells_nothing_is_read_past():
    """Another vendor's model, imported and not used, is no profile: as before stage 5."""
    document = text().replace(
        '<Import prefix="Example"',
        '<Import prefix="Ext" source="https://vendor.example/models/1.0/Ext.xml"/><Import prefix="Example"',
    )
    _model, entries = read(document)
    assert entries == []


# -- writing -----------------------------------------------------------------------------------


def test_without_a_registry_the_export_still_fails_by_default():
    with pytest.raises(ProfileExportError, match="schema_registry="):
        DexpiXmlSerializer().export_to_string(fixture_model())
    lossy = DexpiXmlSerializer().export_lossy(fixture_model())
    assert "Example/" not in lossy.text and lossy.report


def test_a_registry_without_a_used_profile_refuses_the_export():
    with pytest.raises(ProfileExportError, match=GRAPH_URI):
        write(fixture_model(), SchemaRegistry([EXAMPLE]))


def test_a_standard_model_is_written_as_before_with_a_registry():
    model = EngineeringModel(id="M1", conceptualModel=PlantModel(id="PM1"))
    assert write(model) == DexpiXmlSerializer().export_to_string(model)


def test_a_composition_cycle_through_an_extension_is_refused():
    from pydexpi.pydexpi_classes._base import extension_container, replace_extension_container

    profile = tiny_profile(
        '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
        '<CompositionProperty name="Parts" lower="0" isOrdered="false">'
        '<ClassReference type="Plant/ProcessEquipment.Tank"/></CompositionProperty>'
        "</ClassExtension>",
        name="Parts",
    )
    registry = SchemaRegistry([profile])
    outer, inner = Tank(id="T1"), Tank(id="T2")
    registry.set(outer, "Parts/Parts", [inner])
    with pytest.raises(ProfileError, match="cannot compose it in turn"):
        registry.set(inner, "Parts/Parts", [outer])
    # Past the registry, as a container made by hand would be: the writer refuses it too.
    container = extension_container(outer)
    (name,) = list(container)
    replace_extension_container(inner, container.replaced(name, (outer,), container.kind(name)))
    model = EngineeringModel(
        id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[outer])
    )
    with pytest.raises(ProfileError, match="composes itself"):
        write(model, registry)


def test_a_union_of_text_and_date_reads_back_as_written():
    profile = tiny_profile(
        '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
        '<DataProperty name="When" lower="0" upper="1" isOrdered="false" isUnique="false">'
        '<UnionDataType><DataTypeReference type="Builtin/String"/>'
        '<DataTypeReference type="Builtin/DateTime"/></UnionDataType></DataProperty>'
        "</ClassExtension>",
        name="When",
    )
    registry = SchemaRegistry([profile])
    for value in ("2026-01-01T00:00:00", datetime(2026, 1, 1)):
        tank = Tank(id="T1")
        registry.set(tank, "When/When", value)
        model = EngineeringModel(
            id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank])
        )
        reread, entries = read(write(model, registry), registry)
        assert entries == []
        assert registry.get(by_id(reread, "T1"), "When/When") == value
        assert type(registry.get(by_id(reread, "T1"), "When/When")) is type(value)


# -- what is never dropped silently ------------------------------------------------------------


def test_reference_data_by_name_is_reported_and_never_read_as_an_id():
    """A name reference among a reference's objects names reference data (X8); one the
    profile does not hold is reported, never read as an id."""
    document = text().replace(
        'objects="#PIF1" property="Example/Profile.NozzleExtension.ConnectedInstrument"',
        'objects="Example/Profile.Codes.PIF1" property="Example/Profile.NozzleExtension.ConnectedInstrument"',
    )
    assert document != text()
    assert read(document)[0] is None
    model, entries = read(document, strict=False)
    (error,) = loud(entries)
    assert "reference data" in error.message and "X8" in error.message
    assert REGISTRY.get(by_id(model, "N1"), "Example/ConnectedInstrument") is None


def test_a_dangling_extension_reference_is_reported():
    document = text().replace(
        'objects="#PIF1" property="Example/', 'objects="#Nowhere" property="Example/'
    )
    _model, entries = read(document, strict=False)
    (error,) = loud(entries)
    assert "no object of the document has the id 'Nowhere'" in error.message


def test_several_values_for_one_are_refused_never_cut():
    document = text().replace(
        "<String>EN 13445</String>", "<String>EN 13445</String><String>ASME</String>"
    )
    assert read(document)[0] is None
    model, entries = read(document, strict=False)
    (error,) = loud(entries)
    assert "holds one value, and the document gives 2" in error.message
    assert REGISTRY.get(by_id(model, "T1"), "Example/DesignCode") is None


def test_a_property_given_in_several_elements_holds_all_their_values():
    document = text().replace(
        "<String>second</String>\n            </Data>",
        '<String>second</String>\n            </Data><Data property="Example/Remarks"><String>third</String></Data>',
    )
    assert document != text()
    model, entries = read(document)
    assert entries == []
    assert REGISTRY.get(by_id(model, "T1"), "Example/Remarks") == ("first", "second", "third")


def test_a_wrong_value_is_reported_with_its_line():
    document = text().replace("<String>Coriolis</String>", "<Double>1.0</Double>")
    _model, entries = read(document, strict=False)
    (error,) = loud(entries)
    assert "a str is expected" in error.message and error.line is not None
    assert "<Double>1.0</Double>" in error.content


# -- X5: a profile importing DEXPI 2.0.0 -------------------------------------------------------


def test_a_profile_importing_dexpi_2_0_0_is_read_as_2_0_1():
    registry = SchemaRegistry([LEGACY])
    (prop,) = [p for p in registry.properties_of(Tank) if p.name == "FillLevel"]
    assert prop.value_type.unit is RatioUnit
    notes = registry.migration_notes
    assert any(
        "Core/PhysicalQuantities.PercentageUnit (DEXPI 2.0.0) is read as "
        "Core/PhysicalQuantities.RatioUnit (DEXPI 2.0.1)" in note
        for note in notes
    )
    assert any("models/2.0.0/Core.xml" in note for note in notes)
    assert all(
        note.startswith("Legacy (https://example.org/dexpi/profiles/Legacy/1.0)") for note in notes
    )
    assert SchemaRegistry([EXAMPLE]).migration_notes == ()


def test_the_fingerprint_of_a_migrated_profile_is_deterministic():
    from pydexpi.profiles import read_profile

    data = LEGACY.read_bytes()
    assert read_profile(data).fingerprint == read_profile(data).fingerprint
    respelled = data.replace(b'prefix="Core"', b'prefix="C"').replace(b'"Core/', b'"C/')
    assert read_profile(respelled).fingerprint == read_profile(data).fingerprint


def test_a_name_dexpi_2_0_1_lacks_stays_an_error():
    data = (
        LEGACY.read_bytes()
        .replace(b"PercentageUnit", b"PerMilleUnit")
        .replace(b"Legacy/1.0", b"Legacy/1.0-broken")
    )
    with pytest.raises(ProfileDefinitionError, match="binds a type"):
        SchemaRegistry([data])


def test_an_instance_of_a_migrated_profile_round_trips_in_xml():
    registry = SchemaRegistry([LEGACY])
    tank = Tank(id="T1")
    registry.set(tank, "Legacy/FillLevel", PhysicalQuantity(value=0.5, unit=RatioUnit.PERCENT))
    model = EngineeringModel(id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank]))
    written = write(model, registry)
    reread, entries = read(written, registry)
    assert entries == [] and write(reread, registry) == written


# -- X6: a profile class without a supertype ---------------------------------------------------


def constrained(registry: SchemaRegistry) -> EngineeringModel:
    tank = Tank(id="T1")
    constraint = registry.create(
        "Legacy/Constraint",
        {"Legacy/Expression": "level < 0.9", "Legacy/ConstrainedItems": [tank]},
        id="C1",
    )
    plant = PlantModel(id="PM1", taggedPlantItems=[tank])
    registry.set(plant, "Legacy/Constraints", [constraint])
    return EngineeringModel(id="M1", conceptualModel=plant)


def test_a_profile_class_without_a_supertype_derives_from_the_base_model():
    from pydexpi.pydexpi_classes._base import PyDexpiBaseModel

    registry = SchemaRegistry([LEGACY])
    root = registry.profile_class("Legacy/Constraint")
    assert root.__bases__ == (PyDexpiBaseModel,)
    model = constrained(registry)
    assert pickle.loads(pickle.dumps(model)) == model
    written = write(model, registry)
    assert 'type="Legacy/Profile.Constraint"' in written
    reread, entries = read(written, registry)
    assert entries == [] and write(reread, registry) == written
    (constraint,) = registry.get(reread.conceptualModel, "Legacy/Constraints")
    assert registry.get(constraint, "Legacy/ConstrainedItems") == (by_id(reread, "T1"),)
    json_serializer = JsonSerializer(schema_registry=registry)
    assert json_serializer.load_from_string(json_serializer.export_to_string(reread)) == reread


def test_the_lossy_export_leaves_out_one_an_extension_composes():
    registry = SchemaRegistry([LEGACY])
    export = DexpiXmlSerializer().export_lossy(constrained(registry))
    assert [o.object_id for o in export.report.omitted_objects] == ["C1"]


def test_the_lossy_export_refuses_one_a_standard_composition_holds():
    registry = SchemaRegistry([LEGACY])
    model = constrained(registry)
    constraint = registry.get(model.conceptualModel, "Legacy/Constraints")[0]
    registry.set(model.conceptualModel, "Legacy/Constraints", [])
    # Only past validation can a standard composition hold it: no standard field takes it.
    model.conceptualModel.__dict__["taggedPlantItems"].append(constraint)
    with pytest.raises(ProfileExportError, match="derives from no DEXPI class"):
        DexpiXmlSerializer().export_lossy(model)


def test_an_instance_importing_dexpi_2_0_0_is_converted_with_its_extension_values():
    """X5: an instance document importing DEXPI 2.0.0 is converted before any object is built,
    the values of its extension properties included."""
    registry = SchemaRegistry([LEGACY])
    tank = Tank(id="T1")
    registry.set(tank, "Legacy/FillLevel", PhysicalQuantity(value=0.5, unit=RatioUnit.PERCENT))
    model = EngineeringModel(id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank]))
    written = write(model, registry)
    old = written.replace("models/2.0.1/", "models/2.0.0/").replace("RatioUnit", "PercentageUnit")
    reread, entries = read(old, registry)
    assert loud(entries) == []
    assert any("PercentageUnit" in e.message for e in entries)  # the conversion's INFO
    assert registry.get(by_id(reread, "T1"), "Legacy/FillLevel") == PhysicalQuantity(
        value=0.5, unit=RatioUnit.PERCENT
    )


# -- R3 and R8 at the XML boundary ---------------------------------------------------------------


def test_a_profile_constraint_not_met_refuses_a_strict_load():
    document = re.sub(
        r'\s*<Data property="Example/Profile.InspectionRecord.InspectionDate">\s*'
        r"<DateTime>2025-03-01T00:00:00</DateTime>\s*</Data>",
        "",
        text(),
    )
    assert document != text()
    model, entries = read(document)
    assert model is None
    assert any("at least 1 are required" in e.message for e in loud(entries))
    model, entries = read(document, strict=False)
    assert model is not None and any("at least 1 are required" in e.message for e in entries)


def test_a_bare_unknown_name_is_reported_by_the_standard_route_in_json_too():
    import json

    model = EngineeringModel(
        id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[Tank(id="T1")])
    )
    registry = SchemaRegistry([EXAMPLE])
    tank = by_id(model, "T1")
    registry.set(tank, "Example/DesignCode", "X")
    document = json.loads(JsonSerializer().export_to_string(model))
    document["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0]["data"] = {
        "designCode": "Y"
    }
    serializer = JsonSerializer(schema_registry=registry)
    serializer.load_from_string(json.dumps(document))
    (warning,) = [e for e in serializer.get_loading_errors() if "designCode" in e.message]
    assert "'Example/Profile.ProcessEquipmentExtension.DesignCode'" in warning.message


def test_a_bare_reference_to_reference_data_on_a_profile_class_is_reported_never_an_id():
    """DISC's ``<References property="Symbol" objects="<prefix>/<symbol>"/>`` on an object of a
    profile class: the bare name is the class's property (X2); the name reference is reference
    data (X8): one the profile does not hold is reported, never read as an id -- not even where
    an object has that id."""
    profile = tiny_profile(
        '<ConcreteClass name="SymbolUsage" superTypes="Plant/Instrumentation.FlowDetector">'
        '<ReferenceProperty name="Symbol" lower="0" upper="1" oppositeLower="0" '
        'isOrdered="false" isUnique="false">'
        '<ClassReference type="Plant/Instrumentation.FlowDetector"/></ReferenceProperty>'
        "</ConcreteClass>",
        name="Symbols",
    )
    registry = SchemaRegistry([profile])
    uri = registry.profiles[0].uri
    document = (
        '<Model name="m" uri="http://example.org/m">'
        '<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>'
        '<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>'
        f'<Import prefix="Symbols" source="{uri}"/>'
        '<Object id="M1" type="Core/EngineeringModel"><Components property="ConceptualModel">'
        '<Object id="PM1" type="Plant/PlantModel"><Components property="MeasuringSystems">'
        '<Object id="SYM1" type="Symbols/SymbolUsage"/>'
        '<Object id="S1" type="Symbols/SymbolUsage">'
        '<References property="Symbol" objects="Symbols/SYM1"/></Object>'
        "</Components></Object></Components></Object></Model>"
    )
    assert read(document, registry)[0] is None
    model, entries = read(document, registry, strict=False)
    (error,) = loud(entries)
    assert "reference data" in error.message and error.object_id == "S1"
    assert 'objects="Symbols/SYM1"' in error.content
    assert registry.get(by_id(model, "S1"), "Symbols/Symbol") is None
    # Spelled as an id, it is one.
    model, entries = read(document.replace('objects="Symbols/SYM1"', 'objects="#SYM1"'), registry)
    assert entries == [] and registry.get(by_id(model, "S1"), "Symbols/Symbol") is by_id(
        model, "SYM1"
    )


def test_a_composition_given_in_two_elements_holds_each_object_once():
    document = text().replace(
        '<Object id="IR2" type="Example/Profile.InspectionRecord">',
        '</Components><Components property="Example/InspectionRecords">'
        '<Object id="IR2" type="Example/Profile.InspectionRecord">',
    )
    assert document != text()
    model, entries = read(document)
    assert entries == []
    records = REGISTRY.get(by_id(model, "T1"), "Example/InspectionRecords")
    assert [r.id for r in records] == ["IR1", "IR2"]
    assert write(model) == text()


def test_a_standard_cycle_below_an_extension_composed_object_ends_in_the_exporters_error(
    monkeypatch,
):
    """#84 below an extension composition: the writer refuses the graph first
    (`refuse_broken_graph`), and the exporter's own guard, which writes what an extension
    composes through `serialize`, ends the walk with its ValueError, never a RecursionError."""
    from pydexpi.loaders import xml_serializer
    from pydexpi.pydexpi_classes.pydexpi_classes import ProcessStep

    profile = tiny_profile(
        '<Import prefix="Process" source="https://data.dexpi.org/models/2.0.1/Process.xml"/>'
        '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
        '<CompositionProperty name="Steps" lower="0" isOrdered="false">'
        '<ClassReference type="Process/Process.ProcessStep"/></CompositionProperty>'
        "</ClassExtension>",
        name="Steps",
    )
    registry = SchemaRegistry([profile])
    first = ProcessStep(id="A", identifier="A")
    second = ProcessStep(id="B", identifier="B", subProcessSteps=[first])
    first.subProcessSteps = [second]
    outer = ProcessStep(id="X", identifier="X", subProcessSteps=[first])
    tank = Tank(id="T1")
    registry.set(tank, "Steps/Steps", [outer])
    model = EngineeringModel(id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank]))
    with pytest.raises(ProfileError, match="composed by more than one object"):
        write(model, registry)
    monkeypatch.setattr(xml_serializer, "refuse_broken_graph", lambda *_: None)
    with pytest.raises(ValueError, match=r"ProcessStep '[AB]' composes itself \(") as raised:
        write(model, registry)
    assert not isinstance(raised.value, ProfileError)  # the exporter's, not the graph check's


def test_load_xml_for_yaml_takes_the_registry():
    yaml_notation = pytest.importorskip("pydexpi.loaders.yaml_notation")
    loaded = yaml_notation.load_xml_for_yaml(DOCUMENT.read_bytes(), schema_registry=REGISTRY)
    assert loaded.errors == ()
    model, _ = read(text())
    assert loaded.model == model
    documents = yaml_notation.dump_yaml(loaded.model, loaded.metadata, schema_registry=REGISTRY)
    assert "Example/Profile.NozzleExtension.NominalDiameter" in documents.model
    standard = yaml_notation.load_xml_for_yaml(DOCUMENT.read_bytes())  # as before profiles
    assert len(extension_values(by_id(standard.model, "T1"))) == 0
