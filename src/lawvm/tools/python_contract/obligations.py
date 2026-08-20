"""Closed registry of named obligation IDs for LAWVM-PY-CONTRACT-1.

Unknown IDs fail loud at extraction. Expanding the registry is an explicit
change; free-form expressions are forbidden.
"""

from __future__ import annotations

from typing import Final

KNOWN_OBLIGATION_IDS: Final[frozenset[str]] = frozenset(
    {
        "nonempty_kind_label",
        "resolvable_exact_path",
        "nonempty_as_of",
        "owned_irnode_or_none",
        "find_path_resolves_matching_kind_label",
        "resolve_none_or_exact_node",
        "root_kind_preserved",
        "unaffected_subtrees_preserved",
        "replace_path_yields_content",
        "active_version_effective_le_as_of",
        "hash_deterministic_hex_or_empty",
        "pure",
        "deterministic",
        "legal_target_authority",
        "source_authority",
        "publication_authority",
        "checker_independence",
        "serving_cutover",
        "exact_iso_date",
        "sha256_hex_root",
    }
)

EFFECT_SURFACE_TO_ID: Final[dict[str, str]] = {
    "pure": "pure",
    "deterministic": "deterministic",
}

PILOT_BOUND_SYMBOLS: Final[frozenset[str]] = frozenset(
    {
        "lawvm.core.tree_ops:find",
        "lawvm.core.tree_ops:resolve",
        "lawvm.core.tree_ops:replace_at",
        "lawvm.core.timeline_selection:select_active_version",
        "lawvm.core.ir_helpers:irnode_content_hash",
    }
)

CONTRACT_SCHEMA_ID: Final[str] = "lawvm.python_contract_ir"
CONTRACT_SCHEMA_VERSION: Final[int] = 1
