"""Bounded second-frontend qualification for the Swedish source family.

The Sweden source-history adapter owns typed source manifestations, revisions,
correction events, and a source-account head.  That is useful evidence for the
six-plan cross-frontend audit, but it is not a finite applicability universe,
selected legal state, CNF identity/occupancy binding, or public-claim schema.

This module records that boundary explicitly.  It is a read-only qualification
report: it does not parse text, derive a candidate from a rendered surface,
invent an identity, call replay, or promote a source-account root into another
plane.  The missing seams remain typed owner requirements until the Sweden
frontend supplies their actual owners.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source_account_checker import (
    SourceAccountCheckStatus,
)
from lawvm.sweden.source_history_adapter import (
    SESourceHistoryProjection,
    SESourceHistoryQualification,
    SESourceHistoryQualificationStatus,
)


SE_SECOND_FRONTEND_QUALIFICATION_SCHEMA: Final[str] = (
    "lawvm.sweden.second_frontend_qualification.internal.v0"
)
SE_SECOND_FRONTEND_QUALIFICATION_RULE_ID: Final[str] = (
    "se.second_frontend.typed_owner_audit.v1"
)
_REPORT_DOMAIN: Final[str] = "se.second_frontend_qualification.v0"


class SESecondFrontendQualificationError(ValueError):
    """Malformed typed Swedish second-frontend qualification input."""


class SESecondFrontendQualificationStatus(StrEnum):
    """The bounded audit cannot claim cross-plan qualification yet."""

    BLOCKED_MISSING_OWNER = "blocked_missing_owner"


class SESecondFrontendQualificationArea(StrEnum):
    """Six-plan seam whose independent owner is still absent in Sweden."""

    FINITE_SELECTION = "finite_selection"
    CNF = "cnf"
    PUBLIC_CLAIMS = "public_claims"


class SESecondFrontendRequirementCode(StrEnum):
    """Exact missing-owner vocabulary for the Swedish audit subject."""

    FINITE_APPLICABILITY_UNIVERSE_OWNER_MISSING = (
        "SE.FINITE_APPLICABILITY_UNIVERSE_OWNER_MISSING"
    )
    FINITE_EXPECTED_UNIVERSE_ROOT_OWNER_MISSING = (
        "SE.FINITE_EXPECTED_UNIVERSE_ROOT_OWNER_MISSING"
    )
    FINITE_SELECTION_RESULT_ACCOUNT_HEAD_OWNER_MISSING = (
        "SE.FINITE_SELECTION_RESULT_ACCOUNT_HEAD_OWNER_MISSING"
    )
    CNF_SELECTED_STATE_ROOT_OWNER_MISSING = "SE.CNF_SELECTED_STATE_ROOT_OWNER_MISSING"
    CNF_SELECTED_STATE_IDENTITY_OWNER_MISSING = (
        "SE.CNF_SELECTED_STATE_IDENTITY_OWNER_MISSING"
    )
    CNF_OCCUPANCY_OWNER_MISSING = "SE.CNF_OCCUPANCY_OWNER_MISSING"
    CNF_SELECTED_STATE_ACCOUNT_HEAD_OWNER_MISSING = (
        "SE.CNF_SELECTED_STATE_ACCOUNT_HEAD_OWNER_MISSING"
    )
    PUBLIC_CLAIM_EVALUATOR_RESULT_OWNER_MISSING = (
        "SE.PUBLIC_CLAIM_EVALUATOR_RESULT_OWNER_MISSING"
    )
    PUBLIC_CLAIM_CONTEXT_LIFECYCLE_OWNER_MISSING = (
        "SE.PUBLIC_CLAIM_CONTEXT_LIFECYCLE_OWNER_MISSING"
    )
    PUBLIC_SCHEMA_DESCRIPTOR_OWNER_MISSING = (
        "SE.PUBLIC_SCHEMA_DESCRIPTOR_OWNER_MISSING"
    )


def _text(value: object, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise SESecondFrontendQualificationError(
            f"{field_name} must be non-empty stripped text"
        )
    return value


def _hash(value: object, field_name: str) -> str:
    value = _text(value, field_name)
    if len(value) != 71 or not value.startswith("sha256:"):
        raise SESecondFrontendQualificationError(
            f"{field_name} must be a sha256 content hash"
        )
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise SESecondFrontendQualificationError(
            f"{field_name} must contain a hexadecimal digest"
        ) from exc
    return value


def _text_tuple(values: object, field_name: str) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise SESecondFrontendQualificationError(
            f"{field_name} must be tuple[str, ...] of stripped text"
        )
    validated: list[str] = []
    for value in values:
        if type(value) is not str or not value or value != value.strip():
            raise SESecondFrontendQualificationError(
                f"{field_name} must be tuple[str, ...] of stripped text"
            )
        validated.append(value)
    return tuple(validated)


@dataclass(frozen=True, slots=True)
class SESourceOwnerFacts:
    """Typed source facts actually owned by the Sweden history path."""

    source_work_id: str
    source_record_id: str
    manifestation_id: str
    coordinate_id: str
    revision_id: str
    source_account_head_root: str
    source_account_head_sequence: int
    source_selection_status: str
    source_history_status: SESourceHistoryQualificationStatus
    source_account_check_status: SourceAccountCheckStatus

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name, value in (
            ("source_work_id", self.source_work_id),
            ("source_selection_status", self.source_selection_status),
        ):
            _text(value, f"source_facts.{field_name}")
        for field_name, value in (
            ("source_record_id", self.source_record_id),
            ("manifestation_id", self.manifestation_id),
            ("coordinate_id", self.coordinate_id),
            ("revision_id", self.revision_id),
            ("source_account_head_root", self.source_account_head_root),
        ):
            _hash(value, f"source_facts.{field_name}")
        if type(self.source_account_head_sequence) is not int or (
            self.source_account_head_sequence <= 0
        ):
            raise SESecondFrontendQualificationError(
                "source_facts.source_account_head_sequence must be positive"
            )
        if not isinstance(
            self.source_history_status, SESourceHistoryQualificationStatus
        ):
            raise SESecondFrontendQualificationError(
                "source_facts.source_history_status must be registered"
            )
        if not isinstance(self.source_account_check_status, SourceAccountCheckStatus):
            raise SESecondFrontendQualificationError(
                "source_facts.source_account_check_status must be registered"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": SE_SECOND_FRONTEND_QUALIFICATION_SCHEMA + ".source_facts",
            "source_work_id": self.source_work_id,
            "source_record_id": self.source_record_id,
            "manifestation_id": self.manifestation_id,
            "coordinate_id": self.coordinate_id,
            "revision_id": self.revision_id,
            "source_account_head_root": self.source_account_head_root,
            "source_account_head_sequence": self.source_account_head_sequence,
            "source_selection_status": self.source_selection_status,
            "source_history_status": self.source_history_status.value,
            "source_account_check_status": self.source_account_check_status.value,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class SESecondFrontendOwnerRequirement:
    """One concrete typed owner commitment still absent from Sweden."""

    area: SESecondFrontendQualificationArea
    code: SESecondFrontendRequirementCode
    owner_role: str
    subject: str
    detail: str
    evidence_refs: tuple[str, ...]
    requirement_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.area, SESecondFrontendQualificationArea):
            raise SESecondFrontendQualificationError(
                "requirement.area must be registered"
            )
        if not isinstance(self.code, SESecondFrontendRequirementCode):
            raise SESecondFrontendQualificationError(
                "requirement.code must be registered"
            )
        for field_name, value in (
            ("owner_role", self.owner_role),
            ("subject", self.subject),
            ("detail", self.detail),
        ):
            _text(value, f"requirement.{field_name}")
        evidence_refs = _text_tuple(self.evidence_refs, "requirement.evidence_refs")
        if not evidence_refs:
            raise SESecondFrontendQualificationError(
                "requirement.evidence_refs must retain a typed witness"
            )
        object.__setattr__(self, "evidence_refs", evidence_refs)
        object.__setattr__(
            self,
            "requirement_id",
            leaf_hash(
                _REPORT_DOMAIN + ".requirement",
                self.to_canonical_dict(),
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": SE_SECOND_FRONTEND_QUALIFICATION_SCHEMA + ".requirement",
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
class SESecondFrontendQualificationReport:
    """Read-only Sweden report for finite selection, CNF, and public claims."""

    status: SESecondFrontendQualificationStatus
    source_facts: SESourceOwnerFacts
    source_history_qualification_root: str
    requirements: tuple[SESecondFrontendOwnerRequirement, ...]
    rule_id: str = SE_SECOND_FRONTEND_QUALIFICATION_RULE_ID
    report_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, SESecondFrontendQualificationStatus):
            raise SESecondFrontendQualificationError(
                "report.status must be registered"
            )
        if type(self.source_facts) is not SESourceOwnerFacts:
            raise SESecondFrontendQualificationError(
                "report.source_facts must be exactly SESourceOwnerFacts"
            )
        _hash(
            self.source_history_qualification_root,
            "report.source_history_qualification_root",
        )
        if type(self.requirements) is not tuple or any(
            type(item) is not SESecondFrontendOwnerRequirement
            for item in self.requirements
        ):
            raise SESecondFrontendQualificationError(
                "report.requirements must be typed tuple"
            )
        if not self.requirements:
            raise SESecondFrontendQualificationError(
                "report.requirements must retain missing owners"
            )
        if self.rule_id != SE_SECOND_FRONTEND_QUALIFICATION_RULE_ID:
            raise SESecondFrontendQualificationError(
                "report.rule_id is outside the registered audit lane"
            )
        object.__setattr__(
            self,
            "report_root",
            leaf_hash(_REPORT_DOMAIN + ".report", self._body()),
        )

    @property
    def qualified(self) -> bool:
        """The current audit is intentionally blocked until owners are added."""

        return False

    def has_requirement(
        self,
        code: SESecondFrontendRequirementCode,
    ) -> bool:
        if not isinstance(code, SESecondFrontendRequirementCode):
            raise SESecondFrontendQualificationError(
                "code must be SESecondFrontendRequirementCode"
            )
        return any(item.code is code for item in self.requirements)

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SE_SECOND_FRONTEND_QUALIFICATION_SCHEMA,
            "status": self.status.value,
            "rule_id": self.rule_id,
            "source_facts": self.source_facts.to_canonical_dict(),
            "source_history_qualification_root": self.source_history_qualification_root,
            "requirements": [item.requirement_id for item in self.requirements],
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "report_root": self.report_root}


def _source_facts(
    projection: SESourceHistoryProjection,
    qualification: SESourceHistoryQualification,
) -> SESourceOwnerFacts:
    coordinates = projection.account.coordinates
    if len(coordinates) != 1:
        raise SESecondFrontendQualificationError(
            "Sweden source-history projection must expose exactly one typed coordinate"
        )
    coordinate = coordinates[0]
    head = projection.account.account_head
    return SESourceOwnerFacts(
        source_work_id=coordinate.work_id,
        source_record_id=projection.source_record_id,
        manifestation_id=projection.manifestation_id,
        coordinate_id=projection.coordinate_id,
        revision_id=projection.revision_id,
        source_account_head_root=head.source_account_root,
        source_account_head_sequence=head.source_ledger_head,
        source_selection_status=projection.selection.status.value,
        source_history_status=projection.qualification_status,
        source_account_check_status=qualification.account_check.status,
    )


def _requirements(
    facts: SESourceOwnerFacts,
) -> tuple[SESecondFrontendOwnerRequirement, ...]:
    witness = (facts.source_account_head_root, facts.source_record_id)
    subject = facts.source_work_id
    rows = (
        (
            SESecondFrontendQualificationArea.FINITE_SELECTION,
            SESecondFrontendRequirementCode.FINITE_APPLICABILITY_UNIVERSE_OWNER_MISSING,
            "Sweden finite-applicability owner",
            "no independently enumerated typed applicability population exists; source-history rows are not candidate cells",
        ),
        (
            SESecondFrontendQualificationArea.FINITE_SELECTION,
            SESecondFrontendRequirementCode.FINITE_EXPECTED_UNIVERSE_ROOT_OWNER_MISSING,
            "Sweden finite-universe checker owner",
            "no separately produced expected candidate/result universe root is bound to this subject",
        ),
        (
            SESecondFrontendQualificationArea.FINITE_SELECTION,
            SESecondFrontendRequirementCode.FINITE_SELECTION_RESULT_ACCOUNT_HEAD_OWNER_MISSING,
            "Sweden selection-result account owner",
            "the source-account head cannot stand in for a finite selection result/account head",
        ),
        (
            SESecondFrontendQualificationArea.CNF,
            SESecondFrontendRequirementCode.CNF_SELECTED_STATE_ROOT_OWNER_MISSING,
            "Sweden selected-state commitment owner",
            "no owner-supplied selected legal-state root is exposed for this source subject",
        ),
        (
            SESecondFrontendQualificationArea.CNF,
            SESecondFrontendRequirementCode.CNF_SELECTED_STATE_IDENTITY_OWNER_MISSING,
            "Sweden selected-state identity owner",
            "no versioned intrinsic legal-state node/incarnation identity binding is exposed",
        ),
        (
            SESecondFrontendQualificationArea.CNF,
            SESecondFrontendRequirementCode.CNF_OCCUPANCY_OWNER_MISSING,
            "Sweden selected-state occupancy owner",
            "no typed occupancy/tombstone binding is exposed for the selected legal state",
        ),
        (
            SESecondFrontendQualificationArea.CNF,
            SESecondFrontendRequirementCode.CNF_SELECTED_STATE_ACCOUNT_HEAD_OWNER_MISSING,
            "Sweden selected-state context owner",
            "source history supplies a source head only; selected-state, branch, and CNF account-head context are absent",
        ),
        (
            SESecondFrontendQualificationArea.PUBLIC_CLAIMS,
            SESecondFrontendRequirementCode.PUBLIC_CLAIM_EVALUATOR_RESULT_OWNER_MISSING,
            "Sweden public-claim evaluator owner",
            "no typed exact-context evaluator result is produced for this frontend subject",
        ),
        (
            SESecondFrontendQualificationArea.PUBLIC_CLAIMS,
            SESecondFrontendRequirementCode.PUBLIC_CLAIM_CONTEXT_LIFECYCLE_OWNER_MISSING,
            "Sweden public-claim lifecycle owner",
            "no append-only claim context/result lifecycle evidence is bound to this source account",
        ),
        (
            SESecondFrontendQualificationArea.PUBLIC_CLAIMS,
            SESecondFrontendRequirementCode.PUBLIC_SCHEMA_DESCRIPTOR_OWNER_MISSING,
            "public schema descriptor owner",
            "no owner-ratified public schema descriptor/registry is supplied; schema freeze remains blocked",
        ),
    )
    return tuple(
        SESecondFrontendOwnerRequirement(
            area=area,
            code=code,
            owner_role=owner_role,
            subject=subject,
            detail=detail,
            evidence_refs=witness,
        )
        for area, code, owner_role, detail in rows
    )


def qualify_se_second_frontend(
    projection: SESourceHistoryProjection,
    qualification: SESourceHistoryQualification,
) -> SESecondFrontendQualificationReport:
    """Audit typed Sweden evidence against the three second-frontend plans."""

    if type(projection) is not SESourceHistoryProjection:
        raise SESecondFrontendQualificationError(
            "projection must be exactly SESourceHistoryProjection"
        )
    if type(qualification) is not SESourceHistoryQualification:
        raise SESecondFrontendQualificationError(
            "qualification must be exactly SESourceHistoryQualification"
        )
    facts = _source_facts(projection, qualification)
    qualification_root = leaf_hash(
        _REPORT_DOMAIN + ".source_history_qualification",
        {
            "account_check": qualification.account_check.to_canonical_dict(),
            "correction_closed": qualification.correction_closure.closed,
            "currentness": (
                qualification.currentness.status.value
                if qualification.currentness is not None
                else None
            ),
            "invalidation_plan_ids": [
                item.plan_id for item in qualification.invalidation_plans
            ],
            "blocker_ids": [item.blocker_id for item in qualification.blockers],
        },
    )
    return SESecondFrontendQualificationReport(
        status=SESecondFrontendQualificationStatus.BLOCKED_MISSING_OWNER,
        source_facts=facts,
        source_history_qualification_root=qualification_root,
        requirements=_requirements(facts),
    )


__all__ = [
    "SESourceOwnerFacts",
    "SESecondFrontendOwnerRequirement",
    "SESecondFrontendQualificationArea",
    "SESecondFrontendQualificationError",
    "SESecondFrontendQualificationReport",
    "SESecondFrontendQualificationStatus",
    "SESecondFrontendRequirementCode",
    "SE_SECOND_FRONTEND_QUALIFICATION_RULE_ID",
    "SE_SECOND_FRONTEND_QUALIFICATION_SCHEMA",
    "qualify_se_second_frontend",
]
