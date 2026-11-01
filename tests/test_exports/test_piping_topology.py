"""Segment boundaries and connection edges retain topology without inventing order."""

import json

import pytest

from pydexpi.exports.dataframe_export import get_line_dataframe, get_piping_connection_dataframe
from pydexpi.hashing import model_digest
from pydexpi.pydexpi_classes import (
    EngineeringModel,
    FlowOutPipeOffPageConnector,
    Pipe,
    PipeTee,
    PipingNetworkSegment,
    PipingNetworkSystem,
    PlantModel,
)


@pytest.mark.parametrize(
    "edges",
    [
        [(0, 1), (0, 2)],  # branch
        [(0, 1), (1, 0)],  # cycle
        [(0, 1), (0, 1)],  # parallel
        [(0, None)],  # open end
    ],
)
def test_actual_edges_are_preserved(edges):
    items = [PipeTee(id="a"), PipeTee(id="b"), FlowOutPipeOffPageConnector(id="c")]
    pipes = [
        Pipe(id=f"pipe-{i}", sourceItem=items[s], targetItem=items[t] if t is not None else None)
        for i, (s, t) in enumerate(edges)
    ]
    segment = PipingNetworkSegment(
        id="segment", items=items, connections=pipes, sourceItem=items[0], targetItem=items[2]
    )
    system = PipingNetworkSystem(id="system", segments=[segment], lineNumber="line")
    model = EngineeringModel(conceptualModel=PlantModel(pipingNetworkSystems=[system]))
    rows = json.loads(get_piping_connection_dataframe(model).to_json(orient="records"))
    assert len(rows) == len(pipes)
    for row, pipe in zip(rows, pipes, strict=True):
        assert row["id"] == pipe.id
        assert row["segment_id"] == segment.id
        assert row["source_item_id"] == pipe.sourceItem.id
        assert row["target_item_id"] == (
            pipe.targetItem.id if pipe.targetItem is not None else None
        )
    line = get_line_dataframe(model).iloc[0]
    assert line["piping_system_id"] == "system"
    assert line["source_item_id"] == "a"
    assert line["target_item_id"] == "c"
    assert line["source_node_status"] == "missing"


def test_reference_endpoints_and_export_does_not_mutate(loaded_example_dexpi):
    from pydexpi.pydexpi_classes import PipingNode
    from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

    objects = {obj.id: obj for obj in get_all_instances_in_model(loaded_example_dexpi)}
    before = model_digest(loaded_example_dexpi)
    for language in ("en", "de"):
        for row in json.loads(
            get_line_dataframe(loaded_example_dexpi, language=language).to_json(orient="records")
        ):
            segment = objects[row["id"]]
            assert row["source_item_id"] == getattr(segment.sourceItem, "id", None)
            assert row["target_item_id"] == getattr(segment.targetItem, "id", None)
    assert model_digest(loaded_example_dexpi) == before
    detached = PipeTee(id="detached", nodes=[PipingNode(id="detached-node")])
    segment.sourceItem = detached
    segment.sourceNode = detached.nodes[0]
    rows = get_line_dataframe(loaded_example_dexpi).set_index("id")
    assert rows.loc[segment.id, "source_item_status"] == "outside_model"
    assert rows.loc[segment.id, "source_item_id"] == "detached"
