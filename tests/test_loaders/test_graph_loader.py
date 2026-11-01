import enum
from io import BytesIO

import networkx as nx
import pytest

from pydexpi.loaders.graph_loader import (
    DEXPI_LABEL_ATTRIBUTE,
    UNIT_ATTRIBUTE_SUFFIX,
    GraphAbstractor,
    GraphLoader,
    GraphLoaderPipeline,
    _merge_node_attributes,
    build_level,
    resolve_abstraction,
    stamp_graph_level,
)
from pydexpi.pydexpi_classes import EngineeringModel, PlantModel, Undefined
from pydexpi.pydexpi_classes.plant import processEquipment
from tests.conftest import REFERENCE_QUANTITY_ATTRIBUTES, on_both_reference_pids


@pytest.fixture
def graph_loader(loaded_example_dexpi):
    """Fixture to create a GraphLoader and parse the DEXPI model into a graph."""
    loader = GraphLoader()
    loader.dexpi_to_graph(loaded_example_dexpi)
    return loader


@pytest.fixture
def graph_abstractor(graph_loader: GraphLoader):
    """Fixture to create a GraphAbstractor from the GraphLoader's plant graph."""
    return GraphAbstractor(graph=graph_loader.graph)


def test_complete_graph_structure(graph_loader: GraphLoader):
    """Test that the complete graph has the expected number of nodes and edges."""
    actual_nodes = graph_loader.graph.number_of_nodes()
    actual_edges = graph_loader.graph.number_of_edges()

    expected_nodes = 214  # Includes all DexpiBaseModel instances
    expected_edges = 447  # Includes edges

    assert actual_nodes == expected_nodes, (
        f"Complete graph should have {expected_nodes} nodes but has {actual_nodes}"
    )
    assert actual_edges == expected_edges, (
        f"Complete graph should have {expected_edges} edges but has {actual_edges}"
    )

    print(f"Complete graph: {actual_nodes} nodes, {actual_edges} edges")


def test_build_complete_graph(graph_abstractor: GraphAbstractor):
    """Test that build_complete_graph returns a copy with structural nodes removed."""
    complete_graph = GraphAbstractor.build_complete_graph(graph_abstractor.graph)

    actual_nodes = complete_graph.number_of_nodes()
    actual_edges = complete_graph.number_of_edges()

    # Should have same structure as conceptual/process graphs (structural nodes removed)
    expected_nodes = 212  # All nodes except ConceptualModel and MetaData
    expected_edges = 419  # Edges without structural node connections

    assert actual_nodes == expected_nodes, (
        f"Built complete graph should have {expected_nodes} nodes but has {actual_nodes}"
    )
    assert actual_edges == expected_edges, (
        f"Built complete graph should have {expected_edges} edges but has {actual_edges}"
    )

    # Verify it's a deep copy (modifications don't affect original)
    original_node_count = graph_abstractor.graph.number_of_nodes()
    temp_abstractor = GraphAbstractor(graph=complete_graph)
    temp_abstractor.remove_nodes_by_label("Equipment")
    assert graph_abstractor.graph.number_of_nodes() == original_node_count, (
        "Modifying built graph should not affect the original graph"
    )

    print(f"Built complete graph: {actual_nodes} nodes, {actual_edges} edges")


def test_conceptual_graph_structure(graph_abstractor: GraphAbstractor):
    """Test that the conceptual graph has the expected number of nodes and edges."""
    conceptual_graph = GraphAbstractor.build_plant_conceptual_graph(graph_abstractor.graph)

    actual_nodes = conceptual_graph.number_of_nodes()
    actual_edges = conceptual_graph.number_of_edges()

    expected_nodes = 36
    expected_edges = 39

    assert actual_nodes == expected_nodes, (
        f"Conceptual graph should have {expected_nodes} nodes but has {actual_nodes}"
    )
    assert actual_edges == expected_edges, (
        f"Conceptual graph should have {expected_edges} edges but has {actual_edges}"
    )

    print(f"Conceptual graph: {actual_nodes} nodes, {actual_edges} edges")


def test_process_graph_structure(graph_abstractor: GraphAbstractor):
    """Test that the process graph has the expected number of nodes and edges."""
    process_graph = GraphAbstractor.build_plant_process_graph(graph_abstractor.graph)

    actual_nodes = process_graph.number_of_nodes()
    actual_edges = process_graph.number_of_edges()

    expected_nodes = 66
    expected_edges = 78

    assert actual_nodes == expected_nodes, (
        f"Process graph should have {expected_nodes} nodes but has {actual_nodes}"
    )
    assert actual_edges == expected_edges, (
        f"Process graph should have {expected_edges} edges but has {actual_edges}"
    )

    print(f"Process graph: {actual_nodes} nodes, {actual_edges} edges")


def test_embed_shape_usage_position(graph_loader: GraphLoader):
    """Test that embed_shape_usage with Position mode adds x/y to some nodes."""
    stats = graph_loader.embed_shape_usage(shape_usage_mode="position")

    assert stats["processed"] == stats["embedded"] + stats["skipped"]
    assert stats["embedded"] > 0, "Expected at least one node with ShapeUsage embedded"

    # Verify that embedded nodes actually have x and y attributes
    nodes_with_xy = [n for n, d in graph_loader.graph.nodes(data=True) if "x" in d and "y" in d]
    assert len(nodes_with_xy) == stats["embedded"]


def test_embed_shape_usage_full(graph_loader: GraphLoader):
    """Test that embed_shape_usage with default ShapeUsage mode adds extended attrs."""
    stats = graph_loader.embed_shape_usage(shape_usage_mode="shapeusage")

    assert stats["processed"] == stats["embedded"] + stats["skipped"]
    assert stats["embedded"] > 0, "Expected at least one node with ShapeUsage embedded"

    # At least one embedded node should have rotation and scale attributes
    nodes_with_rotation = [n for n, d in graph_loader.graph.nodes(data=True) if "rotation" in d]
    assert len(nodes_with_rotation) > 0


def test_every_node_has_a_display_name(graph_loader: GraphLoader):
    """Test that every node in the raw graph carries a non-empty displayName."""
    missing = [n for n, d in graph_loader.graph.nodes(data=True) if not d.get("displayName")]

    assert not missing, f"{len(missing)} nodes have no displayName, e.g. {missing[:5]}"


@on_both_reference_pids
def test_display_name_uses_type_specific_mapping(graph_loader: GraphLoader, reference_pid):
    """Test that displayName is built from type-specific naming attributes, and from the class:
    the 2.0.1 reference P&ID's ``ProcessNozzle`` reads "Process Nozzle"."""
    nodes = graph_loader.graph.nodes

    # Equipment -> tagName, piping component -> pipingComponentName,
    # nozzle -> subTagName, segment -> segmentNumber.
    assert nodes["CentrifugalPump1"]["displayName"] == "Centrifugal Pump (P4711)"
    assert nodes["BallValve1"]["displayName"] == "Ball Valve (73KH12)"
    assert nodes["Nozzle1"]["displayName"] == f"{reference_pid.nozzle_caption('Nozzle1')} (N1)"
    assert nodes["PipingNetworkSegment1"]["displayName"] == "Piping Network Segment (S1)"

    # A node without any naming attribute falls back to class name and id.
    assert nodes["Pipe1"]["displayName"] == "Pipe (Pipe1)"


def test_display_name_survives_abstraction(graph_abstractor: GraphAbstractor):
    """Test that displayName is preserved at every abstraction level."""
    graphs = {
        "complete": GraphAbstractor.build_complete_graph(graph_abstractor.graph),
        "conceptual": GraphAbstractor.build_plant_conceptual_graph(graph_abstractor.graph),
        "process": GraphAbstractor.build_plant_process_graph(graph_abstractor.graph),
    }

    for name, graph in graphs.items():
        missing = [n for n, d in graph.nodes(data=True) if not d.get("displayName")]
        assert not missing, f"{name} graph has nodes without displayName: {missing[:5]}"


def test_collapsed_edges_use_relationship_display_names(graph_abstractor: GraphAbstractor):
    """Test that collapsed relationships are captioned with engineer-facing terms."""
    graphs = {
        "conceptual": GraphAbstractor.build_plant_conceptual_graph(graph_abstractor.graph),
        "process": GraphAbstractor.build_plant_process_graph(graph_abstractor.graph),
    }
    expected = {
        "DirectPipingConnection": "Direct connection",
        "MeasuringLineFunction": "Measurement",
        "OperatedValveReference": "Actuation",
        "SignalConveyingFunction": "Signal",
    }

    for name, graph in graphs.items():
        captions = {}
        for _, _, data in graph.edges(data=True):
            captions.setdefault(data.get("label"), set()).add(data.get("displayName"))

        for label, caption in expected.items():
            assert captions[label] == {caption}, f"{name} graph miscaptions {label}"

        # Pipes are identified by the line number merged in from their system.
        assert captions["Pipe"] == {
            "Pipe (47121)",
            "Pipe (47122)",
            "Pipe (47123)",
            "Pipe (47124)",
            "Pipe (47125)",
            "Pipe (47126)",
            "Pipe (47127)",
            "Pipe (47141)",
        }, f"{name} graph miscaptions Pipe"


def _collapsible_graph() -> nx.MultiDiGraph:
    """Build a minimal source -> pipe -> target graph for collapse tests."""
    graph = nx.MultiDiGraph()
    graph.add_node("Tank1", label="Tank", labels="Tank:Equipment", displayName="Tank (T4750)")
    graph.add_node(
        "Pipe1",
        label="Pipe",
        labels="Pipe:PipingConnection",
        displayName="Pipe (Pipe1)",
        lineNumber="47121",
    )
    graph.add_node("Tank2", label="Tank", labels="Tank:Equipment", displayName="Tank (T4751)")
    graph.add_edge("Tank1", "Pipe1", label="composition", attr_name="source")
    graph.add_edge("Pipe1", "Tank2", label="composition", attr_name="target")
    return graph


def test_collapse_node_to_edge_replaces_the_inherited_caption():
    """Test that a collapsed node's own caption is replaced on the new edge."""
    abstractor = GraphAbstractor(graph=_collapsible_graph())

    abstractor.collapse_node_to_edge("Pipe1", inherit_attributes=True)

    data = abstractor.graph.edges["Tank1", "Tank2", "Pipe1"]
    assert data["displayName"] == "Pipe (47121)"
    assert data["label"] == "Pipe"
    assert data["collapsed_node_id"] == "Pipe1"


def test_collapse_node_to_edge_captions_without_inheritance():
    """Test that the caption is set even when node attributes are not inherited."""
    abstractor = GraphAbstractor(graph=_collapsible_graph())

    abstractor.collapse_node_to_edge("Pipe1", inherit_attributes=False)

    data = abstractor.graph.edges["Tank1", "Tank2", "Pipe1"]
    # Without the inherited lineNumber the caption falls back to the bare term.
    assert data["displayName"] == "Pipe"
    assert "collapsed_node_id" not in data


def test_collapse_node_to_edge_caption_survives_inherited_connections():
    """Test that merged edge attributes cannot override the relationship caption."""
    graph = _collapsible_graph()
    # Mimic an edge that was itself produced by an earlier collapse.
    graph.edges["Pipe1", "Tank2", 0]["displayName"] = "Direct connection"
    abstractor = GraphAbstractor(graph=graph)

    abstractor.collapse_node_to_edge("Pipe1", inherit_attributes=True, inherit_connections=True)

    data = abstractor.graph.edges["Tank1", "Tank2", "Pipe1"]
    assert data["displayName"] == "Pipe (47121)"


def test_export_graphs_to_graphml(graph_loader: GraphLoader, tmp_path):
    """Test exporting complete, conceptual, and process graphs to GraphML files."""
    # Embed shape usage (position only) into the complete graph via GraphLoader
    graph_loader.embed_shape_usage(shape_usage_mode="position")

    # Build abstracted graphs from the position-enriched graph
    complete_graph = GraphAbstractor.build_complete_graph(graph_loader.graph)
    conceptual_graph = GraphAbstractor.build_plant_conceptual_graph(graph_loader.graph)
    process_graph = GraphAbstractor.build_plant_process_graph(graph_loader.graph)

    graphs = {
        "complete_graph": complete_graph,
        "conceptual_graph": conceptual_graph,
        "process_graph": process_graph,
    }

    for name, graph in graphs.items():
        output_path = tmp_path / f"{name}.graphml"
        nx.write_graphml(graph, str(output_path), named_key_ids=True)
        assert output_path.exists(), f"GraphML file {output_path} was not created"


def test_raw_graph_carries_provenance(graph_loader: GraphLoader):
    """Model provenance is written into graph.graph when the graph is built."""
    provenance = graph_loader.graph.graph

    assert provenance["projectName"] == "a project"
    assert provenance["revisionNumber"] == "R2.2"
    # Read from the EngineeringModel root, which the node walk never reaches.
    assert provenance["originatingSystemName"] == "P&ID Toolbox"


def test_provenance_survives_abstraction(graph_abstractor: GraphAbstractor):
    """Every abstraction level keeps the provenance, since MetaData nodes are removed."""
    for level in ("complete", "process", "conceptual"):
        graph = build_level(graph_abstractor.graph, level)
        assert graph.graph["projectName"] == "a project"
        assert graph.graph["drawingNumber"] == "123/A93"


def test_graph_level_survives_abstraction(graph_abstractor: GraphAbstractor):
    """The level is stamped on the graph and on every node and edge, at every level."""
    for level in ("complete", "process", "conceptual"):
        graph = build_level(graph_abstractor.graph, level)

        assert graph.graph["graph_level"] == level
        unstamped_nodes = [n for n, d in graph.nodes(data=True) if d.get("graph_level") != level]
        assert not unstamped_nodes, f"{level}: nodes without graph_level: {unstamped_nodes[:5]}"
        assert all(d.get("graph_level") == level for _, _, d in graph.edges(data=True))


def test_graph_level_stamping_can_be_skipped(graph_abstractor: GraphAbstractor):
    """stamp=False leaves the graph, its nodes and its edges untouched."""
    graph = build_level(graph_abstractor.graph, "process", stamp=False)

    assert "graph_level" not in graph.graph
    assert all("graph_level" not in d for _, d in graph.nodes(data=True))
    assert all("graph_level" not in d for _, _, d in graph.edges(data=True))


def test_pipeline_stamps_the_level(loaded_example_dexpi):
    """GraphLoaderPipeline routes through build_level like the public API does."""
    graph = GraphLoaderPipeline(graph_level="conceptual").dexpi_to_graph(loaded_example_dexpi)

    assert graph.graph["graph_level"] == "conceptual"
    assert all(d.get("graph_level") == "conceptual" for _, d in graph.nodes(data=True))


def test_resolve_abstraction_rejects_unknown_levels():
    """An invalid level is rejected with the shared error message."""
    with pytest.raises(ValueError, match="Invalid graph_level"):
        resolve_abstraction("flowsheet")


def test_pipeline_validates_the_level_eagerly():
    """The pipeline rejects a bad level at construction, not at parse time."""
    with pytest.raises(ValueError, match="Invalid graph_level"):
        GraphLoaderPipeline(graph_level="flowsheet")


# ------------------------------------------------------------------
# PhysicalQuantity value/unit split
# ------------------------------------------------------------------


def _quantity_pairs(graph: nx.MultiDiGraph) -> list[tuple[str, str]]:
    """Every ``(node_id, attr_name)`` whose value has a companion unit attribute."""
    return [
        (node_id, key)
        for node_id, attrs in graph.nodes(data=True)
        for key in list(attrs)
        if f"{key}{UNIT_ATTRIBUTE_SUFFIX}" in attrs
    ]


def test_physical_quantity_value_is_a_float(graph_loader: GraphLoader):
    """The value half of a split quantity is a real number, not a string."""
    pairs = _quantity_pairs(graph_loader.graph)

    assert pairs, "expected the reference model to carry physical quantities"
    for node_id, key in pairs:
        value = graph_loader.graph.nodes[node_id][key]
        assert isinstance(value, float), f"{key} on {node_id} is {type(value).__name__}"
        assert not isinstance(value, bool)


def test_physical_quantity_unit_is_a_string(graph_loader: GraphLoader):
    """The unit half is the non-empty enum literal, e.g. "Bar"."""
    for node_id, key in _quantity_pairs(graph_loader.graph):
        unit = graph_loader.graph.nodes[node_id][f"{key}{UNIT_ATTRIBUTE_SUFFIX}"]
        assert isinstance(unit, str) and unit, f"{key} on {node_id} has unit {unit!r}"


def test_physical_quantity_is_not_flattened(graph_loader: GraphLoader):
    """No known quantity attribute survives as the old "1.0 Bar" string.

    Scoped to the known quantity names rather than scanning every string attribute:
    a blanket "number space word" match would flag legitimate free text.
    """
    for node_id, attrs in graph_loader.graph.nodes(data=True):
        for key in REFERENCE_QUANTITY_ATTRIBUTES & set(attrs):
            assert not isinstance(attrs[key], str), (
                f"{key} on {node_id} is still flattened: {attrs[key]!r}"
            )


def test_upper_limit_design_pressure_splits(graph_loader: GraphLoader):
    """The named regression: a pressure becomes a number plus its unit."""
    attrs = next(
        attrs
        for _, attrs in graph_loader.graph.nodes(data=True)
        if "upperLimitDesignPressure" in attrs
    )

    assert isinstance(attrs["upperLimitDesignPressure"], float)
    assert isinstance(attrs["upperLimitDesignPressure_unit"], str)
    assert attrs["upperLimitDesignPressure_unit"]


def test_quantity_attribute_counts(graph_loader: GraphLoader):
    """The reference model carries 60 quantity pairs across 18 distinct names."""
    pairs = _quantity_pairs(graph_loader.graph)
    names = {key for _, key in pairs}

    assert len(pairs) == 60, f"Expected 60 quantity pairs, got {len(pairs)}"
    assert names == REFERENCE_QUANTITY_ATTRIBUTES


def test_undefined_data_attribute_is_omitted():
    """An Undefined quantity is left out rather than encoded as "{}".

    The reference model contains no Undefined values, so this path needs a
    synthetic model. Encoding it would put a string under an attribute name that
    holds a double everywhere else.
    """
    model = EngineeringModel(
        conceptualModel=PlantModel(
            taggedPlantItems=[
                processEquipment.PressureVessel(
                    tagName="R-1",
                    chambers=[processEquipment.Chamber(upperLimitDesignPressure=Undefined())],
                )
            ]
        )
    )
    loader = GraphLoader()
    loader.dexpi_to_graph(model)

    for node_id, attrs in loader.graph.nodes(data=True):
        assert "upperLimitDesignPressure" not in attrs, f"{node_id} kept the Undefined value"
        assert "{}" not in attrs.values(), f"{node_id} encoded an Undefined as a string"


def test_a_vector_splits_into_its_values_and_unit():
    """A ``PhysicalQuantityVector`` is ``values`` (a JSON array, in order) and ``values_unit``.

    Never under ``value``, which is a ``double`` wherever a QualifiedValue holds a scalar
    quantity: one GraphML key would otherwise carry two types.
    """
    import json

    from pydexpi.loaders.graph_loader import vector_attribute_name
    from pydexpi.pydexpi_classes.pydexpi_classes import (
        Composition,
        MaterialState,
        MaterialStateType,
        MoleFlowRateUnit,
        MultiLanguageString,
        PhysicalQuantity,
        PhysicalQuantityVector,
        ProcessModel,
        QualifiedValue,
        RatioUnit,
    )

    fractions = QualifiedValue(
        id="Fractions",
        value=PhysicalQuantityVector(values=[0.7, Undefined(), 0.3], unit=RatioUnit.FRACTION),
    )
    flow = QualifiedValue(
        id="Flow", value=PhysicalQuantity(value=2.0, unit=MoleFlowRateUnit.KILOMOLEPERSECOND)
    )
    state = MaterialState(
        id="S",
        identifier="S",
        label="S",
        description="S",
        state=MaterialStateType(
            id="T",
            identifier="T",
            label="T",
            description=MultiLanguageString(),
            composition=Composition(moleFractions=[fractions], moleFlow=[flow]),
        ),
    )
    loader = GraphLoader()
    graph = loader.dexpi_to_graph(
        EngineeringModel(conceptualModel=ProcessModel(materialStates=[state]))
    )

    vector = graph.nodes["Fractions"]
    assert json.loads(vector["values"]) == [0.7, None, 0.3]
    assert vector["values_unit"] == "Fraction"
    assert "value" not in vector and "value_unit" not in vector
    scalar = graph.nodes["Flow"]
    assert (scalar["value"], scalar["value_unit"]) == (2.0, "KilomolePerSecond")
    assert vector_attribute_name("value") == "values"
    assert vector_attribute_name("capacity") == "capacity_values"
    # GraphML can write it: every value is a scalar.
    nx.write_graphml(graph, BytesIO())


def test_collapse_keeps_value_and_unit_together():
    """A merge never leaves one node's value next to another node's unit.

    ``QualifiedValue.value`` may be a bare number or a ``PhysicalQuantity``, so the same
    attribute name can be a bare number on one node and a split pair on the other.
    Built by hand because the reference model does not exercise QualifiedValue.
    """
    graph = nx.MultiDiGraph()
    graph.add_node("source", label="QualifiedValue", value=1.0, value_unit="Bar")
    graph.add_node("target", label="QualifiedValue", value=3.0)
    graph.add_edge("source", "target", label="reference")

    GraphAbstractor(graph=graph).collapse_node_to_node("source", "target", inherit_attributes=True)

    assert graph.nodes["target"]["value"] == 3.0
    assert "value_unit" not in graph.nodes["target"], (
        "the surviving node kept a foreign unit for its own value"
    )


@pytest.mark.parametrize(
    ("source", "target", "expected", "case"),
    [
        (
            {"value": 1.0, "value_unit": "Bar"},
            {"value": 3.0},
            {"value": 3.0},
            "target's bare value drops the source's now-stale unit",
        ),
        (
            {"value": 1.0},
            {"value": 3.0, "value_unit": "Pascal"},
            {"value": 3.0, "value_unit": "Pascal"},
            "target's own pair is kept intact",
        ),
        (
            {"value": 1.0, "value_unit": "Bar"},
            {"value": 3.0, "value_unit": "Pascal"},
            {"value": 3.0, "value_unit": "Pascal"},
            "target wins both halves, never a mix of the two",
        ),
        (
            {"value": 1.0, "value_unit": "Bar"},
            {"tagName": "R-1"},
            {"value": 1.0, "value_unit": "Bar", "tagName": "R-1"},
            "an unchallenged source pair survives whole",
        ),
    ],
)
def test_merge_node_attributes_keeps_pairs_atomic(source, target, expected, case):
    """Every side of the pair-aware merge contract: a value never meets a foreign unit."""
    assert _merge_node_attributes(source, target) == expected, case


def test_merge_node_attributes_leaves_unpaired_attributes_alone():
    """Attributes without a unit companion follow plain target-wins precedence."""
    merged = _merge_node_attributes(
        {"tagName": "R-1", "label": "PressureVessel"}, {"tagName": "R-2"}
    )

    assert merged == {"tagName": "R-2", "label": "PressureVessel"}


class TestStampGraphLevelNormalisesEnums:
    """What is stored is the plain string the annotation promises.

    ``graph_level`` is documented as ``str``, and a ``StrEnum`` member is a ``str``, so a
    caller passing its own ``GraphLevel.FLOWSHEET`` satisfies the contract and reads back
    correctly everywhere -- except in ``nx.write_graphml``, which dispatches on the exact type
    and refused the whole document.
    """

    class Level(enum.StrEnum):
        FLOWSHEET = "flowsheet"

    def test_an_enum_level_is_stored_as_its_value(self):
        graph = nx.MultiDiGraph()
        graph.add_edge("a", "b")

        stamp_graph_level(graph, self.Level.FLOWSHEET)

        assert type(graph.graph["graph_level"]) is str
        for _, attributes in graph.nodes(data=True):
            assert attributes["graph_level"] == "flowsheet"
            assert type(attributes["graph_level"]) is str
        for _, _, attributes in graph.edges(data=True):
            assert type(attributes["graph_level"]) is str
        buf = BytesIO()
        nx.write_graphml(graph, buf)

    def test_a_plain_string_is_untouched(self):
        graph = nx.MultiDiGraph()
        graph.add_node("a")

        stamp_graph_level(graph, "process")

        assert graph.graph["graph_level"] == "process"


@pytest.fixture(scope="module")
def process_model(data_dir):
    """The bpmn2dexpi process model: all 154 objects whose class has a ``label`` carry one."""
    from pydexpi.loaders.public import load_xml_file

    return load_xml_file(
        data_dir / "exports" / "bpmn2dexpi" / "process-model-dexpi.xml", strict=False
    )


@pytest.fixture(scope="module")
def process_graph_loader(process_model):
    loader = GraphLoader()
    loader.dexpi_to_graph(process_model)
    return loader


class TestDexpiLabelAttribute:
    """A process object's DEXPI ``label`` survives beside the class-name ``label`` node attribute.

    ``_add_nodes`` used to overwrite it with the class name, so no process step, stream or
    material reached GraphML or Neo4j with its name.
    """

    @pytest.fixture
    def loader(self, process_graph_loader):
        return process_graph_loader

    def test_every_dexpi_label_reaches_the_graph(self, process_model, loader):
        from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

        labelled = [
            obj
            for obj in get_all_instances_in_model(process_model.conceptualModel)
            if isinstance(getattr(obj, "label", None), str)
        ]
        assert len(labelled) > 100
        for obj in labelled:
            attributes = loader.graph.nodes[obj.id]
            assert attributes["label"] == type(obj).__name__
            assert attributes[DEXPI_LABEL_ATTRIBUTE] == obj.label

    def test_objects_without_a_dexpi_label_get_no_key(self, loader):
        attributes = next(
            attrs for _, attrs in loader.graph.nodes(data=True) if attrs["label"] == "MaterialPort"
        )
        assert DEXPI_LABEL_ATTRIBUTE not in attributes

    def test_label_matching_still_uses_the_class_name(self, loader):
        abstractor = GraphAbstractor(graph=loader.graph)
        streams = abstractor.get_nodes_by_label("Stream")
        assert len(streams) == 54
        assert all(loader.graph.nodes[node]["label"] == "Stream" for node in streams)

    def test_graphml_carries_it(self, process_model):
        from pydexpi.exports.graphml_export import export_graphml_bytes

        assert f'attr.name="{DEXPI_LABEL_ATTRIBUTE}"'.encode() in export_graphml_bytes(
            process_model
        )
