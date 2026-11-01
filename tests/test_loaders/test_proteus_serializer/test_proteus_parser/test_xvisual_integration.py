"""Integration tests for the XVisual PlantEngineer Proteus export.

``data/exports/xvisual/pump_example.xml`` exercises three parser paths that DEXPI's own
reference files do not: catalogue shapes without a ``symbolRegistrationNumber`` generic
attribute, ``Line`` graphical primitives, and unknown / empty ``ComponentClass`` values
on equipment and piping components. The vendor rendering ``pump_example.pdf`` next to
the XML is the visual ground truth for the SVG export.
"""

import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import pytest

from pydexpi.exports.svg_export import DrawDiagram
from pydexpi.loaders.proteus_serializer import ProteusSerializer
from pydexpi.pydexpi_classes.plant import piping, processEquipment

#: Anchored on this file, not the working directory, so the module behaves the same from the
#: repository root and from `tests/` (AGENTS.md, "Test paths must not depend on the working
#: directory"). Module-level constants cannot take a fixture.
XVISUAL_DIR = str(Path(__file__).resolve().parents[4] / "data" / "exports" / "xvisual")
XVISUAL_FILE = "pump_example"


@pytest.fixture(scope="module")
def pump_example_model():
    """Load the XVisual pump example once for all tests in this module."""
    return ProteusSerializer().load(XVISUAL_DIR, XVISUAL_FILE)


def test_semantic_content_survives_parsing(pump_example_model):
    """Equipment and piping components parse despite unknown ComponentClass values."""
    conceptual = pump_example_model.conceptualModel

    # ComponentClass="" falls back to the generic ProcessEquipment
    assert len(conceptual.taggedPlantItems) == 1
    assert isinstance(conceptual.taggedPlantItems[0], processEquipment.ProcessEquipment)

    # 7 segments carrying one component each: Flange resolves natively, while
    # "Pipe reducer" and "Strainer/filter" fall back to the generic PipingComponent
    segments = [s for pns in conceptual.pipingNetworkSystems for s in pns.segments]
    assert len(segments) == 7
    items = [item for segment in segments for item in segment.items]
    assert len(items) == 7
    assert all(isinstance(item, piping.PipingComponent) for item in items)
    assert sum(isinstance(item, piping.Flange) for item in items) == 4


def test_shape_catalogue_survives_parsing(pump_example_model):
    """All shapes parse despite the missing symbolRegistrationNumber, with geometry."""
    catalogues = pump_example_model.shapeCatalogues
    assert len(catalogues) == 1
    shapes = catalogues[0].shapes
    assert len(shapes) == 4
    # Every shape's Line/TrimmedCurve primitives must have been parsed
    assert all(len(shape.primitives) > 0 for shape in shapes)
    assert all(shape.symbolRegistrationNumber == "" for shape in shapes)

    # Proteus PrimaryAxis/SecondaryAxis are full axis lengths: the pump symbol's circle
    # (two TrimmedCurve halves with PrimaryAxis=80) must come out with semi-axis 40,
    # matching the shape's declared +/-40 extent and the vendor PDF.
    pump_shape = next(shape for shape in shapes if shape.name == "XVT_252")
    arcs = [p for p in pump_shape.primitives if type(p).__name__ == "EllipseArc"]
    assert len(arcs) == 2
    assert all(arc.horizontalSemiAxis == pytest.approx(40.0, abs=0.1) for arc in arcs)
    assert all(arc.verticalSemiAxis == pytest.approx(40.0, abs=0.1) for arc in arcs)


def test_svg_export_renders_geometry(pump_example_model):
    """The rendered SVG covers the sheet and contains actual geometry."""
    svg_string = DrawDiagram(pump_example_model.diagram).draw_svg()
    root = ET.fromstring(svg_string)

    # The viewBox must span roughly the DIN A0 sheet declared in the drawing extent
    _min_x, _min_y, width, height = (float(v) for v in root.get("viewBox").split())
    assert width == pytest.approx(1189.0, abs=1.0)
    assert height == pytest.approx(841.0, abs=1.0)

    # At least one graphical element with real coordinates must be present
    ns = {"svg": "http://www.w3.org/2000/svg"}
    drawn = (
        root.findall(".//svg:polyline", ns)
        + root.findall(".//svg:polygon", ns)
        + root.findall(".//svg:ellipse", ns)
        + root.findall(".//svg:path", ns)
    )
    assert len(drawn) > 0


def test_drawing_coordinates_are_y_down(pump_example_model):
    """Proteus Y-up drawing coordinates are normalized into the canonical Y-down space.

    The raw file places every symbol on a pipe run at Y=430 of an 841 mm high sheet,
    i.e. slightly below the vertical middle. After normalization the equipment usage
    must sit slightly above the middle in Y-down coordinates (841 - 430 = 411).
    """

    def iter_elements(group):
        yield from getattr(group, "elements", None) or []
        for subgroup in getattr(group, "groups", None) or []:
            yield from iter_elements(subgroup)

    shape_usages = [
        element
        for element in iter_elements(pump_example_model.diagram)
        if type(element).__name__ == "ShapeUsage"
    ]
    assert shape_usages, "expected shape usages in the diagram"
    pump_usage_ys = {usage.position.y for usage in shape_usages}
    assert any(abs(y - 411.0) < 0.1 for y in pump_usage_ys)


def test_strainer_usage_is_reconciled_with_its_declared_extent(pump_example_model):
    """The strainer symbol must straddle the pipe axis despite its off-origin geometry.

    Catalogue shape XVT_609 is exported with line geometry offset from its own origin
    (and outside its declared extent). The parser reconciles the usage position with the
    instance's declared Extent, so the placed geometry's vertical midpoint must land on
    the pipe run (sheet Y=430, i.e. 411 in the normalized Y-down space), as in the
    vendor PDF and as demanded by the component's own extent and connection nodes.
    """

    def iter_elements(group):
        yield from getattr(group, "elements", None) or []
        for subgroup in getattr(group, "groups", None) or []:
            yield from iter_elements(subgroup)

    strainer_usages = [
        element
        for element in iter_elements(pump_example_model.diagram)
        if type(element).__name__ == "ShapeUsage"
        and element.shape is not None
        and element.shape.name == "XVT_609"
    ]
    assert len(strainer_usages) == 1
    usage = strainer_usages[0]
    ys = [point.y for primitive in usage.shape.primitives for point in primitive.points]
    placed_mid_y = usage.position.y + (min(ys) + max(ys)) / 2
    assert placed_mid_y == pytest.approx(411.0, abs=0.1)


# --- The revised export -------------------------------------------------------------------
#
# ``pump_example_v2.xml`` is XVisual's 2026-08-31 response to the findings above. It is kept
# beside the original rather than replacing it: ``pump_example.xml`` is what still exercises the
# parser's tolerance paths (empty ``ComponentClass``, no ``Nozzle`` elements), while the revised
# file is what exercises a *complete* Proteus topology.

XVISUAL_FILE_V2 = "pump_example_v2"


@pytest.fixture(scope="module")
def pump_example_v2_serializer():
    """Load the revised export, keeping the serializer for its error registry."""
    serializer = ProteusSerializer()
    serializer.load(XVISUAL_DIR, XVISUAL_FILE_V2)
    return serializer


@pytest.fixture(scope="module")
def pump_example_v2_model(pump_example_v2_serializer):
    """The revised export's model."""
    return pump_example_v2_serializer.load(XVISUAL_DIR, XVISUAL_FILE_V2)


def _segments(model):
    """Every piping network segment in the model, across all systems."""
    return [s for pns in model.conceptualModel.pipingNetworkSystems for s in pns.segments]


def test_v2_piping_run_resolves_end_to_end(pump_example_v2_model):
    """The revised export's topology reconstructs into one traversable run.

    This is the whole point of the revised file: the original carried no ``Connection`` and no
    ``CenterLine`` at all, so its seven components could not be ordered. Here every segment
    resolves the item at each end, including through the pump, so the run can be walked.
    """
    segments = _segments(pump_example_v2_model)
    assert len(segments) == 9

    # Only the two ends of the run may be open; everything else links on both sides.
    open_ended = [s for s in segments if s.sourceItem is None or s.targetItem is None]
    assert len(open_ended) == 2, "expected exactly the inlet and outlet to be unattached"

    # The pump is reached through its nozzles, which is what makes the run continuous.
    linked = {type(s.sourceItem).__name__ for s in segments if s.sourceItem is not None}
    linked |= {type(s.targetItem).__name__ for s in segments if s.targetItem is not None}
    assert "Nozzle" in linked


def test_v2_endpoint_indices_are_one_based_into_the_parsed_nodes(pump_example_v2_model):
    """``FromNode``/``ToNode`` are 1-based, and this file is the only evidence that says so.

    DEXPI's own reference files cannot settle it. Every item there carries an untyped
    ``<Node>`` -- ``Nozzle-1-DefaultNode`` and friends -- at position 0, which the parser drops,
    so "1-based into the item's process nodes" and "0-based into the raw ``<Node>`` list" pick
    the same node for all 108 references in the corpus. They are the same answer by coincidence,
    not by agreement.

    ``PC_4`` here carries four ``Type="process"`` nodes and no untyped one, so the two readings
    differ, and the drawn geometry says which is right:

    ==========  =====================  ================================================
    node        position               distance to the pipe end that names it
    ==========  =====================  ================================================
    ``PC_4_0``  (121.875, 105.0)       ``Pipe_5`` ends 0.001 away -- ``ToNode="1"``
    ``PC_4_1``  (123.125, 105.0)       ``Pipe_7`` starts 0.000 away -- ``FromNode="2"``
    ``PC_4_2``  (122.5, 102.5)         2.58 from ``Pipe_7``: the component's south node
    ==========  =====================  ================================================

    Read 1-based, the two indices resolve to ``PC_4_0`` and ``PC_4_1``, where the centrelines
    actually touch the component. Read 0-based into the raw list they resolve to ``PC_4_1`` and
    ``PC_4_2``, putting one end 1.25 away and the other 2.58 away, off the pipe's axis entirely.

    The vendor's node ids encode a 0-based ordinal (``PC_4_0`` is its first node), which makes
    the wrong reading look right. The geometry is what decides it, so it is what this test pins.
    """
    by_id = {segment.id: segment for segment in _segments(pump_example_v2_model)}

    assert by_id["Pipe_5"].targetNode.id == "PC_4_0"
    assert by_id["Pipe_7"].sourceNode.id == "PC_4_1"


def test_v2_equipment_is_a_typed_pump_with_nozzles(pump_example_v2_model):
    """`ComponentClass="Pump"` and the added Nozzle elements both land."""
    (equipment,) = pump_example_v2_model.conceptualModel.taggedPlantItems
    assert type(equipment).__name__ == "Pump"
    assert len(equipment.nozzles) == 2


def test_v2_component_classes_resolve_except_the_one_still_misspelt(
    pump_example_v2_model, pump_example_v2_serializer
):
    """`Strainer` now resolves natively; `Pipe reducer` still falls back, and says so.

    The fallback is the regression guard for a real bug: the parser used to name a
    ``piping.CustomPipingComponent`` that does not exist, so the ``except AttributeError``
    handler raised ``AttributeError`` itself and the component was discarded outright.
    """
    items = [item for segment in _segments(pump_example_v2_model) for item in segment.items]
    assert len(items) == 7

    kinds = Counter(type(item).__name__ for item in items)
    assert kinds == Counter({"Flange": 4, "Strainer": 1, "PipingComponent": 2})

    warnings = [
        e.message
        for e in pump_example_v2_serializer.proteus_loader.error_registry.get_errors()
        if "Unknown ComponentClass" in e.message
    ]
    assert len(warnings) == 2
    assert all("'Pipe reducer'" in message for message in warnings)


def test_v2_nozzles_have_no_connection_points(pump_example_v2_model, pump_example_v2_serializer):
    """The file's nozzles carry no `ConnectionPoints`.

    The segments terminating on them reference node index 2, so the item links but the node
    cannot. Pinned deliberately: if XVisual adds the connection points, this test fails and the
    expectation gets tightened rather than the regression going unnoticed.
    """
    (equipment,) = pump_example_v2_model.conceptualModel.taggedPlantItems
    assert all(len(nozzle.nodes) == 0 for nozzle in equipment.nozzles)

    unset = [
        s
        for s in _segments(pump_example_v2_model)
        if (
            s.sourceItem is not None
            and type(s.sourceItem).__name__ == "Nozzle"
            and s.sourceNode is None
        )
        or (
            s.targetItem is not None
            and type(s.targetItem).__name__ == "Nozzle"
            and s.targetNode is None
        )
    ]
    assert len(unset) == 2

    out_of_range = [
        e.message
        for e in pump_example_v2_serializer.proteus_loader.error_registry.get_errors()
        if "out of range" in e.message
    ]
    assert len(out_of_range) == 2


def test_v2_leaves_no_unresolved_references(pump_example_v2_serializer):
    """Nothing in the revised export points at an object the parser failed to build.

    On `main` this did not hold: the dead ``CustomPipingComponent`` fallback discarded the two
    `Pipe reducer` components, and the segments referencing them then reported
    ``not found in registry`` — the parser bug severed the topology the vendor had just fixed.
    """
    # Both wordings: the pre-fix parser said "not found in registry", the reference pass added
    # here reports "Could not resolve source/target item". Matching only the old phrase would
    # let a broken reference pass this test silently.
    unresolved = [
        e.message
        for e in pump_example_v2_serializer.proteus_loader.error_registry.get_errors()
        if "not found in registry" in e.message or "Could not resolve" in e.message
    ]
    assert unresolved == []
