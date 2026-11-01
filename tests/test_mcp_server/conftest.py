"""Shared fixtures for the pyDEXPI MCP server tests.

The ``mcp`` SDK is an optional extra, so nothing here imports it: each test
module calls ``pytest.importorskip("mcp.server.mcpserver")`` itself, before it imports
the server, which keeps collection clean when the extra is not installed or is an mcp
1.x, which has no such module. (``minversion`` cannot do it: ``mcp`` has no ``__version__``.)
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pydexpi.pydexpi_classes import EngineeringModel


@pytest.fixture(scope="session")
def reference_xml_path(reference_pid_xml: Path) -> Path:
    """Path to the reference P&ID XML file."""
    return reference_pid_xml


@pytest.fixture(scope="session")
def reference_xml_content(reference_pid_xml: Path) -> str:
    """Raw XML content of the reference P&ID."""
    return reference_pid_xml.read_text(encoding="utf-8")


@pytest.fixture()
def reference_model(loaded_example_dexpi: EngineeringModel) -> EngineeringModel:
    """An isolated ``EngineeringModel`` loaded from the reference P&ID."""
    return loaded_example_dexpi
