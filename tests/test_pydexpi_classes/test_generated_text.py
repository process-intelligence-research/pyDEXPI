"""The generated classes carry DEXPI's documentation as written, not HTML-escaped.

The class generator used to render its templates with HTML autoescaping, so every ``&``, ``<``,
``>`` and quote reached the docstrings and field descriptions as an entity: "P&amp;ID", a tag
prefix of "&#34;P&#34;" (pyDEXPI-builder#24). Descriptions surface in JSON schemas and in the MCP
server's class catalogue, which used to ``html.unescape`` them to cope.
"""

import inspect
import re

import pytest

from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes.core import diagram
from pydexpi.pydexpi_classes.plant import enumerations

ENTITY = re.compile(r"&(#\d+|#x[0-9a-fA-F]+|amp|lt|gt|quot|apos);")

CLASSES = [
    cls
    for cls in vars(pydexpi_classes).values()
    if inspect.isclass(cls) and cls.__module__ == pydexpi_classes.__name__
]


def test_no_class_docstring_is_html_escaped():
    escaped = [cls.__name__ for cls in CLASSES if ENTITY.search(cls.__dict__.get("__doc__") or "")]

    assert escaped == []


def test_no_field_description_is_html_escaped():
    escaped = [
        f"{cls.__name__}.{name}"
        for cls in CLASSES
        for name, field in getattr(cls, "model_fields", {}).items()
        if ENTITY.search(field.description or "")
    ]

    assert escaped == []


@pytest.mark.parametrize("module", [diagram, enumerations])
def test_package_docstrings_are_not_html_escaped(module):
    assert not ENTITY.search(module.__doc__ or "")


def test_the_text_is_there():
    """Not vacuous: the characters that used to be escaped are present, unescaped."""
    described = "\n".join(
        field.description or ""
        for cls in CLASSES
        for field in getattr(cls, "model_fields", {}).values()
    )

    assert '"P4714-A"' in described
    assert "P&ID" in described


# ---------------------------------------------------------------------------
# "As written" includes what the specification gets wrong
# ---------------------------------------------------------------------------


def _description(cls: type) -> str:
    return " ".join((cls.__dict__.get("__doc__") or "").split())


def test_one_description_is_shared_and_it_is_the_specifications_copy():
    """DEXPI 2.0.1 gives ``GeneratingDCPower`` the description of ``GeneratingACPower``: a
    class that generates direct current "produces alternating current electrical energy"
    (``Process.py`` L3497-3502 at tag ``V2.0.1``; erratum 8 of
    ``data/dexpi_process_examples/ERRATA.md``). The classes are generated, so the sentence is
    here as the specification has it and reaches every reader of a class description: the
    ``label_description`` of a graph node, the MCP server's ``describe_dexpi_class``. It is not
    corrected by hand, which a regeneration would revert.

    The pair is the only one among all generated classes. When this fails, a regeneration
    brought another text: if the specification corrected it, strike the erratum.
    """
    by_description: dict[str, list[str]] = {}
    for cls in CLASSES:
        if _description(cls):
            by_description.setdefault(_description(cls), []).append(cls.__name__)

    assert [names for names in by_description.values() if len(names) > 1] == [
        ["GeneratingACPower", "GeneratingDCPower"]
    ]
    assert _description(pydexpi_classes.GeneratingDCPower) == (
        "This SupplyingElectricalEnergy process produces alternating current electrical "
        "energy from mechanical energy."
    )
    # The attributes follow the names, not the text: only the AC generator has a frequency.
    assert "frequency" in pydexpi_classes.GeneratingACPower.model_fields
    assert "frequency" not in pydexpi_classes.GeneratingDCPower.model_fields


def test_one_step_description_names_a_supertype_the_class_does_not_have():
    """``Flaring`` is described as "This SupplyingThermalEnergy process" and derives from
    ``ProcessStep`` (``Process.py`` L1276-1281 at tag ``V2.0.1``; the same erratum). Of the
    step descriptions that open by naming a class, it is the only one whose class is not that
    class. ``SupplyingThermalEnergy`` itself is no ``SupplyingEnergy``, which 2.0.1 added above
    its electrical and mechanical siblings only (L3643 beside L3446 and L3527).
    """
    opens_by_naming = {}
    for cls in CLASSES:
        named = re.match(r"This (\w+) ", _description(cls))
        other = getattr(pydexpi_classes, named.group(1), None) if named else None
        if issubclass(cls, pydexpi_classes.ProcessStep) and inspect.isclass(other):
            opens_by_naming[cls] = other

    assert len(opens_by_naming) == 49
    assert {
        cls.__name__: other.__name__
        for cls, other in opens_by_naming.items()
        if not issubclass(cls, other)
    } == {"Flaring": "SupplyingThermalEnergy"}
    assert pydexpi_classes.Flaring.__mro__[1] is pydexpi_classes.ProcessStep

    supplying = pydexpi_classes.SupplyingEnergy
    assert issubclass(pydexpi_classes.SupplyingElectricalEnergy, supplying)
    assert issubclass(pydexpi_classes.SupplyingMechanicalEnergy, supplying)
    assert not issubclass(pydexpi_classes.SupplyingThermalEnergy, supplying)
