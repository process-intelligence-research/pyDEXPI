"""Refuse a model with profile information where an operation cannot handle it yet (R5).

The operations that walk a model's fields read standard fields only. Given a model holding
extension values, objects of a profile class or a profile context, they would write, compare or
show it without them, silently. Until each handles them (ADR 0004, stages 3 to 5), each calls
`refuse_profile_information` first. For a model without profile information nothing changes,
and until a process has made any, the model is not even walked.
"""

from __future__ import annotations

import weakref
from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import Any

from pydexpi.profiles.classes import ProfileClassKey, is_profile_class, profile_class_key
from pydexpi.profiles.errors import ProfileInformationError, ProfileIssue
from pydexpi.profiles.value_types import ProfileDatum
from pydexpi.profiles.values import profile_information_created
from pydexpi.pydexpi_classes._base import PyDexpiBaseModel, extension_container
from pydexpi.toolkits.base_model_utils import (
    get_composition_attributes_from_class,
    get_reference_attributes_from_class,
)

__all__ = [
    "composition_fields",
    "profile_information",
    "reachable_objects",
    "refuse_own_profile_information",
]

_fields: weakref.WeakKeyDictionary[type, tuple[tuple[str, ...], tuple[str, ...]]] = (
    weakref.WeakKeyDictionary()
)


def _object_fields(cls: type) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The composition fields of *cls*, and its composition and reference fields, sorted."""
    found = _fields.get(cls)
    if found is None:
        composition = tuple(sorted(get_composition_attributes_from_class(cls)))
        references = get_reference_attributes_from_class(cls)
        found = composition, tuple(sorted({*composition, *references}))
        _fields[cls] = found
    return found


def composition_fields(cls: type) -> tuple[str, ...]:
    """The composition fields of *cls*, sorted."""
    return _object_fields(cls)[0]


def reachable_objects(*roots: Any) -> list[PyDexpiBaseModel]:
    """Every pyDEXPI object reachable from *roots* through compositions and references, standard
    and extension ones, once each, in document order: an object before what it composes, its
    standard attributes in name order, then its extension properties in qualified-name order."""
    found: list[PyDexpiBaseModel] = []
    seen: set[int] = set()
    pending: list[Any] = list(reversed(roots))
    fields: dict[type, tuple[str, ...]] = {}  # this walk's, to spare the weak lookup
    while pending:
        obj = pending.pop()
        if not isinstance(obj, PyDexpiBaseModel) or id(obj) in seen:
            continue
        seen.add(id(obj))
        found.append(obj)
        cls = type(obj)
        names = fields.get(cls)
        if names is None:
            names = fields[cls] = _object_fields(cls)[1]
        values = obj.__dict__
        children: list[Any] = []
        for name in names:
            value = values.get(name)
            if type(value) is list:
                children += value
            elif value is not None:
                children.append(value)
        if obj.__pydantic_private__ is not None:  # extension objects (stage 4, S2), by name
            for value in (extension_container(obj) or {}).values():
                children += value if isinstance(value, tuple) else (value,)
        children.reverse()
        pending += children
    return found


def _issues_of(obj: PyDexpiBaseModel) -> list[ProfileIssue]:
    key = profile_class_key(type(obj))
    class_name = str(key.identity) if key is not None else type(obj).__name__
    issues = [ProfileIssue(obj.id, class_name, f"profile class {key.identity}")] if key else []
    container = extension_container(obj)
    if container is not None:
        issues += [
            ProfileIssue(obj.id, class_name, f"profile context {uri}")
            for uri in sorted(container.profiles)
        ]
        issues += [
            ProfileIssue(obj.id, class_name, f"extension value {name}", name) for name in container
        ]
    return issues


def holders(objects: Iterable[PyDexpiBaseModel]) -> list[PyDexpiBaseModel]:
    """The *objects* that hold profile information: of a profile class, or with a container."""
    profile_classes: dict[type, bool] = {}
    found = []
    for obj in objects:
        # A standard object has no private state and is of no profile class: skip it cheaply.
        cls = type(obj)
        held = profile_classes.get(cls)
        if held is None:
            held = profile_classes[cls] = is_profile_class(cls)
        if held or obj.__pydantic_private__ is not None:
            found.append(obj)
    return found


def _class_uris(key: ProfileClassKey) -> set[str]:
    """The profiles a profile class and its profile supertypes come from, and those they
    import."""
    found = {key.identity.model_uri, *key.imports}
    for base in key.bases:
        if isinstance(base, ProfileClassKey):
            found |= _class_uris(base)
    return found


def used_profiles(objects: Iterable[PyDexpiBaseModel]) -> set[str]:
    """The URIs of the profiles *objects* are bound to (their profile context) or use: by a
    profile class, its profile supertypes included, or by an extension value -- the property's
    profile, and the profile of each datum of reference data a reference names (X8) -- with
    every profile a used profile imports, as far as the classes and values record them (#86)."""
    uris: set[str] = set()
    for obj in holders(objects):
        key = profile_class_key(type(obj))
        if key is not None:
            uris |= _class_uris(key)
        container = extension_container(obj)
        if container is not None:
            uris |= container.profiles | {name.model_uri for name in container}
            for name in container:
                uris |= container.kind(name).imports
                if container.kind(name).category == "reference":
                    value = container[name]
                    for item in value if isinstance(value, tuple) else (value,):
                        if isinstance(item, ProfileDatum):
                            uris |= {item.identity.model_uri, *item.imports}
    return uris


def profile_information(*roots: Any) -> list[ProfileIssue]:
    """Every profile class, profile context and extension value reachable from *roots*, in
    document order; empty for a model without profile information."""
    if not profile_information_created():
        return []
    return [issue for obj in holders(reachable_objects(*roots)) for issue in _issues_of(obj)]


def refuse_profile_information(operation: str, *roots: Any) -> None:
    """Raise `ProfileInformationError` if anything reachable from *roots* holds profile
    information that *operation* ("The diff") would lose."""
    issues = profile_information(*roots)
    if issues:
        raise ProfileInformationError(operation, issues)


def refuse_own_profile_information(operation: str, obj: Any, detail: str = "") -> None:
    """Raise `ProfileInformationError` if *obj* itself, not what it reaches, holds profile
    information; for a walk that visits every object anyway. *detail* ends the message."""
    if profile_information_created() and isinstance(obj, PyDexpiBaseModel):
        issues = _issues_of(obj)
        if issues:
            raise ProfileInformationError(operation, issues, detail)


def _extension_objects(obj: PyDexpiBaseModel, category: str) -> list[tuple[Any, PyDexpiBaseModel]]:
    """``(qualified name, object)`` for each object *obj* holds in its extension properties of
    *category*, ``"composition"`` or ``"reference"``."""
    container = extension_container(obj) if obj.__pydantic_private__ is not None else None
    found = []
    for name in container or ():
        if container.kind(name).category == category:
            value = container[name]
            found += [(name, item) for item in (value if isinstance(value, tuple) else (value,))]
    return found


def composed_objects(root: Any) -> list[PyDexpiBaseModel]:
    """*root* and every object it composes, through standard and extension compositions, once
    each: the subtree an object owns, without what it merely refers to."""
    found: list[PyDexpiBaseModel] = []
    seen: set[int] = set()
    pending: list[Any] = [root]
    while pending:
        obj = pending.pop()
        if not isinstance(obj, PyDexpiBaseModel) or id(obj) in seen:
            continue
        seen.add(id(obj))
        found.append(obj)
        children: list[Any] = []
        for name in composition_fields(type(obj)):
            value = obj.__dict__.get(name)
            children += value if type(value) is list else [value]
        children += [item for _, item in _extension_objects(obj, "composition")]
        pending += reversed(children)
    return found


def _class_label(cls: type) -> str:
    key = profile_class_key(cls)
    return str(key.identity) if key is not None else cls.__name__


def graph_issues(
    root: PyDexpiBaseModel,
    objects: Iterable[PyDexpiBaseModel],
    spell_class: Callable[[type], str] = _class_label,
    spell_property: Callable[[Any], str] = str,
    references: bool = True,
) -> list[ProfileIssue]:
    """What breaks the one object graph of the model *root* where extension properties are
    involved (stage 4, S2, R4), among the *objects* reachable from it: an object composed by
    more than one object or by itself, an id shared with an object composed through an extension,
    and an extension reference to an object the model does not compose. Needs no registry: the
    objects record each value's category. What standard fields alone do is standard
    validation's to report. *spell_class* and *spell_property* name classes and properties in
    the messages; *references* False leaves out the check of references, for a part of a model,
    which refers to the rest of it."""
    objects = list(objects)
    owners: dict[int, list[tuple[PyDexpiBaseModel, str, bool]]] = defaultdict(list)
    children: dict[int, list[tuple[PyDexpiBaseModel, bool]]] = defaultdict(list)
    held_references: list[tuple[PyDexpiBaseModel, Any, PyDexpiBaseModel]] = []
    for obj in objects:
        for field in composition_fields(type(obj)):
            value = obj.__dict__.get(field)
            for child in value if type(value) is list else (value,):
                if isinstance(child, PyDexpiBaseModel):
                    owners[id(child)].append((obj, field, False))
                    children[id(obj)].append((child, False))
        for name, child in _extension_objects(obj, "composition"):
            owners[id(child)].append((obj, spell_property(name), True))
            children[id(obj)].append((child, True))
        held_references += [
            (obj, name, target) for name, target in _extension_objects(obj, "reference")
        ]
    issues: list[ProfileIssue] = []
    # What the model composes, and what of it an extension composition holds or sits below,
    # on any path: the objects whose problems are the profile's to report, as the standard
    # rules leave exactly these out (ModelCompositionTreeUnique).
    in_model = {id(root)}
    pending = [root]
    while pending:
        owner = pending.pop()
        for child, _ in children.get(id(owner), ()):
            if id(child) not in in_model:
                in_model.add(id(child))
                pending.append(child)
    through_extension: set[int] = set()
    pending = [
        child
        for owner in objects
        if id(owner) in in_model
        for child, extension in children.get(id(owner), ())
        if extension
    ]
    while pending:
        obj = pending.pop()
        if id(obj) not in through_extension:
            through_extension.add(id(obj))
            pending += [child for child, _ in children.get(id(obj), ())]
    # A composition cycle through at least one extension composition: an object its own
    # descendant. One of standard compositions alone is the standard rules' to report.
    state: dict[int, int] = {}  # 1 on the path, 2 done
    for start in objects:
        if id(start) in state:
            continue
        # Each entry: an object, its edges left, and whether the edge into it is an extension.
        stack = [(start, iter(children.get(id(start), ())), False)]
        position = {id(start): 0}
        state[id(start)] = 1
        while stack:
            node, edges, _ = stack[-1]
            for child, extension in edges:
                if state.get(id(child)) == 1:
                    on_cycle = stack[position[id(child)] + 1 :]
                    if not (extension or any(into for _, _, into in on_cycle)):
                        continue
                    issues.append(
                        ProfileIssue(
                            child.id,
                            spell_class(type(child)),
                            f"composes itself, through {spell_class(type(node))} {node.id}; a "
                            f"composition is a tree.",
                        )
                    )
                elif id(child) not in state:
                    state[id(child)] = 1
                    position[id(child)] = len(stack)
                    stack.append((child, iter(children.get(id(child), ())), extension))
                    break
            else:
                state[id(node)] = 2
                stack.pop()
    for obj in objects:
        held = owners.get(id(obj), ())
        if len(held) > 1 and (
            id(obj) in through_extension or any(extension for _, _, extension in held)
        ):
            composing = ", ".join(f"{spell_class(type(o))} {o.id} ({name})" for o, name, _ in held)
            issues.append(
                ProfileIssue(
                    obj.id,
                    spell_class(type(obj)),
                    f"is composed by more than one object: {composing}.",
                )
            )
    by_id: dict[str, list[PyDexpiBaseModel]] = defaultdict(list)
    for obj in objects:
        if id(obj) in in_model:
            by_id[obj.id].append(obj)
    for object_id, same in by_id.items():
        if len(same) > 1 and any(id(o) in through_extension for o in same):
            issues.append(
                ProfileIssue(
                    object_id,
                    spell_class(type(same[0])),
                    f"has the id of {len(same) - 1} other object(s) of the model; an id names "
                    f"one object.",
                )
            )
    for obj, name, target in held_references if references else ():
        # A datum of reference data is no object of the model: it names one of its profile
        # (X8), which never dangles; the registry checks that it holds it.
        if not isinstance(target, ProfileDatum) and id(target) not in in_model:
            issues.append(
                ProfileIssue(
                    obj.id,
                    spell_class(type(obj)),
                    f"{spell_property(name)} refers to {spell_class(type(target))} {target.id}, "
                    f"which the model does not compose.",
                    name,
                )
            )
    return issues


def refuse_broken_graph(operation: str, root: Any) -> None:
    """Raise `ProfileError` if what *root* composes holds a composition cycle or an object
    composed twice, where extension properties are involved, or -- for a whole
    `EngineeringModel` -- an extension reference out of it: what a document cannot hold and
    read back (R3). Nothing is walked in a process that never made profile information."""
    if not profile_information_created() or not isinstance(root, PyDexpiBaseModel):
        return
    objects = reachable_objects(root)
    if not holders(objects):
        return
    whole = type(root).__name__ == "EngineeringModel"
    issues = graph_issues(root, objects, references=whole)
    if issues:
        from pydexpi.profiles.errors import ProfileError

        listed = "\n".join(f"  {issue}" for issue in issues[:5])
        more = f"\n  ... and {len(issues) - 5} more" if len(issues) > 5 else ""
        raise ProfileError(
            f"{operation} cannot write the model: its object graph is broken where extension "
            f"properties are involved; validate it with the schema registry.\n{listed}{more}"
        )


def refuse_composition_cycle(operation: str, *roots: Any) -> None:
    """Raise `ProfileError` if what *roots* compose holds a composition cycle an extension
    composition is part of: *operation* walks compositions recursively and would never end. A
    cycle of standard compositions alone the operation refuses itself (#84). Nothing is walked
    in a process that never made profile information, nor for a model without an extension
    composition."""
    if not profile_information_created():
        return
    for root in roots:
        objects = composed_objects(root)
        if not any(_extension_objects(obj, "composition") for obj in holders(objects)):
            continue
        cycles = [i for i in graph_issues(root, objects) if "composes itself" in i.message]
        if cycles:
            from pydexpi.profiles.errors import ProfileError

            raise ProfileError(
                f"{operation} cannot handle a model whose composition is no tree: "
                f"{cycles[0]} Validate it with its schema registry."
            )
