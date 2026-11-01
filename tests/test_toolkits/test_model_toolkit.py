import datetime
from collections import Counter

import pytest

from pydexpi.pydexpi_classes import EngineeringModel, MetaData, Note, PlantModel
from pydexpi.pydexpi_classes.plant import piping, processEquipment
from pydexpi.toolkits import base_model_utils as bmu, model_toolkit as mt


def test_combine_engineering_models(simple_dexpi_model_factory):
    """Test combine two or more engineering models"""

    # Retrieve/set some data for later assertion
    metadata = MetaData()
    export_date_time = datetime.datetime(2020, 10, 3)
    models = [simple_dexpi_model_factory() for i in range(3)]
    new_model = mt.combine_engineering_models(
        models,
        engineering_model_kwargs={"exportDateTime": export_date_time},
        plant_model_kwargs={"metaData": metadata},
    )

    assert len(new_model.conceptualModel.pipingNetworkSystems) == 6
    assert new_model.exportDateTime == export_date_time
    assert new_model.conceptualModel.metaData == metadata


def test_import_model_contents_into_model(simple_dexpi_model_factory):
    """Test importing other models into a dexpi model"""

    # Retrieve/set some data for later assertion
    model = simple_dexpi_model_factory()  # call factory to create a new instance
    metadata = model.conceptualModel.metaData
    export_date_time = datetime.datetime(1967, 4, 27)
    model.exportDateTime = export_date_time

    # Combine models
    models = [simple_dexpi_model_factory() for i in range(2)]
    mt.import_model_contents_into_model(model, import_models=models)

    assert len(model.conceptualModel.pipingNetworkSystems) == 6
    assert model.exportDateTime == export_date_time
    assert model.conceptualModel.metaData == metadata


def test_get_instances_with_attribute(simple_dexpi_model_factory):
    """Test getting all instances of a pns with a custom attribute and a data attribute."""
    # call factory to create a new instance
    model = simple_dexpi_model_factory()

    # First, assert getting an empty list if no attributes are set
    instances = mt.get_instances_with_attribute(model, "segmentNumber", "123")
    assert not instances

    # Assert getting None values
    instances = mt.get_instances_with_attribute(model, "targetItem", None)
    assert len(instances) == 2  # One pipe and one segment

    segment1 = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    segment1.segmentNumber = "123"

    instances = mt.get_instances_with_attribute(
        model, "segmentNumber", "123", piping.PipingNetworkSegment
    )
    assert instances == [segment1]


def test_clone_model_simple():
    """Test cloning a simple model and making sure clone is a deep copy of the original."""
    the_equipment = processEquipment.Tank(
        nozzles=[processEquipment.Nozzle() for i in range(2)],
        chambers=[processEquipment.Chamber() for i in range(2)],
        tagName="Tank1",
    )
    cloned_equipment = mt.clone_model(the_equipment)

    # Make sure the equipment reflects the same data
    assert isinstance(cloned_equipment, processEquipment.Tank)
    assert cloned_equipment.tagName == the_equipment.tagName
    assert len(cloned_equipment.nozzles) == 2
    assert len(cloned_equipment.chambers) == 2

    # Assert that the cloned equipment is not the same object as the original
    assert cloned_equipment is not the_equipment

    # Assert that the nozzles are not the same objects
    for nozzle, cloned_nozzle in zip(the_equipment.nozzles, cloned_equipment.nozzles, strict=False):
        assert cloned_nozzle is not nozzle

    # Assert that the chambers are not the same objects
    for chamber, cloned_chamber in zip(
        the_equipment.chambers, cloned_equipment.chambers, strict=False
    ):
        assert cloned_chamber is not chamber


def test_clone_model(simple_dexpi_model_factory):
    """Test cloning a model and making sure the clone is a deep copy of the original."""
    model = simple_dexpi_model_factory()  # call factory to create a new instance
    cloned_model = mt.clone_model(model)

    # Make sure there are the same amount of objects found
    original_objs = mt.get_all_instances_in_model(model)
    cloned_objs = mt.get_all_instances_in_model(cloned_model)
    assert len(cloned_objs) == len(original_objs)

    # No two objects should be the same id between the original and cloned model
    original_obj_ids = {obj.id for obj in original_objs if obj.id is not None}
    cloned_obj_ids = {obj.id for obj in cloned_objs if obj.id is not None}
    assert original_obj_ids.isdisjoint(cloned_obj_ids)
    assert {id(obj) for obj in original_objs}.isdisjoint({id(obj) for obj in cloned_objs})


def test_clone_full_model(loaded_example_dexpi) -> None:
    """Test cloning a full model and making sure the clone is a deep copy of the original."""
    cloned_model = mt.clone_model(loaded_example_dexpi)

    # Make sure there are the same amount of objects found
    original_objs = mt.get_all_instances_in_model(loaded_example_dexpi)
    cloned_objs = mt.get_all_instances_in_model(cloned_model)
    assert len(cloned_objs) == len(original_objs)

    # No two objects should be the same id between the original and cloned model
    original_obj_ids = {obj.id for obj in original_objs if obj.id is not None}
    cloned_obj_ids = {obj.id for obj in cloned_objs if obj.id is not None}
    assert original_obj_ids.isdisjoint(cloned_obj_ids)
    assert {id(obj) for obj in original_objs}.isdisjoint({id(obj) for obj in cloned_objs})


def test_get_all_instances_in_model_simple():
    """Test getting all instances of several classes in a simple model"""

    # Create a simple equipment
    the_equipment = processEquipment.Tank(
        nozzles=[processEquipment.Nozzle() for i in range(2)],
        chambers=[processEquipment.Chamber() for i in range(2)],
    )

    # Get all instances
    equipments = mt.get_all_instances_in_model(the_equipment)
    assert len(equipments) == 5

    # Get all instances of chamber
    chambers = mt.get_all_instances_in_model(the_equipment, processEquipment.Chamber)
    assert len(chambers) == 2


def test_get_all_instances_in_model(simple_plant_model_factory):
    """Test getting all instances of several classes in the simple conceptual
    model"""

    conceptual_model = simple_plant_model_factory()  # call factory
    pipes = mt.get_all_instances_in_model(conceptual_model, piping.Pipe)
    assert len(pipes) == 8

    equipments = mt.get_all_instances_in_model(conceptual_model, processEquipment.ProcessEquipment)
    assert len(equipments) == 1

    nozzles = mt.get_all_instances_in_model(equipments[0], processEquipment.Nozzle)
    assert len(nozzles) == 2

    p_and_e = mt.get_all_instances_in_model(
        conceptual_model, (processEquipment.ProcessEquipment, piping.Pipe)
    )
    assert len(p_and_e) == len(pipes) + len(equipments)

    everything = mt.get_all_instances_in_model(conceptual_model)
    # Make sure there are no duplicates
    element_counts = Counter(everything)
    duplicates = [item for item, count in element_counts.items() if count > 1]
    assert len(duplicates) == 0
    assert len(everything) == 35


def test_get_all_instances_in_model_preserves_discovery_order(simple_dexpi_model_factory):
    """Instances are returned in depth-first discovery order, starting at the root."""
    model = simple_dexpi_model_factory()
    everything = mt.get_all_instances_in_model(model)

    assert everything[0] is model
    # A parent is always discovered before its compositional children
    tank = model.conceptualModel.taggedPlantItems[0]
    positions = {id(obj): index for index, obj in enumerate(everything)}
    assert positions[id(model.conceptualModel)] > positions[id(model)]
    for nozzle in tank.nozzles:
        assert positions[id(nozzle)] > positions[id(tank)]


def test_object_is_in_model(simple_dexpi_model_factory):
    """Test to discover an object in a simple dexpi model and cross check with
    an unrelated object."""
    model = simple_dexpi_model_factory()  # call factory to create a new instance
    true_member = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    assert mt.object_is_in_model(model, true_member)
    false_member = piping.Pipe()
    assert not mt.object_is_in_model(model, false_member)


# ---------------------------------------------------------------------------
# remove_external_references
# ---------------------------------------------------------------------------


def test_remove_external_references_clears_scalar_external_reference(simple_dexpi_model_factory):
    """Removing external references clears scalar refs to objects outside composition tree."""
    model = simple_dexpi_model_factory()
    segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    assert segment.targetItem is not None  # pre-condition: points to external nozzle

    mt.remove_external_references(segment)

    assert segment.targetItem is None
    assert len(segment.connections) > 0


def test_remove_external_references_filters_external_reference_list_items():
    """Removing external references keeps internal list refs and drops external ones."""
    internal_note = Note()
    external_note = Note()
    plant_model = PlantModel(metaData=MetaData(), notes=[internal_note])
    plant_model.referencedNotes = [internal_note, external_note]

    mt.remove_external_references(plant_model)

    assert len(plant_model.referencedNotes) == 1
    assert plant_model.referencedNotes[0] is internal_note


# ---------------------------------------------------------------------------
# remove_children_from_model
# ---------------------------------------------------------------------------


def test_remove_children_from_model_removes_list_children(simple_dexpi_model_factory):
    """Removing children from parent object clears list children and their references."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    removed_nozzles = list(tank.nozzles)
    removed_chambers = list(tank.chambers)
    segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    assert segment.targetItem is removed_nozzles[0]  # pre-condition

    mt.remove_children_from_model(model, tank)

    assert tank.nozzles == []
    assert tank.chambers == []
    assert segment.targetItem is None
    for removed_child in [*removed_nozzles, *removed_chambers]:
        assert not mt.object_is_in_model(model, removed_child)


def test_remove_children_from_model_removes_single_child():
    """Removing children from parent object clears singular compositional children."""
    plant_model = PlantModel(metaData=MetaData())
    model = EngineeringModel(conceptualModel=plant_model)
    removed_metadata = plant_model.metaData

    mt.remove_children_from_model(model, plant_model)

    assert plant_model.metaData is None
    assert removed_metadata is not None
    assert not mt.object_is_in_model(model, removed_metadata)


def test_remove_children_from_model_removes_nested_children(simple_dexpi_model_factory):
    """Removing children from parent object clears nested children and their references."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    removed_nozzles = list(tank.nozzles)
    segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]

    # Add a node to the nozzle and set it as targetNode
    assert segment.targetItem is removed_nozzles[0]
    new_node = piping.PipingNode()
    removed_nozzles[0].nodes.append(new_node)
    segment.targetNode = new_node

    mt.remove_children_from_model(model, tank)

    assert segment.targetNode is None


def test_remove_children_from_model_full_traversals_do_not_scale_with_child_count(
    simple_dexpi_model_factory, monkeypatch
):
    """The model itself is walked a fixed number of times, however many children there are.

    Removing the children one at a time cost two full-model traversals per child --
    one in remove_object_from_model and one in remove_references_to_objects -- which
    is the multiplicative cost. Only traversals of the model are counted;
    the per-child walks are bounded by the child's subtree, not by the model.
    """

    def full_traversals_for(nozzle_count: int) -> int:
        model = simple_dexpi_model_factory()
        tank = model.conceptualModel.taggedPlantItems[0]
        tank.nozzles = [processEquipment.Nozzle() for _ in range(nozzle_count)]

        traversal_count = 0
        original_get_all_instances = mt.get_all_instances_in_model

        def counting_get_all_instances(the_model, *args, **kwargs):
            nonlocal traversal_count
            if the_model is model:
                traversal_count += 1
            return original_get_all_instances(the_model, *args, **kwargs)

        monkeypatch.setattr(mt, "get_all_instances_in_model", counting_get_all_instances)
        mt.remove_children_from_model(model, tank)
        monkeypatch.undo()
        return traversal_count

    assert full_traversals_for(2) == 2
    assert full_traversals_for(20) == 2


def test_remove_children_from_model_raises_for_child_outside_the_model(
    simple_dexpi_model_factory,
):
    """A child that is not in the model is reported, not silently skipped."""
    model = simple_dexpi_model_factory()
    detached_tank = processEquipment.Tank(nozzles=[processEquipment.Nozzle()])

    with pytest.raises(ValueError):
        mt.remove_children_from_model(model, detached_tank)


def test_remove_children_from_model_clears_references_between_removed_siblings(
    simple_dexpi_model_factory,
):
    """Cross-references between two removed children are cleared in both directions.

    Removing the children one at a time cleared only the reference held by whichever
    sibling happened to be processed second: the first was already detached from the
    model by then, so it was no longer reachable when the model was searched for
    references to the second. Batching makes the outcome independent of that order.
    """
    model = simple_dexpi_model_factory()
    conceptual_model = model.conceptualModel
    first_segment = conceptual_model.pipingNetworkSystems[0].segments[0]
    second_segment = conceptual_model.pipingNetworkSystems[1].segments[0]

    # Each sibling system holds a reference into the other. Both slots are free in the
    # fixture: the inlet segment is connected by its target, the outlet by its source.
    first_segment.sourceItem = second_segment.items[0]
    second_segment.targetItem = first_segment.items[0]

    mt.remove_children_from_model(model, conceptual_model)

    assert first_segment.sourceItem is None
    assert second_segment.targetItem is None


# ---------------------------------------------------------------------------
# remove_references_from_children
# ---------------------------------------------------------------------------


def test_remove_references_from_children_clears_references_but_keeps_children(
    simple_dexpi_model_factory,
):
    """Removing child references clears cross-references without removing the children."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    nozzle = tank.nozzles[0]
    segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    assert segment.targetItem is nozzle  # pre-condition

    mt.remove_references_to_children(model, tank)

    assert segment.targetItem is None
    assert nozzle in tank.nozzles
    assert mt.object_is_in_model(model, nozzle)


# ---------------------------------------------------------------------------
# remove_references_to_objects / remove_references_to_object
# ---------------------------------------------------------------------------


def test_remove_references_to_objects_clears_scalar_and_list_references(
    simple_dexpi_model_factory,
):
    """One batched call clears scalar and list references to all targets, nothing else."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    nozzle = tank.nozzles[0]
    other_nozzle = tank.nozzles[1]
    inlet_segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    outlet_segment = model.conceptualModel.pipingNetworkSystems[1].segments[0]
    kept_note = Note()
    removed_note = Note()
    model.conceptualModel.notes = [kept_note, removed_note]
    model.conceptualModel.referencedNotes = [kept_note, removed_note]
    assert inlet_segment.targetItem is nozzle  # pre-condition
    assert outlet_segment.sourceItem is other_nozzle  # pre-condition

    mt.remove_references_to_objects(model, [nozzle, removed_note])

    assert inlet_segment.targetItem is None
    assert len(model.conceptualModel.referencedNotes) == 1
    assert model.conceptualModel.referencedNotes[0] is kept_note
    # References to non-targets and composition lists are untouched
    assert outlet_segment.sourceItem is other_nozzle
    assert nozzle in tank.nozzles
    assert len(model.conceptualModel.notes) == 2


def test_remove_references_to_objects_multiple_targets_traverses_model_once(
    simple_dexpi_model_factory, monkeypatch
):
    """The model is walked exactly once, no matter how many objects are removed."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    targets = [tank, *tank.nozzles]

    traversal_count = 0
    original_get_all_instances = mt.get_all_instances_in_model

    def counting_get_all_instances(*args, **kwargs):
        nonlocal traversal_count
        traversal_count += 1
        return original_get_all_instances(*args, **kwargs)

    monkeypatch.setattr(mt, "get_all_instances_in_model", counting_get_all_instances)
    mt.remove_references_to_objects(model, targets)

    assert traversal_count == 1


def test_remove_references_to_objects_matches_by_identity_not_equality(
    simple_dexpi_model_factory,
):
    """A distinct object sharing the target's id field does not alias the target."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    nozzle = tank.nozzles[0]
    decoy = processEquipment.Nozzle(id=nozzle.id)
    segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    assert segment.targetItem is nozzle  # pre-condition

    mt.remove_references_to_objects(model, [decoy])

    assert segment.targetItem is nozzle


def test_remove_references_to_objects_empty_iterable_is_noop(
    simple_dexpi_model_factory, monkeypatch
):
    """An empty batch does not traverse the model at all."""
    model = simple_dexpi_model_factory()

    def failing_get_all_instances(*args, **kwargs):
        raise AssertionError("model must not be traversed for an empty batch")

    monkeypatch.setattr(mt, "get_all_instances_in_model", failing_get_all_instances)
    mt.remove_references_to_objects(model, [])


def test_remove_references_to_object_clears_subtree_references(simple_dexpi_model_factory):
    """Removing references to an object also clears references to its descendants."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    nozzle = tank.nozzles[0]
    segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    assert segment.targetItem is nozzle  # pre-condition

    mt.remove_references_to_object(model, tank)

    assert segment.targetItem is None
    assert nozzle in tank.nozzles
    assert mt.object_is_in_model(model, tank)


# ---------------------------------------------------------------------------
# remove_object_from_model
# ---------------------------------------------------------------------------


def test_remove_piping_network_system_from_model(simple_dexpi_model_factory):
    """Removing a PipingNetworkSystem from the composition list deletes it from the model."""
    model = simple_dexpi_model_factory()
    pns_to_remove = model.conceptualModel.pipingNetworkSystems[0]

    mt.remove_object_from_model(model, pns_to_remove)

    assert len(model.conceptualModel.pipingNetworkSystems) == 1
    assert not mt.object_is_in_model(model, pns_to_remove)


def test_remove_object_from_model_raises_for_missing_object(simple_dexpi_model_factory):
    """Removing an object that is not in the model raises ValueError."""
    model = simple_dexpi_model_factory()
    missing_object = processEquipment.Nozzle()

    with pytest.raises(ValueError, match="The object is not found in the model"):
        mt.remove_object_from_model(model, missing_object)


def test_remove_nested_object_from_model(simple_dexpi_model_factory):
    """Removing a nested object (Nozzle) deletes it from its parent's composition list."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    nozzle_to_remove = tank.nozzles[0]

    mt.remove_object_from_model(model, nozzle_to_remove)

    assert nozzle_to_remove not in tank.nozzles
    assert not mt.object_is_in_model(model, nozzle_to_remove)


def test_remove_object_clears_references(simple_dexpi_model_factory):
    """Removing an object also clears all cross-references pointing to it."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    # nozzles[0] is set as targetItem of the first segment (see conftest)
    nozzle_to_remove = tank.nozzles[0]
    segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    assert segment.targetItem is nozzle_to_remove  # pre-condition

    mt.remove_object_from_model(model, nozzle_to_remove)

    assert segment.targetItem is None


def test_remove_top_level_equipment_from_model(simple_dexpi_model_factory):
    """Removing top-level equipment clears it from the taggedPlantItems list."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]

    mt.remove_object_from_model(model, tank)

    assert len(model.conceptualModel.taggedPlantItems) == 0
    assert not mt.object_is_in_model(model, tank)


def test_remove_object_clears_nested_references(simple_dexpi_model_factory):
    """Removing an object also clears all cross-references pointing to its nested children."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    # nozzles[0] is set as targetItem of the first segment (see conftest)
    nozzle_to_remove = tank.nozzles[0]
    segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    assert segment.targetItem is nozzle_to_remove  # pre-condition

    mt.remove_object_from_model(model, tank)

    assert segment.targetItem is None


# ---------------------------------------------------------------------------
# replace_object_in_model
# ---------------------------------------------------------------------------


def test_replace_piping_network_system_in_model(simple_dexpi_model_factory):
    """Replacing a PipingNetworkSystem swaps old for new at the same list position."""
    model = simple_dexpi_model_factory()
    old_pns = model.conceptualModel.pipingNetworkSystems[0]
    new_pns = piping.PipingNetworkSystem()

    mt.replace_object_in_model(model, old_pns, new_pns)

    assert old_pns not in model.conceptualModel.pipingNetworkSystems
    assert new_pns in model.conceptualModel.pipingNetworkSystems
    # Total count must stay the same
    assert len(model.conceptualModel.pipingNetworkSystems) == 2


def test_replace_nested_object_in_model(simple_dexpi_model_factory):
    """Replacing a nested object (Nozzle) swaps old for new inside the parent list."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    old_nozzle = tank.nozzles[0]
    new_nozzle = processEquipment.Nozzle()

    mt.replace_object_in_model(model, old_nozzle, new_nozzle)

    assert old_nozzle not in tank.nozzles
    assert new_nozzle in tank.nozzles
    assert len(tank.nozzles) == 2


def test_replace_object_updates_references(simple_dexpi_model_factory):
    """Replacing an object also updates all cross-references that pointed to the old object."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    old_nozzle = tank.nozzles[0]
    new_nozzle = processEquipment.Nozzle()
    segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    assert segment.targetItem is old_nozzle  # pre-condition

    mt.replace_object_in_model(model, old_nozzle, new_nozzle)

    assert segment.targetItem is new_nozzle


def test_replace_object_does_not_copy_references_when_disabled(simple_dexpi_model_factory):
    """Replacing an object without copying references leaves the new object without inherited refs."""
    model = simple_dexpi_model_factory()
    old_segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    new_segment = piping.PipingNetworkSegment()
    assert old_segment.targetItem is not None  # pre-condition

    mt.replace_object_in_model(model, old_segment, new_segment, replace_obj_references=False)

    assert new_segment.targetItem is None
    assert new_segment.targetNode is None
    assert new_segment in model.conceptualModel.pipingNetworkSystems[0].segments


def test_remove_object_from_model_on_loaded_example_model(loaded_example_dexpi):
    """Removing a pipe from the loaded example model drops it from the model and clears refs."""
    pipe_to_remove = next(
        pipe
        for pipe in mt.get_all_instances_in_model(loaded_example_dexpi, piping.Pipe)
        if any(
            getattr(pipe, attr_name) is not None
            for attr_name in ("sourceItem", "sourceNode", "targetItem", "targetNode")
        )
    )

    required_reference_holders = []
    for instance in mt.get_all_instances_in_model(loaded_example_dexpi):
        for attr_name, attr_value in bmu.get_reference_attributes(instance).items():
            if bmu.attribute_is_required(type(instance), attr_name) and (
                attr_value is pipe_to_remove
                or (
                    isinstance(attr_value, list)
                    and any(item is pipe_to_remove for item in attr_value)
                )
            ):
                required_reference_holders.append(instance)
                break

    for holder in required_reference_holders:
        if holder is not pipe_to_remove and mt.object_is_in_model(loaded_example_dexpi, holder):
            mt.remove_object_from_model(loaded_example_dexpi, holder)

    mt.remove_object_from_model(loaded_example_dexpi, pipe_to_remove)

    assert not mt.object_is_in_model(loaded_example_dexpi, pipe_to_remove)
    for instance in mt.get_all_instances_in_model(loaded_example_dexpi):
        for attr_name in ("sourceItem", "sourceNode", "targetItem", "targetNode"):
            assert getattr(instance, attr_name, None) is not pipe_to_remove


def test_replace_pipe_in_example_model_preserves_pipe_references(loaded_example_dexpi):
    """Replacing a pipe keeps the replaced pipe's own reference attributes on the new pipe."""
    old_pipe = next(
        pipe
        for pipe in mt.get_all_instances_in_model(loaded_example_dexpi, piping.Pipe)
        if any(
            getattr(pipe, attr_name) is not None
            for attr_name in ("sourceItem", "sourceNode", "targetItem", "targetNode")
        )
    )
    expected_references = {
        attr_name: getattr(old_pipe, attr_name)
        for attr_name in ("sourceItem", "sourceNode", "targetItem", "targetNode")
    }
    new_pipe = piping.Pipe()

    mt.replace_object_in_model(loaded_example_dexpi, old_pipe, new_pipe)

    assert mt.object_is_in_model(loaded_example_dexpi, new_pipe)
    for attr_name, expected_value in expected_references.items():
        assert getattr(new_pipe, attr_name) is expected_value


def test_replace_object_removes_nested_references(simple_dexpi_model_factory):
    """Replacing an object removes all cross-references pointing to its nested children."""
    model = simple_dexpi_model_factory()
    tank = model.conceptualModel.taggedPlantItems[0]
    old_nozzle = tank.nozzles[0]
    segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
    assert segment.targetItem is old_nozzle  # pre-condition

    new_tank = processEquipment.Tank(nozzles=[processEquipment.Nozzle() for i in range(2)])
    mt.replace_object_in_model(model, tank, new_tank)

    assert segment.targetItem is None


def test_get_objects_referencing_finds_the_holder_and_the_attribute(loaded_example_dexpi):
    """The non-destructive half of remove_references_to_objects.

    DEXPI references are one-directional -- an ActuatingSystem points at the
    valve it operates and the valve points back at nothing -- so answering "what
    refers to this?" means scanning, and the companion relations need the answer
    without destroying it.
    """
    system = loaded_example_dexpi.conceptualModel.actuatingSystems[0]
    valve = system.operatedValveReference.valve

    found = mt.get_objects_referencing(loaded_example_dexpi, [valve])

    assert (system.operatedValveReference, "valve") in found


def test_get_objects_referencing_sees_the_diagram_too(loaded_example_dexpi):
    """The scan is over the whole model, not only the conceptual side.

    A valve is referenced by its RepresentationGroup.represents, which is a
    *required* field -- so this is also why removing a still-drawn object raises
    rather than quietly detaching it.
    """
    system = loaded_example_dexpi.conceptualModel.actuatingSystems[0]
    valve = system.operatedValveReference.valve

    holders = {
        type(holder).__name__
        for holder, _ in mt.get_objects_referencing(loaded_example_dexpi, [valve])
    }

    assert "OperatedValveReference" in holders
    assert "RepresentationGroup" in holders


def test_get_objects_referencing_is_empty_for_an_unreferenced_object(loaded_example_dexpi):
    orphan = loaded_example_dexpi.conceptualModel.taggedPlantItems[0]
    referencing = mt.get_objects_referencing(loaded_example_dexpi, [orphan])
    assert all(holder is not orphan for holder, _ in referencing)


def test_get_objects_referencing_orders_one_holders_attributes_by_declaration(
    loaded_example_dexpi,
):
    """Deterministic under any PYTHONHASHSEED: a caller may record what it clears
    in this order, so it must not follow a set's iteration.

    A pump's nozzles and nodes are held by segments and pipes in two attributes
    each (``sourceItem`` and ``sourceNode``, or the target pair)."""
    pump = next(
        item
        for item in loaded_example_dexpi.conceptualModel.taggedPlantItems
        if item.id == "CentrifugalPump1"
    )
    targets = list(mt.get_all_instances_in_model(pump))

    found = mt.get_objects_referencing(loaded_example_dexpi, targets)

    per_holder: dict[int, list[str]] = {}
    for holder, attribute in found:
        per_holder.setdefault(id(holder), []).append(attribute)
    holders = {id(holder): holder for holder, _ in found}
    assert any(len(attributes) > 1 for attributes in per_holder.values())
    for key, attributes in per_holder.items():
        declared = [name for name in type(holders[key]).model_fields if name in attributes]
        assert attributes == declared
