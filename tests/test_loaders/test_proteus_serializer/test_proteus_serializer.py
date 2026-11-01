"""Tests for the ProteusSerializer class top-level methods."""

import pytest

from pydexpi.loaders.proteus_serializer import ProteusSerializer
from pydexpi.loaders.proteus_serializer.proteus_parser.core import ErrorRegistry
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel


class TestProteusSerializer:
    """Tests for the ProteusSerializer class."""

    @pytest.fixture()
    def serializer(self) -> ProteusSerializer:
        """Fixture to create a ProteusSerializer instance.

        Returns
        -------
        ProteusSerializer
            A ProteusSerializer instance.
        """
        return ProteusSerializer()

    @pytest.fixture()
    def simple_dexpi_model(self, simple_dexpi_model_factory) -> EngineeringModel:
        """Fixture to create a simple EngineeringModel instance.

        Returns
        -------
        EngineeringModel
            A simple EngineeringModel instance.
        """
        return simple_dexpi_model_factory()

    def test_initialization(self) -> None:
        """Test ProteusSerializer initialization."""
        serializer = ProteusSerializer()

        assert serializer.proteus_loader is not None

    def test_get_loading_errors(
        self, serializer: ProteusSerializer, training_test_cases_dir
    ) -> None:
        """Test get_loading_errors method.

        Parameters
        ----------
        serializer : ProteusSerializer
            The ProteusSerializer instance.
        """
        # Before loading, should return None
        error_registry = serializer.get_loading_errors()
        assert error_registry is None

        # After loading, should return ErrorRegistry
        serializer.load(str(training_test_cases_dir), "C01V04-VER.EX01")
        error_registry = serializer.get_loading_errors()

        assert isinstance(error_registry, ErrorRegistry)
