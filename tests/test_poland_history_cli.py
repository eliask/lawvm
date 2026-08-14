from __future__ import annotations

import importlib.util
from pathlib import Path


_SCRIPT = Path(__file__).parents[1] / "scripts" / "execute_poland_history_closure.py"
_SPEC = importlib.util.spec_from_file_location("execute_poland_history_closure", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_CLI = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_CLI)


def test_history_closure_cli_exposes_explicit_request_budget() -> None:
    args = _CLI.build_parser().parse_args(
        [
            "--archive",
            "data/poland.farchive",
            "--out",
            ".tmp/history.json",
            "--account-id",
            "bounded-history",
            "--category",
            "Akty zmienione",
            "--max-rounds",
            "2",
            "--max-requests-per-round",
            "6",
        ]
    )

    assert args.categories == ["Akty zmienione"]
    assert args.max_rounds == 2
    assert args.max_requests_per_round == 6
    assert args.account_id == "bounded-history"
