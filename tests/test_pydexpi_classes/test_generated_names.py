"""No generated field takes a name the classes need for something else.

Every generated class carries ``uri`` as a ClassVar, which is what JSON loading, the format
converter and hashing resolve a class by. A field of the same name removes it from the class:
DEXPI's ``Role.Uri`` did, so ``Role.uri`` raised and no ``Role`` survived a JSON round trip. The
generator now names such a field with a trailing underscore and records the
DEXPI name in ``json_schema_extra["dexpi_name"]``, which ``dexpi_attribute_names`` reads.
"""

import inspect

import pydantic

from pydexpi.pydexpi_classes import PyDexpiBaseModel, pydexpi_classes
from pydexpi.pydexpi_classes.pydexpi_classes import PureMaterialComponent, Role, Tank
from pydexpi.toolkits.base_model_utils import dexpi_attribute_name, dexpi_attribute_names

MODELS = [
    cls
    for cls in vars(pydexpi_classes).values()
    if inspect.isclass(cls)
    and issubclass(cls, PyDexpiBaseModel)
    and cls.__module__ == pydexpi_classes.__name__
]
RESERVED = {"uri", "id"} | {name for name in dir(pydantic.BaseModel) if not name.startswith("_")}


def test_every_class_keeps_its_uri():
    missing = [cls.__name__ for cls in MODELS if not isinstance(cls.__dict__.get("uri"), str)]

    assert missing == []


def test_no_field_takes_a_reserved_name():
    inherited = set(PyDexpiBaseModel.model_fields)  # ``id``, declared once on the base model
    clashes = [
        f"{cls.__name__}.{name}"
        for cls in MODELS
        for name in cls.model_fields
        if name in RESERVED and name not in inherited
    ]

    assert clashes == []


def test_the_renamed_attribute_records_its_dexpi_name():
    assert dict(dexpi_attribute_names(Role)) == {"uri_": "Uri"}
    assert dict(dexpi_attribute_names(Tank)) == {}
    assert dict(dexpi_attribute_names(str)) == {}


def test_a_fields_dexpi_name_is_the_recorded_one_or_the_derived_one():
    """One rule for the XML export and for the attribute names of label templates."""
    assert dexpi_attribute_name(Role, "uri_") == "Uri"
    assert dexpi_attribute_name(Tank, "tagName") == "TagName"
    assert dexpi_attribute_name(PureMaterialComponent, "chEBI_identifier") == "ChEBI_Identifier"
    # Without a class, nothing is recorded, so the name is derived.
    assert dexpi_attribute_name(None, "uri_") == "Uri_"


def test_role_is_the_only_renamed_attribute():
    """If a regeneration renames another, this says which, so the change is deliberate."""
    renamed = {cls.__name__: dict(dexpi_attribute_names(cls)) for cls in MODELS}

    assert {name: fields for name, fields in renamed.items() if fields} == {"Role": {"uri_": "Uri"}}
