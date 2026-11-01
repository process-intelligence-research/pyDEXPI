"""Tests for ProcessModelNotEmpty rule."""

from pydexpi.pydexpi_classes.pydexpi_classes import (
    Composition,
    InstrumentationSystemActivity,
    ListOfMaterialComponents,
    MaterialComponent,
    MaterialState,
    MaterialStateType,
    MaterialTemplate,
    MetaData,
    MultiLanguageString,
    Note,
    ProcessConnection,
    ProcessModel,
    ProcessStep,
    Role,
)
from pydexpi.validation.engine import LevelOfRecommendation
from pydexpi.validation.rules.process_model_not_empty import ProcessModelNotEmpty


class TestProcessModelNotEmpty:
    """Tests for ProcessModelNotEmpty rule."""

    def test_empty_process_model_fails_validation(self):
        """ProcessModel with no components or base content fails validation."""
        model = ProcessModel(
            instrumentationSystemActivities=[],
            listsOfMaterialComponents=[],
            materialComponents=[],
            materialStates=[],
            materialTemplates=[],
            processConnections=[],
            processSteps=[],
            metaData=None,
            notes=[],
            roles=[],
        )
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert "no content" in issues[0].short_description
        assert model.id in issues[0].affected_component_ids

    def test_removed_2_0_containers_are_not_fields(self):
        """DEXPI 2.0.1 removed ProcessModel.Compositions and .MaterialStateTypes; a Composition
        now lives in its MaterialStateType, and that in its MaterialState."""
        assert "compositions" not in ProcessModel.model_fields
        assert "materialStateTypes" not in ProcessModel.model_fields

    def test_process_model_with_a_composition_passes(self):
        """A composition reaches the model through the material state that owns it."""
        state = MaterialState(
            description="State",
            identifier="ms-1",
            label="State",
            state=MaterialStateType(
                composition=Composition(),
                description=MultiLanguageString(),
                identifier="mst-1",
                label="StateType",
            ),
        )
        model = ProcessModel(materialStates=[state])
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_process_model_with_instrumentation_system_activities_passes(self):
        """ProcessModel with instrumentation system activities passes validation."""
        activity = InstrumentationSystemActivity(
            description=MultiLanguageString(),
            identifier="isa-1",
        )
        model = ProcessModel(instrumentationSystemActivities=[activity])
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_process_model_with_lists_of_material_components_passes(self):
        """ProcessModel with lists of material components passes validation."""
        list_comp = ListOfMaterialComponents()
        model = ProcessModel(listsOfMaterialComponents=[list_comp])
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_process_model_with_material_components_passes(self):
        """ProcessModel with material components passes validation."""
        comp = MaterialComponent()
        model = ProcessModel(materialComponents=[comp])
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_process_model_with_material_state_phases_passes(self):
        """Material state types are composed by their material state since DEXPI 2.0.1."""
        state_type = MaterialStateType(
            description=MultiLanguageString(),
            identifier="mst-1",
            label="StateType",
        )
        state = MaterialState(
            description="State", identifier="ms-1", label="State", phases=[state_type]
        )
        model = ProcessModel(materialStates=[state])
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_process_model_with_material_states_passes(self):
        """ProcessModel with material states passes validation."""
        state = MaterialState(description="State", identifier="ms-1", label="State")
        model = ProcessModel(materialStates=[state])
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_process_model_with_material_templates_passes(self):
        """ProcessModel with material templates passes validation."""
        template = MaterialTemplate(
            listOfComponents=ListOfMaterialComponents(),
            description=MultiLanguageString(),
            identifier="mt-1",
            label="Template",
            numberOfMaterialComponents=0,
            numberOfPhases=1,
        )
        model = ProcessModel(materialTemplates=[template])
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_process_model_with_process_connections_passes(self):
        """ProcessModel with process connections passes validation."""
        conn = ProcessConnection.model_construct(identifier="pc-1")
        model = ProcessModel(processConnections=[conn])
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_process_model_with_process_steps_passes(self):
        """ProcessModel with process steps passes validation."""
        step = ProcessStep(identifier="ps-1")
        model = ProcessModel(processSteps=[step])
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_process_model_with_multiple_components_passes(self):
        """ProcessModel with multiple component types passes validation."""
        comp = MaterialComponent()
        step = ProcessStep(identifier="ps-1")
        model = ProcessModel(materialComponents=[comp], processSteps=[step])
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_process_model_with_only_metadata_passes(self):
        """ProcessModel with only base ConceptualModel metadata passes validation."""
        metadata = MetaData()
        model = ProcessModel(metaData=metadata)
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_process_model_with_only_notes_passes(self):
        """ProcessModel with only base ConceptualModel notes passes validation."""
        note = Note()
        model = ProcessModel(notes=[note])
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_process_model_with_only_roles_passes(self):
        """ProcessModel with only base ConceptualModel roles passes validation."""
        role = Role(name="Operator")
        model = ProcessModel(roles=[role])
        rule = ProcessModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_rule_metadata(self):
        """Rule has correct metadata."""
        rule = ProcessModelNotEmpty()

        assert rule.id == "pydexpi_process_model_not_empty"
        assert rule.name == "ProcessModel not empty"
        assert rule.level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert rule.applies_to == ProcessModel
        assert rule.source is None
