"""What the ``pydexpi.exports`` package names: exactly its own exports, each of which resolves."""

import pytest

from pydexpi import exports

#: The public names of ``pydexpi.exports``.
EXPORTS = {
    "DEFAULT_LLM_SKIP_KEYS",
    "Neo4jCsvExport",
    "Neo4jRecords",
    "export_graphml",
    "export_graphml_bytes",
    "export_llm_context",
    "export_llm_context_strings",
    "export_neo4j_csv",
    "export_neo4j_csv_strings",
    "export_tables",
    "get_all_tables",
    "get_equipment_dataframe",
    "get_instrument_dataframe",
    "get_instrument_relationship_dataframe",
    "get_line_dataframe",
    "get_neo4j_records",
    "get_nozzle_dataframe",
    "get_piping_component_dataframe",
    "get_piping_connection_dataframe",
    "get_valve_dataframe",
}


def test_the_exports_package_names_exactly_its_own_exports():
    assert set(exports.__all__) == EXPORTS
    assert len(exports.__all__) == len(EXPORTS)


@pytest.mark.parametrize("name", sorted(EXPORTS))
def test_every_name_of_the_exports_package_resolves(name):
    assert hasattr(exports, name)
