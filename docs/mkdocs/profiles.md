# DEXPI profiles

A DEXPI *profile* is a model file, written in the DEXPI metamodel's XML form, that adds classes
and properties to the standard models: a `ConcreteClass` deriving from a DEXPI class, and a
`ClassExtension` that injects properties into a DEXPI class. pyDEXPI reads profiles into a
**schema registry**, `pydexpi.profiles.SchemaRegistry`. Why it works this way is recorded in
ADR 0004, *DEXPI profiles* (pull request #78).

The registry reads profiles, builds their classes and validates every extension value set through
it: data values, enumerations a profile declares, and the objects an extension composes or refers
to, in one object graph with the standard ones. The JSON model, the [YAML notation](yaml.md) and
DEXPI XML read and write them, and the command line takes `--profile` (stages 2 to 5). Until an
operation can carry profile information, it refuses a model that holds some rather than dropping
it.

## A registry per document

```python
from pydexpi.profiles import SchemaRegistry

registry = SchemaRegistry(["profiles/Example.xml"])
bigger = registry.extended("profiles/Other.xml")   # a new registry; the first is unchanged
```

A registry holds the standard DEXPI classes and the profiles it was built with, explicitly, from
local files or their bytes, and never changes afterwards, so any number of threads may use it.
Nothing is fetched: a URL is refused, and so is a profile importing a model that is neither DEXPI
2.0.1 nor a profile loaded before it. Nothing from a profile is executed, and
`pydexpi.pydexpi_classes` is never changed. Two registries with conflicting profiles live side by
side in one process.

## Names

A profile's class or property is identified by its **qualified name**: the URI of the model that
declares it, which carries its version, and its path inside that model. A versioned URI names one
definition in a process; loading a different definition under it is an error, and so is unpickling
an object of a different one. A definition is told apart by its fingerprint, which ignores how the
file is written: prefixes, whitespace, comments, the order of attributes, declarations and union
members, a union of one member, and `isOrdered` or `isUnique` of a property of at most one value.
The reader is strict: an element or an attribute the metamodel's XSD does not give is an error
with its line, so that a misspelt `upper` is never read as unbounded. A registry spells
names with the prefix a profile was loaded under, by default the model's `name`; the prefix is a
spelling only:

| Spelling | Example |
| --- | --- |
| Full | `Example/Profile.NozzleExtension.NominalDiameter` |
| Short, where the class has one property of that name | `Example/NominalDiameter` |
| Qualified | `https://example.org/dexpi/profiles/Example/1.0#Profile.NozzleExtension.NominalDiameter` |

A misspelt name is an error with a suggestion, a short name two extensions of a class share is an
error naming both full forms, and a bare `FlowMeter` is refused, since two profiles may both
declare one.

## Extension values

```python
from pydexpi.pydexpi_classes.pydexpi_classes import LengthUnit, Nozzle, PhysicalQuantity

nozzle = Nozzle(id="N1")
registry.set(nozzle, "Example/NominalDiameter",
             PhysicalQuantity(value=50.0, unit=LengthUnit.MILLIMETRE))
registry.get(nozzle, "Example/NominalDiameter")
```

The object keeps its class. Its extension values are stored on it, keyed by their properties'
qualified names, so they take part in equality, copies, `pickle` and the model digest, and need no
registry to be read (`pydexpi.profiles.extension_values(nozzle)`). Each value is set through the
registry, which checks the property applies to the object's class and the value has the declared
type (a `PhysicalQuantity` in the bound unit, a member of a DEXPI enumeration, a plain `str` and
not a `StrEnum` member, a finite float, ...) and at most `upper` values; a property of several values takes a list and reads as a tuple. What the
registry hands out cannot change the model behind its back.

A property of several values changes one value at a time through the registry too:
`registry.add(tank, "Example/Remarks", "checked")` and `registry.remove(...)`, each checked like
`set`; a value that does not fit leaves the object as it was.

Multiplicity, `lower` <= number of values <= `upper`, is checked where a model is built or read:
by `registry.create`, on load, and by validation with the registry (below). An object's `repr`
shows its extension values and profile context.

### Compositions, references and enumerations

```python
record = registry.create("Example/InspectionRecord",
                         {"Example/InspectionDate": datetime(2026, 12, 8)}, id="IR1")
registry.set(tank, "Example/InspectionRecords", [record])        # composes it
registry.set(nozzle, "Example/ConnectedInstrument", function)     # refers to it
registry.set(nozzle, "Example/Facing", "RaisedFace")              # a profile's enumeration
registry.get(nozzle, "Example/Facing") == registry.literal("Example/Profile.FlangeFacing.RaisedFace")
```

A composition or reference property holds the objects themselves, never their ids, each an
instance of the class it declares or of a subclass. They are part of the model's one object
graph: copies, `pickle` and equality keep a cycle through an extension inside the copy, the
loaders build what an extension composes in the document's one id space, and a reference in
either direction resolves. Where a model is checked, an object composed through an extension has
one owner and an id no other object of the model has, an extension reference points into the
model, and a reference property's opposite multiplicity holds: how many objects may refer to one
target, `oppositeLower` to `oppositeUpper`.

A literal of a profile's enumeration is a `ProfileLiteral`, an immutable value identified by its
qualified name; `registry.literal` hands one out by its spelling, and `set` takes the literal's
name where the property admits one literal of that name. A property that takes a text or a date
and time reads back what it held, from JSON and from YAML.

### Reference data

A profile model may hold named objects as well as classes, its *reference data*: type codes, a
symbol catalogue (ADR 0004, X8). A reference property refers to one by a `ProfileDatum`, an
immutable value that names it, as a `ProfileLiteral` names a literal:

```python
motor = registry.reference_data("Codes/Codes.TypeCodes.Motor")   # prefix/<path>
registry.set(tank, "Codes/TypeCode", motor)
registry.get(tank, "Codes/TypeCode") == motor                     # compared by its name
str(motor)               # 'https://example.org/dexpi/profiles/Codes/1.0#Codes.TypeCodes.Motor'

symbol = registry.resolve(registry.reference_data("Codes/S1"))    # its object: a copy
registry.get(symbol, "Codes/Label")                               # 'Pump'
registry.check_reference_data()                                   # build and check them all
```

How a datum is named:

- **Its path.** An object at package level is named by the package's path with its name
  appended (`Codes.TypeCodes.Motor`). One nested in another object's `<Components>` takes its
  nearest named ancestor's path with its name appended (`Codes.Catalogue.S1`). Objects have
  names of their own, apart from classes: an object may share its class's name.
- **Its spellings.** `reference_data` reads:
  - `prefix/<path>`;
  - `prefix/<name>` where one datum of the profile has that name (`Codes/S1`), as DISC names its
    symbols; a name several data share names none, and the error lists the full forms;
  - the qualified name, `<model uri>#<path>`.

  An unknown name is refused with a suggestion.

How a datum is held and resolved:

- **What holds it.** A model holds the datum, never an object of the registry. It needs no
  registry to be compared, copied, pickled, digested or written, and the diff, `model_digest` and
  the canonical hash compare a datum by its name.
- **Its object.** The registry builds a datum's object when `resolve` first asks for it, with
  everything its top-level object composes. It reads it with the DEXPI XML reader, strictly,
  and keeps it. `resolve` returns a copy, so changing what it returned changes nothing the
  registry holds.
- **Read-only.** Through any registry, `set`, `add` and `remove` on an object of reference data
  are refused. A reference given such an object holds its datum.
- **When errors appear.** The structure and classes of a profile's objects are checked when the
  profile loads, and their values when they are built. `check_reference_data` builds them all, so
  a profile's data can be checked up front.

What refuses reference data:

- a composition property, which holds what the model composes;
- a reference property whose class the datum's is not;
- a datum no profile of the registry holds;
- `set`, `add` and `remove` on an object of reference data;
- a standard reference field, which is typed: its documents' references to reference data are
  reported and left out.

Each format writes a datum where an object's id would be:

- JSON writes `{"__datum__": "<model uri>#<path>"}`.
- The YAML notation writes `prefix/<path>`, and reads every spelling above.
- DEXPI XML writes `<References objects="prefix/<path>" .../>`, and reads every spelling above
  with the document's prefixes.

## Profile classes

```python
meter = registry.create("Example/FlowMeter", {"Example/MeasuringPrinciple": "Coriolis"}, id="FM1")
```

A profile's class is a generated subclass of its DEXPI supertypes without fields of its own; one
that names no supertype derives from pyDEXPI's base model alone, and has an id, objects and
extension values like any other. The
same profile in two registries gives the same class, so their models are equal; it pickles by its
qualified name, so a process that never loaded the profile can read it. An abstract profile class
has no objects, however one is built or read; its concrete subclasses have. The class cache holds
classes weakly, and no validation, binding or digest keeps one alive.

## Reading and writing documents

A document names the profiles it uses and those they import, directly or not. In JSON the
root's `"profiles"` lists their versioned model URIs; a profile class's `"uri"` is its qualified
name, and an object's extension values are its `"extensions"` block, keyed by each property's
qualified name:

```json
{
    "dexpiVersion": "2.0.1",
    "profiles": ["https://example.org/dexpi/profiles/Pipework/1.0"],
    "id": "M1",
    ...
            "nozzles": [{
                "id": "N1",
                "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/Nozzle",
                "extensions": {
                    "https://example.org/dexpi/profiles/Pipework/1.0#Profile.NozzleExtension.NominalDiameter": {
                        "uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/PhysicalQuantity",
                        "data": {"unit": {"__enum__": "LengthUnit", "name": "MILLIMETRE"}, "value": 80.0}
                    }
                }
            }]
```

The YAML notation spells the same with prefixes, which its header declares; see
[DEXPI profiles in the YAML notation](yaml.md#dexpi-profiles). Writing JSON needs no registry;
writing YAML takes one for its prefixes. The JSON loaders, `load_model` and the YAML notation read
with the registry:

```python
from pydexpi import load_json_file
from pydexpi.loaders.yaml_notation import load_yaml_file, save_yaml

model = load_json_file("plant.json", schema_registry=registry)
read = load_yaml_file("plant.dexpi.yaml", schema_registry=registry)
save_yaml(read.model, "plant", read.metadata, schema_registry=registry)  # byte for byte
```

Each profile a document names must be loaded into the registry; nothing is fetched. JSON names an
extension property by its qualified name only. A strict load of a document that writes classes or
values of a profile without naming it is refused, as is one naming a profile the registry does not
hold; a document naming none (no `"profiles"`, or an empty list) is standard DEXPI. The document
is read with those profiles, and only those: a class or extension of another is an error. The
model is *bound* to them: its root, every object of a profile class and every object a property
of them applies to record their URIs, even where they hold no extension value, which is what a
required extension left out looks like. Such an object stays bound when it is validated alone or
taken into another model. The model is checked against the profiles: a broken constraint or a
value that does not fit is an ERROR, and fails a strict load; a constraint that applies but is
not evaluated would be a WARNING (since stage 4 there is none). A document that names no profile is standard DEXPI, read and bound
to nothing, whichever registry reads it. Validation with a registry checks a model against the
same profiles: those its document names, and those its classes and values use.

Validation takes the registry too -- `pydexpi.validation.validate` and `validate_objects`, and
the same methods of a `ValidationEngine` -- and returns one `ProfileValidationReport`:

```python
from pydexpi.validation import validate

report = validate(model, schema_registry=registry)
report.standard, report.profile, report.unevaluated, report.passed
```

`unevaluated` names the profile constraints that apply but are not evaluated, and a report with
any never `passed`; since stage 4 every constraint a profile states is evaluated. Without a
registry, validation refuses a model with profile information.

## The command line

`pydexpi info`, `validate`, `convert`, `diff`, `git-projection`, `yaml export` (with its
`--against` file) and `yaml import` take `--profile PATH`, once per profile, each after the
profiles it imports, for JSON, YAML and DEXPI XML alike: `convert` and `yaml import` write DEXPI
XML with the profiles. `yaml relabel` reads standard models only. Without it, a JSON or YAML
document that names a profile is refused in one message, and so is a DEXPI XML document whose
types or properties use a prefix it imports from no DEXPI model: "imports <source> as <prefix>
and spells names with it; pass --profile with that profile, or --without-profiles to read
without it". With `--without-profiles` such a document is read as the library reads it without a
registry, strictly, as before profiles; `--lenient` reads it so too, and also keeps objects that
omit mandatory attributes. `convert --fast` reads no profile: for such a document, or a JSON document naming a
profile, it says so in one line and takes the validated route, which refuses it the same way.
An operation that cannot handle profile
information yet -- the model summary of `info`, the review projection -- refuses the model in one
message too, never with a traceback. `validate --profile` reports each broken
profile constraint as `Mandatory` under the rule `profile`.

## Generic operations

The diff and the connectivity diff, the canonical hashes and equality, `model_digest`, the model
toolkit's traversal (`get_all_instances_in_model`), the query index and search, and the graph
validation rules include extension properties by default. The diff reports an extension
property by its qualified name, `<model uri>#<path>`, in the category the profile gives it. The
diff and the hashes compare a property of several values in order where the profile declares it
`isOrdered`, and as a multiset otherwise. Extension properties connect nothing: connectivity is
what segments and connections say in their standard fields, and a segment an extension composes
connects like any other.

The attribute getters of `pydexpi.toolkits.base_model_utils` -- `get_composition_attributes`,
`get_reference_attributes`, `get_data_attributes` -- return standard fields. Each refuses an
object holding an extension value of its category, which it would leave out. `standard_fields_only=True`
asks for the standard fields alone, and `extension_attributes(obj, category)` returns the
extension properties, keyed by qualified name, without a registry. Code that walks a model
merges the two:

```python
from pydexpi.toolkits.base_model_utils import extension_attributes, get_composition_attributes

composed = {
    **get_composition_attributes(obj, standard_fields_only=True),
    **extension_attributes(obj, "composition"),
}
```

## What refuses a profile model

These raise `pydexpi.profiles.ProfileInformationError` for a model that holds an extension value,
an object of a profile class or a bound profile, naming what it holds: the exporter behind the
JSON writers used on its own (`JsonSerializer.serializer`), the YAML notation without a registry,
a value record (`pydexpi.loaders.value_codec`), the review projection, the graph exports
(GraphML, Neo4j, the LLM context), `summarize_model`, the tables, the SVG drawing,
`get_instances_with_attribute`, `get_objects_referencing` and the model toolkit's functions that
remove or replace objects, Pydantic's `model_dump` and `model_dump_json` of a pyDEXPI object, and
validation without a registry. Pydantic's other routes
to a pyDEXPI object -- one nested in a model of your own, a `TypeAdapter`, `to_json`, a
`RootModel` -- do not pass through `model_dump` and are not guarded: a serializer on every object
would cover them, but costs 1.5 to 5 times as much on every Pydantic dump of a standard model.
Pydantic's dumps are not complete for standard models either: without `serialize_as_any=True`
they write an object as the class its field declares, so `model.model_dump()` writes the
`conceptualModel` as a `ConceptualModel` and drops all of a `PlantModel`'s content. pyDEXPI's
writers -- JSON, the YAML notation, DEXPI XML -- are the complete route.
The explicit standard-only routes are `standard_fields_only=True` of the exporter, which the
JSON writers use before adding the profile information themselves, of the attribute getters
and of `get_instances_with_attribute`.

## DEXPI XML

DEXPI XML reads and writes profile information with a registry (ADR 0004, stage 5). The
convention is pyDEXPI's choice where the DEXPI specification is still open, and provisional until
the specification settles it:

```xml
<Import prefix="Example" source="https://example.org/dexpi/profiles/Example/1.0"/>
...
<Object id="N1" type="Plant/ProcessEquipment.Nozzle">
  <Data property="Example/Profile.NozzleExtension.NominalDiameter">
    <AggregatedDataValue type="Core/PhysicalQuantities.PhysicalQuantity">...</AggregatedDataValue>
  </Data>
  <Data property="Example/Profile.NozzleExtension.Facing">
    <DataReference data="Example/Profile.FlangeFacing.RaisedFace"/>
  </Data>
  <References objects="#PIF1" property="Example/Profile.NozzleExtension.ConnectedInstrument"/>
</Object>
<Object id="FM1" type="Example/Profile.FlowMeter">...</Object>
```

```python
from pydexpi import load_xml_file
from pydexpi.loaders import DexpiXmlSerializer

model = load_xml_file("plant.xml", schema_registry=registry)
DexpiXmlSerializer(schema_registry=registry).save(model, "out", "plant")
```

- A document's `<Import>` of a profile the registry holds binds the prefix, the document's own
  spelling, to it, and the document to that profile, as JSON's `"profiles"` does. A `source`
  without a version that one loaded profile's URI extends (`http://www.to.define` for
  `http://www.to.define/DiscProfile/0.6.7`) is refused by a strict load, which names the URI, and
  bound with a WARNING by a lenient one. Read with a registry, an import of anything that is no
  DEXPI model and whose prefix a name uses -- a type, a property, a literal, a name reference --
  is a profile the registry lacks: a strict load refuses the document; a lenient one reports the
  import and each name, leaves out each value, and reads a type or a literal by its last
  segments. An import no name uses is read past, as another vendor's model may be. A prefix
  imported twice from different sources is refused by a strict load where a name uses it, and a
  WARNING otherwise; a profile imported under two prefixes is read under both. A profile
  imported under the name of a DEXPI model (`Process`) is refused.
- Without a registry, and for every prefix neither bound to a loaded profile nor imported as
  above, a document reads exactly as before profiles: a type by its last segment, and a
  property spelled with a prefix through the standard fields, which report it as no attribute
  of the class, a WARNING. A prefix named like a DEXPI model -- `Core`, `Plant`, `Process`,
  `Builtin`, `MetaData` -- is read as standard whatever its source, with a registry too. The
  library cannot tell a profile's `<Import>` from another vendor's model, so a document with
  profile information read without its registry loads with a WARNING for each such property,
  and without its profile classes' objects, as any document with classes pyDEXPI does not
  know; it holds no profile information then. The command line refuses such a document instead
  (above).
- The writer spells the full name reference: `type="<prefix>/<Package>.<Class>"`,
  `property="<prefix>/<Package>.<Owner>.<Property>"`, a literal
  `<DataReference data="<prefix>/<Package>.<Enumeration>.<Literal>"/>`, and imports every profile
  the model uses under the registry's prefixes. The reader also takes the short
  `<prefix>/<Name>` where it names one class, or one property applicable to the object's class,
  and a bare name on an object of a profile class where that class or a profile supertype
  declares exactly one property of that name and no standard field has it, as DEXPI writes a
  class's own properties. A short form that names several is refused by a strict load, naming
  each full form, and reported and left out by a lenient one; the full form always reads, and
  `SchemaRegistry.name_clashes` lists each pair of properties of a profile that share a name and
  apply to one class. Any other bare name is a standard property; an unknown one is a WARNING as
  before, now with the prefixed form it may mean. The qualified form `<model uri>#<path>` is
  JSON's: DEXPI XML does not read it.
- Values are typed XSD elements, so a text that looks like a date stays a text; a composition is a
  `<Components>` built in the document's one id space, a reference a `<References objects>` of
  `#id`s. A name reference among those objects names reference data of a profile model, a datum
  ([Reference data](#reference-data)): `objects="Codes/Codes.TypeCodes.Motor"`, also read as
  `Codes/Motor` where the name is one datum's, and written in full. One the document's profiles do
  not hold, and one spelled with a prefix the document does not bind to a profile, is an ERROR,
  never read as an id. So is a datum named by a standard reference field, with a message
  saying so.
- Every value that cannot be read is an ERROR with its line and its XML -- text where a value's
  element goes, several values for a property of one, a reference left dangling because what
  it refers to was left out -- and a strict load with any, or with a profile constraint not met
  (reference data a model refers to that cannot be built included), returns no model. An empty
  element of a property of one value is no value. A model without profile information is
  written byte for byte as before.
- The writer spells a profile that the export metadata imports with the metadata's prefix, and
  refuses, before writing anything, a model composed so deeply that a reader would refuse the
  document (more than 256 elements deep, libxml2's limit, which pyDEXPI's parser keeps).

A profile that imports DEXPI 2.0.0 is read as importing 2.0.1: its names go through the renames
of the DEXPI 2.0 conversion (`PercentageUnit` is `RatioUnit`), and
`SchemaRegistry.migration_notes` lists each import and name that changed. A name DEXPI 2.0.1 does
not have stays an error.

Without a registry, an export of a model with profile information fails by default with a
`ProfileExportError`, and writes nothing. A lossy export, for a reader without profile support,
is an explicit opt-in:

```python
from pydexpi.loaders import DexpiXmlSerializer

export = DexpiXmlSerializer().export_lossy(model)
print(export.report)
```

It leaves the extension values out and writes an object of a profile class as the nearest
*concrete* DEXPI class it derives from that fits everywhere the object is composed or referred to.
Where none does -- an object of a profile class without a DEXPI supertype among them -- the
lossy export is refused too. The document is valid standard DEXPI, the model
is unchanged, and the report lists every omitted value, every class written as a DEXPI class,
every reference to such an object and the profiles the document was bound to.

## API

The registry, its names, the validation report and the XML report are in the
[API reference](api-reference.md#dexpi-profiles).
