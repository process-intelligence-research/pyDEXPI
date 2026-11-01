"""`PickleSerializer.load` refuses a pickle written by other classes.

Unpickling validates nothing: a model pickled under the DEXPI 2.0 classes came back under 2.0.1
without an error and failed later, on the first read of a field its class had gained. What is
pinned here:

- a pickle pyDEXPI writes carries a stamp, and is still a plain pickle of the model;
- a stamp of another DEXPI version, or naming a class that is gone or whose fields changed, is
  refused before anything is unpickled;
- a pickle without a stamp is checked object by object once unpickled, and the two real pickles
  in ``pre_2_0_1/``, written on the DEXPI 2.0 classes, are refused naming what does not fit;
- nothing these classes wrote is refused, a leniently loaded process model included.

The pickles here are the repository's own. Unpickling is for trusted input only, and no check
changes that.
"""

from __future__ import annotations

import json
import pickle
from enum import Enum
from functools import cached_property
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, Field

from pydexpi.hashing import model_digest
from pydexpi.loaders import IncompatiblePickleError, PickleSerializer, pickle_stamp
from pydexpi.loaders.public import load_xml_file
from pydexpi.pydexpi_classes import pydexpi_classes as dexpi
from pydexpi.pydexpi_classes._spec_info import DEXPI_SPEC_VERSION
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from tests.conftest import on_both_reference_pids

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA = REPO_ROOT / "data"
PRE_2_0_1 = Path(__file__).resolve().parent / "pre_2_0_1"
PROCESS_EXAMPLES = DATA / "dexpi_process_examples"

CLASSES = "pydexpi.pydexpi_classes.pydexpi_classes"


def _restamped(data: bytes, **changes: Any) -> bytes:
    """*data* with entries of its stamp replaced: what another pyDEXPI would have written."""
    stamp = pickle_stamp.read_stamp(data)
    assert stamp is not None
    payload = data[: data.index(b'\n{"format"')]
    text = json.dumps({**stamp, **changes}).encode()
    return payload + b"\n" + text + b"\npydexpi-pickle-stamp:%012d\n" % len(text)


@pytest.fixture()
def model(loaded_example_dexpi: dexpi.EngineeringModel) -> dexpi.EngineeringModel:
    return loaded_example_dexpi


# ---------------------------------------------------------------------------
# What is written
# ---------------------------------------------------------------------------


def test_a_saved_pickle_is_still_a_plain_pickle_of_the_model(model, tmp_path):
    """The stamp follows the pickle, so ``pickle.load`` and an earlier pyDEXPI read the file."""
    PickleSerializer().save(model, tmp_path, "model")
    data = (tmp_path / "model.pkl").read_bytes()

    plain = pickle.dumps(model)
    assert data.startswith(plain) and len(data) > len(plain)
    with open(tmp_path / "model.pkl", "rb") as file:
        assert model_digest(pickle.load(file)) == model_digest(model)


@on_both_reference_pids
def test_the_stamp_names_the_versions_and_every_class_the_pickle_holds(model, reference_pid):
    stamp = pickle_stamp.read_stamp(pickle_stamp.dumps(model))

    assert stamp["format"] == "pydexpi-pickle"
    assert stamp["dexpi_version"] == DEXPI_SPEC_VERSION == "2.0.1"
    assert stamp["pydexpi_version"]

    # DEXPI 2.0's reference P&ID holds objects of 76 model classes, data types included, and
    # values of 17 enumerations. The 2.0.1 release's holds two classes more: its nozzles are of
    # three classes, where DEXPI 2.0 has the one. Nothing else is stamped: no list, no datetime.
    model_classes = {"2.0": 76, "2.0.1": 78}[reference_pid.version]
    held = {type(obj) for obj in pickle_stamp._models(model)}
    models = {key: sign for key, sign in stamp["classes"].items() if sign != "enum"}
    assert len(held) == model_classes and len(stamp["classes"]) == model_classes + 17
    assert models == {
        pickle_stamp.class_key(cls): pickle_stamp.class_signature(cls) for cls in held
    }
    assert stamp["classes"][f"{CLASSES}:PressureGaugeUnit"] == "enum"
    assert f"{CLASSES}:PhysicalQuantity" in models
    assert all(key.startswith(f"{CLASSES}:") for key in stamp["classes"])


def test_a_saved_pickle_loads_to_the_same_model(model, tmp_path):
    PickleSerializer().save(model, tmp_path, "model")
    loaded = PickleSerializer().load(tmp_path, "model")

    assert model_digest(loaded) == model_digest(model)
    held = {id(obj) for obj in get_all_instances_in_model(loaded)}
    assert all(
        id(segment.sourceItem) in held
        for segment in get_all_instances_in_model(loaded, dexpi.PipingNetworkSegment)
        if segment.sourceItem is not None
    )


# ---------------------------------------------------------------------------
# A class's signature
# ---------------------------------------------------------------------------


class _Colour(Enum):
    RED = "red"


def _model_class(**fields: Any) -> type[BaseModel]:
    namespace = {"__annotations__": {name: annotation for name, (annotation, _) in fields.items()}}
    namespace.update({name: default for name, (_, default) in fields.items()})
    return type("Stub", (BaseModel,), namespace)


def _field(category: str) -> Any:
    return Field(default=None, json_schema_extra={"attribute_category": category})


def test_a_signature_is_the_field_names_and_their_categories():
    signature = pickle_stamp.class_signature
    base = _model_class(ports=(list | None, _field("composition")))

    assert signature(base) == signature(_model_class(ports=(list | None, _field("composition"))))
    # A renamed field, a new one, and a field that changes from owned to referred to
    # (Port.subReference did, between pyDEXPI's 2.0 and 2.0.1 classes) each make another class.
    assert signature(base) != signature(_model_class(port=(list | None, _field("composition"))))
    assert signature(base) != signature(
        _model_class(ports=(list | None, _field("composition")), label=(str | None, _field("data")))
    )
    assert signature(base) != signature(_model_class(ports=(list | None, _field("reference"))))
    # A type alone does not: its spelling is Python's, and a pickle moves between Pythons.
    assert signature(base) == signature(_model_class(ports=(tuple | None, _field("composition"))))


def test_only_models_and_enumerations_have_a_signature():
    assert pickle_stamp.class_signature(_Colour) == "enum"
    assert pickle_stamp.class_signature(dict) is None
    assert pickle_stamp.class_signature(Path) is None


# ---------------------------------------------------------------------------
# A stamped pickle of other classes is refused before it is unpickled
# ---------------------------------------------------------------------------


class _Detonator:
    """Unpickling one calls `_Detonator.fire`: proof that a refused pickle was never unpickled."""

    fired = False

    @classmethod
    def fire(cls) -> None:
        cls.fired = True

    def __reduce__(self) -> tuple[Any, tuple[()]]:
        return (_Detonator.fire, ())


def test_another_dexpi_version_is_refused_before_unpickling():
    _Detonator.fired = False
    data = _restamped(
        pickle_stamp.dumps([_Detonator()]), dexpi_version="2.0", pydexpi_version="2.0.0"
    )

    with pytest.raises(IncompatiblePickleError) as refusal:
        pickle_stamp.loads(data, source="'old.pkl'")

    assert not _Detonator.fired
    message = str(refusal.value)
    assert message.startswith(
        "Cannot load 'old.pkl': it was written by pyDEXPI 2.0.0 for DEXPI 2.0, and this is "
    )
    assert f"for DEXPI {DEXPI_SPEC_VERSION}." in message
    assert "DEXPI XML or JSON source" in message


def test_the_detonator_fires_when_nothing_refuses():
    """The control for the test above: the same pickle, with its own stamp, is unpickled."""
    _Detonator.fired = False
    pickle_stamp.loads(pickle_stamp.dumps([_Detonator()]))
    assert _Detonator.fired


def test_a_class_that_changed_or_is_gone_is_refused_by_name(model):
    data = pickle_stamp.dumps(model)
    classes = pickle_stamp.read_stamp(data)["classes"]
    changed = {
        **classes,
        f"{CLASSES}:Tank": "0000000000000000",
        f"{CLASSES}:PercentageUnit": "enum",
        "pydexpi.no_such_module:Thing": "enum",
        "pydexpi.loaders.pickle_stamp:STAMP_FORMAT": "enum",
    }

    with pytest.raises(IncompatiblePickleError) as refusal:
        pickle_stamp.loads(_restamped(data, classes=changed), source="'model.pkl'")

    message = str(refusal.value)
    assert f"4 of the {len(changed)} classes it holds are not those classes" in message
    assert "Tank (its fields changed)" in message
    assert "PercentageUnit (gone)" in message
    assert "Thing (gone)" in message
    assert "STAMP_FORMAT (no longer a class)" in message


def test_a_stamp_without_its_classes_is_refused(model):
    data = _restamped(pickle_stamp.dumps(model), classes=None)

    with pytest.raises(IncompatiblePickleError, match="does not list the classes"):
        pickle_stamp.loads(data)


def test_a_pickle_these_classes_cannot_restore_is_refused_with_its_cause():
    """An enumeration is stamped as one; a value it lost is found when unpickling, and named."""
    data = pickle_stamp.dumps([dexpi.RatioUnit.PERCENT])
    assert data.count(b"Percent") == 1
    data = data.replace(b"Percent", b"Promill")

    with pytest.raises(IncompatiblePickleError) as refusal:
        pickle_stamp.loads(data)

    assert isinstance(refusal.value.__cause__, ValueError)
    assert "cannot restore it: ValueError: 'Promill' is not a valid RatioUnit" in str(refusal.value)


# ---------------------------------------------------------------------------
# A pickle without a stamp is checked object by object
# ---------------------------------------------------------------------------


def test_the_pickle_of_issue_592_is_refused_naming_what_does_not_fit():
    """A real pickle of the DEXPI 2.0 classes (see pre_2_0_1/README.md), unstamped."""
    with pytest.raises(IncompatiblePickleError) as refusal:
        PickleSerializer().load(PRE_2_0_1, "process_model_2_0")

    message = str(refusal.value)
    assert "it carries no stamp of the classes that wrote it" in message
    # ProcessModel (compositions, materialStateTypes), MaterialState (phase for phases),
    # Composition (moleFractiona for moleFractions), MeasuringProcessVariable (informationPorts).
    assert "4 object(s) of 4 class(es) in it do not hold the fields of their class" in message
    assert (
        "The first is ProcessModel 'ProcessModel1', which holds 'compositions', "
        "'materialStateTypes', which the class does not have" in message
    )
    assert (
        "the classes are Composition, MaterialState, MeasuringProcessVariable, ProcessModel."
        in message
    )
    assert isinstance(refusal.value, ValueError)


def test_before_the_check_that_pickle_loaded_and_failed_later():
    """What happened before the stamp: no error at load, an AttributeError from the first read."""
    with open(PRE_2_0_1 / "process_model_2_0.pkl", "rb") as file:
        loaded = pickle.load(file)

    (activity,) = loaded.conceptualModel.instrumentationSystemActivities
    with pytest.raises(AttributeError, match="informationPorts"):
        _ = activity.instrumentationActivities[0].informationPorts


def test_a_pickle_naming_a_class_that_is_gone_is_refused_with_its_cause():
    """The second real 2.0 pickle holds a ``PercentageUnit``, which 2.0.1 renamed ``RatioUnit``."""
    with pytest.raises(IncompatiblePickleError) as refusal:
        PickleSerializer().load(PRE_2_0_1, "process_model_2_0_percentage_unit")

    assert isinstance(refusal.value.__cause__, AttributeError)
    message = str(refusal.value)
    assert "it carries no stamp of the classes that wrote it, and these classes" in message
    assert "cannot restore it: AttributeError:" in message and "PercentageUnit" in message


def test_an_object_lacking_a_field_of_its_class_is_refused(model, tmp_path):
    tank = next(iter(get_all_instances_in_model(model, dexpi.Tank)))
    del tank.__dict__["nozzles"]
    with open(tmp_path / "model.pkl", "wb") as file:
        pickle.dump(model, file)

    with pytest.raises(IncompatiblePickleError) as refusal:
        PickleSerializer().load(tmp_path, "model")

    assert "1 object(s) of 1 class(es)" in str(refusal.value)
    assert f"The first is Tank {tank.id!r}, which lacks 'nozzles', which the class has" in str(
        refusal.value
    )


def test_an_unstamped_pickle_these_classes_fit_loads_and_the_same_stamped_2_0_does_not(
    model, tmp_path
):
    """The two rules differ on purpose: no stamp is judged by content, a stamp by its version.

    A pickle an earlier pyDEXPI wrote carries no stamp, and loads when every object fits its
    class today, which every DEXPI 2.0 *plant* model does (2.0.1 changed process classes only;
    checked by hand on pickles of the 2.0 reference P&ID, C01 and E01 written by the 2.0
    classes). The same content under a stamp that says ``2.0`` is refused. Tightening the
    first rule would refuse every plant pickle written before the stamp existed.
    """
    with open(tmp_path / "unstamped.pkl", "wb") as file:
        pickle.dump(model, file)
    assert pickle_stamp.read_stamp((tmp_path / "unstamped.pkl").read_bytes()) is None

    assert model_digest(PickleSerializer().load(tmp_path, "unstamped")) == model_digest(model)

    stamped = _restamped(pickle_stamp.dumps(model), dexpi_version="2.0")
    (tmp_path / "stamped.pkl").write_bytes(stamped)
    with pytest.raises(IncompatiblePickleError):
        PickleSerializer().load(tmp_path, "stamped")


class _TankWithCache(dexpi.Tank):
    @cached_property
    def big(self) -> bool:
        return True


def test_a_cached_property_is_not_a_field_the_class_lacks():
    """A ``cached_property`` stores its value in ``__dict__``; that is no sign of other classes."""
    tank = _TankWithCache(id="T1")
    assert tank.big and "big" in tank.__dict__

    restored = pickle_stamp.loads(pickle.dumps(tank))

    assert isinstance(restored, _TankWithCache) and restored.__dict__["big"] is True


def test_an_unvalidated_object_is_named_as_a_possible_cause():
    """A bare ``model_construct`` looks like another class's object, and the error says so."""
    stream = dexpi.Stream.model_construct(id="S1")

    with pytest.raises(IncompatiblePickleError) as refusal:
        pickle_stamp.loads(pickle.dumps(stream))

    assert "written by other classes, or holds objects built without validation" in str(
        refusal.value
    )
    assert isinstance(pickle_stamp.loads(pickle_stamp.dumps(stream)), dexpi.Stream)


def test_a_protocol_this_python_cannot_read_stays_the_error_it_is():
    """That is about the Python, not the classes: no advice to reload from XML."""
    with pytest.raises(ValueError, match="unsupported pickle protocol: 9") as refusal:
        pickle_stamp.loads(b"\x80\x09N.")

    assert not isinstance(refusal.value, IncompatiblePickleError)


@pytest.mark.parametrize("key", [".x:Tank", "nocolon", ":Tank"])
def test_a_stamp_naming_no_importable_class_is_refused_as_gone(key):
    """A damaged or hand-made class key is a class that is gone, never a bare import error."""
    data = pickle.dumps(dexpi.Tank(id="T2"))
    stamp = json.dumps(
        {
            "format": pickle_stamp.STAMP_FORMAT,
            "stamp_version": pickle_stamp.STAMP_VERSION,
            "dexpi_version": DEXPI_SPEC_VERSION,
            "pydexpi_version": "0",
            "classes": {key: "enum"},
        }
    ).encode()
    data += b"\n" + stamp + b"\npydexpi-pickle-stamp:%012d\n" % len(stamp)
    assert pickle_stamp.read_stamp(data) is not None

    with pytest.raises(IncompatiblePickleError, match=r"\(gone\)"):
        pickle_stamp.loads(data)


def test_a_damaged_stamp_is_no_stamp(model):
    """A stamp that cannot be read counts for nothing, and the objects are checked instead.

    So does one of a layout this pyDEXPI does not know: a later one may say other things.
    """
    data = pickle_stamp.dumps(model)
    damaged = data.replace(b'{"format"', b'{"f0rmat"')
    later = _restamped(data, stamp_version=2, classes=None)
    assert pickle_stamp.read_stamp(damaged) is None
    assert pickle_stamp.read_stamp(later) is None

    assert model_digest(pickle_stamp.loads(damaged)) == model_digest(model)
    assert model_digest(pickle_stamp.loads(later)) == model_digest(model)


def test_a_truncated_pickle_raises_the_pickle_error_it_is():
    """Not every failure is other classes: a broken file stays a broken file."""
    data = pickle.dumps(dexpi.Tank(id="Tank1"))

    with pytest.raises((EOFError, pickle.UnpicklingError)):
        pickle_stamp.loads(data[: len(data) // 2])


# ---------------------------------------------------------------------------
# Nothing these classes wrote is refused
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "strict"),
    [
        (DATA / "dexpi_2_0_1" / "reference_pid.xml", True),
        (DATA / "dexpi_2_0_1" / "synthetic_process.xml", True),
        (PROCESS_EXAMPLES / "CO2 sequestration plant - Oslo" / "CO2TerminalExample.xml", False),
        (
            PROCESS_EXAMPLES
            / "Tennessee Eastman - Semantum export"
            / "TennesseeEastman-vpd-enriched.xml",
            False,
        ),
        (DATA / "exports" / "bpmn2dexpi" / "process-model-dexpi.xml", False),
    ],
    ids=["reference-2.0.1", "synthetic-process", "co2-lenient", "te-lenient", "bpmn-lenient"],
)
def test_no_model_these_classes_loaded_is_refused(path: Path, strict: bool, tmp_path: Path):
    """Stamped or not: a lenient load builds objects past validation, with every field set."""
    loaded = load_xml_file(path, strict=strict)
    digest = model_digest(loaded)

    assert model_digest(pickle_stamp.loads(pickle_stamp.dumps(loaded))) == digest
    assert model_digest(pickle_stamp.loads(pickle.dumps(loaded))) == digest
