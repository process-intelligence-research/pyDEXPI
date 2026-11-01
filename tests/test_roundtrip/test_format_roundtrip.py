"""End-to-end format-fidelity tests: ``load(export(load(x))) == load(x)``.

The per-module serializer tests each check their own component. These tests
check the invariant that *composes* them, which is pyDEXPI's central promise:
a document that goes out and comes back must be the same document.

Two things are asserted for every path (see ``helpers`` for the machinery):

1. The second export is byte-identical to the first.
2. The reloaded model is semantically equal to the model it came from, as
   judged by :mod:`pydexpi.diff`.

Known-broken paths carry ``xfail`` markers naming the issue that owns them, so
the marker disappearing is the signal that the issue is fixed.
"""

from __future__ import annotations

import datetime
from collections import Counter
from collections.abc import Callable

import pytest

from pydexpi.diff.semantic_equality import TAG_ATTRIBUTES
from pydexpi.loaders.json_serializer import JsonSerializationElement, JsonSerializer
from pydexpi.loaders.proteus_serializer import ProteusSerializer
from pydexpi.loaders.public import load_json_file, load_xml_file
from pydexpi.loaders.tree_ref_base import FormatConverter
from pydexpi.loaders.xml_serializer import DexpiXmlDeserializationElement, DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EngineeringModel,
    MetaData,
    PlantModel,
    Role,
)
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from tests.conftest import with_exported_xml_ids
from tests.test_roundtrip.conftest import REFERENCE_PID_JSON, REFERENCE_PID_XML
from tests.test_roundtrip.helpers import (
    DEXPI_XML,
    FORMAT_PAIRS,
    JSON,
    WRITABLE_FORMATS,
    Format,
    assert_semantically_equal,
    assert_stable_cross_format,
    assert_stable_roundtrip,
)

FORMAT_IDS = [fmt.name for fmt in WRITABLE_FORMATS]
PAIR_IDS = [f"{source.name}-via-{via.name}" for source, via in FORMAT_PAIRS]


# ---------------------------------------------------------------------------
# Golden-file round-trips over data/reference_pid.xml
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", WRITABLE_FORMATS, ids=FORMAT_IDS)
def test_reference_pid_roundtrip_is_stable(loaded_example_dexpi: EngineeringModel, fmt: Format):
    """The reference P&ID survives a round-trip through each writable format."""
    assert_stable_roundtrip(loaded_example_dexpi, fmt)


@pytest.mark.parametrize(("source", "via"), FORMAT_PAIRS, ids=PAIR_IDS)
def test_reference_pid_cross_format_roundtrip_is_stable(
    loaded_example_dexpi: EngineeringModel, source: Format, via: Format
):
    """A detour through the other format does not perturb the reference P&ID.

    This is the full format matrix in both directions: XML through JSON and
    back, and JSON through XML and back.
    """
    assert_stable_cross_format(loaded_example_dexpi, source, via)


def test_reference_pid_loads_equivalently_from_xml_and_from_json(
    loaded_example_dexpi: EngineeringModel,
):
    """Loading from XML and loading from its JSON export yield the same model.

    The JSON side is *derived* here rather than read from disk, so this tests
    the serializer pair and nothing else. The companion test below makes the
    statement about the two committed files, which is a different claim and
    needs a different notion of equality -- see its docstring.
    """
    json_text = JsonSerializer().export_to_string(loaded_example_dexpi)
    from_json = JsonSerializer().load_from_string(json_text)
    assert_semantically_equal(loaded_example_dexpi, from_json, "xml vs json")


def _type_census(model: EngineeringModel) -> Counter[str]:
    """Return a count of objects in *model* by class name."""
    return Counter(type(obj).__name__ for obj in get_all_instances_in_model(model))


def test_committed_reference_files_describe_the_same_document():
    """``reference_pid.xml`` and ``reference_pid.json`` are the same P&ID.

    Both are committed, both are documented as *the* reference model, and
    nothing kept them in step: the JSON had drifted to an older snapshot
    missing 47 graphical objects (8 ``Shape``, 22 ``ShapeUsage``, 12
    ``PolyLine``, 4 ``EllipseArc``, 1 ``Ellipse``) while the conceptual model
    still matched, so every check that only looked at equipment and piping saw
    two identical files. This test is what makes that drift visible.

    Equality is asserted on the object-type census rather than with
    ``assert_semantically_equal``: that helper uses ``id_diff``, and a load mints
    a fresh uuid4 for every unidentified object on every load, so two loads of
    the *same* file already disagree by id. The census is insensitive to that
    while still catching the failure mode this test exists for -- a fixture
    silently losing or gaining objects.
    """
    from_xml = load_xml_file(REFERENCE_PID_XML)
    from_json = load_json_file(REFERENCE_PID_JSON)

    assert _type_census(from_json) == _type_census(from_xml), (
        "the committed reference files have drifted apart; regenerate "
        f"{REFERENCE_PID_JSON.name} from {REFERENCE_PID_XML.name}"
    )


def _tag_census(model: EngineeringModel) -> Counter[tuple[str, str, str]]:
    """Return a count of ``(class name, tag attribute, tag value)`` triples.

    Reuses :data:`pydexpi.diff.semantic_equality.TAG_ATTRIBUTES` rather than
    naming tag attributes again here -- AGENTS.md warns against adding another
    tag extractor, and the diff engine's set is the one already in use.
    """
    census: Counter[tuple[str, str, str]] = Counter()
    for obj in get_all_instances_in_model(model):
        for attribute in TAG_ATTRIBUTES:
            value = getattr(obj, attribute, None)
            if value is not None:
                census[(type(obj).__name__, attribute, str(value))] += 1
    return census


def test_committed_reference_files_agree_on_tagged_objects():
    """The two committed reference files carry the same tagged objects.

    Stronger than the type census where tags exist: it catches a file with the
    right *number* of each type but the wrong ones, which a census cannot see.

    Deliberately not ``PyDexpiDiffEngine(TagEquality())``. That matcher's own
    docstring notes it "fails to distinguish objects without tags", and the
    reference model is full of them -- pipes and piping nodes -- so it reports
    every untagged object as added on one side and matches none of them,
    measuring the matcher rather than the fixtures. Untagged objects are
    covered by the type census above instead.
    """
    from_xml = load_xml_file(REFERENCE_PID_XML)
    from_json = load_json_file(REFERENCE_PID_JSON)

    xml_tags = _tag_census(from_xml)
    json_tags = _tag_census(from_json)

    assert json_tags == xml_tags, (
        f"only in the XML: {sorted((xml_tags - json_tags).elements())}; "
        f"only in the JSON: {sorted((json_tags - xml_tags).elements())}"
    )


# ---------------------------------------------------------------------------
# Round-trips over models built in memory
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", WRITABLE_FORMATS, ids=FORMAT_IDS)
def test_constructed_model_roundtrip_is_stable(
    simple_dexpi_model_factory: Callable[[], EngineeringModel], fmt: Format
):
    """A model built through the toolkits round-trips as faithfully as a loaded one.

    Covers the direction the golden-file tests cannot: objects whose ids were
    minted by pyDEXPI rather than read from a document.
    """
    assert_stable_roundtrip(simple_dexpi_model_factory(), fmt)


@pytest.mark.parametrize(("source", "via"), FORMAT_PAIRS, ids=PAIR_IDS)
def test_constructed_model_cross_format_roundtrip_is_stable(
    simple_dexpi_model_factory: Callable[[], EngineeringModel], source: Format, via: Format
):
    """A constructed model survives the cross-format detour in both directions."""
    assert_stable_cross_format(simple_dexpi_model_factory(), source, via)


# ---------------------------------------------------------------------------
# Proteus XML -- load-only
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", WRITABLE_FORMATS, ids=FORMAT_IDS)
def test_proteus_import_reexports_stably(loaded_proteus_example: EngineeringModel, fmt: Format):
    """A model imported from Proteus XML round-trips through the writable formats.

    Proteus is a one-way street -- ``ProteusSerializer`` cannot write -- so the
    fidelity question for it is whether an imported model is a well-formed
    pyDEXPI model that the writable formats can carry without loss.

    DEXPI XML carries everything but the id *spelling*: a Proteus id such as ``Tank-1`` is
    not legal there and is mapped as the document is written, so the expectation is
    the source model with the same mapping applied.
    """
    expected = with_exported_xml_ids(loaded_proteus_example) if fmt.name == "xml" else None
    assert_stable_roundtrip(loaded_proteus_example, fmt, expected=expected)


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(
            lambda model, tmp_path: ProteusSerializer().save(model, tmp_path, "out"),
            id="save",
        ),
        pytest.param(
            lambda model, tmp_path: ProteusSerializer().export_to_bytes(model),
            id="export_to_bytes",
        ),
    ],
)
def test_proteus_export_is_not_supported(loaded_proteus_example: EngineeringModel, tmp_path, call):
    """Proteus export raises ``NotImplementedError``, so it has no round-trip.

    Pinned down explicitly rather than left implicit: the reason Proteus is
    absent from ``WRITABLE_FORMATS`` is a deliberate product decision
    (discontinued in v1.2.0), not an oversight in the test matrix. If export is
    ever restored, this test fails and the matrix gains a third format.
    """
    with pytest.raises(NotImplementedError):
        call(loaded_proteus_example, tmp_path)


# ---------------------------------------------------------------------------
# Role
# ---------------------------------------------------------------------------
#
# DEXPI's Role.Uri used to be generated as a field ``uri``, which removed the ``uri`` ClassVar
# classes are resolved by: the JSON export wrote the instance's value where the class key goes,
# and nothing reloaded. The generator now names it ``uri_`` and records ``"dexpi_name": "Uri"``
# (in pyDEXPI-builder), which the XML serializer writes and reads.

ROLE_URI = "https://example.org/roles/feed"


def _model_with_role(uri: str | None = ROLE_URI) -> EngineeringModel:
    """Return a minimal engineering model whose conceptual model holds a ``Role``."""
    plant_model = PlantModel(metaData=MetaData(), roles=[Role(name="Feed", uri_=uri)])
    return EngineeringModel(
        conceptualModel=plant_model,
        exportDateTime=datetime.datetime(1990, 10, 3),
        originatingSystemName="The System Name",
        originatingSystemVendorName="The System Vendor",
        originatingSystemVersion="The System Version",
    )


def test_role_keeps_its_class_uri():
    """The ClassVar is there, on the class and on an instance, whatever the attribute holds."""
    assert Role.uri == "https://pyDEXPI.org/schemas/pydexpi_2_0/Role"
    assert Role(name="Feed", uri_=ROLE_URI).uri == Role.uri
    assert "uri" not in Role.model_fields


@pytest.mark.parametrize("uri", [ROLE_URI, None], ids=["with-uri", "without-uri"])
@pytest.mark.parametrize("fmt", [DEXPI_XML, JSON], ids=["xml", "json"])
def test_a_role_and_its_uri_survive_the_roundtrip(fmt: Format, uri: str | None):
    """A composed ``Role`` reloads as a ``Role``, with its DEXPI ``Uri`` value."""
    reloaded = fmt.load(fmt.export(_model_with_role(uri)))

    (role,) = reloaded.conceptualModel.roles
    assert (type(role).__name__, role.name, role.uri_) == ("Role", "Feed", uri)


@pytest.mark.parametrize("fmt", [DEXPI_XML, JSON], ids=["xml", "json"])
def test_model_with_role_roundtrip_is_stable(fmt: Format):
    """The full round-trip invariant holds for a model containing a ``Role``."""
    assert_stable_roundtrip(_model_with_role(), fmt)


def test_the_xml_writes_the_dexpi_attribute_name():
    """DEXPI names the attribute ``Uri``; the field's ``uri_`` spelling stays pyDEXPI's."""
    xml = DEXPI_XML.export(_model_with_role())

    assert '<Data property="Uri">' in xml
    assert "Uri_" not in xml


def test_the_xml_reads_the_dexpi_attribute_name():
    """A document written by another tool says ``Uri``, and it lands in ``uri_``."""
    xml = DEXPI_XML.export(_model_with_role()).replace(ROLE_URI, "https://example.org/other")

    (role,) = DEXPI_XML.load(xml).conceptualModel.roles
    assert role.uri_ == "https://example.org/other"


def test_a_document_with_a_role_is_schema_valid(dexpi_xsd, tmp_path):
    """A document with a ``Role`` validates.

    The schema does not constrain property names, so this does not guard ``Uri`` itself;
    ``test_the_xml_writes_the_dexpi_attribute_name`` does.
    """
    path = tmp_path / "role.xml"
    path.write_text(DEXPI_XML.export(_model_with_role()), encoding="utf-8")

    DexpiXmlSerializer.validate_xml_schema(path, dexpi_xsd)


def test_the_direct_converter_handles_a_role():
    """``FormatConverter`` read ``Role.uri`` off the class and raised ``AttributeError``."""
    xml = DEXPI_XML.export(_model_with_role())

    converted = (
        FormatConverter(JsonSerializationElement)
        .convert_deser_to_ser(DexpiXmlDeserializationElement.load_from_string(xml))
        .export_to_string()
    )

    (role,) = JSON.load(converted).conceptualModel.roles
    assert (type(role).__name__, role.uri_) == ("Role", ROLE_URI)


# ---------------------------------------------------------------------------
# String data attribute fidelity
# ---------------------------------------------------------------------------


def _model_with_tag_name(tag_name: str) -> EngineeringModel:
    """Return a minimal model whose single tagged plant item carries *tag_name*."""
    from pydexpi.pydexpi_classes.plant import processEquipment

    plant_model = PlantModel(
        taggedPlantItems=[processEquipment.Tank(tagName=tag_name)], metaData=MetaData()
    )
    return EngineeringModel(
        conceptualModel=plant_model,
        exportDateTime=datetime.datetime(1990, 10, 3),
        originatingSystemName="The System Name",
        originatingSystemVendorName="The System Vendor",
        originatingSystemVersion="The System Version",
    )


def _roundtrip_tag_name(tag_name: str, fmt: Format) -> str:
    """Round-trip a model carrying *tag_name* and return the reloaded value."""
    reloaded = fmt.load(fmt.export(_model_with_tag_name(tag_name)))
    return reloaded.conceptualModel.taggedPlantItems[0].tagName


TRICKY_STRINGS = [
    pytest.param("A & B", id="ampersand"),
    pytest.param("<tag>", id="angle-brackets"),
    pytest.param('He said "hi"', id="double-quote"),
    pytest.param("it's", id="apostrophe"),
    pytest.param("line1\nline2", id="newline"),
    pytest.param("a\rb", id="cr"),
    pytest.param("a\r\nb", id="crlf"),
    pytest.param("a\tb", id="tab"),
    pytest.param("  padded  ", id="surrounding-whitespace"),
    pytest.param("", id="empty"),
    pytest.param("Öl-Pumpe ✓", id="non-ascii"),
    pytest.param("pump \U0001f600", id="astral-plane"),
    pytest.param("a b", id="non-breaking-space"),
    pytest.param("x" * 5000, id="long"),
]

#: The C0 control characters XML 1.0 cannot represent in any form. Unlike the
#: carriage returns above, these can never move into ``TRICKY_STRINGS``: there is no
#: escaped spelling for them, so no serializer change could make them round-trip.
ILLEGAL_XML_CONTROL_STRINGS = [
    pytest.param("a\x00b", id="nul"),
    pytest.param("a\x0bb", id="vertical-tab"),
    pytest.param("a\x0cb", id="form-feed"),
    pytest.param("a\x1fb", id="unit-separator"),
]


@pytest.mark.parametrize("fmt", WRITABLE_FORMATS, ids=FORMAT_IDS)
@pytest.mark.parametrize("tag_name", TRICKY_STRINGS)
def test_string_data_attribute_survives_roundtrip(tag_name: str, fmt: Format):
    """Characters that need escaping in the target format survive a round-trip.

    The characters that cannot survive -- because XML has no way to write them at
    all -- are pinned separately below rather than being quietly left out, so the
    boundary between "carried" and "refused" is explicit.
    """
    assert _roundtrip_tag_name(tag_name, fmt) == tag_name


@pytest.mark.parametrize("tag_name", ILLEGAL_XML_CONTROL_STRINGS)
def test_xml_export_rejects_illegal_control_characters(tag_name: str):
    """XML export refuses a C0 control rather than writing an unreadable document.

    Silently emitting a document that cannot be parsed back is the outcome this
    guards against: export succeeded, and the ``ParseError`` surfaced later, pointing at
    a file rather than at the value that ruined it. The error must also name the
    attribute, which is the whole point of raising at export time instead of leaving
    the user to find it.
    """
    with pytest.raises(ValueError, match="tagName"):
        DEXPI_XML.export(_model_with_tag_name(tag_name))


@pytest.mark.parametrize("tag_name", ILLEGAL_XML_CONTROL_STRINGS)
def test_json_roundtrip_preserves_control_characters(tag_name: str):
    """The JSON path carries C0 controls -- the restriction is XML's, not pyDEXPI's.

    Pinned so that the fix can never be re-implemented by stripping control
    characters somewhere the two serializers share.
    """
    assert _roundtrip_tag_name(tag_name, JSON) == tag_name
