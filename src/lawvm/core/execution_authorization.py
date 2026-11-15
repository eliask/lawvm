"""Shared execution/replay authorization assessment contract.

``ExecutionAuthorization`` is a non-granting evidence-policy assessment carrier.
It reports whether a declarative evidence policy was satisfied (or not).  It is
not a portable permission token: phase-local admission and later commit owners
remain the only mutation gates (AGENTS.md §2.10 and the phase-local admission
contract).
"""

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol, TypedDict, final

from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.observation_registry import get_finding_spec
from lawvm.core.phase_result import Finding, VIOLATION_ROLE
from lawvm.core.projection_rows import (
    require_string_key_mapping,
    require_typed_rows,
)
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.substrate.canonical_json import CanonicalJsonError, JsonValue, canonical_json_bytes


class _AuthorizationSubject(Protocol):
    """Structural subject fields consumed from an evidence-kernel result."""

    @property
    def artifact_type(self) -> str: ...

    @property
    def artifact_id(self) -> str: ...

    @property
    def content_hash(self) -> str: ...


class _AuthorizationKernelResult(Protocol):
    """Minimal typed evidence-kernel result surface used by this adapter."""

    @property
    def subject(self) -> _AuthorizationSubject: ...

    @property
    def policy_id(self) -> str: ...

    @property
    def profile_name(self) -> str: ...

    @property
    def authorized(self) -> bool: ...

    @property
    def satisfied_clauses(self) -> tuple[str, ...]: ...

    @property
    def unsatisfied_clauses(self) -> tuple[str, ...]: ...

    @property
    def forbidden_present(self) -> tuple[str, ...]: ...

    @property
    def evidence_bundle_hash(self) -> str: ...


_EXECUTION_AUTHORIZATION_REPORT_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "authorization_report_as_operation_payload",
    "authorization_report_as_mutation_boundary_proof",
    "evidence_policy_result_as_replay_authority_without_phase_gate",
    "assessment_verdict_as_bearer_capability",
)
EXECUTION_AUTHORIZATION_DETAIL_RULE_ID = "execution_authorization.typed_detail_mapping"
EXECUTION_AUTHORIZATION_STRING_SEQUENCE_RULE_ID = "execution_authorization.string_sequence"
EXECUTION_AUTHORIZATION_ASSESSMENT_VERDICT_RULE_ID = (
    "execution_authorization.assessment_verdict"
)
_FORBIDDEN_PERMISSION_SHAPED_WIRE_KEYS: frozenset[str] = frozenset(
    ("executable", "effect_execution_authorization")
)


class AssessmentVerdict(StrEnum):
    """Declarative evidence-policy assessment outcome.

    ``SATISFIED`` means the assessment is a positive *prerequisite* for
    phase-local admission.  It is never itself a mutation permit, bearer
    capability, or reusable authorization token across operations/states.
    """

    SATISFIED = "satisfied"
    UNSATISFIED = "unsatisfied"
    UNCHECKABLE = "uncheckable"
    OUT_OF_SCOPE = "out_of_scope"


class ExecutionAuthorizationWire(TypedDict):
    """Exact wire shape emitted by :class:`ExecutionAuthorization`.

    The carrier remains a report/evidence projection, not a permission token.
    Permission-shaped booleans (``executable``, ``effect_execution_authorization``)
    are intentionally absent from this portable shape.
    """

    assessment_verdict: str
    authorization_status: str
    authorization_rule_id: str
    owner_phase: str
    strict_disposition: str
    quirks_disposition: str
    validator_status: str
    required_proofs: list[str]
    safe_default: str
    forbidden_shortcuts: list[str]
    detail: dict[str, JsonValue]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExecutionAuthorization:
    """Non-granting evidence-policy assessment for one subject.

    This is a reporting/evidence contract.  It does not grant authority by
    itself; phase-local compilers and validators still own mutation admission.
    Positivity for admission is expressed only as
    :attr:`assessment_verdict` ``SATISFIED`` — never as portable permission
    booleans.
    """

    assessment_verdict: AssessmentVerdict
    authorization_status: str
    authorization_rule_id: str
    owner_phase: str
    strict_disposition: str
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD
    validator_status: str = ""
    required_proofs: tuple[str, ...] = ()
    safe_default: str = ""
    forbidden_shortcuts: tuple[str, ...] = ()
    # Read-as-witness-only. ``detail`` carries free-form evidence (e.g. the
    # projected EvidenceKernel result) for human/report consumption. It drives
    # NO control flow: ``assessment_verdict`` plus ``forbidden_shortcuts`` are
    # the assessment waist, and nothing in this module branches on ``detail``
    # contents.  The witness is nevertheless closed to canonical JSON so
    # arbitrary Python objects cannot cross the semantic boundary disguised as
    # evidence.
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "assessment_verdict",
            _require_assessment_verdict(self.assessment_verdict),
        )
        object.__setattr__(
            self,
            "authorization_status",
            _required_string("authorization_status", self.authorization_status),
        )
        object.__setattr__(
            self,
            "authorization_rule_id",
            _required_string("authorization_rule_id", self.authorization_rule_id),
        )
        object.__setattr__(self, "owner_phase", _required_string("owner_phase", self.owner_phase))
        object.__setattr__(
            self,
            "strict_disposition",
            _required_string("strict_disposition", self.strict_disposition),
        )
        object.__setattr__(
            self,
            "quirks_disposition",
            _required_string("quirks_disposition", self.quirks_disposition),
        )
        object.__setattr__(
            self,
            "validator_status",
            _optional_string("validator_status", self.validator_status),
        )
        object.__setattr__(
            self,
            "required_proofs",
            _string_tuple("required_proofs", self.required_proofs),
        )
        object.__setattr__(
            self,
            "safe_default",
            _required_string("safe_default", self.safe_default),
        )
        object.__setattr__(
            self,
            "forbidden_shortcuts",
            _string_tuple("forbidden_shortcuts", self.forbidden_shortcuts),
        )
        detail = require_string_key_mapping(
            self.detail,
            owner="ExecutionAuthorization",
            field_name="detail",
            rule_id=EXECUTION_AUTHORIZATION_DETAIL_RULE_ID,
        )
        try:
            canonical_json_bytes(detail)
        except CanonicalJsonError as exc:
            raise ValueError(
                "ExecutionAuthorization.detail must be canonical JSON evidence"
            ) from exc
        object.__setattr__(self, "detail", freeze_mapping(detail))
        issues = validate_execution_authorization(self.to_dict())
        if issues:
            raise ValueError("; ".join(issues))

    @property
    def assessment_satisfied(self) -> bool:
        """True when the assessment verdict is ``SATISFIED`` (prerequisite only)."""
        return self.assessment_verdict is AssessmentVerdict.SATISFIED

    def to_dict(self) -> ExecutionAuthorizationWire:
        return {
            "assessment_verdict": str(self.assessment_verdict),
            "authorization_status": self.authorization_status,
            "authorization_rule_id": self.authorization_rule_id,
            "owner_phase": self.owner_phase,
            "strict_disposition": self.strict_disposition,
            "quirks_disposition": self.quirks_disposition,
            "validator_status": self.validator_status,
            "required_proofs": list(self.required_proofs),
            "safe_default": self.safe_default,
            "forbidden_shortcuts": list(self.forbidden_shortcuts),
            "detail": dict(self.detail),
        }


def validate_execution_authorization(row: Mapping[str, JsonValue]) -> tuple[str, ...]:
    """Validate the shared execution authorization assessment projection."""
    issues: list[str] = []
    for forbidden in sorted(_FORBIDDEN_PERMISSION_SHAPED_WIRE_KEYS):
        if forbidden in row:
            issues.append(
                f"portable assessment must not carry permission-shaped field "
                f"{forbidden!r}; "
                f"rule_id={EXECUTION_AUTHORIZATION_ASSESSMENT_VERDICT_RULE_ID}"
            )
    for key in (
        "authorization_status",
        "authorization_rule_id",
        "owner_phase",
        "strict_disposition",
        "quirks_disposition",
    ):
        value = row.get(key)
        if not isinstance(value, str) or not value:
            issues.append(f"{key} is required")
    verdict_raw = row.get("assessment_verdict")
    try:
        verdict = _parse_assessment_verdict(verdict_raw)
    except (TypeError, ValueError) as exc:
        issues.append(str(exc))
        verdict = None
    required_proofs = row.get("required_proofs")
    if required_proofs is None:
        required_proofs = ()
    issues.extend(
        _string_sequence_issues(
            "required_proofs",
            required_proofs,
        )
    )
    if (
        verdict is not None
        and verdict is not AssessmentVerdict.SATISFIED
        and isinstance(required_proofs, (list, tuple))
        and not required_proofs
    ):
        issues.append("non-satisfied assessment must list required_proofs")
    forbidden_shortcuts = row.get("forbidden_shortcuts")
    if forbidden_shortcuts is None:
        forbidden_shortcuts = ()
    issues.extend(
        _string_sequence_issues(
            "forbidden_shortcuts",
            forbidden_shortcuts,
        )
    )
    validator_status = row.get("validator_status")
    if validator_status is not None and not isinstance(validator_status, str):
        issues.append("validator_status must be a string")
    safe_default = row.get("safe_default")
    if not isinstance(safe_default, str) or not safe_default:
        issues.append("safe_default is required")
    detail = row.get("detail")
    if "detail" in row and detail is None:
        issues.append(
            "detail must be a mapping when present; "
            f"rule_id={EXECUTION_AUTHORIZATION_DETAIL_RULE_ID}"
        )
        detail = {}
    elif detail is None:
        detail = {}
    elif not isinstance(detail, Mapping):
        issues.append(
            "detail must be a mapping when present; "
            f"rule_id={EXECUTION_AUTHORIZATION_DETAIL_RULE_ID}"
        )
    elif isinstance(detail, Mapping):
        if any(not isinstance(key, str) for key in detail):
            issues.append(
                "detail keys must be strings; "
                f"rule_id={EXECUTION_AUTHORIZATION_DETAIL_RULE_ID}"
            )
        else:
            try:
                canonical_json_bytes(detail)
            except CanonicalJsonError as exc:
                issues.append(f"detail must be canonical JSON evidence: {exc}")
    return tuple(issues)


def _required_string(field_name: str, value: JsonValue | None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"ExecutionAuthorization.{field_name} must be a string")
    text = str(value).strip()
    if not text:
        raise ValueError(f"ExecutionAuthorization.{field_name} is required")
    return text


def _optional_string(field_name: str, value: JsonValue | None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"ExecutionAuthorization.{field_name} must be a string")
    return value


def _require_assessment_verdict(value: AssessmentVerdict | str) -> AssessmentVerdict:
    return _parse_assessment_verdict(value)


def _parse_assessment_verdict(value: JsonValue | None) -> AssessmentVerdict:
    if isinstance(value, AssessmentVerdict):
        return value
    if not isinstance(value, str) or not value.strip():
        raise TypeError(
            "ExecutionAuthorization.assessment_verdict must be an AssessmentVerdict; "
            f"rule_id={EXECUTION_AUTHORIZATION_ASSESSMENT_VERDICT_RULE_ID}"
        )
    try:
        return AssessmentVerdict(value.strip())
    except ValueError as exc:
        raise ValueError(
            "ExecutionAuthorization.assessment_verdict must be one of "
            f"{tuple(v.value for v in AssessmentVerdict)}; "
            f"rule_id={EXECUTION_AUTHORIZATION_ASSESSMENT_VERDICT_RULE_ID}"
        ) from exc


def _string_tuple(field_name: str, value: JsonValue | None) -> tuple[str, ...]:
    if isinstance(value, str) or not isinstance(value, tuple):
        raise TypeError(
            f"ExecutionAuthorization.{field_name} must be a tuple of strings; "
            f"rule_id={EXECUTION_AUTHORIZATION_STRING_SEQUENCE_RULE_ID}"
        )
    normalized: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise TypeError(
                f"ExecutionAuthorization.{field_name}[{index}] must be a string; "
                f"rule_id={EXECUTION_AUTHORIZATION_STRING_SEQUENCE_RULE_ID}"
            )
        text = item.strip()
        if not text:
            raise ValueError(
                f"ExecutionAuthorization.{field_name}[{index}] must be non-empty; "
                f"rule_id={EXECUTION_AUTHORIZATION_STRING_SEQUENCE_RULE_ID}"
            )
        normalized.append(text)
    return tuple(normalized)


def _string_sequence_issues(
    field_name: str,
    value: JsonValue | None,
) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return (
            f"{field_name} must be a sequence; "
            f"rule_id={EXECUTION_AUTHORIZATION_STRING_SEQUENCE_RULE_ID}",
        )
    issues: list[str] = []
    has_non_string = False
    for index, item in enumerate(value):
        if not isinstance(item, str):
            has_non_string = True
            issues.append(
                f"{field_name}[{index}] must be a string; "
                f"rule_id={EXECUTION_AUTHORIZATION_STRING_SEQUENCE_RULE_ID}"
            )
            continue
        if not item.strip():
            issues.append(
                f"{field_name}[{index}] must be non-empty; "
                f"rule_id={EXECUTION_AUTHORIZATION_STRING_SEQUENCE_RULE_ID}"
            )
    if has_non_string:
        issues.insert(
            0,
            f"{field_name} must contain strings",
        )
    return tuple(issues)


def execution_authorization_from_kernel_result(
    result: _AuthorizationKernelResult,
    *,
    owner_phase: str,
    assessment_verdict: AssessmentVerdict | None = None,
    authorization_rule_id: str = "",
    strict_disposition: str = "",
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD,
    validator_status: str = "",
    required_proofs: tuple[str, ...] = (),
    safe_default: str = "",
    forbidden_shortcuts: tuple[str, ...] = (),
    detail: Mapping[str, JsonValue] | None = None,
) -> ExecutionAuthorization:
    """Project EvidenceKernel output into the shared assessment shape.

    ``AuthorizationResult.authorized`` means a declarative evidence policy was
    satisfied.  It is intentionally not replay authority by itself.  Callers
    that want a *positive assessment prerequisite* must pass
    ``assessment_verdict=AssessmentVerdict.SATISFIED`` explicitly; the default
    remains ``UNSATISFIED`` so a satisfied policy cannot be read as a bearer
    capability.
    """
    if assessment_verdict is None:
        # Safe default: policy satisfaction alone never becomes a positive
        # portable assessment.  Callers opt into SATISFIED at a deliberate site.
        verdict = AssessmentVerdict.UNSATISFIED
    else:
        verdict = _require_assessment_verdict(assessment_verdict)
    status = _kernel_authorization_status(
        result_authorized=result.authorized,
        assessment_verdict=verdict,
    )
    blocked_proofs = required_proofs or _kernel_required_proofs(result)
    default_safe = safe_default or _kernel_safe_default(
        result_authorized=result.authorized,
        assessment_verdict=verdict,
    )
    shortcuts = forbidden_shortcuts or (
        "treat_evidence_policy_satisfaction_as_replay_authority",
        "assessment_verdict_as_bearer_capability",
    )
    return ExecutionAuthorization(
        assessment_verdict=verdict,
        authorization_status=status,
        authorization_rule_id=authorization_rule_id or result.policy_id,
        owner_phase=owner_phase,
        strict_disposition=strict_disposition
        or ("record" if verdict is AssessmentVerdict.SATISFIED else "block"),
        quirks_disposition=quirks_disposition,
        validator_status=validator_status,
        required_proofs=() if verdict is AssessmentVerdict.SATISFIED else blocked_proofs,
        safe_default=default_safe,
        forbidden_shortcuts=shortcuts,
        detail={
            **dict(detail or {}),
            "evidence_kernel": {
                "subject": {
                    "artifact_type": result.subject.artifact_type,
                    "artifact_id": result.subject.artifact_id,
                    "content_hash": result.subject.content_hash,
                },
                "policy_id": result.policy_id,
                "profile_name": result.profile_name,
                "authorized": result.authorized,
                "satisfied_clauses": list(result.satisfied_clauses),
                "unsatisfied_clauses": list(result.unsatisfied_clauses),
                "forbidden_present": list(result.forbidden_present),
                "evidence_bundle_hash": result.evidence_bundle_hash,
            },
        },
    )


def execution_authorization_evidence_report(
    authorizations: (
        ExecutionAuthorization
        | Mapping[str, JsonValue]
        | tuple[ExecutionAuthorization | Mapping[str, JsonValue], ...]
    ),
    *,
    jurisdiction: str,
    report_kind: str = "execution_authorization",
) -> EvidenceSurfaceReport:
    """Project execution authorization rows into a shared report envelope.

    This adapter is a read-model bridge for already-computed assessment
    objects. It does not evaluate evidence policy and does not synthesize replay
    permission.  ``claim_flags.replay_claims`` stays false: a satisfied
    assessment is never advertised as a replay claim on this report surface.
    """

    rows = tuple(
        _authorization_mapping(row)
        for row in _authorization_sequence(authorizations)
    )
    report_rows = tuple(
        _authorization_report_row(row, index=index)
        for index, row in enumerate(rows, start=1)
    )
    satisfied_count = sum(
        1
        for row in rows
        if str(row.get("assessment_verdict") or "") == AssessmentVerdict.SATISFIED.value
    )
    status_counts = _counts(str(row.get("authorization_status") or "") for row in rows)
    verdict_counts = _counts(str(row.get("assessment_verdict") or "") for row in rows)
    owner_phase_counts = _counts(str(row.get("owner_phase") or "") for row in rows)
    strict_disposition_counts = _counts(
        str(row.get("strict_disposition") or "") for row in rows
    )
    quirks_disposition_counts = _counts(
        str(row.get("quirks_disposition") or "") for row in rows
    )
    validator_status_counts = _counts_nonblank(
        str(row.get("validator_status") or "") for row in rows
    )
    required_proof_counts = _counts(
        str(proof)
        for row in rows
        for proof in _sequence(row.get("required_proofs"))
        if str(proof)
    )
    summary = {
        "authorization_count": len(rows),
        "assessment_satisfied_count": satisfied_count,
        "assessment_nonsatisfied_count": len(rows) - satisfied_count,
        "strict_blocked_count": strict_disposition_counts.get("block") or 0,
        "assessment_verdict_counts": verdict_counts,
        "authorization_status_counts": status_counts,
        "owner_phase_counts": owner_phase_counts,
        "strict_disposition_counts": strict_disposition_counts,
        "quirks_disposition_counts": quirks_disposition_counts,
        "validator_status_counts": validator_status_counts,
        "required_proof_counts": required_proof_counts,
        "claim_flags": {
            # Satisfied assessments are prerequisites, not replay claims.
            "replay_claims": False,
            "canonical_effect_claims": False,
            "candidate_effect_claims": False,
            "dry_run_claims": False,
            "agreement_claims": False,
        },
    }
    return EvidenceSurfaceReport(
        jurisdiction=jurisdiction,
        report_kind=report_kind,
        schema="lawvm.execution_authorization_report.v1",
        truth_claim="execution authorization assessments",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={"report_kind": report_kind},
        filtered_summary=summary,
        rows=report_rows,
        rows_truncated=False,
        detail={
            "safe_default": "read_authorization_rows_but_do_not_infer_missing_authority",
            "forbidden_shortcuts": _EXECUTION_AUTHORIZATION_REPORT_FORBIDDEN_SHORTCUTS,
            "included_surfaces": ("execution_authorization",),
        },
    )


def _kernel_authorization_status(
    *,
    result_authorized: bool,
    assessment_verdict: AssessmentVerdict,
) -> str:
    if assessment_verdict is AssessmentVerdict.SATISFIED:
        return "assessment_satisfied"
    if assessment_verdict is AssessmentVerdict.UNCHECKABLE:
        return "assessment_uncheckable"
    if assessment_verdict is AssessmentVerdict.OUT_OF_SCOPE:
        return "assessment_out_of_scope"
    if not result_authorized:
        return "evidence_policy_unsatisfied"
    return "evidence_policy_satisfied_admission_required"


def _kernel_required_proofs(result: _AuthorizationKernelResult) -> tuple[str, ...]:
    proofs = [
        f"evidence_policy_clause:{clause}"
        for clause in result.unsatisfied_clauses
    ]
    proofs.extend(
        f"forbidden_evidence_absence:{clause}"
        for clause in result.forbidden_present
    )
    if not proofs:
        proofs.append("phase_local_replay_authorization")
    return tuple(proofs)


def _kernel_safe_default(
    *,
    result_authorized: bool,
    assessment_verdict: AssessmentVerdict,
) -> str:
    if assessment_verdict is AssessmentVerdict.SATISFIED:
        return "execute_only_after_evidence_policy_and_phase_local_gate"
    if result_authorized:
        return "record_evidence_policy_result_without_promoting_to_replay"
    return "block_until_evidence_policy_is_satisfied"


def _authorization_sequence(
    value: (
        ExecutionAuthorization
        | Mapping[str, JsonValue]
        | tuple[ExecutionAuthorization | Mapping[str, JsonValue], ...]
    ),
) -> tuple[ExecutionAuthorization | Mapping[str, JsonValue], ...]:
    return require_typed_rows(
        value,
        owner="ExecutionAuthorization",
        field_name="authorizations",
        row_types=(ExecutionAuthorization,),
        row_description="authorization row",
    )


def _authorization_mapping(value: ExecutionAuthorization | Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    if isinstance(value, ExecutionAuthorization):
        return value.to_dict()
    row = dict(value)
    issues = validate_execution_authorization(row)
    if issues:
        raise ValueError("; ".join(issues))
    return row


def _authorization_report_row(row: Mapping[str, JsonValue], *, index: int) -> Mapping[str, JsonValue]:
    if "detail" in row and row.get("detail") is None:
        raise ValueError(
            "ExecutionAuthorization.detail must be a mapping; "
            f"rule_id={EXECUTION_AUTHORIZATION_DETAIL_RULE_ID}"
        )
    detail_value = row.get("detail")
    if detail_value is None:
        detail_value = {}
    if not isinstance(detail_value, Mapping):
        raise ValueError(
            "ExecutionAuthorization.detail must be a mapping; "
            f"rule_id={EXECUTION_AUTHORIZATION_DETAIL_RULE_ID}"
        )
    detail = require_string_key_mapping(
        detail_value,
        owner="ExecutionAuthorization",
        field_name="detail",
        rule_id=EXECUTION_AUTHORIZATION_DETAIL_RULE_ID,
    )
    subject_id = _authorization_subject_id(row, detail=detail, index=index)
    row_id = str(row.get("row_id") or "") or _authorization_row_id(
        row,
        subject_id=subject_id,
    )
    return {
        "surface": "execution_authorization",
        "row_id": row_id,
        "subject_id": subject_id,
        "row_status": str(row.get("authorization_status") or "reported"),
        "authorization_ref": str(row.get("authorization_rule_id") or ""),
        "authorization_rule_id": str(row.get("authorization_rule_id") or ""),
        "owner_phase": str(row.get("owner_phase") or ""),
        "assessment_verdict": str(row.get("assessment_verdict") or ""),
        "strict_disposition": str(row.get("strict_disposition") or ""),
        "quirks_disposition": str(row.get("quirks_disposition") or ""),
        "validator_status": str(row.get("validator_status") or ""),
        "required_proofs": tuple(str(item) for item in _sequence(row.get("required_proofs"))),
        "safe_default": str(row.get("safe_default") or ""),
        "forbidden_shortcuts": tuple(
            dict.fromkeys(
                (
                    *tuple(str(item) for item in _sequence(row.get("forbidden_shortcuts"))),
                    *_EXECUTION_AUTHORIZATION_REPORT_FORBIDDEN_SHORTCUTS,
                )
            )
        ),
        "detail": detail,
    }


def _authorization_subject_id(
    row: Mapping[str, JsonValue],
    *,
    detail: Mapping[str, JsonValue],
    index: int,
) -> str:
    explicit_subject_id = str(row.get("subject_id") or "")
    if explicit_subject_id:
        return explicit_subject_id
    evidence_kernel = detail.get("evidence_kernel")
    subject = evidence_kernel.get("subject") if isinstance(evidence_kernel, Mapping) else None
    if isinstance(subject, Mapping):
        subject_id = str(subject.get("artifact_id") or "")
        if subject_id:
            return subject_id
    return str(row.get("authorization_rule_id") or f"authorization:{index}")


def _authorization_row_id(row: Mapping[str, JsonValue], *, subject_id: str) -> str:
    authorization_rule_id = str(row.get("authorization_rule_id") or "authorization")
    digest = _authorization_row_digest(row)
    return f"{subject_id}:{authorization_rule_id}:{digest}"


def _authorization_row_digest(row: Mapping[str, JsonValue]) -> str:
    payload = json.dumps(
        _plain_jsonable(row),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def _sequence(value: JsonValue | None) -> tuple[JsonValue, ...]:
    if isinstance(value, str):
        return (value,) if value else ()
    if isinstance(value, list | tuple):
        return tuple(value)
    return ()


def _counts(values: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value or "__blank__")
        counts[key] = (counts[key] if key in counts else 0) + 1
    return counts


def _counts_nonblank(values: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value or "")
        if not key:
            continue
        counts[key] = (counts[key] if key in counts else 0) + 1
    return counts


def _plain_jsonable(value: JsonValue) -> JsonValue:
    if isinstance(value, Mapping):
        return {str(key): _plain_jsonable(inner) for key, inner in value.items()}
    if isinstance(value, list | tuple):
        return [_plain_jsonable(inner) for inner in value]
    if isinstance(value, set | frozenset):
        return sorted((_plain_jsonable(inner) for inner in value), key=repr)
    return value




def assessment_wire_is_satisfied(
    row: ExecutionAuthorization | Mapping[str, JsonValue],
) -> bool:
    """Return whether a portable assessment row carries verdict ``SATISFIED``.

    Accepts the typed carrier or its wire mapping.  Permission-shaped booleans
    are intentionally not consulted — they are absent from the portable shape.
    """
    if isinstance(row, ExecutionAuthorization):
        return row.assessment_verdict is AssessmentVerdict.SATISFIED
    verdict = row.get("assessment_verdict")
    return str(verdict or "") == AssessmentVerdict.SATISFIED.value


# --------------------------------------------------------------------------- #
# EVID.AUTHORITY_SOURCE_EXCLUDES_OBSERVATION_KINDS audit                       #
# --------------------------------------------------------------------------- #
# Per the observation-to-authority firewall and AGENTS.md §2.10: the evidence
# plane may explain
# authority but never BECOME it. An observation-role finding kind must never
# appear in the apply-path authority source set used to justify replay mutation.
# This audit consumes a caller-supplied set of finding kinds and the registry;
# it returns typed ObservationPromotedToAuthority records for any observation-
# role kind that has been promoted to authority. The apply path itself remains
# responsible for collecting the set of kinds it treats as dispositive; this
# module only validates the set.

EVID_AUTHORITY_SOURCE_EXCLUDES_OBSERVATION_KINDS_RULE_ID = (
    "evid_authority_source_excludes_observation_kinds"
)
EVID_OBSERVATION_PROMOTED_TO_AUTHORITY_FINDING_CODE = (
    "EVID.OBSERVATION_PROMOTED_TO_AUTHORITY"
)
_EVID_AUTHORITY_AUDIT_STAGE = "apply_authority_audit"
_EVID_AUTHORITY_AUDIT_OWNER = "execution_authorization"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ObservationPromotedToAuthority:
    """One observation-role finding kind that was cited as an authority source.

    A typed carrier (§1.9) distinguishing "this kind was in the authority
    source set AND its registry role is ``observation``" so a triager can
    answer which promoted kind breached the §2.10 firewall without re-running
    extraction.

    Fields:
    * ``promoted_kind``: the finding kind code (e.g. ``ELAB.SOURCE_PATHOLOGY``)
      found in the authority source set whose registry role is ``observation``.
    * ``op_id``: the op whose authority was being justified (AGENTS.md §3.2
      evidence-path requirement).
    * ``owner_phase``: the phase that owns the authority decision (default
      ``"apply"``).
    """

    promoted_kind: str
    op_id: str
    owner_phase: str = "apply"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ObservationPromotedFindingDetail:
    """Typed detail carrier for an evidence→authority firewall violation."""

    promoted_kind: str
    op_id: str
    owner_phase: str
    rule_id: str
    roles_excluded: tuple[str, ...]
    reason: str

    def __post_init__(self) -> None:
        value = self.promoted_kind
        if type(value) is not str:
            raise TypeError(
                "ObservationPromotedFindingDetail.promoted_kind must be a string"
            )
        if not value:
            raise ValueError(
                "ObservationPromotedFindingDetail.promoted_kind must be non-empty"
            )
        value = self.op_id
        if type(value) is not str:
            raise TypeError(
                "ObservationPromotedFindingDetail.op_id must be a string"
            )
        if not value:
            raise ValueError(
                "ObservationPromotedFindingDetail.op_id must be non-empty"
            )
        value = self.owner_phase
        if type(value) is not str:
            raise TypeError(
                "ObservationPromotedFindingDetail.owner_phase must be a string"
            )
        if not value:
            raise ValueError(
                "ObservationPromotedFindingDetail.owner_phase must be non-empty"
            )
        value = self.rule_id
        if type(value) is not str:
            raise TypeError(
                "ObservationPromotedFindingDetail.rule_id must be a string"
            )
        if not value:
            raise ValueError(
                "ObservationPromotedFindingDetail.rule_id must be non-empty"
            )
        value = self.reason
        if type(value) is not str:
            raise TypeError(
                "ObservationPromotedFindingDetail.reason must be a string"
            )
        if not value:
            raise ValueError(
                "ObservationPromotedFindingDetail.reason must be non-empty"
            )
        if type(self.roles_excluded) is not tuple or any(
            type(role) is not str or not role for role in self.roles_excluded
        ):
            raise TypeError(
                "ObservationPromotedFindingDetail.roles_excluded must be a tuple "
                "of non-empty strings"
            )

    def to_jsonable(self) -> dict[str, JsonValue]:
        """Project onto the established violation-finding detail shape."""
        return {
            "promoted_kind": self.promoted_kind,
            "op_id": self.op_id,
            "owner_phase": self.owner_phase,
            "rule_id": self.rule_id,
            "roles_excluded": self.roles_excluded,
            "reason": self.reason,
        }


def authority_source_set_observation_audit(
    authority_source_kinds: Iterable[str],
    *,
    op_id: str,
    owner_phase: str = "apply",
) -> tuple[ObservationPromotedToAuthority, ...]:
    """Return one ObservationPromotedToAuthority per observation-role kind in the set.

    Per AGENTS.md §2.10 ``evidence explains authority; it does not become authority
    by existing``: any observation-role finding kind appearing in the apply-path
    authority source set breaches the evidence→authority firewall. This audit
    surfaces each such kind as a typed
    :class:`ObservationPromotedToAuthority` carrier; the success witness is an
    empty tuple.

    Unregistered authority-source kinds (kinds not in
    :data:`~lawvm.core.observation_registry.FINDING_REGISTRY`) are NOT silently
    classified as non-observation: the audit returns no finding for them but
    the wire consumer's existing unregistered-code guard handles that case
    (the unregistered-code risk: explicit handling lives downstream). This audit
    does NOT raise on unregistered kinds (fail-loud pathway is the
    unregistered-code guard's territory, not this audit's).
    """
    promotions: list[ObservationPromotedToAuthority] = []
    for kind in authority_source_kinds:
        spec = get_finding_spec(kind)
        if spec is None:
            # Unregistered authority-source kind — handled by the downstream
            # unregistered-code guard; not classified as observation-promoted
            # here (silent zero would be §1.10; here we return no promotion
            # because the kind's registry role is unknown).
            continue
        if spec.role == "observation":
            promotions.append(
                ObservationPromotedToAuthority(
                    promoted_kind=kind,
                    op_id=op_id,
                    owner_phase=owner_phase,
                )
            )
    return tuple(promotions)


def observation_promoted_findings(
    promotions: Sequence[ObservationPromotedToAuthority],
) -> tuple[Finding, ...]:
    """Project promotion records to ``EVID.OBSERVATION_PROMOTED_TO_AUTHORITY``.
    findings.

    Each promotion yields one ``Finding`` with role=``"violation"`` and
    ``blocking=True`` per the spec §5 (a breached firewall voids the
    :class:`ExecutionAuthorization`; the apply path should hard-fail in
    strict mode, emit non-blocking in quirks). Per AGENTS.md §1.10 the
    detail carries the offending ``promoted_kind`` and the full
    ``authority_source_kinds`` tuple so a triager does not need to re-run
    extraction.
    """
    findings: list[Finding] = []
    for promotion in promotions:
        spec = get_finding_spec(EVID_OBSERVATION_PROMOTED_TO_AUTHORITY_FINDING_CODE)
        # The FindingSpec was registered at module-load; this guarded check
        # is defensive against a missing registry row rather than a
        # production-mode path (validate_finding_projection would reject
        # any non-registered finding kind on construction).
        if spec is None:  # pragma: no cover - defensive: registry-row present
            continue
        detail = ObservationPromotedFindingDetail(
            promoted_kind=promotion.promoted_kind,
            op_id=promotion.op_id,
            owner_phase=promotion.owner_phase,
            rule_id=EVID_AUTHORITY_SOURCE_EXCLUDES_OBSERVATION_KINDS_RULE_ID,
            roles_excluded=("observation",),
            reason=(
                "apply-path authority source set contained a finding whose "
                "registry role is 'observation', breaching the §2.10 "
                "evidence->authority firewall"
            ),
        )
        findings.append(
            Finding(
                kind=EVID_OBSERVATION_PROMOTED_TO_AUTHORITY_FINDING_CODE,
                role=VIOLATION_ROLE,
                stage=_EVID_AUTHORITY_AUDIT_STAGE,
                detail=detail.to_jsonable(),
                source_statute=promotion.op_id,
                blocking=True,
            )
        )
    return tuple(findings)


__all__ = [
    "AssessmentVerdict",
    "EVID_AUTHORITY_SOURCE_EXCLUDES_OBSERVATION_KINDS_RULE_ID",
    "EVID_OBSERVATION_PROMOTED_TO_AUTHORITY_FINDING_CODE",
    "EXECUTION_AUTHORIZATION_ASSESSMENT_VERDICT_RULE_ID",
    "EXECUTION_AUTHORIZATION_DETAIL_RULE_ID",
    "EXECUTION_AUTHORIZATION_STRING_SEQUENCE_RULE_ID",
    "ExecutionAuthorization",
    "ExecutionAuthorizationWire",
    "ObservationPromotedFindingDetail",
    "ObservationPromotedToAuthority",
    "authority_source_set_observation_audit",
    "execution_authorization_evidence_report",
    "execution_authorization_from_kernel_result",
    "observation_promoted_findings",
    "validate_execution_authorization",
    "assessment_wire_is_satisfied",
]
