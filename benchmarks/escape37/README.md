# ESCAPE 37 benchmark

Counts the changes that pyDEXPI and simpler comparison methods report for known edits of a P&ID
and for a series of P&ID revisions, and writes the tables and figures of the evaluation section
of the ESCAPE 37 paper on pyDEXPI's diff. The folder is not part of the installed package.

## Run it

From the repository root, in an environment with pyDEXPI's dependencies:

```bash
python -m benchmarks.escape37 --out results
```

This writes seven LaTeX snippets (`ev_*.tex`) and `evaluation_summary.json`, which holds every
number. The XML baselines take minutes; the other sections take seconds.

| Option | Effect |
|---|---|
| `--only ids ini git series` | Measure these sections only and take the rest from the last run. The fifth section is `xml`. |
| `--report-only` | Measure nothing; write the report of the last run again. |
| `--apted` | Also measure the APTED tree edit distance. Takes hours and needs `pip install -e ".[bench]"`. |
| `--workers N` | Processes for the XML baselines. The default is one per CPU. |

The generated models and the results of the last run are kept in `_work/`, which Git ignores;
`--work-dir` puts them elsewhere.

## What is measured

| Section | Data | Methods |
|---|---|---|
| `ids` | Base model | Objects with and without an engineering tag |
| `xml` | S1–S8, against the DEXPI 1.3 original (case A) and a DEXPI 2.0 export (case B) | Line diff, sequence-aligned diff, APTED |
| `ini` | S1–S8 and the 15 pairs of S1–S6 | dexpidiff's INI projection, per line and aggregated |
| `git` | S1–S8 and the 15 pairs of S1–S6 | pyDEXPI's Git projection per line, and `pydexpi.diff` |
| `series` | AEM v3–v8, adjacent revisions | INI and Git projection |

The scenarios are edits of the DEXPI reference P&ID `C01V04-VER.EX01.xml` in
`data/dexpi_training_test_cases/`, defined in `scenarios.py`: S1 renames a tag, S2 removes a
nozzle, S3 changes an equipment type, S4 an attribute, S5 adds equipment, S6 rewires a
connection. S7 moves a line of the drawing and S8 only exports the model again, so any
engineering change reported for those two is noise.

## The INI baseline is frozen

`baselines/ini/` is the prototype that preceded `pydexpi.diff`. It is kept as it was measured,
because the paper compares against its counts. Do not fix or extend it.
`tests/test_benchmarks/` pins some of the published numbers.

## Data: the AEM revision series

`data/AEM.v3.xml` to `data/AEM.v8.xml` are six revisions of the P&ID of Enapter's M16, an AEM
electrolyser, drawn up in a student engineering project at p2o-lab, TU Dresden. They are DEXPI
2.0.1 files written by pyDEXPI 2.1.0.

From v5 on, the device data of 15 instruments (manufacturer, type) is made up; the files mark it
as `synthetic demonstration record`. The drawing title, the drawing name and the vendor of the
originating system were set afterwards, alike in all six files, so they do not show up in a
comparison.

The six files are (c) 2026 p2o-lab, TU Dresden, and licensed under the
[Creative Commons Attribution 4.0 International License](https://creativecommons.org/licenses/by/4.0/)
(CC BY 4.0), unlike the code, which is under pyDEXPI's licence.

The per-transition object counts also come straight from the CLI:

```bash
pydexpi diff --chain benchmarks/escape37/data/revisions.txt --projection --semantic-only
```

Its `rewired` column counts objects. The paper's table counts connection lines, the old and the new
one of each rewired object, so its numbers are twice as high.

Do not edit or reformat the files: the published counts depend on them.
