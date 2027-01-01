# Changelog

Package versions are pyDEXPI's own and are not DEXPI versions. `pydexpi.DEXPI_SPEC_VERSION` says
which DEXPI the classes implement. The publish workflow uses a version's section below as the notes
of its GitHub release.

## 2.4.0

Compares a series of model revisions in one call, and draws SVG lines at the width the model gives
them. `pydexpi diff --chain` and `pydexpi.versioning.diff_chain` report what each revision changed
against the one before it. The release also holds the benchmark of the ESCAPE 37 paper, with the
six P&ID revisions it measures (CC BY 4.0). The classes still implement DEXPI 2.0.1.

Upgrading: exported drawings look different. Lines in an SVG now get thicker as a reader zooms in,
as on paper, and a symbol drawn smaller or larger than its shape keeps its line width, in SVG, PNG
and PDF. `DrawDiagram(..., pretty=True)` draws thinner lines, which keeps small symbols readable.

### Added

- `pydexpi diff --chain` compares each revision of a series with the one before it, and prints the
  objects added, removed, modified and rewired per transition and in total (`--json` for the same
  as data). The series is two or more files, or one text file that lists them. In Python:
  `pydexpi.versioning.diff_chain`, which keeps the full diff of every transition.
- `benchmarks/escape37`, the benchmark of the ESCAPE 37 paper on pyDEXPI's diff: known edits of a
  reference P&ID and a series of P&ID revisions, compared with `pydexpi.diff`, the Git projection,
  an INI projection and generic XML diffs. Run it from a checkout with
  `python -m benchmarks.escape37 --out <dir>`. It is not part of the installed package; its APTED
  baseline needs the new `bench` extra.

### Fixed

- SVG export: a line is as wide on the screen as on the sheet. Every stroke carried
  `vector-effect="non-scaling-stroke"`, so a browser read its width and its dashes, given in the
  units of the drawing, as screen pixels: a line of 0.5 mm was half a pixel wide at any zoom, and
  the gaps of a dashed signal line could not be seen. Strokes now scale with the drawing, as the
  PNG export already drew them, and the scale of a `ShapeUsage` no longer changes the line width
  of its symbol, in SVG, PNG and PDF.

## 2.3.0

Fixes silent data loss when a model stored as a dict is read back. `JsonSerializer.dict_to_model`
now reads DEXPI 2.0 the way a JSON file is read: a model stored by pyDEXPI 2.0.0 keeps its data,
where it lost every data attribute of an object holding a 2.0 name such as `PercentageUnit`
(#102). `model_to_dict(..., declare_version=True)` lets a stored dict say which DEXPI it holds,
and an enumeration value pyDEXPI does not know now costs only its own attribute. Also documented:
DEXPI XML export rewrites ids the schema rejects (#103). The classes still implement DEXPI 2.0.1.

Upgrading: a strict serializer's `dict_to_model` now refuses, returning None, a whole DEXPI 2.0
model it cannot convert without copying or dropping data, as a strict file load does. Expect INFO
entries for each 2.0 name converted. See [Storing a model as a
dict](https://www.pydexpi.org/usage/#storing-a-model-as-a-dict).

### Added

- `JsonSerializer.model_to_dict(model, declare_version=True)` puts `"dexpiVersion": "2.0.1"`
  first in the dict, as a JSON document declares it, so that a model stored as a dict says which
  DEXPI it holds (#102). The default is off, so the dict, the value records of the diff and the
  hashes are as before.
- `pydexpi.loaders.compat.upgrade_json_value`, which `dict_to_model` reads its dict through, and
  `is_json_document`.

### Changed

- `JsonSerializer.dict_to_model` reads DEXPI 2.0 as a JSON document is read, and leaves the dict
  it is given unchanged (#102). A whole model -- a root `EngineeringModel`, or a dict declaring
  `dexpiVersion` -- is converted exactly as the same document, so a model stored on the DEXPI 2.0
  classes reads with the same entries as its file; a strict serializer refuses what a strict load
  refuses. A part of a model is converted where it stands, the renames (`PercentageUnit` to
  `RatioUnit` among them) and the `Role` class key, with a WARNING that it was read as DEXPI 2.0;
  the WARNING names what only the whole model converts. A dict DEXPI 2.0.1 reads is read as it
  is, with nothing reported. It converted nothing: `prepare_document` said so, and the
  documentation said the opposite.
- An enumeration value of a JSON data attribute that pyDEXPI has no member for -- an enumeration
  it does not have, or a literal its enumeration lacks -- costs that attribute only, with an ERROR
  carrying the value (#102). It cost the object every data attribute: a stored 2.0 segment with
  a `PercentageUnit` inclination lost its `fluidCode`, `colorCode` and `inclination` behind one
  ERROR naming the enumeration, and writing the model back kept the loss.
- The YAML notation hands `dict_to_model` the `dexpiVersion` its files declare, so a model file
  reads as before.
- Documented (#103): DEXPI XML export writes every id the schema's `id-pattern` rejects
  rewritten, and every reference with it, as it has since 2.1.0 -- `Tank-1` as `Tank_1`, a bare
  UUID `6ab8...` as `id_6ab8...`. The model is not changed and JSON keeps the ids, but a model read
  back from the XML has the rewritten ones. `xml_serializer.schema_safe_ids` gives the mapping.
  See the `DexpiXmlSerializer` docstring,
  [Ids in a DEXPI XML document](https://www.pydexpi.org/usage/#ids-in-a-dexpi-xml-document) and
  the [migration guide](https://www.pydexpi.org/migration/).
- A drawing with a `RepresentationGroup` whose `Represents` reference names no object of the
  document (it loads with `represents=None`, and the load records the reference) is drawn whole,
  in SVG, PNG and PDF; it raised `AttributeError` and drew nothing (#100). The group's element gets
  no `id`, which names the object a group draws, and a DEBUG record names the group.

## 2.2.0

Adds DEXPI profiles (ADR 0004): profile classes, extension values and reference data, read,
validated and written in DEXPI XML, JSON and the YAML notation. Also new: the YAML notation for
models edited in Git (ADR 0003), and `convert_file`, the conversion `pydexpi convert` shares. The
release also fixes what users of 2.1.0 met. `pydexpi convert` writes the same document on every
run. A drawing with a symbol whose shape did not load no longer fails, and the MCP server's
replies are strict JSON. The classes still implement DEXPI 2.0.1.

Where the DEXPI specification leaves a convention open, such as how a document spells a
profile's names, pyDEXPI's choice is provisional and marked so in
[DEXPI profiles](https://www.pydexpi.org/profiles/): it may change once DEXPI settles it.

### Added

- `pydexpi.convert_file(source, target, *, fast=False, strict=True, schema_registry=None)`:
  converts a DEXPI XML, Proteus XML or DEXPI JSON file to DEXPI XML or JSON, the formats told
  by the extensions, and returns a `ConversionReport`: the route taken, what the load recorded,
  and why a direct conversion asked for (`fast=True`) took the validated route. `pydexpi
  convert` shares its conversion and writes the same files. A strict conversion refuses a DEXPI
  XML document spelling names of a profile read without it, as the command does. Postponed in
  #54 until both routes wrote the same document.
- A compact YAML notation for models edited in Git, `pydexpi.loaders.yaml_notation`, with
  `pydexpi yaml export` and `pydexpi yaml import` (extra `yaml`). It is pyDEXPI's JSON model in a
  shorter spelling, written as two files, the conceptual model and the drawing, and the same model
  always gives the same text. Ids pyDEXPI makes up when loading XML are minted once, from where
  the object sits, and kept by the YAML; reading never makes up an id. An unknown attribute is an
  error with its file and line, a number written in a text attribute reads as its text, and the
  name and uri of a DEXPI XML document's `Model` survive the round trip. A file that is a
  directory or not UTF-8 is an error too. See the
  [YAML notation](https://www.pydexpi.org/yaml/) and ADR 0003.
- `xml_serializer.read_model_metadata`, the name and uri of a DEXPI XML document's `Model`.
- `pydexpi yaml export --against <model.dexpi.yaml>` and `yaml_notation.reattach_ids`, for XML
  come back from a CAE tool, which keeps tags but not ids: its objects are matched to the YAML's
  by tag (`PyDexpiDiffEngine(TagEquality())`), then by place in a matched parent, and keep the
  YAML's ids; only new objects get a minted one, and what is kept by place, new or removed is
  reported. A model that went through the tool unchanged is written as the same text.
- `PyDexpiDiffEngine.matches`, the pairs of ids the last diff matched.
- `pydexpi yaml relabel <model.dexpi.yaml> [--drawing PATH] [--check] [--verbose] [--lenient]`
  and `yaml_notation.relabel` / `relabel_file`: redraw, in the drawing file, the drawn labels a
  change in the model file left stale, such as a renamed tag. Only those labels' `text` changes,
  and a drawing with no stale label stays byte for byte as it was; a text written over several
  lines is redrawn on one, and one written as a YAML anchor or alias is refused. A label whose
  template could not have drawn its text (lossy, 9 of the reference P&ID's 137 templated labels)
  or does not render is left as drawn; a lossy one that no longer shows the values its template
  renders, such as `66KL21-80` after `66KL21` was renamed, is reported as lossy and stale, to
  redraw by hand. Each redrawn label is reported with its file, line, id, old and new text, and
  the labels left as drawn are listed when one is stale or with `--verbose`. `--check` writes
  nothing and exits 1 if a label is stale, lossy ones included. `pydexpi yaml import` warns in one
  line when a label is stale, naming the `relabel` command with its `--drawing` and `--lenient`,
  and still writes. Relabelling reads standard classes only, and refuses a model with profile
  information (#75).
- `label_toolkit.check_label`, `check_labels` and `template_can_draw`: a drawn label compared with
  its template's rendering, as `LabelStatus` current, stale, lossy, lossy-stale, unresolved or
  unrenderable, without changing the model.
- DEXPI profiles, stage 2 of ADR 0004: `pydexpi.profiles.SchemaRegistry` is built from profiles --
  model files in the DEXPI metamodel's XML form -- read explicitly from local files, and never
  changes afterwards (`extended` makes a new one). It generates their classes as subclasses of
  their DEXPI supertypes and validates extension values set through it: type, unit, multiplicity
  (`lower` to `upper`), the class a property applies to, and misspelt names with a suggestion.
  Values are stored on the object by their property's qualified name, so they take part in
  equality, copies, `pickle` and `model_digest`, independent of prefixes. `load_json_*`,
  `load_model`, `JsonSerializer` and the YAML loaders take `schema_registry=`; a model read with
  one is bound to the profiles its document names, on its root and on every object they constrain, and checked
  against them, with a WARNING for each constraint not evaluated yet. `pydexpi.validation.validate` and
  `validate_objects`, and the same `ValidationEngine` methods, take `schema_registry=` and return
  a `ProfileValidationReport` of standard, profile and unevaluated constraints. See [DEXPI profiles](https://www.pydexpi.org/profiles/).
- DEXPI profile instances in the JSON model and the YAML notation, stage 3 of ADR 0004 (#76). A
  document names the profiles it uses and those they import, directly or not (#86) -- JSON's
  root `"profiles"`, the YAML header's
  `profiles: {<prefix>: <model uri>}` -- and is read with, bound to and checked against those
  only; one naming a profile the registry does not hold is refused, one naming none is standard
  DEXPI. JSON writes a profile class by its qualified name and an object's extension values in
  an `"extensions"` block keyed by qualified names; the YAML notation writes
  `<prefix>/<Package>.<Owner>.<Property>` and reads the short form and qualified names too. Both
  round trip byte for byte; `dump_yaml` and `save_yaml` take `schema_registry=` for the prefixes.
  Validation with a registry checks a model against the profiles its document names, as its
  load does. The command line refuses a document it cannot load in one message.
- DEXPI profiles, stage 4 of ADR 0004 (#76). Extension compositions and references hold their
  objects and are part of the model's one object graph: copies, pickling and equality follow
  them, the JSON and YAML loaders build what an extension composes in the document's one id
  space and resolve extension references in both directions, and validation reports an object
  composed twice, a reference out of the model, a shared id and a broken opposite multiplicity.
  A profile's enumeration literals are `ProfileLiteral` values (`SchemaRegistry.literal`); a
  property taking a text or a date and time reads back what it held. `SchemaRegistry.add` and
  `remove` change one value of a property of several. Every constraint a profile states is
  evaluated. The diff and the connectivity diff, the canonical hashes and equality, the
  model toolkit's traversal, the query index and search include extension properties (S6); the
  attribute getters return standard fields and refuse an object holding an extension value of
  their category, beside `base_model_utils.extension_attributes`. The command line takes
  `--profile` (`info`, `validate`, `convert`, `diff`, `git-projection`, `yaml export`,
  `yaml import`).
- `pydexpi diff --report svg` writes its redline beside the old model by default, as its help
  says, not in the working directory.
- A JSON document read with a profile and written again no longer gains an empty
  `"extensions": {}` on objects bound to the profile without a value, so it is written back
  byte for byte, and its `model_digest` is the written model's (stage 3, unreleased, counted
  the empty block).
- `DexpiXmlSerializer.export_lossy`, which writes a model with profile information as valid
  standard DEXPI without it, or refuses where it cannot, and returns an `XmlLossReport`.
- DEXPI profiles in DEXPI XML, stage 5 of ADR 0004 (X1-X6, #80). `DexpiXmlSerializer`,
  `load_xml_*`, `load_xml_with_report` and `load_model` take `schema_registry=`: a document binds
  the profiles its `<Import>`s name and is read with, bound to and checked against them; profile
  classes, extension values, literals, references and compositions are written losslessly as
  `prefix/Package.Name` name references and typed values, the profiles imported. The reader also
  takes the short `prefix/Name` and, on an object of a profile class, the bare name of a
  property the class declares; an ambiguous one (`SchemaRegistry.name_clashes` lists them), an
  unversioned import, an import of no loaded profile that a name uses, and a value that does not
  fit fail a strict load and are reported, with their lines, by a lenient one. Without a
  registry, and for a prefix bound to no loaded profile, a document reads exactly as before:
  a type by its last segment, a prefixed property as no attribute of its class, a WARNING. The
  writer refuses a document deeper than a reader accepts. The command line's `convert` and
  `yaml import` write DEXPI XML with `--profile`, and `convert --fast` takes the validated route
  for a document spelling names of a profile. A profile that imports DEXPI 2.0.0 is read as
  2.0.1 (`SchemaRegistry.migration_notes`), and a profile class may name no supertype.
  Provisional until the DEXPI specification settles the convention.
- DEXPI profiles' reference data, ADR 0004 stage 5 (X8, #80). A profile model's named `<Object>`s
  (DISC's type codes and symbols) are read. A reference property holds a `ProfileDatum`, an
  immutable value naming the datum by its qualified name; `SchemaRegistry.reference_data` gives
  it, by `prefix/<path>`, `prefix/<name>` where one datum has the name, or the qualified name.
  `SchemaRegistry.resolve` gives a copy of its object, built on request with the DEXPI XML reader,
  strictly; `check_reference_data` builds and checks them all. JSON writes
  `{"__datum__": "<model uri>#<path>"}`, the YAML notation and DEXPI XML the name reference
  `prefix/<path>`; the diff, `model_digest` and the canonical hash compare a datum by name. An
  object of reference data is read-only through the registry; a composition, a datum of another
  class or of no loaded profile, and a datum in a standard reference field are refused. Loading
  and validation with a registry build each datum a model refers to, and report one that cannot
  be built as a profile issue. The fingerprint ignores the order of top-level reference data.

### Changed

- `pydexpi convert` writes the same document on every run from DEXPI XML or JSON, and the one
  `--fast` writes, up to element order. Loading gives an object the file gives no id a fresh
  random one, and the validated route wrote those: 1,314 of the 1,612 ids of the reference P&ID,
  different each run (#54). It now writes an object without an id where the file has it so,
  unless something refers to it. A document with DEXPI profile information keeps every id, and
  so does an object a Proteus load makes up that another refers to (#43): such conversions still
  differ between runs. `JsonSerializer` and
  `DexpiXmlSerializer` take `omit_ids` for this, and `pydexpi.loaders.conversion.made_up_ids`
  names the ids a load made up; a reference to an omitted id is refused. Serializing a model
  without `omit_ids` writes every id, as before, so a model built in code keeps its ids in its
  JSON.
- The command line refuses, in one message, a DEXPI XML document whose types or properties use a
  prefix it imports from no DEXPI model -- a profile, or another vendor's model -- unless
  `--profile` gives the profile, or `--without-profiles` (or `--lenient`) reads it without, as
  before: read without its profile, such a document would be converted or validated while its
  profile data were lost. `--without-profiles` keeps the load strict.
  No DEXPI XML file of pyDEXPI's own is affected.
- A drawing whose symbol's shape did not load -- a strict load refuses a `Shape` it cannot
  read, such as one without its `SymbolRegistrationNumber`, and leaves `shape` unset on every
  `ShapeUsage` of it -- is drawn without that symbol in SVG, PNG and PDF, with a DEBUG record
  naming the usage and the object it draws; it raised `AttributeError` and drew nothing (#64).
  `DrawShapeUsage` refuses such a usage with a `ValueError` naming it, a nozzle drawn with one
  has no stub (`nozzle_drawing.read_stub`), and `style_toolkit.first_stroke` passes over it.
  The load records the refused shape, and validation reports the usage
  (`pydexpi_mandatory_attribute_has_value`).
- DEXPI XML export maps an id holding whitespace, such as `F 1`, onto a schema-safe one in the
  references to it as well, in standard and in extension references: a reference to it was
  written `#F 1`, which reads back as two references (#87). A reference to such an id that no
  object of the document has takes a schema-safe id no object has either, and reads back as the
  one unresolved reference it is. A fragment (`export_to_string(top_level=False)` of a
  serialization element) keeps its ids, as before. Every other document is written byte for
  byte as before.
- The direct conversion route (`pydexpi convert --fast`, `FormatConverter`) writes a date and time
  read from JSON back to DEXPI XML as `<DateTime>` in `xs:dateTime` form, such as the DEXPI 2.0.1
  reference P&ID's `<DateTime>2026-09-30T09:00:00</DateTime>`, as the validated route does; it
  wrote `<String>2026-09-30 09:00:00</String>` (#38). The DEXPI XML writer reads a string in a
  field that holds a date and time, and no text, as the `datetime` the field reads it as, and
  writes one it cannot read as the `<String>` it is; JSON output, `--fast` JSON to JSON included,
  and the models the loaders build are unchanged. Direct XML to XML, too, writes a source's
  `<String>` in such a field, if it spells a date and time, as `<DateTime>`. The per-class caches the JSON reader and the
  DEXPI XML writer look fields up in hold a class weakly, so they no longer keep a profile class
  alive -- one with several DEXPI supertypes, or any written to DEXPI XML with a registry.
- A model whose compositions form a cycle -- an object composed, directly or further down, by
  itself -- is refused with a `ValueError` naming the cycle by the JSON, DEXPI XML and YAML
  writers, `model_to_dict`, `model_digest`, the canonical hashes and equality, the diff and the
  SVG/PNG/PDF drawing, where they recursed until `RecursionError` (#84). `validate()` reports it.
  The exporter searches for the cycle only once its walk runs out of stack, so a model without
  one is written as fast as before.
- Every JSON reply of the MCP server is strict JSON: a coordinate or an angle that is a NaN or
  an infinity, which a DEXPI `Double` may hold, is written `"NaN"`, `"Infinity"` or
  `"-Infinity"`, as pyDEXPI's JSON serializer writes it, where `describe_item` and
  `describe_segment` wrote Python's bare `NaN`, which a strict client such as `JSON.parse`
  refuses whole (#36). So is such a number in an extension's item fields or an error's
  `reason`. A reply without such a number is written as before.
- Without profiles nothing changes. A model that holds extension values, objects of a profile
  class or a bound profile is refused, with a `ProfileInformationError`, by every operation that
  cannot carry them yet: the DEXPI XML without a registry (`ProfileExportError`), the YAML writer without a
  registry, value records, the review projection, the graph, table and SVG exports,
  `summarize_model`, `get_instances_with_attribute` (which takes `standard_fields_only=True`), the
  model toolkit's functions that remove or replace objects, Pydantic's
  `model_dump`/`model_dump_json`, and validation without a registry.
- The validation engine applies the rules of a class's supertypes to a class made after the
  engine, where it used to apply none.
- A validation message that names two different objects reading alike, such as two nozzles
  tagged `N1` on different equipment, appends each one's id: "Segment targetItem Process Nozzle
  (N1) Nozzle3 does not match targetItem of end connection Process Nozzle (N1) Nozzle1", where
  both read "Process Nozzle (N1)" (#66). `display_name.distinct_object_names` names them, and
  `display_name.compose_messages` names them across the sentences of one issue; the segment,
  piping node, instrumentation loop, process connection, port delegation, step placement and
  material template messages use them, and so do the MCP server's port delegation problems and
  material conflicts, each list of them named as one. A message whose objects read differently
  is unchanged, and so is every message over pyDEXPI's `data/`. `referenced_object_name` takes
  an id as shown only when the caption shows it whole, not when the caption merely contains it,
  as a device type `PT-100 head` contains the id `PT`. It no longer appends an id the caption
  shows without its surrounding whitespace (`Piping Node (P1)` for the id ` P1 `, which read
  `Piping Node (P1)  P1 `), nor an id that is only whitespace.
  `process_hierarchy.DelegationProblem` is built with `parts`, its text and the objects it
  names, where it took a `message`, which it now writes out from them;
  `process_materials.PairingConflict` has `parts` too.

## 2.1.0

The first public release since 1.2.0, and a breaking one. It moves the classes from DEXPI 1.3 to
DEXPI 2.0.1. Version 2.0.0 was never published. See the
[migration guide](https://www.pydexpi.org/migration/).

### Changed

- The classes implement DEXPI 2.0.1, in `pydexpi.pydexpi_classes`. `pydexpi.dexpi_classes` is gone.
- The root of a model is `EngineeringModel`, not `DexpiModel`.
- pyDEXPI reads DEXPI 2.0 documents by converting them to 2.0.1 as they load, and writes only 2.0.1.
- `pydexpi.loaders.svg_loader` moved to `pydexpi.exports.svg_export`.
- `ProteusSerializer` is imported from `pydexpi.loaders.proteus_serializer`.

### Added

- Native DEXPI XML and JSON loading and export, and a public loading API in `pydexpi`.
- DEXPI process models, with a process-flow graph level and process validation rules.
- Lenient loading (`strict=False`, `--lenient`), which reports what a file omits and keeps the rest.
- A command-line interface (extra `cli`) and an MCP server (extra `mcp`).
- Query and search, a validation engine with rules, a semantic diff, and a stable text projection
  for reviewing models in Git.
- Exports to Excel and CSV tables, GraphML, Neo4j, PDF and PNG.

### Removed

- The 23 sample patterns under `data/dexpi_sample_patterns/`. They held DEXPI 1.3 classes and could
  not be loaded. The synthetic P&ID generator stays and works with patterns you provide.

### Known limitations

- Objects without an id in the source file get a new id on every load, so two loads of one file
  export differently. This also affects pipes and node positions in Proteus imports.
- Direct conversion (`pydexpi convert --fast`) and validated conversion give different documents,
  and direct conversion writes a `DateTime` back to DEXPI XML as a `String`.

## 1.2.0 and earlier

See the [GitHub releases](https://github.com/process-intelligence-research/pyDEXPI/releases).
