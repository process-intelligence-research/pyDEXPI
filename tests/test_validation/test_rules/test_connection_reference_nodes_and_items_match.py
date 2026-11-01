"""Tests for ConnectionReferenceNodesAndItemsMatch rule."""

from pydexpi.pydexpi_classes.plant import piping
from pydexpi.validation.engine import LevelOfRecommendation
from pydexpi.validation.rules import ConnectionReferenceNodesAndItemsMatch


class TestConnectionReferenceNodesAndItemsMatch:
    """Tests for ConnectionReferenceNodesAndItemsMatch rule."""

    def test_valid_connection_with_nodes_in_items(self):
        """Valid connection with nodes in items passes validation."""
        # Create items with nodes
        node1 = piping.PipingNode()
        node2 = piping.PipingNode()
        valve1 = piping.BallValve(nodes=[node1, piping.PipingNode()])
        valve2 = piping.BallValve(nodes=[node2, piping.PipingNode()])

        # Create connection with valid node references
        connection = piping.Pipe(
            sourceItem=valve1, sourceNode=node1, targetItem=valve2, targetNode=node2
        )

        rule = ConnectionReferenceNodesAndItemsMatch()
        issues = rule.validate(connection)

        assert len(issues) == 0

    def test_connection_with_source_node_but_no_source_item(self):
        """Connection with sourceNode but no sourceItem fails validation."""
        node = piping.PipingNode()
        connection = piping.Pipe(sourceNode=node, sourceItem=None)

        rule = ConnectionReferenceNodesAndItemsMatch()
        issues = rule.validate(connection)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.MANDATORY
        assert "sourceNode" in issues[0].long_description
        assert "no sourceItem" in issues[0].long_description
        assert issues[0].short_description == "Pipe has sourceNode but no sourceItem"
        assert connection.id not in issues[0].long_description
        assert issues[0].affected_component_ids == [connection.id]
        # The node is not in affected_component_ids and has no tag, so its id stays in the text.
        assert f"sourceNode Piping Node {node.id} but" in issues[0].long_description

    def test_connection_with_target_node_but_no_target_item(self):
        """Connection with targetNode but no targetItem fails validation."""
        node = piping.PipingNode()
        connection = piping.Pipe(targetNode=node, targetItem=None)

        rule = ConnectionReferenceNodesAndItemsMatch()
        issues = rule.validate(connection)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.MANDATORY
        assert "targetNode" in issues[0].long_description
        assert "no targetItem" in issues[0].long_description

    def test_connection_with_source_node_not_in_source_item(self):
        """Connection with sourceNode not in sourceItem fails validation."""
        node_not_in_item = piping.PipingNode()
        valve = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
        connection = piping.Pipe(sourceItem=valve, sourceNode=node_not_in_item)

        rule = ConnectionReferenceNodesAndItemsMatch()
        issues = rule.validate(connection)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.MANDATORY
        assert "sourceNode" in issues[0].long_description
        assert "not in sourceItem" in issues[0].long_description

    def test_connection_with_target_node_not_in_target_item(self):
        """Connection with targetNode not in targetItem fails validation."""
        node_not_in_item = piping.PipingNode()
        valve = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
        connection = piping.Pipe(targetItem=valve, targetNode=node_not_in_item)

        rule = ConnectionReferenceNodesAndItemsMatch()
        issues = rule.validate(connection)

        assert len(issues) == 1
        assert issues[0].level_of_recommendation == LevelOfRecommendation.MANDATORY
        assert "targetNode" in issues[0].long_description
        assert "not in targetItem" in issues[0].long_description

    def test_connection_with_multiple_issues(self):
        """Connection with multiple node/item mismatches reports all issues."""
        node1 = piping.PipingNode()
        node2 = piping.PipingNode()
        connection = piping.Pipe(
            sourceNode=node1, sourceItem=None, targetNode=node2, targetItem=None
        )

        rule = ConnectionReferenceNodesAndItemsMatch()
        issues = rule.validate(connection)

        assert len(issues) == 2
        assert all(
            issue.level_of_recommendation == LevelOfRecommendation.MANDATORY for issue in issues
        )
