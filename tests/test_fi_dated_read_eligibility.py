"""The Finnish local dated reader's eligibility and receiving boundaries.

The local dated reader may start a whole-work replay only when admitted, and
may serve text only from that attempt's checked cut. These tests drive both
boundaries through the local service, with the reviewed work and the incumbent
seam values as controls.

The corpus-backed tests need the canonical read-only archive. When the archive
or a named work is absent they skip; a skip is not corpus qualification.
"""

import hashlib
import json
from collections.abc import Mapping
from contextlib import closing
from copy import copy
from dataclasses import replace

import pytest

from lawvm.api.domain import StateQuery, StateResult, to_jsonable
from lawvm.api.service import LocalService, LocalServiceConfig, WorkNotFoundError
from lawvm.core.address_closed_legal_state import (
    AddressClosedClosureProduced,
    AddressClosedForestInput,
    AttachmentCompleteness,
    LegalTitleText,
    close_address_closed_legal_state,
)
from lawvm.core.selected_legal_state_cut import (
    BaseOriginUnavailable,
    CheckedBaseLegalState,
    MaterializationCompleted,
    selected_legal_state_cut,
    selected_legal_state_request_root,
)
from lawvm.corpus_store import CorpusArchiveMissingError, get_corpus_store
from lawvm.finland import dated_read_eligibility, replay_entrypoint
from lawvm.finland.dated_read_eligibility import (
    ELIGIBLE_RULE_ID,
    ORIGINAL_SCOPE_WITHHELD_RULE_ID,
    SOURCE_UNAVAILABLE_RULE_ID,
    CheckedDatedReadEligibility,
    CheckedDatedReadEligibilityDecision,
    checked_dated_read_eligibility,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    WholeWorkOriginalConsumptionStatus,
    WholeWorkOriginalWithholdReason,
)
from lawvm.finland.replay_entrypoint import supports_checked_dated_whole_work
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.finland.statute import ReplayResult
from lawvm.provision_state import resolve_provision_state


@pytest.fixture
def replay_starts(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Record every dated whole-work attempt the reader starts."""
    starts: list[object] = []
    original = replay_entrypoint._attempt_checked_dated_replay

    def counted(*, request: ReplayXmlRequest) -> object:
        starts.append(request)
        return original(request=request)

    monkeypatch.setattr(replay_entrypoint, "_attempt_checked_dated_replay", counted)
    return starts


def _corpus_has(work_id: str) -> bool:
    try:
        with closing(get_corpus_store(readonly=True)) as corpus:
            return corpus.read_source(work_id) is not None
    except CorpusArchiveMissingError as exc:
        pytest.skip(f"canonical archive unavailable: {exc}")
        return False


def _state(service: LocalService, *, statute_id: str, provision: str, as_of: str) -> StateResult:
    try:
        return service.state(StateQuery(statute_id=statute_id, provision=provision, as_of=as_of))
    except WorkNotFoundError as exc:
        pytest.skip(f"corpus lacks {statute_id}: {exc}")


def _text_block(result: StateResult) -> Mapping[str, object]:
    """The served text block of one state payload."""
    text = result.payload["text"]
    assert isinstance(text, Mapping), "state payload must carry a text block"
    return text


def _served_text(result: StateResult) -> str:
    """The rendered text of one served state payload."""
    rendered = _text_block(result)["rendered"]
    assert isinstance(rendered, str), "state payload text must be a rendered string"
    return rendered


def test_eligible_work_serves_the_incumbent_section_text(replay_starts: list[object]) -> None:
    if not _corpus_has("2024/482"):
        pytest.skip("corpus lacks 2024/482")
    service = LocalService(LocalServiceConfig())
    result = _state(service, statute_id="2024/482", provision="section:4", as_of="2024-07-22")
    assert result.status == "selected"
    assert len(replay_starts) == 1

    text = _served_text(result)
    incumbent = resolve_provision_state(
        statute_id="2024/482",
        provision="section:4",
        as_of="2024-07-22",
    )
    assert incumbent["provision_status"] == "selected"
    assert text == incumbent["text"]["rendered"]
    assert len(text) == 1799
    assert hashlib.sha256(text.encode()).hexdigest().startswith("facef5a56e4e")

    wire = json.dumps(to_jsonable(dict(result.payload)), sort_keys=True)
    assert "DATED_READ" not in wire


def test_preceding_day_is_unavailable_and_not_absence(replay_starts: list[object]) -> None:
    if not _corpus_has("2024/482"):
        pytest.skip("corpus lacks 2024/482")
    service = LocalService(LocalServiceConfig())
    result = _state(service, statute_id="2024/482", provision="section:4", as_of="2024-07-21")
    assert result.status == "unavailable"
    assert len(replay_starts) == 1
    assert _text_block(result)["available"] is False
    assert _served_text(result) == ""

    incumbent = resolve_provision_state(
        statute_id="2024/482",
        provision="section:4",
        as_of="2024-07-21",
    )
    assert incumbent["provision_status"] == "absent"


def test_unsupported_work_withholds_at_commencement() -> None:
    if not _corpus_has("2024/481"):
        pytest.skip("corpus lacks 2024/481")
    # The archived concluding clause sets commencement on 1 August 2024.
    result = _state(LocalService(LocalServiceConfig()), statute_id="2024/481", provision="section:1", as_of="2024-08-01")
    assert result.status == "unavailable"
    assert _text_block(result)["available"] is False
    assert _served_text(result) == ""


def test_reviewed_work_keeps_its_route_and_needs_no_eligibility(
    replay_starts: list[object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _corpus_has("2023/127"):
        pytest.skip("corpus lacks 2023/127")

    def forbidden(**_: object) -> object:
        raise AssertionError("the reviewed work must not consult the new eligibility gate")

    monkeypatch.setattr(dated_read_eligibility, "checked_dated_read_eligibility", forbidden)
    service = LocalService(LocalServiceConfig())
    result = _state(service, statute_id="2023/127", provision="section:1", as_of="2024-07-22")
    assert result.status == "selected"
    assert len(replay_starts) == 1
    assert len(_served_text(result)) == 890
    assert hashlib.sha256(_served_text(result).encode()).hexdigest().startswith("d7aef828ee7b")
    assert supports_checked_dated_whole_work("2023/127") is True
    assert supports_checked_dated_whole_work("2024/482") is False


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("missing-origin", "checked_main_original_origin_unavailable"),
        ("missing-original-read", "checked_main_original_unavailable"),
        ("unchecked-base", "REPLAY.CHECKED_BASE_PREMISE_UNAVAILABLE"),
        ("different-request-base", "REPLAY.CHECKED_DATED_CUT_SUBJECT_MISMATCH"),
        ("different-cut-base-root", "REPLAY.CHECKED_DATED_CUT_SUBJECT_MISMATCH"),
        ("different-cut-request-root", "REPLAY.CHECKED_DATED_CUT_SUBJECT_MISMATCH"),
    ],
)
def test_local_service_withholds_inconsistent_dated_cut(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, fault: str, reason: str,
) -> None:
    if not _corpus_has("2023/127"):
        pytest.skip("corpus lacks 2023/127")
    attempt = replay_entrypoint._attempt_checked_dated_replay

    def inconsistent(*, request: ReplayXmlRequest) -> ReplayResult:
        result = attempt(request=request)
        assert result is not None
        products = copy(result.products)
        custody = products._checked_dated_cut_custody
        selection = products.selected_legal_state
        selected_request = products._selected_legal_state_request
        assert custody is not None and type(selection) is MaterializationCompleted
        assert selected_request is custody.request
        base = selected_request.base
        assert type(base) is CheckedBaseLegalState
        assert custody.original_origin is not None and custody.original.reads
        if fault == "missing-origin":
            custody = replace(custody, original_origin=None)
        elif fault == "missing-original-read":
            custody = replace(custody, original=replace(custody.original, reads=()))
        elif fault == "unchecked-base":
            unavailable = BaseOriginUnavailable(evidence_root=base.origin_root)
            selected_request = replace(selected_request, base=unavailable)
            custody = replace(custody, request=selected_request)
        elif fault == "different-request-base":
            # Keep the original origin and capture, and change the request in both
            # slots. Identity checks alone accept the unchanged cut in this case.
            changed = close_address_closed_legal_state(AddressClosedForestInput(
                work_reference=base.value.state.work_reference,
                expression_reference=base.value.state.expression_reference,
                scope=base.value.scope,
                title=LegalTitleText(text="Different title in the base premise"),
                body=base.value.body,
                attachments=base.value.attachments,
                attachment_completeness=AttachmentCompleteness.COMPLETE,
                documentary=(),
            ))
            assert type(changed) is AddressClosedClosureProduced
            assert changed.value.value_root != base.value.value_root
            selected_request = replace(selected_request, base=replace(base, value=changed.value))
            custody = replace(custody, request=selected_request)
        else:
            # Vary each commitment independently while retaining a valid cut root.
            cut = selection.cut
            request_root, base_value_root = cut.request_root, cut.base_value_root
            if fault == "different-cut-request-root":
                request_root = selected_legal_state_request_root(replace(selected_request, instant="2024-07-23"))
            else:
                assert fault == "different-cut-base-root"
                base_value_root = "sha256:" + "0" * 64
            selection = replace(selection, cut=selected_legal_state_cut(
                request_root=request_root,
                base_value_root=base_value_root,
                loci=cut.loci,
                active_influence_roots=cut.active_influence_roots,
            ))
            custody = replace(custody, outcome=selection)
        products._selected_legal_state_request = selected_request
        products.selected_legal_state = selection
        products._checked_dated_cut_custody = custody
        return replace(result, products=products)

    monkeypatch.setattr(replay_entrypoint, "_attempt_checked_dated_replay", inconsistent)
    caplog.set_level("INFO", logger=replay_entrypoint.__name__)
    result = _state(LocalService(LocalServiceConfig()), statute_id="2023/127", provision="section:1", as_of="2024-07-22")
    assert result.status == "unavailable"
    assert _text_block(result)["available"] is False
    assert _served_text(result) == ""
    assert reason in caplog.text


def test_scope_withheld_work_starts_no_replay(replay_starts: list[object]) -> None:
    if not _corpus_has("2023/9"):
        pytest.skip("corpus lacks 2023/9")
    service = LocalService(LocalServiceConfig())
    result = _state(service, statute_id="9/2023", provision="section:1", as_of="2024-01-01")
    assert result.status == "unavailable"
    assert _served_text(result) == ""
    assert replay_starts == []

    with closing(get_corpus_store(readonly=True)) as corpus:
        record = checked_dated_read_eligibility(work_id="2023/9", as_of="2024-01-01", corpus=corpus)
    assert record.decision is CheckedDatedReadEligibilityDecision.WITHHELD
    assert record.rule_id == ORIGINAL_SCOPE_WITHHELD_RULE_ID
    assert record.original_scope_status is WholeWorkOriginalConsumptionStatus.WITHHELD
    assert record.withhold_reason is WholeWorkOriginalWithholdReason.SOURCE_PLACEMENT_UNRESOLVED
    assert record.section_count == 0


class _MissingSource:
    def read_source(self, work_id: str) -> bytes | None:
        return None


class _SyntheticSource:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read_source(self, work_id: str) -> bytes | None:
        return self._payload


def test_missing_source_is_withheld_without_scope_facts() -> None:
    record = checked_dated_read_eligibility(
        work_id="2099/1",
        as_of="2024-01-01",
        corpus=_MissingSource(),
    )
    assert record.decision is CheckedDatedReadEligibilityDecision.WITHHELD
    assert record.rule_id == SOURCE_UNAVAILABLE_RULE_ID
    assert record.source_digest is None
    assert record.original_scope_status is None
    assert record.withhold_reason is None
    assert record.section_count is None


def test_sub_numbered_archive_key_is_an_exact_key() -> None:
    record = checked_dated_read_eligibility(
        work_id="1734/1-000",
        as_of="2024-01-01",
        corpus=_MissingSource(),
    )
    assert record.work_id == "1734/1-000"
    assert record.rule_id == SOURCE_UNAVAILABLE_RULE_ID


@pytest.mark.parametrize("work_id", ["2023/%", "2023/9_1", "2023", "2023/"])
def test_pattern_and_malformed_keys_are_refused(work_id: str) -> None:
    with pytest.raises(ValueError):
        checked_dated_read_eligibility(
            work_id=work_id,
            as_of="2024-01-01",
            corpus=_MissingSource(),
        )


def test_synthetic_original_without_sections_is_withheld() -> None:
    payload = (
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b'<act contains="originalVersion" name="main"><meta/><body/></act>'
        b"</akomaNtoso>"
    )
    record = checked_dated_read_eligibility(
        work_id="2099/2",
        as_of="2024-01-01",
        corpus=_SyntheticSource(payload),
    )
    assert record.decision is CheckedDatedReadEligibilityDecision.WITHHELD
    assert record.rule_id == ORIGINAL_SCOPE_WITHHELD_RULE_ID
    assert record.withhold_reason is WholeWorkOriginalWithholdReason.NO_ORIGINAL_SECTIONS


def test_eligibility_carrier_rejects_a_rule_that_contradicts_its_decision() -> None:
    with pytest.raises(ValueError):
        CheckedDatedReadEligibility(
            work_id="2024/482",
            as_of="2024-07-22",
            decision=CheckedDatedReadEligibilityDecision.ELIGIBLE,
            rule_id=SOURCE_UNAVAILABLE_RULE_ID,
            source_digest=None,
            section_count=None,
            original_scope_status=None,
            withhold_reason=None,
        )


def test_eligible_receipt_requires_a_consumed_scope() -> None:
    with pytest.raises(ValueError):
        CheckedDatedReadEligibility(
            work_id="2024/482",
            as_of="2024-07-22",
            decision=CheckedDatedReadEligibilityDecision.ELIGIBLE,
            rule_id=ELIGIBLE_RULE_ID,
            source_digest="0" * 64,
            section_count=0,
            original_scope_status=WholeWorkOriginalConsumptionStatus.WITHHELD,
            withhold_reason=None,
        )
