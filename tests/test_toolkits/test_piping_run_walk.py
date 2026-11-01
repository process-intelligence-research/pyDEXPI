"""piping_toolkit.run_items, segment_chain and segment_ends: the items along a line.

A run split at an item is several segments sharing one node object: the trunk ends on the
item's outlet and the continuation starts on that same node, while a tee's branch leaves from
another node. These tests pin that the walk follows the shared node -- on DEXPI's reference
drawing, and on saved runs through two tees -- and that it refuses to
guess where the model does not say.
"""

import warnings

import pytest

from pydexpi.loaders.proteus_serializer import ProteusSerializer
from pydexpi.pydexpi_classes import EngineeringModel, PlantModel
from pydexpi.pydexpi_classes.plant import piping
from pydexpi.toolkits import piping_toolkit as pt
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from tests.fixtures import fixture_handles, load_fixture


def _empty_plant_model() -> EngineeringModel:
    """A plant model with nothing in it: all a walk reads is the conceptual model."""
    return EngineeringModel(conceptualModel=PlantModel())


def _by_id(model, object_id):
    return next(o for o in get_all_instances_in_model(model) if getattr(o, "id", None) == object_id)


def _ids(items) -> list[str]:
    return [item.id for item in items]


# ---------------------------------------------------------------------------
# data/reference_pid.xml
# ---------------------------------------------------------------------------


class TestTheReferenceDrawing:
    """System 47126 is a header with four tees on it and a branch off each.

    ``PipingNetworkSegment9`` runs from a nozzle into tee C1; the run carries on through
    C3, C4, C8 and C9 to an off-page connector, and every tee also starts a branch
    (segments 10, 13, 15, 17, and segment 7 in another system off C3). C1 is wired
    the other way round from the convention -- its run node is node 0 -- which is what
    shows the walk follows the shared node and not an index.
    """

    RUN = (
        "PipeTee2",
        "PipeTee1",
        "PipeTee3",
        "BallValve4",
        "PipeTee4",
        "PipeTee5",
        "FlowOutPipeOffPageConnector1",
    )

    @pytest.fixture()
    def model(self, loaded_example_dexpi):
        return loaded_example_dexpi

    def test_the_header_is_walked_along_the_run_in_flow_order(self, model):
        start = _by_id(model, "PipingNetworkSegment9")

        assert _ids(pt.run_items(model, start)) == list(self.RUN)

    def test_no_branch_item_is_on_the_run(self, model):
        start = _by_id(model, "PipingNetworkSegment9")
        on_run = {id(item) for item in pt.run_items(model, start)}

        for branch_id in (
            "PipingNetworkSegment7",
            "PipingNetworkSegment10",
            "PipingNetworkSegment13",
            "PipingNetworkSegment15",
            "PipingNetworkSegment17",
        ):
            branch = _by_id(model, branch_id)
            assert not any(id(item) in on_run for item in branch.items), branch_id

    def test_the_run_ids_are_what_the_drawing_holds(self, model):
        """Guards RUN itself: the ids are the drawing's, read off the segments' items."""
        owners = ["PipingNetworkSegment9", "PipingNetworkSegment11", "PipingNetworkSegment12"]
        owners += ["PipingNetworkSegment14", "PipingNetworkSegment16", "PipingNetworkSegment18"]
        held = [item.id for owner in owners for item in _by_id(model, owner).items]

        assert held == list(self.RUN)

    def test_an_item_starts_the_walk_at_itself(self, model):
        start = _by_id(model, "PipeTee3")

        assert _ids(pt.run_items(model, start)) == list(self.RUN[2:])

    def test_across_segments_false_stays_in_the_start_segment(self, model):
        start = _by_id(model, "PipingNetworkSegment14")

        assert _ids(pt.run_items(model, start, across_segments=False)) == [
            "BallValve4",
            "PipeTee4",
        ]

    def test_a_run_split_at_valves_is_walked_too(self, model):
        """System 47124: split at a check valve and at a reducer, no tee involved."""
        start = _by_id(model, "PipingNetworkSegment4")

        assert [type(item).__name__ for item in pt.run_items(model, start)] == [
            "ButterflyValve",
            "SwingCheckValve",
            "PipeReducer",
            "BallValve",
        ]

    def test_a_branch_is_walked_from_its_own_start(self, model):
        start = _by_id(model, "PipingNetworkSegment13")

        assert [type(item).__name__ for item in pt.run_items(model, start)] == [
            "BallValve",
            "BlindFlange",
        ]

    def test_list_order_does_not_matter(self, model):
        segment = _by_id(model, "PipingNetworkSegment14")
        expected = _ids(pt.run_items(model, segment))
        segment.items = list(reversed(segment.items))
        segment.connections = list(reversed(segment.connections))

        assert _ids(pt.run_items(model, segment)) == expected

    def test_every_segment_walks(self, model):
        for segment in get_all_instances_in_model(model, piping.PipingNetworkSegment):
            pt.run_items(model, segment)

    def test_the_model_is_left_as_it_is(self, model):
        segment = _by_id(model, "PipingNetworkSegment14")
        before = (list(segment.items), list(segment.connections))

        pt.run_items(model, _by_id(model, "PipingNetworkSegment9"))

        assert all(a is b for a, b in zip(segment.items, before[0], strict=True))
        assert all(a is b for a, b in zip(segment.connections, before[1], strict=True))


# ---------------------------------------------------------------------------
# A saved run: two valves, two tees between them
# ---------------------------------------------------------------------------


#: The saved runs, by (drawn right to left, flow reversed).
_RUNS = {
    (False, False): "piping_run_left_to_right",
    (True, False): "piping_run_right_to_left",
    (False, True): "piping_run_reversed_flow",
    (True, True): "piping_run_right_to_left_reversed_flow",
}


def _segment(model, segment_id) -> piping.PipingNetworkSegment:
    return _by_id(model, segment_id)


def _build_run(*, drawn_right_to_left: bool, reversed_flow: bool) -> dict:
    """``valve A -- tee 1 -- tee 2 -- valve B``, each tee with a branch, and a valve on
    the first branch.

    The pipe is drawn left to right or right to left; with `reversed_flow` the
    flow runs from valve B to valve A, so valve B is upstream and the walk must list
    it first. Saved as ``tests/fixtures/built/piping_run_*``; the ids it names are
    saved beside it.
    """
    name = _RUNS[(drawn_right_to_left, reversed_flow)]
    model = load_fixture(name)
    handles = fixture_handles(name)
    return {
        "model": model,
        "trunk": _segment(model, handles["trunk"]),
        "run": [_by_id(model, item_id) for item_id in handles["run"]],
        "tee_1": handles["tee_1"],
        "tee_2": handles["tee_2"],
        "branch_1": _segment(model, handles["branch_1"]),
        "branch_valve": _by_id(model, handles["branch_valve"]),
    }


@pytest.fixture(
    params=[
        (False, False),
        (True, False),
        (False, True),
        (True, True),
    ],
    ids=["left-to-right", "right-to-left", "reversed-flow", "right-to-left-reversed-flow"],
)
def built(request):
    drawn_right_to_left, reversed_flow = request.param
    return _build_run(drawn_right_to_left=drawn_right_to_left, reversed_flow=reversed_flow)


class TestARunThroughTwoTees:
    def test_the_run_is_three_segments(self, built):
        """Guards the fixture: the shape the walk has to cross is really there."""
        model, trunk = built["model"], built["trunk"]
        middle = _segment(model, built["tee_1"]["continuation_segment"])
        tail = _segment(model, built["tee_2"]["continuation_segment"])
        run = built["run"]

        assert trunk.items == run[:2]
        assert middle.items == [run[2]]
        assert tail.items == [run[3]]
        assert middle.sourceNode is trunk.targetNode
        assert tail.sourceNode is middle.targetNode

    def test_the_walk_follows_the_flow_through_both_tees(self, built):
        items = pt.run_items(built["model"], built["trunk"])

        assert [id(item) for item in items] == [id(item) for item in built["run"]]

    def test_the_branch_is_not_followed(self, built):
        items = pt.run_items(built["model"], built["trunk"])

        assert not any(item is built["branch_valve"] for item in items)

    def test_a_branch_walks_to_its_open_end(self, built):
        items = pt.run_items(built["model"], built["branch_1"])

        assert len(items) == 1
        assert items[0] is built["branch_valve"]

    def test_a_tee_starts_the_walk_at_itself(self, built):
        tee_1 = built["run"][1]

        items = pt.run_items(built["model"], tee_1)

        assert [id(item) for item in items] == [id(item) for item in built["run"][1:]]

    def test_across_segments_false_stops_at_the_first_tee(self, built):
        items = pt.run_items(built["model"], built["trunk"], across_segments=False)

        assert [id(item) for item in items] == [id(item) for item in built["run"][:2]]


class TestAmbiguity:
    @pytest.fixture()
    def run(self):
        return _build_run(drawn_right_to_left=False, reversed_flow=False)

    def _system(self, run):
        return run["model"].conceptualModel.pipingNetworkSystems[0]

    def test_two_segments_on_the_run_node_raise(self, run):
        tee_1 = run["run"][1]
        run_node = run["trunk"].targetNode
        self._system(run).segments.append(
            piping.PipingNetworkSegment(
                sourceItem=tee_1,
                sourceNode=run_node,
                connections=[piping.Pipe(sourceItem=tee_1, sourceNode=run_node)],
            )
        )

        with pytest.raises(pt.PipingTraversalException, match="ambiguous"):
            pt.run_items(run["model"], run["trunk"])

    def test_a_segment_leaving_without_a_node_raises(self, run):
        tee_1 = run["run"][1]
        self._system(run).segments.append(
            piping.PipingNetworkSegment(
                sourceItem=tee_1, connections=[piping.Pipe(sourceItem=tee_1)]
            )
        )

        with pytest.raises(pt.PipingTraversalException, match="without naming the node"):
            pt.run_items(run["model"], run["trunk"])

    def test_a_segment_ending_without_a_node_raises(self, run):
        run["trunk"].targetNode = None

        with pytest.raises(pt.PipingTraversalException, match="cannot be told from a branch"):
            pt.run_items(run["model"], run["trunk"])

    def test_without_crossing_segments_nothing_is_ambiguous(self, run):
        run["trunk"].targetNode = None

        items = pt.run_items(run["model"], run["trunk"], across_segments=False)

        assert [id(item) for item in items] == [id(item) for item in run["run"][:2]]


def _loop_model() -> tuple[EngineeringModel, piping.PipingNetworkSegment]:
    """Three segments whose ends meet in a ring: a -> b -> back to a."""
    model = _empty_plant_model()
    a = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
    b = piping.GateValve(nodes=[piping.PipingNode(), piping.PipingNode()])
    first = piping.PipingNetworkSegment(
        items=[a], sourceItem=a, sourceNode=a.nodes[0], targetItem=a, targetNode=a.nodes[1]
    )
    pipe_ab = piping.Pipe(sourceItem=a, sourceNode=a.nodes[1], targetItem=b, targetNode=b.nodes[0])
    second = piping.PipingNetworkSegment(
        items=[b],
        connections=[pipe_ab],
        sourceItem=a,
        sourceNode=a.nodes[1],
        targetItem=b,
        targetNode=b.nodes[1],
    )
    pipe_ba = piping.Pipe(sourceItem=b, sourceNode=b.nodes[1], targetItem=a, targetNode=a.nodes[0])
    third = piping.PipingNetworkSegment(
        connections=[pipe_ba],
        sourceItem=b,
        sourceNode=b.nodes[1],
        targetItem=a,
        targetNode=a.nodes[0],
    )
    model.conceptualModel.pipingNetworkSystems.append(
        piping.PipingNetworkSystem(segments=[first, second, third])
    )
    return model, first


def test_a_cycle_raises():
    model, first = _loop_model()

    with pytest.raises(pt.PipingTraversalException, match="cycle"):
        pt.run_items(model, first)


# ---------------------------------------------------------------------------
# A segment leaving the end item from another node
# ---------------------------------------------------------------------------


def _split_at(item: piping.PipingNetworkSegmentItem, *, leave_on: int):
    """A segment ending on ``item``'s node 1, and one leaving it from node ``leave_on``."""
    model = _empty_plant_model()
    after = piping.GateValve(nodes=[piping.PipingNode(), piping.PipingNode()])
    first = piping.PipingNetworkSegment(
        items=[item],
        sourceItem=item,
        sourceNode=item.nodes[0],
        targetItem=item,
        targetNode=item.nodes[1],
    )
    second = piping.PipingNetworkSegment(
        items=[after],
        connections=[
            piping.Pipe(
                sourceItem=item,
                sourceNode=item.nodes[leave_on],
                targetItem=after,
                targetNode=after.nodes[0],
            )
        ],
        sourceItem=item,
        sourceNode=item.nodes[leave_on],
        targetItem=after,
        targetNode=after.nodes[1],
    )
    model.conceptualModel.pipingNetworkSystems.append(
        piping.PipingNetworkSystem(segments=[first, second])
    )
    return model, first


class TestALineIsNotCutShort:
    def test_a_lone_segment_on_its_own_item_is_not_its_own_continuation(self):
        """A segment from one node of its only item to the other leaves that item itself."""
        model = _empty_plant_model()
        valve = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
        lone = piping.PipingNetworkSegment(
            items=[valve],
            sourceItem=valve,
            sourceNode=valve.nodes[0],
            targetItem=valve,
            targetNode=valve.nodes[1],
        )
        model.conceptualModel.pipingNetworkSystems.append(
            piping.PipingNetworkSystem(segments=[lone])
        )

        assert pt.run_items(model, lone) == [valve]

    def test_on_the_shared_node_the_walk_carries_on(self):
        valve = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
        model, first = _split_at(valve, leave_on=1)

        assert [type(item).__name__ for item in pt.run_items(model, first)] == [
            "BallValve",
            "GateValve",
        ]

    def test_a_two_node_item_left_from_its_other_node_raises(self):
        """A valve is no branch point: the line goes on, so stopping would cut it short."""
        valve = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
        model, first = _split_at(valve, leave_on=0)

        with pytest.raises(pt.PipingTraversalException, match="rather than cut short"):
            pt.run_items(model, first)

    def test_without_crossing_segments_the_two_node_item_ends_the_walk(self):
        valve = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
        model, first = _split_at(valve, leave_on=0)

        assert pt.run_items(model, first, across_segments=False) == [valve]

    def test_a_branch_off_a_tee_ends_the_run_at_the_tee(self):
        """A tee is a branch point: a segment from its third node is a branch, not the run."""
        tee = piping.PipeTee(nodes=[piping.PipingNode(), piping.PipingNode(), piping.PipingNode()])
        model, first = _split_at(tee, leave_on=2)

        assert pt.run_items(model, first) == [tee]

    def test_a_branch_joining_a_tee_ends_at_the_tee(self):
        """A branch ending on a tee's branch node stops there; the header goes on without it."""
        model = _empty_plant_model()
        tee = piping.PipeTee(nodes=[piping.PipingNode(), piping.PipingNode(), piping.PipingNode()])
        upstream = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
        downstream = piping.GateValve(nodes=[piping.PipingNode(), piping.PipingNode()])
        joining = piping.CheckValve(nodes=[piping.PipingNode(), piping.PipingNode()])
        header_in = piping.PipingNetworkSegment(
            items=[upstream, tee],
            connections=[
                piping.Pipe(
                    sourceItem=upstream,
                    sourceNode=upstream.nodes[1],
                    targetItem=tee,
                    targetNode=tee.nodes[0],
                )
            ],
            sourceItem=upstream,
            sourceNode=upstream.nodes[0],
            targetItem=tee,
            targetNode=tee.nodes[1],
        )
        header_out = piping.PipingNetworkSegment(
            items=[downstream],
            connections=[
                piping.Pipe(
                    sourceItem=tee,
                    sourceNode=tee.nodes[1],
                    targetItem=downstream,
                    targetNode=downstream.nodes[0],
                )
            ],
            sourceItem=tee,
            sourceNode=tee.nodes[1],
            targetItem=downstream,
            targetNode=downstream.nodes[1],
        )
        branch = piping.PipingNetworkSegment(
            items=[joining],
            connections=[
                piping.Pipe(
                    sourceItem=joining,
                    sourceNode=joining.nodes[1],
                    targetItem=tee,
                    targetNode=tee.nodes[2],
                )
            ],
            sourceItem=joining,
            sourceNode=joining.nodes[0],
            targetItem=tee,
            targetNode=tee.nodes[2],
        )
        model.conceptualModel.pipingNetworkSystems.append(
            piping.PipingNetworkSystem(segments=[header_in, header_out, branch])
        )

        assert pt.run_items(model, branch) == [joining]
        assert pt.run_items(model, header_in) == [upstream, tee, downstream]


@pytest.fixture(scope="module")
def c03v04(training_test_cases_dir) -> EngineeringModel:
    """The training case, loaded once; the tests here only read it."""
    serializer = ProteusSerializer()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return serializer.load_from_bytes(
            (training_test_cases_dir / "C03V04-VER.EX02.xml").read_bytes()
        )


class TestTrainingCaseC03V04:
    """``PipeReducer-1`` is drawn flipped: ``FlowIn="2"`` and no ``FlowOut``.

    The Proteus loader's outflow fallback takes ``nodes[1]``, which is the reducer's inflow
    node, as ``PipingNetworkSegment-4``'s target node, while ``PipingNetworkSegment-5`` leaves
    the reducer from ``nodes[0]``. The walk used to stop at the reducer without a word
    and drop the off-page connector beyond it.
    """

    LINE = (
        "PipeFitting-1",
        "BlindFlange-1",
        "Flange-1",
        "Flange-2",
        "OperatedValve-1",
        "Flange-3",
        "RestrictionOrifice-1",
        "BallValve-1",
        "PipeReducer-1",
        "FlowOutPipeOffPageConnector-1",
    )

    @pytest.fixture()
    def model(self, c03v04):
        return c03v04

    @pytest.mark.parametrize("segment_id", [f"PipingNetworkSegment-{n}" for n in (1, 2, 3, 4)])
    def test_the_line_through_the_flipped_reducer_is_refused_not_cut_short(self, model, segment_id):
        with pytest.raises(pt.PipingTraversalException, match="PipeReducer-1") as raised:
            pt.run_items(model, _by_id(model, segment_id))

        assert "PipingNetworkSegment-5" in str(raised.value)

    def test_the_segments_before_the_reducer_walk_on_their_own(self, model):
        items = pt.run_items(model, _by_id(model, "PipingNetworkSegment-4"), across_segments=False)

        assert _ids(items)[-1] == "PipeReducer-1"

    @pytest.mark.xfail(
        strict=True,
        raises=pt.PipingTraversalException,
        reason="the loader gives PipingNetworkSegment-4 the reducer's inflow node",
    )
    def test_the_whole_line_is_walked(self, model):
        assert _ids(pt.run_items(model, _by_id(model, "PipingNetworkSegment-1"))) == list(self.LINE)


class TestRefusals:
    def test_a_segment_outside_the_model_raises(self, loaded_example_dexpi):
        with pytest.raises(ValueError, match="not a segment of the model"):
            pt.run_items(loaded_example_dexpi, piping.PipingNetworkSegment())

    def test_an_item_outside_every_segment_raises(self, loaded_example_dexpi):
        with pytest.raises(ValueError, match="not an item of any segment"):
            pt.run_items(loaded_example_dexpi, piping.BallValve())

    @pytest.mark.parametrize("kind", ["nozzle", "pipe"])
    def test_another_kind_of_object_raises(self, loaded_example_dexpi, kind):
        """A nozzle ends a line but is not a segment item, so it cannot start a walk."""
        segment = _by_id(loaded_example_dexpi, "PipingNetworkSegment9")
        start = segment.sourceItem if kind == "nozzle" else segment.connections[0]

        with pytest.raises(TypeError, match="start must be"):
            pt.run_items(loaded_example_dexpi, start)

    def test_a_segment_that_is_not_one_chain_raises(self, loaded_example_dexpi):
        segment = _by_id(loaded_example_dexpi, "PipingNetworkSegment14")
        segment.items.append(segment.items[0])

        with pytest.raises(pt.DexpiCorruptPipingSegmentException, match="twice"):
            pt.run_items(loaded_example_dexpi, segment)


class TestSegmentChain:
    def test_items_and_connections_alternate_in_flow_order(self, loaded_example_dexpi):
        segment = _by_id(loaded_example_dexpi, "PipingNetworkSegment14")
        chain = pt.segment_chain(segment)

        assert [type(element).__name__ for element in chain] == [
            "Pipe",
            "BallValve",
            "Pipe",
            "PipeTee",
        ]
        assert chain[0].sourceItem is segment.sourceItem
        assert chain[-1] is segment.targetItem

    def test_an_empty_segment_has_an_empty_chain(self):
        assert pt.segment_chain(piping.PipingNetworkSegment()) == []

    def test_a_branching_segment_raises(self):
        a = piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])
        segment = piping.PipingNetworkSegment(
            items=[a], connections=[piping.Pipe(sourceItem=a), piping.Pipe(sourceItem=a)]
        )

        with pytest.raises(pt.DexpiCorruptPipingSegmentException, match="branches"):
            pt.segment_chain(segment)


class TestSegmentEnds:
    """Where a segment starts and ends, without needing one linear run."""

    @staticmethod
    def _valve():
        return piping.BallValve(nodes=[piping.PipingNode(), piping.PipingNode()])

    def test_a_run_has_the_ends_its_chain_has(self, loaded_example_dexpi):
        segment = _by_id(loaded_example_dexpi, "PipingNetworkSegment14")
        chain = pt.segment_chain(segment)

        starts, ends = pt.segment_ends(segment)

        assert starts == [chain[0]] and ends == [chain[-1]]

    def test_list_order_is_never_consulted(self, loaded_example_dexpi):
        segment = _by_id(loaded_example_dexpi, "PipingNetworkSegment14")
        before = pt.segment_ends(segment)
        segment.items.reverse()
        segment.connections.reverse()

        assert pt.segment_ends(segment) == before

    def test_a_fork_has_two_ends_and_a_join_two_starts(self):
        a, b, c = self._valve(), self._valve(), self._valve()
        fork = piping.PipingNetworkSegment(
            items=[a, b, c],
            connections=[
                piping.Pipe(sourceItem=a, targetItem=b),
                piping.Pipe(sourceItem=a, targetItem=c),
            ],
        )
        join = piping.PipingNetworkSegment(
            items=[a, b, c],
            connections=[
                piping.Pipe(sourceItem=a, targetItem=c),
                piping.Pipe(sourceItem=b, targetItem=c),
            ],
        )

        assert pt.segment_ends(fork) == pt.SegmentEnds(starts=[a], ends=[b, c])
        assert pt.segment_ends(join) == pt.SegmentEnds(starts=[a, b], ends=[c])

    def test_a_connection_to_outside_or_nowhere_is_an_end(self):
        a, outside = self._valve(), self._valve()
        open_start = piping.Pipe(targetItem=a)
        to_outside = piping.Pipe(sourceItem=a, targetItem=outside)
        segment = piping.PipingNetworkSegment(items=[a], connections=[open_start, to_outside])

        starts, ends = pt.segment_ends(segment)

        assert starts == [open_start] and ends == [to_outside]

    def test_a_closed_loop_and_an_empty_segment_have_none(self):
        a, b = self._valve(), self._valve()
        loop = piping.PipingNetworkSegment(
            items=[a, b],
            connections=[
                piping.Pipe(sourceItem=a, targetItem=b),
                piping.Pipe(sourceItem=b, targetItem=a),
            ],
        )

        assert pt.segment_ends(loop) == pt.SegmentEnds(starts=[], ends=[])
        assert pt.segment_ends(piping.PipingNetworkSegment()) == pt.SegmentEnds(starts=[], ends=[])
