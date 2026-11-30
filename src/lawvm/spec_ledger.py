"""Run the witness-attribution ledger with a registered or default adapter.

The shared ledger aggregates replay evidence. This runtime entry selects the
request's adapter and loads its source access on demand.
"""

from collections.abc import Callable
from importlib import import_module
from types import ModuleType

from lawvm.semantic.spec_ledger import (
    DivergenceRow as DivergenceRow,
    LedgerAdapter as LedgerAdapter,
    LedgerInputDiagnostic as LedgerInputDiagnostic,
    LedgerInputsFn as LedgerInputsFn,
    Mode as Mode,
    RuleLedgerEntry as RuleLedgerEntry,
    RuleRole as RuleRole,
    SpecLedger as SpecLedger,
    StatuteLedgerInput as StatuteLedgerInput,
    WitnessDisposition as WitnessDisposition,
    _FALSIFYING as _FALSIFYING,
    _registered_ledger_adapter,
    blast_radius as blast_radius,
    build_ledger as build_ledger,
    disposition_for as disposition_for,
    expected_information_gain as expected_information_gain,
    frontier_score as frontier_score,
    register_ledger_adapter as register_ledger_adapter,
    render_markdown as render_markdown,
    suspicion as suspicion,
)

# Loading a default can install archive readers. Load only the requested jurisdiction
# after checking for an explicitly registered adapter.
_DEFAULT_ADAPTER_LOADERS: dict[str, Callable[[], ModuleType]] = {
    "fi": lambda: import_module("lawvm.finland.spec_ledger_adapter"),
    "uk": lambda: import_module("lawvm.uk_legislation.spec_ledger_adapter"),
    "ee": lambda: import_module("lawvm.estonia.acquisition.spec_ledger_bridge"),
    "no": lambda: import_module("lawvm.norway.spec_ledger_adapter"),
    "se": lambda: import_module("lawvm.sweden.spec_ledger_adapter"),
    "eu": lambda: import_module("lawvm.eu.spec_ledger_adapter"),
    "us": lambda: import_module("lawvm.us_federal.spec_ledger_adapter"),
    "nz": lambda: import_module("lawvm.new_zealand.spec_ledger_adapter"),
}


def get_ledger_adapter(jurisdiction: str) -> LedgerAdapter:
    """Return the registered adapter, loading its default only when absent."""
    adapter = _registered_ledger_adapter(jurisdiction)
    if adapter is None and (load_default := _DEFAULT_ADAPTER_LOADERS.get(jurisdiction)) is not None:
        load_default()
        adapter = _registered_ledger_adapter(jurisdiction)
    if adapter is None:
        raise NotImplementedError(
            f"spec-ledger adapter for -j {jurisdiction} not implemented; "
            f"{sorted(_DEFAULT_ADAPTER_LOADERS)} are the dispatchable adapters (provide a "
            "classify surface + diagnosis map + catalog and self-register via "
            "register_ledger_adapter)"
        )
    return adapter


def run_ledger(jurisdiction: str, sids: list[str], mode: Mode) -> SpecLedger:
    adapter = get_ledger_adapter(jurisdiction)
    inputs = list(adapter.ledger_inputs(sids, mode))
    ledger = build_ledger(
        inputs,
        jurisdiction=jurisdiction,
        mode=mode,
        catalog=adapter.catalog,
        roles=adapter.roles,
        falsifiers=adapter.falsifiers,
    )
    # The adapter drops un-classifiable statutes from the stream; reflect them honestly.
    ledger.statute_errors = len(sids) - ledger.statutes
    return ledger

