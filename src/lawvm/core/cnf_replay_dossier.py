"""Typed replay-dossier preflight for the CNF selected-state seam.

Frontend replay products already expose useful typed evidence: a materialized
``IRNode`` tree, migration ledger, timeline rows, and product metadata.  They
do not yet expose the owner binding required to map every materialized node to
an intrinsic identity/occupancy, nor the exact selected-state/account-head
commitments required by :mod:`lawvm.core.cnf_foundation`.

This module is the bounded bridge between those two facts.  It records the
real replay dossier, accepts only owner-supplied selected-state roots and
context heads, and emits typed blockers when either seam is absent.  It never
derives identity from labels, eIds, position, text, or Python object identity;
it never treats a structural IR hash as a legal-state root; and it never
grants replay or publication authority.
"""

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.substrate.canonical_json import JsonValue

from lawvm.core.cnf_foundation import (
    CNFProfile,
    CNFSelectedStateContext,
    CNFStatus,
    CONSERVATIVE_PROFILE,
)
from lawvm.core.cnf_selected_state_adapter import CNFSelectedStateProjection
from lawvm.core.cnf_selected_state_qualification import (
    CNFSelectedStateOwnerEvidence,
    CNFSelectedStateQualification,
    CNFQualificationStatus,
    qualify_materialized_ir_owner,
)
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.substrate.roots import leaf_hash

CNF_REPLAY_DOSSIER_SCHEMA: Final[str] = (
    "lawvm.cnf.replay_dossier.internal.v0"
)
_DOSSIER_DOMAIN: Final[str] = "cnf.replay_dossier.v0"
_SHAPE_DOMAIN: Final[str] = "cnf.replay_dossier.materialized_ir_shape.v0"


class CNFReplayDossierError(ValueError):
    """Malformed typed replay-dossier carrier."""


class CNFReplayDossierBlockerCode(StrEnum):
    """Prerequisites that prevent a dossier from entering CNF projection."""

    MISSING_SELECTED_STATE_ROOT = "CNF.DOSSIER_MISSING_SELECTED_STATE_ROOT"
    MISSING_CONTEXT_BINDING = "CNF.DOSSIER_MISSING_CONTEXT_BINDING"
    OWNER_JOIN_BLOCKED = "CNF.DOSSIER_OWNER_JOIN_BLOCKED"
    OWNER_PROJECTION_BLOCKED = "CNF.DOSSIER_OWNER_PROJECTION_BLOCKED"


def _token(value: JsonValue, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip() or "\x00" in value:
        raise CNFReplayDossierError(
            f"{field_name} must be non-empty canonical text"
        )
    return value


def _hash(value: JsonValue, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise CNFReplayDossierError(f"{field_name} must be a sha256 content hash")
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise CNFReplayDossierError(f"{field_name} has a non-hex digest") from exc
    return value


def _optional_token(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    return _token(value, field_name)


def _optional_hash(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    return _hash(value, field_name)


@dataclass(frozen=True, slots=True, match_args=False)
class CNFReplayContextEvidence:
    """Partially observed context supplied by a replay-product owner.

    Optional fields are intentional: an existing frontend can report exactly
    which account-head or selection coordinate it has not yet exposed.  A
    complete value is converted to the strict ``CNFSelectedStateContext``;
    missing fields never receive defaults.
    """

    jurisdiction: str | None = None
    frontend_id: str | None = None
    work_id: str | None = None
    as_of: str | None = None
    applicability_id: str | None = None
    language: str | None = None
    branch_id: str | None = None
    selected_source_id: str | None = None
    history_head: str | None = None
    source_account_head: str | None = None
    transition_account_head: str | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name, value in (
            ("jurisdiction", self.jurisdiction),
            ("frontend_id", self.frontend_id),
            ("work_id", self.work_id),
            ("as_of", self.as_of),
            ("applicability_id", self.applicability_id),
            ("language", self.language),
            ("branch_id", self.branch_id),
            ("selected_source_id", self.selected_source_id),
        ):
            _optional_token(value, f"context.{field_name}")
        _optional_hash(self.history_head, "context.history_head")
        _optional_hash(self.source_account_head, "context.source_account_head")
        _optional_hash(
            self.transition_account_head,
            "context.transition_account_head",
        )

    @property
    def missing_fields(self) -> tuple[str, ...]:
        missing: list[str] = []
        for field_name, value in (
            ("jurisdiction", self.jurisdiction),
            ("frontend_id", self.frontend_id),
            ("work_id", self.work_id),
            ("as_of", self.as_of),
            ("applicability_id", self.applicability_id),
            ("language", self.language),
            ("branch_id", self.branch_id),
            ("selected_source_id", self.selected_source_id),
            ("history_head", self.history_head),
            ("source_account_head", self.source_account_head),
            ("transition_account_head", self.transition_account_head),
        ):
            if value is None:
                missing.append(f"context.{field_name}")
        return tuple(missing)

    @property
    def complete(self) -> bool:
        return not self.missing_fields

    def as_context(self) -> CNFSelectedStateContext | None:
        if not self.complete:
            return None
        missing_after_complete = self.missing_fields
        if missing_after_complete:
            raise ValueError(
                "CNF selected state context marked complete but missing "
                + ", ".join(missing_after_complete)
            )
        if self.jurisdiction is None:
            raise ValueError("CNF selected state context marked complete but jurisdiction is null")
        if self.frontend_id is None:
            raise ValueError("CNF selected state context marked complete but frontend_id is null")
        if self.work_id is None:
            raise ValueError("CNF selected state context marked complete but work_id is null")
        if self.as_of is None:
            raise ValueError("CNF selected state context marked complete but as_of is null")
        if self.applicability_id is None:
            raise ValueError(
                "CNF selected state context marked complete but applicability_id is null"
            )
        if self.language is None:
            raise ValueError("CNF selected state context marked complete but language is null")
        if self.branch_id is None:
            raise ValueError("CNF selected state context marked complete but branch_id is null")
        if self.selected_source_id is None:
            raise ValueError(
                "CNF selected state context marked complete but selected_source_id is null"
            )
        if self.history_head is None:
            raise ValueError("CNF selected state context marked complete but history_head is null")
        if self.source_account_head is None:
            raise ValueError(
                "CNF selected state context marked complete but source_account_head is null"
            )
        if self.transition_account_head is None:
            raise ValueError(
                "CNF selected state context marked complete but transition_account_head is null"
            )
        return CNFSelectedStateContext(
            jurisdiction=self.jurisdiction,
            frontend_id=self.frontend_id,
            work_id=self.work_id,
            as_of=self.as_of,
            applicability_id=self.applicability_id,
            language=self.language,
            branch_id=self.branch_id,
            selected_source_id=self.selected_source_id,
            history_head=self.history_head,
            source_account_head=self.source_account_head,
            transition_account_head=self.transition_account_head,
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_REPLAY_DOSSIER_SCHEMA + ".context_evidence",
            "jurisdiction": self.jurisdiction,
            "frontend_id": self.frontend_id,
            "work_id": self.work_id,
            "as_of": self.as_of,
            "applicability_id": self.applicability_id,
            "language": self.language,
            "branch_id": self.branch_id,
            "selected_source_id": self.selected_source_id,
            "history_head": self.history_head,
            "source_account_head": self.source_account_head,
            "transition_account_head": self.transition_account_head,
            "missing_fields": list(self.missing_fields),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CNFReplayDossier:
    """Real replay evidence plus owner-supplied CNF prerequisites.

    ``materialized_ir_shape_root`` is derived only as a structural witness. It
    is deliberately not accepted as ``selected_state_root``: the structural
    hash is attrs-blind and therefore cannot silently become a legal-state
    commitment. A positive projection requires both an owner-supplied state
    root and a complete context/account-head binding.
    """

    owner: CNFSelectedStateOwnerEvidence
    context_evidence: CNFReplayContextEvidence = field(
        default_factory=CNFReplayContextEvidence
    )
    selected_state_root: str | None = None
    profile: CNFProfile = CONSERVATIVE_PROFILE
    materialized_ir_shape_root: str = field(init=False)
    dossier_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.owner) is not CNFSelectedStateOwnerEvidence:
            raise CNFReplayDossierError(
                "dossier.owner must be exactly CNFSelectedStateOwnerEvidence"
            )
        if type(self.context_evidence) is not CNFReplayContextEvidence:
            raise CNFReplayDossierError(
                "dossier.context_evidence must be exactly CNFReplayContextEvidence"
            )
        if self.selected_state_root is not None:
            object.__setattr__(
                self,
                "selected_state_root",
                _hash(self.selected_state_root, "dossier.selected_state_root"),
            )
        if type(self.profile) is not CNFProfile:
            raise CNFReplayDossierError(
                "dossier.profile must be exactly CNFProfile"
            )
        shape_hash = structural_subtree_hash(self.owner.materialized_root)
        object.__setattr__(
            self,
            "materialized_ir_shape_root",
            leaf_hash(_SHAPE_DOMAIN, {"structural_subtree_hash": shape_hash}),
        )
        object.__setattr__(
            self,
            "dossier_root",
            leaf_hash(_DOSSIER_DOMAIN, self._body()),
        )

    def with_fields(self, **changes: object) -> "CNFReplayDossier":
        """Named successor: patch init fields; recomputes dossier_root."""
        allowed = {
            "authorizes_mutation",
            "context_evidence",
            "owner",
            "profile",
            "replay_authorized",
            "selected_state_root"
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CNFReplayDossier.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def context(self) -> CNFSelectedStateContext | None:
        return self.context_evidence.as_context()

    @property
    def missing_projection_fields(self) -> tuple[str, ...]:
        missing: list[str] = []
        if self.selected_state_root is None:
            missing.append("selected_state_root")
        missing.extend(self.context_evidence.missing_fields)
        return tuple(missing)

    @property
    def ready_for_projection(self) -> bool:
        return not self.missing_projection_fields

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_REPLAY_DOSSIER_SCHEMA,
            "owner": self.owner.to_canonical_dict(),
            "context_evidence": self.context_evidence.to_canonical_dict(),
            "selected_state_root": self.selected_state_root,
            "profile_root": self.profile.profile_root,
            "materialized_ir_shape_root": self.materialized_ir_shape_root,
            "replay_authorized": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "dossier_root": self.dossier_root}

    def recompute_dossier_root(self) -> str:
        """Rebuild the dossier commitment from the current typed body."""

        return leaf_hash(_DOSSIER_DOMAIN, self._body())


@dataclass(frozen=True, slots=True, match_args=False)
class CNFReplayDossierBlocker:
    code: CNFReplayDossierBlockerCode
    missing_fields: tuple[str, ...]
    detail: str
    blocker_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, CNFReplayDossierBlockerCode):
            raise CNFReplayDossierError(
                "dossier blocker.code must be CNFReplayDossierBlockerCode"
            )
        fields = tuple(self.missing_fields)
        if not fields or any(type(value) is not str or not value.strip() for value in fields):
            raise CNFReplayDossierError(
                "dossier blocker.missing_fields must contain canonical text"
            )
        object.__setattr__(self, "missing_fields", fields)
        object.__setattr__(self, "detail", _token(self.detail, "blocker.detail"))
        object.__setattr__(
            self,
            "blocker_id",
            leaf_hash(_DOSSIER_DOMAIN + ".blocker", self.to_canonical_dict()),
        )

    def with_fields(self, **changes: object) -> "CNFReplayDossierBlocker":
        """Named successor: patch init fields; recomputes blocker_id."""
        allowed = {"code", "missing_fields", "detail"}
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CNFReplayDossierBlocker.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_REPLAY_DOSSIER_SCHEMA + ".blocker",
            "code": self.code.value,
            "missing_fields": list(self.missing_fields),
            "detail": self.detail,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CNFReplayDossierQualification:
    status: CNFQualificationStatus
    dossier: CNFReplayDossier
    owner_qualification: CNFSelectedStateQualification | None
    projection: CNFSelectedStateProjection | None
    blockers: tuple[CNFReplayDossierBlocker, ...]
    qualification_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, CNFQualificationStatus):
            raise CNFReplayDossierError(
                "dossier qualification.status must be CNFQualificationStatus"
            )
        if type(self.dossier) is not CNFReplayDossier:
            raise CNFReplayDossierError(
                "dossier qualification.dossier must be exactly CNFReplayDossier"
            )
        blockers = tuple(self.blockers)
        if any(type(item) is not CNFReplayDossierBlocker for item in blockers):
            raise CNFReplayDossierError(
                "dossier qualification.blockers must be typed"
            )
        if self.status is CNFQualificationStatus.QUALIFIED:
            if blockers or type(self.owner_qualification) is not CNFSelectedStateQualification:
                raise CNFReplayDossierError(
                    "qualified dossier must carry owner qualification and no blockers"
                )
            if type(self.projection) is not CNFSelectedStateProjection:
                raise CNFReplayDossierError(
                    "qualified dossier must carry a CNF projection"
                )
        elif not blockers:
            raise CNFReplayDossierError(
                "blocked dossier qualification must carry blockers"
            )
        object.__setattr__(self, "blockers", blockers)
        object.__setattr__(
            self,
            "qualification_root",
            leaf_hash(_DOSSIER_DOMAIN + ".qualification", self._body()),
        )

    def with_fields(self, **changes: object) -> "CNFReplayDossierQualification":
        """Named successor: patch init fields; recomputes qualification_root."""
        allowed = {
            "authorizes_mutation",
            "blockers",
            "dossier",
            "owner_qualification",
            "projection",
            "replay_authorized",
            "status"
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CNFReplayDossierQualification.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def qualified(self) -> bool:
        return self.status is CNFQualificationStatus.QUALIFIED

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_REPLAY_DOSSIER_SCHEMA + ".qualification",
            "status": self.status.value,
            "dossier_root": self.dossier.dossier_root,
            "owner_qualification_root": (
                self.owner_qualification.qualification_root
                if self.owner_qualification is not None
                else None
            ),
            "projection_status": (
                self.projection.projection.status if self.projection is not None else None
            ),
            "blockers": [item.blocker_id for item in self.blockers],
            "replay_authorized": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "qualification_root": self.qualification_root}

    def recompute_qualification_root(self) -> str:
        """Rebuild the qualification commitment from the current typed body."""

        return leaf_hash(_DOSSIER_DOMAIN + ".qualification", self._body())


def qualify_replay_dossier(
    dossier: CNFReplayDossier,
) -> CNFReplayDossierQualification:
    """Qualify one replay dossier without filling missing CNF prerequisites."""

    if type(dossier) is not CNFReplayDossier:
        raise CNFReplayDossierError("dossier must be exactly CNFReplayDossier")
    blockers: list[CNFReplayDossierBlocker] = []
    if dossier.selected_state_root is None:
        blockers.append(
            CNFReplayDossierBlocker(
                CNFReplayDossierBlockerCode.MISSING_SELECTED_STATE_ROOT,
                ("selected_state_root",),
                "replay product exposes materialized IR but no owner-supplied selected-state commitment",
            )
        )
    missing_context = dossier.context_evidence.missing_fields
    if missing_context:
        blockers.append(
            CNFReplayDossierBlocker(
                CNFReplayDossierBlockerCode.MISSING_CONTEXT_BINDING,
                missing_context,
                "replay product does not expose the complete exact context and account-head binding",
            )
        )
    context = dossier.context
    if blockers or context is None:
        return CNFReplayDossierQualification(
            status=CNFQualificationStatus.BLOCKED,
            dossier=dossier,
            owner_qualification=None,
            projection=None,
            blockers=tuple(blockers),
        )
    if dossier.selected_state_root is None:
        raise ValueError(
            "CNF replay dossier qualification requires selected_state_root when context is complete"
        )
    owner_qualification = qualify_materialized_ir_owner(
        dossier.owner,
        legal_state_root=dossier.selected_state_root,
        context=context,
        profile=dossier.profile,
    )
    if not owner_qualification.qualified:
        blockers.append(
            CNFReplayDossierBlocker(
                CNFReplayDossierBlockerCode.OWNER_JOIN_BLOCKED,
                ("owner_identity.entity_id", "owner_identity.incarnation_id", "owner_occupancy"),
                "owner identity/occupancy bindings did not qualify the materialized tree",
            )
        )
    if owner_qualification.projection.projection.status != CNFStatus.COMPLETE.value:
        blockers.append(
            CNFReplayDossierBlocker(
                CNFReplayDossierBlockerCode.OWNER_PROJECTION_BLOCKED,
                ("cnf_profile_input",),
                "owner-bound input reached CNF but the conservative profile remained blocked",
            )
        )
    if blockers:
        return CNFReplayDossierQualification(
            status=CNFQualificationStatus.BLOCKED,
            dossier=dossier,
            owner_qualification=owner_qualification,
            projection=owner_qualification.projection,
            blockers=tuple(blockers),
        )
    return CNFReplayDossierQualification(
        status=CNFQualificationStatus.QUALIFIED,
        dossier=dossier,
        owner_qualification=owner_qualification,
        projection=owner_qualification.projection,
        blockers=(),
    )


__all__ = [
    "CNFReplayContextEvidence",
    "CNFReplayDossier",
    "CNFReplayDossierBlocker",
    "CNFReplayDossierBlockerCode",
    "CNFReplayDossierError",
    "CNFReplayDossierQualification",
    "CNF_REPLAY_DOSSIER_SCHEMA",
    "qualify_replay_dossier",
]
