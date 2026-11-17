"""Immutable statute context and explicit replay state for the Finnish pipeline.

``StatuteContext`` — immutable, constructed once per statute, never mutated.
``ReplayState``   — the fold accumulator; replaced (not mutated) on each op.
``ReplayResult``  — immutable return type of replay_xml; wraps typed replay
                    products while remaining drop-in compatible with the old
                    XMLStatute-like API.
"""
from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar
from collections.abc import Mapping

import lxml.etree as etree

from lawvm.contracts import to_wire_jsonable
from lawvm.core.compile_metadata import compute_strict_profile_fingerprint
from lawvm.core.compile_result import CompileVerdict, StrictProfile
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.phase_result import Finding
from lawvm.core.source_read_result import SourceReadResult, SourceReadUnavailable
from lawvm.core.stage_result import AuthoritySurface, CoverageCertificate, StageResult
from lawvm.core import tree_ops as _tops
from lawvm.core.tree_ops import LabelIndex, Path, build_label_index, normalized_label_key
from lawvm.core.indexed_tree_snapshot import IndexedTreeSnapshot, SnapshotEntry, SnapshotLookup
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.xml_ir import fi_xml_to_ir_node, detect_unnumbered_paragraph_peers, detect_label_eid_divergence
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandSourceCrosswalkSink,
    FinlandSourcePhysicalOccurrenceProfile,
    FinlandSourceRevisionPhysicalOccurrence,
)
from lawvm.xml_ingest import _IngestSink
from lawvm.finland.source_normalize import (
    SourceNormalizationProfile,
    normalize_source_ir,
    strip_native_source_positional_witnesses,
)
from lawvm.finland.projection_rows import (
    FindingProjectionRow,
    projection_rows as _projection_rows,
)
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.scoped_section_resolver import find_scoped_section_path

if TYPE_CHECKING:
    from lawvm.core.source_read_result import SourceReadResult
    from lawvm.core.cnf_replay_dossier import CNFReplayDossier
    from lawvm.core.compile_facade import CompileDossier
    from lawvm.core.semantic_types import SourceNormalizationFact
    from lawvm.core.timeline import Timelines
    from lawvm.finland.source_history_qualification import (
        FiReplaySourceHistoryQualification,
    )
    from lawvm.finland.expression_lane import FinlandExpressionSourcePair
    from lawvm.finland.replay_products import ReplayProducts
    from lawvm.replay_adjudication import SourceAdjudication
    from lawvm.finland.payload_normalize import ElaborationObservation
    from lawvm.finland.statute_id import FiBaseWorkIdentityBinding

from lawvm.core.compile_views import source_pathology_rows_from_findings
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.replay_products import FiSourceCompilationProduct
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

_FI_REPLAY_RUN_SUBJECT_SCHEMA = "lawvm.fi.replay_run_subject.v2"
_FI_REPLAY_RUN_SUBJECT_DOMAIN = "fi.replay_run_subject.v2"
_FI_REPLAY_RUN_ACCOUNT_SCHEMA = "lawvm.fi.replay_run_account.v2"
_FI_REPLAY_RUN_ACCOUNT_DOMAIN = "fi.replay_run_account.v2"

# ---------------------------------------------------------------------------
# Base observation collection helpers
# ---------------------------------------------------------------------------

def _collect_base_observations(ir: IRNode, statute_id: str) -> tuple["ElaborationObservation", ...]:
    """Walk base IR and collect observations from detection helpers.

    Detects:
    - BASE_UNNUMBERED_PARAGRAPH_PEER: unnumbered paragraphs with numbered siblings
    - LABEL_EID_DIVERGENCE: label/eId mismatches in paragraphs
    """
    from lawvm.finland.payload_normalize import ElaborationObservation

    observations: list["ElaborationObservation"] = []

    def _walk_sections(node: IRNode, section_path: str = "") -> None:
        """Recursively walk IR tree looking for sections and their subsections."""
        if node.kind == IRNodeKind.SECTION:
            section_label = str(node.label) if node.label is not None else "?"
            new_path = f"section:{section_label}"
            # Look for subsections in this section
            for subsec in node.children:
                if subsec.kind == IRNodeKind.SUBSECTION:
                    subsec_label = str(subsec.label) if subsec.label is not None else "?"
                    subsec_path = f"{new_path}/subsection:{subsec_label}"
                    _check_subsection(subsec, subsec_path)

        # Recurse into children
        for child in node.children:
            _walk_sections(child, section_path)

    def _check_subsection(subsec: IRNode, subsec_path: str) -> None:
        """Check a subsection for unnumbered peer and label/eId divergences."""
        # Check for unnumbered paragraph peers
        violations = detect_unnumbered_paragraph_peers(subsec, subsec_path)
        for eId, intro_text, preceding, following in violations:
            observations.append(
                ElaborationObservation(
                    kind="BASE_UNNUMBERED_PARAGRAPH_PEER",
                    stage="base_source_analysis",
                    detail={
                        "section_address": subsec_path,
                        "eId": eId,
                        "intro_excerpt": intro_text,
                        "preceding_numbered_eIds": preceding,
                        "following_numbered_eIds": following,
                    }
                )
            )

        # Check for label/eId divergences
        divergences = detect_label_eid_divergence(subsec, subsec_path)
        for label, eId in divergences:
            observations.append(
                ElaborationObservation(
                    kind="LABEL_EID_DIVERGENCE",
                    stage="base_source_analysis",
                    detail={
                        "section_address": subsec_path,
                        "label": str(label),
                        "eId": eId,
                    }
                )
            )

    _walk_sections(ir)
    return tuple(observations)


def _base_issue_date_iso(tree: etree._Element) -> str:
    for name in ("dateIssued", "datePublished", "dateIssuedGenerated"):
        for el in tree.findall('.//{*}FRBRdate'):
            if el.get("name") != name:
                continue
            raw = el.get("date") or ""
            try:
                return date.fromisoformat(raw).isoformat()
            except ValueError:
                continue
    return ""


# ---------------------------------------------------------------------------
# StatuteContext — immutable context bag, built once from base XML
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class StatuteContext:
    """Immutable context for a statute being replayed.

    Constructed once from the base XML bytes.  Never changes during replay.
    Passed as read-only context to every pipeline function that needs to know
    "what did the original statute look like?" (e.g. kumotaan placeholder
    decisions that compare against the original section list).

    Fields
    ------
    id : str
        Statute identifier, e.g. "2002/738".
    title : str
        Human-readable title from docTitle element.
    base_ir : IRNode
        Original body IR before any amendments.  Immutable — no function
        should mutate this.  Replay code should rebuild a new tree when it
        needs to branch, not copy this baseline defensively.
    base_xml_bytes : bytes
        Source XML bytes for the operation/metadata identity of the base
        statute.  In a paired expression lane this is the FI operation
        expression; it is deliberately not a merged FI/SV document.
    base_body_xml_bytes : bytes | None
        XML bytes for the body expression that owns ``base_ir``.  The native
        FI lane stores the same bytes as ``base_xml_bytes``.  A paired
        expression lane stores the normalized payload expression here while
        retaining the operation expression in ``base_xml_bytes``.
    """
    id: str
    title: str
    base_ir: IRNode
    base_xml_bytes: bytes
    base_body_xml_bytes: bytes | None = None
    base_observations: tuple["ElaborationObservation", ...] = field(default_factory=tuple)
    source_normalization_facts: tuple["SourceNormalizationFact", ...] = field(default_factory=tuple)
    issue_date: str = ""
    work_identity_binding: "FiBaseWorkIdentityBinding | None" = None
    # Witnessed XML→IR ingest observations + token-partition coverage gathered
    # while parsing the base XML on the production path. Mirrors the metadata
    # channel IRStatute carries for xml_body_to_ir: only populated when the
    # ingest actually dropped a child / guessed a positional label / repaired
    # structure, so a clean parse leaves this an empty mapping.
    ingest_metadata: Mapping[str, Any] = field(default_factory=dict)
    # Parsed attachment-PDF content (each entry an AttachmentIRSupplement
    # carrying the PDF→IRNode tree). Built post-from_xml by
    # ``prepare_replay_plan`` (the corpus-store-aware builder) from
    # ``<a href="media/N.pdf">`` links in the consolidated source XML +
    # ``corpus.read_attachment_media``. Default empty tuple preserves the
    # ``StatuteContext.from_xml`` call sites that do not extract attachments
    # (e.g. tests, amendment-only builders) — the supplements are an
    # opt-in enrichment set, not load-bearing for correctness of the body
    # replay fold. Per SDOC-13 projections include attachments unless scoped
    # out (``lawvm show --no-attachments``).
    attachment_supplements: tuple = field(default_factory=tuple)
    # Detached source-plane observations are opt-in and remain empty on the
    # incumbent replay route.  They are never copied into IR attrs or legal
    # identity carriers.
    source_revision_physical_occurrences: tuple[
        FinlandSourceRevisionPhysicalOccurrence, ...
    ] = field(default_factory=tuple)

    @classmethod
    def from_xml(
        cls,
        xml_bytes: bytes,
        label_postprocessor=None,
        *,
        normalization_profile: SourceNormalizationProfile = SourceNormalizationProfile.NATIVE_FINLEX,
        source_revision_physical_occurrences: tuple[
            FinlandSourceRevisionPhysicalOccurrence, ...
        ] = (),
        source_physical_occurrence_profile: FinlandSourcePhysicalOccurrenceProfile | None = None,
    ) -> "StatuteContext":
        """Construct a StatuteContext by parsing base XML bytes.

        Parameters
        ----------
        xml_bytes:
            Raw AKN XML for the base statute.
        label_postprocessor:
            Optional callable passed to ``xml_to_ir_node`` to normalise
            Finnish section labels (trailing periods, section signs, etc.).
            If None, labels are used as-is.
        """
        tree = parse_corpus_xml(xml_bytes)
        return cls._from_source_trees(
            metadata_tree=tree,
            body_tree=tree,
            metadata_xml_bytes=xml_bytes,
            body_xml_bytes=xml_bytes,
            label_postprocessor=label_postprocessor,
            normalization_profile=normalization_profile,
            source_revision_physical_occurrences=source_revision_physical_occurrences,
            source_physical_occurrence_profile=source_physical_occurrence_profile,
        )

    @classmethod
    def from_xml_with_body_source(
        cls,
        metadata_xml_bytes: bytes,
        body_xml_bytes: bytes,
        label_postprocessor=None,
        *,
        normalization_profile: SourceNormalizationProfile = SourceNormalizationProfile.NATIVE_FINLEX,
        source_revision_physical_occurrences: tuple[
            FinlandSourceRevisionPhysicalOccurrence, ...
        ] = (),
        source_physical_occurrence_profile: FinlandSourcePhysicalOccurrenceProfile | None = None,
    ) -> "StatuteContext":
        """Build a context from separate metadata and operative body sources.

        This is the explicit source waist for paired Finlex expressions.  The
        metadata/identity source and the body source are parsed independently;
        no synthetic document is allowed to become the semantic owner merely
        because callers want one XML value.  ``base_xml_bytes`` remains the
        metadata source for identity/attachment consumers, while
        ``base_body_xml_bytes`` is the source used by body-only XML fallbacks.
        """

        metadata_tree = parse_corpus_xml(metadata_xml_bytes)
        body_tree = parse_corpus_xml(body_xml_bytes)
        return cls._from_source_trees(
            metadata_tree=metadata_tree,
            body_tree=body_tree,
            metadata_xml_bytes=metadata_xml_bytes,
            body_xml_bytes=body_xml_bytes,
            label_postprocessor=label_postprocessor,
            normalization_profile=normalization_profile,
            source_revision_physical_occurrences=source_revision_physical_occurrences,
            source_physical_occurrence_profile=source_physical_occurrence_profile,
        )

    @classmethod
    def _from_source_trees(
        cls,
        *,
        metadata_tree: etree._Element,
        body_tree: etree._Element,
        metadata_xml_bytes: bytes,
        body_xml_bytes: bytes,
        label_postprocessor=None,
        normalization_profile: SourceNormalizationProfile = SourceNormalizationProfile.NATIVE_FINLEX,
        source_revision_physical_occurrences: tuple[
            FinlandSourceRevisionPhysicalOccurrence, ...
        ] = (),
        source_physical_occurrence_profile: FinlandSourcePhysicalOccurrenceProfile | None = None,
    ) -> "StatuteContext":
        """Construct the immutable context from already-separated sources."""

        # Extract id
        num_el = metadata_tree.find(".//{*}docNumber")
        sid = num_el.text.strip() if num_el is not None else "0/0"
        # Extract title
        title_el = metadata_tree.find(".//{*}docTitle")
        title = (
            etree.tostring(title_el, method="text", encoding="unicode").strip()
            if title_el is not None
            else "Unknown"
        )
        if (
            source_physical_occurrence_profile is not None
            and source_revision_physical_occurrences
        ):
            raise ValueError(
                "source physical occurrence profile and prebuilt sidecars are mutually exclusive"
            )
        crosswalk_sink = (
            FinlandSourceCrosswalkSink(
                raw_bytes=body_xml_bytes,
                profile=source_physical_occurrence_profile,
            )
            if source_physical_occurrence_profile is not None
            else None
        )
        # Build base IR: raw parse then explicit source normalization phase.
        body_el = body_tree.find(".//{*}body")
        if body_el is None:
            body_el = body_tree
        # Thread an ingest sink through the production parse so the XML→IR
        # boundary's silent drops/guesses (dropped childless unknown elements,
        # positional-label assignment, structural-repair re-parenting/merges)
        # are witnessed on the real FI path, not only in xml_body_to_ir.
        sink = _IngestSink()
        raw_ir = fi_xml_to_ir_node(
            body_el,
            label_postprocessor,
            sink,
            preserve_positional_label_witness=(
                normalization_profile is SourceNormalizationProfile.EXPRESSION_PAYLOAD
            ),
            source_crosswalk_sink=crosswalk_sink,
        )
        # Emit base statute observations on the RAW (pre-normalization) IR so
        # that unnumbered paragraph peers are still present in the tree when
        # detect_unnumbered_paragraph_peers runs.  After normalize_source_ir,
        # the sub_clause_with_list reparenting pass (step 8.5) removes those
        # peers from the tree, which would otherwise cause the observation to
        # silently miss them (T1b wiring gap).
        base_observations = _collect_base_observations(raw_ir, sid)
        base_ir, norm_facts = normalize_source_ir(
            raw_ir,
            sid,
            profile=normalization_profile,
        )
        if normalization_profile is SourceNormalizationProfile.NATIVE_FINLEX:
            # Native parser-order labels remain available on the raw/source
            # carrier and ingest observations, but the StatuteContext base IR
            # is the legal-state waist.  Do not let source-order evidence
            # become node identity or replay-state hash input.
            base_ir = strip_native_source_positional_witnesses(base_ir)
        physical_occurrences = (
            crosswalk_sink.finalize(base_ir)
            if crosswalk_sink is not None
            else tuple(source_revision_physical_occurrences)
        )
        # Fold the witnessed ingest observations + coverage into a metadata
        # channel mirroring IRStatute.metadata. Published only when non-empty so
        # a clean parse does not dirty the context for the common case.
        ingest_metadata: dict[str, Any] = {}
        if sink.observations:
            ingest_metadata["xml_ingest_observations"] = tuple(
                obs.as_dict() for obs in sink.observations
            )
        if sink.coverage.dropped:
            ingest_metadata["xml_ingest_coverage"] = sink.coverage.as_dict()
        return cls(
            id=sid,
            title=title,
            base_ir=base_ir,
            base_xml_bytes=metadata_xml_bytes,
            base_body_xml_bytes=body_xml_bytes,
            base_observations=base_observations,
            source_normalization_facts=tuple(norm_facts),
            issue_date=_base_issue_date_iso(metadata_tree),
            ingest_metadata=ingest_metadata,
            source_revision_physical_occurrences=physical_occurrences,
        )

    @property
    def operative_body_xml_bytes(self) -> bytes:
        """Return the XML source that owns ``base_ir`` and body fallbacks."""

        return (
            self.base_body_xml_bytes
            if self.base_body_xml_bytes is not None
            else self.base_xml_bytes
        )


# ---------------------------------------------------------------------------
# ReplayState — fold accumulator, replaced not mutated
# ---------------------------------------------------------------------------

_PROVISION_INDEXED_KINDS: frozenset[str] = frozenset({"section", "chapter", "part"})


def _collect_provision_index_entries(node: IRNode, path: Path) -> LabelIndex:
    index: LabelIndex = {}

    def _walk(current: IRNode, current_path: Path) -> None:
        kind = current.kind.value
        if current.label and kind in _PROVISION_INDEXED_KINDS:
            key = (kind, normalized_label_key(current.label))
            index.setdefault(key, []).append(current_path)
            if kind == "section":
                return
        for child in current.children:
            child_path = current_path + ((child.kind.value, child.label or ""),)
            _walk(child, child_path)

    _walk(node, path)
    return index


def _subtree_insertion_positions_by_key(
    tree: IRNode,
    subtree_path: Path,
    wanted_keys: frozenset[tuple[str, str]],
) -> tuple[dict[tuple[str, str], int], bool]:
    counts = {key: 0 for key in wanted_keys}
    insertion_positions: dict[tuple[str, str], int] = {}
    found_subtree = False

    def _walk(current: IRNode, current_path: Path) -> None:
        nonlocal found_subtree
        if current_path == subtree_path:
            found_subtree = True
            for key, count in counts.items():
                insertion_positions.setdefault(key, count)
            return
        kind = current.kind.value
        if current.label and kind in _PROVISION_INDEXED_KINDS:
            key = (kind, normalized_label_key(current.label))
            if key in counts:
                counts[key] += 1
        for child in current.children:
            child_path = current_path + ((child.kind.value, child.label or ""),)
            _walk(child, child_path)

    _walk(tree, ())
    return insertion_positions, found_subtree


def _replace_provision_index_subtree(
    *,
    tree: IRNode,
    new_tree: IRNode,
    provision_index: LabelIndex,
    subtree_path: Path,
    old_subtree: IRNode,
    new_subtree: IRNode,
) -> LabelIndex | None:
    old_entries = _collect_provision_index_entries(old_subtree, subtree_path)
    new_subtree_path = subtree_path[:-1] + ((new_subtree.kind.value, new_subtree.label or ""),)
    new_entries = _collect_provision_index_entries(new_subtree, new_subtree_path)
    changed_keys = frozenset(old_entries.keys() | new_entries.keys())
    if not changed_keys:
        return provision_index

    next_index: LabelIndex = {}
    first_removed_index: dict[tuple[str, str], int] = {}
    for key, paths in provision_index.items():
        if key not in changed_keys:
            next_index[key] = paths
            continue
        old_path_set = set(old_entries[key] if key in old_entries else ())
        if not old_path_set:
            next_index[key] = list(paths)
            continue
        kept: list[Path] = []
        for path in paths:
            if path in old_path_set:
                first_removed_index.setdefault(key, len(kept))
            else:
                kept.append(path)
        if kept:
            next_index[key] = kept
        elif key in new_entries:
            next_index[key] = []

    new_only_keys = frozenset(
        key
        for key in new_entries
        if key not in first_removed_index and key in provision_index
    )
    insertion_positions: dict[tuple[str, str], int] = {}
    if new_only_keys:
        insertion_positions, found_subtree = _subtree_insertion_positions_by_key(
            tree,
            subtree_path,
            new_only_keys,
        )
        if not found_subtree:
            return None

    for key, new_paths in new_entries.items():
        existing = list(next_index[key] if key in next_index else ())
        insert_at = first_removed_index.get(key)
        if insert_at is None:
            insert_at = insertion_positions.get(key, len(existing))
        next_index[key] = existing[:insert_at] + list(new_paths) + existing[insert_at:]

    updated_index = {key: paths for key, paths in next_index.items() if paths}
    if not _changed_provision_index_paths_resolve(
        new_tree,
        replacement_path=new_subtree_path,
        replacement_entries=new_entries,
    ):
        return None
    return updated_index


def _changed_provision_index_paths_resolve(
    tree: IRNode,
    *,
    replacement_path: Path,
    replacement_entries: LabelIndex,
) -> bool:
    """Validate an index splice without re-resolving every unchanged path.

    ``provision_index`` was valid for the old immutable tree, and the tree
    operation replaces exactly one subtree at ``replacement_path``.  Therefore
    every retained path outside that subtree remains valid by construction;
    the newly collected paths are already proved by the source subtree walk.
    One root lookup catches a failed/misaligned replacement, while the prefix
    check prevents a malformed collected path from crossing the replacement
    boundary.  This preserves the old fail-closed fallback without an O(N)
    resolver pass over the entire index for every write.
    """
    if _tops.resolve(tree, replacement_path) is None:
        return False
    prefix_length = len(replacement_path)
    for paths in replacement_entries.values():
        for path in paths:
            if path[:prefix_length] != replacement_path:
                return False
    return True

@dataclass
class ReplayState:
    """Current state of the replay tree.

    ``with_ir(new_ir)`` returns a new ``ReplayState`` with the updated IR and
    a cleared index (recomputed lazily on the next lookup).  The old state
    remains valid — this enables checkpointing and diffing.

    Convention: functions that change the tree return a new ``ReplayState``
    via ``with_ir``.  Direct assignment ``state.ir = x`` is disallowed by
    convention (not enforced by the type system — see spec Non-goals).
    """
    ir: IRNode
    revision: int = 0
    _index: LabelIndex | None = field(default=None, repr=False)
    _provision_index: LabelIndex | None = field(default=None, repr=False)
    _duplicate_section_labels: set[str] | None = field(default=None, repr=False)
    _section_path_cache: dict[tuple[str, str | None, str | None], Path | None] | None = field(default=None, repr=False)
    _resolve_cache: dict[Path, IRNode | None] | None = field(
        default=None,
        repr=False,
    )
    _indexed_snapshot: IndexedTreeSnapshot | None = field(
        default=None,
        repr=False,
    )

    def with_ir(
        self,
        new_ir: IRNode,
        *,
        preserve_provision_index: bool = False,
    ) -> "ReplayState":
        """Return a new ReplayState with updated IR.

        `preserve_provision_index=True` is only safe when the update cannot
        change section/chapter/part labels or their paths.
        """
        return ReplayState(
            ir=new_ir,
            revision=self.revision + 1,
            _provision_index=self._provision_index if preserve_provision_index else None,
            _duplicate_section_labels=(
                self._duplicate_section_labels if preserve_provision_index else None
            ),
            _section_path_cache=(
                self._section_path_cache if preserve_provision_index else None
            ),
            # A no-op transition may hand the exact immutable root through.
            # Keep its derived snapshot in that case; a new root still
            # invalidates it and remains lazy as before.
            _indexed_snapshot=(self._indexed_snapshot if new_ir is self.ir else None),
        )

    def with_replaced_provision_subtree_index(
        self,
        new_ir: IRNode,
        *,
        path: Path,
        old_subtree: IRNode,
        new_subtree: IRNode,
    ) -> "ReplayState":
        """Return a new state with a provision index updated for one subtree replacement.

        This is only for exact same-path subtree replacement. Section-path and
        duplicate-label caches are invalidated because the replacement can add,
        remove, or relabel indexed provisions under that path.
        """
        if self._provision_index is None or not path:
            return self.with_ir(new_ir)
        next_index = _replace_provision_index_subtree(
            tree=self.ir,
            new_tree=new_ir,
            provision_index=self._provision_index,
            subtree_path=path,
            old_subtree=old_subtree,
            new_subtree=new_subtree,
        )
        if next_index is None:
            return self.with_ir(new_ir)
        return ReplayState(
            ir=new_ir,
            revision=self.revision + 1,
            _provision_index=next_index,
            _duplicate_section_labels=None,
            _section_path_cache=None,
            _indexed_snapshot=(self._indexed_snapshot if new_ir is self.ir else None),
        )

    @property
    def snapshot_rev(self) -> int:
        """Compatibility alias for elaboration snapshot freshness."""
        return self.revision

    @property
    def index(self) -> LabelIndex:
        """Lazy label index.  Built on first access, invalidated by with_ir."""
        if self._index is None:
            self._index = build_label_index(self.ir)
        return self._index

    @property
    def provision_index(self) -> LabelIndex:
        """Lazy sparse index for section/chapter/part lookups only."""
        if self._provision_index is None:
            self._provision_index = _tops.build_provision_label_index(
                self.ir,
                indexed_kinds=_PROVISION_INDEXED_KINDS,
            )
        return self._provision_index

    @property
    def indexed_snapshot(self) -> IndexedTreeSnapshot:
        """Return the opt-in indexed shadow for this immutable state.

        The ordinary replay path continues to use its established sparse
        provision index.  This shadow is a rebuildable acceleration surface for
        measured experiments and parity checks; it is invalidated on every new
        IR root and never carries replay authority.
        """

        if self._indexed_snapshot is None:
            self._indexed_snapshot = IndexedTreeSnapshot.build(self.ir)
        return self._indexed_snapshot

    def indexed_lookup(self, address: LegalAddress) -> SnapshotLookup:
        """Resolve one exact address through the duplicate-aware snapshot."""

        return self.indexed_snapshot.lookup(address)

    def indexed_find_all(
        self,
        kind: str,
        label: str,
        *,
        parent: LegalAddress | None = None,
    ) -> tuple[SnapshotEntry, ...]:
        """Return duplicate-preserving indexed candidates in source order."""

        return self.indexed_snapshot.find_all(kind, label, parent=parent)

    def _drop_provision_lookup_caches(self) -> None:
        self._provision_index = None
        self._duplicate_section_labels = None
        self._section_path_cache = None

    @property
    def duplicate_section_labels(self) -> set[str]:
        """Section labels that appear under more than one labeled chapter."""
        if self._duplicate_section_labels is None:
            counts: dict[str, set[str]] = {}

            def _collect(node: IRNode) -> None:
                if node.kind == IRNodeKind.CHAPTER and node.label:
                    for child in node.children:
                        if child.kind == IRNodeKind.SECTION and child.label:
                            counts.setdefault(child.label, set()).add(node.label)
                for child in node.children:
                    _collect(child)

            _collect(self.ir)
            self._duplicate_section_labels = {
                label for label, chapters in counts.items() if len(chapters) > 1
            }
        return self._duplicate_section_labels

    # ------------------------------------------------------------------
    # Lookup helpers — mirror XMLStatute.find_section / find_chapter etc.
    # ------------------------------------------------------------------

    def find(
        self,
        kind: str,
        label: str,
        scope_kind: str | None = None,
        scope_label: str | None = None,
    ) -> Path | None:
        """Return path to the first node matching (kind, label), or None."""
        if kind in _PROVISION_INDEXED_KINDS and (
            scope_kind is None or scope_kind in _PROVISION_INDEXED_KINDS
        ):
            label_index = self.provision_index
        else:
            label_index = self.index
        path = _tops.find(
            self.ir,
            kind,
            label,
            scope_kind=scope_kind,
            scope_label=scope_label,
            label_index=label_index,
        )
        if path is not None and self.resolve(path) is None and label_index is self._provision_index:
            self._drop_provision_lookup_caches()
            path = _tops.find(
                self.ir,
                kind,
                label,
                scope_kind=scope_kind,
                scope_label=scope_label,
                label_index=self.provision_index,
            )
            if path is not None and self.resolve(path) is None:
                return None
        return path

    def resolve(self, path: Path) -> IRNode | None:
        """Resolve a path once per immutable replay-state snapshot."""
        if self._resolve_cache is None:
            self._resolve_cache = {}
        elif path in self._resolve_cache:
            return self._resolve_cache[path]
        resolved = _tops.resolve(self.ir, path)
        self._resolve_cache[path] = resolved
        return resolved

    def find_node(
        self,
        kind: str,
        label: str,
        scope_kind: str | None = None,
        scope_label: str | None = None,
    ) -> IRNode | None:
        """Return the IRNode at (kind, label), or None."""
        path = self.find(kind, label, scope_kind=scope_kind, scope_label=scope_label)
        return self.resolve(path) if path is not None else None

    def find_section(
        self,
        sec_num: str,
        chapter_num: str | None = None,
        part_num: str | None = None,
    ) -> IRNode | None:
        """Convenience: find a section node by number, optionally scoped to chapter/part."""
        path = self.find_section_path(sec_num, chapter_num, part_num)
        return self.resolve(path) if path is not None else None

    def find_section_path(
        self,
        target_norm: str,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> Path | None:
        """Convenience: find path to a section by number, optionally scoped to chapter/part."""
        # FI part lookup treats Roman and Arabic labels as the same scope;
        # canonicalize only the cache key so equivalent probes share an entry
        # without changing the resolver arguments or its authority.
        cache_key = (
            target_norm,
            target_chapter,
            _norm_num_token(target_part) if target_part else None,
        )
        if self._section_path_cache is None:
            self._section_path_cache = {}
        elif cache_key in self._section_path_cache:
            cached_path = self._section_path_cache[cache_key]
            if cached_path is None or self.resolve(cached_path) is not None:
                return cached_path
            self._drop_provision_lookup_caches()
            self._section_path_cache = {}
        path = find_scoped_section_path(
            self.ir,
            target_section=target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
            provision_index=self.provision_index,
        )
        if path is not None and self.resolve(path) is None:
            self._drop_provision_lookup_caches()
            path = find_scoped_section_path(
                self.ir,
                target_section=target_norm,
                target_chapter=target_chapter,
                target_part=target_part,
                provision_index=self.provision_index,
            )
            if path is not None and self.resolve(path) is None:
                path = None
        if self._section_path_cache is None:
            self._section_path_cache = {}
        self._section_path_cache[cache_key] = path
        return path

    def find_chapter(self, chap_num: str) -> IRNode | None:
        """Convenience: find a chapter node by number."""
        return self.find_node("chapter", chap_num)

    def find_part(self, part_num: str) -> IRNode | None:
        """Convenience: find a part node by number."""
        return self.find_node("part", part_num)


# ---------------------------------------------------------------------------
# ReplayResult — immutable return type of replay_xml
# ---------------------------------------------------------------------------

_SKIP_NAMES = frozenset({'signatures', 'attachments', 'conclusions', 'omission'})


def _serialize_text_node(node: IRNode) -> str:
    """Recursive operative-body text extractor (no XMLStatute needed).

    For mixed-content nodes (nodes that have both .text and structured children,
    e.g. a content node with table children), both the own text and the children
    text are emitted.  This matches ``irnode_to_text`` semantics.
    """
    if node.kind == IRNodeKind.HCONTAINER and node.attrs.get("name") in _SKIP_NAMES:
        return ""
    if node.text and node.children:
        # Mixed-content node: emit own text AND children text
        parts = [node.text]
        parts.extend(_serialize_text_node(c) for c in node.children)
        return " ".join(p for p in parts if p)
    if node.text:
        return node.text
    return " ".join(p for p in (_serialize_text_node(c) for c in node.children) if p)


@dataclass(frozen=True)
class OracleSelectorInfo:
    """Provenance for the oracle selection decision on one replay call.

    Populated in ``replay_xml`` when an explicit ``oracle_selector`` was
    active and a cached consolidated artifact was used.  ``None`` on
    ``ReplayResult`` means no selector decision was made (default path,
    e.g. when corpus provides no cached artifacts or the default
    ``latest_cached_editorial`` was used without interesting candidates).
    Oracle selection is comparison-surface provenance. It is not a serving
    permit and never authorizes replay, materialization, or mutation.

    Fields
    ------
    selector_mode:
        The ConsolidatedSelectionMode value string that was requested by the
        caller, e.g. ``"bench_comparable"`` or ``"latest_cached_editorial"``.
    chosen_artifact_version:
        The embedded version tag (``YYYYMMNN`` string) of the selected
        artifact, e.g. ``"20211030"``.  Empty string if no artifact was
        chosen.
    tolerance_applied:
        True when the chosen artifact was accepted under the 180-day
        Finlex-ahead tolerance (Option Z) — i.e. the amendment's
        ordering_date was slightly after the artifact's ``dateConsolidated``
        but within 180 days.  The ``ORACLE_METADATA_COLLAPSED_DATES``
        warning in consolidated_store.py fires together with this flag.
    rejected_candidates:
        Version tags of artifacts that were screened out by the
        comparability filter (only relevant for BENCH_COMPARABLE mode).
        Empty tuple when all candidates passed or mode does not filter.
    """

    selector_mode: str = ""
    chosen_artifact_version: str = ""
    tolerance_applied: bool = False
    rejected_candidates: tuple[str, ...] = field(default_factory=tuple)
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False


class FiReplayRunComponent(StrEnum):
    """Finite component populations owned by one completed replay run."""

    SOURCE_READ = "source_read"
    SOURCE_PROGRAM = "source_program"
    REPLAY_FOLD = "replay_fold"
    PIT_INPUT = "pit_input"
    MATERIALIZATION = "materialization"
    FINDINGS = "findings"


class FiReplayComponentStatus(StrEnum):
    """Availability of one run component, distinct from legal-state authority."""

    AVAILABLE = "available"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class FiReplayRunStatus(StrEnum):
    """Whether every requested run component has an owned terminal."""

    COMPLETE = "complete"
    PARTIAL = "partial"


class FiStrictAssessmentStatus(StrEnum):
    """Strictness assessment availability, not an execution permit."""

    NOT_REQUESTED = "not_requested"
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class FiStrictExecutionStatus(StrEnum):
    """Execution/rollback ownership status for the strictness proposition."""

    NOT_REQUESTED = "not_requested"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class FiReplayRunSubject:
    """Exact replay request coordinates for the v2 subject commitment."""

    parent_id: str
    replay_mode: str
    as_of: str
    stop_before: str
    build_full_products: bool
    # ``None`` is retained as an explicit missing-request state.  A strict
    # receiving consumer must distinguish it from the producer's recorded
    # ``False`` rather than treating profile identity as a proxy for this
    # independent temporal request.
    strict_johto_temporal: bool | None = None

    def __post_init__(self) -> None:
        for field_name in ("parent_id", "replay_mode", "as_of", "stop_before"):
            value = getattr(self, field_name)
            if type(value) is not str:
                raise TypeError(f"FiReplayRunSubject.{field_name} must be text")
        if not self.parent_id.strip():
            raise ValueError("FiReplayRunSubject.parent_id must be non-empty")
        if not self.replay_mode.strip():
            raise ValueError("FiReplayRunSubject.replay_mode must be non-empty")
        if type(self.build_full_products) is not bool:
            raise TypeError("FiReplayRunSubject.build_full_products must be bool")
        if self.strict_johto_temporal is not None and type(self.strict_johto_temporal) is not bool:
            raise TypeError("FiReplayRunSubject.strict_johto_temporal must be bool or None")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": _FI_REPLAY_RUN_SUBJECT_SCHEMA,
            "parent_id": self.parent_id,
            "replay_mode": self.replay_mode,
            "as_of": self.as_of,
            "stop_before": self.stop_before,
            "build_full_products": self.build_full_products,
            "strict_johto_temporal": self.strict_johto_temporal,
        }

    @property
    def run_id(self) -> str:
        """Content identity of the request subject, never a mutation authority."""

        return leaf_hash(_FI_REPLAY_RUN_SUBJECT_DOMAIN, self.to_canonical_dict())


@dataclass(frozen=True, slots=True)
class FiReplayRunComponentAccount:
    """Typed availability and finite coverage for one run component."""

    component: FiReplayRunComponent
    status: FiReplayComponentStatus
    coverage: CoverageCertificate
    unavailable_reason: str = ""

    def __post_init__(self) -> None:
        if type(self.component) is not FiReplayRunComponent:
            raise TypeError("FiReplayRunComponentAccount.component must be exact enum")
        if type(self.status) is not FiReplayComponentStatus:
            raise TypeError("FiReplayRunComponentAccount.status must be exact enum")
        if type(self.coverage) is not CoverageCertificate:
            raise TypeError("FiReplayRunComponentAccount.coverage must be CoverageCertificate")
        if type(self.unavailable_reason) is not str:
            raise TypeError("FiReplayRunComponentAccount.unavailable_reason must be text")
        if self.status is FiReplayComponentStatus.UNAVAILABLE:
            if not self.unavailable_reason.strip():
                raise ValueError(
                    "unavailable run components require an explicit reason"
                )
        elif self.unavailable_reason:
            raise ValueError(
                "available or partial run components cannot carry unavailable_reason"
            )
        if (
            self.status is FiReplayComponentStatus.AVAILABLE
            and not self.coverage.is_partition()
        ):
            raise ValueError(
                "available run component coverage must be a total partition"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "component": self.component.value,
            "status": self.status.value,
            "coverage": {
                "unit": self.coverage.unit,
                "total": self.coverage.total,
                "owned": self.coverage.owned,
                "benign": self.coverage.benign,
                "residual": self.coverage.residual,
                "violation": self.coverage.violation,
                "totality_claimed": self.coverage.totality_claimed,
            },
            "unavailable_reason": self.unavailable_reason,
        }


@dataclass(frozen=True, slots=True)
class FiStrictAssessment:
    """Post-hoc strict assessment, explicitly separate from execution."""

    status: FiStrictAssessmentStatus
    profile_name: str | None
    verdict: CompileVerdict | None
    profile_fingerprint: str | None = None
    unavailable_reason: str = ""

    def __post_init__(self) -> None:
        if type(self.status) is not FiStrictAssessmentStatus:
            raise TypeError("FiStrictAssessment.status must be exact enum")
        if self.profile_name is not None and (
            type(self.profile_name) is not str or not self.profile_name.strip()
        ):
            raise TypeError("FiStrictAssessment.profile_name must be non-empty text or None")
        if self.verdict is not None and type(self.verdict) is not CompileVerdict:
            raise TypeError("FiStrictAssessment.verdict must be CompileVerdict or None")
        if self.profile_fingerprint is not None and (
            type(self.profile_fingerprint) is not str
            or not self.profile_fingerprint.strip()
        ):
            raise TypeError(
                "FiStrictAssessment.profile_fingerprint must be non-empty text or None"
            )
        if self.status is FiStrictAssessmentStatus.AVAILABLE:
            if (
                self.profile_name is None
                or self.profile_fingerprint is None
                or self.verdict is None
            ):
                raise ValueError(
                    "available strict assessment requires profile, fingerprint, and verdict"
                )
            if self.verdict.profile != self.profile_name:
                raise ValueError(
                    "strict assessment profile does not match verdict profile"
                )
            if self.unavailable_reason:
                raise ValueError("available strict assessment cannot carry a reason")
        elif self.status is FiStrictAssessmentStatus.NOT_REQUESTED:
            if (
                self.profile_name is not None
                or self.profile_fingerprint is not None
                or self.verdict is not None
            ):
                raise ValueError(
                    "not-requested strict assessment cannot carry profile, fingerprint, or verdict"
                )
            if self.unavailable_reason:
                raise ValueError("not-requested strict assessment cannot carry a reason")
        elif not self.unavailable_reason.strip():
            raise ValueError("unavailable strict assessment requires an explicit reason")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        verdict_payload: JsonValue | None = None
        if self.verdict is not None:
            verdict_payload = {
                "mode": self.verdict.mode,
                "profile": self.verdict.profile,
                "verdict_status": self.verdict.verdict_status,
                "barrier_codes": list(self.verdict.barrier_codes),
            }
        return {
            "status": self.status.value,
            "profile_name": self.profile_name,
            "profile_fingerprint": self.profile_fingerprint,
            "verdict": verdict_payload,
            "unavailable_reason": self.unavailable_reason,
        }


def _strict_profile_fingerprint(profile: StrictProfile) -> str:
    if type(profile) is not StrictProfile:
        raise TypeError("strict profile must be exact StrictProfile")
    return compute_strict_profile_fingerprint(profile)


@dataclass(frozen=True, slots=True)
class FiStrictExecutionAssessment:
    """Explicitly withheld strict-execution proposition."""

    status: FiStrictExecutionStatus
    unavailable_reason: str = ""

    def __post_init__(self) -> None:
        if type(self.status) is not FiStrictExecutionStatus:
            raise TypeError("FiStrictExecutionAssessment.status must be exact enum")
        if self.status is FiStrictExecutionStatus.UNAVAILABLE:
            if not self.unavailable_reason.strip():
                raise ValueError(
                    "unavailable strict execution requires an explicit reason"
                )
        elif self.unavailable_reason:
            raise ValueError(
                "not-requested strict execution cannot carry an unavailable reason"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "status": self.status.value,
            "unavailable_reason": self.unavailable_reason,
        }


def _coverage_projection(coverage: CoverageCertificate) -> dict[str, JsonValue]:
    return {
        "unit": coverage.unit,
        "total": coverage.total,
        "owned": coverage.owned,
        "benign": coverage.benign,
        "residual": coverage.residual,
        "violation": coverage.violation,
        "totality_claimed": coverage.totality_claimed,
    }


def _finding_projection(finding: Finding) -> dict[str, JsonValue]:
    return {
        "kind": finding.kind,
        "role": str(finding.role),
        "stage": finding.stage,
        "source_statute": finding.source_statute,
        "blocking": finding.blocking,
        "detail": (to_wire_jsonable(dict(finding.detail))),
    }


def _source_read_projection(result: "SourceReadResult") -> dict[str, JsonValue]:
    value_reason = ""
    if type(result.value) is SourceReadUnavailable:
        value_reason = result.value.reason
    authority = result.account.authority
    if type(authority) is not AuthoritySurface:
        raise TypeError("source-read account authority must be exact AuthoritySurface")
    if authority.authorization is not None:
        raise ValueError(
            "source-read account cannot carry execution authorization into run account"
        )
    source_admission: JsonValue = None
    if authority.source_admission is not None:
        source_admission = to_wire_jsonable(authority.source_admission.to_dict())
    return {
        "request_id": result.claim.request_id,
        "request_population_id": result.claim.request_population_id,
        "source_role": result.claim.source_role,
        "provider_profile_id": result.claim.provider_profile_id,
        "locator": result.claim.locator,
        "source_lane": result.claim.source_lane,
        "producer_id": result.producer.producer_id,
        "producer_revision": result.producer.producer_revision,
        "disposition": result.account.terminal_disposition.value,
        "value_reason": value_reason,
        "source_admission": source_admission,
        "witnesses": [
            to_wire_jsonable(witness.to_dict())
            for witness in result.account.evidence.witnesses
        ],
        "residuals": [
            {
                "kind": residual.kind,
                "reason": residual.reason,
                "scope": residual.scope,
                "source_unit_id": residual.source_unit_id,
                "char_start": residual.char_start,
                "char_end": residual.char_end,
                "text": residual.text,
                "blocking": residual.blocking,
            }
            for residual in result.account.residuals
        ],
        "findings": [_finding_projection(finding) for finding in result.account.findings],
        "coverage": _coverage_projection(result.account.coverage),
    }


@dataclass(frozen=True, slots=True)
class FiReplayRunAccount:
    """Completed-run v2 evidence account; it carries no mutation authority."""

    subject: FiReplayRunSubject
    source_read_results: "tuple[SourceReadResult, ...]"
    source_compilation: FiSourceCompilationProduct
    component_accounts: tuple[FiReplayRunComponentAccount, ...]
    findings: tuple[Finding, ...]
    strict_assessment: FiStrictAssessment
    strict_execution: FiStrictExecutionAssessment
    status: FiReplayRunStatus

    def __post_init__(self) -> None:
        if type(self.subject) is not FiReplayRunSubject:
            raise TypeError("FiReplayRunAccount.subject must be exact carrier")
        if type(self.source_read_results) is not tuple or not all(
            type(item) is SourceReadResult for item in self.source_read_results
        ):
            raise TypeError(
                "FiReplayRunAccount.source_read_results must contain exact SourceReadResult records"
            )
        source_request_ids = tuple(
            item.claim.request_id for item in self.source_read_results
        )
        if len(set(source_request_ids)) != len(source_request_ids):
            raise ValueError(
                "FiReplayRunAccount.source_read_results must contain one row per request id"
            )
        if type(self.source_compilation) is not FiSourceCompilationProduct:
            raise TypeError(
                "FiReplayRunAccount.source_compilation must be exact FiSourceCompilationProduct"
            )
        if type(self.component_accounts) is not tuple or not all(
            type(item) is FiReplayRunComponentAccount
            for item in self.component_accounts
        ):
            raise TypeError(
                "FiReplayRunAccount.component_accounts must contain exact component accounts"
            )
        expected_components = tuple(FiReplayRunComponent)
        actual_components = tuple(item.component for item in self.component_accounts)
        if actual_components != expected_components:
            raise ValueError(
                "FiReplayRunAccount.component_accounts must contain each component in canonical order"
            )
        if type(self.findings) is not tuple or not all(
            type(item) is Finding for item in self.findings
        ):
            raise TypeError("FiReplayRunAccount.findings must contain exact Finding records")
        if type(self.strict_assessment) is not FiStrictAssessment:
            raise TypeError("FiReplayRunAccount.strict_assessment must be exact carrier")
        if type(self.strict_execution) is not FiStrictExecutionAssessment:
            raise TypeError("FiReplayRunAccount.strict_execution must be exact carrier")
        if type(self.status) is not FiReplayRunStatus:
            raise TypeError("FiReplayRunAccount.status must be exact enum")

    @property
    def replay_authorized(self) -> bool:
        """Evidence-plane firewall: a run account cannot authorize mutation."""

        return False

    @property
    def authorizes_mutation(self) -> bool:
        return False

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": _FI_REPLAY_RUN_ACCOUNT_SCHEMA,
            "subject": self.subject.to_canonical_dict(),
            "source_read_results": [
                _source_read_projection(result) for result in self.source_read_results
            ],
            "source_compilation": [
                {
                    "amendment_id": stage.amendment_id,
                    "coverage": _coverage_projection(stage.stage.coverage),
                    "residual_count": len(stage.stage.residuals),
                    "finding_count": len(stage.stage.findings),
                }
                for stage in self.source_compilation.stages
            ],
            "component_accounts": [
                account.to_canonical_dict() for account in self.component_accounts
            ],
            "findings": [_finding_projection(finding) for finding in self.findings],
            "strict_assessment": self.strict_assessment.to_canonical_dict(),
            "strict_execution": self.strict_execution.to_canonical_dict(),
            "status": self.status.value,
            "replay_authorized": False,
        }

    @property
    def account_root(self) -> str:
        return leaf_hash(_FI_REPLAY_RUN_ACCOUNT_DOMAIN, self._body())

    def recompute_account_root(self) -> str:
        return self.account_root

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        body = self._body()
        body["account_root"] = self.account_root
        return body

    def with_strict_verdict(
        self,
        *,
        profile: StrictProfile,
        verdict: CompileVerdict,
    ) -> "FiReplayRunAccount":
        """Attach the compile owner’s post-hoc verdict without adding authority."""

        if type(profile) is not StrictProfile:
            raise TypeError("profile must be exact StrictProfile")
        if type(verdict) is not CompileVerdict:
            raise TypeError("verdict must be exact CompileVerdict")
        if verdict.profile != profile.name:
            raise ValueError("strict verdict profile differs from supplied profile")
        return replace(
            self,
            strict_assessment=FiStrictAssessment(
                status=FiStrictAssessmentStatus.AVAILABLE,
                profile_name=profile.name,
                verdict=verdict,
                profile_fingerprint=_strict_profile_fingerprint(profile),
            ),
        )


def _component_coverage(
    *,
    unit: str,
    total: int,
    owned: int,
    benign: int = 0,
    residual: int = 0,
    violation: int = 0,
) -> CoverageCertificate:
    return CoverageCertificate(
        unit=unit,
        total=total,
        owned=owned,
        benign=benign,
        residual=residual,
        violation=violation,
        totality_claimed=True,
    )


def _source_program_component(
    source_read_results: "tuple[SourceReadResult, ...]",
    source_compilation: FiSourceCompilationProduct,
) -> FiReplayRunComponentAccount:
    produced_count = sum(1 for item in source_read_results if item.is_produced)
    unavailable_count = len(source_read_results) - produced_count
    stages = source_compilation.stages
    source_request_ids = {item.claim.request_id for item in source_read_results}
    stage_amendment_ids = {stage.amendment_id for stage in stages}
    missing_source_ids = source_request_ids - stage_amendment_ids
    total = len(stages) + len(missing_source_ids)
    owned = 0
    residual = 0
    violation = 0
    for stage in stages:
        if stage.amendment_id not in source_request_ids:
            violation += 1
        elif stage.stage.coverage.violation or any(
            residual_item.blocking for residual_item in stage.stage.residuals
        ):
            violation += 1
        elif stage.stage.residuals or stage.stage.coverage.residual:
            residual += 1
        else:
            owned += 1
    missing_stage_count = len(missing_source_ids)
    unexpected_stage_count = sum(
        1 for stage in stages if stage.amendment_id not in source_request_ids
    )
    residual += missing_stage_count
    status = (
        FiReplayComponentStatus.AVAILABLE
        if unavailable_count == 0
        and missing_stage_count == 0
        and unexpected_stage_count == 0
        else FiReplayComponentStatus.PARTIAL
    )
    return FiReplayRunComponentAccount(
        component=FiReplayRunComponent.SOURCE_PROGRAM,
        status=status,
        coverage=_component_coverage(
            unit="source_program_stage",
            total=total,
            owned=owned,
            residual=residual,
            violation=violation,
        ),
    )


def build_fi_replay_run_account(
    *,
    subject: FiReplayRunSubject,
    source_read_results: "tuple[SourceReadResult, ...]",
    source_compilation: FiSourceCompilationProduct,
    products: "ReplayProducts",
    findings: tuple[Finding, ...],
    strict_profile: StrictProfile | None,
) -> FiReplayRunAccount:
    """Build the exact replay-run account from returned producer owners."""

    source_read_coverage = _component_coverage(
        unit="source_request",
        total=sum(item.account.coverage.total for item in source_read_results),
        owned=sum(item.account.coverage.owned for item in source_read_results),
        benign=sum(item.account.coverage.benign for item in source_read_results),
        residual=sum(item.account.coverage.residual for item in source_read_results),
        violation=sum(item.account.coverage.violation for item in source_read_results),
    )
    source_read_status = (
        FiReplayComponentStatus.AVAILABLE
        if source_read_coverage.is_partition()
        else FiReplayComponentStatus.PARTIAL
    )
    source_read_component = FiReplayRunComponentAccount(
        component=FiReplayRunComponent.SOURCE_READ,
        status=source_read_status,
        coverage=source_read_coverage,
    )
    source_program_component = _source_program_component(
        source_read_results,
        source_compilation,
    )
    fold_component = FiReplayRunComponentAccount(
        component=FiReplayRunComponent.REPLAY_FOLD,
        status=FiReplayComponentStatus.AVAILABLE,
        coverage=_component_coverage(unit="replay_fold", total=1, owned=1),
    )
    population = products.materialized_timeline_population
    from lawvm.core.timeline_selection import TimelineRawQueryObservation, TimelineRawQueryRejection

    if isinstance(population, (TimelineRawQueryObservation, TimelineRawQueryRejection)):
        if type(population) not in {TimelineRawQueryObservation, TimelineRawQueryRejection}:
            raise TypeError("PIT input requires exact raw query evidence")
        rejected = type(population) is TimelineRawQueryRejection
        if isinstance(population, TimelineRawQueryObservation):
            unsupported = bool(population.unsupported_reasons) or any(
                row.outcome.value == "unsupported" for row in population.loci
            )
        else:
            unsupported = True
        pit_component = FiReplayRunComponentAccount(
            component=FiReplayRunComponent.PIT_INPUT,
            status=FiReplayComponentStatus.PARTIAL if unsupported else FiReplayComponentStatus.AVAILABLE,
            coverage=_component_coverage(unit="timeline_row", total=population.locus_count,
                owned=0 if unsupported else population.locus_count,
                residual=population.locus_count if unsupported and not rejected else 0,
                violation=population.locus_count if rejected else 0),
        )
    elif population is None or not population.available:
        pit_reason = (
            "materialized timeline population was not emitted"
            if population is None
            else population.unavailable_reason
        )
        pit_component = FiReplayRunComponentAccount(
            component=FiReplayRunComponent.PIT_INPUT,
            status=FiReplayComponentStatus.UNAVAILABLE,
            coverage=_component_coverage(unit="timeline_row", total=0, owned=0),
            unavailable_reason=pit_reason,
        )
    else:
        pit_component = FiReplayRunComponentAccount(
            component=FiReplayRunComponent.PIT_INPUT,
            status=FiReplayComponentStatus.AVAILABLE,
            coverage=_component_coverage(
                unit="timeline_row",
                total=len(population.timelines),
                owned=len(population.timelines),
            ),
        )
    materialization_stage = products.materialization_stage
    if type(materialization_stage) is not StageResult:
        materialization_component = FiReplayRunComponentAccount(
            component=FiReplayRunComponent.MATERIALIZATION,
            status=FiReplayComponentStatus.UNAVAILABLE,
            coverage=_component_coverage(unit="materialization", total=0, owned=0),
            unavailable_reason="materialization StageResult was not emitted",
        )
    else:
        materialization_component = FiReplayRunComponentAccount(
            component=FiReplayRunComponent.MATERIALIZATION,
            status=(
                FiReplayComponentStatus.AVAILABLE
                if not materialization_stage.residuals
                else FiReplayComponentStatus.PARTIAL
            ),
            coverage=materialization_stage.coverage,
        )
    findings_component = FiReplayRunComponentAccount(
        component=FiReplayRunComponent.FINDINGS,
        status=FiReplayComponentStatus.AVAILABLE,
        coverage=_component_coverage(
            unit="finding",
            total=len(findings),
            owned=len(findings),
        ),
    )
    components = (
        source_read_component,
        source_program_component,
        fold_component,
        pit_component,
        materialization_component,
        findings_component,
    )
    strict_assessment = (
        FiStrictAssessment(
            status=FiStrictAssessmentStatus.NOT_REQUESTED,
            profile_name=None,
            verdict=None,
        )
        if strict_profile is None
        else FiStrictAssessment(
            status=FiStrictAssessmentStatus.UNAVAILABLE,
            profile_name=strict_profile.name,
            verdict=None,
            profile_fingerprint=_strict_profile_fingerprint(strict_profile),
            unavailable_reason=(
                "strict verdict is produced by the compile owner after replay; "
                "the replay fold does not infer strict execution"
            ),
        )
    )
    strict_execution = FiStrictExecutionAssessment(
        status=FiStrictExecutionStatus.UNAVAILABLE,
        unavailable_reason=(
            "no native strict execution or rollback owner is bound to this replay result"
        ),
    )
    run_status = (
        FiReplayRunStatus.COMPLETE
        if all(
            component.status is FiReplayComponentStatus.AVAILABLE
            for component in components
        )
        else FiReplayRunStatus.PARTIAL
    )
    return FiReplayRunAccount(
        subject=subject,
        source_read_results=source_read_results,
        source_compilation=source_compilation,
        component_accounts=components,
        findings=findings,
        strict_assessment=strict_assessment,
        strict_execution=strict_execution,
        status=run_status,
    )


@dataclass
class ReplayResult:
    """Immutable return type of replay_xml.

    Presents the same surface as the old ``_MasterAdapter`` / ``XMLStatute``
    that 30+ tools access, so they work without modification after Commit 3
    changes ``replay_xml`` to return this instead of ``_MasterAdapter``.

    Fields
    ------
    ctx : StatuteContext
        Frozen context (id, title, base IR, and the separate metadata/body
        source bytes).
    products : ReplayProducts
        Typed replay/materialization artifacts bundle.
    source_compilation : FiSourceCompilationProduct
        Exact source-owned per-amendment canonical operation stages, bound to
        their amendment identities and kept separate from the aggregate
        compatibility product.
    source_read_results : tuple[SourceReadResult, ...]
        Exact per-amendment source-acquisition accounts returned by the staged
        source owner.  These are evidence-only and cannot authorize replay.
    run_account : FiReplayRunAccount | None
        Exact completed-run component and strictness account.  ``None`` is
        retained only for manually assembled compatibility fixtures; production
        replay returns the typed account.
    findings : tuple[Finding, ...]
        Replay-owned finding ledger for replay/process/materialization evidence.
    compile_dossier : Optional[CompileDossier]
        Attached by ``compile_fi_facade`` after replay; None when callers use
        ``replay_xml`` directly.
    oracle_selector_info : Optional[OracleSelectorInfo]
        Provenance for the oracle selection decision, if an explicit
        ``oracle_selector`` was provided to ``replay_xml``.  ``None`` means
        the default selection path was used or no cached artifact was
        available.
    write_receipts : tuple[WriteReceipt, ...]
        Landed-write receipts accumulated across the replay fold (contract
        §4). Carried up from ``ApplyOpsSinks.write_receipts_out`` so the
        certificate stage can cross-check its covering-state transitions
        against the writes that actually landed. Empty when no receipts were
        captured (e.g. replays that take no apply path).
    """

    ctx: StatuteContext
    products: "ReplayProducts"
    source_compilation: "FiSourceCompilationProduct" = field(
        default_factory=FiSourceCompilationProduct.empty, repr=False
    )
    # Exact source-read accounts returned by the acquisition owner for each
    # processed amendment.  They are evidence, not replay authority.
    source_read_results: tuple["SourceReadResult", ...] = field(
        default_factory=tuple, repr=False
    )
    run_account: FiReplayRunAccount | None = field(default=None, repr=False)
    # Paired-expression source artifacts and the pre-projection payload IR are
    # evidence carriers only.  Legal state continues to come from ``ctx``;
    # comparison code may cite the authentic payload shape without reparsing
    # raw expression bytes after the source waist.
    base_expression_source_pair: "FinlandExpressionSourcePair | None" = field(
        default=None, repr=False, compare=False
    )
    base_expression_payload_source_ir: IRNode | None = field(
        default=None, repr=False, compare=False
    )
    findings: tuple["Finding", ...] = field(default_factory=tuple, repr=False)
    compile_dossier: "CompileDossier | None" = field(default=None, repr=False)
    oracle_selector_info: OracleSelectorInfo | None = field(default=None, repr=False)
    write_receipts: tuple[WriteReceipt, ...] = field(default_factory=tuple, repr=False)

    # ------------------------------------------------------------------
    # Convenience accessors — mirror old XMLStatute / _MasterAdapter API
    # ------------------------------------------------------------------

    @property
    def id(self) -> str:
        """Statute identifier, e.g. '2002/738'."""
        return self.ctx.id

    @property
    def title(self) -> str:
        """Human-readable statute title."""
        return self.ctx.title

    @property
    def ir(self) -> IRNode:
        """Final IR tree (PIT body after all amendments)."""
        return self.state.ir

    @property
    def replay_fold_state(self) -> ReplayState:
        """Replay state immediately after amendment folding."""
        return self.products.replay_fold_state

    @property
    def state(self) -> ReplayState:
        """Final PIT-materialized state."""
        return self.products.materialized_state

    @property
    def cnf_replay_dossier(self) -> "CNFReplayDossier":
        """Return the read-only CNF prerequisite dossier for this replay.

        The adapter packages only replay-owned evidence and intentionally
        leaves selected-state, intrinsic-identity, occupancy, and account-head
        bindings absent when the frontend does not own them.  It never grants
        replay or mutation authority.  The import stays local because the FI
        adapter's type surface refers back to ``ReplayResult``.
        """
        from lawvm.finland.cnf_replay_dossier import replay_result_to_cnf_dossier

        return replay_result_to_cnf_dossier(self)

    @property
    def source_history_qualification(
        self,
    ) -> "FiReplaySourceHistoryQualification":
        """Return the read-only FI source-history/current-head qualification.

        The adapter retains checkpoint labels as evidence but reports the
        missing durable ``SourceAccount`` owner.  It never changes replay
        state or grants source, replay, or mutation authority.
        """
        from lawvm.finland.source_history_qualification import (
            qualify_fi_replay_source_history,
        )

        return qualify_fi_replay_source_history(self)

    def projection_rows(self) -> tuple[FindingProjectionRow, ...]:
        """Preferred compatibility read model for replay-facing tooling/tests."""
        return _projection_rows(self.findings)

    def source_pathology_rows(self) -> tuple[dict[str, object], ...]:
        """Return source-pathology summary rows from replay-owned findings."""
        return source_pathology_rows_from_findings(self.findings)

    @property
    def timelines(self) -> "Timelines | None":
        """Compiled provision timelines."""
        return self.products.timelines

    @property
    def temporal_events(self):
        """Temporal-selection events carried by replay products.

        These events are timeline/PIT selection evidence. They are not a
        serving permit and never authorize replay, materialization, or mutation.
        """
        return self.products.temporal_events

    @property
    def migration_events(self):
        """Address migration events emitted during replay."""
        return self.products.migration_events

    @property
    def identity_ledger(self):
        """Frozen read-only lineage ledger over replay migration events."""
        return self.products.identity_ledger

    @property
    def tree(self):
        """Lazy lxml parse of the source that owns the base body.

        The returned tree reflects the *original body source*, not the amended
        state.  In a paired expression lane this is the payload expression,
        while metadata/identity remain on ``ctx.base_xml_bytes``.  Dump apply
        does not serve this tree when the PIT node is missing.  Parses once
        and caches the result.
        """
        # Use object.__getattribute__ to avoid triggering dataclass machinery
        try:
            return object.__getattribute__(self, '_tree_cache')
        except AttributeError:
            tree = parse_corpus_xml(self.ctx.operative_body_xml_bytes)
            object.__setattr__(self, '_tree_cache', tree)
            return tree

    def serialize_text(self) -> str:
        """Serialize operative body text from the final IR, excluding appendices."""
        return _serialize_text_node(self.state.ir)

    @property
    def materialized_state(self) -> ReplayState:
        """Explicit alias for the final PIT-materialized state."""
        return self.products.materialized_state

    @property
    def materialization_spec(self):
        """Typed PIT materialization spec."""
        return self.products.materialization_spec

    @property
    def source_adjudication(self) -> "SourceAdjudication | None":
        """Typed source/oracle comparability state."""
        return self.products.source_adjudication

    def find_section(
        self,
        sec_num: str,
        chapter_num: str | None = None,
        part_num: str | None = None,
    ) -> IRNode | None:
        """Find a section node by number, optionally scoped to chapter/part."""
        return self.state.find_section(sec_num, chapter_num, part_num)
