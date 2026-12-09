# YAML notation

pyDEXPI writes and reads a model in a compact YAML notation, meant for files that people and
agents edit directly and keep in Git. DEXPI XML stays the format exchanged with CAE tools, and the
[Git projection](versioning.md#git-projection) stays the review view; unlike the projection, the
YAML is read back. Why the notation is built this way is recorded in
[ADR 0003](adr/0003-yaml-notation.md).

It needs the `yaml` extra:

```bash
pip install pydexpi[yaml,cli]
```

## Two files

A model is written as two files that are read together:

| File | Holds |
| --- | --- |
| `<stem>.dexpi.yaml` | The `EngineeringModel`, its conceptual model and its metadata |
| `<stem>.drawing.dexpi.yaml` | Its drawing: the `diagram` and the `shapeCatalogues` |

The drawing is most of a P&ID's text (72-92 % of it in the library P&IDs measured for
[ADR 0003](adr/0003-yaml-notation.md)), and an engineering change is made in the model file, so
the two are kept apart. The drawing file names the model it draws (`drawingOf: <model id>`), and
reading a drawing of another model is an error. The model file reads on its own, without a
drawing.

## The notation

The notation is pyDEXPI's JSON model (`JsonSerializer.model_to_dict`) spelled more briefly: the
same tree, the same ids, the same attribute names. Only the spelling differs:

| JSON model | YAML notation |
| --- | --- |
| `"uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/Tank"` | `class: Tank` |
| `composition`, `reference` and `data` blocks | one mapping per object; an attribute's name says which it is |
| `{"__enum__": "PressureGaugeUnit", "name": "BAR"}` | `PressureGaugeUnit.BAR` |
| a `PhysicalQuantity` | `{value: 10.0, unit: PressureGaugeUnit.BAR}` |
| a `MultiLanguageString` | `{en: Transfer pump, de: Förderpumpe}` |
| another data type (`Point`, `Color`, `Stroke`, …) | a mapping of its attributes, with `class` only where the attribute could hold more than one data type |
| `Undefined` | `{class: Undefined}` |

An object is written `id`, `class`, its data, its references, then what it composes. One that
composes no other object and fits in about 200 characters is written on one line, so adding or
removing a pipe, a node or a chamber is a one-line change. The same model always gives the same
text, byte for byte.

A small model, a tank, a pump and the line between them with a ball valve on it, reads:

```yaml
pydexpiYaml: 1
dexpiVersion: 2.0.1
modelName: Water transfer
modelUri: urn:example:water-transfer
model:
  id: Model
  class: EngineeringModel
  conceptualModel:
    id: Plant
    class: PlantModel
    pipingNetworkSystems:
    - id: L1
      class: PipingNetworkSystem
      fluidCode: W
      lineNumber: '1001'
      segments:
      - id: L1_S1
        class: PipingNetworkSegment
        sourceItem: T1_N1
        sourceNode: T1_N1_Node
        targetItem: P1_N1
        targetNode: P1_N1_Node
        connections:
        - {id: L1_S1_P1, class: Pipe, sourceItem: T1_N1, sourceNode: T1_N1_Node, targetItem: BV1, targetNode: BV1_N1}
        - {id: L1_S1_P2, class: Pipe, sourceItem: BV1, sourceNode: BV1_N2, targetItem: P1_N1, targetNode: P1_N1_Node}
        items:
        - id: BV1
          class: BallValve
          nodes:
          - {id: BV1_N1, class: PipingNode}
          - {id: BV1_N2, class: PipingNode}
    taggedPlantItems:
    - id: T1
      class: Tank
      tagName: T-1
      nozzles:
      - id: T1_N1
        class: ProcessNozzle
        subTagName: N1
        nodes:
        - {id: T1_N1_Node, class: PipingNode}
    - id: P1
      class: CentrifugalPump
      tagName: P-1
      tagNameSequenceNumber: '1'
      equipmentDescription: {en: Transfer pump, de: Förderpumpe}
      nozzles:
      - id: P1_N1
        class: ProcessNozzle
        subTagName: N1
        nodes:
        - {id: P1_N1_Node, class: PipingNode}
      chambers:
      - {id: P1_Casing, class: Chamber, upperLimitDesignPressure: {value: 10.0, unit: PressureGaugeUnit.BAR}}
```

The root keys are the notation's version (`pydexpiYaml: 1`), the DEXPI version of the classes
(`dexpiVersion`), and, for a model that came from DEXPI XML, the name and uri of that document's
`Model` element (`modelName`, `modelUri`), which the XML written back carries again. A model that
came from JSON or Proteus XML has none, and its XML gets pyDEXPI's defaults.

## DEXPI profiles

A model may hold classes and properties of [DEXPI profiles](profiles.md) (ADR 0004). The model
file names the profiles it uses in its header, each by a prefix and its versioned model URI, and
spells a profile's class or property with that prefix:

```yaml
pydexpiYaml: 1
dexpiVersion: 2.0.1
profiles:
  Pipework: https://example.org/dexpi/profiles/Pipework/1.0
model:
  id: M1
  class: EngineeringModel
  conceptualModel:
    id: PM1
    class: PlantModel
    measuringSystems:
    - {id: FT1, class: Pipework/Profile.FlowMeter, Pipework/Profile.FlowMeter.MeasuringPrinciple: Coriolis}
    taggedPlantItems:
    - id: T1
      class: Tank
      tagName: T-101
      nozzles:
      - {id: N1, class: Nozzle, subTagName: N1, Pipework/Profile.NozzleExtension.NominalDiameter: {value: 80.0, unit: LengthUnit.MILLIMETRE}}
```

- **One spelling is written**: the full DEXPI name reference, `<prefix>/<Package>.<Class>` for a
  class and `<prefix>/<Package>.<Owner>.<Property>` for a property, the form the metamodel's own
  files use. It names one class or property whatever else the document's profiles declare, so a
  file does not change when a profile adds a property of the same name. An extension value is
  written after the object's standard data, as its attribute would be.
- **Three are read**: the full form, the short form `<prefix>/<Name>` where it names one class or
  one property of the object's class, and the qualified name `<model uri>#<path>`.
- The prefix is the document's own spelling: a file reads with its prefixes, whatever the
  registry calls the profiles, and is written with the registry's
  (`dump_yaml(..., schema_registry=)`). Nothing else depends on it: the same model read with
  another prefix is the same model, with the same digest.
- The drawing file has no header; the model file's names the profiles of both.
- An extension composition holds its objects as any composition does, and an extension reference
  names its objects by id, as any reference does.
- A literal of an enumeration a profile declares is written by its name, `RaisedFace`, where the
  property takes no text and admits one literal of that name; otherwise in full,
  `<prefix>/<Package>.<Enumeration>.<Literal>`, which is read as the literal. A text that spells
  a literal in full is refused: the notation cannot write it, the JSON model can.
- The notation reads a timestamp as text. Where an extension property takes a text or a date and
  time, a date and time is written with YAML's explicit tag, `!!timestamp '2026-12-08 09:30:00'`,
  and read back as one.

Reading needs a `SchemaRegistry` holding each profile the file names
(`load_yaml(..., schema_registry=)`); nothing is fetched. A model is bound to the profiles its file
names and checked against them, and a file that names none is standard DEXPI, whichever registry
reads it. Reading stays strict: a class or property of a profile in a file that does not name it,
or read without it, is an error on the line of the first one, as is a misspelt one (with a
suggestion), and a property that does not apply to the object's class. A value of the wrong type
or unit, a reference to an id no object of the document has, or a profile constraint not met, is
an error naming the object and property. How DEXPI XML names an extension is still open with the DEXPI specification;
this is pyDEXPI's own notation, the JSON model spelled briefly.

## Ids

Every object carries its id, and references name objects by it. Reading a file never makes up an
id: an object without one is an error, and so is an id given twice.

A DEXPI XML or Proteus file often gives no id to most of its objects (1,314 of the reference
P&ID's 1,612), and pyDEXPI makes up a random one for each, `id_<32 hex digits>`, on every load
(see [Versioning](versioning.md#identity-which-ids-can-be-trusted)). Written as they are, they
would change on every export. So `pydexpi yaml export` replaces them, once, with ids derived from
where the object sits: the id of its nearest ancestor that has a kept id, its class and a count.
The second pipe of segment `L1_S1` becomes `L1_S1_Pipe2`, and a `Text` of a drawing with no such
ancestor `Text245`. The same document always gives the same ids, and from then on the YAML keeps
them. An id the document gives is kept, whatever its shape.

## Back from a CAE tool

A CAE tool keeps tags but not the ids written into it: the XML it exports gives every object an id
of its own, or none. Exported as it is, every id in the YAML would change. Export it `--against`
the model file it came from instead:

```bash
pydexpi yaml import pid/P-101.dexpi.yaml P-101.xml        # to the CAE tool
# ... edit P-101.xml in the CAE tool, export it as P-101-cae.xml ...
pydexpi yaml export P-101-cae.xml pid/P-101 --against pid/P-101.dexpi.yaml
```

The objects of the document are matched to those of the YAML, and a matched object keeps its YAML
id:

1. **by tag**, with the [semantic diff](versioning.md#semantic-diff)'s
   `PyDexpiDiffEngine(TagEquality())`: a tagged object by its tag, wherever it now sits; an
   untagged one -- a pipe, a node, a label -- by its data, in a matched parent. The two models
   always match each other, though the tool stamps its name and the time on every export;
2. **by place**, for what is left: in a list of a matched parent, the objects of one class that
   matched nothing are paired in order when both sides have as many. This keeps the id of a
   renamed item, and of an untagged object whose data changed, such as a label's text or a
   symbol's position.

What is still unmatched is new, and gets an id as on a first export, from its nearest matched
ancestor -- never an id the YAML has, so a removed object's id is not given to another. The command
lists what it kept by place (with the tag it had), what is new and what the YAML has that the
document lacks.

For the reference P&ID with tag `H1007` renamed to `H1009` in the tool, which also redraws the two
labels that show it:

```text
Ids: 1609 kept by tag, 3 kept by place, 0 new, 0 removed.
  kept by place: PlateHeatExchanger H1009 [PlateHeatExchanger1] (was H1007)
  kept by place: Text [Text98]
  kept by place: Text [Text100]
```

and the YAML changes in those three lines only, the tag and the two label texts. A model that went
through the tool unchanged gives the same text, byte for byte, and an added item adds its own lines
(and changes the pipe it was put into). Matching by place is a guess: a list that lost one object
and gained another of the same class reads as one object changed. Check the lines it lists.

Untagged objects with equal data are told apart only by their order in a list. A tool that inserts
one before others of its class in the same list -- a pipe, a drawing's representation group -- moves
the ids of those after it by one; each of those lines changes.

## Drawn labels after a rename

A drawn label is a `Text` of the drawing that holds the text it was drawn with (`text: H1007`)
and a template saying which attributes it shows (`attributeName: TagName, object:
PlateHeatExchanger1`). Renaming a tag in the model file leaves the label as drawn, and the XML
written back would show the old tag. `pydexpi yaml relabel` redraws such labels, as a step of its
own that rewrites the drawing file, so the change shows in Git next to the rename:

```bash
pydexpi yaml relabel pid/P-101.dexpi.yaml           # rewrites pid/P-101.drawing.dexpi.yaml
pydexpi yaml relabel pid/P-101.dexpi.yaml --check   # writes nothing, exits 1 if a label is stale
```

`--drawing` names a drawing file other than the one beside the model file, and `--lenient` reads
the files as `import --lenient` does; the commands `relabel` and `import` suggest keep both.

Every `Text` with a template is rendered from the objects its template refers to, with the
rendering of `pydexpi.toolkits.label_toolkit`, and compared with its text:

| The label is | When | `relabel` |
| --- | --- | --- |
| current | the template renders its text | leaves it |
| stale | the template renders another text, and could have drawn this one from other values of the attributes it shows | redraws it |
| lossy | no values of those attributes would draw its text: it shows more than the template says | leaves it, and lists it |
| lossy and stale | lossy, and no longer showing the values the template renders now (below) | leaves it, lists it, and `--check` exits 1: redraw it by hand |
| not rendered | a fragment's object did not resolve (`--lenient`), or the template has nothing to render | leaves it, and lists it |

"Could have drawn" means the template's literal text appears in the label, in order, and each
attribute stands for any text. The DEXPI reference P&ID has 9 lossy labels among its 137 templated
ones, such as `66KL21-80` drawn from `PipingComponentName` and `-` with nothing for the `80`:
redrawing it would lose the `80`, so it is left as drawn. A label whose template is one attribute
alone is never lossy by this rule, so its text is always redrawn from the attribute.

A lossy label can still be out of date. It is lossy and stale when its text has the template's
fragments in order, any text between them and after the last, with each attribute as any text,
but not with each attribute as the value it renders now. `66KL21-80` still matches `66KL21`
followed by `-` and anything; after `PipingComponentName` is renamed `66KL99` it does not, and
`relabel` reports it: it cannot redraw it without losing the `80`, so the label is redrawn by hand,
and until then `--check` fails. A lossy text that does not have the template's fragments in that
shape gives nothing to compare -- `80/50` drawn from the literal `/` alone, `DN = 25/50` from
` = ` and `/` -- and is never called stale; neither is one whose template shows no attribute. A
change the template's literals do not pin down can go unnoticed: a value renamed to one that still
begins the drawn text, such as `66KL2` for `66KL21-80`, matches.

Only the `text` of the stale labels changes: every other byte of the drawing file -- its order,
quoting, comments, line endings -- stays as it was, and a drawing with no stale label is not
written at all. A text written over several lines (`text: |-`, `>`) is redrawn on one line, as
`yaml export` would write it. A text written as a YAML anchor or alias (`&tag`, `*tag`) is not
redrawn: writing it anew would change, or drop, what another place of the file says, so `relabel`
refuses and names its line; write the text out, then relabel. `--check` only reports it.

`relabel` prints how many labels are current, stale, lossy, lossy and stale, and not rendered, and
lists each stale one with its file and line. It lists the labels it leaves as drawn too when one is
stale, or with `--verbose`. With tag `H1007` renamed to `H1009` in the model file of the reference
P&ID:

```text
Labels: 126 current, 2 stale, 9 lossy, 0 lossy and stale, 0 not rendered.
  relabelled: pid/ref.drawing.dexpi.yaml:2135: Text98: 'H1007' -> 'H1009'
  relabelled: pid/ref.drawing.dexpi.yaml:2158: Text100: 'H1007' -> 'H1009'
  lossy, left as drawn: pid/ref.drawing.dexpi.yaml:741: Text70: '66KL21-80' (its template draws '66KL21-')
  ...
Written: pid/ref.drawing.dexpi.yaml
```

and the drawing file changes in those two lines. `pydexpi yaml import` does not redraw labels: it
writes them as the drawing file has them, and when one is stale it says so in one warning line
that names `pydexpi yaml relabel`.

`relabel` reads the standard DEXPI classes only. A model file that names a class of a
[DEXPI profile](profiles.md) is refused with its line, and a model holding profile information
with a `ProfileInformationError`, as every operation that cannot handle it yet (ADR 0004).

## Reading is strict

The notation is read for the model it says, or not at all. Each of these is an error naming the
file and line, and nothing is loaded:

- an attribute the class does not have (`tagNameSufix`), with the names it may have meant. The
  JSON loader only warns about one and drops its value, which the next save loses for good;
- a class pyDEXPI does not have, an enumeration member that does not exist, a value whose data
  type cannot be told;
- a key given twice in one mapping, which YAML would otherwise settle silently by keeping the
  last;
- an object without an id, an id given twice, a drawing of another model;
- a wrong `pydexpiYaml` or `dexpiVersion`.

A model that is written correctly but does not load as written -- a reference to an id no object
has, a value its attribute refuses -- is an error too, listing what the loader reported. With
`strict=False` (`--lenient`) such a model is loaded as far as it goes, as for JSON, and what the
loader recorded is returned.

A number or a boolean written in an attribute that holds text is read as the text it is written
as: `tagNameSequenceNumber: 1101` is the string `"1101"`, `0123` is `"0123"` and `yes` is `"yes"`.
pyDEXPI quotes such text when it writes it, so a file it wrote reads back unchanged either way.

## Command line

```bash
pydexpi yaml export P-101.xml pid/P-101          # pid/P-101.dexpi.yaml, pid/P-101.drawing.dexpi.yaml
pydexpi yaml import pid/P-101.dexpi.yaml P-101.xml
pydexpi yaml import pid/P-101.dexpi.yaml P-101.json
pydexpi yaml import model.yaml out.xml --drawing drawing.yaml
pydexpi yaml export P-101-cae.xml pid/P-101 --against pid/P-101.dexpi.yaml
pydexpi yaml relabel pid/P-101.dexpi.yaml [--drawing PATH] [--check] [--verbose] [--lenient]
```

`export` reads DEXPI XML, Proteus XML or pyDEXPI JSON; with `--against`, it keeps the ids of the
YAML the document came from ([Back from a CAE tool](#back-from-a-cae-tool)). `import` reads the drawing file beside the
model file when there is one, and writes DEXPI XML or JSON by the output's ending. A notation error
exits 1 and writes nothing. `relabel` redraws the stale labels in the drawing file
([Drawn labels after a rename](#drawn-labels-after-a-rename)); with `--check` it writes nothing
and exits 1 if a label is stale, lossy ones included, for CI.

## Python

```python
from pydexpi.loaders.yaml_notation import (
    load_xml_for_yaml, load_yaml_file, relabel_file, save_yaml,
)

loaded = load_xml_for_yaml(open("P-101.xml", "rb").read())   # ids minted, name and uri read
save_yaml(loaded.model, "pid/P-101", loaded.metadata)

read = load_yaml_file("pid/P-101.dexpi.yaml")                # the drawing file beside it too
read.model, read.metadata

back = load_xml_for_yaml(open("P-101-cae.xml", "rb").read(), against=read.model)
back.reattachment.by_place, back.reattachment.minted, back.reattachment.removed

report = relabel_file("pid/P-101.dexpi.yaml")                # write=False only reports
report.stale, report.lossy, report.lossy_stale, report.unrendered  # DrawnLabel: id, line, ...
```

`dump_yaml` and `load_yaml` do the same on text. `mint_ids` and `prepare_from_xml` are the id
minting on its own, for a model already loaded, and `reattach_ids` the matching against a previous
model. `relabel` redraws the labels on text. The comparison of one label with its template is
`pydexpi.toolkits.label_toolkit.check_label` (`check_labels` for a whole model), which says
whether it is current, stale, lossy, lossy and stale, or does not render, and changes nothing.

## Not part of the notation yet

- **A JSON Schema** for the notation, for completion in editors and for agents.
- **Extension compositions, references and profile enumerations** (stage 4 of ADR 0004).
