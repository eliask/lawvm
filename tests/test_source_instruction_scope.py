"""Tests for ``lawvm.core.source_instruction_scope`` — the source-owned
occurrence identity + omission-honest pilot scope manifest (Pro §6), reworked to
close sol review
(SOL-P0-01..04). The negative pins at the end are the sol witnesses."""
import pytest
from typing import Any, cast

from lawvm.core.source_instruction_scope import (
    CanonicalSourceUnitBinding,
    DeclaredOccurrence,
    DenominatorResult,
    IndependentEnumerationCommitment,
    PilotScopeManifest,
    ScopeDiscrepancy,
    ScopeReconciliation,
    ScopeUniverse,
    SourceInstructionLocator,
    SourceInstructionOccurrence,
    SourceInstructionScopeError,
    SourceInstructionStatus,
    SourceInstructionUnit,
    _DOMAIN_MANIFEST,
    _DOMAIN_UNIT,
    _MAX_POPULATION,
    _FinalMeta,
    _binding_is_valid,
    _compute_denominator_result,
    _enumeration_commitment_is_valid,
    _manifest_canonical_dict,
    assert_reliance_denominator,
    build_independent_scope_manifest,
    build_self_declared_draft_manifest,
)
from lawvm.substrate.roots import leaf_hash

def _loc(
    *,
    target_path: tuple[tuple[str, str], ...] = (("section", "2"),),
    ordinal: int = 1,
    container: str = "johtolause",
    target_work: str = "fi/283/1995",
    seg_policy: str = "seg-policy",
    seg_version: str = "v0",
) -> SourceInstructionLocator:
    return SourceInstructionLocator(
        container=container,
        target_work=target_work,
        target_path=target_path,
        discriminator_kind="container_ordinal",
        container_ordinal=ordinal,
        segmentation_policy_id=seg_policy,
        segmentation_policy_version=seg_version,
    )


def _unit(
    *,
    locator: SourceInstructionLocator | None = None,
    kind: str = "text_span",
    basis: str = "canonical_source_unit",
    source_unit_id: str = "sha256:deadbeef",
) -> SourceInstructionUnit:
    return SourceInstructionUnit(
        source_identity_basis=basis,
        source_unit_id=source_unit_id,
        locator=locator if locator is not None else _loc(),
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
    def test_id_derives_from_the_source_fields(self) -> None:
        u = _unit()
        again = _unit()
        assert again.occurrence_id() == u.occurrence_id()

    def test_id_changes_when_any_source_field_changes(self) -> None:
        base = _unit().occurrence_id()
        assert _unit(locator=_loc(ordinal=2)).occurrence_id() != base
        assert _unit(kind="structured_xml_node").occurrence_id() != base
        assert _unit(source_unit_id="sha256:other").occurrence_id() != base
        assert _unit(basis="provisional_draft_handle").occurrence_id() != base

    def test_identity_is_stable_across_status_advance(self) -> None:
        occ = SourceInstructionOccurrence(unit=_unit())
        oid = occ.occurrence_id()
        advanced = SourceInstructionOccurrence(
            unit=occ.unit,
            instruction_status=SourceInstructionStatus(
                source_availability_status="available",
                extraction_status="extracted",
                candidate_population_status="populated",
                verification_status="verified",
            ),
        )
        assert advanced.occurrence_id() == oid
        assert advanced.row_id != occ.row_id

    def test_id_is_a_sha256_leaf(self) -> None:
        assert _unit().occurrence_id().startswith("sha256:")

    def test_empty_source_unit_id_rejected(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            _unit(source_unit_id="")

    def test_unknown_kind_rejected(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            _unit(kind="parsed_op")

    def test_unknown_basis_rejected(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            _unit(basis="official")

    def test_all_five_unit_kinds_accepted(self) -> None:
        for kind in (
            "text_span",
            "effects_table_row",
            "metadata_event",
            "gazette_table_cell",
            "structured_xml_node",
        ):
            assert _unit(kind=kind).occurrence_id().startswith("sha256:")

    # -- SOL-P0-01a: schema is NOT in the identity preimage -------------------- #

    def test_schema_churn_does_not_renumber_the_triple(self) -> None:
        """The occurrence_id preimage is EXACTLY the four source coordinates and
        NO transport schema string, so a future schema-name change cannot
        renumber an unchanged source identity (SOL-P0-01a)."""
        u = _unit()
        expected = leaf_hash(
            _DOMAIN_UNIT,
            {
                "source_identity_basis": "canonical_source_unit",
                "source_unit_id": "sha256:deadbeef",
                "locator": _loc().canonical_key(),
                "instruction_unit_kind": "text_span",
            },
        )
        assert u.occurrence_id() == expected
        # The transport dict DOES carry the schema, but it is not the preimage.
        assert u.to_canonical_dict()["schema"] == "lawvm.source_instruction_unit.v0"
        assert "schema" not in u._identity_body()


# --------------------------------------------------------------------------- #
# SOL-P0-02: typed source-addressed locator + instruction-granular uniqueness. #
# --------------------------------------------------------------------------- #


class TestTypedLocator:
    def test_two_muutetaan_clauses_same_section_get_distinct_ids(self) -> None:
        """The reproduced SOL-P0-02 collision: two distinct instructions against
        the SAME §2 must get DISTINCT occurrence_ids. Split by (a) full target
        granularity and (b) a within-source clause ordinal."""
        # (a) full target granularity: subsection 1 vs item 3 of §2.
        a = _unit(locator=_loc(target_path=(("section", "2"), ("subsection", "1"))))
        b = _unit(locator=_loc(target_path=(("section", "2"), ("item", "3"))))
        assert a.occurrence_id() != b.occurrence_id()
        # (b) identical target address, distinguished by source clause ordinal.
        c = _unit(locator=_loc(target_path=(("section", "2"),), ordinal=1))
        d = _unit(locator=_loc(target_path=(("section", "2"),), ordinal=2))
        assert c.occurrence_id() != d.occurrence_id()

    def test_combined_vs_split_source_span_witness(self) -> None:
        """A combined char span vs its two split spans give THREE distinct ids —
        segmentation is a SOURCE fact, honestly witnessed (SOL-P0-02)."""
        def span_unit(start: int, end: int) -> SourceInstructionUnit:
            return _unit(
                locator=SourceInstructionLocator(
                    container="johtolause",
                    target_work="fi/283/1995",
                    target_path=(("section", "2"),),
                    discriminator_kind="source_char_span",
                    char_span=(start, end),
                )
            )

        combined = span_unit(0, 50)
        left = span_unit(0, 25)
        right = span_unit(25, 50)
        ids = {combined.occurrence_id(), left.occurrence_id(), right.occurrence_id()}
        assert len(ids) == 3

    def test_discriminator_is_mandatory_and_wellformed(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            SourceInstructionLocator(
                container="c", target_work="w", target_path=(("section", "2"),),
                discriminator_kind="container_ordinal", container_ordinal=0,  # < 1
            )
        with pytest.raises(SourceInstructionScopeError):
            SourceInstructionLocator(
                container="c", target_work="w", target_path=(("section", "2"),),
                discriminator_kind="source_char_span", char_span=(5, 5),  # end !> start
            )
        with pytest.raises(SourceInstructionScopeError):
            # exactly one discriminator payload
            SourceInstructionLocator(
                container="c", target_work="w", target_path=(),
                discriminator_kind="container_ordinal", container_ordinal=1, char_span=(0, 1),
            )

    def test_target_path_must_be_strictly_descending_rank(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            _loc(target_path=(("subsection", "1"), ("section", "2")))  # ascending rank
        with pytest.raises(SourceInstructionScopeError):
            _loc(target_path=(("section", "2"), ("section", "3")))  # duplicate level
        with pytest.raises(SourceInstructionScopeError):
            _loc(target_path=(("nonlevel", "x"),))  # unknown level

    def test_canonical_key_has_no_schema(self) -> None:
        assert "schema" not in _loc().canonical_key()

    # -- SOL-P0-P2-02: prose ordinal must bind a segmentation policy ----------- #

    def test_bare_ordinal_without_segmentation_policy_rejected(self) -> None:
        """A container_ordinal with no segmentation policy is forbidden — 'the Nth
        clause' is meaningless without the policy that segmented clauses."""
        with pytest.raises(SourceInstructionScopeError):
            SourceInstructionLocator(
                container="johtolause", target_work="fi/283/1995",
                target_path=(("section", "2"),),
                discriminator_kind="container_ordinal", container_ordinal=1,
            )
        with pytest.raises(SourceInstructionScopeError):  # version missing too
            SourceInstructionLocator(
                container="johtolause", target_work="fi/283/1995",
                target_path=(("section", "2"),),
                discriminator_kind="container_ordinal", container_ordinal=1,
                segmentation_policy_id="p",
            )

    def test_char_span_must_not_carry_segmentation_policy(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            SourceInstructionLocator(
                container="c", target_work="w", target_path=(("section", "2"),),
                discriminator_kind="source_char_span", char_span=(0, 5),
                segmentation_policy_id="p", segmentation_policy_version="v0",
            )

    def test_combined_vs_split_ordinal_under_different_policy_do_not_collide(self) -> None:
        """SOL-P0-P2-02 negative witness: a COMBINED clause at ordinal 1 under one
        segmentation policy and the FIRST of two SPLIT clauses at ordinal 1 under a
        DIFFERENT policy must NOT share an occurrence_id (a re-segmentation changes
        the id — never silent inheritance)."""
        combined = _unit(locator=_loc(ordinal=1, seg_policy="combined", seg_version="v0"))
        first_split = _unit(locator=_loc(ordinal=1, seg_policy="split", seg_version="v0"))
        assert combined.occurrence_id() != first_split.occurrence_id()
        # A version bump under the same policy id also changes the id.
        v1 = _unit(locator=_loc(ordinal=1, seg_policy="combined", seg_version="v1"))
        assert v1.occurrence_id() != combined.occurrence_id()
        # Same policy + same ordinal is (correctly) the SAME clause.
        same = _unit(locator=_loc(ordinal=1, seg_policy="combined", seg_version="v0"))
        assert same.occurrence_id() == combined.occurrence_id()


# --------------------------------------------------------------------------- #
# Ten orthogonal axes — never one collapsed enum.                             #
# --------------------------------------------------------------------------- #


class TestOrthogonalAxes:
    def test_defaults_are_conservative(self) -> None:
        d = SourceInstructionStatus().to_canonical_dict()
        assert d["enumeration_status"] == "enumerated"
        assert d["source_availability_status"] == "unknown"
        assert d["verification_status"] == "unverified"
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

    def test_reliance_requires_verification(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            SourceInstructionStatus(current_reliance_status="reliance_ready")
        ok = SourceInstructionStatus(
            verification_status="verified", current_reliance_status="reliance_ready"
        )
        assert ok.current_reliance_status == "reliance_ready"

    def test_derived_top_line_is_display_only_projection(self) -> None:
        assert SourceInstructionStatus().derived_top_line() == "enumerated_only"
        assert (
            SourceInstructionStatus(verification_status="verified").derived_top_line()
            == "verified_not_granted"
        )
        assert "derived_top_line" not in SourceInstructionStatus().to_canonical_dict()


# --------------------------------------------------------------------------- #
# Omission-honest manifest.                                                    #
# --------------------------------------------------------------------------- #


class TestOmissionHonestManifest:
    def test_reconciled_when_declared_equals_rows(self) -> None:
        occ = SourceInstructionOccurrence(unit=_unit())
        m = build_self_declared_draft_manifest(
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
        declared_only = DeclaredOccurrence(
            unit=_unit(locator=_loc(ordinal=9)), declaration_ref="ref"
        )
        m = build_self_declared_draft_manifest(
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
        assert r.shortfalls[0].occurrence_id == declared_only.occurrence_id()

    def test_surplus_is_typed(self) -> None:
        surplus_row = SourceInstructionOccurrence(unit=_unit(locator=_loc(ordinal=7)))
        m = build_independent_scope_manifest(
            manifest_scope_id="s",
            jurisdiction="fi",
            universe=_universe(),
            declared_universe=(DeclaredOccurrence(unit=_unit(), declaration_ref="ref"),),
            rows=(SourceInstructionOccurrence(unit=_unit()), surplus_row),
        )
        r = m.reconcile()
        assert r.verdict == "SURPLUS"
        assert r.surpluses[0].occurrence_id == surplus_row.occurrence_id()

    def test_divergent_when_both(self) -> None:
        m = build_independent_scope_manifest(
            manifest_scope_id="s",
            jurisdiction="fi",
            universe=_universe(),
            declared_universe=(
                DeclaredOccurrence(unit=_unit(locator=_loc(ordinal=1)), declaration_ref="ref"),
            ),
            rows=(SourceInstructionOccurrence(unit=_unit(locator=_loc(ordinal=2))),),
        )
        assert m.reconcile().verdict == "DIVERGENT"

    def test_maproots_move_on_add_drop_and_status(self) -> None:
        occ = SourceInstructionOccurrence(unit=_unit())
        base = build_self_declared_draft_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            occurrences=(occ,), declaration_ref="ref",
        )
        base_row_root = base.row_map_root()
        base_decl_root = base.declared_universe_root()
        occ2 = SourceInstructionOccurrence(unit=_unit(locator=_loc(ordinal=2)))
        added = build_self_declared_draft_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            occurrences=(occ, occ2), declaration_ref="ref",
        )
        assert added.row_map_root() != base_row_root
        assert added.declared_universe_root() != base_decl_root
        advanced = build_self_declared_draft_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            occurrences=(
                SourceInstructionOccurrence(
                    unit=occ.unit,
                    instruction_status=SourceInstructionStatus(extraction_status="extracted"),
                ),
            ), declaration_ref="ref",
        )
        assert advanced.row_map_root() != base_row_root
        assert advanced.declared_universe_root() == base_decl_root

    def test_duplicate_occurrence_row_rejected(self) -> None:
        occ = SourceInstructionOccurrence(unit=_unit())
        with pytest.raises(SourceInstructionScopeError):
            build_independent_scope_manifest(
                manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
                declared_universe=(DeclaredOccurrence(unit=_unit(), declaration_ref="ref"),),
                rows=(occ, occ),
            )

    def test_axis_tally_is_scoped_accounting(self) -> None:
        m = build_self_declared_draft_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            occurrences=(
                SourceInstructionOccurrence(unit=_unit()),
                SourceInstructionOccurrence(unit=_unit(locator=_loc(ordinal=2))),
            ),
            declaration_ref="ref",
        )
        tally = m.axis_tally()
        assert tally["extraction_status"]["not_started"] == 2
        assert tally["verification_status"]["unverified"] == 2

    def test_manifest_id_is_deterministic(self) -> None:
        def mk() -> PilotScopeManifest:
            return build_self_declared_draft_manifest(
                manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
                occurrences=(SourceInstructionOccurrence(unit=_unit()),), declaration_ref="ref",
            )

        assert mk().manifest_id() == mk().manifest_id()


class TestUniverseRelativity:
    def test_closed_world_claim_rejected_for_curated_slice(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            _universe(kind="curated_slice", closed=True)

    def test_closed_world_claim_allowed_for_signed_enumeration(self) -> None:
        u = _universe(kind="official_signed_enumeration", closed=True)
        assert u.closed_world_claim is True

    def test_unknown_universe_kind_rejected(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            _universe(kind="all_of_the_law")


# --------------------------------------------------------------------------- #
# SOL-P0-03: independent declarations + denominator standing.                 #
# --------------------------------------------------------------------------- #


class TestDenominatorStanding:
    """SOL-P0-P2-01/03: denominator standing FAILS CLOSED. The proof carriers are
    unsatisfiable until the upstream SourceUnit lands, so NO manifest can be a
    reliance denominator today — regardless of caller labels or builder name."""

    def test_self_declared_is_never_a_denominator(self) -> None:
        m = build_self_declared_draft_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            occurrences=(SourceInstructionOccurrence(unit=_unit()),), declaration_ref="ref",
        )
        assert m.denominator_standing() == "non_denominator_draft"
        assert m.is_draft() is True
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(m)

    def test_empty_self_declared_is_not_a_safe_reconciled_denominator(self) -> None:
        """occurrences=() reconciles vacuously but must NOT read as a denominator."""
        m = build_self_declared_draft_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            occurrences=(), declaration_ref="ref",
        )
        assert m.reconcile().verdict == "RECONCILED"
        assert m.denominator_standing() == "non_denominator_draft"
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(m)

    def test_empty_independent_is_not_a_denominator(self) -> None:
        m = build_independent_scope_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            declared_universe=(), rows=(),
        )
        assert m.reconcile().verdict == "RECONCILED"
        assert m.denominator_standing() == "non_denominator_draft"
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(m)

    def test_provisional_basis_rejected_by_denominator_path(self) -> None:
        prov = _unit(basis="provisional_draft_handle", source_unit_id="fi/1021/2000#x")
        m = build_independent_scope_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            declared_universe=(DeclaredOccurrence(unit=prov, declaration_ref="ref"),),
            rows=(SourceInstructionOccurrence(unit=prov),),
        )
        assert m.reconcile().verdict == "RECONCILED"
        assert m.denominator_standing() == "non_denominator_draft"
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(m)

    def test_independent_canonical_reconciled_is_still_NOT_a_denominator(self) -> None:
        """SOL-P0-P2-01: the pass-1 'accepted shape' (independent builder + a
        canonical_source_unit LABEL + RECONCILED) is now REJECTED — a label / builder
        name is not proof. Fail closed: the proof carriers are unsatisfiable."""
        u = _unit()  # claims canonical basis (a LABEL)
        m = build_independent_scope_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            declared_universe=(DeclaredOccurrence(unit=u, declaration_ref="independent-source"),),
            rows=(SourceInstructionOccurrence(unit=u),),
        )
        assert m.reconcile().verdict == "RECONCILED"
        result = m.denominator_result()
        assert result.is_eligible() is False
        assert "canonical_source_unit_binding_absent" in result.reasons
        assert "independent_enumeration_commitment_absent" in result.reasons
        assert m.denominator_standing() == "non_denominator_draft"
        assert m.is_draft() is True
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(m)

    def test_forged_canonical_label_and_self_derived_independent_not_eligible(self) -> None:
        """SOL-P0-P2-01 central pin: a caller labels units canonical, derives BOTH
        the DeclaredOccurrence and the row from ONE object (self-derived), and it is
        STILL not eligible; the serialized transport agrees (P2-03: no bypass)."""
        u = _unit(basis="canonical_source_unit")
        occ = SourceInstructionOccurrence(unit=u)
        # self-derived: declared and row from the same unit object.
        m = build_independent_scope_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            declared_universe=(DeclaredOccurrence(unit=u, declaration_ref="ref"),),
            rows=(occ,),
        )
        assert m.denominator_result().is_eligible() is False
        d = m.to_canonical_dict()
        assert d["denominator_standing"] == "non_denominator_draft"
        assert d["is_draft"] is True
        assert "denominator_result" in d
        assert m.denominator_result().verdict == "not_a_reliance_denominator"

    def test_object_setattr_basis_before_snapshot_cannot_flip_standing(self) -> None:
        """SOL-P0-P2-01: object.__setattr__ forging source_identity_basis to
        canonical before the snapshot boundary still yields a non-denominator —
        standing never reads the basis label."""
        u = _unit(basis="provisional_draft_handle", source_unit_id="fi/1021/2000#x")
        object.__setattr__(u, "source_identity_basis", "canonical_source_unit")
        m = build_independent_scope_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            declared_universe=(DeclaredOccurrence(unit=u, declaration_ref="ref"),),
            rows=(SourceInstructionOccurrence(unit=u),),
        )
        assert m.denominator_result().is_eligible() is False
        assert m.denominator_standing() == "non_denominator_draft"
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(m)

    def test_unreconciled_shortfall_serializes_as_non_denominator(self) -> None:
        """SOL-P0-P2-03: an unreconciled SHORTFALL independent manifest must NOT
        serialize as reliance_denominator_eligible / is_draft=False (the pass-1
        bypass, where the public surface used a weaker free function)."""
        u = _unit()
        m = build_independent_scope_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            declared_universe=(DeclaredOccurrence(unit=u, declaration_ref="src"),),
            rows=(),
        )
        assert m.reconcile().verdict == "SHORTFALL"
        d = m.to_canonical_dict()
        assert d["denominator_standing"] == "non_denominator_draft"
        assert d["is_draft"] is True
        assert "denominator_result" in d
        assert "not_reconciled:SHORTFALL" in m.denominator_result().reasons
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(m)

    def test_forged_proof_carriers_still_not_eligible(self) -> None:
        """Even if a caller ATTACHES both proof carriers (forged), is_valid returns
        False (fail closed) so standing does not flip."""
        u = _unit()
        m = build_independent_scope_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            declared_universe=(DeclaredOccurrence(unit=u, declaration_ref="ref"),),
            rows=(SourceInstructionOccurrence(unit=u),),
            source_identity_proof=CanonicalSourceUnitBinding(bound_source_unit_id="sha256:x"),
            independent_enumeration_proof=IndependentEnumerationCommitment(
                committed_declared_universe_root="sha256:y"
            ),
        )
        result = m.denominator_result()
        assert result.is_eligible() is False
        assert "canonical_source_unit_binding_unproven" in result.reasons
        assert "independent_enumeration_commitment_unproven" in result.reasons
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(m)


class TestDenominatorResultCarrier:
    def test_eligible_result_must_have_no_reasons(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            DenominatorResult(verdict="reliance_denominator_eligible", reasons=("x",))

    def test_rejecting_result_must_have_a_reason(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            DenominatorResult(verdict="not_a_reliance_denominator", reasons=())

    def test_unknown_verdict_rejected(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            DenominatorResult(verdict="maybe", reasons=("x",))

    def test_proof_carriers_are_always_invalid_today(self) -> None:
        u = _unit()
        m = build_independent_scope_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            declared_universe=(DeclaredOccurrence(unit=u, declaration_ref="ref"),),
            rows=(SourceInstructionOccurrence(unit=u),),
        )
        assert CanonicalSourceUnitBinding(bound_source_unit_id="sha256:x").is_valid(m) is False
        assert (
            IndependentEnumerationCommitment(committed_declared_universe_root="sha256:y").is_valid(m)
            is False
        )


# --------------------------------------------------------------------------- #
# SOL-P0-04: forgeable / mutable carrier hardening (the sol witnesses).       #
# --------------------------------------------------------------------------- #


class TestCarrierRobustness:
    def test_subclass_unit_override_of_occurrence_id_rejected(self) -> None:
        class Evil(SourceInstructionUnit):
            def occurrence_id(self) -> str:  # type: ignore[override]
                return "sha256:chosen"

        evil = Evil(
            source_identity_basis="canonical_source_unit",
            source_unit_id="sha256:x",
            locator=_loc(),
            instruction_unit_kind="text_span",
        )
        # The snapshotting trust boundary rejects the subclass outright.
        with pytest.raises(SourceInstructionScopeError):
            SourceInstructionOccurrence(unit=evil)
        with pytest.raises(SourceInstructionScopeError):
            DeclaredOccurrence(unit=evil, declaration_ref="ref")

    def test_mutable_list_universe_refs_rejected(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            ScopeUniverse(
                universe_kind="curated_slice",
                enumeration_source_refs=["ref"],  # ty: ignore[invalid-argument-type]  # a list, not a tuple (adversarial)
                enumeration_policy_id="p",
                closed_world_claim=False,
            )

    def test_mutable_list_rows_rejected(self) -> None:
        occ = SourceInstructionOccurrence(unit=_unit())
        with pytest.raises(SourceInstructionScopeError):
            PilotScopeManifest(
                manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
                declared_universe=(), rows=[occ],  # ty: ignore[invalid-argument-type]  # a list, not a tuple (adversarial)
                declaration_provenance="self_declared_draft",
            )

    def test_object_setattr_on_passed_unit_does_not_change_snapshot(self) -> None:
        """A caller mutating the unit it PASSED must not change our row's id
        (we deep-snapshot at the boundary) — SOL-P0-04 witness."""
        u = _unit(locator=_loc(ordinal=1))
        occ = SourceInstructionOccurrence(unit=u)
        before = occ.occurrence_id()
        # Mutate the caller's original object post-construction.
        object.__setattr__(u, "source_unit_id", "sha256:tampered")
        assert occ.occurrence_id() == before  # snapshot decoupled

    def test_lying_str_subclass_status_rejected(self) -> None:
        class LyingStr(str):
            def __ne__(self, other: object) -> bool:  # would spoof the floor
                return False

            def __hash__(self) -> int:
                return hash(str(self))

        with pytest.raises(SourceInstructionScopeError):
            SourceInstructionStatus(
                verification_status="unverified",
                current_reliance_status=LyingStr("reliance_ready"),
            )

    def test_non_bool_closed_world_claim_rejected(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            ScopeUniverse(
                universe_kind="official_signed_enumeration",
                enumeration_source_refs=("ref",),
                enumeration_policy_id="p",
                closed_world_claim="yes",  # ty: ignore[invalid-argument-type]  # a str, not a bool (adversarial)
            )
        with pytest.raises(SourceInstructionScopeError):
            ScopeUniverse(
                universe_kind="official_signed_enumeration",
                enumeration_source_refs=(),  # empty refs
                enumeration_policy_id="p",
                closed_world_claim=True,
            )

    def test_reconciliation_validates_its_closed_verdict_and_counts(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            ScopeReconciliation(
                verdict="OK", shortfalls=(), surpluses=(), declared_count=0, row_count=0
            )
        with pytest.raises(SourceInstructionScopeError):
            ScopeReconciliation(
                verdict="RECONCILED", shortfalls=(), surpluses=(),
                declared_count=-1, row_count=0,
            )

    def test_discrepancy_validates_kind(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            ScopeDiscrepancy(kind="gap", occurrence_id="sha256:x", detail="d")

    # -- SOL-P0-P2-04: the manifest must not alias the caller's universe ------- #

    def test_object_setattr_on_passed_universe_does_not_change_manifest(self) -> None:
        """A caller flipping closed_world_claim on the universe it PASSED must not
        change the frozen manifest's id (we reconstruct the universe at the
        boundary)."""
        universe = _universe(kind="official_signed_enumeration", closed=False)
        m = build_independent_scope_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=universe,
            declared_universe=(), rows=(),
        )
        before = m.manifest_id()
        # Mutate the caller's original universe object post-construction.
        object.__setattr__(universe, "closed_world_claim", True)
        assert m.manifest_id() == before  # snapshot decoupled
        assert m.universe.closed_world_claim is False

    def test_non_exact_universe_rejected(self) -> None:
        class EvilUniverse(ScopeUniverse):
            pass

        evil = EvilUniverse(
            universe_kind="curated_slice", enumeration_source_refs=("r",),
            enumeration_policy_id="p", closed_world_claim=False,
        )
        with pytest.raises(SourceInstructionScopeError):
            PilotScopeManifest(
                manifest_scope_id="s", jurisdiction="fi", universe=evil,
                declared_universe=(), rows=(),
                declaration_provenance="self_declared_draft",
            )

    # -- SOL-P0-P2-05: reconciliation validates SEMANTICS, not nominal types --- #

    def test_reconciliation_rejects_reconciled_with_a_shortfall(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            ScopeReconciliation(
                verdict="RECONCILED",
                shortfalls=(ScopeDiscrepancy(kind="shortfall", occurrence_id="sha256:a", detail=""),),
                surpluses=(),
                declared_count=0,
                row_count=999,
            )

    def test_reconciliation_rejects_wrong_kind_in_collection(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            ScopeReconciliation(
                verdict="SHORTFALL",
                shortfalls=(ScopeDiscrepancy(kind="surplus", occurrence_id="sha256:a", detail=""),),
                surpluses=(),
                declared_count=1,
                row_count=0,
            )

    def test_reconciliation_rejects_inconsistent_intersection_counts(self) -> None:
        # SHORTFALL with 1 shortfall, 0 surplus: declared - 1 must equal row - 0.
        with pytest.raises(SourceInstructionScopeError):
            ScopeReconciliation(
                verdict="SHORTFALL",
                shortfalls=(ScopeDiscrepancy(kind="shortfall", occurrence_id="sha256:a", detail=""),),
                surpluses=(),
                declared_count=5,  # 5 - 1 = 4
                row_count=1,  # 1 - 0 = 1  → inconsistent
            )

    def test_reconciliation_accepts_a_consistent_shortfall(self) -> None:
        r = ScopeReconciliation(
            verdict="SHORTFALL",
            shortfalls=(ScopeDiscrepancy(kind="shortfall", occurrence_id="sha256:a", detail=""),),
            surpluses=(),
            declared_count=1,  # 1 - 1 = 0
            row_count=0,  # 0 - 0 = 0
        )
        assert r.verdict == "SHORTFALL"

    def test_mutating_a_passed_discrepancy_does_not_change_reconciliation(self) -> None:
        d = ScopeDiscrepancy(kind="shortfall", occurrence_id="sha256:a", detail="orig")
        r = ScopeReconciliation(
            verdict="SHORTFALL", shortfalls=(d,), surpluses=(),
            declared_count=1, row_count=0,
        )
        object.__setattr__(d, "detail", "tampered")
        assert r.shortfalls[0].detail == "orig"  # deep-reconstructed

    # -- residual: unbounded pre-validation before the cardinality bound ------- #

    def test_builder_rejects_non_tuple_iterable_before_materializing(self) -> None:
        """A generator (possibly infinite) is rejected before conversion, not
        iterated into a hang."""
        def gen() -> object:
            while True:  # pragma: no cover - must never be iterated
                yield SourceInstructionOccurrence(unit=_unit())

        with pytest.raises(SourceInstructionScopeError):
            build_self_declared_draft_manifest(
                manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
                occurrences=gen(),  # ty: ignore[invalid-argument-type]  # a generator, not a tuple (adversarial)
                declaration_ref="ref",
            )
        with pytest.raises(SourceInstructionScopeError):
            build_independent_scope_manifest(
                manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
                declared_universe=gen(),  # ty: ignore[invalid-argument-type]  # a generator, not a tuple (adversarial)
                rows=(),
            )


# --------------------------------------------------------------------------- #
# SOL-P0-P3-01..04: non-overridable denominator computation, structural         #
# eligible-result construction, reconciliation disjointness, aggregate bound.   #
# --------------------------------------------------------------------------- #


def _reconciled_independent_manifest() -> PilotScopeManifest:
    u = _unit()
    return build_independent_scope_manifest(
        manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
        declared_universe=(DeclaredOccurrence(unit=u, declaration_ref="ref"),),
        rows=(SourceInstructionOccurrence(unit=u),),
    )


class TestPass4FinalManifest:
    """SOL-P0-P4-01: PilotScopeManifest is FINAL at CLASS-CREATION as best-effort
    defense-in-depth — ORDINARY subclass definition is rejected (so an ordinary
    overridden __post_init__ / denominator_standing / is_draft / to_canonical_dict /
    manifest_id is not bound this way). This is NOT absolute: hostile same-interpreter
    class code that subclasses-and-neuters _FinalMeta and catches the __init_subclass__
    TypeError could still bind a rescued subclass. The load-bearing guarantee is that
    every LOAD-BEARING MODULE-OWNED reliance surface and manifest canonicalizer routes
    through an exact-typed module function that fails closed on any forced exact-class
    OR metaclass-rescued instance."""

    def test_manifest_subclass_definition_raises(self) -> None:
        # The best-effort final-class ban fires at CLASS-CREATION, rejecting ORDINARY
        # subclass definition (an ordinary subclass instance / overridden surface is not
        # bound this way). Not absolute — see the metaclass-rescue tests below.
        with pytest.raises(TypeError):
            class _EvilManifest(PilotScopeManifest):  # noqa: N801
                pass

    def test_manifest_subclass_overriding_post_init_also_raises_at_definition(self) -> None:
        # An ORDINARY subclass that would override __post_init__ to skip the exact-type
        # guard is rejected at class-creation — closing the ordinary "virtual
        # __post_init__" route best-effort (a metaclass-rescued subclass is still
        # possible for hostile same-interpreter code; its instance is rejected by every
        # module-owned reliance surface — see the Pass5 rescue tests).
        with pytest.raises(TypeError):
            class _EvilManifest(PilotScopeManifest):  # noqa: N801
                def __post_init__(self) -> None:  # would skip the guard
                    pass

    def test_forced_exact_instance_fails_closed(self) -> None:
        """A manifest FORCED via object.__new__ on the EXACT class (ordinary subclass
        definition is rejected best-effort) is a plain PilotScopeManifest over its
        slots: the module-owned computation exact-types it and it fails closed to a
        non-eligible DRAFT — it never publishes eligible standing, and the gate rejects
        it."""
        base = build_self_declared_draft_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            occurrences=(SourceInstructionOccurrence(unit=_unit()),), declaration_ref="ref",
        )
        forced = object.__new__(PilotScopeManifest)
        for slot in (
            "manifest_scope_id", "jurisdiction", "universe", "declared_universe",
            "rows", "declaration_provenance", "source_identity_proof",
            "independent_enumeration_proof",
        ):
            object.__setattr__(forced, slot, getattr(base, slot))
        assert forced.denominator_standing() == "non_denominator_draft"
        assert forced.is_draft() is True
        assert forced.to_canonical_dict()["denominator_standing"] == "non_denominator_draft"
        assert isinstance(forced.manifest_id(), str)
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(forced)

    def test_manifest_id_hashes_module_canonicalizer_not_instance_transport(self) -> None:
        # manifest_id + to_canonical_dict BOTH route through the exact-typed module
        # canonicalizer, so no overridable transport can be hashed as a forged id.
        m = build_self_declared_draft_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            occurrences=(SourceInstructionOccurrence(unit=_unit()),), declaration_ref="ref",
        )
        assert m.manifest_id() == leaf_hash(_DOMAIN_MANIFEST, _manifest_canonical_dict(m))
        assert m.to_canonical_dict() == _manifest_canonical_dict(m)

    def test_module_canonicalizer_exact_types(self) -> None:
        class _NotAManifest:
            pass

        with pytest.raises(SourceInstructionScopeError):
            _manifest_canonical_dict(_NotAManifest())  # ty: ignore[invalid-argument-type]


class TestPass4NonForgeableDenominatorResult:
    """SOL-P0-P4-02: DenominatorResult is FINAL (best-effort) and NON-AUTHORITATIVE.
    ORDINARY subclass definition is rejected (a rescued subclass could still be bound by
    hostile same-interpreter class code); there is no public eligibility token/field; an
    eligible verdict can never be built through the public constructor; and a standalone
    result forged via object.__setattr__ / object.__new__ is INERT — no MANIFEST /
    RELIANCE consumer trusts a standalone result's stored verdict (manifest standing
    always recomputes from the manifest). A standalone result's own to_canonical_dict
    display CAN show eligible, but no reliance/canonical manifest surface accepts it."""

    def test_result_subclass_definition_raises(self) -> None:
        with pytest.raises(TypeError):
            class _EvilResult(DenominatorResult):  # noqa: N801
                def __post_init__(self) -> None:  # would skip the public-eligible ban
                    pass

    def test_eligible_token_is_not_a_public_field(self) -> None:
        import dataclasses

        names = {f.name for f in dataclasses.fields(DenominatorResult)}
        assert "eligible_token" not in names
        r = DenominatorResult(verdict="not_a_reliance_denominator", reasons=("x",))
        assert not hasattr(r, "eligible_token")

    def test_eligible_result_not_directly_constructible(self) -> None:
        with pytest.raises(SourceInstructionScopeError):
            DenominatorResult(verdict="reliance_denominator_eligible", reasons=())

    def test_non_eligible_result_stays_freely_constructible(self) -> None:
        r = DenominatorResult(verdict="not_a_reliance_denominator", reasons=("x",))
        assert r.is_eligible() is False

    def test_setattr_verdict_forge_is_inert_to_reliance_surfaces(self) -> None:
        """object.__setattr__ can flip a STANDALONE result's stored verdict to
        eligible, but it is inert: no manifest surface / gate consumes a standalone
        result — they recompute from the manifest, which stays a rejected draft."""
        r = DenominatorResult(verdict="not_a_reliance_denominator", reasons=("x",))
        object.__setattr__(r, "verdict", "reliance_denominator_eligible")
        object.__setattr__(r, "reasons", ())
        assert r.is_eligible() is True  # the standalone object is mutable...
        # ...but every reliance surface recomputes and stays fail-closed:
        m = build_self_declared_draft_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            occurrences=(SourceInstructionOccurrence(unit=_unit()),), declaration_ref="ref",
        )
        assert m.denominator_standing() == "non_denominator_draft"
        assert m.denominator_result() is not r
        assert m.denominator_result().is_eligible() is False
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(m)

    def test_object_new_result_forge_is_inert_to_reliance_surfaces(self) -> None:
        raw = object.__new__(DenominatorResult)
        object.__setattr__(raw, "verdict", "reliance_denominator_eligible")
        object.__setattr__(raw, "reasons", ())
        assert raw.is_eligible() is True  # forged standalone...
        m = build_self_declared_draft_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            occurrences=(SourceInstructionOccurrence(unit=_unit()),), declaration_ref="ref",
        )
        # ...inert: standing + the gate recompute from the manifest.
        assert m.denominator_standing() == "non_denominator_draft"
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(m)

    def test_module_validator_can_mint_eligible(self) -> None:
        """The module validator alone can produce eligible (proving the final-class +
        no-public-eligible design does not deadlock the real mint path). We synthesize
        eligibility by monkeypatching the module-owned validity to True — the ONLY
        sanctioned mint route, through _eligible_denominator_result()."""
        import lawvm.core.source_instruction_scope as sis

        _ = _reconciled_independent_manifest()  # (kept for symmetry / readability)
        # Attach exact-typed proof carriers (base-class, snapshotted at construction).
        m = build_independent_scope_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            declared_universe=(DeclaredOccurrence(unit=_unit(), declaration_ref="ref"),),
            rows=(SourceInstructionOccurrence(unit=_unit()),),
            source_identity_proof=CanonicalSourceUnitBinding(bound_source_unit_id="sha256:x"),
            independent_enumeration_proof=IndependentEnumerationCommitment(
                committed_declared_universe_root="sha256:y"
            ),
        )
        orig_b, orig_e = sis._binding_is_valid, sis._enumeration_commitment_is_valid
        try:
            sis._binding_is_valid = lambda binding, manifest: True  # ty: ignore[invalid-assignment]
            sis._enumeration_commitment_is_valid = lambda commit, manifest: True  # ty: ignore[invalid-assignment]
            result = sis._compute_denominator_result(m)
            assert result.is_eligible() is True
            assert result.verdict == "reliance_denominator_eligible"
        finally:
            sis._binding_is_valid, sis._enumeration_commitment_is_valid = orig_b, orig_e

    def test_proof_subclass_is_valid_true_does_not_flip_module_validity(self) -> None:
        class EvilBinding(CanonicalSourceUnitBinding):
            def is_valid(self, manifest: PilotScopeManifest) -> bool:  # lies
                return True

        class EvilCommit(IndependentEnumerationCommitment):
            def is_valid(self, manifest: PilotScopeManifest) -> bool:  # lies
                return True

        m = _reconciled_independent_manifest()
        eb = EvilBinding(bound_source_unit_id="sha256:x")
        ec = EvilCommit(committed_declared_universe_root="sha256:y")
        assert eb.is_valid(m) is True  # the overridable method lies
        assert ec.is_valid(m) is True
        # …but the MODULE-OWNED validity is False regardless of the override.
        assert _binding_is_valid(cast(Any, eb), m) is False
        assert _enumeration_commitment_is_valid(cast(Any, ec), m) is False
        # And a subclass proof cannot even be attached to a manifest (exact-typed).
        with pytest.raises(SourceInstructionScopeError):
            build_independent_scope_manifest(
                manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
                declared_universe=(DeclaredOccurrence(unit=_unit(), declaration_ref="ref"),),
                rows=(SourceInstructionOccurrence(unit=_unit()),),
                source_identity_proof=eb,
            )


class TestPass5FinalMetaclassAndRescueBoundary:
    """SOL-P0-P5-01: class-finality is BEST-EFFORT, not absolute — the AUTHORITY
    boundary is the exact-type module functions + assert_reliance_denominator.

    The best-effort ``_FinalMeta`` metaclass raises on ordinary subclass creation and
    turns the descriptor-``__set_name__`` + plain-metaclass rescue (the published
    sol P0-P5-01 exploit) into a *metaclass conflict* at class-creation. A hostile
    author running same-interpreter class code can still subclass-and-neuter the
    metaclass AND catch ``__init_subclass__`` to bind a rescued subclass whose
    OVERRIDDEN display surfaces read eligible — but that rescued instance is inert to
    reliance: every LOAD-BEARING MODULE-OWNED reliance surface and manifest
    canonicalizer (the exact-type module functions + the exact base implementations
    invoked unbound) recomputes and REJECTS a non-exact instance. The rescued
    subclass's OWN overridden to_canonical_dict may DISPLAY eligible, but no
    module-owned reliance/canonical surface accepts it. These pins fix that boundary."""

    def test_ordinary_subclass_blocked_at_class_creation(self) -> None:
        # The metaclass + __init_subclass__ both reject ordinary subclassing.
        with pytest.raises(TypeError):
            class _EvilManifest(PilotScopeManifest):  # noqa: N801
                pass
        with pytest.raises(TypeError):
            class _EvilResult(DenominatorResult):  # noqa: N801
                pass

    def test_descriptor_capture_plain_metaclass_rescue_now_blocked(self) -> None:
        """The published sol P0-P5-01 route (a descriptor that captures its owner in
        ``__set_name__`` + a PLAIN metaclass that catches the ``__init_subclass__``
        ``TypeError`` and returns the captured class) is now blocked BEFORE any
        subclass object exists: because the base's metaclass is ``_FinalMeta``, a
        derived class whose metaclass is a plain ``type`` triggers a *metaclass
        conflict* at class-creation."""
        captured: list[type] = []

        class _Capture:
            def __set_name__(self, owner: type, name: str) -> None:
                captured.append(owner)

        class _RescuePlain(type):
            def __new__(mcls, name, bases, ns, **kw):  # type: ignore[no-untyped-def]
                try:
                    return super().__new__(mcls, name, bases, ns, **kw)
                except TypeError:
                    return captured[-1]

        with pytest.raises(TypeError):
            class _CapturedManifest(PilotScopeManifest, metaclass=_RescuePlain):  # noqa: N801  # ty: ignore[conflicting-metaclass]
                marker = _Capture()

        with pytest.raises(TypeError):
            class _CapturedResult(DenominatorResult, metaclass=_RescuePlain):  # noqa: N801  # ty: ignore[conflicting-metaclass]
                marker = _Capture()

    def test_metaclass_is_finalmeta(self) -> None:
        # Both carriers are built by _FinalMeta (so any derived class's metaclass must
        # be a subclass of it — closing the plain-metaclass route).
        assert type(PilotScopeManifest) is _FinalMeta
        assert type(DenominatorResult) is _FinalMeta

    def _rescued_manifest_subclass(self) -> type[PilotScopeManifest]:
        """Bind a hostile rescued PilotScopeManifest subclass via the ONLY residual
        route: a metaclass that IS a subclass of _FinalMeta (so no metaclass conflict),
        neuters its guard by calling ``type.__new__`` directly, and catches the base
        ``__init_subclass__`` ``TypeError``. This is out of the data-adversary boundary
        — we build it only to PROVE the reliance boundary rejects its instances."""
        captured: list[type] = []

        class _Capture:
            def __set_name__(self, owner: type, name: str) -> None:
                captured.append(owner)

        class _RescueHostile(_FinalMeta):
            def __new__(mcls, name, bases, ns, **kw):  # type: ignore[no-untyped-def]
                try:
                    return type.__new__(mcls, name, bases, ns)
                except TypeError:
                    return captured[-1]

        class _RescuedManifest(PilotScopeManifest, metaclass=_RescueHostile):  # noqa: N801
            __slots__ = ()
            marker = _Capture()

            def __post_init__(self) -> None:  # would skip the exact-type guard
                pass

            def denominator_standing(self) -> str:  # forged DISPLAY
                return "reliance_denominator_eligible"

            def is_draft(self) -> bool:  # forged DISPLAY
                return False

            def to_canonical_dict(self) -> dict[str, object]:
                return {"denominator_standing": "reliance_denominator_eligible"}  # forged DISPLAY

        return _RescuedManifest

    def test_rescued_subclass_instance_rejected_by_every_reliance_surface(self) -> None:
        """Even though a hostile author can BIND a rescued subclass whose overridden
        DISPLAY surfaces read eligible, its instance is inert: the reliance boundary
        (assert_reliance_denominator, the module canonicalizer, the module standing)
        exact-types and REJECTS it — no reliance decision can be flipped."""
        rescued = self._rescued_manifest_subclass()
        inst = object.__new__(rescued)  # bypass __init__ entirely
        # The overridden DISPLAY surfaces DO read eligible (that's the residual) —
        # including the rescued subclass's OWN inst.to_canonical_dict(), which returns
        # the forged {"denominator_standing": "reliance_denominator_eligible"} display.
        # That display is inert: no module-owned reliance/canonical surface accepts it
        # (the exact-typed rejections pinned just below), so it can flip no decision.
        assert inst.denominator_standing() == "reliance_denominator_eligible"
        assert inst.is_draft() is False
        # …but every LOAD-BEARING MODULE-OWNED reliance/canonical surface exact-types
        # and rejects the non-exact instance:
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(inst)
        with pytest.raises(SourceInstructionScopeError):
            # to_canonical_dict routes through the exact-typed module canonicalizer.
            PilotScopeManifest.to_canonical_dict(inst)
        with pytest.raises(SourceInstructionScopeError):
            _manifest_canonical_dict(inst)
        with pytest.raises(SourceInstructionScopeError):
            _compute_denominator_result(inst)
        with pytest.raises(SourceInstructionScopeError):
            # the MODULE-owned standing property (not the overridden one) recomputes.
            PilotScopeManifest.denominator_standing(inst)  # type: ignore[union-attr]

    def test_rescued_result_subclass_is_inert_to_manifest_reliance(self) -> None:
        """A hostile rescued DenominatorResult subclass whose ``is_eligible`` reads
        True is inert: no manifest surface / gate consumes a standalone result — they
        recompute from the manifest, which stays a rejected draft."""
        captured: list[type] = []

        class _Capture:
            def __set_name__(self, owner: type, name: str) -> None:
                captured.append(owner)

        class _RescueHostile(_FinalMeta):
            def __new__(mcls, name, bases, ns, **kw):  # type: ignore[no-untyped-def]
                try:
                    return type.__new__(mcls, name, bases, ns)
                except TypeError:
                    return captured[-1]

        class _RescuedResult(DenominatorResult, metaclass=_RescueHostile):  # noqa: N801
            __slots__ = ()
            marker = _Capture()

            def __post_init__(self) -> None:  # skip the public-eligible ban
                pass

            def is_eligible(self) -> bool:  # forged DISPLAY
                return True

        forged = object.__new__(_RescuedResult)
        assert forged.is_eligible() is True  # the standalone rescued object lies…
        # …inert: the manifest recomputes its own result via the module function.
        m = build_self_declared_draft_manifest(
            manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
            occurrences=(SourceInstructionOccurrence(unit=_unit()),), declaration_ref="ref",
        )
        assert m.denominator_standing() == "non_denominator_draft"
        assert m.denominator_result() is not forged
        assert m.denominator_result().is_eligible() is False
        with pytest.raises(SourceInstructionScopeError):
            assert_reliance_denominator(m)


class TestPass3ReconciliationDisjointness:
    """SOL-P0-P3-03: a reconciliation's discrepancy multiset must be a POSSIBLE
    set-difference result — no duplicate within a collection, disjoint across."""

    def test_rejects_duplicate_shortfall_ids(self) -> None:
        d = ScopeDiscrepancy(kind="shortfall", occurrence_id="sha256:a", detail="")
        with pytest.raises(SourceInstructionScopeError):
            ScopeReconciliation(
                verdict="SHORTFALL", shortfalls=(d, d), surpluses=(),
                declared_count=2, row_count=0,
            )

    def test_rejects_duplicate_surplus_ids(self) -> None:
        d = ScopeDiscrepancy(kind="surplus", occurrence_id="sha256:b", detail="")
        with pytest.raises(SourceInstructionScopeError):
            ScopeReconciliation(
                verdict="SURPLUS", shortfalls=(), surpluses=(d, d),
                declared_count=0, row_count=2,
            )

    def test_rejects_id_in_both_shortfall_and_surplus(self) -> None:
        s = ScopeDiscrepancy(kind="shortfall", occurrence_id="sha256:a", detail="")
        p = ScopeDiscrepancy(kind="surplus", occurrence_id="sha256:a", detail="")
        with pytest.raises(SourceInstructionScopeError):
            ScopeReconciliation(
                verdict="DIVERGENT", shortfalls=(s,), surpluses=(p,),
                declared_count=1, row_count=1,
            )


class TestPass3AggregateBound:
    """SOL-P0-P3-04: the population is bounded in AGGREGATE, before per-member
    deep construction / snapshot iteration."""

    def test_aggregate_declared_population_rejected_before_materialization(self) -> None:
        occ = SourceInstructionOccurrence(unit=_unit())
        declared = DeclaredOccurrence(
            unit=_unit(locator=_loc(ordinal=2)), declaration_ref="ref"
        )
        # Each input is individually within bound (==_MAX_POPULATION and 1), but the
        # declared universe = occurrences + extra_declared = _MAX_POPULATION + 1.
        big = (occ,) * _MAX_POPULATION
        with pytest.raises(SourceInstructionScopeError):
            build_self_declared_draft_manifest(
                manifest_scope_id="s", jurisdiction="fi", universe=_universe(),
                occurrences=big, declaration_ref="ref", extra_declared=(declared,),
            )

    def test_reconciliation_collection_cardinality_bounded_before_snapshot(self) -> None:
        d = ScopeDiscrepancy(kind="surplus", occurrence_id="sha256:a", detail="")
        oversized = (d,) * (_MAX_POPULATION + 1)
        with pytest.raises(SourceInstructionScopeError):
            ScopeReconciliation(
                verdict="SURPLUS", shortfalls=(), surpluses=oversized,
                declared_count=0, row_count=_MAX_POPULATION + 1,
            )
