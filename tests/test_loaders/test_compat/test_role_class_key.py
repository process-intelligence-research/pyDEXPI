"""A ``Role`` as pyDEXPI once wrote it is read again.

DEXPI's ``Role.Uri`` once was the generated field ``uri``, which shadowed the class's own
URI. The JSON serializer writes an object's class from ``obj.uri``, so it wrote the
*attribute's* value where a role's class goes: ``null`` for a role without a ``Uri``, the ``Uri``
itself for one with it, repeated under ``data``. Reading such a document dropped every role, and
with them the ``performedRoles`` of whatever performed them, under "Unknown DEXPI class:
AreaUnit"; a role with a ``Uri`` raised an ``AttributeError`` instead.

The documents in ``../pre_517`` were written by that code. The DEXPI 2.0 conversion gives such an
entry its class back (`SHADOWED_CLASS_KEYS`): the roles of a ``ConceptualModel`` are ``Role`` s.
"""

from __future__ import annotations

import json
import typing
import warnings
from pathlib import Path

import pytest

import pydexpi.toolkits.base_model_utils as bmu
from pydexpi.hashing import model_digest
from pydexpi.loaders.compat import json_reading_version, upgrade_json_document
from pydexpi.loaders.compat.dexpi_2_0_to_2_0_1 import SHADOWED_CLASS_KEYS
from pydexpi.loaders.error_registry import ErrorLevels, ErrorRegistry
from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.pydexpi_classes import PyDexpiBaseModel, pydexpi_classes as dexpi
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

# Anchored on this file: a parametrize argument is read at import time, before any fixture.
PRE_517 = Path(__file__).resolve().parents[1] / "pre_517"

LOUD = (ErrorLevels.WARNING, ErrorLevels.ERROR, ErrorLevels.CRITICAL)
ROLE_URI = dexpi.Role.uri
PRODUCT_URI = "https://example.org/roles/product"

#: Per document: the objects performing roles, and the roles each performs, in order.
PERFORMERS = {
    "process_model_roles": {"PortOut": ["RoleProduct"], "PortIn": ["RoleFeed"]},
    "process_model_roles_explicit": {"PortOut": ["RoleProduct"], "PortIn": ["RoleFeed"]},
    "plant_model_roles": {"Tank1": ["RoleFeed", "RoleProduct"]},
}


def load(text: str, *, strict: bool = True):
    serializer = JsonSerializer(strict=strict)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = serializer.load_from_string(text)
    return model, serializer.get_loading_errors()


def read_as_role(entries) -> list:
    return [entry for entry in entries if ": read as a Role" in entry.message]


@pytest.mark.parametrize("strict", [True, False], ids=["strict", "lenient"])
@pytest.mark.parametrize("name", PERFORMERS)
def test_a_document_written_before_517_keeps_its_roles(name, strict):
    """Both roles, the ``Uri`` of the one that has it, and every object that performs them.

    The repair loses nothing, so a strict load makes it too.
    """
    model, entries = load((PRE_517 / f"{name}.json").read_text(encoding="utf-8"), strict=strict)

    roles = model.conceptualModel.roles
    assert [(role.id, role.name, role.uri_) for role in roles] == [
        ("RoleFeed", "Feed", None),
        ("RoleProduct", "Product", PRODUCT_URI),
    ]
    by_id = {role.id: role for role in roles}
    performers = {
        instance.id: instance.performedRoles
        for instance in get_all_instances_in_model(model)
        if getattr(instance, "performedRoles", None)
    }
    assert set(performers) == set(PERFORMERS[name])
    for performer, performed in PERFORMERS[name].items():
        # The role objects the model composes, not copies of them.
        assert [id(role) for role in performers[performer]] == [id(by_id[i]) for i in performed]
    assert [entry.object_id for entry in read_as_role(entries)] == ["RoleFeed", "RoleProduct"]
    assert not [
        entry for entry in entries if entry.level in (ErrorLevels.ERROR, ErrorLevels.CRITICAL)
    ]
    assert "AreaUnit" not in " ".join(entry.message for entry in entries)


def test_each_repair_is_an_info_entry_saying_what_was_read():
    _model, entries = load((PRE_517 / "plant_model_roles.json").read_text(encoding="utf-8"))

    feed, product = read_as_role(entries)
    assert (feed.level, product.level) == (ErrorLevels.INFO, ErrorLevels.INFO)
    assert feed.message == (
        "Role 'RoleFeed': read as a Role, which every object of a ConceptualModel's 'roles' is. "
        "Its JSON names no class: older pyDEXPI wrote the value of the Role's DEXPI "
        "attribute Uri where the class goes, here null."
    )
    assert product.message == (
        "Role 'RoleProduct': read as a Role, which every object of a ConceptualModel's 'roles' "
        "is. Its JSON names no class: older pyDEXPI wrote the value of the Role's DEXPI "
        f'attribute Uri where the class goes, here "{PRODUCT_URI}". The attribute, written as '
        "'uri' under its data too, is read as 'uri_', its field name since."
    )
    assert feed.element == "Role"
    assert feed.xpath == "/composition/conceptualModel/composition/roles/0"
    assert product.xpath == "/composition/conceptualModel/composition/roles/1"


def test_a_role_without_a_uri_written_explicitly_keeps_its_null():
    """``explicit=True`` wrote the attribute under ``data`` as null too; it is renamed like a
    value, in its place, so the document says what it said."""
    document = json.loads(
        (PRE_517 / "process_model_roles_explicit.json").read_text(encoding="utf-8")
    )
    registry = ErrorRegistry()

    assert upgrade_json_document(document, strict=True, registry=registry)

    feed, product = document["composition"]["conceptualModel"]["composition"]["roles"]
    assert feed["uri"] == product["uri"] == ROLE_URI
    assert list(feed["data"]) == ["uri_", "description", "name"]
    assert feed["data"]["uri_"] is None
    assert product["data"]["uri_"] == PRODUCT_URI
    assert "read as 'uri_'" in read_as_role(registry.get_errors())[0].message


@pytest.mark.parametrize("name", PERFORMERS)
def test_what_is_written_now_is_read_without_the_repair(name):
    """Saved again, the role names its class and its attribute is ``uri_``: the same model, and
    nothing left for the conversion to do."""
    model, _entries = load((PRE_517 / f"{name}.json").read_text(encoding="utf-8"))

    written = JsonSerializer().export_to_string(model)
    again, entries = load(written)

    roles = json.loads(written)["composition"]["conceptualModel"]["composition"]["roles"]
    assert [role["uri"] for role in roles] == [ROLE_URI, ROLE_URI]
    assert [role["data"].get("uri_") for role in roles] == [None, PRODUCT_URI]
    assert read_as_role(entries) == []
    assert model_digest(again) == model_digest(model)


def test_the_document_of_the_issue():
    """A bare ``ProcessModel`` whose role has no class: a stored document."""
    document = {
        "id": "pm1",
        "uri": dexpi.ProcessModel.uri,
        "composition": {"roles": [{"id": "r1", "uri": None, "data": {"name": "Feed"}}]},
    }

    for strict in (True, False):
        model, entries = load(json.dumps(document), strict=strict)

        assert [role.name for role in model.roles] == ["Feed"]
        assert [entry.level for entry in entries] == [ErrorLevels.INFO]


def test_an_absent_class_key_is_read_like_a_null_one():
    document = {
        "id": "pm1",
        "uri": dexpi.ProcessModel.uri,
        "composition": {"roles": [{"id": "r1", "data": {"name": "Feed"}}]},
    }

    model, entries = load(json.dumps(document))

    assert [role.name for role in model.roles] == ["Feed"]
    assert read_as_role(entries)[0].message.endswith("where the class goes, here null.")


def role_document(role: dict, *, version: str | None = None) -> str:
    document = {"id": "pm1", "uri": dexpi.ProcessModel.uri, "composition": {"roles": [role]}}
    return json.dumps(document if version is None else {"dexpiVersion": version, **document})


NOT_AS_PYDEXPI_WROTE_IT = [
    pytest.param(
        {"id": "r1", "uri": "garbage", "data": {"name": "Feed"}},
        'its "uri" is "garbage", which is not the URI of a pyDEXPI class',
        id="another-class-key",
    ),
    pytest.param(
        {"id": "r1", "uri": None, "data": {"name": "Feed", "uri": "https://example.org/r"}},
        'its "uri" is null, where the URI of a pyDEXPI class is expected',
        id="class-key-is-not-the-attribute",
    ),
    pytest.param(
        {"id": "r1", "uri": "x", "data": {"name": "Feed", "uri": "x", "uri_": "y"}},
        'its "uri" is "x", which is not the URI of a pyDEXPI class',
        id="both-field-names",
    ),
]


@pytest.mark.parametrize(("role", "problem"), NOT_AS_PYDEXPI_WROTE_IT)
def test_an_entry_that_is_not_as_pydexpi_wrote_it_is_left_for_the_loader(role, problem):
    """The repair is for what the old writer produced, and nothing else: the class key is the
    value of the attribute. Another entry names no class, and the loader says so."""
    model, entries = load(role_document(role))

    assert model.roles == []
    assert read_as_role(entries) == []
    assert f"Object r1 names no DEXPI class: {problem}" in entries[0].message


def test_a_document_that_declares_2_0_1_was_written_after_517_and_is_not_repaired():
    """It names no class, and says so -- by what stands there, not by ``AreaUnit``."""
    model, entries = load(
        role_document({"id": "r1", "uri": None, "data": {"name": "Feed"}}, version="2.0.1")
    )

    assert model.roles == []
    no_class = (
        'Object r1 names no DEXPI class: its "uri" is null, where the URI of a pyDEXPI class is '
        'expected ("https://pyDEXPI.org/schemas/pydexpi_2_0/<Class>"). It cannot be '
        "instantiated."
    )
    assert [entry.message for entry in entries if entry.level in LOUD] == [
        no_class,
        "Cannot compose object for element r1 due to unknown DEXPI class.",
        "Parsed object in reference pass is None, cannot establish references.",
    ]


def test_an_object_without_its_class_anywhere_else_is_not_guessed():
    """A process step can be any of its subclasses; only a property that holds one class says
    which class its objects are."""
    document = {
        "id": "pm1",
        "uri": dexpi.ProcessModel.uri,
        "composition": {"processSteps": [{"id": "s1", "uri": None, "data": {"identifier": "S"}}]},
    }

    model, entries = load(json.dumps(document))

    assert model.processSteps == []
    assert entries[0].message.startswith('Object s1 names no DEXPI class: its "uri" is null')


def test_a_role_written_since_517_is_left_as_it_is():
    role = {"id": "r1", "uri": ROLE_URI, "data": {"name": "Feed", "uri_": PRODUCT_URI}}

    model, entries = load(role_document(role))

    assert [(r.name, r.uri_) for r in model.roles] == [("Feed", PRODUCT_URI)]
    assert entries == []


def test_such_a_role_alone_makes_a_document_dexpi_2_0_content():
    """What ``convert --fast`` asks before it rewrites a document without converting it."""
    document = json.loads(role_document({"id": "r1", "uri": None, "data": {"name": "Feed"}}))

    version = json_reading_version({"dexpiVersion": "unknown", **document})

    assert version.declared == "2.0"
    assert "Role without its class (1)" in version.evidence


def _generated_classes():
    return [
        cls
        for cls in vars(dexpi).values()
        if isinstance(cls, type) and issubclass(cls, PyDexpiBaseModel)
    ]


def test_the_table_names_every_class_a_field_shadowed():
    """A class is in the table because its DEXPI attribute ``Uri`` was once the field ``uri``,
    the name the JSON class key is read from. The generator records the rename, so a
    regeneration that renames another class's ``Uri`` fails here until the table names where
    its objects sit."""
    shadowed = {
        cls.__name__
        for cls in _generated_classes()
        if bmu.dexpi_attribute_names(cls).get("uri_") == "Uri" and "uri_" in cls.__annotations__
    }

    assert shadowed == {"Role"}
    assert {(entry.cls, entry.old, entry.new) for entry in SHADOWED_CLASS_KEYS} == {
        ("Role", "uri", "uri_")
    }


def test_the_property_named_holds_objects_of_that_class_only():
    """What lets the conversion say which class an entry is: the property holds one class,
    that class has no subclass, and no other property composes it."""
    (entry,) = SHADOWED_CLASS_KEYS
    owner, cls = getattr(dexpi, entry.owner), getattr(dexpi, entry.cls)

    assert typing.get_type_hints(owner)[entry.prop] == list[cls]
    assert cls.__subclasses__() == []
    composing = {
        (holder.__name__, name)
        for holder in _generated_classes()
        for name in bmu.get_composition_attributes_from_class(holder)
        if name in holder.__annotations__
        and cls in typing.get_args(typing.get_type_hints(holder)[name])
    }
    assert composing == {(entry.owner, entry.prop)}
