"""Tests for the pydexpi Agent Skill under .claude/skills/pydexpi/.

The skill's examples are documentation that runs. Executing them here is what stops them from
drifting when the public API changes: a rename in pydexpi.exports turns this file red instead of
leaving a plausible-looking snippet that no longer works.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from pydexpi.loaders.graph_loader import GRAPH_LEVELS
from tests.conftest import REFERENCE_PID_XML, REFERENCE_PIDS

#: Anchored on this file, not the working directory: these are module-level constants
#: consumed by ``parametrize`` at import time, so they cannot come from a fixture.
REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = REPO_ROOT / ".claude/skills/pydexpi"
EXAMPLES_DIR = SKILL_DIR / "examples"
INSPECT_SCRIPT = SKILL_DIR / "scripts" / "inspect_model.py"
#: The reference P&ID the session serves: DEXPI 2.0's unless PYDEXPI_TEST_REFERENCE_PID asks
#: for the 2.0.1 release's (tests/conftest.py). The examples below run on both regardless.
REFERENCE_MODEL = REFERENCE_PID_XML
SYNTHETIC_PROCESS_MODEL = REPO_ROOT / "data" / "dexpi_2_0_1" / "synthetic_process.xml"
PROCESS_MODEL = (
    REPO_ROOT
    / "data"
    / "dexpi_process_examples"
    / "Tennessee Eastman - Semantum export"
    / "TennesseeEastman-vpd-enriched-corrected.xml"
)
CO2_MODEL = (
    REPO_ROOT
    / "data"
    / "dexpi_process_examples"
    / "CO2 sequestration plant - Oslo"
    / "CO2TerminalExample.xml"
)

# Counts for data/reference_pid.xml. If a loader change moves these, that is a real regression
# and the number here is the thing that should be questioned last.
EXPECTED_EQUIPMENT = 5
EXPECTED_INSTRUMENTS = 4

EXPECTED_EXAMPLES = ["export_neo4j.py", "load_and_inspect.py"]

#: Every example on DEXPI 2.0's reference P&ID and on the DEXPI 2.0.1 release's own: a
#: user's P&ID is a 2.0.1 document from now on, with typed nozzles, and the documented examples
#: have to run on one.
EXAMPLE_RUNS = [
    pytest.param(example, version, id=f"{example.stem}-dexpi-{version}")
    for example in sorted(EXAMPLES_DIR.glob("*.py"))
    for version in sorted(REFERENCE_PIDS)
]


def _run(argv: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    """Run a script in a subprocess, failing the test with its stderr on a non-zero exit."""
    try:
        return subprocess.run(
            [sys.executable, *argv],
            capture_output=True,
            text=True,
            check=True,
            timeout=timeout,
        )
    except subprocess.CalledProcessError as e:
        pytest.fail(f"{argv[0]} exited {e.returncode}:\n{e.stderr}")
    except subprocess.TimeoutExpired:
        pytest.fail(f"{argv[0]} timed out after {timeout}s")


def test_skill_md_exists():
    """The skill is only discoverable if SKILL.md is where the loader looks for it."""
    assert (SKILL_DIR / "SKILL.md").exists()
    assert (SKILL_DIR / "workflows.md").exists()


def test_skill_frontmatter():
    """A malformed frontmatter block makes the skill silently invisible, so check it parses.

    Parsed by hand rather than with PyYAML: the schema is two keys, and pyDEXPI does not
    otherwise depend on a YAML parser.
    """
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\n"), "SKILL.md must open with a YAML frontmatter block"

    _, frontmatter, _ = text.split("---", 2)

    keys = [
        line.split(":", 1)[0]
        for line in frontmatter.splitlines()
        if line.strip() and not line.startswith((" ", "\t")) and ":" in line
    ]
    assert "name" in keys, "SKILL.md frontmatter needs a name"
    assert "description" in keys, "SKILL.md frontmatter needs a description"

    name_line = next(line for line in frontmatter.splitlines() if line.startswith("name:"))
    assert name_line.split(":", 1)[1].strip() == "pydexpi"


def test_examples_are_the_expected_set():
    """Guards the parametrized test below: a renamed example would otherwise stop running
    without anything going red."""
    assert sorted(p.name for p in EXAMPLES_DIR.glob("*.py")) == EXPECTED_EXAMPLES
    assert len(EXAMPLE_RUNS) == len(REFERENCE_PIDS) * len(EXPECTED_EXAMPLES)


@pytest.mark.parametrize(("example", "version"), EXAMPLE_RUNS)
def test_skill_example_runs(example: Path, version: str, tmp_path: Path):
    """Every example runs against either reference model and exits cleanly.

    Output goes to tmp_path so the examples that write files leave the repository alone.
    """
    result = _run([str(example), str(REFERENCE_PIDS[version]), "--out", str(tmp_path)])
    assert result.stdout.strip(), f"{example.name} produced no output"


@pytest.mark.parametrize("level", sorted(GRAPH_LEVELS))
def test_the_neo4j_example_takes_every_graph_level(level: str, tmp_path: Path):
    """SKILL.md offers ``process_flow`` beside the three P&ID levels for every graph exporter,
    so the example it points at takes all four: the level a process model is viewed at on the
    native 2.0.1 process fixture, the others on the reference P&ID."""
    model = SYNTHETIC_PROCESS_MODEL if level == "process_flow" else REFERENCE_MODEL
    result = _run(
        [
            str(EXAMPLES_DIR / "export_neo4j.py"),
            str(model),
            "--level",
            level,
            "--out",
            str(tmp_path),
        ]
    )
    assert f"Level {level}: " in result.stdout
    assert f"Level {level}: 0 nodes" not in result.stdout
    assert (tmp_path / "plant_relationships.csv").exists()


def test_the_neo4j_example_names_a_process_models_relationship_types(tmp_path: Path):
    """At ``process_flow`` the example says what the relationships are: the connections by
    class, the hierarchy, a delegated port and a measurement, each a type of its
    own with a key of its own. The fixture's control loop is a node (the seventh),
    with a ``composition`` relationship to the activity it composes (the third)."""
    result = _run(
        [
            str(EXAMPLES_DIR / "export_neo4j.py"),
            str(SYNTHETIC_PROCESS_MODEL),
            "--level",
            "process_flow",
            "--out",
            str(tmp_path),
        ]
    )
    assert "Level process_flow: 7 nodes, 9 edges" in result.stdout
    assert (
        "relationships: 2 InformationFlow, 2 Stream, 3 composition, 1 delegation, 1 measures"
        in result.stdout
    )
    assert (
        "process_flow:Step_Column hands port Port_ColumnFeed down to "
        "process_flow:Step_StrippingSection as Port_StrippingFeed  "
        "(edgeKey=delegation.Port_StrippingFeed)" in result.stdout
    )


def test_the_neo4j_example_says_when_a_level_views_another_kind_of_model(tmp_path: Path):
    """A P&ID has no process steps: its process_flow graph is empty, and the example says so
    instead of failing on the first node it expects."""
    result = _run(
        [
            str(EXAMPLES_DIR / "export_neo4j.py"),
            str(REFERENCE_MODEL),
            "--level",
            "process_flow",
            "--out",
            str(tmp_path),
        ]
    )
    assert "Level process_flow: 0 nodes, 0 edges" in result.stdout
    assert "Nothing at this level" in result.stdout


def test_inspect_script_human_output():
    result = _run([str(INSPECT_SCRIPT), str(REFERENCE_MODEL)])
    assert "Equipment:" in result.stdout
    assert "Validation issues:" in result.stdout


@pytest.mark.parametrize("version", sorted(REFERENCE_PIDS), ids=lambda v: f"dexpi-{v}")
def test_inspect_script_json_output(version: str):
    """--json is the reason this script exists alongside `pydexpi info`; it has to parse.

    The two reference P&IDs are the same plant, so the summary counts are the same.
    """
    result = _run([str(INSPECT_SCRIPT), str(REFERENCE_PIDS[version]), "--json"])
    summary = json.loads(result.stdout)

    assert summary["equipment_count"] == EXPECTED_EQUIPMENT
    assert summary["instrument_count"] == EXPECTED_INSTRUMENTS
    assert len(summary["equipment"]) == EXPECTED_EQUIPMENT
    assert all(item["label"] for item in summary["equipment"]), "get_display_name returned empty"
    assert summary["validation_issue_count"] == len(summary["mandatory_issues"]) + sum(
        count
        for level, count in summary["validation_issues_by_level"].items()
        if level != "Mandatory"
    )


def test_inspect_script_counts_every_flow():
    """The reference P&ID has no process content: every flow count is there, and zero."""
    summary = json.loads(_run([str(INSPECT_SCRIPT), str(REFERENCE_MODEL), "--json"]).stdout)
    for key in (
        "process_connection_count",
        "stream_count",
        "energy_flow_count",
        "information_flow_count",
    ):
        assert summary[key] == 0


def test_inspect_script_lenient_keeps_a_process_model():
    """The CO2 terminal omits Identifier on 410 of 523 objects needing it; --lenient keeps them."""
    strict = json.loads(_run([str(INSPECT_SCRIPT), str(CO2_MODEL), "--json"]).stdout)
    lenient = json.loads(_run([str(INSPECT_SCRIPT), str(CO2_MODEL), "--json", "--lenient"]).stdout)
    assert lenient["total_objects"] > 2 * strict["total_objects"]


def test_inspect_script_lists_a_few_mandatory_issues_per_rule():
    """A lenient process load fails the mandatory-attribute rule on 405 objects of the CO2
    terminal: the human output lists five per rule and counts the rest, so the other
    rule's lines are not buried; --json still lists every one."""
    human = _run([str(INSPECT_SCRIPT), str(CO2_MODEL), "--lenient"]).stdout
    full = json.loads(_run([str(INSPECT_SCRIPT), str(CO2_MODEL), "--json", "--lenient"]).stdout)

    rule = "pydexpi_mandatory_attribute_has_value"
    lines = [line for line in human.splitlines() if line.startswith(f"  ! {rule}: ")]
    assert len(lines) == 6
    assert lines[-1].endswith("... 400 more, 405 in all (--json lists every one)")
    assert sum(issue["rule"] == rule for issue in full["mandatory_issues"]) == 405
    assert "  ! pydexpi_model_references_in_composition_tree: " in human


def test_inspect_script_reads_a_file_strict_loading_refuses_with_lenient():
    """Tennessee Eastman holds ten Compositions DEXPI 2.0.1 has no owner for: strict refuses it,
    the script says why and exits 1, and --lenient reads it."""
    refused = subprocess.run(
        [sys.executable, str(INSPECT_SCRIPT), str(PROCESS_MODEL), "--json"],
        capture_output=True,
        check=False,
        text=True,
        timeout=120,
    )
    assert refused.returncode == 1
    assert "strict=False" in refused.stderr

    lenient = json.loads(
        _run([str(INSPECT_SCRIPT), str(PROCESS_MODEL), "--json", "--lenient"]).stdout
    )
    assert lenient["process_connection_count"] == 43
    assert lenient["stream_count"] == 42
    assert lenient["energy_flow_count"] == 1


def test_inspect_script_missing_file(tmp_path: Path):
    """A missing model exits 1 with a message, rather than raising a traceback at the user."""
    result = subprocess.run(
        [sys.executable, str(INSPECT_SCRIPT), str(tmp_path / "nope.xml")],
        capture_output=True,
        check=False,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    assert "No such file" in result.stderr
