"""Tests for the display name resolver."""

import inspect

import pytest

from pydexpi.loaders.public import load_xml_file
from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes.pydexpi_classes import (
    ActuatingSystem,
    BallValve,
    CentrifugalPump,
    Chamber,
    GlobeValve,
    InstrumentationLoopFunction,
    Nozzle,
    Pipe,
    PipingNetworkSegment,
    PipingNetworkSystem,
    ProcessInstrumentationFunction,
    SignalConveyingFunction,
    SignalOffPageConnector,
    Tank,
    Undefined,
)
from pydexpi.query import QueryEngine
from pydexpi.query.errors import AmbiguousTagError
from pydexpi.toolkits.display_name import (
    DISPLAY_NAME_RESOLVERS,
    combine_name_and_tag,
    get_display_name,
    get_relationship_display_name,
    get_tag,
    humanize_class_name,
    instrument_tag,
    referenced_object_name,
)


class TestCombineNameAndTag:
    """Tests for the combine_name_and_tag helper."""

    def test_both_values(self):
        """Both values are combined with parentheses."""
        assert combine_name_and_tag("Feed Pump", "P-4712") == "Feed Pump (P-4712)"

    def test_name_only(self):
        """A missing tag yields the bare name."""
        assert combine_name_and_tag("Feed Pump", None) == "Feed Pump"

    def test_tag_only(self):
        """A missing name yields the bare tag, without parentheses."""
        assert combine_name_and_tag(None, "P-4712") == "P-4712"

    def test_neither_value(self):
        """Two missing values yield None."""
        assert combine_name_and_tag(None, None) is None

    def test_identical_values_not_repeated(self):
        """Identical name and tag are shown only once."""
        assert combine_name_and_tag("Feed Pump", "Feed Pump") == "Feed Pump"

    def test_empty_strings_ignored(self):
        """Empty and whitespace-only strings are treated as missing."""
        assert combine_name_and_tag("", "   ") is None
        assert combine_name_and_tag("", "P-4712") == "P-4712"

    def test_values_are_stripped(self):
        """Surrounding whitespace is removed from both values."""
        assert combine_name_and_tag("  Feed Pump ", " P-4712 ") == "Feed Pump (P-4712)"

    def test_non_string_values_ignored(self):
        """Non-string values such as the Undefined sentinel are ignored."""
        assert combine_name_and_tag(Undefined(), "P-4712") == "P-4712"

    def test_capitalization_preserved(self):
        """Original identifier capitalization is preserved."""
        assert combine_name_and_tag("Ball Valve", "73KH12") == "Ball Valve (73KH12)"


class TestHumanizeClassName:
    """Tests for the humanize_class_name helper."""

    def test_splits_camel_case(self):
        """CamelCase class names are split into words."""
        assert humanize_class_name("CentrifugalPump") == "Centrifugal Pump"

    def test_keeps_acronym_runs_together(self):
        """An acronym run is kept together as one word."""
        assert humanize_class_name("PIDController") == "PID Controller"

    def test_single_word_unchanged(self):
        """A single-word class name is returned unchanged."""
        assert humanize_class_name("Nozzle") == "Nozzle"

    def test_many_words(self):
        """Longer class names are split at every boundary."""
        assert (
            humanize_class_name("FlowInPipeOffPageConnector") == "Flow In Pipe Off Page Connector"
        )

    def test_digits_start_new_word(self):
        """A digit-to-uppercase boundary starts a new word."""
        assert humanize_class_name("Type2Valve") == "Type2 Valve"


class TestGetDisplayNameByType:
    """Tests for the type-specific display name mappings."""

    def test_equipment_with_tag(self):
        """Equipment is named by its tagName."""
        assert get_display_name(CentrifugalPump(tagName="P4711")) == "Centrifugal Pump (P4711)"

    def test_equipment_without_tag(self):
        """Equipment without a tag falls back to the class name."""
        assert get_display_name(Tank()) == "Tank"

    def test_piping_component_with_name_and_number(self):
        """A piping component prefers its name over its number."""
        component = BallValve(pipingComponentName="73KH12", pipingComponentNumber="C4")
        assert get_display_name(component) == "Ball Valve (73KH12)"

    def test_piping_component_with_number_only(self):
        """A piping component falls back to its number."""
        assert get_display_name(GlobeValve(pipingComponentNumber="C1")) == "Globe Valve (C1)"

    def test_nozzle_with_sub_tag_name(self):
        """A nozzle is named by its subTagName."""
        assert get_display_name(Nozzle(subTagName="N1")) == "Nozzle (N1)"

    def test_piping_network_segment(self):
        """A piping network segment is named by its segmentNumber."""
        segment = PipingNetworkSegment(segmentNumber="S3")
        assert get_display_name(segment) == "Piping Network Segment (S3)"

    def test_piping_network_system(self):
        """A piping network system is named by its lineNumber."""
        system = PipingNetworkSystem(lineNumber="47121")
        assert get_display_name(system) == "Piping Network System (47121)"

    def test_instrumentation_loop_function(self):
        """An instrumentation loop function is named by its function number."""
        function = InstrumentationLoopFunction(instrumentationLoopFunctionNumber="4712.01")
        assert get_display_name(function) == "Instrumentation Loop Function (4712.01)"

    def test_actuating_system(self):
        """An actuating system is named by its system number."""
        system = ActuatingSystem(actuatingSystemNumber="PV4712.02")
        assert get_display_name(system) == "Actuating System (PV4712.02)"

    def test_signal_off_page_connector(self):
        """A signal off-page connector is named by its connector number."""
        connector = SignalOffPageConnector(signalConnectorNumber="47")
        assert get_display_name(connector) == "Signal Off Page Connector (47)"

    def test_signal_conveying_function(self):
        """A signal conveying function is named by its signal point number."""
        function = SignalConveyingFunction(signalPointNumber="3")
        assert get_display_name(function) == "Signal Conveying Function (3)"

    def test_generic_sub_tag_name_fallback(self):
        """An unregistered type still resolves via the generic tag sweep."""
        assert get_display_name(Chamber(subTagName="Chamber 1")) == "Chamber (Chamber 1)"


class TestGetDisplayNameFallbacks:
    """Tests for the fallback rules of get_display_name."""

    def test_undefined_sentinel_treated_as_absent(self):
        """The Undefined sentinel is not rendered into the display name."""
        pump = CentrifugalPump(tagName=Undefined())
        assert get_display_name(pump) == "Centrifugal Pump"

    def test_empty_tag_treated_as_absent(self):
        """A blank tag is ignored rather than producing empty parentheses."""
        assert get_display_name(Tank(tagName="   ")) == "Tank"

    def test_readable_id_used_as_fallback(self):
        """An author-supplied id is used when no naming attribute exists."""
        assert get_display_name(Pipe(id="Pipe1")) == "Pipe (Pipe1)"

    def test_generated_uuid_id_omitted(self):
        """An auto-generated uuid id is not used as an identifier."""
        pipe = Pipe()
        assert pipe.id.startswith("id_")
        assert get_display_name(pipe) == "Pipe"

    def test_never_empty(self):
        """A display name is always non-empty."""
        assert get_display_name(Pipe()) != ""

    def test_never_serializes_the_object(self):
        """The fallback never serialises the full object."""
        assert "=" not in get_display_name(Pipe())

    def test_deterministic(self):
        """Repeated calls return the same value."""
        pump = CentrifugalPump(tagName="P4711")
        assert get_display_name(pump) == get_display_name(pump)

    def test_tag_equal_to_class_name_not_repeated(self):
        """A tag identical to the class name is not repeated."""
        assert get_display_name(Tank(tagName="Tank")) == "Tank"


class TestGetTag:
    """Tests for get_tag, the tag part of the display name without the id fallback."""

    def test_type_specific_attribute(self):
        """The registered resolver attribute is the tag."""
        assert get_tag(Nozzle(subTagName="N1")) == "N1"
        assert get_tag(PipingNetworkSegment(segmentNumber="S1")) == "S1"

    def test_resolver_order_wins(self):
        """A piping component's name is preferred over its number, as in the caption."""
        valve = BallValve(pipingComponentName="Inlet valve", pipingComponentNumber="V-1")
        assert get_tag(valve) == "Inlet valve"

    def test_generic_fallback(self):
        """Unregistered classes use the generic tag attributes."""
        assert get_tag(Chamber(subTagName="Chamber 1")) == "Chamber 1"

    def test_readable_id_is_not_a_tag(self):
        """Unlike get_display_name, an author-supplied id is never returned."""
        assert get_tag(Pipe(id="Pipe1")) is None

    def test_unset_values_are_not_tags(self):
        """Undefined and blank values read as no tag, not as an empty string."""
        assert get_tag(CentrifugalPump(tagName=Undefined())) is None
        assert get_tag(Tank(tagName="   ")) is None

    def test_value_is_stripped(self):
        """Surrounding whitespace is not part of the tag."""
        assert get_tag(Tank(tagName=" T4750 ")) == "T4750"

    def test_display_name_is_built_on_it(self):
        """get_display_name shows exactly the tag get_tag resolves."""
        pump = CentrifugalPump(tagName="P4711")
        assert get_display_name(pump) == f"Centrifugal Pump ({get_tag(pump)})"


class TestGetRelationshipDisplayName:
    """Tests for the captions of collapsed relationships."""

    def test_measuring_line_function(self):
        """A measuring line reads as a measurement."""
        assert get_relationship_display_name("MeasuringLineFunction") == "Measurement"

    def test_signal_conveying_function(self):
        """A signal conveying function reads as a signal."""
        assert get_relationship_display_name("SignalConveyingFunction") == "Signal"

    def test_operated_valve_reference(self):
        """An operated valve reference reads as an actuation."""
        assert get_relationship_display_name("OperatedValveReference") == "Actuation"

    def test_direct_piping_connection(self):
        """A direct piping connection reads as a direct connection."""
        assert get_relationship_display_name("DirectPipingConnection") == "Direct connection"

    def test_pipe_uses_the_line_number(self):
        """A pipe is identified by the line number merged in from its system."""
        attributes = {"lineNumber": "47121", "segmentNumber": "S1"}
        assert get_relationship_display_name("Pipe", attributes) == "Pipe (47121)"

    def test_pipe_without_attributes(self):
        """A pipe without any attributes falls back to the bare term."""
        assert get_relationship_display_name("Pipe") == "Pipe"

    def test_pipe_with_unusable_line_number(self):
        """Blank and non-string line numbers are treated as absent."""
        assert get_relationship_display_name("Pipe", {"lineNumber": "   "}) == "Pipe"
        assert get_relationship_display_name("Pipe", {"lineNumber": Undefined()}) == "Pipe"

    def test_identifier_is_ignored_for_fixed_terms(self):
        """Classes registered without attributes never gain an identifier."""
        attributes = {"lineNumber": "47121", "signalPointNumber": "3"}
        assert get_relationship_display_name("SignalConveyingFunction", attributes) == "Signal"

    def test_unregistered_label(self):
        """A class that is not collapsed to an edge has no relationship caption."""
        assert get_relationship_display_name("BallValve") is None

    def test_subclass_resolves_through_the_inheritance_chain(self):
        """An unregistered subclass resolves via its labels chain."""
        inheritance = "SpecialPipe:Pipe:PipingConnection"
        caption = get_relationship_display_name("SpecialPipe", {"lineNumber": "47121"}, inheritance)
        assert caption == "Pipe (47121)"

    def test_own_entry_wins_over_base_class(self):
        """MeasuringLineFunction keeps its term despite inheriting from SignalConveyingFunction."""
        inheritance = "MeasuringLineFunction:SignalConveyingFunction:ConceptualObject"
        assert get_relationship_display_name("MeasuringLineFunction", {}, inheritance) == (
            "Measurement"
        )

    def test_node_captions_are_unaffected(self):
        """Nodes keep the class-name caption even for collapsible classes."""
        assert get_display_name(Pipe(id="Pipe1")) == "Pipe (Pipe1)"
        assert get_display_name(SignalConveyingFunction(signalPointNumber="3")) == (
            "Signal Conveying Function (3)"
        )


def test_humanize_class_name_is_cached():
    """It runs once per object when captions are built, so repeated names are cache hits."""
    humanize_class_name.cache_clear()
    humanize_class_name("CentrifugalPump")
    humanize_class_name("CentrifugalPump")
    info = humanize_class_name.cache_info()
    assert (info.hits, info.misses) == (1, 1)


class TestDeviceTypeIsACaptionNotATag:
    """``deviceTypeName`` holds a device type that many objects share ("Electric")."""

    def test_get_tag_ignores_it(self):
        from pydexpi.pydexpi_classes.pydexpi_classes import ControlledActuator, Transmitter

        assert get_tag(Transmitter(deviceTypeName="Electric")) is None
        assert get_tag(ControlledActuator(deviceTypeName="Spring-diaphragm")) is None

    def test_sub_tag_still_wins(self):
        from pydexpi.pydexpi_classes.pydexpi_classes import Transmitter

        transmitter = Transmitter(subTagName="PT1", deviceTypeName="Electric")
        assert get_tag(transmitter) == "PT1"
        assert get_display_name(transmitter) == "Transmitter (PT1)"

    def test_caption_falls_back_to_it_before_the_id(self):
        from pydexpi.pydexpi_classes.pydexpi_classes import ControlledActuator, Transmitter

        assert get_display_name(Transmitter(deviceTypeName="Electric")) == "Transmitter (Electric)"
        assert (
            get_display_name(ControlledActuator(id="CA1", deviceTypeName="Spring-diaphragm"))
            == "Controlled Actuator (Spring-diaphragm)"
        )


class TestInstrumentTag:
    """The loop tag a P&ID prints for an instrumentation function."""

    @staticmethod
    def _function(category=None, functions=None, number=None):
        return ProcessInstrumentationFunction(
            processInstrumentationFunctionCategory=category,
            processInstrumentationFunctions=functions,
            processInstrumentationFunctionNumber=number,
        )

    def test_letters_hyphen_number(self):
        assert instrument_tag(self._function("P", "ICSA", "4712.02")) == "PICSA-4712.02"

    def test_differs_from_get_tag_by_the_letters(self):
        function = self._function("P", "I", "4712.01")
        assert get_tag(function) == "4712.01"
        assert instrument_tag(function) == "PI-4712.01"

    def test_missing_parts_are_left_out(self):
        assert instrument_tag(self._function(None, None, "13")) == "13"
        assert instrument_tag(self._function("T", None, "13")) == "T-13"
        assert instrument_tag(self._function("T", "I", None)) == "TI"
        assert instrument_tag(self._function()) is None

    def test_undefined_and_blank_count_as_missing(self):
        assert instrument_tag(self._function(Undefined(), "  ", " 7 ")) == "7"


#: The DEXPI 2.0 process base classes that declare ``identifier``.
PROCESS_IDENTIFIER_BASES = (
    "ProcessStep",
    "Port",
    "ProcessConnection",
    "ProcessStepDetail",
    "MaterialTemplate",
    "MaterialState",
    "MaterialStateType",
    "MaterialComponent",
    "InstrumentationActivity",
    "InstrumentationSystemActivity",
)


class TestProcessObjectsAreNamedByIdentifier:
    """A process object's ``identifier`` is its tag; its free-text ``label`` is a caption only."""

    @pytest.mark.parametrize("class_name", PROCESS_IDENTIFIER_BASES)
    def test_every_process_base_declaring_identifier_resolves_it(self, class_name):
        cls = getattr(pydexpi_classes, class_name)
        assert "identifier" in inspect.get_annotations(cls)
        assert (cls, ("identifier",)) in DISPLAY_NAME_RESOLVERS

    def test_no_other_class_declares_identifier(self):
        """A base a regeneration adds would otherwise stay unnamed without anyone noticing."""
        declaring = {
            name
            for name, cls in vars(pydexpi_classes).items()
            if isinstance(cls, type) and "identifier" in inspect.get_annotations(cls)
        }
        assert declaring == set(PROCESS_IDENTIFIER_BASES)

    def test_no_plant_class_derives_from_a_process_base(self):
        """Why the process entries cannot change a P&ID object's tag, wherever they sit."""
        process_bases = tuple(getattr(pydexpi_classes, name) for name in PROCESS_IDENTIFIER_BASES)
        plant_bases = tuple(
            cls for cls, _ in DISPLAY_NAME_RESOLVERS if not issubclass(cls, process_bases)
        )
        for cls in vars(pydexpi_classes).values():
            if isinstance(cls, type) and issubclass(cls, process_bases):
                assert not issubclass(cls, plant_bases), cls.__name__

    def test_identifier_is_the_tag(self):
        step = pydexpi_classes.Pumping(identifier="P-101", label="Feed pump")
        assert get_tag(step) == "P-101"
        assert get_display_name(step) == "Pumping (P-101)"

    def test_subclass_of_a_base_resolves(self):
        flow = pydexpi_classes.MechanicalEnergyFlow.model_construct(identifier="W1")
        assert get_tag(flow) == "W1"
        assert get_display_name(flow) == "Mechanical Energy Flow (W1)"

    def test_label_is_a_caption_but_never_a_tag(self):
        """A lenient load builds objects without their mandatory identifier; the label helps."""
        step = pydexpi_classes.Pumping.model_construct(label="Feed pump")
        assert get_tag(step) is None
        assert get_display_name(step) == "Pumping (Feed pump)"

    def test_blank_identifier_falls_back_to_the_label(self):
        step = pydexpi_classes.Pumping(identifier="  ", label="Feed pump")
        assert get_tag(step) is None
        assert get_display_name(step) == "Pumping (Feed pump)"


class TestMaterialComponentsAreNamedByWhatIdentifiesThem:
    """A component's ``identifier`` is optional, and other attributes tell components apart
    too: a pure one by its IUPAC name and ChEBI identifier,
    a custom one by its project reference. Without an identifier, one of those is its tag, so
    a message names the component by it and not by its generated id."""

    def test_a_pure_component_by_its_iupac_name_then_its_chebi_identifier(self):
        named = pydexpi_classes.PureMaterialComponent(
            iUPAC_identifier="oxidane", chEBI_identifier="CHEBI:15377"
        )
        numbered = pydexpi_classes.PureMaterialComponent(chEBI_identifier="CHEBI:15377")

        assert get_tag(named) == "oxidane"
        assert referenced_object_name(named) == "Pure Material Component (oxidane)"
        assert get_tag(numbered) == "CHEBI:15377"
        assert referenced_object_name(numbered) == "Pure Material Component (CHEBI:15377)"

    def test_a_custom_component_by_its_project_reference(self):
        component = pydexpi_classes.CustomMaterialComponent(projectReference="PSEUDO-1")
        assert get_tag(component) == "PSEUDO-1"
        assert referenced_object_name(component) == "Custom Material Component (PSEUDO-1)"

    def test_the_identifier_still_comes_first(self):
        pure = pydexpi_classes.PureMaterialComponent(
            identifier="H2O", iUPAC_identifier="oxidane", chEBI_identifier="CHEBI:15377"
        )
        custom = pydexpi_classes.CustomMaterialComponent(
            identifier="C7+", projectReference="PSEUDO-1"
        )
        assert (get_tag(pure), get_tag(custom)) == ("H2O", "C7+")

    def test_blank_and_undefined_values_are_passed_over(self):
        component = pydexpi_classes.PureMaterialComponent(
            identifier="  ", iUPAC_identifier=Undefined(), chEBI_identifier="CHEBI:15377"
        )
        assert get_tag(component) == "CHEBI:15377"

    def test_an_identifying_attribute_is_a_tag_and_a_label_is_not(self):
        """What identifies a component names it without its id; a label, which any two
        components may share, is a caption beside which the id still has to stand."""
        identified = pydexpi_classes.PureMaterialComponent(
            label="Water", chEBI_identifier="CHEBI:15377"
        )
        labelled = pydexpi_classes.PureMaterialComponent(label="Water")

        assert referenced_object_name(identified) == "Pure Material Component (CHEBI:15377)"
        assert get_tag(labelled) is None
        assert referenced_object_name(labelled) == f"Pure Material Component (Water) {labelled.id}"

    def test_a_component_that_says_nothing_keeps_its_id(self):
        component = pydexpi_classes.CustomMaterialComponent()
        assert get_tag(component) is None
        assert referenced_object_name(component) == f"Custom Material Component {component.id}"

    def test_the_rows_name_the_attributes_process_materials_identifies_by(self):
        """One definition of what identifies a component, read here against the other: the
        resolver's rows hold exactly the attributes ``process_materials`` compares, so a
        component identified by them is one a message can name."""
        from pydexpi.toolkits.process_materials import (
            CUSTOM_IDENTIFYING_ATTRIBUTES,
            PURE_IDENTIFYING_ATTRIBUTES,
        )

        rows = dict(DISPLAY_NAME_RESOLVERS)
        assert set(rows[pydexpi_classes.PureMaterialComponent]) == set(PURE_IDENTIFYING_ATTRIBUTES)
        assert set(rows[pydexpi_classes.CustomMaterialComponent]) == set(
            CUSTOM_IDENTIFYING_ATTRIBUTES
        )
        assert rows[pydexpi_classes.PureMaterialComponent][0] == "identifier"
        assert rows[pydexpi_classes.CustomMaterialComponent][0] == "identifier"

    def test_the_subclass_rows_come_before_their_base(self):
        """Rows are matched in order with ``isinstance``, so a base listed first would win."""
        classes = [cls for cls, _attributes in DISPLAY_NAME_RESOLVERS]
        base = classes.index(pydexpi_classes.MaterialComponent)
        assert classes.index(pydexpi_classes.PureMaterialComponent) < base
        assert classes.index(pydexpi_classes.CustomMaterialComponent) < base

    def test_a_component_is_found_by_what_identifies_it(self):
        """The query index keys on the tag, so a component made from a ChEBI identifier alone
        is found by it."""
        from pydexpi.pydexpi_classes import EngineeringModel

        water = pydexpi_classes.PureMaterialComponent(chEBI_identifier="CHEBI:15377")
        model = EngineeringModel(
            conceptualModel=pydexpi_classes.ProcessModel(materialComponents=[water])
        )
        assert QueryEngine(model).get_by_tag("CHEBI:15377") is water

    def test_no_corpus_component_changes_its_name(self, data_dir):
        """Every component of the three process exports that hold any has an identifier, so
        each is tagged by it, as before."""
        for path in (
            data_dir
            / "dexpi_process_examples"
            / "CO2 sequestration plant - Oslo"
            / "CO2TerminalExample-corrected.xml",
            data_dir / "exports" / "bpmn2dexpi" / "process-model-dexpi.xml",
            data_dir / "dexpi_2_0_1" / "synthetic_process.xml",
        ):
            components = load_xml_file(path, strict=False).conceptualModel.materialComponents
            assert components
            assert [get_tag(component) for component in components] == [
                component.identifier for component in components
            ]


class TestProcessModelTags:
    """Process identifiers are not unique in real files, and ``get_by_tag`` says so."""

    def test_tennessee_eastman_streams_are_found_by_identifier(self, data_dir):
        engine = QueryEngine(
            load_xml_file(
                data_dir
                / "dexpi_process_examples"
                / "Tennessee Eastman - Semantum export"
                / "TennesseeEastman-vpd-enriched-corrected.xml",
                strict=False,
            )
        )
        stream = engine.get_by_tag("13")
        assert type(stream).__name__ == "Stream"
        assert get_display_name(stream) == "Stream (13)"

    def test_bpmn_streams_and_states_share_their_numbers(self, data_dir):
        engine = QueryEngine(
            load_xml_file(data_dir / "exports" / "bpmn2dexpi" / "process-model-dexpi.xml")
        )
        assert sorted(type(obj).__name__ for obj in engine.find_by_tag("1")) == [
            "MaterialState",
            "Stream",
        ]
        with pytest.raises(AmbiguousTagError):
            engine.get_by_tag("1")

    def test_a_copied_identifier_is_ambiguous(self, data_dir):
        """The CO2 terminal's ``pXylene`` component carries the identifier ``oXylene``."""
        engine = QueryEngine(
            load_xml_file(
                data_dir
                / "dexpi_process_examples"
                / "CO2 sequestration plant - Oslo"
                / "CO2TerminalExample-corrected.xml",
                strict=False,
            )
        )
        assert sorted(obj.id for obj in engine.find_by_tag("oXylene")) == ["oXylene", "pXylene"]
        with pytest.raises(AmbiguousTagError):
            engine.get_by_tag("oXylene")


class TestReferencedObjectName:
    """How a message names an object it mentions; moved here from validation."""

    def test_a_numbered_loop_is_its_display_name(self):
        loop = InstrumentationLoopFunction(instrumentationLoopFunctionNumber="4712.01")
        assert referenced_object_name(loop) == "Instrumentation Loop Function (4712.01)"

    def test_an_unnumbered_loop_keeps_its_minted_id(self):
        """The message is the only pointer to it, so the id stays in it."""
        loop = InstrumentationLoopFunction()
        assert referenced_object_name(loop) == f"Instrumentation Loop Function {loop.id}"

    def test_the_validation_module_re_exports_it(self):
        from pydexpi.validation.rules import _naming

        assert _naming.referenced_object_name is referenced_object_name
