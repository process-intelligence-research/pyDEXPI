"""How much of one drawing survives each of its two source formats.

``data/dexpi_training_test_cases/C01V04-VER.EX01.xml`` (Proteus 4.1.1) and ``data/reference_pid.xml``
(DEXPI 2.0) are the *same* P&ID. That makes them a natural control pair: any
difference between the models they load into is attributable to the format and
the importer, not to the drawing.

**They now agree completely**, and that is the point of this file. The
Proteus import used to carry 163 reference edges against DEXPI 2.0's 234 and left
every segment endpoint unset, because the parser read ``FromNode``/``ToNode``
and discarded both indices. It resolves them now, so the two formats land on the
same 234 edges and the same 21-of-23 endpoints.

The numbers stay pinned rather than being replaced by a bare
``proteus == dexpi2``. Equality alone would still hold if both sides silently
collapsed to zero; the counts are what make a regression in *either* importer
visible as a number that moved.

No ``xfail`` here on purpose. An xfail asserts something *should* pass and
currently does not -- and nothing in this file is waiting on a fix any more.
"""

from __future__ import annotations

import pytest

from pydexpi.loaders.public import get_graph, load_xml_file
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel
from tests.test_roundtrip.conftest import PROTEUS_EXAMPLE_XML, REFERENCE_PID_XML

GRAPH_LEVELS = ["complete", "process", "conceptual"]

#: ``reference``-labelled edges in the ``complete`` graph, per source format.
#: Equal now. The 71-edge gap that used to sit here was entirely piping
#: source/target node references: all 42 ``PipingNetworkSegment -> PipingNode``
#: edges plus 29 of the 54 ``Pipe -> PipingNode`` edges.
EXPECTED_REFERENCE_EDGES = {"proteus": 234, "dexpi2": 234}

#: Segments whose ``sourceNode``/``targetNode`` resolve, of the 23 in the drawing.
#: Two segments terminate on an item that declares no nodes, in both formats.
EXPECTED_ENDPOINT_COUNTS = (21, 21)


@pytest.fixture(scope="module")
def from_proteus() -> EngineeringModel:
    """The reference drawing as imported from Proteus."""
    return load_xml_file(PROTEUS_EXAMPLE_XML)


@pytest.fixture(scope="module")
def from_dexpi2() -> EngineeringModel:
    """The reference drawing as loaded from DEXPI 2.0 XML."""
    return load_xml_file(REFERENCE_PID_XML)


@pytest.mark.parametrize("level", GRAPH_LEVELS)
def test_both_sources_yield_the_same_nodes(
    from_proteus: EngineeringModel, from_dexpi2: EngineeringModel, level: str
):
    """The two source formats recover the same objects at every graph level.

    Objects were never the gap -- this held even while the reference counts
    below disagreed, which is what localised that gap to references alone.
    """
    proteus_graph = get_graph(from_proteus, graph_level=level)
    dexpi2_graph = get_graph(from_dexpi2, graph_level=level)

    assert proteus_graph.number_of_nodes() == dexpi2_graph.number_of_nodes()


def test_both_sources_yield_the_same_piping_references(
    from_proteus: EngineeringModel, from_dexpi2: EngineeringModel
):
    """Both imports carry the same piping references, at a pinned count.

    Pinning the number as well as the equality
    is deliberate: two importers that both lost everything would still be equal.
    """
    counts = {}
    for name, model in (("proteus", from_proteus), ("dexpi2", from_dexpi2)):
        graph = get_graph(model, graph_level="complete")
        counts[name] = sum(
            1 for _, _, data in graph.edges(data=True) if data.get("label") == "reference"
        )

    assert counts == EXPECTED_REFERENCE_EDGES


def test_both_sources_set_the_same_segment_endpoints(
    from_proteus: EngineeringModel, from_dexpi2: EngineeringModel
):
    """Both imports resolve the same segment endpoints, to the same count.

    Asserted on the model rather than on the exported graph so that a regression
    is attributed to the importer, where it would belong, rather than to
    ``graph_loader``. Each format sets 21 of the drawing's 23 segments.
    """

    def endpoint_counts(model: EngineeringModel) -> tuple[int, int]:
        segments = [
            segment
            for system in model.conceptualModel.pipingNetworkSystems
            for segment in system.segments
        ]
        set_source = sum(1 for segment in segments if segment.sourceNode is not None)
        set_target = sum(1 for segment in segments if segment.targetNode is not None)
        return set_source, set_target

    assert endpoint_counts(from_proteus) == EXPECTED_ENDPOINT_COUNTS
    assert endpoint_counts(from_dexpi2) == EXPECTED_ENDPOINT_COUNTS
