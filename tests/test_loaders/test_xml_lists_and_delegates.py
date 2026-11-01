"""What DEXPI XML says that the loader did not read before.

- Repeated ``<Data>`` elements of one list property are one list: bpmn2dexpi writes each
  value of a ``PhysicalQuantityVector`` in its own ``<Data property="Values">``. A single-valued
  property still holds one value, and its repeats are still reported.
- A ``<Components>`` element holding ``<ObjectReference>`` s names objects composed elsewhere:
  read as references, as bpmn2dexpi writes ``Port.SubReference``.
- A delegated port (``SuperReference`` set) that omits its mandatory ``ConnectorReference`` takes
  part in its super port's connection: a lenient load gives it that one, with one WARNING per
  port; a strict load reports the omission and derives nothing.

The documents are written out in full here, so each test says exactly what the file holds.
"""

from __future__ import annotations

import warnings

import pytest

from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import Port, RatioUnit
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

IMPORTS = "".join(
    f'<Import prefix="{m}" source="https://data.dexpi.org/models/2.0.1/{m}.xml"/>'
    for m in ("Core", "Process")
)


def _document(steps: str = "", connections: str = "", materials: str = "") -> str:
    return (
        f'<Model name="t" uri="urn:t">{IMPORTS}'
        '<Object type="Core/EngineeringModel" id="Model">'
        '<Components property="ConceptualModel">'
        '<Object type="Process/ProcessModel" id="Process">'
        f'<Components property="ProcessSteps">{steps}</Components>'
        f'<Components property="ProcessConnections">{connections}</Components>'
        f"{materials}"
        "</Object></Components></Object></Model>"
    )


def _string(prop: str, value: str) -> str:
    return f'<Data property="{prop}"><String>{value}</String></Data>'


def _port(port_id: str, direction: str, *, connector: str | None, extra: str = "") -> str:
    reference = (
        f'<References property="ConnectorReference" objects="#{connector}"/>' if connector else ""
    )
    return (
        f'<Object type="Process/Process.MaterialPort" id="{port_id}">'
        f"{_string('Identifier', port_id)}"
        '<Data property="NominalDirection">'
        f'<DataReference data="Process/Enumerations.PortDirection.{direction}"/></Data>'
        f"{reference}{extra}</Object>"
    )


def _step(step_id: str, ports: str, sub_steps: str = "", extra: str = "") -> str:
    subs = f'<Components property="SubProcessSteps">{sub_steps}</Components>' if sub_steps else ""
    return (
        f'<Object type="Process/Process.ProcessStep" id="{step_id}">'
        f"{_string('Identifier', step_id)}"
        f'<Components property="Ports">{ports}</Components>{subs}{extra}</Object>'
    )


def _stream(stream_id: str, source: str, target: str) -> str:
    return (
        f'<Object type="Process/Process.Stream" id="{stream_id}">'
        f"{_string('Identifier', stream_id)}"
        f'<References property="Source" objects="#{source}"/>'
        f'<References property="Target" objects="#{target}"/></Object>'
    )


def _load(text: str, strict: bool):
    serializer = DexpiXmlSerializer(strict=strict)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = serializer.load_from_string(text)
    return model, serializer.loader.error_registry.get_errors()


def _by_id(model) -> dict:
    return {
        getattr(obj, "id", None): obj
        for obj in get_all_instances_in_model(model)
        if getattr(obj, "id", None)
    }


# ---------------------------------------------------------------------------
# Repeated <Data>
# ---------------------------------------------------------------------------

MATERIALS = (
    '<Components property="MaterialComponents">'
    + "".join(
        f'<Object type="Process/Process.PureMaterialComponent" id="{c}">'
        f"{_string('Identifier', c)}</Object>"
        for c in ("H2O", "MeOH", "EtOH")
    )
    + "</Components>"
    '<Components property="ListsOfMaterialComponents">'
    '<Object type="Process/Process.ListOfMaterialComponents" id="Components">'
    '<References property="Component" objects="#H2O #MeOH #EtOH"/></Object></Components>'
    '<Components property="MaterialTemplates">'
    '<Object type="Process/Process.MaterialTemplate" id="Template">'
    f"{_string('Identifier', 'T')}{_string('Label', 'T')}"
    '<Data property="Description"><AggregatedDataValue type="Core/DataTypes.MultiLanguageString">'
    '<Data property="SingleLanguageStrings">'
    '<AggregatedDataValue type="Core/DataTypes.SingleLanguageString">'
    f"{_string('Language', 'en')}{_string('Value', 'T')}</AggregatedDataValue></Data>"
    "</AggregatedDataValue></Data>"
    '<Data property="NumberOfMaterialComponents"><Integer>3</Integer></Data>'
    '<Data property="NumberOfPhases"><Integer>2</Integer></Data>'
    f"{_string('PhaseLabel', 'Liquid')}{_string('PhaseLabel', 'Vapour')}"
    '<References property="ListOfComponents" objects="#Components"/></Object></Components>'
    '<Components property="MaterialStates">'
    '<Object type="Process/Process.MaterialState" id="State">'
    # Identifier twice: single-valued, so the last is read and the first reported.
    f"{_string('Identifier', 'first')}{_string('Identifier', 'S')}"
    f"{_string('Label', 'S')}{_string('Description', 'S')}"
    '<Components property="State">'
    '<Object type="Process/Process.MaterialStateType" id="Total">'
    f"{_string('Identifier', 'Total')}{_string('Label', 'Total')}"
    '<Data property="Description"><AggregatedDataValue type="Core/DataTypes.MultiLanguageString">'
    '<Data property="SingleLanguageStrings">'
    '<AggregatedDataValue type="Core/DataTypes.SingleLanguageString">'
    f"{_string('Language', 'en')}{_string('Value', 'Total')}</AggregatedDataValue></Data>"
    '<Data property="SingleLanguageStrings">'
    '<AggregatedDataValue type="Core/DataTypes.SingleLanguageString">'
    f"{_string('Language', 'de')}{_string('Value', 'Gesamt')}</AggregatedDataValue></Data>"
    "</AggregatedDataValue></Data>"
    '<Components property="Composition">'
    '<Object type="Process/Process.Composition" id="Composition">'
    '<Components property="MoleFractions"><Object type="Core/QualifiedValue" id="Fractions">'
    '<Data property="Value">'
    '<AggregatedDataValue type="Core/PhysicalQuantities.PhysicalQuantityVector">'
    '<Data property="Unit"><DataReference data="Core/PhysicalQuantities.RatioUnit.Percent"/></Data>'
    '<Data property="Values"><Double>99.99</Double></Data>'
    '<Data property="Values"><Double>0.01</Double></Data>'
    '<Data property="Values"><Double>0</Double><Double>0</Double></Data>'
    "</AggregatedDataValue></Data></Object></Components>"
    "</Object></Components></Object></Components></Object></Components>"
)


class TestRepeatedData:
    @pytest.mark.parametrize("strict", [True, False])
    def test_a_list_field_reads_every_element_in_document_order(self, strict):
        model, _ = _load(_document(materials=MATERIALS), strict)
        objects = _by_id(model)
        vector = objects["Fractions"].value
        assert vector.values == [99.99, 0.01, 0.0, 0.0]  # was [0.0, 0.0]: the last element
        assert vector.unit is RatioUnit.PERCENT
        assert objects["Template"].phaseLabel == ["Liquid", "Vapour"]
        description = objects["Total"].description.singleLanguageStrings
        assert [(s.language, s.value) for s in description] == [("en", "Total"), ("de", "Gesamt")]

    def test_a_single_valued_field_reads_the_last_and_reports_the_rest(self):
        model, entries = _load(_document(materials=MATERIALS), False)
        assert _by_id(model)["State"].identifier == "S"
        [entry] = [e for e in entries if "<Data> elements" in e.message]
        assert entry.level == "error"
        assert "'identifier'" in entry.message and "given in 2 <Data> elements" in entry.message
        assert entry.content == '<Data property="Identifier"><String>first</String></Data>'

    def test_nothing_else_is_reported(self):
        _, entries = _load(_document(materials=MATERIALS), True)
        assert [e.message for e in entries if e.level != "info"] == [
            next(e.message for e in entries if "<Data> elements" in e.message)
        ]

    def test_json_round_trip_keeps_the_list(self):
        model, _ = _load(_document(materials=MATERIALS), True)
        again = JsonSerializer().load_from_string(JsonSerializer().export_to_string(model))
        assert _by_id(again)["Fractions"].value.values == [99.99, 0.01, 0.0, 0.0]


# ---------------------------------------------------------------------------
# <ObjectReference> in <Components>, and delegated ports
# ---------------------------------------------------------------------------


def _hierarchy(*, super_connector: bool = True, sub_reference: str = "") -> str:
    """Step A's port Pa is on stream S; sub-step B's Pb and sub-sub-step C's Pc delegate down.

    Neither delegate names a connector, as the CO2 terminal export's delegates do not.
    """
    pc = _port(
        "Pc", "Inlet", connector=None, extra='<References property="SuperReference" objects="#Pb"/>'
    )
    pb = _port(
        "Pb", "Inlet", connector=None, extra='<References property="SuperReference" objects="#Pa"/>'
    )
    pa = _port("Pa", "Inlet", connector="S" if super_connector else None, extra=sub_reference)
    c = _step("C", pc)
    b = _step("B", pb, sub_steps=c)
    a = _step("A", pa, sub_steps=b)
    z = _step("Z", _port("Pz", "Outlet", connector="S"))
    return _document(steps=a + z, connections=_stream("S", "Pz", "Pa"))


class TestObjectReferenceInComponents:
    SUB_REFERENCE = (
        '<Components property="SubReference"><ObjectReference object="#Pb"/></Components>'
    )

    def test_a_reference_field_reads_it(self):
        model, entries = _load(_hierarchy(sub_reference=self.SUB_REFERENCE), False)
        objects = _by_id(model)
        assert [port.id for port in objects["Pa"].subReference] == ["Pb"]
        assert objects["Pa"].subReference[0] is objects["Pb"]
        assert not [e for e in entries if "subReference" in e.message]

    def test_strict_reads_it_too(self):
        """Strict discards the connector-less Pb, so the reference -- read -- does not resolve."""
        _, entries = _load(_hierarchy(sub_reference=self.SUB_REFERENCE), True)
        [entry] = [e for e in entries if "subReference" in e.message]
        assert "Reference 'Pb' for attribute 'subReference' not found" in entry.message

    def test_any_other_field_reports_it(self):
        """Read as a reference wherever it is, so a composition given by reference is reported,
        not dropped silently."""
        extra = '<Components property="SubProcessSteps"><ObjectReference object="#B"/></Components>'
        text = _hierarchy().replace(
            '<Object type="Process/Process.ProcessStep" id="Z">',
            f'<Object type="Process/Process.ProcessStep" id="Z">{extra}',
        )
        model, entries = _load(text, False)
        assert _by_id(model)["Z"].subProcessSteps == []
        [entry] = [e for e in entries if "subProcessSteps" in e.message]
        assert entry.level == "warning"
        assert "is not a valid reference attribute" in entry.message


class TestDelegatedPorts:
    def test_lenient_gives_each_delegate_its_super_ports_connection(self):
        model, entries = _load(_hierarchy(), False)
        objects = _by_id(model)
        stream = objects["S"]
        assert objects["Pb"].connectorReference is stream
        assert objects["Pc"].connectorReference is stream
        # A delegate is never the connection's end.
        assert (stream.source.id, stream.target.id) == ("Pz", "Pa")
        derived = [e for e in entries if "delegates to super port" in e.message]
        assert sorted(e.object_id for e in derived) == ["Pb", "Pc"]
        assert all(e.level == "warning" for e in derived)
        assert all("'S'" in e.message for e in derived)
        # Nothing else is reported for them: the omission is the warning.
        assert not [
            e
            for e in entries
            if e.object_id in ("Pb", "Pc") and "delegates to super port" not in e.message
        ]

    @pytest.mark.parametrize("delegate_first", [False, True])
    def test_a_chain_is_climbed_until_a_connection(self, delegate_first):
        """Pc's super port Pb has no connection of its own in the file; Pa has one.

        The path names the port whose connection the document states, however the ports are
        visited: whether Pb was derived first (nested, as in `_hierarchy`) or Pc is on a step
        listed before Pb's, so that Pc is derived while Pb is still underived.
        """
        if delegate_first:
            pc = _port(
                "Pc",
                "Inlet",
                connector=None,
                extra='<References property="SuperReference" objects="#Pb"/>',
            )
            pb = _port(
                "Pb",
                "Inlet",
                connector=None,
                extra='<References property="SuperReference" objects="#Pa"/>',
            )
            a = _step("A", _port("Pa", "Inlet", connector="S"), sub_steps=_step("B", pb))
            z = _step("Z", _port("Pz", "Outlet", connector="S"))
            text = _document(steps=_step("C", pc) + a + z, connections=_stream("S", "Pz", "Pa"))
        else:
            text = _hierarchy(super_connector=True)
        model, entries = _load(text, False)
        [chained] = [e for e in entries if e.object_id == "Pc" and "super port" in e.message]
        assert "super port 'Pb' -> 'Pa'," in chained.message and "'S'" in chained.message
        [direct] = [e for e in entries if e.object_id == "Pb" and "super port" in e.message]
        assert "super port 'Pa'," in direct.message
        assert _by_id(model)["Pc"].connectorReference is _by_id(model)["S"]
        assert _by_id(model)["Pb"].connectorReference is _by_id(model)["S"]

    def test_a_delegate_rebuilt_without_an_unusable_value_is_still_derived(self):
        """Pb also carries a Description the model cannot represent, so the loader rebuilds it
        without that value (`_compose_without_unusable_values`) rather than through the
        missing-attributes path. Its connection is derived and reported all the same."""
        text = _hierarchy().replace(
            '<References property="SuperReference" objects="#Pa"/>',
            '<References property="SuperReference" objects="#Pa"/>'
            f"{_string('Description', 'plain')}",
        )
        model, entries = _load(text, False)
        objects = _by_id(model)
        assert objects["Pb"].connectorReference is objects["S"]
        pb = [e for e in entries if e.object_id == "Pb"]
        assert any("delegates to super port 'Pa'," in e.message for e in pb)
        assert any("cannot represent" in e.message for e in pb)

    def test_no_connection_up_the_chain_is_an_error(self):
        model, entries = _load(_hierarchy(super_connector=False), False)
        objects = _by_id(model)
        assert objects["Pb"].__dict__.get("connectorReference") is None
        errors = [e for e in entries if "none of its super ports" in e.message]
        assert sorted(e.object_id for e in errors) == ["Pb", "Pc"]
        assert all(e.level == "error" for e in errors)

    def test_strict_derives_nothing_and_says_why(self):
        model, entries = _load(_hierarchy(), True)
        assert not isinstance(_by_id(model).get("Pb"), Port)  # discarded, as any object would be
        missing = [e for e in entries if "It is a delegated port" in e.message]
        assert sorted(e.object_id for e in missing) == ["Pb", "Pc"]
        assert all(e.level == "error" for e in missing)
        assert not [e for e in entries if "delegates to super port" in e.message]
