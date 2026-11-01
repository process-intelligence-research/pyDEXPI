"""Numbers that are not finite, as an MCP client of the core server meets them.

The document ``export_json`` returns and ``save_model`` writes for a model *loaded* with a NaN
or an infinity is JSON a strict parser reads, where it held Python's bare ``NaN``, the one reply
of the server a strict client could not parse. And discovery, which only reports, answers for a
drawing it cannot measure.
"""

from __future__ import annotations

import json
import math

import pytest

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)


from pydexpi.hashing import model_digest
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.mcp_server.access import FileAccess
from pydexpi.mcp_server.server import create_server
from pydexpi.pydexpi_classes.pydexpi_classes import (
    PhysicalQuantity,
    PressureGaugeUnit,
    TemperatureUnit,
    Text,
)
from pydexpi.toolkits.diagram_toolkit import get_representation_group_of_object
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

CHAMBER = "Chamber3"
EXCHANGER = "TubularHeatExchanger1"


def _refuse(token: str):
    raise ValueError(f"{token} is not JSON")


def strict(text: str):
    """*text* as a strict JSON parser reads it: Python's bare NaN and Infinity are an error."""
    return json.loads(text, parse_constant=_refuse)


def _by_id(model, object_id: str):
    return next(o for o in get_all_instances_in_model(model) if getattr(o, "id", None) == object_id)


def _tag_text(model) -> Text:
    group = get_representation_group_of_object(model, _by_id(model, EXCHANGER))
    return get_all_instances_in_model(group, (Text,))[0]


@pytest.fixture(scope="module")
def holding_xml(_loaded_example_dexpi_copies) -> str:
    """The reference P&ID as a document that holds a NaN and both infinities."""
    model = _loaded_example_dexpi_copies()
    chamber = _by_id(model, CHAMBER)
    chamber.upperLimitDesignPressure = PhysicalQuantity(value=math.nan, unit=PressureGaugeUnit.BAR)
    chamber.lowerLimitDesignPressure = PhysicalQuantity(value=-math.inf, unit=PressureGaugeUnit.BAR)
    chamber.upperLimitDesignTemperature = PhysicalQuantity(
        value=math.inf, unit=TemperatureUnit.KELVIN
    )
    _tag_text(model).rotation = math.nan
    return DexpiXmlSerializer().export_to_string(model)


def _server(xml_content: str):
    mcp, state = create_server(FileAccess.unrestricted())
    tools = {tool.name: tool.fn for tool in mcp._tool_manager._tools.values()}
    loaded = json.loads(tools["load_dexpi_xml"](xml_content=xml_content, include_graphml=False))
    assert "model_id" in loaded, loaded

    def call(name, **kwargs):
        return strict(tools[name](**kwargs))

    def digest():
        return model_digest(state.resolve_model(None).model)

    return call, digest, state


def _server_from_json(json_content: str):
    """A server holding the model of a JSON document; as `_server`."""
    mcp, state = create_server(FileAccess.unrestricted())
    tools = {tool.name: tool.fn for tool in mcp._tool_manager._tools.values()}
    loaded = json.loads(tools["load_dexpi_json"](json_content=json_content, include_graphml=False))
    assert "model_id" in loaded, loaded

    def call(name, **kwargs):
        return strict(tools[name](**kwargs))

    def digest():
        return model_digest(state.resolve_model(None).model)

    return call, digest, state


@pytest.fixture()
def holding(holding_xml):
    return _server(holding_xml)


class TestAModelThatHoldsOne:
    def test_the_exported_document_is_strict_json_and_the_same_model(self, holding):
        """``call`` parses the reply strictly, as ``JSON.parse`` would: it refused this one."""
        call, digest, _state = holding

        document = call("export_json")

        assert document["dexpiVersion"] == "2.0.1"
        text = json.dumps(document, allow_nan=False)
        for token in ("NaN", "-Infinity", "Infinity"):
            assert f'"value": "{token}"' in text
        _call, reloaded_digest, _ = _server_from_json(text)
        assert reloaded_digest() == digest()

    def test_a_saved_json_file_is_strict_json_too(self, holding, tmp_path):
        call, digest, _state = holding
        target = tmp_path / "holding.json"

        saved = call("save_model", path=str(target))

        assert saved["format"] == "json"
        text = target.read_text(encoding="utf-8")
        for token in ("NaN", "-Infinity", "Infinity"):
            assert f'"value": "{token}"' in text
        _call, reloaded_digest, _ = _server_from_json(json.dumps(strict(text)))
        assert reloaded_digest() == digest()


def test_discovery_reports_a_block_it_cannot_measure():
    """``describe_item`` on a step whose block is turned by a NaN or an infinity: no box and no
    side, as for a drawing with nothing to measure. It raised ``ValueError: expected a finite
    input`` for the infinity, and reported a box of NaNs, which is no JSON, for the NaN."""
    from pydexpi.mcp_server.tools.process_discovery import describe_process_object
    from pydexpi.pydexpi_classes.pydexpi_classes import ShapeUsage
    from tests.fixtures import find, load_fixture

    for number in (math.nan, math.inf):
        model = load_fixture("drawn_document")
        measured = describe_process_object(model, find(model, "R-101"))
        assert measured["drawing"]["bounds"] is not None
        assert {position["side"] for port in measured["ports"] for position in port["positions"]}
        group = get_representation_group_of_object(model, find(model, "R-101"))
        for usage in get_all_instances_in_model(group, (ShapeUsage,)):
            usage.scaleX = number

        record = describe_process_object(model, find(model, "R-101"))

        assert record["drawing"]["drawn"] is True
        assert record["drawing"]["bounds"] is None
        sides = {position["side"] for port in record["ports"] for position in port["positions"]}
        assert sides == {None}
        strict(json.dumps(record))
