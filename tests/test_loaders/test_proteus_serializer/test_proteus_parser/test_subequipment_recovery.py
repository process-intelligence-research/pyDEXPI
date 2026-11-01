"""Equipment whose sub-equipment cannot be attached is kept, not dropped.

COMOS exports nest a pump's motor as ``<Equipment ComponentClass="Converter">`` under the
pump. ``Pump`` has no field for a generic ``ProcessEquipment``, and the resulting
error used to drop the pump, its nozzles and the motor. The fixtures below are synthetic.
"""

from __future__ import annotations

import collections

import pytest
from lxml import etree

from pydexpi.loaders.error_registry import ErrorLevels
from pydexpi.loaders.proteus_serializer.proteus_parser import parser_modules
from pydexpi.loaders.proteus_serializer.proteus_parser.core import ProteusLoader
from pydexpi.loaders.proteus_serializer.proteus_parser.parser_factory import ParserFactory
from pydexpi.loaders.proteus_serializer.proteus_parser.parsing_utils import (
    NoSuitableFieldError,
    add_by_inferring_type,
)
from pydexpi.pydexpi_classes.plant import processEquipment
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

HEADER = (
    '<?xml version="1.0" encoding="UTF-8"?>\n<PlantModel>\n'
    '<PlantInformation SchemaVersion="4.1.1" Application="Dexpi" ApplicationVersion="1.3" '
    'OriginatingSystem="Test" OriginatingSystemVendor="Test" OriginatingSystemVersion="1" '
    'Date="2026-09-30" Time="00:00:00" Is3D="no" Units="mm" Discipline="PID"/>\n'
)


def _nozzle(nozzle_id: str) -> str:
    return (
        f'<Nozzle ID="{nozzle_id}" ComponentClass="Nozzle"><ConnectionPoints NumPoints="2">'
        f'<Node ID="{nozzle_id}_0" Name="Origin"><Position><Location X="0" Y="0" Z="0"/>'
        '<Axis X="0" Y="0" Z="1"/><Reference X="1" Y="0" Z="0"/></Position></Node>'
        f'<Node ID="{nozzle_id}_1" Name="0.DI1" Type="process"><Position><Location X="-5" Y="0" Z="0"/>'
        '<Axis X="0" Y="0" Z="1"/><Reference X="1" Y="0" Z="0"/></Position></Node>'
        "</ConnectionPoints></Nozzle>"
    )


PUMP_WITH_MOTOR = (
    HEADER + '<Equipment ID="EQ_PUMP" TagName="P1" ComponentClass="Pump">'
    '<Equipment ID="EQ_MOTOR" TagName="M1" ComponentClass="Converter"/>'
    + _nozzle("NZ_IN")
    + "</Equipment>\n</PlantModel>"
)
PUMP_WITHOUT_MOTOR = PUMP_WITH_MOTOR.replace(
    '<Equipment ID="EQ_MOTOR" TagName="M1" ComponentClass="Converter"/>', ""
)
NESTED = (
    HEADER + '<Equipment ID="EQ_PUMP" TagName="P1" ComponentClass="Pump">'
    '<Equipment ID="EQ_MOTOR" TagName="M1" ComponentClass="Converter">'
    '<Equipment ID="EQ_COUPLING" TagName="C1" ComponentClass="Coupling"/>'
    + _nozzle("NZ_MOTOR")
    + "</Equipment>"
    + _nozzle("NZ_IN")
    + "</Equipment>\n"
    '<Equipment ID="EQ_VESSEL" TagName="V1" ComponentClass="Vessel">'
    '<Equipment ID="EQ_INT1" TagName="I1" ComponentClass="Converter"/>'
    '<Equipment ID="EQ_INT2" TagName="I2" ComponentClass="Converter"/>'
    "</Equipment>\n</PlantModel>"
)


def _load(xml: str):
    loader = ProteusLoader(ParserFactory())
    model = loader.load_xmlstring(xml)
    return model, loader.error_registry


def _ids(model) -> collections.Counter:
    return collections.Counter(getattr(o, "id", None) for o in get_all_instances_in_model(model))


def _detach_warnings(registry) -> dict[str, str]:
    return {
        e.object_id: e.message
        for e in registry.get_errors([ErrorLevels.WARNING])
        if "cannot be attached" in e.message
    }


def test_pump_with_motor_keeps_pump_nozzle_and_motor():
    model, registry = _load(PUMP_WITH_MOTOR)
    items = {i.id: i for i in model.conceptualModel.taggedPlantItems}
    assert isinstance(items["EQ_PUMP"], processEquipment.Pump)
    assert [n.id for n in items["EQ_PUMP"].nozzles] == ["NZ_IN"]
    assert "EQ_MOTOR" in items  # relocated to plant level
    warning = _detach_warnings(registry)["EQ_MOTOR"]
    assert "'EQ_MOTOR'" in warning and "'EQ_PUMP'" in warning and "plant level" in warning


def test_pump_without_motor_is_unchanged():
    model, registry = _load(PUMP_WITHOUT_MOTOR)
    assert [i.id for i in model.conceptualModel.taggedPlantItems] == ["EQ_PUMP"]
    assert not _detach_warnings(registry)


def test_nested_recovered_children_appear_exactly_once_with_their_nozzles():
    model, registry = _load(NESTED)
    ids = _ids(model)
    for eid in ("EQ_PUMP", "EQ_MOTOR", "EQ_COUPLING", "EQ_VESSEL", "EQ_INT1", "EQ_INT2"):
        assert ids[eid] == 1, eid
    assert not [i for i, n in ids.items() if i is not None and n > 1]
    # the detached motor keeps its own nozzle and node
    motor = next(
        o for o in get_all_instances_in_model(model) if getattr(o, "id", None) == "EQ_MOTOR"
    )
    assert [n.id for n in motor.nozzles] == ["NZ_MOTOR"]
    assert [nd.id for nd in motor.nozzles[0].nodes] == ["NZ_MOTOR_1"]
    # every detachment is reported, about the child that moved
    warned = _detach_warnings(registry)
    assert {"EQ_MOTOR", "EQ_INT1", "EQ_INT2"} <= set(warned)


def test_failed_attachment_leaves_the_parent_unchanged():
    pump = processEquipment.Pump(id="P")
    before = pump.model_dump()
    with pytest.raises(NoSuitableFieldError):
        add_by_inferring_type(processEquipment.ProcessEquipment(id="M"), pump)
    assert pump.model_dump() == before


def test_other_errors_are_not_recovered(monkeypatch):
    """Only the unsupported-attachment case is recovered; anything else fails as before."""

    def broken(child, parent):
        raise ValueError("unrelated defect")

    monkeypatch.setattr(parser_modules, "add_by_inferring_type", broken)
    model, registry = _load(PUMP_WITH_MOTOR)
    assert "EQ_PUMP" not in {i.id for i in model.conceptualModel.taggedPlantItems}
    assert any(
        e.object_id == "EQ_PUMP" and "unrelated defect" in e.message
        for e in registry.get_errors([ErrorLevels.ERROR])
    )


def _proteus_files(data_dir):
    return sorted(
        p for p in data_dir.rglob("*.xml") if b"<PlantInformation" in p.read_bytes()[:4000]
    )


def test_no_equipment_is_silently_dropped(data_dir):
    """Every input Equipment is reachable in the model, or a diagnostic says it was omitted."""
    files = _proteus_files(data_dir)
    assert files
    for path in files:
        root = etree.parse(str(path)).getroot()
        wanted = [
            e.get("ID")
            for e in root.iter("Equipment")
            if e.get("ID") and not any(a.tag == "ShapeCatalogue" for a in e.iterancestors())
        ]
        model, registry = _load(path.read_text(encoding="utf-8"))
        present = set(_ids(model))
        omitted = {
            e.object_id
            for e in registry.get_errors([ErrorLevels.WARNING, ErrorLevels.ERROR])
            if "omitted" in e.message
        }
        lost = [i for i in wanted if i not in present and i not in omitted]
        assert not lost, f"{path.name}: equipment dropped without a diagnostic: {lost}"
