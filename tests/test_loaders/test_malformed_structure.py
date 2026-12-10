"""A document whose *structure* is wrong is read without raising, and says what it left out.

Decoded JSON is untyped: a document can give a string where an object's ``composition`` block
goes, a number in a list of objects, an object where a reference names its target, or no class at
all. The loader reports what it cannot read in its error registry and returns the rest, or
``None``; each of these once raised out of ``load_from_string`` instead -- an
``AttributeError``, a ``KeyError``, a ``TypeError`` -- because the JSON element is read while the
loader builds its element tree, before any of its tolerant paths. One of them did worse: the
DEXPI 2.0 conversion replaced a ``composition`` block that is no mapping, and said nothing.

Three things are held here:

- no value, anywhere in a document, makes a load raise (the sweeps);
- each part that is not read is an ERROR entry carrying it (the tables);
- the same holds for the reference pass, which is shared with DEXPI XML: a reference in a shape
  its attribute does not take raised a bare ``ValidationError`` for either format.
"""

from __future__ import annotations

import copy
import json
import warnings
from typing import Any

import pytest

from pydexpi.loaders.compat import ConversionRefusedError
from pydexpi.loaders.error_registry import ErrorLevels
from pydexpi.loaders.json_serializer import (
    JsonDeserializationElement,
    JsonSerializationElement,
    JsonSerializer,
)
from pydexpi.loaders.public import load_json_string, load_json_with_report
from pydexpi.loaders.tree_ref_base import FormatConverter
from pydexpi.loaders.tree_ref_base.loader import StructureReportingElement, reports_structure
from pydexpi.loaders.xml_serializer import (
    DexpiXmlDeserializationElement,
    DexpiXmlSerializer,
)
from pydexpi.pydexpi_classes import pydexpi_classes as dexpi
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

from .test_compat.documents import composition, process_document, state, state_type, to_json

LOUD = (ErrorLevels.ERROR, ErrorLevels.CRITICAL)

#: One value of every JSON kind, and the shapes a list or an object can be wrong in.
REPLACEMENTS: list[Any] = ["x", 5, True, None, [], [5], {}, {"a": 1}]


def uri(cls: str) -> str:
    return getattr(dexpi, cls).uri


def plant_document() -> dict[str, Any]:
    """A DEXPI 2.0.1 P&ID with one of everything the format has.

    A single composition and a list of them, a single reference (the nozzle's chamber) and a
    list (the tank's roles), a plain data value, a data type and an enumeration.
    """
    pressure = {
        "uri": uri("PhysicalQuantity"),
        "data": {"value": 6.0, "unit": {"__enum__": "PressureGaugeUnit", "name": "BAR"}},
    }
    tank = {
        "id": "T1",
        "uri": uri("Tank"),
        "composition": {
            "chambers": [
                {"id": "C1", "uri": uri("Chamber"), "data": {"upperLimitDesignPressure": pressure}}
            ],
            "nozzles": [
                {
                    "id": "N1",
                    "uri": uri("Nozzle"),
                    "reference": {"chamber": "C1"},
                    "data": {"subTagName": "N1"},
                }
            ],
        },
        "reference": {"performedRoles": ["R"]},
        "data": {"tagName": "T-1"},
    }
    plant = {
        "id": "P",
        "uri": uri("PlantModel"),
        "composition": {
            "roles": [{"id": "R", "uri": uri("Role"), "data": {"name": "Feed"}}],
            "taggedPlantItems": [tank],
        },
    }
    return {
        "dexpiVersion": "2.0.1",
        "id": "E",
        "uri": uri("EngineeringModel"),
        "composition": {"conceptualModel": plant},
        "data": {"originatingSystemName": "test"},
    }


def process_2_0_document() -> dict[str, Any]:
    """A DEXPI 2.0 process model the conversion moves a composition and a state type in."""
    return json.loads(
        to_json(
            process_document(
                compositions=[composition("c1", 60.0, 40.0)],
                state_types=[state_type("t1", composition="c1")],
                states=[state("s1", state="t1")],
            )
        )
    )


def shared_2_0_document() -> dict[str, Any]:
    """A DEXPI 2.0 process model whose state type two states share.

    A lenient load copies the state type for the second state, with its composition and the
    reference it holds to a role; a strict load refuses the document.
    """
    document = json.loads(
        to_json(
            process_document(
                compositions=[composition("c1", 60.0, 40.0)],
                state_types=[state_type("t1", composition="c1")],
                states=[state("s1", state="t1"), state("s2", state="t1")],
            )
        )
    )
    model = document["composition"]["conceptualModel"]["composition"]
    model["roles"] = [{"id": "r1", "uri": uri("Role"), "data": {"name": "Feed"}}]
    model["materialStateTypes"][0]["reference"]["performedRoles"] = ["r1"]
    return document


DOCUMENTS = {
    "2.0.1 P&ID": plant_document,
    "2.0 process model": process_2_0_document,
    "2.0 process model, shared": shared_2_0_document,
}


def positions(value: Any, path: tuple = ()):
    """The path of every value in a decoded JSON document, the document itself first."""
    yield path
    if isinstance(value, dict):
        for key, item in value.items():
            yield from positions(item, (*path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from positions(item, (*path, index))


def at(document: Any, path: tuple, replacement: Any) -> Any:
    """A copy of *document* with the value at *path* replaced."""
    if not path:
        return copy.deepcopy(replacement)
    mutated = copy.deepcopy(document)
    target = mutated
    for token in path[:-1]:
        target = target[token]
    target[path[-1]] = copy.deepcopy(replacement)
    return mutated


def load(document: Any, *, strict: bool = True):
    """Load *document* as JSON text; return the model and the registry entries."""
    serializer = JsonSerializer(strict=strict)
    # As the corpus tests: the counts describe the document, not a warning an earlier test
    # may or may not have tripped first.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = serializer.load_from_string(json.dumps(document))
    return model, serializer.get_loading_errors()


def loud(entries) -> list:
    return [entry for entry in entries if entry.level in LOUD]


def by_id(model, object_id: str):
    return next(o for o in get_all_instances_in_model(model) if getattr(o, "id", None) == object_id)


# ---------------------------------------------------------------------------
# Nothing raises
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strict", [True, False], ids=["strict", "lenient"])
@pytest.mark.parametrize("name", DOCUMENTS)
def test_no_value_anywhere_makes_a_load_raise(name, strict):
    """Every value of the document, replaced by each kind of JSON value in turn.

    2,784 documents over the three base documents and the two settings, each wrong in one
    place. Before, 844 of them raised: 465 an ``AttributeError``, 276 a ``TypeError``, 86
    a ``KeyError``, 15 a ``ValueError`` (four of those pydantic's ``ValidationError``, from the
    reference pass) and 2 an ``IndexError``, from the copy the conversion makes of a shared
    object.
    """
    document = DOCUMENTS[name]()
    raised = []
    for path in positions(document):
        for replacement in REPLACEMENTS:
            try:
                load(at(document, path, replacement), strict=strict)
            except Exception as error:  # noqa: BLE001 - the point is that none is raised
                raised.append((path, replacement, f"{type(error).__name__}: {error}"[:120]))

    assert raised == []


def test_the_base_documents_load_clean():
    """What the sweep starts from: nothing in either document is reported above INFO."""
    plant, entries = load(plant_document())
    assert [entry.message for entry in entries] == []
    assert by_id(plant, "N1").chamber is by_id(plant, "C1")

    process, entries = load(process_2_0_document())
    assert {entry.level for entry in entries} <= {ErrorLevels.INFO}
    assert process.conceptualModel.materialStates[0].state.composition.id == "c1"

    shared, entries = load(shared_2_0_document(), strict=False)
    assert loud(entries) == []
    first, second = shared.conceptualModel.materialStates
    assert (first.state.id, second.state.id) == ("t1", "t1__s2")
    assert [role.id for role in second.state.performedRoles] == ["r1"]


# ---------------------------------------------------------------------------
# What is left out is reported, with its content
# ---------------------------------------------------------------------------

TANK = ("composition", "conceptualModel", "composition", "taggedPlantItems", 0)
TANK_POINTER = "/composition/conceptualModel/composition/taggedPlantItems/0"

#: (path replaced, replacement, the entry's message, its pointer, the objects still loaded).
UNREAD = [
    pytest.param(
        (*TANK, "composition"),
        "garbage",
        'Object T1 has a "composition" block that is a string, where a JSON object is expected.',
        f"{TANK_POINTER}/composition",
        {"E", "P", "R", "T1"},
        id="composition-block",
    ),
    pytest.param(
        (*TANK, "reference"),
        ["R"],
        'Object T1 has a "reference" block that is a list, where a JSON object is expected.',
        f"{TANK_POINTER}/reference",
        {"E", "P", "R", "T1", "C1", "N1"},
        id="reference-block",
    ),
    pytest.param(
        (*TANK, "data"),
        5,
        'Object T1 has a "data" block that is a number, where a JSON object is expected.',
        f"{TANK_POINTER}/data",
        {"E", "P", "R", "T1", "C1", "N1"},
        id="data-block",
    ),
    pytest.param(
        (*TANK, "composition", "chambers", 0),
        "garbage",
        'Object T1 has a string as entry 0 of its composition "chambers", where an object is '
        "expected.",
        f"{TANK_POINTER}/composition/chambers/0",
        {"E", "P", "R", "T1", "N1"},
        id="entry-of-a-composition",
    ),
    pytest.param(
        ("composition", "conceptualModel"),
        True,
        'Object E has a boolean as its composition "conceptualModel", where an object is expected.',
        "/composition/conceptualModel",
        {"E"},
        id="single-composition",
    ),
    pytest.param(
        (*TANK, "reference", "performedRoles", 0),
        {"id": "R"},
        'Object T1 has an object as entry 0 of its reference "performedRoles", where the id of '
        "an object, a string, is expected.",
        f"{TANK_POINTER}/reference/performedRoles/0",
        {"E", "P", "R", "T1", "C1", "N1"},
        id="entry-of-a-reference",
    ),
    pytest.param(
        (*TANK, "composition", "nozzles", 0, "reference", "chamber"),
        7,
        'Object N1 has a number as its reference "chamber", where the id of an object, a '
        "string, is expected.",
        f"{TANK_POINTER}/composition/nozzles/0/reference/chamber",
        {"E", "P", "R", "T1", "C1", "N1"},
        id="single-reference",
    ),
    pytest.param(
        (*TANK, "composition", "chambers", 0, "data", "upperLimitDesignPressure", "data"),
        "6 bar",
        'A PhysicalQuantity value of object C1 has a "data" block that is a string, where a '
        "JSON object is expected.",
        f"{TANK_POINTER}/composition/chambers/0/data/upperLimitDesignPressure/data",
        {"E", "P", "R", "T1", "N1"},
        id="data-block-of-a-data-type",
    ),
]


@pytest.mark.parametrize("strict", [True, False], ids=["strict", "lenient"])
@pytest.mark.parametrize(("path", "replacement", "message", "pointer", "kept"), UNREAD)
def test_a_part_that_is_not_read_is_an_error_carrying_it(
    path, replacement, message, pointer, kept, strict
):
    """The object is built from what is as expected; the rest is this entry's content.

    A strict load reports the same as a lenient one: a part that is not what the format expects
    is not a value the model cannot hold, which is what ``strict`` decides.
    """
    model, entries = load(at(plant_document(), path, replacement), strict=strict)

    (entry,) = [e for e in entries if e.content is not None]
    assert entry.level is ErrorLevels.ERROR
    assert entry.message == (
        f"{message} It is not read; what the document gives there is this entry's content."
    )
    assert json.loads(entry.content) == replacement
    assert entry.xpath == pointer
    assert kept <= {getattr(o, "id", None) for o in get_all_instances_in_model(model)}
    if "N1" in kept:
        assert by_id(model, "N1").subTagName == "N1"


def test_what_the_other_blocks_hold_is_still_read():
    """One block that is no mapping costs that block, not the object's other two."""
    model, _entries = load(at(plant_document(), (*TANK, "reference"), "garbage"))

    tank = by_id(model, "T1")
    assert tank.tagName == "T-1"
    assert [chamber.id for chamber in tank.chambers] == ["C1"]
    assert tank.performedRoles == []


def test_null_stands_for_nothing_and_is_not_reported():
    """``null`` where a block or a single value goes says there is none, as an absent key does."""
    document = plant_document()
    tank = document["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0]
    tank["reference"] = None
    tank["composition"]["nozzles"][0]["reference"]["chamber"] = None
    document["composition"]["conceptualModel"]["composition"]["metaData"] = None

    model, entries = load(document)

    assert entries == []
    assert by_id(model, "N1").chamber is None


# ---------------------------------------------------------------------------
# An object that names no class
# ---------------------------------------------------------------------------

NO_CLASS = [
    pytest.param(
        "garbage",
        'its "uri" is "garbage", which is not the URI of a pyDEXPI class',
        id="not-a-class-uri",
    ),
    pytest.param(
        "https://pyDEXPI.org/schemas/pydexpi_2_0/Tonk",
        'its "uri" is "https://pyDEXPI.org/schemas/pydexpi_2_0/Tonk", which is not the URI of a '
        "pyDEXPI class",
        id="an-unknown-class",
    ),
    pytest.param(
        None, 'its "uri" is null, where the URI of a pyDEXPI class is expected', id="null"
    ),
    pytest.param(
        ["Tank"], 'its "uri" is a list, where the URI of a pyDEXPI class is expected', id="list"
    ),
]


@pytest.mark.parametrize(("value", "problem"), NO_CLASS)
def test_an_object_that_names_no_class_is_left_out_and_says_what_stands_there(value, problem):
    """The tank is not built; the rest of the document is. ``None`` was looked up like a URI
    and answered the first name pyDEXPI exports without one, "Unknown DEXPI class: AreaUnit";
    a string that is no class URI raised an ``AttributeError``."""
    model, entries = load(at(plant_document(), (*TANK, "uri"), value))

    first, second = loud(entries)
    assert first.message == (
        f"Object T1 names no DEXPI class: {problem} "
        '("https://pyDEXPI.org/schemas/pydexpi_2_0/<Class>"). It cannot be instantiated.'
    )
    assert first.xpath == TANK_POINTER
    assert second.message == (
        "Cannot compose object for element T1 due to unknown DEXPI class. Not loaded with it: "
        "the 2 object(s) composed under it -- Chamber 'C1'; Nozzle 'N1'."
    )
    assert "AreaUnit" not in " ".join(entry.message for entry in entries)
    assert model.conceptualModel.taggedPlantItems == []
    assert [role.name for role in model.conceptualModel.roles] == ["Feed"]


def test_an_object_without_a_uri_key_says_so():
    document = plant_document()
    del document["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0]["uri"]

    _model, entries = load(document)

    assert loud(entries)[0].message.startswith(
        'Object T1 names no DEXPI class: it has no "uri", where the URI of a pyDEXPI class is '
        "expected"
    )


def test_a_dexpi_xml_object_without_its_type_names_no_class_either():
    """It read "Unknown DEXPI class: . Object N1 cannot be instantiated.", with the name the
    document does not give."""
    serializer = DexpiXmlSerializer()

    model = serializer.load_from_string(
        '<Model name="m" uri="urn:m">'
        '<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>'
        '<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>'
        '<Object id="E" type="Core/EngineeringModel"><Components property="ConceptualModel">'
        '<Object id="P" type="Plant/PlantModel"><Components property="TaggedPlantItems">'
        '<Object id="T1"/></Components></Object></Components></Object></Model>'
    )

    assert loud(serializer.get_loading_errors())[0].message == (
        "Object T1 names no DEXPI class. It cannot be instantiated."
    )
    assert model.conceptualModel.taggedPlantItems == []


def test_a_data_type_that_names_no_class_costs_that_value_only():
    """It used to cost the object every data attribute: the lookup raised inside the one
    ``try`` around them all."""
    document = plant_document()
    chamber = document["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0][
        "composition"
    ]["chambers"][0]
    chamber["data"]["upperLimitDesignPressure"]["uri"] = "garbage"
    chamber["data"]["chamberFunction"] = {
        "__enum__": "ChamberFunctionClassification",
        "name": "PROCESSING",
    }

    model, entries = load(document)

    (entry,) = loud(entries)
    assert entry.message == (
        'A data attribute of object C1 names no DEXPI data type: its "uri" is "garbage", which '
        'is not the URI of a pyDEXPI class ("https://pyDEXPI.org/schemas/pydexpi_2_0/<Class>"). '
        "It cannot be instantiated."
    )
    chamber = by_id(model, "C1")
    assert chamber.upperLimitDesignPressure is None
    assert chamber.chamberFunction is dexpi.ChamberFunctionClassification.PROCESSING


@pytest.mark.parametrize(
    ("value", "problem"),
    [
        ({"__enum__": "NoSuchUnit", "name": "BAR"}, "pyDEXPI has no enumeration 'NoSuchUnit'"),
        (
            {"__enum__": "ChamberFunctionClassification", "name": "NOSUCHMEMBER"},
            "ChamberFunctionClassification has no member 'NOSUCHMEMBER'",
        ),
        ({"__enum__": "Tank", "name": "BAR"}, "pyDEXPI has no enumeration 'Tank'"),
        ({"__enum__": "PressureGaugeUnit"}, "PressureGaugeUnit has no member None"),
    ],
    ids=["no enumeration", "no member", "a class", "no name"],
)
def test_an_enumeration_value_pydexpi_has_no_member_for_costs_that_attribute_only(value, problem):
    """It used to cost the object every data attribute, as a data type naming no class did:
    the lookup raised inside the one ``try`` around them all. A DEXPI 2.0.1 document declares
    its version, so a ``PercentageUnit`` in one comes here too, unconverted."""
    document = plant_document()
    tank = document["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0]
    chamber = tank["composition"]["chambers"][0]
    chamber["data"]["chamberFunction"] = value
    chamber["data"]["subTagName"] = "C"

    model, entries = load(document)

    (entry,) = loud(entries)
    assert entry.level is ErrorLevels.ERROR
    assert entry.message == (
        f'Object C1 has {json.dumps(value)} as its data "chamberFunction", which names no member '
        f"of a pyDEXPI enumeration ({problem}). It is not read; what the document gives there "
        f"is this entry's content."
    )
    assert entry.xpath == (
        "/composition/conceptualModel/composition/taggedPlantItems/0/"
        "composition/chambers/0/data/chamberFunction"
    )
    assert json.loads(entry.content) == value
    chamber = by_id(model, "C1")
    assert chamber.chamberFunction is None
    assert chamber.subTagName == "C"
    assert chamber.upperLimitDesignPressure.value == 6.0


def test_an_enumeration_value_inside_a_data_type_costs_that_data_type_only():
    """The unit of a quantity: the quantity cannot be built without it, the object can."""
    document = plant_document()
    tank = document["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0]
    chamber = tank["composition"]["chambers"][0]
    chamber["data"]["upperLimitDesignPressure"]["data"]["unit"]["__enum__"] = "NoSuchUnit"
    chamber["data"]["subTagName"] = "C"

    model, entries = load(document)

    unread, not_built = loud(entries)
    assert unread.message.startswith(
        'A PhysicalQuantity value of object C1 has {"__enum__": "NoSuchUnit", "name": "BAR"} as '
        'its data "unit", which names no member of a pyDEXPI enumeration'
    )
    assert not_built.message.startswith(
        "Error instantiating data attribute of type PhysicalQuantity"
    )
    chamber = by_id(model, "C1")
    assert chamber.upperLimitDesignPressure is None
    assert chamber.subTagName == "C"


def test_a_list_holding_such_a_value_is_left_out_whole():
    """No generated class has a list of enumeration members, so the element is read alone: the
    list is not read shorter than it is, and each such entry is named."""
    good = {"__enum__": "PressureGaugeUnit", "name": "BAR"}
    bad = {"__enum__": "NoSuchUnit", "name": "BAR"}
    element = JsonDeserializationElement(
        {"uri": uri("Chamber"), "data": {"units": [good, bad, bad], "subTagName": "C"}}
    )

    assert element.get_data_attributes() == {"subTagName": "C"}
    first, second = element.get_unread_structure()
    assert first.location.xpath == "/data/units/1"
    assert second.location.xpath == "/data/units/2"
    assert first.what.endswith("the attribute is not read, its other entries included")


# ---------------------------------------------------------------------------
# An id that is no string
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_id", [5, ["T1"], {"id": "T1"}], ids=["number", "list", "object"])
def test_an_id_that_is_no_string_is_a_value_the_class_refuses(bad_id):
    """Like any value its class cannot hold: a strict load leaves the object out, a lenient one
    builds it without the value, with a generated id. A list or an object there raised a
    ``TypeError``, as no dictionary key."""
    document = at(plant_document(), (*TANK, "id"), bad_id)

    strict_model, strict_entries = load(document, strict=True)
    lenient_model, lenient_entries = load(document, strict=False)

    assert strict_model.conceptualModel.taggedPlantItems == []
    assert loud(strict_entries)[0].message.startswith(f"Error instantiating object {bad_id}: ")
    assert "Input should be a valid string" in loud(strict_entries)[0].message
    (tank,) = lenient_model.conceptualModel.taggedPlantItems
    assert tank.tagName == "T-1" and tank.id not in ("T1", bad_id)
    (entry,) = loud(lenient_entries)
    assert entry.message.startswith(
        f"Object {bad_id} of type Tank carries value(s) for id that the DEXPI model cannot "
        "represent."
    )
    # An entry's object_id is a string or nothing, whatever the document gives.
    assert {entry.object_id for entry in (*strict_entries, *lenient_entries)} <= {None, "T1"}


# ---------------------------------------------------------------------------
# A document nothing is built from
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("document", "kind"),
    [([1, 2], "a list"), ("model", "a string"), (None, "null"), (5, "a number")],
    ids=["list", "string", "null", "number"],
)
def test_a_document_that_is_no_object_is_refused_with_one_critical_entry(document, kind):
    model, entries = load(document)

    assert model is None
    (entry,) = entries
    assert entry.level is ErrorLevels.CRITICAL
    assert entry.message.startswith(
        f"Not loaded: the JSON document is {kind}, where a pyDEXPI JSON document is one JSON "
        "object: "
    )
    assert json.loads(entry.content) == document
    assert entry.xpath == "/"


@pytest.mark.parametrize("fmt", ["json", "xml"])
def test_a_root_that_cannot_be_built_ends_in_a_critical_entry(fmt):
    """Nothing is returned, and the entries were ERRORs about one object each: nothing at the
    level that means "prevents loading the model entirely". Shared with DEXPI XML."""
    if fmt == "json":
        serializer = JsonSerializer()
        text = json.dumps({"dexpiVersion": "2.0.1", "id": "E", "uri": "garbage"})
    else:
        serializer = DexpiXmlSerializer()
        text = '<Model name="m" uri="urn:m"><Object id="E" type="Core/NoSuchClass"/></Model>'

    assert serializer.load_from_string(text) is None

    entries = serializer.get_loading_errors()
    assert [entry.level for entry in entries].count(ErrorLevels.CRITICAL) == 1
    assert entries[-1].level is ErrorLevels.CRITICAL
    assert entries[-1].message == (
        "Nothing was loaded: the root object E could not be built. The ERROR entries of this "
        "load say why."
    )
    assert entries[-1].object_id == "E"


def test_a_load_that_builds_its_root_has_no_such_entry():
    _model, entries = load(at(plant_document(), (*TANK, "uri"), "garbage"))

    assert ErrorLevels.CRITICAL not in {entry.level for entry in entries}


def test_the_public_loaders_raise_a_value_error_that_says_why():
    """They promise a model, so nothing built is an error; its type is the one they name, and
    it carries what the registry they discard holds."""
    with pytest.raises(ValueError, match="Loading failed") as no_object:
        load_json_string("[1, 2]")
    with pytest.raises(ValueError, match="Loading failed") as no_class:
        load_json_with_report(json.dumps(at(plant_document(), ("uri",), "garbage")))

    assert "The loader reported: Not loaded: the JSON document is a list" in str(no_object.value)
    assert 'The loader reported: Object E names no DEXPI class: its "uri" is "garbage"' in str(
        no_class.value
    )
    assert "Nothing was loaded: the root object E could not be built." in str(no_class.value)
    assert not isinstance(no_class.value, ConversionRefusedError)


def test_text_that_is_not_json_still_raises():
    """As the well-formedness error of an XML document does: there is no document to report
    on, and ``json.JSONDecodeError`` is a ``ValueError``."""
    with pytest.raises(json.JSONDecodeError):
        JsonSerializer().load_from_string('{"id": ')


def test_dict_to_model_reads_a_value_that_is_no_object_the_same_way():
    """A single value is read without `prepare_document`, so the element itself is forgiving."""
    serializer = JsonSerializer()

    assert serializer.dict_to_model("garbage") is None  # type: ignore[arg-type]

    no_class, unread, _cannot, _warning, nothing = serializer.get_loading_errors()
    assert no_class.message.startswith("Object None names no DEXPI class: it is a string")
    assert unread.message.startswith("Object None is a string, where a JSON object is expected.")
    assert unread.content == '"garbage"'
    assert nothing.level is ErrorLevels.CRITICAL


# ---------------------------------------------------------------------------
# The DEXPI 2.0 conversion does not drop a block silently
# ---------------------------------------------------------------------------


def unwritable_2_0_document(block: Any) -> dict[str, Any]:
    """The issue's document: a 2.0 state type whose own composition block is *block*, and
    which refers to a composition DEXPI 2.0.1 composes in that block."""
    document = process_2_0_document()
    model = document["composition"]["conceptualModel"]["composition"]
    model["materialStateTypes"][0]["composition"] = block
    return document


DENSITY = {
    "density": [
        {
            "id": "density",
            "uri": uri("QualifiedValue"),
            "data": {
                "value": {
                    "uri": uri("PhysicalQuantity"),
                    "data": {
                        "unit": {"__enum__": "DensityUnit", "name": "KILOGRAMPERMETRECUBED"},
                        "value": 950.0,
                    },
                }
            },
        }
    ]
}


def test_the_conversion_keeps_a_block_it_can_write_into():
    model, entries = load(unwritable_2_0_document(DENSITY))

    state_type = model.conceptualModel.materialStates[0].state
    assert len(state_type.density) == 1 and state_type.composition.id == "c1"
    assert loud(entries) == []


@pytest.mark.parametrize(
    ("block", "kind"), [("garbage", "a string"), (["x"], "a list"), (5, "a number")]
)
def test_a_strict_load_refuses_a_block_the_conversion_cannot_write_into(block, kind):
    """It replaced the block, moved the composition in and registered the two moves: what the
    block held was gone, from a strict load, without an entry."""
    model, entries = load(unwritable_2_0_document(block), strict=True)

    assert model is None
    (entry,) = entries
    assert entry.level is ErrorLevels.CRITICAL
    assert isinstance(entry.exception, ConversionRefusedError)
    (problem,) = entry.exception.problems
    assert problem == (
        f"MaterialStateType 't1' has {kind} where its compositions go, not a block to compose "
        "Composition 'c1' in, as DEXPI 2.0.1 does; lenient loading drops what stands there, "
        f"recording it: {json.dumps(block)}"
    )
    assert entry.exception.object_ids == ["t1"]
    with pytest.raises(ConversionRefusedError):
        load_json_string(json.dumps(unwritable_2_0_document(block)))


def test_a_lenient_load_drops_it_with_an_entry_carrying_it():
    model, entries = load(unwritable_2_0_document("garbage"), strict=False)

    (entry,) = loud(entries)
    assert entry.level is ErrorLevels.ERROR
    assert entry.message == (
        "MaterialStateType 't1': dropped what stands where its compositions go, a string and "
        "no block to compose Composition 'c1' in, as DEXPI 2.0.1 does. What stood there is "
        "this entry's content."
    )
    assert entry.content == '"garbage"'
    assert entry.object_id == "t1"
    assert model.conceptualModel.materialStates[0].state.composition.id == "c1"


def test_null_where_the_block_goes_is_nothing_to_drop():
    model, entries = load(unwritable_2_0_document(None), strict=True)

    assert loud(entries) == []
    assert model.conceptualModel.materialStates[0].state.composition.id == "c1"


def test_a_block_the_conversion_does_not_write_into_is_the_loaders_to_report():
    """The same in a 2.0 document as in a 2.0.1 one: an ERROR carrying it, from either load,
    and the object built from the rest."""
    document = process_2_0_document()
    states = document["composition"]["conceptualModel"]["composition"]["materialStates"]
    states[0]["data"] = "garbage"

    model, entries = load(document, strict=False)

    unread = next(entry for entry in entries if entry.content == '"garbage"')
    assert unread.message.startswith('Object s1 has a "data" block that is a string')
    assert model.conceptualModel.materialStates[0].state.composition.id == "c1"


@pytest.mark.parametrize("prop", ["compositions", "materialStateTypes"])
@pytest.mark.parametrize("value", [0, False, "", "x", 5], ids=repr)
def test_a_removed_container_that_holds_a_scalar_is_reported_not_dropped(prop, value):
    """The conversion removes a model-level container it has emptied. One that was never a
    container, even a falsy value, is not empty: it is the loader's to report, as in a 2.0.1
    document. `0`, `false` and `""` were deleted without an entry."""
    document = {"id": "model", "uri": uri("ProcessModel"), "composition": {prop: value}}

    model, entries = load(document, strict=True)

    assert isinstance(model, dexpi.ProcessModel)
    (unread,) = loud(entries)
    assert unread.level is ErrorLevels.ERROR
    assert f'as its composition "{prop}"' in unread.message
    assert unread.content == json.dumps(value)


@pytest.mark.parametrize("prop", ["compositions", "materialStateTypes"])
@pytest.mark.parametrize("value", [None, []], ids=repr)
def test_a_removed_container_that_holds_nothing_is_dropped_silently(prop, value):
    document = {"id": "model", "uri": uri("ProcessModel"), "composition": {prop: value}}

    model, entries = load(document, strict=True)

    assert isinstance(model, dexpi.ProcessModel)
    assert loud(entries) == []


def test_the_copy_of_a_shared_object_keeps_a_reference_that_is_null():
    """``null`` is what ``explicit=True`` writes for a single reference that is not set. The
    copy the conversion makes of a shared object rewrote it as a list of targets and took the
    first: an ``IndexError`` out of a lenient load."""
    document = shared_2_0_document()
    types = document["composition"]["conceptualModel"]["composition"]["materialStateTypes"]
    types[0]["reference"]["performedRoles"] = None

    model, entries = load(document, strict=False)

    assert loud(entries) == []
    first, second = model.conceptualModel.materialStates
    assert (first.state.id, second.state.id) == ("t1", "t1__s2")
    assert second.state.performedRoles == []


def test_the_copy_of_a_shared_object_leaves_a_target_that_is_no_id_for_the_loader():
    """It raised a ``TypeError``, as no dictionary key. The original and the copy both hold
    it, so the loader reports it for each."""
    document = shared_2_0_document()
    types = document["composition"]["conceptualModel"]["composition"]["materialStateTypes"]
    types[0]["reference"]["performedRoles"] = [{"id": "r1"}, "r1"]

    model, entries = load(document, strict=False)

    assert [(entry.object_id, entry.content) for entry in loud(entries)] == [
        ("t1", '{"id": "r1"}'),
        ("t1__s2", '{"id": "r1"}'),
    ]
    second = model.conceptualModel.materialStates[1].state
    assert [role.id for role in second.performedRoles] == ["r1"]


# ---------------------------------------------------------------------------
# The reference pass, shared with DEXPI XML
# ---------------------------------------------------------------------------


def test_a_list_where_a_reference_names_one_object_is_reported():
    """The reference pass assigns what it resolved, and the assignment is validated: a list for
    a single reference raised a ``ValidationError`` after every object had been built."""
    document = at(
        plant_document(), (*TANK, "composition", "nozzles", 0, "reference", "chamber"), ["C1"]
    )

    model, entries = load(document)

    (entry,) = loud(entries)
    assert entry.message.startswith(
        "Reference attribute 'chamber' of object N1 cannot hold what the document gives it, "
        "1 object(s) as a list: 1 validation error for Nozzle"
    )
    assert entry.exception is not None
    assert by_id(model, "N1").chamber is None


def test_one_id_where_a_reference_lists_objects_is_reported():
    document = at(plant_document(), (*TANK, "reference", "performedRoles"), "R")

    model, entries = load(document)

    (entry,) = loud(entries)
    assert entry.message.startswith(
        "Reference attribute 'performedRoles' of object T1 cannot hold what the document gives "
        "it, one object: "
    )
    assert by_id(model, "T1").performedRoles == []


@pytest.mark.parametrize("fmt", ["json", "xml"])
def test_a_reference_to_an_object_of_another_class_is_reported(fmt):
    """The nozzle's chamber names the role. DEXPI XML raised over it too."""
    if fmt == "json":
        serializer = JsonSerializer()
        text = json.dumps(
            at(plant_document(), (*TANK, "composition", "nozzles", 0, "reference", "chamber"), "R")
        )
    else:
        serializer = DexpiXmlSerializer()
        text = (
            '<Model name="m" uri="urn:m">'
            '<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>'
            '<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>'
            '<Object id="E" type="Core/EngineeringModel"><Components property="ConceptualModel">'
            '<Object id="P" type="Plant/PlantModel">'
            '<Components property="Roles"><Object id="R" type="Core/Role">'
            '<Data property="Name"><String>Feed</String></Data></Object></Components>'
            '<Components property="TaggedPlantItems"><Object id="T1" type="Plant/Tank">'
            '<Components property="Nozzles"><Object id="N1" type="Plant/Nozzle">'
            '<References property="Chamber" objects="#R"/></Object></Components>'
            "</Object></Components></Object></Components></Object></Model>"
        )

    model = serializer.load_from_string(text)

    (entry,) = loud(serializer.get_loading_errors())
    assert entry.message.startswith(
        "Reference attribute 'chamber' of object N1 cannot hold what the document gives it, one "
        "object: 1 validation error for Nozzle"
    )
    assert entry.object_id == "N1"
    assert by_id(model, "N1").chamber is None


# ---------------------------------------------------------------------------
# The element, and the route that builds no model
# ---------------------------------------------------------------------------


def test_the_json_element_reports_its_structure_and_the_xml_one_has_none_to_report():
    assert reports_structure(JsonDeserializationElement)
    assert isinstance(JsonDeserializationElement({}), StructureReportingElement)
    assert not reports_structure(DexpiXmlDeserializationElement)


def test_an_element_reads_what_is_as_expected_and_names_the_rest():
    element = JsonDeserializationElement(
        {
            "id": "T1",
            "uri": uri("Tank"),
            "composition": {"chambers": [{"id": "C1", "uri": uri("Chamber")}, 5], "nozzles": "x"},
            "reference": {"performedRoles": ["R", None], "plantArea": {"id": "A"}},
            "data": ["tagName"],
        },
        "/root",
    )

    assert element.get_dexpi_class() == "Tank"
    assert element.get_class_problem() is None
    assert {name: len(kids) for name, kids in element.get_composition_attributes().items()} == {
        "chambers": 1
    }
    assert element.get_reference_attributes() == {"performedRoles": ["R"]}
    assert element.get_data_attributes() == {}
    assert [
        (unread.location.xpath, unread.content) for unread in element.get_unread_structure()
    ] == [
        ("/root/data", '["tagName"]'),
        ("/root/composition/chambers/1", "5"),
        ("/root/composition/nozzles", '"x"'),
        ("/root/reference/performedRoles/1", "null"),
        ("/root/reference/plantArea", '{"id": "A"}'),
    ]


def test_the_direct_converter_refuses_what_it_could_not_report():
    """``FormatConverter`` builds no model and has no registry, so converting on would drop the
    part without a word. It raises, and ``pydexpi convert --fast`` falls back to the validated
    route, which reports it."""
    source = JsonDeserializationElement(at(plant_document(), (*TANK, "composition"), "garbage"))

    with pytest.raises(ValueError, match="Direct conversion builds no model") as refusal:
        FormatConverter(JsonSerializationElement).convert_deser_to_ser(source)

    assert str(refusal.value).startswith(
        f'The object at {TANK_POINTER}/composition has a "composition" block that is a string'
    )


def test_the_direct_converter_names_an_object_without_a_class():
    source = JsonDeserializationElement(at(plant_document(), (*TANK, "uri"), None))

    with pytest.raises(AttributeError, match='names no DEXPI class: its "uri" is null'):
        FormatConverter(JsonSerializationElement).convert_deser_to_ser(source)
