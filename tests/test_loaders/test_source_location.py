"""Unit tests for the source location helpers in pydexpi.loaders.source_location."""

import pytest
from lxml import etree

from pydexpi.loaders.source_location import (
    escape_json_pointer_token,
    join_json_pointer,
    source_location_from_xml_element,
    source_location_from_xml_syntax_error,
)
from pydexpi.loaders.xml_parsing import parse_xml_string


class TestSourceLocationFromXmlElement:
    """Test deriving a location from an XML element."""

    def test_element_reports_tag_line_and_path(self) -> None:
        """Test that a parsed element yields a complete location."""
        root = parse_xml_string(
            "<PlantModel>\n<Equipment/>\n<Equipment><Nozzle/></Equipment>\n</PlantModel>"
        )
        nozzle = root[1][0]

        location = source_location_from_xml_element(nozzle)

        assert location.element == "Nozzle"
        assert location.xpath == "/PlantModel/Equipment[2]/Nozzle"
        assert location.line == 3
        # XML parsers report a position per document, not per element.
        assert location.column is None

    def test_element_built_in_memory_has_no_line(self) -> None:
        """Test that an element that was never parsed reports what it can and no line."""
        element = etree.Element("Nozzle")

        location = source_location_from_xml_element(element)

        assert location.element == "Nozzle"
        assert location.xpath == "/Nozzle"
        assert location.line is None


class TestSourceLocationFromXmlSyntaxError:
    """Test deriving a location from a well-formedness error."""

    def test_reports_line_and_column(self) -> None:
        """Test that a syntax error yields the position at which parsing failed."""
        with pytest.raises(etree.XMLSyntaxError) as exc_info:
            parse_xml_string("<root>\n<unclosed>")

        location = source_location_from_xml_syntax_error(exc_info.value)

        assert location.line == 2
        # This is the only place a column is available at all.
        assert location.column is not None


class TestJsonPointers:
    """Test JSON Pointer construction as specified by RFC 6901."""

    @pytest.mark.parametrize(
        ("token", "expected"),
        [
            ("plain", "plain"),
            ("with/slash", "with~1slash"),
            ("with~tilde", "with~0tilde"),
            # The tilde introduced by escaping the slash must not be escaped again.
            ("~/", "~0~1"),
        ],
    )
    def test_escape_token(self, token: str, expected: str) -> None:
        """Test that reserved characters are escaped, and in the right order."""
        assert escape_json_pointer_token(token) == expected

    def test_join_appends_and_escapes(self) -> None:
        """Test that joining escapes names but leaves indices alone."""
        assert join_json_pointer("", "composition", "nozzles", 0) == "/composition/nozzles/0"
        assert join_json_pointer("/data", "odd/name") == "/data/odd~1name"
