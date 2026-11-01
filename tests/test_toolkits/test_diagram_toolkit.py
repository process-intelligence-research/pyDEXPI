import math

import pytest

from pydexpi.pydexpi_classes.core import diagram
from pydexpi.pydexpi_classes.plant import piping
from pydexpi.pydexpi_classes.pydexpi_classes import (
    PipingNodePosition,
    PlantModel,
)
from pydexpi.toolkits.diagram_toolkit import (
    PIPE_LINE_STROKE,
    get_representation_group_of_object,
    parent_group,
    parent_groups,
    port_outward_axis,
    port_symbol_group,
    symbol_extent,
)


def _stroke():
    return diagram.Stroke(
        color=diagram.Color(r=0, g=0, b=0), dashStyle=diagram.DashStyle.SOLID, width=1.0
    )


def _node(x, y):
    return diagram.NodePosition(position=diagram.Point(x=x, y=y))


def _symbol_group(represents, position, *, node_positions=None, groups=()):
    usage = diagram.ShapeUsage(
        shape=diagram.Shape(name="S", symbolRegistrationNumber="1"),
        isMirrored=False,
        position=diagram.Point(x=position[0], y=position[1]),
        rotation=0.0,
        scaleX=1.0,
        scaleY=1.0,
    )
    return diagram.RepresentationGroup(
        represents=represents,
        nodePositions=node_positions or [],
        groups=[diagram.Static(elements=[usage]), *groups],
    )


def test_port_symbol_group_climbs_from_a_nozzle_node_to_its_equipment():
    port = PipingNodePosition(position=diagram.Point(x=100, y=90))
    node_group = diagram.RepresentationGroup(
        represents=piping.PipingNode(), nodePositions=[port], groups=[]
    )
    nozzle_group = diagram.RepresentationGroup(
        represents=piping.PipingNode(), nodePositions=[], groups=[node_group]
    )
    tank = _symbol_group(piping.BallValve(), (100, 100), groups=[nozzle_group])
    root = diagram.RepresentationGroup(represents=piping.Pipe(), nodePositions=[], groups=[tank])

    assert port_symbol_group(root, port) is tank
    assert port_outward_axis(port_symbol_group(root, port), port) == (0, -1)


def test_port_symbol_group_stops_at_a_segment_and_misses_unknown_ports():
    """A segment's PipeFlowArrow is a ShapeUsage too, but not the port's symbol."""
    port = PipingNodePosition(position=diagram.Point(x=0, y=0))
    bare = diagram.RepresentationGroup(
        represents=piping.PipingNode(), nodePositions=[port], groups=[]
    )
    segment = _symbol_group(piping.PipingNetworkSegment(), (50, 50), groups=[bare])
    root = diagram.RepresentationGroup(
        represents=piping.PipingNetworkSystem(), nodePositions=[], groups=[segment]
    )

    assert port_symbol_group(root, port) is None
    assert port_symbol_group(root, _node(0, 0)) is None


# --- Where a placed symbol sits: Bounds, usage_extent, symbol_extent -------------


def _box_shape(width: float = 10.0, height: float = 20.0) -> diagram.Shape:
    """A shape whose own extent is (0, 0) to (width, height)."""

    corners = [(0, 0), (width, 0), (width, height), (0, height), (0, 0)]
    return diagram.Shape(
        name="box",
        symbolRegistrationNumber="test box",
        primitives=[
            diagram.PolyLine(
                points=[diagram.Point(x=x, y=y) for x, y in corners],
                stroke=PIPE_LINE_STROKE,
            )
        ],
    )


def _usage(**placement) -> diagram.ShapeUsage:
    return diagram.ShapeUsage(
        shape=placement.pop("shape", None) or _box_shape(),
        position=diagram.Point(x=100.0, y=50.0),
        isMirrored=placement.pop("isMirrored", False),
        rotation=placement.pop("rotation", 0.0),
        scaleX=placement.pop("scaleX", 1.0),
        scaleY=placement.pop("scaleY", 1.0),
    )


@pytest.mark.parametrize(
    ("placement", "expected"),
    [
        ({}, (100, 50, 110, 70)),
        ({"scaleX": 2.0, "scaleY": 2.0}, (100, 50, 120, 90)),
        # Mirrored about the symbol's own vertical axis: x runs negative.
        ({"isMirrored": True}, (90, 50, 100, 70)),
        # Counterclockwise in model coordinates.
        ({"rotation": 90.0}, (80, 50, 100, 60)),
        ({"rotation": 180.0}, (90, 30, 100, 50)),
        # Mirror and scale first, then rotate, then place.
        ({"isMirrored": True, "scaleX": 2.0, "rotation": 90.0}, (80, 30, 100, 50)),
    ],
)
def test_usage_extent_places_the_shape_as_a_renderer_does(placement, expected):
    from pydexpi.toolkits.diagram_toolkit import usage_extent

    box = usage_extent(_usage(**placement))

    assert box is not None
    assert (box.min_x, box.min_y, box.max_x, box.max_y) == pytest.approx(expected)


def test_a_rotated_symbol_is_enclosed_not_traced():
    """At 45 degrees the corners are the box's extremes: the enclosing box is
    what an overlap check needs, and it is wider than the shape."""
    from pydexpi.toolkits.diagram_toolkit import usage_extent

    box = usage_extent(_usage(shape=_box_shape(10, 10), rotation=45.0))

    diagonal = 10 * math.sqrt(2)
    assert box.max_x - box.min_x == pytest.approx(diagonal)
    assert box.max_y - box.min_y == pytest.approx(diagonal)


def test_the_footprint_leaves_out_labels_and_other_objects():
    """A label drawn with a symbol, and a nozzle's own group nested under the
    equipment, do not make the equipment's footprint bigger."""
    from pydexpi.toolkits.diagram_toolkit import symbol_extent

    far = diagram.ShapeUsage(
        shape=_box_shape(),
        position=diagram.Point(x=900.0, y=900.0),
        isMirrored=False,
        rotation=0.0,
        scaleX=1.0,
        scaleY=1.0,
    )
    group = diagram.RepresentationGroup(
        represents=piping.BallValve(),
        groups=[
            diagram.Static(elements=[_usage()]),
            diagram.Label(elements=[far]),
            diagram.RepresentationGroup(
                represents=piping.BallValve(),
                groups=[diagram.Static(elements=[far])],
            ),
        ],
    )

    box = symbol_extent(group)

    assert (box.min_x, box.min_y, box.max_x, box.max_y) == pytest.approx((100, 50, 110, 70))


def test_bounds_overlap_only_when_they_share_area():
    from pydexpi.toolkits.diagram_toolkit import Bounds

    a = Bounds(0, 0, 10, 10)

    assert a.intersects(Bounds(5, 5, 15, 15))
    assert not a.intersects(Bounds(10, 0, 20, 10)), "touching edges are not an overlap"
    assert not a.intersects(Bounds(11, 0, 20, 10))
    assert a.expanded(2).intersects(Bounds(11, 0, 20, 10)), "within clearance"
    assert a.union(Bounds(20, -5, 30, 5)) == Bounds(0, -5, 30, 10)


def test_an_equipments_extent_is_its_own_symbol_on_the_reference_pid(loaded_example_dexpi):
    """C01's tank: its footprint is its Static's symbol, and its nozzles, drawn
    in their own groups, are measured on their own."""
    from pydexpi.toolkits.diagram_toolkit import (
        get_representation_group_of_object,
        object_extent,
        usage_extent,
    )

    tank = next(
        e
        for e in loaded_example_dexpi.conceptualModel.taggedPlantItems
        if getattr(e, "tagName", None) == "T4750"
    )
    group = get_representation_group_of_object(loaded_example_dexpi, tank)
    [static] = [g for g in group.groups if isinstance(g, diagram.Static)]
    [own] = [e for e in static.elements if isinstance(e, diagram.ShapeUsage)]

    assert object_extent(loaded_example_dexpi, tank) == usage_extent(own)
    nozzle = object_extent(loaded_example_dexpi, tank.nozzles[0])
    assert nozzle is not None and nozzle != object_extent(loaded_example_dexpi, tank)


def test_primitives_drawn_into_the_group_are_measured_where_they_are():
    """Proteus imports draw a symbol's lines straight into its Static, already
    in sheet coordinates: measured as they are, not moved like a usage."""
    from pydexpi.toolkits.diagram_toolkit import symbol_extent

    line = diagram.PolyLine(
        points=[diagram.Point(x=300.0, y=400.0), diagram.Point(x=320.0, y=410.0)],
        stroke=PIPE_LINE_STROKE,
    )
    group = diagram.RepresentationGroup(
        represents=piping.BallValve(), groups=[diagram.Static(elements=[line])]
    )

    box = symbol_extent(group)

    assert (box.min_x, box.min_y, box.max_x, box.max_y) == pytest.approx((300, 400, 320, 410))


def test_a_hidden_symbol_occupies_nothing():
    """Both scales under the renderers' threshold: drawn as nothing."""
    from pydexpi.toolkits.diagram_toolkit import usage_extent

    assert usage_extent(_usage(scaleX=0.001, scaleY=0.001)) is None
    assert usage_extent(_usage(scaleX=0.001, scaleY=1.0)) is not None


def test_a_model_with_no_diagram_has_no_extents(loaded_example_dexpi):
    from pydexpi.toolkits.diagram_toolkit import object_extent, object_extents

    tank = loaded_example_dexpi.conceptualModel.taggedPlantItems[0]
    loaded_example_dexpi.diagram = None

    assert object_extent(loaded_example_dexpi, tank) is None
    assert object_extents(loaded_example_dexpi) == {}


def test_the_batch_agrees_with_one_object_at_a_time(loaded_example_dexpi):
    from pydexpi.toolkits.diagram_toolkit import object_extent, object_extents

    items = list(loaded_example_dexpi.conceptualModel.taggedPlantItems)

    every = object_extents(loaded_example_dexpi)
    some = object_extents(loaded_example_dexpi, items[:2])

    for item in items:
        assert every.get(item.id) == object_extent(loaded_example_dexpi, item)
    assert set(some) <= {item.id for item in items[:2]}


# --- An arc is measured by its sweep ------------------------------------------------


def _head_arc(rotation=0.0, start=241.92751306399998, end=298.072486936, a=21.25, b=27.5):
    return diagram.EllipseArc(
        center=diagram.Point(x=0.0, y=0.0),
        horizontalSemiAxis=a,
        verticalSemiAxis=b,
        rotation=rotation,
        startAngle=start,
        endAngle=end,
        stroke=_stroke(),
    )


def _shape_of(*primitives):
    return diagram.Shape(name="head", symbolRegistrationNumber="test head", primitives=primitives)


def _traced(arc, samples=20000):
    """The box of an arc's drawn curve, by tracing it as the SVG export places its points."""
    sweep = (arc.endAngle - arc.startAngle) % 360.0 or 360.0
    turn = math.radians(arc.rotation)
    xs, ys = [], []
    for index in range(samples + 1):
        t = math.radians(arc.startAngle + sweep * index / samples)
        x, y = arc.horizontalSemiAxis * math.cos(t), arc.verticalSemiAxis * math.sin(t)
        xs.append(arc.center.x + x * math.cos(turn) - y * math.sin(turn))
        ys.append(arc.center.y + x * math.sin(turn) + y * math.cos(turn))
    return min(xs), min(ys), max(xs), max(ys)


def test_an_arc_is_measured_by_its_sweep_not_its_ellipse():
    """A tank head: the arc between the walls at x = -10 and 10, not the ellipse's 21.25."""
    from pydexpi.toolkits.diagram_toolkit import ellipse_arc_extent, shape_extent

    arc = _head_arc()

    box = ellipse_arc_extent(arc)

    assert box[0] == pytest.approx(-10.0) and box[2] == pytest.approx(10.0)
    assert box[1] == pytest.approx(-27.5), "the sweep holds 270 degrees, the top of the ellipse"
    assert box[3] == pytest.approx(27.5 * math.sin(math.radians(arc.startAngle)))
    assert shape_extent(_shape_of(arc)) == pytest.approx(box)


@pytest.mark.parametrize("rotation", [0.0, 30.0, 90.0, 135.0, 200.0, 315.0])
@pytest.mark.parametrize(
    ("start", "end"),
    [(241.92751306399998, 298.072486936), (300.0, 60.0), (10.0, 350.0), (95.0, 100.0)],
)
def test_a_turned_arc_is_measured_in_its_own_frame(rotation, start, end):
    """Rotated arcs, and sweeps through 0 degrees: the box is the traced curve's, exactly."""
    from pydexpi.toolkits.diagram_toolkit import ellipse_arc_extent

    arc = _head_arc(rotation=rotation, start=start, end=end)

    assert ellipse_arc_extent(arc) == pytest.approx(_traced(arc), abs=1e-4)


def test_a_head_turned_a_quarter_lies_on_its_side():
    from pydexpi.toolkits.diagram_toolkit import ellipse_arc_extent

    box = ellipse_arc_extent(_head_arc(rotation=90.0))

    assert box == pytest.approx((24.2647, -10.0, 27.5, 10.0), abs=1e-4)


def test_a_whole_ellipse_and_an_arc_that_closes_are_unchanged():
    """An Ellipse, and an arc whose ends meet, measure the whole ellipse, turned."""
    from pydexpi.toolkits.diagram_toolkit import ellipse_arc_extent, ellipse_half_extent

    ellipse = diagram.Ellipse(
        center=diagram.Point(x=5.0, y=-2.0),
        horizontalSemiAxis=21.25,
        verticalSemiAxis=27.5,
        rotation=30.0,
        fillStyle=diagram.FillStyle.TRANSPARENT,
        stroke=_stroke(),
    )
    width, height = ellipse_half_extent(ellipse)

    assert ellipse_arc_extent(ellipse) == pytest.approx(
        (5.0 - width, -2.0 - height, 5.0 + width, -2.0 + height)
    )
    closed = _head_arc(rotation=30.0, start=40.0, end=40.0)
    assert ellipse_arc_extent(closed) == pytest.approx(_traced(closed), abs=1e-4)
    assert ellipse_arc_extent(closed) == pytest.approx((-width, -height, width, height))


def test_an_arc_without_a_centre_has_no_extent():
    from pydexpi.toolkits.diagram_toolkit import ellipse_arc_extent

    arc = diagram.EllipseArc.model_construct(**{**vars(_head_arc()), "center": None})

    assert ellipse_arc_extent(arc) is None


@pytest.mark.parametrize("attribute", ["startAngle", "endAngle", "rotation"])
def test_an_arc_whose_angle_is_not_finite_is_refused(attribute):
    """An angle the sweep is read from is a number of the extent, and a NaN one is no
    box."""
    from pydexpi.toolkits.diagram_toolkit import ellipse_arc_extent, shape_extent
    from pydexpi.toolkits.finite_geometry import NonFiniteGeometryError

    for number in (math.nan, math.inf):
        arc = _head_arc()
        setattr(arc, attribute, number)
        for measure in (ellipse_arc_extent, lambda p: shape_extent(_shape_of(p))):
            with pytest.raises(NonFiniteGeometryError) as error:
                measure(arc)
            assert (error.value.obj, error.value.attribute) == (arc, attribute)


def test_the_tank_on_the_reference_pid_is_its_shell(loaded_example_dexpi):
    """Tank1's heads are two arcs of an ellipse 2.1 times as wide as its walls: its footprint is
    the shell between the walls, x 179..209, not 162.125..225.875."""
    from pydexpi.toolkits.diagram_toolkit import object_extents

    box = object_extents(loaded_example_dexpi)["Tank1"]

    assert (box.min_x, box.min_y, box.max_x, box.max_y) == pytest.approx((179, 73.5, 209, 124.5))


# --- annotation groups, the drawings holding them, and the point each is centred on ---------------


def test_annotations_are_listed_with_the_drawing_that_holds_them(loaded_example_dexpi):
    """Every label under a drawing, each beside the group whose ``groups`` it sits in: the
    exchanger's tag and data table beside the exchanger, each nozzle's label beside its
    nozzle. A label handed in directly yields nothing."""
    from pydexpi.toolkits.diagram_toolkit import annotations_with_holders

    exchanger = loaded_example_dexpi.conceptualModel.taggedPlantItems[0]
    group = get_representation_group_of_object(loaded_example_dexpi, exchanger)

    found = annotations_with_holders(group)

    assert [
        (type(holder.represents).__name__, type(label).__name__) for holder, label in found
    ].count(("PlateHeatExchanger", "EquipmentBarLabel")) == 1
    assert sum(holder is group for holder, _label in found) == 2
    assert sum(holder is not group for holder, _label in found) == 4
    for holder, label in found:
        assert any(label is subgroup for subgroup in holder.groups)
    assert annotations_with_holders(found[0][1]) == []


def test_only_an_equipment_bar_label_is_placed_by_the_sheet(loaded_example_dexpi):
    """The reference drawing's five data tables, one per equipment item, in the band along
    the sheet's lower edge and far from their symbols. Every other label is beside what it
    annotates, the two sheet-level groups apart. One of those two is the sheet's ``Border``,
    which is placed by the sheet as well and is no label: the drawing nests none."""
    from pydexpi.toolkits.diagram_toolkit import (
        annotations_with_holders,
        find_reference_point,
        is_sheet_placed_label,
    )

    found = annotations_with_holders(loaded_example_dexpi.diagram)
    by_sheet = [(holder, label) for holder, label in found if is_sheet_placed_label(label)]
    borders = [(holder, label) for holder, label in by_sheet if isinstance(label, diagram.Border)]
    placed = [pair for pair in by_sheet if not isinstance(pair[1], diagram.Border)]

    assert len(found) == 62
    assert [holder for holder, _label in borders] == [loaded_example_dexpi.diagram]
    assert [type(label).__name__ for _holder, label in placed] == ["EquipmentBarLabel"] * 5
    assert sorted(holder.represents.id for holder, _label in placed) == [
        "CentrifugalPump1",
        "PlateHeatExchanger1",
        "ReciprocatingPump1",
        "Tank1",
        "TubularHeatExchanger1",
    ]
    for holder, label in placed:
        symbol = find_reference_point(holder)
        ys = [e.position.y for e in label.elements if isinstance(e, diagram.Text)]
        assert min(ys) > 230.0, "in the band below the drawing"
        assert min(ys) - symbol[1] > 80.0


def test_an_annotations_centre_is_the_centre_of_the_box_around_its_points():
    from pydexpi.toolkits.diagram_toolkit import annotation_centre

    def text(x, y):
        return diagram.Text(
            text="N1",
            position=diagram.Point(x=x, y=y),
            rotation=0.0,
            size=2.5,
            alignment=diagram.TextAlignment.CENTERCENTER,
            color=diagram.Color(r=0, g=0, b=0),
            font="Calibri",
        )

    ruling = diagram.PolyLine(
        points=[diagram.Point(x=0.0, y=0.0), diagram.Point(x=40.0, y=0.0)], stroke=_stroke()
    )

    assert annotation_centre(diagram.Label(elements=[text(10.0, 4.0), text(10.0, 8.0)])) == (
        10.0,
        6.0,
    )
    assert annotation_centre(diagram.Label(elements=[text(10.0, 4.0), ruling])) == (20.0, 2.0)
    assert annotation_centre(diagram.Label(elements=[])) is None

    # A label that only places symbols is measured by where they are placed; beside a text
    # or a ruling the symbols do not count, as they never did.
    def flag(x, y):
        usage = _usage()
        usage.position = diagram.Point(x=x, y=y)
        return usage

    assert annotation_centre(diagram.Label(elements=[flag(4.0, 2.0), flag(8.0, 6.0)])) == (
        6.0,
        4.0,
    )
    assert annotation_centre(diagram.Label(elements=[text(10.0, 4.0), flag(90.0, 90.0)])) == (
        10.0,
        4.0,
    )


def test_a_rotated_ellipse_is_measured_turned():
    from pydexpi.toolkits.diagram_toolkit import shape_extent

    ellipse = diagram.Ellipse(
        center=diagram.Point(x=0.0, y=0.0),
        horizontalSemiAxis=10.0,
        verticalSemiAxis=1.0,
        rotation=90.0,
        fillStyle=diagram.FillStyle.TRANSPARENT,
        stroke=PIPE_LINE_STROKE,
    )
    shape = diagram.Shape(name="e", symbolRegistrationNumber="e", primitives=[ellipse])

    assert shape_extent(shape) == pytest.approx((-1.0, -10.0, 1.0, 10.0))


# --- parent_group: the holder of a drawn label ----------------------------------------------


def _every_group(root):
    """Every group under `root`, depth first, and the root's own children first."""
    for child in root.groups:
        yield child
        if isinstance(child, diagram.RepresentationGroup):
            yield from _every_group(child)


def test_a_title_block_is_held_by_the_diagram_itself(loaded_example_dexpi):
    model = loaded_example_dexpi
    (title,) = [group for group in model.diagram.groups if type(group) is diagram.Label]

    assert parent_group(model.diagram, title) is model.diagram


def test_a_tag_is_held_by_the_drawing_of_what_it_tags(loaded_example_dexpi):
    model = loaded_example_dexpi
    tank = next(item for item in model.conceptualModel.taggedPlantItems if item.id == "Tank1")
    drawing = get_representation_group_of_object(model, tank)
    tag = next(group for group in drawing.groups if isinstance(group, diagram.Label))

    assert parent_group(model.diagram, tag) is drawing


def test_a_group_drawn_nowhere_has_no_holder(loaded_example_dexpi):
    model = loaded_example_dexpi
    detached = diagram.Label(elements=[])

    assert parent_group(model.diagram, detached) is None
    assert id(detached) not in parent_groups(model.diagram)
    assert parent_group(None, detached) is None
    assert parent_groups(None) == {}


def test_a_copy_that_compares_equal_is_not_the_one_held(loaded_example_dexpi):
    """Identity, not pydantic's field-by-field equality."""
    model = loaded_example_dexpi
    (title,) = [group for group in model.diagram.groups if type(group) is diagram.Label]
    twin = title.model_copy(deep=True)
    assert twin == title

    assert parent_group(model.diagram, twin) is None


def test_the_batch_agrees_with_one_group_at_a_time(loaded_example_dexpi):
    model = loaded_example_dexpi
    parents = parent_groups(model.diagram)
    groups = list(_every_group(model.diagram))
    assert len(groups) > 200, "the fixture this test rests on"

    assert len(parents) == len(groups)
    for group in groups:
        assert parents[id(group)] is parent_group(model.diagram, group)


# ---------------------------------------------------------------------------
# The symbol of a drawing: one reader
# ---------------------------------------------------------------------------


def _usage_at(x: float, y: float) -> diagram.ShapeUsage:
    return diagram.ShapeUsage(
        shape=diagram.Shape(name="Placeholder", symbolRegistrationNumber="x", primitives=[]),
        isMirrored=False,
        position=diagram.Point(x=x, y=y),
        rotation=0.0,
        scaleX=1.0,
        scaleY=1.0,
    )


def test_a_groups_own_symbol_is_what_its_own_static_holds_and_nothing_else():
    """Not a nested drawing's symbol, which draws another object; not a ``Symbol`` group's --
    a pipe flow arrow decorates a drawing that has no symbol; not a label's."""
    from pydexpi.toolkits.diagram_toolkit import (
        own_symbol_usage,
        own_symbol_usages,
        symbol_holder,
    )

    first, second, nested, arrow, tagged = (_usage_at(i, i) for i in range(5))
    inner = diagram.RepresentationGroup(
        represents=PlantModel(), groups=[diagram.Static(elements=[nested])]
    )
    outer = diagram.RepresentationGroup(
        represents=PlantModel(),
        groups=[
            diagram.PipeFlowArrow(elements=[arrow]),
            diagram.Label(elements=[tagged]),
            inner,
            diagram.Static(elements=[first]),
            diagram.Static(elements=[second]),
        ],
    )

    assert [usage.id for usage in own_symbol_usages(outer)] == [first.id, second.id]
    assert own_symbol_usage(outer) is first
    assert own_symbol_usages(inner) == [nested]
    # A group without one, and anything that is no drawing of an object.
    empty = diagram.RepresentationGroup(represents=PlantModel())
    assert own_symbol_usages(empty) == [] and own_symbol_usage(empty) is None
    assert own_symbol_usages(diagram.Static(elements=[first])) == []
    assert own_symbol_usage(None) is None
    # The holder of a usage is the group whose own symbol it is, by identity.
    assert symbol_holder(outer, second) is outer
    assert symbol_holder(outer, nested) is inner
    assert symbol_holder(outer, arrow) is None and symbol_holder(outer, tagged) is None
    assert symbol_holder(outer, nested.model_copy(deep=True)) is None


def test_every_drawing_reads_its_symbol_through_one_reader(loaded_example_dexpi):
    """``process_drawing.own_usage`` (one group's, never raising) and the holder lookup each
    read a group through ``diagram_toolkit.own_symbol_usages``. Held over every drawing of the
    reference P&ID."""
    from pydexpi.toolkits import process_drawing
    from pydexpi.toolkits.diagram_toolkit import (
        own_symbol_usage,
        own_symbol_usages,
        symbol_holder,
    )

    model = loaded_example_dexpi
    assert process_drawing.own_usage is own_symbol_usage

    drawings: dict[int, list] = {}
    for group in _every_group(model.diagram):
        if isinstance(group, diagram.RepresentationGroup) and group is not model.diagram:
            drawings.setdefault(id(group.represents), []).append(group)
    with_a_symbol = 0
    for groups in drawings.values():
        expected = [usage for group in groups for usage in own_symbol_usages(group)]
        for group in groups:
            for usage in own_symbol_usages(group):
                assert symbol_holder(model.diagram, usage) is group
            assert own_symbol_usage(group) is (own_symbol_usages(group) or [None])[0]
        with_a_symbol += bool(expected)
    # 52 of the drawing's 185 drawn objects have a symbol of their own: the eight pipe flow
    # arrows, the insulation and the slope symbol are nobody's.
    assert (len(drawings), with_a_symbol) == (185, 52)


def test_the_static_extent_leaves_out_what_decorates_a_drawing(loaded_example_dexpi):
    """A segment drawn with a flow arrow has a ``symbol_extent`` -- the arrow's box -- and no
    ``static_extent``: it places no symbol on the sheet, which is what the layout asks."""
    from pydexpi.toolkits.diagram_toolkit import static_extent

    model = loaded_example_dexpi
    with_an_arrow = [
        group
        for group in _every_group(model.diagram)
        if isinstance(group, diagram.RepresentationGroup)
        and any(isinstance(child, diagram.PipeFlowArrow) for child in group.groups)
    ]
    assert len(with_an_arrow) == 8
    for group in with_an_arrow:
        assert symbol_extent(group) is not None and static_extent(group) is None

    tank = next(
        e for e in model.conceptualModel.taggedPlantItems if getattr(e, "tagName", None) == "T4750"
    )
    group = get_representation_group_of_object(model, tank)
    assert static_extent(group) == symbol_extent(group)
    assert static_extent(model.diagram) is None and static_extent(None) is None


# --- labels the sheet places, and the equipment bar -----------------------------------------------


def _text(text: str, x: float, y: float, rotation: float = 0.0, alignment="CenterCenter"):
    return diagram.Text(
        text=text,
        position=diagram.Point(x=x, y=y),
        rotation=rotation,
        size=3.0,
        alignment=diagram.TextAlignment(alignment),
        color=diagram.Color(r=0, g=0, b=0),
        font="Calibri",
    )


def _exchanger(model):
    exchanger = model.conceptualModel.taggedPlantItems[0]
    return get_representation_group_of_object(model, exchanger)


# --- the way up of a text, and the extent of a drawing --------------------------------------------


@pytest.mark.parametrize(
    ("rotation", "readable"),
    [
        (0.0, True),
        (45.0, True),
        (89.9, True),
        (90.0, False),
        (135.0, False),
        (180.0, False),
        (269.9, False),
        (270.0, True),
        (315.0, True),
        (359.9, True),
        (360.0, True),
        (-90.0, True),
        (None, True),
        # A turn computed in floating point lands this close to the quarter it meant.
        (90.0 - 1e-12, False),
        (270.0 - 1e-12, True),
    ],
)
def test_a_text_reads_from_the_bottom_or_from_the_right(rotation, readable):
    from pydexpi.toolkits.diagram_toolkit import is_readable_rotation

    assert is_readable_rotation(rotation) is readable


def test_every_text_of_the_reference_drawing_reads_from_the_bottom_or_the_right(
    loaded_example_dexpi,
):
    """The evidence for the reading rule: 232 texts at 0 degrees and 13 at 270, none else."""
    from collections import Counter

    from pydexpi.toolkits.diagram_toolkit import is_readable_rotation
    from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

    texts = [
        text
        for text in get_all_instances_in_model(loaded_example_dexpi.diagram)
        if isinstance(text, diagram.Text)
    ]

    assert Counter(text.rotation for text in texts) == {0.0: 232, 270.0: 13}
    assert all(is_readable_rotation(text.rotation) for text in texts)


# --- what a drawing draws apart from its labels ----------------------------------------------


def test_the_extent_of_a_drawing_is_its_ports_symbols_and_lines_and_not_its_labels(
    loaded_example_dexpi,
):
    """The exchanger's drawing is its symbol and its four nozzles, 16 by 25.5; its tag, 18
    units below, and its data table, 90 units away, do not count. A piping system is as far
    across as its lines run. A label, and a drawing of labels alone, has no extent."""
    from pydexpi.toolkits.diagram_toolkit import drawing_extent
    from pydexpi.toolkits.model_toolkit import get_instances_with_attribute

    model = loaded_example_dexpi
    group = _exchanger(model)

    box = drawing_extent(group)

    assert (box.min_x, box.min_y, box.max_x, box.max_y) == (132.0, 130.75, 148.0, 156.25)
    (system,) = get_instances_with_attribute(model, "id", "PipingNetworkSystem4")
    lines = drawing_extent(get_representation_group_of_object(model, system))
    assert (lines.min_x, lines.min_y, lines.max_x, lines.max_y) == (193.0, 128.5, 241.75, 155.0)
    label = next(g for g in group.groups if isinstance(g, diagram.Label))
    assert drawing_extent(label) is None
    assert (
        drawing_extent(diagram.RepresentationGroup(represents=PlantModel(), groups=[label])) is None
    )


def test_the_nearest_point_of_a_drawing_lies_on_its_lines():
    """Beside a long straight line the nearest point is the foot of the perpendicular, not an
    end 50 units away; beyond an end it is the end. A port and a symbol's place count as
    points, a label does not, and a drawing of labels alone has none."""
    from pydexpi.toolkits.diagram_toolkit import nearest_drawn_point

    line = diagram.PolyLine(
        points=[diagram.Point(x=0.0, y=0.0), diagram.Point(x=100.0, y=0.0)], stroke=_stroke()
    )
    usage = _usage()  # placed at (100, 50)
    label = diagram.Label(elements=[_text("n", 50.0, 3.0)])
    drawing = diagram.RepresentationGroup(
        represents=PlantModel(),
        groups=[diagram.Static(elements=[line]), label],
    )

    assert nearest_drawn_point(drawing, 50.0, 3.0) == (50.0, 0.0)
    assert nearest_drawn_point(drawing, 130.0, 4.0) == (100.0, 0.0)
    assert nearest_drawn_point(drawing, -7.0, -7.0) == (0.0, 0.0)

    drawing.groups.append(diagram.Static(elements=[usage]))
    assert nearest_drawn_point(drawing, 98.0, 40.0) == (100.0, 50.0)
    assert nearest_drawn_point(label, 0.0, 0.0) is None
    only_labels = diagram.RepresentationGroup(represents=PlantModel(), groups=[label])
    assert nearest_drawn_point(only_labels, 0.0, 0.0) is None
