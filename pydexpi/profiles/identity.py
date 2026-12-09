"""Qualified, versioned names (ADR 0004, decision 4 and R1).

A name in a DEXPI model is identified by the URI of the model that declares it and its dotted path
inside that model, never by a prefix or a Python class name. Extension values are keyed by these,
so the same model built through two registries is the same model.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["QualifiedName"]


@dataclass(frozen=True, order=True, slots=True)
class QualifiedName:
    """A name declared in a DEXPI model: the model's URI, which carries its version, and the dotted
    path inside it, e.g. ``Profile.NozzleExtension.NominalDiameter``."""

    model_uri: str
    path: str

    @property
    def name(self) -> str:
        """The last segment of the path."""
        return self.path.rsplit(".", 1)[-1]

    def child(self, name: str) -> QualifiedName:
        """The name *name* declared inside this one."""
        return QualifiedName(self.model_uri, f"{self.path}.{name}")

    def __str__(self) -> str:
        """``<model uri>#<path>``, the text form, which no prefix enters."""
        return f"{self.model_uri}#{self.path}"

    @classmethod
    def parse(cls, text: str) -> QualifiedName:
        """Read the text form `__str__` writes; ValueError for anything else."""
        model_uri, hash_sign, path = text.rpartition("#")
        if not hash_sign or not model_uri or not path:
            raise ValueError(f"{text!r} is no qualified name, written <model uri>#<path>.")
        return cls(model_uri, path)
