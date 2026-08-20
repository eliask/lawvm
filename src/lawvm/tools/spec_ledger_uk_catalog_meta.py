"""Backward-compat shim — canonical owner: ``lawvm.uk_legislation.spec_ledger_catalog_meta``."""
from lawvm.uk_legislation.spec_ledger_catalog_meta import (
    RuleRole,
    build_uk_rule_falsifiers,
    build_uk_rule_roles,
    classify_uk_rule_role,
)

__all__ = [
    "RuleRole",
    "build_uk_rule_falsifiers",
    "build_uk_rule_roles",
    "classify_uk_rule_role",
]
