"""FS3--FS6 shadow qualification for the internal finite selection lane."""

from dataclasses import replace

import pytest

from lawvm.substrate.selection import (
    FINITE_SELECTION_RULE_ID,
    PROFILE_GOVERNING_TEXT,
    FiniteApplicabilityFact,
    FiniteBlockerRecord,
    FiniteBlockerSet,
    FiniteCandidateRecord,
    FiniteCandidateSet,
    FiniteCandidateDisposition,
    FiniteDecisionBasis,
    FinitePrecedenceEvidence,
    FinitePrecedenceOverride,
    FiniteResidualDisposition,
    FiniteResidualEffect,
    FiniteScopeQuery,
    FiniteSelectionDataset,
    FiniteSelectionError,
    FiniteSelectionIndex,
    FiniteSelectionInterval,
    FiniteSelectionBoundary,
    FiniteSelectionRow,
    FiniteSelectionStatus,
    FiniteSourceBundleBinding,
    ScopePredicate,
    TemporalBasis,
    derive_finite_selection_index,
    finite_atomic_intervals,
    finite_v1_profiles,
)
from lawvm.substrate.source import SourceBundleVersion, SourcePolicy
from lawvm.substrate.selection_universe_checker_rc0 import (
    FiniteSelectionCheckCodeRC0,
    FiniteSelectionCheckInputRC0,
    FiniteSelectionTrustAnchorRC0,
    FiniteSelectionVerificationStatusRC0,
    check_finite_selection_universe_rc0,
)
from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.timeline_selection_account import (
    TimelineSelectionAccountStatus,
    TimelineSelectionBoundaryOwner,
    TimelineSelectionBoundaryWitness,
    TimelineSelectionCellStatus,
    TimelineSelectionPopulation,
    TimelineSelectionProfile,
    TimelineSelectionResidualCode,
    TimelineSelectionTimelineInput,
    build_timeline_selection_account,
)
from lawvm.substrate.roots import leaf_hash

def _fact(
    node: str,
    *,
    effect: tuple[str, str | None] = ("2020-01-01", "2023-01-01"),
    account: tuple[str, str | None] = ("acct:1", "acct:3"),
    scope: ScopePredicate | None = None,
    rail: str = "permanent",
    source: str = "source:a",
    source_order: int | None = 1,
    operation_sequence: int | None = 1,
    temporal_kind: str = "fixed_date",
    event_refs: tuple[str, ...] = (),
    residual_refs: tuple[str, ...] = (),
) -> FiniteApplicabilityFact:
    return FiniteApplicabilityFact(
        work_id="work:fi:301/2004",
        address_id="section:7",
        node_version_id=node,
        content_leaf_hash=f"leaf:{node}",
        branch_id="actual",
        effect_interval=FiniteSelectionInterval(*effect),
        enactment_interval=FiniteSelectionInterval("2019-01-01", "2023-01-01"),
        account_interval=FiniteSelectionInterval(*account),
        rail=rail,
        scope_predicate=scope or ScopePredicate(dimensions={}),
        precedence_class="same_rail_latest",
        precedence=FinitePrecedenceEvidence(
            source_id=source,
            source_order=source_order,
            operation_sequence=operation_sequence,
        ),
        temporal_basis=TemporalBasis(kind=temporal_kind, event_refs=event_refs),
        produced_by_transition_id=f"transition:{node}",
        residual_refs=residual_refs,
    )


def _dataset(
    facts: tuple[FiniteApplicabilityFact, ...],
    *,
    queries: tuple[FiniteScopeQuery, ...] = (FiniteScopeQuery(),),
    profiles=None,
    effect_horizon: tuple[str, str] = ("2020-01-01", "2023-01-01"),
    account_horizon: tuple[str, str] = ("acct:1", "acct:3"),
    residual_dispositions: tuple[FiniteResidualDisposition, ...] = (),
    precedence_overrides: tuple[FinitePrecedenceOverride, ...] = (),
) -> FiniteSelectionDataset:
    selected_profiles = tuple(profiles or finite_v1_profiles()[:1])
    return FiniteSelectionDataset(
        work_id="work:fi:301/2004",
        source_bundle_root="sha256:source-bundle-fixture",
        source_policy_id="keeper:fi:latest",
        effect_horizon=FiniteSelectionInterval(*effect_horizon),
        account_horizon=FiniteSelectionInterval(*account_horizon),
        addresses=("section:7",),
        branches=("actual",),
        profiles=selected_profiles,
        scope_queries=queries,
        facts=facts,
        residual_dispositions=residual_dispositions,
        precedence_overrides=precedence_overrides,
    )


def _only_row(index):
    assert len(index.rows) == 1
    return next(iter(index.rows.values()))


def _external_expected_index(index):
    """Fixture-side copy standing in for a separately produced expectation."""

    return replace(
        index,
        rows=dict(index.rows),
        candidate_sets=dict(index.candidate_sets),
        cell_fact_population_roots=dict(index.cell_fact_population_roots),
    )


def _independent_expected_single_fact_index(
    dataset: FiniteSelectionDataset,
) -> FiniteSelectionIndex:
    """Hand-enumerated one-cell fixture; it never calls the production selector."""

    cells = dataset.cells()
    assert len(cells) == 1
    assert len(dataset.facts) == 1
    cell = cells[0]
    fact = dataset.facts[0]
    candidate_set = FiniteCandidateSet(
        cell_id=cell.cell_id(),
        candidates=(
            FiniteCandidateRecord(
                fact_id=fact.fact_id(),
                node_version_id=fact.node_version_id,
                rail=fact.rail,
                disposition=FiniteCandidateDisposition.ELIGIBLE,
                eligible=True,
            ),
        ),
    )
    row = FiniteSelectionRow(
        cell=cell,
        status=FiniteSelectionStatus.SELECTED,
        candidate_set_id=candidate_set.candidate_set_id(),
        selected_node_version_id=fact.node_version_id,
        decision_basis=FiniteDecisionBasis(
            rule_id=FINITE_SELECTION_RULE_ID,
            applicability_fact_refs=(fact.fact_id(),),
        ),
    )
    return FiniteSelectionIndex(
        rows={cell.cell_id(): row},
        candidate_sets={cell.cell_id(): candidate_set},
        cell_fact_population_roots={
            cell.cell_id(): candidate_set.fact_population_root(),
        },
        binding=dataset.binding,
        profile_root=dataset.profile_root(),
        fact_root=dataset.fact_root(),
        scope_predicate_root=dataset.scope_predicate_root(),
        scope_query_root=dataset.scope_query_root(),
        residual_policy_root=dataset.residual_policy_root(),
        precedence_override_root=dataset.precedence_override_root(),
        effect_boundary_root=dataset.effect_boundary_root(),
        account_boundary_root=dataset.account_boundary_root(),
    )


def test_finite_partition_is_closed_non_overlapping_and_bounded() -> None:
    cells = finite_atomic_intervals(
        FiniteSelectionInterval("2020-01-01", "2023-01-01"),
        (
            FiniteSelectionInterval("2020-01-01", "2023-01-01"),
            FiniteSelectionInterval("2021-01-01", "2022-01-01"),
        ),
    )
    assert cells == (
        FiniteSelectionInterval("2020-01-01", "2021-01-01"),
        FiniteSelectionInterval("2021-01-01", "2022-01-01"),
        FiniteSelectionInterval("2022-01-01", "2023-01-01"),
    )
    assert all(left.end == right.start for left, right in zip(cells, cells[1:], strict=False))
    with pytest.raises(FiniteSelectionError):
        finite_atomic_intervals(
            FiniteSelectionInterval("2020-01-01", None),
            (),
        )


def test_boundary_owner_reference_is_committed_separately_from_derived_cells() -> None:
    """A matching token with a different owner must not share a boundary root."""

    base = _dataset((
        _fact("base", temporal_kind="event_bound", event_refs=("event:one",)),
    ))
    owned = replace(
        base,
        effect_boundaries=(
            FiniteSelectionBoundary(
                token="2021-01-01",
                owner_ref="event:one",
                axis="effect",
            ),
        ),
    )
    foreign = replace(
        owned,
        effect_boundaries=(
            FiniteSelectionBoundary(
                token="2021-01-01",
                owner_ref="event:foreign",
                axis="effect",
            ),
        ),
    )

    assert owned.effect_cells() == foreign.effect_cells()
    assert owned.effect_boundary_root() != foreign.effect_boundary_root()
    assert owned.effect_boundaries[0].boundary_id() != foreign.effect_boundaries[0].boundary_id()
    assert derive_finite_selection_index(owned).finite_index_root() != derive_finite_selection_index(foreign).finite_index_root()


def test_dataset_derives_total_cartesian_cells_and_explicit_binding() -> None:
    dataset = _dataset(
        (
            _fact("base"),
            _fact("temporary", effect=("2021-01-01", "2022-01-01"), rail="temporary", source="source:b"),
        ),
        queries=(FiniteScopeQuery(), FiniteScopeQuery({"territory": ("FI",)})),
    )
    index = derive_finite_selection_index(dataset)
    # 2 effect cells × 2 scope queries × 1 account cell × 1 address/branch/profile.
    assert len(index.rows) == 6
    assert all(row.cell.source_policy_id == dataset.source_policy_id for row in index.rows.values())
    assert index.binding.source_bundle_root == dataset.source_bundle_root
    assert index.binding.account_horizon == dataset.account_horizon
    assert index.replay_authorized is False
    assert index.finite_index_root().startswith("sha256:")


def test_finite_binding_accepts_only_the_exact_substrate_bundle() -> None:
    bundle = SourceBundleVersion(
        corpus_version="fi:corpus:2026-08-10",
        built_under_source_policy=SourcePolicy.KEEPER_LATEST_SEMANTIC,
        checkable_under_source_policy=SourcePolicy.ARCHIVAL_EXACT,
        manifestation_ids=(),
        source_unit_ids=(),
        correction_event_ids=(),
    )
    dataset = replace(
        _dataset((_fact("base"),)),
        source_bundle_root=bundle.source_bundle_version_id(),
    )
    binding = FiniteSourceBundleBinding.from_bundle(bundle)

    assert binding.bind_dataset(dataset) == dataset.binding
    assert binding.corpus_version == bundle.corpus_version
    assert binding.replay_authorized is False
    with pytest.raises(FiniteSelectionError, match="does not match"):
        binding.bind_dataset(_dataset((_fact("base"),)))


def test_heterogeneous_candidate_population_retains_lower_precedence_fact() -> None:
    dataset = _dataset(
        (
            _fact("base"),
            _fact("temporary", effect=("2021-01-01", "2022-01-01"), rail="temporary", source="source:b"),
        )
    )
    index = derive_finite_selection_index(dataset)
    middle = next(
        row
        for row in index.rows.values()
        if row.cell.effect_interval == FiniteSelectionInterval("2021-01-01", "2022-01-01")
    )
    assert middle.status is FiniteSelectionStatus.SELECTED
    assert middle.selected_node_version_id == "temporary"
    candidates = index.candidate_sets[middle.cell.cell_id()].candidates
    assert {candidate.node_version_id for candidate in candidates} == {"base", "temporary"}
    assert any(
        candidate.node_version_id == "base"
        and candidate.disposition is FiniteCandidateDisposition.LOWER_PRECEDENCE
        for candidate in candidates
    )


def test_scope_refinement_preserves_ambiguity_and_out_of_scope_distinction() -> None:
    scoped = _fact(
        "ew",
        scope=ScopePredicate(dimensions={"territory": ("E", "W")}),
    )
    dataset = _dataset(
        (scoped,),
        queries=(FiniteScopeQuery(), FiniteScopeQuery({"territory": ("E",)}), FiniteScopeQuery({"territory": ("S",)})),
    )
    index = derive_finite_selection_index(dataset)
    rows_by_query = {row.cell.scope_query_id: row for row in index.rows.values()}
    assert rows_by_query[FiniteScopeQuery().scope_query_id()].status is FiniteSelectionStatus.AMBIGUOUS_MISSING_SCOPE
    assert rows_by_query[FiniteScopeQuery().scope_query_id()].required_scope_dimensions == ("territory",)
    assert rows_by_query[FiniteScopeQuery({"territory": ("E",)}).scope_query_id()].status is FiniteSelectionStatus.SELECTED
    assert rows_by_query[FiniteScopeQuery({"territory": ("S",)}).scope_query_id()].status is FiniteSelectionStatus.OUT_OF_SCOPE


def test_temporal_and_residual_uncertainty_blocks_with_typed_reasons() -> None:
    temporal = _dataset((_fact("event", temporal_kind="event_bound"),))
    temporal_row = _only_row(derive_finite_selection_index(temporal))
    assert temporal_row.status is FiniteSelectionStatus.BLOCKED
    assert temporal_row.block_reason == "event_bound_unresolved"

    residual = _dataset((_fact("residual", residual_refs=("residual:unknown",)),))
    residual_row = _only_row(derive_finite_selection_index(residual))
    assert residual_row.status is FiniteSelectionStatus.BLOCKED
    assert residual_row.block_reason == "source_policy_unclassified"

    bound_fact = _fact("bound", temporal_kind="event_bound", event_refs=("event:commencement",))
    bound_dataset = replace(
        _dataset((bound_fact,)),
        effect_boundaries=(
            FiniteSelectionBoundary(
                token="2020-06-01",
                owner_ref="event:commencement",
                axis="effect",
            ),
        ),
    )
    bound_row = next(
        row
        for row in derive_finite_selection_index(bound_dataset).rows.values()
        if row.status is FiniteSelectionStatus.SELECTED
    )
    assert bound_row.status is FiniteSelectionStatus.SELECTED


def test_incomparable_blockers_retain_exact_facts_and_residuals() -> None:
    temporal = _fact("event", temporal_kind="event_bound")
    residual = _fact(
        "residual",
        residual_refs=("residual:expiry", "residual:unknown"),
    )
    expiry = FiniteResidualDisposition(
        residual_id="residual:expiry",
        profile_id=PROFILE_GOVERNING_TEXT,
        effect=FiniteResidualEffect.BLOCKS,
        block_reason="expiry_unverified",
    )

    index = derive_finite_selection_index(
        _dataset((temporal, residual), residual_dispositions=(expiry,))
    )
    row = _only_row(index)
    candidate_set = index.candidate_sets[row.cell.cell_id()]

    assert row.status is FiniteSelectionStatus.BLOCKED
    assert len(row.blocker_set.records) == 3
    assert row.block_reason == row.blocker_set.display_reason()
    assert row.block_reason == "event_bound_unresolved"
    assert row.blocker_set == candidate_set.blocker_set()
    assert {
        (record.fact_id, record.reason, record.residual_refs)
        for record in row.blocker_set.records
    } == {
        (temporal.fact_id(), "event_bound_unresolved", ()),
        (residual.fact_id(), "expiry_unverified", ("residual:expiry",)),
        (residual.fact_id(), "source_policy_unclassified", ("residual:unknown",)),
    }
    assert row.blocker_set.records == tuple(
        sorted(
            row.blocker_set.records,
            key=lambda record: (record.reason, record.fact_id, record.residual_refs),
        )
    )


def test_blocker_set_and_roots_are_permutation_invariant() -> None:
    temporal = _fact("event", temporal_kind="event_bound")
    residual = _fact("residual", residual_refs=("residual:unknown",))
    first = derive_finite_selection_index(_dataset((temporal, residual)))
    second = derive_finite_selection_index(_dataset((residual, temporal)))

    first_row = _only_row(first)
    second_row = _only_row(second)
    assert first.finite_index_root() == second.finite_index_root()
    assert first_row.blocker_set == second_row.blocker_set
    assert first_row.row_id == second_row.row_id


def test_block_reason_is_only_the_registered_display_projection() -> None:
    row = _only_row(
        derive_finite_selection_index(
            _dataset((_fact("event", temporal_kind="event_bound"),))
        )
    )

    with pytest.raises(FiniteSelectionError, match="display projection"):
        replace(row, block_reason="source_policy_unclassified")
    with pytest.raises(FiniteSelectionError, match="blocker records"):
        replace(row, blocker_set=FiniteBlockerSet())


def test_candidate_blocker_records_bind_their_exact_fact() -> None:
    fact = _fact("event", temporal_kind="event_bound")
    with pytest.raises(FiniteSelectionError, match="candidate fact_id"):
        FiniteCandidateRecord(
            fact_id=fact.fact_id(),
            node_version_id=fact.node_version_id,
            rail=fact.rail,
            disposition=FiniteCandidateDisposition.TEMPORAL_UNRESOLVED,
            eligible=False,
            rejected_reason="typed temporal basis unresolved: event_bound_unresolved",
            blocker_set=FiniteBlockerSet(
                (
                    FiniteBlockerRecord(
                        fact_id="fact:foreign",
                        reason="event_bound_unresolved",
                    ),
                )
            ),
        )


def test_qualifying_residual_is_policy_derived_and_retained_on_selected_row() -> None:
    fact = _fact("qualified", residual_refs=("residual:expiry",))
    disposition = FiniteResidualDisposition(
        residual_id="residual:expiry",
        profile_id=PROFILE_GOVERNING_TEXT,
        effect=FiniteResidualEffect.QUALIFIES,
        policy_root="sha256:policy",
    )
    row = _only_row(derive_finite_selection_index(_dataset((fact,), residual_dispositions=(disposition,))))
    assert row.status is FiniteSelectionStatus.SELECTED
    assert row.qualifying_residual_refs == ("residual:expiry",)


def test_same_moment_cross_source_candidates_block_without_proof() -> None:
    dataset = _dataset(
        (
            _fact("left", source="source:left", source_order=None, operation_sequence=None),
            _fact("right", source="source:right", source_order=None, operation_sequence=None),
        )
    )
    row = _only_row(derive_finite_selection_index(dataset))
    assert row.status is FiniteSelectionStatus.BLOCKED
    assert row.block_reason == "same_day_precedence_unresolved"


def test_proof_bearing_override_resolves_incomparable_candidates() -> None:
    left = _fact("left", source="source:left", source_order=None, operation_sequence=None)
    right = _fact("right", source="source:right", source_order=None, operation_sequence=None)
    override = FinitePrecedenceOverride(
        winner_fact_id=right.fact_id(),
        loser_fact_id=left.fact_id(),
        rule_id="fixture:explicit-precedence",
        proof_refs=("proof:fixture",),
    )
    index = derive_finite_selection_index(_dataset((left, right), precedence_overrides=(override,)))
    row = _only_row(index)
    assert row.status is FiniteSelectionStatus.SELECTED
    assert row.selected_node_version_id == "right"
    assert row.decision_basis is not None
    assert override.override_id() in row.decision_basis.precedence_override_refs


def test_nonzero_precedence_requires_explicit_proof() -> None:
    with pytest.raises(FiniteSelectionError):
        FinitePrecedenceEvidence(explicit_priority=1)


def test_finite_checker_result_commitment_rejects_post_construction_status_tamper() -> None:
    dataset = _dataset((_fact("base"),))
    index = derive_finite_selection_index(dataset)
    expected_index = _independent_expected_single_fact_index(dataset)
    anchor = FiniteSelectionTrustAnchorRC0.from_index(
        expected_index,
        externally_owned=True,
    )
    result = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(
            dataset=dataset,
            claimed_index=index,
            expected_index=expected_index,
            trust_anchor=anchor,
        )
    )

    assert result.valid()
    object.__setattr__(result, "status", FiniteSelectionVerificationStatusRC0.MISMATCH)

    assert result.result_root_matches_body() is False
    assert result.valid() is False


def test_finite_checker_rejects_tampered_blocker_records() -> None:
    dataset = _dataset((_fact("event", temporal_kind="event_bound"),))
    claimed = derive_finite_selection_index(dataset)
    # Keep a separate typed expected object so the nested mutation below does
    # not alter both sides of the checker comparison through shared fixtures.
    expected = derive_finite_selection_index(dataset)
    anchor = FiniteSelectionTrustAnchorRC0.from_index(
        expected,
        externally_owned=True,
    )
    cell_id = next(iter(claimed.rows))
    candidate = claimed.candidate_sets[cell_id].candidates[0]
    # Simulate a decoded carrier whose nested blocker set was changed after
    # the candidate/index commitments were computed.  The checker must retain
    # the exact blocker-set residual instead of accepting row/root parity.
    object.__setattr__(candidate, "blocker_set", FiniteBlockerSet())

    result = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(
            dataset=dataset,
            claimed_index=claimed,
            expected_index=expected,
            trust_anchor=anchor,
        )
    )

    assert result.status is FiniteSelectionVerificationStatusRC0.MISMATCH
    assert result.has_code(FiniteSelectionCheckCodeRC0.BLOCKER_SET_MISMATCH)
    assert result.replay_authorized is False
    assert result.selection_authorized() is False


def test_checker_requires_external_anchor_and_detects_row_and_population_tamper() -> None:
    dataset = _dataset((_fact("base"),))
    index = derive_finite_selection_index(dataset)
    expected_index = _independent_expected_single_fact_index(dataset)
    anchor = FiniteSelectionTrustAnchorRC0.from_index(
        expected_index,
        externally_owned=True,
    )
    checked = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(
            dataset=dataset,
            claimed_index=index,
            expected_index=expected_index,
            trust_anchor=anchor,
        )
    )
    assert checked.status is FiniteSelectionVerificationStatusRC0.VERIFIED_EXACT
    assert checked.valid()
    assert checked.replay_authorized is False
    assert checked.selection_authorized() is False

    changed_dataset = replace(dataset, facts=(_fact("other"),))
    changed_dataset_result = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(
            dataset=changed_dataset,
            claimed_index=index,
            expected_index=expected_index,
            trust_anchor=anchor,
        )
    )
    assert changed_dataset_result.status is FiniteSelectionVerificationStatusRC0.MISMATCH
    assert changed_dataset_result.has_code(FiniteSelectionCheckCodeRC0.BINDING_MISMATCH)

    missing_anchor = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(dataset=dataset, claimed_index=index, trust_anchor=None)
    )
    assert missing_anchor.status is FiniteSelectionVerificationStatusRC0.NOT_COMPUTED
    assert missing_anchor.has_code(FiniteSelectionCheckCodeRC0.TRUST_ANCHOR_MISSING)

    missing_expected = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(
            dataset=dataset,
            claimed_index=index,
            trust_anchor=anchor,
        )
    )
    assert missing_expected.status is FiniteSelectionVerificationStatusRC0.NOT_COMPUTED
    assert missing_expected.has_code(
        FiniteSelectionCheckCodeRC0.EXPECTED_UNIVERSE_MISSING
    )

    self_referential = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(
            dataset=dataset,
            claimed_index=index,
            expected_index=index,
            trust_anchor=anchor,
        )
    )
    assert self_referential.status is FiniteSelectionVerificationStatusRC0.NOT_COMPUTED
    assert self_referential.has_code(
        FiniteSelectionCheckCodeRC0.EXPECTED_UNIVERSE_SELF_REFERENCE
    )

    row = _only_row(index)
    forged_row = replace(row, status=FiniteSelectionStatus.ABSENT, selected_node_version_id=None)
    forged = replace(index, rows={row.cell.cell_id(): forged_row})
    forged_result = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(
            dataset=dataset,
            claimed_index=forged,
            expected_index=expected_index,
            trust_anchor=anchor,
        )
    )
    assert forged_result.status is FiniteSelectionVerificationStatusRC0.MISMATCH
    assert forged_result.has_code(FiniteSelectionCheckCodeRC0.ROW_DERIVATION_MISMATCH)

    empty = replace(index, rows={}, candidate_sets={}, cell_fact_population_roots={})
    empty_result = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(
            dataset=dataset,
            claimed_index=empty,
            expected_index=expected_index,
            trust_anchor=anchor,
        )
    )
    assert empty_result.has_code(FiniteSelectionCheckCodeRC0.CELL_DOMAIN_MISMATCH)

    rerooted = replace(index, fact_root="sha256:forged-fact-root")
    rerooted_result = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(
            dataset=dataset,
            claimed_index=rerooted,
            expected_index=expected_index,
            trust_anchor=anchor,
        )
    )
    assert rerooted_result.has_code(FiniteSelectionCheckCodeRC0.INDEX_ROOT_MISMATCH)


def test_checker_rejects_expected_population_that_omits_declared_cell() -> None:
    """The external expected index must cover the typed question surface."""

    dataset = _dataset(
        (
            _fact("base"),
            _fact(
                "boundary",
                effect=("2021-01-01", "2023-01-01"),
                source="source:boundary",
            ),
        )
    )
    full_index = derive_finite_selection_index(dataset)
    assert len(dataset.cells()) == len(full_index.rows) == 2

    retained_cell = sorted(full_index.rows)[0]
    incomplete_expected = replace(
        full_index,
        rows={retained_cell: full_index.rows[retained_cell]},
        candidate_sets={
            retained_cell: full_index.candidate_sets[retained_cell]
        },
        cell_fact_population_roots={
            retained_cell: full_index.cell_fact_population_roots[retained_cell]
        },
    )
    # Distinct claimed/expected objects model the external expected-universe
    # seam; the anchor is intentionally built from the malformed fixture so
    # the declared-domain guard, rather than anchor mismatch, is load-bearing.
    claimed = replace(
        incomplete_expected,
        rows=dict(incomplete_expected.rows),
        candidate_sets=dict(incomplete_expected.candidate_sets),
        cell_fact_population_roots=dict(
            incomplete_expected.cell_fact_population_roots
        ),
    )
    anchor = FiniteSelectionTrustAnchorRC0.from_index(
        incomplete_expected,
        externally_owned=True,
    )

    result = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(
            dataset=dataset,
            claimed_index=claimed,
            expected_index=incomplete_expected,
            trust_anchor=anchor,
        )
    )

    assert result.status is FiniteSelectionVerificationStatusRC0.MISMATCH
    assert result.has_code(
        FiniteSelectionCheckCodeRC0.DECLARED_CELL_DOMAIN_MISMATCH
    )
    assert result.replay_authorized is False
    assert result.selection_authorized() is False


def test_checker_rejects_typed_candidate_that_escapes_declared_fact_population() -> None:
    """Candidate/root parity cannot hide a fact absent from the typed dataset."""

    dataset = _dataset((_fact("base"),))
    index = derive_finite_selection_index(dataset)
    cell_id = next(iter(index.rows))
    candidate_set = index.candidate_sets[cell_id]
    assert len(candidate_set.candidates) == 1
    forged_candidate = replace(
        candidate_set.candidates[0],
        fact_id="fact:outside-dataset",
        node_version_id="node:outside-dataset",
    )
    forged_set = FiniteCandidateSet(
        cell_id=cell_id,
        candidates=(forged_candidate,),
    )
    forged_row = replace(
        index.rows[cell_id],
        candidate_set_id=forged_set.candidate_set_id(),
    )
    forged_index = replace(
        index,
        rows={cell_id: forged_row},
        candidate_sets={cell_id: forged_set},
        cell_fact_population_roots={
            cell_id: forged_set.fact_population_root(),
        },
    )
    # Model an externally produced expected index that independently repeats
    # the malformed population.  The closure guard must still bind both
    # indexes to the declared typed dataset facts.
    expected_forged_index = _external_expected_index(forged_index)
    anchor = FiniteSelectionTrustAnchorRC0.from_index(
        expected_forged_index,
        externally_owned=True,
    )

    result = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(
            dataset=dataset,
            claimed_index=forged_index,
            expected_index=expected_forged_index,
            trust_anchor=anchor,
        )
    )

    assert result.status is FiniteSelectionVerificationStatusRC0.MISMATCH
    assert result.has_code(
        FiniteSelectionCheckCodeRC0.CANDIDATE_POPULATION_MISMATCH
    )
    assert result.replay_authorized is False
    assert result.selection_authorized() is False


def test_checker_and_roots_are_permutation_invariant() -> None:
    base = _dataset((_fact("a"), _fact("b", effect=("2021-01-01", "2023-01-01"), source="source:b")))
    reversed_dataset = _dataset(tuple(reversed(base.facts)))
    first = derive_finite_selection_index(base)
    second = derive_finite_selection_index(reversed_dataset)
    expected_second = _external_expected_index(first)
    assert first.finite_index_root() == second.finite_index_root()
    anchor = FiniteSelectionTrustAnchorRC0.from_index(first, externally_owned=True)
    result = check_finite_selection_universe_rc0(
        FiniteSelectionCheckInputRC0(
            dataset=reversed_dataset,
            claimed_index=second,
            expected_index=expected_second,
            trust_anchor=anchor,
        )
    )
    assert result.valid()


def test_source_binding_changes_identity_without_rederiving_legal_state() -> None:
    fact = _fact("base")
    first = derive_finite_selection_index(_dataset((fact,)))
    second_dataset = replace(_dataset((fact,)), source_bundle_root="sha256:another-source")
    second = derive_finite_selection_index(second_dataset)
    assert first.binding.binding_id() != second.binding.binding_id()
    assert tuple(first.rows) == tuple(second.rows)
    assert first.finite_index_root() != second.finite_index_root()
    assert first.replay_authorized is second.replay_authorized is False


def _timeline_account_fixture():
    context_root = "sha256:timeline-context-fi-r4"
    migration_root = "sha256:migration-context-fi-r4"
    work_id = "2023/127"
    source_policy_id = "fi:r4:e1"

    def address(section: int) -> LegalAddress:
        return LegalAddress(path=(("section", str(section)),))

    def timeline_input(section: int) -> TimelineSelectionTimelineInput:
        target = address(section)
        base = ProvisionVersion(
            effective="2020-01-01",
            enacted="2020-01-01",
            content=IRNode(kind=IRNodeKind.SECTION, label=str(section), text="base"),
            source=OperationSource(statute_id="2023/127"),
            operation_sequence=1,
        )
        amendment = ProvisionVersion(
            effective="2026-01-26",
            enacted="2026-01-26",
            content=IRNode(kind=IRNodeKind.SECTION, label=str(section), text="amended"),
            source=OperationSource(statute_id="2026/87"),
            operation_sequence=2,
        )
        return TimelineSelectionTimelineInput(
            address=target,
            timeline=ProvisionTimeline(address=target, versions=(base, amendment)),
            branch_id="actual",
            language_id="fi",
            timeline_context_root=context_root,
        )

    entries = (timeline_input(3), timeline_input(4))
    population = TimelineSelectionPopulation(
        work_id=work_id,
        timelines=entries,
        population_root="sha256:placeholder",
        timeline_context_root=context_root,
        migration_context_root=migration_root,
        source_policy_id=source_policy_id,
    )
    population = replace(population, population_root=population.recomputed_population_root())
    profile = TimelineSelectionProfile(
        profile_id="fi.r4.e1",
        work_id=work_id,
        query_type="governing",
        branch_id="actual",
        language_id="fi",
        addresses=(address(3), address(4)),
        as_of_dates=("2026-01-25", "2026-01-26"),
        source_policy_id=source_policy_id,
    )
    witnesses = tuple(
        TimelineSelectionBoundaryWitness(
            as_of=as_of,
            owners=tuple(
                TimelineSelectionBoundaryOwner(
                    owner_ref=f"op:{as_of}:{section}",
                    target_address=address(section),
                    effective_date=as_of,
                )
                for section in (3, 4)
            ),
            timeline_context_root=context_root,
            rule_id="fi.r4.typed_effective_date.v1",
        )
        for as_of in profile.as_of_dates
    )
    return population, profile, witnesses


def test_population_relative_timeline_account_qualifies_four_cells() -> None:
    population, profile, witnesses = _timeline_account_fixture()
    account = build_timeline_selection_account(population, profile, witnesses)

    assert account.status is TimelineSelectionAccountStatus.QUALIFIED
    assert account.qualified()
    assert len(account.cells) == 4
    assert all(cell.status is TimelineSelectionCellStatus.SELECTED for cell in account.cells)
    assert all(cell.selected_state_root for cell in account.cells)
    assert {finding.code for finding in account.findings} == {
        "source_currentness_not_computed",
        "portable_version_identity_not_computed",
    }
    assert account.replay_authorized is False
    assert account.authorizes_mutation is False


def test_population_relative_account_retains_boundary_and_root_blockers() -> None:
    population, profile, witnesses = _timeline_account_fixture()
    tampered = replace(
        witnesses[0],
        owners=(
            replace(witnesses[0].owners[0], effective_date="2026-01-24"),
            witnesses[0].owners[1],
        ),
    )
    account = build_timeline_selection_account(population, profile, (tampered, witnesses[1]))

    assert account.status is TimelineSelectionAccountStatus.BLOCKED
    assert not account.qualified()
    assert any(
        residual.code is TimelineSelectionResidualCode.BOUNDARY_NOT_QUALIFIED
        for residual in account.residuals
    )
    assert len(account.cells) == 4

    rerooted = replace(population, population_root="sha256:foreign-population-root")
    rerooted_account = build_timeline_selection_account(rerooted, profile, witnesses)
    assert rerooted_account.status is TimelineSelectionAccountStatus.BLOCKED
    assert any(
        residual.code is TimelineSelectionResidualCode.POPULATION_ROOT_MISMATCH
        for residual in rerooted_account.residuals
    )


def test_population_relative_account_is_permutation_invariant() -> None:
    population, profile, witnesses = _timeline_account_fixture()
    first = build_timeline_selection_account(population, profile, witnesses)
    reversed_population = replace(population, timelines=tuple(reversed(population.timelines)))
    reversed_witnesses = tuple(
        replace(witness, owners=tuple(reversed(witness.owners)))
        for witness in reversed(witnesses)
    )
    second = build_timeline_selection_account(reversed_population, profile, reversed_witnesses)

    assert first.account_root == second.account_root
    assert [cell.cell_id() for cell in first.cells] == [cell.cell_id() for cell in second.cells]


def test_population_relative_account_rejects_stale_reroot_and_candidate_row() -> None:
    population, profile, witnesses = _timeline_account_fixture()
    account = build_timeline_selection_account(population, profile, witnesses)
    assert account.valid()

    stale_boundary = replace(account, boundary_witnesses=(witnesses[1], witnesses[1]))
    assert not stale_boundary.valid()
    assert not stale_boundary.qualified()

    foreign_population = replace(population, population_root="sha256:foreign-r4-root")
    stale = replace(account, population=foreign_population)
    assert not stale.valid()
    assert not stale.qualified()

    first_cell = account.cells[0]
    forged_row = replace(
        first_cell.candidates[0],
        reason="attacker changed a typed disposition explanation",
    )
    forged_cell = replace(
        first_cell,
        candidates=(forged_row, *first_cell.candidates[1:]),
    )
    forged = replace(
        account,
        cells=(forged_cell, *account.cells[1:]),
    )
    assert not forged.valid()
    assert not forged.qualified()


def test_candidate_record_identity_commits_declared_content_hash() -> None:
    population, profile, witnesses = _timeline_account_fixture()
    account = build_timeline_selection_account(population, profile, witnesses)
    candidate = account.cells[0].candidates[0].candidate

    assert candidate.candidate_id == leaf_hash(
        "lawvm.timeline_selection.candidate.r4.v1",
        candidate.to_identity_dict(),
    )

    forged = replace(candidate, declared_content_hash="sha256:" + "f" * 64)
    forged_row = replace(account.cells[0].candidates[0], candidate=forged)
    forged_cell = replace(
        account.cells[0],
        candidates=(forged_row, *account.cells[0].candidates[1:]),
    )
    forged_account = replace(account, cells=(forged_cell, *account.cells[1:]))
    assert not forged_account.valid()
    assert not forged_account.qualified()


def test_population_relative_account_rederives_cell_disposition_and_blocked_population() -> None:
    population, profile, witnesses = _timeline_account_fixture()
    account = build_timeline_selection_account(population, profile, witnesses)
    first_cell = account.cells[0]
    absent_cell = replace(
        first_cell,
        cell_status=TimelineSelectionCellStatus.ABSENT,
        selected_candidate_id=None,
        selected_state_root=None,
    )
    tampered = replace(account, cells=(absent_cell, *account.cells[1:]))
    assert not tampered.valid()
    assert not tampered.qualified()

    missing_population = replace(
        population,
        timelines=(population.timelines[0],),
    )
    missing_population = replace(
        missing_population,
        population_root=missing_population.recomputed_population_root(),
    )
    blocked = build_timeline_selection_account(
        missing_population,
        profile,
        witnesses,
    )
    assert blocked.status is TimelineSelectionAccountStatus.BLOCKED
    assert blocked.valid()
    assert not blocked.qualified()
    assert any(
        residual.code is TimelineSelectionResidualCode.MISSING_TIMELINE
        for residual in blocked.residuals
    )

    wrong_branch = replace(
        population.timelines[0],
        branch_id="draft",
    )
    wrong_branch_population = replace(
        population,
        timelines=(wrong_branch, population.timelines[1]),
    )
    wrong_branch_population = replace(
        wrong_branch_population,
        population_root=wrong_branch_population.recomputed_population_root(),
    )
    wrong_branch_account = build_timeline_selection_account(
        wrong_branch_population,
        profile,
        witnesses,
    )
    assert wrong_branch_account.status is TimelineSelectionAccountStatus.BLOCKED
    assert wrong_branch_account.valid()
    assert any(
        residual.code is TimelineSelectionResidualCode.TIMELINE_CONTEXT_MISMATCH
        for residual in wrong_branch_account.residuals
    )


def test_population_relative_account_requires_base_nonclaim_findings() -> None:
    population, profile, witnesses = _timeline_account_fixture()
    account = build_timeline_selection_account(population, profile, witnesses)
    without_currentness = replace(
        account,
        findings=tuple(
            finding
            for finding in account.findings
            if finding.code != "source_currentness_not_computed"
        ),
    )
    assert not without_currentness.valid()
    assert not without_currentness.qualified()


def test_population_relative_account_rejects_tampered_base_nonclaim_detail() -> None:
    population, profile, witnesses = _timeline_account_fixture()
    account = build_timeline_selection_account(population, profile, witnesses)
    tampered = replace(
        account,
        findings=tuple(
            replace(
                finding,
                detail="attacker replaced the mandatory nonclaim explanation",
            )
            if finding.code == "source_currentness_not_computed"
            else finding
            for finding in account.findings
        ),
    )

    assert not tampered.valid()
    assert not tampered.qualified()


def test_population_relative_account_blocks_equal_rank_frontier() -> None:
    population, profile, witnesses = _timeline_account_fixture()
    target = population.timelines[0]
    conflicting = replace(
        target,
        timeline=ProvisionTimeline(
            address=target.address,
            versions=(
                *target.timeline.versions,
                ProvisionVersion(
                    effective="2026-01-26",
                    enacted="2026-01-26",
                    content=IRNode(kind=IRNodeKind.SECTION, label="3", text="other"),
                    source=OperationSource(statute_id="other-act"),
                    operation_sequence=2,
                ),
            ),
        ),
    )
    population = replace(population, timelines=(conflicting, population.timelines[1]))
    population = replace(population, population_root=population.recomputed_population_root())
    account = build_timeline_selection_account(population, profile, witnesses)

    assert account.status is TimelineSelectionAccountStatus.BLOCKED
    target_cells = [cell for cell in account.cells if cell.address == target.address]
    assert target_cells
    assert any(cell.status is TimelineSelectionCellStatus.AMBIGUOUS_PRECEDENCE for cell in target_cells)
    assert any(
        residual.code is TimelineSelectionResidualCode.PRECEDENCE_AMBIGUOUS
        for cell in target_cells
        for residual in cell.residuals
    )
