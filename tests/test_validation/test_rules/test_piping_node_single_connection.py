"""pydexpi_piping_node_single_connection: a node is the end of at most one connection end.

Endpoint references are counted, not connection objects, and segments' own end
references are left out -- the boundary between two segments is one node both of
them name.
"""

import warnings

import pytest

from pydexpi.loaders.public import load_xml_file
from pydexpi.pydexpi_classes.plant import piping
from pydexpi.validation.default_validator import validate
from pydexpi.validation.engine import LevelOfRecommendation, RuleScope
from pydexpi.validation.rules.piping_node_single_connection import PipingNodeSingleConnection
from tests.conftest import DATA_DIR

RULE = PipingNodeSingleConnection()
CORPUS = [
    *sorted((DATA_DIR / "dexpi_training_test_cases").glob("*.xml")),
    DATA_DIR / "reference_pid.xml",
]


def _connections(model):
    return [
        connection
        for system in model.conceptualModel.pipingNetworkSystems
        for segment in system.segments
        for connection in segment.connections
    ]


def _segment(model, segment_id):
    return next(
        segment
        for system in model.conceptualModel.pipingNetworkSystems
        for segment in system.segments
        if segment.id == segment_id
    )


def test_it_is_a_recommended_model_scoped_convention():
    """Not DEXPI compliance: the UML bounds sourceNode and targetNode references
    separately, and says nothing about one of each."""
    assert RULE.level_of_recommendation is LevelOfRecommendation.RECOMMENDED
    assert RULE.scope is RuleScope.MODEL


def test_the_reference_model_is_clean(loaded_example_dexpi):
    assert RULE.validate(loaded_example_dexpi) == []


def test_two_pipes_on_one_node_are_one_issue_naming_both(loaded_example_dexpi):
    """Pipe1 ends on its nozzle's node; a second pipe is pointed at the same one."""
    first, second = _connections(loaded_example_dexpi)[:2]
    second.targetItem, second.targetNode = first.targetItem, first.targetNode

    (issue,) = RULE.validate(loaded_example_dexpi)

    assert issue.affected_component_ids == [first.targetNode.id, first.id, second.id]
    assert issue.level_of_recommendation is LevelOfRecommendation.RECOMMENDED


def test_one_pipe_using_a_node_at_both_ends_is_an_issue(loaded_example_dexpi):
    """Two endpoint references from one connection: counting connections would
    see one and pass it."""
    pipe = _connections(loaded_example_dexpi)[0]
    # Pipe1 ends on Nozzle1, which can be a source as well as a target.
    pipe.sourceItem, pipe.sourceNode = pipe.targetItem, pipe.targetNode

    (issue,) = RULE.validate(loaded_example_dexpi)

    assert issue.affected_component_ids == [pipe.targetNode.id, pipe.id]
    assert "2 connection endpoints" in issue.short_description
    # Named by display name; the ids are in affected_component_ids.
    assert issue.short_description.startswith(f"Piping Node ({pipe.targetNode.id}) is referenced")
    assert f"Pipe ({pipe.id}) sourceNode, Pipe ({pipe.id}) targetNode" in issue.long_description


def test_segment_ends_are_not_counted(loaded_example_dexpi):
    """At SwingCheckValve1 the upstream run ends and the downstream one starts,
    both naming the valve's outlet, which one pipe leaves from."""
    upstream = _segment(loaded_example_dexpi, "PipingNetworkSegment4")
    downstream = _segment(loaded_example_dexpi, "PipingNetworkSegment5")
    assert upstream.targetNode is downstream.sourceNode is downstream.connections[0].sourceNode

    assert RULE.validate(loaded_example_dexpi) == []


def test_it_runs_in_the_default_validator(loaded_example_dexpi):
    first, second = _connections(loaded_example_dexpi)[:2]
    second.targetItem, second.targetNode = first.targetItem, first.targetNode

    ids = [issue.applied_rule_id for issue in validate(loaded_example_dexpi)]

    assert ids.count(RULE.id) == 1


@pytest.mark.parametrize("path", CORPUS, ids=lambda path: path.stem)
def test_the_corpus_is_clean(path):
    """No file in the corpus puts two pipes on one node, which is what makes
    this a convention the data already keeps rather than one it is asked to."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = load_xml_file(path)

    assert RULE.validate(model) == []


def test_a_node_is_keyed_by_identity(loaded_example_dexpi):
    """Two distinct nodes with equal fields are two ports."""
    pipe = _connections(loaded_example_dexpi)[0]
    twin = piping.PipingNode(id=pipe.targetNode.id)
    other = _connections(loaded_example_dexpi)[1]
    other.targetNode = twin

    assert RULE.validate(loaded_example_dexpi) == []


def test_two_connections_reading_alike_are_told_apart():
    """Two untagged pipes on one node read alike; each is named with its id (#66)."""
    node = piping.PipingNode()
    valve = piping.BallValve(nodes=[node])
    leaving = piping.DirectPipingConnection(sourceItem=valve, sourceNode=node)
    entering = piping.DirectPipingConnection(targetItem=valve, targetNode=node)
    system = piping.PipingNetworkSystem(
        segments=[
            piping.PipingNetworkSegment(items=[valve], connections=[leaving]),
            piping.PipingNetworkSegment(connections=[entering]),
        ]
    )
    from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, PlantModel

    model = EngineeringModel(conceptualModel=PlantModel(pipingNetworkSystems=[system]))

    (issue,) = RULE.validate(model)

    assert (
        f"(Direct Piping Connection {leaving.id} sourceNode, "
        f"Direct Piping Connection {entering.id} targetNode)"
    ) in issue.long_description
