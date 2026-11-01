"""Proteus off-page reference text survives import, templated on its data."""

import pytest
from lxml import etree

from pydexpi.loaders.error_registry import ErrorRegistry
from pydexpi.loaders.proteus_serializer.proteus_parser.core import ModuleContext, ObjectRegistry
from pydexpi.loaders.proteus_serializer.proteus_parser.parser_factory import ParserFactory
from pydexpi.loaders.public import load_xml_file
from pydexpi.loaders.xml_parsing import parse_xml_file
from pydexpi.pydexpi_classes import RepresentationGroup, Text
from pydexpi.toolkits.label_toolkit import render_text_template
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

FILENAME = "C02V03-VER.EX02.xml"


def test_c02_reference_label_is_drawn_at_the_normalized_position(
    training_test_cases_dir,
):
    path = training_test_cases_dir / FILENAME
    model = load_xml_file(path)
    connector = next(
        o for o in get_all_instances_in_model(model) if o.id == "FlowOutPipeOffPageConnector-1"
    )
    reference = connector.connectorReference
    groups = [
        g
        for g in get_all_instances_in_model(model)
        if isinstance(g, RepresentationGroup) and g.represents is reference
    ]
    assert len(groups) == 1
    group = groups[0]
    texts = [t for t in get_all_instances_in_model(group) if isinstance(t, Text)]
    assert len(texts) == 1
    text = texts[0]
    assert text.text == render_text_template(text.template) == "W 2765"
    fragment = text.template.fragments[0]
    assert fragment.object is reference
    assert fragment.attributeName == "ReferencedConnectorNumber"
    assert text.position.x == pytest.approx(0.2945)
    assert text.position.y == pytest.approx(model.diagram.minY + model.diagram.maxY - 0.25489)
    parent = next(
        g
        for g in get_all_instances_in_model(model)
        if isinstance(g, RepresentationGroup) and any(child is group for child in g.groups)
    )
    assert parent.represents is connector


@pytest.mark.parametrize("templated", [True, False])
def test_signal_reference_text_is_nested_under_its_connector(training_test_cases_dir, templated):
    root = parse_xml_file(training_test_cases_dir / FILENAME)
    original = root.find(".//PipeOffPageConnectorReference")
    reference = etree.fromstring(etree.tostring(original))
    reference.tag = "InformationFlowOffPageConnectorReference"
    reference.set("ComponentClass", "SignalOffPageConnectorReferenceByNumber")
    if not templated:
        text = reference.find("Text")
        text.remove(text.find("TextStringFormatSpecification"))
    element = etree.Element(
        "InformationFlowOffPageConnector", ID="signal-out", ComponentClass="SignalOffPageConnector"
    )
    element.append(reference)
    context = ModuleContext(
        element_stack=[],
        id_stack=[],
        error_registry=ErrorRegistry(),
        object_registry=ObjectRegistry(),
    )
    parser = ParserFactory().make_signal_off_page_connector_parser(context, element)
    connector = parser.compositional_pass()
    assert connector is not None
    drawing = parser.drawing_pass()
    assert drawing.represents is connector
    group = drawing.groups[0]
    assert group.represents is connector.connectorReference
    text = next(t for t in get_all_instances_in_model(group) if isinstance(t, Text))
    assert text.text == "W 2765"
    if templated:
        assert render_text_template(text.template) == "W 2765"
        assert text.template.fragments[0].object is connector.connectorReference
    else:
        assert text.template is None
    assert context.error_registry.get_errors() == []
