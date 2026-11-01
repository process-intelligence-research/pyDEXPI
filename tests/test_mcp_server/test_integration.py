"""Integration tests — server creation and tool registry."""

from __future__ import annotations

import re
import subprocess
import sys

import pytest

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)

from pydexpi.mcp_server import server
from pydexpi.mcp_server.access import FileAccess
from pydexpi.mcp_server.server import create_server


class TestOptionalExtra:
    def test_importing_the_server_module_builds_no_server(self):
        """``create_server`` is a factory; only ``main`` builds a server to run."""
        assert not hasattr(server, "_server")
        assert not hasattr(server, "_state")

    def test_library_imports_do_not_pull_in_the_sdk(self):
        """The ``mcp`` SDK is imported only inside ``pydexpi.mcp_server``.

        Run out of process: this process has already imported ``mcp``.
        """
        code = (
            "import sys, pydexpi, pydexpi.exports, pydexpi.query; "
            "assert 'mcp' not in sys.modules, sorted(m for m in sys.modules if 'mcp' in m)"
        )
        subprocess.run([sys.executable, "-c", code], check=True)


class TestServerCreation:
    def test_server_creates(self):
        mcp, state = create_server(FileAccess.unrestricted())
        assert mcp is not None
        assert state is not None

    def test_tools_registered(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        tool_names = {t.name for t in mcp._tool_manager._tools.values()}

        # Loading tools
        assert "load_dexpi_xml" in tool_names
        assert "load_dexpi_json" in tool_names
        assert "load_dexpi_xml_file" in tool_names
        assert "list_loaded_models" in tool_names
        assert "set_active_model" in tool_names
        assert "unload_model" in tool_names
        assert "clear_models" in tool_names

        # Info
        assert "get_model_summary" in tool_names

        # Query
        assert "find_by_tag" in tool_names
        assert "get_by_tag" in tool_names
        assert "get_by_id" in tool_names
        assert "find_all" in tool_names
        assert "find_connections" in tool_names
        assert "find_paths" in tool_names
        assert "find_on_sheet" in tool_names
        assert "find_graphics_for" in tool_names

        # Discovery
        assert "describe_segment" in tool_names
        assert "describe_item" in tool_names
        assert "describe_run" in tool_names

        # Export
        assert "export_svg" in tool_names
        assert "export_graphml" in tool_names
        assert "export_llm_context" in tool_names
        assert "build_chat_context" in tool_names
        assert "export_tables" in tool_names
        assert "export_neo4j_csv" in tool_names
        assert "export_xml" in tool_names
        assert "export_json" in tool_names
        assert "hash_model" in tool_names
        assert "compare_models" in tool_names

        # Graph
        assert "get_graph_stats" in tool_names
        assert "get_graph_nodes" in tool_names
        assert "get_graph_edges" in tool_names

        # Toolkit
        assert "get_equipment_list" in tool_names
        assert "get_line_list" in tool_names
        assert "get_instrument_list" in tool_names
        assert "get_piping_component_list" in tool_names

    def test_every_core_tool_is_documented(self, repo_root):
        """Every tool of the server is documented in docs/mkdocs/mcp.md, and the page documents
        no other."""
        mcp, _ = create_server(FileAccess.unrestricted(), extensions=())
        registered = {t.name for t in mcp._tool_manager._tools.values()}
        docs = (repo_root / "docs" / "mkdocs" / "mcp.md").read_text(encoding="utf-8")
        tools_section = docs.split("## Tools", 1)[1].split("## Resources", 1)[0]
        documented = set(re.findall(r"^\| `(\w+)` \|", tools_section, flags=re.MULTILINE))
        assert registered == documented, sorted(registered ^ documented)
