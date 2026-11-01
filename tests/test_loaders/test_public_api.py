"""Tests for the public loading API (pydexpi.loaders.public)."""

from collections import Counter
from collections.abc import Callable
from pathlib import Path

import networkx as nx
import pytest

from pydexpi.loaders.compat import ConversionRefusedError
from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.public import (
    GraphSet,
    _detect_xml_dialect,
    _has_plant_information_tag,
    get_graph,
    get_graphs,
    load_json_bytes,
    load_json_file,
    load_json_string,
    load_json_with_report,
    load_model,
    load_xml_bytes,
    load_xml_file,
    load_xml_string,
    load_xml_with_report,
)
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel

# ---------------------------------------------------------------------------
# XML loaders
# ---------------------------------------------------------------------------


class TestLoadXmlFile:
    """Tests for load_xml_file."""

    def test_load_existing_file(self, tmp_path: Path, simple_dexpi_model_factory: Callable):
        """Round-trip: export XML to a file then reload via load_xml_file."""
        model = simple_dexpi_model_factory()
        serializer = DexpiXmlSerializer()
        xml_path = tmp_path / "model.xml"
        serializer.save(model, tmp_path, "model.xml")

        loaded = load_xml_file(xml_path)

        assert isinstance(loaded, EngineeringModel)
        assert loaded.originatingSystemName == model.originatingSystemName

    def test_load_with_str_path(self, tmp_path: Path, simple_dexpi_model_factory: Callable):
        """Accept a plain str path."""
        model = simple_dexpi_model_factory()
        DexpiXmlSerializer().save(model, tmp_path, "model.xml")

        loaded = load_xml_file(str(tmp_path / "model.xml"))

        assert isinstance(loaded, EngineeringModel)

    def test_file_not_found(self):
        """Raise FileNotFoundError for a missing file."""
        with pytest.raises(FileNotFoundError):
            load_xml_file("/nonexistent/path/file.xml")

    def test_load_example_file(self, reference_pid_xml):
        """Load the bundled example XML."""
        loaded = load_xml_file(reference_pid_xml)

        assert isinstance(loaded, EngineeringModel)


class TestLoadXmlString:
    """Tests for load_xml_string."""

    def test_round_trip(self, simple_dexpi_model_factory: Callable):
        """Export to XML bytes, decode to str, reload via load_xml_string."""
        model = simple_dexpi_model_factory()
        xml_string = DexpiXmlSerializer().export_to_bytes(model).decode("utf-8")

        loaded = load_xml_string(xml_string)

        assert isinstance(loaded, EngineeringModel)
        assert loaded.originatingSystemName == model.originatingSystemName


class TestLoadXmlBytes:
    """Tests for load_xml_bytes."""

    def test_round_trip(self, simple_dexpi_model_factory: Callable):
        """Export to XML bytes, reload via load_xml_bytes."""
        model = simple_dexpi_model_factory()
        xml_bytes = DexpiXmlSerializer().export_to_bytes(model)

        loaded = load_xml_bytes(xml_bytes)

        assert isinstance(loaded, EngineeringModel)
        assert loaded.originatingSystemName == model.originatingSystemName


# ---------------------------------------------------------------------------
# Proteus format detection
# ---------------------------------------------------------------------------


class TestLoadXmlWithReport:
    """load_xml_with_report routes like the other XML loaders but keeps the registry's entries."""

    def test_clean_document_reports_nothing(self, reference_pid_xml):
        report = load_xml_with_report(reference_pid_xml.read_bytes())
        assert isinstance(report.model, EngineeringModel)
        assert report.errors == ()

    def test_same_model_as_the_plain_loader(self, reference_pid_xml):
        report = load_xml_with_report(reference_pid_xml.read_text(encoding="utf-8"))
        plain = load_xml_file(reference_pid_xml)
        assert len(report.model.conceptualModel.taggedPlantItems) == len(
            plain.conceptualModel.taggedPlantItems
        )

    def test_process_file_losses_are_reported(self, data_dir):
        """A process export omitting Identifier loses objects under strict=True -- visibly."""
        path = next((data_dir / "dexpi_process_examples").rglob("CO2TerminalExample.xml"))
        strict = load_xml_with_report(path.read_bytes())
        lenient = load_xml_with_report(path.read_bytes(), strict=False)
        assert Counter(e.level for e in strict.errors)["error"] > 0
        assert len(lenient.errors) < len(strict.errors)

    def test_a_refused_conversion_raises_its_reason(self, data_dir):
        """Strict loading refuses a DEXPI 2.0 file 2.0.1 cannot hold whole, and says why.

        Tennessee Eastman has ten Compositions no MaterialStateType claims; DEXPI 2.0.1 has no
        owner for them. There is no model to report on, so the reason is the exception -- the
        one the serializer's CRITICAL registry entry carries, listing every orphan.
        """
        path = next((data_dir / "dexpi_process_examples").rglob("TennesseeEastman*.xml"))
        with pytest.raises(ConversionRefusedError, match="strict=False") as refused:
            load_xml_with_report(path.read_bytes())
        assert refused.value.object_ids == [f"Composition{n}" for n in range(2, 12)]
        assert isinstance(refused.value, ValueError)

        lenient = load_xml_with_report(path.read_bytes(), strict=False)
        dropped = [e for e in lenient.errors if e.content is not None]
        assert [e.object_id for e in dropped] == refused.value.object_ids

    def test_proteus_registry_is_normalised_to_entries(self, training_test_cases_dir):
        """The Proteus serializer hands back an ErrorRegistry; the report holds its entries."""
        path = next(training_test_cases_dir.glob("*.xml"))
        report = load_xml_with_report(path.read_bytes())
        assert isinstance(report.errors, tuple)
        assert all(hasattr(entry, "level") for entry in report.errors)


class TestHasPlantInformationTag:
    """Tests for _has_plant_information_tag helper function."""

    def test_detects_proteus_format_string(self):
        """Detect PlantInformation tag in Proteus XML string."""
        xml_proteus = """<?xml version='1.0' encoding='UTF-8'?>
<PlantModel>
  <PlantInformation Application="Test" />
  <Equipment ID="E-001" />
</PlantModel>"""
        assert _has_plant_information_tag(xml_proteus) is True

    def test_detects_proteus_format_bytes(self):
        """Detect PlantInformation tag in Proteus XML bytes."""
        xml_proteus = b"""<?xml version='1.0' encoding='UTF-8'?>
<PlantModel>
  <PlantInformation Application="Test" />
</PlantModel>"""
        assert _has_plant_information_tag(xml_proteus) is True

    def test_no_plant_information_string(self):
        """Return False when PlantInformation tag absent."""
        xml_standard = """<?xml version='1.0' encoding='UTF-8'?>
<PlantModel>
  <Equipment ID="E-001" />
</PlantModel>"""
        assert _has_plant_information_tag(xml_standard) is False

    def test_no_plant_information_bytes(self):
        """Return False when PlantInformation tag absent (bytes)."""
        xml_standard = b"""<?xml version='1.0' encoding='UTF-8'?>
<PlantModel>
  <Equipment ID="E-001" />
</PlantModel>"""
        assert _has_plant_information_tag(xml_standard) is False

    def test_wrong_root_element(self):
        """Return False when root is not PlantModel."""
        xml_other = """<?xml version='1.0' encoding='UTF-8'?>
<OtherRoot>
  <PlantInformation Application="Test" />
</OtherRoot>"""
        assert _has_plant_information_tag(xml_other) is False

    def test_invalid_xml(self):
        """Return False for invalid XML."""
        assert _has_plant_information_tag("not valid xml <<>>") is False
        assert _has_plant_information_tag(b"not valid xml <<>>") is False


class TestProteusFormatRouting:
    """Tests for automatic routing to ProteusSerializer when PlantInformation detected."""

    def test_load_proteus_xml_file(self, training_test_cases_dir):
        """Load Proteus format file via load_xml_file routes to ProteusSerializer."""
        # Use actual Proteus example file
        loaded = load_xml_file(training_test_cases_dir / "C01V04-VER.EX01.xml")

        assert isinstance(loaded, EngineeringModel)
        # Verify it loaded successfully with Proteus format
        assert loaded.id is not None

    def test_strict_is_accepted_but_inert_on_the_proteus_path(self, training_test_cases_dir):
        """`strict` is a DEXPI XML setting; Proteus input has no equivalent.

        Routing is decided by content, so a caller passing `strict=False` for a directory of
        mixed files still gets Proteus files loaded -- just without the strictness control, which
        `ProteusSerializer` does not have. Pinning it here keeps the documented contract honest:
        the argument is ignored on this path rather than raising or changing the result.
        """
        proteus = training_test_cases_dir / "C01V04-VER.EX01.xml"
        strict = load_xml_file(proteus, strict=True)
        lenient = load_xml_file(proteus, strict=False)

        assert isinstance(strict, EngineeringModel)
        assert isinstance(lenient, EngineeringModel)
        assert type(strict.conceptualModel) is type(lenient.conceptualModel)

    def test_load_proteus_xml_string(self, training_test_cases_dir):
        """Load Proteus format string routes to ProteusSerializer."""
        # Read Proteus example file
        xml_string = (training_test_cases_dir / "C01V04-VER.EX01.xml").read_text(encoding="utf-8")

        loaded = load_xml_string(xml_string)

        assert isinstance(loaded, EngineeringModel)
        assert loaded.id is not None

    def test_load_proteus_xml_bytes(self, training_test_cases_dir):
        """Load Proteus format bytes routes to ProteusSerializer."""
        # Read Proteus example file
        xml_bytes = (training_test_cases_dir / "C01V04-VER.EX01.xml").read_bytes()

        loaded = load_xml_bytes(xml_bytes)

        assert isinstance(loaded, EngineeringModel)
        assert loaded.id is not None

    def test_load_standard_xml_routes_to_standard_loader(
        self, tmp_path: Path, simple_dexpi_model_factory: Callable
    ):
        """Load standard DEXPI XML routes to DexpiXmlSerializer."""
        # Create standard DEXPI XML without PlantInformation
        model = simple_dexpi_model_factory()
        serializer = DexpiXmlSerializer()
        xml_path = tmp_path / "standard.xml"
        serializer.save(model, tmp_path, "standard.xml")

        # Verify no PlantInformation tag
        xml_content = xml_path.read_text(encoding="utf-8")
        assert "PlantInformation" not in xml_content

        # Load should route to standard serializer
        loaded = load_xml_file(xml_path)

        assert isinstance(loaded, EngineeringModel)
        assert loaded.originatingSystemName == model.originatingSystemName


class TestDetectXmlDialect:
    """Tests for _detect_xml_dialect, which picks the serializer for XML content."""

    @staticmethod
    def _proteus(plant_information_attributes: str) -> str:
        return f"""<?xml version='1.0' encoding='UTF-8'?>
<PlantModel>
  <PlantInformation {plant_information_attributes} />
</PlantModel>"""

    def test_plantengineer_string(self):
        xml = self._proteus('OriginatingSystem="PlantEngineer"')
        assert _detect_xml_dialect(xml) == "plantengineer"

    def test_plantengineer_bytes(self):
        xml = self._proteus('OriginatingSystem="PlantEngineer"').encode("utf-8")
        assert _detect_xml_dialect(xml) == "plantengineer"

    def test_other_originating_system_is_plain_proteus(self):
        assert _detect_xml_dialect(self._proteus('OriginatingSystem="Comos"')) == "proteus"

    def test_absent_originating_system_is_plain_proteus(self):
        assert _detect_xml_dialect(self._proteus('Application="Test"')) == "proteus"

    def test_plantengineer_is_still_proteus(self):
        """A PlantEngineer export is a Proteus document; the older helper keeps saying so."""
        assert _has_plant_information_tag(self._proteus('OriginatingSystem="PlantEngineer"'))

    def test_dexpi_and_invalid_xml(self):
        assert _detect_xml_dialect("<PlantModel><Equipment ID='E-001'/></PlantModel>") == "dexpi"
        assert _detect_xml_dialect("not valid xml <<>>") == "dexpi"


class TestPlantEngineerRouting:
    """PlantEngineer exports reach PlantEngineerProteusSerializer through every XML loader.

    Told apart structurally: PlantEngineer calls a reducer ``Pipe reducer``, which only the
    dialect's alias table turns into a ``PipeReducer``; the stock parser falls back to a generic
    ``PipingComponent``. ``pump_example.xml`` carries two.
    """

    EXPECTED_PIPE_REDUCERS = 2

    @pytest.fixture
    def plantengineer_xml(self, data_dir: Path) -> Path:
        return data_dir / "exports" / "xvisual" / "pump_example.xml"

    @staticmethod
    def _pipe_reducers(model: EngineeringModel) -> int:
        return Counter(
            type(item).__name__
            for system in model.conceptualModel.pipingNetworkSystems
            for segment in system.segments
            for item in segment.items
        )["PipeReducer"]

    def test_load_xml_file(self, plantengineer_xml: Path):
        model = load_xml_file(plantengineer_xml)
        assert self._pipe_reducers(model) == self.EXPECTED_PIPE_REDUCERS

    def test_load_xml_string(self, plantengineer_xml: Path):
        model = load_xml_string(plantengineer_xml.read_text(encoding="utf-8"))
        assert self._pipe_reducers(model) == self.EXPECTED_PIPE_REDUCERS

    def test_load_xml_bytes(self, plantengineer_xml: Path):
        model = load_xml_bytes(plantengineer_xml.read_bytes())
        assert self._pipe_reducers(model) == self.EXPECTED_PIPE_REDUCERS


# ---------------------------------------------------------------------------
# JSON loaders
# ---------------------------------------------------------------------------


class TestLoadJsonFile:
    """Tests for load_json_file."""

    def test_load_existing_file(self, tmp_path: Path, simple_dexpi_model_factory: Callable):
        """Round-trip: export JSON to a file then reload via load_json_file."""
        model = simple_dexpi_model_factory()
        serializer = JsonSerializer()
        serializer.save(model, tmp_path, "model.json")

        loaded = load_json_file(tmp_path / "model.json")

        assert isinstance(loaded, EngineeringModel)

    def test_load_with_str_path(self, tmp_path: Path, simple_dexpi_model_factory: Callable):
        """Accept a plain str path."""
        model = simple_dexpi_model_factory()
        JsonSerializer().save(model, tmp_path, "model.json")

        loaded = load_json_file(str(tmp_path / "model.json"))

        assert isinstance(loaded, EngineeringModel)

    def test_file_not_found(self):
        """Raise FileNotFoundError for a missing file."""
        with pytest.raises(FileNotFoundError):
            load_json_file("/nonexistent/path/file.json")


class TestLoadJsonString:
    """Tests for load_json_string."""

    def test_round_trip(self, simple_dexpi_model_factory: Callable):
        """Export to JSON string, reload via load_json_string."""
        model = simple_dexpi_model_factory()
        json_bytes = JsonSerializer().export_to_bytes(model)
        json_text = json_bytes.decode("utf-8")

        loaded = load_json_string(json_text)

        assert isinstance(loaded, EngineeringModel)


class TestLoadJsonBytes:
    """Tests for load_json_bytes."""

    def test_round_trip(self, simple_dexpi_model_factory: Callable):
        """Export to JSON bytes, reload via load_json_bytes."""
        model = simple_dexpi_model_factory()
        json_bytes = JsonSerializer().export_to_bytes(model)

        loaded = load_json_bytes(json_bytes)

        assert isinstance(loaded, EngineeringModel)


@pytest.fixture(scope="module")
def lenient_process_json(data_dir, tmp_path_factory) -> tuple[int, Path]:
    """The CO2 terminal loaded with ``strict=False``, saved as JSON; and its object count.

    JSON keeps the omitted ``Identifier`` omitted, so reading the file back is the same choice
    between dropping and keeping those objects as reading the original XML.
    """
    from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

    model = load_xml_file(
        data_dir
        / "dexpi_process_examples"
        / "CO2 sequestration plant - Oslo"
        / "CO2TerminalExample-corrected.xml",
        strict=False,
    )
    directory = tmp_path_factory.mktemp("lenient")
    JsonSerializer().save(model, directory, "co2.json")
    return len(get_all_instances_in_model(model)), directory / "co2.json"


def _object_count(model: EngineeringModel) -> int:
    from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

    return len(get_all_instances_in_model(model))


class TestLenientJson:
    """``strict`` reaches the JSON loaders, as it reaches the XML ones."""

    def test_the_fixture_is_the_whole_model(self, lenient_process_json):
        # 984 before the 2.0.1 classes, 983 on them without the 2.0 conversion. The conversion
        # moves the file's MaterialStateType out of the model-level container 2.0.1 removed into
        # its MaterialState's State, and the Composition it nests and that Composition's
        # MoleFractions value, both lost under 2.0 to B3/B4, load as 2.0.1 forms: 984 + 2.
        assert lenient_process_json[0] == 986

    def test_a_strict_reload_drops_most_of_it(self, lenient_process_json):
        _, path = lenient_process_json
        assert _object_count(load_json_file(path)) == 152

    @pytest.mark.parametrize(
        "load",
        [
            lambda path: load_json_file(path, strict=False),
            lambda path: load_json_string(path.read_text(encoding="utf-8"), strict=False),
            lambda path: load_json_bytes(path.read_bytes(), strict=False),
            lambda path: load_model(path, format="json", strict=False),
            lambda path: load_model(
                path.read_bytes(), format="json", source_type="bytes", strict=False
            ),
            lambda path: JsonSerializer(strict=False).load(path.parent, path.name),
            lambda path: (
                load_json_with_report(path.read_text(encoding="utf-8"), strict=False).model
            ),
            lambda path: load_json_with_report(path.read_bytes(), strict=False).model,
        ],
        ids=[
            "file",
            "string",
            "bytes",
            "load_model",
            "load_model-bytes",
            "serializer",
            "report-string",
            "report-bytes",
        ],
    )
    def test_a_lenient_reload_keeps_every_object(self, lenient_process_json, load):
        count, path = lenient_process_json
        assert _object_count(load(path)) == count

    def test_the_report_keeps_what_the_plain_loaders_discard(self, lenient_process_json):
        """load_json_with_report returns the registry the plain JSON loaders throw away."""
        _, path = lenient_process_json
        serializer = JsonSerializer(strict=False)
        serializer.load(path.parent, path.name)
        expected = serializer.get_loading_errors()

        report = load_json_with_report(path.read_bytes(), strict=False)

        assert expected, "a lenient reload of an Identifier-less model records the omissions"
        assert [(e.level, e.message) for e in report.errors] == [
            (e.level, e.message) for e in expected
        ]
        assert len(load_json_with_report(path.read_bytes()).errors) > len(report.errors)

    def test_load_model_passes_strict_to_xml_too(self, data_dir):
        path = next((data_dir / "dexpi_process_examples").rglob("CO2TerminalExample.xml"))
        assert _object_count(load_model(path, format="xml", strict=False)) == _object_count(
            load_xml_file(path, strict=False)
        )
        assert _object_count(load_model(path, format="xml")) < _object_count(
            load_model(path, format="xml", strict=False)
        )


# ---------------------------------------------------------------------------
# Critical load failure
# ---------------------------------------------------------------------------


class TestCriticalLoadFailure:
    """The tree-reference serializers return ``None`` when a load fails critically.

    The public loaders promise an ``EngineeringModel``, so that ``None`` has to
    surface as an error rather than be handed to the caller. It is produced here
    by patching the serializer, because the failure it stands for is an internal
    one -- malformed input raises from the parser well before this point.
    """

    def test_xml_string(self, monkeypatch: pytest.MonkeyPatch):
        """A critical XML load failure raises ValueError, not a NoneType surprise."""
        monkeypatch.setattr(DexpiXmlSerializer, "load_from_string", lambda self, data: None)

        with pytest.raises(ValueError, match="Loading failed"):
            load_xml_string("<XmlWhoseContentDoesNotMatter/>")

    def test_json_string(self, monkeypatch: pytest.MonkeyPatch):
        """A critical JSON load failure raises ValueError, not a NoneType surprise."""
        monkeypatch.setattr(JsonSerializer, "load_from_string", lambda self, data: None)

        with pytest.raises(ValueError, match="Loading failed"):
            load_json_string("{}")

    def test_json_with_report(self, monkeypatch: pytest.MonkeyPatch):
        """The report variant fails the same way rather than reporting a ``None`` model."""
        monkeypatch.setattr(JsonSerializer, "load_from_string", lambda self, data: None)

        with pytest.raises(ValueError, match="Loading failed"):
            load_json_with_report("{}")


# ---------------------------------------------------------------------------
# Convenience loader (load_model)
# ---------------------------------------------------------------------------


class TestLoadModel:
    """Tests for the load_model convenience facade."""

    def test_xml_file(self, tmp_path: Path, simple_dexpi_model_factory: Callable):
        model = simple_dexpi_model_factory()
        DexpiXmlSerializer().save(model, tmp_path, "model.xml")

        loaded = load_model(tmp_path / "model.xml", format="xml", source_type="file")

        assert isinstance(loaded, EngineeringModel)
        assert loaded.originatingSystemName == model.originatingSystemName

    def test_xml_string(self, simple_dexpi_model_factory: Callable):
        model = simple_dexpi_model_factory()
        xml_text = DexpiXmlSerializer().export_to_bytes(model).decode("utf-8")

        loaded = load_model(xml_text, format="xml", source_type="string")

        assert isinstance(loaded, EngineeringModel)

    def test_xml_bytes(self, simple_dexpi_model_factory: Callable):
        model = simple_dexpi_model_factory()
        xml_bytes = DexpiXmlSerializer().export_to_bytes(model)

        loaded = load_model(xml_bytes, format="xml", source_type="bytes")

        assert isinstance(loaded, EngineeringModel)

    def test_json_file(self, tmp_path: Path, simple_dexpi_model_factory: Callable):
        model = simple_dexpi_model_factory()
        JsonSerializer().save(model, tmp_path, "model.json")

        loaded = load_model(tmp_path / "model.json", format="json", source_type="file")

        assert isinstance(loaded, EngineeringModel)

    def test_json_string(self, simple_dexpi_model_factory: Callable):
        model = simple_dexpi_model_factory()
        json_text = JsonSerializer().export_to_bytes(model).decode("utf-8")

        loaded = load_model(json_text, format="json", source_type="string")

        assert isinstance(loaded, EngineeringModel)

    def test_json_bytes(self, simple_dexpi_model_factory: Callable):
        model = simple_dexpi_model_factory()
        json_bytes = JsonSerializer().export_to_bytes(model)

        loaded = load_model(json_bytes, format="json", source_type="bytes")

        assert isinstance(loaded, EngineeringModel)

    def test_default_source_type_is_file(
        self, tmp_path: Path, simple_dexpi_model_factory: Callable
    ):
        """source_type defaults to 'file'."""
        model = simple_dexpi_model_factory()
        DexpiXmlSerializer().save(model, tmp_path, "model.xml")

        loaded = load_model(tmp_path / "model.xml", format="xml")

        assert isinstance(loaded, EngineeringModel)

    def test_invalid_format(self):
        with pytest.raises(ValueError, match="Unsupported format"):
            load_model("anything", format="yaml", source_type="string")

    def test_type_mismatch_bytes_as_string(self):
        with pytest.raises(TypeError, match="source_type='string'"):
            load_model(b"<xml/>", format="xml", source_type="string")

    def test_type_mismatch_string_as_bytes(self):
        with pytest.raises(TypeError, match="source_type='bytes'"):
            load_model("<xml/>", format="xml", source_type="bytes")


# ---------------------------------------------------------------------------
# State isolation – repeated loads must not leak state
# ---------------------------------------------------------------------------


class TestNoStateLeakage:
    """Verify that repeated loads use fresh serializer instances."""

    def test_xml_repeated_loads_no_state_leakage(self, simple_dexpi_model_factory: Callable):
        """Two consecutive XML loads must be independent (no shared error registry)."""
        model = simple_dexpi_model_factory()
        xml_bytes = DexpiXmlSerializer().export_to_bytes(model)
        xml_text = xml_bytes.decode("utf-8")

        model_a = load_xml_string(xml_text)
        model_b = load_xml_string(xml_text)

        # Both should succeed and produce equivalent, independent objects.
        assert isinstance(model_a, EngineeringModel)
        assert isinstance(model_b, EngineeringModel)
        assert model_a is not model_b

    def test_xml_bytes_repeated_loads(self, simple_dexpi_model_factory: Callable):
        """Repeated load_xml_bytes calls produce independent models."""
        model = simple_dexpi_model_factory()
        xml_bytes = DexpiXmlSerializer().export_to_bytes(model)

        model_a = load_xml_bytes(xml_bytes)
        model_b = load_xml_bytes(xml_bytes)

        assert isinstance(model_a, EngineeringModel)
        assert isinstance(model_b, EngineeringModel)
        assert model_a is not model_b

    def test_xml_file_repeated_loads(self, tmp_path: Path, simple_dexpi_model_factory: Callable):
        """Repeated load_xml_file calls produce independent models."""
        model = simple_dexpi_model_factory()
        DexpiXmlSerializer().save(model, tmp_path, "model.xml")
        xml_path = tmp_path / "model.xml"

        model_a = load_xml_file(xml_path)
        model_b = load_xml_file(xml_path)

        assert isinstance(model_a, EngineeringModel)
        assert isinstance(model_b, EngineeringModel)
        assert model_a is not model_b

    def test_json_repeated_loads_no_state_leakage(self, simple_dexpi_model_factory: Callable):
        """Two consecutive JSON loads must be independent (no shared object registry)."""
        model = simple_dexpi_model_factory()
        json_text = JsonSerializer().export_to_bytes(model).decode("utf-8")

        model_a = load_json_string(json_text)
        model_b = load_json_string(json_text)

        assert isinstance(model_a, EngineeringModel)
        assert isinstance(model_b, EngineeringModel)
        assert model_a is not model_b

    def test_json_bytes_repeated_loads(self, simple_dexpi_model_factory: Callable):
        """Repeated load_json_bytes calls produce independent models."""
        model = simple_dexpi_model_factory()
        json_bytes = JsonSerializer().export_to_bytes(model)

        model_a = load_json_bytes(json_bytes)
        model_b = load_json_bytes(json_bytes)

        assert isinstance(model_a, EngineeringModel)
        assert isinstance(model_b, EngineeringModel)
        assert model_a is not model_b

    def test_json_file_repeated_loads(self, tmp_path: Path, simple_dexpi_model_factory: Callable):
        """Repeated load_json_file calls produce independent models."""
        model = simple_dexpi_model_factory()
        JsonSerializer().save(model, tmp_path, "model.json")
        json_path = tmp_path / "model.json"

        model_a = load_json_file(json_path)
        model_b = load_json_file(json_path)

        assert isinstance(model_a, EngineeringModel)
        assert isinstance(model_b, EngineeringModel)
        assert model_a is not model_b

    def test_load_model_xml_repeated(self, simple_dexpi_model_factory: Callable):
        """load_model with XML format does not leak state across calls."""
        model = simple_dexpi_model_factory()
        xml_text = DexpiXmlSerializer().export_to_bytes(model).decode("utf-8")

        model_a = load_model(xml_text, format="xml", source_type="string")
        model_b = load_model(xml_text, format="xml", source_type="string")

        assert isinstance(model_a, EngineeringModel)
        assert isinstance(model_b, EngineeringModel)
        assert model_a is not model_b

    def test_load_model_json_repeated(self, simple_dexpi_model_factory: Callable):
        """load_model with JSON format does not leak state across calls."""
        model = simple_dexpi_model_factory()
        json_text = JsonSerializer().export_to_bytes(model).decode("utf-8")

        model_a = load_model(json_text, format="json", source_type="string")
        model_b = load_model(json_text, format="json", source_type="string")

        assert isinstance(model_a, EngineeringModel)
        assert isinstance(model_b, EngineeringModel)
        assert model_a is not model_b


# ---------------------------------------------------------------------------
# Top-level import
# ---------------------------------------------------------------------------


class TestTopLevelImport:
    """Verify that the public API is accessible from the pydexpi package."""

    def test_imports_from_pydexpi(self):
        import pydexpi

        assert hasattr(pydexpi, "load_xml_file")
        assert hasattr(pydexpi, "load_xml_string")
        assert hasattr(pydexpi, "load_xml_bytes")
        assert hasattr(pydexpi, "load_json_file")
        assert hasattr(pydexpi, "load_json_string")
        assert hasattr(pydexpi, "load_json_bytes")
        assert hasattr(pydexpi, "load_model")

    def test_imports_from_loaders(self):
        from pydexpi.loaders import (
            load_json_bytes,
            load_json_file,
            load_json_string,
            load_model,
            load_xml_bytes,
            load_xml_file,
            load_xml_string,
        )

        assert callable(load_xml_file)
        assert callable(load_xml_string)
        assert callable(load_xml_bytes)
        assert callable(load_json_file)
        assert callable(load_json_string)
        assert callable(load_json_bytes)
        assert callable(load_model)


# ---------------------------------------------------------------------------
# Graph building — get_graph
# ---------------------------------------------------------------------------

# Baseline counts from test_graph_loader.py build_complete_graph test.
_COMPLETE_NODES = 212
_COMPLETE_EDGES = 419


@pytest.fixture(scope="module")
def reference_model(reference_pid_xml) -> EngineeringModel:
    """Load the bundled reference PID once for the whole module."""
    return load_xml_file(reference_pid_xml)


class TestGetGraph:
    """Tests for the get_graph public convenience function."""

    def test_returns_multidigraph(self, reference_model: EngineeringModel):
        """get_graph returns a nx.MultiDiGraph."""
        g = get_graph(reference_model)

        assert isinstance(g, nx.MultiDiGraph)

    def test_complete_level_node_count(self, reference_model: EngineeringModel):
        """Complete graph has expected node/edge counts (mirrors build_complete_graph baseline)."""
        g = get_graph(reference_model, graph_level="complete")

        assert g.number_of_nodes() == _COMPLETE_NODES
        assert g.number_of_edges() == _COMPLETE_EDGES

    def test_process_level_fewer_nodes_than_complete(self, reference_model: EngineeringModel):
        """Process graph is a subset of the complete graph."""
        complete = get_graph(reference_model, graph_level="complete")
        process = get_graph(reference_model, graph_level="process")

        assert process.number_of_nodes() < complete.number_of_nodes()

    def test_conceptual_level_fewer_nodes_than_process(self, reference_model: EngineeringModel):
        """Conceptual graph is a subset of the process graph."""
        process = get_graph(reference_model, graph_level="process")
        conceptual = get_graph(reference_model, graph_level="conceptual")

        assert conceptual.number_of_nodes() < process.number_of_nodes()

    def test_embed_shape_usage_adds_position_attrs(self, reference_model: EngineeringModel):
        """Nodes that have graphical data gain 'x' and 'y' attributes when embed_shape_usage=True."""
        g_plain = get_graph(reference_model, graph_level="complete")
        g_pos = get_graph(reference_model, graph_level="complete", embed_shape_usage=True)

        nodes_with_pos = [n for n, d in g_pos.nodes(data=True) if "x" in d and "y" in d]
        nodes_without_pos = [n for n, d in g_plain.nodes(data=True) if "x" in d and "y" in d]
        assert len(nodes_with_pos) > len(nodes_without_pos)

    def test_invalid_graph_level_raises_value_error(self, reference_model: EngineeringModel):
        """An unrecognised graph_level raises ValueError."""
        with pytest.raises(ValueError, match="Invalid graph_level"):
            get_graph(reference_model, graph_level="nonexistent")  # type: ignore[arg-type]

    def test_repeated_calls_are_independent(self, reference_model: EngineeringModel):
        """Two get_graph calls return independent graph objects."""
        g1 = get_graph(reference_model)
        g2 = get_graph(reference_model)

        assert g1 is not g2

    def test_default_graph_level_is_complete(self, reference_model: EngineeringModel):
        """Default graph_level='complete' is applied when omitted."""
        default = get_graph(reference_model)
        explicit = get_graph(reference_model, graph_level="complete")

        assert default.number_of_nodes() == explicit.number_of_nodes()
        assert default.number_of_edges() == explicit.number_of_edges()

    @pytest.mark.parametrize("level", ["complete", "process", "conceptual"])
    def test_graph_level_is_recorded(self, reference_model: EngineeringModel, level: str):
        """The level is on the graph and on every node and edge."""
        graph = get_graph(reference_model, graph_level=level)  # type: ignore[arg-type]

        assert graph.graph["graph_level"] == level
        assert all(d["graph_level"] == level for _, d in graph.nodes(data=True))
        assert all(d["graph_level"] == level for _, _, d in graph.edges(data=True))

    def test_provenance_is_recorded(self, reference_model: EngineeringModel):
        """Model provenance travels on graph.graph, where MetaData nodes cannot."""
        graph = get_graph(reference_model, graph_level="process")

        assert graph.graph["projectName"] == "a project"
        assert graph.graph["drawingNumber"] == "123/A93"
        assert graph.graph["siteName"] == "Dexpi City"

    def test_stamp_graph_level_can_be_disabled(self, reference_model: EngineeringModel):
        """stamp_graph_level=False omits the level but keeps the provenance."""
        graph = get_graph(reference_model, graph_level="process", stamp_graph_level=False)

        assert "graph_level" not in graph.graph
        assert all("graph_level" not in d for _, d in graph.nodes(data=True))
        assert all("graph_level" not in d for _, _, d in graph.edges(data=True))
        assert graph.graph["projectName"] == "a project"


# ---------------------------------------------------------------------------
# Graph building — get_graphs
# ---------------------------------------------------------------------------


class TestGetGraphs:
    """Tests for the get_graphs public convenience function."""

    def test_returns_graph_set(self, reference_model: EngineeringModel):
        """get_graphs returns a GraphSet instance."""
        gs = get_graphs(reference_model)

        assert isinstance(gs, GraphSet)

    def test_all_fields_are_multidigraph(self, reference_model: EngineeringModel):
        """All three GraphSet fields are nx.MultiDiGraph instances."""
        gs = get_graphs(reference_model)

        assert isinstance(gs.complete, nx.MultiDiGraph)
        assert isinstance(gs.process, nx.MultiDiGraph)
        assert isinstance(gs.conceptual, nx.MultiDiGraph)

    def test_graphs_are_independent_objects(self, reference_model: EngineeringModel):
        """Modifying one graph in the GraphSet does not affect the others."""
        gs = get_graphs(reference_model)

        original_complete_nodes = gs.complete.number_of_nodes()
        gs.process.clear()

        assert gs.complete.number_of_nodes() == original_complete_nodes
        assert gs.conceptual.number_of_nodes() > 0

    def test_node_counts_match_get_graph(self, reference_model: EngineeringModel):
        """GraphSet counts match individual get_graph calls for each level."""
        gs = get_graphs(reference_model)

        for level in ("complete", "process", "conceptual"):
            expected = get_graph(reference_model, graph_level=level).number_of_nodes()  # type: ignore[arg-type]
            actual = getattr(gs, level).number_of_nodes()
            assert actual == expected, f"{level}: expected {expected} nodes, got {actual}"

    def test_each_graph_records_its_own_level(self, reference_model: EngineeringModel):
        """The three graphs share provenance but carry different levels."""
        gs = get_graphs(reference_model)

        for level in ("complete", "process", "conceptual"):
            graph = getattr(gs, level)
            assert graph.graph["graph_level"] == level
            assert all(d["graph_level"] == level for _, d in graph.nodes(data=True))
            assert graph.graph["projectName"] == "a project"

    def test_graph_attribute_dicts_are_independent(self, reference_model: EngineeringModel):
        """Each builder deep-copies, so the graph-attr dicts are not shared.

        The whole design rests on this: without it, stamping one level would
        overwrite the level recorded on the other two.
        """
        gs = get_graphs(reference_model)
        gs.complete.graph["marker"] = "only-here"

        assert "marker" not in gs.process.graph
        assert "marker" not in gs.conceptual.graph

    def test_stamp_graph_level_can_be_disabled(self, reference_model: EngineeringModel):
        """stamp_graph_level=False applies to all three levels."""
        gs = get_graphs(reference_model, stamp_graph_level=False)

        for level in ("complete", "process", "conceptual"):
            assert "graph_level" not in getattr(gs, level).graph

    def test_embed_shape_usage_propagates_to_all_levels(self, reference_model: EngineeringModel):
        """embed_shape_usage=True embeds position data across all three abstraction levels."""
        gs = get_graphs(reference_model, embed_shape_usage=True)

        for level, graph in (
            ("complete", gs.complete),
            ("process", gs.process),
            ("conceptual", gs.conceptual),
        ):
            nodes_with_pos = [n for n, d in graph.nodes(data=True) if "x" in d]
            assert len(nodes_with_pos) > 0, f"No position data found in {level} graph"

    def test_field_slots_are_frozen(self, reference_model: EngineeringModel):
        """GraphSet fields cannot be reassigned (frozen=True)."""
        gs = get_graphs(reference_model)

        with pytest.raises((AttributeError, TypeError)):
            gs.complete = nx.MultiDiGraph()  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Top-level import — graph symbols
# ---------------------------------------------------------------------------


class TestTopLevelGraphImport:
    """Verify that graph API symbols are accessible from the pydexpi package."""

    def test_graph_symbols_in_pydexpi(self):
        import pydexpi

        assert hasattr(pydexpi, "get_graph")
        assert hasattr(pydexpi, "get_graphs")
        assert hasattr(pydexpi, "GraphSet")

    def test_graph_symbols_in_loaders(self):
        from pydexpi.loaders import GraphSet, get_graph, get_graphs

        assert callable(get_graph)
        assert callable(get_graphs)
        assert GraphSet is not None
