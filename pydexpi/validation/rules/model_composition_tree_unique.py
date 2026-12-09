"""Validation rule ensuring that every object in the model occurs once in the composition tree."""

from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, PyDexpiBaseModel
from pydexpi.toolkits import base_model_utils
from pydexpi.toolkits.display_name import get_display_name
from pydexpi.validation.engine import LevelOfRecommendation, RuleScope, ValidationIssue


class ModelCompositionTreeUnique:
    """Validate that every object in the model occurs once in the composition tree.

    Ensures that every object in the model is found once and only once in the composition tree.
    Multiple occurrences lead to ambiguous model structure. An object is told by its id, as in a
    serialized document, so two distinct objects that share an id are reported as well.
    """

    id = "pydexpi_model_composition_tree_unique"
    name = "Model composition tree unique"
    description = (
        "Validates that every object in the model occurs exactly once in the composition tree. "
        "Multiple references to the same object can lead to ambiguity and inconsistencies."
    )
    level_of_recommendation = LevelOfRecommendation.MANDATORY
    source = None
    applies_to = EngineeringModel
    # MODEL, explicitly rather than by default: this walks the whole
    # composition tree with one shared `seen` set, and 'appears twice in
    # the tree' is undefined for a single object.
    scope = RuleScope.MODEL

    def validate(self, obj: EngineeringModel) -> list[ValidationIssue]:
        """Evaluate rule against given EngineeringModel.

        Parameters
        ----------
        obj : EngineeringModel
            EngineeringModel to validate.

        Returns
        -------
        list[ValidationIssue]
            List of validation issues found.
        """
        issues = []

        seen: set[object] = set()
        duplicates = self._find_duplicates(obj, seen, {})
        # Where an extension composition of a DEXPI profile is involved, the profile's checks
        # report it (ADR 0004, S2): each problem is reported once, standard or profile.
        standard = [
            duplicate
            for marker, duplicate in duplicates.items()
            if ("through an extension", marker) not in seen
        ]

        # Make an issue for each duplicate found
        issues.extend(self._make_issues_for_duplicates(standard))

        return issues

    @classmethod
    def _find_duplicates(
        cls,
        model: PyDexpiBaseModel,
        seen: set[object],
        duplicates: dict[str | int, PyDexpiBaseModel],
        extension: bool = False,
    ) -> dict[str | int, PyDexpiBaseModel]:
        """Find the ids reached more than once in the composition tree.

        Keyed on the DEXPI id, alone and not with the class, because an XML ``xs:ID`` is unique
        across the whole document: the same object composed twice and two distinct objects that
        share an id both write one id twice. An object without an id falls back to ``id()``.
        Never ``==``: pydantic's comparison is deep per lookup, and two distinct same-id objects
        compare unequal as soon as any field differs. *extension* says the object is reached
        through an extension composition, or below one: *seen* records it for its marker.
        """
        marker = getattr(model, "id", None) or id(model)
        if extension:
            seen.add(("through an extension", marker))
        if marker in seen:
            duplicates.setdefault(marker, model)
        else:
            seen.add(marker)
        # An object met again on the path down to it composes itself, through standard or
        # extension compositions: reported as a duplicate above, and not walked again, so the
        # walk ends.
        on_path = ("on path", id(model))
        if on_path in seen:
            return duplicates
        seen.add(on_path)

        # Recursively check all compositional attributes, standard and those of the extension
        # properties of DEXPI profiles: an object has one composing owner across both (S2).
        values = [
            (value, extension)
            for value in base_model_utils.get_composition_attributes(
                model, standard_fields_only=True
            ).values()
        ]
        if model.__pydantic_private__ is not None:
            values += [
                (value, True)
                for value in base_model_utils.extension_attributes(model, "composition").values()
            ]
        for attr_value, through in values:
            if isinstance(attr_value, PyDexpiBaseModel):
                cls._find_duplicates(attr_value, seen, duplicates, through)
            elif isinstance(attr_value, list):
                for item in attr_value:
                    if isinstance(item, PyDexpiBaseModel):
                        cls._find_duplicates(item, seen, duplicates, through)

        seen.discard(on_path)
        return duplicates

    @classmethod
    def _make_issues_for_duplicates(
        cls,
        duplicates: list[PyDexpiBaseModel],
    ) -> list[ValidationIssue]:
        """Create validation issues for each duplicate instance."""
        issues = []
        for duplicate in duplicates:
            short_desc = f"Duplicate instance found: {get_display_name(duplicate)}"
            long_desc = (
                f"{get_display_name(duplicate)} occurs multiple "
                f"times in the composition tree. Each object should occur exactly once."
            )
            issues.append(
                ValidationIssue(
                    short_description=short_desc,
                    long_description=long_desc,
                    applied_rule_id=cls.id,
                    level_of_recommendation=cls.level_of_recommendation,
                    affected_component_ids=[duplicate.id],
                )
            )
        return issues
