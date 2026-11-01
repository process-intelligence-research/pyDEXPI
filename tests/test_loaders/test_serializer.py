from decimal import Decimal

import pytest

from pydexpi.loaders.serializer import PickleSerializer
from pydexpi.pydexpi_classes import (
    EngineeringModel,
    PhysicalQuantity,
    PlantModel,
    PressureGaugeUnit,
)
from pydexpi.pydexpi_classes.plant import processEquipment


@pytest.fixture
def reactor_model():
    """Creates a simple reactor DEXPI model.

    Returns
    -------
    nx.DiGraph
        NetworkX graph of a reactor dexpi model.
    """
    return EngineeringModel(
        conceptualModel=PlantModel(
            taggedPlantItems=[
                processEquipment.PressureVessel(
                    tagName="R-1",
                    chambers=[
                        processEquipment.Chamber(
                            upperLimitDesignPressure=PhysicalQuantity(
                                unit=PressureGaugeUnit.BAR,
                                value=Decimal(1),
                            )
                        )
                    ],
                )
            ]
        )
    )


def test_pickle_serializer(reactor_model, tmp_path):
    """Saves and loads a dummy reactor model and compares it with the original
    object.

    Parameters
    ----------
    reactor_model : DexpiModel
        Dummy reactor model.
    """
    my_serializer = PickleSerializer()
    my_serializer.save(reactor_model, tmp_path, "test_pkl_serializer")
    new_reactor_model = my_serializer.load(tmp_path, "test_pkl_serializer")
    assert reactor_model == new_reactor_model
