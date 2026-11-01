"""``process_materials``: the lengths of one composition's fraction vectors, and the fractions
no template orders.

The pairing walks themselves -- which templates a state is read against, and where they
disagree -- are held through the rules that read them (``test_process_rules.py``). What is here
is two definitions: ``fraction_lengths`` with ``lengths_disagree``, which
``pydexpi_composition_fraction_vector_lengths`` reports by, and
``unordered_fractions``, which ``pydexpi_process_fractions_read_against_template`` reports.
"""

import pytest

from pydexpi.pydexpi_classes.pydexpi_classes import (
    Composition,
    PhysicalQuantityVector,
    QualifiedValue,
    RatioUnit,
    Undefined,
)
from pydexpi.toolkits.process_materials import (
    FRACTION_ATTRIBUTES,
    ONE_LENGTH,
    describe_lengths,
    fraction_lengths,
    lengths_disagree,
    unordered_fractions,
)
from tests.fixtures import find, load_fixture


def _values(*vectors) -> list[QualifiedValue]:
    return [
        QualifiedValue(
            value=PhysicalQuantityVector(values=list(vector), unit=RatioUnit.PERCENT)
            if vector is not None
            else Undefined()
        )
        for vector in vectors
    ]


def _composition(mass=(), mole=()) -> Composition:
    return Composition(massFractions=_values(*mass), moleFractions=_values(*mole))


class TestFractionLengths:
    def test_every_vector_in_field_order_by_property_and_position(self):
        assert FRACTION_ATTRIBUTES == ("massFractions", "moleFractions")
        composition = _composition(mass=[[40, 60]], mole=[[50, 50], [20, 30, 50]])

        assert fraction_lengths(composition) == [
            ("massFractions", 0, 2),
            ("moleFractions", 0, 2),
            ("moleFractions", 1, 3),
        ]

    def test_a_value_that_is_no_vector_has_no_length_and_keeps_its_place(self):
        """An ``Undefined`` value is left out, and the vector after it is still position 1."""
        composition = _composition(mole=[None, [20, 30, 50]])

        assert fraction_lengths(composition) == [("moleFractions", 1, 3)]

    def test_a_fraction_not_known_is_a_value_of_its_vector(self):
        composition = Composition(
            moleFractions=[
                QualifiedValue(
                    value=PhysicalQuantityVector(values=[20.0, Undefined()], unit=RatioUnit.PERCENT)
                )
            ]
        )

        assert fraction_lengths(composition) == [("moleFractions", 0, 2)]

    def test_values_stand_in_for_what_the_composition_holds_for_that_property(self):
        """How a caller asks about a change it has not made: the new values of one property
        beside what the composition keeps for the other."""
        composition = _composition(mass=[[40, 60]], mole=[[50, 50]])
        new = _values([20, 30, 50])

        assert fraction_lengths(composition, values={"moleFractions": new}) == [
            ("massFractions", 0, 2),
            ("moleFractions", 0, 3),
        ]
        assert fraction_lengths(composition, values={"moleFractions": []}) == [
            ("massFractions", 0, 2)
        ]
        # The composition is read, never changed.
        assert fraction_lengths(composition) == [("massFractions", 0, 2), ("moleFractions", 0, 2)]

    def test_values_alone_describe_a_composition_not_built_yet(self):
        assert fraction_lengths(values={"massFractions": _values([1, 99])}) == [
            ("massFractions", 0, 2)
        ]
        assert fraction_lengths() == []


@pytest.mark.parametrize(
    ("lengths", "disagree"),
    [
        ([], False),
        ([("moleFractions", 0, 3)], False),
        ([("massFractions", 0, 2), ("moleFractions", 0, 2)], False),
        ([("massFractions", 0, 2), ("moleFractions", 0, 3)], True),
        ([("moleFractions", 0, 2), ("moleFractions", 1, 3)], True),
    ],
    ids=["none", "one", "equal", "mass-and-mole", "one-property"],
)
def test_lengths_disagree(lengths, disagree):
    assert lengths_disagree(lengths) is disagree


def test_describe_lengths_names_each_vector():
    assert describe_lengths([]) == ""
    assert describe_lengths([("moleFractions", 0, 1)]) == "moleFractions[0] has 1 value"
    assert describe_lengths([("massFractions", 0, 2), ("moleFractions", 0, 3)]) == (
        "massFractions[0] has 2 values and moleFractions[0] has 3 values"
    )
    assert describe_lengths(
        [("massFractions", 0, 2), ("moleFractions", 0, 3), ("moleFractions", 1, 2)]
    ) == (
        "massFractions[0] has 2 values, moleFractions[0] has 3 values and "
        "moleFractions[1] has 2 values"
    )
    assert "same number of values" in ONE_LENGTH


class TestUnorderedFractions:
    """MS-1 holds two mole fraction vectors and is read against MT-1 through F-1."""

    @pytest.fixture
    def bfd(self):
        return load_fixture("process_document")

    def _unordered(self, model):
        return unordered_fractions(model.conceptualModel, find(model, "MS-1"))

    def test_a_state_read_against_a_template_has_none(self, bfd):
        assert self._unordered(bfd) == []

    def test_every_vector_of_a_state_no_stream_references(self, bfd):
        find(bfd, "F-1").materialStateReference = None

        vectors = self._unordered(bfd)

        assert [vector.state_type.identifier for vector in vectors] == ["Liquid", "Overall"]
        assert [vector.attribute for vector in vectors] == ["moleFractions"] * 2

    def test_a_stream_that_names_no_template_orders_nothing(self, bfd):
        find(bfd, "F-1").materialTemplateReference = None

        assert len(self._unordered(bfd)) == 2

    def test_a_template_on_a_port_orders_them(self, bfd):
        stream = find(bfd, "F-1")
        stream.target.materialTemplateReference = stream.materialTemplateReference
        stream.materialTemplateReference = None

        assert self._unordered(bfd) == []

    def test_a_template_without_its_list_orders_nothing(self, bfd):
        """A lenient load keeps a template whose required list did not resolve."""
        find(bfd, "MT-1").__dict__["listOfComponents"] = None

        assert len(self._unordered(bfd)) == 2

    def test_a_value_that_is_no_vector_is_not_counted(self, bfd):
        find(bfd, "F-1").materialStateReference = None
        find(bfd, "Liquid").composition.moleFractions[0].value = Undefined()

        assert [vector.state_type.identifier for vector in self._unordered(bfd)] == ["Overall"]
