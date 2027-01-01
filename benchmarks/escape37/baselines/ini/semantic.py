"""
Semantic (high-level) diff: Hensel's hlcAgg aggregation over atomic changes.

Turns the section-level INI projection diff into the engineering change
classes defined in the paper:

  ADDED     an object exists only in the new revision
  REMOVED   an object exists only in the old revision
  MODIFIED  a matched object's data or reference attribute changed (old -> new)
  MOVED     the same object now sits at a different path in the tree
  REWIRED   a piping segment now ends at a different object

Identity model (see the paper, "Identity and canonicalization"):
  * The INI section *path* is the structural identity. Paths are built from
    tag names (see projection.get_name), so a rename changes the path.
  * A per-object identifier -- ``proteusId`` in the legacy pydexpi 1
    projection, ``id`` in the pydexpi 2 projection -- is the stable key that
    persists across saves; it is used to recognise that a removed path and an
    added path are the *same* object (a move or a rename) rather than a delete
    + insert. Either field may be present; both are treated as identity, never
    as comparable data. (Note that pydexpi 2's ``id`` is not guaranteed
    unique: sub-objects such as chambers repeat ids, and some objects -- e.g.
    in-line piping connections -- get a fresh ``id_<hash>`` on every load, so
    matching stays one-to-one and skips any id that is not unique on both
    sides.)

Reference sections (path suffix in {sourceItem, targetItem, sourceNode,
targetNode}) are piping endpoints, not standalone objects; a change of the
object they point to is reported as REWIRED.

Design notes / limitations:
  * Matching is one-to-one and deterministic.
  * A tag rename changes the path of an entire subtree. We collapse the
    subtree with a root move + relative-path pairing (Hensel's hlcPathAgg) so
    a rename of H1007 -> H1007R is one change, not ~140.
  * When the only attribute that changed on a moved root is the path-deriving
    tag field, we report MODIFIED (a rename), not MOVED.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


class HLCType(Enum):
    """High-level change types (Hensel's hlcAgg output)."""

    ADDED = "added"
    REMOVED = "removed"
    MODIFIED = "modified"
    MOVED = "moved"
    REWIRED = "rewired"

    def __lt__(self, other):
        if not isinstance(other, HLCType):
            return NotImplemented
        order = {
            HLCType.ADDED: 0,
            HLCType.REMOVED: 1,
            HLCType.MODIFIED: 2,
            HLCType.MOVED: 3,
            HLCType.REWIRED: 4,
        }
        return order[self] < order[other]


@dataclass
class AttrChange:
    """A single attribute that changed on a matched object."""

    name: str
    old: str
    new: str


@dataclass
class HighLevelChange:
    """One aggregated high-level change."""

    type: HLCType
    object_id: str  # display label (tag, proteusId, or last path segment)
    element: str  # section path (new side for ADDED, old side for REMOVED)
    old_path: str = ""  # for MOVED / REWIRED
    new_path: str = ""  # for MOVED
    attr_changes: list[AttrChange] = field(default_factory=list)

    def summary(self) -> str:
        """One-line human-readable summary."""
        match self.type:
            case HLCType.ADDED:
                return f"+ {self.object_id}  [{self.new_path}]"
            case HLCType.REMOVED:
                return f"- {self.object_id}  [{self.old_path}]"
            case HLCType.MODIFIED:
                attrs = ", ".join(f"{a.name} {a.old} \u2192 {a.new}" for a in self.attr_changes)
                return f"~ {self.object_id} ({attrs})"
            case HLCType.MOVED:
                extra = ""
                if self.attr_changes:
                    attrs = ", ".join(f"{a.name} {a.old} \u2192 {a.new}" for a in self.attr_changes)
                    extra = f"  ({attrs})"
                return (
                    f">\u2192 {self.object_id}{extra}  [{self.old_path}] \u2192 [{self.new_path}]"
                )
            case HLCType.REWIRED:
                attrs = ", ".join(f"{a.name} {a.old} \u2192 {a.new}" for a in self.attr_changes)
                return f"@ {self.object_id}: {attrs}  [{self.element}]"
            case _:
                return f"? {self.type.value}: {self.object_id}"


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Path suffixes that denote connection endpoints, not standalone objects.
_REF_SUFFIXES = {"sourceItem", "targetItem", "sourceNode", "targetNode"}

# The tag fields that drive INI path names (projection.get_name + the paper's
# fixed matching order). Changing one of these changes the object's path.
_PATH_TAG_FIELDS = (
    "tagName",
    "subTagName",
    "lineNumber",
    "segmentNumber",
    "pipingComponentNumber",
)


# ---------------------------------------------------------------------------
# INI parsing (lightweight, section-aware)
# ---------------------------------------------------------------------------


def _object_label(section: str, attrs: dict[str, str]) -> str:
    """Derive a display label for an object from its section path and attrs."""
    for tag_key in _PATH_TAG_FIELDS:
        val = attrs.get(tag_key)
        if val:
            return val
    return section.rsplit(".", 1)[-1]


def _is_reference_section(section: str) -> bool:
    """True if this section is a piping endpoint (sourceItem, etc.)."""
    return section.rsplit(".", 1)[-1] in _REF_SUFFIXES


def _load_all(
    path: str | Path,
) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """
    Load an INI projection into (sections, identity_ids).

    sections:     {section_path: {attr: value}}  (id/proteusId excluded)
    identity_ids: {section_path: identity_value} -- the per-object identity
                  key (``proteusId`` in the pydexpi 1 projection, ``id`` in
                  the pydexpi 2 projection).

    Bare list-membership lines (e.g. "N1" under a nozzles section) are kept as
    {name: ""} so they participate in attribute comparison.
    """
    sections: dict[str, dict[str, str]] = {}
    proteus: dict[str, str] = {}
    current: str | None = None

    for raw in Path(path).read_text(encoding="utf-8").split("\n"):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("["):
            current = line.lstrip("[").rstrip("]")
            sections[current] = {}
        elif current is None:
            continue
        elif "=" in line:
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if k == "proteusId" or k == "id":
                proteus[current] = v
            else:
                sections[current][k] = v
        else:
            # Bare name (list membership entry).
            sections[current][line] = ""

    return sections, proteus


def _build_proteus_index(
    proteus: dict[str, str],
) -> dict[str, list[str]]:
    """Map proteusId -> [definition section paths] (ref sections excluded)."""
    index: dict[str, list[str]] = {}
    for p, pid in proteus.items():
        if _is_reference_section(p):
            continue
        index.setdefault(pid, []).append(p)
    return index


def _segment_key(seg_path: str, sections: dict[str, dict[str, str]]) -> tuple[str, str]:
    """(network, segment) identity of a ``...segments._i`` section.

    The network's ``lineNumber`` comes from the enclosing PIPING section (the
    part of the path before ``.segments.``); the ``segmentNumber`` sits on the
    segment section itself. Matches the ``NETWORK``/``SEGMENT`` fields written
    on flat CONNECTIONS records (see connections.py).
    """
    seg_attrs = sections.get(seg_path, {})
    seg_num = seg_attrs.get("segmentNumber") or seg_path.rsplit(".", 1)[-1]
    net_path = seg_path.rsplit(".segments.", 1)[0]
    net_attrs = sections.get(net_path, {})
    net_num = net_attrs.get("lineNumber") or net_path.rsplit(".", 1)[-1]
    return (net_num, seg_num)


# ---------------------------------------------------------------------------
# The hlcAgg algorithm
# ---------------------------------------------------------------------------


def semantic_diff(file1: str | Path, file2: str | Path) -> list[HighLevelChange]:
    """
    Compute high-level (semantic) changes between two INI revisions.

    Implements Hensel's hlcAgg: aggregate the atomic add/delete sets into
    ADDED / REMOVED / MODIFIED / MOVED / REWIRED.
    """
    sections1, proteus1 = _load_all(file1)
    sections2, proteus2 = _load_all(file2)

    paths1: set[str] = set(sections1.keys())
    paths2: set[str] = set(sections2.keys())

    def_only_1 = {p for p in paths1 if not _is_reference_section(p)}
    def_only_2 = {p for p in paths2 if not _is_reference_section(p)}

    common_defs = def_only_1 & def_only_2
    removed_defs = def_only_1 - paths2  # definition paths gone in file2
    added_defs = def_only_2 - paths1  # definition paths new in file2

    changes: list[HighLevelChange] = []
    # (network, segment) pairs whose endpoint re-point is reported as REWIRED;
    # their flat CONNECTIONS remove+add are the same event, so suppressed.
    rewired_segs: set[tuple[str, str]] = set()

    # --- MODIFIED: matched paths whose attributes differ ---
    for path in sorted(common_defs):
        a1 = sections1.get(path, {})
        a2 = sections2.get(path, {})
        all_keys = set(a1) | set(a2)
        diffs = [
            AttrChange(name=k, old=a1.get(k, ""), new=a2.get(k, ""))
            for k in sorted(all_keys)
            if a1.get(k, "") != a2.get(k, "")
        ]
        if diffs:
            label = _object_label(path, {**a1, **a2})
            changes.append(
                HighLevelChange(
                    type=HLCType.MODIFIED,
                    object_id=label,
                    element=path,
                    attr_changes=diffs,
                )
            )

    # --- MOVED: same object (unique proteusId) at a different path ---
    prot1 = _build_proteus_index(proteus1)
    prot2 = _build_proteus_index(proteus2)

    move_pairs: list[tuple[str, str]] = []  # (old_path, new_path)
    matched_new: set[str] = set()
    # (old_tag, new_tag) for each rename: used to detect flat CONNECTIONS
    # records that were merely re-keyed by the rename (their path embeds the
    # endpoint tag name) and therefore are the same connection, not a new one.
    renamed_pairs: list[tuple[str, str]] = []

    for pid, ps1 in prot1.items():
        ps2 = prot2.get(pid, [])
        # Require a unique definition on each side for an unambiguous match.
        if len(ps1) != 1 or len(ps2) != 1:
            continue
        old_p, new_p = ps1[0], ps2[0]
        if old_p == new_p:
            continue  # same path -> handled by MODIFIED, not a move
        if new_p in matched_new:
            continue
        matched_new.add(new_p)
        move_pairs.append((old_p, new_p))

    # --- Suppress inherited moves (hlcPathAgg) ---
    # A tag rename/move of an ancestor R1->R2 rewrites every descendant's
    # path (paths embed ancestor tag names). A descendant whose *relative*
    # path under the moved ancestor is unchanged is not a real move of its
    # own -- it is a consequence of the ancestor's move. Only moves whose
    # relative position actually changed (or that have no moved ancestor)
    # are genuine high-level moves.
    moved_old_to_new: dict[str, str] = dict(move_pairs)

    def _is_inherited(old_p: str, new_p: str) -> bool:
        # Walk up old_p's ancestors; if a moved ancestor rewrites the path
        # and the relative suffix is identical, this move is inherited.
        parts = old_p.split(".")
        for cut in range(len(parts) - 1, 0, -1):
            anc = ".".join(parts[:cut])
            if anc in moved_old_to_new:
                anc_new = moved_old_to_new[anc]
                rel_old = old_p[len(anc) + 1 :]
                rel_new = new_p[len(anc_new) + 1 :]
                if new_p.startswith(anc_new + ".") and rel_old == rel_new:
                    return True
                break
        return False

    move_pairs = [(o, n) for o, n in move_pairs if not _is_inherited(o, n)]
    moved_old_to_new = dict(move_pairs)

    # --- Collapse subtrees under a moved root (hlcPathAgg) ---
    # If root R1 moved to R2, then a removed path R1/.rel pairs with an added
    # path R2/.rel and is part of the move, not a separate remove+add.
    consumed_removed: set[str] = set()
    consumed_added: set[str] = set()
    # The moved roots themselves are already accounted for as a move/rename,
    # not as a standalone remove+add.
    for old_p, new_p in move_pairs:
        consumed_removed.add(old_p)
        consumed_added.add(new_p)

    for old_root, new_root in move_pairs:
        pref1 = old_root + "."
        pref2 = new_root + "."
        removed_sub = {p for p in removed_defs if p.startswith(pref1)}
        added_by_rel: dict[str, str] = {
            p[len(pref2) :]: p for p in added_defs if p.startswith(pref2)
        }
        for rp in removed_sub:
            rel = rp[len(pref1) :]
            ap = added_by_rel.get(rel)
            if ap is not None:
                consumed_removed.add(rp)
                consumed_added.add(ap)
        # Emit the root-level move (or a rename, see below).
        a1 = sections1.get(old_root, {})
        a2 = sections2.get(new_root, {})
        diffs = [
            AttrChange(name=k, old=a1.get(k, ""), new=a2.get(k, ""))
            for k in sorted(set(a1) | set(a2))
            if a1.get(k, "") != a2.get(k, "")
        ]
        # A rename is a change of the object's own path-deriving tag field
        # (tagName, subTagName, ...) that produced the path change, with no
        # other attribute change. A change of the object's own position while
        # keeping its tag (re-parenting) is a genuine MOVED.
        is_rename = len(diffs) == 1 and diffs[0].name in _PATH_TAG_FIELDS
        label = _object_label(old_root, a1) or _object_label(new_root, a2)
        if is_rename:
            # The path changed *because* the tag changed -> a rename, i.e. a
            # single MODIFIED of the tag field.
            renamed_pairs.append((label, _object_label(new_root, a2)))
            changes.append(
                HighLevelChange(
                    type=HLCType.MODIFIED,
                    object_id=label,
                    element=new_root,
                    attr_changes=diffs,
                )
            )
        else:
            changes.append(
                HighLevelChange(
                    type=HLCType.MOVED,
                    object_id=label,
                    element=new_root,
                    old_path=old_root,
                    new_path=new_root,
                    attr_changes=diffs,
                )
            )

    # --- REWIRED: piping endpoints whose target object changed ---
    # Must run before REMOVED/ADDED so the flat CONNECTIONS records for a
    # rewired segment can be suppressed (they are the same event).
    ref_common = paths1 & paths2
    for path in sorted(ref_common):
        if not _is_reference_section(path):
            continue
        pid1 = proteus1.get(path)
        pid2 = proteus2.get(path)
        if pid1 and pid2 and pid1 != pid2:
            parent = path.rsplit(".", 1)[0] if "." in path else path
            seg_attrs = sections2.get(parent, {})
            seg_label = (
                seg_attrs.get("segmentNumber")
                or seg_attrs.get("lineNumber")
                or parent.rsplit(".", 1)[-1]
            )
            endpoint = path.rsplit(".", 1)[-1]
            rewired_segs.add(_segment_key(parent, sections2))
            changes.append(
                HighLevelChange(
                    type=HLCType.REWIRED,
                    object_id=seg_label,
                    element=parent,
                    attr_changes=[AttrChange(name=endpoint, old=pid1, new=pid2)],
                )
            )

    # --- REMOVED / ADDED: remaining unmatched definition paths ---
    # CONNECTIONS records for a segment already reported as REWIRED are the
    # same event in flat form; suppress them. The same holds for a rename:
    # re-keying an endpoint's tag name rewrites a connection's section path,
    # so the old and new records are the same connection (see _is_rekeyed).
    def _map_endpoint(ep: str, old_e: str, new_e: str) -> str:
        """Map an endpoint label across a single rename. If it sits on the
        old tag, return it on the new tag; if on the new tag, on the old;
        otherwise leave it unchanged."""
        if ep.startswith(old_e) and not ep.startswith(new_e):
            return new_e + ep[len(old_e) :]
        if ep.startswith(new_e) and not ep.startswith(old_e):
            return old_e + ep[len(new_e) :]
        return ep

    def _is_rekeyed(attrs: dict[str, str], other_defs: set[tuple[str, str]]) -> bool:
        """True if a CONNECTIONS record merely reflects a rename: mapping each
        endpoint across every rename changes exactly one endpoint (the other
        is untouched) and the resulting (FROM, TO) is present on the other
        side. That means the record was only re-keyed, so it is the same
        connection as its counterpart, not a separate add/remove."""
        frm = attrs.get("FROM", "")
        to = attrs.get("TO", "")
        for old_tag, new_tag in renamed_pairs:
            old_e, new_e = old_tag + ".", new_tag + "."
            affected = (frm != _map_endpoint(frm, old_e, new_e)) + (
                to != _map_endpoint(to, old_e, new_e)
            )
            if affected == 1:
                mapped = (
                    _map_endpoint(frm, old_e, new_e),
                    _map_endpoint(to, old_e, new_e),
                )
                if mapped in other_defs:
                    return True
        return False

    added_conn = {
        (sections2[p].get("FROM", ""), sections2[p].get("TO", ""))
        for p in added_defs
        if p.startswith("CONNECTIONS.")
    }
    removed_conn = {
        (sections1[p].get("FROM", ""), sections1[p].get("TO", ""))
        for p in removed_defs
        if p.startswith("CONNECTIONS.")
    }

    for path in sorted(removed_defs):
        if path in consumed_removed:
            continue
        if (
            path.startswith("CONNECTIONS.")
            and (sections1[path].get("NETWORK"), sections1[path].get("SEGMENT")) in rewired_segs
        ):
            continue
        if path.startswith("CONNECTIONS.") and _is_rekeyed(sections1[path], added_conn):
            continue
        attrs = sections1.get(path, {})
        label = _object_label(path, attrs)
        changes.append(
            HighLevelChange(
                type=HLCType.REMOVED,
                object_id=label,
                element=path,
                old_path=path,
            )
        )

    for path in sorted(added_defs):
        if path in consumed_added or path in matched_new:
            continue
        if (
            path.startswith("CONNECTIONS.")
            and (sections2[path].get("NETWORK"), sections2[path].get("SEGMENT")) in rewired_segs
        ):
            continue
        if path.startswith("CONNECTIONS.") and _is_rekeyed(sections2[path], removed_conn):
            continue
        attrs = sections2.get(path, {})
        label = _object_label(path, attrs)
        changes.append(
            HighLevelChange(
                type=HLCType.ADDED,
                object_id=label,
                element=path,
                new_path=path,
            )
        )

    return changes


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------


def format_semantic_diff(
    changes: list[HighLevelChange],
    file1: str | Path,
    file2: str | Path,
) -> str:
    """Produce a human-readable report of high-level changes."""
    lines = [
        f"--- {file1}",
        f"+++ {file2}",
        f"# semantic: {len(changes)} high-level change(s)",
    ]

    order = [
        HLCType.ADDED,
        HLCType.REMOVED,
        HLCType.MODIFIED,
        HLCType.MOVED,
        HLCType.REWIRED,
    ]
    for hlc in order:
        group = [c for c in changes if c.type == hlc]
        if not group:
            continue
        lines.append(f"\n== {hlc.value.upper()} ({len(group)}) ==")
        for c in group:
            lines.append(f"  {c.summary()}")

    if not changes:
        lines.append("\n(no semantic changes)")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def hlc_agg(file1: str | Path, file2: str | Path) -> list[HighLevelChange]:
    """
    Hensel's hlcAgg: aggregate atomic add/delete sets into high-level changes.

    Main entry point for the semantic diff.
    """
    return semantic_diff(file1, file2)
