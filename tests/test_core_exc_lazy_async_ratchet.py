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
    count_named_swallow_call_sites,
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

    def test_scan_roots_cover_core_and_substrate(self) -> None:
        assert set(SCAN_ROOTS) == {"src/lawvm/core", "src/lawvm/substrate"}

    def test_known_kinds_partition_bankable_and_hard_zero(self) -> None:
        assert BANKABLE_KINDS | _HARD_ZERO_HIT_KINDS == KNOWN_KINDS
        assert BANKABLE_KINDS.isdisjoint(_HARD_ZERO_HIT_KINDS)

    def test_day_one_exc_lazy_async_kinds_present(self) -> None:
        assert {
            "exc_broad_handler",
            "exc_production_assert",
            "lazy_public_generator",
            "lazy_private_generator",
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
            "`uv run python -m scripts.inventory_semantic_exc_lazy_async "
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

    def test_contextmanager_generator_is_owned_by_cm_curtain(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=(
                "from contextlib import contextmanager\n"
                "@contextmanager\n"
                "def scope():\n    yield\n"
            ),
        )
        assert hits == []

    def test_non_contextlib_contextmanager_generator_is_a_lazy_generator(self) -> None:
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text="from mylib import contextmanager\n@contextmanager\ndef scope():\n    yield\n",
        )
        assert [hit.kind for hit in hits] == ["lazy_public_generator"]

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


_NAMED_SWALLOW_PATH = "src/lawvm/core/named_swallow.py"
_NAMED_SWALLOW_SRC = (
    "from contextlib import contextmanager\n"
    "@contextmanager\n"
    "def named_swallow(*, default):\n"
    '    """Doc."""\n'
    "    try:\n"
    "        yield default\n"
    "    except _PROGRAMMING_BUG_EXCEPTIONS:\n"
    "        raise\n"
    "    except Exception as exc:\n"
    "        emit(exc)\n"
    "        return\n"
)


def _broad(path: str, text: str) -> list[str]:
    hits, residual = scan_source(rel_path=path, module="m", text=text)
    assert residual is None
    return [h.kind for h in hits if h.kind == "exc_broad_handler"]


class TestNamedSwallowCategorical:
    def test_exact_primitive_is_not_counted(self) -> None:
        assert _broad(_NAMED_SWALLOW_PATH, _NAMED_SWALLOW_SRC) == []

    def test_same_function_at_another_path_is_flagged(self) -> None:
        assert _broad("src/lawvm/core/other.py", _NAMED_SWALLOW_SRC) == ["exc_broad_handler"]

    def test_nested_in_class_is_flagged(self) -> None:
        text = "class C:\n" + "".join(
            "    " + line + "\n" for line in _NAMED_SWALLOW_SRC.splitlines()[1:]
        )
        text = "from contextlib import contextmanager\n" + text
        assert _broad(_NAMED_SWALLOW_PATH, text) == ["exc_broad_handler"]

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda t: t.replace("yield default", "yield 1"),
            lambda t: t.replace("@contextmanager\n", ""),
            lambda t: t.replace("        raise\n", "        pass\n"),
            lambda t: t.replace("_PROGRAMMING_BUG_EXCEPTIONS", "ValueError"),
            lambda t: t.replace(
                "        return\n", "        return\n    finally:\n        cleanup()\n"
            ),
            lambda t: t.replace(
                "    except Exception as exc:", "    except KeyError:\n        pass\n    except Exception as exc:"
            ),
        ],
        ids=["yield-other", "no-decorator", "first-handler-swallows", "wrong-first-type", "finally", "extra-handler"],
    )
    def test_changed_shape_is_flagged(self, mutate: Any) -> None:
        mutated = mutate(_NAMED_SWALLOW_SRC)
        assert mutated != _NAMED_SWALLOW_SRC
        assert _broad(_NAMED_SWALLOW_PATH, mutated) == ["exc_broad_handler"]

    def test_real_primitive_is_categorical(self) -> None:
        text = (_REPO_ROOT / _NAMED_SWALLOW_PATH).read_text(encoding="utf-8")
        assert _broad(_NAMED_SWALLOW_PATH, text) == []

    def test_call_site_count_is_no_growth(self) -> None:
        count = count_named_swallow_call_sites(_REPO_ROOT)
        assert count == _NAMED_SWALLOW_CALL_SITES, (
            f"named_swallow call sites: {count}, expected {_NAMED_SWALLOW_CALL_SITES}. "
            "Growth is forbidden; after a shrink lower _NAMED_SWALLOW_CALL_SITES. "
            "Sites become narrow handlers over time (PY-401)."
        )


# 5 ``named_swallow`` (finland/graph.py x4, substrate/worker_pool.py) and
# 5 ``swallow_call`` (sweden/fetch.py, finland/transparent_store.py,
# new_zealand/dry_run.py, finland/corpus.py, estonia/spec_ledger_adapter.py).
_NAMED_SWALLOW_CALL_SITES = 10


def _swallow_count(tmp_path: Path, text: str, rel: str = "src/lawvm/x/m.py") -> int:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return count_named_swallow_call_sites(tmp_path)


class TestNamedSwallowCount:
    @pytest.mark.parametrize(
        "text",
        [
            "from lawvm.core.named_swallow import named_swallow\nwith named_swallow(default=0):\n    pass\n",
            "from lawvm.core.named_swallow import swallow_call\nswallow_call(f, rule_id='r', default=0)\n",
            "from lawvm.core.named_swallow import swallow_call as sc\nsc(f, rule_id='r', default=0)\n",
            "import lawvm.core.named_swallow as ns\nns.swallow_call(f, rule_id='r', default=0)\n",
            "import lawvm.core.named_swallow\nlawvm.core.named_swallow.named_swallow(default=0)\n",
            "from lawvm.core import named_swallow as mod\nmod.named_swallow(default=0)\n",
            "from lawvm.core.named_swallow import *\nswallow_call(f, rule_id='r', default=0)\n",
            "from lawvm.core.named_swallow import named_swallow\ncontain = named_swallow\n",
        ],
        ids=["direct", "wrapper", "from-alias", "module-alias", "module-path", "module-from-core", "star", "passed-on"],
    )
    def test_each_entry_point_form_counts_once(self, tmp_path: Path, text: str) -> None:
        assert _swallow_count(tmp_path, text) == 1

    def test_builder_and_unrelated_names_do_not_count(self, tmp_path: Path) -> None:
        text = (
            "from lawvm.core.named_swallow import build_named_swallow_finding\n"
            "build_named_swallow_finding(exc)\n"
            "def named_swallow():\n    return 0\n"
            "named_swallow()\n"
        )
        assert _swallow_count(tmp_path, text) == 0

    def test_primitive_module_itself_is_not_a_site(self, tmp_path: Path) -> None:
        text = "def swallow_call(fn):\n    with named_swallow(default=0):\n        return fn()\n"
        assert _swallow_count(tmp_path, text, rel="src/lawvm/core/named_swallow.py") == 0


def _iter_returns(text: str) -> list[str]:
    hits, residual = scan_source(rel_path=_SAMPLE, module="m", text=text)
    assert residual is None
    return [h.owner for h in hits if h.kind == "lazy_return_iterator"]


class TestContainerIterCategorical:
    def test_mapping_over_declared_field_is_not_counted(self) -> None:
        text = (
            "from collections.abc import Mapping\n"
            "class M(Mapping[str, int]):\n"
            "    _data: dict[str, int]\n"
            "    def __iter__(self):\n"
            "        return iter(self._data)\n"
        )
        assert _iter_returns(text) == []

    def test_attribute_style_base_and_local_tuple_is_not_counted(self) -> None:
        text = (
            "import collections.abc\n"
            "class S(collections.abc.Sequence):\n"
            "    _items: tuple[tuple[str, int], ...]\n"
            "    def __iter__(self):\n"
            "        keys = tuple(k for k, _v in self._items)\n"
            "        return iter(keys)\n"
        )
        assert _iter_returns(text) == []

    def test_non_container_base_is_counted(self) -> None:
        text = (
            "class M:\n"
            "    _data: dict[str, int]\n"
            "    def __iter__(self):\n"
            "        return iter(self._data)\n"
        )
        assert _iter_returns(text) == ["M.__iter__"]

    def test_non_abc_mapping_base_is_counted(self) -> None:
        text = (
            "from typing import Mapping\n"
            "class M(Mapping):\n"
            "    _data: dict[str, int]\n"
            "    def __iter__(self):\n"
            "        return iter(self._data)\n"
        )
        assert _iter_returns(text) == ["M.__iter__"]

    def test_undeclared_field_is_counted(self) -> None:
        text = (
            "from collections.abc import Mapping\n"
            "class M(Mapping):\n"
            "    def __iter__(self):\n"
            "        return iter(self._data)\n"
        )
        assert _iter_returns(text) == ["M.__iter__"]

    def test_iter_of_method_result_or_other_object_is_counted(self) -> None:
        text = (
            "from collections.abc import Mapping\n"
            "class M(Mapping):\n"
            "    _data: dict[str, int]\n"
            "    def __iter__(self):\n"
            "        return iter(self.compute())\n"
            "class N(Mapping):\n"
            "    _data: dict[str, int]\n"
            "    def __iter__(self):\n"
            "        return iter(other._data)\n"
        )
        assert _iter_returns(text) == ["M.__iter__", "N.__iter__"]

    def test_local_not_a_tuple_of_fields_is_counted(self) -> None:
        text = (
            "from collections.abc import Mapping\n"
            "class M(Mapping):\n"
            "    _data: dict[str, int]\n"
            "    def __iter__(self):\n"
            "        keys = list(self._data)\n"
            "        return iter(keys)\n"
        )
        assert _iter_returns(text) == ["M.__iter__"]

    def test_iter_of_field_tuple_is_not_counted(self) -> None:
        text = (
            "from collections.abc import Sequence\n"
            "class S(Sequence):\n"
            "    _items: tuple[tuple[str, int], ...]\n"
            "    def __iter__(self):\n"
            '        """Iterate keys."""\n'
            "        return iter(tuple(k for k, _v in self._items))\n"
            "class T(Sequence):\n"
            "    _items: tuple[str, ...]\n"
            "    def __iter__(self):\n"
            "        return iter(tuple(self._items))\n"
        )
        assert _iter_returns(text) == []

    @pytest.mark.parametrize(
        "body",
        [
            "        return iter(x for x in self._data if keep(x))\n",
            "        return iter(open(self._data))\n",
            "        return iter(tuple(k for k, _v in self._data if k))\n",
            "        return iter(tuple(load(k) for k in self._data))\n",
            "        return iter(tuple(k for k in self._data for _ in self._data))\n",
            "        return iter(tuple(self._data, extra))\n",
            "        keys = tuple(load(k) for k in self._data)\n        return iter(keys)\n",
            "        warm(self)\n        return iter(self._data)\n",
            "        keys = tuple(self._data)\n        warm(keys)\n        return iter(keys)\n",
        ],
    )
    def test_iter_beyond_a_field_projection_is_counted(self, body: str) -> None:
        text = (
            "from collections.abc import Mapping\n"
            "class M(Mapping):\n"
            "    _data: dict[str, int]\n"
            "    def __iter__(self):\n" + body
        )
        assert _iter_returns(text) == ["M.__iter__"]

    @pytest.mark.parametrize(
        "body",
        [
            "        return iter(tuple(self for self.cursor in self._data))\n",
            "        return iter(tuple(k for k, self._seen[k] in self._data))\n",
            "        return iter(tuple(k for (k, *self.rest) in self._data))\n",
        ],
        ids=["attribute-target", "subscript-target", "starred-attribute-target"],
    )
    def test_comprehension_storing_outside_its_names_is_counted(self, body: str) -> None:
        text = (
            "from collections.abc import Mapping\n"
            "class M(Mapping):\n"
            "    _data: dict[str, int]\n"
            "    def __iter__(self):\n" + body
        )
        assert _iter_returns(text) == ["M.__iter__"]

    @pytest.mark.parametrize(
        "rebinding",
        [
            "iter = list\n",
            "tuple = list\n",
            "from itertools import chain as iter\n",
            "def tuple(x):\n    return x\n",
            "def _install():\n    global iter\n    iter = list\n",
        ],
        ids=["assign-iter", "assign-tuple", "import-as-iter", "def-tuple", "global-iter"],
    )
    def test_rebound_iter_or_tuple_in_module_is_counted(self, rebinding: str) -> None:
        text = (
            "from collections.abc import Mapping\n"
            + rebinding
            + "class M(Mapping):\n"
            "    _data: dict[str, int]\n"
            "    def __iter__(self):\n"
            "        return iter(tuple(self._data))\n"
        )
        assert _iter_returns(text) == ["M.__iter__"]

    def test_extra_parameter_is_counted(self) -> None:
        text = (
            "from collections.abc import Mapping\n"
            "class M(Mapping):\n"
            "    _data: dict[str, int]\n"
            "    def __iter__(self, source=None):\n"
            "        return iter(self._data)\n"
        )
        assert _iter_returns(text) == ["M.__iter__"]

    def test_other_method_name_is_counted(self) -> None:
        text = (
            "from collections.abc import Mapping\n"
            "class M(Mapping):\n"
            "    _data: dict[str, int]\n"
            "    def keys_iter(self):\n"
            "        return iter(self._data)\n"
        )
        assert _iter_returns(text) == ["M.keys_iter"]

    def test_real_frozen_containers_are_categorical(self) -> None:
        for rel, cls in (
            ("src/lawvm/core/frozen_values.py", "FrozenDict"),
            ("src/lawvm/core/totalization.py", "_FrozenTotalizationRows"),
        ):
            text = (_REPO_ROOT / rel).read_text(encoding="utf-8")
            hits, residual = scan_source(rel_path=rel, module="m", text=text)
            assert residual is None
            assert f"{cls}.__iter__" not in {
                h.owner for h in hits if h.kind == "lazy_return_iterator"
            }
            assert f"class {cls}(" in text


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
