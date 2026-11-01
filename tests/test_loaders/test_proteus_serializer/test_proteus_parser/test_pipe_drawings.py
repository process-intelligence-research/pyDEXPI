"""Every Proteus CenterLine is its pipe's own drawing, bound to that pipe's end nodes.

Proteus writes one ``<CenterLine>`` per pipe. The import used to group every line under
its *segment* and bind the ends from the segment's outer ``<Connection>``, so pipes had no
drawing of their own and a line could run on through the valve after it. It now builds the
native DEXPI layout, ``RG(segment) -> RG(pipe) -> Static -> ConnectorLine``, with each line's
source and target the drawn positions of its pipe's ``sourceNode`` and ``targetNode``.
"""

import itertools
import math
import warnings

import pytest

from pydexpi.loaders.proteus_serializer import ProteusSerializer
from pydexpi.loaders.proteus_serializer.proteus_parser.parser_modules import (
    PipingNetworkSegmentParser,
)
from pydexpi.pydexpi_classes.core.diagram import (
    ConnectorLine,
    Point,
    RepresentationGroup,
    Static,
)
from pydexpi.pydexpi_classes.plant import piping
from pydexpi.pydexpi_classes.plant.diagram import PipingNodePosition
from pydexpi.toolkits.diagram_toolkit import PIPE_LINE_STROKE
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

DRAWN_CASES = ["C01V04-VER.EX01.xml", "C02V03-VER.EX02.xml", "C03V04-VER.EX02.xml"]


def _load(directory, filename):
    serializer = ProteusSerializer()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return serializer.load_from_bytes((directory / filename).read_bytes())


def _lines(group):
    return [
        element
        for child in group.groups
        if isinstance(child, Static)
        for element in child.elements
        if isinstance(element, ConnectorLine)
    ]


def _segments(model):
    return [s for system in model.conceptualModel.pipingNetworkSystems for s in system.segments]


def _on_segment(point, a, b, tolerance=1e-9):
    """Whether `point` lies on the straight piece from `a` to `b`."""
    cross = (b.x - a.x) * (point.y - a.y) - (b.y - a.y) * (point.x - a.x)
    if abs(cross) > tolerance:
        return False
    within_x = min(a.x, b.x) - tolerance <= point.x <= max(a.x, b.x) + tolerance
    within_y = min(a.y, b.y) - tolerance <= point.y <= max(a.y, b.y) + tolerance
    return within_x and within_y


@pytest.mark.parametrize("filename", DRAWN_CASES)
def test_every_centerline_is_drawn_by_its_own_pipe(training_test_cases_dir, filename):
    model = _load(training_test_cases_dir, filename)
    groups = [
        g for g in get_all_instances_in_model(model.diagram) if isinstance(g, RepresentationGroup)
    ]

    segment_lines = [
        g for g in groups if isinstance(g.represents, piping.PipingNetworkSegment) and _lines(g)
    ]
    assert segment_lines == [], "no segment group holds a line of its own"

    pipes = get_all_instances_in_model(model, dexpi_classes=(piping.Pipe,))
    drawn = [g for g in groups if isinstance(g.represents, piping.Pipe)]
    assert len(drawn) == len(pipes)
    assert len({id(g.represents) for g in drawn}) == len(drawn), "one group per pipe"

    for group in drawn:
        pipe = group.represents
        for line in _lines(group):
            if line.source is not None:
                assert line.source.node is pipe.sourceNode
            if line.target is not None:
                assert line.target.node is pipe.targetNode


#: (file, lines bound at both ends, lines bound at one end). The one-end lines are the
#: corpus's genuine open ends: C01 segments 20 to 23 and C02 segment 4 each have a pipe with
#: no item at one end, so there is no connection point to bind that end to.
BOUND_COUNTS = [
    ("C01V04-VER.EX01.xml", 25, 4),
    ("C02V03-VER.EX02.xml", 6, 1),
    ("C03V04-VER.EX02.xml", 3, 0),
]


@pytest.mark.parametrize(("filename", "both", "one"), BOUND_COUNTS)
def test_centerline_ends_are_bound_wherever_the_pipe_has_a_drawn_node(
    training_test_cases_dir, filename, both, one
):
    """Pins the binding itself: a regression leaving ends unbound changes these counts."""
    model = _load(training_test_cases_dir, filename)
    groups = [
        g for g in get_all_instances_in_model(model.diagram) if isinstance(g, RepresentationGroup)
    ]
    lines = [
        (g.represents, line)
        for g in groups
        if isinstance(g.represents, piping.Pipe)
        for line in _lines(g)
    ]

    fully = [line for _, line in lines if line.source is not None and line.target is not None]
    half = [(pipe, line) for pipe, line in lines if (line.source is None) != (line.target is None)]
    assert len(fully) == both
    assert len(half) == one
    assert all(line.source is not None or line.target is not None for _, line in lines)
    for pipe, line in half:
        # The open end has nothing to bind to, and its coordinates are kept to draw it.
        open_item = pipe.sourceItem if line.source is None else pipe.targetItem
        assert open_item is None
        assert line.innerPoints, "the open end is still drawn from its coordinates"


class _Parser:
    """Just enough of a segment parser for ``_bind_center_line``."""

    pns_id = "PipingNetworkSegment-X"

    def __init__(self):
        self.notes = []

    def register_error(self, message, **_):
        self.notes.append(message)


def _position(x, y):
    node = piping.PipingNode()
    return node, PipingNodePosition(node=node, position=Point(x=x, y=y))


def _bind(points, source=True, target=True):
    source_node, source_position = _position(0.0, 0.0)
    target_node, target_position = _position(10.0, 0.0)
    pipe = piping.Pipe(sourceNode=source_node, targetNode=target_node)
    line = ConnectorLine(
        innerPoints=[Point(x=x, y=y) for x, y in points],
        stroke=PIPE_LINE_STROKE.model_copy(deep=True),
        source=None,
        target=None,
    )
    positions = {}
    if source:
        positions[id(source_node)] = source_position
    if target:
        positions[id(target_node)] = target_position
    parser = _Parser()
    PipingNetworkSegmentParser._bind_center_line(parser, line, pipe, positions)
    return line, source_position, target_position, parser


def test_bind_center_line_trims_the_repeated_ends_of_a_forward_line():
    line, source, target, parser = _bind([(0, 0), (5, 3), (10, 0)])

    assert line.source is source and line.target is target
    assert [(p.x, p.y) for p in line.innerPoints] == [(5, 3)]
    assert parser.notes == []


def test_bind_center_line_turns_round_coordinates_listed_from_the_target():
    """A segment the reference pass reversed lists its CenterLine target first."""
    line, source, target, _ = _bind([(10, 0), (8, 3), (2, 3), (0, 0)])

    assert line.source is source and line.target is target
    assert [(p.x, p.y) for p in line.innerPoints] == [(2, 3), (8, 3)]


def test_bind_center_line_keeps_the_coordinates_of_an_open_end():
    line, source, _, parser = _bind([(0, 0), (5, 3), (10, 0)], target=False)

    assert line.source is source and line.target is None
    assert [(p.x, p.y) for p in line.innerPoints] == [(5, 3), (10, 0)]
    assert len(parser.notes) == 1


@pytest.mark.parametrize("filename", DRAWN_CASES)
def test_no_pipe_line_runs_through_another_item_of_its_segment(training_test_cases_dir, filename):
    """The old defect: a line bound to its segment's far end crossed the valves between."""
    model = _load(training_test_cases_dir, filename)
    positions = {
        id(p.node): p.position
        for p in get_all_instances_in_model(model.diagram)
        if isinstance(p, PipingNodePosition) and p.node is not None
    }
    groups = [
        g for g in get_all_instances_in_model(model.diagram) if isinstance(g, RepresentationGroup)
    ]
    pipe_lines = {
        id(g.represents): _lines(g) for g in groups if isinstance(g.represents, piping.Pipe)
    }

    for segment in _segments(model):
        for pipe in (c for c in segment.connections if isinstance(c, piping.Pipe)):
            own_items = {id(pipe.sourceItem), id(pipe.targetItem)}
            foreign = [
                positions[id(node)]
                for item in segment.items
                if id(item) not in own_items
                for node in item.nodes
                if id(node) in positions
            ]
            for line in pipe_lines.get(id(pipe), []):
                polyline = [
                    *([line.source.position] if line.source is not None else []),
                    *line.innerPoints,
                    *([line.target.position] if line.target is not None else []),
                ]
                for point in foreign:
                    crosses = any(
                        _on_segment(point, a, b)
                        and not (math.isclose(point.x, a.x) and math.isclose(point.y, a.y))
                        and not (math.isclose(point.x, b.x) and math.isclose(point.y, b.y))
                        for a, b in itertools.pairwise(polyline)
                    )
                    assert not crosses, f"{segment.id}: pipe line crosses a node of another item"


def test_segment_7_of_c02_draws_its_pipe_to_the_valve_only(training_test_cases_dir):
    """BlindFlange-1 -> Pipe -> OperatedValve-2 -> DirectPipingConnection -> BlindFlange-2:
    one line, from BlindFlange-1-Node-2 to OperatedValve-2-Node-1, none for the direct
    connection."""
    model = _load(training_test_cases_dir, "C02V03-VER.EX02.xml")
    [segment] = [s for s in _segments(model) if s.id == "PipingNetworkSegment-7"]
    groups = [
        g for g in get_all_instances_in_model(model.diagram) if isinstance(g, RepresentationGroup)
    ]
    [pipe] = [c for c in segment.connections if isinstance(c, piping.Pipe)]
    [direct] = [c for c in segment.connections if isinstance(c, piping.DirectPipingConnection)]

    [pipe_group] = [g for g in groups if g.represents is pipe]
    [line] = _lines(pipe_group)
    assert line.source.node.id == "BlindFlange-1-Node-2"
    assert line.target.node.id == "OperatedValve-2-Node-1"
    assert line.innerPoints == [], "the coordinates only repeated the two ends"
    assert not any(g.represents is direct for g in groups)
