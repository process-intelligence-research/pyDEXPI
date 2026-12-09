"""The fields of a generated class that hold a type JSON has no value of (#38).

JSON has no number for a NaN or an infinity and no date-time type, so such a value is a string
in a JSON document, and what says what the string stands for is the field it sits in: ``"NaN"``
is a NaN in ``PhysicalQuantity.value`` and three letters in ``Tank.tagName``. A reader that
builds no model -- ``FormatConverter``, behind ``pydexpi convert --fast`` -- has only the string
and the class, and asks here.
"""

from __future__ import annotations

import typing
from datetime import datetime
from typing import Any

from pydantic import TypeAdapter, ValidationError

from pydexpi.toolkits.base_model_utils import class_cache

__all__ = ["datetime_fields", "number_fields", "read_datetime"]


def _annotation_members(annotation: Any) -> set[Any]:
    """The types an annotation admits, at any depth of its unions and lists."""
    arguments = typing.get_args(annotation)
    if not arguments:
        return {annotation}
    return set().union(*(_annotation_members(argument) for argument in arguments))


@class_cache
def number_fields(dexpi_class: type) -> frozenset[str]:
    """The fields of a generated class that hold a float and never a string.

    A number that is not finite is a string in a JSON document (`non_finite_token`), and what
    says that the string is that number is the field it sits in: ``"NaN"`` is a NaN in
    ``PhysicalQuantity.value`` and three letters in ``Tank.tagName``. No generated class has a
    field that takes both, which ``tests/test_loaders/test_value_codec.py`` holds a
    regeneration to; one that did, or an untyped one, is not listed here, and its string is
    left for validation to read.

    Parameters
    ----------
    dexpi_class : type
        A generated class or data type.

    Returns
    -------
    frozenset[str]
        The names of its fields whose annotation admits a ``float``, alone or in a list or a
        union, and admits neither ``str`` nor ``Any``.
    """
    return _fields_holding(dexpi_class, float)


@class_cache
def datetime_fields(dexpi_class: type) -> frozenset[str]:
    """The fields of a generated class that hold a date and time and never a string.

    JSON has no date-time type, so such a value is a string in a JSON document, and what says
    that the string is a date and time is the field it sits in, as for `number_fields`. Today
    only ``EngineeringModel.exportDateTime``.

    Parameters
    ----------
    dexpi_class : type
        A generated class or data type.

    Returns
    -------
    frozenset[str]
        The names of its fields whose annotation admits a ``datetime``, alone or in a list or a
        union, and admits neither ``str`` nor ``Any``. The DEXPI XML writer reads a single
        value only; no generated class has a list of date and times.
    """
    return _fields_holding(dexpi_class, datetime)


def _fields_holding(dexpi_class: type, kind: type) -> frozenset[str]:
    """The fields of *dexpi_class* whose annotation admits *kind* and neither ``str`` nor
    ``Any``, at any depth of its unions and lists."""
    try:
        hints = typing.get_type_hints(dexpi_class)
    except (NameError, TypeError):
        return frozenset()
    found = set()
    for name in getattr(dexpi_class, "model_fields", {}):
        members = _annotation_members(hints.get(name))
        if kind in members and str not in members and Any not in members:
            found.add(name)
    return frozenset(found)


#: Reads a string into a date and time as a generated class's ``datetime`` field does.
_DATETIME = TypeAdapter(datetime)


def read_datetime(text: str) -> datetime | str:
    """The date and time *text* spells, read as a generated class's ``datetime`` field reads
    it, or *text* itself when it spells none."""
    try:
        return _DATETIME.validate_python(text)
    except ValidationError:
        return text
