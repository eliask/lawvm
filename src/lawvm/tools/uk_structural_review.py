"""UK structural review -- replay-vs-oracle EID+text diff dump.

Provides ``dump_uk_statute(statute_id, *, compact, section_filter, db_path)``
which produces an LLM-consumable, non-interactive compact diff of the LawVM
replay vs the oracle (current consolidation) for one UK statute.

Per-EID classification:
  only_replay  -- replay has it, oracle doesn't
  only_oracle  -- oracle has it, replay doesn't
  text_diff    -- both have it but normalized text differs
  same         -- both have it with matching text (omitted under --compact)

Output is grouped by top-level container bucket for readability.  Identical
nodes are omitted under ``compact=True`` (the primary use case for LLM review).

Data pipeline mirrors ``lawvm uk-misses`` and ``lawvm uk-replay``:
  1. Load enacted base IR
  2. Load oracle bytes -> extract_eid_map_bytes -> text_map
  3. Compile ops via UKReplayPipeline.compile_ops_for_statute
  4. Apply ops via UKReplayPipeline.apply_ops
  5. Walk replayed_ir to build {eid: text} map
  6. Normalize both EID sets with normalize_uk_replay_compare_eids
  7. Classify per EID; render grouped by bucket
"""
import hashlib
from dataclasses import dataclass, field, replace as dc_replace
from pathlib import Path
from typing import Any, TypeVar
from collections.abc import Callable

from lawvm.tools.uk_divergence_account import (
    UKDivergenceAccount,
    UKDivergenceNodeEvidence,
    UKDivergenceSourceWitness,
    build_uk_divergence_account_for_snapshots,
)
from lawvm.tools.uk_accepted_subset_audit import (
    UKAcceptedOperationEvidence,
    UKAcceptedSubsetFinding,
    UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID,
    UKAcceptedSubsetAudit,
    build_uk_accepted_subset_audit,
)
from lawvm.tools.uk_structural_comparison_v2 import (
    UKComparisonDisposition,
    UKComparisonNodeKey,
    UKComparisonRow,
    UKComparisonSnapshot,
    UKCoordinateComparison,
    compare_snapshots,
    compare_snapshots_at_coordinate,
    comparison_address_text,
    comparison_counts,
    snapshot_from_ir,
)
from lawvm.core.ir import LegalOperation
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.uk_legislation.effect_feed_account import UKEffectFeedAccountHead
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.statute_tree_paths import rooted_tree_path_from_legal_address
from lawvm.core.write_receipt import WriteReceipt
from lawvm.uk_legislation.source_state import (
    UKSourceManifestationAssessment,
    assess_uk_source_manifestation,
)
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurability,
    UKCheckpointCommensurabilityStatus,
    UKCoordinateDimensionStatus,
    UKEffectCoordinateDisposition,
    UKKeeperManifestationKind,
    UKLegalStateCoordinate,
    compare_uk_state_coordinates,
    derive_uk_effect_coordinate_dispositions,
)
from lawvm.uk_legislation.uk_operation_account import (
    UKApplyTerminal,
    UKApplyTerminalStatus,
    UKEffectBindingStatus,
    UKEffectOperationBinding,
)
from lawvm.uk_legislation.temporal_extent_totality_probe import (
    derive_uk_temporal_extent_dispositions,
)
from lawvm.tools.uk_replay_regime import UKReplayRegime

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_DB = _REPO_ROOT / "data" / "uk_legislation.farchive"

# ---------------------------------------------------------------------------
# Text normalization (mirrors uk_grafter._normalize_text_for_grounding)
# ---------------------------------------------------------------------------

_NONWORD_RE = compile_classifier_regex(
    r"[^\w\s]",
    classifier_id="tools.uk_structural_review.NONWORD_RE",
    enable_prefilter=False,
)
_WS_RE = compile_classifier_regex(r"\s+", classifier_id="tools.uk_structural_review.WS_RE", enable_prefilter=False)
_ISO_DATE_RE = compile_classifier_regex(
    r"\A\d{4}-\d{2}-\d{2}\Z",
    classifier_id="uk.structural_review.iso_date",
)

def _normalize_text(text: str) -> str:
    """Normalize text for apples-to-apples comparison with oracle text_map."""
    s = _NONWORD_RE.sub("", text.lower())
    return _WS_RE.sub(" ", s).strip()


def _compare_key(normalized_text: str) -> str:
    """Whitespace-insensitive equality key over already-normalized text.

    The replay IR text model (``irnode_to_text``) and the oracle XML
    ``_text_content`` tokenize word/number boundaries differently — e.g. a
    heading followed by a provision number renders as ``"enactment 1"`` on one
    side and ``"enactment1"`` on the other. Those spacing artifacts are not legal
    divergences, so the text-diff equality check ignores whitespace. Display
    still uses the readable (spaced) text.
    """
    return normalized_text.replace(" ", "")


# ---------------------------------------------------------------------------
# Walk replayed IRStatute to collect {eid: raw_text}
# ---------------------------------------------------------------------------

def _collect_replay_eid_texts(replayed_ir: Any) -> tuple[dict[str, str], set[str]]:
    """Walk replayed IRStatute body + supplements and collect {eid: raw_text}.

    Uses irnode_to_text so replay text and oracle text derive from the same
    text-extraction logic.
    """
    from lawvm.core.ir_helpers import irnode_to_text, is_zombie

    results: dict[str, str] = {}
    leaf_eids: set[str] = set()

    def _walk(node: Any) -> bool:
        """Return whether this subtree contains any EID-bearing node."""
        if is_zombie(node, pit_date=None):
            return False
        eid = node.attrs.get("eId") or node.attrs.get("id")
        child_has_eid = False
        for child in node.children:
            if _walk(child):
                child_has_eid = True
        if eid:
            results[eid] = irnode_to_text(node)
            # A node whose subtree holds no other EID is a text leaf: its
            # irnode_to_text is its own text, comparable to the oracle's
            # per-EID text_content. Container nodes concatenate their EID-bearing
            # descendants differently from the oracle XML walk, so their text
            # comparison is tokenization noise, not a legal divergence.
            if not child_has_eid:
                leaf_eids.add(eid)
            return True
        return child_has_eid

    _walk(replayed_ir.body)
    for schedule in replayed_ir.supplements:
        _walk(schedule)

    return results, leaf_eids


# ---------------------------------------------------------------------------
# Bucket helper (mirrors uk_misses._bucket_eid)
# ---------------------------------------------------------------------------

def _bucket_eid(eid: str) -> str:
    """Group an EID into its top-level structural container bucket."""
    parts = [p for p in str(eid or "").split("-") if p]
    if not parts:
        return eid
    type_idx: int | None = None
    for i, part in enumerate(parts):
        if part.isalpha():
            type_idx = i
            break
    if type_idx is None:
        return eid
    label_idx = type_idx + 1
    if label_idx >= len(parts):
        return parts[type_idx]
    return "-".join(parts[: label_idx + 1])


# ---------------------------------------------------------------------------
# EID classification
# ---------------------------------------------------------------------------

_CLASS_ONLY_REPLAY = "only_replay"
_CLASS_ONLY_ORACLE = "only_oracle"
_CLASS_TEXT_DIFF = "text_diff"
_CLASS_SAME = "same"

_SNIPPET_LEN = 160


def _snippet(text: str, length: int = _SNIPPET_LEN) -> str:
    text = " ".join(text.split())
    if len(text) <= length:
        return text
    return text[:length].rstrip() + "..."


def _build_norm_to_raw(raw_eids: set[str]) -> dict[str, str]:
    """Build {normalized_eid -> raw_eid} map using _normalize_uk_source_container_eid."""
    from lawvm.uk_legislation.source_adjudication import (
        _normalize_uk_source_container_eid,
    )
    norm_to_raw: dict[str, str] = {}
    for raw_eid in raw_eids:
        norm = _normalize_uk_source_container_eid(raw_eid)
        if norm and norm not in norm_to_raw:
            norm_to_raw[norm] = raw_eid
    return norm_to_raw


def _build_oracle_norm_text_map(
    text_map: dict[str, str],
) -> dict[str, str]:
    """Build {normalized_eid -> oracle_normalized_text} for oracle text lookup.

    ``text_map`` from ``extract_eid_map_bytes`` is keyed by raw oracle EIDs and
    values are already ``_normalize_text_for_grounding``-normalized text.  We
    re-key it by normalized EID so it lines up with the normalized compare sets.
    """
    from lawvm.uk_legislation.source_adjudication import (
        _normalize_uk_source_container_eid,
    )
    result: dict[str, str] = {}
    for raw_eid, norm_text in text_map.items():
        norm = _normalize_uk_source_container_eid(raw_eid)
        if norm and norm not in result:
            result[norm] = norm_text
    return result


def _build_oracle_retain_text_elided_norm_map(
    retain_text_elided_text_map: dict[str, str],
) -> dict[str, str]:
    """Build {normalized_eid -> retained-repeal-elided oracle text}.

    Parallel to ``_build_oracle_norm_text_map`` but over the comparison-only
    ``retain_text_elided_text_map`` from ``extract_eid_map_bytes`` (the oracle
    text with each ``<Repeal RetainText="true">`` retained phrase removed).
    Used so the comparison accepts EITHER the retained-included or the
    retained-elided form for an affected provision — neutralizing the 1-D
    consolidation artifact without changing replay.  See the grafter's
    ``_oracle_text_eliding_retained_repeals`` and the FI analogue
    ``fi_oracle_aiempi_sanamuoto_marker``.
    """
    from lawvm.uk_legislation.source_adjudication import (
        _normalize_uk_source_container_eid,
    )
    result: dict[str, str] = {}
    for raw_eid, norm_text in retain_text_elided_text_map.items():
        norm = _normalize_uk_source_container_eid(raw_eid)
        if norm and norm not in result:
            result[norm] = norm_text
    return result


def _classify_eids(
    replay_raw_texts: dict[str, str],
    oracle_norm_text_map: dict[str, str],
    replay_norm_set: frozenset[str],
    oracle_norm_set: frozenset[str],
    replay_norm_to_raw: dict[str, str],
    replay_leaf_eids: frozenset[str] = frozenset(),
    oracle_retain_text_elided_norm_map: dict[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Classify every EID in the union of normalized sets.

    Returns dict keyed by normalized EID with:
      kind: one of the _CLASS_* constants
      replay_text: raw replay text (may be empty for oracle-only)
      oracle_text: normalized oracle text (may be empty for replay-only)
    """
    result: dict[str, dict[str, Any]] = {}
    all_norm = replay_norm_set | oracle_norm_set

    for norm_eid in all_norm:
        in_replay = norm_eid in replay_norm_set
        in_oracle = norm_eid in oracle_norm_set
        raw_replay_eid = replay_norm_to_raw.get(norm_eid, norm_eid)
        replay_raw_text = replay_raw_texts.get(raw_replay_eid, "")
        oracle_norm_text = oracle_norm_text_map.get(norm_eid, "")

        if in_replay and not in_oracle:
            result[norm_eid] = {
                "kind": _CLASS_ONLY_REPLAY,
                "replay_text": replay_raw_text,
                "oracle_text": "",
            }
        elif in_oracle and not in_replay:
            result[norm_eid] = {
                "kind": _CLASS_ONLY_ORACLE,
                "replay_text": "",
                "oracle_text": oracle_norm_text,
            }
        else:
            replay_norm_text = _normalize_text(replay_raw_text)
            replay_key = _compare_key(replay_norm_text)
            texts_match = replay_key == _compare_key(oracle_norm_text)
            # presentation_cleanup: if the provision carries a
            # <Repeal RetainText="true"> retained phrase, also accept the
            # retained-elided oracle form.  The artifact makes the oracle text
            # ambiguous between repeal-applied and repeal-not-applied; replay
            # matching EITHER is not a divergence (the genuine partial-
            # commencement modeling is LawVM's own job, not the comparison's).
            if not texts_match and oracle_retain_text_elided_norm_map:
                elided_oracle = oracle_retain_text_elided_norm_map.get(norm_eid)
                if elided_oracle is not None and replay_key == _compare_key(elided_oracle):
                    texts_match = True
            # Only trust a text difference at a tree leaf: container nodes
            # concatenate their EID-bearing descendants differently from the
            # oracle XML walk, so a container "text_diff" is tokenization noise.
            is_leaf = raw_replay_eid in replay_leaf_eids
            if texts_match or not is_leaf:
                result[norm_eid] = {
                    "kind": _CLASS_SAME,
                    "replay_text": replay_raw_text,
                    "oracle_text": oracle_norm_text,
                }
            else:
                result[norm_eid] = {
                    "kind": _CLASS_TEXT_DIFF,
                    "replay_text": replay_raw_text,
                    "oracle_text": oracle_norm_text,
                }

    return result


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def _render_diff(
    classified: dict[str, dict[str, Any]],
    *,
    compact: bool,
    section_filter: str | None,
) -> list[str]:
    """Render classified EIDs grouped by bucket, respecting compact mode."""
    eids_to_show = sorted(classified)
    if section_filter:
        sf_lower = section_filter.lower()
        eids_to_show = [e for e in eids_to_show if sf_lower in e.lower()]

    divergences = [e for e in eids_to_show if classified[e]["kind"] != _CLASS_SAME]
    same_eids = [e for e in eids_to_show if classified[e]["kind"] == _CLASS_SAME]

    lines: list[str] = []

    counts = {
        _CLASS_ONLY_REPLAY: sum(1 for e in divergences if classified[e]["kind"] == _CLASS_ONLY_REPLAY),
        _CLASS_ONLY_ORACLE: sum(1 for e in divergences if classified[e]["kind"] == _CLASS_ONLY_ORACLE),
        _CLASS_TEXT_DIFF: sum(1 for e in divergences if classified[e]["kind"] == _CLASS_TEXT_DIFF),
        _CLASS_SAME: len(same_eids),
    }
    total = sum(counts.values())
    lines.append(
        f"EIDs: total={total}  "
        f"only_replay={counts[_CLASS_ONLY_REPLAY]}  "
        f"only_oracle={counts[_CLASS_ONLY_ORACLE]}  "
        f"text_diff={counts[_CLASS_TEXT_DIFF]}  "
        f"same={counts[_CLASS_SAME]}"
        + ("  (compact: same omitted)" if compact else "")
    )
    lines.append("")

    if not divergences and not (same_eids and not compact):
        lines.append("(no divergences)")
        return lines

    # Group divergences by bucket, sorted by bucket
    buckets: dict[str, list[str]] = {}
    for eid in divergences:
        bucket = _bucket_eid(eid)
        buckets.setdefault(bucket, []).append(eid)

    for bucket in sorted(buckets):
        members = sorted(buckets[bucket])
        lines.append(f"[{bucket}]  ({len(members)} divergence(s))")
        for eid in members:
            entry = classified[eid]
            kind = entry["kind"]
            replay_text = str(entry.get("replay_text") or "")
            oracle_text = str(entry.get("oracle_text") or "")
            if kind == _CLASS_ONLY_REPLAY:
                lines.append(f"  +REPLAY  {eid}")
                if replay_text:
                    lines.append(f"    replay: {_snippet(replay_text)}")
            elif kind == _CLASS_ONLY_ORACLE:
                lines.append(f"  +ORACLE  {eid}")
                if oracle_text:
                    lines.append(f"    oracle: {_snippet(oracle_text)}")
            elif kind == _CLASS_TEXT_DIFF:
                lines.append(f"  ~DIFF    {eid}")
                if replay_text:
                    lines.append(f"    replay: {_snippet(replay_text)}")
                if oracle_text:
                    lines.append(f"    oracle: {_snippet(oracle_text)}")
        lines.append("")

    # Optionally show same nodes (when not compact)
    if not compact and same_eids:
        lines.append(f"[same]  ({len(same_eids)} identical EID(s))")
        for eid in same_eids:
            lines.append(f"  =SAME    {eid}")
        lines.append("")

    return lines


def _render_v2_diff(
    rows: tuple[UKComparisonRow, ...],
    *,
    compact: bool,
    section_filter: str | None,
) -> list[str]:
    """Render the rooted comparison without collapsing component differences.

    ``section_filter`` is one exact rendered address. Case is ignored, but
    ``section:9`` does not match ``section:9a``. Zero or several matches are
    an error, not an empty review.
    """

    selected = rows
    if section_filter:
        needle = section_filter.casefold()
        selected = tuple(
            row
            for row in rows
            if comparison_address_text(row.key.address).casefold() == needle
        )
        if len(selected) != 1:
            return [
                "=== UK structural review ERROR ===",
                (
                    "LAWVM_UK_DIFF_ADDRESS_MATCH: "
                    f"--address {section_filter!r} matched {len(selected)} addresses; "
                    "expected one exact rendered address."
                ),
            ]
    counts = comparison_counts(selected)
    lines = [
        "Comparison: v2 rooted/collision-total exact source-first",
        (
            f"Nodes: total={len(selected)} "
            f"only_replay={counts[UKComparisonDisposition.ONLY_REPLAY]} "
            f"only_oracle={counts[UKComparisonDisposition.ONLY_ORACLE]} "
            f"text_diff={counts[UKComparisonDisposition.TEXT_DIFF]} "
            f"collision={counts[UKComparisonDisposition.COLLISION]} "
            f"same={counts[UKComparisonDisposition.SAME]}"
            + ("  (compact: same omitted)" if compact else "")
        ),
        "",
    ]
    visible = (
        tuple(row for row in selected if row.disposition is not UKComparisonDisposition.SAME)
        if compact
        else selected
    )
    for row in visible:
        address = comparison_address_text(row.key.address)
        if row.disposition is UKComparisonDisposition.ONLY_REPLAY:
            lines.append(f"+REPLAY  {address}")
            if row.replay is not None:
                lines.append(f"  replay: {_snippet(row.replay.own_text)}")
        elif row.disposition is UKComparisonDisposition.ONLY_ORACLE:
            lines.append(f"+ORACLE  {address}")
            if row.oracle is not None:
                lines.append(f"  oracle: {_snippet(row.oracle.own_text)}")
        elif row.disposition is UKComparisonDisposition.TEXT_DIFF:
            lines.append(f"~DIFF    {address}")
            if row.replay is not None:
                lines.append(f"  replay: {_snippet(row.replay.own_text)}")
            if row.oracle is not None:
                lines.append(f"  oracle: {_snippet(row.oracle.own_text)}")
        elif row.disposition is UKComparisonDisposition.COLLISION:
            lines.append(f"!COLLISION {address}")
            if row.collision is not None:
                lines.append(
                    "  raw_ids: " + ", ".join(row.collision.raw_eids)
                )
        else:
            lines.append(f"=SAME    {address}")
    if len(lines) == 3:
        lines.append("(no divergences)")
    return lines


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def _missing_coordinate_commensurability(
    replay_coordinate: UKLegalStateCoordinate | None,
    oracle_coordinate: UKLegalStateCoordinate | None,
) -> UKCheckpointCommensurability:
    """Return a blocking coordinate result when one side was not supplied."""

    return UKCheckpointCommensurability(
        left_digest=(
            replay_coordinate.coordinate_digest if replay_coordinate is not None else ""
        ),
        right_digest=(
            oracle_coordinate.coordinate_digest if oracle_coordinate is not None else ""
        ),
        status=UKCheckpointCommensurabilityStatus.UNKNOWN,
        mismatched_dimensions=("coordinate",),
        reason="both replay and keeper legal-state coordinates are required",
    )


def _coordinate_pit_date(coordinate: UKLegalStateCoordinate | None) -> str | None:
    """Expose a PIT date only when the typed coordinate owns one."""

    if coordinate is None:
        return None
    dimension = coordinate.legal_as_of
    if dimension.status is not UKCoordinateDimensionStatus.RESOLVED:
        return None
    return dimension.value if _ISO_DATE_RE.fullmatch(dimension.value) else None


def _keeper_pit_date(coordinate: UKLegalStateCoordinate | None) -> str | None:
    """Return the keeper's own PIT date, never the replay date by fallback.

    The keeper manifestation is a separate evidence plane.  A PIT keeper must
    carry a valid date that agrees with the legal-state ``legal_as_of``
    dimension; otherwise the caller must block the comparison rather than
    fetching the replay's date and silently comparing a different snapshot.
    """

    if coordinate is None:
        return None
    manifestation = coordinate.keeper_manifestation
    if manifestation.kind is not UKKeeperManifestationKind.POINT_IN_TIME:
        return None
    manifestation_date = manifestation.legal_as_of
    coordinate_date = _coordinate_pit_date(coordinate)
    if (
        not _ISO_DATE_RE.fullmatch(manifestation_date)
        or coordinate_date is None
        or manifestation_date != coordinate_date
    ):
        return None
    return manifestation_date


def _block_coordinate(
    current: UKCheckpointCommensurability,
    *,
    dimension: str,
    reason: str,
) -> UKCheckpointCommensurability:
    """Preserve a coordinate mismatch while adding a verified source witness."""

    mismatches = tuple(dict.fromkeys((*current.mismatched_dimensions, dimension)))
    blocking_findings = tuple(
        dict.fromkeys(
            (
                *current.blocking_findings,
                "uk_state_coordinate.source_manifestation_blocked",
            )
        )
    )
    return UKCheckpointCommensurability(
        left_digest=current.left_digest,
        right_digest=current.right_digest,
        status=UKCheckpointCommensurabilityStatus.NON_COMMENSURATE,
        mismatched_dimensions=mismatches,
        reason=reason,
        matched_dimensions=current.matched_dimensions,
        blocking_findings=blocking_findings,
    )


def _coordinate_guarded_comparison(
    replay_snapshot: UKComparisonSnapshot,
    oracle_snapshot: UKComparisonSnapshot,
    *,
    replay_coordinate: UKLegalStateCoordinate | None,
    oracle_coordinate: UKLegalStateCoordinate | None,
    commensurability: UKCheckpointCommensurability | None,
) -> UKCoordinateComparison | None:
    """Select the assurance comparison without ever running blocked rows."""

    if replay_coordinate is None and oracle_coordinate is None:
        if commensurability is None:
            return None
        return UKCoordinateComparison(commensurability=commensurability, rows=())
    if replay_coordinate is None or oracle_coordinate is None:
        return UKCoordinateComparison(
            commensurability=(
                commensurability
                or _missing_coordinate_commensurability(
                    replay_coordinate,
                    oracle_coordinate,
                )
            ),
            rows=(),
        )
    if commensurability is not None and commensurability.blocking:
        return UKCoordinateComparison(commensurability=commensurability, rows=())
    return compare_snapshots_at_coordinate(
        replay_snapshot,
        oracle_snapshot,
        replay_coordinate=replay_coordinate,
        oracle_coordinate=oracle_coordinate,
    )


def _source_assessment_block_reason(
    assessment: UKSourceManifestationAssessment,
    *,
    require_nonempty: bool,
) -> str | None:
    """Return the source-plane admission decision without an empty-tree guess."""

    return assessment.replay_base_block_reason(require_nonempty=require_nonempty)


def _source_assessment_header(
    label: str,
    assessment: UKSourceManifestationAssessment,
) -> str:
    """Render typed source evidence in the review dossier header."""

    counts = assessment.root_counts
    return (
        f"Source {label}: quality={assessment.source_quality_tier.value} "
        f"byte={assessment.byte_status.value} "
        f"content={assessment.content_status.value} "
        f"legal_tree={assessment.legal_tree_status.value} "
        f"schema={assessment.schema_identity or 'unknown'} "
        f"roots=body:{counts.body_structural}/{counts.body_live},"
        f"supplements:{counts.supplements_structural}/{counts.supplements_live},"
        f"other:{counts.other_structural}/{counts.other_live}"
    )


@dataclass(slots=True)
class _CausalEvidenceBucket:
    """Typed mutable accumulator for one rooted comparison subject."""

    source_effect_ids: list[str] = field(default_factory=list)
    operation_ids: list[str] = field(default_factory=list)
    receipts: list[WriteReceipt] = field(default_factory=list)
    write_audits: list[ObservedWriteAudit] = field(default_factory=list)
    mutation_events: list[MutationEvent] = field(default_factory=list)
    apply_terminals: list[UKApplyTerminal] = field(default_factory=list)
    finding_ids: list[str] = field(default_factory=list)


_CausalEvidenceValue = TypeVar("_CausalEvidenceValue")


def _append_unique_causal_value(
    values: list[_CausalEvidenceValue],
    value: _CausalEvidenceValue,
    *,
    identity: Callable[[_CausalEvidenceValue], str] | None = None,
) -> None:
    """Append one typed evidence value without collapsing distinct identities."""

    if identity is not None:
        value_identity = identity(value)
        if any(value_identity == identity(existing) for existing in values):
            return
    if value not in values:
        values.append(value)


def _build_causal_node_evidence(
    *,
    statute_id: str,
    ops: tuple[LegalOperation, ...],
    effect_bindings: tuple[UKEffectOperationBinding, ...],
    apply_terminals: tuple[UKApplyTerminal, ...],
    write_audits: tuple[ObservedWriteAudit, ...],
    mutation_events: tuple[MutationEvent, ...],
    rows: tuple[UKComparisonRow, ...],
) -> tuple[UKDivergenceNodeEvidence, ...]:
    """Join production binding/terminal evidence to existing comparison rows.

    This is a projection-only join.  It never resolves a target or promotes a
    binding.  Evidence is admitted to a rooted comparison subject only when
    the already-emitted operation address is one of the comparison keys; a
    physical receipt/event that names a different path stays a typed finding
    instead of being forced into that subject.
    """

    comparison_keys = {row.key for row in rows}
    if not comparison_keys:
        return ()
    event_rows = list(mutation_events)
    audit_rows = list(write_audits)
    by_key: dict[UKComparisonNodeKey, _CausalEvidenceBucket] = {}

    def _bucket(key: UKComparisonNodeKey) -> _CausalEvidenceBucket:
        return by_key.setdefault(key, _CausalEvidenceBucket())

    for index, op in enumerate(ops):
        # Comparison snapshots carry the explicit ``body`` compartment root;
        # compiled body operations retain the historical ``root=None`` default.
        # Canonicalize only this projection key so the evidence join is exact
        # without changing the legal operation or replay target.
        comparison_address = (
            op.target
            if op.target.root is not None
            else dc_replace(op.target, root="body")
        )
        key = UKComparisonNodeKey(statute_id=statute_id, address=comparison_address)
        if key not in comparison_keys:
            continue
        bucket = _bucket(key)
        _append_unique_causal_value(bucket.operation_ids, op.op_id)

        if index < len(effect_bindings):
            binding = effect_bindings[index]
            if binding.op_id != op.op_id:
                _append_unique_causal_value(
                    bucket.finding_ids,
                    "uk_divergence_account_effect_binding_operation_mismatch",
                )
            elif (
                binding.status is UKEffectBindingStatus.BOUND
                and binding.effect_id
            ):
                _append_unique_causal_value(
                    bucket.source_effect_ids,
                    binding.effect_id,
                )
            else:
                _append_unique_causal_value(
                    bucket.finding_ids,
                    binding.reason_code,
                )
        else:
            _append_unique_causal_value(
                bucket.finding_ids,
                "uk_divergence_account_effect_binding_missing",
            )

        terminal: UKApplyTerminal | None = next(
            (
                candidate
                for candidate in apply_terminals
                if candidate.input_index == index and candidate.op_id == op.op_id
            ),
            None,
        )
        if terminal is None:
            _append_unique_causal_value(
                bucket.finding_ids,
                "uk_divergence_account_apply_terminal_missing",
            )
        else:
            _append_unique_causal_value(
                bucket.apply_terminals,
                terminal,
                identity=lambda value: f"{value.input_index}:{value.op_id}",
            )
            if terminal.status is not UKApplyTerminalStatus.LANDED:
                _append_unique_causal_value(
                    bucket.finding_ids,
                    terminal.reason_code,
                )

        expected_path = rooted_tree_path_from_legal_address(op.target)
        if terminal is not None and terminal.write_receipt is not None:
            receipt = terminal.write_receipt
            if receipt.bound_target_path == expected_path:
                _append_unique_causal_value(
                    bucket.receipts,
                    receipt,
                    identity=lambda value: value.op_id,
                )
            else:
                _append_unique_causal_value(
                    bucket.finding_ids,
                    "uk_divergence_account_receipt_physical_path_not_logical_target",
                )

        matching_audit_index = next(
            (
                audit_index
                for audit_index, audit in enumerate(audit_rows)
                if audit.op_id == op.op_id
                and expected_path in audit.receipt_declared_paths
            ),
            None,
        )
        if matching_audit_index is not None:
            audit = audit_rows.pop(matching_audit_index)
            _append_unique_causal_value(
                bucket.write_audits,
                audit,
                identity=lambda value: value.op_id,
            )

        matching_event_index = next(
            (
                event_index
                for event_index, event in enumerate(event_rows)
                if event.op_id == op.op_id
                and event.resolved_target_path == expected_path
                and event.resolved_target_ordinals == op.target.ordinals
            ),
            None,
        )
        if matching_event_index is not None:
            event = event_rows.pop(matching_event_index)
            _append_unique_causal_value(
                bucket.mutation_events,
                event,
                identity=lambda value: value.intrinsic_operation_id or value.op_id,
            )

    evidence: list[UKDivergenceNodeEvidence] = []
    for key in sorted(
        by_key,
        key=lambda item: (
            item.root,
            item.address.path,
            item.address.ordinals,
            item.address.special.value if item.address.special is not None else "",
        ),
    ):
        bucket = by_key[key]
        evidence.append(
            UKDivergenceNodeEvidence(
                key=key,
                source_effect_ids=tuple(bucket.source_effect_ids),
                operation_ids=tuple(bucket.operation_ids),
                receipts=tuple(bucket.receipts),
                write_audits=tuple(bucket.write_audits),
                mutation_events=tuple(bucket.mutation_events),
                apply_terminals=tuple(bucket.apply_terminals),
                finding_ids=tuple(bucket.finding_ids),
            )
        )
    return tuple(evidence)


def dump_uk_statute(
    statute_id: str,
    *,
    compact: bool = True,
    section_filter: str | None = None,
    db_path: Path | None = None,
    comparison_version: str = "v2",
    divergence_account_out: list[UKDivergenceAccount] | None = None,
    accepted_subset_audit_out: list[UKAcceptedSubsetAudit] | None = None,
    replay_coordinate: UKLegalStateCoordinate | None = None,
    oracle_coordinate: UKLegalStateCoordinate | None = None,
) -> str:
    """Compute replay-vs-oracle EID+text diff for one UK statute.

    Returns an LLM-consumable string.  Never raises -- errors are surfaced in
    the returned string with an error marker.

    Args:
        statute_id:     e.g. "ukpga/1978/30"
        compact:        if True, omit identical nodes (only show divergences)
        section_filter: optional exact rendered-address match (case-insensitive).
            Zero or several v2 matches are returned as an error, not a clean review.
        db_path:        path to uk_legislation.farchive; defaults to the repo default
        divergence_account_out: optional evidence sink for the typed causal
            account.  The account is projection-only and does not alter the
            rendered legacy/v2 review output.
        accepted_subset_audit_out: optional evidence sink for the checker-derived
            accepted-operation certificate. A missing coordinate or source
            linkage is retained as a blocking audit result.
        replay_coordinate/oracle_coordinate: optional exact legal-state
            coordinates.  Supplying both activates the coordinate-gated
            assurance comparison; supplying only one is a blocking unknown.
            Omitting both preserves the v2 diagnostic comparison, which is not
            an assurance claim and remains blocked in the accepted-subset audit.
    """
    from farchive import Farchive
    from lawvm.tools.uk_replay import _archive_url_for_statute
    from lawvm.uk_legislation.uk_grafter import (
        extract_eid_map_bytes,
        parse_uk_statute_ir_bytes,
    )
    from lawvm.uk_legislation import uk_amendment_replay as uk_replay_module
    from lawvm.uk_legislation.source_adjudication import normalize_uk_replay_compare_eids

    resolved_db = db_path if db_path is not None else _DEFAULT_DB
    if comparison_version not in {"v1", "v2"}:
        raise ValueError("comparison_version must be 'v1' or 'v2'")
    if replay_coordinate is None and oracle_coordinate is None:
        coordinate_commensurability: UKCheckpointCommensurability | None = None
    elif replay_coordinate is None or oracle_coordinate is None:
        coordinate_commensurability = _missing_coordinate_commensurability(
            replay_coordinate,
            oracle_coordinate,
        )
    else:
        coordinate_commensurability = compare_uk_state_coordinates(
            replay_coordinate,
            oracle_coordinate,
        )
    if not resolved_db.exists():
        return (
            f"=== {statute_id} — UK structural review ERROR ===\n"
            f"Archive not found at {resolved_db}\n"
        )

    effect_feed_parse_rejections: list[dict[str, Any]] = []
    effect_diagnostics: list[dict[str, Any]] = []
    lowering_rejections: list[dict[str, Any]] = []
    authority_rejections: list[dict[str, Any]] = []
    effect_accounts: list[UKEffectFeedAccountHead] = []
    mutation_events: list[MutationEvent] = []
    write_receipts: list[WriteReceipt] = []
    write_audits: list[ObservedWriteAudit] = []
    effect_bindings: list[UKEffectOperationBinding] = []
    apply_terminals: list[UKApplyTerminal] = []
    collect_operation_evidence = (
        divergence_account_out is not None or accepted_subset_audit_out is not None
    )

    with Farchive(resolved_db, readonly=True) as archive:
        replay_pit_date = _coordinate_pit_date(replay_coordinate)
        oracle_pit_date = _keeper_pit_date(oracle_coordinate)
        if (
            oracle_coordinate is not None
            and oracle_coordinate.keeper_manifestation.kind
            is UKKeeperManifestationKind.POINT_IN_TIME
            and oracle_pit_date is None
        ):
            reason = (
                "keeper PIT manifestation date is missing, invalid, or differs "
                "from the typed legal_as_of coordinate"
            )
            if coordinate_commensurability is None:
                coordinate_commensurability = UKCheckpointCommensurability(
                    left_digest=(
                        replay_coordinate.coordinate_digest
                        if replay_coordinate is not None
                        else ""
                    ),
                    right_digest=oracle_coordinate.coordinate_digest,
                    status=UKCheckpointCommensurabilityStatus.NON_COMMENSURATE,
                    mismatched_dimensions=("keeper_manifestation.legal_as_of",),
                    reason=reason,
                )
            else:
                coordinate_commensurability = _block_coordinate(
                    coordinate_commensurability,
                    dimension="keeper_manifestation.legal_as_of",
                    reason=reason,
                )
        # 1. Load enacted base
        enacted_url = _archive_url_for_statute(statute_id, pit_date=None, enacted=True)
        base_bytes = archive.get(enacted_url)
        if base_bytes is None:
            return (
                f"=== {statute_id} — UK structural review ERROR ===\n"
                f"Enacted XML missing from archive: {enacted_url}\n"
            )
        base_source_assessment = assess_uk_source_manifestation(
            work_id=statute_id,
            requested_manifestation="enacted",
            source_locator=enacted_url,
            blob=base_bytes,
        )
        base_block_reason = _source_assessment_block_reason(
            base_source_assessment,
            require_nonempty=True,
        )
        if base_block_reason is not None:
            return (
                f"=== {statute_id} — UK structural review SOURCE_BLOCKED ===\n"
                f"Enacted source is not admitted as a replay base: {base_block_reason}\n"
            )
        base_ir = parse_uk_statute_ir_bytes(
            base_bytes,
            statute_id=statute_id,
            version_label="enacted",
            source_path=enacted_url,
        )

        # 2. Load oracle and extract EID+text maps.  v1 retains this map-based
        # diagnostic; v2 parses the oracle into the same rooted IR waist as
        # replay and never uses a bare EID as identity.
        oracle_url = _archive_url_for_statute(
            statute_id,
            pit_date=oracle_pit_date,
            enacted=False,
        )
        oracle_bytes = archive.get(oracle_url)
        if oracle_bytes is None:
            return (
                f"=== {statute_id} — UK structural review ERROR ===\n"
                f"Oracle XML missing from archive: {oracle_url}\n"
            )
        oracle_manifestation = (
            f"point_in_time:{oracle_pit_date}"
            if oracle_pit_date is not None
            else "latest_revised"
        )
        oracle_source_assessment = assess_uk_source_manifestation(
            work_id=statute_id,
            requested_manifestation=oracle_manifestation,
            source_locator=oracle_url,
            blob=oracle_bytes,
        )
        oracle_block_reason = _source_assessment_block_reason(
            oracle_source_assessment,
            require_nonempty=False,
        )
        if oracle_block_reason is not None:
            if coordinate_commensurability is None:
                coordinate_commensurability = UKCheckpointCommensurability(
                    left_digest="",
                    right_digest="",
                    status=UKCheckpointCommensurabilityStatus.UNKNOWN,
                    mismatched_dimensions=("source_manifestation",),
                    reason=oracle_block_reason,
                )
            else:
                coordinate_commensurability = _block_coordinate(
                    coordinate_commensurability,
                    dimension="source_manifestation",
                    reason=oracle_block_reason,
                )
        if (
            oracle_coordinate is not None
            and coordinate_commensurability is not None
            and coordinate_commensurability.status
            is UKCheckpointCommensurabilityStatus.EXACT
            and hashlib.sha256(oracle_bytes).hexdigest()
            != oracle_coordinate.keeper_manifestation.digest
        ):
            coordinate_commensurability = _block_coordinate(
                coordinate_commensurability,
                dimension="keeper_manifestation_digest",
                reason="keeper manifestation digest does not match the archived oracle bytes",
            )
        oracle_ir = parse_uk_statute_ir_bytes(
            oracle_bytes,
            statute_id=statute_id,
            version_label="oracle",
            source_path=oracle_url,
        )
        oracle_data = extract_eid_map_bytes(oracle_bytes, pit_date=oracle_pit_date)
        eid_map: dict[str, str] = oracle_data.get("eid_map", {})
        text_map: dict[str, str] = oracle_data.get("text_map", {})
        oracle_physical_eid_aliases: dict[str, str] = oracle_data.get(
            "physical_eid_aliases", {}
        )
        oracle_visible_number_eid_aliases: dict[str, str] = oracle_data.get(
            "visible_number_eid_aliases", {}
        )
        # oracle current EIDs (raw, before normalization)
        current_eids: set[str] = set(eid_map.values())

        # 3. Compile ops
        pipeline = uk_replay_module.UKReplayPipeline(_REPO_ROOT)
        regime = (
            UKReplayRegime.source_first()
            if comparison_version == "v2"
            else UKReplayRegime.legacy_diagnostic_v1()
        )
        ops = pipeline.compile_ops_for_statute(
            statute_id,
            pit_date=replay_pit_date,
            archive=archive,
            allow_metadata_backfill=regime.allow_metadata_backfill,
            applicability_mode=regime.applicability_mode,
            authority_mode=regime.authority_mode,
            allow_metadata_only_effects=regime.allow_metadata_only_effects,
            effect_feed_parse_rejections_out=effect_feed_parse_rejections,
            effect_diagnostics_out=effect_diagnostics,
            lowering_rejections_out=lowering_rejections,
            authority_rejections_out=authority_rejections,
            effect_account_out=(
                effect_accounts
                if divergence_account_out is not None
                or accepted_subset_audit_out is not None
                or replay_coordinate is not None
                or oracle_coordinate is not None
                else None
            ),
            effect_bindings_out=(effect_bindings if collect_operation_evidence else None),
        )

        # 4. Apply ops
        replayed_ir = pipeline.apply_ops(
            base_ir,
            ops,
            eid_map=eid_map,
            text_map=text_map,
            allow_oracle_alignment=regime.allow_oracle_alignment,
            mutation_events_out=mutation_events if collect_operation_evidence else None,
            write_receipts_out=write_receipts if collect_operation_evidence else None,
            write_audits_out=write_audits if collect_operation_evidence else None,
            apply_terminals_out=(apply_terminals if collect_operation_evidence else None),
        )
        if (
            replay_coordinate is not None
            and coordinate_commensurability is not None
            and coordinate_commensurability.status
            is UKCheckpointCommensurabilityStatus.EXACT
            and (
                not effect_accounts
                or effect_accounts[0].account_root
                != replay_coordinate.effect_checkpoint.account_root
            )
        ):
            coordinate_commensurability = _block_coordinate(
                coordinate_commensurability,
                dimension="effect_account_root",
                reason="replay effect account root does not match the supplied coordinate checkpoint",
            )

    replay_snapshot = snapshot_from_ir(replayed_ir)
    oracle_snapshot = snapshot_from_ir(oracle_ir)
    diagnostic_rows = compare_snapshots(replay_snapshot, oracle_snapshot)
    coordinate_comparison = _coordinate_guarded_comparison(
        replay_snapshot,
        oracle_snapshot,
        replay_coordinate=replay_coordinate,
        oracle_coordinate=oracle_coordinate,
        commensurability=coordinate_commensurability,
    )
    rows = (
        coordinate_comparison.rows
        if coordinate_comparison is not None
        else diagnostic_rows
    )
    causal_node_evidence = (
        _build_causal_node_evidence(
            statute_id=statute_id,
            ops=tuple(ops),
            effect_bindings=tuple(effect_bindings),
            apply_terminals=tuple(apply_terminals),
            write_audits=tuple(write_audits),
            mutation_events=tuple(mutation_events),
            rows=diagnostic_rows,
        )
        if divergence_account_out is not None
        else ()
    )

    if divergence_account_out is not None:
        source = UKDivergenceSourceWitness.from_assessment(
            oracle_source_assessment
        )
        effect_coordinate_dispositions: tuple[UKEffectCoordinateDisposition, ...] = ()
        if effect_accounts:
            effect_account = effect_accounts[0]
            temporal_extent_dispositions = derive_uk_temporal_extent_dispositions(
                effect_account.records,
                effect_diagnostics,
            )
            effect_coordinate_dispositions = derive_uk_effect_coordinate_dispositions(
                effect_account.records,
                temporal_extent_dispositions,
            )
        divergence_account_out.append(
            build_uk_divergence_account_for_snapshots(
                replayed_ir,
                oracle_ir,
                source=source,
                effect_account=effect_accounts[0] if effect_accounts else None,
                commensurability=coordinate_commensurability,
                effect_coordinate_dispositions=effect_coordinate_dispositions,
                node_evidence=causal_node_evidence,
            )
        )

    if accepted_subset_audit_out is not None:
        account = effect_accounts[0] if effect_accounts else None
        operation_sequence = tuple(ops)
        receipt_bindings: list[tuple[WriteReceipt, int | None]] = []
        terminal_positions = tuple(terminal.input_index for terminal in apply_terminals)
        terminal_account_complete = terminal_positions == tuple(range(len(operation_sequence)))
        if terminal_account_complete:
            for terminal in apply_terminals:
                if (
                    terminal.status is UKApplyTerminalStatus.LANDED
                    and terminal.write_receipt is not None
                ):
                    receipt_bindings.append((terminal.write_receipt, terminal.input_index))
        else:
            unused_indices_by_id: dict[str, list[int]] = {}
            for index, op in enumerate(operation_sequence):
                unused_indices_by_id.setdefault(op.op_id, []).append(index)
            for receipt in write_receipts:
                candidates = unused_indices_by_id.get(receipt.op_id, [])
                selected_index: int | None = None
                # Legacy compatibility fallback is retained only when the
                # typed terminal account is absent; production collection above
                # is positional and never assigns a receipt by op-id order.
                for candidate_index in candidates:
                    candidate = operation_sequence[candidate_index]
                    if candidate.target.path == receipt.bound_target_path:
                        selected_index = candidate_index
                        break
                if selected_index is None and candidates:
                    selected_index = candidates[0]
                if selected_index is not None:
                    candidates.remove(selected_index)
                receipt_bindings.append((receipt, selected_index))
        accepted_indices = tuple(
            sorted(
                index
                for _, index in receipt_bindings
                if index is not None
            )
        )
        accepted_index_set = set(accepted_indices)
        rejected_indices = tuple(
            index
            for index in range(len(operation_sequence))
            if index not in accepted_index_set
        )
        rejected_ids = [operation_sequence[index].op_id for index in rejected_indices]

        event_queues: dict[str, list[MutationEvent]] = {}
        for event in mutation_events:
            event_queues.setdefault(event.op_id, []).append(event)
        audit_queues: dict[str, list[ObservedWriteAudit]] = {}
        for audit in write_audits:
            audit_queues.setdefault(audit.op_id, []).append(audit)
        side_channel_findings: list[UKAcceptedSubsetFinding] = []
        evidence_rows: list[UKAcceptedOperationEvidence] = []
        for receipt, operation_index in receipt_bindings:
            # Structural review does not yet receive a legal-state coordinate;
            # keep the accepted lane visibly blocked instead of fabricating a
            # digest or widening the evidence carrier with an empty value.
            if not effect_accounts or operation_index is None:
                continue
            op = operation_sequence[operation_index]
            if account is None:
                continue
            binding = (
                effect_bindings[operation_index]
                if operation_index < len(effect_bindings)
                else None
            )
            effect_id = (
                binding.effect_id
                if binding is not None
                and binding.op_id == op.op_id
                and binding.status is UKEffectBindingStatus.BOUND
                and binding.effect_id
                else None
            )
            if effect_id is None:
                continue
            occurrences = tuple(
                occurrence
                for occurrence in account.occurrences
                if occurrence.effect_id == effect_id
            )
            matching_events = event_queues.get(receipt.op_id, [])
            matching_audits = audit_queues.get(receipt.op_id, [])
            event = matching_events.pop(0) if matching_events else None
            audit = matching_audits.pop(0) if matching_audits else None
            if len(occurrences) != 1 or event is None or audit is None:
                continue
            evidence_rows.append(
                UKAcceptedOperationEvidence(
                    operation_id=receipt.op_id,
                    target=UKComparisonNodeKey(
                        statute_id=statute_id,
                        address=op.target,
                    ),
                    source_effect_id=effect_id,
                    source_occurrence_id=occurrences[0].occurrence_id,
                    source_account_root=account.account_root,
                    coordinate_digest=(
                        coordinate_commensurability.left_digest
                        if coordinate_commensurability is not None
                        and coordinate_commensurability.status
                        is UKCheckpointCommensurabilityStatus.EXACT
                        else ""
                    ),
                    receipt=receipt,
                    write_audit=audit,
                    mutation_event=event,
                    operation_index=operation_index,
                )
            )
        for orphan_event_rows in event_queues.values():
            for event in orphan_event_rows:
                side_channel_findings.append(
                    UKAcceptedSubsetFinding(
                        operation_id=event.op_id,
                        rule_id=UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID,
                        reason=(
                            "mutation event has no one-to-one accepted receipt/evidence "
                            "binding"
                        ),
                    )
                )
        for orphan_audit_rows in audit_queues.values():
            for audit in orphan_audit_rows:
                side_channel_findings.append(
                    UKAcceptedSubsetFinding(
                        operation_id=audit.op_id,
                        rule_id=UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID,
                        reason=(
                            "independent write audit has no one-to-one accepted "
                            "receipt/evidence binding"
                        ),
                    )
                )
        accepted_subset_audit_out.append(
            build_uk_accepted_subset_audit(
                tuple(op.op_id for op in operation_sequence),
                accepted_operation_ids=tuple(receipt.op_id for receipt in write_receipts),
                rejected_operation_ids=tuple(rejected_ids),
                evidence=tuple(evidence_rows),
                source_account=account,
                commensurability=coordinate_commensurability,
                accepted_operation_indices=accepted_indices,
                rejected_operation_indices=rejected_indices,
                side_channel_findings=tuple(side_channel_findings),
            )
        )

    if comparison_version == "v2":
        counts = comparison_counts(rows)
        n_rejections = (
            len(effect_feed_parse_rejections)
            + len(lowering_rejections)
            + len(authority_rejections)
        )
        lines = [
            f"=== {statute_id} — UK structural review ===",
            "Source-first: metadata_backfill=False oracle_alignment=False authority=source_text_only",
            _source_assessment_header("enacted", base_source_assessment),
            _source_assessment_header("oracle", oracle_source_assessment),
            (
                "Assurance coordinate: "
                + (
                    (
                        f"{coordinate_comparison.commensurability.status.value} "
                        f"({coordinate_comparison.commensurability.reason})"
                    )
                    if coordinate_comparison is not None
                    else "not supplied; v2 rows are diagnostic-only"
                )
            ),
            (
                f"Compile: ops={len(ops)}  rejections={n_rejections}  "
                f"rows={len(rows)}  collisions={counts[UKComparisonDisposition.COLLISION]}"
            ),
            f"Archive: {resolved_db}",
            "",
        ]
        if coordinate_comparison is not None and not coordinate_comparison.comparable:
            lines.extend(
                [
                    "!COORDINATE_BLOCKED",
                    "  no rooted comparison rows emitted until legal-state coordinates are commensurate",
                ]
            )
        else:
            rendered = _render_v2_diff(
                rows, compact=compact, section_filter=section_filter
            )
            if rendered[:1] == ["=== UK structural review ERROR ==="]:
                return "\n".join(rendered) + "\n"
            lines.extend(rendered)
        return "\n".join(lines) + "\n"

    # 5. Collect replay EID texts (raw EID -> raw text) + tree-leaf EIDs
    replay_eid_texts, replay_leaf_eids = _collect_replay_eid_texts(replayed_ir)
    replayed_eids: set[str] = set(replay_eid_texts)

    # 6. Normalize both sets with the canonical normalizer (consistent with uk-misses)
    replay_compare_eids, oracle_compare_eids = normalize_uk_replay_compare_eids(
        replayed_eids,
        current_eids,
        oracle_physical_eid_aliases=oracle_physical_eid_aliases,
        oracle_visible_number_eid_aliases=oracle_visible_number_eid_aliases,
    )

    # 7. Build norm->raw lookup for replay (needed to find text for normalized EIDs)
    replay_norm_to_raw = _build_norm_to_raw(replayed_eids)

    # 8. Build norm-keyed oracle text map for apples-to-apples text comparison
    oracle_norm_text_map = _build_oracle_norm_text_map(text_map)

    # 9. Classify each normalized EID
    classified = _classify_eids(
        replay_eid_texts,
        oracle_norm_text_map,
        replay_norm_set=frozenset(replay_compare_eids),
        oracle_norm_set=frozenset(oracle_compare_eids),
        replay_norm_to_raw=replay_norm_to_raw,
        replay_leaf_eids=frozenset(replay_leaf_eids),
    )

    # 10. Compute header stats
    common = replay_compare_eids & oracle_compare_eids
    only_oracle = oracle_compare_eids - replay_compare_eids
    only_replay = replay_compare_eids - oracle_compare_eids
    similarity = len(common) / max(len(replay_compare_eids), len(oracle_compare_eids), 1)

    n_rejections = (
        len(effect_feed_parse_rejections)
        + len(lowering_rejections)
        + len(authority_rejections)
    )

    # 11. Render
    lines: list[str] = [
        f"=== {statute_id} — UK structural review ===",
        _source_assessment_header("enacted", base_source_assessment),
        _source_assessment_header("oracle", oracle_source_assessment),
        (
            f"Similarity: {similarity:.1%}  "
            f"replay={len(replay_compare_eids)}  oracle={len(oracle_compare_eids)}  "
            f"common={len(common)}  "
            f"only_replay={len(only_replay)}  only_oracle={len(only_oracle)}"
        ),
        f"Compile: ops={len(ops)}  rejections={n_rejections}",
        f"Archive: {resolved_db}",
        "",
    ]
    lines.extend(
        _render_diff(classified, compact=compact, section_filter=section_filter)
    )

    return "\n".join(lines) + "\n"
