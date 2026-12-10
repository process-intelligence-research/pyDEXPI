"""`JsonSerializer.dict_to_model` reads DEXPI 2.0 as a JSON document does, and loses nothing.

`model_to_dict` and `dict_to_model` are the pair a model is stored in a database with. Before,
`dict_to_model` never converted: a model stored on the DEXPI 2.0 classes, with a
``{"__enum__": "PercentageUnit", ...}`` value, lost *every* data attribute of the object holding
it -- ``fluidCode``, ``colorCode``, ``inclination`` -- behind one ERROR naming the enumeration,
and a model written back with `model_to_dict` kept the loss. The same text through
`load_from_string` converted with one INFO. Here:

- a whole model converts exactly as its document does, and 2.0.1 reads as it is;
- a part of a model converts what converts where it stands, and says it read DEXPI 2.0;
- the caller's dict is never changed;
- `model_to_dict(..., declare_version=True)` stamps the version, as a document does.

That an enumeration pyDEXPI has no member for costs its attribute only is held in
`test_malformed_structure.py`.
"""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from pydexpi import DEXPI_SPEC_VERSION
from pydexpi.hashing import canonical_json_hash, model_digest
from pydexpi.loaders.compat import (
    JSON_VERSION_KEY,
    ConversionRefusedError,
    is_json_document,
    upgrade_json_value,
)
from pydexpi.loaders.error_registry import ErrorLevels, ErrorRegistry
from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.pydexpi_classes import pydexpi_classes as dexpi

from .documents import composition, process_document, state, state_type, to_json


def uri(cls: str) -> str:
    return getattr(dexpi, cls).uri


def segment(unit: dict[str, Any] | None = None) -> dict[str, Any]:
    """A piping segment as pyDEXPI 2.0.0 stored it: its inclination in a ``PercentageUnit``."""
    unit = unit or {"__enum__": "PercentageUnit", "name": "PERCENT"}
    return {
        "id": "S1",
        "uri": uri("PipingNetworkSegment"),
        "data": {
            "fluidCode": "PW",
            "colorCode": "red",
            "inclination": {
                "uri": uri("PhysicalQuantity"),
                "data": {"unit": unit, "value": 1.0},
            },
            "slope": {
                "__enum__": "PipingNetworkSegmentSlopeClassification",
                "name": "SLOPEDPIPINGNETWORKSEGMENT",
            },
        },
    }


def stored_model(part: dict[str, Any] | None = None) -> dict[str, Any]:
    """A whole model holding *part*, as `model_to_dict` writes one: no ``dexpiVersion``."""
    return {
        "id": "E",
        "uri": uri("EngineeringModel"),
        "composition": {
            "conceptualModel": {
                "id": "P",
                "uri": uri("PlantModel"),
                "composition": {
                    "pipingNetworkSystems": [
                        {
                            "id": "N",
                            "uri": uri("PipingNetworkSystem"),
                            "composition": {"segments": [part or segment()]},
                        }
                    ]
                },
            }
        },
    }


RATIO = {"__enum__": "RatioUnit", "name": "PERCENT"}


def read(data: Any, *, strict: bool = True) -> tuple[Any, list]:
    serializer = JsonSerializer(strict=strict)
    return serializer.dict_to_model(data), serializer.get_loading_errors()


def the_segment(model: Any) -> Any:
    return model.conceptualModel.pipingNetworkSystems[0].segments[0]


def assert_data_kept(segment_: Any) -> None:
    assert segment_.fluidCode == "PW"
    assert segment_.colorCode == "red"
    assert segment_.inclination.value == 1.0
    assert segment_.inclination.unit is dexpi.RatioUnit.PERCENT
    assert (
        segment_.slope is dexpi.PipingNetworkSegmentSlopeClassification.SLOPEDPIPINGNETWORKSEGMENT
    )


# ---------------------------------------------------------------------------
# A whole model
# ---------------------------------------------------------------------------


def test_a_stored_2_0_model_keeps_every_data_attribute():
    model, entries = read(stored_model())

    assert_data_kept(the_segment(model))
    (renamed,) = entries
    assert renamed.level is ErrorLevels.INFO
    assert renamed.message == (
        "DEXPI 2.0 value 'PercentageUnit.Percent' read as 'RatioUnit.Percent': DEXPI 2.0.1 "
        "renamed PercentageUnit to RatioUnit."
    )


def test_a_stored_model_reads_as_its_document_does():
    """The same entries, and the same model, as `load_from_string` of the same text."""
    data = stored_model()
    by_dict, dict_entries = read(data)
    serializer = JsonSerializer()
    by_text = serializer.load_from_string(json.dumps(data))

    assert by_dict == by_text
    assert [(e.level, e.message) for e in dict_entries] == [
        (e.level, e.message) for e in serializer.get_loading_errors()
    ]


@pytest.mark.parametrize("part", [stored_model, segment], ids=["model", "part"])
def test_the_callers_dict_is_not_changed(part):
    data = part()
    before = copy.deepcopy(data)

    read(data)

    assert data == before


def test_a_strict_serializer_refuses_what_a_strict_document_load_refuses():
    refused = json.loads(
        to_json(
            process_document(
                compositions=[composition("C"), composition("orphan")],
                state_types=[state_type("T", composition="C")],
                states=[state("S", state="T")],
            )
        )
    )

    model, entries = read(refused)
    lenient, lenient_entries = read(refused, strict=False)

    assert model is None
    (entry,) = entries
    assert entry.level is ErrorLevels.CRITICAL
    assert isinstance(entry.exception, ConversionRefusedError)
    assert lenient is not None
    assert any("orphan" in e.message for e in lenient_entries if e.level is ErrorLevels.ERROR)


def test_a_model_declaring_2_0_1_is_not_converted():
    """As a document declaring it: a ``PercentageUnit`` there is the loader's to report."""
    data = {JSON_VERSION_KEY: "2.0.1", **stored_model()}

    model, entries = read(data)

    assert the_segment(model).inclination is None
    assert the_segment(model).fluidCode == "PW"
    assert not any(e.level is ErrorLevels.INFO for e in entries)


# ---------------------------------------------------------------------------
# A part of a model
# ---------------------------------------------------------------------------


def test_a_2_0_part_keeps_inclination_and_fluid_code():
    part, entries = read(segment())

    assert_data_kept(part)
    inferred, renamed = entries
    assert inferred.level is ErrorLevels.WARNING
    assert inferred.message.startswith(
        "The value declares no DEXPI version: it is a part of a pyDEXPI JSON document"
    )
    assert "read as DEXPI 2.0. Converted to DEXPI 2.0.1 where it stands: PercentageUnit (1)." in (
        inferred.message
    )
    assert "declare_version=True" in inferred.message
    assert renamed.level is ErrorLevels.INFO
    assert renamed.object_id == "S1"


def test_a_2_0_data_type_alone_is_converted():
    """A value record holds a data type on its own, without an object around it."""
    quantity, entries = read(segment()["data"]["inclination"])

    assert quantity == dexpi.PhysicalQuantity(unit=dexpi.RatioUnit.PERCENT, value=1.0)
    assert [e.level for e in entries] == [ErrorLevels.WARNING, ErrorLevels.INFO]


def test_a_part_names_what_only_the_whole_document_converts():
    """The model-level containers DEXPI 2.0.1 removed: their objects move to owners elsewhere
    in the document, so a part leaves them for the loader and says how to convert them."""
    document = json.loads(
        to_json(
            process_document(
                compositions=[composition("c1", 60.0, 40.0)],
                state_types=[state_type("t1", composition="c1")],
                states=[state("s1", state="t1")],
            )
        )
    )
    process_model = document["composition"]["conceptualModel"]
    registry = ErrorRegistry()

    upgraded = upgrade_json_value(process_model, strict=True, registry=registry)

    (inferred, *renames) = registry.get_errors()
    assert inferred.level is ErrorLevels.WARNING
    assert "Converted to DEXPI 2.0.1 where it stands: Composition.moleFractiona (1)" in (
        inferred.message
    )
    assert (
        "Not converted, and left for the loader to report: model-level "
        "ProcessModel.compositions (1), MaterialStateType.composition as a reference (1)"
    ) in inferred.message
    assert "load_json_file" in inferred.message
    assert [e.level for e in renames] == [ErrorLevels.INFO, ErrorLevels.INFO]
    assert "compositions" in upgraded["composition"]  # left where it is
    assert "moleFractions" in upgraded["composition"]["compositions"][0]["composition"]


# ---------------------------------------------------------------------------
# DEXPI 2.0.1 reads as it is
# ---------------------------------------------------------------------------

CURRENT = {
    "model": lambda: stored_model(segment(RATIO)),
    "model declaring 2.0.1": lambda: {JSON_VERSION_KEY: "2.0.1", **stored_model(segment(RATIO))},
    "part": lambda: segment(RATIO),
    "data type": lambda: segment(RATIO)["data"]["inclination"],
}


@pytest.mark.parametrize("make", CURRENT.values(), ids=CURRENT.keys())
def test_2_0_1_input_is_read_as_it_is(make):
    data = make()
    registry = ErrorRegistry()

    assert upgrade_json_value(data, strict=True, registry=registry) is data
    assert registry.get_errors() == []
    _, entries = read(data)
    assert entries == []


def test_what_is_a_document():
    assert is_json_document(stored_model())
    assert is_json_document({JSON_VERSION_KEY: "2.0.1", **segment()})
    assert not is_json_document(segment())


# ---------------------------------------------------------------------------
# Stamping the version
# ---------------------------------------------------------------------------


def test_model_to_dict_stamps_the_version_as_the_document_does():
    model, _ = read(stored_model())
    serializer = JsonSerializer()

    stamped = serializer.model_to_dict(model, declare_version=True)
    document = json.loads(serializer.export_to_string(model))

    assert next(iter(stamped)) == next(iter(document)) == JSON_VERSION_KEY
    assert stamped[JSON_VERSION_KEY] == document[JSON_VERSION_KEY] == DEXPI_SPEC_VERSION
    assert {k: v for k, v in stamped.items() if k != JSON_VERSION_KEY} == (
        serializer.model_to_dict(model)
    )


def test_model_to_dict_declares_no_version_by_default():
    """What value records, the canonical hashes and stored digests read stays as it was."""
    model, _ = read(stored_model())

    assert JSON_VERSION_KEY not in JsonSerializer().model_to_dict(model)
    assert JSON_VERSION_KEY not in JsonSerializer().model_to_dict(the_segment(model))


def test_the_hashes_do_not_read_the_stamp():
    model, _ = read(stored_model())
    again, _ = read(JsonSerializer().model_to_dict(model, declare_version=True))

    assert canonical_json_hash(again) == canonical_json_hash(model)
    assert model_digest(again) == model_digest(model)


@pytest.mark.parametrize("which", ["model", "part"])
def test_a_stamped_dict_round_trips_with_nothing_reported(which):
    """A stored 2.0 model, read and stored again stamped, then read once more."""
    model, _ = read(stored_model())
    value = model if which == "model" else the_segment(model)

    stored = JsonSerializer().model_to_dict(value, declare_version=True)
    again, entries = read(stored)

    assert entries == []
    assert again == value
    assert_data_kept(again if which == "part" else the_segment(again))
    assert json.dumps(stored).count("PercentageUnit") == 0
