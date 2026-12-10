"""A drawing whose group represents an object that did not load is drawn all the same (#100).

A `RepresentationGroup` whose ``Represents`` reference names no object of the document loads with
``represents=None``; the load records the reference it could not resolve. The group's graphics are
known, so it is drawn; only its element gets no ``id``, which names the object a group draws, and a
DEBUG record names the group. It raised `AttributeError` and drew nothing.
"""

import logging
import re
from collections import Counter
from functools import cache
from pathlib import Path

import pytest
from lxml import etree

from pydexpi.exports.svg_export import DrawDiagram
from pydexpi.loaders.public import load_xml_bytes, load_xml_with_report
from pydexpi.pydexpi_classes import EngineeringModel, RepresentationGroup
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

REFERENCE = Path(__file__).resolve().parents[2] / "data" / "dexpi_2_0_1" / "reference_pid.xml"
REPRESENTS = re.compile(rb'objects="#[^"]*" property="Represents"')
SVG = "{http://www.w3.org/2000/svg}"


@cache
def _source() -> bytes:
    return REFERENCE.read_bytes()


def _loaded(*, every_group: bool) -> EngineeringModel:
    """The 2.0.1 reference P&ID with the first, or every, Represents reference pointing nowhere."""
    dangling = REPRESENTS.sub(
        b'objects="#NothingDrawn" property="Represents"', _source(), count=0 if every_group else 1
    )
    return load_xml_bytes(dangling)


def _svg(model: EngineeringModel) -> str:
    diagram = model.diagram[0] if isinstance(model.diagram, list) else model.diagram
    return DrawDiagram(diagram).draw_svg()


def _marks(svg: str) -> Counter[str]:
    """Every drawn mark (polyline, polygon, ellipse, path, text) by tag and geometry."""
    root = etree.fromstring(svg.encode())
    return Counter(
        etree.tostring(element, with_tail=False).decode()
        for element in root.iter()
        if element.tag
        in {f"{SVG}{name}" for name in ("polyline", "polygon", "ellipse", "path", "text")}
    )


def _unresolved(model: EngineeringModel) -> list[RepresentationGroup]:
    return [
        group
        for group in get_all_instances_in_model(model, (RepresentationGroup,))
        if group.represents is None
    ]


def test_a_group_representing_nothing_is_drawn_with_everything_else(caplog):
    model = _loaded(every_group=False)
    (group,) = _unresolved(model)

    with caplog.at_level(logging.DEBUG, logger="pydexpi.exports.svg_export"):
        svg = _svg(model)

    assert _marks(svg) == _marks(_svg(load_xml_bytes(_source())))
    records = [record for record in caplog.records if group.id in record.getMessage()]
    assert len(records) == 1 and records[0].levelno == logging.DEBUG


def test_its_element_names_no_object():
    model = _loaded(every_group=False)
    root = etree.fromstring(_svg(model).encode())
    groups = [g for g in root.iter(f"{SVG}g") if g.get("class") == "representation-group"]

    assert sum(1 for g in groups if g.get("id") is None) == 1
    assert "NothingDrawn" not in {g.get("id") for g in groups}


def test_a_drawing_whose_every_group_represents_nothing_is_drawn():
    model = _loaded(every_group=True)

    assert len(_unresolved(model)) > 100
    assert _marks(_svg(model)) == _marks(_svg(load_xml_bytes(_source())))


@pytest.mark.parametrize("every_group", [False, True])
def test_the_load_records_the_reference(every_group):
    dangling = REPRESENTS.sub(
        b'objects="#NothingDrawn" property="Represents"', _source(), count=0 if every_group else 1
    )
    report = load_xml_with_report(dangling)

    assert any("NothingDrawn" in str(entry) for entry in report.errors)
