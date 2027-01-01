"""The synthetic change scenarios: one known engineering edit each, on one base model.

S1-S6 are engineering edits, S7 moves a drawing element and S8 changes nothing. The expected
count of a scenario is the number of changes an engineer would report for it, so S7 and S8 are
the noise floor: every change a method reports there is noise.

The edits name equipment of the base model (the first tank, the first centrifugal pump). Another
base model needs other edits.
"""

import copy
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from pydexpi.loaders.public import load_xml_file
from pydexpi.pydexpi_classes import EngineeringModel, pydexpi_classes
from pydexpi.pydexpi_classes.pydexpi_classes import Nozzle, PyDexpiBaseModel
from pydexpi.toolkits.base_model_utils import get_composition_attributes

REPOSITORY = Path(__file__).resolve().parents[2]

#: DEXPI's verified reference P&ID C01, a DEXPI 1.3 (Proteus) file.
BASE_MODEL = REPOSITORY / "data" / "dexpi_training_test_cases" / "C01V04-VER.EX01.xml"


class ScenarioError(RuntimeError):
    """A scenario could not be applied to the model it was given."""


def load(path: Path) -> EngineeringModel:
    """Load a DEXPI file of any version, keeping objects that omit mandatory attributes."""
    return load_xml_file(path, strict=False)


def _first(objects, type_name: str):
    """Return the first object of the named class."""
    for obj in objects or []:
        if type(obj).__name__ == type_name:
            return obj
    raise ScenarioError(f"the model has no {type_name}")


def _rename_tag(model: EngineeringModel) -> str:
    """S1: rename the first tagged item."""
    item = model.conceptualModel.taggedPlantItems[0]
    item.tagName = f"{item.tagName}R"
    return f"tagName -> {item.tagName}"


def _remove_nozzle(model: EngineeringModel) -> str:
    """S2: remove the first nozzle of the first tank."""
    nozzle = _first(model.conceptualModel.taggedPlantItems, "Tank").nozzles.pop(0)
    return f"removed nozzle {nozzle.subTagName}"


def _change_type(model: EngineeringModel) -> str:
    """S3: make the first centrifugal pump a reciprocating pump.

    A reciprocating pump has no impellers, so the change is two: the type, and the impeller that
    goes with it.
    """
    items = model.conceptualModel.taggedPlantItems
    pump = _first(items, "CentrifugalPump")
    data = {name: value for name, value in pump.model_dump().items() if name != "impellers"}
    items[items.index(pump)] = pydexpi_classes.ReciprocatingPump(**data)
    return f"re-classed {pump.tagName}: CentrifugalPump -> ReciprocatingPump"


def _change_attribute(model: EngineeringModel) -> str:
    """S4: set the nominal diameter of a nozzle of the first tank to DN 100."""
    tank = _first(model.conceptualModel.taggedPlantItems, "Tank")
    node = next(nozzle.nodes[0] for nozzle in tank.nozzles if nozzle.nodes)
    old = node.nominalDiameterRepresentation
    node.nominalDiameterRepresentation = "DN 100"
    node.nominalDiameterNumericalValueRepresentation = "100"
    return f"pipe size {old} -> DN 100"


def renumber_subtree(root: PyDexpiBaseModel, suffix: str) -> None:
    """Append ``suffix`` to the id of ``root`` and of every object it is composed of.

    A deep copy keeps the ids of its original, and a model with two objects of one id is refused
    by the Git projection.
    """
    root.id = f"{root.id}{suffix}"
    for value in get_composition_attributes(root).values():
        for child in value if isinstance(value, list) else [value]:
            if isinstance(child, PyDexpiBaseModel):
                renumber_subtree(child, suffix)


def _add_equipment(model: EngineeringModel) -> str:
    """S5: add a copy of the first tagged item, with a tag and ids of its own."""
    items = model.conceptualModel.taggedPlantItems
    clone = copy.deepcopy(items[0])
    clone.tagName = f"{clone.tagName}-NEW"
    renumber_subtree(clone, "-NEW")
    items.append(clone)
    return f"added equipment {clone.tagName}"


def _rewire_connection(model: EngineeringModel) -> str:
    """S6: end the first nozzle-to-nozzle segment at another nozzle of the same equipment.

    Both nozzles exist before and after, so only the connection changes.
    """
    segment = next(
        segment
        for system in model.conceptualModel.pipingNetworkSystems
        for segment in system.segments
        if type(segment.sourceItem) is Nozzle and type(segment.targetItem) is Nozzle
    )
    old = segment.targetItem
    owner = next(
        item
        for item in model.conceptualModel.taggedPlantItems
        if any(nozzle is old for nozzle in getattr(item, "nozzles", None) or [])
    )
    new = next((nozzle for nozzle in owner.nozzles if nozzle is not old), None)
    if new is None:
        raise ScenarioError(f"{owner.tagName} has no second nozzle to connect to")
    segment.targetItem = new
    return f"re-pointed connection target {old.subTagName} -> {new.subTagName}"


def _move_graphics(model: EngineeringModel) -> str:
    """S7: shift the first polyline of the drawing; the plant is unchanged."""
    for group in model.diagram.groups:
        for element in group.elements:
            if points := getattr(element, "points", None):
                for point in points:
                    point.x += 10.0
                    point.y += 10.0
                return f"moved diagram polyline {element.id} by (10, 10)"
    raise ScenarioError("the drawing has no polyline")


def _change_nothing(model: EngineeringModel) -> str:
    """S8: no edit; the model is only loaded and exported again."""
    return "re-export only (no content edit)"


@dataclass(frozen=True)
class Scenario:
    """A named edit and the number of engineering changes it makes."""

    sid: str
    name: str
    expected: int
    category: str
    apply: Callable[[EngineeringModel], str]


SCENARIOS = {
    scenario.sid: scenario
    for scenario in (
        Scenario("S1", "Tag renamed", 1, "modified", _rename_tag),
        Scenario("S2", "Nozzle removed", 1, "removed", _remove_nozzle),
        Scenario("S3", "Type changed", 2, "modified", _change_type),
        Scenario("S4", "Attribute modified", 1, "modified", _change_attribute),
        Scenario("S5", "Equipment added", 1, "added", _add_equipment),
        Scenario("S6", "Connection rewired", 1, "rewired", _rewire_connection),
        Scenario("S7", "Graphics only", 0, "noise", _move_graphics),
        Scenario("S8", "Re-export (ids)", 0, "re-export", _change_nothing),
    )
}

#: Scenarios with an engineering edit, and those without one.
EDITS = [sid for sid, scenario in SCENARIOS.items() if scenario.expected > 0]
NOISE = [sid for sid, scenario in SCENARIOS.items() if scenario.expected == 0]


def composites() -> Iterator[tuple[str, str]]:
    """Yield every pair of edits, S1/S2 to S5/S6."""
    return combinations(EDITS, 2)


def apply(model: EngineeringModel, *sids: str) -> str:
    """Apply the named scenarios to ``model`` in place and return a note on what changed."""
    return " + ".join(SCENARIOS[sid].apply(model) for sid in sids)
