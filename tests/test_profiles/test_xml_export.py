"""DEXPI XML of a model with profile information: refused, or lossy with a report (R7)."""

import pytest

from pydexpi.hashing import model_digest
from pydexpi.loaders import DexpiXmlSerializer
from pydexpi.profiles import (
    AffectedReference,
    ClassDowngrade,
    ProfileExportError,
    QualifiedName,
    SchemaRegistry,
    XmlLossReport,
)
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EngineeringModel,
    FlowDetector,
    PlantModel,
    ProcessInstrumentationFunction,
    ProcessSignalGeneratingFunction,
)
from tests.test_profiles.helpers import (
    EXAMPLE_URI,
    example_model,
    example_registry,
    standard_model,
    tiny_profile,
)

METER = QualifiedName(EXAMPLE_URI, "Profile.FlowMeter")


@pytest.fixture
def model():
    return example_model(example_registry())


def test_the_export_fails_by_default_and_writes_nothing(model, tmp_path):
    with pytest.raises(ProfileExportError, match="export_lossy writes it without"):
        DexpiXmlSerializer().export_to_bytes(model)
    with pytest.raises(ProfileExportError):
        DexpiXmlSerializer().save(model, tmp_path, "model")
    assert list(tmp_path.iterdir()) == []


def test_a_lossy_export_leaves_the_model_unchanged(model):
    before = model_digest(model)
    meter = model.conceptualModel.measuringSystems[0]
    DexpiXmlSerializer().export_lossy(model)
    assert model_digest(model) == before
    assert model.conceptualModel.measuringSystems[0] is meter
    assert example_registry().get(meter, "Example/MeasuringPrinciple") == "Coriolis"


def test_the_report_says_everything_left_out(model):
    report = DexpiXmlSerializer().export_lossy(model).report
    assert sorted((v.object_id, v.property.name) for v in report.omitted_values) == [
        ("FM1", "MeasuringPrinciple"),
        ("N1", "NominalDiameter"),
        ("T1", "DesignCode"),
        ("T1", "Operation"),
        ("T1", "Remarks"),
    ]
    remarks = next(v for v in report.omitted_values if v.property.name == "Remarks")
    assert remarks.value == ("first", "second")
    assert report.class_downgrades == (ClassDowngrade("FM1", METER, "FlowDetector"),)
    assert report.affected_references == (
        AffectedReference(
            "PSGF1", "ProcessSignalGeneratingFunction", "Systems", "FM1", METER, "FlowDetector"
        ),
    )
    assert report.profile_context == ()
    text = str(report)
    assert "Profile classes written as DEXPI classes (1):" in text
    assert f"ProcessSignalGeneratingFunction PSGF1.Systems -> FM1, a {METER}" in text


def test_the_document_is_valid_standard_dexpi(model, tmp_path, dexpi_xsd):
    """No dangling reference, no required attribute missing, schema-valid (R7)."""
    export = DexpiXmlSerializer().export_lossy(model)
    path = tmp_path / "lossy.xml"
    path.write_text(export.text, encoding="utf-8")
    DexpiXmlSerializer.validate_xml_schema(path, dexpi_xsd)
    serializer = DexpiXmlSerializer()
    read = serializer.load_from_string(export.text)
    assert serializer.get_loading_errors() == []
    (meter,) = read.conceptualModel.measuringSystems
    assert type(meter) is FlowDetector
    signal = read.conceptualModel.processInstrumentationFunctions[0]
    assert signal.processSignalGeneratingFunctions[0].systems is meter
    nozzle = read.conceptualModel.taggedPlantItems[0].nozzles[0]
    assert nozzle.subTagName == "N1"


def test_a_standard_model_is_written_as_always(tmp_path):
    model = standard_model()
    export = DexpiXmlSerializer().export_lossy(model)
    assert export.report == XmlLossReport()
    assert not export.report
    assert str(export.report) == "Nothing left out."
    assert export.text == DexpiXmlSerializer().export_to_string(model)


def meters(body: str) -> SchemaRegistry:
    return SchemaRegistry([tiny_profile(body, "Meters")])


def read_back_strictly(text: str):
    serializer = DexpiXmlSerializer()
    model = serializer.load_from_string(text)
    assert serializer.get_loading_errors() == []
    return model


def test_a_profile_class_is_written_as_the_concrete_class_that_fits_not_its_first_base():
    """R7: with several DEXPI supertypes, the abstract SensingLocation first, FlowDetector fits."""
    registry = meters(
        '<ConcreteClass name="Both" superTypes="Plant/Instrumentation.SensingLocation Plant/Instrumentation.FlowDetector"/>'
    )
    both = registry.create("Meters/Both", id="B1")
    signal = ProcessSignalGeneratingFunction(id="S1", systems=both)
    model = EngineeringModel(
        id="M1",
        conceptualModel=PlantModel(
            id="PM1",
            measuringSystems=[both],
            processInstrumentationFunctions=[
                ProcessInstrumentationFunction(id="PIF1", processSignalGeneratingFunctions=[signal])
            ],
        ),
    )
    export = DexpiXmlSerializer().export_lossy(model)
    assert [d.written_as for d in export.report.class_downgrades] == ["FlowDetector"]
    read = read_back_strictly(export.text)
    assert type(read.conceptualModel.measuringSystems[0]) is FlowDetector
    assert (
        read.conceptualModel.processInstrumentationFunctions[0]
        .processSignalGeneratingFunctions[0]
        .systems
        is read.conceptualModel.measuringSystems[0]
    )


def test_an_object_no_concrete_dexpi_class_fits_refuses_the_lossy_export():
    """Referred to as a SensingLocation and composed as a MeasuringSystem: no concrete DEXPI class
    it derives from is both, so it cannot be written without its profile."""
    registry = meters(
        '<ConcreteClass name="Both" superTypes="Plant/Instrumentation.FlowDetector Plant/Instrumentation.SensingLocation"/>'
    )
    both = registry.create("Meters/Both", id="B1")
    signal = ProcessSignalGeneratingFunction(id="S1", systems=both, sensingLocation=both)
    model = EngineeringModel(
        id="M1",
        conceptualModel=PlantModel(
            id="PM1",
            measuringSystems=[both],
            processInstrumentationFunctions=[
                ProcessInstrumentationFunction(id="PIF1", processSignalGeneratingFunctions=[signal])
            ],
        ),
    )
    with pytest.raises(ProfileExportError, match="cannot be written as standard DEXPI either"):
        DexpiXmlSerializer().export_lossy(model)
    with pytest.raises(ProfileExportError, match="export_lossy writes it without"):
        DexpiXmlSerializer().export_to_string(model)


def test_an_abstract_dexpi_supertype_is_never_written():
    """TaggedPlantItem and everything above it are abstract in DEXPI 2.0.1."""
    registry = meters(
        '<ConcreteClass name="Item" superTypes="Plant/ProcessEquipment.TaggedPlantItem"/>'
    )
    model = EngineeringModel(
        id="M1",
        conceptualModel=PlantModel(
            id="PM1", taggedPlantItems=[registry.create("Meters/Item", id="I1")]
        ),
    )
    with pytest.raises(ProfileExportError, match="no concrete DEXPI class"):
        DexpiXmlSerializer().export_lossy(model)


def test_the_profile_context_is_reported():
    model = standard_model()
    example_registry()._bind(model)
    export = DexpiXmlSerializer().export_lossy(model)
    assert export.report.profile_context == (EXAMPLE_URI,)
    read_back_strictly(export.text)
