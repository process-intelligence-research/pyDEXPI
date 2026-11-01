"""Tests for ModelIndex."""

from pydexpi.pydexpi_classes.plant.piping import BallValve, PipingNetworkSystem
from pydexpi.pydexpi_classes.plant.processEquipment import CentrifugalPump, Tank
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, MetaData, PlantModel
from pydexpi.query.index import ModelIndex
from pydexpi.toolkits.display_name import get_tag


class TestModelIndex:
    def test_by_id_returns_all_instances(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        # All instances should be in by_id
        for inst in idx.all_instances:
            assert inst.id in idx.by_id
            assert idx.by_id[inst.id] is inst

    def test_by_tag_finds_tagged_items(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        assert "TK-101" in idx.by_tag
        assert len(idx.by_tag["TK-101"]) == 1
        assert isinstance(idx.by_tag["TK-101"][0], Tank)

        assert "P-201" in idx.by_tag
        assert len(idx.by_tag["P-201"]) == 1
        assert isinstance(idx.by_tag["P-201"][0], CentrifugalPump)

    def test_by_tag_with_duplicates(self, duplicate_tag_model):
        idx = ModelIndex(duplicate_tag_model)
        assert "P-101" in idx.by_tag
        assert len(idx.by_tag["P-101"]) == 2

    def test_by_type_concrete(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        assert "Tank" in idx.by_type
        assert len(idx.by_type["Tank"]) == 1
        assert "CentrifugalPump" in idx.by_type
        assert len(idx.by_type["CentrifugalPump"]) == 1

    def test_by_type_parent_classes(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        # Pump is a parent of CentrifugalPump
        if "Pump" in idx.by_type:
            pump_objs = idx.by_type["Pump"]
            assert any(isinstance(o, CentrifugalPump) for o in pump_objs)

    def test_invalidate_clears_caches(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        # Force building caches
        _ = idx.by_id
        _ = idx.by_tag
        _ = idx.by_type
        _ = idx.all_instances

        idx.invalidate()

        # After invalidation, internal caches should be None
        assert idx._by_id is None
        assert idx._by_tag is None
        assert idx._by_type is None
        assert idx._all_instances is None

    def test_graphics_index_with_diagram(self, model_with_diagram):
        idx = ModelIndex(model_with_diagram)
        # Should have graphics mappings for the pump and tank
        pump = next(
            obj
            for obj in idx.all_instances
            if isinstance(obj, CentrifugalPump)
            and hasattr(obj, "tagName")
            and obj.tagName == "P-301"
        )
        assert pump.id in idx.graphics_by_semantic_id
        assert len(idx.graphics_by_semantic_id[pump.id]) == 1

    def test_semantic_by_graphic_id(self, model_with_diagram):
        idx = ModelIndex(model_with_diagram)
        # Each RepresentationGroup should map back to its conceptual object
        for sem_obj in idx.semantic_by_graphic_id.values():
            assert sem_obj.id in idx.graphics_by_semantic_id

    def test_no_conceptual_model(self):
        from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel

        model = EngineeringModel()
        idx = ModelIndex(model)
        assert idx.all_instances == []
        assert idx.by_id == {}
        assert idx.by_tag == {}
        assert idx.by_type == {}


class TestTagIndexUsesGetTag:
    """The tag index is keyed by ``display_name.get_tag``, not a narrower extractor."""

    @staticmethod
    def _model(*, items=(), systems=()):
        plant = PlantModel(
            taggedPlantItems=list(items), pipingNetworkSystems=list(systems), metaData=MetaData()
        )
        return EngineeringModel(conceptualModel=plant)

    def test_every_key_is_the_objects_get_tag(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        for tag, objects in idx.by_tag.items():
            assert all(get_tag(obj) == tag for obj in objects)

    def test_piping_network_system_by_line_number(self):
        system = PipingNetworkSystem(lineNumber="47121")
        idx = ModelIndex(self._model(systems=[system]))
        assert idx.by_tag["47121"] == [system]

    def test_valve_by_piping_component_name(self, simple_tagged_model):
        instances = ModelIndex(simple_tagged_model).all_instances
        valve = next(o for o in instances if isinstance(o, BallValve))
        valve.pipingComponentName = "73KH12"
        assert ModelIndex(simple_tagged_model).by_tag["73KH12"] == [valve]

    def test_padded_tag_is_stripped_and_blank_tag_is_not_indexed(self):
        padded = Tank(tagName=" TK-9 ")
        blank = Tank(tagName="   ")
        idx = ModelIndex(self._model(items=[padded, blank]))
        assert idx.by_tag == {"TK-9": [padded]}

    def test_reference_model_keeps_every_tag_the_old_extractor_indexed(self, reference_model):
        """The former ``_tag_of`` read tagName, subTagName and segmentNumber, in that order. No
        generated class carries more than one of them, and for each class that carries one,
        get_tag resolves that same attribute first; so consolidating only adds keys."""
        idx = ModelIndex(reference_model)
        for obj in idx.all_instances:
            for attribute in ("tagName", "subTagName", "segmentNumber"):
                value = getattr(obj, attribute, None)
                if isinstance(value, str) and value.strip():
                    assert any(o is obj for o in idx.by_tag[value.strip()])


def test_device_type_is_not_indexed_as_a_tag():
    """Actuators sharing a device type must not collide under one "tag"."""
    from pydexpi.pydexpi_classes.pydexpi_classes import ControlledActuator

    actuators = [ControlledActuator(deviceTypeName="Spring-diaphragm") for _ in range(2)]
    idx = ModelIndex(EngineeringModel(conceptualModel=PlantModel(metaData=MetaData())))
    idx._all_instances = list(actuators)
    assert "Spring-diaphragm" not in idx.by_tag
