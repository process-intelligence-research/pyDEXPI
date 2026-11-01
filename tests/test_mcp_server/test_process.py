"""The core MCP server and process models: what discovery says of the process classes,
and quantity units from the property's binding.

``describe_dexpi_class`` advertised a property's units from ``quantity_units.legal_units``,
which widens a pressure bound to one of gauge or absolute to both, so it offered units the
binding does not admit. It now reads the binding itself.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)


from pydexpi.mcp_server.access import FileAccess
from pydexpi.mcp_server.server import create_server
from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.toolkits.qualified_values import iter_bindings, resolve_unit_for_binding


def _call_tool(mcp, name: str, /, **kwargs):
    for tool_obj in mcp._tool_manager._tools.values():
        if tool_obj.name == name:
            result = tool_obj.fn(**kwargs)
            try:
                return json.loads(result)
            except (json.JSONDecodeError, TypeError):
                return result
    raise KeyError(f"Tool '{name}' not found")


def _attribute(description: dict, category: str, name: str) -> dict:
    return next(a for a in description["attributes"][category] if a["name"] == name)


class TestPortClassesDescribeWhatConnectBuilds:
    def test_a_class_that_is_no_port_says_nothing_about_roles(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        assert "role_names" not in _call_tool(mcp, "describe_dexpi_class", name="Stream")


class TestAbstractProcessClassesAreMarked:
    """A client looks up a step class in ``list_dexpi_classes``. The listing offered
    ``Splitting`` beside ``Mixing`` without a word, and DEXPI declares the first abstract:
    discovery has to say so."""

    def test_the_listing_marks_the_abstract_step_classes(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        listed = _call_tool(mcp, "list_dexpi_classes", base_class="ProcessStep", limit=1000)
        assert listed["count"] == listed["total"]
        marked = {item["name"] for item in listed["items"] if "abstract" in item}
        assert marked == {
            "ProcessStep",
            "Splitting",
            "SteeringFlow",
            "StoringEnergy",
            "StoringMaterial",
        }
        # The mark is true or absent, never false: for a plant class it is simply not known.
        assert {item["abstract"] for item in listed["items"] if "abstract" in item} == {True}

    def test_describe_marks_it_and_names_the_subclasses_to_use(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        splitting = _call_tool(mcp, "describe_dexpi_class", name="Splitting")
        assert splitting["abstract"] is True and splitting["subclasses"]
        assert "abstract" not in _call_tool(mcp, "describe_dexpi_class", name="Mixing")
        assert "abstract" not in _call_tool(mcp, "describe_dexpi_class", name="Tank")
        assert _call_tool(mcp, "describe_dexpi_class", name="Port")["abstract"] is True


class TestUnitsComeFromTheBinding:
    def test_a_gauge_bound_pressure_offers_gauge_units_only(self):
        """The absolute pressures the widening offered are gone."""
        mcp, _ = create_server(FileAccess.unrestricted())
        chamber = _call_tool(mcp, "describe_dexpi_class", name="Chamber")
        pressure = _attribute(chamber, "data", "upperLimitDesignPressure")
        assert pressure["binding"] == "PhysicalQuantity[PressureGaugeUnit]"
        assert pressure["units"] and all(
            unit.startswith("PressureGaugeUnit.") for unit in pressure["units"]
        )

    def test_a_quantity_property_says_what_values_it_admits(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        stream = _call_tool(mcp, "describe_dexpi_class", name="Stream")
        mass_flow = _attribute(stream, "composition", "massFlow")
        assert mass_flow["set_with"] == "process.set_values"
        assert mass_flow["value_types"] == ["PhysicalQuantity", "Undefined"]
        assert "MassFlowRateUnit.KilogramPerHour" in mass_flow["units"]
        fractions = _attribute(
            _call_tool(mcp, "describe_dexpi_class", name="Composition"),
            "composition",
            "moleFractions",
        )
        assert fractions["value_types"] == ["PhysicalQuantityVector", "Undefined"]

    def test_every_offered_unit_of_every_bound_property_resolves_within_its_binding(self):
        """The whole catalogue, without the protocol: what discovery offers is what the one
        validator admits, for every bound property of every generated class."""
        mcp, _ = create_server(FileAccess.unrestricted())
        checked = 0
        described: dict[str, dict] = {}
        for binding in iter_bindings():
            if binding.unit_type is None or binding.category == "reference":
                continue
            name = binding.owner.__name__
            if name not in described:
                described[name] = _call_tool(mcp, "describe_dexpi_class", name=name)
            attribute = _attribute(described[name], binding.category, binding.attribute)
            for unit in attribute["units"]:
                resolve_unit_for_binding(binding.owner, binding.attribute, unit)
                checked += 1
        assert checked > 1000


def test_no_class_offers_a_unit_outside_its_binding_enumeration():
    """Every unit enumeration a binding names is a generated PhysicalQuantityUnit."""
    for binding in iter_bindings():
        if binding.unit_type is not None:
            assert issubclass(binding.unit_type, pydexpi_classes.PhysicalQuantityUnit)
