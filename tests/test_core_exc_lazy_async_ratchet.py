"""Semantic-profile exception, lazy, and async inventory ratchet (PY-EXC/LAZY/ASYNC).

Enforcement: ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.5 / §4.5a,
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` PY-400–PY-404,
PY-204/205, PY-313, PY-603. The return-escape rule adds delayed-work teeth for
genexp / map/filter / lambda / raise-bearing nested closures (hard-zero) and
iter/zip/reversed/finditer returns (bankable).
Scanner: ``scripts/inventory_semantic_exc_lazy_async.py``.
Baseline: ``tests/data/semantic_exc_lazy_async_baseline.json`` (shrink-only
banked sites; hard-zero for bare/broad except*, ExceptionGroup, finally
control flow, async tokens, and delayed-failure escapes).

Cousin gates: ``tests/test_core_ambient_effects_ratchet.py`` (ambient effects),
``tests/test_fail_loud_ratchet.py`` (owned swallow discipline in core/finland).

Does not claim effect-audit harness completeness.
"""

import argparse
import functools
import json
from pathlib import Path
from typing import Any, cast

from scripts.inventory_semantic_exc_lazy_async import (
    _HARD_ZERO_HIT_KINDS,
    BANKABLE_KINDS,
    KNOWN_KINDS,
    SCAN_ROOTS,
    assert_exc_lazy_async_gate,
    bankable_site_keys,
    baseline_payload,
    build_exc_lazy_async_report,
    evaluate_against_baseline,
    hard_zero_hits,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    site_multiplicities,
)
import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_core_exc_lazy_async_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _cached_report() -> object:
    return build_exc_lazy_async_report(_REPO_ROOT)
_BASELINE_PATH = _REPO_ROOT / "tests/data/semantic_exc_lazy_async_baseline.json"
_SAMPLE = "src/lawvm/core/tree_ops.py"


class TestSemanticExcLazyAsyncScanIntegrity:
    def test_scan_roots_are_nonempty(self) -> None:
        for rel in SCAN_ROOTS:
            assert (_REPO_ROOT / rel).is_dir(), f"missing scan root {rel}"

    def test_known_kinds_partition_bankable_and_hard_zero(self) -> None:
        assert BANKABLE_KINDS | _HARD_ZERO_HIT_KINDS == KNOWN_KINDS
        assert BANKABLE_KINDS.isdisjoint(_HARD_ZERO_HIT_KINDS)

    def test_day_one_exc_lazy_async_kinds_present(self) -> None:
        assert {
            "exc_broad_handler",
            "exc_production_assert",
            "lazy_public_generator",
            "lazy_private_generator",
            "lazy_contextmanager_yield",
            "lazy_return_iterator",
            "lazy_return_genexp",
            "lazy_return_map_filter",
            "lazy_return_lambda",
            "lazy_return_delayed_failure_closure",
            "exc_bare_except",
            "exc_contextlib_suppress",
            "exc_exception_group",
            "exc_except_star",
            "exc_except_star_broad",
            "exc_finally_control_flow",
            "async_def",
            "async_await",
            "async_create_task",
            "async_ensure_future",
        } <= KNOWN_KINDS


class TestSemanticExcLazyAsyncRatchet:
    def test_no_hard_zero_residuals(self) -> None:
        report = cast(dict[str, Any], _cached_report())
        hard = hard_zero_residuals(report)
        assert hard == [], (
            "Hard-zero residuals (parse_failure/unknown_kind) must be empty. "
            "Found:\n" + "\n".join(f"  {row}" for row in hard[:20])
        )

    def test_no_hard_zero_hits(self) -> None:
        report = cast(dict[str, Any], _cached_report())
        hard = hard_zero_hits(report)
        assert hard == [], (
            "Hard-zero hit kinds (async, bare except, except*, ExceptionGroup, "
            "finally control flow, contextlib.suppress) must be empty. Found:\n"
            + "\n".join(
                f"  {row.get('path')}:{row.get('line')}:{row.get('kind')}"
                for row in hard[:20]
            )
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_semantic_exc_lazy_async.py "
            "--update-baseline`."
        )
        report = cast(dict[str, Any], assert_exc_lazy_async_gate(_REPO_ROOT, baseline_path=_BASELINE_PATH))
        assert cast(int, report["semantic_module_count"]) > 0
        assert isinstance(report["kind_counts"], dict)

    def test_baseline_only_shrinks(self) -> None:
        report = cast(dict[str, Any], _cached_report())
        baseline = cast(dict[str, Any], load_baseline(_BASELINE_PATH))
        current = bankable_site_keys(cast(dict[str, object], report))
        banked = {str(item) for item in cast(list[object], baseline.get("banked_sites", []))}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down sites — shrink the baseline:\n  "
            + "\n  ".join(stale)
        )

    def test_new_unbanked_site_fails_evaluation(self) -> None:
        report = {
            "hits": [
                {
                    "path": "src/lawvm/core/example.py",
                    "module": "lawvm.core.example",
                    "line": 1,
                    "kind": "exc_production_assert",
                    "label": "assert",
                    "snippet": "assert False",
                }
            ],
            "residuals": [],
        }
        baseline = {"banked_sites": []}
        violations = evaluate_against_baseline(cast(dict[str, object], report), cast(dict[str, object], baseline))
        assert any(item.startswith("NEW bankable site:") for item in violations)

    def test_hard_zero_hit_fails_evaluation(self) -> None:
        report = {
            "hits": [
                {
                    "path": "src/lawvm/core/example.py",
                    "module": "lawvm.core.example",
                    "line": 1,
                    "kind": "async_def",
                    "label": "bad",
                    "snippet": "async def bad(): ...",
                }
            ],
            "residuals": [],
        }
        baseline = {"banked_sites": []}
        violations = evaluate_against_baseline(cast(dict[str, object], report), cast(dict[str, object], baseline))
        assert any(item.startswith("HARD-ZERO async_def:") for item in violations)


class TestSemanticExcLazyAsyncGuardLiveness:
    def test_bare_except_is_flagged(self) -> None:
        hits, residual = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="try:\n    x = 1\nexcept:\n    pass\n",
        )
        assert residual is None
        assert any(hit.kind == "exc_bare_except" for hit in hits)

    def test_broad_except_exception_is_flagged(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="try:\n    x = 1\nexcept Exception:\n    pass\n",
        )
        assert any(
            hit.kind == "exc_broad_handler" and hit.label == "Exception" for hit in hits
        )

    def test_contextlib_suppress_is_flagged(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="import contextlib\nwith contextlib.suppress(ValueError):\n    x = 1\n",
        )
        assert any(hit.kind == "exc_contextlib_suppress" for hit in hits)

    def test_except_star_exception_is_hard_zero(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="try:\n    x = 1\nexcept* Exception as eg:\n    pass\n",
        )
        kinds = {hit.kind for hit in hits}
        assert "exc_except_star" in kinds
        assert "exc_except_star_broad" in kinds

    def test_exception_group_call_is_hard_zero(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="raise ExceptionGroup('msg', [ValueError()])\n",
        )
        assert any(hit.kind == "exc_exception_group" for hit in hits)

    def test_finally_return_is_hard_zero(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="def f():\n    try:\n        return 1\n    finally:\n        return 2\n",
        )
        assert any(hit.kind == "exc_finally_control_flow" for hit in hits)

    def test_production_assert_is_flagged(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="def f():\n    assert x is not None\n",
        )
        assert any(hit.kind == "exc_production_assert" for hit in hits)

    def test_typing_assert_never_is_not_flagged(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="from typing import Any, cast, assert_never\ndef f(v):\n    assert_never(v)\n",
        )
        assert not any(hit.kind == "exc_production_assert" for hit in hits)

    def test_public_generator_is_flagged(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="def iter_things():\n    yield 1\n",
        )
        assert any(hit.kind == "lazy_public_generator" for hit in hits)

    def test_private_generator_is_flagged(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="def _iter_things():\n    yield 1\n",
        )
        assert any(hit.kind == "lazy_private_generator" for hit in hits)

    def test_contextmanager_yield_is_separate_kind(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=(
                "from contextlib import contextmanager\n"
                "@contextmanager\n"
                "def scope():\n    yield\n"
            ),
        )
        assert any(hit.kind == "lazy_contextmanager_yield" for hit in hits)
        assert not any(hit.kind == "lazy_public_generator" for hit in hits)

    def test_outer_wrapping_nested_generator_is_not_itself_a_generator(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="def outer():\n    def gen():\n        yield 1\n    return list(gen())\n",
        )
        assert any(hit.kind == "lazy_public_generator" and hit.label == "gen" for hit in hits)
        assert not any(hit.kind == "lazy_public_generator" and hit.label == "outer" for hit in hits)

    def test_return_genexp_is_hard_zero(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="def f(items):\n    return (x for x in items)\n",
        )
        assert any(hit.kind == "lazy_return_genexp" for hit in hits)

    def test_return_map_filter_is_hard_zero(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="def f(items):\n    return map(str, items)\n",
        )
        assert any(hit.kind == "lazy_return_map_filter" for hit in hits)

    def test_return_lambda_is_hard_zero(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="def f(x):\n    return lambda: x + 1\n",
        )
        assert any(hit.kind == "lazy_return_lambda" for hit in hits)

    def test_return_raise_bearing_nested_fn_is_hard_zero(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=(
                "def f(x):\n"
                "    def check():\n"
                "        if x is None:\n"
                "            raise ValueError('bad')\n"
                "        return x\n"
                "    return check\n"
            ),
        )
        assert any(hit.kind == "lazy_return_delayed_failure_closure" for hit in hits)

    def test_return_pure_nested_key_fn_is_not_delayed_failure(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=(
                "def f(labels):\n"
                "    def _key(label):\n"
                "        return (label or '',)\n"
                "    return _key\n"
            ),
        )
        assert not any(hit.kind == "lazy_return_delayed_failure_closure" for hit in hits)
        assert not any(hit.kind == "lazy_return_lambda" for hit in hits)

    def test_return_iter_is_bankable_kind(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="def __iter__(self):\n    return iter(self.items)\n",
        )
        assert any(hit.kind == "lazy_return_iterator" for hit in hits)

    def test_site_key_survives_blank_line_insertion(self) -> None:
        source = "def f():\n    assert value\n"
        first, _ = scan_source(
            rel_path=_SAMPLE, module="lawvm.core.tree_ops", text=source
        )
        second, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="\n\n" + source,
        )
        assert [hit.site_key for hit in first] == [hit.site_key for hit in second]
        assert first[0].line != second[0].line

    def test_same_named_functions_use_qualified_owners(self) -> None:
        source = (
            "class Left:\n"
            "    def f(self):\n"
            "        assert value\n"
            "class Right:\n"
            "    def f(self):\n"
            "        assert value\n"
        )
        hits, residual = scan_source(
            rel_path=_SAMPLE, module="lawvm.core.tree_ops", text=source
        )
        assert residual is None
        assert [hit.owner for hit in hits] == ["Left.f", "Right.f"]
        assert len({hit.site_key for hit in hits}) == 2

    def test_structurally_distinct_same_owner_hits_are_reorder_stable(self) -> None:
        first_source = (
            "def f():\n"
            "    assert first\n"
            "    assert second\n"
        )
        second_source = (
            "def f():\n"
            "    assert second\n"
            "    assert first\n"
        )
        first, residual = scan_source(
            rel_path=_SAMPLE, module="lawvm.core.tree_ops", text=first_source
        )
        second, second_residual = scan_source(
            rel_path=_SAMPLE, module="lawvm.core.tree_ops", text=second_source
        )
        assert residual is None
        assert second_residual is None
        assert len({hit.site_key for hit in first}) == 2
        assert all("ast=" in hit.site_key for hit in first)
        assert {hit.site_key for hit in first} == {hit.site_key for hit in second}

    def test_exact_duplicate_hits_use_explicit_multiplicity(self) -> None:
        source = (
            "def f():\n"
            "    assert value\n"
            "    assert value\n"
        )
        hits, residual = scan_source(
            rel_path=_SAMPLE, module="lawvm.core.tree_ops", text=source
        )
        assert residual is None
        assert [hit.kind for hit in hits] == ["exc_production_assert"] * 2
        assert hits[0].site_key == hits[1].site_key
        key = hits[0].site_key
        report = cast(
            dict[str, object],
            {
                "hits": [
                    {
                        "path": hit.path,
                        "owner": hit.owner,
                        "kind": hit.kind,
                        "label": hit.label,
                        "structural_fingerprint": hit.structural_fingerprint,
                        "identity_fingerprint": hit.identity_fingerprint,
                    }
                    for hit in hits
                ]
            },
        )
        assert site_multiplicities(report) == {key: 2}
        baseline = cast(dict[str, object], {"banked_sites": [key]})
        assert any(
            "identity multiplicity mismatch" in item
            for item in evaluate_against_baseline(report, baseline)
        )
        counted = baseline_payload(report)
        assert counted["banked_site_multiplicities"] == {key: 2}
        assert evaluate_against_baseline(report, counted) == []

    def test_async_def_is_hard_zero(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="async def load():\n    return 1\n",
        )
        assert any(hit.kind == "async_def" for hit in hits)

    def test_asyncio_create_task_is_hard_zero(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="import asyncio\nasyncio.create_task(coro())\n",
        )
        assert any(hit.kind == "async_create_task" for hit in hits)

    def test_comment_and_string_literal_are_not_flagged(self) -> None:
        text = (
            '"""Do NOT use except Exception here."""\n'
            "# except*: Exception\n"
            "msg = 'async def banned'\n"
        )
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert hits == []

    def test_injected_offender_exceeds_baseline(self) -> None:
        report = cast(dict[str, Any], _cached_report())
        baseline = {"banked_sites": list(bankable_site_keys(cast(dict[str, object], report)))}
        injected_report = dict(report)
        injected_hits = list(report["hits"]) if isinstance(report["hits"], list) else []
        injected_hits.append(
            {
                "path": _SAMPLE,
                "module": "lawvm.core.tree_ops",
                "line": 99999,
                "kind": "exc_production_assert",
                "label": "assert",
                "snippet": "assert False",
            }
        )
        injected_report["hits"] = injected_hits
        violations = evaluate_against_baseline(cast(dict[str, object], injected_report), cast(dict[str, object], baseline))
        assert any("NEW bankable site:" in item for item in violations)


class TestSemanticExcLazyAsyncShardOwnership:
    def test_inventory_script_in_core_discipline_shard(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "scripts/inventory_semantic_exc_lazy_async.py" in TOOLING_SHARD_PATHS
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/inventory_semantic_exc_lazy_async.py"
        ]
        assert "test_core_exc_lazy_async_ratchet.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]


def _update_baseline() -> None:
    report = cast(dict[str, Any], _cached_report())
    if hard_zero_residuals(report) or hard_zero_hits(report):
        raise SystemExit(
            f"Refusing to bank hard-zero residuals/hits: "
            f"residuals={hard_zero_residuals(report)} hits={hard_zero_hits(report)}"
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
