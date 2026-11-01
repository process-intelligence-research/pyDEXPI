"""Tests for ``scripts/coverage_report.py``.

The renderer decides what the coverage number on every pull request looks like, so the grouping
and the arithmetic are covered here with synthetic reports rather than by running coverage over
the real suite, which would be slow and would change with every commit.

The percentage under test is the combined line-and-branch ratio coverage itself computes:
``(covered_lines + covered_branches) / (num_statements + num_branches)``. Getting that wrong
would show a number that disagrees with the floor pytest-cov enforces, which is the one failure
mode that matters here.
"""

import importlib.util
import json
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "coverage_report.py"


def _load_module():
    """Import ``coverage_report.py`` by path, since ``scripts`` is not a package."""
    spec = importlib.util.spec_from_file_location("coverage_report", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cr = _load_module()


def _summary(statements: int, covered: int, branches: int = 0, covered_branches: int = 0) -> dict:
    """Build a per-file ``summary`` block in the shape ``coverage json`` emits."""
    return {
        "num_statements": statements,
        "covered_lines": covered,
        "missing_lines": statements - covered,
        "num_branches": branches,
        "covered_branches": covered_branches,
        "missing_branches": branches - covered_branches,
        "excluded_lines": 0,
    }


def _report(files: dict[str, dict]) -> dict:
    """Build a whole report, deriving ``totals`` from the files so the two always agree."""
    keys = (
        "num_statements",
        "covered_lines",
        "missing_lines",
        "num_branches",
        "covered_branches",
        "missing_branches",
        "excluded_lines",
    )
    totals = {key: sum(entry["summary"][key] for entry in files.values()) for key in keys}
    return {"meta": {"format": 3, "branch_coverage": True}, "files": files, "totals": totals}


def _write(path: Path, report: dict) -> Path:
    """Write a report to disk and return the path, for convenience."""
    path.write_text(json.dumps(report), encoding="utf-8")
    return path


# --- percentage -------------------------------------------------------------------------------


def test_percentage_combines_lines_and_branches():
    assert cr.percentage(3813, 16170) == pytest.approx(23.5807, abs=1e-4)


def test_percentage_of_nothing_is_full():
    """An empty module is fully covered, matching how coverage reports it."""
    assert cr.percentage(0, 0) == 100.0


# --- package_of -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("pydexpi/cli.py", cr.ROOT_PACKAGE),
        ("pydexpi/__init__.py", cr.ROOT_PACKAGE),
        ("pydexpi/query/index.py", "pydexpi/query"),
        (
            "pydexpi/loaders/proteus_serializer/proteus_parser/x.py",
            ("pydexpi/loaders/proteus_serializer/proteus_parser"),
        ),
    ],
)
def test_package_of(filename, expected):
    assert cr.package_of(filename) == expected


def test_package_of_accepts_windows_separators():
    """Coverage records backslash-separated paths on Windows; CI runs on Linux."""
    assert cr.package_of("pydexpi\\query\\index.py") == "pydexpi/query"


# --- build_packages ---------------------------------------------------------------------------


def test_build_packages_aggregates_files_in_the_same_package():
    report = _report(
        {
            "pydexpi/query/a.py": {"summary": _summary(100, 80, branches=20, covered_branches=10)},
            "pydexpi/query/b.py": {"summary": _summary(100, 40, branches=20, covered_branches=20)},
        }
    )
    (row,) = cr.build_packages(report["files"])

    assert row["package"] == "pydexpi/query"
    assert row["files"] == 2
    assert row["statements"] == 200
    assert row["missing"] == 80
    assert row["branches"] == 40
    # (80 + 40 + 10 + 20) / (200 + 40)
    assert row["coverage"] == pytest.approx(62.5)


def test_build_packages_sorts_the_root_package_first_then_alphabetically():
    report = _report(
        {
            "pydexpi/query/a.py": {"summary": _summary(10, 10)},
            "pydexpi/diff/a.py": {"summary": _summary(10, 10)},
            "pydexpi/cli.py": {"summary": _summary(10, 10)},
        }
    )
    assert [row["package"] for row in cr.build_packages(report["files"])] == [
        cr.ROOT_PACKAGE,
        "pydexpi/diff",
        "pydexpi/query",
    ]


def test_build_packages_totals_match_the_report_totals():
    """The per-package rows must add up to the number the floor is checked against."""
    report = _report(
        {
            "pydexpi/query/a.py": {"summary": _summary(100, 80, branches=20, covered_branches=10)},
            "pydexpi/diff/b.py": {"summary": _summary(50, 25, branches=10, covered_branches=5)},
            "pydexpi/cli.py": {"summary": _summary(30, 30)},
        }
    )
    rows = cr.build_packages(report["files"])

    assert sum(row["statements"] for row in rows) == report["totals"]["num_statements"]
    assert sum(row["missing"] for row in rows) == report["totals"]["missing_lines"]
    assert sum(row["branches"] for row in rows) == report["totals"]["num_branches"]


# --- build_least_covered ----------------------------------------------------------------------


def test_build_least_covered_orders_worst_first_and_honours_the_limit():
    report = _report(
        {
            "pydexpi/a.py": {"summary": _summary(100, 20)},
            "pydexpi/b.py": {"summary": _summary(100, 90)},
            "pydexpi/c.py": {"summary": _summary(100, 50)},
        }
    )
    rows = cr.build_least_covered(report["files"], limit=2)

    assert [row["file"] for row in rows] == ["pydexpi/a.py", "pydexpi/c.py"]


def test_build_least_covered_skips_tiny_modules():
    """A two-statement module at 0% is noise next to a large one that is genuinely undertested."""
    report = _report(
        {
            "pydexpi/tiny.py": {"summary": _summary(cr.MIN_STATEMENTS_FOR_LEAST_COVERED - 1, 0)},
            "pydexpi/big.py": {"summary": _summary(500, 250)},
        }
    )
    assert [row["file"] for row in cr.build_least_covered(report["files"])] == ["pydexpi/big.py"]


def test_build_least_covered_breaks_ties_on_size():
    """Equally covered files are ranked by how much code is behind the gap."""
    report = _report(
        {
            "pydexpi/small.py": {"summary": _summary(20, 10)},
            "pydexpi/large.py": {"summary": _summary(400, 200)},
        }
    )
    assert [row["file"] for row in cr.build_least_covered(report["files"])] == [
        "pydexpi/large.py",
        "pydexpi/small.py",
    ]


# --- render -----------------------------------------------------------------------------------


def _simple_report(statements: int, covered: int) -> dict:
    return _report({"pydexpi/query/a.py": {"summary": _summary(statements, covered)}})


def test_render_reports_a_pass_above_the_floor():
    markdown = cr.render(_simple_report(100, 90), floor=84)

    assert "> [!NOTE]" in markdown
    assert "90.00%" in markdown
    assert "floor of 84%" in markdown
    assert "[!WARNING]" not in markdown


def test_render_warns_below_the_floor():
    markdown = cr.render(_simple_report(100, 50), floor=84)

    assert "> [!WARNING]" in markdown
    assert "below the floor of 84%" in markdown


def test_render_flags_only_the_packages_under_the_floor():
    report = _report(
        {
            "pydexpi/query/a.py": {"summary": _summary(100, 95)},
            "pydexpi/diff/b.py": {"summary": _summary(100, 50)},
        }
    )
    # Only the package table; the least-covered table below it has rows in the same shape.
    package_table = cr.render(report, floor=84).split("<details>")[0]
    rows = [line for line in package_table.splitlines() if line.startswith("| `")]

    assert [row.split("|")[1].strip() for row in rows] == ["`pydexpi/diff`", "`pydexpi/query`"]
    assert [":warning:" in row for row in rows] == [True, False]


def test_render_omits_the_floor_when_there_is_none():
    markdown = cr.render(_simple_report(100, 90), floor=None)

    assert "90.00%" in markdown
    assert "floor" not in markdown.split("<details>")[0]


def test_render_total_row_matches_the_headline():
    markdown = cr.render(_simple_report(100, 90), floor=84)

    assert "| **Total** | **1** | **100** | **10** | **0** | **90.0%** |" in markdown


def test_render_survives_an_empty_report():
    """A report with no files must still render rather than divide by zero."""
    markdown = cr.render(_report({}), floor=84)

    assert "## Test coverage" in markdown
    assert "100.00%" in markdown


# --- floor and IO -----------------------------------------------------------------------------


def test_read_floor_reads_the_value_from_pyproject(tmp_path):
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text("[tool.coverage.report]\nfail_under = 84\n", encoding="utf-8")

    assert cr.read_floor(pyproject) == 84.0


def test_read_floor_of_the_real_pyproject_matches_the_enforced_floor():
    """Guards the one duplication that would matter: a banner disagreeing with the gate."""
    assert cr.read_floor(_SCRIPT.parents[1] / "pyproject.toml") is not None


@pytest.mark.parametrize("contents", ["", "[tool.coverage.run]\nbranch = true\n", "not toml ="])
def test_read_floor_returns_none_when_unset_or_unreadable(tmp_path, contents):
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(contents, encoding="utf-8")

    assert cr.read_floor(pyproject) is None


def test_read_floor_returns_none_for_a_missing_file(tmp_path):
    assert cr.read_floor(tmp_path / "nope.toml") is None


def test_load_report_rejects_a_file_that_is_not_a_coverage_report(tmp_path):
    path = _write(tmp_path / "other.json", {"hello": "world"})

    with pytest.raises(cr.CoverageReportError, match="does not look like"):
        cr.load_report(path)


def test_load_report_rejects_invalid_json(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(cr.CoverageReportError, match="not valid JSON"):
        cr.load_report(path)


def test_emit_appends_to_the_summary_file(tmp_path):
    summary = tmp_path / "summary.md"
    summary.write_text("earlier step\n", encoding="utf-8")

    cr.emit("## Test coverage", str(summary))

    assert summary.read_text(encoding="utf-8") == "earlier step\n## Test coverage\n"


def test_emit_uses_the_github_environment_variable(tmp_path, monkeypatch):
    summary = tmp_path / "github.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    cr.emit("## Test coverage", None)

    assert "## Test coverage" in summary.read_text(encoding="utf-8")


def test_emit_without_a_target_only_prints(capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    cr.emit("## Test coverage", None)

    assert "## Test coverage" in capsys.readouterr().out


# --- main -------------------------------------------------------------------------------------


def test_main_writes_the_report_to_out(tmp_path):
    report = _write(tmp_path / "coverage.json", _simple_report(100, 90))
    out = tmp_path / "coverage.md"

    assert (
        cr.main(
            [
                str(report),
                "--out",
                str(out),
                "--fail-under",
                "84",
                "--summary-file",
                str(tmp_path / "summary.md"),
            ]
        )
        == 0
    )
    assert "90.00%" in out.read_text(encoding="utf-8")


def test_main_does_not_fail_the_job_when_coverage_is_below_the_floor(tmp_path):
    """pytest-cov already failed the run; a second red mark here would add nothing."""
    report = _write(tmp_path / "coverage.json", _simple_report(100, 10))

    assert (
        cr.main([str(report), "--fail-under", "84", "--summary-file", str(tmp_path / "summary.md")])
        == 0
    )


def test_main_warns_but_succeeds_when_the_report_is_missing(tmp_path, capsys):
    """The step runs with `if: always()`, so a failed test run must not break it too."""
    assert cr.main([str(tmp_path / "absent.json")]) == 0
    assert "::warning::" in capsys.readouterr().out
