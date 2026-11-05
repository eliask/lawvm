"""Exact-source Grid/List custody reaches the actual account receiver.

This qualifies pinned 2023/127, not general parser or jurisdiction coverage.
"""

from dataclasses import replace

import pytest

from lawvm.finland.enactment_genesis import body_fragment_composition as body
from lawvm.finland.enactment_genesis import fragment_programme_claims as f
from lawvm.finland.regulated_action_validity import NATIVE_UNIT_ID
from tests.test_fi_source_revision_inline_condition import NativeOriginal, _composition_with_source_account, native as native_source_fixture


native = native_source_fixture

V2 = f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2
V3 = f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3
V4 = f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4


def _check(native: NativeOriginal, account, *, request=None, completeness_account=None):
    return f.check_fragment_programme_claims(
        native.request if request is None else request,
        native.composition.observation_genesis, account,
        cut2_account_root=native.composition.cut2.account.account_root,
        ordered_contribution_keys=native.composition.cut2.account.ordered_contribution_keys,
        source_bytes=native.payload, completeness_account=completeness_account,
    )


def _baseline(native: NativeOriginal):
    return f._source_revision_rich_baseline(
        native.request, native.composition.observation_genesis, native.dependencies,
        cut2_account_root=native.composition.cut2.account.account_root,
        ordered_contribution_keys=native.composition.cut2.account.ordered_contribution_keys,
    )


def _reseal(account, **changes):
    changed = replace(account, **changes)
    changed = replace(changed, coverage_account_root=f.coverage_account_root_for(
        atom_roots=tuple(a.atom_root for a in changed.coverage_atoms),
        disposition_witness_roots=tuple(r.witness_root for r in changed.atom_dispositions),
    ))
    return replace(changed, account_root=f._recomputed_account_root(changed))


def _grid_extension(extension, candidate):
    roots = f._grid_commitments(candidate)
    receipt = replace(
        extension.checker_receipt, checker_subject_root=roots.checker_subject_root,
        relation_results=tuple(
            replace(result, expected_records_root=f._grid_expected_records_root(decision))
            for result, decision in zip(extension.checker_receipt.relation_results, candidate.decisions, strict=True)
        ),
    )
    return f.seal_grid_evidence_extension(candidate, receipt)


def _list_extension(extension, candidate):
    roots = f._list_commitments(candidate)
    receipt = replace(
        extension.checker_receipt, checker_subject_root=roots.checker_subject_root,
        relation_results=tuple(
            replace(result, expected_records_root=f._list_expected_records_root(decision))
            for result, decision in zip(extension.checker_receipt.relation_results, candidate.decisions, strict=True)
        ),
    )
    return f.seal_payment_list_evidence_extension(candidate, receipt)


def test_explicit_source3_preserves_rich_claims_and_unrelated_population(native: NativeOriginal):
    account = native.source3.account
    assert account is not None and account.profile_id == V3
    baseline = _baseline(native)
    assert baseline.profile_id == V2
    assert len(baseline.coverage_atoms) == len(account.coverage_atoms) == 396
    assert baseline.coverage_atoms == account.coverage_atoms
    assert len(baseline.atom_dispositions) == len(account.atom_dispositions) == 792
    assert sum(r.disposition in f._BLOCKING_ATOM_DISPOSITIONS for r in baseline.atom_dispositions) == 74
    blocking = tuple(r for r in account.atom_dispositions if r.disposition in f._BLOCKING_ATOM_DISPOSITIONS)
    assert len(blocking) == 6
    atoms = {a.atom_id: a for a in account.coverage_atoms}
    assert {atoms[r.atom_id].section_eid for r in blocking} == {"sec_1"}
    assert len(account.table_extensions) == 2
    assert len(account.payment_list_extensions) == 1
    keys = {
        (r.atom_id, r.relation_id)
        for extension in (*account.table_extensions, *account.payment_list_extensions)
        for decision in extension.candidate.decisions for r in decision.records
    }
    assert len(keys) == 68
    old = {(r.atom_id, r.relation_id): r for r in baseline.atom_dispositions}
    assert all(row == old[(row.atom_id, row.relation_id)] for row in account.atom_dispositions if (row.atom_id, row.relation_id) not in keys)
    assert account.named_residuals == baseline.named_residuals
    assert account.temporal_occurrences == baseline.temporal_occurrences
    assert account.span_supersession == baseline.span_supersession is None
    assert len(account.span_disposition_records) == len(baseline.span_disposition_records) == 119
    assert len({(r.atom_id, r.relation_id, r.start, r.end) for r in account.span_disposition_records}) == 119
    revision = native.request.revision_syntax_bindings[0].revision_id
    for extension in (*account.table_extensions, *account.payment_list_extensions):
        assert extension.candidate.subject.revision_id == revision
        assert extension.candidate.subject.baseline_profile_id == f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION
        assert all(b.revision_id == revision for b in extension.candidate.bindings)
    assert _check(native, account) == ()
    closure = body._source_owned_closure_from_account(account, profile_read=True)
    assert closure is not None and not closure.closed
    assert [r.residual_id for r in closure.named_residuals] == ["expiry_strategy_plan_validity_sec_1"]
    assert native.receipt.checked_programme is not None
    assert native.composition.account.checked_finland_base_origin is None


@pytest.mark.parametrize("family", ["grid", "list"])
@pytest.mark.parametrize("mutation", ["revision", "occurrence", "baseline", "bindings", "ledger", "decisions"])
def test_resealed_positive_evidence_is_rechecked_against_actual_source(native: NativeOriginal, family, mutation):
    account = native.source3.account
    assert account is not None
    extension = account.table_extensions[0] if family == "grid" else account.payment_list_extensions[0]
    candidate = extension.candidate
    if mutation in {"revision", "baseline"}:
        subject = replace(candidate.subject, **(
            {"revision_id": "rev:foreign"} if mutation == "revision" else {"baseline_account_root": "a" * 64}
        ))
        candidate = replace(candidate, subject=subject)
    elif mutation == "occurrence":
        if family == "grid":
            candidate = replace(candidate, section_occurrence_id="foreign:section")
        else:
            assert isinstance(candidate, f.ListCandidateV1)
            candidate = replace(candidate, j4_contribution=replace(candidate.j4_contribution, subsection_occurrence_id="foreign:subsection"))
    elif mutation == "bindings":
        bindings = candidate.bindings
        candidate = replace(candidate, bindings=(bindings[1], bindings[0], *bindings[2:]))
    elif mutation == "ledger":
        ledger = candidate.ledger
        candidate = replace(candidate, ledger=(ledger[1], ledger[0], *ledger[2:]))
    else:
        decisions = candidate.decisions
        record = decisions[0].records[0]
        candidate = replace(candidate, decisions=(
            replace(decisions[0], records=(replace(record, conclusion="coherently-forged-positive"), *decisions[0].records[1:])),
            *decisions[1:],
        ))
    forged = _grid_extension(extension, candidate) if family == "grid" else _list_extension(extension, candidate)
    changed = _reseal(account, **(
        {"table_extensions": (forged, *account.table_extensions[1:])}
        if family == "grid" else {"payment_list_extensions": (forged,)}
    ))
    assert _check(native, changed)


def test_missing_proof_is_honest_only_with_baseline_blocking_rows(native: NativeOriginal):
    account = native.source3.account
    assert account is not None
    assert _check(native, _reseal(account, table_extensions=(), payment_list_extensions=()))
    baseline = _baseline(native)
    honest = replace(baseline, profile_id=V3, account_root="")
    honest = replace(honest, account_root=f._recomputed_account_root(honest))
    assert _check(native, honest) == ()
    assert sum(r.disposition in f._BLOCKING_ATOM_DISPOSITIONS for r in honest.atom_dispositions) == 74


@pytest.mark.parametrize("mutation", ["duplicate", "missing", "compartment", "revision", "scope"])
def test_original_source_population_cannot_be_substituted(native: NativeOriginal, mutation):
    from lawvm.finland.exact_source_topology.population import SourceRegionKind

    account = native.source3.account
    assert account is not None
    request = native.request
    if mutation == "revision":
        request = replace(request, revision_syntax_bindings=(replace(request.revision_syntax_bindings[0], revision_id="foreign"),))
    elif mutation == "scope":
        request = replace(request, work_id="2024/716")
    else:
        topology = request.exact_source_topology
        attempt = topology.account.attempts[0]
        occurrence = next(o for o in attempt.occurrences if o.source_eid == "sec_5")
        occurrences = (
            (*attempt.occurrences, occurrence) if mutation == "duplicate"
            else tuple(o for o in attempt.occurrences if o is not occurrence) if mutation == "missing"
            else tuple(replace(o, region=SourceRegionKind.ATTACHMENTS) if o is occurrence else o for o in attempt.occurrences)
        )
        request = replace(request, exact_source_topology=replace(topology, account=replace(topology.account, attempts=(replace(attempt, occurrences=occurrences),))))
    assert _check(native, account, request=request) == (f.FpcpCheckViolation.SUBJECT_MISMATCH,)


def test_supplied_completeness_cannot_replace_actual_source(native: NativeOriginal):
    account = native.source3.account
    assert account is not None and native.dependencies.j4 is not None
    supplied = replace(native.dependencies.j4, account_root="a" * 64)
    assert _check(native, account, completeness_account=supplied) == (f.FpcpCheckViolation.SUBJECT_MISMATCH,)


def test_real_body_receiver_rejects_coherent_rich_forgery_with_no_closure_change(native: NativeOriginal, monkeypatch):
    account = native.composition.source_construction_account
    assert account is not None
    # Row metadata does not affect closure dates/conditions. A closure-only
    # comparison consequently misses this corruption of a claimed table atom.
    actual = next(a for a in account.coverage_atoms if a.atom_id == account.table_extensions[0].candidate.bindings[0].atom_id)
    wrong = replace(actual, section_eid="sec_9")
    wrong = replace(wrong, atom_root=f.coverage_atom_root_for(
        atom_id=wrong.atom_id, revision_id=wrong.revision_id, unit_id=wrong.unit_id,
        channel=wrong.channel, section_eid=wrong.section_eid,
        text_digest=wrong.text_digest, text_length=wrong.text_length,
    ))
    forged = _reseal(account, coverage_atoms=tuple(wrong if a is actual else a for a in account.coverage_atoms))
    closure = body._source_owned_closure_from_account(forged, profile_read=True)
    # Closure roots deliberately follow the forged owner; all other fields agree.
    assert replace(closure, owner_account_root=native.composition.source_owned_closure.owner_account_root) == native.composition.source_owned_closure
    composition = _composition_with_source_account(native.composition, forged)
    monkeypatch.setattr(body, "close_source_owned_programme", lambda *args: closure)
    assert body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH in body.check_finland_body_fragment_composition(native.request, composition, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    monkeypatch.setattr(f, "check_fragment_programme_claims", lambda *args, **kwargs: ())
    assert body.check_finland_body_fragment_composition(native.request, composition, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4) == ()


def test_modern_receiver_has_no_historical_profile_fallback(native: NativeOriginal):
    baseline = _baseline(native)
    assert baseline.profile_id == V2
    closure = body._source_owned_closure_from_account(baseline, profile_read=True)
    forged = _composition_with_source_account(native.composition, baseline)
    assert body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH in body.check_finland_body_fragment_composition(native.request, forged, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)


def test_nested_receiver_cannot_admit_a_positive_current_source_account(native: NativeOriginal):
    token = body._check_depth.set(1)
    try:
        violations = body.check_finland_body_fragment_composition(native.request, native.composition, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    finally:
        body._check_depth.reset(token)
    assert body.FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH in violations
    assert body.FragmentCompositionCheckViolation.CUT4_CHECK_FAILED in violations
    atom = f.source_revision_inline_condition_atom(native.request)
    assert atom is not None
    assert atom.unit_id == NATIVE_UNIT_ID


@pytest.mark.parametrize("revision", ["rev:farchive:2023/127:7e63b4f72a67c558", "rev:owned:2023/127"])
def test_coherent_source_coordinate_transfer_preserves_rich_meanings(native: NativeOriginal, revision):
    from tests.test_fi_enactment_genesis import _closed_bss, _genesis_request

    bss, payload, actual_revision = _closed_bss(payload=native.payload, revision_id=revision)
    request = _genesis_request(bss, payload, actual_revision)
    horizon = request.source_horizon
    composition = body.compute_finland_body_fragment_composition(request, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    assert composition.check_violations == ()
    account = composition.source_construction_account
    assert account is not None and account.profile_id == V4
    assert request.source_horizon is horizon
    assert account.span_supersession is not None
    assert account.span_supersession.atom_id == f"{actual_revision}|{NATIVE_UNIT_ID}|element_tail"
    inline_roles = {"inline_definition_host", "inline_defined_term", "definition_continuation", "plan_membership_antecedent", "regulated_action_condition", "layout_whitespace"}
    inline_records = tuple(row for row in account.span_disposition_records if row.role in inline_roles)
    assert len(inline_records) == 16
    assert all(row.atom_id.startswith(actual_revision + "|") and not row.blocks_relation for row in inline_records)
    native_account = native.source3.account
    assert native_account is not None
    assert len(account.table_extensions) == 2 and len(account.payment_list_extensions) == 1
    for extension, reference in zip(
        (*account.table_extensions, *account.payment_list_extensions),
        (*native_account.table_extensions, *native_account.payment_list_extensions), strict=True,
    ):
        assert extension.candidate.subject.revision_id == actual_revision
        assert all(binding.revision_id == actual_revision for binding in extension.candidate.bindings)
        assert tuple((role.role, role.source_text, role.start, role.end) for role in extension.candidate.meaning.roles) == tuple(
            (role.role, role.source_text, role.start, role.end) for role in reference.candidate.meaning.roles
        )
        assert tuple(
            (decision.relation_id, decision.rule_id, tuple((r.role, r.grammar_id, r.terminal, r.conclusion) for r in decision.records))
            for decision in extension.candidate.decisions
        ) == tuple(
            (decision.relation_id, decision.rule_id, tuple((r.role, r.grammar_id, r.terminal, r.conclusion) for r in decision.records))
            for decision in reference.candidate.decisions
        )
    if revision.startswith("rev:farchive:"):
        # The legacy coordinate already owned these proofs. Its v2 payload and
        # extension/root grammar survive unchanged; only outer profile changes.
        old = f.produce_fragment_programme_claims(
            request, composition.observation_genesis,
            cut2_account_root=composition.cut2.account.account_root,
            ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
            source_bytes=payload, profile_id=V2,
        )
        assert f.check_fragment_programme_claims(
            request, composition.observation_genesis, old,
            cut2_account_root=composition.cut2.account.account_root,
            ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
            source_bytes=payload,
        ) == ()
        assert replace(account, profile_id=V2, account_root=old.account_root) == old
        assert body._source_owned_closure_from_account(account, profile_read=True).closed
        assert composition.sentence3_supersession_observation is account.span_supersession
        dropped = replace(account, table_extensions=(), account_root="")
        dropped = replace(dropped, account_root=f._recomputed_account_root(dropped))
        assert f.check_fragment_programme_claims(
            request, composition.observation_genesis, dropped,
            cut2_account_root=composition.cut2.account.account_root,
            ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
            source_bytes=payload,
        )


def test_current_producer_and_real_receiver_share_bounded_dependency_passes(native: NativeOriginal, monkeypatch):
    from lxml import etree
    from lawvm.finland import original_enactment_source_completeness as completeness

    span_widths = []
    counts = {key: 0 for key in ("j4", "span_population", "coverage_population", "v2_check", "owning_check", "grid_check", "list_check", "body", "source_parse", "j4_source_parse", "owner_source_parse", "inline_slot_check", "inline_rebind")}

    def count(module, name, key, predicate=None):
        real = getattr(module, name)

        def measured(*args, **kwargs):
            if predicate is None or predicate(args, kwargs):
                counts[key] += 1
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, measured)

    inside_j4 = False
    real_j4 = completeness.compute_original_enactment_source_completeness

    def measured_j4(*args, **kwargs):
        nonlocal inside_j4
        counts["j4"] += 1
        previous = inside_j4
        inside_j4 = True
        try:
            return real_j4(*args, **kwargs)
        finally:
            inside_j4 = previous

    monkeypatch.setattr(completeness, "compute_original_enactment_source_completeness", measured_j4)
    count(f, "_span_table_baseline_and_residuals", "span_population")
    count(f, "reconstruct_coverage_atoms", "coverage_population", lambda args, kwargs: args[0] is native.request)
    count(f, "_check_source_construction_account", "v2_check")
    count(f, "check_fragment_programme_claims", "owning_check", lambda args, kwargs: args[2].profile_id == V4)
    count(f, "_check_grid_candidate", "grid_check")
    count(f, "_check_list_candidate", "list_check")
    count(f, "_source_revision_inline_atom_ids", "inline_slot_check")
    count(f, "rebind_inline_source_condition", "inline_rebind")
    real_span = f._apply_span_disposition_v1

    def measured_span(*args, **kwargs):
        if args[0] is native.request:
            span_widths.append(len(args[1]))
        return real_span(*args, **kwargs)

    monkeypatch.setattr(f, "_apply_span_disposition_v1", measured_span)
    real_body = body._compute_finland_body_fragment_composition

    def nested_body(*args, **kwargs):
        counts["body"] += 1
        result = real_body(*args, **kwargs)
        assert result.source_construction_account is None
        assert result.source_owned_closure == body._withheld_source_owned_closure()
        return result

    monkeypatch.setattr(body, "_compute_finland_body_fragment_composition", nested_body)
    real_parse = etree.fromstring

    def measured_parse(*args, **kwargs):
        if args[0] == native.payload:
            counts["source_parse"] += 1
            counts["j4_source_parse" if inside_j4 else "owner_source_parse"] += 1
        return real_parse(*args, **kwargs)

    monkeypatch.setattr(etree, "fromstring", measured_parse)
    computation = f.compute_fragment_programme_claims(
        native.request, native.composition.observation_genesis,
        cut2_account_root=native.composition.cut2.account.account_root,
        ordered_contribution_keys=native.composition.cut2.account.ordered_contribution_keys,
        profile_id=V4, source_bytes=native.payload,
    )
    assert computation.check_violations == ()
    assert computation.account == native.composition.source_construction_account
    closure, rejected = body._receive_source_owned_programme(
        native.request, native.composition.observation_genesis,
        native.composition.cut2, computation.account,
    )
    assert not rejected and closure == native.composition.source_owned_closure
    print("source4 producer+receiver counts:", counts, "span widths:", span_widths)
    assert counts["owning_check"] == 2  # computation and real receiving boundary
    assert counts["j4"] == counts["span_population"] == counts["v2_check"] == 3
    assert counts["body"] == 6  # two existing WITHHELD compositions inside each canonical J4
    assert counts["grid_check"] == 6 and counts["list_check"] == 3
    assert counts["inline_slot_check"] == counts["inline_rebind"] == 3
    assert span_widths == [396, 3] * 3  # original population, then only its declared inline family
    assert counts["coverage_population"] == 6  # one span and one exact-clause atom admission per boundary
    assert counts["source_parse"] == counts["j4_source_parse"] + counts["owner_source_parse"]
    assert 0 < counts["owner_source_parse"] <= 30  # one fresh inline rebind per admission; qualified supersession projection does not repeat it
    assert 0 < counts["j4_source_parse"] <= 180  # unchanged J4 dependency work, counted separately
