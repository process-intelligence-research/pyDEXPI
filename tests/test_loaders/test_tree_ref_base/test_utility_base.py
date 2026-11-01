"""Tests for pydexpi.loaders.tree_ref_base.utility_base."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest

from pydexpi.loaders.error_registry import ErrorRegistryEntry
from pydexpi.loaders.tree_ref_base.utility_base import AbstractTreeReferenceSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel


@dataclass
class DummySerializationElement:
    """Simple serializer element that records its payload."""

    payload: str = "<dummy />"

    def export_to_string(self) -> str:
        return self.payload


@dataclass
class DummyDeserializationElement:
    """Simple deserialization element that returns fixed payloads."""

    data: str

    @classmethod
    def load_from_string(cls, data: str) -> DummyDeserializationElement:
        return cls(data=data)


@dataclass
class DummyModel:
    """Small object used by the serializer wrapper tests."""

    id: str = "model-1"


class DummyTreeRefSerializer(
    AbstractTreeReferenceSerializer[DummyDeserializationElement, DummySerializationElement]
):
    """Concrete serializer used for testing the abstract utility base."""

    @property
    def file_extension(self) -> str:
        return ".dummy"

    def get_loader_element_type(self) -> type[DummyDeserializationElement]:
        return DummyDeserializationElement

    def serializer_element_factory(self) -> DummySerializationElement:
        return DummySerializationElement()


def test_with_file_extension_and_validation() -> None:
    """File extension helper should append only when needed."""

    serializer = DummyTreeRefSerializer()

    assert serializer.with_file_extension("model") == "model.dummy"
    assert serializer.with_file_extension("model.DUMMY") == "model.DUMMY"

    class BadSerializer(DummyTreeRefSerializer):
        @property
        def file_extension(self) -> str:
            return "dummy"

    with pytest.raises(ValueError, match=r"must start with '\.'"):
        BadSerializer().with_file_extension("model")


def test_serialization_wrappers_and_error_passthrough(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Exercise save/load/import/export wrappers without touching real loaders."""

    serializer = DummyTreeRefSerializer()
    model = DummyModel()

    monkeypatch.setattr(
        serializer.serializer, "serialize", lambda obj: DummySerializationElement("<x/>")
    )
    # Every document entry point hands the loader the serializer's `prepare_document` hook.
    monkeypatch.setattr(
        serializer.loader, "load", lambda element, prepare=None: EngineeringModel(id="loaded-1")
    )

    assert serializer.export_to_string(model) == "<x/>"
    assert serializer.export_to_bytes(model) == b"<x/>"

    out_stream = BytesIO()
    serializer.export_to_stream(model, out_stream)
    assert out_stream.getvalue() == b"<x/>"

    serializer.save(model, tmp_path, "saved")
    assert (tmp_path / "saved.dummy").read_text(encoding="utf-8") == "<x/>"

    assert serializer.load_from_string("<dummy/>").id == "loaded-1"
    assert serializer.load_from_bytes(b"<dummy/>").id == "loaded-1"

    in_stream = BytesIO(b"<dummy/>")
    assert serializer.load_from_stream(in_stream).id == "loaded-1"

    monkeypatch.setattr(
        serializer.loader.error_registry, "get_errors", lambda: [ErrorRegistryEntry("x", "error")]
    )
    assert serializer.get_loading_errors()[0].message == "x"


def test_load_uses_loader_element_type(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Load should use the declared loader element type and return loader output."""

    serializer = DummyTreeRefSerializer()
    recorded: dict[str, Any] = {}

    def fake_load(element: DummyDeserializationElement, prepare=None) -> EngineeringModel:
        recorded["element"] = element
        recorded["prepare"] = prepare
        return EngineeringModel(id="loaded-2")

    monkeypatch.setattr(serializer.loader, "load", fake_load)
    (tmp_path / "input.dummy").write_text("<dummy/>", encoding="utf-8")

    result = serializer.load(tmp_path, "input")

    assert isinstance(result, EngineeringModel)
    assert result.id == "loaded-2"
    assert isinstance(recorded["element"], DummyDeserializationElement)
    assert recorded["element"].data == "<dummy/>"
    # The document passes through the serializer's hook, which a format overrides to adapt it.
    assert recorded["prepare"] == serializer.prepare_document


def test_save_writes_the_serialized_string_verbatim(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``save`` must not translate line endings.

    Text mode defaults to ``newline=None``, which rewrites every line feed to
    ``os.linesep``, so on Windows the file on disk differed from what
    ``export_to_bytes`` returned for the same model. Asserted on the raw bytes:
    ``read_text`` undoes the translation on the way back in and would pass either
    way.

    Only fails where ``os.linesep`` is not a line feed, which the Windows leg of
    the CI matrix covers. ``test_load_does_not_translate_line_endings`` below is
    the platform-independent half.
    """
    serializer = DummyTreeRefSerializer()
    model = DummyModel()
    payload = "<a>\n  <b />\n</a>\n"
    monkeypatch.setattr(
        serializer.serializer, "serialize", lambda obj: DummySerializationElement(payload)
    )

    serializer.save(model, tmp_path, "verbatim")

    written = (tmp_path / "verbatim.dummy").read_bytes()
    assert written == payload.encode("utf-8")
    assert written == serializer.export_to_bytes(model)


def test_load_does_not_translate_line_endings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``load`` hands the deserialization element the file's bytes, CRLF included.

    The mirror of the ``save`` guarantee. Without ``newline=""`` the read applies
    universal-newline translation, so ``load(dir, name)`` and
    ``load_from_bytes(path.read_bytes())`` feed two different strings to the same
    parser for one file.

    The source file is written in binary mode, so the CRLF document exists on
    every platform and this assertion fails everywhere before the fix.
    """
    serializer = DummyTreeRefSerializer()
    recorded: dict[str, Any] = {}

    def fake_load(element: DummyDeserializationElement, prepare=None) -> EngineeringModel:
        recorded["data"] = element.data
        return EngineeringModel(id="loaded-3")

    monkeypatch.setattr(serializer.loader, "load", fake_load)
    raw = b"<a>\r\n  <b />\r\n</a>\r\n"
    (tmp_path / "crlf.dummy").write_bytes(raw)

    serializer.load(tmp_path, "crlf")

    assert recorded["data"] == raw.decode("utf-8")
