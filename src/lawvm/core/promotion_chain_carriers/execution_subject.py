"""Closed jurisdiction-neutral execution-subject carrier.

The `ExecutionSubjectDescriptor` root commits *the exact operation(s) that may
execute* — the "subject" a later four-root `ExecutionPermit` binds. Per the sol
reconciliation, the subject
does NOT bind a `LegalOperation + CanonicalIntent` value; it binds ONE closed,
jurisdiction-neutral executable projection extracted from the actual late
execution waist (for Finland, the fully-elaborated `ResolvedOp`). A jurisdiction
adapter (built separately, e.g. `finland/execution_subject_adapter.py`) produces
the closed `closed_executable_operation` mapping from its runner; NEITHER
`ResolvedOp` nor any frontend-private dataclass crosses into this neutral carrier.

This module owns:
  * the closed **shape** of `closed_executable_operation` (§1.1) — every key of
    the ten groups is mandatory; a missing/surplus key or a non-canonical-JSON
    value is an unrepresentable-projection rejection, never a `repr()` fallback;
  * the neutral projection helpers (`closed_address_projection`,
    `closed_scope_predicate_projection`, `closed_ir_projection`) adapters use to
    canonicalise the core-IR-typed pieces losslessly (payload via
    `IRNode.to_jsonable_dict`, applicability via sorted-`includes` predicates,
    every `LegalAddress` field incl. ordinals/root);
  * the member envelope, whose scalar identity fields are sourced FROM the bound
    `CandidateClaim` (recomputing its id) so a member cannot commit a value that
    contradicts its claim;
  * sol's REQUIRED conservative consequence (§4): a `CandidateClaim` (whose v1
    target is only a `(kind, label)` path tuple) paired with an executable
    address carrying a non-null facet / non-empty ordinals / non-null compartment
    root is `CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE` and cannot mint a subject;
  * SINGLE vs ATOMIC_GROUP ordering by `member_ordinal` (NOT `lo.sequence`) via
    `seq_root`, with live recompute so a nested in-place tamper of the closed
    projection is caught rather than trusting a cached root.

EVIDENCE ONLY — the descriptor authorizes nothing. The three-way re-elaboration
equality (subject leaf == dry-run projection leaf == pre-apply projection leaf),
the `EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT` read-set manifest, and the
`EXECUTION_SUBJECT_REELABORATION_MISMATCH` consumption gate live in the adapter
and the permit-consumption seam; the enum below owns their codes so there is one
vocabulary. Authority is minted only at the permit boundary after an independent
verifier.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import cast

from lawvm.core.ir import IRNode, LegalAddress, ScopePredicate
from lawvm.substrate.canonical_json import CanonicalJsonError, canonical_json_bytes
from lawvm.substrate.roots import leaf_hash, seq_root

from .candidate import CandidateClaim
from .hashing import (
    JsonValue,
    SCHEMA_EXECUTION_SUBJECT,
    _DOMAIN_EXECUTION_SUBJECT,
    _DOMAIN_EXECUTION_SUBJECT_MEMBER,
    _normalize_required,
    _require_enum,
)


class ExecutionSubjectRejectionCode(StrEnum):
    """Closed vocabulary of typed execution-subject rejections (sol reconcile §§1-7)."""

    # Neutral-carrier rejections (raised here):
    CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE = "CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE"
    EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION = "EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION"
    # Adapter / consumption-seam rejections (raised by the jurisdiction adapter and
    # the permit-consumption gate; owned here so the vocabulary has a single owner):
    EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT = "EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT"
    EXECUTION_SUBJECT_REELABORATION_MISMATCH = "EXECUTION_SUBJECT_REELABORATION_MISMATCH"


class UnrepresentableSubjectError(ValueError):
    """A closed executable projection cannot faithfully back an execution subject."""

    def __init__(self, code: ExecutionSubjectRejectionCode, message: str) -> None:
        self.code = code
        super().__init__(f"{code.value}: {message}")


class SubjectKind(StrEnum):
    """Whether the subject authorizes one operation or one atomic group."""

    SINGLE = "single"
    ATOMIC_GROUP = "atomic_group"


# The closed shape of ``closed_executable_operation`` (sol reconcile §1.1). Every
# key is MANDATORY and present with ``null`` / ``[]`` / the closed value; omission
# is forbidden so a subject cannot silently drop a load-bearing runner input.
_REQUIRED_CLOSED_OP_GROUPS: dict[str, tuple[str, ...]] = {
    "operation_identity": ("op_id",),
    "execution_action": ("action",),
    "resolved_target": ("address", "target_unit_kind", "effective_special_mode"),
    "resolved_relocation": ("destination_address", "move_destination"),
    "routing_intent": (
        "kind",
        "target_family",
        "target_leaf_kind",
        "target_facet",
        "relabel_source",
        "relabel_destination",
        "move_source",
        "move_destination_parent",
    ),
    "elaboration_bundle": (
        "payload_materiality_kind",
        "primary_ir",
        "cross_ir",
        "assigned_subsection_ir",
        "selected_slot_ir",
        "sparse_slot_bindings",
        "payload_completeness",
    ),
    "source_execution_slice": (
        "source_statute",
        "enacted",
        "effective",
        "expires",
        "source_anchor",
        "descendant_scope_result",
    ),
}
_REQUIRED_CLOSED_OP_SCALARS: tuple[str, ...] = (
    "scope_confidence",
    "execution_provenance",
    "applicability",
)


# ---------------------------------------------------------------------------
# Neutral closed projection helpers (adapters build the closed pieces with these)
# ---------------------------------------------------------------------------


def closed_address_projection(address: LegalAddress | None) -> JsonValue:
    """Losslessly project a `LegalAddress` to the canonical closed form.

    Enumerates ALL declared `LegalAddress` fields (``ir.py`` path/special/ordinals/
    root) so two addresses differing only in an ordinal or compartment root project
    to different bytes. ``None`` (no address) projects to ``null``.
    """

    if address is None:
        return None
    if not isinstance(address, LegalAddress):
        raise TypeError("closed_address_projection requires a LegalAddress or None")
    return {
        "path": [[kind, label] for kind, label in address.path],
        "special": None if address.special is None else address.special.value,
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
        "root": address.root,
    }


def closed_scope_predicate_projection(
    predicates: tuple[ScopePredicate, ...],
) -> JsonValue:
    """Project an ordered `ScopePredicate` tuple (sol reconcile §5).

    Outer predicate order is preserved (it is significant); only the ``includes``
    frozenset within each predicate is sorted (canonical JSON rejects sets).
    """

    projection: list[JsonValue] = []
    for index, predicate in enumerate(predicates):
        if not isinstance(predicate, ScopePredicate):
            raise TypeError(f"applicability[{index}] must be a ScopePredicate")
        projection.append(
            {
                "dimension": predicate.dimension,
                "includes": sorted(predicate.includes),
            }
        )
    return projection


def closed_ir_projection(node: IRNode | None) -> JsonValue:
    """Project an `IRNode` payload losslessly via ``to_jsonable_dict`` (incl. attrs).

    NOT ``irnode_content_hash`` (text only) or ``structural_subtree_hash`` (attrs
    blind): the executable payload identity requires exact attrs and child order.
    ``None`` projects to ``null``.
    """

    if node is None:
        return None
    if not isinstance(node, IRNode):
        raise TypeError("closed_ir_projection requires an IRNode or None")
    return node.to_jsonable_dict()


def _validate_closed_operation(projection: JsonValue) -> None:
    """Reject a malformed / non-canonical `closed_executable_operation` (§1.1/§1.2)."""

    if not isinstance(projection, dict):
        raise UnrepresentableSubjectError(
            ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION,
            "closed_executable_operation must be a mapping",
        )
    projection_map = cast("dict[str, JsonValue]", projection)
    expected_top = set(_REQUIRED_CLOSED_OP_GROUPS) | set(_REQUIRED_CLOSED_OP_SCALARS)
    actual_top = set(projection_map)
    missing = expected_top - actual_top
    surplus = actual_top - expected_top
    if missing:
        raise UnrepresentableSubjectError(
            ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION,
            f"closed_executable_operation missing required keys {sorted(missing)}",
        )
    if surplus:
        raise UnrepresentableSubjectError(
            ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION,
            f"closed_executable_operation carries unprojected keys {sorted(surplus)}",
        )
    for group, keys in _REQUIRED_CLOSED_OP_GROUPS.items():
        sub = projection_map[group]
        if not isinstance(sub, dict):
            raise UnrepresentableSubjectError(
                ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION,
                f"closed_executable_operation.{group} must be a mapping",
            )
        sub_missing = set(keys) - set(sub)
        sub_surplus = set(sub) - set(keys)
        if sub_missing:
            raise UnrepresentableSubjectError(
                ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION,
                f"closed_executable_operation.{group} missing keys {sorted(sub_missing)}",
            )
        if sub_surplus:
            raise UnrepresentableSubjectError(
                ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION,
                f"closed_executable_operation.{group} carries unprojected keys "
                f"{sorted(sub_surplus)}",
            )
    # Every value must be canonical JSON (no float / set / bytes / arbitrary object).
    # A non-canonical value is an unrepresentable-subject rejection, never repr().
    try:
        canonical_json_bytes(projection)
    except CanonicalJsonError as exc:
        raise UnrepresentableSubjectError(
            ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION,
            f"closed_executable_operation is not canonical JSON: {exc}",
        ) from exc


def _resolved_target_address(projection: JsonValue) -> dict[str, JsonValue]:
    # Runs only after ``_validate_closed_operation`` proved the closed shape, so the
    # nested mappings are present; narrow explicitly for the type checker.
    projection_map = cast("dict[str, JsonValue]", projection)
    resolved_target = projection_map["resolved_target"]
    if not isinstance(resolved_target, dict):
        raise UnrepresentableSubjectError(
            ExecutionSubjectRejectionCode.CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE,
            "resolved_target must be a mapping",
        )
    address = cast("dict[str, JsonValue]", resolved_target)["address"]
    if not isinstance(address, dict):
        raise UnrepresentableSubjectError(
            ExecutionSubjectRejectionCode.CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE,
            "resolved_target.address is required and must be a closed address projection",
        )
    return cast("dict[str, JsonValue]", address)


@dataclass(frozen=True, slots=True)
class ExecutionSubjectMember:
    """One executable operation bound into the subject.

    The scalar identity fields (candidate/claim ids, materiality commitment,
    time scope, jurisdiction, branch, regime, target region, expected paths) are
    sourced FROM ``candidate_claim`` — recomputing its id — so a member cannot
    commit a scalar that diverges from its claim. ``resolver_binding_id`` is the
    id an adapter recomputes from the existing `ResolverBinding` carrier.
    """

    member_ordinal: int
    candidate_claim: CandidateClaim
    resolver_binding_id: str
    closed_executable_operation: JsonValue
    member_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.member_ordinal, int) or isinstance(self.member_ordinal, bool):
            raise TypeError("member_ordinal must be an int")
        if self.member_ordinal < 0:
            raise ValueError("member_ordinal must be non-negative")
        if not isinstance(self.candidate_claim, CandidateClaim):
            raise TypeError("candidate_claim must be a CandidateClaim")
        object.__setattr__(
            self,
            "resolver_binding_id",
            _normalize_required(self.resolver_binding_id, "resolver_binding_id"),
        )
        _validate_closed_operation(self.closed_executable_operation)
        self._check_candidate_target_representable()
        object.__setattr__(
            self,
            "member_leaf_hash",
            leaf_hash(_DOMAIN_EXECUTION_SUBJECT_MEMBER, self._identity_body()),
        )

    def _check_candidate_target_representable(self) -> None:
        """Enforce sol §4's conservative consequence.

        `CandidateClaim` v1 target is only a ``(kind, label)`` path tuple. If the
        actual executable address carries a facet (``special``), an ordinal
        disambiguator, or a non-body compartment ``root``, the path-tuple claim
        under-specifies what executes → reject rather than mint an execution
        subject on an address the claim cannot faithfully represent.
        """

        address = _resolved_target_address(self.closed_executable_operation)
        special = address.get("special")
        ordinals = address.get("ordinals")
        root = address.get("root")
        # FacetKind.NONE projects to "" (no facet); a real facet is a non-empty value.
        if special not in (None, ""):
            raise UnrepresentableSubjectError(
                ExecutionSubjectRejectionCode.CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE,
                f"executable target carries facet {special!r}; CandidateClaim v1 target "
                "is a path tuple and cannot represent a facet target",
            )
        if ordinals:
            raise UnrepresentableSubjectError(
                ExecutionSubjectRejectionCode.CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE,
                f"executable target carries ordinals {ordinals!r}; CandidateClaim v1 "
                "target cannot represent ordinal disambiguation",
            )
        if root is not None:
            raise UnrepresentableSubjectError(
                ExecutionSubjectRejectionCode.CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE,
                f"executable target lives in compartment root {root!r}; CandidateClaim v1 "
                "target cannot represent a non-body compartment",
            )

    def _identity_body(self) -> dict[str, JsonValue]:
        claim = self.candidate_claim
        return {
            "schema": SCHEMA_EXECUTION_SUBJECT,
            "record": "execution_subject_member",
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "member_ordinal": self.member_ordinal,
            "candidate_claim_id": claim.recompute_id(),
            "candidate_id": claim.candidate_id,
            "operation_materiality_commitment": claim.operation_materiality_commitment,
            "resolver_binding_id": self.resolver_binding_id,
            "effective_time_scope": claim.effective_time_scope.to_canonical_dict(),
            "jurisdiction": claim.jurisdiction,
            "branch_id": claim.branch_id,
            "authority_regime": claim.authority_regime,
            "target_region": list(claim.target_region),
            "expected_migration_paths": list(claim.expected_migration_paths),
            "expected_recovery_paths": list(claim.expected_recovery_paths),
            "expected_editorial_projection_paths": list(
                claim.expected_editorial_projection_paths
            ),
            "closed_executable_operation": self.closed_executable_operation,
        }

    def recompute_leaf_hash(self) -> str:
        """Recompute the member leaf live (catches nested in-place tamper)."""

        return leaf_hash(_DOMAIN_EXECUTION_SUBJECT_MEMBER, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "member_leaf_hash": self.member_leaf_hash}


@dataclass(frozen=True, slots=True)
class ExecutionSubjectDescriptor:
    """Closed commitment to the exact operation(s) a permit may execute.

    EVIDENCE ONLY — authorizes nothing. Identity recomputes live on
    ``recompute_root()`` so a nested tamper of a member's closed projection is
    caught rather than trusting a stale cached root.
    """

    kind: SubjectKind
    members: tuple[ExecutionSubjectMember, ...]
    atomic_group_id: str | None = None
    member_root: str = field(init=False)
    execution_subject_root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_enum(self.kind, SubjectKind, "kind")
        members = tuple(self.members)
        if not members:
            raise ValueError("execution subject must have at least one member")
        for index, member in enumerate(members):
            if not isinstance(member, ExecutionSubjectMember):
                raise TypeError(f"members[{index}] must be an ExecutionSubjectMember")
        ordinals = [member.member_ordinal for member in members]
        if sorted(ordinals) != list(range(len(members))):
            raise ValueError(
                "member_ordinal values must be a contiguous 0..n-1 permutation, "
                f"got {sorted(ordinals)}"
            )
        ordered = tuple(sorted(members, key=lambda member: member.member_ordinal))
        object.__setattr__(self, "members", ordered)
        if self.kind is SubjectKind.SINGLE:
            if len(ordered) != 1:
                raise ValueError("a SINGLE subject must bind exactly one member")
            if self.atomic_group_id is not None:
                raise ValueError("a SINGLE subject must not carry an atomic_group_id")
        else:
            if len(ordered) < 2:
                raise ValueError("an ATOMIC_GROUP subject must bind at least two members")
            group_id = self.atomic_group_id
            if not group_id:
                raise ValueError("an ATOMIC_GROUP subject must carry an atomic_group_id")
            object.__setattr__(
                self,
                "atomic_group_id",
                _normalize_required(group_id, "atomic_group_id"),
            )
        object.__setattr__(
            self,
            "member_root",
            seq_root(
                _DOMAIN_EXECUTION_SUBJECT_MEMBER,
                [member.member_leaf_hash for member in ordered],
            ),
        )
        object.__setattr__(
            self,
            "execution_subject_root",
            leaf_hash(_DOMAIN_EXECUTION_SUBJECT, self._identity_body(self.member_root)),
        )

    def _identity_body(self, member_root: str) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EXECUTION_SUBJECT,
            "record": "execution_subject",
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "kind": self.kind.value,
            "atomic_group_id": self.atomic_group_id,
            "member_count": len(self.members),
            "member_root": member_root,
        }

    def recompute_root(self) -> str:
        """Recompute the subject root live, rebuilding every member leaf.

        A nested in-place tamper of a member's ``closed_executable_operation``
        changes the recomputed member leaf → the recomputed ``member_root`` → the
        recomputed subject root, so a caller comparing this against the stored
        ``execution_subject_root`` detects the tamper.
        """

        member_root = seq_root(
            _DOMAIN_EXECUTION_SUBJECT_MEMBER,
            [member.recompute_leaf_hash() for member in self.members],
        )
        return leaf_hash(_DOMAIN_EXECUTION_SUBJECT, self._identity_body(member_root))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(self.member_root),
            "members": [member.to_canonical_dict() for member in self.members],
            "execution_subject_root": self.execution_subject_root,
        }
