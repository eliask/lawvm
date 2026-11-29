"""Context-manager suppress/cleanup curtain (PY-401 / PY-404 / Packet1 #8).

Scanner: ``scripts/inventory_context_manager_suppress_cleanup.py``.
Baseline: ``tests/data/context_manager_suppress_cleanup_baseline.json``.

Hard-zero: ``contextlib.suppress``, ``ExitStack``, truthy ``__exit__`` returns,
unowned suppress-via-``@contextmanager``, finally control flow, finally
raise-without-cause. Categorical (not counted, not listed): the sole owned
``named_swallow`` (exact path, qualname, shape) and mechanical ``@contextmanager``
scopes (PY-401). Shrink-only bank: any other non-suppressing ``@contextmanager``.
"""

import argparse
import functools
import json
from pathlib import Path
from typing import Any

import pytest

from scripts.inventory_context_manager_suppress_cleanup import (
    CmSuppressCleanupCurtainError,
    CmSuppressHit,
    bankable_site_keys,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_hits,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    scan_tree,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_context_manager_suppress_cleanup_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def _cached_scan_tree():
    return scan_tree(_REPO_ROOT)
_BASELINE_PATH = _REPO_ROOT / "tests/data/context_manager_suppress_cleanup_baseline.json"

_NAMED_SWALLOW_PATH = "src/lawvm/core/named_swallow.py"
_NAMED_SWALLOW_SRC = (
    "from contextlib import contextmanager\n"
    "@contextmanager\n"
    "def named_swallow(*, default):\n"
    "    try:\n"
    "        yield default\n"
    "    except _PROGRAMMING_BUG_EXCEPTIONS:\n"
    "        raise\n"
    "    except Exception as exc:\n"
    "        emit(exc)\n"
    "        return\n"
)
_CM_PREFIX = "from contextlib import contextmanager\n@contextmanager\ndef scope():\n"


def _cm_kinds(text: str) -> list[str]:
    hits, residual = scan_source(rel_path="src/lawvm/core/x.py", module="m", text=text)
    assert residual is None
    return [h.kind for h in hits]



class TestCmSuppressCleanupCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = _cached_scan_tree()
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_no_hard_zero_hits(self) -> None:
        hits, _residuals = _cached_scan_tree()
        hard = hard_zero_hits(hits)
        assert hard == [], (
            "Hard-zero CM suppress/cleanup sites:\n"
            + "\n".join(f"  {h.path}:{h.line} {h.kind} {h.label}" for h in hard)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_context_manager_suppress_cleanup.py "
            "--update-baseline`."
        )
        hits, residuals = _cached_scan_tree()
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = _cached_scan_tree()
        baseline = load_baseline(_BASELINE_PATH)
        current = set(bankable_site_keys(hits))
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down CM sites — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_real_named_swallow_is_categorical(self) -> None:
        rel = "src/lawvm/core/named_swallow.py"
        text = (_REPO_ROOT / rel).read_text(encoding="utf-8")
        hits, residual = scan_source(rel_path=rel, module="m", text=text)
        assert residual is None
        assert not any(h.label == "named_swallow" for h in hits)

    def test_new_unbanked_mechanical_cm_fails(self) -> None:
        hits = [
            CmSuppressHit(
                path="src/lawvm/core/example.py",
                module="lawvm.core.example",
                line=1,
                kind="cm_contextmanager_non_mechanical",
                label="_fresh",
            )
        ]
        with pytest.raises(CmSuppressCleanupCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_second_same_named_site_in_one_file_is_new(self) -> None:
        """Line-free keys compare as multisets: one banked key covers one site."""
        hits = [
            CmSuppressHit(
                path="src/lawvm/core/example.py",
                module="lawvm.core.example",
                line=line,
                kind="cm_contextmanager_non_mechanical",
                label="scope",
            )
            for line in (10, 40)
        ]
        key = "src/lawvm/core/example.py:cm_contextmanager_non_mechanical:scope"
        banked_once: dict[str, object] = {"banked_sites": [key]}
        banked_twice: dict[str, object] = {"banked_sites": [key, key]}
        with pytest.raises(CmSuppressCleanupCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], banked_once)
        evaluate_against_baseline(hits, [], banked_twice)

    def test_contextlib_suppress_is_hard_zero(self) -> None:
        src = (
            "import contextlib\n"
            "with contextlib.suppress(ValueError):\n"
            "    x = 1\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.kind == "cm_contextlib_suppress" for h in hits)
        with pytest.raises(CmSuppressCleanupCurtainError, match="Hard-zero"):
            evaluate_against_baseline(hits, [], {"banked_sites": []})

    def test_exit_stack_is_hard_zero(self) -> None:
        src = (
            "from contextlib import ExitStack\n"
            "with ExitStack() as stack:\n"
            "    pass\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.kind == "cm_exit_stack" for h in hits)

    def test_truthy_exit_return_is_hard_zero(self) -> None:
        src = (
            "class Sess:\n"
            "    def __enter__(self):\n"
            "        return self\n"
            "    def __exit__(self, *exc):\n"
            "        return True\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.kind == "cm_exit_suppress_return" for h in hits)

    def test_false_exit_return_is_not_suppress(self) -> None:
        src = (
            "class Sess:\n"
            "    def __exit__(self, *exc):\n"
            "        return False\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert not any(h.kind == "cm_exit_suppress_return" for h in hits)

    def test_unowned_suppress_cm_is_hard_zero(self) -> None:
        src = (
            "from contextlib import contextmanager\n"
            "@contextmanager\n"
            "def quiet():\n"
            "    try:\n"
            "        yield\n"
            "    except Exception:\n"
            "        pass\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.kind == "cm_contextmanager_suppress_unowned" for h in hits)

    def test_unowned_suppress_cm_named_swallow_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/other.py", module="m", text=_NAMED_SWALLOW_SRC
        )
        assert residual is None
        assert [h.kind for h in hits] == ["cm_contextmanager_suppress_unowned"]

    def test_owned_named_swallow_is_categorical(self) -> None:
        hits, residual = scan_source(
            rel_path=_NAMED_SWALLOW_PATH, module="m", text=_NAMED_SWALLOW_SRC
        )
        assert residual is None
        assert hits == []

    def test_nested_named_swallow_is_hard_zero(self) -> None:
        text = "class C:\n" + "".join(
            "    " + line + "\n" for line in _NAMED_SWALLOW_SRC.splitlines()[1:]
        )
        text = "from contextlib import contextmanager\n" + text
        hits, _ = scan_source(rel_path=_NAMED_SWALLOW_PATH, module="m", text=text)
        assert [h.kind for h in hits] == ["cm_contextmanager_suppress_unowned"]

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda t: t.replace("yield default", "yield 1"),
            lambda t: t.replace("        raise\n", "        pass\n"),
            lambda t: t.replace("_PROGRAMMING_BUG_EXCEPTIONS", "ValueError"),
            lambda t: t.replace(
                "    except Exception as exc:",
                "    except KeyError:\n        pass\n    except Exception as exc:",
            ),
        ],
        ids=["yield-other", "first-handler-swallows", "wrong-first-type", "extra-handler"],
    )
    def test_changed_named_swallow_shape_is_not_owned(self, mutate: Any) -> None:
        mutated = mutate(_NAMED_SWALLOW_SRC)
        assert mutated != _NAMED_SWALLOW_SRC
        hits, _ = scan_source(rel_path=_NAMED_SWALLOW_PATH, module="m", text=mutated)
        assert [h.kind for h in hits] == ["cm_contextmanager_suppress_unowned"]

    def test_mechanical_try_finally_cm_is_categorical(self) -> None:
        assert _cm_kinds(_CM_PREFIX + "    try:\n        yield\n    finally:\n        release()\n") == []

    def test_yield_under_builtin_open_is_categorical(self) -> None:
        body = "    with open(path, 'a+b') as handle:\n        yield handle\n"
        assert _cm_kinds(_CM_PREFIX + body) == []

    @pytest.mark.parametrize(
        "body",
        [
            "    with lock:\n        yield\n",
            "    with path.open('a+b') as handle:\n        yield handle\n",
            "    with open(path) as handle, quiet():\n        yield handle\n",
            "    try:\n        with acquire():\n            yield\n    finally:\n        release()\n",
        ],
        ids=["name", "attribute-open", "second-item", "under-try"],
    )
    def test_yield_under_other_with_is_not_mechanical(self, body: str) -> None:
        assert _cm_kinds(_CM_PREFIX + body) == ["cm_contextmanager_non_mechanical"]

    def test_yield_under_async_with_is_not_mechanical(self) -> None:
        text = (
            "from contextlib import asynccontextmanager\n@asynccontextmanager\n"
            "async def scope():\n    async with session():\n        yield\n"
        )
        assert _cm_kinds(text) == ["cm_contextmanager_non_mechanical"]

    @pytest.mark.parametrize(
        "shadow",
        ["open = quiet_open\n", "from io_helpers import open\n", "from io_helpers import *\n"],
        ids=["assign", "import", "star-import"],
    )
    def test_yield_under_shadowed_open_is_not_mechanical(self, shadow: str) -> None:
        body = "    with open(path) as handle:\n        yield handle\n"
        assert _cm_kinds(shadow + _CM_PREFIX + body) == ["cm_contextmanager_non_mechanical"]

    def test_except_star_swallow_is_suppressing(self) -> None:
        body = "    try:\n        yield\n    except* ValueError:\n        pass\n"
        assert _cm_kinds(_CM_PREFIX + body) == ["cm_contextmanager_suppress_unowned"]

    def test_except_star_reraise_is_categorical(self) -> None:
        body = "    try:\n        yield\n    except* ValueError:\n        log()\n        raise\n"
        assert _cm_kinds(_CM_PREFIX + body) == []

    @pytest.mark.parametrize(
        "header",
        [
            "import contextlib\n@contextlib.contextmanager\n",
            "import contextlib as cl\n@cl.contextmanager\n",
            "from contextlib import contextmanager as scoped\n@scoped\n",
            "import contextlib\nscoped = contextlib.contextmanager\n@scoped\n",
        ],
        ids=["module-attr", "module-alias", "from-alias", "assigned-alias"],
    )
    def test_contextlib_decorator_forms_are_resolved(self, header: str) -> None:
        text = header + "def quiet():\n    try:\n        yield\n    except Exception:\n        pass\n"
        assert _cm_kinds(text) == ["cm_contextmanager_suppress_unowned"]

    def test_non_contextlib_contextmanager_is_not_a_cm_scope(self) -> None:
        text = (
            "from mylib import contextmanager\n@contextmanager\n"
            "def quiet():\n    try:\n        yield\n    except Exception:\n        pass\n"
        )
        assert _cm_kinds(text) == []

    def test_reraising_handler_cm_is_categorical(self) -> None:
        body = (
            "    try:\n        yield\n    except KeyboardInterrupt:\n"
            "        stop()\n        raise\n    finally:\n        release()\n"
        )
        assert _cm_kinds(_CM_PREFIX + body) == []

    def test_cm_yielding_value_without_return_is_categorical(self) -> None:
        assert _cm_kinds(_CM_PREFIX + "    ex = make()\n    try:\n        yield ex\n    finally:\n        ex.close()\n") == []

    def test_conditional_raise_in_handler_is_suppressing(self) -> None:
        body = (
            "    try:\n        yield\n    except ValueError as exc:\n"
            "        if exc.args:\n            raise\n"
        )
        assert _cm_kinds(_CM_PREFIX + body) == ["cm_contextmanager_suppress_unowned"]

    def test_handler_raising_other_exception_is_suppressing(self) -> None:
        body = (
            "    try:\n        yield\n    except ValueError:\n"
            "        raise RuntimeError('x')\n"
        )
        assert _cm_kinds(_CM_PREFIX + body) == ["cm_contextmanager_suppress_unowned"]

    def test_handler_with_early_return_before_raise_is_suppressing(self) -> None:
        body = (
            "    try:\n        yield\n    except ValueError:\n"
            "        if quiet():\n            return\n        raise\n"
        )
        assert _cm_kinds(_CM_PREFIX + body) == ["cm_contextmanager_suppress_unowned"]

    def test_two_yields_is_not_mechanical(self) -> None:
        body = "    yield 1\n    yield 2\n"
        assert _cm_kinds(_CM_PREFIX + body) == ["cm_contextmanager_non_mechanical"]

    def test_yield_in_loop_is_not_mechanical(self) -> None:
        body = "    for x in xs:\n        yield x\n"
        assert _cm_kinds(_CM_PREFIX + body) == ["cm_contextmanager_non_mechanical"]

    def test_yield_from_is_not_mechanical(self) -> None:
        assert _cm_kinds(_CM_PREFIX + "    yield from other()\n") == [
            "cm_contextmanager_non_mechanical"
        ]

    def test_value_returned_after_yield_is_not_mechanical(self) -> None:
        body = "    try:\n        yield\n    finally:\n        release()\n    return 1\n"
        assert _cm_kinds(_CM_PREFIX + body) == ["cm_contextmanager_non_mechanical"]

    def test_real_resource_scopes_are_categorical(self) -> None:
        for rel, name in (
            ("src/lawvm/core/stage_artifact_store.py", "_publication_lock"),
            ("src/lawvm/substrate/transition_graph_jurisdictions.py", "transition_graph_task_scope"),
            ("src/lawvm/substrate/worker_pool.py", "managed_executor"),
        ):
            text = (_REPO_ROOT / rel).read_text(encoding="utf-8")
            assert f"def {name}(" in text
            hits, residual = scan_source(rel_path=rel, module="m", text=text)
            assert residual is None
            assert not any(h.label == name for h in hits), (rel, name)

    def test_finally_return_is_hard_zero(self) -> None:
        src = "def f():\n    try:\n        return 1\n    finally:\n        return 2\n"
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.kind == "cm_finally_control_flow" for h in hits)

    def test_finally_raise_without_cause_is_hard_zero(self) -> None:
        src = (
            "def f():\n"
            "    try:\n"
            "        raise ValueError('primary')\n"
            "    finally:\n"
            "        raise RuntimeError('cleanup')\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.kind == "cm_finally_raise_replaces" for h in hits)

    def test_finally_raise_from_cause_is_not_replace_flag(self) -> None:
        src = (
            "def f():\n"
            "    try:\n"
            "        raise ValueError('primary')\n"
            "    finally:\n"
            "        try:\n"
            "            cleanup()\n"
            "        except Exception as cleanup_exc:\n"
            "            raise RuntimeError('cleanup') from cleanup_exc\n"
        )
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        # Nested except raise-from is outside finally's direct raise-without-cause
        # on the primary path; the finally body's raise has a cause → not flagged.
        assert not any(h.kind == "cm_finally_raise_replaces" for h in hits)

    def test_wired_to_core_discipline_gates(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "test_context_manager_suppress_cleanup_ratchet.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/inventory_context_manager_suppress_cleanup.py"
        ]
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "tests/data/context_manager_suppress_cleanup_baseline.json"
        ]
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "tests/test_context_manager_suppress_cleanup_ratchet.py"
        ]


def _update_baseline() -> None:
    hits, _residuals = _cached_scan_tree()
    from scripts.inventory_context_manager_suppress_cleanup import _default_site_notes

    payload = baseline_payload(hits, site_notes=_default_site_notes(hits))
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(bankable_site_keys(hits))} sites to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline")
