"""Tests for the Y-down normalization of Proteus drawing coordinates."""

from pydexpi.loaders.proteus_serializer.proteus_parser.drawing_normalization import (
    normalize_drawing_orientation,
)
from pydexpi.pydexpi_classes.core import diagram as core_diagram
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Color,
    DashStyle,
    EngineeringModel,
    PlantModel,
    ShapeCatalogue,
)


def _stroke() -> core_diagram.Stroke:
    return core_diagram.Stroke(color=Color(r=0, g=0, b=0), dashStyle=DashStyle.SOLID, width=1.0)


def _make_model() -> EngineeringModel:
    """Build a model with one catalogue shape and one absolute-space group."""
    shape = core_diagram.Shape(
        name="local-shape",
        symbolRegistrationNumber="",
        primitives=[
            core_diagram.PolyLine(
                points=[core_diagram.Point(x=0.0, y=10.0), core_diagram.Point(x=5.0, y=-10.0)],
                stroke=_stroke(),
            ),
            core_diagram.EllipseArc(
                center=core_diagram.Point(x=0.0, y=0.0),
                horizontalSemiAxis=4.0,
                verticalSemiAxis=4.0,
                startAngle=180.0,
                endAngle=350.0,
                rotation=0.0,
                stroke=_stroke(),
            ),
        ],
    )
    usage = core_diagram.ShapeUsage(
        shape=shape,
        position=core_diagram.Point(x=50.0, y=30.0),
        rotation=0.0,
        scaleX=1.0,
        scaleY=1.0,
        isMirrored=False,
    )
    static = core_diagram.Static(
        elements=[
            usage,
            core_diagram.Text(
                text="label",
                position=core_diagram.Point(x=10.0, y=20.0),
                rotation=0.0,
                size=2.0,
                color=Color(r=0, g=0, b=0),
                font="Arial",
                alignment=core_diagram.TextAlignment.LEFTBOTTOM,
            ),
        ]
    )
    conceptual_model = PlantModel()
    diagram = core_diagram.Diagram(
        groups=[static],
        minX=0.0,
        minY=0.0,
        maxX=200.0,
        maxY=100.0,
        name="sheet",
        represents=conceptual_model,
        backgroundColor=Color(r=255, g=255, b=255),
    )
    return EngineeringModel(
        conceptualModel=conceptual_model,
        diagram=diagram,
        shapeCatalogues=[ShapeCatalogue(name="catalogue", shapes=[shape])],
    )


def test_absolute_coordinates_flip_within_sheet_frame():
    model = _make_model()
    normalize_drawing_orientation(model)

    static = model.diagram.groups[0]
    usage, text = static.elements
    assert usage.position.y == 70.0  # 100 - 30
    assert text.position.y == 80.0  # 100 - 20
    # X coordinates and extents are untouched
    assert usage.position.x == 50.0
    assert (model.diagram.minY, model.diagram.maxY) == (0.0, 100.0)


def test_shape_local_geometry_flips_about_origin_exactly_once():
    model = _make_model()
    normalize_drawing_orientation(model)

    # The same Shape instance is reachable via the catalogue and via the usage;
    # it must be flipped once, about the local origin.
    shape = model.shapeCatalogues[0].shapes[0]
    assert shape is model.diagram.groups[0].elements[0].shape
    polyline = shape.primitives[0]
    assert [(p.x, p.y) for p in polyline.points] == [(0.0, -10.0), (5.0, 10.0)]


def test_arc_angles_negate_and_swap():
    model = _make_model()
    normalize_drawing_orientation(model)

    arc = model.shapeCatalogues[0].shapes[0].primitives[1]
    # start', end' = -end % 360, -start % 360
    assert arc.startAngle == 10.0
    assert arc.endAngle == 180.0


def test_model_without_graphics_is_untouched():
    model = EngineeringModel(conceptualModel=PlantModel())
    normalize_drawing_orientation(model)
    assert model.diagram is None
