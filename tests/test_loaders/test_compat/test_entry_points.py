"""Every way a document is read converts DEXPI 2.0, the same way.

AGENTS.md's dialect rule: preprocess the parsed tree, and cover *every* entry point, because a
loader that converts on one path and not another builds a wrong model silently on the other.
The conversion sits in ``AbstractTreeReferenceSerializer.prepare_document``,
which every document load passes through; these tests hold each public way of loading to it.
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from pydexpi.loaders.compat import ConversionRefusedError
from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.public import (
    load_json_bytes,
    load_json_file,
    load_json_string,
    load_json_with_report,
    load_model,
    load_xml_bytes,
    load_xml_file,
    load_xml_string,
    load_xml_with_report,
)
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel

from .documents import composition, process_document, state, state_type, to_json, to_xml

MOVED = process_document(
    compositions=[composition("C", 40.0, 60.0, value_id="x")],
    state_types=[state_type("T", composition="C")],
    states=[state("S", state="T")],
)
REFUSED = process_document(
    compositions=[composition("C"), composition("orphan")],
    state_types=[state_type("T", composition="C")],
    states=[state("S", state="T")],
)


@pytest.fixture
def files(tmp_path) -> Callable[[object], tuple[Path, Path]]:
    def write(document) -> tuple[Path, Path]:
        xml = tmp_path / "document.xml"
        json_ = tmp_path / "document.json"
        xml.write_text(to_xml(document), encoding="utf-8")
        json_.write_text(to_json(document), encoding="utf-8")
        return xml, json_

    return write


def _assert_converted(model: EngineeringModel) -> None:
    (material_state,) = model.conceptualModel.materialStates
    assert material_state.state.id == "T"
    assert material_state.state.composition.id == "C"
    (fractions,) = material_state.state.composition.moleFractions
    assert fractions.value.unit.value == "Percent"
    assert type(fractions.value.unit).__name__ == "RatioUnit"


XML_READERS: dict[str, Callable[[Path], EngineeringModel]] = {
    "load_xml_file": load_xml_file,
    "load_xml_string": lambda p: load_xml_string(p.read_text(encoding="utf-8")),
    "load_xml_bytes": lambda p: load_xml_bytes(p.read_bytes()),
    "load_xml_with_report-bytes": lambda p: load_xml_with_report(p.read_bytes()).model,
    "load_xml_with_report-string": lambda p: (
        load_xml_with_report(p.read_text(encoding="utf-8")).model
    ),
    "load_model-file": lambda p: load_model(p, format="xml"),
    "load_model-string": lambda p: load_model(
        p.read_text(encoding="utf-8"), format="xml", source_type="string"
    ),
    "load_model-bytes": lambda p: load_model(p.read_bytes(), format="xml", source_type="bytes"),
    "serializer.load": lambda p: DexpiXmlSerializer().load(p.parent, p.name),
    "serializer.load_from_string": lambda p: DexpiXmlSerializer().load_from_string(
        p.read_text(encoding="utf-8")
    ),
    "serializer.load_from_bytes": lambda p: DexpiXmlSerializer().load_from_bytes(p.read_bytes()),
    "serializer.load_from_stream": lambda p: DexpiXmlSerializer().load_from_stream(
        io.BytesIO(p.read_bytes())
    ),
}

JSON_READERS: dict[str, Callable[[Path], EngineeringModel]] = {
    "load_json_file": load_json_file,
    "load_json_string": lambda p: load_json_string(p.read_text(encoding="utf-8")),
    "load_json_bytes": lambda p: load_json_bytes(p.read_bytes()),
    "load_json_with_report-bytes": lambda p: load_json_with_report(p.read_bytes()).model,
    "load_json_with_report-string": lambda p: (
        load_json_with_report(p.read_text(encoding="utf-8")).model
    ),
    "load_model-file": lambda p: load_model(p, format="json"),
    "load_model-string": lambda p: load_model(
        p.read_text(encoding="utf-8"), format="json", source_type="string"
    ),
    "load_model-bytes": lambda p: load_model(p.read_bytes(), format="json", source_type="bytes"),
    "serializer.load": lambda p: JsonSerializer().load(p.parent, p.name),
    "serializer.load_from_string": lambda p: JsonSerializer().load_from_string(
        p.read_text(encoding="utf-8")
    ),
    "serializer.load_from_bytes": lambda p: JsonSerializer().load_from_bytes(p.read_bytes()),
    "serializer.load_from_stream": lambda p: JsonSerializer().load_from_stream(
        io.BytesIO(p.read_bytes())
    ),
    # A model stored as a dict, as `model_to_dict` writes it, is a document too.
    "serializer.dict_to_model": lambda p: JsonSerializer().dict_to_model(
        json.loads(p.read_text(encoding="utf-8"))
    ),
}


@pytest.mark.parametrize("read", XML_READERS.values(), ids=XML_READERS.keys())
def test_every_xml_entry_point_converts(read, files):
    xml, _ = files(MOVED)
    _assert_converted(read(xml))


@pytest.mark.parametrize("read", JSON_READERS.values(), ids=JSON_READERS.keys())
def test_every_json_entry_point_converts(read, files):
    _, json_ = files(MOVED)
    _assert_converted(read(json_))


PUBLIC_REFUSING = {
    **{f"xml-{name}": (0, read) for name, read in XML_READERS.items() if "serializer" not in name},
    **{
        f"json-{name}": (1, read) for name, read in JSON_READERS.items() if "serializer" not in name
    },
}


@pytest.mark.parametrize(("which", "read"), PUBLIC_REFUSING.values(), ids=PUBLIC_REFUSING.keys())
def test_every_public_entry_point_raises_a_refusal(which, read, files):
    """A strict refusal surfaces as the refusal, not as a generic "loading failed"."""
    with pytest.raises(ConversionRefusedError, match="orphan"):
        read(files(REFUSED)[which])


@pytest.mark.parametrize("serializer", [DexpiXmlSerializer, JsonSerializer])
def test_a_serializer_returns_none_and_says_why(serializer, files):
    path = files(REFUSED)[0 if serializer is DexpiXmlSerializer else 1]
    instance = serializer()
    assert instance.load(path.parent, path.name) is None
    (entry,) = instance.get_loading_errors()
    assert entry.level == "critical"
    assert isinstance(entry.exception, ConversionRefusedError)


def test_dict_to_model_converts_a_subtree_where_it_stands():
    """A part of a document declares no version: its renames are converted, and a WARNING says
    it was read as DEXPI 2.0. It read the 2.0 names as unknown and lost the mole fractions.
    `test_dict_to_model.py` holds the rest."""
    composition_dict = json.loads(to_json(composition("C", 50.0, 50.0)))
    serializer = JsonSerializer(strict=False)
    rebuilt = serializer.dict_to_model(composition_dict)

    (fractions,) = rebuilt.moleFractions
    assert type(fractions.value.unit).__name__ == "RatioUnit"
    inferred, renamed, unit = serializer.get_loading_errors()
    assert inferred.level == "warning"
    assert "read as DEXPI 2.0" in inferred.message
    assert (renamed.level, unit.level) == ("info", "info")


class TestCli:
    @pytest.fixture(autouse=True)
    def _cli(self):
        pytest.importorskip("typer")
        from typer.testing import CliRunner

        from pydexpi.cli import app

        self.runner, self.app = CliRunner(), app

    @pytest.mark.parametrize("which", [0, 1], ids=["xml", "json"])
    def test_convert_writes_the_converted_model(self, which, files, tmp_path):
        source = files(MOVED)[which]
        out = tmp_path / ("out.json" if which == 0 else "out.xml")
        result = self.runner.invoke(self.app, ["convert", str(source), "-o", str(out)])

        assert result.exit_code == 0, result.output
        _assert_converted(load_json_file(out) if which == 0 else load_xml_file(out))

    def test_info_refuses_strictly_and_reads_leniently(self, files):
        xml, _ = files(REFUSED)
        strict = self.runner.invoke(self.app, ["info", str(xml)])
        lenient = self.runner.invoke(self.app, ["info", str(xml), "--lenient"])

        assert strict.exit_code == 1
        assert "orphan" in strict.stderr
        assert lenient.exit_code == 0, lenient.output
        assert "error: 1" in lenient.stderr  # the dropped orphan


class TestMcp:
    @pytest.fixture(autouse=True)
    def _server(self):
        pytest.importorskip("mcp.server.mcpserver")  # an mcp 1.x has none
        from pydexpi.mcp_server.access import FileAccess
        from pydexpi.mcp_server.server import create_server

        self.mcp, self.state = create_server(FileAccess.unrestricted())

    def _call(self, name: str, **kwargs):
        for tool in self.mcp._tool_manager._tools.values():
            if tool.name == name:
                return json.loads(tool.fn(**kwargs))
        raise KeyError(name)

    @pytest.mark.parametrize(
        ("tool", "argument", "which", "content"),
        [
            ("load_dexpi_xml", "xml_content", 0, True),
            ("load_dexpi_json", "json_content", 1, True),
            ("load_dexpi_xml_file", "path", 0, False),
        ],
    )
    def test_load_tools_convert(self, tool, argument, which, content, files):
        path = files(MOVED)[which]
        value = path.read_text(encoding="utf-8") if content else str(path)
        result = self._call(tool, **{argument: value, "include_graphml": False})

        assert "model_id" in result, result
        _assert_converted(self.state.resolve_model(result["model_id"]).model)
        assert result["loading_issues"]["counts"]["info"] >= 3

    @pytest.mark.parametrize(
        ("tool", "argument", "which"),
        [("load_dexpi_xml", "xml_content", 0), ("load_dexpi_json", "json_content", 1)],
    )
    def test_load_tools_report_a_refusal_and_the_dropped_content(
        self, tool, argument, which, files
    ):
        text = files(REFUSED)[which].read_text(encoding="utf-8")

        refused = self._call(tool, **{argument: text})
        assert refused["error_code"] == "conversion_refused"
        assert "orphan" in refused["details"]

        lenient = self._call(tool, **{argument: text, "strict": False, "include_graphml": False})
        (dropped,) = [m for m in lenient["loading_issues"]["messages"] if "content" in m]
        assert dropped["level"] == "error"
        assert "orphan" in dropped["content"]
