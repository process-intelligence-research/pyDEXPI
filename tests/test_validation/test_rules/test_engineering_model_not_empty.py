"""Tests for EngineeringModelNotEmpty rule."""

from pydexpi.pydexpi_classes.core.diagram import Diagram
from pydexpi.pydexpi_classes.pydexpi_classes import Color, ConceptualModel, EngineeringModel
from pydexpi.validation.engine import LevelOfRecommendation
from pydexpi.validation.rules.engineering_model_not_empty import EngineeringModelNotEmpty


class TestEngineeringModelNotEmpty:
    """Tests for EngineeringModelNotEmpty rule."""

    def test_empty_engineering_model_fails_validation(self):
        """EngineeringModel with no ConceptualModel or Diagram fails validation."""
        model = EngineeringModel(conceptualModel=None, diagram=None)
        rule = EngineeringModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert "no ConceptualModel or Diagram" in issues[0].short_description
        assert model.id in issues[0].affected_component_ids

    def test_engineering_model_with_conceptual_model_passes_validation(self):
        """EngineeringModel with ConceptualModel passes validation."""
        conceptual_model = ConceptualModel()
        model = EngineeringModel(conceptualModel=conceptual_model, diagram=None)
        rule = EngineeringModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_engineering_model_with_diagram_passes_validation(self):
        """EngineeringModel with Diagram passes validation."""
        represented_object = ConceptualModel()
        diagram = Diagram(
            name="Sheet-1",
            represents=represented_object,
            backgroundColor=Color(r=255, g=255, b=255),
            minX=0.0,
            minY=0.0,
            maxX=1000.0,
            maxY=1000.0,
        )
        model = EngineeringModel(conceptualModel=None, diagram=diagram)
        rule = EngineeringModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_engineering_model_with_both_passes_validation(self):
        """EngineeringModel with both ConceptualModel and Diagram passes validation."""
        conceptual_model = ConceptualModel()
        diagram = Diagram(
            name="Sheet-1",
            represents=conceptual_model,
            backgroundColor=Color(r=255, g=255, b=255),
            minX=0.0,
            minY=0.0,
            maxX=1000.0,
            maxY=1000.0,
        )
        model = EngineeringModel(conceptualModel=conceptual_model, diagram=diagram)
        rule = EngineeringModelNotEmpty()
        issues = rule.validate(model)

        assert len(issues) == 0

    def test_rule_metadata(self):
        """Rule has correct metadata."""
        rule = EngineeringModelNotEmpty()

        assert rule.id == "pydexpi_engineering_model_not_empty"
        assert rule.name == "EngineeringModel not empty"
        assert rule.level_of_recommendation == LevelOfRecommendation.RECOMMENDED
        assert rule.applies_to == EngineeringModel
        assert rule.source is None
