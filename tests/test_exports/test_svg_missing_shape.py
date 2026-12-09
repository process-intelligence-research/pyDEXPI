"""A drawing whose symbol's shape did not load is drawn without that symbol (#64).

A strict load refuses a `Shape` it cannot read, here one without its ``SymbolRegistrationNumber``,
and every `ShapeUsage` of it keeps ``shape=None``. Its primitives are unknown, so the symbol is
left out, with a DEBUG record naming it, and the rest of the drawing is drawn. The load recorded
the refused shape and validation reports the usage, so the library logs no louder.
"""

import logging
import re
from collections import Counter
from functools import cache
from pathlib import Path

import pytest
from lxml import etree

from pydexpi.exports.svg_export import DrawDiagram, DrawShapeUsage
from pydexpi.loaders.public import load_xml_bytes
from pydexpi.pydexpi_classes import (
    EngineeringModel,
    Nozzle,
    RepresentationTypeGroup,
    ShapeUsage,
)
from pydexpi.toolkits import nozzle_drawing, style_toolkit
from pydexpi.toolkits.display_name import get_tag
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

REFERENCE = Path(__file__).resolve().parents[2] / "data" / "dexpi_2_0_1" / "reference_pid.xml"
REGISTRATION = re.compile(rb'<Data property="SymbolRegistrationNumber">.*?</Data>', re.S)


@cache
def _source() -> bytes:
    return REFERENCE.read_bytes()


def _loaded(*, every_shape: bool) -> EngineeringModel:
    """The 2.0.1 reference P&ID, read with the first shape, or every shape, unreadable."""
    raw = _source()
    broken = REGISTRATION.sub(b"", raw, count=0 if every_shape else 1)
    return load_xml_bytes(broken)


def _shapeless(model: EngineeringModel) -> list[ShapeUsage]:
    return [
        usage for usage in get_all_instances_in_model(model, (ShapeUsage,)) if usage.shape is None
    ]


def test_the_drawing_is_drawn_without_the_one_symbol(caplog):
    model = _loaded(every_shape=False)
    [usage] = _shapeless(model)
    intact = DrawDiagram(load_xml_bytes(_source()).diagram).draw_svg()

    with caplog.at_level(logging.DEBUG, logger="pydexpi.exports.svg_export"):
        drawn = DrawDiagram(model.diagram).draw_svg()

    # One symbol less: its group and the transform that places it.
    assert drawn.count("transform=") == intact.count("transform=") - 1
    assert drawn.count("<g") == intact.count("<g") - 2
    [record] = [r for r in caplog.records if "is not drawn" in r.getMessage()]
    assert usage.id in record.getMessage()
    assert "Centrifugal Pump (P4711)" in record.getMessage()


def _marks(svg: etree._Element) -> Counter:
    """What a drawing draws, as a count of its marks: every element but groups and metadata."""
    return Counter(
        (etree.QName(element).localname, tuple(sorted(element.attrib.items())), element.text)
        for element in svg.iter(etree.Element)
        if etree.QName(element).localname not in ("svg", "g", "metadata")
    )


def test_a_drawing_with_no_shape_at_all_draws_everything_but_its_symbols(caplog):
    model = _loaded(every_shape=True)
    shapeless = _shapeless(model)
    assert len(shapeless) == 62
    intact = etree.fromstring(DrawDiagram(load_xml_bytes(_source()).diagram).draw_svg().encode())
    # A symbol is a usage's shape, drawn as a group placed by a transform.
    symbols = intact.xpath("//*[local-name()='g'][@transform]")
    assert symbols
    for symbol in symbols:
        symbol.getparent().remove(symbol)

    with caplog.at_level(logging.DEBUG, logger="pydexpi.exports.svg_export"):
        drawn = etree.fromstring(DrawDiagram(model.diagram).draw_svg().encode())

    # Every line, label and other mark that is no symbol is drawn as in the intact drawing.
    assert _marks(drawn) == _marks(intact)
    assert sum(_marks(drawn).values()) > 400
    assert not drawn.xpath("//*[local-name()='g'][@transform]")
    left_out = [r.getMessage() for r in caplog.records if "is not drawn" in r.getMessage()]
    assert len(left_out) == 62
    assert {usage.id for usage in shapeless} == {
        usage.id for usage in shapeless if any(repr(usage.id) in m for m in left_out)
    }


def test_a_symbol_of_the_diagram_itself_is_left_out_unnamed_by_an_object(caplog):
    """A type group directly under the diagram belongs to no drawn object."""
    model = _loaded(every_shape=False)
    [usage] = _shapeless(model)
    owner = next(
        group
        for group in get_all_instances_in_model(model, (RepresentationTypeGroup,))
        if any(element is usage for element in group.elements)
    )
    owner.elements.remove(usage)
    model.diagram.groups.append(RepresentationTypeGroup(elements=[usage]))

    with caplog.at_level(logging.DEBUG, logger="pydexpi.exports.svg_export"):
        DrawDiagram(model.diagram).draw_svg()

    [message] = [r.getMessage() for r in caplog.records if "is not drawn" in r.getMessage()]
    assert message == (f"ShapeUsage {usage.id!r} is not drawn: the shape it uses did not load.")


def test_png_and_pdf_are_written(tmp_path):
    pytest.importorskip("resvg")
    pytest.importorskip("svglib")
    pytest.importorskip("reportlab")
    from pydexpi.exports.pdf_export import svg_to_pdf
    from pydexpi.exports.png_export import svg_to_png

    svg = DrawDiagram(_loaded(every_shape=False).diagram).draw_svg()
    svg_to_png(svg, tmp_path / "drawing.png")
    svg_to_pdf(svg, tmp_path / "drawing.pdf")

    assert (tmp_path / "drawing.png").stat().st_size > 0
    assert (tmp_path / "drawing.pdf").stat().st_size > 0


def test_a_shape_usage_without_a_shape_is_refused_by_name():
    [usage] = _shapeless(_loaded(every_shape=False))

    with pytest.raises(ValueError, match=re.escape(repr(usage.id))):
        DrawShapeUsage(usage)
    pump = next(
        group.represents
        for group in style_toolkit.drawings(_loaded(every_shape=False)).values()
        if group.represents is not None and get_tag(group.represents) == "P4711"
    )
    with pytest.raises(
        ValueError, match=re.escape(f"{usage.id!r} of Centrifugal Pump (P4711) has no shape")
    ):
        DrawShapeUsage(usage, represents=pump)


def test_a_nozzle_drawn_with_a_shape_that_did_not_load_has_no_stub():
    model = _loaded(every_shape=True)
    nozzles = get_all_instances_in_model(model, (Nozzle,))
    assert nozzles

    assert [nozzle_drawing.read_stub(model, nozzle) for nozzle in nozzles] == [None] * len(nozzles)
    assert nozzle_drawing.stub_templates(model) == []


def test_the_first_stroke_passes_over_a_shape_that_did_not_load():
    model = _loaded(every_shape=True)
    drawings = style_toolkit.drawings(model)
    assert drawings

    for group in drawings.values():
        # Only the drawing's own primitives are read; no shape is there to read.
        stroke = style_toolkit.first_stroke(group)
        own = [
            element
            for element in style_toolkit.drawing_elements(group)
            if not isinstance(element, ShapeUsage)
        ]
        expected = next(
            (element.stroke for element in own if getattr(element, "stroke", None) is not None),
            None,
        )
        assert stroke == expected
