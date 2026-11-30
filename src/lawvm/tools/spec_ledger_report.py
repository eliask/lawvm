"""Compatibility shim — canonical owner is :mod:`lawvm.spec_ledger_report`."""

from typing import Any

from lawvm.spec_ledger_report import (
    diff_catalog_coverage,
    render_blind_spot_frontier,
    render_p_rule_density,
    render_report_markdown,
    _normalize_grounding,
)
from lawvm.spec_ledger_report import persist_ledger as _persist_ledger
from pathlib import Path

from lawvm.semantic.spec_ledger import SpecLedger


def persist_ledger(ledger: SpecLedger, out_dir: Path) -> Path:
    grounding = None
    if ledger.jurisdiction == "uk":
        load_uk_authority_grounding: Any | None
        try:
            from lawvm.tools.spec_authority import load_uk_authority_grounding as _load
            load_uk_authority_grounding = _load
        except ImportError:
            load_uk_authority_grounding = None
        if load_uk_authority_grounding is not None:
            grounding = _normalize_grounding(load_uk_authority_grounding())
    return _persist_ledger(ledger, out_dir, grounding=grounding)


__all__ = [
    "diff_catalog_coverage",
    "persist_ledger",
    "render_blind_spot_frontier",
    "render_p_rule_density",
    "render_report_markdown",
]
