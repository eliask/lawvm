"""Production-path accounting tests for the Japan replay corpus seam."""

from __future__ import annotations

import hashlib
import json
from argparse import Namespace
from types import SimpleNamespace
from pathlib import Path
import pytest

import lawvm.japan.cli as japan_cli
import lawvm.japan.replay_corpus as replay_corpus
from lawvm.japan.replay_corpus import (
    JPCorpusReplayCase,
    JPReplayShard,
    JPReplayManifestInput,
    JPReplayManifestFileWriteReport,
    JPReplayManifestReport,
    JPReplayCorpusReport,
    JPReplayCorpusFileWriteReport,
    build_japan_replay_case_manifest,
    build_japan_replay_manifest_file,
    iter_japan_replay_manifest_file,
    parse_japan_replay_manifest,
    parse_japan_replay_cases,
    scan_japan_replay_manifest_file,
)
from lawvm.japan.source_bundle import JPSourceBundle, JPSourceManifestation
from lawvm.japan.models import JPRevisionId, revision_xml_locator
from lawvm.japan.sources import open_japan_farchive


class _ClosedArchive:
    def close(self) -> None:
        return None


def _write_manifest(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "schema_version": "lawvm.japan.replay_manifest.v1",
                "rule_id": "japan.replay.manifest_builder.v1",
                "source_complete_case_scope": True,
                "accounting_complete": True,
                "total_case_count": 3,
                "retained_case_count": 3,
                "omitted_case_count": 0,
                "scanned_edge_count": 3,
                "candidate_edge_count": 3,
                "unselected_edge_count": 0,
                "census_total_edge_count": 3,
                "census_omitted_edge_count": 0,
                "residuals": [],
                "cases": [
                    {
                        "case_id": "clean",
                        "house_locator": "jp://house/clean",
                        "revision_id": "pre-clean",
                        "expected_post_revision_id": "post-clean",
                    },
                    {
                        "case_id": "partial",
                        "house_locator": "jp://house/partial",
                        "revision_id": "pre-partial",
                    },
                    {
                        "case_id": "broken",
                        "house_locator": "jp://house/broken",
                        "revision_id": "pre-broken",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )


def test_replay_corpus_conserves_case_errors_and_expected_checkpoint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manifest = tmp_path / "cases.json"
    _write_manifest(manifest)
    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _ClosedArchive())

    def fake_dossier(
        _path: Path | None, house_locator: str, _revision: str, _old_text: str
    ) -> dict[str, object]:
        if house_locator.endswith("clean"):
            return {
                "post_revision_id": "post-clean",
                "source_replay_valid": True,
                "checkpoint_agreement": True,
                "replay": {"applied": True},
                "residuals": [],
                "terminal_status": "replay_landed_candidate",
            }
        if house_locator.endswith("partial"):
            return {
                "source_replay_valid": False,
                "checkpoint_agreement": None,
                "replay": {"applied": True},
                "residuals": ["japan_temporal_source_missing"],
                "terminal_status": "coordinate_only_candidate",
            }
        raise ValueError("missing House source")

    monkeypatch.setattr(japan_cli, "dossier_japan", fake_dossier)
    report = japan_cli.replay_corpus_japan(
        tmp_path / "japan.farchive", manifest, scope_label="test"
    )

    assert report.scope_complete
    assert report.status_counts == {"clean": 1, "partial": 1, "error": 1}
    assert report.clean_count == 1
    assert report.nonclean_count == 2
    assert report.replay_error_rate == pytest.approx(2 / 3)
    assert report.zero_error_rate is False
    assert report.residual_counts["japan_replay_corpus_case_error"] == 1
    assert report.replay_authorized is False


def test_replay_corpus_classifies_named_missing_checkpoint_as_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = JPCorpusReplayCase(
        case_id="missing-pre",
        house_locator="jp://house/missing-pre",
        revision_id="pre-missing",
    )

    def missing_dossier(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise FileNotFoundError(
            "JAPAN_REVISION_XML_MISSING: "
            "jp://law/example/revision/pre-missing.xml"
        )

    monkeypatch.setattr(japan_cli, "dossier_japan", missing_dossier)

    receipt = japan_cli._replay_case_receipt(None, case)

    assert receipt.status == "blocked"
    assert receipt.residual_kinds == ("japan_pre_checkpoint_missing",)
    assert "JAPAN_REVISION_XML_MISSING" in receipt.detail


@pytest.mark.skipif(
    not Path("data/japan.farchive").exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_archived_missing_pre_checkpoint_is_blocked_not_case_error() -> None:
    """The acquisition 404 witness stays a typed source blocker in replay."""

    case = JPCorpusReplayCase(
        case_id=(
            "jp-edge:325AC1000000095:"
            "325AC1000000095_20210611_503AC0000000061->"
            "325AC1000000095_20220413_504AC0000000017:clauses"
        ),
        house_locator=(
            "jp://source/house/act/208%3A%E4%BB%A4%E5%92%8C%E5%9B%9B%E5%B9%B4%E6%B3%95%E5%BE%8B"
            "%E7%AC%AC%E5%8D%81%E4%B8%83%E5%8F%B7%3Ahttps%3A%2F%2Fwww.shugiin.go.jp%2F"
            "internet%2Fitdb_housei.nsf%2Fhtml%2Fhousei%2F20820220413017.htm/text.html"
        ),
        revision_id="325AC1000000095_20210611_503AC0000000061",
        old_text="百分の百二十七・五",
        expected_post_revision_id="325AC1000000095_20220413_504AC0000000017",
        clause_ids=(
            "jpclause:5dd153c5efd473b70f076790",
            "jpclause:1a67e6a9d797740b54721b84",
            "jpclause:209594999011ad4d1a3cf989",
            "jpclause:c3ad105e6cb98179bf88505a",
            "jpclause:f8fca462760752c4210bd7aa",
            "jpclause:2ae8efc7066ffa63236d0e06",
            "jpclause:5af70b6546c71d1f50aae908",
            "jpclause:af89a68eda8739772d7681c9",
        ),
    )

    receipt = japan_cli._replay_case_receipt(Path("data/japan.farchive"), case)

    assert receipt.status == "blocked"
    archive = open_japan_farchive(Path("data/japan.farchive"), readonly=True)
    try:
        pre_checkpoint = archive.get(
            revision_xml_locator(JPRevisionId.parse(case.revision_id))
        )
    finally:
        archive.close()
    if pre_checkpoint is None:
        assert receipt.residual_kinds == ("japan_pre_checkpoint_missing",)
    else:
        # The live acquisition writer may fill a formerly missing checkpoint
        # between test generations.  Preserve the invariant that it remains a
        # typed non-error receipt without pinning a stale source frontier.
        assert "japan_replay_corpus_case_error" not in receipt.residual_kinds


def test_replay_corpus_retains_unrecognised_file_not_found_as_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = JPCorpusReplayCase(
        case_id="unknown-file",
        house_locator="jp://house/unknown-file",
        revision_id="pre-unknown",
    )

    def unknown_failure(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise FileNotFoundError("unexpected internal path")

    monkeypatch.setattr(japan_cli, "dossier_japan", unknown_failure)

    receipt = japan_cli._replay_case_receipt(None, case)

    assert receipt.status == "error"
    assert receipt.residual_kinds == ("japan_replay_corpus_case_error",)
    assert "unexpected internal path" in receipt.detail


def test_replay_corpus_scope_cap_is_not_zero_error_claim(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manifest = tmp_path / "cases.json"
    _write_manifest(manifest)
    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _ClosedArchive())
    monkeypatch.setattr(
        japan_cli,
        "dossier_japan",
        lambda *_args: {
            "post_revision_id": "post-clean",
            "source_replay_valid": True,
            "checkpoint_agreement": True,
            "replay": {"applied": True},
            "residuals": [],
        },
    )

    report = japan_cli.replay_corpus_japan(
        tmp_path / "japan.farchive", manifest, max_cases=1
    )

    assert report.omitted_case_count == 2
    assert report.scope_complete is False
    assert report.zero_error_rate is False


def test_replay_corpus_shard_selects_manifest_ordinals_without_claiming_scope(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manifest = tmp_path / "cases.json"
    _write_manifest(manifest)
    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _ClosedArchive())
    monkeypatch.setattr(
        japan_cli,
        "dossier_japan",
        lambda _path, house_locator, _revision, _old_text: {
            "source_replay_valid": True,
            "checkpoint_agreement": True,
            "replay": {"applied": True},
            "residuals": [],
            "post_revision_id": (
                "post-clean" if house_locator.endswith("clean") else ""
            ),
        },
    )

    report = japan_cli.replay_corpus_japan(
        tmp_path / "japan.farchive",
        manifest,
        scope_label="shard-test",
        shard=JPReplayShard(index=1, count=2),
    )

    assert [item.case.case_id for item in report.receipts] == ["partial"]
    assert len(report.receipts) == 1
    assert report.omitted_case_count == 2
    assert report.scope_complete is False
    assert report.shard_index == 1
    assert report.shard_count == 2


def test_replay_shard_house_partition_is_stable_for_same_source() -> None:
    shard = JPReplayShard(index=1, count=3, partition="house_locator")
    first = JPCorpusReplayCase(
        case_id="a", house_locator="jp://house/shared", revision_id="pre-a"
    )
    second = JPCorpusReplayCase(
        case_id="b", house_locator="jp://house/shared", revision_id="pre-b"
    )
    assert shard.owns_case(first, 0) == shard.owns_case(second, 999)


def test_streaming_replay_writer_conserves_receipts_and_digest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manifest = tmp_path / "cases.json"
    output = tmp_path / "replay.json"
    _write_manifest(manifest)
    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _ClosedArchive())

    def fake_dossier(
        _path: Path | None, house_locator: str, _revision: str, _old_text: str
    ) -> dict[str, object]:
        if house_locator.endswith("clean"):
            return {
                "post_revision_id": "post-clean",
                "source_replay_valid": True,
                "checkpoint_agreement": True,
                "replay": {"applied": True},
                "residuals": [],
            }
        if house_locator.endswith("partial"):
            return {
                "source_replay_valid": False,
                "checkpoint_agreement": None,
                "replay": {"applied": True},
                "residuals": ["japan_temporal_source_missing"],
            }
        raise ValueError("missing House source")

    monkeypatch.setattr(japan_cli, "dossier_japan", fake_dossier)
    report = japan_cli.replay_corpus_japan_file(
        tmp_path / "japan.farchive",
        manifest,
        output,
        scope_label="streamed-test",
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert isinstance(report, JPReplayCorpusFileWriteReport)
    assert report.scope_complete is True
    assert report.status_counts_dict == {"clean": 1, "partial": 1, "error": 1}
    assert report.zero_error_rate is False
    assert payload["receipt_count"] == 3
    assert len(payload["receipts"]) == 3
    digest = hashlib.sha256()
    for receipt in payload["receipts"]:
        digest.update(
            json.dumps(
                receipt,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            + b"\n"
        )
    assert payload["receipt_sha256"] == digest.hexdigest()
    assert payload["receipt_sha256"] == report.receipt_sha256
    assert payload["manifest_residual_sha256"] == scan_japan_replay_manifest_file(
        manifest
    ).residual_sha256


def test_streaming_replay_writer_scope_cap_is_not_complete(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manifest = tmp_path / "cases.json"
    output = tmp_path / "replay-capped.json"
    _write_manifest(manifest)
    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _ClosedArchive())
    monkeypatch.setattr(
        japan_cli,
        "dossier_japan",
        lambda *_args: {
            "source_replay_valid": True,
            "checkpoint_agreement": True,
            "replay": {"applied": True},
            "residuals": [],
        },
    )

    report = japan_cli.replay_corpus_japan_file(
        tmp_path / "japan.farchive",
        manifest,
        output,
        max_cases=1,
    )

    assert report.retained_case_count == 1
    assert report.omitted_case_count == 2
    assert report.scope_complete is False
    assert report.zero_error_rate is False


def test_streaming_replay_writer_shard_conserves_only_owned_receipts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manifest = tmp_path / "cases.json"
    output = tmp_path / "replay-shard.json"
    _write_manifest(manifest)
    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _ClosedArchive())

    def fake_dossier(
        _path: Path | None, house_locator: str, _revision: str, _old_text: str
    ) -> dict[str, object]:
        if house_locator.endswith("clean"):
            return {
                "post_revision_id": "post-clean",
                "source_replay_valid": True,
                "checkpoint_agreement": True,
                "replay": {"applied": True},
                "residuals": [],
            }
        raise ValueError("missing House source")

    monkeypatch.setattr(japan_cli, "dossier_japan", fake_dossier)
    report = japan_cli.replay_corpus_japan_file(
        tmp_path / "japan.farchive",
        manifest,
        output,
        scope_label="streamed-shard-test",
        shard=JPReplayShard(index=0, count=2),
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert [item["case_id"] for item in payload["receipts"]] == ["clean", "broken"]
    assert report.receipt_count == 2
    assert report.omitted_case_count == 1
    assert report.scope_complete is False
    assert report.shard_index == 0
    assert report.shard_count == 2


def test_bare_case_list_cannot_claim_source_complete_zero_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manifest = tmp_path / "bare-cases.json"
    manifest.write_text(
        json.dumps(
            [
                {
                    "case_id": "clean",
                    "house_locator": "jp://house/clean",
                    "revision_id": "pre-clean",
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _ClosedArchive())
    monkeypatch.setattr(
        japan_cli,
        "dossier_japan",
        lambda *_args: {
            "source_replay_valid": True,
            "checkpoint_agreement": True,
            "replay": {"applied": True},
            "residuals": [],
        },
    )

    report = japan_cli.replay_corpus_japan(
        tmp_path / "japan.farchive", manifest, scope_label="bare-selection"
    )

    assert report.source_scope_complete is False
    assert report.scope_complete is False
    assert report.replay_error_rate == 0.0
    assert report.zero_error_rate is False


def test_typed_manifest_input_defaults_scope_incomplete() -> None:
    case = JPCorpusReplayCase(
        case_id="clean",
        house_locator="jp://house/clean",
        revision_id="pre-clean",
    )
    manifest = JPReplayManifestInput(cases=(case,), total_case_count=1)

    assert manifest.source_scope_complete is False


def test_scope_complete_flag_without_builder_receipt_is_rejected() -> None:
    with pytest.raises(ValueError, match="requires the replay manifest builder schema"):
        parse_japan_replay_manifest(
            {
                "source_complete_case_scope": True,
                "cases": [
                    {
                        "case_id": "clean",
                        "house_locator": "jp://house/clean",
                        "revision_id": "pre-clean",
                    }
                ],
            }
        )


def test_replay_corpus_preserves_builder_scope_metadata(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manifest = tmp_path / "builder-manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": "lawvm.japan.replay_manifest.v1",
                "cases": [
                    {
                        "case_id": "x",
                        "house_locator": "jp://house/x",
                        "revision_id": "pre",
                    }
                ],
                "total_case_count": 2,
                "retained_case_count": 1,
                "omitted_case_count": 1,
                "case_scope_limit": 1,
                "source_complete_case_scope": False,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _ClosedArchive())
    monkeypatch.setattr(
        japan_cli,
        "dossier_japan",
        lambda *_args: {
            "post_revision_id": "post",
            "source_replay_valid": True,
            "checkpoint_agreement": True,
            "replay": {"applied": True},
            "residuals": [],
        },
    )

    report = japan_cli.replay_corpus_japan(
        tmp_path / "japan.farchive", manifest
    )

    assert report.total_case_count == 2
    assert report.omitted_case_count == 1
    assert report.source_scope_complete is False
    assert report.scope_complete is False
    assert report.zero_error_rate is False


def test_streaming_manifest_scan_preserves_scope_and_case_identity(
    tmp_path: Path,
) -> None:
    manifest = tmp_path / "streamed-manifest.json"
    _write_manifest(manifest)

    scan = scan_japan_replay_manifest_file(manifest)
    assert scan.top_level_kind == "object"
    assert scan.case_count == 3
    assert scan.total_case_count == 3
    assert scan.retained_case_count == 3
    assert scan.omitted_case_count == 0
    assert scan.residuals_present is True
    assert scan.residual_count == 0
    assert scan.source_scope_complete is True

    cases = tuple(iter_japan_replay_manifest_file(manifest))
    assert tuple(item.case_id for item in cases) == ("clean", "partial", "broken")


def test_streaming_source_complete_manifest_requires_residual_array(
    tmp_path: Path,
) -> None:
    manifest = tmp_path / "missing-residual-ledger.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": "lawvm.japan.replay_manifest.v1",
                "rule_id": "japan.replay.manifest_builder.v1",
                "source_complete_case_scope": True,
                "accounting_complete": True,
                "total_case_count": 1,
                "retained_case_count": 1,
                "omitted_case_count": 0,
                "scanned_edge_count": 1,
                "candidate_edge_count": 1,
                "unselected_edge_count": 0,
                "census_total_edge_count": 1,
                "census_omitted_edge_count": 0,
                "cases": [
                    {
                        "case_id": "x",
                        "house_locator": "jp://house/x",
                        "revision_id": "pre",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="requires the builder residual list"):
        scan_japan_replay_manifest_file(manifest)


def test_replay_corpus_reader_guard_is_before_case_work(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manifest = tmp_path / "cases.json"
    _write_manifest(manifest)
    marker = {"dossier_called": False}

    def blocked(_path: Path | None) -> _ClosedArchive:
        raise RuntimeError("JAPAN_ARCHIVE_ACTIVE")

    def unexpected_dossier(*_args: object) -> dict[str, object]:
        marker["dossier_called"] = True
        return {}

    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", blocked)
    monkeypatch.setattr(japan_cli, "dossier_japan", unexpected_dossier)
    with pytest.raises(RuntimeError, match="JAPAN_ARCHIVE_ACTIVE"):
        japan_cli.replay_corpus_japan(tmp_path / "japan.farchive", manifest)
    assert marker["dossier_called"] is False


def test_replay_corpus_cli_strict_gate_is_live(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    report = JPReplayCorpusReport(
        scope_label="test",
        receipts=(),
        total_case_count=0,
    )
    monkeypatch.setattr(japan_cli, "replay_corpus_japan", lambda *_args, **_kwargs: report)
    with pytest.raises(SystemExit, match="1"):
        japan_cli.main(
            Namespace(
                japan_command="replay-corpus",
                dest=None,
                manifest="cases.json",
                max_cases=None,
                scope_label="test",
                out=None,
                strict=True,
            )
        )
    payload = json.loads(capsys.readouterr().out)
    assert payload["rule_id"] == "japan.replay.corpus_account.v1"
    assert payload["zero_error_rate"] is False


def test_replay_case_manifest_parser_rejects_unknown_keys() -> None:
    with pytest.raises(ValueError, match="invalid keys"):
        parse_japan_replay_cases(
            [
                {
                    "case_id": "x",
                    "house_locator": "jp://house/x",
                    "revision_id": "pre",
                    "unexpected": True,
                }
            ]
        )


def test_replay_case_carrier_is_typed_and_non_authorizing() -> None:
    case = JPCorpusReplayCase(
        case_id="x", house_locator="jp://house/x", revision_id="pre"
    )
    assert case.as_dict()["case_id"] == "x"


def test_replay_case_recovers_clause_identity_from_legacy_case_id() -> None:
    case = JPCorpusReplayCase(
        case_id="edge:clause:jpclause:abc",
        house_locator="jp://house/x",
        revision_id="pre",
        old_text="旧",
    )

    assert case.clause_id == "jpclause:abc"
    assert case.as_dict()["clause_id"] == "jpclause:abc"


def test_build_replay_manifest_expands_parser_owned_exact_quote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    house_locator = "jp://source/house/act/test/text.html"
    edge_id = "jp-edge:test:pre->post"
    manifestation = JPSourceManifestation(
        role="house_enacted_act_text",
        lane="house",
        locator=house_locator,
        digest="house-digest",
        artifact_id=house_locator,
    )
    edge = SimpleNamespace(
        edge_id=edge_id,
        target_law_num="",
        pre_revision_id="401AC0000000001_20230101_505AC0000000002",
        post_revision_id="401AC0000000001_20240101_506AC0000000003",
        source_bundle=JPSourceBundle(
            edge_id=edge_id,
            manifestations=(manifestation,),
        ),
    )
    census = SimpleNamespace(
        edges=(edge,),
        residuals=(),
        total_edge_count=1,
        omitted_edge_count=0,
    )

    class Archive:
        def get(self, locator: str) -> bytes | None:
            if locator == house_locator:
                return (
                    "<html><body><p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
                    "</body></html>"
                ).encode()
            return None

        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return [house_locator]

    monkeypatch.setattr(
        replay_corpus,
        "build_japan_transition_census",
        lambda _archive, max_edges=None: census,
    )
    report = build_japan_replay_case_manifest(Archive())

    assert report.accounting_complete
    assert report.source_complete_case_scope
    assert report.candidate_edge_count == 1
    assert report.unselected_edge_count == 0
    assert len(report.cases) == 1
    assert report.cases[0].old_text == "旧文言"
    assert report.cases[0].expected_post_revision_id == edge.post_revision_id
    assert report.replay_authorized is False
    parsed = parse_japan_replay_manifest(report.as_dict())
    assert parsed.source_scope_complete is True


def test_streaming_manifest_writer_roundtrips_digest_bound_source_receipt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    house_locator = "jp://source/house/act/test/streamed.html"
    edge_id = "jp-edge:streamed:pre->post"
    manifestation = JPSourceManifestation(
        role="house_enacted_act_text",
        lane="house",
        locator=house_locator,
        digest="house-digest",
        artifact_id=house_locator,
    )
    edge = SimpleNamespace(
        edge_id=edge_id,
        target_law_num="",
        pre_revision_id="401AC0000000001_20230101_505AC0000000002",
        post_revision_id="401AC0000000001_20240101_506AC0000000003",
        source_bundle=JPSourceBundle(
            edge_id=edge_id,
            manifestations=(manifestation,),
        ),
    )
    census = SimpleNamespace(
        edges=(edge,),
        residuals=(),
        total_edge_count=1,
        omitted_edge_count=0,
    )

    class Archive:
        def get(self, locator: str) -> bytes | None:
            if locator == house_locator:
                return (
                    "<html><body><p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
                    "</body></html>"
                ).encode()
            return None

        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return [house_locator]

    monkeypatch.setattr(
        replay_corpus,
        "build_japan_transition_census",
        lambda _archive, max_edges=None: census,
    )
    output = tmp_path / "streamed.json"
    report = build_japan_replay_manifest_file(Archive(), output)

    assert report.accounting_complete is True
    assert report.source_complete_case_scope is True
    assert report.retained_case_count == 1
    assert report.residual_count == 0
    scan = scan_japan_replay_manifest_file(output)
    assert scan.source_scope_complete is True
    assert scan.residual_sha256 == report.residual_sha256
    assert tuple(iter_japan_replay_manifest_file(output))[0].case_id.endswith(
        ":clauses"
    )

    tampered = json.loads(output.read_text(encoding="utf-8"))
    tampered["residual_sha256"] = "f" * 64
    output.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="residual_sha256"):
        scan_japan_replay_manifest_file(output)


def test_build_replay_manifest_scopes_quotes_to_edge_target_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A multi-work House Act cannot cross-feed quotes between edge rows."""

    house_locator = "jp://source/house/act/test/multi-work.html"
    edge_id = "jp-edge:target-scope:pre->post"
    manifestation = JPSourceManifestation(
        role="house_enacted_act_text",
        lane="house",
        locator=house_locator,
        digest="house-digest",
        artifact_id=house_locator,
    )
    edge = SimpleNamespace(
        edge_id=edge_id,
        target_law_num="昭和二十四年法律第百八十三号",
        pre_revision_id="401AC0000000001_20230101_505AC0000000002",
        post_revision_id="401AC0000000001_20240101_506AC0000000003",
        source_bundle=JPSourceBundle(
            edge_id=edge_id,
            manifestations=(manifestation,),
        ),
    )
    census = SimpleNamespace(
        edges=(edge,),
        residuals=(),
        total_edge_count=1,
        omitted_edge_count=0,
    )

    class Archive:
        def get(self, locator: str) -> bytes | None:
            if locator == house_locator:
                return (
                    "<html><body>"
                    "<p>第六条　甲法（昭和二十四年法律第百八十三号）の一部を"
                    "次のように改正する。</p>"
                    "<p>第五条第五号中「旧一」を「新一」に改める。</p>"
                    "<p>第七条　乙法（昭和二十五年法律第一号）の一部を"
                    "次のように改正する。</p>"
                    "<p>第五条第五号中「旧二」を「新二」に改める。</p>"
                    "</body></html>"
                ).encode()
            return None

        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return [house_locator]

    monkeypatch.setattr(
        replay_corpus,
        "build_japan_transition_census",
        lambda _archive, max_edges=None: census,
    )

    report = build_japan_replay_case_manifest(Archive())

    assert len(report.cases) == 1
    assert report.cases[0].old_text == "旧一"
    mismatch = [
        item
        for item in report.residuals
        if item.kind == "japan_replay_manifest_target_work_mismatch"
    ]
    assert len(mismatch) == 1
    assert "昭和二十五年法律第一号" in mismatch[0].text


def test_build_replay_manifest_reuses_typed_house_parse_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    house_locator = "jp://source/house/act/test/reused.html"
    manifestation = JPSourceManifestation(
        role="house_enacted_act_text",
        lane="house",
        locator=house_locator,
        digest="house-digest",
        artifact_id=house_locator,
    )

    def make_edge(edge_id: str, revision_suffix: str) -> SimpleNamespace:
        return SimpleNamespace(
            edge_id=edge_id,
            target_law_num="",
            pre_revision_id=f"pre-{revision_suffix}",
            post_revision_id=f"post-{revision_suffix}",
            source_bundle=JPSourceBundle(
                edge_id=edge_id,
                manifestations=(manifestation,),
            ),
        )

    census = SimpleNamespace(
        edges=(make_edge("edge-1", "1"), make_edge("edge-2", "2")),
        residuals=(),
        total_edge_count=2,
        omitted_edge_count=0,
    )

    class Archive:
        def get(self, locator: str) -> bytes | None:
            assert locator == house_locator
            return (
                "<html><body><p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
                "</body></html>"
            ).encode()

        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return [house_locator]

    parse_calls: list[str] = []
    original_parse = replay_corpus.parse_house_manifestation

    def counting_parse(raw: bytes, *, locator: str, artifact_id: str):
        parse_calls.append(locator)
        return original_parse(raw, locator=locator, artifact_id=artifact_id)

    monkeypatch.setattr(replay_corpus, "parse_house_manifestation", counting_parse)
    monkeypatch.setattr(
        replay_corpus,
        "build_japan_transition_census",
        lambda _archive, max_edges=None: census,
    )

    report = build_japan_replay_case_manifest(Archive())

    assert len(report.cases) == 2
    assert report.candidate_edge_count == 2
    assert parse_calls == [house_locator]


def test_build_replay_manifest_evicts_old_house_parse_roots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production source-root cache is bounded and reparses evicted roots."""

    locators = [
        f"jp://source/house/act/test/eviction-{index}.html"
        for index in range(65)
    ]
    edges = []
    for index, locator in enumerate((*locators, locators[0])):
        edge_id = f"jp-edge:eviction-{index}"
        edges.append(
            SimpleNamespace(
                edge_id=edge_id,
                target_law_num="",
                pre_revision_id=f"pre-{index}",
                post_revision_id=f"post-{index}",
                source_bundle=JPSourceBundle(
                    edge_id=edge_id,
                    manifestations=(
                        JPSourceManifestation(
                            role="house_enacted_act_text",
                            lane="house",
                            locator=locator,
                            digest=f"house-digest-{index}",
                            artifact_id=locator,
                        ),
                    ),
                ),
            )
        )
    census = SimpleNamespace(
        edges=tuple(edges),
        residuals=(),
        total_edge_count=len(edges),
        omitted_edge_count=0,
    )

    class Archive:
        def get(self, locator: str) -> bytes | None:
            if locator in locators:
                return (
                    "<html><body><p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
                    "</body></html>"
                ).encode()
            return None

        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return list(locators)

    parse_calls: list[str] = []
    original_parse = replay_corpus.parse_house_manifestation

    def counting_parse(raw: bytes, *, locator: str, artifact_id: str):
        parse_calls.append(locator)
        return original_parse(raw, locator=locator, artifact_id=artifact_id)

    monkeypatch.setattr(replay_corpus, "parse_house_manifestation", counting_parse)
    monkeypatch.setattr(
        replay_corpus,
        "build_japan_transition_census",
        lambda _archive, max_edges=None: census,
    )

    report = build_japan_replay_case_manifest(Archive())

    assert len(report.cases) == len(edges)
    assert len(parse_calls) == len(edges)
    assert parse_calls.count(locators[0]) == 2


def test_build_replay_manifest_cli_projects_report_and_writes_output(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    case = JPCorpusReplayCase(
        case_id="x", house_locator="jp://house/x", revision_id="pre"
    )
    output = tmp_path / "manifest.json"

    def fake_writer(_archive: object, path: Path, **_kwargs: object) -> JPReplayManifestFileWriteReport:
        path.write_text(
            json.dumps(
                {
                    "cases": [case.as_dict()],
                    "accounting_complete": True,
                }
            ),
            encoding="utf-8",
        )
        return JPReplayManifestFileWriteReport(
            output_path=path,
            total_case_count=1,
            retained_case_count=1,
            omitted_case_count=0,
            scanned_edge_count=1,
            candidate_edge_count=1,
            unselected_edge_count=0,
            census_total_edge_count=1,
            census_omitted_edge_count=0,
            residual_count=0,
            residual_sha256="0" * 64,
            accounting_complete=True,
            source_complete_case_scope=True,
        )

    monkeypatch.setattr(
        japan_cli,
        "build_japan_replay_manifest_file",
        fake_writer,
    )
    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _ClosedArchive())

    japan_cli.main(
        Namespace(
            japan_command="build-replay-manifest",
            dest=None,
            max_edges=None,
            max_cases=None,
            out=str(output),
            strict=False,
        )
    )

    projected = json.loads(capsys.readouterr().out)
    assert projected["accounting_complete"] is True
    assert json.loads(output.read_text(encoding="utf-8"))["cases"][0]["case_id"] == "x"


def test_build_replay_manifest_cli_strict_rejects_case_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = JPCorpusReplayCase(
        case_id="x", house_locator="jp://house/x", revision_id="pre"
    )
    report = JPReplayManifestReport(
        cases=(case,),
        total_case_count=2,
        scanned_edge_count=1,
        candidate_edge_count=1,
        unselected_edge_count=0,
        census_total_edge_count=1,
        census_omitted_edge_count=0,
        residuals=(),
        case_scope_limit=1,
    )
    monkeypatch.setattr(
        japan_cli,
        "build_japan_replay_case_manifest",
        lambda *_args, **_kwargs: report,
    )
    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _ClosedArchive())

    with pytest.raises(SystemExit, match="1"):
        japan_cli.main(
            Namespace(
                japan_command="build-replay-manifest",
                dest=None,
                max_edges=None,
                max_cases=1,
                out=None,
                strict=True,
            )
        )
