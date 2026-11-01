"""Tests for Resolver."""

import pytest

from pydexpi.pydexpi_classes.plant.processEquipment import CentrifugalPump
from pydexpi.query.errors import AmbiguousTagError, ObjectNotFoundError
from pydexpi.query.index import ModelIndex
from pydexpi.query.resolver import Resolver


class TestResolver:
    def test_resolve_one_by_instance(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        resolver = Resolver(idx)
        pump = next(o for o in idx.all_instances if isinstance(o, CentrifugalPump))
        assert resolver.resolve_one(pump) is pump

    def test_resolve_one_by_id(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        resolver = Resolver(idx)
        pump = next(o for o in idx.all_instances if isinstance(o, CentrifugalPump))
        assert resolver.resolve_one(pump.id) is pump

    def test_resolve_one_by_tag(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        resolver = Resolver(idx)
        result = resolver.resolve_one("TK-101")
        assert result.tagName == "TK-101"

    def test_resolve_one_prefers_id_over_tag(self, simple_tagged_model):
        """If a string matches an ID, that takes precedence over tag lookup."""
        idx = ModelIndex(simple_tagged_model)
        resolver = Resolver(idx)
        pump = next(o for o in idx.all_instances if isinstance(o, CentrifugalPump))
        result = resolver.resolve_one(pump.id)
        assert result is pump

    def test_resolve_one_ambiguous_tag_raises(self, duplicate_tag_model):
        idx = ModelIndex(duplicate_tag_model)
        resolver = Resolver(idx)
        with pytest.raises(AmbiguousTagError) as exc_info:
            resolver.resolve_one("P-101")
        assert exc_info.value.count == 2

    def test_resolve_one_missing_raises(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        resolver = Resolver(idx)
        with pytest.raises(ObjectNotFoundError):
            resolver.resolve_one("nonexistent-id-xyz")

    def test_resolve_many_by_instance(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        resolver = Resolver(idx)
        pump = next(o for o in idx.all_instances if isinstance(o, CentrifugalPump))
        assert resolver.resolve_many(pump) == [pump]

    def test_resolve_many_by_tag(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        resolver = Resolver(idx)
        results = resolver.resolve_many("TK-101")
        assert len(results) == 1

    def test_resolve_many_ambiguous_tag_returns_all(self, duplicate_tag_model):
        idx = ModelIndex(duplicate_tag_model)
        resolver = Resolver(idx)
        results = resolver.resolve_many("P-101")
        assert len(results) == 2

    def test_resolve_many_missing_returns_empty(self, simple_tagged_model):
        idx = ModelIndex(simple_tagged_model)
        resolver = Resolver(idx)
        assert resolver.resolve_many("nonexistent") == []
