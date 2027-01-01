"""Tests for the pyDEXPI CLI.

Uses ``typer.testing.CliRunner`` to invoke each command in-process and
verify exit codes, stdout output, and side-effects (created files).
"""

import json
import re
from pathlib import Path

import pytest

typer = pytest.importorskip(
    "typer", reason="CLI tests require the 'cli' extra (pip install pydexpi[cli])"
)

from typer.testing import CliRunner  # noqa: E402

from pydexpi.cli import app  # noqa: E402

#: The id production the DEXPI XML schema accepts, transcribed from the ``id-pattern`` entity
#: in ``data/DEXPI_XML_Schema.xsd``. Notably it admits no hyphen, which is what Proteus ids
#: conventionally contain.
_SCHEMA_ID = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")


#: Matches the ANSI escape sequences Rich writes when colour is enabled.
_ANSI = re.compile("\x1b\\[[0-9;]*m")


def _plain(output: str) -> str:
    """Strip ANSI styling from CLI output before matching text against it.

    Typer renders errors through Rich, whose highlighter styles option names -- so with colour
    enabled ``"--namespace-ids"`` is *not* a substring of the raw output, because escape codes sit
    inside the token. CI forces colour and a developer's terminal usually does not, which is
    exactly the kind of difference that makes a test pass locally and fail there.
    """
    return _ANSI.sub("", output)


def _illegal_ids(document: Path) -> list[str]:
    """Ids in *document* that the schema's id pattern rejects.

    The tests below check the pattern rather than validating the whole document: the file
    they convert, ``C01V04``, still writes one ``xsd:ID`` twice, which is a defect in
    the model rather than in the id spelling. Full schema validation over the corpus lives in
    ``tests/test_loaders/test_training_test_cases.py``.
    """
    from pydexpi.loaders.xml_parsing import parse_xml_file

    return [
        element.get("id")
        for element in parse_xml_file(document).getroot().iter()
        if element.get("id") is not None and not _SCHEMA_ID.match(element.get("id"))
    ]


runner = CliRunner()

# Reference P&ID that ships with the repository, and the same P&ID as pyDEXPI JSON. Both are
# DEXPI 2.0 documents: the XML declares 2.0.0 in its <Import>s, the JSON no "dexpiVersion".
REFERENCE_PID = Path(__file__).resolve().parents[2] / "data" / "reference_pid.xml"
REFERENCE_JSON = Path(__file__).resolve().parents[2] / "data" / "reference_pid.json"
# Proteus-format P&ID, which the direct converter cannot parse
PROTEUS_PID = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "dexpi_training_test_cases"
    / "C01V04-VER.EX01.xml"
)
# DEXPI 2.0 process models, which omit the mandatory Identifier on 78 % (CO2) and 92 % (TE) of
# the objects whose class requires it. Read as DEXPI 2.0.1, a strict load builds 146 objects from
# CO2 and refuses TE, which holds ten Compositions 2.0.1 has no owner for; a lenient one builds
# 959 and 843 (146 / 957 and 146 / 873 under the 2.0 classes; see
# test_convert_keeps_the_objects_strict_drops).
PROCESS_EXAMPLES = Path(__file__).resolve().parents[2] / "data" / "dexpi_process_examples"
CO2_ORIGINAL = PROCESS_EXAMPLES / "CO2 sequestration plant - Oslo" / "CO2TerminalExample.xml"
TE_ORIGINAL = (
    PROCESS_EXAMPLES / "Tennessee Eastman - Semantum export" / "TennesseeEastman-vpd-enriched.xml"
)
TE_CORRECTED = TE_ORIGINAL.with_name("TennesseeEastman-vpd-enriched-corrected.xml")
# A native DEXPI 2.0.1 process model: two streams and two information flows.
SYNTHETIC_PROCESS = (
    Path(__file__).resolve().parents[2] / "data" / "dexpi_2_0_1" / "synthetic_process.xml"
)


@pytest.fixture
def reference_pid_2_0_1(tmp_path) -> Path:
    """The reference P&ID declaring DEXPI 2.0.1, which is what ``--fast`` converts.

    ``data/reference_pid.xml`` declares 2.0.0 in its ``<Import>``s, and ``--fast`` refuses a
    DEXPI 2.0 document. Nothing in it differs between the two versions -- loading it converts
    nothing -- so the same document declaring 2.0.1 is a fair 2.0.1 source that still leaves
    most objects without an id, which is what the id-preservation tests need.
    """
    text = REFERENCE_PID.read_text(encoding="utf-8").replace("/models/2.0.0/", "/models/2.0.1/")
    assert text.count("/models/2.0.1/") == 2  # its Core and Plant imports
    path = tmp_path / "reference_pid_2_0_1.xml"
    path.write_text(text, encoding="utf-8", newline="")
    return path


def _counts(output: str) -> dict[str, int]:
    """The ``Name:   <number>`` lines of ``pydexpi info``, keyed by name."""
    counts = {}
    for line in output.splitlines():
        name, _, value = line.partition(":")
        number = value.split()[0] if value.split() else ""
        if number.isdigit():
            counts[name.strip()] = int(number)
    return counts


# ---------------------------------------------------------------------------
# Smoke / help tests
# ---------------------------------------------------------------------------


class TestHelp:
    """Verify that --help works for the main app and every sub-command."""

    def test_main_help(self):
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "pydexpi" in result.output.lower() or "Usage" in result.output

    @pytest.mark.parametrize(
        "cmd",
        [
            "info",
            "validate",
            "convert",
            "svg",
            "export-table",
            "export-graph",
            "diff",
            "git-projection",
        ],
    )
    def test_subcommand_help(self, cmd):
        result = runner.invoke(app, [cmd, "--help"])
        assert result.exit_code == 0


# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------

#: The DEXPI 2.0.1 release's reference P&ID, which loads strictly and validates without an issue.
REFERENCE_PID_2_0_1 = (
    Path(__file__).resolve().parents[2] / "data" / "dexpi_2_0_1" / "reference_pid.xml"
)


class TestValidate:
    """Tests for ``pydexpi validate``."""

    def test_clean_document_exits_zero(self):
        result = runner.invoke(app, ["validate", str(REFERENCE_PID_2_0_1)])
        assert result.exit_code == 0, result.output
        assert "0 issue(s), 0 loader entries" in result.output

    def test_dangling_reference_is_located_and_fails(self, tmp_path):
        text = REFERENCE_PID_2_0_1.read_text(encoding="utf-8")
        assert 'objects="#GlobeValve1"' in text
        broken = tmp_path / "dangling.xml"
        broken.write_text(
            text.replace('objects="#GlobeValve1"', 'objects="#DoesNotExist"', 1), encoding="utf-8"
        )
        result = runner.invoke(app, ["validate", str(broken)])
        assert result.exit_code == 1
        output = _plain(result.output)
        assert "DoesNotExist" in output
        assert f"{broken}:29: loader error" in output
        assert f"{broken}:29: Recommended pydexpi_operated_valve_reference_not_empty" in output

    def test_malformed_xml_is_reported_not_raised(self, tmp_path):
        broken = tmp_path / "truncated.xml"
        broken.write_text(REFERENCE_PID_2_0_1.read_text(encoding="utf-8")[:5000], encoding="utf-8")
        result = runner.invoke(app, ["validate", str(broken)])
        assert result.exit_code == 1
        assert "Not well-formed XML" in result.output
        assert f"{broken}: not loaded" in result.output

    def test_json_report_lists_each_file(self, tmp_path):
        broken = tmp_path / "truncated.xml"
        broken.write_text("<Model>", encoding="utf-8")
        result = runner.invoke(app, ["validate", "--json", str(REFERENCE_PID_2_0_1), str(broken)])
        assert result.exit_code == 1
        reports = json.loads(result.stdout)
        assert [report["loaded"] for report in reports] == [True, False]
        assert reports[0]["issues"] == [] and reports[0]["loader"] == []
        assert reports[1]["loader"][0]["level"] == "critical"
        assert reports[1]["loader"][0]["line"] == 1

    @pytest.mark.parametrize(
        ("level", "fail_on", "fails"),
        [
            ("Mandatory", "mandatory", True),
            ("Recommended", "mandatory", False),
            ("Recommended", "recommended", True),
            ("Optional", "recommended", False),
            ("Optional", "optional", True),
        ],
    )
    def test_fail_on_threshold(self, level, fail_on, fails):
        from pydexpi.cli import FailOn, _report_fails

        report = {"loaded": True, "loader": [], "issues": [{"level": level}]}
        assert _report_fails(report, FailOn(fail_on)) is fails

    def test_a_loader_error_fails_at_any_threshold(self):
        from pydexpi.cli import FailOn, _report_fails

        report = {"loaded": True, "loader": [{"level": "error"}], "issues": []}
        assert _report_fails(report, FailOn.optional)
        assert not _report_fails({**report, "loader": [{"level": "warning"}]}, FailOn.optional)

    def test_missing_file(self):
        result = runner.invoke(app, ["validate", "nonexistent.xml"])
        assert result.exit_code == 2


# ---------------------------------------------------------------------------
# info
# ---------------------------------------------------------------------------


class TestInfo:
    """Tests for ``pydexpi info``."""

    def test_info_reference_pid(self):
        result = runner.invoke(app, ["info", str(REFERENCE_PID)])
        assert result.exit_code == 0
        assert "Equipment:" in result.output
        assert "Piping network systems:" in result.output
        assert "Instruments:" in result.output

    def test_info_missing_file(self):
        result = runner.invoke(app, ["info", "nonexistent.xml"])
        assert result.exit_code != 0

    def test_info_counts_process_connections_by_kind(self):
        result = runner.invoke(app, ["info", str(TE_CORRECTED), "--lenient"])
        assert result.exit_code == 0, result.output
        counts = _counts(result.output)
        assert counts["Process steps"] == 40
        assert counts["Process connections"] == 43
        assert counts["Streams"] == 42
        assert counts["Energy flows"] == 1
        assert counts["Information flows"] == 0

    def test_a_plant_model_prints_no_process_section(self):
        result = runner.invoke(app, ["info", str(REFERENCE_PID)])
        assert "Process connections" not in result.output

    def test_a_model_with_only_energy_flows_prints_them(self, monkeypatch):
        """The section used to be keyed on streams, so energy flows alone printed nothing."""
        from pydexpi.toolkits import model_summary

        only_energy = model_summary.ModelSummary(
            conceptual_model_type="ProcessModel",
            equipment=(),
            instruments=(),
            piping_system_count=0,
            piping_segment_count=0,
            piping_component_count=0,
            process_step_count=0,
            process_connection_count=2,
            stream_count=0,
            energy_flow_count=2,
            information_flow_count=0,
            has_diagram=False,
            total_objects=2,
        )
        monkeypatch.setattr(model_summary, "summarize_model", lambda model: only_energy)
        result = runner.invoke(app, ["info", str(REFERENCE_PID)])
        assert result.exit_code == 0, result.output
        assert _counts(result.output)["Energy flows"] == 2


# ---------------------------------------------------------------------------
# convert
# ---------------------------------------------------------------------------


class TestConvert:
    """Tests for ``pydexpi convert``."""

    def test_convert_xml_to_json(self, tmp_path):
        out = tmp_path / "out.json"
        result = runner.invoke(app, ["convert", str(REFERENCE_PID), "-o", str(out)])
        assert result.exit_code == 0
        assert out.exists()
        assert out.stat().st_size > 0

    def test_convert_json_to_xml(self, tmp_path):
        """Round-trip: XML -> JSON -> XML."""
        json_out = tmp_path / "model.json"
        runner.invoke(app, ["convert", str(REFERENCE_PID), "-o", str(json_out)])
        assert json_out.exists()

        xml_out = tmp_path / "model.xml"
        result = runner.invoke(app, ["convert", str(json_out), "-o", str(xml_out)])
        assert result.exit_code == 0
        assert xml_out.exists()
        assert xml_out.stat().st_size > 0

    def test_convert_explicit_format(self, tmp_path):
        out = tmp_path / "output"
        result = runner.invoke(
            app,
            ["convert", str(REFERENCE_PID), "-o", str(out), "--format", "json"],
        )
        assert result.exit_code == 0
        # The CLI normalises the suffix to match --format, so output.json is written.
        assert (tmp_path / "output.json").exists()

    def test_convert_missing_file(self):
        result = runner.invoke(app, ["convert", "nope.xml", "-o", "out.json"])
        assert result.exit_code != 0

    def test_convert_fast_xml_to_json(self, tmp_path, reference_pid_2_0_1):
        """``--fast`` converts XML to JSON without building a model."""
        out = tmp_path / "fast.json"
        result = runner.invoke(app, ["convert", str(reference_pid_2_0_1), "-o", str(out), "--fast"])
        assert result.exit_code == 0
        assert out.exists()
        assert out.stat().st_size > 0
        assert "falling back" not in result.output
        # Like the XML it was converted from, the JSON declares its DEXPI version.
        assert json.loads(out.read_text(encoding="utf-8"))["dexpiVersion"] == "2.0.1"

    def test_convert_fast_json_to_xml(self, tmp_path, reference_pid_2_0_1):
        """``--fast`` round-trips XML -> JSON -> XML."""
        json_out = tmp_path / "fast.json"
        runner.invoke(app, ["convert", str(reference_pid_2_0_1), "-o", str(json_out), "--fast"])
        assert json_out.exists()

        xml_out = tmp_path / "fast.xml"
        result = runner.invoke(app, ["convert", str(json_out), "-o", str(xml_out), "--fast"])
        assert result.exit_code == 0
        assert xml_out.exists()
        assert xml_out.stat().st_size > 0
        assert "falling back" not in result.output

    def test_convert_writes_the_document_fast_writes(self, tmp_path, reference_pid_2_0_1):
        """Both routes write the source's ids and no others, the same on every run (#54)."""
        written = []
        for name, fast in (("default", []), ("again", []), ("fast", ["--fast"])):
            out = tmp_path / f"{name}.json"
            result = runner.invoke(
                app, ["convert", str(reference_pid_2_0_1), "-o", str(out), *fast]
            )
            assert result.exit_code == 0, result.output
            written.append(out.read_text(encoding="utf-8"))

        assert written[0] == written[1]
        assert json.loads(written[0]) == json.loads(written[2])

    def test_convert_writes_platform_independent_line_endings(self, tmp_path, reference_pid_2_0_1):
        """Neither conversion route translates line endings.

        The validated route goes through ``serializer.save`` and the fast route writes the
        converted string itself, so the two are separate write paths that had the same
        text-mode defect. Fixing only one would leave ``--fast`` emitting CRLF on Windows
        while the default route emitted LF for the same input.

        Inert on Linux, where ``os.linesep`` already is a line feed -- the Windows leg of
        the CI matrix is what exercises it.
        """
        default_out = tmp_path / "default.json"
        fast_out = tmp_path / "fast.json"
        default = runner.invoke(app, ["convert", str(reference_pid_2_0_1), "-o", str(default_out)])
        fast = runner.invoke(
            app, ["convert", str(reference_pid_2_0_1), "-o", str(fast_out), "--fast"]
        )

        assert default.exit_code == 0, default.output
        assert fast.exit_code == 0, fast.output
        # Without this the test would still pass if ``--fast`` degraded to the validated
        # route, which the previous assertion cannot see: the fallback is reported on stdout
        # and still exits 0, and the route it falls back to is the one already fixed. The
        # fast write path would then go entirely unexercised.
        assert "falling back" not in fast.output

        for out in (default_out, fast_out):
            assert out.exists(), f"{out.name} was not written"
            assert b"\r" not in out.read_bytes(), f"{out.name} carries carriage returns"

    @pytest.mark.parametrize(
        ("source", "declaration"),
        [
            pytest.param(REFERENCE_PID, "<Import>s naming DEXPI 2.0", id="xml-2.0.0-imports"),
            pytest.param(REFERENCE_JSON, 'no "dexpiVersion"', id="json-without-marker"),
        ],
    )
    def test_convert_fast_refuses_a_dexpi_2_0_source(self, tmp_path, source, declaration):
        """``--fast`` rewrites a document without converting it, so it refuses a DEXPI 2.0 one.

        Its output would declare DEXPI 2.0.1 over DEXPI 2.0 content. It does not fall back to
        the validated route either: the user asked for the document as-is, which a 2.0 source
        cannot give; the message names the version found and how to convert instead.
        """
        out = tmp_path / ("fast.json" if source.suffix == ".xml" else "fast.xml")
        result = runner.invoke(app, ["convert", str(source), "-o", str(out), "--fast"])

        assert result.exit_code == 1
        assert not out.exists()
        message = _plain(result.stderr)
        assert f"--fast cannot convert {source.name}" in message
        assert declaration in message
        assert "so it is DEXPI 2.0" in message
        assert "without --fast" in message

    def test_convert_without_fast_reads_a_dexpi_2_0_source_as_2_0_1(self, tmp_path):
        """The validated route converts what ``--fast`` refuses, and writes 2.0.1."""
        out = tmp_path / "converted.json"
        result = runner.invoke(app, ["convert", str(REFERENCE_JSON), "-o", str(out)])

        assert result.exit_code == 0, result.output
        assert json.loads(out.read_text(encoding="utf-8"))["dexpiVersion"] == "2.0.1"

    def test_convert_fast_falls_back_for_proteus(self, tmp_path):
        """``--fast`` on Proteus XML explains why, and still converts.

        The converter only handles tree-reference formats, so Proteus input must degrade to
        the validated route rather than failing. It is detected up front, so the message
        names the reason instead of surfacing the converter's "No Object element found in
        XML data", which explains nothing to a user.
        """
        out = tmp_path / "proteus.json"
        result = runner.invoke(app, ["convert", str(PROTEUS_PID), "-o", str(out), "--fast"])
        assert result.exit_code == 0
        assert "Proteus input cannot use --fast" in result.output
        assert "No Object element found" not in result.output
        assert out.exists()
        assert out.stat().st_size > 0

    def test_convert_proteus_to_json(self, tmp_path):
        """Proteus XML converts to DEXPI 2.0 JSON, and the result reloads as a model."""
        from pydexpi.loaders.public import load_json_file
        from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

        out = tmp_path / "proteus.json"
        result = runner.invoke(app, ["convert", str(PROTEUS_PID), "-o", str(out)])
        assert result.exit_code == 0
        assert out.exists()

        # The point of the conversion is a usable DEXPI 2.0 document, not just bytes.
        assert len(get_all_instances_in_model(load_json_file(out))) > 100

    def test_convert_proteus_to_xml_writes_schema_legal_ids(self, tmp_path):
        """Proteus to DEXPI XML writes a document the bundled schema accepts.

        Proteus ids such as ``Tank-1`` carry a hyphen, which the schema's id pattern forbids.
        The CLI used to write them through and warn that its own output did not validate; the
        serializer now maps them, so the file that lands validates and there is nothing to warn
        about.
        """
        out = tmp_path / "proteus.xml"
        result = runner.invoke(app, ["convert", str(PROTEUS_PID), "-o", str(out)])

        assert result.exit_code == 0
        assert out.exists()
        assert "Tank_1" in out.read_text(encoding="utf-8")
        assert _illegal_ids(out) == []
        assert "Warning" not in result.output

    def test_fast_xml_conversion_writes_schema_legal_ids_too(self, tmp_path):
        """``--fast`` is not a way around the mapping.

        The fast route never builds a model, so a model-based rewrite would have skipped it.
        A DEXPI JSON carrying hyphenated ids -- exactly what converting Proteus to JSON
        produces -- reaches XML through ``FormatConverter``, which writes through the same
        serialization element, so the ids are mapped there as well.
        """
        proteus_json = tmp_path / "from_proteus.json"
        first = runner.invoke(app, ["convert", str(PROTEUS_PID), "-o", str(proteus_json)])
        assert first.exit_code == 0
        assert "Tank-1" in proteus_json.read_text(encoding="utf-8")

        out = tmp_path / "fast.xml"
        result = runner.invoke(app, ["convert", str(proteus_json), "--fast", "-o", str(out)])

        assert result.exit_code == 0
        # The fast route was actually taken -- no fallback message.
        assert "falling back" not in result.output
        assert "Tank-1" not in out.read_text(encoding="utf-8")
        assert _illegal_ids(out) == []

    def test_json_output_keeps_the_source_ids(self, tmp_path):
        """The mapping belongs to the XML schema, so JSON is written with the ids the model
        carries -- which is what keeps a Proteus id traceable through a JSON conversion."""
        out = tmp_path / "proteus.json"
        result = runner.invoke(app, ["convert", str(PROTEUS_PID), "-o", str(out)])

        assert result.exit_code == 0
        assert "Tank-1" in out.read_text(encoding="utf-8")

    def test_uppercase_xml_suffix_is_normalised_to_the_written_file(self, tmp_path):
        """An uppercase ``.XML`` output must be announced as the file actually written.

        The serializers append a lowercase extension, so ``-o out.XML`` wrote ``out.xml``
        while announcing ``out.XML``, and a reader following the announcement on a
        case-sensitive filesystem found nothing there.

        Asserted on the echoed path rather than only on ``exists()``, so the test is
        meaningful on a case-insensitive filesystem too. Uppercase extensions are real in
        this domain: two files in the DEXPI 1.2 tier use ``.XML``.
        """
        result = runner.invoke(app, ["convert", str(PROTEUS_PID), "-o", str(tmp_path / "CASE.XML")])

        assert result.exit_code == 0
        assert (tmp_path / "CASE.xml").exists()
        assert "CASE.xml" in result.output
        assert "CASE.XML" not in result.output


# ---------------------------------------------------------------------------
# svg
# ---------------------------------------------------------------------------


class TestSvg:
    """Tests for ``pydexpi svg``."""

    def test_svg_default(self, tmp_path):
        out = tmp_path / "diagram.svg"
        result = runner.invoke(app, ["svg", str(REFERENCE_PID), "-o", str(out)])
        assert result.exit_code == 0
        assert out.exists()
        content = out.read_text(encoding="utf-8")
        assert "<svg" in content

    def test_svg_pretty(self, tmp_path):
        out = tmp_path / "pretty.svg"
        result = runner.invoke(app, ["svg", str(REFERENCE_PID), "-o", str(out), "--pretty"])
        assert result.exit_code == 0
        assert out.exists()

    def test_svg_missing_file(self):
        result = runner.invoke(app, ["svg", "missing.xml", "-o", "x.svg"])
        assert result.exit_code != 0


# ---------------------------------------------------------------------------
# export-table
# ---------------------------------------------------------------------------


class TestExportTable:
    """Tests for ``pydexpi export-table``."""

    def test_export_table_xlsx(self, tmp_path):
        out = tmp_path / "tables"
        result = runner.invoke(
            app,
            ["export-table", str(REFERENCE_PID), "-o", str(out)],
        )
        assert result.exit_code == 0
        # Should create an xlsx file
        xlsx_files = list(tmp_path.glob("*.xlsx"))
        assert len(xlsx_files) >= 1

    def test_export_table_csv(self, tmp_path):
        out = tmp_path / "tables"
        result = runner.invoke(
            app,
            [
                "export-table",
                str(REFERENCE_PID),
                "-o",
                str(out),
                "--format",
                "csv",
            ],
        )
        assert result.exit_code == 0
        csv_files = list(tmp_path.glob("*.csv"))
        assert len(csv_files) >= 1

    def test_export_table_json(self, tmp_path):
        out = tmp_path / "tables"
        result = runner.invoke(
            app,
            [
                "export-table",
                str(REFERENCE_PID),
                "-o",
                str(out),
                "--format",
                "json",
            ],
        )
        assert result.exit_code == 0
        json_files = list(tmp_path.glob("*.json"))
        assert len(json_files) >= 1

    def test_export_table_single_list(self, tmp_path):
        out = tmp_path / "equip"
        result = runner.invoke(
            app,
            [
                "export-table",
                str(REFERENCE_PID),
                "-o",
                str(out),
                "--list",
                "equipment",
                "--format",
                "csv",
            ],
        )
        assert result.exit_code == 0
        csv_files = list(tmp_path.glob("*.csv"))
        assert len(csv_files) >= 1

    def test_export_table_single_list_xlsx(self, tmp_path):
        """Regression: single-list xlsx used to crash on a sheet-name mismatch."""
        out = tmp_path / "equip"
        result = runner.invoke(
            app,
            [
                "export-table",
                str(REFERENCE_PID),
                "-o",
                str(out),
                "--list",
                "equipment",
                "--format",
                "xlsx",
            ],
        )
        assert result.exit_code == 0
        assert (tmp_path / "equip.xlsx").exists()

    def test_export_table_valve_list(self, tmp_path):
        out = tmp_path / "valves"
        result = runner.invoke(
            app,
            ["export-table", str(REFERENCE_PID), "-o", str(out), "-l", "valve", "-f", "csv"],
        )
        assert result.exit_code == 0
        assert (tmp_path / "valves.csv").exists()

    def test_export_table_language(self, tmp_path):
        out = tmp_path / "tabellen"
        result = runner.invoke(
            app,
            ["export-table", str(REFERENCE_PID), "-o", str(out), "--language", "de"],
        )
        assert result.exit_code == 0
        assert (tmp_path / "tabellen.xlsx").exists()

    def test_export_table_bad_language(self, tmp_path):
        result = runner.invoke(
            app,
            ["export-table", str(REFERENCE_PID), "-o", str(tmp_path / "t"), "--language", "fr"],
        )
        assert result.exit_code != 0

    def test_export_table_plain(self, tmp_path):
        out = tmp_path / "plain"
        result = runner.invoke(
            app,
            ["export-table", str(REFERENCE_PID), "-o", str(out), "--plain"],
        )
        assert result.exit_code == 0
        assert (tmp_path / "plain.xlsx").exists()

    def test_export_table_missing_file(self):
        result = runner.invoke(app, ["export-table", "nope.xml", "-o", "out"])
        assert result.exit_code != 0


# ---------------------------------------------------------------------------
# export-graph
# ---------------------------------------------------------------------------


class TestExportGraph:
    """Tests for ``pydexpi export-graph``."""

    def test_export_graph_graphml(self, tmp_path):
        out = tmp_path / "graph.graphml"
        result = runner.invoke(
            app,
            ["export-graph", str(REFERENCE_PID), "-o", str(out)],
        )
        assert result.exit_code == 0
        assert out.exists()
        assert out.stat().st_size > 0

    def test_export_graph_json(self, tmp_path):
        out = tmp_path / "graph.json"
        result = runner.invoke(
            app,
            [
                "export-graph",
                str(REFERENCE_PID),
                "-o",
                str(out),
                "--format",
                "json",
            ],
        )
        assert result.exit_code == 0
        assert out.exists()

    @pytest.mark.parametrize("level", ["complete", "process", "conceptual"])
    def test_export_graph_levels(self, tmp_path, level):
        out = tmp_path / f"graph_{level}.graphml"
        result = runner.invoke(
            app,
            [
                "export-graph",
                str(REFERENCE_PID),
                "-o",
                str(out),
                "--level",
                level,
            ],
        )
        assert result.exit_code == 0
        assert out.exists()

    def test_export_graph_missing_file(self):
        result = runner.invoke(app, ["export-graph", "nope.xml", "-o", "graph.graphml"])
        assert result.exit_code != 0

    def test_the_level_option_offers_every_graph_level(self):
        """``--level`` is an enum of its own; it must name exactly the registry's levels."""
        from pydexpi.cli import GraphLevel
        from pydexpi.loaders.graph_loader import GRAPH_LEVELS

        assert [level.value for level in GraphLevel] == list(GRAPH_LEVELS)

    @pytest.mark.parametrize("fmt", ["graphml", "json"])
    def test_export_graph_process_flow_keeps_connection_ids(self, tmp_path, fmt):
        """A process model at ``process_flow``: one edge per connection, keyed by its id, and
        the delegation and measures edges under keys of their own; a control loop is a
        node over its activities."""
        import networkx as nx

        out = tmp_path / f"flow.{fmt}"
        result = runner.invoke(
            app,
            [
                "export-graph",
                str(SYNTHETIC_PROCESS),
                "-o",
                str(out),
                "-l",
                "process_flow",
                "-f",
                fmt,
            ],
        )
        assert result.exit_code == 0, result.output

        if fmt == "graphml":
            graph = nx.read_graphml(out, force_multigraph=True)
            keys = {k: d["kind"] for *_, k, d in graph.edges(keys=True, data=True)}
            nodes = dict(graph.nodes(data=True))
        else:
            data = json.loads(out.read_text(encoding="utf-8"))
            assert data["graph"]["graph_level"] == "process_flow"
            keys = {edge["key"]: edge["kind"] for edge in data["edges"]}
            nodes = {node["id"]: node for node in data["nodes"]}
        assert {key for key, kind in keys.items() if kind == "ProcessConnection"} == {
            "Stream_Feed",
            "Stream_Bottoms",
            "InformationFlow_TrayPressure",
            "InformationFlow_FeedSignal",
        }
        assert {key: kind for key, kind in keys.items() if kind in ("delegation", "measures")} == {
            "delegation.Port_StrippingFeed": "delegation",
            "measures.Activity_PT101.Detail_FeedTray": "measures",
        }
        # The control loop is a node with its own data, over the activity it composes:
        # until then the file held its id once, and neither its identifier nor its label.
        loop = nodes["InstrumentationSystem_PIC101"]
        assert (loop["kind"], loop["identifier"], loop["dexpiLabel"]) == (
            "InstrumentationSystemActivity",
            "PIC-101",
            "Feed tray pressure loop",
        )
        assert {key for key, kind in keys.items() if kind == "hierarchy"} == {
            "subProcessSteps.Step_StrippingSection",
            "processStepDetails.Detail_FeedTray",
            "instrumentationActivities.Activity_PT101",
        }

    @pytest.mark.parametrize("level", ["complete", "process", "conceptual"])
    def test_export_graph_json_records_level_and_provenance(self, tmp_path, level):
        """node_link_data carries graph.graph under a "graph" key."""
        import json

        out = tmp_path / f"graph_{level}.json"
        result = runner.invoke(
            app,
            ["export-graph", str(REFERENCE_PID), "-o", str(out), "-l", level, "-f", "json"],
        )
        assert result.exit_code == 0

        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["graph"]["graph_level"] == level
        assert data["graph"]["projectName"] == "a project"
        assert all(node["graph_level"] == level for node in data["nodes"])

    def test_export_graph_graphml_normalises_enum_attributes(self, tmp_path, monkeypatch):
        """This route builds its own graph and calls ``nx.write_graphml`` directly, so it
        needs the same boundary check as ``export_graphml_bytes`` -- otherwise one enum
        attribute costs the whole document here with no clue which attribute it was."""
        import enum

        import pydexpi.loaders.public as public_api

        class Level(enum.StrEnum):
            FLOWSHEET = "flowsheet"

        original = public_api.get_graph

        def poisoned(*args, **kwargs):
            graph = original(*args, **kwargs)
            graph.nodes[next(iter(graph.nodes))]["graph_level"] = Level.FLOWSHEET
            return graph

        monkeypatch.setattr(public_api, "get_graph", poisoned)
        out = tmp_path / "poisoned.graphml"

        result = runner.invoke(app, ["export-graph", str(REFERENCE_PID), "-o", str(out)])

        assert result.exit_code == 0, result.output
        assert "flowsheet" in out.read_text(encoding="utf-8")

    def test_export_graph_can_namespace_ids(self, tmp_path):
        """`--namespace-ids` gives GraphML the identity the Neo4j export uses."""
        import networkx as nx

        out = tmp_path / "ns.graphml"
        result = runner.invoke(
            app,
            [
                "export-graph",
                str(REFERENCE_PID),
                "-o",
                str(out),
                "-l",
                "conceptual",
                "--namespace-ids",
            ],
        )

        assert result.exit_code == 0, result.output
        graph = nx.read_graphml(str(out))
        assert graph.number_of_nodes() > 0
        for node, attrs in graph.nodes(data=True):
            assert node == f"conceptual:{attrs['sourceId']}"

    def test_export_graph_ids_are_bare_without_the_flag(self, tmp_path):
        import networkx as nx

        out = tmp_path / "bare.graphml"
        result = runner.invoke(
            app, ["export-graph", str(REFERENCE_PID), "-o", str(out), "-l", "conceptual"]
        )

        assert result.exit_code == 0
        assert all(":" not in node for node in nx.read_graphml(str(out)).nodes)

    def test_export_graph_json_is_namespaced_too(self, tmp_path):
        """node-link JSON has node ids as well, so an option that only reached the GraphML branch
        would silently do nothing here."""
        out = tmp_path / "ns.json"
        result = runner.invoke(
            app,
            [
                "export-graph",
                str(REFERENCE_PID),
                "-o",
                str(out),
                "-l",
                "conceptual",
                "--format",
                "json",
                "--namespace-ids",
                "--id-namespace",
                "model-a",
            ],
        )

        assert result.exit_code == 0, result.output
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["nodes"]
        for node in data["nodes"]:
            assert node["id"].startswith("model-a:conceptual:")
            assert node["id"].endswith(node["sourceId"])

    def test_export_graph_namespace_without_the_flag_is_refused(self, tmp_path):
        """Silently dropping the namespace is the failure namespacing exists to prevent."""
        result = runner.invoke(
            app,
            [
                "export-graph",
                str(REFERENCE_PID),
                "-o",
                str(tmp_path / "x.graphml"),
                "--id-namespace",
                "model-a",
            ],
        )

        assert result.exit_code != 0
        assert "--namespace-ids" in _plain(result.output)

    @pytest.mark.parametrize("level", ["complete", "process", "conceptual"])
    def test_export_graph_graphml_records_level(self, tmp_path, level):
        """write_graphml serialises graph.graph as <data> under <graph>."""
        import networkx as nx

        out = tmp_path / f"graph_{level}.graphml"
        result = runner.invoke(
            app,
            ["export-graph", str(REFERENCE_PID), "-o", str(out), "-l", level],
        )
        assert result.exit_code == 0

        graph = nx.read_graphml(str(out))
        assert graph.graph["graph_level"] == level
        assert graph.graph["projectName"] == "a project"


# ---------------------------------------------------------------------------
# diff / git-projection
# ---------------------------------------------------------------------------


@pytest.fixture()
def revision(tmp_path):
    """The reference P&ID as JSON (stable ids), and a revision of it.

    The revision is the saved document ``reference_pid_json_revision`` (one tag set to RETAGGED
    and a tank T-777 added).
    """
    import shutil

    from tests.fixtures import fixture_path

    old = tmp_path / "A.json"
    shutil.copy(REFERENCE_JSON, old)
    new = tmp_path / "B.json"
    shutil.copy(fixture_path("reference_pid_json_revision"), new)
    return old, new


class TestConnectivityDiff:
    """Tests for ``pydexpi diff --connectivity``."""

    @pytest.fixture()
    def c01v04_path(self, training_test_cases_dir):
        return str(training_test_cases_dir / "C01V04-VER.EX01.xml")

    def test_json_is_a_connectivity_diff(self, c01v04_path):
        from pydexpi.diff import ConnectivityDiff

        result = runner.invoke(app, ["diff", c01v04_path, c01v04_path, "--connectivity", "--json"])
        assert result.exit_code == 0, result.output
        parsed = ConnectivityDiff.model_validate_json(result.stdout)
        assert not parsed.has_changes

    def test_identical_models_pass_exit_code(self, c01v04_path):
        result = runner.invoke(
            app, ["diff", c01v04_path, c01v04_path, "--connectivity", "--exit-code"]
        )
        assert result.exit_code == 0, result.output
        assert "0 added, 0 removed, 0 rewired" in result.output

    def test_conflicts_with_patch(self, c01v04_path):
        result = runner.invoke(app, ["diff", c01v04_path, c01v04_path, "--connectivity", "--patch"])
        assert result.exit_code != 0

    def test_default_method_matches_query_on_training_case(self, c01v04_path):
        base = ["diff", c01v04_path, c01v04_path, "--connectivity", "--json"]
        default = runner.invoke(app, base)
        query = runner.invoke(app, [*base, "--connectivity-method", "query"])
        assert default.exit_code == 0 and query.exit_code == 0, default.output
        assert default.stdout == query.stdout

    def test_method_needs_connectivity(self, c01v04_path):
        result = runner.invoke(
            app, ["diff", c01v04_path, c01v04_path, "--connectivity-method", "piping-toolkit"]
        )
        assert result.exit_code != 0

    def test_unknown_method_is_rejected(self, c01v04_path):
        result = runner.invoke(
            app, ["diff", c01v04_path, c01v04_path, "--connectivity", "--connectivity-method", "x"]
        )
        assert result.exit_code != 0


class TestProjectionDiff:
    """Tests for ``pydexpi diff --projection``."""

    @pytest.fixture()
    def c01v04_path(self, training_test_cases_dir):
        return str(training_test_cases_dir / "C01V04-VER.EX01.xml")

    def test_reloaded_xml_has_no_projection_changes(self, c01v04_path):
        # Each load re-mints the XML ids, so the id diff sees every object as changed while the
        # projection, keyed by content and location, sees none.
        by_id = runner.invoke(app, ["diff", c01v04_path, c01v04_path, "--exit-code"])
        assert by_id.exit_code == 1, by_id.output

        result = runner.invoke(
            app, ["diff", c01v04_path, c01v04_path, "--projection", "--exit-code"]
        )
        assert result.exit_code == 0, result.output
        assert "No differences." in result.output

    def test_conflicts_with_json(self, c01v04_path):
        result = runner.invoke(app, ["diff", c01v04_path, c01v04_path, "--projection", "--json"])
        assert result.exit_code != 0


class TestDiffChain:
    """Tests for ``pydexpi diff --chain``."""

    def test_counts_each_transition_and_the_total(self, revision):
        old, new = map(str, revision)
        result = runner.invoke(app, ["diff", "--chain", old, new, old, "--projection", "--json"])
        assert result.exit_code == 0, result.output
        payload = json.loads(result.stdout)
        forth, back = payload["transitions"]
        assert (forth["old"], forth["new"]) == (old, new)
        assert (back["old"], back["new"]) == (new, old)
        assert forth["added"] == back["removed"] > 0
        assert forth["modified"] == back["modified"] > 0
        assert payload["total"]["added"] == forth["added"] + back["added"]

    def test_counts_match_the_pairwise_diff(self, revision):
        from pydexpi.diff import DiffResult

        old, new = map(str, revision)
        pair = runner.invoke(app, ["diff", old, new, "--semantic-only", "--json"])
        expected = DiffResult.model_validate_json(pair.stdout)
        chain = runner.invoke(app, ["diff", "--chain", old, new, "--semantic-only", "--json"])
        counts = json.loads(chain.stdout)["total"]
        assert counts["added"] == len(expected.added_objects)
        assert counts["removed"] == len(expected.removed_objects)
        assert counts["moved"] == len(expected.moved_objects)
        assert counts["modified"] == len(expected.modified_objects)

    def test_list_file_is_relative_to_itself(self, revision):
        old, new = revision
        listing = old.parent / "revisions.txt"
        listing.write_text(f"# oldest first\n{old.name}\n\n  {new.name}\n", encoding="utf-8")
        result = runner.invoke(app, ["diff", "--chain", str(listing), "--projection"])
        assert result.exit_code == 0, result.output
        header, transition, total = result.output.splitlines()
        assert header.split() == ["added", "removed", "modified", "rewired"]
        assert transition.startswith("A.json -> B.json ")
        assert total.split()[1:] == transition.split()[3:]

    def test_exit_code(self, revision):
        old, new = map(str, revision)
        same = ["diff", "--chain", old, old, old, "--exit-code"]
        assert runner.invoke(app, same).exit_code == 0
        assert runner.invoke(app, [*same, "--projection"]).exit_code == 0
        assert runner.invoke(app, ["diff", "--chain", old, old, new, "--exit-code"]).exit_code == 1

    @pytest.mark.parametrize(
        "option",
        [
            ["--patch"],
            ["--order"],
            ["--connectivity"],
            ["--connectivity-method", "query"],
            ["--connectivity-key", "tag"],
            ["--report", "category"],
            ["--svg-output", "out.svg"],
        ],
    )
    def test_refuses_options_of_the_other_views(self, revision, option):
        old, new = map(str, revision)
        result = runner.invoke(app, ["diff", "--chain", old, new, "--projection", *option])
        assert result.exit_code == 2
        assert option[0] in _plain(result.output)

    def test_usage_errors(self, revision, tmp_path):
        old, new = map(str, revision)
        short = tmp_path / "short.txt"
        short.write_text("A.json\n", encoding="utf-8")
        broken = tmp_path / "broken.txt"
        broken.write_text("A.json\nmissing.json\n", encoding="utf-8")
        for arguments, message in (
            (["--chain", old], "at least two"),
            (["--chain", str(short)], "at least two"),
            (["--chain", str(broken)], "not found"),
            (["--chain", str(tmp_path / "none.txt")], "not found"),
            ([old], "Expected two models"),
            ([old, new, old], "--chain"),
        ):
            result = runner.invoke(app, ["diff", *arguments])
            assert result.exit_code == 2, arguments
            assert message in _plain(result.output), arguments


class TestDiff:
    """Tests for ``pydexpi diff``."""

    def test_human_summary(self, revision):
        old, new = revision
        result = runner.invoke(app, ["diff", str(old), str(new)])
        assert result.exit_code == 0, result.output
        assert "Modified" in result.output and "RETAGGED" in result.output
        assert "added" in result.output.splitlines()[-1]

    def test_json_is_a_diff_result(self, revision):
        from pydexpi.diff import DiffResult

        old, new = revision
        result = runner.invoke(app, ["diff", str(old), str(new), "--json"])
        assert result.exit_code == 0
        parsed = DiffResult.model_validate_json(result.stdout)
        assert parsed.matching == "id" and parsed.has_changes

    def test_semantic_only_drops_graphics(self, revision):
        old, new = revision
        result = runner.invoke(app, ["diff", str(old), str(new), "--json", "--semantic-only"])
        payload = json.loads(result.stdout)
        entries = payload["added_objects"] + payload["modified_objects"]
        assert entries and {entry["domain"] for entry in entries} == {"conceptual"}

    def test_exit_code(self, revision):
        old, new = revision
        assert runner.invoke(app, ["diff", str(old), str(new), "--exit-code"]).exit_code == 1
        assert runner.invoke(app, ["diff", str(old), str(old), "--exit-code"]).exit_code == 0

    def test_report_category(self, revision):
        old, new = revision
        result = runner.invoke(app, ["diff", str(old), str(new), "--report", "category"])
        assert result.exit_code == 0, result.output
        lines = result.output.splitlines()
        assert lines[0] == "Engineering category report"
        assert "added" in lines[1]

    def test_report_is_not_the_default(self, revision):
        old, new = revision
        result = runner.invoke(app, ["diff", str(old), str(new)])
        assert result.exit_code == 0
        assert "Engineering category report" not in result.output

    def test_report_category_depth(self, revision):
        old, new = revision
        d1 = runner.invoke(
            app, ["diff", str(old), str(new), "--report", "category", "--depth", "1"]
        )
        d3 = runner.invoke(
            app, ["diff", str(old), str(new), "--report", "category", "--depth", "3"]
        )
        assert d1.exit_code == 0 and d3.exit_code == 0
        assert "->" not in d1.output  # summary only, no attribute deltas
        assert len(d3.output) > len(d1.output)

    def test_report_category_exit_code(self, revision):
        old, new = revision
        result = runner.invoke(
            app,
            ["diff", str(old), str(new), "--report", "category", "--exit-code"],
        )
        assert result.exit_code == 1

    def test_report_category_with_projection(self, revision):
        old, new = revision
        result = runner.invoke(
            app,
            ["diff", str(old), str(new), "--report", "category", "--projection", "--semantic-only"],
        )
        assert result.exit_code == 0, result.output
        lines = result.output.splitlines()
        assert lines[0] == "Engineering category report"
        assert "added" in lines[1]
        # Projection has no moved objects, so the header lists exactly three counts
        # ("moved" is a substring of "removed", so match the whole line).
        assert re.fullmatch(r"\s+\d+ added, \d+ removed, \d+ modified", lines[1])

    def test_report_category_projection_exit_code(self, revision):
        old, new = revision
        result = runner.invoke(
            app,
            ["diff", str(old), str(new), "--report", "category", "--projection", "--exit-code"],
        )
        assert result.exit_code == 1

    def test_report_unknown_kind(self, revision):
        old, new = revision
        result = runner.invoke(app, ["diff", str(old), str(new), "--report", "nope"])
        assert result.exit_code == 2
        assert "--report must be one of: category, svg" in _plain(result.output)

    # --report svg: an automatic redline of the revision, computed by the semantic
    # projection diff and drawn as one overlay of the new diagram (added objects green,
    # removed objects red, modified attributes yellow).

    def test_report_svg_requires_projection(self, revision):
        old, new = revision
        result = runner.invoke(app, ["diff", str(old), str(new), "--report", "svg"])
        assert result.exit_code == 2
        assert "--report svg" in _plain(result.output) and "--projection" in _plain(result.output)

    def test_report_svg_writes_an_overlay(self, revision, tmp_path):
        old, new = revision
        out = tmp_path / "redline.svg"
        result = runner.invoke(
            app,
            [
                "diff",
                str(old),
                str(new),
                "--projection",
                "--report",
                "svg",
                "--svg-output",
                str(out),
            ],
        )
        assert result.exit_code == 0, result.output
        assert out.is_file()
        svg = out.read_text(encoding="utf-8")
        # The revision retags one item and adds an (undrawn) tank: the retag shows as yellow
        # (modified attributes), so the overlay carries the modified color and reports counts.
        assert svg.startswith("<?xml")
        assert "#d9a400" in svg
        assert "Redline:" in result.output
        assert "modified 3" in result.output

    def test_report_svg_default_name(self, revision, tmp_path, monkeypatch):
        old, new = revision
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)
        result = runner.invoke(app, ["diff", str(old), str(new), "--projection", "--report", "svg"])
        assert result.exit_code == 0, result.output
        # The default is the old model's path with a .redline.svg suffix, not the working dir.
        assert old.with_suffix(".redline.svg").is_file()
        assert not list(elsewhere.iterdir())

    def test_report_svg_exit_code(self, revision):
        old, new = revision
        result = runner.invoke(
            app, ["diff", str(old), str(new), "--projection", "--report", "svg", "--exit-code"]
        )
        assert result.exit_code == 1

    @pytest.mark.parametrize("flag", ["--json", "--patch", "--connectivity"])
    def test_report_excluded(self, revision, flag):
        old, new = revision
        result = runner.invoke(app, ["diff", str(old), str(new), "--report", "category", flag])
        assert result.exit_code == 2
        assert "cannot be combined" in _plain(result.output)

    def test_exit_code_tracks_ordered_lists(self, tmp_path):
        """A reordered segment is a change, so --exit-code must call it one, with or without
        --order; reordering an unordered list is no difference."""
        import shutil

        from pydexpi.loaders.json_serializer import JsonSerializer
        from pydexpi.loaders.public import load_json_file

        old = tmp_path / "A.json"
        shutil.copy(REFERENCE_JSON, old)
        model = load_json_file(old)
        segment = next(
            segment
            for system in model.conceptualModel.pipingNetworkSystems
            for segment in system.segments
            if len(segment.connections) > 1
        )
        segment.connections.reverse()
        JsonSerializer().save(model, tmp_path, "B.json")
        new = tmp_path / "B.json"

        assert runner.invoke(app, ["diff", str(old), str(new), "--exit-code"]).exit_code == 1
        assert (
            runner.invoke(app, ["diff", str(old), str(new), "--exit-code", "--order"]).exit_code
            == 1
        )
        # --exit-code changes the status only, never what is printed: --order is still what
        # shows flow order, in text and in JSON.
        plain = runner.invoke(app, ["diff", str(old), str(new)]).output
        assert "0 modified" in plain
        assert runner.invoke(app, ["diff", str(old), str(new), "--exit-code"]).output == plain
        as_json = runner.invoke(app, ["diff", str(old), str(new), "--json", "--exit-code"])
        assert as_json.exit_code == 1
        payload = json.loads(as_json.stdout)
        assert payload["track_order"] is False and not payload["modified_objects"]

        unordered = load_json_file(old)
        unordered.conceptualModel.taggedPlantItems.reverse()
        JsonSerializer().save(unordered, tmp_path, "C.json")
        same = tmp_path / "C.json"
        assert runner.invoke(app, ["diff", str(old), str(same), "--exit-code"]).exit_code == 0

    @pytest.mark.parametrize("option", ["--semantic-only", "--order"])
    def test_patch_refuses_options_it_would_ignore(self, revision, option):
        """A patch is always the whole change; a filter it cannot honour is an error, not a
        silently full patch."""
        old, new = revision
        result = runner.invoke(app, ["diff", str(old), str(new), "--patch", option])
        assert result.exit_code != 0
        assert "whole change" in _plain(result.output)

    def test_json_and_patch_are_exclusive(self, revision):
        old, new = revision
        result = runner.invoke(app, ["diff", str(old), str(new), "--json", "--patch"])
        assert result.exit_code != 0


class TestGitProjection:
    """Tests for ``pydexpi git-projection``."""

    def test_writes_lf_utf8_text(self):
        old = REFERENCE_JSON
        result = runner.invoke(app, ["git-projection", str(old), "--id-policy", "all"])
        assert result.exit_code == 0
        assert result.stdout_bytes.startswith(b"# pydexpi-projection 4\n")
        assert b"\r\n" not in result.stdout_bytes

    def test_matches_the_library(self):
        from pydexpi.loaders.public import load_json_file
        from pydexpi.versioning import model_to_projection

        old = REFERENCE_JSON
        result = runner.invoke(app, ["git-projection", str(old), "--no-graphics"])
        expected = model_to_projection(load_json_file(old), include_graphics=False)
        assert result.stdout_bytes.decode("utf-8") == expected

    def test_output_file(self, tmp_path):
        old = REFERENCE_JSON
        out = tmp_path / "A.projection.txt"
        result = runner.invoke(app, ["git-projection", str(old), "-o", str(out)])
        assert result.exit_code == 0
        assert out.read_bytes().startswith(b"# pydexpi-projection 4")

    def test_a_model_with_a_duplicate_id_fails_with_one_line(self, tmp_path):
        """A lenient load keeps two objects that share an id (Tennessee Eastman's file has
        several); the projection cannot address them, and says so instead of a traceback."""
        from pydexpi.loaders import JsonSerializer
        from pydexpi.pydexpi_classes import EngineeringModel, PlantModel, Tank

        model = EngineeringModel(
            conceptualModel=PlantModel(
                taggedPlantItems=[Tank(id="Twin", tagName="T-1"), Tank(id="Twin", tagName="T-2")]
            )
        )
        JsonSerializer().save(model, tmp_path, "twins.json")

        result = runner.invoke(app, ["git-projection", str(tmp_path / "twins.json")])

        assert result.exit_code == 1
        assert result.exception is None or isinstance(result.exception, SystemExit)
        assert "Cannot project twins.json: Two different objects carry the id 'Twin'." in (
            result.stderr
        )


# ---------------------------------------------------------------------------
# --lenient
# ---------------------------------------------------------------------------

#: Every core command that loads a model, with the arguments that reach its load. ``{model}`` is
#: replaced by the input file.
LOADING_COMMANDS = {
    "info": ["info", "{model}"],
    "validate": ["validate", "{model}"],
    "convert": ["convert", "{model}", "-o", "{tmp}/out.json"],
    "svg": ["svg", "{model}", "-o", "{tmp}/out.svg"],
    "export-table": ["export-table", "{model}", "-o", "{tmp}/out"],
    "export-graph": ["export-graph", "{model}", "-o", "{tmp}/out.graphml"],
    "diff": ["diff", "{model}", "{model}"],
    "git-projection": ["git-projection", "{model}"],
}


class TestLenient:
    """``--lenient`` is ``strict=False``: process exports keep the objects that omit Identifier."""

    @pytest.fixture()
    def recorded(self, monkeypatch):
        """Record the ``strict`` each load is made with, and hand back an empty model.

        The commands go on to fail or write nothing on an empty model; only the load matters.
        """
        from pydexpi.loaders import public
        from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel

        calls = []

        def fake_load(content, *, strict=True, schema_registry=None):
            calls.append(strict)
            return public.LoadReport(model=EngineeringModel(), errors=())

        monkeypatch.setattr(public, "load_xml_with_report", fake_load)
        monkeypatch.setattr(public, "load_json_with_report", fake_load)
        return calls

    @staticmethod
    def _argv(command: str, model: Path, tmp_path: Path) -> list[str]:
        (tmp_path / "patch.json").write_text("{}", encoding="utf-8")
        return [arg.format(model=model, tmp=tmp_path) for arg in LOADING_COMMANDS[command]]

    def test_every_command_taking_it_is_listed(self, monkeypatch):
        """So the parametrized tests below cover each one: the core's commands, without any
        installed plug-in."""
        import inspect

        from pydexpi import cli

        monkeypatch.setattr(cli, "discover_plugins", lambda group: [])
        taking = {
            command.name or command.callback.__name__.replace("_", "-")
            for command in cli.build_app().registered_commands
            if "lenient" in inspect.signature(command.callback).parameters
        }
        assert taking == set(LOADING_COMMANDS)

    @pytest.mark.parametrize("command", sorted(LOADING_COMMANDS))
    def test_every_loading_command_offers_it(self, command):
        result = runner.invoke(app, [command, "--help"])
        assert "--lenient" in _plain(result.output)

    @pytest.mark.parametrize("command", sorted(LOADING_COMMANDS))
    def test_it_loads_with_strict_false(self, command, recorded, tmp_path):
        runner.invoke(app, [*self._argv(command, REFERENCE_PID, tmp_path), "--lenient"])
        assert recorded and set(recorded) == {False}
        if command == "diff":
            assert recorded == [False, False]

    @pytest.mark.parametrize("command", sorted(LOADING_COMMANDS))
    def test_default_stays_strict(self, command, recorded, tmp_path):
        runner.invoke(app, self._argv(command, REFERENCE_PID, tmp_path))
        assert recorded and set(recorded) == {True}

    def test_json_input_is_lenient_too(self, recorded):
        runner.invoke(app, ["info", str(REFERENCE_JSON), "--lenient"])
        assert recorded == [False]

    def test_it_says_how_many_issues_the_loader_recorded(self):
        """The registry is not printed, but ``--lenient`` says on stderr how much it holds.

        TE read leniently as DEXPI 2.0.1 records 284 entries: 169 errors -- 159 for objects kept
        without a mandatory attribute, and 10 for the Compositions DEXPI 2.0.1 has no owner for,
        each carrying its data -- 24 INFO entries for what the 2.0 -> 2.0.1 conversion renamed and
        moved, and 91 warnings.
        """
        result = runner.invoke(app, ["info", str(TE_ORIGINAL), "--lenient"])
        assert result.exit_code == 0, result.output
        # 261 (error: 170, warning: 91) before the 2.0.1 classes, and 287 (error: 181, warning:
        # 106) on them without the 2.0 conversion: the same deltas as the registry pins in
        # test_process_model_loading.py::TestDexpi20FilesReadAsDexpi201, which account for them
        # entry by entry.
        assert result.stderr.splitlines() == [
            (
                "--lenient: the loader recorded 284 issue(s) for TennesseeEastman-vpd-enriched.xml "
                "(error: 169, info: 24, warning: 91); "
                "pydexpi.loaders.public.load_xml_with_report returns them."
            )
        ]
        assert "--lenient" not in result.stdout

    def test_it_names_the_json_reader_for_json_input(self):
        result = runner.invoke(app, ["info", str(REFERENCE_JSON), "--lenient"])
        assert result.exit_code == 0, result.output
        assert result.stderr.splitlines() == [
            (
                "--lenient: the loader recorded 0 issue(s) for reference_pid.json; "
                "pydexpi.loaders.public.load_json_with_report returns them."
            )
        ]

    def test_a_strict_load_that_loses_nothing_prints_no_count(self):
        for document in (REFERENCE_PID, REFERENCE_JSON):
            result = runner.invoke(app, ["info", str(document)])
            assert result.exit_code == 0, result.output
            assert result.stderr == ""

    def test_a_strict_load_says_so_when_the_loader_left_something_out(self):
        """A strict load of the CO2 terminal drops the objects without their mandatory
        Identifier, an ERROR each. The command printed nothing about it."""
        result = runner.invoke(app, ["info", str(CO2_ORIGINAL)])
        assert result.exit_code == 0, result.output
        assert result.stderr.splitlines() == [
            (
                "the loader recorded 1117 issue(s) for CO2TerminalExample.xml "
                "(error: 460, info: 2, warning: 655); "
                "pydexpi.loaders.public.load_xml_with_report returns them."
            )
        ]
        assert "the loader recorded" not in result.stdout

    def test_a_strict_load_with_no_entry_above_warning_prints_no_count(self, monkeypatch):
        """INFO and WARNING lose no DEXPI data, so they are not worth a line."""
        from pydexpi.loaders import public
        from pydexpi.loaders.error_registry import ErrorLevels, ErrorRegistryEntry

        real = public.load_xml_with_report

        def with_a_warning(content, *, strict=True, **options):
            report = real(content, strict=strict, **options)
            entry = ErrorRegistryEntry(message="a note", level=ErrorLevels.WARNING)
            return public.LoadReport(model=report.model, errors=(*report.errors, entry))

        monkeypatch.setattr(public, "load_xml_with_report", with_a_warning)
        result = runner.invoke(app, ["info", str(REFERENCE_PID)])
        assert result.exit_code == 0, result.output
        assert result.stderr == ""

    def test_convert_says_what_a_json_document_read_in_part_left_out(self, tmp_path):
        """A JSON document whose structure is wrong is read from the rest, and `convert`
        writes that. It exits 0, and says on stderr that the loader recorded errors."""
        document = json.loads(REFERENCE_JSON.read_text(encoding="utf-8"))
        document["composition"]["conceptualModel"]["composition"] = ["garbage"]
        broken = tmp_path / "broken.json"
        broken.write_text(json.dumps(document), encoding="utf-8")

        result = runner.invoke(app, ["convert", str(broken), "-o", str(tmp_path / "out.xml")])

        assert result.exit_code == 0, result.output
        (line,) = result.stderr.splitlines()
        assert line.startswith("the loader recorded ")
        assert " for broken.json (error: " in line
        assert line.endswith("pydexpi.loaders.public.load_json_with_report returns them.")

    def test_a_refused_strict_load_says_why_and_fails(self):
        """TE holds ten Compositions DEXPI 2.0.1 has no owner for; strict loading refuses it.

        The reason goes to stderr, with every orphan and how to load it anyway, and the command
        fails instead of describing a model it did not load.
        """
        result = runner.invoke(app, ["info", str(TE_ORIGINAL)])

        assert result.exit_code == 1
        assert result.stdout == ""
        message = _plain(result.stderr)
        assert message.startswith("TennesseeEastman-vpd-enriched.xml: Not loaded:")
        assert all(f"'Composition{n}'" in message for n in range(2, 12))
        assert "--lenient" in message

    @pytest.mark.parametrize(
        ("model", "strict_counts", "lenient_counts"),
        [
            (
                CO2_ORIGINAL,
                {"Process steps": 47, "Streams": 0},
                {"Process steps": 109, "Streams": 122},
            ),
            # Strict: {"Process steps": 0, "Streams": 13} before the 2.0 conversion; refused now
            # (test_a_refused_strict_load_says_why_and_fails).
            (TE_ORIGINAL, None, {"Process steps": 40, "Streams": 42}),
        ],
        ids=["CO2", "TE"],
    )
    def test_info_reports_the_process_content(self, model, strict_counts, lenient_counts):
        lenient = _counts(runner.invoke(app, ["info", str(model), "--lenient"]).output)
        assert {name: lenient[name] for name in lenient_counts} == lenient_counts
        if strict_counts is not None:
            strict = _counts(runner.invoke(app, ["info", str(model)]).output)
            assert {name: strict[name] for name in strict_counts} == strict_counts

    @pytest.mark.parametrize(
        ("model", "strict_objects", "lenient_objects"),
        [
            # 146 / 957 before the 2.0.1 classes, 146 / 956 on them without the 2.0 conversion.
            # The conversion moves the MaterialStateType out of the removed model-level container
            # (+1), and the Composition it nests and that Composition's MoleFractions value, lost
            # under 2.0 to B3/B4, load as 2.0.1 forms (+2).
            (CO2_ORIGINAL, 146, 959),
            # 146 / 873 before the 2.0.1 classes, 124 / 839 on them without the 2.0 conversion.
            # Strict is refused: ten Compositions have no 2.0.1 owner. Lenient keeps the state type
            # and the one Composition it names, with that Composition's two values (+4 on R1),
            # and reports the ten orphans with their data instead of building them: 873 - 30.
            (TE_ORIGINAL, None, 843),
        ],
        ids=["CO2", "TE"],
    )
    def test_convert_keeps_the_objects_strict_drops(
        self, model, strict_objects, lenient_objects, tmp_path
    ):
        """Strict conversion writes 15 % of the objects lenient conversion writes, or none.

        Lenient is not the whole file either: the CO2 terminal holds 987 objects and Tennessee
        Eastman 876. Of the 28 and 33 that neither setting builds, the 28 and 3 sit under class or
        attribute names the generated model does not have, and
        Tennessee Eastman's other 30 are its ten orphan Compositions, each with two values, which
        DEXPI 2.0.1 has no owner for: each is an ERROR entry carrying it.
        """
        from pydexpi.loaders.public import load_json_file
        from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

        written = {}
        for name, flags in (("strict", []), ("lenient", ["--lenient"])):
            output = tmp_path / f"{name}.json"
            result = runner.invoke(app, ["convert", str(model), "-o", str(output), *flags])
            if name == "strict" and strict_objects is None:
                assert result.exit_code == 1
                assert not output.exists()
                written[name] = None
                continue
            assert result.exit_code == 0, result.output
            # Read back leniently, so the count is what the conversion wrote.
            written[name] = len(get_all_instances_in_model(load_json_file(output, strict=False)))

        assert written == {"strict": strict_objects, "lenient": lenient_objects}
