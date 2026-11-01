"""The MCP server's extension seam, and what the server offers alone
(pydexpi.mcp_server.extensions). What an installed extension adds is tested with it."""

from __future__ import annotations

import logging
from importlib import metadata

import pytest

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)

from pydexpi.mcp_server import extensions
from pydexpi.mcp_server.access import FileAccess
from pydexpi.mcp_server.server import create_server
from pydexpi.mcp_server.tools.discovery import DESCRIBE_ITEM_PASSAGES

#: Every tool of the core server, in the order ``tools/list`` gives them.
CORE_TOOL_ORDER = [
    "load_dexpi_xml",
    "load_dexpi_json",
    "load_dexpi_xml_file",
    "list_loaded_models",
    "set_active_model",
    "unload_model",
    "clear_models",
    "get_model_summary",
    "find_by_tag",
    "get_by_tag",
    "get_by_id",
    "find_all",
    "find_connections",
    "find_paths",
    "find_on_sheet",
    "find_graphics_for",
    "describe_segment",
    "describe_item",
    "describe_run",
    "export_svg",
    "export_graphml",
    "export_llm_context",
    "build_chat_context",
    "export_tables",
    "export_neo4j_csv",
    "export_xml",
    "export_json",
    "save_model",
    "hash_model",
    "compare_models",
    "get_graph_stats",
    "get_graph_nodes",
    "get_graph_edges",
    "get_equipment_list",
    "get_line_list",
    "get_instrument_list",
    "get_piping_component_list",
    "get_complete_piping_inventory",
    "get_nozzle_list",
    "get_piping_connection_list",
    "get_instrument_relationship_list",
    "list_dexpi_classes",
    "describe_dexpi_class",
]


def _tools(mcp) -> dict:
    return {tool.name: tool.fn for tool in mcp._tool_manager._tools.values()}


class TestTheCoreAlone:
    def test_has_only_its_own_tools_and_no_prompt(self):
        mcp, _ = create_server(FileAccess.unrestricted(), extensions=())
        tools = set(_tools(mcp))
        assert tools == set(CORE_TOOL_ORDER)
        assert {"load_dexpi_xml_file", "describe_item", "export_json"} <= tools
        assert mcp._prompt_manager.list_prompts() == []

    def test_describe_item_documents_only_the_passages_registered(self):
        """A passage no extension registered is not in the description; one registered is."""
        kind = next(iter(DESCRIBE_ITEM_PASSAGES))
        passage = "- `marker_field_of_this_test`: documented by a registered passage.\n"

        def describe(mcp, sessions, file_access):
            extensions.register_item_fields(mcp, kind, lambda *arguments: {}, passage)

        core = create_server(extensions=())[0]._tool_manager.get_tool("describe_item")
        extended = create_server(extensions=[describe])[0]._tool_manager.get_tool("describe_item")
        assert "marker_field_of_this_test" not in core.description
        assert "marker_field_of_this_test" in extended.description


class TestTheArrangement:
    def test_the_core_lists_its_own_tools_in_the_same_order(self):
        mcp, _ = create_server(extensions=())
        assert [tool.name for tool in mcp._tool_manager.list_tools()] == CORE_TOOL_ORDER

    def test_a_placement_after_a_missing_tool_raises(self):
        def place(mcp, sessions, file_access):
            extensions.place_tools_after(mcp, "no_such_tool", ["describe_item"])

        with pytest.raises(ValueError, match="no_such_tool"):
            create_server(extensions=[place])

    def test_a_passage_the_description_does_not_hold_raises(self):
        with pytest.raises(ValueError, match="exactly once"):
            extensions._replace_passage("Some text.\n", "Other text.\n", "New text.\n")

    def test_a_place_is_described_once(self):
        fields = extensions.ItemFields()
        fields.register("signal_port", dict, "One.\n")
        with pytest.raises(ValueError, match="already described"):
            fields.register("signal_port", dict, "Two.\n")


class TestDiscovery:
    def test_an_explicit_sequence_is_used_as_given(self):
        calls = []
        create_server(extensions=[lambda *arguments: calls.append(arguments)])
        assert len(calls) == 1

    def test_a_broken_entry_point_is_skipped_with_a_warning(self, monkeypatch, caplog):
        good = metadata.EntryPoint("b_good", "json:dumps", extensions.ENTRY_POINT_GROUP)
        broken = metadata.EntryPoint(
            "a_broken", "pydexpi_no_such_module:register", extensions.ENTRY_POINT_GROUP
        )
        monkeypatch.setattr(extensions.metadata, "entry_points", lambda group: [good, broken])
        with caplog.at_level(logging.WARNING, logger=extensions.__name__):
            found = extensions.discover_extensions()
        assert [extension.__module__ for extension in found] == ["json"]
        (record,) = caplog.records
        assert record.levelno == logging.WARNING
        assert "a_broken" in record.getMessage()

    def test_discovery_is_ordered_by_name(self, monkeypatch):
        points = [
            metadata.EntryPoint(name, f"{module}:{attribute}", extensions.ENTRY_POINT_GROUP)
            for name, module, attribute in (
                ("z", "json", "dumps"),
                ("a", "json", "loads"),
            )
        ]
        monkeypatch.setattr(extensions.metadata, "entry_points", lambda group: points)
        assert [f.__name__ for f in extensions.discover_extensions()] == ["loads", "dumps"]

    def test_a_server_built_with_nothing_discovered_is_the_core(self, monkeypatch):
        monkeypatch.setattr("pydexpi.mcp_server.server.discover_extensions", list)
        mcp, _ = create_server()
        assert set(_tools(mcp)) == set(CORE_TOOL_ORDER)

    def test_an_unknown_kind_of_field_is_refused(self):
        with pytest.raises(ValueError, match="Unknown kind"):
            extensions.ItemFields().register("nozzle", dict)
