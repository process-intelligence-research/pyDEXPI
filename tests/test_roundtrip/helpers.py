"""Shared machinery for the format-fidelity round-trip tests.

The round-trip tests all assert the same invariant in different ways, so the
comparison logic lives here rather than being restated per test:

    load(export(load(x))) == load(x)

Two notions of equality are used, and they are not interchangeable:

* **Byte equality** of the serialized text. This is the stricter of the two and
  the one that catches attribute-ordering and formatting drift. It is only
  meaningful between two *exports*, never against the original input file --
  pyDEXPI is not a lossless text transformer and does not claim to be.
* **Semantic equality** of the loaded models, computed with
  :func:`pydexpi.diff.id_diff` rather than a bespoke comparator, so that the
  round-trip tests and the diff engine agree on what "equal" means.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydexpi.diff import id_diff
from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer

if TYPE_CHECKING:
    from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel


@dataclass(frozen=True)
class Format:
    """A serialization format under test.

    Attributes
    ----------
    name : str
        Short identifier, used as the pytest parameter id.
    serializer : type
        The serializer class. A *fresh instance* is created for every export
        and every load so that no object registry or error registry is shared
        between the two halves of a round-trip -- sharing one would let state
        leak across the boundary the test is trying to measure.
    """

    name: str
    serializer: type

    def export(self, model: EngineeringModel) -> str:
        """Serialize *model* to a string using a fresh serializer instance."""
        return self.serializer().export_to_string(model)

    def load(self, text: str) -> EngineeringModel:
        """Deserialize *text* into a model using a fresh serializer instance."""
        return self.serializer().load_from_string(text)


DEXPI_XML = Format("xml", DexpiXmlSerializer)
JSON = Format("json", JsonSerializer)

#: Every writable format. Proteus XML is deliberately absent: its export path
#: raises ``NotImplementedError`` (discontinued in v1.2.0), so it is a load-only
#: format and cannot participate in a symmetric round-trip. See
#: ``test_proteus_export_is_not_supported`` for the test that pins that down.
WRITABLE_FORMATS = [DEXPI_XML, JSON]

#: All ordered pairs of distinct writable formats, for cross-format tests.
FORMAT_PAIRS = [(a, b) for a in WRITABLE_FORMATS for b in WRITABLE_FORMATS if a is not b]


def describe_diff(model_a: EngineeringModel, model_b: EngineeringModel) -> str:
    """Return a short, readable summary of the differences between two models.

    Used to build assertion messages. A failing round-trip otherwise reports
    only ``assert False``, which says nothing about *what* was lost.

    Parameters
    ----------
    model_a, model_b : EngineeringModel
        The models to compare.

    Returns
    -------
    str
        A human-readable summary listing counts per diff category and the
        first few individual changes.
    """
    diff = id_diff(model_a, model_b)
    if not diff.has_changes:
        return "no differences"

    lines = [
        (
            f"added={len(diff.added_objects)} removed={len(diff.removed_objects)} "
            f"modified={len(diff.modified_objects)} moved={len(diff.moved_objects)}"
        )
    ]
    for category, changes in (
        ("added", diff.added_objects),
        ("removed", diff.removed_objects),
        ("modified", diff.modified_objects),
        ("moved", diff.moved_objects),
    ):
        lines.extend(f"  {category}: {change}" for change in changes[:3])
        if len(changes) > 3:
            lines.append(f"  {category}: ... and {len(changes) - 3} more")
    return "\n".join(lines)


def assert_semantically_equal(
    model_a: EngineeringModel, model_b: EngineeringModel, context: str
) -> None:
    """Assert that two models are semantically equal under id-based diffing.

    Parameters
    ----------
    model_a, model_b : EngineeringModel
        The models to compare.
    context : str
        Description of the round-trip being checked, included in the failure
        message so a parametrised failure identifies itself.

    Raises
    ------
    AssertionError
        If the diff engine reports any change between the two models.
    """
    diff = id_diff(model_a, model_b)
    assert not diff.has_changes, (
        f"{context}: models differ after round-trip\n{describe_diff(model_a, model_b)}"
    )


def assert_stable_roundtrip(
    model: EngineeringModel, fmt: Format, expected: EngineeringModel | None = None
) -> str:
    """Assert that *model* survives a round-trip through *fmt* unchanged.

    Checks both halves of the fidelity promise: the re-export is byte-identical
    to the first export, and the reloaded model is semantically equal to the
    one that produced it.

    Parameters
    ----------
    model : EngineeringModel
        The model to round-trip.
    fmt : Format
        The format to round-trip through.
    expected : EngineeringModel or None, optional
        What the reload should equal, when that is not *model* itself. DEXPI XML maps ids
        onto the ones its schema accepts as it writes them, so a model whose ids the
        schema rejects comes back with the mapped spelling and nothing else changed.

    Returns
    -------
    str
        The serialized text, so callers can chain further assertions on it.
    """
    first = fmt.export(model)
    reloaded = fmt.load(first)
    second = fmt.export(reloaded)

    assert first == second, (
        f"{fmt.name}: re-export is not byte-identical to the first export "
        f"({len(first)} vs {len(second)} chars)"
    )
    assert_semantically_equal(model if expected is None else expected, reloaded, fmt.name)
    return first


def assert_stable_cross_format(model: EngineeringModel, source: Format, via: Format) -> None:
    """Assert that a detour through *via* does not perturb the *source* format.

    This is the composed invariant that the per-module serializer tests cannot
    see: exporting to *source*, converting through *via*, and exporting to
    *source* again must reproduce the original *source* text exactly.

    Parameters
    ----------
    model : EngineeringModel
        The model to round-trip.
    source : Format
        The format whose text representation must be preserved.
    via : Format
        The intermediate format to detour through.
    """
    source_text = source.export(model)
    intermediate = via.load(via.export(source.load(source_text)))
    source_text_again = source.export(intermediate)

    context = f"{source.name} -> {via.name} -> {source.name}"
    assert source_text == source_text_again, (
        f"{context}: round-trip is not byte-identical "
        f"({len(source_text)} vs {len(source_text_again)} chars)"
    )
    assert_semantically_equal(model, intermediate, context)
