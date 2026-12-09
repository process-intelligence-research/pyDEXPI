"""Identity by qualified name, independent of the registry (R1 of ADR 0004)."""

import copy
import gc
import multiprocessing
import pickle
import weakref

import pytest

from pydexpi import pydexpi_classes
from pydexpi.hashing import model_digest
from pydexpi.loaders import DexpiXmlSerializer, JsonSerializer
from pydexpi.loaders.yaml_notation import dump_yaml
from pydexpi.profiles import (
    ProfileDefinitionError,
    QualifiedName,
    SchemaRegistry,
    classes as generated_classes,
    extension_values,
    schema,
)
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, Nozzle, PlantModel
from pydexpi.toolkits.qualified_values import binding_of, bindings_of_class
from pydexpi.validation import (
    ValidationEngine,
    default_validator_factory,
    validate,
    validate_objects,
)
from tests.test_profiles.helpers import (
    EXAMPLE,
    EXAMPLE_URI,
    data_property,
    example_model,
    example_registry,
    tiny_profile,
)
from tests.test_profiles.spawned import read_pickled_after


def test_the_same_profile_in_two_registries_gives_equal_models():
    model_a = example_model(example_registry())
    model_b = example_model(example_registry("Ex"), "Ex")
    assert model_a == model_b
    assert model_digest(model_a) == model_digest(model_b)
    meter_a = model_a.conceptualModel.measuringSystems[0]
    meter_b = model_b.conceptualModel.measuringSystems[0]
    assert type(meter_a) is type(meter_b) and hash(meter_a) == hash(meter_b)


def test_a_value_differs_and_the_models_do():
    registry = example_registry()
    model_a, model_b = example_model(registry), example_model(registry)
    registry.set(model_b.conceptualModel.taggedPlantItems[0], "Example/DesignCode", "AD 2000")
    assert model_a != model_b


def test_another_version_of_a_profile_gives_other_classes():
    newer = EXAMPLE.read_bytes().replace(b"/Example/1.0", b"/Example/1.1")
    old_class = example_registry().profile_class("Example/FlowMeter")
    new_class = SchemaRegistry([newer]).profile_class("Example/FlowMeter")
    assert old_class is not new_class
    assert old_class(id="FM1") != new_class(id="FM1")


def test_values_are_keyed_by_qualified_names_not_by_prefixes():
    nozzle = Nozzle(id="N1")
    example_registry("AnyPrefix").set(nozzle, "AnyPrefix/NominalDiameter", None)
    example_registry("AnyPrefix").set(
        nozzle, "AnyPrefix/Profile.NozzleExtension.NominalDiameter", pydexpi_classes.Undefined()
    )
    assert list(extension_values(nozzle)) == [
        QualifiedName(EXAMPLE_URI, "Profile.NozzleExtension.NominalDiameter")
    ]
    assert example_registry().get(nozzle, "Example/NominalDiameter") == pydexpi_classes.Undefined()


def test_a_versioned_uri_names_one_definition():
    """A second, different definition under a URI already seen in the process is refused."""
    first = tiny_profile(
        '<ConcreteClass name="Gauge" superTypes="Plant/Instrumentation.FlowDetector"/>', "Gauges"
    )
    SchemaRegistry([first])
    changed = first.replace(b"FlowDetector", b"MeasuringSystem")
    with pytest.raises(
        ProfileDefinitionError, match=r"another definition of https://example\.org/Gauges/"
    ):
        SchemaRegistry([changed])
    SchemaRegistry([first.replace(b'name="Gauges"', b'name="Renamed"')])  # the same definition


def test_an_interrupted_load_claims_no_definition(monkeypatch):
    first = tiny_profile(
        '<ConcreteClass name="Cut" superTypes="Plant/Instrumentation.FlowDetector"/>', "Cut"
    )

    def interrupted(self):
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr(schema._Builder, "build", interrupted)
        with pytest.raises(KeyboardInterrupt):
            SchemaRegistry([first])
    SchemaRegistry([first.replace(b"FlowDetector", b"MeasuringSystem")])  # the corrected one


def test_an_object_of_another_definition_is_not_unpickled():
    """The key holds the profile's fingerprint, and unpickling claims it: a process that loaded
    another definition of the URI refuses the object rather than reading it into that one."""
    body = '<ConcreteClass name="Kept" superTypes="Plant/Instrumentation.FlowDetector"/>'
    registry = SchemaRegistry([tiny_profile(body, "Kept")])
    meter = registry.create("Kept/Kept", id="K1")
    assert (
        generated_classes.profile_class_key(type(meter)).fingerprint
        == registry.profiles[0].fingerprint
    )
    other = tiny_profile(body, "Kept").replace(b"FlowDetector", b"MeasuringSystem")
    with multiprocessing.get_context("spawn").Pool(1) as pool:
        result = pool.apply(read_pickled_after, (pickle.dumps(meter), other))
    assert "another definition of https://example.org/Kept/" in result


def test_profile_classes_and_properties_pickle_by_their_key():
    registry = example_registry()
    meter = registry.profile_class("Example/FlowMeter")
    assert pickle.loads(pickle.dumps(meter)) is meter
    prop = registry.property("Example/MeasuringPrinciple", meter)
    assert pickle.loads(pickle.dumps(prop)) == prop


def test_the_class_cache_holds_its_classes_weakly():
    body = '<ConcreteClass name="Passing" superTypes="Plant/Instrumentation.FlowDetector"/>'
    registry = SchemaRegistry([tiny_profile(body, "Passing")])
    key = generated_classes.profile_class_key(registry.profile_class("Passing/Passing"))
    assert key in generated_classes._classes
    del registry
    gc.collect()
    assert key not in generated_classes._classes


def _use_a_profile_class(
    name: str, engines: list[ValidationEngine], super_types: str
) -> weakref.ref:
    """Make a profile class, put it through every operation that keeps per-class state, and
    return a weak reference to it. The validation engine made after it goes to *engines*."""
    body = (
        f'<ConcreteClass name="{name}" superTypes="{super_types}">'
        f"{data_property('Serial')}</ConcreteClass>"
    )
    registry = SchemaRegistry([tiny_profile(body, name)])
    meter = registry.create(f"{name}/{name}", {f"{name}/Serial": "S-1"}, id="F1")
    # Texts the JSON reader and the DEXPI XML writer look up the class's fields for: a token
    # of a number that is not finite, in a field that holds a text (`field_types`).
    meter.measuringSystemNumber = "NaN"
    model = EngineeringModel(id="M", conceptualModel=PlantModel(id="PM", measuringSystems=[meter]))
    validate(model, schema_registry=registry)
    validate_objects([meter], schema_registry=registry)
    engines.append(ValidationEngine(list(default_validator_factory().rules.values())))
    engines[-1].validate(model, schema_registry=registry)
    binding_of(meter, "measuringSystemNumber")
    bindings_of_class(type(meter))
    model_digest(model)
    DexpiXmlSerializer().export_lossy(model)
    pickle.loads(pickle.dumps(model))
    copy.deepcopy(model)
    repr(model)
    JsonSerializer(schema_registry=registry).load_from_string(
        JsonSerializer().export_to_string(model)
    )
    DexpiXmlSerializer(schema_registry=registry).export_to_string(model)
    for refused in (
        lambda: dump_yaml(model),
        lambda: validate(model),
        meter.model_dump,
    ):
        with pytest.raises(ValueError):
            refused()
    json_text = JsonSerializer().export_to_string(
        EngineeringModel(id="M", conceptualModel=PlantModel(id="PM", measuringSystems=[]))
    )
    JsonSerializer(schema_registry=registry).load_from_string(json_text)
    return weakref.ref(type(meter))


@pytest.mark.parametrize(
    ("label", "super_types"),
    [
        ("Leak", "Plant/Instrumentation.FlowDetector"),
        # Several DEXPI supertypes: the class is its own `fields_class`, which per-class caches
        # are keyed by.
        ("Both", "Plant/Instrumentation.SensingLocation Plant/Instrumentation.FlowDetector"),
    ],
)
def test_no_operation_keeps_a_profile_class_alive(label, super_types):
    """A server that loads many profiles must not keep their classes once it lets them go."""
    validate(EngineeringModel(id="W"))  # the default engine exists before the classes
    engines: list[ValidationEngine] = []  # and these after them, kept
    alive = [_use_a_profile_class(f"{label}{index}", engines, super_types) for index in range(3)]
    gc.collect()
    assert [ref() for ref in alive] == [None, None, None]
    assert len(engines) == 3


@pytest.mark.parametrize("text", ["no-hash", "#Profile.A", "https://example.org/x#"])
def test_the_text_form_of_a_qualified_name(text):
    name = QualifiedName("https://example.org/x/1.0", "Profile.A")
    assert QualifiedName.parse(str(name)) == name and name.name == "A"
    with pytest.raises(ValueError, match="is no qualified name"):
        QualifiedName.parse(text)


def test_the_abstract_dexpi_classes_are_generated_classes():
    """The list read from the specification's model files names classes pyDEXPI has."""
    for name in generated_classes.ABSTRACT_DEXPI_CLASSES:
        assert issubclass(getattr(pydexpi_classes, name), pydexpi_classes.PyDexpiBaseModel), name
    assert "ConceptualObject" in generated_classes.ABSTRACT_DEXPI_CLASSES
    assert "FlowDetector" not in generated_classes.ABSTRACT_DEXPI_CLASSES
