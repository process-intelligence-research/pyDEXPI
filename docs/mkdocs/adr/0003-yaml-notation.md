# 0003 — A YAML notation for models edited in Git

**Status** Accepted (2026-12-06)
**Date** 2026-12-06

## Context

Agents and engineers increasingly edit P&IDs as text in Git rather than in a CAE tool. That needs
a form of the model that is written, reviewed *and read back*. DEXPI XML is the exchange format
with CAE tools, but it is verbose and hard to edit by hand. The [Git projection](../versioning.md)
is a review view and deliberately not round-trippable (ADR 0002), so it cannot be the edited form.
ChemE-as-Code and Plant as Code agreed that pyDEXPI owns this notation and its round trip (issue
#72).

### Evidence that shapes the design

Measured on five DEXPI 2.0.1 P&IDs of the ChemE-as-Code library (824 to 4,945 objects), comparing
two candidates; the numbers are in issue #72:

- **Plant as Code's `*.dexpi.yaml`**, a notation of its own. As specified it has no place for pipe,
  segment and node ids, segment attributes, multilingual strings, the gauge/absolute distinction of
  pressure units, or most of the drawing, and it has no converter. Its files are about a quarter
  of the size, mostly because pipes and piping nodes are left implicit, connected by their order.
- **pyDEXPI's JSON model written as YAML.** XML → YAML → XML → YAML gave identical text on all
  five, every id kept. It costs URIs and three nested blocks per object.

A compact spelling of the second -- the class name for the URI, one mapping per object, one line
per leaf object -- kept its round trip and took a valve added to a line from 25 changed lines to 9
(XML: 35). The drawing was 72-92 % of the text.

**Ids are the hard part.** A file that gives an object no id gets a new random one on every load:
83 % of the objects of a DEXPI TrainingTestCase, and 1,314 of the reference P&ID's 1,612. A text
form written from such a load changes everywhere on every export.

## Options considered

1. **Adopt Plant as Code's notation.** Shortest files and diffs. But it cannot carry what the
   model holds, so a round trip loses data; implicit pipes and nodes need positional ids, which an
   insertion renumbers; and its `PaC.*` extensions need a profile mechanism pyDEXPI does not have.
   A converter would be several thousand lines.
2. **The JSON model as YAML, unchanged.** Exact and nearly free, but an agent has to write URIs and
   wrappers, and every leaf is several lines.
3. **The JSON model in a compact spelling.** Same tree, ids and attribute names as the JSON model,
   read and written through `JsonSerializer`; only the spelling is new.

## Decision

Option 3: `pydexpi.loaders.yaml_notation` and `pydexpi yaml export` / `import`.

- The **tree, ids and attribute names are the JSON model's**. The notation is a spelling of it,
  converted in both directions by code that knows nothing about engineering, so it stays complete
  as the classes change.
- The **spelling**: `class: <Class>`; one mapping per object, since an attribute's name says
  whether it composes, refers or holds data; `Enum.MEMBER`; `{value, unit}` for a quantity;
  `{language: text}` for a multilingual string; one line for an object that composes nothing and
  is short. The conceptual model and the drawing are **two files**, read together.
- **Ids are minted once, on import from XML.** Each id pyDEXPI made up is replaced by one derived
  from the nearest ancestor with a kept id, the class and a count -- deterministic, so the same
  document gives the same text, and kept by the YAML from then on. Reading the YAML never makes
  up an id: an object without one is an error.
- **Reading is strict.** An unknown attribute or class, a duplicate key or id, or a model that
  does not load as written is an error naming the file and line, not a warning and a dropped value.
  A number written in a text attribute reads as its text.
- PyYAML is an **optional extra** (`yaml`), like the CLI's Typer.

### Decided in review

The maintainer settled the choices left open in the pull request (#73), each by keeping the
design as proposed:

- **Root keys.** The model file starts with `pydexpiYaml`, `dexpiVersion`, `modelName`, `modelUri`
  and `model`; the drawing file with `pydexpiYaml`, `dexpiVersion`, `drawingOf`, `diagram` and
  `shapeCatalogues`.
- **One line per short leaf object.** An object that composes no other and fits in about 200
  characters is one flow-mapping line. The width is the module constant `_MAX_FLOW_WIDTH`.
- **Minted ids.** Nearest ancestor with a kept id, the class and a count (`L1_S1_Pipe2`,
  `Text245`), restricted to the schema's id characters.
- **Attribute names stay camelCase**: they are pyDEXPI's Python and JSON names. PascalCase is the
  spelling of DEXPI XML and stays there.
- **PyYAML stays the optional extra `yaml`**, not a core dependency.
- **Proteus ids with hyphens** (`Tank-1`) are kept in the YAML as the source spells them and
  mapped once, on XML export (`Tank_1`).

## Consequences

- Agents edit a file whose names are the classes' own, and every edit is checked against them on
  read. What the notation can say is exactly what the model holds.
- The files are bigger than Plant as Code's, mostly through DEXPI's explicit `Pipe` and
  `PipingNode` objects. That is the price of ids that survive an insertion.
- A CAE round trip loses the ids: the tool keeps tags, not the ids written into it. Re-importing
  such XML therefore matches its objects to the last committed YAML, by tag
  (`PyDexpiDiffEngine(TagEquality())`) and then by place in a matched parent, before minting
  (`pydexpi yaml export --against`, `reattach_ids`). An unchanged model comes back as the same
  text; the match by place is a guess, and is reported.
- The notation is versioned (`pydexpiYaml: 1`). A change to the spelling is a new version, read
  alongside the old one.
- A drawn label keeps the text it was drawn with when the tag it shows is renamed in the model
  file. Redrawing it is a step of its own, `pydexpi yaml relabel` (`relabel`), which rewrites only
  the labels' `text` in the drawing file, so the change shows in Git; `yaml import` only warns.
  A label whose template could not have drawn its text is left as drawn and reported, as out of
  date when it no longer shows the values its template renders (#75).

## Revisit when

- pyDEXPI has a profile mechanism, so that `PaC.*`-style extensions can be carried: then the
  notation may grow class and attribute extensions.
- Re-attaching ids by tag and place proves not to be enough to keep ids stable through a real CAE
  tool's round trip.
- The JSON model's tree or names change in a way that makes the compact spelling ambiguous.
