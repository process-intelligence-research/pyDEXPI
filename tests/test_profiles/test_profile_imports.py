"""A model built in code names every profile its profiles import (#86).

A document names each profile that a profile it names imports (R8), and its reader refuses one
that does not. The JSON and YAML writers have no registry: the classes, values and reference data
a registry makes record the profiles their profile imports, directly or not, and the writers name
them.
"""

import copy
import json
import pickle
import subprocess
import sys
from pathlib import Path

import pytest

from pydexpi.loaders import JsonSerializer
from pydexpi.loaders.public import load_json_string
from pydexpi.loaders.yaml_notation import dump_yaml, load_yaml
from pydexpi.profiles import SchemaRegistry
from pydexpi.profiles.classes import ProfileClassKey, profile_class, profile_class_key
from pydexpi.profiles.identity import QualifiedName
from pydexpi.profiles.metamodel import read_profile
from pydexpi.profiles.values import PropertyKind
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, PlantModel, Tank
from tests.test_profiles.helpers import data_property

ROOT = Path(__file__).resolve().parents[2]
PLANT = '<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>'
DETECTOR = "Plant/Instrumentation.FlowDetector"


def uri(name: str) -> str:
    return f"https://example.org/Imports86{name}/1"


def imports(*names: str) -> str:
    return "".join(f'<Import prefix="{name}" source="{uri(name)}"/>' for name in names) + PLANT


def reference(name: str, target: str) -> str:
    return (
        f'<ReferenceProperty name="{name}" isOrdered="false" isUnique="false" lower="0" '
        f'upper="1" oppositeLower="0"><ClassReference type="{target}"/></ReferenceProperty>'
    )


# Base declares an enumeration and two classes. Middle imports Base: it types a property with
# the enumeration, refers to Base's type codes, and derives a class from Base's. Top imports
# Middle only, so it imports Base through Middle. Catalog holds reference data of a Base class
# and imports Extra too, which nothing else uses.
BASE = (
    f'<Model name="Base" uri="{uri("Base")}">{PLANT}'
    '<Enumeration name="Colour"><EnumerationLiteral name="Red"/>'
    '<EnumerationLiteral name="Blue"/></Enumeration>'
    '<ConcreteClass name="TypeCode"/>'
    f'<ConcreteClass name="Gauge" superTypes="{DETECTOR}"/></Model>'
).encode()
EXTRA = f'<Model name="Extra" uri="{uri("Extra")}">{PLANT}</Model>'.encode()
MIDDLE = (
    f'<Model name="Middle" uri="{uri("Middle")}">{imports("Base")}'
    '<ConcreteClass name="SubGauge" superTypes="Base/Gauge"/>'
    '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
    '<DataProperty name="Colour" lower="0" upper="1" isOrdered="false" isUnique="false">'
    '<DataTypeReference type="Base/Colour"/></DataProperty>'
    f"{reference('TypeCode', 'Base/TypeCode')}</ClassExtension></Model>"
).encode()
TOP = (
    f'<Model name="Top" uri="{uri("Top")}">{imports("Middle")}'
    f'<ConcreteClass name="Meter" superTypes="{DETECTOR}"/><ConcreteClass name="Part"/>'
    '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
    f"{data_property('Note')}"
    '<CompositionProperty name="Parts" isOrdered="true" lower="0">'
    '<ClassReference type="/Part"/></CompositionProperty></ClassExtension></Model>'
).encode()
CATALOG = (
    f'<Model name="Catalog" uri="{uri("Catalog")}">{imports("Base", "Extra")}'
    '<Object name="Motor" type="Base/TypeCode"/></Model>'
).encode()
REGISTRY = SchemaRegistry([BASE, EXTRA, MIDDLE, TOP, CATALOG])

#: How the model uses a profile, and every profile its document must name.
CASES = {
    "a text of Top": ["Base", "Middle", "Top"],
    "a literal of Base, set through Middle": ["Base", "Middle"],
    "an object of a Top class": ["Base", "Middle", "Top"],
    "an object of a Middle class deriving from a Base class": ["Base", "Middle"],
    "an object composed through a Top extension": ["Base", "Middle", "Top"],
    "reference data of Catalog, through a Middle property": ["Base", "Catalog", "Extra", "Middle"],
}


def model(case: str) -> EngineeringModel:
    """A model built in code that records nothing of the profiles its profile imports."""
    tank = Tank(id="T1")
    plant = PlantModel(id="PM1", taggedPlantItems=[tank])
    if case == "a text of Top":
        REGISTRY.set(tank, "Top/Note", "a note")
    elif case == "a literal of Base, set through Middle":
        REGISTRY.set(tank, "Middle/Colour", REGISTRY.literal("Base/Colour.Red"))
    elif case == "an object of a Top class":
        plant.measuringSystems = [REGISTRY.create("Top/Meter", id="FM1")]
    elif case == "an object of a Middle class deriving from a Base class":
        plant.measuringSystems = [REGISTRY.create("Middle/SubGauge", id="FM1")]
    elif case == "an object composed through a Top extension":
        REGISTRY.set(tank, "Top/Parts", [REGISTRY.create("Top/Part", id="P1")])
    else:
        REGISTRY.set(tank, "Middle/TypeCode", REGISTRY.reference_data("Catalog/Motor"))
    return EngineeringModel(id="M1", conceptualModel=plant)


def named(case: str) -> list[str]:
    return [uri(name) for name in CASES[case]]


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize(
    "taken", [lambda m: m, copy.deepcopy, lambda m: pickle.loads(pickle.dumps(m))]
)
def test_json_names_the_imported_profiles_and_reads_back(case, taken):
    text = JsonSerializer().export_to_string(taken(model(case)))
    assert json.loads(text)["profiles"] == named(case)
    read = load_json_string(text, schema_registry=REGISTRY)
    assert JsonSerializer().export_to_string(read) == text


@pytest.mark.parametrize("case", CASES)
def test_yaml_reads_back(case):
    text = dump_yaml(model(case), schema_registry=REGISTRY).model
    read = load_yaml(text, schema_registry=REGISTRY).model
    assert dump_yaml(read, schema_registry=REGISTRY).model == text


def test_classes_values_and_data_record_the_imports_directly_or_not():
    assert profile_class_key(type(REGISTRY.create("Top/Meter", id="FM1"))).imports == {
        uri("Base"),
        uri("Middle"),
    }
    assert REGISTRY.property("Middle/Colour", Tank).kind.imports == {uri("Base")}
    assert REGISTRY.reference_data("Catalog/Motor").imports == {uri("Base"), uri("Extra")}


@pytest.mark.parametrize("case", CASES)
def test_the_imports_survive_a_pickle_into_a_process_without_the_profiles(case, tmp_path):
    """The writer there has no registry, and that process never loaded the profiles."""
    path = tmp_path / "model.pickle"
    path.write_bytes(pickle.dumps(model(case)))
    script = (
        "import json, pickle\n"
        "from pydexpi.loaders import JsonSerializer\n"
        f"model = pickle.loads(open({str(path)!r}, 'rb').read())\n"
        "print(json.dumps(json.loads(JsonSerializer().export_to_string(model))['profiles']))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script], check=False, capture_output=True, text=True, cwd=ROOT
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == named(case)


def test_a_kind_pickled_before_the_imports_were_recorded_reads_back_importing_none():
    kind = PropertyKind.__new__(PropertyKind)
    kind.__setstate__(["data", True, False])  # the state such a pickle holds
    assert kind == PropertyKind("data", True, False)
    recorded = PropertyKind("data", True, False, frozenset({uri("Base")}))
    assert pickle.loads(pickle.dumps(recorded)) == recorded


def test_a_class_key_pickled_before_the_imports_were_recorded_does_not_hide_them():
    """A key unpickled from before #86 records no imports. The class it makes is the one a
    registry loaded later gets, which then records its own key's imports."""
    base = f'<Model name="Bottom" uri="{uri("Bottom")}">{PLANT}</Model>'.encode()
    top = (
        f'<Model name="Above" uri="{uri("Above")}">{imports("Bottom")}'
        f'<ConcreteClass name="Meter" superTypes="{DETECTOR}"/></Model>'
    ).encode()
    detector = profile_class_key(type(REGISTRY.create("Top/Meter", id="FM1"))).bases
    old = ProfileClassKey.__new__(ProfileClassKey)
    old.__dict__.update(  # the state such a pickle holds: no imports
        identity=QualifiedName(uri("Above"), "Meter"),
        bases=detector,
        abstract=False,
        fingerprint=read_profile(top).fingerprint,
    )
    unpickled = profile_class(old)
    assert profile_class_key(unpickled).imports == frozenset()
    registry = SchemaRegistry([base, top])
    meter = registry.create("Above/Meter", id="FM1")
    assert type(meter) is unpickled
    assert profile_class_key(unpickled).imports == {uri("Bottom")}
    document = EngineeringModel(
        id="M1", conceptualModel=PlantModel(id="PM1", measuringSystems=[meter])
    )
    assert json.loads(JsonSerializer().export_to_string(document))["profiles"] == [
        uri("Above"),
        uri("Bottom"),
    ]


def test_a_datum_pickles_its_imports_in_its_state():
    """An earlier ProfileDatum takes two arguments and sets the state's fields as far as it has
    fields, so a pickle holding the imports reads there too; one without is pickled as before."""
    datum = REGISTRY.reference_data("Catalog/Motor")
    _, arguments, state = datum.__reduce__()
    assert arguments == (datum.identity, datum.type_key)
    assert state == [datum.identity, datum.type_key, datum.imports]
    assert pickle.loads(pickle.dumps(datum)).imports == {uri("Base"), uri("Extra")}
    plain = type(datum)(datum.identity, datum.type_key)
    assert plain.__reduce__() == (type(datum), (datum.identity, datum.type_key))
