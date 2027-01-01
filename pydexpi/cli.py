"""Command-line interface for pyDEXPI.

Exposes a practical subset of pyDEXPI's functionality through a clean,
user-friendly terminal interface built with `Typer`_.

Available commands
------------------
* ``pydexpi info``          — print a model summary (equipment, lines, instruments).
* ``pydexpi validate``      — run every validation rule, reporting file:line per finding.
* ``pydexpi convert``       — convert between DEXPI XML and JSON (``--fast`` skips validation).
* ``pydexpi svg``           — render a P&ID diagram to SVG.
* ``pydexpi export-table``  — export equipment / line / instrument tables.
* ``pydexpi export-graph``  — export the plant graph at a chosen abstraction level.
* ``pydexpi diff``          — compare two model states by stable id (``--json``, ``--patch``).
* ``pydexpi git-projection`` — print stable review text of a model, for Git.
* ``pydexpi yaml export``   — write a model in pyDEXPI's YAML notation, for editing in Git.
* ``pydexpi yaml import``   — read a model in the YAML notation and write it as XML or JSON.
* ``pydexpi yaml relabel``  — redraw the drawn labels a rename in the model file left stale.

Plug-ins add commands: each callable declared under the entry-point group
``pydexpi.cli_plugins`` is called with the Typer app, and ``diff --patch`` prints with the
writer declared under ``pydexpi.patch_writers``. Without an installed writer, ``--patch``
exits 2.

Every command that loads a model takes ``--lenient`` (``strict=False``), which a DEXPI 2.0
process export usually needs. Run ``pydexpi --help`` or ``pydexpi <command> --help`` for full
option details.

.. _Typer: https://typer.tiangolo.com/
"""

import functools
import logging
import shlex
from collections import Counter
from collections.abc import Callable
from enum import StrEnum
from importlib import metadata
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Annotated, Any

if TYPE_CHECKING:
    from pydexpi.loaders.yaml_notation import DrawnLabel, IdReattachment, ReattachedId
    from pydexpi.profiles import SchemaRegistry
    from pydexpi.pydexpi_classes import PyDexpiBaseModel
    from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel

try:
    import typer
except ImportError:  # pragma: no cover
    raise SystemExit(
        "The pyDEXPI CLI requires the 'cli' extra.\nInstall it with:  pip install pydexpi[cli]"
    ) from None

logger = logging.getLogger(__name__)

#: The entry-point group of a CLI plug-in: a callable ``register(app: typer.Typer) -> None``
#: that adds its commands to the app.
CLI_PLUGIN_GROUP = "pydexpi.cli_plugins"

#: The entry-point group of what ``diff --patch`` prints with: a callable
#: ``write_patch(old_model, new_model, *, exit_code: bool) -> None``.
PATCH_WRITER_GROUP = "pydexpi.patch_writers"

_APP_SETTINGS: dict[str, Any] = {
    "name": "pydexpi",
    "help": "pyDEXPI CLI — work with DEXPI P&ID models from the terminal.",
    "add_completion": False,
}

#: The core's commands are registered on this app; :func:`build_app` makes the one that runs.
_core_app = typer.Typer(**_APP_SETTINGS)


def discover_plugins(group: str) -> list[Callable[..., Any]]:
    """The callables installed under the entry-point *group*, in the order of their names.

    An entry point that fails to load is skipped, with a warning naming it and the error: one
    broken plug-in must not take the CLI down, and nothing else would say its commands are
    missing.
    """
    plugins: list[Callable[..., Any]] = []
    for entry_point in sorted(metadata.entry_points(group=group), key=lambda point: point.name):
        try:
            plugins.append(entry_point.load())
        except Exception:
            logger.warning(
                "Skipping the pyDEXPI CLI plug-in %r (%s): it failed to load.",
                entry_point.name,
                entry_point.value,
                exc_info=True,
            )
            # The CLI configures no logging handler, so say it where its user looks.
            typer.echo(
                f"Warning: the plug-in {entry_point.name!r} ({entry_point.value}) failed to "
                "load; its commands are not available.",
                err=True,
            )
    return plugins


# ---------------------------------------------------------------------------
# Enum helpers for option validation
# ---------------------------------------------------------------------------


class ConvertFormat(StrEnum):
    """Supported conversion output formats."""

    xml = "xml"
    json = "json"


class GraphLevel(StrEnum):
    """Graph abstraction levels: the keys of ``graph_loader.GRAPH_LEVELS`` (a test keeps them equal).

    ``complete``, ``process`` and ``conceptual`` abstract a P&ID; ``process_flow`` is a DEXPI
    ProcessModel's steps and connections.
    """

    complete = "complete"
    process = "process"
    conceptual = "conceptual"
    process_flow = "process_flow"


class GraphFormat(StrEnum):
    """Supported graph output formats."""

    graphml = "graphml"
    json = "json"


class TableFormat(StrEnum):
    """Supported table output formats."""

    xlsx = "xlsx"
    csv = "csv"
    json = "json"


class TableList(StrEnum):
    """Selectable table lists."""

    all = "all"
    equipment = "equipment"
    line = "line"
    instrument = "instrument"
    piping_component = "piping component"
    valve = "valve"


class TableLanguage(StrEnum):
    """Supported table export languages."""

    en = "en"
    de = "de"
    nl = "nl"
    zh = "zh"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_FORMAT_MAP = {
    TableFormat.xlsx: ".xlsx",
    TableFormat.csv: ".csv",
    TableFormat.json: ".json",
}

#: The ``--lenient`` option, shared by every command that loads a model through
#: :func:`_load_model`. It is ``strict=False`` on the loaders.
Lenient = Annotated[
    bool,
    typer.Option(
        "--lenient",
        help="Keep objects that omit an attribute DEXPI makes mandatory instead of discarding "
        "them (strict=False). DEXPI process exports usually need this: they routinely omit the "
        "mandatory Identifier. The loader records each omission; the CLI prints only how many "
        "issues it recorded, to stderr (without --lenient too, when the loader left something "
        "out). Proteus XML ignores it.",
    ),
]


#: The ``--without-profiles`` option: read a DEXPI XML document that spells names with an import
#: of no DEXPI model without the profile it may be, as before profiles (ADR 0004, R8), keeping
#: the load strict. ``--lenient`` reads past it too, but also keeps objects that omit mandatory
#: attributes.
WithoutProfiles = Annotated[
    bool,
    typer.Option(
        "--without-profiles",
        help="Read a DEXPI XML document whose names use an import of no DEXPI model -- a "
        "profile, or another vendor's model -- without it: those names are reported and left "
        "out, as before profile support. Without this, --profile or --lenient, such a document "
        "is refused rather than read without what it says.",
    ),
]


#: The ``--profile`` option of the commands that read DEXPI profiles (ADR 0004, S7): one schema
#: registry for the command, built from these local files in order. Nothing is fetched.
Profiles = Annotated[
    list[Path] | None,
    typer.Option(
        "--profile",
        help="A DEXPI profile (metamodel XML) the document's profiles are read with; repeat it "
        "for several, each after those it imports. A document naming a profile is refused "
        "without it. Read from the local file only, never fetched.",
    ),
]


def _schema_registry(profiles: list[Path] | None) -> "SchemaRegistry | None":
    """The registry of *profiles*, or None for none; a profile that cannot be read ends the
    command with code 1 and one message."""
    if not profiles:
        return None
    from pydexpi.profiles import ProfileError, SchemaRegistry

    try:
        return SchemaRegistry(profiles)
    except (ProfileError, OSError) as failure:
        typer.echo(f"--profile: {failure}", err=True)
        raise typer.Exit(1) from failure


def _refusing_profile_information[**P, R](command: Callable[P, R]) -> Callable[P, R]:
    """End *command* with code 1 and one message, never a traceback, where an operation refuses
    the model's profile information (R5) or a profile does not fit it."""

    @functools.wraps(command)
    def run(*args: P.args, **kwargs: P.kwargs) -> R:
        from pydexpi.profiles import ProfileError

        try:
            return command(*args, **kwargs)
        except ProfileError as failure:
            typer.echo(str(failure), err=True)
            raise typer.Exit(1) from failure

    return run


def _refuse_unread_profiles(
    file: Path,
    data: bytes,
    *,
    lenient: bool,
    schema_registry: "SchemaRegistry | None",
    without_profiles: bool = False,
) -> None:
    """Raise ValueError, in one message, for a DEXPI XML document that spells names with a
    prefix it imports from no DEXPI model, read without ``--profile``, ``--without-profiles``
    or ``--lenient``.

    The library reads such a document as before profiles, a profile's names as unknown
    attributes, since it cannot tell a profile from another vendor's model; a command would then
    convert or validate it cleanly while losing what the profile says (ADR 0004, R5, R8).
    """
    if schema_registry is not None or lenient or without_profiles or file.suffix.lower() != ".xml":
        return
    from lxml import etree

    from pydexpi.loaders.xml_parsing import parse_xml_bytes
    from pydexpi.loaders.xml_profiles import profile_spellings

    try:
        root = parse_xml_bytes(data)
    except etree.XMLSyntaxError:
        return  # the loader reports it
    found = profile_spellings(root)
    if found:
        imports = " and ".join(f"{source} as {prefix}" for prefix, source in found)
        them = "it" if len(found) == 1 else "them"
        raise ValueError(
            f"imports {imports} and spells names with {them}; pass --profile with that "
            f"profile, or --without-profiles to read without it."
        )


def _load_model(
    file: Path,
    *,
    lenient: bool = False,
    schema_registry: "SchemaRegistry | None" = None,
    without_profiles: bool = False,
) -> "EngineeringModel":
    """Load a DEXPI model from an XML or JSON file.

    Uses the public convenience functions from ``pydexpi.loaders.public``
    so that each call gets a fresh serializer instance with no shared state.

    Parameters
    ----------
    file : Path
        Path to the input file (XML or JSON).
    schema_registry : SchemaRegistry, optional
        The registry of ``--profile``: a JSON document naming DEXPI profiles, or a DEXPI XML
        document importing them, is read with it.
    lenient : bool, optional
        Load with ``strict=False``: an object omitting a mandatory attribute is kept rather than
        discarded, and a one-line count of the issues the loader recorded is written to stderr
        (the entries themselves are what ``load_xml_with_report`` / ``load_json_with_report``
        return). A strict load writes that line too when an entry is at ERROR or CRITICAL, which
        is data the document holds and the model does not. Default is ``False``.

    Returns
    -------
    EngineeringModel
        The loaded DEXPI model.

    Raises
    ------
    typer.BadParameter
        If *file* does not exist or has an unsupported extension.
    typer.Exit
        With code 1, when a strict load refuses a DEXPI 2.0 document that DEXPI 2.0.1 cannot
        represent without copying or dropping data; the reason is written to stderr.
    """
    _check_input_file(file)

    from pydexpi.loaders.compat import ConversionRefusedError
    from pydexpi.loaders.error_registry import ErrorLevels
    from pydexpi.loaders.public import load_json_with_report, load_xml_with_report

    try:
        if file.suffix.lower() == ".xml":
            data = file.read_bytes()
            _refuse_unread_profiles(
                file,
                data,
                lenient=lenient,
                schema_registry=schema_registry,
                without_profiles=without_profiles,
            )
            report = load_xml_with_report(data, strict=not lenient, schema_registry=schema_registry)
            reader = "load_xml_with_report"
        else:
            report = load_json_with_report(
                file.read_text(encoding="utf-8"),
                strict=not lenient,
                schema_registry=schema_registry,
            )
            reader = "load_json_with_report"
    except ConversionRefusedError as refusal:
        typer.echo(f"{file.name}: {refusal}", err=True)
        raise typer.Exit(1) from refusal
    except ValueError as failure:
        # A document that does not load -- one naming DEXPI profiles among them, which these
        # commands read without a schema registry (ADR 0004) -- is said in one message.
        typer.echo(f"{file.name}: {failure}", err=True)
        raise typer.Exit(1) from failure
    # A strict load says so too when the loader left something out: an entry at ERROR or
    # CRITICAL is DEXPI data the model does not hold, and the command's own output cannot show it.
    lost = any(entry.level in (ErrorLevels.ERROR, ErrorLevels.CRITICAL) for entry in report.errors)
    if lenient or lost:
        levels = Counter(str(entry.level) for entry in report.errors)
        breakdown = ", ".join(f"{level}: {levels[level]}" for level in sorted(levels))
        typer.echo(
            ("--lenient: " if lenient else "")
            + f"the loader recorded {len(report.errors)} issue(s) for {file.name}"
            + (f" ({breakdown})" if breakdown else "")
            + f"; pydexpi.loaders.public.{reader} returns them.",
            err=True,
        )
    return report.model


def _announce_written(output: Path, target: "ConvertFormat") -> None:
    """Report a successful conversion.

    Called from both conversion routes, which write through the same serialization elements
    and so produce the same document.
    """
    typer.echo(f"Converted to {target.value}: {output}")


def _is_proteus_xml(file: Path) -> bool:
    """Report whether *file* is a Proteus XML document rather than DEXPI 2.0 XML.

    Uses the same ``PlantInformation`` probe that ``pydexpi.loaders.public`` uses to route
    to ``ProteusSerializer``, so the CLI and the loader always agree about what a file is.

    Parameters
    ----------
    file : Path
        Path to the file to inspect. A non-XML file is never Proteus.

    Returns
    -------
    bool
        True if the document is Proteus XML.
    """
    if file.suffix.lower() != ".xml":
        return False

    from pydexpi.loaders.public import _has_plant_information_tag

    try:
        return _has_plant_information_tag(file.read_bytes())
    except OSError:
        return False


def _check_input_file(file: Path) -> None:
    """Raise ``typer.BadParameter`` unless *file* exists and is an XML or JSON file.

    Parameters
    ----------
    file : Path
        Path to the input file.

    Raises
    ------
    typer.BadParameter
        If *file* does not exist or has an unsupported extension.
    """
    if not file.exists():
        raise typer.BadParameter(f"File not found: {file}")
    suffix = file.suffix.lower()
    if suffix not in (".xml", ".json"):
        raise typer.BadParameter(f"Unsupported file format '{suffix}'. Use .xml or .json.")


def _ensure_parent(path: Path) -> None:
    """Create parent directories for *path* if they do not exist."""
    path.parent.mkdir(parents=True, exist_ok=True)


def _convert_without_model(file: Path, output: Path, target: "ConvertFormat") -> bool:
    """Convert *file* to *output* directly, without building a pyDEXPI model.

    Uses ``FormatConverter`` to translate one serialization element tree into another.
    This skips pydantic validation and preserves the source ids rather than generating
    new ones, but only works for the tree-reference formats (DEXPI XML and JSON).

    Parameters
    ----------
    file : Path
        Path to the input file.
    output : Path
        Path to write the converted document to.
    target : ConvertFormat
        The output format.

    Returns
    -------
    bool
        True if the conversion succeeded and *output* was written. False if the input is
        not something the converter can handle -- Proteus XML, or a document using DEXPI
        classes pyDEXPI does not model -- in which case the reason is reported and the
        caller should fall back to the validated route.

    Raises
    ------
    typer.Exit
        With code 1, writing nothing, when the input is DEXPI 2.0. The fast route rewrites a
        document without converting it, so its output would declare DEXPI 2.0.1 over DEXPI 2.0
        content; the validated route reads it as 2.0.1 instead.
    """
    from pydexpi import DEXPI_SPEC_VERSION
    from pydexpi.loaders.compat import DEXPI_2_0
    from pydexpi.loaders.conversion import _convert_directly, _DirectRouteUnavailable, _write

    try:
        converted = _convert_directly(file.read_bytes(), file.suffix.lower()[1:], target.value)
    except _DirectRouteUnavailable as unavailable:
        if unavailable.fallback == "dexpi 2.0":
            # convert_file takes the validated route; the command refuses, since --fast
            # promises a document as it is.
            typer.echo(
                f"--fast cannot convert {file.name}: the document {unavailable.detail}, so it is "
                f"DEXPI {DEXPI_2_0}, and --fast rewrites a document without converting it -- its "
                f"output would declare DEXPI {DEXPI_SPEC_VERSION} over DEXPI {DEXPI_2_0} content. "
                f"Convert it without --fast, which reads it as DEXPI {DEXPI_SPEC_VERSION}.",
                err=True,
            )
            raise typer.Exit(1) from unavailable
        # The validated route reads the document, or refuses it in one message.
        if unavailable.fallback == "profile spellings":
            typer.echo(
                f"--fast does not read DEXPI profiles, and {file.name} spells names of one "
                f"({unavailable.detail}); using the validated route."
            )
        else:
            typer.echo(
                f"Fast conversion unavailable ({unavailable.detail}); falling back to validated "
                f"conversion."
            )
        return False

    _write(output, converted)
    return True


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


@_core_app.command()
@_refusing_profile_information
def info(
    file: Annotated[Path, typer.Argument(help="Path to a DEXPI XML or JSON file.")],
    profiles: Profiles = None,
    lenient: Lenient = False,
    without_profiles: WithoutProfiles = False,
) -> None:
    """Print a summary of a DEXPI model.

    Shows counts of equipment, piping network systems, segments and components, and
    instrumentation functions -- or, for a process model, process steps and process connections,
    by kind -- then the equipment and instrument tags. Counts cover the whole model, not only its
    top level. A DEXPI process export usually needs ``--lenient``.
    """
    from pydexpi.toolkits.model_summary import summarize_model

    summary = summarize_model(
        _load_model(
            file,
            lenient=lenient,
            without_profiles=without_profiles,
            schema_registry=_schema_registry(profiles),
        )
    )

    typer.echo(f"File: {file}")
    typer.echo(f"Model type:             {summary.conceptual_model_type or '—'}")
    typer.echo(f"Equipment:              {len(summary.equipment)}")
    typer.echo(f"Piping network systems: {summary.piping_system_count}")
    typer.echo(f"Piping segments:        {summary.piping_segment_count}")
    typer.echo(f"Piping components:      {summary.piping_component_count} (incl. valves)")
    typer.echo(f"Instruments:            {len(summary.instruments)}")
    if summary.process_step_count or summary.process_connection_count:
        typer.echo(f"Process steps:          {summary.process_step_count}")
        typer.echo(f"Process connections:    {summary.process_connection_count}")
        typer.echo(f"  Streams:              {summary.stream_count}")
        typer.echo(f"  Energy flows:         {summary.energy_flow_count}")
        typer.echo(f"  Information flows:    {summary.information_flow_count}")

    if summary.equipment:
        typer.echo("\nEquipment tags:")
        for entry in summary.equipment:
            typer.echo(f"  {entry.type:<30} {entry.tag or '—'}")

    if summary.instruments:
        typer.echo("\nInstrument tags:")
        for entry in summary.instruments:
            typer.echo(f"  {entry.tag or '—'}")


class FailOn(StrEnum):
    """The lowest validation level that makes ``pydexpi validate`` exit with 1."""

    mandatory = "mandatory"
    recommended = "recommended"
    optional = "optional"


def _xml_id_lines(file: Path) -> dict[str, int]:
    """Line of each ``id`` attribute in a DEXPI XML document, for locating validation issues.

    Empty for JSON, and for a document lxml cannot parse (the loader reports that one itself).
    A duplicated id keeps its first line.
    """
    if file.suffix.lower() != ".xml":
        return {}
    from lxml import etree

    from pydexpi.loaders.xml_parsing import parse_xml_file

    try:
        tree = parse_xml_file(file)
    except (OSError, etree.XMLSyntaxError):
        return {}
    lines: dict[str, int] = {}
    for element in tree.getroot().iter():
        element_id = element.get("id")
        if element_id is not None and element.sourceline is not None:
            lines.setdefault(element_id, element.sourceline)
    return lines


def _validate_file(
    file: Path,
    *,
    lenient: bool,
    schema_registry: "SchemaRegistry | None" = None,
    without_profiles: bool = False,
) -> dict[str, Any]:
    """Load and validate one file, returning a JSON-safe report.

    Loads directly rather than through :func:`_load_model`, which reports only a count of the
    loader's entries: here each entry is part of the result. The report holds ``loader`` (what the loader dropped, defaulted or could not resolve, with
    its source location) and ``issues`` (what the validation rules found, each affected id with
    its line when the file is XML). ``loaded`` is False when nothing could be built.

    With *schema_registry* (``--profile``), the constraints of the document's DEXPI profiles are
    checked too: each issue is at the level ``Mandatory`` under the rule ``profile``, and what
    could not be evaluated is listed in ``unevaluated``, which fails the run (R8).
    """
    import json

    from lxml import etree

    from pydexpi.loaders.compat import ConversionRefusedError
    from pydexpi.loaders.public import load_json_with_report, load_xml_with_report
    from pydexpi.validation import validate

    report: dict[str, Any] = {"file": str(file), "loaded": False, "loader": [], "issues": []}
    try:
        if file.suffix.lower() == ".xml":
            data = file.read_bytes()
            _refuse_unread_profiles(
                file,
                data,
                lenient=lenient,
                schema_registry=schema_registry,
                without_profiles=without_profiles,
            )
            loaded = load_xml_with_report(data, strict=not lenient, schema_registry=schema_registry)
        else:
            loaded = load_json_with_report(
                file.read_text(encoding="utf-8"),
                strict=not lenient,
                schema_registry=schema_registry,
            )
    except etree.XMLSyntaxError as failure:
        line, column = failure.position
        report["loader"].append(
            {
                "level": "critical",
                "message": f"Not well-formed XML: {failure.msg}",
                "line": line,
                "column": column,
            }
        )
        return report
    except json.JSONDecodeError as failure:
        report["loader"].append(
            {
                "level": "critical",
                "message": f"Not valid JSON: {failure.msg}",
                "line": failure.lineno,
                "column": failure.colno,
            }
        )
        return report
    except (ConversionRefusedError, ValueError) as failure:
        report["loader"].append({"level": "critical", "message": str(failure)})
        return report

    report["loader"] = [
        {
            "level": str(entry.level),
            "message": entry.message,
            "object_id": entry.object_id,
            "element": entry.element,
            "line": entry.line,
            "column": entry.column,
        }
        for entry in loaded.errors
    ]
    report["loaded"] = True
    # An object the document gives no id gets a generated one, which no line holds; the loader
    # may still have located it.
    id_lines = {
        entry["object_id"]: entry["line"]
        for entry in report["loader"]
        if entry["object_id"] and entry["line"]
    }
    id_lines.update(_xml_id_lines(file))
    if schema_registry is None:
        standard, profile, unevaluated = validate(loaded.model), [], ()
    else:
        checked = validate(loaded.model, schema_registry=schema_registry)
        standard, profile, unevaluated = checked.standard, checked.profile, checked.unevaluated
    report["issues"] = [
        {
            "level": issue.level_of_recommendation.value,
            "rule": issue.applied_rule_id,
            "message": issue.short_description,
            "details": issue.long_description,
            "objects": [
                {"id": object_id, "line": id_lines.get(object_id)}
                for object_id in issue.affected_component_ids
            ],
        }
        for issue in standard
    ] + [
        {
            "level": "Mandatory",
            "rule": "profile",
            "message": issue.message,
            "details": str(issue),
            "objects": [{"id": issue.object_id, "line": id_lines.get(issue.object_id)}],
        }
        for issue in profile
    ]
    if schema_registry is not None:
        report["unevaluated"] = list(unevaluated)
    return report


def _report_fails(report: dict[str, Any], fail_on: FailOn) -> bool:
    """Whether *report* holds a finding at or above *fail_on*.

    A loader entry at ERROR or CRITICAL always fails: it is data the document holds and the
    model does not.
    """
    from pydexpi.loaders.error_registry import ErrorLevels

    if (
        not report["loaded"]
        or report.get("unevaluated")
        or any(
            entry["level"] in (ErrorLevels.ERROR, ErrorLevels.CRITICAL)
            for entry in report["loader"]
        )
    ):
        return True
    failing = {
        FailOn.mandatory: {"Mandatory"},
        FailOn.recommended: {"Mandatory", "Recommended"},
        FailOn.optional: {"Mandatory", "Recommended", "Optional"},
    }[fail_on]
    return any(issue["level"] in failing for issue in report["issues"])


@_core_app.command()
def validate(
    files: Annotated[
        list[Path], typer.Argument(help="One or more DEXPI XML or JSON files to validate.")
    ],
    as_json: Annotated[
        bool, typer.Option("--json", help="Print one JSON report per file (machine-readable).")
    ] = False,
    fail_on: Annotated[
        FailOn,
        typer.Option(
            "--fail-on",
            help="Lowest rule level that fails the run. Loader errors always fail.",
            case_sensitive=False,
        ),
    ] = FailOn.mandatory,
    profiles: Profiles = None,
    lenient: Lenient = False,
    without_profiles: WithoutProfiles = False,
) -> None:
    """Load each file and run every validation rule on it.

    Reports what the loader could not represent (with line and column) and each rule violation
    (with the affected ids and, for XML, their lines). Exits with 0 when every file is clean at
    ``--fail-on``, 1 when a file has a finding at or above it or a loader error, and 2 when a file
    is missing or has an unsupported extension.
    """
    import json

    for file in files:
        _check_input_file(file)

    registry = _schema_registry(profiles)
    reports = [
        _validate_file(
            file, lenient=lenient, without_profiles=without_profiles, schema_registry=registry
        )
        for file in files
    ]
    if as_json:
        _write_stdout(json.dumps(reports if len(reports) > 1 else reports[0], indent=2) + "\n")
    else:
        for report in reports:
            _echo_validation_report(report)
    if any(_report_fails(report, fail_on) for report in reports):
        raise typer.Exit(1)


def _echo_validation_report(report: dict[str, Any]) -> None:
    """Print one file's validation report as ``file:line: level rule message`` lines."""
    name = report["file"]
    for entry in report["loader"]:
        where = f"{name}:{entry['line']}" if entry.get("line") else name
        subject = f" [{entry['object_id']}]" if entry.get("object_id") else ""
        typer.echo(f"{where}: loader {entry['level']}{subject}: {entry['message']}")
    for issue in report["issues"]:
        objects = issue["objects"] or [{"id": None, "line": None}]
        first = objects[0]
        where = f"{name}:{first['line']}" if first["line"] else name
        ids = ", ".join(entry["id"] for entry in objects if entry["id"])
        subject = f" [{ids}]" if ids else ""
        typer.echo(f"{where}: {issue['level']} {issue['rule']}{subject}: {issue['message']}")
    for constraint in report.get("unevaluated", ()):
        typer.echo(f"{name}: not evaluated: {constraint}")
    if not report["loaded"]:
        typer.echo(f"{name}: not loaded")
    else:
        typer.echo(
            f"{name}: {len(report['issues'])} issue(s), {len(report['loader'])} loader entr"
            + ("y" if len(report["loader"]) == 1 else "ies")
        )


@_core_app.command()
@_refusing_profile_information
def convert(
    file: Annotated[
        Path, typer.Argument(help="Path to a DEXPI XML, Proteus XML, or DEXPI JSON file.")
    ],
    output: Annotated[
        Path | None,
        typer.Option("-o", "--output", help="Output file path."),
    ] = None,
    fmt: Annotated[
        ConvertFormat,
        typer.Option(
            "--format",
            "-f",
            help="Output format (xml or json). Inferred from output extension if omitted.",
        ),
    ] = None,
    fast: Annotated[
        bool,
        typer.Option(
            "--fast",
            help="Convert directly without building a pyDEXPI model. Faster and preserves "
            "the source ids, but skips validation. Falls back to the normal route for "
            "input it cannot handle, and refuses a DEXPI 2.0 document, which only the "
            "normal route converts to 2.0.1.",
        ),
    ] = False,
    profiles: Profiles = None,
    lenient: Lenient = False,
    without_profiles: WithoutProfiles = False,
) -> None:
    """Convert a DEXPI or Proteus file to DEXPI XML or JSON.

    The XML output is DEXPI 2.0.1, the version of pyDEXPI's classes. Proteus XML is
    detected automatically and parsed with ``ProteusSerializer``, so
    ``pydexpi convert proteus.xml -o model.json`` performs a Proteus to DEXPI 2.0.1
    conversion. Proteus is not a tree-reference format, so ``--fast`` does not apply to
    it and the validated route is used instead.

    Proteus ids conventionally contain a hyphen, which the bundled schema's id pattern
    forbids, and the parser preserves source ids verbatim. XML output maps them as it is
    written -- ``Tank-1`` becomes ``Tank_1``, references follow -- so the ids in the file
    satisfy the pattern. JSON output keeps the source spelling, so convert to JSON
    if you need the upstream id verbatim.

    Note that loading Proteus can itself report data loss -- inspect
    ``get_loading_errors()`` via the API if that matters; this command does not surface it.

    If ``--format`` is omitted the target format is inferred from the
    ``--output`` extension, or defaults to the *other* format (XML input
    produces JSON output, and vice-versa).

    By default the file is parsed into a pyDEXPI model and re-serialized, which
    validates it. The model gives every object an id, but an object the file gives
    none is written without one, as in the file, unless another refers to it, so
    the same DEXPI XML or JSON file always converts to the same document (#54); a
    document with DEXPI profiles, or Proteus input, may still differ between runs. A DEXPI 2.0 document is read as 2.0.1 on that
    route. ``--fast`` translates the document directly instead, preserving it
    as-is, so it refuses a DEXPI 2.0 document: its output would declare 2.0.1 over
    2.0 content.
    ``--lenient`` applies to the validated route: a process export that omits
    the mandatory ``Identifier`` otherwise loses most of its objects there (a
    strict load builds 146 objects from the CO2 terminal example, a lenient one
    959), and a DEXPI 2.0 document that 2.0.1 cannot represent without copying
    or dropping data -- the Tennessee Eastman example's ten Compositions that no
    owner claims -- is refused unless it is given.
    """
    from pydexpi.loaders.conversion import _write_validated

    _check_input_file(file)

    # Determine target format
    if fmt is not None:
        target = fmt
    elif output is not None:
        ext = output.suffix.lower()
        if ext == ".json":
            target = ConvertFormat.json
        elif ext == ".xml":
            target = ConvertFormat.xml
        else:
            target = ConvertFormat.json if file.suffix.lower() == ".xml" else ConvertFormat.xml
    else:
        target = ConvertFormat.json if file.suffix.lower() == ".xml" else ConvertFormat.xml

    # Determine output path and normalise the suffix to the lowercase extension of the format,
    # the name the command has always written (`out.XML` is written as `out.xml`), so that the
    # echoed path is the file on disk. The comparison is case-*sensitive* on purpose: on a
    # case-sensitive filesystem `out.XML` and `out.xml` are two files. Uppercase extensions are
    # not hypothetical here -- two files in the DEXPI 1.2 tier use `.XML`.
    if output is None:
        output = file.with_suffix(f".{target.value}")
    else:
        expected_suffix = f".{target.value}"
        if output.suffix != expected_suffix:
            output = output.with_suffix(expected_suffix)

    _ensure_parent(output)

    if fast and profiles:
        # The direct translation builds no model, so it has no registry to read profiles with.
        typer.echo("--fast does not read DEXPI profiles; using the validated route.")
        fast = False

    # Only --fast needs to know, and probing here would parse every XML input a second
    # time on the normal route.
    from_proteus = fast and _is_proteus_xml(file)

    if from_proteus:
        # FormatConverter translates between tree-reference formats, and Proteus is not
        # one of them. Say so plainly rather than letting it fail with "No Object element
        # found in XML data", which does not explain anything.
        typer.echo(
            "Proteus input cannot use --fast: it is not a tree-reference format and has to "
            "be parsed into a model. Using the validated route."
        )
    elif fast and _convert_without_model(file, output, target):
        _announce_written(output, target)
        return

    registry = _schema_registry(profiles)
    model = _load_model(
        file, lenient=lenient, without_profiles=without_profiles, schema_registry=registry
    )
    # As convert_file writes it: without the ids the load made up, so the document is the same
    # on every run, and the one --fast writes (#54); with --profile, DEXPI XML carries the
    # model's profile information (ADR 0004, X1).
    _write_validated(
        model, file.read_bytes(), file.suffix.lower()[1:], output, target.value, registry
    )

    _announce_written(output, target)


@_core_app.command()
def svg(
    file: Annotated[Path, typer.Argument(help="Path to a DEXPI XML or JSON file.")],
    output: Annotated[
        Path | None,
        typer.Option("-o", "--output", help="Output SVG file path."),
    ] = None,
    pretty: Annotated[
        bool,
        typer.Option("--pretty", help="Enable pretty mode (thinner lines, A3 scaling)."),
    ] = False,
    lenient: Lenient = False,
    without_profiles: WithoutProfiles = False,
) -> None:
    """Render a DEXPI P&ID diagram to SVG.

    Wraps ``DrawDiagram.save_svg()`` to produce a vector image of the
    first diagram in the model.
    """
    from pydexpi.exports.svg_export import DrawDiagram

    model = _load_model(file, lenient=lenient, without_profiles=without_profiles)

    if not model.diagram:
        typer.echo("Error: model has no diagram data.", err=True)
        raise typer.Exit(code=1)

    diagram = model.diagram[0] if isinstance(model.diagram, list) else model.diagram

    if output is None:
        output = file.with_suffix(".svg")

    _ensure_parent(output)

    drawer = DrawDiagram(diagram, pretty=pretty)
    drawer.save_svg(object_name=file.stem, filepath=str(output))
    typer.echo(f"SVG saved: {output}")


@_core_app.command("export-table")
def export_table(
    file: Annotated[Path, typer.Argument(help="Path to a DEXPI XML or JSON file.")],
    output: Annotated[
        Path | None,
        typer.Option(
            "-o",
            "--output",
            help="Output path stem (without extension). E.g. 'tables' produces 'tables.xlsx'.",
        ),
    ] = None,
    lists: Annotated[
        list[TableList] | None,
        typer.Option("--list", "-l", help="Which list(s) to include. Repeat for multiple."),
    ] = None,
    fmt: Annotated[
        TableFormat,
        typer.Option("--format", "-f", help="Output format."),
    ] = TableFormat.xlsx,
    language: Annotated[
        TableLanguage,
        typer.Option(
            "--language", help="Language for sheet names, column headers, and title-block labels."
        ),
    ] = TableLanguage.en,
    plain: Annotated[
        bool,
        typer.Option(
            "--plain",
            help="Skip the industrial Excel styling (title block, headers, print setup).",
        ),
    ] = False,
    lenient: Lenient = False,
    without_profiles: WithoutProfiles = False,
) -> None:
    """Export equipment, line, instrument, piping-component, or valve tables.

    Wraps ``export_tables()`` from ``pydexpi.exports.table_export``.
    """
    from pydexpi.exports.table_export import export_tables

    model = _load_model(file, lenient=lenient, without_profiles=without_profiles)

    if output is None:
        output = file.with_suffix("")

    _ensure_parent(output)

    list_values = [li.value for li in lists] if lists else ["all"]

    export_tables(
        model,
        path_stem=str(output),
        lists=list_values,
        formats=[_FORMAT_MAP[fmt]],
        language=language.value,
        styled=not plain,
    )
    typer.echo(f"Tables exported ({fmt.value}): {output}{_FORMAT_MAP[fmt]}")


@_core_app.command("export-graph")
def export_graph(
    file: Annotated[Path, typer.Argument(help="Path to a DEXPI XML or JSON file.")],
    output: Annotated[
        Path | None,
        typer.Option("-o", "--output", help="Output file path."),
    ] = None,
    level: Annotated[
        GraphLevel,
        typer.Option("--level", "-l", help="Graph abstraction level."),
    ] = GraphLevel.complete,
    fmt: Annotated[
        GraphFormat,
        typer.Option("--format", "-f", help="Output format."),
    ] = GraphFormat.graphml,
    namespace_ids: Annotated[
        bool,
        typer.Option(
            "--namespace-ids",
            help="Write node ids as [<namespace>:]<level>:<id>, matching the Neo4j export.",
        ),
    ] = False,
    id_namespace: Annotated[
        str | None,
        typer.Option(
            "--id-namespace",
            help="Namespace separating independent models; requires --namespace-ids.",
        ),
    ] = None,
    lenient: Lenient = False,
    without_profiles: WithoutProfiles = False,
) -> None:
    """Export the plant graph at a chosen abstraction level.

    Wraps ``get_graph()`` from the public API and serialises to GraphML
    (via NetworkX) or JSON (``node-link`` format). ``--level process_flow`` exports a DEXPI
    process model's steps and connections, one edge per connection keyed by its id: GraphML
    writes the key as the edge ``id``, node-link JSON as the link's ``key``. Step details,
    instrumentation activities and the instrumentation systems that compose them are nodes too.

    ``--namespace-ids`` gives GraphML the same node identity the Neo4j export uses --
    ``[<namespace>:]<level>:<dexpi id>``, with the raw id kept as a ``sourceId`` attribute -- so the
    two can be joined. Off by default, because it changes every id in the file and existing
    Gephi / yEd / Cytoscape workflows read the bare one.
    """
    import json

    import networkx as nx

    from pydexpi.exports.graphml_export import (
        namespace_graphml_ids,
        normalize_graphml_attributes,
    )
    from pydexpi.loaders.public import get_graph

    model = _load_model(file, lenient=lenient, without_profiles=without_profiles)

    if output is None:
        output = file.with_suffix(f".{fmt.value}")

    _ensure_parent(output)

    graph = get_graph(model, graph_level=level.value)

    # Applied before the format branch, on purpose: node-link JSON has node ids too, so an option
    # that only took effect for GraphML would silently do nothing for `--format json`.
    if id_namespace is not None and not namespace_ids:
        raise typer.BadParameter(
            "--id-namespace requires --namespace-ids; without it the ids would be written "
            "bare and the namespace silently dropped."
        )
    if namespace_ids:
        graph = namespace_graphml_ids(graph, level.value, id_namespace)

    if fmt == GraphFormat.graphml:
        if output.suffix.lower() != ".graphml":
            output = output.with_suffix(".graphml")
        # This route builds its own graph rather than going through export_graphml_bytes, so
        # it needs the same boundary check -- otherwise `pydexpi export-graph --format graphml`
        # is a way to hit networkx's whole-document refusal with no idea which attribute
        # caused it.
        normalize_graphml_attributes(graph)
        nx.write_graphml(graph, str(output))
    else:
        if output.suffix.lower() != ".json":
            output = output.with_suffix(".json")
        data = nx.node_link_data(graph)
        with open(output, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, default=str)

    typer.echo(f"Graph exported ({level.value}, {fmt.value}): {output}")


# ---------------------------------------------------------------------------
# Versioning: diff, git-projection
# ---------------------------------------------------------------------------


class IdPolicyOption(StrEnum):
    """Which ids the Git projection trusts across revisions."""

    source = "source"
    all = "all"


def _write_stdout(text: str) -> None:
    """Write *text* as UTF-8 bytes, so no platform newline translation touches it.

    ``git-projection`` is meant to be a Git ``textconv``: CRLFs on Windows would make every line
    differ from the same projection written on Linux.
    """
    import sys

    sys.stdout.buffer.write(text.encode("utf-8"))
    sys.stdout.flush()


def _describe(entry) -> str:
    tag = f" {entry.tag}" if entry.tag else ""
    object_id = getattr(entry, "object_id", None) or entry.object_id_2
    return f"{entry.object_type}{tag} ({object_id})"


_CONNECTIVITY_METHODS = {"piping-toolkit": "piping_toolkit", "query": "query"}
_CONNECTIVITY_KEYS = ("tag", "token")
_REPORT_KINDS = ("category", "svg")
_REPORT_CATEGORIES = ", ".join(
    ("Equipment", "Actuation", "Loops", "Instrumentation", "Sensors", "Piping", "Other")
)


def _print_connectivity(
    old_model: "PyDexpiBaseModel",
    new_model: "PyDexpiBaseModel",
    *,
    as_json: bool,
    exit_code: bool,
    method: str = "piping_toolkit",
) -> None:
    """Print the segment connectivity diff; ``--exit-code`` exits 1 when it changed."""
    from pydexpi.diff import connectivity_diff

    result = connectivity_diff(old_model, new_model, method=method)
    if as_json:
        _write_stdout(result.model_dump_json(indent=2) + "\n")
    else:
        _echo_connectivity(result)
    if exit_code and result.has_changes:
        raise typer.Exit(1)


def _echo_connectivity(result: "ConnectivityDiff") -> None:  # noqa: F821
    """Write the added, removed and rewired segment connections, in tags."""

    def ends(source: str | None, target: str | None) -> str:
        return f"{source or '(none)'} -> {target or '(none)'}"

    for title, edges, mark in (
        ("Added", result.added, "+"),
        ("Removed", result.removed, "-"),
    ):
        if not edges:
            continue
        typer.echo(f"{title} ({len(edges)})")
        for edge in edges:
            typer.echo(f"  {mark} {edge.segment}: {ends(edge.source, edge.target)}")
    if result.rewired:
        typer.echo(f"Rewired ({len(result.rewired)})")
        for change in result.rewired:
            typer.echo(
                f"  ~ {change.segment}: {ends(change.old_source, change.old_target)}"
                f" => {ends(change.new_source, change.new_target)}"
            )
    typer.echo(
        f"{len(result.added)} added, {len(result.removed)} removed, {len(result.rewired)} rewired"
    )


def _print_projection_diff(result: "ProjectionDiff") -> None:  # noqa: F821
    """Print an object-level projection diff: objects by label, then connectivity lines."""
    if result.added:
        typer.echo(f"Added ({len(result.added)})")
        for label in result.added:
            typer.echo(f"  + {label}")
    if result.removed:
        typer.echo(f"Removed ({len(result.removed)})")
        for label in result.removed:
            typer.echo(f"  - {label}")
    if result.modified:
        typer.echo(f"Modified ({len(result.modified)})")
        for entry in result.modified:
            typer.echo(f"  ~ {entry.label}")
            for change in entry.changes:
                typer.echo(
                    f"      {change.name}: {change.old or '(none)'} => {change.new or '(none)'}"
                )
            for endpoints in entry.connections_removed:
                typer.echo(f"      connects - {endpoints}")
            for endpoints in entry.connections_added:
                typer.echo(f"      connects + {endpoints}")
    if result.connectivity_removed or result.connectivity_added:
        typer.echo("Connectivity")
        for line in result.connectivity_removed:
            typer.echo(f"  - {line}")
        for line in result.connectivity_added:
            typer.echo(f"  + {line}")
    if not result.has_changes:
        typer.echo("No differences.")


def _write_redline(
    old_model: "EngineeringModel", new_model: "EngineeringModel", *, output: Path, exit_code: bool
) -> None:
    """Write the redline SVG and say where; ``--exit-code`` exits 1 when the models differ."""
    from pydexpi.exports.redline import redline_svg

    result = redline_svg(old_model, new_model, output=str(output))
    typer.echo(
        f"Redline: {result.path} (added {result.added}, removed {result.removed}, "
        f"modified {result.modified})"
    )
    if exit_code and result.has_changes:
        raise typer.Exit(1)


def _refuse_with_chain(options: dict[str, bool]) -> None:
    """Refuse the options that print another view, where *options* says they were given."""
    given = [option for option, is_given in options.items() if is_given]
    if given:
        raise typer.BadParameter(f"--chain cannot be combined with {', '.join(given)}.")


def _chain_files(files: list[Path]) -> list[tuple[str, Path]]:
    """The revisions of ``diff --chain``, each with the name it is reported by.

    A single file that is not itself a model is a list: one path per line, relative to the list.
    Every revision is checked here, so a wrong path does not surface after minutes of loading.
    """
    if len(files) == 1 and files[0].suffix.lower() not in (".xml", ".json"):
        listing = files[0]
        if not listing.is_file():
            raise typer.BadParameter(f"File not found: {listing}")
        try:
            lines = listing.read_text(encoding="utf-8-sig").splitlines()
        except UnicodeDecodeError as error:
            raise typer.BadParameter(f"{listing} is not a UTF-8 text file.") from error
        names = [line.strip() for line in lines]
        revisions = [
            (name, listing.parent / name) for name in names if name and not name.startswith("#")
        ]
    else:
        revisions = [(str(file), file) for file in files]
    if len(revisions) < 2:
        raise typer.BadParameter(
            f"--chain needs at least two revisions, but got {len(revisions)}: name the files, or "
            "one text file that lists them."
        )
    for _, file in revisions:
        _check_input_file(file)
    return revisions


def _print_chain(
    revisions: list[tuple[str, Path]],
    *,
    projection: bool,
    semantic_only: bool,
    as_json: bool,
    exit_code: bool,
    load: "Callable[[Path], EngineeringModel]",
) -> None:
    """Print the change counts of each transition; ``--exit-code`` exits 1 when any differs."""
    import json
    from itertools import pairwise

    from pydexpi.diff import id_diff
    from pydexpi.versioning import diff_chain

    models = [(name, load(file)) for name, file in revisions]
    result = diff_chain(models, projection=projection, semantic_only=semantic_only)
    if as_json:
        _write_stdout(json.dumps(result.to_dict(), indent=2, ensure_ascii=False) + "\n")
    else:
        rows = [
            (f"{transition.old} -> {transition.new}", transition.counts)
            for transition in result.transitions
        ]
        rows.append(("Total", result.totals))
        width = max(len(name) for name, _ in rows)
        typer.echo(" " * width + "".join(f"{kind:>10}" for kind in result.totals))
        for name, counts in rows:
            typer.echo(f"{name:<{width}}" + "".join(f"{count:>10}" for count in counts.values()))
    if not exit_code:
        return
    differs = result.has_changes
    if not differs and not projection:
        # As for two models: a reordered flow is a difference to the status, though not printed.
        for (_, old), (_, new) in pairwise(models):
            status = id_diff(old, new, track_order=True)
            if (status.semantic_only() if semantic_only else status).has_changes:
                differs = True
                break
    if differs:
        raise typer.Exit(1)


@_core_app.command()
@_refusing_profile_information
def diff(  # noqa: PLR0913,PLR0917
    files: Annotated[
        list[Path],
        typer.Argument(
            metavar="OLD NEW",
            help="The old and the new model: DEXPI XML or JSON. With --chain: two or more "
            "revisions in order, or one text file that lists them.",
        ),
    ],
    chain: Annotated[
        bool,
        typer.Option(
            "--chain",
            help="Compare each revision of a series with the one before it, and print the number "
            "of changed objects per transition. The series is two or more files, or one text "
            "file with a path per line, relative to that file ('#' starts a comment line). Works "
            "with --projection, --semantic-only, --json and --exit-code.",
        ),
    ] = False,
    as_json: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Print the DiffResult as JSON (machine-readable); with --chain, the counts.",
        ),
    ] = False,
    as_patch: Annotated[
        bool,
        typer.Option(
            "--patch",
            help="Print the patch that turns OLD into NEW, as an installed patch writer "
            "writes it (exits 2 when none is installed).",
        ),
    ] = False,
    semantic_only: Annotated[
        bool, typer.Option("--semantic-only", help="Leave out graphics and metadata changes.")
    ] = False,
    order: Annotated[
        bool,
        typer.Option(
            "--order",
            help="Also report reorders of a segment's items and connections (flow order). "
            "Lists DEXPI declares ordered are always compared.",
        ),
    ] = False,
    exit_code: Annotated[
        bool,
        typer.Option(
            "--exit-code",
            help="Exit with 1 if the models differ, like git diff. The status compares every "
            "ordered list, flow order included, whether or not --order is given; what is "
            "printed does not change. Only an unordered list's order is not a difference "
            "to it.",
        ),
    ] = False,
    connectivity: Annotated[
        bool,
        typer.Option(
            "--connectivity",
            help="Compare the segment connections in tags instead: added, removed and rewired "
            "(a segment whose source or target changed).",
        ),
    ] = False,
    connectivity_method: Annotated[
        str | None,
        typer.Option(
            "--connectivity-method",
            help="How connections are read with --connectivity: 'piping-toolkit' (segment chains "
            "from piping_toolkit, the default) or 'query' (the segment's sourceItem and "
            "targetItem). Compare both to see where they disagree.",
        ),
    ] = None,
    projection: Annotated[
        bool,
        typer.Option(
            "--projection",
            help="Compare the Git projections of the two models instead (review view): objects "
            "matched by their projection token, so an XML export's re-minted ids do not show as "
            "added and removed. --semantic-only leaves out the drawing.",
        ),
    ] = False,
    connectivity_key: Annotated[
        str | None,
        typer.Option(
            "--connectivity-key",
            help="With --projection: name connections by 'token' (the default; object tokens, so a "
            "renamed item keeps its connections, and a rewired segment is shown under its object) "
            "or 'tag' (a renamed item changes its connections).",
        ),
    ] = None,
    report: Annotated[
        str | None,
        typer.Option(
            "--report",
            help="A report view instead of the default change list. 'category' groups changes "
            f"by DEXPI class family ({_REPORT_CATEGORIES}) and labels each object by its tag. "
            "Works with --projection too, grouping that diff's changes the same way.",
        ),
    ] = None,
    depth: Annotated[
        int,
        typer.Option(
            "--depth",
            help="With --report category: 1 summary (counts per category), 2 objects, 3 "
            "attribute changes in full.",
        ),
    ] = 2,
    svg_output: Annotated[
        Path | None,
        typer.Option(
            "--svg-output",
            help="With --report svg: where to write the redline SVG (a directory yields a "
            "generated name). Defaults to the old model's path with a .redline.svg suffix.",
        ),
    ] = None,
    profiles: Profiles = None,
    lenient: Lenient = False,
    without_profiles: WithoutProfiles = False,
) -> None:
    """Compare two model states by stable id.

    Prints what was added, removed, moved and modified. ``--json`` gives the machine-readable
    DiffResult; ``--patch`` hands both models to an installed patch writer. Both models must share
    their ids -- revisions of one model saved as JSON. Two independent exports of a
    third-party file re-mint many ids on every load, and compare as mostly added and removed.

    ``--chain`` takes a series of revisions instead of two models.
    """
    if chain:
        _refuse_with_chain(
            {
                "--patch": as_patch,
                "--order": order,
                "--connectivity": connectivity,
                "--connectivity-method": connectivity_method is not None,
                "--connectivity-key": connectivity_key is not None,
                "--report": report is not None,
                "--svg-output": svg_output is not None,
            }
        )
        _print_chain(
            _chain_files(files),
            projection=projection,
            semantic_only=semantic_only,
            as_json=as_json,
            exit_code=exit_code,
            load=functools.partial(
                _load_model,
                lenient=lenient,
                without_profiles=without_profiles,
                schema_registry=_schema_registry(profiles),
            ),
        )
        return
    if len(files) != 2:
        raise typer.BadParameter(
            f"Expected two models, OLD and NEW, but got {len(files)}. Use --chain for a series "
            "of revisions."
        )
    old, new = files

    from pydexpi.diff import (
        id_diff,
        render_category_report,
        render_category_report_projection,
    )

    if as_json and as_patch:
        raise typer.BadParameter("--json and --patch are exclusive: pick one output.")
    if report is not None and report not in _REPORT_KINDS:
        raise typer.BadParameter(
            f"--report must be one of: {', '.join(_REPORT_KINDS)}. "
            f"Category report sections: {_REPORT_CATEGORIES}."
        )
    if report is not None and (as_json or as_patch or connectivity):
        raise typer.BadParameter(
            "--report prints its own view; it cannot be combined with --json, --patch or "
            "--connectivity."
        )
    if report == "svg" and not projection:
        raise typer.BadParameter("--report svg redlines a projection diff; it needs --projection.")
    if connectivity and (as_patch or semantic_only or order):
        raise typer.BadParameter(
            "--connectivity lists its own changes; it cannot be combined with --patch, "
            "--semantic-only or --order."
        )
    if projection and (as_json or as_patch or connectivity or order or connectivity_method):
        raise typer.BadParameter(
            "--projection prints its own view; it cannot be combined with --json, --patch, "
            "--connectivity, --connectivity-method or --order."
        )
    if connectivity_method is not None and connectivity_method not in _CONNECTIVITY_METHODS:
        raise typer.BadParameter(
            f"--connectivity-method must be one of: {', '.join(_CONNECTIVITY_METHODS)}."
        )
    if connectivity_method is not None and not connectivity:
        raise typer.BadParameter("--connectivity-method needs --connectivity.")
    if connectivity_key is not None and connectivity_key not in _CONNECTIVITY_KEYS:
        raise typer.BadParameter(
            f"--connectivity-key must be one of: {', '.join(_CONNECTIVITY_KEYS)}."
        )
    if connectivity_key is not None and not projection:
        raise typer.BadParameter("--connectivity-key needs --projection.")
    if as_patch and (semantic_only or order):
        # A patch reproduces the whole change, so a partial view of it is refused rather than
        # the option ignored.
        raise typer.BadParameter(
            "--patch always reproduces the whole change; it cannot be combined with "
            "--semantic-only or --order."
        )
    write_patch = None
    if as_patch:
        writers = discover_plugins(PATCH_WRITER_GROUP)
        if not writers:
            typer.echo(
                "Error: --patch needs an installed patch writer (entry-point group "
                "pydexpi.patch_writers); none is installed.",
                err=True,
            )
            raise typer.Exit(2)
        write_patch = writers[0]
    registry = _schema_registry(profiles)
    old_model = _load_model(
        old, lenient=lenient, without_profiles=without_profiles, schema_registry=registry
    )
    new_model = _load_model(
        new, lenient=lenient, without_profiles=without_profiles, schema_registry=registry
    )

    if connectivity:
        _print_connectivity(
            old_model,
            new_model,
            as_json=as_json,
            exit_code=exit_code,
            method=_CONNECTIVITY_METHODS[connectivity_method or "piping-toolkit"],
        )
        return

    if projection:
        from pydexpi.versioning import diff_projections, model_to_projection

        key = connectivity_key or "token"
        result_projection = diff_projections(
            model_to_projection(
                old_model,
                include_graphics=not semantic_only,
                connectivity_key=key,
                connection_names=True,
            ),
            model_to_projection(
                new_model,
                include_graphics=not semantic_only,
                connectivity_key=key,
                connection_names=True,
            ),
        )
        if report == "svg":
            # Beside the old model, as the option's help says; never the working directory.
            _write_redline(
                old_model,
                new_model,
                output=svg_output or old.with_suffix(".redline.svg"),
                exit_code=exit_code,
            )
            return
        if report is not None:
            _write_stdout(render_category_report_projection(result_projection, depth=depth))
        else:
            _print_projection_diff(result_projection)
        if exit_code and result_projection.has_changes:
            raise typer.Exit(1)
        return

    if write_patch is not None:
        write_patch(old_model, new_model, exit_code=exit_code)
        return

    result = id_diff(old_model, new_model, track_order=order)
    if semantic_only:
        result = result.semantic_only()
    # --exit-code answers "do the models differ?", and a reordered segment is a difference --
    # compare_models reports it -- so the status tracks order on every ordered list. It is
    # taken from its own diff, so --exit-code never changes what is printed. An unordered
    # list's order is not a difference here.
    differs = result.has_changes
    if exit_code and not order and not differs:
        status = id_diff(old_model, new_model, track_order=True)
        differs = (status.semantic_only() if semantic_only else status).has_changes
    if report is not None:
        _write_stdout(render_category_report(result, depth=depth))
        if exit_code and differs:
            raise typer.Exit(1)
        return
    if as_json:
        _write_stdout(result.model_dump_json(indent=2) + "\n")
    else:
        for title, entries, mark in (
            ("Added", result.added_objects, "+"),
            ("Removed", result.removed_objects, "-"),
            ("Moved", result.moved_objects, ">"),
            ("Modified", result.modified_objects, "~"),
        ):
            if not entries:
                continue
            typer.echo(f"{title} ({len(entries)})")
            for entry in entries:
                line = f"  {mark} {_describe(entry)}"
                if mark == ">":
                    line += (
                        f": {entry.old_parent_id}.{entry.old_container_attribute}"
                        f" -> {entry.new_parent_id}.{entry.new_container_attribute}"
                    )
                elif mark == "~":
                    line += ": " + ", ".join(change.attribute_name for change in entry.changes)
                typer.echo(line)
        typer.echo(
            f"{len(result.added_objects)} added, {len(result.removed_objects)} removed, "
            f"{len(result.moved_objects)} moved, {len(result.modified_objects)} modified"
        )
        if result.connectivity is not None and result.connectivity.has_changes:
            typer.echo("Connectivity")
            _echo_connectivity(result.connectivity)
    if exit_code and differs:
        raise typer.Exit(1)


@_core_app.command("git-projection")
@_refusing_profile_information
def git_projection(
    file: Annotated[Path, typer.Argument(help="Path to a DEXPI XML or JSON file.")],
    id_policy: Annotated[
        IdPolicyOption,
        typer.Option(
            "--id-policy",
            help="'source': trust ids not shaped like generated ones (XML exports). "
            "'all': trust every id (models kept as JSON with stable ids).",
        ),
    ] = IdPolicyOption.source,
    no_graphics: Annotated[
        bool, typer.Option("--no-graphics", help="Leave the drawing out.")
    ] = False,
    connection_names: Annotated[
        bool,
        typer.Option(
            "--connection-names",
            help="Append each connection's readable names, e.g. '# S1: H1007.N2 -> T4750.N1'. "
            "A renamed item then changes its connection lines.",
        ),
    ] = False,
    output: Annotated[
        Path | None, typer.Option("-o", "--output", help="Write to a file instead of stdout.")
    ] = None,
    profiles: Profiles = None,
    lenient: Lenient = False,
    without_profiles: WithoutProfiles = False,
) -> None:
    """Print a stable, reviewable text projection of a model, for Git.

    Small model changes give small text diffs, and the same model gives the same text however it
    was serialized. Use it as a Git textconv driver (see the CLI docs). It is a review view: it is
    not read back, and a textual diff of it is not a patch.
    """
    from pydexpi.versioning import model_to_projection

    loaded = _load_model(
        file,
        lenient=lenient,
        without_profiles=without_profiles,
        schema_registry=_schema_registry(profiles),
    )
    try:
        text = model_to_projection(
            loaded,
            id_policy=id_policy.value,
            include_graphics=not no_graphics,
            connection_names=connection_names,
        )
    except ValueError as error:
        # The model itself cannot be projected: two objects share an id, or one object is
        # composed under two parents (a lenient load keeps both). Say so, not a traceback.
        typer.echo(f"Cannot project {file.name}: {error}", err=True)
        raise typer.Exit(1) from error
    if output is None:
        _write_stdout(text)
        return
    _ensure_parent(output)
    output.write_bytes(text.encode("utf-8"))
    typer.echo(f"Projection written: {output}")


# ---------------------------------------------------------------------------
# The YAML notation
# ---------------------------------------------------------------------------

#: ``pydexpi yaml``: pyDEXPI's YAML notation, which needs the ``yaml`` extra.
_yaml_app = typer.Typer(
    name="yaml",
    help="Write a model in pyDEXPI's YAML notation, for editing in Git, and read it back.",
    no_args_is_help=True,
)
_core_app.add_typer(_yaml_app)


def _yaml_notation() -> ModuleType:
    """``pydexpi.loaders.yaml_notation``, or exit 2 when PyYAML is not installed."""
    try:
        from pydexpi.loaders import yaml_notation
    except ImportError as missing:
        typer.echo(str(missing), err=True)
        raise typer.Exit(2) from missing
    return yaml_notation


@_yaml_app.command("export")
@_refusing_profile_information
def yaml_export(
    file: Annotated[
        Path, typer.Argument(help="Path to a DEXPI XML, Proteus XML or DEXPI JSON file.")
    ],
    stem: Annotated[
        Path,
        typer.Argument(
            help="Where to write, without the file ending: <stem>.dexpi.yaml and "
            "<stem>.drawing.dexpi.yaml."
        ),
    ],
    against: Annotated[
        Path | None,
        typer.Option(
            "--against",
            help="The model file, <stem>.dexpi.yaml, this document was written from, when it "
            "comes back from a CAE tool: objects matched to it by tag keep its ids, and only "
            "new ones get a new id. The drawing file beside it is read too.",
        ),
    ] = None,
    profiles: Profiles = None,
    lenient: Lenient = False,
    without_profiles: WithoutProfiles = False,
) -> None:
    """Write a model in the YAML notation: the conceptual model and its drawing, two files.

    From XML, every object the document gives no id gets one derived from where it sits, the
    same on every export of the same document, and the YAML keeps it from then on; the name and
    uri of the document's Model are kept for the XML written back. From JSON, every id is the
    document's.

    With --against, the document is a model come back from a CAE tool, which keeps tags but not
    ids. Its objects are matched to the YAML's by tag and keep the YAML's ids; what is new gets
    an id, and what the YAML has and the document lacks is reported as removed. A model that
    went through the tool unchanged is written as the same text.
    """
    notation = _yaml_notation()
    registry = _schema_registry(profiles)
    previous = None
    if against is not None:
        if not against.exists():
            raise typer.BadParameter(f"File not found: {against}")
        try:
            previous = notation.load_yaml_file(
                against, strict=not lenient, schema_registry=registry
            )
        except notation.YamlNotationError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from error
    model = _load_model(
        file, lenient=lenient, without_profiles=without_profiles, schema_registry=registry
    )
    metadata = None
    if file.suffix.lower() == ".xml":
        metadata = notation.prepare_from_xml(model, file.read_bytes())
    if previous is not None:
        _report_reattachment(notation.reattach_ids(model, previous.model))
    model_file, drawing_file = notation.save_yaml(model, stem, metadata, schema_registry=registry)
    typer.echo(f"Written: {model_file} and {drawing_file}")


def _report_reattachment(reattachment: "IdReattachment") -> None:
    """Say how ``yaml export --against`` matched the objects: counts, then each exception."""
    typer.echo(
        f"Ids: {len(reattachment.by_tag)} kept by tag, {len(reattachment.by_place)} kept by "
        f"place, {len(reattachment.minted)} new, {len(reattachment.removed)} removed."
    )

    def described(entry: "ReattachedId") -> str:
        tag = f" {entry.tag}" if entry.tag else ""
        return f"{entry.class_name}{tag} [{entry.id}]"

    for entry in reattachment.by_place:
        renamed = f" (was {entry.previous_tag})" if entry.previous_tag else ""
        typer.echo(f"  kept by place: {described(entry)}{renamed}")
    for entry in reattachment.minted:
        typer.echo(f"  new: {described(entry)}")
    for entry in reattachment.removed:
        typer.echo(f"  removed: {described(entry)}")


@_yaml_app.command("import")
@_refusing_profile_information
def yaml_import(
    file: Annotated[Path, typer.Argument(help="Path to a model file, <stem>.dexpi.yaml.")],
    output: Annotated[
        Path, typer.Argument(help="Path to write: a .xml (DEXPI XML) or .json file.")
    ],
    drawing: Annotated[
        Path | None,
        typer.Option(
            "--drawing",
            help="The drawing file. By default <stem>.drawing.dexpi.yaml beside the model "
            "file, if it exists.",
        ),
    ] = None,
    profiles: Profiles = None,
    lenient: Lenient = False,
) -> None:
    """Read a model in the YAML notation and write it as DEXPI XML or JSON.

    A file that is not the notation -- an attribute or a class pyDEXPI does not have, an object
    without an id, an id given twice -- is reported with its line, and nothing is written (exit
    1). So is a model the loader cannot build as written, unless --lenient is given.

    Drawn labels are written as the drawing file has them. When one shows a value the model file
    no longer gives, such as a renamed tag, a warning names `pydexpi yaml relabel`, which redraws
    them in the drawing file.
    """
    from pydexpi.loaders.json_serializer import JsonSerializer
    from pydexpi.loaders.xml_serializer import DexpiXmlSerializer

    notation = _yaml_notation()
    for path in (file, drawing):
        if path is not None and not path.exists():
            raise typer.BadParameter(f"File not found: {path}")
    target = output.suffix.lower()
    if target not in (".xml", ".json"):
        raise typer.BadParameter(f"Unsupported output format '{target}'. Use .xml or .json.")
    # The serializers write a lowercase ending; announce the file they write.
    output = output.with_suffix(target)
    registry = _schema_registry(profiles)
    try:
        loaded = notation.load_yaml_file(
            file, drawing, strict=not lenient, schema_registry=registry
        )
    except notation.YamlNotationError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    if lenient and loaded.errors:
        levels = Counter(str(entry.level) for entry in loaded.errors)
        breakdown = ", ".join(f"{level}: {levels[level]}" for level in sorted(levels))
        typer.echo(
            f"--lenient: the loader recorded {len(loaded.errors)} issue(s) for {file.name} "
            f"({breakdown}); pydexpi.loaders.yaml_notation.load_yaml_file returns them.",
            err=True,
        )
    _warn_of_stale_labels(loaded.model, file, drawing, lenient)
    _ensure_parent(output)
    if target == ".json":
        JsonSerializer().save(loaded.model, output.parent, output.name)
    else:
        serializer = DexpiXmlSerializer(export_metadata=loaded.metadata, schema_registry=registry)
        serializer.save(loaded.model, output.parent, output.stem)
    typer.echo(f"Written: {output}")


def _relabel_command(file: Path, drawing: Path | None, lenient: bool) -> str:
    """The ``pydexpi yaml relabel`` command for these files and options, ready to paste."""
    words = ["pydexpi", "yaml", "relabel", str(file)]
    if drawing is not None:
        words += ["--drawing", str(drawing)]
    if lenient:
        words.append("--lenient")
    return shlex.join(words)


def _warn_of_stale_labels(
    model: "EngineeringModel", file: Path, drawing: Path | None, lenient: bool
) -> None:
    """One warning line when a drawn label shows a value the model no longer gives."""
    from pydexpi.toolkits.label_toolkit import LabelStatus, check_labels

    statuses = Counter(check.status for check in check_labels(model))
    stale, lossy_stale = statuses[LabelStatus.STALE], statuses[LabelStatus.LOSSY_STALE]
    if not stale and not lossy_stale:
        return
    command = f"`{_relabel_command(file, drawing, lenient)}`"
    if not lossy_stale:
        action = f"{command} redraws them"
    elif not stale:
        action = f"they are lossy and must be redrawn by hand; {command} lists them"
    else:
        action = (
            f"{command} redraws {stale} and lists the {lossy_stale} lossy one(s) to redraw by hand"
        )
    typer.echo(
        f"Warning: {stale + lossy_stale} drawn label(s) show a value the model file no longer "
        f"gives; {action}.",
        err=True,
    )


@_yaml_app.command("relabel")
def yaml_relabel(
    file: Annotated[Path, typer.Argument(help="Path to a model file, <stem>.dexpi.yaml.")],
    drawing: Annotated[
        Path | None,
        typer.Option(
            "--drawing",
            help="The drawing file. By default <stem>.drawing.dexpi.yaml beside the model file.",
        ),
    ] = None,
    check: Annotated[
        bool,
        typer.Option(
            "--check",
            help="Write nothing; exit 1 if a label is stale, lossy ones included. For CI.",
        ),
    ] = False,
    verbose: Annotated[
        bool,
        typer.Option(
            "--verbose",
            "-v",
            help="Also list the labels left as drawn (lossy, not rendered) when none is stale.",
        ),
    ] = False,
    lenient: Lenient = False,
) -> None:
    """Redraw the drawn labels a change in the model file left stale, in the drawing file.

    A drawn label holds the text it was drawn with, and a template that says which attributes it
    shows. Each label whose template now renders another text -- after a tag was renamed in the
    model file -- is redrawn, and only its text changes in the drawing file; a drawing with no
    stale label is not written. A label whose template could not have drawn its text (lossy: it
    shows more than the template says) or does not render is left as drawn. A lossy label that
    no longer shows the values its template renders is listed as lossy and stale: redraw it by
    hand.

    Prints how many labels are current, stale, lossy and not rendered, and lists each stale
    one. The labels left as drawn are listed too when a label is stale, or with --verbose.

    With --check nothing is written, and the command exits 1 if a label is stale, lossy ones
    included.
    """
    notation = _yaml_notation()
    drawing_file = drawing if drawing is not None else notation.drawing_path(file)
    for path in (file, drawing_file):
        if not path.exists():
            raise typer.BadParameter(f"File not found: {path}")
    try:
        report = notation.relabel_file(file, drawing_file, write=not check, strict=not lenient)
    except notation.YamlNotationError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error

    typer.echo(
        f"Labels: {len(report.current)} current, {len(report.stale)} stale, "
        f"{len(report.lossy)} lossy, {len(report.lossy_stale)} lossy and stale, "
        f"{len(report.unrendered)} not rendered."
    )

    def place(label: "DrawnLabel") -> str:
        return f"{drawing_file}:{label.line}: {label.id}"

    verb = "stale" if check else "relabelled"
    for label in report.stale:
        typer.echo(f"  {verb}: {place(label)}: {label.text!r} -> {label.rendered!r}")
    for label in report.lossy_stale:
        typer.echo(
            f"  lossy and stale, left as drawn: {place(label)}: {label.text!r} "
            f"(its template now draws {label.rendered!r}; redraw it by hand)"
        )
    if verbose or report.stale or report.lossy_stale:
        for label in report.lossy:
            typer.echo(
                f"  lossy, left as drawn: {place(label)}: {label.text!r} "
                f"(its template draws {label.rendered!r})"
            )
        for label in report.unrendered:
            typer.echo(f"  {label.status}, left as drawn: {place(label)}: {label.text!r}")
    command = _relabel_command(file, drawing, lenient)
    if report.lossy_stale:
        typer.echo(
            f"{len(report.lossy_stale)} lossy label(s) show a value the model file no longer "
            "gives, and cannot be redrawn from their template: redraw them by hand.",
            err=True,
        )
    if check:
        if report.stale:
            typer.echo(
                f"{len(report.stale)} stale label(s); `{command}` redraws them.",
                err=True,
            )
        if report.stale or report.lossy_stale:
            raise typer.Exit(1)
        return
    typer.echo(f"Written: {drawing_file}" if report.stale else f"Unchanged: {drawing_file}")


#: What every app gets before its plug-ins: the commands registered above, in their order, and
#: the command groups (``yaml``).
_CORE_COMMANDS = tuple(_core_app.registered_commands)
_CORE_GROUPS = tuple(_core_app.registered_groups)


def build_app() -> typer.Typer:
    """The CLI: the core's commands, then every installed plug-in's (:data:`CLI_PLUGIN_GROUP`).

    A plug-in may place its commands among the core's in the help, by rearranging
    ``app.registered_commands``.
    """
    built = typer.Typer(**_APP_SETTINGS)
    built.registered_commands.extend(_CORE_COMMANDS)
    built.registered_groups.extend(_CORE_GROUPS)
    for register in discover_plugins(CLI_PLUGIN_GROUP):
        register(built)
    return built


def __getattr__(name: str) -> typer.Typer:
    """Build ``app``, the ``pydexpi`` console script, on first access.

    Lazily, so that a plug-in may import this module's helpers at its own import time: the
    plug-ins are loaded only once this module has finished initialising, whichever of the two
    was imported first.
    """
    if name == "app":
        built = globals()["app"] = build_app()
        return built
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


if __name__ == "__main__":
    build_app()()
