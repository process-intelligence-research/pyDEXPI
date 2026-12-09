"""The step hierarchy and the delegation invariant.

``process_hierarchy`` is what the delegation rule and the MCP server's discovery both read a
delegation through, so each clause of the invariant is held here on a model that breaks exactly
it. The models are a saved block flow diagram with its hierarchy (R-101 > M-1 > M-2, the
reactor's product outlet delegated to M-1 and from there to M-2), saved as
``tests/fixtures/built/hierarchy_document.json`` and bent by hand, and the synthetic 2.0.1 fixture
for the other port owners.
"""

import pytest

from pydexpi.hashing import model_digest
from pydexpi.loaders.public import load_json_file
from pydexpi.pydexpi_classes.pydexpi_classes import (
    MaterialPort,
    PortDirection,
    ThermalEnergyPort,
)
from pydexpi.toolkits.display_name import compose_messages
from pydexpi.toolkits.process_hierarchy import (
    DELEGATION_CLAUSES,
    StepTree,
    connection_ends,
    cut_delegations,
    delegates_of,
    delegation_problems,
    is_delegated,
    listed_below,
    listing_ports,
    model_ports,
    super_chain,
)
from tests.fixtures import find, load_fixture


@pytest.fixture
def model():
    return load_fixture("hierarchy_document")


@pytest.fixture
def synthetic(data_dir):
    return load_json_file(data_dir / "dexpi_2_0_1" / "synthetic_process.json")


def _chain(model):
    """The reactor's product outlet, its delegate on M-1 and that one's on M-2."""
    return find(model, "F-1").source, find(model, "M-1-Product"), find(model, "M-2-Product")


def _clauses(model) -> list[tuple[str, str, str]]:
    return [
        (problem.clause, problem.port.identifier, problem.super_port.identifier)
        for problem in delegation_problems(model.conceptualModel)
    ]


class TestStepTree:
    def test_parents_and_the_step_of_a_port(self, model):
        tree = StepTree(model.conceptualModel)
        reactor, section, mixer = (find(model, name) for name in ("R-101", "M-1", "M-2"))
        top, middle, bottom = _chain(model)

        assert tree.parent_of(reactor) is None
        assert tree.parent_of(section) is reactor and tree.parent_of(mixer) is section
        assert [tree.step_of(port) for port in (top, middle, bottom)] == [reactor, section, mixer]
        assert tree.holds(mixer)

    def test_below_is_strict_and_reaches_any_depth(self, model):
        tree = StepTree(model.conceptualModel)
        reactor, section, mixer = (find(model, name) for name in ("R-101", "M-1", "M-2"))

        assert tree.is_below(mixer, reactor) and tree.is_below(mixer, section)
        assert not tree.is_below(reactor, mixer)
        assert not tree.is_below(section, section)
        assert not tree.is_below(mixer, find(model, "S-101"))

    def test_below_as_a_move_would_leave_it_without_making_it(self, model):
        tree = StepTree(model.conceptualModel)
        reactor, section, mixer = (find(model, name) for name in ("R-101", "M-1", "M-2"))
        separator = find(model, "S-101")
        before = model_digest(model)

        assert not tree.is_below(mixer, section, moved=(mixer, reactor))
        assert tree.is_below(mixer, reactor, moved=(mixer, reactor))
        assert not tree.is_below(mixer, reactor, moved=(mixer, None))
        # The whole subtree follows the moved step.
        assert tree.is_below(mixer, separator, moved=(section, separator))
        assert not tree.is_below(mixer, reactor, moved=(section, separator))
        assert model_digest(model) == before and tree.parent_of(mixer) is section

    def test_a_details_port_is_on_its_step_and_an_activitys_on_none(self, synthetic):
        tree = StepTree(synthetic.conceptualModel)
        by_id = {port.id: port for port in model_ports(synthetic.conceptualModel)}

        assert tree.step_of(by_id["Port_TraySignal"]).id == "Step_Column"
        assert tree.step_of(by_id["Port_StrippingFeed"]).id == "Step_StrippingSection"
        assert tree.step_of(by_id["Port_TransmitterIn"]) is None

    def test_a_step_composed_inside_itself_does_not_loop(self, model):
        section, mixer = find(model, "M-1"), find(model, "M-2")
        mixer.subProcessSteps.append(section)  # malformed: M-1 > M-2 > M-1

        tree = StepTree(model.conceptualModel)

        assert tree.is_below(mixer, section) and not tree.is_below(section, mixer)


class TestLinks:
    def test_the_chain_above_a_port(self, model):
        top, middle, bottom = _chain(model)

        assert super_chain(bottom) == ([middle, top], False)
        assert super_chain(top) == ([], False)

    def test_a_cyclic_chain_is_cut_and_flagged(self, model):
        top, _middle, bottom = _chain(model)
        top.superReference = bottom

        chain, cyclic = super_chain(bottom)

        assert cyclic and [port.identifier for port in chain] == ["M-1-Product", "R-101-Product"]

    def test_delegates_are_read_from_the_delegates_side(self, model):
        top, middle, bottom = _chain(model)
        ports = model_ports(model.conceptualModel)

        assert delegates_of(ports, top) == [middle] and delegates_of(ports, bottom) == []
        assert listing_ports(ports, middle) == [top]
        assert is_delegated(ports, middle) and not is_delegated(ports, top)
        # A port only listed, naming no super port, is still in a delegation.
        middle.superReference = None
        assert delegates_of(ports, top) == [] and is_delegated(ports, middle)

    def test_ends_are_read_from_the_connections_never_the_connector_reference(self, model):
        top, middle, _bottom = _chain(model)
        process_model = model.conceptualModel

        ends = connection_ends(process_model)
        assert middle.connectorReference is top.connectorReference
        assert id(top) in ends and id(middle) not in ends
        assert [(c.identifier, end) for c, end in ends[id(top)]] == [("F-1", "source")]

    def test_the_ports_listed_below_a_port_at_any_depth(self, model):
        top, middle, bottom = _chain(model)

        assert listed_below(top) == [middle, bottom]
        assert listed_below(bottom) == []
        # Read from the super port's side: a delegate it does not list is not below it, and a
        # list that loops back is walked once.
        middle.subReference = [top]
        assert listed_below(top) == [middle]

    def test_every_composed_port_is_listed_once(self, synthetic):
        ports = model_ports(synthetic.conceptualModel)

        assert len(ports) == len({id(port) for port in ports}) == 9
        assert all(type(port).__name__.endswith("Port") for port in ports)


class TestDelegationProblems:
    """One clause at a time. ``_clauses`` gives (clause, delegate, super port)."""

    def test_the_saved_chain_breaks_nothing(self, model, synthetic):
        assert delegation_problems(model.conceptualModel) == []
        assert delegation_problems(synthetic.conceptualModel) == []

    def test_a_a_delegate_its_super_port_does_not_list(self, model):
        top, middle, _bottom = _chain(model)
        top.subReference = []

        (problem,) = delegation_problems(model.conceptualModel)

        assert (problem.clause, problem.port, problem.super_port) == ("a", middle, top)
        assert "does not list it as a sub-port" in problem.message

    def test_a_a_listed_port_that_names_no_super_port_or_another(self, model):
        top, middle, bottom = _chain(model)
        stray = find(model, "F-1").target
        top.subReference = [middle, stray, bottom]

        problems = delegation_problems(model.conceptualModel)

        assert [(p.clause, p.port, p.super_port) for p in problems] == [
            ("a", stray, top),
            ("a", bottom, top),
        ]
        assert "names no super port" in problems[0].message
        # Listed by two ports, a port names only one: the other link is the broken one, which
        # is all "at most one super port" can mean for a single-valued superReference.
        assert "names Material Port (M-1-Product) as its super port" in problems[1].message

    def test_a_a_sub_port_listed_twice(self, model):
        """One link, stated twice: reported once, on the link, whatever the delegate names."""
        top, middle, _bottom = _chain(model)
        top.subReference = [middle, middle]

        assert _clauses(model) == [("a", "M-1-Product", "R-101-Product")]
        (problem,) = delegation_problems(model.conceptualModel)
        assert problem.message == (
            "Material Port (R-101-Product) lists Material Port (M-1-Product) as a sub-port 2 times"
        )

        middle.superReference = None
        assert _clauses(model) == [("a", "M-1-Product", "R-101-Product")] * 2

    def test_b_another_connection_than_the_super_ports(self, model):
        _top, middle, _bottom = _chain(model)
        middle.connectorReference = find(model, "F-2")

        clauses = _clauses(model)

        # The link below it disagrees too: M-2's delegate still names F-1.
        assert clauses == [
            ("b", "M-1-Product", "R-101-Product"),
            ("b", "M-2-Product", "M-1-Product"),
        ]
        (first, _second) = delegation_problems(model.conceptualModel)
        assert "names Stream (F-2) as its connection" in first.message
        assert "names Stream (F-1)" in first.message

    def test_b_a_delegate_that_ends_a_connection(self, model):
        _top, middle, _bottom = _chain(model)
        find(model, "F-2").source = middle

        (problem,) = delegation_problems(model.conceptualModel)

        assert problem.clause == "b"
        assert "is the source of Stream (F-2), and a delegated port ends no connection" in (
            problem.message
        )

    def test_b_two_ports_without_a_connection_agree(self, model):
        """The missing mandatory attribute is another rule's, once per port."""
        top, middle, bottom = _chain(model)
        for port in (top, middle, bottom):
            port.__dict__["connectorReference"] = None

        assert delegation_problems(model.conceptualModel) == []

        middle.__dict__["connectorReference"] = find(model, "F-2")
        assert [clause for clause, *_ports in _clauses(model)] == ["b", "b"]
        assert "names no connection" in delegation_problems(model.conceptualModel)[0].message

    def test_c_a_delegate_not_below_its_super_port(self, model):
        section = find(model, "M-1")
        find(model, "R-101").subProcessSteps.remove(section)
        model.conceptualModel.processSteps.append(section)

        (problem,) = delegation_problems(model.conceptualModel)

        assert (problem.clause, problem.port.identifier) == ("c", "M-1-Product")
        assert "Mixing (M-1), which Material Port (M-1-Product) is a port of, is not inside" in (
            problem.message
        )

    def test_c_two_ports_of_one_step(self, model):
        _top, middle, _bottom = _chain(model)
        find(model, "M-1").ports.remove(middle)
        find(model, "R-101").ports.append(middle)

        clauses = _clauses(model)

        assert ("c", "M-1-Product", "R-101-Product") in clauses
        assert "are ports of one step" in delegation_problems(model.conceptualModel)[0].message

    def test_c_a_port_on_no_step(self, synthetic):
        by_id = {port.id: port for port in model_ports(synthetic.conceptualModel)}
        activity_port, feed = by_id["Port_TransmitterIn"], by_id["Port_ColumnFeed"]
        activity_port.superReference = feed
        feed.subReference.append(activity_port)

        clauses = {
            problem.clause: problem.message
            for problem in delegation_problems(synthetic.conceptualModel)
        }

        assert "is on no process step" in clauses["c"]
        assert set(clauses) == {"b", "c", "d"}  # an information inlet standing for a material one

    def test_d_another_class_or_direction(self, model):
        top, middle, bottom = _chain(model)
        bottom.nominalDirection = PortDirection.INLET

        (problem,) = delegation_problems(model.conceptualModel)
        assert problem.clause == "d" and "is an Inlet and" in problem.message

        thermal = ThermalEnergyPort(
            identifier="M-1-Heat",
            nominalDirection=PortDirection.OUTLET,
            connectorReference=top.connectorReference,
            superReference=top,
        )
        top.subReference.append(thermal)
        find(model, "M-1").ports.append(thermal)
        assert isinstance(middle, MaterialPort)
        assert any(
            "is a ThermalEnergyPort and Material Port (R-101-Product) a MaterialPort" in p.message
            for p in delegation_problems(model.conceptualModel)
        )

    def test_e_a_cycle_is_reported_on_its_own_links(self, model):
        top, middle, bottom = _chain(model)
        top.superReference = middle  # top <-> middle; bottom leads into the cycle
        middle.subReference.append(top)

        cyclic = [p for p in delegation_problems(model.conceptualModel) if p.clause == "e"]

        assert {(p.port.identifier, p.super_port.identifier) for p in cyclic} == {
            ("R-101-Product", "M-1-Product"),
            ("M-1-Product", "R-101-Product"),
        }
        assert "lead back to it" in cyclic[0].message
        assert bottom not in [p.port for p in cyclic]

    def test_e_a_port_that_is_its_own_super_port(self, model):
        _top, _middle, bottom = _chain(model)
        bottom.superReference = bottom

        clauses = [p.clause for p in delegation_problems(model.conceptualModel) if p.port is bottom]

        assert "e" in clauses and "c" in clauses  # a loop of one, and on its own step
        assert super_chain(bottom) == ([], True)

    def test_a_listed_entry_that_is_no_port_links_nothing(self, model):
        """What only ``model_construct`` leaves in a ``subReference``: skipped, never raised on."""
        top, middle, _bottom = _chain(model)
        top.__dict__["subReference"] = [middle, None]

        assert delegation_problems(model.conceptualModel) == []

    def test_every_clause_has_a_name(self, model):
        assert list(DELEGATION_CLAUSES) == ["a", "b", "c", "d", "e"]


class TestCutDelegations:
    def _ids(self, links):
        return [(port.identifier, super_port.identifier) for port, super_port in links]

    def test_a_move_out_from_under_the_super_ports_step_cuts_the_link(self, model):
        process_model = model.conceptualModel
        mixer, reactor = find(model, "M-2"), find(model, "R-101")
        before = model_digest(model)

        assert self._ids(cut_delegations(process_model, mixer, None)) == [
            ("M-2-Product", "M-1-Product")
        ]
        # One level up is still out from under M-1, whose port it delegates.
        assert self._ids(cut_delegations(process_model, mixer, reactor)) == [
            ("M-2-Product", "M-1-Product")
        ]
        assert model_digest(model) == before

    def test_a_link_inside_the_moved_subtree_is_kept(self, model):
        process_model = model.conceptualModel

        cut = cut_delegations(process_model, find(model, "M-1"), find(model, "S-101"))

        assert self._ids(cut) == [("M-1-Product", "R-101-Product")]

    def test_a_move_that_stays_under_the_super_ports_step_cuts_nothing(self, model):
        """M-2 delegates the reactor's port directly, so anywhere inside the reactor will do."""
        top, middle, bottom = _chain(model)
        bottom.superReference = top
        top.subReference.append(bottom)
        middle.subReference = []
        process_model = model.conceptualModel
        assert delegation_problems(process_model) == []

        assert cut_delegations(process_model, find(model, "M-2"), find(model, "R-101")) == []
        assert self._ids(cut_delegations(process_model, find(model, "M-2"), None)) == [
            ("M-2-Product", "R-101-Product")
        ]

    def test_a_link_already_broken_is_not_cut_by_the_move(self, model):
        section = find(model, "M-1")
        find(model, "R-101").subProcessSteps.remove(section)
        model.conceptualModel.processSteps.append(section)
        process_model = model.conceptualModel
        assert [p.clause for p in delegation_problems(process_model)] == ["c"]

        assert cut_delegations(process_model, section, find(model, "S-101")) == []
        # And the move that mends it cuts nothing either.
        assert cut_delegations(process_model, section, find(model, "R-101")) == []


class TestPortsReadingAlike:
    """Every clause names a delegate and a super port that read alike with their ids, as the
    whole issue names them (#66)."""

    def _alike(self, port, other):
        port.identifier = other.identifier
        return f"Material Port ({other.identifier}) {port.id}", (
            f"Material Port ({other.identifier}) {other.id}"
        )

    def test_a(self, model):
        top, middle, _bottom = _chain(model)
        top.subReference = []
        delegate, super_port = self._alike(middle, top)

        (problem,) = delegation_problems(model.conceptualModel)

        assert problem.message == (
            f"{delegate} names {super_port} as its super port, but {super_port} does not list it "
            "as a sub-port"
        )

    def test_a_listed_twice(self, model):
        top, middle, _bottom = _chain(model)
        top.subReference = [middle, middle]
        delegate, super_port = self._alike(middle, top)

        (problem,) = delegation_problems(model.conceptualModel)

        assert problem.message == f"{super_port} lists {delegate} as a sub-port 2 times"

    def test_c_ports_of_one_step(self, model):
        top, middle, _bottom = _chain(model)
        find(model, "M-1").ports.remove(middle)
        find(model, "R-101").ports.append(middle)
        delegate, super_port = self._alike(middle, top)

        assert f"{delegate} and {super_port} are ports of one step" in [
            problem.message for problem in delegation_problems(model.conceptualModel)
        ]

    def test_c_on_no_step(self, synthetic):
        """Two information ports of instrumentation activities, which sit on no step."""
        by_id = {port.id: port for port in model_ports(synthetic.conceptualModel)}
        inlet, outlet = by_id["Port_TransmitterIn"], by_id["Port_TransmitterOut"]
        inlet.superReference = outlet
        outlet.subReference.append(inlet)
        inlet.identifier = outlet.identifier

        messages = [problem.message for problem in delegation_problems(synthetic.conceptualModel)]

        assert (
            f"Information Port (PT-101.2) {inlet.id} and Information Port (PT-101.2) "
            f"{outlet.id} are on no process step"
        ) in messages

    def test_d_another_class(self, model):
        """A thermal port delegates the reactor's product outlet, which delegates another thermal
        port reading like it, which delegates the first. The link's problems, composed as the
        rule composes them, name the first with its id in (d) as in (e)."""
        top, _middle, _bottom = _chain(model)
        thermal, alike = (
            ThermalEnergyPort(
                identifier="M-1-Heat",
                nominalDirection=PortDirection.OUTLET,
                connectorReference=top.connectorReference,
            )
            for _ in range(2)
        )
        thermal.superReference, top.superReference, alike.superReference = top, alike, thermal
        top.subReference.append(thermal)
        find(model, "M-1").ports.append(thermal)
        find(model, "M-2").ports.append(alike)

        link = [p for p in delegation_problems(model.conceptualModel) if p.port is thermal]
        messages = dict(
            zip(
                (p.clause for p in link),
                compose_messages(*(p.parts for p in link)),
                strict=True,
            )
        )

        assert messages["d"].startswith(
            f"Thermal Energy Port (M-1-Heat) {thermal.id} is a ThermalEnergyPort and "
        )

    def test_e(self, model):
        top, middle, _bottom = _chain(model)
        top.superReference = middle
        middle.subReference.append(top)
        delegate, super_port = self._alike(middle, top)

        cyclic = [
            problem.message
            for problem in delegation_problems(model.conceptualModel)
            if problem.clause == "e" and problem.port is middle
        ]

        loop = f"({delegate} -> {super_port} -> {delegate})"
        assert cyclic == [f"the super ports of {delegate} lead back to it {loop}"]
