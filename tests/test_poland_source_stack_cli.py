from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest


_SCRIPT = Path(__file__).parents[1] / "scripts" / "acquire_poland_source_stack.py"
_SPEC = importlib.util.spec_from_file_location("acquire_poland_source_stack", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_CLI = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_CLI)


def test_source_stack_cli_plans_all_explicit_lanes(tmp_path: Path) -> None:
    manifest = tmp_path / "requests.json"
    manifest.write_text(
        json.dumps(
            {
                "requests": [
                    {
                        "lane": "eu_relation",
                        "kind": "eu_relation",
                        "request_id": "eu:manifest",
                        "locator": "https://example.test/eu/manifest",
                        "source_id": "manifest",
                        "media_type": "application/json",
                        "required": False,
                        "authority_status": "metadata_relation_not_replay_authority",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    args = _CLI.build_parser().parse_args(
        [
            "--request-file",
            str(manifest),
            "--sejm-term",
            "10",
            "--sejm-term-page",
            "10/500/500",
            "--sejm-print",
            "10/383-001",
            "--attachment",
            "10/383-001=proposal.pdf",
            "--isap",
            "DU/2025/1=https://isap.example/DU/2025/1",
            "--ppiop-tk",
            "tk:2025:1=https://ppiop.example/tk/2025/1",
            "--rpl",
            "rpl:2025:1=https://rcl.example/rpl/2025/1",
            "--eu-relation",
            "DU/2025/1=https://api.sejm.gov.pl/eli/acts/DU/2025/1/references",
        ]
    )

    requests = _CLI._planned_requests(args)

    assert len(requests) == 12
    assert {request.lane.value for request in requests} == {
        "sejm_print",
        "sejm_process",
        "sejm_attachment",
        "isap_unified_text",
        "ppi_op_tk",
        "rpl",
        "eu_relation",
    }
    assert any(request.request_id.endswith(":attachment:proposal.pdf") for request in requests)
    assert any("offset=0&limit=5000" in request.request_id for request in requests)
    assert any("offset=500&limit=500" in request.request_id for request in requests)
    assert all(not request.replay_authorized for request in requests)


def test_source_stack_cli_rejects_untyped_manifest_row(tmp_path: Path) -> None:
    manifest = tmp_path / "bad.json"
    manifest.write_text(
        json.dumps(
            [
                {
                    "lane": "eu_relation",
                    "kind": "eu_relation",
                    "request_id": "eu:bad",
                    "locator": "https://example.test/eu/bad",
                    "source_id": "bad",
                    "media_type": "application/json",
                    "required": "false",
                    "authority_status": "metadata_relation_not_replay_authority",
                }
            ]
        ),
        encoding="utf-8",
    )
    args = _CLI.build_parser().parse_args(["--request-file", str(manifest)])

    with pytest.raises(SystemExit, match="required must be a JSON boolean"):
        _CLI._planned_requests(args)


def test_source_stack_cli_requires_a_request_source() -> None:
    args = _CLI.build_parser().parse_args([])

    with pytest.raises(SystemExit, match="no source-stack requests"):
        _CLI._planned_requests(args)


def test_source_stack_cli_rejects_manifest_replay_authority(tmp_path: Path) -> None:
    manifest = tmp_path / "authority.json"
    manifest.write_text(
        json.dumps(
            [
                {
                    "lane": "eu_relation",
                    "kind": "eu_relation",
                    "request_id": "eu:authority",
                    "locator": "https://example.test/eu/authority",
                    "source_id": "authority",
                    "media_type": "application/json",
                    "required": False,
                    "authority_status": "metadata_relation_not_replay_authority",
                    "replay_authorized": True,
                }
            ]
        ),
        encoding="utf-8",
    )
    args = _CLI.build_parser().parse_args(["--request-file", str(manifest)])

    with pytest.raises(SystemExit, match="cannot grant replay authority"):
        _CLI._planned_requests(args)
