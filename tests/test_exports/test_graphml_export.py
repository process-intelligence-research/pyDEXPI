"""Tests for GraphML export functionality."""

import datetime
import enum
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path

import networkx as nx
import pytest

from pydexpi.exports.graphml_export import (
    GraphMLAttributeError,
    export_graphml,
    export_graphml_bytes,
    normalize_graphml_attributes,
)
from tests.conftest import REFERENCE_QUANTITY_ATTRIBUTES


class TestExportGraphml:
    """Tests for the export_graphml function."""

    def test_creates_file(self, loaded_example_dexpi, tmp_path):
        """GraphML file is created at the specified path."""
        out = tmp_path / "test.graphml"
        export_graphml(loaded_example_dexpi, out)
        assert out.exists()

    def test_adds_extension_if_missing(self, loaded_example_dexpi, tmp_path):
        """A .graphml extension is added when the caller omits it."""
        out = tmp_path / "test"
        export_graphml(loaded_example_dexpi, out)
        assert (tmp_path / "test.graphml").exists()

    def test_output_is_valid_xml(self, loaded_example_dexpi, tmp_path):
        """The produced file is well-formed XML."""
        out = tmp_path / "output.graphml"
        export_graphml(loaded_example_dexpi, out)
        tree = ET.parse(out)
        assert tree.getroot() is not None

    def test_contains_nodes_and_edges(self, loaded_example_dexpi, tmp_path):
        """The GraphML output contains at least one node and one edge."""
        out = tmp_path / "output.graphml"
        export_graphml(loaded_example_dexpi, out)
        content = out.read_text(encoding="utf-8")
        assert "<node " in content
        assert "<edge " in content

    def test_graph_level_complete(self, loaded_example_dexpi, tmp_path):
        """Complete graph level produces a file without error."""
        out = tmp_path / "complete.graphml"
        export_graphml(loaded_example_dexpi, out, graph_level="complete")
        assert out.exists()
        assert out.stat().st_size > 0

    def test_graph_level_process(self, loaded_example_dexpi, tmp_path):
        """Process graph level produces a file without error."""
        out = tmp_path / "process.graphml"
        export_graphml(loaded_example_dexpi, out, graph_level="process")
        assert out.exists()
        assert out.stat().st_size > 0

    def test_graph_level_conceptual(self, loaded_example_dexpi, tmp_path):
        """Conceptual graph level produces a file without error."""
        out = tmp_path / "conceptual.graphml"
        export_graphml(loaded_example_dexpi, out, graph_level="conceptual")
        assert out.exists()
        assert out.stat().st_size > 0

    def test_conceptual_smaller_than_complete(self, loaded_example_dexpi, tmp_path):
        """Conceptual graph has fewer nodes than complete graph."""
        complete = tmp_path / "complete.graphml"
        conceptual = tmp_path / "conceptual.graphml"
        export_graphml(loaded_example_dexpi, complete, graph_level="complete")
        export_graphml(loaded_example_dexpi, conceptual, graph_level="conceptual")
        # Conceptual graph collapses nodes, so it should be smaller
        assert conceptual.stat().st_size < complete.stat().st_size

    def test_accepts_string_path(self, loaded_example_dexpi, tmp_path):
        """Accepts a plain string as the path argument."""
        out = str(tmp_path / "string_path.graphml")
        export_graphml(loaded_example_dexpi, out)
        assert Path(out).exists()


class TestExportGraphmlBytes:
    """Tests for the export_graphml_bytes function."""

    def test_returns_bytes(self, loaded_example_dexpi):
        """The function returns a bytes object."""
        result = export_graphml_bytes(loaded_example_dexpi)
        assert isinstance(result, bytes)

    def test_bytes_are_valid_xml(self, loaded_example_dexpi):
        """The returned bytes parse as well-formed XML."""
        data = export_graphml_bytes(loaded_example_dexpi)
        root = ET.fromstring(data)
        assert root is not None

    def test_bytes_contain_graph_data(self, loaded_example_dexpi):
        """The returned bytes contain nodes and edges."""
        data = export_graphml_bytes(loaded_example_dexpi)
        text = data.decode("utf-8")
        assert "<node " in text
        assert "<edge " in text

    def test_graph_level_parameter(self, loaded_example_dexpi):
        """Different graph levels produce different byte outputs."""
        complete = export_graphml_bytes(loaded_example_dexpi, graph_level="complete")
        conceptual = export_graphml_bytes(loaded_example_dexpi, graph_level="conceptual")
        assert len(conceptual) < len(complete)


class TestDisplayName:
    """Tests for the derived displayName property in GraphML output."""

    def test_display_name_key_is_declared(self, loaded_example_dexpi):
        """The GraphML output declares a displayName attribute key."""
        root = ET.fromstring(export_graphml_bytes(loaded_example_dexpi))
        keys = {el.get("attr.name") for el in root.iter() if el.tag.endswith("}key")}
        assert "displayName" in keys

    def test_display_name_values_are_present(self, loaded_example_dexpi):
        """Rendered display names appear in the GraphML output."""
        text = export_graphml_bytes(loaded_example_dexpi).decode("utf-8")
        assert "Centrifugal Pump (P4711)" in text
        assert "Ball Valve (73KH12)" in text


class TestPhysicalQuantitySplit:
    """A quantity value survives GraphML as a typed number, not a string."""

    @staticmethod
    def _declared_keys(model) -> set[tuple[str, str]]:
        """Every ``(attr.name, attr.type)`` pair declared in the GraphML output."""
        root = ET.fromstring(export_graphml_bytes(model))
        return {
            (el.get("attr.name"), el.get("attr.type"))
            for el in root.iter()
            if el.tag.endswith("}key")
        }

    def test_quantity_key_is_declared_double(self, loaded_example_dexpi):
        """The value is declared a double and the unit a string."""
        keys = self._declared_keys(loaded_example_dexpi)

        assert ("upperLimitDesignPressure", "double") in keys
        assert ("upperLimitDesignPressure_unit", "string") in keys

    def test_all_quantity_keys_are_double(self, loaded_example_dexpi):
        """Every quantity name is declared a double, so none got demoted."""
        keys = self._declared_keys(loaded_example_dexpi)
        doubles = {name for name, attr_type in keys if attr_type == "double"}

        assert doubles >= REFERENCE_QUANTITY_ATTRIBUTES, (
            f"not declared double: {sorted(REFERENCE_QUANTITY_ATTRIBUTES - doubles)}"
        )

    def test_round_trip_returns_float(self, loaded_example_dexpi):
        """Reading the GraphML back yields a real float, ready for comparisons."""
        graph = nx.read_graphml(BytesIO(export_graphml_bytes(loaded_example_dexpi)))
        attrs = next(
            attrs for _, attrs in graph.nodes(data=True) if "upperLimitDesignPressure" in attrs
        )

        assert isinstance(attrs["upperLimitDesignPressure"], float)
        assert isinstance(attrs["upperLimitDesignPressure_unit"], str)


class TestGraphLevelProperties:
    """Graph-scope data: the abstraction level and the model provenance."""

    def test_graph_scope_keys_are_declared(self, loaded_example_dexpi):
        """GraphML declares <key for="graph"> entries for the new attributes."""
        root = ET.fromstring(export_graphml_bytes(loaded_example_dexpi, graph_level="process"))
        graph_keys = {
            el.get("attr.name")
            for el in root.iter()
            if el.tag.endswith("}key") and el.get("for") == "graph"
        }

        assert {"graph_level", "projectName", "revisionNumber"} <= graph_keys

    @pytest.mark.parametrize("level", ["complete", "process", "conceptual"])
    def test_graph_attributes_round_trip(self, loaded_example_dexpi, level):
        """nx.read_graphml recovers the level and the provenance."""
        data = export_graphml_bytes(loaded_example_dexpi, graph_level=level)
        graph = nx.read_graphml(BytesIO(data))

        # read_graphml also injects node_default/edge_default, so assert on keys.
        assert graph.graph["graph_level"] == level
        assert graph.graph["projectName"] == "a project"
        assert graph.graph["originatingSystemName"] == "P&ID Toolbox"

    def test_graph_level_reaches_nodes_and_edges(self, loaded_example_dexpi):
        """The stamp survives serialisation, not just the graph-scope attribute."""
        data = export_graphml_bytes(loaded_example_dexpi, graph_level="process")
        graph = nx.read_graphml(BytesIO(data))

        assert all(d["graph_level"] == "process" for _, d in graph.nodes(data=True))

    def test_export_succeeds_for_a_model_with_an_export_datetime(
        self, simple_dexpi_model_factory, tmp_path
    ):
        """exportDateTime is a datetime; write_graphml rejects those uncoerced."""
        out = tmp_path / "simple.graphml"
        export_graphml(simple_dexpi_model_factory(), out)

        assert nx.read_graphml(str(out)).graph["exportDateTime"] == "1990-10-03T00:00:00"


class _Level(enum.StrEnum):
    """A caller's own level enum, of the kind that reaches ``stamp_graph_level``."""

    FLOWSHEET = "flowsheet"


class _Count(enum.IntEnum):
    TWO = 2


class TestGraphMLAttributeNormalisation:
    """An ``Enum`` value used to cost the whole document.

    ``nx.write_graphml`` dispatches on the exact type rather than ``isinstance``, so a
    ``StrEnum`` -- which *is* a ``str``, satisfies the documented ``graph_level: str``
    contract, and reads back correctly everywhere else -- made it refuse the entire graph
    with ``GraphML does not support type <enum 'GraphLevel'>``. A caller that caught the
    resulting ``TypeError`` lost its whole flowsheet context and logged one opaque line.
    """

    def _graph(self):
        graph = nx.MultiDiGraph()
        graph.add_node("P1001", tag="P-1001")
        graph.add_edge("P1001", "P1001")
        return graph

    def _graph_with(self, **attributes):
        graph = self._graph()
        graph.nodes["P1001"].update(attributes)
        return graph

    def test_an_enum_is_written_as_its_value(self):
        graph = self._graph()
        graph.graph["graph_level"] = _Level.FLOWSHEET
        graph.nodes["P1001"]["graph_level"] = _Level.FLOWSHEET
        for _, _, attributes in graph.edges(data=True):
            attributes["graph_level"] = _Level.FLOWSHEET

        normalize_graphml_attributes(graph)

        assert graph.graph["graph_level"] == "flowsheet"
        assert type(graph.graph["graph_level"]) is str
        assert graph.nodes["P1001"]["graph_level"] == "flowsheet"
        buf = BytesIO()
        nx.write_graphml(graph, buf)
        assert b"flowsheet" in buf.getvalue()

    def test_a_non_string_enum_keeps_its_own_value_type(self):
        """``.value`` is the one conversion that cannot change meaning, so an ``IntEnum``
        stays an ``int`` rather than becoming ``"2"``."""
        graph = self._graph()
        graph.nodes["P1001"]["nozzles"] = _Count.TWO

        normalize_graphml_attributes(graph)

        assert graph.nodes["P1001"]["nozzles"] == 2
        assert type(graph.nodes["P1001"]["nozzles"]) is int

    def test_values_graphml_accepts_are_left_exactly_as_they_are(self):
        graph = self._graph()
        graph.nodes["P1001"].update(tag="P-1001", count=3, ratio=0.5, drawn=True)

        normalize_graphml_attributes(graph)

        assert graph.nodes["P1001"] == {
            "tag": "P-1001",
            "count": 3,
            "ratio": 0.5,
            "drawn": True,
        }

    @pytest.mark.parametrize(
        ("value", "expected_type"),
        [
            (datetime.datetime(2026, 1, 1), "datetime"),
            ({"a": 1}, "dict"),
            ([1, 2], "list"),
            (None, "NoneType"),
        ],
        ids=["datetime", "dict", "list", "None"],
    )
    def test_anything_else_is_refused_by_name(self, value, expected_type):
        """Not ``str()``-ed: a stringified dict exports cleanly and says something the model
        does not. The message names the element and the attribute, because one value fails the
        whole document and the type alone does not say where to look."""
        graph = self._graph()
        graph.nodes["P1001"]["when"] = value

        with pytest.raises(GraphMLAttributeError) as excinfo:
            normalize_graphml_attributes(graph)

        message = str(excinfo.value)
        assert "'when'" in message and "'P1001'" in message and expected_type in message

    def test_a_subclass_of_a_scalar_is_refused(self):
        """``isinstance`` would pass it and ``nx.write_graphml`` would still refuse the
        document: the writer looks the type up in a dict, so ``class Tag(str)`` fails there
        exactly like a ``dict``. The boundary check compares exact types for that reason."""

        class Tag(str):
            pass

        graph = self._graph()
        graph.nodes["P1001"]["tag"] = Tag("P-1001")

        with pytest.raises(GraphMLAttributeError, match="Tag"):
            normalize_graphml_attributes(graph)

        # ... and the refusal is not over-strict: networkx really does reject it.
        with pytest.raises(TypeError):
            nx.write_graphml(self._graph_with(tag=Tag("P-1001")), BytesIO())

    def test_a_numpy_scalar_is_accepted_because_networkx_accepts_it(self):
        """The accepted set is read from the writer's own dispatch table rather than
        hard-coded, so it covers whatever that table covers -- numpy scalars included, which a
        graph algorithm can easily leave on a node."""
        numpy = pytest.importorskip("numpy")
        graph = self._graph_with(degree=numpy.int64(3))

        normalize_graphml_attributes(graph)

        nx.write_graphml(graph, BytesIO())

    def test_the_error_still_reads_as_a_type_error(self):
        """``nx.write_graphml`` raises ``TypeError``; a caller catching that keeps working and
        simply gets a message that says where to look."""
        graph = self._graph()
        graph.graph["exported"] = datetime.datetime(2026, 1, 1)

        with pytest.raises(TypeError, match="graph"):
            normalize_graphml_attributes(graph)

    def test_an_edge_is_named_too(self):
        graph = self._graph()
        for _, _, attributes in graph.edges(data=True):
            attributes["weight"] = {"unsupported": True}

        with pytest.raises(GraphMLAttributeError, match="edge"):
            normalize_graphml_attributes(graph)

    def test_the_exporter_applies_it(self, loaded_example_dexpi, monkeypatch):
        """The check is on the export path, not only available to callers."""
        import pydexpi.exports.graphml_export as module

        original = module.GraphLoaderPipeline.dexpi_to_graph

        def poisoned(self, model):
            graph = original(self, model)
            node = next(iter(graph.nodes))
            graph.nodes[node]["graph_level"] = _Level.FLOWSHEET
            return graph

        monkeypatch.setattr(module.GraphLoaderPipeline, "dexpi_to_graph", poisoned)

        assert b"flowsheet" in export_graphml_bytes(loaded_example_dexpi)


class TestNamespacedIds:
    """GraphML can carry the same node identity Neo4j does, on request.

    Neo4j namespaces `:ID` as `[<id_namespace>:]<graph_level>:<dexpi id>` so several levels and
    several models share one database. GraphML wrote the bare id, so the two exports described the
    same object with two different identifiers -- a trap for anyone joining GraphML output against
    a Neo4j database, or merging several GraphML files.
    """

    def test_ids_are_bare_by_default(self, loaded_example_dexpi):
        """Opt-in. Every existing Gephi/yEd/Cytoscape workflow and every `graph.nodes[obj.id]`
        lookup keeps working, which is why this is not the default."""
        graph = nx.read_graphml(BytesIO(export_graphml_bytes(loaded_example_dexpi)))

        assert all(":" not in node for node in graph.nodes)

    def test_the_default_export_is_byte_identical(self, loaded_example_dexpi):
        """The strongest form of "opt-in": adding the option changed no existing output."""
        first = export_graphml_bytes(loaded_example_dexpi, graph_level="conceptual")
        second = export_graphml_bytes(
            loaded_example_dexpi, graph_level="conceptual", namespace_ids=False
        )

        assert first == second

    @pytest.mark.parametrize("level", ["complete", "process", "conceptual"])
    @pytest.mark.parametrize("id_namespace", [None, "model-a"])
    def test_the_ids_equal_the_neo4j_ids_exactly(self, loaded_example_dexpi, level, id_namespace):
        """The point of the issue, asserted directly rather than by inspecting the format.

        Both exports compose identity through `export_identity.namespaced`, so this is true by
        construction -- and this test is what keeps it true if either side is touched again.
        """
        from pydexpi.exports.neo4j_export import get_neo4j_records

        graphml = nx.read_graphml(
            BytesIO(
                export_graphml_bytes(
                    loaded_example_dexpi,
                    graph_level=level,
                    namespace_ids=True,
                    id_namespace=id_namespace,
                )
            )
        )
        records = get_neo4j_records(
            loaded_example_dexpi, graph_level=level, id_namespace=id_namespace
        )

        assert set(graphml.nodes) == {record[":ID"] for record in records.nodes}

    def test_the_raw_id_travels_as_source_id(self, loaded_example_dexpi):
        """Namespacing must not lose the DEXPI id: it is what joins levels back together, and it
        is the column Neo4j keeps for the same reason."""
        graph = nx.read_graphml(
            BytesIO(
                export_graphml_bytes(
                    loaded_example_dexpi, graph_level="conceptual", namespace_ids=True
                )
            )
        )

        for node, attrs in graph.nodes(data=True):
            assert node.endswith(attrs["sourceId"])
            assert node == f"conceptual:{attrs['sourceId']}"

    def test_a_namespace_without_the_flag_is_refused(self, loaded_example_dexpi):
        """Not a silent no-op: passing a namespace and getting bare ids is exactly the failure
        this issue exists to prevent."""
        with pytest.raises(ValueError, match="namespace_ids is False"):
            export_graphml_bytes(loaded_example_dexpi, id_namespace="model-a")

    def test_a_colon_in_a_namespace_is_refused(self, loaded_example_dexpi):
        """The `:` reservation is shared with Neo4j, because it is what makes the composite
        parseable at all."""
        with pytest.raises(ValueError, match="reserved"):
            export_graphml_bytes(loaded_example_dexpi, namespace_ids=True, id_namespace="a:b")

    def test_a_prefixed_id_survives_the_llm_context_regexes(self, loaded_example_dexpi):
        """`llm_context_export` post-processes GraphML *text* with regexes, so a prefixed id has to
        flow through them unharmed. It does not namespace its own export, so the namespaced
        document is fed through its two transforms directly.
        """
        from pydexpi.exports.llm_context_export import (
            DEFAULT_LLM_SKIP_KEYS,
            _graphml_to_llm_context,
            _resolve_graphml_keys,
        )

        graphml = export_graphml_bytes(
            loaded_example_dexpi, graph_level="conceptual", namespace_ids=True
        ).decode("utf-8")
        plain = export_graphml_bytes(loaded_example_dexpi, graph_level="conceptual").decode("utf-8")

        namespaced_context = _graphml_to_llm_context(
            _resolve_graphml_keys(graphml), mode="graph", skip_keys=DEFAULT_LLM_SKIP_KEYS
        )
        plain_context = _graphml_to_llm_context(
            _resolve_graphml_keys(plain), mode="graph", skip_keys=DEFAULT_LLM_SKIP_KEYS
        )

        # Same number of nodes and edges either way: only the ids are longer.
        assert namespaced_context.count("<node ") == plain_context.count("<node ")
        assert namespaced_context.count("<edge ") == plain_context.count("<edge ")
        assert 'id="conceptual:' in namespaced_context
