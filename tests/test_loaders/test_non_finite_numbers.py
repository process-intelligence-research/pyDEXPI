"""A document may hold a NaN or an infinity, and the serializers keep it.

A DEXPI ``Double`` is an ``xsd:double``, whose value space includes ``NaN``, ``INF`` and
``-INF``. So a loaded model may hold one, and each way pyDEXPI writes a model has to give it back:
DEXPI XML in ``xsd:double``'s own spelling, JSON as the strings ``"NaN"``, ``"Infinity"`` and
``"-Infinity"``, which a strict parser reads -- or, on request, as the bare tokens Python reads
and pyDEXPI once wrote, which are no JSON. Either spelling loads as the same model.
``hashing.model_digest`` follows neither and is the same as before both changes, which a literal
digest pins here.
"""

from __future__ import annotations

import io
import json
import math
import typing
import warnings

import pytest
from lxml import etree

import pydexpi.hashing
from pydexpi.attribution import stamp_exported_model
from pydexpi.hashing import canonical_json_equality, canonical_json_hash, model_digest
from pydexpi.loaders.json_serializer import (
    NON_FINITE_TOKENS,
    JsonDeserializationElement,
    JsonSerializationElement,
    JsonSerializer,
    non_finite_token,
    number_fields,
)
from pydexpi.loaders.tree_ref_base import FormatConverter
from pydexpi.loaders.xml_serializer import (
    DexpiXmlDeserializationElement,
    DexpiXmlModelMetadata,
    DexpiXmlSerializationElement,
    DexpiXmlSerializer,
)
from pydexpi.pydexpi_classes import PyDexpiBaseModel, PyDexpiDataTypeBaseModel, pydexpi_classes
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Chamber,
    EngineeringModel,
    PhysicalQuantity,
    PhysicalQuantityVector,
    PlantModel,
    PressureGaugeUnit,
    QualifiedValue,
    Tank,
    TemperatureUnit,
)
from tests.test_roundtrip.helpers import (
    DEXPI_XML,
    FORMAT_PAIRS,
    JSON,
    WRITABLE_FORMATS,
    assert_stable_cross_format,
    assert_stable_roundtrip,
)

#: ``model_digest`` of :func:`holding`, computed before NaN and infinities were spelled as
#: strings (56ead799).
#: The same after the change to how a JSON document spells such a number.
DIGEST_BEFORE_642 = "2b82b84c98522a555677d9756dffa9e4aa7c531a8e72617f9b9c6f53ecd628e3"

#: ``model_digest`` of ``data/reference_pid.json`` as loaded, computed before the change to how
#: a JSON document spells such a number (697eb9a7). JSON keeps every id, so the digest of that
#: file is the same on every load.
REFERENCE_PID_DIGEST_BEFORE_682 = "f9c7728e4e977f03fc1604b2c16b72c405023ee3e28c11d9bba36ba5066d1ba4"


def holding() -> EngineeringModel:
    """A model as a document may hold it: a NaN, both infinities and a finite number."""
    chamber = Chamber(
        id="C1",
        upperLimitDesignPressure=PhysicalQuantity(value=math.nan, unit=PressureGaugeUnit.BAR),
        lowerLimitDesignPressure=PhysicalQuantity(value=-math.inf, unit=PressureGaugeUnit.BAR),
        upperLimitDesignTemperature=PhysicalQuantity(value=math.inf, unit=TemperatureUnit.KELVIN),
        lowerLimitDesignTemperature=PhysicalQuantity(value=1.5, unit=TemperatureUnit.KELVIN),
    )
    tank = Tank(id="T1", tagName="T-1", chambers=[chamber])
    return EngineeringModel(id="E1", conceptualModel=PlantModel(id="P1", taggedPlantItems=[tank]))


def strict_json(text: str):
    """Parse *text* as RFC 8259 JSON: the bare tokens Python also reads are an error."""

    def refuse(token: str):
        raise ValueError(f"{token} is not JSON")

    return json.loads(text, parse_constant=refuse)


def doubles(xml: str) -> list[str]:
    return [element.text for element in etree.fromstring(xml.encode()).iter("Double")]


def numbers(model: EngineeringModel) -> list[float]:
    (chamber,) = model.conceptualModel.taggedPlantItems[0].chambers
    return [
        chamber.upperLimitDesignPressure.value,
        chamber.lowerLimitDesignPressure.value,
        chamber.upperLimitDesignTemperature.value,
        chamber.lowerLimitDesignTemperature.value,
    ]


def assert_holds_the_same(model: EngineeringModel) -> None:
    nan, low, high, finite = numbers(model)
    assert math.isnan(nan)
    assert (low, high, finite) == (-math.inf, math.inf, 1.5)


class TestTheDigest:
    def test_it_is_what_it_was_before(self):
        """A stored ``base_hash`` of a model holding one keeps verifying."""
        assert model_digest(holding()) == DIGEST_BEFORE_642

    def test_a_model_and_its_copy_digest_alike(self):
        assert model_digest(holding()) == model_digest(holding())

    def test_the_hashes_do_not_follow_the_spelling_of_a_document(self):
        """Both serializers of ``pydexpi.hashing`` say which spelling they read, so that the
        default of ``JsonSerializer`` can change, as it did, without a digest moving."""
        assert JsonSerializer().non_finite == "strings"
        assert pydexpi.hashing._exact_serializer.non_finite == "constants"
        assert pydexpi.hashing._json_loader.non_finite == "constants"

    def test_the_digest_reads_the_numbers_themselves(self):
        chamber = holding().conceptualModel.taggedPlantItems[0].chambers[0]

        data = pydexpi.hashing._exact_serializer.model_to_dict(chamber)["data"]

        assert math.isnan(data["upperLimitDesignPressure"]["data"]["value"])
        assert data["lowerLimitDesignPressure"]["data"]["value"] == -math.inf

    @pytest.mark.parametrize("non_finite", ["strings", "constants"])
    def test_a_document_in_either_spelling_loads_to_the_same_digest(self, non_finite):
        """What a stored document is checked against does not depend on who wrote it."""
        model = stamp_exported_model(holding())
        text = JsonSerializer(non_finite=non_finite).export_to_string(model)

        loaded = JsonSerializer().load_from_string(text)

        assert model_digest(loaded) == model_digest(model)
        assert canonical_json_hash(loaded) == canonical_json_hash(model)


class TestTheReferencePid:
    """A P&ID that holds no such number is not touched by how one is spelled."""

    def test_its_json_is_byte_for_byte_what_the_other_spelling_writes(self, loaded_example_dexpi):
        written = JsonSerializer().export_to_bytes(loaded_example_dexpi)

        assert written == JsonSerializer(non_finite="constants").export_to_bytes(
            loaded_example_dexpi
        )
        strict_json(written.decode("utf-8"))

    def test_its_stored_json_digests_as_before(self, data_dir):
        serializer = JsonSerializer()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = serializer.load_from_string(
                (data_dir / "reference_pid.json").read_text(encoding="utf-8")
            )

        assert serializer.get_loading_errors() == []
        assert model_digest(model) == REFERENCE_PID_DIGEST_BEFORE_682
        assert model_digest(serializer.load_from_string(serializer.export_to_string(model))) == (
            REFERENCE_PID_DIGEST_BEFORE_682
        )


class TestXml:
    def test_it_is_written_as_xsd_double_spells_it(self):
        """``str(float)`` gives ``nan`` and ``inf``, which ``xsd:double`` does not have."""
        xml = DexpiXmlSerializer().export_to_string(holding())

        assert sorted(doubles(xml)) == ["-INF", "1.5", "INF", "NaN"]

    def test_the_document_is_valid_against_the_dexpi_schema(self, dexpi_xsd, tmp_path):
        DexpiXmlSerializer().save(holding(), tmp_path, "holding")

        DexpiXmlSerializer.validate_xml_schema(tmp_path / "holding.xml", dexpi_xsd)

    def test_the_spelling_python_gives_is_refused_by_the_schema(self, dexpi_xsd, tmp_path):
        """What pyDEXPI wrote before: the reason the writer changed."""
        xml = DexpiXmlSerializer().export_to_string(holding())
        for xsd, python in (("NaN", "nan"), ("-INF", "-inf"), ("INF", "inf")):
            xml = xml.replace(f"<Double>{xsd}</Double>", f"<Double>{python}</Double>")
        (tmp_path / "before.xml").write_text(xml, encoding="utf-8")

        with pytest.raises(etree.DocumentInvalid, match="is not a valid value of the atomic type"):
            DexpiXmlSerializer.validate_xml_schema(tmp_path / "before.xml", dexpi_xsd)

    @pytest.mark.parametrize(
        "spelling",
        [("NaN", "-INF", "INF"), ("nan", "-inf", "inf"), ("NaN", "-INF", "+INF")],
        ids=["xsd", "python", "xsd-1.1"],
    )
    def test_every_spelling_is_read(self, spelling):
        """A document pyDEXPI wrote before, with Python's spelling, still loads."""
        xml = DexpiXmlSerializer().export_to_string(holding())
        for written, read in zip(("NaN", "-INF", "INF"), spelling, strict=True):
            xml = xml.replace(f"<Double>{written}</Double>", f"<Double>{read}</Double>")

        serializer = DexpiXmlSerializer()
        loaded = serializer.load_from_string(xml)

        assert serializer.loader.error_registry.get_errors() == []
        assert_holds_the_same(loaded)
        assert model_digest(loaded) == model_digest(stamp_exported_model(holding()))

    @pytest.mark.parametrize("value", [0.0, -0.0, 1.5, 1e22, 1e-7, -273.15, 5e-324, 1.7e308])
    def test_a_finite_double_is_written_as_before(self, value):
        """Byte for byte: ``str`` is an ``xsd:double`` literal for every finite float."""
        model = holding()
        model.conceptualModel.taggedPlantItems[0].chambers[
            0
        ].lowerLimitDesignTemperature = PhysicalQuantity(value=value, unit=TemperatureUnit.KELVIN)

        assert str(value) in doubles(DexpiXmlSerializer().export_to_string(model))


class TestJson:
    def test_a_document_is_strict_json_by_default(self):
        """Every JSON document pyDEXPI writes is JSON: a strict parser, which
        ``JSON.parse`` is, refused the whole document over one bare ``NaN``."""
        text = JsonSerializer(indent=None).export_to_string(holding())

        strict_json(text)
        assert '"value": "NaN"' in text
        assert '"value": "-Infinity"' in text
        assert '"value": "Infinity"' in text
        assert '"value": 1.5' in text

    def test_naming_the_default_writes_the_same(self):
        model = holding()

        assert JsonSerializer(non_finite="strings").export_to_string(
            model
        ) == JsonSerializer().export_to_string(model)

    def test_constants_writes_the_tokens_python_reads(self):
        """What pyDEXPI wrote before, still to be had: lossless within pyDEXPI, and no
        JSON to a strict parser."""
        text = JsonSerializer(indent=None, non_finite="constants").export_to_string(holding())

        assert '"value": NaN' in text and '"value": -Infinity' in text
        with pytest.raises(ValueError, match="is not JSON"):
            strict_json(text)
        assert_holds_the_same(JsonSerializer().load_from_string(text))

    def test_a_document_without_such_a_number_is_byte_for_byte_the_same(self):
        """Only a document that holds one changed, and a strict reader could not open that."""
        model = holding()
        chamber = model.conceptualModel.taggedPlantItems[0].chambers[0]
        for name in (
            "upperLimitDesignPressure",
            "lowerLimitDesignPressure",
            "upperLimitDesignTemperature",
        ):
            setattr(chamber, name, None)

        assert JsonSerializer().export_to_string(model) == JsonSerializer(
            non_finite="constants"
        ).export_to_string(model)

    def test_every_way_of_writing_a_document_agrees(self, tmp_path):
        """``save``, ``export_to_bytes`` and ``export_to_stream`` are one writer."""
        model = stamp_exported_model(holding())
        serializer = JsonSerializer()
        stream = io.BytesIO()

        serializer.save(model, tmp_path, "holding")
        serializer.export_to_stream(model, stream)

        written = (tmp_path / "holding.json").read_bytes()
        assert written == serializer.export_to_bytes(model) == stream.getvalue()
        strict_json(written.decode("utf-8"))
        assert model_digest(serializer.load(tmp_path, "holding")) == model_digest(model)

    @pytest.mark.parametrize("non_finite", ["constants", "strings"])
    @pytest.mark.parametrize("strict", [True, False], ids=["strict", "lenient"])
    def test_either_spelling_is_read_back_by_any_serializer(self, non_finite, strict):
        """The field a token is read into is a number, so no reader needs telling."""
        text = JsonSerializer(non_finite=non_finite).export_to_string(holding())

        serializer = JsonSerializer(strict=strict)
        loaded = serializer.load_from_string(text)

        assert serializer.loader.error_registry.get_errors() == []
        assert_holds_the_same(loaded)
        assert model_digest(loaded) == model_digest(stamp_exported_model(holding()))

    def test_model_to_dict_spells_them_as_the_document_does(self):
        """A dict from the default serializer is one ``json.dumps`` writes strictly, which a
        web framework's JSON response requires."""
        chamber = holding().conceptualModel.taggedPlantItems[0].chambers[0]

        data = JsonSerializer(indent=None).model_to_dict(chamber)

        assert data["data"]["upperLimitDesignPressure"]["data"]["value"] == "NaN"
        assert data["data"]["lowerLimitDesignPressure"]["data"]["value"] == "-Infinity"
        json.dumps(data, allow_nan=False)

    def test_model_to_dict_with_constants_keeps_the_numbers(self):
        chamber = holding().conceptualModel.taggedPlantItems[0].chambers[0]

        data = JsonSerializer(indent=None, non_finite="constants").model_to_dict(chamber)["data"]

        assert math.isnan(data["upperLimitDesignPressure"]["data"]["value"])
        assert data["lowerLimitDesignPressure"]["data"]["value"] == -math.inf

    def test_another_spelling_is_refused(self):
        with pytest.raises(ValueError, match='non_finite must be "constants" or "strings"'):
            JsonSerializer(non_finite="null")

    @pytest.mark.parametrize(
        ("value", "token"),
        [(math.nan, "NaN"), (math.inf, "Infinity"), (-math.inf, "-Infinity")],
    )
    def test_the_tokens_are_the_ones_a_float_reads_back(self, value, token):
        assert non_finite_token(value) == token
        read = float(token)
        assert math.isnan(read) if math.isnan(value) else read == value


class TestRoundTrips:
    @pytest.mark.parametrize("fmt", WRITABLE_FORMATS, ids=lambda fmt: fmt.name)
    def test_a_model_holding_one_survives_a_round_trip(self, fmt):
        """Byte-identical re-export, and no difference to ``id_diff``: a NaN is not equal to
        itself, and the diff used to report every attribute holding one as modified."""
        model = holding()

        assert_stable_roundtrip(model, fmt, expected=stamp_exported_model(model))

    @pytest.mark.parametrize(
        ("source", "via"), FORMAT_PAIRS, ids=lambda fmt: getattr(fmt, "name", fmt)
    )
    def test_and_a_detour_through_the_other_format(self, source, via):
        assert_stable_cross_format(stamp_exported_model(holding()), source, via)

    def test_canonical_equality_agrees(self):
        model = stamp_exported_model(holding())
        for fmt in (DEXPI_XML, JSON):
            assert canonical_json_equality(model, fmt.load(fmt.export(model)))

    def test_the_direct_converter_keeps_it_too(self):
        """``pydexpi convert --fast`` builds no model, and goes through the same two writers."""
        xml = DexpiXmlSerializer().export_to_string(holding())

        as_json = (
            FormatConverter(JsonSerializationElement)
            .convert_deser_to_ser(DexpiXmlDeserializationElement.load_from_string(xml))
            .export_to_string()
        )
        back = (
            FormatConverter(lambda: DexpiXmlSerializationElement(metadata=DexpiXmlModelMetadata()))
            .convert_deser_to_ser(JsonDeserializationElement.load_from_string(as_json))
            .export_to_string()
        )

        strict_json(as_json)
        assert sorted(doubles(back)) == ["-INF", "1.5", "INF", "NaN"]
        assert_holds_the_same(JsonSerializer().load_from_string(as_json))


def to_xml_directly(json_text: str) -> str:
    """*json_text* as DEXPI XML by the route that builds no model."""
    return (
        FormatConverter(lambda: DexpiXmlSerializationElement(metadata=DexpiXmlModelMetadata()))
        .convert_deser_to_ser(JsonDeserializationElement.load_from_string(json_text))
        .export_to_string()
    )


class TestTheTokenIsReadByItsField:
    """A string in a JSON document is a number where its field holds numbers.

    Validation reads it so when a model is built. The direct converter builds none, and a
    string was all it had: it wrote the number to DEXPI XML as a ``<String>``.
    """

    @pytest.mark.parametrize("non_finite", ["strings", "constants"])
    def test_the_direct_route_writes_a_double_for_it(self, non_finite):
        """From either spelling: a ``<Double>`` in ``xsd:double``'s own, as the validated
        route writes."""
        model = stamp_exported_model(holding())
        text = JsonSerializer(non_finite=non_finite).export_to_string(model)

        direct = to_xml_directly(text)

        assert sorted(doubles(direct)) == ["-INF", "1.5", "INF", "NaN"]
        assert sorted(doubles(direct)) == sorted(
            doubles(DexpiXmlSerializer().export_to_string(model))
        )
        assert model_digest(DexpiXmlSerializer().load_from_string(direct)) == model_digest(model)

    def test_a_string_attribute_that_spells_a_token_stays_a_string(self):
        """``"NaN"`` is three letters in a tag name, on both routes and in both formats."""
        model = holding()
        model.conceptualModel.taggedPlantItems[0].tagName = "NaN"
        text = JsonSerializer().export_to_string(model)

        direct = etree.fromstring(to_xml_directly(text).encode())

        assert [element.text for element in direct.iter("String")].count("NaN") == 1
        assert sorted(element.text for element in direct.iter("Double")) == [
            "-INF",
            "1.5",
            "INF",
            "NaN",
        ]
        assert (
            JsonSerializer().load_from_string(text).conceptualModel.taggedPlantItems[0].tagName
            == "NaN"
        )

    def test_the_element_returns_the_number(self):
        quantity = JsonDeserializationElement(
            {"uri": PhysicalQuantity.uri, "data": {"value": "NaN", "unit": "PressureGaugeUnit.Bar"}}
        )
        vector = JsonDeserializationElement(
            {"uri": PhysicalQuantityVector.uri, "data": {"values": ["-Infinity", 1.5, "Infinity"]}}
        )
        qualified = JsonDeserializationElement(
            {"uri": QualifiedValue.uri, "data": {"value": "Infinity", "displayText": "Infinity"}}
        )

        assert math.isnan(quantity.get_data_attributes()["value"])
        assert quantity.get_data_attributes()["unit"] == "PressureGaugeUnit.Bar"
        assert vector.get_data_attributes()["values"] == [-math.inf, 1.5, math.inf]
        assert qualified.get_data_attributes() == {"value": math.inf, "displayText": "Infinity"}

    def test_only_the_three_tokens_are_read_here(self):
        """Another spelling pydantic takes for a float is validation's to read, or to refuse."""
        element = JsonDeserializationElement(
            {"uri": PhysicalQuantity.uri, "data": {"value": "nan", "unit": "inf"}}
        )

        assert {"NaN", "Infinity", "-Infinity"} == NON_FINITE_TOKENS
        assert element.get_data_attributes() == {"value": "nan", "unit": "inf"}

    def test_an_element_that_names_no_class_reads_no_token(self):
        element = JsonDeserializationElement({"uri": "garbage", "data": {"value": "NaN"}})

        assert element.get_data_attributes() == {"value": "NaN"}

    def test_the_fields_that_hold_numbers_are_the_ones_a_float_can_sit_in(self):
        """`number_fields` is what the element reads a token by. It has to name every field a
        float can sit in, whatever a regeneration adds, and none a string can."""

        def members(annotation) -> set:
            arguments = typing.get_args(annotation)
            if not arguments:
                return {annotation}
            return set().union(*(members(argument) for argument in arguments))

        generated = [
            cls
            for cls in vars(pydexpi_classes).values()
            if isinstance(cls, type)
            and issubclass(cls, (PyDexpiBaseModel, PyDexpiDataTypeBaseModel))
        ]
        expected = {
            cls.__name__: {
                name
                for name, annotation in typing.get_type_hints(cls).items()
                if name in cls.model_fields and float in members(annotation)
            }
            for cls in generated
        }

        assert {cls.__name__: set(number_fields(cls)) for cls in generated} == expected
        assert number_fields(PhysicalQuantity) == {"value"}
        assert number_fields(PhysicalQuantityVector) == {"values"}
        assert number_fields(QualifiedValue) == {"value"}
        assert number_fields(Tank) == frozenset()
