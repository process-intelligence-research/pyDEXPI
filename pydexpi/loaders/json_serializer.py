"""Implementation of the tree-reference loading framework for JSON serialization.

Provides `JsonSerializer` as main entry point for JSON serialization and deserialization of pyDEXPI
models."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Collection
from datetime import datetime
from enum import Enum, StrEnum
from typing import TYPE_CHECKING, Any, Literal

import pydexpi.toolkits.base_model_utils as bmt
from pydexpi import pydexpi_classes
from pydexpi.attribution import stamp_exported_model
from pydexpi.loaders.compat.dexpi_2_0_to_2_0_1 import (
    JSON_VERSION_KEY,
    upgrade_json_document,
    upgrade_json_value,
)
from pydexpi.loaders.conversion import KEEPS_ITS_IDS
from pydexpi.loaders.error_registry import ErrorLevels, ErrorRegistry, SourceLocation
from pydexpi.loaders.field_types import number_fields
from pydexpi.loaders.source_location import describe_json_value, join_json_pointer
from pydexpi.loaders.tree_ref_base.exporter import (
    SerializerDataFieldType,
    TreeReferenceExporter,
    _canonical_sort_key,
)
from pydexpi.loaders.tree_ref_base.loader import DeserializerDataFieldType, UnreadStructure
from pydexpi.loaders.tree_ref_base.utility_base import AbstractTreeReferenceSerializer
from pydexpi.profiles.classes import fields_class
from pydexpi.profiles.documents import (
    EXTENSIONS_KEY,
    PROFILES_KEY,
    holds_profile_spellings,
    read_extensions,
    set_extensions,
    write_profile_information,
)
from pydexpi.profiles.errors import ProfileError
from pydexpi.profiles.guard import profile_information, refuse_broken_graph
from pydexpi.profiles.identity import QualifiedName
from pydexpi.profiles.value_types import BuiltinType, ProfileDatum, ProfileLiteral, UnionValue
from pydexpi.pydexpi_classes import (
    PyDexpiBaseModel,
    PyDexpiDataTypeBaseModel,
)
from pydexpi.pydexpi_classes._spec_info import DEXPI_SPEC_VERSION
from pydexpi.toolkits.base_model_utils import (
    get_data_attributes,
)

if TYPE_CHECKING:
    from pydexpi.profiles.registry import SchemaRegistry
    from pydexpi.profiles.schema import ExtensionProperty
    from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel


#: The key of a tagged date and time in an extension block (S4): ``{"__datetime__": <ISO 8601>}``.
DATETIME_KEY = "__datetime__"


def _only_datetime(value_type: Any) -> bool:
    """Whether a value of an extension property of *value_type* may be a date and time, and no
    member takes a text: an untagged string is then a date and time."""
    members = value_type.members if isinstance(value_type, UnionValue) else (value_type,)
    return BuiltinType("DateTime") in members and not (
        {BuiltinType("String"), BuiltinType("AnyURI")} & set(members)
    )


#: How JSON may spell a number that is not finite, for `JsonSerializer`'s ``non_finite``.
NonFiniteSpelling = Literal["constants", "strings"]

#: The strings `non_finite_token` writes: what a number that is not finite is in a JSON document.
NON_FINITE_TOKENS = frozenset({"NaN", "Infinity", "-Infinity"})

#: The three blocks of a pyDEXPI JSON object, each a JSON object of attribute names.
_BLOCKS = ("composition", "reference", "data")

#: The two blocks whose values the format types: what one value is -- an object composed, the
#: id of an object referred to -- and how a message names it. An attribute holds one such
#: value, a list of them, or ``null``.
_BLOCK_VALUES: tuple[tuple[str, type, str], ...] = (
    ("composition", dict, "an object"),
    ("reference", str, "the id of an object, a string,"),
)

#: What the ``uri`` of a pyDEXPI JSON object looks like, for a message about one that is not:
#: the namespace every generated class declares, read off one of them.
_CLASS_URI_PATTERN = f"{pydexpi_classes.EngineeringModel.uri.rsplit('/', 1)[0]}/<Class>"


def non_finite_token(value: float) -> str:
    """Return the JSON string that stands for a float that is not finite.

    JSON has no number for a NaN or an infinity. ``"NaN"``, ``"Infinity"`` and ``"-Infinity"``
    are the names JavaScript gives them and the ones pydantic writes with
    ``ser_json_inf_nan="strings"``, and a ``float`` field reads each back as the number, so a
    value written this way is valid JSON and loses nothing.

    Parameters
    ----------
    value : float
        A NaN or an infinity. A finite float has no token; the caller checks first.

    Returns
    -------
    str
        ``"NaN"``, ``"Infinity"`` or ``"-Infinity"``.
    """
    if math.isnan(value):
        return "NaN"
    return "Infinity" if value > 0 else "-Infinity"


def _as_written(part: Any) -> str:
    """A part of a decoded document as JSON text, for the entry that reports it.

    What `json.loads` returns is always written back. A dict handed to `dict_to_model` can
    hold anything, and reporting a part must not be what fails the load, so a value JSON has
    no form for is written as its ``repr``.
    """
    return json.dumps(part, ensure_ascii=False, default=repr)


def _enum_problem(value: Any) -> str | None:
    """Why *value*, a data value of a pyDEXPI JSON object, is no member of a pyDEXPI enumeration
    although it is written as one -- ``{"__enum__": <Enumeration>, "name": <MEMBER>}`` -- or None.

    None for every other value: a primitive, a data type (``"uri"``, read as its own element),
    and a member pyDEXPI has. A list is checked entry by entry.
    """
    if isinstance(value, list):
        return next((problem for item in value if (problem := _enum_problem(item))), None)
    if not isinstance(value, dict) or "uri" in value or "__enum__" not in value:
        return None
    enum_name, member = value["__enum__"], value.get("name")
    enum_class = getattr(pydexpi_classes, enum_name, None) if isinstance(enum_name, str) else None
    if not (isinstance(enum_class, type) and issubclass(enum_class, Enum)):
        return f"pyDEXPI has no enumeration {enum_name!r}"
    if not isinstance(member, str) or member not in enum_class.__members__:
        return f"{enum_name} has no member {member!r}"
    return None


class JsonDeserializationElement:
    """JSON implementation of the DeserializationElement protocol.

    Decoded JSON is untyped, so a document can give anything anywhere: a string where an
    object's ``composition`` block goes, a number in a list of objects, no ``uri``. What the
    loader reads while it builds its element tree -- the id, the class, the compositions and
    the references -- is read without raising over that: no tolerant path is reachable there,
    so raising took the whole document down with an exception the loader does not name. Each
    of those methods reads what is as the format expects and leaves the rest out, and
    `get_unread_structure` and `get_class_problem` name what was left out, for the loader to
    register (`StructureReportingElement`).

    `get_data_attributes` leaves out a data attribute holding an enumeration value pyDEXPI has
    no member for -- an enumeration it does not have, or a literal its enumeration lacks -- and
    `get_unread_structure` names it, so that only that attribute is lost. It raised, and the
    loader lost every data attribute of the object with it.
    """

    def __init__(
        self,
        data: dict[str, Any],
        pointer: str = "",
        schema_registry: SchemaRegistry | None = None,
    ) -> None:
        """Initialize a new JsonDeserializationElement with the given data dictionary.

        Parameters
        ----------
        data : dict[str, Any]
            The decoded JSON object this element wraps. Anything else is read as an object
            that holds nothing and names no class, and reported as such.
        pointer : str, optional
            JSON Pointer (RFC 6901) locating this element within the document it came from. The
            empty string denotes the root of the document, by default ""
        schema_registry : SchemaRegistry | None, optional
            The `pydexpi.profiles.SchemaRegistry` the ``uri`` of an object is resolved through,
            so that a class of a loaded profile is found by its qualified name. The elements of
            what this one composes inherit it. None, the default, knows the standard classes.
        """
        self.data = data
        self.pointer = pointer
        self.schema_registry = schema_registry

    def _block(self, name: str) -> dict[str, Any]:
        """One of the object's blocks when it is a JSON object, else an empty one."""
        block = self.data.get(name) if isinstance(self.data, dict) else None
        return block if isinstance(block, dict) else {}

    def _dexpi_type(self) -> type | None:
        """The pyDEXPI class this element's ``uri`` names, or None when it names none."""
        uri = self.data.get("uri") if isinstance(self.data, dict) else None
        if not isinstance(uri, str):
            return None
        if self.schema_registry is not None:
            return self.schema_registry._resolve_class(uri)
        try:
            return bmt.get_dexpi_class_from_uri(uri)
        except AttributeError:
            return None

    def get_source_location(self) -> SourceLocation:
        """Return where this element sits in the JSON document it was parsed from.

        Returns
        -------
        SourceLocation
            The DEXPI class name and the JSON Pointer of this element. Line and column are always
            None, since decoding JSON discards the positions of the values it produces.
        """
        # An element that names no class still reports its pointer.
        return SourceLocation(element=self.get_dexpi_class() or None, xpath=self.pointer or "/")

    def get_id(self) -> str | None:
        """Return the unique identifier of the element, as the document gives it.

        An id that is no string is returned as it is: validation refuses the object over it,
        naming it, as it does for any other value its class cannot hold.
        """
        return self.data.get("id") if isinstance(self.data, dict) else None

    def get_dexpi_class(self) -> str:
        """Return the name of the pyDEXPI class this element's URI names.

        Returns
        -------
        str
            The class name, or an empty string when the element names no pyDEXPI class: it has
            no ``uri``, or one that is no pyDEXPI class URI. `get_class_problem` says which.
        """
        dexpi_type = self._dexpi_type()
        if dexpi_type is None:
            return ""
        if self.schema_registry is not None:
            return self.schema_registry._class_token(dexpi_type)
        return dexpi_type.__name__

    def get_class_problem(self) -> str | None:
        """Return why this element names no pyDEXPI class, or None when it names one.

        Phrased to follow the name of the object. ``None`` used to be looked up like a URI and
        matched the first name pyDEXPI exports that declares none, so an object without its
        class was reported as an unknown class ``AreaUnit``.
        """
        if self._dexpi_type() is not None:
            return None
        if not isinstance(self.data, dict):
            return f"it is {describe_json_value(self.data)}, where a JSON object is expected"
        expected = f'the URI of a pyDEXPI class is expected ("{_CLASS_URI_PATTERN}")'
        if "uri" not in self.data:
            return f'it has no "uri", where {expected}'
        uri = self.data["uri"]
        if isinstance(uri, str) and "#" in uri:
            return (
                f'its "uri" is {json.dumps(uri, ensure_ascii=False)}, which is not the URI of a '
                f"pyDEXPI class, nor the qualified name of a class of a profile the document "
                f'names in its "{PROFILES_KEY}" and the schema registry holds; a profile is '
                f"loaded explicitly, never fetched"
            )
        if isinstance(uri, str):
            return (
                f'its "uri" is {json.dumps(uri, ensure_ascii=False)}, which is not the URI of a '
                f'pyDEXPI class ("{_CLASS_URI_PATTERN}")'
            )
        return f'its "uri" is {describe_json_value(uri)}, where {expected}'

    def get_unread_structure(self) -> list[UnreadStructure]:
        """Return the parts of this object that are not what a pyDEXPI JSON object holds there.

        These are the parts the other methods leave out: a ``composition``, ``reference`` or
        ``data`` block that is no JSON object, a composed value that is no object, and a
        reference target that is no string. ``null`` stands for "nothing" in each place and
        is not reported, except inside a list, where every entry is an object or an id.

        Returns
        -------
        list[UnreadStructure]
            One entry per part, in document order, each with the part as the document gives
            it.
        """
        data = self.data
        if not isinstance(data, dict):
            kind = describe_json_value(data)
            return [self._unread(f"is {kind}, where a JSON object is expected", data)]
        unread: list[UnreadStructure] = []
        for name in _BLOCKS:
            block = data.get(name)
            if block is not None and not isinstance(block, dict):
                unread.append(
                    self._unread(
                        f'has a "{name}" block that is {describe_json_value(block)}, where a '
                        f"JSON object is expected",
                        block,
                        name,
                    )
                )
        if EXTENSIONS_KEY in data and self.schema_registry is None:
            unread.append(
                self._unread(
                    f'has an "{EXTENSIONS_KEY}" block, and the document names no profile the '
                    f'schema registry holds in its "{PROFILES_KEY}"',
                    data[EXTENSIONS_KEY],
                    EXTENSIONS_KEY,
                )
            )
        # This runs for every object of every document, nearly always to find nothing, so
        # the loops below test and move on; a message is only put together for a part found.
        for name, expected_type, expected in _BLOCK_VALUES:
            block = data.get(name)
            if not isinstance(block, dict):
                continue
            for attribute, value in block.items():
                if value is None or isinstance(value, expected_type):
                    continue
                if not isinstance(value, list):
                    unread.append(self._unread_value(name, attribute, None, value, expected))
                    continue
                for index, item in enumerate(value):
                    if not isinstance(item, expected_type):
                        unread.append(self._unread_value(name, attribute, index, item, expected))
        data_block = data.get("data")
        if isinstance(data_block, dict):
            for attribute, value in data_block.items():
                if isinstance(value, (dict, list)) and _enum_problem(value) is not None:
                    unread.extend(self._unread_enum_values(attribute, value))
        return unread

    def _unread_enum_values(self, attribute: str, value: Any) -> list[UnreadStructure]:
        """An `UnreadStructure` for each enumeration value of the data *attribute* that names no
        member pyDEXPI has (`_enum_problem`). `get_data_attributes` leaves the attribute out: a
        list is left out whole, rather than read shorter than it is."""
        if not isinstance(value, list):
            problem = _enum_problem(value)
            return [
                self._unread(
                    f'has {_as_written(value)} as its data "{attribute}", which names no member '
                    f"of a pyDEXPI enumeration ({problem})",
                    value,
                    "data",
                    attribute,
                )
            ]
        return [
            self._unread(
                f'has {_as_written(item)} as entry {index} of its data "{attribute}", which names '
                f"no member of a pyDEXPI enumeration ({problem}); the attribute is not read, "
                f"its other entries included",
                item,
                "data",
                attribute,
                index,
            )
            for index, item in enumerate(value)
            if (problem := _enum_problem(item)) is not None
        ]

    def _unread_value(
        self, block: str, attribute: str, index: int | None, value: Any, expected: str
    ) -> UnreadStructure:
        """An `UnreadStructure` for a value of *attribute* in *block* that is not *expected*."""
        which = f'its {block} "{attribute}"'
        tokens: tuple[str | int, ...] = (block, attribute)
        if index is not None:
            which = f"entry {index} of {which}"
            tokens = (*tokens, index)
        return self._unread(
            f"has {describe_json_value(value)} as {which}, where {expected} is expected",
            value,
            *tokens,
        )

    def _unread(self, what: str, part: Any, *tokens: str | int) -> UnreadStructure:
        """An `UnreadStructure` for *part*, found at *tokens* below this element."""
        return UnreadStructure(
            what=what,
            location=SourceLocation(
                element=self.get_dexpi_class() or None,
                xpath=join_json_pointer(self.pointer, *tokens) or "/",
            ),
            content=_as_written(part),
        )

    def get_composition_attributes(
        self,
    ) -> dict[str, JsonDeserializationElement | list[JsonDeserializationElement] | None]:
        """Return all compositional attributes keyed by pyDEXPI field name.

        A composed value that is no JSON object is left out: of a list, the entry; of a single
        value, the attribute. `get_unread_structure` names each.
        """
        comp_attributes: dict[
            str, JsonDeserializationElement | list[JsonDeserializationElement] | None
        ] = {}
        for attr_name, attr_val in self._block("composition").items():
            attr_pointer = join_json_pointer(self.pointer, "composition", attr_name)
            if attr_val is None:
                comp_attributes[attr_name] = None
            elif isinstance(attr_val, list):
                comp_attributes[attr_name] = [
                    JsonDeserializationElement(
                        item, join_json_pointer(attr_pointer, index), self.schema_registry
                    )
                    for index, item in enumerate(attr_val)
                    if isinstance(item, dict)
                ]
            elif isinstance(attr_val, dict):
                comp_attributes[attr_name] = JsonDeserializationElement(
                    attr_val, attr_pointer, self.schema_registry
                )
        return comp_attributes

    def get_extension_compositions(
        self,
    ) -> dict[str, JsonDeserializationElement | list[JsonDeserializationElement]]:
        """The objects the extension compositions of this object hold, keyed as its
        ``"extensions"`` block keys them (stage 4, S2): built with the rest of the document, in
        its one id space. Only with a schema registry, and only for a name it reads as a
        composition property of the object's class; everything else in the block is read after
        the load, and reported there."""
        dexpi_type = self._dexpi_type() if self.schema_registry is not None else None
        found: dict[str, JsonDeserializationElement | list[JsonDeserializationElement]] = {}
        if dexpi_type is None:
            return found
        for name, value in self._block(EXTENSIONS_KEY).items():
            try:
                prop = self.schema_registry.property(name, dexpi_type)  # type: ignore[union-attr]
            except ProfileError:
                continue
            if prop.category != "composition":
                continue
            pointer = join_json_pointer(self.pointer, EXTENSIONS_KEY, name)
            if isinstance(value, list):
                found[name] = [
                    JsonDeserializationElement(
                        item, join_json_pointer(pointer, index), self.schema_registry
                    )
                    for index, item in enumerate(value)
                    if isinstance(item, dict)
                ]
            elif isinstance(value, dict):
                found[name] = JsonDeserializationElement(value, pointer, self.schema_registry)
        return found

    def get_reference_attributes(self) -> dict[str, str | list[str] | None]:
        """Return all reference attributes keyed by pyDEXPI field name.

        A target that is no string names no object, and is left out: of a list, the entry; of
        a single reference, the attribute. `get_unread_structure` names each.
        """
        references: dict[str, str | list[str] | None] = {}
        for attr_name, attr_val in self._block("reference").items():
            if attr_val is None or isinstance(attr_val, str):
                references[attr_name] = attr_val
            elif isinstance(attr_val, list):
                references[attr_name] = [target for target in attr_val if isinstance(target, str)]
        return references

    def get_data_attributes(
        self,
    ) -> dict[str, DeserializerDataFieldType | list[DeserializerDataFieldType] | None]:
        """Return all data attributes keyed by pyDEXPI field name.

        A number that is not finite is a string in a JSON document, ``"NaN"``, ``"Infinity"``
        or ``"-Infinity"`` (`non_finite_token`), and is returned as the float it stands for
        when the field it sits in holds numbers (`number_fields`). Validation reads the string
        the same way, so a model is built alike either way; a reader that builds no model --
        ``FormatConverter``, behind ``pydexpi convert --fast`` -- has only what this returns,
        and wrote such a number to DEXPI XML as a ``<String>``.
        """
        data_attributes: dict[
            str, DeserializerDataFieldType | list[DeserializerDataFieldType] | None
        ] = {}
        for attr_name, data_val in self._block("data").items():
            attr_pointer = join_json_pointer(self.pointer, "data", attr_name)
            if isinstance(data_val, (dict, list)) and _enum_problem(data_val) is not None:
                # Left out, this attribute only; `get_unread_structure` names the value.
                continue
            if data_val is None:
                data_attributes[attr_name] = None
            elif isinstance(data_val, list):
                data_attributes[attr_name] = [
                    self._unpack_data_attribute(
                        item, join_json_pointer(attr_pointer, index), attr_name
                    )
                    for index, item in enumerate(data_val)
                ]
            else:
                data_attributes[attr_name] = self._unpack_data_attribute(
                    data_val, attr_pointer, attr_name
                )
        return data_attributes

    def _unpack_data_attribute(
        self,
        raw_data_attribute: dict | str | int | float | bool | None,
        pointer: str = "",
        attribute_name: str | None = None,
    ) -> DeserializerDataFieldType | None:
        """Decode a data attribute.

        A data attribute is either a nested DeserializationElement, which corresponds to a
        pyDEXPI data type or undefined class, or a primitive DataFieldType. If it is a
        DeserializationElement, return it as a deserialization element. If it is a primitive,
        return as is -- except the token of a number that is not finite in a field
        *attribute_name* that holds numbers, which is returned as that number."""
        if isinstance(raw_data_attribute, dict) and "uri" in raw_data_attribute:
            # This is PyDexpiDataTypeBaseModel or Undefined, return as a deserialization element
            # for compositional pass
            return JsonDeserializationElement(raw_data_attribute, pointer, self.schema_registry)
        elif isinstance(raw_data_attribute, dict) and "__enum__" in raw_data_attribute:
            # This is an enum, decode it back to the enum value
            enum_class_name = raw_data_attribute["__enum__"]
            enum_value_name = raw_data_attribute["name"]
            # Enum classes are resolved from pydexpi_classes.
            enum_class = getattr(pydexpi_classes, enum_class_name)
            return enum_class[enum_value_name]
        elif (
            isinstance(raw_data_attribute, str)
            and raw_data_attribute in NON_FINITE_TOKENS
            and self._holds_numbers(attribute_name)
        ):
            return float(raw_data_attribute)
        else:
            # This is a primitive DataFieldType, return as is
            return raw_data_attribute

    def _holds_numbers(self, attribute_name: str | None) -> bool:
        """Whether *attribute_name* of this element's class holds a float and never a string."""
        dexpi_type = self._dexpi_type()
        if dexpi_type is None:
            return False
        # A profile class has its supertype's fields; the cache must not keep it alive.
        return attribute_name in number_fields(fields_class(dexpi_type))

    @classmethod
    def load_from_string(cls, data: str) -> JsonDeserializationElement:
        """Create a deserialization element from a suitable string serialization.

        Raises
        ------
        json.JSONDecodeError
            If the data is not JSON. Like the well-formedness error of an XML document, this is
            raised rather than registered: it is a ``ValueError``, and this runs before a
            loader and its error registry exist. A document that *is* JSON, whatever it holds,
            is read without raising.
        """
        data_dict = json.loads(data)
        return cls(data_dict)

    @classmethod
    def load_from_dict(cls, data_dict: dict[str, Any]) -> JsonDeserializationElement:
        """Create a DeserializationElement directly from a dictionary."""
        return cls(data_dict)


class JsonSerializationElement:
    """JSON implementation of the SerializationElement protocol.

    Attributes
    ----------
    data_dict : dict
        The internal dictionary representation of the element, which will be serialized to JSON.
    indent : int or None
        The number of spaces to use for indentation in the JSON output. If None, the most compact
        representation will be used. Default is 4.
    explicit : bool
        Whether to include empty fields in the output. If False, fields with None or empty list
        values will be omitted from the output. Default is False.
    declare_version : bool
        Whether a document written by `export_to_string` declares the DEXPI version of the
        classes, as a root ``"dexpiVersion"`` key. Default is True.
    non_finite : {"strings", "constants"}
        How a NaN or an infinity is written; see `JsonSerializer`. Default is "strings"."""

    def __init__(
        self,
        indent: int | None = 4,
        explicit: bool = False,
        declare_version: bool = True,
        non_finite: NonFiniteSpelling = "strings",
    ) -> None:
        """Initialize a new JsonSerializationElement with an empty data dictionary."""
        self.data_dict = {}
        self.indent = indent
        self.explicit = explicit
        self.declare_version = declare_version
        self.non_finite = non_finite

    def set_id(self, id: str | None) -> None:
        """Set the unique identifier of the element."""
        if id is not None:
            self.data_dict["id"] = id

    def set_dexpi_class(
        self,
        base_class: Literal["PyDexpiBaseModel", "PyDexpiDataTypeBaseModel", "Undefined"],
        class_name: str,
        class_uri: str,
    ) -> None:
        """Set the class name of the element, encoded in the JSON as a URI."""
        self.data_dict["uri"] = class_uri

    def set_comp_attributes(
        self,
        attributes: dict[
            str,
            JsonSerializationElement | list[JsonSerializationElement] | None,
        ],
    ) -> None:
        """Set compositional attributes of the element in bulk."""
        composition_data: dict[str, Any] = {}
        for attribute_name, attribute_value in attributes.items():
            if attribute_value is None:
                if self.explicit:
                    composition_data[attribute_name] = None
                continue
            elif isinstance(attribute_value, list):
                if len(attribute_value) == 0 and not self.explicit:
                    continue
                composition_data[attribute_name] = [attr.data_dict for attr in attribute_value]
            else:
                composition_data[attribute_name] = attribute_value.data_dict

        if composition_data or self.explicit:
            self.data_dict["composition"] = composition_data
        else:
            self.data_dict.pop("composition", None)

    def set_reference_pointers(
        self,
        attributes: dict[str, str | list[str] | None],
    ) -> None:
        """Set reference-pointer attributes in bulk."""
        reference_dict: dict[str, str | list[str] | None] = {}
        for attr_name, attr_val in attributes.items():
            if attr_val is None:
                if self.explicit:
                    reference_dict[attr_name] = None
            elif isinstance(attr_val, list):
                if len(attr_val) == 0 and not self.explicit:
                    continue
                reference_dict[attr_name] = attr_val
            else:
                reference_dict[attr_name] = attr_val

        if reference_dict or self.explicit:
            self.data_dict["reference"] = reference_dict
        else:
            self.data_dict.pop("reference", None)

    def set_data_attributes(
        self,
        attributes: dict[
            str,
            SerializerDataFieldType | list[SerializerDataFieldType] | None,
        ],
    ) -> None:
        """Set data attributes in bulk."""
        data_dict: dict[str, Any] = {}
        for attribute_name, attribute_value in attributes.items():
            if attribute_value is None:
                if self.explicit:
                    data_dict[attribute_name] = None
            elif isinstance(attribute_value, list):
                if len(attribute_value) == 0 and not self.explicit:
                    continue
                data_dict[attribute_name] = [
                    self.package_data_attribute(attr) for attr in attribute_value
                ]
            else:
                data_dict[attribute_name] = self.package_data_attribute(attribute_value)

        if data_dict or self.explicit:
            self.data_dict["data"] = data_dict
        else:
            self.data_dict.pop("data", None)

    def package_data_attribute(
        self, data_field: SerializerDataFieldType
    ) -> dict | str | int | float | bool | None:
        """Convert data field to JSON-serializable representation.

        Nested JsonSerializationElement objects are converted to dictionaries,
        enums to tagged dictionaries, datetimes to strings, and primitive values
        are passed through unchanged -- except, with ``non_finite="strings"``, a float
        that is not finite, which becomes its `non_finite_token`.
        """

        if isinstance(data_field, JsonSerializationElement):
            return data_field.data_dict
        elif isinstance(data_field, StrEnum):
            return {"__enum__": data_field.__class__.__name__, "name": data_field.name}
        elif (
            self.non_finite == "strings"
            and isinstance(data_field, float)
            and not math.isfinite(data_field)
        ):
            return non_finite_token(data_field)
        elif isinstance(data_field, (str, int, float, bool, type(None))):
            return data_field
        elif isinstance(data_field, datetime):
            return str(data_field)
        else:
            raise TypeError(f"Unsupported data type: {type(data_field)}")

    def export_to_string(self) -> str:
        """Convert the element to a JSON document.

        The document declares the DEXPI version of the classes that wrote it, as the root key
        ``"dexpiVersion"`` (`pydexpi.loaders.compat.dexpi_2_0_to_2_0_1.JSON_VERSION_KEY`), the
        JSON counterpart of a DEXPI XML document's ``<Import>`` URIs; a reader takes a document
        without it for DEXPI 2.0, which is what pyDEXPI wrote before. Only the document carries
        it: `get_dict`, which value records and `hashing.model_digest` read, does not.
        """
        document = (
            {JSON_VERSION_KEY: DEXPI_SPEC_VERSION, **self.data_dict}
            if self.declare_version
            else self.data_dict
        )
        # With "strings", the default, no float that is not finite is left to write, and one
        # that were is refused rather than written as a token no strict parser reads.
        return json.dumps(
            document,
            indent=self.indent,
            ensure_ascii=False,
            allow_nan=self.non_finite == "constants",
        )

    def get_dict(self) -> dict:
        """Return the dictionary representation of the element for JSON serialization."""
        return self.data_dict

    def _pydexpi_datatype_to_dict(self, data_type: PyDexpiDataTypeBaseModel) -> dict:
        """Convert a PyDexpiDataTypeBaseModel to a dictionary for JSON serialization."""
        data_attrs = get_data_attributes(data_type)
        data_dict = {"uri": data_type.uri}
        for attr, attr_val in data_attrs.items():
            data_dict[attr] = self.package_data_attribute(attr_val)

        return data_dict


class JsonSerializer(
    AbstractTreeReferenceSerializer[JsonDeserializationElement, JsonSerializationElement]
):
    """
    JSON implementation of the AbstractTreeReferenceSerializer for DEXPI models.

    This class provides JSON-specific implementations of the loader and serializer
    element factories, enabling serialization and deserialization of DEXPI models
    to/from JSON format.
    """

    def __init__(
        self,
        id_canonicalization: bool = False,
        indent: int | None = 4,
        explicit: bool = False,
        strict: bool = True,
        declare_version: bool = True,
        non_finite: NonFiniteSpelling = "strings",
        schema_registry: SchemaRegistry | None = None,
        omit_ids: Collection[str] = (),
    ) -> None:
        """Initialize a new JSON serializer.

        Parameters
        ----------
        id_canonicalization : bool, optional
            Whether to perform ID canonicalization for reference attributes during serialization.
            If True, list attributes will be sorted by ID. Default is False.
        indent : int, optional
            The number of spaces to use for indentation in the JSON output. Default is 4.
        explicit : bool, optional
            Whether to include null values in the JSON output. Default is False.
        strict : bool, optional
            Whether an object omitting a mandatory DEXPI attribute is discarded on load. Pass
            False to load such objects anyway, recording each omission as an error -- as for
            `DexpiXmlSerializer`. A process model loaded leniently and saved as JSON still omits
            the attribute, so reading it back needs False too. Default is True.
        declare_version : bool, optional
            Whether the documents written declare the DEXPI version, ``"dexpiVersion": "2.0.1"``.
            Only `pydexpi.hashing` turns it off, so that no hash depends on it. Default is True.
        non_finite : {"strings", "constants"}, optional
            How a NaN or an infinity the model holds is written. ``xsd:double``
            admits both, so a DEXPI document may hold one, and JSON has no number for either.
            "strings", the default, writes the JSON strings ``"NaN"`` / ``"Infinity"`` /
            ``"-Infinity"`` (`non_finite_token`), so everything this serializer writes is JSON a
            strict parser reads; diff values (`pydexpi.loaders.value_codec`) are
            spelled the same way. "constants" writes Python's bare ``NaN`` / ``Infinity`` /
            ``-Infinity``, which is what pyDEXPI wrote before and no JSON: a strict parser
            refuses the whole document. Either spelling is read back as the same number, by
            any `JsonSerializer`, because the field it is read into is a number: no generated
            class has a field that takes both a string and a float. `pydexpi.hashing` keeps
            its own serializers on "constants", so no digest depends on this default.
        schema_registry : SchemaRegistry | None, optional
            The `pydexpi.profiles.SchemaRegistry` a load reads DEXPI profiles through (ADR 0004).
            A document names the profiles it uses in its root's ``"profiles"``; each must be
            loaded into the registry, and the document is read with, bound to and checked against
            those (`pydexpi.profiles.documents`). A document naming none is read as standard
            DEXPI, as is every document without a registry. Writing does not need it: the JSON
            model spells profile information by qualified names.
        omit_ids : Collection[str], optional
            Ids not written: an object with one of them is written without an id, as a document
            that gives it none has it. A conversion through a model leaves out the ids its load
            made up (`pydexpi.loaders.conversion.made_up_ids`), so that it writes the document
            the direct conversion writes, the same on every run (#54). It excludes
            ``id_canonicalization``, and a model with DEXPI profile information is written with
            all its ids. Default is none: every id is written.

        Raises
        ------
        ValueError
            If `non_finite` is neither "constants" nor "strings", or *omit_ids* is given with
            *id_canonicalization*.
        """
        if non_finite not in ("constants", "strings"):
            raise ValueError(f'non_finite must be "constants" or "strings", got {non_finite!r}.')
        super().__init__(
            id_canonicalization=id_canonicalization,
            strict=strict,
            schema_registry=schema_registry,
            omit_ids=omit_ids,
        )
        self.schema_registry = schema_registry
        # Writes the standard fields; `write_profile_information` adds the rest. The public
        # `serializer`, used on its own, still refuses profile information (R5).
        self._writer: TreeReferenceExporter[JsonSerializationElement] = TreeReferenceExporter(
            id_canonicalization,
            self.serializer_element_factory,
            standard_fields_only=True,
            omit_ids=omit_ids,
        )
        self.indent = indent
        self.explicit = explicit
        self.declare_version = declare_version
        self.non_finite: NonFiniteSpelling = non_finite

    @property
    def file_extension(self) -> str:
        """Return file extension for JSON serialization."""
        return ".json"

    def get_loader_element_type(self) -> type[JsonDeserializationElement]:
        """Return the type of deserialization element used by this serializer.

        Returns
        -------
        type[JsonDeserializationElement]
            The JsonDeserializationElement class for creating deserialization elements.
        """
        return JsonDeserializationElement

    def prepare_document(
        self, element: JsonDeserializationElement, error_registry: ErrorRegistry
    ) -> JsonDeserializationElement | None:
        """Read a DEXPI 2.0 document as DEXPI 2.0.1, on its decoded dict, before it is built.

        The version is the root ``"dexpiVersion"``; a document without one is DEXPI 2.0, as is
        everything pyDEXPI wrote before it declared one. See
        `pydexpi.loaders.compat.dexpi_2_0_to_2_0_1`. `dict_to_model` converts a dict that is a
        whole document the same way, and a part of one by what it holds; see there.

        A document that is no JSON object -- a list, a string, ``null`` -- is refused here: it
        holds no object to build, so the load registers one CRITICAL entry carrying it and
        returns None, where it used to raise an ``AttributeError``.

        Returns
        -------
        JsonDeserializationElement | None
            *element*, converted in place; or None when the document is no JSON object, or
            when the loader is strict and the document holds something 2.0.1 cannot represent
            without copying or dropping it.
        """
        if not isinstance(element.data, dict):
            error_registry.register_error(
                f"Not loaded: the JSON document is {describe_json_value(element.data)}, where a "
                f'pyDEXPI JSON document is one JSON object: {{"uri": "{_CLASS_URI_PATTERN}", '
                f'"id": ..., "composition": {{...}}, "reference": {{...}}, "data": {{...}}}}. '
                f"What it holds is this entry's content.",
                level=ErrorLevels.CRITICAL,
                xpath="/",
                content=_as_written(element.data),
            )
            return None
        converted = upgrade_json_document(
            element.data, strict=self.loader.strict, registry=error_registry
        )
        return element if converted else None

    def _prepare_value(
        self, element: JsonDeserializationElement, error_registry: ErrorRegistry
    ) -> JsonDeserializationElement | None:
        """Read the dict `dict_to_model` is given as DEXPI 2.0.1, without changing it.

        See `pydexpi.loaders.compat.dexpi_2_0_to_2_0_1.upgrade_json_value`. A value that is no
        dict is left to the loader, which reports it as it did before.
        """
        if not isinstance(element.data, dict):
            return element
        upgraded = upgrade_json_value(
            element.data, strict=self.loader.strict, registry=error_registry
        )
        if upgraded is None:
            return None
        element.data = upgraded
        return element

    def _load_document(self, element: JsonDeserializationElement) -> EngineeringModel | None:
        """Build a document's model, with the profiles it names; see `_load`."""
        return self._load(element, self.prepare_document)  # type: ignore[return-value]

    def _load(
        self,
        element: JsonDeserializationElement,
        prepare: Callable[[Any, ErrorRegistry], Any] | None = None,
    ) -> PyDexpiBaseModel | None:
        """Build a model with the profiles its document names (ADR 0004, R8).

        A document that names profiles is refused unless the schema registry holds each. Its
        classes are then resolved through those profiles only, its extension values set through
        them, and the model bound to and checked against them: each value or constraint that
        does not fit is an ERROR, and a strict load with any returns None. A document naming
        none (no ``"profiles"``, or an empty list) is standard DEXPI: a strict load of one that
        writes extension values or classes of a profile all the same returns None too.
        """
        named = element.data.get(PROFILES_KEY) if isinstance(element.data, dict) else None
        registry = None
        if named:
            try:
                registry = self._document_registry(named)
            except (ProfileError, TypeError) as error:
                self.loader.reset()
                self.loader.error_registry.register_error(
                    message=f'Not loaded: its "{PROFILES_KEY}": {error}',
                    level=ErrorLevels.CRITICAL,
                    xpath=f"/{PROFILES_KEY}",
                )
                return None
        # The one route of the registry to the loader and the root element; what the root
        # composes inherits it.
        element.schema_registry = self.loader.schema_registry = registry
        root = self.loader.load(element, prepare=prepare)
        if root is None or not isinstance(root, PyDexpiBaseModel):
            return root
        if registry is None:
            # The loader reported each extension block and profile class as an ERROR; a strict
            # load does not return the model without them.
            if (
                self.loader.strict
                and self.loader.error_registry.get_errors()
                and holds_profile_spellings(element.data)
            ):
                self.loader.error_registry.register_error(
                    message=(
                        f"Not loaded: the document writes extension values or classes of DEXPI "
                        f'profiles, and names no profile in its "{PROFILES_KEY}" to read them '
                        f"with."
                    ),
                    level=ErrorLevels.CRITICAL,
                )
                return None
            return root

        def report(object_id: str, pointer: str, message: str) -> None:
            self.loader.error_registry.register_error(
                message=f"Object {object_id}: {message}",
                level=ErrorLevels.ERROR,
                object_id=object_id,
                xpath=pointer,
            )

        loaded = self.loader.loaded_element  # the element built, after any preparation
        failed = set_extensions(
            registry,
            self.loader.object_registry,
            read_extensions(loaded.data if loaded is not None else element.data),
            self._extension_value,
            report,
            self.loader.extension_compositions,
            self.loader.built_from,
        )
        return self.loader._checked_against_profiles(root, failed)

    @staticmethod
    def _extension_value(value: Any, prop: ExtensionProperty) -> Any:
        """A value of the extension property *prop* as the JSON model writes it, read as the
        loader reads a data value: a data type by a load of its own, an enum member by
        `JsonDeserializationElement`, a date and time from its text. ValueError where it is none.
        """
        if isinstance(value, list):
            return [JsonSerializer._extension_value(item, prop) for item in value]
        if isinstance(value, dict) and "uri" in value:
            reader = JsonSerializer()
            decoded = reader.dict_to_model(value)
            if decoded is None:
                problems = [
                    e.message
                    for e in reader.get_loading_errors()
                    if e.level in (ErrorLevels.ERROR, ErrorLevels.CRITICAL)
                ]
                raise ValueError(f"{prop.spelling}: no value can be read: {problems[0]}")
            return decoded
        if isinstance(value, dict) and "#" in str(value.get("__enum__", "")):
            if not isinstance(value.get("name"), str) or set(value) != {"__enum__", "name"}:
                raise ValueError(f"{prop.spelling}: {value!r} is no literal of an enumeration.")
            try:
                return ProfileLiteral(QualifiedName.parse(f"{value['__enum__']}.{value['name']}"))
            except ValueError:
                raise ValueError(
                    f"{prop.spelling}: {value!r} is no literal of an enumeration."
                ) from None
        if isinstance(value, datetime):  # as the YAML notation reads a tagged timestamp
            return value
        if isinstance(value, dict) and set(value) == {DATETIME_KEY}:
            try:
                return datetime.fromisoformat(value[DATETIME_KEY])
            except (TypeError, ValueError):
                raise ValueError(
                    f"{prop.spelling}: {value[DATETIME_KEY]!r} is no ISO 8601 date and time."
                ) from None
        if isinstance(value, dict) and "__enum__" in value:
            try:
                return JsonDeserializationElement(value)._unpack_data_attribute(value)
            except (AttributeError, KeyError, TypeError):
                raise ValueError(
                    f"{prop.spelling}: {value!r} is no member of a DEXPI enumeration."
                ) from None
        if isinstance(value, str) and _only_datetime(prop.value_type):
            # As stage 3 wrote one, untagged: unambiguous where no text is admitted.
            try:
                return datetime.fromisoformat(value)
            except ValueError:
                raise ValueError(
                    f"{prop.spelling}: {value!r} is no ISO 8601 date and time."
                ) from None
        return value

    def _document_registry(self, named: Any) -> SchemaRegistry:
        """The registry of a document naming the profiles *named*, under this one's prefixes."""
        if not isinstance(named, list) or not all(isinstance(uri, str) for uri in named):
            raise TypeError("a list of the versioned URIs of profiles is expected.")
        if self.schema_registry is None:
            raise ProfileError(
                f"the document names the profiles {', '.join(named)}, and no schema registry "
                f"is given to read them with (schema_registry=); nothing is fetched."
            )
        prefixes = {uri: prefix for prefix, uri in self.schema_registry.prefixes.items()}
        return self.schema_registry._for_document({uri: prefixes.get(uri, "") for uri in named})

    def serializer_element_factory(self) -> JsonSerializationElement:
        """Create and return a new JSON serialization element.

        Returns
        -------
        JsonSerializationElement
            A new instance of JsonSerializationElement.
        """
        return JsonSerializationElement(
            indent=self.indent,
            explicit=self.explicit,
            declare_version=self.declare_version,
            non_finite=self.non_finite,
        )

    def model_to_dict(
        self,
        model: PyDexpiBaseModel | PyDexpiDataTypeBaseModel,
        *,
        declare_version: bool = False,
    ) -> dict:
        """Convert a DEXPI model to a dictionary for JSON serialization.

        Accepts any pyDEXPI object, not only a whole model: a subtree, or a data
        type such as Point or PhysicalQuantity, which has a ``uri`` and ``data``
        but no ``id``. Single values are recorded this way (`pydexpi.loaders.value_codec`).

        Parameters
        ----------
        model : PyDexpiBaseModel | PyDexpiDataTypeBaseModel
            The pyDEXPI object to convert.
        declare_version : bool, optional
            Whether the dictionary declares the DEXPI version of the classes, as its first key
            ``"dexpiVersion": "2.0.1"``, where `export_to_string` declares it in a document.
            `dict_to_model` then reads it as that version, in a later pyDEXPI too: a dict
            stored without it is taken for DEXPI 2.0 when it is a whole model, and read by
            what it holds when it is a part of one. Pass True for a dict that is stored and
            read back later. Default is False: the dictionary is as before, as the value
            records and `pydexpi.hashing` read it, so no digest depends on the version.

        Returns
        -------
        dict
            A dictionary representation of the model suitable for JSON serialization.

        Profile information is written as `pydexpi.profiles.documents` describes.
        """
        data = self._write(model).get_dict()
        return {JSON_VERSION_KEY: DEXPI_SPEC_VERSION, **data} if declare_version else data

    def _write(self, model: Any) -> JsonSerializationElement:
        """The element of *model*, its profile information included.

        The one route of every JSON entry point -- the documents, `model_to_dict`, so the
        canonical hashes, `model_digest` and value records -- and checked first, alike for all
        (R3): an object graph broken where extension properties are involved is refused with a
        `ProfileError` (`refuse_broken_graph`), since no document of it reads back. An extension
        reference out of what is written counts only for a whole `EngineeringModel`; a part of a
        model refers to the rest of it, as its standard references do."""
        refuse_broken_graph("The JSON writer", model)
        if self._writer.omit_ids and profile_information(model):
            # Extension values are written by the ids of their objects.
            raise ValueError(KEEPS_ITS_IDS)
        element = self._writer.serialize(model)
        element.data_dict = write_profile_information(
            element.data_dict,
            model,
            self._value,
            self._composed_order,
            lambda composed: self._writer.serialize(composed).data_dict,
        )
        return element

    def _composed_order(self, owner: Any, attribute: str, items: list[Any]) -> list[Any]:
        """A list in the order the exporter writes it: objects sorted by id and data values by
        their canonical key in the canonical form, unless the list is ordered; *attribute* a
        field name or an extension property's qualified name."""
        if not self._writer._sorts(owner, attribute):
            return items
        if any(isinstance(item, ProfileDatum) for item in items):
            # A reference to reference data (X8): objects by id, data by qualified name.
            return sorted(items, key=lambda item: str(getattr(item, "identity", None) or item.id))
        objects = all(isinstance(item, PyDexpiBaseModel) for item in items)
        return sorted(items, key=self._writer._get_id if objects else _canonical_sort_key)

    def _value(self, value: Any, text: bool = False) -> Any:
        """An extension data value as the JSON model writes it: as a data value, except that a
        literal of a profile's enumeration is tagged like an enumeration member, by its
        enumeration's qualified name, and a date and time of a property that takes a *text*
        too is tagged, so that it reads back as what it was (S3, S4)."""
        if isinstance(value, ProfileLiteral):
            return {"__enum__": str(value.enumeration), "name": value.name}
        if isinstance(value, datetime) and text:
            return {DATETIME_KEY: str(value)}
        element = self.serializer_element_factory()
        return element.package_data_attribute(self._writer._serialize_data_attribute(value))

    def export_to_string(self, model: PyDexpiBaseModel) -> str:
        """Write a model as a JSON document, its profile information included; see the base
        class and `pydexpi.profiles.documents`; checked first as `_write` says."""
        return self._write(stamp_exported_model(model)).export_to_string()

    def dict_to_model(self, data_dict: dict[str, Any]) -> PyDexpiBaseModel | None:
        """Convert a dictionary representation of a DEXPI model back to a PyDexpiBaseModel instance.

        The dict is read as DEXPI 2.0.1, as a JSON document is
        (`pydexpi.loaders.compat.dexpi_2_0_to_2_0_1.upgrade_json_value`), and is not changed:

        - A whole model -- a root ``EngineeringModel``, or a dict declaring ``"dexpiVersion"``
          (`model_to_dict` with ``declare_version=True``) -- is converted from DEXPI 2.0 exactly
          as `load_from_string` converts the same document: one without ``"dexpiVersion"`` is
          DEXPI 2.0, and every step is an entry of `get_loading_errors`. A strict serializer
          refuses one that DEXPI 2.0.1 cannot hold without copying or dropping data, and
          returns None.
        - A part of a model declares no version. What it holds that only DEXPI 2.0 has and that
          converts where it stands, such as a ``PercentageUnit`` value, is converted, with a
          WARNING that says so; what moves objects across the model is left for the loader to
          report, and the WARNING names it.

        A dict that DEXPI 2.0.1 already reads, with or without ``"dexpiVersion"``, is read as it
        is, and nothing is reported.

        Parameters
        ----------
        data_dict : dict
            The dictionary representation of the DEXPI model, typically obtained from JSON
            deserialization.

        Returns
        -------
        PyDexpiBaseModel | None
            The reconstructed model, or `None` when critical loading errors prevent model
            construction.
        """
        element = self.get_loader_element_type().load_from_dict(data_dict)
        return self._load(element, self._prepare_value)
