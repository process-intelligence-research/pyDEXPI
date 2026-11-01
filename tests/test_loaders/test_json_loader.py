import datetime
import json
import random
from collections.abc import Callable

import networkx as nx
import pytest

from pydexpi.loaders.graph_loader import GraphLoader
from pydexpi.loaders.json_serializer import JsonDeserializationElement, JsonSerializer
from pydexpi.pydexpi_classes import (
    EngineeringModel,
    Pipe,
    PipingNetworkSegment,
    PipingNetworkSystem,
)
from pydexpi.pydexpi_classes.pydexpi_classes import ConceptualObject, Note
from pydexpi.toolkits.base_model_utils import (
    get_composition_attributes,
    get_data_attributes,
    get_reference_attributes,
)
from pydexpi.toolkits.list_order import is_ordered
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

# Set a fixed random seed for reproducibility of tests that involve shuffling
random.seed(42)


def test_json_loader_dict_simple_pns(simple_pns_factory: Callable[[], PipingNetworkSegment]):
    """Test if the JSONLoader can convert a simple PNS to dict and back."""

    json_loader = JsonSerializer()
    simple_pns = simple_pns_factory()

    # Convert PNS to dict
    pns_dict = json_loader.model_to_dict(simple_pns)

    # Convert dict back to PNS
    reconstructed_pns = json_loader.dict_to_model(pns_dict)

    # Check if the original and reconstructed PNS have equal features
    assert len(simple_pns.items) == len(reconstructed_pns.items)
    assert len(simple_pns.connections) == len(reconstructed_pns.connections)
    assert simple_pns.items[0].nodes[0].id == reconstructed_pns.items[0].nodes[0].id

    # Compare via identity, which references the object ids
    assert simple_pns.connections[1].sourceItem == reconstructed_pns.connections[1].sourceItem
    assert simple_pns.connections[1].targetItem == reconstructed_pns.connections[1].targetItem
    assert simple_pns.connections[1].sourceNode == reconstructed_pns.connections[1].sourceNode

    assert not json_loader.get_loading_errors()


def test_json_loader_on_full_model(loaded_example_dexpi: EngineeringModel):
    """Test if the JSONLoader can convert a full Dexpi model to dict and back."""

    json_loader = JsonSerializer()

    # Convert Dexpi model to dict
    json_dict = json_loader.model_to_dict(loaded_example_dexpi)

    # Convert dict back to Dexpi model
    reconstructed_model = json_loader.dict_to_model(json_dict)

    assert not json_loader.get_loading_errors()

    # Compare via graph export
    gr_loader = GraphLoader()
    orig_graph = gr_loader.dexpi_to_graph(loaded_example_dexpi)
    recon_graph = gr_loader.dexpi_to_graph(reconstructed_model)

    # Check if the original and reconstructed graphs are isomorphic
    is_isomorphic = nx.is_isomorphic(
        orig_graph,
        recon_graph,
    )
    assert is_isomorphic, "The original and reconstructed graphs are not isomorphic."

    # Check via the json export. It should be the same as the original dict.
    reconstructed_json_dict = json_loader.model_to_dict(reconstructed_model)
    assert json_dict == reconstructed_json_dict, (
        "The original and reconstructed JSON dicts do not match."
    )
    assert not json_loader.get_loading_errors()

    # Compare via graph export
    gr_loader = GraphLoader()
    orig_graph = gr_loader.dexpi_to_graph(loaded_example_dexpi)
    recon_graph = gr_loader.dexpi_to_graph(reconstructed_model)

    # Check if the original and reconstructed graphs are isomorphic
    is_isomorphic = nx.is_isomorphic(
        orig_graph,
        recon_graph,
    )
    assert is_isomorphic, "The original and reconstructed graphs are not isomorphic."

    # Check via the json export. It should be the same as the original dict.
    reconstructed_json_dict = json_loader.model_to_dict(reconstructed_model)
    assert json_dict == reconstructed_json_dict, (
        "The original and reconstructed JSON dicts do not match."
    )


@pytest.mark.parametrize("explicit", [True, False])
def test_load_save_json(loaded_example_dexpi: EngineeringModel, tmp_path: str, explicit: bool):
    """Test if the JSONLoader can save and load a Dexpi model correctly."""

    json_loader = JsonSerializer(explicit=explicit)

    # Save the dict to a file
    json_loader.save(loaded_example_dexpi, tmp_path, "test_model.json")

    # Load the dict from the file
    reconstructed_model = json_loader.load(tmp_path, "test_model.json")

    # Compare via graph export
    gr_loader = GraphLoader()
    orig_graph = gr_loader.dexpi_to_graph(loaded_example_dexpi)
    recon_graph = gr_loader.dexpi_to_graph(reconstructed_model)

    # Check if the original and reconstructed graphs are isomorphic
    is_isomorphic = nx.is_isomorphic(
        orig_graph,
        recon_graph,
    )
    assert is_isomorphic, "The original and reconstructed graphs are not isomorphic."

    # Test for non-existent file ending
    json_loader.save(loaded_example_dexpi, tmp_path, "test_model2")

    # Load the dict from the file and check that no error is raised
    _ = json_loader.load(tmp_path, "test_model2.json")
    _ = json_loader.load(tmp_path, "test_model2")

    # Test loadin a non-existent file
    with pytest.raises(FileNotFoundError):
        json_loader.load(tmp_path, "non_existent_file.json")


def test_load_save_datetime(tmp_path: str):
    """Test if the JSONLoader can save and load a Dexpi model with datetime correctly."""

    basic_model = EngineeringModel(exportDateTime=datetime.datetime(2025, 1, 1, 12, 0, 0))
    json_loader = JsonSerializer()
    # Save the dict to a file
    json_loader.save(basic_model, tmp_path, "test_datetime.json")
    # Load the dict from the file
    reconstructed_model = json_loader.load(tmp_path, "test_datetime.json")
    assert basic_model.exportDateTime == reconstructed_model.exportDateTime
    assert isinstance(reconstructed_model.exportDateTime, datetime.datetime)


def test_export_to_bytes(loaded_example_dexpi: EngineeringModel):
    """Test if the JSONLoader can export a model to bytes."""
    json_loader = JsonSerializer()

    # Export to bytes
    json_bytes = json_loader.export_to_bytes(loaded_example_dexpi)

    assert isinstance(json_bytes, bytes)
    assert b"uri" in json_bytes
    assert b"composition" in json_bytes


def test_export_to_bytes_with_indent(simple_dexpi_model_factory: Callable[[], EngineeringModel]):
    """Test export_to_bytes with different indentation levels."""
    json_loader_indent_4 = JsonSerializer(indent=4)
    json_loader_indent_none = JsonSerializer(indent=None)
    model = simple_dexpi_model_factory()

    # Export with default indentation
    bytes_indent_4 = json_loader_indent_4.export_to_bytes(model)

    # Export with no indentation
    bytes_indent_none = json_loader_indent_none.export_to_bytes(model)

    # Indented version should be longer
    assert len(bytes_indent_4) > len(bytes_indent_none)

    # Both should be valid bytes
    assert isinstance(bytes_indent_4, bytes)
    assert isinstance(bytes_indent_none, bytes)


def test_export_to_stream(loaded_example_dexpi: EngineeringModel):
    """Test if the JSONLoader can export a model to a byte stream."""
    import io

    json_loader = JsonSerializer()
    stream = io.BytesIO()

    # Export to stream
    json_loader.export_to_stream(loaded_example_dexpi, stream)

    # Read from stream
    stream.seek(0)
    json_bytes = stream.read()

    assert isinstance(json_bytes, bytes)
    assert b"uri" in json_bytes
    assert b"composition" in json_bytes


def test_export_to_stream_with_indent(simple_dexpi_model_factory: Callable[[], EngineeringModel]):
    """Test export_to_stream with different indentation levels."""
    import io

    json_loader_indent_4 = JsonSerializer(indent=4)
    json_loader_indent_none = JsonSerializer(indent=None)
    model = simple_dexpi_model_factory()

    stream_indent_4 = io.BytesIO()
    stream_indent_none = io.BytesIO()

    # Export with different indentations
    json_loader_indent_4.export_to_stream(model, stream_indent_4)
    json_loader_indent_none.export_to_stream(model, stream_indent_none)

    stream_indent_4.seek(0)
    stream_indent_none.seek(0)

    bytes_indent_4 = stream_indent_4.read()
    bytes_indent_none = stream_indent_none.read()

    # Indented version should be longer
    assert len(bytes_indent_4) > len(bytes_indent_none)


def test_load_from_bytes(loaded_example_dexpi: EngineeringModel):
    """Test if the JSONLoader can load a model from bytes."""
    json_loader = JsonSerializer()

    # Export to bytes
    json_bytes = json_loader.export_to_bytes(loaded_example_dexpi)

    # Load from bytes
    reconstructed_model = json_loader.load_from_bytes(json_bytes)

    # Compare via graph export
    gr_loader = GraphLoader()
    orig_graph = gr_loader.dexpi_to_graph(loaded_example_dexpi)
    recon_graph = gr_loader.dexpi_to_graph(reconstructed_model)

    # Check if the original and reconstructed graphs are isomorphic
    is_isomorphic = nx.is_isomorphic(
        orig_graph,
        recon_graph,
    )
    assert is_isomorphic, "The original and reconstructed graphs are not isomorphic."


def test_load_from_stream(loaded_example_dexpi: EngineeringModel):
    """Test if the JSONLoader can load a model from a byte stream."""
    import io

    json_loader = JsonSerializer()

    # Export to stream
    export_stream = io.BytesIO()
    json_loader.export_to_stream(loaded_example_dexpi, export_stream)

    # Load from stream
    export_stream.seek(0)
    reconstructed_model = json_loader.load_from_stream(export_stream)

    # Compare via graph export
    gr_loader = GraphLoader()
    orig_graph = gr_loader.dexpi_to_graph(loaded_example_dexpi)
    recon_graph = gr_loader.dexpi_to_graph(reconstructed_model)

    # Check if the original and reconstructed graphs are isomorphic
    is_isomorphic = nx.is_isomorphic(
        orig_graph,
        recon_graph,
    )
    assert is_isomorphic, "The original and reconstructed graphs are not isomorphic."


def test_load_from_string(loaded_example_dexpi: EngineeringModel):
    """Test if the JSONLoader can load a model from a JSON string."""
    json_loader = JsonSerializer()

    # Export to bytes and convert to string
    json_bytes = json_loader.export_to_bytes(loaded_example_dexpi)
    json_string = json_bytes.decode("utf-8")

    # Load from string
    reconstructed_model = json_loader.load_from_string(json_string)

    # Compare via graph export
    gr_loader = GraphLoader()
    orig_graph = gr_loader.dexpi_to_graph(loaded_example_dexpi)
    recon_graph = gr_loader.dexpi_to_graph(reconstructed_model)

    # Check if the original and reconstructed graphs are isomorphic
    is_isomorphic = nx.is_isomorphic(
        orig_graph,
        recon_graph,
    )
    assert is_isomorphic, "The original and reconstructed graphs are not isomorphic."


def test_round_trip_bytes(simple_dexpi_model_factory: Callable[[], EngineeringModel]):
    """Test export to bytes and load from bytes round-trip."""
    json_loader = JsonSerializer()
    model = simple_dexpi_model_factory()

    # Export to bytes
    json_bytes = json_loader.export_to_bytes(model)

    # Load from bytes
    loaded_model = json_loader.load_from_bytes(json_bytes)

    # Export again
    json_bytes2 = json_loader.export_to_bytes(loaded_model)

    # Should produce the same output
    assert json_bytes == json_bytes2


def test_round_trip_stream(simple_dexpi_model_factory: Callable[[], EngineeringModel]):
    """Test export to stream and load from stream round-trip."""
    import io

    json_loader = JsonSerializer()
    model = simple_dexpi_model_factory()

    # Export to stream
    stream1 = io.BytesIO()
    json_loader.export_to_stream(model, stream1)

    # Load from stream
    stream1.seek(0)
    loaded_model = json_loader.load_from_stream(stream1)

    # Export again to stream
    stream2 = io.BytesIO()
    json_loader.export_to_stream(loaded_model, stream2)

    stream1.seek(0)
    stream2.seek(0)

    # Should produce the same output
    assert stream1.read() == stream2.read()


def test_canonicalization_composition():
    """Test that canonicalization produces deterministic output regardless of list order.

    Only for a list whose order carries nothing (a system's segments). A segment's connections
    are in flow order, so their order is kept (``pydexpi.toolkits.list_order``; before R3 every
    list was sorted, and this test reordered connections).
    """

    # Create two models with the same content
    model1 = PipingNetworkSystem(
        id="pns", segments=[PipingNetworkSegment(id="s1"), PipingNetworkSegment(id="s2")]
    )
    model2 = PipingNetworkSystem(
        id="pns", segments=[PipingNetworkSegment(id="s2"), PipingNetworkSegment(id="s1")]
    )

    # Serialize both models with canonicalization enabled
    json_loader_canonical = JsonSerializer(id_canonicalization=True, indent=None)
    json_bytes1 = json_loader_canonical.export_to_bytes(model1)
    json_bytes2 = json_loader_canonical.export_to_bytes(model2)

    # With canonicalization, output should be identical despite different input order
    assert json_bytes1 == json_bytes2, "Canonicalized outputs should be identical"

    # An ordered list keeps its order.
    ordered1 = PipingNetworkSegment(id="pns1", connections=[Pipe(id="pipe1"), Pipe(id="pipe2")])
    ordered2 = PipingNetworkSegment(id="pns1", connections=[Pipe(id="pipe2"), Pipe(id="pipe1")])
    assert json_loader_canonical.export_to_bytes(ordered1) != (
        json_loader_canonical.export_to_bytes(ordered2)
    )


def test_canonicalization_reference():
    """Test that canonicalization produces deterministic output for reference attributes."""
    note1 = Note(id="note1")
    note2 = Note(id="note2")

    object1 = ConceptualObject(id="obj1", referencedNotes=[note1, note2])
    object2 = ConceptualObject(id="obj1", referencedNotes=[note2, note1])

    # Serialize both models with canonicalization enabled
    json_loader_canonical = JsonSerializer(id_canonicalization=True, indent=None)
    json_bytes1 = json_loader_canonical.export_to_bytes(object1)
    json_bytes2 = json_loader_canonical.export_to_bytes(object2)

    # With canonicalization, output should be identical despite different input order
    assert json_bytes1 == json_bytes2, "Canonicalized outputs should be identical"


def test_canonicalization_data():
    """Test that canonicalization produces deterministic output for data attributes."""

    # Create two models with the same content but different order of data attributes
    model1 = PipingNetworkSegment(
        id="pns1", segmentNumber="123", nominalDiameterNumericalValueRepresentation="123"
    )
    model2 = PipingNetworkSegment(
        id="pns1", nominalDiameterNumericalValueRepresentation="123", segmentNumber="123"
    )

    # Serialize both models with canonicalization enabled
    json_loader_canonical = JsonSerializer(id_canonicalization=True, indent=None)
    json_bytes1 = json_loader_canonical.export_to_bytes(model1)
    json_bytes2 = json_loader_canonical.export_to_bytes(model2)

    # With canonicalization, output should be identical despite different input order
    assert json_bytes1 == json_bytes2, "Canonicalized outputs should be identical"


def test_canonicalization_full_model(loaded_example_dexpi: EngineeringModel):
    """Test that canonicalization produces deterministic output for a full model."""

    loaded_example_dexpi_copy = loaded_example_dexpi.model_copy(deep=True)

    # Shuffle the unordered attribute lists in the copy to change the order of items. An ordered
    # list (``pydexpi.toolkits.list_order``: a polyline's points, a group's elements, a segment's
    # flow) is left alone: its order is part of the model, and the canonical form keeps it.
    all_copy_instances = get_all_instances_in_model(loaded_example_dexpi_copy)
    for instance in all_copy_instances:
        attributes = {
            **get_composition_attributes(instance),
            **get_reference_attributes(instance),
            **get_data_attributes(instance),
        }
        for attr in attributes:
            attr_val = getattr(instance, attr)
            if isinstance(attr_val, list) and not is_ordered(instance, attr):
                random.shuffle(attr_val)

    # Serialize the model with canonicalization enabled
    json_loader_canonical = JsonSerializer(id_canonicalization=True, indent=None)
    json_bytes1 = json_loader_canonical.export_to_bytes(loaded_example_dexpi)

    # Serialize the same model again to check for consistency
    json_bytes2 = json_loader_canonical.export_to_bytes(loaded_example_dexpi_copy)

    # With canonicalization, output should be identical across multiple serializations
    assert json_bytes1 == json_bytes2, (
        "Canonicalized outputs should be identical across serializations"
    )

    # Reversing an ordered list -- the drawing's z-order -- is a difference.
    loaded_example_dexpi_copy.diagram.groups.reverse()
    assert json_loader_canonical.export_to_bytes(loaded_example_dexpi_copy) != json_bytes1


class TestJsonSourceLocations:
    """Test that loading errors point back at the JSON that caused them."""

    @staticmethod
    def _model_with_bad_reference() -> str:
        """Build a document whose nested item declares a reference field that does not exist."""
        return json.dumps(
            {
                "id": "model-1",
                "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/EngineeringModel",
                "composition": {
                    "conceptualModel": {
                        "id": "conceptual-1",
                        "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/PlantModel",
                        "composition": {
                            "taggedPlantItems": [
                                {
                                    "id": "tank-1",
                                    "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/Tank",
                                    "reference": {"notAField": "nope"},
                                }
                            ]
                        },
                    }
                },
            }
        )

    def test_error_reports_class_and_json_pointer(self):
        """Test that a JSON error carries its DEXPI class and a pointer to the offending value."""
        serializer = JsonSerializer()
        serializer.load_from_string(self._model_with_bad_reference())

        errors = serializer.get_loading_errors()

        assert len(errors) == 1
        assert errors[0].element == "Tank"
        assert errors[0].xpath == "/composition/conceptualModel/composition/taggedPlantItems/0"

    def test_json_errors_have_no_line_or_column(self):
        """Test that JSON errors report no position, as decoding discards it."""
        serializer = JsonSerializer()
        serializer.load_from_string(self._model_with_bad_reference())

        errors = serializer.get_loading_errors()

        assert all(error.line is None for error in errors)
        assert all(error.column is None for error in errors)

    def test_root_element_points_at_the_document_root(self):
        """Test that the root of the document is denoted by the root pointer."""
        element = JsonDeserializationElement(
            {"id": "model-1", "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/EngineeringModel"}
        )

        location = element.get_source_location()

        assert location.element == "EngineeringModel"
        assert location.xpath == "/"

    def test_pointer_escapes_reserved_characters_in_field_names(self):
        """Test that a field name containing a slash does not corrupt the pointer."""
        element = JsonDeserializationElement(
            {
                "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/EngineeringModel",
                "composition": {
                    "odd/name": {"uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/PlantModel"}
                },
            }
        )

        child = element.get_composition_attributes()["odd/name"]

        assert child.get_source_location().xpath == "/composition/odd~1name"


def test_model_to_dict_accepts_a_data_type():
    """model_to_dict is annotated for data types too (single values are serialized
    with it): a data type has a uri and data, and no id."""
    from pydexpi.pydexpi_classes.core.diagram import Point

    assert JsonSerializer(indent=None).model_to_dict(Point(x=1.0, y=2.0)) == {
        "uri": Point.uri,
        "data": {"x": 1.0, "y": 2.0},
    }
