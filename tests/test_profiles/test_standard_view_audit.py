"""Every explicit standard-only view in pyDEXPI is accounted for (ADR 0004, stage 4, S6).

The getters of `base_model_utils` refuse an object holding extension values of their category;
``standard_fields_only=True`` asks for its standard fields alone. Where an operation does that and
forgets the extension properties, they are lost without a word -- the one silent failure P2 can
have. So each such call in ``pydexpi/`` is listed here: either its function merges the extension
properties (`extension_attributes`, or the diff engine's `_attributes`, which does), or the reason
it may read standard fields alone is given. A new call fails this test until it is listed, and so
does one passing the flag as a variable, which may be True. Not covered: a flag passed in
``**kwargs``, and a walker that reads ``model_fields`` or ``__dict__`` without the getters.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pydexpi

ROOT = Path(pydexpi.__file__).parent

#: ``<module path>::<function>`` of each call, and None where the function merges extension
#: properties, or why it may read standard fields alone.
AUDITED: dict[str, str | None] = {
    "diff/connectivity.py::has_piping_segments.walk": None,
    "diff/engine.py::_attributes": None,
    "diff/engine.py::_paired": None,
    "diff/semantic_equality.py::TagEquality._fallback_equality": None,
    "query/index.py::ModelIndex._build_parent_index": None,
    "toolkits/model_toolkit.py::get_all_instances_in_model.discover_instances": None,
    "validation/rules/model_composition_tree_unique.py::ModelCompositionTreeUnique._find_duplicates": None,
    "validation/rules/model_references_in_composition_tree.py::ModelReferencesInCompositionTree._find_missing_references": (
        "standard references only; a dangling extension reference is reported by the profile "
        "checks (graph_issues), with the instances it checks against including what extension "
        "compositions compose"
    ),
    "versioning/_index.py::_ModelIndex._visit": None,
    "versioning/projection.py::_Tokens._assign.visit": None,
    "versioning/projection.py::_Tokens._content": None,
    "loaders/yaml_notation.py::_composed_objects": None,
    "loaders/yaml_notation.py::_composition_lists": None,
    "loaders/json_serializer.py::JsonSerializer.__init__": (
        "the writer of the standard blocks; write_profile_information adds every extension "
        "property to what it wrote"
    ),
    "loaders/xml_profiles.py::write_document": (
        "the DEXPI XML writer of profile models: its object hook writes every extension "
        "property of each object the exporter writes, after its standard fields"
    ),
    "loaders/tree_ref_base/exporter.py::_composition_cycle": (
        "searches the walk the exporter makes, which follows standard compositions; a cycle "
        "through an extension composition is refused before (refuse_broken_graph)"
    ),
    "loaders/tree_ref_base/exporter.py::TreeReferenceExporter._serialize_object": (
        "the exporter's own standard-only mode, which JsonSerializer completes; used on its "
        "own, the exporter refuses profile information first"
    ),
}

#: A call that merges extension properties: `extension_attributes`, or the diff engine's
#: `_attributes`, never a getter whose name ends in ``_attributes``.
MERGES = re.compile(r"(?<!def )(?:\bextension_attributes|(?<![\w.])_attributes)\(")


class _StandardViews(ast.NodeVisitor):
    """Collects the ``standard_fields_only=True`` calls of one module."""

    def __init__(self, module: str, source: str, found: dict[str, str]) -> None:
        self.module, self.source, self.found = module, source, found
        self.scopes: list[ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef] = []

    def scoped(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        self.scopes.append(node)
        self.generic_visit(node)
        self.scopes.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = scoped

    def visit_Call(self, node: ast.Call) -> None:
        if any(
            k.arg == "standard_fields_only"
            and not (isinstance(k.value, ast.Constant) and k.value.value is False)
            for k in node.keywords
        ):
            name = ".".join(scope.name for scope in self.scopes)
            function = next(s for s in reversed(self.scopes) if not isinstance(s, ast.ClassDef))
            self.found[f"{self.module}::{name}"] = (
                ast.get_source_segment(self.source, function) or ""
            )
        self.generic_visit(node)


def standard_views() -> dict[str, str]:
    """``<module path>::<function>`` of each ``standard_fields_only=True`` call in pydexpi, and
    the source of the function around it."""
    found: dict[str, str] = {}
    for path in sorted(ROOT.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        _StandardViews(path.relative_to(ROOT).as_posix(), source, found).visit(ast.parse(source))
    return found


def test_every_standard_only_view_is_audited():
    assert set(standard_views()) == set(AUDITED)


def test_each_function_said_to_merge_does():
    for key, source in standard_views().items():
        if AUDITED.get(key) is None:
            assert MERGES.search(source), f"{key} reads standard fields alone"


def test_a_getter_call_is_no_merge():
    """The check above would pass vacuously if a getter's own call counted as a merge."""
    assert not MERGES.search("get_composition_attributes(obj, standard_fields_only=True)")
    assert not MERGES.search("bmu.get_data_attributes(obj)")
    assert MERGES.search("values += extension_attributes(obj, 'composition')")
    assert MERGES.search("found = _attributes(obj1, category)")
    assert MERGES.search("bmu.extension_attributes(instance, 'composition')")
    assert not MERGES.search("def _attributes(obj, category):")
