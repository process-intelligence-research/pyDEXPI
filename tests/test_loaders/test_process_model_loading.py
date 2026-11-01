"""Regression tests for loading DEXPI *process* models.

Every fixture the XML loader was built against is a `Plant/PlantModel`. Process models exercise
paths that plant models never reach, and each test here pins one of them:

- `Stream` and `Port` reference each other through attributes that are both *required*, so a
  process model always contains a reference cycle the loader has to break.
- Real process exports omit attributes the DEXPI model makes mandatory, most of all `Identifier`.
"""

import warnings
from pathlib import Path

import pytest
from pydantic import ValidationError

from pydexpi.loaders.compat import ConversionRefusedError
from pydexpi.loaders.error_registry import ErrorRegistry
from pydexpi.loaders.tree_ref_base.loader import ElementBuilder
from pydexpi.loaders.xml_parsing import parse_xml_string
from pydexpi.loaders.xml_serializer import DexpiXmlDeserializationElement, DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Composition,
    MaterialPort,
    MaterialStateType,
    MaterialTemplate,
    PhysicalQuantity,
    PhysicalQuantityVector,
    Port,
    ProcessModel,
    QualifiedValue,
    RatioUnit,
    Stream,
    Undefined,
)
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

# A Stream whose source and target are two Ports, each of which points back at the Stream. All
# three references are required, so no ordering composes every object with its references ready.
CYCLIC_PROCESS_MODEL = """
<Model name="cycle" uri="http://www.example.org">
  <Import prefix="Core" source="https://data.dexpi.org/models/2.0.0/Core.xml"/>
  <Import prefix="Process" source="https://data.dexpi.org/models/2.0.0/Process.xml"/>
  <Object id="model-1" type="Core/EngineeringModel">
    <Components property="ConceptualModel">
      <Object id="process-1" type="Process/ProcessModel">
        <Components property="ProcessSteps">
          <Object id="step-1" type="Process/Process.Source">
            <Data property="Identifier"><String>SRC-1</String></Data>
            <Components property="Ports">
              <Object id="port-out" type="Process/Process.MaterialPort">
                <Data property="Identifier"><String>PORT-OUT</String></Data>
                <Data property="NominalDirection">
                  <DataReference data="Process/Process.Enumerations.PortDirection.Outlet"/>
                </Data>
                <References property="ConnectorReference" objects="#stream-1"/>
              </Object>
            </Components>
          </Object>
          <Object id="step-2" type="Process/Process.Sink">
            <Data property="Identifier"><String>SNK-1</String></Data>
            <Components property="Ports">
              <Object id="port-in" type="Process/Process.MaterialPort">
                <Data property="Identifier"><String>PORT-IN</String></Data>
                <Data property="NominalDirection">
                  <DataReference data="Process/Process.Enumerations.PortDirection.Inlet"/>
                </Data>
                <References property="ConnectorReference" objects="#stream-1"/>
              </Object>
            </Components>
          </Object>
        </Components>
        <Components property="ProcessConnections">
          <Object id="stream-1" type="Process/Process.Stream">
            <Data property="Identifier"><String>STR-1</String></Data>
            <References property="Source" objects="#port-out"/>
            <References property="Target" objects="#port-in"/>
          </Object>
        </Components>
      </Object>
    </Components>
  </Object>
</Model>
""".strip()


REPO_ROOT = Path(__file__).resolve().parents[2]


def _conceptual_model(xml: str, **kwargs) -> tuple[ProcessModel, DexpiXmlSerializer]:
    """Load `xml` and return its conceptual model together with the serializer that read it."""
    serializer = DexpiXmlSerializer(**kwargs)
    model = serializer.load_from_string(xml)
    assert model is not None, "loader returned None instead of an EngineeringModel"
    return model.conceptualModel, serializer


class TestRequiredReferenceCycles:
    """`Stream` and `Port` require references to each other; the loader must resolve both ways."""

    def test_cycle_resolves_in_both_directions(self):
        """Both ends of the Stream/Port cycle are wired after loading."""
        process_model, _ = _conceptual_model(CYCLIC_PROCESS_MODEL)

        (stream,) = process_model.processConnections
        assert isinstance(stream, Stream)
        assert isinstance(stream.source, MaterialPort)
        assert isinstance(stream.target, MaterialPort)
        assert stream.source.id == "port-out"
        assert stream.target.id == "port-in"

        # The back-references close the cycle onto the very same Stream instance, not a copy.
        assert stream.source.connectorReference is stream
        assert stream.target.connectorReference is stream

    def test_cycle_is_reported_but_not_an_error(self):
        """Breaking the cycle is a warning; nothing about this document is an error."""
        _, serializer = _conceptual_model(CYCLIC_PROCESS_MODEL)
        entries = serializer.loader.error_registry.get_errors()

        assert [entry for entry in entries if entry.level == "error"] == []
        cycle_warnings = [e for e in entries if "Cyclic dependency detected" in e.message]
        assert cycle_warnings, "breaking a reference cycle should be reported"

    def test_cycle_break_is_deterministic(self):
        """Repeated loads agree. The cut point must not depend on set iteration order."""
        runs = []
        for _ in range(5):
            process_model, serializer = _conceptual_model(CYCLIC_PROCESS_MODEL)
            (stream,) = process_model.processConnections
            runs.append(
                (
                    stream.source.id,
                    stream.target.id,
                    tuple(e.message for e in serializer.loader.error_registry.get_errors()),
                )
            )
        assert len(set(runs)) == 1


class TestStrictness:
    """Real process exports omit mandatory attributes; `strict` decides what that costs."""

    # The same document with the mandatory Identifier stripped from the Sink's port, which is
    # what both vendor files in `data/dexpi_process_examples/` do throughout.
    WITHOUT_IDENTIFIER = CYCLIC_PROCESS_MODEL.replace(
        '<Data property="Identifier"><String>PORT-IN</String></Data>', ""
    )

    def test_strict_discards_the_incomplete_object(self):
        """By default an object missing a mandatory attribute is dropped and reported."""
        process_model, serializer = _conceptual_model(self.WITHOUT_IDENTIFIER)

        (sink,) = [step for step in process_model.processSteps if step.id == "step-2"]
        assert sink.ports == []
        errors = [e for e in serializer.loader.error_registry.get_errors() if e.level == "error"]
        assert any("port-in" in e.message for e in errors)

    def test_lenient_keeps_the_object_and_reports_the_omission(self):
        """With strict=False the object survives and the reference cycle still closes, but the
        omission is recorded rather than silently accepted."""
        process_model, serializer = _conceptual_model(self.WITHOUT_IDENTIFIER, strict=False)

        (stream,) = process_model.processConnections
        assert stream.target.id == "port-in"
        assert stream.target.connectorReference is stream

        omissions = [
            e
            for e in serializer.loader.error_registry.get_errors()
            if "omits the mandatory attribute" in e.message and "identifier" in e.message
        ]
        assert len(omissions) == 1

    # A value the model cannot represent: Identifier is a str, given here as a number.
    WITH_UNUSABLE_VALUE = CYCLIC_PROCESS_MODEL.replace(
        '<Data property="Identifier"><String>PORT-IN</String></Data>',
        '<Data property="Identifier"><Double>17.5</Double></Data>',
    )

    def test_strict_rejects_an_object_carrying_an_unusable_value(self):
        """Under strict, a value the model cannot represent is fatal to its object."""
        assert self.WITH_UNUSABLE_VALUE != CYCLIC_PROCESS_MODEL, "fixture drifted"
        process_model, serializer = _conceptual_model(self.WITH_UNUSABLE_VALUE)

        (sink,) = [step for step in process_model.processSteps if step.id == "step-2"]
        assert sink.ports == []
        assert any(
            "Error instantiating object port-in" in e.message
            for e in serializer.loader.error_registry.get_errors()
        )

    def test_lenient_drops_the_unusable_value_and_keeps_the_object(self):
        """Under strict=False the value goes, not the object -- but it is still reported.

        One unrepresentable value costing a whole object is a poor trade for a document that is
        right about everything else, and real exports lose most of their content to it. The
        object must survive *without* the attribute, and the loss must reach the error registry:
        silently keeping a degraded object would be worse than dropping it.
        """
        process_model, serializer = _conceptual_model(self.WITH_UNUSABLE_VALUE, strict=False)

        (sink,) = [step for step in process_model.processSteps if step.id == "step-2"]
        (port,) = sink.ports
        assert port.id == "port-in"
        assert port.identifier is None

        reported = [
            e
            for e in serializer.loader.error_registry.get_errors()
            if "cannot represent" in e.message and "identifier" in e.message
        ]
        assert len(reported) == 1

    def test_lenient_drops_only_the_offending_list_item(self):
        """A bad entry in a list costs that entry, not the list and not its owner.

        Without this, one unusable child would take every sibling with it -- which is what would
        happen to a process step whose sub-steps include a single wrongly-typed object.
        """
        broken = CYCLIC_PROCESS_MODEL.replace(
            '<Data property="Identifier"><String>PORT-OUT</String></Data>',
            '<Data property="Identifier"><Double>1.5</Double></Data>',
        )
        process_model, _ = _conceptual_model(broken, strict=False)

        # Both steps keep their port; only the bad value is gone.
        ports = [port for step in process_model.processSteps for port in step.ports]
        assert len(ports) == 2
        assert {p.identifier for p in ports} == {None, "PORT-IN"}

    def test_lenient_names_a_built_object_dropped_from_a_list(self):
        """A built child the parent cannot hold is named by the entry that drops it.

        "Loaded without them" names the field only. Here the value dropped from ``ports`` is an
        object the loader built, a `Sink` with a port of its own: neither is in the model, and
        until this the registry said so nowhere.
        """
        broken = CYCLIC_PROCESS_MODEL.replace(
            '<Object id="port-in" type="Process/Process.MaterialPort">',
            """<Object id="stray-step" type="Process/Process.Sink">
                <Data property="Identifier"><String>STRAY</String></Data>
                <Components property="Ports">
                  <Object id="stray-port" type="Process/Process.MaterialPort">
                    <Data property="Identifier"><String>STRAY-PORT</String></Data>
                    <Data property="NominalDirection">
                      <DataReference data="Process/Process.Enumerations.PortDirection.Inlet"/>
                    </Data>
                    <References property="ConnectorReference" objects="#stream-1"/>
                  </Object>
                </Components>
              </Object>
              <Object id="port-in" type="Process/Process.MaterialPort">""",
        )
        assert broken != CYCLIC_PROCESS_MODEL, "fixture drifted"
        process_model, serializer = _conceptual_model(broken, strict=False)

        (sink,) = [step for step in process_model.processSteps if step.id == "step-2"]
        assert [port.id for port in sink.ports] == ["port-in"]
        in_model = {getattr(i, "id", None) for i in get_all_instances_in_model(process_model)}
        assert not in_model & {"stray-step", "stray-port"}

        (dropped,) = [
            e.message
            for e in serializer.loader.error_registry.get_errors()
            if e.message.startswith("Object step-2 of type Sink carries value(s) for ports")
        ]
        assert dropped.endswith(
            "Loaded without them because the loader is not strict. Not loaded with it: the 2 "
            "object(s) composed under it -- Sink 'stray-step'; MaterialPort 'stray-port'."
        )

    def test_lenient_adds_nothing_for_a_dropped_data_value(self):
        """A dropped data value is not an object, so the entry ends where it did."""
        _, serializer = _conceptual_model(self.WITH_UNUSABLE_VALUE, strict=False)

        (reported,) = [
            e.message
            for e in serializer.loader.error_registry.get_errors()
            if "cannot represent" in e.message
        ]
        assert reported.endswith("Loaded without them because the loader is not strict.")


def test_listness_probe_tolerates_a_non_model_type_name():
    """An Object naming an exported *enum* must not abort the document.

    `_is_list_field` resolves the type name with `getattr` over `pydexpi_classes`, which also
    exports enums such as `AreaUnit` and `FillStyle`. Those have no `model_fields`, so an
    unguarded membership test raised `AttributeError` -- and this probe runs while the element
    tree is still being built, before the ErrorRegistry is reachable, so it took the whole file
    down rather than reporting one bad type name.
    """
    element = DexpiXmlDeserializationElement(
        parse_xml_string(
            '<Object type="Core/AreaUnit" id="x">'
            '<Data property="Foo"><String>1</String></Data>'
            "</Object>"
        )
    )

    assert element._is_list_field("foo") is True


def test_enum_named_as_an_object_class_is_reported_not_raised():
    """A whole *document* naming an exported enum must load, not abort.

    `pydexpi_classes` exports enums (`AreaUnit`, `FillStyle`, ...) beside the model classes and
    `getattr` resolves both, so "resolved" is not "is an object class". Handing one to the
    helpers that read `model_fields` raised `AttributeError` outside any tolerant path.

    This is the document-level case: an earlier fix guarded only the listness probe, and a test
    that called `_is_list_field` directly still passed while a real load raised.
    """
    document = (
        '<Model name="m" uri="http://example.org">'
        '<Import prefix="Core" source="https://data.dexpi.org/models/2.0.0/Core.xml"/>'
        '<Object id="model-1" type="Core/EngineeringModel">'
        '<Components property="ConceptualModel">'
        '<Object id="bad-1" type="Core/AreaUnit"/>'
        "</Components></Object></Model>"
    )
    serializer = DexpiXmlSerializer(strict=False)
    serializer.load_from_string(document)

    messages = [entry.message for entry in serializer.loader.error_registry.get_errors()]
    assert any("Unknown DEXPI class: AreaUnit" in message for message in messages), messages


class TestMalformedInputIsReportedNotRaised:
    """An unknown class or attribute must reach the error registry, not abort the document.

    The listness probe in `DexpiXmlDeserializationElement` runs while the loader is still building
    its element tree, before any of the tolerant paths, so an unguarded lookup there takes the
    whole file down over a single typo.
    """

    @pytest.mark.parametrize(
        ("old", "new", "expected"),
        [
            pytest.param(
                'type="Process/Process.Stream"',
                'type="Process/Process.Streem"',
                "Unknown DEXPI class: Streem",
                id="unknown-class",
            ),
            pytest.param(
                '<Data property="Identifier"><String>STR-1</String>',
                '<Data property="Densty"><String>STR-1</String>',
                "Field 'densty' is not a valid data attribute",
                id="unknown-data-attribute",
            ),
            pytest.param(
                '<Components property="ProcessConnections">',
                '<Components property="ProcessConnexions">',
                "'processConnexions' is not a valid compositional attribute",
                id="unknown-compositional-attribute",
            ),
            pytest.param(
                '<References property="ConnectorReference" objects="#stream-1"/>',
                '<References property="ConnectorRefrence" objects="#stream-1"/>',
                "'connectorRefrence' is not a valid reference attribute",
                id="unknown-reference-attribute",
            ),
        ],
    )
    def test_reported_through_the_registry(self, old, new, expected):
        """The model still loads and the problem is recorded."""
        assert old in CYCLIC_PROCESS_MODEL, f"fixture drifted: {old!r} not present"
        process_model, serializer = _conceptual_model(
            CYCLIC_PROCESS_MODEL.replace(old, new, 1), strict=False
        )

        assert isinstance(process_model, ProcessModel)
        messages = [e.message for e in serializer.loader.error_registry.get_errors()]
        assert any(expected in message for message in messages), messages


class TestReferenceProcessExamples:
    """The two vendor process models in `data/dexpi_process_examples/` load end to end.

    These are the only real DEXPI 2.0 process files available, and between them they cover the
    reference cycle, absent mandatory attributes, unknown class names, unknown attribute names and
    dangling references. The originals are kept byte-identical to what was contributed, so their
    own defects surface as registry entries rather than exceptions.
    """

    EXAMPLES = Path(__file__).resolve().parents[2] / "data" / "dexpi_process_examples"
    CO2 = EXAMPLES / "CO2 sequestration plant - Oslo"
    TENNESSEE_EASTMAN = EXAMPLES / "Tennessee Eastman - Semantum export"

    @pytest.mark.parametrize(
        ("path", "process_steps", "connections", "wired", "backlinks"),
        [
            # `backlinks` is (agreeing, contradicting, absent) over every resolved end of every
            # connection. The CO2 file states this relationship inconsistently in 13 places and
            # omits it in 5 more; pinning the split here keeps
            # a change in the loader from being mistaken for a change in the data.
            pytest.param(
                CO2 / "CO2TerminalExample.xml", 3, 122, 121, (230, 8, 5), id="co2-original"
            ),
            pytest.param(
                CO2 / "CO2TerminalExample-corrected.xml",
                3,
                122,
                121,
                (230, 8, 5),
                id="co2-corrected",
            ),
            pytest.param(
                TENNESSEE_EASTMAN / "TennesseeEastman-vpd-enriched.xml",
                40,
                43,
                43,
                (86, 0, 0),
                id="te-original",
            ),
            pytest.param(
                TENNESSEE_EASTMAN / "TennesseeEastman-vpd-enriched-corrected.xml",
                40,
                43,
                43,
                (86, 0, 0),
                id="te-corrected",
            ),
        ],
    )
    def test_loads_with_topology_intact(self, path, process_steps, connections, wired, backlinks):
        """The model loads and its connections are wired in both directions.

        `wired` counts connections with both a source and a target; where it falls short of
        `connections` the file itself has a dangling reference.
        """
        process_model, _ = _conceptual_model(path.read_text(encoding="utf-8"), strict=False)

        assert isinstance(process_model, ProcessModel)
        assert len(process_model.processSteps) == process_steps
        assert len(process_model.processConnections) == connections

        both_ends = [
            stream
            for stream in process_model.processConnections
            if stream.source is not None and stream.target is not None
        ]
        assert len(both_ends) == wired

        # Walk the cycle back from each port. Agreement proves the reference pass closed it onto
        # the same instance rather than a copy; disagreement is the file contradicting itself.
        agreeing = contradicting = absent = 0
        for stream in process_model.processConnections:
            for port in (stream.source, stream.target):
                if port is None:
                    continue
                if port.connectorReference is None:
                    absent += 1
                elif port.connectorReference is stream:
                    agreeing += 1
                else:
                    contradicting += 1
        assert (agreeing, contradicting, absent) == backlinks

    def test_strict_mode_does_not_raise_on_either_original(self):
        """Strict mode rejects most objects in these files, or the file, but must not raise.

        CO2 loads with most objects rejected. Tennessee Eastman is refused whole, since DEXPI
        2.0.1 has no owner for ten of its Compositions (`TestDexpi20FilesReadAsDexpi201`): the
        serializer returns None and says why, as for any load that fails critically.
        """
        co2 = (self.CO2 / "CO2TerminalExample.xml").read_text(encoding="utf-8")
        process_model, serializer = _conceptual_model(co2)
        assert isinstance(process_model, ProcessModel)
        assert serializer.loader.error_registry.get_errors()

        te = (self.TENNESSEE_EASTMAN / "TennesseeEastman-vpd-enriched.xml").read_text(
            encoding="utf-8"
        )
        serializer = DexpiXmlSerializer()
        assert serializer.load_from_string(te) is None
        assert [e.level for e in serializer.loader.error_registry.get_errors()] == ["critical"]

    def test_corrected_copies_fix_what_they_claim(self):
        """The corrected copies resolve their documented defects and no others."""
        original, _ = _conceptual_model(
            (self.CO2 / "CO2TerminalExample.xml").read_text(encoding="utf-8"), strict=False
        )
        corrected, _ = _conceptual_model(
            (self.CO2 / "CO2TerminalExample-corrected.xml").read_text(encoding="utf-8"),
            strict=False,
        )

        # `MaterialTempate` -> `MaterialTemplate` recovers the file's only material template.
        assert original.materialTemplates == []
        assert len(corrected.materialTemplates) == 1

        # `TransportingFluidsInPiping` -> `TransportingFluidsInPipe` recovers three piping runs.
        # They sit *inside* the `Ship` step rather than being top-level process steps, so the
        # count has to come from the whole model. Filtering `processSteps` by the base class
        # name `TransportingFluids` matched the two objects that were already there and passed
        # against the uncorrected file too, so it measured nothing.
        assert len(corrected.processSteps) == len(original.processSteps)

        def _in_pipe(model) -> int:
            return sum(
                type(obj).__name__ == "TransportingFluidsInPipe"
                for obj in get_all_instances_in_model(model)
            )

        assert _in_pipe(original) == 0
        assert _in_pipe(corrected) == 3


class TestDexpi20FilesReadAsDexpi201:
    """What the three DEXPI 2.0 process files load to, read as DEXPI 2.0.1.

    The files are DEXPI 2.0, the classes DEXPI 2.0.1, and the loader converts each file's parsed
    tree first (`pydexpi.loaders.compat`): renames, the model-level `Compositions` and
    `MaterialStateTypes` moved into the owners that name them, and what has no owner dropped
    with its content in its ERROR entry, or, under strict, the whole file refused. The values
    before the 2.0.1 regeneration (2.0) and after it without the conversion (R1) are in the
    comments; every registry delta is accounted for here, entry by entry. The last paragraph says
    what R3 changed on top.

    - CO2 (2.0: 1122 / 726; R1: 1120 / 715): the conversion reads `PercentageUnit.PartsPerMillion`
      as `RatioUnit.PartsPerMillion` (+1 INFO, -1 error: the unit was unknown), so the
      `MoleFractions` vector loads (-1 error: its value was missing; strict -1 more warning for
      the reference pass of that value), and moves `FeedTotalState` from the model-level
      `MaterialStateTypes` into `FeedState.State` (+1 INFO, -1 warning for the container, -1 for
      `State` as a reference). Against 2.0 the remaining differences are R1's: the nested
      `Composition` and `MoleFractions` are the 2.0.1 forms (-2), `composition` is no longer a
      missing required reference (-1), and the ten `SubReference` links load (-10, lenient).
      Under strict the state type is still discarded for its own omissions.
    - TE (2.0: 546 / 261; R1: 570 / 287): `Composition2`-`Composition11` are referenced by no
      `MaterialStateType`, and DEXPI 2.0.1 composes a `Composition` only in one, so a strict load
      refuses the file: one CRITICAL entry listing all ten. Lenient reads 11 `MoleFractiona` (+11
      INFO, -11 warnings) and 11 `PercentageUnit` units (+11 INFO, -11 errors), moves
      `Composition1` and `MaterialStateType1` to their owners (+2 INFO, -2 warnings for the
      containers, -2 for the references), and drops the ten orphans (+10 ERROR, each carrying the
      orphan's XML); their 10 vectors, which lost their value to `PercentageUnit`, are no longer
      built (-10 errors), and `Composition1`'s loads (-1 error). Against 2.0: 169 errors (170 -
      11 vectors without value + 10 orphans), the same 91 warnings, 24 INFO.
    - BPMN (2.0: 391 / 294; R1: 397 / 343): 12 `MoleFractiona` and 12 `PercentageUnit` units
      (+24 INFO; -12 warnings, -12 errors), 12 compositions and 12 state types moved (+24 INFO;
      -2 warnings for the containers, -12 each for the `State` and, lenient, `Composition`
      references); the 12 vectors load (-12 errors; strict -12 more warnings for their reference
      pass). Under strict the 12 state types are discarded for their own `Description`, a plain
      String where DEXPI requires a MultiLanguageString, and since 2.0.1
      composes the `Composition`s in them, those go too: 12 strict compositions under 2.0, 0 now.

    **R3** (the ``ObjectReference`` and delegate reads). R2 pinned 1118 / 714 (CO2), 284
    (TE) and 397 / 343 (BPMN), with an ERROR per data attribute a file gives in several sibling
    `<Data>` elements, of which the loader read only the last. R3 reads a list field's repeated
    `<Data>` as one list, so every one of them is read: CO2 `Ethylbenzene`'s two
    `SingleLanguageStrings` (-1 in both modes), and BPMN's 12 vectors with 8 `Values` each and two
    `MaterialTemplate.PhaseLabel` s (-14 in both modes) -- `phaseLabel` is a list in 2.0.1, so,
    contrary to what was first expected, its repeats are values, not a conflict.
    `uuid_MS_S1_MST_Composition` reads `[99.99, 0.01, 0, 0, 0, 0, 0, 0]` % where R2 read `[0.0]`
    (`test_bpmn_vectors_are_read_in_full`). BPMN's 18 `Port.SubReference` links, written as
    `<ObjectReference>` in `<Components>`, are read as the references pyDEXPI's classes make them
    (-18 warnings in both modes, +18 `sub_references`). CO2's eight connector-less delegated
    ports whose super port has a connection take it in a lenient load: each loses its two
    ERRORs (the missing reference, and the omission in the "omits" entry, which keeps naming
    `identifier`) and gains one WARNING (`test_co2_delegates_take_their_super_ports_connection`);
    three more, whose super port has none, keep an ERROR saying so. TE has no repeat, no
    `ObjectReference` and no delegate: unchanged.
    """

    @staticmethod
    def _load(path: Path, strict: bool) -> tuple[object, list]:
        serializer = DexpiXmlSerializer(strict=strict)
        # Python warnings raised inside the loader's broad excepts become registry entries, and
        # whether they fire depends on what ran before in the session; the training cases pin
        # their counts the same way (AGENTS.md).
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = serializer.load_from_string(path.read_text(encoding="utf-8"))
        return model, serializer.loader.error_registry.get_errors()

    @classmethod
    def _measure(cls, path: Path, strict: bool) -> dict[str, int]:
        model, entries = cls._load(path, strict)
        instances = get_all_instances_in_model(model)
        values = [i.value for i in instances if isinstance(i, QualifiedValue)]
        return {
            "registry": len(entries),
            "info": sum(entry.level == "info" for entry in entries),
            "state_types": sum(isinstance(i, MaterialStateType) for i in instances),
            "compositions": sum(isinstance(i, Composition) for i in instances),
            "quantities": sum(isinstance(v, PhysicalQuantity) for v in values),
            "vectors": sum(isinstance(v, PhysicalQuantityVector) for v in values),
            "undefined_values": sum(isinstance(v, Undefined) for v in values),
            "sub_references": sum(len(i.subReference) for i in instances if isinstance(i, Port)),
        }

    CO2_FILE = TestReferenceProcessExamples.CO2 / "CO2TerminalExample.xml"
    TE_FILE = TestReferenceProcessExamples.TENNESSEE_EASTMAN / "TennesseeEastman-vpd-enriched.xml"
    BPMN_FILE = REPO_ROOT / "data" / "exports" / "bpmn2dexpi" / "process-model-dexpi.xml"
    CO2_CORRECTED = TestReferenceProcessExamples.CO2 / "CO2TerminalExample-corrected.xml"
    TE_CORRECTED = (
        TestReferenceProcessExamples.TENNESSEE_EASTMAN
        / "TennesseeEastman-vpd-enriched-corrected.xml"
    )

    @pytest.mark.parametrize(
        ("path", "strict", "expected"),
        [
            pytest.param(
                CO2_FILE,
                True,
                {
                    "registry": 1117,  # 2.0: 1122, R1: 1120, R2: 1118; see the docstring
                    "info": 2,
                    "state_types": 0,  # 2.0: 0 -- discarded for its own omissions
                    "compositions": 0,
                    "quantities": 2,  # 2.0: 2
                    "vectors": 0,
                    "undefined_values": 0,
                    "sub_references": 0,
                },
                id="co2-strict",
            ),
            pytest.param(
                CO2_FILE,
                False,
                {
                    "registry": 713,  # 2.0: 726, R1: 715, R2: 714; see the docstring
                    "info": 2,
                    "state_types": 1,  # 2.0: 1; R1: 0, in the removed container
                    # 2.0: 0 and 0 -- the nested composition and its vector were lost to B3/B4,
                    # which 2.0.1 resolved, and the PartsPerMillion unit was no 2.0 literal.
                    "compositions": 1,
                    "vectors": 1,
                    "quantities": 9,  # 2.0: 9
                    "undefined_values": 0,
                    "sub_references": 10,  # 2.0: 0 -- gained, PORT-SUBREFERENCE
                },
                id="co2-lenient",
            ),
            pytest.param(
                TE_FILE,
                False,
                {
                    "registry": 284,  # 2.0: 261, R1: 287; see the docstring
                    "info": 24,
                    "state_types": 1,  # 2.0: 1; R1: 0
                    # 2.0: 11. The 10 no MaterialStateType references have no 2.0.1 owner: each
                    # is an ERROR carrying its XML (test_te_orphans_are_reported_with_their_data).
                    "compositions": 1,
                    # 2.0: 44. The 10 orphans' MoleFlow values are in their ERROR entries.
                    "quantities": 34,
                    "vectors": 1,  # 2.0: 0 -- no vector fitted QualifiedValue.value (B1)
                    "undefined_values": 0,
                    "sub_references": 0,
                },
                id="te-lenient",
            ),
            pytest.param(
                BPMN_FILE,
                True,
                {
                    "registry": 365,  # 2.0: 391, R1: 397, R2: 397; see the docstring
                    "info": 48,
                    "state_types": 0,  # 2.0: 0 -- discarded for their Description
                    # 2.0: 12, model-level objects of their own. 2.0.1 composes each in its
                    # state type, which strict discards (see the docstring).
                    "compositions": 0,
                    "quantities": 22,  # 2.0: 22
                    "vectors": 0,
                    "undefined_values": 11,  # 2.0: 0 -- gained, QV-VALUE-UNION
                    # R2: 0. R3 reads <ObjectReference> in a reference field: the 18 links.
                    "sub_references": 18,
                },
                id="bpmn-strict",
            ),
            pytest.param(
                BPMN_FILE,
                False,
                {
                    "registry": 311,  # 2.0: 294, R1: 343, R2: 343; see the docstring
                    "info": 48,
                    "state_types": 12,  # 2.0: 12; R1: 0
                    "compositions": 12,  # 2.0: 12; R1: 0
                    "quantities": 22,  # 2.0: 22
                    # 2.0: 0 -- no vector fitted QualifiedValue.value (B1). R2 read one value of
                    # each, the last of 8; R3 reads all 8 (see the docstring).
                    "vectors": 12,
                    "undefined_values": 11,  # 2.0: 0 -- gained, QV-VALUE-UNION
                    # R2: 0. R3 reads <ObjectReference> in a reference field: the 18 links.
                    "sub_references": 18,
                },
                id="bpmn-lenient",
            ),
            # The corrected copies (make_corrected.py), first pinned at the M1 gate. Every count
            # but the registry matches the original's; the CO2 copy's registry is shorter by the
            # entries for the names it fixes. TE's strict load is refused, as the original's is.
            pytest.param(
                CO2_CORRECTED,
                True,
                {
                    "registry": 1107,
                    "info": 2,
                    "state_types": 0,
                    "compositions": 0,
                    "quantities": 2,
                    "vectors": 0,
                    "undefined_values": 0,
                    "sub_references": 0,
                },
                id="co2-corrected-strict",
            ),
            pytest.param(
                CO2_CORRECTED,
                False,
                {
                    "registry": 700,
                    "info": 2,
                    "state_types": 1,
                    "compositions": 1,
                    "quantities": 9,
                    "vectors": 1,
                    "undefined_values": 0,
                    "sub_references": 10,
                },
                id="co2-corrected-lenient",
            ),
            pytest.param(
                TE_CORRECTED,
                False,
                {
                    "registry": 284,
                    "info": 24,
                    "state_types": 1,
                    "compositions": 1,
                    "quantities": 34,
                    "vectors": 1,
                    "undefined_values": 0,
                    "sub_references": 0,
                },
                id="te-corrected-lenient",
            ),
        ],
    )
    def test_what_each_file_loads_to(self, path, strict, expected):
        assert self._measure(path, strict) == expected

    def test_bpmn_vectors_are_read_in_full(self):
        """Each BPMN vector gives its 8 values in 8 `<Data>`s, and all 8 are read.

        R2 read the last of them only, and reported the other seven in one ERROR per vector;
        R3 reads a list field's repeated `<Data>` as one list, in document order. Nothing is
        reported for them any more, nor for the two `PhaseLabel` s, a list field too.
        """
        model, entries = self._load(self.BPMN_FILE, strict=False)
        assert [e for e in entries if "<Data> elements" in e.message] == []

        by_id = {getattr(i, "id", None): i for i in get_all_instances_in_model(model)}
        (fractions,) = by_id["uuid_MS_S1_MST_Composition"].moleFractions
        assert fractions.value.unit is RatioUnit.PERCENT
        assert fractions.value.values == [99.99, 0.01, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        (mixed,) = by_id["uuid_MS_S7_MST_Composition"].moleFractions
        assert mixed.value.values == [
            27.164,
            11.393,
            19.763,
            1.075,
            17.722,
            2.159,
            12.302,
            8.423,
        ]
        vectors = [
            qv.value.values
            for i in by_id.values()
            if isinstance(i, Composition)
            for qv in i.moleFractions
        ]
        assert len(vectors) == 12 and all(len(values) == 8 for values in vectors)
        templates = [i for i in by_id.values() if isinstance(i, MaterialTemplate)]
        assert [t.phaseLabel for t in templates] == [["Liquid", "Vapour"]] * 2

    def test_bpmn_strict_names_each_composition_lost_with_its_state_type(self):
        """A strict load refuses BPMN's 12 state types, and each ERROR names what goes too.

        The conversion moves each of the 12 `Composition` s into the `MaterialStateType` that
        names it, with an INFO, and strict loading then refuses every state type for its string
        `Description`. The composition was built, and nothing holds it. The ERROR once
        named the state type alone, so no entry said that a `Composition` was lost; now it names
        the composition and counts its two `QualifiedValue` s, which have no id to name.
        """
        model, entries = self._load(self.BPMN_FILE, strict=True)
        moved = [e.object_id for e in entries if "moved from the model-level" in e.message]
        compositions = [i for i in moved if i.endswith("_Composition")]
        state_types = [i for i in moved if i not in compositions]
        assert (len(compositions), len(state_types)) == (12, 12)
        in_model = {getattr(i, "id", None) for i in get_all_instances_in_model(model)}
        assert not in_model & set(moved)

        refusals = {
            e.object_id: e.message
            for e in entries
            if e.level == "error" and e.message.startswith("Error instantiating object")
        }
        named_by = {
            composition: [
                state_type
                for state_type in state_types
                if refusals[state_type].endswith(
                    "\nNot loaded with it: the 3 object(s) composed under it -- Composition "
                    f"{composition!r}; 2 QualifiedValue without an id."
                )
            ]
            for composition in compositions
        }
        assert all(len(owners) == 1 for owners in named_by.values())
        assert sorted(owner for (owner,) in named_by.values()) == sorted(state_types)
        assert named_by["uuid_MS_S1_MST_Composition"] == ["uuid_MS_S1_MST"]

    def test_bpmn_lenient_names_each_sub_step_it_drops(self):
        """A lenient load drops 19 built sub-steps from their parents, and names each.

        bpmn2dexpi composes 18 `MeasuringProcessVariable` s and one `ControllingProcessVariable`
        under ``SubProcessSteps`` of six steps, which that field cannot hold. The lenient load
        keeps each parent without them. Its entry used to name the field alone, while the
        dropped object's own entry (a string `Description`, "Loaded without them") read as if it
        had been loaded.
        """
        model, entries = self._load(self.BPMN_FILE, strict=False)
        drops = {
            e.object_id: e.message.partition("Not loaded with it: ")[2]
            for e in entries
            if "carries value(s) for subProcessSteps" in e.message
        }
        named = {parent: tail.count(" 'uid_Activity_") for parent, tail in drops.items()}
        assert sorted(named.values()) == [1, 1, 2, 4, 5, 6]
        assert all(
            tail.startswith(f"the {named[parent]} object(s) composed under it -- ")
            for parent, tail in drops.items()
        )
        ids = {
            part.split("'")[1]
            for tail in drops.values()
            for part in tail.split(" -- ")[1].split("; ")
        }
        assert len(ids) == 19
        in_model = {getattr(i, "id", None) for i in get_all_instances_in_model(model)}
        assert not in_model & ids
        assert set(drops) <= in_model

    @pytest.mark.parametrize(
        ("path", "strict", "lost"),
        [
            pytest.param(CO2_FILE, True, 1, id="co2-strict"),
            pytest.param(CO2_FILE, False, 0, id="co2-lenient"),
            pytest.param(TE_FILE, False, 0, id="te-lenient"),
            pytest.param(BPMN_FILE, True, 24, id="bpmn-strict"),
            pytest.param(BPMN_FILE, False, 0, id="bpmn-lenient"),
        ],
    )
    def test_nothing_the_conversion_moved_is_lost_unnamed(self, path, strict, lost):
        """An object the conversion moved is in the model, or an ERROR names it.

        "Moved" is an INFO, and reads as kept. Where the loader then refuses the object, or the
        owner it was moved into, the object has to be named by an ERROR: its own, or its owner's,
        which lists what was built under it. *lost* is how many moved objects are not in the
        model: CO2's one state type, refused strictly for its own omissions, and BPMN's 24.
        """
        model, entries = self._load(path, strict)
        moved = [e.object_id for e in entries if "moved from the model-level" in e.message]
        in_model = {getattr(i, "id", None) for i in get_all_instances_in_model(model)}
        errors = [e for e in entries if e.level == "error"]

        missing = [object_id for object_id in moved if object_id not in in_model]
        assert len(missing) == lost
        for object_id in missing:
            assert any(
                e.object_id == object_id
                or repr(object_id) in e.message.partition("Not loaded with it:")[2]
                for e in errors
            ), object_id

    def test_a_large_refused_subtree_is_named_up_to_the_cap_and_counted_beyond(self):
        """What the cap of ten costs, measured: 50 objects with an id are known by count only.

        A strict load of the CO2 terminal refuses ``TransportingFluids1``, an object of no DEXPI
        class, with 121 built objects under it. Its ERROR names ten and counts the other 50 that
        have an id. This is the only entry that reaches the cap, so 50 is the whole of what a
        strict load of this file reports by count alone.
        """
        _, entries = self._load(self.CO2_FILE, True)
        capped = [e for e in entries if "more with an id" in e.message]

        assert [(e.level, e.object_id) for e in capped] == [("error", "TransportingFluids1")]
        tail = capped[0].message.partition("Not loaded with it: ")[2]
        assert tail.startswith("the 121 object(s) composed under it -- ")
        parts = tail.partition(" -- ")[2].split("; ")
        assert parts[ElementBuilder._MAX_NAMED_LOST].rstrip(".") == "50 more with an id"

    @pytest.mark.parametrize(
        ("name", "in_model"),
        [("CO2TerminalExample.xml", 8), ("CO2TerminalExample-corrected.xml", 11)],
    )
    def test_co2_delegates_take_their_super_ports_connection(self, name, in_model):
        """A delegated port without a connector takes its super port's connection, leniently.

        The CO2 export gives 11 ports a `SuperReference` and none a `ConnectorReference`. Eight
        super ports have a connection, which a lenient load gives their delegates, with one
        WARNING each; three have none, so there is nothing to take, and an ERROR says so. The
        original file's three `TransportingFluidsInPiping` steps are no DEXPI class, so their
        delegates are built but do not reach the model (8 of 11 there). The other 33 ports
        without a connector are no delegates: nothing can be derived for them, and they stay
        reported as before.
        """
        model, entries = self._load(TestReferenceProcessExamples.CO2 / name, strict=False)
        ports = [i for i in get_all_instances_in_model(model) if isinstance(i, Port)]
        delegates = [p for p in ports if p.superReference is not None]
        assert len(delegates) == in_model

        derived = [e for e in entries if "delegates to super port" in e.message]
        assert len(derived) == 8 and {e.level for e in derived} == {"warning"}
        stranded = [e for e in entries if "none of its super ports" in e.message]
        assert sorted(e.object_id for e in stranded) == [
            "Cooling1_XL4",
            "ShuttingOffFlowB20_XL2",
            "SplittingMaterial12_XL3",
        ]
        for delegate in delegates:
            connection = delegate.__dict__.get("connectorReference")
            if delegate.id in {e.object_id for e in stranded}:
                assert connection is None
            else:
                assert connection is delegate.superReference.connectorReference
                assert delegate not in (connection.source, connection.target)
        without = [p for p in ports if p.__dict__.get("connectorReference") is None]
        assert len(without) == 36  # R2: 41 (original) / 44 (corrected)
        assert sum(p.superReference is None for p in without) == 33

    def test_co2_delegates_are_not_derived_strictly(self):
        """Strict discards a port without its connector, delegate or not, and says why."""
        _, entries = self._load(self.CO2_FILE, strict=True)
        explained = [e for e in entries if "It is a delegated port" in e.message]
        assert len(explained) == 11
        assert all(e.level == "error" for e in explained)
        assert not [e for e in entries if "delegates to super port" in e.message]

    def test_te_is_refused_strictly(self):
        """TE strict: 546 entries and 146 objects under 2.0; refused now, by one CRITICAL entry.

        Ten of its Compositions are referenced by no MaterialStateType, and DEXPI 2.0.1 composes
        a Composition only in one, so they cannot be converted without dropping them. Strict
        refuses rather than drops, and lists all ten at once.
        """
        model, entries = self._load(self.TE_FILE, strict=True)

        assert model is None
        (entry,) = entries
        assert entry.level == "critical"
        refusal = entry.exception
        assert isinstance(refusal, ConversionRefusedError)
        assert refusal.object_ids == [f"Composition{n}" for n in range(2, 12)]
        assert len(refusal.problems) == 10
        assert "strict=False" in entry.message

    def test_te_orphans_are_reported_with_their_data(self):
        """Lenient drops the ten orphans, and each ERROR carries the orphan's XML.

        That is what keeps the drop from being a silent loss: the eight mole fractions and the
        MoleFlow of each are recoverable from the report. It is recorded as dropped, with the
        renames applied, so it reads as DEXPI 2.0.1 would hold it; the entry's line and XPath
        locate it in the file.
        """
        model, entries = self._load(self.TE_FILE, strict=False)

        dropped = [e for e in entries if e.level == "error" and e.content is not None]
        assert [e.object_id for e in dropped] == [f"Composition{n}" for n in range(2, 12)]
        for entry in dropped:
            orphan = parse_xml_string(entry.content)
            assert orphan.get("id") == entry.object_id
            assert orphan.get("type") == "Process/Process.Composition"
            assert orphan.find("Components[@property='MoleFractions']") is not None
            assert orphan.find("Components[@property='MoleFlow']") is not None
            assert entry.line is not None
            assert "PercentageUnit" not in entry.content
        doubles = [len(parse_xml_string(e.content).findall(".//Double")) for e in dropped]
        assert sum(doubles) >= 90  # 8 fractions and a MoleFlow each, at least

        # Nothing in the model is left referring to them.
        ids = {getattr(i, "id", None) for i in get_all_instances_in_model(model)}
        assert ids.isdisjoint(e.object_id for e in dropped)

    def test_te_keeps_the_referenced_composition_in_its_owners(self):
        """`MaterialState1.State` -> `MaterialStateType1.Composition` -> `Composition1`, ids kept."""
        model, _ = self._load(self.TE_FILE, strict=False)

        (state,) = model.conceptualModel.materialStates
        assert state.id == "MaterialState1"
        assert state.state.id == "MaterialStateType1"
        composition = state.state.composition
        assert composition.id == "Composition1"
        (fractions,) = composition.moleFractions
        assert fractions.value.unit is RatioUnit.PERCENT
        assert fractions.value.values == [0.9999, 0.0001, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        (flow,) = composition.moleFlow
        assert flow.value.value == 11.2


class TestLeniencyScope:
    """`_missing_attributes_only` decides when validation may be skipped. It must stay narrow.

    A waived name is resolved by setting that whole attribute to `None` before
    `model_construct`, so waiving on the strength of `loc[0]` alone would answer a required field
    missing from a nested object by discarding its entire parent attribute — turning leniency
    into silent data loss. Only a top-level absence, reported as a `loc` of exactly one string,
    qualifies.

    These go through the method directly: the loader builds nested data types and composition
    children as separate objects, and Pydantic does not revalidate model instances by default, so
    a nested `missing` error is not reachable from a document today. The guard is here to keep it
    that way.
    """

    def _builder(self, *, strict: bool, deferred: set[str] = frozenset()):
        """An ElementBuilder detached from any document, for exercising the predicate."""
        element = DexpiXmlDeserializationElement.load_from_string(
            '<Object id="port-1" type="Process/Process.MaterialPort" />', top_level=False
        )
        builder = ElementBuilder(element, {}, ErrorRegistry(), strict)
        builder._deferred_required_refs = set(deferred)
        return builder

    @staticmethod
    def _validation_error(*locations):
        """A ValidationError reporting `missing` at each of `locations`."""
        return ValidationError.from_exception_data(
            "MaterialPort",
            [{"type": "missing", "loc": location, "input": {}} for location in locations],
        )

    def test_top_level_absence_is_waived_when_lenient(self):
        builder = self._builder(strict=False)
        assert builder._missing_attributes_only(self._validation_error(("identifier",))) == {
            "identifier"
        }

    def test_deferred_reference_is_waived_even_when_strict(self):
        builder = self._builder(strict=True, deferred={"connectorReference"})
        error = self._validation_error(("connectorReference",))
        assert builder._missing_attributes_only(error) == {"connectorReference"}

    def test_undeferred_absence_is_not_waived_when_strict(self):
        builder = self._builder(strict=True)
        assert builder._missing_attributes_only(self._validation_error(("identifier",))) is None

    @pytest.mark.parametrize(
        ("location", "why"),
        [
            pytest.param(("ports", 0, "identifier"), "list item's field", id="through-a-list"),
            pytest.param(("description", "value"), "nested model's field", id="through-a-model"),
            pytest.param((0,), "positional, not a field name", id="non-string"),
        ],
    )
    def test_nested_absence_is_never_waived(self, location, why):
        """Even at the loosest setting, an error about something *inside* a field is fatal."""
        builder = self._builder(strict=False, deferred={"ports", "description"})
        assert builder._missing_attributes_only(self._validation_error(location)) is None, why

    def test_one_nested_error_disqualifies_the_whole_batch(self):
        """A single unexplained error rejects the object even alongside waivable ones."""
        builder = self._builder(strict=False)
        error = self._validation_error(("identifier",), ("ports", 0, "identifier"))
        assert builder._missing_attributes_only(error) is None
