"""Tests for Neo4j CSV export functionality."""

import csv
import io

import networkx as nx
import pytest

from pydexpi.exports.neo4j_export import (
    EDGE_KEY_ATTRIBUTE,
    GRAPH_METADATA_LABEL,
    Neo4jCsvExport,
    Neo4jRecords,
    _build_fieldnames,
    _coerce_value,
    _collect_node_records,
    _collect_relationship_records,
    export_neo4j_csv,
    export_neo4j_csv_strings,
    get_neo4j_records,
)
from pydexpi.loaders.graph_loader import UNIT_ATTRIBUTE_SUFFIX, build_level
from pydexpi.loaders.public import _build_raw_graph
from pydexpi.toolkits.model_provenance import GENERATOR_KEY, get_model_provenance
from tests.conftest import REFERENCE_QUANTITY_ATTRIBUTES, on_both_reference_pids


class TestExportNeo4jCsv:
    """Tests for the export_neo4j_csv function."""

    def test_creates_both_files(self, loaded_example_dexpi, tmp_path):
        """Both nodes.csv and relationships.csv are created."""
        result = export_neo4j_csv(loaded_example_dexpi, tmp_path)
        assert result["nodes"].exists()
        assert result["relationships"].exists()

    def test_prefix(self, loaded_example_dexpi, tmp_path):
        """Files are created with the specified prefix."""
        result = export_neo4j_csv(loaded_example_dexpi, tmp_path, prefix="plant_")
        assert result["nodes"].name == "plant_nodes.csv"
        assert result["relationships"].name == "plant_relationships.csv"

    def test_creates_output_dir(self, loaded_example_dexpi, tmp_path):
        """Output directory is created if it does not exist."""
        out = tmp_path / "subdir" / "deep"
        export_neo4j_csv(loaded_example_dexpi, out)
        assert out.exists()

    def test_nodes_csv_has_required_headers(self, loaded_example_dexpi, tmp_path):
        """nodes.csv contains :ID and :LABEL columns."""
        result = export_neo4j_csv(loaded_example_dexpi, tmp_path)
        with open(result["nodes"], newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames
        assert ":ID" in headers
        assert ":LABEL" in headers

    def test_relationships_csv_has_required_headers(self, loaded_example_dexpi, tmp_path):
        """relationships.csv contains :START_ID, :END_ID, and :TYPE columns."""
        result = export_neo4j_csv(loaded_example_dexpi, tmp_path)
        with open(result["relationships"], newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames
        assert ":START_ID" in headers
        assert ":END_ID" in headers
        assert ":TYPE" in headers

    def test_nodes_csv_has_rows(self, loaded_example_dexpi, tmp_path):
        """nodes.csv contains at least one data row."""
        result = export_neo4j_csv(loaded_example_dexpi, tmp_path)
        with open(result["nodes"], newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        assert len(rows) > 0

    def test_relationships_csv_has_rows(self, loaded_example_dexpi, tmp_path):
        """relationships.csv contains at least one data row."""
        result = export_neo4j_csv(loaded_example_dexpi, tmp_path)
        with open(result["relationships"], newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        assert len(rows) > 0

    def test_graph_level_complete(self, loaded_example_dexpi, tmp_path):
        """Complete graph level exports without error."""
        result = export_neo4j_csv(loaded_example_dexpi, tmp_path, graph_level="complete")
        assert result["nodes"].stat().st_size > 0

    def test_graph_level_process(self, loaded_example_dexpi, tmp_path):
        """Process graph level exports without error."""
        result = export_neo4j_csv(loaded_example_dexpi, tmp_path, graph_level="process")
        assert result["nodes"].stat().st_size > 0

    def test_graph_level_conceptual(self, loaded_example_dexpi, tmp_path):
        """Conceptual graph level exports without error."""
        result = export_neo4j_csv(loaded_example_dexpi, tmp_path, graph_level="conceptual")
        assert result["nodes"].stat().st_size > 0

    def test_node_ids_are_unique(self, loaded_example_dexpi, tmp_path):
        """Each node :ID should be unique."""
        result = export_neo4j_csv(loaded_example_dexpi, tmp_path)
        with open(result["nodes"], newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            ids = [row[":ID"] for row in reader]
        assert len(ids) == len(set(ids))


class TestGetNeo4jRecords:
    """Tests for get_neo4j_records."""

    def test_returns_neo4j_records_dataclass(self, loaded_example_dexpi):
        """get_neo4j_records returns a Neo4jRecords dataclass."""
        result = get_neo4j_records(loaded_example_dexpi)
        assert isinstance(result, Neo4jRecords)

    def test_nodes_non_empty(self, loaded_example_dexpi):
        """Records contain non-empty nodes."""
        result = get_neo4j_records(loaded_example_dexpi)
        assert len(result.nodes) > 0

    def test_node_records_have_id_and_label(self, loaded_example_dexpi):
        """Each node record contains :ID and :LABEL keys."""
        records = get_neo4j_records(loaded_example_dexpi).nodes
        for rec in records:
            assert ":ID" in rec
            assert ":LABEL" in rec

    def test_relationships_non_empty(self, loaded_example_dexpi):
        """Records contain non-empty relationships."""
        result = get_neo4j_records(loaded_example_dexpi)
        assert len(result.relationships) > 0

    def test_relationship_records_have_required_keys(self, loaded_example_dexpi):
        """Each relationship record contains :START_ID, :END_ID, :TYPE."""
        records = get_neo4j_records(loaded_example_dexpi).relationships
        for rec in records:
            assert ":START_ID" in rec
            assert ":END_ID" in rec
            assert ":TYPE" in rec

    def test_graph_level_affects_count(self, loaded_example_dexpi):
        """Conceptual graph should have fewer nodes than complete graph."""
        complete = get_neo4j_records(loaded_example_dexpi, graph_level="complete")
        conceptual = get_neo4j_records(loaded_example_dexpi, graph_level="conceptual")
        assert len(conceptual.nodes) < len(complete.nodes)

    @pytest.mark.parametrize("level", ["complete", "process", "conceptual"])
    def test_p_and_id_levels_only_gain_the_edge_key(self, loaded_example_dexpi, level):
        """A row whose edge is keyed by a string carries it as ``edgeKey``, and nothing else changed.

        The rows used to be written from ``edges(data=True)``, which drops the key, so parallel
        edges were indistinguishable. Now every row is one edge, in the graph's order, with the
        same properties as before -- every name and every value, held to the edge's own data --
        plus ``edgeKey`` where the key is a string. networkx's integer counter is no identity
        and is not written, so ``edgeKey`` is a string on every row that has one.
        """
        graph = build_level(_build_raw_graph(loaded_example_dexpi, False, "position"), level)
        rows = get_neo4j_records(loaded_example_dexpi, graph_level=level).relationships
        edges = list(graph.edges(keys=True, data=True))
        assert len(rows) == len(edges)
        for row, (u, v, key, data) in zip(rows, edges, strict=True):
            if isinstance(key, str):
                assert row[EDGE_KEY_ATTRIBUTE] == key
            else:
                assert EDGE_KEY_ATTRIBUTE not in row
            assert (row[":START_ID"], row[":END_ID"]) == (f"{level}:{u}", f"{level}:{v}")
            assert row[":TYPE"] == data["label"]
            assert {
                name: value
                for name, value in row.items()
                if name not in {EDGE_KEY_ATTRIBUTE, ":START_ID", ":END_ID", ":TYPE"}
            } == {name: _coerce_value(value) for name, value in data.items() if name != "label"}

    def test_a_p_and_id_edge_key_tells_rows_apart_and_names_no_object(self, loaded_example_dexpi):
        """At ``process`` every string key is the collapsed pipe's or signal line's id. At
        ``conceptual`` the nozzles are removed and the edges through them stitched, and a
        stitched edge is keyed by the *nozzle*: 13 of the reference P&ID's 37 keyed
        relationships, 12 of its 25 pipes among them. The object is ``collapsed_node_id``."""

        def keyed(level):
            rows = get_neo4j_records(loaded_example_dexpi, graph_level=level).relationships
            return [row for row in rows if EDGE_KEY_ATTRIBUTE in row]

        process = keyed("process")
        assert len(process) == 36
        assert all(row[EDGE_KEY_ATTRIBUTE] == row["collapsed_node_id"] for row in process)

        conceptual = keyed("conceptual")
        stitched = [
            row for row in conceptual if row[EDGE_KEY_ATTRIBUTE] == row.get("stitched_from")
        ]
        assert (len(conceptual), len(stitched)) == (37, 13)
        assert sorted(row[":TYPE"] for row in stitched) == ["Pipe"] * 12 + ["reference"]
        assert all(row[EDGE_KEY_ATTRIBUTE].startswith("Nozzle") for row in stitched)
        into_the_pump = next(row for row in stitched if row[EDGE_KEY_ATTRIBUTE] == "Nozzle1")
        assert (into_the_pump[":END_ID"], into_the_pump["collapsed_node_id"]) == (
            "conceptual:CentrifugalPump1",
            "Pipe1",
        )
        # Still enough to tell every row from its parallels, which is what it is for.
        identities = [
            (row[":START_ID"], row[":END_ID"], row[EDGE_KEY_ATTRIBUTE]) for row in conceptual
        ]
        assert len(set(identities)) == len(identities)


class TestExportNeo4jCsvStrings:
    """Tests for the in-memory CSV string export."""

    def test_returns_neo4j_csv_export_dataclass(self, loaded_example_dexpi):
        """export_neo4j_csv_strings returns a Neo4jCsvExport dataclass."""
        result = export_neo4j_csv_strings(loaded_example_dexpi)
        assert isinstance(result, Neo4jCsvExport)

    def test_nodes_csv_is_non_empty_string(self, loaded_example_dexpi):
        """nodes_csv is a non-empty string."""
        result = export_neo4j_csv_strings(loaded_example_dexpi)
        assert isinstance(result.nodes_csv, str)
        assert len(result.nodes_csv) > 0

    def test_relationships_csv_is_non_empty_string(self, loaded_example_dexpi):
        """relationships_csv is a non-empty string."""
        result = export_neo4j_csv_strings(loaded_example_dexpi)
        assert isinstance(result.relationships_csv, str)
        assert len(result.relationships_csv) > 0

    def test_nodes_csv_has_neo4j_headers(self, loaded_example_dexpi):
        """nodes_csv contains :ID and :LABEL in the header line."""
        result = export_neo4j_csv_strings(loaded_example_dexpi)
        header_line = result.nodes_csv.split("\n")[0]
        assert ":ID" in header_line
        assert ":LABEL" in header_line

    def test_relationships_csv_has_neo4j_headers(self, loaded_example_dexpi):
        """relationships_csv contains :START_ID, :END_ID, :TYPE headers."""
        result = export_neo4j_csv_strings(loaded_example_dexpi)
        header_line = result.relationships_csv.split("\n")[0]
        assert ":START_ID" in header_line
        assert ":END_ID" in header_line
        assert ":TYPE" in header_line

    def test_csv_strings_match_file_export(self, loaded_example_dexpi, tmp_path):
        """File export writes the same content as in-memory CSV strings."""
        csv_export = export_neo4j_csv_strings(loaded_example_dexpi)
        paths = export_neo4j_csv(loaded_example_dexpi, tmp_path)

        file_nodes = paths["nodes"].read_text(encoding="utf-8")
        file_rels = paths["relationships"].read_text(encoding="utf-8")

        assert csv_export.nodes_csv == file_nodes
        assert csv_export.relationships_csv == file_rels

    def test_graph_level_parameter(self, loaded_example_dexpi):
        """Different graph levels produce different CSV output sizes."""
        complete = export_neo4j_csv_strings(loaded_example_dexpi, graph_level="complete")
        conceptual = export_neo4j_csv_strings(loaded_example_dexpi, graph_level="conceptual")
        assert len(conceptual.nodes_csv) < len(complete.nodes_csv)


class TestShapeUsageEmbedding:
    """Tests for embed_shape_usage / shape_usage_mode across the Neo4j entry points."""

    @staticmethod
    def _nodes_with_position(records: list[dict]) -> list[dict]:
        """Node records that carry both x and y attributes."""
        return [rec for rec in records if "x" in rec and "y" in rec]

    @staticmethod
    def _csv_headers(csv_text: str) -> list[str]:
        """Header field names of a CSV text payload."""
        return next(csv.reader(io.StringIO(csv_text)))

    def test_records_gain_position_attrs(self, loaded_example_dexpi):
        """embed_shape_usage=True adds x/y to node records that have graphical data."""
        plain = get_neo4j_records(loaded_example_dexpi)
        with_pos = get_neo4j_records(loaded_example_dexpi, embed_shape_usage=True)

        assert len(self._nodes_with_position(plain.nodes)) == 0
        assert len(self._nodes_with_position(with_pos.nodes)) > 0

    def test_default_is_unchanged(self, loaded_example_dexpi):
        """Omitting the flag matches an explicit embed_shape_usage=False."""
        default = get_neo4j_records(loaded_example_dexpi)
        explicit_off = get_neo4j_records(loaded_example_dexpi, embed_shape_usage=False)

        assert default.nodes == explicit_off.nodes
        assert default.relationships == explicit_off.relationships

    def test_shapeusage_mode_adds_extended_attrs(self, loaded_example_dexpi):
        """shape_usage_mode='shapeusage' embeds the full shape-usage attribute set."""
        records = get_neo4j_records(
            loaded_example_dexpi,
            embed_shape_usage=True,
            shape_usage_mode="shapeusage",
        )

        extended = [rec for rec in records.nodes if "rotation" in rec]
        assert len(extended) > 0
        for key in ("x", "y", "scale_x", "scale_y", "is_mirrored"):
            assert key in extended[0], f"missing {key!r} in shapeusage-mode record"

    def test_position_mode_omits_extended_attrs(self, loaded_example_dexpi):
        """shape_usage_mode='position' embeds only x/y, not the extended attributes."""
        records = get_neo4j_records(
            loaded_example_dexpi,
            embed_shape_usage=True,
            shape_usage_mode="position",
        )

        assert len(self._nodes_with_position(records.nodes)) > 0
        assert not any("rotation" in rec for rec in records.nodes)

    def test_combines_with_graph_level(self, loaded_example_dexpi):
        """Position data is embedded at abstraction levels other than 'complete'."""
        records = get_neo4j_records(
            loaded_example_dexpi,
            graph_level="conceptual",
            embed_shape_usage=True,
        )
        assert len(self._nodes_with_position(records.nodes)) > 0

    def test_positions_are_numeric(self, loaded_example_dexpi):
        """x/y arrive as numbers, not strings, so Neo4j gets numeric properties."""
        records = get_neo4j_records(loaded_example_dexpi, embed_shape_usage=True)
        positioned = self._nodes_with_position(records.nodes)

        assert len(positioned) > 0
        for rec in positioned:
            assert isinstance(rec["x"], (int, float)) and not isinstance(rec["x"], bool)
            assert isinstance(rec["y"], (int, float)) and not isinstance(rec["y"], bool)

    def test_csv_strings_forward_the_flags(self, loaded_example_dexpi):
        """export_neo4j_csv_strings gains x/y columns only when the flag is set."""
        plain = export_neo4j_csv_strings(loaded_example_dexpi)
        with_pos = export_neo4j_csv_strings(loaded_example_dexpi, embed_shape_usage=True)

        assert "x" not in self._csv_headers(plain.nodes_csv)
        assert {"x", "y"} <= set(self._csv_headers(with_pos.nodes_csv))

    def test_csv_file_forwards_the_flags(self, loaded_example_dexpi, tmp_path):
        """export_neo4j_csv writes x/y columns when the flag is set."""
        result = export_neo4j_csv(loaded_example_dexpi, tmp_path, embed_shape_usage=True)
        with open(result["nodes"], newline="", encoding="utf-8") as f:
            headers = csv.DictReader(f).fieldnames

        assert {"x", "y"} <= set(headers)

    def test_csv_positions_are_plain_numeric_text(self, loaded_example_dexpi):
        """Numeric record values serialise to their plain string form in the CSV."""
        records = get_neo4j_records(loaded_example_dexpi, embed_shape_usage=True)
        csv_export = export_neo4j_csv_strings(loaded_example_dexpi, embed_shape_usage=True)
        rows = {row[":ID"]: row for row in csv.DictReader(io.StringIO(csv_export.nodes_csv))}

        for rec in self._nodes_with_position(records.nodes):
            row = rows[rec[":ID"]]
            assert row["x"] == str(rec["x"])
            assert float(row["x"]) == rec["x"]
            assert float(row["y"]) == rec["y"]


class TestPhysicalQuantityColumns:
    """A PhysicalQuantity reaches Neo4j as a number plus a companion unit column."""

    @staticmethod
    def _pairs(record: dict) -> list[tuple[str, object, object]]:
        """Every ``(name, value, unit)`` triple carried by one record."""
        return [
            (key, value, record[f"{key}{UNIT_ATTRIBUTE_SUFFIX}"])
            for key, value in record.items()
            if f"{key}{UNIT_ATTRIBUTE_SUFFIX}" in record
        ]

    def test_quantity_values_are_numeric_records(self, loaded_example_dexpi):
        """Values arrive as numbers, so Neo4j gets numeric properties."""
        records = get_neo4j_records(loaded_example_dexpi)
        pairs = [pair for rec in records.nodes for pair in self._pairs(rec)]

        assert pairs, "expected the reference model to carry physical quantities"
        for name, value, _ in pairs:
            assert isinstance(value, (int, float)) and not isinstance(value, bool), (
                f"{name} is {type(value).__name__}"
            )

    def test_unit_column_travels_with_the_value(self, loaded_example_dexpi):
        """Both halves reach the record and the CSV header together."""
        records = get_neo4j_records(loaded_example_dexpi)
        headers = set(_build_fieldnames(records.nodes, [":ID", ":LABEL"]))

        assert headers >= REFERENCE_QUANTITY_ATTRIBUTES
        assert {f"{n}{UNIT_ATTRIBUTE_SUFFIX}" for n in REFERENCE_QUANTITY_ATTRIBUTES} <= headers

    def test_csv_quantity_is_plain_numeric_text(self, loaded_example_dexpi):
        """The numeric value serialises to its plain string form in the CSV."""
        records = get_neo4j_records(loaded_example_dexpi)
        csv_export = export_neo4j_csv_strings(loaded_example_dexpi)
        rows = {row[":ID"]: row for row in csv.DictReader(io.StringIO(csv_export.nodes_csv))}

        checked = 0
        for rec in records.nodes:
            for name, value, unit in self._pairs(rec):
                row = rows[rec[":ID"]]
                assert row[name] == str(value)
                assert float(row[name]) == value
                assert row[f"{name}{UNIT_ATTRIBUTE_SUFFIX}"] == unit
                checked += 1

        assert checked == 60, f"Expected 60 quantity pairs in the CSV, got {checked}"

    def test_quantity_pairs_survive_collapse(self, loaded_example_dexpi):
        """Abstraction keeps value and unit together and numeric.

        Quantities are node attributes; relationship records only acquire them
        incidentally, when a collapse folds a node into an edge. Node records must
        therefore carry pairs, while relationships are checked only where one is
        present.
        """
        records = get_neo4j_records(loaded_example_dexpi, graph_level="conceptual")

        node_pairs = [pair for rec in records.nodes for pair in self._pairs(rec)]
        assert node_pairs, "conceptual node records lost their quantities"

        rel_pairs = [pair for rec in records.relationships for pair in self._pairs(rec)]
        for name, value, unit in node_pairs + rel_pairs:
            assert isinstance(value, (int, float)) and not isinstance(value, bool), (
                f"{name} is {type(value).__name__}"
            )
            assert isinstance(unit, str) and unit, f"{name} has unit {unit!r}"


class TestGraphmlFileWrapsBytes:
    """Tests verifying that export_graphml delegates to export_graphml_bytes."""

    def test_graphml_bytes_returns_bytes_without_filesystem(self, loaded_example_dexpi):
        """export_graphml_bytes returns bytes without requiring filesystem access."""
        from pydexpi.exports.graphml_export import export_graphml_bytes

        result = export_graphml_bytes(loaded_example_dexpi)
        assert isinstance(result, bytes)
        assert len(result) > 0

    def test_graphml_file_writes_valid_content(self, loaded_example_dexpi, tmp_path):
        """export_graphml still writes a valid GraphML file."""
        import xml.etree.ElementTree as ET

        from pydexpi.exports.graphml_export import export_graphml

        out = tmp_path / "test.graphml"
        export_graphml(loaded_example_dexpi, out)
        assert out.exists()
        tree = ET.parse(out)
        assert tree.getroot() is not None

    def test_file_content_matches_bytes(self, loaded_example_dexpi, tmp_path):
        """File written by export_graphml matches export_graphml_bytes output."""
        from pydexpi.exports.graphml_export import export_graphml, export_graphml_bytes

        out = tmp_path / "test.graphml"
        export_graphml(loaded_example_dexpi, out)
        file_bytes = out.read_bytes()
        mem_bytes = export_graphml_bytes(loaded_example_dexpi)
        assert file_bytes == mem_bytes


class TestDisplayName:
    """Tests for the derived displayName property in Neo4j CSV output."""

    def test_nodes_csv_has_display_name_column(self, loaded_example_dexpi):
        """displayName is one of the leading columns of nodes.csv."""
        result = export_neo4j_csv_strings(loaded_example_dexpi)
        header_line = result.nodes_csv.split("\n")[0]
        assert header_line.startswith(":ID,:LABEL,displayName")

    def test_every_node_row_has_a_display_name(self, loaded_example_dexpi):
        """Every exported node row carries a non-empty displayName value."""
        result = export_neo4j_csv_strings(loaded_example_dexpi)
        reader = csv.DictReader(io.StringIO(result.nodes_csv))
        rows = list(reader)

        assert rows
        assert all(row["displayName"] for row in rows)

    @on_both_reference_pids
    def test_display_name_uses_type_specific_mapping(self, loaded_example_dexpi, reference_pid):
        """Node records carry the type-aware display name: the nozzle's is its class in words,
        ``Nozzle`` in DEXPI 2.0's reference P&ID and ``Process Nozzle`` in 2.0.1's."""
        records = get_neo4j_records(loaded_example_dexpi)
        # Keyed on sourceId, not :ID -- the latter is namespaced by graph level.
        by_id = {rec["sourceId"]: rec for rec in records.nodes}

        assert by_id["CentrifugalPump1"]["displayName"] == "Centrifugal Pump (P4711)"
        assert by_id["Nozzle1"]["displayName"] == f"{reference_pid.nozzle_caption('Nozzle1')} (N1)"

    def test_display_name_matches_graph_attribute(self, loaded_example_dexpi):
        """The CSV displayName matches the value on the NetworkX graph."""
        from pydexpi import get_graph

        graph = get_graph(loaded_example_dexpi, graph_level="complete")
        records = get_neo4j_records(loaded_example_dexpi, graph_level="complete")

        for rec in records.nodes:
            # sourceId is the raw DEXPI id, so it is what indexes the graph. The synthetic
            # provenance row has no networkx node, and is opt-in, so it is not here.
            assert rec["displayName"] == graph.nodes[rec["sourceId"]]["displayName"]


class TestIdNamespacing:
    """Node identity is namespaced by abstraction level, so levels can share a database."""

    @pytest.mark.parametrize("level", ["complete", "process", "conceptual"])
    def test_node_ids_are_namespaced(self, loaded_example_dexpi, level):
        """:ID is '<level>:<sourceId>' and sourceId keeps the raw DEXPI id."""
        records = get_neo4j_records(loaded_example_dexpi, graph_level=level)

        assert records.nodes
        for rec in records.nodes:
            assert rec[":ID"] == f"{level}:{rec['sourceId']}"

    @pytest.mark.parametrize("id_namespace", [None, "model-a"])
    def test_relationship_endpoints_are_namespaced(self, loaded_example_dexpi, id_namespace):
        """Both endpoints use the same scheme, or nothing would resolve to a node."""
        records = get_neo4j_records(
            loaded_example_dexpi, graph_level="process", id_namespace=id_namespace
        )
        node_ids = {rec[":ID"] for rec in records.nodes}

        assert records.relationships
        for rec in records.relationships:
            assert rec[":START_ID"] in node_ids
            assert rec[":END_ID"] in node_ids

    @pytest.mark.parametrize("id_namespace", [None, "model-a"])
    def test_levels_do_not_collide(self, loaded_example_dexpi, id_namespace):
        """The point of the scheme: all three levels can be loaded into one database."""
        ids = [
            rec[":ID"]
            for level in ("complete", "process", "conceptual")
            for rec in get_neo4j_records(
                loaded_example_dexpi, graph_level=level, id_namespace=id_namespace
            ).nodes
        ]

        assert len(ids) == len(set(ids))

    def test_source_id_joins_across_levels(self, loaded_example_dexpi):
        """The same object keeps one sourceId but gets a distinct :ID per level."""
        by_level = {
            level: {
                rec["sourceId"]: rec[":ID"]
                for rec in get_neo4j_records(loaded_example_dexpi, graph_level=level).nodes
            }
            for level in ("complete", "conceptual")
        }

        # Intersect rather than assume containment: build_complete_graph removes
        # ProcessModel while build_plant_conceptual_graph does not, so neither
        # level's id set is a subset of the other.
        shared = by_level["complete"].keys() & by_level["conceptual"].keys()
        assert shared, "no object survives both levels -- the join would be meaningless"
        for source_id in shared:
            assert by_level["complete"][source_id] == f"complete:{source_id}"
            assert by_level["conceptual"][source_id] == f"conceptual:{source_id}"
            assert by_level["complete"][source_id] != by_level["conceptual"][source_id]

    def test_ids_use_the_explicit_level_not_the_graph_attribute(self, loaded_example_dexpi):
        """Neo4j identity comes from the argument, never from graph stamping.

        This is what a `f"{level}:{id}" if level else id` fallback would break:
        an unstamped graph would silently emit bare ids and the collision would
        come back.
        """
        raw = _build_raw_graph(loaded_example_dexpi, False, "position")
        unstamped = build_level(raw, "process", stamp=False)
        assert "graph_level" not in unstamped.graph
        assert all("graph_level" not in d for _, d in unstamped.nodes(data=True))

        node_records = _collect_node_records(unstamped, "process")
        assert node_records
        for rec in node_records:
            assert rec[":ID"] == f"process:{rec['sourceId']}"
            assert rec[":ID"] != rec["sourceId"]

        node_ids = {rec[":ID"] for rec in node_records}
        for rec in _collect_relationship_records(unstamped, "process"):
            assert rec[":START_ID"] in node_ids
            assert rec[":END_ID"] in node_ids

    def test_graph_level_column_does_not_depend_on_stamping(self, loaded_example_dexpi):
        """The filter key comes from the argument too, not from the attributes.

        Identity and the filter key have to fail the same way: a CSV whose
        graph_level column silently disappears when the graph was built with
        stamp=False is just as broken as one whose :ID collides.
        """
        raw = _build_raw_graph(loaded_example_dexpi, False, "position")
        unstamped = build_level(raw, "process", stamp=False)

        node_records = _collect_node_records(unstamped, "process")
        rel_records = _collect_relationship_records(unstamped, "process")
        assert node_records and rel_records
        assert all(rec["graph_level"] == "process" for rec in node_records)
        assert all(rec["graph_level"] == "process" for rec in rel_records)

    def test_argument_wins_over_a_stale_stamp(self, loaded_example_dexpi):
        """A mismatched stamp on the graph never leaks into the export."""
        raw = _build_raw_graph(loaded_example_dexpi, False, "position")
        mislabelled = build_level(raw, "process", stamp=False)
        for _, attrs in mislabelled.nodes(data=True):
            attrs["graph_level"] = "conceptual"
        for _, _, attrs in mislabelled.edges(data=True):
            attrs["graph_level"] = "conceptual"

        assert all(
            rec["graph_level"] == "process" for rec in _collect_node_records(mislabelled, "process")
        )
        assert all(
            rec["graph_level"] == "process"
            for rec in _collect_relationship_records(mislabelled, "process")
        )


class TestModelIdNamespace:
    """A caller-supplied id_namespace separates independent models in one database."""

    @pytest.mark.parametrize("level", ["complete", "process", "conceptual"])
    def test_namespace_prefixes_every_id(self, loaded_example_dexpi, level):
        """:ID becomes '<id_namespace>:<level>:<sourceId>' on every node."""
        records = get_neo4j_records(loaded_example_dexpi, graph_level=level, id_namespace="model-a")

        assert records.nodes
        for rec in records.nodes:
            assert rec[":ID"] == f"model-a:{level}:{rec['sourceId']}"

    def test_two_model_instances_with_shared_source_ids(self, simple_dexpi_model_factory):
        """Two independently constructed models sharing an explicit DEXPI id.

        Without a namespace they collide -- documented single-model behaviour.
        With distinct namespaces their :ID sets are fully disjoint.
        """
        model_a = simple_dexpi_model_factory()
        model_b = simple_dexpi_model_factory()
        # An explicit, human-style shared id -- not UUID luck.
        model_a.conceptualModel.taggedPlantItems[0].id = "CentrifugalPump1"
        model_b.conceptualModel.taggedPlantItems[0].id = "CentrifugalPump1"

        plain_a = {rec[":ID"] for rec in get_neo4j_records(model_a, graph_level="process").nodes}
        plain_b = {rec[":ID"] for rec in get_neo4j_records(model_b, graph_level="process").nodes}
        assert "process:CentrifugalPump1" in plain_a
        assert plain_a & plain_b, "shared explicit ids must collide without a namespace"

        ns_a = {
            rec[":ID"]
            for rec in get_neo4j_records(
                model_a, graph_level="process", id_namespace="model-a"
            ).nodes
        }
        ns_b = {
            rec[":ID"]
            for rec in get_neo4j_records(
                model_b, graph_level="process", id_namespace="model-b"
            ).nodes
        }
        assert "model-a:process:CentrifugalPump1" in ns_a
        assert "model-b:process:CentrifugalPump1" in ns_b
        assert not (ns_a & ns_b)

    def test_same_inputs_produce_same_ids(self, loaded_example_dexpi):
        """Same namespace + level + sourceId -> same :ID, deterministically.

        The exporter does not invent versioning; distinguishing model versions
        is the caller's job, via distinct namespaces.
        """
        first = {
            rec[":ID"]
            for rec in get_neo4j_records(
                loaded_example_dexpi, graph_level="process", id_namespace="model-a"
            ).nodes
        }
        second = {
            rec[":ID"]
            for rec in get_neo4j_records(
                loaded_example_dexpi, graph_level="process", id_namespace="model-a"
            ).nodes
        }

        assert first == second

    def test_source_id_joins_within_namespace(self, loaded_example_dexpi):
        """sourceId stays raw, so cross-level joins inside one namespace still work."""
        by_level = {
            level: {
                rec["sourceId"]: rec[":ID"]
                for rec in get_neo4j_records(
                    loaded_example_dexpi, graph_level=level, id_namespace="model-a"
                ).nodes
            }
            for level in ("complete", "conceptual")
        }

        # Intersect, don't assume containment (ProcessModel survives conceptual only).
        shared = by_level["complete"].keys() & by_level["conceptual"].keys()
        assert shared
        for source_id in shared:
            assert by_level["complete"][source_id] == f"model-a:complete:{source_id}"
            assert by_level["conceptual"][source_id] == f"model-a:conceptual:{source_id}"

    def test_id_namespace_property_only_when_provided(self, loaded_example_dexpi):
        """The property and its CSV column exist exactly when a namespace was given."""
        with_ns = get_neo4j_records(
            loaded_example_dexpi, graph_level="process", id_namespace="model-a"
        )
        assert all(rec["id_namespace"] == "model-a" for rec in with_ns.nodes)
        assert all(rec["id_namespace"] == "model-a" for rec in with_ns.relationships)

        without = get_neo4j_records(loaded_example_dexpi, graph_level="process")
        assert all("id_namespace" not in rec for rec in without.nodes)
        assert all("id_namespace" not in rec for rec in without.relationships)

        csv_with = export_neo4j_csv_strings(
            loaded_example_dexpi, graph_level="process", id_namespace="model-a"
        )
        assert csv_with.nodes_csv.split("\n")[0].startswith(
            ":ID,:LABEL,displayName,graph_level,sourceId,id_namespace"
        )
        csv_without = export_neo4j_csv_strings(loaded_example_dexpi, graph_level="process")
        assert "id_namespace" not in csv_without.nodes_csv.split("\n")[0]
        assert "id_namespace" not in csv_without.relationships_csv.split("\n")[0]

    def test_namespace_independent_of_stamping(self, loaded_example_dexpi):
        """Neo4j identity uses the explicit arguments, never graph attributes."""
        raw = _build_raw_graph(loaded_example_dexpi, False, "position")
        unstamped = build_level(raw, "process", stamp=False)

        node_records = _collect_node_records(unstamped, "process", "model-a")
        assert node_records
        for rec in node_records:
            assert rec[":ID"] == f"model-a:process:{rec['sourceId']}"

        node_ids = {rec[":ID"] for rec in node_records}
        for rec in _collect_relationship_records(unstamped, "process", "model-a"):
            assert rec[":START_ID"] in node_ids
            assert rec[":END_ID"] in node_ids

    def test_argument_wins_over_a_stale_namespace_attribute(self, loaded_example_dexpi):
        """A stray id_namespace graph attribute never leaks into the export."""
        raw = _build_raw_graph(loaded_example_dexpi, False, "position")
        tainted = build_level(raw, "process", stamp=False)
        for _, attrs in tainted.nodes(data=True):
            attrs["id_namespace"] = "stale-value"

        records = _collect_node_records(tainted, "process", "model-a")
        assert all(rec["id_namespace"] == "model-a" for rec in records)

        untainted_records = _collect_node_records(tainted, "process")
        assert all("id_namespace" not in rec for rec in untainted_records)


class TestIdNamespaceValidation:
    """':' is the composite separator; nothing may corrupt or ambiguate the :ID."""

    def test_none_is_accepted(self, loaded_example_dexpi):
        """None means 'no model namespace' and is the default."""
        records = get_neo4j_records(loaded_example_dexpi, id_namespace=None)
        assert records.nodes

    def test_empty_string_is_rejected(self, loaded_example_dexpi):
        with pytest.raises(ValueError, match="empty or whitespace-only"):
            get_neo4j_records(loaded_example_dexpi, id_namespace="")

    def test_whitespace_only_is_rejected(self, loaded_example_dexpi):
        with pytest.raises(ValueError, match="empty or whitespace-only"):
            get_neo4j_records(loaded_example_dexpi, id_namespace="   ")

    def test_padded_namespace_is_rejected_not_stripped(self, loaded_example_dexpi):
        """Silent stripping could merge two namespaces the caller kept apart."""
        with pytest.raises(ValueError, match="leading or trailing whitespace"):
            get_neo4j_records(loaded_example_dexpi, id_namespace=" model-a ")

    def test_colon_in_namespace_is_rejected(self, loaded_example_dexpi):
        with pytest.raises(ValueError, match="reserved"):
            get_neo4j_records(loaded_example_dexpi, id_namespace="a:b")

    def test_non_string_namespace_is_rejected(self, loaded_example_dexpi):
        with pytest.raises(TypeError, match="must be a string or None"):
            get_neo4j_records(loaded_example_dexpi, id_namespace=123)

    def test_colon_in_node_id_is_rejected(self):
        """A DEXPI id containing ':' would ambiguate the composite across exports.

        Example: level='process' + id='complete:pump1' composes to the same :ID
        as namespace='process' + level='complete' + id='pump1'.
        """
        graph = nx.MultiDiGraph()
        graph.add_node("bad:id", label="Tank")

        with pytest.raises(ValueError, match="reserved"):
            _collect_node_records(graph, "process")

    def test_colon_in_model_object_id_is_rejected_end_to_end(self, loaded_example_dexpi):
        """The guard fires through the public API, naming the offending id."""
        loaded_example_dexpi.conceptualModel.taggedPlantItems[0].id = "colon:id"

        with pytest.raises(ValueError, match="colon:id"):
            get_neo4j_records(loaded_example_dexpi, graph_level="complete")


class TestGraphLevelProperty:
    """The level travels as a filterable property on every row."""

    @pytest.mark.parametrize("level", ["complete", "process", "conceptual"])
    def test_graph_level_on_every_record(self, loaded_example_dexpi, level):
        """MATCH (n {graph_level: '...'}) has to work for nodes and relationships."""
        records = get_neo4j_records(loaded_example_dexpi, graph_level=level)

        assert all(rec["graph_level"] == level for rec in records.nodes)
        assert all(rec["graph_level"] == level for rec in records.relationships)

    def test_graph_level_is_a_csv_column(self, loaded_example_dexpi):
        """Both CSVs expose graph_level as a column, not just as record data."""
        csv_export = export_neo4j_csv_strings(loaded_example_dexpi, graph_level="process")

        node_rows = list(csv.DictReader(io.StringIO(csv_export.nodes_csv)))
        rel_rows = list(csv.DictReader(io.StringIO(csv_export.relationships_csv)))

        assert node_rows and rel_rows
        assert all(row["graph_level"] == "process" for row in node_rows)
        assert all(row["graph_level"] == "process" for row in rel_rows)

    def test_node_header_column_order(self, loaded_example_dexpi):
        """graph_level and sourceId are appended after the established columns."""
        csv_export = export_neo4j_csv_strings(loaded_example_dexpi)
        header_line = csv_export.nodes_csv.split("\n")[0]

        assert header_line.startswith(":ID,:LABEL,displayName,graph_level,sourceId")

    def test_provenance_is_not_exported_by_default(self, loaded_example_dexpi):
        """Neo4j has no graph object, so `graph.graph` has nowhere to go unless asked for.

        Was `test_provenance_is_not_exported` and pinned the feature's absence; it now pins that the
        feature is opt-in, so an existing import's row set is unchanged.
        """
        records = get_neo4j_records(loaded_example_dexpi)

        assert all("projectName" not in rec for rec in records.nodes)
        assert all(rec[":LABEL"] != GRAPH_METADATA_LABEL for rec in records.nodes)


class TestGraphMetadataNode:
    """Provenance reaches Neo4j as one synthetic node, on request.

    Rejected alternative, recorded in the issue: stamping ~25 constant provenance fields onto every
    row -- 212 node rows x 3 levels for the reference model alone.
    """

    def test_one_extra_row_carries_the_provenance(self, loaded_example_dexpi):
        plain = get_neo4j_records(loaded_example_dexpi, graph_level="conceptual")
        with_metadata = get_neo4j_records(
            loaded_example_dexpi, graph_level="conceptual", create_graph_metadata_node=True
        )

        assert len(with_metadata.nodes) == len(plain.nodes) + 1
        (row,) = [r for r in with_metadata.nodes if r[":LABEL"] == GRAPH_METADATA_LABEL]
        assert row["projectName"] == "a project"
        assert row["drawingNumber"] == "123/A93"
        assert row["revisionNumber"] == "R2.2"

    def test_every_provenance_field_is_carried(self, loaded_example_dexpi):
        """The row copies `graph.graph` wholesale, so pin that promise against the extractor
        itself -- a field added to `get_model_provenance` later must reach Neo4j too."""
        provenance = get_model_provenance(loaded_example_dexpi)
        records = get_neo4j_records(
            loaded_example_dexpi, graph_level="conceptual", create_graph_metadata_node=True
        )

        (row,) = [r for r in records.nodes if r[":LABEL"] == GRAPH_METADATA_LABEL]
        assert len(provenance) > 3
        assert {key: row.get(key) for key in provenance} == provenance
        assert row[GENERATOR_KEY]

    def test_it_is_a_node_like_any_other_where_that_matters(self, loaded_example_dexpi):
        """`graph_level`, the composite `:ID` and a caption, so the level filter reaches it and
        `test_every_node_row_has_a_display_name` stays true."""
        records = get_neo4j_records(
            loaded_example_dexpi, graph_level="process", create_graph_metadata_node=True
        )

        (row,) = [r for r in records.nodes if r[":LABEL"] == GRAPH_METADATA_LABEL]
        assert row[":ID"] == "process:_DexpiGraph"
        assert row["sourceId"] == GRAPH_METADATA_LABEL
        assert row["graph_level"] == "process"
        assert row["displayName"]
        assert all(rec["displayName"] for rec in records.nodes)

    def test_the_row_does_not_collide_across_levels(self, loaded_example_dexpi):
        """A constant `:ID` would collide the moment two levels were loaded into one database --
        the very thing the level namespacing exists to prevent."""
        ids = set()
        for level in ("complete", "process", "conceptual"):
            records = get_neo4j_records(
                loaded_example_dexpi, graph_level=level, create_graph_metadata_node=True
            )
            ids |= {r[":ID"] for r in records.nodes}

        assert "complete:_DexpiGraph" in ids
        assert "process:_DexpiGraph" in ids
        assert "conceptual:_DexpiGraph" in ids

    def test_it_carries_the_namespace_it_describes(self, loaded_example_dexpi):
        records = get_neo4j_records(
            loaded_example_dexpi,
            graph_level="conceptual",
            id_namespace="model-a",
            create_graph_metadata_node=True,
        )

        (row,) = [r for r in records.nodes if r[":LABEL"] == GRAPH_METADATA_LABEL]
        assert row[":ID"] == "model-a:conceptual:_DexpiGraph"
        assert row["id_namespace"] == "model-a"

    def test_an_object_already_using_that_id_is_refused(self, loaded_example_dexpi):
        """DEXPI ids are arbitrary strings, so a real object *can* be called `_DexpiGraph`.
        Emitting two rows with the same `:ID` would corrupt the import and overwriting one would
        lose an object, so the export refuses instead of guessing."""
        model = loaded_example_dexpi
        model.conceptualModel.taggedPlantItems[0].id = GRAPH_METADATA_LABEL

        with pytest.raises(ValueError, match="_DexpiGraph"):
            get_neo4j_records(model, graph_level="conceptual", create_graph_metadata_node=True)

        # ... and without the flag the same model exports as it always did.
        assert get_neo4j_records(model, graph_level="conceptual").nodes

    def test_it_reaches_the_csv(self, loaded_example_dexpi):
        export = export_neo4j_csv_strings(
            loaded_example_dexpi, graph_level="conceptual", create_graph_metadata_node=True
        )

        rows = list(csv.DictReader(io.StringIO(export.nodes_csv)))
        (row,) = [r for r in rows if r[":LABEL"] == GRAPH_METADATA_LABEL]
        assert row["projectName"] == "a project"
