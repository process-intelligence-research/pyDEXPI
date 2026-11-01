"""Tests for the packaged Neo4j Browser GRASS stylesheet.

These tests cover the semantic contract of the stylesheet — that it is packaged
and reachable, that it captions nodes with ``displayName``, that every styled
selector corresponds to something the graph export actually emits, and that it
avoids the three silent-failure modes of the Neo4j Browser GRASS parser. Exact
colours and diameters are deliberately not asserted; they are presentation
choices, not contracts.

The parser rules encoded below come from neo4j/neo4j-browser,
``src/neo4j-arc/graph-visualization/models/GraphStyle.ts``:

* only single quotes delimit a value, so ``caption: "{x}"`` ends the rule block
  early and silently drops the remaining properties;
* there is no comment syntax, so text before a rule is merged into that rule's
  selector and silently disables it;
* a property is split on ``:`` and only the first two parts are kept, so a value
  containing a colon is silently truncated.
"""

import re
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

import pytest

from pydexpi import pydexpi_classes
from pydexpi.exports.neo4j_export import get_neo4j_records

#: Repository root, derived from this file rather than the working directory, so
#: these checks do not depend on pytest being invoked from the repository root.
REPO_ROOT = Path(__file__).resolve().parents[2]

RESOURCE_PACKAGE = "pydexpi.exports.resources"
STYLESHEET_NAME = "pydexpi-neo4j-browser.grass"
GRAPH_LEVELS = ("complete", "process", "conceptual")

# Relationship types that are not DEXPI class names (set in GraphLoader._add_edges).
EDGE_LABEL_TYPES = frozenset({"composition", "reference"})

# Marker labels added by an import pipeline rather than by the DEXPI hierarchy.
# The APOC recipe in the neo4j_export module docstring attaches ``_DexpiNode`` so
# ``sourceId`` can be indexed; pipelines observed in the wild keep it, or add
# ``DexpiNode`` / ``DexpiElement``. Styling all three gives every node an anchor
# even when the DEXPI inheritance labels are curated away on import.
MARKER_LABELS = frozenset({"DexpiNode", "_DexpiNode", "DexpiElement"})

# Style properties Neo4j Browser actually reads, from GraphStyle.ts DEFAULT_STYLE
# and the GrassEditor property pickers. Anything else is silently ignored.
SUPPORTED_NODE_PROPERTIES = frozenset(
    {
        "caption",
        "defaultCaption",
        "diameter",
        "color",
        "border-color",
        "border-width",
        "text-color-internal",
        "font-size",
    }
)
SUPPORTED_RELATIONSHIP_PROPERTIES = frozenset(
    {
        "caption",
        "defaultCaption",
        "color",
        "shaft-width",
        "font-size",
        "padding",
        "text-color-external",
        "text-color-internal",
    }
)

# Line-style properties that GRASS does not support for relationships. Neither
# the classic renderer nor the Browser style editor exposes any of them, so a
# rule using one would be dropped without warning.
UNSUPPORTED_PROPERTIES = frozenset(
    {"dashed", "dotted", "line-style", "border-style", "stroke-dasharray", "stroke-style"}
)

# Broad semantic categories the visual grammar is built on. Concrete DEXPI
# classes inherit their appearance from these rather than being styled one by one.
SEMANTIC_CATEGORY_LABELS = frozenset(
    {
        "ProcessEquipment",
        "PipingNetworkSystem",
        "PipingNetworkSegment",
        "PipingComponent",
        "PipeFitting",
        "Nozzle",
        "PipingNode",
        "ProcessInstrumentationFunction",
        "MeasuringSystem",
        "ProcessSignalGeneratingFunction",
        "SignalConveyingFunction",
        "ActuatingFunction",
        "ActuatingSystem",
        "GraphicalElement",
    }
)

# Generic inheritance labels. They exist so every node keeps a caption and a
# colour; they must stay neutral and must never outrank a semantic category.
FALLBACK_LABELS = frozenset(
    {"DexpiElement", "DexpiNode", "_DexpiNode", "ConceptualObject", "TechnicalItem"}
)


def hue(hex_colour: str) -> float:
    """Return the HSL hue angle in degrees for a ``#rrggbb`` colour."""
    raw = hex_colour.lstrip("#")
    red, green, blue = (int(raw[i : i + 2], 16) / 255 for i in (0, 2, 4))
    high, low = max(red, green, blue), min(red, green, blue)
    if high == low:
        return 0.0
    span = high - low
    if high == red:
        angle = ((green - blue) / span) % 6
    elif high == green:
        angle = (blue - red) / span + 2
    else:
        angle = (red - green) / span + 4
    return angle * 60


def hue_gap(first: str, second: str) -> float:
    """Return the smallest angular distance between two hues, in degrees."""
    delta = abs(hue(first) - hue(second)) % 360
    return min(delta, 360 - delta)


def luminance(hex_colour: str) -> float:
    """Return the WCAG relative luminance of a ``#rrggbb`` colour."""
    raw = hex_colour.lstrip("#")
    channels = []
    for offset in (0, 2, 4):
        value = int(raw[offset : offset + 2], 16) / 255
        channels.append(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4)
    red, green, blue = channels
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    """Return the WCAG contrast ratio between two colours."""
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


#: Node fills at least this light vanish against the pale Neo4j canvas. Helper
#: and inheritance rules may sit above it; engineering categories may not.
CANVAS_FILL_CEILING = luminance("#E0E8EC")

#: Labels whose rules are deliberately subordinate, so the canvas rule and the
#: border-strength rule below do not apply to them.
SUBORDINATE_LABELS = FALLBACK_LABELS | {
    "GraphicalElement",
    "GraphicalPrimitive",
    "GraphicsGroup",
    "Label",
    "Shape",
    "ShapeCatalogue",
    "TextTemplate",
}


def read_stylesheet() -> str:
    """Return the packaged stylesheet text via importlib.resources."""
    return files(RESOURCE_PACKAGE).joinpath(STYLESHEET_NAME).read_text(encoding="utf-8")


def parse_grass(text: str) -> list[tuple[str, dict[str, str]]]:
    """Parse GRASS the way Neo4j Browser does, preserving rule order.

    Faithful port of ``GraphStyleModel.parse``. Returns ``(selector, props)``
    pairs in file order, which is the order Browser applies them in.
    """
    inside_string = False
    inside_props = False
    keyword = ""
    props = ""
    raw: list[tuple[str, str]] = []
    for char in text:
        skip = True
        if char == "{":
            if not inside_string:
                inside_props = True
            else:
                skip = False
        elif char == "}":
            if not inside_string:
                inside_props = False
                raw.append((keyword, props))
                keyword = ""
                props = ""
            else:
                skip = False
        elif char == "'":
            inside_string = not inside_string
        else:
            skip = False
        if skip:
            continue
        if inside_props:
            props += char
        elif not re.match(r"[\s\n]", char):
            keyword += char

    rules: list[tuple[str, dict[str, str]]] = []
    for selector, body in raw:
        parsed: dict[str, str] = {}
        for prop in body.split(";"):
            parts = prop.split(":")
            if len(parts) >= 2 and parts[0] and parts[1]:
                parsed[parts[0].strip()] = parts[1].strip()
        rules.append((selector, parsed))
    return rules


@pytest.fixture(scope="module")
def stylesheet_text() -> str:
    """The packaged stylesheet as text."""
    return read_stylesheet()


@pytest.fixture(scope="module")
def rules(stylesheet_text: str) -> list[tuple[str, dict[str, str]]]:
    """Parsed stylesheet rules in file order."""
    return parse_grass(stylesheet_text)


@pytest.fixture(scope="module")
def node_selectors(rules) -> list[str]:
    """Labels of all ``node.<Label>`` rules, in file order."""
    return [sel.split(".", 1)[1] for sel, _ in rules if sel.startswith("node.")]


@pytest.fixture(scope="module")
def relationship_selectors(rules) -> list[str]:
    """Types of all ``relationship.<Type>`` rules, in file order."""
    return [sel.split(".", 1)[1] for sel, _ in rules if sel.startswith("relationship.")]


class TestResourceAvailability:
    """Tests that the stylesheet is packaged and reachable."""

    def test_available_via_importlib_resources(self):
        """The stylesheet is readable through importlib.resources."""
        text = read_stylesheet()
        assert text.strip(), "packaged stylesheet is empty"

    def test_resource_is_traversable(self):
        """The resource reports itself as an existing file."""
        resource = files(RESOURCE_PACKAGE).joinpath(STYLESHEET_NAME)
        assert resource.is_file()

    def test_lives_inside_the_package_tree(self):
        """The stylesheet sits inside pydexpi/ so it ships with the package."""
        expected = REPO_ROOT / "pydexpi" / "exports" / "resources" / STYLESHEET_NAME
        assert expected.exists(), f"{expected} not found — packaging would omit it"


class TestParsesCleanly:
    """Tests that Neo4j Browser can actually parse the stylesheet."""

    def test_produces_rules(self, rules):
        """Parsing yields a non-trivial set of rules."""
        assert len(rules) > 10

    def test_every_selector_is_well_formed(self, rules):
        """No rule has a malformed selector, which is how GRASS fails silently."""
        malformed = [
            sel
            for sel, _ in rules
            if sel not in ("node", "relationship")
            and not sel.startswith(("node.", "relationship."))
        ]
        assert malformed == [], f"malformed selectors (parser corruption): {malformed}"

    def test_no_rule_is_empty(self, rules):
        """Every rule declares at least one property."""
        empty = [sel for sel, props in rules if not props]
        assert empty == [], f"rules with no parsed properties: {empty}"

    def test_no_duplicate_selectors(self, rules):
        """Each selector appears once, so rule precedence stays readable."""
        seen = [sel for sel, _ in rules]
        duplicates = sorted({s for s in seen if seen.count(s) > 1})
        assert duplicates == [], f"duplicate selectors: {duplicates}"


class TestSilentFailureGuards:
    """Guards against the three ways a GRASS file fails without an error."""

    def test_no_double_quoted_values(self, stylesheet_text):
        """Values use single quotes; double quotes truncate the rule block."""
        offenders = [
            line.strip() for line in stylesheet_text.splitlines() if re.search(r':\s*"', line)
        ]
        assert offenders == [], f"double-quoted values break the parser: {offenders}"

    def test_no_comment_syntax_before_rules(self, stylesheet_text):
        """No comment markers appear before the final rule.

        GRASS has no comment syntax: text preceding a rule is merged into that
        rule's selector. Only the trailing prose after the last ``}`` is safe.
        """
        head = stylesheet_text[: stylesheet_text.rfind("}") + 1]
        offenders = [
            line.strip()
            for line in head.splitlines()
            if line.lstrip().startswith(("//", "#", "/*", "*"))
        ]
        assert offenders == [], f"comments disable the following rule: {offenders}"

    def test_every_caption_is_a_single_token(self, rules):
        """Captions hold exactly one `{property}` placeholder, or `<type>`.

        The rebuilt Neo4j Browser (default on localhost since 2025.05, Aura from
        2025.08) resolves a caption as a single property name. A template with two
        placeholders or literal text mixed in — such as
        ``'{lineNumber} {nominalDiameterRepresentation}'`` — renders as nothing at
        all, with the colour and width still applied so the rule looks healthy.
        The classic Browser interpolates the same template correctly, so this
        breaks on one engine only, and silently.
        """
        offenders = []
        for selector, props in rules:
            caption = props.get("caption")
            if caption is None or caption == "<type>":
                continue
            placeholders = re.findall(r"\{[^{}]*\}", caption)
            if len(placeholders) != 1 or placeholders[0] != caption:
                offenders.append((selector, caption))
        assert offenders == [], f"captions must be a single token: {offenders}"

    def test_no_colon_in_any_value(self, rules):
        """No value contains a colon, which would silently truncate it."""
        offenders = [
            (sel, key, value)
            for sel, props in rules
            for key, value in props.items()
            if ":" in value
        ]
        assert offenders == [], f"values with a colon get truncated: {offenders}"

    def test_trailing_prose_has_no_quotes_or_braces(self, stylesheet_text):
        """The explanatory block after the last rule contains no `'`, `"`, `{` or `}`.

        The parser keeps consuming after the final rule. A quote there flips its
        string state and a brace resumes rule parsing, so prose mentioning a
        caption template like a quoted placeholder silently appends a junk rule
        built from the whole paragraph.
        """
        lines = stylesheet_text.splitlines()
        last_rule = max(i for i, line in enumerate(lines) if line.strip() == "}")
        trailer = "\n".join(lines[last_rule + 1 :])
        offenders = sorted({char for char in trailer if char in "'\"{}"})
        assert offenders == [], f"trailing prose must not contain {offenders}"

    def test_trailing_prose_creates_no_rule(self, rules):
        """The explanatory block after the last brace is ignored by the parser."""
        for selector, _ in rules:
            assert " " not in selector
            assert len(selector) < 60, f"prose leaked into a selector: {selector!r}"


class TestGenericRules:
    """Tests for the generic fallback rules."""

    def test_generic_node_rule_exists(self, rules):
        """A bare `node` rule provides the fallback styling."""
        assert "node" in dict(rules)

    def test_generic_node_caption_uses_display_name(self, rules):
        """The generic node caption interpolates displayName."""
        assert dict(rules)["node"]["caption"] == "{displayName}"

    def test_generic_node_rule_comes_first(self, rules):
        """The generic node rule precedes every node.<Label> rule.

        Browser merges all matching rules in file order and the last match wins
        per property, so the fallback must come first to be overridable.
        """
        selectors = [sel for sel, _ in rules]
        node_specific = [i for i, s in enumerate(selectors) if s.startswith("node.")]
        assert selectors.index("node") < min(node_specific)

    def test_every_node_rule_sets_the_display_name_caption(self, rules):
        """Every node rule repeats `caption: '{displayName}'`.

        ``setDefaultNodeStyle`` generates its own caption rule for any node that
        no *label-scoped* rule gives a caption to, and appends it, so it wins. Its
        guess takes the first property matching ``/name$/i``, which for a DEXPI
        node can be ``deviceTypeName``, ``tagName``, ``subTagName`` or
        ``pipingComponentName`` — an ``ActuatingFunction`` ends up captioned
        ``general`` rather than ``Actuating Function (...)``. Repeating the caption
        on every rule makes that impossible regardless of which labels a node
        carries, which matters when an import pipeline curates the label set.
        """
        offenders = [
            selector
            for selector, props in rules
            if selector.startswith("node") and props.get("caption") != "{displayName}"
        ]
        assert offenders == [], f"node rules without a displayName caption: {offenders}"

    def test_every_node_rule_sets_a_colour(self, rules):
        """Every node rule sets `color`, so Browser never generates one.

        Same mechanism as the caption: a label-scoped rule must declare ``color``
        or Browser assigns its own by the alphabetically-first label.
        """
        offenders = [
            selector
            for selector, props in rules
            if selector.startswith("node") and "color" not in props
        ]
        assert offenders == [], f"node rules without a colour: {offenders}"

    def test_generic_relationship_rule_exists(self, rules):
        """A bare `relationship` rule provides the fallback styling."""
        assert "relationship" in dict(rules)

    def test_generic_relationship_caption_is_type(self, rules):
        """The generic relationship caption falls back to the type name."""
        assert dict(rules)["relationship"]["caption"] == "<type>"

    def test_generic_relationship_rule_comes_first(self, rules):
        """The generic relationship rule precedes every typed rule."""
        selectors = [sel for sel, _ in rules]
        typed = [i for i, s in enumerate(selectors) if s.startswith("relationship.")]
        assert selectors.index("relationship") < min(typed)


class TestSelectorsAreReal:
    """Tests that no selector references an invented label or type."""

    def test_every_node_label_is_a_dexpi_class(self, node_selectors):
        """Each styled node label is a real pyDEXPI class or a known marker label."""
        unknown = [
            lbl
            for lbl in node_selectors
            if lbl not in MARKER_LABELS and not hasattr(pydexpi_classes, lbl)
        ]
        assert unknown == [], f"styled labels that are not DEXPI classes: {unknown}"

    def test_every_relationship_type_is_real(self, relationship_selectors):
        """Each styled relationship type is an edge label or a DEXPI class name."""
        unknown = [
            rel
            for rel in relationship_selectors
            if rel not in EDGE_LABEL_TYPES and not hasattr(pydexpi_classes, rel)
        ]
        assert unknown == [], f"styled relationship types that do not exist: {unknown}"

    def test_no_structural_mixins_are_styled(self, node_selectors):
        """Structural marker mixins stay unstyled so they never win a property.

        These labels appear on many unrelated nodes; styling them would make a
        node's appearance depend on an implementation detail of the hierarchy.
        """
        mixins = {
            "SensingLocation",
            "ActuatingElectricalLocation",
            "PipingSourceItem",
            "PipingTargetItem",
            "PipingNodeOwner",
            "PipingNetworkSegmentItem",
            "ChamberOwner",
            "NozzleOwner",
            "TransmissionDriver",
            "PlantAreaLocatedStructure",
            "PlantSystemLocatedStructure",
            "PlantTrainLocatedStructure",
            "SignalConveyingFunctionSource",
            "SignalConveyingFunctionTarget",
        }
        styled = mixins.intersection(node_selectors)
        assert styled == set(), f"structural mixins should not be styled: {styled}"


class TestAgainstRealExport:
    """Tests the stylesheet against labels the export actually emits."""

    @pytest.mark.parametrize("graph_level", GRAPH_LEVELS)
    def test_every_node_matches_a_label_scoped_rule(
        self, loaded_example_dexpi, node_selectors, graph_level
    ):
        """Every exported node is covered by at least one node.<Label> rule.

        This is what stops Neo4j Browser injecting its own colour and caption
        rules: ``setDefaultNodeStyle`` only counts rules that carry a label, so a
        bare ``node`` rule alone would be overridden by Browser's generated one.
        """
        records = get_neo4j_records(loaded_example_dexpi, graph_level=graph_level)
        styled = set(node_selectors)
        uncovered = [
            node[":LABEL"]
            for node in records.nodes
            if not styled.intersection(node[":LABEL"].split(";"))
        ]
        assert uncovered == [], f"unanchored nodes at {graph_level}: {uncovered[:5]}"

    @pytest.mark.parametrize("graph_level", GRAPH_LEVELS)
    def test_every_relationship_type_has_a_rule(
        self, loaded_example_dexpi, relationship_selectors, graph_level
    ):
        """Every emitted relationship type has a dedicated rule."""
        records = get_neo4j_records(loaded_example_dexpi, graph_level=graph_level)
        emitted = {edge[":TYPE"] for edge in records.relationships}
        missing = sorted(emitted.difference(relationship_selectors))
        assert missing == [], f"unstyled relationship types at {graph_level}: {missing}"

    def test_styled_labels_are_emitted_by_the_reference_model(
        self, loaded_example_dexpi, node_selectors
    ):
        """Styled labels are exercised by the reference P&ID, or listed below.

        The allowlist holds labels that are genuinely reachable but absent from
        this particular fixture, so a styled label that no model could ever carry
        still fails. Keeping the list explicit makes each exemption a decision
        rather than an oversight.
        """
        emitted: set[str] = set()
        for graph_level in GRAPH_LEVELS:
            records = get_neo4j_records(loaded_example_dexpi, graph_level=graph_level)
            for node in records.nodes:
                emitted.update(node[":LABEL"].split(";"))

        # The reference model's graph does not walk the drawing tree, so these
        # never appear here — they exist to anchor models that do include it.
        artefact_labels = {
            "GraphicalElement",
            "GraphicalPrimitive",
            "GraphicsGroup",
            "Label",
            "Shape",
            "ShapeCatalogue",
            "TextTemplate",
        }
        # Real DEXPI 2.0 classes the reference P&ID simply does not use.
        # MeasuringSystem is the system counterpart of
        # ProcessSignalGeneratingFunction; ActuatingElectricalSystem is the
        # electrical counterpart of ActuatingSystem.
        unused_in_fixture = {"MeasuringSystem", "ActuatingElectricalSystem"}

        unexercised = (
            set(node_selectors) - emitted - artefact_labels - unused_in_fixture - MARKER_LABELS
        )
        assert unexercised == set(), f"styled but never emitted: {sorted(unexercised)}"

    def test_every_styled_label_can_appear_as_a_node(self, node_selectors):
        """Each styled label is a model class, so it can carry a node label.

        Enums and value types never become nodes, so styling one would be dead
        weight that the fixture-based check above could not catch.
        """
        from pydexpi.pydexpi_classes.pydexpi_classes import PyDexpiBaseModel

        not_nodes = [
            label
            for label in set(node_selectors) - MARKER_LABELS
            if not issubclass(getattr(pydexpi_classes, label), PyDexpiBaseModel)
        ]
        assert not_nodes == [], f"styled labels that cannot be nodes: {not_nodes}"

    def test_marker_label_rules_are_present(self, node_selectors):
        """Both import-pipeline marker labels are anchored.

        A pipeline that keeps ``_DexpiNode`` (or adds ``DexpiNode``) gives every
        node a universal anchor. pyDEXPI's own labels cannot provide one, because
        ``get_inheritance_from_dexpi_class`` stops before ``PyDexpiBaseModel``.
        """
        missing = sorted(MARKER_LABELS.difference(node_selectors))
        assert missing == [], f"missing marker-label anchors: {missing}"

    @pytest.mark.parametrize("graph_level", GRAPH_LEVELS)
    def test_every_node_has_a_display_name(self, loaded_example_dexpi, graph_level):
        """The caption property the stylesheet relies on is always populated."""
        records = get_neo4j_records(loaded_example_dexpi, graph_level=graph_level)
        blank = [n[":ID"] for n in records.nodes if not str(n.get("displayName", "")).strip()]
        assert blank == [], f"nodes with no displayName at {graph_level}: {blank[:5]}"

    def test_caption_placeholders_resolve_on_real_records(self, loaded_example_dexpi, rules):
        """Every {property} used in a relationship caption is actually emitted.

        A placeholder naming a property the export never sets interpolates to an
        empty string, producing invisible edge labels.
        """
        records = get_neo4j_records(loaded_example_dexpi, graph_level="conceptual")
        by_type: dict[str, list[dict]] = {}
        for edge in records.relationships:
            by_type.setdefault(edge[":TYPE"], []).append(edge)

        for selector, props in rules:
            if not selector.startswith("relationship."):
                continue
            rel_type = selector.split(".", 1)[1]
            placeholders = re.findall(r"\{([^{}]+)\}", props.get("caption", ""))
            for edge in by_type.get(rel_type, []):
                for name in placeholders:
                    assert str(edge.get(name, "")).strip(), (
                        f"{selector} caption references {name!r}, "
                        f"which is empty on a real {rel_type} edge"
                    )


class TestSupportedProperties:
    """Tests that only properties Neo4j Browser actually reads are used."""

    def test_node_rules_use_supported_properties_only(self, rules):
        """Node rules declare nothing Browser would silently ignore."""
        unknown = sorted(
            {
                key
                for selector, props in rules
                if selector.startswith("node")
                for key in props
                if key not in SUPPORTED_NODE_PROPERTIES
            }
        )
        assert unknown == [], f"unsupported node properties: {unknown}"

    def test_relationship_rules_use_supported_properties_only(self, rules):
        """Relationship rules declare nothing Browser would silently ignore."""
        unknown = sorted(
            {
                key
                for selector, props in rules
                if selector.startswith("relationship")
                for key in props
                if key not in SUPPORTED_RELATIONSHIP_PROPERTIES
            }
        )
        assert unknown == [], f"unsupported relationship properties: {unknown}"

    def test_no_dashed_or_dotted_line_styling(self, stylesheet_text, rules):
        """No dashed/dotted line styling is attempted.

        GRASS exposes only caption, colour and width for relationships. Neither
        the renderer nor the Browser style editor supports a line style, so
        measurement and actuation edges must be separated by colour and width.
        """
        declared = sorted(
            {key for _, props in rules for key in props if key in UNSUPPORTED_PROPERTIES}
        )
        assert declared == [], f"unsupported line-style properties: {declared}"
        head = stylesheet_text[: stylesheet_text.rfind("}") + 1]
        for token in UNSUPPORTED_PROPERTIES:
            assert token not in head, f"{token!r} appears among the rules"


class TestVisualGrammar:
    """Tests the semantic colour and size hierarchy."""

    def test_semantic_category_rules_exist(self, node_selectors):
        """Every broad semantic category has its own rule."""
        missing = sorted(SEMANTIC_CATEGORY_LABELS.difference(node_selectors))
        assert missing == [], f"missing semantic category rules: {missing}"

    def test_fallback_rules_precede_semantic_rules(self, rules):
        """Generic inheritance labels are styled before any semantic category.

        Rules are merged in file order and the last match wins per property, so
        a fallback rule placed after a semantic one would repaint equipment and
        piping back to neutral grey.
        """
        selectors = [selector for selector, _ in rules]
        last_fallback = max(
            selectors.index(f"node.{label}")
            for label in FALLBACK_LABELS
            if f"node.{label}" in selectors
        )
        first_semantic = min(
            selectors.index(f"node.{label}")
            for label in SEMANTIC_CATEGORY_LABELS
            if f"node.{label}" in selectors
        )
        assert last_fallback < first_semantic, (
            "fallback labels must be styled before semantic categories, "
            f"but {selectors[last_fallback]} comes after {selectors[first_semantic]}"
        )

    def test_fallback_labels_are_neutral(self, rules):
        """Inheritance labels stay grey, so they never imply a category.

        A neutral fill also degrades gracefully: if a Browser version resolves a
        multi-labelled node to one of these instead of its semantic category, the
        node looks unclassified rather than misclassified.
        """
        by_selector = dict(rules)
        for label in FALLBACK_LABELS:
            props = by_selector.get(f"node.{label}")
            if props is None:
                continue
            fill = props["color"].lstrip("#")
            red, green, blue = (int(fill[i : i + 2], 16) for i in (0, 2, 4))
            assert max(red, green, blue) - min(red, green, blue) <= 16, (
                f"node.{label} fill {props['color']} is not neutral"
            )

    def test_equipment_is_the_largest_category(self, rules):
        """Process equipment is visually dominant, as on a P&ID."""
        by_selector = dict(rules)
        equipment = int(by_selector["node.ProcessEquipment"]["diameter"].rstrip("px"))
        for label in ("PipingComponent", "PipeFitting", "Nozzle", "PipingNode"):
            other = int(by_selector[f"node.{label}"]["diameter"].rstrip("px"))
            assert equipment > other, f"ProcessEquipment must exceed {label}"

    def test_node_size_hierarchy(self, rules):
        """Node sizes follow equipment > piping > components > connectors."""
        by_selector = dict(rules)

        def size(label: str) -> int:
            return int(by_selector[f"node.{label}"]["diameter"].rstrip("px"))

        assert size("ProcessEquipment") > size("PipingNetworkSystem")
        assert size("PipingNetworkSystem") > size("PipingNetworkSegment")
        assert size("PipingNetworkSegment") >= size("PipingComponent")
        assert size("PipingComponent") > size("PipeFitting")
        assert size("PipeFitting") > size("Nozzle") > size("PipingNode")

    def test_piping_relationships_outrank_structural_ones(self, rules):
        """Pipes are the strongest edges; composition and reference recede."""
        by_selector = dict(rules)

        def width(selector: str) -> int:
            return int(by_selector[selector]["shaft-width"].rstrip("px"))

        pipe = width("relationship.Pipe")
        direct = width("relationship.DirectPipingConnection")
        for structural in ("relationship.composition", "relationship.reference"):
            assert pipe > width(structural), f"Pipe must outrank {structural}"
            assert direct > width(structural), f"DirectPipingConnection must outrank {structural}"

    def test_measurement_and_actuation_use_different_hues(self, rules):
        """Measurement and actuation are separable by colour family.

        With no dashed or dotted option available, hue and width are the only
        channels that can distinguish a signal path from a control path.
        """
        by_selector = dict(rules)
        measurement = [
            by_selector["relationship.MeasuringLineFunction"]["color"],
            by_selector["relationship.SignalConveyingFunction"]["color"],
        ]
        actuation = [by_selector["relationship.OperatedValveReference"]["color"]]
        for warm in measurement:
            for control in actuation:
                assert hue_gap(warm, control) > 60, (
                    f"{warm} and {control} are too close in hue to tell apart"
                )

    def test_safety_uses_an_accent_border_not_an_alarm_fill(self, rules):
        """Safety items are flagged by border, keeping the graph calm.

        A plant with many relief devices should not read as one big alarm, so
        the fill stays pale and only the border carries the warm accent.
        """
        props = dict(rules)["node.SafetyValveOrFitting"]
        assert luminance(props["color"]) > luminance(props["border-color"]) * 3, (
            "safety fill should stay far lighter than its accent border"
        )
        assert hue_gap(props["border-color"], "#D9532B") < 25


class TestReadabilityAgainstCanvas:
    """Tests that engineering nodes stay visible on a pale canvas.

    Neo4j Query renders on a white-to-light-grey canvas that GRASS cannot
    control, so the stylesheet has to supply the separation itself.
    """

    def _engineering_rules(self, rules):
        for selector, props in rules:
            if not selector.startswith("node."):
                continue
            label = selector.split(".", 1)[1]
            if label in SUBORDINATE_LABELS:
                continue
            yield selector, props

    def test_engineering_fills_are_darker_than_the_canvas(self, rules):
        """Category fills are visibly darker than a pale canvas.

        Near-white fills made pipe tees and blind flanges read as empty space.
        Subordinate helper and inheritance rules are exempt: fading out is
        exactly what they are for.
        """
        too_light = [
            (selector, props["color"])
            for selector, props in self._engineering_rules(rules)
            if luminance(props["color"]) >= CANVAS_FILL_CEILING
        ]
        assert too_light == [], f"fills that vanish against the canvas: {too_light}"

    def test_engineering_borders_contrast_with_their_fill(self, rules):
        """Every category border is clearly darker than its own fill."""
        weak = [
            (selector, round(contrast(props["color"], props["border-color"]), 2))
            for selector, props in self._engineering_rules(rules)
            if contrast(props["color"], props["border-color"]) < 2.5
        ]
        assert weak == [], f"borders too close to their fill: {weak}"

    def test_small_nodes_carry_strong_borders(self, rules):
        """Small nodes lean on their outline, having little fill area.

        Below roughly 32 px the fill is barely visible, so the border does the
        work of making the node register at all.
        """
        thin = [
            (selector, props["diameter"], props.get("border-width"))
            for selector, props in self._engineering_rules(rules)
            if int(props["diameter"].rstrip("px")) <= 32
            and int(props.get("border-width", "0px").rstrip("px")) < 2
        ]
        assert thin == [], f"small nodes with thin borders: {thin}"

    def test_equipment_leaves_room_for_edge_captions(self, rules):
        """Equipment stays dominant without starving relationship captions.

        Browser computes a caption's budget as the centre distance minus both
        node radii, so an oversized equipment node silently deletes the labels
        on the pipes attached to it.
        """
        diameter = int(dict(rules)["node.ProcessEquipment"]["diameter"].rstrip("px"))
        assert 60 <= diameter <= 70, f"equipment diameter {diameter}px outside 60-70px"


class TestCoordinates:
    """Tests that the stylesheet makes no claim about node positioning."""

    def test_stylesheet_does_not_reference_coordinates(self, rules):
        """No rule uses x or y; GRASS has no positional properties at all."""
        for selector, props in rules:
            assert "x" not in props, f"{selector} declares an x property"
            assert "y" not in props, f"{selector} declares a y property"
            placeholders = re.findall(r"\{([^{}]+)\}", props.get("caption", ""))
            assert "x" not in placeholders and "y" not in placeholders

    def test_nodes_without_coordinates_still_caption(self, loaded_example_dexpi):
        """Nodes lacking x/y are unaffected, since no rule depends on them."""
        records = get_neo4j_records(
            loaded_example_dexpi, graph_level="conceptual", embed_shape_usage=True
        )
        without = [n for n in records.nodes if str(n.get("x", "")).strip() == ""]
        assert without, "expected some nodes without coordinates in the reference model"
        assert all(str(n.get("displayName", "")).strip() for n in without)


class TestDocumentation:
    """Tests that the docs reference the packaged file correctly."""

    def test_docs_page_exists(self):
        """The Neo4j export documentation page is present."""
        assert (REPO_ROOT / "docs" / "mkdocs" / "neo4j_export.md").exists()

    def test_docs_page_is_in_nav(self):
        """The page is reachable from the MkDocs navigation."""
        assert "neo4j_export.md" in (REPO_ROOT / "mkdocs.yml").read_text(encoding="utf-8")

    def test_docs_reference_the_packaged_filename(self):
        """The docs name the actual packaged file and resource package."""
        page = (REPO_ROOT / "docs" / "mkdocs" / "neo4j_export.md").read_text(encoding="utf-8")
        assert STYLESHEET_NAME in page
        assert RESOURCE_PACKAGE in page

    def test_exporter_docstring_uses_single_quoted_caption(self):
        """The module docstring must not repeat the broken double-quote form."""
        import ast

        source = (REPO_ROOT / "pydexpi" / "exports" / "neo4j_export.py").read_text(encoding="utf-8")
        docstring = ast.get_docstring(ast.parse(source)) or ""
        assert 'caption: "' not in docstring
        assert "caption: '{displayName}'" in docstring


class TestPackaging:
    """Tests that the stylesheet is included in a built wheel."""

    def test_included_in_wheel(self, tmp_path):
        """A built wheel contains the stylesheet.

        Skipped unless both ``build`` and ``hatchling`` are importable, so the
        default test run needs no extra dependency and no network access.
        """
        pytest.importorskip("build", reason="build not installed")
        pytest.importorskip("hatchling", reason="hatchling not installed")

        import zipfile

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "build",
                "--wheel",
                "--no-isolation",
                "--outdir",
                str(tmp_path),
                # Explicit project root: `build` resolves the source directory from the
                # working directory otherwise, so this fails when pytest is invoked from
                # anywhere but the repository root.
                str(REPO_ROOT),
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=300,
        )
        assert result.returncode == 0, f"wheel build failed: {result.stderr}"

        wheels = list(tmp_path.glob("*.whl"))
        assert wheels, "no wheel produced"
        with zipfile.ZipFile(wheels[0]) as archive:
            members = archive.namelist()
        expected = f"pydexpi/exports/resources/{STYLESHEET_NAME}"
        assert expected in members, f"{expected} missing from wheel"
