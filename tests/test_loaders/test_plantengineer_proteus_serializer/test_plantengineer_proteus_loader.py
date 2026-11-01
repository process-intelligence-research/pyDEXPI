"""Tests that PlantEngineer preprocessing reaches every loading entry point.

`ProteusLoader` exposes four entry points, but only `load_xmlstring` parses a string; the file
and stream paths both delegate to `load_xml_as_bytes`. A loader that hooks `load_xmlstring`
alone therefore leaves the file path — the normal way a PlantEngineer export is loaded — parsing
as stock Proteus, with no alias translation and no shape defaults, and silently so. These tests
pin the preprocessing to all four, and to the serializer wrappers on top of them.
"""

import io
import warnings
from collections import Counter
from pathlib import Path

import pytest

from pydexpi.loaders.plantengineer_proteus_serializer import (
    COMPONENT_CLASS_ALIASES,
    PlantEngineerProteusFactory,
    PlantEngineerProteusLoader,
    PlantEngineerProteusSerializer,
)

# A PlantEngineer-flavoured document exercising both preprocessing steps: an aliased
# `ComponentClass` ("Ball valve" -> "BallValve") and a `ShapeCatalogue` shape whose
# `SymbolRegistrationNumber` generic attribute carries no `Value`.
PLANTENGINEER_XML = (
    '<?xml version="1.0" encoding="utf-8"?>'
    "<PlantModel>"
    '<PlantInformation Application="PlantEngineer" ApplicationVersion="1.0" '
    'Date="2026-01-01" Discipline="PID" Is3D="no" OriginatingSystem="PlantEngineer" '
    'SchemaVersion="4.1.1" Time="00:00:00" Units="mm"><UnitsOfMeasure/></PlantInformation>'
    '<ShapeCatalogue Name="Shapes">'
    '<PipingComponent ID="shape-ballvalve" ComponentName="BALLVALVE">'
    '<GenericAttributes Set="DexpiAttributes" Number="1">'
    '<GenericAttribute Name="SymbolRegistrationNumberAssignmentClass" Format="string"/>'
    "</GenericAttributes>"
    "</PipingComponent>"
    "</ShapeCatalogue>"
    '<PipingComponent ID="pc1" ComponentClass="Ball valve" ComponentName="BALLVALVE"/>'
    "</PlantModel>"
)


@pytest.fixture
def normalized_roots(monkeypatch) -> list:
    """Capture the parsed tree as the loading passes see it, i.e. after preprocessing."""
    captured = []

    from pydexpi.loaders.proteus_serializer.proteus_parser import core

    original = core.ProteusLoader._load_parsed

    def spy(self, parse, data):
        def capturing_parse(payload):
            root = parse(payload)
            captured.append(root)
            return root

        return original(self, capturing_parse, data)

    monkeypatch.setattr(core.ProteusLoader, "_load_parsed", spy)
    return captured


def _assert_preprocessed(captured: list) -> None:
    """Assert the captured tree had both PlantEngineer transformations applied."""
    assert len(captured) == 1, "expected exactly one parse per load"
    root = captured[0]

    component_classes = {
        element.get("ComponentClass")
        for element in root.iter()
        if element.get("ComponentClass") is not None
    }
    assert component_classes == {"BallValve"}, (
        f"alias table not applied; saw {component_classes}. "
        f'"Ball valve" -> "BallValve" is in COMPONENT_CLASS_ALIASES: '
        f"{COMPONENT_CLASS_ALIASES.get('Ball valve')!r}"
    )

    values = [
        attribute.get("Value")
        for attribute in root.iter("GenericAttribute")
        if attribute.get("Name") == "SymbolRegistrationNumberAssignmentClass"
    ]
    assert values == [""], f"shape default not applied; saw {values}"


@pytest.fixture
def loader() -> PlantEngineerProteusLoader:
    return PlantEngineerProteusLoader(PlantEngineerProteusFactory())


@pytest.fixture
def xml_file(tmp_path: Path) -> Path:
    path = tmp_path / "plantengineer_export.xml"
    path.write_text(PLANTENGINEER_XML, encoding="utf-8")
    return path


class TestLoaderEntryPoints:
    """Every ProteusLoader entry point must apply the PlantEngineer preprocessing."""

    def test_load_xmlstring(self, loader, normalized_roots) -> None:
        loader.load_xmlstring(PLANTENGINEER_XML)
        _assert_preprocessed(normalized_roots)

    def test_load_xml_as_bytes(self, loader, normalized_roots) -> None:
        loader.load_xml_as_bytes(PLANTENGINEER_XML.encode("utf-8"))
        _assert_preprocessed(normalized_roots)

    def test_load_xml_from_stream(self, loader, normalized_roots) -> None:
        loader.load_xml_from_stream(io.BytesIO(PLANTENGINEER_XML.encode("utf-8")))
        _assert_preprocessed(normalized_roots)

    def test_load_xml_file(self, loader, normalized_roots, xml_file) -> None:
        loader.load_xml_file(xml_file)
        _assert_preprocessed(normalized_roots)


class TestSerializerEntryPoints:
    """The serializer wrappers inherit the same guarantee."""

    def test_load(self, normalized_roots, xml_file) -> None:
        PlantEngineerProteusSerializer().load(xml_file.parent, xml_file.name)
        _assert_preprocessed(normalized_roots)

    def test_load_from_bytes(self, normalized_roots) -> None:
        PlantEngineerProteusSerializer().load_from_bytes(PLANTENGINEER_XML.encode("utf-8"))
        _assert_preprocessed(normalized_roots)

    def test_load_from_stream(self, normalized_roots) -> None:
        stream = io.BytesIO(PLANTENGINEER_XML.encode("utf-8"))
        PlantEngineerProteusSerializer().load_from_stream(stream)
        _assert_preprocessed(normalized_roots)

    def test_load_from_string(self, normalized_roots) -> None:
        PlantEngineerProteusSerializer().load_from_string(PLANTENGINEER_XML)
        _assert_preprocessed(normalized_roots)


def test_serializer_needs_no_parser_factory() -> None:
    """The documented entry point is constructible with no arguments."""
    assert isinstance(PlantEngineerProteusSerializer().proteus_loader, PlantEngineerProteusLoader)


def test_byte_input_honours_declared_encoding(loader, normalized_roots, tmp_path) -> None:
    """Preprocessing must not decode/re-encode byte input and strand its XML declaration.

    The document declares latin-1 and carries a non-ASCII tag name. Round-tripping it through a
    str (as text-level preprocessing would) re-encodes the body as UTF-8 while leaving the
    latin-1 declaration in place, so the reparse mojibakes or raises.
    """
    xml = (
        '<?xml version="1.0" encoding="iso-8859-1"?>'
        "<PlantModel>"
        '<PlantInformation Application="PlantEngineer" ApplicationVersion="1.0" '
        'Date="2026-01-01" Discipline="PID" Is3D="no" OriginatingSystem="PlantEngineer" '
        'SchemaVersion="4.1.1" Time="00:00:00" Units="mm"><UnitsOfMeasure/></PlantInformation>'
        '<PipingComponent ID="pc1" ComponentClass="Ball valve" ComponentName="Ventil-Größe"/>'
        "</PlantModel>"
    )
    path = tmp_path / "latin1.xml"
    path.write_bytes(xml.encode("iso-8859-1"))

    loader.load_xml_file(path)

    assert len(normalized_roots) == 1
    component = next(normalized_roots[0].iter("PipingComponent"))
    assert component.get("ComponentName") == "Ventil-Größe"
    assert component.get("ComponentClass") == "BallValve"


class TestRealPlantEngineerExport:
    """Integration check against the real PlantEngineer exports under data/exports/xvisual.

    These are the files the adapter exists for, and they are what proved the defect these tests
    were added for: before the preprocessing hook moved to `_load_parsed`,
    `PlantEngineerProteusSerializer.load` scored *exactly* what the stock serializer scored on
    both files, because the adapter never ran on the file path. No synthetic fixture caught that
    -- the stock parser accepts the un-normalized document and quietly builds a worse model.

    Asserted structurally rather than by registry-error count. Per AGENTS.md ("Error counts are
    environment-sensitive"), those counts describe the environment as much as the document: the
    parser records exceptions from a broad `except`, so under the suite-wide
    `filterwarnings = ["error"]` a Python warning is promoted into an extra registry error, and
    `warnings` deduplicates per code location. Pinning absolute counts here failed in CI (33 vs
    the 35 observed locally) even with warnings suppressed for the load. What *is* deterministic
    is the effect of the alias table on the parsed model, which is what these tests pin.
    """

    # "Pipe reducer" is in COMPONENT_CLASS_ALIASES; the stock parser does not recognize it and
    # falls back to a generic PipingComponent. Both files carry two of them.
    EXPECTED_PIPE_REDUCERS = 2

    @pytest.fixture
    def export_dir(self) -> Path:
        directory = Path(__file__).resolve().parents[3] / "data" / "exports" / "xvisual"
        if not directory.is_dir():
            pytest.skip(f"PlantEngineer export data not available at {directory}")
        return directory

    @staticmethod
    def _load(serializer, directory: Path, filename: str):
        """Load with Python warnings suppressed, so the registry describes only the document."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return serializer.load(directory, filename)

    @staticmethod
    def _piping_item_types(model) -> Counter:
        return Counter(
            type(item).__name__
            for system in model.conceptualModel.pipingNetworkSystems
            for segment in system.segments
            for item in segment.items
        )

    @staticmethod
    def _non_info_error_count(serializer) -> int:
        return len(
            [
                error
                for error in serializer.get_loading_errors().get_errors()
                if error.level.name != "INFO"
            ]
        )

    @pytest.mark.parametrize("filename", ["pump_example.xml", "pump_example_v2.xml"])
    def test_alias_table_reaches_the_file_path(self, export_dir, filename) -> None:
        """The file path must build PipeReducers the stock loader cannot."""
        from pydexpi.loaders.proteus_serializer.proteus_serializer import ProteusSerializer

        stock_model = self._load(ProteusSerializer(), export_dir, filename)
        plantengineer_model = self._load(PlantEngineerProteusSerializer(), export_dir, filename)

        stock_types = self._piping_item_types(stock_model)
        plantengineer_types = self._piping_item_types(plantengineer_model)

        assert stock_types["PipeReducer"] == 0, (
            "stock parser unexpectedly recognizes PlantEngineer's 'Pipe reducer'; this test no "
            "longer distinguishes the two loaders"
        )
        assert plantengineer_types["PipeReducer"] == self.EXPECTED_PIPE_REDUCERS, (
            "PlantEngineer preprocessing did not reach the file path; it is most likely hooked "
            "to load_xmlstring again instead of _load_parsed"
        )

    def test_both_exports_of_the_same_plant_resolve_identically(self, export_dir) -> None:
        """v1 and v2 are the same plant, so their piping items must resolve to the same types.

        `pump_example_v2.xml` is a newer PlantEngineer export of the plant in `pump_example.xml`,
        and the vendor renamed one class between them: what v1 calls `Strainer/filter`, v2 calls
        `Strainer`. Two XML elements carry the class in each file -- the `ShapeCatalogue`
        definition (`ID="XVT_609"` in both) and the single `PipingComponent` sitting in a piping
        network segment -- so the profile below, which walks `segment.items` only, shows one
        `Strainer`, not two.

        That rename is the evidence for the `"Strainer/filter": "Strainer"` alias -- not a guess
        about what the item is -- and this test is what pins it: drop the alias and v1 keeps a
        generic `PipingComponent` fallback where v2 has a `Strainer`, so the two profiles diverge.
        """
        serializer = PlantEngineerProteusSerializer()
        v1_types = self._piping_item_types(self._load(serializer, export_dir, "pump_example.xml"))
        v2_types = self._piping_item_types(
            self._load(PlantEngineerProteusSerializer(), export_dir, "pump_example_v2.xml")
        )

        assert v1_types == v2_types
        assert v1_types["Strainer"] == 1
        assert v1_types["PipingComponent"] == 0, (
            "an unaliased PlantEngineer ComponentClass fell back to a generic PipingComponent"
        )

    @pytest.mark.parametrize("filename", ["pump_example.xml", "pump_example_v2.xml"])
    def test_preprocessing_reduces_errors_versus_stock_loader(self, export_dir, filename) -> None:
        """Strictly fewer non-INFO registry errors than the stock loader.

        Compared, not pinned: the absolute counts move with the environment, but the stock loader
        loading the same file in the same session is a fair baseline for the same run.
        """
        from pydexpi.loaders.proteus_serializer.proteus_serializer import ProteusSerializer

        stock = ProteusSerializer()
        self._load(stock, export_dir, filename)

        plantengineer = PlantEngineerProteusSerializer()
        model = self._load(plantengineer, export_dir, filename)

        assert model.conceptualModel is not None
        assert self._non_info_error_count(plantengineer) < self._non_info_error_count(stock), (
            "PlantEngineer preprocessing had no effect on the file path; it is most likely "
            "hooked to load_xmlstring again instead of _load_parsed"
        )
