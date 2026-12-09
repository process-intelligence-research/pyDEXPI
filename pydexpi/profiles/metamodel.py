"""Read a DEXPI profile: a model file in the DEXPI metamodel's XML form (ADR 0004, decision 5).

The form is ``DEXPI_XML_Schema.xsd``'s, the one DEXPI publishes its own models in. Where the
specification's prose and the XSD differ, this follows the XSD. Every name is resolved to a
`QualifiedName` through the file's own ``Import``s; what it stands for is the registry's business.
The reader is strict: an element it does not interpret, and an attribute the XSD does not give
that element, are errors with their line, never skipped. ``Data`` annotations (descriptions) are
read past; an instance holds nothing of them.

A profile model's named ``<Object>``s are its *reference data* (ADR 0004, X8): each is recorded as
an `ObjectDefinition` -- its path, its class, its line -- and checked here for what can be checked
without building it: the XSD's attributes and children of an ``<Object>``, ``<Components>``,
``<References>`` and ``<ObjectReference>``, and one datum per path. Their values are read by the
DEXPI XML instance reader when the registry builds the objects (`SchemaRegistry.resolve`).

A profile that imports DEXPI 2.0.0 (DISC does) is read as importing 2.0.1 (ADR 0004, X5): its
imports of DEXPI 2.0.0 models name the 2.0.1 ones, and each name reference through them goes
through the renames of `pydexpi.loaders.compat.dexpi_2_0_to_2_0_1` (``PercentageUnit`` is
``RatioUnit``). Each name changed is a note of `ProfileModel.migration_notes`. A name DEXPI 2.0.1
does not have stays an error, where the registry resolves it.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from typing import Literal

from lxml import etree

from pydexpi.loaders.xml_parsing import parse_xml_bytes
from pydexpi.profiles.errors import ProfileDefinitionError
from pydexpi.profiles.identity import QualifiedName

__all__ = [
    "BUILTIN_URI",
    "BoundType",
    "ClassDefinition",
    "EnumerationDefinition",
    "ExtensionDefinition",
    "ObjectDefinition",
    "ProfileModel",
    "PropertyDefinition",
    "TypeExpression",
    "TypeReference",
    "TypeUnion",
    "read_profile",
]

#: The URI of DEXPI's ``Builtin`` model (``Builtin.xml`` of the 2.0.1 release).
BUILTIN_URI = "https://data.dexpi.org/meta/1.0.0/Builtin"

#: A DEXPI 2.0.0 model a profile may import, read as its 2.0.1 model (X5): the model's name.
_DEXPI_2_0_0_MODEL = re.compile(r"https://data\.dexpi\.org/models/2\.0\.0/(\w+)\.xml")
_DEXPI_2_0_1_MODELS = "https://data.dexpi.org/models/2.0.1/"
#: The 2.0.0 models with a 2.0.1 model of the same name.
_MIGRATED_MODELS = frozenset({"Core", "Plant", "Process", "MetaData"})

#: Prefixes the specification's own model files use without an ``Import``.
_IMPLICIT_PREFIXES = {"Builtin": BUILTIN_URI}

PropertyCategory = Literal["data", "composition", "reference"]

_PROPERTY_TAGS: dict[str, PropertyCategory] = {
    "DataProperty": "data",
    "CompositionProperty": "composition",
    "ReferenceProperty": "reference",
}

#: The attributes the XSD gives each element this reader interprets; any other is refused, so
#: that a misspelt ``upper`` is not read as unbounded. Attributes in the XML Schema instance
#: namespace (``xsi:noNamespaceSchemaLocation``) are allowed anywhere.
_ATTRIBUTES: dict[str, frozenset[str]] = {
    tag: frozenset(names.split())
    for tag, names in {
        "Model": "name uri",
        "Import": "prefix source",
        "Package": "name",
        "ConcreteClass": "name superTypes",
        "AbstractClass": "name superTypes",
        "ClassExtension": "name baseType",
        "Enumeration": "name superTypes",
        "EnumerationLiteral": "name",
        "DataProperty": "name lower upper isOrdered isUnique",
        "CompositionProperty": "name lower upper isOrdered",
        "ReferenceProperty": "name lower upper oppositeLower oppositeUpper isOrdered isUnique",
        "DataTypeReference": "type",
        "ClassReference": "type",
        "UnionDataType": "",
        "UnionClass": "",
        "BoundDataType": "",
        "BoundClass": "",
        "DataTypeBinding": "parameter",
        "ClassBinding": "parameter",
        # An object of a model file (reference data, X8) and its property elements.
        "Object": "name id type",
        "Components": "property",
        "References": "property objects",
        "ObjectReference": "object",
    }.items()
}
_XSI = "{http://www.w3.org/2001/XMLSchema-instance}"

#: The declarations a model or package holds that this reader interprets.
_DECLARATIONS = (
    "Package",
    "AbstractClass",
    "ConcreteClass",
    "ClassExtension",
    "Enumeration",
    "Object",
)
#: The children the XSD gives an ``<Object>`` and a ``<Components>``.
_OBJECT_CHILDREN = frozenset({"Components", "Data", "References"})
_COMPONENTS_CHILDREN = frozenset({"Object", "ObjectReference"})
_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")
#: The attributes of an object's content that hold name references, resolved for the fingerprint.
_NAME_REFERENCE_ATTRIBUTES = frozenset({"type", "data", "property", "objects", "object"})

#: Elements of the metamodel that define something this reader does not interpret yet.
_NOT_YET = {
    **dict.fromkeys(("AggregatedDataType", "AbstractDataType"), "a profile data type"),
    **dict.fromkeys(
        ("BooleanType", "DateTimeType", "DoubleType", "IntegerType", "StringType"),
        "a primitive type",
    ),
    "UndefinedType": "a primitive type",
    **dict.fromkeys(("DataTypeParameter", "ClassParameter"), "a parameterized profile class"),
}


@dataclass(frozen=True)
class TypeReference:
    """A type named by reference: ``DataTypeReference`` or ``ClassReference``."""

    target: QualifiedName


@dataclass(frozen=True)
class TypeUnion:
    """Any one of several types: ``UnionDataType`` or ``UnionClass``."""

    members: tuple[TypeExpression, ...]


@dataclass(frozen=True)
class BoundType:
    """A parameterized type with its parameters bound: ``BoundDataType`` or ``BoundClass``.

    ``PhysicalQuantity`` with its ``UnitType`` bound to ``LengthUnit`` is the common one.
    """

    base: QualifiedName
    bindings: tuple[tuple[QualifiedName, TypeExpression], ...]


TypeExpression = TypeReference | TypeUnion | BoundType


@dataclass(frozen=True)
class PropertyDefinition:
    """A ``DataProperty``, ``CompositionProperty`` or ``ReferenceProperty`` as declared: its
    identity is its owner's with its name appended, ``upper`` None is unbounded, and a
    composition, which declares no ``isUnique``, is unique. A reference also bounds how many
    objects may refer to one target, ``opposite_lower`` to ``opposite_upper``."""

    identity: QualifiedName
    category: PropertyCategory
    type: TypeExpression
    lower: int
    upper: int | None
    is_ordered: bool
    is_unique: bool
    opposite_lower: int | None = None
    opposite_upper: int | None = None
    line: int | None = field(default=None, compare=False, repr=False)

    @property
    def name(self) -> str:
        """The property's name as declared."""
        return self.identity.name


@dataclass(frozen=True)
class ClassDefinition:
    """A ``ConcreteClass`` or ``AbstractClass`` a profile declares."""

    identity: QualifiedName
    abstract: bool
    super_types: tuple[QualifiedName, ...]
    properties: tuple[PropertyDefinition, ...]
    line: int | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class ExtensionDefinition:
    """A ``ClassExtension``: properties injected into a class someone else owns."""

    identity: QualifiedName
    base_type: QualifiedName
    properties: tuple[PropertyDefinition, ...]
    line: int | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class EnumerationDefinition:
    """An ``Enumeration`` a profile declares, with its literals in order."""

    identity: QualifiedName
    literals: tuple[str, ...]
    line: int | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class ObjectDefinition:
    """An ``<Object>`` of a profile model, its reference data (ADR 0004, X8).

    A named object's ``identity`` is its path in the model: a package-level one's is the
    package's path with its name appended, a nested one's -- an object in another's
    ``<Components>`` -- its nearest named ancestor's with its name appended. Objects are a
    namespace of their own, apart from classes: DISC names an object like its class. An unnamed
    object at the top of the model or of a package has no identity and cannot be referred to by
    name; unnamed nested ones are part of their ancestor and are not recorded. ``top`` is the
    position of the object's top-level ancestor among the model's top-level objects, in document
    order: what the registry builds together."""

    identity: QualifiedName | None
    type: QualifiedName
    top: int
    nested: bool
    line: int | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class ProfileModel:
    """One profile file, read: its ``name`` (the default prefix), its ``uri`` (its identity,
    version included), its imports as ``(prefix, source)``, what it declares in document order,
    and its bytes, so that a registry can be rebuilt from them. A DEXPI 2.0.0 import is recorded
    as the 2.0.1 model it is read as, and ``migration_notes`` says what that changed (X5)."""

    name: str
    uri: str
    imports: tuple[tuple[str, str], ...]
    classes: tuple[ClassDefinition, ...]
    extensions: tuple[ExtensionDefinition, ...]
    enumerations: tuple[EnumerationDefinition, ...]
    source: bytes = field(default=b"", repr=False, compare=False)
    migration_notes: tuple[str, ...] = field(default=(), repr=False, compare=False)
    #: The named objects and the unnamed top-level ones, in document order (X8).
    objects: tuple[ObjectDefinition, ...] = ()
    #: Each class an object of the model names, with the line of its first use; the classes of
    #: unnamed nested objects included, so that the registry checks them at load.
    object_types: tuple[tuple[QualifiedName, int | None], ...] = ()
    #: A SHA-256 of the objects' content with every name reference resolved to its qualified
    #: name (`_Reader.canonical`), for the fingerprint; empty without objects.
    objects_digest: str = field(default="", repr=False)

    @cached_property
    def fingerprint(self) -> str:
        """A SHA-256 of what the profile defines, so that two different definitions under one
        versioned URI are told apart (R1). Not of how it is written: prefixes, whitespace,
        comments, attribute order, the order of declarations, properties and literals, and how a
        union is written (nested, repeated, one member, in any order), none of which means
        anything, leave it as it is; so do ``isOrdered`` and ``isUnique`` of a property of at most
        one value. Supertypes keep their order."""

        def kind(expression: TypeExpression) -> str:
            if isinstance(expression, TypeUnion):
                members = sorted({kind(m) for m in _union_members(expression)})
                return members[0] if len(members) == 1 else f"union({','.join(members)})"
            if isinstance(expression, BoundType):
                bound = ",".join(sorted(f"{p}={kind(v)}" for p, v in expression.bindings))
                return f"{expression.base}[{bound}]"
            return str(expression.target)

        def properties(defined: tuple[PropertyDefinition, ...]) -> list[str]:
            def collection(flag: bool, p: PropertyDefinition) -> bool:
                return flag and (p.upper is None or p.upper > 1)

            return sorted(
                f"{p.identity}:{p.category}:{kind(p.type)}:{p.lower}:{p.upper}:"
                f"{collection(p.is_ordered, p)}:{collection(p.is_unique, p)}:"
                f"{p.opposite_lower}:{p.opposite_upper}"
                for p in defined
            )

        canonical = (
            self.uri,
            sorted(
                (
                    str(c.identity),
                    c.abstract,
                    [str(s) for s in c.super_types],
                    properties(c.properties),
                )
                for c in self.classes
            ),
            sorted(
                (str(e.identity), str(e.base_type), properties(e.properties))
                for e in self.extensions
            ),
            sorted((str(e.identity), sorted(e.literals)) for e in self.enumerations),
        )
        text = repr(canonical)
        if self.objects_digest:  # a profile without reference data keeps its fingerprint
            text = repr((*canonical, self.objects_digest))
        return hashlib.sha256(text.encode()).hexdigest()


def _union_members(union: TypeUnion) -> list[TypeExpression]:
    """The members of *union*, with the members of a union nested in it in its place."""
    return [
        m
        for member in union.members
        for m in (_union_members(member) if isinstance(member, TypeUnion) else [member])
    ]


class _Reader:
    """Reads one model file; collects what it declares."""

    def __init__(
        self, uri: str, imports: dict[str, str], migrated: frozenset[str] = frozenset()
    ) -> None:
        self.uri = uri
        self.imports = imports
        # The prefixes of DEXPI 2.0.0 imports, read as 2.0.1 (X5), and the names that changed.
        self.migrated = migrated
        self.renamed: dict[tuple[str, str], list[int | None]] = defaultdict(list)
        self.classes: list[ClassDefinition] = []
        self.extensions: list[ExtensionDefinition] = []
        self.enumerations: list[EnumerationDefinition] = []
        self.declared: dict[str, int | None] = {}
        # Reference data (X8): its own namespace of paths, apart from the declarations'.
        self.objects: list[ObjectDefinition] = []
        self.object_paths: dict[str, int | None] = {}
        self.object_types: dict[QualifiedName, int | None] = {}
        self.object_type_names: dict[str, QualifiedName] = {}
        # Each top-level object's canonical text, with the package it is declared in (X8).
        self.object_texts: list[str] = []
        self.resolved: dict[str, str] = {}
        self.top_objects = 0

    @staticmethod
    def fail(element: etree._Element, message: str) -> ProfileDefinitionError:
        return ProfileDefinitionError(f"line {element.sourceline}: {message}")

    def name_of(self, element: etree._Element) -> str:
        name = element.get("name")
        if not name:
            raise self.fail(element, f"<{element.tag}> has no name.")
        return str(name)

    def declare(self, element: etree._Element, path: str) -> QualifiedName:
        """The qualified name of a declaration; refuses a path declared twice."""
        if path in self.declared:
            raise self.fail(
                element, f"{path} is declared twice (first on line {self.declared[path]})."
            )
        self.declared[path] = element.sourceline
        return QualifiedName(self.uri, path)

    def reference(self, text: str | None, element: etree._Element) -> QualifiedName:
        """Resolve a ``nameReference`` -- ``prefix/Package.Name`` or ``/Package.Name``."""
        if not text or "/" not in text:
            raise self.fail(element, f"{text!r} is no name reference, written prefix/Name.")
        prefix, _, path = text.partition("/")
        if not path:
            raise self.fail(element, f"{text!r} names nothing after the prefix.")
        if not prefix:
            return QualifiedName(self.uri, path)
        uri = self.imports.get(prefix)
        if uri is None:
            # The specification's own model files use Builtin/ without importing it.
            uri = _IMPLICIT_PREFIXES.get(prefix)
        if uri is None:
            known = ", ".join(sorted(self.imports)) or "none"
            raise self.fail(element, f"the prefix of {text!r} is not imported (imported: {known}).")
        if prefix in self.migrated:
            renamed = _renamed_2_0_1(uri, path)
            if renamed != path:
                self.renamed[text, f"{prefix}/{renamed}"].append(element.sourceline)
                path = renamed
        return QualifiedName(uri, path)

    def type_expression(self, element: etree._Element) -> TypeExpression:
        tag = element.tag
        if tag in ("DataTypeReference", "ClassReference"):
            return TypeReference(self.reference(element.get("type"), element))
        children = _children(element)
        if tag in ("UnionDataType", "UnionClass"):
            if not children:
                raise self.fail(element, f"<{tag}> names no type.")
            return TypeUnion(tuple(self.type_expression(child) for child in children))
        if tag in ("BoundDataType", "BoundClass"):
            if len(children) < 2 or children[0].tag not in ("DataTypeReference", "ClassReference"):
                raise self.fail(element, f"<{tag}> needs a type and at least one binding.")
            base = self.reference(children[0].get("type"), children[0])
            bindings = []
            for binding in children[1:]:
                if binding.tag not in ("DataTypeBinding", "ClassBinding"):
                    raise self.fail(binding, f"<{binding.tag}> is no binding of <{tag}>.")
                bound = tuple(self.type_expression(child) for child in _children(binding))
                if not bound:
                    raise self.fail(binding, f"<{binding.tag}> binds nothing.")
                value = bound[0] if len(bound) == 1 else TypeUnion(bound)
                bindings.append((self.reference(binding.get("parameter"), binding), value))
            return BoundType(base, tuple(bindings))
        raise self.fail(element, f"<{tag}> is no property type.")

    def properties(
        self, element: etree._Element, owner: QualifiedName
    ) -> tuple[PropertyDefinition, ...]:
        found: list[PropertyDefinition] = []
        names: set[str] = set()
        for child in _children(element):
            category = _PROPERTY_TAGS.get(child.tag)
            if category is None:
                self.unsupported(child, f"in {owner.path}")
                continue
            name = self.name_of(child)
            if name in names:
                raise self.fail(child, f"{owner.path} declares the property {name} twice.")
            names.add(name)
            types = _children(child)
            if len(types) != 1:
                raise self.fail(child, f"the property {name} names {len(types)} types, not one.")
            reference = category == "reference"
            found.append(
                PropertyDefinition(
                    identity=owner.child(name),
                    category=category,
                    type=self.type_expression(types[0]),
                    lower=_required_integer(child, "lower"),
                    upper=_integer(child, "upper"),
                    is_ordered=_boolean(child, "isOrdered"),
                    is_unique=category == "composition" or _boolean(child, "isUnique"),
                    opposite_lower=_required_integer(child, "oppositeLower") if reference else None,
                    opposite_upper=_integer(child, "oppositeUpper") if reference else None,
                    line=child.sourceline,
                )
            )
        return tuple(found)

    def unsupported(self, element: etree._Element, where: str) -> None:
        if element.tag in _NOT_YET:
            raise self.fail(
                element,
                f"<{element.tag}> ({_NOT_YET[element.tag]}) {where} is not read by this pyDEXPI "
                f"yet; a profile that uses it cannot be loaded.",
            )
        raise self.fail(element, f"<{element.tag}> {where} is not part of a DEXPI model file.")

    def package(self, element: etree._Element, path: tuple[str, ...]) -> None:
        for child in _children(element):
            if child.tag == "Import" and not path:
                continue
            if child.tag not in _DECLARATIONS:
                self.unsupported(child, f"in {'.'.join(path) or 'the model'}")
            if child.tag == "Object":
                self.top_object(child, path)
                continue
            name = self.name_of(child)
            qualified = ".".join((*path, name))
            if child.tag == "Package":
                self.declare(child, qualified)
                self.package(child, (*path, name))
            elif child.tag in ("AbstractClass", "ConcreteClass"):
                identity = self.declare(child, qualified)
                supers = tuple(
                    self.reference(text, child) for text in (child.get("superTypes") or "").split()
                )
                self.classes.append(
                    ClassDefinition(
                        identity,
                        child.tag == "AbstractClass",
                        supers,
                        self.properties(child, identity),
                        child.sourceline,
                    )
                )
            elif child.tag == "ClassExtension":
                identity = self.declare(child, qualified)
                if child.get("baseType") is None:
                    # The XSD makes baseType optional; the prose calls it the class extended.
                    raise self.fail(child, f"the class extension {qualified} names no baseType.")
                self.extensions.append(
                    ExtensionDefinition(
                        identity,
                        self.reference(child.get("baseType"), child),
                        self.properties(child, identity),
                        child.sourceline,
                    )
                )
            else:  # an Enumeration, the one declaration left
                identity = self.declare(child, qualified)
                if child.get("superTypes"):
                    raise self.fail(
                        child,
                        f"the enumeration {qualified} has superTypes, which this pyDEXPI does not "
                        f"read yet.",
                    )
                literals: list[str] = []
                for literal in _children(child):
                    if literal.tag != "EnumerationLiteral":
                        self.unsupported(literal, f"in the enumeration {qualified}")
                    literal_name = self.name_of(literal)
                    if literal_name in literals:
                        raise self.fail(literal, f"{qualified} declares {literal_name} twice.")
                    literals.append(literal_name)
                self.enumerations.append(
                    EnumerationDefinition(identity, tuple(literals), child.sourceline)
                )

    def top_object(self, element: etree._Element, path: tuple[str, ...]) -> None:
        """An ``<Object>`` of the model or a package, with what it composes (X8)."""
        top = self.top_objects
        self.top_objects += 1
        self.object(element, path, top, nested=False)
        # Top-level objects are declarations, whose order means nothing (N4); inside one, the
        # canonical text keeps the order of each composition, which may carry meaning.
        self.object_texts.append(f"{'.'.join(path)}\x00{self.canonical(element)}")

    def canonical(self, element: etree._Element) -> str:
        """*element* as text, every name reference resolved to its qualified name, without
        comments, attributes in name order: so that how the profile spells its prefixes, its
        whitespace and its attribute order do not change the fingerprint (R1, R2). Ported from
        the R-a prototype (``prototype/stage5-ra``)."""

        def resolve(name: str, value: str, at: etree._Element) -> str:
            if name not in _NAME_REFERENCE_ATTRIBUTES:
                return value
            return " ".join(
                token if token.startswith("#") or "/" not in token else self.qualified(token, at)
                for token in value.split()
            )

        parts: list[str] = []

        def text(node: etree._Element) -> None:
            attributes = " ".join(
                f"{name}={resolve(str(name), str(value), node)!r}"
                for name, value in sorted(node.attrib.items())
                if not str(name).startswith(_XSI)
            )
            children = list(node.iterchildren(etree.Element))
            parts.append(f"<{node.tag} {attributes}>")
            if not children:  # a value's text as it is; layout whitespace alone is none
                value = node.text or ""
                parts.append(repr(value if value.strip() else ""))
            for child in children:
                text(child)
            parts.append("</>")

        text(element)
        return "".join(parts)

    def qualified(self, token: str, at: etree._Element) -> str:
        """The qualified name of the name reference *token*, resolved once per spelling."""
        found = self.resolved.get(token)
        if found is None:
            found = self.resolved[token] = str(self.reference(token, at))
        return found

    def object(
        self, element: etree._Element, path: tuple[str, ...], top: int, nested: bool
    ) -> None:
        """Check an object's attributes and children as the XSD gives them, record it where it
        is named or at the top, and the class it names; then the objects it composes."""
        _check_attributes(element)
        text = element.get("type") or ""
        type_name = self.object_type_names.get(text)
        if type_name is None:  # resolved once per spelling: DISC writes 4,611 objects
            type_name = self.object_type_names[text] = self.reference(text, element)
        self.object_types.setdefault(type_name, element.sourceline)
        name = element.get("name")
        identity = None
        if name is not None:
            if not _NAME.match(name):
                raise self.fail(element, f"{name!r} is no DEXPI name.")
            qualified = ".".join((*path, name))
            if qualified in self.object_paths:
                raise self.fail(
                    element,
                    f"the object {qualified} is declared twice (first on line "
                    f"{self.object_paths[qualified]}).",
                )
            self.object_paths[qualified] = element.sourceline
            identity = QualifiedName(self.uri, qualified)
            path = (*path, name)
        if identity is not None or not nested:
            self.objects.append(
                ObjectDefinition(identity, type_name, top, nested, element.sourceline)
            )
        for child in element.iterchildren(etree.Element):
            if child.tag not in _OBJECT_CHILDREN:
                raise self.fail(
                    child,
                    f"<{child.tag}> is no property of an object (Components, Data, References).",
                )
            _check_attributes(child)
            if not child.get("property"):
                raise self.fail(child, f"<{child.tag}> names no property.")
            if child.tag == "References" and not (child.get("objects") or "").split():
                raise self.fail(child, "<References> names no object.")
            if child.tag != "Components":
                continue
            for item in child.iterchildren(etree.Element):
                if item.tag not in _COMPONENTS_CHILDREN:
                    raise self.fail(item, f"<{item.tag}> is no component of an object.")
                if item.tag == "ObjectReference":
                    _check_attributes(item)
                else:
                    self.object(item, path, top, nested=True)


def _renamed_2_0_1(model_uri: str, path: str) -> str:
    """*path*, a name of the DEXPI 2.0.1 model *model_uri* spelled as DEXPI 2.0.0 spelled it,
    as 2.0.1 spells it: through the enumeration and property renames of
    `pydexpi.loaders.compat.dexpi_2_0_to_2_0_1` (X5). Unchanged where nothing was renamed."""
    # Imported here: the compat module reads XML through the loaders, which import this package.
    from pydexpi.loaders.compat.dexpi_2_0_to_2_0_1 import ENUM_CLASS_RENAMES, PROPERTY_RENAMES
    from pydexpi.toolkits.base_model_utils import get_dexpi_package_mapping

    segments = [ENUM_CLASS_RENAMES.get(segment, segment) for segment in path.split(".")]
    if len(segments) >= 2:
        model = model_uri.rsplit("/", 1)[-1].removesuffix(".xml")
        owner_path = f"{model}.{'.'.join(segments[:-1])}"
        owner = next(
            (name for name, p in get_dexpi_package_mapping().items() if p == owner_path), None
        )
        for rename in PROPERTY_RENAMES:
            old = rename.old[:1].upper() + rename.old[1:]
            if owner is not None and segments[-1] == old and rename.applies_to(owner):
                segments[-1] = rename.new[:1].upper() + rename.new[1:]
    return ".".join(segments)


def _children(element: etree._Element) -> list[etree._Element]:
    """The child elements, without comments, processing instructions and ``Data`` annotations;
    each with no attribute the XSD does not give it."""
    children = [child for child in element.iterchildren(tag=etree.Element) if child.tag != "Data"]
    for child in children:
        _check_attributes(child)
    return children


def _check_attributes(element: etree._Element) -> None:
    allowed = _ATTRIBUTES.get(str(element.tag))
    if allowed is None:  # an element the reader refuses anyway, with its own message
        return
    unknown = sorted(
        str(name)
        for name in element.attrib
        if str(name) not in allowed and not str(name).startswith(_XSI)
    )
    if unknown:
        raise _Reader.fail(
            element,
            f"<{element.tag}> has no attribute {', '.join(unknown)} (it has "
            f"{', '.join(sorted(allowed)) or 'none'}).",
        )


def _required_integer(element: etree._Element, name: str) -> int:
    value = _integer(element, name)
    if value is None:
        raise _Reader.fail(element, f"<{element.tag}> has no {name}.")
    return value


def _integer(element: etree._Element, name: str) -> int | None:
    text = element.get(name)
    if text is None:
        return None
    try:
        value = int(text)
    except ValueError:
        raise _Reader.fail(element, f"{name}={text!r} is no integer.") from None
    if value < 0:
        raise _Reader.fail(element, f"{name}={text!r} is negative.")
    return value


def _boolean(element: etree._Element, name: str) -> bool:
    text = element.get(name)
    if text is None:
        raise _Reader.fail(element, f"<{element.tag}> has no {name}.")
    if text in ("true", "1"):
        return True
    if text in ("false", "0"):
        return False
    raise _Reader.fail(element, f"{name}={text!r} is no xsd:boolean.")


def read_profile(data: bytes) -> ProfileModel:
    """Read one profile from its bytes, honouring the encoding it declares. Its ``Import``s are
    recorded, never followed. Raises `ProfileDefinitionError` for anything it does not read."""
    try:
        root = parse_xml_bytes(data)
    except etree.XMLSyntaxError as error:
        raise ProfileDefinitionError(f"the profile is not well-formed XML: {error}") from None
    if root.tag != "Model":
        raise ProfileDefinitionError(f"a DEXPI model file has the root <Model>, not <{root.tag}>.")
    _check_attributes(root)
    name = root.get("name")
    uri = root.get("uri")
    if not name or not uri:
        raise _Reader.fail(root, "<Model> needs a name and a uri; the uri is its identity.")
    imports: dict[str, str] = {}
    migrated: set[str] = set()
    notes: list[str] = []
    for element in root.iterchildren("Import"):
        prefix, source = element.get("prefix"), element.get("source")
        if not prefix or not source:
            raise _Reader.fail(element, "<Import> needs a prefix and a source.")
        if prefix in imports:
            raise _Reader.fail(element, f"the prefix {prefix!r} is imported twice.")
        older = _DEXPI_2_0_0_MODEL.fullmatch(source)
        if older is not None and older.group(1) in _MIGRATED_MODELS:
            # Read as importing DEXPI 2.0.1 (X5); its names go through the renames.
            current = f"{_DEXPI_2_0_1_MODELS}{older.group(1)}.xml"
            notes.append(
                f"line {element.sourceline}: imports {prefix}={source} (DEXPI 2.0.0), read as "
                f"{current} (DEXPI 2.0.1)."
            )
            migrated.add(prefix)
            source = current
        imports[prefix] = source
    declared_imports = tuple(imports.items())
    reader = _Reader(uri, imports, frozenset(migrated))
    reader.package(root, ())
    notes += [
        f"line{'s' if len(lines) > 1 else ''} {', '.join(str(line) for line in lines)}: "
        f"{old} (DEXPI 2.0.0) is read as {new} (DEXPI 2.0.1)."
        for (old, new), lines in reader.renamed.items()
    ]
    return ProfileModel(
        name=name,
        uri=uri,
        imports=declared_imports,
        classes=tuple(reader.classes),
        extensions=tuple(reader.extensions),
        enumerations=tuple(reader.enumerations),
        source=bytes(data),
        migration_notes=tuple(notes),
        objects=tuple(reader.objects),
        object_types=tuple(reader.object_types.items()),
        objects_digest=(
            hashlib.sha256("\x01".join(sorted(reader.object_texts)).encode()).hexdigest()
            if reader.top_objects
            else ""
        ),
    )
