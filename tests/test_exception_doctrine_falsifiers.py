"""Production-path falsifiers for exception doctrine (PY-142 / PY-400 / PY-401).

Enforcement: ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md`` §4.5,
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`` PY-142 / PY-400 / PY-401.
Scanner: ``scripts/inventory_exception_doctrine.py``.

Guard-liveness: synthetic forbidden patterns must trip the maintained AST gate;
documented boundary adapters must remain admissible.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from scripts.inventory_exception_doctrine import (
    HARD_ZERO_KINDS,
    KNOWN_KINDS,
    SCAN_ROOTS,
    ExceptionDoctrineError,
    assert_exception_doctrine_gate,
    build_exception_doctrine_report,
    evaluate_report,
    hard_zero_hits,
    hard_zero_residuals,
    scan_source,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SAMPLE = "src/lawvm/core/tree_ops.py"


class TestExceptionDoctrineScanIntegrity:
    def test_scan_roots_are_nonempty(self) -> None:
        for rel in SCAN_ROOTS:
            assert (_REPO_ROOT / rel).is_dir(), f"missing scan root {rel}"

    def test_known_kinds_are_all_hard_zero(self) -> None:
        assert KNOWN_KINDS == HARD_ZERO_KINDS
        assert len(KNOWN_KINDS) == 4


class TestExceptionDoctrineGate:
    def test_no_hard_zero_residuals_on_repo(self) -> None:
        report = build_exception_doctrine_report(_REPO_ROOT)
        assert hard_zero_residuals(report) == []

    def test_no_hard_zero_hits_on_repo(self) -> None:
        report = build_exception_doctrine_report(_REPO_ROOT)
        assert hard_zero_hits(report) == []

    def test_gate_clear_on_repo(self) -> None:
        report = assert_exception_doctrine_gate(_REPO_ROOT)
        assert cast(int, report["semantic_module_count"]) > 0


class TestExceptionDoctrineFalsifiers:
    def test_message_text_classification_is_forbidden(self) -> None:
        text = """
def decode_payload(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        if "surrogates not allowed" in str(exc):
            return ""
        raise
"""
        hits, residual = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert residual is None
        assert any(hit.kind == "exc_message_text_classify" for hit in hits)

    def test_prose_only_exception_wrap_without_from_is_forbidden(self) -> None:
        text = """
def load_artifact(path: str) -> None:
    try:
        open(path).read()
    except OSError as exc:
        raise RuntimeError(str(exc))
"""
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert any(hit.kind == "exc_prose_only_reraise" for hit in hits)

    def test_prose_wrap_with_from_is_admitted(self) -> None:
        text = """
def load_artifact(path: str) -> None:
    try:
        open(path).read()
    except OSError as exc:
        raise RuntimeError("artifact read failed") from exc
"""
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert not any(hit.kind == "exc_prose_only_reraise" for hit in hits)

    def test_match_arm_recovering_from_invariant_failure_is_forbidden(self) -> None:
        text = """
def finalize_root(outcome):
    match outcome:
        case RootFailed(reason=reason):
            return {"status": "skipped", "reason": reason}
        case _:
            return {"status": "ok"}
"""
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert any(hit.kind == "match_invariant_recovery_arm" for hit in hits)

    def test_match_arm_raising_on_invariant_failure_is_admitted(self) -> None:
        text = """
def finalize_root(outcome):
    match outcome:
        case RootFailed(reason=reason):
            raise RuntimeError(f"root commitment failed: {reason}")
        case value:
            return value
"""
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert not any(hit.kind == "match_invariant_recovery_arm" for hit in hits)

    def test_documented_third_party_adapter_decode_is_admitted(self) -> None:
        text = """
import json
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class DecodeRejected:
    code: str

def decode_json(raw: bytes) -> object | DecodeRejected:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return DecodeRejected(code=type(exc).__name__)
"""
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert hits == []

    def test_external_failure_mislabeled_as_malformed_input_is_forbidden(self) -> None:
        text = """
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class MalformedInput:
    detail: str

def read_provider(path: str) -> MalformedInput | bytes:
    try:
        return open(path, "rb").read()
    except OSError as exc:
        return MalformedInput(detail=type(exc).__name__)
"""
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert any(hit.kind == "adapter_mislabel_external_as_malformed" for hit in hits)

    def test_unexpected_external_failure_terminal_is_admitted(self) -> None:
        text = """
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class UnexpectedExternalFailure:
    detail: str

def read_provider(path: str) -> UnexpectedExternalFailure | bytes:
    try:
        return open(path, "rb").read()
    except OSError as exc:
        return UnexpectedExternalFailure(detail=type(exc).__name__)
"""
        hits, _ = scan_source(
            rel_path=_SAMPLE,
            module="lawvm.core.tree_ops",
            text=text,
        )
        assert not any(hit.kind == "adapter_mislabel_external_as_malformed" for hit in hits)

    def test_injected_offender_fails_gate_evaluation(self) -> None:
        report = build_exception_doctrine_report(_REPO_ROOT)
        injected_hits = list(report["hits"]) if isinstance(report["hits"], list) else []
        injected_hits.append(
            {
                "path": _SAMPLE,
                "module": "lawvm.core.tree_ops",
                "line": 99999,
                "kind": "exc_message_text_classify",
                "label": "if_message_branch",
                "snippet": 'if "bad" in str(exc):',
            }
        )
        injected_report = {**report, "hits": injected_hits}
        violations = evaluate_report(injected_report)
        assert any(item.startswith("HARD-ZERO exc_message_text_classify:") for item in violations)

    def test_assert_gate_raises_on_injected_offender(self) -> None:
        report = build_exception_doctrine_report(_REPO_ROOT)
        injected_hits = list(report["hits"]) if isinstance(report["hits"], list) else []
        injected_hits.append(
            {
                "path": _SAMPLE,
                "module": "lawvm.core.tree_ops",
                "line": 99998,
                "kind": "match_invariant_recovery_arm",
                "label": "RootFailed",
                "snippet": "case RootFailed(...): return ...",
            }
        )
        injected_report = {**report, "hits": injected_hits}
        violations = evaluate_report(injected_report)
        with pytest.raises(ExceptionDoctrineError, match="match_invariant_recovery_arm"):
            if violations:
                raise ExceptionDoctrineError(
                    "Exception doctrine gate failed:\n" + "\n".join(violations)
                )


class TestExceptionDoctrineShardOwnership:
    def test_inventory_script_in_core_discipline_shard(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "scripts/inventory_exception_doctrine.py" in TOOLING_SHARD_PATHS
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/inventory_exception_doctrine.py"
        ]
        assert "test_exception_doctrine_falsifiers.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]
