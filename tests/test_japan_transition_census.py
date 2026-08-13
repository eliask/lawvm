"""Edge-qualified Japan census tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import cast

import pytest

from lawvm.japan.transition_census import (
    JPQualificationMatrix,
    JPTransitionEdge,
    build_japan_qualification_matrix,
    build_japan_transition_census,
    stream_japan_transition_census,
    write_japan_qualification_matrix,
)
from lawvm.japan.source_bundle import (
    JPSourceBundle,
    JPSourceCorrectionReceipt,
    JPSourceManifestation,
)


class Archive:
    def __init__(self, items: dict[str, bytes]) -> None:
        self.items = items

    def get(self, locator: str) -> bytes | None:
        return self.items.get(locator)

    def locators(self, pattern: str = "%") -> list[str]:
        if pattern == "jp://law/%/history.json":
            return [key for key in self.items if key.endswith("/history.json")]
        if pattern == "jp://law/%/revision/%.xml":
            return [key for key in self.items if "/revision/" in key and key.endswith(".xml")]
        if pattern == "jp://law/%/revision/%/attachments.zip":
            return [key for key in self.items if key.endswith("/attachments.zip")]
        if pattern == "jp://law/%/revision/%/attachment/%":
            return [key for key in self.items if "/attachment/" in key]
        if pattern == "jp://source/house/act/%/record.json":
            return [key for key in self.items if key.startswith("jp://source/house/") and key.endswith("/record.json")]
        return list(self.items)


def _history(revisions: list[dict[str, object]]) -> bytes:
    payload = {
        "law_info": {
            "law_id": "401AC0000000001",
            "law_num": "令和六年法律第一号",
            "law_type": "Act",
            "promulgation_date": "2022-01-01",
        },
        "revisions": revisions,
    }
    return json.dumps(payload, ensure_ascii=False).encode()


def _revision(revision_id: str, **extra: object) -> dict[str, object]:
    return {
        "law_revision_id": revision_id,
        "law_type": "Act",
        "law_title": "試験法",
        "amendment_law_id": revision_id.rsplit("_", 1)[1],
        "amendment_law_num": "令和六年法律第一号",
        "amendment_law_title": "試験法の一部を改正する法律",
        "amendment_enforcement_date": revision_id.split("_", 2)[1][:4] + "-01-01",
        **extra,
    }


def test_edge_census_refuses_same_date_precedence_and_accounts_sources() -> None:
    post = "401AC0000000001_20240101_506AC0000000003"
    pre = "401AC0000000001_20230101_505AC0000000002"
    same_a = "401AC0000000001_20220101_504AC0000000001"
    same_b = "401AC0000000001_20220101_504AC0000000002"
    post_locator = f"jp://law/401AC0000000001/revision/{post}.xml"
    pre_locator = f"jp://law/401AC0000000001/revision/{pre}.xml"
    house_record = "jp://source/house/act/test/record.json"
    house_text = "jp://source/house/act/test/text.html"
    attachment_zip = f"jp://law/401AC0000000001/revision/{post}/attachments.zip"
    attachment_member = f"jp://law/401AC0000000001/revision/{post}/attachment/a.pdf"
    items = {
        "jp://law/401AC0000000001/history.json": _history(
            [_revision(post), _revision(pre), _revision(same_a), _revision(same_b)]
        ),
        post_locator: b"<Law revision='post' />",
        pre_locator: b"<Law revision='pre' />",
        house_record: json.dumps(
            {"law_number": "令和六年法律第一号", "text_locator": house_text},
            ensure_ascii=False,
        ).encode(),
        house_text: b"enacted",
        attachment_zip: b"zip",
        attachment_member: b"pdf",
    }

    summary = build_japan_transition_census(Archive(items))

    assert summary.history_count == 1
    assert summary.revision_row_count == 4
    assert len(summary.edges) == summary.revision_row_count
    assert summary.malformed_history_count == 0
    assert summary.qualification_counts["same_date_order_unresolved"] == 3

    edge = next(item for item in summary.edges if item.post_revision_id == post)
    assert edge.pre_revision_id == pre
    assert edge.has_adjacent_checkpoint_pair
    assert edge.qualification_disposition == "source_backed_candidate"
    assert edge.replay_qualification == "blocked_temporal_proof"
    assert not edge.replay_authorized
    assert edge.source_disposition == "house_enacted_act_text"
    assert edge.house_enacted_text_available
    assert edge.attachment_zip_available
    assert edge.attachment_member_count == 1
    assert edge.source_search.terminal_disposition.startswith("preview_source_profile:")
    assert edge.source_search.undeclared_lanes == ()
    assert edge.source_search.complete is False
    assert {
        "egov_post_checkpoint",
        "egov_pre_checkpoint",
        "house_enacted_act",
        "attachments",
    } <= set(edge.source_search.unresolved_lanes)
    assert set(edge.source_search.unqueried_lanes) == {
        "egov_amender_history",
        "gazette",
        "ndl",
        "archives",
        "issuing_authority",
    }
    assert len(edge.source_search.attempts) == 9
    assert {item.lane for item in edge.source_search.attempts} >= {
        "gazette",
        "ndl",
        "archives",
        "issuing_authority",
    }
    assert all(
        item.disposition == "not_queried"
        for item in edge.source_search.attempts
        if item.lane in {"gazette", "ndl", "archives", "issuing_authority"}
    )
    assert edge.source_bundle.edge_id == edge.edge_id
    assert edge.source_bundle.attachment_count == 1
    assert edge.source_bundle.correction_accounted is False
    assert edge.source_bundle.correction_status == "not_queried"
    assert len(edge.source_bundle.correction_receipts) == 1
    assert edge.source_bundle.correction_receipts[0].disposition == "not_queried"
    bundle_projection = edge.source_bundle.as_dict()
    correction_receipts = cast(
        list[dict[str, object]], bundle_projection["correction_receipts"]
    )
    assert correction_receipts[0]["lane"] == "gazette_correction"
    assert {
        manifestation.role for manifestation in edge.source_bundle.manifestations
    } >= {
        "egov_pre_checkpoint",
        "egov_post_checkpoint",
        "house_enacted_act_record",
        "house_enacted_act_text",
        "egov_attachment_zip",
    }
    assert all(
        not manifestation.admitted
        for manifestation in edge.source_bundle.manifestations
    )
    edge_projection = edge.as_dict()
    projected_bundle = cast(dict[str, object], edge_projection["source_bundle"])
    assert projected_bundle["replay_authorized"] is not True
    assert edge.pre_checkpoint_digest == hashlib.sha256(items[pre_locator]).hexdigest()
    assert edge.post_checkpoint_digest == hashlib.sha256(items[post_locator]).hexdigest()
    assert edge.target_work_identity is not None
    assert edge.target_work_identity.canonical_id == "jp:egov:401AC0000000001"
    assert edge.amendment_work_crosswalk is not None
    assert edge.amendment_work_crosswalk.canonical.canonical_id == (
        "jp:egov:506AC0000000003"
    )
    assert edge.amendment_work_crosswalk.status in {"consistent", "incomplete"}
    assert {receipt.lane for receipt in edge.source_lanes} == {
        "egov_pre_checkpoint",
        "egov_post_checkpoint",
        "egov_amender_history",
        "house_enacted_act",
        "attachments",
    }

    unresolved = [
        item for item in summary.edges if item.qualification_disposition == "same_date_order_unresolved"
    ]
    assert len(unresolved) == 3
    assert next(item for item in unresolved if item.post_revision_id == pre).pre_revision_id is None
    assert all(item.qualification_disposition == "same_date_order_unresolved" for item in unresolved)


def test_edge_census_does_not_call_a_single_nonbaseline_row_an_original() -> None:
    revision = "401AC0000000001_20240101_506AC0000000003"
    summary = build_japan_transition_census(
        Archive(
            {
                "jp://law/401AC0000000001/history.json": _history([_revision(revision)]),
            }
        )
    )
    edge = summary.edges[0]
    assert edge.pre_revision_id is None
    assert edge.initial_state_kind == "history_prefix_unresolved"
    assert edge.qualification_disposition == "predecessor_missing"


def test_edge_census_scope_cap_preserves_omitted_edge_account() -> None:
    first = "401AC0000000001_20240101_506AC0000000003"
    second = "401AC0000000001_20230101_505AC0000000002"
    summary = build_japan_transition_census(
        Archive(
            {
                "jp://law/401AC0000000001/history.json": _history(
                    [_revision(first), _revision(second)]
                )
            }
        ),
        max_edges=1,
    )
    assert len(summary.edges) == 1
    assert summary.total_edge_count == 2
    assert summary.omitted_edge_count == 1
    assert summary.scope_cap == 1


def test_streaming_edge_census_matches_prefix_and_conserves_omitted_edges() -> None:
    first = "401AC0000000001_20240101_506AC0000000003"
    second = "401AC0000000001_20230101_505AC0000000002"
    archive = Archive(
        {
            "jp://law/401AC0000000001/history.json": _history(
                [_revision(first), _revision(second)]
            )
        }
    )
    emitted: list[JPTransitionEdge] = []
    stream = stream_japan_transition_census(
        archive,
        max_edges=1,
        emit_edge=emitted.append,
    )
    materialized = build_japan_transition_census(archive, max_edges=1)

    assert len(emitted) == 1
    assert emitted[0].edge_id == materialized.edges[0].edge_id
    assert stream.emitted_edge_count == 1
    assert stream.total_edge_count == 2
    assert stream.omitted_edge_count == 1
    assert stream.history_count == materialized.history_count
    assert stream.revision_row_count == materialized.revision_row_count


def test_edge_census_retains_malformed_history_as_typed_residual() -> None:
    locator = "jp://law/401AC0000000001/history.json"
    summary = build_japan_transition_census(Archive({locator: b"not-json"}))

    assert summary.history_count == 1
    assert summary.revision_row_count == 0
    assert summary.malformed_history_count == 1
    assert summary.edges == ()
    assert len(summary.residuals) == 1
    assert summary.residuals[0].kind == "japan_edge_history_parse_unresolved"
    assert summary.residuals[0].source_unit_id == locator
    assert summary.as_dict()["history_account_status"] == "residuals_present"


def test_qualification_matrix_is_capped_and_retains_typed_edge_witnesses() -> None:
    revisions = [
        _revision(
            f"401AC0000000001_{year}0101_506AC00000000{index:02d}"
        )
        for index, year in enumerate(("2024", "2023", "2022", "2021"), start=1)
    ]
    summary = build_japan_transition_census(
        Archive({"jp://law/401AC0000000001/history.json": _history(revisions)})
    )
    matrix = build_japan_qualification_matrix(summary, limit=3)
    assert len(matrix.rows) == 3
    assert matrix.total_edge_count == 4
    assert matrix.omitted_edge_count == 1
    assert matrix.limit == 3
    assert matrix.rows[0].source_search.attempts
    assert matrix.as_dict()["selection_rule"] == "japan_qualification_round_robin_v1"
    assert str(matrix.as_dict()["projection_hash"]).startswith("sha256:")
    assert matrix.as_dict()["replay_authorized"] is False


def test_qualification_matrix_export_is_reprojectable_and_byte_stable(tmp_path: Path) -> None:
    revision = "401AC0000000001_20240101_506AC0000000003"
    summary = build_japan_transition_census(
        Archive({"jp://law/401AC0000000001/history.json": _history([_revision(revision)])})
    )
    matrix = build_japan_qualification_matrix(summary, limit=1)

    first = write_japan_qualification_matrix(matrix, tmp_path / "one.json")
    second = write_japan_qualification_matrix(matrix, tmp_path / "two.json")
    first_bytes = (tmp_path / "one.json").read_bytes()
    second_bytes = (tmp_path / "two.json").read_bytes()

    assert first_bytes == second_bytes
    assert json.loads(first_bytes) == matrix.as_dict()
    assert first.content_digest == second.content_digest
    assert first.projection_hash == second.projection_hash == matrix.as_dict()["projection_hash"]
    assert first.byte_count == len(first_bytes)
    assert first.row_count == 1
    assert first.replay_authorized is False


def test_qualification_matrix_rejects_duplicate_edge_identity() -> None:
    revision = "401AC0000000001_20240101_506AC0000000003"
    summary = build_japan_transition_census(
        Archive({"jp://law/401AC0000000001/history.json": _history([_revision(revision)])})
    )
    edge = summary.edges[0]
    with pytest.raises(ValueError, match="unique edge IDs"):
        JPQualificationMatrix(
            rows=(edge, edge),
            total_edge_count=2,
            omitted_edge_count=0,
            limit=2,
            strata_counts=(("duplicate", 2),),
        )


def test_source_bundle_preserves_correction_and_duplicate_receipts() -> None:
    manifestation = JPSourceManifestation(
        role="gazette",
        lane="gazette",
        locator="jp://gazette/act.html",
        digest="sha256:act",
        artifact_id="gazette:act",
    )
    bundle = JPSourceBundle(
        edge_id="jp-edge:receipts",
        manifestations=(manifestation, manifestation),
        correction_count=1,
        correction_accounted=True,
        correction_receipts=(
            JPSourceCorrectionReceipt(
                lane="gazette_correction",
                query="令和六年法律第一号",
                disposition="none_found",
                detail="official correction search closed with no candidate",
            ),
        ),
    )

    assert bundle.duplicate_manifestation_keys == (
        ("gazette", "jp://gazette/act.html", "sha256:act"),
    )
    projection = bundle.as_dict()
    correction_receipts = cast(
        list[dict[str, object]], projection["correction_receipts"]
    )
    assert correction_receipts[0]["disposition"] == "none_found"
    assert projection["duplicate_manifestation_keys"]
