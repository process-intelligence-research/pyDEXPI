"""Nozzle keys and actual attachments survive absent/nonunique subtags."""

import json

from pydexpi.exports.dataframe_export import get_nozzle_dataframe
from pydexpi.pydexpi_classes import (
    EngineeringModel,
    Nozzle,
    Pipe,
    PipingNetworkSegment,
    PipingNetworkSystem,
    PipingNode,
    PlantModel,
    Pump,
)


def nozzle_model():
    nozzles = [Nozzle(id=f"nozzle-{i}", subTagName="same" if i < 2 else None) for i in range(3)]
    nozzles[0].nodes = [PipingNode(id="port")]
    pipe = Pipe(id="pipe", sourceItem=nozzles[0], sourceNode=nozzles[0].nodes[0])
    segment = PipingNetworkSegment(id="segment", sourceItem=nozzles[0], connections=[pipe])
    return EngineeringModel(
        conceptualModel=PlantModel(
            taggedPlantItems=[Pump(id="pump", nozzles=nozzles)],
            pipingNetworkSystems=[PipingNetworkSystem(segments=[segment])],
        )
    )


def test_nozzles_parent_and_attachments():
    rows = json.loads(get_nozzle_dataframe(nozzle_model()).to_json(orient="records"))
    assert [row["id"] for row in rows] == ["nozzle-0", "nozzle-1", "nozzle-2"]
    assert all(row["parent_id"] == row["parent_equipment_id"] == "pump" for row in rows)
    assert [row["sub_tag_name"] for row in rows] == ["same", "same", None]
    assert rows[0]["node_ids"] == ["port"]
    assert rows[0]["connection_ids"] == ["pipe"]
    assert rows[0]["segment_ids"] == ["segment"]
    assert rows[1]["connection_ids"] == rows[2]["segment_ids"] == []


def test_reference_nozzle_parents_resolve(loaded_example_dexpi):
    from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

    objects = {obj.id: obj for obj in get_all_instances_in_model(loaded_example_dexpi)}
    rows = get_nozzle_dataframe(loaded_example_dexpi).to_dict(orient="records")
    assert len(rows) == 19
    for row in rows:
        nozzle = objects[row["id"]]
        assert any(obj is nozzle for obj in objects[row["parent_id"]].nozzles)
        assert objects[row["parent_equipment_id"]] is objects[row["parent_id"]]


def test_nested_equipment_and_missing_nozzle_id():
    from pydantic import Field

    class Assembly(Pump):
        children: list[Pump] = Field(
            default_factory=list, json_schema_extra={"attribute_category": "composition"}
        )

    nozzle = Nozzle(id="")
    child = Pump(id="child", nozzles=[nozzle])
    model = EngineeringModel(
        conceptualModel=PlantModel(taggedPlantItems=[Assembly(id="assembly", children=[child])])
    )
    row = json.loads(get_nozzle_dataframe(model).to_json(orient="records"))[0]
    assert row["id"] is None
    assert row["identity_diagnostic"] == "missing_id"
    assert row["parent_equipment_id"] == "child"


def test_shared_nozzle_owner_is_explicit_error():
    import pytest

    nozzle = Nozzle(id="shared")
    model = EngineeringModel(
        conceptualModel=PlantModel(
            taggedPlantItems=[Pump(nozzles=[nozzle]), Pump(nozzles=[nozzle])]
        )
    )
    with pytest.raises(ValueError, match="Ambiguous composition owner"):
        get_nozzle_dataframe(model)


def test_native_2_0_1_nozzle_subclasses_and_joins(data_dir):
    from pydexpi.exports import get_equipment_dataframe, get_line_dataframe
    from pydexpi.loaders.public import load_xml_file

    model = load_xml_file(data_dir / "dexpi_2_0_1" / "reference_pid.xml")
    nozzles = get_nozzle_dataframe(model)
    assert len(nozzles) == 19
    assert set(nozzles["dexpi_class"]) == {"ProcessNozzle", "InstrumentNozzle", "AccessNozzle"}
    equipment = get_equipment_dataframe(model)
    assert set(nozzles["parent_equipment_id"]) <= set(equipment["id"])
    assert "source_item_id" in get_line_dataframe(model)
