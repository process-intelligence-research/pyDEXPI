"""Extension values on the object: immutable, copied, compared and pickled with it (R3)."""

import copy
import multiprocessing
import pickle

import pytest

from pydexpi.hashing import model_digest
from pydexpi.loaders import PickleSerializer
from pydexpi.profiles import QualifiedName, extension_values
from pydexpi.profiles.values import ExtensionValues
from pydexpi.pydexpi_classes._base import replace_extension_container
from pydexpi.pydexpi_classes.pydexpi_classes import LengthUnit, Nozzle, PhysicalQuantity, Tank
from tests.test_profiles.helpers import EXAMPLE_URI, example_model, example_registry
from tests.test_profiles.spawned import read_pickled

DIAMETER = QualifiedName(EXAMPLE_URI, "Profile.NozzleExtension.NominalDiameter")


def extended_nozzle():
    registry = example_registry()
    nozzle = Nozzle(id="N1")
    registry.set(
        nozzle, "Example/NominalDiameter", PhysicalQuantity(value=50.0, unit=LengthUnit.MILLIMETRE)
    )
    return registry, nozzle


class TestNoMutationBehindTheRegistry:
    def test_changing_a_value_read_or_given_changes_nothing(self):
        registry, nozzle = extended_nozzle()
        registry.get(nozzle, "Example/NominalDiameter").value = 1.0
        extension_values(nozzle)[DIAMETER].value = 2.0
        given = PhysicalQuantity(value=3.0, unit=LengthUnit.MILLIMETRE)
        other = Nozzle(id="N2")
        registry.set(other, "Example/NominalDiameter", given)
        given.value = 4.0
        assert registry.get(nozzle, "Example/NominalDiameter").value == 50.0
        assert registry.get(other, "Example/NominalDiameter").value == 3.0

    def test_several_values_are_a_tuple(self):
        registry, tank, given = example_registry(), Tank(id="T1"), ["first"]
        registry.set(tank, "Example/Remarks", given)
        given.append("second")
        assert registry.get(tank, "Example/Remarks") == ("first",)

    def test_the_container_and_the_slot_cannot_be_changed_around_the_registry(self):
        _, nozzle = extended_nozzle()
        values = extension_values(nozzle)
        with pytest.raises(TypeError):
            values[DIAMETER] = None  # type: ignore[index]
        with pytest.raises(AttributeError):
            values.profiles = frozenset({"x"})  # type: ignore[misc]
        with pytest.raises(TypeError, match="keyed by QualifiedName"):
            ExtensionValues({"Example/NominalDiameter": 1})  # type: ignore[dict-item]
        with pytest.raises(TypeError, match="is an ExtensionValues"):
            replace_extension_container(nozzle, {DIAMETER: 1})
        assert extension_values(Nozzle(id="N1")) == {} == extension_values("not an object")


class TestThePrivateSlot:
    """The slot is Pydantic's private state; these pin how Pydantic treats it (ADR 0004)."""

    def test_repr_shows_the_extension_values_where_there_are_any(self):
        _, nozzle = extended_nozzle()
        assert repr(nozzle).endswith(
            f"profile_extensions=ExtensionValues({{'{DIAMETER}': PhysicalQuantity("
            "unit=<LengthUnit.MILLIMETRE: 'Millimetre'>, value=50.0)}))"
        )
        assert "profile_extensions" in str(nozzle)
        assert "profile_extensions" not in repr(Nozzle(id="N2"))

    def test_a_standard_object_keeps_no_private_state(self):
        nozzle = Nozzle(id="N1")
        assert nozzle.__pydantic_private__ is None
        assert nozzle.__getstate__()["__pydantic_private__"] is None

    def test_equality_copies_state_and_assignment(self):
        registry, nozzle = extended_nozzle()
        other = Nozzle(id="N1")
        assert nozzle != other and hash(nozzle) == hash(other)
        registry.set(
            other, "Example/NominalDiameter", registry.get(nozzle, "Example/NominalDiameter")
        )
        assert nozzle == other
        assert nozzle.__getstate__()["__pydantic_private__"][
            "dexpi_profile_extensions"
        ] == extension_values(nozzle)
        nozzle.subTagName = "N-1"  # validate_assignment
        assert DIAMETER in extension_values(nozzle)
        for copied in (
            copy.copy(nozzle),
            nozzle.model_copy(),
            nozzle.model_copy(update={"subTagName": "x"}),
            copy.deepcopy(nozzle),
        ):
            assert extension_values(copied) == extension_values(nozzle)
        shallow = nozzle.model_copy()
        registry.set(shallow, "Example/NominalDiameter", None)
        assert DIAMETER in extension_values(nozzle)

    def test_deep_copies_of_a_model(self):
        registry = example_registry()
        model = example_model(registry)
        for copied in (copy.deepcopy(model), model.model_copy(deep=True)):
            assert copied == model
            signal = copied.conceptualModel.processInstrumentationFunctions[0]
            assert (
                signal.processSignalGeneratingFunctions[0].systems
                is copied.conceptualModel.measuringSystems[0]
            )
            registry.set(
                copied.conceptualModel.taggedPlantItems[0], "Example/DesignCode", "AD 2000"
            )
            assert copied != model


class TestPickling:
    def test_in_process_and_through_the_stamped_serializer(self, tmp_path):
        model = example_model(example_registry())
        assert pickle.loads(pickle.dumps(model)) == model
        PickleSerializer().save(model, tmp_path, "model")
        assert PickleSerializer().load(tmp_path, "model") == model

    def test_across_a_spawned_process(self):
        """The child never loaded the profile: it rebuilds the class from its key, and its
        guards, whose shortcut starts off there, still see the profile information (R5)."""
        model = example_model(example_registry())
        with multiprocessing.get_context("spawn").Pool(1) as pool:
            digest, base, wired, values, refused = pool.apply(read_pickled, (pickle.dumps(model),))
        assert (digest, base, wired, refused) == (model_digest(model), "FlowDetector", True, True)
        assert values == sorted(
            str(n) for n in extension_values(model.conceptualModel.taggedPlantItems[0])
        )
