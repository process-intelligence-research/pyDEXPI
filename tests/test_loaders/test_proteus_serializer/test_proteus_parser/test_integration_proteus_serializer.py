from pydexpi.loaders.proteus_serializer import ProteusSerializer
from pydexpi.loaders.proteus_serializer.proteus_parser.core import ErrorLevels
from pydexpi.toolkits import base_model_utils as bmu, model_toolkit as mt, piping_toolkit as pt
from tests.conftest import on_both_reference_pids

#: Non-INFO entries ``C01V04-VER.EX01`` produces. It was once 31: generic-attribute
#: parsing handed ``PhysicalQuantity.unit`` the field's annotation, and the broad ``except``
#: around it recorded the failure and discarded the whole attribute set, 22 times in this file.
EXPECTED_NON_INFO_ERRORS = 9


def stable_non_info_errors(error_registry):
    """Return the non-INFO registry entries.

    Nothing is excluded any more. The parser once resolved a forward reference through
    the private ``ForwardRef._evaluate`` without ``type_params``, whose DeprecationWarning was
    promoted to an error by ``filterwarnings = ["error"]`` and landed here -- but only for
    whichever test loaded a generic-attribute file first in the process, and not at all on 3.12.
    The parser now uses ``typing.get_type_hints``, so the count means the same thing on every
    interpreter and in every test order.
    """
    return error_registry.get_errors([ErrorLevels.ERROR, ErrorLevels.WARNING, ErrorLevels.CRITICAL])


def test_parse_proteus_to_dexpi(training_test_cases_dir):
    """Parse proteus root tree to dexpi classes."""
    serializer = ProteusSerializer()
    example_dexpi = serializer.load(str(training_test_cases_dir), "C01V04-VER.EX01")

    # Check the piping network segments
    for system in example_dexpi.conceptualModel.pipingNetworkSystems:
        for segment in system.segments:
            assert (
                pt.piping_network_segment_validity_check(segment)[0] == pt.PipingValidityCode.VALID
            )
    # Run some misc tests
    assert len(example_dexpi.conceptualModel.actuatingSystems) == 3
    assert (
        example_dexpi.conceptualModel.taggedPlantItems[0].__class__.__name__ == "PlateHeatExchanger"
    )

    # Currently known issues with parsing of generic attributes with proteus parser
    # - Generic attributes cannot be parsed well into the dexpi2 data value format
    # - The example DEXPI omits mandatory symbolRegistrationNumber for Shapes in some places;
    #   those shapes now parse with an empty registration number and a WARNING each.
    error_registry = serializer.proteus_loader.error_registry
    assert len(stable_non_info_errors(error_registry)) == EXPECTED_NON_INFO_ERRORS

    # Check if total number of objects is still correct (for equipment, piping,
    # and instrumentation) (Also changes with issues named above). Includes the shapes
    # recovered by defaulting the missing symbolRegistrationNumber, plus their primitives.
    assert len(mt.get_all_instances_in_model(example_dexpi)) == 1574


def test_parse_errors_carry_source_locations(training_test_cases_dir):
    """Test that parse errors point back at the part of the XML that caused them.

    This pins the measured behaviour of this fixture rather than a universal rule: every error it
    produces originates from a concrete element. Errors raised at loader level elsewhere have no
    originating element and legitimately carry no location.
    """
    serializer = ProteusSerializer()
    serializer.load(str(training_test_cases_dir), "C01V04-VER.EX01")

    non_info_errors = stable_non_info_errors(serializer.proteus_loader.error_registry)

    assert len(non_info_errors) == EXPECTED_NON_INFO_ERRORS
    assert all(error.line is not None for error in non_info_errors)
    assert all(error.element is not None for error in non_info_errors)
    assert all(error.xpath is not None for error in non_info_errors)
    # The paths are resolvable XPaths into the parsed document, not bare tag breadcrumbs.
    assert all(error.xpath.startswith("/PlantModel") for error in non_info_errors)


def test_parse_generic_attributes(loaded_example_dexpi):
    """Test if DEXPI generic attributes are parsed correctly from proteus."""
    dexpi_model = loaded_example_dexpi
    assert dexpi_model.conceptualModel.taggedPlantItems[0].plateHeight.unit.value == "Millimetre"
    assert float(dexpi_model.conceptualModel.taggedPlantItems[0].plateHeight.value) == 850
    assert (
        dexpi_model.conceptualModel.taggedPlantItems[4]
        .nozzles[0]
        .nodes[0]
        .nominalDiameterRepresentation
        == "DN 80"
    )


@on_both_reference_pids
def test_parse_all_attributes(loaded_example_dexpi, reference_pid):
    """Count all None attributes in the loaded dexpi model and make sure they are the expected amount.

    The DEXPI 2.0.1 release's reference P&ID has one more than DEXPI 2.0's: its
    ``ExportDateTime``.
    """
    all_instances = mt.get_all_instances_in_model(loaded_example_dexpi)

    # Count all attributes that are None
    attr_count = 0
    not_none_fields = 0
    for instance in all_instances:
        raw_attrs = bmu.get_data_attributes(instance)
        for fld_value in raw_attrs.values():
            if fld_value is not None:
                not_none_fields += 1
                if isinstance(fld_value, list):
                    attr_count += len(fld_value)
                else:
                    attr_count += 1

    # Note: Numbers changed due to issues with parser noted above
    assert (attr_count, not_none_fields) == {"2.0": (4240, 3937), "2.0.1": (4241, 3938)}[
        reference_pid.version
    ]


def test_shape_catalogue_count(loaded_example_dexpi):
    """Test that the shape catalogue contains the expected number of shapes."""
    dexpi_model = loaded_example_dexpi
    assert dexpi_model.shapeCatalogues is not None
    assert dexpi_model.shapeCatalogues[0].shapes is not None
    assert len(dexpi_model.shapeCatalogues[0].shapes) == 24


def test_diagram_total_count(loaded_example_dexpi):
    """Test the number of diagram object in the sample dexpi."""
    dexpi_model = loaded_example_dexpi
    assert dexpi_model.diagram is not None
    assert len(dexpi_model.diagram.groups) == 25


def test_diagram_border_element_count(loaded_example_dexpi):
    """Test the number of border elements in the sample dexpi."""
    dexpi_model = loaded_example_dexpi
    assert len(dexpi_model.diagram.groups[0].elements) == 82


def test_piping_network_segement_count(loaded_example_dexpi):
    """Test the number of piping network segments in the sample dexpi."""
    dexpi_model = loaded_example_dexpi
    assert len(dexpi_model.diagram.groups[10].groups) == 11
