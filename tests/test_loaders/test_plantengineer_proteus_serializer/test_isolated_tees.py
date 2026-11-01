"""Tests for isolated PipeTee cleanup for PlantEngineer Proteus data."""

from pydexpi.loaders.plantengineer_proteus_serializer.isolated_tees import (
    get_isolated_pipe_tees,
    remove_isolated_pipe_tees,
)
from pydexpi.pydexpi_classes.plant import piping
from pydexpi.pydexpi_classes.pydexpi_classes import PlantModel


def _make_isolated_tee_system() -> tuple[piping.PipingNetworkSystem, piping.PipeTee]:
    """PipingNetworkSystem containing a single PipeTee with no piping attached to it."""
    tee = piping.PipeTee(nodes=[piping.PipingNode() for _ in range(3)])
    segment = piping.PipingNetworkSegment(items=[tee])
    return piping.PipingNetworkSystem(segments=[segment]), tee


def _make_self_referencing_isolated_tee_system() -> tuple[
    piping.PipingNetworkSystem, piping.PipeTee
]:
    """Isolated PipeTee whose owning segment sets sourceItem/targetItem to itself.

    This is the usual convention for a single-item segment (source and target both equal the
    one item) and must not keep the segment alive once the tee is removed.
    """
    tee = piping.PipeTee(nodes=[piping.PipingNode() for _ in range(3)])
    segment = piping.PipingNetworkSegment(items=[tee], sourceItem=tee, targetItem=tee)
    return piping.PipingNetworkSystem(segments=[segment]), tee


def _make_branching_tee_system() -> tuple[piping.PipingNetworkSystem, piping.PipeTee]:
    """PipingNetworkSystem with a PipeTee that is a real branch point.

    One segment owns the tee, a second, unconnected segment references it externally as its
    sourceItem. This mirrors how a tee's second outlet is wired without needing a full
    PipingConnection for the test.
    """
    tee = piping.PipeTee(nodes=[piping.PipingNode() for _ in range(3)])
    owner_segment = piping.PipingNetworkSegment(items=[tee])
    branch_segment = piping.PipingNetworkSegment(sourceItem=tee)
    system = piping.PipingNetworkSystem(segments=[owner_segment, branch_segment])
    return system, tee


def _make_pipe_referenced_tee_system() -> tuple[
    piping.PipingNetworkSystem, piping.PipingNetworkSystem, piping.PipeTee
]:
    """PipeTee referenced only by a pipe living in a different segment's connections list.

    Owning segment sets no sourceItem/targetItem at all (unlike _make_branching_tee_system,
    which references the tee via a segment boundary). The only thing pointing at the tee is a
    PipingConnection owned by a second segment in a different system, verifying that a pipe
    reference alone (not just a segment boundary reference) counts as "not isolated".
    """
    tee = piping.PipeTee(nodes=[piping.PipingNode() for _ in range(3)])
    owner_segment = piping.PipingNetworkSegment(items=[tee])
    owner_system = piping.PipingNetworkSystem(segments=[owner_segment])

    pipe = piping.Pipe(targetItem=tee)
    piping_segment = piping.PipingNetworkSegment(connections=[pipe])
    piping_system = piping.PipingNetworkSystem(segments=[piping_segment])

    return owner_system, piping_system, tee


def test_get_isolated_pipe_tees():
    isolated_system, isolated_tee = _make_isolated_tee_system()
    branching_system, branching_tee = _make_branching_tee_system()
    model = PlantModel(pipingNetworkSystems=[isolated_system, branching_system])

    result = get_isolated_pipe_tees(model)

    assert result == [isolated_tee]
    assert branching_tee not in result


def test_get_isolated_pipe_tees_keeps_tee_referenced_only_by_pipe_in_other_segment():
    isolated_system, isolated_tee = _make_isolated_tee_system()
    owner_system, piping_system, pipe_referenced_tee = _make_pipe_referenced_tee_system()
    model = PlantModel(pipingNetworkSystems=[isolated_system, owner_system, piping_system])

    result = get_isolated_pipe_tees(model)

    assert result == [isolated_tee]
    assert pipe_referenced_tee not in result


def test_remove_isolated_pipe_tees():
    isolated_system, isolated_tee = _make_isolated_tee_system()
    branching_system, branching_tee = _make_branching_tee_system()
    model = PlantModel(pipingNetworkSystems=[isolated_system, branching_system])

    removed = remove_isolated_pipe_tees(model)

    assert removed == [isolated_tee]
    # The now-empty segment that solely contained the isolated tee is dropped
    assert isolated_system.segments == []
    # The legitimate tee and its owning/branch segments are untouched
    assert branching_tee in branching_system.segments[0].items
    assert branching_system.segments[1].sourceItem is branching_tee
    # A second call is a no-op
    assert remove_isolated_pipe_tees(model) == []


def test_remove_isolated_pipe_tees_drops_self_referencing_segment():
    isolated_system, isolated_tee = _make_self_referencing_isolated_tee_system()
    model = PlantModel(pipingNetworkSystems=[isolated_system])

    removed = remove_isolated_pipe_tees(model)

    assert removed == [isolated_tee]
    # Segment's self-referencing sourceItem/targetItem must not strand it
    assert isolated_system.segments == []
