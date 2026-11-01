"""Export determinism: the same input must produce the same output.

Determinism is a precondition for the round-trip guarantee being *checkable* in
practice. Without it, "the document is unchanged" cannot be verified by
comparing files, only by running a semantic diff, and every golden-file workflow
-- reviewable diffs, content-addressed caching, reproducible builds -- is off
the table.

The two whole-pipeline tests here fail today. ``PyDexpiBaseModel.id`` mints a
fresh ``uuid4`` for every object the source document does not identify, so two
independent loads of the same file produce models with different ids and
therefore different exports. The ``xfail`` markers are
strict: when that is fixed these tests start passing, the strict marker turns
the unexpected pass into a failure, and whoever fixed it deletes the marker in
the same change. That gives the fix an objective definition of done rather than a
folklore one.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys

import pytest

from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from tests.test_roundtrip.conftest import REFERENCE_PID_XML
from tests.test_roundtrip.helpers import WRITABLE_FORMATS, Format

FORMAT_IDS = [fmt.name for fmt in WRITABLE_FORMATS]


def digest(text: str) -> str:
    """Return a short digest of *text*.

    The determinism assertions compare digests rather than documents. These
    tests are *expected* to fail today, and comparing two multi-megabyte strings
    directly makes pytest build a character-level diff of them on every run --
    seconds of work to render output nobody can read. The hash says the same
    thing in one line.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


#: Loads the reference P&ID and prints one digest per format as JSON. Only digests
#: cross the process boundary, so a failure reports two short hashes rather than two
#: multi-megabyte documents.
_SUBPROCESS_SCRIPT = """
import hashlib
import json
import sys

from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer

with open(sys.argv[1], encoding="utf-8") as handle:
    model = DexpiXmlSerializer().load_from_string(handle.read())

digests = {
    name: hashlib.sha256(cls().export_to_string(model).encode("utf-8")).hexdigest()
    for name, cls in (("xml", DexpiXmlSerializer), ("json", JsonSerializer))
}
sys.stdout.write(json.dumps(digests))
"""


@pytest.fixture(scope="module")
def cross_process_digests() -> list[dict[str, str]]:
    """Return per-format export digests from two independent interpreters.

    Module-scoped and computed once: the subprocesses are the most expensive
    thing in this file, and every format's assertion reads the same two runs.
    """

    def run() -> dict[str, str]:
        result = subprocess.run(
            [sys.executable, "-c", _SUBPROCESS_SCRIPT, str(REFERENCE_PID_XML)],
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(result.stdout)

    return [run(), run()]


@pytest.mark.xfail(
    reason="PyDexpiBaseModel.id mints a fresh uuid4 for every unidentified object, "
    "so two independent loads of one file export differently",
    strict=True,
)
@pytest.mark.parametrize("fmt", WRITABLE_FORMATS, ids=FORMAT_IDS)
def test_export_is_deterministic_within_one_process(reference_pid_xml_text: str, fmt: Format):
    """Loading and exporting the same file twice in one process gives one output."""
    first = digest(fmt.export(DexpiXmlSerializer().load_from_string(reference_pid_xml_text)))
    second = digest(fmt.export(DexpiXmlSerializer().load_from_string(reference_pid_xml_text)))
    assert first == second, (
        f"{fmt.name}: two loads of the same input exported differently ({first} vs {second})"
    )


@pytest.mark.xfail(
    reason="exports are not reproducible across processes for the same reason they are "
    "not reproducible within one -- unidentified objects get fresh uuid4 ids",
    strict=True,
)
@pytest.mark.parametrize("fmt", WRITABLE_FORMATS, ids=FORMAT_IDS)
def test_export_is_deterministic_across_processes(
    cross_process_digests: list[dict[str, str]], fmt: Format
):
    """Two fresh interpreters exporting the same file produce identical output.

    Run out-of-process because a same-process repeat cannot detect
    process-global sources of nondeterminism such as hash randomisation or
    module-level counters, which would survive a fix to id assignment and reappear as a
    much harder bug to find.
    """
    first, second = cross_process_digests
    assert first[fmt.name] == second[fmt.name], (
        f"{fmt.name}: separate processes exported different documents "
        f"({first[fmt.name][:12]} vs {second[fmt.name][:12]})"
    )


def test_export_is_deterministic_for_one_loaded_model(reference_pid_xml_text: str):
    """Exporting the *same* model object twice is deterministic.

    The narrower property that does hold today, and the reason the defect is about
    loading rather than about the exporters: once ids exist on a model, both
    serializers are reproducible. Keeping this green alongside the xfailing
    tests above localises the defect to id assignment at load time.
    """
    model = DexpiXmlSerializer().load_from_string(reference_pid_xml_text)
    for serializer_cls in (DexpiXmlSerializer, JsonSerializer):
        first = digest(serializer_cls().export_to_string(model))
        second = digest(serializer_cls().export_to_string(model))
        assert first == second, f"{serializer_cls.__name__}: {first} vs {second}"
