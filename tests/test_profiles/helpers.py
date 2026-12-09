"""The profiles and the model the tests of `pydexpi.profiles` share.

`Example.xml` and `Other.xml` are our own fixtures, written in the DEXPI 2.0.1 metamodel form.
Both declare a ``FlowMeter``: Example's derives from ``FlowDetector``, Other's from
``FlowMeasuringElement``.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from pydexpi.profiles import SchemaRegistry
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EngineeringModel,
    LengthUnit,
    Nozzle,
    PhysicalQuantity,
    PlantModel,
    ProcessInstrumentationFunction,
    ProcessSignalGeneratingFunction,
    Tank,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
EXAMPLE = FIXTURES / "Example.xml"
OTHER = FIXTURES / "Other.xml"
EXAMPLE_URI = "https://example.org/dexpi/profiles/Example/1.0"
OTHER_URI = "https://example.org/dexpi/profiles/Other/2.0"


def example_registry(prefix: str = "Example", source: Path | bytes = EXAMPLE) -> SchemaRegistry:
    """A registry holding the Example profile, under *prefix*."""
    return SchemaRegistry([(source, prefix)])


def example_model(registry: SchemaRegistry, prefix: str = "Example") -> EngineeringModel:
    """A tank with an extended nozzle, and a flow meter a signal function refers to.

    The same values whatever the registry and the prefix, so that two such models are equal
    when the registries hold the same profile.
    """
    nozzle = Nozzle(id="N1", subTagName="N1")
    registry.set(
        nozzle,
        f"{prefix}/NominalDiameter",
        PhysicalQuantity(value=50.0, unit=LengthUnit.MILLIMETRE),
    )
    tank = Tank(id="T1", tagName="T-101", nozzles=[nozzle])
    registry.set(tank, f"{prefix}/DesignCode", "EN 13445")
    registry.set(tank, f"{prefix}/Remarks", ["first", "second"])
    registry.set(tank, f"{prefix}/Operation", "ContinuousOperation")
    meter = registry.create(
        f"{prefix}/FlowMeter", {f"{prefix}/MeasuringPrinciple": "Coriolis"}, id="FM1"
    )
    signal = ProcessSignalGeneratingFunction(id="PSGF1", systems=meter)
    function = ProcessInstrumentationFunction(id="PIF1", processSignalGeneratingFunctions=[signal])
    return EngineeringModel(
        id="M1",
        conceptualModel=PlantModel(
            id="PM1",
            taggedPlantItems=[tank],
            measuringSystems=[meter],
            processInstrumentationFunctions=[function],
        ),
    )


def standard_model() -> EngineeringModel:
    """The same plant without any profile information."""
    function = ProcessInstrumentationFunction(
        id="PIF1", processSignalGeneratingFunctions=[ProcessSignalGeneratingFunction(id="PSGF1")]
    )
    return EngineeringModel(
        id="M1",
        conceptualModel=PlantModel(
            id="PM1",
            taggedPlantItems=[Tank(id="T1", tagName="T-101", nozzles=[Nozzle(id="N1")])],
            processInstrumentationFunctions=[function],
        ),
    )


def tiny_profile(body: str, name: str = "Tiny") -> bytes:
    """A small profile around *body*, importing Core and Plant.

    Its URI is versioned by a hash of the body: a versioned URI names one definition in a
    process, so two different bodies must not share one.
    """
    version = hashlib.sha256(body.encode()).hexdigest()[:12]
    return (
        f'<Model name="{name}" uri="https://example.org/{name}/{version}">'
        f'<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>'
        f'<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>'
        f"{body}</Model>"
    ).encode()


def data_property(name: str, lower: int = 0, upper: int | None = 1, kind: str = "String") -> str:
    """A ``DataProperty`` of a builtin type."""
    bound = f' upper="{upper}"' if upper is not None else ""
    return (
        f'<DataProperty name="{name}" lower="{lower}"{bound} isOrdered="false" isUnique="false">'
        f'<DataTypeReference type="Builtin/{kind}"/></DataProperty>'
    )
