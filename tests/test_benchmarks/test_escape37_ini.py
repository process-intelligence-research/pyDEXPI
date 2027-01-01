"""The frozen INI baseline: what it reports for each kind of change."""

from types import SimpleNamespace

import pytest

from benchmarks.escape37.baselines.ini import atomic_change_lines, format_semantic_diff, hlc_agg
from benchmarks.escape37.baselines.ini.connections import extract_connections
from benchmarks.escape37.baselines.ini.projection import ast_to_str, dexpi_to_ast
from benchmarks.escape37.baselines.ini.semantic import HLCType
from benchmarks.escape37.scenarios import BASE_MODEL, load
from pydexpi.pydexpi_classes.pydexpi_classes import (
    BlindFlange,
    Nozzle,
    PipingNetworkSegment,
    PipingNetworkSystem,
    PressureVessel,
)

H1007 = "[EQUIPMENT.H1007]\ntagName = H1007\nid = e1\n"
H1008 = "[EQUIPMENT.H1008]\ntagName = H1008\nid = e2\n"
N1 = "[EQUIPMENT.H1007.nozzles.N1]\nsubTagName = N1\nid = n1\n"
SEGMENT = "[PIPING.L1.segments._0]\nsegmentNumber = S1\nid = s1\n"


@pytest.fixture
def changes(tmp_path):
    """Compare two INI texts."""

    def compare(old: str, new: str):
        for name, text in (("old.ini", old), ("new.ini", new)):
            (tmp_path / name).write_text(text, encoding="utf-8")
        return hlc_agg(tmp_path / "old.ini", tmp_path / "new.ini")

    return compare


def _types(result) -> list[HLCType]:
    return [change.type for change in result]


def test_equal_files_have_no_changes(changes):
    assert changes(H1007, H1007) == []


def test_a_new_id_is_not_a_change(changes):
    assert changes(H1007, H1007.replace("e1", "e9")) == []


def test_added_and_removed(changes):
    assert _types(changes(H1007, H1007 + H1008)) == [HLCType.ADDED]
    assert _types(changes(H1007 + H1008, H1007)) == [HLCType.REMOVED]


def test_modified_attribute_keeps_both_values(changes):
    (change,) = changes(H1007 + "size = DN 80\n", H1007 + "size = DN 100\n")
    assert change.type is HLCType.MODIFIED
    assert [(a.name, a.old, a.new) for a in change.attr_changes] == [("size", "DN 80", "DN 100")]


def test_a_rename_is_one_change_for_the_whole_subtree(changes):
    (change,) = changes(H1007 + N1, (H1007 + N1).replace("H1007", "H1007R"))
    assert change.type is HLCType.MODIFIED
    assert change.object_id == "H1007"


def test_moved_to_another_parent(changes):
    moved = N1.replace("H1007", "H1008")
    result = changes(H1007 + N1 + H1008, H1007 + H1008 + moved)
    assert [(c.type, c.old_path, c.new_path) for c in result] == [
        (HLCType.MOVED, "EQUIPMENT.H1007.nozzles.N1", "EQUIPMENT.H1008.nozzles.N1")
    ]


def test_rewired_endpoint(changes):
    target = "[PIPING.L1.segments._0.targetItem]\nid = {}\n"
    (change,) = changes(SEGMENT + target.format("n1"), SEGMENT + target.format("n2"))
    assert change.type is HLCType.REWIRED
    assert change.object_id == "S1"


def test_report_groups_changes_by_type(changes):
    report = format_semantic_diff(changes(H1007, H1008), "old", "new")
    assert "== ADDED (1) ==" in report
    assert "== REMOVED (1) ==" in report


def test_atomic_lines_skip_ids(tmp_path):
    old, new = tmp_path / "old.ini", tmp_path / "new.ini"
    old.write_text(H1007 + "size = 80\n", encoding="utf-8")
    new.write_text(H1007.replace("e1", "e9") + "size = 100\n", encoding="utf-8")
    assert atomic_change_lines(str(old), str(new)) == [("-", "size = 80"), ("+", "size = 100")]


def test_list_elements_are_named_by_tag_and_escaped():
    text = ast_to_str({"EQUIPMENT": [{"tagName": "Pump A.1", "size": 5}, {"size": 6}]})
    assert text.splitlines() == [
        "[EQUIPMENT]",
        "Pump_20A_2E1",
        "_1",
        "[EQUIPMENT.Pump_20A_2E1]",
        "tagName = Pump A.1",
        "size = 5",
        "[EQUIPMENT._1]",
        "size = 6",
    ]


def test_a_list_of_scalars_is_refused():
    with pytest.raises(ValueError, match="must be dicts"):
        ast_to_str({"L": [1, 2]})


def _model(systems, items=()):
    return SimpleNamespace(
        conceptualModel=SimpleNamespace(pipingNetworkSystems=systems, taggedPlantItems=list(items))
    )


def test_connections_name_nozzles_by_their_equipment():
    nozzles = [Nozzle(subTagName="N1"), Nozzle(subTagName="N2")]
    items = [
        PressureVessel(tagName=tag, nozzles=[nozzle])
        for tag, nozzle in zip(("E1", "E2"), nozzles, strict=True)
    ]
    segment = PipingNetworkSegment(sourceItem=nozzles[0], targetItem=nozzles[1])
    (connection,) = extract_connections(
        _model([PipingNetworkSystem(segments=[segment], lineNumber="L1")], items)
    )
    assert (connection["FROM"], connection["TO"]) == ("E1.N1", "E2.N2")
    assert (connection["NETWORK"], connection["SEGMENT"]) == ("L1", "_0")


def test_connections_number_untagged_items_and_skip_open_ends():
    closed = PipingNetworkSegment(sourceItem=BlindFlange(), targetItem=BlindFlange())
    open_ended = PipingNetworkSegment(sourceItem=BlindFlange(), targetItem=None)
    (connection,) = extract_connections(
        _model([PipingNetworkSystem(segments=[closed, open_ended])])
    )
    assert (connection["FROM"], connection["TO"]) == ("BlindFlange#1", "BlindFlange#2")


def test_the_projection_of_the_base_model_lists_its_connections():
    ast = dexpi_to_ast(load(BASE_MODEL))
    assert len(ast["CONNECTIONS"]) == 19
    assert "H1007.N2 -> T4750.N1" in {c["tagName"] for c in ast["CONNECTIONS"]}
