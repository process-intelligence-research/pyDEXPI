"""Tests for the model provenance extractor."""

from io import BytesIO

import networkx as nx
import pytest

from pydexpi.pydexpi_classes.pydexpi_classes import (
    EngineeringModel,
    MultiLanguageString,
    PlantModel,
    SingleLanguageString,
)
from pydexpi.toolkits.model_provenance import (
    flatten_multi_language_string,
    get_model_provenance,
)
from tests.conftest import on_both_reference_pids


class TestMetaDataFields:
    """Values lifted from ConceptualModel.metaData."""

    def test_project_fields(self, loaded_example_dexpi):
        """Project and sub-project identification is extracted verbatim."""
        provenance = get_model_provenance(loaded_example_dexpi)
        assert provenance["projectName"] == "a project"
        assert provenance["projectNumber"] == "P3.1415"
        assert provenance["subProjectName"] == "a sub-project"
        assert provenance["subProjectNumber"] == "P3.1415-SP2"

    def test_drawing_fields(self, loaded_example_dexpi):
        """Drawing identification and revision are extracted verbatim."""
        provenance = get_model_provenance(loaded_example_dexpi)
        assert provenance["drawingName"] == "DEXPI example PID"
        assert provenance["drawingNumber"] == "123/A93"
        assert provenance["revisionNumber"] == "R2.2"
        assert provenance["sheetNumber"] == "2a"
        assert provenance["fileName"] == "DEXPI_example_PID.xml."

    def test_integers_stay_integers(self, loaded_example_dexpi):
        """Numeric attributes keep their Python type instead of being stringified."""
        provenance = get_model_provenance(loaded_example_dexpi)
        assert provenance["totalNumberOfSheets"] == 4
        assert isinstance(provenance["totalNumberOfSheets"], int)

    def test_enum_is_flattened_to_its_value(self, loaded_example_dexpi):
        """ConfidentialityClassification is a StrEnum and must yield its value."""
        provenance = get_model_provenance(loaded_example_dexpi)
        assert provenance["confidentiality"] == "ConfidentialInformation"
        assert type(provenance["confidentiality"]) is str

    def test_multi_language_string_is_flattened(self, loaded_example_dexpi):
        """A MultiLanguageString becomes one readable string, not a JSON blob."""
        provenance = get_model_provenance(loaded_example_dexpi)
        assert provenance["drawingSubTitle"] == "DEXPI Example PID"

    def test_undefined_fields_are_omitted(self, loaded_example_dexpi):
        """The Undefined sentinel is absence, not a value."""
        provenance = get_model_provenance(loaded_example_dexpi)
        for field in ("locationName", "blockName", "blockNumber", "processCellName"):
            assert field not in provenance

    def test_uncurated_fields_are_omitted(self, loaded_example_dexpi):
        """Title-block detail deliberately left out of METADATA_FIELDS stays out."""
        provenance = get_model_provenance(loaded_example_dexpi)
        for field in ("checkerName", "designerName", "archiveNumber", "sheetFormat"):
            assert field not in provenance


class TestEngineeringModelFields:
    """Values lifted from the EngineeringModel root, which the graph walk skips."""

    def test_originating_system(self, loaded_example_dexpi):
        """Source-system attributes are extracted."""
        provenance = get_model_provenance(loaded_example_dexpi)
        assert provenance["originatingSystemName"] == "P&ID Toolbox"
        assert provenance["originatingSystemVersion"] == "1.1.0"

    @on_both_reference_pids
    def test_none_fields_are_omitted(self, loaded_example_dexpi, reference_pid):
        """DEXPI 2.0's reference P&ID has no exportDateTime, so the key must be absent. The
        2.0.1 release's states one, which is kept."""
        provenance = get_model_provenance(loaded_example_dexpi)

        assert (
            provenance.get("exportDateTime")
            == {"2.0": None, "2.0.1": "2026-09-30T09:00:00"}[reference_pid.version]
        )
        assert ("exportDateTime" in provenance) == (reference_pid.version == "2.0.1")

    def test_datetime_is_isoformatted(self, simple_dexpi_model_factory):
        """datetime is not GraphML-safe and must be rendered as an ISO string."""
        provenance = get_model_provenance(simple_dexpi_model_factory())
        assert provenance["exportDateTime"] == "1990-10-03T00:00:00"


class TestPlantHierarchy:
    """The ISA-95 fields that exist only on PlantMetaData."""

    def test_included_by_default(self, loaded_example_dexpi):
        """The plant hierarchy is the natural filter key for a shared database."""
        provenance = get_model_provenance(loaded_example_dexpi)
        assert provenance["enterpriseName"] == "Oil & Gas, Inc."
        assert provenance["siteName"] == "Dexpi City"
        assert provenance["processPlantName"] == "ABC Plant"
        assert provenance["plantAreaName"] == "Area F4"

    def test_can_be_excluded(self, loaded_example_dexpi):
        """include_plant_hierarchy=False drops them without touching the rest."""
        provenance = get_model_provenance(loaded_example_dexpi, include_plant_hierarchy=False)
        assert "siteName" not in provenance
        assert "enterpriseName" not in provenance
        assert provenance["projectName"] == "a project"


class TestGraphmlSafety:
    """Everything returned has to survive nx.write_graphml."""

    def test_all_values_are_scalars(self, loaded_example_dexpi):
        """write_graphml raises TypeError on None, dict, list and datetime."""
        provenance = get_model_provenance(loaded_example_dexpi)
        assert provenance
        assert all(isinstance(v, (str, int, float, bool)) for v in provenance.values())

    def test_no_empty_values(self, loaded_example_dexpi):
        """Absent values are omitted rather than written as empty strings."""
        provenance = get_model_provenance(loaded_example_dexpi)
        assert all(v != "" for v in provenance.values())

    @pytest.mark.parametrize("fixture_name", ["loaded_example_dexpi", "simple_dexpi_model"])
    def test_write_graphml_accepts_the_result(self, request, loaded_example_dexpi, fixture_name):
        """The end-to-end guarantee: a graph carrying this dict serialises."""
        if fixture_name == "simple_dexpi_model":
            model = request.getfixturevalue("simple_dexpi_model_factory")()
        else:
            model = loaded_example_dexpi
        graph = nx.MultiDiGraph()
        graph.graph.update(get_model_provenance(model))
        nx.write_graphml(graph, BytesIO())


class TestFlattenMultiLanguageString:
    """The single, public MultiLanguageString flattening implementation."""

    @staticmethod
    def _mls(**by_language) -> MultiLanguageString:
        return MultiLanguageString(
            singleLanguageStrings=[
                SingleLanguageString(value=value, language=language)
                for language, value in by_language.items()
            ]
        )

    def test_picks_preferred_language(self):
        value = self._mls(en="pump", de="Pumpe")
        assert flatten_multi_language_string(value, "de") == "Pumpe"

    def test_defaults_to_english(self):
        assert flatten_multi_language_string(self._mls(de="Pumpe", en="pump")) == "pump"

    def test_region_tag_matches_primary_subtag(self):
        value = self._mls(**{"en-US": "color", "de": "Farbe"})
        assert flatten_multi_language_string(value, "en") == "color"

    def test_falls_back_to_english_then_first(self):
        assert flatten_multi_language_string(self._mls(de="Pumpe", en="pump"), "zh") == "pump"
        assert flatten_multi_language_string(self._mls(de="Pumpe"), "zh") == "Pumpe"

    def test_empty_returns_none(self):
        assert flatten_multi_language_string(MultiLanguageString()) is None

    def test_provenance_respects_preferred_language(self, loaded_example_dexpi):
        """preferred_language reaches the MultiLanguageString title-block fields."""
        metadata = loaded_example_dexpi.conceptualModel.metaData
        metadata.drawingSubTitle = self._mls(en="Example PID", de="Beispiel-RI-Fließbild")
        provenance = get_model_provenance(loaded_example_dexpi, preferred_language="de")
        assert provenance["drawingSubTitle"] == "Beispiel-RI-Fließbild"


class TestMissingMetaData:
    """Models that carry no provenance at all."""

    def test_no_conceptual_model(self):
        """An empty EngineeringModel yields an empty dict, not an error."""
        assert get_model_provenance(EngineeringModel()) == {}

    def test_no_metadata(self):
        """A conceptual model without metaData yields an empty dict."""
        assert get_model_provenance(EngineeringModel(conceptualModel=PlantModel())) == {}

    def test_empty_metadata_still_yields_root_fields(self, simple_dexpi_model_factory):
        """simple_plant_model_factory builds a bare MetaData(); the root still counts."""
        provenance = get_model_provenance(simple_dexpi_model_factory())
        assert provenance["originatingSystemName"] == "The System Name"
        assert "projectName" not in provenance
