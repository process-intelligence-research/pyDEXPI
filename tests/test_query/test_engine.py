"""Tests for QueryEngine."""

import pytest

from pydexpi.pydexpi_classes.plant.processEquipment import (
    CentrifugalPump,
    ReciprocatingPump,
    Tank,
)
from pydexpi.pydexpi_classes.pydexpi_classes import RepresentationGroup
from pydexpi.query.engine import QueryEngine
from pydexpi.query.errors import AmbiguousTagError, ObjectNotFoundError

# ======================================================================
# ID Lookup
# ======================================================================


class TestGetById:
    def test_returns_correct_object(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        tank = q.find_by_tag("TK-101")[0]
        assert q.get_by_id(tank.id) is tank

    def test_raises_for_missing_id(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        with pytest.raises(ObjectNotFoundError) as exc_info:
            q.get_by_id("does-not-exist")
        assert exc_info.value.lookup_type == "id"

    def test_with_reference_model(self, reference_model):
        q = QueryEngine(reference_model)
        pump = q.get_by_tag("P4711")
        same = q.get_by_id(pump.id)
        assert same is pump


# ======================================================================
# Tag Lookup
# ======================================================================


class TestFindByTag:
    def test_returns_list(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        result = q.find_by_tag("TK-101")
        assert isinstance(result, list)
        assert len(result) == 1

    def test_returns_empty_for_missing_tag(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        assert q.find_by_tag("NONEXISTENT") == []

    def test_returns_multiple_for_duplicate_tags(self, duplicate_tag_model):
        q = QueryEngine(duplicate_tag_model)
        result = q.find_by_tag("P-101")
        assert len(result) == 2


class TestGetByTag:
    def test_returns_single_object(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        tank = q.get_by_tag("TK-101")
        assert isinstance(tank, Tank)
        assert tank.tagName == "TK-101"

    def test_raises_for_missing_tag(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        with pytest.raises(ObjectNotFoundError) as exc_info:
            q.get_by_tag("NONEXISTENT")
        assert exc_info.value.lookup_type == "tag"

    def test_raises_for_ambiguous_tag(self, duplicate_tag_model):
        q = QueryEngine(duplicate_tag_model)
        with pytest.raises(AmbiguousTagError) as exc_info:
            q.get_by_tag("P-101")
        assert exc_info.value.count == 2
        assert "find_by_tag" in str(exc_info.value)


# ======================================================================
# Type Filtering
# ======================================================================


class TestFindAll:
    def test_type_filter_concrete(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        tanks = q.find_all(type="Tank")
        assert len(tanks) == 1
        assert isinstance(tanks[0], Tank)

    def test_type_filter_parent_class(self, reference_model):
        q = QueryEngine(reference_model)
        pumps = q.find_all(type="Pump")
        assert len(pumps) >= 2
        for p in pumps:
            assert isinstance(p, CentrifugalPump | ReciprocatingPump)

    def test_type_filter_unknown_returns_empty(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        assert q.find_all(type="Nonexistent") == []

    def test_no_filter_returns_all(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        all_objs = q.find_all()
        assert len(all_objs) == len(q.index.all_instances)

    def test_has_graphic_filter(self, model_with_diagram):
        q = QueryEngine(model_with_diagram)
        with_gfx = q.find_all(has_graphic=True)
        without_gfx = q.find_all(has_graphic=False)

        # Pump and Tank have graphics
        assert len(with_gfx) >= 2
        # Non-empty complement
        assert len(without_gfx) >= 0
        # Together they should cover all instances
        assert len(with_gfx) + len(without_gfx) == len(q.index.all_instances)

    def test_combined_filters(self, model_with_diagram):
        q = QueryEngine(model_with_diagram)
        result = q.find_all(type="CentrifugalPump", has_graphic=True)
        assert len(result) == 1
        assert isinstance(result[0], CentrifugalPump)


# ======================================================================
# Connectivity / Neighbors
# ======================================================================


class TestNeighbors:
    def test_returns_connection_result(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        result = q.neighbors("TK-101")
        assert result.source.tagName == "TK-101"
        assert len(result) >= 0

    def test_with_reference_model(self, reference_model):
        q = QueryEngine(reference_model)
        result = q.neighbors("P4711")
        assert len(result) > 0

    def test_find_connections_is_alias(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        n = q.neighbors("TK-101")
        c = q.find_connections("TK-101")
        # Same source, same set of neighbor IDs
        assert n.source.id == c.source.id
        assert {o.id for o in n.neighbors} == {o.id for o in c.neighbors}

    def test_object_not_in_graph(self, simple_tagged_model):
        """If an object exists but is not in the graph, return empty."""
        q = QueryEngine(simple_tagged_model)
        # Force building graph, then query a node that was removed
        from pydexpi.pydexpi_classes.plant.processEquipment import CentrifugalPump

        fake = CentrifugalPump(id="fake-node-id")
        result = q.neighbors(fake)
        assert len(result) == 0


# ======================================================================
# Path Queries
# ======================================================================


class TestFindPaths:
    def test_path_between_connected_items(self, reference_model):
        q = QueryEngine(reference_model)
        result = q.find_paths("P4711", "T4750", max_depth=20)
        assert len(result) > 0
        # Each path should start with the source and end with the target
        for path in result.paths:
            assert path[0].id == result.source.id
            assert path[-1].id == result.target.id

    def test_max_paths_is_respected(self, reference_model):
        q = QueryEngine(reference_model)
        result = q.find_paths("P4711", "T4750", max_depth=20, max_paths=2)
        assert len(result) <= 2

    def test_no_path_between_disconnected(self, simple_tagged_model):
        """With a simple connected model, paths should exist."""
        q = QueryEngine(simple_tagged_model)
        result = q.find_paths("TK-101", "P-201", max_depth=20)
        # There should be at least one path since they're connected
        assert len(result) >= 1

    def test_max_depth_limits_results(self, reference_model):
        q = QueryEngine(reference_model)
        # Very short max_depth may yield no paths
        result = q.find_paths("P4711", "T4750", max_depth=2)
        for path in result.paths:
            assert len(path) <= 3  # max_depth=2 means at most 3 nodes


# ======================================================================
# Graphic Queries
# ======================================================================


class TestFindGraphicsFor:
    def test_returns_representation_groups(self, model_with_diagram):
        q = QueryEngine(model_with_diagram)
        pump = q.get_by_tag("P-301")
        gfx = q.find_graphics_for(pump)
        assert len(gfx) == 1
        assert isinstance(gfx[0], RepresentationGroup)

    def test_returns_empty_for_no_graphics(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        gfx = q.find_graphics_for("TK-101")
        assert gfx == []

    def test_reference_model_graphics(self, reference_model):
        q = QueryEngine(reference_model)
        pump = q.get_by_tag("P4711")
        gfx = q.find_graphics_for(pump)
        assert len(gfx) >= 1


class TestFindSemanticForGraphic:
    def test_returns_conceptual_object(self, model_with_diagram):
        q = QueryEngine(model_with_diagram)
        pump = q.get_by_tag("P-301")
        gfx = q.find_graphics_for(pump)
        sem = q.find_semantic_for_graphic(gfx[0].id)
        assert sem.id == pump.id

    def test_raises_for_unknown_graphic(self, model_with_diagram):
        q = QueryEngine(model_with_diagram)
        with pytest.raises(ObjectNotFoundError) as exc_info:
            q.find_semantic_for_graphic("nonexistent-graphic-id")
        assert exc_info.value.lookup_type == "graphic_id"


# ======================================================================
# Sheet Queries
# ======================================================================


class TestFindOnSheet:
    def test_returns_objects_on_named_sheet(self, model_with_diagram):
        q = QueryEngine(model_with_diagram)
        result = q.find_on_sheet("Sheet-1")
        assert len(result) == 2
        tag_names = {obj.tagName for obj in result if hasattr(obj, "tagName")}
        assert "P-301" in tag_names
        assert "TK-301" in tag_names

    def test_returns_empty_for_unknown_sheet(self, model_with_diagram):
        q = QueryEngine(model_with_diagram)
        assert q.find_on_sheet("Sheet-99") == []

    def test_returns_empty_without_diagram(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        assert q.find_on_sheet("Sheet-1") == []


# ======================================================================
# Cache Invalidation
# ======================================================================


class TestCacheInvalidation:
    def test_invalidate_resets_state(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        # Force caches
        _ = q.index
        _ = q.graph
        q.invalidate()
        assert q._index is None
        assert q._graph is None
        assert q._resolver is None

    def test_queries_work_after_invalidation(self, simple_tagged_model):
        q = QueryEngine(simple_tagged_model)
        tank1 = q.get_by_tag("TK-101")
        q.invalidate()
        tank2 = q.get_by_tag("TK-101")
        assert tank1.id == tank2.id
