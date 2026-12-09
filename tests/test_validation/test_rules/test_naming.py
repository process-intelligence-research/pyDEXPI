"""Tests for how validation messages name referenced objects."""

import pytest

from pydexpi.pydexpi_classes.plant import piping
from pydexpi.pydexpi_classes.pydexpi_classes import ProcessNozzle, Transmitter
from pydexpi.toolkits.display_name import compose_messages
from pydexpi.validation.rules._naming import distinct_object_names, referenced_object_name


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


class TestDistinctObjectNames:
    """Objects one message names are told apart when they read alike (#66)."""

    def test_objects_that_read_alike_get_their_ids(self):
        """A tag is unique only within its owner: two vessels each have a nozzle N1."""
        first, second = (
            ProcessNozzle(id="Nozzle1", subTagName="N1"),
            ProcessNozzle(id="Nozzle3", subTagName="N1"),
        )
        assert referenced_object_name(first) == referenced_object_name(second)

        assert distinct_object_names(first, second) == [
            f"{referenced_object_name(first)} Nozzle1",
            f"{referenced_object_name(second)} Nozzle3",
        ]

    def test_objects_that_read_differently_keep_their_names(self):
        valve = piping.BallValve(pipingComponentName="66KL21")
        node = piping.PipingNode(id="PipingNode51")

        assert distinct_object_names(valve, node, None) == [
            referenced_object_name(valve),
            referenced_object_name(node),
            "none",
        ]

    def test_one_object_named_twice_is_one_object(self):
        valve = piping.BallValve(pipingComponentName="66KL21")

        assert distinct_object_names(valve, valve) == ["Ball Valve (66KL21)"] * 2

    def test_untagged_objects_whose_id_shows_are_already_apart(self):
        """An id the caption shows, or one already appended, is not appended again."""
        shown = piping.PipingNode(id="PipingNode51"), piping.PipingNode(id="PipingNode52")
        minted = piping.PipingNode(), piping.PipingNode()

        assert distinct_object_names(*shown) == [referenced_object_name(n) for n in shown]
        assert distinct_object_names(*minted) == [referenced_object_name(n) for n in minted]
        assert distinct_object_names(*minted) == [f"Piping Node {n.id}" for n in minted]

    def test_tagged_objects_with_generated_ids_get_them_too(self):
        """A minted id is the only thing that tells two such objects apart in the message."""
        first, second = ProcessNozzle(subTagName="N1"), ProcessNozzle(subTagName="N1")

        names = distinct_object_names(first, second)

        assert names == [f"Process Nozzle (N1) {first.id}", f"Process Nozzle (N1) {second.id}"]

    def test_objects_that_also_share_their_id_stay_alike(self):
        """Nothing in a message can tell apart two objects with one tag and one id."""
        first, second = (
            ProcessNozzle(id="N", subTagName="N1"),
            ProcessNozzle(id="N", subTagName="N1"),
        )

        assert distinct_object_names(first, second) == ["Process Nozzle (N1) N"] * 2


def test_a_caption_merely_containing_the_id_does_not_show_it():
    """A device type ``PT-100 head`` holds the id ``PT`` but is not it: the id is appended."""
    transmitter = Transmitter(id="PT", deviceTypeName="PT-100 head")

    assert referenced_object_name(transmitter) == "Transmitter (PT-100 head) PT"


def test_a_subject_keeps_its_display_name_unless_it_reads_like_another():
    """An object the message is about is named by its display name, as for the affected ids."""
    first, second = piping.PipingNode(), piping.PipingNode()

    assert distinct_object_names(first, subjects=(first,)) == ["Piping Node"]
    assert distinct_object_names(first, second, subjects=(first, second)) == [
        f"Piping Node {first.id}",
        f"Piping Node {second.id}",
    ]


def test_an_id_already_appended_is_not_appended_again():
    """Two untagged objects sharing one minted id read alike, and the id is already in both."""
    first = piping.PipingNode()
    second = piping.PipingNode(id=first.id)

    assert distinct_object_names(first, second) == [f"Piping Node {first.id}"] * 2


def test_an_id_of_whitespace_is_not_appended():
    assert referenced_object_name(piping.PipingNode(id="\t")) == "Piping Node"


def test_an_id_with_whitespace_around_it_is_appended_stripped():
    first, second = ProcessNozzle(id=" Nozzle1 ", subTagName="N1"), ProcessNozzle(subTagName="N1")

    assert distinct_object_names(first, second)[0] == "Process Nozzle (N1) Nozzle1"


def test_composed_messages_name_their_objects_once():
    """An object reads the same in every message, and two reading alike are told apart even
    when no one message names both."""
    first, second = (
        ProcessNozzle(id="Nozzle1", subTagName="N1"),
        ProcessNozzle(id="Nozzle3", subTagName="N1"),
    )
    valve = piping.BallValve(pipingComponentName="66KL21")

    assert compose_messages((first, " leaves ", valve), ("then ", second), ("none: ", None)) == [
        "Process Nozzle (N1) Nozzle1 leaves Ball Valve (66KL21)",
        "then Process Nozzle (N1) Nozzle3",
        "none: none",
    ]


def test_composed_subjects_keep_their_display_names():
    first, second = piping.PipingNode(), piping.PipingNode()

    assert compose_messages(("about ", first), ("beside ", second), subjects=(first,)) == [
        "about Piping Node",
        f"beside Piping Node {second.id}",
    ]


@pytest.mark.parametrize("message", ["a string", (5,), (object(),)])
def test_a_message_of_other_parts_is_refused(message):
    with pytest.raises(TypeError):
        compose_messages(message)


def test_a_message_may_be_any_sequence_read_once():
    valve = piping.BallValve(pipingComponentName="66KL21")

    assert compose_messages(part for part in ("the ", valve)) == ["the Ball Valve (66KL21)"]
