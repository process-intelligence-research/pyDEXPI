"""Semantic rows retain model identity independently of nonunique display labels."""

import json

import pytest

from pydexpi.exports.dataframe_export import get_all_tables, get_instrument_dataframe
from pydexpi.exports.table_export import export_tables
from pydexpi.pydexpi_classes import (
    EngineeringModel,
    PlantModel,
    ProcessInstrumentationFunction,
    Pump,
)


def test_duplicate_tags_missing_and_duplicate_ids(tmp_path):
    pumps = [Pump(id="pump-a", tagName="same"), Pump(id="pump-b", tagName="same")]
    model = EngineeringModel(conceptualModel=PlantModel(taggedPlantItems=pumps))
    for language in ("en", "de", "nl", "zh"):
        df = get_all_tables(model, language=language)["equipment"]
        assert df["id"].tolist() == ["pump-a", "pump-b"]
        assert df["dexpi_class"].tolist() == ["Pump", "Pump"]
    pumps[1].id = "pump-a"
    df = get_all_tables(model)["equipment"]
    assert len(df) == 2
    assert df["identity_diagnostic"].tolist() == ["duplicate_id"] * 2
    pumps[1].id = ""
    export_tables(model, str(tmp_path / "tables"), formats=[".json"])
    rows = json.loads((tmp_path / "tables.json").read_text())["equipment"]
    assert rows[1]["id"] is None
    assert rows[1]["identity_diagnostic"] == "missing_id"


def test_generated_ids_are_explicit_and_empty_tables_keep_schema():
    pump = Pump()
    model = EngineeringModel(conceptualModel=PlantModel(taggedPlantItems=[pump]))
    for name, df in get_all_tables(model).items():
        assert {"id", "dexpi_class", "id_kind", "identity_diagnostic"} <= set(df.columns)
        if name == "equipment":
            assert df.iloc[0]["id"] == pump.id
            assert df.iloc[0]["id_kind"] == "generated_shape"


@pytest.mark.parametrize("numbers", [[None, None], ["7", None]])
def test_optional_instrument_numbers_preserve_rows_and_nulls(numbers):
    instruments = [
        ProcessInstrumentationFunction(id=f"instrument-{i}", processInstrumentationFunctionNumber=n)
        for i, n in enumerate(numbers)
    ]
    model = EngineeringModel(
        conceptualModel=PlantModel(processInstrumentationFunctions=instruments)
    )
    rows = json.loads(get_instrument_dataframe(model).to_json(orient="records"))
    assert [r["Process instrumentation function number"] for r in rows] == numbers
    assert [r["id"] for r in rows] == [obj.id for obj in instruments]
    assert rows[-1]["Tag"] is None


def test_all_semantic_rows_resolve_to_model_objects(loaded_example_dexpi):
    from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

    objects = {obj.id: obj for obj in get_all_instances_in_model(loaded_example_dexpi)}
    for df in get_all_tables(loaded_example_dexpi).values():
        for row in df.to_dict(orient="records"):
            assert type(objects[row["id"]]).__name__ == row["dexpi_class"]
