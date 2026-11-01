"""Tests for pydexpi.toolkits.model_summary."""

import json
from pathlib import Path

import pytest

from pydexpi import load_xml_file
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel
from pydexpi.toolkits.model_summary import SummaryEntry, summarize_model

PROCESS_MODEL = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "dexpi_process_examples"
    / "Tennessee Eastman - Semantum export"
    / "TennesseeEastman-vpd-enriched-corrected.xml"
)
BPMN_MODEL = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "exports"
    / "bpmn2dexpi"
    / "process-model-dexpi.xml"
)


@pytest.fixture(scope="module")
def reference_summary(reference_pid_xml):
    return summarize_model(load_xml_file(reference_pid_xml))


class TestPlantModel:
    def test_counts(self, reference_summary):
        counts = {k: v for k, v in reference_summary.to_dict().items() if not k.endswith("_tags")}
        assert counts == {
            "conceptual_model_type": "PlantModel",
            "equipment_count": 5,
            "instrument_count": 4,
            "piping_system_count": 11,
            "piping_segment_count": 23,
            "piping_component_count": 19,
            "process_step_count": 0,
            "process_connection_count": 0,
            "stream_count": 0,
            "energy_flow_count": 0,
            "information_flow_count": 0,
            "has_diagram": True,
            "total_objects": 1612,
        }

    def test_equipment_tags_come_from_get_tag(self, reference_summary):
        assert reference_summary.equipment_tags == ["H1007", "H1008", "P4711", "P4712", "T4750"]

    def test_instrument_tags_are_loop_tags(self, reference_summary):
        """Letters, hyphen, number -- as the drawing labels the bubble."""
        assert reference_summary.instrument_tags == [
            "PI-4712.01",
            "PICSA-4712.02",
            "HS-4750.01",
            "TICSA-4750.03",
        ]

    def test_instrument_tags_of_one_loop_stay_distinct(self, training_test_cases_dir):
        """I13 has a PI and a PT on loop 13: by number alone they would be the same tag."""
        summary = summarize_model(load_xml_file(training_test_cases_dir / "I13V01-VER.EX01.xml"))
        assert summary.instrument_tags == ["PI-13", "PT-13"]

    def test_entries(self, reference_summary):
        pump = next(e for e in reference_summary.equipment if e.tag == "P4711")
        assert pump == SummaryEntry(
            id="CentrifugalPump1",
            type="CentrifugalPump",
            tag="P4711",
            display_name="Centrifugal Pump (P4711)",
        )

    def test_to_dict_is_json(self, reference_summary):
        json.dumps(reference_summary.to_dict())


class TestProcessModel:
    def test_process_content_is_counted(self):
        summary = summarize_model(load_xml_file(PROCESS_MODEL, strict=False))
        assert summary.conceptual_model_type == "ProcessModel"
        assert summary.process_step_count == 40
        assert summary.equipment == ()

    def test_every_process_connection_is_counted(self):
        """TE has 43 connections, one of them an energy flow: counting streams alone missed it."""
        summary = summarize_model(load_xml_file(PROCESS_MODEL, strict=False))
        assert summary.process_connection_count == 43
        assert summary.stream_count == 42
        assert summary.energy_flow_count == 1
        assert summary.information_flow_count == 0

    def test_energy_flow_subclasses_count_as_energy_flows(self):
        """BPMN's five energy flows are thermal, mechanical or electrical subclasses."""
        summary = summarize_model(load_xml_file(BPMN_MODEL, strict=False))
        assert summary.process_connection_count == 59
        assert summary.stream_count == 54
        assert summary.energy_flow_count == 5
        assert summary.information_flow_count == 0

    def test_counts_by_kind_add_up(self):
        for path in (PROCESS_MODEL, BPMN_MODEL):
            summary = summarize_model(load_xml_file(path, strict=False))
            assert summary.process_connection_count == (
                summary.stream_count + summary.energy_flow_count + summary.information_flow_count
            )


class TestEmptyModel:
    def test_no_conceptual_model(self):
        summary = summarize_model(EngineeringModel())
        assert summary.conceptual_model_type is None
        assert summary.to_dict()["equipment_count"] == 0
        assert "equipment_tags" not in summary.to_dict()


class TestFrontEndsAgree:
    """`pydexpi info` and the MCP server report the same numbers."""

    def test_cli_info(self, reference_pid_xml, reference_summary):
        typer_testing = pytest.importorskip("typer.testing")
        from pydexpi.cli import app

        output = typer_testing.CliRunner().invoke(app, ["info", str(reference_pid_xml)]).output
        assert f"Piping components:      {reference_summary.piping_component_count}" in output
        for tag in reference_summary.equipment_tags + reference_summary.instrument_tags:
            assert tag in output

    def test_mcp_summary(self, reference_pid_xml, reference_summary):
        pytest.importorskip("mcp.server.mcpserver")  # an mcp 1.x has none
        from pydexpi.mcp_server.access import FileAccess
        from pydexpi.mcp_server.server import create_server

        mcp, _ = create_server(FileAccess.unrestricted())
        tools = {tool.name: tool.fn for tool in mcp._tool_manager._tools.values()}
        tools["load_dexpi_xml_file"](path=str(reference_pid_xml), include_graphml=False)
        reported = json.loads(tools["get_model_summary"]())
        reported.pop("model_id")
        assert reported == reference_summary.to_dict()
