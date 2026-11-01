"""Corpus test: every sample document in ``data/`` loads.

A parametrised sweep rather than a hand-written test per file, so that dropping
a new sample into ``data/`` extends coverage without touching this module. The
point is to turn "we think it loads most things" into a number that shows up in
the pytest output -- two public DEXPI process examples once failed to
load outright, and nothing in the suite would have caught that.

Deliberately load-only. Round-trip fidelity for the committed samples is covered
by name in ``test_format_roundtrip.py`` (and, for the native DEXPI 2.0.1 documents,
``test_reference_pid_2_0_1.py`` and ``test_synthetic_process_2_0_1.py``), and repeating it
here would double the most expensive operation in the suite (DEXPI XML export) for
no extra signal.

Files that are known not to load carry an entry in :data:`KNOWN_FAILURES`
naming the issue that owns them; they are reported as ``xfail`` rather than
quietly excluded. The two public DEXPI process examples above are not in the
repository, so they cannot be listed here by name -- point
``PYDEXPI_CORPUS_DIR`` at a checkout of them to include them in the sweep.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from pydexpi.loaders.compat import ConversionRefusedError
from pydexpi.loaders.public import load_json_file, load_xml_file
from tests.test_roundtrip.conftest import DATA_DIR

#: Sample documents that do not load, keyed by their test id (:func:`_param_id`: the path
#: below ``data/``, since a file name is not unique across the roots), valued by the reason
#: (which must name an issue). Empty today: every committed sample loads. Entries belong here
#: only while the underlying issue is open -- fixing the issue means deleting the entry, and the
#: strict ``xfail`` below makes that unavoidable.
KNOWN_FAILURES: dict[str, str] = {}

#: DEXPI 2.0 samples that a *strict* load refuses by design, keyed by their test id (as
#: :data:`KNOWN_FAILURES`), valued by the reason: they hold something DEXPI 2.0.1 cannot
#: represent without copying or dropping data, and strict loading refuses rather than copies or
#: drops (`pydexpi.loaders.compat`). Each must still load with ``strict=False``. Listed by
#: path so that a new refusal fails here.
REFUSED_STRICTLY: dict[str, str] = dict.fromkeys(
    (
        f"dexpi_process_examples/Tennessee Eastman - Semantum export/{name}"
        for name in (
            "TennesseeEastman-vpd-enriched.xml",
            "TennesseeEastman-vpd-enriched-corrected.xml",
        )
    ),
    "ten Compositions no MaterialStateType claims, which 2.0.1 has no owner for",
)

#: Directories under ``data/`` swept for corpus documents, each non-recursively.
#: Listed explicitly rather than reached with ``rglob``, because listing a directory
#: is a statement that it holds loadable DEXPI documents.
#:
#: Adding a sample to a directory already listed here extends coverage for free.
#: Adding a *new* directory requires a line here, which is the point: it is a
#: deliberate statement that the directory holds loadable DEXPI documents.
_CORPUS_ROOTS = [
    DATA_DIR,
    DATA_DIR / "exports" / "xvisual",
    DATA_DIR / "exports" / "bpmn2dexpi",
    # The process examples live one directory per source, and the sweep is non-recursive, so
    # each leaf is listed. Without them the committed process XML -- the only DEXPI 2.0
    # ProcessModels in the repository -- bypassed the standard load coverage entirely.
    DATA_DIR / "dexpi_process_examples" / "CO2 sequestration plant - Oslo",
    DATA_DIR / "dexpi_process_examples" / "Tennessee Eastman - Semantum export",
    # Native DEXPI 2.0.1: the release's reference P&ID and the synthetic process fixture. The
    # generator script beside them is not swept; only *.xml and *.json are.
    DATA_DIR / "dexpi_2_0_1",
]

#: Extra directories to sweep, from ``PYDEXPI_CORPUS_DIR`` (``os.pathsep``-separated).
#: Unlike ``data/`` these are scanned recursively, since they are expected to be
#: checkouts of sample collections rather than a curated directory.
_EXTRA_DIRS = [
    Path(entry).expanduser()
    for entry in os.environ.get("PYDEXPI_CORPUS_DIR", "").split(os.pathsep)
    if entry.strip()
]


def _corpus(suffix: str) -> list[Path]:
    """Return the corpus files with the given *suffix*, sorted for stable ids.

    Each directory in :data:`_CORPUS_ROOTS` is scanned non-recursively; the
    directories named by ``PYDEXPI_CORPUS_DIR`` are scanned recursively, since
    those are expected to be checkouts of sample collections rather than
    curated directories.
    """
    files = []
    for directory in _CORPUS_ROOTS:
        files.extend(sorted(directory.glob(f"*{suffix}")))
    for directory in _EXTRA_DIRS:
        files.extend(sorted(directory.rglob(f"*{suffix}")))
    return files


def _param_id(path: Path) -> str:
    """The test id of a corpus file: its path below ``data/``, else its name.

    The path rather than the name, because two roots hold a ``reference_pid.xml``: DEXPI 2.0's
    at the top of ``data/`` and the 2.0.1 release's in ``data/dexpi_2_0_1/``.
    """
    return path.relative_to(DATA_DIR).as_posix() if path.is_relative_to(DATA_DIR) else path.name


def _params(suffix: str) -> list:
    """Build pytest params for the *suffix* corpus, applying known failures."""
    params = []
    for path in _corpus(suffix):
        reason = KNOWN_FAILURES.get(_param_id(path))
        marks = [pytest.mark.xfail(reason=reason, strict=True)] if reason else []
        params.append(pytest.param(path, marks=marks, id=_param_id(path)))
    return params


XML_CORPUS = _params(".xml")
JSON_CORPUS = _params(".json")


#: Committed samples that must be in the sweep, at least one per corpus root, by their
#: path below ``data/``, so that a root going missing is a failure rather than a silently
#: smaller sweep. ``pump_example.xml`` is the load-bearing one: it lives in a subdirectory, and
#: before ``_CORPUS_ROOTS`` existed the sweep could not see it at all.
_REQUIRED_SAMPLES = frozenset(
    {
        "reference_pid.xml",
        "reference_pid.json",
        "exports/xvisual/pump_example.xml",
        # One per process root, so dropping a root fails here rather than quietly removing the
        # only DEXPI 2.0 ProcessModels from the sweep.
        "exports/bpmn2dexpi/process-model-dexpi.xml",
        "dexpi_process_examples/CO2 sequestration plant - Oslo/CO2TerminalExample.xml",
        (
            "dexpi_process_examples/Tennessee Eastman - Semantum export/"
            "TennesseeEastman-vpd-enriched.xml"
        ),
        # The native DEXPI 2.0.1 documents, all three of them.
        "dexpi_2_0_1/reference_pid.xml",
        "dexpi_2_0_1/synthetic_process.xml",
        "dexpi_2_0_1/synthetic_process.json",
    }
)


def test_corpus_is_not_empty():
    """Guard against the corpus sweep silently degenerating to zero files.

    A glob that stops matching turns every corpus test below into a vacuous
    pass. This test is the tripwire for that.
    """
    assert XML_CORPUS, f"no XML samples found in {DATA_DIR}"
    assert JSON_CORPUS, f"no JSON samples found in {DATA_DIR}"


def test_corpus_covers_every_root():
    """Every corpus root contributes its committed sample to the sweep.

    ``test_corpus_is_not_empty`` only proves *something* was found, which
    ``data/`` alone satisfies. This pins the samples by their path below ``data/`` (the test
    id) so that dropping a root from :data:`_CORPUS_ROOTS`, or moving a sample out from under
    one, fails here instead of quietly shrinking coverage.
    """
    found = {param.id for param in XML_CORPUS} | {param.id for param in JSON_CORPUS}
    missing = _REQUIRED_SAMPLES - found
    assert not missing, f"corpus roots {_CORPUS_ROOTS} did not yield {sorted(missing)}"


def test_every_table_entry_names_a_corpus_file():
    """:data:`KNOWN_FAILURES` and :data:`REFUSED_STRICTLY` are keyed by test id, and each key
    names a file the sweep holds: a stale or name-only key would otherwise apply to nothing."""
    found = {param.id for param in XML_CORPUS} | {param.id for param in JSON_CORPUS}

    assert set(KNOWN_FAILURES) <= found
    assert set(REFUSED_STRICTLY) <= found


@pytest.mark.parametrize("path", XML_CORPUS)
def test_xml_corpus_file_loads(path: Path):
    """Every XML sample in the corpus loads into an ``EngineeringModel``.

    Uses the public loader, so Proteus files are routed automatically and the
    test exercises the same entry point a user would. A file in :data:`REFUSED_STRICTLY` is
    refused strictly and must load leniently.
    """
    if _param_id(path) in REFUSED_STRICTLY:
        with pytest.raises(ConversionRefusedError):
            load_xml_file(path)
        model = load_xml_file(path, strict=False)
    else:
        model = load_xml_file(path)
    assert model is not None


@pytest.mark.parametrize("path", JSON_CORPUS)
def test_json_corpus_file_loads(path: Path):
    """Every JSON sample in the corpus loads into an ``EngineeringModel``."""
    model = load_json_file(path)
    assert model is not None
