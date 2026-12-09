"""Tests for the SVG redline (``pydexpi.exports.redline``)."""

from __future__ import annotations

import pytest

from pydexpi.exports.redline import GREEN, RED, YELLOW, RedlineResult, redline_svg
from pydexpi.loaders.public import load_json_file
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, PlantModel, Tank


def _drawn_revision():
    """The reference P&ID and a revision that touches every redline category on drawn objects.

    The drawn tank ``Tank1`` is renamed (one object removed, one added -- green and red), and a
    drawn piping system's fluid code is changed (yellow). Renaming by source id is what makes the
    diff see a remove plus an add; changing only a tag would be a pure modification.
    """
    from pydexpi.pydexpi_classes.pydexpi_classes import PipingNetworkSystem
    from tests.conftest import DATA_DIR

    old = load_json_file(DATA_DIR / "reference_pid.json")
    new = old.model_copy(deep=True)
    for item in new.conceptualModel.taggedPlantItems:
        if isinstance(item, Tank) and item.id == "Tank1":
            item.id = "TankX"
    for system in new.conceptualModel.pipingNetworkSystems:
        if isinstance(system, PipingNetworkSystem) and system.id == "PipingNetworkSystem6":
            system.fluidCode = "X"
    return old, new


def test_redline_colors_the_revision(tmp_path):
    old, new = _drawn_revision()

    out = tmp_path / "redline.svg"
    result = redline_svg(old, new, output=str(out))

    assert isinstance(result, RedlineResult)
    assert out.is_file()
    svg = out.read_text(encoding="utf-8")
    assert svg.startswith("<?xml")
    # Every category is represented by a drawn object, so all three colors appear.
    assert (result.added, result.removed, result.modified) == (1, 1, 2)
    assert result.has_changes
    assert GREEN in svg and RED in svg and YELLOW in svg


def test_redline_requires_a_diagram(tmp_path):
    def bare(plant_id: str, tanks: list[Tank]) -> EngineeringModel:
        return EngineeringModel(
            id=f"model-{plant_id}",
            conceptualModel=PlantModel(id=plant_id, taggedPlantItems=tanks),
        )

    old = bare("p1", [Tank(id="t1", tagName="T-100")])
    new = bare("p2", [Tank(id="t1", tagName="T-100")])
    with pytest.raises(ValueError, match="diagram"):
        redline_svg(old, new, output=str(tmp_path / "redline.svg"))
