"""Tests for LLM context export functionality."""

from pydexpi.exports.llm_context_export import (
    DEFAULT_LLM_SKIP_KEYS,
    _graphml_to_llm_context,
    export_llm_context,
    export_llm_context_strings,
)

# ------------------------------------------------------------------
# _graphml_to_llm_context — mode="graph"
# ------------------------------------------------------------------


class TestGraphmlToLlmContextGraphMode:
    """Tests for graph mode conversion."""

    def test_includes_data_attributes(self):
        """Graph mode includes non-skipped data attributes."""
        graphml = (
            '<node id="V-101">'
            '<data key="label">Vessel</data>'
            '<data key="Class">Equipment</data>'
            "</node>"
        )
        result = _graphml_to_llm_context(graphml, mode="graph", skip_keys=DEFAULT_LLM_SKIP_KEYS)
        assert 'id="V-101"' in result
        assert 'key="label"' in result
        assert 'key="Class"' in result

    def test_skips_default_keys(self):
        """Graph mode skips keys in DEFAULT_LLM_SKIP_KEYS."""
        graphml = (
            '<node id="V-101">'
            '<data key="label">Vessel</data>'
            '<data key="local_semantic">something</data>'
            '<data key="x">100</data>'
            "</node>"
        )
        result = _graphml_to_llm_context(graphml, mode="graph", skip_keys=DEFAULT_LLM_SKIP_KEYS)
        assert 'key="label"' in result
        assert "local_semantic" not in result
        assert 'key="x"' not in result

    def test_custom_skip_keys(self):
        """Custom skip_keys override the defaults."""
        graphml = (
            '<node id="V-101">'
            '<data key="label">Vessel</data>'
            '<data key="Class">Equipment</data>'
            "</node>"
        )
        result = _graphml_to_llm_context(graphml, mode="graph", skip_keys=frozenset({"label"}))
        assert "label" not in result
        assert 'key="Class"' in result

    def test_node_without_data_is_self_closing(self):
        """Node with all data skipped becomes self-closing."""
        graphml = '<node id="V-101"><data key="id">123</data></node>'
        result = _graphml_to_llm_context(graphml, mode="graph", skip_keys=DEFAULT_LLM_SKIP_KEYS)
        assert 'id="V-101"/>' in result

    def test_edge_with_data(self):
        """Graph mode includes edge data attributes."""
        graphml = (
            '<edge source="P-101" target="V-101">'
            '<data key="label">connects_to</data>'
            '<data key="weight">1.0</data>'
            "</edge>"
        )
        result = _graphml_to_llm_context(graphml, mode="graph", skip_keys=DEFAULT_LLM_SKIP_KEYS)
        assert 'source="P-101"' in result
        assert 'target="V-101"' in result
        assert 'key="label"' in result
        assert 'key="weight"' in result

    def test_empty_content(self):
        """Empty input returns empty string."""
        result = _graphml_to_llm_context("", mode="graph", skip_keys=DEFAULT_LLM_SKIP_KEYS)
        assert result == ""


# ------------------------------------------------------------------
# _graphml_to_llm_context — mode="topology"
# ------------------------------------------------------------------


class TestGraphmlToLlmContextTopologyMode:
    """Tests for topology mode conversion."""

    def test_includes_only_id_and_label(self):
        """Topology mode outputs only the node id and label."""
        graphml = (
            '<node id="V-101">'
            '<data key="label">Vessel</data>'
            '<data key="Class">Equipment</data>'
            "</node>"
        )
        result = _graphml_to_llm_context(graphml, mode="topology", skip_keys=DEFAULT_LLM_SKIP_KEYS)
        assert 'id="V-101"' in result
        assert 'label="Vessel"' in result
        assert "Class" not in result

    def test_skips_node_without_label(self):
        """Topology mode skips nodes without a label."""
        graphml = '<node id="V-101"><data key="Class">Equipment</data></node>'
        result = _graphml_to_llm_context(graphml, mode="topology", skip_keys=DEFAULT_LLM_SKIP_KEYS)
        assert "V-101" not in result

    def test_edge_with_label(self):
        """Topology mode includes edge source, target, and label."""
        graphml = '<edge source="P-101" target="V-101"><data key="label">connects_to</data></edge>'
        result = _graphml_to_llm_context(graphml, mode="topology", skip_keys=DEFAULT_LLM_SKIP_KEYS)
        assert 'source="P-101"' in result
        assert 'target="V-101"' in result
        assert 'label="connects_to"' in result

    def test_skips_edge_without_label(self):
        """Topology mode skips edges without a label."""
        graphml = '<edge source="P-101" target="V-101"/>'
        result = _graphml_to_llm_context(graphml, mode="topology", skip_keys=DEFAULT_LLM_SKIP_KEYS)
        assert result == ""


# ------------------------------------------------------------------
# export_llm_context_strings (integration with real model)
# ------------------------------------------------------------------


class TestExportLlmContextStrings:
    """Tests for the public in-memory export function."""

    def test_returns_non_empty_string(self, loaded_example_dexpi):
        """Export produces a non-empty string."""
        result = export_llm_context_strings(loaded_example_dexpi)
        assert isinstance(result, str)
        assert len(result) > 0

    def test_graph_mode_has_data_tags(self, loaded_example_dexpi):
        """Graph mode output contains <data> elements."""
        result = export_llm_context_strings(loaded_example_dexpi, mode="graph")
        assert "<data " in result

    def test_topology_mode_no_data_tags(self, loaded_example_dexpi):
        """Topology mode output does not contain <data> elements."""
        result = export_llm_context_strings(loaded_example_dexpi, mode="topology")
        assert "<data " not in result

    def test_topology_mode_has_nodes_and_edges(self, loaded_example_dexpi):
        """Topology mode output contains node and edge elements."""
        result = export_llm_context_strings(loaded_example_dexpi, mode="topology")
        assert "<node " in result
        assert "<edge " in result

    def test_parallel_process_flows_are_distinct_topology_lines(self):
        """Topology mode drops every data attribute, ``connectionId`` included, so two streams
        between one pair of steps were one line twice. At ``process_flow`` an edge's key is its
        connection's id, and the line names it. A delegation is a line of its own, whose
        id names the delegating port."""
        from tests.test_loaders.test_process_flow_graph import _two_steps_three_flows_and_a_recycle

        model, _ = _two_steps_three_flows_and_a_recycle()
        result = export_llm_context_strings(model, graph_level="process_flow", mode="topology")
        edges = [line for line in result.splitlines() if line.startswith("<edge ")]
        assert sorted(edges) == [
            '<edge source="A" target="A1" label="composition" id="subProcessSteps.A1"/>',
            '<edge source="A" target="A1" label="delegation" id="delegation.A1_recycle_in"/>',
            '<edge source="A" target="B" label="Stream" id="S1"/>',
            '<edge source="A" target="B" label="Stream" id="S2"/>',
            '<edge source="A" target="B" label="ThermalEnergyFlow" id="E1"/>',
            '<edge source="B" target="A" label="Stream" id="R1"/>',
        ]
        assert len(set(edges)) == len(edges)

    def test_a_measurement_is_in_the_process_flow_topology(self):
        """A measurement that owns no port was once no node, so no line of the topology
        said it exists. Now it is a node, and what it measures a line: for a stream, one to each
        of its two ends, the id naming the stream."""
        from tests.test_loaders.test_process_flow_graph import _measured_plant

        result = export_llm_context_strings(
            _measured_plant()[0], graph_level="process_flow", mode="topology"
        )
        lines = result.splitlines()
        assert '<node id="PT_S" label="MeasuringProcessVariable"/>' in lines
        assert '<node id="PT_Nothing" label="MeasuringProcessVariable"/>' in lines
        assert sorted(line for line in lines if 'label="measures"' in line) == [
            '<edge source="PT_A" target="A" label="measures" id="measures.PT_A.A"/>',
            '<edge source="PT_S" target="A" label="measures" id="measures.PT_S.S.source"/>',
            '<edge source="PT_S" target="B" label="measures" id="measures.PT_S.S.target"/>',
            '<edge source="PT_Tray" target="Tray" label="measures" id="measures.PT_Tray.Tray"/>',
        ]
        # Graph mode keeps what the edge says: the reference, the stream and the property.
        graph_mode = export_llm_context_strings(_measured_plant()[0], graph_level="process_flow")
        assert '<data key="measuredConnection">S</data>' in graph_mode
        assert '<data key="measuredProperty">pressure</data>' in graph_mode

    def test_a_control_loop_is_in_the_process_flow_topology(self):
        """An instrumentation system was once no node. Topology mode drops every data
        attribute, the ``instrumentationSystemActivity`` of an activity included, so nothing in
        the topology said that four measurements belong to one loop, or that the loop exists.
        Now the loop is a node, and each activity it composes is a line from it."""
        from tests.test_loaders.test_process_flow_graph import _measured_plant

        model = _measured_plant()[0]
        lines = export_llm_context_strings(
            model, graph_level="process_flow", mode="topology"
        ).splitlines()
        assert '<node id="Loop" label="InstrumentationSystemActivity"/>' in lines
        assert sorted(line for line in lines if 'source="Loop"' in line) == [
            f'<edge source="Loop" target="{activity}" label="composition" '
            f'id="instrumentationActivities.{activity}"/>'
            for activity in ("PT_A", "PT_Nothing", "PT_S", "PT_Tray")
        ]
        # Graph mode keeps the loop's own data: its identifier.
        graph_mode = export_llm_context_strings(model, graph_level="process_flow")
        assert '<data key="identifier">P-1</data>' in graph_mode

    def test_a_p_and_id_topology_names_no_edge(self, loaded_example_dexpi):
        """A P&ID level's edge keys are artefacts of the collapse -- at ``conceptual`` a pipe may
        be keyed by the nozzle it was stitched through -- so the topology does not write them:
        ``id="Nozzle1"`` on a pipe would read as the pipe's name."""
        for level in ("process", "conceptual"):
            result = export_llm_context_strings(
                loaded_example_dexpi, graph_level=level, mode="topology"
            )
            edges = [line for line in result.splitlines() if line.startswith("<edge ")]
            assert edges and not [line for line in edges if " id=" in line]

    def test_graph_level_affects_output(self, loaded_example_dexpi):
        """Different graph levels produce different output sizes."""
        complete = export_llm_context_strings(loaded_example_dexpi, graph_level="complete")
        conceptual = export_llm_context_strings(loaded_example_dexpi, graph_level="conceptual")
        assert len(conceptual) < len(complete)

    def test_default_skip_keys_excluded(self, loaded_example_dexpi):
        """Default skip keys are not present in graph mode output."""
        result = export_llm_context_strings(loaded_example_dexpi, mode="graph")
        for key in ("local_semantic", "global_semantic", "collapsed_from"):
            assert f'key="{key}"' not in result

    def test_graph_level_is_skipped(self, loaded_example_dexpi):
        """The level is on every node and edge; repeating it would be pure noise."""
        assert "graph_level" in DEFAULT_LLM_SKIP_KEYS

        result = export_llm_context_strings(loaded_example_dexpi, graph_level="process")
        assert 'key="graph_level"' not in result

    def test_graph_scope_data_does_not_disturb_parsing(self, loaded_example_dexpi):
        """The regex parser anchors on <node>/<edge>, so <graph> data is ignored."""
        from pydexpi import get_graph

        graph = get_graph(loaded_example_dexpi, graph_level="process")
        result = export_llm_context_strings(loaded_example_dexpi, graph_level="process")

        assert result.count("<node ") == graph.number_of_nodes()
        assert result.count("<edge ") == graph.number_of_edges()
        # Provenance lives on the <graph> element and must not leak into the context.
        assert "a project" not in result


# ------------------------------------------------------------------
# export_llm_context (file-writing wrapper)
# ------------------------------------------------------------------


class TestExportLlmContext:
    """Tests for the file-writing convenience wrapper."""

    def test_writes_file(self, loaded_example_dexpi, tmp_path):
        """File is written to the specified path."""
        out = tmp_path / "context.txt"
        export_llm_context(loaded_example_dexpi, out)
        assert out.exists()
        assert out.stat().st_size > 0

    def test_file_matches_strings(self, loaded_example_dexpi, tmp_path):
        """File content matches in-memory export."""
        out = tmp_path / "context.txt"
        export_llm_context(loaded_example_dexpi, out, mode="topology")
        file_text = out.read_text(encoding="utf-8")
        mem_text = export_llm_context_strings(loaded_example_dexpi, mode="topology")
        assert file_text == mem_text
