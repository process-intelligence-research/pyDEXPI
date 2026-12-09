"""`convert_file`, the conversion `pydexpi convert` runs, postponed in #54 until both routes
wrote the same document."""

import json
from pathlib import Path

import pytest

from pydexpi import ConversionReport, convert_file
from pydexpi.loaders.compat import ConversionRefusedError
from pydexpi.profiles import SchemaRegistry
from tests.conftest import DATA_DIR, REFERENCE_PIDS

typer = pytest.importorskip("typer", reason="The command line needs the cli extra.")
from typer.testing import CliRunner  # noqa: E402

from pydexpi.cli import app  # noqa: E402

PROFILES = Path(__file__).parents[1] / "test_profiles" / "fixtures"
PROTEUS = DATA_DIR / "dexpi_training_test_cases" / "C01V04-VER.EX01.xml"
TENNESSEE_EASTMAN = (
    DATA_DIR
    / "dexpi_process_examples"
    / "Tennessee Eastman - Semantum export"
    / "TennesseeEastman-vpd-enriched.xml"
)


def _command(tmp_path: Path, source: Path, name: str, *options: str) -> str:
    out = tmp_path / name
    result = CliRunner().invoke(app, ["convert", str(source), "-o", str(out), *options])
    assert result.exit_code == 0, result.output
    return out.read_text(encoding="utf-8")


@pytest.mark.parametrize("target", ["model.json", "model.xml"])
def test_it_writes_what_the_command_writes(tmp_path, target):
    source = REFERENCE_PIDS["2.0.1"]
    report = convert_file(source, tmp_path / target)

    assert report == ConversionReport(tmp_path / target, "validated", report.errors)
    assert (tmp_path / target).read_text(encoding="utf-8") == _command(
        tmp_path, source, f"cli-{target}"
    )


@pytest.mark.parametrize("target", ["model.json", "model.xml"])
def test_fast_writes_what_the_command_writes_with_fast(tmp_path, target):
    source = REFERENCE_PIDS["2.0.1"]
    if target == "model.xml":
        source = tmp_path / "source.json"
        convert_file(REFERENCE_PIDS["2.0.1"], source)
    report = convert_file(source, tmp_path / target, fast=True)

    assert report == ConversionReport(tmp_path / target, "direct")
    assert (tmp_path / target).read_text(encoding="utf-8") == _command(
        tmp_path, source, f"cli-{target}", "--fast"
    )


def test_both_routes_write_the_same_json(tmp_path):
    convert_file(REFERENCE_PIDS["2.0.1"], tmp_path / "validated.json")
    convert_file(REFERENCE_PIDS["2.0.1"], tmp_path / "direct.json", fast=True)

    assert json.loads((tmp_path / "validated.json").read_text(encoding="utf-8")) == json.loads(
        (tmp_path / "direct.json").read_text(encoding="utf-8")
    )


def test_fast_takes_the_validated_route_with_a_schema_registry(tmp_path):
    registry = SchemaRegistry([(PROFILES / "Example.xml").read_bytes()])
    report = convert_file(
        REFERENCE_PIDS["2.0.1"], tmp_path / "m.json", fast=True, schema_registry=registry
    )

    assert (report.route, report.fallback) == ("validated", "schema registry")


def test_fast_takes_the_validated_route_for_proteus(tmp_path):
    report = convert_file(PROTEUS, tmp_path / "m.json", fast=True)

    assert (report.route, report.fallback) == ("validated", "proteus")
    assert (tmp_path / "m.json").exists()


@pytest.mark.parametrize("fast", [False, True])
def test_a_profile_document_read_without_its_profile_is_refused(tmp_path, fast):
    """Read without it, what the profile says would be lost; the command refuses it too."""
    with pytest.raises(ValueError, match="spells names with them"):
        convert_file(PROFILES / "example.dexpi.xml", tmp_path / "m.json", fast=fast)
    assert not (tmp_path / "m.json").exists()


def test_a_lenient_conversion_reads_it_without_and_records_the_loss(tmp_path):
    report = convert_file(PROFILES / "example.dexpi.xml", tmp_path / "m.json", strict=False)

    assert report.route == "validated" and report.errors


def test_fast_takes_the_validated_route_where_names_of_a_profile_are_spelled(tmp_path):
    report = convert_file(
        PROFILES / "example.dexpi.xml", tmp_path / "m.json", fast=True, strict=False
    )

    assert (report.route, report.fallback, report.detail) == (
        "validated",
        "profile spellings",
        "Example, Graph",
    )


def test_a_profile_document_converts_with_its_profiles(tmp_path):
    registry = SchemaRegistry(
        [(PROFILES / name).read_bytes() for name in ("Example.xml", "Graph.xml")]
    )
    report = convert_file(
        PROFILES / "example.dexpi.xml", tmp_path / "m.json", schema_registry=registry
    )

    assert report.route == "validated"
    assert "Coriolis" in (tmp_path / "m.json").read_text(encoding="utf-8")


def test_fast_takes_the_validated_route_where_the_converter_cannot_read(tmp_path):
    source = tmp_path / "odd.json"
    source.write_text(
        json.dumps(
            {
                "dexpiVersion": "2.0.1",
                "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/EngineeringModel",
                "composition": "not a block",
            }
        ),
        encoding="utf-8",
    )
    report = convert_file(source, tmp_path / "m.xml", fast=True)

    assert (report.route, report.fallback) == ("validated", "unreadable")
    assert "composition" in report.detail


def test_fast_takes_the_validated_route_for_a_dexpi_2_0_document(tmp_path):
    """The direct route would write it as 2.0.1 without converting it; the command refuses it
    with --fast instead, since --fast promises the document as it is."""
    report = convert_file(REFERENCE_PIDS["2.0"], tmp_path / "m.xml", fast=True)

    assert (report.route, report.fallback) == ("validated", "dexpi 2.0")
    assert "naming DEXPI 2.0" in report.detail
    assert "models/2.0.1/" in (tmp_path / "m.xml").read_text(encoding="utf-8")


def test_a_dexpi_2_0_document_is_converted_to_2_0_1_without_fast(tmp_path):
    report = convert_file(REFERENCE_PIDS["2.0"], tmp_path / "m.xml")

    assert report.route == "validated"
    assert "models/2.0.1/" in (tmp_path / "m.xml").read_text(encoding="utf-8")


def test_strict_refuses_what_a_lenient_conversion_reports(tmp_path):
    with pytest.raises(ConversionRefusedError):
        convert_file(TENNESSEE_EASTMAN, tmp_path / "strict.json")
    assert not (tmp_path / "strict.json").exists()

    report = convert_file(TENNESSEE_EASTMAN, tmp_path / "lenient.json", strict=False)
    assert report.errors and (tmp_path / "lenient.json").exists()


@pytest.mark.parametrize(
    ("source", "target", "role"),
    [("model.yaml", "m.json", "source"), ("model.xml", "m.txt", "target")],
)
def test_a_file_whose_extension_is_no_format_is_refused(tmp_path, source, target, role):
    (tmp_path / source).write_bytes(REFERENCE_PIDS["2.0.1"].read_bytes())

    with pytest.raises(ValueError, match=f"The {role} .* is neither .xml nor .json"):
        convert_file(tmp_path / source, tmp_path / target)


def test_extensions_are_read_in_any_case_and_the_target_is_overwritten(tmp_path):
    source = tmp_path / "Model.XML"
    source.write_bytes(REFERENCE_PIDS["2.0.1"].read_bytes())
    target = tmp_path / "out.JSON"
    target.write_text("old", encoding="utf-8")

    convert_file(str(source), str(target))

    assert json.loads(target.read_text(encoding="utf-8"))["dexpiVersion"] == "2.0.1"
