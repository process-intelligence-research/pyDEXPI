"""Smoke test of the ESCAPE 37 benchmark: a few measurements, and the published numbers.

The full run takes minutes, so the XML baselines are measured here on two small files only and
APTED only if its extra is installed.
"""

import json

import pytest

from benchmarks.escape37 import __main__ as cli, measure, report
from benchmarks.escape37.baselines import xml
from benchmarks.escape37.scenarios import BASE_MODEL, SCENARIOS, ScenarioError, apply, load
from pydexpi.versioning import model_to_projection


@pytest.fixture
def xml_pair(tmp_path):
    """Two files that differ in one attribute value and one added element."""
    old, new = tmp_path / "old.xml", tmp_path / "new.xml"
    old.write_text('<a>\n<b x="1"/>\n</a>\n', encoding="utf-8")
    new.write_text('<a>\n<b x="2"/>\n<c/>\n</a>\n', encoding="utf-8")
    return old, new


def test_xml_baselines_count_lines_and_elements(xml_pair):
    assert xml.raw_line_diff(*xml_pair) == 3
    assert xml.sequence_aligned_diff(*xml_pair) == 3


def test_apted_counts_node_edits(xml_pair):
    pytest.importorskip("apted")
    assert xml.apted_diff(*xml_pair) == 2


def test_one_scenario_gives_the_published_counts(tmp_path):
    """S4 changes one attribute of one nozzle node."""
    ini = measure.ini_scenarios(tmp_path, sids=["S4"], pairs=[])["singles"]["S4"]
    assert (ini["atomic"], ini["semantic"]) == (12, 1)
    assert "# semantic: 1 high-level change(s)" in measure.ini_report(tmp_path)

    git = measure.git_scenarios(sids=["S4"], pairs=[])["singles"]["S4"]
    assert git == {"atomic": 4, "atomic_conceptual": 4, "semantic": 1, "semantic_all": 1}


def test_one_transition_gives_the_published_counts(tmp_path):
    counts = measure.revision_series(tmp_path, ["v7", "v8"])["v7_v8"]
    assert counts == {
        "ini_naive": 20,
        "ini_atomic": 4,
        "ini_semantic": 16,
        "git_atomic": 30,
        "git_semantic": 16,
        "git_added": 4,
        "git_removed": 0,
        "git_modified": 12,
        "git_rewired": 0,
    }


@pytest.mark.parametrize("sid", SCENARIOS)
def test_an_edited_model_can_still_be_projected(sid):
    """A scenario must not leave two objects with one id, which the projection refuses."""
    model = load(BASE_MODEL)
    before = model_to_projection(model)
    assert apply(model, sid)
    assert (model_to_projection(model) != before) == (sid != "S8")


def test_a_scenario_that_does_not_fit_the_model_fails():
    model = load(BASE_MODEL)
    model.conceptualModel.taggedPlantItems.clear()
    with pytest.raises(ScenarioError, match="no Tank"):
        apply(model, "S4")


def test_wrapped_lines_keep_their_indent():
    assert report.wrap_verbatim("  aa bb cc\n\nd", width=7) == ["  aa bb", "  cc", "d"]
    assert report.wrap_verbatim(" n: a b c", width=7) == [" n:", " a b c"]
    assert report.wrap_verbatim(" n: a b", width=7) == [" n: a b"]


def _results() -> dict:
    """Results of the right shape with made-up counts."""
    counts = {"atomic": 2, "semantic": 1}
    pairs = {"".join(pair): counts for pair in measure.composites()}
    scenarios = {"singles": dict.fromkeys(SCENARIOS, counts), "composites": pairs}
    noise = {sid: {"raw_xml": 1000 + i} for i, sid in enumerate(SCENARIOS)}
    record = dict.fromkeys(
        (
            "ini_naive",
            "ini_atomic",
            "ini_semantic",
            "git_atomic",
            "git_semantic",
            "git_added",
            "git_removed",
            "git_modified",
            "git_rewired",
        ),
        1,
    )
    ids = dict.fromkeys(
        ("total", "tagged", "untagged", "non_graphical", "non_graphical_untagged"), 1
    )
    return {
        "ids": {"file": "x.xml", **ids},
        "xml": {"noise_a": noise, "noise_b": noise},
        "ini": {**scenarios, "report": "ini text"},
        "git": {**scenarios, "report": "git text"},
        "series": {"v3_v4": record, "v4_v5": record},
    }


def test_the_report_is_written_from_the_last_results(tmp_path):
    work, out = tmp_path / "work", tmp_path / "out"
    work.mkdir()
    (work / "results.json").write_text(json.dumps(_results()), encoding="utf-8")
    cli.main(["--out", str(out), "--work-dir", str(work), "--report-only"])

    assert "1,000--1,005" in (out / "ev_xml_baselines.tex").read_text(encoding="utf-8")
    composites = (out / "ev_atomic_semantic.tex").read_text(encoding="utf-8")
    assert r"S1/S2 & Tag + Nozzle & 2* & 1* & 2* & 1* \\" in composites
    assert r"& 5/6 & 0.2 & 5/6 & 0.2 \\" in composites
    summary = json.loads((out / "evaluation_summary.json").read_text(encoding="utf-8"))
    assert summary["real_data"]["series_totals"]["git_semantic"] == 2


def test_no_report_without_all_sections(tmp_path, capsys):
    with pytest.raises(SystemExit):
        cli.main(["--out", str(tmp_path), "--work-dir", str(tmp_path), "--report-only"])
    assert "ids, xml, ini, git, series not measured yet" in capsys.readouterr().err
