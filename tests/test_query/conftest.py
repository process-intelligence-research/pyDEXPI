"""Shared fixtures for query API tests."""

import pytest

from pydexpi.loaders import DexpiXmlSerializer
from pydexpi.pydexpi_classes.plant.processEquipment import (
    CentrifugalPump,
    Tank,
)
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Color,
    Diagram,
    EngineeringModel,
    MetaData,
    PlantModel,
    RepresentationGroup,
)
from pydexpi.query.engine import QueryEngine
from tests.fixtures import load_fixture


@pytest.fixture()
def reference_model(data_dir):
    """Load the DEXPI reference P&ID from disk."""
    serializer = DexpiXmlSerializer()
    return serializer.load(str(data_dir), "reference_pid")


@pytest.fixture()
def reference_query(reference_model):
    """A QueryEngine wrapping the reference P&ID model."""
    return QueryEngine(reference_model)


@pytest.fixture()
def simple_tagged_model():
    """A minimal model with tagged equipment and piping for testing.

    Creates:
    - Tank with tagName 'TK-101' and two nozzles
    - CentrifugalPump with tagName 'P-201' and two nozzles
    - A piping segment connecting the tank to the pump (a ball valve between two pipes)

    Read from the saved document ``simple_tagged_model`` (``tests/fixtures/built``):
    the segment runs from the tank's second nozzle's out
    node (index 1) to the pump's first nozzle's in node (index 0).
    """
    return load_fixture("simple_tagged_model")


@pytest.fixture()
def duplicate_tag_model():
    """A model with two items sharing the same tag, for ambiguity tests."""
    pump_a = CentrifugalPump(tagName="P-101")
    pump_b = CentrifugalPump(tagName="P-101")

    plant_model = PlantModel(
        taggedPlantItems=[pump_a, pump_b],
        metaData=MetaData(),
    )
    return EngineeringModel(conceptualModel=plant_model)


@pytest.fixture()
def model_with_diagram():
    """A model with a simple diagram for graphics-mapping tests."""
    pump = CentrifugalPump(tagName="P-301")
    tank = Tank(tagName="TK-301")

    # Create representation groups that reference the pump and tank
    pump_rep = RepresentationGroup(represents=pump)
    tank_rep = RepresentationGroup(represents=tank)

    plant_model = PlantModel(
        taggedPlantItems=[pump, tank],
        metaData=MetaData(),
    )

    diagram = Diagram(
        name="Sheet-1",
        represents=pump,
        backgroundColor=Color(r=255, g=255, b=255),
        minX=0.0,
        minY=0.0,
        maxX=1000.0,
        maxY=1000.0,
        groups=[pump_rep, tank_rep],
    )

    return EngineeringModel(conceptualModel=plant_model, diagram=diagram)
