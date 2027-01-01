# API Reference

Python framework for Piping and Instrumentation Diagrams (P&IDs) using the DEXPI information model

---

## Core Components

### Loaders

Load DEXPI models from various formats.

#### DexpiXmlLoader

Load DEXPI XML files into pyDEXPI models.

::: pydexpi.loaders.DexpiXmlSerializer
    options:
      members:
        - load
        - save
        - validate_xml_schema
      show_source: false

#### JsonSerializer

Serialize and deserialize DEXPI models to/from JSON format.

::: pydexpi.loaders.JsonSerializer
    options:
      members:
        - load
        - save
      show_source: false

#### PickleSerializer

Serialize and deserialize DEXPI models to/from Pickle format.

::: pydexpi.loaders.PickleSerializer
    options:
      members:
        - load
        - save
      show_source: false

`load` raises this for a pickle written by other pyDEXPI classes (see
[Pickle Format](usage.md#pickle-format)):

::: pydexpi.loaders.IncompatiblePickleError
    options:
      show_source: false

#### GraphLoader

Convert DEXPI models to NetworkX graphs and manipulate graph structures.

::: pydexpi.loaders.GraphLoader
    options:
      members:
        - dexpi_to_graph
        - graph_to_dexpi
      show_source: false

#### convert_file

Convert a DEXPI XML, Proteus XML or DEXPI JSON file to DEXPI XML or JSON; `pydexpi convert` shares its conversion. See [Converting a File](usage.md#converting-a-file).

::: pydexpi.loaders.conversion.convert_file

::: pydexpi.loaders.conversion.ConversionReport

#### FormatConverter

Convert directly between tree-reference-backed formats (DEXPI XML, JSON) without building a pyDEXPI model. Faster than loading and re-saving, but skips pydantic validation and error reporting.

::: pydexpi.loaders.tree_ref_base.FormatConverter
    options:
      members:
        - convert_deser_to_ser
        - dt_deser_element_to_dt_ser_element

#### Error Registry

Problems encountered while loading a document, including where in the source they came from. See
[Loading Errors](usage.md#loading-errors) for how to read them.

::: pydexpi.loaders.error_registry.ErrorRegistryEntry
    options:
      show_source: false

::: pydexpi.loaders.error_registry.SourceLocation
    options:
      show_source: false

::: pydexpi.loaders.error_registry.ErrorRegistry
    options:
      members:
        - get_errors
        - register_error
      show_source: false

---

## Toolkits

Utilities for working with DEXPI models programmatically.

### Model Toolkit

::: pydexpi.toolkits.model_toolkit
    options:
      members: true
      show_source: false

### Equipment Toolkit

::: pydexpi.toolkits.equipment_toolkit
    options:
      members: true
      show_source: false

### Piping Toolkit

::: pydexpi.toolkits.piping_toolkit
    options:
      members: true
      show_source: false

### Display Name Toolkit

Derive human-readable captions for DEXPI objects. Applied as the
`displayName` property of every graph export: nodes are captioned
`"{Humanised class} ({tag})"`, while relationships formed by collapsing a node
carry a concise engineer-facing term such as `Measurement` or `Pipe (47121)`.
The tag is type-specific -- `tagName` for equipment, `identifier` for the
objects of a DEXPI 2.0 process model -- and a process object's free-text
`label` can caption it but is never its tag.

::: pydexpi.toolkits.display_name
    options:
      members: true
      show_source: false

### Display Labels Toolkit

Human-readable labels for enum values (units as their symbol, `"barg"`; other
values in sentence case, `"Fail close"`) and attribute names (`"Design pressure"`).

::: pydexpi.toolkits.display_labels
    options:
      members: true
      show_source: false

---

## Versioning

Semantic diff and the Git projection. See [Versioning](versioning.md) for how they relate.

### Semantic diff

::: pydexpi.diff.id_diff
    options:
      show_source: false

::: pydexpi.diff.DiffResult
    options:
      members: true
      show_source: false

### Connectivity diff

::: pydexpi.diff.connectivity_diff
    options:
      show_source: false

::: pydexpi.diff.ConnectivityDiff
    options:
      show_source: false
::: pydexpi.diff.PyDexpiDiffEngine
    options:
      members: ["diff", "diff_objects"]
      show_source: false

### Git projection

::: pydexpi.versioning.diff_chain
    options:
      show_source: false

::: pydexpi.versioning.model_to_projection
    options:
      show_source: false

## DEXPI profiles

The schema registry for DEXPI profiles. See [DEXPI profiles](profiles.md).

::: pydexpi.profiles.SchemaRegistry
    options:
      show_source: false
      members:
        - extended
        - profile_class
        - property
        - properties_of
        - get
        - set
        - create
        - reference_data
        - resolve
        - check_reference_data

::: pydexpi.profiles.QualifiedName
    options:
      show_source: false

::: pydexpi.profiles.ProfileDatum
    options:
      show_source: false

::: pydexpi.validation.engine.ProfileValidationReport
    options:
      show_source: false

::: pydexpi.profiles.XmlLossReport
    options:
      show_source: false

---

## MCP server extensions

The [MCP server](mcp.md) registers the extensions installed under the entry-point group
`pydexpi.mcp_extensions` (needs the `mcp` extra).

::: pydexpi.mcp_server.extensions
    options:
      members:
        - McpExtension
        - discover_extensions
        - register_item_fields
        - declare_field_passages
        - place_tools_after
        - arrange_tools
        - ITEM_FIELD_KINDS
      show_source: false

## CLI plug-ins

The [CLI](cli.md) adds the commands installed under the entry-point group `pydexpi.cli_plugins`
and `diff --patch` prints with the writer installed
under `pydexpi.patch_writers` (needs the `cli` extra).

::: pydexpi.cli
    options:
      members:
        - discover_plugins
        - build_app
        - CLI_PLUGIN_GROUP
        - PATCH_WRITER_GROUP
      show_source: false

---

## Synthetic Data Generation

Generate synthetic P&ID patterns for AI/ML applications.

### SyntheticPIDGenerator

Main class for generating synthetic P&ID patterns.

::: pydexpi.syndata.generator.SyntheticPIDGenerator
    options:
      members:
        - __init__
        - generate_pattern
      show_source: false

### PatternDistribution

Manage and load pattern distributions for synthetic generation.

::: pydexpi.syndata.pattern_distribution.PatternDistribution
    options:
      members:
        - __init__
        - load
        - save
      show_source: false

---

## Additional Resources

- **Source Code**: [GitHub Repository](https://github.com/process-intelligence-research/pyDEXPI)
- **DEXPI Data Model**: [Official Documentation](https://dexpi.gitlab.io/-/Specification/-/jobs/11676485644/artifacts/src/.build/html/html/index.html)
- **Examples**: See the [Usage](usage.md) page for practical examples
