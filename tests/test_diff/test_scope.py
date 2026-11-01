"""Scoped comparison and result filters.

Two different things, deliberately kept apart:

- *result filtering* (``id_diff(..., scope=...)``, ``DiffResult.for_objects`` and the domain
  filters) narrows an already computed whole-model diff;
- *comparison scope* (``PyDexpiDiffEngine.diff_objects``) compares two subtrees on their own.

They agree for changes inside a subtree and disagree at its boundary, and the tests pin both.
"""

from __future__ import annotations

import datetime

import pytest

from pydexpi.diff import (
    DIFF_FORMAT_VERSION,
    DiffResult,
    PyDexpiDiffEngine,
    id_diff,
    id_equality,
    subtree_ids,
)
from pydexpi.pydexpi_classes.pydexpi_classes import Nozzle
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model


@pytest.fixture()
def pair(loaded_example_dexpi):
    """The reference P&ID and a copy to edit."""
    return loaded_example_dexpi, loaded_example_dexpi.model_copy(deep=True)


def _equipment_with_nozzles(model):
    return next(item for item in model.conceptualModel.taggedPlantItems if item.nozzles)


def _changed_ids(diff: DiffResult) -> set[str]:
    ids = {entry.object_id for entry in diff.added_objects + diff.removed_objects}
    ids |= {entry.object_id_2 for entry in diff.modified_objects + diff.moved_objects}
    return ids


class TestSubtreeIds:
    def test_root_and_composition_descendants(self, pair):
        old, _ = pair
        equipment = _equipment_with_nozzles(old)
        ids = subtree_ids(old, equipment.id)
        assert equipment.id in ids
        assert {nozzle.id for nozzle in equipment.nozzles} <= ids
        assert ids == {obj.id for obj in get_all_instances_in_model(equipment)}

    def test_several_roots_and_a_missing_one(self, pair):
        old, _ = pair
        first, second = old.conceptualModel.taggedPlantItems[:2]
        ids = subtree_ids(old, [first.id, second.id, "not-there"])
        assert subtree_ids(old, first.id) | subtree_ids(old, second.id) == ids
        assert subtree_ids(old, "not-there") == set()


class TestScopedIdDiff:
    """``id_diff(scope=...)`` filters the whole-model diff to subtrees."""

    def test_one_piece_of_equipment(self, pair):
        old, new = pair
        equipment = _equipment_with_nozzles(new)
        equipment.nozzles[0].subTagName = "N-RENAMED"
        new.conceptualModel.taggedPlantItems[-1].tagName = "ELSEWHERE"

        scoped = id_diff(old, new, scope=[equipment.id])

        assert _changed_ids(scoped) == {equipment.nozzles[0].id}
        # The unscoped diff still sees both changes.
        assert len(id_diff(old, new).modified_objects) == 2

    def test_a_single_id_string_is_one_scope_root(self, pair):
        old, new = pair
        equipment = _equipment_with_nozzles(new)
        equipment.nozzles[0].subTagName = "N-RENAMED"
        assert id_diff(old, new, scope=equipment.id).modified_objects

    def test_added_object_inside_the_scope(self, pair):
        old, new = pair
        equipment = _equipment_with_nozzles(new)
        added = Nozzle(id="nozzle-added", subTagName="N99")
        equipment.nozzles.append(added)

        scoped = id_diff(old, new, scope=[equipment.id])
        assert [entry.object_id for entry in scoped.added_objects] == ["nozzle-added"]

    def test_a_piping_network_system(self, pair):
        old, new = pair
        system = new.conceptualModel.pipingNetworkSystems[0]
        system.segments[0].segmentNumber = "S-RENAMED"
        new.conceptualModel.pipingNetworkSystems[-1].lineNumber = "ELSEWHERE"

        scoped = id_diff(old, new, scope=[system.id])
        assert _changed_ids(scoped) == {system.segments[0].id}

    def test_a_selection_of_objects(self, pair):
        old, new = pair
        first, second, third = new.conceptualModel.taggedPlantItems[:3]
        for item, tag in ((first, "A"), (second, "B"), (third, "C")):
            item.tagName = tag

        scoped = id_diff(old, new, scope=[first.id, third.id])
        assert _changed_ids(scoped) == {first.id, third.id}

    def test_unknown_scope_id_is_refused(self, pair):
        with pytest.raises(ValueError, match="neither model: typo"):
            id_diff(*pair, scope=["typo"])

    def test_scope_root_on_one_side_only(self, pair):
        """A removed object is a valid scope: it exists in the old model."""
        old, new = pair
        removed = new.conceptualModel.taggedPlantItems.pop()
        scoped = id_diff(old, new, scope=[removed.id])
        assert removed.id in {entry.object_id for entry in scoped.removed_objects}


class TestDomainFilters:
    @pytest.fixture()
    def mixed(self, pair):
        old, new = pair
        new.conceptualModel.taggedPlantItems[0].tagName = "RENAMED"
        del new.diagram.groups[0]
        new.exportDateTime = datetime.datetime(2030, 1, 1)
        return id_diff(old, new, track_order=True)

    def test_each_filter_keeps_its_domain(self, mixed):
        assert {e.domain for e in mixed.semantic_only()._entries()} == {"conceptual"}
        assert {e.domain for e in mixed.graphics_only()._entries()} == {"graphics"}
        assert {e.domain for e in mixed.metadata_only()._entries()} == {"metadata"}
        assert {e.domain for e in mixed.in_domains("graphics", "metadata")._entries()} == {
            "graphics",
            "metadata",
        }

    def test_filters_partition_the_diff(self, mixed):
        parts = [mixed.semantic_only(), mixed.graphics_only(), mixed.metadata_only()]
        assert sum(len(part._entries()) for part in parts) == len(mixed._entries())

    def test_filters_keep_metadata_and_leave_the_original(self, mixed):
        before = mixed.model_dump(mode="json")
        filtered = mixed.graphics_only()
        assert (filtered.matching, filtered.track_order, filtered.format_version) == (
            "id",
            True,
            DIFF_FORMAT_VERSION,
        )
        assert mixed.model_dump(mode="json") == before

    def test_generic_predicate(self, mixed):
        removed_type = mixed.removed_objects[0].object_type
        only_that_type = mixed.filter(lambda entry: entry.object_type == removed_type)
        assert only_that_type.removed_objects
        assert {entry.object_type for entry in only_that_type._entries()} == {removed_type}


class TestComparisonScopeVersusFilter:
    """At a subtree's boundary the two notions disagree, and each says what it means."""

    @pytest.fixture()
    def valve_moved_between_segments(self, simple_dexpi_model_factory):
        old = simple_dexpi_model_factory()
        new = old.model_copy(deep=True)
        systems = new.conceptualModel.pipingNetworkSystems
        valve = systems[0].segments[0].items.pop(0)
        systems[1].segments[0].items.append(valve)
        return old, new, valve

    def test_filter_reports_a_boundary_crossing_as_a_move(self, valve_moved_between_segments):
        old, new, valve = valve_moved_between_segments
        segment_id = old.conceptualModel.pipingNetworkSystems[0].segments[0].id

        scoped = id_diff(old, new, scope=[segment_id])

        [moved] = scoped.moved_objects
        assert moved.object_id_1 == valve.id
        assert moved.old_parent_id == segment_id
        assert not scoped.removed_objects

    def test_comparison_scope_sees_it_leave(self, valve_moved_between_segments):
        old, new, valve = valve_moved_between_segments
        old_segment = old.conceptualModel.pipingNetworkSystems[0].segments[0]
        new_segment = new.conceptualModel.pipingNetworkSystems[0].segments[0]

        result = PyDexpiDiffEngine(id_equality).diff_objects(old_segment, new_segment)

        assert not result.moved_objects
        assert valve.id in {entry.object_id for entry in result.removed_objects}

    def test_comparison_scope_of_an_unchanged_subtree(self, pair):
        old, new = pair
        new.conceptualModel.taggedPlantItems[-1].tagName = "ELSEWHERE"
        equipment_old = _equipment_with_nozzles(old)
        equipment_new = _equipment_with_nozzles(new)
        assert (
            not PyDexpiDiffEngine(id_equality)
            .diff_objects(equipment_old, equipment_new)
            .has_changes
        )

    def test_comparison_scope_classifies_by_class(self, pair):
        old, new = pair
        group = next(group for group in new.diagram.groups if getattr(group, "groups", None))
        group.groups.clear()
        result = PyDexpiDiffEngine(id_equality).diff_objects(old.diagram, new.diagram)
        assert result.removed_objects
        assert {entry.domain for entry in result.removed_objects} == {"graphics"}
