"""What a conversion through a model writes: the ids of its source, not the ids its load made up.

A document gives ids to the objects it refers to, and often to more, but rarely to all. Building
a model gives every object an id, so an object the document left without one gets a random id
(``id_<32 hex digits>``, `pydexpi.pydexpi_classes._base.make_id`) on every load. A conversion that
wrote those would write a different document each time, and a different one from the direct
conversion (`pydexpi.loaders.tree_ref_base.FormatConverter`), which builds no model and writes
the ids the source has (#54). `made_up_ids` names the ids such a conversion leaves out, which the
serializers take as ``omit_ids``.

`convert_file` converts a file either way, as ``pydexpi convert`` does.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydexpi.loaders.xml_parsing import parse_xml_bytes
from pydexpi.pydexpi_classes._base import PyDexpiBaseModel
from pydexpi.toolkits import base_model_utils as bmu

if TYPE_CHECKING:
    from pydexpi.loaders.compat.dexpi_2_0_to_2_0_1 import DocumentVersion
    from pydexpi.loaders.error_registry import ErrorRegistryEntry
    from pydexpi.profiles.registry import SchemaRegistry

__all__ = [
    "ConversionReport",
    "convert_file",
    "document_ids",
    "json_document_ids",
    "made_up_ids",
    "xml_document_ids",
]

#: Why a model with DEXPI profile information is written with all its ids.
KEEPS_ITS_IDS = (
    "A model with DEXPI profile information is written with all its ids: an object composed or "
    "referred to through an extension property needs its id to read back. Pass no omit_ids "
    "for it."
)


def xml_document_ids(root: Any) -> set[str]:
    """Every id a parsed XML document gives: DEXPI XML's ``id``, Proteus's ``ID``."""
    return {
        value
        for element in root.iter()
        for value in (element.get("id"), element.get("ID"))
        if value is not None
    }


def json_document_ids(data: Any) -> set[str]:
    """Every id a JSON model document gives, *data* parsed or as its text: each ``"id"`` text
    of a JSON object, at any depth."""
    if isinstance(data, (str, bytes)):
        data = json.loads(data)
    return set(_json_ids(data))


def _json_ids(data: Any) -> Iterator[str]:
    pending = [data]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            if isinstance(item.get("id"), str):
                yield item["id"]
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)


def document_ids(content: bytes, *, xml: bool) -> set[str]:
    """Every id the document *content* gives, DEXPI or Proteus XML if *xml*, else JSON."""
    return xml_document_ids(parse_xml_bytes(content)) if xml else json_document_ids(content)


def made_up_ids(model: PyDexpiBaseModel, source_ids: Collection[str]) -> frozenset[str]:
    """The ids a load made up for *model*: those a conversion leaves out (#54).

    An id is made up when it has the shape of one pyDEXPI generates (`is_generated_id`), the
    source document does not give it, and nothing in the model refers to its object: the object
    is written without an id, as its source has it, and reads back with a new one, as it did
    from its source. Every other id is written. A model with DEXPI profile information keeps
    all its ids: an object composed or referred to through an extension property needs its id
    to read back.

    Only ids are left out, so the document is the same on every conversion when every id the
    model needs comes from the source: for DEXPI XML and JSON without profile information. A
    Proteus load makes up objects that others refer to, such as the node positions of a pipe's
    center line, and their ids still differ between loads (#43).

    Parameters
    ----------
    model : PyDexpiBaseModel
        The model loaded from the document.
    source_ids : Collection[str]
        The ids the document gives (`xml_document_ids`, `json_document_ids`).

    Returns
    -------
    frozenset[str]
        The ids to leave out, as the serializers' ``omit_ids``.
    """
    from pydexpi.profiles.guard import profile_information
    from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

    if profile_information(model):
        return frozenset()
    source_ids = set(source_ids)
    # No object holds extension values now, so the getters below refuse none.
    objects = get_all_instances_in_model(model)
    referred = {
        target.id
        for obj in objects
        for value in bmu.get_reference_attributes(obj).values()
        for target in (value if isinstance(value, list) else [value])
        if isinstance(target, PyDexpiBaseModel)
    }
    return frozenset(
        obj.id
        for obj in objects
        if bmu.is_generated_id(obj.id) and obj.id not in source_ids and obj.id not in referred
    )


#: Why a direct conversion asked for (``fast=True``) took the validated route instead:
#: a schema registry was given, which only a model reads; the source is Proteus XML, not a
#: tree-reference format; it spells names of a DEXPI profile, which the direct route would read as
#: something else; it is DEXPI 2.0, which the direct route would write as 2.0.1 without
#: converting it; or the direct converter could not read or convert it.
Fallback = Literal["schema registry", "proteus", "profile spellings", "dexpi 2.0", "unreadable"]

_FORMATS = {".xml": "xml", ".json": "json"}


@dataclass(frozen=True)
class ConversionReport:
    """What `convert_file` did.

    Attributes
    ----------
    target : Path
        The file written.
    route : {"validated", "direct"}
        "validated" when the source was read into a pyDEXPI model and written from it, "direct"
        when it was translated without one (`pydexpi.loaders.tree_ref_base.FormatConverter`).
    errors : tuple[ErrorRegistryEntry, ...]
        What the validated route's load recorded, as ``load_xml_with_report`` and
        ``load_json_with_report`` return it: an entry at ERROR or CRITICAL is data of the source
        the written document does not hold. Empty on the direct route, which records nothing.
    fallback : Fallback | None
        Why a direct conversion asked for took the validated route; None otherwise.
    detail : str
        For a fallback: the profile prefixes the source spells names with, what says the
        source is DEXPI 2.0, or why the direct converter failed. Empty otherwise.
    """

    target: Path
    route: Literal["validated", "direct"]
    errors: tuple[ErrorRegistryEntry, ...] = ()
    fallback: Fallback | None = None
    detail: str = ""


def convert_file(
    source: str | Path,
    target: str | Path,
    *,
    fast: bool = False,
    strict: bool = True,
    schema_registry: SchemaRegistry | None = None,
) -> ConversionReport:
    """Convert a DEXPI XML, Proteus XML or DEXPI JSON file to DEXPI XML or JSON.

    The format of each file is told by its extension, ``.xml`` or ``.json``; XML input is
    DEXPI or Proteus by its content, as the loaders tell it. The XML written is DEXPI 2.0.1.

    By default the source is read into a pyDEXPI model, which validates it, and written from it.
    An object the source gives no id is written without one, unless another refers to it, so a
    DEXPI XML or JSON file converts to the same document on every run, and to the one the direct
    route writes: the same JSON value, and DEXPI XML up to the order of its ``Components``
    elements (#54). A source with DEXPI profile information keeps every id, and Proteus input
    objects that others refer to (#43), so their conversions may differ between runs.

    A DEXPI XML source that spells names of a profile it imports is refused without a
    *schema_registry* holding it, unless *strict* is False: read without it, what the profile
    says would be lost, recorded only in the report's errors. ``pydexpi convert`` shares this
    function's conversion and refuses it alike.

    With *fast*, the source is translated directly, without a model: nothing is validated or
    reported, and the document is written as it is. Where the direct route cannot convert the
    source the validated route is taken, and the report says why (`ConversionReport.fallback`).

    Parameters
    ----------
    source : str | Path
        The file to convert.
    target : str | Path
        The file to write; its directory must exist. Overwritten if it exists.
    fast : bool, optional
        Translate directly, without building a model. Default is False.
    strict : bool, optional
        As for `pydexpi.loaders.public.load_xml_with_report`: whether an object omitting a
        mandatory attribute is left out, and a DEXPI 2.0 document that 2.0.1 cannot represent
        without copying or dropping data refused; and whether a document spelling names of a
        profile read without it is refused (above). The validated route only. Default is True.
    schema_registry : SchemaRegistry, optional
        The registry DEXPI profiles are read and written with (ADR 0004); a document naming
        profiles is converted with them. The validated route only. Default is None.

    Returns
    -------
    ConversionReport
        The route taken, and what its load recorded.

    Raises
    ------
    ValueError
        If either file's extension is neither ``.xml`` nor ``.json``, a strict conversion
        refuses a document spelling names of a profile read without it, or the source does not
        load, as the loaders raise it: a JSON document naming profiles none of which the
        registry holds, or `pydexpi.loaders.compat.ConversionRefusedError` (a ValueError) on a
        strict load of a DEXPI 2.0 document 2.0.1 cannot represent without copying or dropping
        data. Nothing is written.
    lxml.etree.XMLSyntaxError
        If an XML source is not well-formed.
    FileNotFoundError
        If the source or the target's directory does not exist.
    """
    source, target = Path(source), Path(target)
    source_format = _format_of(source, "source")
    target_format = _format_of(target, "target")
    content = source.read_bytes()
    if not target.parent.is_dir():
        raise FileNotFoundError(f"The directory of the target {target} does not exist.")

    fallback: Fallback | None = None
    detail = ""
    if fast:
        if schema_registry is not None:
            fallback = "schema registry"
        else:
            from pydexpi.loaders.public import _has_plant_information_tag

            if source_format == "xml" and _has_plant_information_tag(content):
                fallback = "proteus"
            else:
                try:
                    text = _convert_directly(content, source_format, target_format)
                except _DirectRouteUnavailable as unavailable:
                    fallback, detail = unavailable.fallback, unavailable.detail
                else:
                    _write(target, text)
                    return ConversionReport(target, "direct")

    from pydexpi.loaders.public import load_json_with_report, load_xml_with_report

    if source_format == "xml":
        if strict and schema_registry is None:
            _refuse_unread_profiles(source, content)
        report = load_xml_with_report(content, strict=strict, schema_registry=schema_registry)
    else:
        report = load_json_with_report(
            content.decode("utf-8"), strict=strict, schema_registry=schema_registry
        )
    _write_validated(report.model, content, source_format, target, target_format, schema_registry)
    return ConversionReport(target, "validated", report.errors, fallback, detail)


def _write_validated(
    model: PyDexpiBaseModel,
    content: bytes,
    source_format: str,
    target: Path,
    target_format: str,
    schema_registry: SchemaRegistry | None,
) -> None:
    """Write *model*, loaded from *content*, to *target*, without the ids its load made up."""
    from pydexpi.loaders.json_serializer import JsonSerializer
    from pydexpi.loaders.xml_serializer import DexpiXmlSerializer

    omit_ids = made_up_ids(model, document_ids(content, xml=source_format == "xml"))
    serializer = (
        JsonSerializer(omit_ids=omit_ids)
        if target_format == "json"
        # DEXPI XML carries the model's profile information with the registry (ADR 0004, X1).
        else DexpiXmlSerializer(schema_registry=schema_registry, omit_ids=omit_ids)
    )
    _write(target, serializer.export_to_string(model))


def _refuse_unread_profiles(source: Path, content: bytes) -> None:
    """Raise ValueError for a DEXPI XML document spelling names of a profile it imports.

    A reader without the profile reads its names as unknown attributes, since it cannot tell a
    profile from another vendor's model (ADR 0004, R5, R8): the conversion would lose what the
    profile says. A document that is not well-formed is left to the loader to report.
    """
    from lxml import etree

    from pydexpi.loaders.xml_profiles import profile_spellings

    try:
        root = parse_xml_bytes(content)
    except etree.XMLSyntaxError:
        return
    found = profile_spellings(root)
    if found:
        imports = " and ".join(f"{uri} as {prefix}" for prefix, uri in found)
        them = "it" if len(found) == 1 else "them"
        raise ValueError(
            f"{source.name} imports {imports} and spells names with {them}: read without "
            f"{them}, what {them} say would be lost. Pass a schema_registry holding {them}, or "
            f"strict=False to read without {them}, the loss recorded in the report's errors."
        )


def _format_of(path: Path, role: str) -> str:
    found = _FORMATS.get(path.suffix.lower())
    if found is None:
        raise ValueError(
            f"The {role} {path.name} is neither .xml nor .json; convert_file tells a file's "
            f"format by its extension."
        )
    return found


def _write(target: Path, text: str) -> None:
    # newline="" writes the text as it is: the default would rewrite each line feed to
    # os.linesep, and a document converted on Windows would differ from one converted elsewhere.
    with open(target, "w", encoding="utf-8", newline="") as file:
        file.write(text)


class _DirectRouteUnavailable(Exception):
    def __init__(self, fallback: Fallback, detail: str = "") -> None:
        super().__init__(detail)
        self.fallback: Fallback = fallback
        self.detail = detail


def _convert_directly(content: bytes, source_format: str, target_format: str) -> str:
    """*content* translated to *target_format* without a model.

    Raises
    ------
    _DirectRouteUnavailable
        Where the direct route cannot convert it: the validated route can.
    """
    from pydexpi.loaders.compat import DEXPI_2_0, json_reading_version, xml_reading_version
    from pydexpi.loaders.json_serializer import (
        JsonDeserializationElement,
        JsonSerializationElement,
    )
    from pydexpi.loaders.tree_ref_base import FormatConverter
    from pydexpi.loaders.xml_serializer import (
        DexpiXmlDeserializationElement,
        DexpiXmlModelMetadata,
        DexpiXmlSerializationElement,
    )

    element: Any
    version: DocumentVersion
    try:
        text = content.decode("utf-8")
        if source_format == "xml":
            element = DexpiXmlDeserializationElement.load_from_string(text)
            version = xml_reading_version(element.element)
        else:
            element = JsonDeserializationElement.load_from_string(text)
            version = json_reading_version(element.data)
    # Whatever stops the direct converter, the validated route reads the document or says why.
    except Exception as failure:
        raise _DirectRouteUnavailable("unreadable", str(failure)) from failure

    # The direct route reads no profile: a document spelling names of one would come out as
    # something else (S2). The validated route reads it, or records what it cannot.
    if source_format == "xml":
        from pydexpi.loaders.xml_profiles import profile_spellings

        spelled = [
            prefix for prefix, _ in profile_spellings(element.element.getroottree().getroot())
        ]
    else:
        from pydexpi.profiles.documents import PROFILES_KEY, holds_profile_spellings

        data = element.data
        named = isinstance(data, dict) and bool(data.get(PROFILES_KEY))
        spelled = ["profiles"] if named or holds_profile_spellings(data) else []
    if spelled:
        raise _DirectRouteUnavailable("profile spellings", ", ".join(spelled))

    if version.declared == DEXPI_2_0:
        # It would be written as 2.0.1 without being converted; the validated route reads it as
        # 2.0.1.
        raise _DirectRouteUnavailable("dexpi 2.0", version.evidence)

    def factory() -> Any:
        if target_format == "json":
            return JsonSerializationElement()
        # The metadata the DexpiXmlSerializer applies, so both routes write the same header.
        return DexpiXmlSerializationElement(metadata=DexpiXmlModelMetadata())

    try:
        return FormatConverter(factory).convert_deser_to_ser(element).export_to_string()
    # As above: no failure of the direct converter stops the conversion.
    except Exception as failure:
        raise _DirectRouteUnavailable("unreadable", str(failure)) from failure
