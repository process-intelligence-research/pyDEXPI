"""The public API is what the ``__all__`` of its modules says (docs/mkdocs/public-api.md)."""

import importlib

import pytest


@pytest.mark.parametrize("module", ["pydexpi", "pydexpi.loaders", "pydexpi.exports"])
def test_every_public_name_exists(module: str) -> None:
    """A name a module declares public can be imported from it."""
    imported = importlib.import_module(module)
    assert imported.__all__
    assert [name for name in imported.__all__ if not hasattr(imported, name)] == []
