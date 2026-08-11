"""Bounded UK second-frontend qualification for the algebra seams.

The UK frontend currently owns typed effect-feed rows and their source-row
identity.  That is useful evidence for the finite-selection, CNF, and public-
claim audits, but it is not any of those owners.  In particular, an effect-row
root is not an applicability universe, a selected legal-state root, a node
identity/occupancy binding, or a public claim result.

This module is deliberately a read-only wiring report.  It consumes only
``UKEffectRecord`` values already produced by the UK acquisition/effect-feed
owner.  It does not call the selector or replay, parse source text, derive an
identity from labels/position/text, or grant an execution permit.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.uk_legislation.effects import UKEffectRecord


UK_SECOND_FRONTEND_QUALIFICATION_SCHEMA: Final[str] = (
    "lawvm.uk_legislation.second_frontend_qualification.internal.v0"
)
UK_SECOND_FRONTEND_QUALIFICATION_RULE_ID: Final[str] = (
    "uk.second_frontend.typed_effect_owner_audit.v1"
)
_REPORT_DOMAIN: Final[str] = "uk.second_frontend_qualification.v0"


class UKSecondFrontendQualificationError(ValueError):
    """Malformed typed UK second-frontend qualification input."""


class UKSecondFrontendQualificationStatus(StrEnum):
    """The bounded audit cannot claim cross-plan qualification yet."""

    BLOCKED_MISSING_OWNER = "blocked_missing_owner"


class UKSecondFrontendQualificationArea(StrEnum):
    """Six-plan seam whose independent owner is absent in the UK product."""

    FINITE_SELECTION = "finite_selection"
    CNF = "cnf"
    PUBLIC_CLAIMS = "public_claims"


class UKSecondFrontendRequirementCode(StrEnum):
    """Exact missing-owner vocabulary for the UK audit subject."""

    FINITE_APPLICABILITY_UNIVERSE_OWNER_MISSING = (
        "UK.FINITE_APPLICABILITY_UNIVERSE_OWNER_MISSING"
    )
    FINITE_EXPECTED_UNIVERSE_ROOT_OWNER_MISSING = (
        "UK.FINITE_EXPECTED_UNIVERSE_ROOT_OWNER_MISSING"
    )
    FINITE_SELECTION_RESULT_ACCOUNT_HEAD_OWNER_MISSING = (
        "UK.FINITE_SELECTION_RESULT_ACCOUNT_HEAD_OWNER_MISSING"
    )
    CNF_SELECTED_STATE_ROOT_OWNER_MISSING = "UK.CNF_SELECTED_STATE_ROOT_OWNER_MISSING"
    CNF_SELECTED_STATE_IDENTITY_OWNER_MISSING = (
        "UK.CNF_SELECTED_STATE_IDENTITY_OWNER_MISSING"
    )
    CNF_OCCUPANCY_OWNER_MISSING = "UK.CNF_OCCUPANCY_OWNER_MISSING"
    CNF_SELECTED_STATE_ACCOUNT_HEAD_OWNER_MISSING = (
        "UK.CNF_SELECTED_STATE_ACCOUNT_HEAD_OWNER_MISSING"
    )
    PUBLIC_CLAIM_EVALUATOR_RESULT_OWNER_MISSING = (
        "UK.PUBLIC_CLAIM_EVALUATOR_RESULT_OWNER_MISSING"
    )
    PUBLIC_CLAIM_CONTEXT_LIFECYCLE_OWNER_MISSING = (
        "UK.PUBLIC_CLAIM_CONTEXT_LIFECYCLE_OWNER_MISSING"
    )
    PUBLIC_SCHEMA_DESCRIPTOR_OWNER_MISSING = (
        "UK.PUBLIC_SCHEMA_DESCRIPTOR_OWNER_MISSING"
    )


def _text(value: object, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise UKSecondFrontendQualificationError(
            f"{field_name} must be non-empty stripped text"
        )
    return value


def _hash(value: object, field_name: str) -> str:
    value = _text(value, field_name)
    if len(value) != 71 or not value.startswith("sha256:"):
        raise UKSecondFrontendQualificationError(
            f"{field_name} must be a sha256 content hash"
        )
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise UKSecondFrontendQualificationError(
            f"{field_name} must contain a hexadecimal digest"
        ) from exc
    return value


@dataclass(frozen=True, slots=True)
class UKSourceEffectOwnerFacts:
    """Typed source facts already owned by the UK effect-feed path.

    The two roots commit only effect-row evidence.  They intentionally do not
    claim a source-history account head or a selected legal-state commitment.
    ``missing_effect_id_count`` is retained rather than silently filtering
    malformed rows from the evidence population.
    """

    unit_id: str
    source_effect_count: int
    source_effect_id_root: str
    source_effect_rows_root: str
    applied_effect_count: int
    metadata_only_effect_count: int
    missing_effect_id_count: int

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _text(self.unit_id, "source_facts.unit_id")
        _hash(self.source_effect_id_root, "source_facts.source_effect_id_root")
        _hash(self.source_effect_rows_root, "source_facts.source_effect_rows_root")
        for field_name, value in (
            ("source_effect_count", self.source_effect_count),
            ("applied_effect_count", self.applied_effect_count),
            ("metadata_only_effect_count", self.metadata_only_effect_count),
            ("missing_effect_id_count", self.missing_effect_id_count),
        ):
            if type(value) is not int or value < 0:
                raise UKSecondFrontendQualificationError(
                    f"source_facts.{field_name} must be a non-negative integer"
                )
        if self.applied_effect_count > self.source_effect_count:
            raise UKSecondFrontendQualificationError(
                "source_facts.applied_effect_count exceeds source effect count"
            )
        if self.metadata_only_effect_count > self.source_effect_count:
            raise UKSecondFrontendQualificationError(
                "source_facts.metadata_only_effect_count exceeds source effect count"
            )
        if self.missing_effect_id_count > self.source_effect_count:
            raise UKSecondFrontendQualificationError(
                "source_facts.missing_effect_id_count exceeds source effect count"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": UK_SECOND_FRONTEND_QUALIFICATION_SCHEMA + ".source_facts",
            "unit_id": self.unit_id,
            "source_effect_count": self.source_effect_count,
            "source_effect_id_root": self.source_effect_id_root,
            "source_effect_rows_root": self.source_effect_rows_root,
            "applied_effect_count": self.applied_effect_count,
            "metadata_only_effect_count": self.metadata_only_effect_count,
            "missing_effect_id_count": self.missing_effect_id_count,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class UKSecondFrontendOwnerRequirement:
    """One concrete typed owner commitment still absent from the UK frontend."""

    area: UKSecondFrontendQualificationArea
    code: UKSecondFrontendRequirementCode
    owner_role: str
    subject: str
    detail: str
    evidence_refs: tuple[str, ...]
    requirement_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.area, UKSecondFrontendQualificationArea):
            raise UKSecondFrontendQualificationError(
                "requirement.area must be registered"
            )
        if not isinstance(self.code, UKSecondFrontendRequirementCode):
            raise UKSecondFrontendQualificationError(
                "requirement.code must be registered"
            )
        for field_name, value in (
            ("owner_role", self.owner_role),
            ("subject", self.subject),
            ("detail", self.detail),
        ):
            _text(value, f"requirement.{field_name}")
        if type(self.evidence_refs) is not tuple or any(
            type(value) is not str or not value or value != value.strip()
            for value in self.evidence_refs
        ):
            raise UKSecondFrontendQualificationError(
                "requirement.evidence_refs must be tuple[str, ...] of stripped text"
            )
        if not self.evidence_refs:
            raise UKSecondFrontendQualificationError(
                "requirement.evidence_refs must retain a typed witness"
            )
        object.__setattr__(
            self,
            "requirement_id",
            leaf_hash(_REPORT_DOMAIN + ".requirement", self.to_canonical_dict()),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": UK_SECOND_FRONTEND_QUALIFICATION_SCHEMA + ".requirement",
            "area": self.area.value,
            "code": self.code.value,
            "owner_role": self.owner_role,
            "subject": self.subject,
            "detail": self.detail,
            "evidence_refs": list(self.evidence_refs),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class UKSecondFrontendQualificationReport:
    """Read-only UK report for finite selection, CNF, and public claims."""

    status: UKSecondFrontendQualificationStatus
    source_facts: UKSourceEffectOwnerFacts
    requirements: tuple[UKSecondFrontendOwnerRequirement, ...]
    rule_id: str = UK_SECOND_FRONTEND_QUALIFICATION_RULE_ID
    report_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, UKSecondFrontendQualificationStatus):
            raise UKSecondFrontendQualificationError(
                "report.status must be registered"
            )
        if type(self.source_facts) is not UKSourceEffectOwnerFacts:
            raise UKSecondFrontendQualificationError(
                "report.source_facts must be exactly UKSourceEffectOwnerFacts"
            )
        if type(self.requirements) is not tuple or any(
            type(item) is not UKSecondFrontendOwnerRequirement
            for item in self.requirements
        ):
            raise UKSecondFrontendQualificationError(
                "report.requirements must be typed tuple"
            )
        if not self.requirements:
            raise UKSecondFrontendQualificationError(
                "report.requirements must retain missing owners"
            )
        codes = tuple(item.code for item in self.requirements)
        if len(codes) != len(set(codes)):
            raise UKSecondFrontendQualificationError(
                "report.requirements must contain one row per owner blocker"
            )
        if self.rule_id != UK_SECOND_FRONTEND_QUALIFICATION_RULE_ID:
            raise UKSecondFrontendQualificationError(
                "report.rule_id is outside the registered audit lane"
            )
        object.__setattr__(
            self,
            "report_root",
            leaf_hash(_REPORT_DOMAIN + ".report", self._body()),
        )

    @property
    def qualified(self) -> bool:
        """The UK audit remains blocked until independent owners are added."""

        return False

    def has_requirement(self, code: UKSecondFrontendRequirementCode) -> bool:
        if not isinstance(code, UKSecondFrontendRequirementCode):
            raise UKSecondFrontendQualificationError(
                "code must be UKSecondFrontendRequirementCode"
            )
        return any(item.code is code for item in self.requirements)

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": UK_SECOND_FRONTEND_QUALIFICATION_SCHEMA,
            "status": self.status.value,
            "rule_id": self.rule_id,
            "source_facts": self.source_facts.to_canonical_dict(),
            "requirements": [item.requirement_id for item in self.requirements],
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "report_root": self.report_root}


def _source_facts(
    unit_id: str,
    effects: Sequence[UKEffectRecord],
) -> UKSourceEffectOwnerFacts:
    """Project the existing effect-feed owner without selecting/replaying."""

    _text(unit_id, "unit_id")
    effect_values = tuple(effects)
    if any(type(effect) is not UKEffectRecord for effect in effect_values):
        raise UKSecondFrontendQualificationError(
            "effects must contain exactly UKEffectRecord values"
        )
    effect_ids = tuple(str(effect.effect_id) for effect in effect_values)
    row_facts = tuple(
        (
            str(effect.effect_id),
            str(effect.effect_type),
            bool(effect.applied),
            bool(effect.requires_applied),
            bool(effect.metadata_only),
        )
        for effect in effect_values
    )
    return UKSourceEffectOwnerFacts(
        unit_id=unit_id,
        source_effect_count=len(effect_values),
        source_effect_id_root=leaf_hash(
            _REPORT_DOMAIN + ".effect_ids",
            {"effect_ids": sorted(effect_ids)},
        ),
        source_effect_rows_root=leaf_hash(
            _REPORT_DOMAIN + ".effect_rows",
            {
                "rows": [
                    list(row)
                    for row in sorted(row_facts, key=lambda row: (row[0], row[1]))
                ]
            },
        ),
        applied_effect_count=sum(1 for effect in effect_values if effect.applied),
        metadata_only_effect_count=sum(
            1 for effect in effect_values if effect.metadata_only
        ),
        missing_effect_id_count=sum(1 for effect in effect_values if not effect.effect_id),
    )


def _requirements(
    facts: UKSourceEffectOwnerFacts,
) -> tuple[UKSecondFrontendOwnerRequirement, ...]:
    witness = (facts.source_effect_rows_root, facts.unit_id)
    subject = facts.unit_id
    rows = (
        (
            UKSecondFrontendQualificationArea.FINITE_SELECTION,
            UKSecondFrontendRequirementCode.FINITE_APPLICABILITY_UNIVERSE_OWNER_MISSING,
            "UK finite-applicability owner",
            "UK effect rows are not an independently enumerated applicability candidate population",
        ),
        (
            UKSecondFrontendQualificationArea.FINITE_SELECTION,
            UKSecondFrontendRequirementCode.FINITE_EXPECTED_UNIVERSE_ROOT_OWNER_MISSING,
            "UK finite-universe checker owner",
            "no separately produced expected candidate/result universe root is bound to this subject",
        ),
        (
            UKSecondFrontendQualificationArea.FINITE_SELECTION,
            UKSecondFrontendRequirementCode.FINITE_SELECTION_RESULT_ACCOUNT_HEAD_OWNER_MISSING,
            "UK selection-result account owner",
            "the effect-row evidence has no finite-selection result account head",
        ),
        (
            UKSecondFrontendQualificationArea.CNF,
            UKSecondFrontendRequirementCode.CNF_SELECTED_STATE_ROOT_OWNER_MISSING,
            "UK selected-state commitment owner",
            "the effect-feed path exposes no owner-supplied selected legal-state root",
        ),
        (
            UKSecondFrontendQualificationArea.CNF,
            UKSecondFrontendRequirementCode.CNF_SELECTED_STATE_IDENTITY_OWNER_MISSING,
            "UK selected-state identity owner",
            "no versioned intrinsic legal-state node/incarnation identity binding is exposed",
        ),
        (
            UKSecondFrontendQualificationArea.CNF,
            UKSecondFrontendRequirementCode.CNF_OCCUPANCY_OWNER_MISSING,
            "UK selected-state occupancy owner",
            "no typed occupancy/tombstone binding is exposed for the selected legal state",
        ),
        (
            UKSecondFrontendQualificationArea.CNF,
            UKSecondFrontendRequirementCode.CNF_SELECTED_STATE_ACCOUNT_HEAD_OWNER_MISSING,
            "UK selected-state context owner",
            "effect rows supply source witnesses only; selected-state, branch, and CNF account-head context are absent",
        ),
        (
            UKSecondFrontendQualificationArea.PUBLIC_CLAIMS,
            UKSecondFrontendRequirementCode.PUBLIC_CLAIM_EVALUATOR_RESULT_OWNER_MISSING,
            "UK public-claim evaluator owner",
            "no typed exact-context evaluator result is produced for this frontend subject",
        ),
        (
            UKSecondFrontendQualificationArea.PUBLIC_CLAIMS,
            UKSecondFrontendRequirementCode.PUBLIC_CLAIM_CONTEXT_LIFECYCLE_OWNER_MISSING,
            "UK public-claim lifecycle owner",
            "no append-only claim context/result lifecycle evidence is bound to this effect feed",
        ),
        (
            UKSecondFrontendQualificationArea.PUBLIC_CLAIMS,
            UKSecondFrontendRequirementCode.PUBLIC_SCHEMA_DESCRIPTOR_OWNER_MISSING,
            "public schema descriptor owner",
            "no owner-ratified public schema descriptor/registry is supplied; schema freeze remains blocked",
        ),
    )
    return tuple(
        UKSecondFrontendOwnerRequirement(
            area=area,
            code=code,
            owner_role=owner_role,
            subject=subject,
            detail=detail,
            evidence_refs=witness,
        )
        for area, code, owner_role, detail in rows
    )


def qualify_uk_second_frontend(
    unit_id: str,
    effects: Sequence[UKEffectRecord],
) -> UKSecondFrontendQualificationReport:
    """Audit the typed UK effect-feed owner against the three algebra plans."""

    facts = _source_facts(unit_id, effects)
    return UKSecondFrontendQualificationReport(
        status=UKSecondFrontendQualificationStatus.BLOCKED_MISSING_OWNER,
        source_facts=facts,
        requirements=_requirements(facts),
    )


__all__ = [
    "UKSourceEffectOwnerFacts",
    "UKSecondFrontendOwnerRequirement",
    "UKSecondFrontendQualificationArea",
    "UKSecondFrontendQualificationError",
    "UKSecondFrontendQualificationReport",
    "UKSecondFrontendQualificationStatus",
    "UKSecondFrontendRequirementCode",
    "UK_SECOND_FRONTEND_QUALIFICATION_RULE_ID",
    "UK_SECOND_FRONTEND_QUALIFICATION_SCHEMA",
    "qualify_uk_second_frontend",
]
