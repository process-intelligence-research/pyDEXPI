"""Tests for the diff engine module.

This module tests the PyDexpiDiffEngine class and its ability to detect:
- Added objects
- Removed objects
- Modified objects (data and reference attribute changes)
- Moved objects (objects that changed parent in the composition hierarchy)
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from pydexpi.diff.engine import PyDexpiDiffEngine
from pydexpi.diff.semantic_equality import TagEquality, id_equality
from pydexpi.pydexpi_classes.plant import piping, processEquipment
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EngineeringModel,
    HeatTracingTypeClassification,
    PlantModel,
    Undefined,
)
from pydexpi.toolkits.display_name import get_tag
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

type ModelFactory = Callable[[], EngineeringModel]
type PnsFactory = Callable[[int], piping.PipingNetworkSegment]


@pytest.fixture()
def basic_diff_engine() -> PyDexpiDiffEngine:
    """Create a basic diff engine with ID-based equality."""
    return PyDexpiDiffEngine(semantic_equality=id_equality)


@pytest.fixture()
def tag_diff_engine() -> PyDexpiDiffEngine:
    """Create a diff engine with tag-based equality."""
    return PyDexpiDiffEngine(semantic_equality=TagEquality())


class TestDiffEngineBasicSetup:
    """Test the basic setup and initialization of the diff engine."""

    def test_init(self, basic_diff_engine: PyDexpiDiffEngine) -> None:
        """Test that the diff engine initializes correctly."""
        assert basic_diff_engine.semantic_equality is not None
        assert basic_diff_engine._object_map1 == {}
        assert basic_diff_engine._object_map2 == {}

    def test_reset(
        self, basic_diff_engine: PyDexpiDiffEngine, simple_dexpi_model_factory: ModelFactory
    ) -> None:
        """Test that reset clears all internal state."""
        model1 = simple_dexpi_model_factory()
        model2 = simple_dexpi_model_factory()

        # Run a diff to populate internal state
        basic_diff_engine.diff(model1, model2)

        # Verify state was populated
        assert len(basic_diff_engine._object_map1) > 0
        assert len(basic_diff_engine._object_map2) > 0

        # Reset and verify all state is cleared
        basic_diff_engine.reset()
        assert basic_diff_engine._object_map1 == {}
        assert basic_diff_engine._object_map2 == {}
        assert basic_diff_engine._semantic_map == {}
        assert basic_diff_engine._second_semantic_map == {}
        assert basic_diff_engine._container_map1 == {}
        assert basic_diff_engine._container_map2 == {}
        assert basic_diff_engine._non_mapped_obj1 == []
        assert basic_diff_engine._non_mapped_obj2 == []

    def test_for_several_matches_compositional_is_preferred(
        self,
        tag_diff_engine: PyDexpiDiffEngine,
    ) -> None:
        """Test that when multiple potential matches are found, the one with a compositional match is preferred."""
        model1 = EngineeringModel(
            conceptualModel=PlantModel(
                pipingNetworkSystems=[
                    piping.PipingNetworkSystem(
                        lineNumber="sys-1",
                        segments=[
                            piping.PipingNetworkSegment(segmentNumber="seg-1"),
                            piping.PipingNetworkSegment(segmentNumber="seg-2"),
                        ],
                    ),
                    piping.PipingNetworkSystem(
                        lineNumber="sys-2",
                        segments=[
                            piping.PipingNetworkSegment(segmentNumber="seg-3"),
                            piping.PipingNetworkSegment(segmentNumber="seg-4"),
                        ],
                    ),
                ],
            )
        )

        model2 = model1.model_copy(deep=True)

        # Change the number of a segment in model2 to another segments number to create a conflict
        # for the diff engine. Then, test to see if the segment in the compositional hierarchy of
        # is preferred as match.
        original_item1 = model1.conceptualModel.pipingNetworkSystems[0].segments[0]
        original_item2 = model2.conceptualModel.pipingNetworkSystems[0].segments[0]
        changed_item2 = model2.conceptualModel.pipingNetworkSystems[1].segments[0]
        changed_item2.segmentNumber = original_item1.segmentNumber

        # Assert that the diff engine prefers to match the original item with it's counterpart
        # because of the compositional hierarchy
        _ = tag_diff_engine.diff(model1, model2)

        assert tag_diff_engine._semantic_map[original_item1.id] == original_item2.id
        # `matches` is both passes' pairs, as a copy.
        matches = tag_diff_engine.matches
        assert matches[original_item1.id] == original_item2.id
        assert len(matches) == len(tag_diff_engine._semantic_map) + len(
            tag_diff_engine._second_semantic_map
        )
        matches.clear()
        assert tag_diff_engine.matches


class TestDiffEngineNoChanges:
    """Test the diff engine with identical models."""

    def test_identical_models(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test that identical models produce no changes."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        result = basic_diff_engine.diff(model1, model2)

        assert len(result.added_objects) == 0
        assert len(result.removed_objects) == 0
        assert len(result.modified_objects) == 0
        assert len(result.moved_objects) == 0
        assert not result.has_changes


class TestDiffEngineAddedObjects:
    """Test the diff engine's ability to detect added objects."""

    def test_added_valve(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test detection of a newly added valve."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        # Add a new valve to model2
        new_valve = piping.BallValve(id="new-valve", pipingComponentNumber="V-NEW")
        model2.conceptualModel.pipingNetworkSystems[0].segments[0].items.append(new_valve)

        result = basic_diff_engine.diff(model1, model2)

        assert len(result.added_objects) == 1
        assert result.added_objects[0].object_id == "new-valve"
        assert result.added_objects[0].object_type == "BallValve"
        assert len(result.removed_objects) == 0
        assert result.has_changes

    def test_added_equipment(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test detection of newly added equipment."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        # Add a new pump to model2
        new_pump = processEquipment.Pump(id="new-pump", tagName="P-001")
        model2.conceptualModel.taggedPlantItems.append(new_pump)

        result = basic_diff_engine.diff(model1, model2)

        assert len(result.added_objects) == 1
        assert result.added_objects[0].object_id == "new-pump"
        assert result.added_objects[0].object_type == "Pump"
        assert result.added_objects[0].tag == "P-001"

    def test_added_nested_objects(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
        simple_pns_factory: PnsFactory,
    ) -> None:
        """Test detection of a newly added piping network system."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        # Add a new piping network system to model2
        new_pns = simple_pns_factory(no_valves=2)
        new_system = piping.PipingNetworkSystem(id="new-system", segments=[new_pns])
        model2.conceptualModel.pipingNetworkSystems.append(new_system)

        result = basic_diff_engine.diff(model1, model2)

        # Should detect 1 system, 1 segment, 2 valves, 2 pipes, and 4 nodes (2 for each valve)
        all_objects_in_new_system = get_all_instances_in_model(new_system)
        assert len(result.added_objects) == len(all_objects_in_new_system)
        added_ids = [obj.object_id for obj in result.added_objects]
        assert "new-system" in added_ids


class TestDiffEngineRemovedObjects:
    """Test the diff engine's ability to detect removed objects."""

    def test_removed_metadata(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test detection of a removed metadata object

        Metadata is a simple object without children or incoming or outgoing references."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        # Remove the metadata from model2
        removed_metadata = model2.conceptualModel.metaData
        model2.conceptualModel.metaData = None

        result = basic_diff_engine.diff(model1, model2)

        assert len(result.removed_objects) == 1
        assert result.removed_objects[0].object_id == removed_metadata.id
        assert result.removed_objects[0].object_type == "MetaData"
        assert len(result.added_objects) == 0
        assert result.has_changes

    def test_removed_equipment(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test detection of removed equipment with basic nesting."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        # Remove equipment from model2
        removed_tank = model2.conceptualModel.taggedPlantItems.pop(0)

        result = basic_diff_engine.diff(model1, model2)

        tank_objects = get_all_instances_in_model(removed_tank)

        assert len(result.removed_objects) == len(tank_objects)
        removed_ids = [obj.object_id for obj in result.removed_objects]
        assert removed_tank.id in removed_ids

    def test_removed_piping_system(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test detection of a removed piping network system with complex nesting."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        # Remove a piping network system from model2
        removed_system = model2.conceptualModel.pipingNetworkSystems.pop(0)

        result = basic_diff_engine.diff(model1, model2)

        # Should detect the removed system and all its contained objects
        system_objects = get_all_instances_in_model(removed_system)
        assert len(result.removed_objects) == len(system_objects)
        removed_ids = [obj.object_id for obj in result.removed_objects]
        assert removed_system.id in removed_ids


class TestDiffEngineModifiedObjects:
    """Test the diff engine's ability to detect modified objects."""

    def test_modified_data_attribute(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test detection of a changed data attribute."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        # Find and modify a valve's data attribute in model2
        tank1 = model1.conceptualModel.taggedPlantItems[0]
        tank2 = model2.conceptualModel.taggedPlantItems[0]

        # Should not be registered as change
        tank1.tagName = "T-1"
        tank2.tagName = "T-1"

        # Changed attribute that should be registered as change
        tank1.tagNameSuffix = "T-ORIGINAL"
        tank2.tagNameSuffix = "T-MODIFIED"

        result = basic_diff_engine.diff(model1, model2)

        assert len(result.modified_objects) == 1
        modified = result.modified_objects[0]
        assert modified.object_id_1 == tank1.id
        assert modified.object_id_2 == tank2.id
        assert len(modified.changes) == 1
        change_attrs = [change.attribute_name for change in modified.changes]
        assert "tagNameSuffix" in change_attrs

    def test_modified_multiple_attributes(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test detection of several changed data attributes."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        # Find and modify a valve's data attribute in model2
        valve1 = model1.conceptualModel.pipingNetworkSystems[0].segments[0].items[0]
        valve2 = model2.conceptualModel.pipingNetworkSystems[0].segments[0].items[0]

        valve1.heatTracingType = HeatTracingTypeClassification.HEATTRACINGSYSTEM
        valve2.heatTracingType = HeatTracingTypeClassification.ELECTRICALHEATTRACINGSYSTEM

        valve1.heatTracingTypeRepresentation = "Type A"
        valve2.heatTracingTypeRepresentation = "Type B"

        result = basic_diff_engine.diff(model1, model2)

        assert len(result.modified_objects) == 1
        modified = result.modified_objects[0]
        assert modified.object_id_1 == valve1.id
        assert modified.object_id_2 == valve2.id
        assert len(modified.changes) == 2
        change_attrs = [change.attribute_name for change in modified.changes]
        assert "heatTracingType" in change_attrs
        assert "heatTracingTypeRepresentation" in change_attrs

    def test_modified_reference_attribute(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test detection of a changed reference attribute."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        # Find and modify a pipe's targetItem reference attribute in model2
        pipe1 = model1.conceptualModel.pipingNetworkSystems[0].segments[0].connections[0]
        pipe2 = model2.conceptualModel.pipingNetworkSystems[0].segments[0].connections[0]

        pipe2.targetItem = model2.conceptualModel.pipingNetworkSystems[1].segments[0].items[0]

        result = basic_diff_engine.diff(model1, model2)
        assert len(result.modified_objects) == 1
        modified = result.modified_objects[0]
        assert modified.object_id_1 == pipe1.id
        assert modified.object_id_2 == pipe2.id
        assert len(modified.changes) == 1
        change = modified.changes[0]
        assert change.attribute_name == "targetItem"
        assert change.old_value == pipe1.targetItem
        assert change.new_value == pipe2.targetItem


class TestDiffEngineMovedObjects:
    """Test the diff engine's ability to detect moved objects."""

    def test_moved_valve_between_segments(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test detection of a valve moved from one segment to another."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        # Move a valve from the first segment to the second segment in model2
        segment1 = model2.conceptualModel.pipingNetworkSystems[0].segments[0]
        segment2 = model2.conceptualModel.pipingNetworkSystems[1].segments[0]

        valve_to_move = segment1.items.pop(0)
        segment2.items.append(valve_to_move)

        result = basic_diff_engine.diff(model1, model2)

        assert len(result.moved_objects) == 1
        moved = result.moved_objects[0]
        assert moved.object_id_1 == valve_to_move.id
        assert moved.object_id_2 == valve_to_move.id

    def test_moved_object_no_false_positives(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test that objects staying in place are not flagged as moved."""
        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        result = basic_diff_engine.diff(model1, model2)

        assert len(result.moved_objects) == 0


class TestDiffEngineComplexScenarios:
    """Test the diff engine with complex scenarios involving multiple change types."""

    def test_multiple_change_types(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test detection of added, removed, and modified objects in the same diff."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        segment2_0 = model2.conceptualModel.pipingNetworkSystems[0].segments[0]
        segment2_1 = model2.conceptualModel.pipingNetworkSystems[1].segments[0]

        # Move an object from segment2_0 to segment2_1 to set up for testing moved objects detection
        # in the second pass
        object_to_move = segment2_0.items.pop(0)
        segment2_1.items.append(object_to_move)

        # Add an object to model2
        new_valve = piping.BallValve(id="added-valve", pipingComponentNumber="V-ADD")
        segment2_0.items.append(new_valve)

        # Remove an object from model2 (remove the first existing valve)
        segment2_1.items.pop(0)

        # Modify an object in model2 (modify another existing valve if we have one)
        valve_to_modify = segment2_0.items[0]
        valve_to_modify.pipingComponentNumber = "V-MOD"

        result = basic_diff_engine.diff(model1, model2)

        assert result.has_changes
        assert len(result.moved_objects) == 1
        assert len(result.added_objects) == 1
        assert len(result.removed_objects) >= 1
        assert len(result.modified_objects) >= 1

    def test_multiple_changes_to_same_object(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test detection of multiple changes to the same object."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        # Find an existing valve and modify it in multiple ways in model2
        valve1 = model1.conceptualModel.pipingNetworkSystems[0].segments[0].items[0]
        valve2 = model2.conceptualModel.pipingNetworkSystems[0].segments[0].items.pop(0)

        # Move the valve to a different segment
        model2.conceptualModel.pipingNetworkSystems[1].segments[0].items.append(valve2)

        # Change a data attribute
        valve1.pipingComponentNumber = "V-ORIGINAL"
        valve2.pipingComponentNumber = "V-MODIFIED"

        result = basic_diff_engine.diff(model1, model2)

        assert len(result.modified_objects) == 1
        assert len(result.moved_objects) == 1

    def test_empty_models(self, basic_diff_engine: PyDexpiDiffEngine) -> None:
        """Test diff of two empty models."""

        model1 = EngineeringModel(id="model-1")
        model2 = model1.model_copy(deep=True)

        result = basic_diff_engine.diff(model1, model2)

        assert not result.has_changes

    def test_one_empty_model(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test diff where one model is empty and the other is not."""

        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        # Empty model2's conceptual model but keep the EngineeringModel structure
        model2.conceptualModel = PlantModel()

        result = basic_diff_engine.diff(model1, model2)

        # All objects in model1's conceptualModel should be detected as removed
        assert len(result.removed_objects) == len(
            get_all_instances_in_model(model1.conceptualModel)
        )
        assert result.has_changes

    def test_loaded_example_model(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        loaded_example_dexpi: PlantModel,
    ) -> None:
        """Test diff of a loaded example model against itself."""

        model1 = loaded_example_dexpi
        model2 = model1.model_copy(deep=True)

        result = basic_diff_engine.diff(model1, model2)

        assert not result.has_changes


class TestDiffEngineTagSemanticMapping:
    """Test the semantic mapping functionality of the diff engine based on tag equality."""

    def test_semantic_map_identical_ids(
        self,
        basic_diff_engine: PyDexpiDiffEngine,
        simple_dexpi_model_factory: ModelFactory,
    ) -> None:
        """Test that semantic map is correctly populated for identical models."""
        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)

        _ = basic_diff_engine.diff(model1, model2)

        # All objects should be mapped
        assert len(basic_diff_engine._semantic_map) > 0
        assert len(basic_diff_engine._non_mapped_obj1) == 0
        assert len(basic_diff_engine._non_mapped_obj2) == 0

    def test_semantic_map_different_ids_same_tags(
        self,
        tag_diff_engine: PyDexpiDiffEngine,
    ) -> None:
        """Test semantic mapping with tag-based equality and different IDs."""
        model1 = EngineeringModel(
            conceptualModel=PlantModel(
                taggedPlantItems=[
                    processEquipment.Tank(id="tank-1", tagName="EQ-001"),
                    processEquipment.Pump(id="pump-1", tagName="EQ-002"),
                ],
            )
        )

        # Rebuilding the same model but with different IDs to test tag-based semantic mapping
        model2 = EngineeringModel(
            conceptualModel=PlantModel(
                taggedPlantItems=[
                    processEquipment.Tank(id="tank-2", tagName="EQ-001"),
                    processEquipment.Pump(id="pump-2", tagName="EQ-002"),
                ],
            )
        )

        result = tag_diff_engine.diff(model1, model2)

        # Objects should be matched by tags, not IDs, so there should not be changes detected
        assert not result.has_changes


class TestMovesBetweenAttributes:
    """A move is a change of parent *or* of the parent's attribute holding the object."""

    @staticmethod
    def _process_model(attribute: str) -> EngineeringModel:
        from pydexpi.pydexpi_classes.pydexpi_classes import Absorbing, ProcessModel, QualifiedValue

        value = QualifiedValue(id="qv-1", value=1.0)
        step = Absorbing(id="abs-1", identifier="A-1", **{attribute: [value]})
        return EngineeringModel(
            id="root", conceptualModel=ProcessModel(id="pm", processSteps=[step])
        )

    def test_same_parent_other_attribute_is_a_move(self, basic_diff_engine) -> None:
        """Moving a value from ``pressure`` to ``temperature`` of the same step is reported.

        It used to be invisible: the move check compared container ids only.
        """
        result = basic_diff_engine.diff(
            self._process_model("pressure"), self._process_model("temperature")
        )

        [moved] = result.moved_objects
        assert (moved.object_id_1, moved.old_parent_id, moved.new_parent_id) == (
            "qv-1",
            "abs-1",
            "abs-1",
        )
        assert (moved.old_container_attribute, moved.new_container_attribute) == (
            "pressure",
            "temperature",
        )
        assert moved.domain == "conceptual"

    def test_moves_between_parents_name_the_attributes(
        self, basic_diff_engine, simple_dexpi_model_factory
    ) -> None:
        """An ordinary reparenting reports the container attribute on both sides."""
        model1 = simple_dexpi_model_factory()
        model2 = model1.model_copy(deep=True)
        systems = model2.conceptualModel.pipingNetworkSystems
        valve = systems[0].segments[0].items.pop(0)
        systems[1].segments[0].items.append(valve)

        [moved] = basic_diff_engine.diff(model1, model2).moved_objects
        assert moved.object_id_1 == valve.id
        assert (moved.old_container_attribute, moved.new_container_attribute) == (
            "items",
            "items",
        )


class TestDuplicateTagMatching:
    """Matching stays one-to-one when tags repeat."""

    @staticmethod
    def _assert_one_to_one(engine: PyDexpiDiffEngine) -> None:
        """No model-2 object is the match of two model-1 objects."""
        matches = list(engine._semantic_map.values()) + list(engine._second_semantic_map.values())
        assert len(matches) == len(set(matches))

    def test_duplicate_tags_in_one_container_pair_up(
        self, tag_diff_engine: PyDexpiDiffEngine
    ) -> None:
        """Two same-tag tanks on each side pair up one-to-one and report nothing.

        Without the break after a match, the first old tank was matched to both new ones, the
        last match winning, and the second old tank was left to the global pass.
        """

        def build(suffix: str) -> EngineeringModel:
            return EngineeringModel(
                conceptualModel=PlantModel(
                    taggedPlantItems=[
                        processEquipment.Tank(id=f"tank-a-{suffix}", tagName="T-1"),
                        processEquipment.Tank(id=f"tank-b-{suffix}", tagName="T-1"),
                    ],
                )
            )

        result = tag_diff_engine.diff(build("old"), build("new"))

        assert not result.has_changes
        self._assert_one_to_one(tag_diff_engine)
        assert tag_diff_engine._semantic_map["tank-a-old"] == "tank-a-new"
        assert tag_diff_engine._semantic_map["tank-b-old"] == "tank-b-new"

    def test_global_pass_does_not_claim_an_object_twice(
        self, tag_diff_engine: PyDexpiDiffEngine
    ) -> None:
        """Two old same-tag tanks and one new: one is matched, the other is removed.

        The roots differ in their data, so the in-container pass never runs and everything goes
        through the global pass -- which used to match both old tanks to the single new one and
        report no removal.
        """
        import datetime

        old = EngineeringModel(
            exportDateTime=datetime.datetime(2020, 1, 1),
            conceptualModel=PlantModel(
                taggedPlantItems=[
                    processEquipment.Tank(id="tank-a", tagName="T-1"),
                    processEquipment.Tank(id="tank-b", tagName="T-1"),
                ],
            ),
        )
        new = EngineeringModel(
            exportDateTime=datetime.datetime(2021, 1, 1),
            conceptualModel=PlantModel(
                taggedPlantItems=[processEquipment.Tank(id="tank-c", tagName="T-1")],
            ),
        )

        result = tag_diff_engine.diff(old, new)

        self._assert_one_to_one(tag_diff_engine)
        removed_tanks = [r for r in result.removed_objects if r.object_type == "Tank"]
        assert len(removed_tanks) == 1


class TestDiffEngineUtilities:
    """Test utility methods of the diff engine."""

    def test_get_tag_with_tagname(self, basic_diff_engine: PyDexpiDiffEngine) -> None:
        """Test _get_tag returns tagName when present."""
        valve = piping.BallValve(id="valve-1", pipingComponentNumber="V-001")
        tag = basic_diff_engine._get_tag(valve)
        assert tag == "V-001"

    def test_get_tag_without_tag(self, basic_diff_engine: PyDexpiDiffEngine) -> None:
        """Test _get_tag returns None when no tag attributes are present."""
        node = piping.PipingNode(id="node-1")
        tag = basic_diff_engine._get_tag(node)
        assert tag is None

    def test_get_tag_ignores_undefined(self, basic_diff_engine: PyDexpiDiffEngine) -> None:
        """An Undefined tag is no tag; it used to come back as ``str(Undefined())``, i.e. ``""``."""
        tank = processEquipment.Tank(id="tank-1", tagName=Undefined())
        assert basic_diff_engine._get_tag(tank) is None

    def test_get_tag_agrees_with_display_name(self, basic_diff_engine: PyDexpiDiffEngine) -> None:
        """The tag in a diff is the tag the caption shows: a component's name beats its number."""
        valve = piping.BallValve(pipingComponentName="Inlet", pipingComponentNumber="V-001")
        assert basic_diff_engine._get_tag(valve) == get_tag(valve) == "Inlet"

    def test_get_tag_with_segment_number(self, basic_diff_engine: PyDexpiDiffEngine) -> None:
        """Test _get_tag returns segmentNumber when present."""
        segment = piping.PipingNetworkSegment(id="seg-1", segmentNumber="42")
        tag = basic_diff_engine._get_tag(segment)
        assert tag == "42"

    def test_is_equal(self, basic_diff_engine: PyDexpiDiffEngine) -> None:
        """Test _is_equal checks type equality before semantic equality."""
        valve1 = piping.BallValve(id="valve-1")
        valve2 = piping.BallValve(id="valve-1")
        valve3 = piping.BallValve(id="valve-2")
        pump = processEquipment.Pump(id="valve-1")

        assert basic_diff_engine._is_equal(valve1, valve2)  # Same type, same ID
        assert not basic_diff_engine._is_equal(valve1, valve3)  # Same type, different ID
        assert not basic_diff_engine._is_equal(valve1, pump)  # Different type, same ID
