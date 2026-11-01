"""The single conceptual / graphics / metadata classification of changes."""

from __future__ import annotations

import datetime

from pydexpi.diff import id_diff
from pydexpi.diff.domains import CHANGE_DOMAINS, domain_of_class, domain_of_location
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Diagram,
    EngineeringModel,
    MetaData,
    PipingNodePosition,
    PlantMetaData,
    PlantModel,
    Tank,
)


def test_domains_are_the_three_documented_ones():
    assert CHANGE_DOMAINS == ("conceptual", "graphics", "metadata")


class TestDomainOfLocation:
    """Location decides, not class."""

    root = EngineeringModel()

    def test_root_itself_is_metadata(self):
        assert domain_of_location(self.root, (), self.root) == "metadata"

    def test_diagram_subtree_is_graphics(self):
        assert domain_of_location(self.root, ("diagram",), Diagram.model_construct()) == "graphics"
        position = PipingNodePosition.model_construct()
        assert domain_of_location(self.root, ("diagram", "groups", "groups"), position) == (
            "graphics"
        )

    def test_shape_catalogues_are_graphics(self):
        assert domain_of_location(self.root, ("shapeCatalogues",), Tank()) == "graphics"

    def test_meta_data_is_metadata_though_its_class_is_a_diagram_class(self):
        assert domain_of_location(self.root, ("conceptualModel", "metaData"), MetaData()) == (
            "metadata"
        )

    def test_conceptual_content(self):
        assert domain_of_location(self.root, ("conceptualModel",), PlantModel()) == "conceptual"
        assert (
            domain_of_location(self.root, ("conceptualModel", "taggedPlantItems"), Tank())
            == "conceptual"
        )

    def test_non_model_root_falls_back_to_class(self):
        tank = Tank()
        position = PipingNodePosition.model_construct()
        assert domain_of_location(tank, ("nozzles",), position) == "graphics"


def test_domain_of_class():
    assert domain_of_class(Tank) == "conceptual"
    assert domain_of_class("Tank") == "conceptual"
    assert domain_of_class(Tank()) == "conceptual"
    assert domain_of_class(PipingNodePosition) == "graphics"
    assert domain_of_class(MetaData) == "metadata"
    assert domain_of_class(PlantMetaData) == "metadata"
    assert domain_of_class("PlantMetaData") == "metadata"
    assert domain_of_class(EngineeringModel) == "metadata"


class TestDiffEntriesCarryTheirDomain:
    """The engine classifies every entry, and the has_* helpers read that."""

    def test_graphics_only_edit(self, loaded_example_dexpi):
        old = loaded_example_dexpi
        new = old.model_copy(deep=True)
        del new.diagram.groups[0]
        diff = id_diff(old, new)

        assert diff.has_graphic_changes
        assert not diff.has_semantic_changes
        assert {entry.domain for entry in diff.removed_objects} == {"graphics"}

    def test_metadata_edit_is_neither_semantic_nor_graphics(self, loaded_example_dexpi):
        """Stamping the modification date -- what a save may do -- is metadata only.

        MetaData lives in a diagram module, so the old class-based helper reported this as a
        graphics change.
        """
        old = loaded_example_dexpi
        new = old.model_copy(deep=True)
        new.conceptualModel.metaData.lastModificationDateRepresentation = "2030-01-01"
        new.exportDateTime = datetime.datetime(2030, 1, 1)
        diff = id_diff(old, new)

        assert diff.has_metadata_changes
        assert not diff.has_semantic_changes
        assert not diff.has_graphic_changes
        assert {entry.object_type for entry in diff.modified_objects} == {
            "PlantMetaData",
            "EngineeringModel",
        }

    def test_conceptual_edit(self, loaded_example_dexpi):
        old = loaded_example_dexpi
        new = old.model_copy(deep=True)
        new.conceptualModel.taggedPlantItems[0].tagName = "RENAMED"
        diff = id_diff(old, new)

        assert diff.has_semantic_changes
        assert not diff.has_graphic_changes
        assert diff.modified_objects[0].domain == "conceptual"
