import json

import pandas as pd
import pytest
from openpyxl import load_workbook

from pydexpi.exports import table_export, table_style
from pydexpi.pydexpi_classes import (
    EngineeringModel,
    LengthUnit,
    MultiLanguageString,
    PhysicalQuantity,
    PlantModel,
    SingleLanguageString,
)
from pydexpi.pydexpi_classes.plant import processEquipment


@pytest.fixture
def dummy_processEquipment():
    """Create a pump instance to test processEquipment listing."""
    return processEquipment.Pump(
        tagName="EQ-001",
        designPressureHead=PhysicalQuantity(value=60.0, unit=LengthUnit.METRE),
    )


def test_format_string():
    """Test string formatting from DEXPI naming to column header."""
    assert table_export.format_string("TagName") == "Tag name"
    assert table_export.format_string("EquipmentType") == "Equipment type"


def test_float_to_str():
    """Test float to string conversion."""
    assert table_export.float_to_str(60.0) == "60"
    assert table_export.float_to_str(60.5) == "60.5"
    assert table_export.float_to_str(0.0) == "0"


def test_reorder_columns():
    """Test reordering of DataFrame columns."""
    df = pd.DataFrame([{"B": 1, "A": 2, "C": 3}])
    priority = ["A", "C"]
    result = table_export.reorder_columns(df, priority)
    assert result.columns.tolist() == ["A", "C", "B"]


def test_make_equipment_list(dummy_processEquipment):
    """Test making processEquipment list DataFrame from DEXPI model."""
    plant_model = PlantModel(taggedPlantItems=[dummy_processEquipment])
    model = EngineeringModel(conceptualModel=plant_model)
    df = table_export.make_equipment_list(model)
    assert "Tag" in df.columns
    assert "Equipment type" in df.columns
    assert "Design pressure head" in df.columns
    assert df.iloc[0]["Tag"] == "EQ-001"
    assert df.iloc[0]["Equipment type"] == "Pump"
    assert df.iloc[0]["Design pressure head"] == "60 m"


def test_equipment_type_is_humanized():
    """Class captions go through humanize_class_name, not raw __name__."""
    pump = processEquipment.CentrifugalPump(tagName="P-100")
    model = EngineeringModel(conceptualModel=PlantModel(taggedPlantItems=[pump]))
    df = table_export.make_equipment_list(model)
    assert df.iloc[0]["Equipment type"] == "Centrifugal Pump"


def test_multi_language_string_values_are_rendered():
    """MultiLanguageString attributes are no longer dropped, and honor language."""
    mls = MultiLanguageString(
        singleLanguageStrings=[
            SingleLanguageString(value="storage tank", language="en"),
            SingleLanguageString(value="Lagertank", language="de"),
        ]
    )
    assert table_export.get_attribute_value(mls) == "storage tank"
    assert table_export.get_attribute_value(mls, "de") == "Lagertank"


def test_unsupported_language_raises():
    """Builders validate the language up front."""
    model = EngineeringModel(conceptualModel=PlantModel())
    with pytest.raises(ValueError, match="Unsupported language"):
        table_export.make_equipment_list(model, language="fr")


def test_make_valve_list(simple_dexpi_model_factory):
    """Every valve appears with its tag column and humanized type."""
    model = simple_dexpi_model_factory()
    df = table_export.make_valve_list(model)
    assert len(df) == 6  # 3 ball valves in each of the 2 piping network systems
    assert (df["Valve type"] == "Ball Valve").all()
    assert "Tag" in df.columns
    assert "Nominal diameter" in df.columns


def test_valve_nominal_diameter_from_nodes(simple_dexpi_model_factory):
    """The DN column reads the valve's piping nodes."""
    model = simple_dexpi_model_factory()
    valve = model.conceptualModel.pipingNetworkSystems[0].segments[0].items[0]
    valve.nodes[0].nominalDiameterRepresentation = "DN 80"
    df = table_export.make_valve_list(model)
    assert "DN 80" in df["Nominal diameter"].tolist()


def test_piping_component_list_excludes_valves_by_default(simple_dexpi_model_factory):
    """Valves live in the valve list; include_valves=True restores them."""
    model = simple_dexpi_model_factory()
    without_valves = table_export.make_piping_component_list(model)
    with_valves = table_export.make_piping_component_list(model, include_valves=True)
    # The simple model's only piping components are its valves (pipes are connections)
    assert len(without_valves) == 0
    assert len(with_valves) == 6
    assert (with_valves["Piping component"] == "Ball Valve").all()


def test_line_list_includes_line_number(simple_dexpi_model_factory):
    """The line list carries the parent system's lineNumber on each row."""
    model = simple_dexpi_model_factory()
    model.conceptualModel.pipingNetworkSystems[0].lineNumber = "L-100"
    df = table_export.make_line_list(model)
    assert "Line number" in df.columns
    assert df.iloc[0]["Line number"] == "L-100"


def test_export_tables(monkeypatch, tmp_path):
    """Test export_tables function for file creation."""

    # Minimal test to check file creation
    def mock_make_equipment_list(model, *, language="en"):
        return pd.DataFrame([{"Tag": "EQ-001", "Equipment type": "Pump", "Length": "60 m"}])

    monkeypatch.setattr(table_export, "make_equipment_list", mock_make_equipment_list)
    model = EngineeringModel()
    out_path = tmp_path / "test_export"
    table_export.export_tables(model, str(out_path), lists=["equipment"], formats=[".csv"])
    csv_file = tmp_path / "test_export.csv"
    assert csv_file.exists()
    df = pd.read_csv(csv_file)
    assert "Tag" in df.columns
    assert "Equipment type" in df.columns
    assert "Length" in df.columns


def test_no_list_or_format_specification(monkeypatch, tmp_path):
    """Test export_tables function without list or format specification."""

    # Minimal test to check file creation
    def mock_make_equipment_list(model, *, language="en"):
        return pd.DataFrame([{"Tag": "EQ-001", "Equipment type": "Pump", "Length": "60 m"}])

    monkeypatch.setattr(table_export, "make_equipment_list", mock_make_equipment_list)
    model = EngineeringModel()
    out_path = tmp_path / "test_export"
    table_export.export_tables(model, str(out_path))
    xlsx_file = tmp_path / "test_export.xlsx"
    assert xlsx_file.exists()
    # Read the "Equipment" sheet, skipping the styled title block above the data
    header_row = table_style.data_header_row({}, "en", styled=True)
    df = pd.read_excel(xlsx_file, sheet_name="Equipment", header=header_row - 1)
    assert "Tag" in df.columns
    assert "Equipment type" in df.columns
    assert "Length" in df.columns


def test_single_list_xlsx_export(loaded_example_dexpi, tmp_path):
    """Regression: a single list to xlsx used to crash on a sheet-name mismatch."""
    out_path = tmp_path / "equipment_only"
    table_export.export_tables(
        loaded_example_dexpi, str(out_path), lists=["equipment"], formats=[".xlsx"]
    )
    wb = load_workbook(tmp_path / "equipment_only.xlsx")
    assert wb.sheetnames == ["Equipment"]


def test_combined_json_has_metadata(loaded_example_dexpi, tmp_path):
    """The combined JSON gains a top-level metadata object next to the lists."""
    table_export.export_tables(loaded_example_dexpi, str(tmp_path / "tables"), formats=[".json"])
    data = json.loads((tmp_path / "tables.json").read_text(encoding="utf-8"))
    assert set(data) == {"metadata", "equipment", "line", "instrument", "piping component", "valve"}
    assert data["metadata"]["projectName"] == "a project"
    assert data["metadata"]["drawingNumber"] == "123/A93"


def test_language_reaches_sheet_names_and_headers(loaded_example_dexpi, tmp_path):
    """language= translates worksheet names and column headers."""
    table_export.export_tables(
        loaded_example_dexpi, str(tmp_path / "tabellen"), formats=[".xlsx"], language="de"
    )
    wb = load_workbook(tmp_path / "tabellen.xlsx")
    assert "Apparateliste" in wb.sheetnames
    assert "Armaturenliste" in wb.sheetnames
