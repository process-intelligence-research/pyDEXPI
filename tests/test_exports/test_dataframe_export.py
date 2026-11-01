"""Tests for DataFrame export API."""

import pandas as pd

from pydexpi.exports.dataframe_export import (
    get_all_tables,
    get_equipment_dataframe,
    get_instrument_dataframe,
    get_line_dataframe,
    get_piping_component_dataframe,
    get_valve_dataframe,
)


class TestSemanticDataFrames:
    """Tests for semantic table DataFrame functions."""

    def test_equipment_dataframe(self, loaded_example_dexpi):
        """get_equipment_dataframe returns a non-empty DataFrame with expected columns."""
        df = get_equipment_dataframe(loaded_example_dexpi)
        assert isinstance(df, pd.DataFrame)
        assert len(df) > 0
        assert "Tag" in df.columns
        assert "Equipment type" in df.columns

    def test_line_dataframe(self, loaded_example_dexpi):
        """get_line_dataframe returns a DataFrame."""
        df = get_line_dataframe(loaded_example_dexpi)
        assert isinstance(df, pd.DataFrame)
        assert len(df) > 0

    def test_instrument_dataframe(self, loaded_example_dexpi):
        """get_instrument_dataframe returns a DataFrame."""
        df = get_instrument_dataframe(loaded_example_dexpi)
        assert isinstance(df, pd.DataFrame)
        assert len(df) > 0
        assert "Tag" in df.columns

    def test_piping_component_dataframe(self, loaded_example_dexpi):
        """get_piping_component_dataframe returns a DataFrame."""
        df = get_piping_component_dataframe(loaded_example_dexpi)
        assert isinstance(df, pd.DataFrame)
        assert len(df) > 0
        assert "Piping component" in df.columns

    def test_valve_dataframe(self, loaded_example_dexpi):
        """get_valve_dataframe returns a non-empty DataFrame with the valve columns."""
        df = get_valve_dataframe(loaded_example_dexpi)
        assert isinstance(df, pd.DataFrame)
        assert len(df) > 0
        assert "Valve type" in df.columns

    def test_piping_components_exclude_valves_by_default(self, loaded_example_dexpi):
        """Valves have their own list; include_valves=True restores the old content."""
        without_valves = get_piping_component_dataframe(loaded_example_dexpi)
        with_valves = get_piping_component_dataframe(loaded_example_dexpi, include_valves=True)
        valves = get_valve_dataframe(loaded_example_dexpi)
        assert len(with_valves) == len(without_valves) + len(valves)

    def test_language_translates_headers(self, loaded_example_dexpi):
        """A non-English language renames the curated column headers."""
        df = get_equipment_dataframe(loaded_example_dexpi, language="de")
        assert "Kennzeichen" in df.columns
        assert "Tag" not in df.columns

    def test_get_all_tables(self, loaded_example_dexpi):
        """get_all_tables returns a dict of five DataFrames."""
        tables = get_all_tables(loaded_example_dexpi)
        assert isinstance(tables, dict)
        assert set(tables.keys()) == {
            "equipment",
            "line",
            "instrument",
            "piping_component",
            "valve",
        }
        for name, df in tables.items():
            assert isinstance(df, pd.DataFrame), f"{name} is not a DataFrame"

    def test_all_tables_non_empty(self, loaded_example_dexpi):
        """All semantic tables from the reference PID should be non-empty."""
        tables = get_all_tables(loaded_example_dexpi)
        for name, df in tables.items():
            assert len(df) > 0, f"{name} table is empty"

    def test_no_all_none_columns(self, loaded_example_dexpi):
        """Optional presentation columns are pruned; machine columns keep their schema."""
        df = get_equipment_dataframe(loaded_example_dexpi)
        for col in df.columns:
            if col in {"id", "dexpi_class", "id_kind", "identity_diagnostic"}:
                continue
            assert not df[col].isna().all(), f"Column '{col}' is all NaN"
