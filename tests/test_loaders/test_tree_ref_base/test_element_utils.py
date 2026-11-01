"""Tests for pydexpi.loaders.tree_ref_base.element_utils."""

from pydexpi.loaders.tree_ref_base.element_utils import call_on_list_or_object_or_none


def test_call_on_list_or_object_or_none() -> None:
    """Cover the shared traversal helper for None, single objects, and lists."""

    assert call_on_list_or_object_or_none(lambda x: x + 1, None) is None
    assert call_on_list_or_object_or_none(lambda x: x + 1, 2) == 3
    assert call_on_list_or_object_or_none(lambda x: x + 1, [3, 1, 2]) == [4, 2, 3]
    assert call_on_list_or_object_or_none(
        lambda x: x + 1, [3, 1, 2], sort_list=True, sorting_key=lambda value: value
    ) == [2, 3, 4]
