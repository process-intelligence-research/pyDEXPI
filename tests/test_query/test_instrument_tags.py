"""Instrument numbers remain shared; printed tags and explicit types disambiguate."""

import pytest

from pydexpi.pydexpi_classes import (
    EngineeringModel,
    InstrumentationLoopFunction,
    PlantModel,
    ProcessInstrumentationFunction,
    Tank,
)
from pydexpi.query import QueryEngine
from pydexpi.query.errors import AmbiguousTagError, ObjectNotFoundError
from pydexpi.toolkits.display_name import get_tag


def _instrument(number="7", category="P", functions="I"):
    return ProcessInstrumentationFunction(
        processInstrumentationFunctionNumber=number,
        processInstrumentationFunctionCategory=category,
        processInstrumentationFunctions=functions,
    )


def _query(*instruments, items=()):
    loop = InstrumentationLoopFunction(
        instrumentationLoopFunctionNumber="7", processInstrumentationFunctions=list(instruments)
    )
    model = EngineeringModel(
        conceptualModel=PlantModel(
            processInstrumentationFunctions=list(instruments),
            instrumentationLoopFunctions=[loop],
            taggedPlantItems=list(items),
        )
    )
    return QueryEngine(model), loop


def test_number_is_unchanged_and_type_selects_loop_or_instrument():
    instrument = _instrument()
    query, loop = _query(instrument)
    assert get_tag(instrument) == get_tag(loop) == "7"
    assert {id(obj) for obj in query.find_by_tag("7")} == {id(loop), id(instrument)}
    with pytest.raises(AmbiguousTagError, match="found 2"):
        query.get_by_tag("7")
    assert query.get_by_tag("7", type="InstrumentationLoopFunction") is loop
    assert query.get_by_tag("7", type="ProcessInstrumentationFunction") is instrument
    assert query.get_by_tag("PI-7") is instrument
    assert query.resolver.resolve_one("PI-7") is instrument
    assert query.describe("PI-7").tag_name == "7"


def test_two_members_need_printed_tags_even_with_type_filter():
    indicator, transmitter = _instrument(), _instrument(functions="T")
    query, _ = _query(indicator, transmitter)
    assert query.find_by_tag("7", type="ProcessInstrumentationFunction") == [indicator, transmitter]
    with pytest.raises(AmbiguousTagError, match="found 2"):
        query.get_by_tag("7", type="ProcessInstrumentationFunction")
    assert query.get_by_tag("PI-7") is indicator
    assert query.get_by_tag("PT-7") is transmitter


def test_duplicate_printed_tags_and_cross_class_collisions_are_not_preferred():
    first, second = _instrument(), _instrument()
    tank = Tank(tagName="PI-7", id="PI-7")
    query, _ = _query(first, second, items=[tank])
    with pytest.raises(AmbiguousTagError, match="found 3"):
        query.get_by_tag("PI-7")
    with pytest.raises(AmbiguousTagError, match="found 2"):
        query.get_by_tag("PI-7", type="ProcessInstrumentationFunction")
    assert query.get_by_tag("PI-7", type="Tank") is tank
    # Resolver retains ID precedence over tag aliases.
    assert query.resolver.resolve_one("PI-7") is tank
    query, _ = _query(first, second)
    assert [id(obj) for obj in query.resolver.resolve_many("PI-7")] == [id(first), id(second)]
    with pytest.raises(AmbiguousTagError, match="found 2"):
        query.resolver.resolve_one("PI-7")


@pytest.mark.parametrize("type_name", ["Tank", "missing", "processinstrumentationfunction"])
def test_unmatched_type_returns_empty_or_not_found(type_name):
    query, _ = _query(_instrument())
    assert query.find_by_tag("7", type=type_name) == []
    with pytest.raises(ObjectNotFoundError):
        query.get_by_tag("7", type=type_name)


@pytest.mark.parametrize(
    ("number", "category", "functions", "key"),
    [("7", None, None, "7"), (None, "P", "I", "PI"), (None, None, None, None)],
)
def test_missing_parts_never_duplicate_an_index_entry(number, category, functions, key):
    instrument = _instrument(number, category, functions)
    query, _ = _query(instrument)
    if key is not None:
        assert query.find_by_tag(key, type="ProcessInstrumentationFunction") == [instrument]
    else:
        assert all(instrument is not obj for group in query.index.by_tag.values() for obj in group)


def test_parent_type_and_cache_invalidation():
    instrument = _instrument()
    query, _ = _query(instrument)
    assert query.get_by_tag("PI-7", type="ConceptualObject") is instrument
    instrument.processInstrumentationFunctions = "T"
    query.invalidate()
    assert query.find_by_tag("PI-7") == []
    assert query.get_by_tag("PT-7") is instrument
    assert query.get_by_tag("7", type="ProcessInstrumentationFunction") is instrument


def test_reference_pid_number_and_printed_tag(reference_query):
    matches = reference_query.find_by_tag("4712.01")
    assert len(matches) == 2
    instrument = reference_query.get_by_tag("4712.01", type="ProcessInstrumentationFunction")
    assert reference_query.get_by_tag("PI-4712.01") is instrument
    assert reference_query.get_by_tag("4712.01", type="InstrumentationLoopFunction") in matches
