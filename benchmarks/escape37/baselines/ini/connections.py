from pydexpi.pydexpi_classes import Nozzle as equipment_classes_Nozzle

_TAG_FIELDS = (
    "tagName",
    "subTagName",
    "offPageConnectorNumber",
    "lineNumber",
    "segmentNumber",
)


def _build_nozzle_owner_map(dexpi):
    """Map each Nozzle's id to the tagged equipment that owns it."""
    owners = {}
    for tagged_item in getattr(dexpi.conceptualModel, "taggedPlantItems", None) or []:
        for nozzle in getattr(tagged_item, "nozzles", None) or []:
            owners[nozzle.id] = tagged_item
    return owners


def _label_for_item(item, nozzle_owners):
    """Resolve a piping segment endpoint to a stable, human-readable label.

    Returns None for items with no tag-like field at all (e.g. untagged
    in-line fittings); the caller is responsible for giving those a stable
    fallback label, since `item.id` is reassigned at random on every load
    and cannot be used here without making every diff noisy.
    """
    if item is None:
        return None

    if isinstance(item, equipment_classes_Nozzle):
        owner = nozzle_owners.get(item.id)
        owner_tag = getattr(owner, "tagName", None) if owner else None
        nozzle_tag = getattr(item, "subTagName", None)
        if owner_tag and nozzle_tag:
            return f"{owner_tag}.{nozzle_tag}"
        if owner_tag:
            return owner_tag

    for field in _TAG_FIELDS:
        value = getattr(item, field, None)
        if value:
            return str(value)

    return None


def extract_connections(dexpi) -> list:
    """
    Extracts a flat, diffable list of segment-level piping connections from
    a parsed DexpiModel, using pyDEXPI's own object model (not raw XML).

    Each PipingNetworkSegment carries resolved source/target endpoints;
    Nozzle endpoints are unwrapped to "<equipment tag>.<nozzle tag>" so that
    connectivity is described in terms of stable tags rather than ids that
    change on every export. Untagged in-line items (valves, tees, flanges,
    ...) get a label based on the order they're first encountered, since
    that order is stable across re-parses of the same document while their
    `id` is not.
    """
    nozzle_owners = _build_nozzle_owner_map(dexpi)
    anon_labels: dict = {}
    anon_counters: dict = {}

    def label_for(item):
        label = _label_for_item(item, nozzle_owners)
        if label is not None:
            return label
        if item is None:
            return None

        key = id(item)
        if key not in anon_labels:
            class_name = item.__class__.__name__
            anon_counters[class_name] = anon_counters.get(class_name, 0) + 1
            anon_labels[key] = f"{class_name}#{anon_counters[class_name]}"
        return anon_labels[key]

    connections = []

    networks = getattr(dexpi.conceptualModel, "pipingNetworkSystems", None) or []
    for net_index, network in enumerate(networks):
        network_label = getattr(network, "lineNumber", None) or f"_{net_index}"

        for seg_index, segment in enumerate(network.segments):
            from_label = label_for(segment.sourceItem)
            to_label = label_for(segment.targetItem)
            if not from_label or not to_label:
                continue

            segment_label = getattr(segment, "segmentNumber", None) or f"_{seg_index}"

            connections.append(
                {
                    "tagName": f"{from_label} -> {to_label}",
                    "FROM": from_label,
                    "TO": to_label,
                    "NETWORK": network_label,
                    "SEGMENT": segment_label,
                }
            )

    return connections
