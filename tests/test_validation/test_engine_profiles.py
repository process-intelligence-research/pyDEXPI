"""The validation engine and DEXPI profiles: never claim more than was checked (R8, ADR 0004)."""

import dataclasses

import pytest

from pydexpi.profiles import ProfileInformationError, SchemaRegistry
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EngineeringModel,
    FlowDetector,
    Nozzle,
    PlantModel,
)
from pydexpi.validation import (
    LevelOfRecommendation,
    ProfileValidationReport,
    RuleScope,
    ScopedValidationResult,
    ValidationEngine,
    ValidationIssue,
    default_validator_factory,
    validate,
    validate_objects,
)
from tests.test_profiles.helpers import data_property, example_registry, tiny_profile


class SeesFlowDetectors:
    id = "test_sees_flow_detectors"
    name = description = source = "Sees every FlowDetector"
    level_of_recommendation = LevelOfRecommendation.MANDATORY
    applies_to = FlowDetector
    scope = RuleScope.OBJECT

    def validate(self, obj):
        return [ValidationIssue("seen", "", self.id, self.level_of_recommendation, [obj.id])]


def model_with(*systems) -> EngineeringModel:
    return EngineeringModel(
        id="M1", conceptualModel=PlantModel(id="PM1", measuringSystems=list(systems))
    )


def test_a_class_made_after_the_engine_gets_its_standard_rules():
    engine = ValidationEngine([SeesFlowDetectors()])
    registry = SchemaRegistry(
        [
            tiny_profile(
                '<ConcreteClass name="Late" superTypes="Plant/Instrumentation.FlowDetector"/>',
                "Late",
            )
        ]
    )
    late = registry.create("Late/Late", id="L1")
    report = engine.validate(model_with(late, FlowDetector(id="FD1")), schema_registry=registry)
    assert sorted(issue.affected_component_ids[0] for issue in report.standard) == ["FD1", "L1"]
    scoped = engine.validate_objects([late], schema_registry=registry)
    assert [issue.affected_component_ids for issue in scoped.standard.issues] == [["L1"]]


#: Every public validation entry point, with and without a registry.
ENTRY_POINTS = {
    "engine": lambda model, **kw: default_validator_factory().validate(model, **kw),
    "engine, scoped": lambda model, **kw: default_validator_factory().validate_objects(
        [model], **kw
    ),
    "module": validate,
    "module, scoped": lambda model, **kw: validate_objects([model], **kw),
}


@pytest.mark.parametrize("entry_point", ENTRY_POINTS)
def test_no_entry_point_claims_more_than_it_checked(entry_point):
    """R8: without a registry a profile model is refused; with one, the report says what it
    checked: an object validated on its own leaves the checks of the whole object graph
    unevaluated, and so does not pass."""
    check = ENTRY_POINTS[entry_point]
    registry = example_registry()
    model = model_with(registry.create("Example/FlowMeter", id="FM1"))
    with pytest.raises(ProfileInformationError, match="Validation without a schema registry"):
        check(model)
    bound = model_with()
    registry._bind(bound)
    with pytest.raises(ProfileInformationError, match="profile context"):
        check(bound)
    nozzle = Nozzle(id="N1")
    registry._bind(nozzle)  # as read from a document naming Example
    report = check(nozzle, schema_registry=registry)
    assert isinstance(report, ProfileValidationReport)
    assert report.profile == [] and report.unevaluated and not report.passed
    report = ENTRY_POINTS["module"](model_with(), schema_registry=registry)
    assert report.unevaluated == ()  # a whole model: everything checked


@pytest.mark.parametrize("scoped", [False, True], ids=["model", "objects"])
def test_unevaluated_constraints_alone_keep_a_report_from_passing(scoped):
    """With no standard rule and no profile issue, the checks of the object graph, which a
    nozzle validated on its own cannot have (its ConnectedInstrument), stand between the report
    and a pass."""
    engine, registry, nozzle = ValidationEngine([]), example_registry(), Nozzle(id="N1")
    registry._bind(nozzle)  # as read from a document naming Example
    if scoped:
        report = engine.validate_objects([nozzle], schema_registry=registry)
        assert report.standard.all_rules_checked and report.standard.issues == []
    else:
        report = engine.validate(nozzle, schema_registry=registry)
        assert report.standard == []
    assert report.profile == [] and len(report.unevaluated) == 1
    assert "the object graph of the whole model" in report.unevaluated[0]
    assert not report.passed
    assert dataclasses.replace(report, unevaluated=()).passed


def test_one_report_keeps_standard_profile_and_unevaluated_apart():
    gauges = SchemaRegistry(
        [
            tiny_profile(
                '<Enumeration name="Grade"><EnumerationLiteral name="A"/></Enumeration>'
                f'<ConcreteClass name="Gauge" superTypes="Plant/Instrumentation.FlowDetector">{data_property("Serial", lower=1)}'
                '<ReferenceProperty name="Spare" lower="0" upper="1" isOrdered="false" isUnique="false" '
                'oppositeLower="0"><ClassReference type="Plant/Instrumentation.FlowDetector"/></ReferenceProperty>'
                '<DataProperty name="Grade" lower="0" upper="1" isOrdered="false" isUnique="false">'
                '<DataTypeReference type="/Grade"/></DataProperty>'
                "</ConcreteClass>",
                "Gauges",
            )
        ]
    )
    gauge = gauges.profile_class("Gauges/Gauge")(id="G1")
    report = default_validator_factory().validate(model_with(gauge), schema_registry=gauges)
    assert isinstance(report, ProfileValidationReport)
    assert [issue.message for issue in report.profile] == [
        "Gauges/Gauge.Serial holds 0 value(s), at least 1 are required."
    ]
    assert report.unevaluated == ()  # the reference and its opposite multiplicity are checked
    assert not report.passed
    gauges.set(gauge, "Gauges/Serial", "S-1")
    report = default_validator_factory().validate(model_with(gauge), schema_registry=gauges)
    assert report.profile == [] and report.unevaluated == ()
    scoped = default_validator_factory().validate_objects([gauge], schema_registry=gauges)
    assert isinstance(scoped.standard, ScopedValidationResult)
    assert scoped.profile == [] and len(scoped.unevaluated) == 1  # its Spare, on its own


def test_a_standard_model_with_a_registry_passes_where_nothing_applies():
    model = model_with(FlowDetector(id="FD1"))
    report = ValidationEngine([]).validate(model, schema_registry=SchemaRegistry())
    assert report.passed and report.standard == [] == report.profile
