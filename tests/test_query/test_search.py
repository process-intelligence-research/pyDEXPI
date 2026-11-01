"""Tests for pydexpi.query.search (search_objects and QueryEngine.search_objects)."""

from __future__ import annotations

import pytest

from pydexpi.pydexpi_classes.plant.piping import (
    PipingNetworkSegment,
    PipingNetworkSystem,
)
from pydexpi.pydexpi_classes.plant.processEquipment import CentrifugalPump, Nozzle, Tank
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, MetaData, PlantModel
from pydexpi.query import QueryEngine, SearchMatch, SearchResultPage, search_objects

# ---------------------------------------------------------------------------
# Test 1 – Exact tag-name match
# ---------------------------------------------------------------------------


def test_exact_tag_match(simple_tagged_model):
    page = search_objects(simple_tagged_model, "TK-101")
    assert page.total >= 1
    labels = [m.label for m in page.results]
    assert "Tank (TK-101)" in labels


# ---------------------------------------------------------------------------
# Test 2 – Partial tag-name substring match
# ---------------------------------------------------------------------------


def test_partial_tag_substring(simple_tagged_model):
    page = search_objects(simple_tagged_model, "TK", scope="tags")
    assert page.total >= 1
    assert all("TK" in m.label.upper() for m in page.results)


# ---------------------------------------------------------------------------
# Test 3 – Case-insensitive search
# ---------------------------------------------------------------------------


def test_case_insensitive_tag(simple_tagged_model):
    lower_page = search_objects(simple_tagged_model, "tk-101")
    upper_page = search_objects(simple_tagged_model, "TK-101")
    assert lower_page.total == upper_page.total
    assert {m.object_id for m in lower_page.results} == {m.object_id for m in upper_page.results}


# ---------------------------------------------------------------------------
# Test 4 – Search by DEXPI type name
# ---------------------------------------------------------------------------


def test_search_by_type(simple_tagged_model):
    page = search_objects(simple_tagged_model, "CentrifugalPump", scope="types")
    assert page.total >= 1
    assert all(m.dexpi_type == "CentrifugalPump" for m in page.results)


def test_search_by_type_partial(simple_tagged_model):
    page = search_objects(simple_tagged_model, "Centrifugal", scope="types")
    assert page.total >= 1
    assert all("Centrifugal" in m.dexpi_type for m in page.results)


# ---------------------------------------------------------------------------
# Test 5 – Search by object ID substring
# ---------------------------------------------------------------------------


def test_search_by_id_substring(simple_tagged_model):
    engine = QueryEngine(simple_tagged_model)
    # Pick any object and extract a substring of its ID
    tank = engine.find_by_tag("TK-101")[0]
    id_fragment = tank.id[3:11]  # skip "id_" prefix, take 8 hex chars

    page = search_objects(simple_tagged_model, id_fragment, scope="ids")
    assert page.total >= 1
    found_ids = {m.object_id for m in page.results}
    assert tank.id in found_ids


# ---------------------------------------------------------------------------
# Test 6 – Objects without tag names found via type or ID match
# ---------------------------------------------------------------------------


def test_untagged_objects_found_by_type(simple_tagged_model):
    # BallValve has no tagName — it should appear in a type search
    page = search_objects(simple_tagged_model, "BallValve", scope="types")
    assert page.total >= 1
    assert all(m.tag_name is None for m in page.results)
    # label is the display name, never the raw (generated) object id
    assert all(m.label == "Ball Valve" for m in page.results)
    assert all(m.label != m.object_id for m in page.results)


def test_label_is_the_display_name(simple_tagged_model):
    page = search_objects(simple_tagged_model, "P-201", scope="tags")
    (match,) = page.results
    assert match.tag_name == "P-201"
    assert match.label == "Centrifugal Pump (P-201)"


def test_valve_found_by_its_piping_component_name(simple_tagged_model):
    """Tags come from get_tag, which covers piping components as well as tagged plant items."""
    engine = QueryEngine(simple_tagged_model)
    (valve,) = engine.find_all(type="BallValve")
    valve.pipingComponentName = "73KH12"
    engine.invalidate()

    page = engine.search_objects("73KH12", scope="tags")

    assert [m.object_id for m in page.results] == [valve.id]
    assert page.results[0].tag_name == "73KH12"
    assert page.results[0].label == "Ball Valve (73KH12)"


# ---------------------------------------------------------------------------
# Test 7 – Multiple objects sharing the same tag all returned
# ---------------------------------------------------------------------------


def test_duplicate_tags_all_returned(duplicate_tag_model):
    page = search_objects(duplicate_tag_model, "P-101")
    ids = {m.object_id for m in page.results}
    assert page.total == 2
    assert len(ids) == 2


# ---------------------------------------------------------------------------
# Test 8 – Pagination with limit and offset
# ---------------------------------------------------------------------------


def test_pagination_limit_and_offset(duplicate_tag_model):
    full_page = search_objects(duplicate_tag_model, "P-101", limit=None)
    assert full_page.total == 2

    page_a = search_objects(duplicate_tag_model, "P-101", limit=1, offset=0)
    page_b = search_objects(duplicate_tag_model, "P-101", limit=1, offset=1)

    assert len(page_a.results) == 1
    assert len(page_b.results) == 1
    assert page_a.results[0].object_id != page_b.results[0].object_id
    assert page_a.total == 2
    assert page_b.total == 2


def test_offset_beyond_total_returns_empty(simple_tagged_model):
    page = search_objects(simple_tagged_model, "TK-101", offset=9999)
    assert len(page.results) == 0
    assert page.total >= 1


# ---------------------------------------------------------------------------
# Test 9 – Empty / whitespace query raises ValueError
# ---------------------------------------------------------------------------


def test_empty_query_raises(simple_tagged_model):
    with pytest.raises(ValueError):
        search_objects(simple_tagged_model, "")


def test_whitespace_query_raises(simple_tagged_model):
    with pytest.raises(ValueError):
        search_objects(simple_tagged_model, "   ")


# ---------------------------------------------------------------------------
# Test 10 – No-match query returns empty SearchResultPage
# ---------------------------------------------------------------------------


def test_no_match_returns_empty(simple_tagged_model):
    page = search_objects(simple_tagged_model, "ZZZNOTEXIST_XYZ")
    assert page.total == 0
    assert page.results == []
    assert not page  # __bool__


# ---------------------------------------------------------------------------
# Test 11 – Graphics IDs populated when include_graphics=True
# ---------------------------------------------------------------------------


def test_include_graphics(model_with_diagram):
    page = search_objects(model_with_diagram, "P-301", include_graphics=True)
    assert page.total >= 1
    pump_match = next(m for m in page.results if m.tag_name == "P-301")
    assert len(pump_match.graphic_ids) >= 1


def test_no_graphics_when_flag_false(model_with_diagram):
    page = search_objects(model_with_diagram, "P-301", include_graphics=False)
    assert page.total >= 1
    for match in page.results:
        assert match.graphic_ids == []


# ---------------------------------------------------------------------------
# Test 12 – Deterministic ordering: exact > prefix > substring
# ---------------------------------------------------------------------------


def test_ordering_exact_before_prefix_before_substring():
    """Construct objects so that one has an exact match, one a prefix match,
    one a substring match, and verify score ordering."""
    exact = CentrifugalPump(tagName="PUMP")
    prefix = CentrifugalPump(tagName="PUMP-101")
    substr = Tank(tagName="FEEDPUMP")

    plant = PlantModel(
        taggedPlantItems=[exact, prefix, substr],
        metaData=MetaData(),
    )
    model = EngineeringModel(conceptualModel=plant)

    page = search_objects(model, "PUMP", scope="tags", limit=None)
    assert page.total == 3

    scores = [m.score for m in page.results]
    # Scores must be non-increasing (sorted descending)
    assert scores == sorted(scores, reverse=True)

    exact_match = next(m for m in page.results if m.tag_name == "PUMP")
    prefix_match = next(m for m in page.results if m.tag_name == "PUMP-101")
    substr_match = next(m for m in page.results if m.tag_name == "FEEDPUMP")

    assert exact_match.score > prefix_match.score > substr_match.score


# ---------------------------------------------------------------------------
# Test 13 – scope="tags" only searches tag field
# ---------------------------------------------------------------------------


def test_scope_tags_only(simple_tagged_model):
    # "CentrifugalPump" is a type name, not a tag; scope="tags" must return nothing
    page = search_objects(simple_tagged_model, "CentrifugalPump", scope="tags")
    assert page.total == 0


# ---------------------------------------------------------------------------
# Test 14 – scope="types" only searches type field
# ---------------------------------------------------------------------------


def test_scope_types_only(simple_tagged_model):
    # "TK-101" is a tag, not a type name; scope="types" must return nothing
    page = search_objects(simple_tagged_model, "TK-101", scope="types")
    assert page.total == 0


# ---------------------------------------------------------------------------
# Test 15 – scope="ids" only searches ID field
# ---------------------------------------------------------------------------


def test_scope_ids_only(simple_tagged_model):
    # "TK-101" is not in any UUID; scope="ids" must return nothing
    page = search_objects(simple_tagged_model, "TK-101", scope="ids")
    assert page.total == 0


# ---------------------------------------------------------------------------
# Test 16 – Unknown scope raises ValueError
# ---------------------------------------------------------------------------


def test_unknown_scope_raises(simple_tagged_model):
    with pytest.raises(ValueError, match="scope"):
        search_objects(simple_tagged_model, "TK-101", scope="foo")


# ---------------------------------------------------------------------------
# Test 17 – Standalone search_objects works without QueryEngine
# ---------------------------------------------------------------------------


def test_standalone_search_without_engine(simple_tagged_model):
    page = search_objects(simple_tagged_model, "TK-101")
    assert isinstance(page, SearchResultPage)
    assert page.total >= 1
    assert isinstance(page.results[0], SearchMatch)


# ---------------------------------------------------------------------------
# Test 18 – QueryEngine.search_objects reuses cached index
# ---------------------------------------------------------------------------


def test_engine_search_objects(simple_tagged_model):
    engine = QueryEngine(simple_tagged_model)
    page = engine.search_objects("P-201")
    assert isinstance(page, SearchResultPage)
    assert page.total >= 1
    assert any(m.tag_name == "P-201" for m in page.results)

    # Calling again should return identical results (cached index)
    page2 = engine.search_objects("P-201")
    assert page.total == page2.total
    assert [m.object_id for m in page.results] == [m.object_id for m in page2.results]


# ---------------------------------------------------------------------------
# Test 19 – Fuzzy match finds near-miss tag
# ---------------------------------------------------------------------------


def test_fuzzy_match_finds_near_miss(simple_tagged_model):
    # "TK101" lacks the dash but should fuzzy-match "TK-101"
    page = search_objects(simple_tagged_model, "TK101", fuzzy_threshold=0.6)
    assert page.total >= 1
    assert any(m.tag_name == "TK-101" for m in page.results)


# ---------------------------------------------------------------------------
# Test 20 – fuzzy_threshold=0.0 disables fuzzy matching
# ---------------------------------------------------------------------------


def test_fuzzy_disabled_misses_near_miss(simple_tagged_model):
    # "TK101" is not an exact/prefix/substring match for "TK-101"
    page = search_objects(simple_tagged_model, "TK101", scope="tags", fuzzy_threshold=0.0)
    assert not any(m.tag_name == "TK-101" for m in page.results)


# ---------------------------------------------------------------------------
# Additional – SearchResultPage convenience methods
# ---------------------------------------------------------------------------


def test_result_page_len_and_iter(simple_tagged_model):
    page = search_objects(simple_tagged_model, "TK-101")
    assert len(page) == len(list(page))
    assert len(page) >= 1


def test_result_page_bool_true(simple_tagged_model):
    page = search_objects(simple_tagged_model, "TK-101")
    assert bool(page) is True


def test_result_page_bool_false(simple_tagged_model):
    page = search_objects(simple_tagged_model, "NORESULT_XYZ99")
    assert bool(page) is False


# ---------------------------------------------------------------------------
# Additional – matched_field reflects the winning field
# ---------------------------------------------------------------------------


def test_matched_field_is_tag_for_tag_match(simple_tagged_model):
    page = search_objects(simple_tagged_model, "TK-101", scope="tags")
    assert page.total >= 1
    for match in page.results:
        assert match.matched_field == "tag_name"


def test_matched_field_is_type_for_type_scope(simple_tagged_model):
    page = search_objects(simple_tagged_model, "CentrifugalPump", scope="types")
    assert page.total >= 1
    for match in page.results:
        assert match.matched_field == "dexpi_type"


# ---------------------------------------------------------------------------
# Tag broadening — subTagName and segmentNumber
# ---------------------------------------------------------------------------


def _model_with_sub_tag():
    nozzle = Nozzle(subTagName="N-01")
    pump = CentrifugalPump(tagName="P-100", nozzles=[nozzle])
    plant = PlantModel(taggedPlantItems=[pump], metaData=MetaData())
    return EngineeringModel(conceptualModel=plant), nozzle


def _model_with_segment_number():
    segment = PipingNetworkSegment(segmentNumber="SEG-01")
    system = PipingNetworkSystem(segments=[segment])
    plant = PlantModel(pipingNetworkSystems=[system], metaData=MetaData())
    return EngineeringModel(conceptualModel=plant), segment


def test_sub_tag_name_found_by_search():
    model, nozzle = _model_with_sub_tag()
    page = search_objects(model, "N-01", scope="tags")
    assert page.total >= 1
    assert any(m.object_id == nozzle.id for m in page.results)


def test_sub_tag_name_found_by_find_by_tag():
    model, nozzle = _model_with_sub_tag()
    engine = QueryEngine(model)
    results = engine.find_by_tag("N-01")
    assert len(results) == 1
    assert results[0].id == nozzle.id


def test_segment_number_found_by_search():
    model, segment = _model_with_segment_number()
    page = search_objects(model, "SEG-01", scope="tags")
    assert page.total >= 1
    assert any(m.object_id == segment.id for m in page.results)


def test_segment_number_found_by_find_by_tag():
    model, segment = _model_with_segment_number()
    engine = QueryEngine(model)
    results = engine.find_by_tag("SEG-01")
    assert len(results) == 1
    assert results[0].id == segment.id
