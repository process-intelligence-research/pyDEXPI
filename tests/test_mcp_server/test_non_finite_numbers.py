"""Numbers that are not finite, as an MCP client of the core server meets them.

The document ``export_json`` returns and ``save_model`` writes for a model *loaded* with a NaN
or an infinity is JSON a strict parser reads, where it held Python's bare ``NaN``, the one reply
of the server a strict client could not parse. And discovery, which only reports, answers for a
drawing it cannot measure. Every other reply is strict JSON too, discovery's included (#36):
the server writes each through ``json_reply.to_json``.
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


# What a drawing may hold that is not a number (#36): every coordinate and every angle.
NUMBERS = {"nan": math.nan, "inf": math.inf, "-inf": -math.inf}
TOKENS = ('"NaN"', '"Infinity"', '"-Infinity"')
PID_ITEMS = ("Tank1", "GlobeValve1", "Nozzle1")
PROCESS_KINDS = ("ReactingChemicals", "Separating", "Sink", "MaterialPort", "Stream")


def _drawn_with(model, number: float):
    """*model*, changed in place: every point's ``x`` and every ``rotation`` is *number*."""
    from pydexpi.pydexpi_classes.pydexpi_classes import Point

    for instance in get_all_instances_in_model(model):
        for name in type(instance).model_fields:
            value = getattr(instance, name)
            for point in value if isinstance(value, list) else [value]:
                if isinstance(point, Point):
                    point.x = number
            if name == "rotation" and isinstance(value, float):
                setattr(instance, name, number)
    return model


def _replies(tools, calls):
    """Each discovery reply, as the text the server writes, for *calls* of ``(tool, kwargs)``."""
    return {(name, tuple(kwargs.values())): tools[name](**kwargs) for name, kwargs in calls}


def _strict_and_spelled(replies):
    """Every reply is strict JSON and no error, and the drawing's numbers are in them, spelled."""
    for call, reply in replies.items():
        parsed = strict(reply)
        assert not (isinstance(parsed, dict) and parsed.get("error")), (call, parsed)
    assert any(token in reply for reply in replies.values() for token in TOKENS)


def _tools_holding(xml_content: str):
    mcp, state = create_server(FileAccess.unrestricted())
    tools = {tool.name: tool.fn for tool in mcp._tool_manager._tools.values()}
    loaded = json.loads(tools["load_dexpi_xml"](xml_content=xml_content, include_graphml=False))
    assert "model_id" in loaded, loaded
    return tools, state.resolve_model(None).model


@pytest.mark.parametrize("number", NUMBERS.values(), ids=NUMBERS.keys())
def test_every_discovery_reply_on_a_pid_is_strict_json(_loaded_example_dexpi_copies, number):
    """``describe_item`` wrote Python's bare NaN or Infinity for a piping node's position."""
    from pydexpi.pydexpi_classes.pydexpi_classes import PipingNetworkSegment

    xml = DexpiXmlSerializer().export_to_string(_drawn_with(_loaded_example_dexpi_copies(), number))
    tools, model = _tools_holding(xml)
    segments = [s.id for s in get_all_instances_in_model(model, (PipingNetworkSegment,))]
    calls = [("describe_item", {"object_id": item}) for item in PID_ITEMS]
    calls += [("describe_segment", {"segment_id": segment}) for segment in segments]
    calls += [("describe_run", {"start_id": segment}) for segment in segments]

    _strict_and_spelled(_replies(tools, calls))


@pytest.mark.parametrize("number", NUMBERS.values(), ids=NUMBERS.keys())
def test_every_discovery_reply_on_a_process_model_is_strict_json(number):
    """A port's ``position``, a line's ``points`` and a step's ``rotation`` were written bare."""
    from tests.fixtures import load_fixture

    xml = DexpiXmlSerializer().export_to_string(_drawn_with(load_fixture("drawn_document"), number))
    tools, model = _tools_holding(xml)
    calls = [
        ("describe_item", {"object_id": instance.id})
        for instance in get_all_instances_in_model(model)
        if type(instance).__name__ in PROCESS_KINDS
    ]
    assert len(calls) > len(PROCESS_KINDS)

    _strict_and_spelled(_replies(tools, calls))


def test_a_reply_holding_only_finite_numbers_is_written_as_before():
    from pydexpi.mcp_server.json_reply import to_json

    reply = {"a": [1.5, -0.0, 1e300, 2, None, True, "NaN"], "b": ({"c": (1.0, 2.0)},), "é": "ü"}

    assert to_json(reply) == json.dumps(reply)


def test_a_non_finite_number_is_spelled_at_any_depth():
    from pydexpi.mcp_server.json_reply import to_json

    reply = {"x": math.nan, "y": [[math.inf, [-math.inf]]], "z": {"w": [{"v": math.nan}]}}

    assert strict(to_json(reply)) == {
        "x": "NaN",
        "y": [["Infinity", ["-Infinity"]]],
        "z": {"w": [{"v": "NaN"}]},
    }


@pytest.mark.parametrize(
    ("reply", "written"),
    [
        ({"range": (0.0, math.inf)}, '{"range": [0.0, "Infinity"]}'),
        ({"x": [({"y": (math.nan,)},)]}, '{"x": [[{"y": ["NaN"]}]]}'),
        (
            {math.nan: 1, math.inf: 2, -math.inf: 3, 1.5: 4},
            '{"NaN": 1, "Infinity": 2, "-Infinity": 3, "1.5": 4}',
        ),
    ],
    ids=["tuple", "nested tuple", "dict keys"],
)
def test_a_tuple_and_a_dict_key_are_spelled(reply, written):
    """An extension's item fields or an error's ``reason`` may hold either. A key is the word
    ``json.dumps`` wrote for it; refusing either would lose the reply, or the error itself."""
    from pydexpi.mcp_server.json_reply import to_json

    assert to_json(reply) == written
    strict(written)


def test_a_number_json_cannot_write_is_refused_as_before():
    """numpy's ``float32`` is no ``float``: ``json.dumps`` refused it on main, and still does."""
    np = pytest.importorskip("numpy")
    from pydexpi.mcp_server.json_reply import to_json

    assert to_json({"x": np.float64("nan")}) == '{"x": "NaN"}'
    with pytest.raises(TypeError):
        to_json({"x": np.float32("nan")})


def test_an_item_field_of_an_extension_holding_a_tuple_is_spelled():
    """``register_item_fields``: a provider's tuple with an infinity raised on the first fix."""
    from pydexpi.mcp_server import extensions
    from tests.fixtures import load_fixture

    def extension(mcp, sessions, file_access):
        extensions.register_item_fields(
            mcp, "instrumentation_activity", lambda *args: {"ext_range": (0.0, math.inf)}
        )

    mcp, state = create_server(FileAccess.unrestricted(), extensions=[extension])
    tools = {tool.name: tool.fn for tool in mcp._tool_manager._tools.values()}
    xml = DexpiXmlSerializer().export_to_string(load_fixture("drawn_with_an_activity_drawn"))
    tools["load_dexpi_xml"](xml_content=xml, include_graphml=False)
    replies = [
        strict(tools["describe_item"](object_id=instance.id))
        for instance in get_all_instances_in_model(state.resolve_model(None).model)
    ]

    assert [0.0, "Infinity"] in [reply.get("ext_range") for reply in replies]


def test_an_error_reason_holding_one_is_spelled():
    from pydexpi.mcp_server.errors import error_response

    reply = strict(error_response("x", "m", reason={"at": (math.nan, -math.inf)}))

    assert reply["reason"] == {"at": ["NaN", "-Infinity"]}
