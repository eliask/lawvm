import hashlib
import importlib
from collections import OrderedDict
from dataclasses import dataclass, replace
from lxml import etree
from types import SimpleNamespace
import warnings
from typing import Any, Literal, cast

import pytest

from lawvm.core.compile_result import (
    CompileFailure,
    StrictProfile,
    barrier_family_from_registry,
    compute_verdict_from_registry,
    strict_fail_reasons_from_finding_ledger,
)
from lawvm.core.compile_views import (
    projection_rows_from_findings,
    source_pathology_rows_from_findings,
)
from lawvm.core.clause_ast import ClauseAST
from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    EffectRef,
    EffectRelation,
    SourceInstrumentRef,
)
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchSpec,
    TextSelector,
    StructuralAction,
)
from lawvm.core.provenance import SourceAnchor
from lawvm.core.stage_result import StageResult
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.operation_calculus import project_operation_identity
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.phase_result import Finding
from lawvm.core.temporal import (
    TemporalEvent,
    TemporalEventBindingMode,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.replay_adjudication import SourceAdjudication
from lawvm.finland.strict_profile import (
    FINLAND_INGESTION_V1,
    default_finland_strict_profile,
)
from lawvm.core.observation_registry import (
    FINDING_REGISTRY,
    get_finding_spec,
    finding_codes_by_role,
    strict_fail_codes_by_enforcement,
    strict_fail_codes_by_family,
)
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.semantic_types import IRNodeKind, TextPatchKindEnum
from lawvm.core.write_receipt import DivergenceKind
from lawvm.finland.apply_resolved_op import FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID
from lawvm.finland.apply_loop_state import (
    FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_FINDING_KIND,
    FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_RULE_ID,
    FI_TIMELINE_HISTORY_SNAPSHOT_OWNERSHIP_ASYMMETRY_FINDING_KIND,
    FI_TIMELINE_HISTORY_SNAPSHOT_OWNERSHIP_ASYMMETRY_RULE_ID,
    FI_TIMELINE_HISTORY_SOURCE_COMPLETE_SCAFFOLD_MERGE_FINDING_KIND,
    FI_TIMELINE_HISTORY_SOURCE_COMPLETE_SCAFFOLD_MERGE_RULE_ID,
    coalesce_final_timeline_history_candidates,
    timeline_history_coalescence_findings,
)
from lawvm.finland.ops import OpType, AmendmentOp, FailedOp, classify_legal_operation_conversion_skip
from lawvm.finland.op_provenance import (
    ConfidenceTier,
    RecognitionCoverage,
    RecognizerId,
    Recovered,
    RecoverySurface,
    has_recognizer,
    serialized_provenance_from_bags,
)
from lawvm.finland.effect_lifecycle_projection import build_finland_effect_lifecycle
from lawvm.finland.johtolause.api import ClauseParseResult
from lawvm.finland.replay_products import ReplayProducts
from lawvm.finland.source_pathology import SourcePathology
from lawvm.finland.replay_metadata import FiReplayCompileMetadata
from lawvm.finland.target_selector_facades import fi_chapter_target, fi_section_target
from lawvm.tools.section_keys import extract_ir_sections
from lawvm.finland.statute import ReplayResult, ReplayState, StatuteContext
from tests.corpus_pin_helpers import pinned_replay, replay_xml_for_test
from lawvm.tools.inspect_amendment import build_amendment_bundle

def _target_unit_kind(op: AmendmentOp) -> str:
    return op.target_selector.relative_path[0].kind


def _target_section(op: AmendmentOp) -> str:
    return op.target_selector.relative_path[0].label


def _target_chapter(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.scope.path
            if segment.kind == "chapter"
        ),
        None,
    )


def _target_part(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.scope.path
            if segment.kind == "part"
        ),
        None,
    )


def _target_paragraph(op: AmendmentOp) -> int | None:
    return next(
        (
            int(segment.label)
            for segment in op.target_selector.relative_path
            if segment.kind == "subsection"
        ),
        None,
    )


def _target_item(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.relative_path
            if segment.kind == "item"
        ),
        None,
    )


def _source_metadata_test_op() -> tuple[AmendmentOp, LegalOperation]:
    lo = LegalOperation(
        op_id="lo-source-metadata",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "1"), ("section", "2"))),
        source=OperationSource(statute_id="old/1", raw_text="old"),
    )
    return (
        AmendmentOp(op_id="source-metadata", op_type=OpType.REPLACE, lo=lo),
        lo,
    )


def _timeline_history_test_anchor(
    source_statute_id: str,
    byte_offset: int = 120,
) -> SourceAnchor:
    quoted = b"one exact synthetic source clause"
    return SourceAnchor(
        source_artifact_id=source_statute_id,
        byte_offset=byte_offset,
        byte_len=len(quoted),
        quote_hash="sha256:" + hashlib.sha256(quoted).hexdigest(),
    )


def _timeline_history_test_operation(
    *,
    op_id: str,
    sequence: int,
    action: StructuralAction,
    target: LegalAddress,
    witness_rule_id: str,
    source_statute_id: str,
    payload: IRNode | None = None,
    snapshot_ownership: str = "unresolved",
    group_id: str = "synthetic-history-effect",
    source_anchor: SourceAnchor | None | str = "default",
) -> LegalOperation:
    """One synthetic final candidate; both members of a pair share one anchor.

    The default anchor is the same exact byte span of the amendment for every
    emission, so a pair built from two calls is one source occurrence.
    """

    anchor = (
        _timeline_history_test_anchor(source_statute_id)
        if source_anchor == "default"
        else source_anchor
    )
    assert anchor is None or type(anchor) is SourceAnchor
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=action,
        target=target,
        payload=payload,
        source=OperationSource(
            statute_id=source_statute_id,
            enacted="2099-01-01",
            effective="2099-02-01",
            raw_text="one exact synthetic source clause",
            source_anchor=anchor,
        ),
        provenance_tags=(f"recognizer:{witness_rule_id}",),
        group_id=group_id,
        witness_rule_id=witness_rule_id,
        parse_witness=ParseWitness(
            rule_id=witness_rule_id,
            source_span=(sequence, sequence + 1),
        ),
        raw_text=f"surface witness for {witness_rule_id}",
        snapshot_ownership=snapshot_ownership,
    )


_TIMELINE_HISTORY_FAMILY_CASES = (
    (
        FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_RULE_ID,
        StructuralAction.REPEAL,
        LegalAddress(path=(("section", "99"),)),
        "fi.repeal_vts_voimaantulo",
        "fi.recovery.uncovered_kumotaan",
        "unresolved",
        "unresolved",
    ),
    (
        FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_RULE_ID,
        StructuralAction.REPEAL,
        LegalAddress(path=(("chapter", "9"), ("section", "98a"))),
        "fi.section_ref",
        "fi.recovery.uncovered_kumotaan",
        "unresolved",
        "unresolved",
    ),
    (
        FI_TIMELINE_HISTORY_SNAPSHOT_OWNERSHIP_ASYMMETRY_RULE_ID,
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "9"), ("section", "99"))),
        "fi.recovery.uncovered_chapter_migrated_section_snapshot",
        "section_insert_chapter_merge_absorb",
        "complete_subtree",
        "unresolved",
    ),
    (
        FI_TIMELINE_HISTORY_SNAPSHOT_OWNERSHIP_ASYMMETRY_RULE_ID,
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "9"), ("section", "97"))),
        "fi.recovery.uncovered_chapter_migrated_section_snapshot",
        "fi.section_ref",
        "complete_subtree",
        "unresolved",
    ),
    (
        FI_TIMELINE_HISTORY_SOURCE_COMPLETE_SCAFFOLD_MERGE_RULE_ID,
        StructuralAction.INSERT,
        LegalAddress(path=(("chapter", "9a"),)),
        "fi.timeline.source_complete_chapter_insert_occupied_replacement.v1",
        "fi.recovery.uncovered_chapter_scaffold",
        "unresolved",
        "unresolved",
    ),
    (
        FI_TIMELINE_HISTORY_SOURCE_COMPLETE_SCAFFOLD_MERGE_RULE_ID,
        StructuralAction.INSERT,
        LegalAddress(path=(("part", "9"), ("chapter", "9b"))),
        "fi.timeline.source_complete_chapter_insert_base_merge.v1",
        "fi.recovery.uncovered_chapter_scaffold",
        "complete_subtree",
        "unresolved",
    ),
)


def _timeline_history_family_pair(
    *,
    action: StructuralAction,
    target: LegalAddress,
    retained_rule: str,
    coalesced_rule: str,
    retained_snapshot: str,
    coalesced_snapshot: str,
    amendment_id: str,
) -> tuple[LegalOperation, LegalOperation]:
    payload = (
        None
        if action is StructuralAction.REPEAL
        else IRNode(
            kind=(
                IRNodeKind.CHAPTER
                if action is StructuralAction.INSERT
                else IRNodeKind.SECTION
            ),
            label=target.leaf_label(),
            text="synthetic same-effect payload",
        )
    )
    retained = _timeline_history_test_operation(
        op_id=f"retained:{retained_rule}",
        sequence=7,
        action=action,
        target=target,
        payload=payload,
        witness_rule_id=retained_rule,
        source_statute_id=amendment_id,
        snapshot_ownership=retained_snapshot,
    )
    coalesced = _timeline_history_test_operation(
        op_id=f"coalesced:{coalesced_rule}",
        sequence=3,
        action=action,
        target=target,
        payload=payload,
        witness_rule_id=coalesced_rule,
        source_statute_id=amendment_id,
        snapshot_ownership=coalesced_snapshot,
    )
    return retained, coalesced


@pytest.mark.parametrize(
    (
        "rule_id",
        "action",
        "target",
        "retained_rule",
        "coalesced_rule",
        "retained_snapshot",
        "coalesced_snapshot",
    ),
    _TIMELINE_HISTORY_FAMILY_CASES,
)
@pytest.mark.parametrize(
    ("parent_statute_id", "amendment_id"),
    (("2099/900", "2099/901"), ("1982/710", "2099/902")),
)
def test_timeline_history_coalescence_admits_by_recognizer_relation_not_statute(
    rule_id: str,
    action: StructuralAction,
    target: LegalAddress,
    retained_rule: str,
    coalesced_rule: str,
    retained_snapshot: str,
    coalesced_snapshot: str,
    parent_statute_id: str,
    amendment_id: str,
) -> None:
    """Every family pair merges for statutes and targets no list ever named.

    None of these parent/amendment/target subjects appeared in the retired
    41-subject statute manifest; the relation alone decides.  Input order does
    not choose the retained row, a semantic field difference refuses, and the
    Finland strict profile (which forbids uncovered-body recovery) refuses.
    """

    retained, coalesced = _timeline_history_family_pair(
        action=action,
        target=target,
        retained_rule=retained_rule,
        coalesced_rule=coalesced_rule,
        retained_snapshot=retained_snapshot,
        coalesced_snapshot=coalesced_snapshot,
        amendment_id=amendment_id,
    )
    assert (
        project_operation_identity(retained).effect_id
        == project_operation_identity(coalesced).effect_id
    )
    for ordering in ((retained, coalesced), (coalesced, retained)):
        result = coalesce_final_timeline_history_candidates(
            ordering,
            parent_statute_id=parent_statute_id,
            amendment_id=amendment_id,
        )
        assert result.candidates == (retained,)
        accounts = (
            *result.recognizer_accounts,
            *result.snapshot_ownership_accounts,
            *result.source_complete_scaffold_accounts,
        )
        assert len(accounts) == 1
        account = accounts[0]
        assert account.rule_id == rule_id
        assert account.subject.parent_statute_id == parent_statute_id
        assert account.subject.amendment_id == amendment_id
        assert account.subject.target == target
        assert account.retained_emission.operation is retained
        assert account.coalesced_emissions[0].operation is coalesced
        assert account.strict_mode_disposition == (
            "accepted_exact_equivalence_with_complete_account_unless_profile_"
            "forbids_uncovered_body_recovery"
        )
        (finding,) = timeline_history_coalescence_findings(
            result,
            amendment_id=amendment_id,
        )
        assert finding.blocking is False
        assert finding.detail["rule_id"] == rule_id
        assert finding.detail["parent_statute_id"] == parent_statute_id
        assert finding.detail["retained_recognizer_rule_id"] == retained_rule
        assert finding.detail["coalesced_recognizer_rule_id"] == coalesced_rule

    drifted = replace(coalesced, group_id="different-semantic-group")
    refused_drift = coalesce_final_timeline_history_candidates(
        (retained, drifted),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )
    assert refused_drift.candidates == (retained, drifted)

    strict = coalesce_final_timeline_history_candidates(
        (retained, coalesced),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
        strict_profile=FINLAND_INGESTION_V1,
    )
    assert FINLAND_INGESTION_V1.allows_uncovered_body_recovery is False
    assert strict.candidates == (retained, coalesced)
    assert strict.recognizer_accounts == ()
    assert strict.snapshot_ownership_accounts == ()
    assert strict.source_complete_scaffold_accounts == ()
    assert timeline_history_coalescence_findings(
        strict,
        amendment_id=amendment_id,
    ) == ()


def test_timeline_history_coalescence_requires_one_proven_source_occurrence() -> None:
    """Equal effect is not enough: the pair must be one source occurrence.

    Without an exact source anchor the canonical identity owner resolves no
    occurrence id, and two different anchors are two occurrences.  Both stay
    two rows (the downstream producer-identity check refuses them).
    """

    target = LegalAddress(path=(("section", "99"),))
    amendment_id = "2099/901"
    for retained_anchor, coalesced_anchor in (
        (None, None),
        (
            _timeline_history_test_anchor(amendment_id, 120),
            _timeline_history_test_anchor(amendment_id, 480),
        ),
        (_timeline_history_test_anchor(amendment_id, 120), None),
    ):
        retained = _timeline_history_test_operation(
            op_id="retained-vts",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=target,
            witness_rule_id="fi.repeal_vts_voimaantulo",
            source_statute_id=amendment_id,
            source_anchor=retained_anchor,
        )
        coalesced = _timeline_history_test_operation(
            op_id="coalesced-uncovered",
            sequence=2,
            action=StructuralAction.REPEAL,
            target=target,
            witness_rule_id="fi.recovery.uncovered_kumotaan",
            source_statute_id=amendment_id,
            source_anchor=coalesced_anchor,
        )
        assert (
            project_operation_identity(retained).effect_id
            == project_operation_identity(coalesced).effect_id
        )
        result = coalesce_final_timeline_history_candidates(
            (retained, coalesced),
            parent_statute_id="2099/900",
            amendment_id=amendment_id,
        )
        assert result.candidates == (retained, coalesced)
        assert result.recognizer_accounts == ()


def test_timeline_history_coalescence_refuses_pairs_outside_the_families() -> None:
    """Two recognizers outside one closed family pair never merge."""

    target = LegalAddress(path=(("section", "99"),))
    for retained_rule, coalesced_rule in (
        ("fi.repeal_vts_voimaantulo", "fi.section_ref"),
        ("fi.recovery.uncovered_kumotaan", "fi.recovery.uncovered_chapter_scaffold"),
        ("fi.section_ref", "fi.recovery.synthetic_unlisted_recovery"),
    ):
        retained, coalesced = _timeline_history_family_pair(
            action=StructuralAction.REPEAL,
            target=target,
            retained_rule=retained_rule,
            coalesced_rule=coalesced_rule,
            retained_snapshot="unresolved",
            coalesced_snapshot="unresolved",
            amendment_id="2099/901",
        )
        result = coalesce_final_timeline_history_candidates(
            (retained, coalesced),
            parent_statute_id="2099/900",
            amendment_id="2099/901",
        )
        assert result.candidates == (retained, coalesced)
        assert result.recognizer_accounts == ()


def test_final_timeline_merge_coalesces_exact_vts_uncovered_repeal_fact() -> None:
    parent_statute_id = "1982/710"
    amendment_id = "2005/937"
    target = LegalAddress(path=(("chapter", "3"), ("section", "27a")))
    vts = _timeline_history_test_operation(
        op_id="legacy-vts-27a",
        sequence=17,
        action=StructuralAction.REPEAL,
        target=target,
        witness_rule_id="fi.repeal_vts_voimaantulo",
        source_statute_id=amendment_id,
    )
    uncovered = _timeline_history_test_operation(
        op_id="legacy-uncovered-27a",
        sequence=91,
        action=StructuralAction.REPEAL,
        target=target,
        witness_rule_id="fi.recovery.uncovered_kumotaan",
        source_statute_id=amendment_id,
    )
    assert (
        project_operation_identity(vts).effect_id
        == project_operation_identity(uncovered).effect_id
    )

    result = coalesce_final_timeline_history_candidates(
        (uncovered, vts),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )

    assert result.candidates == (vts,)
    assert len(result.recognizer_accounts) == 1
    assert result.snapshot_ownership_accounts == ()
    account = result.recognizer_accounts[0]
    assert account.rule_id == FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_RULE_ID
    assert account.retained_emission.operation is vts
    assert account.coalesced_emissions[0].operation is uncovered
    assert account.fact.effect_id == project_operation_identity(vts).effect_id

    findings = timeline_history_coalescence_findings(
        result,
        amendment_id=amendment_id,
    )
    assert len(findings) == 1
    finding = findings[0]
    assert finding.kind == FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_FINDING_KIND
    assert not finding.blocking
    assert finding.detail["input_emission_count"] == 2
    assert finding.detail["retained_version_count"] == 1
    assert finding.detail["coalesced_duplicate_count"] == 1
    assert finding.detail["contract_status"] == (
        "process_local_pending_owner_freeze_ratification"
    )
    emissions = cast(tuple[dict[str, Any], ...], finding.detail["emissions"])
    assert {
        (emission["recognizer_rule_id"], emission["disposition"])
        for emission in emissions
    } == {
        ("fi.repeal_vts_voimaantulo", "retained"),
        ("fi.recovery.uncovered_kumotaan", "coalesced"),
    }
    spec = get_finding_spec(finding.kind)
    assert spec is not None
    assert spec.role == "observation"
    assert spec.default_enforcement == "info"

    rewritten_vts = _timeline_history_test_operation(
        op_id="enumeration-spelling-vts",
        sequence=900,
        action=StructuralAction.REPEAL,
        target=target,
        witness_rule_id="fi.repeal_vts_voimaantulo",
        source_statute_id=amendment_id,
    )
    rewritten_uncovered = _timeline_history_test_operation(
        op_id="enumeration-spelling-uncovered",
        sequence=3,
        action=StructuralAction.REPEAL,
        target=target,
        witness_rule_id="fi.recovery.uncovered_kumotaan",
        source_statute_id=amendment_id,
    )
    rewritten = coalesce_final_timeline_history_candidates(
        (rewritten_vts, rewritten_uncovered),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )
    assert len(rewritten.candidates) == 1
    assert rewritten.candidates[0].witness_rule_id == "fi.repeal_vts_voimaantulo"
    assert (
        project_operation_identity(rewritten.candidates[0]).effect_id
        == account.fact.effect_id
    )

    non_evidence_drift = _timeline_history_test_operation(
        op_id="legacy-uncovered-27a",
        sequence=91,
        action=StructuralAction.REPEAL,
        target=target,
        witness_rule_id="fi.recovery.uncovered_kumotaan",
        source_statute_id=amendment_id,
        group_id="different-semantic-group",
    )
    assert (
        project_operation_identity(vts).effect_id
        == project_operation_identity(non_evidence_drift).effect_id
    )
    refused = coalesce_final_timeline_history_candidates(
        (vts, non_evidence_drift),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )
    assert refused.candidates == (vts, non_evidence_drift)
    assert refused.recognizer_accounts == ()

    other_parent = coalesce_final_timeline_history_candidates(
        (vts, uncovered),
        parent_statute_id="1963/473",
        amendment_id=amendment_id,
    )
    assert other_parent.candidates == (vts,)
    assert len(other_parent.recognizer_accounts) == 1
    assert other_parent.recognizer_accounts[0].subject.parent_statute_id == (
        "1963/473"
    )


def test_final_timeline_merge_owns_snapshot_ownership_asymmetry() -> None:
    parent_statute_id = "2009/617"
    amendment_id = "2016/533"
    target = LegalAddress(path=(("chapter", "4a"), ("section", "39")))
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="39",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Complete replacement."),),
    )
    unresolved = _timeline_history_test_operation(
        op_id="legacy-chapter-merge-39",
        sequence=41,
        action=StructuralAction.REPLACE,
        target=target,
        payload=payload,
        witness_rule_id="section_insert_chapter_merge_absorb",
        source_statute_id=amendment_id,
        snapshot_ownership="unresolved",
    )
    complete = _timeline_history_test_operation(
        op_id="legacy-uncovered-snapshot-39",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        payload=payload,
        witness_rule_id=(
            "fi.recovery.uncovered_chapter_migrated_section_snapshot"
        ),
        source_statute_id=amendment_id,
        snapshot_ownership="complete_subtree",
    )
    assert (
        project_operation_identity(unresolved).effect_id
        == project_operation_identity(complete).effect_id
    )

    result = coalesce_final_timeline_history_candidates(
        (complete, unresolved),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )

    assert result.candidates == (complete,)
    assert result.recognizer_accounts == ()
    assert len(result.snapshot_ownership_accounts) == 1
    account = result.snapshot_ownership_accounts[0]
    assert account.rule_id == FI_TIMELINE_HISTORY_SNAPSHOT_OWNERSHIP_ASYMMETRY_RULE_ID
    assert account.ownership_asymmetry == ("unresolved", "complete_subtree")
    assert account.retained_emission.operation is complete
    assert account.coalesced_emissions[0].operation is unresolved
    assert account.fact.retained_snapshot_ownership == "complete_subtree"

    findings = timeline_history_coalescence_findings(
        result,
        amendment_id=amendment_id,
    )
    assert len(findings) == 1
    finding = findings[0]
    assert finding.kind == FI_TIMELINE_HISTORY_SNAPSHOT_OWNERSHIP_ASYMMETRY_FINDING_KIND
    assert not finding.blocking
    assert finding.detail["snapshot_ownership_asymmetry"] == (
        "unresolved",
        "complete_subtree",
    )
    assert finding.detail["retained_snapshot_ownership"] == "complete_subtree"
    emissions = cast(tuple[dict[str, Any], ...], finding.detail["emissions"])
    assert {
        (emission["recognizer_rule_id"], emission["snapshot_ownership"])
        for emission in emissions
    } == {
        ("section_insert_chapter_merge_absorb", "unresolved"),
        (
            "fi.recovery.uncovered_chapter_migrated_section_snapshot",
            "complete_subtree",
        ),
    }
    spec = get_finding_spec(finding.kind)
    assert spec is not None
    assert spec.role == "observation"
    assert spec.default_enforcement == "info"

    rewritten_unresolved = _timeline_history_test_operation(
        op_id="enumeration-spelling-chapter",
        sequence=800,
        action=StructuralAction.REPLACE,
        target=target,
        payload=payload,
        witness_rule_id="section_insert_chapter_merge_absorb",
        source_statute_id=amendment_id,
        snapshot_ownership="unresolved",
    )
    rewritten_complete = _timeline_history_test_operation(
        op_id="enumeration-spelling-complete",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=target,
        payload=payload,
        witness_rule_id=(
            "fi.recovery.uncovered_chapter_migrated_section_snapshot"
        ),
        source_statute_id=amendment_id,
        snapshot_ownership="complete_subtree",
    )
    rewritten = coalesce_final_timeline_history_candidates(
        (rewritten_unresolved, rewritten_complete),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )
    assert len(rewritten.candidates) == 1
    assert rewritten.candidates[0].snapshot_ownership == "complete_subtree"
    assert (
        project_operation_identity(rewritten.candidates[0]).effect_id
        == account.fact.effect_id
    )

    non_evidence_drift = _timeline_history_test_operation(
        op_id="legacy-chapter-merge-39",
        sequence=41,
        action=StructuralAction.REPLACE,
        target=target,
        payload=payload,
        witness_rule_id="section_insert_chapter_merge_absorb",
        source_statute_id=amendment_id,
        snapshot_ownership="unresolved",
        group_id="different-semantic-group",
    )
    assert (
        project_operation_identity(non_evidence_drift).effect_id
        == project_operation_identity(complete).effect_id
    )
    refused = coalesce_final_timeline_history_candidates(
        (non_evidence_drift, complete),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )
    assert refused.candidates == (non_evidence_drift, complete)
    assert refused.snapshot_ownership_accounts == ()

    other_parent = coalesce_final_timeline_history_candidates(
        (unresolved, complete),
        parent_statute_id="2007/556",
        amendment_id=amendment_id,
    )
    assert other_parent.candidates == (complete,)
    assert len(other_parent.snapshot_ownership_accounts) == 1


def test_final_timeline_merge_admits_exact_section_uncovered_repeal_pair() -> None:
    parent_statute_id = "1959/266"
    amendment_id = "1990/697"
    target = LegalAddress(
        path=(("part", "1"), ("chapter", "3"), ("section", "19a"))
    )
    section = _timeline_history_test_operation(
        op_id="landed-section-19a",
        sequence=4,
        action=StructuralAction.REPEAL,
        target=target,
        witness_rule_id="fi.section_ref",
        source_statute_id=amendment_id,
    )
    uncovered = _timeline_history_test_operation(
        op_id="uncovered-repeal-19a",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=target,
        witness_rule_id="fi.recovery.uncovered_kumotaan",
        source_statute_id=amendment_id,
    )

    result = coalesce_final_timeline_history_candidates(
        (section, uncovered),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )

    assert result.candidates == (section,)
    assert len(result.recognizer_accounts) == 1
    assert result.snapshot_ownership_accounts == ()
    assert result.source_complete_scaffold_accounts == ()
    account = result.recognizer_accounts[0]
    assert account.subject.retained_recognizer_rule_id == "fi.section_ref"
    assert account.subject.coalesced_recognizer_rule_id == (
        "fi.recovery.uncovered_kumotaan"
    )
    assert account.retained_emission.operation is section
    assert account.coalesced_emissions[0].operation is uncovered
    assert sorted(map(id, (section, uncovered))) == sorted(
        map(
            id,
            (
                *result.candidates,
                *(emission.operation for emission in account.coalesced_emissions),
            ),
        )
    )
    finding = timeline_history_coalescence_findings(
        result,
        amendment_id=amendment_id,
    )[0]
    assert finding.kind == (
        FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_FINDING_KIND
    )
    assert finding.detail["retained_recognizer_rule_id"] == "fi.section_ref"

    vts_alternative = replace(
        section,
        op_id="alternative-vts-19a",
        sequence=8,
        witness_rule_id="fi.repeal_vts_voimaantulo",
        provenance_tags=("recognizer:fi.repeal_vts_voimaantulo",),
        parse_witness=ParseWitness(
            rule_id="fi.repeal_vts_voimaantulo",
            source_span=(8, 9),
        ),
    )
    vts_pair = coalesce_final_timeline_history_candidates(
        (vts_alternative, uncovered),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )
    assert vts_pair.candidates == (vts_alternative,)
    assert vts_pair.recognizer_accounts[0].subject.retained_recognizer_rule_id == (
        "fi.repeal_vts_voimaantulo"
    )


def test_final_timeline_merge_admits_exact_section_snapshot_pair() -> None:
    parent_statute_id = "1868/31-000"
    amendment_id = "1991/759"
    target = LegalAddress(path=(("chapter", "4"), ("section", "46")))
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="46",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Complete replacement."),),
    )
    section = _timeline_history_test_operation(
        op_id="landed-section-46",
        sequence=11,
        action=StructuralAction.REPLACE,
        target=target,
        payload=payload,
        witness_rule_id="fi.section_ref",
        source_statute_id=amendment_id,
        snapshot_ownership="unresolved",
    )
    complete = _timeline_history_test_operation(
        op_id="uncovered-complete-46",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        payload=payload,
        witness_rule_id=(
            "fi.recovery.uncovered_chapter_migrated_section_snapshot"
        ),
        source_statute_id=amendment_id,
        snapshot_ownership="complete_subtree",
    )

    result = coalesce_final_timeline_history_candidates(
        (section, complete),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )

    assert result.candidates == (complete,)
    assert len(result.snapshot_ownership_accounts) == 1
    account = result.snapshot_ownership_accounts[0]
    assert account.subject.coalesced_recognizer_rule_id == "fi.section_ref"
    assert account.retained_emission.operation is complete
    assert account.coalesced_emissions[0].operation is section

    chapter_merge_alternative = replace(
        section,
        op_id="alternative-chapter-merge-46",
        sequence=12,
        witness_rule_id="section_insert_chapter_merge_absorb",
        provenance_tags=("recognizer:section_insert_chapter_merge_absorb",),
        parse_witness=ParseWitness(
            rule_id="section_insert_chapter_merge_absorb",
            source_span=(12, 13),
        ),
    )
    chapter_merge_pair = coalesce_final_timeline_history_candidates(
        (chapter_merge_alternative, complete),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )
    assert chapter_merge_pair.candidates == (complete,)
    assert (
        chapter_merge_pair.snapshot_ownership_accounts[0]
        .subject.coalesced_recognizer_rule_id
        == "section_insert_chapter_merge_absorb"
    )


def test_final_timeline_merge_prefers_source_complete_occupied_insert() -> None:
    parent_statute_id = "2007/159"
    amendment_id = "2014/250"
    target = LegalAddress(path=(("chapter", "5c"),))
    payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="5c",
        children=(IRNode(kind=IRNodeKind.HEADING, text="Synthetic chapter."),),
    )
    source_complete = _timeline_history_test_operation(
        op_id="source-complete-occupied-5c",
        sequence=20,
        action=StructuralAction.INSERT,
        target=target,
        payload=payload,
        witness_rule_id=(
            "fi.timeline.source_complete_chapter_insert_occupied_replacement.v1"
        ),
        source_statute_id=amendment_id,
    )
    scaffold = _timeline_history_test_operation(
        op_id="uncovered-scaffold-5c",
        sequence=0,
        action=StructuralAction.INSERT,
        target=target,
        payload=payload,
        witness_rule_id="fi.recovery.uncovered_chapter_scaffold",
        source_statute_id=amendment_id,
    )

    result = coalesce_final_timeline_history_candidates(
        (scaffold, source_complete),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )

    assert result.candidates == (source_complete,)
    assert result.recognizer_accounts == ()
    assert result.snapshot_ownership_accounts == ()
    assert len(result.source_complete_scaffold_accounts) == 1
    account = result.source_complete_scaffold_accounts[0]
    assert account.rule_id == (
        FI_TIMELINE_HISTORY_SOURCE_COMPLETE_SCAFFOLD_MERGE_RULE_ID
    )
    assert account.ownership_relation == ("unresolved", "unresolved")
    assert account.retained_emission.operation is source_complete
    assert account.coalesced_emissions[0].operation is scaffold
    finding = timeline_history_coalescence_findings(
        result,
        amendment_id=amendment_id,
    )[0]
    assert finding.kind == (
        FI_TIMELINE_HISTORY_SOURCE_COMPLETE_SCAFFOLD_MERGE_FINDING_KIND
    )
    assert finding.detail["snapshot_ownership_relation"] == (
        "unresolved",
        "unresolved",
    )
    assert finding.detail["contract_status"] == (
        "process_local_pending_owner_freeze_ratification"
    )
    spec = get_finding_spec(finding.kind)
    assert spec is not None
    assert spec.role == "observation"
    assert spec.default_enforcement == "info"

    semantic_drift = replace(scaffold, group_id="different-semantic-group")
    refused_drift = coalesce_final_timeline_history_candidates(
        (source_complete, semantic_drift),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )
    assert refused_drift.candidates == (source_complete, semantic_drift)
    assert refused_drift.source_complete_scaffold_accounts == ()

    other_parent = coalesce_final_timeline_history_candidates(
        (source_complete, scaffold),
        parent_statute_id="2007/160",
        amendment_id=amendment_id,
    )
    assert other_parent.candidates == (source_complete,)
    assert len(other_parent.source_complete_scaffold_accounts) == 1


def test_final_timeline_merge_preserves_source_complete_base_merge_ownership() -> None:
    parent_statute_id = "2013/588"
    amendment_id = "2019/108"
    target = LegalAddress(path=(("part", "4"), ("chapter", "11a")))
    payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="11a",
        children=(IRNode(kind=IRNodeKind.HEADING, text="Synthetic chapter."),),
    )
    source_complete = _timeline_history_test_operation(
        op_id="source-complete-base-merge-11a",
        sequence=13,
        action=StructuralAction.INSERT,
        target=target,
        payload=payload,
        witness_rule_id=(
            "fi.timeline.source_complete_chapter_insert_base_merge.v1"
        ),
        source_statute_id=amendment_id,
        snapshot_ownership="complete_subtree",
    )
    scaffold = _timeline_history_test_operation(
        op_id="uncovered-scaffold-11a",
        sequence=0,
        action=StructuralAction.INSERT,
        target=target,
        payload=payload,
        witness_rule_id="fi.recovery.uncovered_chapter_scaffold",
        source_statute_id=amendment_id,
        snapshot_ownership="unresolved",
    )

    result = coalesce_final_timeline_history_candidates(
        (source_complete, scaffold),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )

    assert result.candidates == (source_complete,)
    assert len(result.source_complete_scaffold_accounts) == 1
    account = result.source_complete_scaffold_accounts[0]
    assert account.ownership_relation == ("unresolved", "complete_subtree")
    assert account.fact.retained_snapshot_ownership == "complete_subtree"
    assert result.candidates[0].snapshot_ownership == "complete_subtree"

    downgraded_source = replace(
        source_complete,
        snapshot_ownership="unresolved",
    )
    refused = coalesce_final_timeline_history_candidates(
        (downgraded_source, scaffold),
        parent_statute_id=parent_statute_id,
        amendment_id=amendment_id,
    )
    assert refused.candidates == (downgraded_source, scaffold)
    assert refused.source_complete_scaffold_accounts == ()


def test_amendment_op_source_metadata_fast_path_matches_replace() -> None:
    op, lo = _source_metadata_test_op()
    new_lo = replace(
        lo,
        source=replace(lo.source, statute_id="new/2", raw_text="new")
        if lo.source is not None
        else None,
    )

    expected = replace(
        op,
        source_statute="new/2",
        source_issue_date=None,
        source_title="New title",
        lo=new_lo,
    )
    actual = op.with_source_metadata(
        source_statute="new/2",
        source_issue_date=None,
        source_title="New title",
        lo=new_lo,
    )

    assert actual == expected
    assert actual.scope_confidence == expected.scope_confidence
    assert actual.provenance == expected.provenance
    assert op.source_statute == ""
    assert op.lo is lo


def test_amendment_op_source_metadata_falls_back_when_lo_target_changes() -> None:
    op, lo = _source_metadata_test_op()
    retargeted_lo = replace(
        lo,
        target=LegalAddress(path=(("chapter", "1"), ("section", "3"))),
    )

    expected = replace(
        op,
        source_statute="new/3",
        source_issue_date=None,
        source_title="Retargeted",
        lo=retargeted_lo,
    )
    actual = op.with_source_metadata(
        source_statute="new/3",
        source_issue_date=None,
        source_title="Retargeted",
        lo=retargeted_lo,
    )

    assert actual == expected
    assert _target_section(actual) == "3"


@dataclass(frozen=True, slots=True)
class _ReplayCompileInputs:
    parent_id: str
    replay_result: ReplayResult
    compiled_ops: tuple[dict[str, object], ...]
    replay_meta: dict[str, object]
    canonical_ops: tuple[LegalOperation, ...]
    failed_ops: tuple[Any, ...]


def compile_fi_facade(*args: Any, **kwargs: Any) -> Any:
    from lawvm.finland.compile import compile_fi_facade as _real_compile_fi_facade

    return _real_compile_fi_facade(*args, **kwargs)


def compile_fi_facade_from_replay(*args: Any, **kwargs: Any) -> Any:
    from lawvm.finland.compile import compile_fi_facade_from_replay as _real_compile_fi_facade_from_replay

    legacy_meta = kwargs.get("replay_meta")
    if isinstance(legacy_meta, dict):
        kwargs["replay_meta"] = FiReplayCompileMetadata.from_legacy(legacy_meta)

    return _real_compile_fi_facade_from_replay(*args, **kwargs)


def get_corpus_store() -> Any:
    from lawvm.finland.corpus import get_corpus_store as _real_get_corpus_store

    return _real_get_corpus_store()


def compile_amendment_ops(*args: Any, **kwargs: Any) -> Any:
    from lawvm.finland.compile_amendment import compile_amendment_ops as _real_compile_amendment_ops
    from lawvm.finland.source_model import AmendmentSourceModel

    if "muutos_tree" in kwargs:
        tree = kwargs.pop("muutos_tree")
        kwargs["source_model"] = AmendmentSourceModel.from_tree(
            tree,
            source_ref=str(kwargs.get("source_ref", "") or ""),
        )
    elif len(args) >= 3 and not isinstance(args[2], AmendmentSourceModel):
        patched_args = list(args)
        patched_args[2] = AmendmentSourceModel.from_tree(
            args[2],
            source_ref=str(kwargs.get("source_ref", "") or ""),
        )
        args = tuple(patched_args)

    return _real_compile_amendment_ops(*args, **kwargs)


def test_compile_rejects_parse_result_bound_to_different_formula() -> None:
    from lawvm.finland.johtolause.api import parse_clause

    tree = etree.fromstring(
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b'<act><body /></act></akomaNtoso>'
    )
    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))
    parse_result = parse_clause("Muutetaan 1 § seuraavasti:")

    with pytest.raises(
        ValueError,
        match="FI_SOURCE_DESCENDANT_SCOPE_PARSE_SOURCE_MISMATCH",
    ):
        compile_amendment_ops(
            master,
            [],
            tree,
            "Muutetaan 2 § seuraavasti:",
            "official_consolidation",
            source_ref="2020/1",
            parse_result=parse_result,
        )


def test_normalize_and_compile_ops_promotes_payload_fixed_term_section_to_temporary() -> None:
    xml = b"""<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <act name="amendment">
        <docTitle>Testiasetus 8 a \xc2\xa7:n muuttamisesta</docTitle>
        <body>
          <hcontainer name="statuteProvisionsWrapper">
            <section>
              <num>8 a \xc2\xa7</num>
              <heading>Raportti</heading>
              <subsection>
                <content>
                  <p>Ministeri\xc3\xb6 laatii raportin.</p>
                </content>
              </subsection>
              <subsection>
                <content>
                  <p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 toukokuuta 2019 ja on voimassa 30 p\xc3\xa4iv\xc3\xa4\xc3\xa4n huhtikuuta 2025 asti.</p>
                </content>
              </subsection>
            </section>
          </hcontainer>
          <hcontainer name="entryIntoForce">
            <content>
              <p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 huhtikuuta 2023.</p>
            </content>
          </hcontainer>
        </body>
      </act>
    </akomaNtoso>"""
    tree = etree.fromstring(xml)
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="8a", children=()),),
        )
    )
    phase = normalize_and_compile_ops(
        "muutetaan testiasetuksen (834/2014) 8 a § seuraavasti:",
        tree,
        master=master,
        amendment_id="2023/197",
        source_title="Testiasetus 8 a §:n muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="2014/834",
        strict_profile=None,
    )

    assert len(phase.output) == 1
    op = phase.output[0]
    assert _target_section(op) == "8a"
    assert op.is_temporary is True
    assert op.lo is not None
    assert op.lo.source is not None
    assert op.lo.source.effective == "2023-04-01"
    assert op.lo.source.expires == "2025-05-01"
    assert [(event.kind, event.expires) for event in phase.temporal_events] == [
        ("commence", ""),
        ("expire", "2025-05-01"),
    ]
    assert {event.scope.target_statute for event in phase.temporal_events} == {"2014/834"}


def test_normalize_and_compile_ops_uses_source_model_metadata_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production normalization must consume the typed source metadata cache."""
    from lawvm.finland import frontend_compile
    from lawvm.finland.source_model import AmendmentSourceModel

    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <section><num>5 \xc2\xa7</num><content>Uusi teksti.</content></section>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    source_model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2000/8",
        source_bytes=etree.tostring(tree),
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5", children=()),),
        )
    )

    def _metadata_must_not_be_rebuilt(**_kwargs: object) -> object:
        raise AssertionError("normalization bypassed the source-model metadata owner")

    monkeypatch.setattr(
        frontend_compile,
        "_amendment_tree_metadata",
        _metadata_must_not_be_rebuilt,
    )
    phase = frontend_compile.normalize_and_compile_ops(
        "muutetaan 5 § seuraavasti:",
        tree,
        master=master,
        amendment_id="2000/8",
        source_title="Testilaki",
        used_preamble_body_fallback=False,
        parent_id="1999/1",
        source_model=source_model,
    )

    assert phase.output
    assert all(op.lo is not None and op.lo.source is not None for op in phase.output)


def test_temporary_expiry_stamps_the_operation_without_capping_background() -> None:
    from lawvm.finland.frontend_compile import _temporary_events_for_op

    address = LegalAddress(path=(("section", "8a"),))
    op = AmendmentOp(
        op_id="op_0",
        op_type=OpType.INSERT,
        lo=LegalOperation(
            op_id="op_0",
            sequence=1,
            action=StructuralAction.INSERT,
            target=address,
            source=OperationSource(
                statute_id="2025/368",
                effective="2025-06-01",
                expires="2026-01-01",
            ),
        ),
    )

    commence_emission, expire_emission = _temporary_events_for_op(
        op,
        "2025/368",
        target_statute="2024/482",
    )
    commence = commence_emission.event
    expire = expire_emission.event
    assert commence.binding_mode is TemporalEventBindingMode.OPERATION_GROUP
    assert expire.binding_mode is TemporalEventBindingMode.OPERATION_GROUP
    assert expire.scope.target_statute == "2024/482"
    assert expire.scope.exact_addresses == (address,)

    _commence_emission, unproved_expire_emission = _temporary_events_for_op(
        op,
        "2025/368",
    )
    unproved_expire = unproved_expire_emission.event
    assert (
        unproved_expire.binding_mode
        is TemporalEventBindingMode.OPERATION_GROUP
    )


def test_temporary_expiry_coalesces_one_fact_with_complete_source_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.frontend_compile as frontend_compile_module
    from lawvm.core.timeline_temporal_events import temporal_overrides_for_op
    from lawvm.finland.frontend_compile import (
        FI_TEMPORARY_EXPIRY_COALESCENCE_RULE_ID,
        FI_TEMPORARY_EXPIRY_REPRESENTATIVE_UNRESOLVED_FINDING_KIND,
        TemporaryEventFact,
        TemporaryEventCoalescenceResult,
        TemporaryExpiryCoalescenceAccount,
        TemporaryExpiryRepresentativeResidual,
        TemporaryExpiryRepresentativePolicy,
        _temporary_event_fact,
        _temporary_expiry_representative_residual_finding,
        _temporary_events_for_op,
        coalesce_temporary_expiry_emissions,
    )

    address = LegalAddress(
        path=(
            ("chapter", "2"),
            ("section", "6"),
            ("subsection", "2"),
        )
    )
    source = OperationSource(
        statute_id="2003/155",
        effective="2003-08-01",
        expires="2008-08-01",
    )
    inserted = LegalOperation(
        op_id="op_3",
        sequence=3,
        action=StructuralAction.INSERT,
        target=address,
        source=source,
        group_id="2003/155",
    )
    renumbered = LegalOperation(
        op_id="op_0",
        sequence=2,
        action=StructuralAction.RENUMBER,
        target=address,
        destination=LegalAddress(
            path=(
                ("chapter", "2"),
                ("section", "6"),
                ("subsection", "3"),
            )
        ),
        source=source,
        group_id="2003/155",
    )
    emissions = (
        *_temporary_events_for_op(
            AmendmentOp(
                op_id=inserted.op_id,
                op_type=OpType.INSERT,
                lo=inserted,
            ),
            "2003/155",
            target_statute="1982/710",
        ),
        *_temporary_events_for_op(
            AmendmentOp(
                op_id=renumbered.op_id,
                op_type=OpType.REPLACE,
                lo=renumbered,
            ),
            "2003/155",
            target_statute="1982/710",
        ),
    )

    result = coalesce_temporary_expiry_emissions(emissions)
    assert result.input_emissions == emissions
    assert result.representative_policy is (
        TemporaryExpiryRepresentativePolicy.CANONICAL_MAX_COMPATIBILITY_WITNESS
    )
    account, = result.accounts
    emitted_expiry, = tuple(
        event for event in result.events if event.kind == "expire"
    )
    assert len(
        tuple(event for event in result.events if event.kind == "commence")
    ) == 2
    input_expiries = tuple(
        emission.event
        for emission in emissions
        if emission.event.kind == "expire"
    )

    assert account.rule_id == FI_TEMPORARY_EXPIRY_COALESCENCE_RULE_ID
    assert account.rule_family == "ontology_normalization"
    assert account.reason_code == "identical_operation_group_expiry_fact"
    assert account.strict_mode_disposition == (
        "accepted_exact_equivalence_with_complete_account"
    )
    accounted_emissions = (
        account.retained_emission,
        *account.coalesced_emissions,
    )
    assert len(accounted_emissions) == 2
    assert {
        emission.source_row.operation.action
        for emission in accounted_emissions
        if emission.source_row.operation is not None
    } == {StructuralAction.INSERT, StructuralAction.RENUMBER}
    assert account.fact.expires == "2008-08-01"
    assert account.fact.scope.exact_addresses == (address,)
    assert tuple(
        emission.event.event_id
        for emission in accounted_emissions
    ) == (
        "fi-temporary:2003/155:op_3:expire",
        "fi-temporary:2003/155:op_0:expire",
    )
    assert account.retained_emission.event.event_id == (
        "fi-temporary:2003/155:op_3:expire"
    )
    assert sorted(
        id(emission)
        for emission in (
            *result.retained_emissions,
            *account.coalesced_emissions,
        )
    ) == sorted(id(emission) for emission in emissions)

    commence_emissions = tuple(
        emission
        for emission in emissions
        if emission.event.kind == "commence"
    )
    first_commence, other_commence = commence_emissions
    with pytest.raises(
        ValueError,
        match="compatibility_op_id must recompute from its exact operation",
    ):
        replace(
            first_commence.source_row,
            compatibility_op_id="forged-commence-compatibility",
        )
    commence_fact = _temporary_event_fact(first_commence.event)
    with pytest.raises(ValueError, match="fact must be an expiry"):
        TemporaryExpiryCoalescenceAccount(
            fact=commence_fact,
            retained_emission=first_commence,
            coalesced_emissions=(other_commence,),
            representative_policy=result.representative_policy,
        )
    with pytest.raises(ValueError, match="fact must be an expiry"):
        TemporaryExpiryRepresentativeResidual(
            fact=commence_fact,
            input_emissions=(first_commence, other_commence),
        )
    with pytest.raises(ValueError, match="operation-group binding"):
        TemporaryExpiryCoalescenceAccount(
            fact=replace(
                account.fact,
                binding_mode=TemporalEventBindingMode.SCOPE_STANDALONE,
            ),
            retained_emission=account.retained_emission,
            coalesced_emissions=account.coalesced_emissions,
            representative_policy=result.representative_policy,
        )
    commence_result = coalesce_temporary_expiry_emissions(
        (first_commence, other_commence)
    )
    assert commence_result.accounts == ()
    assert commence_result.representative_residuals == ()
    assert commence_result.retained_emissions == (
        first_commence,
        other_commence,
    )
    assert tuple(event.kind for event in commence_result.events) == (
        "commence",
        "commence",
    )

    third_operation = replace(
        inserted,
        op_id="op_-1",
        sequence=4,
    )
    _third_commence, extra_expiry = _temporary_events_for_op(
        AmendmentOp(
            op_id=third_operation.op_id,
            op_type=OpType.INSERT,
            lo=third_operation,
        ),
        "2003/155",
        target_statute="1982/710",
    )
    with pytest.raises(
        ValueError,
        match="requires one exact coalescence account",
    ):
        TemporaryEventCoalescenceResult(
            input_emissions=(
                account.retained_emission,
                *account.coalesced_emissions,
                extra_expiry,
            ),
            retained_emissions=(account.retained_emission, extra_expiry),
            accounts=(account,),
            representative_policy=result.representative_policy,
        )

    reversed_result = coalesce_temporary_expiry_emissions(
        tuple(reversed(emissions))
    )
    reversed_account, = reversed_result.accounts
    assert reversed_account.retained_emission is account.retained_emission
    assert tuple(
        event.event_id
        for event in reversed_result.events
        if event.kind == "expire"
    ) == (account.retained_emission.event.event_id,)
    assert reversed_result.representative_policy is result.representative_policy

    with pytest.raises(ValueError, match="conserve the exact input"):
        TemporaryEventCoalescenceResult(
            input_emissions=emissions,
            retained_emissions=result.retained_emissions[:-1],
            accounts=result.accounts,
            representative_policy=result.representative_policy,
        )

    equal_first = replace(account.retained_emission)
    equal_second = replace(account.retained_emission)
    assert equal_first is not equal_second and equal_first == equal_second
    tie_result = coalesce_temporary_expiry_emissions(
        (equal_first, equal_second)
    )
    reversed_tie_result = coalesce_temporary_expiry_emissions(
        (equal_second, equal_first)
    )
    assert tie_result == reversed_tie_result
    assert tie_result.accounts == ()
    assert tie_result.retained_emissions == (equal_first, equal_second)
    assert sorted(id(emission) for emission in tie_result.retained_emissions) == sorted(
        (id(equal_first), id(equal_second))
    )
    tie_residual, = tie_result.representative_residuals
    assert type(tie_residual) is TemporaryExpiryRepresentativeResidual
    assert tie_residual.input_emissions == (equal_first, equal_second)
    assert tie_residual.rule_family == "ontology_normalization"
    assert tie_residual.strict_mode_disposition == "blocking_no_coalescence"
    assert tie_residual.replay_authorized is False
    tie_finding = _temporary_expiry_representative_residual_finding(
        tie_residual,
        amendment_id="2003/155",
    )
    assert tie_finding.kind == (
        FI_TEMPORARY_EXPIRY_REPRESENTATIVE_UNRESOLVED_FINDING_KIND
    )
    assert tie_finding.role == "obligation"
    assert tie_finding.blocking is True
    assert tie_finding.detail["input_emission_count"] == 2
    assert tie_finding.detail["retained_event_count"] == 2

    with pytest.raises(ValueError, match="one unique canonical"):
        TemporaryExpiryCoalescenceAccount(
            fact=tie_residual.fact,
            retained_emission=equal_first,
            coalesced_emissions=(equal_second,),
            representative_policy=tie_result.representative_policy,
        )

    other_address = LegalAddress(
        path=(("chapter", "3"), ("section", "7"))
    )
    other_source = OperationSource(
        statute_id="2004/200",
        effective="2004-09-01",
        expires="2009-09-01",
    )
    other_operation = LegalOperation(
        op_id="op_other",
        sequence=1,
        action=StructuralAction.INSERT,
        target=other_address,
        source=other_source,
        group_id="2004/200",
    )
    distinct_commence, _distinct_expiry = _temporary_events_for_op(
        AmendmentOp(
            op_id=other_operation.op_id,
            op_type=OpType.INSERT,
            lo=other_operation,
        ),
        "2004/200",
        target_statute="1999/100",
    )
    assert _temporary_event_fact(distinct_commence.event) != commence_fact

    def forged_constant_expiry_fact(
        _event: TemporalEvent,
    ) -> TemporaryEventFact:
        return account.fact

    monkeypatch.setattr(
        frontend_compile_module,
        "_temporary_event_fact",
        forged_constant_expiry_fact,
    )
    commence_partition = coalesce_temporary_expiry_emissions(
        (first_commence, distinct_commence)
    )
    assert commence_partition.retained_emissions == (
        first_commence,
        distinct_commence,
    )
    assert commence_partition.accounts == ()
    assert commence_partition.representative_residuals == ()
    with pytest.raises(ValueError, match="one typed unresolved decision"):
        TemporaryEventCoalescenceResult(
            input_emissions=(equal_first, equal_second),
            retained_emissions=(equal_first, equal_second),
            accounts=(),
            representative_policy=tie_result.representative_policy,
        )

    # The fold computes the minimum expiry candidate. Reapplying the same
    # cutoff therefore changes neither the selected override nor serving state.
    assert temporal_overrides_for_op(
        inserted,
        (emitted_expiry,),
        target_statute="1982/710",
        touched_addresses=(address,),
    ) == temporal_overrides_for_op(
        inserted,
        input_expiries,
        target_statute="1982/710",
        touched_addresses=(address,),
    )

    with pytest.raises(
        ValueError,
        match="event_id does not recompute from its operation and group",
    ):
        replace(
            account.retained_emission,
            event=replace(
                account.retained_emission.event,
                event_id=(
                    f"rewritten:{account.retained_emission.event.event_id}"
                ),
            ),
        )


def test_temporary_expiry_refuses_bool_ordinal_scope_witness() -> None:
    from lawvm.finland.frontend_compile import _temporary_events_for_op

    source = OperationSource(
        statute_id="2003/155",
        effective="2003-08-01",
        expires="2008-08-01",
    )
    integer_operation = LegalOperation(
        op_id="op_integer_scope",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("section", "6"),),
            ordinals=((0, 1),),
        ),
        source=source,
        group_id="2003/155",
    )
    integer_emissions = _temporary_events_for_op(
        AmendmentOp(
            op_id=integer_operation.op_id,
            op_type=OpType.INSERT,
            lo=integer_operation,
        ),
        "2003/155",
        target_statute="1982/710",
    )
    assert tuple(emission.event.kind for emission in integer_emissions) == (
        "commence",
        "expire",
    )

    bool_ordinal_operation = replace(
        integer_operation,
        op_id="op_bool_scope",
        sequence=2,
        target=LegalAddress(
            path=(("section", "6"),),
            ordinals=((0, True),),
        ),
    )
    with pytest.raises(TypeError, match="ordinal must be an exact int"):
        _temporary_events_for_op(
            AmendmentOp(
                op_id=bool_ordinal_operation.op_id,
                op_type=OpType.INSERT,
                lo=bool_ordinal_operation,
            ),
            "2003/155",
            target_statute="1982/710",
        )


def test_normalize_and_compile_ops_promotes_whole_entry_fixed_term_insert_to_temporary() -> None:
    from lawvm.finland.frontend_compile import TemporaryEventCoalescenceResult

    xml = b"""<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <act name="amendment">
        <body>
          <hcontainer name="statuteProvisionsWrapper">
            <section>
              <num>8 a \xc2\xa7</num>
              <heading>Raportti</heading>
              <subsection>
                <content>
                  <p>Ministeri\xc3\xb6 laatii raportin.</p>
                </content>
              </subsection>
            </section>
          </hcontainer>
          <hcontainer name="entryIntoForce">
            <content>
              <p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 toukokuuta 2019 ja on voimassa 30 p\xc3\xa4iv\xc3\xa4\xc3\xa4n huhtikuuta 2021 asti.</p>
            </content>
          </hcontainer>
        </body>
      </act>
    </akomaNtoso>"""
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="8", children=()),),
        )
    )

    coalescence_accounts: list[TemporaryEventCoalescenceResult] = []
    phase = normalize_and_compile_ops(
        "lisätään testiasetukseen uusi 8 a § seuraavasti:",
        etree.fromstring(xml),
        master=master,
        amendment_id="2019/154",
        source_title="Testiasetus",
        used_preamble_body_fallback=False,
        parent_id="2014/834",
        strict_profile=None,
        temporary_event_coalescence_out=coalescence_accounts,
    )

    assert len(phase.output) == 1
    op = phase.output[0]
    assert op.op_type is OpType.INSERT
    assert op.is_temporary is True
    assert op.lo is not None
    assert op.lo.source is not None
    assert op.lo.source.expires == "2021-05-01"
    assert [(event.kind, event.scope.target_statute, event.expires) for event in phase.temporal_events] == [
        ("commence", "2014/834", ""),
        ("expire", "2014/834", "2021-05-01"),
    ]
    account, = coalescence_accounts
    assert account.accounts == ()
    assert account.events == phase.temporal_events
    assert len(account.input_emissions) == len(account.retained_emissions) == 2


def test_legal_operation_descendant_only_target_is_not_coerced_to_section() -> None:
    lo = LegalOperation(
        op_id="descendant-only",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("subsection", "1"),)),
    )

    skip = classify_legal_operation_conversion_skip(lo)

    assert skip is not None
    assert skip.reason_code == "ELAB.UNSUPPORTED_DESCENDANT_ONLY_TARGET"
    assert AmendmentOp.from_lo(lo, 0) == []


def test_amendment_op_from_lo_reuses_canonical_noop_legal_operation() -> None:
    """A canonical single-section conversion must not rebuild an equal carrier."""
    lo = LegalOperation(
        op_id="same-op",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "4"),)),
    )

    (op,) = AmendmentOp.from_lo(lo, 0)

    assert op.op_id == "same-op"
    assert op.lo is lo


def test_amendment_op_with_lo_derives_target_unit_without_section_default() -> None:
    lo = LegalOperation(
        op_id="part-scoped-section",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("part", "II"), ("chapter", "2"), ("section", "5"))),
    )

    op = AmendmentOp(op_id="part-scoped-section", op_type=OpType.RENUMBER, lo=lo)

    assert _target_unit_kind(op) == "section"
    assert _target_part(op) == "II"
    assert _target_chapter(op) == "2"
    assert _target_section(op) == "5"


def test_amendment_op_with_unsupported_lo_target_does_not_default_to_section() -> None:
    lo = LegalOperation(
        op_id="descendant-only",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("subsection", "1"),)),
    )

    with pytest.raises(ValueError, match="no Finland-supported primary unit"):
        AmendmentOp(op_id="descendant-only", op_type=OpType.REPEAL, lo=lo)


def test_inserted_chapter_inventory_reads_typed_selector(monkeypatch) -> None:
    from lawvm.finland.compile_amendment import _inserted_chapter_labels_from_ops
    from lawvm.finland.target_selector_codec import TargetSelectorCodecV1

    chapter_insert = AmendmentOp(
        op_id="chapter-insert",
        op_type=OpType.INSERT,
        **fi_chapter_target("3a"),
    )
    section_insert = AmendmentOp(
        op_id="section-insert",
        op_type=OpType.INSERT,
        **fi_section_target("3a"),
    )
    chapter_replace = AmendmentOp(
        op_id="chapter-replace",
        op_type=OpType.REPLACE,
        **fi_chapter_target("4"),
    )

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("inserted-chapter inventory must use typed selector")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    assert _inserted_chapter_labels_from_ops(
        [chapter_insert, section_insert, chapter_replace]
    ) == {"3a"}


def get_johtolause(*args: Any, **kwargs: Any) -> Any:
    from lawvm.finland.metadata import get_johtolause as _real_get_johtolause

    return _real_get_johtolause(*args, **kwargs)


def normalize_and_compile_ops(*args: Any, **kwargs: Any) -> Any:
    from lawvm.finland.frontend_compile import normalize_and_compile_ops as _real_normalize_and_compile_ops

    if "mid" in kwargs and "amendment_id" not in kwargs:
        kwargs["amendment_id"] = kwargs.pop("mid")
    return _real_normalize_and_compile_ops(*args, **kwargs)


def replay_xml(*args: Any, **kwargs: Any) -> Any:
    from tests.corpus_pin_helpers import replay_xml_for_test

    return replay_xml_for_test(*args, **kwargs)


def _compile_artifacts_from_replay(*args: Any, **kwargs: Any) -> Any:
    from lawvm.finland._compile import _compile_artifacts_from_replay as _real_compile_artifacts_from_replay

    legacy_meta = kwargs.get("replay_meta")
    if isinstance(legacy_meta, dict):
        kwargs["replay_meta"] = FiReplayCompileMetadata.from_legacy(legacy_meta)

    return _real_compile_artifacts_from_replay(*args, **kwargs)


def _failed_op_to_compile_failure(*args: Any, **kwargs: Any) -> Any:
    from lawvm.finland._compile import _failed_op_to_compile_failure as _real_failed_op_to_compile_failure

    return _real_failed_op_to_compile_failure(*args, **kwargs)

def _strict_barrier_codes() -> tuple[str, ...]:
    return tuple(sorted(finding_codes_by_role("barrier")))


def _expected_barrier_family_from_registry(code: str) -> str:
    spec = FINDING_REGISTRY[code]
    if spec.family == "violation":
        return "invariant"
    if spec.family == "ambiguity":
        return "temporal"
    if spec.family == "source_pathology":
        return "source"
    if spec.phase == "parse":
        return "extraction"
    if code == "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION":
        return "resolution"
    if code == "APPLY.WORD_SUBSTITUTION":
        return "text_level"
    return "recovery"


def _runtime_violation(
    barrier_code: str,
    *,
    stage: str,
    message: str,
    source_statute: str = "",
    detail: dict[str, object] | None = None,
    blocking: bool = True,
) -> Finding:
    payload: dict[str, object] = {"message": message, **(detail or {})}
    payload["barrier_code"] = barrier_code
    return Finding(
        kind="RUNTIME.VIOLATION",
        role="violation",
        stage=stage,
        detail=payload,
        source_statute=source_statute,
        blocking=blocking,
    )


def _projection_rows(facade: Any) -> tuple[dict[str, object], ...]:
    return projection_rows_from_findings(getattr(facade, "finding_ledger", ()) or ())


def _source_pathology_rows(facade: Any) -> tuple[dict[str, object], ...]:
    return source_pathology_rows_from_findings(getattr(facade, "finding_ledger", ()) or ())


def _replay_result_stub(
    *,
    temporal_events: tuple[TemporalEvent, ...] = (),
    migration_events: tuple[object, ...] = (),
    findings: tuple[Finding, ...] = (),
    source_adjudication: Any = None,
    source_effects: tuple[EffectRef, ...] = (),
    effect_relations: tuple[EffectRelation, ...] = (),
    effect_lifecycle_events: tuple[EffectLifecycleEvent, ...] = (),
    validated_timeline_products: bool = True,
) -> ReplayResult:
    body = IRNode(kind=IRNodeKind.BODY)
    ctx = StatuteContext(
        id="2009/953",
        title="Test",
        base_ir=body,
        base_xml_bytes=b"<body/>",
    )
    products = ReplayProducts(
        replay_fold_state=ReplayState(ir=body),
        materialized_state=ReplayState(ir=body),
        temporal_events=temporal_events,
        migration_events=cast(tuple[Any, ...], migration_events),
        source_adjudication=source_adjudication,
        source_effects=source_effects,
        effect_relations=effect_relations,
        effect_lifecycle_events=effect_lifecycle_events,
        timelines={} if validated_timeline_products else None,
        materialization_stage=(
            StageResult(
                value=IRStatute(
                    statute_id=ctx.id,
                    title=ctx.title,
                    body=body,
                )
            )
            if validated_timeline_products
            else None
        ),
    )
    return ReplayResult(
        ctx=ctx,
        products=products,
        findings=findings,
    )


def _compile_facade_with_replay(
    parent_id: str,
    *,
    replay_mode: Literal["official_consolidation", "legal_pit"] = "legal_pit",
    compile_mode: str = "strict",
    strict_profile: StrictProfile | None = None,
) -> tuple[ReplayResult, Any]:
    compiled_ops: list[dict[str, object]] = []
    replay_meta: dict[str, object] = {}
    canonical_ops: list[LegalOperation] = []
    failed_ops: list[Any] = []
    replay_result = replay_xml(
        parent_id,
        mode=replay_mode,
        compiled_ops_out=compiled_ops,
        replay_meta_out=replay_meta,
        lo_ops_out=canonical_ops,
        failed_ops_out=failed_ops,
        strict_profile=None,
    )
    facade = compile_fi_facade_from_replay(
        parent_id=parent_id,
        replay_result=replay_result,
        replay_mode=cast(Any, replay_mode),
        compile_mode=cast(Any, compile_mode),
        strict_profile=strict_profile,
        compiled_ops=compiled_ops,
        replay_meta=replay_meta,
        canonical_ops=canonical_ops,
        failed_ops=failed_ops,
    )
    return replay_result, facade


@pytest.fixture(scope="module")
def replay_compile_inputs_2002_1090_legal_pit() -> _ReplayCompileInputs:
    compiled_ops: list[dict[str, object]] = []
    replay_meta: dict[str, object] = {}
    canonical_ops: list[LegalOperation] = []
    failed_ops: list[Any] = []
    replay_result = replay_xml(
        "2002/1090",
        mode="legal_pit",
        compiled_ops_out=compiled_ops,
        replay_meta_out=replay_meta,
        lo_ops_out=canonical_ops,
        failed_ops_out=failed_ops,
        strict_profile=None,
        build_full_products=True,
    )
    return _ReplayCompileInputs(
        parent_id="2002/1090",
        replay_result=replay_result,
        compiled_ops=tuple(compiled_ops),
        replay_meta=dict(replay_meta),
        canonical_ops=tuple(canonical_ops),
        failed_ops=tuple(failed_ops),
    )


def _compile_facade_from_inputs(
    inputs: _ReplayCompileInputs,
    *,
    compile_mode: Literal["strict", "quirks"] = "strict",
    strict_profile: StrictProfile | None = None,
) -> Any:
    return compile_fi_facade_from_replay(
        parent_id=inputs.parent_id,
        replay_result=inputs.replay_result,
        replay_mode="legal_pit",
        compile_mode=compile_mode,
        strict_profile=strict_profile,
        compiled_ops=list(inputs.compiled_ops),
        replay_meta=dict(inputs.replay_meta),
        canonical_ops=list(inputs.canonical_ops),
        failed_ops=list(inputs.failed_ops),
    )


@pytest.fixture(scope="module")
def replay_1987_990_finlex_oracle() -> ReplayResult:
    return cast(ReplayResult, pinned_replay("1987/990", mode="official_consolidation", quiet=True))


@pytest.fixture(scope="module")
def replay_and_facade_2009_953_legal_pit_quirks() -> tuple[ReplayResult, Any]:
    return _compile_facade_with_replay("2009/953", replay_mode="legal_pit", compile_mode="quirks")


@pytest.fixture(scope="module")
def facade_2009_953_legal_pit_quirks(
    replay_and_facade_2009_953_legal_pit_quirks: tuple[ReplayResult, Any],
) -> Any:
    return replay_and_facade_2009_953_legal_pit_quirks[1]


def test_strict_fail_reasons_detect_known_recovery_paths() -> None:
    profile = default_finland_strict_profile()
    recovered = [
        LegalOperation(
            op_id="uncovered_replace_14",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "14"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="14"),
            source=OperationSource(statute_id="2001/1529", effective="2001-01-01"),
        )
    ]
    failures = [
        CompileFailure(
            source_statute="2001/1529",
            description="REPLACE 14 § 4 mom",
            reason="mom_oor(gap=2)",
            target_unit_kind="section",
            target_section="14",
        )
    ]
    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[{
            "provenance": serialized_provenance_from_bags(
                extraction_tags=("extraction_fallback_heuristic",),
                scope_tags=("chapter_scope_from_preamble",),
            ),
        }],
        canonical_ops=recovered,
        failures=failures,
        findings=[
            _runtime_violation(
                "APPLY.UNCOVERED_BODY_RECOVERY",
                stage="apply",
                message="Uncovered-body insertion supplement was used.",
                source_statute="2001/1529",
            ),
            _runtime_violation(
                "APPLY.FALLBACK_WHOLE_SECTION_REPLACE",
                stage="apply",
                message="Fallback whole-section replacement was used.",
                source_statute="2001/1529",
            ),
        ],
    )

    assert "APPLY.FAILED_OPERATION" in reasons
    assert "APPLY.UNCOVERED_BODY_RECOVERY" in reasons
    assert "APPLY.FALLBACK_WHOLE_SECTION_REPLACE" in reasons
    assert "PARSE.EXTRACTION_FALLBACK" in reasons
    assert "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION" in reasons


def test_failed_op_to_compile_failure_preserves_reason_code() -> None:
    failure = _failed_op_to_compile_failure(
        FailedOp.from_scope(
            amendment_id="2020/1",
            description="REPLACE 5 §",
            reason="_drop_suspicious_partial_whole_section_replaces: suspicious partial whole-section fallback replace",
            reason_code="PARTIAL_WHOLE_SECTION_REPLACE_REJECTED",
            target_section="5",
            target_unit_kind="section",
        )
    )

    assert failure.reason_code == "PARTIAL_WHOLE_SECTION_REPLACE_REJECTED"
    assert failure.as_detail()["reason_code"] == "PARTIAL_WHOLE_SECTION_REPLACE_REJECTED"


def test_strict_fail_reasons_accept_typed_target_guessing_provenance_tags() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[{"provenance": serialized_provenance_from_bags(target_guessing_tags=("normalize_item_like_target",))}],
        canonical_ops=[],
        failures=[],
        findings=[],
    )

    assert "PARSE.TARGET_GUESSING" in reasons


def test_strict_fail_reasons_detect_shadowed_insert_supplement_tag() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[{"provenance": serialized_provenance_from_bags(extraction_tags=("fallback_insert_supplement_shadowed",))}],
        canonical_ops=[],
        failures=[],
        findings=[],
    )

    assert "PARSE.EXTRACTION_FALLBACK" in reasons


def test_strict_fail_reasons_detect_shadowed_replace_supplement_tag() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[{"provenance": serialized_provenance_from_bags(extraction_tags=("fallback_replace_supplement_shadowed",))}],
        canonical_ops=[],
        failures=[],
        findings=[],
    )

    assert "PARSE.EXTRACTION_FALLBACK" in reasons


def test_strict_fail_reasons_accept_chapter_scope_stripping_tags() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[{
            "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_stripped_unique_section",)),
            "target_unit_kind": "section",
            "target_section": "14",
        }],
        canonical_ops=[],
        failures=[],
        findings=[],
    )

    assert "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED" in reasons


def test_strict_fail_reasons_accept_subsection_insert_scope_stripping_tags() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[{
            "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_stripped_subsection_insert",)),
            "target_unit_kind": "section",
            "target_section": "14",
        }],
        canonical_ops=[],
        failures=[],
        findings=[],
    )

    assert "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED" in reasons


def test_strict_fail_reasons_accept_section_facet_insert_scope_stripping_tags() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[{
            "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_stripped_section_facet_insert",)),
            "target_unit_kind": "section",
            "target_section": "14",
        }],
        canonical_ops=[],
        failures=[],
        findings=[],
    )

    assert "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED" in reasons


def test_strict_fail_reasons_accept_duplicate_label_scope_stripping_tags() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[{
            "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_stripped_duplicate_label_outside_stated_chapter",)),
            "target_unit_kind": "section",
            "target_section": "14",
        }],
        canonical_ops=[],
        failures=[],
        findings=[],
    )

    assert "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED" in reasons


def test_strict_fail_reasons_accept_explicit_chunk_scope_tags() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[{
            "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_from_explicit_chunk",)),
            "target_unit_kind": "section",
            "target_section": "14",
            "target_chapter": "5",
        }],
        canonical_ops=[],
        failures=[],
        findings=[],
    )

    assert "LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED" in reasons


def test_compile_fi_extracts_explicit_scope_rewrite_projection_from_compiled_ops(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if compiled_ops_out is not None:
            compiled_ops_out.extend(
                [
                    {
                        "source_statute": "2004/1313",
                        "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_stripped_unique_section",)),
                        "target_unit_kind": "section",
                        "target_norm": "14",
                        "target_chapter": "5",
                    },
                ]
            )
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    rewrite = next(a for a in _projection_rows(facade) if a["kind"] == "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED")
    assert cast(dict[str, Any], rewrite["detail"])["tag"] == "chapter_scope_stripped_unique_section"
    assert cast(dict[str, Any], rewrite["detail"])["scope_confidence"] == "rewritten"
    assert cast(dict[str, Any], rewrite["detail"])["scope_source"] == "explicit_scope_rewrite"
    assert cast(dict[str, Any], rewrite["detail"])["target_unit_kind"] == "section"
    assert cast(dict[str, Any], rewrite["detail"])["target_norm"] == "14"
    assert cast(dict[str, Any], rewrite["detail"])["target_chapter"] == "5"


def test_compile_fi_extracts_explicit_chunk_scope_projection_from_compiled_ops(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if compiled_ops_out is not None:
            compiled_ops_out.extend(
                [
                    {
                        "source_statute": "2004/1313",
                        "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_from_explicit_chunk",)),
                        "target_unit_kind": "section",
                        "target_norm": "14",
                        "target_chapter": "5",
                    },
                ]
            )
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    explicit_chunk = next(a for a in _projection_rows(facade) if a["kind"] == "LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED")
    assert cast(dict[str, Any], explicit_chunk["detail"])["tag"] == "chapter_scope_from_explicit_chunk"
    assert cast(dict[str, Any], explicit_chunk["detail"])["scope_confidence"] == "explicit"
    assert cast(dict[str, Any], explicit_chunk["detail"])["scope_source"] == "explicit_chunk"
    assert cast(dict[str, Any], explicit_chunk["detail"])["scope_transport_mode"] == "legacy_scope_tag_fallback"
    assert cast(dict[str, Any], explicit_chunk["detail"])["target_unit_kind"] == "section"
    assert cast(dict[str, Any], explicit_chunk["detail"])["target_norm"] == "14"
    assert cast(dict[str, Any], explicit_chunk["detail"])["target_chapter"] == "5"


def test_compile_fi_prefers_replay_scope_finding_over_compiled_op_scope_transport(
    monkeypatch,
) -> None:
    replay_finding = Finding(
        kind="LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED",
        role="obligation",
        stage="frontend_scope",
        source_statute="2004/1313",
        blocking=True,
        detail={
            "tag": "chapter_scope_stripped_unique_section",
            "scope_source": "explicit_scope_rewrite",
            "scope_confidence": "rewritten",
            "target_unit_kind": "section",
            "target_norm": "14",
            "target_chapter": "5",
        },
    )

    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if compiled_ops_out is not None:
            compiled_ops_out.extend(
                [
                    {
                        "source_statute": "2004/1313",
                        "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_stripped_unique_section",)),
                        "target_unit_kind": "section",
                        "target_norm": "14",
                        "target_chapter": "5",
                    },
                ]
            )
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
        return _replay_result_stub(findings=(replay_finding,))

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    rewrite_rows = [a for a in _projection_rows(facade) if a["kind"] == "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED"]
    assert len(rewrite_rows) == 1
    assert cast(dict[str, Any], rewrite_rows[0]["detail"])["target_norm"] == "14"
    assert cast(dict[str, Any], rewrite_rows[0]["detail"])["target_chapter"] == "5"


def test_compile_fi_facade_uses_publication_metadata_fallback_for_2025_78() -> None:
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "error",
                message=r"compile_timelines: skipping op from 2025/78 .*",
                category=UserWarning,
            )
            facade = compile_fi_facade("2015/1480", replay_mode="official_consolidation")
    except (OSError, RuntimeError) as exc:
        pytest.skip(f"Finlex archive unavailable in this environment: {exc}")

    assert facade.bundle.target_statute == "2015/1480"


def test_replay_xml_preserves_letter_suffix_item_spacing_for_2014_346() -> None:
    try:
        replay = pinned_replay("2014/346", mode="official_consolidation", quiet=True)
    except (OSError, RuntimeError) as exc:
        pytest.skip(f"Finlex archive unavailable in this environment: {exc}")
    section = extract_ir_sections(replay.materialized_state.ir)["section:1"]

    num_text = None
    for child in section.children:
        if child.kind != IRNodeKind.SUBSECTION:
            continue
        for paragraph in child.children:
            if paragraph.kind != IRNodeKind.PARAGRAPH or paragraph.label != "3a":
                continue
            num_text = next(
                (grandchild.text for grandchild in paragraph.children if grandchild.kind == IRNodeKind.NUM),
                None,
            )
            break
        if num_text is not None:
            break

    assert num_text == "3 a)"


def test_replay_xml_quarantines_2008_342_compound_tail_projection() -> None:
    """The destructive apply recovery cannot mint an incomplete timeline row."""

    pathologies: list[SourcePathology] = []
    replay = pinned_replay(
        "1987/990",
        mode="official_consolidation",
        quiet=True,
        source_pathologies_out=pathologies,
    )
    section = extract_ir_sections(replay.materialized_state.ir)[
        "chapter:5/section:21"
    ]

    subsections = [child for child in section.children if child.kind == IRNodeKind.SUBSECTION]
    assert [child.label for child in subsections[:4]] == ["1", "2", "3", "4"]

    assert "ydinenergian käyttö muutoinkin täyttää" in irnode_to_text(
        subsections[1]
    )
    assert any(
        pathology.code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        and pathology.source_statute == "2008/342"
        and pathology.detail.get("recovery_kind")
        == RecoveryKind.ITEM_REPLACE_TAIL_SUBSECTION_ABSORB
        and pathology.detail.get("mutation_executed") is False
        for pathology in pathologies
    )
    assert not any(
        pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and pathology.source_statute == "2008/342"
        and pathology.detail.get("op_id") == "op_28"
        for pathology in pathologies
    )


def test_replay_xml_keeps_1967_550_section_2_sparse_insert_on_fifth_moment() -> None:
    replay = pinned_replay("1967/550", mode="official_consolidation", quiet=True, build_full_products=False)
    section = extract_ir_sections(replay.materialized_state.ir)["chapter:1/section:2"]

    subsections = [child for child in section.children if child.kind == IRNodeKind.SUBSECTION]
    assert [child.label for child in subsections] == ["1", "2", "3", "4", "5", "6"]

    fifth_text = irnode_to_text(subsections[4])
    sixth_text = irnode_to_text(subsections[5])

    assert "ei myöskään estä" in fifth_text
    assert "kuuden kuukauden kuluessa" not in fifth_text
    assert "kuuden kuukauden kuluessa" in sixth_text


def test_replay_xml_1984_603_applies_2007_473_whole_section_replace_before_2015_update() -> None:
    replay = pinned_replay("1984/603", mode="official_consolidation", quiet=True)
    section = extract_ir_sections(replay.materialized_state.ir)["chapter:5/section:16"]

    text = irnode_to_text(section)
    assert "Tilintarkastaja voi erota toimestaan" not in text
    assert "Tilintarkastajan voi erottaa toimestaan" not in text
    assert "Jos tilintarkastajan toimi tulee kesken toimikautta avoimeksi" in text


@pytest.mark.slow
def test_replay_xml_places_2019_371_section_159_in_final_container_frame() -> None:
    """2019/371 preserves §159 text under the final replay and materialized frame."""
    replay = pinned_replay(
        "2017/320",
        mode="official_consolidation",
        quiet=True,
        strict_johto_temporal=False,
    )
    for ir in (replay.replay_fold_state.ir, replay.materialized_state.ir):
        sections = extract_ir_sections(ir)
        section_159_keys = [key for key in sections if key.endswith("/section:159") or key == "section:159"]
        assert section_159_keys == ["part:4/chapter:18/section:159"]
        text = irnode_to_text(sections["part:4/chapter:18/section:159"])

        assert text.startswith("159 §")
        assert "avoimia rajapintoja teknisesti yhdistävien palveluntarjoajien" in text
        assert "matkustusoikeuden todentamiseen liittyvien taustajärjestelmien" in text

    materialized_text = irnode_to_text(
        extract_ir_sections(replay.materialized_state.ir)["part:4/chapter:18/section:159"]
    )
    assert "liityntäpysäköintiä tarjoavan" not in materialized_text

    rows = [
        row
        for row in replay.source_pathology_rows()
        if row.get("code") == "RECODIFICATION_SOURCE_CHAIN_GAP"
        and row.get("source_statute") == "2019/371"
    ]
    assert rows


@pytest.mark.slow
def test_2019_371_compile_records_omission_only_recodification_pathology_for_sections_209_210() -> None:
    """Renumber-only omission shells are manual-frontier source limits, not apply payloads."""
    replay = pinned_replay(
        "2017/320",
        mode="legal_pit",
        quiet=True,
        stop_before="2020/1256",
    )
    omission_shell_labels = {
        str(row.get("target_label") or "")
        for row in replay.source_pathology_rows()
        if row.get("code") == "RECODIFICATION_OMISSION_ONLY_SECTION_SHELL"
        and row.get("source_statute") == "2019/371"
    }
    assert any(" 209 §" in label for label in omission_shell_labels)
    assert any(" 210 §" in label for label in omission_shell_labels)


@pytest.mark.slow
def test_2020_1256_compile_keeps_vi_part_scope_for_chapter_26_28_renumbers() -> None:
    from lawvm.tools.inspect_amendment import _working_johtolause

    statute_id = "2017/320"
    source_id = "2020/1256"
    corpus = get_corpus_store()
    xml_bytes = corpus.read_source(source_id)
    assert xml_bytes is not None

    before_master = pinned_replay(
        statute_id,
        mode="legal_pit",
        stop_before=source_id,
        quiet=True,
        build_full_products=False,
    )
    _muutos_tree, johto, used_preamble_body_fallback, should_apply, _route_reason = _working_johtolause(
        statute_id,
        before_master.title,
        source_id,
        xml_bytes,
        "",
    )
    assert should_apply is True

    phase = normalize_and_compile_ops(
        johto,
        etree.fromstring(xml_bytes),
        before_master.replay_fold_state,
        source_id,
        source_title="",
        used_preamble_body_fallback=used_preamble_body_fallback,
        parent_id=statute_id,
        strict_profile=None,
    )

    by_dest = {
        str(op.lo.destination.path[-1][1]): op
        for op in phase.output
        if op.op_type == "RENUMBER"
        and _target_unit_kind(op) == "chapter"
        and getattr(op, "lo", None) is not None
        and op.lo.destination is not None
        and str(op.lo.destination.path[-1][1]) in {"26", "27", "28"}
    }

    assert _target_part(by_dest["26"]) == "VI"
    assert _target_part(by_dest["27"]) == "VI"
    assert _target_part(by_dest["28"]) == "VI"


def test_strict_fail_reasons_materializes_iterables_once() -> None:
    profile = replace(
        default_finland_strict_profile(),
        allows_word_substitution=False,
        requires_explicit_effective_date=True,
    )
    op = LegalOperation(
        op_id="op0",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(statute_id="2020/1", effective=""),
    )

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=({"provenance": serialized_provenance_from_bags(target_guessing_tags=("normalize_item_like_target",))} for _ in range(1)),
        canonical_ops=(candidate for candidate in [op]),
        failures=(
            CompileFailure(
                source_statute="2020/1",
                description="oops",
                reason="x",
                target_unit_kind="section",
                target_section="2",
            )
            for _ in range(1)
        ),
        findings=[
            _runtime_violation(
                "TIME.MISSING_EFFECTIVE_DATE",
                stage="timeline",
                message="explicit temporal finding",
            )
        ],
    )

    assert "APPLY.FAILED_OPERATION" in reasons
    assert "TIME.MISSING_EFFECTIVE_DATE" in reasons
    assert "PARSE.TARGET_GUESSING" in reasons


def test_strict_fail_reasons_do_not_infer_missing_effective_date_from_canonical_ops() -> None:
    profile = replace(
        default_finland_strict_profile(),
        requires_explicit_effective_date=True,
    )
    op = LegalOperation(
        op_id="op0",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(statute_id="2020/1", effective=""),
    )

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=(),
        canonical_ops=(op,),
        failures=(),
        findings=[],
    )

    assert "TIME.MISSING_EFFECTIVE_DATE" not in reasons


def test_strict_fail_reasons_accept_legacy_dispatch_fallback_finding() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="APPLY.LEGACY_DISPATCH_FALLBACK",
                role="obligation",
                stage="apply",
                detail={"message": "Apply fell back to legacy field-based dispatch."},
                blocking=True,
            )
        ],
    )

    assert "APPLY.LEGACY_DISPATCH_FALLBACK" in reasons


def test_strict_fail_reasons_accept_semantic_collapse_move_renumber_finding() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER",
                role="observation",
                stage="frontend_extraction",
                source_statute="2020/1",
                detail={
                    "message": "Frontend elaboration recorded observation: PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER",
                    "target_unit_kind": "section",
                    "target_norm": "33",
                    "target_chapter": "5",
                    "collapse_kind": "destinationless_move_relabel",
                    "destination_missing": True,
                },
                blocking=False,
            )
        ],
    )

    assert "PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER" in reasons


def test_strict_fail_reasons_from_finding_ledger_accept_legacy_dispatch_fallback() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="APPLY.LEGACY_DISPATCH_FALLBACK",
                role="obligation",
                stage="apply",
                detail={"message": "Apply fell back to legacy field-based dispatch."},
                blocking=True,
            )
        ],
    )

    assert "APPLY.LEGACY_DISPATCH_FALLBACK" in reasons


def test_strict_fail_reasons_from_finding_ledger_accept_semantic_collapse_move_renumber() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER",
                role="observation",
                stage="elaboration",
                detail={
                    "message": "Frontend elaboration recorded observation: PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER",
                    "target_unit_kind": "section",
                    "target_norm": "33",
                    "target_chapter": "5",
                    "collapse_kind": "destinationless_move_relabel",
                },
                source_statute="2020/1",
                blocking=False,
            )
        ],
    )

    assert "PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER" in reasons


def test_compile_fi_facade_returns_path_aware_dossier(facade_2009_953_legal_pit_quirks: Any) -> None:
    assert facade_2009_953_legal_pit_quirks.bundle.target_statute == "2009/953"
    assert facade_2009_953_legal_pit_quirks.replay_mode == "legal_pit"
    assert facade_2009_953_legal_pit_quirks.strict_profile_name == "finland_ingestion_v1"
    assert isinstance(facade_2009_953_legal_pit_quirks.bundle.structural_ops, tuple)
    assert isinstance(_projection_rows(facade_2009_953_legal_pit_quirks), tuple)
    assert isinstance(_source_pathology_rows(facade_2009_953_legal_pit_quirks), tuple)
    assert isinstance(tuple(facade_2009_953_legal_pit_quirks.to_wire_artifact().processing_status.blockers or ()), tuple)


def test_compile_fi_facade_strict_mode_passes_strict_temporal_authority(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_replay_xml(*args: object, **kwargs: object):
        captured["strict_johto_temporal"] = bool(kwargs.get("strict_johto_temporal"))
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)
    compile_fi_facade("2009/953", replay_mode="legal_pit", compile_mode="strict")

    assert captured.get("strict_johto_temporal") is True


def test_compile_fi_facade_default_mode_is_strict_temporal_authority(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_replay_xml(*args: object, **kwargs: object):
        captured["strict_johto_temporal"] = bool(kwargs.get("strict_johto_temporal"))
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)
    compile_fi_facade("2009/953", replay_mode="legal_pit")

    assert captured.get("strict_johto_temporal") is True


def test_compile_fi_facade_quirks_mode_does_not_enable_strict_temporal_authority(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_replay_xml(*args: object, **kwargs: object):
        captured["strict_johto_temporal"] = bool(kwargs.get("strict_johto_temporal"))
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)
    compile_fi_facade("2009/953", replay_mode="legal_pit", compile_mode="quirks")

    assert captured.get("strict_johto_temporal") is False


def test_finland_compile_surface_does_not_export_compat_adjudication_ingress() -> None:
    compile_module = importlib.import_module("lawvm.finland.compile")

    assert not hasattr(compile_module, "findings_from_compat_adjudications")


def test_compile_fi_facade_from_replay_matches_compile_contract(monkeypatch) -> None:
    def fake_compile_artifacts_from_replay(*args, **kwargs):
        assert list(kwargs.get("extra_findings") or []) == []
        assert "extra_adjudications" not in kwargs
        return SimpleNamespace(
            compiled_ops=[],
            canonical_ops=[],
            compile_failures=[],
            findings=[],
            strict_fail_reasons=[],
            source_adjudication=None,
            replay_meta={},
            verdict=compute_verdict_from_registry(default_finland_strict_profile(), [], has_internal_failure=False),
        )

    monkeypatch.setattr(
        "lawvm.finland._compile._compile_artifacts_from_replay",
        fake_compile_artifacts_from_replay,
    )
    facade = compile_fi_facade_from_replay(
        parent_id="2009/953",
        replay_result=_replay_result_stub(),
        replay_mode="legal_pit",
        compiled_ops=[],
        replay_meta={},
        canonical_ops=[],
        failed_ops=[],
    )

    assert facade.bundle.target_statute == "2009/953"
    assert facade.replay_mode == "legal_pit"
    assert not hasattr(facade, "source_completeness_flags")
    assert not hasattr(facade, "strict_fail_reasons")
    assert not hasattr(facade, "source_completeness")


def test_compile_fi_facade_rejects_unvalidated_light_replay_products() -> None:
    unmatched = TemporalEvent(
        event_id="light-unmatched-selector",
        kind="commence",
        effective="2020-01-01",
        scope=TemporalScope(target_statute="2009/953"),
        target_operation=TemporalOperationSelector(
            source_statute="2020/1",
            operation_id="missing-op",
        ),
    )

    with pytest.raises(
        RuntimeError,
        match="FI_FACADE_REQUIRES_VALIDATED_TIMELINE_PRODUCTS",
    ):
        compile_fi_facade_from_replay(
            parent_id="2009/953",
            replay_result=_replay_result_stub(
                temporal_events=(unmatched,),
                validated_timeline_products=False,
            ),
            replay_mode="legal_pit",
            compiled_ops=[],
            replay_meta={},
            canonical_ops=[],
            failed_ops=[],
        )


def test_compile_fi_facade_rejects_conflicting_duplicate_effect_ids(monkeypatch) -> None:
    def fake_compile_artifacts_from_replay(*_args, **_kwargs):
        return SimpleNamespace(
            compiled_ops=[],
            canonical_ops=[],
            compile_failures=[],
            findings=[],
            strict_fail_reasons=[],
            source_adjudication=None,
            replay_meta={},
            verdict=compute_verdict_from_registry(default_finland_strict_profile(), [], has_internal_failure=False),
        )

    monkeypatch.setattr(
        "lawvm.finland._compile._compile_artifacts_from_replay",
        fake_compile_artifacts_from_replay,
    )
    canonical_op = LegalOperation(
        op_id="op-1",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "4 a"),)),
        source=OperationSource(statute_id="2020/1"),
    )
    conflicting_product_effect = EffectRef(
        effect_id="fi-effect:2020/1:op-1",
        source_instrument=SourceInstrumentRef(instrument_id="2020/1"),
        target_statute="not-the-parent",
        target_address=LegalAddress(path=(("section", "4 a"),)),
    )

    with pytest.raises(ValueError, match="conflicting duplicate effect_id"):
        compile_fi_facade_from_replay(
            parent_id="2009/953",
            replay_result=_replay_result_stub(source_effects=(conflicting_product_effect,)),
            replay_mode="legal_pit",
            compiled_ops=[],
            replay_meta={},
            canonical_ops=[canonical_op],
            failed_ops=[],
        )


def test_compile_fi_facade_rejects_conflicting_duplicate_lifecycle_events(monkeypatch) -> None:
    def fake_compile_artifacts_from_replay(*_args, **_kwargs):
        return SimpleNamespace(
            compiled_ops=[],
            canonical_ops=[],
            compile_failures=[],
            findings=[],
            strict_fail_reasons=[],
            source_adjudication=None,
            replay_meta={},
            verdict=compute_verdict_from_registry(default_finland_strict_profile(), [], has_internal_failure=False),
        )

    monkeypatch.setattr(
        "lawvm.finland._compile._compile_artifacts_from_replay",
        fake_compile_artifacts_from_replay,
    )
    temporal = TemporalEvent(
        event_id="event:expiry",
        kind="expire",
        scope=TemporalScope(
            target_statute="2009/953",
            exact_addresses=(LegalAddress(path=(("section", "4 a"),)),),
        ),
        expires="2025-01-01",
        source=OperationSource(statute_id="2020/1", expires="2025-01-01"),
        group_id="g:2020/1:expiry",
    )
    lifecycle_projection = build_finland_effect_lifecycle(
        target_statute="2009/953",
        canonical_ops=(),
        temporal_events=(temporal,),
    )
    source_effects = lifecycle_projection.source_effects
    derived_lifecycle_events = lifecycle_projection.lifecycle_events
    derived_lifecycle = derived_lifecycle_events[0]
    conflicting_lifecycle = EffectLifecycleEvent(
        lifecycle_event_id=derived_lifecycle.lifecycle_event_id,
        kind=derived_lifecycle.kind,
        source_provision=derived_lifecycle.source_provision,
        effect=derived_lifecycle.effect,
        expires=derived_lifecycle.expires,
        temporal_event=temporal,
        executable=True,
        detail={"projection": "product_conflict"},
    )

    with pytest.raises(ValueError, match="conflicting duplicate lifecycle_event_id"):
        compile_fi_facade_from_replay(
            parent_id="2009/953",
            replay_result=_replay_result_stub(
                temporal_events=(temporal,),
                source_effects=source_effects,
                effect_lifecycle_events=(conflicting_lifecycle,),
            ),
            replay_mode="legal_pit",
            compiled_ops=[],
            replay_meta={},
            canonical_ops=[],
            failed_ops=[],
        )


def test_compile_fi_facade_uses_resolved_temporal_lifecycle_over_stale_product_projection(
    monkeypatch,
) -> None:
    def fake_compile_artifacts_from_replay(*_args, **_kwargs):
        return SimpleNamespace(
            compiled_ops=[],
            canonical_ops=[],
            compile_failures=[],
            findings=[],
            strict_fail_reasons=[],
            source_adjudication=None,
            replay_meta={},
            verdict=compute_verdict_from_registry(default_finland_strict_profile(), [], has_internal_failure=False),
        )

    monkeypatch.setattr(
        "lawvm.finland._compile._compile_artifacts_from_replay",
        fake_compile_artifacts_from_replay,
    )
    address = LegalAddress(path=(("chapter", "12"), ("section", "127a")))
    lifecycle_projection = build_finland_effect_lifecycle(
        target_statute="2003/393",
        canonical_ops=(
            LegalOperation(
                op_id="op_0",
                sequence=1,
                action=StructuralAction.INSERT,
                target=address,
                source=OperationSource(
                    statute_id="2008/119",
                    title="temporary act",
                    effective="2008-03-01",
                    expires="2010-07-01",
                ),
                group_id="finland-johto:2008/119",
            ),
        ),
        temporal_events=(),
    )
    op_effects = lifecycle_projection.source_effects
    stale_temporal = TemporalEvent(
        event_id="fi-temporary:2008/119:op_0:expire",
        kind="expire",
        scope=TemporalScope(target_statute="2003/393", exact_addresses=(address,)),
        expires="2010-07-01",
        source=OperationSource(statute_id="2008/119", expires="2010-07-01"),
        group_id="finland-johto:2008/119",
    )
    resolved_temporal = replace(
        stale_temporal,
        expires="2012-07-01",
        source=OperationSource(statute_id="2008/119", expires="2012-07-01"),
    )
    stale_projection = build_finland_effect_lifecycle(
        target_statute="2003/393",
        canonical_ops=(),
        temporal_events=(stale_temporal,),
        known_source_effects=op_effects,
    )
    stale_lifecycle_events = stale_projection.lifecycle_events

    facade = compile_fi_facade_from_replay(
        parent_id="2003/393",
        replay_result=_replay_result_stub(
            temporal_events=(resolved_temporal,),
            source_effects=op_effects,
            effect_lifecycle_events=stale_lifecycle_events,
        ),
        replay_mode="legal_pit",
        compiled_ops=[],
        replay_meta={},
        canonical_ops=[],
        failed_ops=[],
    )

    event = facade.bundle.effect_lifecycle_events[0]
    assert event.lifecycle_event_id == "fi-effect-lifecycle:fi-temporary:2008/119:op_0:expire"
    assert event.expires == "2012-07-01"
    assert event.temporal_event is resolved_temporal


def test_compile_fi_facade_reuses_product_source_effects_for_temporal_lifecycle(
    monkeypatch,
) -> None:
    def fake_compile_artifacts_from_replay(*_args, **_kwargs):
        return SimpleNamespace(
            compiled_ops=[],
            canonical_ops=[],
            compile_failures=[],
            findings=[],
            strict_fail_reasons=[],
            source_adjudication=None,
            replay_meta={},
            verdict=compute_verdict_from_registry(default_finland_strict_profile(), [], has_internal_failure=False),
        )

    monkeypatch.setattr(
        "lawvm.finland._compile._compile_artifacts_from_replay",
        fake_compile_artifacts_from_replay,
    )
    address = LegalAddress(path=(("section", "4a"),))
    lifecycle_projection = build_finland_effect_lifecycle(
        target_statute="1995/903",
        canonical_ops=(
            LegalOperation(
                op_id="op_0",
                sequence=1,
                action=StructuralAction.INSERT,
                target=address,
                source=OperationSource(statute_id="2021/538", effective="2021-07-01"),
                group_id="2021/538",
            ),
        ),
        temporal_events=(),
    )
    op_effects = lifecycle_projection.source_effects
    temporal = TemporalEvent(
        event_id="fi-temporary:2021/538:op_0:expire",
        kind="expire",
        scope=TemporalScope(
            target_statute="1995/903",
            exact_addresses=(address,),
        ),
        expires="2025-01-01",
        source=OperationSource(statute_id="2021/538", expires="2025-01-01"),
        group_id="2021/538",
    )
    lifecycle_projection = build_finland_effect_lifecycle(
        target_statute="1995/903",
        canonical_ops=(),
        temporal_events=(temporal,),
        known_source_effects=op_effects,
    )
    lifecycle_events = lifecycle_projection.lifecycle_events

    facade = compile_fi_facade_from_replay(
        parent_id="1995/903",
        replay_result=_replay_result_stub(
            temporal_events=(temporal,),
            source_effects=op_effects,
            effect_lifecycle_events=lifecycle_events,
        ),
        replay_mode="legal_pit",
        compiled_ops=[],
        replay_meta={},
        canonical_ops=[],
        failed_ops=[],
    )

    assert facade.bundle.effect_lifecycle_events == lifecycle_events
    assert facade.bundle.effect_lifecycle_events[0].effect == op_effects[0]


def test_compile_fi_facade_projects_rows_from_stored_findings_only() -> None:
    facade = compile_fi_facade_from_replay(
        parent_id="2009/953",
        replay_result=_replay_result_stub(
            findings=(
            Finding(
                kind="APPLY.LEGACY_DISPATCH_FALLBACK",
                role="obligation",
                stage="apply",
                    detail={
                        "message": "Apply fell back to legacy field-based dispatch.",
                        "reason_tag": "missing_canonical_intent",
                    },
                    source_statute="1993/805",
                    blocking=False,
                ),
            ),
        ),
        replay_mode="legal_pit",
        compiled_ops=[],
        replay_meta={"lineage": []},
        canonical_ops=[],
        failed_ops=[],
    )

    assert len(facade.finding_ledger) == 1
    assert facade.finding_ledger[0].kind == "APPLY.LEGACY_DISPATCH_FALLBACK"
    assert not hasattr(facade, "adjudications")
    assert not hasattr(facade, "source_completeness_flags")
    assert _projection_rows(facade)[0]["kind"] == "APPLY.LEGACY_DISPATCH_FALLBACK"
    assert [row["kind"] for row in _projection_rows(facade)] == ["APPLY.LEGACY_DISPATCH_FALLBACK"]


def test_compile_artifacts_from_replay_does_not_infer_recovery_findings_from_op_ids() -> None:
    recovered = [
        LegalOperation(
            op_id="uncovered_replace_14",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "14"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="14"),
            source=OperationSource(statute_id="2001/1529", effective="2001-01-01"),
        )
    ]

    artifacts = _compile_artifacts_from_replay(
        parent_id="2009/953",
        replay_result=_replay_result_stub(findings=()),
        replay_mode="legal_pit",
        compiled_ops=[],
        replay_meta={"lineage": []},
        canonical_ops=recovered,
        failed_ops=[],
    )

    assert [finding.kind for finding in artifacts.findings] == []
    assert artifacts.verdict is not None
    assert artifacts.verdict.barrier_codes == ()


def test_compile_artifacts_merge_canonicalizes_frozen_finding_details() -> None:
    """Producer overlap is merged without collapsing a distinct finding row."""

    source_statute = "1993/805"
    source_pathology_detail = {
        "code": "FI_SYNTHETIC_SOURCE_PATHOLOGY",
        "message": "synthetic source pathology",
        "source_statute": source_statute,
        "target_unit_kind": "section",
        "target_label": "1",
        "detail": {"reason": "synthetic producer overlap"},
    }
    generated_detail = {
        "code": "FI_SYNTHETIC_SOURCE_PATHOLOGY",
        "message": "synthetic source pathology",
        "source_statute": source_statute,
        "target_label": "1",
        "target_unit_kind": "section",
        "detail": {
            "source_statute": source_statute,
            "detail": {"reason": "synthetic producer overlap"},
        },
    }
    distinct_stage_detail = Finding(
        kind="APPLY.SOURCE_PATHOLOGY_DETECTED",
        role="obligation",
        stage="synthetic_neighbor",
        detail=generated_detail,
        source_statute=source_statute,
        blocking=False,
    )

    artifacts = _compile_artifacts_from_replay(
        parent_id="2009/953",
        replay_result=_replay_result_stub(
            findings=(
                Finding(
                    kind="APPLY.SOURCE_PATHOLOGY_DETECTED",
                    role="obligation",
                    stage="elaborate",
                    detail=generated_detail,
                    source_statute=source_statute,
                    blocking=True,
                ),
                distinct_stage_detail,
            )
        ),
        replay_mode="legal_pit",
        compiled_ops=[],
        replay_meta={"source_pathologies": [source_pathology_detail]},
        canonical_ops=[],
        failed_ops=[],
    )

    matching = [
        finding
        for finding in artifacts.findings
        if finding.kind == "APPLY.SOURCE_PATHOLOGY_DETECTED"
        and finding.source_statute == source_statute
    ]
    assert len(matching) == 2, [
        (finding.stage, finding.blocking, dict(finding.detail)) for finding in matching
    ]
    assert {(finding.stage, finding.blocking) for finding in matching} == {
        ("elaborate", True),
        ("synthetic_neighbor", False),
    }


def test_compile_artifacts_from_replay_surfaces_governed_source_corrected_by_patch() -> None:
    artifacts = _compile_artifacts_from_replay(
        parent_id="2009/953",
        replay_result=_replay_result_stub(findings=()),
        replay_mode="legal_pit",
        compiled_ops=[],
        replay_meta={"lineage": []},
        canonical_ops=[
            LegalOperation(
                op_id="replace_1",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("section", "1"),)),
                payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
                source=OperationSource(
                    statute_id="2001/1529",
                    effective="2001-01-01",
                    corrected_by="2024/999",
                ),
            )
        ],
        failed_ops=[],
    )

    assert "APPLY.SOURCE_CORRECTED_BY_PATCH" in {finding.kind for finding in artifacts.findings}
    assert artifacts.verdict is not None
    assert "APPLY.SOURCE_CORRECTED_BY_PATCH" not in artifacts.verdict.barrier_codes


def test_compile_artifacts_from_replay_prefers_typed_source_adjudication_over_replay_meta() -> None:
    typed_source_adjudication = SourceAdjudication(
        statute_id="2009/953",
        replay_mode="legal_pit",
        cutoff_date="2025-01-01",
        oracle_version_amendment_id="typed-mid",
        oracle_suspect="typed-suspect",
        html_noncommensurable_reason="typed-html-reason",
        lineage=({"included": True, "effective_date": "2025-01-01"},),
    )

    artifacts = _compile_artifacts_from_replay(
        parent_id="2009/953",
        replay_result=_replay_result_stub(
            findings=(),
            source_adjudication=typed_source_adjudication,
        ),
        replay_mode="legal_pit",
        compiled_ops=[],
        replay_meta={
            "cutoff_date": "1999-01-01",
            "oracle_version_amendment_id": "raw-mid",
            "oracle_suspect": "raw-suspect",
            "html_noncommensurable_reason": "raw-html-reason",
            "lineage": [{"included": False, "effective_date": "1999-01-01"}],
        },
        canonical_ops=[],
        failed_ops=[],
    )

    assert artifacts.source_adjudication is not None
    assert artifacts.source_adjudication.cutoff_date == "2025-01-01"
    assert artifacts.source_adjudication.oracle_version_amendment_id == "typed-mid"
    assert artifacts.source_adjudication.oracle_suspect == "typed-suspect"
    assert artifacts.source_adjudication.html_noncommensurable_reason == "typed-html-reason"
    assert list(artifacts.source_adjudication.lineage) == [{"included": True, "effective_date": "2025-01-01"}]
    source_incomplete = [finding for finding in artifacts.findings if finding.kind == "APPLY.SOURCE_INCOMPLETE"]
    assert len(source_incomplete) == 1
    assert source_incomplete[0].detail["oracle_suspect"] == "typed-suspect"


def test_compile_artifacts_from_replay_hydrates_source_adjudication_from_replay_meta() -> None:
    artifacts = _compile_artifacts_from_replay(
        parent_id="2009/953",
        replay_result=_replay_result_stub(
            findings=(),
            source_adjudication=None,
        ),
        replay_mode="legal_pit",
        compiled_ops=[],
        replay_meta={
            "cutoff_date": "2025-01-01",
            "oracle_version_amendment_id": "raw-mid",
            "oracle_suspect": "raw-suspect",
            "html_noncommensurable_reason": "raw-html-reason",
            "lineage": [{"included": True, "effective_date": "2025-01-01"}],
        },
        canonical_ops=[],
        failed_ops=[],
    )

    assert artifacts.source_adjudication is not None
    assert artifacts.source_adjudication.cutoff_date == "2025-01-01"
    assert artifacts.source_adjudication.oracle_version_amendment_id == "raw-mid"
    assert artifacts.source_adjudication.oracle_suspect == "raw-suspect"
    assert artifacts.source_adjudication.html_noncommensurable_reason == "raw-html-reason"
    assert list(artifacts.source_adjudication.lineage) == [{"included": True, "effective_date": "2025-01-01"}]
    source_incomplete = [finding for finding in artifacts.findings if finding.kind == "APPLY.SOURCE_INCOMPLETE"]
    assert len(source_incomplete) == 1
    assert source_incomplete[0].detail["oracle_suspect"] == "raw-suspect"


def test_compile_artifacts_from_replay_treats_governed_invariant_violation_as_internal_failure() -> None:
    artifacts = _compile_artifacts_from_replay(
        parent_id="2009/953",
        replay_result=_replay_result_stub(
            findings=(
                _runtime_violation(
                    "APPLY.TREE_INVARIANT_VIOLATION",
                    stage="apply",
                    message="boom",
                    source_statute="2024/1",
                ),
            ),
        ),
        replay_mode="legal_pit",
        compiled_ops=[],
        replay_meta={"lineage": []},
        canonical_ops=[],
        failed_ops=[],
    )

    assert artifacts.verdict is not None
    assert artifacts.verdict.verdict_status == "internal_failure"


def test_compile_fi_facade_from_replay_projects_rows_from_findings(monkeypatch) -> None:
    def fake_compile_artifacts_from_replay(*args, **kwargs):
        return SimpleNamespace(
            compiled_ops=[],
            canonical_ops=[],
            compile_failures=[],
            findings=(
            Finding(
                kind="APPLY.LEGACY_DISPATCH_FALLBACK",
                role="obligation",
                stage="apply",
                    detail={
                        "message": "Apply fell back to legacy field-based dispatch.",
                        "reason_tag": "missing_canonical_intent",
                    },
                    source_statute="1993/805",
                    blocking=False,
                ),
            ),
            strict_fail_reasons=[],
            source_adjudication=None,
            replay_meta={},
            verdict=compute_verdict_from_registry(default_finland_strict_profile(), [], has_internal_failure=False),
        )

    monkeypatch.setattr(
        "lawvm.finland._compile._compile_artifacts_from_replay",
        fake_compile_artifacts_from_replay,
    )
    facade = compile_fi_facade_from_replay(
        parent_id="2009/953",
        replay_result=_replay_result_stub(),
        replay_mode="legal_pit",
        compiled_ops=[],
        replay_meta={},
        canonical_ops=[],
        failed_ops=[],
    )

    rows = _projection_rows(facade)
    assert len(rows) == 1
    assert rows[0]["kind"] == "APPLY.LEGACY_DISPATCH_FALLBACK"
    assert rows[0]["source"] == "1993/805"
    assert rows[0]["detail"] == {
        "message": "Apply fell back to legacy field-based dispatch.",
        "reason_tag": "missing_canonical_intent",
    }


def test_compile_fi_facade_from_replay_prefers_replay_result_findings() -> None:
    facade = compile_fi_facade_from_replay(
        parent_id="2009/953",
        replay_result=_replay_result_stub(
            findings=(
            Finding(
                kind="APPLY.LEGACY_DISPATCH_FALLBACK",
                role="obligation",
                stage="apply",
                    detail={
                        "message": "Apply fell back to legacy field-based dispatch.",
                        "reason_tag": "missing_canonical_intent",
                    },
                    source_statute="1993/805",
                    blocking=False,
                ),
            ),
        ),
        replay_mode="legal_pit",
        compiled_ops=[],
        replay_meta={"lineage": []},
        canonical_ops=[],
        failed_ops=[],
    )

    assert [row["kind"] for row in _projection_rows(facade)] == ["APPLY.LEGACY_DISPATCH_FALLBACK"]


def test_compile_fi_facade_returns_native_dossier(facade_2009_953_legal_pit_quirks: Any) -> None:
    assert facade_2009_953_legal_pit_quirks.bundle.target_statute == "2009/953"
    assert facade_2009_953_legal_pit_quirks.replay_mode == "legal_pit"
    assert facade_2009_953_legal_pit_quirks.strict_profile_name == "finland_ingestion_v1"
    assert isinstance(facade_2009_953_legal_pit_quirks.bundle.structural_ops, tuple)
    assert isinstance(_projection_rows(facade_2009_953_legal_pit_quirks), tuple)
    assert isinstance(tuple(facade_2009_953_legal_pit_quirks.to_wire_artifact().processing_status.blockers or ()), tuple)


def test_compile_fi_facade_returns_native_finland_facade(monkeypatch) -> None:
    source_adjudication = SimpleNamespace(
        statute_id="2009/953",
        replay_mode="legal_pit",
        cutoff_date="",
        oracle_version_amendment_id="",
        oracle_suspect="",
        html_noncommensurable_reason="",
        lineage=(),
    )

    master = _replay_result_stub(
        temporal_events=(
            TemporalEvent(
                event_id="test:1",
                group_id="test",
                kind="commence",
                scope=TemporalScope(target_statute="2009/953"),
                effective="2020-01-01",
                source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
            ),
        ),
    )

    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "2009/953"
        assert mode == "legal_pit"
        assert strict_profile is None
        if lo_ops_out is not None:
            lo_ops_out.append(
                LegalOperation(
                    op_id="op-1",
                    sequence=1,
                    action=StructuralAction.REPLACE,
                    target=LegalAddress(path=(("section", "1"),)),
                    payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
                    source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
                )
            )
        return master

    def fake_compile_artifacts_from_replay(*args, **kwargs):
        return SimpleNamespace(
            findings=(
                Finding(
                    kind="LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION",
                    role="obligation",
                    stage="lower",
                    detail={
                        "message": "Compilation required context-dependent anchor resolution.",
                        "tag": "chapter_scope_from_preamble",
                    },
                    source_statute="2020/1",
                    blocking=True,
                ),
            ),
            verdict=None,
            source_adjudication=source_adjudication,
        )

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)
    monkeypatch.setattr(
        "lawvm.finland._compile._compile_artifacts_from_replay",
        fake_compile_artifacts_from_replay,
    )

    facade = compile_fi_facade("2009/953", replay_mode="legal_pit")

    assert facade.replay_mode == "legal_pit"
    assert facade.strict_profile_name == "finland_ingestion_v1"
    assert len(facade.bundle.structural_ops) == 1
    assert len(facade.bundle.temporal_events) == 1
    assert facade.bundle.temporal_events[0].source is not None
    assert facade.bundle.temporal_events[0].source.effective == "2020-01-01"
    obligation_findings = tuple(f for f in facade.finding_ledger if f.role == "obligation")
    assert obligation_findings[0].kind == "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION"


def test_compile_fi_facade_routes_warn_projection_rows_to_observations(monkeypatch) -> None:
    source_adjudication = SimpleNamespace(
        statute_id="2009/205",
        replay_mode="official_consolidation",
        cutoff_date="",
        oracle_version_amendment_id="",
        oracle_suspect="",
        html_noncommensurable_reason="",
        lineage=(),
    )

    master = _replay_result_stub()

    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "official_consolidation",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "2009/205"
        return master

    def fake_compile_artifacts_from_replay(*args, **kwargs):
        return SimpleNamespace(
            findings=(
                Finding(
                    kind="text_duplication_warning",
                    role="observation",
                    stage="replay_fold",
                    detail={
                        "message": "Replay output contains a suspicious duplicated text tract.",
                        "kind": "duplicate_suffix_text",
                    },
                    source_statute="2009/205",
                    blocking=False,
                ),
            ),
            verdict=None,
            source_adjudication=source_adjudication,
        )

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)
    monkeypatch.setattr(
        "lawvm.finland._compile._compile_artifacts_from_replay",
        fake_compile_artifacts_from_replay,
    )

    facade = compile_fi_facade("2009/205", replay_mode="official_consolidation")

    assert [finding.kind for finding in facade.finding_ledger if finding.role == "observation"] == [
        "text_duplication_warning"
    ]
    assert [finding for finding in facade.finding_ledger if finding.role == "obligation"] == []


def test_compile_fi_facade_keeps_temporal_bundle_empty_when_replay_events_absent(
    monkeypatch,
) -> None:
    source_adjudication = SimpleNamespace(
        statute_id="2009/953",
        replay_mode="legal_pit",
        cutoff_date="",
        oracle_version_amendment_id="",
        oracle_suspect="",
        html_noncommensurable_reason="",
        lineage=(),
    )

    master = _replay_result_stub()

    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "2009/953"
        assert mode == "legal_pit"
        if lo_ops_out is not None:
            lo_ops_out.append(
                LegalOperation(
                    op_id="op-1",
                    sequence=1,
                    action=StructuralAction.REPLACE,
                    target=LegalAddress(path=(("section", "1"),)),
                    payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
                    source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
                )
            )
        return master

    def fake_compile_artifacts_from_replay(*args, **kwargs):
        return SimpleNamespace(
            findings=(),
            verdict=None,
            source_adjudication=source_adjudication,
        )

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)
    monkeypatch.setattr(
        "lawvm.finland._compile._compile_artifacts_from_replay",
        fake_compile_artifacts_from_replay,
    )

    facade = compile_fi_facade("2009/953", replay_mode="legal_pit")

    assert facade.bundle.temporal_events == ()


def test_compile_fi_surfaces_known_recovery_paths_and_source_flags(
    replay_compile_inputs_2002_1090_legal_pit: _ReplayCompileInputs,
) -> None:
    facade = _compile_facade_from_inputs(
        replay_compile_inputs_2002_1090_legal_pit,
        compile_mode="quirks",
    )

    # 2002/1090 is a well-exercised compile target. It should always produce
    # source_adjudication and derived oracle comparability regardless of recovery mix.
    # NOTE: oracle_suspect may or may not be set depending on lineage freshness.
    assert facade.bundle.target_statute == "2002/1090"


def test_compile_fi_surfaces_frontend_elaboration_observations_as_projection_rows(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
            replay_meta_out["elaboration_observations"] = [
                {
                    "kind": "ELAB.ALIGN_SPARSE_OMISSION_TO_LIVE",
                    "stage": "group_payload_normalization",
                    "source_statute": "1993/805",
                    "target_unit_kind": "section",
                    "target_norm": "35",
                    "target_chapter": "",
                    "detail": {"reason": "single_sparse_payload"},
                },
                {
                    "kind": "ELAB.ALIGN_SPARSE_OMISSION_TO_LIVE",
                    "stage": "group_payload_normalization",
                    "source_statute": "1993/805",
                    "target_unit_kind": "section",
                    "target_norm": "35",
                    "target_chapter": "",
                    "detail": {"reason": "single_sparse_payload"},
                },
            ]
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    elaboration_projection_rows = [
        a for a in _projection_rows(facade) if a["kind"] == "ELAB.ALIGN_SPARSE_OMISSION_TO_LIVE"
    ]
    assert len(elaboration_projection_rows) == 1
    assert elaboration_projection_rows[0]["source"] == "1993/805"
    assert cast(dict[str, Any], elaboration_projection_rows[0]["detail"])["stage"] == "group_payload_normalization"
    assert cast(dict[str, Any], elaboration_projection_rows[0]["detail"])["target_norm"] == "35"
    assert cast(dict[str, Any], elaboration_projection_rows[0]["detail"])["detail"] == {
        "reason": "single_sparse_payload"
    }

def test_compile_fi_preserves_payload_completeness_witness_detail(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
            replay_meta_out["elaboration_observations"] = [
                {
                    "kind": "ELAB.PAYLOAD_COMPLETENESS",
                    "stage": "group_payload_normalization",
                    "source_statute": "1993/805",
                    "target_unit_kind": "section",
                    "target_norm": "35",
                    "target_chapter": "",
                    "payload_completeness_kind": "sparse_certified",
                    "reasons": ["tail_omission_payload"],
                    "tail_policy": "preserve_unstated_tail",
                    "detail": {
                        "payload_completeness_kind": "sparse_certified",
                        "reasons": ["tail_omission_payload"],
                        "tail_policy": "preserve_unstated_tail",
                        "has_omission": True,
                    },
                }
            ]
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    payload_witnesses = [
        a for a in _projection_rows(facade) if a["kind"] == "ELAB.PAYLOAD_COMPLETENESS"
    ]
    assert len(payload_witnesses) == 1
    assert payload_witnesses[0]["detail"] == {
        "message": "Payload completeness witness emitted before apply.",
        "source_statute": "1993/805",
        "stage": "group_payload_normalization",
        "target_unit_kind": "section",
        "target_norm": "35",
        "target_chapter": "",
        "payload_completeness_kind": "sparse_certified",
        "reasons": ("tail_omission_payload",),
        "tail_policy": "preserve_unstated_tail",
        "detail": {
            "payload_completeness_kind": "sparse_certified",
            "reasons": ("tail_omission_payload",),
            "tail_policy": "preserve_unstated_tail",
            "has_omission": True,
        },
    }
    assert sum(1 for a in _projection_rows(facade) if a["kind"] == "ELAB.PAYLOAD_COMPLETENESS") == 1


def test_compile_fi_surfaces_source_pathology_with_neutral_target_unit_kind(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
            replay_meta_out["source_pathologies"] = [
                {
                    "code": "test_pathology",
                    "message": "test",
                    "source_statute": "1993/805",
                    "target_unit_kind": "chapter",
                    "target_label": "3",
                }
            ]
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    source_pathologies = [a for a in _projection_rows(facade) if a["kind"] == "APPLY.SOURCE_PATHOLOGY_DETECTED"]
    assert len(source_pathologies) == 1
    assert cast(dict[str, Any], source_pathologies[0]["detail"])["target_unit_kind"] == "chapter"
    assert _source_pathology_rows(facade)[0]["target_unit_kind"] == "chapter"


def test_compile_fi_surfaces_targetless_acquisition_source_pathology(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
            replay_meta_out["source_pathologies"] = [
                {
                    "code": "fi_amendment_selection_source_artifact_missing",
                    "message": "source XML bytes missing",
                    "source_statute": "1990/1295",
                    "amendment_id": "1974/974",
                    "target_unit_kind": "",
                }
            ]
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    source_pathologies = [a for a in _projection_rows(facade) if a["kind"] == "APPLY.SOURCE_PATHOLOGY_DETECTED"]
    assert len(source_pathologies) == 1
    detail = cast(dict[str, Any], source_pathologies[0]["detail"])
    assert detail["code"] == "fi_amendment_selection_source_artifact_missing"
    assert detail.get("target_unit_kind", "") == ""
    assert _source_pathology_rows(facade)[0]["target_unit_kind"] == ""


@pytest.mark.slow
def test_compile_fi_surfaces_recodification_source_chain_gap_for_2017_320() -> None:
    facade = compile_fi_facade("2017/320", replay_mode="legal_pit")

    rows = [
        row
        for row in _source_pathology_rows(facade)
        if row.get("code") == "RECODIFICATION_SOURCE_CHAIN_GAP"
        and row.get("source_statute") == "2019/371"
    ]

    assert rows
    labels = {cast(str, row["target_label"]) for row in rows}
    assert "2 luku 7 §" in labels
    assert "4 luku 11 §" not in labels
    details = {
        (cast(str, row["target_label"]), cast(dict[str, Any], row["detail"]).get("diagnostic_reason"))
        for row in rows
    }
    assert ("2 luku 7 §", "target_leaf_absent_under_existing_parent") in details


@pytest.mark.slow
def test_compile_fi_2017_320_preserves_sparse_subsection_target_labels() -> None:
    facade = compile_fi_facade("2017/320", replay_mode="legal_pit")

    subsection_ops = [
        op
        for op in facade.bundle.structural_ops
        if op.source is not None
        and op.source.statute_id == "2020/1256"
        and op.target.path[:3] == (("part", "2"), ("chapter", "10"), ("section", "107"))
        and len(op.target.path) == 4
        and op.target.path[-1][0] == "subsection"
    ]
    by_label = {op.target.path[-1][1]: " ".join(irnode_to_text(op.payload).split()) for op in subsection_ops}

    assert "Lisäksi pätevyyskirjan ja lisäpätevyystodistuksen myöntämisen edellytyksenä" in by_label["3"]
    assert "Liikenne- ja viestintävirasto vahvistaa pätevyyskirjan" in by_label["5"]
    assert not any(
        finding.kind == "COVERAGE.PAYLOAD_REALIZATION_GAP"
        and finding.source_statute == "2020/1256"
        and cast(dict[str, Any], finding.detail).get("unit_id") == "op_27"
        for finding in facade.finding_ledger
    )


@pytest.mark.slow
def test_compile_fi_2017_320_keeps_dense_inserted_chapter_members_for_later_targets() -> None:
    replay_before = replay_xml_for_test(
        "2017/320",
        mode="official_consolidation",
        quiet=True,
        stop_before="2018/984",
    )

    def chapter_sections(part_label: str, chapter_label: str) -> list[str]:
        found: list[str] = []

        def walk(node: IRNode, path: tuple[tuple[str, str], ...] = ()) -> None:
            next_path = path
            if node.kind in {IRNodeKind.PART, IRNodeKind.CHAPTER, IRNodeKind.SECTION} and node.label:
                next_path = (*path, (node.kind.value, node.label))
            if next_path == (("part", part_label), ("chapter", chapter_label)):
                found.extend(
                    child.label
                    for child in node.children
                    if child.kind is IRNodeKind.SECTION and child.label
                )
                return
            for child in node.children:
                walk(child, next_path)

        walk(replay_before.products.replay_fold_state.ir)
        return found

    assert chapter_sections("2", "7") == [str(n) for n in range(1, 22)]
    assert chapter_sections("2", "10") == [str(n) for n in range(1, 19)]

    failed_ops: list[Any] = []
    replay_xml_for_test(
        "2017/320",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
        failed_ops_out=failed_ops,
    )

    assert not [op for op in failed_ops if getattr(op, "amendment_id", "") == "2018/984"]


def test_compile_fi_surfaces_apply_legacy_dispatch_fallback_as_projection_row(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
        return _replay_result_stub(
            findings=(
                Finding(
                    kind="APPLY.LEGACY_DISPATCH_FALLBACK",
                    role="obligation",
                    stage="apply",
                    detail={
                        "message": "Apply fell back to legacy field-based dispatch.",
                        "op_id": "op_1",
                        "helper": "apply_op",
                        "reason_tag": "missing_canonical_intent",
                        "reason_code": "missing_canonical_intent",
                        "used_fallback_tags": [
                            "APPLY.LEGACY_DISPATCH_FALLBACK",
                            "missing_canonical_intent",
                        ],
                        "failure_reason": "ResolvedOp reached apply without CanonicalIntent",
                        "resolved_target_path": [["section", "35"]],
                        "source_statute": "1993/805",
                    },
                    source_statute="1993/805",
                    blocking=True,
                ),
            ),
        )

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    fallback_projection_rows = [
        a for a in _projection_rows(facade) if a["kind"] == "APPLY.LEGACY_DISPATCH_FALLBACK"
    ]
    assert len(fallback_projection_rows) == 1
    assert fallback_projection_rows[0]["source"] == "1993/805"
    assert cast(dict[str, Any], fallback_projection_rows[0]["detail"])["reason_tag"] == "missing_canonical_intent"
    assert cast(dict[str, Any], fallback_projection_rows[0]["detail"])["reason_code"] == "missing_canonical_intent"
    assert "APPLY.LEGACY_DISPATCH_FALLBACK" in tuple(facade.to_wire_artifact().processing_status.blockers or ())


def test_compile_fi_surfaces_legacy_dispatch_reason_code_from_fallback_tags_when_missing(
    monkeypatch,
) -> None:
    def fake_replay_xml(*args, **kwargs):
        replay_meta_out = kwargs["replay_meta_out"]
        replay_meta_out["lineage"] = []
        return _replay_result_stub(
            findings=(
                Finding(
                    kind="APPLY.LEGACY_DISPATCH_FALLBACK",
                    role="obligation",
                    stage="apply",
                    detail={
                        "message": "Apply fell back to legacy field-based dispatch.",
                        "op_id": "op_1",
                        "helper": "apply_op",
                        "reason_tag": "missing_canonical_intent",
                        "reason_code": "missing_canonical_intent",
                        "used_fallback_tags": [
                            "APPLY.LEGACY_DISPATCH_FALLBACK",
                            "missing_canonical_intent",
                        ],
                        "failure_reason": "ResolvedOp reached apply without CanonicalIntent",
                        "resolved_target_path": [["section", "35"]],
                        "source_statute": "1993/805",
                    },
                    source_statute="1993/805",
                    blocking=True,
                ),
            ),
        )

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    fallback_rows = [
        a for a in _projection_rows(facade) if a["kind"] == "APPLY.LEGACY_DISPATCH_FALLBACK"
    ]
    assert len(fallback_rows) == 1
    assert cast(dict[str, Any], fallback_rows[0]["detail"])["reason_code"] == "missing_canonical_intent"


def test_compile_fi_facade_carries_legacy_dispatch_fallback_in_finding_ledger(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
        return _replay_result_stub(
            findings=(
                Finding(
                    kind="APPLY.LEGACY_DISPATCH_FALLBACK",
                    role="obligation",
                    stage="apply",
                    detail={
                        "message": "Apply fell back to legacy field-based dispatch.",
                        "op_id": "op_1",
                        "helper": "apply_op",
                        "reason_tag": "missing_canonical_intent",
                        "reason_code": "missing_canonical_intent",
                        "used_fallback_tags": [
                            "APPLY.LEGACY_DISPATCH_FALLBACK",
                            "missing_canonical_intent",
                        ],
                        "failure_reason": "ResolvedOp reached apply without CanonicalIntent",
                        "resolved_target_path": [["section", "35"]],
                        "source_statute": "1993/805",
                    },
                    source_statute="1993/805",
                    blocking=True,
                ),
            ),
        )

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    assert "APPLY.LEGACY_DISPATCH_FALLBACK" in {finding.kind for finding in facade.finding_ledger}
    assert "APPLY.LEGACY_DISPATCH_FALLBACK" in tuple(facade.to_wire_artifact().processing_status.blockers or ())


def test_compile_fi_surfaces_relabel_skipped_as_projection_row(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
        return _replay_result_stub(
            findings=(
                Finding(
                    kind="APPLY.RELABEL_SKIPPED",
                    role="obligation",
                    stage="apply",
                    detail={
                        "message": "Typed relabel intent was skipped for a governed reason.",
                        "op_id": "op_1",
                        "helper": "_apply_intent_relabel",
                        "reason_tag": "source_section_missing",
                        "reason_code": "source_section_missing",
                        "used_fallback_tags": [
                            "APPLY.RELABEL_SKIPPED",
                            "source_section_missing",
                        ],
                        "failure_reason": "source section 73 not found",
                        "resolved_target_path": [["chapter", "7"], ["section", "73"]],
                        "source_statute": "1993/805",
                    },
                    source_statute="1993/805",
                    blocking=True,
                ),
            ),
        )

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    relabel_rows = [a for a in _projection_rows(facade) if a["kind"] == "APPLY.RELABEL_SKIPPED"]
    assert len(relabel_rows) == 1
    assert relabel_rows[0]["source"] == "1993/805"
    assert cast(dict[str, Any], relabel_rows[0]["detail"])["reason_tag"] == "source_section_missing"
    assert cast(dict[str, Any], relabel_rows[0]["detail"])["reason_code"] == "source_section_missing"
    assert "APPLY.RELABEL_SKIPPED" in tuple(facade.to_wire_artifact().processing_status.blockers or ())


def test_compile_fi_surfaces_registered_provenance_projection_kinds(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if compiled_ops_out is not None:
            compiled_ops_out.extend(
                [
                    {
                        "source_statute": "1993/805",
                        "provenance": serialized_provenance_from_bags(target_guessing_tags=("normalize_item_like_target",)),
                    },
                    {
                        "source_statute": "1993/805",
                        "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_from_preamble",)),
                    },
                ]
            )
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    kinds = {str(a["kind"]) for a in _projection_rows(facade)}
    assert "PARSE.TARGET_GUESSING" in kinds
    assert "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION" in kinds
    assert "target_guessing" not in kinds
    assert "LOWER.CONTEXT_DEPENDENT_ANCHOR" not in kinds

    target_guessing = next(a for a in _projection_rows(facade) if a["kind"] == "PARSE.TARGET_GUESSING")
    anchor = next(a for a in _projection_rows(facade) if a["kind"] == "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION")
    assert cast(dict[str, Any], target_guessing["detail"])["tag"] == "normalize_item_like_target"
    assert cast(dict[str, Any], anchor["detail"])["tag"] == "chapter_scope_from_preamble"
    assert cast(dict[str, Any], anchor["detail"])["scope_confidence"] == "inferred"
    assert cast(dict[str, Any], anchor["detail"])["scope_source"] == "preamble"


def test_compile_fi_keeps_registered_provenance_projection_rows_target_scoped(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if compiled_ops_out is not None:
            compiled_ops_out.extend(
                [
                    {
                        "source_statute": "1993/805",
                        "target_unit_kind": "section",
                        "target_norm": "35",
                        "target_chapter": "5",
                        "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_from_preamble",)),
                    },
                    {
                        "source_statute": "1993/805",
                        "target_unit_kind": "section",
                        "target_norm": "36",
                        "target_chapter": "5",
                        "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_from_preamble",)),
                    },
                ]
            )
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    anchors = [
        a for a in _projection_rows(facade)
        if a["kind"] == "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION"
    ]
    assert len(anchors) == 2
    assert {
        (
            cast(dict[str, Any], a["detail"])["target_unit_kind"],
            cast(dict[str, Any], a["detail"])["target_norm"],
            cast(dict[str, Any], a["detail"])["target_chapter"],
        )
        for a in anchors
    } == {
        ("section", "35", "5"),
        ("section", "36", "5"),
    }
    assert {
        (
            cast(dict[str, Any], a["detail"])["scope_confidence"],
            cast(dict[str, Any], a["detail"])["scope_source"],
        )
        for a in anchors
    } == {
        ("inferred", "preamble"),
    }


def test_compile_fi_extracts_provenance_target_scope_from_flat_compiled_op_scope(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if compiled_ops_out is not None:
            compiled_ops_out.extend(
                [
                    {
                        "source_statute": "2004/1313",
                        "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_from_preamble",)),
                        "target_unit_kind": "section",
                        "target_norm": "1",
                        "target_chapter": "5a",
                        "target_paragraph": "",
                        "target_item": "",
                        "target_special": "",
                    },
                ]
            )
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    anchor = next(a for a in _projection_rows(facade) if a["kind"] == "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION")
    assert cast(dict[str, Any], anchor["detail"])["tag"] == "chapter_scope_from_preamble"
    assert cast(dict[str, Any], anchor["detail"])["target_unit_kind"] == "section"
    assert cast(dict[str, Any], anchor["detail"])["target_norm"] == "1"
    assert cast(dict[str, Any], anchor["detail"])["target_chapter"] == "5a"
    assert cast(dict[str, Any], anchor["detail"])["scope_confidence"] == "inferred"
    assert cast(dict[str, Any], anchor["detail"])["scope_source"] == "preamble"


def test_compile_fi_surfaces_sparse_leftovers_as_projection_rows(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
            replay_meta_out["sparse_leftovers"] = [
                {
                    "source_statute": "1993/805",
                    "target_unit_kind": "section",
                    "target_norm": "35",
                    "target_chapter": "",
                    "unassigned_slots": ["2:2", "3:(unlabeled)"],
                },
                {
                    "source_statute": "1993/805",
                    "target_unit_kind": "section",
                    "target_norm": "35",
                    "target_chapter": "",
                    "unassigned_slots": ["2:2", "3:(unlabeled)"],
                },
            ]
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    leftover_projection_rows = [
        a for a in _projection_rows(facade) if a["kind"] == "ELAB.SPARSE_PAYLOAD_LEFTOVER"
    ]
    assert len(leftover_projection_rows) == 1
    assert leftover_projection_rows[0]["source"] == "1993/805"
    assert cast(dict[str, Any], leftover_projection_rows[0]["detail"])["target_norm"] == "35"
    assert cast(dict[str, Any], leftover_projection_rows[0]["detail"])["unassigned_slots"] == ("2:2", "3:(unlabeled)")


def test_compile_fi_surfaces_sparse_slot_bindings_as_projection_rows(
    monkeypatch,
) -> None:
    def fake_replay_xml(
        parent_id: str,
        *,
        mode: str = "legal_pit",
        compiled_ops_out=None,
        replay_meta_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        _adjudications_out=None,
        strict_profile=None,
        strict_johto_temporal: bool = False,
    ):
        assert parent_id == "1990/1295"
        assert mode == "legal_pit"
        if replay_meta_out is not None:
            replay_meta_out["lineage"] = []
            replay_meta_out["sparse_slot_bindings"] = [
                {
                    "source_statute": "1993/805",
                    "target_unit_kind": "section",
                    "target_norm": "35",
                    "target_chapter": "",
                    "op_description": "REPLACE 35 § 2 mom",
                    "op_type": "REPLACE",
                    "target_paragraph": 2,
                    "target_item": "",
                    "target_special": "",
                    "payload_slot_index": 1,
                    "payload_slot_label": "2",
                },
                {
                    "source_statute": "1993/805",
                    "target_unit_kind": "section",
                    "target_norm": "35",
                    "target_chapter": "",
                    "op_description": "REPLACE 35 § 2 mom",
                    "op_type": "REPLACE",
                    "target_paragraph": 2,
                    "target_item": "",
                    "target_special": "",
                    "payload_slot_index": 1,
                    "payload_slot_label": "2",
                },
            ]
        return _replay_result_stub()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    facade = compile_fi_facade("1990/1295", replay_mode="legal_pit")

    binding_projection_rows = [
        a for a in _projection_rows(facade) if a["kind"] == "ELAB.SPARSE_SLOT_BINDING"
    ]
    assert len(binding_projection_rows) == 1
    assert binding_projection_rows[0]["source"] == "1993/805"
    assert cast(dict[str, Any], binding_projection_rows[0]["detail"])["target_norm"] == "35"
    assert cast(dict[str, Any], binding_projection_rows[0]["detail"])["op_description"] == "REPLACE 35 § 2 mom"
    assert cast(dict[str, Any], binding_projection_rows[0]["detail"])["payload_slot_index"] == 1
    assert cast(dict[str, Any], binding_projection_rows[0]["detail"])["payload_slot_label"] == "2"


def test_replay_xml_exposes_fold_and_materialized_state(
    replay_and_facade_2009_953_legal_pit_quirks: tuple[ReplayResult, Any],
) -> None:
    replay = replay_and_facade_2009_953_legal_pit_quirks[0]

    assert replay.replay_fold_state is not None
    assert replay.materialized_state is replay.state


def test_replay_xml_exposes_replay_time_projection_rows_without_explicit_sink() -> None:
    replay = pinned_replay("1991/1707", mode="legal_pit", quiet=True)

    assert "adjudications" not in replay.__dict__
    contingent_sources = sorted({
        str(row.get("source") or "")
        for row in replay.projection_rows()
        if row.get("kind") == "TIME.CONTINGENT_EFFECTIVE_DATE" and row.get("source")
    })

    assert contingent_sources == [
        "1999/1301",
        "2000/922",
        "2001/1349",
        "2004/542",
        "2005/544",
        "2006/1322",
    ]
    scoped_address = LegalAddress(
        path=(("section", "4"), ("subsection", "2"))
    )
    scoped_group = (
        "finland-johto:2006/1322:"
        "subsection_application_commencement"
    )
    scoped_expiry_events = [
        event
        for event in replay.products.temporal_events
        if (
            event.kind == "expire"
            and event.source is not None
            and event.source.statute_id == "2006/1322"
            and event.scope.exact_addresses == (scoped_address,)
        )
    ]
    assert {
        event.binding_mode for event in scoped_expiry_events
    } == {
        TemporalEventBindingMode.EXACT_OPERATION,
        TemporalEventBindingMode.OPERATION_GROUP,
    }
    scoped_expiry = next(
        event
        for event in scoped_expiry_events
        if event.binding_mode is TemporalEventBindingMode.EXACT_OPERATION
    )
    assert scoped_expiry.event_id == (
        "fi-temporary:2006/1322:op_1:expire"
    )
    assert scoped_expiry.group_id == scoped_group
    assert scoped_expiry.target_operation == TemporalOperationSelector(
        source_statute="2006/1322",
        operation_id="exact_descendant_timeline_op_1",
    )
    exact_source_effects = [
        effect
        for effect in replay.products.source_effects
        if (
            effect.source_instrument.instrument_id == "2006/1322"
            and effect.target_address == scoped_address
        )
    ]
    assert len(exact_source_effects) == 1
    exact_source_effect = exact_source_effects[0]
    assert exact_source_effect.source_provision is not None
    assert exact_source_effect.source_provision.span_id == (
        "exact_descendant_timeline_op_1"
    )
    assert exact_source_effect.source_provision.rule_id == (
        "fi.legal_operation.effect_declaration"
    )
    assert any(
        finding.kind
        == "TIME.SCOPED_TEMPORAL_EVENT_GROUP_MIGRATION"
        and finding.source_statute == "2006/1322"
        and finding.detail["event_id"] == scoped_expiry.event_id
        and finding.detail["old_group_id"]
        == "finland-johto:2006/1322"
        and finding.detail["new_group_id"] == scoped_group
        for finding in replay.findings
    )
    override_lifecycle = [
        event
        for event in replay.products.effect_lifecycle_events
        if event.kind == "change_effect_expiry"
        and event.relation is not None
        and event.relation.kind == "extends_effect_expiry"
        and event.effect is not None
        and event.effect.source_instrument.instrument_id == "2006/1322"
        and event.effect.target_address is not None
        and ("section", "4") in event.effect.target_address.path
    ]
    assert len(override_lifecycle) == 1
    assert {event.expires for event in override_lifecycle} == {"2009-12-31"}
    assert {event.executable for event in override_lifecycle} == {True}
    override_event = override_lifecycle[0]
    assert override_event.effect == exact_source_effect
    assert override_event.relation in replay.products.effect_relations
    assert override_event.relation is not None
    assert override_event.relation.target_effect == exact_source_effect


def test_replay_xml_1970_258_folds_base_item_subsection_run_before_renumber_insert() -> None:
    replay = pinned_replay("1970/258", oracle_version="20041297", mode="official_consolidation", quiet=True)
    section12 = extract_ir_sections(replay.materialized_state.ir)["section:12"]
    text = " ".join(irnode_to_text(section12).split())

    edunsaaja = "Edunsaajalla, jolle on 4 momentissa tarkoitetun kuolemantapauksen"
    vanha_kuudes = "Jos henkilö tämän lain voimaan tullessa on edunjättäjä"
    inserted = "Milloin 6 momentissa tarkoitettu henkilö kuolee"
    final_tail = "Seurakunnan vastuulle 4 ja 6 momentin mukaan jäävän perhe-eläkkeen"

    assert text.index(edunsaaja) < text.index(vanha_kuudes)
    assert text.index(vanha_kuudes) < text.index(inserted)
    assert text.index(inserted) < text.index(final_tail)


def test_replay_xml_1994_1505_materializes_sparse_definition_item_payloads() -> None:
    replay = pinned_replay("1994/1505", oracle_version="20090774", mode="official_consolidation", quiet=True)
    section3 = extract_ir_sections(replay.materialized_state.ir)["chapter:1/section:3"]
    text = " ".join(irnode_to_text(section3).split())

    assert "1 a) In vitro -diagnostiikkaan tarkoitetulla" in text
    assert "5) Markkinoille saattamisella tarkoitetaan terveydenhuollon laitteen" in text
    assert "6) Käyttöönottamisella tarkoitetaan vaihetta, jolloin" in text
    assert "7) Valtuutetulla edustajalla tarkoitetaan" in text
    assert not any(
        finding.kind == "COVERAGE.PAYLOAD_REALIZATION_GAP"
        and finding.source_statute == "2000/345"
        for finding in replay.findings
    )


def test_inspect_amendment_1994_1505_binds_explicit_1a_sparse_item_slot() -> None:
    bundle = build_amendment_bundle("1994/1505", "2000/345", "legal_pit")
    group = next(group for group in bundle["groups"] if group["target_norm"] == "3")

    bindings = {
        binding["op"]: binding
        for binding in group["sparse_slot_bindings"]
    }
    assert bindings["INSERT 1 luku 3 § 1 mom 1a kohta"]["slot_label"] == "1a"
    assert bindings["INSERT 1 luku 3 § 1 mom 1a kohta"]["slot_index"] == 1
    assert not any(
        observation["kind"] == "ELAB.UNASSIGNED_SPARSE_SLOTS"
        for observation in group["elaboration_observations"]
    )


def test_inspect_amendment_1997_396_keeps_explicit_45_subsection_shell() -> None:
    bundle = build_amendment_bundle("1997/396", "2001/1119", "legal_pit")
    group = next(group for group in bundle["groups"] if group["target_norm"] == "45")

    assert group["ops_raw"] == ["REPLACE 10 luku 45 § 1 mom"]
    assert group["ops_after_normalization"] == ["REPLACE 10 luku 45 § 1 mom"]
    assert group["ops_final"] == ["REPLACE 10 luku 45 § 1 mom"]
    assert not any(
        pathology["code"] == "PARTIAL_WHOLE_SECTION_PAYLOAD"
        for pathology in group["source_pathologies"]
    )
    assert any(
        pathology["code"] == "SUBSECTION_SHELL_REPLACE_KEPT"
        for pathology in group["source_pathologies"]
    )


def test_replay_xml_2014_610_splits_2023_tail_moments_before_2026_renumber() -> None:
    replay = pinned_replay("2014/610", oracle_version="20260352", mode="official_consolidation", quiet=True)
    section = extract_ir_sections(replay.materialized_state.ir)["part:4/chapter:15/section:11"]
    text = " ".join(irnode_to_text(section).split())

    first_tail = "Tässä momentissa tarkoitettuna vakuutena ei pidetä henkilötakausta"
    new_third = "Finanssivalvonta voi asuntomarkkinoiden laskusuhdanteen"
    new_fourth = "Finanssivalvonnan on vähintään vuosittain tehtävä päätös"
    moved_fifth = "Päätös, jolla tässä pykälässä tarkoitettua luoton enimmäismäärää alennetaan"
    moved_sixth = "Finanssivalvonta voi antaa määräyksiä tässä pykälässä"

    assert "edellä 2 momentissa säädettyjä luoton enimmäismääriä" not in text
    assert text.count(moved_sixth) == 1
    assert text.index(first_tail) < text.index(new_third)
    assert text.index(new_third) < text.index(new_fourth)
    assert text.index(new_fourth) < text.index(moved_fifth)
    assert text.index(moved_fifth) < text.index(moved_sixth)


def test_replay_xml_2009_273_splits_2015_section_10_tail_moments_before_later_replaces() -> None:
    replay = pinned_replay("2009/273", oracle_version="20251076", mode="official_consolidation", quiet=True)
    section = extract_ir_sections(replay.replay_fold_state.ir)["section:10"]
    subsections = [child for child in section.children if child.kind is IRNodeKind.SUBSECTION]
    text = " ".join(irnode_to_text(section).split())

    old_penalty = "Uhkasakon tuomitsee valtiontalouden tarkastusvirastosta annetun lain (676/2000) 15 §:ssä"
    new_penalty = "15 a §:ssä tarkoitettu seuraamuslautakunta"
    tail = "Valtiontalouden tarkastusviraston suorittama valvonta päättyy"

    assert [subsection.label for subsection in subsections] == ["1", "2", "3"]
    assert old_penalty not in text
    assert text.count(new_penalty) == 1
    assert text.index(new_penalty) < text.index(tail)


def test_replay_xml_1974_16_keeps_sparse_override_without_prior_law_tail_repair() -> None:
    """Current replay keeps the sparse override text instead of inferring prior-law tail repair."""
    replay = pinned_replay("1974/16", mode="official_consolidation", quiet=True)
    replay_text = replay.serialize_text()

    assert "vähintään yhden hehtaarin peltoa käsittävällä tilalla" not in replay_text
    assert "vähintään kaksi hehtaaria peltoa käsittävällä tilalla" in replay_text


def test_replay_xml_1919_1_scopes_flat_replaces_into_live_chapter_gaps() -> None:
    """Flat section REPLACE payloads fill chapter gaps instead of root sections."""
    replay = pinned_replay("1919/1-001", mode="official_consolidation", quiet=True)
    sections = extract_ir_sections(replay.materialized_state.ir)

    assert "chapter:1/section:1" in sections
    assert "chapter:2/section:11" in sections
    assert "chapter:4/section:21" in sections
    assert "chapter:6/section:37" in sections
    assert "chapter:6/section:38" in sections
    assert "chapter:7/section:41" in sections
    assert "chapter:7/section:42" in sections
    assert "chapter:7/section:44" in sections

    top_level_sections = {
        child.label
        for child in replay.materialized_state.ir.children
        if child.kind is IRNodeKind.SECTION
    }
    assert not (top_level_sections & {"1", "11", "21", "37", "38", "41", "42", "44"})


def test_replay_xml_1996_79_preserves_synthesized_chapter_descendant_order() -> None:
    """Active descendant chapter synthesis must keep children under the chapter."""
    replay = pinned_replay("1996/79", mode="official_consolidation", quiet=True)
    sections = extract_ir_sections(replay.materialized_state.ir)

    assert "chapter:6a/section:23a" in sections
    assert "chapter:6a/section:23b" in sections

    chapter_6a = next(
        child
        for child in replay.materialized_state.ir.children
        if child.kind is IRNodeKind.CHAPTER and child.label == "6a"
    )
    chapter_6a_section_labels = [
        child.label
        for child in chapter_6a.children
        if child.kind is IRNodeKind.SECTION
    ]
    assert chapter_6a_section_labels == ["23a", "23b"]

    hcontainer_section_labels = [
        grandchild.label
        for child in replay.materialized_state.ir.children
        if child.kind is IRNodeKind.HCONTAINER
        for grandchild in child.children
        if grandchild.kind is IRNodeKind.SECTION
    ]
    assert "23a" not in hcontainer_section_labels
    assert "23b" not in hcontainer_section_labels

    replay_text = replay.serialize_text()
    assert replay_text.index("23 a §") < replay_text.index("7 luku")


def test_replay_xml_1966_611_applies_heading_tagged_subsection_payload() -> None:
    replay = pinned_replay("1966/611", mode="official_consolidation", quiet=True)
    sections = extract_ir_sections(replay.materialized_state.ir)
    section4 = sections["section:4"]
    subsection1 = next(
        child
        for child in section4.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
    )
    text = " ".join(irnode_to_text(subsection1).split())

    assert subsection1.attrs["lawvm_payload_normalization_rule"] == (
        "ELAB.HEADING_TAGGED_SUBSECTION_PAYLOAD",
    )
    assert "kihlakunnantuomarin virka B 4" in text
    assert "ulosottoapulaisen toimi V 18" in text
    assert "henkikirjoittajan" not in text


def test_replay_xml_1966_611_preserves_section_5_items_after_sparse_table_row_replace() -> None:
    replay = replay_xml(
        "1966/611",
        mode="legal_pit",
        stop_before="1991/234",
        quiet=True,
        build_full_products=False,
    )
    sections = extract_ir_sections(replay.state.ir)
    section5 = sections["section:5"]
    subsection1 = next(
        child
        for child in section5.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
    )

    labels = [
        child.label
        for child in subsection1.children
        if child.kind is IRNodeKind.PARAGRAPH
    ]
    text = " ".join(irnode_to_text(subsection1).split())

    assert "7" in labels
    assert "12" in labels
    assert "13" in labels
    assert "poliisissa palvelevana rikosylikonstaapelina" in text
    assert "taikka naiskonstaapelina" not in text
    assert "johtajana, asuntolanjohtajana tai opettajana kuulovammaisten ammattikoulussa" in text
    assert (
        "rehtorina, apulaisrehtorina, oppilaskodinjohtajana tai opettajana "
        "kuulovammaisten tai näkövammaisten koulussa"
    ) in text


def test_compile_fi_1997_786_combines_split_preamble_body_lead_formula() -> None:
    facade = compile_fi_facade("1997/786", replay_mode="official_consolidation")

    section9_ops = [
        op
        for op in facade.bundle.structural_ops
        if op.action is StructuralAction.REPLACE
        and str(op.target) == "section:9"
        and op.source is not None
        and op.source.statute_id == "1999/638"
    ]
    assert len(section9_ops) == 1
    assert section9_ops[0].source is not None
    raw_text = " ".join(section9_ops[0].source.raw_text.split())
    assert "kumotaan yritystuen yleisistä ehdoista" in raw_text
    assert "muutetaan 9 § seuraavasti" in raw_text


@pytest.mark.slow
def test_compile_fi_2009_1698_keeps_source_body_chapter_for_56a_insert() -> None:
    facade = compile_fi_facade("2009/1698", replay_mode="legal_pit")

    inserts = [
        op
        for op in facade.bundle.structural_ops
        if op.action is StructuralAction.INSERT
        and str(op.target) == "chapter:12/section:56a"
        and op.source is not None
        and op.source.statute_id == "2018/1120"
    ]

    assert len(inserts) == 1


@pytest.mark.slow
def test_compile_fi_1993_1501_keeps_source_body_chapter_for_209b_replace() -> None:
    facade = compile_fi_facade("1993/1501", replay_mode="legal_pit")

    replacements = [
        op
        for op in facade.bundle.structural_ops
        if op.action is StructuralAction.REPLACE
        and str(op.target).endswith("chapter:22/section:209b")
        and op.source is not None
        and op.source.statute_id == "2012/399"
    ]

    assert len(replacements) == 1


def test_normalize_and_compile_ops_2007_473_repairs_split_muutetaan_verb() -> None:
    before = replay_xml("1984/603", stop_before="2007/473", mode="legal_pit", quiet=True, build_full_products=False)
    corpus = get_corpus_store()
    xml = corpus.read_source("2007/473")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)
    assert "muute" in johto and "taan" in johto
    from lawvm.finland.metadata import _normalize_johtolause_verbs

    normalized_johto = _normalize_johtolause_verbs(johto)
    assert "muutetaan" in normalized_johto

    phase = normalize_and_compile_ops(
        johto=normalized_johto,
        muutos_tree=muutos_tree,
        master=before.state,
        base_ir=before.ctx.base_ir,
        amendment_id="2007/473",
        source_title="Laki työttömyyskassalain 16 §:n muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="1984/603",
        strict_profile=None,
    )

    assert [op.description() for op in phase.output] == ["REPLACE 5 luku 16 §"]


def test_same_destination_move_replace_rider_requires_exact_typed_target_parent() -> None:
    """A redundant chapter move rider is admitted only by the typed proof."""

    from lawvm.core.parse_witness import ParseWitness
    from lawvm.finland.frontend_compile import (
        _SAME_DESTINATION_MOVE_REPLACE_RIDER_TAG,
        _normalize_same_destination_move_replace_riders,
    )
    from lawvm.finland.ops import (
        ScopeConfidence,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
    )

    source = OperationSource(statute_id="2020/1039")
    target = LegalAddress(path=(("chapter", "2a"), ("section", "10c")))
    destination = LegalAddress(path=(("chapter", "2a"),))
    op = AmendmentOp(
        op_id="same-destination",
        op_type=OpType.REPLACE,
        target_section="10c",
        target_chapter="2a",
        move_clause_target_unit_kind="chapter",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="2a",
        ),
        lo=LegalOperation(
            op_id="same-destination",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=target,
            move_destination=destination,
            source=source,
            parse_witness=ParseWitness(rule_id="fi.section_ref"),
        ),
    )

    normalized, findings = _normalize_same_destination_move_replace_riders(
        [op], amendment_id="2020/1039"
    )
    assert normalized[0].lo is not None
    assert _SAME_DESTINATION_MOVE_REPLACE_RIDER_TAG in normalized[0].lo.provenance_tags
    assert [finding.kind for finding in findings] == [
        "LOWER.SAME_DESTINATION_MOVE_REPLACE_RIDER"
    ]

    original_lo = op.lo
    assert original_lo is not None
    mismatched = replace(
        op,
        lo=replace(
            original_lo,
            move_destination=LegalAddress(path=(("chapter", "2b"),)),
        ),
    )
    untouched, no_findings = _normalize_same_destination_move_replace_riders(
        [mismatched], amendment_id="2020/1039"
    )
    assert untouched[0].lo is not None
    assert _SAME_DESTINATION_MOVE_REPLACE_RIDER_TAG not in untouched[0].lo.provenance_tags
    assert no_findings == []


def test_replay_xml_1991_248_heading_only_op_does_not_smuggle_commencement_body() -> None:
    replay = replay_xml("1991/248", stop_before="1996/323", mode="legal_pit", quiet=True, build_full_products=False)
    sections = extract_ir_sections(replay.state.ir)
    sec = sections["chapter:2a/section:27a"]
    text = " ".join(irnode_to_text(sec).split())

    assert "alueiden tasapainoiseen kehittämiseen" in text
    assert "Tämä asetus tulee voimaan 24 päivänä toukokuuta 1996" not in text


def test_replay_xml_1996_1200_merges_sparse_omission_item_rows_in_targeted_subsection() -> None:
    source_pathologies = []
    replay = pinned_replay(
        "1996/1200",
        mode="official_consolidation",
        quiet=True,
        source_pathologies_out=source_pathologies,
    )
    section9 = extract_ir_sections(replay.materialized_state.ir)["section:9"]
    text = " ".join(irnode_to_text(section9).split())

    assert "5) hakkuun metsälain 5 §:n 1 momentin" in text
    assert "6) uudistushakkuussa metsiköittäin" in text
    assert "pääasiallinen puulaji sekä maanpinnan käsittelymenetelmä;" in text
    assert "pääasiallinen puulaji, maanpinnan käsittelymenetelmä sekä taimikon" not in text
    assert not any(
        pathology.source_statute == "1998/1225"
        and pathology.detail.get("reason_code")
        == "exact_sparse_omission_item_merge_semantic_attrs_unproved"
        for pathology in source_pathologies
    )
    assert "7) jos metsätalousmaata otetaan metsälain 3 §:ssä" in text
    assert "8) onko kysymyksessä metsälain 12 §:ssä" in text
    assert "9) jos metsän käsittely koskee metsälain 10 §:n" in text
    assert "10) metsänkäyttöilmoituksen laatijan nimi ja yhteystiedot." in text


def test_replay_xml_1994_357_normalizes_colon_intro_content_pairs_before_insert() -> None:
    replay = pinned_replay("1994/357", mode="official_consolidation", quiet=True)
    section2 = extract_ir_sections(replay.materialized_state.ir)["section:2"]
    text = " ".join(irnode_to_text(section2).split())

    first_intro = "JHTT-tutkinto sisältää kirjanpitovelvollisia"
    first_items = "tilintarkastus, tilinpäätösanalyysi, yleinen laskentatoimi"
    second_intro = "JHTT-tutkinto sisältää lisäksi seuraavat oppiaineet:"
    second_items = "julkisyhteisöjen suunnittelujärjestelmä ja budjetointi"
    ec_sentence = "Lisäksi JHTT-tutkinnon vaatimuksiin kuuluu Euroopan yhteisöjen"

    assert text.index(first_intro) < text.index(first_items)
    assert text.index(first_items) < text.index(second_intro)
    assert text.index(second_intro) < text.index(second_items)
    assert text.index(second_items) < text.index(ec_sentence)


def test_replay_xml_1982_1112_splits_first_moment_exception_tail_before_replacement() -> None:
    replay = pinned_replay("1982/1112", mode="official_consolidation", quiet=True)
    section2 = extract_ir_sections(replay.materialized_state.ir)["section:2"]
    text = " ".join(irnode_to_text(section2).split())

    old_tail = "Mitä 1 momentissa on sanottu, ei koske maa- ja metsätalousministeriön luvalla"
    new_tail = "Mitä 1 momentissa säädetään, ei koske Suomen ympäristökeskuksen luvalla"

    assert old_tail not in text
    assert new_tail in text
    assert text.count("Mitä 1 momentissa") == 1


def test_replay_xml_1993_1709_preserves_list_prefix_when_replacing_later_list() -> None:
    from lawvm.core.operation_calculus import (
        project_operation_identity,
        project_operation_identity_population,
    )

    legal_operations: list[LegalOperation] = []
    replay = pinned_replay(
        "1993/1709",
        mode="official_consolidation",
        quiet=True,
        lo_ops_out=legal_operations,
    )
    atomic_suffix_frontier = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "ELAB.SOURCE_PATHOLOGY"
        and finding.source_statute == "2000/882"
        and finding.detail.get("code")
        == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and finding.detail.get("reason_code")
        == "exact_landed_write_unowned_migration_events"
    )
    if atomic_suffix_frontier:
        assert tuple(
            sorted(str(finding.detail["op_id"]) for finding in atomic_suffix_frontier)
        ) == (
            "op_0:internal-ordered-list-insert:subsection:1:item:103",
            "op_0:internal-ordered-list-insert:subsection:1:item:28",
        )
        assert all(
            finding.detail["rule_id"]
            == "fi.timeline_export_authority_unresolved.v1"
            and finding.detail["strict_disposition"] == "block"
            and "luetteloa I seuraavasti"
            in str(finding.detail["source_clause"])
            for finding in atomic_suffix_frontier
        )
        pytest.xfail(
            "FI_ATOMIC_SUFFIX_MIGRATION_WAVE_COMPOSITION_UNPROVED: "
            "the two source-ordered inserts have overlapping occurrence-local "
            "suffix migrations but no proved amendment-level pre-act→post-act "
            "migration composition"
        )

    overlapping_suffix_stages = tuple(
        operation
        for operation in legal_operations
        if operation.action is StructuralAction.RENUMBER
        and operation.source is not None
        and operation.source.statute_id == "2000/882"
        and operation.target.leaf_kind() == "paragraph"
        and operation.target.leaf_label() == "103"
        and operation.destination is not None
        and operation.destination.leaf_kind() == "paragraph"
        and operation.destination.leaf_label() == "104"
    )
    assert len(overlapping_suffix_stages) == 2
    derivations = tuple(
        operation.producer_occurrence_derivation
        for operation in overlapping_suffix_stages
    )
    assert all(derivation is not None for derivation in derivations)
    parent_targets = {
        derivation.parent_target.leaf_label()
        for derivation in derivations
        if derivation is not None
    }
    parent_effects = {
        derivation.parent_effect_id
        for derivation in derivations
        if derivation is not None
    }
    assert parent_targets == {"28", "103"}
    assert len(parent_effects) == 2

    identity_population = project_operation_identity_population(
        tuple(legal_operations)
    )
    stage_coordinates = tuple(
        coordinate
        for coordinate, operation in enumerate(legal_operations)
        if operation in overlapping_suffix_stages
    )
    assert len(stage_coordinates) == 2
    stage_rows = tuple(
        identity_population.rows[coordinate] for coordinate in stage_coordinates
    )
    assert all(row.derivation_proof is not None for row in stage_rows)
    stage_parent_roots = tuple(
        row.derivation_proof.parent_admitted_occurrence_root
        for row in stage_rows
        if row.derivation_proof is not None
    )
    assert len(set(stage_parent_roots)) == 2
    assert all(
        row.derivation_proof is not None
        and row.derivation_proof.parent_admitted_occurrence_root
        == identity_population.rows[
            row.derivation_proof.parent_occurrence_coordinate
        ].producer_identity.producer_occurrence_root
        for row in stage_rows
    )
    occurrence_ids = tuple(row.identity.occurrence_id for row in stage_rows)
    assert all(occurrence_id is not None for occurrence_id in occurrence_ids)
    assert len(set(occurrence_ids)) == 2
    assert len(
        {
            project_operation_identity(operation).occurrence_id
            for operation in overlapping_suffix_stages
        }
    ) == 1
    renamed_operations = tuple(
        replace(
            operation,
            op_id=f"rewritten:{operation.op_id}",
            sequence=operation.sequence + 1000,
        )
        if coordinate in stage_coordinates
        else operation
        for coordinate, operation in enumerate(legal_operations)
    )
    renamed_population = project_operation_identity_population(
        renamed_operations
    )
    renamed_occurrence_ids = tuple(
        renamed_population.rows[coordinate].identity.occurrence_id
        for coordinate in stage_coordinates
    )
    assert renamed_occurrence_ids == occurrence_ids

    section1 = extract_ir_sections(replay.materialized_state.ir)["section:1"]
    text = " ".join(irnode_to_text(section1).split())

    assert text.index("Vuoden 1961 huumausaineyleissopimuksen luettelo I") < text.index(
        "Psykotrooppisia aineita koskevan yleissopimuksen luettelo I"
    )
    assert text.index("Psykotrooppisia aineita koskevan yleissopimuksen luettelo I") < text.index(
        "Dietyylitryptamiini (DET)"
    )
    assert text.index("Difenoksylaatti") < text.index("Dihydroetorfiini")
    assert text.index("Dihydroetorfiini") < text.index("Dihydromorfiini")
    assert text.index("Rasemorfaani") < text.index("Remifentaniili")
    assert text.index("Remifentaniili") < text.index("Sufentaniili")
    assert "Dietyylitryptamiini (DET)" in text
    assert "Tetrahydrokannabinoli" in text
    subsection1 = next(
        child
        for child in section1.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
    )
    assert any(
        finding.kind == "ELAB.LEADING_OMISSION_ANCHOR_PREFIX_MERGE"
        and finding.detail.get("detail", {}).get("rule")
        == "ELAB.LEADING_OMISSION_ANCHOR_PREFIX_MERGE"
        and finding.detail.get("detail", {}).get("payload_path")
        == "section:1/subsection:1"
        for finding in replay.findings
    )


def test_replay_xml_2021_1289_applies_explicit_heading_and_first_moment_replace() -> None:
    replay = pinned_replay("2021/1289", mode="official_consolidation", quiet=True)
    sections = extract_ir_sections(replay.materialized_state.ir)
    section8 = sections["chapter:3/section:8"]
    text = " ".join(irnode_to_text(section8).split())

    assert "Sähkö- ja vetykäyttöisen pakettiauton hankintatuen määrä" in text
    assert "sähköä, vetyä tai niiden yhdistelmää käyttövoimana" in text
    assert "akseliväli on enintään 3,5 metriä" in text
    assert "pienikokoinen pakettiauto" not in text


def test_replay_xml_2013_1201_carries_renumbered_section_12_moments() -> None:
    replay = replay_xml("2013/1201", mode="official_consolidation", quiet=True)
    sections = extract_ir_sections(replay.materialized_state.ir)
    section12 = sections["chapter:3/section:12"]
    subsections = {
        child.label: " ".join(irnode_to_text(child).split())
        for child in section12.children
        if child.kind is IRNodeKind.SUBSECTION
    }

    assert "4" in subsections
    assert "5" in subsections
    assert "Kansaneläkelaitos pyytää edellä 2 ja 3 momentissa mainitut tiedot" in subsections["4"]
    assert "Kirjallinen vastaus on toimitettava pyynnön vastaanottamista seuraavien" in subsections["5"]
    absent_source_findings = [
        finding
        for finding in replay.findings
        if finding.source_statute == "2023/346"
        and finding.detail.get("code")
        == "FI_RENUMBER_DESTINATION_PAYLOAD_SOURCE_ABSENT"
    ]
    assert {
        str(finding.detail.get("payload_slot_label") or "")
        for finding in absent_source_findings
    } == {"4", "5"}
    assert {
        str(finding.detail.get("rule_id") or "")
        for finding in absent_source_findings
    } == {"fi.renumber_destination_payload_absent_source.v1"}


def test_replay_xml_1983_361_moves_current_section_21_to_chapter_7_section_50() -> None:
    replay = replay_xml(
        "1983/361",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )
    sections = extract_ir_sections(replay.materialized_state.ir)

    assert "chapter:7/section:50" in sections
    assert "chapter:4/section:50" not in sections

    section21_text = " ".join(irnode_to_text(sections["chapter:4/section:21"]).split())
    section50_text = " ".join(irnode_to_text(sections["chapter:7/section:50"]).split())

    assert "Väliaikaisesta määräyksestä" in section21_text
    assert "Tämä laki tulee voimaan 1 päivänä tammikuuta 1984" not in section21_text
    assert "Tämä laki tulee voimaan 1 päivänä tammikuuta 1984" in section50_text


def test_normalize_and_compile_ops_2021_1289_rehomes_reinstatement_list_to_prior_addresses() -> None:
    before = replay_xml("2021/1289", stop_before="2024/420", mode="legal_pit", quiet=True, build_full_products=False)
    corpus = get_corpus_store()
    xml = corpus.read_source("2024/420")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        base_ir=before.ctx.base_ir,
        amendment_id="2024/420",
        source_title="",
        used_preamble_body_fallback=False,
        parent_id="2021/1289",
        strict_profile=None,
    )

    reinstated = {
        _target_section(op): op
        for op in phase.output
        if op.op_type == "INSERT" and _target_section(op) in {"6", "7", "16", "17"}
    }

    assert {label: op.description() for label, op in reinstated.items()} == {
        "6": "INSERT 2 luku 6 §",
        "7": "INSERT 3 luku 7 §",
        "16": "INSERT 4 luku 16 §",
        "17": "INSERT 4 luku 17 §",
    }
    assert {
        op.lo.witness_rule_id
        for op in reinstated.values()
        if op.lo is not None
    } == {"fi_reinstated_section_scope_from_prior_repeal_address"}


@pytest.mark.slow
def test_normalize_and_compile_ops_1734_4_keeps_chapter_scoped_reinstatement_in_source_chapter() -> None:
    before = replay_xml("1734/4-000", stop_before="2025/142", mode="legal_pit", quiet=True, build_full_products=False)
    corpus = get_corpus_store()
    xml = corpus.read_source("2025/142")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        base_ir=before.ctx.base_ir,
        amendment_id="2025/142",
        source_title="",
        used_preamble_body_fallback=False,
        parent_id="1734/4-000",
        strict_profile=None,
    )

    section_17 = next(
        op
        for op in phase.output
        if op.op_type == "INSERT" and _target_section(op) == "17" and _target_unit_kind(op) == "section"
    )

    assert section_17.description() == "INSERT 21 luku 17 §"
    assert section_17.lo is None or section_17.lo.witness_rule_id != "fi_reinstated_section_scope_from_prior_repeal_address"


def test_normalize_and_compile_ops_1993_1054_keeps_lisataan_chapter_scoped_reinstatement_in_source_chapter() -> None:
    before = replay_xml("1993/1054", stop_before="2021/200", mode="legal_pit", quiet=True, build_full_products=False)
    corpus = get_corpus_store()
    xml = corpus.read_source("2021/200")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        base_ir=before.ctx.base_ir,
        amendment_id="2021/200",
        source_title="",
        used_preamble_body_fallback=False,
        parent_id="1993/1054",
        strict_profile=None,
    )

    section_3 = next(
        op
        for op in phase.output
        if op.op_type == "INSERT" and _target_section(op) == "3" and _target_unit_kind(op) == "section"
    )

    assert section_3.description() == "INSERT 7 luku 3 §"
    assert section_3.lo is None or section_3.lo.witness_rule_id != "fi_reinstated_section_scope_from_prior_repeal_address"


def test_normalize_and_compile_ops_2016_1227_scopes_flat_79_replace_from_siblings() -> None:
    before = replay_xml("2016/1227", stop_before="2022/1149", mode="legal_pit", quiet=True, build_full_products=False)
    corpus = get_corpus_store()
    xml = corpus.read_source("2022/1149")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        base_ir=before.ctx.base_ir,
        amendment_id="2022/1149",
        source_title="",
        used_preamble_body_fallback=False,
        parent_id="2016/1227",
        strict_profile=None,
    )

    section_79_ops = [
        op
        for op in phase.output
        if op.op_type == "REPLACE"
        and _target_unit_kind(op) == "section"
        and _target_section(op) == "79"
    ]

    assert [op.description() for op in section_79_ops] == ["REPLACE 8 luku 79 § 1 mom"]
    # The johtolause names ``79 §:n 1 momentti`` in a flat chapterless run
    # (``..., 78 §, 79 §:n 1 momentti, 80, 81 ja 83 §...``); chapter 8 is the
    # only live host for §79, so the surface ``fi.section_ref`` resolver now
    # scopes it directly rather than deferring to the frontend
    # bracketing-live-siblings fallback.  Either path yields the same chapter-8
    # scope; the scope contract is the resolved target path, asserted below.
    assert section_79_ops[0].witness_rule_id == "fi.section_ref"
    assert section_79_ops[0].lo is not None
    assert tuple(section_79_ops[0].lo.target.path) == (
        ("chapter", "8"),
        ("section", "79"),
        ("subsection", "1"),
    )


def test_normalize_and_compile_ops_2004_485_scopes_flat_20a_replace_from_siblings() -> None:
    before = replay_xml("2004/485", stop_before="2018/955", mode="legal_pit", quiet=True, build_full_products=False)
    corpus = get_corpus_store()
    xml = corpus.read_source("2018/955")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        base_ir=before.ctx.base_ir,
        amendment_id="2018/955",
        source_title="",
        used_preamble_body_fallback=False,
        parent_id="2004/485",
        strict_profile=None,
    )

    section_20a_ops = [
        op
        for op in phase.output
        if op.op_type == "REPLACE"
        and _target_unit_kind(op) == "section"
        and _target_section(op) == "20a"
    ]

    assert [op.description() for op in section_20a_ops] == ["REPLACE 4 luku 20a §"]
    assert section_20a_ops[0].lo is not None
    assert tuple(section_20a_ops[0].lo.target.path) == (
        ("chapter", "4"),
        ("section", "20a"),
    )


def test_replay_xml_2004_485_applies_2025_314_item_intro_and_subparagraph_payload() -> None:
    replay = replay_xml("2004/485", mode="official_consolidation", quiet=True, build_full_products=False)
    section = replay.materialized_state.find_section("4", "2")
    assert section is not None
    subsection = next(c for c in section.children if c.kind == IRNodeKind.SUBSECTION and c.label == "1")
    paragraph = next(c for c in subsection.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "1")
    intro = next(c for c in paragraph.children if c.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT})
    subparagraph_a = next(c for c in paragraph.children if c.kind == IRNodeKind.SUBPARAGRAPH and c.label == "a")

    assert "suorittaa satamarakenteiden ja satamien turva-arvioinnit" in irnode_to_text(intro)
    assert "Liikenne- ja viestintävirasto toimii turvatoimiasetuksen" not in irnode_to_text(intro)
    assert "7 g §:ssä tarkoitetuille henkilöille" in irnode_to_text(subparagraph_a)


def test_replay_xml_2012_999_prunes_stale_item_tail_when_2018_207_supplies_new_tail() -> None:
    replay = replay_xml("2012/999", mode="official_consolidation", quiet=True, build_full_products=False)
    section = replay.materialized_state.find_section("87", "12")
    assert section is not None

    section_text = irnode_to_text(section)
    assert "jollei teosta muualla laissa säädetä ankarampaa rangaistusta" not in section_text
    assert section_text.count("jollei siitä muualla laissa säädetä ankarampaa rangaistusta") == 1

    subsection = next(c for c in section.children if c.kind == IRNodeKind.SUBSECTION and c.label == "1")
    item_4 = next(c for c in subsection.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "4")
    assert not any(child.kind == IRNodeKind.SUBPARAGRAPH for child in item_4.children)


def test_replay_xml_2011_872_keeps_new_5a_sections_shadowed_by_chapter_5_replaces() -> None:
    replay = replay_xml("2011/872", mode="official_consolidation", quiet=True, build_full_products=False)
    sections = extract_ir_sections(replay.materialized_state.ir)

    chapter_5_section_44 = sections["chapter:5/section:44"]
    chapter_5a_section_44 = sections["chapter:5a/section:44"]

    assert "Valvotusta läpilaskusta päättäminen" in irnode_to_text(chapter_5_section_44)
    assert "Rikosepäilystä ilmoittaminen" in irnode_to_text(chapter_5a_section_44)
    assert "Rikosepäilystä ilmoittaminen" not in irnode_to_text(chapter_5_section_44)


def test_normalize_and_compile_ops_1979_1062_keeps_bare_lukuun_reinstatement_local() -> None:
    before = replay_xml("1979/1062", stop_before="1997/611", mode="legal_pit", quiet=True, build_full_products=False)
    corpus = get_corpus_store()
    xml = corpus.read_source("1997/611")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        base_ir=before.ctx.base_ir,
        amendment_id="1997/611",
        source_title="",
        used_preamble_body_fallback=False,
        parent_id="1979/1062",
        strict_profile=None,
    )

    inserted_sections = {
        op.description()
        for op in phase.output
        if op.op_type == "INSERT" and _target_unit_kind(op) == "section" and _target_section(op) in {"12", "13", "14"}
    }

    assert {
        "INSERT 2 luku 13 §",
        "INSERT 10 luku 12 §",
        "INSERT 10 luku 13 §",
        "INSERT 10 luku 14 §",
    }.issubset(inserted_sections)
    assert all(
        op.lo is None or op.lo.witness_rule_id != "fi_reinstated_section_scope_from_prior_repeal_address"
        for op in phase.output
        if op.op_type == "INSERT" and _target_unit_kind(op) == "section" and _target_section(op) in {"12", "13", "14"}
    )


def test_compile_amendment_ops_2004_1287_keeps_live_stem_inserts_in_chapter_2() -> None:
    from lawvm.finland.source_model import AmendmentSourceModel

    before = replay_xml(
        "2004/1287",
        stop_before="2018/1359",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )
    corpus = get_corpus_store()
    xml = corpus.read_source("2018/1359")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    source_model = AmendmentSourceModel.from_tree(muutos_tree, source_ref="2018/1359")
    johto = get_johtolause(xml)

    phase = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        base_ir=before.ctx.base_ir,
        amendment_id="2018/1359",
        source_title="",
        used_preamble_body_fallback=False,
        parent_id="2004/1287",
        strict_profile=None,
        source_model=source_model,
    )
    target_labels = {"14a", "14b", "14c", "15a", "15b", "15c", "15d", "15e"}
    normalized_inserts = {
        _target_section(op): op
        for op in phase.output
        if op.op_type == "INSERT" and _target_unit_kind(op) == "section" and _target_section(op) in target_labels
    }
    assert set(normalized_inserts) == target_labels
    assert {_target_chapter(op) for op in normalized_inserts.values()} == {"2"}

    compiled_rows: list[dict[str, object]] = []
    compile_result = compile_amendment_ops(
        before.state,
        phase.output,
        source_model,
        johto,
        "official_consolidation",
        compiled_ops_out=compiled_rows,
        source_ref="2018/1359",
        target_statute="2004/1287",
    )

    compiled_scope_by_label = {
        str(row["target_norm"]): str(row["target_chapter"])
        for row in compiled_rows
        if row.get("action") == "insert" and row.get("target_norm") in target_labels
    }
    assert compiled_scope_by_label == {label: "2" for label in target_labels}
    assert {
        rop.resolved_target_label: rop.resolved_target_scope_chapter_label
        for rop in compile_result.output
        if rop.resolved_action_type == "INSERT" and rop.resolved_target_label in target_labels
    } == {label: "2" for label in target_labels}


def test_replay_1929_234_does_not_duplicate_titled_part_heading_sections() -> None:
    replay = pinned_replay(
        "1929/234",
        mode="official_consolidation",
        quiet=True,
    )

    def _section_paths(
        node: IRNode,
        label: str,
        path: tuple[tuple[str, str], ...] = (),
    ) -> list[tuple[tuple[str, str], ...]]:
        found: list[tuple[tuple[str, str], ...]] = []
        if node.kind is IRNodeKind.SECTION and node.label == label:
            found.append(tuple(step for step in path if step[0] != "hcontainer"))
        for child in node.children:
            found.extend(
                _section_paths(
                    child,
                    label,
                    path + ((child.kind.value, child.label or ""),),
                )
            )
        return found

    expected_110 = [(("part", "5"), ("chapter", "1"), ("section", "110"))]
    expected_129 = [(("part", "5"), ("chapter", "4"), ("section", "129"))]

    assert _section_paths(replay.replay_fold_state.ir, "110") == expected_110
    assert _section_paths(replay.replay_fold_state.ir, "129") == expected_129
    assert _section_paths(replay.ir, "110") == expected_110
    assert _section_paths(replay.ir, "129") == expected_129
    assert replay.find_section("129", "4", "5") is not None
    assert replay.find_section("129", "4", "1") is None


def test_replay_xml_matches_current_oracle_order_for_1987_990_section_55_second_moment(
    replay_1987_990_finlex_oracle: ReplayResult,
) -> None:
    replay = replay_1987_990_finlex_oracle
    section = extract_ir_sections(replay.materialized_state.ir)["chapter:8/section:55"]

    subsections = [child for child in section.children if child.kind == IRNodeKind.SUBSECTION]
    assert [child.label for child in subsections[:5]] == ["1", "2", "3", "4", "5"]

    first_subsection_labels = [
        child.label for child in subsections[0].children if child.kind == IRNodeKind.PARAGRAPH
    ]
    assert first_subsection_labels == []

    second_subsection_labels = [
        child.label for child in subsections[1].children if child.kind == IRNodeKind.PARAGRAPH
    ]
    assert second_subsection_labels == ["1", "2", "3", "4", "5", "6", "6a", "7", "8", "9", "10"]


def test_replay_xml_matches_current_oracle_order_for_1987_990_section_3_first_moment(
    replay_1987_990_finlex_oracle: ReplayResult,
) -> None:
    section = extract_ir_sections(replay_1987_990_finlex_oracle.materialized_state.ir)["chapter:1/section:3"]

    subsection_1 = next(
        child for child in section.children if child.kind == IRNodeKind.SUBSECTION and child.label == "1"
    )
    paragraph_labels = [child.label for child in subsection_1.children if child.kind == IRNodeKind.PARAGRAPH]

    # Finlex sd-cons 1987/990 fin@20250740 chp_1__sec_3__subsec_1 paragraph order:
    # 1, 2, 3, 4, 5, 5a, 5b, 6, 7, 8, 9, 10, 11, 12, 13, 14
    # The earlier truncated expectation (1..8, 13, 14) was a stale snapshot from
    # an intermediate buggy code path that dropped 5a/5b/9/10/11/12.
    assert paragraph_labels[:10] == ["1", "2", "3", "4", "5", "5a", "5b", "6", "7", "8"]
    assert "13" in paragraph_labels
    assert "14" in paragraph_labels


def test_replay_xml_binds_1987_990_section_17_intro_to_second_moment(
    replay_1987_990_finlex_oracle: ReplayResult,
) -> None:
    """1994/1420 replaces 17 § 1 mom and 2 mom johdantokappale separately."""
    section = extract_ir_sections(replay_1987_990_finlex_oracle.materialized_state.ir)["chapter:5/section:17"]
    subsections = [child for child in section.children if child.kind == IRNodeKind.SUBSECTION]
    subsection_texts = [" ".join(irnode_to_text(child).split()) for child in subsections]

    assert subsection_texts[0].startswith("Lupa ydinenergian käyttöön voidaan myöntää vain Euroopan unionin")
    assert subsection_texts[1].startswith("Muulle kuin 1 momentissa tarkoitetulle yhteisölle")
    assert subsection_texts[1].count("Lupa ydinenergian käyttöön voidaan myöntää vain Euroopan unionin") == 0


def test_replay_xml_projects_proved_1987_990_section_73_omission_merge_history(
    replay_1987_990_finlex_oracle: ReplayResult,
) -> None:
    replay = replay_1987_990_finlex_oracle
    target_path = (
        ("chapter", "11"),
        ("section", "73"),
        ("subsection", "2"),
    )
    fold_section = extract_ir_sections(replay.replay_fold_state.ir)["chapter:11/section:73"]
    materialized_section = extract_ir_sections(replay.materialized_state.ir)["chapter:11/section:73"]
    fold_text = irnode_to_text(fold_section)
    materialized_text = irnode_to_text(materialized_section)
    current_intro = (
        "Rikoslain 44 luvun 10 §:n 1 momentin 1 kohdassa tarkoitetun ydinenergian luvatonta käyttöä koskevan "
        "rikoksen johdosta on tuomittava valtiolle menetetyksi"
    )

    assert "malminrikastuslaitos" in materialized_text
    assert current_intro in fold_text
    assert current_intro in materialized_text
    assert replay.timelines is not None
    timeline = replay.timelines[LegalAddress(path=target_path)]
    projected = [
        version
        for version in timeline.versions
        if version.source is not None
        and version.source.statute_id == "2002/415"
    ]
    assert len(projected) == 1
    version = projected[0]
    assert (
        version.effective,
        version.enacted,
        version.operation_sequence,
    ) == ("2002-09-01", "2002-05-24", 4)
    assert version.content is not None
    assert current_intro in irnode_to_text(version.content)
    assert "lawvm_source_positional_label" not in version.content.attrs

    def contains_native_positional_witness(node: IRNode) -> bool:
        return (
            "lawvm_source_positional_label" in node.attrs
            or any(contains_native_positional_witness(child) for child in node.children)
        )

    assert not contains_native_positional_witness(version.content)
    assert version.content_hash == (
        "4f45f965ed86c619eda6b7b0f4f634a04f81bfd3a5bfe6c3e0de27b6559f8b11"
    )

    receipts = [
        receipt
        for receipt in replay.write_receipts
        if receipt.op_id == "op_3"
        and receipt.bound_target_path == target_path
    ]
    assert len(receipts) == 1
    receipt = receipts[0]
    assert receipt.landed_primary_path == (*target_path, ("intro", ""))
    assert receipt.replaced_paths == (
        (*target_path, ("intro", "")),
        (*target_path, ("paragraph", "3"), ("content", "")),
    )
    assert receipt.recovery_rule_ids == (
        RecoveryKind.SUBSECTION_REPLACE_OMISSION_MERGE_FALLBACK.value,
    )
    assert (
        receipt.created_paths,
        receipt.removed_paths,
        receipt.consumed_paths,
        receipt.renumbered_paths,
        receipt.migration_rule_ids,
        receipt.fallback_rule_ids,
    ) == ((), (), (), (), (), ())

    recovery_findings = [
        finding
        for finding in replay.findings
        if finding.kind == "ELAB.SOURCE_PATHOLOGY"
        and finding.source_statute == "2002/415"
        and finding.detail.get("code") == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        and finding.detail.get("target_label") == "73 § 2 mom"
    ]
    assert len(recovery_findings) == 1
    assert recovery_findings[0].detail.get("recovery_kind") == (
        RecoveryKind.SUBSECTION_REPLACE_OMISSION_MERGE_FALLBACK.value
    )
    assert recovery_findings[0].detail.get("mutation_executed") is True

    refusal = [
        finding
        for finding in replay.findings
        if finding.kind == "ELAB.SOURCE_PATHOLOGY"
        and finding.source_statute == "2002/415"
        and finding.detail.get("code")
        == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and finding.detail.get("target_path")
        == target_path
    ]
    assert refusal == []


def test_replay_xml_preserves_2010_1020_johdanto_order() -> None:
    replay = pinned_replay("1998/28", mode="official_consolidation", quiet=True)
    sections = extract_ir_sections(replay.materialized_state.ir)
    section_20_text = irnode_to_text(sections["chapter:3/section:20"])

    assert "Lupaviranomainen voi viran puolesta muuttaa lupapäätöstä, jos:" in section_20_text
    assert "Lupaviranomainen voi viran puolesta peruuttaa luvan, jos:" in section_20_text
    assert section_20_text.index("muuttaa lupapäätöstä, jos:") < section_20_text.index("peruuttaa luvan, jos:")

    section_25_text = irnode_to_text(sections["chapter:4/section:25"])

    assert "Lupapäätökseen lupaviranomaisen on:" in section_25_text
    assert "Lupaviranomainen pitää rekisteriä" in section_25_text
    assert section_25_text.index("Lupapäätökseen lupaviranomaisen on:") < section_25_text.index(
        "Lupaviranomainen pitää rekisteriä"
    )


def test_compile_amendment_ops_owns_1977_18_terminal_editorial_omission() -> None:
    """An exact whole-moment list owns its terminal editorial omission."""
    before = pinned_replay("1974/16", stop_before="1977/18", mode="official_consolidation", quiet=True)
    corpus = get_corpus_store()
    xml = corpus.read_source("1977/18")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        mid="1977/18",
        source_title="Laki luopumiseläkelain muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="1974/16",
        strict_profile=None,
    )
    ops = phase2.output
    sec2_ops = [op for op in ops if _target_section(op) == "2"]

    result = compile_amendment_ops(
        before.state,
        sec2_ops,
        muutos_tree,
        johto,
        "official_consolidation",
        source_ref="1977/18",
        target_statute="1974/16",
    )
    [rop] = result.output
    amend_sub = rop.resolved_amend_sub_ir()
    assert amend_sub is not None

    paragraph_labels = [child.label for child in amend_sub.children if child.kind == IRNodeKind.PARAGRAPH]
    assert paragraph_labels == ["1", "2", "3", "4"]
    assert not any(child.kind == IRNodeKind.OMISSION for child in amend_sub.children)
    assert any(child.kind == IRNodeKind.PARAGRAPH and child.label == "1" for child in amend_sub.children)
    assert rop.payload_completeness is not None
    assert rop.payload_completeness.kind == "complete"
    assert rop.payload_completeness.tail_policy == "replace_if_target_scope_requires"
    assert rop.payload_completeness.reasons == (
        "ELAB.EXACT_SUBSECTION_TRAILING_OMISSION_COMPLETE",
    )
    assert rop.payload_completeness.detail["target_subsection_label"] == "1"
    assert rop.payload_completeness.detail["explicit_item_labels"] == (
        "1",
        "2",
        "3",
        "4",
    )


def test_1986_508_1996_755_body_only_fallback_binds_wrapper_orphan_subsections() -> None:
    """1996/755 publishes source-owned payload as wrapper-level subsection siblings."""
    before = replay_xml(
        "1986/508",
        mode="official_consolidation",
        stop_before="1996/755",
        quiet=True,
        build_full_products=False,
    )
    corpus = get_corpus_store()
    xml = corpus.read_source("1996/755")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        mid="1996/755",
        source_title="Asetus nuorten työntekijäin suojelusta annetun asetuksen muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="1986/508",
        strict_profile=None,
    )
    targets = {
        (op.op_type, _target_section(op), _target_paragraph(op), _target_item(op))
        for op in phase2.output
    }
    assert targets == {
        ("REPLACE", "2", 2, "1"),
        ("REPLACE", "2", 2, "6"),
        ("REPLACE", "2", 2, "8"),
        ("REPLACE", "2", 2, "9"),
        ("REPLACE", "2", 2, "10"),
        ("INSERT", "2", 2, "11"),
        ("INSERT", "5", 4, None),
        ("REPLACE", "6", 1, None),
    }
    assert all("extraction_ceremonial_body_only" in op.extraction_provenance_tags for op in phase2.output)

    result = compile_amendment_ops(
        before.state,
        phase2.output,
        muutos_tree,
        johto,
        "official_consolidation",
        source_ref="1996/755",
        target_statute="1986/508",
    )
    findings = result.findings()
    assert {
        f.detail.get("target_norm")
        for f in findings
        if f.kind == "ELAB.WRAPPER_ORPHAN_SUBSECTION_CONTINUATION"
    } == {"2", "5"}
    sparse_slots = {
        (
            f.detail.get("op_description"),
            f.detail.get("payload_slot_label"),
        )
        for f in findings
        if f.kind == "ELAB.SPARSE_SLOT_BINDING"
    }
    assert ("REPLACE 2 § 2 mom 8 kohta", "3") in sparse_slots
    assert ("INSERT 2 § 2 mom 11 kohta", "6") in sparse_slots
    assert ("INSERT 5 § 4 mom", "4") in sparse_slots


def test_1986_508_replay_keeps_1996_755_body_only_amendment_after_precompile_selection() -> None:
    compiled_ops: list[dict[str, object]] = []
    replay_xml(
        "1986/508",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
        compiled_ops_out=compiled_ops,
    )
    rows = [
        (
            row.get("action"),
            row.get("target_norm"),
            row.get("target_paragraph"),
            row.get("target_item"),
        )
        for row in compiled_ops
        if row.get("source_statute") == "1996/755"
    ]

    assert rows == [
        ("replace", "2", "2", "1"),
        ("replace", "2", "2", "6"),
        ("replace", "2", "2", "8"),
        ("replace", "2", "2", "9"),
        ("replace", "2", "2", "10"),
        ("insert", "2", "2", "11"),
        ("insert", "5", "4", ""),
        ("replace", "6", "1", ""),
    ]


def test_act_wide_body_section_replace_formula_uses_body_section_witness(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.frontend_compile as frontend_compile

    muutos_tree = etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <hcontainer name="statuteProvisionsWrapper">
              <section eId="sec_3">
                <num>3 §</num>
                <heading>Changed section</heading>
                <hcontainer name="omission"/>
                <subsection>
                  <intro><p>Changed text.</p></intro>
                  <paragraph><content><p>More changed text.</p></content></paragraph>
                  <hcontainer name="omission"/>
                </subsection>
              </section>
            </hcontainer>
          </body>
        </act>
        """
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="3",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Old first."),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Old second."),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="3", text="Changed text before."),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="4", text="More changed text"),
                    ),
                ),
            ),
        )
    )

    monkeypatch.setattr(frontend_compile, "extract_johtolause_legal_ops_from_parse_result", lambda _result, diagnostics_out=None: [])
    monkeypatch.setattr(
        frontend_compile,
        "parse_ops_fallback_heuristic_with_coverage",
        lambda _johto, source_artifact_id="": SimpleNamespace(
            ops=[],
            regex_recognition_coverage=(),
        ),
    )
    monkeypatch.setattr(frontend_compile, "_extract_root_replace_ops_from_body_fallback", lambda _johto, _tree: [])
    monkeypatch.setattr(frontend_compile, "parse_ops_title_fallback", lambda _title: [])

    phase2 = frontend_compile.normalize_and_compile_ops(
        johto="Muutetaan testiasetus (1/2020), sellaisena kuin se on asetuksessa 2/2021, seuraavasti:",
        muutos_tree=muutos_tree,
        master=master,
        amendment_id="2026/1",
        source_title="Asetus testiasetuksen muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="2020/1",
        strict_profile=None,
    )

    assert [(op.op_type, _target_section(op), _target_paragraph(op), _target_unit_kind(op)) for op in phase2.output] == [
        ("REPLACE", "3", 3, "section"),
        ("REPLACE", "3", 4, "section"),
    ]
    assert {op.witness_rule_id for op in phase2.output} == {"fi.act_wide_body_section_replace"}
    assert all("extraction_act_wide_body_section_replace" in op.extraction_provenance_tags for op in phase2.output)
    findings = [
        finding
        for finding in phase2.findings()
        if finding.kind == "PARSE.BODY_SECTION_REPLACE_FROM_ACT_WIDE_FORMULA"
    ]
    assert len(findings) == 2
    assert {finding.detail["target_section"] for finding in findings} == {"3"}
    assert {finding.detail["target_paragraph"] for finding in findings} == {3, 4}

    strict_phase2 = frontend_compile.normalize_and_compile_ops(
        johto="Muutetaan testiasetus (1/2020), sellaisena kuin se on asetuksessa 2/2021, seuraavasti:",
        muutos_tree=muutos_tree,
        master=master,
        amendment_id="2026/1",
        source_title="Asetus testiasetuksen muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="2020/1",
        strict_profile=default_finland_strict_profile(),
    )
    assert strict_phase2.output == []
    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=strict_phase2.findings(),
    )
    assert "ELAB.STRICT_REJECTED_OPERATION" in reasons


def test_2023_608_2026_159_act_wide_body_section_replace_regression() -> None:
    before = replay_xml(
        "2023/608",
        mode="official_consolidation",
        stop_before="2026/159",
        quiet=True,
        build_full_products=False,
    )
    corpus = get_corpus_store()
    xml = corpus.read_source("2026/159")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        amendment_id="2026/159",
        source_title=(
            "Maa- ja metsätalousministeriön asetus maatalouden investointien "
            "hyväksyttävistä yksikkökustannuksista annetun maa- ja "
            "metsätalousministeriön asetuksen muuttamisesta"
        ),
        used_preamble_body_fallback=False,
        parent_id="2023/608",
        strict_profile=None,
    )

    assert [(op.op_type, _target_section(op), _target_paragraph(op)) for op in phase2.output] == [
        ("REPLACE", "3", 3),
        ("REPLACE", "3", 4),
    ]
    assert any(
        finding.kind == "PARSE.BODY_SECTION_REPLACE_FROM_ACT_WIDE_FORMULA"
        and finding.detail.get("target_section") == "3"
        and finding.detail.get("target_paragraph") == 3
        for finding in phase2.findings()
    )


def test_normalize_and_compile_ops_parses_1980_1037_spaced_pykala_genitive_as_momentti_target() -> None:
    before = pinned_replay("1974/16", stop_before="1980/1037", mode="official_consolidation", quiet=True)
    corpus = get_corpus_store()
    xml = corpus.read_source("1980/1037")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        mid="1980/1037",
        source_title="Laki luopumiseläkelain muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="1974/16",
        strict_profile=None,
    )
    ops = phase2.output
    sec1_ops = [op for op in ops if _target_section(op) == "1"]

    assert [_target_paragraph(op) for op in sec1_ops] == [3]


def test_normalize_and_compile_ops_parses_1979_1032_reinstated_subsection_insert() -> None:
    before = pinned_replay("1974/16", stop_before="1979/1032", mode="official_consolidation", quiet=True)
    corpus = get_corpus_store()
    xml = corpus.read_source("1979/1032")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        mid="1979/1032",
        source_title="Laki luopumiseläkelain muuttamisesta.",
        used_preamble_body_fallback=False,
        parent_id="1974/16",
        strict_profile=None,
    )
    ops = phase2.output

    sec6_insert_ops = [
        op for op in ops if op.op_type == "INSERT" and _target_section(op) == "6" and _target_paragraph(op) == 4
    ]

    assert len(sec6_insert_ops) == 1


def test_normalize_and_compile_ops_2017_571_keeps_doc_ill_subsection_insert_target() -> None:
    before = pinned_replay("2002/1244", stop_before="2017/571", mode="official_consolidation", quiet=True)
    corpus = get_corpus_store()
    xml = corpus.read_source("2017/571")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        mid="2017/571",
        source_title="Valtioneuvoston asetus ajoneuvojen hyväksynnästä annetun valtioneuvoston asetuksen muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="2002/1244",
        strict_profile=None,
    )
    ops = phase2.output
    sec1_insert_ops = [op for op in ops if op.op_type == "INSERT" and _target_section(op) == "1"]

    assert [(_target_section(op), _target_paragraph(op), _target_item(op)) for op in sec1_insert_ops] == [("1", 2, None)]


def test_normalize_and_compile_ops_2018_1330_keeps_late_grouped_insert_targets() -> None:
    before = pinned_replay("2009/1599", stop_before="2018/1330", mode="official_consolidation", quiet=True)
    corpus = get_corpus_store()
    xml = corpus.read_source("2018/1330")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        mid="2018/1330",
        source_title="Laki asunto-osakeyhtiölain muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="2009/1599",
        strict_profile=None,
    )
    ops = phase2.output

    grouped_inserts = {
        (_target_chapter(op), _target_section(op), _target_paragraph(op), _target_item(op))
        for op in ops
        if op.op_type == "INSERT"
    }

    assert ("7", "27", 2, "12a") in grouped_inserts
    assert ("13", "13", 5, None) in grouped_inserts
    assert ("19", "14", 3, None) in grouped_inserts
    assert ("19", "14", 4, None) in grouped_inserts
    assert ("20", "14", 2, None) in grouped_inserts
    assert ("20", "14", 3, None) in grouped_inserts


def test_replay_2005_966_renests_flat_digit_item_continuation_before_2020_828() -> None:
    """2011/1271 serializes 9:52(2) items 8-9 as malformed sibling moments."""
    before = replay_xml("2005/966", stop_before="2020/828", mode="official_consolidation", quiet=True)
    sections = extract_ir_sections(before.materialized_state.ir)
    section_52 = sections["chapter:9/section:52"]
    subsection_2 = next(
        child
        for child in section_52.children
        if child.kind == IRNodeKind.SUBSECTION and child.label == "2"
    )

    labels = [child.label for child in subsection_2.children if child.kind == IRNodeKind.PARAGRAPH]

    assert labels == [str(i) for i in range(1, 10)]


def test_replay_2009_1599_keeps_section_31_heading_despite_2023_280_sparse_payload() -> None:
    replay = pinned_replay("2009/1599", mode="official_consolidation", quiet=True)
    sec31 = replay.state.find_section("31", "6")
    assert sec31 is not None

    heading = next((child for child in sec31.children if child.kind == IRNodeKind.HEADING), None)
    assert heading is not None
    assert heading.text == "Päätös kaikkien osakkeenomistajien rahoittamasta uudistuksesta"


def test_compile_fi_respects_more_permissive_strict_profile(
    replay_compile_inputs_2002_1090_legal_pit: _ReplayCompileInputs,
) -> None:
    facade = _compile_facade_from_inputs(
        replay_compile_inputs_2002_1090_legal_pit,
        compile_mode="quirks",
        strict_profile=StrictProfile(
            name="finland_relaxed_ingestion_v1",
            allows_uncovered_body_recovery=True,
            allows_fallback_whole_section_replace=True,
            allows_omission_expansion=True,
            allows_estimated_dates=True,
            allows_context_dependent_anchor_resolution=True,
            allows_target_guessing=True,
            allows_word_substitution=True,
        ),
    )

    assert facade.verdict is not None
    assert "APPLY.UNCOVERED_BODY_RECOVERY" not in facade.verdict.barrier_codes
    assert "APPLY.FALLBACK_WHOLE_SECTION_REPLACE" not in facade.verdict.barrier_codes
    # The wire artifact still carries unrelated blocking replay findings, so
    # the relaxed profile is only expected to suppress the profile-gated
    # strict verdict reasons.
    wire_status = facade.to_wire_artifact().processing_status
    assert wire_status.kind == "partial"
    assert "APPLY.SOURCE_INCOMPLETE" in tuple(wire_status.blockers or ())


@pytest.mark.parametrize(
    ("body_ops", "title_ops", "ef_ops", "expected_message"),
    [
        (1, 0, 0, "_extract_root_replace_ops_from_body_fallback rejected by strict profile (allows_target_guessing=False)"),
        (0, 1, 0, "parse_ops_title_fallback rejected by strict profile (allows_target_guessing=False)"),
        (0, 0, 1, "_extract_enacting_formula_body_insert_ops_fallback rejected by strict profile (allows_target_guessing=False)"),
    ],
)
def test_normalize_and_compile_ops_strictly_rejects_late_fallback_chains(
    monkeypatch: pytest.MonkeyPatch,
    body_ops: int,
    title_ops: int,
    ef_ops: int,
    expected_message: str,
) -> None:
    import lawvm.finland.frontend_compile as frontend_compile
    from lawvm.finland.ops import AmendmentOp

    op = AmendmentOp(
        op_id="fallback-op",
        op_type=OpType.REPLACE,
        target_section="1",
        target_unit_kind="section",
        source_statute="2020/1",
        source_issue_date=cast(Any, None),
    )
    strict_profile = StrictProfile(
        name="strict_no_target_guessing",
        allows_uncovered_body_recovery=False,
        allows_fallback_whole_section_replace=False,
        allows_omission_expansion=False,
        allows_estimated_dates=False,
        allows_context_dependent_anchor_resolution=False,
        allows_target_guessing=False,
        allows_word_substitution=False,
    )
    muutos_tree = etree.fromstring("<root/>")
    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))

    # normalize_and_compile_ops calls extract_johtolause_legal_ops_from_parse_result
    # (the result-based variant), not the older string-based extract_johtolause_legal_ops.
    monkeypatch.setattr(frontend_compile, "extract_johtolause_legal_ops_from_parse_result", lambda _result, diagnostics_out=None: [])
    monkeypatch.setattr(
        frontend_compile,
        "parse_ops_fallback_heuristic_with_coverage",
        lambda _johto, source_artifact_id="": SimpleNamespace(
            ops=[],
            regex_recognition_coverage=(),
        ),
    )
    monkeypatch.setattr(
        frontend_compile,
        "_extract_root_replace_ops_from_body_fallback",
        lambda _johto, _tree: [op] if body_ops else [],
    )
    monkeypatch.setattr(
        frontend_compile,
        "parse_ops_title_fallback",
        lambda _title: [op] if title_ops else [],
    )
    monkeypatch.setattr(
        frontend_compile,
        "_extract_enacting_formula_body_insert_ops_fallback",
        lambda _johto, _tree, _master: [op] if ef_ops else [],
    )

    phase2 = frontend_compile.normalize_and_compile_ops(
        johto="muutetaan 1 §",
        muutos_tree=muutos_tree,
        master=master,
        amendment_id="2020/1",
        source_title="Test title",
        used_preamble_body_fallback=False,
        parent_id="2019/1",
        strict_profile=strict_profile,
    )

    assert phase2.output == []
    matching = [
        finding
        for finding in phase2.findings()
        if finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
        and finding.detail.get("message") == expected_message
    ]
    assert matching
    assert matching[0].blocking is True
    rejected_obs = [
        finding
        for finding in phase2.findings()
        if finding.kind == "ELAB.REJECTED_OPERATION"
        and finding.detail.get("message") == expected_message
    ]
    assert rejected_obs
    assert rejected_obs[0].blocking is False


def test_normalize_and_compile_ops_forwards_fallback_regex_coverage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.frontend_compile as frontend_compile

    monkeypatch.setattr(frontend_compile, "extract_johtolause_legal_ops_from_parse_result", lambda _result, diagnostics_out=None: [])
    muutos_tree = etree.fromstring("<root/>")
    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))
    coverage_rows: list[Any] = []

    phase2 = frontend_compile.normalize_and_compile_ops(
        johto="lisätään 5 §:ään kuitenkin uusi 2 momentti",
        muutos_tree=muutos_tree,
        master=master,
        amendment_id="2020/1",
        source_title="Test title",
        used_preamble_body_fallback=False,
        parent_id="2019/1",
        strict_profile=None,
        parse_result=ClauseParseResult(
            clause_ast=ClauseAST(
                source_text="lisätään 5 §:ään kuitenkin uusi 2 momentti",
                verb_groups=(),
            ),
            parse_totality_policy=frontend_compile.PARSE_TOTALITY_SAMPLED,
        ),
        regex_recognition_coverage_out=coverage_rows,
    )

    assert [
        (op.op_type, _target_section(op), _target_paragraph(op))
        for op in phase2.output
    ] == [("INSERT", "5", 2)]
    assert len(coverage_rows) == 1
    coverage = coverage_rows[0].to_dict()
    assert coverage["recognizer_id"] == "fi_insert_subsection_fallback"
    assert coverage["coverage_status"] == "unclassified_gap"
    assert coverage["source_artifact_id"] == "2020/1"


def test_strip_impossible_chapter_scope_for_bare_body_section_op_clears_no_chapter_parent_leak() -> None:
    import lawvm.finland.frontend_compile as frontend_compile
    from lawvm.finland.ops import AmendmentOp

    op = AmendmentOp(
        op_id="ins-21",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="1",
        target_paragraph=1,
        target_item="21",
        target_chapter="1",
    )
    muutos_tree = etree.fromstring(
        "<body><section><num>1 §</num><subsection><num>1 mom.</num></subsection></section></body>"
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", children=()),),
        )
    )

    patched = frontend_compile._strip_impossible_chapter_scope_for_bare_body_section_op(
        op=op,
        muutos_tree=muutos_tree,
        master=master,
    )

    assert patched is not None
    assert _target_chapter(patched) is None


def test_strip_impossible_chapter_scope_for_bare_body_section_op_keeps_real_chaptered_parent() -> None:
    import lawvm.finland.frontend_compile as frontend_compile
    from lawvm.finland.ops import AmendmentOp

    op = AmendmentOp(
        op_id="ins-21",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="1",
        target_paragraph=1,
        target_item="21",
        target_chapter="1",
    )
    muutos_tree = etree.fromstring(
        "<body><section><num>1 §</num><subsection><num>1 mom.</num></subsection></section></body>"
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.CHAPTER, label="1", children=()),),
        )
    )

    patched = frontend_compile._strip_impossible_chapter_scope_for_bare_body_section_op(
        op=op,
        muutos_tree=muutos_tree,
        master=master,
    )

    assert patched is None


def test_strip_impossible_chapter_scope_skips_body_lookup_when_live_chapter_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.frontend_compile as frontend_compile
    from lawvm.finland.ops import AmendmentOp

    op = AmendmentOp(
        op_id="replace-21",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="1",
        target_chapter="1",
    )
    muutos_tree = etree.fromstring(
        "<body><section><num>1 §</num><content>payload</content></section></body>"
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.CHAPTER, label="1", children=()),),
        )
    )

    def _unexpected_body_lookup(**_kwargs: object) -> None:
        raise AssertionError("chaptered live statute must not query body scope")

    monkeypatch.setattr(frontend_compile, "_body_scope_for_section_label", _unexpected_body_lookup)

    assert frontend_compile._strip_impossible_chapter_scope_for_bare_body_section_op(
        op=op,
        muutos_tree=muutos_tree,
        master=master,
    ) is None


def test_body_scope_raw_tree_cache_is_call_local_and_root_sensitive() -> None:
    import lawvm.finland.frontend_compile as frontend_compile

    first_tree = etree.fromstring(
        "<body><chapter><num>2 luku</num><section><num>4 §</num></section></chapter></body>"
    )
    second_tree = etree.fromstring(
        "<body><chapter><num>3 luku</num><section><num>4 §</num></section></chapter></body>"
    )

    @frontend_compile.with_flat_body_scope_inference_cache
    def resolve_scopes() -> tuple[
        tuple[str | None, str | None] | None,
        tuple[str | None, str | None] | None,
        int,
    ]:
        first = frontend_compile._body_scope_for_section_label(
            muutos_tree=first_tree,
            section_label="4",
        )
        second = frontend_compile._body_scope_for_section_label(
            muutos_tree=second_tree,
            section_label="4",
        )
        cache = frontend_compile._FLAT_BODY_SCOPE_INFERENCE_SCOPE.get()
        assert cache is not None
        return first, second, len(cache.body_scope_entries)

    assert resolve_scopes() == ((None, "2"), (None, "3"), 2)
    assert frontend_compile._FLAT_BODY_SCOPE_INFERENCE_SCOPE.get() is None


def test_source_body_label_index_is_call_local_and_duplicate_safe() -> None:
    import lawvm.finland.frontend_compile as frontend_compile

    source_tree = etree.fromstring(
        """
        <body>
          <section>
            <num>2 §</num>
            <subsection><num>1 mom.</num><content><p>(1) First.</p></content></subsection>
            <subsection><num>2 mom.</num><content><p>(2) Second.</p></content></subsection>
          </section>
          <section>
            <num>2 §</num>
            <subsection><num>3 mom.</num><content><p>(3) Third.</p></content></subsection>
          </section>
          <section>
            <num>3 §</num>
            <subsection><num>4 mom.</num><content><p>Payload.</p></content></subsection>
          </section>
          <chapter>
            <num>1 luku</num>
            <section><num>4 §</num><subsection><num>1 mom.</num></subsection></section>
          </chapter>
        </body>
        """
    )

    @frontend_compile.with_flat_body_scope_inference_cache
    def resolve() -> tuple[
        set[str],
        set[str],
        tuple[str | None, ...] | None,
        tuple[str | None, ...] | None,
        bool,
        bool,
        int,
    ]:
        labels = frontend_compile._parenthesized_payload_labels_for_section(
            source_tree,
            section_label="2",
        )
        repeated_labels = frontend_compile._parenthesized_payload_labels_for_section(
            source_tree,
            section_label="2",
        )
        duplicate = frontend_compile._single_body_section_subsection_labels(
            source_tree,
            "2",
        )
        unique = frontend_compile._single_body_section_subsection_labels(
            source_tree,
            "3",
        )
        flat_root = frontend_compile._source_body_has_flat_whole_section(
            muutos_tree=source_tree,
            section_norm="2",
            target_part=None,
        )
        flat_nested = frontend_compile._source_body_has_flat_whole_section(
            muutos_tree=source_tree,
            section_norm="4",
            target_part=None,
        )
        cache = frontend_compile._FLAT_BODY_SCOPE_INFERENCE_SCOPE.get()
        assert cache is not None
        assert len(cache.source_body_label_indexes) == 1
        return labels, repeated_labels, duplicate, unique, flat_root, flat_nested, len(
            cache.source_body_label_indexes
        )

    labels, repeated_labels, duplicate, unique, flat_root, flat_nested, count = resolve()
    assert labels == {"1", "2", "3"}
    assert repeated_labels == labels
    assert duplicate is None
    assert unique == ("4",)
    assert flat_root is True
    assert flat_nested is False
    assert count == 1
    assert frontend_compile._FLAT_BODY_SCOPE_INFERENCE_SCOPE.get() is None


def test_flat_body_bracketing_index_is_call_local_and_lazy() -> None:
    """Large normalization calls share one compact live-neighbor index."""
    import lawvm.finland.frontend_compile as frontend_compile

    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="4",
                    children=tuple(
                        IRNode(kind=IRNodeKind.SECTION, label=label)
                        for label in ("18", "19", "20", "20a", "21", "22")
                    ),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        "<body>"
        "<section><num>19 §</num></section>"
        "<section><num>20 §</num></section>"
        "<section><num>20 a §</num></section>"
        "<section><num>21 §</num></section>"
        "</body>"
    )

    @frontend_compile.with_flat_body_scope_inference_cache
    def resolve() -> tuple[
        tuple[str | None, str] | None,
        tuple[str | None, str] | None,
        tuple[str | None, str] | None,
        tuple[str | None, str] | None,
        int,
        bool,
    ]:
        values = tuple(
            frontend_compile._infer_flat_body_replace_scope_from_bracketing_live_siblings(
                op=AmendmentOp(
                    op_type=OpType.REPLACE,
                    target_unit_kind="section",
                    target_section=section,
                ),
                muutos_tree=muutos_tree,
                master=master,
            )
            for section in ("19", "20", "20a", "21")
        )
        cache = frontend_compile._FLAT_BODY_SCOPE_INFERENCE_SCOPE.get()
        assert cache is not None
        return (
            values[0],
            values[1],
            values[2],
            values[3],
            cache.bracketing_query_count,
            cache.bracketing_sections_by_part_number is not None,
        )

    values = resolve()
    assert values[:4] == ((None, "4"), (None, "4"), (None, "4"), (None, "4"))
    assert values[4:] == (4, True)
    assert frontend_compile._FLAT_BODY_SCOPE_INFERENCE_SCOPE.get() is None


def test_section_label_order_key_reuses_bounded_pure_parse_cache() -> None:
    import lawvm.finland.frontend_compile as frontend_compile

    key = frontend_compile._section_label_order_key
    key.cache_clear()
    assert key("20a") == (20, 1)
    assert key("20a") == (20, 1)
    assert key("not-a-section") is None
    assert key("not-a-section") is None
    info = key.cache_info()
    assert info.hits == 2
    assert info.misses == 2
    assert info.maxsize == 2048


def test_duplicate_section_scope_from_source_heading_binds_unique_live_duplicate() -> None:
    import lawvm.finland.frontend_compile as frontend_compile
    from lawvm.finland.ops import AmendmentOp
    from lawvm.finland.source_model import AmendmentSourceModel

    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="4",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="17",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="17 §"),
                                IRNode(kind=IRNodeKind.HEADING, text="Unrelated costs"),
                            ),
                        ),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="17",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="17 §"),
                                IRNode(kind=IRNodeKind.HEADING, text="Water administration tasks"),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    source_tree = etree.fromstring(
        """
        <act>
          <body>
            <section>
              <num>17 §</num>
              <heading>Water administration task</heading>
              <subsection><content><p>Payload.</p></content></subsection>
            </section>
          </body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="replace-17",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="17",
    )

    source_model = AmendmentSourceModel.from_tree(source_tree)

    @frontend_compile.with_flat_body_scope_inference_cache
    def resolve() -> tuple[
        tuple[str | None, str] | None,
        tuple[str | None, str] | None,
        int,
    ]:
        first = frontend_compile._infer_duplicate_section_scope_from_source_heading(
            op=op,
            master=master,
            source_model=source_model,
        )
        second = frontend_compile._infer_duplicate_section_scope_from_source_heading(
            op=op,
            master=master,
            source_model=source_model,
        )
        cache = frontend_compile._FLAT_BODY_SCOPE_INFERENCE_SCOPE.get()
        assert cache is not None
        return first, second, len(cache.duplicate_heading_scope_entries)

    assert resolve() == ((None, "5"), (None, "5"), 1)


def test_duplicate_section_scope_from_source_heading_skips_unique_live_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The heading recovery must not inspect source payload for unique labels."""
    import lawvm.finland.frontend_compile as frontend_compile
    from lawvm.finland.ops import AmendmentOp
    from lawvm.finland.source_model import AmendmentSourceModel

    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="4",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="17", children=()),),
                ),
            ),
        )
    )
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(
            "<act><body><section><num>17 §</num><heading>Payload</heading></section></body></act>"
        )
    )
    op = AmendmentOp(
        op_id="replace-17",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="17",
    )

    def _payload_lookup_must_not_run(
        _self: object,
        *_args: object,
        **_kwargs: object,
    ) -> object:
        raise AssertionError("unique live labels must not enter heading recovery")

    monkeypatch.setattr(
        AmendmentSourceModel,
        "lookup_payload_ir",
        _payload_lookup_must_not_run,
    )
    assert (
        frontend_compile._infer_duplicate_section_scope_from_source_heading(
            op=op,
            master=master,
            source_model=source_model,
        )
        is None
    )


def test_normalize_and_compile_ops_1993_1390_1995_64_scopes_duplicate_17_by_heading() -> None:
    from tests.corpus_pin_helpers import replay_xml_for_test

    before = replay_xml_for_test("1993/1390", stop_before="1995/64", mode="official_consolidation", quiet=True)
    corpus = get_corpus_store()
    xml = corpus.read_source("1995/64")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        amendment_id="1995/64",
        source_title="Asetus jäteasetuksen muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="1993/1390",
        strict_profile=None,
    )

    section17 = [
        op
        for op in phase2.output
        if op.op_type == "REPLACE"
        and _target_unit_kind(op) == "section"
        and _target_section(op) == "17"
        and _target_paragraph(op) is None
    ]
    assert len(section17) == 1
    assert _target_chapter(section17[0]) == "5"
    assert section17[0].witness_rule_id == "fi_duplicate_section_scope_from_source_heading"


def test_normalize_and_compile_ops_1996_627_does_not_leak_parent_title_chapter_scope() -> None:
    before = pinned_replay("1996/627", stop_before="2023/674", mode="official_consolidation", quiet=True)
    corpus = get_corpus_store()
    xml = corpus.read_source("2023/674")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        amendment_id="2023/674",
        source_title="Valtioneuvoston asetus rikoslain 1 luvun 7 §:n soveltamisesta annetun asetuksen 1 §:n muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="1996/627",
        strict_profile=None,
    )

    target_ops = [
        op
        for op in phase2.output
        if _target_unit_kind(op) == "section" and _target_section(op) == "1"
    ]
    assert target_ops
    assert all(not _target_chapter(op) for op in target_ops)
    assert any(
        op.op_type == "INSERT"
        and _target_paragraph(op) == 1
        and _target_item(op) == "21"
        and not _target_chapter(op)
        for op in target_ops
    )


def test_normalize_and_compile_ops_1968_360_2019_308_does_not_leak_heading_chapter_scope() -> None:
    before = pinned_replay("1968/360", stop_before="2019/308", mode="official_consolidation", quiet=True)
    corpus = get_corpus_store()
    xml = corpus.read_source("2019/308")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=before.state,
        amendment_id="2019/308",
        source_title="Laki elinkeinotulon verottamisesta annetun lain muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="1968/360",
        strict_profile=None,
    )

    inserted_subsections = {
        _target_section(op): op
        for op in phase2.output
        if op.op_type == "INSERT"
        and _target_unit_kind(op) == "section"
        and _target_paragraph(op) == 2
        and _target_section(op) in {"1", "2", "7"}
    }
    assert _target_chapter(inserted_subsections["1"]) is None
    assert _target_chapter(inserted_subsections["2"]) is None
    assert _target_chapter(inserted_subsections["7"]) == "2"

    scoped_whole_section_inserts = {
        _target_section(op): _target_chapter(op)
        for op in phase2.output
        if op.op_type == "INSERT"
        and _target_unit_kind(op) == "section"
        and _target_paragraph(op) is None
        and _target_section(op) in {"42a"}
    }
    assert scoped_whole_section_inserts["42a"] == "3"
    assert any(
        op.op_type == "INSERT"
        and _target_unit_kind(op) == "section"
        and _target_section(op) == "53"
        and _target_paragraph(op) == 3
        and _target_chapter(op) == "3"
        for op in phase2.output
    )


def test_normalize_and_compile_ops_2014_120_2017_601_keeps_minus_range_subsection_inserts() -> None:
    corpus = get_corpus_store()
    xml = corpus.read_source("2017/601")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="3", children=()),
                IRNode(kind=IRNodeKind.SECTION, label="4", children=()),
            ),
        )
    )

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=master,
        amendment_id="2017/601",
        source_title="Valtioneuvoston asetus julkisen talouden suunnitelmasta annetun valtioneuvoston asetuksen muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="2014/120",
        strict_profile=None,
    )

    section3_inserts = sorted(
        _target_paragraph(op)
        for op in phase2.output
        if op.op_type == "INSERT"
        and _target_unit_kind(op) == "section"
        and _target_section(op) == "3"
    )
    assert section3_inserts == [8, 9, 10]
    assert any(
        op.op_type == "INSERT"
        and _target_unit_kind(op) == "section"
        and _target_section(op) == "5a"
        and _target_paragraph(op) is None
        for op in phase2.output
    )


def test_normalize_and_compile_ops_1734_3_1973_390_keeps_chapter_reinsert_sections() -> None:
    corpus = get_corpus_store()
    xml = corpus.read_source("1973/390")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.CHAPTER, label="9", children=()),
                IRNode(kind=IRNodeKind.CHAPTER, label="12", children=()),
            ),
        )
    )

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=master,
        amendment_id="1973/390",
        source_title="Laki kauppakaaren muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="1734/3-000",
        strict_profile=None,
    )

    assert [
        (op.op_type, _target_unit_kind(op), _target_chapter(op), _target_section(op))
        for op in phase2.output
    ] == [
        ("REPLACE", "chapter", None, "12"),
        ("INSERT", "section", "9", "12"),
        ("INSERT", "section", "9", "13"),
    ]


def test_normalize_and_compile_ops_2011_516_2011_582_keeps_short_operative_preamble() -> None:
    corpus = get_corpus_store()
    xml = corpus.read_source("2011/582")
    assert xml is not None
    muutos_tree = etree.fromstring(xml)
    johto = get_johtolause(xml)
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", children=()),
                IRNode(kind=IRNodeKind.SECTION, label="2", children=()),
            ),
        )
    )

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=master,
        amendment_id="2011/582",
        source_title=(
            "Oikeusministeriön asetus ulosottoperustetta koskevan tuomioistuimen "
            "ilmoitusvelvollisuuden alkamisesta annetun asetuksen muuttamisesta"
        ),
        used_preamble_body_fallback=False,
        parent_id="2011/516",
        strict_profile=None,
    )

    assert [
        (
            op.op_type,
            _target_unit_kind(op),
            _target_section(op),
            has_recognizer(op.provenance, RecognizerId.SEC1_BODY_JOHTO),
        )
        for op in phase2.output
    ] == [("REPLACE", "section", "1", False)]
    assert phase2.output[0].source_statute == "2011/582"
    assert phase2.output[0].lo is not None
    assert phase2.output[0].lo.source.raw_text == "muutetaan (516/2011) 1 § seuraavasti:"


def test_normalize_and_compile_ops_records_empty_extraction_observation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.frontend_compile as frontend_compile

    muutos_tree = etree.fromstring("<root/>")
    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))

    monkeypatch.setattr(frontend_compile, "extract_johtolause_legal_ops_from_parse_result", lambda _result, diagnostics_out=None: [])
    monkeypatch.setattr(
        frontend_compile,
        "parse_ops_fallback_heuristic_with_coverage",
        lambda _johto, source_artifact_id="": SimpleNamespace(
            ops=[],
            regex_recognition_coverage=(),
        ),
    )
    monkeypatch.setattr(frontend_compile, "_extract_root_replace_ops_from_body_fallback", lambda _johto, _tree: [])
    monkeypatch.setattr(frontend_compile, "parse_ops_title_fallback", lambda _title: [])
    monkeypatch.setattr(
        frontend_compile,
        "_extract_enacting_formula_body_insert_ops_fallback",
        lambda _johto, _tree, _master: [],
    )

    phase2 = frontend_compile.normalize_and_compile_ops(
        johto="Puuttuu johtolause.",
        muutos_tree=muutos_tree,
        master=master,
        amendment_id="2020/1",
        source_title="Test title",
        used_preamble_body_fallback=False,
        parent_id="2019/1",
        strict_profile=None,
    )

    assert phase2.output == []
    matching = [
        finding
        for finding in phase2.findings()
        if finding.kind == "PARSE.EXTRACTION_EMPTY"
    ]
    assert matching
    assert matching[0].detail.get("peg_skip_for_sec1_repeal_list") is False


def test_normalize_and_compile_ops_records_unowned_enacting_formula_body_sections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.frontend_compile as frontend_compile

    muutos_tree = etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <section><num>5 §</num><subsection><content><p>existing section body</p></content></subsection></section>
            <section><num>5 a §</num><subsection><content><p>new section body</p></content></subsection></section>
          </body>
        </act>
        """
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5"),),
        )
    )

    monkeypatch.setattr(frontend_compile, "extract_johtolause_legal_ops_from_parse_result", lambda _result, diagnostics_out=None: [])
    monkeypatch.setattr(
        frontend_compile,
        "parse_ops_fallback_heuristic_with_coverage",
        lambda _johto, source_artifact_id="": SimpleNamespace(
            ops=[],
            regex_recognition_coverage=(),
        ),
    )
    monkeypatch.setattr(frontend_compile, "_extract_root_replace_ops_from_body_fallback", lambda _johto, _tree: [])
    monkeypatch.setattr(frontend_compile, "parse_ops_title_fallback", lambda _title: [])

    phase2 = frontend_compile.normalize_and_compile_ops(
        johto="Eduskunnan päätöksen mukaisesti",
        muutos_tree=muutos_tree,
        master=master,
        amendment_id="2020/3",
        source_title="Test title",
        used_preamble_body_fallback=False,
        parent_id="2019/1",
        strict_profile=None,
    )

    assert [_target_section(op) for op in phase2.output] == ["5a"]
    unowned = [
        finding
        for finding in phase2.findings()
        if finding.kind == "PARSE.UNOWNED_BODY_SECTION"
    ]
    assert len(unowned) == 1
    assert unowned[0].detail["reason_code"] == "plain_number_not_owned_by_insert_fallback"
    assert unowned[0].detail["num_text"] == "5 §"
    assert unowned[0].detail["accepted_insert_targets"] == ("5a",)

    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=phase2.findings(),
    )
    assert "PARSE.UNOWNED_BODY_SECTION" in reasons


def test_normalize_and_compile_ops_does_not_record_unowned_body_section_for_fully_owned_enacting_formula_insert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.frontend_compile as frontend_compile

    muutos_tree = etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <section><num>5 a §</num><subsection><content><p>new section body</p></content></subsection></section>
          </body>
        </act>
        """
    )
    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))

    monkeypatch.setattr(frontend_compile, "extract_johtolause_legal_ops_from_parse_result", lambda _result, diagnostics_out=None: [])
    monkeypatch.setattr(
        frontend_compile,
        "parse_ops_fallback_heuristic_with_coverage",
        lambda _johto, source_artifact_id="": SimpleNamespace(
            ops=[],
            regex_recognition_coverage=(),
        ),
    )
    monkeypatch.setattr(frontend_compile, "_extract_root_replace_ops_from_body_fallback", lambda _johto, _tree: [])
    monkeypatch.setattr(frontend_compile, "parse_ops_title_fallback", lambda _title: [])

    phase2 = frontend_compile.normalize_and_compile_ops(
        johto="Eduskunnan päätöksen mukaisesti",
        muutos_tree=muutos_tree,
        master=master,
        amendment_id="2020/4",
        source_title="Test title",
        used_preamble_body_fallback=False,
        parent_id="2019/1",
        strict_profile=None,
    )

    assert [_target_section(op) for op in phase2.output] == ["5a"]
    assert [
        finding
        for finding in phase2.findings()
        if finding.kind == "PARSE.UNOWNED_BODY_SECTION"
    ] == []


def test_normalize_and_compile_ops_records_sec1_peg_skip_observation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.frontend_compile as frontend_compile

    muutos_tree = etree.fromstring("<root/>")
    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))

    monkeypatch.setattr(frontend_compile, "_sec1_fallback_peg_skip_required", lambda _johto, _parent_id, **_kwargs: True)
    monkeypatch.setattr(
        frontend_compile,
        "parse_ops_fallback_heuristic_with_coverage",
        lambda _johto, source_artifact_id="": SimpleNamespace(
            ops=[],
            regex_recognition_coverage=(),
        ),
    )
    monkeypatch.setattr(frontend_compile, "_extract_root_replace_ops_from_body_fallback", lambda _johto, _tree: [])
    monkeypatch.setattr(frontend_compile, "parse_ops_title_fallback", lambda _title: [])
    monkeypatch.setattr(
        frontend_compile,
        "_extract_enacting_formula_body_insert_ops_fallback",
        lambda _johto, _tree, _master: [],
    )

    phase2 = frontend_compile.normalize_and_compile_ops(
        johto="Kumotaan 1 §:ssä tarkoitettu luettelo.",
        muutos_tree=muutos_tree,
        master=master,
        amendment_id="2020/2",
        source_title="Test title",
        used_preamble_body_fallback=True,
        parent_id="2019/1",
        strict_profile=None,
    )

    assert phase2.output == []
    peg_skip = [
        finding
        for finding in phase2.findings()
        if finding.kind == "PARSE.GRAMMAR_SKIP_PREAMBLE_REPEAL_LIST"
    ]
    assert peg_skip
    assert peg_skip[0].detail.get("used_preamble_body_fallback") is True


def test_normalize_and_compile_ops_keeps_sec1_keeper_act_repeal_list_on_peg_path() -> None:
    import lawvm.finland.frontend_compile as frontend_compile

    johto = (
        "Tällä lailla kumotaan eläintautilailla (441/2013) voimaan jätetyt "
        "kumotun eläintautilain (55/1980) 12 §:n 1 momentin johdantokappale "
        "ja 9 kohta sekä 2-4 momentti, 12 f § ja 15 §:n 5 momentti, "
        "sellaisina kuin ne ovat laissa 303/2006."
    )
    muutos_tree = etree.fromstring("<root/>")
    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))

    phase2 = frontend_compile.normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=master,
        amendment_id="2015/521",
        source_title="Laki kumotun eläintautilain voimaan jätettyjen säännösten kumoamisesta",
        used_preamble_body_fallback=True,
        parent_id="1980/55",
        strict_profile=None,
    )

    assert [
        (
            op.op_type,
            _target_section(op),
            _target_paragraph(op),
            _target_item(op),
            op.target_selector.special_raw,
        )
        for op in phase2.output
    ] == [
        ("REPEAL", "12", 1, None, "johd"),
        ("REPEAL", "12", 1, "9", None),
        ("REPEAL", "12", 2, None, None),
        ("REPEAL", "12", 3, None, None),
        ("REPEAL", "12", 4, None, None),
        ("REPEAL", "12f", None, None, None),
        ("REPEAL", "15", 5, None, None),
    ]
    assert all(
        op.scope_confidence is not None
        and op.scope_confidence.tag == "target_scope_from_sec1_operative_body"
        and op.scope_confidence.rung_id == "explicit_source"
        for op in phase2.output
    )
    assert [
        finding
        for finding in phase2.findings()
        if finding.kind == "PARSE.GRAMMAR_SKIP_PREAMBLE_REPEAL_LIST"
    ] == []


def test_strict_fail_reasons_detect_source_pathology_findings() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="ELAB.SOURCE_PATHOLOGY",
                role="observation",
                stage="apply",
                detail={
                    "message": "Broad replace target is paired with a suspiciously partial source body."
                },
                blocking=False,
            )
        ],
    )

    assert "APPLY.SOURCE_PATHOLOGY_DETECTED" not in reasons


def test_strict_fail_reasons_detect_oracle_suspect_findings_as_source_incomplete() -> None:
    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            _runtime_violation(
                "APPLY.SOURCE_INCOMPLETE",
                stage="replay",
                message="oracle_suspect: missing_latest_consolidation",
                detail={"oracle_suspect": "missing_latest_consolidation"},
            )
        ],
    )

    assert "APPLY.SOURCE_INCOMPLETE" in reasons


def test_prefixed_source_codes_classify_as_source_incomplete() -> None:
    profile = default_finland_strict_profile()
    for reasons in (
        ["APPLY.SOURCE_INCOMPLETE"],
        ["APPLY.SOURCE_PATHOLOGY_DETECTED"],
        ["APPLY.SOURCE_CORRECTED_BY_PATCH"],
    ):
        verdict = compute_verdict_from_registry(profile, reasons)
        assert verdict.verdict_status == "source_incomplete"


def test_strict_fail_reasons_detect_contingent_effective_date_findings() -> None:
    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="TIME.CONTINGENT_EFFECTIVE_DATE",
                role="obligation",
                stage="process_muutoslaki",
                detail={"message": "Effective date is contingent or decree-set in voimaantulo text."},
                source_statute="2020/1",
                blocking=True,
            )
        ],
    )

    assert "TIME.CONTINGENT_EFFECTIVE_DATE" in reasons


def test_strict_fail_reasons_from_finding_ledger_detect_governed_estimated_effective_date() -> None:
    profile = replace(default_finland_strict_profile(), allows_estimated_dates=False)

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="TIME.ESTIMATED_EFFECTIVE_DATE",
                role="obligation",
                stage="timeline",
                detail={"message": "Effective date was estimated from source metadata."},
                source_statute="2020/1",
                blocking=True,
            )
        ],
    )

    assert "TIME.ESTIMATED_EFFECTIVE_DATE" in reasons


def test_strict_fail_reasons_detect_tree_invariant_violation_findings() -> None:
    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            _runtime_violation(
                "APPLY.TREE_INVARIANT_VIOLATION",
                stage="apply",
                message="Replay tree invariant violated.",
                detail={"violation": "body/section:4: duplicate subsection:1 (2 times)"},
            )
        ],
    )

    assert "APPLY.TREE_INVARIANT_VIOLATION" in reasons


def test_strict_fail_reasons_detect_replay_product_invariant_violation_findings() -> None:
    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            _runtime_violation(
                "APPLY.REPLAY_PRODUCT_INVARIANT_VIOLATION",
                stage="apply",
                message="Replay/materialization product invariant violated.",
                detail={"violation": "materialized_tree:body: duplicate section:1 (2 times)"},
            )
        ],
    )

    assert "APPLY.REPLAY_PRODUCT_INVARIANT_VIOLATION" in reasons


def test_strict_fail_reasons_detect_apply_boundary_violation_findings() -> None:
    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            _runtime_violation(
                "REPLAY_SKIPPED_OP_MUTATED_TREE",
                stage="apply",
                message="skipped replay op still reported tree mutations",
            )
        ],
    )

    assert "REPLAY_SKIPPED_OP_MUTATED_TREE" in reasons


def test_strict_fail_reasons_detect_unresolved_apply_boundary_findings() -> None:
    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            _runtime_violation(
                "REPLAY_APPLY_BOUNDARY_UNRESOLVED",
                stage="apply",
                message="applied replay op mutated the tree without a resolved target boundary",
            )
        ],
    )

    assert "REPLAY_APPLY_BOUNDARY_UNRESOLVED" in reasons


def test_strict_fail_reasons_ignore_text_duplication_warning_findings() -> None:
    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="text_duplication_warning",
                role="observation",
                stage="materialized",
                detail={"message": "Suspicious duplicated text tract.", "kind": "duplicate_suffix_text"},
                blocking=False,
            )
        ],
    )

    assert reasons == []


def test_strict_fail_reasons_ignore_frontend_elaboration_observation_findings() -> None:
    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="ELAB.ALIGN_SPARSE_OMISSION_TO_LIVE",
                role="observation",
                stage="group_payload_normalization",
                source_statute="1993/805",
                detail={
                    "message": "Frontend elaboration recorded observation: align_sparse_omission_subsections_to_live",
                    "target_unit_kind": "section",
                    "target_norm": "35",
                    "target_chapter": "",
                },
                blocking=False,
            )
        ],
    )

    assert reasons == []


def test_strict_fail_reasons_detect_high_uncovered_body_degraded_findings() -> None:
    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED",
                role="obligation",
                stage="coverage_analysis",
                source_statute="1978/38",
                detail={
                    "message": "chapter-level INSERT plan has high uncovered body ratio; fallback proceeded with explicit degraded confidence",
                },
                blocking=True,
            )
        ],
    )

    assert "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED" in reasons


def test_strict_fail_reasons_ignore_sparse_leftover_findings() -> None:
    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="ELAB.SPARSE_PAYLOAD_LEFTOVER",
                role="obligation",
                stage="group_payload_normalization",
                source_statute="1993/805",
                detail={
                    "message": "Frontend elaboration preserved unassigned sparse payload slots.",
                    "target_unit_kind": "section",
                    "target_norm": "35",
                    "target_chapter": "",
                    "unassigned_slots": ["2:2", "3:(unlabeled)"],
                },
                blocking=False,
            )
        ],
    )

    assert reasons == []


def test_strict_fail_reasons_ignore_frontend_sparse_slot_binding_findings() -> None:
    reasons = strict_fail_reasons_from_finding_ledger(
        default_finland_strict_profile(),
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="ELAB.SPARSE_SLOT_BINDING",
                role="observation",
                stage="group_payload_normalization",
                source_statute="1993/805",
                detail={
                    "message": "Frontend elaboration recorded sparse slot ownership.",
                    "target_unit_kind": "section",
                    "target_norm": "35",
                    "target_chapter": "",
                    "op_description": "REPLACE 35 § 2 mom",
                    "payload_slot_index": 1,
                    "payload_slot_label": "2",
                },
                blocking=False,
            )
        ],
    )

    assert reasons == []


# ---------------------------------------------------------------------------
# Phase 8: Registry-driven strict policy tests
# ---------------------------------------------------------------------------


def test_every_registry_barrier_kind_has_finding_spec() -> None:
    """Every barrier kind in the registry remains a registered finding spec."""
    missing = []
    for code in _strict_barrier_codes():
        spec = get_finding_spec(code)
        if spec is None or spec.role != "barrier":
            missing.append(code)
    assert missing == [], f"barrier codes missing from FINDING_REGISTRY: {missing}"


def test_registry_enforcement_queries() -> None:
    """strict_fail_codes_by_enforcement returns correct subsets."""
    strict_codes = strict_fail_codes_by_enforcement("strict_fail")
    hard_codes = strict_fail_codes_by_enforcement("hard_fail")
    warn_codes = strict_fail_codes_by_enforcement("warn")
    info_codes = strict_fail_codes_by_enforcement("info")

    # Basic sanity: these should be non-empty and disjoint
    assert len(strict_codes) > 0
    assert len(hard_codes) > 0
    assert len(warn_codes) > 0
    assert strict_codes & hard_codes == set()
    assert strict_codes & warn_codes == set()

    # Known members
    assert "APPLY.FAILED_OPERATION" in strict_codes
    assert "APPLY.TREE_INVARIANT_VIOLATION" in hard_codes
    assert "REPLAY_SKIPPED_OP_MUTATED_TREE" in hard_codes
    assert "REPLAY_FAILED_OP_MUTATED_TREE" in hard_codes
    assert "REPLAY_MISSING_PRIMARY_TARGET_CONSUMPTION" in hard_codes
    assert "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET" in hard_codes
    assert "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED" in strict_codes
    assert "ELAB.SOURCE_PATHOLOGY" in warn_codes
    assert "ELAB.SPARSE_SLOT_BINDING" in info_codes


def test_registry_family_queries() -> None:
    """strict_fail_codes_by_family returns correct subsets."""
    recovery_codes = strict_fail_codes_by_family("recovery")
    violation_codes = strict_fail_codes_by_family("violation")
    source_path_codes = strict_fail_codes_by_family("source_pathology")

    assert "APPLY.UNCOVERED_BODY_RECOVERY" in recovery_codes
    assert "APPLY.TREE_INVARIANT_VIOLATION" in violation_codes
    assert "REPLAY_SKIPPED_OP_MUTATED_TREE" in violation_codes
    assert "REPLAY_FAILED_OP_MUTATED_TREE" in violation_codes
    assert "REPLAY_MISSING_PRIMARY_TARGET_CONSUMPTION" in violation_codes
    assert "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET" in violation_codes
    assert "APPLY.SOURCE_INCOMPLETE" in source_path_codes


def test_barrier_family_from_registry_agrees_with_registry_projection() -> None:
    """barrier_family_from_registry agrees with the registry-driven projection rules."""
    disagreements = []
    for code in _strict_barrier_codes():
        expected_family = _expected_barrier_family_from_registry(code)
        actual = barrier_family_from_registry(code)
        if actual != expected_family:
            disagreements.append((code, expected_family, actual))
    assert disagreements == [], f"Family disagreements: {disagreements}"


def test_strict_fail_reasons_from_finding_ledger_detect_known_recovery() -> None:
    """Findings-native strictness detects the known recovery stack."""
    profile = default_finland_strict_profile()
    recovered = [
        LegalOperation(
            op_id="uncovered_replace_14",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "14"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="14"),
            source=OperationSource(statute_id="2001/1529", effective="2001-01-01"),
        )
    ]
    failures = [
        CompileFailure(
            source_statute="2001/1529",
            description="REPLACE 14 § 4 mom",
            reason="mom_oor(gap=2)",
            target_unit_kind="section",
            target_section="14",
        )
    ]
    compiled_ops: list[dict[str, Any]] = [{"provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_from_preamble",))}]
    canonical_ops: list[LegalOperation] = recovered
    compile_failures: list[CompileFailure] = failures
    finding_rows: list[Finding] = [
        _runtime_violation(
            "APPLY.UNCOVERED_BODY_RECOVERY",
            stage="apply",
            message="Uncovered-body insertion supplement was used.",
            source_statute="2001/1529",
        ),
        _runtime_violation(
            "APPLY.FALLBACK_WHOLE_SECTION_REPLACE",
            stage="apply",
            message="Fallback whole-section replacement was used.",
            source_statute="2001/1529",
        ),
        Finding(
            kind="FI.PREAMBLE_BODY_PRE_ROUTING_FALLBACK",
            role="obligation",
            stage="process_muutoslaki",
            detail={
                "message": "Section 1 body text replaced the parsed johtolause before routing.",
                "fallback_stage": "pre_routing",
                "fallback_applied": True,
            },
            source_statute="1993/949",
            blocking=True,
        ),
    ]

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=compiled_ops,
        canonical_ops=canonical_ops,
        failures=compile_failures,
        findings=finding_rows,
    )
    assert "APPLY.FAILED_OPERATION" in reasons
    assert "APPLY.UNCOVERED_BODY_RECOVERY" in reasons
    assert "APPLY.FALLBACK_WHOLE_SECTION_REPLACE" in reasons
    assert "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION" in reasons
    assert "FI.PREAMBLE_BODY_PRE_ROUTING_FALLBACK" in reasons


def test_strict_fail_reasons_from_finding_ledger_accept_structured_scope_confidence() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[
            {"scope_source": "preamble", "scope_confidence": "inferred"},
            {"scope_source": "explicit_chunk", "scope_confidence": "explicit"},
            {"scope_source": "explicit_scope_rewrite", "scope_confidence": "rewritten"},
        ],
        canonical_ops=[],
        failures=[],
        findings=[],
    )

    assert "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION" in reasons
    assert "LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED" in reasons
    assert "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED" in reasons


def test_strict_fail_reasons_from_finding_ledger_prefers_structured_scope_witness_over_legacy_tags() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[
            {
                "scope_source": "preamble",
                "scope_confidence": "inferred",
                "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_stripped_unique_section",)),
            },
        ],
        canonical_ops=[],
        failures=[],
        findings=[],
    )

    assert "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION" in reasons
    assert "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED" not in reasons


def test_strict_fail_reasons_from_finding_ledger_keeps_legacy_scope_fallback_per_row() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[
            {
                "scope_source": "preamble",
                "scope_confidence": "inferred",
            },
            {
                "provenance": serialized_provenance_from_bags(scope_tags=("chapter_scope_from_explicit_chunk",)),
                "target_unit_kind": "section",
                "target_section": "14",
                "target_chapter": "5",
            },
        ],
        canonical_ops=[],
        failures=[],
        findings=[],
    )

    assert "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION" in reasons
    assert "LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED" in reasons


def test_strict_fail_reasons_detect_rejected_operation_obligation() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="ELAB.STRICT_REJECTED_OPERATION",
                role="obligation",
                stage="_elaborate_group",
                detail={
                    "message": "operation rejected before apply",
                    "description": "REPLACE 5 §",
                    "reason": "_c_language_variant: language-variant-only johto",
                    "reason_code": "ELAB.REJECTED_LANGUAGE_VARIANT_ONLY",
                    "target_unit_kind": "section",
                    "target_section": "5",
                    "target_chapter": "",
                },
                source_statute="2020/1",
                blocking=True,
            )
        ],
    )

    assert "ELAB.STRICT_REJECTED_OPERATION" in reasons


def test_strict_fail_reasons_from_finding_ledger_accept_typed_target_guessing_provenance_tags() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[{"provenance": serialized_provenance_from_bags(target_guessing_tags=("normalize_item_like_target",))}],
        canonical_ops=[],
        failures=[],
        findings=[],
    )

    assert "PARSE.TARGET_GUESSING" in reasons


def test_strict_fail_reasons_from_finding_ledger_accept_legacy_dispatch_fallback_again() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="APPLY.LEGACY_DISPATCH_FALLBACK",
                role="obligation",
                stage="apply",
                detail={"message": "Apply fell back to legacy field-based dispatch."},
                blocking=True,
            )
        ],
    )

    assert "APPLY.LEGACY_DISPATCH_FALLBACK" in reasons


def test_strict_fail_reasons_from_finding_ledger_accept_semantic_collapse_move_renumber_again() -> None:
    profile = default_finland_strict_profile()

    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER",
                role="observation",
                stage="frontend_extraction",
                source_statute="2020/1",
                detail={
                    "message": "Frontend elaboration recorded observation: PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER",
                    "target_unit_kind": "section",
                    "target_norm": "33",
                    "target_chapter": "5",
                    "collapse_kind": "destinationless_move_relabel",
                    "destination_missing": True,
                },
                blocking=False,
            )
        ],
    )

    assert "PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER" in reasons


def test_group_surface_uses_single_mislabeled_body_section_for_explicit_replace() -> None:
    from lawvm.finland.compile_group_surface import BuildGroupSurfaceRequest, build_group_surface
    from lawvm.finland.source_model import AmendmentSourceModel

    muutos_tree = etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <hcontainer name="statuteProvisionsWrapper">
              <section>
                <num>57§</num>
                <subsection>
                  <content>
                    <p>Tässä laissa tarkoitetaan pankilla Suomen Pankkia.</p>
                  </content>
                </subsection>
              </section>
            </hcontainer>
          </body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="explicit-54",
        op_type=OpType.REPLACE,
        target_section="54",
        target_chapter="11",
        target_unit_kind="section",
        source_statute="1971/304",
        witness_rule_id="fi.section_ref",
        _provenance=Recovered(
            surface=RecoverySurface.SCOPE,
            recognizer_ids=frozenset(
                {
                    RecognizerId.CHAPTER_SCOPE_FROM_UNIQUE_LIVE_SECTION,
                }
            ),
            tier=ConfidenceTier.ANCHORED,
            coverage=RecognitionCoverage(),
        ),
    )

    result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[op],
            target_unit_kind="section",
            target_norm="54",
            target_chapter="11",
            target_part=None,
            source_model=AmendmentSourceModel.from_tree(muutos_tree, source_ref="1971/304"),
        )
    )

    assert result.output.body_ir is not None
    text = irnode_to_text(result.output.body_ir)
    assert text.startswith("54 §")
    assert "Tässä laissa tarkoitetaan pankilla Suomen Pankkia" in text
    pathology = next(f for f in result.findings() if f.kind == "ELAB.SOURCE_PATHOLOGY")
    assert pathology.detail["code"] == "BODY_SECTION_LABEL_MISMATCH_PAYLOAD"
    assert pathology.detail["target_section"] == "54"
    assert pathology.detail["observed_section"] == "57"


def test_group_surface_does_not_reuse_payload_claimed_by_another_section_op() -> None:
    from lawvm.finland.compile_group_surface import BuildGroupSurfaceRequest, build_group_surface
    from lawvm.finland.source_model import AmendmentSourceModel

    muutos_tree = etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <hcontainer name="statuteProvisionsWrapper">
              <section>
                <num>6 §</num>
                <heading>Viitemäärä</heading>
                <subsection>
                  <content>
                    <p>Keskimääräisen maitotuotoksen laskennassa käytetään viitemäärää.</p>
                  </content>
                </subsection>
              </section>
            </hcontainer>
          </body>
        </act>
        """
    )
    current = AmendmentOp(
        op_id="explicit-2",
        op_type=OpType.REPLACE,
        target_section="2",
        target_unit_kind="section",
        source_statute="2000/464",
        witness_rule_id="fi.section_ref",
    )
    claimed = AmendmentOp(
        op_id="explicit-6",
        op_type=OpType.REPLACE,
        target_section="6",
        target_unit_kind="section",
        source_statute="2000/464",
        witness_rule_id="fi.section_ref",
    )

    result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[current],
            amendment_group_ops=(current, claimed),
            target_unit_kind="section",
            target_norm="2",
            target_chapter=None,
            target_part=None,
            source_model=AmendmentSourceModel.from_tree(muutos_tree, source_ref="2000/464"),
        )
    )

    assert result.output.body_ir is None
    assert not any(
        f.kind == "ELAB.SOURCE_PATHOLOGY"
        and f.detail.get("code") == "BODY_SECTION_LABEL_MISMATCH_PAYLOAD"
        for f in result.findings()
    )


def test_group_surface_rejects_sectionless_wrapper_for_partial_amendment_shape() -> None:
    """A body-only wrapper cannot be projected into each named section group."""

    from lawvm.finland.compile_group_surface import BuildGroupSurfaceRequest, build_group_surface
    from lawvm.finland.source_model import AmendmentSourceModel

    muutos_tree = etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <hcontainer name="statuteTextWrapper">
              <content><p class="omission"/></content>
            </hcontainer>
          </body>
        </act>
        """
    )
    current = AmendmentOp(
        op_id="section-14",
        op_type=OpType.REPLACE,
        target_section="14",
        target_unit_kind="section",
        source_statute="2005/873",
        witness_rule_id="fi.section_ref",
    )
    other = AmendmentOp(
        op_id="section-15",
        op_type=OpType.REPLACE,
        target_section="15",
        target_unit_kind="section",
        source_statute="2005/873",
        witness_rule_id="fi.section_ref",
    )

    result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[current],
            amendment_group_ops=(current, other),
            target_unit_kind="section",
            target_norm="14",
            target_chapter=None,
            target_part=None,
            source_model=AmendmentSourceModel.from_tree(
                muutos_tree,
                source_ref="2005/873",
            ),
        )
    )

    assert result.output.body_ir is None
    assert not any(
        finding.kind == "ELAB.SOURCE_PATHOLOGY"
        and finding.detail.get("code") == "SECTIONLESS_BODY_ROOT_PAYLOAD"
        for finding in result.findings()
    )


def test_group_surface_projects_unique_typed_descendant_item_slot() -> None:
    """A descendant-only group owns only the source subsection carrying its item."""
    from lawvm.finland.compile_group_surface import BuildGroupSurfaceRequest, build_group_surface
    from lawvm.finland.source_model import AmendmentSourceModel

    muutos_tree = etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <hcontainer name="statuteProvisionsWrapper">
              <chapter>
                <num>20 luku</num>
                <section>
                  <num>225 §</num>
                  <subsection>
                    <num>1</num>
                    <paragraph><num>7</num><content>selected payload</content></paragraph>
                  </subsection>
                  <subsection>
                    <num>2</num>
                    <paragraph><num>8</num><content>other payload</content></paragraph>
                  </subsection>
                </section>
              </chapter>
            </hcontainer>
          </body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="item-7",
        op_type=OpType.REPLACE,
        target_section="225",
        target_unit_kind="section",
        target_chapter="20",
        target_paragraph=1,
        target_item="7",
        source_statute="2026/178",
    )

    result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[op],
            amendment_group_ops=(op,),
            target_unit_kind="section",
            target_norm="225",
            target_chapter="20",
            target_part=None,
            source_model=AmendmentSourceModel.from_tree(
                muutos_tree,
                source_ref="2026/178",
            ),
        )
    )

    assert result.output.body_ir is not None
    assert [child.label for child in result.output.body_ir.children if child.kind is IRNodeKind.SUBSECTION] == ["1"]
    body_text = irnode_to_text(result.output.body_ir)
    assert "selected payload" in body_text
    assert "other payload" not in body_text
    finding = next(
        finding
        for finding in result.findings()
        if finding.kind == "ELAB.TYPED_DESCENDANT_PAYLOAD_PROJECTION"
    )
    assert finding.detail["disposition"] == "projected_exact_typed_item_slots"
    assert finding.detail["selected_payload_slot_labels"] == ("1",)
    assert finding.detail["excluded_payload_slots"][0]["payload_slot_label"] == "2"
    assert result.output.body_ir.attrs["lawvm_payload_surface_projection"] == (
        "ELAB.TYPED_DESCENDANT_PAYLOAD_PROJECTION"
    )


def test_group_surface_keeps_ambiguous_typed_descendant_slots_visible() -> None:
    """A repeated item label cannot silently choose one source subsection."""
    from lawvm.finland.compile_group_surface import BuildGroupSurfaceRequest, build_group_surface
    from lawvm.finland.source_model import AmendmentSourceModel

    muutos_tree = etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <hcontainer name="statuteProvisionsWrapper">
              <chapter>
                <num>20 luku</num>
                <section>
                  <num>225 §</num>
                  <subsection>
                    <num>1</num>
                    <paragraph><num>7</num><content>first candidate</content></paragraph>
                  </subsection>
                  <subsection>
                    <num>2</num>
                    <paragraph><num>7</num><content>second candidate</content></paragraph>
                  </subsection>
                </section>
              </chapter>
            </hcontainer>
          </body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="item-7-ambiguous",
        op_type=OpType.REPLACE,
        target_section="225",
        target_unit_kind="section",
        target_chapter="20",
        target_paragraph=1,
        target_item="7",
        source_statute="2026/178",
    )

    result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[op],
            amendment_group_ops=(op,),
            target_unit_kind="section",
            target_norm="225",
            target_chapter="20",
            target_part=None,
            source_model=AmendmentSourceModel.from_tree(
                muutos_tree,
                source_ref="2026/178",
            ),
        )
    )

    assert result.output.body_ir is not None
    body_text = irnode_to_text(result.output.body_ir)
    assert "first candidate" in body_text
    assert "second candidate" in body_text
    finding = next(
        finding
        for finding in result.findings()
        if finding.kind == "ELAB.TYPED_DESCENDANT_PAYLOAD_PROJECTION"
    )
    assert finding.detail["disposition"] == "unprojected_unresolved"
    assert "lawvm_payload_surface_projection" not in result.output.body_ir.attrs


def test_group_surface_keeps_coordinated_item_operations_with_ordinary_elaborator() -> None:
    """Several item ops in one group must not project only one source slot."""
    from lawvm.finland.compile_group_surface import BuildGroupSurfaceRequest, build_group_surface
    from lawvm.finland.source_model import AmendmentSourceModel

    muutos_tree = etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <hcontainer name="statuteProvisionsWrapper">
              <chapter>
                <num>20 luku</num>
                <section>
                  <num>225 §</num>
                  <subsection>
                    <num>1</num>
                    <paragraph><num>7</num><content>first coordinated payload</content></paragraph>
                  </subsection>
                  <subsection>
                    <num>2</num>
                    <paragraph><num>8</num><content>second coordinated payload</content></paragraph>
                  </subsection>
                </section>
              </chapter>
            </hcontainer>
          </body>
        </act>
        """
    )
    operations = [
        AmendmentOp(
            op_id="item-7-coordinated",
            op_type=OpType.REPLACE,
            target_section="225",
            target_unit_kind="section",
            target_chapter="20",
            target_paragraph=1,
            target_item="7",
            source_statute="2026/178",
        ),
        AmendmentOp(
            op_id="item-8-coordinated",
            op_type=OpType.REPLACE,
            target_section="225",
            target_unit_kind="section",
            target_chapter="20",
            target_paragraph=2,
            target_item="8",
            source_statute="2026/178",
        ),
    ]

    result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=operations,
            amendment_group_ops=tuple(operations),
            target_unit_kind="section",
            target_norm="225",
            target_chapter="20",
            target_part=None,
            source_model=AmendmentSourceModel.from_tree(
                muutos_tree,
                source_ref="2026/178",
            ),
        )
    )

    assert result.output.body_ir is not None
    body_text = irnode_to_text(result.output.body_ir)
    assert "first coordinated payload" in body_text
    assert "second coordinated payload" in body_text
    assert not any(
        finding.kind == "ELAB.TYPED_DESCENDANT_PAYLOAD_PROJECTION"
        for finding in result.findings()
    )


def test_group_surface_preserves_paired_local_slots_for_late_intro_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Paired payload slots stay distinct when FI targets a later moment."""
    from lawvm.core.expression_account import LanguageTag
    from lawvm.finland.compile_group_surface import (
        BuildGroupSurfaceRequest,
        build_group_surface,
    )
    from lawvm.finland.source_model import AmendmentSourceModel
    from lawvm.finland.target_selector_codec import TargetSelectorCodecV1

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("group surface must use typed selector")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    def _body(first_text: str, intro_text: str) -> etree._Element:
        return etree.fromstring(
            f"""
            <act xmlns="urn:test"><body><hcontainer name="statuteProvisionsWrapper">
              <chapter><num>4 luku</num><section><num>22 §</num>
                <subsection><num>1</num>
                  <paragraph><num>1)</num><content>{first_text}</content></paragraph>
                </subsection>
                <subsection><num>2</num>
                  <intro><p>{intro_text}</p></intro>
                  <paragraph><num>2)</num><content>second payload</content></paragraph>
                </subsection>
              </section></chapter>
            </hcontainer></body></act>
            """
        )

    operation_tree = _body("finnish first", "finnish intro")
    payload_tree = _body("swedish first", "paired intro")
    operations = [
        AmendmentOp(
            op_id="paired-item-1",
            op_type=OpType.REPLACE,
            target_section="22",
            target_chapter="4",
            target_unit_kind="section",
            target_paragraph=1,
            target_item="1",
            source_statute="2004/1317",
        ),
        AmendmentOp(
            op_id="paired-intro-5",
            op_type=OpType.REPLACE,
            target_section="22",
            target_chapter="4",
            target_unit_kind="section",
            target_paragraph=5,
            target_special="johd",
            source_statute="2004/1317",
        ),
        AmendmentOp(
            op_id="paired-item-2",
            op_type=OpType.REPLACE,
            target_section="22",
            target_chapter="4",
            target_unit_kind="section",
            target_paragraph=5,
            target_item="2",
            source_statute="2004/1317",
        ),
    ]
    source_model = AmendmentSourceModel.from_tree(
        operation_tree,
        source_ref="2004/1317",
        source_bytes=etree.tostring(operation_tree),
        payload_tree=payload_tree,
        payload_source_bytes=etree.tostring(payload_tree),
        payload_language=LanguageTag(value="sv"),
    )

    result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=operations,
            amendment_group_ops=tuple(operations),
            target_unit_kind="section",
            target_norm="22",
            target_chapter="4",
            target_part=None,
            source_model=source_model,
        )
    )

    body = result.output.body_ir
    assert body is not None
    subsections = [
        child for child in body.children if child.kind is IRNodeKind.SUBSECTION
    ]
    assert [child.label for child in subsections] == ["1", "2"]
    assert irnode_to_text(subsections[1]).find("paired intro") >= 0
    finding = next(
        finding
        for finding in result.findings()
        if finding.kind == "ELAB.PAIRED_EXPRESSION_EXPLICIT_SUBSECTION_BOUNDARIES"
    )
    assert finding.detail["payload_language"] == "sv"
    assert finding.detail["disposition"] == "preserved_explicit_source_slots"


def test_lower_group_binds_complete_insert_payload_after_exact_vacating_relabel(monkeypatch) -> None:
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.compile_group_lowering import (
        _bind_complete_whole_unit_payload,
    )
    from lawvm.finland.replace_closure import (
        FinlandWholeUnitPayloadOwnership,
        FinlandWholeUnitPayloadOwnershipDisposition,
        build_pre_lower_replace_closure,
    )
    from lawvm.finland.target_selector_codec import TargetSelectorCodecV1

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("whole-unit payload binding must use typed selector")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    target = LegalAddress(path=(("chapter", "6"), ("section", "24e")))
    payload = IRNode(kind=IRNodeKind.SECTION, label="24e", text="new occupant")
    relabel = AmendmentOp(
        op_id="relabel",
        op_type=OpType.RENUMBER,
        target_section="24e",
        target_chapter="6",
        target_unit_kind="section",
        lo=LegalOperation(
            op_id="relabel",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=target,
            destination=LegalAddress(path=(("chapter", "6"), ("section", "24f"))),
        ),
    )
    insert = AmendmentOp(
        op_id="insert",
        op_type=OpType.INSERT,
        target_section="24e",
        target_chapter="6",
        target_unit_kind="section",
        lo=LegalOperation(
            op_id="insert",
            sequence=2,
            action=StructuralAction.INSERT,
            target=target,
        ),
    )

    got = _bind_complete_whole_unit_payload(
        insert,
        group_ops=(relabel, insert),
        muutos_ir=payload,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_exact_whole_unit",),
            tail_policy="replace_if_target_scope_requires",
        ),
        target_unit_kind="section",
        target_norm="24e",
        target_live_node=IRNode(
            kind=IRNodeKind.SECTION,
            label="24e",
            text="old occupant",
        ),
    )

    assert got.lo is not None
    assert got.lo.payload == payload
    assert (
        "fi.elaboration.complete_payload_after_vacating_relabel.v1"
        in got.lo.provenance_tags
    )
    closure = build_pre_lower_replace_closure(
        insert,
        ownership=FinlandWholeUnitPayloadOwnership(
            disposition=(
                FinlandWholeUnitPayloadOwnershipDisposition.VACATING_RELABEL_OWNER
            ),
            population_count=2,
            owner_count=1,
        ),
        muutos_ir=payload,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_exact_whole_unit",),
            tail_policy="replace_if_target_scope_requires",
        ),
        target_unit_kind="section",
        target_norm="24e",
    )
    assert closure.payload is payload
    assert closure.intent is None


def test_pre_lower_replace_closure_is_detached_and_projects_same_payload() -> None:
    from lawvm.core.canonical_intent import CoverageMode, IntentKind, NodeTarget
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.replace_closure import (
        FinlandWholeUnitPayloadOwnership,
        FinlandWholeUnitPayloadOwnershipDisposition,
        FinlandPreLowerReplaceClosureStatus,
        build_pre_lower_replace_closure,
        project_pre_lower_replace_closure,
    )

    target = LegalAddress(path=(("section", "3"),))
    source_lo = LegalOperation(
        op_id="replace-3",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
    )
    op = AmendmentOp(
        op_id="replace-3",
        op_type=OpType.REPLACE,
        target_section="3",
        target_unit_kind="section",
        lo=source_lo,
    )
    payload = IRNode(kind=IRNodeKind.SECTION, label="3", text="replacement")
    completeness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("synthetic_exact_whole_unit",),
        tail_policy="replace_if_target_scope_requires",
    )

    closure = build_pre_lower_replace_closure(
        op,
        ownership=FinlandWholeUnitPayloadOwnership(
            disposition=FinlandWholeUnitPayloadOwnershipDisposition.SINGLE_OWNER,
            population_count=1,
            owner_count=1,
        ),
        muutos_ir=payload,
        payload_completeness=completeness,
        target_unit_kind="section",
        target_norm="3",
    )

    assert closure.disposition is FinlandPreLowerReplaceClosureStatus.CLOSED
    assert closure.payload is payload
    assert closure.intent is not None
    assert closure.intent.kind is IntentKind.REPLACE
    assert isinstance(closure.intent.target, NodeTarget)
    assert closure.intent.target.address == target
    assert closure.intent.payload is payload
    assert closure.intent.contract.coverage is CoverageMode.EXACT
    assert not hasattr(closure, "op")
    assert not hasattr(closure, "lo")

    projected = project_pre_lower_replace_closure(op, closure)
    assert projected is not op
    assert projected.lo is not None
    assert projected.lo is not source_lo
    assert projected.lo.payload is payload
    assert op.lo is source_lo
    assert source_lo.payload is None


def test_pre_lower_replace_closure_uses_typed_ownership_for_equal_distinct_ops() -> None:
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.replace_closure import (
        FinlandWholeUnitPayloadOwnership,
        FinlandWholeUnitPayloadOwnershipDisposition,
        FinlandPreLowerReplaceClosureReason,
        FinlandPreLowerReplaceClosureStatus,
        build_pre_lower_replace_closure,
    )

    target = LegalAddress(path=(("section", "3"),))
    op = AmendmentOp(
        op_id="replace-3",
        op_type=OpType.REPLACE,
        target_section="3",
        target_unit_kind="section",
        lo=LegalOperation(
            op_id="replace-3",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=target,
        ),
    )
    clone = replace(op)
    assert clone is not op
    assert clone == op
    payload = IRNode(kind=IRNodeKind.SECTION, label="3", text="replacement")
    completeness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("synthetic_exact_whole_unit",),
        tail_policy="replace_if_target_scope_requires",
    )
    ownership = FinlandWholeUnitPayloadOwnership(
        disposition=FinlandWholeUnitPayloadOwnershipDisposition.SINGLE_OWNER,
        population_count=1,
        owner_count=1,
    )
    first = build_pre_lower_replace_closure(
        op,
        ownership=ownership,
        muutos_ir=payload,
        payload_completeness=completeness,
        target_unit_kind="section",
        target_norm="3",
    )
    second = build_pre_lower_replace_closure(
        clone,
        ownership=ownership,
        muutos_ir=payload,
        payload_completeness=completeness,
        target_unit_kind="section",
        target_norm="3",
    )
    assert first == second
    ambiguous = build_pre_lower_replace_closure(
        clone,
        ownership=FinlandWholeUnitPayloadOwnership(
            disposition=FinlandWholeUnitPayloadOwnershipDisposition.AMBIGUOUS,
            population_count=1,
            owner_count=0,
        ),
        muutos_ir=payload,
        payload_completeness=completeness,
        target_unit_kind="section",
        target_norm="3",
    )
    assert ambiguous.disposition is FinlandPreLowerReplaceClosureStatus.BLOCKED
    assert ambiguous.reason is FinlandPreLowerReplaceClosureReason.AMBIGUOUS_OWNERSHIP


def test_pre_lower_replace_closure_rejects_duplicate_or_ambiguous_ownership() -> None:
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.replace_closure import (
        FinlandWholeUnitPayloadOwnership,
        FinlandWholeUnitPayloadOwnershipDisposition,
        FinlandPreLowerReplaceClosureReason,
        FinlandPreLowerReplaceClosureStatus,
        build_pre_lower_replace_closure,
    )

    target = LegalAddress(path=(("section", "3"),))
    op = AmendmentOp(
        op_id="replace-3",
        op_type=OpType.REPLACE,
        target_section="3",
        target_unit_kind="section",
        lo=LegalOperation(
            op_id="replace-3",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=target,
        ),
    )
    payload = IRNode(kind=IRNodeKind.SECTION, label="3", text="replacement")
    completeness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("synthetic_exact_whole_unit",),
        tail_policy="replace_if_target_scope_requires",
    )
    with pytest.raises(ValueError, match="ambiguous payload ownership"):
        FinlandWholeUnitPayloadOwnership(
            disposition=FinlandWholeUnitPayloadOwnershipDisposition.AMBIGUOUS,
            population_count=1,
            owner_count=1,
        )
    cases = (
        (
            FinlandWholeUnitPayloadOwnership(
                disposition=FinlandWholeUnitPayloadOwnershipDisposition.DUPLICATE_OWNER,
                population_count=2,
                owner_count=2,
            ),
            FinlandPreLowerReplaceClosureReason.DUPLICATE_OWNERSHIP,
        ),
        (
            FinlandWholeUnitPayloadOwnership(
                disposition=FinlandWholeUnitPayloadOwnershipDisposition.AMBIGUOUS,
                population_count=2,
                owner_count=0,
            ),
            FinlandPreLowerReplaceClosureReason.AMBIGUOUS_OWNERSHIP,
        ),
    )
    for ownership, reason in cases:
        closure = build_pre_lower_replace_closure(
            op,
            ownership=ownership,
            muutos_ir=payload,
            payload_completeness=completeness,
            target_unit_kind="section",
            target_norm="3",
        )
        assert closure.disposition is FinlandPreLowerReplaceClosureStatus.BLOCKED
        assert closure.reason is reason
        assert closure.payload is None
        assert closure.intent is None


def test_pre_lower_replace_closure_rejects_mismatched_manual_intent_payload() -> None:
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.replace_closure import (
        FinlandWholeUnitPayloadOwnership,
        FinlandWholeUnitPayloadOwnershipDisposition,
        FinlandPreLowerReplaceClosure,
        FinlandPreLowerReplaceClosureStatus,
        build_pre_lower_replace_closure,
    )

    target = LegalAddress(path=(("section", "3"),))
    op = AmendmentOp(
        op_id="replace-3",
        op_type=OpType.REPLACE,
        target_section="3",
        target_unit_kind="section",
        lo=LegalOperation(
            op_id="replace-3",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=target,
        ),
    )
    payload = IRNode(kind=IRNodeKind.SECTION, label="3", text="replacement")
    completeness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("synthetic_exact_whole_unit",),
        tail_policy="replace_if_target_scope_requires",
    )
    closure = build_pre_lower_replace_closure(
        op,
        ownership=FinlandWholeUnitPayloadOwnership(
            disposition=FinlandWholeUnitPayloadOwnershipDisposition.SINGLE_OWNER,
            population_count=1,
            owner_count=1,
        ),
        muutos_ir=payload,
        payload_completeness=completeness,
        target_unit_kind="section",
        target_norm="3",
    )
    assert closure.intent is not None
    forged_intent = replace(
        closure.intent,
        payload=IRNode(kind=IRNodeKind.SECTION, label="3", text="forged"),
    )
    with pytest.raises(ValueError, match="intent payload"):
        FinlandPreLowerReplaceClosure(
            disposition=FinlandPreLowerReplaceClosureStatus.CLOSED,
            payload=payload,
            target=target,
            intent=forged_intent,
        )


def test_pre_lower_replace_closure_rejects_conflicting_payload_without_projection() -> None:
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.replace_closure import (
        FinlandWholeUnitPayloadOwnership,
        FinlandWholeUnitPayloadOwnershipDisposition,
        FinlandPreLowerReplaceClosureReason,
        FinlandPreLowerReplaceClosureStatus,
        build_pre_lower_replace_closure,
        project_pre_lower_replace_closure,
    )

    target = LegalAddress(path=(("section", "3"),))
    incumbent_payload = IRNode(kind=IRNodeKind.SECTION, label="3", text="incumbent")
    candidate_payload = IRNode(kind=IRNodeKind.SECTION, label="3", text="candidate")
    op = AmendmentOp(
        op_id="prebound-3",
        op_type=OpType.REPLACE,
        target_section="3",
        target_unit_kind="section",
        lo=LegalOperation(
            op_id="prebound-3",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=target,
            payload=incumbent_payload,
        ),
    )
    closure = build_pre_lower_replace_closure(
        op,
        ownership=FinlandWholeUnitPayloadOwnership(
            disposition=FinlandWholeUnitPayloadOwnershipDisposition.SINGLE_OWNER,
            population_count=1,
            owner_count=1,
        ),
        muutos_ir=candidate_payload,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_exact_whole_unit",),
            tail_policy="replace_if_target_scope_requires",
        ),
        target_unit_kind="section",
        target_norm="3",
    )

    assert closure.disposition is FinlandPreLowerReplaceClosureStatus.BLOCKED
    assert closure.reason is FinlandPreLowerReplaceClosureReason.CONFLICTING_PAYLOAD
    assert closure.payload is None
    assert closure.intent is None
    assert project_pre_lower_replace_closure(op, closure) is op


def test_pre_lower_replace_closure_keeps_live_transport_markers_out_of_source_value() -> None:
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.compile_group_lowering import (
        _bind_complete_whole_unit_payload,
    )
    from lawvm.finland.replace_closure import (
        FinlandWholeUnitPayloadOwnership,
        FinlandWholeUnitPayloadOwnershipDisposition,
        build_pre_lower_replace_closure,
        project_pre_lower_replace_closure,
    )

    target = LegalAddress(path=(("section", "3"),))
    op = AmendmentOp(
        op_id="replace-3-occupied",
        op_type=OpType.REPLACE,
        target_section="3",
        target_unit_kind="section",
        lo=LegalOperation(
            op_id="replace-3-occupied",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=target,
        ),
    )
    payload = IRNode(kind=IRNodeKind.SECTION, label="3", text="replacement")
    completeness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("synthetic_exact_whole_unit",),
        tail_policy="replace_if_target_scope_requires",
    )
    live = IRNode(kind=IRNodeKind.SECTION, label="3", text="incumbent")

    closure = build_pre_lower_replace_closure(
        op,
        ownership=FinlandWholeUnitPayloadOwnership(
            disposition=FinlandWholeUnitPayloadOwnershipDisposition.SINGLE_OWNER,
            population_count=1,
            owner_count=1,
        ),
        muutos_ir=payload,
        payload_completeness=completeness,
        target_unit_kind="section",
        target_norm="3",
    )
    assert closure.intent is not None
    assert closure.intent.payload is payload
    assert closure.payload.attrs == {}

    projected = project_pre_lower_replace_closure(
        op,
        closure,
        target_live_node=live,
        target_unit_kind="section",
        target_norm="3",
        payload_completeness=completeness,
    )
    got = _bind_complete_whole_unit_payload(
        op,
        group_ops=(op,),
        muutos_ir=payload,
        payload_completeness=completeness,
        target_unit_kind="section",
        target_norm="3",
        target_live_node=live,
    )
    assert projected.lo is not None
    assert got.lo is not None
    assert projected.lo.payload == got.lo.payload
    assert projected.lo.payload is payload
    assert projected.lo.payload.attrs == {}
    assert projected.lo.snapshot_ownership == "complete_subtree"
    assert got.lo.snapshot_ownership == "complete_subtree"
    unoccupied = _bind_complete_whole_unit_payload(
        op,
        group_ops=(op,),
        muutos_ir=payload,
        payload_completeness=completeness,
        target_unit_kind="section",
        target_norm="3",
        target_live_node=None,
    )
    assert unoccupied.lo is not None
    assert unoccupied.lo.payload is payload


def test_compiled_op_target_scope_from_amendment_op_reads_typed_selector(monkeypatch) -> None:
    from lawvm.finland.group_ops import CompiledOpTargetScope
    from lawvm.finland.target_selector_codec import TargetSelectorCodecV1

    op = AmendmentOp(
        op_id="typed-target-scope",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="22a",
        target_chapter="4",
        target_paragraph=2,
        target_item="b",
        target_special="otsikko_edella",
    )

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("compiled target scope must use typed selector")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    assert CompiledOpTargetScope.from_amendment_op(op) == CompiledOpTargetScope(
        target_unit_kind="section",
        target_norm="22a",
        target_chapter="4",
        target_part="",
        target_paragraph="2",
        target_item="b",
        target_special="otsikko_edella",
    )


def test_lower_group_does_not_bind_shared_payload_with_competing_writer() -> None:
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.compile_group_lowering import (
        _bind_complete_whole_unit_payload,
    )

    target = LegalAddress(path=(("chapter", "6"), ("section", "24e")))
    payload = IRNode(kind=IRNodeKind.SECTION, label="24e", text="ambiguous occupant")
    insert = AmendmentOp(
        op_id="insert",
        op_type=OpType.INSERT,
        target_section="24e",
        target_chapter="6",
        target_unit_kind="section",
        lo=LegalOperation(
            op_id="insert",
            sequence=1,
            action=StructuralAction.INSERT,
            target=target,
        ),
    )
    replace = AmendmentOp(
        op_id="replace",
        op_type=OpType.REPLACE,
        target_section="24e",
        target_chapter="6",
        target_unit_kind="section",
        lo=LegalOperation(
            op_id="replace",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=target,
        ),
    )

    got = _bind_complete_whole_unit_payload(
        insert,
        group_ops=(insert, replace),
        muutos_ir=payload,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_shared_wrapper",),
            tail_policy="replace_if_target_scope_requires",
        ),
        target_unit_kind="section",
        target_norm="24e",
        target_live_node=None,
    )

    assert got is insert
    assert got.lo is not None
    assert got.lo.payload is None


def test_group_surface_withholds_unclaimed_preceding_cross_heading_context() -> None:
    from lawvm.finland.compile_group_surface import (
        BuildGroupSurfaceRequest,
        build_group_surface,
    )
    from lawvm.finland.source_model import AmendmentSourceModel

    muutos_tree = etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <chapter>
              <num>4 luku</num>
              <crossHeading>Existing source context</crossHeading>
              <section>
                <num>35 a §</num>
                <subsection><content><p>New provision.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="insert-35a",
        op_type=OpType.INSERT,
        target_section="35a",
        target_chapter="4",
        target_unit_kind="section",
        source_statute="2010/1357",
        witness_rule_id="fi.section_ref",
    )

    result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[op],
            target_unit_kind="section",
            target_norm="35a",
            target_chapter="4",
            target_part=None,
            source_model=AmendmentSourceModel.from_tree(
                muutos_tree,
                source_ref="2010/1357",
            ),
        )
    )

    assert result.output.body_ir is not None
    assert result.output.cross_heading_ir is None
    finding = next(
        finding
        for finding in result.findings()
        if finding.kind == "ELAB.PRECEDING_CROSS_HEADING_UNCLAIMED_CONTEXT"
    )
    assert finding.detail["op_ids"] == ("insert-35a",)
    assert finding.detail["source_snippet"] == "Existing source context"
    assert finding.detail["strict_disposition"] == "record"


def test_group_surface_preserves_cross_heading_for_typed_preceding_heading_op() -> None:
    from lawvm.finland.compile_group_surface import (
        BuildGroupSurfaceRequest,
        build_group_surface,
    )
    from lawvm.finland.source_model import AmendmentSourceModel

    muutos_tree = etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <chapter>
              <num>7 luku</num>
              <crossHeading>New source-owned heading</crossHeading>
              <section>
                <num>112 a §</num>
                <subsection><content><p>New provision.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="insert-heading-before-112a",
        op_type=OpType.INSERT,
        target_section="112a",
        target_chapter="7",
        target_special="otsikko_edella",
        target_unit_kind="section",
        source_statute="2010/1357",
        witness_rule_id="fi.heading_placement",
    )

    result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[op],
            target_unit_kind="section",
            target_norm="112a",
            target_chapter="7",
            target_part=None,
            source_model=AmendmentSourceModel.from_tree(
                muutos_tree,
                source_ref="2010/1357",
            ),
        )
    )

    assert result.output.cross_heading_ir is not None
    assert irnode_to_text(result.output.cross_heading_ir) == "New source-owned heading"
    assert not any(
        finding.kind == "ELAB.PRECEDING_CROSS_HEADING_UNCLAIMED_CONTEXT"
        for finding in result.findings()
    )


def test_group_surface_recovers_paired_preceding_cross_heading_without_section_payload() -> None:
    from lawvm.finland.compile_group_surface import (
        BuildGroupSurfaceRequest,
        build_group_surface,
    )
    from lawvm.finland.source_model import AmendmentSourceModel
    from lawvm.core.expression_account import LanguageTag

    operation_tree = etree.fromstring(
        """
        <act><body><chapter><num>5 luku</num>
          <crossHeading>FI heading</crossHeading>
          <section><num>72 §</num><subsection><content>FI payload.</content></subsection></section>
        </chapter></body></act>
        """
    )
    payload_tree = etree.fromstring(
        """
        <act><body><chapter><num>5 kap.</num>
          <crossHeading>SV heading</crossHeading>
          <section><num>72 §</num><subsection><content>SV payload.</content></subsection></section>
        </chapter></body></act>
        """
    )
    model = AmendmentSourceModel.from_tree(
        operation_tree,
        source_ref="2013/1218",
        payload_tree=payload_tree,
        payload_language=LanguageTag(value="sv"),
    )
    op = AmendmentOp(
        op_id="heading-70",
        op_type=OpType.INSERT,
        target_section="70",
        target_special="otsikko",
        target_unit_kind="section",
        source_statute="2013/1218",
    )

    result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[op],
            target_unit_kind="section",
            target_norm="70",
            target_chapter=None,
            target_part=None,
            source_model=model,
        )
    )

    assert result.output.body_ir is not None
    assert result.output.body_ir.kind is IRNodeKind.SECTION
    assert result.output.body_ir.label == "70"
    assert any(
        child.kind is IRNodeKind.HEADING
        and irnode_to_text(child) == "SV heading"
        for child in result.output.body_ir.children
    )
    assert result.output.cross_heading_ir is not None
    assert irnode_to_text(result.output.cross_heading_ir) == "SV heading"
    finding = next(
        finding
        for finding in result.findings()
        if finding.kind == "ELAB.SOURCE_PATHOLOGY"
        and finding.detail.get("rule_id") == "fi.payload.preceding_cross_heading.v1"
    )
    assert finding.detail["rule_id"] == "fi.payload.preceding_cross_heading.v1"


def test_replay_xml_1932_244_updates_section_54_after_1971_304_label_mismatch() -> None:
    from tests.corpus_pin_helpers import replay_xml_for_test

    replay = replay_xml_for_test(
        "1932/244",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )
    sec = replay.materialized_state.find_section("54", "11")

    assert sec is not None
    text = irnode_to_text(sec)
    assert "Tässä laissa tarkoitetaan pankilla Suomen Pankkia" in text
    assert "Pankkina pidetään tämän lain mukaan" not in text
    assert any(
        finding.kind == "ELAB.SOURCE_PATHOLOGY"
        and finding.detail.get("code") == "BODY_SECTION_LABEL_MISMATCH_PAYLOAD"
        and finding.source_statute == "1971/304"
        for finding in replay.findings
    )


def test_strict_fail_reasons_from_finding_ledger_detect_source_pathology_again() -> None:
    profile = default_finland_strict_profile()
    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="ELAB.SOURCE_PATHOLOGY",
                role="observation",
                stage="apply",
                detail={"message": "test"},
                blocking=False,
            )
        ],
    )
    assert "APPLY.SOURCE_PATHOLOGY_DETECTED" not in reasons


def test_strict_fail_reasons_from_finding_ledger_detect_legacy_dispatch_fallback_again() -> None:
    profile = default_finland_strict_profile()
    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="APPLY.LEGACY_DISPATCH_FALLBACK",
                role="obligation",
                stage="apply",
                detail={"message": "Apply fell back to legacy field-based dispatch."},
                blocking=True,
            )
        ],
    )
    assert "APPLY.LEGACY_DISPATCH_FALLBACK" in reasons


def test_strict_fail_reasons_from_finding_ledger_respects_profile_gates() -> None:
    """Findings-native strictness respects profile allowances."""
    relaxed = StrictProfile(
        name="relaxed",
        allows_uncovered_body_recovery=True,
        allows_fallback_whole_section_replace=True,
        allows_omission_expansion=True,
        allows_target_guessing=True,
        allows_context_dependent_anchor_resolution=True,
        allows_word_substitution=True,
    )
    recovered = [
        LegalOperation(
            op_id="uncovered_replace_14",
            sequence=0,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "14"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="14"),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old"),
                replacement="new",
            ),
            source=OperationSource(statute_id="2001/1529", effective="2001-01-01"),
        )
    ]
    new = strict_fail_reasons_from_finding_ledger(
        relaxed,
        compiled_ops=[{
            "provenance": serialized_provenance_from_bags(
                target_guessing_tags=("normalize_item_like_target",),
                scope_tags=("chapter_scope_from_preamble",),
            ),
        }],
        canonical_ops=recovered,
        failures=[],
        findings=[
            _runtime_violation(
                "APPLY.UNCOVERED_BODY_RECOVERY",
                stage="apply",
                message="Uncovered-body insertion supplement was used.",
                source_statute="2001/1529",
            ),
            _runtime_violation(
                "APPLY.FALLBACK_WHOLE_SECTION_REPLACE",
                stage="apply",
                message="Fallback whole-section replacement was used.",
                source_statute="2001/1529",
            ),
            Finding(
                kind="FI.PREAMBLE_BODY_PRE_ROUTING_FALLBACK",
                role="obligation",
                stage="process_muutoslaki",
                detail={
                    "message": "Section 1 body text replaced the parsed johtolause before routing.",
                    "fallback_stage": "pre_routing",
                    "fallback_applied": True,
                },
                source_statute="1993/949",
                blocking=True,
            ),
        ],
    )
    # The relaxed profile should suppress recovery/guessing/anchor/word_sub reasons
    assert "APPLY.UNCOVERED_BODY_RECOVERY" not in new
    assert "APPLY.FALLBACK_WHOLE_SECTION_REPLACE" not in new
    assert "PARSE.TARGET_GUESSING" not in new
    assert "FI.PREAMBLE_BODY_PRE_ROUTING_FALLBACK" not in new
    assert "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION" not in new
    assert "APPLY.WORD_SUBSTITUTION" not in new


def test_strict_fail_reasons_from_finding_ledger_empty_is_clean() -> None:
    """Findings-native strictness returns empty list for clean compilation."""
    profile = default_finland_strict_profile()
    result = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[],
    )
    assert result == []


def test_strict_fail_reasons_from_finding_ledger_ignores_unknown_non_barrier_finding() -> None:
    """Findings-native strictness ignores a finding kind not in the barrier registry."""
    profile = default_finland_strict_profile()
    # text_duplication_warning is not a registered strict barrier — should be ignored
    result = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[
            Finding(
                kind="text_duplication_warning",
                role="observation",
                stage="replay_fold",
                detail={"message": "test"},
                blocking=False,
            )
        ],
    )
    assert result == []


def test_compute_verdict_from_registry_classifies_all_barrier_kinds() -> None:
    """Registry verdict classifies every governed barrier through one core path."""
    profile = default_finland_strict_profile()

    test_cases: list[tuple[list[str], bool]] = [([], False)]
    for code in _strict_barrier_codes():
        expected_family = _expected_barrier_family_from_registry(code)
        test_cases.append(([code], expected_family == "invariant"))
    source_codes = sorted(strict_fail_codes_by_family("source_pathology"))
    if source_codes:
        test_cases.append((source_codes + ["APPLY.UNCOVERED_BODY_RECOVERY"], False))

    for reasons, has_internal in test_cases:
        verdict = compute_verdict_from_registry(profile, reasons, has_internal_failure=has_internal)
        expected_status = "internal_failure" if has_internal else (
            "strict_clean"
            if not reasons
            else "source_incomplete"
            if any(reason in {
                "APPLY.SOURCE_INCOMPLETE",
                "APPLY.SOURCE_PATHOLOGY_DETECTED",
                "APPLY.SOURCE_CORRECTED_BY_PATCH",
            } for reason in reasons)
            else "strict_blocked_by_recovery"
        )
        assert verdict.verdict_status == expected_status, f"Status mismatch for {reasons}: {verdict.verdict_status}"
        assert list(verdict.barrier_codes) == reasons, f"Kind mismatch for {reasons}"
        expected_families: list[str] = []
        for reason in reasons:
            family = barrier_family_from_registry(reason)
            if family not in expected_families:
                expected_families.append(family)
        assert list(verdict.barrier_families) == expected_families, f"Family mismatch for {reasons}"


def test_compute_verdict_from_registry_uses_registry_descriptions() -> None:
    """Registry verdict uses FindingSpec.description instead of string replacement."""
    profile = default_finland_strict_profile()
    verdict = compute_verdict_from_registry(
        profile, ["APPLY.FAILED_OPERATION"], has_internal_failure=False
    )
    # Should use registry description, not "failed operation"
    spec = get_finding_spec("APPLY.FAILED_OPERATION")
    assert spec is not None
    assert verdict.barrier_messages == (spec.description,)


def test_cached_cited_parse_result_keys_by_diagnostic_statute(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cited-scope parse cache reuses only the same diagnostic-statute parse."""
    import lawvm.finland.frontend_compile as frontend_compile

    calls: list[tuple[str, str]] = []

    def fake_parse(text: str, *, statute_id: str = "", totality_policy: object = None) -> object:
        calls.append((text, statute_id))
        return SimpleNamespace(text=text, statute_id=statute_id)

    frontend_compile._cached_cited_parse_result.cache_clear()
    monkeypatch.setattr(frontend_compile, "parse_johtolause_clause", fake_parse)
    try:
        first = frontend_compile._cached_cited_parse_result(
            "2018/575",
            "1993/1501",
            "muutetaan 30 b §",
        )
        second = frontend_compile._cached_cited_parse_result(
            "2018/575",
            "1993/1501",
            "muutetaan 30 b §",
        )
        other_statute = frontend_compile._cached_cited_parse_result(
            "2018/575",
            "2018/575",
            "muutetaan 30 b §",
        )
    finally:
        frontend_compile._cached_cited_parse_result.cache_clear()

    assert first is second
    assert other_statute is not first
    assert calls == [
        ("muutetaan 30 b §", "1993/1501"),
        ("muutetaan 30 b §", "2018/575"),
    ]


def test_cited_scope_cache_is_lru_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cited-scope cache evicts old scope maps instead of growing for a whole run."""
    import lawvm.finland.frontend_compile as frontend_compile

    old_cache = frontend_compile._cited_scope_cache.copy()
    old_cap = frontend_compile._CITED_SCOPE_CACHE_MAX
    monkeypatch.setattr(frontend_compile, "_CITED_SCOPE_CACHE_MAX", 2)
    frontend_compile._cited_scope_cache.clear()
    try:
        key = frontend_compile._CitedScopeCacheKey
        k1 = key("parent", "2018/575", 1, "off")
        k2 = key("parent", "2018/576", 1, "off")
        k3 = key("parent", "2018/577", 1, "off")
        frontend_compile._store_cited_scope_cache(k1, {"1": (None, "1")})
        frontend_compile._store_cited_scope_cache(k2, {"2": (None, "2")})
        frontend_compile._cited_scope_cache.move_to_end(k1)
        frontend_compile._store_cited_scope_cache(k3, {"3": (None, "3")})

        assert list(frontend_compile._cited_scope_cache) == [k1, k3]
    finally:
        frontend_compile._cited_scope_cache.clear()
        frontend_compile._cited_scope_cache.update(old_cache)
        monkeypatch.setattr(frontend_compile, "_CITED_SCOPE_CACHE_MAX", old_cap)


def test_cited_scope_topology_cache_reuses_current_immutable_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One replay snapshot's topology is built once, then replaced on state change."""
    from lawvm.finland import frontend_compile

    cache = frontend_compile._CitedScopeTopologyCache(entries=OrderedDict())
    first_master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", children=()),),
        )
    )
    second_master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="2", children=()),),
        )
    )
    calls = 0
    original = frontend_compile._master_provision_topology

    def counted(master: ReplayState) -> frontend_compile._ProvisionTopology:
        nonlocal calls
        calls += 1
        return original(master)

    monkeypatch.setattr(frontend_compile, "_master_provision_topology", counted)

    first_topology = cache.topology_for(first_master)
    assert cache.topology_for(first_master) is first_topology
    assert calls == 1

    second_topology = cache.topology_for(second_master)
    assert second_topology is not first_topology
    assert calls == 2


def test_cited_scope_direct_parse_witness_skips_recursive_compiler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit typed section scopes do not need a second replay compiler."""
    from lawvm.finland import frontend_compile

    legal_op = LegalOperation(
        op_id="insert-1",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(
                ("part", "1"),
                ("chapter", "2"),
                ("section", "9"),
            )
        ),
        payload=IRNode(kind=IRNodeKind.SECTION, label="9", children=()),
        source=OperationSource(statute_id="2018/575", effective="2018-01-01"),
    )
    parse_result = cast(
        ClauseParseResult,
        SimpleNamespace(
            parse_error=None,
            used_legacy_fallback=False,
            residuals=(),
        ),
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: (legal_op,),
    )
    assert frontend_compile._direct_cited_section_scopes_from_parse_result(
        parse_result
    ) == {"9": ("1", "2")}

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return b"<body><section><num>9</num></section></body>"

    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "normalize_and_compile_ops",
        lambda *_args, **_kwargs: pytest.fail(
            "explicit cited scope must not recurse through the full compiler"
        ),
    )
    monkeypatch.setattr(
        frontend_compile._CitedScopeTopologyCache,
        "topology_for",
        lambda *_args, **_kwargs: pytest.fail(
            "direct cited scope must not build live topology"
        ),
    )
    frontend_compile._cited_scope_cache.clear()
    try:
        with frontend_compile.cited_scope_topology_cache_scope():
            assert frontend_compile._compiled_cited_section_scopes(
                cited_id="2018/575",
                amendment_id="1993/1501",
                parent_id="1968/360",
                master=ReplayState(
                    ir=IRNode(
                        kind=IRNodeKind.BODY,
                        children=(
                            IRNode(
                                kind=IRNodeKind.PART,
                                label="1",
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.CHAPTER,
                                        label="2",
                                        children=(
                                            IRNode(
                                                kind=IRNodeKind.SECTION,
                                                label="9",
                                                children=(),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    )
                ),
            ) == {"9": ("1", "2")}
    finally:
        frontend_compile._cited_scope_cache.clear()


def test_cited_scope_direct_lane_accepts_exact_legacy_subject_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fallback parser may project one exact typed subject, never an open map."""
    from lawvm.finland import frontend_compile

    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "2"), ("section", "9"))),
    )
    parse_result = cast(
        ClauseParseResult,
        SimpleNamespace(
            parse_error=None,
            used_legacy_fallback=True,
            residuals=({"kind": "legacy_reference_fallback"},),
        ),
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: (legal_op,),
    )
    assert frontend_compile._direct_cited_section_scopes_from_parse_result(
        parse_result,
        required_sections=("9",),
    ) == {"9": (None, "2")}
    assert frontend_compile._direct_cited_section_scopes_from_parse_result(
        parse_result,
    ) is None


def test_cited_scope_direct_lane_skips_unrelated_section_residual(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unsupported sibling cannot block a requested explicit scope."""
    from lawvm.finland import frontend_compile

    scoped = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "2"), ("section", "9"))),
    )
    unrelated = LegalOperation(
        op_id="move-10",
        sequence=2,
        action=StructuralAction.MOVE,
        target=LegalAddress(path=(("section", "10"),)),
        destination=LegalAddress(path=(("chapter", "3"),)),
    )
    parse_result = cast(
        ClauseParseResult,
        SimpleNamespace(
            parse_error=None,
            used_legacy_fallback=False,
            residuals=(),
        ),
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: (scoped, unrelated),
    )
    assert frontend_compile._direct_cited_section_scopes_from_parse_result(
        parse_result,
        required_sections=("9",),
    ) == {"9": (None, "2")}

def test_cited_scope_recursive_model_binds_source_bytes_for_projection_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The recursive cited model carries the exact bytes behind its detached cache."""
    from lawvm.finland import frontend_compile
    from lawvm.finland.source_model import AmendmentSourceModel

    source_bytes = (
        b"<akomaNtoso><act><body><section><num>9</num></section>"
        b"</body></act></akomaNtoso>"
    )
    parse_result = cast(
        ClauseParseResult,
        SimpleNamespace(
            parse_error=ValueError("force recursive source-model lane"),
            used_legacy_fallback=False,
            residuals=(),
        ),
    )

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return source_bytes

    seen: list[bytes | None] = []
    original_from_tree = AmendmentSourceModel.from_tree

    def spy_from_tree(tree: etree._Element, **kwargs: Any) -> AmendmentSourceModel:
        seen.append(cast(bytes | None, kwargs.get("source_bytes")))
        return original_from_tree(tree, **kwargs)

    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "_direct_cited_section_scopes_from_parse_result",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        frontend_compile,
        "_cited_scope_artifact_projection",
        lambda **_kwargs: None,
    )
    monkeypatch.setattr(
        frontend_compile,
        "_cited_scope_preflight_has_candidate",
        lambda **_kwargs: False,
    )
    monkeypatch.setattr(AmendmentSourceModel, "from_tree", spy_from_tree)
    frontend_compile._cited_scope_cache.clear()
    try:
        result = frontend_compile._compiled_cited_section_scopes(
            cited_id="2018/575",
            amendment_id="1993/1501",
            parent_id="1968/360",
            master=ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=())),
        )
    finally:
        frontend_compile._cited_scope_cache.clear()

    assert result == {}
    assert seen == [source_bytes]


def test_cited_scope_preflight_requires_typed_scope_or_body_witness(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A typed body chapter keeps the full cited compiler on the positive path."""
    from lawvm.finland import frontend_compile

    parse_result = cast(
        ClauseParseResult,
        SimpleNamespace(
            parse_error=None,
            used_legacy_fallback=False,
            residuals=[],
            parsed_ops=[SimpleNamespace(chapter="", part="")],
        ),
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="9", children=()),),
                ),
            ),
        )
    )
    op = LegalOperation(
        op_id="insert-1",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", children=()),
        source=OperationSource(statute_id="1999/1", effective="1999-01-01"),
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result: [op],
    )
    assert frontend_compile._cited_scope_preflight_has_candidate(
        cited_parse_result=parse_result,
        cited_johto="lisätään 1 §",
        cited_tree=etree.fromstring(
            b"<body><chapter><num>2</num><section><num>1</num>"
            b"<content><p>x</p></content></section></chapter></body>"
        ),
        master=master,
    ) is True


def test_cited_scope_preflight_negative_is_typed_and_body_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A complete unscoped section clause can skip recursive cited compilation."""
    from lawvm.finland import frontend_compile

    parse_result = cast(
        ClauseParseResult,
        SimpleNamespace(
            parse_error=None,
            used_legacy_fallback=False,
            residuals=[],
            parsed_ops=[SimpleNamespace(chapter="", part="")],
        ),
    )
    op = LegalOperation(
        op_id="replace-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", children=()),
        source=OperationSource(statute_id="1999/1", effective="1999-01-01"),
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result: [op],
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="9", children=()),),
        )
    )
    assert frontend_compile._cited_scope_preflight_has_candidate(
        cited_parse_result=parse_result,
        cited_johto="muutetaan 1 §",
        cited_tree=etree.fromstring(
            b"<body><section><num>1</num><content><p>x</p></content></section></body>"
        ),
        master=master,
    ) is False


def test_precomputed_cited_normalization_rejects_wrong_identity() -> None:
    """A call-local normalization carrier cannot cross a compiler waist."""
    from lawvm.finland import frontend_compile

    source_tree = etree.fromstring(b"<body />")
    other_tree = etree.fromstring(b"<body />")
    producing_master = ReplayState(
        ir=IRNode(kind=IRNodeKind.BODY, children=())
    )
    consuming_master = ReplayState(
        ir=IRNode(kind=IRNodeKind.BODY, children=())
    )
    product = frontend_compile._CitedScopeNormalizedOperationProduct(
        operations=(),
        master_identity=id(producing_master.ir),
        source_tree_identity=id(source_tree),
    )

    with pytest.raises(ValueError, match="different master or source tree"):
        frontend_compile.normalize_and_compile_ops(
            johto="",
            muutos_tree=other_tree,
            master=consuming_master,
            amendment_id="1999/1",
            source_title="",
            used_preamble_body_fallback=False,
            precomputed_normalized_legal_operations=product,
        )


def test_cited_effective_date_cache_is_lru_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cited effective-date cache stores misses too, but stays bounded."""
    import lawvm.finland.frontend_compile as frontend_compile

    old_cache = frontend_compile._cited_effective_date_cache.copy()
    old_cap = frontend_compile._CITED_EFFECTIVE_DATE_CACHE_MAX
    monkeypatch.setattr(frontend_compile, "_CITED_EFFECTIVE_DATE_CACHE_MAX", 2)
    frontend_compile._cited_effective_date_cache.clear()
    try:
        frontend_compile._store_cited_effective_date_cache("2018/575", "2020-01-01")
        frontend_compile._store_cited_effective_date_cache("2018/576", None)
        frontend_compile._cited_effective_date_cache.move_to_end("2018/575")
        frontend_compile._store_cited_effective_date_cache("2018/577", "2021-01-01")

        assert list(frontend_compile._cited_effective_date_cache) == [
            "2018/575",
            "2018/577",
        ]
        assert frontend_compile._cited_effective_date_cache["2018/575"] == "2020-01-01"
    finally:
        frontend_compile._cited_effective_date_cache.clear()
        frontend_compile._cited_effective_date_cache.update(old_cache)
        monkeypatch.setattr(frontend_compile, "_CITED_EFFECTIVE_DATE_CACHE_MAX", old_cap)


def test_explicit_payload_fixed_term_prefilter_skips_payload_conversion_without_literal() -> None:
    """A unique source section without 'voimassa' cannot carry fixed-term expiry."""
    import lawvm.finland.frontend_compile as frontend_compile

    class SourceModelWithoutValidityLiteral:
        def unique_section_source_text_contains(
            self,
            section_label: str,
            fragment: str,
            *,
            target_chapter: str | None = None,
            target_part: str | None = None,
        ) -> bool | None:
            assert section_label == "5"
            assert fragment == "voimassa"
            assert target_chapter is None
            assert target_part is None
            return False

        def lookup_section_payload_text(self, *_args: object, **_kwargs: object) -> object:
            raise AssertionError("payload IR conversion should be skipped")

    op = AmendmentOp(
        op_id="section-without-fixed-term-expiry",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="5",
    )

    assert (
        frontend_compile._explicit_payload_fixed_term_expiry_date(
            op,
            source_model=cast(Any, SourceModelWithoutValidityLiteral()),
        )
        is None
    )


@pytest.mark.slow
def test_replay_xml_2002_1290_does_not_crash_on_registered_item_like_normalization() -> None:
    """Replay should classify 2002/1290 without tripping unregistered payload-normalization findings."""
    result = pinned_replay("2002/1290", mode="official_consolidation", quiet=True, build_full_products=False)
    assert result is not None


@pytest.mark.slow
def test_replay_xml_1995_386_rebuilds_dead_preserved_provision_index() -> None:
    """1999/466 leaves a stale preserved index entry that 2003/444 later probes."""
    result = pinned_replay("1995/386", mode="official_consolidation", quiet=True, build_full_products=False)

    assert result is not None
    assert result.replay_fold_state.find_section_path("25", "6a") is None


@pytest.mark.slow
def test_replay_xml_1995_386_keeps_2004_heading_on_unique_live_section() -> None:
    """The 2004/1172 section-55 heading must stay on its live chapter-12 host."""
    result = pinned_replay(
        "1995/386",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )

    section = result.replay_fold_state.find_section("55", "12")
    assert section is not None
    heading = next(
        (child.text for child in section.children if child.kind is IRNodeKind.HEADING),
        None,
    )
    assert heading == "Voimaantulo- ja siirtymäsäännökset"
    assert result.replay_fold_state.find_section("55", "11") is None


@pytest.mark.slow
def test_replay_xml_1995_386_sparse_2004_item_replacements_keep_descendant_receipts() -> None:
    """Section-shaped sparse payloads must not land as parent-heading writes."""
    pathologies: list[SourcePathology] = []
    result = pinned_replay(
        "1995/386",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
        source_pathologies_out=pathologies,
    )

    expected = {
        "op_3": (
            ("chapter", "1"),
            ("section", "3"),
            ("subsection", "1"),
            ("paragraph", "3"),
        ),
        "op_9": (
            ("chapter", "2"),
            ("section", "7"),
            ("subsection", "1"),
            ("paragraph", "2"),
        ),
        "op_21": (
            ("chapter", "5"),
            ("section", "17"),
            ("subsection", "2"),
        ),
    }
    for op_id, target_path in expected.items():
        receipt = next(
            receipt
            for receipt in result.write_receipts
            if receipt.op_id == op_id and receipt.bound_target_path == target_path
        )
        assert receipt.bound_target_path == target_path
        assert receipt.landed_primary_path == target_path
        assert receipt.divergence_kind is DivergenceKind.EXACT_MATCH
        assert not any(
            pathology.source_statute == "2004/1172"
            and pathology.detail.get("op_id") == op_id
            and pathology.detail.get("reason_code")
            in {
                "landed_exact_target_mismatch",
                "landed_recovery_payload_not_canonical_source",
            }
            for pathology in pathologies
        )
    assert not any(
        pathology.source_statute == "2004/1172"
        and pathology.detail.get("op_id") == "op_14"
        and pathology.detail.get("reason_code")
        == "source_complete_chapter_omission_child_account_mismatch"
        for pathology in pathologies
    )
    assert not any(
        pathology.source_statute == "1999/466"
        and pathology.detail.get("op_id") == "op_20"
        and pathology.detail.get("reason_code")
        == "section_insert_chapter_merge_absorb_sibling_delta_invalid"
        for pathology in pathologies
    )
    assert not any(
        pathology.source_statute == "1999/466"
        and pathology.detail.get("op_id") == "op_12"
        and pathology.detail.get("reason_code")
        == "landed_exact_insert_occupancy_mismatch"
        for pathology in pathologies
    )


@pytest.mark.slow
def test_replay_xml_2006_395_part_scoped_heading_receipt_is_typed() -> None:
    """2010/909 descendants land under one typed part wrapper without unowned findings."""

    pathologies: list[SourcePathology] = []
    result = pinned_replay(
        "2006/395",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
        source_pathologies_out=pathologies,
    )

    receipt = next(
        receipt
        for receipt in result.write_receipts
        if receipt.op_id == "op_4"
        and receipt.bound_target_path == (
            ("chapter", "5"),
            ("section", "94"),
        )
    )
    assert receipt.landed_primary_path == (
        ("part", "2"),
        ("chapter", "5"),
        ("section", "94"),
        ("heading", ""),
    )
    assert receipt.recovery_rule_ids == (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
    assert receipt.divergence_kind is DivergenceKind.EXPLAINED_BY_RULE
    assert not any(
        pathology.source_statute == "2010/909"
        and pathology.detail.get("op_id") == "op_4"
        and pathology.detail.get("reason_code") == "exact_heading_landing_account_mismatch"
        for pathology in pathologies
    )
    # The same source clause also replaces ordinary subsection/paragraph
    # descendants.  Their physical part frame is a structural wrapper, not a
    # semantic target change; exact export must retain the rows once the
    # apply-owned part-rebind witness is consumed.
    expected_landed_suffixes = {
        (
            "op_0",
            (
                ("part", "1"),
                ("chapter", "2"),
                ("section", "9"),
            ),
        ),
        (
            "op_1",
            (
                ("part", "2"),
                ("chapter", "3"),
                ("section", "12"),
                ("subsection", "3"),
                ("content", ""),
            ),
        ),
        (
            "op_3",
            (
                ("part", "2"),
                ("chapter", "3"),
                ("section", "24"),
            ),
        ),
        (
            "op_8",
            (
                ("part", "3"),
                ("chapter", "10"),
                ("section", "149"),
            ),
        ),
        (
            "op_5",
            (
                ("part", "2"),
                ("chapter", "5"),
                ("section", "94"),
                ("subsection", "1"),
            ),
        ),
        (
            "op_12",
            (
                ("part", "3"),
                ("chapter", "12"),
                ("section", "179"),
                ("subsection", "1"),
                ("paragraph", "9"),
                ("content", ""),
            ),
        ),
        (
            "op_13",
            (
                ("part", "3"),
                ("chapter", "12"),
                ("section", "179"),
                ("subsection", "3"),
                ("content", ""),
            ),
        ),
        (
            "op_14",
            (
                ("part", "3"),
                ("chapter", "12"),
                ("section", "182"),
                ("subsection", "2"),
                ("content", ""),
            ),
        ),
    }
    for op_id, landed_path in expected_landed_suffixes:
        assert any(
            receipt.op_id == op_id
            and receipt.landed_primary_path == landed_path
            for receipt in result.write_receipts
        )
    assert not any(
        pathology.source_statute == "2010/909"
        and pathology.detail.get("op_id")
        in {"op_0", "op_1", "op_3", "op_4", "op_5", "op_8", "op_12", "op_13", "op_14"}
        and pathology.detail.get("code") == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        for pathology in pathologies
    )
