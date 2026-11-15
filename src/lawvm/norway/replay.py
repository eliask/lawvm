"""Norway point-in-time replay over local Lovdata public archives.

This path is intentionally narrower than EE/UK:

- it uses local public bulk archives, not authenticated Lovdata endpoints
- it is reliable for post-2001 acts whose original LTI promulgation is present
- commencement handling is currently act-level and coarse

The core goal is to make the Norway archive stack executable without pretending
that authenticated structuredRules/timeline services are already available.
"""
import sys
from dataclasses import dataclass, field, replace as dc_replace
from pathlib import Path
from typing import Any

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.filter_result import FilterResult, RejectedItem
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.target_resolution import (
    SCOPE_CONFIDENCE_EXPLICIT_SOURCE,
    TARGET_REJECTED,
    TARGET_RESOLUTION_FAMILY,
    TargetResolutionCandidate,
    TargetResolutionCoverage,
)
from lawvm.core.ir import IRStatute, LegalOperation
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.temporal import TemporalEvent
from lawvm.core.temporal_resolution import (
    TEMPORAL_FUTURE_EFFECTIVE_DATE,
    TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
    TEMPORAL_UNRESOLVED_CONTINGENT,
    TemporalResolutionEvidence,
    TemporalResolutionStatus,
)
from lawvm.core.write_receipt import WriteReceipt
from lawvm.norway.commencement import (
    apply_no_commencement_overrides,
    load_no_commencement_overrides,
    no_unresolved_contingent_commencement_event,
)
from lawvm.norway.grafter import (
    NOHeadingGroup,
    NO_PARSE_REPLACE_PROMOTED_TO_INSERT_FOR_RENUMBER,
    apply_no_ops_conserved,
    iter_no_document_change_ops,
    parse_no_heading_groups,
    parse_no_statute,
)
from lawvm.norway.index import NOAmendmentIndex, build_no_amendment_index, load_no_amendment_index
from lawvm.norway.sources import (
    effective_date_from_amendment,
    load_no_amendment_artifact_bytes,
    load_no_original_lti_bytes,
    resolve_no_source_path,
)
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.core.regex_safety import compile_classifier_regex

_ISO_DATE_RE = compile_classifier_regex(
    r"\b\d{4}-\d{2}-\d{2}\b",
    classifier_id="norway.replay.ISO_DATE_RE",
    enable_prefilter=False,
)
NO_REPLAY_MISSING_AMENDMENT_SOURCE = "no_replay_missing_amendment_source"
NO_REPLAY_CONTINGENT_COMMENCEMENT_SKIPPED = "no_replay_contingent_commencement_skipped"
NO_REPLAY_UNKNOWN_EFFECTIVE_SKIPPED = "no_replay_unknown_effective_skipped"
NO_REPLAY_FUTURE_EFFECTIVE_SKIPPED = "no_replay_future_effective_skipped"
NO_REPLAY_NO_MATCHING_CHANGE_GROUP = "no_replay_no_matching_change_group"
NO_REPLAY_HEADING_GROUP_MIGRATION_CARRIER_MISSING = (
    "no_replay_heading_group_migration_carrier_missing"
)

# Back-compat for tests and call sites that imported the helper from replay.py.
_effective_date_from_amendment = effective_date_from_amendment


def _no_replay_no_matching_change_group_target_resolution_coverage(
    *,
    rule_id: str,
    reason: str,
    expected_base_id: str,
    parsed_group_bases: tuple[str, ...],
) -> TargetResolutionCoverage:
    """Build no-matching-change-group coverage as the typed carrier.

    Projection to diagnostic detail is the caller's job at the nest.
    """

    candidates = tuple(
        TargetResolutionCandidate(
            target=base,
            reason="parsed_change_group_base",
        )
        for base in parsed_group_bases
    )
    return TargetResolutionCoverage(
        rule_id=rule_id,
        phase="replay",
        reason=reason,
        resolution_status=TARGET_REJECTED,
        source_target=expected_base_id,
        candidate_count=len(candidates),
        candidates=candidates,
        scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE,
        blocking=True,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.RECORD,
        detail={"expected_base_id": expected_base_id},
    )


def _no_replay_no_matching_change_group_adjudication(
    *,
    source_id: str,
    norm_base_id: str,
    effective_date: str,
    parsed_group_bases: tuple[str, ...],
    parser_adjudication_count: int,
) -> CompileAdjudication:
    rule_id = NO_REPLAY_NO_MATCHING_CHANGE_GROUP
    reason = "parsed_change_groups_did_not_target_indexed_base"
    message = (
        "Norway replay skipped amendment: parsed change groups did not target "
        "the indexed base act."
    )
    typed_target_resolution = _no_replay_no_matching_change_group_target_resolution_coverage(
        rule_id=rule_id,
        reason=reason,
        expected_base_id=norm_base_id,
        parsed_group_bases=parsed_group_bases,
    )
    return CompileAdjudication(
        kind=rule_id,
        message=message,
        source_statute=source_id,
        blocking=True,
        phase="replay",
        detail=diagnostic_detail(
            rule_id=rule_id,
            phase="replay",
            family=TARGET_RESOLUTION_FAMILY,
            reason=reason,
            blocking=True,
            strict_disposition="block",
            quirks_disposition=QuirksDisposition.RECORD,
            detail={
                "base_id": norm_base_id,
                "effective_date": effective_date,
                "parsed_group_bases": parsed_group_bases,
                "parser_adjudication_count": parser_adjudication_count,
                "target_resolution": typed_target_resolution.to_diagnostic_detail(),
            },
        ),
    )


def _no_replay_skip_adjudication(
    *,
    kind: str,
    message: str,
    source_id: str,
    phase: str,
    detail: dict[str, Any],
    blocking: bool,
) -> CompileAdjudication:
    normalized_detail = diagnostic_detail(
        rule_id=kind,
        phase=phase,
        blocking=blocking,
        detail=detail,
        source_id=source_id,
    )
    return CompileAdjudication(
        kind=kind,
        message=message,
        source_statute=source_id,
        blocking=blocking,
        phase=phase,
        detail=normalized_detail,
    )


def _no_replay_temporal_skip_evidence(
    *,
    kind: str,
    message: str,
    source_id: str,
    temporal_status: TemporalResolutionStatus,
    detail: dict[str, Any],
    blocking: bool,
    effective_date: str = "",
    as_of: str = "",
) -> TemporalResolutionEvidence:
    """Build temporal skip evidence as the typed carrier.

    Projection to diagnostic detail is the caller's job at the nest.
    """

    return TemporalResolutionEvidence(
        rule_id=kind,
        phase="temporal",
        reason=message,
        temporal_evidence_status=temporal_status,
        blocking=blocking,
        effective_date=effective_date,
        as_of=as_of,
        detail={
            "source_id": source_id,
            **detail,
        },
    )


def _no_replay_temporal_skip_adjudication(
    *,
    kind: str,
    message: str,
    source_id: str,
    temporal_status: TemporalResolutionStatus,
    detail: dict[str, Any],
    blocking: bool,
    effective_date: str = "",
    as_of: str = "",
) -> CompileAdjudication:
    normalized_detail = _no_replay_temporal_skip_evidence(
        kind=kind,
        message=message,
        source_id=source_id,
        temporal_status=temporal_status,
        detail=detail,
        blocking=blocking,
        effective_date=effective_date,
        as_of=as_of,
    ).to_diagnostic_detail()
    return CompileAdjudication(
        kind=kind,
        message=message,
        source_statute=source_id,
        blocking=blocking,
        phase="temporal",
        detail=normalized_detail,
    )


@dataclass
class NOReplayResult:
    base_id: str
    as_of: str
    base_title: str = ""
    base_source_id: str = ""
    replayed: IRStatute | None = None
    amendments_scanned: list[str] = field(default_factory=list)
    amendments_applied: list[str] = field(default_factory=list)
    amendments_skipped_future: list[str] = field(default_factory=list)
    amendments_skipped_contingent: list[str] = field(default_factory=list)
    # Pending-decree events for contingent withholds. The effective date stays empty.
    unresolved_commencement_events: list[TemporalEvent] = field(default_factory=list)
    amendments_skipped_unknown_effective: list[str] = field(default_factory=list)
    amendments_skipped_missing_source: list[str] = field(default_factory=list)
    adjudications: list[CompileAdjudication] = field(default_factory=list)
    n_ops: int = 0
    error: str | None = None
    # §1.8 typed receipts for archive members that declared more bytes than
    # ``$LAWVM_MAX_ARCHIVE_MEMBER_BYTES`` and were skipped by the underlying
    # Lovdata tarball loaders (``load_no_amendment_artifact_bytes`` /
    # ``_iter_current_artifacts_from_dir`` / etc.). Populated by
    # :func:`replay_no_to_pit` threading a sink into
    # ``load_no_amendment_artifact_bytes`` — the production-lane fire-drill
    # (§2.9 guard-liveness). Without this field the typed-receipt upgrade at
    # the loader level exists but is unreachable from production: a guard
    # that exists but is unreachable from the production lane is the §2.9
    # worst-class silent failure. Receipt shape: ``RejectedItem[str]``
    # where ``item`` is the rejected ``member_name`` and ``reason_code`` is
    # ``no_archive_member_too_large``; ``blocking=False`` (the cap is
    # operator-tunable; over-retention per §0). The companion §1.8 receipt
    # for missing-source amendments stays in
    # ``amendments_skipped_missing_source`` + ``adjudications`` (the prior
    # surface, preserved).
    archive_rejected_items: list[RejectedItem[str]] = field(default_factory=list)
    # Typed apply-result conservation receipt (AGENTS.md §1.8 + §2.9
    # guard-liveness). Populated when the production apply lane routes
    # through ``apply_no_ops_conserved``: partitions every input op into
    # ``accepted_items`` (its binding landed in ``replayed``) or
    # ``rejected_items`` (its replay skipped, with a typed ``RejectedItem``
    # witness carrying ``reason`` / ``reason_code`` / ``blocking``). Without
    # this field the conserved wrapper exists but is unreachable from
    # production — the §2.9 worst-class silent failure (a guard that exists
    # but is unreachable from the production lane).
    apply_filter_result: FilterResult[LegalOperation] | None = None
    # Per-op landed-write receipts (AGENTS.md §2.3 +
    # notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md §4). Populated when the
    # production apply lane routes through ``apply_no_ops_conserved`` with
    # ``emit_receipts=True`` (the §2.9 guard-liveness fix so the receipt
    # lane is reachable from production, not just from tests via
    # ``no_replay_write_receipts``). Each receipt records the landed
    # footprint (created/replaced/removed/renumbered paths) plus pre/post
    # structural subtree hashes per op, and the ``migration_rule_ids`` stamp
    # that explains the bound→landed divergence on a RENUMBER
    # (``no_section_renumber_relabel`` — mirrors SE's ``se_renumber_relabel``
    # at sweden/fetch.py:3497). Mirrors SE's ``write_receipts`` surface on
    # the production result carrier.
    write_receipts: tuple[WriteReceipt, ...] = ()


def _normalize_base_id(base_id: str) -> str:
    if base_id.startswith("no/"):
        return base_id
    if base_id.startswith("lov/"):
        return f"no/{base_id}"
    raise ValueError(f"unsupported Norway base_id: {base_id!r}")


def _no_ref_kind_and_date(norm_base_id: str) -> tuple[str, str, str]:
    """Split a normalized Norway ``base_id`` into ``(no, ref_kind, date_part)``.

    The canonical form is ``no/<ref_kind>/<YYYY-MM-DD-N>``; ``_normalize_base_id``
    accepts any ``no/...`` prefix, but the downstream consumer
    (``_no, ref_kind, date_part = norm_base_id.split("/", 2)``) silently crashed
    with a raw :class:`ValueError` when fewer than three ``/``-segments were
    present (e.g. ``no/lov``). The crash escaped the catch around
    ``_normalize_base_id`` and surfaced to the CLI as a bare Python
    traceback — the §1.10 invisible-silent-failure smell, just the loud side
    of it.

    This helper fails the same way ``_normalize_base_id`` does — raising a
    typed :class:`ValueError` whose message names the malformed id — so the
    surrounding ``try: ... except ValueError as exc: return NOReplayResult(error=...)``
    in :func:`replay_no_to_pit` surfaces the bad shape as a typed
    ``NOReplayResult.error`` rather than a raw crash.

    The caller disciplines the ``raw_date_part`` further (the leading 4 digits
    form the year); see the call site.
    """
    parts = norm_base_id.split("/", 2)
    if len(parts) < 3:
        raise ValueError(
            f"unsupported Norway base_id (expected no/<kind>/<date>, got {norm_base_id!r})"
        )
    return parts[0], parts[1], parts[2]


def _no_heading_group_members(group: NOHeadingGroup) -> tuple[str, ...]:
    """Source-named endpoints. A range is not expanded into tree members."""
    if group.start_label == group.end_label:
        return (group.start_label,)
    return (group.start_label, group.end_label)


def _no_replay_heading_group_refused_adjudication(
    *,
    source_id: str,
    effective_date: str,
    group: NOHeadingGroup,
) -> CompileAdjudication:
    """Refuse a heading regroup the source-bound path cannot carry.

    Norway apply admits replace, repeal, insert, renumber, and text replace.
    A deloverskrift moves an explicit member set under a new container. That
    needs a migration carrier. ``NOHeadingGroup.sequence`` restarts in each
    amendment document and is not that carrier. The tree is left unchanged.
    """
    message = (
        "Norway replay refused an unbound post-replay heading write; "
        "the migration carrier is the missing premise. The tree is unchanged."
    )
    members = _no_heading_group_members(group)
    return CompileAdjudication(
        kind=NO_REPLAY_HEADING_GROUP_MIGRATION_CARRIER_MISSING,
        message=message,
        source_statute=source_id,
        blocking=True,
        phase="replay",
        detail=diagnostic_detail(
            rule_id=NO_REPLAY_HEADING_GROUP_MIGRATION_CARRIER_MISSING,
            phase="replay",
            blocking=True,
            family="migration_or_lineage",
            reason="the migration carrier is the missing premise",
            message=message,
            source_id=source_id,
            effective_date=effective_date,
            start_label=group.start_label,
            end_label=group.end_label,
            title=group.title,
            document_sequence=group.sequence,
            members=members,
            checked_outcome="refused_tree_unchanged",
            missing_premise="migration carrier",
        ),
    )


def _source_date_from_id(source_id: str) -> str:
    try:
        _no, _kind, date_part = source_id.split("/", 2)
    except ValueError:
        return ""
    return date_part


def replay_no_to_pit(
    base_id: str,
    as_of: str,
    data_dir: Path | None = None,
    index: NOAmendmentIndex | None = None,
    index_path: Path | None = None,
    commencement_path: Path | None = None,
    strict_action_family: bool = False,
    verbose: bool = False,
) -> NOReplayResult:
    """Replay Norway amendment acts through ``as_of`` using local public archives."""
    def _log(msg: str) -> None:
        if verbose:
            print(f"  {msg}", file=sys.stderr)

    data_dir = resolve_no_source_path(data_dir)
    if index is None and index_path is not None:
        index = load_no_amendment_index(index_path)
    if index is None:
        index = build_no_amendment_index(data_dir)
    if commencement_path is not None:
        overrides = load_no_commencement_overrides(commencement_path)
        index = apply_no_commencement_overrides(index, overrides)
    try:
        norm_base_id = _normalize_base_id(base_id)
    except ValueError as exc:
        return NOReplayResult(base_id=base_id, as_of=as_of, error=str(exc))

    result = NOReplayResult(base_id=norm_base_id, as_of=as_of)
    try:
        _no, ref_kind, date_part = _no_ref_kind_and_date(norm_base_id)
    except ValueError as exc:
        # Surface a malformed ``no/<single-segment>`` shape (e.g. ``no/lov``)
        # as a typed ``NOReplayResult.error`` rather than a bare Python
        # traceback (§1.10: never silently crash; fail loud with a named
        # diagnostic). Reaches here because ``_normalize_base_id`` accepts
        # any ``no/...`` prefix; this helper narrows the accepted shape to
        # the canonical ``no/<kind>/<date>``.
        result.error = str(exc)
        return result
    if ref_kind != "lov":
        result.error = f"unsupported Norway ref kind: {ref_kind}"
        return result
    try:
        year = int(date_part[:4])
    except ValueError:
        # ``date_part`` does not begin with a 4-digit year. The previous
        # bare ``int(date_part[:4])`` would crash the whole replay path with
        # a raw ValueError. Surface the malformed date_part as a typed
        # error carrying the offending id so triage does not have to
        # re-run replay to find it.
        result.error = (
            f"unsupported Norway base_id (date segment {date_part!r} in {norm_base_id!r} "
            "does not begin with a 4-digit year)"
        )
        return result
    base_bytes = load_no_original_lti_bytes(norm_base_id, data_dir)
    if base_bytes is None:
        result.error = f"no original-act source available for {norm_base_id} (year {year})"
        return result

    base_source_id = f"no/LTI/{norm_base_id.removeprefix('no/')}"
    result.base_source_id = base_source_id
    base_statute = parse_no_statute(base_bytes, norm_base_id)
    result.base_title = base_statute.title
    _log(f"Base loaded for {norm_base_id}: {base_statute.title}")

    ops: list[LegalOperation] = []
    candidates = [
        entry
        for entry in index.entries_for_base(norm_base_id)
    ]
    candidates.sort(key=lambda entry: entry.source_id)
    for entry in candidates:
        source_id = entry.source_id
        result.amendments_scanned.append(source_id)
        effective_date = entry.effective_date
        if entry.effective_status == "contingent":
            result.amendments_skipped_contingent.append(source_id)
            result.unresolved_commencement_events.append(
                no_unresolved_contingent_commencement_event(
                    raw_text=entry.raw_date_in_force,
                    source_id=source_id,
                    target_statute=norm_base_id,
                )
            )
            result.adjudications.append(
                _no_replay_temporal_skip_adjudication(
                    kind=NO_REPLAY_CONTINGENT_COMMENCEMENT_SKIPPED,
                    message="Norway replay skipped amendment: commencement is contingent and unresolved.",
                    source_id=source_id,
                    temporal_status=TEMPORAL_UNRESOLVED_CONTINGENT,
                    blocking=True,
                    detail={
                        "effective_status": entry.effective_status,
                    },
                )
            )
            continue
        if entry.effective_status in {"missing", "unknown"} or effective_date is None:
            result.amendments_skipped_unknown_effective.append(source_id)
            result.adjudications.append(
                _no_replay_temporal_skip_adjudication(
                    kind=NO_REPLAY_UNKNOWN_EFFECTIVE_SKIPPED,
                    message="Norway replay skipped amendment: effective date is missing or unknown.",
                    source_id=source_id,
                    temporal_status=TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
                    blocking=True,
                    detail={
                        "effective_status": entry.effective_status,
                    },
                )
            )
            continue
        if effective_date > as_of:
            result.amendments_skipped_future.append(source_id)
            result.adjudications.append(
                _no_replay_temporal_skip_adjudication(
                    kind=NO_REPLAY_FUTURE_EFFECTIVE_SKIPPED,
                    message="Norway replay skipped amendment: effective date is after the requested point in time.",
                    source_id=source_id,
                    temporal_status=TEMPORAL_FUTURE_EFFECTIVE_DATE,
                    blocking=False,
                    effective_date=effective_date,
                    as_of=as_of,
                    detail={
                        "effective_status": entry.effective_status,
                    },
                )
            )
            continue

        # Thread the §1.8 typed-receipt sink (AGENTS.md §1.8) — when
        # ``load_no_amendment_artifact_bytes`` skips an oversized archive
        # member, the typed ``RejectedItem`` witness lands in
        # ``result.archive_rejected_items`` (visible in the accumulator plane
        # downstream tooling reads, not a stderr line that disappears). The
        # ``None``-return branch below continues to surface the prior
        # missing-source adjudication — these are complementary §1.8 receipts:
        # the typed receipt explains WHY the bytes were unavailable
        # (oversize cap), the adjudication records the replay-side consequence
        # (amendment skipped). This is the §2.9 guard-liveness fix so the
        # typed-receipt upgrade at the loader level is reachable from the
        # production replay lane, not just from unit tests of the loader.
        html_bytes = load_no_amendment_artifact_bytes(
            source_id,
            entry.archive,
            entry.member_name,
            data_dir,
            rejected_items=result.archive_rejected_items,
        )
        if html_bytes is None:
            result.amendments_skipped_missing_source.append(source_id)
            result.adjudications.append(
                _no_replay_skip_adjudication(
                    kind=NO_REPLAY_MISSING_AMENDMENT_SOURCE,
                    message="Norway replay skipped amendment: source bytes not found.",
                    source_id=source_id,
                    phase="acquisition",
                    blocking=True,
                    detail={
                        "effective_date": effective_date,
                        "archive": entry.archive,
                        "member_name": entry.member_name,
                    },
                )
            )
            continue
        for group in parse_no_heading_groups(html_bytes, norm_base_id):
            result.adjudications.append(
                _no_replay_heading_group_refused_adjudication(
                    source_id=source_id,
                    effective_date=effective_date,
                    group=group,
                )
            )
        parser_adjudications: list[CompileAdjudication] = []
        parsed_groups = iter_no_document_change_ops(
            html_bytes,
            source_id,
            adjudications_out=parser_adjudications,
        )
        result.adjudications.extend(parser_adjudications)
        groups = [
            (group_base, group_ops)
            for group_base, group_ops in parsed_groups
            if group_base == norm_base_id
        ]
        if not groups:
            result.adjudications.append(
                _no_replay_no_matching_change_group_adjudication(
                    source_id=source_id,
                    norm_base_id=norm_base_id,
                    effective_date=effective_date,
                    parsed_group_bases=tuple(
                        group_base for group_base, _group_ops in parsed_groups
                    ),
                    parser_adjudication_count=len(parser_adjudications),
                )
            )
            continue
        for _group_base, group_ops in groups:
            for op in group_ops:
                if op.source is None:
                    ops.append(op)
                    continue
                ops.append(
                    dc_replace(
                        op,
                        source=dc_replace(
                            op.source,
                            enacted=_source_date_from_id(source_id),
                            effective=effective_date,
                        ),
                    )
                )
        if groups:
            result.amendments_applied.append(source_id)

    result.n_ops = len(ops)
    for op in ops:
        if NO_PARSE_REPLACE_PROMOTED_TO_INSERT_FOR_RENUMBER not in op.provenance_tags:
            continue
        result.adjudications.append(
            CompileAdjudication(
                kind=NO_PARSE_REPLACE_PROMOTED_TO_INSERT_FOR_RENUMBER,
                message=(
                    "Norway parser promoted replace to insert because the same target "
                    "is also renumbered in the amendment group."
                ),
                source_statute=op.source.statute_id if op.source else "",
                op_id=op.op_id,
                blocking=False,
                phase="parse",
                detail=diagnostic_detail(
                    rule_id=NO_PARSE_REPLACE_PROMOTED_TO_INSERT_FOR_RENUMBER,
                    phase="parse",
                    family="action_family_recovery",
                    blocking=False,
                    original_action="replace",
                    executed_action="insert",
                    target=str(op.target),
                ),
            )
        )
    try:
        # Route production through the conserved wrapper (AGENTS.md §1.8 +
        # §2.9 guard-liveness). The bare ``apply_no_ops`` returned only the
        # IRStatute and shuttled skip-evidence through ``adjudications_out``
        # side-effect; the conserved wrapper returns a typed ``NOApplyResult``
        # whose ``filter_result`` partitions ops into accepted /
        # RejectedItem witnesses (the §1.8 "no unsupported lane disappears"
        # contract). Without routing production here, the conserved wrapper
        # would be exercised only by tests — a §2.9 worst-class silent
        # failure (a guard that exists but is unreachable from production).
        # ``emit_receipts=True`` additionally routes per-op ``WriteReceipt``
        # records (AGENTS.md §2.3 + notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md
        # §4) through the production lane — these were previously reachable
        # only from tests via ``no_replay_write_receipts``, a §2.9 worst-class
        # silent failure. Each receipt carries the landed footprint
        # (created/replaced/removed/renumbered paths) plus pre/post structural
        # subtree hashes per op, and the ``migration_rule_ids`` stamp that
        # explains the bound→landed divergence on a RENUMBER
        # (``no_section_renumber_relabel`` — mirrors SE's
        # ``se_renumber_relabel`` at sweden/fetch.py:3497).
        apply_result = apply_no_ops_conserved(
            base_statute,
            ops,
            adjudications_out=result.adjudications,
            strict_action_family=strict_action_family,
            emit_receipts=True,
        )
        result.replayed = apply_result.statute
        result.apply_filter_result = apply_result.filter_result
        result.write_receipts = apply_result.write_receipts
    # lawvm-failloud (AGENTS.md §1.10): NOT a silent swallow. An apply-stage
    # failure is recorded as a distinct, self-evidencing
    # ``result.error = f"Failed to apply ops: {exc}"`` (exception embedded) —
    # the blocking gate per the EE/NO convention for apply-fold failure
    # (``classify_no_replayability`` and CLI tooling map a non-None ``result.error``
    # to a blocking replay-failure). iter4 W1 (silent-failure review HIGH #2):
    # widened from ``except ValueError as exc`` to ``except Exception as exc``
    # matching the EE/EU/SE precedent (silent-failure review HIGH #1-3) — NO
    # was the WEAKEST contract of the 4 (only caught ``ValueError``, letting
    # ``AssertionError`` / ``KeyError`` / ``TypeError`` / internal-tree-invariant
    # exceptions escape into the production lane as bare tracebacks and silently
    # discard bare-apply's partial witnesses). The broad catch is intentional
    # because the failure is surfaced on ``result.error`` (gate) AND as a typed
    # ``no_replay_apply_raise`` orchestration adjudication (witness, non-blocking
    # — mirrors the EE/SE conserved-wrapper ``RejectedItem.blocking=False``).
    # ``result.adjudications`` already carries the upstream-phase adjudications
    # AND bare-apply's partial witnesses (appended in place before the raise by
    # the conserved wrapper which threads ``adjudications_out=result.adjudications``
    # directly through bare apply per iter2 W2 propagation-on-raise fix). The
    # typed ``no_replay_apply_raise`` orchestration adjudication appended below
    # embeds the exception truncated to a ~400 char ``clause_text`` snippet per
    # §1.10 so a downstream consumer can diagnose the apply raise without
    # re-running extraction. The adjudication is a WITNESS, not the gate;
    # ``result.error`` IS the gate.
    except Exception as exc:
        result.adjudications.append(
            CompileAdjudication(
                kind="no_replay_apply_raise",
                message=f"Norway replay apply raised {type(exc).__name__}: {exc}",
                source_statute=result.base_id,
                blocking=False,
                phase="replay",
                detail=diagnostic_detail(
                    rule_id="no_replay_apply_raise",
                    phase="replay",
                    family="orchestration_failure",
                    blocking=False,
                    reason=(
                        "apply_no_ops_conserved raised mid-fold; partial "
                        "witnesses preserved on result.adjudications"
                    ),
                    exception_type=type(exc).__name__,
                    exception=str(exc),
                    # §1.10 source-text witness slot; on apply-raise the failing
                    # exception message is the only immediately-available snippet
                    # (the per-op source_clause_extract extraction is deferred
                    # per task #50; see the iter4 W1 M2 comment-clarification at
                    # estonia/replay.py:1921 / eu/pipeline.py:993 /
                    # sweden/fetch.py:3576+).
                    clause_text=str(exc)[:400],
                ),
            )
        )
        result.error = f"Failed to apply ops: {exc}"
        return result
    return result


def _statute_text(statute: IRStatute) -> str:
    return irnode_to_text(statute.body)
