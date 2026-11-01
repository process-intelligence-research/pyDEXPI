"""Shared fixtures for validation rules tests."""

from pytest import fixture

from pydexpi.pydexpi_classes.plant import piping


@fixture
def empty_segment():
    """Fixture for empty piping network segment."""
    return piping.PipingNetworkSegment(
        items=[],
        connections=[],
        sourceItem=None,
        sourceNode=None,
        targetItem=None,
        targetNode=None,
    )


@fixture
def single_item_segment():
    """Fixture for segment with single item and no connections."""
    valve = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
    return piping.PipingNetworkSegment(
        items=[valve],
        connections=[],
        sourceItem=valve,
        sourceNode=valve.nodes[0],
        targetItem=valve,
        targetNode=valve.nodes[1],
    )


@fixture
def single_connection_segment():
    """Fixture for segment with single connection and no internal items."""
    external_valve1 = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
    external_valve2 = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
    conn = piping.Pipe(
        sourceItem=external_valve1,
        sourceNode=external_valve1.nodes[1],
        targetItem=external_valve2,
        targetNode=external_valve2.nodes[0],
    )
    return piping.PipingNetworkSegment(
        items=[],
        connections=[conn],
        sourceItem=external_valve1,
        sourceNode=external_valve1.nodes[1],
        targetItem=external_valve2,
        targetNode=external_valve2.nodes[0],
    )


@fixture
def single_connection_no_source_or_target_segment():
    """Fixture for segment with single connection and no source/target items."""
    conn = piping.Pipe(sourceItem=None, targetItem=None)
    return piping.PipingNetworkSegment(
        items=[],
        connections=[conn],
        sourceItem=None,
        sourceNode=None,
        targetItem=None,
        targetNode=None,
    )


@fixture
def basic_segment():
    """Fixture for basic segment with two items and one connection."""
    valve1 = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
    valve2 = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
    conn1 = piping.Pipe(
        sourceItem=valve1, sourceNode=valve1.nodes[1], targetItem=valve2, targetNode=valve2.nodes[0]
    )
    conn2 = piping.Pipe(
        sourceItem=valve2, sourceNode=valve2.nodes[1], targetItem=None, targetNode=None
    )
    return piping.PipingNetworkSegment(
        items=[valve1, valve2],
        connections=[conn1, conn2],
        sourceItem=valve1,
        sourceNode=valve1.nodes[0],
        targetItem=None,
        targetNode=None,
    )
