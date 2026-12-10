"""A compact YAML notation for DEXPI models, for files that people and agents edit in Git.

The notation is pyDEXPI's JSON model (`JsonSerializer.model_to_dict`) in a shorter spelling. It
has the same tree, the same ids and the same attribute names, so everything is read and written
through the JSON serializer and nothing is converted twice. Only the spelling differs:

========================================  =====================================================
JSON model                                YAML notation
========================================  =====================================================
``"uri": ".../pydexpi_2_0/Tank"``         ``class: Tank``
``composition``, ``reference``, ``data``  one mapping: an attribute's name says which it is
``{"__enum__": "E", "name": "M"}``        ``E.M``
a ``PhysicalQuantity``                    ``{value: 16.0, unit: PressureGaugeUnit.BAR}``
a ``MultiLanguageString``                 ``{en: Feed pump, de: Speisepumpe}``
another data type                         a mapping of its attributes, ``class`` only where the
                                          attribute admits more than one data type
``Undefined``                             ``{class: Undefined}``
========================================  =====================================================

An object that composes no other and fits in about 200 characters is written on one line, as a
flow mapping, so adding or removing one changes one line. The conceptual model and the
drawing go to two files, ``<stem>.dexpi.yaml`` and ``<stem>.drawing.dexpi.yaml``, which are read
together. The same model always gives the same text.

Every object carries its id, and reading a file never makes up one: an object without an id is
an error. Ids that pyDEXPI generated when it loaded a file that gave none would change on every
load, so `prepare_from_xml` (and `load_xml_for_yaml`, which calls it) replaces them, once, with
ids derived from where the object sits (`mint_ids`), and the YAML keeps those from then on.
XML come back from a CAE tool, which keeps tags but not ids, is matched against the YAML it came
from instead (`reattach_ids`, ``load_xml_for_yaml(..., against=)``): matched objects take the
YAML's ids, and only new ones get a minted one.

A drawn label holds the text it was drawn with. After a tag is renamed in the model file, `relabel`
(`relabel_file`) redraws, in the drawing file's text, each label its template now renders
differently, and changes nothing else there; a label its template could not have drawn is left as
it is and reported.

Reading is strict about the notation: an attribute the class does not have, a class pyDEXPI does
not have, a duplicate key or a duplicate id is an error naming the file and line, where the JSON
loader would warn and drop the value. A number or a boolean in an attribute that holds text is
read as the text it is written as, so ``tagNameSequenceNumber: 1101`` is the string ``"1101"``.

See ``docs/mkdocs/yaml.md`` for the notation, and ADR 0003 for why it is based on the JSON model.
"""

from __future__ import annotations

import difflib
import enum
import re
import typing
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

try:
    import yaml
except ImportError:  # pragma: no cover
    raise ImportError(
        "The YAML notation requires PyYAML, the 'yaml' extra.\n"
        "Install it with:  pip install pydexpi[yaml]"
    ) from None

import pydexpi.toolkits.base_model_utils as bmu
from pydexpi import pydexpi_classes
from pydexpi.diff.engine import PyDexpiDiffEngine
from pydexpi.diff.semantic_equality import TagEquality
from pydexpi.loaders.compat.dexpi_2_0_to_2_0_1 import JSON_VERSION_KEY
from pydexpi.loaders.conversion import xml_document_ids
from pydexpi.loaders.error_registry import ErrorLevels, ErrorRegistryEntry
from pydexpi.loaders.json_serializer import DATETIME_KEY, JsonSerializer
from pydexpi.loaders.xml_parsing import parse_xml_bytes, parse_xml_string
from pydexpi.loaders.xml_serializer import DexpiXmlModelMetadata, read_model_metadata
from pydexpi.profiles.classes import fields_class
from pydexpi.profiles.documents import DATUM_KEY, EXTENSIONS_KEY, PROFILES_KEY
from pydexpi.profiles.errors import ProfileError, ProfileInformationError
from pydexpi.profiles.guard import (
    profile_information,
    refuse_broken_graph,
    refuse_profile_information,
)
from pydexpi.profiles.identity import QualifiedName
from pydexpi.profiles.registry import _NAME as _PREFIX, _RESERVED_PREFIXES
from pydexpi.profiles.value_types import (
    BuiltinType,
    DataTypeValue,
    EnumerationValue,
    ProfileEnumerationValue,
    ProfileLiteral,
    UnionValue,
    ValueType,
)
from pydexpi.pydexpi_classes import PyDexpiBaseModel, PyDexpiDataTypeBaseModel
from pydexpi.pydexpi_classes._spec_info import DEXPI_SPEC_VERSION
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel
from pydexpi.toolkits.display_name import get_tag
from pydexpi.toolkits.label_toolkit import LabelStatus, check_labels

if TYPE_CHECKING:
    from pydexpi.profiles.registry import SchemaRegistry
    from pydexpi.profiles.schema import ExtensionProperty

__all__ = [
    "DRAWING_SUFFIX",
    "MODEL_SUFFIX",
    "NOTATION_VERSION",
    "DrawnLabel",
    "IdReattachment",
    "ReattachedId",
    "RelabelReport",
    "YamlDocuments",
    "YamlModel",
    "YamlNotationError",
    "drawing_path",
    "dump_yaml",
    "load_xml_for_yaml",
    "load_yaml",
    "load_yaml_file",
    "mint_ids",
    "prepare_from_xml",
    "reattach_ids",
    "relabel",
    "relabel_file",
    "save_yaml",
]

#: The version of the notation a file is written in, its root ``pydexpiYaml`` key.
NOTATION_VERSION = 1

#: The file name ending of the conceptual model, and of the drawing beside it.
MODEL_SUFFIX = ".dexpi.yaml"
DRAWING_SUFFIX = ".drawing.dexpi.yaml"

#: The root key that names the notation and its version.
_NOTATION_KEY = "pydexpiYaml"

#: The root keys of the model file and of the drawing file, in the order they are written.
_MODEL_KEYS = (_NOTATION_KEY, JSON_VERSION_KEY, PROFILES_KEY, "modelName", "modelUri", "model")
_DRAWING_KEYS = (_NOTATION_KEY, JSON_VERSION_KEY, "drawingOf", "diagram", "shapeCatalogues")

#: The attributes of the `EngineeringModel` that make up the drawing file.
_DRAWING_ATTRIBUTES = ("diagram", "shapeCatalogues")

#: An object or a list that holds no object is written on one line, as a flow collection, when
#: that line would take about this many characters at most. A data type value always is.
_MAX_FLOW_WIDTH = 200

#: The attributes a data type value is written with first: a quantity reads ``{value, unit}``.
_LEADING_ATTRIBUTES = ("value", "values")

#: What a minted id is made of: the schema's id characters (``[A-Za-z_][A-Za-z_0-9]*``).
_UNSAFE_ID_CHARACTERS = re.compile(r"[^A-Za-z0-9_]")

_TIMESTAMP_TAG = "tag:yaml.org,2002:timestamp"


class YamlNotationError(ValueError):
    """A YAML document that is not a model in the notation, or a model that does not load.

    The message names the file and line where it can, as ``<file>:<line>: <what>``.
    """


@dataclass(frozen=True)
class YamlDocuments:
    """The two texts a model is written as.

    Attributes
    ----------
    model : str
        The conceptual model: the `EngineeringModel` without its drawing.
    drawing : str
        The drawing: the model's ``diagram`` and ``shapeCatalogues``. Written even when the model
        has neither, so that the two files always go together.
    """

    model: str
    drawing: str


@dataclass(frozen=True)
class YamlModel:
    """A model read from, or for, the YAML notation.

    Attributes
    ----------
    model : EngineeringModel
        The model.
    metadata : DexpiXmlModelMetadata or None
        The name and uri of the model in DEXPI XML, from the ``Model`` element of the document
        it came from; None when there is none, and `DexpiXmlSerializer` writes its defaults.
    errors : tuple[ErrorRegistryEntry, ...]
        What the loader recorded. A strict load raises on an entry at ERROR or above, so only
        a lenient one returns such entries.
    reattachment : IdReattachment or None
        How the ids were taken from a previous YAML (`reattach_ids`); None when they were not.
    """

    model: EngineeringModel
    metadata: DexpiXmlModelMetadata | None
    errors: tuple[ErrorRegistryEntry, ...] = ()
    reattachment: IdReattachment | None = None


# ---------------------------------------------------------------------------
# What an attribute holds
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Field:
    """What one attribute of a class holds, as far as the notation needs to know."""

    category: str
    enums: dict[str, type[enum.Enum]]
    data_types: tuple[type[PyDexpiDataTypeBaseModel], ...]
    text: bool
    required: bool


def _annotation_members(annotation: Any) -> set[Any]:
    """The types an annotation admits, at any depth of its unions and lists."""
    arguments = typing.get_args(annotation)
    if not arguments:
        return {annotation}
    return set().union(*(_annotation_members(argument) for argument in arguments))


def _enum_family(enum_class: type[enum.Enum]) -> list[type[enum.Enum]]:
    """An enumeration and those derived from it: a `PhysicalQuantityUnit` is any unit."""
    family = [enum_class]
    for derived in enum_class.__subclasses__():
        family.extend(_enum_family(derived))
    return family


@cache
def _fields(dexpi_class: type) -> dict[str, _Field]:
    """The attributes of a generated class or data type, by name, in declaration order."""
    hints = typing.get_type_hints(dexpi_class)
    fields = {}
    for name, info in dexpi_class.model_fields.items():
        extra = info.json_schema_extra
        category = extra.get("attribute_category") if isinstance(extra, dict) else None
        if not isinstance(category, str):
            continue
        members = _annotation_members(hints.get(name))
        fields[name] = _Field(
            category=category,
            enums={
                admitted.__name__: admitted
                for member in members
                if isinstance(member, type) and issubclass(member, enum.Enum)
                for admitted in _enum_family(member)
                if admitted.__members__
            },
            data_types=tuple(
                sorted(
                    (
                        member
                        for member in members
                        if isinstance(member, type)
                        and issubclass(member, PyDexpiDataTypeBaseModel)
                        and member is not pydexpi_classes.Undefined
                    ),
                    key=lambda member: member.__name__,
                )
            ),
            text=str in members,
            required=info.is_required(),
        )
    return fields


def _extension_field(value_type: ValueType | None) -> _Field:
    """What an extension property of *value_type* holds, as `_fields` says for an attribute."""
    members = value_type.members if isinstance(value_type, UnionValue) else (value_type,)
    enums = [m.enumeration for m in members if isinstance(m, EnumerationValue)]
    return _Field(
        category="data",
        enums={
            admitted.__name__: admitted
            for enumeration in enums
            for admitted in _enum_family(enumeration)
            if admitted.__members__
        },
        data_types=tuple(
            sorted(
                {m.data_type for m in members if isinstance(m, DataTypeValue)},
                key=lambda data_type: data_type.__name__,
            )
        ),
        text=any(isinstance(m, BuiltinType) and m.name in ("String", "AnyURI") for m in members),
        required=False,
    )


def _is_profile_name(name: Any) -> bool:
    """Whether *name* is spelled as a class or property of a profile: no standard one has a
    ``/`` or a ``#``."""
    return isinstance(name, str) and ("/" in name or "#" in name)


@cache
def _class_names() -> dict[str, type]:
    """Every generated class and data type, by name."""
    return {
        name: value
        for name, value in vars(pydexpi_classes).items()
        if isinstance(value, type)
        and issubclass(value, (PyDexpiBaseModel, PyDexpiDataTypeBaseModel))
        and value not in (PyDexpiBaseModel, PyDexpiDataTypeBaseModel)
    }


@cache
def _class_of_uri(uri: str) -> type:
    """The class a JSON ``uri`` names."""
    return bmu.get_dexpi_class_from_uri(uri)


def _implicit_data_type(field: _Field | None, keys: Collection[Any]) -> type | None:
    """The data type a mapping without ``class`` stands for in *field*, or None if none or many.

    A `MultiLanguageString` attribute takes a mapping of languages to texts. Otherwise, the
    data type is the one the attribute admits that has every key and needs no other: in
    ``QualifiedValue.value``, ``{value, unit}`` is a `PhysicalQuantity` and ``{values, unit}`` a
    `PhysicalQuantityVector`. The writer leaves ``class`` out exactly when this finds the class.
    """
    if field is None or not field.data_types:
        return None
    if pydexpi_classes.MultiLanguageString in field.data_types:
        return pydexpi_classes.MultiLanguageString if len(field.data_types) == 1 else None
    found = [
        data_type
        for data_type in field.data_types
        if set(keys) <= set(_fields(data_type))
        and all(key in keys for key, info in _fields(data_type).items() if info.required)
    ]
    return found[0] if len(found) == 1 else None


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def _enum_literal(value: dict[str, str]) -> str:
    return f"{value['__enum__']}.{value['name']}"


@dataclass(frozen=True)
class _Spelling:
    """How the profiles of a document are spelled: each by its prefix in *registry*."""

    registry: SchemaRegistry
    prefixes: dict[str, str]  # model uri -> prefix

    def name(self, text: str) -> str:
        """A qualified name in the canonical spelling, ``<prefix>/<path>``."""
        name = QualifiedName.parse(text)
        return f"{self.prefixes[name.model_uri]}/{name.path}"


def _write_object(node: dict[str, Any], profiles: _Spelling | None = None) -> dict[str, Any]:
    """The notation of an object of the JSON model: ``id``, ``class``, then its attributes."""
    if "#" in node["uri"] and profiles is not None:  # a class of a profile
        dexpi_class = profiles.registry._resolve_class(node["uri"])
        class_name = profiles.name(node["uri"])
    else:
        dexpi_class = _class_of_uri(node["uri"])
        class_name = dexpi_class.__name__
    fields = _fields(fields_class(dexpi_class))
    written: dict[str, Any] = {"id": node["id"], "class": class_name}
    for block in ("data", EXTENSIONS_KEY, "reference", "composition"):
        for name, value in node.get(block, {}).items():
            if block == EXTENSIONS_KEY and profiles is not None:
                prop = profiles.registry.property(name, dexpi_class)
                written[profiles.name(name)] = (
                    [_write_extension(item, prop, profiles) for item in value]
                    if isinstance(value, list)
                    else _write_extension(value, prop, profiles)
                )
                continue
            if name in written:
                # Not reachable with the generated classes: no attribute is named id or class,
                # and a name belongs to one category.
                raise ValueError(f"{dexpi_class.__name__} has two attributes named {name!r}.")
            if block == "reference":
                written[name] = value
            elif block == "composition":
                written[name] = (
                    [_write_composed(item, profiles) for item in value]
                    if isinstance(value, list)
                    else _write_composed(value, profiles)
                )
            else:
                field = fields.get(name)
                written[name] = (
                    [_write_data(item, field) for item in value]
                    if isinstance(value, list)
                    else _write_data(value, field)
                )
    return written


def _write_composed(node: dict[str, Any], profiles: _Spelling | None) -> dict[str, Any]:
    """A composed value: an object, or a data type (``Undefined``) where one is composed."""
    if "id" in node:
        return _write_object(node, profiles)
    return _write_data_type(node, None)


class _Timestamp(str):
    """A date and time of an extension property that also takes a text, written with YAML's
    explicit ``!!timestamp`` tag (S4): the notation reads an untagged timestamp as its text."""


def _represent_timestamp(dumper: _Dumper, data: _Timestamp) -> yaml.Node:
    return dumper.represent_scalar(_TIMESTAMP_TAG, str(data), style="'")


def _write_extension(value: Any, prop: ExtensionProperty, profiles: _Spelling) -> Any:
    """An extension value of the JSON model in the notation (S1, S3, S4): a composed object as
    any, a reference as its id, a date and time as its text -- tagged where the property takes
    a text too -- and a literal of a profile's enumeration as `_write_literal` spells it."""
    if prop.category == "composition":
        return _write_composed(value, profiles)
    if prop.category == "reference":
        if isinstance(value, dict) and set(value) == {DATUM_KEY}:
            # A datum of reference data (X8): its full name reference, prefix/<path>.
            return profiles.name(value[DATUM_KEY])
        return value
    if isinstance(value, dict) and set(value) == {DATETIME_KEY}:
        text = str(datetime.fromisoformat(value[DATETIME_KEY]))
        return _Timestamp(text) if _takes_text(prop.value_type) else text
    if isinstance(value, dict) and "#" in str(value.get("__enum__", "")):
        literal = ProfileLiteral(QualifiedName.parse(_enum_literal(value)))
        return _write_literal(literal, prop, profiles)
    if isinstance(value, str) and _takes_text(prop.value_type):
        named = _literal_named(value, prop, profiles.registry)
        if named is not None:
            raise ProfileError(
                f"{prop.spelling} holds the text {value!r}, which the notation would read as the "
                f"literal {named}; the YAML notation cannot write it. Use the JSON model."
            )
    return _write_data(value, _extension_field(prop.value_type))


def _members(value_type: ValueType) -> tuple[ValueType, ...]:
    return value_type.members if isinstance(value_type, UnionValue) else (value_type,)


def _takes_text(value_type: ValueType) -> bool:
    """Whether a property of *value_type* takes a text (``String`` or ``AnyURI``)."""
    return any(
        isinstance(m, BuiltinType) and m.name in ("String", "AnyURI") for m in _members(value_type)
    )


def _write_literal(literal: ProfileLiteral, prop: ExtensionProperty, profiles: _Spelling) -> str:
    """A profile literal as its name where nothing else *prop* takes reads a name: no text, no
    date and time, no standard enumeration, and one literal of that name; else in full,
    ``<prefix>/<Package.Enumeration.Literal>`` (S3)."""
    members = _members(prop.value_type)
    named = [
        m for m in members if isinstance(m, ProfileEnumerationValue) and literal.name in m.literals
    ]
    reads_names = any(
        isinstance(m, EnumerationValue)
        or (isinstance(m, BuiltinType) and m.name in ("String", "AnyURI", "DateTime"))
        for m in members
    )
    if len(named) == 1 and not reads_names:
        return literal.name
    return profiles.name(str(literal))


def _literal_named(text: str, prop: ExtensionProperty, registry: SchemaRegistry) -> str | None:
    """The literal of a profile's enumeration *prop* takes that *text* spells in full, as the
    reader takes it, in its qualified form; None if it spells none."""
    if "/" not in text:
        return None
    try:
        literal = registry.literal(text)
    except ProfileError:
        return None
    admitted = any(
        isinstance(m, ProfileEnumerationValue) and m.enumeration == literal.enumeration
        for m in _members(prop.value_type)
    )
    return str(literal) if admitted else None


def _write_data(value: Any, field: _Field | None) -> Any:
    """A data value: an enum literal, a data type, or a primitive as it is."""
    if isinstance(value, dict) and "__enum__" in value:
        return _enum_literal(value)
    if isinstance(value, dict) and "uri" in value:
        return _write_data_type(value, field)
    return value


def _language_map(node: dict[str, Any]) -> dict[str | None, str] | None:
    """A `MultiLanguageString` as ``{language: text}``, or None if it cannot be one.

    It cannot when two strings share a language, or a string is no plain text.
    """
    texts: dict[str | None, str] = {}
    for single in node.get("data", {}).get("singleLanguageStrings", []):
        data = single.get("data", {})
        language, text = data.get("language"), data.get("value")
        if (
            set(data) - {"language", "value"}
            or not isinstance(text, str)
            or not isinstance(language, (str, type(None)))
            or language in texts
            or language == "class"
        ):
            return None
        texts[language] = text
    return texts


def _write_data_type(node: dict[str, Any], field: _Field | None) -> dict[Any, Any]:
    """A data type value, without ``class`` where *field* tells which data type it is."""
    data_type = _class_of_uri(node["uri"])
    if data_type is pydexpi_classes.Undefined:
        return {"class": "Undefined"}
    if data_type is pydexpi_classes.MultiLanguageString and _implicit_data_type(field, ()):
        texts = _language_map(node)
        if texts is not None:
            return texts
    fields = _fields(data_type)
    data = node.get("data", {})
    order = [name for name in _LEADING_ATTRIBUTES if name in data]
    order += [name for name in data if name not in _LEADING_ATTRIBUTES]
    attributes = {
        name: (
            [_write_data(item, fields.get(name)) for item in data[name]]
            if isinstance(data[name], list)
            else _write_data(data[name], fields.get(name))
        )
        for name in order
    }
    if data_type is not pydexpi_classes.MultiLanguageString and (
        _implicit_data_type(field, attributes.keys()) is data_type
    ):
        return attributes
    return {"class": data_type.__name__, **attributes}


def _holds_no_object(value: Any) -> bool:
    """Whether *value* is no object and holds none, so that it can be written on one line."""
    if isinstance(value, dict):
        return "id" not in value and all(_holds_no_object(item) for item in value.values())
    if isinstance(value, list):
        return all(_holds_no_object(item) for item in value)
    return True


def _flow_width(value: Any) -> int:
    """About how many characters *value* takes when written on one line."""
    if isinstance(value, dict):
        return 2 + sum(len(str(key)) + _flow_width(item) + 4 for key, item in value.items())
    if isinstance(value, list):
        return 2 + sum(_flow_width(item) + 2 for item in value)
    return len(str(value))


class _Dumper(yaml.SafeDumper):
    """Writes the notation: block style for what composes objects, flow style for the rest."""

    def ignore_aliases(self, data: Any) -> bool:
        return True


def _represent_mapping(dumper: _Dumper, data: dict[Any, Any]) -> yaml.Node:
    # An object is written on one line when it composes none; a data type value always is.
    flow = all(_holds_no_object(value) for value in data.values()) and (
        "id" not in data or _flow_width(data) <= _MAX_FLOW_WIDTH
    )
    return dumper.represent_mapping("tag:yaml.org,2002:map", data, flow_style=flow)


def _represent_sequence(dumper: _Dumper, data: list[Any]) -> yaml.Node:
    flow = _holds_no_object(data) and _flow_width(data) <= _MAX_FLOW_WIDTH
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=flow)


class _Document(dict[str, Any]):
    """The root mapping of a file, always written one key per line."""


def _represent_document(dumper: _Dumper, data: _Document) -> yaml.Node:
    return dumper.represent_mapping("tag:yaml.org,2002:map", data, flow_style=False)


_Dumper.add_representer(dict, _represent_mapping)
_Dumper.add_representer(list, _represent_sequence)
_Dumper.add_representer(_Document, _represent_document)
_Dumper.add_representer(_Timestamp, _represent_timestamp)


def _dump(document: dict[str, Any]) -> str:
    # The width keeps every line whole: a folded line moves when a value before it changes.
    return yaml.dump(
        _Document(document), Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=2**31 - 1
    )


def dump_yaml(
    model: EngineeringModel,
    metadata: DexpiXmlModelMetadata | None = None,
    *,
    schema_registry: SchemaRegistry | None = None,
) -> YamlDocuments:
    """Write a model in the YAML notation.

    The ids are written as the model holds them. A model loaded from XML holds ids pyDEXPI
    generated, which the next load of that XML would not reproduce: load it with
    `load_xml_for_yaml`, or call `mint_ids`, first.

    Parameters
    ----------
    model : EngineeringModel
        The model to write.
    metadata : DexpiXmlModelMetadata, optional
        The name and uri of the model in DEXPI XML, kept in the model file so that an XML
        document written from it carries them again. Left out by default.
    schema_registry : SchemaRegistry, optional
        The registry the model's DEXPI profiles are loaded in, whose prefixes spell them: the
        header names each profile as ``<prefix>: <model uri>``, and a class or extension
        property is written ``<prefix>/<path>``. Needed only for a model with profile
        information.

    Returns
    -------
    YamlDocuments
        The model file's text and the drawing file's.

    Raises
    ------
    pydexpi.profiles.ProfileInformationError
        If the model holds profile information and no registry holding its profiles is given.
    """
    refuse_broken_graph("The YAML notation", model)
    document = JsonSerializer().model_to_dict(model)
    profiles = None
    uris = document.pop(PROFILES_KEY, [])
    if uris:
        held = schema_registry.prefixes if schema_registry is not None else {}
        prefixes = {uri: prefix for prefix, uri in held.items()}
        if schema_registry is None or not set(uris) <= set(prefixes):
            raise ProfileInformationError(
                "The YAML notation",
                profile_information(model),
                f" It spells profiles by their prefixes: pass the schema registry that holds "
                f"{', '.join(uris)} (schema_registry=).",
            )
        profiles = _Spelling(schema_registry, prefixes)
    root = _write_object(document, profiles)
    drawing = {name: root.pop(name) for name in _DRAWING_ATTRIBUTES if name in root}
    header: dict[str, Any] = {_NOTATION_KEY: NOTATION_VERSION, JSON_VERSION_KEY: DEXPI_SPEC_VERSION}
    named = {}
    if profiles is not None:  # one profile a line, as the root keys are written
        named = {PROFILES_KEY: _Document(sorted((profiles.prefixes[uri], uri) for uri in uris))}
    if metadata is not None:
        named |= {"modelName": metadata.name, "modelUri": metadata.uri}
    return YamlDocuments(
        model=_dump({**header, **named, "model": root}),
        drawing=_dump({**header, "drawingOf": root["id"], **drawing}),
    )


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


class _Map(dict[Any, Any]):
    """A YAML mapping as read, with the line of each key."""

    line: int
    lines: dict[Any, int]


class _Seq(list[Any]):
    """A YAML sequence as read, with its line."""

    line: int


@dataclass(frozen=True)
class _Scalar:
    """A number or a boolean as read, with the text it was written as."""

    value: int | float | bool
    text: str


_BaseLoader: type[yaml.SafeLoader] = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class _Loader(_BaseLoader):
    """Reads YAML into `_Map`, `_Seq` and `_Scalar`, keeping lines and the text of numbers.

    A timestamp is read as its text: the attribute it belongs to reads it, as the JSON loader
    does. A duplicate key is an error; YAML would keep the last value and drop the others.
    """

    source = "<yaml>"


_Loader.yaml_implicit_resolvers = {
    first: [(tag, pattern) for tag, pattern in resolvers if tag != _TIMESTAMP_TAG]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def _construct_mapping(loader: _Loader, node: yaml.MappingNode) -> _Map:
    loader.flatten_mapping(node)
    mapping = _Map()
    mapping.line = node.start_mark.line + 1
    mapping.lines = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if isinstance(key, _Scalar):
            key = key.text
        line = key_node.start_mark.line + 1
        if not isinstance(key, (str, type(None))):
            raise YamlNotationError(f"{loader.source}:{line}: a key must be a name.")
        if key in mapping:
            raise YamlNotationError(
                f"{loader.source}:{line}: {key!r} is given twice in one mapping (first on line "
                f"{mapping.lines[key]})."
            )
        mapping[key] = loader.construct_object(value_node, deep=True)
        mapping.lines[key] = line
    return mapping


def _construct_sequence(loader: _Loader, node: yaml.SequenceNode) -> _Seq:
    sequence = _Seq(loader.construct_object(item, deep=True) for item in node.value)
    sequence.line = node.start_mark.line + 1
    return sequence


def _scalar_constructor(construct: Any) -> Any:
    def construct_scalar(loader: _Loader, node: yaml.ScalarNode) -> _Scalar:
        return _Scalar(construct(loader, node), node.value)

    return construct_scalar


_Loader.add_constructor("tag:yaml.org,2002:map", _construct_mapping)
_Loader.add_constructor("tag:yaml.org,2002:seq", _construct_sequence)
for _tag, _construct in (
    ("tag:yaml.org,2002:int", yaml.SafeLoader.construct_yaml_int),
    ("tag:yaml.org,2002:float", yaml.SafeLoader.construct_yaml_float),
    ("tag:yaml.org,2002:bool", yaml.SafeLoader.construct_yaml_bool),
):
    _Loader.add_constructor(_tag, _scalar_constructor(_construct))


def _suggest(name: str, candidates: Collection[str]) -> str:
    close = difflib.get_close_matches(name, candidates, n=3)
    return f" Did you mean {' or '.join(close)}?" if close else ""


class _Reader:
    """Reads one model, in one or two documents, into the JSON model."""

    def __init__(self, schema_registry: SchemaRegistry | None = None) -> None:
        self.ids: dict[str, str] = {}
        self.source = "<yaml>"
        self.schema_registry = schema_registry
        # The registry of the profiles the document names, spelled with its prefixes; while
        # there is none, why its profile spellings cannot be read.
        self.profiles: SchemaRegistry | None = None
        self.unavailable = "the document names no profile (profiles: in its header)"

    def read_profiles(self, root: _Map) -> list[str]:
        """The versioned URIs of the profiles the header names, ``profiles: {prefix: uri}``.

        A header that cannot name profiles -- a prefix that is no DEXPI name or is DEXPI's own,
        a profile named twice, one importing a profile not named -- is an error on its line.
        Whether the profiles are loaded decides at the first class or property of a profile, so
        that a document read without them fails on the line of its first extension.
        """
        if PROFILES_KEY not in root:
            return []
        node, line = root[PROFILES_KEY], root.lines[PROFILES_KEY]
        if not isinstance(node, _Map) or not node:
            raise self.fail(line, f"{PROFILES_KEY} maps each prefix to a profile's versioned URI.")
        named: dict[str, str] = {}
        for prefix, uri in node.items():
            text = self.scalar_text(uri)
            if not isinstance(prefix, str) or text is None:
                raise self.fail(node.lines[prefix], "a profile is named <prefix>: <model uri>.")
            if not _PREFIX.fullmatch(prefix) or prefix in _RESERVED_PREFIXES:
                raise self.fail(
                    node.lines[prefix],
                    f"{prefix!r} is no prefix of a profile: a name of letters, digits and _ that "
                    f"is not one of DEXPI's own ({', '.join(sorted(_RESERVED_PREFIXES))}).",
                )
            if text in named:
                raise self.fail(node.lines[prefix], f"{text} is named twice, as {named[text]} too.")
            named[text] = prefix
        held = self.schema_registry.prefixes.values() if self.schema_registry else ()
        missing = [uri for uri in named if uri not in held]
        if self.schema_registry is None:
            self.unavailable = (
                f"its profiles are not loaded: the document names {', '.join(named)} on line "
                f"{line}, and no schema registry is given to read them with (schema_registry=)"
            )
        elif missing:
            self.unavailable = (
                f"its profiles are not loaded: the document names {', '.join(missing)} on line "
                f"{line}, which the schema registry does not hold; nothing is fetched"
            )
        else:
            try:
                self.profiles = self.schema_registry._for_document(named)
            except ProfileError as error:
                raise self.fail(line, str(error)) from None
        return sorted(named)

    def profile_registry(self, name: str, line: int) -> SchemaRegistry:
        """The registry *name*, spelled as a class or property of a profile, is read through."""
        if self.profiles is None:
            raise self.fail(
                line, f"{name!r} names a class or property of a profile, and {self.unavailable}."
            )
        return self.profiles

    def fail(self, line: int | None, message: str) -> YamlNotationError:
        where = f"{self.source}:{line}" if line is not None else self.source
        return YamlNotationError(f"{where}: {message}")

    def document(self, text: str, source: str, keys: tuple[str, ...]) -> _Map:
        """Parse one file and check its root keys."""
        self.source = source
        loader = _Loader(text)
        loader.source = source
        try:
            root = loader.get_single_data()
        except yaml.YAMLError as error:
            raise YamlNotationError(f"{source}: not YAML: {error}") from error
        finally:
            loader.dispose()
        if not isinstance(root, _Map):
            raise self.fail(None, f"a mapping with the keys {', '.join(keys)} is expected.")
        for key in root:
            if key not in keys:
                raise self.fail(
                    root.lines[key],
                    f"{key!r} is no key of this file, which takes {', '.join(keys)}.",
                )
        version = self.scalar_text(root.get(_NOTATION_KEY))
        if version != str(NOTATION_VERSION):
            raise self.fail(
                root.lines.get(_NOTATION_KEY, root.line),
                f"{_NOTATION_KEY}: {NOTATION_VERSION} is expected, the version of the notation "
                f"this pyDEXPI reads; the file gives {version or 'none'}.",
            )
        dexpi_version = self.scalar_text(root.get(JSON_VERSION_KEY))
        if dexpi_version != DEXPI_SPEC_VERSION:
            raise self.fail(
                root.lines.get(JSON_VERSION_KEY, root.line),
                f"{JSON_VERSION_KEY}: {DEXPI_SPEC_VERSION} is expected; the file gives "
                f"{dexpi_version or 'none'}.",
            )
        return root

    @staticmethod
    def scalar_text(value: Any) -> str | None:
        """A scalar as text, a number as written; None for anything else."""
        if isinstance(value, _Scalar):
            return value.text
        return value if isinstance(value, str) else None

    def class_named(self, name: Any, line: int) -> type:
        if not isinstance(name, str):
            raise self.fail(line, "class must be the name of a pyDEXPI class.")
        if _is_profile_name(name):
            # A class of a profile the document names, with its prefix: Example/Profile.FlowMeter.
            try:
                return self.profile_registry(name, line).profile_class(name)
            except ProfileError as error:
                raise self.fail(line, str(error)) from None
        found = _class_names().get(name)
        if found is None:
            raise self.fail(line, f"{name!r} is no pyDEXPI class.{_suggest(name, _class_names())}")
        return found

    def object(self, node: Any, line: int) -> dict[str, Any]:
        """An object of the notation as an object of the JSON model."""
        if not isinstance(node, _Map):
            raise self.fail(line, "an object, a mapping with id and class, is expected.")
        if "class" not in node:
            raise self.fail(node.line, "the object has no class.")
        dexpi_class = self.class_named(node["class"], node.lines["class"])
        if issubclass(dexpi_class, PyDexpiDataTypeBaseModel):
            return self.data_type(node, dexpi_class)
        object_id = self.scalar_text(node.get("id"))
        if not object_id:
            raise self.fail(
                node.line,
                f"the {dexpi_class.__name__} has no id. Every object needs one, unique in the "
                f"model, which references name it by.",
            )
        if object_id in self.ids:
            raise self.fail(
                node.lines["id"], f"id {object_id!r} is already the id of {self.ids[object_id]}."
            )
        self.ids[object_id] = f"the object on {self.source}:{node.lines['id']}"
        # A profile class has its supertype's fields; the cache must not keep it alive.
        fields = _fields(fields_class(dexpi_class))
        blocks: dict[str, dict[str, Any]] = {
            "composition": {},
            "reference": {},
            "data": {},
            EXTENSIONS_KEY: {},
        }
        for name, value in node.items():
            if name in ("id", "class"):
                continue
            line = node.lines[name]
            if _is_profile_name(name):
                self.extension(dexpi_class, name, value, line, blocks[EXTENSIONS_KEY])
                continue
            field = fields.get(name) if isinstance(name, str) else None
            if field is None:
                raise self.fail(
                    line,
                    f"{dexpi_class.__name__} has no attribute {name!r}."
                    f"{_suggest(str(name), list(fields))}",
                )
            if field.category == "composition":
                blocks["composition"][name] = self.composed(value, line)
            elif field.category == "reference":
                blocks["reference"][name] = self.reference(value, line)
            else:
                blocks["data"][name] = self.data(value, field, line)
        read: dict[str, Any] = {"id": object_id, "uri": dexpi_class.uri}
        read.update({block: values for block, values in blocks.items() if values})
        return read

    def extension(
        self, dexpi_class: type, name: str, value: Any, line: int, values: dict[str, Any]
    ) -> None:
        """An extension value of an object, by its property's qualified name, into *values*."""
        try:
            prop = self.profile_registry(name, line).property(name, dexpi_class)
        except ProfileError as error:
            raise self.fail(line, str(error)) from None
        key = str(prop.identity)
        if key in values:
            raise self.fail(line, f"{prop.spelling} is given twice, spelled two ways.")
        if prop.category == "composition":
            values[key] = self.composed(value, line)
        elif prop.category == "reference":
            values[key] = self.extension_reference(value, line, self.profile_registry(name, line))
        else:
            registry = self.profile_registry(name, line)
            items = value if isinstance(value, _Seq) else [value]
            read = [self.extension_value(item, prop, registry, line) for item in items]
            values[key] = read if isinstance(value, _Seq) else read[0]

    def extension_value(
        self, value: Any, prop: ExtensionProperty, registry: SchemaRegistry, line: int
    ) -> Any:
        """One value of an extension data property as the JSON model holds it: a literal of a
        profile's enumeration spelled in full as that literal, its name where the property
        takes no text, a tagged timestamp as a date and time (S3, S4)."""
        if isinstance(value, datetime):
            return {DATETIME_KEY: str(value)}
        if isinstance(value, str):
            named = _literal_named(value, prop, registry)
            if named is not None:
                enumeration, _, literal = named.rpartition(".")
                return {"__enum__": enumeration, "name": literal}
        return self.data_value(value, _extension_field(prop.value_type), line)

    def extension_reference(self, value: Any, line: int, registry: SchemaRegistry) -> Any:
        """An extension reference as the JSON model holds it: an id, or a datum of reference
        data -- spelled ``prefix/<path>``, ``prefix/<name>`` or by its qualified name, none of
        which an id the notation writes holds -- tagged with its qualified name (X8)."""
        if isinstance(value, _Seq):
            return [self.extension_reference(item, value.line, registry) for item in value]
        text = self.reference(value, line)
        if text is None or not _is_profile_name(text):
            return text
        try:
            return {DATUM_KEY: str(registry.reference_data(text).identity)}
        except ProfileError as error:
            raise self.fail(line, str(error)) from None

    def composed(self, value: Any, line: int) -> Any:
        if value is None:
            return None
        if isinstance(value, _Seq):
            return [self.object(item, value.line) for item in value]
        return self.object(value, line)

    def reference(self, value: Any, line: int) -> Any:
        if value is None:
            return None
        if isinstance(value, _Seq):
            return [self.reference_id(item, value.line) for item in value]
        return self.reference_id(value, line)

    def reference_id(self, value: Any, line: int) -> str:
        text = self.scalar_text(value)
        if text is None:
            raise self.fail(line, "a reference is the id of an object.")
        return text

    def data(self, value: Any, field: _Field | None, line: int) -> Any:
        if isinstance(value, _Seq):
            return [self.data_value(item, field, value.line) for item in value]
        return self.data_value(value, field, line)

    def data_value(self, value: Any, field: _Field | None, line: int) -> Any:
        """A data value as the JSON model holds it."""
        if isinstance(value, _Scalar):
            # What is written as a number in an attribute that holds text is that text.
            return value.text if field is not None and field.text else value.value
        if isinstance(value, str) and field is not None and field.enums:
            return self.enum_value(value, field, line)
        if isinstance(value, _Map):
            line = value.line
            if "class" in value:
                data_type = self.class_named(value["class"], value.lines["class"])
                if not issubclass(data_type, PyDexpiDataTypeBaseModel):
                    raise self.fail(
                        line, f"{data_type.__name__} is an object, where a value is expected."
                    )
                return self.data_type(value, data_type)
            data_type = _implicit_data_type(field, value.keys())
            if data_type is pydexpi_classes.MultiLanguageString:
                return self.language_map(value)
            if data_type is None:
                admitted = ", ".join(cls.__name__ for cls in field.data_types) if field else ""
                raise self.fail(
                    line,
                    "which value this mapping is cannot be told"
                    + (f" (one of {admitted})" if admitted else "")
                    + ": write its class, as class: <name>.",
                )
            return self.data_type(value, data_type)
        if isinstance(value, _Seq):
            raise self.fail(value.line, "a list inside a list is no value.")
        return value

    def enum_value(self, text: str, field: _Field, line: int) -> dict[str, str]:
        enum_name, _, member = text.partition(".")
        enum_class = field.enums.get(enum_name)
        if enum_class is None or member not in enum_class.__members__:
            examples = ", ".join(
                f"{name}.{next(iter(cls.__members__))}"
                for name, cls in sorted(field.enums.items())[:3]
            )
            raise self.fail(
                line,
                f"{text!r} is no value of this attribute, which takes an enumeration member "
                f"written <Enumeration>.<Member>, e.g. {examples}."
                + (_suggest(member, list(enum_class.__members__)) if enum_class else ""),
            )
        return {"__enum__": enum_name, "name": member}

    def data_type(self, value: _Map, data_type: type) -> dict[str, Any]:
        if data_type is pydexpi_classes.Undefined:
            extra = [key for key in value if key != "class"]
            if extra:
                raise self.fail(value.lines[extra[0]], "Undefined has no attributes.")
            return {"uri": data_type.uri}
        fields = _fields(data_type)
        data = {}
        for name, item in value.items():
            if name == "class":
                continue
            field = fields.get(name) if isinstance(name, str) else None
            if field is None:
                raise self.fail(
                    value.lines[name],
                    f"{data_type.__name__} has no attribute {name!r}."
                    f"{_suggest(str(name), list(fields))}",
                )
            if field.category == "composition":
                data[name] = self.composed(item, value.lines[name])
            else:
                data[name] = self.data(item, field, value.lines[name])
        return {"uri": data_type.uri, "data": data}

    def language_map(self, value: _Map) -> dict[str, Any]:
        """A ``{language: text}`` mapping as a `MultiLanguageString`."""
        strings = []
        for language, text in value.items():
            data = {}
            if language is not None:
                data["language"] = language
            if isinstance(text, _Map | _Seq):
                raise self.fail(value.lines[language], "a text is expected for each language.")
            if text is not None:
                data["value"] = self.scalar_text(text) if isinstance(text, _Scalar) else text
            strings.append({"uri": pydexpi_classes.SingleLanguageString.uri, "data": data})
        return {
            "uri": pydexpi_classes.MultiLanguageString.uri,
            "data": {"singleLanguageStrings": strings},
        }


def load_yaml(
    model_text: str,
    drawing_text: str | None = None,
    *,
    strict: bool = True,
    model_source: str = "<model>",
    drawing_source: str = "<drawing>",
    schema_registry: SchemaRegistry | None = None,
) -> YamlModel:
    """Read a model written in the YAML notation.

    Parameters
    ----------
    model_text : str
        The model file's text.
    drawing_text : str, optional
        The drawing file's text. Without it the model has no drawing.
    strict : bool, optional
        As for `JsonSerializer`: whether an object that omits a mandatory DEXPI attribute is
        discarded. A strict load also raises when the loader records anything at ERROR or above,
        since that is something the file gives and the model would not hold. Default is True.
    model_source, drawing_source : str, optional
        How messages name the two files.
    schema_registry : SchemaRegistry, optional
        The `pydexpi.profiles.SchemaRegistry` the DEXPI profiles the model file names
        (``profiles: {<prefix>: <model uri>}``) are read through; each must be loaded into it.
        A class or extension property of one is spelled with the file's prefix,
        ``<prefix>/<path>``, or where unambiguous ``<prefix>/<name>``. Without it, or for a file
        that names no profile, only standard DEXPI is read, as always.

    Returns
    -------
    YamlModel
        The model, its name and uri in DEXPI XML, and what the loader recorded.

    Raises
    ------
    YamlNotationError
        If a file is not the notation -- not YAML, an attribute or a class pyDEXPI does not
        have, an object without an id, an id given twice, a duplicate key, a value that is not
        what its attribute holds --, if the drawing belongs to another model, or if a strict
        load records an error.
    """
    reader = _Reader(schema_registry)
    root = reader.document(model_text, model_source, _MODEL_KEYS)
    named = reader.read_profiles(root)
    if "model" not in root:
        raise reader.fail(root.line, "the file has no model.")
    model_node = root["model"]
    if not isinstance(model_node, _Map) or model_node.get("class") != "EngineeringModel":
        raise reader.fail(root.lines["model"], "model is an EngineeringModel, with id and class.")
    for name in _DRAWING_ATTRIBUTES:
        if name in model_node and drawing_text is not None:
            raise reader.fail(
                model_node.lines[name], f"{name} is given here and in the drawing file."
            )
    model_dict = reader.object(model_node, root.lines["model"])
    metadata = None
    for key, attribute in (("modelName", "name"), ("modelUri", "uri")):
        if key in root:
            text = reader.scalar_text(root[key])
            if text is None:
                raise reader.fail(root.lines[key], f"{key} is a text.")
            metadata = metadata or DexpiXmlModelMetadata()
            setattr(metadata, attribute, text)

    if drawing_text is not None:
        drawing = reader.document(drawing_text, drawing_source, _DRAWING_KEYS)
        drawn = reader.scalar_text(drawing.get("drawingOf"))
        if drawn != model_dict["id"]:
            raise reader.fail(
                drawing.lines.get("drawingOf", drawing.line),
                f"this drawing is of model {drawn!r}, not of {model_dict['id']!r}.",
            )
        for name in _DRAWING_ATTRIBUTES:
            if name in drawing:
                value = reader.composed(drawing[name], drawing.lines[name])
                if value is not None:
                    model_dict.setdefault("composition", {})[name] = value

    if named:
        if reader.profiles is None:  # named, and no class or property of them is used
            raise reader.fail(
                root.lines[PROFILES_KEY], f"the file names profiles, and {reader.unavailable}."
            )
        model_dict = {PROFILES_KEY: named, **model_dict}
    # The file declares DEXPI 2.0.1, checked above, so `dict_to_model` reads it as that rather
    # than as a version-less dict: no 2.0 is converted in a file that says it holds none.
    model_dict = {JSON_VERSION_KEY: DEXPI_SPEC_VERSION, **model_dict}
    # The document's registry, spelled with its prefixes: one registry for the whole load.
    serializer = JsonSerializer(strict=strict, schema_registry=reader.profiles or schema_registry)
    model = serializer.dict_to_model(model_dict)
    errors = tuple(serializer.get_loading_errors())
    failed = [entry for entry in errors if entry.level in (ErrorLevels.ERROR, ErrorLevels.CRITICAL)]
    if model is None or (strict and failed):
        listed = "\n".join(f"  {entry.level}: {entry.message}" for entry in failed)
        raise YamlNotationError(
            f"{model_source}: the model does not load as written; the loader reported:\n{listed}"
        )
    if not isinstance(model, EngineeringModel):  # pragma: no cover - checked on the notation
        raise YamlNotationError(f"{model_source}: the model is no EngineeringModel.")
    return YamlModel(model=model, metadata=metadata, errors=errors)


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def drawing_path(model_path: str | Path) -> Path:
    """The drawing file that goes with a model file.

    ``P-101.dexpi.yaml`` goes with ``P-101.drawing.dexpi.yaml``; a file named otherwise,
    ``model.yaml``, with ``model.drawing.yaml``.
    """
    path = Path(model_path)
    if path.name.endswith(MODEL_SUFFIX):
        return path.with_name(path.name[: -len(MODEL_SUFFIX)] + DRAWING_SUFFIX)
    return path.with_name(f"{path.stem}.drawing{path.suffix}")


def save_yaml(
    model: EngineeringModel,
    stem: str | Path,
    metadata: DexpiXmlModelMetadata | None = None,
    *,
    schema_registry: SchemaRegistry | None = None,
) -> tuple[Path, Path]:
    """Write a model to ``<stem>.dexpi.yaml`` and ``<stem>.drawing.dexpi.yaml``.

    Parameters
    ----------
    model : EngineeringModel
        The model to write.
    stem : str or Path
        The path of the files without their ending. A path that ends in ``.dexpi.yaml`` is
        taken without it.
    metadata : DexpiXmlModelMetadata, optional
        The name and uri of the model in DEXPI XML; see `dump_yaml`.
    schema_registry : SchemaRegistry, optional
        The registry of the model's DEXPI profiles; see `dump_yaml`.

    Returns
    -------
    tuple[Path, Path]
        The model file and the drawing file.
    """
    stem_path = Path(stem)
    if stem_path.name.endswith(MODEL_SUFFIX):
        stem_path = stem_path.with_name(stem_path.name[: -len(MODEL_SUFFIX)])
    model_file = stem_path.with_name(stem_path.name + MODEL_SUFFIX)
    drawing_file = drawing_path(model_file)
    documents = dump_yaml(model, metadata, schema_registry=schema_registry)
    model_file.parent.mkdir(parents=True, exist_ok=True)
    # Bytes, so that a line ends in a line feed on every platform.
    model_file.write_bytes(documents.model.encode("utf-8"))
    drawing_file.write_bytes(documents.drawing.encode("utf-8"))
    return model_file, drawing_file


def _read_text(path: Path) -> str:
    """The text of the file at *path*, read as UTF-8; a `YamlNotationError` when it is a
    directory or not UTF-8."""
    if path.is_dir():
        raise YamlNotationError(f"{path}: is a directory, not a file of the notation.")
    data = path.read_bytes()
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        line = data.count(b"\n", 0, error.start) + 1
        raise YamlNotationError(
            f"{path}:{line}: the file is not UTF-8 text ({error.reason} at byte {error.start})."
        ) from None


def load_yaml_file(
    path: str | Path,
    drawing: str | Path | None = None,
    *,
    strict: bool = True,
    schema_registry: SchemaRegistry | None = None,
) -> YamlModel:
    """Read a model file, and the drawing file beside it if there is one.

    Parameters
    ----------
    path : str or Path
        The model file.
    drawing : str or Path, optional
        The drawing file. By default the one `drawing_path` names, when it exists.
    strict : bool, optional
        See `load_yaml`. Default is True.
    schema_registry : SchemaRegistry, optional
        See `load_yaml`.

    Returns
    -------
    YamlModel
        See `load_yaml`.

    Raises
    ------
    YamlNotationError
        As `load_yaml` does, and if a file is a directory or not UTF-8 text.
    """
    model_file = Path(path)
    drawing_file = Path(drawing) if drawing is not None else drawing_path(model_file)
    drawing_text = None
    if drawing is not None or drawing_file.exists():
        drawing_text = _read_text(drawing_file)
    return load_yaml(
        _read_text(model_file),
        drawing_text,
        strict=strict,
        model_source=str(model_file),
        drawing_source=str(drawing_file),
        schema_registry=schema_registry,
    )


# ---------------------------------------------------------------------------
# Ids
# ---------------------------------------------------------------------------


def _composed_objects(dexpi_object: PyDexpiBaseModel) -> Iterator[PyDexpiBaseModel]:
    """The objects *dexpi_object* composes, in the order of its attributes and lists, then
    through the extension compositions of DEXPI profiles (ADR 0004, stage 4)."""
    for value in [
        *bmu.get_composition_attributes(dexpi_object, standard_fields_only=True).values(),
        *bmu.extension_attributes(dexpi_object, "composition").values(),
    ]:
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, PyDexpiBaseModel):
                yield item


def mint_ids(model: PyDexpiBaseModel, source_ids: Collection[str] = ()) -> dict[str, str]:
    """Replace the ids pyDEXPI generated in a model with ones derived from where objects sit.

    An object a file gives no id gets a random one (``id_<32 hex digits>``) on every load, so
    two loads of one file disagree on it. This gives each such object an id made of the id of
    its nearest ancestor that has a kept id, its class and a count: the second `Pipe` of
    segment ``S-1`` becomes ``S_1_Pipe2``, and a `Text` with no such ancestor ``Text245``.
    The model is walked in the order of its attributes and lists, so the same model always
    gets the same ids, and every reference follows, since references hold objects.

    Parameters
    ----------
    model : PyDexpiBaseModel
        The model, changed in place.
    source_ids : Collection[str], optional
        Ids the source document gives. An id shaped like a generated one is kept when it is
        among them: it was written by the document, not made up by the load.

    Returns
    -------
    dict[str, str]
        Each replaced id and its replacement.
    """
    return _mint(
        model,
        lambda dexpi_object: (
            not bmu.is_generated_id(dexpi_object.id) or dexpi_object.id in source_ids
        ),
    )


def _mint(
    model: PyDexpiBaseModel,
    keep: typing.Callable[[PyDexpiBaseModel], bool],
    reserved: Collection[str] = (),
) -> dict[str, str]:
    """Give every object *keep* rejects an id from its nearest kept ancestor, class and count.

    See `mint_ids`. No minted id is one of *reserved*, or the id of an object kept.
    """
    # Each object to mint, with the id of its nearest kept ancestor.
    objects: list[tuple[PyDexpiBaseModel, str | None]] = []
    kept: set[str] = set()
    # A lenient load can compose one object under two parents; it gets one id.
    visited: set[int] = set()
    stack: list[tuple[PyDexpiBaseModel, str | None]] = [(model, None)]
    while stack:
        dexpi_object, anchor = stack.pop()
        if id(dexpi_object) in visited:
            continue
        visited.add(id(dexpi_object))
        own = dexpi_object.id
        is_kept = keep(dexpi_object)
        if is_kept:
            kept.add(own)
        else:
            objects.append((dexpi_object, anchor))
        children = list(_composed_objects(dexpi_object))
        stack.extend((child, own if is_kept else anchor) for child in reversed(children))

    taken = kept | set(reserved)
    counts: dict[tuple[str | None, str], int] = {}
    replaced: dict[str, str] = {}
    for dexpi_object, anchor in objects:
        class_name = type(dexpi_object).__name__
        prefix = f"{_UNSAFE_ID_CHARACTERS.sub('_', anchor)}_" if anchor else ""
        if prefix[:1].isdigit():
            prefix = f"_{prefix}"
        count = counts.get((anchor, class_name), 0)
        while True:
            count += 1
            candidate = f"{prefix}{class_name}{count}"
            if candidate not in taken:
                break
        counts[(anchor, class_name)] = count
        taken.add(candidate)
        replaced[dexpi_object.id] = candidate
        dexpi_object.id = candidate
    return replaced


@dataclass(frozen=True)
class ReattachedId:
    """One object of a re-attachment (`reattach_ids`).

    Attributes
    ----------
    id : str
        Its id in the YAML: the one it keeps, the one minted for it, or, for a removed object,
        the one it had.
    source_id : str or None
        Its id in the document read; None for a removed object, which that document lacks.
    class_name : str
        Its class.
    tag : str or None
        Its tag (`pydexpi.toolkits.display_name.get_tag`): in the document read, or for a
        removed object in the YAML.
    previous_tag : str or None
        For an object matched by its place, its tag in the YAML, when that differs.
    """

    id: str
    source_id: str | None
    class_name: str
    tag: str | None = None
    previous_tag: str | None = None


@dataclass(frozen=True)
class IdReattachment:
    """How `reattach_ids` gave a model the ids of the YAML it was matched against.

    Attributes
    ----------
    by_tag : tuple[ReattachedId, ...]
        Objects matched by `PyDexpiDiffEngine(TagEquality())`: by tag, or for an untagged
        object by its data and its place; and the root. They keep their YAML id.
    by_place : tuple[ReattachedId, ...]
        Objects that did not match by tag, paired in order with the YAML's objects of their
        class left unmatched in the same list of a matched parent, where the two sides have as
        many -- a renamed tag, an untagged object whose data changed. They keep their YAML id;
        ``previous_tag`` says if the tag changed.
    minted : tuple[ReattachedId, ...]
        New objects, which got an id minted as `mint_ids` mints one.
    removed : tuple[ReattachedId, ...]
        Objects of the YAML that nothing in the document matched.
    """

    by_tag: tuple[ReattachedId, ...]
    by_place: tuple[ReattachedId, ...]
    minted: tuple[ReattachedId, ...]
    removed: tuple[ReattachedId, ...]


def _composition_lists(
    dexpi_object: PyDexpiBaseModel,
) -> Iterator[tuple[str, list[PyDexpiBaseModel]]]:
    """Each composition attribute of *dexpi_object* with the objects it holds, as a list: the
    standard ones, then the extension compositions of DEXPI profiles by qualified name."""
    for name, value in [
        *bmu.get_composition_attributes(dexpi_object, standard_fields_only=True).items(),
        *bmu.extension_attributes(dexpi_object, "composition").items(),
    ]:
        items = value if isinstance(value, list) else [value]
        yield name, [item for item in items if isinstance(item, PyDexpiBaseModel)]


def _tree(model: PyDexpiBaseModel) -> dict[str, PyDexpiBaseModel]:
    """Every object of the composition tree by its id, in the order `mint_ids` walks it."""
    found: dict[str, PyDexpiBaseModel] = {}
    stack = [model]
    while stack:
        dexpi_object = stack.pop()
        if dexpi_object.id in found:
            continue
        found[dexpi_object.id] = dexpi_object
        stack.extend(reversed(list(_composed_objects(dexpi_object))))
    return found


class _SameRootTagEquality(TagEquality):
    """`TagEquality`, for which the roots of the two models are always the same object.

    A CAE tool stamps the root -- ``exportDateTime``, ``originatingSystemName`` -- on every
    export. Were the roots told apart by that, the engine would match nothing within the
    composition hierarchy, and every untagged object would be paired across the whole model.
    """

    def __call__(self, object1: Any, object2: Any) -> bool:
        return isinstance(object1, EngineeringModel) or super().__call__(object1, object2)


def reattach_ids(model: EngineeringModel, previous: EngineeringModel) -> IdReattachment:
    """Give a model read back from a CAE tool the ids of the YAML it was written from.

    A CAE tool keeps tags but not the ids written into it: the XML it exports has ids of its
    own. This matches the objects of *model* to those of *previous* -- the model as last
    written in the YAML -- and gives every matched object its YAML id, so that a model that
    went through the tool unchanged is written as the same text, and a changed one changes only
    where it changed.

    Objects are matched in two steps:

    1. by `PyDexpiDiffEngine(TagEquality())`: by tag, an untagged object by its data within
       its matched parent, and an object moved to another parent by tag across the model. The
       two roots always match: a CAE tool stamps its name and the time on every export;
    2. by place: in each list of a matched parent, the objects of one class left unmatched are
       paired in order when the two sides have as many. That keeps the id of a renamed item,
       and of an untagged object whose data changed (a label's text, a symbol's position).

    Every object left unmatched is new and gets an id as `mint_ids` mints one, from its nearest
    matched ancestor, never one the YAML gives, so a removed object's id is not reused.

    Parameters
    ----------
    model : EngineeringModel
        The model read from the CAE tool's document, changed in place.
    previous : EngineeringModel
        The model read from the YAML.

    Returns
    -------
    IdReattachment
        What was matched, minted and removed.
    """
    old_objects = _tree(previous)
    new_objects = _tree(model)
    engine = PyDexpiDiffEngine(_SameRootTagEquality())
    engine.diff(previous, model)
    # The id each object of *model* takes from *previous*.
    by_tag = {new: old for old, new in engine.matches.items()}
    by_place: dict[str, str] = {}
    # The objects of *previous* that something in *model* takes the id of.
    taken = set(engine.matches)

    for new_id, new_object in new_objects.items():
        old_id = by_tag.get(new_id) or by_place.get(new_id)
        if old_id is None:
            continue
        old_lists = dict(_composition_lists(old_objects[old_id]))
        for name, new_items in _composition_lists(new_object):
            left: dict[type, tuple[list[PyDexpiBaseModel], list[PyDexpiBaseModel]]] = {}
            for item in new_items:
                if item.id not in by_tag and item.id not in by_place:
                    left.setdefault(type(item), ([], []))[1].append(item)
            for item in old_lists.get(name, []):
                if item.id not in taken and type(item) in left:
                    left[type(item)][0].append(item)
            for old_items, new_left in left.values():
                if len(old_items) == len(new_left):
                    for new_item, old_item in zip(new_left, old_items, strict=True):
                        by_place[new_item.id] = old_item.id
                        taken.add(old_item.id)

    def entry(dexpi_object: PyDexpiBaseModel, source_id: str | None) -> ReattachedId:
        return ReattachedId(
            id=dexpi_object.id,
            source_id=source_id,
            class_name=type(dexpi_object).__name__,
            tag=get_tag(dexpi_object),
        )

    kept_by_tag, kept_by_place = [], []
    for new_id, new_object in new_objects.items():
        if new_id in by_tag:
            new_object.id = by_tag[new_id]
            kept_by_tag.append(entry(new_object, new_id))
        elif new_id in by_place:
            new_object.id = by_place[new_id]
            tag, previous_tag = get_tag(new_object), get_tag(old_objects[new_object.id])
            kept_by_place.append(
                ReattachedId(
                    id=new_object.id,
                    source_id=new_id,
                    class_name=type(new_object).__name__,
                    tag=tag,
                    previous_tag=previous_tag if previous_tag != tag else None,
                )
            )
    kept = {id(new_objects[new_id]) for new_id in (*by_tag, *by_place)}
    minted = _mint(model, lambda dexpi_object: id(dexpi_object) in kept, reserved=old_objects)
    new_ids = {replacement: source for source, replacement in minted.items()}
    return IdReattachment(
        by_tag=tuple(kept_by_tag),
        by_place=tuple(kept_by_place),
        minted=tuple(
            entry(dexpi_object, new_ids[dexpi_object.id])
            for dexpi_object in _tree(model).values()
            if dexpi_object.id in new_ids
        ),
        removed=tuple(
            entry(dexpi_object, None)
            for old_id, dexpi_object in old_objects.items()
            if old_id not in taken
        ),
    )


def prepare_from_xml(
    model: EngineeringModel, xml_content: str | bytes
) -> DexpiXmlModelMetadata | None:
    """Make a model just loaded from XML ready to be written in the YAML notation.

    The ids pyDEXPI generated for the objects the document gives none are replaced by
    `mint_ids`, so that the YAML written from the same document is the same on every load, and
    the name and uri of the document's ``Model`` are read, for the XML written back from the
    YAML.

    Parameters
    ----------
    model : EngineeringModel
        The model loaded from *xml_content*, changed in place.
    xml_content : str or bytes
        The DEXPI or Proteus XML document. Bytes keep the encoding it declares.

    Returns
    -------
    DexpiXmlModelMetadata | None
        The name and uri of the document's ``Model``; None for Proteus XML, which has none.
    """
    root = (
        parse_xml_bytes(xml_content)
        if isinstance(xml_content, bytes)
        else parse_xml_string(xml_content)
    )
    mint_ids(model, xml_document_ids(root))
    return read_model_metadata(root)


def load_xml_for_yaml(
    xml_content: str | bytes,
    *,
    strict: bool = True,
    against: EngineeringModel | None = None,
    schema_registry: SchemaRegistry | None = None,
) -> YamlModel:
    """Load DEXPI or Proteus XML to be written in the YAML notation; see `prepare_from_xml`.

    Parameters
    ----------
    xml_content : str or bytes
        The document. Bytes keep the encoding it declares.
    strict : bool, optional
        As for `pydexpi.loaders.public.load_xml_with_report`. Default is True.
    against : EngineeringModel, optional
        The model as last written in the YAML, when the document is that model come back from a
        CAE tool: its objects then take the YAML's ids, by `reattach_ids`, and only new ones get
        a minted id.
    schema_registry : SchemaRegistry, optional
        The registry a DEXPI XML document's profiles are read with, as for
        `pydexpi.loaders.public.load_xml_with_report` (ADR 0004, stage 5). Default None.

    Returns
    -------
    YamlModel
        The model with its ids, the document's name and uri, what the loader recorded, and,
        given *against*, how the ids were reattached.
    """
    from pydexpi.loaders.public import load_xml_with_report

    report = load_xml_with_report(xml_content, strict=strict, schema_registry=schema_registry)
    metadata = prepare_from_xml(report.model, xml_content)
    reattachment = reattach_ids(report.model, against) if against is not None else None
    return YamlModel(
        model=report.model, metadata=metadata, errors=report.errors, reattachment=reattachment
    )


# ---------------------------------------------------------------------------
# Drawn labels
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DrawnLabel:
    """A templated label of a drawing file, as `relabel` found it.

    Attributes
    ----------
    id : str
        The id of its `Text`.
    line : int
        The line of its ``text`` in the drawing file, counted from 1.
    status : LabelStatus
        How its text compares with its template's rendering
        (`pydexpi.toolkits.label_toolkit.check_label`).
    text : str
        The text as drawn in the file that was read.
    rendered : str or None
        Its template rendered from the model file: the text a stale label is redrawn with.
        None when the template does not render.
    """

    id: str
    line: int
    status: LabelStatus
    text: str
    rendered: str | None


@dataclass(frozen=True)
class RelabelReport:
    """What `relabel` found in a drawing, and the drawing with its stale labels redrawn.

    Attributes
    ----------
    drawing : str
        The drawing file's text with every stale label drawn as its template renders it, and
        nothing else changed; the text as read when no label is stale, or when `relabel` was
        asked not to rewrite it.
    current : tuple[DrawnLabel, ...]
        The labels whose template renders their text.
    stale : tuple[DrawnLabel, ...]
        The labels redrawn in `drawing`: their template renders another text from the model
        file, and could have drawn theirs from other values, such as a tag before its rename.
    lossy : tuple[DrawnLabel, ...]
        The labels left as drawn because no values of the attributes their template shows would
        draw their text, such as ``66KL21-80`` drawn from ``PipingComponentName + "-"``:
        redrawing them would lose what the template does not say.
    lossy_stale : tuple[DrawnLabel, ...]
        Lossy labels that also show values the model file no longer gives, such as
        ``66KL21-80`` after ``66KL21`` was renamed: left as drawn too, and out of date; they
        must be redrawn by hand (``LabelStatus.LOSSY_STALE``).
    unrendered : tuple[DrawnLabel, ...]
        The labels left as drawn because their template does not render: a fragment's object did
        not resolve (``UNRESOLVED``), or the template says nothing renderable
        (``UNRENDERABLE``).
    """

    drawing: str
    current: tuple[DrawnLabel, ...] = ()
    stale: tuple[DrawnLabel, ...] = ()
    lossy: tuple[DrawnLabel, ...] = ()
    lossy_stale: tuple[DrawnLabel, ...] = ()
    unrendered: tuple[DrawnLabel, ...] = ()


#: The properties a node may be written with before its value: tags and an anchor.
_NODE_PROPERTIES = re.compile(r"(?:[!&]\S*\s+)+")


@dataclass(frozen=True)
class _TextValue:
    """Where the ``text`` of a `Text` is written in a drawing file."""

    node: yaml.ScalarNode
    column: int
    flow: bool
    #: Where the written value ends: before the line breaks a block scalar ends with.
    end: int
    #: A comment on a block scalar's header line, kept when the value is written anew.
    comment: str
    #: Whether the value has an anchor, or is an alias of one, so that writing it anew would
    #: change, or drop, what another place of the file says.
    shared: bool


def _text_values(text: str, ids: Collection[str]) -> dict[str, _TextValue]:
    """The ``text`` of each object of *ids* written in *text*, by its id.

    Composed with the pure-Python loader, whose marks count characters of *text*.
    """
    found: dict[str, _TextValue] = {}
    pending: list[yaml.Node] = [yaml.compose(text, Loader=yaml.SafeLoader)]
    while pending:
        node = pending.pop()
        if isinstance(node, yaml.SequenceNode):
            pending.extend(node.value)
        if not isinstance(node, yaml.MappingNode):
            continue
        entries = {key.value: (key, value) for key, value in node.value}
        ident, written = entries.get("id"), entries.get("text")
        if (
            ident is not None
            and written is not None
            and isinstance(ident[1], yaml.ScalarNode)
            and ident[1].value in ids
            and isinstance(written[1], yaml.ScalarNode)
        ):
            value = written[1]
            start, end, comment = value.start_mark.index, value.end_mark.index, ""
            properties = _NODE_PROPERTIES.match(text, start)
            shared = properties is not None and any(
                part.startswith("&") for part in properties.group().split()
            )
            if value.style in ("|", ">"):
                # A block scalar's span ends after its line breaks, and blank lines of `|+`.
                while end > start and text[end - 1] in " \t\r\n":
                    end -= 1
                line_end = text.find("\n", start)
                header = text[start : line_end if line_end != -1 else len(text)].rstrip("\r")
                found_comment = re.search(r"\s+#.*$", header)
                comment = found_comment.group() if found_comment else ""
            found[ident[1].value] = _TextValue(
                value, written[0].start_mark.column, bool(node.flow_style), end, comment, shared
            )
        pending.extend(value for _, value in node.value)
    return found


def _written_scalar(value: str, place: _TextValue, newline: str) -> str:
    """*value* written as the writer would write it at *place*: quoted only when it must be."""
    width = 2**31 - 1
    if place.flow:
        written = yaml.dump({"text": value}, Dumper=_Dumper, allow_unicode=True, width=width)
        scalar = written[len("{text: ") : -len("}\n")]
        if "\n" in scalar:
            # A flow scalar over several lines would have to be indented for its context.
            scalar = yaml.dump(
                value, Dumper=_Dumper, allow_unicode=True, width=width, default_style='"'
            ).rstrip("\n")
    else:
        # A scalar over several lines continues indented by the key's column, as `_dump` would.
        first, *rest = _dump({"text": value})[len("text: ") : -1].split("\n")
        scalar = "\n".join([first, *(" " * place.column + line if line else line for line in rest)])
    return (scalar + place.comment).replace("\n", newline)


def _with_texts(data: Any, texts: dict[str, str]) -> Any:
    """*data*, as read by the base loader, with the ``text`` of each object in *texts* replaced."""
    if isinstance(data, list):
        return [_with_texts(item, texts) for item in data]
    if not isinstance(data, dict):
        return data
    replaced = {key: _with_texts(value, texts) for key, value in data.items()}
    if "text" in replaced and replaced.get("id") in texts:
        replaced["text"] = texts[replaced["id"]]
    return replaced


def _rewrite_texts(text: str, values: dict[str, _TextValue], texts: dict[str, str]) -> str:
    """*text* with the ``text`` of each object in *texts* written anew, and nothing else changed."""
    newline = "\r\n" if "\r\n" in text else "\n"
    edits = sorted(
        ((values[ident].node.start_mark.index, values[ident].end, ident) for ident in texts),
        reverse=True,
    )
    for start, end, ident in edits:
        text = text[:start] + _written_scalar(texts[ident], values[ident], newline) + text[end:]
    return text


def _check_rewrite(before: str, after: str, texts: dict[str, str], source: str) -> None:
    """Raise `YamlNotationError` unless *after* reads as *before* with *texts* and nothing else
    changed: the safeguard of `relabel`."""
    base_loader = getattr(yaml, "CBaseLoader", yaml.BaseLoader)
    expected = _with_texts(yaml.load(before, Loader=base_loader), texts)
    try:
        read = yaml.load(after, Loader=base_loader)
    except yaml.YAMLError as error:
        raise YamlNotationError(
            f"{source}: the labels could not be redrawn: the drawing would not read as YAML "
            f"({error}). Nothing was written."
        ) from None
    if read != expected:
        raise YamlNotationError(
            f"{source}: the labels could not be redrawn without changing more of the file. "
            "Nothing was written."
        )


def relabel(
    model_text: str,
    drawing_text: str,
    *,
    strict: bool = True,
    model_source: str = "<model>",
    drawing_source: str = "<drawing>",
    rewrite: bool = True,
) -> RelabelReport:
    """Redraw the stale labels of a drawing from its model, in the drawing file's text.

    A drawn label is a `Text` whose ``text`` was drawn from the attributes its ``template``
    shows. Renaming a tag in the model file leaves the label as it was drawn. This renders every
    templated `Text` of the drawing from the model
    (`pydexpi.toolkits.label_toolkit.check_label`) and writes the rendering in place of the
    ``text`` of each stale one. Only those values change: every other byte of the drawing, its
    order, spelling and comments, stays as read, so a drawing with no stale label comes back as
    the same text.

    A label whose template could not have drawn its text -- it shows more than the template
    says -- is left as drawn and reported as lossy, or as lossy and stale when it no longer
    shows the values its template renders now; one whose template does not render, as
    unrendered. None of these is an error.

    The model file is read with the standard classes only: one that names a DEXPI profile, or
    spells a class or property of one, is refused (`load_yaml`), and so is a model holding
    profile information
    (`pydexpi.profiles.ProfileInformationError`), whose labels relabelling cannot render yet
    (ADR 0004).

    Parameters
    ----------
    model_text, drawing_text : str
        The model file's text and the drawing file's.
    strict : bool, optional
        See `load_yaml`. Default is True.
    model_source, drawing_source : str, optional
        How messages name the two files.
    rewrite : bool, optional
        Whether to redraw the stale labels in the drawing's text. False only compares, for a
        check: the report's `drawing` is then the text as read. Default is True.

    Returns
    -------
    RelabelReport
        The drawing's new text, and each templated label with how it compared.

    Raises
    ------
    YamlNotationError
        If the two texts do not load (`load_yaml`), if a stale label's text is an anchor or an
        alias, which cannot be written anew without changing what another place of the file
        says, or if the drawing could not be rewritten in place without changing more than the
        labels.
    pydexpi.profiles.ProfileInformationError
        If the model holds profile information.
    """
    loaded = load_yaml(
        model_text,
        drawing_text,
        strict=strict,
        model_source=model_source,
        drawing_source=drawing_source,
    )
    refuse_profile_information("Relabelling a drawing", loaded.model)
    checks = check_labels(loaded.model)
    values = _text_values(drawing_text, {check.text.id for check in checks})
    found: dict[LabelStatus, list[DrawnLabel]] = {status: [] for status in LabelStatus}
    for check in checks:
        value = values.get(check.text.id)
        if value is None:  # pragma: no cover - every Text of the drawing is read from it
            raise YamlNotationError(f"{drawing_source}: {check.text.id} has no text written.")
        found[check.status].append(
            DrawnLabel(
                id=check.text.id,
                line=value.node.start_mark.line + 1,
                status=check.status,
                text=check.text.text,
                rendered=check.rendered,
            )
        )
    drawing = drawing_text
    texts = {label.id: label.rendered for label in found[LabelStatus.STALE]}
    if rewrite and texts:
        for label in found[LabelStatus.STALE]:
            if values[label.id].shared:
                raise YamlNotationError(
                    f"{drawing_source}:{label.line}: the text of {label.id} is an anchor or an "
                    "alias (&, *), which relabelling cannot write anew without changing what "
                    "another place of the file says. Write the text out, then relabel."
                )
        drawing = _rewrite_texts(drawing_text, values, texts)
        _check_rewrite(drawing_text, drawing, texts, drawing_source)
    return RelabelReport(
        drawing=drawing,
        current=tuple(found[LabelStatus.CURRENT]),
        stale=tuple(found[LabelStatus.STALE]),
        lossy=tuple(found[LabelStatus.LOSSY]),
        lossy_stale=tuple(found[LabelStatus.LOSSY_STALE]),
        unrendered=tuple(found[LabelStatus.UNRESOLVED] + found[LabelStatus.UNRENDERABLE]),
    )


def relabel_file(
    path: str | Path,
    drawing: str | Path | None = None,
    *,
    write: bool = True,
    strict: bool = True,
) -> RelabelReport:
    """`relabel` a model file's drawing file, and write it back when a label was stale.

    Parameters
    ----------
    path : str or Path
        The model file.
    drawing : str or Path, optional
        The drawing file. By default the one `drawing_path` names.
    write : bool, optional
        Whether to write the drawing file when a label was stale. False only reports, for a
        check, and does not even build the redrawn text (``relabel(..., rewrite=False)``). The
        file is never written when no label was stale, so it stays byte for byte as it was.
        Default is True.
    strict : bool, optional
        See `load_yaml`. Default is True.

    Returns
    -------
    RelabelReport
        See `relabel`.

    Raises
    ------
    YamlNotationError
        As `relabel` does, and if a file is a directory or not UTF-8 text.
    """
    model_file = Path(path)
    drawing_file = Path(drawing) if drawing is not None else drawing_path(model_file)
    drawing_text = _read_text(drawing_file)
    report = relabel(
        _read_text(model_file),
        drawing_text,
        strict=strict,
        model_source=str(model_file),
        drawing_source=str(drawing_file),
        rewrite=write,
    )
    if write and report.drawing != drawing_text:
        drawing_file.write_bytes(report.drawing.encode("utf-8"))
    return report
