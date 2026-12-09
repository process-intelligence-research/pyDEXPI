"""Without profiles nothing changes: outputs and digests are byte-identical (decision 7).

The SHA-256 values below were taken from these documents with the code before profile support
(``main`` at 5f5788f), and are compared here in a process that holds profile information, so
every guard walks the model. A deliberate change to an output updates its value here, in the same
commit, with the reason.
"""

import hashlib

import pytest

from pydexpi.attribution import ENV_EXPORT_DATETIME, ENV_SYSTEM_NAME, ENV_SYSTEM_VERSION
from pydexpi.hashing import model_digest
from pydexpi.loaders import DexpiXmlSerializer, JsonSerializer
from pydexpi.loaders.yaml_notation import dump_yaml, load_xml_for_yaml
from tests.conftest import DATA_DIR
from tests.test_profiles.helpers import example_model, example_registry

#: Per document: the XML, JSON and YAML exports' SHA-256, and the model digest.
PINNED = {
    "reference_pid.xml": (
        "f574715a5ce7d3befdaea8f5768f56bcfc0e69adb52065b977bd73353d09ccfc",
        "e21e93756f13f4a98553fb38d8aab9abc7be29f6b9e89a22310b6050487db45a",
        "d58e24df7c78f17320005d6e6a0338f79f6ea716560540fb080a1df4c3ef5ac1",
        "040e07dde1eb6f8259da26399edb2e64864f1ae5b7bb04b13a3dd8a932112697",
    ),
    "dexpi_2_0_1/reference_pid.xml": (
        "6ee03e16b734d0ee7e2079b91fb67a42bda8c99fbd6879b3922a8b9a063ffce0",
        "a1f1b9d6b2f223255d411a6c836870e20064583a0bc0aadd87ee0c1babf20671",
        "67c9bbde2859d69d62ac49c884f2e7e7087ae3683d24439b14df344fc07ae750",
        "dc8139440c49fda5190cacff7d83bf4c094d7a4dc4527b3a104129df6bad9615",
    ),
    "dexpi_2_0_1/synthetic_process.xml": (
        "3b48325d59115753528a90df0b4f18e18a7a88298a7e087133b78d0f35d386bd",
        "44f81813c8ebe700348fd1c729bdabd3b86eb4c0c8f17e4d467843ef47506ce6",
        "86fa494e46c20db143891c14109b044ed734039946e92a12b02591edf603819c",
        "e2d6be534d1c8b45f8e5acf990b5abec7efab1f8e0b4ed9d5721b1e3641b93fd",
    ),
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("document", PINNED)
def test_outputs_and_digest_are_those_before_profiles(document, monkeypatch):
    # The XML export's comment names the pyDEXPI version; pin it, so a release changes nothing.
    monkeypatch.setenv(ENV_SYSTEM_VERSION, "pinned")
    monkeypatch.delenv(ENV_SYSTEM_NAME, raising=False)
    monkeypatch.delenv(ENV_EXPORT_DATETIME, raising=False)
    example_model(example_registry())  # profile information exists in this process
    # Ids the documents do not give are minted from where the object sits, so that two loads
    # write the same text (ADR 0003).
    loaded = load_xml_for_yaml((DATA_DIR / document).read_bytes(), strict=False)
    yaml = dump_yaml(loaded.model, loaded.metadata)
    xml = DexpiXmlSerializer(export_metadata=loaded.metadata).export_to_bytes(loaded.model)
    assert (
        sha256(xml),
        sha256(JsonSerializer().export_to_bytes(loaded.model)),
        sha256((yaml.model + yaml.drawing).encode("utf-8")),
        model_digest(loaded.model),
    ) == PINNED[document]
