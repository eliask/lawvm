"""Tests for ``lawvm.core.source_instruction_scope`` — the source-owned
occurrence identity + omission-honest pilot scope manifest (Pro §6)."""
from __future__ import annotations

import pytest

from lawvm.core.source_instruction_scope import (
    DeclaredOccurrence,
    PilotScopeManifest,
    ScopeUniverse,
    SourceInstructionOccurrence,
    SourceInstructionScopeError,
    SourceInstructionStatus,
    SourceInstructionUnit,
    build_pilot_scope_manifest,
)


def _unit(locator: str = "span:1", kind: str = "text_span") -> SourceInstructionUnit:
    return SourceInstructionUnit(
        source_unit_id="fi/1021/2000#enacting",
        source_locator=locator,
        instruction_unit_kind=kind,
    )


def _universe(kind: str = "curated_slice", closed: bool = False) -> ScopeUniverse:
    return ScopeUniverse(
        universe_kind=kind,
        enumeration_source_refs=("ref",),
        enumeration_policy_id="policy",
        closed_world_claim=closed,
    )


# --------------------------------------------------------------------------- #
# Occurrence identity: SOURCE-only, parser-output-independent.                 #
# --------------------------------------------------------------------------- #


class TestSourceOwnedIdentity:
    def test_id_derives_from_the_three_source_fields(self) -> None:
        u = _unit()
        expected = u.occurrence_id
        # Same three source fields → same id (recomputed).
        again = SourceInstructionUnit(
            source_unit_id="fi/1021/2000#enacting",
            source_locator="span:1",
            instruction_unit_kind="text_span",
        )
        assert again.occurrence_id == expected

    def test_id_changes_when_any_source_field_changes(self) -> None:
        base = _unit().occurrence_id
        assert _unit(locator="span:2").occurrence_id != base
        assert _unit(kind="structured_xml_node").occurrence_id != base
        assert (
            SourceInstructionUnit(
                source_unit_id="fi/other#x",
                source_locator="span:1",
                instruction_unit_kind="text_span",
            ).occurrence_id
            != base
        )

    def test_identity_is_stable_across_status_advance(self) -> None:
        """The whole point (Pro §6): re-running the parser / advancing the
        lifecycle must NOT renumber the occurrence."""
        occ = SourceInstructionOccurrence(unit=_unit())
        oid = occ.occurrence_id
        advanced = occ.with_status(
            source_availability_status="available",
            extraction_status="extracted",
            candidate_population_status="populated",
            verification_status="verified",
        )
        assert advanced.occurrence_id == oid
        # ...but the ROW hash tracks the status change.
        assert advanced.row_id != occ.row_id

    def test_id_is_a_sha256_leaf(self) -> None:
        assert _unit().occurrence_id.startswith("sha256:")

    def test_empty_source_unit_id_rejected(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            SourceInstructionUnit(
                source_unit_id="", source_locator="s", instruction_unit_kind="text_span"
            )

    def test_empty_locator_rejected(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            SourceInstructionUnit(
                source_unit_id="x", source_locator="", instruction_unit_kind="text_span"
            )

    def test_unknown_kind_rejected(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            SourceInstructionUnit(
                source_unit_id="x", source_locator="s", instruction_unit_kind="parsed_op"
            )

    def test_all_five_unit_kinds_accepted(self) -> None:
        for kind in (
            "text_span",
            "effects_table_row",
            "metadata_event",
            "gazette_table_cell",
            "structured_xml_node",
        ):
            assert _unit(kind=kind).occurrence_id.startswith("sha256:")


# --------------------------------------------------------------------------- #
# Ten orthogonal axes — never one collapsed enum.                             #
# --------------------------------------------------------------------------- #


class TestOrthogonalAxes:
    def test_defaults_are_conservative(self) -> None:
        s = SourceInstructionStatus()
        d = s.to_canonical_dict()
        assert d["enumeration_status"] == "enumerated"
        assert d["source_availability_status"] == "unknown"
        assert d["verification_status"] == "unverified"
        assert d["grant_status"] == "not_granted"
        assert d["execution_status"] == "not_executed"
        assert d["publication_status"] == "unpublished"
        assert d["current_reliance_status"] == "not_reliable"

    def test_canonical_dict_preserves_all_ten_axes(self) -> None:
        d = SourceInstructionStatus().to_canonical_dict()
        for axis in (
            "enumeration_status",
            "source_availability_status",
            "extraction_status",
            "candidate_population_status",
            "dossier_status",
            "verification_status",
            "grant_status",
            "execution_status",
            "publication_status",
            "current_reliance_status",
        ):
            assert axis in d

    def test_invalid_axis_value_rejected(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            SourceInstructionStatus(extraction_status="done")

    def test_axes_are_independent(self) -> None:
        # An occurrence can be extracted but unverified and not granted at once —
        # a single lifecycle enum would discard one of these facts.
        s = SourceInstructionStatus(
            extraction_status="extracted",
            candidate_population_status="populated",
            verification_status="unverified",
            grant_status="not_granted",
        )
        assert s.extraction_status == "extracted"
        assert s.verification_status == "unverified"
        assert s.grant_status == "not_granted"

    def test_reliance_requires_verification(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            SourceInstructionStatus(current_reliance_status="reliance_ready")
        # reliance permitted once verified.
        ok = SourceInstructionStatus(
            verification_status="verified", current_reliance_status="reliance_ready"
        )
        assert ok.current_reliance_status == "reliance_ready"

    def test_derived_top_line_is_display_only_projection(self) -> None:
        assert SourceInstructionStatus().derived_top_line() == "enumerated_only"
        assert (
            SourceInstructionStatus(source_availability_status="available").derived_top_line()
            == "source_available_not_extracted"
        )
        assert (
            SourceInstructionStatus(
                verification_status="verified"
            ).derived_top_line()
            == "verified_not_granted"
        )
        # The projection is NOT stored in the canonical dict.
        assert "derived_top_line" not in SourceInstructionStatus().to_canonical_dict()


# --------------------------------------------------------------------------- #
# Omission-honest manifest.                                                    #
# --------------------------------------------------------------------------- #


class TestOmissionHonestManifest:
    def test_reconciled_when_declared_equals_rows(self) -> None:
        occ = SourceInstructionOccurrence(unit=_unit())
        m = build_pilot_scope_manifest(
            manifest_scope_id="s",
            jurisdiction="fi",
            universe=_universe(),
            occurrences=(occ,),
            declaration_ref="ref",
        )
        r = m.reconcile()
        assert r.verdict == "RECONCILED"
        assert r.declared_count == 1 and r.row_count == 1
        assert r.shortfalls == () and r.surpluses == ()

    def test_shortfall_is_typed_never_silent(self) -> None:
        # A declared occurrence with NO row → typed shortfall (Pro §6: absence of
        # a row must never mean "complete").
        declared_only = DeclaredOccurrence(unit=_unit(locator="span:missing"), declaration_ref="ref")
        m = build_pilot_scope_manifest(
            manifest_scope_id="s",
            jurisdiction="fi",
            universe=_universe(),
            occurrences=(SourceInstructionOccurrence(unit=_unit()),),
            declaration_ref="ref",
            extra_declared=(declared_only,),
        )
        r = m.reconcile()
        assert r.verdict == "SHORTFALL"
        assert len(r.shortfalls) == 1
        assert r.shortfalls[0].kind == "shortfall"
        assert r.shortfalls[0].occurrence_id == declared_only.occurrence_id

    def test_surplus_is_typed(self) -> None:
        surplus_row = SourceInstructionOccurrence(unit=_unit(locator="span:surplus"))
        m = PilotScopeManifest(
            manifest_scope_id="s",
            jurisdiction="fi",
            universe=_universe(),
            declared_universe=(DeclaredOccurrence(unit=_unit(), declaration_ref="ref"),),
            rows=(SourceInstructionOccurrence(unit=_unit()), surplus_row),
        )
        r = m.reconcile()
        assert r.verdict == "SURPLUS"
        assert len(r.surpluses) == 1
        assert r.surpluses[0].occurrence_id == surplus_row.occurrence_id

    def test_divergent_when_both(self) -> None:
        m = PilotScopeManifest(
            manifest_scope_id="s",
            jurisdiction="fi",
            universe=_universe(),
            declared_universe=(DeclaredOccurrence(unit=_unit(locator="declared_only"), declaration_ref="ref"),),
            rows=(SourceInstructionOccurrence(unit=_unit(locator="row_only")),),
        )
        assert m.reconcile().verdict == "DIVERGENT"

    def test_maproots_move_on_add_drop_and_status(self) -> None:
        occ = SourceInstructionOccurrence(unit=_unit())
        base = build_pilot_scope_manifest(
            manifest_scope_id="s",
            jurisdiction="fi",
            universe=_universe(),
            occurrences=(occ,),
            declaration_ref="ref",
        )
        base_row_root = base.row_map_root
        base_decl_root = base.declared_universe_root
        # add a second occurrence → both roots move
        occ2 = SourceInstructionOccurrence(unit=_unit(locator="span:2"))
        added = build_pilot_scope_manifest(
            manifest_scope_id="s",
            jurisdiction="fi",
            universe=_universe(),
            occurrences=(occ, occ2),
            declaration_ref="ref",
        )
        assert added.row_map_root != base_row_root
        assert added.declared_universe_root != base_decl_root
        # advance status on the same occurrence → row root moves, declared root
        # does NOT (identity stable).
        advanced = build_pilot_scope_manifest(
            manifest_scope_id="s",
            jurisdiction="fi",
            universe=_universe(),
            occurrences=(occ.with_status(extraction_status="extracted"),),
            declaration_ref="ref",
        )
        assert advanced.row_map_root != base_row_root
        assert advanced.declared_universe_root == base_decl_root

    def test_duplicate_occurrence_row_rejected(self) -> None:
        occ = SourceInstructionOccurrence(unit=_unit())
        with pytest.raises(SourceInstructionScopeError):
            PilotScopeManifest(
                manifest_scope_id="s",
                jurisdiction="fi",
                universe=_universe(),
                declared_universe=(DeclaredOccurrence(unit=_unit(), declaration_ref="ref"),),
                rows=(occ, occ),
            )

    def test_axis_tally_is_scoped_accounting(self) -> None:
        m = build_pilot_scope_manifest(
            manifest_scope_id="s",
            jurisdiction="fi",
            universe=_universe(),
            occurrences=(
                SourceInstructionOccurrence(unit=_unit()),
                SourceInstructionOccurrence(unit=_unit(locator="span:2")),
            ),
            declaration_ref="ref",
        )
        tally = m.axis_tally()
        assert tally["extraction_status"]["not_started"] == 2
        assert tally["verification_status"]["unverified"] == 2

    def test_manifest_id_is_deterministic(self) -> None:
        def mk() -> PilotScopeManifest:
            return build_pilot_scope_manifest(
                manifest_scope_id="s",
                jurisdiction="fi",
                universe=_universe(),
                occurrences=(SourceInstructionOccurrence(unit=_unit()),),
                declaration_ref="ref",
            )

        assert mk().manifest_id == mk().manifest_id


class TestUniverseRelativity:
    def test_closed_world_claim_rejected_for_curated_slice(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            _universe(kind="curated_slice", closed=True)

    def test_closed_world_claim_rejected_for_observed_read(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            _universe(kind="observed_source_read", closed=True)

    def test_closed_world_claim_allowed_for_signed_enumeration(self) -> None:
        u = _universe(kind="official_signed_enumeration", closed=True)
        assert u.closed_world_claim is True

    def test_unknown_universe_kind_rejected(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            _universe(kind="all_of_the_law")
