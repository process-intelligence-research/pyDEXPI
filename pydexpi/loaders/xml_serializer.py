"""Implementation of the tree-reference loading framework for DEXPI XML serialization.

Provides `DexpiXmlSerializer` as main entry point for DEXPI XML serialization and deserialization of
pyDEXPI models."""

from __future__ import annotations

import copy
import json
import math
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, ForwardRef, Literal, TypeVar, get_origin

from lxml import etree

from pydexpi import pydexpi_classes
from pydexpi.attribution import generator_comment, stamp_exported_model
from pydexpi.loaders.conversion import KEEPS_ITS_IDS
from pydexpi.loaders.error_registry import ErrorRegistry, SourceLocation
from pydexpi.loaders.field_types import datetime_fields, read_datetime
from pydexpi.loaders.source_location import source_location_from_xml_element
from pydexpi.loaders.tree_ref_base.exporter import SerializerDataFieldType
from pydexpi.loaders.tree_ref_base.loader import DeserializerDataFieldType, RepeatedData
from pydexpi.loaders.tree_ref_base.utility_base import AbstractTreeReferenceSerializer
from pydexpi.loaders.xml_parsing import (
    load_xml_schema,
    parse_xml_bytes,
    parse_xml_file,
    parse_xml_string,
)
from pydexpi.profiles.errors import ProfileExportError
from pydexpi.profiles.guard import profile_information, refuse_broken_graph
from pydexpi.profiles.value_types import ProfileLiteral
from pydexpi.profiles.xml_export import LossyXmlExport, XmlLossReport, standard_copy
from pydexpi.pydexpi_classes import PyDexpiBaseModel
from pydexpi.pydexpi_classes._spec_info import MODEL_URIS
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel
from pydexpi.toolkits.base_model_utils import (
    dexpi_attribute_name,
    dexpi_attribute_names,
    get_dexpi_package_mapping,
)

if TYPE_CHECKING:
    from pydexpi.loaders.xml_profiles import XmlProfileContext, XmlSpelling
    from pydexpi.profiles.registry import SchemaRegistry

T = TypeVar("T")

#: The tags of an object's property elements.
_PROPERTY_TAGS = ("Components", "Data", "References")

#: The C0 control characters that XML 1.0 cannot represent in any form. The gaps in
#: these ranges are TAB, LF and CR -- the only three C0 characters admitted by the
#: ``Char`` production (XML 1.0 5th ed., section 2.2). For the rest there is neither a
#: literal spelling nor a numeric-character-reference spelling: ``&#11;`` is exactly as
#: illegal as a raw ``\x0b``. No escaping scheme can rescue them, so the serializer
#: refuses them rather than writing a document it cannot read back.
#:
#: DEL (U+007F) and the C1 block (U+0080-U+009F) are deliberately absent: XML 1.0
#: permits them and they round-trip unchanged today.
_XML_UNREPRESENTABLE_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _xsd_double(value: float) -> str:
    """The text of a ``<Double>``: an ``xsd:double`` literal for *value*.

    Python's ``str`` is one for every finite float, and is what has always been written. It is
    not for the three values that are not finite: ``xsd:double`` spells them ``NaN``, ``INF``
    and ``-INF``, case-sensitively, and a document saying ``nan`` or ``inf`` is rejected by the
    DEXPI XML schema. The loader reads either spelling, ``float`` taking both, so documents
    pyDEXPI wrote before still load.
    """
    if math.isfinite(value):
        return str(value)
    if math.isnan(value):
        return "NaN"
    return "INF" if value > 0 else "-INF"


def _reject_unrepresentable_characters(value: str, location: str) -> None:
    """Raise if *value* holds a character DEXPI XML cannot carry.

    Carriage returns are deliberately not in this set, and the distinction is one of
    kind: a CR has a lossless representation -- ``lxml`` serializes it as the numeric
    character reference ``&#13;`` in both element text and attribute values, which is
    exempt from XML end-of-line normalisation (XML 1.0 5th ed., section 2.11) -- so
    the serializer emits it and the caller never needs to know. The characters caught
    here have none, so the only alternatives are refusing to write them or dropping
    them silently. Writing a file that pyDEXPI cannot read back is the worse outcome, and
    dropping data without saying so is what this whole area of the code got wrong.

    Parameters
    ----------
    value : str
        The string about to be written into the document.
    location : str
        Where the value came from, phrased to slot into the message -- for example
        ``"attribute 'tagName' of object 'pump-1'"``.

    Raises
    ------
    ValueError
        If *value* contains a character matching :data:`_XML_UNREPRESENTABLE_CHARS`.
    """
    match = _XML_UNREPRESENTABLE_CHARS.search(value)
    if match is None:
        return

    # Window the excerpt around the offending character rather than truncating the
    # head of the value: data attributes can be long, and a message that cuts out the
    # very character it is reporting is no help in finding it.
    start = max(match.start() - 20, 0)
    end = min(match.start() + 21, len(value))
    excerpt = f"{'...' if start else ''}{value[start:end]}{'...' if end < len(value) else ''}"
    raise ValueError(
        f"Cannot export to DEXPI XML: {location} contains the control character "
        f"U+{ord(match.group()):04X} at index {match.start()}. XML 1.0 has no "
        f"representation for it -- neither as a literal nor as a numeric character "
        f"reference -- so it cannot be written. Offending value: {excerpt!r}"
    )


def build_generator_comment() -> str:
    """Return the XML comment naming the system that generated the document.

    The comment sits above the root ``Model`` element, where XML allows free-standing
    comments, so it is invisible to every parser and to XSD validation while staying
    readable to a human opening the file.

    Returns
    -------
    str
        A serialized XML comment ending in a newline.
    """
    # A comment may not contain "--" nor end in "-". The text is partly
    # environment-supplied (see pydexpi.attribution), so sanitize rather than trust.
    text = re.sub(r"-{2,}", "-", generator_comment()).rstrip("-").strip()
    return etree.tostring(etree.Comment(f" {text} "), encoding="unicode") + "\n"


@dataclass
class DexpiXmlImport:
    """A single DEXPI XML import declaration."""

    prefix: str
    package: str
    source: str


def default_imports() -> list[DexpiXmlImport]:
    """The ``<Import>`` declarations of a DEXPI XML document pyDEXPI writes.

    One per DEXPI model -- Core, Plant, Process -- each pointing at that model's URI in the
    specification the classes were generated from (``pydexpi_classes._spec_info.MODEL_URIS``,
    written by pyDEXPI-builder), so a document declares the DEXPI version of the classes that
    wrote it rather than a hand-kept one.

    Returns
    -------
    list[DexpiXmlImport]
        A fresh list, in model order, each import's prefix and package being the model name.
    """
    return [DexpiXmlImport(model, model, uri) for model, uri in MODEL_URIS.items()]


@dataclass
class DexpiXmlModelMetadata:
    """Metadata for a DEXPI XML model document."""

    name: str = "example"
    uri: str = "http://www.example.org"
    imports: list[DexpiXmlImport] = field(default_factory=default_imports)


def read_model_metadata(root: etree._Element) -> DexpiXmlModelMetadata | None:
    """The name and uri of a parsed DEXPI XML document's ``Model`` root.

    Loading a document builds its model and not the ``Model`` element around it, so a document
    written from that model is named by `DexpiXmlModelMetadata`'s defaults. This reads the
    document's own, to be handed to `DexpiXmlSerializer` as ``export_metadata``. The imports are
    left at their defaults: the document written declares the DEXPI version pyDEXPI writes.

    Parameters
    ----------
    root : etree._Element
        The document's root element.

    Returns
    -------
    DexpiXmlModelMetadata | None
        The name and uri, each the default where the document gives none; None when the root
        is no ``Model``, as in Proteus XML.
    """
    if root.tag != "Model":
        return None
    defaults = DexpiXmlModelMetadata()
    return DexpiXmlModelMetadata(
        name=root.get("name", defaults.name), uri=root.get("uri", defaults.uri)
    )


def _object_references(element: etree._Element) -> list[etree._Element]:
    """The ``<ObjectReference>`` children of a ``<Components>`` element, in document order."""
    return list(element.iterchildren(tag="ObjectReference"))


class DexpiXmlDeserializationElement:
    """Class representing a deserialization element for the DEXPI XML serializer.

    This class implements the DeserializationElement interface and encapsulates the XML readout
    logic for the `TreeReferenceLoader`.
    """

    def __init__(self, element: etree._Element, context: XmlProfileContext | None = None):
        """Initialize the deserialization element with the given XML element.

        Parameters
        ----------
        element : etree._Element
            The XML element to be deserialized.
        context : XmlProfileContext, optional
            The DEXPI profiles the document binds through its ``<Import>``s, and how it spells
            them (ADR 0004, X1-X3), which the elements of what this one composes share. Set by
            `DexpiXmlSerializer` for a document it loads. None, the default, reads every name
            as standard DEXPI, as before profiles.
        """
        self.element = element
        self.context = context
        # With a context: the class token, read once (X2).
        self._token: str | None = None

    def get_id(self) -> str | None:
        """Get the unique identifier of the element if available.

        Returns
        -------
        str or None
            The unique identifier of the element, or None if not available.
        """
        return self.element.get("id")

    def get_dexpi_class(self) -> str:
        """Get the DEXPI class name from the XML element.

        Returns
        -------
        str
            The DEXPI class name specified in the XML element.
        """
        if self.element.tag == "Undefined":
            return "Undefined"
        xml_type = self.element.get("type")
        if self.context is None:
            return self._get_class_name_from_name_reference(xml_type)
        if self._token is None:
            # A type spelled as a class of a profile that does not resolve is its name
            # reference, which names no class; the serializer reports why (X2, X3).
            self._token = self.context.class_token(
                xml_type, self.element, self._get_class_name_from_name_reference
            )
        return self._token

    def _dexpi_type(self) -> Any:
        """The class this element names: through the document's schema registry, which knows
        its profiles' classes, where it binds any; else in ``pydexpi_classes``. Never raises."""
        token = self.get_dexpi_class()
        registry = self.context.registry if self.context is not None else None
        if registry is not None and token:
            return registry._resolve_class(token)
        return getattr(pydexpi_classes, token or "", None)

    def _is_extension(self, name: str) -> bool:
        """Whether the property *name* of this object is an extension property, read by the
        profiles' route and never by the standard fields (ADR 0004, X2): one spelled with a
        prefix bound to a profile or unbound (X3), and a bare name a profile class of the object declares
        that no standard field of it has. Without a context, none is."""
        if self.context is None:
            return False
        if "/" in name:
            # A prefix bound to no profile, and not unbound, stays standard reading's, as before
            # profiles: read as the field its spelling derives, or reported as none.
            return self.context.state(name.partition("/")[0]) != "standard"
        registry = self.context.registry
        if registry is None:
            return False
        dexpi_class = self._dexpi_type()
        if not isinstance(dexpi_class, type) or not registry._declared(name, dexpi_class):
            return False
        fields = getattr(dexpi_class, "model_fields", {})
        renamed = {dexpi: field for field, dexpi in dexpi_attribute_names(dexpi_class).items()}
        return (renamed.get(name) or self._pascal_to_camel_case(name)) not in fields

    def extension_elements(self) -> list[etree._Element]:
        """The ``<Data>``, ``<References>`` and ``<Components>`` children naming extension
        properties (`_is_extension`), in document order."""
        return [
            child
            for child in self.element.iterchildren(*_PROPERTY_TAGS)
            if child.get("property") and self._is_extension(str(child.get("property")))
        ]

    def get_extension_compositions(self) -> dict[str, list[DexpiXmlDeserializationElement]]:
        """The objects the extension compositions of this object hold, keyed by the
        property's qualified name and in document order (ADR 0004, X4): built with the rest
        of the document, in its one id space. Only where the document binds a profile, and
        only for a ``<Components>`` naming a composition property of the object's class;
        everything else is read after the load, and reported there."""
        if self.context is None or self.context.registry is None:
            return {}
        dexpi_class = self._dexpi_type()
        if not isinstance(dexpi_class, type):
            return {}
        found: dict[str, list[DexpiXmlDeserializationElement]] = {}
        for child in self.extension_elements():
            if child.tag != "Components":
                continue
            try:
                prop = self.context.resolve_property(str(child.get("property")), dexpi_class)
            except ValueError:
                continue
            if prop.category == "composition":
                found.setdefault(str(prop.identity), []).extend(
                    DexpiXmlDeserializationElement(item, self.context)
                    for item in child.iterchildren("Object")
                )
        return found

    def get_composition_attributes(
        self,
    ) -> dict[
        str,
        DexpiXmlDeserializationElement | list[DexpiXmlDeserializationElement] | None,
    ]:
        """Return all composition attributes keyed by pyDEXPI field name.

        A ``<Components>`` element holding only ``<ObjectReference>`` s names objects composed
        elsewhere, so `get_reference_attributes` reads it instead.
        """
        composition_elements = self._extract_attribute_elements("Components")
        composition_attributes = {}
        for attr_name, element in composition_elements.items():
            if _object_references(element) and element.find("Object") is None:
                continue
            is_list_field = self._is_list_field(attr_name)

            if element is None:
                composition_attributes[attr_name] = [] if is_list_field else None
                continue

            # Build wrapped child objects for nested compositional values.
            objects = [
                DexpiXmlDeserializationElement(child, self.context)
                for child in element.findall("Object")
            ]

            # Dispatch correct return type based on is_list_field
            composition_attributes[attr_name] = self._package_return_type(objects, is_list_field)
        return composition_attributes

    def get_reference_attributes(self) -> dict[str, str | list[str] | None]:
        """Return all reference attributes keyed by pyDEXPI field name.

        Besides ``<References property="X" objects="#a #b"/>``, the DEXPI XML schema lets a
        ``<Components property="X">`` hold ``<ObjectReference object="#a"/>`` children: objects
        named there rather than composed. bpmn2dexpi writes ``Port.SubReference`` that way, 18
        times, and pyDEXPI's classes make that property a reference (the ``PORT-SUBREFERENCE``
        deviation), so such an element is read as references. That holds whatever the field: one
        that is not a reference is then reported by the loader, rather than dropped silently.
        """
        reference_ids: dict[str, list[str]] = {}
        for attr_name, element in self._extract_attribute_elements("References").items():
            reference_ids[attr_name] = self._extract_reference_ids(element.get("objects"))
        for attr_name, element in self._extract_attribute_elements("Components").items():
            for reference in _object_references(element):
                reference_ids.setdefault(attr_name, []).extend(
                    self._extract_reference_ids(reference.get("object"))
                )
        return {
            attr_name: self._package_return_type(ids, self._is_list_field(attr_name))
            for attr_name, ids in reference_ids.items()
        }

    def get_source_location(self) -> SourceLocation:
        """Return where this element sits in the XML document it was parsed from.

        Returns
        -------
        SourceLocation
            The tag, XPath and line number of the element. The XPath is structural and refers to
            the exact document parsed, so it is not stable across edits of that document.
        """
        return source_location_from_xml_element(self.element)

    def get_data_attributes(
        self,
    ) -> dict[
        str,
        DeserializerDataFieldType | list[DeserializerDataFieldType] | None,
    ]:
        """Return all data attributes keyed by pyDEXPI field name in schema-specific format.

        DEXPI XML may give one attribute in several sibling ``<Data>`` elements, one value each:
        bpmn2dexpi writes every ``PhysicalQuantityVector`` value in its own
        ``<Data property="Values">``. For a list field they are read as one list, in document
        order. A single-valued field holds one value, so only its last ``<Data>`` is read,
        and `get_repeated_data_attributes` names the others for the loader to report.
        """
        data_attributes = {}
        for attr_name, elements in self._extract_all_attribute_elements("Data").items():
            is_list_field = self._is_list_field(attr_name)
            read = elements if is_list_field else elements[-1:]

            # Decode data elements
            parsed_elements = [
                self._parse_attribute(data_element)
                for element in read
                for data_element in element.iterchildren(tag=etree.Element)
            ]

            # Dispatch correct return type based on is_list_field
            data_attributes[attr_name] = self._package_return_type(parsed_elements, is_list_field)
        return data_attributes

    @classmethod
    def load_from_string(cls, data: str, top_level: bool = True) -> DexpiXmlDeserializationElement:
        """Create a deserialization element from a suitable string serialization.

        Optionally and by default handles unpacking the top-level XML element from the DEXPI XML
        root that contains default metadata and import declarations.

        Parameters
        ----------
        data : str
            The string serialization to load.
        top_level : bool, optional
            Whether to unpack the top-level XML element from the DEXPI XML root. Default is True.

        Raises
        ------
        etree.XMLSyntaxError
            If the data is not well-formed XML. Unlike the Proteus loader, this is raised rather
            than registered: this runs before a loader and its error registry exist, so there would
            be nowhere for a consumer to read the entry back from.
        """
        return cls._from_root(parse_xml_string(data), top_level)

    @classmethod
    def load_from_bytes(cls, data: bytes, top_level: bool = True) -> DexpiXmlDeserializationElement:
        """Create a deserialization element from a suitable byte serialization.

        Preferred over `load_from_string` wherever the raw bytes are available, as the encoding
        the document declares is then honoured rather than assumed to be UTF-8.

        Parameters
        ----------
        data : bytes
            The byte serialization to load.
        top_level : bool, optional
            Whether to unpack the top-level XML element from the DEXPI XML root. Default is True.

        Raises
        ------
        etree.XMLSyntaxError
            If the data is not well-formed XML. See `load_from_string` for why this is raised
            rather than registered.
        """
        return cls._from_root(parse_xml_bytes(data), top_level)

    @classmethod
    def _from_root(
        cls, xml_root: etree._Element, top_level: bool
    ) -> DexpiXmlDeserializationElement:
        """Wrap a parsed document, optionally unpacking its top-level Object element."""
        if top_level:
            for child in xml_root.iterchildren(tag=etree.Element):
                if child.tag == "Object":
                    # Use first top-level Object as loader root.
                    unpacked_root = child
                    break
            else:
                raise ValueError("No Object element found in XML data")
            xml_root = unpacked_root
        return cls(xml_root)

    def _extract_attribute_elements(self, tag: str) -> dict[str, etree._Element]:
        """Extract attribute elements by DEXPI section tag.

        Parameters
        ----------
        tag : str
            XML section tag (for example `"Components"`, `"References"`, or `"Data"`).

        Returns
        -------
        dict[str, Element]
            Mapping from pyDEXPI field name (camelCase) to raw XML element: the last one, where a
            property is given more than once.
        """
        return {
            name: elements[-1]
            for name, elements in self._extract_all_attribute_elements(tag).items()
        }

    def _extract_all_attribute_elements(self, tag: str) -> dict[str, list[etree._Element]]:
        """Extract every attribute element by DEXPI section tag, in document order.

        Parameters
        ----------
        tag : str
            XML section tag (for example `"Components"`, `"References"`, or `"Data"`).

        Returns
        -------
        dict[str, list[Element]]
            Mapping from pyDEXPI field name (camelCase) to its raw XML elements.
        """
        # A field renamed off its DEXPI name (Role.Uri is the field uri_) is found by the
        # name the class records; everything else by the usual derivation. Never raises: this
        # runs before the ErrorRegistry can take anything (see _is_list_field).
        dexpi_class = self._dexpi_type()
        renamed = {dexpi: field for field, dexpi in dexpi_attribute_names(dexpi_class).items()}
        attribute_elements: dict[str, list[etree._Element]] = {}
        for comp in self.element.findall(tag):
            name = comp.get("property")
            # An extension property is never read as a standard field (ADR 0004, X2).
            if name and not self._is_extension(name):
                name = renamed.get(name) or self._pascal_to_camel_case(name)
                attribute_elements.setdefault(name, []).append(comp)
        return attribute_elements

    def get_repeated_data_attributes(self) -> dict[str, RepeatedData]:
        """Return the single-valued data attributes given in more than one ``<Data>``.

        `get_data_attributes` reads all of a list field's elements, but only the last of a
        single-valued field's, so the earlier ones are not read. Keyed by pyDEXPI field name, as
        `get_data_attributes` is.
        """
        unread = {
            name: elements[:-1]
            for name, elements in self._extract_all_attribute_elements("Data").items()
            if len(elements) > 1 and not self._is_list_field(name)
        }
        if not unread:
            return {}
        owner = next(
            (
                str(candidate.get("id"))
                for candidate in (self.element, *self.element.iterancestors("Object"))
                if candidate.tag == "Object" and candidate.get("id") is not None
            ),
            None,
        )
        return {
            name: RepeatedData(
                location=source_location_from_xml_element(elements[0]),
                object_id=owner,
                unread=[
                    str(etree.tostring(e, encoding="unicode", with_tail=False)) for e in elements
                ],
            )
            for name, elements in unread.items()
        }

    def _get_class_name_from_name_reference(self, name_reference: str) -> str:
        """Extract the class name from a DEXPI name reference string.

        Examples
        --------
        - 'http://.../module.ClassName' -> 'ClassName'
        - 'namespace/module.ClassName' -> 'ClassName'
        """
        if not name_reference:
            return ""
        if "/" in name_reference:
            _, path = name_reference.split("/", 1)
        else:
            path = name_reference
        return path.split(".")[-1]

    def _extract_reference_ids(self, objects_value: str) -> list[str]:
        """Extract object ids from a space-separated string of references.

        Examples of `objects_value`:
        - "#id1 #id2 #id3" -> ["id1", "id2", "id3"]
        """

        ids: list[str] = []
        if not objects_value:
            return ids
        for token in objects_value.split():
            if token.startswith("#"):
                ids.append(token[1:])
            else:
                ids.append(token)
        return ids

    def _parse_attribute(
        self, data_element: etree._Element
    ) -> DeserializerDataFieldType | DexpiXmlDeserializationElement:
        """Parse a Data element and return the corresponding Python/DEXPI value.

        The returned value can be a primitive (str, int, float, bool), a datetime, or a
        `DexpiXmlDeserializationElement` instance for aggregated data or data references.
        """

        XSD_BOOLEAN_MAP = {
            "true": True,
            "1": True,
            "false": False,
            "0": False,
        }

        match data_element.tag:
            case "Boolean":
                text = (data_element.text or "").strip().lower()
                if text in XSD_BOOLEAN_MAP:
                    return XSD_BOOLEAN_MAP[text]
                raise ValueError(f"Invalid boolean value: {data_element.text!r}")
            case "DateTime":
                return self._parse_xsd_datetime(data_element.text)
            case "Double":
                return float(data_element.text)
            case "Integer":
                return int(data_element.text)
            case "String":
                if data_element.text is not None:
                    return data_element.text
                else:
                    return ""
            case "DataReference":
                name_reference = data_element.get("data")
                return self._unpack_data_reference(name_reference)
            case "AggregatedDataValue":
                return DexpiXmlDeserializationElement(data_element)

            case "Undefined":
                return DexpiXmlDeserializationElement(data_element)

    def _unpack_data_reference(self, name_reference: str) -> Enum:
        """Resolve a DEXPI XML data reference to an enum value.

        Parameters
        ----------
        name_reference : str
            Reference string from a `DataReference` element.

        Returns
        -------
        Enum
            Resolved enum member.

        Raises
        ------
        ValueError
            If the enum member name is invalid.
        NotImplementedError
            If the reference does not point to an enum type.
        """
        if not name_reference or "/" not in name_reference:
            raise ValueError(f"Invalid data reference: {name_reference!r}")
        _, path = name_reference.split("/", 1)
        parts = path.split(".")

        pydexpi_class: type[PyDexpiBaseModel] | None = (
            getattr(pydexpi_classes, parts[-2], None) if len(parts) >= 2 else None
        )
        if pydexpi_class and issubclass(pydexpi_class, Enum):
            enum_value = parts[-1].upper()
            try:
                return getattr(pydexpi_class, enum_value)
            except AttributeError as exc:
                raise ValueError(f"Invalid enum value: {enum_value}") from exc
        else:
            raise NotImplementedError("Only Enum data references are currently supported")

    def _parse_xsd_datetime(self, value: str) -> datetime:
        """Parse an XSD dateTime string into a Python datetime object."""
        value = value.strip()
        # datetime.fromisoformat does not support "Z" for UTC, so normalize to +00:00.
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        return datetime.fromisoformat(value)

    def _pascal_to_camel_case(self, name: str) -> str:
        """Convert a DEXPI attribute name to its pyDEXPI field name.

        Lowercases the first character of every underscore-separated segment, matching how the
        generated classes are named: `ChEBI_Identifier` -> `chEBI_identifier` and
        `IUPAC_Identifier` -> `iUPAC_identifier`. A name with no underscore is a single segment,
        so it is simply lowercased on its first character as before: `Identifier` ->
        `identifier`.
        """
        if not name:
            return name
        return "_".join(
            segment[0].lower() + segment[1:] if segment else segment for segment in name.split("_")
        )

    def _package_return_type(self, value: list[T], is_list_field: bool) -> T | list[T]:
        """Package the return value based on whether the field is a list field or not."""
        if is_list_field:
            return value
        elif len(value) == 1:
            return value[0]
        else:
            raise ValueError(
                f"Expected a single value for non-list field, but got {len(value)} values."
            )

    def _is_list_field(self, field_name: str) -> bool:
        """Check if the specified field in the model class is a list field.

        This is necessary for empty attributes, as this information cannot be inferred otherwise.

        An unknown class or an unknown field is treated as a list. This method runs while the
        loader is still building its element tree, i.e. before `TreeReferenceLoader` gets a chance
        to report the problem through the `ErrorRegistry`, so raising here would abort the whole
        document over a single typo. `True` is the safe default: `_package_return_type` rejects a
        non-list field carrying several values, and the loader discards the unknown field anyway
        after logging it.
        """
        # `getattr` also resolves the enums and other non-model symbols the package exports --
        # `AreaUnit`, `FillStyle` and friends -- and those have no `model_fields`. A document
        # naming one as an Object type would otherwise raise `AttributeError` here, which is
        # exactly the abort this probe exists to avoid: it runs before the ErrorRegistry is
        # reachable. Anything that is not a pydantic model counts as unknown.
        model_cls = self._dexpi_type()
        if not isinstance(model_cls, type) or not hasattr(model_cls, "model_fields"):
            return True
        if field_name not in model_cls.model_fields:
            return True
        field = model_cls.model_fields[field_name]
        annotation = field.annotation

        origin = get_origin(annotation)
        if origin is list:
            return True

        if isinstance(annotation, ForwardRef):
            annotation = annotation.__forward_arg__

        if isinstance(annotation, str):
            cleaned = annotation.replace(" ", "")
            return cleaned.startswith(("list[", "typing.List["))

        return False


class DexpiXmlSerializationElement:
    """Class representing a serialization element for the DEXPI XML serializer."""

    def __init__(
        self,
        metadata: DexpiXmlModelMetadata,
        indent: int = 2,
        spelling: XmlSpelling | None = None,
    ):
        """Initialize a new DEXPI XML serialization element.

        *spelling*, where the document carries DEXPI profiles, names their classes, properties
        and literals by the schema registry's prefixes (ADR 0004, X1, X2).
        """
        self.element = etree.Element("Object")
        self.metadata = metadata
        self.indent = indent
        self.spelling = spelling
        self.class_path = None
        # This object's class, whose renamed fields keep their DEXPI names.
        self.dexpi_class: type | None = None

    def set_id(self, id: str | None) -> None:
        """Set the unique identifier of the element.

        Note that carriage returns are *not* rejected here. An id is written as an XML
        attribute, and ``lxml`` escapes CR in attribute values, so ``id="a\\rb"``
        round-trips unchanged.

        Raises
        ------
        ValueError
            If *id* contains a control character XML 1.0 cannot represent.
        """
        if id is not None:
            _reject_unrepresentable_characters(id, "the object id")
            self.element.set("id", id)

    def set_dexpi_class(
        self,
        base_class: Literal["PyDexpiBaseModel", "PyDexpiDataTypeBaseModel", "Undefined"],
        class_name: str,
        class_uri: str,
    ) -> None:
        """Set XML type metadata and tag based on class metadata."""
        profile_class = self.spelling.profile_class(class_uri) if self.spelling else None
        if profile_class is not None:
            # A class of a profile: its full name reference, prefix/Package.Class (X2).
            self.element.set("type", self.spelling.class_type(class_uri))  # type: ignore[union-attr]
            self.dexpi_class = profile_class
        else:
            if base_class != "Undefined":
                class_path = self._create_dexpi_xml_type(class_name)
                self.element.set("type", class_path)
            self.dexpi_class = getattr(pydexpi_classes, class_name, None)

        # Assign tag from class category
        if base_class == "Undefined":
            self.element.tag = "Undefined"
        elif base_class == "PyDexpiDataTypeBaseModel":
            self.element.tag = "AggregatedDataValue"
        else:
            self.element.tag = "Object"

    def set_comp_attributes(
        self,
        attributes: dict[
            str,
            DexpiXmlSerializationElement | list[DexpiXmlSerializationElement] | None,
        ],
    ) -> None:
        """Set composition attributes in bulk."""
        for attr_name, value in attributes.items():
            # If there is no value to set, skip creating the xml element altogether
            if value is None or (isinstance(value, list) and len(value) == 0):
                continue

            # Make a new `Components` element for the composition attribute
            components_element = etree.Element("Components")
            components_element.set("property", self._dexpi_attribute_name(attr_name))

            if isinstance(value, list):
                for item in value:
                    components_element.append(item.get_element())
            else:
                components_element.append(value.get_element())
            self.element.append(components_element)

    def set_reference_pointers(
        self,
        attributes: dict[str, str | list[str] | None],
    ) -> None:
        """Set reference-pointer attributes in bulk."""
        for attribute_name, reference_attrs in attributes.items():
            # No need to create a References element if there are no references to set
            if reference_attrs is None or (
                isinstance(reference_attrs, list) and len(reference_attrs) == 0
            ):
                continue

            # Make a new `References` element for the reference attribute
            references_element = etree.Element("References")

            # Populate with reference attributes (object ids). These are ids of *other*
            # objects, which in a whole-model export are each validated by their own
            # set_id -- but a subtree export can reference an object outside the
            # subtree, whose set_id never ran.
            reference_list = (
                reference_attrs if isinstance(reference_attrs, list) else [reference_attrs]
            )
            for reference in reference_list:
                _reject_unrepresentable_characters(
                    reference, f"a reference in attribute {attribute_name!r}"
                )
            _set_references(references_element, [f"#{ref}" for ref in reference_list])

            # Set property name in pascal case (After objects to preserve alphabetical order)
            references_element.set("property", self._dexpi_attribute_name(attribute_name))

            self.element.append(references_element)

    def set_data_attributes(
        self,
        attributes: dict[
            str,
            DexpiXmlSerializationElement
            | list[DexpiXmlSerializationElement]
            | SerializerDataFieldType
            | list[SerializerDataFieldType]
            | None,
        ],
    ) -> None:
        """Set data attributes in bulk."""
        for attribute_name, given in attributes.items():
            if given is None or (isinstance(given, list) and len(given) == 0):
                continue

            # A date and time read from JSON without a model, on the direct route, is a string:
            # JSON has no date-time type, and the field says the string is one (#38).
            attribute_value = (
                read_datetime(given)
                if isinstance(given, str) and self._holds_datetime(attribute_name)
                else given
            )

            # Make a new `Data` element for the data attribute
            data_element = etree.Element("Data")

            # Populate with data attribute value(s)
            if isinstance(attribute_value, list):
                for value in attribute_value:
                    data_element.append(self._serialize_data_value(value, attribute_name))
            else:
                data_element.append(self._serialize_data_value(attribute_value, attribute_name))

            # Set property name in pascal case (After objects to preserve alphabetical order)
            data_element.set("property", self._dexpi_attribute_name(attribute_name))

            self.element.append(data_element)

    def export_to_string(self, top_level: bool = True) -> str:
        """Get a string representation of the XML element for serialization purposes.

        Optionally and by default wraps the element in a top-level `Model` element with metadata
        and import declarations for DEXPI XML serialization.

        Parameters
        ----------
        top_level : bool, optional
            Whether to wrap the element in a top-level `Model` element with metadata and import
            declarations. Default is True.

        Returns
        -------
        str
            The string representation of the XML element, optionally wrapped in a top-level `Model`
            element with metadata and import declarations."""
        if top_level:
            # Initialize root element. The metadata is supplied by the caller, so it
            # gets the same guard as model data -- a bad character here corrupts the
            # root element of every exported document while the model is blameless,
            # which is the hardest version of this failure to diagnose.
            root_xml = etree.Element("Model")
            _reject_unrepresentable_characters(self.metadata.name, "the model metadata name")
            _reject_unrepresentable_characters(self.metadata.uri, "the model metadata uri")
            root_xml.set("name", self.metadata.name)
            root_xml.set("uri", self.metadata.uri)

            # Add import elements
            for imp in self.metadata.imports:
                # Prefix first, so the source message can safely interpolate it.
                _reject_unrepresentable_characters(imp.prefix, "an import prefix")
                _reject_unrepresentable_characters(
                    imp.source, f"the source of import {imp.prefix!r}"
                )
                import_element = etree.Element(
                    "Import",
                    {"prefix": imp.prefix, "source": imp.source},
                )
                root_xml.append(import_element)

            # Add the serialized model element as a child of the root element
            root_xml.append(self.element)
            _apply_schema_safe_ids(root_xml)
            element_to_write = root_xml
            # The generator comment belongs to the document, not to the element, so a
            # fragment does not get one. It is sanitized by `build_generator_comment`.
            prologue = build_generator_comment()
        else:
            element_to_write = self.element
            if element_to_write.xpath(_HELD_WHOLE):
                # A fragment keeps its ids as they are, a reference to an id holding whitespace
                # included; it is written as before, and its element stays as it was for a
                # document written later.
                element_to_write = copy.deepcopy(element_to_write)
                for held in element_to_write.xpath(_HELD_WHOLE):
                    del held.attrib[_WHOLE_TOKENS]
            prologue = ""

        etree.indent(element_to_write, space=" " * self.indent)
        return prologue + etree.tostring(element_to_write, encoding="unicode")

    def get_element(self) -> etree._Element:
        """Get the underlying XML element.

        Returns
        -------
        etree._Element
            The XML element associated with this serialization element.
        """
        return self.element

    def _dexpi_attribute_name(self, field_name: str) -> str:
        """The DEXPI name a field is written under: the recorded one, or the derived one.

        ``base_model_utils.dexpi_attribute_name`` is the one copy of the rule; a label template
        should store the same name.
        """
        return dexpi_attribute_name(self.dexpi_class, field_name)

    def _holds_datetime(self, field_name: str) -> bool:
        """Whether the field *field_name* of this object's class holds a date and time, and
        never a string."""
        return self.dexpi_class is not None and field_name in datetime_fields(self.dexpi_class)

    def _describe_data_value(self, attribute_name: str | None) -> str:
        """Return a human-readable locator for a data value, for error messages.

        Nested data types have no id of their own -- a bad ``MultiLanguageString`` leaf
        reports as ``attribute 'value' of a Core/DataTypes.SingleLanguageString value``
        rather than naming the object that owns the description. The owning id is not
        reachable from the nested element, and threading a parent pointer through the
        ``SerializationElement`` protocol to improve one message is not worth the churn.
        """
        attribute = f"attribute {attribute_name!r}" if attribute_name else "a data attribute"
        object_id = self.element.get("id")
        if object_id is not None:
            return f"{attribute} of object {object_id!r}"
        class_path = self.element.get("type")
        if class_path is not None:
            return f"{attribute} of a {class_path} value"
        return attribute

    def _create_dexpi_xml_type(self, class_name: str) -> str:
        """Create a DEXPI XML type name from a class name."""
        class_path = get_dexpi_package_mapping()[class_name]
        for imp in self.metadata.imports:
            if class_path.startswith(imp.package):
                class_path = class_path.replace(imp.package + ".", imp.prefix + "/", 1)
                break
        return class_path

    def _serialize_data_value(
        self,
        value: DexpiXmlSerializationElement | SerializerDataFieldType,
        attribute_name: str | None = None,
    ) -> etree._Element:
        """Serialize a data value to an XML element based on its type.

        Parameters
        ----------
        value : DexpiXmlSerializationElement or SerializerDataFieldType
            The value to serialize.
        attribute_name : str, optional
            The name of the data attribute *value* belongs to, used only to locate the
            offending value in an error message.

        Raises
        ------
        ValueError
            If *value* is a string containing a control character XML 1.0 cannot
            represent. Only strings are checked: the other value types stringify to
            digits and ASCII letters, or to class and enum names taken from generated
            definitions rather than from user data.
        """

        if isinstance(value, bool):
            el = etree.Element("Boolean")
            el.text = "true" if value else "false"
            return el

        if isinstance(value, int):
            el = etree.Element("Integer")
            el.text = str(value)
            return el

        if isinstance(value, float):
            el = etree.Element("Double")
            el.text = _xsd_double(value)
            return el

        if isinstance(value, datetime):
            el = etree.Element("DateTime")
            el.text = value.isoformat()
            return el

        if isinstance(value, Enum):
            el = etree.Element("DataReference")
            enum_path = self._create_dexpi_xml_type(value.__class__.__name__) + "." + value.value
            el.set("data", enum_path)
            return el

        if isinstance(value, str):
            _reject_unrepresentable_characters(value, self._describe_data_value(attribute_name))
            el = etree.Element("String")
            el.text = value
            return el

        if isinstance(value, DexpiXmlSerializationElement):
            return value.get_element()

        if isinstance(value, ProfileLiteral) and self.spelling is not None:
            el = etree.Element("DataReference")
            el.set("data", self.spelling.literal(value))
            return el

    def add_extension(
        self,
        tag: Literal["Components", "Data", "References"],
        property_name: str,
        values: list[Any],
    ) -> None:
        """Append one extension property (ADR 0004, X1, X4): a ``<Data>`` with an element per
        value, typed as a standard data value is; a ``<References>`` of tokens, ``#id`` or the
        name reference of a datum of reference data (X8); or a ``<Components>`` of the composed
        objects' elements. *property_name* is its spelling.

        Raises
        ------
        ValueError
            For a value DEXPI XML has no element for, or a text it cannot represent; nothing
            is left out silently.
        """
        element = etree.Element(tag)
        if tag == "References":
            for reference in values:
                _reject_unrepresentable_characters(
                    reference, f"a reference in the extension property {property_name!r}"
                )
            _set_references(element, values)
        for value in values if tag != "References" else ():
            child = (
                value.get_element()
                if tag == "Components"
                else self._serialize_data_value(value, property_name)
            )
            if child is None:
                raise ValueError(
                    f"Cannot export to DEXPI XML: the extension property {property_name!r} of "
                    f"object {self.element.get('id')!r} holds {value!r}, which DEXPI XML has no "
                    f"data element for."
                )
            element.append(child)
        element.set("property", property_name)
        self.element.append(element)


#: The ids the DEXPI XML schema accepts: ``id-pattern`` in ``data/DEXPI_XML_Schema.xsd``,
#: an XML-name-like production with no hyphen.
_SCHEMA_ID = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")


def schema_safe_ids(ids: Iterable[str]) -> dict[str, str]:
    """Map each id onto one the DEXPI XML schema accepts.

    A Proteus file names its objects ``<ClassName>-<n>``, and the parser keeps those ids
    for traceability -- but the schema's ``id-pattern`` is ``[A-Za-z_][A-Za-z_0-9]*``, so
    every exported document from a Proteus-sourced model was invalid. The constraint belongs
    to this serialization format, not to the model, which is why the rewrite happens here and
    the model keeps its own ids.

    An id the schema already accepts is returned unchanged, so documents that were valid are
    written byte for byte as before. Otherwise each illegal character becomes ``_`` --
    ``Tank-1`` becomes ``Tank_1``, which is still recognisably the upstream id -- and an id
    that would not start legally is prefixed ``id_``. Collisions, including with an id that
    was already legal, take a numeric suffix. The result is deterministic: the same document
    always exports the same way.

    Parameters
    ----------
    ids : Iterable[str]
        Every id in the document, in document order.

    Returns
    -------
    dict[str, str]
        Original id -> exported id, for every id given.
    """
    originals = list(dict.fromkeys(ids))
    taken = {original for original in originals if _SCHEMA_ID.match(original)}
    mapping: dict[str, str] = {}
    for original in originals:
        if _SCHEMA_ID.match(original):
            mapping[original] = original
            continue
        mapping[original] = schema_safe_id(original, taken)
    return mapping


def schema_safe_id(candidate: str, taken: set[str]) -> str:
    """An id the DEXPI XML schema accepts, derived from *candidate* and not in *taken*.

    The one rule for deriving an id, shared by the export mapping (`schema_safe_ids`) and by the
    DEXPI 2.0 conversion's copies (`pydexpi.loaders.compat`): each illegal character becomes
    ``_``, an id that would not start legally is prefixed ``id_``, and a clash with *taken* takes
    a numeric suffix (``_2``, ``_3``, ...). Deterministic for the same inputs.

    Parameters
    ----------
    candidate : str
        The id wanted.
    taken : set[str]
        The ids that may not be used. The returned id is added to it, so successive calls cannot
        return the same id twice.

    Returns
    -------
    str
        The id.
    """
    safe = re.sub(r"[^A-Za-z_0-9]", "_", candidate)
    if not _SCHEMA_ID.match(safe):
        safe = f"id_{safe}"
    base, suffix = safe, 2
    while safe in taken:
        safe = f"{base}_{suffix}"
        suffix += 1
    taken.add(safe)
    return safe


#: Where `_set_references` keeps an element's reference tokens whole, until
#: `_apply_schema_safe_ids` writes them; never written itself. Not namespaced: a namespace
#: declaration on each such element makes every later append reconcile them all.
_WHOLE_TOKENS = "pydexpiWholeObjects"
_HELD_WHOLE = f"descendant-or-self::*[@{_WHOLE_TOKENS}]"


def _set_references(element: etree._Element, tokens: list[str]) -> None:
    """Set *element*'s ``objects`` to *tokens*, separated by spaces.

    A token holding whitespace -- a reference to an id that does -- could not be told from two
    in that attribute, so the tokens are also kept whole beside it, until
    `_apply_schema_safe_ids` maps such an id onto one the schema accepts (#87).
    """
    element.set("objects", " ".join(tokens))
    if any(token.split() != [token] for token in tokens):
        element.set(_WHOLE_TOKENS, json.dumps(tokens))


def _apply_schema_safe_ids(root: etree._Element) -> None:
    """Rewrite every id in the document, and every reference to one, in step.

    References are the ``#id`` tokens of an ``objects`` attribute, or the tokens
    `_set_references` kept whole for an id holding whitespace. A token without ``#`` is a
    name reference, which the schema patterns treat separately and which names no id, so it is
    left alone. Applied to the whole document, where every referenced object is present -- a
    fragment could hold a reference to an id it does not contain, which nothing here could
    rewrite consistently. A reference to an id no object of the document has is written as it
    is, unless the id holds whitespace: it then takes a schema-safe id of its own, which no
    object of the document has either, so that it reads back as the one unresolved reference
    it is (#87).
    """
    mapping = schema_safe_ids(
        element.get("id") for element in root.iter() if element.get("id") is not None
    )
    held = root.xpath(_HELD_WHOLE)
    if not held and all(original == exported for original, exported in mapping.items()):
        return
    taken = set(mapping.values())
    if held:  # an unresolved reference's own id takes none another reference names
        taken.update(
            token[1:]
            for element in root.xpath("descendant-or-self::*[@objects]")
            for token in element.get("objects").split()
            if token.startswith("#")
        )
    for element in root.iter():
        element_id = element.get("id")
        if element_id is not None and mapping[element_id] != element_id:
            element.set("id", mapping[element_id])
        references = element.get("objects")
        if references is not None:
            whole = element.attrib.pop(_WHOLE_TOKENS, None)
            tokens = json.loads(whole) if whole is not None else references.split()
            for token in tokens:
                if token.startswith("#") and token[1:] not in mapping and token.split() != [token]:
                    mapping[token[1:]] = schema_safe_id(token[1:], taken)
            element.set(
                "objects",
                " ".join(
                    f"#{mapping.get(token[1:], token[1:])}" if token.startswith("#") else token
                    for token in tokens
                ),
            )


class DexpiXmlSerializer(
    AbstractTreeReferenceSerializer[DexpiXmlDeserializationElement, DexpiXmlSerializationElement]
):
    """Serializer for the DEXPI XML tree-reference format.

    Carriage returns in string data attributes are written as ``&#13;`` and survive
    the round trip unchanged. The remaining C0 control characters -- everything below
    ``U+0020`` except tab, line feed and carriage return -- have no representation in
    XML 1.0, as a literal or as a character reference, so export raises ``ValueError``
    naming the attribute and the offending code point rather than writing a file that
    cannot be read back. ``JsonSerializer`` has no such restriction.

    **A document's ids are the schema's, not always the model's.** The DEXPI XML schema takes
    an id only as ``[A-Za-z_][A-Za-z_0-9]*``, so a document is written with every other id
    rewritten (`schema_safe_ids`), and every ``#id`` reference with it: each illegal
    character becomes ``_``, an id that would not start legally is prefixed ``id_``, and a
    clash takes a numeric suffix. A Proteus id ``Tank-1`` is written ``Tank_1``, and a bare
    UUID ``6ab8...-...`` as ``id_6ab8..._...``. An id the schema accepts is written as it is.
    The model is not changed, but a model written as DEXPI XML and read back has the rewritten
    ids: the format has nowhere to keep the original. `JsonSerializer` writes the ids as they
    are. A caller who keys anything on ids -- a database, links between models -- and writes
    DEXPI XML gets the mapping from ``schema_safe_ids(ids)``, given the model's ids in the order
    the document holds them (the order only decides the suffix of two ids that clash). Only a
    whole document is rewritten; a fragment (``export_to_string(top_level=False)`` of an
    element) keeps its ids.

    DEXPI profiles (ADR 0004, stage 5) are read and written with a schema registry
    (``schema_registry=``): a document binds the profiles its ``<Import>``s name, and their
    classes, extension values and literals are read and written losslessly, spelled
    ``prefix/Package.Name`` (`pydexpi.loaders.xml_profiles`). Without a registry, a model that
    holds profile information -- extension values, objects of a profile class, a bound profile
    -- is refused with a `pydexpi.profiles.ProfileExportError` (decision 9), and `export_lossy`
    writes it without that information and reports everything left out.
    """

    def __init__(
        self,
        id_canonicalization: bool = False,
        export_metadata: DexpiXmlModelMetadata | None = None,
        indent: int = 2,
        strict: bool = True,
        schema_registry: SchemaRegistry | None = None,
        omit_ids: Collection[str] = (),
    ) -> None:
        """Initialize a new XML serializer.

        Parameters
        ----------
        id_canonicalization : bool, optional
            Whether to perform ID canonicalization for reference attributes during serialization.
            If True, list attributes will be sorted by ID. Default is False.
        export_metadata : DexpiXmlModelMetadata | None, optional
            Metadata for the DEXPI XML model document. If not provided, default metadata
            with Core, Plant, and Process imports will be used.
        indent : int, optional
            Number of spaces to use for indentation in the output XML. Default is 2.
        strict : bool, optional
            Whether an object omitting a mandatory DEXPI attribute is discarded on load. Pass
            False to load such objects anyway, recording each omission as an error - needed for
            real process files, which routinely omit the mandatory `Identifier`. See
            `TreeReferenceLoader.__init__`. Default is True. It also decides how a document's
            profile information that cannot be read is treated (ADR 0004, X2, X3): a strict
            load refuses the document, a lenient one reports each value and leaves it out.
        schema_registry : SchemaRegistry | None, optional
            The `pydexpi.profiles.SchemaRegistry` DEXPI profiles are read and written with.
            A document binds the profiles its ``<Import>``s name, which the registry must hold;
            it is read with, bound to and checked against those, spelled with its own
            prefixes. A model is written with every profile it uses imported under the
            registry's prefixes. Default is None: standard DEXPI only, as before.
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
            If *omit_ids* is given with *id_canonicalization*.
        """
        super().__init__(
            id_canonicalization=id_canonicalization,
            strict=strict,
            schema_registry=schema_registry,
            omit_ids=omit_ids,
        )
        self.schema_registry = schema_registry
        self.metadata = export_metadata or DexpiXmlModelMetadata()
        self.indent = indent

    @property
    def file_extension(self) -> str:
        """Return file extension for XML serialization."""
        return ".xml"

    def get_loader_element_type(self) -> type[DexpiXmlDeserializationElement]:
        """Return DexpiXmlDeserializationElement as deserialization element used by this loader."""
        return DexpiXmlDeserializationElement

    def prepare_document(
        self, element: DexpiXmlDeserializationElement, error_registry: ErrorRegistry
    ) -> DexpiXmlDeserializationElement | None:
        """Read a DEXPI 2.0 document as DEXPI 2.0.1, on its parsed tree, before it is built.

        The version is the one the document's ``<Import>`` URIs declare; see
        `pydexpi.loaders.compat.dexpi_2_0_to_2_0_1` for what is converted and how each step is
        reported. A 2.0.1 document is built as parsed.

        Returns
        -------
        DexpiXmlDeserializationElement | None
            *element*, converted in place; or None when the loader is strict and the document
            holds something 2.0.1 cannot represent without copying or dropping it.
        """
        # Imported here: the conversion module reads XML through this module's element type, so
        # importing it at the top would be circular.
        from pydexpi.loaders.compat.dexpi_2_0_to_2_0_1 import upgrade_xml_document

        converted = upgrade_xml_document(
            element.element, strict=self.loader.strict, registry=error_registry
        )
        return element if converted else None

    def _load_document(self, element: DexpiXmlDeserializationElement) -> EngineeringModel | None:
        """Build a document's model with the DEXPI profiles its ``<Import>``s bind; see
        `pydexpi.loaders.xml_profiles.load_document`."""
        from pydexpi.loaders.xml_profiles import load_document

        return load_document(self, element)  # type: ignore[return-value]

    def export_to_string(self, model: PyDexpiBaseModel) -> str:
        """Write a model as a DEXPI XML document; see the base class.

        ``export_to_bytes``, ``export_to_stream`` and ``save`` write through here. A model
        with DEXPI profile information is written with it, given a schema registry holding its
        profiles (`pydexpi.loaders.xml_profiles.write_document`); a model without any is
        written as before, byte for byte.

        Raises
        ------
        pydexpi.profiles.ProfileExportError
            If the model holds profile information and the serializer has no schema registry
            holding its profiles; nothing is written. `export_lossy` writes it without and
            reports what it leaves out.
        pydexpi.profiles.ProfileError
            If its object graph is broken where extension properties are involved
            (`refuse_broken_graph`): no document of it would read back.
        """
        refuse_broken_graph("The DEXPI XML writer", model)
        issues = profile_information(model)
        if not issues:
            return super().export_to_string(model)
        if self.serializer.omit_ids:
            raise ValueError(KEEPS_ITS_IDS)
        if self.schema_registry is None:
            raise ProfileExportError(
                issues,
                " Pass the schema registry of its profiles (DexpiXmlSerializer("
                "schema_registry=...)) to write it; DexpiXmlSerializer.export_lossy writes it "
                "without and reports what it leaves out, where a standard document can hold "
                "the model.",
            )
        from pydexpi.loaders.xml_profiles import write_document

        return write_document(self, stamp_exported_model(model), issues)

    def export_lossy(self, model: PyDexpiBaseModel) -> LossyXmlExport:
        """Write a model as DEXPI XML without its profile information, and report what that cost.

        The explicit opt-in of decision 9 of ADR 0004. Extension values are left out, and an
        object of a profile class is written as the nearest concrete DEXPI class it derives from
        that fits every attribute it is composed or referred to in (R7). The model is not changed.
        For a model without profile information the document is the one `export_to_string`
        writes, and the report is empty.

        Parameters
        ----------
        model : PyDexpiBaseModel
            The model to write.

        Returns
        -------
        LossyXmlExport
            The document, as ``text``, and the `XmlLossReport`, as ``report``.

        Raises
        ------
        pydexpi.profiles.ProfileExportError
            If an object of a profile class has no concrete DEXPI class it could be written as.
        """
        if not profile_information(model):
            return LossyXmlExport(super().export_to_string(model), XmlLossReport())
        written, report = standard_copy(model)
        return LossyXmlExport(super().export_to_string(written), report)

    def serializer_element_factory(self) -> DexpiXmlSerializationElement:
        """Instantiate a new DexpiXmlSerializationElement with metadata for serialization."""
        return DexpiXmlSerializationElement(metadata=self.metadata, indent=self.indent)

    @classmethod
    def validate_xml_schema(cls, xml_path: Path, xsd_path: Path) -> None:
        """Validate the XML file against the DEXPI XML Schema.

        Parameters
        ----------
        xml_path : Path
            Path to the XML file to validate.
        xsd_path : Path
            Path to the XSD file to validate against.

        Raises
        ------
        etree.DocumentInvalid
            If the XML file does not conform to the DEXPI XML Schema.
        """
        # The document being validated is untrusted input and gets the hardened parser; the schema
        # is content shipped with pyDEXPI and is read by the loader that its internal DTD needs.
        schema = load_xml_schema(xsd_path)
        schema.assertValid(parse_xml_file(xml_path))
