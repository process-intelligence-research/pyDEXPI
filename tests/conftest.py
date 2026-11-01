import gc
import os
import pickle
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, settings

from pydexpi.loaders import xml_serializer
from pydexpi.loaders.xml_serializer import schema_safe_ids
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EngineeringModel,
    PyDexpiBaseModel,
)
from pydexpi.toolkits import base_model_utils, model_toolkit
from pydexpi.toolkits.display_name import humanize_class_name
from tests.fixtures import load_fixture

# Hypothesis profiles for the property-based tests in tests/test_roundtrip.
#
# They live here, in the root conftest, rather than beside the tests that use
# them: hypothesis' pytest plugin resolves --hypothesis-profile during
# pytest_configure, which runs before test modules are imported. Registering
# them at module scope in the test file is too late, and asking for a profile
# would fail with "Profile 'thorough' is not registered".
#
# Every example builds a model and serializes it at least twice, which is far
# slower than hypothesis' 200 ms default deadline allows and slow enough to trip
# the too_slow health check on a loaded machine. Neither says anything about
# fidelity, so both are switched off rather than tuned.
#
# The default is hypothesis' own stock example count. It was 25 while DEXPI XML
# export rebuilt the class-name -> package-path mapping once per serialized
# object; with that cached, the property module searches 4x as hard in
# well under its former wall clock. The deep search stays opt-in via
# --hypothesis-profile=thorough.
_HYPOTHESIS_COMMON = {"deadline": None, "suppress_health_check": [HealthCheck.too_slow]}
settings.register_profile("default", max_examples=100, **_HYPOTHESIS_COMMON)
settings.register_profile("thorough", max_examples=2000, **_HYPOTHESIS_COMMON)

#: Allocations between two young-generation garbage collections in a test session.
#:
#: The suite builds and copies whole models: the reference P&ID is 1,612 objects, and the tables
#: copy it once per case. At CPython's default threshold (700 allocations; 2,000 on 3.14) a
#: collection starts every few hundred microseconds, and the older generations it escalates to hold
#: every collected test and the session's cached models. That was about a third of the time of the
#: slowest modules on CPython 3.12. Collecting less often frees the same garbage, later. No test
#: depends on when a cycle is freed; the one that needs a collection runs it.
GC_THRESHOLD = 50_000


def pytest_configure(config: pytest.Config) -> None:
    """Collect garbage less often for the whole session (see ``GC_THRESHOLD``)."""
    gc.set_threshold(GC_THRESHOLD, *gc.get_threshold()[1:])


#: Quantity-typed attributes present on the reference model's complete graph.
#: Pinned by name so "not flattened" assertions cannot mistake legitimate free text
#: (a description reading "10 Bar", a tag "123 ABC") for an unsplit quantity.
REFERENCE_QUANTITY_ATTRIBUTES = frozenset(
    {
        "cylinderLength",
        "designHeatFlowRate",
        "designHeatTransferArea",
        "designPressureHead",
        "designRotationalSpeed",
        "designShaftPower",
        "designVolumeFlowRate",
        "insulationThickness",
        "lowerLimitDesignPressure",
        "lowerLimitDesignTemperature",
        "nominalCapacityVolume",
        "nominalDiameter",
        "plateHeight",
        "plateWidth",
        "setPressureHigh",
        "tubeLength",
        "upperLimitDesignPressure",
        "upperLimitDesignTemperature",
    }
)


#: Repository root, derived from this file rather than from the working directory.
#: Tests that reach for sample data must go through these, or the suite only passes
#: when pytest happens to be invoked from the repository root.
REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"

#: The two reference P&IDs. ``data/reference_pid.xml`` is DEXPI **2.0**'s, read through the
#: 2.0 -> 2.0.1 conversion, and what the suite's pins are written against. The other is the DEXPI
#: **2.0.1** release's own, a native document. They hold the same 1,612 objects under the same
#: 298 document ids; ``test_reference_pid_2_0_1.py`` pins everything that tells them apart.
REFERENCE_PIDS = {
    "2.0": DATA_DIR / "reference_pid.xml",
    "2.0.1": DATA_DIR / "dexpi_2_0_1" / "reference_pid.xml",
}

#: ``PYDEXPI_TEST_REFERENCE_PID=2.0.1`` serves the native document wherever the suite takes "the
#: reference P&ID" from here -- ``loaded_example_dexpi``, ``reference_pid_xml``,
#: ``REFERENCE_PID_XML`` -- so the suite and the skill's documents run on it whole:
#:
#:     PYDEXPI_TEST_REFERENCE_PID=2.0.1 pytest tests/test_docs
#:
#: Unset, it is DEXPI 2.0's, and only the tests marked ``on_both_reference_pids`` run on the native
#: one as well. Tests about the DEXPI 2.0
#: file itself (its bytes, its JSON twin, its version) name ``data/reference_pid.xml`` directly and
#: do not follow the switch.
REFERENCE_PID_ENV = "PYDEXPI_TEST_REFERENCE_PID"
REFERENCE_PID_VERSION = os.environ.get(REFERENCE_PID_ENV) or "2.0"
if REFERENCE_PID_VERSION not in REFERENCE_PIDS:
    raise pytest.UsageError(
        f"{REFERENCE_PID_ENV}={REFERENCE_PID_VERSION!r}: expected one of {sorted(REFERENCE_PIDS)}"
    )

#: The reference P&ID the session serves: a module-level constant for a ``parametrize`` argument
#: or a corpus list, which cannot take the ``reference_pid_xml`` fixture.
REFERENCE_PID_XML = REFERENCE_PIDS[REFERENCE_PID_VERSION]

#: The class of each of the reference P&ID's 19 nozzles, as (DEXPI 2.0, DEXPI 2.0.1): 2.0 could
#: only call them ``Nozzle``, and the 2.0.1 release types them.
REFERENCE_NOZZLE_CLASSES = {
    **{
        f"Nozzle{number}": ("Nozzle", "ProcessNozzle")
        for number in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18)
    },
    "Nozzle17": ("Nozzle", "InstrumentNozzle"),
    "Nozzle19": ("Nozzle", "AccessNozzle"),
}


@dataclass(frozen=True)
class ReferencePid:
    """Which reference P&ID a test is served, and what differs between the two.

    The documents agree on every id, tag and coordinate, so a test written against one runs on
    the other unchanged, except where it names a nozzle's class or its caption, which is the
    class in words. Such a test asks here rather than writing ``"Nozzle"``.
    """

    version: str

    def nozzle_class(self, nozzle_id: str) -> str:
        """The class name of the nozzle: ``Nozzle`` in DEXPI 2.0's, its subclass in 2.0.1's."""
        in_2_0, in_2_0_1 = REFERENCE_NOZZLE_CLASSES[nozzle_id]
        return in_2_0 if self.version == "2.0" else in_2_0_1

    def nozzle_caption(self, nozzle_id: str) -> str:
        """The nozzle's class as a message spells it: ``Nozzle`` or ``Process Nozzle``."""
        return humanize_class_name(self.nozzle_class(nozzle_id))


#: Run a test on both reference P&IDs: it takes ``loaded_example_dexpi``, and ``reference_pid``
#: where its expectation depends on which one it got.
on_both_reference_pids = pytest.mark.parametrize(
    "reference_pid", sorted(REFERENCE_PIDS), indirect=True, ids=lambda version: f"dexpi-{version}"
)


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Absolute path to the repository root."""
    return REPO_ROOT


@pytest.fixture(scope="session")
def data_dir() -> Path:
    """Absolute path to the repository's ``data/`` directory."""
    return DATA_DIR


@pytest.fixture(scope="session")
def reference_pid_xml() -> Path:
    """Absolute path to the reference P&ID the session serves: ``data/reference_pid.xml``,
    unless ``PYDEXPI_TEST_REFERENCE_PID`` asks for the DEXPI 2.0.1 release's (see above)."""
    return REFERENCE_PID_XML


@pytest.fixture(scope="session")
def dexpi_xsd() -> Path:
    """Absolute path to the DEXPI XML schema that ships with the repository."""
    return DATA_DIR / "DEXPI_XML_Schema.xsd"


@pytest.fixture(scope="session")
def training_test_cases_dir() -> Path:
    """Absolute path to the vendored DEXPI TrainingTestCases corpus."""
    return DATA_DIR / "dexpi_training_test_cases"


def copies_of(model: Any) -> Callable[[], Any]:
    """A function that returns a fresh, exact copy of *model*, as it is now, on every call.

    For a test that copies one model many times -- a fixture handed to every test, a sweep
    over one base. The model is pickled once and every copy is
    an unpickle, which takes about half the time of ``copy.deepcopy`` and builds the same thing:
    one connected object graph of new objects, every reference reaching the copied object, as
    ``PyDexpiBaseModel.__deepcopy__`` guarantees.
    ``test_base_models.TestPickledCopiesKeepIdentity`` pins that. A copy is of the model at the
    time of the call to ``copies_of``, so later changes to *model* do not reach it.
    """
    snapshot = pickle.dumps(model, protocol=pickle.HIGHEST_PROTOCOL)
    return lambda: pickle.loads(snapshot)


class _ReferenceCopies:
    """Either reference P&ID, loaded once per session on first use, and fresh copies of it."""

    def __init__(self) -> None:
        self._loaded: dict[str, EngineeringModel] = {}
        self._copies: dict[str, Callable[[], EngineeringModel]] = {}

    def loaded(self, version: str) -> EngineeringModel:
        """The model as loaded. Shared by the session, so read-only: take a copy to change it."""
        if version not in self._loaded:
            path = REFERENCE_PIDS[version]
            serializer = xml_serializer.DexpiXmlSerializer()
            self._loaded[version] = serializer.load(str(path.parent), path.name)
            self._copies[version] = copies_of(self._loaded[version])
        return self._loaded[version]

    def __call__(self, version: str) -> EngineeringModel:
        """A fresh copy of the model, as it was loaded."""
        self.loaded(version)
        return self._copies[version]()


@pytest.fixture(scope="session")
def _reference_copies() -> _ReferenceCopies:
    """``_reference_copies(version)``: a fresh copy of that reference P&ID, as loaded."""
    return _ReferenceCopies()


@pytest.fixture(scope="session")
def _loaded_example_dexpi_base(_reference_copies: _ReferenceCopies) -> EngineeringModel:
    """The reference DEXPI model the session serves, loaded once per test session."""
    return _reference_copies.loaded(REFERENCE_PID_VERSION)


@pytest.fixture(scope="session")
def _loaded_example_dexpi_copies(
    _reference_copies: _ReferenceCopies,
) -> Callable[[], EngineeringModel]:
    """Copies of the reference DEXPI model the session serves, as it was loaded."""
    return lambda: _reference_copies(REFERENCE_PID_VERSION)


@pytest.fixture()
def reference_pid(request: pytest.FixtureRequest) -> ReferencePid:
    """Which reference P&ID this test is served: the session's, or, under
    ``on_both_reference_pids``, each in turn."""
    return ReferencePid(getattr(request, "param", REFERENCE_PID_VERSION))


@pytest.fixture()
def loaded_example_dexpi(
    reference_pid: ReferencePid, _reference_copies: _ReferenceCopies
) -> EngineeringModel:
    """Return isolated clone of reference DEXPI model for each test."""
    return _reference_copies(reference_pid.version)


@pytest.fixture()
def simple_pns_factory():
    """Piping network segment with three ball valves and three pipes, its target end on the last
    valve's out node (the ``IN_NODE_0_OUT_NODE_1`` convention).

    Read from the saved documents ``simple_segment`` and ``simple_segment_two_valves``
    (``tests/fixtures/built``), with fresh ids on every call, as building it gave.
    """

    documents = {3: "simple_segment", 2: "simple_segment_two_valves"}

    def _create_simple_pns(no_valves=3):
        """A new instance of the segment, with ``no_valves`` valves (3 or 2)."""
        model = load_fixture(documents[no_valves], fresh_ids=True)
        return model.conceptualModel.pipingNetworkSystems[0].segments[0]

    return _create_simple_pns


@pytest.fixture()
def simple_plant_model_factory():
    """Simple plant model with one tank, two piping network systems for
    inlet and outlet, and an empty metadata.

    The plant model of the saved document ``simple_dexpi_model``, with fresh ids on every call.
    """

    def _create_simple_plant_model():
        """A new instance of the plant model."""
        return load_fixture("simple_dexpi_model", fresh_ids=True).conceptualModel

    return _create_simple_plant_model


@pytest.fixture()
def simple_dexpi_model_factory():
    """Simple engineering model containing a simple plant model fixure and some
    data attributes (export date 1990-10-03 and the originating system's name, vendor and
    version).

    The saved document ``simple_dexpi_model``, with fresh ids on every call.
    """

    def _create_simple_dexpi_model():
        """A new instance of the engineering model."""
        return load_fixture("simple_dexpi_model", fresh_ids=True)

    return _create_simple_dexpi_model


def with_exported_xml_ids(model: EngineeringModel) -> EngineeringModel:
    """`model` with every id as the DEXPI XML export writes it.

    A Proteus id such as ``Tank-1`` is not a legal DEXPI XML id, and the schema gives an
    ``Object`` no attribute to carry the original in -- only ``name``, ``id`` and ``type``,
    and ``name`` has the same pattern. So a round trip through DEXPI XML returns the mapped
    spelling, and a model that came back differs from its source by exactly that mapping.
    This builds the expectation, so a test can assert "only the ids changed, and only as
    documented" rather than weakening to a structural comparison.

    Objects reachable only by reference are renamed too: a few corpus files hold a reference
    to an object that is not the composed instance of the same id, and the export -- which
    writes the ids in the document -- renames both.
    """
    renamed = model.model_copy(deep=True)
    composed = [
        instance
        for instance in model_toolkit.get_all_instances_in_model(renamed)
        if getattr(instance, "id", None)
    ]
    mapping = schema_safe_ids(instance.id for instance in composed)
    seen: set[int] = set()

    def visit(obj) -> None:
        if id(obj) in seen or not isinstance(obj, PyDexpiBaseModel):
            return
        seen.add(id(obj))
        if getattr(obj, "id", None) in mapping:
            obj.id = mapping[obj.id]
        for attributes in (
            base_model_utils.get_composition_attributes(obj),
            base_model_utils.get_reference_attributes(obj),
        ):
            for value in attributes.values():
                for child in value if isinstance(value, list) else [value]:
                    if child is not None:
                        visit(child)

    visit(renamed)
    return renamed
