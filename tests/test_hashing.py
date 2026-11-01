import os
import subprocess
import sys
from pathlib import Path

from pytest import fixture

from pydexpi.hashing import canonical_json_equality, canonical_json_hash, model_digest
from tests.conftest import DATA_DIR


@fixture
def identical_models(simple_dexpi_model_factory):
    """Fixture that returns two identical models for testing."""

    model1 = simple_dexpi_model_factory()
    model2 = model1.model_copy(deep=True)
    return model1, model2


def test_canonical_json_hash_equal(identical_models):
    """Test that the canonical JSON hash function returns the same hash for identical models."""

    model1, model2 = identical_models

    # Assert that identical models have the same hash
    assert canonical_json_hash(model1) == canonical_json_hash(model2)


def test_canonical_json_hash_reordered(identical_models):
    """Test that the canonical JSON hash returns the same hash if some attrs are reordered."""

    model1, model2 = identical_models

    # Reorder attributes in model2 and assert that it still has the same hash
    model2.conceptualModel.pipingNetworkSystems.reverse()
    assert canonical_json_hash(model1) == canonical_json_hash(model2)


def test_canonical_json_hash_different(identical_models):
    """Test that the canonical JSON hash function returns different hashes for different models."""

    model1, model2 = identical_models

    # Modify model2 and assert that it now has a different hash
    model2.conceptualModel.pipingNetworkSystems[0].segments[0].segmentNumber = "123"
    assert canonical_json_hash(model1) != canonical_json_hash(model2)


def test_canonical_json_equality(identical_models):
    """Test that the canonical JSON equality function returns True for identical models."""

    model1, model2 = identical_models

    # Assert that identical models are equal
    assert canonical_json_equality(model1, model2)


def test_canonical_json_equality_reordered(identical_models):
    """Test that the canonical JSON equality function returns True if some attrs are reordered."""

    model1, model2 = identical_models
    # Reorder attributes in model2 and assert that it is still equal to model1
    model2.conceptualModel.pipingNetworkSystems.reverse()
    assert canonical_json_equality(model1, model2)


def test_canonical_json_equality_different(identical_models):
    """Test that the canonical JSON equality function returns False for different models."""

    model1, model2 = identical_models

    # Modify model2 and assert that it is now not equal to model1
    model2.conceptualModel.pipingNetworkSystems[0].segments[0].segmentNumber = "123"
    assert not canonical_json_equality(model1, model2)


# ---------------------------------------------------------------------------
# model_digest: the exact serialized state, stable across processes
# ---------------------------------------------------------------------------


def test_model_digest_is_hex_sha256(identical_models):
    """The digest is 64 lowercase hex digits."""
    digest = model_digest(identical_models[0])
    assert len(digest) == 64
    assert digest == digest.lower()
    int(digest, 16)


def test_model_digest_equal_for_identical_models(identical_models):
    """A deep copy keeps ids and order, so it digests identically."""
    model1, model2 = identical_models
    assert model_digest(model1) == model_digest(model2)


def test_model_digest_is_order_sensitive(identical_models):
    """Unlike canonical_json_equality, a reordered list changes the digest.

    That is the point of the digest: it fingerprints the exact state, and list order is state --
    z-order, and the flow order of a segment's items.
    """
    model1, model2 = identical_models
    model2.conceptualModel.pipingNetworkSystems.reverse()

    assert canonical_json_equality(model1, model2)
    assert model_digest(model1) != model_digest(model2)


def test_model_digest_differs_on_data_change(identical_models):
    """Changing a value changes the digest."""
    model1, model2 = identical_models
    model2.conceptualModel.pipingNetworkSystems[0].segments[0].segmentNumber = "123"
    assert model_digest(model1) != model_digest(model2)


def test_model_digest_accepts_a_subtree(identical_models):
    """Any object can be digested, not only a whole model."""
    segment = identical_models[0].conceptualModel.pipingNetworkSystems[0].segments[0]
    assert len(model_digest(segment)) == 64


_DIGEST_SCRIPT = """
import sys
from pydexpi.hashing import model_digest
from pydexpi.loaders.public import load_json_file
print(model_digest(load_json_file(sys.argv[1])))
"""


def test_model_digest_is_the_same_in_every_process():
    """The digest does not depend on PYTHONHASHSEED, so it can be stored and compared later.

    canonical_json_hash would fail this: it is hash() of the bytes, and its canonical form orders
    some data-type lists by hash() as well. The reference P&ID is loaded from JSON because JSON
    keeps its ids; an XML load re-mints the generated ones every time.
    """
    source = str(DATA_DIR / "reference_pid.json")
    digests = set()
    for seed in ("0", "1", "12345"):
        completed = subprocess.run(
            [sys.executable, "-c", _DIGEST_SCRIPT, source],
            capture_output=True,
            text=True,
            check=True,
            # The current environment, so the subprocess imports the same pyDEXPI.
            env={**os.environ, "PYTHONHASHSEED": seed},
        )
        digests.add(completed.stdout.strip())
    assert len(digests) == 1


# ---------------------------------------------------------------------------
# The "dexpiVersion" every JSON document now declares changes no hash
# ---------------------------------------------------------------------------

#: The digest recorded for `tests/test_loaders/pre_2_0_1/pid_model.json` before the upgrade: what
#: pyDEXPI's DEXPI 2.0 code computed for it (see that folder's README).
_PRE_UPGRADE_PID_DIGEST = "d1523ce0b5f117425583cfdbf601ffaf044dd55efcbdf152a354440c049b4043"


def test_model_digest_is_the_one_stored_before_the_marker():
    """A digest recorded by pre-upgrade code still names the same model."""
    from pydexpi.loaders.public import load_json_file

    pid = Path(__file__).resolve().parent / "test_loaders" / "pre_2_0_1" / "pid_model.json"
    assert model_digest(load_json_file(pid)) == _PRE_UPGRADE_PID_DIGEST


def test_model_digest_survives_a_json_round_trip_through_the_marker():
    """Saved with the marker and read back, a JSON model -- whose ids JSON keeps -- digests alike."""
    from pydexpi.loaders.json_serializer import JsonSerializer
    from pydexpi.loaders.public import load_json_file, load_json_string

    model = load_json_file(DATA_DIR / "reference_pid.json")
    text = JsonSerializer().export_to_string(model)

    assert '"dexpiVersion": "2.0.1"' in text
    assert model_digest(load_json_string(text)) == model_digest(model)


def test_canonical_json_hash_does_not_cover_the_marker(identical_models):
    """canonical_json_hash hashes the canonical document without the marker, as before it."""
    from pydexpi.loaders.json_serializer import JsonSerializer

    model, _ = identical_models
    # The same settings as hashing._json_loader, which writes compact JSON.
    unmarked = JsonSerializer(
        id_canonicalization=True, declare_version=False, indent=None
    ).export_to_bytes(model)
    marked = JsonSerializer(id_canonicalization=True, indent=None).export_to_bytes(model)

    assert b"dexpiVersion" not in unmarked and b"dexpiVersion" in marked
    assert canonical_json_hash(model) == hash(unmarked) != hash(marked)
