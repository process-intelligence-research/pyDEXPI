"""The INI projection of dexpidiff: a DEXPI model written as nested INI sections.

A section path is built from tag names (``[EQUIPMENT.H1007.nozzles.N1]``), so it doubles as the
structural identity the semantic diff matches on.
"""

import re
import string
from pathlib import Path

from benchmarks.escape37.baselines.ini.connections import extract_connections
from pydexpi.pydexpi_classes import EngineeringModel


def _prune_empty(obj):
    """
    Recursively remove empty dicts, lists, strings, and None values.
    Returns the cleaned object, or None if it becomes empty.
    """

    # Case 1: dict
    if isinstance(obj, dict):
        # remove dicts with only "uri"-keys
        if set(obj.keys()) == {"uri"}:
            return None
        cleaned = {}
        for k, v in obj.items():
            pruned = _prune_empty(v)
            if pruned is not None:
                cleaned[k] = pruned
        return cleaned or None  # empty dict → remove

    # Case 2: list
    if isinstance(obj, list):
        cleaned = [_prune_empty(x) for x in obj]
        cleaned = [x for x in cleaned if x is not None]
        return cleaned or None  # empty list → remove

    # Case 3: scalar
    if obj in ("", None):
        return None

    return obj


class_mapping = {
    "EQUIPMENT": {
        "class": [
            "taggedPlantItems",
        ],
        "tags": ["tagName", "subTagName"],
    },
    "ACTUATORS": {
        "class": [
            "actuatingSystems",
        ],
        "tags": [
            "actuatingSystemNumber",
        ],
    },
    "LOOPS": {
        "class": [
            "instrumentationLoopFunctions",
        ],
        "tags": [
            "instrumentationLoopFunctionNumber",
        ],
    },
    "INSTRUMENTATION": {
        "class": [
            "processInstrumentationFunctions",
        ],
        "tags": [
            "processInstrumentationFunctionNumber",
        ],
    },
    "SENSORS": {
        "class": [
            "processSignalGeneratingSystems",
        ],
        "tags": ["processSignalGeneratingFunctionNumber"],
    },
    "PIPING": {
        "class": [
            "pipingNetworkSystems",
        ],
        "tags": [],
    },
}


def dexpi_to_ast(dexpi: EngineeringModel) -> dict:
    ast: dict = {}

    for key in class_mapping:
        ast[key] = []
        for c in class_mapping[key]["class"]:
            items = getattr(dexpi.conceptualModel, c, None)
            if items is not None:
                for item in items:
                    ast[key].append(item.model_dump())

    ast["CONNECTIONS"] = extract_connections(dexpi)

    return _prune_empty(ast)  # type: ignore


def get_name(item, index):
    """Return a human-friendly name for list elements."""
    if isinstance(item, dict):
        for key in ("tagName", "subTagName"):
            if item.get(key):
                return str(item[key])
    return f"_{index}"


def write_ini(ast: dict, filename: Path):
    filename.write_text(ast_to_str(ast), encoding="utf-8", newline="\n")


def ast_to_str(obj, path=""):
    """
    Recursively produce a string representation of a nested dict/list.
    Returns a multiline string.
    """
    lines = []
    _collect_structure(obj, path, lines)
    return "\n".join(lines)


def _emit_section_header(lines: list, path: str):
    lines.append(f"[{path}]")


def _collect_structure(obj, path, lines):
    """Internal recursive worker."""
    # ---------- dict ----------
    if isinstance(obj, dict):
        if path:
            _emit_section_header(lines, path)

        # Scalars
        for key, value in obj.items():
            if not isinstance(value, (dict, list)):
                lines.append(f"{key} = {value}")

        # Nested dicts/lists
        for key, value in obj.items():
            if isinstance(value, (dict, list)):
                new_path = f"{path}.{key}" if path else key
                _collect_structure(value, new_path, lines)
        return

    # ---------- list ----------
    if isinstance(obj, list):
        if not path:
            raise ValueError("Top-level lists without a section name are not allowed")

        _emit_section_header(lines, path)

        # Determine element names
        names = []
        for i, elem in enumerate(obj):
            if not isinstance(elem, dict):
                raise ValueError(
                    f"List elements in section '{path}' must be dicts, got {type(elem).__name__}"
                )
            raw_name = get_name(elem, i)
            names.append(_encode_segment(raw_name))

        for name in names:
            lines.append(name)

        # Recurse into each element
        for i, elem in enumerate(obj):
            elem_name = names[i]
            new_path = f"{path}.{elem_name}"
            _collect_structure(elem, new_path, lines)
        return

    # ---------- scalar ----------
    lines.append(f"{path} = {obj}")


INDEX_NAME = re.compile(r"^_[0-9]+$")
SAFE = set(string.ascii_letters + string.digits + "-")


def _encode_segment(name: str) -> str:
    """
    Encode illegal characters using _XX hex escapes.
    Allowed are letters (A-Z, a-z), digits (0-9), and hypens (_ -),
    everything else becomes _XX (hex code).
    """
    if INDEX_NAME.match(name):
        return name

    out = []
    for ch in name:
        if ch in SAFE:
            out.append(ch)
        else:
            out.append("_" + f"{ord(ch):02X}")

    encoded = "".join(out)

    # Avoid starting with '_' (collides with index-based names)
    # Also avoid collisions with names already starting with 'enc_'
    if encoded.startswith("_") or name.startswith("enc_"):
        encoded = "enc_" + encoded

    return encoded


def write_projection(model: EngineeringModel, filename: Path) -> None:
    """Write the INI projection of ``model`` to ``filename``."""
    write_ini(dexpi_to_ast(model), filename)
