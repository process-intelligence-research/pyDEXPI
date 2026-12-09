"""The reference data of a profile model: its named ``<Object>``s (ADR 0004, X8, option R-b).

A profile model may hold objects as well as classes: DISC's type codes and symbol definitions. An
instance refers to one by name reference, ``<References property="Codes/TypeCode"
objects="Codes/Codes.TypeCodes.Motor"/>``. Under R-b a reference property holds a `ProfileDatum`,
an immutable value naming the datum by its qualified name; the datum's object belongs to the
registry and is built from the profile file on request.

Two parts, with different costs:

- **The index** (`DatumIndex`), built when a registry loads a profile: every named object's
  `ProfileDatum`, by its spellings. It needs the profile's classes, and nothing else: no value is
  read. What `SchemaRegistry.reference_data` and every loader use.
- **The objects**, built by `build_objects` when `SchemaRegistry.resolve` first asks for one of
  them: each top-level object of the profile with everything it composes, by the DEXPI XML
  instance reader, strictly, so that ``Data``, ``AggregatedDataValue``, ``DataReference``,
  nested ``Components`` and the profile's own classes and properties read as in an instance
  document. A name reference among an object's references is a datum again: reference data
  refers to reference data by name, and no object is built for that.

Spellings of a datum: ``prefix/<path>``, its full name reference; ``prefix/<name>`` where the name
is one datum's in that profile -- DISC names nested data by their name alone; and its qualified
name ``<model uri>#<path>``. A full form always names its datum; a short one that several data of
the profile share names none, and the message lists the full forms.
"""

from __future__ import annotations

import copy
import threading
import weakref
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from lxml import etree

from pydexpi.profiles.classes import ABSTRACT_DEXPI_CLASSES, profile_class_key
from pydexpi.profiles.errors import ProfileDefinitionError, ProfileError
from pydexpi.profiles.identity import QualifiedName
from pydexpi.profiles.metamodel import ObjectDefinition, ProfileModel
from pydexpi.profiles.schema import standard_object_class
from pydexpi.profiles.value_types import ProfileDatum, suggestion
from pydexpi.pydexpi_classes._base import PyDexpiBaseModel
from pydexpi.pydexpi_classes._spec_info import MODEL_URIS

if TYPE_CHECKING:
    from pydexpi.profiles.registry import SchemaRegistry

__all__ = [
    "DatumIndex",
    "build_objects",
    "handed_out_copy",
    "is_reference_data",
    "reference_data_identity",
]

#: Every object of reference data, by id(): what a registry built and every copy `resolve`
#: handed out, with the qualified name of the datum it is, None for an unnamed one. Read-only
#: through any registry, whichever is asked to change it. An entry goes with its object.
_READ_ONLY: dict[int, tuple[weakref.ref[PyDexpiBaseModel], QualifiedName | None]] = {}

#: The attributes of an object's elements that hold name references to rewrite.
_NAME_ATTRIBUTES = ("type", "property", "data", "object")


def _mark(obj: PyDexpiBaseModel, identity: QualifiedName | None) -> None:
    """Record *obj* as reference data, the datum *identity*, for as long as it lives."""
    key = id(obj)

    def gone(reference: weakref.ref[PyDexpiBaseModel], key: int = key) -> None:
        with _lock:
            entry = _READ_ONLY.get(key)
            if entry is not None and entry[0] is reference:
                del _READ_ONLY[key]

    with _lock:
        _READ_ONLY[key] = (weakref.ref(obj, gone), identity)


def is_reference_data(obj: object) -> bool:
    """Whether *obj* is an object of a profile's reference data: one a registry built, or a
    copy `SchemaRegistry.resolve` handed out. The registry refuses to change either."""
    entry = _READ_ONLY.get(id(obj))
    return entry is not None and entry[0]() is obj


def reference_data_identity(obj: object) -> QualifiedName | None:
    """The qualified name of the datum *obj* is, built or handed out; None for anything else
    and for an unnamed object of reference data."""
    entry = _READ_ONLY.get(id(obj))
    return entry[1] if entry is not None and entry[0]() is obj else None


def handed_out_copy(obj: PyDexpiBaseModel) -> PyDexpiBaseModel:
    """A deep copy of the built object *obj* and of everything it composes, for a caller
    (R3): changing it, by any means, changes nothing the registry holds. Each object of the
    copy is reference data again, the same datum as its original, so that the registry still
    refuses to change it and a reference given it holds its datum. The datums it refers to are
    values, and are shared."""
    from pydexpi.profiles.guard import reachable_objects

    copied = copy.deepcopy(obj)
    for original, duplicate in zip(reachable_objects(obj), reachable_objects(copied), strict=True):
        _mark(duplicate, reference_data_identity(original))
    return copied


@dataclass
class DatumIndex:
    """The data of the profiles of one registry, by spelling. Built once with the registry."""

    #: Each datum by its qualified name, with the profile it belongs to and its definition.
    data: dict[QualifiedName, tuple[ProfileDatum, ObjectDefinition]] = field(default_factory=dict)
    #: The full spellings, ``prefix/<path>`` and ``<model uri>#<path>``: one datum each.
    full: dict[str, ProfileDatum] = field(default_factory=dict)
    #: ``prefix/<name>``: every datum of that profile with that name.
    short: dict[str, list[ProfileDatum]] = field(default_factory=lambda: defaultdict(list))

    def add(
        self,
        model: ProfileModel,
        prefix: str,
        classes: Mapping[QualifiedName, type[PyDexpiBaseModel]],
        imports: frozenset[str] = frozenset(),
    ) -> None:
        """Index *model*'s data, spelled with *prefix*, after checking that each object, named
        or not, is of a concrete object class of DEXPI or of the profiles *classes* holds. Each
        datum records *imports*, the profiles *model* imports, directly or not (#86).

        Raises
        ------
        ProfileDefinitionError
            For an object of no such class, naming its line.
        """
        keys: dict[QualifiedName, Any] = {}
        for type_name, line in model.object_types:
            keys[type_name] = _type_key(type_name, line, classes)
        for definition in model.objects:
            if definition.identity is None:
                continue
            datum = ProfileDatum(definition.identity, keys[definition.type], imports)
            self.data[definition.identity] = (datum, definition)
            self.full[f"{prefix}/{definition.identity.path}"] = datum
            self.full[str(definition.identity)] = datum
            self.short[f"{prefix}/{definition.identity.name}"].append(datum)

    def lookup(self, name: str) -> ProfileDatum:
        """The datum *name* spells.

        Raises
        ------
        ProfileError
            For a name that spells none, with a suggestion where one is close, or a short form
            several data share, listing their full forms.
        """
        found = self.full.get(name)
        if found is not None:
            return found
        several = self.short.get(name, [])
        if len(several) == 1:
            return several[0]
        if several:
            prefix = name.partition("/")[0]
            options = ", ".join(f"{prefix}/{d.identity.path}" for d in several)
            raise ProfileError(
                f"{name!r} names more than one datum of reference data: {options}. Write the "
                f"full form."
            )
        candidates = [text for text in self.full if "#" not in text]
        hint = "" if "/" in name or "#" in name else " Write it with its profile's prefix."
        raise ProfileError(
            f"{name!r} names no reference data of a loaded profile (ADR 0004, X8).{hint}"
            f"{suggestion(name, candidates)}"
        )


def _type_key(
    name: QualifiedName, line: int | None, classes: Mapping[QualifiedName, type[PyDexpiBaseModel]]
) -> Any:
    """What a `ProfileDatum` of an object of the class *name* carries to check its class."""
    found = classes.get(name)
    key = profile_class_key(found) if found is not None else None
    if key is not None:
        if key.abstract:
            raise ProfileDefinitionError(
                f"line {line}: an object of the model is of {name.path}, which is abstract."
            )
        return key
    standard = standard_object_class(name)
    if standard is None:
        where = next((m for m, uri in MODEL_URIS.items() if uri == name.model_uri), None)
        spelled = f"{where}/{name.path}" if where else str(name)
        raise ProfileDefinitionError(
            f"line {line}: an object of the model is of {spelled}, which is no DEXPI object "
            f"class and no class of a loaded profile."
        )
    if standard.__name__ in ABSTRACT_DEXPI_CLASSES:
        raise ProfileDefinitionError(
            f"line {line}: an object of the model is of {standard.__name__}, which is abstract."
        )
    return standard.__name__


# -- building the objects -----------------------------------------------------------------------


class _Parsed:
    """A profile file's top-level objects, parsed once, with its imports and package paths;
    kept while some are not built yet (``remaining``). Parsing DISC's 8 MB profile takes some
    30 ms; its tree takes some 70 MB, which is why it is dropped once every object is built."""

    def __init__(self, model: ProfileModel) -> None:
        from pydexpi.loaders.xml_parsing import parse_xml_bytes

        root = parse_xml_bytes(model.source)
        self.imports = [(str(i.get("prefix")), str(i.get("source"))) for i in root.iter("Import")]
        self.tops: list[tuple[etree._Element, tuple[str, ...]]] = []
        pending: list[tuple[etree._Element, tuple[str, ...]]] = [(root, ())]
        while pending:  # document order: depth first, children in order
            element, path = pending.pop()
            children = []
            for child in element.iterchildren("Package", "Object"):
                if child.tag == "Object":
                    self.tops.append((child, path))
                else:
                    children.append((child, (*path, str(child.get("name")))))
            pending += reversed(children)
        self.tops.sort(key=lambda top: top[0].sourceline or 0)
        self.remaining = set(range(len(self.tops)))


_parsed: weakref.WeakKeyDictionary[Any, dict[str, _Parsed]] = weakref.WeakKeyDictionary()
_lock = threading.RLock()


def build_objects(
    registry: SchemaRegistry, model: ProfileModel, prefix: str, top: int
) -> dict[QualifiedName, PyDexpiBaseModel]:
    """Build the *top*-th top-level object of *model*, spelled with *prefix* in *registry*,
    and what it composes: each named one by its qualified name, an unnamed top-level one by a
    name of its position, ``#<top>``. Read-only from then on (`is_reference_data`).

    The object is read by the DEXPI XML instance reader with *registry*, strictly: in a
    document of its own that imports every profile of *registry* under its prefixes and the
    DEXPI models as the profile imports them -- DEXPI 2.0.0 ones are read as 2.0.1, as an
    instance document importing them is (X5). Each name reference of the profile is spelled
    with the registry's prefix first; an object without an id gets its path as one.

    Raises
    ------
    ProfileDefinitionError
        If anything of the object cannot be read: every ERROR of the reader, with its line in
        the profile file.
    """
    from pydexpi.loaders.error_registry import ErrorLevels
    from pydexpi.loaders.xml_serializer import DexpiXmlDeserializationElement, DexpiXmlSerializer

    with _lock:
        per_registry = _parsed.setdefault(registry, {})
        parsed = per_registry.get(model.uri)
        if parsed is None:
            parsed = per_registry[model.uri] = _Parsed(model)
        parsed.remaining.discard(top)
        if not parsed.remaining:  # the last one: the tree is not needed again
            del per_registry[model.uri]
    element, package = parsed.tops[top]
    held = {uri: p for p, uri in registry.prefixes.items()}
    renamed: dict[str, str] = {"": prefix}
    dexpi_imports: list[tuple[str, str]] = []
    for file_prefix, source in parsed.imports:
        if source in held:
            renamed[file_prefix] = held[source]
        else:
            dexpi_imports.append((file_prefix, source))
    # A DEXPI model the profile imports under a prefix this registry spells a profile with is
    # imported under another in the internal document, and its names respelled (N5).
    taken = set(held.values()) | {p for p, _ in dexpi_imports}
    document = etree.Element("Model", name="ReferenceData", uri=f"{model.uri}#reference-data")
    for file_prefix, source in dexpi_imports:
        internal = file_prefix
        if file_prefix in held.values():
            count = 1
            while (internal := f"{file_prefix}_{count}") in taken:
                count += 1
            taken.add(internal)
            renamed[file_prefix] = internal
        etree.SubElement(document, "Import", prefix=internal, source=source)
    for uri, registry_prefix in held.items():
        etree.SubElement(document, "Import", prefix=registry_prefix, source=uri)
    copied = copy.deepcopy(element)
    _rewrite(copied, renamed)
    _assign_ids(copied, ".".join(package), f"_{top}")
    document.append(copied)
    serializer = DexpiXmlSerializer(strict=True, schema_registry=registry)
    root = serializer._load_document(DexpiXmlDeserializationElement._from_root(document, True))
    errors = [
        entry
        for entry in serializer.get_loading_errors()
        if entry.level in (ErrorLevels.ERROR, ErrorLevels.CRITICAL)
    ]
    if root is None or errors:
        listed = "; ".join(
            f"line {entry.line}: {entry.message}" if entry.line else entry.message
            for entry in errors[:5]
        )
        more = f" ... and {len(errors) - 5} more" if len(errors) > 5 else ""
        raise ProfileDefinitionError(
            f"{model.uri}: the reference data on line {element.sourceline} cannot be read: "
            f"{listed}{more}"
        )
    found: dict[QualifiedName, PyDexpiBaseModel] = {}
    named = list(_named(copied, ".".join(package)))  # held, so that each id() stays its node's
    paths = {id(node): path for node, path in named}
    for wrapper, obj in serializer.loader.built_elements:
        path = paths.get(id(wrapper.element))
        identity = QualifiedName(model.uri, path) if path is not None else None
        _mark(obj, identity)
        if identity is not None:
            found[identity] = obj
    if copied.get("name") is None:
        found[QualifiedName(model.uri, f"#{top}")] = root
    return found


def _rewrite(element: etree._Element, renamed: Mapping[str, str]) -> None:
    """Spell each name reference of *element*'s subtree with the registry's prefixes."""

    def spelled(token: str) -> str:
        prefix, slash, rest = token.partition("/")
        return f"{renamed[prefix]}/{rest}" if slash and prefix in renamed else token

    for node in element.iter(etree.Element):
        for name in _NAME_ATTRIBUTES:
            text = node.get(name)
            if text is not None:
                node.set(name, spelled(text))
        objects = node.get("objects")
        if objects is not None:
            node.set("objects", " ".join(spelled(token) for token in objects.split()))


def _named(element: etree._Element, package: str) -> Iterable[tuple[etree._Element, str]]:
    """Each named object of *element*'s subtree with its path (`ObjectDefinition`)."""
    pending = [(element, package)]
    while pending:
        node, path = pending.pop()
        name = node.get("name")
        if name is not None:
            path = f"{path}.{name}" if path else name
            yield node, path
        for components in node.iterchildren("Components"):
            pending += [(child, path) for child in components.iterchildren("Object")]


def _assign_ids(element: etree._Element, package: str, unnamed: str) -> None:
    """Give each object of *element*'s subtree without an id one: its path where it is named,
    its owner's id and its position where it is not, *unnamed* for an unnamed top-level one. A
    name never starts with a digit, so the two never meet."""
    pending = [(element, package, unnamed)]
    while pending:
        node, path, owner = pending.pop()
        name = node.get("name")
        if name is not None:
            path = f"{path}.{name}" if path else name
        if node.get("id") is None:
            node.set("id", path if name is not None else owner)
        position = 0
        for components in node.iterchildren("Components"):
            for child in components.iterchildren("Object"):
                position += 1
                pending.append((child, path, f"{node.get('id')}.{position}"))
