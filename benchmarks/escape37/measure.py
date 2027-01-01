"""The measurements: each function returns one section of the results as plain data.

The scenario numbers of the XML and INI methods come from files, so that they include what an
export and a fresh load do to a model: ids are minted again on every load. The Git projection
and the semantic diff are measured on copies of one loaded model, which keep their ids.
"""

import copy
from collections import deque
from collections.abc import Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from benchmarks.escape37.baselines import ini, xml
from benchmarks.escape37.scenarios import BASE_MODEL, SCENARIOS, apply, composites, load
from pydexpi.diff import render_category_report_projection
from pydexpi.diff.default_diff import id_diff
from pydexpi.diff.results import DiffResult
from pydexpi.loaders import DexpiXmlSerializer
from pydexpi.pydexpi_classes import EngineeringModel
from pydexpi.pydexpi_classes._base import PyDexpiBaseModel, PyDexpiDataTypeBaseModel
from pydexpi.versioning import diff_chain, diff_projections, model_to_projection

DATA = Path(__file__).resolve().parent / "data"

#: The revisions of the AEM P&ID, in order.
REVISIONS = ("v3", "v4", "v5", "v6", "v7", "v8")

_TAG_ATTRIBUTES = (
    "tagName",
    "subTagName",
    "lineNumber",
    "segmentNumber",
    "pipingComponentNumber",
    "actuatingSystemNumber",
    "instrumentationLoopFunctionNumber",
    "processInstrumentationFunctionNumber",
    "processSignalGeneratingFunctionNumber",
)
_GRAPHICAL_ATTRIBUTES = {"diagram", "shapeCatalogues"}


def _objects(model: EngineeringModel) -> Iterator[tuple[PyDexpiBaseModel, bool]]:
    """Yield each object of the model once, and whether it belongs to the drawing.

    References are followed as well as compositions, breadth first. Data-type values (units,
    colours) are not objects of their own.
    """
    seen = {id(model)}
    queue: deque[tuple[PyDexpiBaseModel, bool]] = deque([(model, False)])
    while queue:
        obj, graphical = queue.popleft()
        yield obj, graphical
        for name in type(obj).model_fields:
            value = getattr(obj, name, None)
            for child in value if isinstance(value, (list, tuple)) else [value]:
                if (
                    isinstance(child, PyDexpiBaseModel)
                    and not isinstance(child, PyDexpiDataTypeBaseModel)
                    and id(child) not in seen
                ):
                    seen.add(id(child))
                    queue.append((child, graphical or name in _GRAPHICAL_ATTRIBUTES))


def id_stability() -> dict:
    """Count the objects of the base model that carry a tag, the only id DEXPI 1.3 keeps stable."""
    tagged = {True: 0, False: 0}
    total = {True: 0, False: 0}
    for obj, graphical in _objects(load(BASE_MODEL)):
        total[graphical] += 1
        tagged[graphical] += any(
            getattr(obj, name, None) not in (None, "") for name in _TAG_ATTRIBUTES
        )
    return {
        "file": BASE_MODEL.name,
        "total": sum(total.values()),
        "tagged": sum(tagged.values()),
        "untagged": sum(total.values()) - sum(tagged.values()),
        "non_graphical": total[False],
        "non_graphical_untagged": total[False] - tagged[False],
    }


def _scenario_file(work_dir: Path, key: str, suffix: str) -> Path:
    return work_dir / f"{BASE_MODEL.stem}.{key}{suffix}"


def _edited(*sids: str) -> tuple[EngineeringModel, str]:
    """Load the base model again and apply the scenarios to it."""
    model = load(BASE_MODEL)
    return model, apply(model, *sids)


def _count_xml(method: str, old: Path, new: Path) -> int:
    return xml.METHODS[method](old, new)


def xml_noise(
    work_dir: Path,
    methods: Iterable[str],
    sids: Iterable[str] = tuple(SCENARIOS),
    workers: int | None = None,
) -> dict:
    """Count what each XML method reports per scenario, in two cases.

    Case A compares the DEXPI 1.3 original with the DEXPI 2.0 export of the edited model, case B
    two DEXPI 2.0 exports by the same tool.
    """
    serializer = DexpiXmlSerializer()
    for sid in ("S0", *sids):
        model, _ = _edited(*([] if sid == "S0" else [sid]))
        path = _scenario_file(work_dir, sid, ".xml")
        serializer.save(model, str(path.parent), path.stem)

    bases = {"noise_a": BASE_MODEL, "noise_b": _scenario_file(work_dir, "S0", ".xml")}
    tasks = [(case, sid, method) for case in bases for sid in sids for method in methods]
    result: dict = {case: {sid: {} for sid in sids} for case in bases}
    with ProcessPoolExecutor(workers) as pool:
        counts = pool.map(
            _count_xml,
            [method for _, _, method in tasks],
            [bases[case] for case, _, _ in tasks],
            [_scenario_file(work_dir, sid, ".xml") for _, sid, _ in tasks],
        )
        for (case, sid, method), count in zip(tasks, counts, strict=True):
            result[case][sid][method] = count
            print(f"  {case[-1].upper()} {sid} {method:<9} {count:>7,}", flush=True)
    return result


def _ini_counts(old: Path, new: Path) -> dict[str, int]:
    return {
        "atomic": len(ini.atomic_change_lines(str(old), str(new))),
        "semantic": len(ini.hlc_agg(old, new)),
    }


def ini_scenarios(
    work_dir: Path,
    sids: Iterable[str] = tuple(SCENARIOS),
    pairs: Iterable[tuple[str, str]] | None = None,
) -> dict:
    """Count the changes the INI baseline reports per scenario and per pair of edits."""
    base = _scenario_file(work_dir, "S0", ".ini")
    ini.write_projection(load(BASE_MODEL), base)
    result: dict = {"singles": {}, "composites": {}}
    for kind, cases in (
        ("singles", [(sid,) for sid in sids]),
        ("composites", composites() if pairs is None else pairs),
    ):
        for case in cases:
            key = "".join(case)
            model, note = _edited(*case)
            path = _scenario_file(work_dir, key, ".ini")
            ini.write_projection(model, path)
            result[kind][key] = {"note": note, **_ini_counts(base, path)}
            print(f"  {key:<5} {_ini_counts(base, path)}", flush=True)
    return result


def ini_report(work_dir: Path) -> str:
    """Return both INI reports for S4, as ``dexpidiff -a -s`` printed them (a figure)."""
    base, edited = (_scenario_file(work_dir, key, ".ini") for key in ("S0", "S4"))
    atomic = ini.diff_sections(str(base), str(edited), display1=base.name, display2=edited.name)
    semantic = ini.format_semantic_diff(ini.hlc_agg(base, edited), base.name, edited.name)
    return f"\n===== [ atomic ] =====\n{atomic}\n\n===== [ semantic ] =====\n{semantic}"


def _changed_objects(result: DiffResult) -> int:
    return (
        len(result.added_objects)
        + len(result.removed_objects)
        + len(result.moved_objects)
        + len(result.modified_objects)
    )


def git_scenarios(
    sids: Iterable[str] = tuple(SCENARIOS), pairs: Iterable[tuple[str, str]] | None = None
) -> dict:
    """Count the changes pyDEXPI reports per scenario and per pair of edits.

    ``atomic`` counts the changed lines of the Git projection, ``semantic`` the objects of
    ``pydexpi diff --semantic-only``. The ``_conceptual`` and ``_all`` counts swap the scope of
    the two: without the drawing, and with it.
    """

    def lines(model: EngineeringModel, graphics: bool) -> list[str]:
        return model_to_projection(model, include_graphics=graphics).splitlines()

    base = load(BASE_MODEL)
    base_lines = {graphics: lines(base, graphics) for graphics in (True, False)}
    result: dict = {"singles": {}, "composites": {}}
    for kind, cases in (
        ("singles", [(sid,) for sid in sids]),
        ("composites", composites() if pairs is None else pairs),
    ):
        for case in cases:
            model = copy.deepcopy(base)
            apply(model, *case)
            diff = id_diff(base, model)
            counts = {
                "atomic": xml.changed_lines(base_lines[True], lines(model, True)),
                "atomic_conceptual": xml.changed_lines(base_lines[False], lines(model, False)),
                "semantic": _changed_objects(diff.semantic_only()),
                "semantic_all": _changed_objects(diff),
            }
            result[kind]["".join(case)] = counts
            print(f"  {''.join(case):<5} {counts}", flush=True)
    return result


def git_report() -> str:
    """Return ``pydexpi diff --projection --report category --depth 3`` for S4 (a figure)."""
    base = load(BASE_MODEL)
    edited = copy.deepcopy(base)
    apply(edited, "S4")
    old, new = (
        model_to_projection(model, include_graphics=False, connection_names=True)
        for model in (base, edited)
    )
    return render_category_report_projection(diff_projections(old, new), depth=3)


def _ini_text_lines(path: Path) -> list[str]:
    """Return the lines a text diff of the INI projection compares: no ids, no blank lines."""
    return [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("id")
    ]


def revision_series(work_dir: Path, revisions: Iterable[str] = REVISIONS) -> dict:
    """Count the changes between adjacent revisions of the AEM P&ID, in both projections."""
    revisions = list(revisions)
    projections, models = {}, []
    for revision in revisions:
        model = load(DATA / f"AEM.{revision}.xml")
        ini.write_projection(model, work_dir / f"AEM.{revision}.ini")
        projections[revision] = model_to_projection(model, include_graphics=False)
        models.append((revision, model))

    result = {}
    for transition in diff_chain(models, projection=True, semantic_only=True).transitions:
        old, new, diff = transition.old, transition.new, transition.diff
        old_ini, new_ini = (work_dir / f"AEM.{revision}.ini" for revision in (old, new))
        ini_counts = _ini_counts(old_ini, new_ini)
        counts = {
            "ini_naive": xml.changed_lines(_ini_text_lines(old_ini), _ini_text_lines(new_ini)),
            "ini_atomic": ini_counts["atomic"],
            "ini_semantic": ini_counts["semantic"],
            "git_atomic": xml.changed_lines(
                projections[old].splitlines(), projections[new].splitlines()
            ),
            "git_semantic": len(diff.added) + len(diff.removed) + len(diff.modified),
            "git_added": len(diff.added),
            "git_removed": len(diff.removed),
            "git_modified": len(diff.modified),
            "git_rewired": sum(
                len(obj.connections_added) + len(obj.connections_removed) for obj in diff.modified
            ),
        }
        result[f"{old}_{new}"] = counts
        print(f"  {old} -> {new} {counts}", flush=True)
    return result
