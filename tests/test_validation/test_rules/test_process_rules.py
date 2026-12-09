"""The process-model consistency rules (P1 and P3), on synthetic models and on the corpus.

Each rule declares its scope, and is MANDATORY only where the specification's own text requires
it: ``pydexpi_process_port_connection_type`` (a connection class is defined by the ports it
joins). The others state pyDEXPI's reading of what the specification leaves open, and say so in
their ``source``.

**Measured on the corpus** (each file loaded leniently; ``test_the_corpus``): the CO2 terminal
export reports 13 ports naming another connection than the one claiming them and 8 streams between two inlets or two outlets, in both the original and
the corrected copy; Tennessee Eastman, bpmn2dexpi, the synthetic 2.0.1 fixture (XML and JSON) and
both reference P&IDs report nothing. No file in the corpus has a role a port's class does not list
(only the synthetic fixture has roles at all). bpmn2dexpi reads 11 of its 12 states against a
template through a stream and the synthetic fixture its one, so the two material rules run on real
pairings and find them consistent.

**Fractions no template orders** (``pydexpi_process_fractions_read_against_template``):
one state in each real export, for three different reasons, and none in the synthetic fixture.
The CO2 terminal's ``FeedState`` holds a 46-value mole fraction vector and is referenced by a
stream whose templates have no list of components (the original copy's stream and ports name no
template at all); Tennessee Eastman's ``MaterialState1`` is referenced by a stream that names no
template; and bpmn2dexpi's twelfth state is referenced by no stream. In each, nothing says which
component a value belongs to, and the other two material rules have nothing to check.

**Port delegation** (``pydexpi_process_port_delegation_consistent``, P3; ``test_the_corpus`` and
``test_the_delegation_clauses_each_file_breaks``). Three files delegate ports at all:

- the synthetic fixture, one link, consistent;
- the CO2 terminal export, which declares 11 delegates in both copies; the lenient load keeps
  8 of the original's and all 11 of the corrected copy's, and 5 links are reported in each: 3
  for reciprocity (two delegates their super port does not list, and
  one port listed as a sub-port that names no super port) and 2 for direction (an inlet delegating
  a port the file calls an outlet although a stream enters it: streams A101 and A102, two of
  the 8 the direction rule reports). Its 3 delegates that name no connection, under super ports
  that name none either, agree with them and are the mandatory-attribute rule's;
- bpmn2dexpi, 18 links, all 18 reported, each for the same two clauses: the delegate names
  another connection than its super port and is that connection's end (b, counted twice per
  link), and it faces the other way (d). That is no scatter of defects but another reading of
  delegation: the sub-process holds a Source whose outlet (10 links) or a Sink whose inlet (8)
  is the *inside face* of the parent's port, the end of a stream of its own, inside the
  sub-process. pyDEXPI's reading is the CO2 export's -- a
  delegate stands in for its super port, on the same side, in the same connection -- and DEXPI
  2.0.1 states neither, which is why the rule is RECOMMENDED.
"""

import warnings
from pathlib import Path

import pytest

from pydexpi.loaders.public import load_json_file, load_xml_with_report
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EnergyFlow,
    InformationPort,
    MaterialPort,
    PortDirection,
    Role,
    Stream,
    ThermalEnergyPort,
)
from pydexpi.toolkits.process_hierarchy import delegation_problems, model_ports
from pydexpi.toolkits.process_materials import fraction_vectors, state_component_order
from pydexpi.validation.default_validator import validate
from pydexpi.validation.engine import LevelOfRecommendation, RuleScope
from pydexpi.validation.rules import (
    ProcessConnectionPortsAgree,
    ProcessFractionsReadAgainstTemplate,
    ProcessFractionVectorLength,
    ProcessPortConnectionType,
    ProcessPortDelegationConsistent,
    ProcessPortRoleNames,
    ProcessSharedStateComponentOrder,
    ProcessStepDrawnInsideParent,
    ProcessStreamDirection,
)
from tests.conftest import DATA_DIR
from tests.fixtures import find, load_fixture

PROCESS = DATA_DIR / "dexpi_process_examples"
CO2 = PROCESS / "CO2 sequestration plant - Oslo"
TE = PROCESS / "Tennessee Eastman - Semantum export"
BPMN = DATA_DIR / "exports" / "bpmn2dexpi" / "process-model-dexpi.xml"
SYNTHETIC = DATA_DIR / "dexpi_2_0_1"

RULES = {
    rule.id: rule
    for rule in (
        ProcessConnectionPortsAgree(),
        ProcessStreamDirection(),
        ProcessPortConnectionType(),
        ProcessPortRoleNames(),
        ProcessSharedStateComponentOrder(),
        ProcessFractionVectorLength(),
        ProcessFractionsReadAgainstTemplate(),
        ProcessPortDelegationConsistent(),
        ProcessStepDrawnInsideParent(),
    )
}


def _issues(model, rule_id: str) -> list:
    return [issue for issue in validate(model) if issue.applied_rule_id == rule_id]


def _load(path: Path):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if path.suffix == ".json":
            return load_json_file(path)
        return load_xml_with_report(path.read_bytes(), strict=False).model


@pytest.mark.parametrize(
    ("rule_id", "level", "scope"),
    [
        ("pydexpi_process_connection_ports_agree", "RECOMMENDED", RuleScope.MODEL),
        ("pydexpi_process_stream_direction", "RECOMMENDED", RuleScope.MODEL),
        ("pydexpi_process_port_connection_type", "MANDATORY", RuleScope.OBJECT),
        ("pydexpi_process_port_role_names", "RECOMMENDED", RuleScope.MODEL),
        ("pydexpi_process_shared_state_component_order", "RECOMMENDED", RuleScope.MODEL),
        ("pydexpi_process_fraction_vector_length", "RECOMMENDED", RuleScope.MODEL),
        ("pydexpi_process_fractions_read_against_template", "RECOMMENDED", RuleScope.MODEL),
        ("pydexpi_process_port_delegation_consistent", "RECOMMENDED", RuleScope.MODEL),
        ("pydexpi_process_step_drawn_inside_parent", "RECOMMENDED", RuleScope.MODEL),
    ],
)
def test_each_rule_declares_its_level_and_scope(rule_id, level, scope):
    rule = RULES[rule_id]
    assert rule.level_of_recommendation is LevelOfRecommendation[level]
    assert rule.scope is scope
    assert rule.source


@pytest.fixture
def bfd():
    """A small block flow diagram (``process_document``), saved in ``tests/fixtures/built``."""
    return load_fixture("process_document")


class TestPortsAgree:
    RULE = "pydexpi_process_connection_ports_agree"

    def test_a_port_naming_another_connection(self, bfd):
        first, second = find(bfd, "F-1"), find(bfd, "F-2")
        first.target.connectorReference = second

        (issue,) = _issues(bfd, self.RULE)
        assert issue.affected_component_ids == [first.id, first.target.id]
        assert "Stream (F-2)" in issue.long_description

    def test_a_connection_from_a_port_to_itself(self, bfd):
        stream = find(bfd, "F-1")
        stream.target = stream.source

        issues = _issues(bfd, self.RULE)
        assert [i.short_description for i in issues if "itself" in i.short_description]

    def test_the_saved_documents_connections_agree(self, bfd):
        assert _issues(bfd, self.RULE) == []

    def test_a_named_connection_reading_like_this_one_is_told_apart(self, bfd):
        """Process identifiers are not unique: the connection the port names reads like the
        connection the issue is about, and both get their ids (#66)."""
        first, second = find(bfd, "F-1"), find(bfd, "F-2")
        first.target.connectorReference = second
        second.identifier = "F-1"

        (issue,) = _issues(bfd, self.RULE)

        assert (
            issue.short_description
            == f"Stream (F-1) {first.id}'s target port names another connection"
        )
        assert issue.long_description.startswith(
            f"Stream (F-1) {first.id} has Material Port (S-101-Feed) as its target, but that "
            f"port's connectorReference is Stream (F-1) {second.id}."
        )


class TestStreamDirection:
    RULE = "pydexpi_process_stream_direction"

    def test_a_stream_leaving_an_inlet(self, bfd):
        stream = find(bfd, "F-1")
        stream.source.nominalDirection = PortDirection.INLET

        (issue,) = _issues(bfd, self.RULE)
        assert issue.short_description.endswith("source port is an Inlet")


class TestPortConnectionType:
    RULE = "pydexpi_process_port_connection_type"

    def test_a_stream_ending_at_an_information_port(self, bfd):
        stream = find(bfd, "F-1")
        port = InformationPort.model_construct(
            identifier="X", nominalDirection=PortDirection.INLET, connectorReference=stream
        )
        find(bfd, "S-101").ports.append(port)
        stream.target = port

        (issue,) = _issues(bfd, self.RULE)
        assert issue.level_of_recommendation is LevelOfRecommendation.MANDATORY
        assert "joins two MaterialPorts" in issue.long_description

    def test_an_energy_flow_joins_any_energy_ports(self):
        """EnergyFlow, the unspecified form, takes ThermalEnergyPorts; a Stream does not."""
        source = ThermalEnergyPort.model_construct(
            identifier="a", nominalDirection=PortDirection.OUTLET, connectorReference=None
        )
        target = ThermalEnergyPort.model_construct(
            identifier="b", nominalDirection=PortDirection.INLET, connectorReference=None
        )
        rule = RULES[self.RULE]
        assert rule.validate(EnergyFlow(identifier="E", source=source, target=target)) == []
        assert len(rule.validate(Stream(identifier="S", source=source, target=target))) == 2


class TestPortRoleNames:
    RULE = "pydexpi_process_port_role_names"

    def test_a_role_its_class_does_not_list(self, bfd):
        port = find(bfd, "F-1").source
        exit_role = Role(name="Exit")
        bfd.conceptualModel.roles.append(exit_role)
        port.performedRoles = [exit_role]

        (issue,) = _issues(bfd, self.RULE)
        assert issue.level_of_recommendation is LevelOfRecommendation.RECOMMENDED
        assert "'Exit'" in issue.long_description and "TopProduct" in issue.long_description

    def test_a_port_without_roles_is_fine(self, bfd):
        find(bfd, "F-1").source.performedRoles = []
        assert _issues(bfd, self.RULE) == []

    def test_a_material_port_listed_role(self):
        port = MaterialPort.model_construct(
            identifier="p",
            nominalDirection=PortDirection.OUTLET,
            connectorReference=None,
            performedRoles=[Role(name="Vapour")],
        )
        assert RULES[self.RULE].validate(port) == []


class TestSharedStateAndLength:
    def _share_with_reversed_template(self, bfd):
        """F-2 shares MS-1, through a template listing the same components the other way."""
        from pydexpi.pydexpi_classes.pydexpi_classes import (
            ListOfMaterialComponents,
            MaterialTemplate,
            MultiLanguageString,
        )

        components = find(bfd, "MT-1").listOfComponents.component
        reversed_list = ListOfMaterialComponents(component=list(reversed(components)))
        template = MaterialTemplate(
            identifier="MT-R",
            label="R",
            description=MultiLanguageString(),
            numberOfMaterialComponents=2,
            numberOfPhases=1,
            listOfComponents=reversed_list,
        )
        bfd.conceptualModel.listsOfMaterialComponents.append(reversed_list)
        bfd.conceptualModel.materialTemplates.append(template)
        stream = find(bfd, "F-2")
        stream.materialStateReference = find(bfd, "MS-1")
        stream.materialTemplateReference = template
        return template

    def test_a_state_read_against_two_orders(self, bfd):
        template = self._share_with_reversed_template(bfd)

        (issue,) = _issues(bfd, "pydexpi_process_shared_state_component_order")
        assert issue.affected_component_ids == [
            find(bfd, "MS-1").id,
            find(bfd, "MT-1").id,
            template.id,
        ]
        assert "at position 0" in issue.long_description

    def test_components_sharing_an_identifier_are_told_apart(self, bfd):
        """Two components with one identifier, as the CO2 terminal's pXylene carries oXylene's,
        at the position the templates differ: named with their ids (#66)."""
        first, second = find(bfd, "MT-1").listOfComponents.component
        second.identifier = first.identifier
        self._share_with_reversed_template(bfd)

        (issue,) = _issues(bfd, "pydexpi_process_shared_state_component_order")

        assert (
            f"lists Pure Material Component (H2O) {first.id} at position 0 of 2 components"
            in issue.long_description
        )
        assert f"lists Pure Material Component (H2O) {second.id} there" in issue.long_description

    def test_a_template_reads_the_same_in_every_conflict_of_one_issue(self, bfd):
        """MS-1 is read against three templates: the first is named in both conflicts, and
        reads like the second, so it has its id in both, not in one only (#66)."""
        from pydexpi.pydexpi_classes.pydexpi_classes import MaterialTemplate

        first = find(bfd, "MT-1")
        reversed_template = self._share_with_reversed_template(bfd)
        reversed_template.identifier = "MT-1"
        third = MaterialTemplate.model_validate(
            {**reversed_template.__dict__, "id": "MT-3", "identifier": "MT-3"}
        )
        bfd.conceptualModel.materialTemplates.append(third)
        find(bfd, "S-101-TopProduct").materialTemplateReference = third

        (issue,) = _issues(bfd, "pydexpi_process_shared_state_component_order")

        sentences = issue.long_description.split("; ")
        assert len(sentences) == 2
        assert all(
            sentence.startswith(f"Material Template (MT-1) {first.id} (through Stream (F-1))")
            for sentence in sentences
        )

    def test_streams_reading_alike_are_told_apart(self, bfd):
        """The two templates are reached through two streams sharing an identifier (#66)."""
        first, second = find(bfd, "F-1"), find(bfd, "F-2")
        self._share_with_reversed_template(bfd)
        second.identifier = "F-1"

        (issue,) = _issues(bfd, "pydexpi_process_shared_state_component_order")

        assert f"(through Stream (F-1) {first.id})" in issue.long_description
        assert f"(through Stream (F-1) {second.id})" in issue.long_description

    def test_a_stream_and_its_port_naming_different_templates(self, bfd):
        template = self._share_with_reversed_template(bfd)
        stream = find(bfd, "F-1")
        stream.source.materialTemplateReference = template
        find(bfd, "F-2").materialStateReference = None

        # The stream disagrees with its port, and so the state it carries is read against both.
        assert [
            i.short_description
            for i in _issues(bfd, "pydexpi_process_shared_state_component_order")
        ] == [
            "Stream (F-1) and its ports name different templates",
            "Material State (MS-1) is read against templates that disagree",
        ]

    def test_a_vector_of_another_length(self, bfd):
        vector = find(bfd, "Liquid").composition.moleFractions[0]
        vector.value = vector.value.model_copy(update={"values": [0.5, 0.25, 0.25]})

        (issue,) = _issues(bfd, "pydexpi_process_fraction_vector_length")
        assert (
            "has 3 values" in issue.long_description
            and "lists 2 components" in issue.long_description
        )

    def test_a_state_paired_with_no_template_is_not_measured(self, bfd):
        find(bfd, "F-1").materialTemplateReference = None
        vector = find(bfd, "Liquid").composition.moleFractions[0]
        vector.value = vector.value.model_copy(update={"values": [0.5, 0.25, 0.25]})
        assert _issues(bfd, "pydexpi_process_fraction_vector_length") == []


class TestFractionsReadAgainstTemplate:
    def test_two_streams_reading_alike_are_told_apart(self, bfd):
        """Two streams with one identifier reference the state and name no template (#66)."""
        streams = find(bfd, "F-1"), find(bfd, "F-2")
        for stream in streams:
            stream.materialStateReference = find(bfd, "MS-1")
            stream.materialTemplateReference = None
        streams[1].identifier = "F-1"

        (issue,) = _issues(bfd, "pydexpi_process_fractions_read_against_template")

        assert (
            f"Stream (F-1) {streams[0].id}, Stream (F-1) {streams[1].id} reference it"
            in issue.long_description
        )

    """A state holding fraction vectors that no template orders: whether it was never paired
    with a template or its pairing is gone."""

    RULE = "pydexpi_process_fractions_read_against_template"

    def test_the_saved_document_reads_its_one_state_against_a_template(self, bfd):
        assert _issues(bfd, self.RULE) == []

    def test_a_state_no_stream_references(self, bfd):
        find(bfd, "F-1").materialStateReference = None

        (issue,) = _issues(bfd, self.RULE)
        state = find(bfd, "MS-1")
        vectors = [
            find(bfd, identifier).composition.moleFractions[0].id
            for identifier in ("Liquid", "Overall")
        ]
        assert issue.affected_component_ids == [state.id, *vectors]
        assert issue.short_description == (
            "Material State (MS-1) holds fractions no template orders"
        )
        assert "holds 2 fraction vectors, and no stream references it" in issue.long_description
        assert issue.level_of_recommendation is LevelOfRecommendation.RECOMMENDED

    def test_a_state_whose_stream_names_no_template(self, bfd):
        find(bfd, "F-1").materialTemplateReference = None

        (issue,) = _issues(bfd, self.RULE)
        assert (
            "Stream (F-1) references it and names no template, and neither do its ports"
            in issue.long_description
        )

    def test_a_template_without_its_list_orders_nothing(self, bfd):
        """What a lenient load keeps: a template whose required list did not resolve."""
        find(bfd, "MT-1").__dict__["listOfComponents"] = None

        (issue,) = _issues(bfd, self.RULE)
        assert (
            "the template it is paired with, Material Template (MT-1), has no list of components"
            in issue.long_description
        )

    def test_a_port_template_reads_the_state_too(self, bfd):
        """The pairing is the stream's own template *or* a port's: either orders the state."""
        stream = find(bfd, "F-1")
        stream.source.materialTemplateReference = stream.materialTemplateReference
        stream.materialTemplateReference = None

        assert _issues(bfd, self.RULE) == []

    def test_a_state_holding_no_vector_is_not_reported(self, bfd):
        find(bfd, "F-1").materialStateReference = None
        for identifier in ("Liquid", "Overall"):
            find(bfd, identifier).composition = None

        assert _issues(bfd, self.RULE) == []

    def test_the_other_two_material_rules_say_nothing_about_such_a_state(self, bfd):
        """The gap this rule fills: with no template there is no length and no order to check,
        so a vector of any length passes both."""
        find(bfd, "F-1").materialStateReference = None
        vector = find(bfd, "Liquid").composition.moleFractions[0]
        vector.value = vector.value.model_copy(update={"values": [0.5, 0.25, 0.25]})

        assert _issues(bfd, "pydexpi_process_fraction_vector_length") == []
        assert _issues(bfd, "pydexpi_process_shared_state_component_order") == []
        assert len(_issues(bfd, self.RULE)) == 1


class TestPortDelegation:
    """One issue per link, listing every clause it breaks; the clauses themselves are held one
    by one in ``tests/test_toolkits/test_process_hierarchy.py``."""

    RULE = "pydexpi_process_port_delegation_consistent"

    @pytest.fixture
    def chain(self):
        """R-101's product outlet delegated to M-1 inside it, and from there to M-2."""
        return load_fixture("hierarchy_document")

    def test_the_saved_delegations_are_consistent(self, chain):
        assert _issues(chain, self.RULE) == []

    def test_the_source_names_the_deviation_and_that_dexpi_states_none_of_it(self):
        source = RULES[self.RULE].source
        assert "PORT-SUBREFERENCE" in source and "without stating reciprocity" in source

    def test_reciprocity_broken_on_load_is_reported(self, chain, tmp_path):
        """The link one way only, as a document may state it: saved, read back, reported."""
        from pydexpi.loaders import JsonSerializer

        top = find(chain, "F-1").source
        top.subReference = []
        JsonSerializer().save(chain, tmp_path, "one_sided")
        loaded = JsonSerializer().load(tmp_path, "one_sided")

        (issue,) = _issues(loaded, self.RULE)
        delegate, super_port = find(loaded, "M-1-Product"), find(loaded, "F-1").source
        assert issue.affected_component_ids == [delegate.id, super_port.id]
        assert issue.short_description == (
            "Material Port (M-1-Product) does not delegate Material Port (R-101-Product) "
            "consistently: (a) reciprocity"
        )
        assert "does not list it as a sub-port" in issue.long_description
        assert "pyDEXPI's reading" in issue.long_description
        assert "not a DEXPI requirement" in issue.long_description
        assert issue.level_of_recommendation is LevelOfRecommendation.RECOMMENDED

    def test_one_issue_names_every_clause_a_link_breaks(self, chain):
        bottom = find(chain, "M-2-Product")
        bottom.nominalDirection = PortDirection.INLET
        bottom.connectorReference = find(chain, "F-2")

        (issue,) = _issues(chain, self.RULE)

        assert issue.short_description.endswith(": (b) one connection, (d) the same port")
        assert "names Stream (F-2) as its connection" in issue.long_description
        assert "is an Inlet" in issue.long_description

    def test_two_ports_reading_alike_are_named_alike_in_both_descriptions(self, chain):
        """The delegate and its super port share an identifier: both get their ids, in the
        short description and in every message of the long one (#66)."""
        bottom, middle = find(chain, "M-2-Product"), find(chain, "M-1-Product")
        bottom.nominalDirection = PortDirection.INLET
        bottom.connectorReference = find(chain, "F-2")
        bottom.identifier = "M-1-Product"
        names = (
            f"Material Port (M-1-Product) {bottom.id}",
            f"Material Port (M-1-Product) {middle.id}",
        )

        (issue,) = _issues(chain, self.RULE)

        assert issue.short_description.startswith(f"{names[0]} does not delegate {names[1]} ")
        assert issue.long_description.startswith(
            f"{names[0]} names Stream (F-2) as its connection and its super port {names[1]} "
            f"names Stream (F-1); {names[0]} is an Inlet and {names[1]} an Outlet."
        )

    def test_a_port_no_message_prints_adds_no_id(self, chain):
        """A port further up the chain reading like the delegate is named by no message of the
        link, so it qualifies no name (#66)."""
        bottom = find(chain, "M-2-Product")
        bottom.nominalDirection = PortDirection.INLET
        bottom.connectorReference = find(chain, "F-2")
        find(chain, "F-1").source.identifier = "M-2-Product"

        (issue,) = _issues(chain, self.RULE)

        assert bottom.id not in issue.short_description + issue.long_description
        assert issue.short_description.startswith(
            "Material Port (M-2-Product) does not delegate Material Port (M-1-Product) "
        )

    def test_a_connection_reads_the_same_in_every_sentence_of_one_issue(self, chain):
        """The delegate names and ends F-2, which reads like the super port's F-1: F-2 has its
        id in both sentences of clause (b), not in the first only (#66)."""
        bottom, second, first = find(chain, "M-2-Product"), find(chain, "F-2"), find(chain, "F-1")
        bottom.connectorReference = second
        second.source = bottom
        second.identifier = "F-1"

        (issue,) = _issues(chain, self.RULE)

        named, ended = issue.long_description.split(". A delegated")[0].split("; ")
        assert named == (
            f"Material Port (M-2-Product) names Stream (F-1) {second.id} as its connection and "
            f"its super port Material Port (M-1-Product) names Stream (F-1) {first.id}"
        )
        assert ended == (
            f"Material Port (M-2-Product) is the source of Stream (F-1) {second.id}, and a "
            "delegated port ends no connection"
        )

    def test_two_steps_reading_alike_in_clause_c_are_told_apart(self, chain):
        """M-1's port delegated to M-2's, a step inside it: (c), naming two Mixing steps
        that share an identifier (#66)."""
        upper, lower = find(chain, "M-1-Product"), find(chain, "M-2-Product")
        upper_step, lower_step = find(chain, "M-1"), find(chain, "M-2")
        upper.superReference = lower
        lower.subReference = [*(lower.subReference or []), upper]
        lower_step.identifier = "M-1"

        issues = [i for i in _issues(chain, self.RULE) if "(c) downwards" in i.short_description]

        assert any(
            f"Mixing (M-1) {upper_step.id}, which Material Port (M-1-Product) is a port of, is "
            f"not inside Mixing (M-1) {lower_step.id}, which" in i.long_description
            for i in issues
        )

    def test_a_port_reading_like_the_delegate_in_a_cycle_names_it_with_its_id(self, chain):
        """A cycle of three, R-101's port reading like M-2's: the delegate is named with its id
        in the short description and in the loop, as is the port reading like it (#66)."""
        top, bottom = find(chain, "F-1").source, find(chain, "M-2-Product")
        top.superReference = bottom
        bottom.subReference = [*(bottom.subReference or []), top]
        top.identifier = "M-2-Product"

        (issue,) = [
            i
            for i in _issues(chain, self.RULE)
            if i.affected_component_ids == [bottom.id, find(chain, "M-1-Product").id]
        ]

        delegate = f"Material Port (M-2-Product) {bottom.id}"
        assert issue.short_description.startswith(
            f"{delegate} does not delegate Material Port (M-1-Product) "
        )
        assert (
            f"({delegate} -> Material Port (M-1-Product) -> Material Port (M-2-Product) "
            f"{top.id} -> {delegate})" in issue.long_description
        )

    def test_a_listed_port_naming_one_reading_like_the_lister_is_told_apart(self, chain):
        """M-1's port lists M-2's as a sub-port, which names R-101's as its super port,
        reading like M-1's: the two are told apart (#66)."""
        top, middle, bottom = (
            find(chain, "F-1").source,
            find(chain, "M-1-Product"),
            find(chain, "M-2-Product"),
        )
        bottom.superReference = top
        top.identifier = "M-1-Product"

        assert any(
            f"Material Port (M-1-Product) {middle.id} lists Material Port (M-2-Product) as a "
            f"sub-port, but Material Port (M-2-Product) names Material Port (M-1-Product) "
            f"{top.id} as its super port" in i.long_description
            for i in _issues(chain, self.RULE)
        )

    def test_a_delegate_above_its_super_port_and_a_cycle(self, chain):
        top, middle = find(chain, "F-1").source, find(chain, "M-1-Product")
        top.superReference = middle
        middle.subReference.append(top)

        issues = _issues(chain, self.RULE)

        assert any("(c) downwards" in i.short_description for i in issues)
        assert sum("(e) no cycle" in i.short_description for i in issues) == 2

    def test_a_missing_connection_on_both_ports_is_the_mandatory_rules(self, chain):
        for port in model_ports(chain.conceptualModel):
            if port.identifier.endswith("-Product"):
                port.__dict__["connectorReference"] = None

        assert _issues(chain, self.RULE) == []
        assert len(_issues(chain, "pydexpi_mandatory_attribute_has_value")) == 3


class TestDrawnInsideParent:
    """The drawn nesting of the blocks against the step hierarchy."""

    RULE = "pydexpi_process_step_drawn_inside_parent"

    @pytest.fixture
    def nested(self):
        return load_fixture("drawn_hierarchy")

    def _block(self, model, identifier: str):
        from pydexpi.toolkits.diagram_toolkit import get_representation_group_of_object
        from pydexpi.toolkits.process_drawing import own_usage

        return own_usage(get_representation_group_of_object(model, find(model, identifier)))

    def test_the_saved_nested_blocks_are_inside_their_parents(self, nested):
        assert _issues(nested, self.RULE) == []

    def test_the_source_says_it_is_a_convention_and_not_dexpi(self):
        rule = RULES[self.RULE]
        assert rule.source.startswith("pyDEXPI drawing convention")
        assert rule.applies_to.__name__ == "EngineeringModel"

    @pytest.fixture
    def two_deep(self):
        """The reactor and the mixing section inside it, without the mixer inside that."""
        return load_fixture("drawn_hierarchy_two_deep")

    def test_a_block_reaching_outside_its_parents_is_reported_with_the_move_back(self, two_deep):
        nested = two_deep
        self._block(nested, "M-1").position.x += 40.0

        (issue,) = _issues(nested, self.RULE)

        mixing, reactor = find(nested, "M-1"), find(nested, "R-101")
        assert issue.affected_component_ids == [mixing.id, reactor.id]
        assert "is not inside the block of" in issue.short_description
        # 60 wide about x = 140 reaches 170; the reactor's block ends at 160.
        assert "reaches 10 outside" in issue.long_description
        assert "dx=-10, dy=0" in issue.long_description
        assert "not a DEXPI requirement" in issue.long_description

    def test_two_steps_reading_alike_are_told_apart(self, nested):
        """The mixer and the mixing section it is in, both Mixing, share an identifier: both
        get their ids (#66)."""
        mixing, mixer = find(nested, "M-1"), find(nested, "M-2")
        self._block(nested, "M-2").scaleX = 10.0
        mixer.identifier = "M-1"

        (issue,) = _issues(nested, self.RULE)

        assert issue.short_description == (
            f"The block of Mixing (M-1) {mixer.id} is not inside the block of Mixing (M-1) "
            f"{mixing.id}, the step it is in"
        )

    def test_a_block_flush_with_its_parents_side_is_inside_it(self, two_deep):
        self._block(two_deep, "M-1").position.x += 30.0

        assert _issues(two_deep, self.RULE) == []

    def test_a_block_larger_than_its_parents_has_no_move_to_offer(self, nested):
        self._block(nested, "M-2").scaleX = 10.0

        (issue,) = _issues(nested, self.RULE)

        assert issue.affected_component_ids[0] == find(nested, "M-2").id
        assert "no move brings it inside" in issue.long_description

    def test_a_block_inside_one_it_is_not_in_names_the_innermost(self, nested):
        """Moved out of its parent in the model, and left where it was on the sheet: inside
        M-1's block and the reactor's, of which the smaller is named."""
        mixing, mixer = find(nested, "M-1"), find(nested, "M-2")
        mixing.subProcessSteps.remove(mixer)
        nested.conceptualModel.processSteps.append(mixer)

        (issue,) = _issues(nested, self.RULE)

        assert issue.affected_component_ids == [mixer.id, mixing.id]
        assert "lies inside the block of" in issue.short_description

    def test_two_blocks_drawn_as_one_box_hold_neither_the_other(self, nested):
        separator, sink = self._block(nested, "S-101"), self._block(nested, "SNK-1")
        sink.shape = separator.shape
        sink.position.x, sink.position.y = separator.position.x, separator.position.y

        assert _issues(nested, self.RULE) == []

    def test_an_undrawn_step_and_a_model_without_a_diagram_are_not_measured(self, nested):
        from pydexpi.toolkits.process_drawing import containment_problems

        nested.diagram = None

        assert containment_problems(nested) == []
        assert _issues(load_fixture("hierarchy_document"), self.RULE) == []


CORPUS = {
    "co2": (
        CO2 / "CO2TerminalExample.xml",
        {
            "connection_ports_agree": 13,
            "stream_direction": 8,
            "port_delegation_consistent": 5,
            "fractions_read_against_template": 1,
        },
    ),
    "co2-corrected": (
        CO2 / "CO2TerminalExample-corrected.xml",
        {
            "connection_ports_agree": 13,
            "stream_direction": 8,
            "port_delegation_consistent": 5,
            "fractions_read_against_template": 1,
        },
    ),
    "te": (TE / "TennesseeEastman-vpd-enriched.xml", {"fractions_read_against_template": 1}),
    "te-corrected": (
        TE / "TennesseeEastman-vpd-enriched-corrected.xml",
        {"fractions_read_against_template": 1},
    ),
    "bpmn": (BPMN, {"port_delegation_consistent": 18, "fractions_read_against_template": 1}),
    "synthetic-xml": (SYNTHETIC / "synthetic_process.xml", {}),
    "synthetic-json": (SYNTHETIC / "synthetic_process.json", {}),
    "reference-pid": (DATA_DIR / "reference_pid.xml", {}),
    "reference-pid-2.0.1": (SYNTHETIC / "reference_pid.xml", {}),
}


@pytest.mark.parametrize(("path", "expected"), CORPUS.values(), ids=CORPUS.keys())
def test_the_corpus(path, expected):
    counts: dict[str, int] = {}
    for issue in validate(_load(path)):
        if issue.applied_rule_id in RULES:
            name = issue.applied_rule_id.removeprefix("pydexpi_process_")
            counts[name] = counts.get(name, 0) + 1
    assert counts == expected


#: Per file: its delegation links (ports naming a super port), the links the rule reports, and
#: how often each clause of the invariant is broken (see the module docstring).
DELEGATION = {
    "co2": (CO2 / "CO2TerminalExample.xml", 8, 5, {"a": 3, "d": 2}),
    "co2-corrected": (CO2 / "CO2TerminalExample-corrected.xml", 11, 5, {"a": 3, "d": 2}),
    "te": (TE / "TennesseeEastman-vpd-enriched.xml", 0, 0, {}),
    "te-corrected": (TE / "TennesseeEastman-vpd-enriched-corrected.xml", 0, 0, {}),
    "bpmn": (BPMN, 18, 18, {"b": 36, "d": 18}),
    "synthetic-xml": (SYNTHETIC / "synthetic_process.xml", 1, 0, {}),
    "synthetic-json": (SYNTHETIC / "synthetic_process.json", 1, 0, {}),
}


@pytest.mark.parametrize(
    ("path", "links", "reported", "clauses"), DELEGATION.values(), ids=DELEGATION.keys()
)
def test_the_delegation_clauses_each_file_breaks(path, links, reported, clauses):
    process_model = _load(path).conceptualModel
    delegates = [
        port
        for port in model_ports(process_model)
        if port.__dict__.get("superReference") is not None
    ]
    problems = delegation_problems(process_model)
    counts: dict[str, int] = {}
    for problem in problems:
        counts[problem.clause] = counts.get(problem.clause, 0) + 1

    assert len(delegates) == links
    assert len({(id(p.port), id(p.super_port)) for p in problems}) == reported
    assert counts == clauses


def test_co2_delegates_without_any_connection_are_not_this_rules():
    """Three of the CO2 terminal's delegates name no connection, under super ports that name
    none either (the loader had nothing to derive): they agree, so (b) holds, and each is one of
    the file's ports without its mandatory ``connectorReference``."""
    process_model = _load(CO2 / "CO2TerminalExample-corrected.xml").conceptualModel
    stranded = [
        port
        for port in model_ports(process_model)
        if port.__dict__.get("superReference") is not None
        and port.__dict__.get("connectorReference") is None
    ]

    assert len(stranded) == 3
    assert all(port.superReference.__dict__.get("connectorReference") is None for port in stranded)
    for_the_connection = {
        id(problem.port) for problem in delegation_problems(process_model) if problem.clause == "b"
    }
    assert not for_the_connection & {id(port) for port in stranded}


def test_bpmn_delegates_are_the_inside_face_of_their_super_port():
    """What the 18 issues have in common, read off the model: every delegate is the end of a
    stream of its own, which is not its super port's, and faces the other way."""
    process_model = _load(BPMN).conceptualModel
    ends = {
        id(connection.__dict__.get(end)): connection
        for connection in process_model.processConnections
        for end in ("source", "target")
    }
    delegates = [
        port
        for port in model_ports(process_model)
        if port.__dict__.get("superReference") is not None
    ]

    assert len(delegates) == 18
    for delegate in delegates:
        super_port = delegate.superReference
        assert ends[id(delegate)] is delegate.connectorReference
        assert delegate.connectorReference is not super_port.connectorReference
        assert {delegate.nominalDirection, super_port.nominalDirection} == {
            PortDirection.INLET,
            PortDirection.OUTLET,
        }
        assert any(listed is delegate for listed in super_port.subReference)


#: Per file: the state the rule reports, how many values its one vector holds, and why
#: nothing orders them (see the module docstring).
UNORDERED = {
    "co2": (
        CO2 / "CO2TerminalExample.xml",
        "FeedState",
        46,
        "references it and names no template, and neither do its ports",
    ),
    "co2-corrected": (
        CO2 / "CO2TerminalExample-corrected.xml",
        "FeedState",
        46,
        "has no list of components",
    ),
    "te": (
        TE / "TennesseeEastman-vpd-enriched.xml",
        "MaterialState1",
        8,
        "references it and names no template, and neither do its ports",
    ),
    "bpmn": (BPMN, "9", 8, "no stream references it"),
}


@pytest.mark.parametrize(
    ("path", "state_identifier", "values", "why"), UNORDERED.values(), ids=UNORDERED.keys()
)
def test_the_fractions_no_template_orders_in_each_file(path, state_identifier, values, why):
    model = _load(path)
    (issue,) = _issues(model, "pydexpi_process_fractions_read_against_template")
    (state,) = [
        state
        for state in model.conceptualModel.materialStates
        if state.id == issue.affected_component_ids[0]
    ]
    (vector,) = fraction_vectors(state)

    # By its identifier, or by its id where the file gives it none (Tennessee Eastman).
    assert (state.__dict__.get("identifier") or state.id) == state_identifier
    assert vector.length == values
    assert issue.affected_component_ids == [state.id, vector.qualified_value.id]
    assert "holds 1 fraction vector, and" in issue.long_description
    assert why in issue.long_description


@pytest.mark.parametrize(
    ("path", "paired"), [(BPMN, 11), (SYNTHETIC / "synthetic_process.xml", 1)], ids=["bpmn", "syn"]
)
def test_the_material_rules_run_on_real_pairings(path, paired):
    process_model = _load(path).conceptualModel
    orders = [state_component_order(process_model, s) for s in process_model.materialStates]
    assert sum(ids is not None for ids, _conflicts in orders) == paired
    assert all(not conflicts for _ids, conflicts in orders)
