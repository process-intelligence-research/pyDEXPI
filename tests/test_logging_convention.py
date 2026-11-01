"""pyDEXPI logs diagnostics at DEBUG and nothing louder.

pyDEXPI is embedded in other applications, so its log output lands in someone else's log.
`logging.NullHandler()` on the package root only covers consumers that have not configured
logging; it does not stop propagation, so a consumer calling `logging.basicConfig()` sees
every record pyDEXPI emits at their default level.

Everything pyDEXPI currently logs is either also on a caller-facing channel already -- an
`ErrorRegistry` entry, a raised exception, a returned result -- or is traversal and progress
detail. None of it is a condition the consuming application must act on, so all of it is
DEBUG and the rule and a blanket ban coincide.

If a genuinely actionable, un-reported condition ever needs a WARNING, add it to
`ALLOWED_LOUD_CALLS` with a justification rather than deleting this test -- the same shape
as the `ignore:` exemption list in `[tool.pytest.ini_options]`.
"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "pydexpi"

# Generated Pydantic classes are not hand-edited and contain no logging.
EXCLUDED_DIRS = frozenset({"pydexpi_classes"})

LOUD_METHODS = frozenset({"info", "warning", "warn", "error", "exception", "critical", "fatal"})

# (module path relative to pydexpi/, logger method) pairs that are deliberately above
# DEBUG because the condition is actionable and is NOT reported on any caller-facing
# channel. Each entry needs a justification in the PR that adds it.
ALLOWED_LOUD_CALLS: frozenset[tuple[str, str]] = frozenset(
    {
        # An installed MCP server extension that fails to import is skipped so that the server
        # still starts; its tools are then simply missing, which no reply reports. The operator
        # who installed it has to be told, and the log is the only channel at that point.
        ("mcp_server/extensions.py", "warning"),
        # The same for a CLI plug-in (or the --patch writer) that fails to import: its commands
        # are missing from the help and nothing else says why.
        ("cli.py", "warning"),
    }
)


def _loud_logging_calls(path: Path) -> list[tuple[int, str]]:
    """Return (lineno, method) for each `logger.<loud method>(...)` call in a module."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr in LOUD_METHODS
            and isinstance(func.value, ast.Name)
            and func.value.id == "logger"
        ):
            found.append((node.lineno, func.attr))
    return found


def test_pydexpi_does_not_log_above_debug() -> None:
    """Guard the CONTRIBUTING.md rule against a well-meaning re-escalation."""
    offenders = []
    for module in sorted(PACKAGE_ROOT.rglob("*.py")):
        relative_path = module.relative_to(PACKAGE_ROOT)
        if any(part in EXCLUDED_DIRS for part in relative_path.parts):
            continue
        relative = relative_path.as_posix()
        for lineno, method in _loud_logging_calls(module):
            if (relative, method) in ALLOWED_LOUD_CALLS:
                continue
            offenders.append(f"pydexpi/{relative}:{lineno}: logger.{method}(...)")

    assert not offenders, (
        "pyDEXPI is a library: its log records land in a consuming application's log at "
        "that application's default level. Anything already on a caller-facing channel "
        "(ErrorRegistry, a raised exception, a result object) must be logged at DEBUG. "
        "Use logger.debug(..., exc_info=True), or add a justified entry to "
        "ALLOWED_LOUD_CALLS. Offending calls:\n  " + "\n  ".join(offenders)
    )


def test_guard_would_catch_a_reescalation(tmp_path: Path) -> None:
    """The guard fails on a loud call, rather than passing because it found nothing."""
    module = tmp_path / "noisy.py"
    module.write_text(
        "import logging\nlogger = logging.getLogger(__name__)\nlogger.exception('boom')\n",
        encoding="utf-8",
    )
    assert _loud_logging_calls(module) == [(3, "exception")]
