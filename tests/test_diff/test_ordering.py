"""Order-significant lists and the diff's order tracking.

DEXPI 2.0.1 declares the drawing's z-order (``RepresentationGroup.Groups``, inherited by
``Diagram``) ordered, so the diff compares it always; ``track_order`` now adds only pyDEXPI's own
reading, a segment's flow order.
"""

from __future__ import annotations

from pydexpi.diff import PyDexpiDiffEngine, TagEquality, id_diff
from pydexpi.diff.ordering import ORDERED_COMPOSITION, is_order_significant
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Diagram,
    PipingNetworkSegment,
    PlantModel,
    RepresentationGroup,
)


def test_the_ordered_lists():
    """z-order and a segment's flow order; everything else is a set."""
    assert is_order_significant(Diagram, "groups")
    assert is_order_significant(RepresentationGroup.model_construct(), "groups")
    assert is_order_significant(PipingNetworkSegment, "items")
    assert is_order_significant(PipingNetworkSegment, "connections")
    assert not is_order_significant(PlantModel, "taggedPlantItems")
    assert not is_order_significant(Diagram, "nodePositions")
    # 4 before R3: Diagram.groups and RepresentationGroup.groups left for the generated
    # is_ordered metadata, which DEXPI 2.0.1 sets on RepresentationGroup.Groups.
    assert len(ORDERED_COMPOSITION) == 2


class TestTrackOrder:
    def test_z_order_change_is_reported_always(self, loaded_example_dexpi):
        """DEXPI 2.0.1 orders a group's groups; it was reported only when tracked before R3."""
        old = loaded_example_dexpi
        new = old.model_copy(deep=True)
        groups = new.diagram.groups
        groups.insert(0, groups.pop())  # send the front-most drawing to the back

        assert (
            id_diff(old, new).modified_objects
            == id_diff(old, new, track_order=True).modified_objects
        )

        diff = id_diff(old, new, track_order=True)
        assert diff.track_order
        [modified] = diff.modified_objects
        [change] = modified.changes
        assert (modified.object_type, modified.domain) == ("Diagram", "graphics")
        assert (change.attribute_name, change.category) == ("groups", "composition")
        assert change.old_value == [group.id for group in old.diagram.groups]
        assert change.new_value == [group.id for group in groups]

    def test_segment_flow_order_is_reported_only_when_tracked(self, loaded_example_dexpi):
        old = loaded_example_dexpi
        new = old.model_copy(deep=True)
        segment = next(
            segment
            for system in new.conceptualModel.pipingNetworkSystems
            for segment in system.segments
            if len(segment.connections) > 1
        )
        segment.connections.reverse()

        assert not id_diff(old, new).has_changes

        diff = id_diff(old, new, track_order=True)
        assert [
            (change.attribute_name, change.category)
            for modified in diff.modified_objects
            for change in modified.changes
        ] == [("connections", "composition")]

    def test_unordered_lists_are_never_reordered(self, loaded_example_dexpi):
        old = loaded_example_dexpi
        new = old.model_copy(deep=True)
        new.conceptualModel.taggedPlantItems.reverse()
        new.conceptualModel.pipingNetworkSystems.reverse()
        assert not id_diff(old, new, track_order=True).has_changes

    def test_additions_alone_are_not_a_reorder(self, loaded_example_dexpi):
        """Removing a group reports the removal, not a reorder of the survivors."""
        old = loaded_example_dexpi
        new = old.model_copy(deep=True)
        del new.diagram.groups[len(new.diagram.groups) // 2]

        diff = id_diff(old, new, track_order=True)
        assert diff.removed_objects
        assert not [
            change
            for modified in diff.modified_objects
            for change in modified.changes
            if change.category == "composition"
        ]

    def test_tag_matching_tracks_order_too(self, simple_dexpi_model_factory):
        """With tag matching the ids differ; old ids in old order, new ids in new order."""
        old = simple_dexpi_model_factory()
        new = old.model_copy(deep=True)
        segment = new.conceptualModel.pipingNetworkSystems[0].segments[0]
        for number, valve in enumerate(segment.items):
            valve.pipingComponentNumber = f"V-{number}"
        for number, valve in enumerate(
            old.conceptualModel.pipingNetworkSystems[0].segments[0].items
        ):
            valve.pipingComponentNumber = f"V-{number}"
        segment.items.reverse()

        diff = PyDexpiDiffEngine(TagEquality(), track_order=True).diff(old, new)
        reorders = [
            change
            for modified in diff.modified_objects
            for change in modified.changes
            if change.category == "composition"
        ]
        assert [change.attribute_name for change in reorders] == ["items"]
