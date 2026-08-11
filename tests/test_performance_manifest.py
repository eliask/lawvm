from __future__ import annotations

import json

import pytest

from lawvm.core.performance_manifest import (
    PerformanceRunManifest,
    PerformanceRunMode,
    content_tree_root,
)


def _manifest() -> PerformanceRunManifest:
    return PerformanceRunManifest(
        workload_id="fi:1992/1535",
        repository_tree_root="a" * 64,
        git_commit="15d7809cf",
        dirty_diff_root="clean",
        dependency_lock_root="b" * 64,
        python_abi="cp314",
        source_bundle_root="c" * 64,
        stage_profile_roots=(("compile", "d" * 64), ("replay", "e" * 64)),
        policy_roots=(("strict", "f" * 64),),
        registry_roots=(("finding", "0" * 64),),
        command=("uv", "run", "lawvm", "profile", "1992/1535"),
        worker_count=1,
        memory_limit_bytes=24 * 1024**3,
        swap_limit_bytes=2 * 1024**3,
        cold_or_warm=PerformanceRunMode.COLD,
        filesystem_cache_state="unknown",
    )


def test_manifest_is_canonical_and_round_trips() -> None:
    manifest = _manifest()
    raw = manifest.canonical_bytes()
    assert PerformanceRunManifest.from_bytes(raw) == manifest
    assert len(manifest.digest) == 64


def test_manifest_rejects_duplicate_or_unknown_fields() -> None:
    raw = _manifest().canonical_bytes().decode()
    duplicate = raw[:-1] + ',"workload_id":"other"}'
    with pytest.raises(ValueError, match="duplicate JSON key"):
        PerformanceRunManifest.from_bytes(duplicate.encode())

    decoded = json.loads(raw)
    decoded["unexpected"] = True
    with pytest.raises(ValueError, match="fields do not match"):
        PerformanceRunManifest.from_bytes(
            json.dumps(decoded, sort_keys=True, separators=(",", ":")).encode()
        )


def test_content_tree_root_is_order_independent_but_duplicate_safe() -> None:
    left = content_tree_root((("src/a.py", b"a"), ("tests/a.py", b"b")))
    right = content_tree_root((("tests/a.py", b"b"), ("src/a.py", b"a")))
    assert left == right
    assert left != content_tree_root((("src/a.py", b"changed"), ("tests/a.py", b"b")))
    with pytest.raises(ValueError, match="duplicate path"):
        content_tree_root((("src/a.py", b"a"), ("src/a.py", b"a")))


def test_content_tree_root_rejects_parent_escape() -> None:
    with pytest.raises(ValueError, match="must be relative"):
        content_tree_root((("../outside", b"x"),))
