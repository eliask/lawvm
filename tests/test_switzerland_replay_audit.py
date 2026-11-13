from pathlib import Path

import pytest

from lawvm.switzerland.acquisition import resolve_ch_farchive_path
from lawvm.switzerland.agreement import CHAgreementRelation
from lawvm.switzerland.replay_audit import (
    CHReplayAuditStatus,
    audit_source_complete_fixture,
)
from tests._switzerland_test_support import archive_has_fixture_artifacts

_FIXTURE = Path(
    "jurisdictions/switzerland/fixtures/ch_oc_2025_178_cc_1984_1122_art61_20250401.json"
)
_CH_ARCHIVE = resolve_ch_farchive_path()[0]

pytestmark = pytest.mark.skipif(
    not archive_has_fixture_artifacts(_CH_ARCHIVE, _FIXTURE),
    reason="verified Swiss source-complete fixture bytes are not present",
)

farchive = pytest.importorskip("farchive")


def test_source_complete_replay_audit_retains_blockers_and_proves_zero_error_replayable() -> None:
    archive = farchive.Farchive(str(_CH_ARCHIVE), readonly=True)
    try:
        report = audit_source_complete_fixture(_FIXTURE, archive)
    finally:
        archive.close()

    assert report.target_group_count == 20
    # The replay denominator is intentionally allowed to grow as a typed
    # source/parser family is closed; pin its conservation and zero-error
    # properties rather than a fragile historical count.
    assert report.replayable_group_count >= 20
    assert report.error_group_count == 0
    assert report.blocked_group_count == report.target_group_count - report.replayable_group_count
    assert report.error_rate == 0.0
    assert report.zero_error_replayable

    repeal = next(row for row in report.rows if row.target_label == "35b")
    assert repeal.status is CHReplayAuditStatus.COMPARED_EXACT
    assert repeal.replay_authorized is False
    assert repeal.authorizes_mutation is False
    assert len(repeal.agreements) == 3
    assert all(agreement.relation is CHAgreementRelation.EXACT for agreement in repeal.agreements)
    assert all(agreement.replay_authorized is False for agreement in repeal.agreements)
    partial = next(row for row in report.rows if row.target_label == "35c")
    assert partial.status is CHReplayAuditStatus.COMPARED_EXACT
    assert all(agreement.relation is CHAgreementRelation.EXACT for agreement in partial.agreements)
    assert all(
        "ch.replay_audit.repeal_marker_shape.v1" in agreement.comparison_rule_ids
        for agreement in partial.agreements
    )
    inserted_paragraph_article = next(row for row in report.rows if row.target_label == "49")
    assert inserted_paragraph_article.status is CHReplayAuditStatus.COMPARED_EXACT
    assert inserted_paragraph_article.residual_ids == ()
    partial_repeal_article = next(row for row in report.rows if row.target_label == "32e")
    assert partial_repeal_article.status is CHReplayAuditStatus.COMPARED_EXACT
    assert partial_repeal_article.residual_ids == ()
    assert all(
        "ch.replay_audit.repealed_paragraph_range_marker.v1"
        in agreement.comparison_rule_ids
        for agreement in partial_repeal_article.agreements
    )
    for inserted_label in ("32ebis", "32eter"):
        inserted = next(row for row in report.rows if row.target_label == inserted_label)
        assert inserted.status is CHReplayAuditStatus.COMPARED_EXACT
        assert inserted.residual_ids == ()
        assert all(
            "ch.replay_audit.insert_target_absent_before.v1"
            in agreement.comparison_rule_ids
            and "ch.replay_audit.inserted_article_num_editorial.v1"
            in agreement.comparison_rule_ids
            for agreement in inserted.agreements
        )
    adjacent_inserted = next(row for row in report.rows if row.target_label == "62a")
    assert adjacent_inserted.status is CHReplayAuditStatus.COMPARED_EXACT
    assert adjacent_inserted.residual_ids == ()
    assert all(
        "ch.replay_audit.insert_target_absent_before.v1" in agreement.comparison_rule_ids
        and "ch.replay_audit.inserted_article_num_editorial.v1" in agreement.comparison_rule_ids
        for agreement in adjacent_inserted.agreements
    )
    selector_article = next(row for row in report.rows if row.target_label == "60")
    assert selector_article.status is CHReplayAuditStatus.COMPARED_EXACT
    assert selector_article.residual_ids == ()
    assert all(
        "ch.replay_audit.editorial_item_label_metadata.v1"
        in agreement.comparison_rule_ids
        for agreement in selector_article.agreements
    )
    language_only = next(row for row in report.rows if row.target_label == "32d")
    assert language_only.status is CHReplayAuditStatus.COMPARED_EXACT
    assert language_only.residual_ids == ()
    local_agreements = tuple(
        agreement
        for agreement in language_only.agreements
        if agreement.expression_id.endswith("@de") or agreement.expression_id.endswith("@fr")
    )
    assert local_agreements
    assert all(
        "ch.replay_audit.language_local_unchanged.v1" in agreement.comparison_rule_ids
        for agreement in local_agreements
    )
    language_only_insert = next(row for row in report.rows if row.target_label == "32dbis")
    assert language_only_insert.status is CHReplayAuditStatus.COMPARED_EXACT
    assert language_only_insert.residual_ids == ()
    scoped_frontier = next(row for row in report.rows if row.target_label == "32c")
    assert scoped_frontier.status is CHReplayAuditStatus.COMPARED_EXACT
    assert scoped_frontier.residual_ids == ()
    assert all(
        "ch.replay_audit.editorial_metadata_only.v1" in agreement.comparison_rule_ids
        for agreement in scoped_frontier.agreements
    )
    article_53 = next(row for row in report.rows if row.target_label == "53")
    assert article_53.status is CHReplayAuditStatus.COMPARED_EXACT
    assert len(article_53.residual_ids) == 3
    assert all(
        residual.startswith(
            "ch.replay_audit.heading_after_article_out_of_scope_receipt.v1:"
        )
        for residual in article_53.residual_ids
    )
    article_53a = next(row for row in report.rows if row.target_label == "53a")
    assert article_53a.status is CHReplayAuditStatus.COMPARED_EXACT
    assert article_53a.residual_ids == ()
    assert all(
        "ch.replay_audit.insert_parent_editorial_metadata.v1"
        in agreement.comparison_rule_ids
        for agreement in article_53a.agreements
    )
    article_61 = next(row for row in report.rows if row.target_label == "61")
    assert article_61.status is CHReplayAuditStatus.COMPARED_EXACT
    assert article_61.residual_ids == ()
    assert all(
        "ch.replay_audit.source_event_ordered_same_target_item.v1"
        in agreement.comparison_rule_ids
        for agreement in article_61.agreements
    )
    assert all(
        "ch.replay_audit.ordered_item_rebase_current_state.v1"
        in agreement.comparison_rule_ids
        for agreement in article_61.agreements
    )
    # The adjacent Article 53 heading clause is retained as a typed scope
    # receipt, so it no longer poisons the Article 53 parser lane.  Article 59
    # is a source-proven same-label rebirth: the former 59 moves to 58a, a
    # section 5 wrapper is inserted, and a new 59 is quoted beneath it.
    article_59 = next(row for row in report.rows if row.target_label == "59")
    assert article_59.status is CHReplayAuditStatus.COMPARED_EXACT
    assert article_59.residual_ids == ()
    assert all(
        "ch.replay_audit.section_rebirth_compound_insert.v1"
        in agreement.comparison_rule_ids
        for agreement in article_59.agreements
    )
    assert not any(
        row.target_label == "61"
        and row.status is CHReplayAuditStatus.BLOCKED_ADMISSION
        for row in report.rows
    )

    projection = report.to_jsonable()
    assert projection["error_rate"] == f"0/{report.replayable_group_count}"
    assert projection["zero_error_replayable"] is True
    assert projection["replay_authorized"] is False
    assert {row.status for row in report.rows} == {CHReplayAuditStatus.COMPARED_EXACT}
    assert all(row.to_jsonable()["status"] == "compared_exact" for row in report.rows)
    assert not hasattr(CHReplayAuditStatus, "REPLAYED_EXACT")
    assert not hasattr(CHReplayAuditStatus, "REPLAYED_DIVERGENT")
