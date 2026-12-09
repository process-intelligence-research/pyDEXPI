"""Run in a process started with ``spawn``, which has never loaded a profile.

Not a test module: `test_values` hands `read_pickled` to a spawned process, which imports this
module by name.
"""

from __future__ import annotations

import pickle

from pydexpi.hashing import model_digest
from pydexpi.profiles import (
    ProfileDefinitionError,
    ProfileInformationError,
    SchemaRegistry,
    extension_values,
    is_profile_class,
)
from pydexpi.versioning import model_to_projection


def read_pickled(data: bytes) -> tuple[str, str, bool, list[str], bool]:
    """Unpickle a model and say what arrived: its digest, the meter's supertype, whether the
    signal still refers to the meter, the tank's extension names, and whether the guards (whose
    shortcut starts off in this process) still refuse the model."""
    model = pickle.loads(data)
    meter = model.conceptualModel.measuringSystems[0]
    signal = model.conceptualModel.processInstrumentationFunctions[0]
    try:
        model_to_projection(model)  # an operation that still refuses profile information
        refused = False
    except ProfileInformationError:
        refused = True
    return (
        model_digest(model),
        type(meter).__mro__[1].__name__,
        is_profile_class(type(meter))
        and signal.processSignalGeneratingFunctions[0].systems is meter,
        sorted(str(name) for name in extension_values(model.conceptualModel.taggedPlantItems[0])),
        refused,
    )


def read_pickled_after(data: bytes, profile: bytes) -> str:
    """Load *profile*, then unpickle *data*; say what the unpickling raised, if anything."""
    SchemaRegistry([profile])
    try:
        pickle.loads(data)
    except ProfileDefinitionError as error:
        return str(error)
    return "unpickled"
