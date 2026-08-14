from __future__ import annotations

import importlib.util
from pathlib import Path


_SCRIPT = Path(__file__).parents[1] / "scripts" / "execute_poland_checkpoint_acquisition.py"
_SPEC = importlib.util.spec_from_file_location("execute_poland_checkpoint_acquisition", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_CLI = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_CLI)


def test_checkpoint_acquisition_cli_exposes_candidate_and_request_budgets() -> None:
    args = _CLI.build_parser().parse_args(
        [
            "--archive",
            "data/poland.farchive",
            "--out",
            ".tmp/checkpoint.json",
            "--notice",
            "DU/2016/1812",
            "--target",
            "DU/2015/1265",
            "--max-candidates",
            "2",
            "--max-requests",
            "4",
            "--account-id",
            "bounded-checkpoint",
        ]
    )

    assert args.notice == "DU/2016/1812"
    assert args.target == "DU/2015/1265"
    assert args.max_candidates == 2
    assert args.candidate_offset == 0
    assert args.max_requests == 4
    assert args.account_id == "bounded-checkpoint"


def test_checkpoint_acquisition_cli_exposes_candidate_offset() -> None:
    args = _CLI.build_parser().parse_args(
        [
            "--out",
            ".tmp/checkpoint.json",
            "--candidate-offset",
            "20",
            "--max-candidates",
            "10",
        ]
    )

    assert args.candidate_offset == 20
    assert args.max_candidates == 10
