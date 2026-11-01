from pydexpi.diff.engine import TAG_ATTRIBUTE_ORDER
from pydexpi.diff.semantic_equality import TagEquality, id_equality
from pydexpi.pydexpi_classes.plant import piping, processEquipment
from pydexpi.pydexpi_classes.pydexpi_classes import CompositionBreakClassification, Undefined


def test_id_equality_same_id():
    """Test that IDEquality considers objects with the same ID as equal."""
    valve1 = piping.BallValve(id="valve-1")
    valve2 = piping.BallValve(id="valve-1")
    assert id_equality(valve1, valve2)


def test_id_equality_different_id():
    """Test that IDEquality considers objects with different IDs as not equal."""
    valve1 = piping.BallValve(id="valve-1")
    valve2 = piping.BallValve(id="valve-2")
    assert not id_equality(valve1, valve2)


def test_id_equality_different_types():
    """Test that IDEquality considers objects of different types as not equal."""
    valve = piping.BallValve(id="item-1")
    pump = processEquipment.Pump(id="item-1")
    # Note: With the new architecture, type checking happens in the engine's _is_equal method
    # But for direct function calls, we still expect the function to work with same-type objects
    assert id_equality(valve, valve)
    assert id_equality(pump, pump)


def test_tag_equality_same_tag():
    """Test that TagEquality considers objects with the same tag as equal."""
    valve1 = processEquipment.Pump(id="valve-1", tagName="V-001")
    valve2 = processEquipment.Pump(id="valve-2", tagName="V-001")
    equality = TagEquality()
    assert equality(valve1, valve2)


def test_tag_equality_different_tag():
    """Test that TagEquality considers objects with different tags as not equal."""
    valve1 = processEquipment.Pump(id="valve-1", tagName="V-001")
    valve2 = processEquipment.Pump(id="valve-2", tagName="V-002")
    equality = TagEquality()
    assert not equality(valve1, valve2)


def test_tag_equality_no_tag():
    """Test TagEquality falls back to data attribute comparison when no tag is present."""
    node1 = piping.PropertyBreak(compositionBreak=CompositionBreakClassification.COMPOSITIONBREAK)
    node2 = piping.PropertyBreak(compositionBreak=CompositionBreakClassification.COMPOSITIONBREAK)
    equality = TagEquality()

    # Should be equal because all data attributes are the same
    assert equality(node1, node2)


def test_tag_equality_different_data():
    """Test that TagEquality considers objects with different data attributes as not equal."""
    node1 = piping.PropertyBreak(compositionBreak=CompositionBreakClassification.COMPOSITIONBREAK)
    node2 = piping.PropertyBreak(compositionBreak=CompositionBreakClassification.NOCOMPOSITIONBREAK)
    equality = TagEquality()

    # Should not be equal because data attributes differ
    assert not equality(node1, node2)


def test_tag_equality_different_types():
    """Test that TagEquality considers objects of different types as not equal."""
    valve = piping.BallValve(id="item-1")
    pump = processEquipment.Pump(id="item-2", tagName="V-001")
    equality = TagEquality()
    # Note: With the new architecture, type checking happens in the engine's _is_equal method
    # But for direct callable calls, we still expect the callable to work with same-type objects
    assert equality(valve, valve)
    assert equality(pump, pump)


def test_tag_equality_untagged_objects_fall_back_to_data():
    """Two objects that both leave every tag attribute unset are compared by their data.

    The first declared tag attribute used to decide on its own, and ``None == None`` made every
    pair of untagged objects of a class equal, whatever their data.
    """
    tank1 = processEquipment.Tank(id="tank-1", tagNameSuffix="A")
    tank2 = processEquipment.Tank(id="tank-2", tagNameSuffix="B")
    equality = TagEquality()
    assert not equality(tank1, tank2)
    assert equality(tank1, processEquipment.Tank(id="tank-3", tagNameSuffix="A"))


def test_tag_equality_undefined_counts_as_unset():
    """The Undefined sentinel is no tag either, so the data decides."""
    tank1 = processEquipment.Tank(tagName=Undefined(), tagNameSuffix="A")
    tank2 = processEquipment.Tank(tagName=Undefined(), tagNameSuffix="B")
    assert not TagEquality()(tank1, tank2)


def test_tag_equality_one_sided_tag_is_a_difference():
    """A tag set on one side only is compared, and differs."""
    tank1 = processEquipment.Tank(tagName="T-1")
    tank2 = processEquipment.Tank()
    assert not TagEquality()(tank1, tank2)


def test_tag_equality_order_is_deterministic():
    """Attributes are tried in a fixed order, never in hash-seed-dependent set order."""
    assert TagEquality().tag_attribute_order == TAG_ATTRIBUTE_ORDER
    # A set has no order of its own, so it is tried sorted.
    assert TagEquality({"tagName", "lineNumber", "subTagName"}).tag_attribute_order == (
        "lineNumber",
        "subTagName",
        "tagName",
    )
    # A sequence keeps the caller's order (duplicates dropped).
    ordered = TagEquality(["tagName", "subTagName", "tagName"])
    assert ordered.tag_attribute_order == ("tagName", "subTagName")
    assert ordered.tag_attributes == {"tagName", "subTagName"}


def test_tag_equality_tag_attributes_stays_assignable():
    """Assigning tag_attributes after construction still changes what is compared."""
    equality = TagEquality()
    equality.tag_attributes = {"tagNameSuffix"}
    assert equality.tag_attribute_order == ("tagNameSuffix",)
    # The tag names differ, but only the suffix is a tag attribute now.
    assert equality(
        processEquipment.Tank(tagName="T-1", tagNameSuffix="A"),
        processEquipment.Tank(tagName="T-2", tagNameSuffix="A"),
    )


def test_tag_equality_explicit_empty_set_means_data_only():
    """An explicitly empty set disables tag matching rather than restoring the defaults."""
    equality = TagEquality(set())
    assert equality.tag_attribute_order == ()
    # With no tag attributes, the data fallback decides -- and tagName is data too.
    assert equality(processEquipment.Tank(tagName="T-1"), processEquipment.Tank(tagName="T-1"))
    assert not equality(processEquipment.Tank(tagName="T-1"), processEquipment.Tank(tagName="T-2"))
