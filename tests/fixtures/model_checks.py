"""Checks on a model's object graph, shared by the tests."""

from __future__ import annotations

import functools

from pydexpi.pydexpi_classes import PyDexpiBaseModel
from pydexpi.toolkits.base_model_utils import get_reference_attributes_from_class
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model


@functools.cache
def _reference_attributes(dexpi_class: type) -> tuple[str, ...]:
    """The reference attributes of *dexpi_class*, in field order, as ``get_reference_attributes``
    reads them off an instance."""
    references = get_reference_attributes_from_class(dexpi_class)
    return tuple(name for name in dexpi_class.model_fields if name in references)


def dangling_references(model) -> list[str]:
    """Every reference in *model* whose target is not, by identity, an object of the model.

    The closure, round-trip and corpus sweeps call this thousands of times, so it walks the
    model once and reads each class's reference attributes once.
    """
    instances = get_all_instances_in_model(model)
    members = {id(instance) for instance in instances}
    dangling = []
    for instance in instances:
        for name in _reference_attributes(type(instance)):
            value = getattr(instance, name)
            targets = value if isinstance(value, list) else [value]
            dangling.extend(
                f"{type(instance).__name__} {instance.id}.{name} -> {target.id}"
                for target in targets
                if isinstance(target, PyDexpiBaseModel) and id(target) not in members
            )
    return dangling
