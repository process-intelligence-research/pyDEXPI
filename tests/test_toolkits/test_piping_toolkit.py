import logging

import pytest

from pydexpi.pydexpi_classes.plant import piping
from pydexpi.toolkits import piping_toolkit as pt
from pydexpi.toolkits.model_toolkit import clone_model


def test_segment_ends_in_connection(simple_pns_factory):
    """Test evaluating if a segment ends in a connection."""
    segment = simple_pns_factory()
    assert pt.segment_ends_in_connection(segment) is False
    assert pt.segment_ends_in_connection(segment, as_source=True) is True


def test_segments_are_connected(simple_pns_factory):
    """Test evaluating if two segments are connected"""
    segment = simple_pns_factory()
    second_segment = simple_pns_factory()  # use factory to get a new instance
    assert pt.segments_are_connected(segment, second_segment) is False
    pt.connect_piping_network_segment(
        second_segment, segment.items[-1], connector_node_index=1, as_source=True
    )
    assert (
        pt.piping_network_segment_validity_check(second_segment)[0] == pt.PipingValidityCode.VALID
    )
    assert pt.segments_are_connected(segment, second_segment) is True


def test_connect_piping_network_segment(simple_pns_factory):
    """Test the reconnecting of a piping network segment. Depends on validity
    check"""
    segment = simple_pns_factory()
    new_destination_1 = piping.BallValve(nodes=[piping.PipingNode() for i in range(2)])
    new_destination_2 = clone_model(new_destination_1)
    # Cant reconnect segment that ends in an Item
    with pytest.raises(ValueError):
        pt.connect_piping_network_segment(segment, new_destination_1, connector_node_index=0)
    # Try normal reconnection
    pt.connect_piping_network_segment(
        segment, new_destination_1, connector_node_index=1, as_source=True
    )
    assert pt.piping_network_segment_validity_check(segment)[0] == pt.PipingValidityCode.VALID
    # Reconnection not possible unless force reconnect is set to True
    with pytest.raises(pt.DexpiConnectionException):
        pt.connect_piping_network_segment(
            segment,
            new_destination_2,
            connector_node_index=1,
            as_source=True,
        )
    pt.connect_piping_network_segment(
        segment,
        new_destination_2,
        connector_node_index=1,
        as_source=True,
        force_reconnect=True,
    )
    assert pt.piping_network_segment_validity_check(segment)[0] == pt.PipingValidityCode.VALID
    # Reconnection to 1, but without a node this time
    pt.connect_piping_network_segment(
        segment,
        new_destination_2,
        as_source=True,
        force_reconnect=True,
    )
    assert pt.piping_network_segment_validity_check(segment)[0] == pt.PipingValidityCode.VALID


def test_find_final_connection(simple_pns_factory):
    """Test if the final (first) connection can be found on the simple pns"""
    segment = simple_pns_factory()
    final_connection = pt.find_final_connection(segment)
    first_connection = pt.find_final_connection(segment, as_source=True)
    assert final_connection == segment.connections[-1]
    assert first_connection == segment.connections[0]

    # Damage pns to see if this is handled
    segment.targetNode = None
    segment.targetItem = None
    with pytest.raises(pt.DexpiCorruptPipingSegmentException):
        pt.find_final_connection(segment)


def test_get_unconnected_piping_segments(simple_plant_model_factory):
    """Construct a simple Conceptual model and see if unconnected connections
    are identified"""
    model = simple_plant_model_factory()
    outlets = pt.get_unconnected_piping_segments(model)
    inlets = pt.get_unconnected_piping_segments(model, as_source=True)
    assert len(outlets) == 1
    assert len(inlets) == 1
    assert outlets[0] == model.pipingNetworkSystems[1].segments[0]
    assert inlets[0] == model.pipingNetworkSystems[0].segments[0]


def test_traverse_items_and_connections():
    """Test traversing through connected items and connections."""
    # Create test components
    items = [piping.BallValve(nodes=[piping.PipingNode() for i in range(2)]) for _ in range(2)]
    connections = [piping.Pipe() for _ in range(5)]
    items.append(piping.PipeTee(nodes=[piping.PipingNode() for i in range(3)]))

    # Connect components
    connections[0].targetItem = items[0]
    connections[0].targetNode = items[0].nodes[0]

    connections[1].sourceItem = items[0]
    connections[1].sourceNode = items[0].nodes[1]
    connections[1].targetItem = items[1]
    connections[1].targetNode = items[1].nodes[0]

    connections[2].sourceItem = items[1]
    connections[2].sourceNode = items[1].nodes[1]
    connections[2].targetItem = items[2]
    connections[2].targetNode = items[2].nodes[0]

    connections[3].sourceItem = items[2]
    connections[3].sourceNode = items[2].nodes[1]

    connections[4].sourceItem = items[2]
    connections[4].sourceNode = items[2].nodes[2]

    traversal = pt.traverse_items_and_connections(
        items, connections, connections[0], lambda x: x == connections[4]
    )
    # Check if the traversal is correct
    assert traversal == [
        connections[0],
        items[0],
        connections[1],
        items[1],
        connections[2],
        items[2],
        connections[4],
    ]

    # Check if the traversal is correct in reverse order
    traversal = pt.traverse_items_and_connections(
        items, connections, connections[4], lambda x: x == connections[0], reverse=True
    )
    assert traversal == [
        connections[4],
        items[2],
        connections[2],
        items[1],
        connections[1],
        items[0],
        connections[0],
    ]

    # Check traversing from an item
    traversal = pt.traverse_items_and_connections(
        items, connections, items[0], lambda x: x == connections[4]
    )
    assert traversal == [
        items[0],
        connections[1],
        items[1],
        connections[2],
        items[2],
        connections[4],
    ]

    # Check traversing from an item in reverse order
    traversal = pt.traverse_items_and_connections(
        items, connections, items[2], lambda x: x == connections[0], reverse=True
    )
    assert traversal == [
        items[2],
        connections[2],
        items[1],
        connections[1],
        items[0],
        connections[0],
    ]

    # Check specifying a connection directly as end condition
    traversal = pt.traverse_items_and_connections(items, connections, items[0], connections[4])
    assert traversal == [
        items[0],
        connections[1],
        items[1],
        connections[2],
        items[2],
        connections[4],
    ]

    # Some more edge cases
    # Case 1: Traversing a single item
    single_item = piping.BallValve(nodes=[piping.PipingNode() for i in range(2)])
    traversal = pt.traverse_items_and_connections(
        [single_item], [], single_item, lambda x: x == single_item
    )
    assert traversal == [single_item]

    # Case 2: Traversing a single connection
    single_connection = piping.Pipe()
    traversal = pt.traverse_items_and_connections(
        [], [single_connection], single_connection, lambda x: x == single_connection
    )
    assert traversal == [single_connection]

    # Case 3: A little more complex end condition
    def end_condition(x):
        return bool(isinstance(x, piping.PipingConnection) and x.targetItem not in items)

    traversal = pt.traverse_items_and_connections(items, connections, connections[0], end_condition)
    assert traversal == [
        connections[0],
        items[0],
        connections[1],
        items[1],
        connections[2],
        items[2],
        connections[3],
    ]

    # Test error cases
    # Case 1: Empty items list
    with pytest.raises(pt.PipingTraversalException):
        list(
            pt.traverse_items_and_connections(
                [], connections, connections[0], lambda x: x == connections[4]
            )
        )

    # Case 2: Empty connections list
    with pytest.raises(pt.PipingTraversalException):
        list(
            pt.traverse_items_and_connections(
                items, [], connections[0], lambda x: x == connections[4]
            )
        )

    # Case 3: Starting element not in lists
    extra_connection = piping.Pipe()
    with pytest.raises(pt.PipingTraversalException):
        list(
            pt.traverse_items_and_connections(
                items, connections, extra_connection, lambda x: x == connections[4]
            )
        )

    # Case 4: Target condition never met
    with pytest.raises(pt.PipingTraversalException):
        list(pt.traverse_items_and_connections(items, connections, connections[0], lambda x: False))

    # Case 5: Disconnected items
    bad_connections = [clone_model(conn) for conn in connections]
    bad_connections[2].targetItem = None
    with pytest.raises(pt.PipingTraversalException):
        list(
            pt.traverse_items_and_connections(
                items, bad_connections, connections[0], lambda x: x == connections[4]
            )
        )

    # Case 6: Loop in connections
    loop_connections = [clone_model(conn) for conn in connections]
    loop_connections[3].targetItem = items[0]
    loop_connections[3].targetNode = items[0].nodes[0]
    with pytest.raises(pt.PipingTraversalException):
        list(
            pt.traverse_items_and_connections(
                items, loop_connections, connections[0], lambda x: x == connections[4]
            )
        )

    # Case 7: Multiple paths to same destination
    fork_connections = [clone_model(conn) for conn in connections]
    fork_connections[3].targetItem = items[2]
    fork_connections[3].targetNode = items[2].nodes[0]
    with pytest.raises(pt.PipingTraversalException):
        list(
            pt.traverse_items_and_connections(
                items, fork_connections, connections[0], lambda x: x == connections[4]
            )
        )


def test_sort_connected_items_and_connections():
    """Test sorting connections and items of a piping network segment."""

    # Test normal case starting with a connection
    # Create test items and connections
    def make_items_and_connections():
        items = [piping.BallValve(nodes=[piping.PipingNode() for i in range(2)]) for _ in range(3)]
        connections = [piping.Pipe() for _ in range(3)]
        # Set up connections in a shuffled order
        connections[0].sourceItem = items[1]
        connections[0].targetItem = items[2]
        connections[1].sourceItem = items[0]
        connections[1].targetItem = items[1]
        connections[2].sourceItem = None  # First connection has no source
        connections[2].targetItem = items[0]
        return items, connections

    items, connections = make_items_and_connections()

    # Sort connections and items
    sorted_items, sorted_connections = pt.sort_connected_items_and_connections(items, connections)

    # Check if sorting is correct
    assert sorted_connections[0] == connections[2]  # First connection (no source)
    assert sorted_connections[1] == connections[1]  # Middle connection
    assert sorted_connections[2] == connections[0]  # Last connection

    assert sorted_items[0] == items[0]  # First item
    assert sorted_items[1] == items[1]  # Middle item
    assert sorted_items[2] == items[2]  # Last item

    # Check if ordering again gives the same result
    sorted_items2, sorted_connections2 = pt.sort_connected_items_and_connections(
        sorted_items, sorted_connections
    )

    assert sorted_items2 == sorted_items
    assert sorted_connections2 == sorted_connections

    # Test normal case starting with an item
    # Add a source item to the first connection
    items, connections = make_items_and_connections()
    new_item = piping.BallValve(nodes=[piping.PipingNode() for i in range(2)])
    connections[2].sourceItem = new_item
    items.append(new_item)

    # Sort connections and items again
    sorted_items, sorted_connections = pt.sort_connected_items_and_connections(items, connections)

    # Check if sorting is correct
    assert sorted_connections[0] == connections[2]  # First connection (with source)
    assert sorted_connections[1] == connections[1]  # Middle connection
    assert sorted_connections[2] == connections[0]  # Last connection

    assert sorted_items[0] == new_item  # New item
    assert sorted_items[1] == items[0]  # First item
    assert sorted_items[2] == items[1]  # Middle item
    assert sorted_items[3] == items[2]  # Last item

    # Test error cases
    # Case 1: Multiple starting points
    items, bad_connections = make_items_and_connections()
    bad_connections[1].sourceItem = None
    with pytest.raises(ValueError):
        pt.sort_connected_items_and_connections(items, bad_connections)

    # Case 2: Disconnected elements
    items, bad_connections = make_items_and_connections()
    bad_connections[0].targetItem = None
    with pytest.raises(ValueError):
        pt.sort_connected_items_and_connections(items, bad_connections)

    # Case 3: Loop in connections
    items, loop_connections = make_items_and_connections()
    loop_connections[0].targetItem = items[0]
    with pytest.raises(ValueError):
        pt.sort_connected_items_and_connections(items, loop_connections)


def test_sort_connected_items_and_connections_scales_to_a_long_segment():
    """A long segment sorts into exactly the order it was built in.

    This guards the *correctness* of the identity rewrite at a length the rest of the
    suite never reaches: the fixtures use three items, and the largest segment in the
    whole vendored DEXPI corpus has four. Sorting 200 is what would expose an ordering
    or start/end-element bug that a three-item chain cannot.

    It is deliberately **not** a performance regression test, and would not act as one:
    the old quadratic implementation also passes it, in about 0.4 s. Asserting a
    wall-clock bound instead would be flaky in CI, so the complexity claim is measured
    in the PR body rather than pinned here.
    """
    length = 200
    items = [piping.BallValve(nodes=[piping.PipingNode() for _ in range(2)]) for _ in range(length)]
    connections = [
        piping.Pipe(
            sourceItem=items[index],
            sourceNode=items[index].nodes[1],
            targetItem=items[index + 1],
            targetNode=items[index + 1].nodes[0],
        )
        for index in range(length - 1)
    ]

    sorted_items, sorted_connections = pt.sort_connected_items_and_connections(items, connections)

    # Identity, so a field-equal twin could not stand in for the object itself.
    assert [id(item) for item in sorted_items] == [id(item) for item in items]
    assert [id(con) for con in sorted_connections] == [id(con) for con in connections]


def test_piping_network_segment_validity_check(simple_pns_factory):
    """test some invalid piping network segments and their validity status. For
    this, use some invalid cases. Comparisons done via
    piping_toolkig.PipingValidityCode
    """

    def check_pns(segment: piping.PipingNetworkSegment):
        """Quick local namespace function for the
        piping_network_segment_validity_check"""
        return pt.piping_network_segment_validity_check(segment)

    # Case 1: Single pipe segment where pipe doesnt have the same source
    a_valve = piping.BallValve(nodes=[piping.PipingNode() for i in range(2)])
    invalid_segment = piping.PipingNetworkSegment(sourceItem=a_valve, connections=[piping.Pipe()])
    assert check_pns(invalid_segment)[0] == pt.PipingValidityCode.CONNECTION_CONVENTION_VIOLATION

    # Case 2: Segment where two pipes have the same source as pns
    invalid_segment = piping.PipingNetworkSegment(
        sourceItem=a_valve,
        connections=[piping.Pipe(sourceItem=a_valve) for i in range(2)],
    )
    assert check_pns(invalid_segment)[0] == pt.PipingValidityCode.INTERNAL_VIOLATION

    # Case 3: Segment where two pipes have the same target as pns
    invalid_segment = simple_pns_factory()  # new instance
    del invalid_segment.connections[1]
    assert check_pns(invalid_segment)[0] == pt.PipingValidityCode.INTERNAL_VIOLATION

    # Case 4: Add an unconnected item or connection
    invalid_segment = simple_pns_factory()
    invalid_segment.connections.append(piping.Pipe())
    assert check_pns(invalid_segment)[0] == pt.PipingValidityCode.INTERNAL_VIOLATION

    invalid_segment = simple_pns_factory()
    invalid_segment.items.append(piping.BallValve())
    assert check_pns(invalid_segment)[0] == pt.PipingValidityCode.INTERNAL_VIOLATION

    # Case 5: Order violation
    invalid_segment = simple_pns_factory()
    temp_item = invalid_segment.items[1]
    invalid_segment.items[1] = invalid_segment.items[0]
    invalid_segment.items[0] = temp_item
    assert check_pns(invalid_segment)[0] == pt.PipingValidityCode.INTERNAL_VIOLATION

    invalid_segment = simple_pns_factory()
    temp_connection = invalid_segment.connections[1]
    invalid_segment.connections[1] = invalid_segment.connections[0]
    invalid_segment.connections[0] = temp_connection
    assert check_pns(invalid_segment)[0] == pt.PipingValidityCode.INTERNAL_VIOLATION

    # Case 6: Node mismatch
    invalid_segment = simple_pns_factory()
    stray_node = piping.PipingNode()
    invalid_segment.connections[1].sourceNode = stray_node
    assert check_pns(invalid_segment)[0] == pt.PipingValidityCode.INTERNAL_VIOLATION
    invalid_segment = simple_pns_factory()
    invalid_segment.connections[1].targetItem = None
    assert check_pns(invalid_segment)[0] == pt.PipingValidityCode.INTERNAL_VIOLATION
    invalid_segment = simple_pns_factory()
    stray_node = piping.PipingNode()
    invalid_segment.targetNode = stray_node
    assert check_pns(invalid_segment)[0] == pt.PipingValidityCode.INTERNAL_VIOLATION

    # Final valid case
    assert check_pns(simple_pns_factory())[0] == pt.PipingValidityCode.VALID


def _branching_network():
    """A network whose only branch point is a PipeTee with two dead-end outlets."""
    items = [piping.BallValve(nodes=[piping.PipingNode() for _ in range(2)]) for _ in range(2)]
    connections = [piping.Pipe() for _ in range(5)]
    items.append(piping.PipeTee(nodes=[piping.PipingNode() for _ in range(3)]))

    connections[0].targetItem = items[0]
    connections[0].targetNode = items[0].nodes[0]

    connections[1].sourceItem = items[0]
    connections[1].sourceNode = items[0].nodes[1]
    connections[1].targetItem = items[1]
    connections[1].targetNode = items[1].nodes[0]

    connections[2].sourceItem = items[1]
    connections[2].sourceNode = items[1].nodes[1]
    connections[2].targetItem = items[2]
    connections[2].targetNode = items[2].nodes[0]

    # The two branches out of the tee, neither of which leads anywhere.
    connections[3].sourceItem = items[2]
    connections[3].sourceNode = items[2].nodes[1]
    connections[4].sourceItem = items[2]
    connections[4].sourceNode = items[2].nodes[2]

    return items, connections


class TestFailedBranchDiagnostics:
    """Why each branch was rejected must survive the traversal that discards it.

    `traverse_items_and_connections` tries each branch out of a fitting and swallows the
    PipingTraversalException from every one that fails, then raises a single generic error.
    Without the DEBUG records the only explanation of the failure is destroyed, and the
    caller is told "no valid branch found" with nothing about what was attempted.
    """

    def test_error_message_reports_how_many_branches_were_tried(self):
        """The exception itself carries the count and points at DEBUG for the detail."""
        items, connections = _branching_network()

        with pytest.raises(pt.PipingTraversalException) as excinfo:
            pt.traverse_items_and_connections(items, connections, connections[0], lambda x: False)

        message = str(excinfo.value)
        assert "No valid branch found" in message
        assert "2 branch(es) were tried and rejected" in message
        assert "DEBUG" in message

    def test_each_rejected_branch_is_logged_at_debug(self, caplog):
        """One DEBUG record per rejected branch, and nothing louder."""
        items, connections = _branching_network()

        with (
            caplog.at_level(logging.DEBUG, logger="pydexpi"),
            pytest.raises(pt.PipingTraversalException),
        ):
            pt.traverse_items_and_connections(items, connections, connections[0], lambda x: False)

        records = [r for r in caplog.records if r.name.startswith("pydexpi")]

        # Nothing a consuming application would see at its default level.
        assert [r for r in records if r.levelno >= logging.WARNING] == []

        rejected = [r for r in records if "rejected" in r.getMessage()]
        assert len(rejected) == 2
