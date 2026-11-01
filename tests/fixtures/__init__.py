"""Saved documents for the tests, and how to read them.

``built/`` holds models that are tedious to build by hand, saved as pyDEXPI JSON (see
``built/README.md``). This module needs nothing but the loaders:

- ``load_fixture(name)`` -- a fresh copy of the saved document ``built/<name>.json``,
  as loaded; every call is a new object graph with the same ids. ``fresh_ids=True`` gives every
  object a new id, for a test that wants two independent instances in one model.
- ``fixture_handles(name)`` -- the ids saved beside a document (``<name>.handles.json``), for a
  test that needs objects the document gives no identifier, such as the segments around a tee.
- ``find(model, identifier)`` / ``find_id`` -- the one object with that ``identifier``, by a walk.
- ``information_flow_by_hand(model, source, target)`` -- an ``InformationFlow`` between two
  owners, built in place by hand.
"""

from __future__ import annotations

import functools
import json
import pickle
import warnings
from pathlib import Path
from typing import Any

from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EngineeringModel,
    InformationFlow,
    InformationPort,
    InformationVariant,
    InformationVariantType,
    PortDirection,
)
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model, reassign_ids_in_model

#: Where the saved documents are.
BUILT_DIR = Path(__file__).resolve().parent / "built"


def fixture_path(name: str) -> Path:
    """The path of the saved document ``name``; raises if there is none."""
    path = BUILT_DIR / f"{name}.json"
    if not path.is_file():
        raise FileNotFoundError(f"no saved fixture document {name!r} in {BUILT_DIR}")
    return path


@functools.cache
def _snapshot(name: str) -> bytes:
    """The document loaded once, strictly, and pickled, so that each copy is an unpickle."""
    serializer = JsonSerializer()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = serializer.load_from_bytes(fixture_path(name).read_bytes())
    if model is None:
        errors = list(serializer.get_loading_errors())
        raise ValueError(f"saved fixture document {name!r} did not load: {errors[:3]}")
    return pickle.dumps(model, protocol=pickle.HIGHEST_PROTOCOL)


def load_fixture(name: str, *, fresh_ids: bool = False) -> EngineeringModel:
    """A fresh copy of the saved document ``name``, as loaded.

    Parameters
    ----------
    name : str
        The document's name, its file name without ``.json``.
    fresh_ids : bool
        Give every object of the copy a new ``make_id`` id, so that two copies can sit in one
        model, as the factories that built them anew on every call gave.
    """
    model = pickle.loads(_snapshot(name))
    if fresh_ids:
        reassign_ids_in_model(model)
    return model


def fixture_handles(name: str) -> dict[str, Any]:
    """The ids saved beside the document ``name``."""
    return json.loads((BUILT_DIR / f"{name}.handles.json").read_text(encoding="utf-8"))


def find(model: Any, identifier: str, cls: type | None = None) -> Any:
    """The one object of the model with this ``identifier`` (and class), by a walk."""
    (found,) = [
        instance
        for instance in get_all_instances_in_model(model)
        if getattr(instance, "identifier", None) == identifier
        and (cls is None or isinstance(instance, cls))
    ]
    return found


def find_id(model: Any, identifier: str, cls: type | None = None) -> str:
    """The id of ``find(model, identifier, cls)``."""
    return find(model, identifier, cls).id


def information_flow_by_hand(model: Any, source: Any, target: Any) -> InformationFlow:
    """An InformationFlow between two owners, built by hand, in place."""
    out_port = InformationPort.model_construct(
        identifier="out", nominalDirection=PortDirection.OUTLET, connectorReference=None
    )
    in_port = InformationPort.model_construct(
        identifier="in", nominalDirection=PortDirection.INLET, connectorReference=None
    )
    flow = InformationFlow(
        identifier="I-1",
        source=out_port,
        target=in_port,
        informationValue=InformationVariant(
            booleanValue=False,
            doubleValue=0.0,
            integerValue=0,
            variantType=InformationVariantType.DOUBLE,
            vectorSize=1,
        ),
    )
    out_port.connectorReference = in_port.connectorReference = flow
    getattr(source, "informationPorts" if hasattr(source, "informationPorts") else "ports").append(
        out_port
    )
    getattr(target, "informationPorts" if hasattr(target, "informationPorts") else "ports").append(
        in_port
    )
    model.conceptualModel.processConnections.append(flow)
    return flow
