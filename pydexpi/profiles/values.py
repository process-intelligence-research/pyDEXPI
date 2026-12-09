"""The container an object's extension values live in (ADR 0004, decision 3 and R3).

An object keeps its class whatever profiles are loaded. The values of the extension properties set
on it sit in one immutable `ExtensionValues` in its private slot
(`pydexpi.pydexpi_classes._base.extension_container`), keyed by each property's `QualifiedName`.
Only the registry puts one there, after validating every value; a change replaces it. What it
hands out is immutable, or a copy of a data type value.

A document that names profiles, read with a registry holding them, also records their URIs, its
*profile context* (R8), on its root and on every object a profile constrains: such an object is
bound to them even where it holds no extension value, which is what a required extension left out
looks like, and stays bound when it is taken into another model.
"""

from __future__ import annotations

import copy
import threading
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from pydexpi.profiles.identity import QualifiedName
from pydexpi.pydexpi_classes._base import (
    PyDexpiBaseModel,
    PyDexpiDataTypeBaseModel,
    extension_container,
)

__all__ = ["ExtensionValues", "PropertyKind", "extension_values"]

# Whether this process ever made a container or a profile class. Until it has, no object can
# hold profile information, and the guards skip their walk. It only ever turns on, so it is an
# optimisation that changes no result (R5): every container and class is made through the two
# constructors that set it, whether built, copied, unpickled or loaded.
_created = threading.Event()


def profile_information_created() -> bool:
    """Whether this process ever made a container of extension values or a profile class."""
    return _created.is_set()


def mark_profile_information_created() -> None:
    """Record that profile information exists in this process."""
    _created.set()


def frozen_copy(value: Any) -> Any:
    """*value* as it may be stored or handed out: a tuple stays one, a data type is copied."""
    if isinstance(value, tuple):
        return tuple(frozen_copy(item) for item in value)
    if isinstance(value, PyDexpiDataTypeBaseModel):
        return copy.deepcopy(value)
    return value


@dataclass(frozen=True, slots=True)
class PropertyKind:
    """What the generic operations need to know of an extension property besides its value:
    its category (``"data"``, ``"composition"`` or ``"reference"``), whether the profile
    declares it ``isOrdered``, whether it takes a text, so that the JSON model tags a date and
    time only where a text could be mistaken for one (S4), and the URIs of the profiles the
    property's profile imports, directly or not, which a document holding the value names too
    (R8, #86). Fixed by the property's qualified
    name, since a versioned profile URI names one definition in a process (R1), so it is carried
    with the value, never compared: an object needs no registry to be diffed, hashed, walked or
    written (stage 4, S6 option P2)."""

    category: str
    ordered: bool
    text: bool = False
    imports: frozenset[str] = frozenset()

    def __setstate__(self, state: list[Any]) -> None:
        # A kind pickled before #86 records no imports: it reads back as importing none.
        for name, value in zip(("category", "ordered", "text", "imports"), state, strict=False):
            object.__setattr__(self, name, value)
        if len(state) < 4:
            object.__setattr__(self, "imports", frozenset())


#: The kind of a value whose container was pickled before stage 4, which recorded none. Only
#: data properties could be set then; their order is kept, which hides no reordering.
_DATA_BEFORE_STAGE_4 = PropertyKind("data", True)


class ExtensionValues(Mapping[QualifiedName, Any]):
    """The extension values of one object by qualified name, and its profile context. Immutable.

    Iterates in the order of the names, so equal containers compare, print and digest alike.
    Each value carries the `PropertyKind` of its property.
    """

    __slots__ = ("_kinds", "_profiles", "_values")

    def __init__(
        self,
        values: Mapping[QualifiedName, Any] = MappingProxyType({}),
        profiles: frozenset[str] = frozenset(),
        kinds: Mapping[QualifiedName, PropertyKind] = MappingProxyType({}),
    ) -> None:
        mark_profile_information_created()
        if not all(isinstance(key, QualifiedName) for key in values):
            raise TypeError("Extension values are keyed by QualifiedName.")
        self._values = {key: frozen_copy(values[key]) for key in sorted(values)}
        self._profiles = frozenset(profiles)
        self._kinds = {key: kinds[key] for key in self._values if key in kinds}

    def kind(self, key: QualifiedName) -> PropertyKind:
        """The kind of the property *key* names, as recorded when its value was set.

        Raises
        ------
        TypeError
            For a value of objects without a recorded kind, which cannot be told a composition
            from a reference; only a container made outside the registry has one.
        """
        found = self._kinds.get(key)
        if found is not None:
            return found
        value = self._values[key]
        if any(isinstance(item, PyDexpiBaseModel) for item in _items(value)):
            raise TypeError(
                f"{key} holds objects, and whether it composes or refers to them is not recorded."
            )
        return _DATA_BEFORE_STAGE_4

    @property
    def profiles(self) -> frozenset[str]:
        """The URIs of the profiles the object's document was read with, its profile context."""
        return self._profiles

    def __getitem__(self, key: QualifiedName) -> Any:
        return frozen_copy(self._values[key])

    def __iter__(self) -> Iterator[QualifiedName]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __bool__(self) -> bool:
        return bool(self._values or self.profiles)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ExtensionValues):
            return NotImplemented
        return self._values == other._values and self.profiles == other.profiles

    __hash__ = None  # type: ignore[assignment]

    def with_profiles(self, profiles: frozenset[str]) -> ExtensionValues:
        """A container with these values and the profile context *profiles*."""
        return ExtensionValues(self._values, profiles, self._kinds)

    def replaced(
        self, key: QualifiedName, value: Any, kind: PropertyKind | None = None
    ) -> ExtensionValues:
        """A container with *key* holding *value*, of the property kind *kind*, or without *key*
        when *value* is None."""
        values = {k: v for k, v in self._values.items() if k != key}
        kinds = {k: v for k, v in self._kinds.items() if k != key}
        if value is not None:
            values[key] = value
            if kind is not None:
                kinds[key] = kind
        return ExtensionValues(values, self.profiles, kinds)

    def __copy__(self) -> ExtensionValues:
        return self

    def __deepcopy__(self, memo: dict[int, Any]) -> ExtensionValues:
        return ExtensionValues(copy.deepcopy(self._values, memo), self.profiles, self._kinds)

    def __reduce__(self) -> tuple[Any, ...]:
        if not self._kinds:  # as stage 3 pickled it, so its pickles stay byte-identical
            return (ExtensionValues, (self._values, self.profiles))
        return (ExtensionValues, (self._values, self.profiles, self._kinds))

    def __repr__(self) -> str:
        shown = ", ".join(f"{str(key)!r}: {value!r}" for key, value in self._values.items())
        context = f", profiles={sorted(self.profiles)}" if self.profiles else ""
        return f"ExtensionValues({{{shown}}}{context})"


def _items(value: Any) -> tuple[Any, ...]:
    return value if isinstance(value, tuple) else (value,)


def extension_values(obj: object) -> Mapping[QualifiedName, Any]:
    """The extension values set on *obj*, by qualified name; read-only, and empty when it has none.

    Needs no registry: the names mean the same in every registry.
    """
    container = extension_container(obj)
    return container if container is not None else MappingProxyType({})
