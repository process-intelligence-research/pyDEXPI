"""The registry is an argument and never changes; the class cache is shared safely (R1, R6).

Every test here runs with many threads, many rounds and the interpreter switching threads as
often as it can (`sys.setswitchinterval`), so that an unsafe interleaving has every chance to
happen.
"""

import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

import pydexpi.toolkits.base_model_utils as bmu
from pydexpi.loaders import JsonSerializer
from pydexpi.loaders.yaml_notation import load_yaml
from pydexpi.profiles import ProfileDefinitionError, SchemaRegistry
from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes.pydexpi_classes import (
    FlowDetector,
    FlowMeasuringElement,
    Nozzle,
    PyDexpiBaseModel,
)
from pydexpi.validation import validate
from tests.test_profiles.helpers import (
    EXAMPLE,
    EXAMPLE_URI,
    OTHER,
    OTHER_URI,
    data_property,
    tiny_profile,
)

THREADS = 16
ROUNDS = 25


@pytest.fixture(autouse=True)
def switch_threads_often():
    interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    yield
    sys.setswitchinterval(interval)


def run_together(work, arguments):
    """Run *work* on each of *arguments* in its own thread, all starting at once."""
    barrier = Barrier(len(arguments))

    def started(argument):
        barrier.wait()
        return work(argument)

    with ThreadPoolExecutor(len(arguments)) as pool:
        return [future.result() for future in [pool.submit(started, a) for a in arguments]]


def meter_document(uri: str) -> dict:
    path = "Profile.FlowMeter" if uri == EXAMPLE_URI else "FlowMeter"
    return {"profiles": [uri], "uri": f"{uri}#{path}", "id": "FM1"}


def yaml_document(prefix: str) -> str:
    uri = EXAMPLE_URI if prefix == "Example" else OTHER_URI
    header = (
        f"pydexpiYaml: 1\ndexpiVersion: 2.0.1\nprofiles:\n  {prefix}: {uri}\n"
        "model:\n  id: M\n  class: EngineeringModel\n"
    )
    plant = "  conceptualModel:\n    id: PM\n    class: PlantModel\n"
    meter = f"{{id: FM1, class: {prefix}/FlowMeter}}"
    if prefix == "Example":
        return f"{header}{plant}    measuringSystems:\n    - {meter}\n"
    return (
        f"{header}{plant}    pipingNetworkSystems:\n    - id: PS1\n      class: PipingNetworkSystem\n"
        f"      segments:\n      - id: S1\n        class: PipingNetworkSegment\n"
        f"        items:\n        - {meter}\n"
    )


def first_meter(model):
    plant = model.conceptualModel
    if plant.measuringSystems:
        return plant.measuringSystems[0]
    return plant.pipingNetworkSystems[0].segments[0].items[0]


def test_documents_with_conflicting_profiles_load_concurrently():
    """Both profiles define a FlowMeter; each document gets its own, whatever the others do."""
    example, other = SchemaRegistry([EXAMPLE]), SchemaRegistry([OTHER])
    lookups = (pydexpi_classes.__dict__.copy(), bmu.get_dexpi_class_from_uri)
    cases = [
        (example, EXAMPLE_URI, FlowDetector, "Example"),
        (other, OTHER_URI, FlowMeasuringElement, "Other"),
    ]

    def load(case):
        registry, uri, base, prefix = case
        problems = []
        for round_ in range(ROUNDS):
            if round_ % 2:
                found = JsonSerializer(schema_registry=registry).dict_to_model(meter_document(uri))
            else:
                found = first_meter(
                    load_yaml(yaml_document(prefix), schema_registry=registry).model
                )
            if not (isinstance(found, base) and registry.holds_class(type(found))):
                problems.append(repr(type(found)))
        return problems

    assert run_together(load, [cases[i % 2] for i in range(THREADS)]) == [[]] * THREADS
    assert (pydexpi_classes.__dict__.copy(), bmu.get_dexpi_class_from_uri) == lookups


def test_registries_with_overlapping_profiles_are_built_concurrently():
    """Each thread builds registries holding Example and one profile of its own: all share
    Example's classes, and each holds exactly its own profiles."""
    expected = SchemaRegistry([EXAMPLE]).profile_class("Example/FlowMeter")

    def build(index):
        own = tiny_profile(
            f'<ConcreteClass name="Own" superTypes="Plant/Instrumentation.FlowDetector">{data_property(f"P{index}")}</ConcreteClass>',
            f"Own{index}",
        )
        for _ in range(ROUNDS):
            registry = SchemaRegistry([EXAMPLE, own, OTHER])
            assert registry.profile_class("Example/FlowMeter") is expected
            assert [
                p.name for p in registry.properties_of(registry.profile_class(f"Own{index}/Own"))
            ] == [f"P{index}"]
        return registry.profile_class(f"Own{index}/Own")

    classes = run_together(build, list(range(THREADS)))
    assert len({id(cls) for cls in classes}) == THREADS


def test_a_shared_registry_is_read_while_others_are_built():
    """Reads never see a registry change: one is complete when made; `extended` makes another."""
    props = "".join(data_property(f"P{i}") for i in range(30)) + data_property("Req", lower=1)
    body = f'<ClassExtension name="NE" baseType="Plant/ProcessEquipment.Nozzle">{props}</ClassExtension>'
    registry = SchemaRegistry([tiny_profile(body, "Reads")])
    classes = [
        c
        for c in vars(pydexpi_classes).values()
        if isinstance(c, type) and issubclass(c, PyDexpiBaseModel)
    ][:60]

    def work(index):
        if index % 4 == 0:  # a builder
            built = registry.extended(tiny_profile(body.replace("NE", f"N{index}"), f"More{index}"))
            return len(built.properties_of(Nozzle))
        results = set()
        for _ in range(ROUNDS):
            nozzle = Nozzle(id="x")
            registry.set(nozzle, "Reads/P1", "v")
            seen = max(len(registry.properties_of(cls)) for cls in [*classes, Nozzle])
            report = validate(nozzle, schema_registry=registry)
            results.add((registry.get(nozzle, "Reads/P1"), len(report.profile), seen))
        return results

    results = run_together(work, list(range(THREADS)))
    assert all(r == 62 for i, r in enumerate(results) if i % 4 == 0)
    assert all(r == {("v", 1, 31)} for i, r in enumerate(results) if i % 4)
    assert len(registry.properties_of(Nozzle)) == 31


def test_conflicting_definitions_of_one_uri_race_and_exactly_one_wins():
    """Half the threads load one definition, half another, under a URI new to the process: one
    definition is claimed first, every load of it succeeds with one class, every load of the
    other is refused."""
    first = tiny_profile(
        '<ConcreteClass name="Gauge" superTypes="Plant/Instrumentation.FlowDetector"/>', "Race"
    )
    second = first.replace(b"FlowDetector", b"MeasuringSystem")  # same URI, another definition

    def load(data):
        outcomes = []
        for _ in range(ROUNDS):
            try:
                outcomes.append(SchemaRegistry([data]).profile_class("Race/Gauge"))
            except ProfileDefinitionError as error:
                assert "another definition of https://example.org/Race/" in str(error)
                outcomes.append(None)
        return data, outcomes

    results = run_together(load, [first if i % 2 else second for i in range(THREADS)])
    won = {data for data, outcomes in results if all(outcomes)}
    lost = {data for data, outcomes in results if not any(outcomes)}
    assert len(won) == len(lost) == 1
    assert len({id(cls) for _, outcomes in results for cls in outcomes if cls}) == 1
