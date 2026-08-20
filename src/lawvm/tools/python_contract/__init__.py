"""LawVM Python contract tooling (LAWVM-PY-CONTRACT-1).

Evidence / static extraction only. Does not grant replay, serving, publication,
or checker independence. Runtime semantic behavior must not depend on these
declarations.
"""

from __future__ import annotations

from . import refinement_examples as refinement_examples
from . import seeded_verifiers as seeded_verifiers
from .extract import extract_contracts_from_source
from .ir import ContractBundle, ContractSubject
from .report import build_obligation_report

__all__ = [
    "ContractBundle",
    "ContractSubject",
    "build_obligation_report",
    "extract_contracts_from_source",
    "refinement_examples",
    "seeded_verifiers",
]
