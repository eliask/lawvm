"""Tests for the FI pilot DRAFT scope manifest (1021/2000 → 283/1995 §2)."""
import pytest

from lawvm.core.source_instruction_scope import (
    SourceInstructionScopeError,
    assert_reliance_denominator,
)
from lawvm.finland.fi_draft_scope_manifest import (
    FI_DRAFT_AMENDING_WORK,
    FI_DRAFT_TARGET_SECTION,
    FI_DRAFT_TARGET_WORK,
    build_fi_draft_scope_manifest,
    draft_source_instruction_units,
)

class TestFiPilotDraft:
    def test_manifest_is_draft_and_relative(self) -> None:
        m = build_fi_draft_scope_manifest()
        assert m.is_draft() is True
        assert m.jurisdiction == "fi"
        assert m.universe.universe_kind == "curated_slice"
        assert m.universe.closed_world_claim is False

    def test_manifest_is_non_denominator(self) -> None:
        """SOL-P0-01b/03: the FI pilot is self-declared AND on a provisional
        draft-handle basis, so it can NEVER be a reliance denominator — rejected
        on both counts by assert_reliance_denominator."""
        m = build_fi_draft_scope_manifest()
        assert m.declaration_provenance == "self_declared_draft"
        assert m.denominator_standing() == "non_denominator_draft"
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(m)

    def test_reconciles_relative_to_declared_slice(self) -> None:
        r = build_fi_draft_scope_manifest().reconcile()
        assert r.verdict == "RECONCILED"
        assert r.declared_count == r.row_count
        assert r.shortfalls == () and r.surpluses == ()

    def test_single_source_instruction_occurrence(self) -> None:
        units = draft_source_instruction_units()
        assert len(units) == 1
        u = units[0]
        assert u.instruction_unit_kind == "text_span"
        assert u.source_identity_basis == "provisional_draft_handle"
        assert FI_DRAFT_AMENDING_WORK in u.source_unit_id
        # The typed locator references the TARGET work + section structurally.
        assert u.locator.target_work == FI_DRAFT_TARGET_WORK
        assert ("section", FI_DRAFT_TARGET_SECTION) in u.locator.target_path
        assert u.locator.discriminator_kind == "container_ordinal"
        assert u.locator.container_ordinal == 1
        # SOL-P0-P2-02: the ordinal binds a segmentation policy (+version).
        assert u.locator.segmentation_policy_id is not None
        assert u.locator.segmentation_policy_version is not None

    def test_occurrence_id_is_source_owned_not_parser_derived(self) -> None:
        m = build_fi_draft_scope_manifest()
        occ = m.rows[0]
        oid = occ.occurrence_id()
        from lawvm.core.source_instruction_scope import (
            SourceInstructionOccurrence,
            SourceInstructionStatus,
        )

        advanced = SourceInstructionOccurrence(
            unit=occ.unit,
            instruction_status=SourceInstructionStatus(
                extraction_status="extracted",
                verification_status="verified",
            ),
        )
        assert advanced.occurrence_id() == oid

    def test_pre_d2_statuses_are_honest(self) -> None:
        s = build_fi_draft_scope_manifest().rows[0].instruction_status
        assert s.enumeration_status == "enumerated"
        assert s.source_availability_status == "unknown"
        assert s.extraction_status == "not_started"
        assert s.candidate_population_status == "not_populated"
        assert s.dossier_status == "absent"
        assert s.verification_status == "unverified"
        assert s.grant_status == "not_granted"
        assert s.execution_status == "not_executed"
        assert s.publication_status == "unpublished"
        assert s.current_reliance_status == "not_reliable"
        assert s.derived_top_line() == "enumerated_only"

    def test_manifest_id_deterministic(self) -> None:
        assert build_fi_draft_scope_manifest().manifest_id() == build_fi_draft_scope_manifest().manifest_id()
