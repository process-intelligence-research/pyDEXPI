"""Unit tests for the error registry module in pydexpi.loaders.error_registry."""

import pytest

from pydexpi.loaders.error_registry import (
    ErrorLevels,
    ErrorRegistry,
    ErrorRegistryEntry,
    InternalParserError,
)


class TestInternalParserError:
    """Test the InternalParserError exception class."""

    def test_creation(self) -> None:
        """Test creating an InternalParserError."""
        error = InternalParserError("Test error message")
        assert str(error) == "Test error message"
        assert isinstance(error, Exception)


class TestErrorLevels:
    """Test the ErrorLevels enumeration."""

    def test_all_levels_exist(self) -> None:
        """Test that all expected error levels exist."""
        assert ErrorLevels.INFO.value == "info"
        assert ErrorLevels.WARNING.value == "warning"
        assert ErrorLevels.ERROR.value == "error"
        assert ErrorLevels.CRITICAL.value == "critical"

    def test_enum_comparison(self) -> None:
        """Test that enum values can be compared."""
        assert ErrorLevels.INFO == ErrorLevels.INFO
        assert ErrorLevels.INFO != ErrorLevels.ERROR


class TestErrorRegistryEntry:
    """Test the ErrorRegistryEntry dataclass."""

    def test_minimal_entry(self) -> None:
        """Test creating an entry with minimal parameters."""
        entry = ErrorRegistryEntry(message="Test message", level=ErrorLevels.WARNING)
        assert entry.message == "Test message"
        assert entry.level == ErrorLevels.WARNING
        assert entry.object_id is None
        assert entry.exception is None

    def test_location_fields_default_to_none(self) -> None:
        """Test that the source location fields are optional."""
        entry = ErrorRegistryEntry(message="Test message", level=ErrorLevels.WARNING)
        assert entry.element is None
        assert entry.xpath is None
        assert entry.line is None
        assert entry.column is None

    def test_entry_with_location(self) -> None:
        """Test creating an entry that carries a source location."""
        entry = ErrorRegistryEntry(
            message="Test message",
            level=ErrorLevels.ERROR,
            element="Nozzle",
            xpath="/PlantModel/Equipment[2]/Nozzle[1]",
            line=3140,
            column=17,
        )
        assert entry.element == "Nozzle"
        assert entry.xpath == "/PlantModel/Equipment[2]/Nozzle[1]"
        assert entry.line == 3140
        assert entry.column == 17

    def test_full_entry(self) -> None:
        """Test creating an entry with all parameters."""
        exception = ValueError("Test exception")
        entry = ErrorRegistryEntry(
            message="Test message",
            level=ErrorLevels.ERROR,
            object_id="test-id-123",
            exception=exception,
        )
        assert entry.message == "Test message"
        assert entry.level == ErrorLevels.ERROR
        assert entry.object_id == "test-id-123"
        assert entry.exception == exception


class TestErrorRegistry:
    """Test the ErrorRegistry class."""

    def test_initialization(self) -> None:
        """Test that ErrorRegistry initializes with empty error list."""
        registry = ErrorRegistry()
        assert registry.errors == []

    def test_register_registry_entry(self) -> None:
        """Test registering a normal error entry."""
        registry = ErrorRegistry()
        entry = ErrorRegistryEntry(
            message="Test error", level=ErrorLevels.WARNING, object_id="test-id"
        )

        registry.register_registry_entry(entry)

        assert len(registry.errors) == 1
        assert registry.errors[0] == entry

    def test_register_error_minimal(self) -> None:
        """Test register_error convenience method with minimal parameters."""
        registry = ErrorRegistry()

        registry.register_error(message="Test error", level=ErrorLevels.WARNING)

        assert len(registry.errors) == 1
        assert registry.errors[0].message == "Test error"
        assert registry.errors[0].level == ErrorLevels.WARNING
        assert registry.errors[0].object_id is None
        assert registry.errors[0].exception is None
        assert registry.errors[0].element is None
        assert registry.errors[0].xpath is None
        assert registry.errors[0].line is None
        assert registry.errors[0].column is None

    def test_register_error_with_location(self) -> None:
        """Test that register_error forwards the source location onto the entry."""
        registry = ErrorRegistry()

        registry.register_error(
            message="Test error",
            level=ErrorLevels.ERROR,
            element="Nozzle",
            xpath="/PlantModel/Equipment[2]/Nozzle[1]",
            line=3140,
            column=17,
        )

        assert registry.errors[0].element == "Nozzle"
        assert registry.errors[0].xpath == "/PlantModel/Equipment[2]/Nozzle[1]"
        assert registry.errors[0].line == 3140
        assert registry.errors[0].column == 17

    def test_register_error_with_string_level(self) -> None:
        """Test register_error with string literal level."""
        registry = ErrorRegistry()

        registry.register_error(message="Test error", level="error")

        assert len(registry.errors) == 1
        assert registry.errors[0].message == "Test error"
        assert registry.errors[0].level == "error"

    def test_string_level_is_normalised_to_the_enum(self) -> None:
        """Test that an entry reports the same type whichever way its level was given.

        The loaders disagree on this: the tree-reference loaders pass string literals while the
        Proteus parser passes enum members. Comparisons work either way because `ErrorLevels` is a
        `StrEnum`, so the difference only surfaces on enum-only attributes such as `.name`.
        """
        registry = ErrorRegistry()

        registry.register_error(message="From a string", level="error")
        registry.register_error(message="From the enum", level=ErrorLevels.ERROR)

        assert [type(entry.level) for entry in registry.errors] == [ErrorLevels, ErrorLevels]
        assert all(entry.level.name == "ERROR" for entry in registry.errors)

    def test_unknown_level_raises(self) -> None:
        """Test that a level outside the enum is rejected rather than stored as-is."""
        registry = ErrorRegistry()

        with pytest.raises(ValueError):
            registry.register_error(message="Test error", level="catastrophic")

    def test_register_error_full(self) -> None:
        """Test register_error convenience method with all parameters."""
        registry = ErrorRegistry()
        exception = ValueError("Test exception")

        registry.register_error(
            message="Test error",
            level=ErrorLevels.ERROR,
            object_id="test-id-123",
            exception=exception,
        )

        assert len(registry.errors) == 1
        assert registry.errors[0].message == "Test error"
        assert registry.errors[0].level == ErrorLevels.ERROR
        assert registry.errors[0].object_id == "test-id-123"
        assert registry.errors[0].exception == exception

    def test_register_error_multiple(self) -> None:
        """Test registering multiple errors using convenience method."""
        registry = ErrorRegistry()

        registry.register_error("First error", ErrorLevels.INFO)
        registry.register_error("Second error", ErrorLevels.WARNING, object_id="id-1")
        registry.register_error("Third error", ErrorLevels.ERROR)

        assert len(registry.errors) == 3
        assert registry.errors[0].message == "First error"
        assert registry.errors[1].message == "Second error"
        assert registry.errors[1].object_id == "id-1"
        assert registry.errors[2].message == "Third error"

    def test_register_registry_entry_internal_parser_error(self) -> None:
        """Test that InternalParserError is reraised when using register_registry_entry."""
        registry = ErrorRegistry()
        internal_error = InternalParserError("Internal error")
        entry = ErrorRegistryEntry(
            message="Internal error occurred", level=ErrorLevels.CRITICAL, exception=internal_error
        )

        with pytest.raises(InternalParserError, match="Internal error"):
            registry.register_registry_entry(entry)

        # Error should still be registered
        assert len(registry.errors) == 1

    def test_register_error_internal_parser_error(self) -> None:
        """Test that InternalParserError is reraised when using register_error convenience method."""
        registry = ErrorRegistry()
        internal_error = InternalParserError("Internal error")

        with pytest.raises(InternalParserError, match="Internal error"):
            registry.register_error(
                message="Internal error occurred",
                level=ErrorLevels.CRITICAL,
                exception=internal_error,
            )

        # Error should still be registered
        assert len(registry.errors) == 1

    def test_get_errors_all(self) -> None:
        """Test getting all errors without filter."""
        registry = ErrorRegistry()
        entries = [
            ErrorRegistryEntry("Info message", ErrorLevels.INFO),
            ErrorRegistryEntry("Warning message", ErrorLevels.WARNING),
            ErrorRegistryEntry("Error message", ErrorLevels.ERROR),
        ]

        for entry in entries:
            registry.register_registry_entry(entry)

        all_errors = registry.get_errors()
        assert len(all_errors) == 3
        assert all_errors == entries

    def test_get_errors_filtered(self) -> None:
        """Test getting errors filtered by level."""
        registry = ErrorRegistry()
        entries = [
            ErrorRegistryEntry("Info message", ErrorLevels.INFO),
            ErrorRegistryEntry("Warning message", ErrorLevels.WARNING),
            ErrorRegistryEntry("Error message", ErrorLevels.ERROR),
            ErrorRegistryEntry("Critical message", ErrorLevels.CRITICAL),
        ]

        for entry in entries:
            registry.register_registry_entry(entry)

        # Test filtering for ERROR and CRITICAL
        filtered_errors = registry.get_errors([ErrorLevels.ERROR, ErrorLevels.CRITICAL])
        assert len(filtered_errors) == 2
        assert all(
            error.level in [ErrorLevels.ERROR, ErrorLevels.CRITICAL] for error in filtered_errors
        )

    def test_get_errors_empty_filter(self) -> None:
        """Test getting errors with empty filter list."""
        registry = ErrorRegistry()
        entry = ErrorRegistryEntry("Test message", ErrorLevels.INFO)
        registry.register_registry_entry(entry)

        filtered_errors = registry.get_errors([])
        assert len(filtered_errors) == 0
