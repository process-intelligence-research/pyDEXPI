"""Synthetic DEXPI documents, written once and rendered as DEXPI XML and as pyDEXPI JSON.

The 2.0 -> 2.0.1 conversion works on parsed trees of both formats and must treat them alike --
the same document has to convert to the same ids in either. Writing each test document once and
rendering it twice is what makes that comparable: neither twin can drift from the other.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from pydexpi.loaders.xml_serializer import DexpiXmlModelMetadata, DexpiXmlSerializationElement
from pydexpi.pydexpi_classes import pydexpi_classes


@dataclass(frozen=True)
class Enum:
    """An enumeration literal: ``Enum("PercentageUnit", "Percent")``."""

    enum: str
    literal: str
    package: str = "Core/PhysicalQuantities"


@dataclass(frozen=True)
class Text:
    """A ``MultiLanguageString`` with one English string."""

    value: str


@dataclass(frozen=True)
class Quantity:
    """A ``PhysicalQuantity``, or a ``PhysicalQuantityVector`` when *value* is a list."""

    value: float | list[float]
    unit: Enum


@dataclass
class Obj:
    """One object: its id, class, compositions, references and data, in document order.

    A composition or reference given as a list is a list in JSON; a single object or id is
    written single, as the JSON serializer writes a 0..1 property.
    """

    id: str | None
    cls: str
    comps: dict[str, Obj | list[Obj]] = field(default_factory=dict)
    refs: dict[str, str | list[str]] = field(default_factory=dict)
    data: dict[str, Any] = field(default_factory=dict)


def _xml_type(cls: str) -> str:
    return DexpiXmlSerializationElement(metadata=DexpiXmlModelMetadata())._create_dexpi_xml_type(
        cls
    )


def _pascal(name: str) -> str:
    return name[0].upper() + name[1:]


def _xml_value(value: Any) -> str:
    if isinstance(value, str):
        return f"<String>{value}</String>"
    if isinstance(value, float):
        return f"<Double>{value}</Double>"
    if isinstance(value, Enum):
        return f'<DataReference data="{value.package}.{value.enum}.{value.literal}"/>'
    if isinstance(value, Text):
        return (
            '<AggregatedDataValue type="Core/DataTypes.MultiLanguageString">'
            '<Data property="SingleLanguageStrings">'
            '<AggregatedDataValue type="Core/DataTypes.SingleLanguageString">'
            '<Data property="Language"><String>en</String></Data>'
            f'<Data property="Value"><String>{value.value}</String></Data>'
            "</AggregatedDataValue></Data></AggregatedDataValue>"
        )
    if isinstance(value, Quantity):
        vector = isinstance(value.value, list)
        kind = "PhysicalQuantityVector" if vector else "PhysicalQuantity"
        values = value.value if vector else [value.value]
        prop = "Values" if vector else "Value"
        doubles = "".join(f"<Double>{v}</Double>" for v in values)
        return (
            f'<AggregatedDataValue type="Core/PhysicalQuantities.{kind}">'
            f'<Data property="{prop}">{doubles}</Data>'
            f'<Data property="Unit">{_xml_value(value.unit)}</Data>'
            "</AggregatedDataValue>"
        )
    raise TypeError(value)


def _xml_object(obj: Obj) -> str:
    identity = f' id="{obj.id}"' if obj.id is not None else ""
    parts = [f'<Object{identity} type="{_xml_type(obj.cls)}">']
    for name, value in obj.data.items():
        parts.append(f'<Data property="{_pascal(name)}">{_xml_value(value)}</Data>')
    for name, value in obj.comps.items():
        kids = value if isinstance(value, list) else [value]
        inner = "".join(_xml_object(kid) for kid in kids)
        parts.append(f'<Components property="{_pascal(name)}">{inner}</Components>')
    for name, value in obj.refs.items():
        targets = value if isinstance(value, list) else [value]
        objects = " ".join(f"#{target}" for target in targets)
        parts.append(f'<References property="{_pascal(name)}" objects="{objects}"/>')
    parts.append("</Object>")
    return "".join(parts)


def to_xml(root: Obj, version: str | None = "2.0") -> str:
    """The document as DEXPI XML, declaring *version* in its Imports (None: no Imports).

    ``"2.0"`` is written as the ``models/2.0.0/`` URIs DEXPI 2.0 documents carry; any other
    version as it is given.
    """
    imports = ""
    if version is not None:
        in_uri = "2.0.0" if version == "2.0" else version
        imports = "".join(
            f'<Import prefix="{m}" source="https://data.dexpi.org/models/{in_uri}/{m}.xml"/>'
            for m in ("Core", "Process")
        )
    return f'<Model name="test" uri="urn:test">{imports}{_xml_object(root)}</Model>'


def _json_value(value: Any) -> Any:
    if isinstance(value, Enum):
        # The generated member name is the literal in capitals, in 2.0 as in 2.0.1.
        return {"__enum__": value.enum, "name": value.literal.upper()}
    if isinstance(value, Text):
        single = {
            "uri": pydexpi_classes.SingleLanguageString.uri,
            "data": {"language": "en", "value": value.value},
        }
        return {
            "uri": pydexpi_classes.MultiLanguageString.uri,
            "data": {"singleLanguageStrings": [single]},
        }
    if isinstance(value, Quantity):
        vector = isinstance(value.value, list)
        cls = "PhysicalQuantityVector" if vector else "PhysicalQuantity"
        key = "values" if vector else "value"
        return {
            "uri": getattr(pydexpi_classes, cls).uri,
            "data": {key: value.value, "unit": _json_value(value.unit)},
        }
    return value


def _json_object(obj: Obj) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if obj.id is not None:
        out["id"] = obj.id
    out["uri"] = getattr(pydexpi_classes, obj.cls).uri
    if obj.comps:
        out["composition"] = {
            name: [_json_object(kid) for kid in kids]
            if isinstance(kids, list)
            else _json_object(kids)
            for name, kids in obj.comps.items()
        }
    if obj.refs:
        out["reference"] = dict(obj.refs)
    if obj.data:
        out["data"] = {name: _json_value(value) for name, value in obj.data.items()}
    return out


def to_json(root: Obj, version: str | None = None) -> str:
    """The document as pyDEXPI JSON; *version* is its ``dexpiVersion`` (None: no key, i.e. 2.0)."""
    document = _json_object(root)
    if version is not None:
        document = {"dexpiVersion": version, **document}
    return json.dumps(document)


def state(sid: str, **refs: str | list[str]) -> Obj:
    """A MaterialState with what 2.0.1 requires of one, and *refs*."""
    return Obj(
        sid, "MaterialState", refs=refs, data={"identifier": sid, "label": sid, "description": sid}
    )


def state_type(tid: str, composition: str | None = None, **comps: Obj | list[Obj]) -> Obj:
    """A MaterialStateType, referring to a Composition as DEXPI 2.0 does when *composition*."""
    refs = {"composition": composition} if composition is not None else {}
    data = {"identifier": tid, "label": tid, "description": Text(tid)}
    return Obj(tid, "MaterialStateType", comps=comps, refs=refs, data=data)


def composition(cid: str, *fractions: float, value_id: str | None = None) -> Obj:
    """A 2.0 Composition: its mole fractions, in percent, under ``MoleFractiona``."""
    comps: dict[str, Obj | list[Obj]] = {}
    if fractions:
        comps["moleFractiona"] = [
            Obj(
                value_id or f"{cid}-x",
                "QualifiedValue",
                data={"value": Quantity(list(fractions), Enum("PercentageUnit", "Percent"))},
            )
        ]
    return Obj(cid, "Composition", comps=comps)


def process_document(*, compositions=(), state_types=(), states=(), **extra) -> Obj:
    """An EngineeringModel whose ProcessModel holds the 2.0 model-level containers given."""
    comps: dict[str, Obj | list[Obj]] = {}
    if compositions:
        comps["compositions"] = list(compositions)
    if state_types:
        comps["materialStateTypes"] = list(state_types)
    if states:
        comps["materialStates"] = list(states)
    comps.update(extra.pop("process", {}))
    model_comps: dict[str, Obj | list[Obj]] = {
        "conceptualModel": Obj("pm", "ProcessModel", comps=comps)
    }
    model_comps.update(extra)
    return Obj("em", "EngineeringModel", comps=model_comps)
