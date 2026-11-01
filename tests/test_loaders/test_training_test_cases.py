"""Characterization suite over the vendored DEXPI TrainingTestCases corpus.

The 35 files in ``data/dexpi_training_test_cases`` are DEXPI's own verified reference
solutions, each isolating one feature -- ``P01`` is a pipe between two nozzles and nothing
else, ``E13``/``E14`` are a tank plus a plant hierarchy, ``I01``--``I15`` walk instrumentation
feature by feature. That is what makes this a coverage map rather than one opaque error total:
when a parser change recovers data, exactly the affected rows of ``CASES`` move.

**The numbers below are current behaviour, not correct behaviour.** Several of them record
data pyDEXPI loses today. Each is owned by a tracked defect, and the PR that fixes one updates
its rows here in the same commit, so the diff shows exactly what was recovered:

- (fixed) generic-attribute parsing handed ``PhysicalQuantity.unit`` the field's
  *annotation* -- under DEXPI 2.0 always the memberless ``PhysicalQuantity`` -- and the broad
  ``except`` around it discarded the whole attribute set: 47 sets across 9 files, costing
  ``E01``'s ``Tank.tagName`` and both ``Chamber.materialOfConstructionCode`` values among much
  else. The unit now comes from the element's own ``Units``, so those rows fall to zero errors.
  ``C02``/``C03`` keep the errors that are theirs for other reasons.
- (fixed) ``E13``/``E14`` used to collapse to a single conceptual node because
  ``PlantStructureItem`` had no parser. They now carry their hierarchy: ``E13`` walks
  ``Tank-1 -> ProcessPlant-1 -> Site-1 -> Enterprise-1`` and is the only case in the corpus that
  loads with **no errors at all** -- its one remaining registry entry is the Proteus deprecation
  warning every load records, which is the ``warnings=1`` in its row below. ``C02``/``C03``
  recover theirs too, which is why their object and graph counts rose.
- (open) ``E14``'s one remaining error, and ``C03``'s rise from 8 to 9, are the same thing: the
  generated classes do not permit ``IndustrialComplex`` as the ``parentStructure`` of a
  ``ProcessPlant``, and E14, C02 and C03 all assert that link. The parser reports it rather than
  dropping it silently. Fixing it means changing the class generator, not the parser.
- (both fixed) ``test_xml_export_is_schema_valid`` now passes for all 35 cases. The
  export used to write Proteus ids through unchanged, and a hyphenated id such as ``Tank-1``
  violates the schema's ``id-pattern``; ids are now mapped onto ones the schema accepts. The
  last three then failed on ``xsd:ID`` uniqueness instead, because the instrumentation drawing
  path composed one ``InstrumentationNodePosition`` into two ``RepresentationGroup``s, which
  ``test_composition_tree_is_a_tree`` now pins for every case.

``source_nodes``/``target_nodes`` used to be ``0`` for every row: the parser read
``FromNode`` and ``ToNode`` and then discarded both indices. It now resolves them, so these
columns record what each *document* carries. The zeros that remain are the source's, not
pyDEXPI's -- ``I02`` and ``I05`` write no endpoint attributes at all, and the lopsided rows are
lopsided in the XML (``P03`` has only ``FromID``/``FromNode``, ``P04`` only ``ToID``/``ToNode``).

``E06``, ``I01``, ``I03``, ``I13``, ``P01`` and ``P02`` each used to carry a second warning,
"Source node with ID ... not found in registry": the drawing pass looked up connection-point
positions for a segment's outer ``Connection`` even in files that draw nothing. Centerline
lines are now bound from each pipe's own end nodes, and only where there is a line to bind,
so those rows are down to the Proteus deprecation notice alone.

See ``data/dexpi_training_test_cases/README.md`` for provenance, and AGENTS.md for how this
corpus is meant to be used.
"""

from __future__ import annotations

import collections
import functools
import subprocess
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path

import pytest
from lxml import etree

from pydexpi.hashing import canonical_json_equality
from pydexpi.loaders import DexpiXmlSerializer, JsonSerializer
from pydexpi.loaders.error_registry import ErrorLevels, ErrorRegistry
from pydexpi.loaders.proteus_serializer import ProteusSerializer
from pydexpi.loaders.public import get_graph
from pydexpi.loaders.xml_parsing import parse_xml_file
from pydexpi.pydexpi_classes.core import diagram as core_diagram
from pydexpi.pydexpi_classes.plant import diagram as plant_diagram
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel
from pydexpi.toolkits import model_toolkit as mt
from pydexpi.validation.rules.model_composition_tree_unique import ModelCompositionTreeUnique
from tests.conftest import with_exported_xml_ids

#: Resolved from ``__file__`` rather than the CWD: a corpus that silently resolved to nothing
#: would collect zero tests instead of failing, which is the one outcome this suite must not
#: have. ``test_corpus_is_complete`` is the backstop for that.
CORPUS = Path(__file__).resolve().parents[2] / "data" / "dexpi_training_test_cases"

XSD = Path(__file__).resolve().parents[2] / "data" / "DEXPI_XML_Schema.xsd"


@dataclass(frozen=True)
class Case:
    """One vendored test case and the behaviour pyDEXPI currently exhibits on it."""

    filename: str
    objects: int
    critical: int
    errors: int
    warnings: int
    nodes: int
    edges: int
    segments: int
    source_nodes: int
    target_nodes: int


def _case(filename: str, **counts: int) -> Case:
    return Case(filename, **counts)


# fmt: off
# Deliberately hand-aligned: this table is read as a coverage map, one row per DEXPI test
# case, and ruff's one-argument-per-line expansion would bury it in ~400 lines.
CASES: tuple[Case, ...] = (
    _case("C01V04-VER.EX01.xml", objects=1574, critical=0, errors=0, warnings=9,
          nodes=36, edges=39, segments=23, source_nodes=21, target_nodes=21),
    _case("C02V03-VER.EX02.xml", objects=527, critical=0, errors=16, warnings=10,
          nodes=22, edges=24, segments=9, source_nodes=9, target_nodes=8),
    _case("C03V04-VER.EX02.xml", objects=265, critical=0, errors=2, warnings=18,
          nodes=18, edges=14, segments=5, source_nodes=5, target_nodes=5),
    _case("E01V02-VER.EX01.xml", objects=5, critical=0, errors=0, warnings=1,
          nodes=1, edges=0, segments=0, source_nodes=0, target_nodes=0),
    _case("E02V02-VER.EX01.xml", objects=15, critical=0, errors=0, warnings=1,
          nodes=1, edges=0, segments=0, source_nodes=0, target_nodes=0),
    _case("E03V01-VER.EX01.xml", objects=6, critical=0, errors=0, warnings=1,
          nodes=1, edges=0, segments=0, source_nodes=0, target_nodes=0),
    _case("E04V01-VER.EX01.xml", objects=9, critical=0, errors=0, warnings=1,
          nodes=1, edges=0, segments=0, source_nodes=0, target_nodes=0),
    _case("E05V01-VER.EX01.xml", objects=12, critical=0, errors=0, warnings=1,
          nodes=2, edges=0, segments=0, source_nodes=0, target_nodes=0),
    _case("E06V01-VER.EX01.xml", objects=19, critical=0, errors=0, warnings=1,
          nodes=2, edges=1, segments=1, source_nodes=1, target_nodes=1),
    _case("E07V01-VER.EX01.xml", objects=11, critical=0, errors=0, warnings=1,
          nodes=1, edges=0, segments=0, source_nodes=0, target_nodes=0),
    _case("E08V01-VER.EX01.xml", objects=11, critical=0, errors=0, warnings=1,
          nodes=1, edges=0, segments=0, source_nodes=0, target_nodes=0),
    _case("E09V01-VER.EX01.xml", objects=3, critical=0, errors=0, warnings=1,
          nodes=1, edges=0, segments=0, source_nodes=0, target_nodes=0),
    _case("E11V01-VER.EX01.xml", objects=5, critical=0, errors=0, warnings=1,
          nodes=1, edges=0, segments=0, source_nodes=0, target_nodes=0),
    _case("E12V01-VER.EX01.xml", objects=13, critical=0, errors=0, warnings=1,
          nodes=1, edges=0, segments=0, source_nodes=0, target_nodes=0),
    _case("E13V01-VER.EX01.xml", objects=7, critical=0, errors=0, warnings=1,
          nodes=5, edges=4, segments=0, source_nodes=0, target_nodes=0),
    _case("E14V01-VER.EX01.xml", objects=8, critical=0, errors=1, warnings=1,
          nodes=6, edges=4, segments=0, source_nodes=0, target_nodes=0),
    _case("I01V01-VER.EX01.xml", objects=14, critical=0, errors=0, warnings=1,
          nodes=4, edges=3, segments=1, source_nodes=1, target_nodes=1),
    _case("I02V01-VER.EX01.xml", objects=16, critical=0, errors=0, warnings=1,
          nodes=3, edges=2, segments=1, source_nodes=0, target_nodes=0),
    _case("I03V01-VER.EX01.xml", objects=26, critical=0, errors=0, warnings=1,
          nodes=6, edges=5, segments=2, source_nodes=1, target_nodes=1),
    _case("I04V01-VER.EX01.xml", objects=25, critical=0, errors=0, warnings=1,
          nodes=5, edges=4, segments=2, source_nodes=0, target_nodes=0),
    _case("I05V01-VER.EX01.xml", objects=29, critical=0, errors=0, warnings=1,
          nodes=9, edges=7, segments=2, source_nodes=0, target_nodes=0),
    _case("I06V01-VER.EX01.xml", objects=26, critical=0, errors=0, warnings=1,
          nodes=6, edges=7, segments=1, source_nodes=0, target_nodes=0),
    _case("I07V01-VER.EX01.xml", objects=17, critical=0, errors=0, warnings=1,
          nodes=6, edges=4, segments=1, source_nodes=0, target_nodes=0),
    _case("I08V01-VER.EX01.xml", objects=21, critical=0, errors=0, warnings=1,
          nodes=7, edges=6, segments=1, source_nodes=0, target_nodes=0),
    _case("I09V01-VER.EX01.xml", objects=9, critical=0, errors=0, warnings=1,
          nodes=3, edges=2, segments=0, source_nodes=0, target_nodes=0),
    _case("I10V01-VER.EX01.xml", objects=9, critical=0, errors=0, warnings=1,
          nodes=3, edges=1, segments=1, source_nodes=0, target_nodes=0),
    _case("I11V01-VER.EX01.xml", objects=13, critical=0, errors=0, warnings=1,
          nodes=3, edges=2, segments=1, source_nodes=0, target_nodes=0),
    _case("I12V01-VER.EX01.xml", objects=16, critical=0, errors=0, warnings=1,
          nodes=3, edges=2, segments=1, source_nodes=0, target_nodes=0),
    _case("I13V01-VER.EX01.xml", objects=26, critical=0, errors=0, warnings=1,
          nodes=6, edges=5, segments=3, source_nodes=2, target_nodes=2),
    _case("I14V01-VER.EX01.xml", objects=15, critical=0, errors=0, warnings=1,
          nodes=4, edges=3, segments=1, source_nodes=0, target_nodes=0),
    _case("I15V01-VER.EX01.xml", objects=13, critical=0, errors=0, warnings=1,
          nodes=4, edges=4, segments=0, source_nodes=0, target_nodes=0),
    _case("P01V01-VER.EX01.xml", objects=11, critical=0, errors=0, warnings=1,
          nodes=2, edges=1, segments=1, source_nodes=1, target_nodes=1),
    _case("P02V01-VER.EX01.xml", objects=11, critical=0, errors=0, warnings=1,
          nodes=3, edges=2, segments=1, source_nodes=1, target_nodes=1),
    _case("P03V01-VER.EX01.xml", objects=8, critical=0, errors=0, warnings=1,
          nodes=1, edges=0, segments=1, source_nodes=1, target_nodes=0),
    _case("P04V01-VER.EX01.xml", objects=13, critical=0, errors=0, warnings=1,
          nodes=1, edges=0, segments=2, source_nodes=0, target_nodes=2),
)
# fmt: on

#: Parametrization ids are the upstream case codes (``C01V04``, ``P01V01``, ...), so a failure
#: names the DEXPI test case directly.
PARAMS = [pytest.param(case, id=case.filename.split("-")[0]) for case in CASES]


@functools.cache
def _load(filename: str) -> tuple[EngineeringModel, ErrorRegistry]:
    """Load one case, caching across tests.

    Loading the corpus is the expensive part of this module and every test here reads the model
    without mutating it, so unlike ``loaded_example_dexpi`` in ``tests/conftest.py`` there is no
    need for a per-test deep copy.

    Python warnings are suppressed for the duration of the load so that the recorded counts
    describe *the document*, and only the document. They would not otherwise: the parser wraps
    attribute parsing in a broad ``except`` that records the exception in the registry, so under
    the suite-wide ``filterwarnings = ["error"]`` a Python warning raised in there is promoted
    into an *extra registry error*. ``C01V04`` hits exactly that, via the
    ``typing.ForwardRef._evaluate`` ``DeprecationWarning`` described in
    ``test_generic_attribute_parsing_is_warning_free``. Worse, ``warnings`` deduplicates per
    code location, so whether the extra error appears depends on whether an earlier test in the
    session already tripped it -- which made ``C01V04``'s count differ between running this
    module alone and running it after ``test_integration_proteus_serializer``.

    Nothing is hidden by this: the warning itself is asserted on directly, below.
    """
    serializer = ProteusSerializer()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = serializer.load_from_bytes((CORPUS / filename).read_bytes())
    return model, serializer.get_loading_errors()


def _segments(model: EngineeringModel) -> list:
    """Every piping network segment in the model, flattened across systems."""
    return [
        segment
        for system in (model.conceptualModel.pipingNetworkSystems or [])
        for segment in (system.segments or [])
    ]


def test_corpus_is_complete():
    """Fail loudly on a bad checkout rather than quietly parametrizing over nothing."""
    on_disk = sorted(path.name for path in CORPUS.glob("*.xml"))
    assert on_disk == sorted(case.filename for case in CASES)
    assert len(on_disk) == 35


@pytest.mark.parametrize("case", PARAMS)
def test_loads_without_raising(case: Case):
    """Every file parses to an EngineeringModel; nothing in the corpus aborts the loader."""
    model, _ = _load(case.filename)
    assert isinstance(model, EngineeringModel)


@pytest.mark.parametrize("case", PARAMS)
def test_object_count(case: Case):
    """Pin how much of each document survives into the model."""
    model, _ = _load(case.filename)
    assert len(mt.get_all_instances_in_model(model)) == case.objects


@pytest.mark.parametrize("case", PARAMS)
def test_error_counts_by_level(case: Case):
    """Pin what each file costs, split by level, so a fix moves a visible number.

    INFO is deliberately excluded: it is parser chatter, not a statement about the document.
    """
    _, registry = _load(case.filename)
    counted = {
        level: len(registry.get_errors([level]))
        for level in (ErrorLevels.CRITICAL, ErrorLevels.ERROR, ErrorLevels.WARNING)
    }
    assert counted == {
        ErrorLevels.CRITICAL: case.critical,
        ErrorLevels.ERROR: case.errors,
        ErrorLevels.WARNING: case.warnings,
    }


@pytest.mark.parametrize("case", PARAMS)
def test_conceptual_graph_shape(case: Case):
    """Pin the conceptual graph, the level most downstream consumers actually query."""
    model, _ = _load(case.filename)
    graph = get_graph(model, graph_level="conceptual")
    assert (graph.number_of_nodes(), graph.number_of_edges()) == (case.nodes, case.edges)


@pytest.mark.parametrize("case", PARAMS)
def test_segment_endpoint_nodes(case: Case):
    """Pin how many segments know *which port* they attach to, not just which item.

    Non-zero wherever the document carries ``FromNode``/``ToNode``; see the module docstring
    for why the remaining zeros are the source's and not pyDEXPI's.
    """
    model, _ = _load(case.filename)
    segments = _segments(model)
    assert len(segments) == case.segments
    assert sum(segment.sourceNode is not None for segment in segments) == case.source_nodes
    assert sum(segment.targetNode is not None for segment in segments) == case.target_nodes


@pytest.mark.parametrize("case", PARAMS)
def test_composition_tree_is_a_tree(case: Case):
    """No object is composed twice -- the MANDATORY rule that the tree is a tree.

    The instrumentation drawing path used to add a signal line's two endpoint
    ``InstrumentationNodePosition``s to the line's own group, although each one already
    belongs to the group of the item it sits on. ``nodePositions`` is a composition
    attribute, so one position lived in two groups: a consumer walking composition saw it
    twice, code moving one group silently moved another item's port, and the XML export
    wrote the same ``xsd:ID`` twice. ``C01V04`` carried 12 of them, ``C02V03`` 8 and
    ``C03V04`` 2.

    Pinned for every case rather than those three, so a second path growing the same habit is
    caught wherever it appears.
    """
    model, _ = _load(case.filename)

    assert ModelCompositionTreeUnique().validate(model) == []


def test_a_signal_line_binds_its_endpoints_by_reference():
    """The line keeps both endpoints; it just no longer owns them.

    Deleting the double composition must not cost the drawing anything, so this pins the other
    half: every signal line in ``C01V04`` still names the position at each end, that position
    is composed exactly once, and the owner is the group of the item the port sits on rather
    than the line's own group.
    """
    model, _ = _load("C01V04-VER.EX01.xml")
    groups = [
        instance
        for instance in mt.get_all_instances_in_model(model)
        if isinstance(instance, core_diagram.RepresentationGroup)
    ]
    owners = collections.Counter(
        id(position) for group in groups for position in group.nodePositions
    )
    lines = [
        (group, element)
        for group in groups
        for sub in group.groups
        if isinstance(sub, core_diagram.Static)
        for element in sub.elements
        if isinstance(element, core_diagram.ConnectorLine)
        and isinstance(element.source, plant_diagram.InstrumentationNodePosition)
    ]

    assert len(lines) == 6, "C01V04 draws six signal lines"
    for group, line in lines:
        assert line.source is not None and line.target is not None
        assert group.nodePositions == [], "the line's own group owns no position"
        for end in (line.source, line.target):
            assert owners[id(end)] == 1


@pytest.mark.parametrize("case", PARAMS)
def test_no_spurious_registry_lookup_warnings(case: Case):
    """ "Source node with ID X not found in registry" must mean something is wrong.

    The drawing passes bind lines to node positions through a synthetic
    ``<id>_cp_node_positions`` registry key, which only exists when the file has a
    ``<Drawing>``. The loader runs the drawing *reference* pass unconditionally, so on a
    file without one the lookup could not succeed and reported a failure that was not one --
    on ``P01``, the minimal "pipe between two nozzles" case, inviting exactly the wrong
    conclusion.

    The piping half went when centerlines started binding from each pipe's own end nodes and
    stopped looking anything up; the instrumentation half is the guard in
    ``InformationFlowParser.drawing_reference_pass``. This pins the outcome rather than either
    mechanism, so a third path that reintroduces the lookup is caught here too.
    """
    _, registry = _load(case.filename)

    assert [
        entry.message for entry in registry.get_errors() if "not found in registry" in entry.message
    ] == []


def test_a_file_without_a_drawing_reports_nothing_about_node_positions(tmp_path):
    """The same file, with its ``<Drawing>`` removed, stays quiet.

    ``C03V04`` is the corpus case that carries an ``InformationFlow`` whose ``Connection``
    names all four of ``FromID``/``ToID``/``FromNode``/``ToNode``, which is the combination
    that triggered the lookup. Stripping the drawing is how a real drawing-less document
    reaches this path -- the corpus files that *have* no ``Drawing`` happen to carry no such
    ``InformationFlow``, so without this the instrumentation half of the fix is untested.
    """
    tree = parse_xml_file(CORPUS / "C03V04-VER.EX02.xml")
    for drawing in tree.getroot().findall(".//Drawing"):
        drawing.getparent().remove(drawing)
    stripped = tmp_path / "no_drawing.xml"
    stripped.write_bytes(etree.tostring(tree))

    serializer = ProteusSerializer()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = serializer.load(tmp_path, stripped.name)

    assert model is not None
    assert [
        entry.message
        for entry in serializer.get_loading_errors().get_errors()
        if "not found in registry" in entry.message
    ] == []


@pytest.mark.parametrize("case", PARAMS)
def test_critical_means_the_model_did_not_load(case: Case):
    """CRITICAL is defined as "prevents loading the model entirely", so a file that loads
    cannot carry one.

    ``C02`` and ``C03`` used to, for omitting ``OriginatingSystemVendor`` and
    ``OriginatingSystemVersion`` from ``PlantInformation`` -- while loading completely,
    producing a full conceptual graph and round-tripping byte-stably. A level that
    fires on models that load fine is not one a caller can branch on to reject a document, so
    callers learn to ignore it. Those two are now ERROR, the level the registry defines for
    data the source does not carry and the model therefore lacks.

    This asserts the invariant rather than the two files, so the next check that reaches for
    CRITICAL without aborting is caught here. It holds in the code as well as on the corpus:
    the three remaining CRITICAL registrations all abort -- malformed XML re-raises
    (``core.py``), a missing ``PlantInformation`` tag raises its ``ValueError``, and the
    unknown-component-parser case carries an ``InternalParserError``, which
    ``ErrorRegistry.register_registry_entry`` re-raises before returning.
    """
    model, registry = _load(case.filename)

    assert model is not None
    assert registry.get_errors([ErrorLevels.CRITICAL]) == []


def test_absent_provenance_is_reported_as_a_loss_and_named():
    """The report survives the level change: it still names the fields, and says what the
    consequence is, so the caller can decide whether an unattributed drawing is acceptable."""
    _, registry = _load("C02V03-VER.EX02.xml")

    (entry,) = [
        entry
        for entry in registry.get_errors([ErrorLevels.ERROR])
        if "PlantInformation" in entry.message
    ]
    assert "OriginatingSystemVendor" in entry.message
    assert "OriginatingSystemVersion" in entry.message
    # Named as the attributes that actually stay unset. These feed EngineeringModel, not
    # conceptualModel.metaData, and it is EngineeringModel that model_provenance reads.
    assert "originatingSystemVendorName" in entry.message


@pytest.mark.parametrize("serializer_factory", [DexpiXmlSerializer, JsonSerializer])
@pytest.mark.parametrize("case", PARAMS)
def test_round_trip_is_stable(case: Case, serializer_factory):
    """Proteus in, DEXPI 2.0 out: export -> load -> export must not drift.

    Proteus itself cannot be written back (``ProteusSerializer`` raises on save), so the only
    round trip available is through the DEXPI 2.0 serializers. Byte equality on the re-export
    catches ordering drift; ``canonical_json_equality`` catches it order-insensitively.

    The DEXPI XML side compares against the source model with its ids mapped as the export
    writes them: JSON has no id pattern and keeps the Proteus spelling, XML cannot.
    """
    model, _ = _load(case.filename)
    exported = serializer_factory().export_to_bytes(model)
    reloaded = serializer_factory().load_from_bytes(exported)
    expected = with_exported_xml_ids(model) if serializer_factory is DexpiXmlSerializer else model
    assert serializer_factory().export_to_bytes(reloaded) == exported
    assert canonical_json_equality(expected, reloaded)


def test_generic_attribute_parsing_is_warning_free():
    """Loading a file with generic attributes must not raise a Python warning.

    The parser used to resolve a forward-referenced annotation through
    ``typing.ForwardRef._evaluate`` without ``type_params``, which Python deprecates and will
    disallow in 3.15. It now uses ``typing.get_type_hints``, which is public and takes the same
    argument on 3.12 and 3.13.

    It matters beyond tidiness because of where it landed: the surrounding broad ``except``
    turns any warning raised there into a registry error under the suite's
    ``filterwarnings = ["error"]``, so the deprecation discarded a whole attribute set of
    ``C01V04`` -- the last one this fix recovers.

    Run in a subprocess under ``-W error`` because ``warnings`` deduplicates per code location
    and every other test in this module has already loaded the corpus by the time this runs.
    In-process the warning would simply not fire again, and the check would pass for the wrong
    reason -- which it did, before this was moved out of process.
    """
    probe = (
        "import pathlib, sys;"
        "from pydexpi.loaders.proteus_serializer import ProteusSerializer;"
        "s = ProteusSerializer();"
        "s.load_from_bytes(pathlib.Path(sys.argv[1]).read_bytes());"
        "print(sum('ForwardRef' in e.message for e in s.get_loading_errors().get_errors()))"
    )
    completed = subprocess.run(
        [sys.executable, "-W", "error", "-c", probe, str(CORPUS / "C01V04-VER.EX01.xml")],
        capture_output=True,
        text=True,
        check=True,
        cwd=CORPUS.parents[1],
    )
    assert completed.stdout.strip() == "0", completed.stdout


@pytest.mark.parametrize("case", PARAMS)
def test_xml_export_is_schema_valid(case: Case, tmp_path: Path):
    """Exported DEXPI XML must validate against the schema that ships with the repository.

    It used to fail for every Proteus-sourced file on the ``id-pattern``
    ``[A-Za-z_][A-Za-z_0-9]*``, which ``Tank-1`` does not match; the export now maps each id
    onto one the schema accepts. Three cases then failed on ``xsd:ID`` uniqueness
    instead, because one ``InstrumentationNodePosition`` was composed into two
    ``RepresentationGroup``s and so written twice. Both are fixed, and all 35 pass --
    this asserts it for every case rather than carrying an exemption list.
    """
    model, _ = _load(case.filename)
    DexpiXmlSerializer().save(model, tmp_path, case.filename.removesuffix(".xml"))
    DexpiXmlSerializer.validate_xml_schema(tmp_path / case.filename, XSD)
