"""Typed Finland-local proposition for equal-content whole-section Replace.

An unchanged whole-state root is only an observation.  This carrier records
the narrower operation-defined equality proposition needed before a Replace
may become ``TransitionBenignNoWrite``.  It is intentionally local to
the Finland direct-family transaction and carries no execution authority.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar

from lawvm.core.canonical_intent import IntentKind
from lawvm.substrate.roots import leaf_hash

_ACCOUNT_DOMAIN = "fi.exact_replace_idempotence_account.v2"
_PROPOSITION_DOMAIN = "fi.exact_replace_idempotence_proposition.v1"

_EXPECTED_HELPER = "finland.structural_replace_transition.replace_at_witnessed"
_ZERO_HASH = "sha256:" + ("00" * 32)

FINLAND_EXACT_REPLACE_IDEMPOTENCE_RULE_ID = "fi.exact_replace_idempotence.payload_equals_selected_prestate.v1"


class FinlandExactReplaceTargetKind(StrEnum):
    """Typed target family admitted by the exact Replace proposition."""

    NODE_TARGET = "node_target"


class FinlandExactReplaceEqualityRule(StrEnum):
    """Operation-defined equality relation for a benign Replace no-write."""

    PAYLOAD_EQUALS_SELECTED_PRESTATE = "payload_equals_selected_prestate"


class FinlandExactReplaceIdempotenceTerminal(StrEnum):
    """Whether the exact Replace idempotence proposition was proved."""

    PROVED = "proved"
    REJECTED = "rejected"


def _require_hash(value: object, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(character not in "0123456789abcdef" for character in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _path_json(path: tuple[tuple[str, str], ...]) -> list[list[str]]:
    return [[kind, label] for kind, label in path]


def _require_path(
    path: object,
    field_name: str,
) -> tuple[tuple[str, str], ...]:
    if type(path) is not tuple or not path:
        raise ValueError(f"{field_name} must be a non-empty path")
    normalized: list[tuple[str, str]] = []
    for index, step in enumerate(path):
        if (
            type(step) is not tuple
            or len(step) != 2
            or type(step[0]) is not str
            or type(step[1]) is not str
            or not step[0].strip()
            or not step[1].strip()
        ):
            raise TypeError(f"{field_name}[{index}] must be a kind/label pair")
        normalized.append((step[0], step[1]))
    return tuple(normalized)


@dataclass(frozen=True, slots=True)
class FinlandExactReplaceIdempotenceProposition:
    """Source/member action and equality facts owned by the FI Replace family.

    The proposition is elaborated beside the accepted member effect.  Its
    source-expression and action/payload joins make it a source-owned member
    fact, rather than a transition-local assertion derived from unchanged
    roots.  It deliberately does not include ``effect_root``: the member
    effect commits this proposition root, so including the effect root here
    would create a hash cycle.
    """

    member_identity: str
    source_expression_member_root: str
    replace_action_root: str
    payload_value_root: str
    intent_kind: IntentKind
    target_kind: FinlandExactReplaceTargetKind
    target_path: tuple[tuple[str, str], ...]
    equality_rule: FinlandExactReplaceEqualityRule
    proposition_root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_hash(self.member_identity, "member_identity")
        _require_hash(
            self.source_expression_member_root,
            "source_expression_member_root",
        )
        _require_hash(self.replace_action_root, "replace_action_root")
        _require_hash(self.payload_value_root, "payload_value_root")
        if type(self.intent_kind) is not IntentKind:
            raise TypeError("idempotence intent kind must be exactly IntentKind")
        if type(self.target_kind) is not FinlandExactReplaceTargetKind:
            raise TypeError("idempotence target kind must be exactly typed")
        _require_path(self.target_path, "idempotence target_path")
        if type(self.equality_rule) is not FinlandExactReplaceEqualityRule:
            raise TypeError("idempotence equality rule must be exactly typed")
        object.__setattr__(
            self,
            "proposition_root",
            leaf_hash(
                _PROPOSITION_DOMAIN,
                {
                    "member_identity": self.member_identity,
                    "source_expression_member_root": self.source_expression_member_root,
                    "replace_action_root": self.replace_action_root,
                    "payload_value_root": self.payload_value_root,
                    "intent_kind": self.intent_kind.value,
                    "target_kind": self.target_kind.value,
                    "target_path": _path_json(self.target_path),
                    "equality_rule": self.equality_rule.value,
                    "rule_id": FINLAND_EXACT_REPLACE_IDEMPOTENCE_RULE_ID,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandExactReplaceIdempotenceAccount:
    """Complete proof or residual account for one equal-content Replace."""

    subject_root: str
    transition_instant: str
    member_identity: str
    member_effect_root: str
    operation_identity: str
    replace_action_root: str
    proposition: FinlandExactReplaceIdempotenceProposition
    admission_decision_root: str
    committed_prestate_root: str
    before_state_root: str
    selected_candidate_root: str
    selected_target_path: tuple[tuple[str, str], ...]
    selected_node_root: str
    requested_payload_root: str
    observed_after_state_root: str
    observed_candidate_selected_node_root: str
    receipt_root: str
    audit_root: str
    boundary_root: str
    receipt_op_id: str
    audit_op_id: str
    witnessed_helper: str
    witnessed_action: str
    audit_status: str
    unexplained_boundary_path_count: int
    terminal: FinlandExactReplaceIdempotenceTerminal
    detail: str
    account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        # Date interpretation remains with the checked plan's canonical owner.
        from lawvm.finland.actual_enacted_fixed_date_plan import (
            FinlandActualEnactedFixedDateClosedInput,
        )

        FinlandActualEnactedFixedDateClosedInput.require_date(self.transition_instant)
        for field_name, value in (
            ("subject_root", self.subject_root),
            ("member_identity", self.member_identity),
            ("member_effect_root", self.member_effect_root),
            ("operation_identity", self.operation_identity),
            ("replace_action_root", self.replace_action_root),
            ("admission_decision_root", self.admission_decision_root),
            ("committed_prestate_root", self.committed_prestate_root),
            ("before_state_root", self.before_state_root),
            ("selected_candidate_root", self.selected_candidate_root),
            ("selected_node_root", self.selected_node_root),
            ("requested_payload_root", self.requested_payload_root),
            ("observed_after_state_root", self.observed_after_state_root),
            (
                "observed_candidate_selected_node_root",
                self.observed_candidate_selected_node_root,
            ),
            ("receipt_root", self.receipt_root),
            ("audit_root", self.audit_root),
            ("boundary_root", self.boundary_root),
        ):
            _require_hash(value, field_name)
        if type(self.proposition) is not FinlandExactReplaceIdempotenceProposition:
            raise TypeError("idempotence proposition must be exactly typed")
        _require_path(self.selected_target_path, "selected_target_path")
        for field_name, value in (
            ("receipt_op_id", self.receipt_op_id),
            ("audit_op_id", self.audit_op_id),
            ("witnessed_helper", self.witnessed_helper),
            ("witnessed_action", self.witnessed_action),
            ("audit_status", self.audit_status),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if type(self.unexplained_boundary_path_count) is not int or (self.unexplained_boundary_path_count < 0):
            raise TypeError("unexplained boundary path count must be non-negative")
        if type(self.terminal) is not FinlandExactReplaceIdempotenceTerminal:
            raise TypeError("idempotence terminal must be exactly typed")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("idempotence detail must be non-empty and bounded")
        object.__setattr__(
            self,
            "account_root",
            leaf_hash(
                _ACCOUNT_DOMAIN,
                {
                    "subject_root": self.subject_root,
                    "transition_instant": self.transition_instant,
                    "member_identity": self.member_identity,
                    "member_effect_root": self.member_effect_root,
                    "operation_identity": self.operation_identity,
                    "replace_action_root": self.replace_action_root,
                    "proposition_root": self.proposition.proposition_root,
                    "admission_decision_root": self.admission_decision_root,
                    "committed_prestate_root": self.committed_prestate_root,
                    "before_state_root": self.before_state_root,
                    "selected_candidate_root": self.selected_candidate_root,
                    "selected_target_path": _path_json(self.selected_target_path),
                    "selected_node_root": self.selected_node_root,
                    "requested_payload_root": self.requested_payload_root,
                    "observed_after_state_root": self.observed_after_state_root,
                    "observed_candidate_selected_node_root": (self.observed_candidate_selected_node_root),
                    "receipt_root": self.receipt_root,
                    "audit_root": self.audit_root,
                    "boundary_root": self.boundary_root,
                    "receipt_op_id": self.receipt_op_id,
                    "audit_op_id": self.audit_op_id,
                    "witnessed_helper": self.witnessed_helper,
                    "witnessed_action": self.witnessed_action,
                    "audit_status": self.audit_status,
                    "unexplained_boundary_path_count": self.unexplained_boundary_path_count,
                    "terminal": self.terminal.value,
                    "detail": self.detail,
                    "rule_id": FINLAND_EXACT_REPLACE_IDEMPOTENCE_RULE_ID,
                },
            ),
        )


__all__ = [
    "FINLAND_EXACT_REPLACE_IDEMPOTENCE_RULE_ID",
    "FinlandExactReplaceEqualityRule",
    "FinlandExactReplaceIdempotenceAccount",
    "FinlandExactReplaceIdempotenceProposition",
    "FinlandExactReplaceIdempotenceTerminal",
    "FinlandExactReplaceTargetKind",
    "_EXPECTED_HELPER",
    "_ZERO_HASH",
]
