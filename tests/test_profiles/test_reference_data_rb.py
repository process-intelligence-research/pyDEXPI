"""X8 option R-b (ADR 0004, stage 5): a reference to a profile's reference data holds a
`ProfileDatum`, a value naming the datum; the registry builds the datum's read-only object on
request. What the acceptance tests (`test_reference_data_acceptance.py`) do not pin down."""

from __future__ import annotations

import copy
import json
import pickle
from pathlib import Path

import pytest

from pydexpi.loaders import DexpiXmlSerializer, JsonSerializer
from pydexpi.profiles import ProfileDefinitionError, ProfileError, QualifiedName, SchemaRegistry
from pydexpi.profiles.guard import reachable_objects, used_profiles
from pydexpi.profiles.metamodel import read_profile
from pydexpi.profiles.reference_data import is_reference_data
from pydexpi.profiles.value_types import ProfileDatum
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, PlantModel, Tank

from .helpers import data_property, tiny_profile

CODES = Path(__file__).parent / "fixtures" / "Codes.xml"
URI = "https://example.org/dexpi/profiles/Codes/1.0"


@pytest.fixture(scope="module")
def registry() -> SchemaRegistry:
    return SchemaRegistry([CODES])


def model_with(tank: Tank) -> EngineeringModel:
    return EngineeringModel(id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank]))


# -- the datum --------------------------------------------------------------------------------


def test_a_datum_is_its_qualified_name(registry):
    motor = registry.reference_data("Codes/Codes.TypeCodes.Motor")
    bare = ProfileDatum(QualifiedName(URI, "Codes.TypeCodes.Motor"))  # no class carried
    assert motor == bare and hash(motor) == hash(bare)
    assert str(motor) == f"{URI}#Codes.TypeCodes.Motor"
    assert sorted([registry.reference_data("Codes/Valve"), motor]) == [
        motor,
        registry.reference_data("Codes/Valve"),
    ]
    assert copy.deepcopy(motor) is motor and copy.copy(motor) is motor
    again = pickle.loads(pickle.dumps(motor))
    assert again == motor and again.datum_class is motor.datum_class


def test_spellings(registry):
    motor = registry.reference_data("Codes/Codes.TypeCodes.Motor")
    assert registry.reference_data("Codes/Motor") is motor  # one datum of that name
    assert registry.reference_data(f"{URI}#Codes.TypeCodes.Motor") is motor
    assert registry.reference_data(QualifiedName(URI, "Codes.TypeCodes.Motor")) is motor
    assert registry.reference_data("Codes/Codes.Catalogue.S1") is registry.reference_data(
        "Codes/S1"
    )
    with pytest.raises(ProfileError, match="Write it with its profile's prefix"):
        registry.reference_data("Motor")
    assert [str(d) for d in registry.all_reference_data()] == [
        f"{URI}#Codes.Catalogue",
        f"{URI}#Codes.Catalogue.S1",
        f"{URI}#Codes.Catalogue.S2",
        f"{URI}#Codes.TypeCodes.Motor",
        f"{URI}#Codes.TypeCodes.Valve",
    ]


AMBIGUOUS = tiny_profile(
    '<ConcreteClass name="Symbol">' + data_property("Label") + "</ConcreteClass>"
    '<ConcreteClass name="Group"><CompositionProperty name="Symbols" isOrdered="false" lower="0">'
    '<ClassReference type="/Symbol"/></CompositionProperty></ConcreteClass>'
    '<Object name="A" type="/Group"><Components property="Symbols">'
    '<Object name="S1" type="/Symbol"/></Components></Object>'
    '<Object name="B" type="/Group"><Components property="Symbols">'
    '<Object name="S1" type="/Symbol"/></Components></Object>',
    name="Ambiguous",
)


def test_a_name_several_nested_data_share_names_none():
    """DISC names nested data by their name alone; where two share it, the full form decides."""
    registry = SchemaRegistry([AMBIGUOUS])
    with pytest.raises(
        ProfileError, match=r"more than one datum.*Ambiguous/A\.S1, Ambiguous/B\.S1"
    ):
        registry.reference_data("Ambiguous/S1")
    assert registry.reference_data("Ambiguous/A.S1") != registry.reference_data("Ambiguous/B.S1")


# -- the objects --------------------------------------------------------------------------------


def test_objects_are_built_when_first_asked_for_and_kept():
    registry = SchemaRegistry([CODES])
    assert registry._built == {}  # indexed, not built
    s1 = registry.resolve("Codes/S1")
    assert set(registry._built) == {(URI, 2)}  # the catalogue that composes it, alone
    built = registry._built[URI, 2]
    assert registry.resolve(registry.reference_data("Codes/S1")) == s1  # a copy each time
    catalogue = registry.resolve("Codes/Codes.Catalogue")
    assert registry.get(catalogue, "Codes/Symbols")[0] == s1
    assert registry.check_reference_data() == 3
    assert registry._built[URI, 2] is built  # built once, kept
    tank = Tank(id="T1")
    assert registry.resolve(tank) is tank  # what a reference holds resolves, whichever it is


def test_changing_what_resolve_returned_changes_nothing_the_registry_holds():
    """R3: what the registry hands out is a copy; assignment to it, which Pydantic allows on a
    standard field, stays with the caller."""
    registry = SchemaRegistry([AMBIGUOUS])
    tank = registry.resolve("Ambiguous/A")
    (symbol,) = registry.get(tank, "Ambiguous/Symbols")
    symbol.id = "changed"  # a plain assignment, which no registry sees
    tank.id = "changed too"
    again = registry.resolve("Ambiguous/A")
    assert again.id == "A" and registry.get(again, "Ambiguous/Symbols")[0].id == "A.S1"
    assert registry.resolve("Ambiguous/A.S1").id == "A.S1"
    held = registry._built[read_profile(AMBIGUOUS).uri, 0]
    assert all(obj.id in ("A", "A.S1") for obj in held.values())
    # The copy is reference data all the same: refused through the registry, its datum when given.
    with pytest.raises(ProfileError, match="read-only"):
        registry.set(symbol, "Ambiguous/Label", "X")
    assert is_reference_data(symbol) and not is_reference_data(copy.deepcopy(symbol))


def test_reference_data_is_read_only_through_any_registry():
    first, second = SchemaRegistry([CODES]), SchemaRegistry([(CODES, "C")])
    motor = first.resolve("Codes/Motor")
    assert is_reference_data(motor) and not is_reference_data(Tank(id="T"))
    with pytest.raises(ProfileError, match="read-only"):
        second.set(motor, "C/Abbreviation", "X")
    catalogue = first.resolve("Codes/Catalogue")
    with pytest.raises(ProfileError, match="read-only"):
        first.remove(catalogue, "Codes/Symbols", first.resolve("Codes/S1"))
    # A copy is the caller's own, and changes through the registry.
    copied = copy.deepcopy(motor)
    first.set(copied, "Codes/Abbreviation", "X")
    assert first.get(motor, "Codes/Abbreviation") == "M"


def test_a_model_holds_no_object_of_the_registry(registry):
    tank = Tank(id="T1")
    registry.set(tank, "Codes/TypeCode", registry.resolve("Codes/Motor"))  # the object given
    assert registry.get(tank, "Codes/TypeCode") == registry.reference_data("Codes/Motor")
    with pytest.raises(ProfileError, match="never composes"):
        registry.set(tank, "Codes/Usages", [registry.resolve("Codes/S1")])
    model = model_with(tank)
    assert not any(is_reference_data(obj) for obj in reachable_objects(model))
    assert used_profiles(reachable_objects(model)) == {URI}


def test_a_datum_of_another_class_or_profile_is_refused(registry):
    tank = Tank(id="T1")
    with pytest.raises(ProfileError, match=r"reference data .*Codes\.Catalogue\.S1 is of"):
        registry.set(tank, "Codes/TypeCode", registry.reference_data("Codes/S1"))
    with pytest.raises(ProfileError, match="is no reference data of a profile here"):
        registry.set(
            tank, "Codes/TypeCode", ProfileDatum(QualifiedName(URI, "Codes.TypeCodes.Pump"))
        )
    assert registry.get(tank, "Codes/TypeCode") is None


# -- reading the profile: strict, and as fast as before without objects --------------------------


def test_an_object_of_no_class_is_refused_when_the_profile_loads():
    profile = tiny_profile('<Object name="X" type="Plant/Nowhere"/>', name="NoClass")
    with pytest.raises(ProfileDefinitionError, match=r"line 1: .*Plant/Nowhere, which is no DEXPI"):
        SchemaRegistry([profile])
    abstract = tiny_profile(
        '<Object name="X" type="Plant/ProcessEquipment.ProcessEquipment"/>', name="Abstract"
    )
    with pytest.raises(ProfileDefinitionError, match="abstract"):
        SchemaRegistry([abstract])


def test_a_value_that_does_not_read_is_refused_with_its_line_when_built():
    profile = tiny_profile(
        '<ConcreteClass name="Code">' + data_property("Size", kind="Integer") + "</ConcreteClass>"
        '<Object name="X" type="/Code">\n<Data property="Size"><String>big</String></Data></Object>',
        name="BadValue",
    )
    registry = SchemaRegistry([profile])  # indexed: no value is read yet
    with pytest.raises(ProfileDefinitionError, match=r"line 2: .*Size"):
        registry.check_reference_data()
    with pytest.raises(ProfileDefinitionError, match="cannot be read"):
        registry.resolve("BadValue/X")


def test_standard_objects_and_data_types_in_reference_data():
    """A symbol of DEXPI's diagram classes, as DISC writes them: bare standard properties,
    an aggregated data value, a nested unnamed object."""
    profile = tiny_profile(
        '<ConcreteClass name="Symbol"><CompositionProperty name="Shapes" isOrdered="true" '
        'lower="0"><ClassReference type="Core/Diagram.GraphicalPrimitive"/>'
        "</CompositionProperty></ConcreteClass>"
        '<Object name="ND1" type="/Symbol"><Components property="Shapes">'
        '<Object type="Core/Diagram.Ellipse"><Data property="Center">'
        '<AggregatedDataValue type="Core/Diagram.Point"><Data property="X"><Double>1</Double>'
        '</Data><Data property="Y"><Double>2</Double></Data></AggregatedDataValue></Data>'
        '<Data property="FillStyle"><DataReference data="Core/Diagram.FillStyle.Solid"/></Data>'
        '<Data property="HorizontalSemiAxis"><Double>3</Double></Data>'
        '<Data property="VerticalSemiAxis"><Double>4</Double></Data>'
        '<Data property="Rotation"><Double>0</Double></Data>'
        '<Data property="Stroke"><AggregatedDataValue type="Core/Diagram.Stroke">'
        '<Data property="Color"><AggregatedDataValue type="Core/Diagram.Color">'
        '<Data property="R"><Integer>0</Integer></Data><Data property="G"><Integer>0</Integer>'
        '</Data><Data property="B"><Integer>0</Integer></Data></AggregatedDataValue></Data>'
        '<Data property="DashStyle"><DataReference data="Core/Diagram.DashStyle.Solid"/></Data>'
        '<Data property="Width"><Double>0.5</Double></Data></AggregatedDataValue></Data>'
        "</Object></Components></Object>",
        name="Symbols",
    )
    registry = SchemaRegistry([profile])
    (ellipse,) = registry.get(registry.resolve("Symbols/ND1"), "Symbols/Shapes")
    assert (ellipse.center.x, ellipse.center.y, ellipse.horizontalSemiAxis) == (1.0, 2.0, 3.0)
    assert ellipse.stroke.width == 0.5
    assert ellipse.id == "ND1.1" and is_reference_data(ellipse)


def test_the_fingerprint_of_a_profile_without_objects_is_unchanged():
    body = '<ConcreteClass name="A" superTypes="Plant/Equipment.Tank"/>'
    plain = read_profile(tiny_profile(body, name="Same"))
    assert plain.objects == () and plain.objects_digest == ""
    with_data = read_profile(tiny_profile(body + '<Object name="T" type="/A"/>', name="Same"))
    changed = read_profile(tiny_profile(body + '<Object name="U" type="/A"/>', name="Same"))
    assert len({plain.fingerprint, with_data.fingerprint, changed.fingerprint}) == 3
    example = Path(__file__).parent / "fixtures" / "Example.xml"
    assert read_profile(example.read_bytes()).fingerprint == (  # as before reference data
        "72059f4f2af126efb3b36a635a9f6e6b2925c6502d958e554d82e451c98c6b46"
    )


def _respelled(text: str) -> bytes:
    """*text*, a profile, with its DEXPI imports under other prefixes, every name reference
    respelled, and another layout and attribute order."""
    for old, new in (("Core", "C"), ("Plant", "P")):
        text = text.replace(f'prefix="{old}"', f'prefix="{new}"').replace(f'"{old}/', f'"{new}/')
    return (
        text.replace("><", ">\n  <")
        .replace('name="ND1" type="/Symbol"', 'type="/Symbol" name="ND1"')
        .encode()
    )


SPELLED = (
    '<Model name="Spelled" uri="https://example.org/Spelled/1">'
    '<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>'
    '<ConcreteClass name="Symbol">'
    '<CompositionProperty name="Shapes" isOrdered="true" lower="0">'
    '<ClassReference type="Core/Diagram.GraphicalPrimitive"/></CompositionProperty>'
    "</ConcreteClass>"
    '<Object name="ND1" type="/Symbol"><Components property="Shapes">'
    '<Object type="Core/Diagram.Ellipse"><Data property="Center">'
    '<AggregatedDataValue type="Core/Diagram.Point"><Data property="X"><Double>1</Double>'
    '</Data><Data property="Y"><Double>2</Double></Data></AggregatedDataValue></Data>'
    '<Data property="FillStyle"><DataReference data="Core/Diagram.FillStyle.Solid"/></Data>'
    '<Data property="HorizontalSemiAxis"><Double>3</Double></Data>'
    '<Data property="VerticalSemiAxis"><Double>4</Double></Data>'
    '<Data property="Rotation"><Double>0</Double></Data>'
    '<Data property="Stroke"><AggregatedDataValue type="Core/Diagram.Stroke">'
    '<Data property="Color"><AggregatedDataValue type="Core/Diagram.Color">'
    '<Data property="R"><Integer>0</Integer></Data><Data property="G"><Integer>0</Integer>'
    '</Data><Data property="B"><Integer>0</Integer></Data></AggregatedDataValue></Data>'
    '<Data property="DashStyle"><DataReference data="Core/Diagram.DashStyle.Solid"/></Data>'
    '<Data property="Width"><Double>0.5</Double></Data></AggregatedDataValue></Data>'
    "</Object></Components></Object></Model>"
)


def test_the_fingerprint_of_reference_data_is_independent_of_prefixes():
    """R1, R2: one profile written with other import prefixes is the same definition, and
    both files load into one process."""
    respelled = _respelled(SPELLED)
    assert b'type="C/Diagram.Ellipse"' in respelled and b'data="C/Diagram.' in respelled
    first, second = read_profile(SPELLED.encode()), read_profile(respelled)
    assert first.fingerprint == second.fingerprint
    one, other = SchemaRegistry([SPELLED.encode()]), SchemaRegistry([respelled])
    assert one.resolve("Spelled/ND1") == other.resolve("Spelled/ND1")


def test_a_changed_datum_under_the_same_uri_is_refused():
    SchemaRegistry([SPELLED.encode()])
    changed = SPELLED.replace("<Double>0.5</Double>", "<Double>0.7</Double>").encode()
    assert read_profile(changed).fingerprint != read_profile(SPELLED.encode()).fingerprint
    with pytest.raises(
        ProfileDefinitionError, match=r"another definition of https://example\.org/Spelled/1"
    ):
        SchemaRegistry([changed])


# -- formats --------------------------------------------------------------------------------------


def test_json_tags_a_datum_and_names_its_profile(registry):
    tank = Tank(id="T1")
    registry.set(tank, "Codes/TypeCode", registry.reference_data("Codes/Motor"))
    document = json.loads(JsonSerializer().export_to_string(model_with(tank)))
    assert document["profiles"] == [URI]
    written = document["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0]
    assert written["extensions"] == {
        f"{URI}#Codes.TankExtension.TypeCode": {"__datum__": f"{URI}#Codes.TypeCodes.Motor"}
    }


def test_a_datum_in_a_standard_reference_is_reported_never_dropped_silently(registry):
    """R-b cannot put a datum where a typed standard field is: it is reported, with why."""
    document = (
        '<Model name="m" uri="http://example.org/m">'
        '<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>'
        '<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>'
        f'<Import prefix="Codes" source="{URI}"/>'
        '<Object id="M1" type="Core/EngineeringModel"><Components property="ConceptualModel">'
        '<Object id="PM1" type="Plant/PlantModel"><Components property="TaggedPlantItems">'
        '<Object id="T1" type="Plant/ProcessEquipment.Tank">'
        '<References property="ReferencedNotes" objects="Codes/Motor"/></Object>'
        "</Components></Object></Components></Object></Model>"
    )
    serializer = DexpiXmlSerializer(schema_registry=registry, strict=False)
    serializer.load_from_bytes(document.encode())
    messages = [entry.message for entry in serializer.get_loading_errors()]
    assert any("standard reference field cannot hold" in message for message in messages)


SEVERAL = tiny_profile(
    '<Package name="P"><ConcreteClass name="Code">' + data_property("Label") + "</ConcreteClass>"
    '<ConcreteClass name="Group"><ReferenceProperty name="Members" isOrdered="false" '
    'isUnique="true" lower="0" oppositeLower="0"><ClassReference type="/P.Code"/>'
    "</ReferenceProperty></ConcreteClass>"
    '<ClassExtension name="TankExtension" baseType="Plant/ProcessEquipment.Tank">'
    '<ReferenceProperty name="Codes" isOrdered="false" isUnique="true" lower="0" '
    'oppositeLower="0"><ClassReference type="/P.Code"/></ReferenceProperty></ClassExtension>'
    '<Object name="A" type="/P.Code"><Data property="Label"><String>a</String></Data></Object>'
    '<Object name="B" type="/P.Code"/>'
    '<Object name="Both" type="/P.Group"><References property="Members" objects="/P.A /P.B"/>'
    "</Object></Package>",
    name="Several",
)


def test_reference_data_refers_to_reference_data_by_name():
    registry = SchemaRegistry([SEVERAL])
    group = registry.resolve("Several/Both")
    assert registry.get(group, "Several/Members") == (
        registry.reference_data("Several/A"),
        registry.reference_data("Several/B"),
    )
    assert (
        registry.get(registry.resolve(registry.get(group, "Several/Members")[0]), "Several/Label")
        == "a"
    )


def test_several_data_are_compared_as_a_multiset_and_written_sorted():
    from pydexpi.diff import id_diff
    from pydexpi.hashing import canonical_json_equality, model_digest
    from pydexpi.loaders.yaml_notation import dump_yaml, load_yaml

    registry = SchemaRegistry([SEVERAL])
    a, b = registry.reference_data("Several/A"), registry.reference_data("Several/B")

    def model(order):
        tank = Tank(id="T1")
        registry.set(tank, "Several/Codes", list(order))
        return model_with(tank)

    first, second = model([a, b]), model([b, a])
    assert canonical_json_equality(first, second)  # by name, in any order
    assert model_digest(first) != model_digest(second)  # the exact state, order included
    assert not id_diff(first, second).modified_objects
    with pytest.raises(ProfileError, match="each value once"):
        registry.set(Tank(id="T2"), "Several/Codes", [a, ProfileDatum(a.identity)])
    xml = DexpiXmlSerializer(schema_registry=registry, id_canonicalization=True)
    assert 'objects="Several/P.A Several/P.B"' in xml.export_to_string(second)
    text = dump_yaml(second, schema_registry=registry).model
    assert "Several/P.TankExtension.Codes: [Several/P.B, Several/P.A]" in text
    short = text.replace("[Several/P.B, Several/P.A]", "[Several/B, Several/A]")
    loaded = load_yaml(short, schema_registry=registry).model  # short spellings read
    assert dump_yaml(loaded, schema_registry=registry).model == text


def test_a_datum_of_another_profile_is_imported_by_the_document_that_uses_it():
    """Profile B's property takes a class of profile A; an instance refers to A's datum."""
    base = SEVERAL
    a_uri = read_profile(base).uri
    using = (
        '<Model name="Using" uri="https://example.org/Using/1">'
        '<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>'
        f'<Import prefix="S" source="{a_uri}"/>'
        '<ClassExtension name="VesselExtension" baseType="Plant/ProcessEquipment.Vessel">'
        '<ReferenceProperty name="Code" isOrdered="false" isUnique="false" lower="0" upper="1" '
        'oppositeLower="0"><ClassReference type="S/P.Code"/></ReferenceProperty>'
        "</ClassExtension></Model>"
    ).encode()
    registry = SchemaRegistry([base, using])
    from pydexpi.pydexpi_classes.pydexpi_classes import Vessel

    vessel = Vessel(id="V1")
    registry.set(vessel, "Using/Code", registry.reference_data("Several/A"))
    model = EngineeringModel(
        id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[vessel])
    )
    assert used_profiles(reachable_objects(model)) == {a_uri, "https://example.org/Using/1"}
    text = DexpiXmlSerializer(schema_registry=registry).export_to_string(model)
    assert f'<Import prefix="Several" source="{a_uri}"/>' in text
    assert 'objects="Several/P.A"' in text


def test_objects_are_built_once_whichever_thread_asks():
    from concurrent.futures import ThreadPoolExecutor

    from pydexpi.profiles import registry as registry_module

    calls = []
    real = registry_module.build_objects

    def counting(*arguments):
        calls.append(arguments[-1])
        return real(*arguments)

    registry = SchemaRegistry([CODES])
    registry_module.build_objects = counting
    try:
        with ThreadPoolExecutor(8) as pool:
            found = list(pool.map(lambda _: registry.resolve("Codes/S1"), range(32)))
    finally:
        registry_module.build_objects = real
    assert calls == [2] and all(obj == found[0] for obj in found)
