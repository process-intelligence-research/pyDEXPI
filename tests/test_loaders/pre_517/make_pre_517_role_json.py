"""How the JSON documents in this directory were written. Do not run it to regenerate them.

They are what pyDEXPI wrote for a ``Role`` earlier, and ``test_compat/test_role_class_key.py``
checks that pyDEXPI reads them now. Run on today's classes this script fails -- ``Role``
has no field ``uri`` any more -- or writes documents that say nothing: it was run once, at
pyDEXPI commit ``e73a3f7c`` (the last before ``Role.Uri`` became ``uri_``), as

    python make_pre_517_role_json.py <this directory>

The DEXPI attribute ``Role.Uri`` used to be the generated field ``uri``, which shadowed the
class's own URI. The JSON serializer writes an object's class from ``obj.uri``, so for a
``Role`` it wrote the *attribute's* value where the class goes: ``null`` for a role without a
``Uri``, the ``Uri`` itself for one with it. pyDEXPI could not read either back.

Each model holds both kinds of role, and ports that perform them, so that a reader which drops a
role shows it in the ports too.
"""

import sys
from pathlib import Path

from pydexpi.loaders import JsonSerializer
from pydexpi.pydexpi_classes import pydexpi_classes as dexpi


def _roles() -> "tuple[dexpi.Role, dexpi.Role]":
    feed = dexpi.Role(id="RoleFeed", name="Feed")
    product = dexpi.Role(id="RoleProduct", name="Product", uri="https://example.org/roles/product")
    return feed, product


def build_process_model() -> "dexpi.EngineeringModel":
    """Two steps and the stream between them; each port performs one role."""
    feed, product = _roles()
    # A stream and its ports require each other, so the ports are built first, without their
    # connection, and given it once the stream exists.
    source = dexpi.MaterialPort.model_construct(
        id="PortOut",
        identifier="OUT",
        nominalDirection=dexpi.PortDirection.OUTLET,
        performedRoles=[product],
    )
    target = dexpi.MaterialPort.model_construct(
        id="PortIn",
        identifier="IN",
        nominalDirection=dexpi.PortDirection.INLET,
        performedRoles=[feed],
    )
    stream = dexpi.Stream(id="Stream1", identifier="S-1", source=source, target=target)
    source.connectorReference = stream
    target.connectorReference = stream
    mixing = dexpi.Mixing(id="Mixing1", identifier="M-1", ports=[source])
    separating = dexpi.Separating(id="Separating1", identifier="SEP-1", ports=[target])
    return dexpi.EngineeringModel(
        id="EngineeringModel1",
        conceptualModel=dexpi.ProcessModel(
            id="ProcessModel1",
            roles=[feed, product],
            processSteps=[mixing, separating],
            processConnections=[stream],
        ),
    )


def build_plant_model() -> "dexpi.EngineeringModel":
    """A P&ID holds roles the same way: ``ConceptualModel.roles``."""
    feed, product = _roles()
    tank = dexpi.Tank(id="Tank1", tagName="T-1", performedRoles=[feed, product])
    return dexpi.EngineeringModel(
        id="EngineeringModel1",
        conceptualModel=dexpi.PlantModel(
            id="PlantModel1", roles=[feed, product], taggedPlantItems=[tank]
        ),
    )


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    JsonSerializer().save(build_process_model(), directory, "process_model_roles")
    # explicit=True writes every attribute, so the role's ``Uri`` is under its data as null too.
    JsonSerializer(explicit=True).save(
        build_process_model(), directory, "process_model_roles_explicit"
    )
    JsonSerializer().save(build_plant_model(), directory, "plant_model_roles")
