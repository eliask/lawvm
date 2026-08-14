"""Deterministic, non-authorizing Japan review-pack export tests."""

from __future__ import annotations

from argparse import Namespace
import json
from pathlib import Path
from typing import cast

import pytest

from lawvm.japan.dossier import JPDossierCertificateLeaf, JPTransitionDossier
from lawvm.japan import cli as japan_cli
from lawvm.japan.review_pack import (
    JPQualificationReviewPack,
    write_japan_qualification_review_pack,
)
from lawvm.japan.transition_census import (
    build_japan_qualification_matrix,
    build_japan_transition_census,
)


class _Archive:
    def __init__(self, items: dict[str, bytes]) -> None:
        self.items = items

    def get(self, locator: str) -> bytes | None:
        return self.items.get(locator)

    def locators(self, pattern: str = "%") -> list[str]:
        if pattern == "jp://law/%/history.json":
            return [key for key in self.items if key.endswith("/history.json")]
        if pattern == "jp://law/%/revision/%.xml":
            return [key for key in self.items if key.endswith(".xml")]
        return list(self.items)


def _summary():
    revision_id = "401AC0000000001_20240101_506AC0000000003"
    payload = {
        "law_info": {
            "law_id": "401AC0000000001",
            "law_num": "令和六年法律第一号",
            "law_type": "Act",
            "promulgation_date": "2022-01-01",
        },
        "revisions": [
            {
                "law_revision_id": revision_id,
                "law_type": "Act",
                "law_title": "試験法",
                "amendment_law_id": "506AC0000000003",
                "amendment_law_num": "令和六年法律第一号",
                "amendment_enforcement_date": "2024-01-01",
            }
        ],
    }
    locator = "jp://law/401AC0000000001/history.json"
    summary = build_japan_transition_census(
        _Archive({locator: json.dumps(payload, ensure_ascii=False).encode()})
    )
    return summary


def _matrix():
    return build_japan_qualification_matrix(_summary(), limit=1)


def _leaf(edge_id: str) -> JPDossierCertificateLeaf:
    return JPDossierCertificateLeaf(
        certificate_id=f"jp-cert:{edge_id}",
        edge_id=edge_id,
        source_locator="jp://source/house/test.html",
        source_digest="sha256:house",
        operation_id="unresolved",
        terminal_status="source_candidate_unresolved",
        source_replay_valid=False,
        checkpoint_agreement=None,
        source_search_complete=False,
        temporal_admitted=False,
        receipt_present=False,
        mutation_boundary_status="unavailable",
        observed_audit_status="unavailable",
        residual_kinds=("japan_source_profile_incomplete",),
    )


def test_review_pack_is_stable_and_non_authorizing(tmp_path: Path) -> None:
    matrix = _matrix()
    pack = JPQualificationReviewPack(matrix=matrix, certificate_leaves=(_leaf(matrix.rows[0].edge_id),))
    first = write_japan_qualification_review_pack(pack, tmp_path / "one.json")
    second = write_japan_qualification_review_pack(pack, tmp_path / "two.json")

    assert (tmp_path / "one.json").read_bytes() == (tmp_path / "two.json").read_bytes()
    assert first.artifact_id == second.artifact_id == pack.artifact_id
    assert first.artifact_digest == second.artifact_digest == pack.artifact_digest
    assert first.content_digest == second.content_digest
    assert first.row_count == 1
    assert first.dossier_count == 1
    assert first.replay_authorized is False
    projection = json.loads((tmp_path / "one.json").read_bytes())
    assert projection["schema_version"] == "lawvm.japan.qualification_review_pack.v1"
    assert projection["replay_authorized"] is False
    assert projection["portable_execution_authorization"] is False


def test_review_pack_rejects_a_leaf_outside_the_retained_matrix() -> None:
    matrix = _matrix()
    with pytest.raises(ValueError, match="retained matrix edge"):
        JPQualificationReviewPack(
            matrix=matrix,
            certificate_leaves=(_leaf("jp-edge:not-retained"),),
        )


def test_review_pack_from_dossiers_requires_typed_dossiers() -> None:
    matrix = _matrix()
    with pytest.raises(TypeError, match="JPTransitionDossier"):
        JPQualificationReviewPack.from_dossiers(
            matrix,
            cast(tuple[JPTransitionDossier, ...], (object(),)),
        )


def test_review_pack_cli_writes_the_same_canonical_projection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "cli.json"
    monkeypatch.setattr(japan_cli, "edge_census_japan", lambda *_args: _summary())

    japan_cli.main(
        Namespace(
            japan_command="qualification-review-pack",
            dest=None,
            max_edges=None,
            limit=1,
            out=str(output),
        )
    )

    projection = json.loads(output.read_bytes())
    printed = json.loads(capsys.readouterr().out)
    assert projection["schema_version"] == "lawvm.japan.qualification_review_pack.v1"
    assert printed["export_receipt"]["row_count"] == 1
    assert "export_receipt" not in projection
    assert projection["replay_authorized"] is False
