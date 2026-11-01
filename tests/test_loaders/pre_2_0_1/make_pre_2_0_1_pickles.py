"""How the two pickles in this directory were written. Do not run it to regenerate them.

They are what pyDEXPI wrote on the DEXPI 2.0 classes, and ``test_pickle_stamp.py`` checks that
pyDEXPI on the DEXPI 2.0.1 classes refuses them. Run on today's classes this script fails,
or writes pickles that say nothing: it was run once, at pyDEXPI commit ``b19eaa0f`` (the last
before the 2.0.1 classes), as

    python make_pre_2_0_1_pickles.py <this directory>

The model is the smallest holding one of each thing 2.0.1 changed under a pickle:
``ProcessModel.compositions`` and ``.materialStateTypes`` (removed), ``MaterialState.phase``
(renamed ``phases``), ``Composition.moleFractiona`` (renamed ``moleFractions``) and a
``MeasuringProcessVariable`` (gained ``informationPorts``). The second pickle adds a quantity in
``PercentageUnit``, an enumeration 2.0.1 renamed ``RatioUnit``, so it cannot be unpickled at all.
"""

import sys
from pathlib import Path

from pydexpi.loaders import PickleSerializer
from pydexpi.pydexpi_classes import pydexpi_classes as dexpi


def _text(value: str) -> "dexpi.MultiLanguageString":
    return dexpi.MultiLanguageString(
        singleLanguageStrings=[dexpi.SingleLanguageString(language="en", value=value)]
    )


def build_model(with_percentage_unit: bool) -> "dexpi.EngineeringModel":
    composition = dexpi.Composition(id="Composition1")
    if with_percentage_unit:
        composition.massFractions = [
            dexpi.QualifiedValue(
                id="QualifiedValue1",
                value=dexpi.PhysicalQuantity(value=40.0, unit=dexpi.PercentageUnit.PERCENT),
            )
        ]
    state_type = dexpi.MaterialStateType(
        id="MaterialStateType1",
        identifier="MST-1",
        label="liquid",
        description=_text("The liquid phase"),
        composition=composition,
    )
    state = dexpi.MaterialState(
        id="MaterialState1",
        identifier="MS-1",
        label="feed",
        description="The feed",
        phase=[state_type],
    )
    measuring = dexpi.MeasuringProcessVariable(
        id="MeasuringProcessVariable1", identifier="PT-101", description=_text("Feed pressure")
    )
    activity = dexpi.InstrumentationSystemActivity(
        id="InstrumentationSystemActivity1",
        identifier="P-101",
        label="P-101",
        description=_text("Pressure loop"),
        instrumentationActivities=[measuring],
    )
    return dexpi.EngineeringModel(
        id="EngineeringModel1",
        conceptualModel=dexpi.ProcessModel(
            id="ProcessModel1",
            compositions=[composition],
            materialStateTypes=[state_type],
            materialStates=[state],
            instrumentationSystemActivities=[activity],
        ),
    )


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    PickleSerializer().save(build_model(False), directory, "process_model_2_0")
    PickleSerializer().save(build_model(True), directory, "process_model_2_0_percentage_unit")
