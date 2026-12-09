"""What one value of a profile's data property may be, and the check of a value against it.

Built by the registry from the property's type when the profile is loaded, after the rules the
standard classes are generated with (pyDEXPI-builder): DEXPI's builtin types are ``str``, ``bool``,
``int``, ``float`` and ``datetime``; ``Undefined`` is the data type of that name; a
``PhysicalQuantity`` bound to a unit enumeration takes a unit of that enumeration only. The check is
strict; the one conversion is an ``int`` given for a ``Double``, which is the same number.
"""

from __future__ import annotations

import difflib
import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

from pydexpi.profiles.identity import QualifiedName
from pydexpi.pydexpi_classes.pydexpi_classes import Undefined

#: DEXPI's builtin types, by their name in the ``Builtin`` model, and how messages name them.
BUILTIN_TYPES = {
    "AnyURI": "a URI string",
    "Boolean": "a bool",
    "DateTime": "a datetime",
    "Double": "a finite float",
    "Integer": "an int",
    "String": "a str",
    "UnsignedByte": "an int from 0 to 255",
}


def suggestion(name: str, candidates: Iterable[str]) -> str:
    """`` Did you mean 'A' or 'B'?`` for the candidates close to *name*, else an empty string."""
    close = difflib.get_close_matches(name, list(candidates), n=3, cutoff=0.6)
    return f" Did you mean {' or '.join(repr(c) for c in close)}?" if close else ""


@dataclass(frozen=True, order=True, slots=True)
class ProfileLiteral:
    """A literal of a profile's enumeration (stage 4, S3): an immutable value identified, compared
    and ordered by its qualified name, ``<model uri>#<Package.Enumeration.Literal>`` (R1).

    The registry hands one out by spelling (`SchemaRegistry.literal`) and takes the literal's
    name where a property's type admits one literal of that name.
    """

    identity: QualifiedName

    @property
    def name(self) -> str:
        """The literal's name, the last segment of its path."""
        return self.identity.name

    @property
    def enumeration(self) -> QualifiedName:
        """The qualified name of the enumeration it is a literal of."""
        return QualifiedName(self.identity.model_uri, self.identity.path.rpartition(".")[0])

    def __str__(self) -> str:
        return str(self.identity)


@dataclass(frozen=True, order=True, slots=True)
class ProfileDatum:
    """A named object of a profile model, its *reference data* (ADR 0004, X8, option R-b): an
    immutable value that names the datum, identified, compared, hashed, ordered and pickled by its
    qualified name ``<model uri>#<path>`` (R1), like a `ProfileLiteral`.

    A reference property holds it where an instance refers to reference data, as it holds an
    object of the model where an instance refers to one. The model holds no object it does not
    compose, and needs no registry to be compared, copied, pickled, digested or written. The
    datum's object is read-only and belongs to the registry, which builds it on request
    (`SchemaRegistry.resolve`).

    ``type_key`` is what `ObjectValue` needs to check the class without a registry: the key of
    the datum's profile class, or the name of its DEXPI class. ``imports`` are the URIs of the
    profiles the datum's profile imports, directly or not, which a document holding a reference
    to it names too (R8, #86). Both are carried, never compared: a versioned profile URI names one
    definition in a process, so the name fixes them.
    """

    identity: QualifiedName
    type_key: Any = field(default=None, compare=False, hash=False, repr=False)
    imports: frozenset[str] = field(default=frozenset(), compare=False, hash=False, repr=False)

    @property
    def name(self) -> str:
        """The datum's name, the last segment of its path."""
        return self.identity.name

    @property
    def datum_class(self) -> type | None:
        """The class of the datum's object, as its profile declares it; None when unknown."""
        # Imported here: the classes module imports the container, which imports this module's
        # package.
        from pydexpi.profiles.classes import ProfileClassKey, profile_class
        from pydexpi.pydexpi_classes import pydexpi_classes

        key = self.type_key
        if isinstance(key, ProfileClassKey):
            return profile_class(key)
        found = getattr(pydexpi_classes, key, None) if isinstance(key, str) else None
        return found if isinstance(found, type) else None

    def __str__(self) -> str:
        return str(self.identity)

    def __copy__(self) -> ProfileDatum:
        return self

    def __deepcopy__(self, memo: dict[int, Any]) -> ProfileDatum:
        return self

    def __reduce__(self) -> tuple[Any, ...]:
        if not self.imports:  # as before #86, so such a pickle stays byte-identical
            return (ProfileDatum, (self.identity, self.type_key))
        # The imports go in the state, a list of the fields in order, which an earlier pyDEXPI's
        # ProfileDatum sets as far as it has fields: such a pickle reads there too.
        return (
            ProfileDatum,
            (self.identity, self.type_key),
            [self.identity, self.type_key, self.imports],
        )


class ValueMismatch(Exception):
    """A value does not fit; ``near`` when it is of the right kind and wrong in a detail (a unit, a
    literal), so that a union reports that member's message alone."""

    def __init__(self, message: str, near: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.near = near


def _given(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 60 else text[:57] + "..."


class ValueType:
    """What one value of a property may be."""

    def describe(self) -> str:
        raise NotImplementedError

    def accept(self, value: Any) -> Any:
        """*value* as stored, or `ValueMismatch`."""
        raise NotImplementedError

    def mismatch(self, value: Any) -> ValueMismatch:
        return ValueMismatch(f"{self.describe()} is expected, not {_given(value)}")


@dataclass(frozen=True)
class BuiltinType(ValueType):
    """One of DEXPI's builtin types (`BUILTIN_TYPES`)."""

    name: str

    def describe(self) -> str:
        return BUILTIN_TYPES[self.name]

    def accept(self, value: Any) -> Any:
        # A str subclass (a StrEnum member) is refused: it would be stored, compared and
        # digested as something other than the text it stands for.
        is_int = isinstance(value, int) and not isinstance(value, bool)
        fits = {
            "AnyURI": type(value) is str,
            "String": type(value) is str,
            "Boolean": isinstance(value, bool),
            "DateTime": isinstance(value, datetime),
            "Integer": is_int,
            "UnsignedByte": is_int and 0 <= value <= 255,
            "Double": is_int or (isinstance(value, float) and math.isfinite(value)),
        }[self.name]
        if not fits:
            raise self.mismatch(value)
        return float(value) if self.name == "Double" else value


@dataclass(frozen=True)
class UndefinedValue(ValueType):
    """DEXPI's ``Undefined``: a value stated to be unknown."""

    def describe(self) -> str:
        return "Undefined()"

    def accept(self, value: Any) -> Any:
        if not isinstance(value, Undefined):
            raise self.mismatch(value)
        return value


@dataclass(frozen=True)
class DataTypeValue(ValueType):
    """A standard DEXPI data type, a ``PhysicalQuantity`` with its unit bound or not."""

    data_type: type
    unit: type[Enum] | None = None

    def describe(self) -> str:
        unit = f" in {self.unit.__name__}" if self.unit else ""
        return f"a {self.data_type.__name__}{unit}"

    def accept(self, value: Any) -> Any:
        if not isinstance(value, self.data_type):
            raise self.mismatch(value)
        unit = getattr(value, "unit", None)
        if self.unit is not None and not isinstance(unit, self.unit):
            spelled = f"{type(unit).__name__}.{unit.name}" if isinstance(unit, Enum) else unit
            raise ValueMismatch(
                f"{self.describe()} is expected, and its unit {spelled} is no {self.unit.__name__}",
                near=True,
            )
        return value


@dataclass(frozen=True)
class EnumerationValue(ValueType):
    """A member of a standard DEXPI enumeration, or its literal as DEXPI spells it (its value)."""

    enumeration: type[Enum]

    def describe(self) -> str:
        return f"a {self.enumeration.__name__} member"

    def accept(self, value: Any) -> Any:
        if isinstance(value, self.enumeration):
            return value
        if not isinstance(value, str) or isinstance(value, Enum):
            raise self.mismatch(value)
        literals = {member.value: member for member in self.enumeration}
        if value not in literals:
            raise ValueMismatch(
                f"{value!r} is no literal of {self.enumeration.__name__}."
                f"{suggestion(value, literals)}",
                near=True,
            )
        return literals[value]


@dataclass(frozen=True)
class ProfileEnumerationValue(ValueType):
    """A literal of an enumeration a profile declares: a `ProfileLiteral` of it, its qualified
    name in text form, or the literal's name."""

    enumeration: QualifiedName
    literals: tuple[str, ...]

    def describe(self) -> str:
        return f"a literal of {self.enumeration.path}"

    def accept(self, value: Any) -> Any:
        if isinstance(value, ProfileLiteral):
            if value.enumeration == self.enumeration and value.name in self.literals:
                return value
            raise ValueMismatch(f"{self.describe()} is expected, not {value}", near=True)
        if type(value) is not str:
            raise self.mismatch(value)
        name = value
        if "#" in value:
            try:
                identity = QualifiedName.parse(value)
            except ValueError:
                raise self.mismatch(value) from None
            if QualifiedName(identity.model_uri, identity.path.rpartition(".")[0]) != (
                self.enumeration
            ):
                raise self.mismatch(value)
            name = identity.name
        if name not in self.literals:
            raise ValueMismatch(
                f"{value!r} is no literal of {self.enumeration.path}."
                f"{suggestion(name, self.literals)}",
                near=True,
            )
        return ProfileLiteral(self.enumeration.child(name))


@dataclass(frozen=True)
class ObjectValue(ValueType):
    """An object of a DEXPI class or a profile class, for a composition or reference property:
    an instance of one of *classes* or of a subclass, held as the object itself (stage 4, S1).
    A reference property (*references*) also takes a `ProfileDatum` whose class is one of
    *classes* or a subclass: reference data of a profile model (X8, R-b). A composition never
    does, since it holds what the model composes."""

    classes: tuple[type, ...]
    references: bool = False

    def describe(self) -> str:
        names = [getattr(cls, "__dexpi_profile_key__", None) for cls in self.classes]
        spelled = [
            str(key.identity) if key else cls.__name__
            for key, cls in zip(names, self.classes, strict=True)
        ]
        return f"an object of {' or '.join(spelled)}"

    def accept(self, value: Any) -> Any:
        if isinstance(value, ProfileDatum) and self.references:
            datum_class = value.datum_class
            if datum_class is None or not issubclass(datum_class, self.classes):
                raise ValueMismatch(
                    f"{self.describe()} is expected, and the reference data {value} is of "
                    f"{_class_spelled(datum_class)}",
                    near=True,
                )
            return value
        if not isinstance(value, self.classes):
            raise self.mismatch(value)
        return value


def _class_spelled(cls: type | None) -> str:
    key = getattr(cls, "__dexpi_profile_key__", None)
    return str(key.identity) if key else cls.__name__ if cls else "an unknown class"


@dataclass(frozen=True)
class UnionValue(ValueType):
    """Any one of several types, tried in the order declared."""

    members: tuple[ValueType, ...]

    def describe(self) -> str:
        return " or ".join(member.describe() for member in self.members)

    def accept(self, value: Any) -> Any:
        if type(value) is str:  # a literal's name: refused where two enumerations admit it
            literals = [
                m
                for m in self.members
                if isinstance(m, (EnumerationValue, ProfileEnumerationValue)) and _admits(m, value)
            ]
            if len(literals) > 1:
                raise ValueMismatch(
                    f"{value!r} names a literal of more than one enumeration the property admits "
                    f"({'; '.join(m.describe() for m in literals)}); give the literal itself.",
                    near=True,
                )
        near = []
        for member in self.members:
            try:
                return member.accept(value)
            except ValueMismatch as mismatch:
                near += [mismatch] if mismatch.near else []
        raise near[0] if len(near) == 1 else self.mismatch(value)


def _admits(member: ValueType, value: str) -> bool:
    """Whether the enumeration *member* takes *value* as one of its literals."""
    try:
        member.accept(value)
    except ValueMismatch:
        return False
    return True
