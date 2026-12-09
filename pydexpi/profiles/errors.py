"""The errors of DEXPI profile support, and the issue they report. Every error is a ValueError."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pydexpi.profiles.identity import QualifiedName

__all__ = [
    "ProfileDefinitionError",
    "ProfileError",
    "ProfileExportError",
    "ProfileInformationError",
    "ProfileIssue",
]


@dataclass(frozen=True)
class ProfileIssue:
    """Something an object holds or lacks, as far as profiles are concerned.

    The guards report each extension value, profile class and declared profile they find; the
    registry's validation reports what does not fit the loaded profiles.
    """

    object_id: str
    object_class: str
    message: str
    property: QualifiedName | None = None

    def __str__(self) -> str:
        return f"{self.object_class} {self.object_id}: {self.message}"


class ProfileError(ValueError):
    """A profile cannot be used as asked: a name that does not resolve, a value that does not fit,
    a class a property does not apply to."""


class ProfileDefinitionError(ProfileError):
    """A profile file cannot be read or loaded."""


class ProfileInformationError(ProfileError):
    """An operation that cannot handle profile information yet was given a model holding some (R5).

    Attributes
    ----------
    operation : str
        What was refused, e.g. "The JSON export".
    issues : tuple[ProfileIssue, ...]
        Everything the model holds that the operation cannot handle; the message lists five.
    """

    def __init__(self, operation: str, issues: Sequence[ProfileIssue], detail: str = "") -> None:
        self.operation = operation
        self.issues = tuple(issues)
        listed = "\n".join(f"  {issue}" for issue in self.issues[:5])
        if len(self.issues) > 5:
            listed += f"\n  ... and {len(self.issues) - 5} more"
        super().__init__(
            f"{operation} cannot handle DEXPI profile information yet, and the model holds "
            f"some; it is refused rather than handled without it.{detail}\n{listed}"
        )


class ProfileExportError(ProfileInformationError):
    """A DEXPI XML export refused: the model holds profile information, and the serializer has
    no schema registry holding its profiles to write it with (decision 9 of ADR 0004, X1), or a
    lossy export finds no standard document that can hold the model. `DexpiXmlSerializer(
    schema_registry=...)` writes it; `DexpiXmlSerializer.export_lossy` writes it without and
    reports what it leaves out."""

    def __init__(
        self, issues: Sequence[ProfileIssue], detail: str, needs_registry: bool = True
    ) -> None:
        if not needs_registry:
            super().__init__("The DEXPI XML export", issues, detail)
            return
        self.operation = "The DEXPI XML export"
        self.issues = tuple(issues)
        listed = "\n".join(f"  {issue}" for issue in self.issues[:5])
        if len(self.issues) > 5:
            listed += f"\n  ... and {len(self.issues) - 5} more"
        ProfileError.__init__(
            self,
            f"The DEXPI XML export needs a schema registry holding the model's profiles to "
            f"write the profile information it holds; nothing is written.{detail}\n{listed}",
        )
