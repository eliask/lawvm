"""Frozen-archive receiver qualification before ordinary CLI admission."""

from collections.abc import Callable
from dataclasses import replace
from json import loads
from typing import NamedTuple
from xml.etree import ElementTree

import pytest

from lawvm import provision_state, provision_state_response
from lawvm.core.ir import IRStatute, LegalAddress
from lawvm.core.timeline_results import VerifiedTimelineCompilation
from lawvm.finland import checked_permanent_section_read as sections
from lawvm.finland import replay_entrypoint
from lawvm.finland import replay_product_assembly as assembly
from lawvm.finland.enactment_genesis.body_fragment_composition import FragmentTemporalClaimKind
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    TEMPORAL_APPLICABILITY_POPULATION,
    AtomDispositionKind,
    CoverageChannel,
    TemporalExpressionKind,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    GenesisBaseSeedLocusCrosswalk,
    GenesisBaseSeedProjectionReceipt,
)
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, _OrdinaryDatedSectionRead
from lawvm.finland.statute import ReplayResult, StatuteContext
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
_WORDING = (
    "2 § Korvausalueet Luonnonhaittakorvausta myönnetään eräiden maaseudun kehittämisen "
    "korvauksien, suorien viljelijätukien ja maa- ja puutarhatalouden kansallisten tukien "
    "korvaus- ja tukialueista ja niiden saaristoksi luettavista osa-alueista annetun "
    "valtioneuvoston asetuksen (1379/2022) liitteessä 1 tarkoitetuilla tukialueilla AB ja C."
)


def _count_checked_attempts(monkeypatch: pytest.MonkeyPatch) -> list[ReplayXmlRequest]:
    attempt = replay_entrypoint._attempt_checked_dated_replay
    calls: list[ReplayXmlRequest] = []

    def observe(*, request: ReplayXmlRequest) -> ReplayResult | None:
        calls.append(request)
        return attempt(request=request)

    monkeypatch.setattr(replay_entrypoint, "_attempt_checked_dated_replay", observe)
    return calls


def _record_refusals(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    refusal = provision_state_response._checked_permanent_section_refusal
    observed: list[str] = []

    def record(**kwargs):
        observed.append(str(kwargs["refusal"]))
        return refusal(**kwargs)

    monkeypatch.setattr(provision_state_response, "_checked_permanent_section_refusal", record)
    return observed


def _observe_receiver_identity(monkeypatch: pytest.MonkeyPatch) -> list[tuple[bool, bool]]:
    """Watch the producer's own custody reach the receiver before it decides anything."""
    replay = replay_entrypoint.replay_xml
    seen: list[tuple[bool, bool]] = []

    def observe(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None) -> ReplayResult:
        result = replay(request=request, sinks=sinks)
        custody = result.products._checked_dated_cut_custody
        intent = request._ordinary_dated_section_read
        assert custody is not None and intent is not None
        seen.append((
            result.products.genesis_base_seed_projection_receipt is custody.original_condition_receipt,
            intent._conditioned_original.cut is custody,
        ))
        return result

    monkeypatch.setattr(replay_entrypoint, "replay_xml", observe)
    return seen


class _SeedBuild(NamedTuple):
    """One producer seed build: the history operand it was handed, its receipt, the planted value."""

    history: VerifiedTimelineCompilation
    receipt: GenesisBaseSeedProjectionReceipt
    planted: object


def _instrument_seed_receipt(
    monkeypatch: pytest.MonkeyPatch,
    defect: Callable[[GenesisBaseSeedProjectionReceipt], object] | None = None,
) -> list[_SeedBuild]:
    """Drive the producer's own seed-receipt seam, so a defect belongs to the producer."""
    produce = assembly._planned_genesis_base_seed_projection_receipt
    builds: list[_SeedBuild] = []

    def build(
        *,
        base: IRStatute,
        ctx: StatuteContext,
        statute_id: str,
        base_date: str,
        crosswalk: GenesisBaseSeedLocusCrosswalk,
        history: VerifiedTimelineCompilation,
    ) -> object:
        receipt = produce(
            base=base,
            ctx=ctx,
            statute_id=statute_id,
            base_date=base_date,
            crosswalk=crosswalk,
            history=history,
        )
        planted = receipt if defect is None else defect(receipt)
        builds.append(_SeedBuild(history=history, receipt=receipt, planted=planted))
        return planted

    monkeypatch.setattr(assembly, "_planned_genesis_base_seed_projection_receipt", build)
    return builds


def _conditioned_account_parts(receipt):
    """The producer's admitted condition account and the condition witness row."""
    crosswalk = receipt._condition_crosswalk
    assert crosswalk is not None
    origin, account = crosswalk._condition_origin, crosswalk._condition_account
    assert origin is not None and account is not None
    witness = origin.source_owned_closure.represented_conditions[-1].evidence_root
    (row,) = [
        candidate for candidate in account.atom_dispositions
        if candidate.relation_id == TEMPORAL_APPLICABILITY_POPULATION and candidate.witness_root == witness
    ]
    return crosswalk, origin, account, row


def _producer_defect(attack: str) -> Callable[[object], object]:
    """The reviewed custody defects, built where the producer builds the receipt."""

    def apply(receipt):
        crosswalk, origin, account, row = _conditioned_account_parts(receipt)
        if attack == "origin":
            # Same roots: only the in-process origin operand is a different object.
            return replace(receipt, _condition_crosswalk=replace(crosswalk, _condition_origin=replace(origin)))
        if attack == "missing":
            account = replace(
                account,
                atom_dispositions=tuple(r for r in account.atom_dispositions if r is not row),
            )
        elif attack == "span":
            account = replace(account, atom_dispositions=tuple(
                replace(r, consumed_span_end=1) if r is row else r for r in account.atom_dispositions
            ))
        elif attack == "revision":
            account = replace(account, coverage_atoms=tuple(
                replace(atom, revision_id="rev:foreign") if atom.atom_id == row.atom_id else atom
                for atom in account.coverage_atoms
            ))
        elif attack == "expiry":
            (temporal, *rest) = account.temporal_occurrences
            expiry = replace(temporal, expression_kind=TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_EXPIRY)
            account = replace(account, temporal_occurrences=(expiry, *rest))
        else:
            raise AssertionError(attack)
        return replace(receipt, _condition_crosswalk=replace(crosswalk, _condition_account=account))

    return apply


def _preset_custody_slot(intent: _OrdinaryDatedSectionRead, value: object) -> None:
    """The test's write seam into the producer's custody slot, ahead of the producer's write.

    The arm covers a slot already holding something the producer never put there, so the
    value reaches the slot without being one its annotation admits.
    """
    object.__setattr__(intent._conditioned_original, "cut", value)


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("include_ir", [False, True])
def test_ordinary_dispatch_routes_the_qualified_wording_to_one_checked_attempt(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], include_ir: bool,
) -> None:
    args = (*_ARGS, "--include-ir") if include_ir else _ARGS
    _poison_provision_state_predecessors(monkeypatch)
    checked = _count_checked_attempts(monkeypatch)
    seeded = _instrument_seed_receipt(monkeypatch)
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
    assert actual["text"] == {"available": True, "rendered": _WORDING}
    assert actual["version"] == {
        "applicability": [], "content_state": "live", "effective": "2023-01-31",
        "enacted": "2023-01-26", "expires": "", "variant_kind": "permanent",
    }
    locator = actual["source_locator"]
    assert (
        locator["document_uri"], locator["artifact_kind"], locator["artifact_digest"],
        locator["byte_span"], locator["char_span"], locator["detail"]["source_xml_eid"],
    ) == (
        "finlex://sd/2023/127/fin/main.xml", "base_statute_xml",
        "7e63b4f72a67c55813208b51cb6af4e232a79d90d6e41188aa5f692957163c39",
        [5155, 5811], [5114, 5762], "sec_2",
    )
    assert actual["materialization_integrity"]["value_disposition"] == "equal_no_substitution"
    assert actual["hashes"]["derived_state_hash"] == "1ed57ecc74d8e314a33f7269fba7e217a57a51890182a8e476c5a4acb1035d93"
    _assert_provision_state_commitment(actual)
    if include_ir:
        _assert_structured_commitment(actual)

    ((request, result),) = attempts
    (attempt_request,) = checked
    assert attempt_request._ordinary_dated_section_read is request._ordinary_dated_section_read
    assert (request.parent_id, request.as_of, request.mode) == (_WORK, _DATE, "legal_pit")
    intent = request._ordinary_dated_section_read
    custody = result.products._checked_dated_cut_custody
    assert intent is not None and custody is not None and custody.ordinary_dated_section_read is intent
    assert intent._conditioned_original.cut is custody
    assert (intent.work_id, intent.instant, intent.address) == (_WORK, _DATE, _SECTION)
    receipt, origin = custody.original_condition_receipt, custody.original_origin
    assert receipt is result.products.genesis_base_seed_projection_receipt and receipt is not None
    assert origin is not None and receipt._condition_crosswalk is not None
    (seed,) = seeded
    subject = result.products.verified_parent_receiving_subject
    assert seed.receipt is receipt
    # The producer joins its receipt to the receiving account: it built that base seed
    # from the very compilation the receiver admitted.
    assert subject is not None and seed.history is subject.compiled
    assert receipt.input_account_root == subject.compiled.input_account.account_root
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
    ("foreign_receipt", "checked_condition_genesis_custody_unavailable"),
    ("detached_receipt", "checked_condition_genesis_custody_unavailable"),
    ("foreign_condition_account", "checked_condition_genesis_custody_unavailable"),
    ("detached_cut", "checked_condition_genesis_custody_unavailable"),
    ("selector", "checked_dated_cut_unavailable"),
    ("winner", "checked_permanent_target_occurrence"),
])
def test_conditioned_original_refuses_reassembled_receipt_or_cut(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], attack: str, reason: str,
) -> None:
    _poison_provision_state_predecessors(monkeypatch)
    observed = _record_refusals(monkeypatch)
    replay = replay_entrypoint.replay_xml

    def crosswire(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None) -> ReplayResult:
        result = replay(request=request, sinks=sinks)
        products = result.products
        custody, receipt = products._checked_dated_cut_custody, products.genesis_base_seed_projection_receipt
        assert custody is not None and receipt is not None and receipt._condition_crosswalk is not None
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
        if attack == "foreign_condition_account":
            intent = request._ordinary_dated_section_read
            assert intent is not None
            donor_request = replace(request, _ordinary_dated_section_read=replace(intent))
            donor = replay(request=donor_request, sinks=sinks).products.genesis_base_seed_projection_receipt
            assert donor is not None and donor._condition_crosswalk is not None
            foreign_account = donor._condition_crosswalk._condition_account
            assert foreign_account is not None and foreign_account is not account and foreign_account == account
            account = foreign_account
        else:
            raise AssertionError(attack)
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
@pytest.mark.parametrize(("attack", "reason"), [
    ("missing", "checked_condition_population_unavailable"),
    ("span", "checked_condition_wording_scope_unavailable"),
    ("revision", "checked_condition_revision_unavailable"),
    ("origin", "checked_condition_origin_custody_unavailable"),
    ("expiry", "checked_condition_population_unavailable"),
])
def test_conditioned_original_withholds_defective_producer_custody(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], attack: str, reason: str,
) -> None:
    """The reviewed defects are in the producer's receipt, not in the return path.

    The receipt and the cut are the producer's own objects, so the identity gate admits
    them and the intended condition guard decides.
    """
    _poison_provision_state_predecessors(monkeypatch)
    seeded = _instrument_seed_receipt(monkeypatch, _producer_defect(attack))
    identity = _observe_receiver_identity(monkeypatch)
    observed = _record_refusals(monkeypatch)
    _run_cli(monkeypatch, *_ARGS, "--include-ir")
    _assert_withheld(capsys)
    assert observed == [reason]
    (seed,) = seeded
    assert seed.planted is not seed.receipt
    assert identity == [(True, True)]


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("write", ["preset", "cleared"])
def test_conditioned_original_refuses_caller_written_custody(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], write: str,
) -> None:
    """No caller-written value in the mutable custody slot authorizes a cut.

    The slot is written once, by the producer, from its own checked assembly: a value
    present before that assignment makes the producer refuse, and clearing it after the
    return fails the receiver's identity check. Neither write is a production path.
    """
    _poison_provision_state_predecessors(monkeypatch)
    observed = _record_refusals(monkeypatch)
    replay = replay_entrypoint.replay_xml

    def crosswire(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None) -> ReplayResult:
        intent = request._ordinary_dated_section_read
        assert intent is not None
        if write == "preset":
            _preset_custody_slot(intent, object())
            return replay(request=request, sinks=sinks)
        result = replay(request=request, sinks=sinks)
        assert intent._conditioned_original.cut is result.products._checked_dated_cut_custody
        intent._conditioned_original.cut = None
        return result

    monkeypatch.setattr(replay_entrypoint, "replay_xml", crosswire)
    _run_cli(monkeypatch, *_ARGS, "--include-ir")
    _assert_withheld(capsys)
    assert observed == ["checked_condition_genesis_custody_unavailable"]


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


@pytest.mark.parametrize(("work", "instant", "path", "covered", "conditioned"), [
    ("2023/127", "2023-02-01", (("section", "2"),), True, True),
    ("2023/127", "2023-01-31", (("section", "2"),), False, False),
    ("2023/127", "2023-02-02", (("section", "2"),), False, False),
    ("2023/127", "2023-02-01", (("section", "2"), ("subsection", "1")), False, False),
    ("2023/127", "2023-02-01", (("chapter", "1"), ("section", "2")), False, False),
    ("2023/127", "2023-02-01", (("section", "3"),), True, False),
    ("2023/127", "2026-01-26", (("section", "1"),), True, False),
    ("2023/127", "2026-01-26", (("section", "2"),), False, False),
    ("2021/186", "2021-04-15", (("section", "1"),), True, False),
    ("2021/186", "2021-04-16", (("section", "1"),), False, False),
])
def test_ordinary_admission_is_the_one_conditioned_selector(
    work: str, instant: str, path: tuple[tuple[str, str], ...], covered: bool, conditioned: bool,
) -> None:
    address = LegalAddress(path=path)
    read = _OrdinaryDatedSectionRead(work_id=work, instant=instant, address=address)
    assert _OrdinaryDatedSectionRead.covers(work, instant, address) is covered
    assert read.requires_conditioned_original_proof is conditioned


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("provision", "instant", "same_wording"), [
    ("section:2", "2023-02-02", True),
    ("section:2/subsection:1", "2023-02-01", False),
])
def test_nearby_date_and_nested_selector_keep_the_compatibility_route(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    provision: str, instant: str, same_wording: bool,
) -> None:
    """Only the one qualified selector leaves the compatibility replay."""
    checked = _count_checked_attempts(monkeypatch)
    compat: list[str] = []
    build_runtime = provision_state._compile_provision_state_runtime

    def observe(*args, **kwargs):
        compat.append("_compile_provision_state_runtime")
        return build_runtime(*args, **kwargs)

    monkeypatch.setattr(provision_state, "_compile_provision_state_runtime", observe)
    _run_cli(monkeypatch, "provision-state", _WORK, "--provision", provision, "--as-of", instant)
    payload = loads(capsys.readouterr().out)
    assert checked == []
    assert compat == ["_compile_provision_state_runtime"]
    assert payload["provision_status"] == "selected"
    if same_wording:
        assert payload["text"] == {"available": True, "rendered": _WORDING}


def _record_route(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[object]]:
    """Observe which route answered, without changing what that route does."""
    observed: dict[str, list[object]] = {"conditioned": [], "compat": []}
    attempt = replay_entrypoint._attempt_checked_dated_replay

    def attempt_checked(*, request: ReplayXmlRequest) -> ReplayResult | None:
        observed["conditioned"].append("_attempt_checked_dated_replay")
        return attempt(request=request)

    receive = sections._require_checked_conditioned_original

    def require_conditioned(*args, **kwargs):
        observed["conditioned"].append("_require_checked_conditioned_original")
        return receive(*args, **kwargs)

    build_runtime = provision_state._compile_provision_state_runtime

    def compile_compatibility(request: ReplayXmlRequest, **kwargs):
        observed["compat"].append((request.parent_id, request.mode, request.as_of))
        return build_runtime(request, **kwargs)

    monkeypatch.setattr(replay_entrypoint, "_attempt_checked_dated_replay", attempt_checked)
    monkeypatch.setattr(sections, "_require_checked_conditioned_original", require_conditioned)
    monkeypatch.setattr(provision_state, "_compile_provision_state_runtime", compile_compatibility)
    return observed


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("statute_id", "spelling"), [
    (" 2023/127 ", "padded"),
    ("2023/ 127", "component-spaced"),
], ids=["padded", "component-spaced"])
@pytest.mark.parametrize("include_ir", [False, True], ids=["text", "ir"])
def test_nonliteral_id_spelling_keeps_the_parent_compatibility_route(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    statute_id: str, spelling: str, include_ir: bool,
) -> None:
    """Only the caller's own year-major id selects the conditioned-original route.

    Both spellings normalize to the same work id, so the work id alone cannot decide
    admission: the parent answers them from its undated compatibility replay on the
    caller's own spelling, and that is the route they keep. The route is observed,
    not inferred from equal output.
    """
    observed = _record_route(monkeypatch)
    ir_flags = ("--include-ir",) if include_ir else ()
    _run_cli(
        monkeypatch, "provision-state", statute_id,
        "--provision", "section:2", "--as-of", _DATE, *ir_flags,
    )
    captured = capsys.readouterr()
    assert observed["conditioned"] == []
    assert observed["compat"] == [(statute_id, "official_consolidation", "")]
    assert captured.err == f"Replaying {statute_id}...\n"
    payload = loads(captured.out)
    assert payload["provision_status"] == "selected"
    assert payload["text"] == {"available": True, "rendered": _WORDING}
    assert payload["source_locator"]["document_uri"] == "finlex://sd/2023/127/fin/main.xml"
    assert ("ir" in payload) is include_ir
