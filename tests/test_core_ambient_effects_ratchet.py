"""Semantic-profile ambient effect inventory ratchet (PY-300 day-one).

Enforcement: ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.4,
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` §3.7.
Scanner: ``scripts/inventory_semantic_ambient_effects.py``.
Baseline: ``tests/data/semantic_ambient_effects_baseline.json`` (shrink-only
banked sites; hard-zero for parse failures and unknown kinds).

Cousin gate: ``tests/test_determinism_spine_ratchet.py`` (spine-only wall-clock
ban — do not weaken). This gate inventories ambient effects across semantic
``src/lawvm/core/**`` modules joined to profile assignment.

Does not claim effect-audit harness completeness.
"""

import argparse
import functools
import json
from pathlib import Path
from typing import Any, cast

from scripts.inventory_semantic_ambient_effects import (
    KNOWN_KINDS,
    SCAN_ROOTS,
    assert_ambient_effects_gate,
    bankable_site_keys,
    baseline_payload,
    build_ambient_effects_report,
    evaluate_against_baseline,
    hard_zero_residuals,
    load_baseline,
    scan_source,
)
import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_core_ambient_effects_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _cached_report() -> object:
    return build_ambient_effects_report(_REPO_ROOT)
_BASELINE_PATH = _REPO_ROOT / "tests/data/semantic_ambient_effects_baseline.json"
_SAMPLE = "src/lawvm/core/tree_ops.py"


class TestSemanticAmbientEffectsScanIntegrity:
    def test_scan_roots_are_nonempty(self) -> None:
        for rel in SCAN_ROOTS:
            assert (_REPO_ROOT / rel).is_dir(), f"missing scan root {rel}"

    def test_known_kinds_cover_day_one_scope(self) -> None:
        assert {
            "wall_clock",
            "nondeterministic_random",
            "environment",
            "cwd",
            "locale",
        } <= KNOWN_KINDS


class TestSemanticAmbientEffectsRatchet:
    def test_no_hard_zero_residuals(self) -> None:
        report = cast(dict[str, Any], _cached_report())
        hard = hard_zero_residuals(report)
        assert hard == [], (
            "Hard-zero ambient residuals (parse_failure/unknown_kind) must be "
            "empty. Found:\n" + "\n".join(f"  {row}" for row in hard[:20])
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_semantic_ambient_effects.py "
            "--update-baseline`."
        )
        report = cast(dict[str, Any], assert_ambient_effects_gate(_REPO_ROOT, baseline_path=_BASELINE_PATH))
        assert cast(int, report["semantic_module_count"]) > 0
        assert isinstance(report["kind_counts"], dict)

    def test_baseline_only_shrinks(self) -> None:
        report = cast(dict[str, Any], _cached_report())
        baseline = cast(dict[str, Any], load_baseline(_BASELINE_PATH))
        current = bankable_site_keys(cast(dict[str, object], report))
        banked = set(str(item) for item in cast(list[object], baseline.get("banked_sites", [])))
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down ambient sites — shrink the baseline:\n  "
            + "\n  ".join(stale)
        )

    def test_new_unbanked_site_fails_evaluation(self) -> None:
        report = {
            "hits": [
                {
                    "path": "src/lawvm/core/example.py",
                    "module": "lawvm.core.example",
                    "line": 1,
                    "kind": "wall_clock",
                    "label": "datetime.now",
                    "snippet": "datetime.now()",
                }
            ],
            "residuals": [],
        }
        baseline = {"banked_sites": []}
        violations = evaluate_against_baseline(cast(dict[str, object], report), cast(dict[str, object], baseline))
        assert any(item.startswith("NEW ambient site:") for item in violations)


class TestSemanticAmbientEffectsGuardLiveness:
    def test_datetime_now_is_flagged(self) -> None:
        hits, residual = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="import datetime\nx = datetime.now()\n",
        )
        assert residual is None
        assert len(hits) == 1
        assert hits[0].kind == "wall_clock"
        assert hits[0].label == "datetime.now"

    def test_date_today_is_flagged(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="from datetime import date\nx = date.today()\n",
        )
        assert len(hits) == 1
        assert hits[0].label == "date.today"

    def test_os_environ_get_is_flagged(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="import os\nx = os.environ.get('FLAG')\n",
        )
        assert len(hits) == 1
        assert hits[0].kind == "environment"

    def test_os_environ_subscript_is_flagged(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="import os\nx = os.environ['FLAG']\n",
        )
        assert len(hits) == 1
        assert hits[0].kind == "environment"

    def test_path_cwd_is_flagged(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="from pathlib import Path\nx = Path.cwd()\n",
        )
        assert len(hits) == 1
        assert hits[0].kind == "cwd"

    def test_random_secrets_uuid_are_flagged(self) -> None:
        text = (
            "import random, secrets, uuid\n"
            "a = random.random()\n"
            "b = secrets.token_hex()\n"
            "c = uuid.uuid4()\n"
        )
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert len(hits) == 3
        assert {hit.kind for hit in hits} == {"nondeterministic_random"}

    def test_comment_and_string_literal_are_not_flagged(self) -> None:
        text = (
            '"""Do NOT call datetime.now() here."""\n'
            "# os.environ would be ambient\n"
            "msg = 'time.time() is banned'\n"
        )
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert hits == []

    def test_injected_offender_exceeds_empty_baseline(self) -> None:
        report = cast(dict[str, Any], _cached_report())
        baseline = {"banked_sites": list(bankable_site_keys(cast(dict[str, object], report)))}
        injected_report = dict(report)
        injected_hits = list(report["hits"]) if isinstance(report["hits"], list) else []
        injected_hits.append(
            {
                "path": _SAMPLE,
                "module": "lawvm.core.tree_ops",
                "line": 99999,
                "kind": "wall_clock",
                "label": "datetime.now",
                "snippet": "datetime.now()",
            }
        )
        injected_report["hits"] = injected_hits
        violations = evaluate_against_baseline(cast(dict[str, object], injected_report), cast(dict[str, object], baseline))
        assert any("NEW ambient site:" in item for item in violations)


class TestSemanticAmbientEffectsShardOwnership:
    def test_inventory_script_in_substrate_shard(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "scripts/inventory_semantic_ambient_effects.py" in TOOLING_SHARD_PATHS
        assert "substrate" in TOOLING_SHARD_PATHS[
            "scripts/inventory_semantic_ambient_effects.py"
        ]
        assert "test_core_ambient_effects_ratchet.py" in SHARD_PATTERNS["substrate"]
        assert "test_injected_clock_determinism.py" in SHARD_PATTERNS["substrate"]


def _update_baseline() -> None:
    report = cast(dict[str, Any], _cached_report())
    if hard_zero_residuals(report):
        raise SystemExit(
            f"Refusing to bank hard-zero residuals: {hard_zero_residuals(report)}"
        )
    payload = baseline_payload(report)
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        f"wrote {_BASELINE_PATH} (banked={len(cast(list[object], payload['banked_sites']))}, "
        f"kinds={report['kind_counts']})"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline or run via pytest")
