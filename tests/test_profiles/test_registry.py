"""The schema registry: building it from profiles, resolving names, validating values."""

import pickle
import re
from datetime import datetime

import pytest

from pydexpi import pydexpi_classes
from pydexpi.profiles import (
    ProfileDefinitionError,
    ProfileError,
    QualifiedName,
    SchemaRegistry,
    extension_values,
)
from pydexpi.pydexpi_classes.pydexpi_classes import (
    CentrifugalPump,
    EngineeringModel,
    FlowDetector,
    FlowMeasuringElement,
    LengthUnit,
    MassUnit,
    Nozzle,
    OperationClassification,
    PhysicalQuantity,
    PlantModel,
    Tank,
    Undefined,
)
from pydexpi.toolkits.base_model_utils import get_dexpi_package_mapping
from pydexpi.validation import validate
from tests.test_profiles.helpers import (
    EXAMPLE,
    EXAMPLE_URI,
    OTHER,
    OTHER_URI,
    data_property,
    example_registry,
    tiny_profile,
)


def profile_issues(registry: SchemaRegistry, obj):
    """What validation with *registry* finds against its profiles."""
    return validate(obj, schema_registry=registry).profile


def millimetres(value: float) -> PhysicalQuantity:
    return PhysicalQuantity(value=value, unit=LengthUnit.MILLIMETRE)


def tank_extension(*properties: str, name: str = "Tiny") -> SchemaRegistry:
    """A registry with one class extension of Tank holding *properties*."""
    body = f'<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">{"".join(properties)}</ClassExtension>'
    return SchemaRegistry([tiny_profile(body, name)])


class TestBuilding:
    def test_nothing_global_changes(self):
        names, fields = set(vars(pydexpi_classes)), dict(Nozzle.model_fields)
        mapping = dict(get_dexpi_package_mapping())
        SchemaRegistry([EXAMPLE, OTHER])
        assert set(vars(pydexpi_classes)) == names
        assert dict(Nozzle.model_fields) == fields
        assert dict(get_dexpi_package_mapping()) == mapping

    def test_the_profiles_and_their_prefixes(self):
        registry = SchemaRegistry([EXAMPLE, (OTHER, "Second")])
        assert [model.uri for model in registry.profiles] == [EXAMPLE_URI, OTHER_URI]
        assert dict(registry.prefixes) == {"Example": EXAMPLE_URI, "Second": OTHER_URI}

    def test_a_url_is_never_fetched(self):
        with pytest.raises(ProfileDefinitionError, match="never fetched"):
            SchemaRegistry(["https://example.org/dexpi/profiles/Example.xml"])

    @pytest.mark.parametrize(
        ("source", "message"),
        [
            ("https://example.org/Base/1", "Load that profile first; nothing is fetched"),
            # DEXPI 2.0.0 is read as 2.0.1 since stage 5 (X5); another version is not.
            ("https://data.dexpi.org/models/3.0.0/Plant.xml", "neither a DEXPI 2.0.1 model"),
        ],
    )
    def test_an_import_that_is_neither_dexpi_nor_loaded_is_refused(self, source, message):
        data = tiny_profile("").replace(
            b"</Model>", f'<Import prefix="X" source="{source}"/></Model>'.encode()
        )
        with pytest.raises(ProfileDefinitionError, match=message):
            SchemaRegistry([data])

    def test_a_profile_may_build_on_one_loaded_before_it(self):
        derived = tiny_profile(
            '<ConcreteClass name="Turbine" superTypes="Ex/Profile.FlowMeter"/>'
        ).replace(b"<Import", f'<Import prefix="Ex" source="{EXAMPLE_URI}"/><Import'.encode(), 1)
        registry = SchemaRegistry([EXAMPLE, derived])
        turbine = registry.profile_class("Tiny/Turbine")
        assert issubclass(turbine, registry.profile_class("Example/FlowMeter"))
        assert "Example/Profile.FlowMeter.MeasuringPrinciple" in [
            p.spelling for p in registry.properties_of(turbine)
        ]

    @pytest.mark.parametrize("prefix", ["Plant", "not a name"])
    def test_a_prefix_must_be_a_free_name(self, prefix):
        with pytest.raises(ProfileDefinitionError, match="no DEXPI name, or is DEXPI's own"):
            SchemaRegistry([(EXAMPLE, prefix)])

    def test_a_profile_or_prefix_is_loaded_once(self):
        with pytest.raises(ProfileDefinitionError, match="is taken"):
            SchemaRegistry([EXAMPLE, (EXAMPLE, "Again")])
        with pytest.raises(ProfileDefinitionError, match="is taken"):
            SchemaRegistry([EXAMPLE, (OTHER, "Example")])

    @pytest.mark.parametrize(
        ("body", "message"),
        [
            (
                '<ConcreteClass name="Bad" superTypes="Plant/Nothing.Here"/>',
                "line 1: the supertype Plant/Nothing.Here",
            ),
            (
                '<ClassExtension name="E" baseType="Plant/Nothing.Here"/>',
                "extends Plant/Nothing.Here",
            ),
            (
                f'<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">{data_property("TagName")}</ClassExtension>',
                "Tank has a property TagName already",
            ),
            (
                f'<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">{data_property("Size", 2, 1)}</ClassExtension>',
                "lower 2 is above upper 1",
            ),
            (
                (
                    '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
                    '<ReferenceProperty name="R" lower="0" upper="1" oppositeLower="2" '
                    'oppositeUpper="1" isOrdered="false" isUnique="false">'
                    '<ClassReference type="Plant/ProcessEquipment.Nozzle"/></ReferenceProperty>'
                    "</ClassExtension>"
                ),
                "oppositeLower 2 is above oppositeUpper 1",
            ),
            (
                (
                    '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank"><DataProperty '
                    'name="Size" lower="0" upper="1" isOrdered="false" isUnique="false">'
                    '<DataTypeReference type="Plant/ProcessEquipment.Nozzle"/></DataProperty>'
                    "</ClassExtension>"
                ),
                "is no DEXPI data type",
            ),
            (
                '<ConcreteClass name="A" superTypes="/B"/><ConcreteClass name="B" superTypes="/A"/>',
                "form a cycle",
            ),
        ],
    )
    def test_a_profile_that_names_what_does_not_fit_is_refused(self, body, message):
        with pytest.raises(ProfileDefinitionError, match=re.escape(message)):
            SchemaRegistry([tiny_profile(body)])

    def test_extended_makes_a_new_registry(self):
        registry = example_registry("Ex")
        bigger = registry.extended(OTHER)
        assert dict(bigger.prefixes) == {"Ex": EXAMPLE_URI, "Other": OTHER_URI}
        assert dict(registry.prefixes) == {"Ex": EXAMPLE_URI}
        assert bigger.profile_class("Ex/FlowMeter") is registry.profile_class("Ex/FlowMeter")

    def test_a_registry_pickles_as_its_profiles(self):
        registry = SchemaRegistry([(EXAMPLE, "Ex"), OTHER])
        copy = pickle.loads(pickle.dumps(registry))
        assert dict(copy.prefixes) == dict(registry.prefixes)
        assert copy.profile_class("Ex/FlowMeter") is registry.profile_class("Ex/FlowMeter")
        assert repr(copy) == f"SchemaRegistry([Ex={EXAMPLE_URI}, Other={OTHER_URI}])"


class TestClasses:
    def test_a_profile_class_is_a_subclass_of_its_dexpi_supertype_without_fields(self):
        meter = example_registry().profile_class("Example/FlowMeter")
        assert issubclass(meter, FlowDetector) and meter.__name__ == "FlowMeter"
        assert meter.model_fields.keys() == FlowDetector.model_fields.keys()
        assert meter.uri == f"{EXAMPLE_URI}#Profile.FlowMeter"

    def test_two_profiles_defining_flow_meter_in_one_process(self):
        both = SchemaRegistry([EXAMPLE, OTHER])
        example, other = (
            both.profile_class("Example/FlowMeter"),
            both.profile_class("Other/FlowMeter"),
        )
        assert example is not other and example.__name__ == other.__name__
        assert issubclass(example, FlowDetector) and issubclass(other, FlowMeasuringElement)
        assert example is both.profile_class(QualifiedName(EXAMPLE_URI, "Profile.FlowMeter"))
        assert other is both.profile_class(f"{OTHER_URI}#FlowMeter")
        assert [p.name for p in both.properties_of(example)] == ["MeasuringPrinciple"]
        assert [p.name for p in both.properties_of(other)] == ["Accuracy"]
        assert SchemaRegistry([OTHER]).profile_class("Other/FlowMeter") is other

    @pytest.mark.parametrize(
        ("name", "message"),
        [
            (
                "FlowMeter",
                "Write it with its profile's prefix, prefix/Name. Did you mean 'Other/FlowMeter' or 'Example/FlowMeter'?",
            ),
            ("Example/FlowMetre", "Did you mean 'Example/FlowMeter'"),
            (
                "Exmaple/FlowMeter",
                "under the prefix 'Exmaple' (loaded: Example, Other). Did you mean 'Example'",
            ),
            (f"{EXAMPLE_URI}#Profile.Nothing", "is no class of a loaded profile"),
        ],
    )
    def test_a_misspelt_class_is_an_error_with_a_suggestion(self, name, message):
        with pytest.raises(ProfileError, match=re.escape(message)):
            SchemaRegistry([EXAMPLE, OTHER]).profile_class(name)

    def test_holds_class(self):
        registry = example_registry()
        assert registry.holds_class(Tank)
        assert registry.holds_class(registry.profile_class("Example/FlowMeter"))
        assert not registry.holds_class(SchemaRegistry([OTHER]).profile_class("Other/FlowMeter"))


class TestPropertySpellings:
    registry = example_registry()

    @pytest.mark.parametrize(
        "name",
        [
            "Example/NominalDiameter",
            "Example/Profile.NozzleExtension.NominalDiameter",
            f"{EXAMPLE_URI}#Profile.NozzleExtension.NominalDiameter",
            QualifiedName(EXAMPLE_URI, "Profile.NozzleExtension.NominalDiameter"),
        ],
    )
    def test_the_full_short_and_qualified_forms(self, name):
        found = self.registry.property(name, Nozzle)
        assert found.identity == QualifiedName(
            EXAMPLE_URI, "Profile.NozzleExtension.NominalDiameter"
        )
        assert (found.spelling, found.short_spelling) == (
            "Example/Profile.NozzleExtension.NominalDiameter",
            "Example/NominalDiameter",
        )

    def test_an_extension_of_a_supertype_applies_to_its_subclasses(self):
        assert self.registry.property("Example/DesignCode", CentrifugalPump).name == "DesignCode"

    @pytest.mark.parametrize(
        ("name", "message"),
        [
            (
                "Example/NominalDiameta",
                "Did you mean 'Example/NominalDiameter' or 'Example/Profile.NozzleExtension.NominalDiameter'?",
            ),
            ("NominalDiameter", "Write it with its profile's prefix, prefix/Name. Did you mean"),
            (
                "Example/DesignCode",
                "Example/Profile.ProcessEquipmentExtension.DesignCode does not apply to Nozzle: it is declared for ProcessEquipment",
            ),
            ("Exampel/Facing", "Did you mean 'Example'"),
        ],
    )
    def test_strict_errors_with_suggestions(self, name, message):
        with pytest.raises(ProfileError, match=re.escape(message)):
            self.registry.property(name, Nozzle)

    def test_a_short_form_two_extensions_share_is_ambiguous(self):
        body = (
            f'<ClassExtension name="A" baseType="Plant/ProcessEquipment.Tank">{data_property("Code")}</ClassExtension>'
            f'<ClassExtension name="B" baseType="Plant/ProcessEquipment.ProcessEquipment">{data_property("Code")}</ClassExtension>'
        )
        registry = SchemaRegistry([tiny_profile(body)])
        with pytest.raises(
            ProfileError, match=r"names more than one property of Tank: Tiny/A\.Code"
        ):
            registry.property("Tiny/Code", Tank)
        assert registry.property("Tiny/B.Code", Tank).identity.path == "B.Code"


class TestValues:
    def test_set_and_get(self):
        registry = example_registry()
        nozzle = Nozzle(id="N1")
        registry.set(nozzle, "Example/NominalDiameter", millimetres(50.0))
        assert registry.get(nozzle, "Example/NominalDiameter") == millimetres(50.0)
        assert type(nozzle) is Nozzle
        assert list(extension_values(nozzle)) == [
            QualifiedName(EXAMPLE_URI, "Profile.NozzleExtension.NominalDiameter")
        ]

    def test_unset_values(self):
        registry = example_registry()
        tank = Tank(id="T1")
        assert (
            registry.get(tank, "Example/DesignCode"),
            registry.get(tank, "Example/Remarks"),
        ) == (None, ())
        registry.set(tank, "Example/DesignCode", "EN 13445")
        registry.set(tank, "Example/DesignCode", None)
        registry.set(tank, "Example/Remarks", ["a"])
        registry.set(tank, "Example/Remarks", [])
        assert tank.__pydantic_private__ is None and tank == Tank(id="T1")

    def test_undefined_a_standard_enumeration_and_an_int_for_a_double(self):
        registry = SchemaRegistry([EXAMPLE, OTHER])
        nozzle, tank = Nozzle(id="N1"), Tank(id="T1")
        registry.set(nozzle, "Example/NominalDiameter", Undefined())
        registry.set(tank, "Example/Operation", "ContinuousOperation")
        assert (
            registry.get(tank, "Example/Operation") is OperationClassification.CONTINUOUSOPERATION
        )
        meter = registry.create("Other/FlowMeter", {"Other/Accuracy": 2}, id="FM1")
        assert registry.get(meter, "Other/Accuracy") == 2.0 and isinstance(
            registry.get(meter, "Other/Accuracy"), float
        )

    @pytest.mark.parametrize(
        ("name", "value", "message"),
        [
            (
                "Example/NominalDiameter",
                PhysicalQuantity(value=1.0, unit=MassUnit.KILOGRAM),
                "its unit MassUnit.KILOGRAM is no LengthUnit",
            ),
            (
                "Example/NominalDiameter",
                50.0,
                "Undefined() or a PhysicalQuantity in LengthUnit is expected, not 50.0",
            ),
            ("Example/NominalDiameter", [millimetres(1.0)], "takes one value, not a list"),
        ],
    )
    def test_a_value_that_does_not_fit_is_refused(self, name, value, message):
        registry, nozzle = example_registry(), Nozzle(id="N1")
        with pytest.raises(
            ProfileError,
            match=re.escape("Nozzle N1: Example/Profile.NozzleExtension.NominalDiameter"),
        ) as raised:
            registry.set(nozzle, name, value)
        assert message in str(raised.value)
        assert extension_values(nozzle) == {}

    @pytest.mark.parametrize(
        ("name", "value", "message"),
        [
            ("Example/DesignCode", 42, "a str is expected, not 42"),
            ("Example/Operation", "Continuous", "is no literal of OperationClassification"),
            ("Example/Remarks", "one", "takes a list of values, not a str"),
            ("Example/Remarks", ["a", "a"], "holds each value once"),
            ("Example/Remarks", ["a", 1], "a str is expected, not 1"),
        ],
    )
    def test_types_and_multiplicity_on_tank(self, name, value, message):
        with pytest.raises(ProfileError, match=re.escape(message)):
            example_registry().set(Tank(id="T1"), name, value)

    @pytest.mark.parametrize(
        ("name", "cls", "kind"),
        [
            ("Example/ConnectedInstrument", Nozzle, "ObjectValue"),
            ("Example/InspectionRecords", Tank, "ObjectValue"),
            ("Example/Facing", Nozzle, "ProfileEnumerationValue"),
        ],
    )
    def test_compositions_references_and_profile_enumerations_are_typed(self, name, cls, kind):
        """Stage 4 (S1, S3): every property has a type, and a value is checked against it."""
        registry = example_registry()
        assert type(registry.property(name, cls).value_type).__name__ == kind
        with pytest.raises(ProfileError, match="is expected"):
            prop = registry.property(name, cls)
            registry.set(cls(id="X1"), name, [Tank(id="T9")] if prop.many else Tank(id="T9"))


class TestCardinality:
    """R3: lower <= number of values <= upper, upper 0 included."""

    def test_a_lower_bound_counts_values(self):
        registry = tank_extension(data_property("Tags", lower=3, upper=None))
        with pytest.raises(ProfileError, match=r"holds 1 value\(s\), at least 3 are required"):
            registry.create(Tank, {"Tiny/Tags": ["only"]}, id="T1")
        tank = registry.create(Tank, {"Tiny/Tags": ["a", "b", "c"]}, id="T1")
        registry.set(tank, "Tiny/Tags", ["a", "b"])
        assert [issue.message for issue in profile_issues(registry, tank)] == [
            "Tiny/E.Tags holds 2 value(s), at least 3 are required."
        ]

    def test_an_upper_bound(self):
        registry = tank_extension(data_property("Dates", upper=2, kind="DateTime"))
        day = datetime(2026, 12, 7)
        with pytest.raises(ProfileError, match="takes at most 2 values, not 3"):
            registry.set(Tank(id="T1"), "Tiny/Dates", [day, day, day])

    def test_upper_zero_is_allowed_and_takes_no_value(self):
        registry = tank_extension(data_property("Never", upper=0))
        with pytest.raises(ProfileError, match="takes at most 0 values, not 1"):
            registry.set(Tank(id="T1"), "Tiny/Never", "x")
        assert profile_issues(registry, Tank(id="T1")) == []

    def test_a_required_single_value(self):
        registry = example_registry()
        with pytest.raises(ProfileError, match=r"InspectionDate holds 0 value\(s\), at least 1"):
            registry.create("Example/InspectionRecord", id="IR1")
        record = registry.create(
            "Example/InspectionRecord", {"Example/InspectionDate": datetime(2026, 12, 7)}, id="IR1"
        )
        assert profile_issues(registry, record) == []


class TestAbstractProfileClasses:
    """R3: an abstract profile class has no objects, whatever the path."""

    registry = SchemaRegistry(
        [
            tiny_profile(
                '<AbstractClass name="Meter" superTypes="Plant/Instrumentation.FlowDetector"/>',
                "Abstract",
            )
        ]
    )

    def test_create_and_direct_construction_are_refused(self):
        with pytest.raises(ProfileError, match="is abstract in its profile"):
            self.registry.create("Abstract/Meter", id="M1")
        with pytest.raises(TypeError, match="is abstract in its profile"):
            self.registry.profile_class("Abstract/Meter")(id="M1")
        with pytest.raises(TypeError, match="is abstract in its profile"):
            self.registry.profile_class("Abstract/Meter").model_construct(id="M1")

    def test_validate_reports_one_that_got_in_anyway(self):
        meter_class = self.registry.profile_class("Abstract/Meter")
        meter = meter_class.__new__(meter_class)
        meter.__setstate__(FlowDetector(id="M1").__getstate__())
        (issue,) = profile_issues(self.registry, meter)
        assert "abstract in its profile" in issue.message

    def test_a_class_of_another_registry_is_refused(self):
        other_class = SchemaRegistry([OTHER]).profile_class("Other/FlowMeter")
        with pytest.raises(ProfileError, match="this registry does not hold"):
            example_registry().create(other_class, id="FM1")


def test_validate_reports_values_and_classes_of_profiles_it_does_not_hold():
    tank = Tank(id="T1")
    example_registry().set(tank, "Example/DesignCode", "EN 13445")
    meter = SchemaRegistry([OTHER]).create("Other/FlowMeter", id="FM1")
    other = SchemaRegistry([OTHER])
    assert [issue.message for issue in profile_issues(other, tank)] == [
        f"holds {EXAMPLE_URI}#Profile.ProcessEquipmentExtension.DesignCode, which no profile here declares for it."
    ]
    assert profile_issues(other, meter) == []
    assert "not of a profile here" in str(profile_issues(example_registry(), meter)[0])


def test_every_construct_is_evaluated():
    """Stage 4: compositions, references and a profile's enumerations -- also inside a union --
    are set and checked, and a required one left out is reported; nothing is unevaluated."""
    body = (
        '<Enumeration name="Grade"><EnumerationLiteral name="A"/></Enumeration>'
        '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
        '<DataProperty name="Grade" lower="1" upper="1" isOrdered="false" isUnique="false">'
        '<DataTypeReference type="/Grade"/></DataProperty>'
        '<DataProperty name="Either" lower="0" upper="1" isOrdered="false" isUnique="false">'
        '<UnionDataType><DataTypeReference type="Builtin/Undefined"/>'
        '<DataTypeReference type="/Grade"/></UnionDataType></DataProperty>'
        '<CompositionProperty name="Parts" lower="0" isOrdered="true">'
        '<ClassReference type="Plant/ProcessEquipment.Nozzle"/></CompositionProperty>'
        '<ReferenceProperty name="Twin" lower="1" upper="1" isOrdered="false" isUnique="false" '
        'oppositeLower="0"><ClassReference type="Plant/ProcessEquipment.Tank"/></ReferenceProperty>'
        '<DataProperty name="When" lower="0" upper="1" isOrdered="false" isUnique="false">'
        '<UnionDataType><DataTypeReference type="Builtin/String"/>'
        '<DataTypeReference type="Builtin/DateTime"/></UnionDataType></DataProperty>'
        "</ClassExtension>"
    )
    registry = SchemaRegistry([tiny_profile(body, "Deferred")])
    tank, twin = Tank(id="T1"), Tank(id="T2")
    registry.set(tank, "Deferred/Either", "A")
    registry.set(tank, "Deferred/Parts", [Nozzle(id="N1")])
    registry.set(tank, "Deferred/When", datetime(2026, 1, 1))
    with pytest.raises(ProfileError, match=re.escape("Deferred/E.Grade holds 0 value")):
        registry.create(Tank, id="T3")
    model = EngineeringModel(id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=[tank]))
    registry._bind(tank)  # as read from a document naming the profile
    report = validate(model, schema_registry=registry)
    assert [issue.message for issue in report.profile] == [
        "Deferred/E.Grade holds 0 value(s), at least 1 are required.",
        "Deferred/E.Twin holds 0 value(s), at least 1 are required.",
    ]
    assert report.unevaluated == () and not report.passed
    registry.set(tank, "Deferred/Grade", "A")
    registry.set(tank, "Deferred/Twin", twin)
    # The twin is no object of the model: refused as dangling, and it lacks its own values.
    assert [issue.message for issue in validate(model, schema_registry=registry).profile] == [
        "Deferred/E.Grade holds 0 value(s), at least 1 are required.",
        "Deferred/E.Twin holds 0 value(s), at least 1 are required.",
        "Deferred/E.Twin refers to Tank T2, which the model does not compose.",
    ]
