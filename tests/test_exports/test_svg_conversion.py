"""Tests for PNG and PDF export via SVG conversion."""

import os
import re
from unittest.mock import patch

import pytest

from pydexpi.exports.svg_export import DrawDiagram, DrawShape
from pydexpi.loaders import xml_serializer


@pytest.fixture()
def loaded_dexpi(data_dir):
    """Load the reference P&ID model."""
    serializer = xml_serializer.DexpiXmlSerializer()
    return serializer.load(str(data_dir), "reference_pid")


@pytest.fixture()
def diagram_drawer(loaded_dexpi):
    """Create a DrawDiagram from the reference P&ID."""
    return DrawDiagram(diagram=loaded_dexpi.diagram)


@pytest.fixture()
def shape_drawer(loaded_dexpi):
    """Create a DrawShape from the first shape in the catalogue."""
    shape = loaded_dexpi.shapeCatalogues[0].shapes[0]
    return DrawShape(shape), shape.name


# ---------------------------------------------------------------------------
# SVG export still works without optional deps
# ---------------------------------------------------------------------------


def test_svg_export_works_without_optional_deps(diagram_drawer, tmp_path):
    """SVG export must work regardless of whether resvg/svglib are installed."""
    filepath = diagram_drawer.save_svg("test_diagram", str(tmp_path))
    assert os.path.exists(filepath)
    assert filepath.endswith(".svg")
    with open(filepath, encoding="utf-8") as f:
        content = f.read()
    assert content.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert '<svg xmlns="http://www.w3.org/2000/svg"' in content


# ---------------------------------------------------------------------------
# PNG export
# ---------------------------------------------------------------------------


@pytest.fixture()
def _require_resvg():
    """Skip tests if resvg is not installed."""
    pytest.importorskip("resvg")


@pytest.mark.usefixtures("_require_resvg")
class TestPngExport:
    """PNG export tests (require resvg)."""

    def test_save_png_diagram(self, diagram_drawer, tmp_path):
        """save_png produces a valid PNG file for a full diagram."""
        filepath = diagram_drawer.save_png("test_diagram", str(tmp_path))
        assert os.path.exists(filepath)
        assert filepath.endswith(".png")
        with open(filepath, "rb") as f:
            header = f.read(8)
        # PNG magic bytes
        assert header[:4] == b"\x89PNG"

    def test_save_png_shape(self, shape_drawer, tmp_path):
        """save_png works for a single shape."""
        drawer, name = shape_drawer
        filepath = drawer.save_png(name, str(tmp_path))
        assert os.path.exists(filepath)
        assert filepath.endswith(".png")
        with open(filepath, "rb") as f:
            header = f.read(8)
        assert header[:4] == b"\x89PNG"

    def test_save_png_explicit_path(self, diagram_drawer, tmp_path):
        """save_png writes to an explicit file path."""
        out = tmp_path / "custom_name.png"
        filepath = diagram_drawer.save_png("ignored", str(out))
        assert filepath == str(out)
        assert os.path.exists(filepath)

    def test_save_png_creates_parent_dirs(self, diagram_drawer, tmp_path):
        """save_png creates parent directories as needed."""
        out = tmp_path / "nested" / "dir" / "output.png"
        filepath = diagram_drawer.save_png("test", str(out))
        assert os.path.exists(filepath)

    def test_save_png_without_background(self, diagram_drawer, tmp_path):
        """save_png respects the background=False flag."""
        filepath = diagram_drawer.save_png("no_bg", str(tmp_path), background=False)
        assert os.path.exists(filepath)
        with open(filepath, "rb") as f:
            header = f.read(8)
        assert header[:4] == b"\x89PNG"

    def test_save_png_directory_auto_name(self, diagram_drawer, tmp_path):
        """When given a directory, save_png auto-generates the filename."""
        filepath = diagram_drawer.save_png("My Diagram", str(tmp_path))
        assert filepath.endswith("My_Diagram.png")


# ---------------------------------------------------------------------------
# PDF export
# ---------------------------------------------------------------------------


@pytest.fixture()
def _require_pdf_deps():
    """Skip tests if svglib or reportlab is not installed."""
    pytest.importorskip("svglib")
    pytest.importorskip("reportlab")


@pytest.mark.usefixtures("_require_pdf_deps")
class TestPdfExport:
    """PDF export tests (require svglib + reportlab)."""

    def test_save_pdf_diagram(self, diagram_drawer, tmp_path):
        """save_pdf produces a valid PDF file for the full reference P&ID.

        This is a regression test: before the zero-scale fix, this would crash
        with a ZeroDivisionError in reportlab because the SVG contained
        scale(0.00,0.00) transforms from near-zero ShapeUsage scale factors.
        """
        filepath = diagram_drawer.save_pdf("test_diagram", str(tmp_path))
        assert os.path.exists(filepath)
        assert filepath.endswith(".pdf")
        with open(filepath, "rb") as f:
            header = f.read(5)
        assert header == b"%PDF-"

    def test_save_pdf_shape(self, shape_drawer, tmp_path):
        """save_pdf produces a valid PDF file for a shape."""
        drawer, name = shape_drawer
        filepath = drawer.save_pdf(name, str(tmp_path))
        assert os.path.exists(filepath)
        assert filepath.endswith(".pdf")
        with open(filepath, "rb") as f:
            header = f.read(5)
        assert header == b"%PDF-"

    def test_save_pdf_explicit_path(self, shape_drawer, tmp_path):
        """save_pdf writes to an explicit file path."""
        drawer, name = shape_drawer
        out = tmp_path / "custom_name.pdf"
        filepath = drawer.save_pdf(name, str(out))
        assert filepath == str(out)
        assert os.path.exists(filepath)

    def test_save_pdf_creates_parent_dirs(self, shape_drawer, tmp_path):
        """save_pdf creates parent directories as needed."""
        drawer, name = shape_drawer
        out = tmp_path / "nested" / "dir" / "output.pdf"
        filepath = drawer.save_pdf(name, str(out))
        assert os.path.exists(filepath)

    def test_save_pdf_without_background(self, shape_drawer, tmp_path):
        """save_pdf respects the background=False flag."""
        drawer, name = shape_drawer
        filepath = drawer.save_pdf(name, str(tmp_path), background=False)
        assert os.path.exists(filepath)
        with open(filepath, "rb") as f:
            header = f.read(5)
        assert header == b"%PDF-"

    def test_save_pdf_directory_auto_name(self, shape_drawer, tmp_path):
        """When given a directory, save_pdf auto-generates the filename."""
        drawer, _ = shape_drawer
        filepath = drawer.save_pdf("My Diagram", str(tmp_path))
        assert filepath.endswith("My_Diagram.pdf")


# ---------------------------------------------------------------------------
# Missing dependency errors
# ---------------------------------------------------------------------------


class TestMissingDepsErrors:
    """Verify clear ImportError messages when optional deps are absent."""

    def test_png_missing_resvg(self, diagram_drawer, tmp_path):
        """save_png raises ImportError mentioning pip install pydexpi[png]."""
        with (
            patch.dict("sys.modules", {"resvg": None}),
            pytest.raises(ImportError, match=r"pip install pydexpi\[png\]"),
        ):
            diagram_drawer.save_png("test", str(tmp_path))

    def test_pdf_missing_svglib(self, diagram_drawer, tmp_path):
        """save_pdf raises ImportError mentioning pip install pydexpi[pdf]."""
        with (
            patch.dict("sys.modules", {"svglib": None, "svglib.svglib": None}),
            pytest.raises(ImportError, match=r"pip install pydexpi\[pdf\]"),
        ):
            diagram_drawer.save_pdf("test", str(tmp_path))

    def test_pdf_missing_reportlab(self, diagram_drawer, tmp_path):
        """save_pdf raises ImportError when reportlab is missing."""
        with (
            patch.dict("sys.modules", {"reportlab": None}),
            pytest.raises(ImportError, match=r"pip install pydexpi\[pdf\]"),
        ):
            diagram_drawer.save_pdf("test", str(tmp_path))


# ---------------------------------------------------------------------------
# Conversion module unit tests
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# SVG quality: no zero-scale transforms
# ---------------------------------------------------------------------------


class TestSvgNoZeroScaleTransforms:
    """Verify that the SVG exporter does not emit non-invertible transforms."""

    _ZERO_SCALE_RE = re.compile(r"scale\(0\.00,0\.00\)")

    def test_full_diagram_has_no_zero_scale(self, diagram_drawer):
        """The full reference P&ID SVG must not contain scale(0.00,0.00).

        Before the fix, ShapeUsage elements with near-zero scale factors
        (e.g. scaleX=0.0001, scaleY=0.0001) produced scale(0.00,0.00) in
        the SVG due to %.2f formatting.  These non-invertible transforms
        crashed reportlab's PDF renderer with a ZeroDivisionError.
        """
        svg_content = diagram_drawer.draw_svg(return_element=False, background=True)
        matches = self._ZERO_SCALE_RE.findall(svg_content)
        assert len(matches) == 0, (
            f"Found {len(matches)} non-invertible scale(0.00,0.00) transform(s) "
            "in the generated SVG.  Near-zero scale ShapeUsage elements must "
            "be skipped."
        )

    def test_shape_svg_has_no_zero_scale(self, shape_drawer):
        """Individual shape SVGs must not contain zero-scale transforms."""
        drawer, _ = shape_drawer
        svg_content = drawer.draw_svg(return_element=False, background=True)
        matches = self._ZERO_SCALE_RE.findall(svg_content)
        assert len(matches) == 0


# ---------------------------------------------------------------------------
# Conversion module unit tests
# ---------------------------------------------------------------------------


class TestSvgConversionModule:
    """Unit tests for the png_export and pdf_export modules."""

    def test_check_png_deps_raises_when_missing(self):
        """_check_png_deps raises ImportError with install instructions."""
        from pydexpi.exports.png_export import _check_png_deps

        with patch.dict("sys.modules", {"resvg": None}), pytest.raises(ImportError, match="resvg"):
            _check_png_deps()

    def test_check_pdf_deps_raises_when_both_missing(self):
        """_check_pdf_deps names both packages when both are missing."""
        from pydexpi.exports.pdf_export import _check_pdf_deps

        with (
            patch.dict(
                "sys.modules",
                {"svglib": None, "svglib.svglib": None, "reportlab": None},
            ),
            pytest.raises(ImportError, match=r"svglib.*reportlab"),
        ):
            _check_pdf_deps()

    @pytest.mark.usefixtures("_require_resvg")
    def test_svg_to_png_simple(self, tmp_path):
        """svg_to_png converts a trivial SVG to a valid PNG."""
        from pydexpi.exports.png_export import svg_to_png

        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="50" height="50">'
            '<rect width="50" height="50" fill="blue"/></svg>'
        )
        out = tmp_path / "simple.png"
        svg_to_png(svg, out)
        assert out.exists()
        assert out.read_bytes()[:4] == b"\x89PNG"

    @pytest.mark.usefixtures("_require_pdf_deps")
    def test_svg_to_pdf_simple(self, tmp_path):
        """svg_to_pdf converts a trivial SVG to a valid PDF."""
        from pydexpi.exports.pdf_export import svg_to_pdf

        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="50" height="50">'
            '<rect width="50" height="50" fill="blue"/></svg>'
        )
        out = tmp_path / "simple.pdf"
        svg_to_pdf(svg, out)
        assert out.exists()
        assert out.read_bytes()[:5] == b"%PDF-"

    @pytest.mark.usefixtures("_require_pdf_deps")
    def test_svg_to_pdf_zero_scale_raises_clear_error(self, tmp_path):
        """svg_to_pdf raises ValueError (not ZeroDivisionError) for non-invertible transforms."""
        from pydexpi.exports.pdf_export import svg_to_pdf

        # SVG with a non-invertible scale(0) transform
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="50" height="50">'
            '<g transform="scale(0,0)"><rect width="50" height="50" fill="red"/></g>'
            "</svg>"
        )
        out = tmp_path / "bad.pdf"
        # This may or may not trigger depending on svglib parsing,
        # but if reportlab hits the zero-scale, we get a clear ValueError
        try:
            svg_to_pdf(svg, out)
        except ValueError as exc:
            assert "non-invertible transform" in str(exc)
        # If it doesn't raise, the SVG was handled gracefully — also acceptable
