"""The YAML notation (``pydexpi.loaders.yaml_notation``): round trips, ids, and strict reading."""

import difflib
import re
from pathlib import Path

import pytest
from lxml import etree

pytest.importorskip("yaml", reason="the YAML notation requires the 'yaml' extra")

from pydexpi.diff import id_diff
from pydexpi.hashing import model_digest
from pydexpi.loaders import yaml_notation
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.loaders.yaml_notation import (
    YamlModel,
    YamlNotationError,
    drawing_path,
    dump_yaml,
    load_xml_for_yaml,
    load_yaml,
    load_yaml_file,
    mint_ids,
    reattach_ids,
    relabel,
    relabel_file,
    save_yaml,
)
from pydexpi.profiles import ProfileInformationError
from pydexpi.pydexpi_classes import PyDexpiBaseModel
from pydexpi.pydexpi_classes.pydexpi_classes import (
    BallValve,
    InstrumentationLoopFunction,
    Pipe,
    PipingNode,
    Text,
)
from pydexpi.toolkits import base_model_utils as bmu
from pydexpi.toolkits.label_toolkit import LabelStatus
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from tests.test_profiles.helpers import example_model, example_registry

DATA = Path(__file__).resolve().parents[2] / "data"

#: DEXPI XML: the reference P&ID as DEXPI 2.0 and as the 2.0.1 release's native document, which
#: give no id to 1,314 of their 1,612 objects, and a 2.0.1 process model.
DEXPI_XML = [
    DATA / "reference_pid.xml",
    DATA / "dexpi_2_0_1" / "reference_pid.xml",
    DATA / "dexpi_2_0_1" / "synthetic_process.xml",
]

#: A Proteus file of the DEXPI TrainingTestCases, which gives no id to 83 % of its objects.
PROTEUS_XML = DATA / "dexpi_training_test_cases" / "C01V04-VER.EX01.xml"

#: The DEXPI XML schema's id production (``id-pattern`` in ``data/DEXPI_XML_Schema.xsd``).
SCHEMA_ID = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")


def objects_of(model: PyDexpiBaseModel) -> list[PyDexpiBaseModel]:
    """Every object of the model's composition tree, the model first."""
    found, stack = [], [model]
    while stack:
        dexpi_object = stack.pop()
        found.append(dexpi_object)
        for value in bmu.get_composition_attributes(dexpi_object).values():
            stack.extend(
                item
                for item in (value if isinstance(value, list) else [value])
                if isinstance(item, PyDexpiBaseModel)
            )
    return found


def to_xml(loaded) -> str:
    """The DEXPI XML of a model read from YAML, with the name and uri it keeps."""
    return DexpiXmlSerializer(export_metadata=loaded.metadata).export_to_string(loaded.model)


@pytest.fixture(scope="module")
def reference():
    """The 2.0.1 reference P&ID, read for the YAML notation, and its two texts."""
    loaded = load_xml_for_yaml((DATA / "dexpi_2_0_1" / "reference_pid.xml").read_bytes())
    return loaded, dump_yaml(loaded.model, loaded.metadata)


class TestRoundTrip:
    @pytest.mark.parametrize("path", DEXPI_XML, ids=lambda path: path.parent.name + "/" + path.name)
    def test_xml_yaml_xml_yaml_is_identical(self, path: Path):
        first = load_xml_for_yaml(path.read_bytes())
        written = dump_yaml(first.model, first.metadata)
        xml = to_xml(load_yaml(written.model, written.drawing))
        second = load_xml_for_yaml(xml.encode("utf-8"))
        assert dump_yaml(second.model, second.metadata) == written

    @pytest.mark.parametrize("path", [*DEXPI_XML, PROTEUS_XML], ids=lambda path: path.name)
    def test_yaml_model_yaml_is_identical_and_the_model_the_same(self, path: Path):
        first = load_xml_for_yaml(path.read_bytes())
        written = dump_yaml(first.model, first.metadata)
        read = load_yaml(written.model, written.drawing)
        assert dump_yaml(read.model, read.metadata) == written
        assert model_digest(read.model) == model_digest(first.model)

    def test_the_same_document_gives_the_same_text(self):
        """Every id pyDEXPI makes up for the Proteus file is minted the same way twice."""
        texts = [dump_yaml(load_xml_for_yaml(PROTEUS_XML.read_bytes()).model) for _ in range(2)]
        assert texts[0] == texts[1]

    def test_the_files_on_disk(self, reference, tmp_path: Path):
        loaded, written = reference
        model_file, drawing_file = save_yaml(loaded.model, tmp_path / "P-1.dexpi.yaml")
        assert (model_file.name, drawing_file.name) == ("P-1.dexpi.yaml", "P-1.drawing.dexpi.yaml")
        assert drawing_path(model_file) == drawing_file
        assert model_file.read_bytes() == written.model.encode("utf-8").replace(
            b"modelName: example\nmodelUri: http://www.example.org\n", b""
        )
        read = load_yaml_file(model_file)
        assert not id_diff(loaded.model, read.model).has_changes


class TestIds:
    def test_no_generated_id_is_left(self, reference):
        loaded, written = reference
        ids = [dexpi_object.id for dexpi_object in objects_of(loaded.model)]
        assert not [i for i in ids if bmu.is_generated_id(i)]
        assert len(ids) == len(set(ids)) == 1612
        assert all(SCHEMA_ID.match(i) for i in ids)
        assert "id_" not in written.model + written.drawing

    def test_loading_the_yaml_twice_gives_the_same_ids(self):
        loaded = load_xml_for_yaml(PROTEUS_XML.read_bytes())
        written = dump_yaml(loaded.model)
        first, second = (load_yaml(written.model, written.drawing).model for _ in range(2))
        first_ids = [dexpi_object.id for dexpi_object in objects_of(first)]
        assert first_ids == [dexpi_object.id for dexpi_object in objects_of(second)]
        assert first_ids == [dexpi_object.id for dexpi_object in objects_of(loaded.model)]
        assert not id_diff(first, second).has_changes

    def test_an_id_is_derived_from_its_nearest_kept_ancestor(self, reference):
        loaded, _ = reference
        system = loaded.model.conceptualModel.actuatingSystems[0]
        assert system.id == "ActuatingSystem1"
        assert system.operatedValveReference.id == "ActuatingSystem1_OperatedValveReference1"
        assert loaded.model.diagram.id == "Diagram1"

    def test_an_id_the_document_gives_is_kept_whatever_its_shape(self):
        xml = (DATA / "dexpi_2_0_1" / "reference_pid.xml").read_text(encoding="utf-8")
        generated_shape = "id_" + "0" * 32
        assert xml.count('"ActuatingSystem1"') == 1
        model = load_xml_for_yaml(
            xml.replace('"ActuatingSystem1"', f'"{generated_shape}"').encode("utf-8")
        ).model
        assert model.conceptualModel.actuatingSystems[0].id == generated_shape

    def test_minting_follows_the_references(self, reference):
        """A reference holds the object, so it names the minted id when written."""
        loaded, _ = reference
        referred = {
            target.id
            for dexpi_object in objects_of(loaded.model)
            for value in bmu.get_reference_attributes(dexpi_object).values()
            for target in (value if isinstance(value, list) else [value])
            if target is not None
        }
        assert referred <= {dexpi_object.id for dexpi_object in objects_of(loaded.model)}

    def test_mint_ids_reports_what_it_replaced(self):
        from pydexpi.loaders.public import load_xml_file

        model = load_xml_file(PROTEUS_XML)
        replaced = mint_ids(model)
        assert all(bmu.is_generated_id(old) for old in replaced)
        assert len(set(replaced.values())) == len(replaced) > 0
        assert mint_ids(model) == {}


class TestModelNameAndUri:
    def test_they_are_kept_through_yaml(self):
        xml = (DATA / "dexpi_2_0_1" / "synthetic_process.xml").read_text(encoding="utf-8")
        renamed = re.sub(
            r'<Model name="[^"]*" uri="[^"]*"',
            '<Model name="Feed section" uri="urn:example:feed"',
            xml,
            count=1,
        )
        assert renamed != xml
        loaded = load_xml_for_yaml(renamed.encode("utf-8"))
        written = dump_yaml(loaded.model, loaded.metadata)
        assert "modelName: Feed section\nmodelUri: urn:example:feed\n" in written.model
        back = to_xml(load_yaml(written.model, written.drawing))
        assert '<Model name="Feed section" uri="urn:example:feed">' in back

    def test_proteus_has_none(self):
        assert load_xml_for_yaml(PROTEUS_XML.read_bytes()).metadata is None


class TestSpelling:
    def test_the_compact_forms(self, reference):
        _, written = reference
        text = written.model
        assert "uri:" not in text.replace("modelUri:", "")
        assert "__enum__" not in text and "composition:" not in text
        assert "  class: PlantModel\n" in text
        assert "confidentiality: ConfidentialityClassification.CONFIDENTIALINFORMATION\n" in text
        assert "{value: 6.0, unit: PressureGaugeUnit.BAR}" in text
        assert "approvalDescription: {en: approved, de: genehmigt}" in text
        assert "blockName: {class: Undefined}" in text
        assert "- {id: PipingNode1, class: PipingNode}\n" in text

    def test_the_drawing_is_its_own_file(self, reference):
        loaded, written = reference
        assert "\ndiagram:" not in written.model and "shapeCatalogues" not in written.model
        assert f"drawingOf: {loaded.model.id}\ndiagram:\n" in written.drawing
        alone = load_yaml(written.model).model
        assert alone.diagram is None and alone.shapeCatalogues == []
        assert alone.conceptualModel == loaded.model.conceptualModel

    def test_a_model_without_a_drawing_still_writes_the_drawing_file(self):
        loaded = load_xml_for_yaml((DATA / "dexpi_2_0_1" / "synthetic_process.xml").read_bytes())
        loaded.model.diagram = None
        loaded.model.shapeCatalogues = []
        written = dump_yaml(loaded.model)
        assert written.drawing.endswith(f"drawingOf: {loaded.model.id}\n")


def edit(text: str, old: str, new: str) -> str:
    """*text* with its first *old* replaced, which must be there."""
    assert old in text
    return text.replace(old, new, 1)


def line_of(text: str, fragment: str) -> int:
    """The line *fragment* starts on in *text*, counted from 1."""
    return text[: text.index(fragment)].count("\n") + 1


class TestStrictReading:
    def test_an_unknown_attribute_is_an_error(self, reference):
        _, written = reference
        text = edit(written.model, "  pipingClassCode: 75HB13\n", "  pipingClasCode: 75HB13\n")
        with pytest.raises(YamlNotationError) as raised:
            load_yaml(text, written.drawing, model_source="P-1.dexpi.yaml")
        line = line_of(text, "  pipingClasCode")
        assert str(raised.value).startswith(
            f"P-1.dexpi.yaml:{line}: PipingNetworkSystem has no attribute 'pipingClasCode'. "
            f"Did you mean pipingClassCode"
        )

    def test_an_unknown_attribute_of_a_value_is_an_error(self, reference):
        _, written = reference
        text = edit(written.model, "{value: 6.0, unit:", "{value: 6.0, units:")
        with pytest.raises(YamlNotationError, match="cannot be told"):
            load_yaml(text, written.drawing)

    @pytest.mark.parametrize(
        ("written", "read"),
        [("1101", "1101"), ("0123", "0123"), ("1.50", "1.50"), ("yes", "yes"), ("'1101'", "1101")],
    )
    def test_a_number_in_a_text_attribute_is_its_text(self, reference, written, read):
        _, texts = reference
        text = edit(texts.model, "lineNumber: '47121'", f"lineNumber: {written}")
        system = load_yaml(text, texts.drawing).model.conceptualModel.pipingNetworkSystems[0]
        assert system.lineNumber == read

    def test_an_unknown_class_is_an_error(self, reference):
        _, written = reference
        text = edit(written.model, "class: GlobeValve\n", "class: GlobeValv\n")
        with pytest.raises(YamlNotationError, match=r"'GlobeValv' is no pyDEXPI class\. Did you"):
            load_yaml(text, written.drawing)

    def test_an_object_without_an_id_is_an_error(self, reference):
        _, written = reference
        text = edit(written.model, "{id: PipingNode1, class: PipingNode}", "{class: PipingNode}")
        with pytest.raises(YamlNotationError, match="the PipingNode has no id"):
            load_yaml(text, written.drawing)

    def test_an_id_given_twice_is_an_error(self, reference):
        _, written = reference
        text = edit(written.model, "- id: PipingNetworkSegment2\n", "- id: PipingNetworkSegment1\n")
        with pytest.raises(YamlNotationError, match="'PipingNetworkSegment1' is already the id"):
            load_yaml(text, written.drawing)

    def test_a_key_given_twice_is_an_error(self, reference):
        _, written = reference
        line = "      lineNumber: '47121'\n"
        text = edit(written.model, line, line + line)
        with pytest.raises(YamlNotationError, match="'lineNumber' is given twice"):
            load_yaml(text, written.drawing)

    def test_an_unknown_enumeration_member_is_an_error(self, reference):
        _, written = reference
        text = edit(written.model, "PressureGaugeUnit.BAR}", "PressureGaugeUnit.BARG}")
        with pytest.raises(YamlNotationError, match=r"'PressureGaugeUnit\.BARG' is no value"):
            load_yaml(text, written.drawing)

    def test_a_reference_to_no_object_is_an_error(self, reference):
        _, written = reference
        text = edit(written.model, "sourceNode: PipingNode1\n", "sourceNode: PipingNode0\n")
        with pytest.raises(YamlNotationError, match="Reference 'PipingNode0'"):
            load_yaml(text, written.drawing)
        read = load_yaml(text, written.drawing, strict=False)
        assert any("PipingNode0" in entry.message for entry in read.errors)

    def test_a_drawing_of_another_model_is_an_error(self, reference):
        loaded, written = reference
        drawing = edit(written.drawing, f"drawingOf: {loaded.model.id}", "drawingOf: Other")
        with pytest.raises(YamlNotationError, match="this drawing is of model 'Other'"):
            load_yaml(written.model, drawing)

    @pytest.mark.parametrize(
        ("old", "new", "message"),
        [
            ("pydexpiYaml: 1", "pydexpiYaml: 2", "pydexpiYaml: 1 is expected"),
            ("dexpiVersion: 2.0.1", "dexpiVersion: 2.0.0", "dexpiVersion: 2.0.1 is expected"),
            ("modelName:", "name:", "'name' is no key of this file"),
        ],
    )
    def test_the_header_is_checked(self, reference, old, new, message):
        _, written = reference
        with pytest.raises(YamlNotationError, match=message):
            load_yaml(edit(written.model, old, new), written.drawing)

    def test_text_that_is_not_yaml_is_an_error(self):
        with pytest.raises(YamlNotationError, match="not YAML"):
            load_yaml("model: [")


class TestEditing:
    def test_an_agent_adds_a_valve_to_a_segment(self, reference):
        """What an edit takes: one item and two nodes, rewired pipes, and nothing else."""
        loaded, written = reference
        segment = loaded.model.conceptualModel.pipingNetworkSystems[0].segments[0]
        pipe = segment.connections[0]
        old_pipe = (
            f"- {{id: {pipe.id}, class: Pipe, sourceItem: {pipe.sourceItem.id}, sourceNode: "
            f"{pipe.sourceNode.id}, targetItem: {pipe.targetItem.id}, targetNode: "
            f"{pipe.targetNode.id}}}\n"
        )
        indent = " " * (len(written.model.split(old_pipe)[0].rsplit("\n", 1)[1]))
        new_pipes = (
            f"- {{id: {pipe.id}, class: Pipe, sourceItem: {pipe.sourceItem.id}, sourceNode: "
            f"{pipe.sourceNode.id}, targetItem: BV1, targetNode: BV1_N1}}\n"
            f"{indent}- {{id: {pipe.id}_2, class: Pipe, sourceItem: BV1, sourceNode: BV1_N2, "
            f"targetItem: {pipe.targetItem.id}, targetNode: {pipe.targetNode.id}}}\n"
            f"{indent}items:\n"
            f"{indent}- id: BV1\n"
            f"{indent}  class: BallValve\n"
            f"{indent}  nodes:\n"
            f"{indent}  - {{id: BV1_N1, class: PipingNode}}\n"
            f"{indent}  - {{id: BV1_N2, class: PipingNode}}\n"
        )
        text = edit(written.model, old_pipe + f"{indent}items:\n", new_pipes)
        edited = load_yaml(text, written.drawing).model
        diff = id_diff(loaded.model, edited)
        assert sorted(added.object_id for added in diff.added_objects) == sorted(
            ["BV1", "BV1_N1", "BV1_N2", f"{pipe.id}_2"]
        )
        rewritten = dump_yaml(edited, loaded.metadata)
        assert rewritten.drawing == written.drawing
        assert rewritten.model == text


def through_a_cae_tool(loaded, change=None) -> str:
    """The DEXPI XML a CAE tool gives back for a model read from YAML.

    The tool keeps tags but not ids: every id is its own, and an object nothing refers to has
    none at all. *change*, given the model, is an edit made in the tool.
    """
    if change is not None:
        change(loaded.model)
    xml = DexpiXmlSerializer(export_metadata=loaded.metadata).export_to_string(loaded.model)
    root = etree.fromstring(xml.encode("utf-8"))
    referenced = {
        token[1:] for element in root.iter() for token in element.get("objects", "").split()
    }
    renamed: dict[str, str] = {}
    for number, element in enumerate(root.iter()):
        own = element.get("id")
        if own is None:
            continue
        if own in referenced:
            renamed[own] = element.attrib["id"] = f"CAE{number:05d}"
        else:
            del element.attrib["id"]
    for element in root.iter():
        if element.get("objects"):
            element.set(
                "objects",
                " ".join(f"#{renamed[token[1:]]}" for token in element.get("objects").split()),
            )
    return etree.tostring(root, encoding="unicode")


def changed_lines(before: str, after: str) -> list[str]:
    """The lines a diff of *before* and *after* removes (``-``) and adds (``+``)."""
    return [
        line
        for line in difflib.unified_diff(before.splitlines(), after.splitlines(), n=0, lineterm="")
        if line[:1] in "+-" and line[:3] not in ("---", "+++")
    ]


class TestReattachingIds:
    """``load_xml_for_yaml(..., against=)``: a model come back from a CAE tool keeps its ids."""

    @staticmethod
    def round_trip(written, change=None):
        """The YAML of *written* exported to a CAE tool, changed there, and read back."""
        previous = load_yaml(written.model, written.drawing)
        in_tool = load_yaml(written.model, written.drawing)
        back = load_xml_for_yaml(through_a_cae_tool(in_tool, change), against=previous.model)
        return back, dump_yaml(back.model, back.metadata)

    @pytest.mark.parametrize("path", DEXPI_XML, ids=lambda path: path.name)
    def test_an_unchanged_model_gives_the_same_text(self, path: Path):
        loaded = load_xml_for_yaml(path.read_bytes())
        written = dump_yaml(loaded.model, loaded.metadata)
        back, rewritten = self.round_trip(written)
        assert rewritten == written
        reattachment = back.reattachment
        assert len(reattachment.by_tag) == len(objects_of(loaded.model))
        assert not (reattachment.by_place or reattachment.minted or reattachment.removed)

    def test_without_against_every_id_is_new(self, reference):
        _, written = reference
        loaded = load_xml_for_yaml(through_a_cae_tool(load_yaml(written.model, written.drawing)))
        assert loaded.reattachment is None
        assert len(changed_lines(written.model, dump_yaml(loaded.model).model)) > 100

    def test_a_renamed_item_changes_its_tag_line_only(self, reference):
        _, written = reference

        def rename(model):
            model.conceptualModel.taggedPlantItems[0].tagName = "H1009"

        back, rewritten = self.round_trip(written, rename)
        assert changed_lines(written.model, rewritten.model) == [
            "-      tagName: H1007",
            "+      tagName: H1009",
        ]
        assert rewritten.drawing == written.drawing
        (renamed,) = back.reattachment.by_place
        assert (renamed.id, renamed.tag, renamed.previous_tag) == (
            "PlateHeatExchanger1",
            "H1009",
            "H1007",
        )

    def test_an_untagged_object_whose_data_changed_keeps_its_id(self, reference):
        _, written = reference

        def relabel(model):
            get_all_instances_in_model(model, (Text,))[3].text = "relabelled"

        back, rewritten = self.round_trip(written, relabel)
        assert rewritten.model == written.model
        lines = changed_lines(written.drawing, rewritten.drawing)
        assert [line.split(",")[0] for line in lines] == [
            "-    - {id: Text4",
            "+    - {id: Text4",
        ]
        assert "text: relabelled" in lines[1]
        assert [entry.id for entry in back.reattachment.by_place] == ["Text4"]

    def test_an_added_valve_changes_its_own_lines_only(self, reference):
        """Though the tool also stamps the model with its name, as every export does."""
        _, written = reference

        def add_valve(model):
            model.originatingSystemName = "Some CAE tool"
            segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
            pipe = segment.connections[0]
            inflow, outflow = PipingNode(), PipingNode()
            valve = BallValve(nodes=[inflow, outflow], pipingComponentNumber="BV99")
            segment.connections.insert(
                1,
                Pipe(
                    sourceItem=valve,
                    sourceNode=outflow,
                    targetItem=pipe.targetItem,
                    targetNode=pipe.targetNode,
                ),
            )
            pipe.targetItem, pipe.targetNode = valve, inflow
            segment.items.append(valve)

        back, rewritten = self.round_trip(written, add_valve)
        assert rewritten.drawing == written.drawing
        lines = changed_lines(written.model, rewritten.model)
        assert lines[:2] == [
            "-  originatingSystemName: P&ID Toolbox",
            "+  originatingSystemName: Some CAE tool",
        ]
        # The pipe rewired to the valve; the valve, its two nodes and the pipe after it.
        assert [line[:1] for line in lines[2:]] == ["-"] + ["+"] * 8
        assert "  pipingComponentNumber: BV99" in "\n".join(lines)
        minted = {entry.class_name: entry.id for entry in back.reattachment.minted}
        assert minted["BallValve"] == "PipingNetworkSegment1_BallValve1"
        assert sorted(entry.class_name for entry in back.reattachment.minted) == [
            "BallValve",
            "Pipe",
            "PipingNode",
            "PipingNode",
        ]
        assert not back.reattachment.removed

    def test_a_removed_object_is_reported_and_its_id_not_reused(self, reference):
        _, written = reference

        def replace(model):
            functions = model.conceptualModel.instrumentationLoopFunctions
            functions.pop()
            functions.extend(
                InstrumentationLoopFunction(instrumentationLoopFunctionNumber=number)
                for number in ("4750.04", "4750.05")
            )

        back, rewritten = self.round_trip(written, replace)
        removed = "PlantModel1_InstrumentationLoopFunction4"
        assert [entry.id for entry in back.reattachment.removed] == [removed]
        assert back.reattachment.removed[0].tag == "4750.03"
        assert sorted(entry.id for entry in back.reattachment.minted) == [
            "PlantModel1_InstrumentationLoopFunction5",
            "PlantModel1_InstrumentationLoopFunction6",
        ]
        assert f"id: {removed}," not in rewritten.model

    def test_reattach_ids_on_models(self, reference):
        """The function itself, on a model with ids of its own and one without a tag match."""
        loaded, written = reference
        model = load_yaml(written.model, written.drawing).model
        mint_ids(model)  # nothing to mint: every id is kept
        for dexpi_object in objects_of(model):
            dexpi_object.id = f"X{dexpi_object.id}"
        reattachment = reattach_ids(model, loaded.model)
        assert dump_yaml(model, loaded.metadata) == written
        assert {entry.source_id for entry in reattachment.by_tag} == {
            f"X{dexpi_object.id}" for dexpi_object in objects_of(loaded.model)
        }


def test_the_documented_example_is_what_pydexpi_writes():
    """The example in ``docs/mkdocs/yaml.md`` reads, and is written back byte for byte."""
    page = (Path(__file__).resolve().parents[2] / "docs" / "mkdocs" / "yaml.md").read_text("utf-8")
    example = re.search(r"```yaml\n(pydexpiYaml: 1\n.*?)```", page, re.DOTALL).group(1)
    read = load_yaml(example)
    assert dump_yaml(read.model, read.metadata).model == example


class TestRelabel:
    """``relabel``: drawn labels redrawn after a rename in the model file (#75)."""

    #: The reference P&ID's labels whose template cannot draw their text (#47).
    LOSSY = (
        "Text70",
        "Text71",
        "Text72",
        "Text73",
        "Text77",
        "Text80",
        "Text81",
        "Text82",
        "Text83",
    )

    @staticmethod
    def renamed(reference, new_tag: str = "H1009") -> tuple[str, str]:
        _, written = reference
        return edit(written.model, "tagName: H1007\n", f"tagName: {new_tag}\n"), written.drawing

    def test_an_unchanged_model_leaves_the_drawing_as_it_is(self, reference):
        _, written = reference
        report = relabel(written.model, written.drawing)
        assert report.drawing == written.drawing
        assert report.stale == ()
        assert (len(report.current), len(report.lossy), len(report.unrendered)) == (128, 9, 0)
        assert report.lossy_stale == ()
        assert tuple(label.id for label in report.lossy) == self.LOSSY
        assert all(label.status == LabelStatus.LOSSY for label in report.lossy)

    def test_a_rename_redraws_its_two_labels_and_nothing_else(self, reference):
        model_text, drawing = self.renamed(reference)
        report = relabel(model_text, drawing)
        assert [(label.id, label.text, label.rendered) for label in report.stale] == [
            ("Text98", "H1007", "H1009"),
            ("Text100", "H1007", "H1009"),
        ]
        assert [label.line for label in report.stale] == [
            line_of(drawing, "text: H1007"),
            drawing.count("\n", 0, drawing.rindex("text: H1007")) + 1,
        ]
        assert changed_lines(drawing, report.drawing) == [
            "-        text: H1007",
            "+        text: H1009",
            "-        text: H1007",
            "+        text: H1009",
        ]
        assert tuple(label.id for label in report.lossy) == self.LOSSY
        again = load_yaml(model_text, report.drawing).model
        assert dump_yaml(again).drawing == report.drawing
        assert relabel(model_text, report.drawing).stale == ()

    @pytest.mark.parametrize("new_tag", ["'80'", "'x: y'", "'#1'", '"tab\\there"', "'a\n\n  b'"])
    def test_a_text_that_needs_quoting_is_written_as_the_writer_would(self, reference, new_tag):
        model_text, drawing = self.renamed(reference, new_tag)
        report = relabel(model_text, drawing)
        assert len(report.stale) == 2
        assert dump_yaml(load_yaml(model_text, report.drawing).model).drawing == report.drawing

    def test_a_label_written_on_one_line_is_redrawn_there(self, reference):
        model_text, drawing = self.renamed(reference, "'x, y'")
        start = drawing.index("      - id: Text98\n")
        end = drawing.index("    - id: EquipmentBarLabel1\n")
        flow = (
            "      - {id: Text98, class: Text, alignment: TextAlignment.CENTERCENTER, "
            "color: {b: 0, g: 0, r: 0}, font: Calibri, position: {x: 140.0, y: 161.735}, "
            "rotation: 0.0, size: 4.5, text: H1007, template: {id: TextTemplate49, "
            "class: TextTemplate, fragments: [{id: AttributeRepresentation94, "
            "class: AttributeRepresentation, attributeName: TagName, "
            "type: AttributeRepresentationType.VALUE, object: PlateHeatExchanger1}]}}\n"
        )
        drawing = drawing[:start] + flow + drawing[end:]
        report = relabel(model_text, drawing)
        assert [label.id for label in report.stale] == ["Text98", "Text100"]
        assert changed_lines(drawing, report.drawing) == [
            "-" + flow.rstrip("\n"),
            "+" + flow.rstrip("\n").replace("text: H1007", "text: 'x, y'"),
            "-        text: H1007",
            "+        text: x, y",
        ]

    def test_comments_and_line_endings_are_kept(self, reference):
        model_text, drawing = self.renamed(reference)
        drawing = drawing.replace("diagram:\n", "# drawn by hand\ndiagram:\n", 1)
        drawing = drawing.replace("\n", "\r\n")
        report = relabel(model_text, drawing)
        assert report.drawing == drawing.replace("text: H1007\r\n", "text: H1009\r\n")

    def test_an_unresolved_template_object_is_reported(self, reference):
        _, written = reference
        drawing = edit(
            written.drawing,
            "AttributeRepresentation94, class: AttributeRepresentation, attributeName: TagName, "
            "type: AttributeRepresentationType.VALUE, object: PlateHeatExchanger1}",
            "AttributeRepresentation94, class: AttributeRepresentation, attributeName: TagName, "
            "type: AttributeRepresentationType.VALUE, object: NoSuchObject}",
        )
        with pytest.raises(YamlNotationError, match="NoSuchObject"):
            relabel(written.model, drawing)
        report = relabel(written.model, drawing, strict=False)
        assert [(label.id, label.status, label.rendered) for label in report.unrendered] == [
            ("Text98", LabelStatus.UNRESOLVED, None)
        ]
        assert report.drawing == drawing

    @pytest.mark.parametrize(
        "written",
        [
            "|-\n          H1007\n          old",
            "|\n          H1007\n",
            ">\n          H1007\n          old\n\n",
            "|+\n          H1007\n\n",
            "|-  # drawn by hand\n          H1007",
        ],
        ids=["literal strip", "literal clip", "folded", "literal keep", "header comment"],
    )
    def test_a_block_scalar_label_is_redrawn_on_its_line(self, reference, written):
        model_text, drawing = self.renamed(reference)
        drawing = edit(drawing, "        text: H1007\n", f"        text: {written}\n")
        checked = relabel(model_text, drawing, rewrite=False)
        assert [label.id for label in checked.stale] == ["Text98", "Text100"]
        assert checked.drawing == drawing, "a check does not build the redrawn text"

        report = relabel(model_text, drawing)
        comment = "  # drawn by hand" if "#" in written else ""
        expected = edit(drawing, f"text: {written.rstrip()}", f"text: H1009{comment}")
        assert report.drawing == edit(expected, "text: H1007\n", "text: H1009\n")
        assert relabel(model_text, report.drawing).stale == ()

    def test_a_stale_label_written_as_an_anchor_or_alias_is_refused(self, reference):
        model_text, drawing = self.renamed(reference)
        drawing = edit(drawing, "        text: H1007\n", "        text: &tag H1007\n")
        drawing = edit(drawing, "        text: H1007\n", "        text: *tag\n")
        line = line_of(drawing, "text: &tag")
        with pytest.raises(YamlNotationError) as raised:
            relabel(model_text, drawing)
        assert str(raised.value).startswith(
            f"<drawing>:{line}: the text of Text98 is an anchor or an alias (&, *)"
        )
        checked = relabel(model_text, drawing, rewrite=False)
        assert [label.id for label in checked.stale] == ["Text98", "Text100"]
        _, written = reference
        assert relabel(written.model, drawing).drawing == drawing, "current: nothing to write"

    def test_a_tagged_label_is_redrawn(self, reference):
        model_text, drawing = self.renamed(reference)
        drawing = edit(drawing, "        text: H1007\n", "        text: !!str H1007\n")
        report = relabel(model_text, drawing)
        assert report.drawing == drawing.replace("!!str H1007\n", "H1009\n").replace(
            "text: H1007\n", "text: H1009\n"
        )

    def test_a_lossy_label_showing_a_renamed_value_is_reported_not_redrawn(self, reference):
        _, written = reference
        model_text = edit(
            written.model, "pipingComponentName: 66KL21\n", "pipingComponentName: 66KL99\n"
        )
        report = relabel(model_text, written.drawing)
        assert report.drawing == written.drawing
        assert report.stale == ()
        assert [
            (label.id, label.text, label.rendered, label.status) for label in report.lossy_stale
        ] == [("Text70", "66KL21-80", "66KL99-", LabelStatus.LOSSY_STALE)]
        assert tuple(label.id for label in report.lossy) == self.LOSSY[1:]

    @pytest.mark.parametrize(
        ("rewritten", "message"),
        [
            (lambda text: text + "extra: [\n", "the drawing would not read as YAML"),
            (
                lambda text: text.replace("font: Calibri", "font: Arial", 1),
                "without changing more of the file",
            ),
        ],
        ids=["not YAML", "more changed"],
    )
    def test_the_safeguard_refuses_a_rewrite_that_changes_more(
        self, reference, monkeypatch, rewritten, message
    ):
        model_text, drawing = self.renamed(reference)
        rewrite = yaml_notation._rewrite_texts
        monkeypatch.setattr(
            yaml_notation,
            "_rewrite_texts",
            lambda text, values, texts: rewritten(rewrite(text, values, texts)),
        )
        with pytest.raises(YamlNotationError, match=f"<drawing>: .*{message}"):
            relabel(model_text, drawing)

    @pytest.mark.parametrize("strict", [True, False])
    def test_a_drawing_of_another_model_is_refused(self, reference, strict):
        model_text, drawing = self.renamed(reference)
        drawing = edit(drawing, "drawingOf: ", "drawingOf: X")
        with pytest.raises(YamlNotationError) as raised:
            relabel(model_text, drawing, strict=strict, drawing_source="pid.drawing.dexpi.yaml")
        assert str(raised.value).startswith(
            f"pid.drawing.dexpi.yaml:{line_of(drawing, 'drawingOf: ')}: this drawing is of model "
        )

    def test_a_class_of_a_profile_is_refused(self, reference):
        model_text, drawing = self.renamed(reference)
        model_text = edit(model_text, "class: PlantModel\n", "class: Example/PlantModel\n")
        with pytest.raises(YamlNotationError, match="names a class or property of a profile"):
            relabel(model_text, drawing)

    def test_a_model_file_naming_a_profile_is_refused(self, reference):
        """Its profiles are not read here, even where it uses none of them (ADR 0004, R8)."""
        model_text, drawing = self.renamed(reference)
        model_text = edit(
            model_text, "model:\n", "profiles:\n  Example: https://example.org/Example/1\nmodel:\n"
        )
        line = line_of(model_text, "profiles:")
        with pytest.raises(YamlNotationError, match=rf":{line}: the file names profiles, and"):
            relabel(model_text, drawing)

    def test_a_model_holding_profile_information_is_refused(self, reference, monkeypatch):
        """The guard of ADR 0004 (R5): relabelling cannot render extension values yet."""
        model_text, drawing = self.renamed(reference)
        loaded = YamlModel(model=example_model(example_registry()), metadata=None)
        monkeypatch.setattr(yaml_notation, "load_yaml", lambda *args, **kwargs: loaded)
        with pytest.raises(ProfileInformationError, match=r"^Relabelling a drawing cannot handle"):
            relabel(model_text, drawing)

    def test_labels_are_found_by_id_not_by_class_name(self):
        """ADR 0004 identifies no object by its Python class name: a profile's Text is found."""
        text = (
            "diagram:\n- {id: L1, class: Example/Label, text: a}\n"
            "- id: L2\n  class: Text\n  text: b\n"
        )
        values = yaml_notation._text_values(text, {"L1"})
        assert {ident: value.node.value for ident, value in values.items()} == {"L1": "a"}

    def test_a_directory_or_a_file_not_utf8_is_refused(self, reference, tmp_path: Path):
        _, written = reference
        model_file = tmp_path / "pid.dexpi.yaml"
        model_file.write_bytes(written.model.encode("utf-8"))
        drawing_file = drawing_path(model_file)
        drawing_file.mkdir()
        for read in (relabel_file, load_yaml_file):
            with pytest.raises(YamlNotationError, match=f"^{re.escape(str(drawing_file))}: is a"):
                read(model_file)
        drawing_file.rmdir()
        drawing_file.write_bytes(written.drawing.replace("H1007", "H\xe91007").encode("latin-1"))
        line = line_of(written.drawing, "H1007")
        for read in (relabel_file, load_yaml_file):
            with pytest.raises(YamlNotationError) as raised:
                read(model_file)
            assert str(raised.value).startswith(f"{drawing_file}:{line}: the file is not UTF-8")

    def test_relabel_file_writes_only_a_changed_drawing(self, reference, tmp_path: Path):
        _, written = reference
        model_file = tmp_path / "pid.dexpi.yaml"
        drawing_file = drawing_path(model_file)
        model_file.write_bytes(written.model.encode("utf-8"))
        drawing_file.write_bytes(written.drawing.encode("utf-8"))
        drawing_file.chmod(0o444)  # an unchanged drawing is not even opened for writing
        try:
            assert relabel_file(model_file).stale == ()
        finally:
            drawing_file.chmod(0o644)

        model_text, _ = self.renamed(reference)
        model_file.write_bytes(model_text.encode("utf-8"))
        checked = relabel_file(model_file, write=False)
        assert len(checked.stale) == 2
        assert drawing_file.read_bytes() == written.drawing.encode("utf-8")
        written_report = relabel_file(model_file, drawing_file)
        assert drawing_file.read_bytes() == written_report.drawing.encode("utf-8")
        assert relabel_file(model_file).stale == ()
