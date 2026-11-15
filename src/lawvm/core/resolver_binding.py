"""Typed target-binding provenance for the semantic apply plane.

A ResolverBinding records HOW an apply-time target resolution was produced:
which rung of the fallback ladder bound it, how many candidates were in
play, and whether a fallback widened the lookup. It is pre-write authority
over WHERE — it never authorizes replay (that remains the execution
authorization's job) and it never substitutes for the landed-write receipt.

Contract: notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md §2. The normative
replay principle the binding serves: the address you bind is the address
you write, and the address you write is the address you declare.

This module is jurisdiction-neutral. Jurisdiction-specific resolution
ladders (e.g. the Finland scoped-section ladder) map their branches onto
the rung vocabulary below; rung ids are stable serialized values.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Literal
from collections.abc import Mapping

from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.projection_rows import require_string_key_mapping
from lawvm.core.tree_ops import TreePath
from lawvm.substrate.canonical_json import JsonValue

ResolverBindingStatus = Literal[
    "resolved",
    "ambiguous",
    "not_found",
    "blocked_by_policy",
]

# Rung vocabulary (contract §2.2). Every rung is a NAMED rule; a bare
# boolean "fallback_used" is forbidden as the load-bearing record. Rungs
# are ordered here from narrowest binding authority to widest.
RUNG_PATH_HINT_VALIDATED = "path_hint_validated"
RUNG_SCOPED_FIND = "scoped_find"
RUNG_MIGRATION_LEDGER_FOLLOW = "migration_ledger_follow"
RUNG_PLACEHOLDER_SHADOW_FALLBACK = "placeholder_shadow_fallback"
RUNG_UNIQUE_GLOBAL_FALLBACK = "unique_global_fallback"
RUNG_UNCOVERED_BODY_AMBIGUITY = "uncovered_body_ambiguity"

KNOWN_RUNG_IDS = frozenset(
    {
        RUNG_PATH_HINT_VALIDATED,
        RUNG_SCOPED_FIND,
        RUNG_MIGRATION_LEDGER_FOLLOW,
        RUNG_PLACEHOLDER_SHADOW_FALLBACK,
        RUNG_UNIQUE_GLOBAL_FALLBACK,
        RUNG_UNCOVERED_BODY_AMBIGUITY,
    }
)

# Rungs that widen lookup beyond the operation's declared scope. A binding
# produced by one of these is a fallback by definition and MUST carry the
# producing rule id in fallback_rule_id.
WIDENING_RUNG_IDS = frozenset(
    {
        RUNG_PLACEHOLDER_SHADOW_FALLBACK,
        RUNG_UNIQUE_GLOBAL_FALLBACK,
        RUNG_MIGRATION_LEDGER_FOLLOW,
    }
)

RESOLVER_BINDING_DETAIL_RULE_ID = "resolver_binding.detail_mapping"

def _binding_detail(value: JsonValue) -> Mapping[str, str]:
    detail = require_string_key_mapping(
        value,
        owner="ResolverBinding",
        field_name="detail",
        rule_id=RESOLVER_BINDING_DETAIL_RULE_ID,
    )
    if any(not isinstance(item, str) for item in detail.values()):
        raise TypeError(
            "ResolverBinding.detail values must be strings; "
            f"rule_id={RESOLVER_BINDING_DETAIL_RULE_ID}"
        )
    return detail


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ResolverCandidateSet:
    """Immutable candidate-path census retained beside a resolver binding.

    ``complete`` describes the discovery operation, not legal certainty: a
    complete empty set is a proved no-candidate result, while an incomplete
    set is only the paths visible to a bounded lookup.  Paths are canonicalized
    and sorted so candidate-order permutations cannot change evidence roots.
    The carrier is observational and never authorizes a write.
    """

    paths: tuple[TreePath, ...]
    complete: bool

    def __post_init__(self) -> None:
        if type(self.paths) is not tuple:
            raise TypeError("ResolverCandidateSet.paths must be exactly a tuple")
        if type(self.complete) is not bool:
            raise TypeError("ResolverCandidateSet.complete must be exactly bool")
        normalized: list[TreePath] = []
        for index, path in enumerate(self.paths):
            if type(path) is not tuple:
                raise TypeError(
                    f"ResolverCandidateSet.paths[{index}] must be exactly a tree path"
                )
            for step_index, step in enumerate(path):
                if type(step) is not tuple or len(step) != 2:
                    raise TypeError(
                        "ResolverCandidateSet path steps must be exact two-string tuples"
                    )
                kind, label = step
                if type(kind) is not str or type(label) is not str:
                    raise TypeError(
                        "ResolverCandidateSet path steps must contain exact strings"
                    )
                if kind != kind.strip() or label != label.strip():
                    raise ValueError(
                        "ResolverCandidateSet path steps must contain canonical text"
                    )
            normalized.append(path)
        canonical = tuple(sorted(set(normalized)))
        object.__setattr__(self, "paths", canonical)

    @property
    def candidate_count(self) -> int:
        return len(self.paths)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ResolverBinding:
    """Provenance record for one apply-time target resolution.

    Bindings are produced alongside jurisdiction-local resolution helpers and
    are consumed by the action-family apply lane only after an exact envelope
    check against the retained resolver evidence. They never authorize replay
    by themselves. ``candidate_count`` is the number of same-kind/label
    candidates visible to the widest index consulted (None when no index was
    consulted on the taken branch).  ``candidate_set`` retains canonical
    paths when an ambiguity or widened lookup needs an inspectable census; it
    never grants mutation authority.
    """

    binding_id: str
    op_label: str
    target_text: str
    target_path: TreePath | None
    binding_status: ResolverBindingStatus
    policy_id: str
    rung_id: str | None
    candidate_count: int | None = None
    fallback_used: bool = False
    fallback_rule_id: str | None = None
    rejection_reasons: tuple[str, ...] = ()
    finding_refs: tuple[str, ...] = ()
    detail: Mapping[str, str] = field(default_factory=FrozenDict)
    candidate_set: ResolverCandidateSet | None = None

    def __post_init__(self) -> None:
        if self.rung_id is not None and self.rung_id not in KNOWN_RUNG_IDS:
            raise ValueError(
                f"ResolverBinding rung_id {self.rung_id!r} is not a known rung; "
                f"register it in lawvm.core.resolver_binding before use"
            )
        if self.binding_status == "resolved" and self.target_path is None:
            raise ValueError("resolved binding requires a target_path")
        if self.binding_status != "resolved" and self.target_path is not None:
            raise ValueError(
                f"{self.binding_status} binding must not carry a target_path"
            )
        if self.rung_id in WIDENING_RUNG_IDS:
            if not self.fallback_used or not self.fallback_rule_id:
                raise ValueError(
                    f"widening rung {self.rung_id!r} requires fallback_used "
                    f"and a named fallback_rule_id"
                )
        if self.fallback_used and not self.fallback_rule_id:
            raise ValueError("fallback_used requires a named fallback_rule_id")
        if self.candidate_set is not None:
            if type(self.candidate_set) is not ResolverCandidateSet:
                raise TypeError(
                    "candidate_set must be exactly ResolverCandidateSet or None"
                )
            if (
                self.candidate_count is not None
                and self.candidate_count < self.candidate_set.candidate_count
            ):
                raise ValueError(
                    "candidate_count must cover the retained resolver candidate set"
                )
            if self.candidate_set.complete:
                if self.candidate_count != self.candidate_set.candidate_count:
                    raise ValueError(
                        "a complete resolver candidate set must equal candidate_count"
                    )
                if (
                    self.target_path is not None
                    and self.target_path not in self.candidate_set.paths
                ):
                    raise ValueError(
                        "resolved target_path must be one of the complete candidates"
                    )
            if self.binding_status == "ambiguous" and (
                not self.candidate_set.complete
                or self.candidate_set.candidate_count < 2
            ):
                raise ValueError(
                    "ambiguous binding requires a complete set of at least two candidates"
                )
        object.__setattr__(self, "detail", freeze_mapping(_binding_detail(self.detail)))


def binding_id_for(
    *,
    op_label: str,
    target_text: str,
    rung_id: str | None,
    target_path: TreePath | None,
) -> str:
    """Stable content-derived binding id."""
    path_text = (
        "/".join(f"{kind}:{label}" for kind, label in target_path)
        if target_path is not None
        else ""
    )
    payload = "\x00".join((op_label, target_text, rung_id or "", path_text))
    return "rb:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
