"""Fidelity of the direct (unvalidated) conversion path against the validated one.

``FormatConverter`` converts between tree-reference formats by wiring a
deserialization element straight to a serialization element, bypassing pyDEXPI
class construction and pydantic validation. Being faster is only useful if it
also agrees with the validated route, and today it does not.

These tests are **skipped** until ``FormatConverter`` exists in the package. The skip is
keyed on the import rather than hard-coded, so the tests activate by themselves
in the commit that lands it instead of waiting to be remembered.
"""

from __future__ import annotations

import pytest

from pydexpi.loaders.json_serializer import JsonSerializationElement, JsonSerializer
from pydexpi.loaders.xml_serializer import DexpiXmlDeserializationElement
from tests.test_roundtrip.conftest import REFERENCE_PID_XML

try:
    from pydexpi.loaders.tree_ref_base import FormatConverter
except ImportError:
    FormatConverter = None

requires_format_converter = pytest.mark.skipif(
    FormatConverter is None,
    reason="FormatConverter is not available yet",
)


def _direct_xml_to_json(xml_text: str) -> str:
    """Convert *xml_text* to JSON through ``FormatConverter``, building no model."""
    element = DexpiXmlDeserializationElement.load_from_string(xml_text)
    return (
        FormatConverter(JsonSerializationElement).convert_deser_to_ser(element).export_to_string()
    )


@requires_format_converter
@pytest.mark.xfail(
    reason="the direct and validated conversion routes produce different documents "
    "(1,612 vs 298 ids)",
    strict=True,
)
def test_direct_conversion_matches_validated_conversion(reference_pid_xml_text: str):
    """The two XML-to-JSON routes produce the same document.

    Whether the *validated* route or the *direct* route is the correct output is
    a question still to settle; this test only asserts that pyDEXPI has one
    answer rather than two.
    """
    from pydexpi.loaders.public import load_xml_file

    validated = JsonSerializer().export_to_string(load_xml_file(REFERENCE_PID_XML))
    direct = _direct_xml_to_json(reference_pid_xml_text)
    assert validated == direct


@requires_format_converter
def test_direct_conversion_output_reloads(reference_pid_xml_text: str):
    """JSON produced by the direct route loads back into a pyDEXPI model.

    Weaker than byte agreement and independent of it: even while the routes disagree,
    the direct route's output must at least be readable by the validated loader,
    otherwise ``--fast`` produces files that pyDEXPI itself cannot open.
    """
    model = JsonSerializer().load_from_string(_direct_xml_to_json(reference_pid_xml_text))
    assert model is not None


@requires_format_converter
def test_direct_conversion_is_deterministic(reference_pid_xml_text: str):
    """Converting the same input twice through the direct route gives one output.

    Written as an xfail and un-marked once it started passing: the
    direct route never builds pyDEXPI objects, so the fresh uuid4 ids that make
    the *validated* route irreproducible are never minted here. Determinism is
    the half of the question that is settled; whether the two routes agree with each
    other is not, and stays xfailed above.
    """
    first = _direct_xml_to_json(reference_pid_xml_text)
    second = _direct_xml_to_json(reference_pid_xml_text)
    assert first == second
