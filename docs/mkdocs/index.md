<div class="landing-page" markdown>

# pyDEXPI

<p class="tagline">
Python toolkit for importing, analyzing, and visualizing DEXPI engineering models
</p>

<div class="cta-buttons" markdown>
[Get Started](usage.md){ .md-button .md-button--primary }
[API Reference](api-reference.md){ .md-button }
[GitHub](https://github.com/process-intelligence-research/pyDEXPI){ .md-button }
</div>

![pyDEXPI Overview](https://raw.githubusercontent.com/process-intelligence-research/pyDEXPI/master/docs/pyDEXPI_graphical_overview.png)

## Overview

pyDEXPI is an open-source engineering toolkit for Process Flow Diagrams (PFDs) and Piping and
Instrumentation Diagrams (P&IDs) using the [DEXPI](https://dexpi.org/) standard. Import and export
models, analyze their connectivity, and visualize diagrams through a **Python library, CLI, or MCP
server**.

Import diagnostics, model validation, and format-fidelity tests support reliable data exchange.
Generated Pydantic classes provide the model foundation; pyDEXPI adds the tools for engineering
applications, automation, and AI-assisted workflows.

Implements DEXPI version 2.0.1 (`pydexpi.DEXPI_SPEC_VERSION`), and writes DEXPI 2.0.1 XML and
JSON. DEXPI 2.0 files are read too, converted to 2.0.1 as they load.

<div class="features" markdown>

<div class="feature-card" markdown>

### 📥 Import and Export

Load and save DEXPI XML and JSON, import legacy Proteus XML, and inspect parsing diagnostics.
See the [serialization guide](usage.md#serialization).

</div>

<div class="feature-card" markdown>

### 🔍 Analysis and Queries

Find objects, inspect connectivity and paths with the [Query API](query_api.md), and analyze
topology with [NetworkX graphs](usage.md#graph-export).

</div>

<div class="feature-card" markdown>

### 🖼️ Visualization

Render diagrams and component symbols to [SVG](usage.md#svg-export), with optional
[PNG and PDF exports](png_pdf_export.md).

</div>

<div class="feature-card" markdown>

### ✅ Validation

Check a model against DEXPI's mandatory rules and pyDEXPI's recommendations.

</div>

<div class="feature-card" markdown>

### ⚙️ Python, CLI, and MCP

Build Python integrations, run conversions and exports with the [CLI](cli.md), or give an LLM
client model tools through the [MCP server](mcp.md).

</div>

<div class="feature-card" markdown>

### 🤖 Synthetic P&IDs

Assemble diagram patterns you provide into synthetic P&IDs for research and AI/ML datasets.
See [synthetic P&ID generation](usage.md#synthetic-pid-generation).

</div>

</div>

## Choose Your Interface

| Interface | Use it for | Guide |
| --- | --- | --- |
| Python library | Integrations, analysis, and rendering | [Usage](usage.md) and [API reference](api-reference.md) |
| CLI (`pydexpi`) | Model summaries, format conversion, rendering, and table/graph exports | [CLI](cli.md) |
| MCP server (`pydexpi-mcp`) | Agent workflows for loading, querying, validation, and export | [MCP server](mcp.md) |

## Quick Start

```bash
pip install pydexpi
```

See the [Usage Guide](usage.md) for detailed examples and the [Installation section](usage.md#installation) for more options.

## Citation

If you use pyDEXPI in your research, please cite:

> Goldstein, D. P., Schulze Balhorn, L., Alimin, A. A., & Schweidtmann, A. M. (2025). 
> pyDEXPI: A Python framework for piping and instrumentation diagrams using the DEXPI information model. 
> *Proceedings of ESCAPE35*, Ghent, Belgium. 
> [https://doi.org/10.69997/sct.139043](https://doi.org/10.69997/sct.139043)

View the full BibTeX citation in the [Usage Guide](usage.md#citation).

## Team

Built by the [Process Intelligence Research](https://pi-research.org) group at TU Delft.

*Learn more on the [About](about.md) page.*

</div>
