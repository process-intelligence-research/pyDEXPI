"""Tests for the DEXPI class-catalog tools."""

from __future__ import annotations

import inspect
import json

import pytest

from pydexpi.pydexpi_classes.plant import piping, plantStructure, processEquipment

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)

from pydexpi.mcp_server.access import FileAccess
from pydexpi.mcp_server.server import create_server


def _call_tool(mcp, name: str, /, **kwargs):
    for tool_obj in mcp._tool_manager._tools.values():
        if tool_obj.name == name:
            result = tool_obj.fn(**kwargs)
            try:
                return json.loads(result)
            except (json.JSONDecodeError, TypeError):
                return result
    raise KeyError(f"Tool '{name}' not found")


def _all_names(mcp, **filters) -> set[str]:
    result = _call_tool(mcp, "list_dexpi_classes", limit=1000, **filters)
    assert result["count"] == result["total"]
    return {item["name"] for item in result["items"]}


def _attribute(description: dict, category: str, name: str) -> dict:
    return next(a for a in description["attributes"][category] if a["name"] == name)


class TestListDexpiClasses:
    def test_paginates(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "list_dexpi_classes", limit=5)
        assert result["count"] == 5
        assert result["total"] > 500
        assert {"name", "kind", "package", "summary"} <= set(result["items"][0])

    @pytest.mark.parametrize(
        ("module", "base_class"),
        [
            (processEquipment, "TaggedPlantItem"),
            (processEquipment, "Nozzle"),
            (piping, "PipingComponent"),
            (plantStructure, "PlantStructureItem"),
        ],
    )
    def test_base_class_lists_exactly_its_subclasses(self, module, base_class):
        """The names listed for a base class are exactly those pyDEXPI accepts."""
        mcp, _ = create_server(FileAccess.unrestricted())
        base = getattr(module, base_class)
        accepted = {
            name
            for name, obj in vars(module).items()
            if inspect.isclass(obj) and issubclass(obj, base)
        }
        assert _all_names(mcp, base_class=base_class) == accepted

    def test_filters_combine(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        names = _all_names(mcp, base_class="PipingComponent", name_contains="ball")
        assert "BallValve" in names
        assert all("ball" in name.lower() for name in names)

    def test_package_filter(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "list_dexpi_classes", package="plant.piping", limit=1000)
        assert result["total"] > 0
        assert all(item["package"] == "Plant.Piping" for item in result["items"])

    def test_kind_filter(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        assert "PhysicalQuantity" in _all_names(mcp, kind="datatype")
        assert "NominalPressureStandardClassification" in _all_names(mcp, kind="enum")

    @pytest.mark.parametrize(
        ("name", "kind", "package"),
        [
            ("PortNodePosition", "class", "Process.Diagram"),
            ("ProcessSafetyFunction", "class", "Plant.Instrumentation"),
            ("SelectingProcessVariable", "class", "Process.Process"),
            ("TransportingEnergy", "class", "Process.Process"),
            ("RatioUnit", "enum", "Core.PhysicalQuantities"),
            ("SelectorType", "enum", "Process.Enumerations"),
        ],
    )
    def test_dexpi_2_0_1_classes_are_listed_in_their_packages(self, name, kind, package):
        """The catalogue walks the generated package modules, so a class DEXPI 2.0.1 adds is
        listed without a table here -- PortNodePosition through the new process/diagram.py."""
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "list_dexpi_classes", name_contains=name, limit=1000)
        item = next(item for item in result["items"] if item["name"] == name)
        assert (item["kind"], item["package"]) == (kind, package)

    def test_dexpi_2_0_removed_names_are_gone(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        names = _all_names(mcp)
        assert "PercentageUnit" not in names
        assert "CompositionBasis" not in names

    def test_unknown_base_class(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "list_dexpi_classes", base_class="NotAClass")
        assert result.get("error") is True
        assert result["error_code"] == "invalid_parameter"


class TestDescribeDexpiClass:
    def test_class(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "describe_dexpi_class", name="CentrifugalPump")
        assert result["kind"] == "class"
        assert result["package"] == "Plant.ProcessEquipment"
        assert "Pump" in result["base_classes"]
        tag = _attribute(result, "data", "tagName")
        assert tag["type"] == "str"
        assert "&#34;" not in tag["description"]
        nozzles = _attribute(result, "composition", "nozzles")
        assert nozzles["list"] is True
        assert nozzles["type"] == "Nozzle"

    def test_quantity_attribute_lists_units(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "describe_dexpi_class", name="CentrifugalPump")
        power = _attribute(result, "data", "designShaftPower")
        assert power["type"] == "PhysicalQuantity"
        assert "PowerUnit.Kilowatt" in power["units"]

    def test_ratio_attribute_lists_the_2_0_1_ratio_units(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "describe_dexpi_class", name="PipingNetworkSegment")
        inclination = _attribute(result, "data", "inclination")
        assert inclination["units"] == [
            "RatioUnit.Fraction",
            "RatioUnit.PartsPerBillion",
            "RatioUnit.PartsPerMillion",
            "RatioUnit.PartsPerThousand",
            "RatioUnit.Percent",
        ]

    def test_long_enum_points_to_its_values(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "describe_dexpi_class", name="ProcessNozzle")
        attribute = _attribute(result, "data", "nominalPressureStandard")
        assert attribute["values_from"] == ["NominalPressureStandardClassification"]

    def test_enum(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(
            mcp, "describe_dexpi_class", name="NominalPressureStandardClassification"
        )
        assert result["kind"] == "enum"
        assert "Class125LbsArtefact" in result["values"]

    def test_subclasses(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "describe_dexpi_class", name="Nozzle")
        assert "ProcessNozzle" in result["subclasses"]

    def test_every_class_is_describable(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        for name in _all_names(mcp):
            result = _call_tool(mcp, "describe_dexpi_class", name=name)
            assert "error" not in result, name

    def test_unknown(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "describe_dexpi_class", name="NotAClass")
        assert result.get("error") is True
        assert result["error_code"] == "object_not_found"
