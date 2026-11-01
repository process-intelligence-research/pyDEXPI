# Saved DEXPI documents for the tests

Some tests need a model that is tedious to build by hand: a drawn block flow diagram, a step
hierarchy with delegated ports, a piping run through two tees, the reference P&ID with a segment
removed. Those models are saved here as pyDEXPI JSON documents, and the tests load them with
`tests.fixtures.load_fixture(name)`.

The documents were generated outside this repository and are kept byte-stable: do not reformat or
re-serialize them, and do not edit them by hand. Every id in them is fixed, so a test may name
objects by id; the originating system's version is stamped as `test-fixture`.

## The documents

| File | What it holds |
| --- | --- |
| `simple_segment.json` | a plant model with one piping segment: 3 ball valves and 3 pipes |
| `simple_segment_two_valves.json` | the same with 2 valves |
| `simple_segment_appended_pipe.json` | `simple_segment` with a pipe appended at its open end |
| `simple_dexpi_model.json` | a small plant model holding one segment |
| `simple_tagged_model.json` | tank TK-101, pump P-201 and a valve between them |
| `piping_run_<name>.json`, `piping_run_<name>.handles.json` | a run through two tees, for `left_to_right`, `right_to_left`, `reversed_flow`, `right_to_left_reversed_flow`; the handles hold the ids of the trunk, the run in flow order, each tee with its nodes, branch and continuation, the first branch and its valve |
| `reference_pid_new_tank.json` | `data/reference_pid.json` with a Tank T-NEW at (5, 5); its "before" is `data/reference_pid.json` itself, with the same ids |
| `reference_pid_dead_tee.json` | `data/reference_pid.json` without `PipingNetworkSegment15`, the branch of tee C8 |
| `reference_pid_json_revision.json` | `data/reference_pid.json` with the first tagged item retagged RETAGGED and a Tank T-777 added |
| `process_document.json` | a small process model (block flow diagram) |
| `process_sheet.json` | that document with a sheet |
| `drawn_document.json` | that sheet with its steps and connections drawn |
| `drawn_document_with_energy_flow.json` | that drawing with a drawn thermal energy flow Q-1 (S-101 -> R-101) |
| `process_document_with_measuring_activity.json` | the process model with an information flow and a measuring activity |
| `hierarchy_document_undelegated.json` | a process model with steps inside steps |
| `hierarchy_document.json` | the same with F-1's source port delegated to M-1 and on to M-2; same ids as the undelegated one |
| `drawn_hierarchy.json` | the hierarchy, drawn |
| `drawn_hierarchy_two_deep.json` | the hierarchy with steps R-101, M-1, S-101 and SNK-1, drawn |
| `drawn_with_an_activity.json` | a drawn process model with an instrumentation activity |
| `drawn_with_an_activity_drawn.json` | that document with the activity TI-1 drawn at (100, 50) |
| `instrumented_measuring_mass_flow.json` | a process model whose TI-101 measures F-1's `massFlow[0]` |

Documents of one group come from one build, so a document derived from another shares its ids:
`drawn_document` holds `process_document`'s steps under the same ids, and `hierarchy_document` is
`hierarchy_document_undelegated` with two ports more.

## Reading them

```python
from tests.fixtures import find, find_id, fixture_handles, load_fixture

model = load_fixture("drawn_document")  # a fresh copy on every call, same ids
segment = load_fixture("simple_segment", fresh_ids=True)  # every id new: an independent instance
reactor = find(model, "R-101")  # the one object with that identifier
handles = fixture_handles("piping_run_left_to_right")
```

Every load is strict. Each document is loaded once per session and copied by unpickling.
