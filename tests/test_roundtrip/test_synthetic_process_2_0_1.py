"""The synthetic DEXPI 2.0.1 process fixture, ``data/dexpi_2_0_1/synthetic_process.*``.

Every real process model in the repository is a DEXPI 2.0 document read through the 2.0 -> 2.0.1
conversion. This fixture is native 2.0.1, generated with the generated classes by
``data/dexpi_2_0_1/make_synthetic_process.py``, and holds what those documents do not: a
``ProcessStepDetail`` owning a port, ``InstrumentationActivity.informationPorts``, a delegated
port pair, ``MaterialState.phases`` and ``.state`` composing their types and compositions,
fraction vectors, an ordered component list, and ``PortNodePosition`` anchors.

Pinned here: the committed files are what the generator builds; a strict load reports only the
cut of the required ``Port`` <-> ``ProcessConnection`` cycle; validation finds nothing, the binding
and fraction rules included (and does find a broken copy); exact XML and JSON round trips, with
the ordered list and vector values asserted directly after every one; schema validity; the graph
builder; and the structure itself, by identity.
"""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from types import ModuleType

import networkx as nx
import pytest
from pydantic import BaseModel

from pydexpi.diff import id_diff
from pydexpi.hashing import model_digest
from pydexpi.loaders.compat import DEXPI_2_0_1, JSON_VERSION_KEY, xml_document_version
from pydexpi.loaders.error_registry import ErrorLevels
from pydexpi.loaders.public import get_graphs, load_json_with_report, load_xml_with_report
from pydexpi.loaders.xml_parsing import parse_xml_bytes
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes import pydexpi_classes as classes
from pydexpi.pydexpi_classes.pydexpi_classes import (
    ConnectorLine,
    ContactingOnTray,
    Distilling,
    EngineeringModel,
    InformationFlow,
    InformationPort,
    MaterialPort,
    MeasuringProcessVariable,
    PhysicalQuantity,
    PhysicalQuantityVector,
    Port,
    PortNodePosition,
    ProcessModel,
    QualifiedValue,
    RatioUnit,
    RepresentationGroup,
    Stream,
    StrippingDistilling,
    Undefined,
)
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.validation import validate
from pydexpi.validation.engine import LevelOfRecommendation
from tests.test_roundtrip.conftest import (
    SYNTHETIC_PROCESS_GENERATOR,
    SYNTHETIC_PROCESS_JSON,
    SYNTHETIC_PROCESS_XML,
)
from tests.test_roundtrip.helpers import DEXPI_XML, JSON, Format, assert_stable_roundtrip

FORMATS = [DEXPI_XML, JSON]
FORMAT_IDS = ["xml", "json"]

#: The objects at which a strict load cuts the required Port <-> ProcessConnection cycle, in the
#: order it cuts them: each stream and information flow is one cycle with its two end ports, and
#: the cut is chosen deterministically (AGENTS.md, "Process models always contain a
#: required-reference cycle"). The delegate is no cycle member: its stream does not name it.
CYCLE_CUTS = (
    "Port_TransmitterIn",
    "Port_TransmitterOut",
    "Port_SourceOutlet",
    "Port_SourceSignal",
    "Port_ColumnFeed",
    "Port_ColumnBottoms",
    "Stream_Bottoms",
    "Port_TraySignal",
)


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "make_synthetic_process", SYNTHETIC_PROCESS_GENERATOR
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: The generator script, which lives next to the fixture rather than in the package.
GENERATOR = _load_generator()


def _load(path: Path):
    loader = load_xml_with_report if path.suffix == ".xml" else load_json_with_report
    return loader(path.read_bytes(), strict=True)


@pytest.fixture(scope="module")
def _committed() -> dict[str, EngineeringModel]:
    return {"xml": _load(SYNTHETIC_PROCESS_XML).model, "json": _load(SYNTHETIC_PROCESS_JSON).model}


@pytest.fixture()
def model() -> EngineeringModel:
    """The fixture, freshly built by the generator."""
    return GENERATOR.build_model()


def _by_id(model: EngineeringModel, object_id: str):
    (found,) = [obj for obj in get_all_instances_in_model(model) if obj.id == object_id]
    return found


def _process(model: EngineeringModel) -> ProcessModel:
    process_model = model.conceptualModel
    assert isinstance(process_model, ProcessModel)
    return process_model


# ---------------------------------------------------------------------------
# The committed files
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", FORMAT_IDS)
def test_the_committed_files_are_what_the_generator_builds(
    _committed: dict[str, EngineeringModel], model: EngineeringModel, fmt: str
):
    """No ``id_diff`` change and the same digest, so the files cannot drift from the script.

    Regenerate with ``python data/dexpi_2_0_1/make_synthetic_process.py`` after changing it.
    """
    committed = _committed[fmt]

    diff = id_diff(model, committed)
    assert not diff.has_changes, diff
    assert model_digest(committed) == model_digest(model)


def test_the_documents_declare_dexpi_2_0_1():
    """The XML's Imports and the JSON's root marker both say 2.0.1."""
    xml_version = xml_document_version(parse_xml_bytes(SYNTHETIC_PROCESS_XML.read_bytes()))
    document = json.loads(SYNTHETIC_PROCESS_JSON.read_text(encoding="utf-8"))

    assert xml_version.declared == DEXPI_2_0_1
    assert document[JSON_VERSION_KEY] == DEXPI_2_0_1


@pytest.mark.parametrize("path", [SYNTHETIC_PROCESS_XML, SYNTHETIC_PROCESS_JSON], ids=FORMAT_IDS)
def test_a_strict_load_reports_only_the_cycle_cuts(path: Path):
    """No ERROR or CRITICAL entry, no INFO entry either, and a WARNING for each cycle cut alone.

    A process document always contains the required ``Port.connectorReference`` <->
    ``ProcessConnection.source`` / ``.target`` cycle, and the loader reports where it cut one
    (``tree_ref_base.loader``, pinned in ``test_process_model_loading.py``). That is the format,
    not this document: these eight are every entry the load makes.
    """
    report = _load(path)

    assert [(entry.level, entry.object_id) for entry in report.errors] == [
        (ErrorLevels.WARNING, object_id) for object_id in CYCLE_CUTS
    ]
    assert all("Cyclic dependency detected" in entry.message for entry in report.errors)


def test_the_xml_is_schema_valid(dexpi_xsd: Path, tmp_path: Path, model: EngineeringModel):
    """The committed XML, and a fresh export, validate against the XSD pyDEXPI ships."""
    DexpiXmlSerializer.validate_xml_schema(SYNTHETIC_PROCESS_XML, dexpi_xsd)

    written = tmp_path / "synthetic_process.xml"
    written.write_bytes(DexpiXmlSerializer().export_to_bytes(model))
    DexpiXmlSerializer.validate_xml_schema(written, dexpi_xsd)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("source", ["built", "xml", "json"])
def test_it_validates_without_a_single_issue(
    _committed: dict[str, EngineeringModel], model: EngineeringModel, source: str
):
    """Not one issue at any level: no MANDATORY, binding (``pydexpi_qualified_value_binding``)
    or fraction (``pydexpi_composition_fractions``) issue in particular."""
    target = model if source == "built" else _committed[source].model_copy(deep=True)

    assert validate(target) == []


def test_the_binding_and_fraction_rules_do_see_its_values(model: EngineeringModel):
    """The negative control: break a vector two ways and each rule reports it.

    Without it, "no issue" could mean that the rules never reached the compositions.
    """
    off_scale = _by_id(model, "MassFractions_Liquid")
    off_scale.value = PhysicalQuantityVector(values=[62.5, 27.5, 11.0], unit=RatioUnit.PERCENT)
    wrong_shape = _by_id(model, "MassFractions_Vapour")
    wrong_shape.value = PhysicalQuantity(value=100.0, unit=RatioUnit.PERCENT)

    reported = {
        (issue.applied_rule_id, issue.level_of_recommendation, tuple(issue.affected_component_ids))
        for issue in validate(model)
    }

    assert reported == {
        (
            "pydexpi_composition_fractions",
            LevelOfRecommendation.RECOMMENDED,
            ("Composition_Liquid", "MassFractions_Liquid"),
        ),
        (
            "pydexpi_qualified_value_binding",
            LevelOfRecommendation.MANDATORY,
            ("Composition_Vapour", "MassFractions_Vapour"),
        ),
    }


# ---------------------------------------------------------------------------
# Round trips: exact, and the ordered list and vectors asserted directly after each
# ---------------------------------------------------------------------------


def _assert_order_kept(model: EngineeringModel) -> None:
    """The template's components and every fraction vector, by id and value, in order.

    Asserted directly rather than through a digest or a diff: either would also pass if both
    sides had been reordered the same way.
    """
    (template,) = _process(model).materialTemplates
    assert [c.id for c in template.listOfComponents.component] == list(GENERATOR.COMPONENT_ORDER)
    assert [c.label for c in template.listOfComponents.component] == [
        "Water",
        "Ethanol",
        "Methanol",
    ]
    (state,) = _process(model).materialStates
    types = {"Liquid": state.phases[0], "Vapour": state.phases[1], "Overall": state.state}
    for name, state_type in types.items():
        assert state_type.id == f"MaterialStateType_{name}"
        (fractions,) = state_type.composition.massFractions
        assert isinstance(fractions.value, PhysicalQuantityVector)
        assert fractions.value.values == list(GENERATOR.MASS_FRACTIONS[name])
        assert fractions.value.unit is RatioUnit.PERCENT
        assert sum(fractions.value.values) == 100.0
        # The total is the state type's; the composition's flows are per component, in order.
        (total,) = state_type.massFlow
        assert isinstance(total.value, PhysicalQuantity)
        assert total.value.value == GENERATOR.MASS_FLOWS[name]
        flows = state_type.composition.massFlow
        assert [flow.id for flow in flows] == [
            f"MassFlow_{name}_{component.removeprefix('Component_')}"
            for component in GENERATOR.COMPONENT_ORDER
        ]
        assert [flow.value.value for flow in flows] == [
            GENERATOR.MASS_FLOWS[name] * fraction / 100.0
            for fraction in GENERATOR.MASS_FRACTIONS[name]
        ]
        assert sum(flow.value.value for flow in flows) == total.value.value
    # The phases' component flows add up to the overall state's, component by component.
    liquid, vapour, overall = (types[name].composition.massFlow for name in types)
    assert [a.value.value + b.value.value for a, b in zip(liquid, vapour, strict=True)] == [
        flow.value.value for flow in overall
    ]


ROUND_TRIPS: dict[str, Callable[[EngineeringModel], EngineeringModel]] = {
    "built": lambda model: model,
    "committed-xml": lambda _: _load(SYNTHETIC_PROCESS_XML).model,
    "committed-json": lambda _: _load(SYNTHETIC_PROCESS_JSON).model,
    "xml": lambda model: DEXPI_XML.load(DEXPI_XML.export(model)),
    "json": lambda model: JSON.load(JSON.export(model)),
    "xml-json-xml": lambda model: DEXPI_XML.load(
        DEXPI_XML.export(JSON.load(JSON.export(DEXPI_XML.load(DEXPI_XML.export(model)))))
    ),
    "json-xml-json": lambda model: JSON.load(
        JSON.export(DEXPI_XML.load(DEXPI_XML.export(JSON.load(JSON.export(model)))))
    ),
}


@pytest.mark.parametrize("path", list(ROUND_TRIPS), ids=list(ROUND_TRIPS))
def test_the_ordered_list_and_the_vectors_survive_every_round_trip(
    model: EngineeringModel, path: str
):
    """Component ids and fraction values stay in the template's order through every path."""
    _assert_order_kept(ROUND_TRIPS[path](model))


@pytest.mark.parametrize("fmt", FORMATS, ids=FORMAT_IDS)
def test_the_round_trip_is_exact(model: EngineeringModel, fmt: Format):
    """Byte-identical re-export, no ``id_diff`` change, and the same digest.

    ``id_diff`` compares ordered lists position by position (R3), and ``model_digest`` is the exact
    serialized state, so a reordered component list or vector fails either.
    """
    reloaded = fmt.load(assert_stable_roundtrip(model, fmt))

    assert model_digest(reloaded) == model_digest(model)


@pytest.mark.parametrize(("source", "via"), [(DEXPI_XML, JSON), (JSON, DEXPI_XML)], ids=FORMAT_IDS)
def test_a_detour_through_the_other_format_is_exact(
    model: EngineeringModel, source: Format, via: Format
):
    """XML -> JSON -> XML and JSON -> XML -> JSON give back the model and its digest."""
    detoured = via.load(via.export(source.load(source.export(model))))

    assert not id_diff(model, detoured).has_changes
    assert model_digest(detoured) == model_digest(model)


# ---------------------------------------------------------------------------
# The structure, by identity
# ---------------------------------------------------------------------------


@pytest.fixture(params=["built", "xml", "json"])
def any_model(request, _committed: dict[str, EngineeringModel]) -> EngineeringModel:
    """The fixture as built, and as each committed file loads."""
    if request.param == "built":
        return GENERATOR.build_model()
    return _committed[request.param].model_copy(deep=True)


def test_the_delegated_port_pair(any_model: EngineeringModel):
    """The stripping section's feed port delegates the column's, as the delegation semantics say.

    Reciprocal links, the super port's stream as the delegate's connector (the stream names the
    super port, never the delegate), the sub-step a sub-step of the super port's owner, and the
    same class, direction and roles.
    """
    column = _by_id(any_model, "Step_Column")
    (stripping,) = column.subProcessSteps
    super_port = _by_id(any_model, "Port_ColumnFeed")
    delegate = _by_id(any_model, "Port_StrippingFeed")
    feed = _by_id(any_model, "Stream_Feed")

    assert isinstance(column, Distilling) and isinstance(stripping, StrippingDistilling)
    assert any(port is super_port for port in column.ports)
    assert any(port is delegate for port in stripping.ports)
    assert len(super_port.subReference) == 1 and super_port.subReference[0] is delegate
    assert delegate.superReference is super_port
    assert delegate.connectorReference is super_port.connectorReference is feed
    assert feed.target is super_port and feed.source is _by_id(any_model, "Port_SourceOutlet")
    assert type(delegate) is type(super_port) is MaterialPort
    assert delegate.nominalDirection == super_port.nominalDirection
    assert [role.name for role in delegate.performedRoles] == ["Feed"]
    assert delegate.performedRoles[0] is super_port.performedRoles[0]


def test_a_step_detail_and_an_activity_own_information_ports(any_model: EngineeringModel):
    """The tray (a ProcessStepDetail) owns a port; the activity owns two; flows join them."""
    tray = _by_id(any_model, "Detail_FeedTray")
    transmitter = _by_id(any_model, "Activity_PT101")
    (system,) = _process(any_model).instrumentationSystemActivities

    assert isinstance(tray, ContactingOnTray) and isinstance(transmitter, MeasuringProcessVariable)
    assert system.instrumentationActivities == [transmitter]
    assert [port.id for port in tray.ports] == ["Port_TraySignal"]
    assert [port.id for port in transmitter.informationPorts] == [
        "Port_TransmitterIn",
        "Port_TransmitterOut",
    ]
    flows = [c for c in _process(any_model).processConnections if isinstance(c, InformationFlow)]
    assert [(flow.source.id, flow.target.id) for flow in flows] == [
        ("Port_TraySignal", "Port_TransmitterIn"),
        ("Port_TransmitterOut", "Port_SourceSignal"),
    ]
    for flow in flows:
        assert isinstance(flow.source, InformationPort) and isinstance(flow.target, InformationPort)
        assert flow.source.connectorReference is flow and flow.target.connectorReference is flow
    assert transmitter.processStepDetailReference is tray
    assert transmitter.measuredVariableReference is tray.pressure[0]


#: The role names the DEXPI 2.0.1 specification lists for each class that performs one here
#: ("Roles referenced via PerformedRoles should have one of the following Names"), copied from
#: the class descriptions of ``MaterialPort``, ``InformationPort`` and ``ContactingOnTray``.
SPEC_ROLE_NAMES: dict[type, frozenset[str]] = {
    MaterialPort: frozenset(
        [
            "Air",
            "BottomProduct",
            "ChemicalFeed",
            "Discharge",
            "Drain",
            "Exhaust",
            "Feed",
            "Fuel",
            "HeavyLiquid",
            "Inlet",
            "LeanSolvent",
            "LightLiquid",
            "Liquid",
            "LiquidInlet",
            "LiquidOutlet",
            "Outlet",
            "Product",
            "Reboil",
            "Reflux",
            "Relief",
            "RichSolvent",
            "Sidedraw",
            "Suction",
            "TopProduct",
            "Vapour",
            "VapourInlet",
            "VapourOutlet",
            "Vent",
            "Waste",
        ]
    ),
    InformationPort: frozenset(("Feedback", "Input", "Output", "Override", "Setpoint")),
    ContactingOnTray: frozenset(("Bottom", "Feed", "Monitored", "Top")),
}


def test_every_role_is_owned_by_the_process_model(any_model: EngineeringModel):
    """Ports and the tray perform roles, each named from its class's list in the specification;
    the roles are composed once, in ``ProcessModel.roles``."""
    roles = _process(any_model).roles
    ports = get_all_instances_in_model(any_model, (Port,))
    performers = [*ports, _by_id(any_model, "Detail_FeedTray")]

    assert [role.name for role in roles] == list(GENERATOR.ROLE_NAMES)
    assert len(ports) == 9
    for performer in performers:
        assert performer.performedRoles
        assert all(any(role is owned for owned in roles) for role in performer.performedRoles)
        assert {role.name for role in performer.performedRoles} <= SPEC_ROLE_NAMES[
            type(performer)
        ], performer.id
    assert {role.name for performer in performers for role in performer.performedRoles} == set(
        GENERATOR.ROLE_NAMES
    )


def _all_objects(model: EngineeringModel) -> list[BaseModel]:
    """Every pydantic object reachable from *model*, data types included, each once.

    ``get_all_instances_in_model`` skips the data types (``SingleLanguageString``), which carry
    two of the properties :func:`test_every_required_undefinable_property_is_set` checks.
    """
    seen: set[int] = set()
    found: list[BaseModel] = []
    pending: list[object] = [model]
    while pending:
        value = pending.pop()
        if isinstance(value, list | tuple):
            pending.extend(value)
        elif isinstance(value, BaseModel) and id(value) not in seen:
            seen.add(id(value))
            found.append(value)
            pending.extend(getattr(value, name) for name in type(value).model_fields)
    return found


def test_every_required_undefinable_property_is_set(any_model: EngineeringModel):
    """Every ``Undefined | X`` property the specification makes 1..1 is set, on every object.

    pyDEXPI's classes make these optional, so neither construction nor ``validate()`` notices
    one left out; :data:`REQUIRED_UNDEFINABLE` in the generator lists all twelve. Some are set to
    an explicit ``Undefined``, which every round trip must keep.
    """
    required = [
        (getattr(classes, class_name), field)
        for class_name, field in GENERATOR.REQUIRED_UNDEFINABLE
    ]
    for cls, field in required:
        assert field in cls.model_fields, (cls.__name__, field)

    checked = []
    missing = []
    for obj in _all_objects(any_model):
        for cls, field in required:
            if isinstance(obj, cls):
                checked.append((cls.__name__, field))
                if getattr(obj, field) is None:
                    missing.append((getattr(obj, "id", type(obj).__name__), field))

    assert missing == []
    # What the fixture exercises: every one of the twelve but PersistentIdentifier.Context.
    assert {name for name, _ in checked} == {
        "EngineeringModel",
        "QualifiedValue",
        "SingleLanguageString",
        "InstrumentationActivity",
        "InstrumentationSystemActivity",
        "ProcessConnection",
        "ProcessStepDetail",
    }
    explicit = [
        obj.id
        for obj in _all_objects(any_model)
        if isinstance(obj, QualifiedValue) and isinstance(obj.displayText, Undefined)
    ]
    assert "TrayPressure" in explicit and "MassFlow_Liquid_Water" in explicit
    assert isinstance(any_model.originatingSystemVersion, Undefined)


def test_the_streams_carry_the_material(any_model: EngineeringModel):
    """Both streams join material ports and name the template; the feed names the state too."""
    template = _process(any_model).materialTemplates[0]
    (state,) = _process(any_model).materialStates
    streams = [c for c in _process(any_model).processConnections if isinstance(c, Stream)]

    assert [stream.id for stream in streams] == ["Stream_Feed", "Stream_Bottoms"]
    for stream in streams:
        assert isinstance(stream.source, MaterialPort) and isinstance(stream.target, MaterialPort)
        assert stream.materialTemplateReference is template
    assert streams[0].materialStateReference is state
    assert streams[1].materialStateReference is None
    (feed_flow,) = streams[0].massFlow
    assert isinstance(feed_flow, QualifiedValue) and feed_flow.value.value == 1000.0


def test_port_node_positions_anchor_the_connector_lines(any_model: EngineeringModel):
    """Each ``PortNodePosition`` names a port of the step its group draws, and each line runs
    between two of them -- the same objects, not copies."""
    positions = get_all_instances_in_model(any_model, (PortNodePosition,))
    lines = {line.id: line for line in get_all_instances_in_model(any_model, (ConnectorLine,))}

    assert len(positions) == 5
    for group in get_all_instances_in_model(any_model.diagram, (RepresentationGroup,)):
        for position in group.nodePositions:
            assert isinstance(position, PortNodePosition)
            assert any(port is position.port for port in group.represents.ports)
    feed = lines["Line_Stream_Feed"]
    bottoms = lines["Line_Stream_Bottoms"]
    assert feed.source.port is _by_id(any_model, "Port_SourceOutlet")
    assert feed.target.port is _by_id(any_model, "Port_ColumnFeed")
    assert bottoms.source.port is _by_id(any_model, "Port_ColumnBottoms")
    assert bottoms.target.port is _by_id(any_model, "Port_SinkInlet")
    assert all(any(line.source is p for p in positions) for line in (feed, bottoms))
    assert all(any(line.target is p for p in positions) for line in (feed, bottoms))
    assert [(point.x, point.y) for point in bottoms.innerPoints] == [(210.0, 260.0), (320.0, 260.0)]


# ---------------------------------------------------------------------------
# The graph builder
# ---------------------------------------------------------------------------


def test_the_graph_builder_handles_it(any_model: EngineeringModel):
    """All three levels build and write as GraphML; the complete one keeps the process objects.

    Only the complete level is asserted in detail.
    """
    graphs = get_graphs(any_model)
    for level in ("complete", "process", "conceptual"):
        nx.write_graphml(getattr(graphs, level), BytesIO())

    complete = graphs.complete
    for object_id in (
        "Step_Feed",
        "Step_Column",
        "Step_StrippingSection",
        "Step_Product",
        "Detail_FeedTray",
        "Activity_PT101",
        "Port_StrippingFeed",
        "Stream_Feed",
        "InformationFlow_TrayPressure",
    ):
        assert object_id in complete
    for name, fractions in GENERATOR.MASS_FRACTIONS.items():
        node = complete.nodes[f"MassFractions_{name}"]
        assert json.loads(node["values"]) == list(fractions)
        assert node["values_unit"] == "Percent"
