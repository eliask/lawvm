"""Lifecycle tests for caches owned by one FI amendment snapshot."""

from types import SimpleNamespace
from typing import Any, cast

import pytest

from lawvm.core import elaboration_context
from lawvm.finland import frontend_compile, process_pipeline, scope
from lawvm.finland.replay_cache_scope import fi_amendment_cache_scope

def _seed_amendment_local_caches() -> None:
    cited_key = frontend_compile._CitedScopeCacheKey(
        parent_id="parent",
        cited_id="2000/1",
        master_identity=1,
        parse_totality_policy_key="off",
    )
    frontend_compile._store_cited_scope_cache(cited_key, {"1": (None, "1")})

    provision_index = object()
    cast(Any, elaboration_context._REPLAY_LOOKUPS_BY_PROVISION_INDEX_CACHE)[
        id(provision_index)
    ] = (
        provision_index,
        cast(Any, object()),
    )

    root = object()
    scope._CHAPTER_SECTION_INDEX_CACHE[(id(root), 0)] = (
        cast(Any, root),
        cast(Any, object()),
    )


def _assert_amendment_local_caches_are_empty() -> None:
    assert not frontend_compile._cited_scope_cache
    assert not elaboration_context._REPLAY_LOOKUPS_BY_PROVISION_INDEX_CACHE
    assert not scope._CHAPTER_SECTION_INDEX_CACHE


def test_fi_amendment_cache_scope_clears_all_owned_caches_on_failure() -> None:
    _seed_amendment_local_caches()

    with pytest.raises(RuntimeError, match="synthetic amendment failure"):
        with fi_amendment_cache_scope():
            raise RuntimeError("synthetic amendment failure")

    _assert_amendment_local_caches_are_empty()


def test_public_amendment_entrypoint_cleans_before_resolution_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production one-amendment boundary covers source resolution too."""

    _seed_amendment_local_caches()

    def fail_resolution(_request: object, _sinks: object | None = None) -> object:
        raise RuntimeError("synthetic resolution failure")

    monkeypatch.setattr(
        process_pipeline,
        "resolve_process_amendment_call",
        fail_resolution,
    )

    with pytest.raises(RuntimeError, match="synthetic resolution failure"):
        process_pipeline.process_muutoslaki(
            cast(
                Any,
                SimpleNamespace(
                    amendment_id="synthetic/cache-scope",
                    source_formula_occurrence_request=None,
                ),
            )
        )

    _assert_amendment_local_caches_are_empty()
