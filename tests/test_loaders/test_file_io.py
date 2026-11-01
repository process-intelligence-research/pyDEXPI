"""File IO fidelity: what ``save`` writes is what ``export_to_bytes`` returns.

The two methods differ only in destination, so the same model must produce the
same document through either. Nothing used to assert that, and it was
not true: ``AbstractTreeReferenceSerializer.save`` opened the file in text mode
without a ``newline`` argument, so Python translated every line feed to
``os.linesep``. On Windows the reference P&ID landed on disk 32 091 bytes larger
than the string the serializer had produced -- not data loss, since the XML
parser normalises line endings on the way back in, but enough to break every
checksum, content-addressed cache and golden-file comparison built on ``save``.

Both serializers are covered because ``save`` lives on the shared base class.

**Two of these tests can only fail on a CRLF platform.** On Linux, where
``os.linesep`` already is a line feed, text mode translates nothing and they pass
with or without the fix. That is a property of the defect, not a gap in the
tests: the ``windows-latest`` leg of the matrix in ``.github/workflows/main.yml``
is what gives them teeth, and it runs only when CI is triggered by hand. The base
class's line-ending behaviour is additionally pinned platform-independently in
``test_tree_ref_base/test_utility_base.py``, which does run on every change.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel

#: The writable serializers, both of which inherit ``save``/``load`` from
#: ``AbstractTreeReferenceSerializer``. ``ProteusSerializer`` is absent because
#: its export path raises ``NotImplementedError``.
SERIALIZERS = [
    pytest.param(DexpiXmlSerializer, id="xml"),
    pytest.param(JsonSerializer, id="json"),
]


def saved_bytes(serializer_cls: type, model: EngineeringModel, tmp_path: Path, stem: str) -> bytes:
    """Save *model* under *stem* and return the resulting file's raw bytes.

    A fresh serializer instance per call, matching the rest of the loader tests,
    so no object or error registry is shared between two halves of a round-trip.
    """
    serializer = serializer_cls()
    serializer.save(model, tmp_path, stem)
    return (tmp_path / serializer.with_file_extension(stem)).read_bytes()


@pytest.mark.parametrize("serializer_cls", SERIALIZERS)
def test_save_writes_exactly_what_export_to_bytes_returns(
    loaded_example_dexpi: EngineeringModel, serializer_cls: type, tmp_path: Path
):
    """``save`` and ``export_to_bytes`` produce the same document.

    The invariant that nothing checked, and the reason the defect went unnoticed:
    every other test either compared the loaded model or read the file back
    through text mode, which undoes the translation on the way in.
    """
    on_disk = saved_bytes(serializer_cls, loaded_example_dexpi, tmp_path, "out")
    in_memory = serializer_cls().export_to_bytes(loaded_example_dexpi)

    assert on_disk == in_memory, (
        f"{serializer_cls.__name__}: file on disk is {len(on_disk)} bytes but "
        f"export_to_bytes returned {len(in_memory)}"
    )


@pytest.mark.parametrize("serializer_cls", SERIALIZERS)
def test_saved_file_contains_no_carriage_returns(
    loaded_example_dexpi: EngineeringModel, serializer_cls: type, tmp_path: Path
):
    """Saved output is platform-independent.

    Neither serializer emits a carriage return, so any that reaches the file was
    introduced by the write. Stated separately from the comparison above because
    it is the property downstream consumers actually depend on: the same model
    saved on Windows and on Linux must give the same file.
    """
    on_disk = saved_bytes(serializer_cls, loaded_example_dexpi, tmp_path, "out")
    stray = on_disk.count(b"\r")

    assert stray == 0, f"{serializer_cls.__name__}: {stray} carriage returns in the saved file"


@pytest.mark.parametrize("serializer_cls", SERIALIZERS)
def test_file_roundtrip_is_byte_stable(
    loaded_example_dexpi: EngineeringModel, serializer_cls: type, tmp_path: Path
):
    """``save`` -> ``load`` -> ``save`` reproduces the first file exactly.

    The composed invariant, and the one assertion here that bites on every
    platform: it fails if either side of the file IO perturbs the document. The
    reload is id-stable because the first save writes an id for every object, so
    the second load reads ids rather than minting them -- which is what keeps
    this test clear of the ids a load mints.
    """
    first = saved_bytes(serializer_cls, loaded_example_dexpi, tmp_path, "first")
    reloaded = serializer_cls().load(tmp_path, "first")
    second = saved_bytes(serializer_cls, reloaded, tmp_path, "second")

    assert first == second, (
        f"{serializer_cls.__name__}: re-saving a reloaded model changed the document "
        f"({len(first)} vs {len(second)} bytes)"
    )


@pytest.mark.parametrize("serializer_cls", SERIALIZERS)
def test_load_is_unaffected_by_crlf_on_disk(
    loaded_example_dexpi: EngineeringModel, serializer_cls: type, tmp_path: Path
):
    """A CRLF document loads to the same model as its LF twin.

    ``load`` stopped translating line endings alongside ``save``, so that it and
    ``load_from_bytes(path.read_bytes())`` hand the parser the same string. This
    pins that the change is safe for real documents: XML normalises CRLF per
    spec, and JSON only ever carries a line ending as pretty-printing whitespace
    because it escapes newlines inside string values.

    Written in binary mode so the CRLF document exists on Linux too -- unlike the
    save-side assertions, this one is exercised on every platform.
    """
    serializer = serializer_cls()
    lf_bytes = saved_bytes(serializer_cls, loaded_example_dexpi, tmp_path, "lf")

    crlf_stem = "crlf"
    crlf_path = tmp_path / serializer.with_file_extension(crlf_stem)
    crlf_path.write_bytes(lf_bytes.replace(b"\n", b"\r\n"))

    from_crlf = serializer_cls().load(tmp_path, crlf_stem)
    resaved = saved_bytes(serializer_cls, from_crlf, tmp_path, "resaved")

    assert resaved == lf_bytes, (
        f"{serializer_cls.__name__}: loading the CRLF twin produced a different document"
    )
