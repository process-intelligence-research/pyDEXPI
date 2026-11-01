"""A drawn block flow diagram goes through the diagram exports like any drawing.

A drawn block flow diagram is ordinary DEXPI geometry -- a
``ShapeUsage`` of a rectangle shape, a ``Label`` with a ``Text``, a ``ConnectorLine`` between
two ``PortNodePosition`` s and a ``PipeFlowArrow`` with the line's arrowhead -- so the SVG and PDF
exporters need nothing new to draw it. These tests pin that they render every block, every
label, every line and every arrowhead where the model puts it, and that drawing leaves the
``process_flow`` graph level as it was. The drawings are saved documents
(``tests/fixtures/built``).
"""

from itertools import pairwise

import pytest
from lxml import etree

from pydexpi.exports.svg_export import DrawDiagram
from pydexpi.loaders.public import get_graph
from pydexpi.toolkits import routing
from pydexpi.toolkits.diagram_toolkit import remove_unused_shapes
from pydexpi.toolkits.process_drawing import connection_lines
from tests.fixtures import load_fixture


def _elements(svg, name: str) -> list:
    """Every element of the drawing with this local name, whatever namespace it is in."""
    return [
        element
        for element in svg.iter()
        if isinstance(element.tag, str) and etree.QName(element).localname == name
    ]


@pytest.fixture(scope="module")
def drawn():
    """Three blocks, two streams between them, and a dashed energy flow back to the reactor."""
    return load_fixture("drawn_document_with_energy_flow")


def _points(element) -> list[tuple[float, float]]:
    return [
        tuple(float(value) for value in pair.split(",")) for pair in element.get("points").split()
    ]


def test_svg_draws_every_block_label_and_line(drawn):
    svg = DrawDiagram(drawn.diagram).draw_svg(return_element=True)

    texts = [element.text for element in _elements(svg, "text")]
    assert texts == ["Reactor", "Separator", "Product"]
    polylines = [_points(element) for element in _elements(svg, "polyline")]
    for line, _holder in connection_lines(drawn.diagram):
        assert routing.polyline_of(line) in polylines
    # A block is its shape's rectangle, placed by the usage's translation.
    blocks = [
        element
        for element in _elements(svg, "g")
        if (element.get("id") or "").startswith("ProcessBlock_")
    ]
    assert [(block.get("id"), block.get("transform")) for block in blocks] == [
        ("ProcessBlock_40x20", "translate(100.00,100.00)"),
        ("ProcessBlock_30x50", "translate(200.00,140.00)"),
        ("ProcessBlock_40x20", "translate(300.00,140.00)"),
    ]
    assert _points(blocks[1][0]) == [(-15, -25), (15, -25), (15, 25), (-15, 25), (-15, -25)]


def test_svg_draws_an_arrowhead_at_the_end_of_every_line(drawn):
    """The arrowhead is model geometry -- a usage of one shape in a ``PipeFlowArrow`` -- so the
    renderer draws it as it draws a block: the shape, at the line's last point, turned the way
    the line arrives."""
    svg = DrawDiagram(drawn.diagram).draw_svg(return_element=True)

    heads = [element for element in _elements(svg, "g") if element.get("id") == "FlowArrowhead"]
    ends = {}
    for line, holder in connection_lines(drawn.diagram):
        before, (x, y) = routing.polyline_of(line)[-2:]
        angle = {(1, 0): 0, (0, 1): 90, (-1, 0): 180, (0, -1): 270}[
            routing.snap_axis(x - before[0], y - before[1])
        ]
        ends[holder.represents.identifier] = f"translate({x:.2f},{y:.2f})" + (
            f" rotate({angle:.2f})" if angle else ""
        )
    assert sorted(head.get("transform") for head in heads) == sorted(ends.values())
    assert set(ends) == {"F-1", "F-2", "Q-1"}
    # A filled triangle with its tip on the line's end.
    (polygon,) = [child for child in heads[0] if etree.QName(child).localname == "polygon"]
    assert _points(polygon) == [(0, 0), (-3, -1), (-3, 1)]
    assert polygon.get("fill") not in (None, "none")


def test_svg_draws_a_stream_solid_and_an_energy_flow_dashed(drawn):
    svg = DrawDiagram(drawn.diagram).draw_svg(return_element=True)
    by_route = {
        tuple(_points(element)): element.get("stroke-dasharray")
        for element in _elements(svg, "polyline")
    }
    dashed = {
        holder.represents.identifier: by_route[tuple(routing.polyline_of(line))] is not None
        for line, holder in connection_lines(drawn.diagram)
    }

    assert dashed == {"F-1": False, "F-2": False, "Q-1": True}


def test_svg_of_an_undrawn_process_sheet_is_its_frame(tmp_path):
    svg = DrawDiagram(load_fixture("process_sheet").diagram).draw_svg(return_element=True)

    assert list(_elements(svg, "text")) == []
    assert len(list(_elements(svg, "polyline"))) == 2


def test_pdf_is_written(drawn, tmp_path):
    pytest.importorskip("svglib")
    pytest.importorskip("reportlab")

    path = DrawDiagram(drawn.diagram).save_pdf("bfd", str(tmp_path / "bfd.pdf"))

    with open(path, "rb") as handle:
        content = handle.read()
    assert content[:5] == b"%PDF-"
    assert content.rstrip().endswith(b"%%EOF")
    # More on the page than an empty sheet draws: the frame alone.
    empty = DrawDiagram(load_fixture("process_sheet").diagram).save_pdf(
        "empty", str(tmp_path / "empty.pdf")
    )
    with open(empty, "rb") as handle:
        assert len(content) > len(handle.read())


def test_every_line_is_orthogonal_in_the_export(drawn):
    for line, _holder in connection_lines(drawn.diagram):
        assert all(a[0] == b[0] or a[1] == b[1] for a, b in pairwise(routing.polyline_of(line)))


def test_drawing_leaves_the_process_flow_graph_as_it_was():
    undrawn, drawn = load_fixture("process_document"), load_fixture("drawn_document")

    def shape(model):
        graph = get_graph(model, graph_level="process_flow")
        return (
            sorted(data.get("label") for _node, data in graph.nodes(data=True)),
            sorted(data.get("label") for _a, _b, data in graph.edges(data=True)),
        )

    assert shape(drawn) == shape(undrawn)
    assert shape(drawn)[0]


def test_the_block_shapes_are_in_use_so_a_cleanup_keeps_them(drawn):
    model = drawn.model_copy(deep=True)

    assert remove_unused_shapes(model) == []
    assert [shape.id for catalogue in model.shapeCatalogues for shape in catalogue.shapes] == [
        "pyDEXPI_ProcessBlock_40x20",
        "pyDEXPI_ProcessBlock_30x50",
        "pyDEXPI_FlowArrowhead",
    ]
