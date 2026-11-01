"""The CLI on documents that hold a NaN or an infinity.

Every JSON document a command writes -- ``convert`` on both its routes -- and the diff it
prints are JSON a strict parser reads, where they held Python's bare ``NaN``.
"""

from __future__ import annotations

import json
import math
import warnings

import pytest

typer = pytest.importorskip(
    "typer", reason="CLI tests require the 'cli' extra (pip install pydexpi[cli])"
)

from lxml import etree  # noqa: E402

from pydexpi.cli import app  # noqa: E402
from pydexpi.hashing import model_digest  # noqa: E402
from pydexpi.loaders.json_serializer import JsonSerializer  # noqa: E402
from pydexpi.loaders.public import load_json_file, load_xml_file  # noqa: E402
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer  # noqa: E402
from pydexpi.pydexpi_classes.pydexpi_classes import (  # noqa: E402
    Chamber,
    EngineeringModel,
    PhysicalQuantity,
    PlantModel,
    PressureGaugeUnit,
    Tank,
    TemperatureUnit,
)
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model  # noqa: E402
from tests.test_cli.test_cli import REFERENCE_JSON, runner  # noqa: E402

CHAMBER = "Chamber3"


def _refuse(token: str):
    raise ValueError(f"{token} is not JSON")


def strict(text: str):
    """*text* as a strict JSON parser reads it: Python's bare NaN and Infinity are an error."""
    return json.loads(text, parse_constant=_refuse)


def _chamber(model):
    return next(o for o in get_all_instances_in_model(model) if o.id == CHAMBER)


@pytest.fixture()
def documents(tmp_path):
    """The reference P&ID holding a NaN and an infinity, and its repair, as JSON documents."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = load_json_file(REFERENCE_JSON)
    chamber = _chamber(model)
    chamber.upperLimitDesignPressure = PhysicalQuantity(value=math.nan, unit=PressureGaugeUnit.BAR)
    chamber.lowerLimitDesignPressure = PhysicalQuantity(value=-math.inf, unit=PressureGaugeUnit.BAR)
    JsonSerializer().save(model, tmp_path, "holding.json")
    # The repair: the one pressure made finite.
    chamber.upperLimitDesignPressure = PhysicalQuantity(value=5.0, unit=PressureGaugeUnit.BAR)
    JsonSerializer().save(model, tmp_path, "repaired.json")
    return tmp_path / "holding.json", tmp_path / "repaired.json"


def _load(path):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return load_xml_file(path) if path.suffix == ".xml" else load_json_file(path)


def test_a_document_does_not_differ_from_itself_in_the_other_spelling(documents, tmp_path):
    """The same document with its NaN as a string, as pyDEXPI writes it, and as the bare token
    it wrote before: two NaN objects once loaded, which the diff used to call a modified
    attribute."""
    holding, _repaired = documents
    JsonSerializer(non_finite="constants").save(_load(holding), tmp_path, "constants.json")
    constants = tmp_path / "constants.json"

    assert '"value": "NaN"' in holding.read_text(encoding="utf-8")
    assert '"value": NaN' in constants.read_text(encoding="utf-8")
    strict(holding.read_text(encoding="utf-8"))
    assert runner.invoke(app, ["diff", str(holding), str(constants), "--exit-code"]).exit_code == 0


@pytest.fixture(scope="module")
def sources(tmp_path_factory):
    """One small model holding a NaN and both infinities, as three source documents.

    ``strings.json`` as pyDEXPI writes it, ``constants.json`` as it wrote it before, and
    ``holding.xml``. Every id is the model's own, so each loads to the same digest. The tests
    only read them, so they are written once.
    """
    directory = tmp_path_factory.mktemp("non_finite_sources")
    chamber = Chamber(
        id=CHAMBER,
        upperLimitDesignPressure=PhysicalQuantity(value=math.nan, unit=PressureGaugeUnit.BAR),
        lowerLimitDesignPressure=PhysicalQuantity(value=-math.inf, unit=PressureGaugeUnit.BAR),
        upperLimitDesignTemperature=PhysicalQuantity(value=math.inf, unit=TemperatureUnit.KELVIN),
    )
    tank = Tank(id="Tank1", tagName="NaN", chambers=[chamber])
    model = EngineeringModel(
        id="Model1", conceptualModel=PlantModel(id="Plant1", taggedPlantItems=[tank])
    )
    # Each spelling by name, so that the sources do not follow the serializer's default.
    JsonSerializer(non_finite="strings").save(model, directory, "strings")
    JsonSerializer(non_finite="constants").save(model, directory, "constants")
    DexpiXmlSerializer().save(model, directory, "holding")
    return directory, model_digest(_load(directory / "strings.json"))


@pytest.mark.parametrize("fast", [False, True], ids=["validated", "fast"])
@pytest.mark.parametrize("source", ["constants.json", "holding.xml"])
def test_convert_writes_strict_json_on_both_routes(sources, tmp_path, source, fast):
    """From DEXPI XML and from a JSON document in the old spelling, with and without
    ``--fast``, which builds no model: the same model, in JSON a strict parser reads."""
    directory, digest = sources
    out = tmp_path / "out.json"

    converted = runner.invoke(
        app, ["convert", str(directory / source), "-o", str(out), *(["--fast"] if fast else [])]
    )

    assert converted.exit_code == 0, converted.output
    assert "falling back" not in converted.output
    text = out.read_text(encoding="utf-8")
    strict(text)
    for token in ("NaN", "-Infinity", "Infinity"):
        assert f'"value": "{token}"' in text
    assert '"tagName": "NaN"' in text
    loaded = _load(out)
    assert model_digest(loaded) == digest
    chamber = _chamber(loaded)
    assert math.isnan(chamber.upperLimitDesignPressure.value)
    assert chamber.lowerLimitDesignPressure.value == -math.inf
    assert chamber.upperLimitDesignTemperature.value == math.inf


@pytest.mark.parametrize("fast", [False, True], ids=["validated", "fast"])
@pytest.mark.parametrize("spelling", ["strings.json", "constants.json"])
def test_convert_to_xml_writes_a_double_from_either_spelling(sources, tmp_path, spelling, fast):
    """``--fast`` has only the document, where such a number is a string: it wrote
    ``<String>NaN</String>`` for the pressure, which the element's type contradicts. The tag
    name ``"NaN"`` is a string, and stays one."""
    directory, digest = sources
    out = tmp_path / "out.xml"

    converted = runner.invoke(
        app,
        ["convert", str(directory / spelling), "-o", str(out), *(["--fast"] if fast else [])],
    )

    assert converted.exit_code == 0, converted.output
    assert "falling back" not in converted.output
    root = etree.fromstring(out.read_bytes())
    (chamber,) = [element for element in root.iter("Object") if element.get("id") == CHAMBER]
    values = {
        data.get("property"): [(leaf.tag, leaf.text) for leaf in data.iter("Double", "String")]
        for data in chamber.iterchildren("Data")
        if data.get("property").endswith(("DesignPressure", "DesignTemperature"))
    }
    assert values == {
        "UpperLimitDesignPressure": [("Double", "NaN")],
        "LowerLimitDesignPressure": [("Double", "-INF")],
        "UpperLimitDesignTemperature": [("Double", "INF")],
    }
    assert [element.text for element in root.iter("String")].count("NaN") == 1
    assert model_digest(_load(out)) == digest


def test_the_diff_as_json_is_strict_too(documents):
    holding, repaired = documents

    printed = runner.invoke(app, ["diff", str(holding), str(repaired), "--json"])

    assert printed.exit_code == 0, printed.output
    (modified,) = [
        entry
        for entry in strict(printed.stdout)["modified_objects"]
        if entry["object_id_1"] == CHAMBER
    ]
    (change,) = modified["changes"]
    assert change["old_value"]["data"]["data"]["value"] == "NaN"
    assert change["new_value"]["data"]["data"]["value"] == 5.0
