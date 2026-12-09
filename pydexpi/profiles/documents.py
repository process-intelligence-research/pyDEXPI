"""Profile information in pyDEXPI's JSON model (ADR 0004, stage 3).

The YAML notation is the JSON model spelled more briefly, so this is its representation too:

- A document names the profiles it uses in its root's ``"profiles"``: their versioned model
  URIs, sorted. It is bound to those and only those (R8); one that names none -- no
  ``"profiles"``, or an empty list -- is not bound, whatever registry reads it.
- An object's extension values are its ``"extensions"`` block, keyed by each property's
  qualified name, ``<model uri>#<path>``, after its ``"data"``. A data value is written as the
  JSON model writes a data value; a composition's value is the composed object written as the
  JSON model writes a composed object, its own ``"extensions"`` included; a reference's value is
  the referred object's id, as a standard ``"reference"`` writes it. A property of several values
  is a list, in the order the exporter writes a standard list: sorted in the canonical form unless
  the profile declares it ``isOrdered`` (stage 4, S6). Reading compositions and references back
  is not implemented yet.
- A reference to a datum of a profile's reference data, a named ``<Object>`` of its model (X8,
  option R-b), is written tagged, ``{"__datum__": "<model uri>#<path>"}``, where an object's id
  would be: a string is an id, so the tag tells the two apart, and the qualified name spells it
  whatever the reader calls the profile.
- An object of a profile class has its class's qualified name as its ``"uri"``.

No prefix enters the JSON model, so a document means the same whatever its reader calls a
profile; prefixes are spellings of the YAML notation (decision 4).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from types import MappingProxyType
from typing import Any

from pydexpi.loaders.source_location import join_json_pointer
from pydexpi.profiles.errors import ProfileError
from pydexpi.profiles.guard import composition_fields, holders, reachable_objects, used_profiles
from pydexpi.profiles.registry import SchemaRegistry
from pydexpi.profiles.value_types import ProfileDatum
from pydexpi.profiles.values import profile_information_created
from pydexpi.pydexpi_classes._base import PyDexpiBaseModel, extension_container

__all__ = [
    "DATUM_KEY",
    "EXTENSIONS_KEY",
    "PROFILES_KEY",
    "holds_profile_spellings",
    "read_extensions",
    "set_extensions",
    "write_profile_information",
]

#: The root key that names a document's profiles, and the block of an object's extension values.
PROFILES_KEY = "profiles"
EXTENSIONS_KEY = "extensions"
#: The tag of a reference to a datum of reference data (X8), keyed to its qualified name.
DATUM_KEY = "__datum__"


def write_reference(item: Any) -> Any:
    """A referred object as the JSON model writes it: its id, or a datum tagged (X8)."""
    return {DATUM_KEY: str(item.identity)} if isinstance(item, ProfileDatum) else item.id


def _objects(node: Any, pointer: str = "") -> Iterator[tuple[dict[str, Any], str]]:
    """Every object of the JSON model *node* composes, itself first, with its JSON Pointer."""
    pending = [(node, pointer)]
    while pending:
        item, where = pending.pop()
        if not isinstance(item, dict) or "id" not in item:
            continue
        yield item, where
        # An extension block holds composed objects too: a JSON object with an id (S1).
        for block in (EXTENSIONS_KEY, "composition"):
            composed = item.get(block)
            if not isinstance(composed, dict):
                continue
            for name, value in reversed(composed.items()):
                if isinstance(value, list):
                    pending += reversed(
                        [(v, join_json_pointer(where, block, name, i)) for i, v in enumerate(value)]
                    )
                else:
                    pending.append((value, join_json_pointer(where, block, name)))


def write_profile_information(
    node: dict[str, Any],
    model: Any,
    encode: Callable[[Any, bool], Any],
    order: Callable[[Any, str, list[Any]], list[Any]],
    write: Callable[[Any], dict[str, Any]],
) -> dict[str, Any]:
    """*node*, the JSON model of *model* as written without profile information, with it.

    Each object's extension values become its ``"extensions"``: a data value written by
    *encode* (value, whether the property takes a text too), a composed object by *write* (its standard fields, as the exporter writes a
    composed object) and then given its own ``"extensions"`` in the same walk, a referred object
    by its id. The root names every profile the model uses or is bound to. Objects are paired
    with their JSON by composition, as the exporter wrote them -- *order* gives a list, standard
    or extension, in the exporter's order -- never by id, which two objects may share. *node*
    itself, unchanged, when there is no profile information, which is every standard model's
    case.
    """
    if not profile_information_created() or not isinstance(model, PyDexpiBaseModel):
        return node
    held = holders(reachable_objects(model))
    if not held:  # a standard model: its JSON is not walked
        return node
    held_ids = {id(obj) for obj in held}
    # Each object with its JSON, and whether it is reached through an extension composition.
    pending: list[tuple[Any, Any, bool]] = [(model, node, False)]
    walked: set[int] = set()
    while pending:
        obj, written, through = pending.pop()
        if not isinstance(obj, PyDexpiBaseModel) or not isinstance(written, dict):
            continue
        if id(obj) in walked and through:
            # Met again through an extension composition, which `refuse_broken_graph` refused
            # beforehand: kept so that the walk ends, whoever calls it. An object two standard
            # fields compose is met twice and written twice, as the exporter writes it.
            raise ProfileError(
                f"{type(obj).__name__} {obj.id} is composed more than once, or composes "
                f"itself, through an extension composition: a document cannot hold it. "
                f"Validate the model with its schema registry."
            )
        walked.add(id(obj))
        container = extension_container(obj) if id(obj) in held_ids else None
        if container is not None and len(container):  # values, not a profile context alone
            block: dict[str, Any] = {}
            for name, value in container.items():
                key, category = str(name), container.kind(name).category
                many = isinstance(value, tuple)
                items = order(obj, key, list(value)) if many else [value]
                if category == "composition":
                    composed_objects = [write(item) for item in items]
                    pending += [(i, w, True) for i, w in zip(items, composed_objects, strict=True)]
                    block[key] = composed_objects if many else composed_objects[0]
                elif category == "reference":
                    block[key] = (
                        [write_reference(item) for item in items]
                        if many
                        else write_reference(value)
                    )
                else:
                    text = container.kind(name).text
                    block[key] = (
                        [encode(item, text) for item in items] if many else encode(value, text)
                    )
            written[EXTENSIONS_KEY] = block
        composed = written.get("composition") or {}
        for name in composition_fields(type(obj)):
            value = obj.__dict__.get(name)
            if isinstance(value, list):
                pending += [
                    (item, written_item, through)
                    for item, written_item in zip(
                        order(obj, name, value), composed.get(name) or [], strict=False
                    )
                ]
            elif value is not None:
                pending.append((value, composed.get(name), through))
    uris = used_profiles(held)
    return {PROFILES_KEY: sorted(uris), **node} if uris else node


def read_extensions(node: Any) -> list[tuple[str, str, Any, dict[str, Any]]]:
    """The ``"extensions"`` blocks of the objects of *node*: object id, pointer, block, and the
    JSON object it is written in."""
    return [
        (
            str(written["id"]),
            join_json_pointer(where, EXTENSIONS_KEY),
            written[EXTENSIONS_KEY],
            written,
        )
        for written, where in _objects(node)
        if EXTENSIONS_KEY in written
    ]


def holds_profile_spellings(node: Any) -> bool:
    """Whether the JSON model *node* writes an ``"extensions"`` block or a profile class."""
    return any(
        EXTENSIONS_KEY in written or "#" in str(written.get("uri", ""))
        for written, _ in _objects(node)
    )


def set_extensions(
    registry: SchemaRegistry,
    objects: dict[str, Any],
    blocks: list[tuple[str, str, Any, dict[str, Any]]],
    decode: Callable[[Any, Any], Any],
    report: Callable[[str, str, str], None],
    composed: Mapping[int, Mapping[str, list[Any]]] = MappingProxyType({}),
    built_from: Mapping[int, Any] | None = None,
) -> int:
    """Set each block's values on the object of its id through *registry*, which checks them.
    A property is named by its qualified name only: a prefix would mean what the reader calls a
    profile. A data value is read by *decode* (value, property); a composition takes the objects
    the loader built from it, *composed* by the id() of the object and the block's key; a
    reference the objects of *objects* its ids name. *report* each value that does not fit,
    with its object id, pointer and a message naming the property as written. Returns how
    many. A block goes to the object built from the JSON object it is written in, *built_from*
    by its id(), where the loader says so; by its id otherwise."""
    failed = 0
    for object_id, pointer, block, written in blocks:
        obj = built_from.get(id(written)) if built_from is not None else objects.get(object_id)
        if not isinstance(obj, PyDexpiBaseModel):
            continue  # not built: the loader said why
        if not isinstance(block, dict):
            report(object_id, pointer, f'its "{EXTENSIONS_KEY}" is no JSON object.')
            failed += 1
            continue
        for name, value in block.items():
            where = join_json_pointer(pointer, name)
            if "#" not in name:  # a prefix would mean what its reader calls a profile
                report(object_id, where, f"{name!r} is no qualified name, <model uri>#<path>.")
                failed += 1
                continue
            try:
                prop = registry.property(name, type(obj))
                if prop.category == "composition":
                    built = composed.get(id(obj), {}).get(name, [])
                    read: Any = built if isinstance(value, list) else (built or [None])[0]
                elif prop.category == "reference":
                    read = _referred(value, objects, prop, registry)
                else:
                    read = decode(value, prop)
                registry._set(obj, prop, registry._checked(obj, prop, read, name))
            except ValueError as error:
                report(object_id, where, str(error))
                failed += 1
    return failed


def _referred(value: Any, objects: dict[str, Any], prop: Any, registry: SchemaRegistry) -> Any:
    """The objects a reference property's ids name, in the document's one id space, and the
    data of reference data its tagged qualified names name (X8)."""
    if isinstance(value, list):
        return [_referred(item, objects, prop, registry) for item in value]
    if value is None:
        return None
    if isinstance(value, dict) and set(value) == {DATUM_KEY}:
        name = value[DATUM_KEY]
        if not isinstance(name, str) or "#" not in name:
            raise ValueError(f"{prop.spelling}: {value!r} is no qualified name of reference data.")
        try:
            return registry.reference_data(name)
        except ProfileError as error:
            raise ValueError(f"{prop.spelling}: {error}") from None
    if not isinstance(value, str):
        # A ValueError, as every value that does not fit: `set_extensions` reports each.
        raise ValueError(f"{prop.spelling}: {value!r} is no id of an object.")  # noqa: TRY004
    found = objects.get(value)
    if not isinstance(found, PyDexpiBaseModel):
        raise ValueError(  # noqa: TRY004
            f"{prop.spelling}: no object of the document has the id {value!r}."
        )
    return found
