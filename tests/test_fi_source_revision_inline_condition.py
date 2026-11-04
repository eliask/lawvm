"""The exact RAVC clause reaches the owned-source FPCP consumer."""

from dataclasses import dataclass, replace

import pytest

from lawvm.finland.corpus import get_corpus
from lawvm.finland.enactment_genesis import body_fragment_composition as body
from lawvm.finland.enactment_genesis import fragment_programme_claims as f
from lawvm.finland.enactment_genesis.account import FinlandEnactmentGenesisComputation
from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest
from lawvm.finland.enactment_genesis.request import revision_syntax_binding_root_for
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSyntaxUnit, admission_root_for, syntax_root_for,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    WholeWorkOriginalConsumption,
    compose_owned_whole_work_original,
)
from lawvm.finland.original_enactment_source_completeness import (
    fi_original_enactment_source_w3a_primary_v0,
    original_enactment_universe,
)
from lawvm.finland.original_enactment_source_completeness.pins import ORIGINAL_ENACTMENT_REVISION_ID
from lawvm.finland.original_enactment_source_completeness.account import OriginalEnactmentSourceCompletenessAccount
from lawvm.finland.regulated_action_validity import NATIVE_UNIT_ID, RETAINED_REGULATED_ACTION_CONDITION


@dataclass(frozen=True)
class NativeOriginal:
    request: FinlandEnactmentGenesisRequest
    composition: body.FinlandBaseBodyFragmentComputation
    receipt: WholeWorkOriginalConsumption
    payload: bytes
    citation: f.FragmentProgrammeClaimAccount
    dependencies: f._GridDependenciesV1
    source3: f.FragmentProgrammeClaimComputation


@pytest.fixture(scope="module")
def native() -> NativeOriginal:
    payload = get_corpus().read_source("2023/127")
    assert payload is not None, "native qualification requires archive 2023/127"
    captures: list[body.FinlandBaseBodyFragmentComputation] = []
    citations: list[f.FragmentProgrammeClaimAccount] = []
    real = body.compute_finland_body_fragment_composition
    real_citation = f._produce_preliminary_citation_account
    real_dependencies = f._source_revision_rich_dependencies
    dependencies: list[f._GridDependenciesV1] = []

    def capture_dependencies(request, *args, **kwargs):
        result = real_dependencies(request, *args, **kwargs)
        if request.revision_syntax_bindings[0].revision_id == ORIGINAL_ENACTMENT_REVISION_ID:
            dependencies.append(result)
        return result

    def capture_citation(
        request: FinlandEnactmentGenesisRequest,
        genesis: FinlandEnactmentGenesisComputation,
        *,
        cut2_account_root: str,
        ordered_contribution_keys: tuple[str, ...],
        completeness_account: OriginalEnactmentSourceCompletenessAccount | None,
        source_bytes: bytes | None,
        dependencies: f._GridDependenciesV1 | None = None,
    ) -> f.FragmentProgrammeClaimAccount:
        result = real_citation(
            request, genesis, cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account, source_bytes=source_bytes,
            dependencies=dependencies,
        )
        if request.revision_syntax_bindings[0].revision_id == ORIGINAL_ENACTMENT_REVISION_ID:
            citations.append(result)
        return result

    def capture(
        request: FinlandEnactmentGenesisRequest,
        *,
        observation_genesis: FinlandEnactmentGenesisComputation | None = None,
        checked_account_profile_id: str | None = None,
    ) -> body.FinlandBaseBodyFragmentComputation:
        result = real(
            request, observation_genesis=observation_genesis,
            checked_account_profile_id=(
                f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4
                if checked_account_profile_id is None else checked_account_profile_id
            ),
        )
        captures.append(result)
        return result

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(body, "compute_finland_body_fragment_composition", capture)
        patch.setattr(f, "_produce_preliminary_citation_account", capture_citation)
        patch.setattr(f, "_source_revision_rich_dependencies", capture_dependencies)
        receipt = compose_owned_whole_work_original(
            work_id="2023/127", payload=payload,
            source_universe=original_enactment_universe(fi_original_enactment_source_w3a_primary_v0()),
        )
    assert len(captures) == 1
    composition = captures[0]
    assert citations
    assert all(citation == citations[0] for citation in citations)
    assert dependencies
    source3 = f.compute_fragment_programme_claims(
        composition.request, composition.observation_genesis,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
        profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3,
        source_bytes=payload,
    )
    assert source3.check_violations == ()
    return NativeOriginal(composition.request, composition, receipt, payload, citations[0], dependencies[0], source3)



def _composition_with_source_account(composition, account):
    """Coherently forge the sole retained account and its citation envelope."""
    from lawvm.finland.enactment_genesis import fragment_programme_checked_reference as reference

    assert composition.fpcp is not None
    if account.profile_id == f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4:
        # Reseal the whole dependent empty-population and cut/root envelope;
        # rejection must not merely notice that these copied hashes are stale.
        coverages = tuple(replace(cert, coverage_account_root=account.coverage_account_root, coverage_root=f.empty_claim_coverage_root_for(relation_id=cert.relation_id, empty_na_proposition_id=cert.empty_na_proposition_id, coverage_account_root=account.coverage_account_root, relevant_claim_count=cert.relevant_claim_count, blocking_unknown_count=cert.blocking_unknown_count)) for cert in account.empty_coverages)
        grouping = account.grouping
        if grouping.empty_coverage is not None:
            cert = next(cert for cert in coverages if cert.relation_id == grouping.empty_coverage.relation_id)
            grouping = replace(grouping, empty_coverage=cert, grouping_evidence_root=cert.coverage_root)
        account = replace(account, empty_coverages=coverages, grouping=grouping)
        account = replace(account, account_root=f._recomputed_account_root(account))
    changed = replace(composition, fpcp=replace(composition.fpcp, profile_id=account.profile_id, account=account, check_violations=()))
    if account.profile_id == f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4 and account.outcome is f.FragmentProgrammeClaimOutcome.PRODUCED:
        cut4 = body._seal_cut4_from_account(composition.request, composition.observation_genesis, composition.cut2, composition.cut3, ready_account=account)
        root = body.body_fragment_composition_root_for(request_root=composition.request.request_root, account_root=composition.account.account_root, outcome=composition.outcome, cut2_elaboration_root=composition.cut2.elaboration_root, cut3_construction_root=composition.cut3.construction_root, cut4_closure_root=cut4.closure_root, cut2_check_result_root=composition.cut2.check_result_root, cut3_check_result_root=composition.cut3.check_result_root, cut4_check_result_root=cut4.check_result_root)
        claim = body.body_fragment_composition_claim_root_for(request_root=composition.request.request_root, outcome=composition.outcome, account_root=composition.account.account_root, composition_root=root, check_result_root=composition.check_result_root)
        changed = replace(changed, cut4=cut4, composition_root=root, claim_root=claim)
    if changed.whole_work_original.checked_programme is not None:
        citation = reference._reference_from_subject(reference._citation_subject_from_received_composition(changed.request, changed.observation_genesis, changed, blockers=()))
        changed = replace(changed, whole_work_original=replace(changed.whole_work_original, checked_programme=citation))
    return changed

def test_explicit_source3_retains_clause_classification_and_its_frontier(native: NativeOriginal) -> None:
    account = native.source3.account
    assert account is not None
    assert account.profile_id == f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3
    atom = f.source_revision_inline_condition_atom(native.request)
    assert atom is not None
    assert atom.atom_id == (
        f"{ORIGINAL_ENACTMENT_REVISION_ID}|{NATIVE_UNIT_ID}|element_tail"
    )
    rows = tuple(row for row in account.atom_dispositions if row.retained_classification == RETAINED_REGULATED_ACTION_CONDITION)
    assert len(rows) == 1
    assert rows[0].relation_id == f.TEMPORAL_APPLICABILITY_POPULATION
    assert rows[0].disposition is f.AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE
    assert rows[0].residual_id == "expiry_strategy_plan_validity_sec_1"
    closure = body._source_owned_closure_from_account(account, profile_read=True)
    assert closure is not None
    represented = tuple(fact for fact in closure.represented_conditions if fact.retained_classification == RETAINED_REGULATED_ACTION_CONDITION)
    assert len(represented) == 1
    assert represented[0].section_eid == "sec_1"
    assert represented[0].calendar_date is None
    assert not closure.closed
    assert [row.residual_id for row in closure.named_residuals] == ["expiry_strategy_plan_validity_sec_1"]
    assert native.receipt.checked_programme is not None
    assert native.composition.account.checked_finland_base_origin is None


def test_revision_successor_preserves_legacy_account_and_all_blocking_facts(
    native: NativeOriginal, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Reuse the citation produced on the exact production subject. Re-running
    # its entire source-completeness chain would add no evidence to this join.
    monkeypatch.setattr(f, "_produce_preliminary_citation_account", lambda *args, **kwargs: native.citation)
    old = f.produce_fragment_programme_claims(
        native.request, native.composition.observation_genesis,
        cut2_account_root=native.composition.cut2.account.account_root,
        ordered_contribution_keys=native.composition.cut2.account.ordered_contribution_keys,
        profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION,
        source_bytes=native.payload,
    )
    new = f.produce_fragment_programme_claims(
        native.request, native.composition.observation_genesis,
        cut2_account_root=native.composition.cut2.account.account_root,
        ordered_contribution_keys=native.composition.cut2.account.ordered_contribution_keys,
        profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2,
        source_bytes=native.payload,
    )
    differences = tuple((before, after) for before, after in zip(old.atom_dispositions, new.atom_dispositions, strict=True) if before != after)
    assert len(differences) == 1
    before, after = differences[0]
    assert before.retained_classification is None
    assert after.retained_classification == RETAINED_REGULATED_ACTION_CONDITION
    assert replace(after, retained_classification=None) == before
    assert replace(new, profile_id=old.profile_id, account_root=old.account_root, atom_dispositions=old.atom_dispositions) == old
    assert f._recomputed_account_root(old) == old.account_root
    assert f._recomputed_account_root(new) == new.account_root
    assert old.account_root != new.account_root
    assert f.check_fragment_programme_claims(
        native.request, native.composition.observation_genesis, old,
        cut2_account_root=native.composition.cut2.account.account_root,
        ordered_contribution_keys=native.composition.cut2.account.ordered_contribution_keys,
        source_bytes=native.payload,
    ) == ()


def test_v2_does_not_inherit_an_unbound_predecessor_classification(
    native: NativeOriginal, monkeypatch: pytest.MonkeyPatch,
) -> None:
    citation = native.citation
    atoms = {atom.atom_id: atom for atom in citation.coverage_atoms}
    citation = replace(citation, atom_dispositions=tuple(
        replace(row, retained_classification=RETAINED_REGULATED_ACTION_CONDITION)
        if atoms[row.atom_id].unit_id == NATIVE_UNIT_ID
        and atoms[row.atom_id].channel is f.CoverageChannel.ELEMENT_TAIL
        and row.relation_id == f.TEMPORAL_APPLICABILITY_POPULATION
        else row for row in citation.atom_dispositions
    ))
    monkeypatch.setattr(f, "_produce_preliminary_citation_account", lambda *args, **kwargs: citation)
    monkeypatch.setattr(f, "source_revision_inline_condition_atom", lambda request: None)
    candidate = f.produce_fragment_programme_claims(
        native.request, native.composition.observation_genesis,
        cut2_account_root=native.composition.cut2.account.account_root,
        ordered_contribution_keys=native.composition.cut2.account.ordered_contribution_keys,
        profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2,
        source_bytes=native.payload,
    )
    assert f.check_fragment_programme_claims(
        native.request, native.composition.observation_genesis, candidate,
        cut2_account_root=native.composition.cut2.account.account_root,
        ordered_contribution_keys=native.composition.cut2.account.ordered_contribution_keys,
        source_bytes=native.payload,
    ) == (f.FpcpCheckViolation.ACCOUNT_ROOT,)


@pytest.mark.parametrize("mutation", ["work", "revision", "bytes", "duplicate", "compartment"])
def test_checked_clause_is_bound_to_actual_source_occurrence(native: NativeOriginal, mutation: str) -> None:
    request = native.request
    topology = request.exact_source_topology
    if mutation == "work":
        request = replace(request, work_id="2024/716")
    elif mutation == "revision":
        request = replace(request, revision_syntax_bindings=(replace(request.revision_syntax_bindings[0], revision_id="rev:foreign"),))
    elif mutation == "bytes":
        owned = topology.request.owned_byte_rows[0]
        topology = replace(topology, request=replace(topology.request, owned_byte_rows=(replace(owned, owned_bytes=owned.owned_bytes + b"\n"),)))
        request = replace(request, exact_source_topology=topology)
    else:
        from lawvm.finland.exact_source_topology.population import SourceRegionKind

        attempt = topology.account.attempts[0]
        occurrence = next(row for row in attempt.occurrences if row.syntax_unit_id == NATIVE_UNIT_ID)
        occurrences = (
            attempt.occurrences + (occurrence,) if mutation == "duplicate"
            else tuple(replace(row, region=SourceRegionKind.ATTACHMENTS) if row is occurrence else row for row in attempt.occurrences)
        )
        topology = replace(topology, account=replace(topology.account, attempts=(replace(attempt, occurrences=occurrences),)))
        request = replace(request, exact_source_topology=topology)
    assert f.source_revision_inline_condition_atom(request) is None


def test_clause_checker_never_recomputes_completeness_or_composition(
    native: NativeOriginal, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland import original_enactment_source_completeness as completeness

    def forbidden(*args, **kwargs):
        raise AssertionError("inline correspondence re-entered source construction")

    monkeypatch.setattr(completeness, "compute_original_enactment_source_completeness", forbidden)
    monkeypatch.setattr(body, "compute_finland_body_fragment_composition", forbidden)
    monkeypatch.setattr(body, "_compute_finland_body_fragment_composition", forbidden)
    assert f.source_revision_inline_condition_atom(native.request) is not None


def _replace_inline_unit(unit: FinlandFrozenSyntaxUnit, replacement: FinlandFrozenSyntaxUnit) -> FinlandFrozenSyntaxUnit:
    if unit.unit_id == NATIVE_UNIT_ID:
        return replacement
    return replace(unit, children=tuple(_replace_inline_unit(child, replacement) for child in unit.children))


@pytest.mark.parametrize("tail_kind", ["partial", "wide"])
def test_resealed_frozen_channel_cannot_replace_the_bound_source(native: NativeOriginal, tail_kind: str) -> None:
    binding = native.request.revision_syntax_bindings[0]
    syntax = binding.syntax
    assert syntax is not None and syntax.document_element is not None
    unit = f.index_syntax_units(syntax)[NATIVE_UNIT_ID]
    assert unit.tail is not None
    changed_unit = replace(unit, tail=unit.tail[161:303] if tail_kind == "partial" else unit.tail + " ")
    changed_syntax = replace(syntax, document_element=_replace_inline_unit(syntax.document_element, changed_unit))
    changed_syntax = replace(changed_syntax, syntax_root=syntax_root_for(
        owned_bytes_digest=changed_syntax.owned_bytes_digest,
        parser_freeze_policy_id=changed_syntax.parser_freeze_policy_id,
        document_element=changed_syntax.document_element,
        leading_units=changed_syntax.leading_units, trailing_units=changed_syntax.trailing_units,
        doctype_string=changed_syntax.doctype_string, unit_count=changed_syntax.unit_count,
    ))
    admission = replace(binding.admission, syntax=changed_syntax)
    admission = replace(admission, admission_root=admission_root_for(
        kind=admission.kind, owned_bytes_digest=admission.owned_bytes_digest,
        parser_freeze_policy_id=admission.parser_freeze_policy_id,
        syntax_root=changed_syntax.syntax_root, doctype_witness=admission.doctype_witness,
        diagnostic=admission.diagnostic,
    ))
    forged = replace(binding, syntax=changed_syntax, admission=admission)
    forged = replace(forged, binding_root=revision_syntax_binding_root_for(
        revision_id=forged.revision_id, owned_bytes_digest=forged.owned_bytes_digest,
        parser_freeze_policy_id=forged.parser_freeze_policy_id,
        admission_root=admission.admission_root, syntax_root=changed_syntax.syntax_root,
    ))
    assert forged.binding_root != binding.binding_root
    request = replace(native.request, revision_syntax_bindings=(forged,))
    assert f.source_revision_inline_condition_atom(request) is None


@pytest.mark.parametrize("bounds", [(0, 332), (161, 302)])
def test_checked_status_with_wrong_clause_span_is_not_a_correspondence(
    native: NativeOriginal, monkeypatch: pytest.MonkeyPatch, bounds: tuple[int, int],
) -> None:
    from lawvm.finland import regulated_action_validity as ravc

    binding = native.request.revision_syntax_bindings[0]
    assert binding.syntax is not None
    text = f.index_syntax_units(binding.syntax)[NATIVE_UNIT_ID].tail
    assert text is not None
    checked = ravc.check_regulated_action_validity_condition(
        tail_text=text, revision_id=ravc.NATIVE_REVISION_ID,
        atom_id=ravc.NATIVE_ATOM_ID, channel=ravc.NATIVE_CHANNEL,
        source_sha256=ravc.NATIVE_SOURCE_SHA256, source_bytes=native.payload,
    )
    assert checked.provenance is not None
    span = replace(checked.provenance.consumed_spans[0], start=bounds[0], end=bounds[1], text=text[bounds[0]:bounds[1]])
    forged = replace(checked, provenance=replace(checked.provenance, consumed_spans=(span,)))
    monkeypatch.setattr(ravc, "check_regulated_action_validity_condition", lambda **kwargs: forged)
    assert f.source_revision_inline_condition_atom(native.request) is None


@pytest.mark.parametrize("profile", ["current", "downgraded"])
def test_real_composition_receiver_rejects_coherent_foreign_atom_classification(
    native: NativeOriginal, monkeypatch: pytest.MonkeyPatch, profile: str,
) -> None:
    account = native.composition.source_construction_account
    assert account is not None
    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    foreign = next(
        row for row in account.atom_dispositions
        if row.relation_id == f.TEMPORAL_APPLICABILITY_POPULATION
        and row.retained_classification is None
        and atoms[row.atom_id].section_eid == "sec_1"
        and atoms[row.atom_id].channel is f.CoverageChannel.ELEMENT_TEXT
    )
    rows = tuple(
        replace(row, retained_classification=RETAINED_REGULATED_ACTION_CONDITION)
        if row is foreign else replace(row, retained_classification=None)
        if row.retained_classification == RETAINED_REGULATED_ACTION_CONDITION else row
        for row in account.atom_dispositions
    )
    forged_account = replace(account, atom_dispositions=rows)
    if profile == "downgraded":
        forged_account = replace(forged_account, profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION)
    forged_account = replace(forged_account, account_root=f._recomputed_account_root(forged_account))
    forged_closure = body._source_owned_closure_from_account(forged_account, profile_read=True)
    forged = _composition_with_source_account(native.composition, forged_account)
    # Seed a corrupted projection producer, including its coherent account and
    # roots. The actual receiving checker must independently read source.
    monkeypatch.setattr(body, "close_source_owned_programme", lambda *args: forged_closure)
    violations = body.check_finland_body_fragment_composition(native.request, forged, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    assert body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH in violations
    if profile == "current":
        # The full owning checker, not a producer/closure comparison, is live.
        monkeypatch.setattr(f, "check_fragment_programme_claims", lambda *args, **kwargs: ())
        assert body.check_finland_body_fragment_composition(native.request, forged, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4) == ()


def test_coherently_rekeyed_source_keeps_its_actual_revision_spelling(native: NativeOriginal) -> None:
    from tests.test_fi_enactment_genesis import _closed_bss, _genesis_request

    # This is a source-coordinate qualification, not source selection. The
    # separately declared source roles/horizon are not changed by the checker.
    bss, payload, revision = _closed_bss(payload=native.payload, revision_id="rev:owned:2023/127")
    request = _genesis_request(bss, payload, revision)
    horizon = request.source_horizon
    atom = f.source_revision_inline_condition_atom(request)
    assert atom is not None
    assert atom.revision_id == revision
    assert atom.atom_id == f"{revision}|{NATIVE_UNIT_ID}|element_tail"
    assert request.source_horizon is horizon


def test_real_receiver_rejects_resealed_foreign_atom_metadata(
    native: NativeOriginal, monkeypatch: pytest.MonkeyPatch,
) -> None:
    account = native.composition.source_construction_account
    assert account is not None
    actual = next(atom for atom in account.coverage_atoms if atom.unit_id == NATIVE_UNIT_ID and atom.channel is f.CoverageChannel.ELEMENT_TAIL)
    wrong = replace(actual, section_eid="sec_2")
    wrong = replace(wrong, atom_root=f.coverage_atom_root_for(
        atom_id=wrong.atom_id, revision_id=wrong.revision_id, unit_id=wrong.unit_id,
        channel=wrong.channel, section_eid=wrong.section_eid,
        text_digest=wrong.text_digest, text_length=wrong.text_length,
    ))
    forged_account = replace(account, coverage_atoms=tuple(wrong if atom is actual else atom for atom in account.coverage_atoms))
    forged_account = replace(forged_account, coverage_account_root=f.coverage_account_root_for(
        atom_roots=tuple(atom.atom_root for atom in forged_account.coverage_atoms),
        disposition_witness_roots=tuple(row.witness_root for row in forged_account.atom_dispositions),
    ))
    forged_account = replace(forged_account, account_root=f._recomputed_account_root(forged_account))
    closure = body._source_owned_closure_from_account(forged_account, profile_read=True)
    assert any(fact.section_eid == "sec_2" and fact.retained_classification == RETAINED_REGULATED_ACTION_CONDITION for fact in closure.represented_conditions)
    forged = _composition_with_source_account(native.composition, forged_account)
    monkeypatch.setattr(body, "close_source_owned_programme", lambda *args: closure)
    assert body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH in body.check_finland_body_fragment_composition(native.request, forged, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
