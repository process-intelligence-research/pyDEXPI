"""A DEXPI XML export of a model with profile information, on request, and its report (R7).

DEXPI XML cannot carry extensions until their convention is agreed (ADR 0004, stage 5), so
`DexpiXmlSerializer` refuses such a model, and `DexpiXmlSerializer.export_lossy` writes it as valid
standard DEXPI without that information: extension values are left out, and with them every object
composed only through an extension composition (stage 4); a standard reference to such an object
is left out too, and a required one refuses the export. An object of a profile class that stays is
written as the nearest *concrete* DEXPI class it derives from that fits every attribute it is
composed or referred to in and holds every value it has. Where none does, the lossy export is
refused too. It works on a copy; the model is unchanged.
"""

from __future__ import annotations

import functools
import typing
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from pydexpi.profiles.classes import (
    ABSTRACT_DEXPI_CLASSES,
    fields_class,
    profile_class_key,
    standard_classes,
)
from pydexpi.profiles.errors import ProfileExportError
from pydexpi.profiles.guard import composition_fields, profile_information, reachable_objects
from pydexpi.profiles.identity import QualifiedName
from pydexpi.profiles.values import extension_values
from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes._base import (
    PyDexpiBaseModel,
    extension_container,
    replace_extension_container,
)
from pydexpi.toolkits.base_model_utils import (
    attribute_is_required,
    dexpi_attribute_name,
    get_composition_attributes_from_class,
    get_reference_attributes_from_class,
)

__all__ = [
    "AffectedReference",
    "ClassDowngrade",
    "LossyXmlExport",
    "OmittedObject",
    "OmittedReference",
    "OmittedValue",
    "XmlLossReport",
]


@dataclass(frozen=True)
class OmittedValue:
    """An extension value the document does not carry."""

    object_id: str
    object_class: str
    property: QualifiedName
    value: Any

    def __str__(self) -> str:
        return f"{self.object_class} {self.object_id}: {self.property} = {self.value!r}"


@dataclass(frozen=True)
class OmittedObject:
    """An object the document does not carry: composed only through an extension composition."""

    object_id: str
    object_class: str

    def __str__(self) -> str:
        return f"{self.object_class} {self.object_id}"


@dataclass(frozen=True)
class OmittedReference:
    """A standard reference the document does not carry, because its target is an object the
    document does not carry (`OmittedObject`)."""

    object_id: str
    object_class: str
    attribute: str
    target_id: str

    def __str__(self) -> str:
        return f"{self.object_class} {self.object_id}.{self.attribute} -> {self.target_id}"


@dataclass(frozen=True)
class ClassDowngrade:
    """An object of a profile class, written as a concrete DEXPI class it derives from."""

    object_id: str
    profile_class: QualifiedName
    written_as: str

    def __str__(self) -> str:
        return f"{self.profile_class} {self.object_id} written as {self.written_as}"


@dataclass(frozen=True)
class AffectedReference:
    """A reference to a downgraded object: a reader sees its target as the DEXPI class."""

    object_id: str
    object_class: str
    attribute: str
    target_id: str
    target_class: QualifiedName
    written_as: str

    def __str__(self) -> str:
        return (
            f"{self.object_class} {self.object_id}.{self.attribute} -> {self.target_id}, a "
            f"{self.target_class} written as {self.written_as}"
        )


@dataclass(frozen=True)
class XmlLossReport:
    """Everything a DEXPI XML export of a model with profile information leaves out or changes:
    the extension values, the objects composed only through an extension and the standard
    references to them, the profile classes written as DEXPI classes, the references to those
    objects, and the profiles the document was read with. Every object written keeps its id,
    standard attributes and the references the report does not list, so the document is complete
    standard DEXPI."""

    omitted_values: tuple[OmittedValue, ...] = ()
    class_downgrades: tuple[ClassDowngrade, ...] = ()
    affected_references: tuple[AffectedReference, ...] = ()
    profile_context: tuple[str, ...] = ()
    omitted_objects: tuple[OmittedObject, ...] = ()
    omitted_references: tuple[OmittedReference, ...] = ()

    def __bool__(self) -> bool:
        return any(
            (self.omitted_values, self.class_downgrades, self.profile_context, self.omitted_objects)
        )

    def __str__(self) -> str:
        sections = (
            ("Omitted extension values", self.omitted_values),
            ("Objects composed only through an extension, omitted", self.omitted_objects),
            ("References to those objects, omitted", self.omitted_references),
            ("Profile classes written as DEXPI classes", self.class_downgrades),
            ("References to those objects", self.affected_references),
            ("Profiles the document was read with", self.profile_context),
        )
        lines = []
        for title, entries in sections:
            if entries:
                lines += [f"{title} ({len(entries)}):", *(f"  {entry}" for entry in entries)]
        return "\n".join(lines) if lines else "Nothing left out."


@dataclass(frozen=True)
class LossyXmlExport:
    """A DEXPI XML document written without the model's profile information (``text``), and
    what that cost (``report``, empty for a model without profile information)."""

    text: str
    report: XmlLossReport


def _class_name(obj: PyDexpiBaseModel) -> str:
    key = profile_class_key(type(obj))
    return str(key.identity) if key is not None else type(obj).__name__


def _values(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [] if value is None else [value]


def _object_fields(cls: type) -> set[str]:
    return get_composition_attributes_from_class(cls) | get_reference_attributes_from_class(cls)


@functools.cache
def _admitted(owner: type, field: str) -> tuple[type, ...]:
    """The classes the attribute *field* of the standard class *owner* takes."""

    def members(annotation: Any) -> list[Any]:
        arguments = typing.get_args(annotation)
        return [m for a in arguments for m in members(a)] if arguments else [annotation]

    hints = typing.get_type_hints(owner, vars(pydexpi_classes))
    return tuple(m for m in members(hints[field]) if isinstance(m, type))


def _standard_tree(model: PyDexpiBaseModel) -> list[PyDexpiBaseModel]:
    """The objects a standard document of *model* holds: those it composes through standard
    compositions, itself first."""
    found, seen, pending = [], set(), [model]
    while pending:
        obj = pending.pop()
        if not isinstance(obj, PyDexpiBaseModel) or id(obj) in seen:
            continue
        seen.add(id(obj))
        found.append(obj)
        for name in composition_fields(type(obj)):
            pending += reversed(_values(obj.__dict__.get(name)))
    return found


def _plan(
    model: PyDexpiBaseModel,
) -> tuple[XmlLossReport, dict[int, type[PyDexpiBaseModel]], set[int]]:
    """The report of a lossy export of *model*, the DEXPI class each profile object it keeps
    becomes, and the objects it leaves out, by id().

    Raises `ProfileExportError` when an object of a profile class has no concrete DEXPI class to
    be written as, or a required standard reference names an object left out.
    """
    kept = _standard_tree(model)
    kept_ids = {id(obj) for obj in kept}
    left_out = [obj for obj in reachable_objects(model) if id(obj) not in kept_ids]
    # Only objects composed through an extension, and what they compose, are left out; an object
    # a standard reference names outside the model is standard DEXPI's own concern.
    composed = {id(obj) for obj in _composed_through_extensions(model)}
    left_out = [obj for obj in left_out if id(obj) in composed]
    left_out_ids = {id(obj) for obj in left_out}
    slots: dict[int, list[tuple[type, str]]] = defaultdict(list)
    for owner in kept:
        for name in _object_fields(type(owner)):
            for target in _values(owner.__dict__.get(name)):
                slots[id(target)].append((fields_class(type(owner)), name))
    omitted: list[OmittedValue] = []
    downgraded: dict[int, ClassDowngrade] = {}
    targets: dict[int, type[PyDexpiBaseModel]] = {}
    for obj in kept:
        omitted += [
            OmittedValue(obj.id, _class_name(obj), k, v)
            for k, v in extension_values(obj).items()
            if not _composes(v, left_out_ids)
        ]
        key = profile_class_key(type(obj))
        if key is None:
            continue
        held = {name for name, value in obj.__dict__.items() if value is not None and value != []}
        fitting = [
            candidate
            for candidate in standard_classes(type(obj))
            if candidate.__name__ not in ABSTRACT_DEXPI_CLASSES
            and held <= candidate.model_fields.keys()
            and all(issubclass(candidate, _admitted(*slot)) for slot in slots[id(obj)])
        ]
        if not standard_classes(type(obj)):
            # A profile class without a supertype (X6): standard DEXPI has no class for it.
            raise ProfileExportError(
                profile_information(obj),
                f" {key.identity} {obj.id} cannot be written as standard DEXPI either: its "
                f"class derives from no DEXPI class, so there is none to write it as, and a "
                f"standard composition holds it.",
                needs_registry=False,
            )
        if not fitting:
            raise ProfileExportError(
                profile_information(obj),
                f" {key.identity} {obj.id} cannot be written as standard DEXPI either: no "
                f"concrete DEXPI class it derives from holds its values and fits every attribute "
                f"it is composed or referred to in.",
                needs_registry=False,
            )
        targets[id(obj)] = fitting[0]
        downgraded[id(obj)] = ClassDowngrade(obj.id, key.identity, fitting[0].__name__)
    references = [
        (owner, name, target)
        for owner in kept
        for name in sorted(get_reference_attributes_from_class(type(owner)))
        for target in _values(owner.__dict__.get(name))
    ]
    affected = [
        AffectedReference(
            owner.id,
            _class_name(owner),
            dexpi_attribute_name(type(owner), name),
            target.id,
            downgraded[id(target)].profile_class,
            downgraded[id(target)].written_as,
        )
        for owner, name, target in references
        if id(target) in downgraded
    ]
    dropped = [
        OmittedReference(
            owner.id, _class_name(owner), dexpi_attribute_name(type(owner), name), target.id
        )
        for owner, name, target in references
        if id(target) in left_out_ids
    ]
    for owner, name, target in references:
        if (
            id(target) in left_out_ids
            and not isinstance(owner.__dict__.get(name), list)
            and attribute_is_required(fields_class(type(owner)), name)
        ):
            raise ProfileExportError(
                profile_information(owner),
                f" {_class_name(owner)} {owner.id} requires its reference "
                f"{dexpi_attribute_name(type(owner), name)} to {target.id}, an object composed "
                f"only through an extension, which standard DEXPI cannot hold.",
                needs_registry=False,
            )
    container = extension_container(model)
    context = tuple(sorted(container.profiles)) if container is not None else ()
    report = XmlLossReport(
        tuple(omitted),
        tuple(downgraded.values()),
        tuple(affected),
        context,
        tuple(OmittedObject(obj.id, _class_name(obj)) for obj in left_out),
        tuple(dropped),
    )
    return report, targets, left_out_ids


def _composes(value: Any, ids: set[int]) -> bool:
    """Whether an extension value is the objects of a composition left out, listed as such."""
    items = value if isinstance(value, tuple) else (value,)
    return bool(items) and all(id(item) in ids for item in items)


def _composed_through_extensions(model: PyDexpiBaseModel) -> list[PyDexpiBaseModel]:
    """Every object an extension composition holds, and what each composes, standard or not."""
    found: list[PyDexpiBaseModel] = []
    seen: set[int] = set()
    pending: list[Any] = []
    for obj in reachable_objects(model):
        container = extension_container(obj)
        for name in container or ():
            if container.kind(name).category == "composition":
                value = container[name]
                pending += value if isinstance(value, tuple) else [value]
    while pending:
        obj = pending.pop()
        if not isinstance(obj, PyDexpiBaseModel) or id(obj) in seen:
            continue
        seen.add(id(obj))
        found.append(obj)
        for name in composition_fields(type(obj)):
            pending += _values(obj.__dict__.get(name))
        container = extension_container(obj)
        for name in container or ():
            if container.kind(name).category == "composition":
                value = container[name]
                pending += value if isinstance(value, tuple) else [value]
    return found


def standard_copy(model: PyDexpiBaseModel) -> tuple[PyDexpiBaseModel, XmlLossReport]:
    """A deep copy of *model* as standard DEXPI, what a lossy export writes, and its report.

    Each object of a profile class it keeps is rebuilt, with validation, as its planned DEXPI
    class, and put wherever it was composed or referred to; a standard reference to an object it
    leaves out is removed. *model* is not changed.
    """
    report, targets, left_out = _plan(model)
    objects = reachable_objects(model)
    copied = model.model_copy(deep=True)
    copies = reachable_objects(copied)  # the same walk, so the same order
    replaced: dict[int, PyDexpiBaseModel] = {}
    gone = {
        id(copy) for original, copy in zip(objects, copies, strict=True) if id(original) in left_out
    }
    for original, copy in zip(objects, copies, strict=True):
        replace_extension_container(copy, None)
        target = targets.get(id(original))
        if target is not None:
            replaced[id(copy)] = target(**{n: copy.__dict__[n] for n in target.model_fields})
    for obj in [replaced.get(id(copy), copy) for copy in copies]:
        for name in _object_fields(type(obj)):
            value = obj.__dict__.get(name)
            if isinstance(value, list):
                obj.__dict__[name] = [
                    replaced.get(id(item), item) for item in value if id(item) not in gone
                ]
            elif value is not None and id(value) in gone:
                obj.__dict__[name] = None
            elif value is not None and id(value) in replaced:
                obj.__dict__[name] = replaced[id(value)]
    return replaced.get(id(copied), copied), report
