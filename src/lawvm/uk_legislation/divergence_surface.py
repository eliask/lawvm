"""UK replay-vs-oracle divergence surface for production adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lawvm.core.compare_eid_parity_audit import assert_compare_eid_parity
from lawvm.core.oracle_divergence import (
    DivergenceClassifierInputs,
    classify_divergences,
)
from lawvm.core.phase_result import Observation
from lawvm.uk_legislation.canonicalize import canonicalize_compare_eid
from lawvm.uk_legislation.source_adjudication import (
    UK_EFFECT_COMPARE_SHAPE_CLASSES,
    UK_EFFECT_SOURCE_PATHOLOGY_CLASSES,
)

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_DB = _REPO_ROOT / "data" / "uk_legislation.farchive"

# ── manual-frontier rule_id prefixes ────────────────────────────────────────
# Any lowering rejection whose rule_id starts with one of these is a
# manual-frontier classification, not a deterministic-gap.
_MANUAL_FRONTIER_RULE_PREFIX = "uk_manual_frontier_"

# Out-of-scope rule IDs map directly to manual-frontier
_OUT_OF_SCOPE_RULE_IDS = frozenset(
    {
        "uk_manual_frontier_application_by_reference_out_of_scope",
        "uk_manual_frontier_as_if_application_modification_out_of_scope",
        "uk_manual_frontier_commencement_effect_out_of_scope",
        "uk_manual_frontier_conditional_temporal_repeal_out_of_scope",
    }
)

# Repeal source warrant rule
_REPEAL_NOT_WARRANTED_RULE_ID = "uk_repeal_target_not_source_warranted"

# ── finer per-EID source-pathology label ────────────────────────────────────
# Loud sentinel for a divergence whose covering diagnostic carries no finer
# source-pathology / manual-frontier / compare-shape class.  Never silently "":
# an empty label would be indistinguishable from "no covering row at all", and
# would hide an unclassified-but-covered divergence from the later ledger
# adapter.
_UNCLASSIFIED_SOURCE_PATHOLOGY_LABEL = "unclassified"

def _is_manual_frontier_rule(rule_id: str) -> bool:
    return rule_id.startswith(_MANUAL_FRONTIER_RULE_PREFIX)


def _uk_divergence_classifier_inputs(
    *,
    lowering_rejections: list[dict[str, Any]],
    effect_diagnostics: list[dict[str, Any]],
    effect_feed_parse_rejections: list[dict[str, Any]],
    authority_rejections: list[dict[str, Any]],
) -> DivergenceClassifierInputs:
    """Build the kernel's per-EID evidence predicates from UK compile rows.

    This is the UK-specific half of the compare-plane seam (the part that "what
    makes a given EID ``oracle_suspect`` vs ``manual_frontier`` is partly frontend
    evidence"): it folds UK lowering-rejections / effect-diagnostics into the three
    pure ``(eid) -> bool`` predicates ``core.oracle_divergence`` consults. The
    *covering* relation is the exact loose substring match the legacy classifier
    used (``ap in eid`` or ``eid in ap``, case-insensitive), so the kernel-backed
    partition is byte-identical to the legacy one.
    """
    manual_frontier_eids: set[str] = set()
    deterministic_gap_eids: set[str] = set()

    all_rejections = (
        lowering_rejections + effect_feed_parse_rejections + authority_rejections
    )
    for rejection in all_rejections:
        rule_id = str(rejection.get("rule_id") or "")
        ap = str(rejection.get("affected_provisions") or "")
        if _is_manual_frontier_rule(rule_id):
            if ap:
                manual_frontier_eids.add(ap)
        elif rule_id and rule_id != _REPEAL_NOT_WARRANTED_RULE_ID:
            if ap:
                deterministic_gap_eids.add(ap)

    repeal_not_warranted_affected: set[str] = set()
    for diag in effect_diagnostics:
        rule_id = str(diag.get("rule_id") or "")
        if rule_id == _REPEAL_NOT_WARRANTED_RULE_ID:
            ap = str(diag.get("affected_provisions") or "")
            if ap:
                repeal_not_warranted_affected.add(ap)

    def _covered(eid: str, aps: set[str]) -> bool:
        eid_lower = eid.lower()
        return any(
            ap and (ap.lower() in eid_lower or eid_lower in ap.lower()) for ap in aps
        )

    return DivergenceClassifierInputs(
        only_oracle_covered_by_manual_frontier=lambda eid: _covered(
            eid, manual_frontier_eids
        ),
        only_oracle_covered_by_deterministic=lambda eid: _covered(
            eid, deterministic_gap_eids
        ),
        only_replay_oracle_dropped_without_warrant=lambda eid: _covered(
            eid, repeal_not_warranted_affected
        ),
    )


def _classify_divergences(
    *,
    only_replay: set[str],
    only_oracle: set[str],
    text_diff: set[str],
    lowering_rejections: list[dict[str, Any]],
    effect_diagnostics: list[dict[str, Any]],
    effect_feed_parse_rejections: list[dict[str, Any]],
    authority_rejections: list[dict[str, Any]],
) -> dict[str, list[str]]:
    """Assign each divergent EID to one of the four AGENTS.md §2.1 buckets.

    Thin UK adapter over the jurisdiction-neutral
    :func:`lawvm.core.oracle_divergence.classify_divergences` kernel (Stream G):
    UK supplies the three membership sets plus its frontend-specific
    classifier-input predicates (built from compile rejections / effect
    diagnostics); the kernel owns the typing algebra, the ``oracle_suspect``-
    first-class rule, the deterministic ordering, and the D10 parity discipline.

    Returns the legacy ``dict[str, list[str]]`` wire shape with keys:
      "deterministic_gap"  — replay should have produced this node
      "manual_frontier"    — needs owned claim; source is ambiguous/out-of-scope
      "oracle_suspect"     — replay coherent; oracle is stale/editorial/wrong
      "text_diff"          — both sides have the EID but text differs

    Classification logic (now hoisted into the kernel):
      only_oracle  → deterministic_gap by default; promoted to manual_frontier when
                     a manual-frontier rejection covers it and no deterministic
                     rejection does (a deterministic rejection dominates).
      only_replay  → oracle_suspect (first-class; the not-source-warranted repeal
                     diagnostic is the strong witness, recorded but never a flip).
      text_diff    → reported as text_diff.
    """
    classifier_inputs = _uk_divergence_classifier_inputs(
        lowering_rejections=lowering_rejections,
        effect_diagnostics=effect_diagnostics,
        effect_feed_parse_rejections=effect_feed_parse_rejections,
        authority_rejections=authority_rejections,
    )
    report = classify_divergences(
        only_oracle=only_oracle,
        only_replay=only_replay,
        text_diff=text_diff,
        classifier_inputs=classifier_inputs,
    )
    return report.as_wire_dict()


@dataclass(frozen=True)
class UKDivergenceRow:
    """One per-EID UK replay-vs-oracle divergence, already classified.

    Additive sibling of the summary surface: the summary reports *counts* per
    bucket; this is the finest-grained per-EID list the classifier already
    builds internally. ``diagnosis`` is the §2.1 bucket name
    (``deterministic_gap`` / ``manual_frontier`` / ``oracle_suspect`` /
    ``text_diff``); ``blame_source`` is the affecting-act id of the covering
    compile rejection/diagnostic when one is attributable. ``phase_owner`` and
    ``authority_layer`` let UK blind-spots be bucketed by owning phase / source
    purity; they are "" when not attributable.

    ``source_pathology_label`` is a FINER, parallel signal to ``diagnosis``: the
    covering effect's own source-pathology / manual-frontier / compare-shape
    class (from ``source_adjudication``), where the coarse bucket ``diagnosis``
    only names ``deterministic_gap`` / ``manual_frontier`` / ``oracle_suspect`` /
    ``text_diff``.  It is a loud ``"unclassified"`` sentinel — never silently ""
    — whenever a covering diagnostic row exists but carries no finer class, so an
    unclassified-but-covered divergence stays visible.  It is "" only when no
    covering diagnostic row was found at all (same condition under which
    ``blame_source`` / ``phase_owner`` / ``rule_id`` are also "").  This field is
    additive: it does NOT alter ``diagnosis``, which the ledger adapter keys on.
    """

    eid: str
    diagnosis: str
    blame_source: str = ""
    phase_owner: str = ""
    authority_layer: str = ""
    rule_id: str = ""
    source_pathology_label: str = ""


@dataclass
class UKDivergenceState:
    """Shared compute carrier: the classified per-EID buckets plus the rejection/
    diagnostic rows that explain them. Read-only product of compile+classify."""

    error: str = ""
    buckets: dict[str, list[str]] = field(default_factory=dict)
    lowering_rejections: list[dict[str, Any]] = field(default_factory=list)
    effect_feed_parse_rejections: list[dict[str, Any]] = field(default_factory=list)
    authority_rejections: list[dict[str, Any]] = field(default_factory=list)
    effect_diagnostics: list[dict[str, Any]] = field(default_factory=list)
    n_ops: int = 0
    # D10 additive audit: COMPARE.EID_DOUBLE_CLASSIFIED observations for any
    # canonical eId landing in >1 comparison bucket. Read-only over ``buckets``;
    # empty on a clean partition (the corpus-normal case), so it leaves the
    # summary surface byte-identical unless a real collision is surfaced.
    compare_eid_parity_findings: tuple[Observation, ...] = ()


def _diagnostic_rows_for_state(state: UKDivergenceState) -> list[dict[str, Any]]:
    """All compile rejection + diagnostic rows that may explain a divergence."""
    return (
        list(state.lowering_rejections)
        + list(state.effect_feed_parse_rejections)
        + list(state.authority_rejections)
        + list(state.effect_diagnostics)
    )


def _covering_diagnostic_row(eid: str, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the first rejection/diagnostic row whose affected_provisions
    substring-matches ``eid`` (same loose matching the bucket classifier uses)."""
    eid_lower = eid.lower()
    for row in rows:
        ap = str(row.get("affected_provisions") or "")
        if not ap:
            continue
        ap_lower = ap.lower()
        if ap_lower in eid_lower or eid_lower in ap_lower:
            return row
    return None


def _source_pathology_label_for_cover(cover: dict[str, Any] | None) -> str:
    """Derive the finer per-EID source-pathology label from a covering row.

    The coarse ``diagnosis`` bucket is left untouched; this is the parallel finer
    signal.  Derivation precedence (stable / deterministic, first hit wins):

      1. the covering effect's ``source_pathology`` class when it is a recognized
         ``UK_EFFECT_SOURCE_PATHOLOGY_CLASSES`` / ``UK_EFFECT_COMPARE_SHAPE_CLASSES``
         class from ``source_adjudication`` (the finest, type-checked signal);
      2. the manual-frontier classification id (``manual_compile_rule_id`` /
         ``nonblocking_reclassification`` manual id, or any ``uk_manual_frontier_*``
         rule_id) when the covering row is a manual-frontier classification;
      3. a non-empty but *unrecognized* ``source_pathology`` string surfaced
         verbatim (loud, not dropped — an unmodelled finer class is still a finer
         class and must stay visible for the next adapter to model);
      4. otherwise the loud ``_UNCLASSIFIED_SOURCE_PATHOLOGY_LABEL`` sentinel.

    Returns "" only when there is no covering diagnostic row at all (caller's
    ``cover is None`` branch), matching the other covering-derived fields.
    """
    if cover is None:
        return ""
    raw_pathology = str(cover.get("source_pathology") or "")
    if (
        raw_pathology in UK_EFFECT_SOURCE_PATHOLOGY_CLASSES
        or raw_pathology in UK_EFFECT_COMPARE_SHAPE_CLASSES
    ):
        return raw_pathology
    manual_id = str(cover.get("manual_compile_rule_id") or "")
    if _is_manual_frontier_rule(manual_id):
        return manual_id
    rule_id = str(cover.get("rule_id") or "")
    if _is_manual_frontier_rule(rule_id):
        return rule_id
    if raw_pathology:
        # Covered, with a finer class we do not yet model — surface it loudly
        # rather than collapse to the sentinel, so a new class is discoverable.
        return raw_pathology
    return _UNCLASSIFIED_SOURCE_PATHOLOGY_LABEL


def uk_divergence_rows_for_statute(
    statute_id: str,
    *,
    db_path: Path | None = None,
) -> list[UKDivergenceRow]:
    """Additive per-EID divergence surface for one UK statute.

    Returns one ``UKDivergenceRow`` per divergent EID, mirroring the Finland
    ledger adapter's per-section ``DivergenceRow`` shape. The diagnosis is the
    §2.1 bucket the existing classifier already assigns; where a covering
    compile rejection/diagnostic exists, the row also carries that row's
    affecting-act blame, owning phase, and authority layer.

    This does not change the summary surface (``oracle_check_uk_statute``); both
    consume the same ``_compute_uk_divergence_state`` core.
    """
    state = _compute_uk_divergence_state(statute_id, db_path=db_path)
    if state.error:
        return []
    diag_rows = _diagnostic_rows_for_state(state)
    rows: list[UKDivergenceRow] = []
    for bucket_name, eids in state.buckets.items():
        for eid in eids:
            cover = _covering_diagnostic_row(eid, diag_rows)
            blame = ""
            phase_owner = ""
            authority_layer = ""
            rule_id = ""
            if cover is not None:
                blame = str(cover.get("affecting_act_id") or "")
                phase_owner = str(cover.get("owner_phase") or "")
                authority_layer = str(cover.get("authority_layer") or "")
                rule_id = str(cover.get("rule_id") or "")
            rows.append(
                UKDivergenceRow(
                    eid=eid,
                    diagnosis=bucket_name,
                    blame_source=blame,
                    phase_owner=phase_owner,
                    authority_layer=authority_layer,
                    rule_id=rule_id,
                    source_pathology_label=_source_pathology_label_for_cover(cover),
                )
            )
    return rows


def _compute_uk_divergence_state(
    statute_id: str,
    *,
    db_path: Path | None = None,
) -> UKDivergenceState:
    """Compile + replay + classify a UK statute into per-EID divergence buckets.

    Shared read-only core for both the human summary and the per-EID surface.
    On any acquisition error returns a state carrying ``error`` (callers decide
    how to surface it); never raises for a missing archive/source.
    """
    from farchive import Farchive
    from lawvm.uk_legislation import uk_amendment_replay as uk_replay_module
    from lawvm.uk_legislation.archive_urls import archive_url_for_statute as _archive_url_for_statute
    from lawvm.uk_legislation.eid_text_comparison import (
        _CLASS_ONLY_ORACLE,
        _CLASS_ONLY_REPLAY,
        _CLASS_TEXT_DIFF,
        _build_norm_to_raw,
        _build_oracle_norm_text_map,
        _build_oracle_retain_text_elided_norm_map,
        _classify_eids,
        _collect_replay_eid_texts,
    )
    from lawvm.uk_legislation.source_adjudication import normalize_uk_replay_compare_eids
    from lawvm.uk_legislation.uk_grafter import (
        extract_eid_map_bytes,
        parse_uk_statute_ir_bytes,
    )

    resolved_db = db_path if db_path is not None else _DEFAULT_DB
    if not resolved_db.exists():
        return UKDivergenceState(error=f"Archive not found at {resolved_db}")

    effect_feed_parse_rejections: list[dict[str, Any]] = []
    effect_diagnostics: list[dict[str, Any]] = []
    lowering_rejections: list[dict[str, Any]] = []
    authority_rejections: list[dict[str, Any]] = []

    with Farchive(resolved_db) as archive:
        enacted_url = _archive_url_for_statute(statute_id, pit_date=None, enacted=True)
        base_bytes = archive.get(enacted_url)
        if base_bytes is None:
            return UKDivergenceState(error=f"Enacted XML missing: {enacted_url}")
        base_ir = parse_uk_statute_ir_bytes(
            base_bytes,
            statute_id=statute_id,
            version_label="enacted",
            source_path=enacted_url,
        )

        oracle_url = _archive_url_for_statute(statute_id, pit_date=None, enacted=False)
        oracle_bytes = archive.get(oracle_url)
        if oracle_bytes is None:
            return UKDivergenceState(error=f"Oracle XML missing: {oracle_url}")
        oracle_data = extract_eid_map_bytes(oracle_bytes, pit_date=None)
        eid_map: dict[str, str] = oracle_data.get("eid_map", {})
        text_map: dict[str, str] = oracle_data.get("text_map", {})
        retain_text_elided_text_map: dict[str, str] = oracle_data.get(
            "retain_text_elided_text_map", {}
        )
        oracle_physical_eid_aliases: dict[str, str] = oracle_data.get(
            "physical_eid_aliases", {}
        )
        oracle_visible_number_eid_aliases: dict[str, str] = oracle_data.get(
            "visible_number_eid_aliases", {}
        )
        current_eids: set[str] = set(eid_map.values())

        pipeline = uk_replay_module.UKReplayPipeline(_REPO_ROOT)
        ops = pipeline.compile_ops_for_statute(
            statute_id,
            pit_date=None,
            archive=archive,
            allow_metadata_backfill=True,
            applicability_mode="effective_date_plus_feed_applied",
            authority_mode="current_mixed",
            allow_metadata_only_effects=True,
            effect_feed_parse_rejections_out=effect_feed_parse_rejections,
            effect_diagnostics_out=effect_diagnostics,
            lowering_rejections_out=lowering_rejections,
            authority_rejections_out=authority_rejections,
        )

        alignment_events: list[dict[str, Any]] = []
        replayed_ir = pipeline.apply_ops(
            base_ir,
            ops,
            eid_map=eid_map,
            text_map=text_map,
            allow_oracle_alignment=True,
            oracle_alignment_events_out=alignment_events,
        )

    replay_eid_texts, replay_leaf_eids = _collect_replay_eid_texts(replayed_ir)
    replayed_eids: set[str] = set(replay_eid_texts)

    replay_compare_eids, oracle_compare_eids = normalize_uk_replay_compare_eids(
        replayed_eids,
        current_eids,
        oracle_physical_eid_aliases=oracle_physical_eid_aliases,
        oracle_visible_number_eid_aliases=oracle_visible_number_eid_aliases,
    )

    replay_norm_to_raw = _build_norm_to_raw(replayed_eids)
    oracle_norm_text_map = _build_oracle_norm_text_map(text_map)
    oracle_retain_text_elided_norm_map = _build_oracle_retain_text_elided_norm_map(
        retain_text_elided_text_map
    )

    classified = _classify_eids(
        replay_eid_texts,
        oracle_norm_text_map,
        replay_norm_set=frozenset(replay_compare_eids),
        oracle_norm_set=frozenset(oracle_compare_eids),
        replay_norm_to_raw=replay_norm_to_raw,
        replay_leaf_eids=frozenset(replay_leaf_eids),
        oracle_retain_text_elided_norm_map=oracle_retain_text_elided_norm_map,
    )

    only_replay_eids = {e for e, v in classified.items() if v["kind"] == _CLASS_ONLY_REPLAY}
    only_oracle_eids = {e for e, v in classified.items() if v["kind"] == _CLASS_ONLY_ORACLE}
    text_diff_eids = {e for e, v in classified.items() if v["kind"] == _CLASS_TEXT_DIFF}

    buckets = _classify_divergences(
        only_replay=only_replay_eids,
        only_oracle=only_oracle_eids,
        text_diff=text_diff_eids,
        lowering_rejections=lowering_rejections,
        effect_diagnostics=effect_diagnostics,
        effect_feed_parse_rejections=effect_feed_parse_rejections,
        authority_rejections=authority_rejections,
    )

    # D10 additive audit: assert the comparison partition is a true partition —
    # no canonical eId (Roman/Arabic-folded via canonicalize_compare_eid) lands
    # in >1 bucket. Read-only over ``buckets``; empty on a clean partition.
    compare_eid_parity_findings = assert_compare_eid_parity(
        buckets,
        canonicalize=canonicalize_compare_eid,
        source_statute=statute_id,
    )

    return UKDivergenceState(
        buckets=buckets,
        lowering_rejections=lowering_rejections,
        effect_feed_parse_rejections=effect_feed_parse_rejections,
        authority_rejections=authority_rejections,
        effect_diagnostics=effect_diagnostics,
        n_ops=len(ops),
        compare_eid_parity_findings=compare_eid_parity_findings,
    )
