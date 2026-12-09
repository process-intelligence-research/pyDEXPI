"""The Git projection: stable, reviewable text of a model.

Two directions of stability are pinned here:

- **equal states give equal text** -- the same file loaded twice, lists whose order means
  nothing shuffled, a JSON round trip, and in general any pair ``id_diff(track_order=True)``
  calls equal;
- **small changes give small diffs** -- a rename, a property edit, an addition touch the lines
  of what changed and nothing else.

Golden files pin the format itself; set ``PYDEXPI_UPDATE_GOLDEN=1`` to rewrite them after a
deliberate format change (and bump ``PROJECTION_FORMAT_VERSION`` if readers must know).
"""

from __future__ import annotations

import copy
import difflib
import os
import re
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from pydexpi.diff import id_diff
from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.public import load_json_file, load_xml_file
from pydexpi.pydexpi_classes.pydexpi_classes import (
    MultiLanguageString,
    Nozzle,
    PhysicalQuantity,
    PhysicalQuantityVector,
    PipingNetworkSegment,
    PressureAbsoluteUnit,
    PressureGaugeUnit,
    RatioUnit,
    SingleLanguageString,
    Tank,
)
from pydexpi.toolkits.base_model_utils import get_data_attributes, is_generated_id
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.versioning import PROJECTION_FORMAT_VERSION, diff_projections, model_to_projection
from pydexpi.versioning.projection import _project, _render
from tests.conftest import DATA_DIR
from tests.fixtures import load_fixture

GOLDEN = Path(__file__).parent / "golden"


def _load(path):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return load_xml_file(path)


def changed_lines(before: str, after: str) -> list[str]:
    """The ``+`` and ``-`` lines of a unified diff, headers excluded."""
    return [
        line
        for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0)
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    ]


def headers(text: str) -> set[str]:
    """The block header lines: unindented, not a comment, not a section."""
    return {line for line in text.splitlines() if line and line[0].isalpha()}


def _body(text: str) -> str:
    """The projection without its connectivity section."""
    return text.partition("\n## connectivity")[0]


def _connectivity(text: str) -> str:
    return text.partition("\n## connectivity")[2]


def _corpus(training_test_cases_dir):
    return sorted(training_test_cases_dir.glob("*.xml"))


# ---------------------------------------------------------------------------
# Format
# ---------------------------------------------------------------------------


def test_the_first_line_names_the_format(loaded_example_dexpi):
    text = model_to_projection(loaded_example_dexpi)
    assert text.splitlines()[0] == f"# pydexpi-projection {PROJECTION_FORMAT_VERSION}"
    assert text.endswith("\n") and "\r" not in text


@pytest.mark.parametrize("name", ["P01V01-VER.EX01", "E03V01-VER.EX01"])
def test_golden(training_test_cases_dir, name):
    text = model_to_projection(_load(training_test_cases_dir / f"{name}.xml"))
    golden = GOLDEN / f"{name}.projection.txt"
    if os.environ.get("PYDEXPI_UPDATE_GOLDEN") == "1":
        golden.parent.mkdir(exist_ok=True)
        golden.write_text(text, encoding="utf-8", newline="\n")
    assert text == golden.read_text(encoding="utf-8").replace("\r\n", "\n")


def test_piping_connectivity_is_visible(training_test_cases_dir):
    """A pipe's ends are written as references to the objects it connects."""
    text = model_to_projection(_load(training_test_cases_dir / "P01V01-VER.EX01.xml"))
    pipe = text[text.index("\nPipe@") :].split("\n\n")[0]
    assert "sourceItem -> Nozzle@" in pipe
    assert "targetItem -> Nozzle@" in pipe


def test_values_are_escaped_onto_one_line(pair):
    _, new = pair
    tank = Tank(id="tank-odd", tagName='T "1"\nsecond line', equipmentDescription=None)
    new.conceptualModel.taggedPlantItems.append(tank)
    lines = model_to_projection(new, id_policy="all").splitlines()
    assert '  tagName = "T \\"1\\"\\nsecond line"' in lines


def test_a_multiline_tag_header_stays_on_one_line_and_keeps_its_object(pair):
    """A tag with a newline is escaped onto one physical line, so the block header keeps its
    attributes and an edit beneath it is still reported."""
    old, new = pair
    tank = Tank(id="tank-multiline", tagName="T-42\nB2")
    old.conceptualModel.taggedPlantItems.append(tank)
    new.conceptualModel.taggedPlantItems.append(copy.deepcopy(tank))

    text = model_to_projection(new, id_policy="all")
    header = next(line for line in text.splitlines() if line.startswith("Tank@"))
    assert "T-42\\nB2" in header  # the newline is escaped, so the header is one physical line

    # An attribute edit beneath the multiline tag is not hidden.
    new.conceptualModel.taggedPlantItems[-1].tagNameSuffix = "X"
    result = diff_projections(
        model_to_projection(old, id_policy="all"),
        model_to_projection(new, id_policy="all"),
    )
    assert result.has_changes
    assert len(result.modified) == 1
    assert [c.name for c in result.modified[0].changes] == ["tagNameSuffix"]


def test_graphics_can_be_left_out(loaded_example_dexpi):
    with_graphics = model_to_projection(loaded_example_dexpi)
    without = model_to_projection(loaded_example_dexpi, include_graphics=False)
    assert "## diagram" in with_graphics
    assert "## diagram" not in without
    assert len(without) < len(with_graphics) / 2


@pytest.fixture()
def pair(loaded_example_dexpi):
    return loaded_example_dexpi, copy.deepcopy(loaded_example_dexpi)


# ---------------------------------------------------------------------------
# Equal states, equal text
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("index", range(35))
def test_loading_the_same_file_twice_gives_the_same_text(training_test_cases_dir, index):
    """Reloading re-mints every make_id id; the default "source" policy does not see it."""
    files = _corpus(training_test_cases_dir)
    if index >= len(files):
        pytest.skip("fewer files than slots")
    first, second = _load(files[index]), _load(files[index])
    assert model_to_projection(first) == model_to_projection(second)


def test_order_that_means_nothing_does_not_show(pair):
    old, new = pair
    new.conceptualModel.taggedPlantItems.reverse()
    new.conceptualModel.pipingNetworkSystems.reverse()
    assert not id_diff(old, new, track_order=True).has_changes
    assert model_to_projection(old) == model_to_projection(new)


def test_order_that_means_something_does(pair):
    old, new = pair
    groups = new.diagram.groups
    groups.insert(0, groups.pop())
    assert model_to_projection(old) != model_to_projection(new)


class TestValuesRenderAsFineAsEquality:
    """Format 2: a unit class-qualified, a vector's values in order."""

    @staticmethod
    def _chamber(model):
        return next(
            obj
            for obj in get_all_instances_in_model(model)
            if isinstance(getattr(obj, "upperLimitDesignPressure", None), PhysicalQuantity)
        )

    def test_gauge_to_absolute_changes_the_line(self, pair):
        old, new = pair
        chamber = self._chamber(new)
        pressure = chamber.upperLimitDesignPressure
        assert pressure.unit is PressureGaugeUnit.BAR
        chamber.upperLimitDesignPressure = PhysicalQuantity(
            value=pressure.value, unit=PressureAbsoluteUnit.BAR
        )
        assert id_diff(old, new).has_changes
        [removed, added] = changed_lines(model_to_projection(old), model_to_projection(new))
        assert removed.endswith(
            f"upperLimitDesignPressure = {pressure.value!r} PressureGaugeUnit.Bar"
        )
        assert added.endswith(
            f"upperLimitDesignPressure = {pressure.value!r} PressureAbsoluteUnit.Bar"
        )

    def test_a_vector_keeps_its_order_and_a_language_list_does_not(self):
        vector = PhysicalQuantityVector(values=[0.3, 0.7], unit=RatioUnit.FRACTION)
        swapped = PhysicalQuantityVector(values=[0.7, 0.3], unit=RatioUnit.FRACTION)
        assert (
            _render(vector) == "PhysicalQuantityVector(unit=RatioUnit.Fraction, values=[0.3, 0.7])"
        )
        assert _render(vector) != _render(swapped)

        english, german = (
            SingleLanguageString(language="en", value="Pump"),
            SingleLanguageString(language="de", value="Pumpe"),
        )
        assert _render(MultiLanguageString(singleLanguageStrings=[english, german])) == _render(
            MultiLanguageString(singleLanguageStrings=[german, english])
        )


def test_a_json_round_trip_gives_the_same_text(loaded_example_dexpi):
    serializer = JsonSerializer()
    again = serializer.dict_to_model(serializer.model_to_dict(loaded_example_dexpi))
    for policy in ("source", "all"):
        assert model_to_projection(loaded_example_dexpi, id_policy=policy) == (
            model_to_projection(again, id_policy=policy)
        )


def test_the_same_text_in_every_process():
    """Tokens are SHA-256 based; nothing depends on PYTHONHASHSEED."""
    script = (
        "import sys, warnings; warnings.simplefilter('ignore')\n"
        "from pydexpi.loaders.public import load_json_file\n"
        "from pydexpi.versioning import model_to_projection\n"
        "sys.stdout.write(model_to_projection(load_json_file(sys.argv[1])))\n"
    )
    outputs = {
        subprocess.run(
            [sys.executable, "-c", script, str(DATA_DIR / "reference_pid.json")],
            capture_output=True,
            check=True,
            env={**os.environ, "PYTHONHASHSEED": seed},
        ).stdout
        for seed in ("0", "7")
    }
    assert len(outputs) == 1


# ---------------------------------------------------------------------------
# Small changes, small diffs
# ---------------------------------------------------------------------------


class TestSmallDiffs:
    def test_a_property_edit_is_one_modified_object(self, pair):
        old, new = pair
        item = next(i for i in new.conceptualModel.taggedPlantItems if i.tagName)
        item.tagNameSuffix = f"{item.tagNameSuffix or ''}X"
        result = diff_projections(model_to_projection(old), model_to_projection(new))
        assert not result.added and not result.removed
        assert not result.connectivity_added and not result.connectivity_removed
        assert len(result.modified) == 1, result
        assert [change.name for change in result.modified[0].changes] == ["tagNameSuffix"]

    def test_a_property_edit_changes_one_line(self, pair):
        old, new = pair
        item = next(i for i in new.conceptualModel.taggedPlantItems if i.tagName)
        item.tagNameSuffix = f"{item.tagNameSuffix or ''}X"
        lines = changed_lines(model_to_projection(old), model_to_projection(new))
        assert 1 <= len(lines) <= 2, lines
        assert all("tagNameSuffix" in line for line in lines), lines

    def test_a_rename_rewrites_the_caption_not_the_identity(self, pair):
        """A tag is display text: the token stays, so references to the object do not change."""
        old, new = pair
        item = next(i for i in new.conceptualModel.taggedPlantItems if i.tagName)
        before, previous = model_to_projection(old, connectivity_key="tag"), item.tagName
        item.tagName = "RENAMED"
        after = model_to_projection(new, connectivity_key="tag")
        lines = changed_lines(_body(before), _body(after))
        assert len(lines) == 4, lines  # the header caption and the tagName line, - and +
        assert all(previous in line or "RENAMED" in line for line in lines)
        assert changed_lines(_connectivity(before), _connectivity(after))

    def test_a_rewired_segment_changes_its_connectivity_line(self, pair):
        old, new = pair
        segment = next(
            obj
            for obj in get_all_instances_in_model(new)
            if isinstance(obj, PipingNetworkSegment) and isinstance(obj.targetItem, Nozzle)
        )
        segment.targetItem = next(
            obj
            for obj in get_all_instances_in_model(new)
            if isinstance(obj, Nozzle) and obj is not segment.targetItem
        )
        lines = changed_lines(
            _connectivity(model_to_projection(old)), _connectivity(model_to_projection(new))
        )
        assert len(lines) == 2, lines

    def test_under_token_keys_a_rename_does_not_touch_connections(self, pair):
        old, new = pair
        item = next(i for i in new.conceptualModel.taggedPlantItems if i.tagName)
        item.tagName = "RENAMED"
        result = diff_projections(
            model_to_projection(old, connectivity_key="token"),
            model_to_projection(new, connectivity_key="token"),
        )
        assert not result.connectivity_added and not result.connectivity_removed
        assert not any(m.connections_added or m.connections_removed for m in result.modified)

    def test_under_token_keys_a_rewired_segment_is_shown_under_its_object(self, pair):
        old, new = pair
        segment = next(
            obj
            for obj in get_all_instances_in_model(new)
            if isinstance(obj, PipingNetworkSegment) and isinstance(obj.targetItem, Nozzle)
        )
        segment.targetItem = next(
            obj
            for obj in get_all_instances_in_model(new)
            if isinstance(obj, Nozzle) and obj is not segment.targetItem
        )
        result = diff_projections(
            model_to_projection(old, connectivity_key="token", connection_names=True),
            model_to_projection(new, connectivity_key="token", connection_names=True),
        )
        assert not result.connectivity_added and not result.connectivity_removed
        (entry,) = [m for m in result.modified if m.connections_added]
        assert len(entry.connections_removed) == len(entry.connections_added) == 1
        target = entry.connections_added[0].rsplit(" -> ", 1)[1]
        assert "." in target and not re.fullmatch(r"[0-9a-f]{12}", target), target

    def test_adding_equipment_rewrites_nothing_else(self):
        """A tank, its drawing and its label added. Everything is new lines, apart from the
        lists that now name the new objects.

        The change is the saved document ``reference_pid_new_tank``, a tank added to
        ``data/reference_pid.json``; both are JSON, so the two share every id (an XML load would
        mint new ones for the objects the reference P&ID gives none)."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            before = model_to_projection(load_json_file(DATA_DIR / "reference_pid.json"))
        after = model_to_projection(load_fixture("reference_pid_new_tank"))
        lines = changed_lines(before, after)
        removed = [line for line in lines if line.startswith("-")]
        assert all(" = [" in line or "lastModificationDate" in line for line in removed), removed
        assert headers(before) <= headers(after)

    def test_inserting_an_untagged_sibling_renames_no_other(self, training_test_cases_dir):
        """Objects without a trusted id are told apart by what they hold, not by position."""
        model = _load(training_test_cases_dir / "C01V04-VER.EX01.xml")
        holder, attribute = _largest_untrusted_group(model)
        before = model_to_projection(model)
        members = getattr(holder, attribute)
        fresh = _distinct_copy(members[-1])
        members.insert(0, fresh)
        assert headers(before) <= headers(model_to_projection(model))

    def test_duplicate_tags_stay_distinct(self, pair):
        _, new = pair
        new.conceptualModel.taggedPlantItems += [Tank(tagName="DUP"), Tank(tagName="DUP")]
        text = model_to_projection(new)
        assert len([line for line in text.splitlines() if line.endswith("  DUP")]) == 2

    def test_a_graphics_edit_stays_in_the_drawing(self, pair):
        old, new = pair
        new.diagram.groups.pop()
        before, after = model_to_projection(old), model_to_projection(new)
        conceptual = lambda text: text.split("\n## diagram")[0]  # noqa: E731
        assert conceptual(before) == conceptual(after)
        assert before != after


# ---------------------------------------------------------------------------
# The identity strategy, and why it is the default
# ---------------------------------------------------------------------------


def _largest_untrusted_group(model):
    best, found = 0, None
    for obj in get_all_instances_in_model(model):
        for attribute, value in obj.__dict__.items():
            if isinstance(value, list) and value and all(hasattr(v, "id") for v in value):
                same = [v for v in value if is_generated_id(v.id) and type(v) is type(value[-1])]
                if len(same) > best:
                    best, found = len(same), (obj, attribute)
    assert found is not None and best >= 2
    return found


def _distinct_copy(member):
    from pydexpi.toolkits.model_toolkit import reassign_ids_in_model

    fresh = member.model_copy(deep=True)
    reassign_ids_in_model(fresh)
    for attribute, value in get_data_attributes(fresh).items():
        if type(value) is str:
            setattr(fresh, attribute, value + " (new)")
            break
    return fresh


def test_anchored_keys_churn_less_than_positional_ones(training_test_cases_dir):
    """The measurement ADR 0002 records, as a regression guard.

    Prepending an object to the largest group of untrusted same-class siblings renumbers every
    one of them under positional keys; anchored keys leave them alone.
    """
    model = _load(training_test_cases_dir / "C01V04-VER.EX01.xml")
    edited = copy.deepcopy(model)
    holder, attribute = _largest_untrusted_group(edited)
    getattr(holder, attribute).insert(0, _distinct_copy(getattr(holder, attribute)[-1]))

    churn = {
        strategy: len(
            changed_lines(
                _project(model, "source", True, strategy),
                _project(edited, "source", True, strategy),
            )
        )
        for strategy in ("anchored", "positional")
    }
    assert churn["anchored"] * 3 < churn["positional"], churn


def test_editing_an_untrusted_container_renames_none_of_its_contents(training_test_cases_dir):
    """An untrusted object's own content is in its key -- its descendants' keys are not.

    Keying descendants on their parent's token cascaded one property edit into every block below
    it (4032 changed lines for three edits across the corpus, ADR 0002).
    """
    model = _load(training_test_cases_dir / "C01V04-VER.EX01.xml")
    container = next(
        obj
        for obj in get_all_instances_in_model(model)
        if obj is not model
        and is_generated_id(obj.id)
        and len(get_all_instances_in_model(obj)) > 5
        and any(type(value) is str for value in get_data_attributes(obj).values())
    )
    descendants = {o.id for o in get_all_instances_in_model(container)} - {container.id}
    before = model_to_projection(model)
    name = next(n for n, v in get_data_attributes(container).items() if type(v) is str)
    setattr(container, name, getattr(container, name) + " (rev)")
    after = model_to_projection(model)

    renamed = headers(before) ^ headers(after)
    assert len(renamed) <= 2, renamed  # the container's own header, old and new
    assert len(changed_lines(before, after)) < 12
    assert descendants


def test_a_rename_changes_an_untrusted_token_but_never_a_trusted_one():
    """What the docs claim, pinned: a trusted object's token is its id alone; an untrusted one's
    includes its tag, so renaming it gives it a new token.

    The tank is the one added in the saved document ``reference_pid_new_tank``, tagged T-OLD
    here before the rename."""
    model = load_fixture("reference_pid_new_tank")
    tank = next(i for i in model.conceptualModel.taggedPlantItems if i.tagName == "T-NEW")
    tank.tagName = "T-OLD"
    assert is_generated_id(tank.id), "a tank created in code has a make_id-shaped id"

    def header_of(text, tag):
        return next(line.split()[0] for line in text.splitlines() if line.endswith(f"  {tag}"))

    for policy, token_changes in (("source", True), ("all", False)):
        before = header_of(model_to_projection(model, id_policy=policy), "T-OLD")
        renamed = copy.deepcopy(model)
        next(
            i for i in renamed.conceptualModel.taggedPlantItems if i.id == tank.id
        ).tagName = "T-NEW"
        after = header_of(model_to_projection(renamed, id_policy=policy), "T-NEW")
        assert (before != after) is token_changes, policy
