"""The MCP server's contract with its client: responses, error codes and session rules.

These pin behaviour an agent relies on across tools -- which model a call acts on, which error
code a bad argument gets, what a load reports -- rather than any one tool's output.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)

from pydexpi.mcp_server.access import FileAccess
from pydexpi.mcp_server.server import create_server

PROCESS_MODEL = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "dexpi_process_examples"
    / "Tennessee Eastman - Semantum export"
    / "TennesseeEastman-vpd-enriched-corrected.xml"
)
CO2_MODEL = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "dexpi_process_examples"
    / "CO2 sequestration plant - Oslo"
    / "CO2TerminalExample.xml"
)


def _tools(mcp):
    return {tool.name: tool.fn for tool in mcp._tool_manager._tools.values()}


def _call(mcp, name: str, **kwargs):
    result = _tools(mcp)[name](**kwargs)
    try:
        return json.loads(result)
    except (json.JSONDecodeError, TypeError):
        return result


@pytest.fixture()
def server(reference_xml_path):
    """A server with the reference P&ID loaded, without the GraphML payload."""
    mcp, state = create_server(FileAccess.unrestricted())
    loaded = _call(mcp, "load_dexpi_xml_file", path=str(reference_xml_path), include_graphml=False)
    return mcp, state, loaded["model_id"]


class TestLoading:
    def test_process_model_loads_and_summarises(self):
        """A ProcessModel has none of a PlantModel's lists; loading it must not crash."""
        mcp, _ = create_server(FileAccess.unrestricted())
        loaded = _call(
            mcp,
            "load_dexpi_xml_file",
            path=str(PROCESS_MODEL),
            strict=False,
            include_graphml=False,
        )
        assert "error" not in loaded
        assert loaded["conceptual_model_type"] == "ProcessModel"
        assert loaded["equipment_count"] == 0
        assert _call(mcp, "get_model_summary")["conceptual_model_type"] == "ProcessModel"

    def test_strict_false_keeps_what_strict_drops(self):
        """Real process exports omit the mandatory Identifier; strict=False keeps those objects."""
        mcp, _ = create_server(FileAccess.unrestricted())
        strict = _call(mcp, "load_dexpi_xml_file", path=str(CO2_MODEL), include_graphml=False)
        lenient_co2 = _call(
            mcp, "load_dexpi_xml_file", path=str(CO2_MODEL), strict=False, include_graphml=False
        )
        assert lenient_co2["total_objects"] > 2 * strict["total_objects"]
        # The loss is reported, not silent.
        assert strict["loading_issues"]["counts"]["error"] > 0
        assert strict["loading_issues"]["messages"]
        assert len(strict["loading_issues"]["messages"]) <= 20

        lenient = _call(
            mcp,
            "load_dexpi_xml_file",
            path=str(PROCESS_MODEL),
            strict=False,
            include_graphml=False,
        )
        # Every flow is counted, the energy flow a stream count would miss included.
        assert {
            key: lenient[key]
            for key in (
                "process_step_count",
                "process_connection_count",
                "stream_count",
                "energy_flow_count",
                "information_flow_count",
            )
        } == {
            "process_step_count": 40,
            "process_connection_count": 43,
            "stream_count": 42,
            "energy_flow_count": 1,
            "information_flow_count": 0,
        }

    def test_a_dexpi_2_0_file_strict_loading_refuses_says_why(self):
        """Tennessee Eastman's ten orphan Compositions have no 2.0.1 owner: strict refuses it.

        The refusal is its own error code, with every orphan in the details; the lenient load
        reports each as an issue carrying the orphan's XML.
        """
        mcp, state = create_server(FileAccess.unrestricted())
        refused = _call(mcp, "load_dexpi_xml_file", path=str(PROCESS_MODEL), include_graphml=False)

        assert refused["error_code"] == "conversion_refused"
        assert all(f"'Composition{n}'" in refused["details"] for n in range(2, 12))
        assert state.list_models() == []

        lenient = _call(
            mcp, "load_dexpi_xml_file", path=str(PROCESS_MODEL), strict=False, include_graphml=False
        )
        carrying = [m for m in lenient["loading_issues"]["messages"] if "content" in m]
        assert len(carrying) == 10
        assert all(m["level"] == "error" for m in carrying)

    def test_json_strict_false_reads_back_a_lenient_model(self, tmp_path):
        """JSON keeps the omitted Identifier omitted, so reading it back needs strict=False too."""
        from pydexpi.loaders.json_serializer import JsonSerializer
        from pydexpi.loaders.public import load_xml_file

        model = load_xml_file(PROCESS_MODEL, strict=False)
        content = JsonSerializer().export_to_bytes(model).decode("utf-8")
        mcp, _ = create_server(FileAccess.unrestricted())
        strict = _call(mcp, "load_dexpi_json", json_content=content, include_graphml=False)
        lenient = _call(
            mcp, "load_dexpi_json", json_content=content, strict=False, include_graphml=False
        )
        assert lenient["total_objects"] > 2 * strict["total_objects"]
        assert lenient["process_connection_count"] == 43
        assert strict["loading_issues"]["counts"]["error"] > 0

    def test_clean_load_reports_no_issues(self, reference_xml_path):
        mcp, _ = create_server(FileAccess.unrestricted())
        loaded = _call(
            mcp, "load_dexpi_xml_file", path=str(reference_xml_path), include_graphml=False
        )
        assert loaded["loading_issues"] == {"counts": {}, "messages": []}

    def test_graphml_is_included_by_default_and_optional(self, reference_xml_path):
        mcp, _ = create_server(FileAccess.unrestricted())
        with_graphml = _call(mcp, "load_dexpi_xml_file", path=str(reference_xml_path))
        without = _call(
            mcp, "load_dexpi_xml_file", path=str(reference_xml_path), include_graphml=False
        )
        assert with_graphml["graphml_context"].startswith("<?xml")
        assert "graphml_context" not in without

    def test_home_directory_is_expanded(self, tmp_path, monkeypatch, reference_xml_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        (tmp_path / "pid.xml").write_bytes(reference_xml_path.read_bytes())
        mcp, _ = create_server(FileAccess.unrestricted())
        loaded = _call(mcp, "load_dexpi_xml_file", path="~/pid.xml", include_graphml=False)
        assert loaded["equipment_count"] == 5


class TestActiveModel:
    def test_the_newest_model_is_active(self, server, reference_xml_path):
        mcp, _, first = server
        second = _call(
            mcp, "load_dexpi_xml_file", path=str(reference_xml_path), include_graphml=False
        )["model_id"]
        active = [m["model_id"] for m in _call(mcp, "list_loaded_models") if m["is_active"]]
        assert active == [second]
        assert first != second

    def test_unloading_the_active_model_activates_the_newest_remaining(
        self, server, reference_xml_path
    ):
        mcp, _, first = server
        second, third = (
            _call(mcp, "load_dexpi_xml_file", path=str(reference_xml_path), include_graphml=False)[
                "model_id"
            ]
            for _ in range(2)
        )
        _call(mcp, "unload_model", model_id=third)
        active = [m["model_id"] for m in _call(mcp, "list_loaded_models") if m["is_active"]]
        assert active == [second]
        assert first not in active

    def test_empty_model_id_is_not_the_active_model(self, server):
        mcp, _, _ = server
        result = _call(mcp, "get_model_summary", model_id="")
        assert result["error_code"] == "model_not_found"


class TestErrorCodes:
    @pytest.mark.parametrize(
        ("tool", "kwargs"),
        [
            ("find_all", {"offset": -1}),
            ("find_all", {"limit": -1}),
            ("get_graph_nodes", {"offset": -3}),
            ("get_graph_edges", {"limit": -1}),
            ("get_equipment_list", {"limit": -1}),
            ("get_line_list", {"offset": -1}),
            ("get_instrument_list", {"offset": -1}),
            ("get_piping_component_list", {"limit": -2}),
            ("get_complete_piping_inventory", {"offset": -1}),
            ("list_dexpi_classes", {"offset": -1}),
            ("export_tables", {"limit": -1}),
        ],
    )
    def test_negative_paging_is_invalid(self, server, tool, kwargs):
        mcp, _, _ = server
        assert _call(mcp, tool, **kwargs)["error_code"] == "invalid_parameter"

    @pytest.mark.parametrize(
        ("tool", "kwargs"),
        [
            ("find_connections", {"ref": "PV4712.02"}),
            ("find_paths", {"source": "PV4712.02", "target": "P4711"}),
            ("find_graphics_for", {"ref": "PV4712.02"}),
            ("get_by_tag", {"tag": "PV4712.02"}),
        ],
    )
    def test_an_ambiguous_reference_is_reported_as_such(self, server, tool, kwargs):
        mcp, _, _ = server
        assert _call(mcp, tool, **kwargs)["error_code"] == "ambiguous_tag"

    def test_an_unknown_class_is_invalid(self, server):
        mcp, _, _ = server
        assert _call(mcp, "find_all", type="NotAClass")["error_code"] == "invalid_parameter"

    @pytest.mark.parametrize("max_chars", [-10, 0, 5, 15])
    def test_max_chars_below_the_marker_is_invalid(self, server, max_chars):
        mcp, _, _ = server
        result = _call(mcp, "build_chat_context", max_chars=max_chars)
        assert result["error_code"] == "invalid_parameter"

    @pytest.mark.parametrize("max_chars", [16, 40, 200])
    def test_max_chars_is_a_hard_limit(self, server, max_chars):
        mcp, _, _ = server
        text = _call(mcp, "build_chat_context", context_mode="detailed", max_chars=max_chars)
        assert isinstance(text, str)
        assert len(text) == max_chars
        assert text.endswith("[truncated]")


class TestObjectSummaries:
    def test_summaries_carry_tag_and_display_name(self, server):
        mcp, _, _ = server
        pump = _call(mcp, "get_by_tag", tag="P4711")
        assert pump == {
            "id": "CentrifugalPump1",
            "type": "CentrifugalPump",
            "display_name": "Centrifugal Pump (P4711)",
            "tag": "P4711",
        }

    def test_tags_other_than_tag_name_are_reported(self, server):
        """Segments are tagged by ``segmentNumber``, not ``tagName``; get_tag resolves both."""
        mcp, _, _ = server
        segments = _call(mcp, "find_all", type="PipingNetworkSegment", limit=1)["items"]
        assert segments[0]["tag"] == "S1"

    def test_find_all_includes_subclasses(self, server):
        mcp, _, _ = server
        equipment = _call(mcp, "find_all", type="ProcessEquipment")
        assert {"CentrifugalPump", "PlateHeatExchanger"} <= {i["type"] for i in equipment["items"]}

    def test_graph_nodes_carry_type_and_display_name(self, server):
        mcp, _, _ = server
        nodes = _call(mcp, "get_graph_nodes", limit=500)["items"]
        assert all(node["type"] for node in nodes)
        pump = next(node for node in nodes if node["id"] == "CentrifugalPump1")
        assert pump["type"] == "CentrifugalPump"
        assert "P4711" in pump["display_name"]


class TestQuerySuccessPaths:
    def test_find_connections(self, server):
        mcp, _, _ = server
        result = _call(mcp, "find_connections", ref="P4711")
        assert result["source"]["tag"] == "P4711"
        assert "Nozzle1" in {n["id"] for n in result["neighbors"]}

    def test_find_paths(self, server):
        mcp, _, _ = server
        result = _call(mcp, "find_paths", source="P4711", target="H1007", max_paths=1)
        (path,) = result["paths"]
        assert path[0]["tag"] == "P4711"
        assert path[-1]["tag"] == "H1007"

    def test_find_graphics_for(self, server):
        mcp, _, _ = server
        groups = _call(mcp, "find_graphics_for", ref="P4711")
        assert [g["type"] for g in groups] == ["RepresentationGroup"]

    def test_find_on_sheet(self, server):
        mcp, _, _ = server
        assert len(_call(mcp, "find_on_sheet", sheet_name="DEXPI Example C01")) > 100


class TestExports:
    def test_export_svg(self, server):
        mcp, _, _ = server
        svg = _call(mcp, "export_svg")
        assert svg.startswith("<?xml") and "<svg" in svg

    def test_export_json_reloads(self, server):
        mcp, _, _ = server
        exported = _tools(mcp)["export_json"]()  # the document itself, not decoded
        reloaded = _call(mcp, "load_dexpi_json", json_content=exported, include_graphml=False)
        assert reloaded["equipment_count"] == 5

    def test_hash_is_a_stable_digest(self, server):
        mcp, _, model_id = server
        first = _call(mcp, "hash_model", model_id=model_id)["hash"]
        assert len(first) == 64
        assert _call(mcp, "hash_model", model_id=model_id)["hash"] == first

    def test_json_round_trip_is_equal_and_keeps_the_digest(self, server):
        """A JSON export keeps every id, so its reload is the same model."""
        mcp, _, model_id = server
        exported = _tools(mcp)["export_json"](model_id=model_id)
        reloaded = _call(mcp, "load_dexpi_json", json_content=exported, include_graphml=False)
        assert _call(
            mcp, "compare_models", model_id_a=model_id, model_id_b=reloaded["model_id"]
        ) == {"equal": True}

    def test_two_xml_loads_differ(self, server, reference_xml_path):
        """Documented: unidentified objects get fresh ids on every XML load."""
        mcp, _, model_id = server
        again = _call(
            mcp, "load_dexpi_xml_file", path=str(reference_xml_path), include_graphml=False
        )["model_id"]
        assert _call(mcp, "compare_models", model_id_a=model_id, model_id_b=again) == {
            "equal": False
        }
        assert _call(mcp, "hash_model", model_id=model_id) != _call(
            mcp, "hash_model", model_id=again
        )


class TestResources:
    def _template(self, mcp, uri):
        return mcp._resource_manager._templates[uri].fn

    def test_model_list(self, server):
        mcp, _, model_id = server
        models = json.loads(mcp._resource_manager._resources["dexpi://models"].fn())
        assert [m["model_id"] for m in models] == [model_id]

    @pytest.mark.parametrize(
        ("uri", "check"),
        [
            ("dexpi://models/{model_id}/summary", lambda r: json.loads(r)["equipment_count"] == 5),
            ("dexpi://models/{model_id}/equipment", lambda r: len(json.loads(r)) == 5),
            ("dexpi://models/{model_id}/lines", lambda r: isinstance(json.loads(r), list)),
            ("dexpi://models/{model_id}/instruments", lambda r: isinstance(json.loads(r), list)),
            ("dexpi://models/{model_id}/llm-context", lambda r: "P4711" in r),
        ],
    )
    def test_model_resources(self, server, uri, check):
        mcp, _, model_id = server
        assert check(self._template(mcp, uri)(model_id=model_id))

    def test_unknown_model_is_an_error_envelope(self, server):
        mcp, _, _ = server
        result = json.loads(
            self._template(mcp, "dexpi://models/{model_id}/equipment")(model_id="x")
        )
        assert result["error_code"] == "model_not_found"
