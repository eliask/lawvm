"""Pinned source4 inline spans and actual occurrence-specific supersession.

These are exact-source qualifications, not general language-coverage claims.
"""

from dataclasses import replace

import pytest

from lawvm.finland.enactment_genesis import body_fragment_composition as body
from lawvm.finland.enactment_genesis import fragment_programme_claims as f
from lawvm.finland.regulated_action_validity import NATIVE_UNIT_ID, RETAINED_REGULATED_ACTION_CONDITION
from tests.test_fi_source_revision_inline_condition import NativeOriginal, _composition_with_source_account, native as native_source_fixture

native = native_source_fixture
V3 = f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3
V4 = f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4
FAMILY = f.RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1


def _check(native: NativeOriginal, account):
    return f.check_fragment_programme_claims(
        native.request, native.composition.observation_genesis, account,
        cut2_account_root=native.composition.cut2.account.account_root,
        ordered_contribution_keys=native.composition.cut2.account.ordered_contribution_keys,
        source_bytes=native.payload,
    )


def _compute(native: NativeOriginal):
    return f.compute_fragment_programme_claims(
        native.request, native.composition.observation_genesis,
        cut2_account_root=native.composition.cut2.account.account_root,
        ordered_contribution_keys=native.composition.cut2.account.ordered_contribution_keys,
        source_bytes=native.payload, profile_id=V4,
    )


def _reseal(account, **changes):
    changed = replace(account, **changes)
    changed = replace(changed, coverage_account_root=f.coverage_account_root_for(
        atom_roots=tuple(a.atom_root for a in changed.coverage_atoms),
        disposition_witness_roots=tuple(r.witness_root for r in changed.atom_dispositions),
    ))
    return replace(changed, account_root=f._recomputed_account_root(changed))


def test_actual_three_channels_are_fully_accounted_without_origin_promotion(native: NativeOriginal):
    account = native.composition.source_construction_account
    assert account is not None and account.profile_id == V4
    assert native.composition.check_violations == () and _check(native, account) == ()
    before = native.source3.account
    assert before.profile_id == V3 and before.named_residuals
    assert before.coverage_atoms == account.coverage_atoms and len(account.coverage_atoms) == 396
    assert len(before.atom_dispositions) == len(account.atom_dispositions) == 792
    assert account.table_extensions == before.table_extensions
    assert account.payment_list_extensions == before.payment_list_extensions
    old = {(r.atom_id, r.relation_id): r for r in before.atom_dispositions}
    changed = tuple(r for r in account.atom_dispositions if r != old[(r.atom_id, r.relation_id)])
    assert len(changed) == 6
    assert all(r.disposition is f.AtomDispositionKind.RELATION_SPAN_ACCOUNTED for r in changed)
    assert not any(r.disposition in f._BLOCKING_ATOM_DISPOSITIONS for r in account.atom_dispositions)
    assert account.named_residuals == () and account.outcome is f.FragmentProgrammeClaimOutcome.PRODUCED
    atoms = {a.atom_id: a for a in account.coverage_atoms}
    actual_revision = native.request.revision_syntax_bindings[0].revision_id
    assert {atoms[r.atom_id].revision_id for r in changed} == {actual_revision}
    assert {(atoms[r.atom_id].channel, atoms[r.atom_id].text_length) for r in changed} == {
        (f.CoverageChannel.ELEMENT_TEXT, 582),
        (f.CoverageChannel.ELEMENT_TEXT, 20),
        (f.CoverageChannel.ELEMENT_TAIL, 332),
    }
    assert len(account.span_disposition_records) == 129
    keys = {(r.atom_id, r.relation_id, r.start, r.end) for r in account.span_disposition_records}
    assert len(keys) == 129
    tail = next(a for a in account.coverage_atoms if a.unit_id == NATIVE_UNIT_ID and a.channel is f.CoverageChannel.ELEMENT_TAIL)
    for relation in (f.TEMPORAL_APPLICABILITY_POPULATION, f.GENESIS_GROUPING_DEPENDENCY_POPULATION):
        spans = sorted((r for r in account.span_disposition_records if r.atom_id == tail.atom_id and r.relation_id == relation), key=lambda r: r.start)
        assert [(r.start, r.end) for r in spans] == [(0, 24), (24, 25), (25, 160), (160, 161), (161, 303), (303, 332)]
        assert not any(r.blocks_relation for r in spans)
        assert spans[-1].terminal is f.SpanDispositionTerminal.LAYOUT_ONLY
    retained = next(r for r in changed if r.atom_id == tail.atom_id and r.relation_id == f.TEMPORAL_APPLICABILITY_POPULATION)
    assert retained.retained_classification == RETAINED_REGULATED_ACTION_CONDITION
    proof = account.span_supersession
    assert proof is not None
    assert (proof.atom_id, proof.relation_id, proof.superseded_residual_id, proof.start, proof.end) == (tail.atom_id, f.TEMPORAL_APPLICABILITY_POPULATION, FAMILY, 161, 303)
    assert native.composition.sentence3_supersession_observation is proof
    assert native.receipt.sentence3_supersession_observation is proof
    closure = native.receipt.source_owned_closure
    assert closure is not None and closure.closed
    assert not closure.claims_effective_state and closure.value_query_withheld
    assert closure.checked_finland_base_origin is None and native.composition.account.checked_finland_base_origin is None
    assert closure.owner_profile_id == V4 and closure.owner_account_root == account.account_root
    assert [(r.section_eid, r.calendar_date) for r in closure.fixed_dates] == [("sec_9", "2023-01-31")]
    assert all(r.calendar_date is None for r in closure.represented_conditions)
    assert native.receipt.checked_programme is not None
    assert native.composition.fpcp is not None
    assert native.composition.fpcp.profile_id == V4
    assert native.composition.fpcp.account.outcome is f.FragmentProgrammeClaimOutcome.PRODUCED


@pytest.mark.parametrize("mutation", ["missing", "foreign_atom", "wrong_relation", "wide", "short", "family", "grammar", "terminal"])
def test_supersession_cannot_be_copied_or_resealed_on_another_obligation(native: NativeOriginal, mutation):
    account = native.composition.source_construction_account
    assert account is not None and account.span_supersession is not None
    proof = account.span_supersession
    if mutation == "missing":
        proof = None
    elif mutation == "foreign_atom":
        proof = replace(proof, atom_id=next(a.atom_id for a in account.coverage_atoms if a.section_eid == "sec_2"))
    elif mutation == "wrong_relation":
        proof = replace(proof, relation_id=f.GENESIS_GROUPING_DEPENDENCY_POPULATION)
    elif mutation == "wide":
        proof = replace(proof, start=0, end=332)
    elif mutation == "short":
        proof = replace(proof, end=302)
    elif mutation == "family":
        proof = replace(proof, superseded_residual_id="foreign_family")
    elif mutation == "grammar":
        proof = replace(proof, grammar_id="foreign_grammar")
    else:
        proof = replace(proof, terminal_id="unverified")
    forged = _reseal(account, span_supersession=proof)
    assert forged.named_residuals == () and forged.outcome is f.FragmentProgrammeClaimOutcome.PRODUCED
    assert f.FpcpCheckViolation.RESIDUAL_DROPPED in _check(native, forged)


@pytest.mark.parametrize("mutation", ["gap", "overlap", "duplicate", "wide", "wrong_atom", "wrong_relation", "wrong_layout", "missing_host", "missing_term"])
def test_every_channel_and_relation_needs_its_complete_own_span_proof(native: NativeOriginal, mutation):
    account = native.composition.source_construction_account
    assert account is not None and account.span_supersession is not None
    records = list(account.span_disposition_records)
    tail_id = account.span_supersession.atom_id
    index = next(i for i, r in enumerate(records) if r.atom_id == tail_id and r.start == 25 and r.relation_id == f.TEMPORAL_APPLICABILITY_POPULATION)
    if mutation == "gap":
        records[index] = replace(records[index], start=26)
    elif mutation == "overlap":
        records[index] = replace(records[index], start=24)
    elif mutation == "duplicate":
        records.insert(index, records[index])
    elif mutation == "wide":
        records[index] = replace(records[index], start=0, end=332)
    elif mutation == "wrong_atom":
        records[index] = replace(records[index], atom_id=next(a.atom_id for a in account.coverage_atoms if a.section_eid == "sec_2"))
    elif mutation == "wrong_relation":
        records[index] = replace(records[index], relation_id=f.GENESIS_GROUPING_DEPENDENCY_POPULATION)
    elif mutation == "wrong_layout":
        index = next(i for i, r in enumerate(records) if r.atom_id == tail_id and r.start == 303)
        records[index] = replace(records[index], terminal=f.SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED, grammar_id="forged_layout")
    else:
        role = "inline_definition_host" if mutation == "missing_host" else "inline_defined_term"
        records = [r for r in records if r.role != role]
    forged = _reseal(account, span_disposition_records=tuple(records))
    assert forged.span_supersession == account.span_supersession
    assert f.FpcpCheckViolation.ATOM_TOTALITY in _check(native, forged)


def test_absent_inline_proof_preserves_source3_frontier_without_granting_closure(native: NativeOriginal, monkeypatch):
    monkeypatch.setattr(f, "_source_revision_inline_overlay", lambda *args: None)
    result = _compute(native)
    assert result.check_violations == ()
    assert result.account.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD
    assert result.account.span_supersession is None
    assert sum(r.disposition in f._BLOCKING_ATOM_DISPOSITIONS for r in result.account.atom_dispositions) == 6
    assert [r.residual_id for r in result.account.named_residuals] == [FAMILY]
    assert result.account.table_extensions == native.source3.account.table_extensions
    closure = body._source_owned_closure_from_account(result.account, profile_read=True)
    assert not closure.closed and closure.named_residuals


def _foreign_obligation(native: NativeOriginal, relation, target="foreign"):
    source = native.dependencies.residual_obligations[0]
    atom = (
        next(a for a in native.source3.account.coverage_atoms if a.section_eid == "sec_2" and a.channel is f.CoverageChannel.ELEMENT_TEXT and a.text_length > 20)
        if target == "foreign" else next(a for a in native.source3.account.coverage_atoms if a.unit_id == NATIVE_UNIT_ID and a.channel is f.CoverageChannel.ELEMENT_TAIL)
    )
    foreign = replace(source, relation_id=relation, locus_section_eid=atom.section_eid, atom_id=atom.atom_id)
    return replace(foreign, residual_root=f.named_residual_root_for(
        residual_id=foreign.residual_id, relation_id=foreign.relation_id,
        locus_section_eid=foreign.locus_section_eid, atom_id=foreign.atom_id,
        disposition_class=foreign.disposition_class,
    ))


def _inject_original_foreign_obligation(native: NativeOriginal, monkeypatch, *, relation, order, target="foreign"):
    """Synthetic earlier syntax-owner uncertainty; not a new legal reading.

    The declared input obligation is captured before the family dedup being
    tested. Default first-profile/cut evidence is deliberately not replaced.
    """
    foreign = _foreign_obligation(native, relation, target)
    real = f._span_table_baseline_and_residuals

    def original_population(*args, **kwargs):
        baseline, obligations = real(*args, **kwargs)
        if args[0] != native.request:
            return baseline, obligations
        obligations = (foreign, *obligations) if order == "before" else (*obligations, foreign)
        rows = tuple(
            f._rewrite_disposition_row(
                row, disposition=f.AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE,
                irrelevance_rule_id=None, residual_id=FAMILY,
                consumed_span_start=None, consumed_span_end=None,
                retained_classification=None,
            ) if row.atom_id == foreign.atom_id and row.relation_id == foreign.relation_id else row
            for row in baseline.atom_dispositions
        )
        # This span constructor is the source4 original input boundary. Its
        # typed unknown row has no favorable family proof to authorize it.
        spans = tuple(r for r in baseline.span_disposition_records if (r.atom_id, r.relation_id) != (foreign.atom_id, foreign.relation_id)) + (
            f._span_record(atom_id=foreign.atom_id, relation_id=foreign.relation_id, start=0, end=next(a.text_length for a in baseline.coverage_atoms if a.atom_id == foreign.atom_id), role="remaining_residual", grammar_id="", terminal=f.SpanDispositionTerminal.REMAINING_RESIDUAL, conclusion="remaining_residual"),
        )
        baseline = f._assemble_fpcp_account(
            args[0], args[1], cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys,
            active_profile=baseline.profile_id, atoms=baseline.coverage_atoms,
            occurrences=list(baseline.temporal_occurrences), dispositions=list(rows),
            residuals=list(obligations), span_records=spans,
            span_supersession=baseline.span_supersession,
        )
        return baseline, obligations

    monkeypatch.setattr(f, "_span_table_baseline_and_residuals", original_population)
    return foreign


@pytest.mark.parametrize("order", ["before", "after"])
@pytest.mark.parametrize("relation,target", [
    (f.TEMPORAL_APPLICABILITY_POPULATION, "foreign"),
    (f.GENESIS_GROUPING_DEPENDENCY_POPULATION, "foreign"),
    (f.GENESIS_GROUPING_DEPENDENCY_POPULATION, "same_tail"),
])
def test_supersession_precedes_family_dedup_and_preserves_other_occurrences(native: NativeOriginal, monkeypatch, order, relation, target):
    foreign = _inject_original_foreign_obligation(native, monkeypatch, relation=relation, order=order, target=target)
    result = _compute(native)
    assert result.check_violations == ()
    account = result.account
    assert account.span_supersession is not None and (account.span_supersession.atom_id, account.span_supersession.relation_id) != (foreign.atom_id, foreign.relation_id)
    assert account.named_residuals == (foreign,)
    row = next(r for r in account.atom_dispositions if r.atom_id == foreign.atom_id and r.relation_id == relation)
    assert row.disposition in f._BLOCKING_ATOM_DISPOSITIONS and row.residual_id == FAMILY
    assert account.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD
    assert not body._source_owned_closure_from_account(account, profile_read=True).closed
    forged = _reseal(account, named_residuals=())
    assert f.FpcpCheckViolation.RESIDUAL_DROPPED in _check(native, forged)


def test_actual_receiver_rejects_copied_positive_when_original_obligation_population_changes(native: NativeOriginal, monkeypatch):
    _inject_original_foreign_obligation(native, monkeypatch, relation=f.GENESIS_GROUPING_DEPENDENCY_POPULATION, order="after")
    # The old favorable account is coherently rooted and closed, but no longer
    # covers the independently captured original syntax-owner obligation.
    assert body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH in body.check_finland_body_fragment_composition(native.request, native.composition, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    monkeypatch.setattr(f, "check_fragment_programme_claims", lambda *args, **kwargs: ())
    assert body.check_finland_body_fragment_composition(native.request, native.composition, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4) == ()


def test_current_receiver_rejects_source3_downgrade_and_checks_without_predecessor(native: NativeOriginal, monkeypatch):
    def unavailable(*args, **kwargs):
        raise AssertionError("predecessor producer reached current receiving boundary")

    monkeypatch.setattr(body, "close_source_owned_programme", unavailable)
    assert body.check_finland_body_fragment_composition(native.request, native.composition, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4) == ()
    old = native.source3.account
    assert _check(native, old) == () and old.named_residuals
    legacy = _composition_with_source_account(native.composition, old)
    assert body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH in body.check_finland_body_fragment_composition(native.request, legacy, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)


def test_successful_ravc_alone_cannot_account_for_other_inline_constructions(native: NativeOriginal, monkeypatch):
    monkeypatch.setattr(f, "_host_predicate_holds", lambda text: False)
    computation = _compute(native)
    assert computation.check_violations == ()
    account = computation.account
    assert account.span_supersession is not None
    assert any(r.role == "regulated_action_condition" and r.terminal is f.SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED for r in account.span_disposition_records)
    assert sum(r.disposition in f._BLOCKING_ATOM_DISPOSITIONS for r in account.atom_dispositions) == 6
    assert account.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD
    assert not body._source_owned_closure_from_account(account, profile_read=True).closed


@pytest.mark.parametrize("field", ["section", "unit", "channel"])
def test_actual_consumer_rejects_resealed_inline_identity_substitution(native: NativeOriginal, monkeypatch, field):
    account = native.composition.source_construction_account
    assert account is not None
    host_id = next(r.atom_id for r in account.span_disposition_records if r.role == "inline_definition_host")
    actual = next(a for a in account.coverage_atoms if a.atom_id == host_id)
    changed = replace(actual, **(
        {"section_eid": "sec_2"} if field == "section"
        else {"unit_id": NATIVE_UNIT_ID} if field == "unit"
        else {"channel": f.CoverageChannel.ELEMENT_TAIL}
    ))
    changed = replace(changed, atom_root=f.coverage_atom_root_for(
        atom_id=changed.atom_id, revision_id=changed.revision_id, unit_id=changed.unit_id,
        channel=changed.channel, section_eid=changed.section_eid,
        text_digest=changed.text_digest, text_length=changed.text_length,
    ))
    forged = _reseal(account, coverage_atoms=tuple(changed if a is actual else a for a in account.coverage_atoms))
    closure = body._source_owned_closure_from_account(forged, profile_read=True)
    computation = _composition_with_source_account(native.composition, forged)
    assert body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH in body.check_finland_body_fragment_composition(native.request, computation, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    monkeypatch.setattr(f, "check_fragment_programme_claims", lambda *args, **kwargs: ())
    assert body.check_finland_body_fragment_composition(native.request, computation, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4) == ()


@pytest.mark.parametrize("mutation", ["omit", "duplicate"])
def test_complete_original_population_is_not_chosen_by_the_inline_candidate(native: NativeOriginal, mutation):
    account = native.composition.source_construction_account
    assert account is not None
    atoms = account.coverage_atoms[1:] if mutation == "omit" else (*account.coverage_atoms, account.coverage_atoms[0])
    forged = _reseal(account, coverage_atoms=atoms)
    assert f.FpcpCheckViolation.HORIZON_MISMATCH in _check(native, forged)


@pytest.mark.parametrize("mutation", ["bytes", "binding"])
def test_direct_supersession_receiver_freshly_rejects_good_looking_evidence_for_another_subject(native: NativeOriginal, monkeypatch, mutation):
    assert native.dependencies.j4 is not None
    binding = f.bind_inline_source_spans(native.dependencies.j4)
    assert binding is not None
    checked = f.rebind_inline_source_condition(binding, native.payload)
    assert checked is not None
    source = native.payload
    if mutation == "bytes":
        source += b"\n"
    else:
        host, term, tail = binding.contribution.spans
        replacement = ("X" if host.text[0] != "X" else "Y") + host.text[1:]
        changed_host = replace(host, text=replacement)
        binding = replace(binding, contribution=replace(binding.contribution, spans=(changed_host, term, tail)))
    # The supplied CheckResult still looks successful and its canonical clause
    # span is unchanged. The standalone receiving helper must check the source.
    assert f._recompute_sentence3_supersession(binding=binding, source_bytes=source, ravc_result=checked) is None
    monkeypatch.setattr(f, "rebind_inline_source_condition", lambda *args: checked)
    assert f._recompute_sentence3_supersession(binding=binding, source_bytes=source, ravc_result=checked) is not None
