"""Instrument relations use model IDs even when visible valve numbers collide."""

import json

from pydexpi.exports.dataframe_export import get_instrument_relationship_dataframe
from pydexpi.pydexpi_classes import (
    ActuatingFunction,
    ActuatingSystem,
    BallValve,
    EngineeringModel,
    MeasuringLineFunction,
    MeasuringSystem,
    Nozzle,
    OperatedValveReference,
    PipingNetworkSegment,
    PipingNetworkSystem,
    PlantModel,
    ProcessInstrumentationFunction,
    ProcessSignalGeneratingFunction,
    Pump,
    SignalLineFunction,
)


def relationship_model():
    valves = [BallValve(id=f"valve-{i}", pipingComponentNumber="same") for i in range(3)]
    systems = [
        ActuatingSystem(
            id=f"system-{i}",
            operatedValveReference=OperatedValveReference(id=f"reference-{i}", valve=valve),
        )
        for i, valve in enumerate(valves)
    ]
    instruments = [
        ProcessInstrumentationFunction(
            id=f"instrument-{i}",
            actuatingFunctions=[ActuatingFunction(id=f"actuation-{i}", systems=system)],
        )
        for i, system in enumerate(systems)
    ]
    nozzle = Nozzle(id="nozzle")
    measuring = MeasuringSystem(id="measuring-system")
    generating = ProcessSignalGeneratingFunction(
        id="generator", sensingLocation=nozzle, systems=measuring
    )
    instruments[0].processSignalGeneratingFunctions = [generating]
    instruments[0].signalConveyingFunctions = [
        SignalLineFunction(id="signal-a", source=instruments[0], target=instruments[1]),
        SignalLineFunction(id="signal-b", source=instruments[0], target=instruments[1]),
        MeasuringLineFunction(id="measurement", source=generating, target=instruments[0]),
        SignalLineFunction(id="open-signal", source=instruments[0]),
    ]
    return EngineeringModel(
        conceptualModel=PlantModel(
            processInstrumentationFunctions=instruments,
            actuatingSystems=systems,
            measuringSystems=[measuring],
            taggedPlantItems=[Pump(id="pump", nozzles=[nozzle])],
            pipingNetworkSystems=[
                PipingNetworkSystem(segments=[PipingNetworkSegment(items=valves)])
            ],
        )
    )


def test_three_duplicate_valve_numbers_preserve_distinct_targets_and_hops():
    rows = json.loads(
        get_instrument_relationship_dataframe(relationship_model()).to_json(orient="records")
    )
    links = {
        (r["source_id"], r["role"]): r["target_id"]
        for r in rows
        if r["target_status"] == "resolved"
    }
    for i in range(3):
        assert links[(f"instrument-{i}", "actuatingFunctions")] == f"actuation-{i}"
        assert links[(f"actuation-{i}", "systems")] == f"system-{i}"
        assert links[(f"system-{i}", "operatedValveReference")] == f"reference-{i}"
        assert links[(f"reference-{i}", "valve")] == f"valve-{i}"
    assert links[("generator", "sensingLocation")] == "nozzle"
    assert links[("generator", "systems")] == "measuring-system"
    flow = [r for r in rows if r["category"] == "flow"]
    assert [r["relationship_id"] for r in flow] == [
        "signal-a",
        "signal-b",
        "measurement",
        "open-signal",
    ]
    assert [(r["source_id"], r["target_id"]) for r in flow[:2]] == [
        ("instrument-0", "instrument-1")
    ] * 2
    assert flow[2]["source_id"] == "generator"
    assert flow[3]["target_id"] is None
    assert flow[3]["target_status"] == "missing"


def test_detached_target_is_diagnosed():
    model = relationship_model()
    line = model.conceptualModel.processInstrumentationFunctions[0].signalConveyingFunctions[0]
    line.target = ProcessInstrumentationFunction(id="detached")
    rows = get_instrument_relationship_dataframe(model)
    row = rows[(rows["relationship_id"] == line.id) & (rows["category"] == "flow")].iloc[0]
    assert row["target_id"] == "detached"
    assert row["target_status"] == "outside_model"


def test_proteus_parallel_signals_preserve_all_four(training_test_cases_dir):
    from pydexpi.loaders.public import load_xml_file

    model = load_xml_file(training_test_cases_dir / "I08V01-VER.EX01.xml")
    rows = get_instrument_relationship_dataframe(model)
    flow = rows[rows["category"] == "flow"]
    assert set(flow["relationship_id"]) == {f"SignalLineFunction-{i}" for i in range(1, 5)} | {
        "MeasuringLineFunction-1",
        "MeasuringLineFunction-2",
    }
    signals = flow[flow["dexpi_class"] == "SignalLineFunction"]
    assert signals.groupby(["source_id", "target_id"]).size().tolist() == [2, 2]


def test_optional_sensing_number_and_undefined_subtag_are_nullable():
    from pydexpi.exports import get_instrument_dataframe
    from pydexpi.pydexpi_classes import SafetyValveOrFitting, Undefined

    model = relationship_model()
    instrument = model.conceptualModel.processInstrumentationFunctions[0]
    instrument.processSignalGeneratingFunctions[0].sensingLocation = SafetyValveOrFitting(
        id="safety"
    )
    rows = json.loads(get_instrument_dataframe(model).to_json(orient="records"))
    assert rows[0]["Sensing location"] is None
    instrument.processSignalGeneratingFunctions[0].sensingLocation = Nozzle(
        id="undefined", subTagName=Undefined()
    )
    rows = json.loads(get_instrument_dataframe(model).to_json(orient="records"))
    assert rows[0]["Sensing location"] is None


def test_reference_line_endpoints_match_objects(loaded_example_dexpi):
    from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

    objects = {obj.id: obj for obj in get_all_instances_in_model(loaded_example_dexpi)}
    rows = json.loads(
        get_instrument_relationship_dataframe(loaded_example_dexpi).to_json(orient="records")
    )
    for row in rows:
        if row["category"] == "flow":
            line = objects[row["relationship_id"]]
            assert row["source_id"] == getattr(line.source, "id", None)
            assert row["target_id"] == getattr(line.target, "id", None)


def test_electrical_actuation_and_loop_relationships_are_retained():
    from pydexpi.pydexpi_classes import (
        ActuatingElectricalFunction,
        ActuatingElectricalSystem,
        ElectronicFrequencyConverter,
        InstrumentationLoopFunction,
    )

    model = relationship_model()
    instrument = model.conceptualModel.processInstrumentationFunctions[0]
    system = ActuatingElectricalSystem(
        id="electrical-system",
        electronicFrequencyConverter=ElectronicFrequencyConverter(id="converter"),
    )
    instrument.actuatingElectricalFunctions = [
        ActuatingElectricalFunction(id="electrical-function", systems=system)
    ]
    model.conceptualModel.actuatingElectricalSystems = [system]
    model.conceptualModel.instrumentationLoopFunctions = [
        InstrumentationLoopFunction(id="loop", processInstrumentationFunctions=[instrument])
    ]
    rows = get_instrument_relationship_dataframe(model).to_dict(orient="records")
    links = {
        (r["source_id"], r["role"]): r["target_id"]
        for r in rows
        if r["target_status"] == "resolved"
    }
    assert links[(instrument.id, "actuatingElectricalFunctions")] == "electrical-function"
    assert links[("electrical-function", "systems")] == "electrical-system"
    assert links[("electrical-system", "electronicFrequencyConverter")] == "converter"
    assert links[("loop", "processInstrumentationFunctions")] == instrument.id
