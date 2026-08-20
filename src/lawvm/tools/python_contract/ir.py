"""Closed Contract IR carriers for LAWVM-PY-CONTRACT-1."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractSubject:
    module: str
    qualname: str
    lineno: int
    contract_id: str


@dataclass(frozen=True, slots=True, kw_only=True)
class RefinementObligation:
    rule_id: str
    target: str


@dataclass(frozen=True, slots=True, kw_only=True)
class FunctionContract:
    subject: ContractSubject
    requires: tuple[str, ...]
    ensures: tuple[str, ...]
    effects: tuple[str, ...]
    nonclaims: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractBundle:
    functions: tuple[FunctionContract, ...]
    refinements: tuple[RefinementObligation, ...]
    diagnostics: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ObligationReport:
    schema_id: str
    schema_version: int
    subjects: tuple[str, ...]
    function_contracts: tuple[dict[str, object], ...]
    refinements: tuple[dict[str, object], ...]
    diagnostics: tuple[str, ...]
    proof_strength: str
    nonclaims: tuple[str, ...]
