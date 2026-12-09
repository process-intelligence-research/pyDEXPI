"""pydexpi_instrument_in_at_most_one_loop: an instrument is in at most one loop, once.

DEXPI 2.0.1 gives ``InstrumentationLoopFunction.ProcessInstrumentationFunctions`` an opposite
multiplicity of 0..1. Memberships are counted, by identity, so one loop
listing an instrument twice is reported as two loops holding it are.
"""

import re
import warnings

from pydexpi.loaders.public import load_xml_file
from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes.pydexpi_classes import (
    InstrumentationLoopFunction,
    PlantModel,
    ProcessInstrumentationFunction,
    PyDexpiBaseModel,
)
from pydexpi.validation.default_validator import validate, validate_objects
from pydexpi.validation.engine import LevelOfRecommendation, RuleScope
from pydexpi.validation.rules.instrument_in_at_most_one_loop import InstrumentInAtMostOneLoop
from tests.conftest import DATA_DIR

RULE = InstrumentInAtMostOneLoop()
#: Every PlantModel of the corpus that has loops: the 35 training cases and both reference P&IDs.
CORPUS = [
    *sorted((DATA_DIR / "dexpi_training_test_cases").glob("*.xml")),
    DATA_DIR / "reference_pid.xml",
    DATA_DIR / "dexpi_2_0_1" / "reference_pid.xml",
]


def _loops(model):
    return model.conceptualModel.instrumentationLoopFunctions


def _rule_issues(model):
    return [issue for issue in validate(model) if issue.applied_rule_id == RULE.id]


def test_it_is_a_mandatory_model_scoped_rule_on_the_plant_model():
    """MANDATORY: the 0..1 is DEXPI's, in the published 2.0.1 model. MODEL although every loop
    is the PlantModel's own child: the edit that breaks it changes a loop, never the PlantModel."""
    assert RULE.level_of_recommendation is LevelOfRecommendation.MANDATORY
    assert RULE.scope is RuleScope.MODEL
    assert RULE.applies_to is PlantModel


def _classes_named_in(annotation) -> list[type]:
    """The generated classes an annotation names, read from its text: a few are forward refs."""
    text = getattr(annotation, "__forward_arg__", None) or str(annotation)
    named = (getattr(pydexpi_classes, name, None) for name in re.findall(r"\w+", text))
    return [cls for cls in named if isinstance(cls, type)]


def test_loops_are_composed_nowhere_but_in_the_plant_model():
    """Why reading ``PlantModel.instrumentationLoopFunctions`` sees every loop: no other
    composition field of any generated class can hold one, base classes included. A class set
    that adds a second container fails here."""
    containers = {
        (cls.__name__, name)
        for cls in vars(pydexpi_classes).values()
        if isinstance(cls, type) and issubclass(cls, PyDexpiBaseModel)
        for name, field in cls.model_fields.items()
        if (field.json_schema_extra or {}).get("attribute_category") == "composition"
        and any(
            issubclass(InstrumentationLoopFunction, named)
            for named in _classes_named_in(field.annotation)
        )
    }

    assert containers == {("PlantModel", "instrumentationLoopFunctions")}


def test_the_reference_model_is_clean(loaded_example_dexpi):
    assert RULE.validate(loaded_example_dexpi.conceptualModel) == []


def test_an_instrument_in_two_loops_is_one_issue_naming_it_and_both(loaded_example_dexpi):
    """The issue's reproduction: the second loop gains the first loop's instrument."""
    first, second = _loops(loaded_example_dexpi)[:2]
    (instrument,) = first.processInstrumentationFunctions
    second.processInstrumentationFunctions.append(instrument)

    (issue,) = _rule_issues(loaded_example_dexpi)

    assert issue.level_of_recommendation is LevelOfRecommendation.MANDATORY
    assert issue.affected_component_ids == [instrument.id, first.id, second.id]
    # Named by display name; the ids are in affected_component_ids.
    assert issue.short_description == (
        "Process Instrumentation Function (4712.01) is a member of 2 instrumentation loops"
    )
    assert (
        "is held twice: once by Instrumentation Loop Function (4712.01), "
        "once by Instrumentation Loop Function (4712.02)."
    ) in issue.long_description
    assert first.id not in issue.long_description
    # The remedy it gives.
    assert "Keep it in the one loop it belongs to" in issue.long_description


def test_an_instrument_listed_twice_by_one_loop_is_one_issue(loaded_example_dexpi):
    """``[PIF1, PIF1]``: one loop, but two memberships -- the duplicate a loop's own member list
    can carry."""
    loop = _loops(loaded_example_dexpi)[0]
    (instrument,) = loop.processInstrumentationFunctions
    loop.processInstrumentationFunctions.append(instrument)

    (issue,) = _rule_issues(loaded_example_dexpi)

    assert issue.affected_component_ids == [instrument.id, loop.id]
    assert issue.short_description == (
        "Process Instrumentation Function (4712.01) is listed twice by "
        "Instrumentation Loop Function (4712.01)"
    )


def test_an_instrument_held_three_times_is_still_one_issue(loaded_example_dexpi):
    first, second = _loops(loaded_example_dexpi)[:2]
    (instrument,) = first.processInstrumentationFunctions
    first.processInstrumentationFunctions.append(instrument)
    second.processInstrumentationFunctions.insert(0, instrument)

    (issue,) = _rule_issues(loaded_example_dexpi)

    assert issue.affected_component_ids == [instrument.id, first.id, second.id]
    assert "is held 3 times: twice by Instrumentation Loop Function (4712.01), once by" in (
        issue.long_description
    )


def test_each_instrument_held_twice_is_its_own_issue(loaded_example_dexpi):
    loops = _loops(loaded_example_dexpi)
    for giver, taker in ((loops[0], loops[1]), (loops[2], loops[3])):
        taker.processInstrumentationFunctions.extend(giver.processInstrumentationFunctions)

    issues = _rule_issues(loaded_example_dexpi)

    assert [issue.affected_component_ids[0] for issue in issues] == [
        loops[0].processInstrumentationFunctions[0].id,
        loops[2].processInstrumentationFunctions[0].id,
    ]


def test_a_loop_composed_twice_is_not_a_loop_listing_its_members_twice(loaded_example_dexpi):
    """One defect, one issue: the duplicated loop is ``pydexpi_model_composition_tree_unique``'s.
    Each loop is read once, so its one member is not reported as listed twice."""
    loops = _loops(loaded_example_dexpi)
    loops.append(loops[0])

    issues = validate(loaded_example_dexpi)

    assert RULE.validate(loaded_example_dexpi.conceptualModel) == []
    assert [issue.applied_rule_id for issue in issues] == ["pydexpi_model_composition_tree_unique"]


def test_a_loop_composed_twice_still_counts_an_instrument_another_loop_holds(
    loaded_example_dexpi,
):
    first, second = _loops(loaded_example_dexpi)[:2]
    (instrument,) = first.processInstrumentationFunctions
    second.processInstrumentationFunctions.append(instrument)
    _loops(loaded_example_dexpi).append(first)

    (issue,) = RULE.validate(loaded_example_dexpi.conceptualModel)

    assert issue.affected_component_ids == [instrument.id, first.id, second.id]
    assert "is held twice: once by" in issue.long_description


def test_an_instrument_is_counted_by_identity(loaded_example_dexpi):
    """Two distinct objects with equal fields are two instruments, not one held twice."""
    first, second = _loops(loaded_example_dexpi)[:2]
    (instrument,) = first.processInstrumentationFunctions
    twin = ProcessInstrumentationFunction(id=instrument.id)
    second.processInstrumentationFunctions.append(twin)

    assert RULE.validate(loaded_example_dexpi.conceptualModel) == []


def test_a_scoped_run_names_it_unchecked(loaded_example_dexpi):
    """Handed the loop an edit changed, a scoped run cannot count the other loops' members."""
    first, second = _loops(loaded_example_dexpi)[:2]
    second.processInstrumentationFunctions.extend(first.processInstrumentationFunctions)

    result = validate_objects([first, second])

    assert result.issues == []
    assert RULE.id in {rule.id for rule in result.unchecked_mandatory_rules}


def test_the_corpus_is_clean():
    """Not one of the corpus's 39 loop members is in two loops, or listed twice by one.

    The members are counted too, so a loader that stopped reading loops, or their members,
    cannot pass for a clean corpus.
    """
    members = {}
    for path in CORPUS:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = load_xml_file(path)
        name = f"{path.parent.name}/{path.stem}"
        assert RULE.validate(model.conceptualModel) == [], name
        members[name] = sum(len(loop.processInstrumentationFunctions) for loop in _loops(model))

    assert sum(members.values()) == 39, members
    assert members["data/reference_pid"] == members["dexpi_2_0_1/reference_pid"] == 4


def test_two_loops_reading_alike_are_told_apart():
    """Two unnumbered loops holding one instrument read alike; each is named with its id
    (#66)."""
    instrument = ProcessInstrumentationFunction()
    first = InstrumentationLoopFunction(processInstrumentationFunctions=[instrument])
    second = InstrumentationLoopFunction(processInstrumentationFunctions=[instrument])
    plant = PlantModel(instrumentationLoopFunctions=[first, second])

    (issue,) = RULE.validate(plant)

    assert (
        f"once by Instrumentation Loop Function {first.id}, "
        f"once by Instrumentation Loop Function {second.id}."
    ) in issue.long_description
