"""DEXPI XML with profiles, after the review of stage 5 (ADR 0004, X1-X8): imports given twice,
documents without profiles, text where values go, a lenient load's dangling references,
the export metadata's prefixes, name clashes, reference data that cannot be built, the depth a
reader accepts, and the fingerprint of reference data."""

from __future__ import annotations

import contextlib

import pytest

from pydexpi.attribution import ENV_EXPORT_DATETIME, ENV_SYSTEM_NAME, ENV_SYSTEM_VERSION
from pydexpi.loaders import DexpiXmlSerializer, JsonSerializer
from pydexpi.loaders.error_registry import ErrorLevels
from pydexpi.loaders.xml_profiles import MAX_ELEMENT_DEPTH
from pydexpi.loaders.xml_serializer import DexpiXmlImport, DexpiXmlModelMetadata
from pydexpi.profiles import SchemaRegistry, extension_values
from pydexpi.profiles.metamodel import read_profile
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EngineeringModel,
    Nozzle,
    PlantModel,
    Tank,
)
from pydexpi.validation import validate
from tests.test_profiles.helpers import (
    EXAMPLE,
    EXAMPLE_URI,
    FIXTURES,
    data_property,
    tiny_profile,
)

CODES = FIXTURES / "Codes.xml"
REGISTRY = SchemaRegistry([EXAMPLE])
CORE = '<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>'
PLANT = '<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>'


@pytest.fixture(autouse=True)
def pinned(monkeypatch):
    monkeypatch.setenv(ENV_SYSTEM_VERSION, "pinned")
    monkeypatch.delenv(ENV_EXPORT_DATETIME, raising=False)
    monkeypatch.delenv(ENV_SYSTEM_NAME, raising=False)


def document(imports: str, tank: str = "", tank_type: str = "Plant/ProcessEquipment.Tank") -> str:
    """A plant with one tank, T1, with a nozzle N1, after *imports*; *tank* inside the tank."""
    return (
        f'<Model name="m" uri="http://example.org/m">{CORE}{PLANT}{imports}'
        '<Object id="M1" type="Core/EngineeringModel"><Components property="ConceptualModel">'
        '<Object id="PM1" type="Plant/PlantModel"><Components property="TaggedPlantItems">'
        f'<Object id="T1" type="{tank_type}"><Data property="TagName"><String>T-1</String></Data>'
        '<Components property="Nozzles"><Object id="N1" type="Plant/ProcessEquipment.Nozzle"/>'
        f"</Components>{tank}</Object></Components></Object></Components></Object></Model>"
    )


def read(text: str, registry: SchemaRegistry | None = REGISTRY, strict: bool = True):
    serializer = DexpiXmlSerializer(schema_registry=registry, strict=strict)
    return serializer.load_from_string(text), serializer.get_loading_errors()


def loud(entries):
    return [e for e in entries if e.level in (ErrorLevels.ERROR, ErrorLevels.CRITICAL)]


def tank_of(model) -> Tank:
    return model.conceptualModel.taggedPlantItems[0]


EXAMPLE_IMPORT = f'<Import prefix="Example" source="{EXAMPLE_URI}"/>'
DESIGN_CODE = (
    '<Data property="Example/Profile.ProcessEquipmentExtension.DesignCode">'
    "<String>EN 13445</String></Data>"
)


# -- M1: a prefix or a profile imported twice --------------------------------------------------


def test_a_prefix_imported_twice_is_read_as_before_without_a_registry():
    twice = '<Import prefix="V" source="http://a"/><Import prefix="V" source="http://b"/>'
    for strict in (True, False):
        model, entries = read(document(twice), None, strict)
        assert model is not None and entries == []


def test_a_prefix_imported_twice_is_a_warning_unless_a_name_uses_it_in_a_strict_load():
    twice = '<Import prefix="V" source="http://a"/><Import prefix="V" source="http://b"/>'
    model, entries = read(document(EXAMPLE_IMPORT + twice, DESIGN_CODE))
    assert model is not None and loud(entries) == []
    (warning,) = [e for e in entries if e.level == ErrorLevels.WARNING]
    assert "imported a second time" in warning.message and warning.line is not None
    used = document(twice, '<Data property="V/Foo"><String>x</String></Data>')
    model, entries = read(used)
    assert model is None and "which one they mean is not known" in loud(entries)[0].message
    model, entries = read(used, strict=False)
    assert model is not None
    assert any("is imported twice" in e.message for e in loud(entries))


def test_a_profile_imported_under_two_prefixes_is_bound_under_both():
    both = EXAMPLE_IMPORT + f'<Import prefix="Ex" source="{EXAMPLE_URI}"/>'
    text = document(
        both,
        DESIGN_CODE + '<Data property="Ex/Remarks"><String>a</String></Data>',
    )
    for strict in (True, False):
        model, entries = read(text, strict=strict)
        assert entries == []
        assert REGISTRY.get(tank_of(model), "Example/DesignCode") == "EN 13445"
        assert REGISTRY.get(tank_of(model), "Example/Remarks") == ("a",)


def test_a_profile_under_a_dexpi_models_name_is_refused_with_a_clear_message():
    text = document(f'<Import prefix="Process" source="{EXAMPLE_URI}"/>')
    model, entries = read(text, strict=False)
    assert model is None
    (critical,) = loud(entries)
    assert "under 'Process', which is the name of a DEXPI model, DEXPI's own" in critical.message


# -- M2: without profiles nothing changes -----------------------------------------------------


@pytest.mark.parametrize(
    ("imports", "spelled"),
    [
        ("", "Vendor/Foo"),
        ("", "Plnt/TagName"),
        ("", "http://vendor/Foo"),
        ('<Import prefix="Vendor" source="http://vendor.example/model"/>', "Vendor/Foo"),
    ],
)
def test_a_prefixed_name_without_profiles_takes_the_standard_path(imports, spelled):
    """M2: no registry, so the document reads as before profiles: one WARNING."""
    text = document(imports, f'<Data property="{spelled}"><String>x</String></Data>')
    for strict in (True, False):
        model, entries = read(text, None, strict)
        assert model is not None
        (warning,) = entries
        assert warning.level == ErrorLevels.WARNING
        assert "is not a valid data attribute for class Tank" in warning.message


def test_a_document_reading_as_before_profiles_with_a_registry_that_binds_nothing():
    """A prefix not imported names no profile, whatever registry reads the document."""
    text = document("", '<Data property="Vendor/Foo"><String>x</String></Data>')
    assert [(e.level, e.message) for e in read(text)[1]] == [
        (e.level, e.message) for e in read(text, None)[1]
    ]


# -- M3 and N2: text where values go, and an empty element -----------------------------------


@pytest.mark.parametrize(
    "element",
    [
        '<Data property="Example/Remarks">lost</Data>',
        '<Data property="Example/Remarks"><String>a</String>lost</Data>',
        '<References property="Example/Remarks">#N1</References>',
        '<Components property="Example/InspectionRecords">lost</Components>',
    ],
)
def test_text_in_a_property_element_is_reported_never_dropped(element):
    text = document(EXAMPLE_IMPORT, element)
    model, entries = read(text)
    assert model is None
    model, entries = read(text, strict=False)
    (error,) = [e for e in loud(entries) if "holds the text" in e.message]
    assert "'lost'" in error.message or "'#N1'" in error.message
    assert error.line is not None and error.content


def test_an_empty_element_of_an_optional_property_is_no_value():
    model, entries = read(
        document(EXAMPLE_IMPORT, '<Data property="Example/DesignCode"/>'), strict=True
    )
    assert model is not None and entries == []
    assert REGISTRY.get(tank_of(model), "Example/DesignCode") is None


# -- S4: a lenient load leaves out the references to what it left out ------------------------

PARTS = tiny_profile(
    '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
    '<CompositionProperty name="Parts" lower="0" isOrdered="false">'
    '<ClassReference type="Plant/ProcessEquipment.Nozzle"/></CompositionProperty>'
    '<ReferenceProperty name="Refs" lower="0" isOrdered="false" isUnique="true" '
    'oppositeLower="0"><ClassReference type="Plant/ProcessEquipment.Nozzle"/>'
    "</ReferenceProperty></ClassExtension>",
    name="Parts",
)


def test_a_reference_to_an_object_left_out_is_left_out_and_reported():
    registry = SchemaRegistry([PARTS])
    uri = registry.profiles[0].uri
    text = document(
        f'<Import prefix="Parts" source="{uri}"/>',
        '<Components property="Parts/Parts"><Object id="N9" type="Plant/ProcessEquipment.Nozzle"/>'
        '<Object id="X9" type="Plant/ProcessEquipment.Tank"/></Components>'
        '<References property="Parts/Refs" objects="#N9 #N1"/>',
    )
    assert read(text, registry)[0] is None
    model, entries = read(text, registry, strict=False)
    tank = tank_of(model)
    assert registry.get(tank, "Parts/Parts") == ()
    assert registry.get(tank, "Parts/Refs") == (tank.nozzles[0],)  # N1 kept, N9 left out
    (dropped,) = [e for e in loud(entries) if "is left out" in e.message]
    assert "N9" in dropped.message and dropped.object_id == "T1"
    DexpiXmlSerializer(schema_registry=registry).export_to_string(model)
    JsonSerializer().export_to_string(model)


# -- S1: the export metadata's prefix ---------------------------------------------------------


def test_a_profile_the_export_metadata_imports_is_spelled_with_its_prefix():
    tank = Tank(id="T1", tagName="T-1")
    REGISTRY.set(tank, "Example/DesignCode", "EN 13445")
    model = EngineeringModel(id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank]))
    defaults = DexpiXmlModelMetadata()
    metadata = DexpiXmlModelMetadata(
        defaults.name,
        defaults.uri,
        [*defaults.imports, DexpiXmlImport("Ex", "Ex/", EXAMPLE_URI)],
    )
    text = DexpiXmlSerializer(export_metadata=metadata, schema_registry=REGISTRY).export_to_string(
        model
    )
    assert text.count(EXAMPLE_URI) == 1
    assert 'property="Ex/Profile.ProcessEquipmentExtension.DesignCode"' in text
    reread, entries = read(text)
    assert entries == [] and REGISTRY.get(tank_of(reread), "Example/DesignCode") == "EN 13445"


# -- S5: names two properties of one profile share --------------------------------------------


def test_the_registry_lists_the_names_two_applicable_properties_share():
    profile = tiny_profile(
        '<ClassExtension name="EquipmentCodes" baseType="Plant/ProcessEquipment.ProcessEquipment">'
        f"{data_property('Code')}</ClassExtension>"
        '<ClassExtension name="TankCodes" baseType="Plant/ProcessEquipment.Tank">'
        f"{data_property('Code')}</ClassExtension>"
        '<ClassExtension name="NozzleCodes" baseType="Plant/ProcessEquipment.Nozzle">'
        f"{data_property('Label')}</ClassExtension>"
        '<ClassExtension name="ChamberCodes" baseType="Plant/ProcessEquipment.Chamber">'
        f"{data_property('Label')}</ClassExtension>",
        name="Clash",
    )
    registry = SchemaRegistry([profile])
    (clash,) = registry.name_clashes  # Label: a nozzle is no chamber, nor the reverse
    assert "Clash/EquipmentCodes.Code and Clash/TankCodes.Code share the name Code" in clash
    assert "both apply to Tank" in clash and "Clash/Code names neither" in clash
    assert REGISTRY.name_clashes == ()


# -- S6: reference data the model refers to is built and checked ------------------------------


def test_reference_data_that_cannot_be_built_is_a_profile_issue():
    source = (
        CODES.read_text(encoding="utf-8")
        .replace("<String>M</String>", "<Integer>1</Integer>")
        .replace("Codes/1.0", "Codes/1.0-review-s6")
    )
    registry = SchemaRegistry([source.encode()])
    tank = Tank(id="T1", tagName="T-1")
    registry.set(tank, "Codes/TypeCode", registry.reference_data("Codes/Codes.TypeCodes.Motor"))
    model = EngineeringModel(id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank]))
    report = validate(model, schema_registry=registry)
    (issue,) = report.profile
    assert "Codes.TypeCodes.Motor, which cannot be built" in issue.message
    assert not report.passed
    text = DexpiXmlSerializer(schema_registry=registry).export_to_string(model)
    loaded, entries = read(text, registry)
    assert loaded is None and any("cannot be built" in e.message for e in entries)


# -- N3: no document deeper than a reader accepts ---------------------------------------------

DEEP = tiny_profile(
    '<ConcreteClass name="Node" superTypes="Core/ConceptualObject">'
    '<CompositionProperty name="Children" lower="0" upper="1" isOrdered="false">'
    '<ClassReference type="/Node"/></CompositionProperty></ConcreteClass>'
    '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
    '<CompositionProperty name="Tree" lower="0" upper="1" isOrdered="false">'
    '<ClassReference type="/Node"/></CompositionProperty></ClassExtension>',
    name="Deep",
)


def deep(levels: int, registry: SchemaRegistry) -> EngineeringModel:
    top = current = registry.create("Deep/Node", id="C0")
    for level in range(1, levels):
        child = registry.create("Deep/Node", id=f"C{level}")
        registry.set(current, "Deep/Children", child)
        current = child
    tank = Tank(id="T1", tagName="T-1")
    registry.set(tank, "Deep/Tree", top)
    return EngineeringModel(id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank]))


@pytest.mark.parametrize("levels", [126, 2000])
def test_a_document_deeper_than_a_reader_accepts_is_refused_before_it_is_written(levels):
    registry = SchemaRegistry([DEEP])
    with pytest.raises(
        ValueError, match=rf"would sit \d+ or more elements deep.*accepts {MAX_ELEMENT_DEPTH}"
    ):
        DexpiXmlSerializer(schema_registry=registry).export_to_string(deep(levels, registry))


def test_the_deepest_document_a_reader_accepts_is_written_and_read():
    registry = SchemaRegistry([DEEP])
    from lxml import etree

    text = DexpiXmlSerializer(schema_registry=registry).export_to_string(deep(125, registry))
    tree = etree.fromstring(text.encode(), etree.XMLParser(huge_tree=True))
    assert max(len(list(e.iterancestors())) + 1 for e in tree.iter()) == MAX_ELEMENT_DEPTH
    model, entries = read(text, registry)
    assert model is not None and entries == []


def test_the_deepest_standard_fixture_is_far_from_the_limit():
    from lxml import etree

    root = FIXTURES.parents[2] / "data"
    deepest = max(
        max(len(list(e.iterancestors())) + 1 for e in etree.parse(str(path)).iter())
        for path in [root / "reference_pid.xml", root / "dexpi_2_0_1" / "synthetic_process.xml"]
    )
    assert deepest < MAX_ELEMENT_DEPTH // 4


# -- N4 and N5: reference data's fingerprint and prefixes -------------------------------------


def test_the_order_of_top_level_reference_data_does_not_change_the_fingerprint():
    text = CODES.read_text(encoding="utf-8")
    motor = text[
        text.index('      <Object name="Motor"') : text.index('      <Object name="Valve"')
    ]
    valve_start = text.index('      <Object name="Valve"')
    valve = text[valve_start : text.index("    </Package>", valve_start)]
    swapped = text.replace(motor + valve, valve + motor)
    assert swapped != text
    assert read_profile(swapped.encode()).fingerprint == read_profile(text.encode()).fingerprint
    s1 = text[text.index('        <Object name="S1"') : text.index('        <Object name="S2"')]
    s2_start = text.index('        <Object name="S2"')
    s2 = text[s2_start : text.index("      </Components>", s2_start)]
    reordered = text.replace(s1 + s2, s2 + s1)  # inside an ordered composition: a change
    assert reordered != text
    assert read_profile(reordered.encode()).fingerprint != read_profile(text.encode()).fingerprint


def test_reference_data_reads_where_its_dexpi_prefix_spells_a_profile_of_the_registry():
    """N5: the profile imports Core under C, and the registry spells another profile C."""
    text = (
        CODES.read_text(encoding="utf-8")
        .replace('prefix="Core"', 'prefix="C"')
        .replace('"Core/', '"C/')
        .replace("Codes/1.0", "Codes/1.0-review-n5")
    )
    registry = SchemaRegistry([(EXAMPLE, "C"), text.encode()])
    symbol = registry.resolve("Codes/Codes.Catalogue.S1")
    assert registry.get(symbol, "Codes/Codes.Symbol.Label") == "Pump"


def test_a_model_with_reference_data_and_extensions_writes_and_reads():
    registry = SchemaRegistry([CODES])
    tank = Tank(id="T1", tagName="T-1", nozzles=[Nozzle(id="N1")])
    registry.set(tank, "Codes/TypeCode", registry.reference_data("Codes/Codes.TypeCodes.Motor"))
    model = EngineeringModel(id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank]))
    text = DexpiXmlSerializer(schema_registry=registry).export_to_string(model)
    reread, entries = read(text, registry)
    assert entries == [] and len(extension_values(tank_of(reread))) == 1


# -- A1: a datum's verdict depends on no other datum ------------------------------------------


def cyclic_codes(version: str) -> bytes:
    """Codes referring to each other: A to B and D, B to C and A, C to A, E to itself; D's value
    does not fit its property, so D alone cannot be built."""
    reference = (
        '<ReferenceProperty name="{}" isOrdered="false" isUnique="false" lower="0" '
        'oppositeLower="0"><ClassReference type="/C.Code"/></ReferenceProperty>'
    )
    objects = {
        "A": '<Data property="Abbr"><String>a</String></Data>'
        '<References property="See" objects="/C.B /C.D"/>',
        "B": '<References property="See" objects="/C.C /C.A"/>',
        "C": '<References property="See" objects="/C.A"/>',
        "D": '<Data property="Abbr"><Integer>1</Integer></Data>',
        "E": '<References property="See" objects="/C.E"/>',
    }
    return tiny_profile(
        f'<Package name="C"><ConcreteClass name="Code">{data_property("Abbr")}'
        f"{reference.format('See')}</ConcreteClass>"
        '<ClassExtension name="TankExt" baseType="Plant/ProcessEquipment.Tank">'
        f"{reference.format('Codes')}</ClassExtension>"
        + "".join(
            f'<Object name="{n}" type="/C.Code">{body}</Object>' for n, body in objects.items()
        )
        + "</Package>",
        name=f"Cyc{version}",
    )


@pytest.mark.parametrize("first", [None, "A", "B", "C", "D", "E"])
def test_reference_data_referring_to_each_other_have_one_verdict_in_any_order(first):
    profile = cyclic_codes("1")
    expected = {"A": True, "B": True, "C": True, "D": False, "E": True}
    for target in "ABCDE":
        registry = SchemaRegistry([profile])
        prefix = next(iter(registry.prefixes))
        if first is not None:
            with contextlib.suppress(ValueError):
                registry.resolve(f"{prefix}/C.{first}")
        tank = Tank(id="T1", tagName="T-1")
        registry.set(tank, f"{prefix}/Codes", [registry.reference_data(f"{prefix}/C.{target}")])
        model = EngineeringModel(
            id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank])
        )
        text = DexpiXmlSerializer(schema_registry=registry).export_to_string(model)
        loaded, _ = read(text, registry)
        assert (loaded is not None) is expected[target], (first, target)
        assert (not validate(model, schema_registry=registry).profile) is expected[target]
        for name, builds in expected.items():
            if builds:
                registry.resolve(f"{prefix}/C.{name}")
            else:
                with pytest.raises(ValueError, match="cannot be read"):
                    registry.resolve(f"{prefix}/C.{name}")


def test_a_cycle_of_reference_data_builds_and_resolves():
    registry = SchemaRegistry([cyclic_codes("1")])
    prefix = next(iter(registry.prefixes))
    datum = registry.reference_data
    a = registry.resolve(f"{prefix}/C.A")
    assert registry.get(a, f"{prefix}/See") == (datum(f"{prefix}/C.B"), datum(f"{prefix}/C.D"))
    b = registry.resolve(registry.get(a, f"{prefix}/See")[0])
    assert registry.get(b, f"{prefix}/See") == (datum(f"{prefix}/C.C"), datum(f"{prefix}/C.A"))
    c = registry.resolve(registry.get(b, f"{prefix}/See")[0])
    assert registry.get(c, f"{prefix}/See") == (datum(f"{prefix}/C.A"),)
