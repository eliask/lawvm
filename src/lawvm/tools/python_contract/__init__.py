"""Static Python contract extraction/report tooling.

Evidence / static extraction only. Does not grant replay, serving, publication,
or checker independence. Runtime semantic behavior must not depend on these
declarations.
"""

from .extract import extract_contracts_from_source
from .ir import ContractBundle, ContractSubject
from .report import build_obligation_report

__all__ = [
    "ContractBundle",
    "ContractSubject",
    "build_obligation_report",
    "extract_contracts_from_source",
]
