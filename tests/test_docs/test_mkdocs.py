"""Tests for MkDocs documentation build."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

#: Repository root, derived from this file rather than the working directory, so
#: these checks do not depend on pytest being invoked from the repository root.
REPO_ROOT = Path(__file__).resolve().parents[2]


def test_mkdocs_config_exists():
    """Test that mkdocs.yml configuration file exists."""
    mkdocs_config = REPO_ROOT / "mkdocs.yml"
    assert mkdocs_config.exists(), "mkdocs.yml configuration file not found"


def test_mkdocs_build():
    """Test that MkDocs documentation builds successfully without errors."""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "mkdocs", "build", "--strict"],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
            # mkdocs resolves mkdocs.yml relative to the working directory, so the
            # build has to be run from the repository root rather than inheriting
            # whatever directory pytest was invoked from.
            cwd=REPO_ROOT,
        )
        assert result.returncode == 0, f"MkDocs build failed: {result.stderr}"
    except subprocess.CalledProcessError as e:
        pytest.fail(f"MkDocs build failed with error: {e.stderr}")
    except subprocess.TimeoutExpired:
        pytest.fail("MkDocs build timed out after 60 seconds")
    except FileNotFoundError:
        pytest.skip("MkDocs not installed (dev dependencies required)")


def test_required_documentation_pages():
    """Test that all required documentation pages exist."""
    docs_dir = REPO_ROOT / "docs" / "mkdocs"
    required_pages = [
        "index.md",
        "usage.md",
        # The ADR index is the entry point for the architecture decisions; losing it would
        # leave the records unreachable from the published site.
        "adr/README.md",
        "api-reference.md",
        "applications.md",
        "about.md",
        "license.md",
    ]

    for page in required_pages:
        page_path = docs_dir / page
        assert page_path.exists(), f"Required documentation page '{page}' not found"


def test_documentation_assets():
    """Test that required documentation assets exist."""
    docs_dir = REPO_ROOT / "docs" / "mkdocs"
    required_assets = [
        "stylesheets/home.css",
        "../logos/pydexpi_logo.png",
        # The theme logo and favicon must live *inside* docs_dir, or mkdocs will
        # not copy them into the built site. This is the copy mkdocs.yml points at.
        "logos/pydexpi_logo.png",
    ]

    for asset in required_assets:
        asset_path = docs_dir / asset
        assert asset_path.exists(), f"Required documentation asset '{asset}' not found"


def test_the_published_site_documents_only_this_package():
    """The site is built from ``docs/mkdocs``, and every page it publishes is reachable.

    Each page is in the navigation of ``mkdocs.yml`` or linked from a page that is, and no
    Markdown lies under ``docs/`` outside the published directory.
    """
    config = (REPO_ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert "\ndocs_dir: docs/mkdocs\n" in config
    docs_dir = REPO_ROOT / "docs" / "mkdocs"
    outside = [path for path in (REPO_ROOT / "docs").rglob("*.md") if docs_dir not in path.parents]
    assert outside == []
    nav = config[config.index("\nnav:\n") :]
    nav = nav[: re.search(r"\n\S", nav[1:]).start() + 1]
    in_nav = set(re.findall(r":\s*([\w./-]+\.md)\s*$", nav, re.MULTILINE))
    linked = {
        (docs_dir / page)
        .parent.joinpath(target)
        .resolve()
        .relative_to(docs_dir.resolve())
        .as_posix()
        for page in in_nav
        for target in re.findall(
            r"\]\(([\w./-]+\.md)(?:#[\w-]*)?\)", (docs_dir / page).read_text("utf-8")
        )
    }
    published = {path.relative_to(docs_dir).as_posix() for path in docs_dir.rglob("*.md")}
    assert published <= in_nav | linked
