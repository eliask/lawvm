from __future__ import annotations

import json
from pathlib import Path

import pytest

from lawvm.poland.source_stack import (
    PLEuRelationEvidence,
    PL_EU_RELATION_CATEGORIES,
    PLSejmPrintRef,
    PLSourceStackLane,
    PLSourceStackNormalization,
    PLSourceStackResidual,
    PLSourceStackRequestKind,
    PLSejmResponseKind,
    build_poland_isap_request,
    build_poland_ppiop_tk_request,
    build_poland_rpl_request,
    build_poland_eu_relation_request,
    discover_poland_eu_relations,
    build_poland_sejm_print_requests,
    build_poland_sejm_term_page_requests,
    build_poland_sejm_term_requests,
    observe_poland_source_stack_bytes,
    parse_poland_sejm_response_archive,
    parse_poland_sejm_response_bytes,
)
from lawvm.poland.sources import parse_poland_act_metadata_bytes


_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")


def test_sejm_print_identity_is_term_local_and_attachment_is_explicit() -> None:
    ref = PLSejmPrintRef(term=10, number=1234)
    assert ref.identity_key == "term10/print1234"
    assert ref.metadata_locator.endswith("/sejm/term10/prints/1234")
    assert ref.process_locator.endswith("/sejm/term10/processes/1234")
    assert ref.attachment_locator("bill.pdf").endswith("/1234/bill.pdf")
    assert ref.to_jsonable()["replay_authorized"] is False


def test_sejm_print_identity_preserves_compound_source_numbers() -> None:
    ref = PLSejmPrintRef(term=9, number="383-001")
    assert ref.identity_key == "term9/print383-001"
    assert ref.attachment_locator("383-001.pdf").endswith("/383-001/383-001.pdf")


def test_sejm_print_identity_preserves_letter_and_composite_source_numbers() -> None:
    letter = PLSejmPrintRef(term=10, number="67-A")
    composite = PLSejmPrintRef(term=10, number="672,672-A-001")
    assert letter.identity_key == "term10/print67-A"
    assert composite.identity_key == "term10/print672,672-A-001"


def test_sejm_print_response_parser_keeps_nested_evidence_and_no_authority() -> None:
    payload = {
        "term": 10,
        "number": "19",
        "title": "Rządowy projekt ustawy.",
        "documentDate": "2023-11-14",
        "deliveryDate": "2023-11-20",
        "changeDate": "2023-11-21T08:09:51",
        "processPrint": ["19"],
        "attachments": ["19.pdf"],
        "additionalPrints": [
            {
                "term": 10,
                "number": "19-001",
                "title": "Do druku nr 19 - uzupełnienie danych",
                "attachments": ["19-001.pdf"],
            }
        ],
    }

    result = parse_poland_sejm_response_bytes(
        json.dumps(payload).encode("utf-8"),
        kind=PLSejmResponseKind.PRINT,
        locator="https://api.sejm.gov.pl/sejm/term10/prints/19",
    )

    assert result.parsed_count == 1
    assert not result.residuals
    row = result.print_rows[0]
    assert row.identity_key == "term10/print19"
    assert row.additional_prints[0].identity_key == "term10/print19-001"
    assert row.attachments == ("19.pdf",)
    assert row.to_jsonable()["replay_authorized"] is False
    assert result.to_jsonable()["replay_authorized"] is False


def test_sejm_process_response_parser_keeps_links_and_related_documents() -> None:
    payload = {
        "term": 10,
        "number": "1374",
        "title": "Projekt ustawy",
        "titleFinal": "Ustawa końcowa",
        "ELI": "DU/2024/1",
        "address": "WDU20240000001",
        "displayAddress": "Dz.U. 2024 poz. 1",
        "documentType": "projekt ustawy",
        "documentTypeEnum": "DRAFT_BILL",
        "UE": "NO",
        "passed": True,
        "links": [{"href": "https://eli.gov.pl/eli/DU/2024/1/ogl", "rel": "eli"}],
        "otherDocuments": [{"number": "1374", "registeredDate": "2024-01-02"}],
    }

    result = parse_poland_sejm_response_bytes(
        json.dumps(payload).encode("utf-8"),
        kind=PLSejmResponseKind.PROCESS,
        locator="https://api.sejm.gov.pl/sejm/term10/processes/1374",
    )

    assert result.parsed_count == 1
    assert not result.residuals
    row = result.process_rows[0]
    assert row.identity_key == "term10/process1374"
    assert row.links[0].relation == "eli"
    assert row.other_documents[0].number == "1374"
    assert row.passed is True
    assert row.replay_authorized is False


def test_sejm_parser_records_presentation_trim_without_dropping_valid_rows() -> None:
    payload = {
        "term": 10,
        "number": " 67-A\r\n",
        "title": "Projekt ustawy ",
        "documentDate": "2024-01-02 ",
        "attachments": [" proposal.pdf "],
    }

    result = parse_poland_sejm_response_bytes(
        json.dumps(payload).encode("utf-8"),
        kind=PLSejmResponseKind.PRINT,
        locator="https://api.sejm.gov.pl/sejm/term10/prints/67-A",
    )

    assert result.parsed_count == 1
    assert not result.residuals
    row = result.print_rows[0]
    assert row.number == "67-A"
    assert row.title == "Projekt ustawy"
    assert row.document_date == "2024-01-02"
    assert row.attachments == ("proposal.pdf",)
    assert row.raw_payload["number"] == " 67-A\r\n"
    assert len(result.normalizations) == 4
    assert {item.rule_id for item in result.normalizations} == {
        "POLAND.SOURCE_STACK.PRESENTATION_TRIM"
    }
    assert all(not item.replay_authorized for item in result.normalizations)
    assert result.to_jsonable()["normalizations"]


def test_sejm_parser_keeps_whitespace_only_fields_as_residuals() -> None:
    result = parse_poland_sejm_response_bytes(
        json.dumps(
            {
                "term": 10,
                "number": "67-A",
                "title": "Project",
                "documentDate": " \r\n",
            }
        ).encode("utf-8"),
        kind=PLSejmResponseKind.PRINT,
        locator="https://api.sejm.gov.pl/sejm/term10/prints/67-A",
    )

    assert result.parsed_count == 0
    assert result.residuals[0].rule_id == "POLAND.SOURCE_STACK.OPTIONAL_TEXT"
    assert not result.normalizations


def test_source_stack_normalization_preserves_long_tail_difference() -> None:
    normalization = PLSourceStackNormalization(
        lane=PLSourceStackLane.SEJM_PRINT,
        locator="https://api.sejm.gov.pl/sejm/term10/prints/1",
        path="title",
        rule_id="POLAND.SOURCE_STACK.PRESENTATION_TRIM",
        before=("x" * 400) + " before-only-tail",
        after=("x" * 400) + " after-only-tail",
    )

    assert len(normalization.before) <= 400
    assert len(normalization.after) <= 400
    assert normalization.before != normalization.after
    assert "sha256:" in normalization.before
    assert "sha256:" in normalization.after


def test_sejm_index_parser_conserves_malformed_rows_and_valid_siblings() -> None:
    payload = [
        {"term": 10, "number": "1", "title": "Valid print", "attachments": []},
        {"term": 10, "number": "bad number/escape", "title": "Must remain residual"},
        {"term": 10, "number": "2", "title": "Second valid print"},
    ]

    result = parse_poland_sejm_response_bytes(
        json.dumps(payload).encode("utf-8"),
        kind=PLSejmResponseKind.PRINT_INDEX,
        locator="https://api.sejm.gov.pl/sejm/term10/prints",
    )

    assert result.parsed_count == 2
    assert [row.number for row in result.print_rows] == ["1", "2"]
    assert len(result.residuals) == 1
    assert result.residuals[0].rule_id == "POLAND.SOURCE_STACK.NUMBER_FORMAT"
    assert "bad number/escape" in result.residuals[0].snippet


def test_sejm_parser_rejects_duplicate_json_keys_as_typed_residual() -> None:
    result = parse_poland_sejm_response_bytes(
        b'{"term":10,"number":"1","title":"first","title":"second"}',
        kind=PLSejmResponseKind.PRINT,
        locator="https://api.sejm.gov.pl/sejm/term10/prints/1",
    )

    assert result.parsed_count == 0
    assert len(result.residuals) == 1
    assert result.residuals[0].rule_id == "POLAND.SOURCE_STACK.DUPLICATE_KEY"
    assert result.residuals[0].to_jsonable()["replay_authorized"] is False


def test_sejm_archive_adapter_preserves_missing_response_bytes() -> None:
    class Archive:
        def get(self, locator: str) -> bytes | None:
            return None

    result = parse_poland_sejm_response_archive(
        Archive(),
        kind=PLSejmResponseKind.PROCESS,
        locator="https://api.sejm.gov.pl/sejm/term10/processes/1374",
    )

    assert result.parsed_count == 0
    assert len(result.residuals) == 1
    assert result.residuals[0].rule_id == "POLAND.SOURCE_STACK.RESPONSE_BYTES_MISSING"
    assert result.to_jsonable()["replay_authorized"] is False


def test_source_stack_bytes_are_hashed_evidence_only() -> None:
    observation = observe_poland_source_stack_bytes(
        lane=PLSourceStackLane.ISAP_UNIFIED_TEXT,
        locator="https://isap.sejm.gov.pl/act/DU/2020/1280",
        source_id="DU/2020/1280",
        observed_at="2026-08-12T00:00:00Z",
        payload=b"keeper text",
        authority_status="informational_keeper_comparison",
    )
    assert observation.byte_count == 11
    assert observation.payload_sha256
    assert observation.replay_authorized is False


def test_eu_relation_and_unavailable_lanes_remain_evidence() -> None:
    relation = PLEuRelationEvidence(
        source_work_id="DU/2020/1280",
        relation_category="EU directive",
        eu_identifier="32018L1972",
        relation_date="2020-01-01",
        source_locator="https://api.sejm.gov.pl/eli/acts/DU/2020/1280",
        source_text="implements directive",
    )
    residual = PLSourceStackResidual(
        lane=PLSourceStackLane.RPL,
        locator="rpl://DU/2020/1280",
        rule_id="POLAND.SOURCE_STACK.RPL_ADAPTER_PENDING",
        reason="no stable public RPL API adapter is admitted",
    )
    assert relation.to_jsonable()["replay_authorized"] is False
    assert residual.to_jsonable()["replay_authorized"] is False


def test_source_stack_request_plans_keep_documented_lanes_explicit() -> None:
    term_requests = build_poland_sejm_term_requests(10)
    assert term_requests[0].kind is PLSourceStackRequestKind.SEJM_PRINT_INDEX
    assert term_requests[1].locator.endswith("/sejm/term10/processes")

    print_requests = build_poland_sejm_print_requests(
        PLSejmPrintRef(term=10, number=1234),
        attachment_file_names=("bill.pdf",),
    )
    assert print_requests[-1].kind is PLSourceStackRequestKind.SEJM_ATTACHMENT
    assert print_requests[-1].required is False

    isap = build_poland_isap_request(
        publication_id="DU/2020/1280",
        locator="https://isap.sejm.gov.pl/act/DU/2020/1280",
    )
    assert isap.authority_status.startswith("keeper_comparison")
    assert isap.to_jsonable()["replay_authorized"] is False


def test_external_source_stack_requests_require_explicit_locators() -> None:
    tk = build_poland_ppiop_tk_request(
        source_id="TK-K-1/24",
        locator="https://ppiop.rcl.gov.pl/judgment/TK-K-1/24",
    )
    rpl = build_poland_rpl_request(
        source_id="RPL-123",
        locator="https://legislacja.rcl.gov.pl/projekt/123",
    )
    eu = build_poland_eu_relation_request(
        source_id="DU/2020/1280",
        locator="https://api.sejm.gov.pl/eli/acts/DU/2020/1280/references",
    )

    assert tk.kind is PLSourceStackRequestKind.PPI_OP_TK
    assert rpl.kind is PLSourceStackRequestKind.RPL_DOCUMENT
    assert eu.kind is PLSourceStackRequestKind.EU_RELATION
    assert all(item.replay_authorized is False for item in (tk, rpl, eu))


def test_source_stack_request_rejects_lane_kind_crossing() -> None:
    from lawvm.poland.source_stack import PLSourceStackRequest

    with pytest.raises(ValueError, match="does not belong to its lane"):
        PLSourceStackRequest(
            lane=PLSourceStackLane.RPL,
            kind=PLSourceStackRequestKind.EU_RELATION,
            request_id="bad-lane-kind",
            locator="https://example.test/bad",
            source_id="bad",
            media_type="text/html",
            required=False,
            authority_status="evidence-only",
        )


def test_sejm_term_page_requests_keep_pagination_in_identity_and_locator() -> None:
    requests = build_poland_sejm_term_page_requests(10, offset=501, limit=500)

    assert requests[0].locator.endswith("/prints?offset=501&limit=500")
    assert requests[1].locator.endswith("/processes?offset=501&limit=500")
    assert "offset=501&limit=500" in requests[0].request_id
    assert "offset=501&limit=500" in requests[1].source_id
def test_eu_relation_projection_keeps_exact_category_and_no_replay_authority() -> None:
    payload = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    payload["references"] = {
        "Dyrektywy UE": [{"id": "32018L1972", "date": "2020-01-01"}],
        "Akty zmieniające": [{"id": "DU/2000/718"}],
    }
    metadata = parse_poland_act_metadata_bytes(json.dumps(payload).encode("utf-8"))

    rows = discover_poland_eu_relations((metadata,))

    assert PL_EU_RELATION_CATEGORIES
    assert len(rows) == 1
    assert rows[0].eu_identifier == "32018L1972"
    assert rows[0].relation_category == "Dyrektywy UE"
    assert rows[0].replay_authorized is False
