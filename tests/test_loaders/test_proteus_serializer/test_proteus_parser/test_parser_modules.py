"""Tests for individual Proteus parser modules.

These build a parser directly from a small XML fragment rather than loading a whole
document, so a single branch can be asserted without a 1500-object corpus file in the way.
"""

import math

import pytest

from pydexpi.loaders.error_registry import ErrorLevels, ErrorRegistry
from pydexpi.loaders.proteus_serializer.proteus_parser import parser_modules as pm
from pydexpi.loaders.proteus_serializer.proteus_parser.core import ModuleContext, ObjectRegistry
from pydexpi.loaders.xml_parsing import parse_xml_string
from pydexpi.pydexpi_classes.core import diagram as core_diagram
from pydexpi.pydexpi_classes.core.diagram import FillStyle
from pydexpi.pydexpi_classes.core.physicalQuantities import (
    PressureAbsoluteUnit,
    PressureGaugeUnit,
    TemperatureUnit,
)
from pydexpi.pydexpi_classes.plant.processEquipment import CentrifugalPump, Chamber

#: A Proteus polygon with everything ``PolygonParser`` needs to build a ``Polygon``:
#: R/G/B *and* line properties, or ``PresentationParser`` yields a bare ``Color`` and the
#: required ``Polygon.stroke`` cannot be satisfied.
_POLYGON = """<Shape><Polygon{filled}>
  <Presentation R="0" G="0" B="0" LineWeight="0.25" LineType="0"/>
  <Coordinate X="0" Y="0"/><Coordinate X="1" Y="0"/><Coordinate X="1" Y="1"/>
</Polygon></Shape>"""


def _parse_polygon(filled: str | None):
    """Parse one polygon with the given ``Filled`` attribute.

    Returns
    -------
    tuple
        The parsed ``Polygon`` (or ``None``) and the ``ErrorRegistry`` it filled.
    """
    context = ModuleContext(
        element_stack=[],
        id_stack=[],
        error_registry=ErrorRegistry(),
        object_registry=ObjectRegistry(),
    )
    attribute = "" if filled is None else f' Filled="{filled}"'
    root = parse_xml_string(_POLYGON.format(filled=attribute))
    polygon_element = root.find("Polygon")

    parser = pm.PolygonParser(
        context,
        root,
        presentation_parsers=[pm.PresentationParser(context, polygon_element.find("Presentation"))],
        coordinate_parsers=[
            pm.CoordinateParser(context, c) for c in polygon_element.findall("Coordinate")
        ],
    )
    return parser.compositional_pass(), context.error_registry


class TestPolygonFillStyle:
    """``Filled`` resolution, including the fallback path."""

    @pytest.mark.parametrize(
        ("filled", "expected"),
        [("0", FillStyle.HATCH), ("1", FillStyle.SOLID), ("2", FillStyle.TRANSPARENT)],
    )
    def test_valid_index_resolves(self, filled, expected):
        """A valid 0-based index selects the corresponding member, with no registry entry."""
        polygon, registry = _parse_polygon(filled)
        assert polygon is not None
        assert polygon.fillStyle == expected
        assert registry.get_errors() == []

    def test_absent_filled_uses_the_default(self):
        """A polygon with no ``Filled`` attribute is solid and reports nothing.

        This is the regression guard for the default itself: it used to be spelled
        ``FillStyle.Solid``, which is not a member name -- the members are ``HATCH``,
        ``SOLID`` and ``TRANSPARENT`` -- so evaluating it raised ``AttributeError``. The
        decorator on ``compositional_pass`` caught that, registered an error and returned
        ``None``, which dropped *every* polygon regardless of its ``Filled`` value.
        """
        polygon, registry = _parse_polygon(None)
        assert polygon is not None
        assert polygon.fillStyle == FillStyle.SOLID
        assert registry.get_errors() == []

    def test_negative_index_warns_and_falls_back(self):
        """``Filled="-1"`` must warn and default, not silently resolve.

        ``-1`` is a conventional "true" in several legacy CAD exporters. Before the guard in
        ``resolve_enum_member`` it wrapped around to the last member, ``TRANSPARENT`` -- the
        semantic opposite of "filled" -- with nothing in the registry. This is the
        parser-level half: the guard raises ``IndexError`` and this call site turns
        it into a warning plus the default.
        """
        polygon, registry = _parse_polygon("-1")
        assert polygon is not None
        assert polygon.fillStyle == FillStyle.SOLID

        warnings_ = registry.get_errors([ErrorLevels.WARNING])
        assert len(warnings_) == 1
        assert "Invalid Filled attribute '-1'" in warnings_[0].message

    def test_non_numeric_still_warns_and_falls_back(self):
        """The pre-existing ``ValueError`` path is unchanged by the negative-index guard."""
        polygon, registry = _parse_polygon("bogus")
        assert polygon is not None
        assert polygon.fillStyle == FillStyle.SOLID
        assert len(registry.get_errors([ErrorLevels.WARNING])) == 1


class TestUnresolvableSegmentEndpoints:
    """A ``FromID``/``ToID`` the registry does not hold must not be silently replaced.

    ``PipingNetworkSegmentParser.reference_pass`` infers the segment's first (last) element as
    its source (target) when the document names no external one. That inference used to be
    gated on ``sourceItem is None``, which is also true after an explicit ``FromID`` failed to
    resolve -- so a dangling reference was answered by substituting an *internal* item for the
    external one the document named. The substitution changed the segment's topology, and no
    error said so, because the unresolved-reference error had already been filed and moved past.

    Exercised end to end rather than on a hand-built parser: the inference depends on the
    element ordering, ``item_parsers`` membership and the registry all lining up, and a
    fragment that stubbed those would stop testing the thing that broke. ``I01V01`` is the
    smallest corpus file whose segment both carries a ``FromID`` and begins with an item.
    """

    SEGMENT_ID = "PipingNetworkSegment-1"

    @staticmethod
    def _load(xml: str):
        """Load a Proteus document from a string, returning the model and its registry."""
        from pydexpi.loaders.proteus_serializer.proteus_parser.core import ProteusLoader
        from pydexpi.loaders.proteus_serializer.proteus_parser.parser_factory import ParserFactory

        loader = ProteusLoader(ParserFactory())
        return loader.load_xmlstring(xml), loader.error_registry

    @classmethod
    def _segment(cls, model):
        return next(
            segment
            for system in model.conceptualModel.pipingNetworkSystems
            for segment in system.segments
            if segment.id == cls.SEGMENT_ID
        )

    def test_resolvable_from_id_sets_the_external_source(self, training_test_cases_dir):
        """The control: an intact document resolves ``FromID`` to the external nozzle."""
        xml = (training_test_cases_dir / "I01V01-VER.EX01.xml").read_text(encoding="utf-8")
        model, registry = self._load(xml)

        segment = self._segment(model)
        assert type(segment.sourceItem).__name__ == "Nozzle"
        assert not [
            entry
            for entry in registry.get_errors([ErrorLevels.ERROR])
            if "Could not resolve source item" in entry.message
        ]

    def test_dangling_from_id_leaves_the_source_unset(self, training_test_cases_dir):
        """A ``FromID`` absent from the registry leaves ``sourceItem`` unset, with one error.

        Without the ``from_id is None`` gate this asserted ``BlindFlange`` -- the segment's own
        first item, promoted to an endpoint it was never meant to be.
        """
        xml = (training_test_cases_dir / "I01V01-VER.EX01.xml").read_text(encoding="utf-8")
        broken = xml.replace('FromID="Nozzle-1"', 'FromID="Nozzle-does-not-exist"', 1)
        assert broken != xml, "fixture no longer contains the FromID this test rewrites"

        model, registry = self._load(broken)

        segment = self._segment(model)
        assert segment.sourceItem is None
        assert segment.sourceNode is None
        # The item that used to be substituted is still in the segment, where it belongs.
        assert [type(item).__name__ for item in segment.items] == ["BlindFlange"]

        unresolved = [
            entry
            for entry in registry.get_errors([ErrorLevels.ERROR])
            if "Nozzle-does-not-exist" in entry.message
        ]
        assert len(unresolved) == 1
        assert "Leaving the segment source unset" in unresolved[0].message


#: One attribute set, with whatever attributes a test needs in it.
_ATTRIBUTE_SET = """<Equipment>
<GenericAttributes Set="DexpiAttributes">{attributes}</GenericAttributes>
</Equipment>"""


def _parse_attributes(attributes: str, component_class=Chamber):
    """Parse one attribute set for `component_class`.

    Returns
    -------
    tuple
        The parsed attribute dict and the ``ErrorRegistry`` it filled.
    """
    context = ModuleContext(
        element_stack=[],
        id_stack=[],
        error_registry=ErrorRegistry(),
        object_registry=ObjectRegistry(),
    )
    root = parse_xml_string(_ATTRIBUTE_SET.format(attributes=attributes))
    parser = pm.GenericAttributeParser(context, root)
    return parser.compositional_pass(component_class), context.error_registry


def _quantity(name: str, value: str, units: str | None) -> str:
    unit_attribute = "" if units is None else f' Units="{units}"'
    return f'<GenericAttribute Name="{name}" Value="{value}" Format="double"{unit_attribute}/>'


#: Chamber carries the quantity attributes; SubTagName is its string one.
_TAG = '<GenericAttribute Name="SubTagName" Value="C1" Format="string"/>'


class TestQuantityUnits:
    """The unit comes from the element's own ``Units``.

    It cannot come from the field's annotation: under DEXPI 2.0 every quantity field is
    annotated ``PhysicalQuantity``, whose ``unit`` is the memberless base enum, so passing the
    annotation raised a validation error -- and the broad ``except`` around it discarded every
    attribute in the set.
    """

    def test_a_quantity_carries_its_own_unit(self):
        attributes, registry = _parse_attributes(
            _quantity("LowerLimitDesignTemperature", "-45", "DegreeCelsius")
        )

        quantity = attributes["lowerLimitDesignTemperature"]
        assert (quantity.value, quantity.unit) == (-45.0, TemperatureUnit.DEGREECELSIUS)
        assert registry.get_errors([ErrorLevels.ERROR, ErrorLevels.WARNING]) == []

    def test_a_bare_pressure_literal_is_read_as_gauge_and_says_so(self):
        """``PressureAbsoluteUnit`` and ``PressureGaugeUnit`` share every literal, and a
        Proteus file distinguishes neither in ``Units`` nor in ``UnitsURI``. DEXPI's own
        DEXPI 2.0 rendering of the same plant (``data/reference_pid.xml``) carries these values
        as gauge, so that is what the file is read as -- recorded at INFO, never silently."""
        attributes, registry = _parse_attributes(_quantity("UpperLimitDesignPressure", "60", "Bar"))

        quantity = attributes["upperLimitDesignPressure"]
        assert (quantity.value, quantity.unit) == (60.0, PressureGaugeUnit.BAR)
        assert registry.get_errors([ErrorLevels.ERROR, ErrorLevels.WARNING]) == []
        (note,) = registry.get_errors([ErrorLevels.INFO])
        assert "ambiguous" in note.message and "PressureGaugeUnit.Bar" in note.message

    def test_a_bare_pressure_literal_follows_the_spec_binding(self):
        """DEXPI 2.0.1 binds ``differentialPressure`` to ``PressureAbsoluteUnit``, so a bare
        ``"Bar"`` there is absolute, not the gauge reading the file-level fallback assumes."""
        attributes, registry = _parse_attributes(
            _quantity("DifferentialPressure", "3", "Bar"), component_class=CentrifugalPump
        )

        quantity = attributes["differentialPressure"]
        assert (quantity.value, quantity.unit) == (3.0, PressureAbsoluteUnit.BAR)
        assert quantity.unit is not PressureGaugeUnit.BAR
        assert registry.get_errors([ErrorLevels.ERROR, ErrorLevels.WARNING]) == []
        (note,) = registry.get_errors([ErrorLevels.INFO])
        assert "PressureAbsoluteUnit.Bar" in note.message and "2.0.1" in note.message

    @pytest.mark.parametrize(
        ("attribute", "expected"),
        [
            (_quantity("UpperLimitDesignPressure", "60", None), "no Units"),
            (_quantity("UpperLimitDesignPressure", "60", "Furlong"), "does not resolve"),
            (_quantity("UpperLimitDesignPressure", "quite high", "Bar"), "non-numeric"),
        ],
        ids=["no units", "unknown unit", "non-numeric value"],
    )
    def test_an_unreadable_quantity_costs_only_itself(self, attribute, expected):
        """The rest of the set survives. It used to cost every attribute in it: loading
        ``E01V02-VER.EX01.xml`` lost ``Tank.tagName`` to three bad quantities."""
        attributes, registry = _parse_attributes(_TAG + attribute)

        assert attributes == {"subTagName": "C1"}
        (warning,) = registry.get_errors([ErrorLevels.WARNING])
        assert expected in warning.message
        assert registry.get_errors([ErrorLevels.ERROR, ErrorLevels.CRITICAL]) == []

    def test_a_whole_set_is_no_longer_discarded(self):
        """Two good quantities and a bad one, all in one set."""
        attributes, _registry = _parse_attributes(
            _TAG
            + _quantity("LowerLimitDesignTemperature", "-45", "DegreeCelsius")
            + _quantity("UpperLimitDesignPressure", "60", "Furlong")
            + _quantity("UpperLimitDesignTemperature", "120", "DegreeCelsius")
        )

        assert set(attributes) == {
            "subTagName",
            "lowerLimitDesignTemperature",
            "upperLimitDesignTemperature",
        }
        assert attributes["upperLimitDesignTemperature"].unit == TemperatureUnit.DEGREECELSIUS


class TestForwardReferenceResolution:
    """The parser once resolved forward references through the private
    ``ForwardRef._evaluate`` without ``type_params``, whose DeprecationWarning the broad
    ``except`` turned into a discarded attribute set under ``-W error``."""

    def test_a_forward_referenced_annotation_still_parses(self):
        attributes, registry = _parse_attributes(_TAG)

        assert attributes == {"subTagName": "C1"}
        assert registry.get_errors([ErrorLevels.ERROR, ErrorLevels.WARNING]) == []

    def test_resolution_uses_the_public_api(self):
        """``typing.get_type_hints``, which takes the same arguments on 3.12 and 3.13."""
        import inspect

        source = inspect.getsource(pm._resolved_annotations)
        assert "get_type_hints" in source
        assert "_evaluate" not in inspect.getsource(pm.GenericAttributeParser)


class TestShapeGeometryBox:
    """The escape check measures an arc by its sweep, rotated or not, in the parser's
    Y-up frame; flipped to Y-down by the normalization, it is the box every extent measures."""

    @staticmethod
    def _shape(*primitives):
        return core_diagram.Shape(
            name="head", symbolRegistrationNumber="head", primitives=primitives
        )

    @staticmethod
    def _arc(rotation, start, end):
        return core_diagram.EllipseArc(
            center=core_diagram.Point(x=3.0, y=-2.0),
            horizontalSemiAxis=21.25,
            verticalSemiAxis=12.5,
            rotation=rotation,
            startAngle=start,
            endAngle=end,
            stroke=core_diagram.Stroke(
                color=core_diagram.Color(r=0, g=0, b=0),
                dashStyle=core_diagram.DashStyle.SOLID,
                width=0.25,
            ),
        )

    @pytest.mark.parametrize("rotation", [0.0, 30.0, 90.0, 250.0])
    @pytest.mark.parametrize(("start", "end"), [(61.9, 118.1), (300.0, 40.0), (5.0, 5.0)])
    def test_the_box_is_the_drawn_arcs_in_both_frames(self, rotation, start, end):
        from pydexpi.loaders.proteus_serializer.proteus_parser import drawing_normalization
        from pydexpi.toolkits.diagram_toolkit import shape_extent

        shape = self._shape(self._arc(rotation, start, end))
        min_x, min_y, max_x, max_y = pm.ShapeUsageParser._shape_geometry_bbox(shape)

        drawing_normalization._flip_shape_local(shape, set())

        assert shape_extent(shape) == pytest.approx((min_x, -max_y, max_x, -min_y))

    def test_an_unrotated_head_is_its_sweep_not_its_ellipse(self):
        box = pm.ShapeUsageParser._shape_geometry_bbox(self._shape(self._arc(0.0, 61.9, 118.1)))

        assert box[0] == pytest.approx(3.0 - 21.25 * math.cos(math.radians(61.9)))
        assert box[3] == pytest.approx(-2.0 + 12.5)

    def test_a_rotated_arc_is_no_longer_its_unrotated_ellipse(self):
        """The fallback for a rotated arc was the unrotated ellipse's box, which for a quarter
        turn is the wrong way round."""
        box = pm.ShapeUsageParser._shape_geometry_bbox(self._shape(self._arc(90.0, 0.0, 0.0)))

        assert box == pytest.approx((3.0 - 12.5, -2.0 - 21.25, 3.0 + 12.5, -2.0 + 21.25))

    def test_a_primitive_that_is_not_finite_is_left_out(self):
        arc = self._arc(0.0, 61.9, 118.1)
        arc.startAngle = math.nan
        line = core_diagram.PolyLine(
            points=[core_diagram.Point(x=0.0, y=0.0), core_diagram.Point(x=1.0, y=math.inf)],
            stroke=arc.stroke,
        )

        assert pm.ShapeUsageParser._shape_geometry_bbox(self._shape(arc)) is None
        assert pm.ShapeUsageParser._shape_geometry_bbox(self._shape(line)) == (0.0, 0.0, 0.0, 0.0)
