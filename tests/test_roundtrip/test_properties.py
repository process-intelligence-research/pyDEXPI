"""Property-based round-trip tests over generated pyDEXPI models.

The example-based tests in this package check documents someone thought to
write down. A misdeclared field on one of several hundred Pydantic classes
is exactly what that misses, so these tests
search instead of enumerate.

Strategy scope is deliberately narrow: generated subtrees
are ``PipingNetworkSegment`` and ``Equipment``, composed into a minimal
``EngineeringModel``, rather than arbitrary models. Narrow strategies that
actually shrink to readable counterexamples are worth more than broad ones that
mostly generate models the domain toolkits would never build. Widen as they
stabilise.

Run a deeper search than the default with hypothesis' own flag::

    pytest tests/test_roundtrip --hypothesis-profile=thorough

which is the "few thousand examples" run the issue's verification section asks
for. The default profile is sized to keep a full ``./scripts/test`` run brisk.
"""

from __future__ import annotations

import pytest
from hypothesis import given, strategies as st

from pydexpi.pydexpi_classes.plant import piping, processEquipment
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, MetaData, PlantModel
from tests.test_roundtrip.helpers import (
    FORMAT_PAIRS,
    WRITABLE_FORMATS,
    Format,
    assert_stable_cross_format,
    assert_stable_roundtrip,
)

FORMAT_IDS = [fmt.name for fmt in WRITABLE_FORMATS]
PAIR_IDS = [f"{source.name}-via-{via.name}" for source, via in FORMAT_PAIRS]

#: The ``default`` and ``thorough`` hypothesis profiles are registered in
#: ``tests/conftest.py``, along with the reasoning behind their example counts --
#: profiles must exist before ``pytest_configure`` resolves ``--hypothesis-profile``,
#: which is earlier than this module is imported.

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

#: The C0 control characters XML 1.0 cannot represent in any form -- everything below
#: U+0020 except TAB, LF and CR. Kept deliberately parallel to
#: ``pydexpi.loaders.xml_serializer._XML_UNREPRESENTABLE_CHARS``: the serializer now
#: raises on exactly these, so the strategy must not generate them. They can
#: never be re-admitted, because XML has no escaped form for them -- unlike ``\r``,
#: which was excluded here only while the XML writer silently lost it.
XML_UNREPRESENTABLE_CHARS = "".join(
    chr(code_point) for code_point in [*range(0x09), 0x0B, 0x0C, *range(0x0E, 0x20)]
)

#: Text that both serializers carry losslessly: everything UTF-8 can encode except
#: surrogates, which cannot be encoded at all, and the C0 controls above. TAB, LF and
#: CR are all in scope; so are DEL and the C1 block, which XML 1.0 permits and which
#: round-trip unchanged.
xml_safe_text = st.text(
    alphabet=st.characters(
        codec="utf-8",
        exclude_categories=("Cs",),
        exclude_characters=XML_UNREPRESENTABLE_CHARS,
    ),
    max_size=30,
)

#: Two-node in-line piping items, enough variety to cover several branches of the
#: class hierarchy without turning the strategy into a catalogue.
VALVE_CLASSES = [
    piping.BallValve,
    piping.GateValve,
    piping.GlobeValve,
    piping.CheckValve,
    piping.ButterflyValve,
    piping.PlugValve,
    piping.NeedleValve,
]

EQUIPMENT_CLASSES = [
    processEquipment.Tank,
    processEquipment.Vessel,
    processEquipment.CentrifugalPump,
    processEquipment.ReciprocatingPump,
]


@st.composite
def piping_network_segments(draw) -> piping.PipingNetworkSegment:
    """Build a connected segment of alternating pipes and valves.

    Wired by the ``IN_NODE_0_OUT_NODE_1`` convention -- pipe ``i`` from valve ``i - 1``'s out
    node (1) to valve ``i``'s in node (0), the first pipe's source open, the segment ending on
    the last valve's out node -- so that a counterexample is a model a user could plausibly
    have.
    """
    item_count = draw(st.integers(min_value=1, max_value=4))
    valve_classes = draw(
        st.lists(st.sampled_from(VALVE_CLASSES), min_size=item_count, max_size=item_count)
    )
    valves = [
        valve_class(nodes=[piping.PipingNode(), piping.PipingNode()])
        for valve_class in valve_classes
    ]
    pipes = [piping.Pipe() for _ in range(item_count)]
    for index, pipe in enumerate(pipes):
        if index > 0:
            pipe.sourceItem = valves[index - 1]
            pipe.sourceNode = valves[index - 1].nodes[1]
        pipe.targetItem = valves[index]
        pipe.targetNode = valves[index].nodes[0]
    return piping.PipingNetworkSegment(
        items=valves,
        connections=pipes,
        targetItem=valves[-1],
        targetNode=valves[-1].nodes[1],
    )


@st.composite
def equipment(draw) -> processEquipment.ProcessEquipment:
    """Build a tagged plant item with a generated tag and nozzle count."""
    equipment_class = draw(st.sampled_from(EQUIPMENT_CLASSES))
    nozzle_count = draw(st.integers(min_value=0, max_value=3))
    return equipment_class(
        tagName=draw(xml_safe_text),
        nozzles=[processEquipment.Nozzle() for _ in range(nozzle_count)],
    )


@st.composite
def engineering_models(draw) -> EngineeringModel:
    """Compose generated subtrees into a minimal engineering model."""
    segments = draw(st.lists(piping_network_segments(), min_size=0, max_size=2))
    tagged_items = draw(st.lists(equipment(), min_size=0, max_size=2))
    plant_model = PlantModel(
        pipingNetworkSystems=[piping.PipingNetworkSystem(segments=[s]) for s in segments],
        taggedPlantItems=tagged_items,
        metaData=MetaData(),
    )
    return EngineeringModel(
        conceptualModel=plant_model,
        exportDateTime=draw(st.datetimes()),
        originatingSystemName=draw(xml_safe_text),
        originatingSystemVendorName=draw(xml_safe_text),
        originatingSystemVersion=draw(xml_safe_text),
    )


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", WRITABLE_FORMATS, ids=FORMAT_IDS)
@given(segment=piping_network_segments())
def test_generated_segment_roundtrip_is_stable(fmt: Format, segment):
    """Any generated piping network segment round-trips unchanged.

    Serializing a subtree rather than a whole model keeps the counterexample
    small when this fails, which is the difference between a usable bug report
    and a 2 MB diff.
    """
    assert_stable_roundtrip(segment, fmt)


@pytest.mark.parametrize("fmt", WRITABLE_FORMATS, ids=FORMAT_IDS)
@given(item=equipment())
def test_generated_equipment_roundtrip_is_stable(fmt: Format, item):
    """Any generated tagged plant item round-trips unchanged."""
    assert_stable_roundtrip(item, fmt)


@pytest.mark.parametrize("fmt", WRITABLE_FORMATS, ids=FORMAT_IDS)
@given(model=engineering_models())
def test_generated_model_roundtrip_is_stable(fmt: Format, model: EngineeringModel):
    """Any generated engineering model round-trips unchanged."""
    assert_stable_roundtrip(model, fmt)


@pytest.mark.parametrize(("source", "via"), FORMAT_PAIRS, ids=PAIR_IDS)
@given(model=engineering_models())
def test_generated_model_cross_format_roundtrip_is_stable(
    source: Format, via: Format, model: EngineeringModel
):
    """Any generated engineering model survives the cross-format detour."""
    assert_stable_cross_format(model, source, via)
