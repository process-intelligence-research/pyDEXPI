"""Fixtures for the format-fidelity round-trip tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from pydexpi.loaders.proteus_serializer import ProteusSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel

#: Repository ``data/`` directory, resolved from this file rather than from the
#: working directory so the round-trip tests run from anywhere.
DATA_DIR = Path(__file__).resolve().parents[2] / "data"

#: The DEXPI 2.0 reference P&ID -- the golden file for the round-trip suite.
REFERENCE_PID_XML = DATA_DIR / "reference_pid.xml"

#: The JSON twin of the reference P&ID. Regenerated from ``REFERENCE_PID_XML``;
#: ``test_format_roundtrip`` pins the two as describing the same document, which
#: is what keeps the regeneration honest.
REFERENCE_PID_JSON = DATA_DIR / "reference_pid.json"

#: Native DEXPI 2.0.1 documents: the release's own reference P&ID, vendored byte-identical, and
#: pyDEXPI's synthetic process fixture with the script that generates it.
DEXPI_2_0_1_DIR = DATA_DIR / "dexpi_2_0_1"

#: The DEXPI 2.0.1 release's reference P&ID. ``REFERENCE_PID_XML`` above is the DEXPI 2.0 one,
#: which stays as the fixture of the 2.0 -> 2.0.1 conversion.
REFERENCE_PID_2_0_1_XML = DEXPI_2_0_1_DIR / "reference_pid.xml"

#: The synthetic DEXPI 2.0.1 process model, in both formats, and its generator.
SYNTHETIC_PROCESS_XML = DEXPI_2_0_1_DIR / "synthetic_process.xml"
SYNTHETIC_PROCESS_JSON = DEXPI_2_0_1_DIR / "synthetic_process.json"
SYNTHETIC_PROCESS_GENERATOR = DEXPI_2_0_1_DIR / "make_synthetic_process.py"

#: A real-world Proteus 4.1.1 export, used for the load-only Proteus path. It lives
#: in the vendored TrainingTestCases corpus rather than at the top of ``data/``.
PROTEUS_EXAMPLE_XML = DATA_DIR / "dexpi_training_test_cases" / "C01V04-VER.EX01.xml"

#: A third-party Proteus 4.0.1 export (XVisual PlantEngineer). Loads, but with a
#: populated error registry and heavy loss -- see ``test_xvisual_import``.
XVISUAL_EXAMPLE_XML = DATA_DIR / "exports" / "xvisual" / "pump_example.xml"


@pytest.fixture(scope="session")
def data_dir() -> Path:
    """Return the repository ``data/`` directory."""
    return DATA_DIR


@pytest.fixture(scope="session")
def reference_pid_xml_text() -> str:
    """Return the raw text of the DEXPI reference P&ID."""
    return REFERENCE_PID_XML.read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def _loaded_proteus_example_base() -> EngineeringModel:
    """Load the Proteus example once per session (the parse is not cheap)."""
    return ProteusSerializer().load_from_string(PROTEUS_EXAMPLE_XML.read_text(encoding="utf-8"))


@pytest.fixture()
def loaded_proteus_example(_loaded_proteus_example_base: EngineeringModel) -> EngineeringModel:
    """Return an isolated deep copy of the loaded Proteus example."""
    return _loaded_proteus_example_base.model_copy(deep=True)
