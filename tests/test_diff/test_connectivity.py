"""Tests for the tag-level connectivity diff."""

from __future__ import annotations

import copy

import pytest

from pydexpi.diff import ConnectionEdge, connectivity_diff
from pydexpi.diff.connectivity import connection_edges
from pydexpi.loaders.public import load_xml_file
from pydexpi.pydexpi_classes.pydexpi_classes import PipingNetworkSegment
from pydexpi.versioning._index import _ModelIndex


@pytest.fixture()
def c01v04(training_test_cases_dir):
    return load_xml_file(training_test_cases_dir / "C01V04-VER.EX01.xml", strict=False)


@pytest.fixture()
def c03v04(training_test_cases_dir):
    return load_xml_file(training_test_cases_dir / "C03V04-VER.EX02.xml", strict=False)


def _segments(model):
    return [
        obj for obj in _ModelIndex(model).objects.values() if isinstance(obj, PipingNetworkSegment)
    ]


def test_nozzle_endpoints_are_named_by_equipment_and_nozzle_tag(c01v04):
    edges = connection_edges(c01v04)
    assert ConnectionEdge(segment="S1", source="P4711.N2", target="H1007.N1") in edges
    assert ConnectionEdge(segment="S1", source="H1007.N2", target="T4750.N1") in edges


def test_untagged_inline_valves_are_named_by_class_and_token(c03v04):
    """Untagged valves at segment ends get ``ClassName@token``, never an encounter counter."""
    edges = connection_edges(c03v04)
    assert (
        ConnectionEdge(
            segment="S1", source="OperatedValve@d447199ce9d0", target="BallValve@a46ac318a774"
        )
        in edges
    )


def test_model_without_segments_has_no_edges(training_test_cases_dir):
    model = load_xml_file(training_test_cases_dir / "E07V01-VER.EX01.xml", strict=False)
    assert connection_edges(model) == []
    assert not connectivity_diff(model, copy.deepcopy(model)).has_changes


def test_identical_models_have_no_changes(c01v04):
    assert not connectivity_diff(c01v04, copy.deepcopy(c01v04)).has_changes


@pytest.mark.parametrize("case", ["c01v04", "c03v04"])
def test_piping_toolkit_method_matches_query_method(case, request):
    """Both methods read the same endpoints on the training cases, so the comparison is clean."""
    model = request.getfixturevalue(case)
    assert connection_edges(model, method="piping_toolkit") == connection_edges(
        model, method="query"
    )


def test_unknown_connectivity_method_is_rejected(c01v04):
    with pytest.raises(ValueError, match="Unknown connectivity method"):
        connectivity_diff(c01v04, c01v04, method="bogus")


def test_moved_endpoint_is_rewired_not_added_and_removed(c01v04):
    new = copy.deepcopy(c01v04)
    segment = next(s for s in _segments(new) if s.targetItem is not None)
    old_target = segment.targetItem
    other = next(
        s.targetItem
        for s in _segments(new)
        if s.targetItem is not None and s.targetItem is not old_target
    )
    segment.targetItem = other

    # The piping_toolkit method derives each segment's ends from its items and connections, not
    # from segment.sourceItem/targetItem, so it would not see this edit. Use the query method,
    # which reads those fields directly.
    diff = connectivity_diff(c01v04, new, method="query")

    assert len(diff.rewired) == 1
    change = diff.rewired[0]
    assert change.old_target != change.new_target


def test_node_only_move_between_tee_ports_is_rewired(c01v04):
    """A move between two nodes of the same item (a tee's run vs. its branch) is a rewire.

    The endpoint item is unchanged, so an item-only comparison misses it; the boundary node
    is what distinguishes the attachment point.
    """
    new = copy.deepcopy(c01v04)
    index = _ModelIndex(new)
    segment = index.objects["PipingNetworkSegment-9"]  # ends at PipeTee-2, on PipingNode-14
    assert segment.targetItem is index.objects["PipeTee-2"]
    assert segment.targetNode is index.objects["PipingNode-14"]
    sibling = index.objects["PipingNode-16"]  # another node of the same tee
    assert segment.targetNode is not sibling

    # Same item, different node: no item change, only the node moves.
    segment.targetNode = sibling

    diff = connectivity_diff(c01v04, new, method="query")

    assert len(diff.rewired) == 1
    change = diff.rewired[0]
    assert change.old_target == change.new_target  # the item tag is unchanged
    assert change.old_target_node is not None
    assert change.new_target_node is not None
    assert change.old_target_node != change.new_target_node


def test_renamed_endpoint_is_not_reported_as_rewired(c01v04):
    """Renaming a still-connected endpoint changes its tag, not its identity: no rewire."""
    new = copy.deepcopy(c01v04)
    segment = next(s for s in _segments(new) if s.targetItem is not None)
    old_tag = segment.targetItem.subTagName
    segment.targetItem.subTagName = old_tag + "-renamed"

    diff = connectivity_diff(c01v04, new, method="query")

    assert diff.rewired == []
    assert not diff.has_changes


def test_removed_segment_is_reported_as_removed(c01v04):
    new = copy.deepcopy(c01v04)
    index = _ModelIndex(new)
    segment = next(s for s in _segments(new) if s.sourceItem is not None)
    location = index.location[segment.id]
    getattr(index.objects[location.parent_id], location.attribute).remove(segment)

    diff = connectivity_diff(c01v04, new)

    assert diff.added == [] and diff.rewired == []
    assert len(diff.removed) == 1
    assert diff.removed[0].source is not None


def test_id_diff_carries_connectivity_and_scoped_diff_does_not(c01v04):
    """A whole-model id diff reports the rewired connection; a scoped one has no connectivity."""
    from pydexpi.diff import id_diff

    new = copy.deepcopy(c01v04)
    segment = next(s for s in _segments(new) if s.targetItem is not None)
    segment.targetItem = next(
        s.targetItem
        for s in _segments(new)
        if s.targetItem is not None and s.targetItem is not segment.targetItem
    )

    whole = id_diff(c01v04, new)
    assert whole.connectivity is not None
    assert len(whole.connectivity.rewired) == 1

    scoped = id_diff(c01v04, new, scope=[segment.id])
    assert scoped.connectivity is None


def test_filters_do_not_keep_unrelated_connectivity(c01v04):
    """Filtering object entries must not carry over the full connectivity section.

    ``filter`` and its object-id scoping cannot tell which of the connectivity's segments a
    filtered diff still covers, so they mark it uncomputed; a rewire that every kept entry is
    unrelated to must not make the filtered diff report ``has_changes``. Domain filters keep it
    only when they keep the conceptual domain.
    """
    from pydexpi.diff import id_diff

    new = copy.deepcopy(c01v04)
    segment = next(s for s in _segments(new) if s.targetItem is not None)
    segment.targetItem = next(
        s.targetItem
        for s in _segments(new)
        if s.targetItem is not None and s.targetItem is not segment.targetItem
    )

    whole = id_diff(c01v04, new)
    assert whole.connectivity is not None and whole.connectivity.has_changes

    # Object-id and generic filters cannot scope connectivity: it is uncomputed, no change.
    for filtered in (whole.for_objects([]), whole.filter(lambda entry: False)):
        assert filtered.connectivity is None
        assert not filtered.has_changes

    # Domain filters: only the conceptual one is a wiring change, so it keeps the connectivity.
    assert whole.graphics_only().connectivity is None
    assert not whole.graphics_only().has_changes
    assert whole.metadata_only().connectivity is None
    assert not whole.metadata_only().has_changes
    assert whole.semantic_only().connectivity is not None
    assert whole.semantic_only().has_changes
