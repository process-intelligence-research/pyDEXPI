"""The classes a profile declares, generated at runtime (ADR 0004, decision 3 and R1).

A profile's ``ConcreteClass`` or ``AbstractClass`` becomes a Pydantic subclass of its DEXPI
supertypes -- of the base model alone where it names none (ADR 0004, X6) -- that declares no
field of its own; its properties are extension values. Nothing is
rendered to source and executed, and ``pydexpi_classes`` is not touched.

Having no fields, a generated class is fully determined by its `ProfileClassKey`: qualified name,
supertypes, abstractness and the fingerprint of the profile defining it. It is made once per key in
a process and shared by every registry that loads the profile, so their models are equal and
pickle alike: the class pickles by its key (the metaclass is registered with `copyreg`), and a
process that never loaded the profile rebuilds it. The cache holds classes weakly, so a server that
loads many profiles does not keep them all.

A versioned profile URI names one definition in a process (R1). `claim_definition` records the
fingerprint each URI was first used with and refuses another, whether the definition arrives as a
profile file or as a pickled object.
"""

from __future__ import annotations

import copyreg
import threading
import weakref
from dataclasses import dataclass, field
from typing import Any, ClassVar, cast

from pydexpi.profiles.errors import ProfileDefinitionError
from pydexpi.profiles.identity import QualifiedName
from pydexpi.profiles.values import mark_profile_information_created
from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes._base import PyDexpiBaseModel

__all__ = [
    "ProfileClassKey",
    "claim_definition",
    "is_profile_class",
    "profile_class",
    "profile_class_key",
]

#: The module every generated class names; ``pydexpi/profiles/generated.py`` holds none of them.
GENERATED_MODULE = "pydexpi.profiles.generated"

#: The ``AbstractClass``es of DEXPI 2.0.1, which pyDEXPI's generated classes do not mark. Read
#: from the release's ``Core.xml``, ``Plant.xml`` and ``Process.xml`` (SHA-256 7136f844...,
#: 0a517553..., b4d6a7e3...; vendored in pyDEXPI-builder, ``data/dexpi_xmi_files/2.0.1``) by
#: collecting every ``AbstractClass`` and mapping its path to the pyDEXPI class name;
#: ``tests/test_profiles/test_identity.py`` checks that each is a generated class.
ABSTRACT_DEXPI_CLASSES = frozenset(
    [
        "ActuatingElectricalLocation",
        "CalculatingProcessVariable",
        "ChamberOwner",
        "ColumnInternalsArrangement",
        "ColumnSection",
        "ConceptualModel",
        "ConceptualObject",
        "GraphicalElement",
        "GraphicalPrimitive",
        "GraphicsGroup",
        "IndustrialComplexParentStructure",
        "InstrumentationActivity",
        "MaterialComponent",
        "NodePosition",
        "NozzleOwner",
        "PipeOffPageConnector",
        "PipeOffPageConnectorReference",
        "PipingComponent",
        "PipingConnection",
        "PipingNetworkSegmentItem",
        "PipingNodeOwner",
        "PipingSourceItem",
        "PipingTargetItem",
        "PlantAreaLocatedStructure",
        "PlantSectionParentStructure",
        "PlantStructureItem",
        "PlantSystemLocatedStructure",
        "PlantTrainLocatedStructure",
        "Port",
        "ProcessConnection",
        "ProcessEquipment",
        "ProcessPlantParentStructure",
        "ProcessStep",
        "ProcessStepDetail",
        "RepresentationTypeGroup",
        "SensingLocation",
        "SignalConveyingFunctionSource",
        "SignalConveyingFunctionTarget",
        "SignalOffPageConnector",
        "SignalOffPageConnectorReference",
        "Splitting",
        "SteeringFlow",
        "StoringEnergy",
        "StoringMaterial",
        "TaggedPlantItem",
        "TechnicalItem",
        "TechnicalItemParentStructure",
        "TextTemplateFragment",
        "TransmissionDriver",
        "Vent",
    ]
)


@dataclass(frozen=True)
class ProfileClassKey:
    """What a generated class is made from: its qualified name, its supertypes in order (a DEXPI
    class by its Python name, a profile class by its key), whether it is abstract, and the
    fingerprint of the profile that defines it. It also carries the URIs of the profiles that
    profile imports, directly or not, which a document holding an object of the class names too
    (R8, #86). Keys are compared without them: a versioned URI names one definition in a process,
    which fixes them, and a key pickled before #86 records none (`profile_class` then keeps the
    key of a registry that does)."""

    identity: QualifiedName
    bases: tuple[str | ProfileClassKey, ...]
    abstract: bool
    fingerprint: str
    imports: frozenset[str] = field(default=frozenset(), compare=False)


class _ProfileClassMeta(type(PyDexpiBaseModel)):  # type: ignore[misc]
    """Pydantic's metaclass, so that a generated class can be registered with `copyreg`."""


def _refuse_abstract(self: PyDexpiBaseModel, context: Any) -> None:
    """The ``model_post_init`` of an abstract class, which its concrete subclasses inherit: only
    an object of the abstract class itself is refused."""
    key: ProfileClassKey = type(self).__dexpi_profile_key__  # type: ignore[attr-defined]
    if key.abstract:
        raise TypeError(
            f"{key.identity} is abstract in its profile and has no objects; build one of a "
            f"concrete subclass."
        )


_lock = threading.Lock()
_classes: weakref.WeakValueDictionary[ProfileClassKey, type[PyDexpiBaseModel]] = (
    weakref.WeakValueDictionary()
)
_definitions: dict[str, str] = {}


def claim_definition(uri: str, fingerprint: str) -> bool:
    """Record that *uri* names the profile definition *fingerprint* in this process; True when
    this call made the claim, False when it was made before.

    Raises
    ------
    ProfileDefinitionError
        If another definition of *uri* was claimed before.
    """
    with _lock:
        claimed = uri not in _definitions
        seen = _definitions.setdefault(uri, fingerprint)
    if seen != fingerprint:
        raise ProfileDefinitionError(
            f"another definition of {uri} is loaded in this process (fingerprint {seen[:12]}, "
            f"this one {fingerprint[:12]}). A versioned URI names one definition: give the "
            f"changed profile a new version."
        )
    return claimed


def release_definition(uri: str) -> None:
    """Withdraw a claim of `claim_definition`, for a definition that did not load."""
    with _lock:
        _definitions.pop(uri, None)


def profile_class(key: ProfileClassKey) -> type[PyDexpiBaseModel]:
    """The generated class of *key*: made on first use, the same object while it is in use.

    Raises
    ------
    TypeError
        If a supertype is no DEXPI object class, or the supertypes allow no method resolution
        order.
    ProfileDefinitionError
        If another definition of the profile is in use in this process (`claim_definition`):
        an object pickled with one definition is not read into another.
    """
    claim_definition(key.identity.model_uri, key.fingerprint)
    bases: list[type[PyDexpiBaseModel]] = []
    for base in key.bases:
        found = profile_class(base) if isinstance(base, ProfileClassKey) else None
        found = found or getattr(pydexpi_classes, cast(str, base), None)
        if not (isinstance(found, type) and issubclass(found, PyDexpiBaseModel)):
            raise TypeError(f"{base!r} is no DEXPI object class.")
        bases.append(found)
    with _lock:
        generated = _classes.get(key)
        if generated is not None:
            if key.imports and not generated.__dexpi_profile_key__.imports:  # type: ignore[attr-defined]
                # Made from a key pickled before #86, which records no imports: this one does.
                generated.__dexpi_profile_key__ = key  # type: ignore[attr-defined]
            return generated
        namespace: dict[str, Any] = {
            "__module__": GENERATED_MODULE,
            "__qualname__": key.identity.name,
            "__doc__": f"{key.identity}: a class of a DEXPI profile, generated (ADR 0004).",
            # The JSON model names a profile class's objects by its qualified name.
            "uri": str(key.identity),
            "__dexpi_profile_key__": key,
        }
        if not bases:  # a DEXPI class declares its uri a class variable; the base model does not
            namespace["__annotations__"] = {"uri": ClassVar[str]}
        if key.abstract:
            namespace["model_post_init"] = _refuse_abstract
        # A class without a supertype (the working draft's ``Profile/Constraint``) derives from
        # the base model alone (ADR 0004, X6): it has an id, objects and extension values.
        generated = _ProfileClassMeta(
            key.identity.name, tuple(bases) or (PyDexpiBaseModel,), namespace
        )
        if not generated.__pydantic_complete__:
            # The standard classes annotate fields with names of their own module.
            generated.model_rebuild(_types_namespace=vars(pydexpi_classes))
        mark_profile_information_created()
        _classes[key] = generated
        return generated


def _reduce_class(cls: Any) -> Any:
    return (profile_class, (cls.__dexpi_profile_key__,))


copyreg.pickle(_ProfileClassMeta, _reduce_class)


def profile_class_key(cls: type) -> ProfileClassKey | None:
    """The key of a generated profile class, or None for any other class."""
    key = getattr(cls, "__dexpi_profile_key__", None)
    return key if isinstance(key, ProfileClassKey) else None


def is_profile_class(cls: type) -> bool:
    """Whether *cls* is a generated profile class."""
    return profile_class_key(cls) is not None


def standard_classes(cls: type) -> list[type[PyDexpiBaseModel]]:
    """The standard DEXPI classes *cls* is or derives from, nearest first (its method resolution
    order without profile classes and the base model)."""
    return [
        base
        for base in cls.__mro__
        if isinstance(base, type)
        and issubclass(base, PyDexpiBaseModel)
        and base is not PyDexpiBaseModel
        and not is_profile_class(base)
    ]


def fields_class(cls: type) -> type:
    """A standard class with the fields of *cls*: *cls*, or a profile class's nearest supertype.

    For per-class caches, which would otherwise hold generated classes forever. A profile class
    with several DEXPI supertypes whose fields no one of them has is itself; one without a DEXPI
    supertype (X6) has the fields of the base model.
    """
    if not is_profile_class(cls):
        return cls
    standard = standard_classes(cls)
    nearest = standard[0] if standard else PyDexpiBaseModel
    return nearest if nearest.model_fields.keys() == cls.model_fields.keys() else cls  # type: ignore[attr-defined]
