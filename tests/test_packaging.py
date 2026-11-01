"""Tests that the source distribution contains the project and nothing else.

Hatchling selects sdist contents from the root ``.gitignore``. It does **not**
read ``.git/info/exclude``, which is per-clone and never committed, so a local
directory hidden only by that file stays invisible to ``git status`` while being
swept into the archive.

That is not hypothetical: a virtualenv named ``.venv-feature-branch`` — matched
by neither ``.venv/`` nor ``venv/`` — once produced a 64.8 MB sdist in which
22152 of 22447 members were the virtualenv. ``publish.yml`` runs ``python -m
build`` followed by ``twine upload``, so an sdist built from a working tree like
that goes straight to PyPI.

These tests build a real sdist and inspect it, so the next such leak fails here
rather than on the index.
"""

import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

#: Repository root, derived from this file rather than the working directory, so
#: the build runs against the project regardless of where pytest was invoked.
PROJECT_ROOT = Path(__file__).resolve().parents[1]

#: Path fragments that must never appear in a source distribution. Each marks a
#: local artefact — a virtualenv, a tool cache, or editor state — rather than
#: something needed to rebuild or test the project.
FORBIDDEN_FRAGMENTS = (
    ".venv",
    "site-packages",
    "/venv/",
    ".pytest_cache",
    ".ruff_cache",
    ".egg-info",
    # Only the machine-local Claude Code settings are excluded. A shared
    # .claude/settings.json is normal project configuration and may ship.
    ".claude/settings.local.json",
    ".idea",
    ".vscode",
    "/site/",
    "/dist/",
)

#: Directories the sdist must carry to be a usable source release. ``data`` is
#: included because the test suite resolves fixtures relative to it.
REQUIRED_DIRECTORIES = ("pydexpi", "tests", "data")

#: Generous ceiling on member count. The project is around 300 files; the
#: virtualenv leak was 22447. Anything approaching this is a leak, not growth.
MAX_MEMBERS = 1000


@pytest.fixture(scope="module")
def sdist_members(tmp_path_factory) -> list[str]:
    """Build a real sdist and return its member paths, project-root relative.

    Skipped unless ``build`` and ``hatchling`` are both importable, so the
    default test run needs no extra dependency. ``--no-isolation`` keeps it
    offline and fast.
    """
    pytest.importorskip("build", reason="build not installed")
    pytest.importorskip("hatchling", reason="hatchling not installed")

    outdir = tmp_path_factory.mktemp("sdist")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            "--sdist",
            "--no-isolation",
            "--outdir",
            str(outdir),
            str(PROJECT_ROOT),
        ],
        capture_output=True,
        check=False,
        text=True,
        timeout=600,
        stdin=subprocess.DEVNULL,
        cwd=PROJECT_ROOT,
    )
    assert result.returncode == 0, f"sdist build failed: {result.stderr}"

    archives = list(outdir.glob("*.tar.gz"))
    assert archives, "no sdist produced"
    with tarfile.open(archives[0]) as archive:
        names = archive.getnames()

    # Strip the "pydexpi-<version>/" prefix so assertions read as repo paths.
    root = names[0].split("/")[0]
    return [name[len(root) + 1 :] for name in names if name.startswith(f"{root}/")]


class TestSourceDistribution:
    """Tests the contents of a freshly built source distribution."""

    def test_excludes_local_clutter(self, sdist_members):
        """No virtualenv, cache or editor state is packaged."""
        leaked = sorted(
            {
                fragment
                for fragment in FORBIDDEN_FRAGMENTS
                for name in sdist_members
                if fragment in f"/{name}"
            }
        )
        assert leaked == [], f"local artefacts leaked into the sdist: {leaked}"

    def test_member_count_is_sane(self, sdist_members):
        """The archive holds the project, not a working tree.

        Guards the failure mode directly: a leaked virtualenv adds tens of
        thousands of members long before it changes anything else observable.
        """
        assert len(sdist_members) < MAX_MEMBERS, (
            f"sdist has {len(sdist_members)} members, expected well under "
            f"{MAX_MEMBERS} — something local is being packaged"
        )

    @pytest.mark.parametrize("directory", REQUIRED_DIRECTORIES)
    def test_contains_required_directories(self, sdist_members, directory):
        """The sdist remains a usable source release.

        The exclusions above must not be so aggressive that the package, its
        tests, or the fixtures those tests read are dropped.
        """
        assert any(name.startswith(f"{directory}/") for name in sdist_members), (
            f"sdist is missing {directory}/"
        )

    def test_contains_project_metadata(self, sdist_members):
        """Packaging metadata and licence travel with the source."""
        for required in ("pyproject.toml", "README.md", "LICENSE"):
            assert required in sdist_members, f"sdist is missing {required}"


@pytest.fixture(scope="module")
def wheel_members(tmp_path_factory) -> list[str]:
    """Build a real wheel and return its member paths.

    The wheel is what a downstream user installs, and it is selected separately
    from the sdist, so a file present in the source tree is not evidence that it
    ships. Built the same way as ``sdist_members`` above, for the same reasons.
    """
    pytest.importorskip("build", reason="build not installed")
    pytest.importorskip("hatchling", reason="hatchling not installed")

    outdir = tmp_path_factory.mktemp("wheel")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            "--wheel",
            "--no-isolation",
            "--outdir",
            str(outdir),
            str(PROJECT_ROOT),
        ],
        capture_output=True,
        check=False,
        text=True,
        timeout=600,
        stdin=subprocess.DEVNULL,
        cwd=PROJECT_ROOT,
    )
    assert result.returncode == 0, f"wheel build failed: {result.stderr}"

    wheels = list(outdir.glob("*.whl"))
    assert wheels, "no wheel produced"
    with zipfile.ZipFile(wheels[0]) as archive:
        return archive.namelist()


@pytest.fixture(scope="module")
def wheel_metadata(wheel_members, tmp_path_factory) -> str:
    """The built wheel's ``METADATA``, as published to an index."""
    outdir = tmp_path_factory.mktemp("wheel_metadata")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            "--wheel",
            "--no-isolation",
            "--outdir",
            str(outdir),
            str(PROJECT_ROOT),
        ],
        capture_output=True,
        check=False,
        text=True,
        timeout=600,
        stdin=subprocess.DEVNULL,
        cwd=PROJECT_ROOT,
    )
    assert result.returncode == 0, f"wheel build failed: {result.stderr}"

    wheel = next(iter(outdir.glob("*.whl")))
    with zipfile.ZipFile(wheel) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
        return archive.read(name).decode("utf-8")


class TestWheel:
    """Tests the contents of a freshly built wheel."""

    def test_ships_the_py_typed_marker(self, wheel_members):
        """PEP 561: without this file in the *wheel*, a type checker ignores every
        annotation pyDEXPI ships.

        Asserted against the built artefact rather than the source tree, because
        hatchling selects wheel contents itself: a ``py.typed`` that sits in the
        repository but never reaches the wheel is a change that looks done and
        does nothing. Before it shipped, a consumer's mypy reported
        ``Skipping analyzing "pydexpi"`` and inferred ``Any`` for everything
        crossing the package boundary.
        """
        assert "pydexpi/py.typed" in wheel_members

    def test_declares_the_typing_classifier(self, wheel_metadata):
        """The PyPI-visible half of PEP 561.

        ``py.typed`` is what a type checker reads; ``Typing :: Typed`` is what a person reads on
        the project page before installing. Asserted on the wheel's own METADATA rather than on
        ``pyproject.toml``, so it pins what is actually published.
        """
        assert "Classifier: Typing :: Typed" in wheel_metadata

    def test_ships_the_package_itself(self, wheel_members):
        """Guards the assertion above: an empty wheel would pass a "no forbidden
        file" check, so pin that the package is actually in there."""
        assert "pydexpi/__init__.py" in wheel_members
        assert any(name.startswith("pydexpi/pydexpi_classes/") for name in wheel_members)
