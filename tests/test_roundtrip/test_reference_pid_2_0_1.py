"""The DEXPI 2.0.1 release's own reference P&ID, read natively.

Two reference P&IDs are committed, and both are needed:

- ``data/reference_pid.xml`` (and its JSON twin) is the **DEXPI 2.0** reference P&ID. It stays as
  it is: it is the real-world input of the 2.0 -> 2.0.1 conversion, and hundreds of tests pin its
  ids, tags and drawing. Replacing it would move those pins for reasons that have nothing to do
  with 2.0.1.
- ``data/dexpi_2_0_1/reference_pid.xml`` is the **DEXPI 2.0.1** specification's own example,
  vendored byte-identical from the release (provenance in that directory's README). It is what a
  native 2.0.1 document looks like, and pyDEXPI has to read it without converting anything.

What is pinned here, all measured: the vendored bytes; that the document declares 2.0.1 and goes
through the reader untouched; a strict load with an empty error registry; exact XML and JSON round
trips; schema validity; a validation run without a single issue; the never-overwrite rule on the
release's ``ExportDateTime``; and -- loaded through the 2.0 -> 2.0.1 conversion -- every difference
between the two reference P&IDs, object by object (see
:func:`test_the_two_references_differ_exactly_by_the_release_changes`).
"""

from __future__ import annotations

import datetime
import hashlib
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from lxml import etree

from pydexpi.attribution import ENV_EXPORT_DATETIME
from pydexpi.hashing import model_digest
from pydexpi.loaders.compat import (
    DEXPI_2_0,
    DEXPI_2_0_1,
    upgrade_xml_document,
    xml_document_version,
)
from pydexpi.loaders.error_registry import ErrorRegistry
from pydexpi.loaders.public import load_xml_file, load_xml_with_report
from pydexpi.loaders.xml_parsing import parse_xml_bytes
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import (
    AccessNozzle,
    EngineeringModel,
    InstrumentNozzle,
    Nozzle,
    ProcessNozzle,
)
from pydexpi.toolkits import base_model_utils as bmu
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.validation import validate
from tests.conftest import REFERENCE_NOZZLE_CLASSES
from tests.test_roundtrip.conftest import REFERENCE_PID_2_0_1_XML, REFERENCE_PID_XML
from tests.test_roundtrip.helpers import DEXPI_XML, JSON, assert_stable_roundtrip

#: The vendored file, as the release publishes it: ``src/documentation/_static/reference_pid.xml``
#: at tag V2.0.1, commit eef0f0c6e8edfe84582e7a45d109c396bdc544f8. Recorded in the README too.
RELEASE_SHA256 = "acd39c74292aef3f6f00581fc78b05814acf2318815abd28c14ebefba12fdd94"
RELEASE_BYTES = 1_481_865

#: Objects in each reference P&ID, and how many of them the document names with an id; the
#: others get a minted one on every load.
OBJECT_COUNT = 1612
DOCUMENT_ID_COUNT = 298

#: The release's ``ExportDateTime``. pyDEXPI's 2.0 copy has none.
RELEASE_EXPORT_DATE_TIME = datetime.datetime(2026, 9, 30, 9, 0)

#: DEXPI 2.0.1 types the 19 nozzles that DEXPI 2.0 could only call ``Nozzle``: 17
#: ``ProcessNozzle``, ``Nozzle17`` an ``InstrumentNozzle`` and ``Nozzle19`` an ``AccessNozzle``.
#: The table is the suite's (``tests/conftest.py``): the tests that name a nozzle's class on
#: either reference P&ID read it too.
NOZZLE_CLASSES = REFERENCE_NOZZLE_CLASSES

#: The eight shapes whose ``SymbolRegistrationNumber`` the DEXPI 2.0 example left out, which
#: pyDEXPI's copy fills with a placeholder (pyDEXPI commit 1325ac13, see NOTICE) and the 2.0.1
#: release supplies.
PLACEHOLDER = "MISSING_IN_ORIGINAL_EXAMPLE_FILE"
SYMBOL_REGISTRATION_NUMBERS = {
    "Shape1": "CONTROLLED_ACTUATOR_SHAPE",
    "Shape2": "ARROW_FOR_INLET_OF_ESSENTIAL_SUBSTANCES_SHAPE",
    "Shape4": "DIRECTION_OF_FLOW_SHAPE_FOR_PRIMARY_SEGMENT",
    "Shape10": "DIRECTION_OF_FLOW_SHAPE_FOR_SECONDARY_SEGMENT",
    "Shape12": "T_TYPE_CONNECTION_SHAPE",
    "Shape14": "ARROW_FOR_OUTLET_OF_ESSENTIAL_SUBSTANCES_SHAPE",
    "Shape16": "INSTRUMENTATION_BUBBLE_SHAPE_FIELD",
    "Shape17": "INSTRUMENTATION_BUBBLE_SHAPE_CENTRAL",
}


@pytest.fixture(scope="module")
def _release_model() -> EngineeringModel:
    return load_xml_file(REFERENCE_PID_2_0_1_XML)


@pytest.fixture()
def release_model(_release_model: EngineeringModel) -> EngineeringModel:
    """The 2.0.1 reference P&ID, loaded strictly; a fresh copy per test."""
    return _release_model.model_copy(deep=True)


@pytest.fixture(scope="module")
def converted_model() -> EngineeringModel:
    """pyDEXPI's DEXPI 2.0 reference P&ID, read through the 2.0 -> 2.0.1 conversion. Read-only."""
    return load_xml_file(REFERENCE_PID_XML)


def _census(model: EngineeringModel) -> Counter[str]:
    return Counter(type(obj).__name__ for obj in get_all_instances_in_model(model))


def _document_ids(model: EngineeringModel) -> set[str]:
    return {obj.id for obj in get_all_instances_in_model(model) if not bmu.is_generated_id(obj.id)}


# ---------------------------------------------------------------------------
# The vendored document
# ---------------------------------------------------------------------------


def test_the_vendored_file_is_byte_identical_to_the_release():
    """The bytes are the release's: no reformatting, no end-of-line conversion on checkout.

    ``.gitattributes`` marks the file ``-text``; without it a Windows checkout with
    ``core.autocrlf`` would rewrite every line ending and this hash would not match.
    """
    data = REFERENCE_PID_2_0_1_XML.read_bytes()

    assert (len(data), hashlib.sha256(data).hexdigest()) == (RELEASE_BYTES, RELEASE_SHA256)


@pytest.mark.parametrize(
    ("path", "version"),
    [(REFERENCE_PID_2_0_1_XML, DEXPI_2_0_1), (REFERENCE_PID_XML, DEXPI_2_0)],
    ids=["release-2.0.1", "pydexpi-2.0"],
)
def test_each_reference_declares_its_version(path: Path, version: str):
    """The release declares 2.0.1 in its ``<Import>`` URIs; pyDEXPI's copy declares 2.0."""
    found = xml_document_version(parse_xml_bytes(path.read_bytes()))

    assert (found.declared, found.unreadable) == (version, False)


def test_the_release_is_read_without_conversion():
    """A 2.0.1 document goes through the 2.0 -> 2.0.1 reader untouched, and nothing is reported."""
    root = parse_xml_bytes(REFERENCE_PID_2_0_1_XML.read_bytes())
    before = etree.tostring(root)
    registry = ErrorRegistry()

    assert upgrade_xml_document(root.find("Object"), strict=True, registry=registry)
    assert registry.get_errors() == []
    assert etree.tostring(root) == before


def test_it_loads_strictly_with_an_empty_registry():
    """Not even an INFO entry: every class, attribute and value is one pyDEXPI's 2.0.1 classes know."""
    report = load_xml_with_report(REFERENCE_PID_2_0_1_XML.read_bytes(), strict=True)

    assert report.errors == ()
    assert len(get_all_instances_in_model(report.model)) == OBJECT_COUNT
    assert len(_document_ids(report.model)) == DOCUMENT_ID_COUNT


def test_it_is_schema_valid(dexpi_xsd: Path, tmp_path: Path, release_model: EngineeringModel):
    """The release validates against the XSD pyDEXPI ships, and so does pyDEXPI's re-export of it."""
    DexpiXmlSerializer.validate_xml_schema(REFERENCE_PID_2_0_1_XML, dexpi_xsd)

    written = tmp_path / "reference_pid_2_0_1.xml"
    written.write_bytes(DexpiXmlSerializer().export_to_bytes(release_model))
    DexpiXmlSerializer.validate_xml_schema(written, dexpi_xsd)


def test_it_validates_without_a_single_issue(release_model: EngineeringModel):
    """Not one issue at any level, so in particular no MANDATORY one."""
    assert validate(release_model) == []


# ---------------------------------------------------------------------------
# Round trips
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", [DEXPI_XML, JSON], ids=["xml", "json"])
def test_the_round_trip_is_exact(release_model: EngineeringModel, fmt):
    """Export, reload: byte-identical re-export, no ``id_diff`` change, the same census and digest.

    ``id_diff`` holds because the export writes the ids minted at load time, so the reload keeps
    them; the digest is the exact serialized state (ADR-0002), list order included.
    """
    text = assert_stable_roundtrip(release_model, fmt)
    reloaded = fmt.load(text)

    assert _census(reloaded) == _census(release_model)
    assert model_digest(reloaded) == model_digest(release_model)


def test_an_xml_export_declares_dexpi_2_0_1(release_model: EngineeringModel):
    """pyDEXPI writes 2.0.1 Imports, the version the release declares."""
    exported = parse_xml_bytes(DexpiXmlSerializer().export_to_bytes(release_model))

    assert xml_document_version(exported).declared == DEXPI_2_0_1


# ---------------------------------------------------------------------------
# Attribution: an export never overwrites what the document says (pydexpi.attribution)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("stamp_export_time", [False, True], ids=["default", "stamping-on"])
@pytest.mark.parametrize("fmt", [DEXPI_XML, JSON], ids=["xml", "json"])
def test_a_reexport_keeps_the_release_export_date_time(
    release_model: EngineeringModel, monkeypatch, fmt, stamp_export_time: bool
):
    """The release's ``ExportDateTime`` and originating system survive a re-export.

    Even with ``PYDEXPI_EXPORT_DATETIME`` asking for the time of the export: stamping fills only
    fields that are unset, and this document sets all four.
    """
    if stamp_export_time:
        monkeypatch.setenv(ENV_EXPORT_DATETIME, "1")
    else:
        monkeypatch.delenv(ENV_EXPORT_DATETIME, raising=False)

    reloaded = fmt.load(fmt.export(release_model))

    assert reloaded.exportDateTime == RELEASE_EXPORT_DATE_TIME
    assert (
        reloaded.originatingSystemName,
        reloaded.originatingSystemVendorName,
        reloaded.originatingSystemVersion,
    ) == ("P&ID Toolbox", "pnb plants & bytes GmbH, Aachen, Germany", "1.1.0")


def test_the_2_0_copy_has_no_export_date_time_and_is_stamped_on_request(
    converted_model: EngineeringModel, monkeypatch
):
    """The contrast: pyDEXPI's 2.0 copy leaves the field unset, so a stamping export fills it."""
    monkeypatch.setenv(ENV_EXPORT_DATETIME, "1")
    before = datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=1)

    reloaded = DEXPI_XML.load(DEXPI_XML.export(converted_model))

    assert converted_model.exportDateTime is None
    assert isinstance(reloaded.exportDateTime, datetime.datetime)
    assert reloaded.exportDateTime >= before


# ---------------------------------------------------------------------------
# The release against pyDEXPI's DEXPI 2.0 copy, read through the conversion
# ---------------------------------------------------------------------------


def _differences(old: EngineeringModel, new: EngineeringModel) -> dict[str, dict[Any, Any]]:
    """Compare two documents of the same drawing object by object, in composition order.

    ``id_diff`` cannot do this: 1,314 of the 1,612 objects carry no id in either document, so each
    load mints different ones, and a class change is a removal plus an addition to it. The
    two documents have the same composition tree, though, so a walk pairs every object with its
    counterpart; a reference is compared by the walk position of its target.

    Returns
    -------
    dict
        ``"classes"``: object id -> (old class, new class); ``"data"``: (object id or class, attribute)
        -> (old value, new value); ``"references"`` and ``"compositions"``: the same for reference
        targets and for the number of composed children.
    """
    old_objects = get_all_instances_in_model(old)
    new_objects = get_all_instances_in_model(new)
    assert len(old_objects) == len(new_objects)
    old_position = {id(obj): index for index, obj in enumerate(old_objects)}
    new_position = {id(obj): index for index, obj in enumerate(new_objects)}

    def targets(value: Any, position: dict[int, int]) -> Any:
        if isinstance(value, list):
            return [position.get(id(item)) for item in value]
        return None if value is None else position.get(id(value))

    def children(value: Any) -> int:
        return len(value) if isinstance(value, list) else int(value is not None)

    kinds = (
        ("data", bmu.get_data_attributes, lambda value, _: value),
        ("references", bmu.get_reference_attributes, targets),
        ("compositions", bmu.get_composition_attributes, lambda value, _: children(value)),
    )
    found: dict[str, dict[Any, Any]] = {"classes": {}, **{kind: {} for kind, _, _ in kinds}}
    for before, after in zip(old_objects, new_objects, strict=True):
        name = type(after).__name__ if bmu.is_generated_id(after.id) else after.id
        assert bmu.is_generated_id(before.id) == bmu.is_generated_id(after.id)
        if not bmu.is_generated_id(after.id):
            assert before.id == after.id
        if type(before) is not type(after):
            found["classes"][name] = (type(before).__name__, type(after).__name__)
        for kind, attributes_of, comparable in kinds:
            old_attributes, new_attributes = attributes_of(before), attributes_of(after)
            for attribute in sorted(old_attributes.keys() | new_attributes.keys()):
                old_value = comparable(old_attributes.get(attribute), old_position)
                new_value = comparable(new_attributes.get(attribute), new_position)
                if old_value != new_value:
                    found[kind][(name, attribute)] = (old_value, new_value)
    return found


def test_both_references_hold_the_same_objects_and_ids(
    release_model: EngineeringModel, converted_model: EngineeringModel
):
    """1,612 objects in each, and the same 298 document ids."""
    assert len(get_all_instances_in_model(converted_model)) == OBJECT_COUNT
    assert len(get_all_instances_in_model(release_model)) == OBJECT_COUNT
    assert _document_ids(converted_model) == _document_ids(release_model)
    assert len(_document_ids(release_model)) == DOCUMENT_ID_COUNT


def test_the_class_census_differs_only_in_the_nozzles(
    release_model: EngineeringModel, converted_model: EngineeringModel
):
    """19 ``Nozzle`` s become 17 ``ProcessNozzle`` s, an ``InstrumentNozzle`` and an ``AccessNozzle``.

    2.0.1 added the three subclasses; the 2.0 document has nothing to type them with, and the
    conversion does not guess.
    """
    old, new = _census(converted_model), _census(release_model)

    assert old - new == Counter({"Nozzle": 19})
    assert new - old == Counter({"ProcessNozzle": 17, "InstrumentNozzle": 1, "AccessNozzle": 1})
    nozzles = get_all_instances_in_model(release_model, (Nozzle,))
    assert Counter(type(nozzle) for nozzle in nozzles) == {
        ProcessNozzle: 17,
        InstrumentNozzle: 1,
        AccessNozzle: 1,
    }


def test_the_two_references_differ_exactly_by_the_release_changes(
    release_model: EngineeringModel, converted_model: EngineeringModel
):
    """Every model-level difference between the 2.0 copy, converted, and the 2.0.1 release.

    Measured, object by object (:func:`_differences`):

    - **classes**: the 19 nozzles (``NOZZLE_CLASSES``);
    - **data**: the release's ``ExportDateTime`` 2026-09-30T09:00:00, which pyDEXPI's copy lacks,
      and the eight real ``SymbolRegistrationNumber`` s where pyDEXPI's copy has the placeholder
      ``MISSING_IN_ORIGINAL_EXAMPLE_FILE``;
    - **references and compositions**: none -- every reference points at the counterpart of its
      old target, the 71 that name a nozzle included (segment and pipe ends, drawings, label
      templates and a signal-generating function).

    The documents also differ in what no model holds: the ``<Import>`` URIs (2.0.0 against 2.0.1,
    :func:`test_each_reference_declares_its_version`), five empty strings written ``<String/>`` in
    pyDEXPI's copy and ``<String></String>`` in the release, and the release's final newline.
    """
    found = _differences(converted_model, release_model)

    assert found["classes"] == NOZZLE_CLASSES
    assert found["data"] == {
        ("EngineeringModel", "exportDateTime"): (None, RELEASE_EXPORT_DATE_TIME),
        **{
            (shape, "symbolRegistrationNumber"): (PLACEHOLDER, number)
            for shape, number in SYMBOL_REGISTRATION_NUMBERS.items()
        },
    }
    assert found["references"] == {}
    assert found["compositions"] == {}
    assert _references_to_nozzles(converted_model) == _references_to_nozzles(release_model) == 71


def _references_to_nozzles(model: EngineeringModel) -> int:
    count = 0
    for obj in get_all_instances_in_model(model):
        for value in bmu.get_reference_attributes(obj).values():
            targets = value if isinstance(value, list) else [value]
            count += sum(isinstance(target, Nozzle) for target in targets)
    return count
