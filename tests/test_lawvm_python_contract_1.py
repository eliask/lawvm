"""Static extraction regressions plus test-owned verifier tripwires.

The AST fixtures and seeded CrossHair/Z3 examples prove only these test
helpers. They do not certify production kernels or mint authority.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from lawvm.tools.python_contract.extract import (
    ContractExtractionError,
    extract_contracts_from_source,
)
from lawvm.tools.python_contract.ir import RefinementObligation
from lawvm.tools.python_contract.obligations import PILOT_BOUND_SYMBOLS
from lawvm.tools.python_contract.report import (
    build_obligation_report,
    report_as_json,
    validate_pilot_binding,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _hash_length_counterexample(text: str) -> None:
    """Seeded assertion counterexample: claims every digest has length 32."""
    assert isinstance(text, str)
    from lawvm.core.ir import IRNode
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.semantic_types import IRNodeKind

    node = IRNode(kind=IRNodeKind.CONTENT, text=text)
    digest = irnode_content_hash(node)
    assert len(digest) == 32, "seeded_sha256_length_mismatch"


def _duplicate_population_unsat() -> bool:
    """Return True when forcing duplicate keys contradicts Distinct."""
    from z3 import Distinct, Ints, Solver, sat

    a, b = Ints("a b")
    solver = Solver()
    solver.add(Distinct(a, b))
    solver.add(a == b)
    return solver.check() != sat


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
Bad = Annotated[str, RefinedBy(rule_id="not_registered")]
"""
        with pytest.raises(ContractExtractionError, match="unknown RefinedBy"):
            extract_contracts_from_source(source, module="demo")

    def test_refined_by_is_extracted_from_source_without_runtime_carriers(self) -> None:
        source = """
from typing import Annotated
ExactIsoDate = Annotated[str, RefinedBy(rule_id="exact_iso_date")]
"""
        bundle = extract_contracts_from_source(source, module="demo")
        assert bundle.refinements == (
            RefinementObligation(rule_id="exact_iso_date", target="demo:ExactIsoDate"),
        )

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
        errors = validate_pilot_binding(
            ContractBundle(functions=(orphan,), refinements=(), diagnostics=())
        )
        assert any("unbound pilot symbol" in e for e in errors)


class TestPilotObligationReport:
    def test_pinned_report_binds_all_symbols(self) -> None:
        report = build_obligation_report(_REPO_ROOT)
        assert set(report.subjects) == set(PILOT_BOUND_SYMBOLS)
        assert report.schema_id == "lawvm.python_contract_ir"
        assert "checker_independence" in report.nonclaims
        assert report.refinements == ()
        payload = json.loads(report_as_json(report))
        assert payload["schema_version"] == 1
        assert payload["refinements"] == []
        ids = {row["contract_id"] for row in payload["function_contracts"]}
        assert "core.tree_ops.replace_at@1" in ids
        assert "core.ir_helpers.irnode_content_hash@1" in ids

    def test_report_wrapper_does_not_emit_test_owned_refinements(self) -> None:
        completed = subprocess.run(
            [
                sys.executable,
                str(_REPO_ROOT / "scripts/lawvm_python_contract_report.py"),
                "--repo-root",
                str(_REPO_ROOT),
            ],
            check=True,
            capture_output=True,
            cwd=_REPO_ROOT,
            text=True,
            timeout=30,
        )
        payload = json.loads(completed.stdout)
        assert set(payload["subjects"]) == set(PILOT_BOUND_SYMBOLS)
        assert payload["refinements"] == []
        assert payload["nonclaims"] == [
            "source_authority",
            "publication_authority",
            "checker_independence",
            "serving_cutover",
            "legal_target_authority",
        ]
        assert all(
            marker not in completed.stdout
            for marker in (
                "ExactIsoDate",
                "Sha256HexRoot",
                "refinement_examples.py",
            )
        )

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
        assert _duplicate_population_unsat() is True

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
        checkables = list(analyze_function(_hash_length_counterexample, opts))
        assert checkables, (
            "expected CrossHair AssertsParser checkables; leading typed "
            "precondition assert required before non-assert body"
        )
        failures: list[str] = []
        for chk in checkables:
            for msg in chk.analyze():
                if (
                    msg.state is MessageType.EXEC_ERR
                    and msg.message.startswith(
                        "AssertionError: seeded_sha256_length_mismatch"
                    )
                ):
                    failures.append(f"{msg.state.name}: {msg.message}")
        assert failures, "expected the named seeded assertion, not a tool error"
        with pytest.raises(AssertionError, match="seeded_sha256_length_mismatch"):
            _hash_length_counterexample("")
