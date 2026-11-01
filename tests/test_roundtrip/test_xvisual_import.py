"""Import fidelity for a third-party Proteus export.

``data/exports/xvisual/pump_example.xml`` is a Proteus 4.0.1 file written by
XVisual PlantEngineer. It matters because it is not a DEXPI-authored document:
``C01V04-VER.EX01.xml`` is the reference drawing and exercises the happy path,
while this one exercises what a real vendor's exporter actually emits.

The file used to load into almost nothing: ``CustomEquipment`` and
``CustomPipingComponent`` had no mapping, catalogue shapes were rejected for a
missing ``symbolRegistrationNumber``, and the piping reference pass then failed
for want of the components it should connect. That is fixed -- the equipment,
the seven piping components and all four catalogue shapes now survive.

**What remains missing is missing from the source file, not from the importer.**
The export carries no ``Connection`` or ``CenterLine`` element and no valve, so
there is no topology and no valve table to recover. Those are pinned below as
plain assertions rather than ``xfail``s: a format that does not carry something
is not a defect awaiting a fix, and marking it as one would put a permanent
excuse in the suite (AGENTS.md, "xfail markers"). XVisual's revised export fixes
the topology, and ``test_xvisual_integration.py`` pins what it recovers.

Counts here are pinned exactly, in the same spirit as
``test_integration_proteus_serializer.py``. They are a description of current
behaviour, not a specification: a change to them is a real change in what
pyDEXPI recovers from this file and deserves to be looked at. Parser-level
behaviour -- which fallback fires, what the geometry does -- belongs in
``tests/test_loaders/.../test_xvisual_integration.py``; this module is the
end-to-end view of how much of the document reaches a caller.
"""

from __future__ import annotations

import pytest

from pydexpi.exports import get_all_tables
from pydexpi.loaders.error_registry import ErrorLevels
from pydexpi.loaders.proteus_serializer import ProteusSerializer
from pydexpi.loaders.public import get_graph, load_xml_file
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from tests.test_roundtrip.conftest import XVISUAL_EXAMPLE_XML

#: Non-info error-registry entries the file currently produces.
EXPECTED_NON_INFO_ERRORS = 21

#: Entries by level: 2 info, 20 warning, 1 error, 0 critical. The one ERROR is the
#: incomplete ``PlantInformation``; it was once a CRITICAL, which is a level the
#: registry reserves for a file that cannot be loaded at all -- and this one loads.
EXPECTED_ERRORS_BY_LEVEL = {
    ErrorLevels.INFO: 2,
    ErrorLevels.WARNING: 20,
    ErrorLevels.ERROR: 1,
    ErrorLevels.CRITICAL: 0,
}

#: Objects recovered from the file.
EXPECTED_INSTANCES = 135


@pytest.fixture(scope="module")
def xvisual_serializer() -> ProteusSerializer:
    """Load the XVisual example, returning the serializer for its error registry.

    Module-scoped: the parse is not cheap, and every test here reads either the
    model or the registry that one parse produced.
    """
    serializer = ProteusSerializer()
    serializer.load(XVISUAL_EXAMPLE_XML.parent, XVISUAL_EXAMPLE_XML.stem)
    return serializer


@pytest.fixture(scope="module")
def xvisual_model() -> EngineeringModel:
    """Load the XVisual example through the public loader."""
    return load_xml_file(XVISUAL_EXAMPLE_XML)


# ---------------------------------------------------------------------------
# Load quality -- guards against parser regressions on third-party input
# ---------------------------------------------------------------------------


def test_xvisual_example_loads(xvisual_model: EngineeringModel):
    """The file loads into a model, and the object count is pinned.

    The count is the blunt instrument that catches a parser regression on this
    file: it went 63 -> 135 when the shape and ComponentClass fallbacks landed,
    and it is the first number to move if either is broken again.
    """
    assert xvisual_model is not None
    assert len(get_all_instances_in_model(xvisual_model)) == EXPECTED_INSTANCES


def test_xvisual_error_registry_level_counts(xvisual_serializer: ProteusSerializer):
    """The error registry has the expected number of entries at each level.

    Zero at ERROR is the load-bearing half: every remaining complaint about this
    file is a WARNING the parser recovered from, or the one CRITICAL below.
    """
    registry = xvisual_serializer.proteus_loader.error_registry
    actual = {level: len(registry.get_errors([level])) for level in ErrorLevels}
    assert actual == EXPECTED_ERRORS_BY_LEVEL


def test_xvisual_error_registry_non_info_count(xvisual_serializer: ProteusSerializer):
    """The count of entries a caller would treat as problems is pinned."""
    registry = xvisual_serializer.proteus_loader.error_registry
    non_info = registry.get_errors([ErrorLevels.ERROR, ErrorLevels.WARNING, ErrorLevels.CRITICAL])
    assert len(non_info) == EXPECTED_NON_INFO_ERRORS


def test_xvisual_reports_incomplete_plant_information(xvisual_serializer: ProteusSerializer):
    """The one ERROR names the missing PlantInformation fields.

    A real vendor export omitting ``OriginatingSystemVendor``/``OriginatingSystemVersion``
    is exactly the case: the file loads -- 135 objects, four catalogue shapes,
    all seven piping components -- so CRITICAL, which the registry defines as "prevents
    loading the model entirely", was the wrong level to say it at. What is pinned is that the
    condition is still reported, at a level that describes it, and which fields it names;
    matched on substrings so rewording the diagnostic does not fail this test.
    """
    registry = xvisual_serializer.proteus_loader.error_registry
    errors = registry.get_errors([ErrorLevels.ERROR])

    assert registry.get_errors([ErrorLevels.CRITICAL]) == []
    assert len(errors) == 1
    message = errors[0].message
    assert "PlantInformation" in message
    assert "OriginatingSystemVendor" in message
    assert "OriginatingSystemVersion" in message


def test_xvisual_reports_the_component_classes_it_could_not_map(
    xvisual_serializer: ProteusSerializer,
):
    """Falling back to a generic class is reported, and names the original value.

    The fallback is what keeps the objects -- but silently substituting a generic
    class would misrepresent the drawing, so each substitution leaves a WARNING
    quoting the ``ComponentClass`` the vendor actually wrote. That string is the
    only remaining record of it, since the model has nowhere to put it.
    """
    registry = xvisual_serializer.proteus_loader.error_registry
    messages = " ".join(entry.message for entry in registry.get_errors([ErrorLevels.WARNING]))

    assert "Pipe reducer" in messages
    assert "Strainer/filter" in messages
    assert "Using generic ProcessEquipment instead" in messages
    assert "Using generic PipingComponent instead" in messages


# ---------------------------------------------------------------------------
# Fidelity -- what a caller gets out of the document
# ---------------------------------------------------------------------------


def test_xvisual_equipment_is_recovered(xvisual_model: EngineeringModel):
    """The export's equipment survives the import.

    One row: the pump the drawing is named for. It arrives as a generic
    ``ProcessEquipment`` because the file leaves ``ComponentClass`` empty, but it
    arrives.
    """
    assert len(get_all_tables(xvisual_model)["equipment"]) == 1


def test_xvisual_has_no_valve_table_because_the_drawing_has_no_valves(
    xvisual_model: EngineeringModel,
):
    """No valves recovered, because the drawing contains none.

    Pinned so that the empty table is not read as a fidelity gap. The run is
    flange -> strainer -> flange -> reducer -> flange -> pump -> flange ->
    reducer; there is no valve in the source to lose.
    """
    assert len(get_all_tables(xvisual_model)["valve"]) == 0


def test_xvisual_process_graph_has_no_connectivity(xvisual_model: EngineeringModel):
    """The process graph has no edges, because the export carries no topology.

    ``pump_example.xml`` contains no ``Connection`` and no ``CenterLine``
    element, so there is nothing for the importer to build edges from -- a
    limitation of the file, not of pyDEXPI, and the one XVisual fixed in the
    revised export (see ``test_v2_piping_run_resolves_end_to_end`` in
    ``test_xvisual_integration.py``). Pinned at zero so that the day it stops
    being zero, someone looks.
    """
    assert get_graph(xvisual_model, graph_level="process").number_of_edges() == 0
