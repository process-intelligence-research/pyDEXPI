"""Tests for the module dexpi_pattern."""

import pytest

from pydexpi.hashing import model_digest
from pydexpi.pydexpi_classes.plant import piping, processEquipment
from pydexpi.syndata.dexpi_pattern import (
    BasicPipingInConnector,
    BasicPipingOutConnector,
    DexpiPattern,
)
from pydexpi.syndata.pattern_distribution import PatternDistribution
from pydexpi.toolkits import model_toolkit as mt
from tests.fixtures import load_fixture


@pytest.fixture
def in_connector_factory():
    """Fixture to create an in connector factory."""

    def _create_in_connector():
        """Create an in connector."""
        in_item = piping.OperatedValve(nodes=[piping.PipingNode() for i in range(2)])
        return BasicPipingInConnector("Main-In", in_item, target_node_index=0)

    return _create_in_connector


@pytest.fixture
def out_connector_factory():
    """Fixture to create an out connector factory."""

    def _create_out_connector():
        """Create an out connector, on the ``simple_pns_factory`` segment with one more pipe
        appended at its open end: the saved document ``simple_segment_appended_pipe``, with
        fresh ids on every call."""
        model = load_fixture("simple_segment_appended_pipe", fresh_ids=True)
        segment = model.conceptualModel.pipingNetworkSystems[0].segments[0]
        return BasicPipingOutConnector("Main-Out", segment)

    return _create_out_connector


@pytest.fixture
def the_pattern_factory(simple_dexpi_model_factory, connector_label_prefix="Main"):
    """Fixture to create a pattern factory."""

    def _create_pattern(pattern_name="the_pattern", connector_prefix=connector_label_prefix):
        """Create a Dexpi pattern."""
        model = simple_dexpi_model_factory()
        new_nozzle = processEquipment.Nozzle(nodes=[piping.PipingNode()])
        model.conceptualModel.taggedPlantItems[0].nozzles.append(new_nozzle)
        in_conn = BasicPipingInConnector(f"{connector_prefix}-In", new_nozzle, target_node_index=0)
        out_conn = BasicPipingOutConnector(
            f"{connector_prefix}-Out",
            model.conceptualModel.pipingNetworkSystems[-1].segments[-1],
        )
        return DexpiPattern(pattern_name, [in_conn, out_conn], model)

    return _create_pattern


# Connector tests
def test_connector_constructor(in_connector_factory, out_connector_factory):
    """Evaluation if the In and Out Connectors are created properly"""
    conn_in = in_connector_factory()
    conn_out = out_connector_factory()
    assert conn_in is not None
    assert conn_out is not None


def test_assert_valid_counterpart(in_connector_factory, out_connector_factory):
    """Test to see if dexpi connectors correctly assert counterpart validity."""
    instance_in = in_connector_factory()
    instance_out = out_connector_factory()
    assert instance_in.assess_valid_counterpart(instance_out)
    assert instance_out.assess_valid_counterpart(instance_in)
    second_in = in_connector_factory()
    second_out = out_connector_factory()
    assert not instance_in.assess_valid_counterpart(second_in)
    assert not instance_out.assess_valid_counterpart(second_out)


def test_connect_to_counterpart(in_connector_factory, out_connector_factory):
    """Try connecting the connectors. Call the method on the in connector,
    because this one calls the connection method of its counterpart."""
    instance_in = in_connector_factory()
    instance_out = out_connector_factory()
    second_in = in_connector_factory()
    with pytest.raises(ValueError):
        instance_in.connect_to_counterpart(second_in)

    instance_in.connect_to_counterpart(instance_out)
    assert instance_out.piping_network_segment.targetItem == instance_in.target_item
    assert instance_out.piping_network_segment.targetNode == instance_in.target_item.nodes[0]


# Test pattern functionality
def test_pattern_constructor(the_pattern_factory):
    """Evaluation if the pattern constructor works as required."""
    pattern_instance = the_pattern_factory()
    assert len(pattern_instance.connectors) == 2


def test_incorporate_pattern(the_pattern_factory):
    """Test incorporating a counterpart to a pattern to a counterpart."""

    new_pattern = the_pattern_factory("Pattern 1")
    counterpart = the_pattern_factory("Pattern 2", connector_prefix="Counterpart")

    new_pattern.incorporate_pattern(
        new_pattern.connectors["Main-Out"], counterpart, counterpart.connectors["Counterpart-In"]
    )
    assert len(new_pattern.connectors) == 2
    assert len(new_pattern.dexpi_model.conceptualModel.taggedPlantItems) == 2

    # Check if exceptions are working if connectors are not correctly affiliated
    new_pattern = the_pattern_factory()
    counterpart = the_pattern_factory()
    # Removing the out connector from pattern by key
    faulty_connector = new_pattern.connectors["Main-Out"]
    new_pattern.connectors.pop("Main-Out")
    with pytest.raises(ValueError):
        new_pattern.incorporate_pattern(
            faulty_connector, counterpart, counterpart.connectors["Main-In"]
        )

    new_pattern = the_pattern_factory()
    counterpart = the_pattern_factory()
    # Removing the in connector from the counterpart by key
    faulty_connector = counterpart.connectors["Main-In"]
    counterpart.connectors.pop("Main-In")
    with pytest.raises(ValueError):
        new_pattern.incorporate_pattern(
            new_pattern.connectors["Main-Out"], counterpart, faulty_connector
        )


def test_load_and_save(tmp_path, the_pattern_factory):
    """Test loading and saving a graph pattern"""
    pattern_instance = the_pattern_factory()
    pattern_instance.save(tmp_path, "test")
    loaded_pattern = DexpiPattern.load(tmp_path, "test")

    assert pattern_instance.label == loaded_pattern.label

    connectors = pattern_instance.connectors
    loaded_connectors = loaded_pattern.connectors
    assert len(connectors) == len(loaded_connectors)
    for c, lc in zip(connectors, loaded_connectors, strict=False):
        assert c == lc
        assert connectors[c].label == loaded_connectors[lc].label

    observers = pattern_instance.observer_patterns
    loaded_observers = loaded_pattern.observer_patterns
    assert len(observers) == len(loaded_observers)
    assert set(observers.keys()) == set(loaded_observers.keys())


# Copying
def _instances(pattern: DexpiPattern) -> list:
    """Every object composed in the pattern's model, in traversal order."""
    return mt.get_all_instances_in_model(pattern.dexpi_model)


def test_copy_pattern_returns_a_dexpi_pattern_with_fresh_ids(the_pattern_factory):
    """A copy is a DexpiPattern whose model holds the same contents under new ids."""
    original = the_pattern_factory()
    digest_before = model_digest(original.dexpi_model)
    original_instances = _instances(original)
    original_ids = [instance.id for instance in original_instances]

    copied = original.copy_pattern()

    assert isinstance(copied, DexpiPattern)
    assert copied is not original
    assert copied.dexpi_model is not original.dexpi_model
    assert copied.label == original.label
    assert copied.connectors.keys() == original.connectors.keys()

    copied_instances = _instances(copied)
    assert [type(instance) for instance in copied_instances] == [
        type(instance) for instance in original_instances
    ]
    assert not {id(instance) for instance in copied_instances} & {
        id(instance) for instance in original_instances
    }
    copied_ids = [instance.id for instance in copied_instances]
    assert len(set(copied_ids)) == len(copied_ids)
    assert not set(copied_ids) & set(original_ids)

    # The connectors of the copy wrap objects of the copy's own model.
    in_copied_model = {id(instance) for instance in copied_instances}
    assert id(copied.connectors["Main-In"].target_item) in in_copied_model
    assert id(copied.connectors["Main-Out"].piping_network_segment) in in_copied_model

    # The original is untouched, and its connectors still wrap its own objects.
    assert model_digest(original.dexpi_model) == digest_before
    assert [instance.id for instance in _instances(original)] == original_ids
    in_original_model = {id(instance) for instance in original_instances}
    assert id(original.connectors["Main-In"].target_item) in in_original_model
    assert id(original.connectors["Main-Out"].piping_network_segment) in in_original_model

    # Only the ids differ: giving the copy the original ids back gives the original state.
    for instance, original_id in zip(copied_instances, original_ids, strict=True):
        instance.id = original_id
    assert model_digest(copied.dexpi_model) == digest_before


def test_copy_pattern_copies_dexpi_observers(the_pattern_factory):
    """An observing DexpiPattern is copied with its subject, also under fresh ids."""
    original = the_pattern_factory()
    observer = the_pattern_factory()
    original.add_observer("Observer tag", observer)
    observer_ids = {instance.id for instance in _instances(observer)}

    copied = original.copy_pattern()

    copied_observer = copied.observer_patterns["Observer tag"]
    assert isinstance(copied_observer, DexpiPattern)
    assert copied_observer is not observer
    assert not {instance.id for instance in _instances(copied_observer)} & observer_ids
    assert original.observer_patterns["Observer tag"] is observer


def test_sample_pattern_returns_a_usable_dexpi_pattern(the_pattern_factory):
    """Sampling a DexpiPattern twice gives two independent copies that can both be built in."""
    template = the_pattern_factory("template", connector_prefix="Unit")
    template_digest = model_digest(template.dexpi_model)
    distribution = PatternDistribution(
        "dexpi_distribution",
        {template.label: template},
        {template.label: 1.0},
        {"Unit-In", "Unit-Out"},
    )
    samples = [distribution.sample_pattern() for _ in range(2)]
    for sampled, probability in samples:
        assert isinstance(sampled, DexpiPattern)
        assert sampled is not template
        assert probability == 1.0
        assert distribution.check_pattern_compatibility(sampled)
    (first, _), (second, _) = samples
    assert first is not second

    # Build one sample in downstream of the host and the other upstream of it. Chaining both
    # through one connector label is covered by the test below.
    host = the_pattern_factory("host")
    host.incorporate_pattern(host.connectors["Main-Out"], first, first.connectors["Unit-In"])
    host.incorporate_pattern(host.connectors["Main-In"], second, second.connectors["Unit-Out"])

    assert len(host.dexpi_model.conceptualModel.taggedPlantItems) == 3
    assert set(host.connectors) == {"Unit-In", "Unit-Out"}
    host_ids = [instance.id for instance in _instances(host)]
    assert len(set(host_ids)) == len(host_ids)

    # The template stayed as it was, so it can be sampled again.
    assert model_digest(template.dexpi_model) == template_digest
    assert isinstance(distribution.random_pattern()[0], DexpiPattern)


def test_incorporate_pattern_chains_through_the_same_label(the_pattern_factory):
    """Chaining DexpiPatterns through "Main-Out" keeps the newest open "Main-Out"."""
    host = the_pattern_factory("host")
    host_in = host.connectors["Main-In"]
    for index in range(3):
        sample = the_pattern_factory(f"sample {index}")
        sample_in = sample.connectors["Main-In"]
        sample_out = sample.connectors["Main-Out"]
        open_segment = host.connectors["Main-Out"].piping_network_segment

        host.incorporate_pattern(host.connectors["Main-Out"], sample, sample_in)

        assert host.connectors == {"Main-In": host_in, "Main-Out": sample_out}
        assert open_segment.targetItem is sample_in.target_item
        assert open_segment.targetNode is sample_in.target_item.nodes[0]

    assert len(host.dexpi_model.conceptualModel.taggedPlantItems) == 4
    host_ids = [instance.id for instance in _instances(host)]
    assert len(set(host_ids)) == len(host_ids)
