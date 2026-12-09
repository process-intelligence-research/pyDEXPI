"""The command line and DEXPI profiles: a document naming one is refused in one message, never
with a traceback, unless ``--profile`` gives its profile (ADR 0004, S7); an operation that cannot
handle profile information refuses it in one message too."""

import pytest

typer = pytest.importorskip(
    "typer", reason="CLI tests require the 'cli' extra (pip install pydexpi[cli])"
)
pytest.importorskip("yaml", reason="the YAML notation requires the 'yaml' extra")

from typer.testing import CliRunner  # noqa: E402

from pydexpi.cli import app  # noqa: E402
from pydexpi.loaders import JsonSerializer  # noqa: E402
from pydexpi.loaders.yaml_notation import load_yaml  # noqa: E402
from pydexpi.profiles import SchemaRegistry  # noqa: E402
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, PlantModel, Tank  # noqa: E402
from tests.test_profiles.helpers import FIXTURES  # noqa: E402
from tests.test_profiles.test_documents import PIPEWORK, PIPEWORK_URI, TEXT  # noqa: E402


@pytest.mark.parametrize(
    "command",
    [
        ["info", "{json}"],
        ["convert", "{json}", "-o", "{out}.xml"],
        ["diff", "{json}", "{json}"],
        ["git-projection", "{json}"],
        ["yaml", "export", "{json}", "{out}"],
    ],
)
def test_a_document_naming_a_profile_is_refused_in_one_message(command, tmp_path):
    document = tmp_path / "pipework.json"
    model = load_yaml(TEXT, schema_registry=PIPEWORK).model
    document.write_text(JsonSerializer().export_to_string(model), encoding="utf-8")
    arguments = [part.format(json=document, out=tmp_path / "out") for part in command]
    result = CliRunner().invoke(app, arguments)
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert f"the document names the profiles {PIPEWORK_URI}, and no schema registry" in (
        result.output
    )
    assert not list(tmp_path.glob("out*"))


def profile_document(tmp_path):
    document = tmp_path / "pipework.json"
    model = load_yaml(TEXT, schema_registry=PIPEWORK).model
    document.write_text(JsonSerializer().export_to_string(model), encoding="utf-8")
    return document


@pytest.mark.parametrize(
    ("command", "written"),
    [
        (["validate", "{json}"], None),
        (["convert", "{json}", "-o", "{out}.json"], "out.json"),
        (["convert", "{json}", "-o", "{out}.xml"], "out.xml"),
        (["yaml", "export", "{json}", "{out}"], "out.dexpi.yaml"),
    ],
)
def test_with_its_profile_a_document_is_read(command, written, tmp_path):
    document = profile_document(tmp_path)
    arguments = [part.format(json=document, out=tmp_path / "out") for part in command]
    result = CliRunner().invoke(app, [*arguments, "--profile", str(FIXTURES / "Pipework.xml")])
    assert result.exit_code == 0, result.output
    if written:
        assert (tmp_path / written).exists()
    if written == "out.xml":  # DEXPI XML carries the profile with --profile (X1), and reads back
        assert 'type="Pipework/Profile.FlowMeter"' in (tmp_path / written).read_text("utf-8")
        again = CliRunner().invoke(
            app,
            ["validate", str(tmp_path / written), "--profile", str(FIXTURES / "Pipework.xml")],
        )
        assert again.exit_code == 0, again.output
    if written == "out.dexpi.yaml":
        assert "Pipework/Profile.NozzleExtension.NominalDiameter" in (tmp_path / written).read_text(
            encoding="utf-8"
        )


@pytest.mark.parametrize(
    ("command", "refusing"),
    [
        (["info", "{json}"], "The model summary cannot handle DEXPI profile information yet"),
        (["git-projection", "{json}"], "The review projection cannot handle"),
    ],
)
def test_an_operation_that_cannot_handle_profiles_refuses_in_one_message(
    command, refusing, tmp_path
):
    document = profile_document(tmp_path)
    arguments = [part.format(json=document, out=tmp_path / "out") for part in command]
    result = CliRunner().invoke(app, [*arguments, "--profile", str(FIXTURES / "Pipework.xml")])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert refusing in result.output
    assert not list(tmp_path.glob("out*"))


def test_validate_reports_a_profile_constraint(tmp_path):
    document = profile_document(tmp_path)
    data = document.read_text(encoding="utf-8").replace('"value": 80.0', '"value": "eighty"')
    document.write_text(data, encoding="utf-8")
    result = CliRunner().invoke(
        app, ["validate", str(document), "--profile", str(FIXTURES / "Pipework.xml")]
    )
    assert result.exit_code == 1
    assert "NominalDiameter" in result.output


def test_a_profile_that_cannot_be_read_ends_the_command(tmp_path):
    document = profile_document(tmp_path)
    missing = tmp_path / "missing.xml"
    result = CliRunner().invoke(app, ["validate", str(document), "--profile", str(missing)])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert result.output.startswith("--profile: ")


def test_diff_json_writes_a_changed_profile_literal(tmp_path):
    """M3 of the review: a literal in a diff is written, never a traceback."""
    import json

    from tests.test_profiles.helpers import tiny_profile

    profile = tiny_profile(
        '<Enumeration name="Grade"><EnumerationLiteral name="A"/><EnumerationLiteral name="B"/>'
        '</Enumeration><ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
        '<DataProperty name="Grade" lower="0" upper="1" isOrdered="false" isUnique="false">'
        '<DataTypeReference type="/Grade"/></DataProperty></ClassExtension>',
        "Lit",
    )
    (tmp_path / "Lit.xml").write_bytes(profile)
    registry = SchemaRegistry([profile])
    for name, literal in (("old", "A"), ("new", "B")):
        tank = Tank(id="T1", tagName="T-1")
        registry.set(tank, "Lit/Grade", literal)
        model = EngineeringModel(
            id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank])
        )
        (tmp_path / f"{name}.json").write_text(JsonSerializer().export_to_string(model))
    result = CliRunner().invoke(
        app,
        [
            "diff",
            str(tmp_path / "old.json"),
            str(tmp_path / "new.json"),
            "--json",
            "--profile",
            str(tmp_path / "Lit.xml"),
        ],
    )
    assert result.exit_code == 0, result.output
    (change,) = json.loads(result.stdout)["modified_objects"][0]["changes"]
    uri = registry.profiles[0].uri
    assert (change["old_value"], change["new_value"]) == (f"{uri}#Grade.A", f"{uri}#Grade.B")


def test_yaml_import_and_export_against_read_with_the_profile(tmp_path):
    """S4 of the review: yaml import and yaml export --against take --profile too."""
    document = profile_document(tmp_path)
    profile = ["--profile", str(FIXTURES / "Pipework.xml")]
    runner = CliRunner()
    assert (
        runner.invoke(
            app, ["yaml", "export", str(document), str(tmp_path / "y"), *profile]
        ).exit_code
        == 0
    )
    imported = runner.invoke(
        app,
        ["yaml", "import", str(tmp_path / "y.dexpi.yaml"), str(tmp_path / "back.json"), *profile],
    )
    assert imported.exit_code == 0, imported.output
    assert (tmp_path / "back.json").read_text(encoding="utf-8") == document.read_text(
        encoding="utf-8"
    )
    against = runner.invoke(
        app,
        [
            "yaml",
            "export",
            str(document),
            str(tmp_path / "z"),
            "--against",
            str(tmp_path / "y.dexpi.yaml"),
            *profile,
        ],
    )
    assert against.exit_code == 0, against.output


def test_convert_fast_says_it_reads_no_profiles(tmp_path):
    document = profile_document(tmp_path)
    result = CliRunner().invoke(
        app,
        [
            "convert",
            str(document),
            "-o",
            str(tmp_path / "out.json"),
            "--fast",
            "--profile",
            str(FIXTURES / "Pipework.xml"),
        ],
    )
    assert result.exit_code == 0, result.output
    assert result.output.startswith(
        "--fast does not read DEXPI profiles; using the validated route."
    )


def test_yaml_export_against_a_model_with_extension_compositions(tmp_path):
    """S4 of the re-review: matching ids by tag and place covers what extensions compose."""
    from datetime import datetime

    from tests.test_profiles.helpers import EXAMPLE, example_model, example_registry

    registry = example_registry()
    model = example_model(registry)
    tank = model.conceptualModel.taggedPlantItems[0]
    record = registry.create(
        "Example/InspectionRecord", {"Example/InspectionDate": datetime(2026, 12, 8)}, id="IR1"
    )
    registry.set(tank, "Example/InspectionRecords", [record])
    document = tmp_path / "m.json"
    document.write_text(JsonSerializer().export_to_string(model), encoding="utf-8")
    runner, profile = CliRunner(), ["--profile", str(EXAMPLE)]
    first = runner.invoke(app, ["yaml", "export", str(document), str(tmp_path / "y"), *profile])
    assert first.exit_code == 0, first.output
    again = runner.invoke(
        app,
        [
            "yaml",
            "export",
            str(document),
            str(tmp_path / "z"),
            "--against",
            str(tmp_path / "y.dexpi.yaml"),
            *profile,
        ],
    )
    assert again.exit_code == 0, again.output
    assert (tmp_path / "z.dexpi.yaml").read_text(encoding="utf-8") == (
        tmp_path / "y.dexpi.yaml"
    ).read_text(encoding="utf-8")


def test_convert_fast_falls_back_where_a_document_spells_names_of_a_profile(tmp_path):
    """S2: the direct translation reads no profile; a DEXPI XML document whose types or
    properties use a prefix imported from no DEXPI model goes the validated route instead."""
    source = FIXTURES / "example.dexpi.xml"
    out = tmp_path / "out.json"
    result = CliRunner().invoke(app, ["convert", str(source), "-o", str(out), "--fast"])
    assert (
        "--fast does not read DEXPI profiles, and example.dexpi.xml spells names of one "
        "(Example, Graph); using the validated route." in result.output
    )
    # ... which refuses it without --profile, as every command does (A2): nothing is written.
    assert result.exit_code == 1 and "pass --profile with that profile" in result.output
    assert not out.exists()
    result = CliRunner().invoke(
        app,
        [
            "convert",
            str(source),
            "-o",
            str(out),
            "--fast",
            "--profile",
            str(FIXTURES / "Example.xml"),
            "--profile",
            str(FIXTURES / "Graph.xml"),
        ],
    )
    assert result.exit_code == 0, result.output
    assert "https://example.org/dexpi/profiles/Example/1.0#" in out.read_text("utf-8")


REFUSAL = (
    "example.dexpi.xml: imports https://example.org/dexpi/profiles/Example/1.0 as Example and "
    "https://example.org/dexpi/profiles/Graph/1.0 as Graph and spells names with them; pass "
    "--profile with that profile, or --without-profiles to read without it."
)


@pytest.mark.parametrize(
    "command",
    [
        ["info", "{xml}"],
        ["convert", "{xml}", "-o", "{out}.json"],
        ["convert", "{xml}", "-o", "{out}.json", "--fast"],
        ["validate", "{xml}"],
        ["yaml", "export", "{xml}", "{out}"],
    ],
)
def test_without_profile_a_dexpi_xml_document_spelling_a_profile_is_refused(command, tmp_path):
    """A2: the library reads such a document as before profiles, since it cannot tell a profile
    from another vendor's model; a command would then lose the profile's data without a word.
    So the command line refuses it, in one message, unless --profile, --without-profiles or
    --lenient is given."""
    arguments = [
        part.format(xml=FIXTURES / "example.dexpi.xml", out=tmp_path / "out") for part in command
    ]
    result = CliRunner().invoke(app, arguments)
    assert result.exit_code == 1, result.output
    output = " ".join(result.output.split())
    # validate reports it as its loader's critical entry, under the file's path
    assert REFUSAL in output or REFUSAL.split(": ", 1)[1] in output
    assert not list(tmp_path.glob("out*"))


def test_with_lenient_a_dexpi_xml_document_spelling_a_profile_reads_as_before(tmp_path):
    out = tmp_path / "out.json"
    result = CliRunner().invoke(
        app, ["convert", str(FIXTURES / "example.dexpi.xml"), "-o", str(out), "--lenient"]
    )
    assert result.exit_code == 0, result.output
    assert out.exists() and "extensions" not in out.read_text("utf-8")


def test_a_standard_dexpi_xml_document_is_not_refused(tmp_path):
    from pathlib import Path

    reference = (
        Path(__file__).resolve().parents[2] / "data" / "dexpi_2_0_1" / "synthetic_process.xml"
    )
    result = CliRunner().invoke(app, ["convert", str(reference), "-o", str(tmp_path / "o.json")])
    assert result.exit_code == 0, result.output


def test_without_profiles_reads_strictly_as_before(tmp_path):
    """--without-profiles reads past the profile and keeps the load strict: the result of main's
    strict load, where --lenient would also keep objects that omit mandatory attributes."""
    out = tmp_path / "out.json"
    result = CliRunner().invoke(
        app,
        ["convert", str(FIXTURES / "example.dexpi.xml"), "-o", str(out), "--without-profiles"],
    )
    assert result.exit_code == 0, result.output
    assert "--lenient" not in result.output
    assert out.exists() and "extensions" not in out.read_text("utf-8")
