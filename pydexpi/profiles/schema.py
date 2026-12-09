"""What one profile adds to a registry: its classes and its properties, built and checked.

Names resolve against the profile itself, the profiles loaded before it into the same registry, and
the DEXPI 2.0.1 models; anything else is an error naming the line. A versioned profile URI names
one definition in a process (R1): a second, different definition under it is refused.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any

from pydexpi.profiles.classes import (
    ProfileClassKey,
    claim_definition,
    fields_class,
    profile_class,
    profile_class_key,
    release_definition,
)
from pydexpi.profiles.errors import ProfileDefinitionError
from pydexpi.profiles.identity import QualifiedName
from pydexpi.profiles.metamodel import (
    BUILTIN_URI,
    BoundType,
    ClassDefinition,
    ProfileModel,
    PropertyCategory,
    PropertyDefinition,
    TypeExpression,
    TypeReference,
    TypeUnion,
)
from pydexpi.profiles.value_types import (
    BUILTIN_TYPES,
    BuiltinType,
    DataTypeValue,
    EnumerationValue,
    ObjectValue,
    ProfileEnumerationValue,
    UndefinedValue,
    UnionValue,
    ValueType,
)
from pydexpi.profiles.values import PropertyKind
from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes._base import PyDexpiBaseModel, PyDexpiDataTypeBaseModel
from pydexpi.pydexpi_classes._spec_info import MODEL_URIS
from pydexpi.toolkits.base_model_utils import dexpi_attribute_name, get_dexpi_package_mapping

__all__ = ["ExtensionProperty", "build_profile"]


@dataclass(frozen=True)
class ExtensionProperty:
    """A property of a profile loaded into a registry, as that registry reads it.

    It applies to `applies_to` -- the class a class extension extends, or the profile class that
    declares it -- and its subclasses. ``spelling`` and ``short_spelling`` are this registry's,
    ``prefix/Package.Owner.Property`` and ``prefix/Property``; the value is keyed by ``identity``.
    ``is_ordered`` is the profile's ``isOrdered``: whether the order of its values carries
    meaning, for the diff and the canonical hash. A reference property says how many objects may
    refer to one target, ``opposite_lower`` to ``opposite_upper`` (None: any number).
    """

    identity: QualifiedName
    category: PropertyCategory
    lower: int
    upper: int | None
    is_unique: bool
    is_ordered: bool
    applies_to: type[PyDexpiBaseModel]
    value_type: ValueType
    spelling: str
    short_spelling: str
    opposite_lower: int | None = None
    opposite_upper: int | None = None
    imports: frozenset[str] = frozenset()

    @property
    def name(self) -> str:
        return self.identity.name

    @property
    def many(self) -> bool:
        """Whether it holds a list of values, read and stored as a tuple."""
        return self.upper is None or self.upper > 1

    @property
    def kind(self) -> PropertyKind:
        """Its category and order, as the container records them with a value."""
        members = (
            self.value_type.members
            if isinstance(self.value_type, UnionValue)
            else (self.value_type,)
        )
        text = any(isinstance(m, BuiltinType) and m.name in ("String", "AnyURI") for m in members)
        return PropertyKind(self.category, self.is_ordered, text, self.imports)

    def accept(self, value: Any) -> Any:
        """*value* as stored, or `ValueMismatch`."""
        return self.value_type.accept(value)


@dataclass(frozen=True)
class BuiltProfile:
    """What `build_profile` made: the profile's classes and properties, by qualified name."""

    classes: Mapping[QualifiedName, type[PyDexpiBaseModel]]
    properties: Mapping[QualifiedName, ExtensionProperty]


class _Builder:
    def __init__(
        self,
        model: ProfileModel,
        prefix: str,
        classes: Mapping[QualifiedName, type[PyDexpiBaseModel]],
        enumerations: Mapping[QualifiedName, tuple[str, ...]],
        imports: frozenset[str],
    ) -> None:
        self.model, self.prefix, self.imports = model, prefix, imports
        self.known_classes, self.classes = classes, dict[QualifiedName, type[PyDexpiBaseModel]]()
        self.enumerations = {
            **enumerations,
            **{e.identity: e.literals for e in model.enumerations},
        }
        self.properties: dict[QualifiedName, ExtensionProperty] = {}
        self.standard_paths = {path: name for name, path in get_dexpi_package_mapping().items()}

    @staticmethod
    def fail(line: int | None, message: str) -> ProfileDefinitionError:
        return ProfileDefinitionError(f"line {line}: {message}" if line else message)

    def spell(self, name: QualifiedName) -> str:
        standard = {uri: model for model, uri in MODEL_URIS.items()}.get(name.model_uri)
        return f"{standard}/{name.path}" if standard else str(name)

    def standard(self, name: QualifiedName) -> Any:
        """The DEXPI class, data type or enumeration *name* names, or None."""
        model = next((m for m, uri in MODEL_URIS.items() if uri == name.model_uri), None)
        python_name = self.standard_paths.get(f"{model}.{name.path}") if model else None
        return getattr(pydexpi_classes, python_name, None) if python_name else None

    def object_class(self, name: QualifiedName) -> type[PyDexpiBaseModel] | None:
        found = self.classes.get(name) or self.known_classes.get(name)
        standard = self.standard(name)
        if found is None and isinstance(standard, type) and issubclass(standard, PyDexpiBaseModel):
            found = standard
        return found

    def build(self) -> BuiltProfile:
        pending = {definition.identity: definition for definition in self.model.classes}
        while pending:  # each class after its supertypes in this profile
            ready = [d for d in pending.values() if not any(b in pending for b in d.super_types)]
            if not ready:
                raise self.fail(
                    None, f"the supertypes of {sorted(n.path for n in pending)} form a cycle."
                )
            for definition in ready:
                self.build_class(definition)
                del pending[definition.identity]
        for definition in self.model.classes:
            for prop in definition.properties:
                self.add_property(prop, self.classes[definition.identity])
        for extension in self.model.extensions:
            base = self.object_class(extension.base_type)
            if base is None:
                raise self.fail(
                    extension.line,
                    f"the class extension {extension.identity.path} extends "
                    f"{self.spell(extension.base_type)}, which is no DEXPI class and no class "
                    f"of a loaded profile.",
                )
            for prop in extension.properties:
                self.add_property(prop, base)
        return BuiltProfile(self.classes, self.properties)

    def build_class(self, definition: ClassDefinition) -> None:
        bases: list[str | ProfileClassKey] = []
        for name in definition.super_types:
            base = self.object_class(name)
            if base is None:
                raise self.fail(
                    definition.line,
                    f"the supertype {self.spell(name)} of {definition.identity.path} is no DEXPI "
                    f"class and no class of a loaded profile.",
                )
            bases.append(profile_class_key(base) or base.__name__)
        key = ProfileClassKey(
            definition.identity,
            tuple(bases),
            definition.abstract,
            self.model.fingerprint,
            self.imports,
        )
        try:
            self.classes[definition.identity] = profile_class(key)
        except TypeError as error:
            raise self.fail(definition.line, f"{definition.identity.path}: {error}") from None

    def add_property(
        self, definition: PropertyDefinition, applies_to: type[PyDexpiBaseModel]
    ) -> None:
        owner: Any = fields_class(applies_to)
        if definition.name in {dexpi_attribute_name(owner, f) for f in owner.model_fields}:
            raise self.fail(
                definition.line,
                f"{definition.identity.path}: {applies_to.__name__} has a property "
                f"{definition.name} already.",
            )
        bounds = [(definition.lower, definition.upper, "lower", "upper")]
        if definition.opposite_lower is not None:
            bounds.append(
                (
                    definition.opposite_lower,
                    definition.opposite_upper,
                    "oppositeLower",
                    "oppositeUpper",
                )
            )
        for low, high, low_name, high_name in bounds:
            if high is not None and high < low:
                raise self.fail(
                    definition.line,
                    f"{definition.identity.path}: {low_name} {low} is above {high_name} {high}.",
                )
        value_type = (
            self.data_type(definition.type, definition)
            if definition.category == "data"
            else ObjectValue(
                self.object_types(definition.type, definition),
                references=definition.category == "reference",
            )
        )
        self.properties[definition.identity] = ExtensionProperty(
            definition.identity,
            definition.category,
            definition.lower,
            definition.upper,
            definition.is_unique,
            definition.is_ordered,
            applies_to,
            value_type,
            f"{self.prefix}/{definition.identity.path}",
            f"{self.prefix}/{definition.name}",
            definition.opposite_lower,
            definition.opposite_upper,
            self.imports,
        )

    def data_type(self, expression: TypeExpression, definition: PropertyDefinition) -> ValueType:
        """The type of a data property."""
        if isinstance(expression, TypeUnion):
            members = [self.data_type(member, definition) for member in expression.members]
            flat: list[ValueType] = [
                m
                for member in members
                for m in (member.members if isinstance(member, UnionValue) else (member,))
            ]
            return UnionValue(tuple(flat))
        if isinstance(expression, BoundType):
            return self.bound_type(expression, definition)
        target = expression.target
        if target.model_uri == BUILTIN_URI and target.path == "Undefined":
            return UndefinedValue()
        if target.model_uri == BUILTIN_URI and target.path in BUILTIN_TYPES:
            return BuiltinType(target.path)
        if target in self.enumerations:
            return ProfileEnumerationValue(target, self.enumerations[target])
        standard = self.standard(target)
        if isinstance(standard, type) and issubclass(standard, Enum):
            return EnumerationValue(standard)
        if isinstance(standard, type) and issubclass(standard, PyDexpiDataTypeBaseModel):
            return DataTypeValue(standard)
        raise self.fail(
            definition.line,
            f"the data property {definition.identity.path} has the type {self.spell(target)}, "
            f"which is no DEXPI data type, builtin type or enumeration of a loaded profile.",
        )

    def bound_type(self, expression: BoundType, definition: PropertyDefinition) -> DataTypeValue:
        base = self.standard(expression.base)
        bindings = expression.bindings
        unit = None
        if (
            isinstance(base, type)
            and issubclass(base, PyDexpiDataTypeBaseModel)
            and "unit" in base.model_fields
            and len(bindings) == 1
            and bindings[0][0].path == f"{expression.base.path}.UnitType"
            and isinstance(bindings[0][1], TypeReference)
        ):
            unit = self.standard(bindings[0][1].target)
        if not (isinstance(unit, type) and issubclass(unit, Enum) and unit.__members__):
            raise self.fail(
                definition.line,
                f"the data property {definition.identity.path} binds a type this pyDEXPI does "
                f"not read: only a physical quantity's UnitType bound to a DEXPI unit "
                f"enumeration is.",
            )
        return DataTypeValue(base, unit)

    def object_types(
        self, expression: TypeExpression, definition: PropertyDefinition
    ) -> tuple[type[PyDexpiBaseModel], ...]:
        """The classes a composition or reference property holds objects of."""
        if isinstance(expression, TypeUnion):
            return tuple(
                cls
                for member in expression.members
                for cls in self.object_types(member, definition)
            )
        found = None if isinstance(expression, BoundType) else self.object_class(expression.target)
        if found is None:
            raise self.fail(
                definition.line,
                f"the {definition.category} property {definition.identity.path} holds a type "
                f"that is no DEXPI class and no class of a loaded profile, or a bound class, "
                f"which this pyDEXPI does not read yet.",
            )
        return (found,)


def standard_object_class(name: QualifiedName) -> type[PyDexpiBaseModel] | None:
    """The DEXPI object class *name* names, ``Plant/ProcessEquipment.Tank`` by its qualified
    name; None for anything else."""
    model = next((m for m, uri in MODEL_URIS.items() if uri == name.model_uri), None)
    if model is None:
        return None
    python_name = {path: n for n, path in get_dexpi_package_mapping().items()}.get(
        f"{model}.{name.path}"
    )
    found = getattr(pydexpi_classes, python_name, None) if python_name else None
    return found if isinstance(found, type) and issubclass(found, PyDexpiBaseModel) else None


def build_profile(
    model: ProfileModel,
    prefix: str,
    classes: Mapping[QualifiedName, type[PyDexpiBaseModel]],
    enumerations: Mapping[QualifiedName, tuple[str, ...]],
    imports: frozenset[str] = frozenset(),
) -> BuiltProfile:
    """Build *model*'s classes and properties, spelled with *prefix*, against the classes and
    enumerations of the profiles loaded before it. *imports* are the URIs of the profiles
    *model* imports, directly or not, which its classes and properties record (#86).

    Raises
    ------
    ProfileDefinitionError
        If anything in it does not resolve or fit, or another definition of its URI is in use.
    """
    claimed = claim_definition(model.uri, model.fingerprint)  # before building: one wins
    try:
        return _Builder(model, prefix, classes, enumerations, imports).build()
    except (
        BaseException
    ):  # an interrupted build too: a definition that does not load claims nothing
        if claimed:
            release_definition(model.uri)
        raise
