"""LAWVM-PY-CONTRACT-1 acceptance: extract → IR → report + seeded verifiers.

Does not mint replay/serving/publication authority. CrossHair seeded failure
and Z3 duplicate-population unsat prove the verifier lane can trip; they do
not certify the production kernels.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lawvm.tools.python_contract.extract import (
    ContractExtractionError,
    extract_contracts_from_source,
)
from lawvm.tools.python_contract.obligations import PILOT_BOUND_SYMBOLS
from lawvm.tools.python_contract.report import (
    build_obligation_report,
    report_as_json,
    validate_pinned_binding,
)
from lawvm.tools.python_contract.seeded_verifiers import (
    seeded_crosshair_hash_length_bug,
    seeded_z3_population_duplicate_unsat,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]


class TestContractExtraction:
    def test_unknown_obligation_fails_loud(self) -> None:
        source = '''
def demo(x: int) -> int:
    """
    lawvm-contract: demo.unknown@1
    requires:
      - not_a_real_obligation
    ensures:
      - hash_deterministic_hex_or_empty
    effects:
      - pure
    nonclaims:
      - checker_independence
    """
    return x
'''
        with pytest.raises(ContractExtractionError, match="unknown obligation"):
            extract_contracts_from_source(source, module="demo")

    def test_malformed_item_line_fails_loud(self) -> None:
        source = '''
def demo(x: int) -> int:
    """
    lawvm-contract: demo.bad@1
    requires:
      this is not a dash item
    ensures:
      - hash_deterministic_hex_or_empty
    effects:
      - pure
    nonclaims:
      - checker_independence
    """
    return x
'''
        with pytest.raises(ContractExtractionError, match="non-item line"):
            extract_contracts_from_source(source, module="demo")

    def test_refined_by_unknown_rule_fails(self) -> None:
        source = """
from typing import Annotated
from lawvm.tools.python_contract.primitives import RefinedBy
Bad = Annotated[str, RefinedBy(rule_id="not_registered")]
"""
        with pytest.raises(ContractExtractionError, match="unknown RefinedBy"):
            extract_contracts_from_source(source, module="demo")

    def test_orphan_pinned_binding_fails(self) -> None:
        from lawvm.tools.python_contract.ir import (
            ContractBundle,
            ContractSubject,
            FunctionContract,
        )

        orphan = FunctionContract(
            subject=ContractSubject(
                module="lawvm.core.tree_ops",
                qualname="not_a_pilot",
                lineno=1,
                contract_id="core.tree_ops.not_a_pilot@1",
            ),
            requires=(),
            ensures=(),
            effects=("pure",),
            nonclaims=("checker_independence",),
        )
        errors = validate_pinned_binding(
            ContractBundle(functions=(orphan,), refinements=(), diagnostics=())
        )
        assert any("unbound pilot symbol" in e for e in errors)


class TestPilotObligationReport:
    def test_pinned_report_binds_all_symbols(self) -> None:
        report = build_obligation_report(_REPO_ROOT)
        assert set(report.subjects) == set(PILOT_BOUND_SYMBOLS)
        assert report.schema_id == "lawvm.python_contract_ir"
        assert "checker_independence" in report.nonclaims
        assert report.refinements  # ExactIsoDate / Sha256HexRoot
        payload = json.loads(report_as_json(report))
        assert payload["schema_version"] == 1
        ids = {row["contract_id"] for row in payload["function_contracts"]}
        assert "core.tree_ops.replace_at@1" in ids
        assert "core.ir_helpers.irnode_content_hash@1" in ids

    def test_runtime_semantics_unchanged_smoke(self) -> None:
        from lawvm.core.ir import IRNode
        from lawvm.core.ir_helpers import irnode_content_hash
        from lawvm.core.semantic_types import IRNodeKind
        from lawvm.core.tree_ops import find, replace_at, resolve

        tree = IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="a"),),
        )
        path = find(tree, "section", "1")
        assert path is not None
        node = resolve(tree, path)
        assert node is not None and node.text == "a"
        replaced = replace_at(
            tree, path, IRNode(kind=IRNodeKind.SECTION, label="1", text="b")
        )
        replaced_node = resolve(replaced, path)
        assert replaced_node is not None
        assert replaced_node.text == "b"
        digest = irnode_content_hash(node)
        assert len(digest) == 64
        assert irnode_content_hash(None) == ""


class TestSeededVerifiers:
    def test_z3_seeded_duplicate_population_unsat(self) -> None:
        pytest.importorskip("z3")
        assert seeded_z3_population_duplicate_unsat() is True

    @pytest.mark.slow
    def test_crosshair_finds_seeded_hash_length_bug(self) -> None:
        pytest.importorskip("crosshair")
        from crosshair.core_and_libs import AnalysisKind, analyze_function
        from crosshair.options import AnalysisOptionSet
        from crosshair.statespace import MessageType

        opts = AnalysisOptionSet(
            analysis_kind=[AnalysisKind.asserts],
            per_condition_timeout=20.0,
            per_path_timeout=15.0,
        )
        fail_states = frozenset(
            {MessageType.POST_FAIL, MessageType.EXEC_ERR, MessageType.POST_ERR}
        )
        failures: list[str] = []
        for chk in analyze_function(seeded_crosshair_hash_length_bug, opts):
            for msg in chk.analyze():
                if msg.state in fail_states:
                    failures.append(f"{msg.state.name}: {msg.message}")
        assert failures, "expected CrossHair to find seeded hash-length bug"
