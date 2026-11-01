"""Execute the skill's fenced Python recipes in isolated namespaces.

The skill's recipes use only what this package provides: every ``pydexpi`` name a recipe
imports resolves here, skipped recipes included.
"""

import ast
import copy
import importlib
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

from pydexpi import get_graph, load_xml_file
from pydexpi.loaders.public import load_xml_with_report
from pydexpi.pydexpi_classes.plant import processEquipment
from pydexpi.toolkits.model_toolkit import get_instances_with_attribute
from tests.conftest import REFERENCE_PID_XML

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".claude/skills/pydexpi/workflows.md"
SKIP = "# recipe-test: skip - "


@dataclass(frozen=True)
class Recipe:
    line: int
    code: str
    reason: str | None = None


def python_recipes(text):
    """Every Python fence, with a visible first-line opt-out and its source location."""
    recipes = []
    for match in re.finditer(r"^```python[ \t]*\n(.*?)^```[ \t]*$", text, re.M | re.S):
        code = match.group(1)
        lines = code.splitlines()
        reason = lines[0][len(SKIP) :].strip() if lines and lines[0].startswith(SKIP) else None
        if "# recipe-test: skip" in code and (
            not reason or any("# recipe-test: skip" in line for line in lines[1:])
        ):
            raise ValueError("A recipe opt-out must be its first line and include a reason")
        recipes.append(Recipe(text[: match.start()].count("\n") + 2, code, reason))
    return recipes


def unresolved_imports(code):
    """The ``pydexpi`` modules and names *code* imports that this package does not provide."""
    missing = []
    for node in ast.walk(ast.parse(code)):
        if isinstance(node, ast.Import):
            targets = [(alias.name, None) for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            targets = [(node.module, alias.name) for alias in node.names]
        else:
            continue
        for module_name, name in targets:
            if module_name != "pydexpi" and not module_name.startswith("pydexpi."):
                continue
            try:
                module = importlib.import_module(module_name)
            except ImportError:
                missing.append(module_name)
                continue
            if name in (None, "*") or hasattr(module, name):
                continue
            try:
                importlib.import_module(f"{module_name}.{name}")
            except ImportError:
                missing.append(f"{module_name}.{name}")
    return missing


RECIPES = python_recipes(WORKFLOWS.read_text(encoding="utf-8"))


@pytest.fixture
def recipe_namespace(loaded_example_dexpi, tmp_path, monkeypatch):
    """The documented shorthand names, all resolved against one fresh reference P&ID.

    File examples use temporary aliases of committed documents. Execution can
    mutate its model and write exports without touching another recipe or the repo.
    """
    monkeypatch.chdir(tmp_path)
    (tmp_path / "out").mkdir()
    data = REPO_ROOT / "data"
    for alias, source in {
        "plant.xml": REFERENCE_PID_XML,
        "plant.json": data / "reference_pid.json",
        "process.xml": data / "dexpi_2_0_1/synthetic_process.xml",
        "TennesseeEastman-vpd-enriched.xml": data
        / "dexpi_process_examples/Tennessee Eastman - Semantum export/TennesseeEastman-vpd-enriched-corrected.xml",
    }.items():
        (tmp_path / alias).write_bytes(source.read_bytes())
    model = loaded_example_dexpi

    def by_id(object_id):
        return get_instances_with_attribute(model, "id", object_id)[0]

    pump = by_id("CentrifugalPump1")
    segment = by_id("PipingNetworkSegment2")
    return {
        "__name__": "__recipe__",
        "Path": Path,
        "copy": copy,
        "model": model,
        "old": model,
        "pump": pump,
        "process_model": load_xml_file(data / "dexpi_2_0_1/synthetic_process.xml"),
        "obj": pump,
        "objs": [pump],
        "obj_id": pump.id,
        "valve_id": "BallValve1",
        "nozzle_id": "Nozzle3",
        "src": "CentrifugalPump1",
        "dst": "Tank1",
        "edited_segment": segment,
        "processEquipment": processEquipment,
        "load_xml_file": load_xml_file,
        "load_xml_with_report": load_xml_with_report,
        "get_graph": get_graph,
        "g": get_graph(model),
    }


def execute_recipe(recipe, namespace):
    # Padding makes tracebacks point to the exact line in workflows.md.
    exec(compile("\n" * (recipe.line - 1) + recipe.code, str(WORKFLOWS), "exec"), namespace)


@pytest.mark.parametrize("recipe", RECIPES, ids=lambda recipe: f"workflows-line-{recipe.line}")
def test_workflow_recipe_runs(recipe, recipe_namespace):
    if recipe.reason:
        pytest.skip(recipe.reason)
    execute_recipe(recipe, recipe_namespace)


def test_recipe_extraction_and_opt_out_are_explicit():
    recipes = python_recipes(
        "```python\nx = 1\n```\n```python\n# recipe-test: skip - needs a UI resolver\nx = missing\n```\n"
    )
    assert len(recipes) == 2
    assert recipes[0].reason is None
    assert recipes[1].reason == "needs a UI resolver"
    # Losing collection must not turn the suite silently green.
    assert len(RECIPES) >= 15
    with pytest.raises(ValueError, match="first line"):
        python_recipes("```python\nx = 1\n# recipe-test: skip - hidden\n```\n")


def test_no_recipe_needs_what_the_package_does_not_provide():
    """Every recipe runs with this package alone."""
    foreign = {
        recipe.line: missing for recipe in RECIPES if (missing := unresolved_imports(recipe.code))
    }
    assert foreign == {}, (
        f"workflows.md recipes import what this package does not provide: {foreign}"
    )
