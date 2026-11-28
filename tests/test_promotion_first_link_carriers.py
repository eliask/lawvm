"""Pins for the promotion chain's two first-link carriers (consolidation step 2).

Covers the properties sol's permit design 2026-07-16 §4 requires of
:class:`SourceWitnessSet` and :class:`CandidateSet` before they can extend the
dossier: deterministic content identity, per-source correspondence safety (the
NEW-fork defect these repair), typed residuals for broken links / conflicts /
non-empty detail, conservation of the accepted/rejected/pending lanes, and — the
load-bearing one — that a :class:`CandidateRecord`'s materiality commitment is
byte-identical to the :class:`CandidateClaim` later minted from the same inputs.

These carriers are EVIDENCE ONLY; none of them authorizes mutation, and none is
dossier-required yet (that is a later consolidation step).
"""

from typing import cast, Any

import pytest

from lawvm.core.candidate_set_coverage import CandidateSetCoverage
from lawvm.core.filter_result import FilterResult, PendingItem, RejectedItem
from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.candidate_set import (
    CandidateRecord,
    CandidateSet,
)
from lawvm.core.promotion_chain_carriers.source_set import (
    SourceWitnessRecord,
    SourceWitnessSet,
)
from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim as _ClaimCtor
from lawvm.core.promotion_chain_carriers.hashing import (
    SCHEMA_CANDIDATE_SET,
    SCHEMA_SOURCE_WITNESS_SET,
    content_address,
)
from lawvm.core.promotion_chain_carriers.types import (
    EffectiveTimeScope,
    PayloadMaterialityKind,
)
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.substrate.source import (
    Locator,
    SourceLocatorRef,
    SourceManifestation,
    SourceRecord,
    SourceRole,
    SourceUnit,
)

_FINGERPRINT = "sha256:" + "11" * 32
_PAYLOAD = "sha256:" + "22" * 32
_EXTENT = "sha256:" + "33" * 32

# ---------------------------------------------------------------------------
# Source-witness fixtures
# ---------------------------------------------------------------------------


def _record(keeper: str = "keeper_a") -> SourceRecord:
    return SourceRecord(
        jurisdiction="xx",
        keeper=keeper,
        logical_kind="act_xml",
        logical_key="xx:keeper_a:act_xml:301/2004",
    )


def _manifestation(record_id: str) -> SourceManifestation:
    return SourceManifestation(
        source_record_id=record_id,
        raw_witness_hash="sha256:" + "ab" * 32,
        media_type="application/xml",
        fetched_at="2026-06-21T08:00:00Z",
        locator=Locator(scheme="farchive", value="cas://blob", byte_count=48213),
        availability="available_in_lawvm_cas",
    )


def _unit(manifestation_id: str, record_id: str, *, text: str = "hello §1") -> SourceUnit:
    return SourceUnit(
        manifestation_id=manifestation_id,
        source_record_id=record_id,
        work_id="xx:act:301/2004",
        source_role=SourceRole.ENACTED,
        extraction_profile="lawvm.extract.akn_xml.v0",
        canonical_text=text,
        source_locator=SourceLocatorRef(
            jurisdiction="xx",
            artifact_kind="akn_xml",
            source_id="src-1",
            quote_hash="sha256:" + "cd" * 32,
            normalization_policy="lawvm.canon.source_normalization.v1",
        ),
    )


def _lane(*, detail: dict | None = None) -> SourceLaneSelectionEvidence:
    return SourceLaneSelectionEvidence(
        rule_id="fi.source_lane.v0",
        phase="source_acquisition",
        reason="single act_xml lane available",
        selected_lane="act_xml",
        attempts=(
            SourceLaneAttempt(
                lane="act_xml",
                locator="cas://blob",
                lane_attempt_status="selected",
            ),
        ),
        selected_locator="cas://blob",
        detail=detail or {},
    )


def _witness_record(*, text: str = "hello §1") -> SourceWitnessRecord:
    rec = _record()
    man = _manifestation(rec.source_record_id())
    unit = _unit(man.manifestation_id(), rec.source_record_id(), text=text)
    return SourceWitnessRecord(
        source_record=rec,
        source_unit=unit,
        manifestation=man,
        lane_selection=_lane(),
    )


# ---------------------------------------------------------------------------
# SourceWitnessSet
# ---------------------------------------------------------------------------


def test_source_witness_set_id_is_deterministic_and_recomputes() -> None:
    left = SourceWitnessSet(records=(_witness_record(),), source_policy_fingerprint=_FINGERPRINT)
    right = SourceWitnessSet(records=(_witness_record(),), source_policy_fingerprint=_FINGERPRINT)
    assert left.source_witness_set_id.startswith("sha256:")
    assert left.source_witness_set_id == right.source_witness_set_id
    assert left.recompute_id() == left.source_witness_set_id
    assert left.to_canonical_dict()["schema"] == SCHEMA_SOURCE_WITNESS_SET


def test_source_witness_set_is_complete_only_with_records_and_no_blocking_residual() -> None:
    complete = SourceWitnessSet(records=(_witness_record(),), source_policy_fingerprint=_FINGERPRINT)
    assert complete.is_complete() is True
    empty = SourceWitnessSet(records=(), source_policy_fingerprint=_FINGERPRINT)
    assert empty.is_complete() is False


def test_source_witness_record_captures_broken_parent_link_as_residual() -> None:
    rec = _record()
    other = _record(keeper="keeper_b")
    man = _manifestation(rec.source_record_id())
    # unit points at a DIFFERENT record than its manifestation
    unit = _unit(man.manifestation_id(), other.source_record_id())
    record = SourceWitnessRecord(
        source_record=rec, source_unit=unit, manifestation=man, lane_selection=_lane()
    )
    codes = {residual.code for residual in record.residuals}
    assert "source_witness_unit_record_mismatch" in codes
    every_set = SourceWitnessSet(records=(record,), source_policy_fingerprint=_FINGERPRINT)
    assert every_set.is_complete() is False


def test_source_witness_record_rejects_nonempty_lane_detail() -> None:
    rec = _record()
    man = _manifestation(rec.source_record_id())
    unit = _unit(man.manifestation_id(), rec.source_record_id())
    record = SourceWitnessRecord(
        source_record=rec,
        source_unit=unit,
        manifestation=man,
        lane_selection=_lane(detail={"note": "unnormalized"}),
    )
    assert any(r.code == "source_witness_lane_detail_not_empty" for r in record.residuals)


def test_source_witness_set_flags_duplicate_source_unit() -> None:
    record = _witness_record()
    dup = SourceWitnessSet(
        records=(record, _witness_record()), source_policy_fingerprint=_FINGERPRINT
    )
    assert any(r.code == "source_witness_duplicate_source_unit" for r in dup.all_residuals)
    assert dup.is_complete() is False


def test_source_witness_record_fields_stay_correlated_in_identity() -> None:
    # Two records that share a unit id but differ in text must differ in leaf hash
    # — correspondence is preserved (the defect the NEW fork's parallel arrays had).
    assert _witness_record(text="a").record_leaf_hash != _witness_record(text="b").record_leaf_hash


# ---------------------------------------------------------------------------
# CandidateRecord / CandidateSet
# ---------------------------------------------------------------------------


def _candidate_record(candidate_id: str = "cand-1") -> CandidateRecord:
    return CandidateRecord(
        candidate_id=candidate_id,
        action_family="replace",
        target_address=(("section", "1"),),
        target_region=("xx:act:301/2004:sec-1",),
        payload_materiality_kind=PayloadMaterialityKind.PAYLOAD,
        payload_materiality_commitment=_PAYLOAD,
        effective_time_scope=EffectiveTimeScope(valid_from="2020-01-01"),
        extent_commitment=_EXTENT,
        branch_id="main",
        authority_regime="fi.consolidation",
        jurisdiction="fi",
    )


def _coverage(status: str = "complete", **kwargs) -> CandidateSetCoverage:
    kwargs.setdefault("next_promotion_allowed", status == "complete")
    return CandidateSetCoverage(
        scope_id="xx:act:301/2004:sec-1",
        candidate_set_kind="operation_interpretation",
        phase="candidate_construction",
        rule_id="fi.candidate.v0",
        reason="single interpretation",
        completeness_status=status,  # ty: ignore[invalid-argument-type]
        candidate_count=1,
        candidate_ids=("cand-1",),
        **kwargs,
    )


def _candidate_set(
    *,
    candidates: FilterResult[CandidateRecord] | None = None,
    coverage: CandidateSetCoverage | None = None,
) -> CandidateSet:
    return CandidateSet(
        construction_family="fi.johtolause.v0",
        scope_id="xx:act:301/2004:sec-1",
        candidates=candidates
        if candidates is not None
        else FilterResult(accepted_items=(_candidate_record(),)),
        coverage=coverage if coverage is not None else _coverage(),
        generator_fingerprint=_FINGERPRINT,
    )


def test_candidate_set_hash_is_deterministic_and_recomputes() -> None:
    left = _candidate_set()
    right = _candidate_set()
    assert left.candidate_set_hash.startswith("sha256:")
    assert left.candidate_set_hash == right.candidate_set_hash
    assert left.recompute_hash() == left.candidate_set_hash
    assert left.to_canonical_dict()["schema"] == SCHEMA_CANDIDATE_SET


def test_candidate_record_materiality_equals_claim_materiality() -> None:
    """The load-bearing property: a selected candidate cannot change materiality.

    The record's ``operation_materiality_commitment`` (via the shared
    canonicalizer) must equal the commitment the claim recomputes from identical
    inputs.
    """
    record = _candidate_record()
    claim = _ClaimCtor(
        source_witness_set_id=_FINGERPRINT,
        candidate_set_hash=_candidate_set().candidate_set_hash,
        candidate=CandidateRecord(
            candidate_id="cand-1",
            action_family="replace",
            target_address=(("section", "1"),),
            target_region=("xx:act:301/2004:sec-1",),
            payload_materiality_kind=PayloadMaterialityKind.PAYLOAD,
            payload_materiality_commitment=_PAYLOAD,
            effective_time_scope=EffectiveTimeScope(valid_from="2020-01-01"),
            extent_commitment=_EXTENT,
            branch_id="main",
            authority_regime="fi.consolidation",
            jurisdiction="fi",
        ),
        parser_lineage_id="p",
        elaborator_lineage_id="e",
        lowerer_lineage_id="l",
    )
    assert record.operation_materiality_commitment == claim.operation_materiality_commitment()
    assert record.target_region_commitment == claim.target_region_commitment()
    assert isinstance(claim, CandidateClaim)


def test_candidate_set_is_mintable_only_when_complete_and_clean() -> None:
    assert _candidate_set().is_mintable() is True
    # A partial coverage is not mintable.
    partial = _candidate_set(
        coverage=_coverage(status="partial", missing_candidate_count=1)
    )
    assert partial.is_mintable() is False
    # A pending candidate is not mintable.
    pending = _candidate_set(
        candidates=FilterResult(
            accepted_items=(_candidate_record(),),
            pending_items=(
                PendingItem(
                    item=_candidate_record("cand-2"),
                    reason="deferred to later instrument",
                    condition="later_instrument",
                ),
            ),
        )
    )
    assert pending.is_mintable() is False


def test_candidate_set_conserves_rejected_lane_in_identity() -> None:
    with_reject = _candidate_set(
        candidates=FilterResult(
            accepted_items=(_candidate_record(),),
            rejected_items=(
                RejectedItem(item=_candidate_record("cand-2"), reason="ambiguous target"),
            ),
        )
    )
    without = _candidate_set()
    assert with_reject.candidate_set_hash != without.candidate_set_hash
    assert with_reject.is_mintable() is False


def test_candidate_set_flags_nonempty_coverage_detail() -> None:
    tainted = _candidate_set(coverage=_coverage(detail={"unregistered": "x"}))
    assert any(
        r.code == "candidate_set_coverage_detail_not_empty" for r in tainted.all_residuals
    )
    assert tainted.is_mintable() is False


def test_candidate_set_flags_duplicate_accepted_candidate() -> None:
    dup = _candidate_set(
        candidates=FilterResult(accepted_items=(_candidate_record(), _candidate_record()))
    )
    assert any(r.code == "candidate_set_duplicate_accepted_candidate" for r in dup.all_residuals)


# ---------------------------------------------------------------------------
# Adversarial pins from sol's step-2 review (2026-07-16) — each reproduces a
# load-bearing hole the first green pass did not protect.
# ---------------------------------------------------------------------------


def test_source_witness_set_identity_recomputes_live_after_nested_tamper() -> None:
    # sol finding 1: mutating a nested record's semantic_metadata must break the
    # set identity — recompute_id() may not trust a cached root.
    rec = _record()
    man = _manifestation(rec.source_record_id())
    unit = SourceUnit(
        manifestation_id=man.manifestation_id(),
        source_record_id=rec.source_record_id(),
        work_id="xx:act:301/2004",
        source_role=SourceRole.ENACTED,
        extraction_profile="lawvm.extract.akn_xml.v0",
        canonical_text="hello §1",
        source_locator=SourceLocatorRef(
            jurisdiction="xx",
            artifact_kind="akn_xml",
            source_id="src-1",
            quote_hash="sha256:" + "cd" * 32,
            normalization_policy="lawvm.canon.source_normalization.v1",
        ),
        semantic_metadata={"language": "fi"},
    )
    record = SourceWitnessRecord(
        source_record=rec, source_unit=unit, manifestation=man, lane_selection=_lane()
    )
    witness = SourceWitnessSet(records=(record,), source_policy_fingerprint=_FINGERPRINT)
    assert witness.recompute_id() == witness.source_witness_set_id
    assert unit.semantic_metadata is not None
    unit.semantic_metadata["language"] = "sv"
    assert witness.recompute_id() != witness.source_witness_set_id


def test_source_witness_record_flags_blocking_and_unknown_role_and_locator() -> None:
    # sol finding 3: blocking lane, unknown role, and an unproved locator each
    # defeat the witness rather than being laundered into is_complete.
    rec = _record()
    man = _manifestation(rec.source_record_id())
    blocking = SourceWitnessRecord(
        source_record=rec,
        source_unit=_unit(man.manifestation_id(), rec.source_record_id()),
        manifestation=man,
        lane_selection=SourceLaneSelectionEvidence(
            rule_id="r",
            phase="source_acquisition",
            reason="blocked",
            selected_lane="act_xml",
            attempts=(
                SourceLaneAttempt(lane="act_xml", locator="cas://blob", lane_attempt_status="selected"),
            ),
            selected_locator="cas://other",  # does not match the manifestation locator
            blocking=True,
        ),
    )
    codes = {r.code for r in blocking.residuals}
    assert "source_witness_lane_blocking" in codes
    assert "source_witness_locator_relation_unverified" in codes

    bad_role_unit = SourceUnit(
        manifestation_id=man.manifestation_id(),
        source_record_id=rec.source_record_id(),
        work_id="xx:act:301/2004",
        source_role="verified_authority",  # outside the closed SourceRole vocab
        extraction_profile="lawvm.extract.akn_xml.v0",
        canonical_text="hello §1",
        source_locator=SourceLocatorRef(
            jurisdiction="xx",
            artifact_kind="akn_xml",
            source_id="src-1",
            quote_hash="sha256:" + "cd" * 32,
            normalization_policy="lawvm.canon.source_normalization.v1",
        ),
    )
    bad_role = SourceWitnessRecord(
        source_record=rec, source_unit=bad_role_unit, manifestation=man, lane_selection=_lane()
    )
    assert any(r.code == "source_witness_unknown_source_role" for r in bad_role.residuals)


def test_candidate_set_coverage_must_bind_accepted_population() -> None:
    # sol finding 2: complete coverage that names a different population, or an
    # empty accepted lane, must not be mintable.
    wrong_pop = _candidate_set(
        candidates=FilterResult(accepted_items=(_candidate_record("cand-2"),)),
        coverage=_coverage(),  # declares candidate_ids=("cand-1",)
    )
    assert any(
        r.code == "candidate_set_coverage_population_mismatch" for r in wrong_pop.all_residuals
    )
    assert wrong_pop.is_mintable() is False

    empty = CandidateSet(
        construction_family="fi.johtolause.v0",
        scope_id="xx:act:301/2004:sec-1",
        candidates=FilterResult(),
        coverage=CandidateSetCoverage(
            scope_id="xx:act:301/2004:sec-1",
            candidate_set_kind="operation_interpretation",
            phase="candidate_construction",
            rule_id="r",
            reason="none",
            completeness_status="complete",
            candidate_count=0,
        ),
        generator_fingerprint=_FINGERPRINT,
    )
    assert empty.is_mintable() is False


def test_candidate_set_flags_cross_lane_duplicate() -> None:
    # sol finding 4: the same candidate id in two lanes is a typed residual, and
    # supplying a rejected wrapper twice changes the root (multiplicity not erased).
    cross = _candidate_set(
        candidates=FilterResult(
            accepted_items=(_candidate_record("cand-1"),),
            rejected_items=(
                RejectedItem(item=_candidate_record("cand-1"), reason="dup", blocking=False),
            ),
        )
    )
    assert any(
        r.code == "candidate_set_candidate_in_multiple_lanes" for r in cross.all_residuals
    )
    assert cross.is_mintable() is False

    once = _candidate_set(
        candidates=FilterResult(
            accepted_items=(_candidate_record("cand-1"),),
            rejected_items=(
                RejectedItem(item=_candidate_record("cand-2"), reason="x", blocking=False),
            ),
        )
    )
    twice = _candidate_set(
        candidates=FilterResult(
            accepted_items=(_candidate_record("cand-1"),),
            rejected_items=(
                RejectedItem(item=_candidate_record("cand-2"), reason="x", blocking=False),
                RejectedItem(item=_candidate_record("cand-2"), reason="x", blocking=False),
            ),
        )
    )
    assert once.candidate_set_hash != twice.candidate_set_hash


def test_candidate_set_transports_all_three_lanes() -> None:
    # sol finding 5: rejected/pending lanes must be reconstructable from transport.
    full = _candidate_set(
        candidates=FilterResult(
            accepted_items=(_candidate_record("cand-1"),),
            rejected_items=(
                RejectedItem(item=_candidate_record("cand-2"), reason="ambiguous"),
            ),
            pending_items=(
                PendingItem(
                    item=_candidate_record("cand-3"),
                    reason="deferred",
                    condition="later_instrument",
                ),
            ),
        )
    )
    body = full.to_canonical_dict()
    rejected = body["rejected_candidates"]
    pending = body["pending_candidates"]
    assert isinstance(rejected, list) and len(rejected) == 1
    assert isinstance(pending, list) and len(pending) == 1
    assert any(isinstance(r, dict) and r.get("reason") == "ambiguous" for r in rejected)


def test_candidate_set_coverage_detail_content_reaches_the_root() -> None:
    # sol finding 6: two different unnormalized details must not collapse.
    a = _candidate_set(coverage=_coverage(detail={"k": "a"}))
    b = _candidate_set(coverage=_coverage(detail={"k": "b"}))
    assert a.candidate_set_hash != b.candidate_set_hash


def test_candidate_set_honours_declared_coverage_blockers() -> None:
    # sol re-review finding 2: a "complete" coverage that declares blockers or
    # says promotion is not allowed must not be mintable.
    blockers = _candidate_set(
        coverage=_coverage(
            blocker_counts={"unresolved": 1},
            blocker_families=("unresolved",),
            next_promotion_allowed=True,
        )
    )
    assert any(
        r.code == "candidate_set_coverage_declares_blockers" for r in blockers.all_residuals
    )
    assert blockers.is_mintable() is False

    not_allowed = _candidate_set(coverage=_coverage(next_promotion_allowed=False))
    assert any(
        r.code == "candidate_set_coverage_promotion_not_allowed"
        for r in not_allowed.all_residuals
    )
    assert not_allowed.is_mintable() is False


def test_source_witness_record_flags_empty_and_failed_lane() -> None:
    # sol re-review finding 3: an empty selected locator and a selected lane whose
    # attempt did not succeed both defeat the witness.
    rec = _record()
    man = _manifestation(rec.source_record_id())
    unit = _unit(man.manifestation_id(), rec.source_record_id())
    empty_locator = SourceWitnessRecord(
        source_record=rec,
        source_unit=unit,
        manifestation=man,
        lane_selection=SourceLaneSelectionEvidence(
            rule_id="r",
            phase="source_acquisition",
            reason="ok",
            selected_lane="act_xml",
            attempts=(
                SourceLaneAttempt(lane="act_xml", locator="cas://blob", lane_attempt_status="selected"),
            ),
            selected_locator="",  # no locator proven at all
        ),
    )
    assert any(
        r.code == "source_witness_locator_relation_unverified" for r in empty_locator.residuals
    )
    failed_lane = SourceWitnessRecord(
        source_record=rec,
        source_unit=unit,
        manifestation=man,
        lane_selection=SourceLaneSelectionEvidence(
            rule_id="r",
            phase="source_acquisition",
            reason="declared selected but attempt failed",
            selected_lane="act_xml",
            attempts=(
                SourceLaneAttempt(lane="act_xml", locator="cas://blob", lane_attempt_status="failed"),
            ),
            selected_locator="cas://blob",
        ),
    )
    assert any(
        r.code == "source_witness_selected_lane_not_successful" for r in failed_lane.residuals
    )


def test_source_witness_successful_attempt_must_witness_manifestation_locator() -> None:
    # sol final finding 3: a successful selected attempt whose OWN locator points
    # elsewhere (even when the declared selected_locator matches) does not witness
    # the manifestation and must be flagged.
    rec = _record()
    man = _manifestation(rec.source_record_id())
    record = SourceWitnessRecord(
        source_record=rec,
        source_unit=_unit(man.manifestation_id(), rec.source_record_id()),
        manifestation=man,
        lane_selection=SourceLaneSelectionEvidence(
            rule_id="r",
            phase="source_acquisition",
            reason="succeeded but on a different locator",
            selected_lane="act_xml",
            attempts=(
                SourceLaneAttempt(lane="act_xml", locator="cas://other", lane_attempt_status="selected"),
            ),
            selected_locator="cas://blob",  # matches manifestation, but the attempt does not
        ),
    )
    assert any(
        r.code == "source_witness_locator_relation_unverified" for r in record.residuals
    )


def test_noncanonical_coverage_detail_does_not_collapse() -> None:
    # sol re-review finding 6: two different non-canonical (float) details must
    # yield different roots, not collapse to one empty commitment.
    a = _candidate_set(coverage=_coverage(detail={"k": 1.0}))
    b = _candidate_set(coverage=_coverage(detail={"k": 2.0}))
    assert a.candidate_set_hash != b.candidate_set_hash


def test_source_witness_selected_status_must_be_a_true_success() -> None:
    # sol final finding 3: a "selected_parse_failed" status starts with "selected"
    # but is a FAILURE — a prefix test would wrongly admit it.
    rec = _record()
    man = _manifestation(rec.source_record_id())
    record = SourceWitnessRecord(
        source_record=rec,
        source_unit=_unit(man.manifestation_id(), rec.source_record_id()),
        manifestation=man,
        lane_selection=SourceLaneSelectionEvidence(
            rule_id="r",
            phase="source_acquisition",
            reason="selected but parse failed",
            selected_lane="act_xml",
            attempts=(
                SourceLaneAttempt(
                    lane="act_xml", locator="cas://blob", lane_attempt_status="selected_parse_failed"
                ),
            ),
            selected_locator="cas://blob",
        ),
    )
    assert any(
        r.code == "source_witness_selected_lane_not_successful" for r in record.residuals
    )


def test_noncanonical_detail_bytes_do_not_collide_with_tagged_string() -> None:
    # sol final finding 6: b"abc" must not commit the same as a string that mimics
    # a repr tag.
    from lawvm.core.promotion_chain_carriers.hashing import detail_commitment

    domain = "promotion_candidate_set_coverage_detail"
    with_bytes = detail_commitment(domain, cast(Any, {"k": b"abc", "force": set()}))
    with_str = detail_commitment(domain, cast(Any, {"k": "repr:b'abc'", "force": set()}))
    assert with_bytes != with_str


def test_noncanonical_detail_commitment_is_order_independent() -> None:
    # sol final finding 6: a set-valued detail must commit deterministically
    # (sorted), never in PYTHONHASHSEED-dependent iteration order.
    from lawvm.core.promotion_chain_carriers.hashing import content_address, detail_commitment

    committed = detail_commitment("promotion_candidate_set_coverage_detail", cast(Any, {"s": {"c", "a", "b"}}))
    expected = content_address(
        "promotion_candidate_set_coverage_detail",
        {"noncanonical_detail": {"s": ["str:a", "str:b", "str:c"]}},
    )
    assert committed == expected


def test_noncanonical_detail_mapping_key_types_remain_distinct() -> None:
    """Fallback evidence must not stringify typed mapping keys into collisions."""

    from lawvm.core.promotion_chain_carriers.hashing import detail_commitment

    domain = "promotion_candidate_set_coverage_detail"
    integer_key = cast("dict[str, object]", {1: "x"})
    string_key = {"1": "x"}
    assert detail_commitment(domain, cast(Any, integer_key)) != detail_commitment(domain, cast(Any, string_key))


def test_noncanonical_detail_cycles_are_structurally_distinguished() -> None:
    """Cyclic evidence stays bounded without collapsing different shapes."""

    from lawvm.core.promotion_chain_carriers.hashing import detail_commitment

    direct: list[object] = []
    direct.append(direct)
    nested: list[object] = []
    nested.append([nested])
    domain = "promotion_candidate_set_coverage_detail"
    direct_hash = detail_commitment(domain, {"value": direct})
    nested_hash = detail_commitment(domain, {"value": nested})
    assert direct_hash != nested_hash
    assert direct_hash == detail_commitment(domain, {"value": direct})


def test_duplicate_wrapper_transport_matches_identity() -> None:
    # Exact wrapper multiplicity is input accounting: 2 vs 3 must have distinct
    # identities, remain present in transport, and stay blocking.
    def build(n: int) -> CandidateSet:
        return _candidate_set(
            candidates=FilterResult(
                accepted_items=(_candidate_record("cand-1"),),
                rejected_items=tuple(
                    RejectedItem(item=_candidate_record("cand-2"), reason="x", blocking=False)
                    for _ in range(n)
                ),
            )
        )

    two, three = build(2), build(3)
    assert two.candidate_set_hash != three.candidate_set_hash
    two_rejected = two.to_canonical_dict()["rejected_candidates"]
    three_rejected = three.to_canonical_dict()["rejected_candidates"]
    assert isinstance(two_rejected, list)
    assert isinstance(three_rejected, list)
    assert len(two_rejected) == 2
    assert len(three_rejected) == 3
    assert any(
        r.code == "candidate_set_duplicate_rejected_candidate" for r in two.all_residuals
    )


def test_first_link_carriers_have_deterministic_presentation() -> None:
    # sol finding 7: same set built in opposite order → same id AND same bytes.
    r1 = _witness_record(text="a")
    r2 = _witness_record(text="b")
    left = SourceWitnessSet(records=(r1, r2), source_policy_fingerprint=_FINGERPRINT)
    right = SourceWitnessSet(records=(r2, r1), source_policy_fingerprint=_FINGERPRINT)
    assert left.source_witness_set_id == right.source_witness_set_id
    assert left.to_canonical_dict() == right.to_canonical_dict()


def test_candidate_record_region_commitment_uses_promotion_recipe() -> None:
    # Guard the reuse: the record's region commitment is the promotion
    # content_address recipe, not some new dialect.
    record = _candidate_record()
    assert record.target_region_commitment == content_address(
        "promotion_mutation_region", list(record.target_region)
    )


def test_candidate_record_rejects_empty_target_region() -> None:
    with pytest.raises(ValueError):
        CandidateRecord(
            candidate_id="cand-1",
            action_family="replace",
            target_address=(("section", "1"),),
            target_region=(),
            payload_materiality_kind=PayloadMaterialityKind.PAYLOAD,
            payload_materiality_commitment=_PAYLOAD,
            effective_time_scope=EffectiveTimeScope(valid_from="2020-01-01"),
            extent_commitment=_EXTENT,
            branch_id="main",
            authority_regime="fi.consolidation",
            jurisdiction="fi",
        )


def test_factored_claim_keeps_exact_flattened_v1_bytes_and_roots() -> None:
    import json
    from pathlib import Path
    from tests.promotion_chain_carrier_cases_core import _promotion_fixture
    from lawvm.substrate.canonical_json import canonical_json_bytes

    *_, dossier = _promotion_fixture()
    claim = dossier.candidate_claim
    expected = json.loads((Path(__file__).parent / "data" / "promotion_candidate_claim_v1.json").read_text())
    assert canonical_json_bytes(claim.to_canonical_dict()) == canonical_json_bytes(expected)
    assert claim.candidate_claim_id == "sha256:1b64a9d5e0e5c914d07d71cd3cfea975b720a9bc004d607c38d64f509bf03066"
    assert (
        claim.operation_materiality_commitment()
        == "sha256:19f275f212a4322f952f848ae30105c4874ac80d75c365d683feda33a4922dbb"
    )
    assert "candidate" not in expected and "candidate_record_leaf_hash" not in expected


def test_claim_storage_uses_one_record_and_preserves_read_properties() -> None:
    from dataclasses import fields
    from tests.promotion_chain_carrier_cases_core import _promotion_fixture

    *_, dossier = _promotion_fixture()
    claim = dossier.candidate_claim
    record = claim.candidate
    names = {field.name for field in fields(CandidateClaim)}
    assert names == {
        "source_witness_set_id",
        "candidate_set_hash",
        "candidate",
        "parser_lineage_id",
        "elaborator_lineage_id",
        "lowerer_lineage_id",
        "residual_ids",
        "forbidden_shortcuts",
        "candidate_claim_id",
    }
    assert claim.target_address is record.target_address
    assert claim.effective_time_scope() is record.effective_time_scope
    assert claim.target_region_commitment() == record.target_region_commitment
    assert claim.operation_materiality_commitment() == record.operation_materiality_commitment
    with pytest.raises(TypeError, match="candidate_id"):
        CandidateClaim(
            source_witness_set_id=claim.source_witness_set_id,
            candidate_set_hash=claim.candidate_set_hash,
            candidate=record,
            parser_lineage_id="p",
            elaborator_lineage_id="e",
            lowerer_lineage_id="l",
            candidate_id=record.candidate_id,  # ty: ignore[unknown-argument]
        )


def test_factoring_preserves_legacy_downstream_roots_and_canonical_preimages() -> None:
    import hashlib
    import json
    from pathlib import Path
    from tests.promotion_chain_carrier_cases_core import _promotion_fixture
    from tests.test_promotion_transition_account import _account
    from tests.test_fi_ordinary_candidate_population import _build
    from lawvm.substrate.canonical_json import canonical_json_bytes

    expected = json.loads((Path(__file__).parent / "data" / "promotion_materiality_v1_roots.json").read_text())
    *_, dossier = _promotion_fixture()
    account = _account()
    ordinary = _build()
    assert {
        "candidate_record_leaf": dossier.candidate_set.candidates.accepted_items[0].candidate_record_leaf_hash,
        "candidate_set_hash": dossier.candidate_set.candidate_set_hash,
        "claim_id": dossier.candidate_claim.candidate_claim_id,
        "proof_id": dossier.dry_run_transition_proof.dry_run_proof_id,
        "dossier_root": dossier.promotion_dossier_root,
        "execution_subject_root": account.execution_subject.recompute_root(),
        "execution_subject_canonical_sha256": hashlib.sha256(
            canonical_json_bytes(account.execution_subject.to_canonical_dict())
        ).hexdigest(),
        "transition_account_root": account.recompute_root(),
        "transition_account_canonical_sha256": hashlib.sha256(
            canonical_json_bytes(account.to_canonical_dict())
        ).hexdigest(),
        "ordinary_population_root": ordinary.outer_population_root,
        "ordinary_canonical_sha256": hashlib.sha256(canonical_json_bytes(ordinary.to_canonical_dict())).hexdigest(),
    } == expected
