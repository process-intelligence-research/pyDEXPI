"""Shared helpers for loader tests.

`normalize_file` reduces a DEXPI XML file to a form that can be compared across serializers:
ids stripped, insignificant whitespace removed, and elements sorted. It is therefore insensitive
to element ordering and to generated ids."""

from pydexpi.loaders.xml_parsing import parse_xml_file


def _normalize_whitespace(elem):
    """Remove insignificant whitespace from text and tail."""
    if elem.text:
        elem.text = elem.text.strip()
    else:
        elem.text = None

    if elem.tail:
        elem.tail = elem.tail.strip()
    else:
        elem.tail = None

    for child in elem:
        _normalize_whitespace(child)


def _remove_id_attributes(element):
    """Remove 'id' attributes from all elements."""
    if "id" in element.attrib:
        del element.attrib["id"]

    for child in element:
        _remove_id_attributes(child)


def _sort_xml(element):
    element[:] = sorted(element, key=lambda e: (e.tag, sorted(e.attrib.items())))

    for child in element:
        _sort_xml(child)


def normalize_file(input_file):
    root = parse_xml_file(input_file).getroot()

    _remove_id_attributes(root)
    _normalize_whitespace(root)
    _sort_xml(root)

    return root
