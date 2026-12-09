"""Acceptance tests of X8 (ADR 0004, stage 5): a profile's reference data -- named objects in its
model file -- referred to from instances, in every format and every generic operation. Both
prototypes, R-a (read-only objects of the registry) and R-b (a value naming the datum), are judged
by these. They use two calls of the registry only, so they hold for either:

- ``registry.reference_data(spelling)``: the value a reference holds for the datum spelled
  ``prefix/<path>`` (or by its qualified name);
- ``registry.resolve(value)``: the datum's read-only object, whose values the registry reads.
"""

from __future__ import annotations

import copy
import pickle
import subprocess
import sys
from pathlib import Path

import pytest

from pydexpi.diff import id_diff
from pydexpi.hashing import model_digest
from pydexpi.loaders import DexpiXmlSerializer, JsonSerializer
from pydexpi.loaders.public import load_json_string, load_xml_string
from pydexpi.profiles import ProfileError, SchemaRegistry
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, PlantModel, Tank
from pydexpi.validation import validate

CODES = Path(__file__).parent / "fixtures" / "Codes.xml"
URI = "https://example.org/dexpi/profiles/Codes/1.0"


@pytest.fixture(scope="module")
def registry() -> SchemaRegistry:
    return SchemaRegistry([CODES])


def build(registry: SchemaRegistry, code: str = "Motor", prefix: str = "Codes") -> EngineeringModel:
    tank = Tank(id="T1", tagName="T-1")
    registry.set(
        tank, f"{prefix}/TypeCode", registry.reference_data(f"{prefix}/Codes.TypeCodes.{code}")
    )
    usage = registry.create(
        f"{prefix}/SymbolUsage",
        {f"{prefix}/Symbol": registry.reference_data(f"{prefix}/S1")},
        id="U1",
    )
    registry.set(tank, f"{prefix}/Usages", [usage])
    return EngineeringModel(id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank]))


def tank_of(model):
    return model.conceptualModel.taggedPlantItems[0]


def test_the_profile_s_reference_data_is_read(registry):
    motor = registry.resolve(registry.reference_data("Codes/Codes.TypeCodes.Motor"))
    assert registry.get(motor, "Codes/Abbreviation") == "M"
    symbol = registry.resolve(registry.reference_data("Codes/S1"))  # nested, by its name alone
    assert registry.get(symbol, "Codes/Label") == "Pump"
    with pytest.raises(ProfileError, match="Did you mean"):
        registry.reference_data("Codes/Codes.TypeCodes.Motr")


def test_reference_data_is_read_only(registry):
    motor = registry.resolve(registry.reference_data("Codes/Codes.TypeCodes.Motor"))
    with pytest.raises((ProfileError, TypeError, ValueError)):
        registry.set(motor, "Codes/Abbreviation", "X")
    assert registry.get(motor, "Codes/Abbreviation") == "M"


def test_a_reference_holds_the_datum_and_validates(registry):
    model = build(registry)
    held = registry.get(tank_of(model), "Codes/TypeCode")
    assert held == registry.reference_data("Codes/Codes.TypeCodes.Motor")
    assert registry.get(registry.resolve(held), "Codes/Abbreviation") == "M"
    report = validate(model, schema_registry=registry)
    assert report.profile == [] and report.unevaluated == ()  # never dangling


@pytest.mark.parametrize("fmt", ["xml", "json"])
def test_round_trips(registry, fmt):
    model = build(registry)
    if fmt == "xml":
        text = DexpiXmlSerializer(schema_registry=registry).export_to_string(model)
        assert 'objects="Codes/Codes.TypeCodes.Motor"' in text
        loaded = load_xml_string(text, schema_registry=registry)
        again = DexpiXmlSerializer(schema_registry=registry).export_to_string(loaded)
    else:
        text = JsonSerializer().export_to_string(model)
        loaded = load_json_string(text, schema_registry=registry)
        again = JsonSerializer().export_to_string(loaded)
    assert again == text
    assert registry.get(tank_of(loaded), "Codes/TypeCode") == registry.reference_data(
        "Codes/Codes.TypeCodes.Motor"
    )


def test_yaml_round_trip(registry):
    yaml_notation = pytest.importorskip("pydexpi.loaders.yaml_notation")
    text = yaml_notation.dump_yaml(build(registry), schema_registry=registry).model
    loaded = yaml_notation.load_yaml(text, schema_registry=registry).model
    assert yaml_notation.dump_yaml(loaded, schema_registry=registry).model == text


def test_the_same_profile_in_two_registries_gives_equal_models(registry):
    other = SchemaRegistry([(CODES, "C")])
    first, second = build(registry), build(other, prefix="C")
    assert first == second
    assert model_digest(first) == model_digest(second)


def test_a_copy_keeps_the_datum(registry):
    model = build(registry)
    copied = copy.deepcopy(model)
    assert copied == model
    assert registry.get(tank_of(copied), "Codes/TypeCode") == registry.reference_data(
        "Codes/Codes.TypeCodes.Motor"
    )


def test_pickling_across_processes(registry, tmp_path):
    path = tmp_path / "model.pickle"
    path.write_bytes(pickle.dumps(build(registry)))
    script = (
        "import pickle, sys\n"
        "from pydexpi.profiles import SchemaRegistry\n"
        f"model = pickle.loads(open({str(path)!r}, 'rb').read())\n"
        f"registry = SchemaRegistry([{str(CODES)!r}])\n"
        "tank = model.conceptualModel.taggedPlantItems[0]\n"
        "held = registry.get(tank, 'Codes/TypeCode')\n"
        "assert registry.get(registry.resolve(held), 'Codes/Abbreviation') == 'M'\n"
        "print('ok')\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=False
    )
    assert done.stdout.strip() == "ok", done.stderr


def test_the_diff_reports_a_changed_datum(registry):
    (modified,) = id_diff(build(registry), build(registry, code="Valve")).modified_objects
    (change,) = modified.changes
    assert change.category == "reference"
    assert "Motor" in str(change.old_value) and "Valve" in str(change.new_value)


def test_the_digest_sees_the_datum(registry):
    assert model_digest(build(registry)) != model_digest(build(registry, code="Valve"))


DISC_STYLE = f"""<Model name="m" uri="http://example.org/m">
  <Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>
  <Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>
  <Import prefix="Codes" source="{URI}"/>
  <Object id="M1" type="Core/EngineeringModel">
    <Components property="ConceptualModel">
      <Object id="PM1" type="Plant/PlantModel">
        <Components property="TaggedPlantItems">
          <Object id="T1" type="Plant/ProcessEquipment.Tank">
            <Data property="TagName"><String>T-1</String></Data>
            <References property="Codes/TypeCode" objects="Codes/Codes.TypeCodes.Motor"/>
            <Components property="Codes/Usages">
              <Object id="U1" type="Codes/SymbolUsage">
                <References property="Symbol" objects="Codes/S1"/>
              </Object>
            </Components>
          </Object>
        </Components>
      </Object>
    </Components>
  </Object>
</Model>
"""


def test_a_disc_style_document_reads(registry):
    """Short spellings, a profile class's own property bare, a nested datum by its name alone."""
    model = load_xml_string(DISC_STYLE, schema_registry=registry)
    tank = tank_of(model)
    assert registry.get(tank, "Codes/TypeCode") == registry.reference_data(
        "Codes/Codes.TypeCodes.Motor"
    )
    (usage,) = registry.get(tank, "Codes/Usages")
    assert registry.get(usage, "Codes/Symbol") == registry.reference_data("Codes/S1")


def test_an_unknown_datum_is_refused_with_its_line(registry):
    text = DISC_STYLE.replace("TypeCodes.Motor", "TypeCodes.Pump")
    with pytest.raises(ValueError, match=r"TypeCodes\.Pump"):
        load_xml_string(text, schema_registry=registry)
