"""Parsing ``<PlantStructureItem>`` from Proteus.

The corpus table in ``tests/test_loaders/test_training_test_cases.py`` pins how many
objects and graph nodes each file yields. These cover what those integers cannot:
*which* object is linked to *which*, along which axis, and what happens when the
document says something the data model cannot hold.
"""

import warnings
from pathlib import Path

import pytest
from pydantic import ValidationError

from pydexpi.loaders.error_registry import ErrorLevels
from pydexpi.loaders.proteus_serializer.proteus_parser.parser_modules import (
    PLANT_STRUCTURE_ITEM_CLASSES,
    set_parent_structure,
    set_plant_structure_location,
)
from pydexpi.loaders.proteus_serializer.proteus_serializer import ProteusSerializer
from pydexpi.pydexpi_classes.plant import plantStructure as ps, processEquipment as pe

# Anchored on this file, not the working directory: the suite is run both as
# ``./scripts/test`` from the root and as ``pytest .`` from inside ``tests``.
CORPUS = str(Path(__file__).resolve().parents[4] / "data" / "dexpi_training_test_cases")


def _load(case: str):
    """Load one vendored case, with Python warnings silenced.

    The parser wraps attribute parsing in a broad ``except`` that records the
    exception, so under the suite-wide ``filterwarnings = ["error"]`` a Python
    warning is promoted into an extra registry entry. Silencing them keeps these
    assertions about the document.
    """
    serializer = ProteusSerializer()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = serializer.load(CORPUS, case)
    return model, serializer.get_loading_errors()


def _by_id(items, object_id):
    return next(item for item in items if item.id == object_id)


class TestClassMapping:
    """``ComponentClass`` is not the DEXPI class name, so the table is load-bearing."""

    @pytest.mark.parametrize(
        ("component_class", "expected"),
        [
            ("Isa95Enterprise", ps.Enterprise),
            ("SiteIsa95", ps.Site),
            ("IndustrialComplexIso10209-2012", ps.IndustrialComplex),
            ("PlantSectionIso10209-2012", ps.PlantSection),
            ("ProcessPlant", ps.ProcessPlant),
            ("PlantTrain", ps.PlantTrain),
            ("AreaIsa95", ps.PlantArea),
            ("PlantSystem", ps.PlantSystem),
        ],
    )
    def test_every_component_class_maps_to_its_dexpi_class(self, component_class, expected):
        assert PLANT_STRUCTURE_ITEM_CLASSES[component_class] is expected

    def test_two_names_are_not_python_identifiers(self):
        """Which is why a bare ``getattr`` on the module cannot replace the table."""
        assert not "IndustrialComplexIso10209-2012".isidentifier()
        assert not "PlantSectionIso10209-2012".isidentifier()

    def test_the_table_covers_every_plant_structure_class(self):
        concrete = {
            name
            for name in dir(ps)
            if isinstance(getattr(ps, name), type)
            and issubclass(getattr(ps, name), ps.PlantStructureItem)
            and getattr(ps, name) is not ps.PlantStructureItem
        }
        assert {cls.__name__ for cls in PLANT_STRUCTURE_ITEM_CLASSES.values()} == concrete


class TestSetParentStructure:
    """The composition axis, exercised without XML."""

    @pytest.mark.parametrize(
        ("child", "parent"),
        [
            (ps.Site, ps.Enterprise),
            (ps.IndustrialComplex, ps.Site),
            (ps.PlantSection, ps.ProcessPlant),
            (ps.PlantSection, ps.IndustrialComplex),
            (pe.Tank, ps.PlantSection),
            (pe.Tank, ps.ProcessPlant),
        ],
    )
    def test_a_permitted_parent_is_set(self, child, parent):
        instance, owner = child(), parent()
        assert set_parent_structure(instance, owner) is None
        assert instance.parentStructure is owner

    def test_the_model_rejects_industrial_complex_over_process_plant(self):
        """The one link DEXPI's own reference files assert and the generated
        classes will not hold: only Enterprise and Site may parent a ProcessPlant.

        This row turns red the day the generated classes change, which is the
        signal wanted -- it is the whole reason E14 keeps one error.
        """
        plant, complex_ = ps.ProcessPlant(), ps.IndustrialComplex()

        reason = set_parent_structure(plant, complex_)

        assert reason is not None
        assert "does not permit" in reason
        assert "IndustrialComplex" in reason and "ProcessPlant" in reason
        assert plant.parentStructure is None
        with pytest.raises(ValidationError):
            plant.parentStructure = complex_

    @pytest.mark.parametrize("cls", [ps.PlantArea, ps.PlantSystem, ps.PlantTrain])
    def test_the_location_axis_has_no_parent_structure(self, cls):
        """PlantArea/System/Train are locators, not nodes of the part-of chain."""
        reason = set_parent_structure(cls(), ps.Site())

        assert reason is not None
        assert "location axis" in reason

    def test_setting_the_same_parent_twice_is_a_no_op(self):
        site, enterprise = ps.Site(), ps.Enterprise()
        assert set_parent_structure(site, enterprise) is None

        assert set_parent_structure(site, enterprise) is None
        assert site.parentStructure is enterprise


class TestSetPlantStructureLocation:
    """The location axis. The field is chosen from the *locator*."""

    @pytest.mark.parametrize(
        ("locator", "field"),
        [
            (ps.PlantArea, "plantArea"),
            (ps.PlantSystem, "plantSystem"),
            (ps.PlantTrain, "plantTrain"),
        ],
    )
    def test_the_locator_class_picks_the_field(self, locator, field):
        tank, place = pe.Tank(), locator()

        assert set_plant_structure_location(tank, place) is None
        assert getattr(tank, field) is place

    def test_a_target_without_the_field_is_refused(self):
        """A PlantSection carries plantArea but not plantTrain."""
        reason = set_plant_structure_location(ps.PlantSection(), ps.PlantTrain())

        assert reason is not None
        assert "cannot be located in" in reason

    def test_a_non_locator_is_refused(self):
        reason = set_plant_structure_location(pe.Tank(), ps.Site())

        assert reason is not None
        assert "not a plant-structure location" in reason


class TestCorpus:
    """The two axes, asserted against DEXPI's own verified reference files."""

    def test_e13_recovers_the_whole_part_of_chain(self):
        model, _ = _load("E13V01-VER.EX01")
        tank = model.conceptualModel.taggedPlantItems[0]

        plant = tank.parentStructure
        site = plant.parentStructure
        enterprise = site.parentStructure

        assert [type(o).__name__ for o in (plant, site, enterprise)] == [
            "ProcessPlant",
            "Site",
            "Enterprise",
        ]
        assert enterprise.enterpriseName == "DEXPI Beer Inc."
        assert site.siteName == "Cologne"
        # Enterprise is the root: it has no parentStructure field at all.
        assert not hasattr(enterprise, "parentStructure")

    def test_e13_wires_the_location_axis_independently(self):
        """The tank is *part of* a ProcessPlant and *located in* a PlantTrain --
        two axes on one object, and the train is an unparented root."""
        model, _ = _load("E13V01-VER.EX01")
        tank = model.conceptualModel.taggedPlantItems[0]

        assert tank.plantTrain.id == "PlantTrain-1"
        assert tank.plantTrain.plantTrainName == "Train 2"
        assert not hasattr(tank.plantTrain, "parentStructure")

    def test_e13_now_loads_without_an_error(self):
        """It used to report four 'associated object not found' errors, all of
        them secondary symptoms of the missing parser. The Proteus deprecation
        warning every load records is still there, and is not scoped out here --
        the claim is about errors."""
        _, registry = _load("E13V01-VER.EX01")

        assert registry.get_errors(levels=[ErrorLevels.ERROR]) == []
        assert registry.get_errors(levels=[ErrorLevels.CRITICAL]) == []

    def test_c03_wires_both_axes_onto_a_piping_network_system(self):
        """The link no other parser could supply: PipingNetworkSystem elements are
        built with ``parse_associations=False``, so their structural associations
        are visible only from the PlantStructureItem side.
        """
        model, _ = _load("C03V04-VER.EX02")
        system = model.conceptualModel.pipingNetworkSystems[0]

        assert system.plantArea.id == "AreaIsa95-1"
        assert system.parentStructure.id == "PlantSectionIso10209-2012-1"

    def test_the_unrepresentable_link_is_reported_exactly_once(self):
        """E14 states ProcessPlant/IndustrialComplex from both ends, as Proteus
        always does. One lost link, one ERROR -- reporting each direction would
        say twice as much of the document failed to load as actually did."""
        _, registry = _load("E14V01-VER.EX01")

        rejections = [e for e in registry.get_errors() if "does not permit" in e.message]
        assert len(rejections) == 1
        assert rejections[0].level is ErrorLevels.ERROR
        assert "'ProcessPlant-1'" in rejections[0].message
        assert "'IndustrialComplex-1'" in rejections[0].message

    def test_the_unrepresentable_link_is_reported_and_loading_continues(self):
        """E14 asserts ProcessPlant is a part of IndustrialComplex, which the
        generated classes will not hold. It is reported, not dropped in silence."""
        model, registry = _load("E14V01-VER.EX01")

        messages = [e.message for e in registry.get_errors(levels=[ErrorLevels.ERROR])]
        assert any("does not permit" in m and "ProcessPlant" in m for m in messages)
        # Everything else still loaded.
        assert len(model.conceptualModel.plantStructureItems) == 5
        assert model.conceptualModel.taggedPlantItems[0].parentStructure.id == "PlantSection-1"

    def test_the_redundant_reciprocal_association_is_not_applied_twice(self):
        """Proteus states every structural link from both ends. Applying both
        would double-write; only the PlantStructureItem side is authoritative."""
        model, registry = _load("E13V01-VER.EX01")
        tank = model.conceptualModel.taggedPlantItems[0]
        plants = [
            item
            for item in model.conceptualModel.plantStructureItems
            if isinstance(item, ps.ProcessPlant)
        ]

        assert len(plants) == 1
        assert tank.parentStructure is plants[0]
        assert registry.get_errors(levels=[ErrorLevels.ERROR]) == []

    def test_a_file_without_plant_structure_is_untouched(self):
        """C01 is the largest case in the corpus and has no PlantStructureItem."""
        model, _ = _load("C01V04-VER.EX01")

        assert model.conceptualModel.plantStructureItems == []


class TestOneSidedDocument:
    """Proteus states every structural link twice. Neither copy is guaranteed."""

    @staticmethod
    def _without(tmp_path, *associations: str):
        """Write an E13 with the named associations struck out."""
        source = Path(CORPUS) / "E13V01-VER.EX01.xml"
        lines = [
            line
            for line in source.read_text(encoding="utf-8").splitlines(keepends=True)
            if not any(assoc in line for assoc in associations)
        ]
        target = tmp_path / "E13ONESIDED.xml"
        target.write_text("".join(lines), encoding="utf-8")
        return str(tmp_path), "E13ONESIDED"

    def test_a_part_of_stated_only_on_the_equipment_is_still_wired(self, tmp_path):
        """Without this the link is lost without a word: PlantStructureItemParser
        only ever sees the associations written on PlantStructureItem elements."""
        directory, case = self._without(
            tmp_path, 'Type="is a collection including" ItemID="Tank-1"'
        )
        serializer = ProteusSerializer()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = serializer.load(directory, case)

        tank = model.conceptualModel.taggedPlantItems[0]
        assert tank.parentStructure is not None
        assert tank.parentStructure.id == "ProcessPlant-1"

        messages = [e.message for e in serializer.get_loading_errors().get_errors()]
        assert any("added in control pass to field parentStructure" in m for m in messages)

    def test_located_in_stated_only_on_the_equipment_is_still_wired(self, tmp_path):
        """The neighbouring branch, which already worked -- pinned so the two
        axes cannot drift apart again."""
        directory, case = self._without(tmp_path, 'Type="is the location of" ItemID="Tank-1"')
        serializer = ProteusSerializer()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = serializer.load(directory, case)

        assert model.conceptualModel.taggedPlantItems[0].plantTrain.id == "PlantTrain-1"

    def test_the_two_sided_original_needs_no_recovery(self, tmp_path):
        """The guard, not the recovery, is what runs on a well-formed document."""
        _, registry = _load("E13V01-VER.EX01")

        assert not [e for e in registry.get_errors() if "control pass" in e.message]
