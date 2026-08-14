from __future__ import annotations

import json

from lawvm.tools import cli
from lawvm.tools import switzerland


def test_ch_jurisdiction_and_status_command_are_registered() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(
        [
            "-j",
            "ch",
            "ch-corpus",
            "status",
            "--manifest-dir",
            "/tmp/ch-manifests",
            "--db",
            "/tmp/ch.farchive",
            "--json",
        ]
    )
    assert args.jurisdiction == "ch"
    assert args.command == "ch-corpus"
    assert args.ch_corpus_command == "status"
    assert args.ch_status_manifest_dir == "/tmp/ch-manifests"
    assert args.ch_status_db == "/tmp/ch.farchive"
    assert args.json is True


def test_acquisition_cli_exposes_explicit_source_work_scope() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(
        [
            "-j",
            "ch",
            "ch-corpus",
            "acquire",
            "--lane",
            "impacts",
            "--source-work",
            "https://fedlex.data.admin.ch/eli/oc/2025/178",
        ]
    )
    assert args.ch_acquisition_lane == "impacts"
    assert args.ch_acquisition_source_work.endswith("/oc/2025/178")


def test_acquisition_cli_defaults_to_million_request_budget() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["-j", "ch", "ch-corpus", "acquire"])
    assert args.ch_acquisition_request_budget == 1_000_000


def test_acquisition_cli_defaults_to_observed_fedlex_page_size() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["-j", "ch", "ch-corpus", "acquire"])
    assert args.ch_acquisition_batch_size == 2000


def test_status_surface_makes_no_replay_claim(capsys) -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["-j", "ch", "ch-corpus", "status", "--json"])
    switzerland.main(args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["jurisdiction"] == "ch"
    assert payload["languages"] == ["de", "fr", "it"]
    assert payload["replay_claim"] is False
    assert payload["supported_effect_families"] == []
    assert payload["acquisition"]["replay_authorized"] is False


def test_status_projects_resumable_frontier_without_authority(tmp_path, capsys) -> None:
    manifest_dir = tmp_path / "manifests"
    manifest_dir.mkdir()
    (manifest_dir / "acquisition_frontier_state.json").write_text(
        json.dumps(
            {
                "epoch": "20260812T120000Z",
                "requests_consumed": 17,
                "stopped_reason": "operator_stopped",
                "completed_lanes": ["versions", "impacts", "versions"],
                "queued_manifestation_uris": ["https://fedlex.example/oc/1", "https://fedlex.example/cc/1"],
                "completed_manifestation_work_uris": ["https://fedlex.example/oc/0"],
                "hydration_blocked": False,
            }
        ),
        encoding="utf-8",
    )
    parser = cli._build_parser()
    args = parser.parse_args(
        [
            "-j",
            "ch",
            "ch-corpus",
            "status",
            "--manifest-dir",
            str(manifest_dir),
            "--db",
            str(tmp_path / "ch.farchive"),
            "--json",
        ]
    )
    switzerland.main(args)
    payload = json.loads(capsys.readouterr().out)
    frontier = payload["acquisition"]
    assert frontier["epoch"] == "20260812T120000Z"
    assert frontier["requests_consumed"] == 17
    assert frontier["stopped_reason"] == "operator_stopped"
    assert frontier["completed_lanes"] == ["impacts", "versions"]
    assert frontier["hydration_blocked"] is False
    assert frontier["queued_manifestation_work_count"] == 2
    assert frontier["completed_manifestation_work_count"] == 1
    assert frontier["residual_ids"] == []
    assert frontier["authorizes_mutation"] is False
    assert frontier["replay_authorized"] is False


def test_status_text_calls_empty_stop_reason_active(tmp_path, capsys) -> None:
    manifest_dir = tmp_path / "manifests"
    manifest_dir.mkdir()
    (manifest_dir / "acquisition_frontier_state.json").write_text(
        json.dumps(
            {
                "epoch": "20260812T120000Z",
                "requests_consumed": 17,
                "stopped_reason": "",
                "completed_lanes": ["impacts"],
                "hydration_blocked": False,
            }
        ),
        encoding="utf-8",
    )
    parser = cli._build_parser()
    args = parser.parse_args(
        [
            "-j",
            "ch",
            "ch-corpus",
            "status",
            "--manifest-dir",
            str(manifest_dir),
            "--db",
            str(tmp_path / "ch.farchive"),
        ]
    )
    switzerland.main(args)
    output = capsys.readouterr().out
    assert "acquisition      : active" in output
    assert "checkpoint unavailable" not in output


def test_status_keeps_missing_frontier_typed(tmp_path, capsys) -> None:
    parser = cli._build_parser()
    args = parser.parse_args(
        [
            "-j",
            "ch",
            "ch-corpus",
            "status",
            "--manifest-dir",
            str(tmp_path / "missing"),
            "--json",
        ]
    )
    switzerland.main(args)
    payload = json.loads(capsys.readouterr().out)
    frontier = payload["acquisition"]
    assert frontier["state_present"] is False
    assert frontier["stopped_reason"] is None
    assert frontier["residual_ids"] == ["ch.status.frontier_state_missing"]


def test_status_distinguishes_malformed_hydration_from_legacy_missing(tmp_path, capsys) -> None:
    manifest_dir = tmp_path / "manifests"
    manifest_dir.mkdir()
    (manifest_dir / "acquisition_frontier_state.json").write_text(
        json.dumps(
            {
                "epoch": "20260812T120000Z",
                "requests_consumed": 17,
                "stopped_reason": "operator_stopped",
                "completed_lanes": [],
                "hydration_blocked": "unknown",
            }
        ),
        encoding="utf-8",
    )
    parser = cli._build_parser()
    args = parser.parse_args(
        [
            "-j",
            "ch",
            "ch-corpus",
            "status",
            "--manifest-dir",
            str(manifest_dir),
            "--json",
        ]
    )
    switzerland.main(args)
    payload = json.loads(capsys.readouterr().out)
    frontier = payload["acquisition"]
    assert frontier["hydration_blocked"] is None
    assert frontier["residual_ids"] == ["ch.status.frontier_field_invalid:hydration_blocked"]


def test_read_only_swiss_projection_commands_are_registered() -> None:
    parser = cli._build_parser()
    cases = (
        (["-j", "ch", "ch-transition", "show", "transition-1", "--json"], "ch-transition"),
        (["-j", "ch", "ch-source-tree", "artifact-1", "--json"], "ch-source-tree"),
        (["-j", "ch", "ch-diagnose-phase", "transition-1", "--language", "de", "--json"], "ch-diagnose-phase"),
        (["-j", "ch", "ch-dry-run", "--family", "article-whole-replace", "--corpus", "fixture", "--json"], "ch-dry-run"),
        (["-j", "ch", "ch-evidence", "export", "transition-1", "--json"], "ch-evidence"),
        (["-j", "ch", "ch-corpus", "replay-audit", "--fixture", "fixture.json", "--json"], "ch-corpus"),
    )
    for argv, command in cases:
        args = parser.parse_args(argv)
        assert args.command == command


def test_dry_run_cli_stays_blocked_and_non_authorizing(capsys) -> None:
    parser = cli._build_parser()
    args = parser.parse_args(
        ["-j", "ch", "ch-dry-run", "--family", "article-whole-replace", "--corpus", "fixture", "--json"]
    )
    switzerland.main(args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "blocked_profile"
    assert payload["replay_claim"] is False
    assert payload["authorizes_mutation"] is False


def test_transition_and_evidence_projection_preserve_missing_row(tmp_path, capsys) -> None:
    manifest_dir = tmp_path / "manifests"
    manifest_dir.mkdir()
    parser = cli._build_parser()
    args = parser.parse_args(
        [
            "-j",
            "ch",
            "ch-transition",
            "show",
            "transition-1",
            "--manifest-dir",
            str(manifest_dir),
            "--json",
        ]
    )
    switzerland.main(args)
    transition_payload = json.loads(capsys.readouterr().out)
    assert transition_payload["residual_ids"] == ["ch.transition.manifest_row_missing"]
    evidence_args = parser.parse_args(
        [
            "-j",
            "ch",
            "ch-evidence",
            "export",
            "transition-1",
            "--manifest-dir",
            str(manifest_dir),
            "--json",
        ]
    )
    switzerland.main(evidence_args)
    evidence_payload = json.loads(capsys.readouterr().out)
    assert evidence_payload["replay_claim"] is False
    assert evidence_payload["residual_ids"] == ["ch.evidence.transition_missing"]
