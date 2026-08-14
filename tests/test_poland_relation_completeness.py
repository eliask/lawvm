from __future__ import annotations

import json
from pathlib import Path

from lawvm.poland.checkpoints import (
    PLCheckpointDisposition,
    PLCheckpointPreambleStatus,
    PLConsolidatedCheckpoint,
    PLConsolidatedCheckpointCandidate,
)
from lawvm.poland.relation_completeness import (
    PLAmendmentCompletenessDisposition,
    PLCheckpointPreambleDisposition,
    build_poland_amendment_completeness,
    build_poland_checkpoint_preamble_report,
)
from lawvm.poland.sources import parse_poland_act_metadata_bytes
from lawvm.poland.sources import PolandActMetadata


_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")
_TARGET = "DU/2000/718"
_AMENDER = "DU/2020/1280"


def _metadata_pair(*, reciprocal: bool = True) -> tuple[PolandActMetadata, ...]:
    amender_payload = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    amender_payload["references"] = {
        "Akty zmienione": [{"id": _TARGET, "date": "2020-07-22", "art": "1"}]
    }
    target_payload = dict(amender_payload)
    target_payload.update(
        {
            "publisher": "DU",
            "year": 2000,
            "pos": 718,
            "ELI": _TARGET,
            "address": "WDU20000000718",
            "title": "target",
            "references": (
                {"Akty zmieniające": [{"id": _AMENDER, "date": "2020-07-22", "art": "1"}]}
                if reciprocal
                else {}
            ),
        }
    )
    return (
        parse_poland_act_metadata_bytes(json.dumps(target_payload).encode("utf-8")),
        parse_poland_act_metadata_bytes(json.dumps(amender_payload).encode("utf-8")),
    )


def _checkpoint(amender_id: str) -> PLConsolidatedCheckpoint:
    candidate = PLConsolidatedCheckpointCandidate(
        notice_publication_id="DU/2024/10",
        target_publication_id=_TARGET,
        notice_publication_date="2024-01-10",
        legal_as_of="2024-01-01",
        notice_metadata_locator="notice",
        notice_html_locator="notice/html",
        notice_pdf_locator="notice/pdf",
        target_present=True,
        disposition=PLCheckpointDisposition.CANDIDATE_PENDING_PREAMBLE,
        rule_id="test",
    )
    return PLConsolidatedCheckpoint(
        candidate=candidate,
        preamble_text="z uwzględnieniem zmian",
        preamble_status=PLCheckpointPreambleStatus.PARSED,
        incorporated_amenders=(amender_id,),
        excluded_source_provisions=(),
        source_span=(0, 20),
        rule_id="test",
    )


def _preamble_checkpoint(*publication_ids: str) -> PLConsolidatedCheckpoint:
    checkpoint = _checkpoint(_AMENDER)
    return PLConsolidatedCheckpoint(
        candidate=checkpoint.candidate,
        preamble_text=checkpoint.preamble_text,
        preamble_status=checkpoint.preamble_status,
        incorporated_amenders=checkpoint.incorporated_amenders,
        preamble_publication_ids=publication_ids,
        excluded_source_provisions=checkpoint.excluded_source_provisions,
        source_span=checkpoint.source_span,
        rule_id=checkpoint.rule_id,
    )


def test_completeness_requires_all_three_surfaces() -> None:
    metadata = _metadata_pair()
    report = build_poland_amendment_completeness(metadata, checkpoints=(_checkpoint(_AMENDER),))

    assert len(report.rows) == 1
    row = report.rows[0]
    assert row.target_declares_amender is True
    assert row.amender_declares_target is True
    assert row.checkpoint_incorporates_amender is True
    assert row.disposition is PLAmendmentCompletenessDisposition.COMPLETE
    assert report.to_jsonable()["replay_authorized"] is False


def test_completeness_retains_relation_and_checkpoint_disagreements() -> None:
    target, amender = _metadata_pair(reciprocal=False)
    no_checkpoint = build_poland_amendment_completeness((target, amender))
    assert no_checkpoint.rows[0].disposition is PLAmendmentCompletenessDisposition.AMENDER_TARGET_NOT_CONFIRMED

    checkpoint_missing_amender = build_poland_amendment_completeness(
        (target, amender), checkpoints=(_checkpoint("DU/2021/99"),)
    )
    assert any(
        row.disposition is PLAmendmentCompletenessDisposition.CHECKPOINT_AMENDER_NOT_IN_ELI_GRAPH
        for row in checkpoint_missing_amender.rows
    )


def test_checkpoint_preamble_reconciliation_requires_exact_graph_join() -> None:
    metadata = _metadata_pair()
    exact = build_poland_checkpoint_preamble_report(
        metadata,
        checkpoints=(_preamble_checkpoint(_AMENDER),),
    )
    assert exact.rows[0].disposition is PLCheckpointPreambleDisposition.EXACT
    assert exact.rows[0].matched_amender_ids == (_AMENDER,)
    assert exact.to_jsonable()["replay_authorized"] is False

    disagreement = build_poland_checkpoint_preamble_report(
        metadata,
        checkpoints=(_preamble_checkpoint("DU/2021/99"),),
    )
    row = disagreement.rows[0]
    assert row.disposition is PLCheckpointPreambleDisposition.BOTH_DISAGREE
    assert row.preamble_ids_not_in_graph == ("DU/2021/99",)
    assert row.eli_amenders_not_in_preamble == (_AMENDER,)
