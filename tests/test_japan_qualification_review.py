"""Typed review-account tests for the Japan qualification matrix."""

from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path

import pytest

from lawvm.japan import cli as japan_cli
from lawvm.japan.qualification_review import (
    JPQualificationReview,
    JPQualificationReviewDecision,
    write_japan_qualification_review,
)
from lawvm.japan.transition_census import (
    build_japan_qualification_matrix,
    build_japan_transition_census,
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
            return [
                key
                for key in self.items
                if key.startswith("jp://source/house/") and key.endswith("/record.json")
            ]
        return list(self.items)


def _matrix(limit: int = 2):
    revisions = [
        {
            "law_revision_id": f"401AC0000000001_{year}0101_506AC00000000{index:02d}",
            "law_type": "Act",
            "law_title": "試験法",
            "amendment_law_id": f"506AC00000000{index:02d}",
            "amendment_law_num": "令和六年法律第一号",
            "amendment_law_title": "試験法の一部を改正する法律",
            "amendment_enforcement_date": f"{year}-01-01",
        }
        for index, year in enumerate(("2024", "2023", "2022"), start=1)
    ]
    history = {
        "law_info": {
            "law_id": "401AC0000000001",
            "law_num": "令和六年法律第一号",
            "law_type": "Act",
            "promulgation_date": "2022-01-01",
        },
        "revisions": revisions,
    }
    import json as _json

    summary = build_japan_transition_census(
        Archive({
            "jp://law/401AC0000000001/history.json": _json.dumps(
                history, ensure_ascii=False
            ).encode()
        })
    )
    return build_japan_qualification_matrix(summary, limit=limit)


def test_review_binds_every_retained_row_and_is_non_authorizing(tmp_path: Path) -> None:
    matrix = _matrix()
    decisions = tuple(
        JPQualificationReviewDecision(
            edge_id=row.edge_id,
            disposition=("observed_only" if index == 0 else "manual_frontier"),
            rationale="source lane remains evidence-only",
            reviewer="reviewer:test",
            evidence_ids=(f"evidence:{index}",),
        )
        for index, row in enumerate(matrix.rows)
    )
    review = JPQualificationReview.from_matrix(matrix, decisions)

    assert review.complete
    assert review.replay_authorized is False
    assert review.matrix_edge_ids == tuple(row.edge_id for row in matrix.rows)
    assert review.disposition_counts == {"observed_only": 1, "manual_frontier": 1}
    payload = review.as_dict()
    assert payload["matrix_projection_hash"] == matrix.as_dict()["projection_hash"]
    assert payload["replay_authorized"] is False

    first = write_japan_qualification_review(review, tmp_path / "one.json")
    second = write_japan_qualification_review(review, tmp_path / "two.json")
    assert (tmp_path / "one.json").read_bytes() == (tmp_path / "two.json").read_bytes()
    assert first.content_digest == second.content_digest
    assert json.loads((tmp_path / "one.json").read_bytes()) == payload


def test_review_keeps_unreviewed_rows_explicitly_incomplete() -> None:
    matrix = _matrix(limit=1)
    decision = JPQualificationReviewDecision(
        edge_id=matrix.rows[0].edge_id,
        disposition="unreviewed",
        rationale="awaiting source review",
        reviewer="reviewer:test",
    )
    review = JPQualificationReview.from_matrix(matrix, (decision,))

    assert not review.complete
    assert review.disposition_counts == {"unreviewed": 1}


def test_review_rejects_decision_universe_drift() -> None:
    matrix = _matrix(limit=1)
    decision = JPQualificationReviewDecision(
        edge_id="jp-edge:not-in-matrix",
        disposition="blocked",
        rationale="wrong row must remain visible as a validation error",
        reviewer="reviewer:test",
    )
    with pytest.raises(ValueError, match="decision universe"):
        JPQualificationReview.from_matrix(matrix, (decision,))


def test_review_rejects_matrix_edge_count_drift() -> None:
    matrix = _matrix(limit=1)
    decision = JPQualificationReviewDecision(
        edge_id=matrix.rows[0].edge_id,
        disposition="blocked",
        rationale="reviewed",
        reviewer="reviewer:test",
    )
    with pytest.raises(ValueError, match="matrix_edge_ids"):
        JPQualificationReview(
            matrix_projection_hash=str(matrix.as_dict()["projection_hash"]),
            matrix_edge_ids=(),
            decisions=(decision,),
            matrix_row_count=1,
            matrix_omitted_edge_count=0,
        )


def test_review_cli_requires_and_writes_typed_decisions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    summary = build_japan_transition_census(
        Archive(
            {
                "jp://law/401AC0000000001/history.json": json.dumps(
                    {
                        "law_info": {
                            "law_id": "401AC0000000001",
                            "law_num": "令和六年法律第一号",
                            "law_type": "Act",
                            "promulgation_date": "2022-01-01",
                        },
                        "revisions": [
                            {
                                "law_revision_id": "401AC0000000001_20240101_506AC0000000003",
                                "law_type": "Act",
                                "law_title": "試験法",
                                "amendment_law_id": "506AC0000000003",
                                "amendment_law_num": "令和六年法律第一号",
                                "amendment_law_title": "試験法の一部を改正する法律",
                                "amendment_enforcement_date": "2024-01-01",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ).encode()
            }
        )
    )
    matrix = build_japan_qualification_matrix(summary, limit=1)
    monkeypatch.setattr(japan_cli, "edge_census_japan", lambda *_args: summary)
    decisions_path = tmp_path / "decisions.json"
    decisions_path.write_text(
        json.dumps(
            [
                {
                    "edge_id": matrix.rows[0].edge_id,
                    "disposition": "blocked",
                    "rationale": "awaiting source profile",
                    "reviewer": "reviewer:test",
                    "evidence_ids": ["evidence:test"],
                }
            ]
        ),
        encoding="utf-8",
    )
    output = tmp_path / "review.json"
    japan_cli.main(
        Namespace(
            japan_command="qualification-review",
            dest=None,
            max_edges=None,
            limit=1,
            decisions=str(decisions_path),
            out=str(output),
        )
    )
    projection = json.loads(output.read_bytes())
    printed = json.loads(capsys.readouterr().out)
    assert projection["complete"] is True
    assert projection["replay_authorized"] is False
    assert printed["export_receipt"]["row_count"] == 1
