"""Tests for how validation messages name referenced objects."""

from pydexpi.pydexpi_classes.plant import piping
from pydexpi.pydexpi_classes.pydexpi_classes import Transmitter
from pydexpi.validation.rules._naming import referenced_object_name


def test_tagged_object_is_its_display_name():
    valve = piping.BallValve(pipingComponentName="66KL21")
    assert referenced_object_name(valve) == "Ball Valve (66KL21)"


def test_untagged_object_with_a_generated_id_keeps_the_id():
    """The message is the only pointer to the node, so the minted id stays in it."""
    node = piping.PipingNode()
    assert referenced_object_name(node) == f"Piping Node {node.id}"


def test_file_supplied_id_is_not_repeated():
    node = piping.PipingNode(id="PipingNode51")
    assert referenced_object_name(node) == "Piping Node (PipingNode51)"


def test_device_type_caption_still_gets_the_id():
    """A device type is not a tag: many transmitters share it."""
    transmitter = Transmitter(deviceTypeName="Electric")
    assert referenced_object_name(transmitter) == f"Transmitter (Electric) {transmitter.id}"


def test_unset_reference():
    assert referenced_object_name(None) == "none"
