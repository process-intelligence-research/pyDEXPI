"""The canonical digest covers profile information by qualified name (R2 and R5 of ADR 0004)."""

import hashlib
import json
import threading
from datetime import datetime

import pytest

from pydexpi import load_xml_file
from pydexpi.hashing import _exact_serializer, model_digest
from pydexpi.loaders import JsonSerializer
from pydexpi.profiles import SchemaRegistry, profile_information, values as profile_values
from pydexpi.pydexpi_classes.pydexpi_classes import Tank
from tests.conftest import DATA_DIR
from tests.test_profiles.helpers import EXAMPLE, example_model, example_registry, standard_model


def test_renaming_a_prefix_leaves_the_digest_unchanged():
    digest = model_digest(example_model(example_registry()))
    assert model_digest(example_model(example_registry("Renamed"), "Renamed")) == digest


def test_another_profile_uri_or_version_changes_it():
    digest = model_digest(example_model(example_registry()))
    for old, new in ((b"/Example/1.0", b"/Example/1.1"), (b"example.org", b"example.com")):
        changed = SchemaRegistry([EXAMPLE.read_bytes().replace(old, new)])
        assert model_digest(example_model(changed)) != digest


def test_values_of_every_kind_and_the_profile_context_are_digested():
    registry = example_registry()
    model = example_model(registry)
    digest = model_digest(model)
    tank = model.conceptualModel.taggedPlantItems[0]
    registry.set(tank, "Example/Operation", "IntermittentOperation")
    assert model_digest(model) != digest
    registry.set(tank, "Example/Operation", "ContinuousOperation")
    assert model_digest(model) == digest
    plain = standard_model()
    before = model_digest(plain)
    registry._bind(plain)  # bound, holding no value: the profile it names is digested
    assert model_digest(plain) != before
    dated = [
        model_digest(
            registry.create(
                "Example/InspectionRecord",
                {"Example/InspectionDate": datetime(2026, 12, d)},
                id="IR1",
            )
        )
        for d in (7, 8, 7)
    ]
    assert dated[0] == dated[2] != dated[1]


def test_a_profile_class_changes_it():
    meter = example_registry().create("Example/FlowMeter", id="FM1")
    assert model_digest(meter) != model_digest(type(meter).__mro__[1](id="FM1"))


def test_a_model_without_profile_information_digests_as_before():
    example_model(example_registry())
    model = standard_model()
    payload = json.dumps(
        _exact_serializer.model_to_dict(model), sort_keys=True, separators=(",", ":")
    )
    assert model_digest(model) == hashlib.sha256(payload.encode()).hexdigest()


@pytest.mark.parametrize("document", ["dexpi_2_0_1/synthetic_process.xml", "reference_pid.xml"])
def test_the_shortcut_changes_no_result(document, monkeypatch):
    """R5: with the process-wide shortcut forced off and on, the guards, the digest and the
    exports of a standard model give the same results."""
    model = load_xml_file(DATA_DIR / document)

    def results():
        return (
            profile_information(model),
            model_digest(model),
            JsonSerializer().export_to_string(model),
        )

    monkeypatch.setattr(profile_values, "_created", threading.Event())
    assert not profile_values.profile_information_created()
    shortcut = results()
    profile_values.mark_profile_information_created()
    assert results() == shortcut
    assert model_digest(Tank(id="T1")) == model_digest(Tank(id="T1"))
