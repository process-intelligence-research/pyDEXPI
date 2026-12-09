"""DEXPI profiles in DEXPI XML (ADR 0004, stage 5: X1-X4).

How a DEXPI XML document carries profile information, as `DexpiXmlSerializer` reads and writes
it with a schema registry. The conventions are pyDEXPI's choice where the DEXPI specification
is open, and *provisional* (ADR 0004, questions 1, 2 and 6):

- **Imports bind the document (X3).** An ``<Import prefix source/>`` whose ``source`` is the
  versioned URI of a profile the registry holds binds the prefix to that profile, and the
  document to it: the document is read with, bound to and checked against the profiles it
  imports and only those (R8), spelled with its own prefixes; a profile imported under two
  prefixes is bound under both. An import of a DEXPI model (``https://data.dexpi.org/models/...``,
  ``.../meta/...``, or under a DEXPI model's name) is standard. Any other import is not exact:
  an unversioned ``source`` that the URI of exactly one loaded profile extends is refused by a
  strict load, which names that URI, and bound to it with a WARNING by a lenient one. A
  ``source`` naming no loaded profile, where a name uses its prefix (a type, a property, a
  literal, a name reference among a reference's objects), is a profile the registry lacks: a
  strict load refuses the document, and a lenient one reports the import and each name, leaves
  out each value, and reads a type or a standard literal by its last segments, as before
  profiles. An import no name uses is read past, as another vendor's model may be imported. A
  prefix imported twice from different sources is refused by a strict load where a name uses
  it, and is a WARNING otherwise, the prefix left unbound.
- **Without profiles, nothing changes.** Without a registry, and for every name whose prefix is
  neither bound to a loaded profile nor one of the cases above, a document reads exactly as
  before profiles: a type by its last segment, a property spelled with a prefix through the
  standard fields, which report it as no attribute of the class, a WARNING.
- **Spelling (X2).** A class of a profile is ``type="<prefix>/<Package>.<Class>"``, an
  extension property ``property="<prefix>/<Package>.<Owner>.<Property>"``, a literal of a
  profile's enumeration ``<DataReference data="<prefix>/<Package>.<Enumeration>.<Literal>"/>``:
  the full name reference, which names one thing whatever else the profiles declare. Reading
  also takes the short ``<prefix>/<Name>`` where it names one class, or one property that
  applies to the object's class, and a bare name on an object of a profile class where it names
  one property that class or a profile supertype declares itself and no standard field of the
  object has that name: DEXPI's own convention for a class's properties. A short form naming
  several is refused by a strict load, naming each full form, and reported and left out by a
  lenient one. Any other bare name is a standard property: an unknown one is reported as
  standard reading reports it (a WARNING), with a suggestion of the prefixed form where one
  matches. A name spelled with a bound profile's prefix is never read as a standard field. The
  qualified form ``<model uri>#<path>`` is JSON's, not read in XML.
- **Values are typed (X4).** A data value is the XSD element of its type (``String``,
  ``DateTime``, ``Double``, ``Integer``, ``Boolean``, a ``DataReference``, an
  ``AggregatedDataValue``, ``Undefined``), several values one ``<Data>`` with an element each.
  A composition is a ``<Components>`` of ``<Object>``s, built by the loader in the document's
  one id space; a reference a ``<References objects="#id ...">``, resolved in that id space after
  the load. A token without ``#`` is a name reference to reference data of a profile model, a
  named ``<Object>`` of it (X8, option R-b): read as the `ProfileDatum` that names it, spelled
  ``<prefix>/<path>``, or ``<prefix>/<name>`` where one datum of the profile has that name, and
  never as an id. The writer writes a datum's full form, ``<prefix>/<path>``.

A value is paired with the object built from the element it is written in, never by id, and
set through the registry, which checks it (R3). Every value that cannot be read is an ERROR with
its line and its XML as the entry's content; a strict load with any returns no model.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from lxml import etree

from pydexpi.loaders.error_registry import ErrorLevels
from pydexpi.loaders.source_location import source_location_from_xml_element
from pydexpi.loaders.tree_ref_base.exporter import TreeReferenceExporter, _canonical_sort_key
from pydexpi.profiles.classes import profile_class_key
from pydexpi.profiles.errors import ProfileError, ProfileExportError, ProfileIssue
from pydexpi.profiles.guard import composed_objects, holders, reachable_objects, used_profiles
from pydexpi.profiles.identity import QualifiedName
from pydexpi.profiles.value_types import ProfileDatum, ProfileLiteral
from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes._base import (
    PyDexpiBaseModel,
    PyDexpiDataTypeBaseModel,
    extension_container,
    replace_extension_container,
)
from pydexpi.pydexpi_classes.pydexpi_classes import Undefined

if TYPE_CHECKING:
    from pydexpi.loaders.xml_serializer import (
        DexpiXmlDeserializationElement,
        DexpiXmlSerializationElement,
        DexpiXmlSerializer,
    )
    from pydexpi.profiles.registry import SchemaRegistry
    from pydexpi.profiles.schema import ExtensionProperty

__all__ = ["XmlProfileContext", "XmlSpelling", "bind_document", "load_document", "write_document"]

#: The sources of DEXPI's own models: ``https://data.dexpi.org/models/<version>/<Model>.xml``,
#: and the metamodel's ``https://data.dexpi.org/meta/<version>/Builtin``.
_DEXPI_SOURCE = re.compile(r"https?://data\.dexpi\.org/(models|meta)/")
#: The prefixes DEXPI's own files use: read as standard whatever their source.
_DEXPI_NAMES = frozenset({"Core", "Plant", "Process", "Builtin", "MetaData"})
#: The tags of an object's property elements.
_PROPERTY_TAGS = ("Components", "Data", "References")
#: The attributes that hold name references, a prefix's uses (X3).
_NAMED_ATTRIBUTES = ("type", "property", "data")


@dataclass
class XmlProfileContext:
    """How one DEXPI XML document spells DEXPI profiles: what its ``<Import>``s bind.

    Attributes
    ----------
    registry : SchemaRegistry | None
        The registry of the profiles the document binds, spelled with its prefixes
        (`SchemaRegistry._for_document`); None when it binds none, and is standard DEXPI.
    prefixes : dict[str, str]
        Each prefix bound to a profile, and the profile's URI.
    aliases : dict[str, str]
        A second prefix of a profile the document imports twice, and the prefix its registry
        spells it with.
    unbound : dict[str, str]
        Each prefix whose names are reported and not read, and why, phrased to follow the name:
        an import of a profile the registry lacks, or a prefix imported twice, in a lenient load.
    problems : list[tuple[etree._Element, str]]
        The objects whose type does not resolve, or is spelled with an unbound prefix, and why;
        each is reported after the load, and refuses a strict load.
    notices : list[tuple[str, str, etree._Element]]
        What the imports themselves are reported as, level and message, after the load.
    """

    registry: SchemaRegistry | None = None
    prefixes: dict[str, str] = field(default_factory=dict)
    aliases: dict[str, str] = field(default_factory=dict)
    unbound: dict[str, str] = field(default_factory=dict)
    problems: list[tuple[etree._Element, str]] = field(default_factory=list)
    notices: list[tuple[str, str, etree._Element]] = field(default_factory=list)

    def state(self, prefix: str) -> str:
        """``"profile"``, ``"unbound"`` or ``"standard"``: what the names spelled with *prefix*
        are. Standard is every prefix of a document without profiles, and every prefix neither
        bound to a profile nor unbound: read as before profiles."""
        if prefix in self.prefixes and self.registry is not None:
            return "profile"
        if prefix in self.unbound:
            return "unbound"
        return "standard"

    def why(self, prefix: str) -> str:
        """Why the names spelled with an unbound *prefix* are not read."""
        return self.unbound.get(prefix, f"has the prefix {prefix!r}, which names no profile")

    def canonical(self, name: str) -> str:
        """*name* spelled with the prefix the document's registry spells its profile with: a
        second prefix of a profile imported twice is the first."""
        prefix, slash, rest = name.partition("/")
        return f"{self.aliases[prefix]}/{rest}" if slash and prefix in self.aliases else name

    def class_token(
        self, xml_type: str | None, element: etree._Element, standard: Callable[[str], str]
    ) -> str:
        """The class token of an object's *xml_type* for the loader: a class of a profile by
        its qualified name (`SchemaRegistry._class_token`) where its prefix is bound to a
        profile; any other as *standard* reads it, by its last segment, as before profiles,
        whatever its prefix -- reported where the prefix is unbound. A type spelled with a
        profile's prefix that names no single class of it is returned as it is, which names no
        class, and why is recorded in `problems`."""
        prefix, slash, _ = (xml_type or "").partition("/")
        state = self.state(prefix) if slash else "standard"
        if state == "unbound":
            self.problems.append(
                (element, f"its type {xml_type!r} {self.why(prefix)}; it is read as standard")
            )
        if state != "profile":
            return standard(xml_type or "")
        try:
            found = self.registry.profile_class(self.canonical(str(xml_type)))  # type: ignore[union-attr]
        except ProfileError as error:
            self.problems.append((element, f"its type {xml_type!r}: {error}"))
            return str(xml_type)
        return self.registry._class_token(found)  # type: ignore[union-attr]

    def resolve_property(self, name: str, dexpi_class: type) -> ExtensionProperty:
        """The extension property *name* names on an object of *dexpi_class* (X2).

        Raises
        ------
        ValueError
            Saying why it names none, or names several.
        """
        prefix, slash, _ = name.partition("/")
        if not slash:  # a bare name a profile class declares
            declared = self.registry._declared(name, dexpi_class) if self.registry else []
            if len(declared) == 1:
                return declared[0]
            if declared:
                raise ProfileError(
                    f"{name!r} names more than one property the class declares: "
                    f"{', '.join(p.spelling for p in declared)}. Write the full form."
                )
            raise ProfileError(f"{name!r} names no extension property of the object.")
        if self.state(prefix) == "profile":
            return self.registry.property(self.canonical(name), dexpi_class)  # type: ignore[union-attr]
        # A standard prefix is standard reading's (`_is_extension`), so it is unbound here.
        raise ProfileError(f"{name!r} {self.why(prefix)}.")


def bind_document(
    model_root: etree._Element, schema_registry: SchemaRegistry | None, strict: bool
) -> XmlProfileContext | str:
    """What the ``<Import>``s of a document's ``Model`` bind (X3), or why it is refused.

    Without a registry nothing is bound and nothing is refused: the document is read as before
    profiles.

    Returns
    -------
    XmlProfileContext | str
        The document's context; or the message of its refusal: by a strict load, for every
        import that binds no profile exactly and a name uses, and by any load, where the
        registry cannot read the profiles it binds together.
    """
    context = XmlProfileContext()
    if model_root.tag != "Model" or schema_registry is None:
        return context
    from pydexpi.profiles.registry import _RESERVED_PREFIXES

    held = {uri: prefix for prefix, uri in schema_registry.prefixes.items()}
    used = _spelled_prefixes(model_root)
    imports: dict[str, list[tuple[etree._Element, str]]] = {}
    for element in model_root.iterchildren("Import"):
        prefix, source = element.get("prefix"), element.get("source")
        if prefix and source:  # nothing is spelled with one lacking either, as before
            imports.setdefault(prefix, []).append((element, source))
    refusals: list[str] = []
    bound: dict[str, str] = {}  # profile uri -> the document's (first) prefix
    for prefix, given in imports.items():
        element, source = given[0]
        where = f"line {element.sourceline}: <Import prefix={prefix!r} source={source!r}>"
        sources = list(dict.fromkeys(source for _, source in given))
        standard = prefix in _DEXPI_NAMES or all(
            _DEXPI_SOURCE.match(s) and s not in held for s in sources
        )
        if len(sources) > 1 and not standard:
            twice = (
                f"line {given[1][0].sourceline}: the prefix {prefix!r} is imported a second "
                f"time, from {sources[1]} after {sources[0]}"
            )
            if strict and prefix in used:
                refusals.append(f"{twice}, and names use it: which one they mean is not known.")
                continue
            context.notices.append(
                (ErrorLevels.WARNING, f"{twice}; the prefix is bound to neither.", given[1][0])
            )
            if prefix in used:
                context.unbound[prefix] = f"has the prefix {prefix!r}, which is imported twice"
            continue
        if source in held:
            if prefix in _RESERVED_PREFIXES:
                refusals.append(
                    f"{where} imports the profile {source} under {prefix!r}, which is the name "
                    f"of a DEXPI model, DEXPI's own: pyDEXPI spells no profile with it. Import "
                    f"the profile under another prefix."
                )
                continue
            if source in bound:  # a profile under a second prefix: bound under both
                context.aliases[prefix] = bound[source]
            else:
                bound[source] = prefix
            context.prefixes[prefix] = source
            continue
        if standard:
            continue
        extending = sorted(uri for uri in held if uri.startswith(source.rstrip("/") + "/"))
        if len(extending) == 1:
            if strict:
                refusals.append(
                    f"{where} names no version: the loaded profile {extending[0]} extends it. "
                    f"Import {extending[0]} itself; a lenient load reads it as that profile."
                )
                continue
            if extending[0] in bound:
                context.aliases[prefix] = bound[extending[0]]
            else:
                bound[extending[0]] = prefix
            context.prefixes[prefix] = extending[0]
            context.notices.append(
                (
                    ErrorLevels.WARNING,
                    (
                        f"{where} names no version, and is read as the loaded profile "
                        f"{extending[0]}, whose URI extends it."
                    ),
                    element,
                )
            )
            continue
        if prefix not in used:
            continue  # another vendor's model, perhaps: read past, as before profiles
        if extending:
            reason = (
                f"names no profile the schema registry holds, and the loaded profiles "
                f"{', '.join(extending)} each extend it"
            )
        else:
            reason = (
                f"names no DEXPI model and no profile the schema registry holds (loaded: "
                f"{', '.join(held) or 'none'}); nothing is fetched"
            )
        if strict:
            refusals.append(f"{where} {reason}, and names use its prefix.")
            continue
        context.unbound[prefix] = f"has the prefix {prefix!r}, whose <Import> {reason}"
        context.notices.append(
            (
                ErrorLevels.ERROR,
                (
                    f"{where} {reason}: each name spelled with {prefix}/ is reported, a value "
                    f"left out, a type or literal read by its last segments."
                ),
                element,
            )
        )
    if refusals:
        return " ".join(refusals)
    if bound:
        try:
            context.registry = schema_registry._for_document(bound)
        except ProfileError as error:
            return str(error)
    return context


def _spelled_prefixes(model_root: etree._Element) -> set[str]:
    """The prefixes a document spells names with: in a ``type``, a ``property``, the ``data``
    of a ``DataReference``, and a name reference among a reference's ``objects`` (X3)."""
    found: set[str] = set()
    for element in model_root.iter(etree.Element):
        for attribute in _NAMED_ATTRIBUTES:
            text = element.get(attribute)
            if text and "/" in text:
                found.add(text.partition("/")[0])
        for token in (element.get("objects") or element.get("object") or "").split():
            if not token.startswith("#") and "/" in token:
                found.add(token.partition("/")[0])
    return found


def profile_spellings(model_root: etree._Element) -> list[tuple[str, str]]:
    """``(prefix, source)`` of each import of a source that is no DEXPI model whose prefix the
    document's types or property names use: what a reader without profiles reads as something
    else, as before profiles, since it cannot tell a profile from another vendor's model. For
    the command line, which refuses such a document without ``--profile`` or ``--lenient``."""
    if model_root.tag != "Model":
        return []
    foreign: dict[str, str] = {}
    for element in model_root.iterchildren("Import"):
        prefix, source = element.get("prefix") or "", element.get("source") or ""
        if prefix and prefix not in _DEXPI_NAMES and not _DEXPI_SOURCE.match(source):
            foreign.setdefault(prefix, source)
    if not foreign:
        return []
    used = {
        text.partition("/")[0]
        for element in model_root.iter(etree.Element)
        for attribute in ("type", "property")
        if "/" in (text := element.get(attribute) or "")
    }
    return [(prefix, foreign[prefix]) for prefix in sorted(used & set(foreign))]


def load_document(
    serializer: DexpiXmlSerializer, element: DexpiXmlDeserializationElement
) -> PyDexpiBaseModel | None:
    """Build a document's model with the profiles its ``<Import>``s bind (X1, X3).

    The document's classes are resolved through those profiles, its extension values set
    through them after the load (`_set_extensions`), and the model bound to and checked
    against them (R3, R8). A strict load returns None where a profile's name or value cannot
    be read, or a profile constraint is not met; a lenient one reports each and leaves it out.
    """
    loader = serializer.loader
    strict = loader.strict
    model_root = element.element.getroottree().getroot()
    context = bind_document(model_root, serializer.schema_registry, strict)
    if isinstance(context, str):
        loader.reset()
        loader.error_registry.register_error(
            message=f"Not loaded: {context}",
            level=ErrorLevels.CRITICAL,
            **_located(model_root),
        )
        return None
    # The one route of the document's registry to the loader and the root element; what the
    # root composes inherits it.
    element.context = context
    loader.schema_registry = context.registry
    root = loader.load(element, prepare=serializer.prepare_document)
    for level, message, where in context.notices:
        loader.error_registry.register_error(message=message, level=level, **_located(where))
    if root is None or not isinstance(root, PyDexpiBaseModel):
        return root
    for element_of, problem in context.problems:
        loader.error_registry.register_error(
            message=f"Object {element_of.get('id')}: {problem}.",
            level=ErrorLevels.ERROR,
            object_id=element_of.get("id"),
            content=etree.tostring(element_of, encoding="unicode", with_tail=False),
            **_located(element_of),
        )
    failed = len(context.problems) + _report_unbound_literals(loader, model_root, context)
    failed += _set_extensions(serializer, context)
    failed += _leave_out_references(serializer, root)
    if context.registry is not None:
        return loader._checked_against_profiles(root, failed)
    if failed and strict:
        loader.error_registry.register_error(
            message=(
                f"Not loaded: the document writes {failed} name(s) or value(s) of DEXPI profiles "
                f"that it binds no profile to read with; the ERROR entries name each."
            ),
            level=ErrorLevels.CRITICAL,
        )
        return None
    return root


def _report_unbound_literals(
    loader: Any, model_root: etree._Element, context: XmlProfileContext
) -> int:
    """An ERROR for each literal of a standard property spelled with an unbound prefix, which
    the standard fields read by its last segments, as before profiles (X3); how many."""
    if not context.unbound:
        return 0
    count = 0
    for reference in model_root.iter("DataReference"):
        prefix, slash, _ = (reference.get("data") or "").partition("/")
        if not slash or context.state(prefix) != "unbound":
            continue
        holder = reference.getparent()  # the object's own <Data> it is a value of
        while holder is not None and not (
            holder.tag == "Data"
            and (holder.getparent() is None or holder.getparent().tag == "Object")
        ):
            holder = holder.getparent()
        name = (holder.get("property") if holder is not None else None) or ""
        if "/" in name and context.state(name.partition("/")[0]) != "standard":
            continue  # an extension's literal: reported with its value
        owner = reference
        while owner is not None and not (owner.tag == "Object" and owner.get("id")):
            owner = owner.getparent()
        object_id = owner.get("id") if owner is not None else None
        loader.error_registry.register_error(
            message=(
                f"Object {object_id}: the literal {reference.get('data')!r} "
                f"{context.why(prefix)}; it is read by its last segments, as standard."
            ),
            level=ErrorLevels.ERROR,
            object_id=object_id,
            content=etree.tostring(reference, encoding="unicode", with_tail=False),
            **_located(reference),
        )
        count += 1
    return count


def _reference_key(item: Any) -> str:
    """The sort key of a referred object, its id, or of a datum, its qualified name (X8)."""
    return str(item) if isinstance(item, ProfileDatum) else str(item.id)


def _located(element: etree._Element) -> dict[str, Any]:
    location = source_location_from_xml_element(element)
    return {"element": location.element, "xpath": location.xpath, "line": location.line}


def _set_extensions(serializer: DexpiXmlSerializer, context: XmlProfileContext) -> int:
    """Read each extension property element of each object built and set its value through
    the document's registry, which checks it; report each that does not fit. Returns how many
    did not."""
    loader = serializer.loader
    registry = context.registry
    failed = 0
    built = sorted(loader.built_elements, key=lambda pair: pair[0].element.sourceline or 0)
    # The object built from each <Object>: the elements are held by the loader's builders for
    # the whole pass, so each node keeps its one proxy, and the pairing is exact.
    objects_of = {id(wrapper.element): obj for wrapper, obj in built}
    for wrapper, obj in built:
        groups: dict[QualifiedName, tuple[ExtensionProperty, list[Any], list[etree._Element]]] = {}
        for child in wrapper.extension_elements():
            name = str(child.get("property"))
            try:
                prop = context.resolve_property(name, type(obj))
                values = _read_values(child, prop, wrapper, serializer, context, objects_of)
            except ValueError as error:
                _report(loader, obj, child, str(error))
                failed += 1
                continue
            held = groups.setdefault(prop.identity, (prop, [], []))
            held[1].extend(values)
            held[2].append(child)
        for prop, values, elements in groups.values():
            # A property given in several elements holds all of their values; several for a
            # property of one value are refused, never cut to one. None is no value, which the
            # profile's lower bound then judges (N2).
            spelled = str(elements[0].get("property"))
            if not prop.many and len(values) > 1:
                _report(
                    loader,
                    obj,
                    elements[0],
                    f"{spelled} holds one value, and the document gives {len(values)}"
                    f"{f' in {len(elements)} elements' if len(elements) > 1 else ''}.",
                )
                failed += 1
                continue
            read = values if prop.many else (values[0] if values else None)
            try:
                registry._set(obj, prop, registry._checked(obj, prop, read, spelled))  # type: ignore[union-attr]
            except ValueError as error:
                _report(loader, obj, elements[0], str(error))
                failed += 1
    return failed


def _report(loader: Any, obj: PyDexpiBaseModel, element: etree._Element, message: str) -> None:
    """An ERROR for a value left out, with its line and its XML as the entry's content."""
    loader.error_registry.register_error(
        message=f"Object {obj.id}: {message}",
        level=ErrorLevels.ERROR,
        object_id=obj.id,
        content=etree.tostring(element, encoding="unicode", with_tail=False),
        **_located(element),
    )


def _read_values(
    element: etree._Element,
    prop: ExtensionProperty,
    wrapper: DexpiXmlDeserializationElement,
    serializer: DexpiXmlSerializer,
    context: XmlProfileContext,
    objects_of: dict[int, PyDexpiBaseModel],
) -> list[Any]:
    """The values one property element gives, in document order (X4); ValueError where an
    element does not fit the property's category, or a value cannot be read."""
    tag = element.tag
    stray = _stray_text(element)
    if stray is not None:
        raise ValueError(
            f"{prop.spelling}: <{tag}> holds the text {stray!r}, which is no value: each value "
            f"is an element of its own"
            + (", and a reference's ids are its objects attribute." if tag == "References" else ".")
        )
    if prop.category == "data":
        if tag != "Data":
            raise ValueError(
                f"{prop.spelling} is a data property, written as a <Data>, not <{tag}>."
            )
        return [
            _data_value(child, prop, wrapper, context)
            for child in element.iterchildren(etree.Element)
        ]
    if prop.category == "composition":
        if tag != "Components" or element.find("ObjectReference") is not None:
            raise ValueError(
                f"{prop.spelling} is a composition property, written as a <Components> of "
                f"<Object>s, not <{tag}>"
                + (" with an <ObjectReference>." if tag == "Components" else ".")
            )
        # The objects built from this element's <Object>s, in document order; one that could
        # not be built the loader has reported.
        return [
            objects_of[id(child)]
            for child in element.iterchildren("Object")
            if id(child) in objects_of
        ]
    if tag == "References":
        tokens = (element.get("objects") or "").split()
    elif tag == "Components" and element.find("Object") is None:
        tokens = [str(item.get("object") or "") for item in element.iterchildren("ObjectReference")]
    else:
        raise ValueError(
            f"{prop.spelling} is a reference property, written as a <References>, not <{tag}>."
        )
    return [_referred(token, prop, serializer, context) for token in tokens]


def _stray_text(element: etree._Element) -> str | None:
    """Text of *element* outside its child elements that is not layout whitespace, which a
    property element never holds; None where there is none (M3)."""
    for text in (element.text, *(child.tail for child in element)):
        if text and text.strip():
            return text.strip()
    return None


def _leave_out_references(serializer: DexpiXmlSerializer, root: PyDexpiBaseModel) -> int:
    """Leave out, and report, each extension reference to an object built from the document
    that the model does not compose: one an extension composition held that was refused and
    left out, so that the model a lenient load returns holds no reference out of it, which no
    writer accepts (S4). Returns how many."""
    loader = serializer.loader
    in_model = {id(obj) for obj in composed_objects(root)}
    left_out = {id(obj) for _, obj in loader.built_elements if id(obj) not in in_model}
    if not left_out:
        return 0
    count = 0
    for wrapper, obj in loader.built_elements:
        if id(obj) not in in_model or obj.__pydantic_private__ is None:
            continue
        container = extension_container(obj)
        for name in list(container or ()):
            kind = container.kind(name)  # type: ignore[union-attr]
            if kind.category != "reference":
                continue
            value = container[name]  # type: ignore[index]
            items = value if isinstance(value, tuple) else (value,)
            gone = [item for item in items if id(item) in left_out]
            if not gone:
                continue
            kept = tuple(item for item in items if id(item) not in left_out)
            stored = (kept or None) if isinstance(value, tuple) else None
            replace_extension_container(obj, container.replaced(name, stored, kind))  # type: ignore[union-attr]
            container = extension_container(obj)
            for target in gone:
                loader.error_registry.register_error(
                    message=(
                        f"Object {obj.id}: its reference {name} to {type(target).__name__} "
                        f"{target.id} is left out: that object is left out, its composition "
                        f"not read."
                    ),
                    level=ErrorLevels.ERROR,
                    object_id=obj.id,
                    **_located(wrapper.element),
                )
                count += 1
    return count


def _referred(
    token: str, prop: ExtensionProperty, serializer: DexpiXmlSerializer, context: XmlProfileContext
) -> Any:
    """The object a reference token names in the document's one id space (X4), or the datum of
    reference data a name reference names (X8, R-b).

    A token without ``#`` is a name reference: to a named ``<Object>`` of a profile model the
    document imports, spelled with the document's prefix; read as its `ProfileDatum`, never as
    an id.
    """
    if not token.startswith("#"):
        prefix, slash, _ = token.partition("/")
        if not slash or context.state(prefix) != "profile":
            reason = (
                context.why(prefix)
                if slash and context.state(prefix) == "unbound"
                else "names no profile the document imports"
            )
            raise ValueError(
                f"{prop.spelling}: {token!r} is a name reference to reference data of a profile "
                f"model (ADR 0004, X8), and {reason}; it is not read as an id."
            )
        try:
            return context.registry.reference_data(context.canonical(token))  # type: ignore[union-attr]
        except ProfileError as error:
            raise ValueError(f"{prop.spelling}: {error}") from None
    found = serializer.loader.object_registry.get(token[1:])
    if not isinstance(found, PyDexpiBaseModel):
        raise ValueError(  # noqa: TRY004 -- every value that does not fit is reported alike
            f"{prop.spelling}: no object of the document has the id {token[1:]!r}."
        )
    return found


def _data_value(
    element: etree._Element,
    prop: ExtensionProperty,
    wrapper: DexpiXmlDeserializationElement,
    context: XmlProfileContext,
) -> Any:
    """One value of a ``<Data>``, read by its element (X4)."""
    tag = element.tag
    if tag == "DataReference":
        text = str(element.get("data") or "")
        prefix, slash, _ = text.partition("/")
        if slash and context.state(prefix) == "profile":
            return context.registry.literal(context.canonical(text))  # type: ignore[union-attr]
        if slash and context.state(prefix) == "unbound":
            raise ValueError(f"{prop.spelling}: the literal {text!r} {context.why(prefix)}.")
        try:
            return wrapper._unpack_data_reference(text)
        except (NotImplementedError, ValueError) as error:
            raise ValueError(f"{prop.spelling}: {text!r} is no literal: {error}") from None
    if tag in ("AggregatedDataValue", "Undefined"):
        return _data_type_value(type(wrapper)(element), prop)
    if tag not in ("Boolean", "DateTime", "Double", "Integer", "String"):
        raise ValueError(f"{prop.spelling}: <{tag}> is no DEXPI data value.")
    try:
        value = wrapper._parse_attribute(element)
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"{prop.spelling}: <{tag}> {element.text!r} cannot be read: {error}"
        ) from None
    if tag == "DateTime" and not isinstance(
        value, datetime
    ):  # pragma: no cover - by _parse_attribute
        raise ValueError(f"{prop.spelling}: {element.text!r} is no date and time.")
    return value


def _data_type_value(element: DexpiXmlDeserializationElement, prop: ExtensionProperty) -> Any:
    """A data type value, an ``AggregatedDataValue`` or ``Undefined``, built as the loader
    builds a standard one; ValueError for anything it would report or leave out."""
    name = element.get_dexpi_class()
    cls = getattr(pydexpi_classes, name or "", None)
    if not (isinstance(cls, type) and issubclass(cls, (PyDexpiDataTypeBaseModel, Undefined))):
        raise ValueError(  # noqa: TRY004 -- reported with every value that does not fit
            f"{prop.spelling}: {element.element.get('type')!r} is no DEXPI data type."
        )
    if element.get_repeated_data_attributes():
        raise ValueError(f"{prop.spelling}: a {name} gives a single-valued attribute twice.")
    values: dict[str, Any] = {}
    for field_name, value in element.get_data_attributes().items():
        if field_name not in cls.model_fields:
            raise ValueError(f"{prop.spelling}: a {name} has no attribute {field_name!r}.")
        nested = [
            _data_type_value(item, prop) if isinstance(item, type(element)) else item
            for item in (value if isinstance(value, list) else [value])
        ]
        values[field_name] = nested if isinstance(value, list) else nested[0]
    try:
        return cls(**values)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{prop.spelling}: a {name} cannot be built: {error}") from None


# -- writing ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class XmlSpelling:
    """How a document written with a schema registry spells its profiles: each by the
    registry's prefix, in the full name reference form (X2)."""

    registry: SchemaRegistry
    prefixes: dict[str, str]  # profile uri -> prefix

    def _spelled(self, identity: QualifiedName) -> str:
        return f"{self.prefixes[identity.model_uri]}/{identity.path}"

    def profile_class(self, class_uri: str) -> type | None:
        """The class of a profile *class_uri* names, its qualified name; None for any other."""
        if "#" not in class_uri:
            return None
        found = self.registry._classes_by_uri.get(class_uri)
        key = profile_class_key(found) if found is not None else None
        return found if key is not None and key.identity.model_uri in self.prefixes else None

    def class_type(self, class_uri: str) -> str:
        """``prefix/Package.Class`` of a profile class, by its qualified name."""
        return self._spelled(QualifiedName.parse(class_uri))

    def property(self, identity: QualifiedName) -> str:
        """``prefix/Package.Owner.Property`` of an extension property."""
        return self._spelled(identity)

    def literal(self, literal: ProfileLiteral) -> str:
        """``prefix/Package.Enumeration.Literal`` of a literal of a profile's enumeration."""
        return self._spelled(literal.identity)

    def datum(self, datum: ProfileDatum) -> str:
        """``prefix/<path>`` of a datum of a profile's reference data (X8): the full form."""
        return self._spelled(datum.identity)


def write_document(
    serializer: DexpiXmlSerializer, model: PyDexpiBaseModel, issues: list[ProfileIssue]
) -> str:
    """A DEXPI XML document of *model*, its profile information included (X1).

    Every profile the model uses or is bound to, and every profile those import, is imported
    under the serializer's registry's prefixes, after the DEXPI models. An object of a profile
    class is written with its class's full name reference; an object's extension values follow
    its standard ones, in qualified-name order, each as one ``<Data>``, ``<References>`` or
    ``<Components>``; the objects an extension composes are written through the exporter's own
    walk. Ids go through the schema-safe mapping with the rest.

    Raises
    ------
    ProfileExportError
        If the registry does not hold a profile the model uses.
    ValueError
        If the serializer's metadata imports one of the prefixes for something else.
    """
    registry = serializer.schema_registry
    assert registry is not None  # the caller writes without a registry otherwise
    by_uri = {uri: prefix for prefix, uri in registry.prefixes.items()}
    uris = used_profiles(holders(reachable_objects(model)))
    missing = sorted(uris - set(by_uri))
    if missing:
        raise ProfileExportError(
            issues,
            f" The schema registry does not hold the profile(s) {', '.join(missing)} it uses; "
            f"pass one that does.",
        )
    models = {model.uri: model for model in registry.profiles}
    pending = list(uris)
    while pending:  # a document names each profile its profiles import (R8)
        for _, source in models[pending.pop()].imports:
            if source in by_uri and source not in uris:
                uris.add(source)
                pending.append(source)
    from pydexpi.loaders.xml_serializer import (
        DexpiXmlImport,
        DexpiXmlModelMetadata,
        DexpiXmlSerializationElement,
    )

    # A profile the export metadata imports already is spelled with its prefix there (S1);
    # every other with the registry's, imported after the DEXPI models.
    imports = list(serializer.metadata.imports)
    taken = {imp.prefix: imp.source for imp in imports}
    given = {imp.source: imp.prefix for imp in reversed(imports)}
    chosen: dict[str, str] = {}
    for uri in sorted(uris):
        if uri in given:
            chosen[uri] = given[uri]
            continue
        prefix = by_uri[uri]
        if prefix in taken:
            raise ValueError(
                f"Cannot export to DEXPI XML: the export metadata imports the prefix {prefix!r} "
                f"as {taken[prefix]}, which the schema registry spells the profile {uri} with."
            )
        # No class path of a DEXPI model starts with "<prefix>/", so the import never spells a
        # standard class.
        imports.append(DexpiXmlImport(prefix, f"{prefix}/", uri))
        chosen[uri] = prefix
    spelling = XmlSpelling(registry, chosen)
    metadata = DexpiXmlModelMetadata(serializer.metadata.name, serializer.metadata.uri, imports)

    def element() -> DexpiXmlSerializationElement:
        return DexpiXmlSerializationElement(metadata, serializer.indent, spelling)

    def extensions(obj: PyDexpiBaseModel, written: DexpiXmlSerializationElement) -> None:
        container = extension_container(obj) if obj.__pydantic_private__ is not None else None
        for name in container or ():
            value, kind = container[name], container.kind(name)  # type: ignore[index,union-attr]
            items = list(value) if isinstance(value, tuple) else [value]
            if isinstance(value, tuple) and exporter._sorts(obj, str(name)):
                objects = kind.category != "data"
                items.sort(key=_reference_key if objects else _canonical_sort_key)
            spelled = spelling.property(name)
            if kind.category == "composition":
                # Through `serialize`: a cycle through an extension composition was refused
                # before (`refuse_broken_graph`), and one of standard compositions below this
                # object is searched from it when the walk runs out of stack (#84).
                written.add_extension(
                    "Components", spelled, [exporter.serialize(item) for item in items]
                )
            elif kind.category == "reference":
                written.add_extension(
                    "References",
                    spelled,
                    [
                        spelling.datum(item) if isinstance(item, ProfileDatum) else f"#{item.id}"
                        for item in items
                    ],
                )
            else:
                written.add_extension(
                    "Data", spelled, [exporter._serialize_data_attribute(item) for item in items]
                )

    exporter: TreeReferenceExporter[DexpiXmlSerializationElement] = TreeReferenceExporter(
        serializer.serializer.id_canonicalization,
        element,
        standard_fields_only=True,
        object_hook=extensions,
    )
    _refuse_deep_composition(model)
    written = exporter.serialize(model)
    _refuse_deep_document(written.get_element())
    return written.export_to_string()


#: The deepest element a DEXPI XML reader accepts: libxml2's default, which pyDEXPI's hardened
#: parser keeps (`pydexpi.loaders.xml_parsing`). A deeper document is refused when read.
MAX_ELEMENT_DEPTH = 256


def _refuse_deep_composition(model: PyDexpiBaseModel) -> None:
    """Refuse, before anything is written, a model composed deeper than a document can be read:
    an object *n* compositions below the root sits at element depth 2 + 2n, its values deeper
    (N3). Walked iteratively, so that no depth of composition raises a RecursionError."""
    from pydexpi.profiles.guard import _extension_objects, composition_fields

    pending: list[tuple[Any, int]] = [(model, 0)]
    seen: set[int] = set()
    while pending:
        obj, level = pending.pop()
        if not isinstance(obj, PyDexpiBaseModel) or id(obj) in seen:
            continue
        seen.add(id(obj))
        if 2 + 2 * level > MAX_ELEMENT_DEPTH:
            _too_deep(type(obj).__name__, obj.id, 2 + 2 * level)
        for name in composition_fields(type(obj)):
            value = obj.__dict__.get(name)
            pending += [(item, level + 1) for item in (value if type(value) is list else [value])]
        pending += [(item, level + 1) for _, item in _extension_objects(obj, "composition")]


#: The elements one level deeper than a reader accepts, below the model's root object, which
#: sits at depth 2 under ``Model``: found by libxml2 in one XPath, without a walk in Python (B2).
_TOO_DEEP = etree.XPath("/".join(["*"] * (MAX_ELEMENT_DEPTH - 1)))


def _refuse_deep_document(element: etree._Element) -> None:
    """Refuse a document deeper than `MAX_ELEMENT_DEPTH`, its ``Model`` counted, before its
    text is written (N3): *element*, the model's root object, sits at depth 2."""
    found = _TOO_DEEP(element)
    if found:
        owner = found[0]
        while owner is not None and not (owner.tag == "Object" and owner.get("id")):
            owner = owner.getparent()
        named = owner if owner is not None else element
        _too_deep(str(named.get("type")), named.get("id"), MAX_ELEMENT_DEPTH + 1)


def _too_deep(class_name: str, object_id: str | None, depth: int) -> None:
    raise ValueError(
        f"Cannot export to DEXPI XML: {class_name} {object_id!r} would sit {depth} or more "
        f"elements deep, and a DEXPI XML reader accepts {MAX_ELEMENT_DEPTH} (libxml2's limit, kept by "
        f"pyDEXPI's parser); nothing is written. Compose the model less deeply."
    )
