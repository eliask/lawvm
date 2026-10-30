"""Typed UK amendment-program and ordering admission projection.

The replay compiler already owns operation lowering and the replay preparation
module already applies its before-edge ordering.  This module adds the missing
accounting waist: it names each operation by a semantic digest, records why
dependency edges exist, detects cycles/conflicting same-moment groups, and
partitions every input operation into an admitted or blocked lane.

It does not execute operations and it does not invent precedence from Python
iteration order.  A caller may use the report to decide whether to enter the
existing preparation/apply seam; the program itself never authorizes replay.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
import hashlib
import json

from lawvm.core.ir import (
    LegalAddress,
    LegalOperation,
    ParameterUpdateSpec,
    ScopePredicate,
    TextOccurrenceSelection,
    TextPatchSpec,
    TextSelector,
    TextSplitSpec,
)
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.semantic_types import legacy_text_action_value

UK_AMENDMENT_PROGRAM_RULE_ID = "uk_amendment_program.typed_ordering_v1"


def _root_compatible(left: LegalAddress, right: LegalAddress) -> bool:
    """Compare roots at the UK ordering seam.

    ``None`` is the historical body spelling and ``"body"`` is its explicit
    compartment spelling.  They are one physical body for dependency purposes;
    supplements remain a distinct forest root.  The operation digest still
    retains the original root spelling as evidence, so this compatibility does
    not collapse source identity.
    """

    left_root = left.root or "body"
    right_root = right.root or "body"
    return left_root == right_root


def _has_semantic_prefix(address: LegalAddress, prefix: LegalAddress) -> bool:
    return (
        _root_compatible(address, prefix)
        and address.has_path_prefix(prefix)
        and all(
            address.ordinal_at(index) == prefix.ordinal_at(index)
            for index in range(len(prefix.path))
        )
    )


def _address_payload(address: LegalAddress | None) -> dict[str, object] | None:
    """Return a lossless, JSON-ready address projection.

    ``LegalAddress.__str__`` is intentionally a human-facing shorthand. It
    omits sparse occurrence ordinals and the compartment root, so it cannot be
    used for a semantic operation identity or an evidence account. Keep this
    projection local to the UK program plane; replay still consumes the typed
    ``LegalAddress`` itself.
    """

    if address is None:
        return None
    return {
        "path": [
            {"kind": kind, "label": label}
            for kind, label in address.path
        ],
        "ordinals": [
            {"path_index": path_index, "ordinal": ordinal}
            for path_index, ordinal in address.ordinals
        ],
        "root": address.root,
        "special": address.special.value if address.special is not None else None,
    }


def _selector_payload(selector: TextSelector | None) -> dict[str, object] | None:
    """Project a typed text selector into the program operation identity.

    ``selection is None`` follows
    ``core.operation_identity.selector_legacy_selection_absent.v1`` and omits
    the key. The legacy integer is not mapped onto a selection.
    """

    if selector is None:
        return None
    selection = selector.selection
    if selection is not None and type(selection) is not TextOccurrenceSelection:
        raise TypeError(
            "TextSelector.selection must be exactly TextOccurrenceSelection or None"
        )
    payload: dict[str, object] = {
        "match_text": selector.match_text,
        "occurrence": selector.occurrence,
        "end_occurrence": selector.end_occurrence,
        "end_match_text": selector.end_match_text,
        "occurrence_mode": selector.occurrence_mode,
    }
    if selection is None:
        return payload
    payload["selection"] = selection.value
    return payload


def _text_patch_payload(patch: TextPatchSpec | None) -> dict[str, object] | None:
    if patch is None:
        return None
    return {
        "kind": patch.kind.value,
        "selector": _selector_payload(patch.selector),
        "replacement": patch.replacement,
    }


def _parameter_update_payload(
    update: ParameterUpdateSpec | None,
) -> dict[str, str] | None:
    if update is None:
        return None
    return {
        "rule_id": update.rule_id,
        "kind": update.kind,
        "before_value": update.before_value,
        "after_value": update.after_value,
        "source_clause_digest": update.source_clause_digest,
    }


def _text_split_payload(split: TextSplitSpec | None) -> dict[str, object] | None:
    if split is None:
        return None
    return {
        "prefix_selector": _selector_payload(split.prefix_selector),
        "children": [
            {
                "kind": child.kind.value,
                "label": child.label,
                "end_selector": _selector_payload(child.end_selector),
            }
            for child in split.children
        ],
        "source_rule_id": split.source_rule_id,
    }


def _applicability_payload(
    applicability: Sequence[ScopePredicate],
) -> list[dict[str, object]]:
    return [
        {
            "dimension": predicate.dimension,
            "includes": sorted(predicate.includes),
        }
        for predicate in sorted(
            applicability,
            key=lambda predicate: (
                predicate.dimension,
                tuple(sorted(predicate.includes)),
            ),
        )
    ]


class UKProgramEdgeRule(StrEnum):
    EXPLICIT_SOURCE_ORDER = "explicit_source_order"
    INSERT_BEFORE_SUBEDIT = "insert_before_subedit"
    RENUMBER_BEFORE_REFERENCE = "renumber_before_reference"
    MOVE_BEFORE_REFERENCE = "move_before_reference"
    TARGET_VERSION_DEPENDENCY = "target_version_dependency"


class UKProgramConflictRule(StrEnum):
    SAME_MOMENT_INCOMPATIBLE_TARGET = "same_moment_incompatible_target"
    DUPLICATE_OPERATION_IDENTITY = "duplicate_operation_identity"
    MISSING_TARGET_VERSION = "missing_target_version"


@dataclass(frozen=True, slots=True)
class UKProgramOperation:
    """An operation plus its stable semantic identity and source context."""

    operation_key: str
    op_id: str
    sequence: int
    action: str
    target: LegalAddress
    destination: LegalAddress | None
    source_statute_id: str
    source_effective: str
    group_id: str
    witness_rule_id: str
    target_version_source_statute_id: str = ""
    target_version_rule_id: str = ""
    target_version_target: LegalAddress | None = None
    target_version_source_span: tuple[int, int] | None = None
    # ``destination`` is the canonical relocation/relabel destination.  A
    # frontend may also carry the narrower MOVE-scope destination on
    # ``move_destination`` (for example, a destination-scoped REPLACE).  Keep
    # both typed addresses in the program projection: the operation key already
    # commits this distinction, so dropping it here would make the account
    # non-replayable as evidence.
    move_destination: LegalAddress | None = None
    # These typed riders are part of the source program's semantic identity.
    # They are projection-only here; replay still consumes the original
    # ``LegalOperation`` through its canonical preparation/apply seam.
    anchor: LegalAddress | None = None
    text_patch: TextPatchSpec | None = None
    applicability: tuple[ScopePredicate, ...] = ()
    parameter_update: ParameterUpdateSpec | None = None
    text_split: TextSplitSpec | None = None

    def __post_init__(self) -> None:
        if type(self.operation_key) is not str:
            raise TypeError("program operation_key must be text")
        if len(self.operation_key) != 64 or any(
            char not in "0123456789abcdef" for char in self.operation_key
        ):
            raise ValueError("program operation_key must be lowercase SHA-256")
        for field_name in (
            "op_id",
            "action",
            "source_statute_id",
            "source_effective",
            "group_id",
            "witness_rule_id",
            "target_version_source_statute_id",
            "target_version_rule_id",
        ):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"program operation {field_name} must be text")
        if type(self.sequence) is not int:
            raise TypeError("program operation sequence must be an integer")
        for field_name in ("target", "destination", "target_version_target", "move_destination", "anchor"):
            value = getattr(self, field_name)
            if value is not None and type(value) is not LegalAddress:
                raise TypeError(f"program operation {field_name} must be LegalAddress")
        if self.target_version_source_span is not None:
            if (
                type(self.target_version_source_span) is not tuple
                or len(self.target_version_source_span) != 2
                or any(type(value) is not int or value < 0 for value in self.target_version_source_span)
            ):
                raise ValueError("program target version source span must be a non-negative pair")
        if type(self.applicability) is not tuple:
            raise TypeError("program operation applicability must be a tuple")
        if any(type(value) is not ScopePredicate for value in self.applicability):
            raise TypeError("program operation applicability must contain ScopePredicate values")
        if self.text_patch is not None and type(self.text_patch) is not TextPatchSpec:
            raise TypeError("program operation text_patch must be TextPatchSpec")
        if self.parameter_update is not None and type(self.parameter_update) is not ParameterUpdateSpec:
            raise TypeError("program operation parameter_update must be ParameterUpdateSpec")
        if self.text_split is not None and type(self.text_split) is not TextSplitSpec:
            raise TypeError("program operation text_split must be TextSplitSpec")
        if not self.op_id.strip() or not self.action.strip():
            raise ValueError("program operation requires op_id and action")


@dataclass(frozen=True, slots=True)
class UKProgramEdge:
    """A typed before→after dependency between semantic operation keys."""

    before_key: str
    after_key: str
    rule: UKProgramEdgeRule
    reason: str
    source_witness: str = ""

    def __post_init__(self) -> None:
        for field_name in ("before_key", "after_key", "reason", "source_witness"):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"program edge {field_name} must be text")
        if type(self.rule) is not UKProgramEdgeRule:
            raise TypeError("program edge rule must be UKProgramEdgeRule")
        if self.before_key == self.after_key:
            raise ValueError("program edge cannot connect an operation to itself")
        if not self.reason.strip():
            raise ValueError("program edge requires a reason")


@dataclass(frozen=True, slots=True)
class UKProgramConflict:
    """A source/program group withheld from ordering admission."""

    rule: UKProgramConflictRule
    operation_keys: tuple[str, ...]
    reason: str
    source_witness: str = ""

    def __post_init__(self) -> None:
        if type(self.rule) is not UKProgramConflictRule:
            raise TypeError("program conflict rule must be UKProgramConflictRule")
        if type(self.operation_keys) is not tuple or any(
            type(key) is not str or not key.strip() for key in self.operation_keys
        ):
            raise TypeError("program conflict operation_keys must be a tuple of text")
        if type(self.reason) is not str or type(self.source_witness) is not str:
            raise TypeError("program conflict reason/source_witness must be text")
        if len(self.operation_keys) < 1:
            raise ValueError("program conflict requires an operation key")
        if len(set(self.operation_keys)) != len(self.operation_keys):
            raise ValueError("program conflict operation keys must be unique")
        if not self.reason.strip():
            raise ValueError("program conflict requires a reason")


@dataclass(frozen=True, slots=True)
class UKProgramCycle:
    """A deterministic cycle witness over before-edge keys."""

    operation_keys: tuple[str, ...]
    edge_rules: tuple[UKProgramEdgeRule, ...]

    def __post_init__(self) -> None:
        if type(self.operation_keys) is not tuple or any(
            type(key) is not str or not key.strip() for key in self.operation_keys
        ):
            raise TypeError("program cycle operation_keys must be a tuple of text")
        if type(self.edge_rules) is not tuple or any(
            type(rule) is not UKProgramEdgeRule for rule in self.edge_rules
        ):
            raise TypeError("program cycle edge_rules must be a tuple of UKProgramEdgeRule")
        if len(self.operation_keys) < 2:
            raise ValueError("program cycle requires at least two operations")
        if len(set(self.operation_keys)) != len(self.operation_keys):
            raise ValueError("program cycle operation keys must be unique")


@dataclass(frozen=True, slots=True)
class UKOrderingAdmissionReport:
    """Conserved admission result for one amendment program."""

    input_operation_count: int
    accepted_operation_keys: tuple[str, ...]
    rejected_operation_keys: tuple[str, ...]
    edges: tuple[UKProgramEdge, ...]
    conflicts: tuple[UKProgramConflict, ...]
    cycles: tuple[UKProgramCycle, ...]
    duplicate_operation_keys: tuple[str, ...]
    missing_dependency_operation_keys: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.input_operation_count) is not int or self.input_operation_count < 0:
            raise ValueError("ordering admission input count must be non-negative")
        for field_name in (
            "accepted_operation_keys",
            "rejected_operation_keys",
            "edges",
            "conflicts",
            "cycles",
            "duplicate_operation_keys",
            "missing_dependency_operation_keys",
        ):
            if type(getattr(self, field_name)) is not tuple:
                raise TypeError(f"ordering admission {field_name} must be a tuple")
        for field_name in (
            "accepted_operation_keys",
            "rejected_operation_keys",
            "duplicate_operation_keys",
            "missing_dependency_operation_keys",
        ):
            if any(type(key) is not str or not key.strip() for key in getattr(self, field_name)):
                raise TypeError(f"ordering admission {field_name} must contain text")
        if any(type(edge) is not UKProgramEdge for edge in self.edges):
            raise TypeError("ordering admission edges must contain UKProgramEdge values")
        if any(type(conflict) is not UKProgramConflict for conflict in self.conflicts):
            raise TypeError("ordering admission conflicts must contain UKProgramConflict values")
        if any(type(cycle) is not UKProgramCycle for cycle in self.cycles):
            raise TypeError("ordering admission cycles must contain UKProgramCycle values")

    @property
    def coverage(self) -> "UKOrderingCoverage":
        """Return the conserved accounting counts for this admission."""

        return UKOrderingCoverage(
            input_operation_count=self.input_operation_count,
            accepted_operation_count=len(self.accepted_operation_keys),
            rejected_operation_count=len(self.rejected_operation_keys),
            edge_count=len(self.edges),
            conflict_group_count=len(self.conflicts),
            cycle_group_count=len(self.cycles),
        )

    @property
    def blocking(self) -> bool:
        return bool(
            self.rejected_operation_keys
            or self.conflicts
            or self.cycles
            or self.duplicate_operation_keys
            or self.missing_dependency_operation_keys
        )

    @property
    def conserved(self) -> bool:
        return (
            len(self.accepted_operation_keys) + len(self.rejected_operation_keys)
            == self.input_operation_count
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": UK_AMENDMENT_PROGRAM_RULE_ID,
            "input_operation_count": self.input_operation_count,
            "accepted_operation_keys": list(self.accepted_operation_keys),
            "accepted_order": list(self.accepted_operation_keys),
            "rejected_operation_keys": list(self.rejected_operation_keys),
            "edges": [
                {
                    "before_key": edge.before_key,
                    "after_key": edge.after_key,
                    "rule": edge.rule.value,
                    "reason": edge.reason,
                    "source_witness": edge.source_witness,
                }
                for edge in self.edges
            ],
            "conflicts": [
                {
                    "rule": conflict.rule.value,
                    "operation_keys": list(conflict.operation_keys),
                    "reason": conflict.reason,
                    "source_witness": conflict.source_witness,
                }
                for conflict in self.conflicts
            ],
            "cycles": [
                {
                    "operation_keys": list(cycle.operation_keys),
                    "edge_rules": [rule.value for rule in cycle.edge_rules],
                }
                for cycle in self.cycles
            ],
            "duplicate_operation_keys": list(self.duplicate_operation_keys),
            "missing_dependency_operation_keys": list(
                self.missing_dependency_operation_keys
            ),
            "coverage": self.coverage.to_dict(),
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True)
class UKOrderingCoverage:
    """Typed coverage account for one amendment-program admission."""

    input_operation_count: int
    accepted_operation_count: int
    rejected_operation_count: int
    edge_count: int
    conflict_group_count: int
    cycle_group_count: int

    def __post_init__(self) -> None:
        if any(type(count) is not int for count in (
            self.input_operation_count,
            self.accepted_operation_count,
            self.rejected_operation_count,
            self.edge_count,
            self.conflict_group_count,
            self.cycle_group_count,
        )):
            raise TypeError("ordering coverage counts must be integers")
        if any(
            count < 0
            for count in (
                self.input_operation_count,
                self.accepted_operation_count,
                self.rejected_operation_count,
                self.edge_count,
                self.conflict_group_count,
                self.cycle_group_count,
            )
        ):
            raise ValueError("ordering coverage counts must be non-negative")

    @property
    def conserved(self) -> bool:
        return (
            self.accepted_operation_count + self.rejected_operation_count
            == self.input_operation_count
        )

    def to_dict(self) -> dict[str, int | bool]:
        return {
            "input_operation_count": self.input_operation_count,
            "accepted_operation_count": self.accepted_operation_count,
            "rejected_operation_count": self.rejected_operation_count,
            "edge_count": self.edge_count,
            "conflict_group_count": self.conflict_group_count,
            "cycle_group_count": self.cycle_group_count,
            "conserved": self.conserved,
        }


@dataclass(frozen=True, slots=True)
class UKAmendmentProgram:
    """Projection of source operations and their typed ordering report."""

    unit_id: str
    operations: tuple[UKProgramOperation, ...]
    edges: tuple[UKProgramEdge, ...]
    admission: UKOrderingAdmissionReport
    account_root: str

    def __post_init__(self) -> None:
        if type(self.unit_id) is not str:
            raise TypeError("amendment program unit_id must be text")
        for field_name in ("operations", "edges"):
            if type(getattr(self, field_name)) is not tuple:
                raise TypeError(f"amendment program {field_name} must be a tuple")
        if any(type(operation) is not UKProgramOperation for operation in self.operations):
            raise TypeError("amendment program operations must contain UKProgramOperation values")
        if any(type(edge) is not UKProgramEdge for edge in self.edges):
            raise TypeError("amendment program edges must contain UKProgramEdge values")
        if type(self.admission) is not UKOrderingAdmissionReport:
            raise TypeError("amendment program admission must be UKOrderingAdmissionReport")
        if type(self.account_root) is not str:
            raise TypeError("amendment program account_root must be text")
        if not self.unit_id.strip():
            raise ValueError("amendment program requires unit_id")
        if len(self.account_root) != 64 or any(
            char not in "0123456789abcdef" for char in self.account_root
        ):
            raise ValueError("amendment program account_root must be lowercase SHA-256")

    @property
    def blocking(self) -> bool:
        return self.admission.blocking

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": UK_AMENDMENT_PROGRAM_RULE_ID,
            "unit_id": self.unit_id,
            "account_root": self.account_root,
            "operations": [
                {
                    "operation_key": operation.operation_key,
                    "op_id": operation.op_id,
                    "sequence": operation.sequence,
                    "action": operation.action,
                    "target": _address_payload(operation.target),
                    "destination": _address_payload(operation.destination),
                    "target_text": str(operation.target),
                    "destination_text": (
                        str(operation.destination)
                        if operation.destination is not None
                        else ""
                    ),
                    "anchor": _address_payload(operation.anchor),
                    "anchor_text": (
                        str(operation.anchor) if operation.anchor is not None else ""
                    ),
                    "move_destination": _address_payload(operation.move_destination),
                    "move_destination_text": (
                        str(operation.move_destination)
                        if operation.move_destination is not None
                        else ""
                    ),
                    "target_version_target": _address_payload(
                        operation.target_version_target
                    ),
                    "target_version_source_span": list(
                        operation.target_version_source_span
                    )
                    if operation.target_version_source_span is not None
                    else None,
                    "text_patch": _text_patch_payload(operation.text_patch),
                    "applicability": _applicability_payload(operation.applicability),
                    "parameter_update": _parameter_update_payload(
                        operation.parameter_update
                    ),
                    "text_split": _text_split_payload(operation.text_split),
                    "source_statute_id": operation.source_statute_id,
                    "source_effective": operation.source_effective,
                    "group_id": operation.group_id,
                    "witness_rule_id": operation.witness_rule_id,
                }
                for operation in self.operations
            ],
            "admission": self.admission.to_dict(),
        }


def _operation_key(op: LegalOperation) -> str:
    payload_hash = structural_subtree_hash(op.payload) if op.payload is not None else ""
    source = op.source
    payload = {
        "op_id": op.op_id,
        "sequence": op.sequence,
        "action": legacy_text_action_value(op),
        "target": _address_payload(op.target),
        "destination": _address_payload(op.destination),
        "move_destination": _address_payload(op.move_destination),
        "anchor": _address_payload(op.anchor),
        "text_patch": _text_patch_payload(op.text_patch),
        "applicability": _applicability_payload(op.applicability),
        "parameter_update": _parameter_update_payload(op.parameter_update),
        "text_split": _text_split_payload(op.text_split),
        "source_statute_id": source.statute_id if source is not None else "",
        "source_effective": source.effective if source is not None else "",
        "group_id": op.group_id or "",
        "witness_rule_id": op.witness_rule_id or "",
        "payload_hash": payload_hash,
        "target_version_rule_id": (
            op.target_version_dependency.rule_id
            if op.target_version_dependency is not None
            else ""
        ),
        "target_version_source_statute_id": (
            op.target_version_dependency.source_statute_id
            if op.target_version_dependency is not None
            else ""
        ),
        "target_version_target": _address_payload(
            op.target_version_dependency.target
            if op.target_version_dependency is not None
            else None
        ),
        "target_version_source_span": (
            list(op.target_version_dependency.source_span)
            if op.target_version_dependency is not None
            else []
        ),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _as_program_operation(op: LegalOperation) -> UKProgramOperation:
    source = op.source
    dependency = op.target_version_dependency
    return UKProgramOperation(
        operation_key=_operation_key(op),
        op_id=op.op_id,
        sequence=op.sequence,
        action=legacy_text_action_value(op),
        target=op.target,
        destination=op.destination,
        source_statute_id=source.statute_id if source is not None else "",
        source_effective=source.effective if source is not None else "",
        group_id=op.group_id or "",
        witness_rule_id=op.witness_rule_id or "",
        target_version_source_statute_id=(
            dependency.source_statute_id if dependency is not None else ""
        ),
        target_version_rule_id=dependency.rule_id if dependency is not None else "",
        target_version_target=dependency.target if dependency is not None else None,
        target_version_source_span=(dependency.source_span if dependency is not None else None),
        move_destination=op.move_destination,
        anchor=op.anchor,
        text_patch=op.text_patch,
        applicability=tuple(op.applicability),
        parameter_update=op.parameter_update,
        text_split=op.text_split,
    )


def _incompatible_same_moment(left: UKProgramOperation, right: UKProgramOperation) -> bool:
    if not left.source_effective or left.source_effective != right.source_effective:
        return False
    if left.source_statute_id == right.source_statute_id or left.target != right.target:
        return False
    whole = {"repeal", "replace"}
    return left.action in whole and right.action in whole


def _edge(
    before: UKProgramOperation,
    after: UKProgramOperation,
    rule: UKProgramEdgeRule,
    reason: str,
    source_witness: str = "",
) -> UKProgramEdge:
    return UKProgramEdge(
        before_key=before.operation_key,
        after_key=after.operation_key,
        rule=rule,
        reason=reason,
        source_witness=source_witness,
    )


def _cycle_components(
    operation_keys: tuple[str, ...],
    edges: Sequence[UKProgramEdge],
) -> tuple[UKProgramCycle, ...]:
    successors: dict[str, tuple[UKProgramEdge, ...]] = defaultdict(tuple)
    grouped: dict[str, list[UKProgramEdge]] = defaultdict(list)
    for edge in edges:
        grouped[edge.before_key].append(edge)
    successors = {
        key: tuple(sorted(rows, key=lambda edge: (edge.after_key, edge.rule.value)))
        for key, rows in grouped.items()
    }
    index = 0
    stack: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    lowlinks: dict[str, int] = {}
    components: list[UKProgramCycle] = []

    def visit(key: str) -> None:
        nonlocal index
        indices[key] = index
        lowlinks[key] = index
        index += 1
        stack.append(key)
        on_stack.add(key)
        for edge in successors.get(key, ()):
            target = edge.after_key
            if target not in indices:
                visit(target)
                lowlinks[key] = min(lowlinks[key], lowlinks[target])
            elif target in on_stack:
                lowlinks[key] = min(lowlinks[key], indices[target])
        if lowlinks[key] != indices[key]:
            return
        component: list[str] = []
        while True:
            member = stack.pop()
            on_stack.remove(member)
            component.append(member)
            if member == key:
                break
        if len(component) > 1:
            members = tuple(sorted(component))
            rules = tuple(
                sorted(
                    {
                        edge.rule
                        for edge in edges
                        if edge.before_key in members and edge.after_key in members
                    },
                    key=lambda rule: rule.value,
                )
            )
            components.append(UKProgramCycle(operation_keys=members, edge_rules=rules))

    for key in sorted(operation_keys):
        if key not in indices:
            visit(key)
    return tuple(sorted(components, key=lambda cycle: cycle.operation_keys))


def _account_root(
    unit_id: str,
    operations: Sequence[UKProgramOperation],
    edges: Sequence[UKProgramEdge],
    admission: UKOrderingAdmissionReport,
) -> str:
    payload = {
        "rule_id": UK_AMENDMENT_PROGRAM_RULE_ID,
        "unit_id": unit_id,
        "operations": [operation.operation_key for operation in operations],
        "edges": [
            {
                "before": edge.before_key,
                "after": edge.after_key,
                "rule": edge.rule.value,
                "witness": edge.source_witness,
            }
            for edge in edges
        ],
        "admission": admission.to_dict(),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _accepted_program_order(
    operation_keys: Sequence[str],
    edges: Sequence[UKProgramEdge],
    blocked_keys: set[str],
) -> tuple[str, ...]:
    """Return a canonical topological order for the non-blocked operations.

    The operation projection is sorted by semantic key, but that sort is only
    a tie-breaker.  Dependency edges always win; falling back to the input or
    dictionary order would make the admission report claim an order replay
    cannot justify.
    """

    active = tuple(sorted(set(operation_keys) - blocked_keys))
    active_set = set(active)
    successors: dict[str, set[str]] = {key: set() for key in active}
    indegree: dict[str, int] = {key: 0 for key in active}
    for edge in edges:
        if edge.before_key not in active_set or edge.after_key not in active_set:
            continue
        if edge.after_key in successors[edge.before_key]:
            continue
        successors[edge.before_key].add(edge.after_key)
        indegree[edge.after_key] += 1
    ready = [key for key in active if indegree[key] == 0]
    ordered: list[str] = []
    while ready:
        ready.sort()
        key = ready.pop(0)
        ordered.append(key)
        for successor in sorted(successors[key]):
            indegree[successor] -= 1
            if indegree[successor] == 0:
                ready.append(successor)
    if len(ordered) != len(active):
        remaining = tuple(sorted(set(active) - set(ordered)))
        raise ValueError(
            "UK amendment program admission retained an unresolved dependency "
            f"cycle after blocking known cycles: {remaining!r}"
        )
    return tuple(ordered)


def build_uk_amendment_program(
    unit_id: str,
    ops: Sequence[LegalOperation],
) -> UKAmendmentProgram:
    """Project existing typed operations into an auditable ordering program."""

    if not unit_id.strip():
        raise ValueError("amendment program unit_id is required")
    operations = tuple(sorted((_as_program_operation(op) for op in ops), key=lambda op: op.operation_key))
    by_key: dict[str, UKProgramOperation] = {}
    duplicate_keys: set[str] = set()
    for operation in operations:
        if operation.operation_key in by_key:
            duplicate_keys.add(operation.operation_key)
        else:
            by_key[operation.operation_key] = operation

    edges: set[UKProgramEdge] = set()
    conflicts: set[UKProgramConflict] = set()
    missing_dependencies: set[str] = set()
    unique_operations = tuple(by_key.values())

    # Explicit source sequence is meaningful only within one source act.  A
    # sequence tie is deliberately not resolved by input order.
    source_groups: dict[str, list[UKProgramOperation]] = defaultdict(list)
    for operation in unique_operations:
        if operation.source_statute_id:
            source_groups[operation.source_statute_id].append(operation)
    for source_id, members in source_groups.items():
        ordered = sorted(members, key=lambda op: (op.sequence, op.operation_key))
        for before, after in zip(ordered, ordered[1:], strict=False):
            if before.sequence == after.sequence:
                continue
            edges.add(
                _edge(
                    before,
                    after,
                    UKProgramEdgeRule.EXPLICIT_SOURCE_ORDER,
                    "source operation sequence orders adjacent units",
                    source_witness=source_id,
                )
            )

    for left in unique_operations:
        for right in unique_operations:
            if left.operation_key == right.operation_key:
                continue
            if (
                left.action == "insert"
                and right.target != left.target
                and _has_semantic_prefix(right.target, left.target)
            ):
                edges.add(
                    _edge(
                        left,
                        right,
                        UKProgramEdgeRule.INSERT_BEFORE_SUBEDIT,
                        "a descendant edit requires its containing insertion first",
                    )
                )
            if left.action == "renumber":
                if (
                    right.target != left.target
                    and _has_semantic_prefix(right.target, left.target)
                ):
                    edges.add(
                        _edge(
                            left,
                            right,
                            UKProgramEdgeRule.RENUMBER_BEFORE_REFERENCE,
                            "a descendant reference requires the renumbered target first",
                        )
                    )
                if left.destination is not None and right.target == left.destination:
                    edges.add(
                        _edge(
                            left,
                            right,
                            UKProgramEdgeRule.RENUMBER_BEFORE_REFERENCE,
                            "a destination reference requires the renumber to land first",
                        )
                    )
            if left.action == "move" and left.destination is not None:
                if _has_semantic_prefix(right.target, left.destination):
                    edges.add(
                        _edge(
                            left,
                            right,
                            UKProgramEdgeRule.MOVE_BEFORE_REFERENCE,
                            "a destination edit requires the moved subtree to land first",
                            source_witness=left.source_statute_id,
                        )
                    )
        if left.target_version_source_statute_id:
            candidates = tuple(
                candidate
                for candidate in unique_operations
                if candidate.source_statute_id == left.target_version_source_statute_id
                and candidate.target == left.target
            )
            if not candidates:
                missing_dependencies.add(left.operation_key)
                conflicts.add(
                    UKProgramConflict(
                        rule=UKProgramConflictRule.MISSING_TARGET_VERSION,
                        operation_keys=(left.operation_key,),
                        reason=(
                            "typed target-version dependency has no matching "
                            "source operation in this program"
                        ),
                        source_witness=left.target_version_rule_id,
                    )
                )
            for candidate in candidates:
                if candidate.operation_key != left.operation_key:
                    edges.add(
                        _edge(
                            candidate,
                            left,
                            UKProgramEdgeRule.TARGET_VERSION_DEPENDENCY,
                            "typed target-version dependency names the preimage operation",
                            source_witness=left.target_version_rule_id,
                        )
                    )

    for index, left in enumerate(unique_operations):
        for right in unique_operations[index + 1 :]:
            if _incompatible_same_moment(left, right):
                conflicts.add(
                    UKProgramConflict(
                        rule=UKProgramConflictRule.SAME_MOMENT_INCOMPATIBLE_TARGET,
                        operation_keys=tuple(sorted((left.operation_key, right.operation_key))),
                        reason="same effective moment and target carry incompatible whole-target actions",
                        source_witness=(
                            f"{left.source_statute_id},{right.source_statute_id}"
                        ),
                    )
                )
    edge_tuple = tuple(
        sorted(
            edges,
            key=lambda edge: (edge.before_key, edge.after_key, edge.rule.value),
        )
    )
    cycles = _cycle_components(tuple(operation.operation_key for operation in unique_operations), edge_tuple)
    blocked_keys = set(duplicate_keys) | set(missing_dependencies)
    blocked_keys.update(key for cycle in cycles for key in cycle.operation_keys)
    blocked_keys.update(key for conflict in conflicts for key in conflict.operation_keys)
    accepted = _accepted_program_order(
        tuple(operation.operation_key for operation in operations),
        edge_tuple,
        blocked_keys,
    )
    rejected = tuple(
        operation.operation_key
        for operation in operations
        if operation.operation_key in blocked_keys
    )
    admission = UKOrderingAdmissionReport(
        input_operation_count=len(operations),
        accepted_operation_keys=accepted,
        rejected_operation_keys=rejected,
        edges=edge_tuple,
        conflicts=tuple(
            sorted(
                conflicts,
                key=lambda conflict: (conflict.rule.value, conflict.operation_keys),
            )
        ),
        cycles=cycles,
        duplicate_operation_keys=tuple(sorted(duplicate_keys)),
        missing_dependency_operation_keys=tuple(sorted(missing_dependencies)),
    )
    return UKAmendmentProgram(
        unit_id=unit_id,
        operations=operations,
        edges=edge_tuple,
        admission=admission,
        account_root=_account_root(unit_id, operations, edge_tuple, admission),
    )


__all__ = [
    "UK_AMENDMENT_PROGRAM_RULE_ID",
    "UKAmendmentProgram",
    "UKOrderingCoverage",
    "UKOrderingAdmissionReport",
    "UKProgramConflict",
    "UKProgramConflictRule",
    "UKProgramCycle",
    "UKProgramEdge",
    "UKProgramEdgeRule",
    "UKProgramOperation",
    "build_uk_amendment_program",
]
