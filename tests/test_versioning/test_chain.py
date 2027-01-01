"""``diff_chain``: each revision of a series compared with the one before it."""

import copy

import pytest

from pydexpi.diff import DiffResult
from pydexpi.loaders.public import load_json_file
from pydexpi.pydexpi_classes.pydexpi_classes import Nozzle, PipingNetworkSegment, Tank
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.versioning import ProjectionDiff, diff_chain
from tests.conftest import DATA_DIR


@pytest.fixture(scope="module")
def series():
    """Three revisions: a tank is added, then one segment gets another target."""
    first = load_json_file(DATA_DIR / "reference_pid.json")
    second = copy.deepcopy(first)
    second.conceptualModel.taggedPlantItems.append(Tank(tagName="T-777"))
    third = copy.deepcopy(second)
    instances = get_all_instances_in_model(third)
    segment = next(
        obj
        for obj in instances
        if isinstance(obj, PipingNetworkSegment) and isinstance(obj.targetItem, Nozzle)
    )
    segment.targetItem = next(
        obj for obj in instances if isinstance(obj, Nozzle) and obj is not segment.targetItem
    )
    return [("a", first), ("b", second), ("c", third)]


@pytest.mark.parametrize(("projection", "diff_type"), [(False, DiffResult), (True, ProjectionDiff)])
def test_adjacent_revisions_are_compared(series, projection, diff_type):
    chain = diff_chain(iter(series), projection=projection)

    assert [(step.old, step.new) for step in chain.transitions] == [("a", "b"), ("b", "c")]
    added, rewired = chain.transitions
    assert isinstance(added.diff, diff_type)
    assert added.counts["added"] == 1
    assert added.counts["removed"] == added.counts["rewired"] == 0
    assert rewired.counts["modified"] == rewired.counts["rewired"] == 1
    assert rewired.counts["added"] == rewired.counts["removed"] == 0
    assert chain.has_changes


def test_to_dict_holds_the_counts_and_their_sum(series):
    """The plant model is modified as well: it lists the tank."""
    (_, first), (_, second), _ = series
    chain = diff_chain([("a", first), ("b", second), ("a", first)], projection=True)
    assert chain.to_dict() == {
        "format_version": "1",
        "transitions": [
            {"old": "a", "new": "b", "added": 1, "removed": 0, "modified": 1, "rewired": 0},
            {"old": "b", "new": "a", "added": 0, "removed": 1, "modified": 1, "rewired": 0},
        ],
        "total": {"added": 1, "removed": 1, "modified": 2, "rewired": 0},
    }


def test_equal_revisions_have_no_changes(series):
    first = series[0]
    assert not diff_chain([first, first, first]).has_changes


@pytest.mark.parametrize("count", [0, 1])
def test_fewer_than_two_revisions_are_refused(series, count):
    with pytest.raises(ValueError, match="at least two revisions"):
        diff_chain(series[:count])
