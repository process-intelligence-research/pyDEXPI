"""Golden-output tests for the engineering-category report.

The report groups a ``DiffResult``'s changes by DEXPI 2.0.1 class family and labels each
object by its tag. These tests pin the exact text at every depth, so a change to the
renderer -- or to the class-family anchors it relies on -- shows up as a diff against the
recorded output.
"""

from __future__ import annotations

from pydexpi.diff import id_diff, render_category_report, render_category_report_projection
from pydexpi.pydexpi_classes.pydexpi_classes import (
    ActuatingSystem,
    EngineeringModel,
    InstrumentationLoopFunction,
    MeasuringSystem,
    Nozzle,
    PipingNetworkSystem,
    PlantModel,
    ProcessInstrumentationFunction,
    Tank,
)
from pydexpi.versioning.projection_diff import (
    AttributeChange,
    ModifiedObject,
    ProjectionDiff,
)


def _build() -> EngineeringModel:
    """A model with one representative object per class family, plus a movable nozzle."""
    plant = PlantModel(
        id="plant-1",
        taggedPlantItems=[
            Tank(id="tank-1", tagName="T-100"),
            Tank(id="tank-2", tagName="T-200"),
        ],
        actuatingSystems=[ActuatingSystem(id="as-1", actuatingSystemNumber="A-1")],
        instrumentationLoopFunctions=[
            InstrumentationLoopFunction(id="ilf-1", instrumentationLoopFunctionNumber="L-1")
        ],
        processInstrumentationFunctions=[
            ProcessInstrumentationFunction(id="pif-1", processInstrumentationFunctionNumber="F-1")
        ],
        measuringSystems=[MeasuringSystem(id="ms-1", measuringSystemNumber="M-1")],
        pipingNetworkSystems=[PipingNetworkSystem(id="pns-1", lineNumber="00-100", fluidCode="W")],
    )
    plant.taggedPlantItems[0].nozzles = [Nozzle(id="nz-1", subTagName="N1")]
    plant.taggedPlantItems[1].nozzles = [Nozzle(id="nz-2", subTagName="N2")]
    return EngineeringModel(id="model-1", conceptualModel=plant)


def _revision(model: EngineeringModel) -> EngineeringModel:
    """A revision touching every family: add one, remove one, modify one, move one."""
    new = model.model_copy(deep=True)
    plant = new.conceptualModel
    plant.taggedPlantItems.append(Tank(id="tank-3", tagName="T-300"))  # Equipment added
    plant.actuatingSystems.append(ActuatingSystem(id="as-2", actuatingSystemNumber="A-2"))
    plant.instrumentationLoopFunctions = []  # Loops removed
    plant.processInstrumentationFunctions.append(
        ProcessInstrumentationFunction(id="pif-2", processInstrumentationFunctionNumber="F-2")
    )  # Instrumentation added
    plant.measuringSystems.append(MeasuringSystem(id="ms-2", measuringSystemNumber="M-2"))
    plant.pipingNetworkSystems.append(
        PipingNetworkSystem(id="pns-2", lineNumber="00-200", fluidCode="A")
    )  # Piping added
    next(
        s for s in plant.pipingNetworkSystems if s.id == "pns-1"
    ).fluidCode = "A"  # Piping modified
    tank1 = plant.taggedPlantItems[0]
    plant.taggedPlantItems[1].nozzles = []  # move nz-2 to tank-1 (Piping moved)
    tank1.nozzles.append(Nozzle(id="nz-2", subTagName="N2"))
    return new


_GOLDEN_DEPTH_1 = """\
Engineering category report
  5 added, 1 removed, 1 modified, 1 moved
Equipment: 1 (1 added)
Actuation: 1 (1 added)
Loops: 1 (1 removed)
Instrumentation: 1 (1 added)
Sensors: 1 (1 added)
Piping: 3 (1 added, 1 modified, 1 moved)
"""

_GOLDEN_DEPTH_2 = """\
Engineering category report
  5 added, 1 removed, 1 modified, 1 moved
Equipment: 1
  + Added (1)
      Tank T-300
Actuation: 1
  + Added (1)
      ActuatingSystem A-2
Loops: 1
  - Removed (1)
      InstrumentationLoopFunction L-1
Instrumentation: 1
  + Added (1)
      ProcessInstrumentationFunction F-2
Sensors: 1
  + Added (1)
      MeasuringSystem M-2
Piping: 3
  + Added (1)
      PipingNetworkSystem 00-200
  ~ Modified (1)
      PipingNetworkSystem 00-100
  > Moved (1)
      Nozzle N2
"""

_GOLDEN_DEPTH_3 = _GOLDEN_DEPTH_2.replace(
    "  ~ Modified (1)\n      PipingNetworkSystem 00-100\n  > Moved (1)\n      Nozzle N2\n",
    "  ~ Modified (1)\n      PipingNetworkSystem 00-100\n"
    "        fluidCode: W -> A\n"
    "  > Moved (1)\n      Nozzle N2\n"
    "        parent: tank-2.nozzles -> tank-1.nozzles\n",
)


class TestRenderCategoryReport:
    """The exact text of the report at every depth, over a diff that touches every family."""

    def _result(self):
        return id_diff(_build(), _revision(_build()))

    def test_depth_1_summary(self):
        assert render_category_report(self._result(), depth=1) == _GOLDEN_DEPTH_1

    def test_depth_2_objects(self):
        assert render_category_report(self._result(), depth=2) == _GOLDEN_DEPTH_2

    def test_depth_3_attributes(self):
        assert render_category_report(self._result(), depth=3) == _GOLDEN_DEPTH_3

    def test_depth_defaults_to_2_and_clamps_to_3(self):
        result = self._result()
        assert render_category_report(result) == _GOLDEN_DEPTH_2
        assert render_category_report(result, depth=99) == _GOLDEN_DEPTH_3
        assert render_category_report(result, depth=0) == _GOLDEN_DEPTH_1

    def test_empty_diff(self):
        assert (
            render_category_report(id_diff(_build(), _build()), depth=2)
            == "Engineering category report\n"
            "  0 added, 0 removed, 0 modified, 0 moved\n"
            "No differences.\n"
        )


class TestCategoryOfObjectType:
    """The class-family anchors classify each object of a family, and nothing else."""

    def test_families(self):
        from pydexpi.diff import category_of_object_type as classify

        assert classify("Tank") == "Equipment"
        assert classify("Vessel") == "Equipment"
        assert classify("GateValve") == "Piping"
        assert classify("PipingComponent") == "Piping"
        assert classify("Nozzle") == "Piping"
        assert classify("PipingNetworkSegment") == "Piping"
        assert classify("PipingNetworkSystem") == "Piping"
        assert classify("ActuatingSystem") == "Actuation"
        assert classify("InstrumentationLoopFunction") == "Loops"
        assert classify("ProcessInstrumentationFunction") == "Instrumentation"
        assert classify("MeasuringSystem") == "Sensors"
        # An explicit anchor: Transmitter is not under an instrumentation class.
        assert classify("Transmitter") == "Sensors"

    def test_model_and_unclassified_are_other(self):
        from pydexpi.diff import category_of_object_type as classify

        assert classify("EngineeringModel") == "Other"
        assert classify("PlantModel") == "Other"
        assert classify("Chamber") == "Other"
        assert classify("NoSuchClass") == "Other"


_PROJ_DEPTH_2 = """\
Engineering category report
  1 added, 1 removed, 1 modified
Equipment: 1
  + Added (1)
      Tank (T-400)
Actuation: 1
  - Removed (1)
      ActuatingSystem (A-9)
Piping: 3
  + Added (1)
      PipingNetworkSegment@deadbeefcafe  valve -> T-300  # PipingNetworkSegment (SEG-9): valve -> T-300
  - Removed (1)
      PipingNetworkSegment@cafebabe1234  valve -> T-100  # PipingNetworkSegment (SEG-8): valve -> T-100
  ~ Modified (1)
      PipingNetworkSegment (SEG-1)
"""

_PROJ_DEPTH_1 = """\
Engineering category report
  1 added, 1 removed, 1 modified
Equipment: 1 (1 added)
Actuation: 1 (1 removed)
Piping: 3 (1 added, 1 removed, 1 modified)
"""

_PROJ_DEPTH_3 = _PROJ_DEPTH_2.replace(
    "  ~ Modified (1)\n      PipingNetworkSegment (SEG-1)\n",
    "  ~ Modified (1)\n      PipingNetworkSegment (SEG-1)\n"
    "        flowCode: W -> A\n"
    "        connects - T-100 -> valve\n"
    "        connects + T-100 -> T-200\n",
)


def _projection_diff() -> ProjectionDiff:
    """A projection diff touching every family the renderer reports on.

    One object per family (added tank, removed actuating system) plus a modified segment that
    carries both an attribute change and re-wired connections, and one loose connectivity line
    per direction -- those sit under Piping, named by the segment token on each line.
    """
    return ProjectionDiff(
        added=("Tank (T-400)",),
        removed=("ActuatingSystem (A-9)",),
        modified=(
            ModifiedObject(
                label="PipingNetworkSegment (SEG-1)",
                changes=(AttributeChange("flowCode", "W", "A"),),
                connections_removed=("T-100 -> valve",),
                connections_added=("T-100 -> T-200",),
            ),
        ),
        connectivity_added=(
            (
                "PipingNetworkSegment@deadbeefcafe  valve -> T-300"
                "  # PipingNetworkSegment (SEG-9): valve -> T-300"
            ),
        ),
        connectivity_removed=(
            (
                "PipingNetworkSegment@cafebabe1234  valve -> T-100"
                "  # PipingNetworkSegment (SEG-8): valve -> T-100"
            ),
        ),
    )


class TestRenderCategoryReportProjection:
    """The projection report at every depth, over a diff that touches objects and connectivity."""

    def test_depth_1_summary(self):
        assert render_category_report_projection(_projection_diff(), depth=1) == _PROJ_DEPTH_1

    def test_depth_2_objects(self):
        assert render_category_report_projection(_projection_diff(), depth=2) == _PROJ_DEPTH_2

    def test_depth_3_attributes(self):
        assert render_category_report_projection(_projection_diff(), depth=3) == _PROJ_DEPTH_3

    def test_depth_defaults_to_2_and_clamps_to_3(self):
        result = _projection_diff()
        assert render_category_report_projection(result) == _PROJ_DEPTH_2
        assert render_category_report_projection(result, depth=99) == _PROJ_DEPTH_3
        assert render_category_report_projection(result, depth=0) == _PROJ_DEPTH_1

    def test_empty_diff(self):
        assert (
            render_category_report_projection(ProjectionDiff((), (), (), (), ()), depth=2)
            == "Engineering category report\n"
            "  0 added, 0 removed, 0 modified\n"
            "No differences.\n"
        )

    def test_unknown_class_is_other(self):
        # A class with no category anchor lands in "Other"; its label is printed verbatim.
        result = ProjectionDiff(
            added=("Chamber@abcd1234ef56",),
            removed=(),
            modified=(),
            connectivity_added=(),
            connectivity_removed=(),
        )
        assert (
            render_category_report_projection(result, depth=2) == "Engineering category report\n"
            "  1 added, 0 removed, 0 modified\n"
            "Other: 1\n"
            "  + Added (1)\n"
            "      Chamber@abcd1234ef56\n"
        )


class TestCliCategorySync:
    """The ``--report`` help text and error message must list the current categories.

    ``cli.py`` keeps its own ``_REPORT_CATEGORIES`` string (to avoid the cost of importing
    ``pydexpi.diff`` at CLI startup). This test pins it to ``pydexpi.diff.CATEGORIES`` so the
    two cannot drift apart.
    """

    def test_report_categories_match_diff_module(self):
        from pydexpi import cli
        from pydexpi.diff import CATEGORIES

        assert ", ".join(CATEGORIES) == cli._REPORT_CATEGORIES

    def test_error_delivers_categories(self):
        import typer

        from pydexpi import cli
        from pydexpi.diff import CATEGORIES

        expected = ", ".join(CATEGORIES)
        assert expected == cli._REPORT_CATEGORIES

        def _validate(report: str) -> None:
            # Mirror of the check the ``diff`` command performs.
            if report not in cli._REPORT_KINDS:
                raise typer.BadParameter(
                    f"--report must be one of: {', '.join(cli._REPORT_KINDS)}. "
                    f"Category report sections: {cli._REPORT_CATEGORIES}."
                )

        try:
            _validate("bogus")
        except typer.BadParameter as exc:
            assert expected in str(exc)
        else:
            raise AssertionError("expected BadParameter")
