"""Unit tests for the XML parsing entry points in pydexpi.loaders.xml_parsing."""

import pytest
from lxml import etree

from pydexpi.loaders.xml_parsing import (
    create_xml_parser,
    parse_xml_bytes,
    parse_xml_string,
)


class TestCreateXmlParser:
    """Test the hardened parser factory."""

    def test_returns_a_fresh_parser_each_time(self) -> None:
        """Test that parsers are not shared, as they accumulate state."""
        assert create_xml_parser() is not create_xml_parser()

    def test_external_entities_are_not_resolved(self) -> None:
        """Test that an external entity is left unexpanded rather than fetched.

        This is the XXE protection: the reference survives as an entity node, so the file it points
        at is never read into the document.
        """
        xxe = (
            b'<!DOCTYPE root [<!ENTITY payload SYSTEM "file:///etc/passwd">]><root>&payload;</root>'
        )

        root = etree.fromstring(xxe, create_xml_parser())

        assert root.text is None
        assert [type(node).__name__ for node in root] == ["_Entity"]

    def test_nested_entities_are_not_expanded(self) -> None:
        """Test that recursively nested entities do not expand, which is the billion laughs case."""
        nested = (
            b"<!DOCTYPE root ["
            b'<!ENTITY a "xxxxxxxxxx">'
            b'<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
            b'<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">'
            b"]><root>&c;</root>"
        )

        root = etree.fromstring(nested, create_xml_parser())

        assert not root.text

    def test_element_iteration_skips_non_element_nodes(self) -> None:
        """Test that the idiom used to walk children yields only elements.

        lxml, unlike the standard library, yields comments and processing instructions when
        iterating over an element's children, and the hardened parser adds unexpanded entity nodes
        to that list. Traversal that expects element tags filters all three by asking for elements.
        """
        xml = (
            b'<!DOCTYPE root [<!ENTITY payload "text">]>'
            b"<root><!-- note -->&payload;<child/><?target value?></root>"
        )

        root = etree.fromstring(xml, create_xml_parser())

        assert [type(node).__name__ for node in root] == [
            "_Comment",
            "_Entity",
            "_Element",
            "_ProcessingInstruction",
        ]
        assert [node.tag for node in root.iterchildren(tag=etree.Element)] == ["child"]


class TestParseXml:
    """Test the string and byte parse entry points."""

    def test_parse_string_with_encoding_declaration(self) -> None:
        """Test that a decoded string carrying an encoding declaration can be parsed at all."""
        root = parse_xml_string('<?xml version="1.0" encoding="UTF-8"?><root/>')
        assert root.tag == "root"

    def test_parse_string_ignores_stale_encoding_declaration(self) -> None:
        """Test that a stale declaration does not reinterpret the freshly encoded bytes.

        A string has already been decoded, so its declaration no longer describes its bytes.
        Honouring it would silently mangle non-ASCII text rather than raise.
        """
        xml = '<?xml version="1.0" encoding="ISO-8859-1"?><root name="café"/>'
        root = parse_xml_string(xml)
        assert root.get("name") == "café"

    def test_parse_bytes_honours_encoding_declaration(self) -> None:
        """Test that raw bytes are decoded according to what the document declares."""
        xml = '<?xml version="1.0" encoding="ISO-8859-1"?><root name="café"/>'
        root = parse_xml_bytes(xml.encode("iso-8859-1"))
        assert root.get("name") == "café"

    def test_parse_string_raises_on_malformed_xml(self) -> None:
        """Test that malformed content raises a syntax error."""
        with pytest.raises(etree.XMLSyntaxError):
            parse_xml_string("<root><unclosed>")
