"""Tests for validation module public API imports."""

import pydexpi.validation


class TestPublicAPIImports:
    """Test that public API elements can be imported from pydexpi.validation."""

    def test_validate_function_available(self):
        """Test validate function is exposed in public API."""
        assert hasattr(pydexpi.validation, "validate")
        assert callable(pydexpi.validation.validate)

    def test_default_validator_factory_available(self):
        """Test default_validator_factory is exposed in public API."""
        assert hasattr(pydexpi.validation, "default_validator_factory")
        assert callable(pydexpi.validation.default_validator_factory)

    def test_validation_engine_available(self):
        """Test ValidationEngine class is exposed in public API."""
        assert hasattr(pydexpi.validation, "ValidationEngine")
        from pydexpi.validation import ValidationEngine

        assert ValidationEngine is not None

    def test_validation_issue_available(self):
        """Test ValidationIssue class is exposed in public API."""
        assert hasattr(pydexpi.validation, "ValidationIssue")
        from pydexpi.validation import ValidationIssue

        assert ValidationIssue is not None

    def test_level_of_recommendation_available(self):
        """Test LevelOfRecommendation enum is exposed in public API."""
        assert hasattr(pydexpi.validation, "LevelOfRecommendation")
        from pydexpi.validation import LevelOfRecommendation

        assert LevelOfRecommendation is not None

    def test_validation_rule_available(self):
        """Test ValidationRule protocol is exposed in public API."""
        assert hasattr(pydexpi.validation, "ValidationRule")
        from pydexpi.validation import ValidationRule

        assert ValidationRule is not None

    def test_scoped_validation_api_available(self):
        """The object-scoped entry point and the types it returns."""
        from pydexpi.validation import RuleRef, RuleScope, ScopedValidationResult, validate_objects

        assert callable(validate_objects)
        assert RuleScope.OBJECT != RuleScope.MODEL
        assert ScopedValidationResult is not None
        assert RuleRef is not None

    def test_all_list_matches_exports(self):
        """Test __all__ list contains expected public API elements."""
        expected = {
            "validate",
            "validate_objects",
            "default_validator_factory",
            "ValidationEngine",
            "ValidationIssue",
            "LevelOfRecommendation",
            "ProfileValidationReport",
            "ValidationRule",
            "RuleScope",
            "RuleRef",
            "ScopedValidationResult",
        }
        assert set(pydexpi.validation.__all__) == expected

    def test_can_import_with_from_statement(self):
        """Test all public API elements can be imported with from statement."""
        from pydexpi.validation import (
            LevelOfRecommendation,
            ValidationEngine,
            ValidationIssue,
            ValidationRule,
            default_validator_factory,
            validate,
        )

        assert validate is not None
        assert default_validator_factory is not None
        assert ValidationEngine is not None
        assert ValidationIssue is not None
        assert LevelOfRecommendation is not None
        assert ValidationRule is not None
