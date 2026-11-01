"""Unit tests for `ElementBuilder._compose_without_unusable_values`.

Driven directly rather than through a document: pydantic reports a list-typed *data*
attribute's bad entries as several blamed locations on one field, and that is the shape the
removal logic has to get right. An object whose own attribute is wrong is rebuilt by its own
builder instead, so a DEXPI file cannot easily produce the multi-index case.
"""

import pytest
from pydantic import ValidationError

from pydexpi.loaders.error_registry import ErrorRegistry
from pydexpi.loaders.json_serializer import JsonDeserializationElement
from pydexpi.loaders.tree_ref_base.loader import ElementBuilder
from pydexpi.pydexpi_classes.pydexpi_classes import MultiLanguageString, SingleLanguageString

_MLS_URI = "https://pyDEXPI.org/schemas/pydexpi_2_0/MultiLanguageString"


def _builder(strict: bool = False) -> ElementBuilder:
    element = JsonDeserializationElement({"uri": _MLS_URI, "id": "mls-1"})
    return ElementBuilder(element, {}, ErrorRegistry(), strict=strict)


def _text(value: str) -> SingleLanguageString:
    return SingleLanguageString(language="en", value=value)


def test_every_blamed_list_index_is_dropped_and_no_valid_sibling_is():
    """Two bad entries in one list cost exactly those two.

    The removal used to run once per blamed location against a list it was also mutating.
    Dropping index 1 renumbers index 3 to 2, so the second removal either took a valid
    sibling or fell out of range and left the offending entry in the object -- and since the
    blamed locations arrive as a `set`, which of those you got was not deterministic.

    Five entries, bad at 1 and 3. Removing 1 first renumbers 3 to 2, so the second removal
    takes index 3 -- which is now the *valid* entry ``e``:

        per-location:  [a, 1, c, 2, e]  ->  [a, c, 2]     e lost, 2 retained
        one pass:      [a, 1, c, 2, e]  ->  [a, c, e]

    The retry loop then drops the surviving ``2`` on its next pass, so the object ends up
    valid either way -- which is why this is silent. ``e`` never comes back.
    """
    kwargs = {"singleLanguageStrings": [_text("a"), 1, _text("c"), 2, _text("e")]}
    with pytest.raises(ValidationError) as excinfo:
        MultiLanguageString(**kwargs)

    rebuilt = _builder()._compose_without_unusable_values(
        MultiLanguageString, kwargs, excinfo.value
    )

    assert rebuilt is not None
    assert [item.value for item in rebuilt.singleLanguageStrings] == ["a", "c", "e"]


def test_the_loss_is_reported():
    """Dropping a value silently would be worse than rejecting the object."""
    kwargs = {"singleLanguageStrings": [_text("a"), 1]}
    with pytest.raises(ValidationError) as excinfo:
        MultiLanguageString(**kwargs)

    builder = _builder()
    builder._compose_without_unusable_values(MultiLanguageString, kwargs, excinfo.value)

    messages = [entry.message for entry in builder._error_registry.get_errors()]
    assert any(
        "cannot represent" in message and "singleLanguageStrings" in message for message in messages
    ), messages


def test_strict_leaves_the_original_error_standing():
    """Under strict the object is rejected rather than degraded."""
    kwargs = {"singleLanguageStrings": [_text("a"), 1]}
    with pytest.raises(ValidationError) as excinfo:
        MultiLanguageString(**kwargs)

    assert (
        _builder(strict=True)._compose_without_unusable_values(
            MultiLanguageString, kwargs, excinfo.value
        )
        is None
    )
