"""The schema registry: the standard DEXPI model plus the profiles it was built with (ADR 0004).

A `SchemaRegistry` belongs to a document or a project, never to the process. It is built from
profiles loaded explicitly from local files -- nothing is fetched, nothing executed,
``pydexpi_classes`` never changed -- and never changes afterwards: `extended` makes a new one with a
further profile. So it can be read from any number of threads, and it is passed to what needs it as
an argument (R6).

Every extension value is set through it and checked against the profile (R3); the value is then
stored on the object by its property's qualified name, so the object needs no registry to be
compared, copied, pickled or digested, and another registry with the same profile reads it alike.
"""

from __future__ import annotations

import os
import re
import threading
from collections import OrderedDict, defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

from pydexpi.profiles.classes import is_profile_class, profile_class_key
from pydexpi.profiles.errors import ProfileDefinitionError, ProfileError, ProfileIssue
from pydexpi.profiles.guard import (
    composed_objects,
    graph_issues,
    reachable_objects,
    used_profiles,
)
from pydexpi.profiles.identity import QualifiedName
from pydexpi.profiles.metamodel import BUILTIN_URI, ProfileModel, read_profile
from pydexpi.profiles.reference_data import (
    DatumIndex,
    build_objects,
    handed_out_copy,
    is_reference_data,
    reference_data_identity,
)
from pydexpi.profiles.schema import ExtensionProperty, build_profile
from pydexpi.profiles.value_types import (
    ObjectValue,
    ProfileDatum,
    ProfileLiteral,
    ValueMismatch,
    suggestion,
)
from pydexpi.profiles.values import ExtensionValues
from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes._base import (
    PyDexpiBaseModel,
    extension_container,
    replace_extension_container,
)
from pydexpi.pydexpi_classes._spec_info import DEXPI_SPEC_VERSION, MODEL_URIS
from pydexpi.toolkits.base_model_utils import get_dexpi_class_from_uri

__all__ = ["SchemaRegistry"]

_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
#: Whether this thread is building reference data, in any registry: the registry of the
#: internal document a datum is read in may be another than the one building it (A1).
_BUILDING_DATA = threading.local()
#: How many registries of documents a registry keeps (`SchemaRegistry._for_document`).
_DOCUMENTS_KEPT = 16
_RESERVED_PREFIXES = frozenset({"Builtin", *MODEL_URIS})
#: The model the specification's files import for their annotations, which are not read.
_METADATA_URI = MODEL_URIS["Core"].rsplit("/", 1)[0] + "/MetaData.xml"

Source = str | os.PathLike[str] | bytes


def _read(source: Source) -> tuple[bytes, str]:
    """The bytes of a profile and how messages name it. A URL is refused: nothing is fetched."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        return bytes(source), "the profile"
    text = os.fspath(source)
    if re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", text):
        raise ProfileDefinitionError(
            f"{text}: a profile is loaded from a local file, never fetched."
        )
    return Path(text).read_bytes(), text


class SchemaRegistry:
    """The standard DEXPI classes and the profiles this registry was built with.

    Parameters
    ----------
    profiles : iterable, optional
        Each a path or the bytes of a profile, or a ``(source, prefix)`` pair. The prefix is how
        this registry spells the profile, by default its model's ``name``; a spelling only.
        A profile may import DEXPI 2.0.1 and the profiles before it.

    Raises
    ------
    ProfileDefinitionError
        If a profile cannot be read or loaded; no registry is made then.
    """

    def __init__(self, profiles: Iterable[Source | tuple[Source, str]] = ()) -> None:
        self._profiles: dict[str, tuple[ProfileModel, str]] = {}
        # The profiles each profile imports, directly or not: its classes and properties record
        # them, so that a model built in code is written naming them (#86).
        self._imports: dict[str, frozenset[str]] = {}
        self._prefixes: dict[str, str] = {}
        self._classes: dict[QualifiedName, type[PyDexpiBaseModel]] = {}
        self._properties: dict[QualifiedName, ExtensionProperty] = {}
        self._applicable: dict[type, tuple[ExtensionProperty, ...]] = {}
        # The registries of the documents read with this one, the last few: a document names
        # its profiles and its prefixes, and a server may read documents spelling them anyhow.
        self._documents: OrderedDict[tuple[tuple[str, str], ...], SchemaRegistry] = OrderedDict()
        # The reference data of the profiles (X8): indexed now, built on request (`resolve`).
        self._data = DatumIndex()
        self._built: dict[tuple[str, int], dict[QualifiedName, PyDexpiBaseModel]] = {}
        # Why a top-level object of reference data could not be built: asked once (S6).
        self._unbuildable: dict[tuple[str, int], str] = {}
        self._building = threading.RLock()
        for profile in profiles:
            source, prefix = profile if isinstance(profile, tuple) else (profile, None)
            data, origin = _read(source)
            try:
                self._load(read_profile(data), prefix)
            except ProfileDefinitionError as error:
                raise ProfileDefinitionError(f"{origin}: {error}") from None
        # One spelling index each, read by the one resolver below.
        self._property_names: dict[str, list[ExtensionProperty]] = defaultdict(list)
        for prop in self._properties.values():
            for text in {prop.spelling, prop.short_spelling, str(prop.identity)}:
                self._property_names[text].append(prop)
        self._literals: dict[str, ProfileLiteral] = {}
        for model, prefix in self._profiles.values():
            for enumeration in model.enumerations:
                for literal in enumeration.literals:
                    found = ProfileLiteral(enumeration.identity.child(literal))
                    self._literals[f"{prefix}/{found.identity.path}"] = found
                    self._literals[str(found)] = found
        self._class_names: dict[str, list[type[PyDexpiBaseModel]]] = defaultdict(list)
        self._classes_by_uri = {str(identity): cls for identity, cls in self._classes.items()}
        for identity, cls in self._classes.items():
            prefix = self._profiles[identity.model_uri][1]
            for text in {f"{prefix}/{identity.path}", f"{prefix}/{identity.name}", str(identity)}:
                self._class_names[text].append(cls)

    def _load(self, model: ProfileModel, prefix: str | None) -> None:
        prefix = prefix or model.name
        if not _NAME.fullmatch(prefix) or prefix in _RESERVED_PREFIXES:
            raise ProfileDefinitionError(f"{prefix!r} is no DEXPI name, or is DEXPI's own.")
        if prefix in self._prefixes or model.uri in self._profiles:
            raise ProfileDefinitionError(f"the prefix {prefix!r} or the uri {model.uri} is taken.")
        if model.uri in MODEL_URIS.values() or model.uri == BUILTIN_URI:
            raise ProfileDefinitionError(f"{model.uri} is a DEXPI model, not a profile.")
        for import_prefix, source in model.imports:
            if source not in (*MODEL_URIS.values(), BUILTIN_URI, _METADATA_URI, *self._profiles):
                raise ProfileDefinitionError(
                    f"{model.name} imports {import_prefix}={source}, which is neither a DEXPI "
                    f"{DEXPI_SPEC_VERSION} model ({', '.join(MODEL_URIS.values())}) nor a profile "
                    f"loaded before it. Load that profile first; nothing is fetched."
                )
        enumerations = {
            e.identity: e.literals for m, _ in self._profiles.values() for e in m.enumerations
        }
        imports = frozenset(
            uri
            for _, source in model.imports
            if source in self._profiles
            for uri in (source, *self._imports[source])
        )
        built = build_profile(model, prefix, self._classes, enumerations, imports)
        self._profiles[model.uri] = (model, prefix)
        self._imports[model.uri] = imports
        self._prefixes[prefix] = model.uri
        self._classes.update(built.classes)
        self._properties.update(built.properties)
        if model.objects or model.object_types:
            self._data.add(model, prefix, self._classes, imports)

    def _for_document(self, profiles: Mapping[str, str]) -> SchemaRegistry:
        """The registry of a document that names *profiles*, ``{model uri: prefix}``: only those
        profiles, spelled with the document's prefixes. A document is bound to, and checked
        against, the profiles it names, not every profile this registry holds (R8).

        Raises
        ------
        ProfileError
            If a profile it names is not loaded here (nothing is fetched), or one it names
            imports a loaded profile it does not name.
        """
        key = tuple(sorted(profiles.items()))
        if key == tuple(sorted((uri, prefix) for uri, (_, prefix) in self._profiles.items())):
            return self  # this registry is a document's already
        found = self._documents.get(key)
        if found is not None:
            self._documents.move_to_end(key)
            return found
        for uri in profiles:
            if uri not in self._profiles:
                raise ProfileError(
                    f"the document names the profile {uri}, which is not loaded into the schema "
                    f"registry (loaded: {', '.join(self._profiles) or 'none'}). Load it "
                    f"explicitly; nothing is fetched."
                )
            for _, source in self._profiles[uri][0].imports:
                if source in self._profiles and source not in profiles:
                    raise ProfileError(
                        f"the document names the profile {uri}, which imports {source}; it "
                        f"must name that profile too."
                    )
        found = SchemaRegistry(
            [
                (model.source, profiles[uri])
                for uri, (model, _) in self._profiles.items()
                if uri in profiles
            ]
        )
        self._documents[key] = found
        while len(self._documents) > _DOCUMENTS_KEPT:
            self._documents.popitem(last=False)
        return found

    def _for_model(self, objects: Iterable[PyDexpiBaseModel]) -> SchemaRegistry:
        """The registry of the profiles *objects* are bound to or use, as far as this one holds
        them and what they import: what their document names, for a model read from one (R8).
        A model built in code is checked against the profiles its classes and values use."""
        uris = {uri for uri in used_profiles(objects) if uri in self._profiles}
        pending = list(uris)
        while pending:
            for _, source in self._profiles[pending.pop()][0].imports:
                if source in self._profiles and source not in uris:
                    uris.add(source)
                    pending.append(source)
        return self._for_document({uri: self._profiles[uri][1] for uri in uris})

    def extended(self, source: Source, *, prefix: str | None = None) -> SchemaRegistry:
        """A new registry with this one's profiles, under the same prefixes, and one more."""
        return SchemaRegistry([*self._sources(), (source, prefix) if prefix else source])

    def _sources(self) -> list[tuple[Source, str]]:
        return [(model.source, prefix) for model, prefix in self._profiles.values()]

    def __reduce__(self) -> tuple[Any, ...]:
        return (SchemaRegistry, (self._sources(),))

    def __repr__(self) -> str:
        return f"SchemaRegistry([{', '.join(f'{p}={u}' for p, u in self._prefixes.items())}])"

    @property
    def profiles(self) -> tuple[ProfileModel, ...]:
        """The profiles, in the order they were loaded."""
        return tuple(model for model, _ in self._profiles.values())

    @property
    def migration_notes(self) -> tuple[str, ...]:
        """What reading a profile that imports DEXPI 2.0.0 as importing 2.0.1 changed (ADR 0004,
        X5): each import and each name a rename of `pydexpi.loaders.compat.dexpi_2_0_to_2_0_1`
        changed, with its profile and line. Empty when no profile imports DEXPI 2.0.0."""
        return tuple(
            f"{model.name} ({model.uri}), {note}"
            for model, _ in self._profiles.values()
            for note in model.migration_notes
        )

    @property
    def name_clashes(self) -> tuple[str, ...]:
        """Each pair of properties of one profile that share a name and both apply to one class
        (ADR 0004, X2): on an object of that class the short form ``prefix/<Name>`` names both,
        so a strict load refuses it and a lenient one reports it, and the full form is needed.
        Typically an extension of a class and one of its subclass declaring the same name, which
        pyDEXPI does not resolve by guessing the nearer. Empty where every short form names one
        property. Readable like `migration_notes`."""
        found = []
        by_name: dict[tuple[str, str], list[ExtensionProperty]] = defaultdict(list)
        for prop in self._properties.values():
            by_name[prop.identity.model_uri, prop.name].append(prop)
        for (uri, name), props in by_name.items():
            model, prefix = self._profiles[uri]
            for i, first in enumerate(props):
                for second in props[i + 1 :]:
                    a, b = first.applies_to, second.applies_to
                    if not (issubclass(a, b) or issubclass(b, a)):
                        continue  # no class has both, but by multiple inheritance
                    narrower = a if issubclass(a, b) else b
                    found.append(
                        f"{model.name} ({uri}): {first.spelling} and {second.spelling} share the "
                        f"name {name}, and both apply to {self._class_spelling(narrower)} and its "
                        f"subclasses, where {prefix}/{name} names neither: write the full form."
                    )
        return tuple(found)

    @property
    def prefixes(self) -> Mapping[str, str]:
        """``{prefix: model uri}``: how this registry spells each profile."""
        return MappingProxyType(self._prefixes)

    @property
    def profile_classes(self) -> Mapping[QualifiedName, type[PyDexpiBaseModel]]:
        """Every class of the profiles, by qualified name."""
        return MappingProxyType(self._classes)

    # -- names --------------------------------------------------------------------------------

    def _unknown(self, name: str, what: str, spellings: Iterable[str]) -> ProfileError:
        prefix, slash, _ = name.partition("/")
        if slash and "#" not in name and prefix not in self._prefixes:
            return ProfileError(
                f"{name!r}: no profile is loaded under the prefix {prefix!r} (loaded: "
                f"{', '.join(self._prefixes) or 'none'}).{suggestion(prefix, self._prefixes)}"
            )
        hint = "" if slash or "#" in name else " Write it with its profile's prefix, prefix/Name."
        return ProfileError(f"{name!r} is no {what}.{hint}{suggestion(name, spellings)}")

    def profile_class(self, name: str | QualifiedName) -> type[PyDexpiBaseModel]:
        """A class of the profiles: ``Example/Profile.FlowMeter``, ``Example/FlowMeter`` where it
        names one, or its qualified name. A bare ``FlowMeter`` is refused: two profiles may
        both declare one."""
        found = self._class_names.get(str(name), [])
        if len(found) == 1:
            return found[0]
        spellings = [text for text in self._class_names if "#" not in text]
        if found:
            options = ", ".join(self._class_spelling(cls) for cls in found)
            raise ProfileError(f"{name!r} names more than one class: {options}.")
        same = [text for text in spellings if text.endswith(f"/{name}")]
        raise self._unknown(str(name), "class of a loaded profile", same or spellings)

    def holds_class(self, cls: type) -> bool:
        """Whether *cls* is a standard DEXPI class or a class of this registry's profiles."""
        key = profile_class_key(cls)
        return key is None or self._classes.get(key.identity) is cls

    def _class_spelling(self, cls: type) -> str:
        key = profile_class_key(cls)
        if key is None:
            return cls.__name__
        prefix = self._profiles.get(key.identity.model_uri, (None, None))[1]
        return f"{prefix}/{key.identity.path}" if prefix else str(key.identity)

    def _resolve_class(self, name: str) -> Any:
        """What the loaders' class name or JSON ``uri`` stands for: a profile class by its
        qualified name, a standard class by its URI or Python name; None for neither."""
        found = self._classes_by_uri.get(name)
        if found is None and "://" in name:
            try:
                found = get_dexpi_class_from_uri(name)
            except AttributeError:
                return None
        return found if found is not None else getattr(pydexpi_classes, name, None)

    @staticmethod
    def _class_token(dexpi_class: type) -> str:
        """How a JSON element names a class to the loader: `_resolve_class` reads it back."""
        if is_profile_class(dexpi_class):
            return str(dexpi_class.uri)  # type: ignore[attr-defined]
        return dexpi_class.__name__

    def properties_of(self, cls: type) -> tuple[ExtensionProperty, ...]:
        """Every property of the profiles that an object of *cls* may hold."""
        found = self._applicable.get(cls)
        if found is None:
            found = tuple(p for p in self._properties.values() if issubclass(cls, p.applies_to))
            self._applicable[cls] = found
        return found

    def property(self, name: str | QualifiedName, cls: type) -> ExtensionProperty:
        """The property *name* spells for an object of *cls*: ``prefix/Package.Owner.Property``,
        ``prefix/Property`` where it names one property of the class, or the qualified name.

        Raises
        ------
        ProfileError
            For a name that names no property, one that does not apply to *cls*, or a short
            form that names more than one; with a suggestion where one is close.
        """
        found = self._property_names.get(str(name), [])
        applying = [p for p in found if issubclass(cls, p.applies_to)]
        if len(applying) == 1:
            return applying[0]
        class_name = self._class_spelling(cls)
        if applying:
            raise ProfileError(
                f"{name!r} names more than one property of {class_name}: "
                f"{', '.join(p.spelling for p in applying)}. Write the full form."
            )
        if found:
            raise ProfileError(
                f"{found[0].spelling} does not apply to {class_name}: it is declared for "
                f"{self._class_spelling(found[0].applies_to)} and its subclasses."
            )
        spellings = [s for p in self.properties_of(cls) for s in (p.short_spelling, p.spelling)]
        raise self._unknown(str(name), f"extension property of {class_name}", spellings)

    def _declared(self, name: str, cls: type) -> list[ExtensionProperty]:
        """The properties named *name* that the profile class *cls*, or one of its profile
        supertypes, declares itself -- not those a class extension injects into it. DEXPI XML
        writes these bare on an object of the class, as it writes standard ones (ADR 0004, X2);
        empty for a standard class."""
        found = []
        for prop in self.properties_of(cls):
            key = profile_class_key(prop.applies_to)
            owner = QualifiedName(prop.identity.model_uri, prop.identity.path.rpartition(".")[0])
            if prop.name == name and key is not None and key.identity == owner:
                found.append(prop)
        return found

    # -- values -------------------------------------------------------------------------------

    def _checked(
        self, obj: PyDexpiBaseModel, prop: ExtensionProperty, value: Any, where: str = ""
    ) -> Any:
        """*value* as stored, after the checks of *prop*; None means "no value". Messages begin
        with *where*, by default the object and the property in this registry's spelling."""
        where = where or f"{self._class_spelling(type(obj))} {obj.id}: {prop.spelling}"
        if value is None:
            return None
        values = tuple(value) if isinstance(value, (list, tuple)) else (value,)
        if not prop.many and isinstance(value, (list, tuple)):
            raise ProfileError(f"{where} takes one value, not a {type(value).__name__}.")
        if prop.many and not isinstance(value, (list, tuple)):
            raise ProfileError(f"{where} takes a list of values, not a {type(value).__name__}.")
        if prop.upper is not None and len(values) > prop.upper:
            raise ProfileError(f"{where} takes at most {prop.upper} values, not {len(values)}.")
        if prop.category != "data":  # reference data: this registry's datum (X8)
            values = tuple(self._datum_value(v, prop, where) for v in values)
        try:
            values = tuple(prop.accept(item) for item in values)
        except ValueMismatch as mismatch:
            raise ProfileError(f"{where}: {mismatch.message}") from None
        if prop.category != "data":  # an object is itself, whatever another equals; a datum
            # is its name
            keys = {v if isinstance(v, ProfileDatum) else id(v) for v in values}
            repeated = prop.is_unique and len(keys) < len(values)
        else:
            repeated = prop.is_unique and any(v in values[:i] for i, v in enumerate(values))
        if repeated:
            raise ProfileError(f"{where} holds each value once.")
        if prop.category == "composition":
            for item in values:  # a composition is a tree (S2): never the owner, or above it
                if any(composed is obj for composed in composed_objects(item)):
                    raise ProfileError(
                        f"{where}: {self._class_spelling(type(item))} {item.id} composes "
                        f"{obj.id} already, which cannot compose it in turn."
                    )
        return (values or None) if prop.many else values[0]

    def get(self, obj: PyDexpiBaseModel, name: str | QualifiedName) -> Any:
        """The value of an extension property of *obj*: a copy where it could be changed, a
        tuple for a property of several values (empty when unset), None when a single one is
        unset (R3)."""
        prop = self.property(name, type(obj))
        container = extension_container(obj)
        if container is None or prop.identity not in container:
            return () if prop.many else None
        return container[prop.identity]

    def set(self, obj: PyDexpiBaseModel, name: str | QualifiedName, value: Any) -> None:
        """Set an extension property of *obj* after checking it against the profile: its type,
        bound unit and upper bound, and the class it applies to. A list or tuple for a property
        of several values; None, or an empty list, removes it. *obj* keeps its class, and is
        unchanged when the value does not fit."""
        prop = self.property(name, type(obj))
        self._refuse_reference_data(obj, prop)
        self._set(obj, prop, self._checked(obj, prop, value))

    def _refuse_reference_data(self, obj: PyDexpiBaseModel, prop: ExtensionProperty) -> None:
        """Refuse to change an object of a profile's reference data, which is read-only (X8)."""
        if is_reference_data(obj):
            raise ProfileError(
                f"{self._class_spelling(type(obj))} {obj.id} is reference data of a profile, "
                f"read-only: {prop.spelling} cannot be changed."
            )

    def add(self, obj: PyDexpiBaseModel, name: str | QualifiedName, value: Any) -> None:
        """Add one value to an extension property of *obj* that holds several, after the checks
        of `set` (type, upper bound, uniqueness); at the end, for an ordered one."""
        prop = self._several(obj, name, "add")
        self._refuse_reference_data(obj, prop)
        held = self.get(obj, prop.identity)
        self._set(obj, prop, self._checked(obj, prop, (*held, value)))

    def remove(self, obj: PyDexpiBaseModel, name: str | QualifiedName, value: Any) -> None:
        """Remove one value from an extension property of *obj* that holds several: the first
        equal to *value*, the object itself for a composition or reference.

        Raises
        ------
        ProfileError
            If the property holds no such value.
        """
        prop = self._several(obj, name, "remove")
        self._refuse_reference_data(obj, prop)
        held = list(self.get(obj, prop.identity))
        same = (
            (lambda v: v is value)
            if prop.category != "data" and not isinstance(value, ProfileDatum)
            else (lambda v: v == value)
        )
        index = next((i for i, v in enumerate(held) if same(v)), None)
        if index is None:
            raise ProfileError(
                f"{self._class_spelling(type(obj))} {obj.id}: {prop.spelling} holds no {value!r}."
            )
        del held[index]
        self._set(obj, prop, self._checked(obj, prop, held))

    def _several(
        self, obj: PyDexpiBaseModel, name: str | QualifiedName, verb: str
    ) -> ExtensionProperty:
        prop = self.property(name, type(obj))
        if not prop.many:
            raise ProfileError(
                f"{self._class_spelling(type(obj))} {obj.id}: {prop.spelling} holds one value; "
                f"set it instead of {verb}ing one."
            )
        return prop

    def literal(self, name: str | QualifiedName) -> ProfileLiteral:
        """A literal of a profile's enumeration: ``prefix/Package.Enumeration.Literal`` or its
        qualified name (S3)."""
        found = self._literals.get(str(name))
        if found is None:
            raise self._unknown(
                str(name),
                "literal of a loaded profile",
                [t for t in self._literals if "#" not in t],
            )
        return found

    # -- reference data (X8, option R-b) ---------------------------------------------------------

    def reference_data(self, name: str | QualifiedName) -> ProfileDatum:
        """The datum of a profile's reference data that a reference holds: a named ``<Object>``
        of a profile model, spelled ``prefix/<path>`` (``Codes/Codes.TypeCodes.Motor``),
        ``prefix/<name>`` where one datum of the profile has that name (``Codes/S1``), or by its
        qualified name. A `ProfileDatum` names it; `resolve` gives its object.

        Raises
        ------
        ProfileError
            For a name that spells no datum, with a suggestion where one is close, or a short
            form several data share.
        """
        return self._data.lookup(str(name))

    def all_reference_data(self) -> tuple[ProfileDatum, ...]:
        """Every datum of the profiles' reference data, in the order of their qualified names."""
        return tuple(sorted(datum for datum, _ in self._data.data.values()))

    def resolve(self, value: ProfileDatum | str | QualifiedName | PyDexpiBaseModel) -> Any:
        """The read-only object of a datum of reference data -- a `ProfileDatum`, or its
        spelling as `reference_data` reads it -- whose values this registry reads (`get`); an
        object of a model is itself, so that what a reference holds resolves whichever it is.

        The object is built from the profile file when first asked for, with everything its
        top-level object composes, and kept as long as the registry lives. What is returned is a
        deep copy of it and of what it composes (R3): assigning to it, by any means, changes
        nothing the registry holds or hands out later. Changing it through the registry is
        refused all the same, since it is reference data; a reference given it holds its datum.

        Raises
        ------
        ProfileError
            For a datum no profile of this registry holds.
        ProfileDefinitionError
            If the profile's reference data cannot be read: built lazily, an object is checked
            when it is first built (`check_reference_data` builds them all).
        """
        if isinstance(value, PyDexpiBaseModel):
            return value
        datum = value if isinstance(value, ProfileDatum) else self.reference_data(value)
        held = self._data.data.get(datum.identity)
        if held is None:
            raise ProfileError(
                f"{datum} is no reference data of a profile of this registry (loaded: "
                f"{', '.join(self._profiles) or 'none'})."
            )
        return handed_out_copy(self._objects(datum.identity.model_uri, held[1].top)[datum.identity])

    def check_reference_data(self) -> int:
        """Build every object of the profiles' reference data, named or not, as `resolve`
        would: what reads them all at once, and so checks them all. Returns how many top-level
        objects there are.

        Raises
        ------
        ProfileDefinitionError
            For the first that cannot be read.
        """
        count = 0
        for uri, (model, _) in self._profiles.items():
            tops = {definition.top for definition in model.objects}
            for top in sorted(tops):
                self._objects(uri, top)
            count += len(tops)
        return count

    def _datum_problem(self, value: Any) -> str | None:
        """Why the object of the datum *value* cannot be built, or None: it is built, and kept,
        as `resolve` builds it, so that a model referring to it is checked against what it
        refers to (S6). None for anything that is no datum of this registry, and while reference
        data are being built: a datum is checked by itself, and what it refers to only for
        existing with a fitting class (`_checked`), so that its verdict depends on no other
        datum, nor on the order data are built in (A1)."""
        if not isinstance(value, ProfileDatum) or getattr(_BUILDING_DATA, "depth", 0):
            return None
        held = self._data.data.get(value.identity)
        if held is None:
            return None
        key = (value.identity.model_uri, held[1].top)
        if key in self._unbuildable:
            return self._unbuildable[key]
        try:
            self._objects(*key)
        except ProfileError as error:
            self._unbuildable[key] = str(error)
            return str(error)
        return None

    def _objects(self, uri: str, top: int) -> dict[QualifiedName, PyDexpiBaseModel]:
        """The objects of the *top*-th top-level object of the profile *uri*, built once."""
        found = self._built.get((uri, top))
        if found is None:
            with self._building:  # one build per object, whichever thread asks first
                found = self._built.get((uri, top))
                if found is None:
                    model, prefix = self._profiles[uri]
                    _BUILDING_DATA.depth = getattr(_BUILDING_DATA, "depth", 0) + 1
                    try:
                        found = build_objects(self, model, prefix, top)
                    finally:
                        _BUILDING_DATA.depth -= 1
                    self._built[uri, top] = found
        return found

    def _datum_value(self, value: Any, prop: ExtensionProperty, where: str) -> Any:
        """*value* of a composition or reference as held: a datum as this registry's own, and
        an object of reference data -- what `resolve` returned -- as its datum, for a
        reference; refused for a composition, which would make a model compose an object of
        the registry (X8, R-b: a model holds no object it does not compose)."""
        if isinstance(value, ProfileDatum):
            return self._datum(value, where)
        if not is_reference_data(value):
            return value
        if prop.category == "composition":
            raise ProfileError(
                f"{where}: {self._class_spelling(type(value))} {value.id} is reference data of "
                f"a profile, which a model refers to and never composes."
            )
        identity = reference_data_identity(value)
        if identity is not None and identity in self._data.data:
            return self._data.data[identity][0]
        raise ProfileError(
            f"{where}: {self._class_spelling(type(value))} {value.id} is an unnamed object of "
            f"reference data, or one of another registry; refer to a datum by "
            f"`reference_data(...)`."
        )

    def _datum(self, datum: ProfileDatum, where: str) -> ProfileDatum:
        """This registry's own *datum*, which carries its class; ProfileError if it holds none."""
        held = self._data.data.get(datum.identity)
        if held is None:
            spellings = [text for text in self._data.full if "#" not in text]
            raise ProfileError(
                f"{where}: {datum} is no reference data of a profile here."
                f"{suggestion(str(datum.identity.path), spellings)}"
            )
        return held[0]

    @staticmethod
    def _set(obj: PyDexpiBaseModel, prop: ExtensionProperty, stored: Any) -> None:
        """Store a value `_checked` returned."""
        container = extension_container(obj) or ExtensionValues()
        replace_extension_container(obj, container.replaced(prop.identity, stored, prop.kind))

    def create(
        self,
        cls: type[PyDexpiBaseModel] | str | QualifiedName,
        extensions: Mapping[str | QualifiedName, Any] | None = None,
        /,
        **fields: Any,
    ) -> PyDexpiBaseModel:
        """Build an object from its standard *fields* and its *extensions*, by property spelling.

        A validation boundary (R3): an object whose values do not satisfy the profile's
        multiplicities is refused, as is an abstract profile class or one this registry does not
        hold.
        """
        target = cls if isinstance(cls, type) else self.profile_class(cls)
        key = profile_class_key(target)
        if not self.holds_class(target) or (key and key.abstract):
            raise ProfileError(
                f"{self._class_spelling(target)} is abstract in its profile, or of a profile this "
                f"registry does not hold; it has no objects here."
            )
        obj = target(**fields)
        for name, value in (extensions or {}).items():
            self.set(obj, name, value)
        issues = self._issues(composed_objects(obj))  # what it refers to is not its own
        if issues:
            raise ProfileError("; ".join(str(issue) for issue in issues))
        return obj

    # -- validation: through `pydexpi.validation.validate(..., schema_registry=)` -------------

    def _issues(
        self, objects: Iterable[PyDexpiBaseModel], root: PyDexpiBaseModel | None = None
    ) -> list[ProfileIssue]:
        """What *objects* hold or lack against the profiles (R3, R8): each value checked again,
        each property's ``lower`` <= number of values <= ``upper``, and objects of abstract or
        foreign profile classes, values and document profiles this registry does not hold.
        Given the *root* of the model they are reachable from, the checks of its object graph
        too (`_graph_issues`)."""
        objects = list(objects)
        issues: list[ProfileIssue] = []
        for obj in objects:
            cls, class_name = type(obj), self._class_spelling(type(obj))
            key = profile_class_key(cls)
            if key is not None and (key.abstract or not self.holds_class(cls)):
                state = (
                    "abstract in its profile" if self.holds_class(cls) else "not of a profile here"
                )
                issues.append(
                    ProfileIssue(obj.id, class_name, f"is of the class {key.identity}, {state}.")
                )
                continue
            container = extension_container(obj)
            missing = sorted(container.profiles - set(self._profiles)) if container else []
            issues += [
                ProfileIssue(obj.id, class_name, f"was read with {uri}, which is not loaded here.")
                for uri in missing
            ]
            for identity in container or ():
                prop = self._properties.get(identity)
                if prop is None or not issubclass(cls, prop.applies_to):
                    issues.append(
                        ProfileIssue(
                            obj.id,
                            class_name,
                            f"holds {identity}, which no profile here declares for it.",
                            identity,
                        )
                    )
                    continue
                try:
                    self._checked(obj, prop, container[identity])
                except ProfileError as error:
                    issues.append(ProfileIssue(obj.id, class_name, str(error), identity))
                    continue
                if prop.category == "reference":  # each datum it refers to must build (S6)
                    value = container[identity]
                    for item in value if isinstance(value, tuple) else (value,):
                        problem = self._datum_problem(item)
                        if problem is not None:
                            issues.append(
                                ProfileIssue(
                                    obj.id,
                                    class_name,
                                    f"{prop.spelling} refers to the reference data {item}, which "
                                    f"cannot be built: {problem}",
                                    identity,
                                )
                            )
            for prop in self.properties_of(cls):
                held = (
                    container[prop.identity] if container and prop.identity in container else None
                )
                count = 0 if held is None else len(held) if prop.many else 1
                if count < prop.lower:
                    issues.append(
                        ProfileIssue(
                            obj.id,
                            class_name,
                            f"{prop.spelling} holds {count} value(s), at least {prop.lower} are required.",
                            prop.identity,
                        )
                    )
        if root is not None:
            issues += self._graph_issues(root, objects)
        return issues

    def _graph_issues(
        self, root: PyDexpiBaseModel, objects: list[PyDexpiBaseModel]
    ) -> list[ProfileIssue]:
        """The checks of one object graph across standard and extension properties (S2, R4),
        for the model *root* and the *objects* reachable from it: `graph_issues` (one owner, no
        composition cycle, one id, references into the model), and each reference property's
        opposite multiplicity, how many objects refer to one target."""
        issues = graph_issues(
            root,
            objects,
            self._class_spelling,
            lambda name: p.spelling if (p := self._properties.get(name)) else str(name),
        )
        in_model = {id(obj) for obj in composed_objects(root)}
        referring: dict[tuple[QualifiedName, int], int] = defaultdict(int)
        for obj in objects:
            container = extension_container(obj) if obj.__pydantic_private__ is not None else None
            for name in container or ():
                if container.kind(name).category == "reference":
                    value = container[name]
                    for target in value if isinstance(value, tuple) else (value,):
                        referring[name, id(target)] += 1
        for prop in self._properties.values():
            if prop.category != "reference" or prop.opposite_lower is None:
                continue
            targets = cast(ObjectValue, prop.value_type).classes
            for obj in objects:
                if id(obj) not in in_model or not isinstance(obj, targets):
                    continue
                count = referring.get((prop.identity, id(obj)), 0)
                most = prop.opposite_upper
                if count < prop.opposite_lower or (most is not None and count > most):
                    bounds = f"{prop.opposite_lower}..{'*' if most is None else most}"
                    issues.append(
                        ProfileIssue(
                            obj.id,
                            self._class_spelling(type(obj)),
                            f"is referred to by {count} object(s) through {prop.spelling}, "
                            f"which allows {bounds}.",
                            prop.identity,
                        )
                    )
        return issues

    def _unevaluated(
        self, objects: Iterable[PyDexpiBaseModel], whole: bool = True
    ) -> tuple[str, ...]:
        """The constraints that apply to *objects* but are not evaluated (R8). Every constraint
        a profile states is evaluated on a *whole* model; on objects validated on their own, or
        a part of a model, the checks of the object graph (S2) are not, where they apply: an
        object with a composition or reference property, or one a reference property's opposite
        multiplicity counts."""
        if whole:
            return ()
        counted = tuple(
            cls
            for p in self._properties.values()
            # An opposite multiplicity of 0..* holds whatever refers: nothing to evaluate.
            if p.category == "reference" and (p.opposite_lower or p.opposite_upper is not None)
            for cls in cast(ObjectValue, p.value_type).classes
        )
        applies = any(
            any(p.category != "data" for p in self.properties_of(type(obj)))
            or isinstance(obj, counted)
            for obj in objects
        )
        if not applies:
            return ()
        graph = (
            "the object graph of the whole model (one owner, no composition cycle, one id, "
            "extension references into the model, opposite multiplicities): validate the "
            "whole EngineeringModel"
        )
        return (graph,)

    def _bind(self, root: PyDexpiBaseModel) -> list[PyDexpiBaseModel]:
        """Record that a document was read with this registry's profiles (R8): on its *root* and
        on every object a profile constrains, one of a profile class or one a property of the
        profiles applies to, so that the context goes wherever such an object goes. Returns the
        objects reachable from *root*."""
        objects = reachable_objects(root)
        if self._profiles:
            profiles = frozenset(self._profiles)
            for obj in objects:
                if obj is root or is_profile_class(type(obj)) or self.properties_of(type(obj)):
                    container = extension_container(obj) or ExtensionValues()
                    replace_extension_container(obj, container.with_profiles(profiles))
        return objects
