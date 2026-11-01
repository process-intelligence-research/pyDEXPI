"""Tests for PlantModelNotEmpty rule."""

from pydexpi.pydexpi_classes.plant.processEquipment import TaggedPlantItem
from pydexpi.pydexpi_classes.pydexpi_classes import (
    ActuatingElectricalSystem,
    ActuatingSystem,
    InstrumentationLoopFunction,
    MeasuringSystem,
    MetaData,
    Note,
    PipingNetworkSystem,
    PlantModel,
    PlantStructureItem,
    ProcessInstrumentationFunction,
    Role,
)
from pydexpi.validation.engine import LevelOfRecommendation
from pydexpi.validation.rules.plant_model_not_empty import PlantModelNotEmpty


class TestPlantModelNotEmpty:
    """Tests for PlantModelNotEmpty rule."""

    def test_empty_plant_model_fails_validation(self):
        """PlantModel with no components or base content fails validation."""
        model = PlantModel(
            actuatingElectricalSystems=[],
            actuatingSystems=[],
            instrumentationLoopFunctions=[],
            measuringSystems=[],
            pipingNetworkSystems=[],
            plantStructureItems=[],
            processInstrumentationFunctions=[],
            taggedPlantItems=[],
            metaData=None,
            notes=[],
            roles=[],
        )
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert "no content" in issues[0].short_description
        assert model.id in issues[0].affected_component_ids

    def test_plant_model_with_actuating_electrical_systems_passes(self):
        """PlantModel with actuating electrical systems passes validation."""
        system = ActuatingElectricalSystem()
        model = PlantModel(actuatingElectricalSystems=[system])
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_plant_model_with_actuating_systems_passes(self):
        """PlantModel with actuating systems passes validation."""
        system = ActuatingSystem()
        model = PlantModel(actuatingSystems=[system])
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_plant_model_with_instrumentation_loop_functions_passes(self):
        """PlantModel with instrumentation loop functions passes validation."""
        func = InstrumentationLoopFunction()
        model = PlantModel(instrumentationLoopFunctions=[func])
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_plant_model_with_measuring_systems_passes(self):
        """PlantModel with measuring systems passes validation."""
        system = MeasuringSystem()
        model = PlantModel(measuringSystems=[system])
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_plant_model_with_piping_network_systems_passes(self):
        """PlantModel with piping network systems passes validation."""
        system = PipingNetworkSystem()
        model = PlantModel(pipingNetworkSystems=[system])
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_plant_model_with_plant_structure_items_passes(self):
        """PlantModel with plant structure items passes validation."""
        item = PlantStructureItem()
        model = PlantModel(plantStructureItems=[item])
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_plant_model_with_process_instrumentation_functions_passes(self):
        """PlantModel with process instrumentation functions passes validation."""
        func = ProcessInstrumentationFunction()
        model = PlantModel(processInstrumentationFunctions=[func])
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_plant_model_with_tagged_plant_items_passes(self):
        """PlantModel with tagged plant items passes validation."""
        item = TaggedPlantItem()
        model = PlantModel(taggedPlantItems=[item])
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_plant_model_with_multiple_components_passes(self):
        """PlantModel with multiple component types passes validation."""
        system = PipingNetworkSystem()
        func = ProcessInstrumentationFunction()
        model = PlantModel(pipingNetworkSystems=[system], processInstrumentationFunctions=[func])
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_plant_model_with_only_metadata_passes(self):
        """PlantModel with only base ConceptualModel metadata passes validation."""
        metadata = MetaData()
        model = PlantModel(metaData=metadata)
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_plant_model_with_only_notes_passes(self):
        """PlantModel with only base ConceptualModel notes passes validation."""
        note = Note()
        model = PlantModel(notes=[note])
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_plant_model_with_only_roles_passes(self):
        """PlantModel with only base ConceptualModel roles passes validation."""
        role = Role(name="Test Role")
        model = PlantModel(roles=[role])
        rule = PlantModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_rule_metadata(self):
        """Rule has correct metadata."""
        rule = PlantModelNotEmpty()

        assert rule.id == "pydexpi_plant_model_not_empty"
        assert rule.name == "PlantModel not empty"
        assert rule.level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert rule.applies_to == PlantModel
        assert rule.source is None
