"""DEXPI profiles: a schema registry for classes and properties beyond the standard model.

A *profile* is a model file in the DEXPI metamodel's XML form that adds classes and class
extensions to the standard models. ADR 0004 records how pyDEXPI supports them; this is its
roadmap stages 2 to 5. `SchemaRegistry` holds the standard model and the profiles loaded into it
explicitly; names are `QualifiedName`s; extension values are stored on the object and set only
through the registry. The loaders take ``schema_registry=``; the JSON model, the YAML notation
(`pydexpi.profiles.documents`) and DEXPI XML (`pydexpi.loaders.xml_profiles`) carry profile
information. An operation that cannot carry profile information yet refuses a model holding some
(`ProfileInformationError`); DEXPI XML is written without it only on request
(``DexpiXmlSerializer.export_lossy``), with a report.
"""

from pydexpi.profiles import generated as _generated
from pydexpi.profiles.classes import is_profile_class
from pydexpi.profiles.errors import (
    ProfileDefinitionError,
    ProfileError,
    ProfileExportError,
    ProfileInformationError,
    ProfileIssue,
)
from pydexpi.profiles.guard import profile_information
from pydexpi.profiles.identity import QualifiedName
from pydexpi.profiles.metamodel import ProfileModel, read_profile
from pydexpi.profiles.registry import SchemaRegistry
from pydexpi.profiles.schema import ExtensionProperty
from pydexpi.profiles.value_types import ProfileDatum
from pydexpi.profiles.values import extension_values
from pydexpi.profiles.xml_export import (
    AffectedReference,
    ClassDowngrade,
    LossyXmlExport,
    OmittedValue,
    XmlLossReport,
)

__all__ = [
    "AffectedReference",
    "ClassDowngrade",
    "ExtensionProperty",
    "LossyXmlExport",
    "OmittedValue",
    "ProfileDatum",
    "ProfileDefinitionError",
    "ProfileError",
    "ProfileExportError",
    "ProfileInformationError",
    "ProfileIssue",
    "ProfileModel",
    "QualifiedName",
    "SchemaRegistry",
    "XmlLossReport",
    "extension_values",
    "is_profile_class",
    "profile_information",
    "read_profile",
]
