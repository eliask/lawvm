"""Tests for targeted official alternate-source acquisition."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
import json

import pytest

from lawvm.japan.egov_api import JapanHttpResponse
from lawvm.japan.commencement import (
    JPCommencementRule,
    JPCommencementSourceFact,
    JPTemporalAssessment,
    JPTemporalBranch,
    admit_external_appointing_branch,
    admit_external_appointing_instrument,
    admit_external_evidence_appointed_branch,
    parse_external_appointing_instrument,
    parse_external_appointing_instrument_from_layout,
    parse_external_appointing_instrument_from_layout_lines,
    promote_japan_external_source_evidence_to_appointed_witness,
)
from lawvm.japan.amendment_ast import JPSourceSpan
from lawvm.japan.attachment_observation import (
    JPAttachmentLayoutLine,
    JPAttachmentLayoutObservation,
)
from lawvm.japan.external_sources import (
    JPArchivedExternalSourcePage,
    JPArchivedExternalSourcePageSet,
    JPExternalSourcePageInput,
    JPExternalSourceRequest,
    JPExternalSourcePageSet,
    JPExternalSourceSubjectWitness,
    assemble_japan_external_source_page_set,
    bind_japan_external_source_layout_line,
    bind_japan_external_source_layout_lines,
    bind_japan_external_source_text_span,
    build_japan_external_source_evidence_record,
    fetch_japan_external_source,
    read_japan_external_source_evidence_record,
    read_japan_external_source_page_set,
    store_japan_external_source,
)
from lawvm.japan.models import JapanNetworkError, content_digest


_REQUEST = JPExternalSourceRequest(
    lane="issuing_authority_fsa",
    role="cabinet_order_comparison",
    url="https://www.fsa.go.jp/example/02.pdf",
    locator="jp://source/issuing-authority/fsa/2021-46/02.pdf",
    subject_id="501AC0000000046",
)


def _response(body: bytes, *, status_code: int = 200, digest: str | None = None) -> JapanHttpResponse:
    return JapanHttpResponse(
        url=_REQUEST.url,
        status_code=status_code,
        content_type="application/pdf",
        body=body,
        body_digest=content_digest(body) if digest is None else digest,
        body_preview=body[:400].decode("utf-8", errors="replace"),
    )


def _page_request(page_number: int, *, subject_id: str = _REQUEST.subject_id) -> JPExternalSourceRequest:
    return JPExternalSourceRequest(
        lane="gazette",
        role="cabinet_order_308_309_page",
        url=f"https://www.kanpo.go.jp/old/20211110/page{page_number}.pdf",
        locator=f"jp://source/gazette/20211110/g00254/page/{page_number}",
        subject_id=subject_id,
        media_type="application/pdf",
    )


def _page_fetch(page_number: int, *, subject_id: str = _REQUEST.subject_id, status_code: int = 200):
    request = _page_request(page_number, subject_id=subject_id)
    raw = f"%PDF-1.4\npage-{page_number}".encode()
    response = JapanHttpResponse(
        url=request.url,
        status_code=status_code,
        content_type="application/pdf",
        body=raw,
        body_digest=content_digest(raw),
        body_preview=raw.decode(),
    )
    return fetch_japan_external_source(_Client(response), request)


def _subject_witness(page_set):
    binding = bind_japan_external_source_text_span(
        page_set,
        page_number=5,
        page_text="令和三年法律第四十六号の施行期日を定める政令",
        char_start=0,
        char_end=len("令和三年法律第四十六号の施行期日を定める政令"),
        extraction_method="synthetic.publisher_heading.v1",
    )
    assert binding.value is not None
    return JPExternalSourceSubjectWitness(
        subject_id=page_set.subject_id,
        binding=binding.value,
        proof_kind="publisher_heading",
    )


@dataclass
class _Client:
    response: JapanHttpResponse | None = None
    error: JapanNetworkError | None = None

    def fetch_url_response(self, url: str) -> JapanHttpResponse:
        if self.error is not None:
            assert url == _REQUEST.url
            raise self.error
        assert self.response is not None
        assert url == self.response.url
        return self.response


class _Archive:
    def __init__(self, existing: bytes | None = None, *, drop_writes: bool = False) -> None:
        self.items: dict[str, bytes] = {}
        self.metadata: dict[str, dict[str, object]] = {}
        self.drop_writes = drop_writes
        if existing is not None:
            self.items[_REQUEST.locator] = existing

    def get(self, locator: str) -> bytes | None:
        return self.items.get(locator)

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> str:
        if not self.drop_writes:
            self.items[locator] = data
        self.metadata[locator] = dict(metadata or {})
        return "ignored-store-result"


def test_external_source_success_is_subject_bound_but_not_authorizing() -> None:
    raw = b"%PDF-1.4\nsource"
    fetched = fetch_japan_external_source(_Client(_response(raw)), _REQUEST)

    assert fetched.disposition == "candidate_found"
    assert fetched.attempt.disposition == "candidate_found"
    assert fetched.manifestation is not None
    assert fetched.manifestation.subject_id == _REQUEST.subject_id
    assert fetched.manifestation.digest == content_digest(raw)
    assert fetched.replay_authorized is False


def test_external_source_digest_mismatch_is_retained_as_rejected() -> None:
    raw = b"%PDF-1.4\nsource"
    request = JPExternalSourceRequest(
        lane=_REQUEST.lane,
        role=_REQUEST.role,
        url=_REQUEST.url,
        locator=_REQUEST.locator,
        subject_id=_REQUEST.subject_id,
        expected_digest="0" * 64,
    )
    fetched = fetch_japan_external_source(_Client(_response(raw)), request)

    assert fetched.disposition == "rejected"
    assert fetched.attempt.disposition == "rejected"
    assert fetched.manifestation is not None
    assert fetched.manifestation.admitted is False
    assert fetched.manifestation.rejection_reason == "japan_external_source_digest_mismatch"
    assert store_japan_external_source(_Archive(), fetched).status == "not_stored"


def test_external_source_response_digest_mismatch_is_malformed() -> None:
    raw = b"%PDF-1.4\nsource"
    fetched = fetch_japan_external_source(
        _Client(_response(raw, digest="0" * 64)), _REQUEST
    )

    assert fetched.disposition == "malformed_response"
    assert fetched.manifestation is None
    assert fetched.raw_bytes == raw


def test_external_source_transport_failure_is_a_search_receipt() -> None:
    error = JapanNetworkError(
        url=_REQUEST.url,
        reason="DNS failure",
        detail="source host unavailable",
    )
    fetched = fetch_japan_external_source(_Client(error=error), _REQUEST)

    assert fetched.disposition == "transport_failed"
    assert fetched.response is None
    assert fetched.attempt.detail.startswith("DNS failure")
    assert store_japan_external_source(_Archive(), fetched).status == "not_stored"


def test_external_source_store_is_idempotent_and_never_overwrites() -> None:
    raw = b"%PDF-1.4\nsource"
    fetched = fetch_japan_external_source(_Client(_response(raw)), _REQUEST)
    archive = _Archive()

    first = store_japan_external_source(archive, fetched)
    second = store_japan_external_source(archive, fetched)
    conflict = store_japan_external_source(
        _Archive(existing=b"different"), fetched
    )

    assert first.status == "stored"
    assert second.status == "already_present"
    assert conflict.status == "digest_conflict"
    assert archive.metadata[_REQUEST.locator]["replay_authorized"] is False


def test_external_source_store_reports_readback_mismatch() -> None:
    raw = b"%PDF-1.4\nsource"
    fetched = fetch_japan_external_source(_Client(_response(raw)), _REQUEST)
    receipt = store_japan_external_source(_Archive(drop_writes=True), fetched)

    assert receipt.status == "write_mismatch"


def test_external_source_page_set_preserves_order_and_page_digests() -> None:
    fetched = tuple(_page_fetch(number) for number in (5, 6, 7))
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5, 6, 7),
        pages=tuple(
            JPExternalSourcePageInput(page_number=number, fetched=item)
            for number, item in zip((5, 6, 7), fetched, strict=True)
        ),
    )

    assert page_set.disposition == "complete"
    assert page_set.reason_code == ""
    assert page_set.page_numbers == (5, 6, 7)
    assert len(page_set.source_unit_ids) == 3
    assert page_set.byte_count > 0
    assert page_set.artifact_id.startswith("jp:external-page-set:")
    assert page_set.replay_authorized is False


def _archived_page_set_fixture() -> tuple[_Archive, str, JPExternalSourcePageSet]:
    fetched = tuple(_page_fetch(number) for number in (5, 6, 7))
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5, 6, 7),
        pages=tuple(
            JPExternalSourcePageInput(page_number=number, fetched=item)
            for number, item in zip((5, 6, 7), fetched, strict=True)
        ),
    )
    receipt_locator = (
        "jp://source/gazette/20211110/g00254/page-set/"
        f"{page_set.digest}.json"
    )
    archive = _Archive()
    for item in fetched:
        archive.items[item.request.locator] = item.raw_bytes
    archive.items[receipt_locator] = json.dumps(
        {
            "schema_version": "lawvm.japan.external_page_set_receipt.v1",
            "source_policy_status": "candidate_staged_for_review",
            "replay_authorized": False,
            "page_set": page_set.as_dict(),
        },
        ensure_ascii=False,
        sort_keys=True,
    ).encode("utf-8")
    return archive, receipt_locator, page_set


def test_archived_external_page_set_rechecks_receipt_and_page_bytes() -> None:
    archive, receipt_locator, page_set = _archived_page_set_fixture()
    result = read_japan_external_source_page_set(
        archive,
        receipt_locator,
        expected_subject_id=_REQUEST.subject_id,
        expected_lane="gazette",
        expected_role="cabinet_order_308_309_page",
    )

    assert result.value is not None
    assert result.coverage.is_clean
    assert result.value.page_set.digest == page_set.digest
    assert tuple(item.page_number for item in result.value.pages) == (5, 6, 7)
    assert result.value.page(6) is not None
    assert result.value.replay_authorized is False


def test_archived_external_page_set_retains_digest_drift_as_blocking_residual() -> None:
    archive, receipt_locator, page_set = _archived_page_set_fixture()
    archive.items[page_set.pages[1].locator] = b"different publisher bytes"

    result = read_japan_external_source_page_set(archive, receipt_locator)

    assert result.value is None
    assert {item.kind for item in result.residuals} == {
        "japan_external_page_digest_mismatch"
    }
    assert all(item.blocking for item in result.residuals)


def test_archived_external_page_set_rejects_authority_claim_in_receipt() -> None:
    archive, receipt_locator, page_set = _archived_page_set_fixture()
    payload = json.loads(archive.items[receipt_locator])
    payload["page_set"]["replay_authorized"] = True
    archive.items[receipt_locator] = json.dumps(payload).encode("utf-8")

    result = read_japan_external_source_page_set(archive, receipt_locator)

    assert result.value is None
    assert result.residuals[0].kind == "japan_external_page_set_receipt_malformed"
    assert "replay_authorized" in result.residuals[0].text


def test_archived_external_evidence_readback_recomputes_bound_date(monkeypatch) -> None:
    archive, page_set_locator, page_set = _archived_page_set_fixture()
    page = page_set.pages[0]
    subject_text = "銀行法等の一部を改正する法律（令和三年法律第四十六号）"
    instrument_text = "施行期日は、令和三年十一月二十二日とする。"
    layout = JPAttachmentLayoutObservation(
        locator=page.locator,
        artifact_digest=page.digest,
        byte_count=page.byte_count,
        page_number=5,
        page_width=100.0,
        page_height=200.0,
        orientation="vertical",
        word_count=2,
        processed_word_count=2,
        omitted_word_count=0,
        lines=(
            JPAttachmentLayoutLine(
                page_number=5, line_number=38, text=subject_text,
                char_start=0, char_end=len(subject_text), x0=10.0, top=10.0,
                x1=20.0, bottom=100.0, orientation="vertical",
            ),
            JPAttachmentLayoutLine(
                page_number=5, line_number=46, text=instrument_text,
                char_start=0, char_end=len(instrument_text), x0=10.0, top=10.0,
                x1=20.0, bottom=100.0, orientation="vertical",
            ),
        ),
    )
    monkeypatch.setattr(
        "lawvm.japan.attachment_observation.extract_japan_attachment_layout",
        lambda *args, **kwargs: type("LayoutResult", (), {
            "value": layout, "residuals": (),
        })(),
    )
    subject = bind_japan_external_source_layout_line(page_set, layout, line_number=38)
    instrument = bind_japan_external_source_layout_line(page_set, layout, line_number=46)
    assert subject.value is not None and instrument.value is not None
    archived = JPArchivedExternalSourcePageSet(
        receipt_locator=page_set_locator,
        page_set=page_set,
        pages=tuple(
            JPArchivedExternalSourcePage(
                page_number=item.page_number,
                locator=item.locator,
                digest=item.digest,
                raw_bytes=archive.items[item.locator],
            )
            for item in page_set.pages
        ),
        source_policy_status="candidate_staged_for_review",
        schema_version="lawvm.japan.external_page_set_receipt.v1",
    )
    record = build_japan_external_source_evidence_record(
        archived,
        layout,
        subject_binding=subject.value,
        instrument_binding=instrument.value,
        subject_line_number=38,
        instrument_line_number=46,
        instrument_id="503CO0000000308",
        subject_id=_REQUEST.subject_id,
        appointed_by="政令",
        effective_date=date(2021, 11, 22),
    )
    assert record.value is not None
    evidence_locator = "jp://source/gazette/test/evidence/act46.json"
    archive.items[evidence_locator] = json.dumps({
        "schema_version": "lawvm.japan.external_source_evidence.v1",
        "source_policy_status": "candidate_staged_for_review",
        "replay_authorized": False,
        "page_set_receipt_locator": page_set_locator,
        "page_set": page_set.as_dict(),
        "layout": layout.as_dict(),
        "evidence": record.value.as_dict(),
        "appointing_witness": {
            "instrument_id": "503CO0000000308",
            "source_locator": page.locator,
            "source_digest": page.digest,
            "appointed_by": "政令",
            "effective_date": "2021-11-22",
        },
    }, ensure_ascii=False).encode("utf-8")
    loaded = read_japan_external_source_evidence_record(
        archive, evidence_locator, expected_subject_id=_REQUEST.subject_id
    )
    assert loaded.value is not None
    assert loaded.value.effective_date == date(2021, 11, 22)
    assert loaded.coverage.is_clean

    promoted = promote_japan_external_source_evidence_to_appointed_witness(
        archived,
        loaded.value,
        expected_subject_id=_REQUEST.subject_id,
        expected_instrument_id="503CO0000000308",
    )
    assert promoted.value is not None
    assert promoted.coverage.is_clean
    assert promoted.value.instrument_id == "503CO0000000308"
    assert promoted.value.source_locator == instrument.value.locator
    assert promoted.value.source_digest == page.digest
    assert promoted.value.effective_date == date(2021, 11, 22)

    fact = JPCommencementSourceFact(
        kind="appointed_date",
        effective_date=None,
        source_span=JPSourceSpan("synthetic-act46", 0, 12),
        source_text="政令で定める日",
        appointed_by="政令",
    )
    branch = JPTemporalBranch(
        branch_id="jp-temporal:synthetic-act46",
        kind="appointed_date",
        effective_date=None,
        source_fact=fact,
        status="pending",
    )
    assessment = JPTemporalAssessment(
        revision_id="synthetic-act46",
        rule=JPCommencementRule(
            kind="appointed_date",
            effective_date=None,
            source_text=fact.source_text,
            appointed_by="政令",
        ),
        admitted_for_replay=False,
        coordinate_only=True,
        source_facts=(fact,),
        branches=(branch,),
    )
    branch_admitted = admit_external_evidence_appointed_branch(
        assessment,
        archived,
        loaded.value,
        branch_id=branch.branch_id,
        expected_subject_id=_REQUEST.subject_id,
        expected_instrument_id="503CO0000000308",
    )
    assert branch_admitted.value.admitted_for_replay is True
    assert branch_admitted.value.branches[0].status == "admitted"
    assert branch_admitted.coverage.is_clean

    drifted = replace(loaded.value, page_set_digest="b" * 64)
    rejected = promote_japan_external_source_evidence_to_appointed_witness(
        archived,
        drifted,
        expected_subject_id=_REQUEST.subject_id,
    )
    assert rejected.value is None
    assert rejected.residuals[0].kind == (
        "japan_external_temporal_page_set_digest_mismatch"
    )

    payload = json.loads(archive.items[evidence_locator])
    payload["evidence"]["effective_date"] = "2021-12-22"
    archive.items[evidence_locator] = json.dumps(payload).encode("utf-8")
    tampered = read_japan_external_source_evidence_record(archive, evidence_locator)
    assert tampered.value is None
    assert tampered.residuals[0].kind == "japan_external_source_evidence_date_mismatch"


def test_external_source_page_set_retains_missing_page_residual() -> None:
    pages = tuple(
        JPExternalSourcePageInput(page_number=number, fetched=_page_fetch(number))
        for number in (5, 7)
    )
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5, 6, 7),
        pages=pages,
    )

    assert page_set.disposition == "incomplete"
    assert page_set.reason_code == "japan_external_page_set_missing_page"


def test_external_source_page_set_rejects_duplicate_or_reordered_pages() -> None:
    duplicate = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5, 6),
        pages=tuple(
            JPExternalSourcePageInput(page_number=number, fetched=_page_fetch(number))
            for number in (5, 5)
        ),
    )
    reordered = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5, 6, 7),
        pages=tuple(
            JPExternalSourcePageInput(page_number=number, fetched=_page_fetch(number))
            for number in (5, 7, 6)
        ),
    )

    assert duplicate.reason_code == "japan_external_page_set_duplicate_page"
    assert reordered.reason_code == "japan_external_page_set_out_of_order"
    assert duplicate.replay_authorized is False
    assert reordered.replay_authorized is False


def test_external_source_page_set_rejects_failed_or_cross_subject_pages() -> None:
    failed = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5, 6),
        pages=tuple(
            JPExternalSourcePageInput(page_number=number, fetched=_page_fetch(number, status_code=status))
            for number, status in ((5, 200), (6, 404))
        ),
    )
    cross_subject = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5, 6),
        pages=tuple(
            JPExternalSourcePageInput(page_number=number, fetched=_page_fetch(number, subject_id=subject))
            for number, subject in ((5, _REQUEST.subject_id), (6, "343CO0000000143"))
        ),
    )

    assert failed.reason_code == "japan_external_page_set_page_not_candidate"
    assert cross_subject.reason_code == "japan_external_page_set_subject_or_role_mismatch"


def test_external_source_span_binding_is_page_and_digest_bound() -> None:
    fetched = tuple(_page_fetch(number) for number in (5, 6))
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5, 6),
        pages=tuple(
            JPExternalSourcePageInput(page_number=number, fetched=item)
            for number, item in zip((5, 6), fetched, strict=True)
        ),
    )
    result = bind_japan_external_source_text_span(
        page_set,
        page_number=5,
        page_text="prefix exact witness suffix",
        char_start=7,
        char_end=19,
        expected_text="exact witnes",
        extraction_method="gazette.pdf.text_layer.v1",
    )

    assert result.value is not None
    assert result.value.text == "exact witnes"
    assert result.value.locator.endswith("/page/5")
    assert result.value.page_set_digest == page_set.digest
    assert result.value.extracted_text_digest
    assert result.value.replay_authorized is False
    assert result.authority.is_neutral
    assert result.coverage.is_clean


def test_external_geometry_line_binding_preserves_page_identity_and_coordinates() -> None:
    fetched = _page_fetch(5)
    assert fetched.manifestation is not None
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5,),
        pages=(JPExternalSourcePageInput(page_number=5, fetched=fetched),),
    )
    layout = JPAttachmentLayoutObservation(
        locator=_page_request(5).locator,
        artifact_digest=fetched.manifestation.digest,
        byte_count=len(fetched.raw_bytes),
        page_number=5,
        page_width=100.0,
        page_height=200.0,
        orientation="vertical",
        word_count=1,
        processed_word_count=1,
        omitted_word_count=0,
        lines=(
            JPAttachmentLayoutLine(
                page_number=5,
                line_number=0,
                text="施行期日は、令和三年十一月二十二日とする。",
                char_start=0,
                char_end=len("施行期日は、令和三年十一月二十二日とする。"),
                x0=10.0,
                top=10.0,
                x1=20.0,
                bottom=100.0,
                orientation="vertical",
            ),
        ),
    )

    result = bind_japan_external_source_layout_line(
        page_set,
        layout,
        line_number=0,
        expected_text="施行期日は、令和三年十一月二十二日とする。",
    )

    assert result.value is not None
    assert result.value.locator == _page_request(5).locator
    assert result.value.page_digest == fetched.manifestation.digest
    assert result.value.char_start == 0
    assert result.value.char_end == len(result.value.text)
    assert result.coverage.is_clean


def test_external_geometry_lines_join_only_explicit_ordered_lines() -> None:
    fetched = _page_fetch(5)
    assert fetched.manifestation is not None
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5,),
        pages=(JPExternalSourcePageInput(page_number=5, fetched=fetched),),
    )
    subject_text = "令和三年法律第四十六号"
    first = "施行期日は、令和三年十一月二十二日"
    second = "とする。"
    layout = JPAttachmentLayoutObservation(
        locator=_page_request(5).locator,
        artifact_digest=fetched.manifestation.digest,
        byte_count=len(fetched.raw_bytes),
        page_number=5,
        page_width=100.0,
        page_height=200.0,
        orientation="vertical",
        word_count=3,
        processed_word_count=3,
        omitted_word_count=0,
        lines=tuple(
            JPAttachmentLayoutLine(
                page_number=5,
                line_number=line_number,
                text=text,
                char_start=0,
                char_end=len(text),
                x0=10.0,
                top=10.0,
                x1=20.0,
                bottom=100.0,
                orientation="vertical",
            )
            for line_number, text in ((9, subject_text), (15, first), (18, second))
        ),
    )
    subject = bind_japan_external_source_layout_line(
        page_set, layout, line_number=9
    )
    assert subject.value is not None
    result = bind_japan_external_source_layout_lines(
        page_set,
        layout,
        line_numbers=(15, 18),
        expected_texts=(first, second),
    )
    assert result.value is not None
    assert result.value.text == first + second
    assert result.value.layout_line_numbers == (15, 18)
    parsed = parse_external_appointing_instrument_from_layout_lines(
        page_set,
        layout,
        line_numbers=(15, 18),
        expected_texts=(first, second),
        subject_witness=JPExternalSourceSubjectWitness(
            subject_id=_REQUEST.subject_id,
            binding=subject.value,
            proof_kind="publisher_heading",
        ),
        instrument_id="503CO0000000174",
        subject_id=_REQUEST.subject_id,
        appointed_by="政令",
    )
    assert parsed.value is not None
    assert parsed.value.effective_date == date(2021, 11, 22)
    assert parsed.coverage.is_clean


def test_external_evidence_record_joins_geometry_and_typed_date_fact() -> None:
    fetched = _page_fetch(5)
    assert fetched.manifestation is not None
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5,),
        pages=(JPExternalSourcePageInput(page_number=5, fetched=fetched),),
    )
    subject_text = "銀行法等の一部を改正する法律（令和三年法律第四十六号）"
    instrument_text = "施行期日は、令和三年十一月二十二日とする。"
    layout = JPAttachmentLayoutObservation(
        locator=_page_request(5).locator,
        artifact_digest=fetched.manifestation.digest,
        byte_count=len(fetched.raw_bytes),
        page_number=5,
        page_width=100.0,
        page_height=200.0,
        orientation="vertical",
        word_count=2,
        processed_word_count=2,
        omitted_word_count=0,
        lines=(
            JPAttachmentLayoutLine(
                page_number=5, line_number=38, text=subject_text,
                char_start=0, char_end=len(subject_text), x0=10.0, top=10.0,
                x1=20.0, bottom=100.0, orientation="vertical",
            ),
            JPAttachmentLayoutLine(
                page_number=5, line_number=46, text=instrument_text,
                char_start=0, char_end=len(instrument_text), x0=10.0, top=10.0,
                x1=20.0, bottom=100.0, orientation="vertical",
            ),
        ),
    )
    subject = bind_japan_external_source_layout_line(page_set, layout, line_number=38)
    instrument = bind_japan_external_source_layout_line(page_set, layout, line_number=46)
    assert subject.value is not None and instrument.value is not None
    archived = JPArchivedExternalSourcePageSet(
        receipt_locator="jp://source/gazette/test/page-set.json",
        page_set=page_set,
        pages=(JPArchivedExternalSourcePage(
            page_number=5,
            locator=fetched.request.locator,
            digest=fetched.manifestation.digest,
            raw_bytes=fetched.raw_bytes,
        ),),
        source_policy_status="candidate_staged_for_review",
        schema_version="lawvm.japan.external_page_set_receipt.v1",
    )
    result = build_japan_external_source_evidence_record(
        archived,
        layout,
        subject_binding=subject.value,
        instrument_binding=instrument.value,
        subject_line_number=38,
        instrument_line_number=46,
        instrument_id="503CO0000000308",
        subject_id=_REQUEST.subject_id,
        appointed_by="政令",
        effective_date=date(2021, 11, 22),
    )
    assert result.value is not None
    assert result.value.effective_date == date(2021, 11, 22)
    assert result.value.subject_witness.subject_id == _REQUEST.subject_id
    assert result.value.replay_authorized is False
    assert result.coverage.is_clean


def test_external_geometry_line_composes_date_parser_and_subject_admission() -> None:
    fetched = _page_fetch(5)
    assert fetched.manifestation is not None
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5,),
        pages=(JPExternalSourcePageInput(page_number=5, fetched=fetched),),
    )
    text = "附則の施行期日は、令和三年十一月二十二日とする。"
    layout = JPAttachmentLayoutObservation(
        locator=_page_request(5).locator,
        artifact_digest=fetched.manifestation.digest,
        byte_count=len(fetched.raw_bytes),
        page_number=5,
        page_width=100.0,
        page_height=200.0,
        orientation="vertical",
        word_count=1,
        processed_word_count=1,
        omitted_word_count=0,
        lines=(
            JPAttachmentLayoutLine(
                page_number=5,
                line_number=0,
                text=text,
                char_start=0,
                char_end=len(text),
                x0=10.0,
                top=10.0,
                x1=20.0,
                bottom=100.0,
                orientation="vertical",
            ),
        ),
    )

    result = parse_external_appointing_instrument_from_layout(
        page_set,
        layout,
        line_number=0,
        subject_witness=_subject_witness(page_set),
        instrument_id="jp:gazette:20211110:309",
        subject_id=_REQUEST.subject_id,
        appointed_by="政令",
        expected_text=text,
    )

    assert result.value is not None
    assert result.value.effective_date == date(2021, 11, 22)
    assert result.value.source_locator == _page_request(5).locator
    assert result.coverage.is_clean
    assert result.authority.is_neutral


def test_external_source_span_binding_retains_incomplete_and_mismatched_residuals() -> None:
    incomplete = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5, 6),
        pages=(JPExternalSourcePageInput(page_number=5, fetched=_page_fetch(5)),),
    )
    incomplete_result = bind_japan_external_source_text_span(
        incomplete,
        page_number=5,
        page_text="date-setting order",
        char_start=0,
        char_end=4,
    )
    complete = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5,),
        pages=(JPExternalSourcePageInput(page_number=5, fetched=_page_fetch(5)),),
    )
    mismatch_result = bind_japan_external_source_text_span(
        complete,
        page_number=5,
        page_text="date-setting order",
        char_start=0,
        char_end=4,
        expected_text="令和三年",
    )

    assert incomplete_result.value is None
    assert "japan_external_span_page_set_incomplete" in {
        residual.kind for residual in incomplete_result.residuals
    }
    assert mismatch_result.value is None
    assert mismatch_result.residuals[0].kind == "japan_external_span_text_mismatch"
    assert mismatch_result.coverage.is_partition()


def test_external_source_span_binding_does_not_add_text_mismatch_for_bad_bounds() -> None:
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5,),
        pages=(JPExternalSourcePageInput(page_number=5, fetched=_page_fetch(5)),),
    )
    result = bind_japan_external_source_text_span(
        page_set,
        page_number=5,
        page_text="short",
        char_start=0,
        char_end=99,
        expected_text="unavailable witness",
    )

    assert result.value is None
    assert [residual.kind for residual in result.residuals] == [
        "japan_external_span_bounds_invalid"
    ]


def test_external_page_span_promotes_to_typed_appointing_witness() -> None:
    fetched = tuple(_page_fetch(number) for number in (5, 6))
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5, 6),
        pages=tuple(
            JPExternalSourcePageInput(page_number=number, fetched=item)
            for number, item in zip((5, 6), fetched, strict=True)
        ),
    )
    binding_result = bind_japan_external_source_text_span(
        page_set,
        page_number=5,
        page_text="order sets effective date",
        char_start=0,
        char_end=5,
        expected_text="order",
    )
    assert binding_result.value is not None
    subject_witness = _subject_witness(page_set)

    witness_result = admit_external_appointing_instrument(
        page_set,
        binding_result.value,
        subject_witness=subject_witness,
        instrument_id="jp:gazette:20211110:309",
        subject_id=_REQUEST.subject_id,
        appointed_by="政令",
        effective_date=date(2021, 11, 22),
    )

    assert witness_result.value is not None
    assert witness_result.value.source_locator.endswith("/page/5")
    assert witness_result.value.source_digest == page_set.pages[0].digest
    assert witness_result.value.effective_date == date(2021, 11, 22)
    assert witness_result.authority.is_neutral
    assert witness_result.coverage.is_clean


def test_external_temporal_admission_requires_independent_subject_witness() -> None:
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5,),
        pages=(JPExternalSourcePageInput(page_number=5, fetched=_page_fetch(5)),),
    )
    binding = bind_japan_external_source_text_span(
        page_set,
        page_number=5,
        page_text="order sets effective date",
        char_start=0,
        char_end=5,
        expected_text="order",
    )
    assert binding.value is not None

    result = admit_external_appointing_instrument(
        page_set,
        binding.value,
        instrument_id="jp:gazette:20211110:309",
        subject_id=_REQUEST.subject_id,
        appointed_by="政令",
        effective_date=date(2021, 11, 22),
    )

    assert result.value is None
    assert [item.kind for item in result.residuals] == [
        "japan_external_temporal_subject_witness_missing"
    ]
    assert result.coverage.is_partition()


def test_external_page_span_composes_with_exact_temporal_branch_admission() -> None:
    fetched = tuple(_page_fetch(number) for number in (5, 6))
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5, 6),
        pages=tuple(
            JPExternalSourcePageInput(page_number=number, fetched=item)
            for number, item in zip((5, 6), fetched, strict=True)
        ),
    )
    binding_result = bind_japan_external_source_text_span(
        page_set,
        page_number=5,
        page_text="order sets effective date",
        char_start=0,
        char_end=5,
        expected_text="order",
    )
    assert binding_result.value is not None
    subject_witness = _subject_witness(page_set)
    fact = JPCommencementSourceFact(
        kind="appointed_date",
        effective_date=None,
        source_span=JPSourceSpan("supplement-1", 0, 10),
        source_text="政令で定める日",
        appointed_by="政令",
    )
    branch = JPTemporalBranch(
        branch_id="jp-temporal:appointed",
        kind="appointed_date",
        effective_date=None,
        source_fact=fact,
        status="pending",
    )
    assessment = JPTemporalAssessment(
        revision_id="revision-m5",
        rule=JPCommencementRule(
            kind="appointed_date",
            effective_date=None,
            source_text=fact.source_text,
            appointed_by="政令",
        ),
        admitted_for_replay=False,
        coordinate_only=True,
        source_facts=(fact,),
        branches=(branch,),
    )

    admitted = admit_external_appointing_branch(
        assessment,
        page_set,
        binding_result.value,
        branch_id=branch.branch_id,
        subject_witness=subject_witness,
        instrument_id="jp:gazette:20211110:309",
        subject_id=_REQUEST.subject_id,
        appointed_by="政令",
        effective_date=date(2021, 11, 22),
    )

    assert admitted.value.admitted_for_replay is True
    assert admitted.value.branches[0].status == "admitted"
    assert admitted.value.branches[0].effective_date == date(2021, 11, 22)
    assert admitted.value.branches[0].witness_source_digest
    assert admitted.coverage.is_clean
    assert admitted.authority.is_neutral


def test_external_appointing_witness_rejects_page_set_and_subject_drift() -> None:
    complete = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5,),
        pages=(JPExternalSourcePageInput(page_number=5, fetched=_page_fetch(5)),),
    )
    binding_result = bind_japan_external_source_text_span(
        complete,
        page_number=5,
        page_text="order sets effective date",
        char_start=0,
        char_end=5,
    )
    assert binding_result.value is not None

    incomplete = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5, 6),
        pages=(JPExternalSourcePageInput(page_number=5, fetched=_page_fetch(5)),),
    )
    result = admit_external_appointing_instrument(
        incomplete,
        binding_result.value,
        subject_witness=_subject_witness(complete),
        instrument_id="jp:gazette:20211110:309",
        subject_id="343CO0000000143",
        appointed_by="政令",
        effective_date=date(2021, 11, 22),
    )

    assert result.value is None
    assert {
        residual.kind for residual in result.residuals
    } == {
        "japan_external_temporal_page_set_incomplete",
        "japan_external_temporal_page_set_digest_mismatch",
        "japan_external_temporal_subject_mismatch",
        "japan_external_temporal_subject_witness_mismatch",
    }
    assert result.coverage.is_partition()


def test_external_date_setting_parser_owns_only_one_bound_date_phrase() -> None:
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5,),
        pages=(JPExternalSourcePageInput(page_number=5, fetched=_page_fetch(5)),),
    )
    text = "附則の施行期日は、令和三年十一月二十二日とする。"
    binding_result = bind_japan_external_source_text_span(
        page_set,
        page_number=5,
        page_text=text,
        char_start=0,
        char_end=len(text),
    )
    assert binding_result.value is not None

    parsed = parse_external_appointing_instrument(
        page_set,
        binding_result.value,
        subject_witness=_subject_witness(page_set),
        instrument_id="jp:gazette:20211110:309",
        subject_id=_REQUEST.subject_id,
        appointed_by="政令",
    )

    assert parsed.value is not None
    assert parsed.value.effective_date == date(2021, 11, 22)
    assert parsed.coverage.is_clean


def test_external_date_setting_parser_does_not_search_outside_bound_text() -> None:
    page_set = assemble_japan_external_source_page_set(
        subject_id=_REQUEST.subject_id,
        lane="gazette",
        role="cabinet_order_308_309_page",
        expected_page_numbers=(5,),
        pages=(JPExternalSourcePageInput(page_number=5, fetched=_page_fetch(5)),),
    )
    text = "令和三年十一月二十二日"
    binding_result = bind_japan_external_source_text_span(
        page_set,
        page_number=5,
        page_text=text,
        char_start=0,
        char_end=len(text),
    )
    assert binding_result.value is not None

    parsed = parse_external_appointing_instrument(
        page_set,
        binding_result.value,
        subject_witness=_subject_witness(page_set),
        instrument_id="jp:gazette:20211110:309",
        subject_id=_REQUEST.subject_id,
        appointed_by="政令",
    )

    assert parsed.value is None
    assert {
        residual.kind for residual in parsed.residuals
    } == {"japan_external_temporal_date_phrase_unresolved"}


@pytest.mark.parametrize(
    "field,value",
    [
        ("url", "http://insecure.example/source.pdf"),
        ("locator", "jp://law/not-source"),
        ("expected_digest", "not-a-sha256"),
    ],
)
def test_external_source_request_rejects_unqualified_input(field: str, value: str) -> None:
    kwargs = {
        "lane": _REQUEST.lane,
        "role": _REQUEST.role,
        "url": _REQUEST.url,
        "locator": _REQUEST.locator,
        "subject_id": _REQUEST.subject_id,
    }
    kwargs[field] = value
    with pytest.raises((TypeError, ValueError)):
        JPExternalSourceRequest(**kwargs)
