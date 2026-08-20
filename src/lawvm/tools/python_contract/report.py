"""Deterministic obligation report for LAWVM-PY-CONTRACT-1."""

from __future__ import annotations

import json
from pathlib import Path

from lawvm.tools.python_contract.extract import (
    ContractExtractionError,
    extract_contracts_from_path,
)
from lawvm.tools.python_contract.ir import ContractBundle, ObligationReport
from lawvm.tools.python_contract.obligations import (
    CONTRACT_SCHEMA_ID,
    CONTRACT_SCHEMA_VERSION,
    PILOT_BOUND_SYMBOLS,
)

PILOT_SOURCE_PATHS: tuple[str, ...] = (
    "src/lawvm/core/tree_ops.py",
    "src/lawvm/core/timeline_selection.py",
    "src/lawvm/core/ir_helpers.py",
    "src/lawvm/tools/python_contract/refinement_examples.py",
)

REPORT_NONCLAIMS: tuple[str, ...] = (
    "source_authority",
    "publication_authority",
    "checker_independence",
    "serving_cutover",
    "legal_target_authority",
)


def _symbol_key(module: str, qualname: str) -> str:
    return f"{module}:{qualname}"


def merge_bundles(bundles: list[ContractBundle]) -> ContractBundle:
    functions = tuple(fn for b in bundles for fn in b.functions)
    refinements = tuple(r for b in bundles for r in b.refinements)
    diagnostics = tuple(d for b in bundles for d in b.diagnostics)
    return ContractBundle(
        functions=functions,
        refinements=refinements,
        diagnostics=diagnostics,
    )


def validate_pilot_binding(bundle: ContractBundle) -> list[str]:
    errors: list[str] = []
    seen_ids: set[str] = set()
    bound: set[str] = set()
    for fn in bundle.functions:
        key = _symbol_key(fn.subject.module, fn.subject.qualname)
        bound.add(key)
        if fn.subject.contract_id in seen_ids:
            errors.append(f"duplicate contract id {fn.subject.contract_id!r}")
        seen_ids.add(fn.subject.contract_id)
        if key not in PILOT_BOUND_SYMBOLS:
            if not fn.subject.module.startswith("lawvm.tools.python_contract"):
                errors.append(
                    f"contract on unbound pilot symbol {key} "
                    f"(id={fn.subject.contract_id})"
                )
    missing = sorted(PILOT_BOUND_SYMBOLS - bound)
    for key in missing:
        errors.append(f"missing contract for pilot symbol {key}")
    return errors


def build_obligation_report(repo_root: Path) -> ObligationReport:
    bundles: list[ContractBundle] = []
    for rel in PILOT_SOURCE_PATHS:
        path = repo_root / rel
        if not path.is_file():
            raise ContractExtractionError(f"missing pilot source {rel}")
        bundles.append(extract_contracts_from_path(path, repo_root=repo_root))
    bundle = merge_bundles(bundles)
    bind_errors = validate_pilot_binding(bundle)
    if bind_errors:
        raise ContractExtractionError(
            "pilot binding validation failed:\n" + "\n".join(bind_errors)
        )

    function_rows: list[dict[str, object]] = []
    subjects: list[str] = []
    for fn in sorted(
        bundle.functions,
        key=lambda c: (c.subject.module, c.subject.qualname, c.subject.contract_id),
    ):
        subjects.append(_symbol_key(fn.subject.module, fn.subject.qualname))
        function_rows.append(
            {
                "contract_id": fn.subject.contract_id,
                "module": fn.subject.module,
                "qualname": fn.subject.qualname,
                "lineno": fn.subject.lineno,
                "requires": list(fn.requires),
                "ensures": list(fn.ensures),
                "effects": list(fn.effects),
                "nonclaims": list(fn.nonclaims),
            }
        )
    refinement_rows: list[dict[str, object]] = [
        {"rule_id": r.rule_id, "target": r.target}
        for r in sorted(bundle.refinements, key=lambda x: (x.target, x.rule_id))
    ]
    return ObligationReport(
        schema_id=CONTRACT_SCHEMA_ID,
        schema_version=CONTRACT_SCHEMA_VERSION,
        subjects=tuple(subjects),
        function_contracts=tuple(function_rows),
        refinements=tuple(refinement_rows),
        diagnostics=bundle.diagnostics,
        proof_strength=(
            "static_declaration_extraction; CrossHair/Z3 are separate evidence "
            "lanes and do not mint authority"
        ),
        nonclaims=REPORT_NONCLAIMS,
    )


def report_as_json(report: ObligationReport) -> str:
    payload = {
        "schema_id": report.schema_id,
        "schema_version": report.schema_version,
        "subjects": list(report.subjects),
        "function_contracts": list(report.function_contracts),
        "refinements": list(report.refinements),
        "diagnostics": list(report.diagnostics),
        "proof_strength": report.proof_strength,
        "nonclaims": list(report.nonclaims),
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"
