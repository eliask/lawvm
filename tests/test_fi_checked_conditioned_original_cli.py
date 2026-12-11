"""Frozen-archive receiver qualification before ordinary CLI admission."""

from dataclasses import replace
from json import loads
from xml.etree import ElementTree

import pytest

from lawvm import provision_state_response
from lawvm.core.ir import LegalAddress
from lawvm.finland import checked_permanent_section_read as sections
from lawvm.finland import replay_entrypoint
from lawvm.finland.enactment_genesis.body_fragment_composition import FragmentTemporalClaimKind
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    TEMPORAL_APPLICABILITY_POPULATION,
    AtomDispositionKind,
    CoverageChannel,
    TemporalExpressionKind,
)
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, _OrdinaryDatedSectionRead
from lawvm.finland.statute import ReplayResult
from lawvm.substrate.roots import leaf_hash
from tests.test_fi_bound_provision_state_cli import (
    _assert_provision_state_commitment,
    _assert_structured_commitment,
    _poison_provision_state_predecessors,
    _run_cli,
    frozen_finlex as frozen_finlex,
)

_WORK = "2023/127"
_DATE = "2023-02-01"
_SECTION = LegalAddress(path=(("section", "2"),))
_ARGS = ("provision-state", _WORK, "--provision", "section:2", "--as-of", _DATE)


def _exercise_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    covers = _OrdinaryDatedSectionRead.covers
    monkeypatch.setattr(
        _OrdinaryDatedSectionRead, "covers",
        staticmethod(lambda w, t, a: (w, t, a) == (_WORK, _DATE, _SECTION) or covers(w, t, a)),
    )
    _poison_provision_state_predecessors(monkeypatch)


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("include_ir", [False, True])
def test_conditioned_original_matches_compatibility_without_using_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], include_ir: bool,
) -> None:
    args = (*_ARGS, "--include-ir") if include_ir else _ARGS
    _run_cli(monkeypatch, *args)
    expected = loads(capsys.readouterr().out)
    assert expected["hashes"]["derived_state_hash"] == "1ed57ecc74d8e314a33f7269fba7e217a57a51890182a8e476c5a4acb1035d93"

    _exercise_candidate(monkeypatch)
    replay = replay_entrypoint.replay_xml
    attempts: list[tuple[ReplayXmlRequest, ReplayResult]] = []

    def observe(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None) -> ReplayResult:
        result = replay(request=request, sinks=sinks)
        attempts.append((request, result))
        return result

    monkeypatch.setattr(replay_entrypoint, "replay_xml", observe)
    _run_cli(monkeypatch, *args)
    actual = loads(capsys.readouterr().out)
    assert actual["provision_status"] == "selected"
    for key in ("query", "resolved_address", "text", "ir", "version", "selection", "lineage", "hashes", "source_locator"):
        assert actual.get(key) == expected.get(key), key
    _assert_provision_state_commitment(actual)
    if include_ir:
        _assert_structured_commitment(actual)

    ((request, result),) = attempts
    intent = request._ordinary_dated_section_read
    custody = result.products._checked_dated_cut_custody
    assert intent is not None and custody is not None and custody.ordinary_dated_section_read is intent
    assert intent._conditioned_original.cut is custody
    assert (intent.work_id, intent.instant, intent.address) == (_WORK, _DATE, _SECTION)
    receipt, origin = custody.original_condition_receipt, custody.original_origin
    assert receipt is result.products.genesis_base_seed_projection_receipt and receipt is not None
    assert origin is not None and receipt._condition_crosswalk is not None
    account = receipt._condition_crosswalk._condition_account
    assert account is not None
    (capture,) = [row for row in custody.original.reads if row.locator == actual["source_locator"]["document_uri"]]
    assert capture.owned_bytes is not None
    xml = ElementTree.fromstring(capture.owned_bytes)
    closure = origin.source_owned_closure
    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    observations = []
    for condition in closure.represented_conditions:
        assert condition.claim_kind is FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED
        assert condition.calendar_date is None
        (row,) = [r for r in account.atom_dispositions
                  if r.relation_id == TEMPORAL_APPLICABILITY_POPULATION and r.witness_root == condition.evidence_root]
        atom = atoms[row.atom_id]
        assert atom.revision_id == "rev:farchive:2023/127:7e63b4f72a67c558"
        unit = xml
        for index in atom.unit_id.removeprefix("u://").split("/"):
            unit = unit[int(index)]
        text = unit.tail if atom.channel is CoverageChannel.ELEMENT_TAIL else unit.text
        assert text is not None and leaf_hash("fi.fpcp.surface_text", {"text": text}) == atom.text_digest
        if row.disposition is AtomDispositionKind.RELATION_SPAN_ACCOUNTED:
            span = account.span_supersession
            assert span is not None and span.atom_id == atom.atom_id
            start, end = span.start, span.end
        else:
            start, end = row.consumed_span_start, row.consumed_span_end
        observations.append((atom.unit_id, atom.channel, start, end, row.disposition))
    assert observations == [
        ("u://0/3/0/0/2/0/0/0", CoverageChannel.ELEMENT_TAIL, 161, 303, AtomDispositionKind.RELATION_SPAN_ACCOUNTED),
        ("u://0/3/0/1/2/0/0", CoverageChannel.ELEMENT_TEXT, 0, 318, AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM),
        ("u://0/3/0/2/2/0/0", CoverageChannel.ELEMENT_TEXT, 0, 606, AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM),
        ("u://0/3/0/3/2/0/0", CoverageChannel.ELEMENT_TEXT, 0, 671, AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM),
        ("u://0/3/0/7/2/0/0", CoverageChannel.ELEMENT_TEXT, 0, 116, AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM),
    ]


def _assert_withheld(capsys: pytest.CaptureFixture[str]) -> None:
    captured = capsys.readouterr()
    payload = loads(captured.out)
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is payload["selection"] is payload["source_locator"] is payload["ir"] is None
    assert payload["text"] == {"available": False, "rendered": ""}
    assert payload["materialization_integrity"]["value_disposition"] == "withheld"
    assert captured.err == ""
    _assert_provision_state_commitment(payload)


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("attack", "reason"), [
    ("missing", "checked_condition_genesis_custody_unavailable"),
    ("span", "checked_condition_genesis_custody_unavailable"),
    ("revision", "checked_condition_genesis_custody_unavailable"),
    ("foreign_receipt", "checked_condition_genesis_custody_unavailable"),
    ("detached_receipt", "checked_condition_genesis_custody_unavailable"),
    ("foreign_condition_account", "checked_condition_genesis_custody_unavailable"),
    ("detached_cut", "checked_condition_genesis_custody_unavailable"),
    ("missing_producer_custody", "checked_condition_genesis_custody_unavailable"),
    ("origin", "checked_condition_genesis_custody_unavailable"),
    ("selector", "checked_dated_cut_unavailable"),
    ("winner", "checked_permanent_target_occurrence"),
    ("expiry", "checked_condition_genesis_custody_unavailable"),
])
def test_conditioned_original_withholds_unbound_or_material_evidence(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], attack: str, reason: str,
) -> None:
    _exercise_candidate(monkeypatch)
    replay = replay_entrypoint.replay_xml
    refusal = provision_state_response._checked_permanent_section_refusal
    observed: list[str] = []

    def record_refusal(**kwargs):
        observed.append(str(kwargs["refusal"]))
        return refusal(**kwargs)

    monkeypatch.setattr(provision_state_response, "_checked_permanent_section_refusal", record_refusal)

    def crosswire(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None) -> ReplayResult:
        result = replay(request=request, sinks=sinks)
        products = result.products
        custody, receipt = products._checked_dated_cut_custody, products.genesis_base_seed_projection_receipt
        assert custody is not None and receipt is not None and receipt._condition_crosswalk is not None
        if attack == "missing_producer_custody":
            intent = request._ordinary_dated_section_read
            assert intent is not None and intent._conditioned_original.cut is custody
            intent._conditioned_original.cut = None
            return result
        if attack == "selector":
            intent = custody.ordinary_dated_section_read
            assert intent is not None
            custody = replace(custody, ordinary_dated_section_read=replace(intent, address=LegalAddress(path=(("section", "1"),))))
            return replace(result, products=replace(products, _checked_dated_cut_custody=custody))
        if attack == "foreign_receipt":
            intent = request._ordinary_dated_section_read
            assert intent is not None
            donor_request = replace(request, _ordinary_dated_section_read=replace(intent))
            donor = replay(request=donor_request, sinks=sinks).products.genesis_base_seed_projection_receipt
            assert donor is not None and donor is not receipt and donor.receipt_root == receipt.receipt_root
            return replace(result, products=replace(products, genesis_base_seed_projection_receipt=donor))
        if attack == "origin":
            origin = custody.original_origin
            assert origin is not None
            custody = replace(custody, original_origin=replace(origin))
            return replace(result, products=replace(products, _checked_dated_cut_custody=custody))
        if attack == "winner":
            return result
        if attack == "detached_receipt":
            detached = replace(receipt)
            assert detached is not receipt and detached.receipt_root == receipt.receipt_root
            return replace(result, products=replace(
                products, genesis_base_seed_projection_receipt=detached,
                _checked_dated_cut_custody=replace(custody, original_condition_receipt=detached),
            ))
        if attack == "detached_cut":
            detached = replace(custody.outcome)
            assert detached is not custody.outcome and detached.cut is custody.outcome.cut
            return replace(result, products=replace(
                products, selected_legal_state=detached,
                _checked_dated_cut_custody=replace(custody, outcome=detached),
            ))
        crosswalk = receipt._condition_crosswalk
        account = crosswalk._condition_account
        assert account is not None
        condition = custody.original_origin
        assert condition is not None
        witness = condition.source_owned_closure.represented_conditions[-1].evidence_root
        (row,) = [r for r in account.atom_dispositions if r.witness_root == witness]
        if attack == "foreign_condition_account":
            intent = request._ordinary_dated_section_read
            assert intent is not None
            donor_request = replace(request, _ordinary_dated_section_read=replace(intent))
            donor = replay(request=donor_request, sinks=sinks).products.genesis_base_seed_projection_receipt
            assert donor is not None and donor._condition_crosswalk is not None
            foreign_account = donor._condition_crosswalk._condition_account
            assert foreign_account is not None and foreign_account is not account and foreign_account == account
            account = foreign_account
        elif attack == "missing":
            account = replace(account, atom_dispositions=tuple(r for r in account.atom_dispositions if r is not row))
        elif attack == "span":
            account = replace(account, atom_dispositions=tuple(
                replace(r, consumed_span_end=1) if r is row else r for r in account.atom_dispositions
            ))
        elif attack == "expiry":
            # Both custody slots refer to the same account. The added expiry
            # still contradicts the admitted original's temporal facts.
            (temporal, *rest) = account.temporal_occurrences
            expiry = replace(temporal, expression_kind=TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_EXPIRY)
            account = replace(account, temporal_occurrences=(expiry, *rest))
        else:
            account = replace(account, coverage_atoms=tuple(
                replace(atom, revision_id="rev:foreign") if atom.atom_id == row.atom_id else atom
                for atom in account.coverage_atoms
            ))
        receipt = replace(receipt, _condition_crosswalk=replace(crosswalk, _condition_account=account))
        return replace(result, products=replace(
            products, genesis_base_seed_projection_receipt=receipt,
            _checked_dated_cut_custody=replace(custody, original_condition_receipt=receipt),
        ))

    if attack == "winner":
        winner = sections._checked_section_winner

        def offer_sibling(loci, outputs, body):
            section, local = winner(loci, outputs, body)
            other = next(row for row in outputs if row.address == LegalAddress(path=(("section", "1"),)))
            assert other is not local
            return section, other

        monkeypatch.setattr(sections, "_checked_section_winner", offer_sibling)
    monkeypatch.setattr(replay_entrypoint, "replay_xml", crosswire)
    _run_cli(monkeypatch, *_ARGS, "--include-ir")
    _assert_withheld(capsys)
    assert observed == [reason]


@pytest.mark.usefixtures("frozen_finlex")
def test_conditioned_original_scope_cannot_authorize_actual_replacement(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    _poison_provision_state_predecessors(monkeypatch)
    args = ("provision-state", _WORK, "--provision", "section:3", "--as-of", "2026-01-26", "--include-ir")
    _run_cli(monkeypatch, *args)
    ordinary = loads(capsys.readouterr().out)
    assert ordinary["provision_status"] == "selected" and ordinary["version"]["effective"] == "2026-01-26"
    # Offer the genuine checked replacement to the narrower original-wording receiver.
    monkeypatch.setattr(_OrdinaryDatedSectionRead, "requires_conditioned_original_proof", property(lambda _: True))
    _run_cli(monkeypatch, *args)
    _assert_withheld(capsys)
