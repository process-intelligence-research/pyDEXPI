"""pydexpi_tee_nodes_connected: a tee whose branch is gone is reported.

A node counts as connected when a connection or a segment end names it, the
answer ``piping_toolkit.node_holders`` gives; a node's own drawing does not count.
"""

import pytest
from typer.testing import CliRunner

from pydexpi.loaders.public import load_xml_file
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.plant import piping
from pydexpi.validation.default_validator import validate
from pydexpi.validation.engine import LevelOfRecommendation, RuleScope
from pydexpi.validation.rules.tee_nodes_connected import TeeNodesConnected
from tests.conftest import DATA_DIR
from tests.fixtures import load_fixture

RULE = TeeNodesConnected()
#: Every drawn or undrawn DEXPI file with a tee: none has a free tee node.
CORPUS = [
    *sorted((DATA_DIR / "dexpi_training_test_cases").glob("*.xml")),
    DATA_DIR / "reference_pid.xml",
    DATA_DIR / "dexpi_2_0_1" / "reference_pid.xml",
]


def _dead_tee():
    """Tee C8 (PipeTee4) of the reference P&ID with its branch, segment S7, removed: the saved
    document ``reference_pid_dead_tee`` (from ``data/reference_pid.json``).
    """
    return load_fixture("reference_pid_dead_tee")


def _issues(model):
    return [issue for issue in validate(model) if issue.applied_rule_id == RULE.id]


def test_the_rule_is_recommended_and_model_scoped():
    assert RULE.level_of_recommendation is LevelOfRecommendation.RECOMMENDED
    assert RULE.scope is RuleScope.MODEL


@pytest.mark.parametrize("path", CORPUS, ids=lambda path: str(path.relative_to(DATA_DIR)))
def test_no_corpus_tee_has_a_free_node(path):
    assert RULE.validate(load_xml_file(path)) == []


def test_a_deleted_branch_leaves_the_tee_reported():
    model = _dead_tee()

    issues = _issues(model)

    assert [issue.affected_component_ids for issue in issues] == [["PipeTee4", "PipingNode41"]]
    assert "remove the tee and rejoin its run" in issues[0].long_description


def test_a_node_held_by_a_segment_end_alone_is_connected():
    """A run ending on the node holds it, though no pipe does: a segment boundary."""
    tee = piping.PipeTee(nodes=[piping.PipingNode(), piping.PipingNode(), piping.PipingNode()])
    pipes = [
        piping.Pipe(targetItem=tee, targetNode=tee.nodes[0]),
        piping.Pipe(sourceItem=tee, sourceNode=tee.nodes[1]),
    ]
    from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, PlantModel

    segment = piping.PipingNetworkSegment(
        items=[tee], connections=pipes, targetItem=tee, targetNode=tee.nodes[2]
    )
    model = EngineeringModel(
        conceptualModel=PlantModel(
            pipingNetworkSystems=[piping.PipingNetworkSystem(segments=[segment])]
        )
    )

    assert RULE.validate(model) == []
    segment.targetNode = None
    assert [i.affected_component_ids for i in RULE.validate(model)] == [[tee.id, tee.nodes[2].id]]


def test_pydexpi_validate_fails_on_recommended(tmp_path):
    from pydexpi.cli import app

    DexpiXmlSerializer().save(_dead_tee(), tmp_path, "dead_tee")
    path = str(tmp_path / "dead_tee.xml")
    runner = CliRunner()

    failing = runner.invoke(app, ["validate", path, "--fail-on", "recommended"])
    passing = runner.invoke(app, ["validate", path, "--fail-on", "mandatory"])

    assert failing.exit_code == 1, failing.output
    assert RULE.id in failing.output
    assert passing.exit_code == 0, passing.output
