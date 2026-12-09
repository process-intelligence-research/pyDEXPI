"""Reading a profile: a DEXPI model file in the metamodel's XML form (ADR 0004, decision 5)."""

import pytest

from pydexpi.profiles import ProfileDefinitionError, QualifiedName, read_profile
from pydexpi.profiles.metamodel import (
    BUILTIN_URI,
    BoundType,
    TypeReference,
    TypeUnion,
)
from tests.test_profiles.helpers import EXAMPLE, EXAMPLE_URI, OTHER, OTHER_URI

CORE = "https://data.dexpi.org/models/2.0.1/Core.xml"
PLANT = "https://data.dexpi.org/models/2.0.1/Plant.xml"


def profile(body: str, imports: str = "") -> bytes:
    """A small model file around *body*."""
    return (
        '<Model name="P" uri="https://example.org/P/1">'
        f'<Import prefix="Plant" source="{PLANT}"/>{imports}{body}</Model>'
    ).encode()


class TestTheExampleProfile:
    """Everything Example.xml declares is read, with its names resolved to qualified names."""

    model = read_profile(EXAMPLE.read_bytes())

    def test_the_model(self):
        assert (self.model.name, self.model.uri) == ("Example", EXAMPLE_URI)
        assert dict(self.model.imports)["Plant"] == PLANT
        assert self.model.source == EXAMPLE.read_bytes()

    def test_classes_with_their_supertypes(self):
        classes = {c.identity.path: c for c in self.model.classes}
        assert set(classes) == {"Profile.InspectionRecord", "Profile.FlowMeter"}
        meter = classes["Profile.FlowMeter"]
        assert meter.super_types == (QualifiedName(PLANT, "Instrumentation.FlowDetector"),)
        assert not meter.abstract
        record = classes["Profile.InspectionRecord"]
        date = record.properties[0]
        assert (date.name, date.lower, date.upper) == ("InspectionDate", 1, 1)
        assert date.type == TypeReference(QualifiedName(BUILTIN_URI, "DateTime"))

    def test_class_extensions_with_their_properties(self):
        extensions = {e.identity.path: e for e in self.model.extensions}
        nozzle = extensions["Profile.NozzleExtension"]
        assert nozzle.base_type == QualifiedName(PLANT, "ProcessEquipment.Nozzle")
        names = [p.name for p in nozzle.properties]
        assert names == ["NominalDiameter", "Facing", "ConnectedInstrument"]
        diameter = nozzle.properties[0]
        assert diameter.identity == QualifiedName(
            EXAMPLE_URI, "Profile.NozzleExtension.NominalDiameter"
        )
        assert isinstance(diameter.type, TypeUnion)
        bound = diameter.type.members[1]
        assert isinstance(bound, BoundType)
        assert bound.base == QualifiedName(CORE, "PhysicalQuantities.PhysicalQuantity")
        assert bound.bindings[0][1] == TypeReference(
            QualifiedName(CORE, "PhysicalQuantities.LengthUnit")
        )
        assert nozzle.properties[2].category == "reference"

    def test_a_local_reference_is_in_the_profile_itself(self):
        facing = next(e for e in self.model.extensions if e.identity.name == "NozzleExtension")
        assert facing.properties[1].type == TypeReference(
            QualifiedName(EXAMPLE_URI, "Profile.FlangeFacing")
        )

    def test_multiplicity_and_order(self):
        equipment = next(e for e in self.model.extensions if "ProcessEquipment" in e.identity.path)
        remarks = next(p for p in equipment.properties if p.name == "Remarks")
        assert (remarks.lower, remarks.upper, remarks.is_ordered, remarks.is_unique) == (
            0,
            None,
            True,
            True,
        )
        records = next(p for p in equipment.properties if p.name == "InspectionRecords")
        assert records.category == "composition"
        assert records.is_unique
        assert (records.opposite_lower, records.opposite_upper) == (None, None)
        nozzle = next(e for e in self.model.extensions if "Nozzle" in e.identity.path)
        connected = next(p for p in nozzle.properties if p.name == "ConnectedInstrument")
        assert (connected.opposite_lower, connected.opposite_upper) == (0, None)

    def test_enumerations_keep_their_literals_in_order(self):
        (facing,) = self.model.enumerations
        assert facing.identity == QualifiedName(EXAMPLE_URI, "Profile.FlangeFacing")
        assert facing.literals == ("FlatFace", "RaisedFace", "RingTypeJoint")


def test_builtin_without_an_import_is_read():
    """Other.xml uses Builtin/ without importing it, as the specification's own files do."""
    model = read_profile(OTHER.read_bytes())
    assert model.uri == OTHER_URI
    (meter,) = model.classes
    assert meter.properties[0].type == TypeReference(QualifiedName(BUILTIN_URI, "Double"))


FINGERPRINTED = b"""<?xml version="1.0"?>
<Model name="F" uri="https://example.org/F/1">
  <Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>
  <Package name="P">
    <Enumeration name="E"><EnumerationLiteral name="A"/><EnumerationLiteral name="B"/></Enumeration>
    <ConcreteClass name="C" superTypes="Plant/Instrumentation.FlowDetector">
      <DataProperty name="X" lower="0" upper="1" isOrdered="false" isUnique="false">
        <UnionDataType><DataTypeReference type="Builtin/Undefined"/>
          <DataTypeReference type="Builtin/String"/></UnionDataType></DataProperty>
      <DataProperty name="Y" lower="0" isOrdered="true" isUnique="true">
        <DataTypeReference type="Builtin/Double"/></DataProperty>
    </ConcreteClass>
    <ClassExtension name="T" baseType="Plant/ProcessEquipment.Tank">
      <DataProperty name="Z" lower="0" upper="1" isOrdered="false" isUnique="false">
        <DataTypeReference type="Builtin/String"/></DataProperty>
      <ReferenceProperty name="R" lower="0" upper="1" oppositeLower="0" isOrdered="false" isUnique="false">
        <ClassReference type="Plant/Instrumentation.FlowDetector"/></ReferenceProperty>
    </ClassExtension>
  </Package>
</Model>"""


def swap(data: bytes, first: bytes, second: bytes) -> bytes:
    """*data* with two non-overlapping fragments exchanged."""
    return data.replace(first, b"\0").replace(second, first).replace(b"\0", second)


def fragment(start: bytes, end: bytes) -> bytes:
    """The part of the fixture from *start* to the end of *end*."""
    begin = FINGERPRINTED.index(start)
    return FINGERPRINTED[begin : FINGERPRINTED.index(end, begin) + len(end)]


X_PROPERTY = fragment(b'<DataProperty name="X"', b"</DataProperty>")
Y_PROPERTY = fragment(b'<DataProperty name="Y"', b"</DataProperty>")
CLASS = fragment(b"<ConcreteClass", b"</ConcreteClass>")
EXTENSION = fragment(b"<ClassExtension", b"</ClassExtension>")


@pytest.mark.parametrize(
    "variant",
    [
        pytest.param(
            FINGERPRINTED.replace(b'prefix="Plant"', b'prefix="Q"').replace(b'"Plant/', b'"Q/'),
            id="prefix",
        ),
        pytest.param(b" ".join(FINGERPRINTED.split()).replace(b"> <", b"><"), id="whitespace"),
        pytest.param(FINGERPRINTED.replace(b"<Package", b"<!-- a note --><Package"), id="comment"),
        pytest.param(
            FINGERPRINTED.replace(
                b'lower="0" upper="1" isOrdered="false" isUnique="false"',
                b'isUnique="false" isOrdered="false" upper="1" lower="0"',
            ),
            id="attribute order",
        ),
        pytest.param(swap(FINGERPRINTED, CLASS, EXTENSION), id="declaration order"),
        pytest.param(swap(FINGERPRINTED, X_PROPERTY, Y_PROPERTY), id="property order"),
        pytest.param(
            FINGERPRINTED.replace(
                b'<EnumerationLiteral name="A"/><EnumerationLiteral name="B"/>',
                b'<EnumerationLiteral name="B"/><EnumerationLiteral name="A"/>',
            ),
            id="literal order",
        ),
        pytest.param(
            FINGERPRINTED.replace(
                b'<DataTypeReference type="Builtin/Undefined"/>\n          <DataTypeReference type="Builtin/String"/>',
                b'<DataTypeReference type="Builtin/String"/><DataTypeReference type="Builtin/Undefined"/>',
            ),
            id="union order",
        ),
        pytest.param(FINGERPRINTED.replace(b'name="F"', b'name="Renamed"'), id="model name"),
        pytest.param(
            FINGERPRINTED.replace(
                b'<DataTypeReference type="Builtin/String"/></UnionDataType>',
                b'<UnionDataType><DataTypeReference type="Builtin/String"/></UnionDataType>'
                b"</UnionDataType>",
            ),
            id="nested union",
        ),
        pytest.param(
            FINGERPRINTED.replace(
                b'<DataTypeReference type="Builtin/String"/></UnionDataType>',
                b'<DataTypeReference type="Builtin/String"/>'
                b'<DataTypeReference type="Builtin/Undefined"/></UnionDataType>',
            ),
            id="repeated union member",
        ),
        pytest.param(
            FINGERPRINTED.replace(
                b'<DataTypeReference type="Builtin/String"/></DataProperty>\n      <Reference',
                b'<UnionDataType><DataTypeReference type="Builtin/String"/></UnionDataType>'
                b"</DataProperty>\n      <Reference",
            ),
            id="union of one member",
        ),
        pytest.param(
            FINGERPRINTED.replace(
                b'name="Z" lower="0" upper="1" isOrdered="false" isUnique="false"',
                b'name="Z" lower="0" upper="1" isOrdered="true" isUnique="true"',
            ),
            id="order and uniqueness of one value",
        ),
        pytest.param(
            FINGERPRINTED.replace(
                b'<Model name="F"',
                b'<Model xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
                b'xsi:noNamespaceSchemaLocation="DEXPI_XML_Schema.xsd" name="F"',
            ),
            id="schema location",
        ),
    ],
)
def test_the_fingerprint_ignores_how_a_profile_is_written(variant):
    assert variant != FINGERPRINTED
    assert read_profile(variant).fingerprint == read_profile(FINGERPRINTED).fingerprint


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b'name="Z"', b'name="Zz"'),
        (b'name="Y" lower="0"', b'name="Y" lower="1"'),
        (b"Builtin/Double", b"Builtin/Integer"),
        (b"Instrumentation.FlowDetector", b"Instrumentation.MeasuringSystem"),
        (
            b'<EnumerationLiteral name="B"/>',
            b'<EnumerationLiteral name="B"/><EnumerationLiteral name="C"/>',
        ),
        (b'<ConcreteClass name="C"', b'<AbstractClass name="C"'),
        (b'isOrdered="true" isUnique="true"', b'isOrdered="false" isUnique="true"'),
        (b'oppositeLower="0"', b'oppositeLower="1"'),
        (b'oppositeLower="0"', b'oppositeLower="0" oppositeUpper="1"'),
    ],
)
def test_the_fingerprint_changes_with_a_definition(old, new):
    changed = FINGERPRINTED.replace(old, new)
    if b"AbstractClass" in new:
        changed = changed.replace(b"</ConcreteClass>", b"</AbstractClass>")
    assert read_profile(changed).fingerprint != read_profile(FINGERPRINTED).fingerprint


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (
            '<AggregatedDataType name="Range"/>',
            "<AggregatedDataType> (a profile data type) in the model is not read",
        ),
        # Reference data (X8): read, and checked as far as it can be without building it.
        ('<Object type="Plant/Tank" colour="red"/>', "<Object> has no attribute colour"),
        ('<Object name="T" type="Plant/X"><Gadget/></Object>', "<Gadget> is no property of"),
        ('<Object name="1T" type="Plant/X"/>', "'1T' is no DEXPI name"),
        (
            '<Object name="T" type="Plant/X"/><Object name="T" type="Plant/X"/>',
            "the object T is declared twice (first on line 1)",
        ),
        (
            '<Object name="T" type="Plant/X"><References property="P"/></Object>',
            "<References> names no object",
        ),
        ('<Gadget name="X"/>', "<Gadget> in the model is not part of a DEXPI model file"),
        (
            (
                '<ConcreteClass name="A" superTypes="Plant/Equipment.Tank">'
                '<ClassParameter name="T"><ClassReference type="Plant/Equipment.Tank"/>'
                "</ClassParameter></ConcreteClass>"
            ),
            "<ClassParameter> (a parameterized profile class) in A",
        ),
        ('<ClassExtension name="E"/>', "the class extension E names no baseType"),
        (
            '<ConcreteClass name="A" superTypes="Nowhere/X"/>',
            "the prefix of 'Nowhere/X' is not imported (imported: Plant)",
        ),
        (
            '<ConcreteClass name="A" superTypes="Plant/X"/><ConcreteClass name="A"/>',
            "A is declared twice (first on line 1)",
        ),
        (
            (
                '<ConcreteClass name="A" superTypes="Plant/X">'
                '<DataProperty name="D" lower="0" upper="1" isOrdered="maybe" isUnique="false">'
                '<DataTypeReference type="Builtin/String"/></DataProperty></ConcreteClass>'
            ),
            "isOrdered='maybe' is no xsd:boolean",
        ),
        (
            (
                '<ConcreteClass name="A" superTypes="Plant/X">'
                '<DataProperty name="D" upper="1" isOrdered="false" isUnique="false">'
                '<DataTypeReference type="Builtin/String"/></DataProperty></ConcreteClass>'
            ),
            "<DataProperty> has no lower",
        ),
        (
            '<Enumeration name="E" superTypes="Plant/X"/>',
            "the enumeration E has superTypes",
        ),
        (
            (
                '<ConcreteClass name="A" superTypes="Plant/X">'
                '<DataProperty name="D" lower="0" uper="1" isOrdered="false" isUnique="false">'
                '<DataTypeReference type="Builtin/String"/></DataProperty></ConcreteClass>'
            ),
            "<DataProperty> has no attribute uper (it has isOrdered, isUnique, lower, name, upper)",
        ),
        (
            '<ConcreteClass name="A" superTypes="Plant/X" abstract="true"/>',
            "<ConcreteClass> has no attribute abstract",
        ),
        (
            (
                '<ConcreteClass name="A" superTypes="Plant/X">'
                '<CompositionProperty name="C" lower="0" isOrdered="false" isUnique="true">'
                '<ClassReference type="Plant/X"/></CompositionProperty></ConcreteClass>'
            ),
            "<CompositionProperty> has no attribute isUnique",
        ),
        (
            (
                '<ConcreteClass name="A" superTypes="Plant/X">'
                '<ReferenceProperty name="R" lower="0" isOrdered="false" isUnique="false">'
                '<ClassReference type="Plant/X"/></ReferenceProperty></ConcreteClass>'
            ),
            "<ReferenceProperty> has no oppositeLower",
        ),
        (
            (
                '<ConcreteClass name="A" superTypes="Plant/X">'
                '<DataProperty name="D" lower="0" isOrdered="false">'
                '<DataTypeReference type="Builtin/String"/></DataProperty></ConcreteClass>'
            ),
            "<DataProperty> has no isUnique",
        ),
        (
            (
                '<ConcreteClass name="A" superTypes="Plant/X"><DataProperty name="D" lower="0" '
                'isOrdered="false" isUnique="false"><DataTypeReference type="Builtin/String" '
                'typ="x"/></DataProperty></ConcreteClass>'
            ),
            "<DataTypeReference> has no attribute typ (it has type)",
        ),
    ],
)
def test_what_is_not_read_is_an_error_with_its_line(body, message):
    with pytest.raises(ProfileDefinitionError, match="line 1: ") as raised:
        read_profile(profile(body))
    assert message in str(raised.value)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"<Model", "not well-formed XML"),
        (b"<Profile/>", "has the root <Model>, not <Profile>"),
        (b'<Model name="P"/>', "<Model> needs a name and a uri"),
        (b'<Model name="P" uri="u"><Import prefix="A"/></Model>', "needs a prefix and a source"),
        (b'<Model name="P" uri="u" version="1"/>', "<Model> has no attribute version"),
        (
            b'<Model name="P" uri="u"><Import prefix="A" source="s" href="h"/></Model>',
            "<Import> has no attribute href",
        ),
    ],
)
def test_a_file_that_is_no_model_file_is_refused(data, message):
    with pytest.raises(ProfileDefinitionError, match=message):
        read_profile(data)


def test_data_annotations_are_read_past():
    """``Data`` elements describe the model; they hold nothing an instance has."""
    model = read_profile(
        profile(
            '<Package name="P"><Data property="MetaData/description"><String>x</String></Data>'
            '<Enumeration name="E"><EnumerationLiteral name="A"><Data property="MetaData/x">'
            "<String>y</String></Data></EnumerationLiteral></Enumeration></Package>"
        )
    )
    assert model.enumerations[0].literals == ("A",)
