"""``pydexpi yaml export`` (also ``--against``), ``pydexpi yaml import`` and ``yaml relabel``."""

import json
import shlex
from pathlib import Path

import pytest

typer = pytest.importorskip(
    "typer", reason="CLI tests require the 'cli' extra (pip install pydexpi[cli])"
)
pytest.importorskip("yaml", reason="the YAML notation requires the 'yaml' extra")

from typer.testing import CliRunner  # noqa: E402

from pydexpi.cli import app  # noqa: E402

DATA = Path(__file__).resolve().parents[2] / "data"
REFERENCE_PID = DATA / "dexpi_2_0_1" / "reference_pid.xml"

runner = CliRunner()


def invoke(*arguments: object):
    return runner.invoke(app, [str(argument) for argument in arguments])


def test_xml_yaml_xml_yaml_is_identical(tmp_path: Path):
    first = invoke("yaml", "export", REFERENCE_PID, tmp_path / "first")
    assert first.exit_code == 0, first.output
    model_file = tmp_path / "first.dexpi.yaml"
    assert model_file.exists() and (tmp_path / "first.drawing.dexpi.yaml").exists()

    back = invoke("yaml", "import", model_file, tmp_path / "back.xml")
    assert back.exit_code == 0, back.output
    assert '<Model name="example" uri="http://www.example.org">' in (
        tmp_path / "back.xml"
    ).read_text(encoding="utf-8")

    second = invoke("yaml", "export", tmp_path / "back.xml", tmp_path / "second.dexpi.yaml")
    assert second.exit_code == 0, second.output
    for name in ("dexpi.yaml", "drawing.dexpi.yaml"):
        assert (tmp_path / f"second.{name}").read_bytes() == (
            tmp_path / f"first.{name}"
        ).read_bytes()


def test_json_keeps_its_ids(tmp_path: Path):
    invoke("yaml", "export", REFERENCE_PID, tmp_path / "model")
    result = invoke("yaml", "import", tmp_path / "model.dexpi.yaml", tmp_path / "model.json")
    assert result.exit_code == 0, result.output
    document = json.loads((tmp_path / "model.json").read_text(encoding="utf-8"))
    again = invoke("yaml", "export", tmp_path / "model.json", tmp_path / "again")
    assert again.exit_code == 0, again.output
    assert f"  id: {document['id']}\n" in (tmp_path / "again.dexpi.yaml").read_text("utf-8")
    assert (tmp_path / "again.drawing.dexpi.yaml").read_bytes() == (
        tmp_path / "model.drawing.dexpi.yaml"
    ).read_bytes()


def test_a_notation_error_is_reported_with_its_line(tmp_path: Path):
    invoke("yaml", "export", REFERENCE_PID, tmp_path / "model")
    model_file = tmp_path / "model.dexpi.yaml"
    text = model_file.read_text(encoding="utf-8")
    model_file.write_text(text.replace("pipingClassCode:", "pipingClasCode:", 1), "utf-8")
    result = invoke("yaml", "import", model_file, tmp_path / "out.xml")
    assert result.exit_code == 1
    assert f"{model_file}:" in result.output
    assert "has no attribute 'pipingClasCode'" in result.output
    assert not (tmp_path / "out.xml").exists()


def test_the_drawing_can_be_named(tmp_path: Path):
    invoke("yaml", "export", REFERENCE_PID, tmp_path / "model")
    moved = tmp_path / "elsewhere.yaml"
    (tmp_path / "model.drawing.dexpi.yaml").rename(moved)
    without = invoke("yaml", "import", tmp_path / "model.dexpi.yaml", tmp_path / "a.json")
    assert without.exit_code == 0, without.output
    assert "diagram" not in json.loads((tmp_path / "a.json").read_text("utf-8"))["composition"]
    named = invoke(
        "yaml", "import", tmp_path / "model.dexpi.yaml", tmp_path / "b.json", "--drawing", moved
    )
    assert named.exit_code == 0, named.output
    assert "diagram" in json.loads((tmp_path / "b.json").read_text("utf-8"))["composition"]


def test_against_keeps_the_ids_of_the_yaml(tmp_path: Path):
    """A model back from a CAE tool, with ids of its own and a tag renamed, keeps the YAML's ids.

    The tool renames the tag and the two labels that show it: those lines change, and no other.
    """
    from lxml import etree

    invoke("yaml", "export", REFERENCE_PID, tmp_path / "model")
    invoke("yaml", "import", tmp_path / "model.dexpi.yaml", tmp_path / "out.xml")
    root = etree.parse(tmp_path / "out.xml").getroot()
    for element in root.iter():
        if element.get("id"):
            element.set("id", f"CAE_{element.get('id')}")
        if element.get("objects"):
            element.set("objects", element.get("objects").replace("#", "#CAE_"))
    edited = etree.tostring(root, encoding="unicode").replace(">H1007<", ">H1009<")
    (tmp_path / "cae.xml").write_text(edited, encoding="utf-8")

    result = invoke(
        "yaml", "export", tmp_path / "cae.xml", tmp_path / "back",
        "--against", tmp_path / "model.dexpi.yaml",
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert "Ids: 1609 kept by tag, 3 kept by place, 0 new, 0 removed." in result.output
    assert "kept by place: PlateHeatExchanger H1009 [PlateHeatExchanger1] (was H1007)" in (
        result.output
    )
    for name in ("dexpi.yaml", "drawing.dexpi.yaml"):
        assert (tmp_path / f"back.{name}").read_text("utf-8") == (
            tmp_path / f"model.{name}"
        ).read_text("utf-8").replace("H1007", "H1009")


def test_against_a_file_that_is_not_the_notation_exits_1(tmp_path: Path):
    invoke("yaml", "export", REFERENCE_PID, tmp_path / "model")
    broken = tmp_path / "broken.dexpi.yaml"
    broken.write_text("pydexpiYaml: 1\nmodel: [", encoding="utf-8")
    result = invoke("yaml", "export", REFERENCE_PID, tmp_path / "out", "--against", broken)
    assert result.exit_code == 1
    assert not (tmp_path / "out.dexpi.yaml").exists()


@pytest.mark.parametrize(
    "arguments",
    [
        ("yaml", "import", "missing.dexpi.yaml", "out.xml"),
        ("yaml", "import", REFERENCE_PID, "out.txt"),
        ("yaml", "export", "missing.xml", "out"),
        ("yaml", "export", REFERENCE_PID, "out", "--against", "missing.dexpi.yaml"),
        ("yaml", "relabel", "missing.dexpi.yaml"),
        ("yaml", "relabel", REFERENCE_PID, "--drawing", "missing.drawing.dexpi.yaml"),
    ],
)
def test_bad_arguments_exit_2(arguments, tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert invoke(*arguments).exit_code == 2


def renamed_model(tmp_path: Path) -> tuple[Path, Path, bytes]:
    """The reference P&ID in YAML with H1007 renamed to H1009 in the model file only."""
    invoke("yaml", "export", REFERENCE_PID, tmp_path / "model")
    model_file = tmp_path / "model.dexpi.yaml"
    text = model_file.read_text("utf-8")
    assert "tagName: H1007\n" in text
    model_file.write_bytes(text.replace("tagName: H1007\n", "tagName: H1009\n").encode("utf-8"))
    drawing_file = tmp_path / "model.drawing.dexpi.yaml"
    return model_file, drawing_file, drawing_file.read_bytes()


def relabel_command(*words: object) -> str:
    """A suggested command, as the CLI quotes it for pasting."""
    return shlex.join(["pydexpi", "yaml", "relabel", *map(str, words)])


def line_of(path: Path, fragment: str) -> int:
    text = path.read_text("utf-8")
    return text[: text.index(fragment)].count("\n") + 1


def test_relabel_redraws_the_labels_of_a_renamed_tag(tmp_path: Path):
    model_file, drawing_file, before = renamed_model(tmp_path)
    line = line_of(drawing_file, "text: H1007")
    result = invoke("yaml", "relabel", model_file)
    assert result.exit_code == 0, result.output
    assert (
        "Labels: 126 current, 2 stale, 9 lossy, 0 lossy and stale, 0 not rendered." in result.output
    )
    assert f"  relabelled: {drawing_file}:{line}: Text98: 'H1007' -> 'H1009'" in result.output
    lossy = line_of(drawing_file, "text: 66KL21-80")
    assert (
        f"  lossy, left as drawn: {drawing_file}:{lossy}: Text70: '66KL21-80' "
        "(its template draws '66KL21-')"
    ) in result.output, "with a stale label, the labels left as drawn are listed"
    assert f"Written: {drawing_file}" in result.output
    assert drawing_file.read_text("utf-8") == before.decode("utf-8").replace(
        "text: H1007\n", "text: H1009\n"
    )

    again = invoke("yaml", "relabel", model_file)
    assert again.exit_code == 0, again.output
    assert f"Unchanged: {drawing_file}" in again.output
    assert "lossy, left as drawn" not in again.output, "counts only, without --verbose"
    verbose = invoke("yaml", "relabel", model_file, "--verbose")
    assert verbose.output.count("  lossy, left as drawn: ") == 9


def test_relabel_check_writes_nothing_and_exits_1_when_stale(tmp_path: Path):
    model_file, drawing_file, before = renamed_model(tmp_path)
    result = invoke("yaml", "relabel", model_file, "--check")
    assert result.exit_code == 1, result.output
    assert f"  stale: {drawing_file}:" in result.output
    assert "Text100: 'H1007' -> 'H1009'" in result.output
    assert f"2 stale label(s); `{relabel_command(model_file)}` redraws them." in result.output
    assert drawing_file.read_bytes() == before

    invoke("yaml", "relabel", model_file, "--drawing", drawing_file)
    current = invoke("yaml", "relabel", model_file, "--check")
    assert current.exit_code == 0, current.output
    assert (
        "Labels: 128 current, 0 stale, 9 lossy, 0 lossy and stale, 0 not rendered."
        in current.output
    )
    assert "left as drawn" not in current.output


def test_relabel_a_drawing_at_another_path(tmp_path: Path):
    model_file, drawing_file, before = renamed_model(tmp_path)
    moved = tmp_path / "sub" / "pid.yaml"
    moved.parent.mkdir()
    drawing_file.rename(moved)
    assert invoke("yaml", "relabel", model_file).exit_code == 2, "no drawing beside the model"

    check = invoke("yaml", "relabel", model_file, "--drawing", moved, "--check")
    assert check.exit_code == 1, check.output
    assert f"  stale: {moved}:" in check.output
    assert f"`{relabel_command(model_file, '--drawing', moved)}` redraws them." in check.output

    result = invoke("yaml", "relabel", model_file, "--drawing", moved)
    assert result.exit_code == 0, result.output
    assert f"Written: {moved}" in result.output
    assert moved.read_bytes() == before.replace(b"text: H1007\n", b"text: H1009\n")
    assert not drawing_file.exists()


def unresolved_drawing(drawing_file: Path) -> None:
    """Make Text98's template refer to an object the model does not have."""
    text = drawing_file.read_text("utf-8")
    fragment = "attributeName: TagName, type: AttributeRepresentationType.VALUE, object: "
    old = fragment + "PlateHeatExchanger1}"
    assert old in text
    drawing_file.write_text(text.replace(old, fragment + "NoSuchObject}", 1), encoding="utf-8")


def test_relabel_lenient(tmp_path: Path):
    model_file, drawing_file, _ = renamed_model(tmp_path)
    unresolved_drawing(drawing_file)
    strict = invoke("yaml", "relabel", model_file, "--check")
    assert strict.exit_code == 1
    assert "NoSuchObject" in strict.output

    check = invoke("yaml", "relabel", model_file, "--check", "--lenient")
    assert check.exit_code == 1, check.output
    assert "1 stale, 9 lossy, 0 lossy and stale, 1 not rendered." in check.output
    assert f"  unresolved, left as drawn: {drawing_file}:" in check.output
    assert f"`{relabel_command(model_file, '--lenient')}` redraws them." in check.output

    result = invoke("yaml", "relabel", model_file, "--lenient")
    assert result.exit_code == 0, result.output
    assert f"Written: {drawing_file}" in result.output


def test_relabel_a_block_scalar_label(tmp_path: Path):
    model_file, drawing_file, _ = renamed_model(tmp_path)
    text = drawing_file.read_text("utf-8")
    drawing_file.write_text(
        text.replace("text: H1007\n", "text: |-\n          H1007\n", 1), encoding="utf-8"
    )
    check = invoke("yaml", "relabel", model_file, "--check")
    assert check.exit_code == 1, check.output
    assert "Text98: 'H1007' -> 'H1009'" in check.output
    result = invoke("yaml", "relabel", model_file)
    assert result.exit_code == 0, result.output
    assert drawing_file.read_text("utf-8").count("text: H1009\n") == 2


def test_relabel_reports_a_lossy_label_that_shows_a_renamed_value(tmp_path: Path):
    invoke("yaml", "export", REFERENCE_PID, tmp_path / "model")
    model_file = tmp_path / "model.dexpi.yaml"
    drawing_file = tmp_path / "model.drawing.dexpi.yaml"
    text = model_file.read_text("utf-8")
    model_file.write_text(
        text.replace("pipingComponentName: 66KL21\n", "pipingComponentName: 66KL99\n"),
        encoding="utf-8",
    )
    before = drawing_file.read_bytes()
    line = line_of(drawing_file, "text: 66KL21-80")
    listed = (
        f"  lossy and stale, left as drawn: {drawing_file}:{line}: Text70: '66KL21-80' "
        "(its template now draws '66KL99-'; redraw it by hand)"
    )
    check = invoke("yaml", "relabel", model_file, "--check")
    assert check.exit_code == 1, check.output
    assert "0 stale, 8 lossy, 1 lossy and stale" in check.output
    assert listed in check.output
    assert "1 lossy label(s) show a value the model file no longer gives" in check.output

    result = invoke("yaml", "relabel", model_file)
    assert result.exit_code == 0, result.output
    assert listed in result.output
    assert f"Unchanged: {drawing_file}" in result.output
    assert drawing_file.read_bytes() == before

    imported = invoke("yaml", "import", model_file, tmp_path / "out.xml")
    assert imported.exit_code == 0, imported.output
    assert (
        "Warning: 1 drawn label(s) show a value the model file no longer gives; they are lossy "
        f"and must be redrawn by hand; `{relabel_command(model_file)}` lists them."
    ) in imported.output


def test_relabel_reports_a_notation_error(tmp_path: Path):
    model_file, drawing_file, _ = renamed_model(tmp_path)
    drawing_file.write_text("pydexpiYaml: 1\ndiagram: [", encoding="utf-8")
    result = invoke("yaml", "relabel", model_file)
    assert result.exit_code == 1
    assert f"{drawing_file}:" in result.output


def test_relabel_refuses_a_drawing_of_another_model(tmp_path: Path):
    model_file, drawing_file, before = renamed_model(tmp_path)
    text = before.decode("utf-8").replace("drawingOf: ", "drawingOf: X", 1)
    drawing_file.write_text(text, encoding="utf-8")
    line = line_of(drawing_file, "drawingOf: ")
    for lenient in ((), ("--lenient",)):
        result = invoke("yaml", "relabel", model_file, *lenient)
        assert result.exit_code == 1
        assert f"{drawing_file}:{line}: this drawing is of model " in result.output


def test_relabel_refuses_a_directory_or_a_file_not_utf8(tmp_path: Path):
    model_file, drawing_file, _ = renamed_model(tmp_path)
    result = invoke("yaml", "relabel", model_file, "--drawing", tmp_path)
    assert result.exit_code == 1
    assert f"{tmp_path}: is a directory" in result.output
    drawing_file.write_bytes(b"pydexpiYaml: 1\n# caf\xe9\n")
    result = invoke("yaml", "relabel", model_file)
    assert result.exit_code == 1
    assert f"{drawing_file}:2: the file is not UTF-8 text" in result.output


@pytest.mark.parametrize("options", [(), ("--lenient",)])
def test_import_warns_once_of_stale_labels_and_still_writes(tmp_path: Path, options):
    model_file, drawing_file, before = renamed_model(tmp_path)
    result = invoke("yaml", "import", model_file, tmp_path / "out.xml", *options)
    assert result.exit_code == 0, result.output
    warnings = [line for line in result.output.splitlines() if line.startswith("Warning:")]
    assert warnings == [
        (
            "Warning: 2 drawn label(s) show a value the model file no longer gives; "
            f"`{relabel_command(model_file, *options)}` redraws them."
        )
    ]
    assert (tmp_path / "out.xml").exists()
    assert drawing_file.read_bytes() == before, "import never changes the drawing"

    invoke("yaml", "relabel", model_file)
    quiet = invoke("yaml", "import", model_file, tmp_path / "again.xml")
    assert "Warning:" not in quiet.output


def test_import_warning_keeps_the_drawing_option(tmp_path: Path):
    model_file, drawing_file, _ = renamed_model(tmp_path)
    moved = tmp_path / "sub dir" / "pid.yaml"
    moved.parent.mkdir()
    drawing_file.rename(moved)
    result = invoke("yaml", "import", model_file, tmp_path / "out.xml", "--drawing", moved)
    assert result.exit_code == 0, result.output
    command = relabel_command(model_file, "--drawing", moved)
    assert "'" in command, "a path with a space is quoted, ready to paste"
    assert f"`{command}` redraws them." in result.output
    assert invoke(*shlex.split(command)[1:]).exit_code == 0, "the suggestion works as given"
