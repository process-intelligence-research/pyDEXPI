"""Integration tests for the bpmn2dexpi DEXPI Process export.

`data/exports/bpmn2dexpi/process-model-dexpi.xml` is the third DEXPI process model available to
us and the cleanest: it is the only one that supplies `Identifier` throughout, so it exercises
the loader's *strict* path on real data, which neither file in `data/dexpi_process_examples/`
can. It is DEXPI 2.0 native XML, not Proteus.

Each test here pins one property of the file, so a revised export — or a change to the generated
classes — surfaces as a failure rather than passing unnoticed.

The file is DEXPI 2.0 and the classes are DEXPI 2.0.1, so it is read through the 2.0 ->
2.0.1 conversion (`pydexpi.loaders.compat`): its 12 `MaterialStateType`s and 12 `Composition`s move
out of the model-level containers 2.0.1 removed into the `MaterialState` / `MaterialStateType` that
names each one, `MoleFractiona` is read as `MoleFractions`, and `PercentageUnit` as `RatioUnit`.
`tests/test_loaders/test_process_model_loading.py` pins the totals.
"""

from collections import Counter
from pathlib import Path

import pytest

from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import (
    MaterialStateType,
    QualifiedValue,
    Undefined,
)
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

#: Anchored on this file rather than the working directory, so the suite behaves the same
#: from the repository root and from `tests/` (AGENTS.md, "Test paths must not depend on the
#: working directory"). A module-level constant cannot take a fixture.
REPO_ROOT = Path(__file__).resolve().parents[2]
BPMN2DEXPI_FILE = REPO_ROOT / "data" / "exports" / "bpmn2dexpi" / "process-model-dexpi.xml"

#: What the default (lenient) load reports as "is not a valid ... attribute" only because the
#: classes are DEXPI 2.0.1 and the file DEXPI 2.0, keyed by (class, attribute). The 2.0 -> 2.0.1
#: conversion converts the 38 that the two models' renames and re-owning caused (the two removed
#: containers, 12 `MoleFractiona`, 12 `State` and 12 `Composition` references). The 18
#: `("MaterialPort", "subReference")` R2 still reported here are read since R3: the file writes
#: SubReference as `<ObjectReference>` inside `<Components>`, which pyDEXPI dropped silently while
#: the field was a composition, reported once it became a reference (PORT-SUBREFERENCE), and now
#: reads as one. Nothing is left.
_V2_0_1: dict[tuple[str, str], int] = {}


def _load(strict: bool = False):
    """Load the export, returning the conceptual model and the serializer that read it."""
    serializer = DexpiXmlSerializer(strict=strict)
    model = serializer.load_from_string(BPMN2DEXPI_FILE.read_text(encoding="utf-8"))
    assert model is not None, "loader returned None instead of an EngineeringModel"
    return model.conceptualModel, serializer


def _errors(serializer):
    return [e for e in serializer.loader.error_registry.get_errors() if e.level == "error"]


def _state_types(conceptual) -> list[MaterialStateType]:
    """Every MaterialStateType in the model: DEXPI 2.0.1 composes them under MaterialState."""
    return [i for i in get_all_instances_in_model(conceptual) if isinstance(i, MaterialStateType)]


class TestTopology:
    """What the export gets right, and what the process-loading work buys."""

    def test_every_process_connection_resolves_at_both_ends(self):
        """All 59 connections link a source and a target, through the Stream/Port cycle.

        On `main` this file does not load at all — `_is_list_field` raises
        `KeyError: 'massFlow'` before any object is built.
        """
        conceptual, _ = _load()

        assert type(conceptual).__name__ == "ProcessModel"
        assert len(conceptual.processSteps) == 11
        assert len(conceptual.processConnections) == 59

        wired = [
            c
            for c in conceptual.processConnections
            if c.source is not None and c.target is not None
        ]
        assert len(wired) == 59

        # The back-references close onto the same Stream instance, not a copy.
        for connection in wired:
            for port in (connection.source, connection.target):
                if port.connectorReference is not None:
                    assert port.connectorReference is connection

    def test_no_mandatory_attribute_is_ever_waived_for_this_file(self):
        """This export supplies `Identifier` throughout, unlike every other process file we have.

        `strict=False` exists because real process exports omit mandatory `Identifier` on almost
        every object. This one does not, so nothing is ever waived on that count — which is what
        makes it the only fixture exercising the strict path on real data. Leniency still changes
        the outcome here, but through dropped *values*, not absent attributes.
        """
        strict_model, strict_serializer = _load(strict=True)
        lenient_model, _ = _load(strict=False)

        assert len(strict_model.processSteps) == len(lenient_model.processSteps) == 11
        assert len(strict_model.processConnections) == len(lenient_model.processConnections) == 59

        waived = [
            e
            for e in strict_serializer.loader.error_registry.get_errors()
            if "omits the mandatory attribute" in e.message
        ]
        assert waived == []


class TestSourceFileIssues:
    """Defects in the export, pinned so a revised version shows up as a failure."""

    def test_description_as_plain_string_costs_the_object_under_strict(self):
        """The `Description` typing costs the most objects.

        DEXPI types `Description` as a `MultiLanguageString`; the export writes a bare `String`.
        Under strict that fails validation and the whole owning object is discarded — every
        MaterialStateType, MaterialComponent and MaterialTemplate in the file.
        """
        conceptual, serializer = _load(strict=True)

        # The conversion moves the 12 state types into their MaterialStates, and their own
        # Description then costs them -- and, since 2.0.1 composes it there, the Composition each
        # one holds (`test_process_model_loading.py` pins that as bpmn-strict).
        assert _state_types(conceptual) == []
        assert conceptual.materialComponents == []
        assert conceptual.materialTemplates == []

        description_failures = [
            e
            for e in _errors(serializer)
            if "MultiLanguageString" in e.message and "description" in e.message
        ]
        assert len(description_failures) == 42

    def test_lenient_loading_recovers_those_objects_without_their_descriptions(self):
        """The same defect costs only the description once the loader is not strict.

        This is the payoff for dropping unusable values instead of their objects: the file's
        material data comes back, minus the descriptions it serialised wrongly.
        """
        conceptual, serializer = _load(strict=False)

        # The 12 MaterialStateTypes, as before the 2.0.1 regeneration -- now each in the State of
        # the MaterialState that names it, holding its Composition, as DEXPI 2.0.1 composes them.
        state_types = _state_types(conceptual)
        assert len(state_types) == 12
        assert all(state_type.description is None for state_type in state_types)
        assert all(state_type.composition is not None for state_type in state_types)
        assert {id(state.state) for state in conceptual.materialStates} == {
            id(state_type) for state_type in state_types
        }
        assert len(conceptual.materialComponents) == 9
        assert len(conceptual.materialTemplates) == 2

        # 79 before the 2.0.1 regeneration. The 19 `<Undefined/>` values are representable now
        # (QV-VALUE-UNION), and the 12 Composition vectors fit and load, in `RatioUnit` --
        # with all eight values each since R3 reads the eight `<Data property="Values">` the file
        # writes for each as one list.
        reported = [e for e in _errors(serializer) if "cannot represent" in e.message]
        assert len(reported) == 48

    def test_material_states_survive_only_through_a_generated_class_anomaly(self):
        """The `Description` typing and a generated class anomaly together.

        `MaterialState` carries the same malformed `Description` as `MaterialStateType`, but
        loads anyway because `MaterialState.description` is typed `str` — the sole exception
        among 140 classes. If the generated classes are ever regularised, these 12 objects start
        failing like the rest, and this test is the warning.
        """
        from pydexpi import pydexpi_classes as classes

        assert classes.MaterialState.model_fields["description"].annotation is str
        assert (
            classes.MaterialStateType.model_fields["description"].annotation
            is classes.MultiLanguageString
        )

        conceptual, _ = _load()
        assert len(conceptual.materialStates) == 12

    def test_instrumentation_activities_are_nested_under_sub_process_steps(self):
        """Instrumentation activities under sub-steps, masked by the `Description` typing.

        The export puts `MeasuringProcessVariable` / `ControllingProcessVariable` inside
        `SubProcessSteps`, but they are `InstrumentationActivity` subclasses and
        `ProcessStep.subProcessSteps` takes `ProcessStep`. They only fail to reach the parent
        because their `Description` kills them first. Repairing the `Description` typing alone would drop the
        process steps from 11 to 6, so this test guards against a partial fix being read as an
        improvement.
        """
        from pydexpi import pydexpi_classes as classes

        assert not issubclass(classes.MeasuringProcessVariable, classes.ProcessStep)
        assert not issubclass(classes.ControllingProcessVariable, classes.ProcessStep)

        raw = BPMN2DEXPI_FILE.read_text(encoding="utf-8")
        assert 'property="SubProcessSteps"' in raw

        # The parent steps survive today only because those children never instantiate.
        conceptual, _ = _load()
        assert len(conceptual.processSteps) == 11

    def test_the_material_template_reference_is_a_symptom_not_a_defect(self):
        """`uuid_TEP_MaterialTemplate` looks dangling under strict, but the file declares it.

        The 11 `not found in registry` errors are downstream of the `Description` typing: the MaterialTemplate
        carrying that id is destroyed by its own malformed Description, so every reference to it
        then fails. Load leniently and the template survives and all 11 references resolve. Worth
        a test because the strict output invites exactly the wrong bug report to the tool author.
        """
        from lxml import etree

        root = etree.parse(str(BPMN2DEXPI_FILE)).getroot()
        declared = {obj.get("id") for obj in root.iter("Object") if obj.get("id")}
        referenced = {
            target.lstrip("#")
            for ref in root.iter("References")
            for target in (ref.get("objects") or "").split()
        }
        assert "uuid_TEP_MaterialTemplate" in declared
        assert referenced - declared == set(), "the file has no dangling references"

        _, strict_serializer = _load(strict=True)
        strict_failures = [
            e
            for e in _errors(strict_serializer)
            if "uuid_TEP_MaterialTemplate" in e.message and "not found in registry" in e.message
        ]
        assert len(strict_failures) == 11

        _, lenient_serializer = _load(strict=False)
        assert [
            e for e in _errors(lenient_serializer) if "not found in registry" in e.message
        ] == []

    def test_non_dexpi_thermodynamic_attributes_are_reported_not_silently_dropped(self):
        """Real engineering data the model has no home for.

        Antoine coefficients, molecular weights and heat capacities are attached to
        `MaterialComponent`, which in DEXPI 2.0 carries only description, identifier and label.
        They are ignored, but they must be *reported* while they are — that is the only signal
        anyone gets that the data was there.
        """
        _, serializer = _load()

        ignored = Counter()
        for entry in serializer.loader.error_registry.get_errors():
            if "is not a valid" in entry.message:
                name = entry.message.split("'")[1]
                owner = entry.message.split("class ")[1].split()[0]
                ignored[(owner, name)] += 1

        # Reported because the classes are DEXPI 2.0.1 and the file is 2.0, not because the file
        # invents them; none of these was reported before the regeneration.
        version_changes = {key: ignored.pop(key) for key in list(ignored) if key in _V2_0_1}
        assert version_changes == _V2_0_1

        assert sum(ignored.values()) == 97
        for name in ("antoineA", "molecularWeight", "liquidHeatCapacity", "moleFlow"):
            assert name in {attribute for _, attribute in ignored}


class TestGeneratedClassGaps:
    """Gaps in `pydexpi/pydexpi_classes/`, which is generated outside this repository."""

    def test_qualified_value_holds_undefined(self):
        """Loads since the DEXPI 2.0.1 regeneration.

        `Undefined` is DEXPI's general "not known" marker. `QualifiedValue.value` rejected it,
        costing all 19 of the file's under strict; it is now
        `float | int | PhysicalQuantity | PhysicalQuantityVector | Undefined` (the declared
        deviation QV-VALUE-UNION). 11 of them load; the other 8 sit on attributes their classes
        do not declare (see above), so they are reported there instead.
        """
        conceptual, serializer = _load(strict=True)

        undefined_rejections = [
            e
            for e in _errors(serializer)
            if "QualifiedValue" in e.message and "input_type=Undefined" in e.message
        ]
        assert undefined_rejections == []

        undefined = [
            i
            for i in get_all_instances_in_model(conceptual)
            if isinstance(i, QualifiedValue) and isinstance(i.value, Undefined)
        ]
        assert len(undefined) == 11

    @pytest.mark.parametrize("expected_count", [19])
    def test_undefined_qualified_values_are_present_in_the_source(self, expected_count):
        """The source really does use `<Undefined/>`; the rejection above is not a phantom."""
        from lxml import etree

        root = etree.parse(str(BPMN2DEXPI_FILE)).getroot()
        undefined_values = [
            data
            for obj in root.iter("Object")
            if (obj.get("type") or "").endswith("QualifiedValue")
            for data in obj.findall("Data")
            if data.get("property") == "Value" and len(data) and data[0].tag == "Undefined"
        ]
        assert len(undefined_values) == expected_count
