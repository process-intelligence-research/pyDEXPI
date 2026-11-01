"""Reading DEXPI 2.0 documents as DEXPI 2.0.1: `pydexpi.loaders.compat.dexpi_2_0_to_2_0_1`.

No real fixture shares an object between owners -- every real 2.0 file converts by moves alone --
so the copy algorithm is pinned on synthetic documents (`documents.py`), each written once and
read as DEXPI XML and as pyDEXPI JSON. The real files are pinned in
`test_process_model_loading.py::TestDexpi20FilesReadAsDexpi201`.
"""

from __future__ import annotations

import json
import warnings

import pytest

from pydexpi.loaders.compat import (
    ConversionRefusedError,
    json_document_version,
    json_reading_version,
    upgrade_json_document,
    upgrade_xml_document,
    xml_document_version,
    xml_reading_version,
)
from pydexpi.loaders.error_registry import ErrorRegistry
from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.xml_parsing import parse_xml_string
from pydexpi.loaders.xml_serializer import DexpiXmlDeserializationElement, DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EnergyUnit,
    MaterialState,
    MaterialStateType,
    RatioUnit,
)
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.validation.rules.model_composition_tree_unique import ModelCompositionTreeUnique
from pydexpi.validation.rules.model_references_in_composition_tree import (
    ModelReferencesInCompositionTree,
)

from .documents import (
    Enum,
    Obj,
    Quantity,
    composition,
    process_document,
    state,
    state_type,
    to_json,
    to_xml,
)

FORMATS = ("xml", "json")


def _serializer(fmt: str, strict: bool) -> DexpiXmlSerializer | JsonSerializer:
    return DexpiXmlSerializer(strict=strict) if fmt == "xml" else JsonSerializer(strict=strict)


def _render(document: Obj, fmt: str, version: str | None = "2.0") -> str:
    if fmt == "xml":
        return to_xml(document, version)
    # JSON declares 2.0 by not declaring; anything else is its dexpiVersion.
    return to_json(document, None if version == "2.0" else version)


def _load(document: Obj, fmt: str, *, strict: bool = False, version: str | None = "2.0"):
    """Load *document* in *fmt*; return the model and the registry entries."""
    serializer = _serializer(fmt, strict)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = serializer.load_from_string(_render(document, fmt, version))
    return model, serializer.get_loading_errors()


def _convert(document: Obj, fmt: str, *, strict: bool = False, version: str | None = "2.0"):
    """Convert *document*'s parsed tree without building it.

    Returns the converted tree as (id, class) pairs in document order, each object's references,
    whether it was converted, and the registry.
    """
    registry = ErrorRegistry()
    if fmt == "xml":
        top = DexpiXmlDeserializationElement.load_from_string(_render(document, fmt, version))
        converted = upgrade_xml_document(top.element, strict=strict, registry=registry)
        objects = [
            (o.get("id"), o.get("type").rsplit(".", 1)[-1].rsplit("/", 1)[-1])
            for o in top.element.iter("Object")
        ]
        references = {
            o.get("id"): sorted(
                token.lstrip("#")
                for r in o.findall("References")
                for token in r.get("objects").split()
            )
            for o in top.element.iter("Object")
        }
        return objects, references, converted, registry.get_errors()

    data = json.loads(_render(document, fmt, version))
    converted = upgrade_json_document(data, strict=strict, registry=registry)
    objects, references = [], {}

    def walk(obj):
        objects.append((obj.get("id"), obj["uri"].rsplit("/", 1)[-1]))
        refs = obj.get("reference", {})
        references[obj.get("id")] = sorted(
            target
            for value in refs.values()
            for target in (value if isinstance(value, list) else [value])
        )
        for value in obj.get("composition", {}).values():
            for kid in value if isinstance(value, list) else [value]:
                walk(kid)

    walk(data)
    return objects, references, converted, registry.get_errors()


def _by_id(model) -> dict[str, object]:
    return {i.id: i for i in get_all_instances_in_model(model) if getattr(i, "id", None)}


def _levels(entries) -> list[str]:
    return [str(entry.level) for entry in entries]


# ---------------------------------------------------------------------------
# Which version a document is
# ---------------------------------------------------------------------------


class TestDetection:
    @pytest.mark.parametrize(
        ("version", "declared", "unreadable"),
        [
            ("2.0", "2.0", False),
            ("2.0.1", "2.0.1", False),
            (None, None, False),
            ("3.0.0", None, True),
        ],
    )
    def test_xml_reads_the_import_uris(self, version, declared, unreadable):
        root = parse_xml_string(to_xml(process_document(), version))
        found = xml_document_version(root)
        assert (found.declared, found.unreadable) == (declared, unreadable)

    def test_xml_imports_naming_two_versions_are_unreadable(self):
        text = to_xml(process_document(), "2.0").replace(
            "models/2.0.0/Process", "models/2.0.1/Process"
        )
        found = xml_document_version(parse_xml_string(text))
        assert (found.declared, found.unreadable) == (None, True)
        assert "2.0 and 2.0.1" in found.evidence

    def test_another_vendors_import_names_no_dexpi_version(self):
        """A vendor may version its own models under ``/models/<n>/``; that is not DEXPI's."""
        vendor = '<Import prefix="Ext" source="https://vendor.example/models/1.0/Ext.xml"/>'
        text = to_xml(process_document(), "2.0.1").replace("<Import", vendor + "<Import", 1)

        found = xml_document_version(parse_xml_string(text))

        assert (found.declared, found.unreadable) == ("2.0.1", False)
        _, entries = _load(process_document(), "xml", version="2.0.1")  # the control
        serializer = DexpiXmlSerializer(strict=False)
        serializer.load_from_string(text)
        assert serializer.get_loading_errors() == entries == []

    @pytest.mark.parametrize(
        ("marker", "declared", "unreadable"),
        [
            (None, "2.0", False),  # no marker: everything pyDEXPI wrote before 2.0.1
            ("2.0", "2.0", False),
            ("2.0.0", "2.0", False),
            ("2.0.1", "2.0.1", False),
            ("3.0", None, True),
        ],
    )
    def test_json_reads_the_root_marker(self, marker, declared, unreadable):
        found = json_document_version(json.loads(to_json(process_document(), marker)))
        assert (found.declared, found.unreadable) == (declared, unreadable)

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_a_2_0_1_document_is_read_as_parsed(self, fmt):
        """Declared 2.0.1, a 2.0 construct is not converted: the loader reports it, as any typo."""
        document = process_document(compositions=[composition("C", 50.0, 50.0)])
        model, entries = _load(document, fmt, version="2.0.1")

        assert "info" not in _levels(entries)  # nothing renamed or moved
        messages = [e.message for e in entries]
        assert any("'compositions' is not a valid compositional attribute" in m for m in messages)
        assert any("'moleFractiona' is not a valid compositional attribute" in m for m in messages)
        assert model.conceptualModel is not None

    def test_an_undeclared_xml_document_is_read_by_its_content(self):
        """No Imports: 2.0 constructs make it 2.0, with a WARNING that this was inferred."""
        document = process_document(
            compositions=[composition("C")],
            state_types=[state_type("T", composition="C")],
            states=[state("S", state="T")],
        )
        model, entries = _load(document, "xml", version=None)

        assert entries[0].level == "warning"
        assert "declares" not in entries[0].message or "no <Import>" in entries[0].message
        assert "inferred" in entries[0].message
        assert "model-level ProcessModel.compositions (1)" in entries[0].message
        assert _by_id(model)["S"].state.composition.id == "C"

    def test_an_undeclared_document_holding_nothing_only_2_0_has_reports_nothing(self):
        model, entries = _load(process_document(states=[state("S")]), "xml", version=None)
        assert entries == []
        assert _by_id(model)["S"].identifier == "S"

    def test_an_unknown_version_is_warned_about_and_read_by_content(self):
        document = process_document(
            compositions=[composition("C")],
            state_types=[state_type("T", "C")],
            states=[state("S", state="T")],
        )
        model, entries = _load(document, "xml", version="3.0.0")

        assert _levels(entries)[:2] == ["warning", "warning"]
        assert "naming DEXPI 3.0.0" in entries[0].message
        assert "inferred" in entries[1].message
        assert _by_id(model)["S"].state.id == "T"

    @pytest.mark.parametrize(
        ("fmt", "version", "expected"),
        [
            ("xml", "2.0", "2.0"),
            ("xml", "2.0.1", "2.0.1"),
            ("json", "2.0", "2.0"),
            ("json", "2.0.1", "2.0.1"),
        ],
    )
    def test_the_reading_version_is_the_declared_one(self, fmt, version, expected):
        text = _render(process_document(), fmt, version)
        if fmt == "xml":
            found = xml_reading_version(
                DexpiXmlDeserializationElement.load_from_string(text).element
            )
        else:
            found = json_reading_version(json.loads(text))
        assert found.declared == expected

    def test_the_reading_version_of_an_undeclared_document_is_inferred(self):
        with_2_0 = process_document(compositions=[composition("C")])
        without = process_document()
        for document, expected in ((with_2_0, "2.0"), (without, "2.0.1")):
            top = DexpiXmlDeserializationElement.load_from_string(to_xml(document, None))
            assert xml_reading_version(top.element).declared == expected


# ---------------------------------------------------------------------------
# Renames and the changed kind
# ---------------------------------------------------------------------------


def _storage_document() -> Obj:
    """A StoringThermalEnergy and a StoringMaterial, both with a 2.0 ``Capacity``."""
    kwh = Quantity(5.0, Enum("EnergyUnit", "KilowattHour"))
    cubic = Quantity(2.0, Enum("VolumeUnit", "MetreCubed"))
    thermal = Obj(
        "heat",
        "StoringThermalEnergy",
        comps={"capacity": [Obj("heat-cap", "QualifiedValue", data={"value": kwh})]},
        data={"identifier": "E-1"},
    )
    tank = Obj(
        "tank",
        "StoringMaterial",
        comps={"capacity": [Obj("tank-cap", "QualifiedValue", data={"value": cubic})]},
        data={"identifier": "T-1"},
    )
    recovery = Quantity(85.0, Enum("PercentageUnit", "Percent"))
    separator = Obj(
        "sep",
        "Separating",
        comps={"productRecovery": [Obj("sep-rec", "QualifiedValue", data={"value": recovery})]},
        data={"identifier": "S-1"},
    )
    return process_document(process={"processSteps": [thermal, tank, separator]})


class TestRenames:
    @pytest.mark.parametrize("fmt", FORMATS)
    def test_capacity_is_charge_capacity_on_the_storing_energy_family_only(self, fmt):
        model, entries = _load(_storage_document(), fmt)
        objects = _by_id(model)

        (charge,) = objects["heat"].chargeCapacity
        assert charge.id == "heat-cap"
        assert charge.value.value == 5.0
        assert charge.value.unit is EnergyUnit.KILOWATTHOUR
        # StoringMaterial keeps its Capacity, in 2.0.1 as in 2.0.
        assert [q.id for q in objects["tank"].capacity] == ["tank-cap"]

        infos = [e for e in entries if e.level == "info"]
        assert [e.object_id for e in infos] == ["heat", "sep-rec"]
        assert "'capacity' read as 'chargeCapacity'" in infos[0].message

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_percentage_unit_is_ratio_unit(self, fmt):
        model, entries = _load(_storage_document(), fmt)

        value = _by_id(model)["sep-rec"].value
        assert value.value == 85.0
        assert value.unit is RatioUnit.PERCENT
        assert any("renamed PercentageUnit to RatioUnit" in e.message for e in entries)

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_mole_fractiona_is_mole_fractions(self, fmt):
        document = process_document(
            compositions=[composition("C", 25.0, 75.0, value_id="x")],
            state_types=[state_type("T", composition="C")],
            states=[state("S", state="T")],
        )
        model, entries = _load(document, fmt)

        (fractions,) = _by_id(model)["C"].moleFractions
        assert fractions.id == "x"
        assert fractions.value.values == [25.0, 75.0]
        assert fractions.value.unit is RatioUnit.PERCENT
        assert any("'moleFractiona' read as 'moleFractions'" in e.message for e in entries)

    def test_a_qualified_json_unit_spelling_is_renamed_too(self):
        data = json.loads(to_json(_storage_document()))
        recovery = data["composition"]["conceptualModel"]["composition"]["processSteps"][2]
        quantity = recovery["composition"]["productRecovery"][0]["data"]["value"]["data"]
        quantity["unit"] = "PercentageUnit.Percent"

        serializer = JsonSerializer(strict=False)
        model = serializer.load_from_string(json.dumps(data))

        assert _by_id(model)["sep-rec"].value.unit is RatioUnit.PERCENT
        assert any(
            "'PercentageUnit.Percent' read as 'RatioUnit.Percent'" in e.message
            for e in serializer.get_loading_errors()
        )

    def test_a_json_enum_the_loader_would_not_accept_is_not_reported_as_renamed(self):
        """``{"__enum__": ..., "name": ...}`` is read by its exact member name, ``PERCENT``.

        A literal in its place, ``Percent``, is no member name, so the loader cannot read it
        under either class: no INFO may claim it was read as ``RatioUnit``.
        """
        data = json.loads(to_json(_storage_document()))
        steps = data["composition"]["conceptualModel"]["composition"]["processSteps"]
        quantity = steps[2]["composition"]["productRecovery"][0]["data"]["value"]["data"]
        quantity["unit"] = {"__enum__": "PercentageUnit", "name": "Percent"}

        serializer = JsonSerializer(strict=False)
        serializer.load_from_string(json.dumps(data))

        messages = [e.message for e in serializer.get_loading_errors()]
        assert not any("PercentageUnit.Percent' read as" in m for m in messages)
        assert any(e.level == "error" for e in serializer.get_loading_errors())

    def test_a_percentage_literal_ratio_unit_lacks_is_left_for_the_loader(self):
        """Only a literal RatioUnit has is renamed; anything else stays, and is reported."""
        bad = Quantity(1.0, Enum("PercentageUnit", "Permille"))
        document = process_document(
            process={
                "processSteps": [
                    Obj(
                        "sep",
                        "Separating",
                        comps={
                            "productRecovery": [Obj("q", "QualifiedValue", data={"value": bad})]
                        },
                        data={"identifier": "S"},
                    )
                ]
            }
        )
        _, entries = _load(document, "xml")
        assert not any(e.level == "info" for e in entries)
        assert any("Only Enum data references" in e.message for e in entries)


def _measuring_document() -> Obj:
    value = Quantity(3.0, Enum("PressureGaugeUnit", "Bar"))
    measuring = Obj(
        "mpv",
        "MeasuringProcessVariable",
        comps={"measuredVariable": [Obj("mv", "QualifiedValue", data={"value": value})]},
        data={"identifier": "PI-1"},
    )
    system = Obj(
        "isa",
        "InstrumentationSystemActivity",
        comps={"instrumentationActivities": [measuring]},
        data={"identifier": "ISA-1"},
    )
    return process_document(process={"instrumentationSystemActivities": [system]})


class TestChangedKind:
    """``MeasuredVariable``: a QualifiedValue in 2.0, an enumeration in 2.0.1, no mapping."""

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_strict_refuses_naming_the_object_and_the_value(self, fmt):
        model, entries = _load(_measuring_document(), fmt, strict=True)

        assert model is None
        (entry,) = entries
        assert entry.level == "critical"
        assert entry.exception.object_ids == ["mpv"]
        assert "MeasuringProcessVariable 'mpv'.measuredVariable" in entry.message
        assert '"mv"' in entry.message or 'id="mv"' in entry.message  # the value, serialized

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_lenient_drops_the_value_with_an_error_carrying_it(self, fmt):
        model, entries = _load(_measuring_document(), fmt)

        assert _by_id(model)["mpv"].measuredVariable is None
        assert "mv" not in _by_id(model)
        (dropped,) = [e for e in entries if e.content is not None]
        assert dropped.level == "error"
        assert dropped.object_id == "mpv"
        assert "mv" in dropped.content and "3.0" in dropped.content


def _sub_port_document() -> Obj:
    """A port composing its sub-port under ``subReference``, as pyDEXPI's 2.0 classes did."""
    sub = Obj("p-sub", "MaterialPort", data={"identifier": "P-1a", "label": "P-1a"})
    port = Obj(
        "p",
        "MaterialPort",
        comps={"subReference": [sub]},
        data={"identifier": "P-1", "label": "P-1"},
    )
    step = Obj("sep", "Separating", comps={"ports": [port]}, data={"identifier": "S-1"})
    return process_document(process={"processSteps": [step]})


class TestComposedSubPort:
    """``Port.subReference``: composed by pyDEXPI's 2.0 classes, a reference in its 2.0.1 ones."""

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_strict_refuses_naming_the_port_and_the_sub_port(self, fmt):
        model, entries = _load(_sub_port_document(), fmt, strict=True)

        assert model is None
        (entry,) = entries
        assert entry.exception.object_ids == ["p"]
        assert "MaterialPort 'p'.subReference holds composed sub-ports" in entry.message
        assert "p-sub" in entry.message

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_lenient_drops_the_sub_port_with_an_error_carrying_it(self, fmt):
        model, entries = _load(_sub_port_document(), fmt)

        assert _by_id(model)["p"].subReference == []
        assert "p-sub" not in _by_id(model)
        (dropped,) = [e for e in entries if e.content is not None]
        assert (dropped.level, dropped.object_id) == ("error", "p")
        assert "p-sub" in dropped.content
        assert not any("not a valid compositional attribute" in e.message for e in entries)


# ---------------------------------------------------------------------------
# Ownership: moves, copies, drops
# ---------------------------------------------------------------------------


def _moved_document() -> Obj:
    return process_document(
        compositions=[composition("C", 40.0, 60.0, value_id="x")],
        state_types=[state_type("T", composition="C")],
        states=[state("S", state="T")],
    )


class TestMove:
    @pytest.mark.parametrize("fmt", FORMATS)
    @pytest.mark.parametrize("strict", [True, False])
    def test_an_object_one_owner_claims_moves_with_its_id(self, fmt, strict):
        """Strict and lenient alike: nothing is copied or dropped, so nothing is refused."""
        objects, references, converted, entries = _convert(_moved_document(), fmt, strict=strict)

        assert converted
        assert objects == [
            ("em", "EngineeringModel"),
            ("pm", "ProcessModel"),
            ("S", "MaterialState"),
            ("T", "MaterialStateType"),
            ("C", "Composition"),
            ("x", "QualifiedValue"),
        ]
        assert all(targets == [] for targets in references.values())
        moves = [e for e in entries if "moved from the model-level" in e.message]
        assert [(e.level, e.object_id) for e in moves] == [("info", "C"), ("info", "T")]

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_the_model_holds_them_where_2_0_1_composes_them(self, fmt):
        model, _ = _load(_moved_document(), fmt)
        (material_state,) = model.conceptualModel.materialStates
        assert isinstance(material_state, MaterialState)
        assert isinstance(material_state.state, MaterialStateType)
        assert material_state.state.id == "T"
        assert material_state.state.composition.id == "C"


def _shared_document(*, collide: bool = False, label: bool = False, internal: bool = False) -> Obj:
    """T, which composes C (holding the value x), claimed by the State of both S1 and S2.

    *collide* adds a Role whose id is the id T's copy would derive; *label* draws T, so that the
    diagram refers into the shared object; *internal* gives x a reference to C, inside the copied
    subtree, and one to a Role outside it.
    """
    value = Obj(
        "x",
        "QualifiedValue",
        refs=({"referencedNotes": ["C"], "performedRoles": ["role"]} if internal else {}),
        data={"value": Quantity([40.0, 60.0], Enum("PercentageUnit", "Percent"))},
    )
    roles = [Obj("role", "Role", data={"name": "r"})]
    if collide:
        roles.append(Obj("T__S2", "Role", data={"name": "clash"}))
    extra = {}
    if label:
        # T drawn, with a label showing its Label attribute: two references into it from outside.
        fragment = Obj(
            "ar", "AttributeRepresentation", refs={"object": "T"}, data={"attributeName": "Label"}
        )
        template = Obj("tpl", "TextTemplate", comps={"fragments": [fragment]})
        text = Obj("txt", "Text", comps={"template": template}, data={"text": "T"})
        group = Obj(
            "rg",
            "RepresentationGroup",
            comps={"groups": [Obj("lbl", "Label", comps={"elements": [text]})]},
            refs={"represents": "T"},
        )
        extra["diagram"] = Obj(
            "dia",
            "Diagram",
            comps={"groups": [group]},
            refs={"represents": "pm"},
            data={"name": "sheet"},
        )
    return process_document(
        compositions=[Obj("C", "Composition", comps={"moleFractiona": [value]})],
        state_types=[state_type("T", composition="C")],
        states=[state("S1", state="T"), state("S2", state="T")],
        process={"roles": roles},
        **extra,
    )


class TestCopy:
    """A shared object: strict refuses, listing every sharer; lenient copies it, new ids throughout."""

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_the_whole_subtree_is_copied_with_new_ids_on_every_level(self, fmt):
        objects, _, converted, entries = _convert(_shared_document(), fmt)

        assert converted
        assert objects == [
            ("em", "EngineeringModel"),
            ("pm", "ProcessModel"),
            ("S1", "MaterialState"),
            ("T", "MaterialStateType"),
            ("C", "Composition"),
            ("x", "QualifiedValue"),
            ("S2", "MaterialState"),
            ("T__S2", "MaterialStateType"),
            ("C__S2", "Composition"),
            ("x__S2", "QualifiedValue"),
            ("role", "Role"),
        ]
        (copy,) = [e for e in entries if e.level == "warning"]
        assert copy.object_id == "T__S2"
        assert "T -> T__S2, C -> C__S2, x -> x__S2" in copy.message
        assert "MaterialState 'S1'.state keeps it" in copy.message

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_references_inside_the_copy_follow_it(self, fmt):
        _, references, _, entries = _convert(_shared_document(internal=True), fmt)

        assert references["x"] == ["C", "role"]
        assert references["x__S2"] == ["C__S2", "role"]  # inside re-pointed; leaving kept
        (copy,) = [e for e in entries if e.level == "warning"]
        assert "1 reference(s) inside the copy now point at the copies; 1 leaving" in copy.message

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_a_derived_id_already_taken_gets_a_numeric_suffix_deterministically(self, fmt):
        runs = [_convert(_shared_document(collide=True), fmt)[0] for _ in range(3)]

        assert runs[0] == runs[1] == runs[2]
        copied = [object_id for object_id, _ in runs[0] if object_id and "__S2" in object_id]
        # The copy takes the suffix; the Role, later in the document, keeps the id it had.
        assert copied == ["T__S2_2", "C__S2", "x__S2", "T__S2"]

    @pytest.mark.parametrize("fmt", FORMATS)
    @pytest.mark.parametrize(
        ("first", "kept_in", "copied_in"),
        [("phase", "phases", "state"), ("state", "state", "phases")],
    )
    def test_one_type_as_both_phase_and_state_of_one_state(self, fmt, first, kept_in, copied_in):
        """The slot listed first keeps the original; the other gets the copy."""
        refs = (
            {"phase": ["T"], "state": "T"} if first == "phase" else {"state": "T", "phase": ["T"]}
        )
        document = process_document(
            state_types=[state_type("T")],
            states=[Obj("S", "MaterialState", refs=refs, data={"identifier": "S", "label": "S"})],
        )
        model, entries = _load(document, fmt)

        material_state = _by_id(model)["S"]
        kept = getattr(material_state, kept_in)
        copied = getattr(material_state, copied_in)
        kept = kept[0] if isinstance(kept, list) else kept
        copied = copied[0] if isinstance(copied, list) else copied
        assert (kept.id, copied.id) == ("T", "T__S")
        assert [e.level for e in entries if "shared" in e.message] == ["warning"]

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_a_reference_into_the_shared_object_stays_on_the_original(self, fmt):
        model, entries = _load(_shared_document(label=True), fmt)
        objects = _by_id(model)

        assert objects["rg"].represents is objects["T"]
        assert objects["ar"].object is objects["T"]
        assert objects["S1"].state is objects["T"]
        assert objects["S2"].state is objects["T__S2"]
        retargeted = [e for e in entries if "keeps referring to the original" in e.message]
        assert [(e.level, e.object_id) for e in retargeted] == [
            ("warning", "rg"),
            ("warning", "ar"),
        ]
        assert "composed by MaterialState 'S1'" in retargeted[0].message

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_strict_refuses_listing_every_sharer_and_reference(self, fmt):
        model, entries = _load(_shared_document(label=True), fmt, strict=True)

        assert model is None
        (entry,) = entries
        refusal = entry.exception
        assert isinstance(refusal, ConversionRefusedError)
        assert len(refusal.problems) == 3
        assert (
            "MaterialStateType 'T' is shared by MaterialState 'S1'.state, MaterialState 'S2'.state"
            in refusal.problems[0]
        )
        assert "RepresentationGroup 'rg'.represents refers to 'T'" in refusal.problems[1]
        assert "AttributeRepresentation 'ar'.object refers to 'T'" in refusal.problems[2]
        assert refusal.object_ids == ["T", "S1", "S2", "rg", "ar"]

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_the_converted_model_is_one_composition_tree(self, fmt):
        """Verified, not trusted: every object in one place, every reference inside the model."""
        model, _ = _load(_shared_document(label=True, internal=False), fmt)

        assert ModelCompositionTreeUnique().validate(model) == []
        assert ModelReferencesInCompositionTree().validate(model) == []
        ids = [i.id for i in get_all_instances_in_model(model) if getattr(i, "id", None)]
        assert len(ids) == len(set(ids))

    def test_xml_and_json_convert_to_the_same_ids(self):
        document = _shared_document(collide=True, label=True, internal=True)
        xml = _convert(document, "xml")
        json_ = _convert(document, "json")

        assert xml[0] == json_[0]  # objects, in document order
        assert xml[1] == json_[1]  # references
        assert [e.message for e in xml[3]] == [e.message for e in json_[3]]


def _state_with(sid: str, comps: dict, refs: dict) -> Obj:
    return Obj(
        sid,
        "MaterialState",
        comps=comps,
        refs=refs,
        data={"identifier": sid, "label": sid, "description": sid},
    )


class TestSlotsAStateAlreadyFills:
    """A state that composes a type and also refers to one, as a 2.0 document may."""

    @pytest.mark.parametrize("fmt", FORMATS)
    @pytest.mark.parametrize("strict", [True, False])
    def test_a_nested_2_0_phase_is_renamed_phases(self, fmt, strict):
        document = process_document(states=[_state_with("S", {"phase": [state_type("T")]}, {})])
        model, entries = _load(document, fmt, strict=strict)

        assert [t.id for t in _by_id(model)["S"].phases] == ["T"]
        (renamed,) = entries
        assert (renamed.level, renamed.object_id) == ("info", "S")
        assert "'phase' read as 'phases'" in renamed.message

    @pytest.mark.parametrize("fmt", FORMATS)
    @pytest.mark.parametrize("strict", [True, False])
    @pytest.mark.parametrize("nested_as", ["phase", "phases"])
    def test_a_reference_to_a_type_the_state_composes_is_dropped_as_redundant(
        self, fmt, strict, nested_as
    ):
        """Not shared: the state holds the type once, under either name of the property."""
        document = process_document(
            states=[_state_with("S", {nested_as: [state_type("T")]}, {"phase": ["T"]})]
        )
        model, entries = _load(document, fmt, strict=strict)

        assert [t.id for t in _by_id(model)["S"].phases] == ["T"]
        assert not any("shared" in e.message for e in entries)
        (dropped,) = [e for e in entries if "dropped the DEXPI 2.0 reference" in e.message]
        assert dropped.level == "info"
        assert "which MaterialState 'S' already composes" in dropped.message

    def _blocked(self) -> Obj:
        """S composes T1 as its State and refers to T2 as its State too: 2.0.1 holds one."""
        return process_document(
            state_types=[state_type("T2")],
            states=[_state_with("S", {"state": state_type("T1")}, {"state": "T2"})],
        )

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_a_blocked_state_reference_is_dropped_with_an_error(self, fmt):
        model, entries = _load(self._blocked(), fmt)

        assert _by_id(model)["S"].state.id == "T1"
        (blocked,) = [e for e in entries if "composes at most one state" in e.message]
        assert (blocked.level, blocked.object_id) == ("error", "S")
        assert "MaterialState 'S'.state: dropped the DEXPI 2.0 reference" in blocked.message

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_strict_refuses_a_blocked_state_reference(self, fmt):
        """Listed with what it leaves behind: T2, which no other owner claims."""
        model, entries = _load(self._blocked(), fmt, strict=True)

        assert model is None
        (entry,) = entries
        refusal = entry.exception
        assert any(
            "MaterialState 'S'.state refers to MaterialStateType 'T2'" in problem
            and "already composes a state" in problem
            for problem in refusal.problems
        )
        assert "S" in refusal.object_ids


class TestUnreferenced:
    def _document(self) -> Obj:
        return process_document(
            compositions=[
                composition("C", 10.0, 90.0, value_id="x"),
                composition("orphan", 1.0, 99.0, value_id="y"),
            ],
            state_types=[state_type("T", composition="C")],
            states=[state("S", state="T")],
        )

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_strict_refuses(self, fmt):
        model, entries = _load(self._document(), fmt, strict=True)
        assert model is None
        assert entries[0].exception.object_ids == ["orphan"]

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_lenient_drops_it_with_an_error_carrying_its_content(self, fmt):
        model, entries = _load(self._document(), fmt)

        assert "orphan" not in _by_id(model) and "y" not in _by_id(model)
        assert _by_id(model)["S"].state.composition.id == "C"
        (dropped,) = [e for e in entries if e.content is not None]
        assert (dropped.level, dropped.object_id) == ("error", "orphan")
        assert "99.0" in dropped.content and "y" in dropped.content
        assert "MoleFractions" in dropped.content or "moleFractions" in dropped.content


# ---------------------------------------------------------------------------
# The marker pyDEXPI writes, and what it does not change
# ---------------------------------------------------------------------------


class TestVersionMarker:
    def test_json_documents_declare_2_0_1(self, loaded_example_dexpi):
        document = json.loads(JsonSerializer().export_to_string(loaded_example_dexpi))
        assert next(iter(document)) == "dexpiVersion"
        assert document["dexpiVersion"] == "2.0.1"

    def test_the_marker_is_the_documents_not_the_models(self, loaded_example_dexpi):
        """Value records and `model_digest` read `model_to_dict`, which never carries it."""
        assert "dexpiVersion" not in JsonSerializer().model_to_dict(loaded_example_dexpi)

    def test_a_document_written_now_reads_back_as_2_0_1(self, loaded_example_dexpi):
        serializer = JsonSerializer()
        model = serializer.load_from_string(serializer.export_to_string(loaded_example_dexpi))
        assert model is not None
        assert serializer.get_loading_errors() == []
