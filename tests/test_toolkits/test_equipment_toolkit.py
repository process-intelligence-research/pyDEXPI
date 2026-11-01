"""Tests for the equipment_toolkit module."""

import inspect
import warnings

import pytest

from pydexpi.loaders.public import load_xml_file
from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes.pydexpi_classes import (
    AlternatingCurrentMotorAsComponent,
    Chamber,
    ColumnSection,
    ColumnTraysArrangement,
    Impeller,
    MotorAsComponent,
    Nozzle,
    ProcessColumn,
    PyDexpiBaseModel,
    SubTaggedColumnSection,
    TaggedColumnSection,
    TaggedPlantItem,
    Tank,
    TubeBundle,
    TubularHeatExchanger,
    VentLine,
    Vessel,
)
from pydexpi.toolkits import equipment_toolkit as et
from pydexpi.toolkits.model_toolkit import get_instances_with_attribute


def test_get_equipment_internal_classes() -> None:
    """Test that equipment internals are returned as class types."""
    expected_internal_names = [
        "AgitatorRotor",
        "AlternatingCurrentMotorAsComponent",
        "BriquettingRoller",
        "Chamber",
        "ColumnInternalsArrangement",
        "ColumnPackingsArrangement",
        "ColumnSection",
        "ColumnTraysArrangement",
        "CombustionEngineAsComponent",
        "CoolingTowerRotor",
        "CrusherElement",
        "DirectCurrentMotorAsComponent",
        "Displacer",
        "DryingChamber",
        "EquipmentVent",
        "FilterUnit",
        "FilteringCentrifugeDrum",
        "GearBox",
        "GrindingElement",
        "HeatExchangerRotor",
        "Impeller",
        "MixingElementAssembly",
        "MotorAsComponent",
        "Mount",
        "PelletizerDisc",
        "Screw",
        "SedimentalCentrifugeDrum",
        "SieveElement",
        "SprayNozzle",
        "SubTaggedColumnSection",
        "TransmissionSystem",
        "TubeBundle",
        "Vent",
    ]

    result = et.get_equipment_internal_classes()

    assert isinstance(result, list)
    assert all(isinstance(class_type, type) for class_type in result)
    assert [class_type.__name__ for class_type in result] == expected_internal_names


def _generated_classes() -> list[type]:
    return [
        cls
        for _, cls in inspect.getmembers(pydexpi_classes, inspect.isclass)
        if issubclass(cls, PyDexpiBaseModel)
    ]


@pytest.fixture(scope="module")
def owners() -> dict[type, dict[str, et.InternalSlot]]:
    """Every generated class that holds equipment internals, with its slots."""
    found = {cls: et.internal_slots(cls) for cls in _generated_classes()}
    return {cls: slots for cls, slots in found.items() if slots}


class TestInternalSlots:
    """Where an internal goes is a function of two classes."""

    def test_the_census(self, owners):
        names = {name for slots in owners.values() for name in slots}
        lists = {name for slots in owners.values() for name, slot in slots.items() if slot.is_list}
        tagged = [cls for cls in owners if issubclass(cls, TaggedPlantItem)]

        assert (len(names), len(owners), len(tagged)) == (25, 105, 101)
        assert sorted(cls.__name__ for cls in owners if cls not in tagged) == [
            "ChamberOwner",
            "ColumnSection",
            "SubTaggedColumnSection",
            "TransmissionSystem",
        ]
        assert sorted(names - lists) == [
            "coolingTowerRotor",
            "filterUnit",
            "filteringCentrifugeDrum",
            "internals",
            "pelletizerDisc",
            "rotor",
            "sedimentalCentrifugeDrum",
            "tubeBundle",
        ]

    def test_every_pair_that_fits_fits_one_attribute(self, owners):
        internals = et.get_equipment_internal_classes()
        pairs = [
            [name for name, slot in slots.items() if internal in slot.accepts]
            for slots in owners.values()
            for internal in internals
        ]
        fitting = [names for names in pairs if names]

        # 1050 under DEXPI 2.0; 2.0.1 declares TubeBundle on Heater rather than on ElectricHeater
        # alone, so Heater, Boiler, Furnace and SteamGenerator each take a TubeBundle too.
        assert len(fitting) == 1054
        assert all(len(names) == 1 for names in fitting)

    def test_column_section_and_vent_fit_nowhere(self, owners):
        placed = {
            cls for slots in owners.values() for slot in slots.values() for cls in slot.accepts
        }
        unplaced = set(et.get_equipment_internal_classes()) - placed

        assert sorted(cls.__name__ for cls in unplaced) == ["ColumnSection", "Vent"]

    def test_a_slot_names_its_declared_class_and_takes_its_subclasses(self):
        motors = et.internal_slots(Tank)["motors"]

        assert motors.declared == (MotorAsComponent,)
        assert len(motors.accepts) == 4 and MotorAsComponent in motors.accepts
        assert motors.is_list

    def test_a_reference_is_not_a_slot(self):
        """`columnSections` composes a ProcessColumn's sections and on a Vessel points at
        TaggedColumnSections, which are top-level items."""
        assert "columnSections" in et.internal_slots(ProcessColumn)
        assert "columnSections" not in et.internal_slots(Vessel)

    @pytest.mark.parametrize(
        ("owner", "internal", "expected"),
        [
            (TubularHeatExchanger, TubeBundle, "tubeBundle"),
            (TubularHeatExchanger, Chamber, "chambers"),
            (Tank, AlternatingCurrentMotorAsComponent, "motors"),
            (TaggedColumnSection, ColumnTraysArrangement, "internals"),
            (Tank, Impeller, None),
            (Tank, ColumnSection, None),
            (Tank, Tank, None),
        ],
    )
    def test_slot_for(self, owner, internal, expected):
        assert et.slot_for(owner, internal) == expected


class TestIsEquipmentInternal:
    def test_a_tagged_column_section_is_not_one(self, training_test_cases_dir):
        """The trap: ColumnSection is in the list, and a TaggedColumnSection derives from it."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = load_xml_file(training_test_cases_dir / "C02V03-VER.EX02.xml")
        (section,) = get_instances_with_attribute(model, "id", "TaggedColumnSection-1")

        assert isinstance(section, tuple(et.get_equipment_internal_classes()))
        assert not et.is_equipment_internal(section)
        assert et.is_equipment_internal(section.internals)

    @pytest.mark.parametrize(
        ("candidate", "expected"),
        [
            (Chamber, True),
            (SubTaggedColumnSection, True),
            (TaggedColumnSection, False),
            # The other trap: a piping component deriving from the internal class Vent.
            (VentLine, False),
            (Tank, False),
            (Nozzle, False),
            (Chamber(), True),
            (Tank(), False),
        ],
    )
    def test_classes_and_objects(self, candidate, expected):
        assert et.is_equipment_internal(candidate) is expected

    def test_only_the_listed_classes_are_internals(self):
        """Membership, not a subclass test: the two classes outside the list that derive from one
        in it are a top-level item and a piping component."""
        internals = tuple(et.get_equipment_internal_classes())
        derived = [
            cls
            for cls in _generated_classes()
            if issubclass(cls, internals) and not et.is_equipment_internal(cls)
        ]

        assert [cls.__name__ for cls in derived] == ["TaggedColumnSection", "VentLine"]
        assert all(et.is_equipment_internal(cls) for cls in internals)


def test_the_cached_tables_are_handed_out_as_copies():
    """Both are computed once; a caller changing what it got changes nothing for the next."""
    et.get_equipment_internal_classes().clear()
    et.internal_slots(Tank).clear()

    assert len(et.get_equipment_internal_classes()) == 33
    assert "chambers" in et.internal_slots(Tank)
    assert et.slot_for(Tank, Chamber) == "chambers"
