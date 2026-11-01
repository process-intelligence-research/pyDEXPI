"""The one decision table for turning a DEXPI value into a graph attribute.

Before this module the conversion existed four times and disagreed on `None`, `bool`, non-`str`
enums, `dict`/`list`, `datetime`, `MultiLanguageString` and blank strings. These tests are that
table, so a future change to any one export path has to move a row here rather than quietly
diverge again.
"""

import datetime
import enum
import json

import pytest

from pydexpi.pydexpi_classes.pydexpi_classes import (
    Color,
    MultiLanguageString,
    PhysicalQuantity,
    PressureGaugeUnit,
    SingleLanguageString,
    Undefined,
)
from pydexpi.toolkits.scalar_coercion import coerce_for_graph, flatten_multi_language_string


def _mls(*pairs: tuple[str, str]) -> MultiLanguageString:
    return MultiLanguageString(
        singleLanguageStrings=[
            SingleLanguageString(language=language, value=value) for language, value in pairs
        ]
    )


class _Level(enum.StrEnum):
    PROCESS = "process"


class _Count(enum.IntEnum):
    TWO = 2


class _Plain(enum.Enum):
    """A non-`str` enum, whose `str()` is `_Plain.RED` rather than its value."""

    RED = "red"


class TestOmitted:
    """`None` means *leave the key out*, not "store something empty".

    GraphML has no null and refuses one outright; Neo4j has no reason to store an empty string
    that means "absent". The three old implementations answered this three ways -- omit, `""`,
    and raise.
    """

    @pytest.mark.parametrize(
        "value",
        [None, Undefined(), "", "   ", "\n\t "],
        ids=["None", "Undefined", "empty", "spaces", "whitespace"],
    )
    def test_nothing_is_omitted(self, value):
        assert coerce_for_graph(value) is None

    def test_a_blank_string_is_omitted_rather_than_stored(self):
        """Measured consequence: 52 `tagNameSuffix = ''` and `*IdentificationCode = ''` keys
        disappear from the corpus exports. An empty tag suffix is not a tag suffix."""
        assert coerce_for_graph("") is None
        assert coerce_for_graph("  T-4711  ") == "T-4711"


class TestScalarsKeepTheirType:
    def test_bool_stays_bool(self):
        """The sharpest of the old divergences: the same attribute was a real `bool` on a GraphML
        node and the *string* `"true"` in Neo4j, so `WHERE n.flag = true` matched nothing there.
        Reachable today through `embed_shape_usage=True`, which puts `is_mirrored` on nodes."""
        assert coerce_for_graph(True) is True
        assert coerce_for_graph(False) is False

    @pytest.mark.parametrize("value", [0, 1, -7, 3.5, 0.0])
    def test_numbers_are_unchanged(self, value):
        assert coerce_for_graph(value) == value
        assert type(coerce_for_graph(value)) is type(value)

    def test_a_string_is_stripped(self):
        assert coerce_for_graph(" P-4711 ") == "P-4711"


class TestEnums:
    def test_a_str_enum_becomes_its_value(self):
        assert coerce_for_graph(_Level.PROCESS) == "process"
        assert type(coerce_for_graph(_Level.PROCESS)) is str

    def test_an_int_enum_keeps_an_int(self):
        assert coerce_for_graph(_Count.TWO) == 2
        assert type(coerce_for_graph(_Count.TWO)) is int

    def test_a_plain_enum_becomes_its_value_not_its_repr(self):
        """`str()` on a non-`str` enum gives `_Plain.RED`. Neo4j stored exactly that."""
        assert coerce_for_graph(_Plain.RED) == "red"

    def test_a_dexpi_enum_becomes_its_literal(self):
        assert coerce_for_graph(PressureGaugeUnit.BAR) == "Bar"


class TestDates:
    def test_a_datetime_is_iso_formatted(self):
        """Three answers before: passed through untouched by the graph loader (which then killed
        the GraphML export, because `normalize_graphml_attributes` refuses a datetime), space
        separated by Neo4j, ISO by provenance."""
        assert coerce_for_graph(datetime.datetime(1990, 10, 3)) == "1990-10-03T00:00:00"

    def test_a_date_is_iso_formatted(self):
        assert coerce_for_graph(datetime.date(1990, 10, 3)) == "1990-10-03"


class TestStructuredValues:
    def test_a_data_type_model_is_json(self):
        """Not a Python repr: `str()` of a pydantic model is not readable back by anything."""
        coerced = coerce_for_graph(Color(r=1, g=2, b=3))

        assert json.loads(coerced) == {"r": 1, "g": 2, "b": 3}

    def test_nested_values_recurse_through_the_same_table(self):
        """Not `model_dump(mode="json")`, which is the obvious choice and the wrong one: it
        renders this unit as `"PressureGaugeUnit.Bar"`, because `PhysicalQuantity.unit` is
        annotated with the *memberless* `PhysicalQuantityUnit` base (a known quirk) so pydantic
        cannot match the member. Recursing through `coerce_for_graph` gives the literal."""
        coerced = coerce_for_graph(PhysicalQuantity(value=60.0, unit=PressureGaugeUnit.BAR))

        assert json.loads(coerced) == {"unit": "Bar", "value": 60.0}

    def test_a_nested_datetime_is_iso_formatted_too(self):
        assert json.loads(coerce_for_graph({"when": datetime.datetime(1990, 10, 3)})) == {
            "when": "1990-10-03T00:00:00"
        }

    @pytest.mark.parametrize(
        ("value", "expected"),
        [({"a": 1}, {"a": 1}), ([1, 2], [1, 2]), ((1, 2), [1, 2])],
        ids=["dict", "list", "tuple"],
    )
    def test_containers_are_json_not_repr(self, value, expected):
        assert json.loads(coerce_for_graph(value)) == expected

    def test_a_set_does_not_recurse_forever(self):
        """`json.dumps` cannot serialise a set, so it calls `default=` -- this function -- with the
        same set. Without converting it here that is unbounded recursion, not a fallback."""
        assert json.loads(coerce_for_graph({"b", "a"})) == ["a", "b"]

    def test_a_set_exports_deterministically(self):
        """Sorted, so the same model does not produce two different documents."""
        assert coerce_for_graph({3, 1, 2}) == coerce_for_graph({2, 3, 1})


class TestMultiLanguageString:
    def test_it_is_flattened_to_readable_text(self):
        """`equipmentDescription` reached a node as a JSON blob while `drawingSubTitle` -- the same
        type -- reached `graph.graph` as readable text."""
        assert coerce_for_graph(_mls(("en", "Feed tank"))) == "Feed tank"

    def test_the_preferred_language_wins(self):
        value = _mls(("de", "Vorlagebehälter"), ("en", "Feed tank"))

        assert coerce_for_graph(value) == "Feed tank"
        assert flatten_multi_language_string(value, "de") == "Vorlagebehälter"

    def test_a_region_tag_satisfies_its_primary_subtag(self):
        assert flatten_multi_language_string(_mls(("en-US", "Feed tank")), "en") == "Feed tank"

    def test_an_absent_preferred_language_falls_back(self):
        assert flatten_multi_language_string(_mls(("nl", "Voorraadvat")), "en") == "Voorraadvat"

    def test_all_empty_is_omitted(self):
        assert coerce_for_graph(_mls(("en", "   "))) is None


class TestGraphMLBoundaryNoLongerFires:
    """The validation boundary and the coercion are different jobs, and stay separate.

    `graphml_export.normalize_graphml_attributes` refuses `datetime`, `dict`, `list` and `None`.
    With this helper upstream, nothing hands it any of them, so the refusal becomes unreachable in
    practice rather than being softened.
    """

    @pytest.mark.parametrize(
        "value",
        [datetime.datetime(1990, 10, 3), {"a": 1}, [1, 2], None, Undefined()],
        ids=["datetime", "dict", "list", "None", "Undefined"],
    )
    def test_everything_graphml_refuses_is_coerced_or_omitted(self, value):
        from pydexpi.exports.graphml_export import GRAPHML_SCALARS

        coerced = coerce_for_graph(value)

        assert coerced is None or type(coerced) in GRAPHML_SCALARS
