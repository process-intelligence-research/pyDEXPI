"""Every JSON reply of the MCP server as strict JSON (#36).

A DEXPI ``Double`` is an ``xsd:double``, so a loaded model may hold a NaN or an infinity, in a
coordinate or an angle, and pyDEXPI keeps it. ``json.dumps`` writes Python's bare ``NaN`` or
``Infinity`` for such a number, which is not JSON: a client that parses strictly loses the whole
reply. `to_json` spells it as pyDEXPI's JSON serializer does (`value_codec.spell_non_finite`),
at any depth of lists, tuples and dicts, and as a dict key, where ``json.dumps`` writes the same
word. A reply that holds no such number is written byte for byte as ``json.dumps`` writes it.
"""

from __future__ import annotations

import json
import math
from typing import Any

from pydexpi.loaders.json_serializer import non_finite_token
from pydexpi.loaders.value_codec import spell_non_finite

__all__ = ["to_json"]


def to_json(value: Any) -> str:
    """Return *value* as strict JSON, a float that is not finite spelled as its token.

    Parameters
    ----------
    value : Any
        What ``json.dumps`` takes: ``None``, a ``str``, a number, a ``bool``, and lists, tuples
        and dicts of them. An extension's item fields (`register_item_fields`) and an error's
        ``reason`` are written through it too, so it takes all of these.

    Returns
    -------
    str
        The JSON text as ``json.dumps`` writes it, with ``"NaN"``, ``"Infinity"`` and
        ``"-Infinity"`` where it would write a bare token.

    Raises
    ------
    ValueError
        If a float that is not finite is still left unspelled; ``allow_nan=False`` keeps the
        reply from carrying it bare. A number type that is no ``float`` subclass, such as numpy's
        ``float32``, is refused by ``json.dumps`` with a ``TypeError`` before, as it always was.
    """
    return json.dumps(_spelled(value), allow_nan=False)


def _spelled(value: Any) -> Any:
    """*value* with a tuple as the list ``json.dumps`` writes it as, and every float that is not
    finite, as an item or a dict key, spelled as its token."""
    if isinstance(value, list | tuple):
        return [_spelled(item) for item in value]
    if isinstance(value, dict):
        return {_key(key): _spelled(item) for key, item in value.items()}
    return spell_non_finite(value)


def _key(key: Any) -> Any:
    # json.dumps writes a float key as its repr's word, "NaN" for a NaN, unless allow_nan is off.
    return key if not isinstance(key, float) or math.isfinite(key) else non_finite_token(key)
