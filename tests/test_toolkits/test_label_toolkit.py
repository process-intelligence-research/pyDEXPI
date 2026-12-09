"""Tests for label materialization from TextTemplates."""

import pytest

from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes.core import diagram
from pydexpi.pydexpi_classes.core.physicalQuantities import (
    LengthUnit,
    PressureAbsoluteUnit,
    PressureGaugeUnit,
)
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Chamber,
    ChamberFunctionClassification,
    EngineeringModel,
    MetaData,
    MultiLanguageString,
    PhysicalQuantity,
    PlantModel,
    QualifiedValue,
    SingleLanguageString,
    Tank,
    Undefined,
    VolumeUnit,
)
from pydexpi.toolkits import label_toolkit
from pydexpi.toolkits.quantity_units import QUANTITY_UNIT_ENUMS

VALUE = diagram.AttributeRepresentationType.VALUE
UNITS = diagram.AttributeRepresentationType.UNITS
VALUE_AND_UNITS = diagram.AttributeRepresentationType.VALUEANDUNITS


def _color():
    return diagram.Color(r=0, g=0, b=0)


def _text(text: str, template: diagram.TextTemplate | None = None) -> diagram.Text:
    return diagram.Text(
        alignment=diagram.TextAlignment.LEFTBOTTOM,
        color=_color(),
        font="Arial",
        position=diagram.Point(x=0.0, y=0.0),
        rotation=0.0,
        size=3.0,
        text=text,
        template=template,
    )


def _attribute_fragment(obj, attribute_name, representation_type=VALUE):
    return diagram.AttributeRepresentation(
        object=obj, attributeName=attribute_name, type=representation_type
    )


def _unresolved_fragment(attribute_name, representation_type=VALUE):
    """What the XML loader leaves when a fragment's ``Object`` reference does not resolve:
    the fragment, holding no object, and an ERROR in its registry."""
    return diagram.AttributeRepresentation.model_construct(
        object=None, attributeName=attribute_name, type=representation_type
    )


def _template(*fragments) -> diagram.TextTemplate:
    return diagram.TextTemplate(fragments=list(fragments))


def _model(tagged_items, groups) -> EngineeringModel:
    plant_model = PlantModel(taggedPlantItems=tagged_items, metaData=MetaData())
    return EngineeringModel(
        conceptualModel=plant_model,
        diagram=diagram.Diagram(
            represents=plant_model,
            groups=groups,
            backgroundColor=diagram.Color(r=255, g=255, b=255),
            maxX=100.0,
            maxY=100.0,
            minX=0.0,
            minY=0.0,
            name="test",
        ),
    )


def _labelled_tank(tag_name="T4711", label_text=None, template=None, label_class=diagram.Label):
    """A Tank plus a representation group carrying one label Text."""
    tank = Tank(tagName=tag_name)
    if template is None and label_text is None:
        template = _template(_attribute_fragment(tank, "TagName"))
    text = _text(tag_name if label_text is None else label_text, template)
    group = diagram.RepresentationGroup(
        represents=tank, groups=[label_class(elements=[text])], nodePositions=[]
    )
    return tank, text, group


class TestResolveAttributeField:
    def test_exact_camel_case_name(self):
        tank = Tank(tagName="T1")
        assert label_toolkit.resolve_attribute_field(tank, "tagName") == "tagName"

    def test_dexpi_pascal_case_name(self):
        """AttributeRepresentation.attributeName carries the XML spelling."""
        tank = Tank(tagName="T1")
        assert label_toolkit.resolve_attribute_field(tank, "TagName") == "tagName"

    def test_parenthesized_qualifier(self):
        """The reference drawing spells this one 'NominalCapacity(Volume)'."""
        tank = Tank(tagName="T1")
        assert (
            label_toolkit.resolve_attribute_field(tank, "NominalCapacity(Volume)")
            == "nominalCapacityVolume"
        )

    def test_unknown_name(self):
        assert label_toolkit.resolve_attribute_field(Tank(), "NotAnAttribute") is None


class TestRenderTextTemplate:
    def test_literal_and_attribute_fragments_concatenate(self):
        tank = Tank(tagName="T4711")
        template = _template(
            diagram.LiteralText(text="Tank "), _attribute_fragment(tank, "TagName")
        )
        assert label_toolkit.render_text_template(template) == "Tank T4711"

    def test_reads_current_state(self):
        tank = Tank(tagName="T4711")
        template = _template(_attribute_fragment(tank, "TagName"))
        tank.tagName = "T9999"
        assert label_toolkit.render_text_template(template) == "T9999"

    def test_unset_attribute_renders_empty(self):
        tank = Tank()
        template = _template(_attribute_fragment(tank, "TagName"))
        assert label_toolkit.render_text_template(template) == ""

    def test_undefined_sentinel_renders_empty(self):
        tank = Tank(tagName=Undefined())
        template = _template(_attribute_fragment(tank, "TagName"))
        assert label_toolkit.render_text_template(template) == ""

    def test_enum_renders_its_value(self):
        chamber = Chamber(chamberFunction=ChamberFunctionClassification.COOLING)
        template = _template(_attribute_fragment(chamber, "ChamberFunction"))
        assert label_toolkit.render_text_template(template) == "Cooling"

    def test_multi_language_string_is_flattened(self):
        chamber = Chamber(
            chamberDescription=MultiLanguageString(
                singleLanguageStrings=[SingleLanguageString(language="en", value="Upper chamber")]
            )
        )
        template = _template(_attribute_fragment(chamber, "ChamberDescription"))
        assert label_toolkit.render_text_template(template) == "Upper chamber"

    def test_none_for_absent_template(self):
        assert label_toolkit.render_text_template(None) is None

    def test_none_for_empty_template(self):
        assert label_toolkit.render_text_template(_template()) is None

    def test_none_for_unknown_attribute(self):
        template = _template(_attribute_fragment(Tank(), "NotAnAttribute"))
        assert label_toolkit.render_text_template(template) is None

    def test_none_for_contentless_fragment(self):
        """The Proteus parser emits bare TextTemplateFragments carrying no reference."""
        template = _template(diagram.TextTemplateFragment())
        assert label_toolkit.render_text_template(template) is None

    def test_none_for_a_fragment_holding_no_object(self):
        """There is nothing to read the attribute from; reading it raised AttributeError."""
        template = _template(diagram.LiteralText(text="Tank "), _unresolved_fragment("TagName"))
        assert label_toolkit.render_text_template(template) is None


class TestRenderPhysicalQuantity:
    def _pressure_template(self, representation_type, unit=PressureGaugeUnit.BAR):
        chamber = Chamber(
            upperLimitDesignPressure=PhysicalQuantity(unit=unit, value=60.0),
        )
        return chamber, _template(
            _attribute_fragment(chamber, "UpperLimitDesignPressure", representation_type)
        )

    def test_value_only(self):
        _, template = self._pressure_template(VALUE)
        assert label_toolkit.render_text_template(template) == "60"

    def test_value_and_units(self):
        _, template = self._pressure_template(VALUE_AND_UNITS)
        assert label_toolkit.render_text_template(template) == "60 barg"

    def test_units_only(self):
        _, template = self._pressure_template(UNITS)
        assert label_toolkit.render_text_template(template) == "barg"

    def test_absolute_pressure_is_distinguished_from_gauge(self):
        _, template = self._pressure_template(VALUE_AND_UNITS, PressureAbsoluteUnit.BAR)
        assert label_toolkit.render_text_template(template) == "60 bara"

    def test_non_integral_value_keeps_its_decimals(self):
        chamber = Chamber(
            upperLimitDesignPressure=PhysicalQuantity(unit=PressureGaugeUnit.BAR, value=-0.5)
        )
        template = _template(
            _attribute_fragment(chamber, "UpperLimitDesignPressure", VALUE_AND_UNITS)
        )
        assert label_toolkit.render_text_template(template) == "-0.5 barg"

    def test_value_representation_of_a_quantity_drops_the_unit(self):
        """The reference drawing writes "DN 800" as literal + value, no unit."""
        chamber = Chamber(nominalDiameter=PhysicalQuantity(unit=LengthUnit.MILLIMETRE, value=800.0))
        template = _template(
            diagram.LiteralText(text="DN "),
            _attribute_fragment(chamber, "NominalDiameter", VALUE),
        )
        assert label_toolkit.render_text_template(template) == "DN 800"

    def test_units_requested_from_a_non_quantity_is_refused(self):
        """Rendering the bare value would silently drop the unit the label shows."""
        tank = Tank(tagName="T4711")
        template = _template(_attribute_fragment(tank, "TagName", VALUE_AND_UNITS))
        assert label_toolkit.render_text_template(template) is None


class TestFindDependentTexts:
    def test_finds_the_label_for_the_named_attribute(self):
        tank, text, group = _labelled_tank()
        model = _model([tank], [group])
        assert label_toolkit.find_dependent_texts(model, tank, ["tagName"]) == [text]

    def test_matches_across_dexpi_and_python_spellings(self):
        tank, text, group = _labelled_tank()
        model = _model([tank], [group])
        assert label_toolkit.find_dependent_texts(model, tank, ["TagName"]) == [text]

    def test_ignores_other_attributes(self):
        tank, _, group = _labelled_tank()
        model = _model([tank], [group])
        assert label_toolkit.find_dependent_texts(model, tank, ["tagNameSuffix"]) == []

    def test_ignores_an_equal_but_distinct_object(self):
        """Two items with the same field values must not share each other's labels."""
        tank, _, group = _labelled_tank()
        other = Tank(tagName="T4711")
        model = _model([tank, other], [group])
        assert label_toolkit.find_dependent_texts(model, other, ["tagName"]) == []

    def test_model_without_a_diagram(self):
        tank = Tank(tagName="T4711")
        model = EngineeringModel(conceptualModel=PlantModel(taggedPlantItems=[tank]))
        assert label_toolkit.find_dependent_texts(model, tank, ["tagName"]) == []


class TestReferenceModel:
    """The renderer has to reproduce a real drawing's labels, or the safety gate
    turns the whole feature off for that drawing."""

    def test_renders_the_reference_drawing_faithfully(self, loaded_example_dexpi):
        templated = [
            text
            for text in label_toolkit.iter_texts(loaded_example_dexpi.diagram)
            if text.template is not None
        ]
        faithful = [
            text
            for text in templated
            if label_toolkit.render_text_template(text.template) == text.text
        ]
        assert len(templated) > 100
        # The remainder are labels whose TextStringFormatSpecification is itself
        # incomplete in the source XML ("66KL21-80" templated as
        # "PipingComponentName + '-'"); the gate leaves those untouched.
        assert len(faithful) / len(templated) > 0.9


@pytest.mark.parametrize(
    "attribute_name, expected",
    [
        ("TagName", "tagname"),
        ("tagName", "tagname"),
        ("NominalCapacity(Volume)", "nominalcapacityvolume"),
    ],
)
def test_attribute_name_normalization(attribute_name, expected):
    assert label_toolkit._normalize_attribute_name(attribute_name) == expected


# ---------------------------------------------------------------------------
# Building templates
# ---------------------------------------------------------------------------


class TestDefaultLabels:
    def test_a_description_shows_the_english_text_or_the_first_that_is_not_empty(self):
        """A Description is a MultiLanguageString, and a label shows one string of it: the
        one flattening every export uses."""
        from pydexpi.pydexpi_classes.pydexpi_classes import (
            Mixing,
            MultiLanguageString,
            SingleLanguageString,
        )

        def rendered(*entries) -> str:
            step = Mixing(
                identifier="M-1",
                description=MultiLanguageString(
                    singleLanguageStrings=[
                        SingleLanguageString(language=language, value=value)
                        for language, value in entries
                    ]
                ),
            )
            template = label_toolkit.build_text_template(
                step, [label_toolkit.FragmentSpec(attribute="Description")]
            )
            assert [fragment.attributeName for fragment in template.fragments] == ["Description"]
            return label_toolkit.render_text_template(template)

        assert rendered(("de", "Mischer"), ("en", "Mixer")) == "Mixer"
        assert rendered(("de", "Mischer"), ("en-GB", "Blender")) == "Blender"
        assert rendered(("de", ""), ("fr", "Melangeur")) == "Melangeur"
        assert rendered(("de", "Mischer")) == "Mischer"


class TestAttributeFragment:
    def test_the_dexpi_spelling_is_stored_whatever_the_caller_wrote(self):
        tank = Tank(tagName="T-1")
        for spelling in ("tagName", "TagName", "tag_name"):
            fragment = label_toolkit.attribute_fragment(tank, spelling)
            assert fragment.attributeName == "TagName"
            assert fragment.object is tank
            assert fragment.type == VALUE
        volume = label_toolkit.attribute_fragment(tank, "NominalCapacity(Volume)", UNITS)
        assert volume.attributeName == "NominalCapacityVolume"

    @pytest.mark.parametrize(
        ("attribute_name", "match"),
        [
            ("LineNumber", r"^Tank \(T-1\) has no attribute 'LineNumber' to show"),
            ("Nozzles", r"'Nozzles' of Tank \(T-1\) is a composition attribute"),
            ("ReferencedNotes", r"is a reference attribute"),
            ("id", r"'id' of Tank \(T-1\) is not a data attribute"),
        ],
    )
    def test_only_a_data_attribute_is_shown(self, attribute_name, match):
        with pytest.raises(ValueError, match=match):
            label_toolkit.attribute_fragment(Tank(tagName="T-1"), attribute_name)

    def test_units_on_a_string_would_stop_rendering_once_set(self):
        """The trap the check closes: unset, the fragment renders "" like any blank label;
        once set it renders None, and the label no longer shows anything."""
        tank = Tank()
        template = _template(_attribute_fragment(tank, "TagName", UNITS))
        assert label_toolkit.render_text_template(template) == ""
        tank.tagName = "T-1"
        assert label_toolkit.render_text_template(template) is None

        for representation_type in (UNITS, VALUE_AND_UNITS):
            with pytest.raises(ValueError, match="not a physical quantity, so it has no units"):
                label_toolkit.attribute_fragment(tank, "TagName", representation_type)

    def test_units_on_a_value_that_may_be_a_float_are_refused(self):
        """QualifiedValue.value is float | PhysicalQuantity, and its unit map lists it -- but a
        float under Units renders None, so only the field's every value type can decide."""
        assert "value" in QUANTITY_UNIT_ENUMS
        qualified = QualifiedValue(value=1.5)
        template = _template(_attribute_fragment(qualified, "Value", VALUE_AND_UNITS))
        assert label_toolkit.render_text_template(template) is None

        with pytest.raises(ValueError, match="not a physical quantity"):
            label_toolkit.attribute_fragment(qualified, "value", VALUE_AND_UNITS)
        assert label_toolkit.attribute_fragment(qualified, "value").type == VALUE

    def test_units_on_a_quantity_are_shown(self):
        tank = Tank(nominalCapacityVolume=PhysicalQuantity(value=50.0, unit=VolumeUnit.METRECUBED))
        template = diagram.TextTemplate(
            fragments=[
                label_toolkit.attribute_fragment(tank, "nominalCapacityVolume", VALUE_AND_UNITS)
            ]
        )
        assert label_toolkit.render_text_template(template) == "50 m³"


class TestBuildTextTemplate:
    def test_literals_and_attributes_in_order(self):
        tank = Tank(tagName="T-1")
        template = label_toolkit.build_text_template(
            tank,
            [
                label_toolkit.FragmentSpec(text="Tag "),
                label_toolkit.FragmentSpec(attribute="tagName"),
            ],
        )
        literal, attribute = template.fragments
        assert isinstance(literal, diagram.LiteralText) and literal.text == "Tag "
        assert attribute.attributeName == "TagName" and attribute.object is tank
        assert label_toolkit.render_text_template(template) == "Tag T-1"

    @pytest.mark.parametrize(
        ("fragments", "match"),
        [
            ([], "needs at least one fragment"),
            ([label_toolkit.FragmentSpec()], "exactly one of the two"),
            (
                [label_toolkit.FragmentSpec(text="a", attribute="TagName")],
                "exactly one of the two",
            ),
            ([label_toolkit.FragmentSpec(text="a", type=UNITS)], "has no units to show"),
            ([label_toolkit.FragmentSpec(attribute="Nozzles")], "composition attribute"),
        ],
    )
    def test_refuses_what_could_not_be_rendered(self, fragments, match):
        with pytest.raises(ValueError, match=match):
            label_toolkit.build_text_template(Tank(tagName="T-1"), fragments)


class TestFormattedFragments:
    """Decimals and a text for an empty value, kept in ``attributeName``."""

    @pytest.mark.parametrize(
        ("attribute_format", "stored"),
        [
            (label_toolkit.AttributeFormat(), "DesignPressure"),
            (label_toolkit.AttributeFormat(decimals=2), "DesignPressure|decimals=2"),
            (label_toolkit.AttributeFormat(empty_text="n/a"), "DesignPressure|empty=n/a"),
            (
                label_toolkit.AttributeFormat(decimals=0, empty_text="-"),
                "DesignPressure|decimals=0|empty=-",
            ),
            (
                label_toolkit.AttributeFormat(empty_text="50% | TBD\n"),
                "DesignPressure|empty=50%25 %7C TBD%0A",
            ),
            (
                label_toolkit.AttributeFormat(empty_text="ø n. v."),
                "DesignPressure|empty=ø n. v.",
            ),
        ],
    )
    def test_the_options_round_trip_through_the_name(self, attribute_format, stored):
        assert label_toolkit.format_attribute_name("DesignPressure", attribute_format) == stored
        assert label_toolkit.split_attribute_name(stored) == ("DesignPressure", attribute_format)

    def test_an_empty_text_of_nothing_is_no_option(self):
        name = label_toolkit.format_attribute_name(
            "TagName", label_toolkit.AttributeFormat(empty_text="")
        )
        assert name == "TagName"

    @pytest.mark.parametrize(
        "stored",
        [
            "TagName|colour=red",
            "TagName|decimals=2|decimals=3",
            "TagName|decimals",
            "TagName|decimals=-1",
            "TagName|decimals=11",
            "TagName|decimals=two",
            "TagName|",
        ],
    )
    def test_options_that_cannot_be_read_render_unknown(self, stored):
        tank = Tank(tagName="T-1")
        assert label_toolkit.split_attribute_name(stored) is None
        assert label_toolkit.resolve_attribute_field(tank, stored) is None
        assert label_toolkit.bare_attribute_name(stored) == stored
        template = _template(_attribute_fragment(tank, stored))
        assert label_toolkit.render_text_template(template) is None

    @pytest.mark.parametrize("decimals", [-1, 11, True, 1.5])
    def test_decimals_out_of_range_are_refused(self, decimals):
        with pytest.raises(ValueError, match="decimals must be"):
            label_toolkit.format_attribute_name(
                "TagName", label_toolkit.AttributeFormat(decimals=decimals)
            )

    def test_the_options_are_no_part_of_the_attribute(self):
        tank = Tank(tagName="T-1")
        stored = "NominalCapacity(Volume)|decimals=1"
        assert label_toolkit.resolve_attribute_field(tank, stored) == "nominalCapacityVolume"
        assert label_toolkit.bare_attribute_name(stored) == "NominalCapacity(Volume)"

    @pytest.mark.parametrize(
        ("value", "decimals", "representation_type", "expected"),
        [
            (60.0, 2, VALUE_AND_UNITS, "60.00 barg"),
            (2.675, 2, VALUE, "2.68"),
            (12.345, 0, VALUE, "12"),
            (-0.001, 1, VALUE_AND_UNITS, "0.0 barg"),
            (7.25, None, VALUE, "7.25"),
            (60.0, 2, UNITS, "barg"),
        ],
    )
    def test_decimals_fix_a_quantitys_value(self, value, decimals, representation_type, expected):
        chamber = Chamber(
            upperLimitDesignPressure=PhysicalQuantity(unit=PressureGaugeUnit.BAR, value=value)
        )
        name = label_toolkit.format_attribute_name(
            "UpperLimitDesignPressure", label_toolkit.AttributeFormat(decimals=decimals)
        )
        template = _template(_attribute_fragment(chamber, name, representation_type))
        assert label_toolkit.render_text_template(template) == expected

    def test_decimals_fix_a_plain_number_and_leave_a_string_alone(self):
        arrangement = pydexpi_classes.ColumnTraysArrangement(numberOfTrays=12)
        template = _template(_attribute_fragment(arrangement, "NumberOfTrays|decimals=1"))
        assert label_toolkit.render_text_template(template) == "12.0"

        tank = Tank(tagName="T-1")
        template = _template(_attribute_fragment(tank, "TagName|decimals=2"))
        assert label_toolkit.render_text_template(template) == "T-1"

    @pytest.mark.parametrize("unset", [None, Undefined(), ""])
    def test_the_empty_text_shows_while_the_attribute_is_unset_or_blank(self, unset):
        tank = Tank(tagName=unset)
        template = _template(
            diagram.LiteralText(text="Tag: "), _attribute_fragment(tank, "TagName|empty=TBD")
        )
        assert label_toolkit.render_text_template(template) == "Tag: TBD"

        tank.tagName = "T-1"
        assert label_toolkit.render_text_template(template) == "Tag: T-1"

    def test_an_unset_quantity_shows_the_empty_text_in_every_representation(self):
        chamber = Chamber()
        for representation_type in (VALUE, UNITS, VALUE_AND_UNITS):
            template = _template(
                _attribute_fragment(
                    chamber, "UpperLimitDesignPressure|decimals=1|empty=-", representation_type
                )
            )
            assert label_toolkit.render_text_template(template) == "-"


class TestFormattedAttributeFragment:
    def test_the_options_follow_the_dexpi_spelling(self):
        fragment = label_toolkit.attribute_fragment(
            Chamber(), "upperLimitDesignPressure", VALUE_AND_UNITS, decimals=2, empty_text="n/a"
        )
        assert fragment.attributeName == "UpperLimitDesignPressure|decimals=2|empty=n/a"

    def test_without_options_the_name_is_as_before(self):
        fragment = label_toolkit.attribute_fragment(Tank(tagName="T-1"), "tagName")
        assert fragment.attributeName == "TagName"

    @pytest.mark.parametrize(
        ("attribute_name", "representation_type", "decimals", "match"),
        [
            ("TagName", VALUE, 2, "never holds a number"),
            ("CylinderLength", UNITS, 2, "shown as its units"),
            ("CylinderLength", VALUE, 11, "decimals must be from 0 to 10"),
            ("TagName|decimals=2", VALUE, None, "is not an attribute name"),
        ],
    )
    def test_refuses_options_that_could_not_apply(
        self, attribute_name, representation_type, decimals, match
    ):
        with pytest.raises(ValueError, match=match):
            label_toolkit.attribute_fragment(
                Tank(tagName="T-1"), attribute_name, representation_type, decimals=decimals
            )

    @pytest.mark.parametrize(
        "spec",
        [
            label_toolkit.FragmentSpec(text="a", decimals=1),
            label_toolkit.FragmentSpec(text="a", empty_text="-"),
        ],
    )
    def test_a_literal_takes_no_options(self, spec):
        with pytest.raises(ValueError, match="shown as written"):
            label_toolkit.build_text_template(Tank(tagName="T-1"), [spec])


class TestCheckLabel:
    """``check_label``: a label's drawn text compared with its template's rendering (#47, #75)."""

    def test_a_label_without_template_is_not_checked(self):
        assert label_toolkit.check_label(_text("free text")) is None

    def test_current(self):
        _, text, _ = _labelled_tank("T4711")
        check = label_toolkit.check_label(text)
        assert check.status == label_toolkit.LabelStatus.CURRENT
        assert check.rendered == "T4711"
        assert check.text is text

    def test_stale_after_a_rename(self):
        tank, text, _ = _labelled_tank("T4711")
        tank.tagName = "T4712"
        check = label_toolkit.check_label(text)
        assert check.status == label_toolkit.LabelStatus.STALE
        assert check.rendered == "T4712"
        assert text.text == "T4711", "checking never changes the model"

    def test_stale_with_literals_the_text_has(self):
        tank = Tank(tagName="T1")
        template = _template(
            diagram.LiteralText(text="("),
            _attribute_fragment(tank, "TagName"),
            diagram.LiteralText(text=")"),
        )
        check = label_toolkit.check_label(_text("(T0)", template))
        assert check.status == label_toolkit.LabelStatus.STALE
        assert check.rendered == "(T1)"

    @pytest.mark.parametrize(
        "drawn",
        ["66KL21-80", "66KL21", "80/50"],
        ids=["characters after the last literal", "a literal missing", "no attribute at all"],
    )
    def test_lossy(self, drawn):
        """The reference P&ID's ``"66KL21-80"`` drawn from ``PipingComponentName + "-"``."""
        tank = Tank(tagName="66KL21")
        template = _template(_attribute_fragment(tank, "TagName"), diagram.LiteralText(text="-"))
        if drawn == "80/50":
            template = _template(diagram.LiteralText(text="/"))
        check = label_toolkit.check_label(_text(drawn, template))
        assert check.status == label_toolkit.LabelStatus.LOSSY
        assert check.rendered is not None

    def test_a_lossy_label_after_a_rename_is_lossy_and_stale(self):
        """``"66KL21-80"`` drawn from ``PipingComponentName + "-"``, then 66KL21 renamed (#75)."""
        tank = Tank(tagName="66KL21")
        template = _template(_attribute_fragment(tank, "TagName"), diagram.LiteralText(text="-"))
        text = _text("66KL21-80", template)
        assert label_toolkit.check_label(text).status == label_toolkit.LabelStatus.LOSSY
        tank.tagName = "66KL99"
        check = label_toolkit.check_label(text)
        assert check.status == label_toolkit.LabelStatus.LOSSY_STALE
        assert check.rendered == "66KL99-"
        assert text.text == "66KL21-80", "checking never changes the model"

    @pytest.mark.parametrize(
        ("fragments", "drawn", "status"),
        [
            # Any text between fragments and after the last; the first begins the text.
            (["attribute", "-", "other", "/"], "T1-80 V2/3", "lossy"),
            (["attribute", "-", "other", "/"], "T0-80 V2/3", "lossy-stale"),
            (["attribute", "-", "other", "/"], "T1-80 V9/3", "lossy-stale"),
            (["(", "attribute", ")"], "(T1) DN80", "lossy"),
            (["(", "attribute", ")"], "(T0) DN80", "lossy-stale"),
            # The template's literals are not there in order: no value to compare with.
            (["attribute", "-"], "T0", "lossy"),
            (["(", "attribute", ")"], "DN80 (T0)", "lossy"),
            # No attribute shown: nothing that could have changed.
            (["/"], "80/50", "lossy"),
            ([" = ", "/"], "DN = 25/50", "lossy"),
        ],
    )
    def test_lossy_and_stale_compares_the_values_shown(self, fragments, drawn, status):
        tank, other = Tank(tagName="T1"), Tank(tagName="V2")
        kinds = {
            "attribute": lambda: _attribute_fragment(tank, "TagName"),
            "other": lambda: _attribute_fragment(other, "TagName"),
        }
        template = _template(
            *(
                kinds[fragment]() if fragment in kinds else diagram.LiteralText(text=fragment)
                for fragment in fragments
            )
        )
        assert label_toolkit.check_label(_text(drawn, template)).status == status

    def test_unresolved(self):
        check = label_toolkit.check_label(_text("T1", _template(_unresolved_fragment("TagName"))))
        assert check.status == label_toolkit.LabelStatus.UNRESOLVED
        assert check.rendered is None

    @pytest.mark.parametrize(
        "template",
        [
            _template(),
            _template(diagram.TextTemplateFragment()),
            _template(_attribute_fragment(Tank(tagName="T1"), "NoSuchAttribute")),
        ],
        ids=["no fragments", "a bare fragment", "an attribute the object lacks"],
    )
    def test_unrenderable(self, template):
        check = label_toolkit.check_label(_text("T1", template))
        assert check.status == label_toolkit.LabelStatus.UNRENDERABLE
        assert check.rendered is None

    def test_check_labels_covers_every_templated_text_in_order(self):
        tank, text, group = _labelled_tank("T1")
        other, stale, other_group = _labelled_tank("T2")
        other.tagName = "T3"
        free = _text("no template")
        group.groups[0].elements.append(free)
        model = _model([tank, other], [group, other_group])
        checks = label_toolkit.check_labels(model)
        assert [(check.text, check.status) for check in checks] == [
            (text, label_toolkit.LabelStatus.CURRENT),
            (stale, label_toolkit.LabelStatus.STALE),
        ]

    def test_check_labels_of_a_model_without_diagram(self):
        assert label_toolkit.check_labels(EngineeringModel()) == []


class TestTemplateCanDraw:
    @pytest.mark.parametrize(
        ("fragments", "drawn", "expected"),
        [
            (["attribute"], "anything at all", True),
            (["attribute"], "", True),
            (["attribute", "-"], "66KL21-", True),
            (["attribute", "-"], "66KL21-80", False),
            (["-", "attribute"], "x-1", False),
            (["attribute", " ", "attribute"], "a b c", True),
            (["a.b"], "axb", False),
            (["attribute"], "two\nlines", True),
        ],
    )
    def test_literals_must_appear_in_order(self, fragments, drawn, expected):
        tank = Tank(tagName="T1")
        template = _template(
            *(
                _attribute_fragment(tank, "TagName")
                if fragment == "attribute"
                else diagram.LiteralText(text=fragment)
                for fragment in fragments
            )
        )
        assert label_toolkit.template_can_draw(template, drawn) is expected

    def test_an_unknown_fragment_draws_nothing_known(self):
        assert not label_toolkit.template_can_draw(_template(diagram.TextTemplateFragment()), "")
