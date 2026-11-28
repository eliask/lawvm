"""Isolation tests for pure helpers extracted from uncovered-body recovery.

These cover the stateless label/heading/part helpers lifted out of the
``_recover_uncovered_body_ops`` closure cascade so they can be tested without
constructing a full ReplayState.
"""
from typing import Any, cast

import lxml.etree as etree

import pytest

from lawvm.core.compile_result import SourcePathology
from lawvm.core.coverage import CoverageClaim, CoverageGap, CoverageReport, CoverageUnit
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.uncovered_recovery_runner import _UncoveredRecoveryRun
from lawvm.finland.uncovered_recovery_support import (
    ChapterPayloadOutcome,
    ChapterPayloadOwnershipRequest,
    PreGuardRequest,
    PreGuardVerdict,
    UncoveredRopDraft,
    build_uncovered_rop,
    _evaluate_chapter_payload_ownership,
    _evaluate_pre_guards,
    _next_letter_label,
    _part_label_from_path,
    merge_group_ops_for_section,
    _section_heading_text,
    _uncovered_disposition_for_op_id,
)
from lawvm.finland.future_repeal import RepealTargetRef
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.johto_scope_mentions import (
    collect_johto_insert_section_targets,
    collect_johto_named_subprovision_section_targets,
)
from lawvm.finland.uncovered_chapter_scaffold import (
    FI_RECOVERY_UNCOVERED_CHAPTER_MIGRATED_SECTION_SNAPSHOT_RULE_ID,
    FI_RECOVERY_UNCOVERED_CHAPTER_SCAFFOLD_RULE_ID,
    UncoveredChapterMigratedSectionSnapshotDraft,
    UncoveredChapterScaffoldDraft,
    build_uncovered_chapter_migrated_section_snapshot_lo,
    build_uncovered_chapter_scaffold_lo,
    prove_uncovered_chapter_migrated_section_snapshot_omissions,
)
from lawvm.finland.apply_supplemental_recovery import _emit_chapter_scaffold_ops
from lawvm.finland.amendment_chapter_precreate import (
    ChapterMembershipMigration,
    ChapterRef,
)
from lawvm.finland.statute import ReplayState
from lawvm.finland.uncovered_recovery_state import (
    RecoveryState,
    UncoveredCandidateAudit,
    UncoveredRecoveryGuards,
    uncovered_section_key as _uncovered_section_key,
)
from lawvm.finland.uncovered_recovery_context import build_uncovered_recovery_context
from lawvm.finland.uncovered_recovery_context import UncoveredRecoveryContext
from lawvm.finland.uncovered_recovery_prepare import (
    UncoveredRecoveryPreparationRequest,
    _build_peg_covered_sets,
    prepare_uncovered_body_recovery,
)
from lawvm.finland.body_coverage import BodyCoveragePayloadRef
from lawvm.finland.uncovered_recovery_iteration import (
    FI_PAYLOAD_FREE_CHAPTER_REPLACE_CHILD_RULE_ID,
    UncoveredSectionCandidate,
    peg_owned_section_targets,
    run_uncovered_candidate_iteration,
)
from lawvm.core.compile_result import StrictProfile
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.phase_result import Finding
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
from lawvm.finland.ops import OpType, AmendmentOp
from lawvm.finland.statute import StatuteContext
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.finland.target_selector_codec import AmendmentOpV1Record, TargetSelectorCodecV1
from lawvm.finland.target_selector_facades import fi_chapter_target, fi_part_target, fi_section_target
from lawvm.finland.uncovered_body_recovery import (
    UncoveredBodyRecoveryRequest,
    UncoveredBodyRecoveryResult,
    UncoveredBodyRecoverySinks,
    recover_uncovered_body_ops,
)
from lawvm.finland.target_version_recovery import TargetVersionRecoveryBinding

def _op_cols(
    *,
    target_unit_kind: str = "section",
    target_section: str = "",
    target_chapter: str | None = None,
    target_part: str | None = None,
    target_paragraph: int | None = None,
    target_item: str | None = None,
    target_subitem: str | None = None,
    target_special: str | None = None,
) -> AmendmentOpV1Record:
    """Build the ``target_cols`` projection a duck-typed op shim must expose.

    W6 Phase C: the uncovered-recovery helpers read an op's target through the
    typed ``op.target_cols`` accessor, so a ``SimpleNamespace`` op stand-in must
    carry one too.
    """
    return AmendmentOpV1Record(
        target_unit_kind=cast(Any, target_unit_kind),
        target_section=target_section,
        target_chapter=target_chapter,
        target_part=target_part,
        target_paragraph=target_paragraph,
        target_item=target_item,
        target_subitem=target_subitem,
        target_special=target_special,
    )


def _section_with_heading(text: str) -> IRNode:
    heading = IRNode(kind=IRNodeKind.HEADING, text=text)
    return IRNode(kind=IRNodeKind.SECTION, label="1", children=(heading,))


def test_peg_covered_sets_uses_typed_selector_without_legacy_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production PEG coverage guard owns target scope on ``TargetSelector``."""

    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(b"<akomaNtoso><act><body/></act></akomaNtoso>")
    )
    op = AmendmentOp(
        op_id="replace_28",
        op_type=OpType.REPLACE,
        **fi_section_target("28", part="2", chapter="3"),
    )

    def _forbidden_legacy_projection(_: object) -> object:
        raise AssertionError("PEG covered-set guard must not project target_cols")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    assert _build_peg_covered_sets([op], [], source_model) == {
        _uncovered_section_key(part="2", chapter="3", section="28")
    }


def test_section_scoped_group_ops_uses_typed_selector_without_legacy_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The omission-merge group selector owns target scope on ``TargetSelector``."""

    matching = AmendmentOp(
        op_id="replace_4_moment_1",
        op_type=OpType.REPLACE,
        **fi_section_target("4", part="2", chapter="11", subsection=1),
    )
    wrong_chapter = AmendmentOp(
        op_id="replace_4_other_chapter",
        op_type=OpType.REPLACE,
        **fi_section_target("4", part="2", chapter="12", subsection=1),
    )
    item_scoped = AmendmentOp(
        op_id="replace_4_item_1",
        op_type=OpType.REPLACE,
        **fi_section_target("4", part="2", chapter="11", subsection=1, item="1"),
    )

    def _forbidden_legacy_projection(_: object) -> object:
        raise AssertionError("section-scoped group selection must not project target_cols")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    assert merge_group_ops_for_section(
        [matching, wrong_chapter, item_scoped],
        label="4",
        amend_chapter_label="11",
        amend_part_label="2",
        johto_moment_targets={},
    ) == [matching]


def test_section_heading_text_normalizes_and_lowercases() -> None:
    node = _section_with_heading("  Voimaantulo   Säännös ")
    assert _section_heading_text(node) == "voimaantulo säännös"


def test_section_heading_text_empty_when_no_heading() -> None:
    node = IRNode(kind=IRNodeKind.SECTION, label="1", children=())
    assert _section_heading_text(node) == ""


def test_next_letter_label_bare_number_gets_a() -> None:
    assert _next_letter_label("18") == "18a"


def test_next_letter_label_advances_suffix() -> None:
    assert _next_letter_label("18a") == "18b"


def test_next_letter_label_stops_at_z() -> None:
    assert _next_letter_label("18z") is None


def test_next_letter_label_rejects_non_numeric() -> None:
    assert _next_letter_label("foo") is None


def test_part_label_from_path_finds_part() -> None:
    path = (("part", "2"), ("chapter", "3"), ("section", "5"))
    assert _part_label_from_path(path) == "2"


def test_peg_owned_section_targets_do_not_treat_relabel_source_as_payload_owner() -> None:
    op = AmendmentOp(
        op_id="renumber_64_to_70",
        op_type=OpType.RENUMBER,
        lo=LegalOperation(
            op_id="renumber_64_to_70",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("chapter", "8"), ("section", "64"))),
            destination=LegalAddress(path=(("section", "70"),)),
        ),
        witness_rule_id="fi.current_section_renumber_tail",
    )

    owned = peg_owned_section_targets([op])

    assert ("8", "64") not in owned.by_chapter
    assert "64" not in owned.labels


def test_peg_owned_section_targets_uses_typed_selector_without_legacy_projection(monkeypatch: Any) -> None:
    op = AmendmentOp(
        op_id="replace_section_4",
        op_type=OpType.REPLACE,
        **fi_section_target("4", chapter="11"),
    )

    def _forbidden_projection(_selector: Any) -> Any:
        raise AssertionError("PEG-owned target partition must not project target_cols")

    monkeypatch.setattr(
        "lawvm.finland.target_selector_codec.TargetSelectorCodecV1.to_legacy",
        staticmethod(_forbidden_projection),
    )

    owned = peg_owned_section_targets([op])

    assert owned.by_chapter == frozenset({("11", "4")})


def test_payload_free_whole_chapter_replace_does_not_hide_child_by_label_collision() -> None:
    """A rejected chapter shell leaves its exact body children for recovery."""
    chapter_replace = AmendmentOp(
        op_id="replace_chapter_16",
        op_type=OpType.REPLACE,
        target_unit_kind="chapter",
        target_section="16",
        lo=LegalOperation(
            op_id="replace_chapter_16",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "16"),)),
            payload=None,
        ),
    )
    other_section = AmendmentOp(
        op_id="replace_section_2",
        op_type=OpType.REPLACE,
        **fi_section_target("2", chapter="18"),
    )

    owned = peg_owned_section_targets([chapter_replace, other_section])

    assert (None, "16") in owned.payload_free_chapter_replacements
    assert "2" in owned.labels

    class _Processor:
        def __init__(self) -> None:
            self.processed: list[UncoveredSectionCandidate] = []
            self.skipped: list[tuple[str, str, str | None]] = []

        def process_section_candidate(self, candidate: UncoveredSectionCandidate) -> None:
            self.processed.append(candidate)

        def record_skip(
            self,
            reason: str,
            label: str,
            amend_chapter_label: str | None,
            amend_part_label: str | None = None,
        ) -> None:
            self.skipped.append((reason, label, amend_chapter_label))

    unit = CoverageUnit(
        unit_id="section_16_2",
        kind="section",
        observed_label="2",
        parent_label="16",
        payload_ref=BodyCoveragePayloadRef(
            unit_id="section:16/2",
            unit_kind="section",
            label="2",
            chapter="16",
        ),
    )
    processor = _Processor()
    run_uncovered_candidate_iteration(
        supplemental_candidates=(
            CoverageGap(
                unit=unit,
                disposition="supplemental_candidate",
                suggested_target=None,
            ),
        ),
        peg_owned_targets=owned,
        processor=processor,
    )

    assert [(candidate.label, candidate.amend_chapter_label) for candidate in processor.processed] == [
        ("2", "16")
    ]
    assert processor.processed[0].admission_rule_id == (
        FI_PAYLOAD_FREE_CHAPTER_REPLACE_CHILD_RULE_ID
    )
    assert processor.skipped == []


def test_uncovered_context_treats_named_subprovision_as_non_whole_section_scope() -> None:
    ctx = build_uncovered_recovery_context(
        preamble_text=(
            "muutetaan tieliikenneasetuksen (182/1982) 16 §:n merkkiä 317 "
            "koskeva kohta ja 18 §:n merkkejä 416, 417 ja 426 koskevat kohdat, "
            "sellaisina kuin ne ovat asetuksessa 328/1994, seuraavasti:"
        ),
        ops=[],
        new_chapter_labels=None,
    )

    assert "16" in ctx.johto_mentioned_labels
    assert "16" in ctx.johto_named_subprovision_section_targets
    assert "16" not in ctx.johto_whole_section_targets


def test_named_subprovision_prefilter_keeps_descriptor_and_skips_numeric_kohta() -> None:
    for text, section in (
        ("muutetaan 16 §:n merkkiä 317 koskeva kohta", "16"),
        ("muutetaan 8 §:n 1 ryhmän f kohta", "8"),
        ("muutetaan 1 §:n Hämeen lääniä koskeva kohta", "1"),
        ("muutetaan 14 §:n vekseliä koskeva kohta", "14"),
    ):
        assert collect_johto_named_subprovision_section_targets(text) == frozenset(
            {section}
        )
    assert collect_johto_named_subprovision_section_targets(
        "muutetaan 16 §:n 1 momentin 8 kohta"
    ) == frozenset()


def test_collect_johto_insert_section_targets_reads_uusi_section_not_moment() -> None:
    targets = collect_johto_insert_section_targets(
        "lisätään 2 §:ään uusi 9 ja 10 mom. ja asetukseen uusi 27 § seuraavasti:"
    )

    assert targets == frozenset({"27"})


def test_collect_johto_insert_section_targets_reads_spaced_lettered_section_list() -> None:
    targets = collect_johto_insert_section_targets(
        "lisätään lakiin uusi 51 a, 51 b, 51 c ja 59 d § seuraavasti:"
    )

    assert targets == frozenset({"51a", "51b", "51c", "59d"})


def test_collect_johto_insert_section_targets_does_not_treat_lettered_moment_as_section() -> None:
    targets = collect_johto_insert_section_targets(
        "lisätään 51 §:ään uusi 2 a momentti seuraavasti:"
    )

    assert targets == frozenset()


def test_part_label_from_path_none_when_absent() -> None:
    assert _part_label_from_path((("chapter", "3"), ("section", "5"))) is None
    assert _part_label_from_path(None) is None


def test_uncovered_recovery_context_records_relabel_destinations(
    monkeypatch: Any,
) -> None:
    op = AmendmentOp(
        op_id="renumber_5_to_5a",
        op_type=OpType.RENUMBER,
        lo=LegalOperation(
            op_id="renumber_5_to_5a",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(
                path=(
                    ("part", "II"),
                    ("chapter", "3"),
                    ("section", "5"),
                )
            ),
            destination=LegalAddress(
                path=(
                    ("part", "II"),
                    ("chapter", "7"),
                    ("section", "5a"),
                )
            ),
        ),
    )

    def _forbidden_projection(_selector: Any) -> Any:
        raise AssertionError("relabel context must not project target_cols")

    monkeypatch.setattr(
        "lawvm.finland.target_selector_codec.TargetSelectorCodecV1.to_legacy",
        staticmethod(_forbidden_projection),
    )

    context = build_uncovered_recovery_context(
        preamble_text="",
        ops=[op],
        new_chapter_labels={"4"},
    )

    assert context.relabel_destination_sections == frozenset({
        _uncovered_section_key(part="II", chapter="7", section="5a")
    })
    assert context.owned_chapter_labels == frozenset({"4"})


# --- UncoveredCandidateAudit invariants ---


def test_audit_requires_section() -> None:
    with pytest.raises(ValueError, match="section"):
        UncoveredCandidateAudit(section="", chapter="", part="", disposition="SKIP", reason="x")


def test_audit_recovered_requires_op_id() -> None:
    with pytest.raises(ValueError, match="op_id"):
        UncoveredCandidateAudit(
            section="5", chapter="3", part="", disposition="INSERT", reason="x", op_id=""
        )


def test_audit_skip_allows_empty_op_id() -> None:
    audit = UncoveredCandidateAudit(
        section="5", chapter="3", part="", disposition="SKIP", reason="cross_chapter"
    )
    assert audit.op_id == ""


def test_audit_replace_with_op_id_ok() -> None:
    audit = UncoveredCandidateAudit(
        section="5", chapter="3", part="", disposition="REPLACE", reason="r", op_id="uncovered_replace_5"
    )
    assert audit.disposition == "REPLACE"


# --- _uncovered_disposition_for_op_id mapping ---


def test_disposition_for_op_id_maps_known_prefixes() -> None:
    assert _uncovered_disposition_for_op_id("uncov_chapter_adopt_5")[0] == "ADOPT"
    assert _uncovered_disposition_for_op_id("uncovered_replace_5")[0] == "REPLACE"
    assert _uncovered_disposition_for_op_id("uncovered_merge_5")[0] == "MERGE"
    assert _uncovered_disposition_for_op_id("uncovered_insert_5")[0] == "INSERT"


def test_disposition_for_op_id_falls_back_to_insert() -> None:
    disposition, reason = _uncovered_disposition_for_op_id("mystery_op")
    assert disposition == "INSERT"
    assert reason == "recovered"


def test_uncovered_chapter_scaffold_lo_has_stable_witness_rule_id() -> None:
    payload = IRNode(kind=IRNodeKind.CHAPTER, label="7a")
    source = OperationSource(statute_id="2020/1", effective="2020-01-01")
    lo = build_uncovered_chapter_scaffold_lo(
        UncoveredChapterScaffoldDraft(
            op_id="pseudo_chapter_create_root_7a",
            path=(("chapter", "7a"),),
            payload=payload,
            source=source,
            amendment_id="2020/1",
        )
    )

    assert lo.action is StructuralAction.INSERT
    assert lo.target.path == (("chapter", "7a"),)
    assert lo.payload is payload
    assert lo.source is source
    assert lo.group_id == "finland-johto:2020/1"
    assert lo.witness_rule_id == FI_RECOVERY_UNCOVERED_CHAPTER_SCAFFOLD_RULE_ID


def test_uncovered_body_builder_mints_neutral_operation() -> None:
    payload = IRNode(kind=IRNodeKind.SECTION, label="3", text="body")
    source = OperationSource(statute_id="2020/1", effective="2020-01-01")
    rop = build_uncovered_rop(
        UncoveredRopDraft(
            op_type=OpType.INSERT,
            target_label="3",
            target_chapter="7",
            target_part=None,
            muutos_ir=payload,
            op_id="uncovered_insert_3",
        ),
        amendment_id="2020/1",
        op_source=source,
    )

    lo = rop.op.lo
    assert lo is not None
    assert lo.action is StructuralAction.INSERT
    assert lo.target == LegalAddress(
        path=(("chapter", "7"), ("section", "3"))
    )
    assert lo.payload is payload
    assert lo.source is source
    assert lo.op_id == rop.op_id == "uncovered_insert_3"
    assert lo.witness_rule_id == "fi.recovery.uncovered_body"


def test_uncovered_body_builder_rebinds_validated_target_version_selector() -> None:
    """Recovery carries one validated cited-version dependency onto its LO."""

    binding = TargetVersionRecoveryBinding(
        target_label="160",
        cited_statute_id="2007/360",
        rule_id="fi.target_version_binding",
        source_span=(12, 20),
    )
    rop = build_uncovered_rop(
        UncoveredRopDraft(
            op_type=OpType.REPLACE,
            target_label="160",
            target_chapter=None,
            target_part=None,
            muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="160"),
            op_id="uncovered_replace_160",
            target_version_binding=binding,
        ),
        amendment_id="2023/389",
        op_source=OperationSource(statute_id="2023/389"),
    )

    assert rop.target_version_statute_id == "2007/360"
    assert rop.op.target_version_statute_id == "2007/360"
    assert rop.op.lo is not None
    dependency = rop.op.lo.target_version_dependency
    assert dependency is not None
    assert dependency.source_statute_id == "2007/360"
    assert dependency.target == LegalAddress(path=(("section", "160"),))
    assert dependency.source_span == (12, 20)


def test_uncovered_chapter_migrated_section_snapshot_requires_exact_typed_destination() -> None:
    migration = ChapterMembershipMigration(
        section_label="14",
        part_label="",
        chapter_label="2a",
        from_path=(("section", "14"),),
        to_path=(("chapter", "2a"), ("section", "14")),
        from_legal_path=(("section", "14"),),
        to_legal_path=(("chapter", "2a"), ("section", "14")),
    )
    source = OperationSource(statute_id="2017/52", effective="2017-11-01")
    lo = build_uncovered_chapter_migrated_section_snapshot_lo(
        UncoveredChapterMigratedSectionSnapshotDraft(
            migration=migration,
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="14",
                text="migrated post-apply state",
            ),
            source=source,
            amendment_id="2017/52",
        )
    )

    assert lo.action is StructuralAction.REPLACE
    assert lo.target == LegalAddress(
        path=(("chapter", "2a"), ("section", "14"))
    )
    assert lo.payload is not None
    assert lo.snapshot_ownership == "complete_subtree"
    assert "lawvm_tail_policy" not in lo.payload.attrs
    assert "lawvm_payload_completeness_kind" not in lo.payload.attrs
    assert lo.witness_rule_id == (
        FI_RECOVERY_UNCOVERED_CHAPTER_MIGRATED_SECTION_SNAPSHOT_RULE_ID
    )

    with pytest.raises(ValueError, match="label must match"):
        build_uncovered_chapter_migrated_section_snapshot_lo(
            UncoveredChapterMigratedSectionSnapshotDraft(
                migration=migration,
                payload=IRNode(
                    kind=IRNodeKind.SECTION,
                    label="15",
                    text="wrong destination",
                ),
                source=source,
                amendment_id="2017/52",
            )
        )
    with pytest.raises(ValueError, match="effective-date witnesses"):
        build_uncovered_chapter_migrated_section_snapshot_lo(
            UncoveredChapterMigratedSectionSnapshotDraft(
                migration=migration,
                payload=IRNode(
                    kind=IRNodeKind.SECTION,
                    label="14",
                    text="missing temporal witness",
                ),
                source=OperationSource(statute_id="2017/52"),
                amendment_id="2017/52",
            )
        )


def test_chapter_migration_snapshot_absent_destination_emits_blocking_residual() -> None:
    migration = ChapterMembershipMigration(
        section_label="14",
        part_label="",
        chapter_label="2a",
        from_path=(("section", "14"),),
        to_path=(("chapter", "2a"), ("section", "14")),
        from_legal_path=(("section", "14"),),
        to_legal_path=(("chapter", "2a"), ("section", "14")),
    )
    lo_ops: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    _emit_chapter_scaffold_ops(
        state=ReplayState(
            ir=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.CHAPTER, label="2a"),),
            )
        ),
        chapter_refs=(ChapterRef(part_label="", chapter_label="2a"),),
        op_id_prefix="uncov_chapter_create",
        source=OperationSource(
            statute_id="2017/52",
            effective="2017-11-01",
            raw_text="lisätään uusi 2 a luku",
        ),
        amendment_id="2017/52",
        lo_ops_out=lo_ops,
        source_pathologies_out=pathologies,
        log_label="test",
        chapter_membership_migrations=(migration,),
    )

    assert [op.witness_rule_id for op in lo_ops] == [
        FI_RECOVERY_UNCOVERED_CHAPTER_SCAFFOLD_RULE_ID
    ]
    assert len(pathologies) == 1
    pathology = pathologies[0]
    assert pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
    assert pathology.detail["reason_code"] == (
        "chapter_membership_migration_destination_absent"
    )
    assert pathology.detail["source_clause"] == "lisätään uusi 2 a luku"
    assert pathology.detail["strict_disposition"] == "block"


def test_chapter_migration_snapshot_unqualified_source_emits_blocking_residual() -> None:
    migration = ChapterMembershipMigration(
        section_label="14",
        part_label="",
        chapter_label="2a",
        from_path=(("section", "14"),),
        to_path=(("chapter", "2a"), ("section", "14")),
        from_legal_path=(("section", "14"),),
        to_legal_path=(("chapter", "2a"), ("section", "14")),
    )
    lo_ops: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    _emit_chapter_scaffold_ops(
        state=ReplayState(
            ir=IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2a",
                        children=(IRNode(kind=IRNodeKind.SECTION, label="14"),),
                    ),
                ),
            )
        ),
        chapter_refs=(ChapterRef(part_label="", chapter_label="2a"),),
        op_id_prefix="uncov_chapter_create",
        source=OperationSource(
            statute_id="2017/52",
            raw_text="lisätään uusi 2 a luku",
        ),
        amendment_id="2017/52",
        lo_ops_out=lo_ops,
        source_pathologies_out=pathologies,
        log_label="test",
        chapter_membership_migrations=(migration,),
    )

    assert len(lo_ops) == 1
    assert len(pathologies) == 1
    pathology = pathologies[0]
    assert pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
    assert pathology.detail["reason_code"] == (
        "chapter_membership_migration_snapshot_source_witness_unqualified"
    )
    assert pathology.detail["strict_disposition"] == "block"


def test_chapter_migration_snapshot_proves_omitted_base_subsections() -> None:
    migration = ChapterMembershipMigration(
        section_label="14",
        part_label="",
        chapter_label="2a",
        from_path=(("hcontainer", ""), ("section", "14")),
        to_path=(("chapter", "2a"), ("section", "14")),
        from_legal_path=(("section", "14"),),
        to_legal_path=(("chapter", "2a"), ("section", "14")),
    )
    source = OperationSource(statute_id="2017/52", effective="2017-11-01")
    snapshot = build_uncovered_chapter_migrated_section_snapshot_lo(
        UncoveredChapterMigratedSectionSnapshotDraft(
            migration=migration,
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="14",
                children=(
                    IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                ),
            ),
            source=source,
            amendment_id="2017/52",
        )
    )
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="14",
                        children=(
                            IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                            IRNode(kind=IRNodeKind.SUBSECTION, label="2"),
                            IRNode(kind=IRNodeKind.SUBSECTION, label="3"),
                        ),
                    ),
                ),
            ),
        ),
    )

    proof = prove_uncovered_chapter_migrated_section_snapshot_omissions(
        snapshot=snapshot,
        migration=migration,
        base_ir=base_ir,
    )

    assert proof is not None
    assert proof.base_subsection_labels == ("1", "2", "3")
    assert proof.payload_subsection_labels == ("1",)
    assert proof.omitted_subsection_labels == ("2", "3")


@pytest.mark.parametrize(
    ("parent_id", "reason_code"),
    (
        # 1868/31-000 no longer emits a chapter-membership migration after the
        # active timeline owner handoff; it remains covered by the broader
        # replay totality tests, but must not be relabeled with an unrelated
        # migration pathology here.
        ("1978/38", "chapter_membership_migration_destination_absent"),
        ("1992/480", "chapter_membership_migration_destination_absent"),
        (
            "1995/509",
            "chapter_membership_migration_snapshot_source_witness_unqualified",
        ),
    ),
)
def test_real_chapter_migration_snapshot_failure_is_accounted_without_crash(
    parent_id: str,
    reason_code: str,
) -> None:
    from tests.corpus_pin_helpers import pinned_replay

    lo_ops: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []

    pinned_replay(
        parent_id,
        mode="legal_pit",
        quiet=True,
        build_full_products=False,
        lo_ops_out=lo_ops,
        source_pathologies_out=pathologies,
    )

    assert lo_ops
    matches = [
        pathology
        for pathology in pathologies
        if pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and pathology.detail.get("reason_code") == reason_code
    ]
    assert matches
    assert all(
        pathology.detail.get("strict_disposition") == "block"
        for pathology in matches
    )


def test_real_chapter_migration_nonwitness_replays_without_invented_pathology() -> None:
    """Do not manufacture a migration residual when no migration is emitted."""

    from tests.corpus_pin_helpers import pinned_replay

    lo_ops: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    pinned_replay(
        "1868/31-000",
        mode="legal_pit",
        quiet=True,
        build_full_products=False,
        lo_ops_out=lo_ops,
        source_pathologies_out=pathologies,
    )

    assert lo_ops
    assert not any(
        pathology.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and (pathology.detail.get("reason_code", "")).startswith(
            "chapter_membership_migration_"
        )
        for pathology in pathologies
    )


# --- RecoveryState skip + audit bookkeeping ---


def _empty_state(findings_out: list | None) -> RecoveryState:
    guards = UncoveredRecoveryGuards(
        covered_sections=set(),
        chapter_payload_owned_sections=set(),
        relabel_destination_sections=set(),
    )
    return RecoveryState(
        amendment_id="2020/1",
        op_source=None,
        findings_out=findings_out,
        guards=guards,
    )


def test_record_skip_appends_audit_and_dedups_findings() -> None:
    findings: list = []
    rstate = _empty_state(findings)
    rstate.record_skip("cross_chapter", "5", "3", None)
    rstate.record_skip("cross_chapter", "5", "3", None)  # duplicate finding
    # One de-duplicated finding, but both calls leave an audit trail entry.
    assert len(findings) == 1
    assert len(rstate.audits) == 2
    assert all(a.disposition == "SKIP" for a in rstate.audits)


def test_record_skip_audit_without_findings_sink() -> None:
    rstate = _empty_state(None)
    rstate.record_skip("johto_guard", "7", "2", None)
    # Audit trail records even when no findings sink is provided.
    assert len(rstate.audits) == 1
    assert rstate.audits[0].section == "7"


def test_mark_covered_then_already_recovered_independent() -> None:
    rstate = _empty_state([])
    rstate.mark_covered(part=None, chapter="3", section="5")
    # mark_covered touches guards, not the recovered-key set.
    assert rstate.guards.is_covered(part=None, chapter="3", section="5")
    assert not rstate.already_recovered(section="5", chapter="3")


def test_chapter_disposition_mixed_finding() -> None:
    findings: list = []
    rstate = _empty_state(findings)
    rstate.note_chapter_disposition("4", "adopted")
    rstate.note_chapter_disposition("4", "owned")
    rstate.note_chapter_disposition("5", "owned")  # only owned → no mixed finding
    rstate.emit_chapter_payload_mixed_findings()
    assert len(findings) == 1  # only chapter 4 has both adopted and owned


def test_prepare_skips_preamble_context_when_no_recovery_candidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production preparation seam does not parse a dead recovery lane."""

    tree = etree.fromstring(
        b"""
        <akomaNtoso><act><body>
          <section eId="sec_1"><num>1</num><content><p>text</p></content></section>
        </body></act></akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/8")

    def no_gaps(
        units: list[CoverageUnit],
        claims: list[CoverageClaim],
        **_: object,
    ) -> CoverageReport:
        return CoverageReport(units=tuple(units), claims=tuple(claims), gaps=())

    def context_must_not_run(*_: object, **__: object) -> UncoveredRecoveryContext:
        raise AssertionError("dead recovery lane built preamble context")

    monkeypatch.setattr(
        AmendmentSourceModel,
        "build_uncovered_recovery_context",
        context_must_not_run,
    )
    preparation = prepare_uncovered_body_recovery(
        UncoveredRecoveryPreparationRequest(
            statute_id="2000/1",
            amendment_id="2000/8",
            ops=[],
            source_model=model,
            failed_ops_out=None,
            new_chapter_labels=None,
            restructure_plans_out=None,
            observations_out=None,
            findings_out=None,
            analyze_coverage_fn=no_gaps,
            assign_body_units_fn=lambda *_args: [],
        )
    )

    assert preparation.has_body
    assert preparation.cov_report.supplemental_candidates() == ()
    assert preparation.context == UncoveredRecoveryContext.empty()


# --- _UncoveredRecoveryRun decision helpers ---


class _MinimalRunState:
    duplicate_section_labels: set[str] = set()
    ir = IRNode(kind=IRNodeKind.BODY)

    def find_section_path(
        self,
        label: str,
        chapter_num: str | None = None,
        *_args: object,
    ) -> None:
        return None


def _empty_run(
    *,
    future_repeals: set[RepealTargetRef] | None = None,
    johto_mentioned_labels: set[str] | None = None,
    johto_mentioned_replaced_chapters: set[str] | None = None,
    owned_chapter_labels: set[str] | None = None,
    part_insert_labels: set[str] | None = None,
    johto_insert_section_targets: set[str] | None = None,
    johto_named_subprovision_section_targets: set[str] | None = None,
) -> _UncoveredRecoveryRun:
    rstate = _empty_state(None)
    return _UncoveredRecoveryRun(
        state=cast(Any, _MinimalRunState()),
        base_ir=IRNode(kind=IRNodeKind.BODY),
        source_model=AmendmentSourceModel.from_tree(
            etree.fromstring(b"<akomaNtoso><act><body/></act></akomaNtoso>")
        ),
        ops=[],
        amendment_id="2020/1",
        future_repeals=future_repeals,
        new_chapter_labels=None,
        has_content_ops=True,
        rstate=rstate,
        recovery_guards=rstate.guards,
        bp_assignments=None,
        johto_mentioned_labels=johto_mentioned_labels or set(),
        johto_moment_targets={},
        johto_numbered_table_targets={},
        johto_whole_section_targets=set(),
        johto_insert_section_targets=johto_insert_section_targets or set(),
        johto_named_subprovision_section_targets=johto_named_subprovision_section_targets or set(),
        johto_insert_subsection_section_targets=set(),
        johto_mentioned_replaced_chapters=johto_mentioned_replaced_chapters or set(),
        moved_section_destinations={},
        owned_chapter_labels=owned_chapter_labels or set(),
        source_owned_insert_chapter_labels=set(),
        part_insert_labels=part_insert_labels or set(),
    )


def test_recovery_run_future_repeal_matches_unscoped_section() -> None:
    run = _empty_run(future_repeals={RepealTargetRef.section("5")})
    assert run.is_future_repealed("5", None)
    assert run.is_future_repealed("5", "3")


def test_recovery_run_future_repeal_matches_chapter_qualified_section() -> None:
    run = _empty_run(future_repeals={RepealTargetRef.section("5", "3")})
    assert run.is_future_repealed("5", "3")
    assert not run.is_future_repealed("5", "4")
    assert not run.is_future_repealed("5", None)


def test_recovery_run_future_repeal_ignores_whole_chapter_repeal() -> None:
    run = _empty_run(future_repeals={RepealTargetRef.chapter("3")})
    assert not run.is_future_repealed("5", "3")


def test_recovery_run_label_gate_allows_base_label_suffix() -> None:
    run = _empty_run(johto_mentioned_labels={"32"})
    assert run.label_allowed_by_johto("32a", None)


def test_recovery_run_label_gate_allows_owned_or_replaced_chapter() -> None:
    run = _empty_run(
        johto_mentioned_labels={"32"},
        johto_mentioned_replaced_chapters={"7"},
        owned_chapter_labels={"4"},
    )
    assert run.label_allowed_by_johto("99", "4")
    assert run.label_allowed_by_johto("99", "7")


def test_recovery_run_label_gate_blocks_unmentioned_unowned_section() -> None:
    run = _empty_run(johto_mentioned_labels={"32"}, owned_chapter_labels={"4"})
    assert not run.label_allowed_by_johto("99", "5")


def test_recovery_run_resolved_relabel_destination_is_not_replaced() -> None:
    """A flat candidate is re-resolved before recovery and receives the typed skip."""
    run = _empty_run()
    run.state = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="10a"),),
                ),
            ),
        )
    )
    run.rstate.findings_out = []
    run.recovery_guards.relabel_destination_sections = {
        _uncovered_section_key(part=None, chapter="3", section="10a")
    }

    run.process_section_candidate(
        UncoveredSectionCandidate(
            label="10a",
            amend_chapter_label=None,
            amend_part_label=None,
            source_ref=BodyCoveragePayloadRef(
                unit_id="section:10a",
                unit_kind="section",
                label="10a",
            ),
        )
    )

    assert run.rstate.result == []
    assert any(
        finding.kind == "APPLY.UNCOVERED_BODY_RELABEL_DESTINATION_OWNED"
        for finding in run.rstate.findings_out
    )


def test_recovery_run_label_gate_allows_part_insert_subtree_sections() -> None:
    run = _empty_run(
        johto_mentioned_labels={"6", "12", "27"},
        part_insert_labels={"5"},
    )
    assert run.label_allowed_by_johto("110", "1", amend_part_label="5")
    assert not run.label_allowed_by_johto("110", "1", amend_part_label="4")


def test_recovery_run_records_explicit_section_insert_target() -> None:
    run = _empty_run(johto_insert_section_targets={"27"})

    assert run.label_has_section_insert_johto_target("27")
    assert not run.label_has_section_insert_johto_target("26a")


def test_uncovered_recovery_context_collects_johto_moment_targets() -> None:
    context = build_uncovered_recovery_context(
        preamble_text="muutetaan 74 §:n 4 momentti ja 75 §:n 3 momentti",
        ops=[],
        new_chapter_labels=set(),
    )
    assert context.johto_moment_targets["74"] == frozenset({4})
    assert context.johto_moment_targets["75"] == frozenset({3})


def test_uncovered_recovery_context_collects_part_insert_labels(
    monkeypatch: Any,
) -> None:
    op = AmendmentOp(
        op_id="insert_part_5",
        op_type=OpType.INSERT,
        **fi_part_target("5"),
    )

    def _forbidden_projection(_selector: Any) -> Any:
        raise AssertionError("part-insert context must not project target_cols")

    monkeypatch.setattr(
        "lawvm.finland.target_selector_codec.TargetSelectorCodecV1.to_legacy",
        staticmethod(_forbidden_projection),
    )

    context = build_uncovered_recovery_context(
        preamble_text="",
        ops=[op],
        new_chapter_labels=set(),
    )
    assert context.part_insert_labels == frozenset({"5"})


# --- PreGuardVerdict invariants + _evaluate_pre_guards ---


def test_pre_guard_verdict_proceed_rejects_reason() -> None:
    with pytest.raises(ValueError, match="must not carry"):
        PreGuardVerdict(True, "x", with_part=False)


def test_pre_guard_verdict_block_requires_reason() -> None:
    with pytest.raises(ValueError, match="must name"):
        PreGuardVerdict(False, None, with_part=False)


def _empty_guards() -> UncoveredRecoveryGuards:
    return UncoveredRecoveryGuards(
        covered_sections=set(),
        chapter_payload_owned_sections=set(),
        relabel_destination_sections=set(),
    )


def test_pre_guards_proceed_when_clean() -> None:
    verdict = _evaluate_pre_guards(
        PreGuardRequest(
            label="5",
            amend_chapter_label="3",
            amend_part_label=None,
            guards=_empty_guards(),
            already_recovered=False,
            moved_section_destinations={},
            bp_assignments=None,
        )
    )
    assert verdict.proceed is True
    assert verdict.skip_reason is None


def test_pre_guards_block_already_recovered() -> None:
    verdict = _evaluate_pre_guards(
        PreGuardRequest(
            label="5",
            amend_chapter_label="3",
            amend_part_label=None,
            guards=_empty_guards(),
            already_recovered=True,
            moved_section_destinations={},
            bp_assignments=None,
        )
    )
    assert verdict.proceed is False
    assert verdict.skip_reason == "duplicate_recovered_candidate"


def test_pre_guards_block_moved_destination_mismatch() -> None:
    verdict = _evaluate_pre_guards(
        PreGuardRequest(
            label="5",
            amend_chapter_label="3",
            amend_part_label=None,
            guards=_empty_guards(),
            already_recovered=False,
            moved_section_destinations={"5": "7"},  # moved to chapter 7, not 3
            bp_assignments=None,
        )
    )
    assert verdict.proceed is False
    assert verdict.skip_reason == "moved_destination_mismatch"


def test_pre_guards_moved_to_declared_chapter_proceeds() -> None:
    verdict = _evaluate_pre_guards(
        PreGuardRequest(
            label="5",
            amend_chapter_label="7",
            amend_part_label=None,
            guards=_empty_guards(),
            already_recovered=False,
            moved_section_destinations={"5": "7"},  # declared chapter matches destination
            bp_assignments=None,
        )
    )
    assert verdict.proceed is True


def test_pre_guards_block_relabel_destination_carries_part() -> None:
    guards = UncoveredRecoveryGuards(
        covered_sections=set(),
        chapter_payload_owned_sections=set(),
        relabel_destination_sections={
            _uncovered_section_key(part=None, chapter="3", section="5")
        },
    )
    verdict = _evaluate_pre_guards(
        PreGuardRequest(
            label="5",
            amend_chapter_label="3",
            amend_part_label=None,
            guards=guards,
            already_recovered=False,
            moved_section_destinations={},
            bp_assignments=None,
        )
    )
    assert verdict.proceed is False
    assert verdict.skip_reason == "same_wave_relabel_destination_owned"
    assert verdict.with_part is True


# --- _evaluate_chapter_payload_ownership ---


def _owned_guards(section: str, chapter: str) -> UncoveredRecoveryGuards:
    return UncoveredRecoveryGuards(
        covered_sections=set(),
        chapter_payload_owned_sections={
            _uncovered_section_key(part=None, chapter=chapter, section=section)
        },
        relabel_destination_sections=set(),
    )


def test_chapter_payload_not_applicable_when_not_owned() -> None:
    verdict = _evaluate_chapter_payload_ownership(
        ChapterPayloadOwnershipRequest(
            label="5",
            amend_chapter_label="3",
            amend_part_label=None,
            guards=_empty_guards(),
            section_present_in_chapter=False,
            future_repealed=False,
        )
    )
    assert verdict.outcome is ChapterPayloadOutcome.NOT_APPLICABLE


def test_chapter_payload_owned_when_present() -> None:
    verdict = _evaluate_chapter_payload_ownership(
        ChapterPayloadOwnershipRequest(
            label="5",
            amend_chapter_label="3",
            amend_part_label=None,
            guards=_owned_guards("5", "3"),
            section_present_in_chapter=True,
            future_repealed=False,
        )
    )
    assert verdict.outcome is ChapterPayloadOutcome.OWNED


def test_chapter_payload_adopt_when_absent() -> None:
    verdict = _evaluate_chapter_payload_ownership(
        ChapterPayloadOwnershipRequest(
            label="5",
            amend_chapter_label="3",
            amend_part_label=None,
            guards=_owned_guards("5", "3"),
            section_present_in_chapter=False,
            future_repealed=False,
        )
    )
    assert verdict.outcome is ChapterPayloadOutcome.ADOPT


def test_chapter_payload_future_repeal_skip_takes_precedence_over_adopt() -> None:
    verdict = _evaluate_chapter_payload_ownership(
        ChapterPayloadOwnershipRequest(
            label="5",
            amend_chapter_label="3",
            amend_part_label=None,
            guards=_owned_guards("5", "3"),
            section_present_in_chapter=False,
            future_repealed=True,
        )
    )
    assert verdict.outcome is ChapterPayloadOutcome.FUTURE_REPEAL_SKIP


def _collision_amendment_tree(preamble: str) -> etree._Element:
    """Standalone section 2 plus chapter 2 containing sections 3 and 4."""
    return etree.fromstring(
        f"""
        <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <preamble>
            <formula>
              <blockContainer>
                <block name="insertions">{preamble}</block>
              </blockContainer>
            </formula>
          </preamble>
          <body>
            <section>
              <num>2 §</num>
              <subsection><content><p>Standalone section two.</p></content></subsection>
            </section>
            <chapter>
              <num>2 luku</num>
              <section>
                <num>3 §</num>
                <subsection><content><p>Chapter two section three.</p></content></subsection>
              </section>
              <section>
                <num>4 §</num>
                <subsection><content><p>Chapter two section four.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </akn>
        """.encode()
    )


def _collision_state(*, children_present: bool) -> ReplayState:
    children: tuple[IRNode, ...] = ()
    if children_present:
        children = (
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="3",
                        children=(IRNode(kind=IRNodeKind.NUM, text="3 §"),),
                    ),
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="4",
                        children=(IRNode(kind=IRNodeKind.NUM, text="4 §"),),
                    ),
                ),
            ),
        )
    return ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=children))


def _recover_collision(
    op: AmendmentOp,
    *,
    preamble: str,
    children_present: bool,
) -> tuple[UncoveredBodyRecoveryResult, list[Finding]]:
    state = _collision_state(children_present=children_present)
    findings: list[Finding] = []
    result = recover_uncovered_body_ops(
        UncoveredBodyRecoveryRequest(
            state=state,
            ctx=StatuteContext(
                id="2099/2",
                title="",
                base_ir=state.ir,
                base_xml_bytes=b"",
            ),
            ops=[op],
            source_model=AmendmentSourceModel.from_tree(_collision_amendment_tree(preamble)),
            amendment_id="2099/1",
        ),
        UncoveredBodyRecoverySinks(findings_out=findings, failed_ops_out=[]),
    )
    return result, findings


def _chapter_two_container_effects(
    result: UncoveredBodyRecoveryResult,
    findings: list[Finding],
) -> tuple[list[str], list[str]]:
    adopt_ids = [
        rop.op_id or ""
        for rop in result.recovered_ops
        if (rop.op_id or "").startswith("uncov_chapter_adopt_")
    ]
    owned_reasons = [
        audit.reason
        for audit in result.candidate_audits
        if audit.section in {"3", "4"}
        and audit.chapter == "2"
        and (audit.disposition == "ADOPT" or audit.reason == "chapter_payload_owned")
    ]
    owned_reasons.extend(
        str(finding.detail.get("reason") or "")
        for finding in findings
        if finding.kind == "APPLY.UNCOVERED_BODY_CHAPTER_PAYLOAD_OWNED"
        and str(finding.detail.get("target_section") or "") in {"3", "4"}
    )
    return adopt_ids, owned_reasons


def test_section_insert_does_not_adopt_same_numbered_chapter_children() -> None:
    """INSERT section:2 must not own chapter 2 just because both use the number 2."""
    op = AmendmentOp(
        op_id="insert_section_2",
        op_type=OpType.INSERT,
        **fi_section_target("2"),
        source_statute="2099/1",
    )
    for children_present in (False, True):
        result, findings = _recover_collision(
            op,
            preamble="lisätään lakiin uusi 2 § seuraavasti:",
            children_present=children_present,
        )
        adopt_ids, owned_reasons = _chapter_two_container_effects(result, findings)
        assert adopt_ids == []
        assert owned_reasons == []
        assert not result.recovered_ops
        assert not any(
            finding.kind.startswith("body_pairing") or finding.kind == "unmatched_body_unit"
            for finding in findings
        )


def test_chapter_insert_still_adopts_its_children() -> None:
    op = AmendmentOp(
        op_id="insert_chapter_2",
        op_type=OpType.INSERT,
        **fi_chapter_target("2"),
        source_statute="2099/1",
    )
    result, _findings = _recover_collision(
        op,
        preamble="lisätään lakiin uusi 2 luku seuraavasti:",
        children_present=False,
    )
    assert {rop.op_id for rop in result.recovered_ops} >= {
        "uncov_chapter_adopt_3",
        "uncov_chapter_adopt_4",
    }
    adopted = {
        (audit.section, audit.disposition)
        for audit in result.candidate_audits
        if audit.section in {"3", "4"} and audit.chapter == "2"
    }
    assert adopted == {("3", "ADOPT"), ("4", "ADOPT")}


def test_other_section_ops_do_not_own_colliding_chapter_children() -> None:
    cases = (
        (
            AmendmentOp(
                op_id="insert_section_9",
                op_type=OpType.INSERT,
                **fi_section_target("9"),
                source_statute="2099/1",
            ),
            "lisätään lakiin uusi 9 § seuraavasti:",
        ),
        (
            AmendmentOp(
                op_id="replace_section_2",
                op_type=OpType.REPLACE,
                **fi_section_target("2"),
                source_statute="2099/1",
            ),
            "muutetaan 2 § seuraavasti:",
        ),
    )
    for op, preamble in cases:
        result, findings = _recover_collision(
            op,
            preamble=preamble,
            children_present=False,
        )
        adopt_ids, owned_reasons = _chapter_two_container_effects(result, findings)
        assert adopt_ids == []
        assert owned_reasons == []
        assert not result.recovered_ops


def _allowed_recovery_profile() -> StrictProfile:
    return StrictProfile(
        name="finland_allowed_uncovered_recovery_v1",
        allows_uncovered_body_recovery=True,
    )


def _apply_collision(
    op: AmendmentOp,
    *,
    preamble: str,
    profile: StrictProfile | None,
) -> tuple[ReplayState, list[LegalOperation], list[ObservedWriteAudit]]:
    state = _collision_state(children_present=False)
    audits: list[ObservedWriteAudit] = []
    receipts: list[WriteReceipt] = []
    lo_ops: list[LegalOperation] = []
    got = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=state,
            ctx=StatuteContext(
                id="2099/2",
                title="",
                base_ir=state.ir,
                base_xml_bytes=b"",
            ),
            resolved=[],
            ops=[op],
            source_model=AmendmentSourceModel.from_tree(_collision_amendment_tree(preamble)),
            johto=preamble,
            amendment_id="2099/1",
            source_title="",
            amendment_issue_date=None,
            amendment_effective_date=None,
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=profile,
            vts_ops_enrich_done=False,
        ),
        ApplyOpsSinks(
            write_receipts_out=receipts,
            write_audits_out=audits,
            lo_ops_out=lo_ops,
            failed_ops_out=[],
            findings_out=[],
            source_pathologies_out=[],
        ),
    )
    return got, lo_ops, audits


def test_audited_apply_section_insert_does_not_adopt_colliding_chapter() -> None:
    """Allowed recovery still refuses a section/chapter number collision.

    The default Finland strict profile keeps uncovered-body recovery disabled.
    """
    section_insert = AmendmentOp(
        op_id="insert_section_2",
        op_type=OpType.INSERT,
        **fi_section_target("2"),
        source_statute="2099/1",
    )
    chapter_insert = AmendmentOp(
        op_id="insert_chapter_2",
        op_type=OpType.INSERT,
        **fi_chapter_target("2"),
        source_statute="2099/1",
    )
    refused, refused_ops, refused_audits = _apply_collision(
        section_insert,
        preamble="lisätään lakiin uusi 2 § seuraavasti:",
        profile=_allowed_recovery_profile(),
    )
    assert refused.find_section("3", "2") is None
    assert refused.find_section("4", "2") is None
    assert not any((op.op_id or "").startswith("uncov_chapter_adopt_") for op in refused_ops)
    assert not any(audit.op_id.startswith("uncov_chapter_adopt_") for audit in refused_audits)

    adopted, adopted_ops, adopted_audits = _apply_collision(
        chapter_insert,
        preamble="lisätään lakiin uusi 2 luku seuraavasti:",
        profile=_allowed_recovery_profile(),
    )
    assert adopted.find_section("3", "2") is not None
    assert adopted.find_section("4", "2") is not None
    assert {audit.op_id for audit in adopted_audits} >= {
        "uncov_chapter_adopt_3",
        "uncov_chapter_adopt_4",
    }
    assert {"snapshot_section_3", "snapshot_section_4"} <= {op.op_id for op in adopted_ops}

    default_state, default_ops, default_audits = _apply_collision(
        chapter_insert,
        preamble="lisätään lakiin uusi 2 luku seuraavasti:",
        profile=default_finland_strict_profile(),
    )
    assert default_finland_strict_profile().allows_uncovered_body_recovery is False
    assert default_state.find_section("3", "2") is None
    assert default_state.find_section("4", "2") is None
    assert not any((op.op_id or "").startswith("uncov_chapter_adopt_") for op in default_ops)
    assert not any(audit.op_id.startswith("uncov_chapter_adopt_") for audit in default_audits)
