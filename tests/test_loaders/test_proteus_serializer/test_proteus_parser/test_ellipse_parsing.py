"""Contract tests for Proteus Ellipse/Circle size semantics.

Proteus encodes an Ellipse with the FULL axis lengths (``PrimaryAxis``,
``SecondaryAxis``), while a Circle carries the half-measure ``Radius``. The pydexpi
``Ellipse`` class stores semi-axes, so the parser must halve ellipse axes and must NOT
halve circle radii. These tests pin that contract independently of any fixture file, so
the two branches cannot later be "unified" into a single conversion.
"""

import xml.etree.ElementTree as ET

from pydexpi.loaders.proteus_serializer.proteus_parser.core import (
    ErrorRegistry,
    ModuleContext,
    ObjectRegistry,
)
from pydexpi.loaders.proteus_serializer.proteus_parser.parser_factory import ParserFactory

PRESENTATION = '<Presentation R="0" G="0" B="0" LineType="Solid" LineWeight="0.25" />'
POSITION = (
    '<Position><Location X="10" Y="20" Z="0" /><Axis X="0" Y="0" Z="1" />'
    '<Reference X="1" Y="0" Z="0" /></Position>'
)


def _parse_ellipse_xml(xml_string: str):
    element = ET.fromstring(xml_string)
    context = ModuleContext(
        element_stack=[element.tag],
        id_stack=[None],
        error_registry=ErrorRegistry(),
        object_registry=ObjectRegistry(),
    )
    return ParserFactory().make_ellipse_parser(context, element).compositional_pass()


def test_ellipse_primary_and_secondary_axes_are_full_lengths():
    """PrimaryAxis=80 / SecondaryAxis=60 must come out as semi-axes 40 / 30."""
    ellipse = _parse_ellipse_xml(
        f'<Ellipse PrimaryAxis="80" SecondaryAxis="60">{PRESENTATION}{POSITION}</Ellipse>'
    )
    assert ellipse is not None
    assert ellipse.horizontalSemiAxis == 40.0
    assert ellipse.verticalSemiAxis == 30.0
    # The rendered width/height are therefore 80 x 60, not 160 x 120.


def test_circle_radius_is_already_a_semi_axis_and_must_not_be_halved():
    """Circle Radius=40 is a half-measure already and must remain semi-axis 40."""
    circle = _parse_ellipse_xml(f'<Circle Radius="40">{PRESENTATION}{POSITION}</Circle>')
    assert circle is not None
    assert circle.horizontalSemiAxis == 40.0
    assert circle.verticalSemiAxis == 40.0
