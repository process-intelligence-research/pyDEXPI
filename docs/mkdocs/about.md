# About

pyDEXPI is an open-source engineering toolkit for importing, analyzing, and visualizing
DEXPI models of Process Flow Diagrams (PFDs) and Piping and Instrumentation Diagrams (P&IDs).
It supports engineering applications and automation through a Python library, CLI, and MCP server.

## Relationship to DEXPI

[DEXPI](https://dexpi.org/) defines the standard for exchanging engineering information.
pyDEXPI provides the implementation and tools for working with that information: import/export,
queries and graph analysis, rendering, and validation.

The Pydantic model classes are generated from the official specification by
[pyDEXPI-builder](https://github.com/process-intelligence-research/pyDEXPI-builder).
pyDEXPI maintains the runtime behavior and engineering tools around those classes, including object
identity and references, serialization, and validation.

Choose the [Python library](usage.md) for integrations, the [CLI](cli.md) for conversions and
exports, or the [MCP server](mcp.md) to expose model operations to an LLM client.

---

## Process Intelligence Research

The [Process Intelligence Research](https://pi-research.org) group at TU Delft develops novel methods for process systems engineering using artificial intelligence and machine learning. We focus on leveraging data-driven approaches and generative AI to advance the field of chemical and process engineering.

Our research aims to unlock innovation in the process industry by making process data machine-readable and accessible for emerging AI applications.

🌐 **Website**: [pi-research.org](https://pi-research.org)

## Team

### Core developers

| | | |
| --- | --- | --- |
| <img src="https://raw.githubusercontent.com/process-intelligence-research/pyDEXPI/master/docs/photos/Dominik.jpg" width="50"> | [Dominik P. Goldstein](https://www.pi-research.org/author/dominik-goldstein/) | <a href="https://www.linkedin.com/in/dominik-goldstein-9a669324b/" rel="nofollow noreferrer"> <img src="https://i.sstatic.net/gVE0j.png" >  </a> <a href="https://scholar.google.com/citations?user=4s7fSyIAAAAJ&hl=en" rel="nofollow noreferrer"> <img src="https://raw.githubusercontent.com/process-intelligence-research/pyDEXPI/master/docs/logos/google-scholar-square.svg" width="14">  </a> |
| <img src="https://raw.githubusercontent.com/process-intelligence-research/pyDEXPI/master/docs/photos/Lukas.jpg" width="50"> | [Lukas Schulze Balhorn](https://www.pi-research.org/author/lukas-schulze-balhorn/) | <a href="https://www.linkedin.com/in/lukas-schulze-balhorn-12a3a4205/" rel="nofollow noreferrer"> <img src="https://i.sstatic.net/gVE0j.png" >  </a> <a href="https://scholar.google.com/citations?user=LZZ7piQAAAAJ&hl=en" rel="nofollow noreferrer"> <img src="https://raw.githubusercontent.com/process-intelligence-research/pyDEXPI/master/docs/logos/google-scholar-square.svg" width="14">  </a> |
| <img src="https://raw.githubusercontent.com/process-intelligence-research/pyDEXPI/master/docs/photos/Achmad.png" width="50"> | [Achmad Anggawirya Alimin](https://www.pi-research.org/author/achmad-a.-alimin/) | <a href="https://www.linkedin.com/in/anggawirya/" rel="nofollow noreferrer"> <img src="https://i.sstatic.net/gVE0j.png" >  </a> <a href="https://scholar.google.com/citations?user=zO7yftgAAAAJ&hl=en" rel="nofollow noreferrer"> <img src="https://raw.githubusercontent.com/process-intelligence-research/pyDEXPI/master/docs/logos/google-scholar-square.svg" width="14">  </a> |
| <img src="https://raw.githubusercontent.com/process-intelligence-research/pyDEXPI/master/docs/photos/Artur.jpg" width="50"> | [Artur M. Schweidtmann](https://www.pi-research.org/author/artur-schweidtmann/) (project lead) | <a href="https://www.linkedin.com/in/schweidtmann/" rel="nofollow noreferrer"> <img src="https://i.sstatic.net/gVE0j.png" >  </a> <a href="https://scholar.google.com/citations?user=g-GwouoAAAAJ&hl=en" rel="nofollow noreferrer"> <img src="https://raw.githubusercontent.com/process-intelligence-research/pyDEXPI/master/docs/logos/google-scholar-square.svg" width="14">  </a> |

### Contributors

- [Leon Urbas](https://orcid.org/0000-0001-5165-4459) (TU Dresden): model comparison (connectivity diff, change reports, redline drawings, revision series), SVG line widths, and the ESCAPE 37 benchmark

[How contributions are credited](https://github.com/process-intelligence-research/pyDEXPI/blob/master/CONTRIBUTING.md#credit-and-authorship)

## Contact

For collaborations, questions, or more information:

### Prof. Artur M. Schweidtmann

📧 [a.schweidtmann@tudelft.nl](mailto:a.schweidtmann@tudelft.nl)

<p align="left">
<a href="https://twitter.com/ASchweidtmann" target="blank"><img align="center" src="https://img.shields.io/badge/X-000000?style=for-the-badge&logo=x&logoColor=white" alt="ASchweidtmann" /></a>
<a href="https://www.linkedin.com/in/schweidtmann/" target="blank"><img src="https://img.shields.io/badge/LinkedIn-0077B5?style=for-the-badge&logo=linkedin&logoColor=white" alt="schweidtmann"  /></a>
</p>

### Process Intelligence Research Group

🌐 [pi-research.org](https://pi-research.org)

<p align="left">
<a href="https://www.linkedin.com/company/84022065" target="blank"><img src="https://img.shields.io/badge/LinkedIn-0077B5?style=for-the-badge&logo=linkedin&logoColor=white" alt="PI Research Group"  /></a>
</p>

## Acknowledgments

We thank all contributors who have helped make pyDEXPI possible. Special thanks to the DEXPI organization for developing and maintaining the DEXPI standard.
