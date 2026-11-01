"""Tests for :mod:`pydexpi.attribution` and the attribution stamped on exports."""

import json
import re
from datetime import datetime

import pytest

from pydexpi.attribution import (
    PYDEXPI_SYSTEM_NAME,
    PYDEXPI_URL,
    PYDEXPI_VENDOR_NAME,
    UNKNOWN_VERSION,
    generator_comment,
    generator_string,
    get_attribution,
    get_version,
    needs_stamp,
    stamp_exported_model,
    stamp_originating_system,
)
from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import (
    ConceptualModel,
    EngineeringModel,
    Undefined,
)

ATTRIBUTION_ENV_VARS = (
    "PYDEXPI_SYSTEM_NAME",
    "PYDEXPI_SYSTEM_VENDOR",
    "PYDEXPI_SYSTEM_VERSION",
    "PYDEXPI_SYSTEM_URL",
    "PYDEXPI_POWERED_BY",
    "PYDEXPI_EXPORT_DATETIME",
)


@pytest.fixture(autouse=True)
def clean_attribution_env(monkeypatch):
    """Run every test against the unbranded default.

    The environment is read lazily on each call, so clearing it here is enough --
    there is no cached state to reset.
    """
    for name in ATTRIBUTION_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def blank_model():
    """A model carrying no originating-system provenance of its own."""
    return EngineeringModel(conceptualModel=ConceptualModel())


class TestResolution:
    """Resolving the attribution from the environment."""

    def test_defaults_to_pydexpi(self):
        attribution = get_attribution()
        assert attribution.system_name == PYDEXPI_SYSTEM_NAME
        assert attribution.vendor_name == PYDEXPI_VENDOR_NAME
        assert attribution.version == get_version()
        assert attribution.url == PYDEXPI_URL

    def test_version_is_a_real_version(self):
        """The version comes from installed distribution metadata."""
        assert get_version() != UNKNOWN_VERSION

    def test_unbranded_has_no_self_referential_tail(self):
        """pyDEXPI must not advertise itself as powered by itself."""
        assert get_attribution().powered_by is False
        assert "powered by" not in generator_string()
        assert generator_string() == f"{PYDEXPI_SYSTEM_NAME} {get_version()}"

    def test_rebranding(self, monkeypatch):
        monkeypatch.setenv("PYDEXPI_SYSTEM_NAME", "ACME")
        monkeypatch.setenv("PYDEXPI_SYSTEM_VENDOR", "ACME Corp")
        monkeypatch.setenv("PYDEXPI_SYSTEM_VERSION", "1.4.2")

        attribution = get_attribution()
        assert attribution.system_name == "ACME"
        assert attribution.vendor_name == "ACME Corp"
        assert attribution.version == "1.4.2"
        assert attribution.powered_by is True
        assert generator_string() == f"ACME 1.4.2 (powered by pyDEXPI {get_version()})"

    def test_rebranding_does_not_inherit_the_pydexpi_version(self, monkeypatch):
        """A host that gives no version of its own is not labelled with pyDEXPI's."""
        monkeypatch.setenv("PYDEXPI_SYSTEM_NAME", "ACME")
        assert get_attribution().version == UNKNOWN_VERSION

    def test_vendor_defaults_to_the_host_name(self, monkeypatch):
        monkeypatch.setenv("PYDEXPI_SYSTEM_NAME", "ACME")
        assert get_attribution().vendor_name == "ACME"

    def test_powered_by_can_be_suppressed(self, monkeypatch):
        monkeypatch.setenv("PYDEXPI_SYSTEM_NAME", "ACME")
        monkeypatch.setenv("PYDEXPI_SYSTEM_VERSION", "1.4.2")
        monkeypatch.setenv("PYDEXPI_POWERED_BY", "0")

        assert get_attribution().powered_by is False
        assert generator_string() == "ACME 1.4.2"
        # With the credit gone and no URL of its own, nothing links pyDEXPI.
        assert generator_comment() == "Generated with ACME 1.4.2"

    @pytest.mark.parametrize("value", ["0", "false", "FALSE", "no", "off", ""])
    def test_falsey_flag_values(self, monkeypatch, value):
        monkeypatch.setenv("PYDEXPI_SYSTEM_NAME", "ACME")
        monkeypatch.setenv("PYDEXPI_POWERED_BY", value)
        assert get_attribution().powered_by is False

    def test_custom_url_is_used(self, monkeypatch):
        monkeypatch.setenv("PYDEXPI_SYSTEM_NAME", "ACME")
        monkeypatch.setenv("PYDEXPI_SYSTEM_URL", "https://acme.example")
        assert get_attribution().url == "https://acme.example"

    def test_blank_env_value_is_treated_as_unset(self, monkeypatch):
        monkeypatch.setenv("PYDEXPI_SYSTEM_NAME", "   ")
        assert get_attribution().system_name == PYDEXPI_SYSTEM_NAME


class TestStamping:
    """Filling the model's originating-system fields."""

    def test_fills_unset_fields(self, blank_model):
        stamp_originating_system(blank_model)
        assert blank_model.originatingSystemName == PYDEXPI_SYSTEM_NAME
        assert blank_model.originatingSystemVendorName == PYDEXPI_VENDOR_NAME
        assert blank_model.originatingSystemVersion == get_version()

    def test_never_overwrites_an_existing_value(self):
        model = EngineeringModel(
            originatingSystemName="P&ID Toolbox",
            originatingSystemVendorName="pnb plants & bytes GmbH",
            originatingSystemVersion="1.1.0",
        )
        stamp_originating_system(model)
        assert model.originatingSystemName == "P&ID Toolbox"
        assert model.originatingSystemVendorName == "pnb plants & bytes GmbH"
        assert model.originatingSystemVersion == "1.1.0"

    def test_never_overwrites_an_explicit_undefined(self):
        """``Undefined`` is a statement that the value is knowingly unknown."""
        model = EngineeringModel(originatingSystemName=Undefined())
        stamp_originating_system(model)
        assert isinstance(model.originatingSystemName, Undefined)

    def test_fills_only_the_missing_half(self):
        model = EngineeringModel(originatingSystemName="P&ID Toolbox")
        stamp_originating_system(model)
        assert model.originatingSystemName == "P&ID Toolbox"
        assert model.originatingSystemVendorName == PYDEXPI_VENDOR_NAME

    def test_rebranded_stamp_carries_no_powered_by_tail(self, monkeypatch, blank_model):
        """The typed DEXPI field holds the brand alone, so it stays queryable."""
        monkeypatch.setenv("PYDEXPI_SYSTEM_NAME", "ACME")
        monkeypatch.setenv("PYDEXPI_SYSTEM_VERSION", "1.4.2")

        stamp_originating_system(blank_model)
        assert blank_model.originatingSystemName == "ACME"
        assert "powered by" not in blank_model.originatingSystemName

    def test_export_datetime_is_not_stamped_by_default(self, blank_model):
        """Default output stays reproducible."""
        stamp_originating_system(blank_model)
        assert blank_model.exportDateTime is None

    def test_export_datetime_opt_in(self, monkeypatch, blank_model):
        monkeypatch.setenv("PYDEXPI_EXPORT_DATETIME", "1")
        stamp_originating_system(blank_model)
        assert isinstance(blank_model.exportDateTime, datetime)


class TestNeedsStamp:
    """Deciding whether a copy is worth making."""

    def test_blank_model_needs_a_stamp(self, blank_model):
        assert needs_stamp(blank_model) is True

    def test_fully_populated_model_does_not(self):
        model = EngineeringModel(
            originatingSystemName="a",
            originatingSystemVendorName="b",
            originatingSystemVersion="c",
        )
        assert needs_stamp(model) is False

    def test_non_engineering_model_never_does(self):
        assert needs_stamp(ConceptualModel()) is False

    def test_stamp_exported_model_returns_the_original_when_nothing_to_do(self):
        model = EngineeringModel(
            originatingSystemName="a",
            originatingSystemVendorName="b",
            originatingSystemVersion="c",
        )
        assert stamp_exported_model(model) is model

    def test_stamp_exported_model_leaves_the_caller_object_untouched(self, blank_model):
        stamped = stamp_exported_model(blank_model)
        assert stamped is not blank_model
        assert stamped.originatingSystemName == PYDEXPI_SYSTEM_NAME
        assert blank_model.originatingSystemName is None


class TestSerializedOutput:
    """What actually lands in the written DEXPI documents."""

    def test_xml_carries_the_generator_comment(self, blank_model):
        xml = DexpiXmlSerializer().export_to_string(blank_model)
        assert xml.startswith(f"<!-- {generator_comment()} -->")

    def test_xml_comment_precedes_the_model_element(self, blank_model):
        xml = DexpiXmlSerializer().export_to_string(blank_model)
        assert xml.index("<!--") < xml.index("<Model")

    def test_xml_stamps_the_originating_system(self, blank_model):
        serializer = DexpiXmlSerializer()
        reloaded = serializer.load_from_string(serializer.export_to_string(blank_model))
        assert reloaded.originatingSystemName == PYDEXPI_SYSTEM_NAME
        assert reloaded.originatingSystemVersion == get_version()

    def test_json_stamps_the_originating_system(self, blank_model):
        data = json.loads(JsonSerializer().export_to_string(blank_model))["data"]
        assert data["originatingSystemName"] == PYDEXPI_SYSTEM_NAME
        assert data["originatingSystemVendorName"] == PYDEXPI_VENDOR_NAME

    def test_serializing_does_not_mutate_the_caller_model(self, blank_model):
        DexpiXmlSerializer().export_to_string(blank_model)
        JsonSerializer().export_to_string(blank_model)
        assert blank_model.originatingSystemName is None

    def test_rebranded_xml(self, monkeypatch, blank_model):
        monkeypatch.setenv("PYDEXPI_SYSTEM_NAME", "ACME")
        monkeypatch.setenv("PYDEXPI_SYSTEM_VERSION", "1.4.2")

        serializer = DexpiXmlSerializer()
        xml = serializer.export_to_string(blank_model)
        # The free-text comment credits pyDEXPI...
        assert "powered by pyDEXPI" in xml
        # ...while the typed field names ACME alone.
        assert serializer.load_from_string(xml).originatingSystemName == "ACME"

    def test_generator_comment_is_well_formed_xml(self, monkeypatch, blank_model):
        """Comment text is partly environment-supplied, so it must be sanitized."""
        monkeypatch.setenv("PYDEXPI_SYSTEM_NAME", "Digi--Co--")
        xml = DexpiXmlSerializer().export_to_string(blank_model)
        comment = xml[: xml.index("-->") + 3]
        assert "--" not in comment[4:-3]
        # Still parses, which is the point of sanitizing.
        DexpiXmlSerializer().load_from_string(xml)

    def test_roundtrip_preserves_a_vendor_originating_system(self, loaded_example_dexpi):
        """A load/save round-trip must not launder the vendor's provenance."""
        assert loaded_example_dexpi.originatingSystemName == "P&ID Toolbox"

        serializer = DexpiXmlSerializer()
        reloaded = serializer.load_from_string(serializer.export_to_string(loaded_example_dexpi))
        assert reloaded.originatingSystemName == "P&ID Toolbox"
        assert reloaded.originatingSystemVersion == "1.1.0"

    def test_xml_schema_validation_still_passes(self, dexpi_xsd, tmp_path, loaded_example_dexpi):
        """A free-standing comment above the root must not break XSD validation."""
        serializer = DexpiXmlSerializer()
        serializer.save(loaded_example_dexpi, tmp_path, "stamped")

        written = tmp_path / "stamped.xml"
        assert written.read_text(encoding="utf-8").startswith("<!--")
        serializer.validate_xml_schema(written, dexpi_xsd)


class TestGraphExport:
    """The generator key on graph-level properties."""

    def test_graph_carries_the_generator(self, loaded_example_dexpi):
        from pydexpi.loaders.public import get_graph

        graph = get_graph(loaded_example_dexpi, graph_level="process")
        assert graph.graph["generator"] == generator_string()

    def test_generator_is_distinct_from_the_originating_system(self, loaded_example_dexpi):
        """Who wrote the file and who authored the P&ID are different questions."""
        from pydexpi.loaders.public import get_graph

        graph = get_graph(loaded_example_dexpi, graph_level="process")
        assert graph.graph["originatingSystemName"] == "P&ID Toolbox"
        assert graph.graph["generator"].startswith("pyDEXPI")


class TestExportSurfaces:
    """Attribution in the non-DEXPI output formats."""

    def test_svg_metadata_names_the_generator(self, loaded_example_dexpi):
        from pydexpi.exports.svg_export import DrawDiagram

        drawer = DrawDiagram(diagram=loaded_example_dexpi.diagram, padding=0.0)
        svg = drawer.draw_svg(return_element=False)
        assert generator_comment() in svg

    def test_svg_generator_appears_once(self, loaded_example_dexpi):
        """Only the drawing root is stamped, not every shape."""
        from pydexpi.exports.svg_export import DrawDiagram

        drawer = DrawDiagram(diagram=loaded_example_dexpi.diagram, padding=0.0)
        svg = drawer.draw_svg(return_element=False)
        assert svg.count(generator_string()) == 1

    def test_table_json_metadata_carries_the_generator(self, tmp_path, loaded_example_dexpi):
        from pydexpi.exports.table_export import export_tables

        export_tables(loaded_example_dexpi, tmp_path / "tables", formats=[".json"])
        metadata = json.loads((tmp_path / "tables.json").read_text(encoding="utf-8"))["metadata"]
        assert metadata["generator"] == generator_string()
        # The model's own provenance is still there beside it.
        assert metadata["originatingSystemName"] == "P&ID Toolbox"

    def test_workbook_description_credits_pydexpi(self, tmp_path, loaded_example_dexpi):
        from openpyxl import load_workbook

        from pydexpi.exports.table_export import export_tables

        export_tables(loaded_example_dexpi, tmp_path / "tables", formats=[".xlsx"])
        description = load_workbook(tmp_path / "tables.xlsx").properties.description
        assert f"Generated with {generator_string()}" in description
        # Distinct from the tool that authored the drawing.
        assert "Exported from P&ID Toolbox" in description

    def test_title_block_layout_is_unchanged(self):
        """Attribution must not shift the data header row that readers rely on."""
        from pydexpi.exports import table_style

        provenance = {"projectName": "a project", "originatingSystemName": "P&ID Toolbox"}
        rows = table_style.title_block_rows(provenance, "en")
        assert table_style.data_header_row(provenance, "en", styled=True) == len(rows) + 3
        assert not any("pyDEXPI" in label for label, _ in rows)


class TestPdfDocumentInfo:
    """The PDF Producer/Creator document info.

    Exercised through ``svg_to_pdf`` with a minimal SVG rather than a rendered
    P&ID: the metadata is set on the canvas factory, which does not depend on the
    drawing at all, and this keeps the test off the slow render path.
    """

    MINIMAL_SVG = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
        '<rect width="10" height="10" fill="black"/></svg>'
    )

    @pytest.fixture(autouse=True)
    def _require_pdf_deps(self):
        pytest.importorskip("svglib")
        pytest.importorskip("reportlab")

    def _document_info(self, tmp_path):
        """Return the PDF's Producer and Creator entries."""
        from pydexpi.exports.pdf_export import svg_to_pdf

        out = tmp_path / "out.pdf"
        svg_to_pdf(self.MINIMAL_SVG, out)
        raw = out.read_bytes()
        return {
            key: [
                m.group(1).decode("latin-1")
                for m in re.finditer(rb"/" + key.encode() + rb"\s*\(([^)]*)\)", raw)
            ]
            for key in ("Producer", "Creator")
        }

    def test_producer_and_creator_name_the_generator(self, tmp_path):
        info = self._document_info(tmp_path)
        assert info["Producer"] == [generator_string()]
        assert info["Creator"] == [generator_string()]

    def test_document_info_is_rebranded(self, monkeypatch, tmp_path):
        monkeypatch.setenv("PYDEXPI_SYSTEM_NAME", "ACME")
        monkeypatch.setenv("PYDEXPI_SYSTEM_VERSION", "1.4.2")
        monkeypatch.setenv("PYDEXPI_POWERED_BY", "0")

        info = self._document_info(tmp_path)
        assert info["Producer"] == ["ACME 1.4.2"]
        assert "pyDEXPI" not in info["Creator"][0]
