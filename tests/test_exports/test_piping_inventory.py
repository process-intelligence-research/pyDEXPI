"""Complete piping selection counts semantic objects, including topology-only connectors."""

from pydexpi.exports.dataframe_export import get_piping_component_dataframe, get_valve_dataframe
from pydexpi.pydexpi_classes import (
    BallValve,
    CheckValve,
    EngineeringModel,
    FlowInPipeOffPageConnector,
    FlowOutPipeOffPageConnector,
    PipeTee,
    PipingNetworkSegment,
    PipingNetworkSystem,
    PlantModel,
    SafetyValveOrFitting,
)
from pydexpi.toolkits.model_summary import summarize_model


def inventory_model(items):
    return EngineeringModel(
        conceptualModel=PlantModel(
            pipingNetworkSystems=[PipingNetworkSystem(segments=[PipingNetworkSegment(items=items)])]
        )
    )


def test_complete_inventory_and_matching_summary():
    valves = [BallValve(id=f"valve-{i}") for i in range(9)] + [
        CheckValve(id="check"),
        SafetyValveOrFitting(id="safety"),
    ]
    items = valves + [PipeTee(id=f"tee-{i}") for i in range(10)]
    model = inventory_model(items)
    assert summarize_model(model).piping_component_count == 21
    assert len(get_piping_component_dataframe(model)) == 10
    assert len(get_valve_dataframe(model)) == 11
    df = get_piping_component_dataframe(model, include_valves=True, include_connectors=True)
    assert df["id"].tolist() == [obj.id for obj in items]
    assert df["dexpi_class"].tolist() == [type(obj).__name__ for obj in items]


def test_connector_only_inventory():
    connectors = [FlowInPipeOffPageConnector(id="in"), FlowOutPipeOffPageConnector(id="out")]
    model = inventory_model(connectors)
    assert get_piping_component_dataframe(model).empty
    assert summarize_model(model).piping_component_count == 0
    df = get_piping_component_dataframe(model, include_valves=True, include_connectors=True)
    assert df["id"].tolist() == ["in", "out"]


def test_inline_measuring_subclass_is_included():
    from pydexpi.pydexpi_classes import MassFlowMeasuringElement

    model = inventory_model([MassFlowMeasuringElement(id="inline")])
    df = get_piping_component_dataframe(model, include_valves=True, include_connectors=True)
    assert df["id"].tolist() == ["inline"]
    assert df["dexpi_class"].tolist() == ["MassFlowMeasuringElement"]
    assert len(df) == summarize_model(model).piping_component_count
