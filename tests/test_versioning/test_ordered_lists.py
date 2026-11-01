"""Ordered lists are compared by position, everywhere.

A ``Composition``'s fraction vector is read against its template's component list position by
position: value ``i`` is the fraction of ``component[i]``. So swapping two fraction values, or two
component ids, changes what the model says, and every comparison must see it. DEXPI declares
``PhysicalQuantityVector.Values`` ordered, and pyDEXPI declares ``ListOfMaterialComponents.
Component`` so (the ``COMPONENT-ORDER`` deviation, from the class's own description); both read
that from the generated ``is_ordered`` metadata (``pydexpi.toolkits.list_order``).

Each change is detected by ``==`` (E1), ``id_diff``, the serialized text (JSON, XML and the
canonical JSON of ``hashing.canonical_json_*``) and the Git projection -- with the ordered values
and ids asserted directly, since a digest alone is not evidence.
An unordered list (``MaterialTemplate.phaseLabel``) is the contrast: its order is no change to the
diff, the canonical JSON or the projection.
"""

from __future__ import annotations

import copy
import json

import pytest

from pydexpi.diff import id_diff
from pydexpi.hashing import canonical_json_equality, canonical_json_hash, model_digest
from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Composition,
    EngineeringModel,
    ListOfMaterialComponents,
    MaterialState,
    MaterialStateType,
    MaterialTemplate,
    MultiLanguageString,
    PhysicalQuantityVector,
    ProcessModel,
    PureMaterialComponent,
    QualifiedValue,
    RatioUnit,
    SingleLanguageString,
)
from pydexpi.versioning import model_to_projection


def _text(value: str) -> MultiLanguageString:
    return MultiLanguageString(
        singleLanguageStrings=[SingleLanguageString(language="en", value=value)]
    )


def _model() -> EngineeringModel:
    """Three components, one template over them, one state with a mole fraction vector."""
    water, methanol, ethanol = (
        PureMaterialComponent(id=name, identifier=name, label=name)
        for name in ("H2O", "MeOH", "EtOH")
    )
    components = ListOfMaterialComponents(id="Components", component=[water, methanol, ethanol])
    template = MaterialTemplate(
        id="Template",
        identifier="T",
        label="T",
        description=_text("T"),
        listOfComponents=components,
        numberOfMaterialComponents=3,
        numberOfPhases=2,
        phaseLabel=["Liquid", "Vapour"],
    )
    fractions = QualifiedValue(
        id="Fractions",
        value=PhysicalQuantityVector(values=[0.1, 0.3, 0.6], unit=RatioUnit.FRACTION),
    )
    state = MaterialState(
        id="State",
        identifier="S",
        label="S",
        description="S",
        state=MaterialStateType(
            id="Total",
            identifier="Total",
            label="Total",
            description=_text("Total"),
            composition=Composition(id="Composition", moleFractions=[fractions]),
        ),
    )
    return EngineeringModel(
        id="Model",
        conceptualModel=ProcessModel(
            id="Process",
            materialComponents=[water, methanol, ethanol],
            listsOfMaterialComponents=[components],
            materialTemplates=[template],
            materialStates=[state],
        ),
    )


def _fractions(model: EngineeringModel) -> PhysicalQuantityVector:
    return model.conceptualModel.materialStates[0].state.composition.moleFractions[0].value


def _component_ids(model: EngineeringModel) -> list[str]:
    return [c.id for c in model.conceptualModel.listsOfMaterialComponents[0].component]


def swap_fractions(model: EngineeringModel) -> None:
    """MeOH 0.3 and EtOH 0.6 trade places: the same numbers, another composition."""
    vector = _fractions(model)
    vector.values = [vector.values[0], vector.values[2], vector.values[1]]


def swap_components(model: EngineeringModel) -> None:
    """The template now lists EtOH before MeOH: the same vector now means another composition."""
    components = model.conceptualModel.listsOfMaterialComponents[0]
    water, methanol, ethanol = components.component
    components.component = [water, ethanol, methanol]


def reverse_fractions(model: EngineeringModel) -> None:
    vector = _fractions(model)
    vector.values = list(reversed(vector.values))


def reverse_components(model: EngineeringModel) -> None:
    components = model.conceptualModel.listsOfMaterialComponents[0]
    components.component = list(reversed(components.component))


EDITS = [
    pytest.param(swap_fractions, reverse_fractions, "Fractions", "value", id="fraction-values"),
    pytest.param(
        swap_components, reverse_components, "Components", "component", id="component-ids"
    ),
]


def _projected_components(projection: str) -> list[str]:
    """The component list as the projection writes it, its tokens resolved to their tags."""
    tags = {}
    for line in projection.splitlines():
        if line.startswith("PureMaterialComponent@"):
            token, tag = line.split()
            tags[token] = tag
    [line] = [line for line in projection.splitlines() if line.startswith("  component -> ")]
    tokens = line.removeprefix("  component -> [").removesuffix("]").split(", ")
    return [tags[token] for token in tokens]


@pytest.fixture()
def pair():
    old = _model()
    return old, copy.deepcopy(old)


@pytest.mark.parametrize(("edit", "other_order", "holder", "attribute"), EDITS)
class TestAReorderIsAChange:
    def test_the_edit_is_what_it_says(self, pair, edit, other_order, holder, attribute):
        old, new = pair
        edit(new)
        if attribute == "value":
            assert _fractions(old).values == [0.1, 0.3, 0.6]
            assert _fractions(new).values == [0.1, 0.6, 0.3]
            assert _component_ids(new) == ["H2O", "MeOH", "EtOH"]
        else:
            assert _component_ids(old) == ["H2O", "MeOH", "EtOH"]
            assert _component_ids(new) == ["H2O", "EtOH", "MeOH"]
            assert _fractions(new).values == [0.1, 0.3, 0.6]

    def test_equality(self, pair, edit, other_order, holder, attribute):
        old, new = pair
        assert old == new
        edit(new)
        assert old != new

    def test_id_diff(self, pair, edit, other_order, holder, attribute):
        """Reported without ``track_order``: the specification orders both lists."""
        old, new = pair
        edit(new)
        diff = id_diff(old, new)
        [modified] = diff.modified_objects
        [change] = modified.changes
        assert (modified.object_id_2, change.attribute_name) == (holder, attribute)
        payload = change.model_dump(mode="json")
        if attribute == "value":
            # The attribute is one value, a vector, whose own values are ordered.
            assert (change.category, change.ordered) == ("data", False)
            assert payload["new_value"]["data"]["data"]["values"] == [0.1, 0.6, 0.3]
        else:
            assert (change.category, change.ordered) == ("reference", True)
            # In order, not sorted: the diff JSON says which component comes where.
            assert payload["old_value"] == ["H2O", "MeOH", "EtOH"]
            assert payload["new_value"] == ["H2O", "EtOH", "MeOH"]

    def test_serialized_text(self, pair, edit, other_order, holder, attribute):
        old, new = pair
        edit(new)
        assert JsonSerializer().export_to_bytes(old) != JsonSerializer().export_to_bytes(new)
        assert DexpiXmlSerializer().export_to_bytes(old) != DexpiXmlSerializer().export_to_bytes(
            new
        )
        # The canonical form keeps an ordered list in order (it sorted every list before).
        assert not canonical_json_equality(old, new)
        assert canonical_json_hash(old) != canonical_json_hash(new)
        assert model_digest(old) != model_digest(new)

    def test_projection(self, pair, edit, other_order, holder, attribute):
        old, new = pair
        edit(new)
        before = model_to_projection(old, id_policy="all")
        after = model_to_projection(new, id_policy="all")
        assert before != after
        if attribute == "value":
            assert "values=[0.1, 0.6, 0.3]" in after
            assert "values=[0.1, 0.3, 0.6]" in before
            assert "unit=RatioUnit.Fraction" in after
        else:
            assert _projected_components(before) == ["H2O", "MeOH", "EtOH"]
            assert _projected_components(after) == ["H2O", "EtOH", "MeOH"]


class TestAnUnorderedListIsNot:
    """``MaterialTemplate.phaseLabel`` is a list DEXPI does not order: its order is no change."""

    def test_only_equality_and_the_exact_state_see_it(self):
        old = _model()
        new = copy.deepcopy(old)
        new.conceptualModel.materialTemplates[0].phaseLabel = ["Vapour", "Liquid"]

        assert old != new  # pydantic equality compares every list in order
        assert model_digest(old) != model_digest(new)  # exact serialized state
        assert not id_diff(old, new).has_changes
        assert canonical_json_equality(old, new)
        assert model_to_projection(old, id_policy="all") == model_to_projection(
            new, id_policy="all"
        )

    def test_a_changed_member_still_is(self):
        old = _model()
        new = copy.deepcopy(old)
        new.conceptualModel.materialTemplates[0].phaseLabel = ["Liquid", "Solid"]
        [modified] = id_diff(old, new).modified_objects
        [change] = modified.changes
        assert (change.attribute_name, change.ordered) == ("phaseLabel", False)


def test_the_diff_json_keeps_a_reordered_reference_list_in_order():
    """Through dump -> validate -> dump, the order survives (it is the change)."""
    old = _model()
    new = copy.deepcopy(old)
    swap_components(new)
    payload = id_diff(old, new).model_dump(mode="json")
    [modified] = payload["modified_objects"]
    [change] = modified["changes"]
    assert change["ordered"] is True
    assert change["new_value"] == ["H2O", "EtOH", "MeOH"]
    assert json.loads(json.dumps(payload)) == payload
