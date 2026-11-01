"""Tests for the industrial Excel styling of the table export."""

import pandas as pd
import pytest
from openpyxl import load_workbook

from pydexpi.exports import table_style
from pydexpi.exports.table_export import export_tables

FULL_PROVENANCE = {
    "projectName": "a project",
    "projectNumber": "P3.1415",
    "drawingName": "DEXPI example PID",
    "drawingNumber": "123/A93",
    "sheetNumber": "2a",
    "totalNumberOfSheets": 4,
    "revisionNumber": "R2.2",
    "creatorName": "A. Creator",
    "approverName": "A. P. Prover",
    "originatingSystemName": "P&ID Toolbox",
    "enterpriseName": "Oil & Gas, Inc.",
    "siteName": "Dexpi City",
    "processPlantName": "ABC Plant",
    "confidentiality": "ConfidentialInformation",
}


class TestTitleBlockRows:
    def test_absent_fields_are_omitted(self):
        rows = table_style.title_block_rows({"projectName": "a project"}, "en")
        assert rows == [("Project", "a project")]

    def test_order_follows_title_block_fields(self):
        rows = table_style.title_block_rows(FULL_PROVENANCE, "en")
        labels = [label for label, _ in rows]
        assert labels[0] == "Project"
        assert labels.index("Drawing number") < labels.index("Revision")

    def test_sheet_number_combines_total(self):
        rows = dict(table_style.title_block_rows(FULL_PROVENANCE, "en"))
        assert rows["Sheet"] == "2a / 4"

    def test_labels_are_translated(self):
        rows = dict(table_style.title_block_rows({"drawingNumber": "123/A93"}, "de"))
        assert rows == {"Zeichnungsnummer": "123/A93"}


class TestDataHeaderRow:
    def test_unstyled_is_row_one(self):
        assert table_style.data_header_row(FULL_PROVENANCE, "en", styled=False) == 1

    def test_styled_offsets_by_title_block(self):
        n_rows = len(table_style.title_block_rows(FULL_PROVENANCE, "en"))
        assert table_style.data_header_row(FULL_PROVENANCE, "en", styled=True) == n_rows + 3

    def test_styled_without_provenance(self):
        assert table_style.data_header_row({}, "en", styled=True) == 3


class TestStyledWorkbook:
    """End-to-end assertions on a workbook written by export_tables."""

    @pytest.fixture
    def styled_workbook_path(self, loaded_example_dexpi, tmp_path):
        out_path = tmp_path / "tables"
        export_tables(loaded_example_dexpi, str(out_path), formats=[".xlsx"])
        return tmp_path / "tables.xlsx"

    def test_sheet_layout_and_title_block(self, styled_workbook_path):
        wb = load_workbook(styled_workbook_path)
        assert wb.sheetnames == ["Equipment", "Line", "Instrument", "Piping component", "Valve"]
        ws = wb["Equipment"]
        assert ws["A1"].value == "Equipment"
        assert ws["A1"].font.bold
        assert ws["A2"].value == "Project"
        assert ws["B2"].value == "a project"

    def test_header_style_freeze_filter_and_print(self, styled_workbook_path, loaded_example_dexpi):
        from pydexpi.toolkits.model_provenance import get_model_provenance

        provenance = get_model_provenance(loaded_example_dexpi)
        header_row = table_style.data_header_row(provenance, "en", styled=True)
        ws = load_workbook(styled_workbook_path)["Equipment"]
        header_cell = ws.cell(row=header_row, column=1)
        assert header_cell.value == "Tag"
        assert header_cell.font.bold
        assert header_cell.fill.fgColor.rgb.endswith(table_style.HEADER_FILL.fgColor.rgb[-6:])
        assert ws.freeze_panes == f"A{header_row + 1}"
        assert ws.auto_filter.ref.startswith(f"A{header_row}:")
        assert ws.page_setup.orientation == "landscape"
        assert ws.print_title_rows == f"${header_row}:${header_row}"

    def test_workbook_properties(self, styled_workbook_path):
        wb = load_workbook(styled_workbook_path)
        assert wb.properties.title == "DEXPI example PID"
        assert wb.properties.creator == "A. Creator"
        assert wb.properties.subject == "a project"
        assert "123/A93" in wb.properties.keywords
        assert "Oil & Gas, Inc." in wb.properties.description

    def test_styled_data_reads_back_at_offset(self, styled_workbook_path, loaded_example_dexpi):
        from pydexpi.exports.dataframe_export import get_equipment_dataframe
        from pydexpi.toolkits.model_provenance import get_model_provenance

        provenance = get_model_provenance(loaded_example_dexpi)
        header_row = table_style.data_header_row(provenance, "en", styled=True)
        read_back = pd.read_excel(
            styled_workbook_path, sheet_name="Equipment", header=header_row - 1
        )
        expected = get_equipment_dataframe(loaded_example_dexpi)
        assert read_back.columns.tolist() == expected.columns.tolist()
        assert read_back["Tag"].tolist() == expected["Tag"].tolist()


class TestPlainWorkbook:
    def test_plain_layout_matches_legacy(self, loaded_example_dexpi, tmp_path):
        """styled=False restores the historical layout: header row 1, data row 2."""
        out_path = tmp_path / "tables"
        export_tables(loaded_example_dexpi, str(out_path), formats=[".xlsx"], styled=False)
        df = pd.read_excel(tmp_path / "tables.xlsx", sheet_name="Equipment")
        assert "Tag" in df.columns
        assert len(df) > 0
        ws = load_workbook(tmp_path / "tables.xlsx")["Equipment"]
        assert ws["A1"].value == "Tag"
        assert not ws["A1"].fill.patternType


class TestEmptyModelStyling:
    def test_empty_tables_do_not_crash(self, tmp_path):
        """A model without content still produces a valid styled workbook."""
        from pydexpi.pydexpi_classes import EngineeringModel

        out_path = tmp_path / "empty"
        export_tables(EngineeringModel(), str(out_path), formats=[".xlsx"])
        wb = load_workbook(tmp_path / "empty.xlsx")
        assert len(wb.sheetnames) == 5

    def test_sheet_title_counts_toward_column_width(self, tmp_path):
        """Even without provenance, column A is wide enough for the sheet title."""
        from pydexpi.pydexpi_classes import EngineeringModel, PlantModel
        from pydexpi.pydexpi_classes.plant import processEquipment

        pump = processEquipment.Pump(tagName="P-1")
        model = EngineeringModel(conceptualModel=PlantModel(taggedPlantItems=[pump]))
        out_path = tmp_path / "narrow"
        export_tables(model, str(out_path), lists=["equipment"], formats=[".xlsx"])
        ws = load_workbook(tmp_path / "narrow.xlsx")["Equipment"]
        # data column A holds only "Tag"/"P-1"; the width must still cover the A1 title
        assert ws.column_dimensions["A"].width >= len("Equipment") + 2
