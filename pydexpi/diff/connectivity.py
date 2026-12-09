"""Tag-level connectivity of piping segments, and how it changed between two models.

Every piping segment is one edge, from its source item to its target item. An endpoint is
named by its tag, a nozzle as ``<equipment tag>.<nozzle tag>``. An untagged endpoint is named
by its projection token, which is anchored to its trusted ancestor and content, so it does not
move when other objects are inserted before it. A segment is matched across revisions by its
own identity, so a segment whose endpoint changed is reported as rewired, not as removed and
added.
"""

from __future__ import annotations

from typing import NamedTuple

from pydantic import BaseModel, ConfigDict

from pydexpi.pydexpi_classes.pydexpi_classes import (
    Nozzle,
    PipingConnection,
    PipingNetworkSegment,
    PipingNode,
    PyDexpiBaseModel,
)
from pydexpi.query import QueryEngine
from pydexpi.toolkits.base_model_utils import extension_attributes, get_composition_attributes
from pydexpi.toolkits.display_name import get_tag
from pydexpi.toolkits.piping_toolkit import segment_chain


class ConnectionEdge(BaseModel):
    """One segment, and the endpoints it connects, in tags (or in tokens, with ``key="token"``).

    ``display`` is the readable form, ``<segment tag>: <source> -> <target>``, filled only with
    ``key="token"``; a nozzle reads as ``<equipment tag>.<nozzle tag>``.
    """

    model_config = ConfigDict(frozen=True)

    segment: str
    source: str | None
    target: str | None
    display: str = ""


class ConnectionChange(BaseModel):
    """A segment whose endpoint changed between the two models.

    The ``*_source``/``*_target`` fields are the rendered tag of the endpoint item. The
    ``*_node`` fields name the boundary :class:`PipingNode` by its projection token, so a move
    between two nodes of the same item (a tee's run vs. its branch) is reported even when the
    item tag is unchanged.
    """

    model_config = ConfigDict(frozen=True)

    segment: str
    old_source: str | None
    old_target: str | None
    new_source: str | None
    new_target: str | None
    old_source_node: str | None = None
    old_target_node: str | None = None
    new_source_node: str | None = None
    new_target_node: str | None = None


class _EndpointItems(NamedTuple):
    """The endpoint objects behind one edge, for identity comparison.

    ``source_node``/``target_node`` are the boundary :class:`PipingNode` of each endpoint. An
    endpoint is identified by its item *and* node, since two nodes of one item (a tee's run and
    its branch) are distinct attachment points.
    """

    source: PyDexpiBaseModel | None
    target: PyDexpiBaseModel | None
    source_node: PipingNode | None = None
    target_node: PipingNode | None = None


class ConnectivityDiff(BaseModel):
    """The connections added, removed and rewired between two models.

    ``added`` and ``removed`` hold the segments that exist in only one model. ``rewired``
    holds the segments present in both whose endpoint *identity* (item and boundary node)
    differs; the reported source and target strings are the rendered item tags, with the
    boundary nodes carried alongside in ``rewired``. Each list is sorted.
    """

    model_config = ConfigDict(frozen=True)

    added: list[ConnectionEdge] = []
    removed: list[ConnectionEdge] = []
    rewired: list[ConnectionChange] = []

    @property
    def has_changes(self) -> bool:
        return bool(self.added or self.removed or self.rewired)


def connectivity_diff(
    old: PyDexpiBaseModel,
    new: PyDexpiBaseModel,
    *,
    id_policy: str = "source",
    method: str = "piping_toolkit",
) -> ConnectivityDiff:
    """Compare the segment connectivity of two models, in tags.

    Parameters
    ----------
    old, new : PyDexpiBaseModel
        Normally ``EngineeringModel`` instances.
    id_policy : {"source", "all"}, optional
        Which ids to trust across revisions, as in
        :func:`pydexpi.versioning.model_to_projection`. ``"source"`` (the default) suits models
        loaded from XML.
    method : {"query", "piping_toolkit"}, optional
        How each segment's endpoints are read. ``"piping_toolkit"`` (the default) takes the first
        and last element
        of :func:`pydexpi.toolkits.piping_toolkit.segment_chain`, so a connection at either end
        contributes its own ``sourceItem`` or ``targetItem``. ``"query"`` takes the segment's
        ``sourceItem`` and ``targetItem`` directly. The toolkit method raises
        ``DexpiCorruptPipingSegmentException`` for a segment that is not one linear chain.

    Returns
    -------
    ConnectivityDiff
        The added, removed and rewired segments.

    DEXPI profile information (ADR 0004, stage 4) is taken into account, not refused: a segment
    an extension composition holds is indexed like any other, and is an edge. An extension
    property connects nothing: connectivity is what segments and connections say in their
    standard fields, wherever they are composed.
    """
    if method not in ("query", "piping_toolkit"):
        raise ValueError(f"Unknown connectivity method {method!r}.")
    old_edges, old_identity = _edges_and_identity(old, _tokens(old, id_policy), method)
    new_edges, new_identity = _edges_and_identity(new, _tokens(new, id_policy), method)
    shared = old_edges.keys() & new_edges.keys()
    # A rewire is a change of endpoint *identity* (item and boundary node), not of the rendered
    # tag: renaming an endpoint must not read as a rewire, and two endpoints that share a tag
    # are still distinct. The node is what tells a move between two ports of one item (a tee's
    # run vs. its branch) apart, which the item tag alone cannot.
    rewired = [
        ConnectionChange(
            segment=new_edges[key].segment,
            old_source=old_edges[key].source,
            old_target=old_edges[key].target,
            new_source=new_edges[key].source,
            new_target=new_edges[key].target,
            old_source_node=old_identity[key][0].node,
            old_target_node=old_identity[key][1].node,
            new_source_node=new_identity[key][0].node,
            new_target_node=new_identity[key][1].node,
        )
        for key in shared
        if old_identity[key] != new_identity[key]
    ]
    return ConnectivityDiff(
        added=_sorted(new_edges[key] for key in new_edges.keys() - old_edges.keys()),
        removed=_sorted(old_edges[key] for key in old_edges.keys() - new_edges.keys()),
        rewired=sorted(
            rewired,
            key=lambda change: _order(change.segment, change.new_source, change.new_target),
        ),
    )


def connection_edges(
    model: PyDexpiBaseModel,
    *,
    id_policy: str = "source",
    method: str = "query",
    key: str = "tag",
) -> list[ConnectionEdge]:
    """The segment edges of *model*, sorted.

    With ``key="tag"`` the endpoints are named by tag; with ``key="token"`` every segment and
    endpoint is named by its projection token, so a renamed item keeps its name. Used by the Git
    projection, which needs one line per segment rather than a diff.
    """
    if key not in ("tag", "token"):
        raise ValueError(f"Unknown connectivity key {key!r}.")
    edges, _ = _edges(model, _tokens(model, id_policy), method, key)
    return _sorted(edges.values())


def _tokens(model: PyDexpiBaseModel, id_policy: str) -> dict[str, str]:
    # Imported here: pydexpi.versioning imports pydexpi.diff, so a module-level import is a cycle.
    from pydexpi.versioning._index import _ModelIndex
    from pydexpi.versioning.projection import _Tokens

    return _Tokens(_ModelIndex(model), id_policy).of


def has_piping_segments(model: PyDexpiBaseModel) -> bool:
    """Whether *model* composes at least one piping segment.

    Walks the composition tree only -- it never builds the id-addressed model index, so it does
    not inherit the index's rejection of duplicate ids or repeated composition ownership. A model
    without segments has no segment connectivity, so a diff can skip the (index-based)
    connectivity computation entirely. Objects composed through the extension properties of
    DEXPI profiles are walked too: a segment composed through one is a segment (ADR 0004, R4).
    """

    walked: set[int] = set()

    def walk(obj: PyDexpiBaseModel) -> bool:
        if id(obj) in walked:  # composed twice, or by itself through an extension
            return False
        walked.add(id(obj))
        values = list(get_composition_attributes(obj, standard_fields_only=True).values())
        if obj.__pydantic_private__ is not None:
            values += extension_attributes(obj, "composition").values()
        for value in values:
            if isinstance(value, PipingNetworkSegment):
                return True
            if isinstance(value, PyDexpiBaseModel):
                if walk(value):
                    return True
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, PipingNetworkSegment):
                        return True
                    if isinstance(item, PyDexpiBaseModel) and walk(item):
                        return True
        return False

    return walk(model)


class _EndpointIdentity(NamedTuple):
    """The identity of one endpoint: the item token paired with the boundary-node token.

    Two endpoints are the same only when both agree. A missing node leaves the pair item-only,
    which is the current, item-token identity.
    """

    item: str | None
    node: str | None


def _edges_and_identity(
    model: PyDexpiBaseModel, tokens: dict[str, str], method: str
) -> tuple[dict[str, ConnectionEdge], dict[str, tuple[_EndpointIdentity, _EndpointIdentity]]]:
    """The tag-named edges of *model*, plus each segment's endpoint identities.

    An endpoint's identity is the pair (item token, boundary-node token). Each token is an
    object's projection token (its id for an out-of-model reference), stable across a rename:
    a tag-only change leaves the pair untouched. The node token is what distinguishes the two
    ports of one item.
    """
    edges, items = _edges(model, tokens, method)

    def token_of(obj: PyDexpiBaseModel | None) -> str | None:
        return None if obj is None else tokens.get(obj.id, obj.id)

    def identity(item: PyDexpiBaseModel | None, node: PipingNode | None) -> _EndpointIdentity:
        return _EndpointIdentity(token_of(item), token_of(node))

    identity_map = {
        key: (
            identity(items[key].source, items[key].source_node),
            identity(items[key].target, items[key].target_node),
        )
        for key in edges
    }
    return edges, identity_map


def _edges(
    model: PyDexpiBaseModel, tokens: dict[str, str], method: str, key_mode: str = "tag"
) -> tuple[dict[str, ConnectionEdge], dict[str, _EndpointItems]]:
    """The segment edges of *model*, keyed by each segment's projection token.

    Returns the edges and the endpoint objects behind them. With ``key_mode="token"`` the
    segment and its endpoints are named by their tokens, and each edge carries its readable
    ``display`` form.
    """
    query = QueryEngine(model)

    def token_of(item: PyDexpiBaseModel) -> str:
        # An endpoint outside the model (a dangling reference) has no token; its id is the name.
        return tokens.get(item.id, item.id)

    def tag_label(item: PyDexpiBaseModel | None) -> str | None:
        if item is None:
            return None
        tag = get_tag(item)
        if not tag:
            return token_of(item)
        if isinstance(item, Nozzle):
            parent = query.index.parent_of(item)
            parent_tag = get_tag(parent) if parent is not None else None
            if parent_tag:
                return f"{parent_tag}.{tag}"
        return tag

    def label(item: PyDexpiBaseModel | None) -> str | None:
        if item is None:
            return None
        return token_of(item) if key_mode == "token" else tag_label(item)

    edges: dict[str, ConnectionEdge] = {}
    items: dict[str, _EndpointItems] = {}
    for obj in query.index.by_type.get("PipingNetworkSegment", []):
        token = tokens[obj.id]
        if method == "piping_toolkit":
            source, target, source_node, target_node = _chain_ends(obj)
        else:
            source, target = obj.sourceItem, obj.targetItem
            source_node, target_node = obj.sourceNode, obj.targetNode
        segment_tag = get_tag(obj) or token
        display = ""
        if key_mode == "token":
            shown_source = tag_label(source) or "-"
            shown_target = tag_label(target) or "-"
            readable = f"{segment_tag}: {shown_source} -> {shown_target}"
            plain = f"{token}: {label(source)} -> {label(target)}"
            if readable != plain:
                display = readable
        segment = token if key_mode == "token" else segment_tag
        edges[token] = ConnectionEdge(
            segment=segment,
            source=label(source),
            target=label(target),
            display=display,
        )
        items[token] = _EndpointItems(
            source=source,
            target=target,
            source_node=source_node,
            target_node=target_node,
        )
    return edges, items


def _chain_ends(
    segment: PipingNetworkSegment,
) -> tuple[PyDexpiBaseModel | None, PyDexpiBaseModel | None, PipingNode | None, PipingNode | None]:
    """The item a segment starts at and ends at, read from its flow chain.

    The boundary nodes are the segment's own ``sourceNode``/``targetNode``: the chain's end item
    is always the segment's ``sourceItem``/``targetItem`` (verified across the corpus), and those
    are the objects the ``query`` method reads, so the node is the same for both methods.
    """
    chain = segment_chain(segment)
    if not chain:
        return None, None, None, None
    first, last = chain[0], chain[-1]
    source = first.sourceItem if isinstance(first, PipingConnection) else first
    target = last.targetItem if isinstance(last, PipingConnection) else last
    return source, target, segment.sourceNode, segment.targetNode


def _order(segment: str, source: str | None, target: str | None) -> tuple[str, str, str]:
    return (segment, source or "", target or "")


def _sorted(edges) -> list[ConnectionEdge]:
    return sorted(edges, key=lambda edge: _order(edge.segment, edge.source, edge.target))
