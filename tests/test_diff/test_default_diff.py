"""Tests for the default_diff module.

This module tests the convenience function for ID-based diff operations.
"""

from __future__ import annotations

import threading

from pydexpi.diff import id_diff as exported_id_diff
from pydexpi.diff.default_diff import id_diff
from pydexpi.diff.engine import PyDexpiDiffEngine
from pydexpi.diff.results import DiffResult
from pydexpi.diff.semantic_equality import id_equality
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Chamber,
    EngineeringModel,
    PhysicalQuantity,
    PlantModel,
    PressureAbsoluteUnit,
    PressureGaugeUnit,
    Tank,
    TemperatureUnit,
)


class TestIdDiff:
    """Test the id_diff wrapper function."""

    def test_calls_diff_engine(self, simple_dexpi_model_factory) -> None:
        """Test that id_diff calls the diff engine and returns a DiffResult."""
        model = simple_dexpi_model_factory()
        result = id_diff(model, model)
        assert isinstance(result, DiffResult)

    def test_is_exported_from_the_package(self) -> None:
        """id_diff is part of ``pydexpi.diff.__all__``, not just importable from it."""
        import pydexpi.diff

        assert "id_diff" in pydexpi.diff.__all__
        assert exported_id_diff is id_diff

    def test_builds_an_id_equality_engine_per_call(self, monkeypatch, simple_dexpi_model_factory):
        """Every call gets its own engine, so no state is shared between diffs."""
        engines: list[PyDexpiDiffEngine] = []
        original_init = PyDexpiDiffEngine.__init__

        def recording_init(self, semantic_equality, **options):
            original_init(self, semantic_equality, **options)
            engines.append(self)

        monkeypatch.setattr(PyDexpiDiffEngine, "__init__", recording_init)
        model = simple_dexpi_model_factory()
        id_diff(model, model)
        id_diff(model, model)

        assert len(engines) == 2
        assert engines[0] is not engines[1]
        assert all(engine.semantic_equality is id_equality for engine in engines)

    def test_concurrent_diffs_do_not_interfere(self, simple_dexpi_model_factory) -> None:
        """Diffs running in parallel threads each see their own models.

        With one shared engine, a second diff resetting the engine's maps mid-way through the
        first could make it report the other pair's changes.
        """
        base = simple_dexpi_model_factory()
        changed = base.model_copy(deep=True)
        changed.conceptualModel.taggedPlantItems.pop()

        results: dict[str, DiffResult] = {}

        def run(name, model_a, model_b) -> None:
            for _ in range(20):
                results[name] = id_diff(model_a, model_b)

        threads = [
            threading.Thread(target=run, args=("same", base, base)),
            threading.Thread(target=run, args=("changed", base, changed)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert not results["same"].has_changes
        assert results["changed"].removed_objects


class TestDataTypeValues:
    """A data type value that changed is a change, whatever CPython's hash makes of it.

    Data-type equality used to be "the hashes are equal", and ``hash(-1) == hash(-2)``, so an
    edit from -1 to -2 degrees Celsius came out of ``id_diff`` as no change at all.
    """

    @staticmethod
    def _model(value: float, unit=TemperatureUnit.DEGREECELSIUS) -> EngineeringModel:
        chamber = Chamber(
            id="chamber-1", upperLimitDesignTemperature=PhysicalQuantity(value=value, unit=unit)
        )
        tank = Tank(id="tank-1", tagName="T-1", chambers=[chamber])
        plant = PlantModel(id="plant-1", taggedPlantItems=[tank])
        return EngineeringModel(id="model-1", conceptualModel=plant)

    def test_minus_one_to_minus_two_degrees_is_reported(self) -> None:
        result = id_diff(self._model(-1.0), self._model(-2.0))

        assert not result.added_objects
        assert not result.removed_objects
        assert not result.moved_objects
        [modified] = result.modified_objects
        assert modified.object_id_1 == modified.object_id_2 == "chamber-1"
        [change] = modified.changes
        assert change.attribute_name == "upperLimitDesignTemperature"
        assert change.old_value.value == -1.0
        assert change.new_value.value == -2.0

    def test_an_equal_value_is_no_change(self) -> None:
        assert not id_diff(self._model(-1.0), self._model(-1.0)).has_changes

    def test_gauge_to_absolute_is_reported(self) -> None:
        """``PressureGaugeUnit.BAR`` and ``PressureAbsoluteUnit.BAR`` share the value "Bar"."""
        old = self._model(1.0, PressureGaugeUnit.BAR)
        new = self._model(1.0, PressureAbsoluteUnit.BAR)

        [modified] = id_diff(old, new).modified_objects
        [change] = modified.changes
        assert change.new_value.unit is PressureAbsoluteUnit.BAR


class TestLenientModels:
    """An unscoped ``id_diff`` must not inherit the id index's rejections.

    The connectivity section is built from ``_ModelIndex``, which raises on duplicate ids and
    repeated composition ownership. A lenient process model can therefore fail at that step even
    though its plain object diff is perfectly computable. Models without any piping segment are
    short-circuited (empty connectivity); models with segments that cannot be indexed keep the
    object diff with connectivity left uncomputed.
    """

    @staticmethod
    def _with_duplicate_id(model: EngineeringModel) -> EngineeringModel:
        """Clone ``model`` and give its first tank a same-id twin, so ids are no longer unique."""
        import copy

        changed = model.model_copy(deep=True)
        tank = changed.conceptualModel.taggedPlantItems[0]
        changed.conceptualModel.taggedPlantItems.append(copy.deepcopy(tank))
        return changed

    def test_no_segments_with_duplicate_ids_is_not_computed_but_reported(
        self, simple_dexpi_model_factory
    ) -> None:
        """A duplicate id on a model without piping segments must not raise.

        The no-segment short-circuit returns an empty connectivity, never the ``None`` of an
        uncomputed section.
        """
        from pydexpi.diff.connectivity import ConnectivityDiff

        base = simple_dexpi_model_factory()
        # Strip the segments so the model has none, then break id uniqueness.
        base.conceptualModel.pipingNetworkSystems = []
        dup = self._with_duplicate_id(base)

        result = id_diff(base, dup)  # must not raise

        assert result.connectivity is not None
        assert isinstance(result.connectivity, ConnectivityDiff)
        assert not result.connectivity.has_changes

    def test_segments_with_duplicate_ids_keep_the_object_diff(
        self, simple_dexpi_model_factory
    ) -> None:
        """A duplicate id on a model with segments yields the object diff, connectivity uncomputed."""
        base = simple_dexpi_model_factory()
        dup = self._with_duplicate_id(base)

        result = id_diff(base, dup)  # must not raise

        assert result.connectivity is None
        assert isinstance(result, DiffResult)
