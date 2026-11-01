"""Tests for query error classes."""

from pydexpi.query.errors import AmbiguousTagError, ObjectNotFoundError, QueryError


class TestQueryError:
    def test_base_class(self):
        err = QueryError("something went wrong")
        assert str(err) == "something went wrong"
        assert isinstance(err, Exception)


class TestObjectNotFoundError:
    def test_message_includes_identifier(self):
        err = ObjectNotFoundError("xyz-123", lookup_type="id")
        assert "xyz-123" in str(err)
        assert "id" in str(err)
        assert err.identifier == "xyz-123"
        assert err.lookup_type == "id"

    def test_is_query_error(self):
        assert issubclass(ObjectNotFoundError, QueryError)


class TestAmbiguousTagError:
    def test_message_includes_tag_and_count(self):
        err = AmbiguousTagError("P-101", count=3)
        assert "P-101" in str(err)
        assert "3" in str(err)
        assert err.tag == "P-101"
        assert err.count == 3

    def test_is_query_error(self):
        assert issubclass(AmbiguousTagError, QueryError)
