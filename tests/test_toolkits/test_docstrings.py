"""Tests for pydexpi.toolkits.docstrings."""

import pytest

from pydexpi.toolkits.docstrings import first_sentence


@pytest.mark.parametrize(
    ("doc", "expected"),
    [
        ("", ""),
        ("One sentence.", "One sentence."),
        ("First. Second.", "First."),
        ("Wrapped\nover lines. Next.", "Wrapped over lines."),
        ("Uses e.g. an abbreviation. Next.", "Uses e.g. an abbreviation."),
        ("Paragraph one\n\nParagraph two.", "Paragraph one"),
        ("Adds a batch. More.", "Adds a batch."),
        ("No full stop", "No full stop"),
    ],
)
def test_first_sentence(doc, expected):
    assert first_sentence(doc) == expected
