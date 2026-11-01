"""Companion relations: objects drawn as one assembly, stored in separate groups.

The invariant under test is **co-location**. In the reference drawing a valve and
its actuator carry identical ShapeUsage.position, with no offset; that is the
model's own claim, and either member resolves to the same assembly.
"""

import pytest

from pydexpi.pydexpi_classes import (
    ActuatingSystem,
    ControlledActuator,
    OperatedValveReference,
)
from pydexpi.pydexpi_classes.core import diagram
from pydexpi.toolkits import companions
from pydexpi.toolkits.diagram_toolkit import get_representation_group_of_object


def _find(model, target_id):
    for system in model.conceptualModel.pipingNetworkSystems:
        for segment in system.segments:
            for item in segment.items:
                if item.id == target_id:
                    return item
    for system in model.conceptualModel.actuatingSystems:
        if system.id == target_id:
            return system
        if system.controlledActuator is not None and system.controlledActuator.id == target_id:
            return system.controlledActuator
    raise AssertionError(f"{target_id!r} not in the reference model")


def _represented_ids(entries):
    return [entry.group.represents.id for entry in entries]


class TestActuatingSystemOnValve:
    def test_a_valve_finds_the_system_mounted_on_it(self, loaded_example_dexpi):
        valve = _find(loaded_example_dexpi, "GlobeValve1")
        assert _represented_ids(companions.get_companion_groups(loaded_example_dexpi, valve)) == [
            "ActuatingSystem1"
        ]

    def test_the_relation_is_symmetric(self, loaded_example_dexpi):
        """Whichever half you address, you get the same assembly."""
        system = _find(loaded_example_dexpi, "ActuatingSystem1")
        assert _represented_ids(companions.get_companion_groups(loaded_example_dexpi, system)) == [
            "GlobeValve1"
        ]

    def test_the_actuator_yields_the_whole_assembly(self, loaded_example_dexpi):
        """A nested member resolves to the assembly, not to half of it.

        ControlledActuator's group sits inside the ActuatingSystem's, which also
        carries the assembly tag label. Returning only the valve would leave out the
        tag; maximal_groups is what keeps the actuator's group from being counted
        twice.
        """
        actuator = _find(loaded_example_dexpi, "ControlledActuator1")
        assert _represented_ids(
            companions.get_companion_groups(loaded_example_dexpi, actuator)
        ) == ["ActuatingSystem1", "GlobeValve1"]

    def test_an_enclosing_group_belongs_with_the_assembly(self, loaded_example_dexpi):
        """The containment hole: a valve's group is nested inside its segment's,
        so the segment's group draws the valve -- and its actuator belongs with it."""
        segment = next(
            segment
            for system in loaded_example_dexpi.conceptualModel.pipingNetworkSystems
            for segment in system.segments
            if any(item.id == "GlobeValve1" for item in segment.items)
        )
        assert _represented_ids(companions.get_companion_groups(loaded_example_dexpi, segment)) == [
            "ActuatingSystem1"
        ]

    def test_the_second_system_yields_the_valve_and_the_first(self, loaded_example_dexpi):
        """Symmetry for N systems on one valve, which a pairwise edge would miss.

        Although DEXPI 2.0 constrains a valve to at most one OperatedValveReference,
        tolerate malformed or imported models containing multiple systems and keep
        companion resolution symmetric."""
        valve = _find(loaded_example_dexpi, "GlobeValve1")
        second = ActuatingSystem(
            controlledActuator=ControlledActuator(),
            operatedValveReference=OperatedValveReference(valve=valve),
        )
        loaded_example_dexpi.conceptualModel.actuatingSystems.append(second)

        found = companions.get_companion_objects(loaded_example_dexpi, second)
        assert [obj.id for obj, _ in found] == [valve.id, "ActuatingSystem1"]

    def test_a_valve_with_no_actuator_has_no_companions(self, loaded_example_dexpi):
        valve = _find(loaded_example_dexpi, "BallValve1")
        assert companions.get_companion_groups(loaded_example_dexpi, valve) == []

    def test_the_relation_name_travels_with_the_group(self, loaded_example_dexpi):
        valve = _find(loaded_example_dexpi, "GlobeValve1")
        entry = companions.get_companion_groups(loaded_example_dexpi, valve)[0]
        assert entry.relation == "actuating_system_on_valve"
        assert entry.counterpart is valve
        assert entry.carried is True

    def test_two_systems_on_one_valve_both_come_back(self, loaded_example_dexpi):
        """Although DEXPI 2.0 constrains a valve to at most one
        OperatedValveReference, tolerate malformed or imported models containing
        multiple systems: every one must come back, not just the first match."""
        valve = _find(loaded_example_dexpi, "GlobeValve1")
        second = ActuatingSystem(
            controlledActuator=ControlledActuator(),
            operatedValveReference=OperatedValveReference(valve=valve),
        )
        loaded_example_dexpi.conceptualModel.actuatingSystems.append(second)
        loaded_example_dexpi.diagram.groups.append(
            diagram.RepresentationGroup(represents=second, groups=[], nodePositions=[])
        )

        found = companions.get_companion_objects(loaded_example_dexpi, valve)
        assert [obj.id for obj, _ in found] == ["ActuatingSystem1", second.id]

    def test_a_system_with_no_valve_is_ignored_not_an_error(self, loaded_example_dexpi):
        system = _find(loaded_example_dexpi, "ActuatingSystem1")
        system.operatedValveReference.valve = None
        assert companions.get_companion_groups(loaded_example_dexpi, system) == []

    def test_a_system_with_no_valve_reference_at_all_is_ignored(self, loaded_example_dexpi):
        system = _find(loaded_example_dexpi, "ActuatingSystem1")
        system.operatedValveReference = None
        assert companions.get_companion_groups(loaded_example_dexpi, system) == []


class TestMaximalGroups:
    def test_a_contained_group_is_dropped(self, loaded_example_dexpi):
        system = _find(loaded_example_dexpi, "ActuatingSystem1")
        outer = get_representation_group_of_object(loaded_example_dexpi, system)
        inner = get_representation_group_of_object(loaded_example_dexpi, system.controlledActuator)
        assert companions.maximal_groups([inner, outer]) == [outer]
        assert companions.maximal_groups([outer, inner]) == [outer]

    def test_siblings_both_survive(self, loaded_example_dexpi):
        system = _find(loaded_example_dexpi, "ActuatingSystem1")
        valve = _find(loaded_example_dexpi, "GlobeValve1")
        groups = [
            get_representation_group_of_object(loaded_example_dexpi, system),
            get_representation_group_of_object(loaded_example_dexpi, valve),
        ]
        assert companions.maximal_groups(groups) == groups

    def test_duplicates_collapse(self, loaded_example_dexpi):
        valve = _find(loaded_example_dexpi, "GlobeValve1")
        group = get_representation_group_of_object(loaded_example_dexpi, valve)
        assert companions.maximal_groups([group, group]) == [group]


class TestTraversalRules:
    def test_companions_are_not_transitive(self, loaded_example_dexpi):
        """valve -> system -> valve would cycle, and a growing table would turn the
        answer for one object into one for the whole drawing."""
        valve = _find(loaded_example_dexpi, "GlobeValve1")
        found = companions.get_companion_objects(loaded_example_dexpi, valve)
        assert len(found) == 1
        assert valve.id not in [obj.id for obj, _ in found]

    def test_an_unrelated_object_has_no_companions(self, loaded_example_dexpi):
        equipment = loaded_example_dexpi.conceptualModel.taggedPlantItems[0]
        assert companions.get_companion_groups(loaded_example_dexpi, equipment) == []

    def test_groups_overlap_detects_nesting_both_ways(self, loaded_example_dexpi):
        system = _find(loaded_example_dexpi, "ActuatingSystem1")
        outer = get_representation_group_of_object(loaded_example_dexpi, system)
        inner = get_representation_group_of_object(loaded_example_dexpi, system.controlledActuator)
        assert companions.groups_overlap(outer, inner)
        assert companions.groups_overlap(inner, outer)
        assert companions.groups_overlap(outer, outer)

    def test_groups_overlap_is_false_for_siblings(self, loaded_example_dexpi):
        system = _find(loaded_example_dexpi, "ActuatingSystem1")
        valve = _find(loaded_example_dexpi, "GlobeValve1")
        assert not companions.groups_overlap(
            get_representation_group_of_object(loaded_example_dexpi, system),
            get_representation_group_of_object(loaded_example_dexpi, valve),
        )


def test_the_reference_drawing_starts_co_located(loaded_example_dexpi):
    """The premise. Without it the co-location tests would prove nothing."""
    pairs = colocation_report(loaded_example_dexpi)
    assert pairs, "the fixture must contain at least one mounted assembly"
    assert all(separation == pytest.approx(0.0) for _, separation in pairs)


def colocation_report(model) -> list[tuple[str, float]]:
    """(system id, distance between actuator and valve symbol) for every assembly."""
    report = []
    for system in model.conceptualModel.actuatingSystems:
        reference = system.operatedValveReference
        if reference is None or reference.valve is None or system.controlledActuator is None:
            continue
        actuator = _shape_usage(model, system.controlledActuator)
        valve = _shape_usage(model, reference.valve)
        if actuator is None or valve is None:
            continue
        separation = (
            (actuator.position.x - valve.position.x) ** 2
            + (actuator.position.y - valve.position.y) ** 2
        ) ** 0.5
        report.append((system.id, separation))
    return report


def _shape_usage(model, obj):
    """The object's own symbol, from a Static group only.

    Not any ShapeUsage in the subtree: PipeFlowArrow and friends are Symbol
    subclasses decorating a segment, and would give a position tens of units off.
    """

    def find(node):
        if isinstance(node, diagram.RepresentationGroup):
            for subgroup in node.groups:
                found = find(subgroup)
                if found is not None:
                    return found
        elif type(node) is diagram.Static:
            for element in node.elements:
                if isinstance(element, diagram.ShapeUsage):
                    return element
        return None

    group = get_representation_group_of_object(model, obj)
    return find(group) if group is not None else None


# --- get_move_companions: the whole-document query ---------------------

EXPECTED_MOVE_COMPANIONS = {
    "ActuatingSystem1": ["GlobeValve1"],
    "ActuatingSystem2": ["GlobeValve2"],
    "ActuatingSystem3": ["GlobeValve3"],
    "ControlledActuator1": ["ActuatingSystem1", "GlobeValve1"],
    "ControlledActuator2": ["ActuatingSystem2", "GlobeValve2"],
    "ControlledActuator3": ["ActuatingSystem3", "GlobeValve3"],
    "GlobeValve1": ["ActuatingSystem1"],
    "GlobeValve2": ["ActuatingSystem2"],
    "GlobeValve3": ["ActuatingSystem3"],
    # Containment: a segment or piping system draws the valve inside it, so that
    # valve's actuator belongs with it even though it never names either.
    "PipingNetworkSegment19": ["ActuatingSystem1"],
    "PipingNetworkSegment3": ["ActuatingSystem2"],
    "PipingNetworkSegment23": ["ActuatingSystem3"],
    "PipingNetworkSystem7": ["ActuatingSystem1"],
    "PipingNetworkSystem3": ["ActuatingSystem2"],
    "PipingNetworkSystem11": ["ActuatingSystem3"],
}


class TestGetMoveCompanions:
    def test_the_reference_drawing(self, loaded_example_dexpi):
        """Every assembly, from every object whose group draws a member of it."""
        assert companions.get_move_companions(loaded_example_dexpi) == EXPECTED_MOVE_COMPANIONS

    def test_a_valve_with_no_actuator_is_absent(self, loaded_example_dexpi):
        assert "BallValve1" not in companions.get_move_companions(loaded_example_dexpi)

    def test_two_systems_on_one_valve_resolve_from_every_end(self, loaded_example_dexpi):
        """Symmetry for N systems on one valve, each listed once.

        Although DEXPI 2.0 constrains a valve to at most one OperatedValveReference,
        tolerate malformed or imported models containing multiple systems and keep
        companion resolution symmetric."""
        valve = _find(loaded_example_dexpi, "GlobeValve1")
        first = _find(loaded_example_dexpi, "ActuatingSystem1")
        second = ActuatingSystem(
            controlledActuator=ControlledActuator(),
            operatedValveReference=OperatedValveReference(valve=valve),
        )
        loaded_example_dexpi.conceptualModel.actuatingSystems.append(second)
        loaded_example_dexpi.diagram.groups.append(
            diagram.RepresentationGroup(represents=second, groups=[], nodePositions=[])
        )

        result = companions.get_move_companions(loaded_example_dexpi)

        assert sorted(result[valve.id]) == sorted([first.id, second.id])
        assert sorted(result[first.id]) == sorted([valve.id, second.id])
        assert sorted(result[second.id]) == sorted([valve.id, first.id])
        for ids in result.values():
            assert len(ids) == len(set(ids))


class TestIndexedLookupEquivalence:
    """get_move_companions indexes the object-to-group lookup. That must change
    only how a group is found, never which one."""

    @staticmethod
    def _load(which, loaded_example_dexpi, training_test_cases_dir):
        if which == "reference_pid":
            return loaded_example_dexpi
        import warnings

        from pydexpi.loaders.proteus_serializer import ProteusSerializer

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            # C01V04 draws 62 objects with more than one group, which is where the
            # index's first-group-wins order actually has to match the walk's.
            return ProteusSerializer().load(str(training_test_cases_dir), "C01V04-VER.EX01")

    @pytest.mark.parametrize("which", ["reference_pid", "proteus_C01V04"])
    def test_indexed_matches_the_default_lookup(
        self, loaded_example_dexpi, training_test_cases_dir, which
    ):
        model = self._load(which, loaded_example_dexpi, training_test_cases_dir)
        index = companions.build_group_index(model)
        assert index, "the fixture must draw something"

        for group in index.values():
            target = group.represents
            default = companions.get_companion_groups(model, target, transform_kind="move")
            indexed = companions.get_companion_groups(
                model,
                target,
                transform_kind="move",
                group_of=lambda obj: index.get(id(obj)),
            )
            assert [e.group for e in indexed] == [e.group for e in default]

    def test_the_index_agrees_with_get_representation_group_of_object(self, loaded_example_dexpi):
        """First group wins, in the same traversal order."""
        index = companions.build_group_index(loaded_example_dexpi)
        for group in index.values():
            assert (
                get_representation_group_of_object(loaded_example_dexpi, group.represents) is group
            )


def test_a_model_without_a_diagram_has_no_move_companions():
    """EngineeringModel.diagram is optional; a conceptual-only model is valid and
    simply has nothing drawn to belong together."""
    from pydexpi.pydexpi_classes import EngineeringModel, MetaData, PlantModel

    model = EngineeringModel(conceptualModel=PlantModel(metaData=MetaData()))

    assert companions.build_group_index(model) == {}
    assert companions.get_move_companions(model) == {}


class TestGetDependants:
    """The directional reading of the table: what cannot exist without an object."""

    def test_a_valve_takes_the_system_mounted_on_it(self, loaded_example_dexpi):
        valve = _find(loaded_example_dexpi, "GlobeValve1")

        found = companions.get_dependants(loaded_example_dexpi, [valve])

        assert [(d.obj.id, d.relation, d.counterpart is valve) for d in found] == [
            ("ActuatingSystem1", "actuating_system_on_valve", True)
        ]

    @pytest.mark.parametrize("target_id", ["ActuatingSystem1", "ControlledActuator1"])
    def test_a_valve_outlives_its_system(self, loaded_example_dexpi, target_id):
        """Symmetric for belonging, directional for existence: the system and its
        actuator depend on the valve, never the other way round."""
        target = _find(loaded_example_dexpi, target_id)
        assert companions.get_companion_objects(loaded_example_dexpi, target) != []
        assert companions.get_dependants(loaded_example_dexpi, [target]) == []

    def test_a_valve_with_no_actuator_has_no_dependants(self, loaded_example_dexpi):
        valve = _find(loaded_example_dexpi, "BallValve1")
        assert companions.get_dependants(loaded_example_dexpi, [valve]) == []

    def test_every_system_on_the_valve_depends_on_it(self, loaded_example_dexpi):
        valve = _find(loaded_example_dexpi, "GlobeValve1")
        second = ActuatingSystem(
            controlledActuator=ControlledActuator(),
            operatedValveReference=OperatedValveReference(valve=valve),
        )
        loaded_example_dexpi.conceptualModel.actuatingSystems.append(second)

        found = companions.get_dependants(loaded_example_dexpi, [valve])

        assert [d.obj.id for d in found] == ["ActuatingSystem1", second.id]

    def test_a_batch_names_each_dependant_once_and_never_a_member_of_the_batch(
        self, loaded_example_dexpi
    ):
        """A dependant that is itself in the batch is not reported, and none is
        reported twice."""
        valve = _find(loaded_example_dexpi, "GlobeValve1")
        system = _find(loaded_example_dexpi, "ActuatingSystem1")

        assert len(companions.get_dependants(loaded_example_dexpi, [valve, valve])) == 1
        assert companions.get_dependants(loaded_example_dexpi, [valve, system]) == []

    def test_get_dependants_never_walks_the_diagram(self, loaded_example_dexpi, monkeypatch):
        """It is a scan of actuatingSystems, so asking about anything with no valve
        in it costs one list comprehension."""
        from pydexpi.toolkits import model_toolkit

        calls = []
        monkeypatch.setattr(
            companions,
            "get_representation_group_of_object",
            lambda model, obj: calls.append(obj),
        )
        monkeypatch.setattr(
            model_toolkit, "get_all_instances_in_model", lambda *a, **k: calls.append(a)
        )
        valve = _find(loaded_example_dexpi, "GlobeValve1")

        found = companions.get_dependants(loaded_example_dexpi, [valve])

        assert [d.obj.id for d in found] == ["ActuatingSystem1"]
        assert calls == []


def test_get_move_companions_never_walks_the_diagram_per_object(loaded_example_dexpi, monkeypatch):
    """The complexity guard, stated deterministically.

    The quadratic version called get_representation_group_of_object -- a top-down
    walk of the whole diagram -- once per object and once per companion. The
    indexed version must not call it at all. Counting calls pins exactly that,
    where a wall-clock ceiling would flake on a contended runner without proving
    the complexity class; the measured timings live in the PR description, the
    same way test_piping_toolkit keeps its complexity claim out of a timer.
    """
    calls = []
    real = companions.get_representation_group_of_object

    def counting(model, obj):
        calls.append(obj)
        return real(model, obj)

    monkeypatch.setattr(companions, "get_representation_group_of_object", counting)

    result = companions.get_move_companions(loaded_example_dexpi)

    assert result == EXPECTED_MOVE_COMPANIONS
    assert calls == [], f"per-object diagram walk used {len(calls)} times"


def test_the_counting_guard_would_catch_the_quadratic_path(loaded_example_dexpi, monkeypatch):
    """The guard above fails on a regression, rather than passing because it
    counted nothing: the default lookup does go through the walk."""
    calls = []
    real = companions.get_representation_group_of_object
    monkeypatch.setattr(
        companions,
        "get_representation_group_of_object",
        lambda model, obj: calls.append(obj) or real(model, obj),
    )

    for group in companions.build_group_index(loaded_example_dexpi).values():
        companions.get_companion_groups(
            loaded_example_dexpi, group.represents, transform_kind="move"
        )

    assert calls
