"""Typed, non-authorizing evaluation of declared public claims.

This module is the first production seam for the public-claim algebra.  The
declaration plane remains :mod:`lawvm.core.claim_surface_manifest`: a
``ClaimSpec`` says what LawVM declares and this package only records what a
named evaluator established for one exact context and policy.

The package deliberately does *not* consume checker top-line values, manual
confidence, signatures, totality assertions, authority/finality state, or
replay objects.  Those are separate proof owners.  A result is evidence and
projection only; ``authorizes_mutation`` is hard-coded ``False``.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.core.claim_surface_manifest import (
    ClaimSpec,
    ClaimSurfaceManifest,
    v0_claim_surface_manifest,
)
from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash, seq_root

from lawvm.core.authority_verifier import IndependentVerificationReport
from lawvm.core.cnf_checker import CNFIndependentCheckResult
from lawvm.core.cnf_replay_dossier import CNFReplayDossierQualification

_SCHEMA_CONTEXT = "lawvm.public_claim_context.internal.v0"
_SCHEMA_EVALUATOR_BINDING = "lawvm.public_claim_evaluator_binding.internal.v0"
_SCHEMA_POLICY = "lawvm.public_claim_policy.internal.v0"
_SCHEMA_RULE = "lawvm.public_claim_rule.internal.v0"
_SCHEMA_ATOMIC_RESULT = "lawvm.public_claim_atomic_result.internal.v0"
_SCHEMA_EVALUATION = "lawvm.public_claim_evaluation.internal.v0"
_SCHEMA_REJECTION = "lawvm.public_claim_evaluation_rejection.internal.v0"
_SCHEMA_REPORT = "lawvm.public_claim_evaluation_report.internal.v0"

_DOMAIN_CONTEXT = "public_claim_context"
_DOMAIN_EVALUATOR_BINDING = "public_claim_evaluator_binding"
_DOMAIN_POLICY = "public_claim_policy"
_DOMAIN_RULE = "public_claim_rule"
_DOMAIN_ATOMIC_RESULT = "public_claim_atomic_result"
_DOMAIN_EVALUATION = "public_claim_evaluation"
_DOMAIN_REJECTION = "public_claim_evaluation_rejection"
_DOMAIN_REPORT = "public_claim_evaluation_report"
_DOMAIN_STATUS = "public_claim_evaluation_status"


class PublicClaimEvaluationError(ValueError):
    """A typed public-claim evaluation contract violation."""


class ContextKind(StrEnum):
    """Closed context families; the context kind is part of its identity."""

    ARTIFACT = "artifact"
    SOURCE_BUNDLE = "source_bundle"
    WORK_TEXT_STATE = "work_text_state"
    CORPUS_ACCOUNT = "corpus_account"
    TRANSITION_PROPOSAL = "transition_proposal"
    NAMESPACE_TRANSITION = "namespace_transition"


# A compatibility spelling used by the candidate algebra and by early callers.
ClaimContextKind = ContextKind


class AtomicClaimKind(StrEnum):
    """Atomic proposition vocabulary.

    Only the first three facts and declaration-manifest binding have a
    production owner in this tranche.  The remaining names are intentionally
    retained as typed ``NOT_COMPUTED``/``UNSUPPORTED`` lanes; naming an atom is
    not evidence that its proof owner exists.
    """

    ARTIFACT_INTEGRITY = "artifact_integrity"
    SOURCE_BYTES_AVAILABLE = "source_bytes_available"
    SOURCE_IDENTITY_BOUND = "source_identity_bound"
    CLAIM_SURFACE_MANIFEST_ROOT_BOUND = "claim_surface_manifest_root_bound"
    SOURCE_AUTHENTICITY_ACCEPTED = "source_authenticity_accepted"
    SOURCE_TO_SURFACE_VERIFIED = "source_to_surface_verified"
    SOURCE_TO_OPERATION_VERIFIED = "source_to_operation_verified"
    TRANSITION_ACCOUNT_VALIDATED = "transition_account_validated"
    INDEPENDENT_RECONSTRUCTION_VERIFIED = "independent_reconstruction_verified"
    TRANSITION_FOLD_VERIFIED = "transition_fold_verified"
    SELECTION_UNIVERSE_VERIFIED = "selection_universe_verified"
    SELECTION_RESULT_VERIFIED = "selection_result_verified"
    RESIDUAL_POLICY_VERIFIED = "residual_policy_verified"
    WITHIN_WORK_TOTALITY_VERIFIED = "within_work_totality_verified"
    DECLARED_CORPUS_TOTALITY_VERIFIED = "declared_corpus_totality_verified"
    PROJECTION_DERIVATION_VERIFIED = "projection_derivation_verified"
    ATTESTATION_CRYPTOGRAPHY_VERIFIED = "attestation_cryptography_verified"
    ATTESTATION_TRUST_POLICY_ACCEPTED = "attestation_trust_policy_accepted"
    EXECUTION_ADMISSION_VERIFIED = "execution_admission_verified"
    EXPECTED_ACTUAL_RECONCILIATION_VERIFIED = "expected_actual_reconciliation_verified"
    ATOMIC_HISTORY_COMMIT_VERIFIED = "atomic_history_commit_verified"
    CURRENT_STATUS_FRESH = "current_status_fresh"
    CURRENT_POLICY_ELIGIBLE = "current_policy_eligible"


class EvaluationVerdict(StrEnum):
    """Evaluator/composite verdict, independent of lifecycle status."""

    ESTABLISHED = "established"
    QUALIFIED = "qualified"
    REFUTED = "refuted"
    BLOCKED = "blocked"
    CONTRADICTED = "contradicted"
    UNCHECKABLE = "uncheckable"
    UNSUPPORTED = "unsupported"
    INVALID = "invalid"
    NOT_COMPUTED = "not_computed"


# Candidate/reference-compatible spellings.  They are aliases, not separate
# semantic vocabularies, so no caller can make an atom and composite disagree
# merely by choosing a different enum name.
AtomicVerdict = EvaluationVerdict
ClaimVerdict = EvaluationVerdict
PublicClaimVerdict = EvaluationVerdict


class PublicClaimLifecycleStatus(StrEnum):
    """Status of the result's current public projection, not evaluator truth."""

    ACTIVE = "active"
    WITHDRAWN = "withdrawn"
    TAINTED = "tainted"
    SUPERSEDED = "superseded"


ResultLifecycle = PublicClaimLifecycleStatus
LifecycleStatus = PublicClaimLifecycleStatus


class SourceAvailabilityStatus(StrEnum):
    """Availability facts understood by the low-risk source adapter."""

    AVAILABLE = "available"
    DIGEST_ONLY = "digest_only"
    MISSING = "missing"
    UNKNOWN = "unknown"


class ClaimIssueCode(StrEnum):
    CONTEXT_MISSING = "context_missing"
    CONTEXT_KIND_MISMATCH = "context_kind_mismatch"
    CONTEXT_BINDING_MISSING = "context_binding_missing"
    CONTEXT_ID_MISMATCH = "context_id_mismatch"
    MANIFEST_ROOT_MISMATCH = "manifest_root_mismatch"
    POLICY_MANIFEST_ROOT_MISMATCH = "policy_manifest_root_mismatch"
    EVALUATOR_UNSUPPORTED = "evaluator_unsupported"
    TRUSTED_RESULT_MISSING = "trusted_result_missing"
    UNTRUSTED_RESULT_IGNORED = "untrusted_result_ignored"
    RESULT_ROOT_MISMATCH = "result_root_mismatch"
    DUPLICATE_CURRENT_RESULT = "duplicate_current_result"
    CONFLICTING_CURRENT_RESULTS = "conflicting_current_results"
    REQUIRED_ATOM_REFUTED = "required_atom_refuted"
    REQUIRED_ATOM_BLOCKED = "required_atom_blocked"
    REQUIRED_ATOM_UNCHECKABLE = "required_atom_uncheckable"
    REQUIRED_ATOM_UNSUPPORTED = "required_atom_unsupported"
    REQUIRED_ATOM_INVALID = "required_atom_invalid"
    REQUIRED_ATOM_NOT_COMPUTED = "required_atom_not_computed"
    QUALIFIER_MISSING = "qualifier_missing"
    REASON_MISSING = "reason_missing"
    RESULT_CONTEXT_MISMATCH = "result_context_mismatch"
    RESULT_POLICY_MISMATCH = "result_policy_mismatch"
    REPORT_ROOT_MISMATCH = "report_root_mismatch"
    REPORT_MANIFEST_MISMATCH = "report_manifest_mismatch"
    REPORT_CONTEXT_MISMATCH = "report_context_mismatch"
    REPORT_POLICY_MISMATCH = "report_policy_mismatch"
    REPORT_CLAIM_ACCOUNTING_MISMATCH = "report_claim_accounting_mismatch"
    UNKNOWN_CLAIM = "unknown_claim"


# PC2 deliberately has a small owner set.  A policy may name a future
# evaluator contract for another atom, but the foundation must not turn that
# name into authority before the independent production proof owner exists.
FOUNDATION_SUPPORTED_ATOMS: Final[frozenset[AtomicClaimKind]] = frozenset(
    {
        AtomicClaimKind.ARTIFACT_INTEGRITY,
        AtomicClaimKind.SOURCE_BYTES_AVAILABLE,
        AtomicClaimKind.CLAIM_SURFACE_MANIFEST_ROOT_BOUND,
        AtomicClaimKind.PROJECTION_DERIVATION_VERIFIED,
        # AF0--AF2 has a typed model-only verifier result.  This atom is
        # supported only by the explicit blocker adapter below: no AF2 report
        # can establish the proposition until the canonical account,
        # independent-observation, and active-admission owners are ratified.
        AtomicClaimKind.INDEPENDENT_RECONSTRUCTION_VERIFIED,
    }
)


def _require_text(value: JsonValue, field_name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise PublicClaimEvaluationError(f"{field_name} must be an exact str")
    normalized = nfc(value)
    if value != normalized or value != value.strip():
        raise PublicClaimEvaluationError(
            f"{field_name} must be stripped NFC text; normalize at construction"
        )
    if not allow_empty and not value:
        raise PublicClaimEvaluationError(f"{field_name} must be non-empty")
    return value


def _require_token(value: JsonValue, field_name: str, *, allow_empty: bool = False) -> str:
    text = _require_text(value, field_name, allow_empty=allow_empty)
    if any(character.isspace() for character in text):
        raise PublicClaimEvaluationError(f"{field_name} must not contain whitespace")
    return text


def _require_hash(value: JsonValue, field_name: str) -> str:
    text = _require_token(value, field_name)
    if len(text) != 71 or not text.startswith("sha256:"):
        raise PublicClaimEvaluationError(f"{field_name} must be a sha256: content hash")
    try:
        int(text[7:], 16)
    except ValueError as exc:
        raise PublicClaimEvaluationError(f"{field_name} has non-hex digest text") from exc
    return text


def _tuple_text(values: JsonValue, field_name: str, *, token: bool = False) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise PublicClaimEvaluationError(f"{field_name} must be exactly tuple")
    helper = _require_token if token else _require_text
    normalized = tuple(sorted({helper(value, field_name) for value in values}))
    return normalized


def _tuple_hashes(values: JsonValue, field_name: str) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise PublicClaimEvaluationError(f"{field_name} must be exactly tuple")
    return tuple(sorted({_require_hash(value, field_name) for value in values}))


@dataclass(frozen=True, slots=True, match_args=False)
class ContextBinding:
    """One exact context field; unknown fields cannot smuggle scope."""

    key: str
    value: str

    _ALLOWED_KEYS: ClassVar[Final[frozenset[str]]] = frozenset(
        {
            "subject_root",
            "jurisdiction",
            "work_id",
            "branch_id",
            "scope_root",
            "effect_interval_root",
            "account_head",
            "source_bundle_root",
            "transition_account_root",
            "transition_trace_root",
            "selection_index_root",
            "projection_root",
            "residual_policy_root",
            "work_universe_root",
            "corpus_universe_root",
            "pack_manifest_hash",
            "certificate_root",
            "attestation_root",
            "namespace_id",
            "namespace_head",
            "status_head",
            "commit_id",
            "policy_root",
            "profile_root",
            "checker_contract_root",
            "claim_surface_manifest_root",
            "public_schema_registry_root",
            "public_schema_descriptor_root",
            "evaluated_at",
        }
    )

    def __post_init__(self) -> None:
        key = _require_token(self.key, "ContextBinding.key")
        if key not in self._ALLOWED_KEYS:
            raise PublicClaimEvaluationError(
                f"unknown context binding key {key!r}; expected one of "
                f"{sorted(self._ALLOWED_KEYS)!r}"
            )
        value = _require_text(self.value, f"ContextBinding[{key}].value")
        if key.endswith("_root") or key.endswith("_hash"):
            _require_hash(value, f"ContextBinding[{key}].value")
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "value", value)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"key": self.key, "value": self.value}


@dataclass(frozen=True, slots=True, match_args=False)
class ClaimContext:
    """Content-addressed exact subject/scope/source context."""

    kind: ContextKind
    bindings: tuple[ContextBinding, ...]
    context_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.kind, ContextKind):
            raise PublicClaimEvaluationError("ClaimContext.kind must be ContextKind")
        if type(self.bindings) is not tuple:
            raise PublicClaimEvaluationError("ClaimContext.bindings must be exactly tuple")
        if not self.bindings:
            raise PublicClaimEvaluationError("ClaimContext.bindings must be non-empty")
        bindings = tuple(sorted(self.bindings, key=lambda item: item.key))
        keys = tuple(item.key for item in bindings)
        if len(keys) != len(set(keys)):
            raise PublicClaimEvaluationError("ClaimContext.bindings must not repeat a key")
        object.__setattr__(self, "bindings", bindings)
        object.__setattr__(self, "context_id", leaf_hash(_DOMAIN_CONTEXT, self._body()))

    def with_fields(self, **changes: object) -> "ClaimContext":
        """Named successor: patch init fields; recomputes context_id."""
        allowed = {
            "kind",
            "bindings",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "ClaimContext.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_CONTEXT,
            "kind": self.kind.value,
            "bindings": [binding.to_canonical_dict() for binding in self.bindings],
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "context_id": self.context_id}

    def has(self, key: str) -> bool:
        return any(binding.key == key for binding in self.bindings)

    def get(self, key: str) -> str | None:
        for binding in self.bindings:
            if binding.key == key:
                return binding.value
        return None

    def recompute_context_id(self) -> str:
        """Rebuild the context commitment from the current typed body."""

        return leaf_hash(_DOMAIN_CONTEXT, self._body())

    def context_id_matches_body(self) -> bool:
        """Detect stale commitments and post-construction shape mutations."""

        try:
            if type(self.kind) is not ContextKind or type(self.bindings) is not tuple:
                return False
            if any(type(binding) is not ContextBinding for binding in self.bindings):
                return False
            bindings = tuple(sorted(self.bindings, key=lambda item: item.key))
            keys = tuple(binding.key for binding in bindings)
            if len(keys) != len(set(keys)) or bindings != self.bindings:
                return False
            return (
                type(self.context_id) is str
                and self.context_id == self.recompute_context_id()
            )
        except (AttributeError, TypeError, ValueError, PublicClaimEvaluationError):
            return False


PublicClaimContext = ClaimContext


@dataclass(frozen=True, slots=True, match_args=False)
class EvaluatorPolicyBinding:
    """One policy-approved evaluator contract for one atomic proposition."""

    atom: AtomicClaimKind
    evaluator_id: str
    evaluator_contract_root: str

    def __post_init__(self) -> None:
        if not isinstance(self.atom, AtomicClaimKind):
            raise PublicClaimEvaluationError("EvaluatorPolicyBinding.atom must be AtomicClaimKind")
        _require_token(self.evaluator_id, "EvaluatorPolicyBinding.evaluator_id")
        _require_hash(
            self.evaluator_contract_root,
            "EvaluatorPolicyBinding.evaluator_contract_root",
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_EVALUATOR_BINDING,
            "atom": self.atom.value,
            "evaluator_id": self.evaluator_id,
            "evaluator_contract_root": self.evaluator_contract_root,
        }


EvaluatorTrust = EvaluatorPolicyBinding


@dataclass(frozen=True, slots=True, match_args=False)
class PublicClaimPolicy:
    """A relying policy binding declaration root and exact evaluator contracts."""

    policy_id: str
    trusted_evaluators: tuple[EvaluatorPolicyBinding, ...]
    rule_set_root: str
    claim_surface_manifest_root: str = ""
    policy_root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_token(self.policy_id, "PublicClaimPolicy.policy_id")
        if type(self.trusted_evaluators) is not tuple:
            raise PublicClaimEvaluationError(
                "PublicClaimPolicy.trusted_evaluators must be exactly tuple"
            )
        bindings = tuple(sorted(self.trusted_evaluators, key=lambda item: item.atom.value))
        atoms = tuple(item.atom for item in bindings)
        if len(atoms) != len(set(atoms)):
            raise PublicClaimEvaluationError(
                "PublicClaimPolicy permits exactly one evaluator contract per atom"
            )
        _require_hash(self.rule_set_root, "PublicClaimPolicy.rule_set_root")
        manifest_root = self.claim_surface_manifest_root
        if not manifest_root:
            manifest_root = v0_claim_surface_manifest().manifest_root
        _require_hash(manifest_root, "PublicClaimPolicy.claim_surface_manifest_root")
        object.__setattr__(self, "trusted_evaluators", bindings)
        object.__setattr__(self, "claim_surface_manifest_root", manifest_root)
        object.__setattr__(self, "policy_root", leaf_hash(_DOMAIN_POLICY, self._body()))

    def with_fields(self, **changes: object) -> "PublicClaimPolicy":
        """Named successor: patch init fields; recomputes policy_root."""
        allowed = {
            "policy_id",
            "trusted_evaluators",
            "rule_set_root",
            "claim_surface_manifest_root",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "PublicClaimPolicy.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_POLICY,
            "policy_id": self.policy_id,
            "trusted_evaluators": [item.to_canonical_dict() for item in self.trusted_evaluators],
            "rule_set_root": self.rule_set_root,
            "claim_surface_manifest_root": self.claim_surface_manifest_root,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "policy_root": self.policy_root}

    def trust_for(self, atom: AtomicClaimKind) -> EvaluatorPolicyBinding | None:
        for binding in self.trusted_evaluators:
            if binding.atom is atom:
                return binding
        return None


@dataclass(frozen=True, slots=True, match_args=False)
class PublicClaimRule:
    """Versioned crosswalk from one manifest declaration to atomic proof lanes."""

    manifest_root: str
    claim_id: str
    claim_body_hash: str
    required_atoms: tuple[AtomicClaimKind, ...] = ()
    disclosure_atoms: tuple[AtomicClaimKind, ...] = ()
    non_guarantees: tuple[str, ...] = ()
    allowed_context_kinds: tuple[ContextKind, ...] = tuple(ContextKind)
    required_context_bindings: tuple[str, ...] = ()
    rule_id: str = field(init=False)

    def __post_init__(self) -> None:
        _require_hash(self.manifest_root, "PublicClaimRule.manifest_root")
        _require_token(self.claim_id, "PublicClaimRule.claim_id")
        _require_hash(self.claim_body_hash, "PublicClaimRule.claim_body_hash")
        required = tuple(sorted(set(self.required_atoms), key=lambda atom: atom.value))
        disclosure = tuple(sorted(set(self.disclosure_atoms), key=lambda atom: atom.value))
        if not all(isinstance(atom, AtomicClaimKind) for atom in (*required, *disclosure)):
            raise PublicClaimEvaluationError("PublicClaimRule atom entries must be AtomicClaimKind")
        if set(required) & set(disclosure):
            raise PublicClaimEvaluationError("required_atoms and disclosure_atoms must be disjoint")
        contexts = tuple(sorted(set(self.allowed_context_kinds), key=lambda kind: kind.value))
        if not contexts or not all(isinstance(kind, ContextKind) for kind in contexts):
            raise PublicClaimEvaluationError("PublicClaimRule.allowed_context_kinds must be non-empty")
        non_guarantees = _tuple_text(self.non_guarantees, "PublicClaimRule.non_guarantees", token=True)
        context_bindings = _tuple_text(
            self.required_context_bindings,
            "PublicClaimRule.required_context_bindings",
            token=True,
        )
        unknown_context_bindings = set(context_bindings) - ContextBinding._ALLOWED_KEYS
        if unknown_context_bindings:
            raise PublicClaimEvaluationError(
                "PublicClaimRule.required_context_bindings contains unknown key(s): "
                + ", ".join(sorted(unknown_context_bindings))
            )
        object.__setattr__(self, "required_atoms", required)
        object.__setattr__(self, "disclosure_atoms", disclosure)
        object.__setattr__(self, "allowed_context_kinds", contexts)
        object.__setattr__(self, "non_guarantees", non_guarantees)
        object.__setattr__(self, "required_context_bindings", context_bindings)
        object.__setattr__(self, "rule_id", leaf_hash(_DOMAIN_RULE, self._body()))

    def with_fields(self, **changes: object) -> "PublicClaimRule":
        """Named successor: patch init fields; recomputes rule_id."""
        allowed = {
            "manifest_root",
            "claim_id",
            "claim_body_hash",
            "required_atoms",
            "disclosure_atoms",
            "non_guarantees",
            "allowed_context_kinds",
            "required_context_bindings",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "PublicClaimRule.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_RULE,
            "manifest_root": self.manifest_root,
            "claim_id": self.claim_id,
            "claim_body_hash": self.claim_body_hash,
            "required_atoms": [atom.value for atom in self.required_atoms],
            "disclosure_atoms": [atom.value for atom in self.disclosure_atoms],
            "non_guarantees": list(self.non_guarantees),
            "allowed_context_kinds": [kind.value for kind in self.allowed_context_kinds],
            "required_context_bindings": list(self.required_context_bindings),
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "rule_id": self.rule_id}


def rule_for_claim(manifest: ClaimSurfaceManifest, claim: ClaimSpec) -> PublicClaimRule:
    """Build a declaration/result crosswalk row without cloning declarations."""

    declared = next((item for item in manifest.claims if item.claim_id == claim.claim_id), None)
    if declared is None or declared.claim_body_hash != claim.claim_body_hash:
        raise PublicClaimEvaluationError(
            f"claim {claim.claim_id!r} is not the exact ClaimSpec body in the manifest"
        )
    return PublicClaimRule(
        manifest_root=manifest.manifest_root,
        claim_id=claim.claim_id,
        claim_body_hash=claim.claim_body_hash,
    )


def manifest_rules(manifest: ClaimSurfaceManifest) -> tuple[PublicClaimRule, ...]:
    """Return one deterministic crosswalk row per declared ``ClaimSpec``."""

    return tuple(rule_for_claim(manifest, claim) for claim in manifest.claims)


@dataclass(frozen=True, slots=True, match_args=False)
class ClaimIssue:
    code: ClaimIssueCode
    subject: str
    detail: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, ClaimIssueCode):
            raise PublicClaimEvaluationError("ClaimIssue.code must be ClaimIssueCode")
        _require_text(self.subject, "ClaimIssue.subject")
        _require_text(self.detail, "ClaimIssue.detail")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"code": self.code.value, "subject": self.subject, "detail": self.detail}


@dataclass(frozen=True, slots=True, match_args=False)
class AtomicClaimResult:
    """One evaluator-produced atomic result; lifecycle is deliberately absent."""

    context_id: str
    atom: AtomicClaimKind
    evaluator_id: str
    evaluator_contract_root: str
    verdict: EvaluationVerdict
    reason_codes: tuple[str, ...] = ()
    qualifiers: tuple[str, ...] = ()
    evidence_roots: tuple[str, ...] = ()
    evaluated_at: str = ""
    result_id: str = field(init=False)

    def __post_init__(self) -> None:
        _require_hash(self.context_id, "AtomicClaimResult.context_id")
        if not isinstance(self.atom, AtomicClaimKind):
            raise PublicClaimEvaluationError("AtomicClaimResult.atom must be AtomicClaimKind")
        _require_token(self.evaluator_id, "AtomicClaimResult.evaluator_id")
        _require_hash(self.evaluator_contract_root, "AtomicClaimResult.evaluator_contract_root")
        if not isinstance(self.verdict, EvaluationVerdict):
            raise PublicClaimEvaluationError("AtomicClaimResult.verdict must EvaluationVerdict")
        reasons = _tuple_text(self.reason_codes, "AtomicClaimResult.reason_codes", token=True)
        qualifiers = _tuple_text(self.qualifiers, "AtomicClaimResult.qualifiers")
        evidence = _tuple_hashes(self.evidence_roots, "AtomicClaimResult.evidence_roots")
        if self.verdict is EvaluationVerdict.ESTABLISHED and qualifiers:
            raise PublicClaimEvaluationError("ESTABLISHED result cannot carry qualifiers")
        if self.verdict is EvaluationVerdict.QUALIFIED and not qualifiers:
            raise PublicClaimEvaluationError("QUALIFIED result requires at least one qualifier")
        if self.verdict in {
            EvaluationVerdict.REFUTED,
            EvaluationVerdict.BLOCKED,
            EvaluationVerdict.UNCHECKABLE,
            EvaluationVerdict.UNSUPPORTED,
            EvaluationVerdict.INVALID,
            EvaluationVerdict.NOT_COMPUTED,
        } and not reasons:
            raise PublicClaimEvaluationError(
                f"{self.verdict.value} result requires at least one reason code"
            )
        evaluated_at = _require_text(self.evaluated_at, "AtomicClaimResult.evaluated_at", allow_empty=True)
        object.__setattr__(self, "reason_codes", reasons)
        object.__setattr__(self, "qualifiers", qualifiers)
        object.__setattr__(self, "evidence_roots", evidence)
        object.__setattr__(self, "evaluated_at", evaluated_at)
        object.__setattr__(self, "result_id", leaf_hash(_DOMAIN_ATOMIC_RESULT, self._body()))

    def with_fields(self, **changes: object) -> "AtomicClaimResult":
        """Named successor: patch init fields; recomputes result_id."""
        allowed = {
            "context_id",
            "atom",
            "evaluator_id",
            "evaluator_contract_root",
            "verdict",
            "reason_codes",
            "qualifiers",
            "evidence_roots",
            "evaluated_at",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "AtomicClaimResult.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_ATOMIC_RESULT,
            "context_id": self.context_id,
            "atom": self.atom.value,
            "evaluator_id": self.evaluator_id,
            "evaluator_contract_root": self.evaluator_contract_root,
            "verdict": self.verdict.value,
            "reason_codes": list(self.reason_codes),
            "qualifiers": list(self.qualifiers),
            "evidence_roots": list(self.evidence_roots),
            "evaluated_at": self.evaluated_at,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "result_id": self.result_id}

    def recompute_result_id(self) -> str:
        """Rebuild the result commitment from the current typed body.

        The constructor computes ``result_id`` once, but callers can still
        present a frozen carrier whose fields were altered through an unsafe
        deserializer or an object-level mutation.  Consumers must therefore
        rederive the commitment at the result/evaluator waist before allowing
        a positive verdict to participate in a claim.
        """

        return leaf_hash(_DOMAIN_ATOMIC_RESULT, self._body())

    def result_id_matches_body(self) -> bool:
        """Return whether the stored commitment still binds this result.

        This is deliberately a boolean observation helper: malformed
        post-construction values become an explicit invalid-result lane in
        :func:`assess_atom`, rather than leaking an ``AttributeError`` from a
        partially decoded carrier.
        """

        try:
            # ``leaf_hash`` canonicalizes tuples/lists alike.  Checking only
            # the digest would therefore let an object-level mutation from a
            # typed tuple to a list retain the old commitment and reach the
            # positive evaluator lane.  Re-apply the constructor's exact
            # carrier contract at this waist before trusting the commitment.
            context_id = _require_hash(self.context_id, "AtomicClaimResult.context_id")
            if type(self.atom) is not AtomicClaimKind:
                return False
            evaluator_id = _require_token(self.evaluator_id, "AtomicClaimResult.evaluator_id")
            evaluator_contract_root = _require_hash(
                self.evaluator_contract_root,
                "AtomicClaimResult.evaluator_contract_root",
            )
            if type(self.verdict) is not EvaluationVerdict:
                return False
            reasons = _tuple_text(self.reason_codes, "AtomicClaimResult.reason_codes", token=True)
            qualifiers = _tuple_text(self.qualifiers, "AtomicClaimResult.qualifiers")
            evidence = _tuple_hashes(self.evidence_roots, "AtomicClaimResult.evidence_roots")
            if reasons != self.reason_codes or qualifiers != self.qualifiers or evidence != self.evidence_roots:
                return False
            if self.verdict is EvaluationVerdict.ESTABLISHED and qualifiers:
                return False
            if self.verdict is EvaluationVerdict.QUALIFIED and not qualifiers:
                return False
            if self.verdict in {
                EvaluationVerdict.REFUTED,
                EvaluationVerdict.BLOCKED,
                EvaluationVerdict.UNCHECKABLE,
                EvaluationVerdict.UNSUPPORTED,
                EvaluationVerdict.INVALID,
                EvaluationVerdict.NOT_COMPUTED,
            } and not reasons:
                return False
            evaluated_at = _require_text(
                self.evaluated_at,
                "AtomicClaimResult.evaluated_at",
                allow_empty=True,
            )
            if evaluated_at != self.evaluated_at:
                return False
            # Keep the explicit locals above as a typed-shape witness: the
            # digest check below must be over the same fields the constructor
            # accepted, not merely over JSON-compatible lookalikes.
            if (
                context_id != self.context_id
                or evaluator_id != self.evaluator_id
                or evaluator_contract_root != self.evaluator_contract_root
            ):
                return False
            return type(self.result_id) is str and self.result_id == self.recompute_result_id()
        except (AttributeError, TypeError, ValueError, PublicClaimEvaluationError):
            return False

    @property
    def authorizes_mutation(self) -> bool:
        return False


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAvailabilityObservation:
    status: SourceAvailabilityStatus
    source_root: str

    def __post_init__(self) -> None:
        if not isinstance(self.status, SourceAvailabilityStatus):
            raise PublicClaimEvaluationError(
                "SourceAvailabilityObservation.status must SourceAvailabilityStatus"
            )
        _require_hash(self.source_root, "SourceAvailabilityObservation.source_root")


@dataclass(frozen=True, slots=True, match_args=False)
class RootEqualityObservation:
    expected_root: str
    observed_root: str

    def __post_init__(self) -> None:
        _require_hash(self.expected_root, "RootEqualityObservation.expected_root")
        _require_hash(self.observed_root, "RootEqualityObservation.observed_root")


@dataclass(frozen=True, slots=True, match_args=False)
class AtomicAssessment:
    atom: AtomicClaimKind
    verdict: EvaluationVerdict
    result_ids: tuple[str, ...] = ()
    reason_codes: tuple[str, ...] = ()
    qualifiers: tuple[str, ...] = ()
    issues: tuple[ClaimIssue, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.atom, AtomicClaimKind):
            raise PublicClaimEvaluationError("AtomicAssessment.atom must AtomicClaimKind")
        if not isinstance(self.verdict, EvaluationVerdict):
            raise PublicClaimEvaluationError("AtomicAssessment.verdict must EvaluationVerdict")
        object.__setattr__(self, "result_ids", _tuple_hashes(self.result_ids, "AtomicAssessment.result_ids"))
        object.__setattr__(self, "reason_codes", _tuple_text(self.reason_codes, "AtomicAssessment.reason_codes", token=True))
        object.__setattr__(self, "qualifiers", _tuple_text(self.qualifiers, "AtomicAssessment.qualifiers"))
        if type(self.issues) is not tuple or not all(isinstance(issue, ClaimIssue) for issue in self.issues):
            raise PublicClaimEvaluationError("AtomicAssessment.issues must be a tuple of ClaimIssue")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "atom": self.atom.value,
            "verdict": self.verdict.value,
            "result_ids": list(self.result_ids),
            "reason_codes": list(self.reason_codes),
            "qualifiers": list(self.qualifiers),
            "issues": [issue.to_canonical_dict() for issue in self.issues],
        }


@dataclass(frozen=True, slots=True, match_args=False)
class PublicClaimEvaluation:
    """One exact declaration/context/policy evaluator result.

    ``lifecycle_status`` is a separate status axis.  It is intentionally
    excluded from ``evaluation_id`` so withdrawing/tainting a projection does
    not mutate historical evaluator truth or result identity.
    """

    manifest_root: str
    claim_id: str
    claim_body_hash: str
    context_id: str
    policy_root: str
    evaluator_verdict: EvaluationVerdict
    lifecycle_status: PublicClaimLifecycleStatus = PublicClaimLifecycleStatus.ACTIVE
    requirements: tuple[AtomicAssessment, ...] = ()
    disclosures: tuple[AtomicAssessment, ...] = ()
    reason_codes: tuple[str, ...] = ()
    qualifiers: tuple[str, ...] = ()
    issues: tuple[ClaimIssue, ...] = ()
    non_guarantees: tuple[str, ...] = ()
    evaluation_id: str = field(init=False)

    def __post_init__(self) -> None:
        _require_hash(self.manifest_root, "PublicClaimEvaluation.manifest_root")
        _require_token(self.claim_id, "PublicClaimEvaluation.claim_id")
        _require_hash(self.claim_body_hash, "PublicClaimEvaluation.claim_body_hash")
        _require_hash(self.context_id, "PublicClaimEvaluation.context_id")
        _require_hash(self.policy_root, "PublicClaimEvaluation.policy_root")
        if not isinstance(self.evaluator_verdict, EvaluationVerdict):
            raise PublicClaimEvaluationError("PublicClaimEvaluation.evaluator_verdict must EvaluationVerdict")
        if not isinstance(self.lifecycle_status, PublicClaimLifecycleStatus):
            raise PublicClaimEvaluationError(
                "PublicClaimEvaluation.lifecycle_status must PublicClaimLifecycleStatus"
            )
        if type(self.requirements) is not tuple or not all(
            isinstance(item, AtomicAssessment) for item in self.requirements
        ):
            raise PublicClaimEvaluationError("PublicClaimEvaluation.requirements must typed tuple")
        if type(self.disclosures) is not tuple or not all(
            isinstance(item, AtomicAssessment) for item in self.disclosures
        ):
            raise PublicClaimEvaluationError("PublicClaimEvaluation.disclosures must typed tuple")
        if type(self.issues) is not tuple or not all(isinstance(item, ClaimIssue) for item in self.issues):
            raise PublicClaimEvaluationError("PublicClaimEvaluation.issues must typed tuple")
        object.__setattr__(self, "reason_codes", _tuple_text(self.reason_codes, "PublicClaimEvaluation.reason_codes", token=True))
        object.__setattr__(self, "qualifiers", _tuple_text(self.qualifiers, "PublicClaimEvaluation.qualifiers"))
        object.__setattr__(self, "non_guarantees", _tuple_text(self.non_guarantees, "PublicClaimEvaluation.non_guarantees", token=True))
        object.__setattr__(self, "evaluation_id", leaf_hash(_DOMAIN_EVALUATION, self._semantic_body()))

    def with_fields(self, **changes: object) -> "PublicClaimEvaluation":
        """Named successor: patch init fields; recomputes evaluation_id."""
        allowed = {
            "manifest_root",
            "claim_id",
            "claim_body_hash",
            "context_id",
            "policy_root",
            "evaluator_verdict",
            "lifecycle_status",
            "requirements",
            "disclosures",
            "reason_codes",
            "qualifiers",
            "issues",
            "non_guarantees",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "PublicClaimEvaluation.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _semantic_body(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_EVALUATION,
            "manifest_root": self.manifest_root,
            "claim_id": self.claim_id,
            "claim_body_hash": self.claim_body_hash,
            "context_id": self.context_id,
            "policy_root": self.policy_root,
            "evaluator_verdict": self.evaluator_verdict.value,
            "requirements": [item.to_canonical_dict() for item in self.requirements],
            "disclosures": [item.to_canonical_dict() for item in self.disclosures],
            "reason_codes": list(self.reason_codes),
            "qualifiers": list(self.qualifiers),
            "issues": [issue.to_canonical_dict() for issue in self.issues],
            "non_guarantees": list(self.non_guarantees),
        }

    @property
    def claim_result_id(self) -> str:
        """Candidate-algebra spelling for the lifecycle-independent id."""

        return self.evaluation_id

    @property
    def established(self) -> bool:
        return self.evaluator_verdict in {
            EvaluationVerdict.ESTABLISHED,
            EvaluationVerdict.QUALIFIED,
        }

    @property
    def authorizes_mutation(self) -> bool:
        return False

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._semantic_body(),
            "evaluation_id": self.evaluation_id,
            "lifecycle_status": self.lifecycle_status.value,
        }


PublicClaimEvaluationRow = PublicClaimEvaluation
PublicClaimResult = PublicClaimEvaluation


@dataclass(frozen=True, slots=True, match_args=False)
class PublicClaimEvaluationRejection:
    claim_id: str
    code: ClaimIssueCode
    detail: str
    manifest_root: str
    rejection_id: str = field(init=False)

    def __post_init__(self) -> None:
        _require_token(self.claim_id, "PublicClaimEvaluationRejection.claim_id")
        if not isinstance(self.code, ClaimIssueCode):
            raise PublicClaimEvaluationError("PublicClaimEvaluationRejection.code must ClaimIssueCode")
        _require_text(self.detail, "PublicClaimEvaluationRejection.detail")
        _require_hash(self.manifest_root, "PublicClaimEvaluationRejection.manifest_root")
        object.__setattr__(self, "rejection_id", leaf_hash(_DOMAIN_REJECTION, self._body()))

    def with_fields(self, **changes: object) -> "PublicClaimEvaluationRejection":
        """Named successor: patch init fields; recomputes rejection_id."""
        allowed = {"claim_id", "code", "detail", "manifest_root"}
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "PublicClaimEvaluationRejection.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_REJECTION,
            "claim_id": self.claim_id,
            "code": self.code.value,
            "detail": self.detail,
            "manifest_root": self.manifest_root,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "rejection_id": self.rejection_id}


@dataclass(frozen=True, slots=True, match_args=False)
class PublicClaimEvaluationReport:
    """Deterministic typed report over one exact context/policy.

    The semantic carrier is ``rows: tuple[PublicClaimEvaluation, ...]`` and
    ``rejections: tuple[PublicClaimEvaluationRejection, ...]``.  No mapping of
    claim id to a caller-authored value is accepted, so duplicate/missing rows
    cannot disappear through dictionary overwrite semantics.
    """

    manifest_root: str
    context_id: str
    policy_root: str
    rows: tuple[PublicClaimEvaluation, ...]
    rejections: tuple[PublicClaimEvaluationRejection, ...] = ()
    report_root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_hash(self.manifest_root, "PublicClaimEvaluationReport.manifest_root")
        _require_hash(self.context_id, "PublicClaimEvaluationReport.context_id")
        _require_hash(self.policy_root, "PublicClaimEvaluationReport.policy_root")
        if type(self.rows) is not tuple or not all(isinstance(row, PublicClaimEvaluation) for row in self.rows):
            raise PublicClaimEvaluationError("PublicClaimEvaluationReport.rows must typed tuple")
        if type(self.rejections) is not tuple or not all(
            isinstance(row, PublicClaimEvaluationRejection) for row in self.rejections
        ):
            raise PublicClaimEvaluationError("PublicClaimEvaluationReport.rejections must typed tuple")
        rows = tuple(sorted(self.rows, key=lambda row: (row.claim_id, row.evaluation_id)))
        rejections = tuple(sorted(self.rejections, key=lambda row: row.rejection_id))
        claim_ids = tuple(row.claim_id for row in rows)
        if len(claim_ids) != len(set(claim_ids)):
            raise PublicClaimEvaluationError(
                "PublicClaimEvaluationReport.rows must contain at most one row per claim_id"
            )
        for row in rows:
            if row.manifest_root != self.manifest_root:
                raise PublicClaimEvaluationError("evaluation row manifest root differs from report")
            if row.context_id != self.context_id:
                raise PublicClaimEvaluationError("evaluation row context differs from report")
            if row.policy_root != self.policy_root:
                raise PublicClaimEvaluationError("evaluation row policy differs from report")
        for rejection in rejections:
            if rejection.manifest_root != self.manifest_root:
                raise PublicClaimEvaluationError("rejection manifest root differs from report")
        object.__setattr__(self, "rows", rows)
        object.__setattr__(self, "rejections", rejections)
        row_root = seq_root(_DOMAIN_EVALUATION, tuple(row.evaluation_id for row in rows))
        status_root = seq_root(
            _DOMAIN_STATUS,
            tuple(
                leaf_hash(
                    _DOMAIN_STATUS,
                    {
                        "evaluation_id": row.evaluation_id,
                        "lifecycle_status": row.lifecycle_status.value,
                    },
                )
                for row in rows
            ),
        )
        rejection_root = seq_root(_DOMAIN_REJECTION, tuple(item.rejection_id for item in rejections))
        object.__setattr__(
            self,
            "report_root",
            leaf_hash(
                _DOMAIN_REPORT,
                {
                    "schema": _SCHEMA_REPORT,
                    "manifest_root": self.manifest_root,
                    "context_id": self.context_id,
                    "policy_root": self.policy_root,
                    "row_root": row_root,
                    "status_root": status_root,
                    "rejection_root": rejection_root,
                },
            ),
        )

    def with_fields(self, **changes: object) -> "PublicClaimEvaluationReport":
        """Named successor: patch init fields; recomputes report_root."""
        allowed = {
            "manifest_root",
            "context_id",
            "policy_root",
            "rows",
            "rejections",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "PublicClaimEvaluationReport.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def evaluation_rows(self) -> tuple[PublicClaimEvaluation, ...]:
        return self.rows

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": _SCHEMA_REPORT,
            "manifest_root": self.manifest_root,
            "context_id": self.context_id,
            "policy_root": self.policy_root,
            "rows": [row.to_canonical_dict() for row in self.rows],
            "rejections": [row.to_canonical_dict() for row in self.rejections],
            "report_root": self.report_root,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class PublicClaimEvaluationRebuild:
    """Result of rederiving a report from its immutable typed rows.

    A report root is a commitment to the rows, not a portable capability.  A
    caller may keep a tampered source root for diagnosis, but only the
    freshly-built report is returned as the rebuild candidate.
    """

    source_report_root: str
    rebuilt_report: PublicClaimEvaluationReport
    rebuilt_report_root: str = field(init=False)
    issues: tuple[ClaimIssue, ...] = ()

    def __post_init__(self) -> None:
        source = self.source_report_root
        if type(source) is not str:
            raise PublicClaimEvaluationError("rebuild.source_report_root must be str")
        if not isinstance(self.rebuilt_report, PublicClaimEvaluationReport):
            raise PublicClaimEvaluationError("rebuild.rebuilt_report must PublicClaimEvaluationReport")
        if type(self.issues) is not tuple or not all(isinstance(item, ClaimIssue) for item in self.issues):
            raise PublicClaimEvaluationError("rebuild.issues must typed tuple")
        object.__setattr__(self, "rebuilt_report_root", self.rebuilt_report.report_root)

    def with_fields(self, **changes: object) -> "PublicClaimEvaluationRebuild":
        """Named successor: patch init fields; recomputes rebuilt_report_root."""
        allowed = {
            "issues",
            "rebuilt_report",
            "source_report_root"
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "PublicClaimEvaluationRebuild.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def valid(self) -> bool:
        return not self.issues and self.source_report_root == self.rebuilt_report_root

    @property
    def authorizes_mutation(self) -> bool:
        return False

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_claim_evaluation.rebuild.internal.v0",
            "source_report_root": self.source_report_root,
            "rebuilt_report": self.rebuilt_report.to_canonical_dict(),
            "rebuilt_report_root": self.rebuilt_report_root,
            "issues": [item.to_canonical_dict() for item in self.issues],
            "authorizes_mutation": False,
        }


_POSITIVE: Final[frozenset[EvaluationVerdict]] = frozenset(
    {EvaluationVerdict.ESTABLISHED, EvaluationVerdict.QUALIFIED}
)
_PRECEDENCE: Final[dict[EvaluationVerdict, int]] = {
    EvaluationVerdict.INVALID: 0,
    EvaluationVerdict.CONTRADICTED: 1,
    EvaluationVerdict.REFUTED: 2,
    EvaluationVerdict.UNCHECKABLE: 3,
    EvaluationVerdict.UNSUPPORTED: 4,
    EvaluationVerdict.BLOCKED: 5,
    EvaluationVerdict.NOT_COMPUTED: 6,
    EvaluationVerdict.QUALIFIED: 7,
    EvaluationVerdict.ESTABLISHED: 8,
}


def _reason_for(verdict: EvaluationVerdict) -> ClaimIssueCode:
    return {
        EvaluationVerdict.REFUTED: ClaimIssueCode.REQUIRED_ATOM_REFUTED,
        EvaluationVerdict.BLOCKED: ClaimIssueCode.REQUIRED_ATOM_BLOCKED,
        EvaluationVerdict.UNCHECKABLE: ClaimIssueCode.REQUIRED_ATOM_UNCHECKABLE,
        EvaluationVerdict.UNSUPPORTED: ClaimIssueCode.REQUIRED_ATOM_UNSUPPORTED,
        EvaluationVerdict.INVALID: ClaimIssueCode.REQUIRED_ATOM_INVALID,
        EvaluationVerdict.NOT_COMPUTED: ClaimIssueCode.REQUIRED_ATOM_NOT_COMPUTED,
    }.get(verdict, ClaimIssueCode.TRUSTED_RESULT_MISSING)


def assess_atom(
    results: Sequence[AtomicClaimResult],
    policy: PublicClaimPolicy,
    *,
    context_id: str,
    atom: AtomicClaimKind,
) -> AtomicAssessment:
    """Admit only the exact evaluator contract selected by ``policy``."""

    # ``assess_atom`` is the result/evaluator waist.  Do not let an object that
    # merely resembles an ``AtomicClaimResult`` reach the matching logic: a
    # lookalike can otherwise be dereferenced here and either fail with an
    # untyped ``AttributeError`` or smuggle caller-controlled fields into the
    # selected evaluator lane.  Keep the public ``Sequence`` input shape for
    # existing callers, but normalize it only after every member has crossed
    # this exact typed boundary.
    if type(policy) is not PublicClaimPolicy:
        raise PublicClaimEvaluationError(
            "assess_atom.policy must be exactly PublicClaimPolicy"
        )
    if type(atom) is not AtomicClaimKind:
        raise PublicClaimEvaluationError(
            "assess_atom.atom must be AtomicClaimKind"
        )
    if not isinstance(results, Sequence) or isinstance(results, (str, bytes)):
        raise PublicClaimEvaluationError(
            "assess_atom.results must be a sequence of AtomicClaimResult"
        )
    typed_results = tuple(results)
    if any(type(result) is not AtomicClaimResult for result in typed_results):
        raise PublicClaimEvaluationError(
            "assess_atom.results must contain only exact AtomicClaimResult carriers"
        )

    _require_hash(context_id, "assess_atom.context_id")
    if atom not in FOUNDATION_SUPPORTED_ATOMS:
        return AtomicAssessment(
            atom=atom,
            verdict=EvaluationVerdict.UNSUPPORTED,
            issues=(
                ClaimIssue(
                    ClaimIssueCode.EVALUATOR_UNSUPPORTED,
                    atom.value,
                    "this foundation has no independently owned evaluator for the atom",
                ),
            ),
        )
    trust = policy.trust_for(atom)
    if trust is None:
        return AtomicAssessment(
            atom=atom,
            verdict=EvaluationVerdict.UNSUPPORTED,
            issues=(
                ClaimIssue(
                    ClaimIssueCode.EVALUATOR_UNSUPPORTED,
                    atom.value,
                    "the relying policy names no evaluator contract for this atomic proposition",
                ),
            ),
        )
    candidates = tuple(
        result
        for result in typed_results
        if result.context_id == context_id
        and result.atom is atom
        and result.evaluator_id == trust.evaluator_id
        and result.evaluator_contract_root == trust.evaluator_contract_root
    )
    invalid_matching = tuple(
        result for result in candidates if not result.result_id_matches_body()
    )
    matching = tuple(result for result in candidates if result not in invalid_matching)
    untrusted = tuple(
        result
        for result in typed_results
        if result.context_id == context_id
        and result.atom is atom
        and result not in candidates
    )
    issues: list[ClaimIssue] = []
    if invalid_matching:
        issues.append(
            ClaimIssue(
                ClaimIssueCode.RESULT_ROOT_MISMATCH,
                atom.value,
                f"ignored {len(invalid_matching)} trusted result(s) whose result_id does not rederive from the typed body",
            )
        )
    if untrusted:
        issues.append(
            ClaimIssue(
                ClaimIssueCode.UNTRUSTED_RESULT_IGNORED,
                atom.value,
                f"ignored {len(untrusted)} result(s) from evaluator contracts not selected by policy",
            )
        )
    if not matching:
        if invalid_matching:
            return AtomicAssessment(
                atom,
                EvaluationVerdict.INVALID,
                reason_codes=(ClaimIssueCode.RESULT_ROOT_MISMATCH.value,),
                issues=tuple(issues),
            )
        issues.append(
            ClaimIssue(
                ClaimIssueCode.TRUSTED_RESULT_MISSING,
                atom.value,
                "no result exists for the evaluator contract selected by policy",
            )
        )
        return AtomicAssessment(atom, EvaluationVerdict.NOT_COMPUTED, issues=tuple(issues))
    if invalid_matching:
        return AtomicAssessment(
            atom,
            EvaluationVerdict.INVALID,
            result_ids=tuple(sorted(result.result_id for result in matching)),
            reason_codes=(ClaimIssueCode.RESULT_ROOT_MISMATCH.value,),
            issues=tuple(issues),
        )
    verdicts = {result.verdict for result in matching}
    if len(matching) > 1:
        if EvaluationVerdict.ESTABLISHED in verdicts or EvaluationVerdict.QUALIFIED in verdicts:
            if any(verdict in {EvaluationVerdict.REFUTED, EvaluationVerdict.INVALID} for verdict in verdicts):
                verdict = EvaluationVerdict.CONTRADICTED
                code = ClaimIssueCode.CONFLICTING_CURRENT_RESULTS
                detail = "accepted results both support and oppose the same atomic proposition"
            else:
                verdict = EvaluationVerdict.INVALID
                code = ClaimIssueCode.DUPLICATE_CURRENT_RESULT
                detail = "more than one current result exists for one selected evaluator contract"
        else:
            verdict = min(verdicts, key=lambda item: _PRECEDENCE[item])
            code = ClaimIssueCode.DUPLICATE_CURRENT_RESULT
            detail = "more than one current result exists for one selected evaluator contract"
        issues.append(ClaimIssue(code, atom.value, detail))
    else:
        verdict = matching[0].verdict
    return AtomicAssessment(
        atom=atom,
        verdict=verdict,
        result_ids=tuple(sorted(result.result_id for result in matching)),
        reason_codes=tuple(sorted({code for result in matching for code in result.reason_codes})),
        qualifiers=tuple(sorted({text for result in matching for text in result.qualifiers})),
        issues=tuple(issues),
    )


def evaluate_claim(
    manifest: ClaimSurfaceManifest,
    context: ClaimContext,
    policy: PublicClaimPolicy,
    rule: PublicClaimRule,
    results: Sequence[AtomicClaimResult] = (),
    *,
    lifecycle_status: PublicClaimLifecycleStatus = PublicClaimLifecycleStatus.ACTIVE,
) -> PublicClaimEvaluation:
    """Evaluate one declaration under one exact context/policy.

    The rule must be an explicit crosswalk row for ``manifest``.  No text
    predicate, checker top-line, or manual confidence is consulted.
    """

    if type(manifest) is not ClaimSurfaceManifest:
        raise PublicClaimEvaluationError(
            "evaluate_claim.manifest must be exactly ClaimSurfaceManifest"
        )
    if type(context) is not ClaimContext:
        raise PublicClaimEvaluationError(
            "evaluate_claim.context must be exactly ClaimContext"
        )
    if type(policy) is not PublicClaimPolicy:
        raise PublicClaimEvaluationError(
            "evaluate_claim.policy must be exactly PublicClaimPolicy"
        )
    if type(rule) is not PublicClaimRule:
        raise PublicClaimEvaluationError(
            "evaluate_claim.rule must be exactly PublicClaimRule"
        )
    if type(lifecycle_status) is not PublicClaimLifecycleStatus:
        raise PublicClaimEvaluationError(
            "evaluate_claim.lifecycle_status must be exactly "
            "PublicClaimLifecycleStatus"
        )

    if rule.manifest_root != manifest.manifest_root:
        raise PublicClaimEvaluationError("rule manifest root does not match declaration manifest")
    claim = next((item for item in manifest.claims if item.claim_id == rule.claim_id), None)
    if claim is None or claim.claim_body_hash != rule.claim_body_hash:
        raise PublicClaimEvaluationError("rule does not bind the exact declared ClaimSpec body")
    if policy.claim_surface_manifest_root != manifest.manifest_root:
        raise PublicClaimEvaluationError("policy is bound to a different ClaimSurfaceManifest root")
    if not context.context_id_matches_body():
        # A stale context commitment could otherwise still match an atomic
        # result produced for the old bindings.  Keep this at the typed
        # context waist: do not evaluate the result against an uncommitted
        # subject/scope, even when its old context_id remains a valid hash.
        return PublicClaimEvaluation(
            manifest_root=manifest.manifest_root,
            claim_id=claim.claim_id,
            claim_body_hash=claim.claim_body_hash,
            context_id=context.context_id,
            policy_root=policy.policy_root,
            evaluator_verdict=EvaluationVerdict.INVALID,
            issues=(
                ClaimIssue(
                    ClaimIssueCode.CONTEXT_ID_MISMATCH,
                    claim.claim_id,
                    "context_id does not rederive from the exact typed context bindings",
                ),
            ),
            non_guarantees=rule.non_guarantees,
        )
    issues: list[ClaimIssue] = []
    if context.kind not in rule.allowed_context_kinds:
        issues.append(
            ClaimIssue(
                ClaimIssueCode.CONTEXT_KIND_MISMATCH,
                context.context_id,
                f"claim {rule.claim_id!r} does not admit context kind {context.kind.value!r}",
            )
        )
    for binding_key in rule.required_context_bindings:
        if not context.has(binding_key):
            issues.append(
                ClaimIssue(
                    ClaimIssueCode.CONTEXT_BINDING_MISSING,
                    binding_key,
                    f"claim {rule.claim_id!r} requires context binding {binding_key!r}",
                )
            )
    requirements = tuple(
        assess_atom(results, policy, context_id=context.context_id, atom=atom)
        for atom in rule.required_atoms
    )
    disclosures = tuple(
        assess_atom(results, policy, context_id=context.context_id, atom=atom)
        for atom in rule.disclosure_atoms
    )
    if issues:
        verdict = EvaluationVerdict.INVALID
    elif not requirements:
        verdict = EvaluationVerdict.NOT_COMPUTED
        issues.append(
            ClaimIssue(
                ClaimIssueCode.TRUSTED_RESULT_MISSING,
                rule.claim_id,
                "the declaration has no ratified required evaluator atoms in this foundation tranche",
            )
        )
    elif all(item.verdict in _POSITIVE for item in requirements):
        verdict = (
            EvaluationVerdict.QUALIFIED
            if any(item.verdict is EvaluationVerdict.QUALIFIED for item in requirements)
            else EvaluationVerdict.ESTABLISHED
        )
    else:
        verdict = min(
            (item.verdict for item in requirements if item.verdict not in _POSITIVE),
            key=lambda item: _PRECEDENCE[item],
        )
    for assessment in requirements:
        if assessment.verdict not in _POSITIVE:
            issues.append(
                ClaimIssue(
                    _reason_for(assessment.verdict),
                    assessment.atom.value,
                    f"required atomic proposition is {assessment.verdict.value}",
                )
            )
        issues.extend(assessment.issues)
    for disclosure in disclosures:
        issues.extend(disclosure.issues)
    reasons = tuple(
        sorted(
            {
                code
                for assessment in (*requirements, *disclosures)
                for code in assessment.reason_codes
            }
        )
    )
    qualifiers = tuple(
        sorted(
            {
                text
                for assessment in (*requirements, *disclosures)
                for text in assessment.qualifiers
            }
        )
    )
    return PublicClaimEvaluation(
        manifest_root=manifest.manifest_root,
        claim_id=claim.claim_id,
        claim_body_hash=claim.claim_body_hash,
        context_id=context.context_id,
        policy_root=policy.policy_root,
        evaluator_verdict=verdict,
        lifecycle_status=lifecycle_status,
        requirements=requirements,
        disclosures=disclosures,
        reason_codes=reasons,
        qualifiers=qualifiers,
        issues=tuple(issues),
        non_guarantees=rule.non_guarantees,
    )


def evaluate_manifest_root_fact(
    context: ClaimContext,
    evaluator: EvaluatorPolicyBinding,
    manifest: ClaimSurfaceManifest,
    *,
    observed_root: str | None = None,
    evidence_roots: tuple[str, ...] = (),
) -> AtomicClaimResult:
    """Evaluate declaration-root equality without consulting a checker top-line."""

    if type(context) is not ClaimContext:
        raise PublicClaimEvaluationError(
            "manifest-root context must be exactly ClaimContext"
        )
    if type(evaluator) is not EvaluatorPolicyBinding:
        raise PublicClaimEvaluationError(
            "manifest-root evaluator must be exactly EvaluatorPolicyBinding"
        )
    if type(manifest) is not ClaimSurfaceManifest:
        raise PublicClaimEvaluationError(
            "manifest-root observation must bind exactly ClaimSurfaceManifest"
        )

    bound_manifest_root = context.get("claim_surface_manifest_root")
    if bound_manifest_root is not None and bound_manifest_root != manifest.manifest_root:
        raise PublicClaimEvaluationError(
            "context claim_surface_manifest_root differs from the declaration manifest"
        )
    if evaluator.atom is not AtomicClaimKind.CLAIM_SURFACE_MANIFEST_ROOT_BOUND:
        raise PublicClaimEvaluationError(
            "manifest-root evaluator must bind CLAIM_SURFACE_MANIFEST_ROOT_BOUND"
        )
    if observed_root is None:
        return AtomicClaimResult(
            context.context_id,
            evaluator.atom,
            evaluator.evaluator_id,
            evaluator.evaluator_contract_root,
            EvaluationVerdict.NOT_COMPUTED,
            reason_codes=("manifest_root_not_observed",),
            evidence_roots=evidence_roots,
        )
    try:
        actual = _require_hash(observed_root, "observed_root")
    except PublicClaimEvaluationError:
        return AtomicClaimResult(
            context.context_id,
            evaluator.atom,
            evaluator.evaluator_id,
            evaluator.evaluator_contract_root,
            EvaluationVerdict.INVALID,
            reason_codes=("manifest_root_observation_invalid",),
            evidence_roots=evidence_roots,
        )
    verdict = EvaluationVerdict.ESTABLISHED if actual == manifest.manifest_root else EvaluationVerdict.REFUTED
    reason_codes = () if verdict is EvaluationVerdict.ESTABLISHED else ("manifest_root_mismatch",)
    return AtomicClaimResult(
        context.context_id,
        evaluator.atom,
        evaluator.evaluator_id,
        evaluator.evaluator_contract_root,
        verdict,
        reason_codes=reason_codes,
        evidence_roots=evidence_roots,
    )


def evaluate_source_availability_fact(
    context: ClaimContext,
    evaluator: EvaluatorPolicyBinding,
    observation: SourceAvailabilityObservation,
    *,
    evidence_roots: tuple[str, ...] = (),
) -> AtomicClaimResult:
    """Map a typed availability observation, preserving missing-byte semantics."""

    if type(context) is not ClaimContext:
        raise PublicClaimEvaluationError(
            "source availability context must be exactly ClaimContext"
        )
    if type(evaluator) is not EvaluatorPolicyBinding:
        raise PublicClaimEvaluationError(
            "source availability evaluator must be exactly EvaluatorPolicyBinding"
        )
    if type(observation) is not SourceAvailabilityObservation:
        raise PublicClaimEvaluationError(
            "source availability observation must be exactly "
            "SourceAvailabilityObservation"
        )

    if evaluator.atom is not AtomicClaimKind.SOURCE_BYTES_AVAILABLE:
        raise PublicClaimEvaluationError(
            "source availability evaluator must bind SOURCE_BYTES_AVAILABLE"
        )
    verdict_by_status = {
        SourceAvailabilityStatus.AVAILABLE: EvaluationVerdict.ESTABLISHED,
        SourceAvailabilityStatus.DIGEST_ONLY: EvaluationVerdict.UNCHECKABLE,
        SourceAvailabilityStatus.MISSING: EvaluationVerdict.UNCHECKABLE,
        SourceAvailabilityStatus.UNKNOWN: EvaluationVerdict.UNCHECKABLE,
    }
    verdict = verdict_by_status[observation.status]
    reasons = () if verdict is EvaluationVerdict.ESTABLISHED else (
        f"source_bytes_{observation.status.value}",
    )
    return AtomicClaimResult(
        context.context_id,
        evaluator.atom,
        evaluator.evaluator_id,
        evaluator.evaluator_contract_root,
        verdict,
        reason_codes=reasons,
        evidence_roots=(*evidence_roots, observation.source_root),
    )


def evaluate_artifact_integrity_fact(
    context: ClaimContext,
    evaluator: EvaluatorPolicyBinding,
    observation: RootEqualityObservation,
    *,
    evidence_roots: tuple[str, ...] = (),
) -> AtomicClaimResult:
    """Evaluate exact root equality; no checker summary is accepted as input."""

    if type(context) is not ClaimContext:
        raise PublicClaimEvaluationError(
            "integrity context must be exactly ClaimContext"
        )
    if type(evaluator) is not EvaluatorPolicyBinding:
        raise PublicClaimEvaluationError(
            "integrity evaluator must be exactly EvaluatorPolicyBinding"
        )
    if type(observation) is not RootEqualityObservation:
        raise PublicClaimEvaluationError(
            "integrity observation must be exactly RootEqualityObservation"
        )

    if evaluator.atom is not AtomicClaimKind.ARTIFACT_INTEGRITY:
        raise PublicClaimEvaluationError(
            "integrity evaluator must bind ARTIFACT_INTEGRITY"
        )
    verdict = (
        EvaluationVerdict.ESTABLISHED
        if observation.expected_root == observation.observed_root
        else EvaluationVerdict.REFUTED
    )
    reasons = () if verdict is EvaluationVerdict.ESTABLISHED else ("artifact_root_mismatch",)
    return AtomicClaimResult(
        context.context_id,
        evaluator.atom,
        evaluator.evaluator_id,
        evaluator.evaluator_contract_root,
        verdict,
        reason_codes=reasons,
        evidence_roots=(*evidence_roots, observation.expected_root, observation.observed_root),
    )


def evaluate_cnf_projection_fact(
    context: ClaimContext,
    evaluator: EvaluatorPolicyBinding,
    observation: CNFIndependentCheckResult,
    *,
    evidence_roots: tuple[str, ...] = (),
) -> AtomicClaimResult:
    """Adapt an independently checked CNF result to one public atom.

    The adapter consumes only the typed checker status and residual codes.  It
    never reads a producer top-line or treats a CNF digest as source,
    replay, authority, or legal-equivalence proof.
    """

    if type(context) is not ClaimContext:
        raise PublicClaimEvaluationError(
            "CNF projection context must be exactly ClaimContext"
        )
    if type(evaluator) is not EvaluatorPolicyBinding:
        raise PublicClaimEvaluationError(
            "CNF projection evaluator must be exactly EvaluatorPolicyBinding"
        )
    if evaluator.atom is not AtomicClaimKind.PROJECTION_DERIVATION_VERIFIED:
        raise PublicClaimEvaluationError(
            "CNF projection evaluator must bind PROJECTION_DERIVATION_VERIFIED"
        )
    from lawvm.core.cnf_checker import (
        CNFIndependentCheckResult,
        CNFIndependentCheckStatus,
    )

    if type(observation) is not CNFIndependentCheckResult:
        raise PublicClaimEvaluationError(
            "CNF projection observation must be exactly CNFIndependentCheckResult"
        )
    if not observation.result_root_matches_body():
        return AtomicClaimResult(
            context_id=context.context_id,
            atom=evaluator.atom,
            evaluator_id=evaluator.evaluator_id,
            evaluator_contract_root=evaluator.evaluator_contract_root,
            verdict=EvaluationVerdict.INVALID,
            reason_codes=("cnf_check_result_root_mismatch",),
            evidence_roots=evidence_roots,
        )
    # The independent checker result is still a producer-side observation:
    # it carries population/account roots but no checker-owned commitment to
    # this public claim's exact selected-state context, profile, and contract.
    # Until that crosswalk owner exists, a bare VERIFIED result must not cross
    # the evidence→public-evaluation boundary as a positive fact.  The
    # producer did run, but this public proposition was not computed: BLOCKED
    # is reserved for an owned dependency that explicitly cannot proceed.
    verdict_by_status = {
        CNFIndependentCheckStatus.VERIFIED: EvaluationVerdict.NOT_COMPUTED,
        CNFIndependentCheckStatus.BLOCKED: EvaluationVerdict.BLOCKED,
        CNFIndependentCheckStatus.MISMATCH: EvaluationVerdict.REFUTED,
        CNFIndependentCheckStatus.UNSUPPORTED: EvaluationVerdict.UNSUPPORTED,
        CNFIndependentCheckStatus.UNCHECKABLE: EvaluationVerdict.UNCHECKABLE,
    }
    verdict = verdict_by_status[observation.status]
    reasons = tuple(sorted(issue.code.value for issue in observation.issues))
    if observation.status is CNFIndependentCheckStatus.VERIFIED:
        reasons = (*reasons, "cnf_checker_result_owner_missing")
    return AtomicClaimResult(
        context_id=context.context_id,
        atom=evaluator.atom,
        evaluator_id=evaluator.evaluator_id,
        evaluator_contract_root=evaluator.evaluator_contract_root,
        verdict=verdict,
        reason_codes=reasons,
        evidence_roots=(
            *evidence_roots,
            observation.expected_universe_root,
            observation.actual_universe_root,
            observation.expected_account_root,
            observation.actual_account_root,
            *(root for root in (observation.expected_cnf_root, observation.actual_cnf_root) if root is not None),
        ),
    )


def evaluate_cnf_replay_dossier_fact(
    context: ClaimContext,
    evaluator: EvaluatorPolicyBinding,
    observation: CNFReplayDossierQualification,
    *,
    evidence_roots: tuple[str, ...] = (),
) -> AtomicClaimResult:
    """Expose a real replay-dossier prerequisite without overclaiming CNF.

    A replay dossier is a production-path owner observation, not the
    independent expected-universe/checker result consumed by
    :func:`evaluate_cnf_projection_fact`.  A blocked dossier therefore maps
    to a public ``BLOCKED`` dependency result with its exact blocker codes.
    If the owner join later becomes complete, this adapter deliberately maps
    that state to ``NOT_COMPUTED`` until the independent checker is also
    bound.  The dossier's structural witness is evidence only and never
    substitutes for a selected-state root or a checker account.
    """

    if type(context) is not ClaimContext:
        raise PublicClaimEvaluationError(
            "CNF replay-dossier context must be exactly ClaimContext"
        )
    if type(evaluator) is not EvaluatorPolicyBinding:
        raise PublicClaimEvaluationError(
            "CNF replay-dossier evaluator must be exactly EvaluatorPolicyBinding"
        )
    if evaluator.atom is not AtomicClaimKind.PROJECTION_DERIVATION_VERIFIED:
        raise PublicClaimEvaluationError(
            "CNF replay-dossier evaluator must bind PROJECTION_DERIVATION_VERIFIED"
        )
    from lawvm.core.cnf_replay_dossier import (
        CNFReplayDossierQualification,
        CNFQualificationStatus,
    )

    if type(observation) is not CNFReplayDossierQualification:
        raise PublicClaimEvaluationError(
            "CNF replay-dossier observation must be exactly "
            "CNFReplayDossierQualification"
        )
    dossier = observation.dossier
    dossier_root_mismatches: list[str] = []
    try:
        dossier_root_current = dossier.recompute_dossier_root()
    except (AttributeError, TypeError, ValueError):
        dossier_root_current = None
    if dossier_root_current != dossier.dossier_root:
        dossier_root_mismatches.append("cnf_dossier_root_mismatch")
    try:
        qualification_root_current = observation.recompute_qualification_root()
    except (AttributeError, TypeError, ValueError):
        qualification_root_current = None
    if qualification_root_current != observation.qualification_root:
        dossier_root_mismatches.append("cnf_dossier_qualification_root_mismatch")
    bound_projection_root = context.get("projection_root")
    bound_work_id = context.get("work_id")
    bound_jurisdiction = context.get("jurisdiction")
    context_mismatches: list[str] = []
    if bound_projection_root != dossier.dossier_root:
        context_mismatches.append("cnf_dossier_projection_root_mismatch")
    dossier_work_id = dossier.context_evidence.work_id
    if dossier_work_id is None or bound_work_id != dossier_work_id:
        context_mismatches.append("cnf_dossier_work_id_mismatch")
    dossier_jurisdiction = dossier.context_evidence.jurisdiction
    if dossier_jurisdiction is None or bound_jurisdiction != dossier_jurisdiction:
        context_mismatches.append("cnf_dossier_jurisdiction_mismatch")

    dossier_evidence = (
        *evidence_roots,
        dossier.dossier_root,
        observation.qualification_root,
        dossier.materialized_ir_shape_root,
        *(item.blocker_id for item in observation.blockers),
    )
    if dossier_root_mismatches:
        return AtomicClaimResult(
            context_id=context.context_id,
            atom=evaluator.atom,
            evaluator_id=evaluator.evaluator_id,
            evaluator_contract_root=evaluator.evaluator_contract_root,
            verdict=EvaluationVerdict.INVALID,
            reason_codes=tuple(sorted(dossier_root_mismatches)),
            evidence_roots=dossier_evidence,
        )
    if context_mismatches:
        return AtomicClaimResult(
            context_id=context.context_id,
            atom=evaluator.atom,
            evaluator_id=evaluator.evaluator_id,
            evaluator_contract_root=evaluator.evaluator_contract_root,
            verdict=EvaluationVerdict.INVALID,
            reason_codes=tuple(sorted(context_mismatches)),
            evidence_roots=dossier_evidence,
        )
    if observation.status is CNFQualificationStatus.BLOCKED:
        return AtomicClaimResult(
            context_id=context.context_id,
            atom=evaluator.atom,
            evaluator_id=evaluator.evaluator_id,
            evaluator_contract_root=evaluator.evaluator_contract_root,
            verdict=EvaluationVerdict.BLOCKED,
            reason_codes=(
                "cnf_replay_dossier_blocked",
                *(item.code.value for item in observation.blockers),
            ),
            evidence_roots=dossier_evidence,
        )
    if observation.status is CNFQualificationStatus.QUALIFIED:
        return AtomicClaimResult(
            context_id=context.context_id,
            atom=evaluator.atom,
            evaluator_id=evaluator.evaluator_id,
            evaluator_contract_root=evaluator.evaluator_contract_root,
            verdict=EvaluationVerdict.NOT_COMPUTED,
            reason_codes=("cnf_independent_checker_not_bound",),
            evidence_roots=dossier_evidence,
        )
    raise PublicClaimEvaluationError(
        "CNF replay-dossier qualification status is outside the closed vocabulary"
    )


def evaluate_authority_verification_fact(
    context: ClaimContext,
    evaluator: EvaluatorPolicyBinding,
    observation: IndependentVerificationReport,
    *,
    evidence_roots: tuple[str, ...] = (),
) -> AtomicClaimResult:
    """Expose the AF0--AF2 verifier boundary without promoting its model.

    ``IndependentVerificationReport`` is a useful typed evidence owner, but
    its own contract says that it remains model-only while the canonical
    account, independent-observation, source-head, and active-admission
    owners are absent.  This adapter therefore has a deliberately asymmetric
    mapping:

    * a stale report root or a report/context mismatch is ``INVALID``;
    * every context-bound, intact report is ``BLOCKED`` and carries its exact
      AF2 status/residual codes;
    * even a directly constructed report with no residuals (and therefore a
      derived ``VERIFIED`` status) cannot become an established public atom.

    The context contract is intentionally exact.  ``subject_root`` binds the
    expected execution subject, ``transition_account_root`` binds the
    expected account scaffold, and ``transition_trace_root`` binds the
    verifier input binding.  The adapter consumes no checker prose, caller
    confidence, ``verified`` boolean, or authorization projection.
    """

    if type(context) is not ClaimContext:
        raise PublicClaimEvaluationError(
            "authority verification context must be exactly ClaimContext"
        )
    if type(evaluator) is not EvaluatorPolicyBinding:
        raise PublicClaimEvaluationError(
            "authority verification evaluator must be exactly "
            "EvaluatorPolicyBinding"
        )
    if evaluator.atom is not AtomicClaimKind.INDEPENDENT_RECONSTRUCTION_VERIFIED:
        raise PublicClaimEvaluationError(
            "authority verification evaluator must bind "
            "INDEPENDENT_RECONSTRUCTION_VERIFIED"
        )

    from lawvm.core.authority_verifier import IndependentVerificationReport

    if type(observation) is not IndependentVerificationReport:
        raise PublicClaimEvaluationError(
            "authority verification observation must be exactly "
            "IndependentVerificationReport"
        )

    report = observation
    report_evidence = (
        *evidence_roots,
        report.report_root,
        report.input_binding_root,
        report.expected_subject_root,
        report.actual_subject_root,
        report.expected_state_head_id,
        report.actual_state_head_id,
        report.expected_account_root,
        report.expected_universe_root,
        *(root for root in (report.actual_account_root,) if root is not None),
    )

    # The report root is a committed typed body.  Never expose a stale report
    # as merely a blocked model result: an intact blocker and a tampered
    # observation are distinct public evidence states.
    if report.recompute_report_root() != report.report_root:
        return AtomicClaimResult(
            context_id=context.context_id,
            atom=evaluator.atom,
            evaluator_id=evaluator.evaluator_id,
            evaluator_contract_root=evaluator.evaluator_contract_root,
            verdict=EvaluationVerdict.INVALID,
            reason_codes=("authority_report_root_mutated",),
            evidence_roots=report_evidence,
        )

    expected_context = (
        ("subject_root", report.expected_subject_root),
        ("transition_account_root", report.expected_account_root),
        ("transition_trace_root", report.input_binding_root),
    )
    context_mismatches = tuple(
        (
            f"authority_context_{key}_missing"
            if not context.has(key)
            else f"authority_context_{key}_mismatch"
        )
        for key, expected in expected_context
        if not context.has(key) or context.get(key) != expected
    )
    if context_mismatches:
        return AtomicClaimResult(
            context_id=context.context_id,
            atom=evaluator.atom,
            evaluator_id=evaluator.evaluator_id,
            evaluator_contract_root=evaluator.evaluator_contract_root,
            verdict=EvaluationVerdict.INVALID,
            reason_codes=context_mismatches,
            evidence_roots=report_evidence,
        )

    # AF0--AF2's report status is diagnostic evidence only.  In particular,
    # do not map ``VERIFIED`` to ESTABLISHED: a directly constructed empty
    # residual report must remain blocked by the owner frontier as well.
    reason_codes = tuple(
        sorted(
            {
                "authority_af2_model_only",
                f"authority_verification_status_{report.status.value.lower()}",
                *(residual.code.value.lower() for residual in report.residuals),
            }
        )
    )
    return AtomicClaimResult(
        context_id=context.context_id,
        atom=evaluator.atom,
        evaluator_id=evaluator.evaluator_id,
        evaluator_contract_root=evaluator.evaluator_contract_root,
        verdict=EvaluationVerdict.BLOCKED,
        reason_codes=reason_codes,
        evidence_roots=report_evidence,
    )


def evaluation_report(
    manifest: ClaimSurfaceManifest,
    context: ClaimContext,
    policy: PublicClaimPolicy,
    rows: tuple[PublicClaimEvaluation, ...],
    rejections: tuple[PublicClaimEvaluationRejection, ...] = (),
) -> PublicClaimEvaluationReport:
    """Construct a conserving report over the exact declaration manifest.

    The lower-level report carrier is intentionally manifest-root bound rather
    than coupled to a declaration object.  This canonical constructor is the
    seam that does have the declaration available, so it must account for every
    declared claim exactly once: either as one evaluation row or as one or more
    typed rejection records.  Unknown, missing, overlapping, or stale-body
    entries are rejected before a report root can be treated as a report of the
    manifest.  No result or rejection is promoted to authority by this check.
    """

    if type(manifest) is not ClaimSurfaceManifest:
        raise PublicClaimEvaluationError(
            "evaluation_report.manifest must be exactly ClaimSurfaceManifest"
        )
    if type(context) is not ClaimContext:
        raise PublicClaimEvaluationError(
            "evaluation_report.context must be exactly ClaimContext"
        )
    if type(policy) is not PublicClaimPolicy:
        raise PublicClaimEvaluationError(
            "evaluation_report.policy must be exactly PublicClaimPolicy"
        )
    if type(rows) is not tuple or not all(type(row) is PublicClaimEvaluation for row in rows):
        raise PublicClaimEvaluationError(
            "evaluation_report.rows must be exactly tuple[PublicClaimEvaluation, ...]"
        )
    if type(rejections) is not tuple or not all(
        type(rejection) is PublicClaimEvaluationRejection for rejection in rejections
    ):
        raise PublicClaimEvaluationError(
            "evaluation_report.rejections must be exactly "
            "tuple[PublicClaimEvaluationRejection, ...]"
        )

    declared = {claim.claim_id: claim.claim_body_hash for claim in manifest.claims}
    row_claim_ids = {row.claim_id for row in rows}
    rejection_claim_ids = {rejection.claim_id for rejection in rejections}
    unknown_claim_ids = (row_claim_ids | rejection_claim_ids) - declared.keys()
    missing_claim_ids = declared.keys() - (row_claim_ids | rejection_claim_ids)
    overlapping_claim_ids = row_claim_ids & rejection_claim_ids
    stale_body_claim_ids = {
        row.claim_id
        for row in rows
        if declared.get(row.claim_id) != row.claim_body_hash
    }
    if (
        unknown_claim_ids
        or missing_claim_ids
        or overlapping_claim_ids
        or stale_body_claim_ids
    ):
        details = (
            f"unknown={tuple(sorted(unknown_claim_ids))!r}; "
            f"missing={tuple(sorted(missing_claim_ids))!r}; "
            f"row_and_rejection={tuple(sorted(overlapping_claim_ids))!r}; "
            f"stale_body={tuple(sorted(stale_body_claim_ids))!r}"
        )
        raise PublicClaimEvaluationError(
            f"{ClaimIssueCode.REPORT_CLAIM_ACCOUNTING_MISMATCH.value}: " + details
        )

    return PublicClaimEvaluationReport(
        manifest_root=manifest.manifest_root,
        context_id=context.context_id,
        policy_root=policy.policy_root,
        rows=rows,
        rejections=rejections,
    )


def rebuild_public_claim_evaluation_report(
    report: PublicClaimEvaluationReport,
    *,
    manifest: ClaimSurfaceManifest | None = None,
    context: ClaimContext | None = None,
    policy: PublicClaimPolicy | None = None,
) -> PublicClaimEvaluationRebuild:
    """Rebuild a report from committed typed rows and check its bindings.

    The function is intentionally narrow: it never evaluates a claim and it
    never consults checker prose/top-line values.  Optional owner carriers
    make declaration/context/policy binding checkable without requiring a
    universal mega-context for every report consumer.
    """

    if type(report) is not PublicClaimEvaluationReport:
        raise PublicClaimEvaluationError("report must be exactly PublicClaimEvaluationReport")
    rebuilt = PublicClaimEvaluationReport(
        manifest_root=report.manifest_root,
        context_id=report.context_id,
        policy_root=report.policy_root,
        rows=report.rows,
        rejections=report.rejections,
    )
    issues: list[ClaimIssue] = []
    if report.report_root != rebuilt.report_root:
        issues.append(
            ClaimIssue(
                ClaimIssueCode.REPORT_ROOT_MISMATCH,
                report.report_root,
                "report_root does not rederive from the committed report rows",
            )
        )
    if manifest is not None:
        if report.manifest_root != manifest.manifest_root:
            issues.append(
                ClaimIssue(
                    ClaimIssueCode.REPORT_MANIFEST_MISMATCH,
                    report.manifest_root,
                    "report manifest root differs from the supplied declaration manifest",
                )
            )
        declared = set(manifest.claim_ids)
        for row in report.rows:
            if row.claim_id not in declared:
                issues.append(
                    ClaimIssue(
                        ClaimIssueCode.UNKNOWN_CLAIM,
                        row.claim_id,
                        "report row is not declared by the supplied ClaimSurfaceManifest",
                    )
                )
        for rejection in report.rejections:
            if rejection.claim_id not in declared:
                issues.append(
                    ClaimIssue(
                        ClaimIssueCode.UNKNOWN_CLAIM,
                        rejection.claim_id,
                        "report rejection is not declared by the supplied ClaimSurfaceManifest",
                    )
                )
    if context is not None and report.context_id != context.context_id:
        issues.append(
            ClaimIssue(
                ClaimIssueCode.REPORT_CONTEXT_MISMATCH,
                report.context_id,
                "report context id differs from the supplied ClaimContext",
            )
        )
    if policy is not None and report.policy_root != policy.policy_root:
        issues.append(
            ClaimIssue(
                ClaimIssueCode.REPORT_POLICY_MISMATCH,
                report.policy_root,
                "report policy root differs from the supplied PublicClaimPolicy",
            )
        )
    return PublicClaimEvaluationRebuild(
        source_report_root=report.report_root,
        rebuilt_report=rebuilt,
        issues=tuple(issues),
    )


def claim_evaluation_report_root(report: PublicClaimEvaluationReport) -> str:
    """Named helper for callers that need only the committed report root."""

    return report.report_root


__all__ = [
    "AtomicAssessment",
    "AtomicClaimKind",
    "AtomicClaimResult",
    "AtomicVerdict",
    "ClaimContext",
    "ClaimContextKind",
    "ClaimIssue",
    "ClaimIssueCode",
    "ClaimSpec",
    "ClaimSurfaceManifest",
    "ClaimVerdict",
    "ContextBinding",
    "ContextKind",
    "EvaluationVerdict",
    "FOUNDATION_SUPPORTED_ATOMS",
    "EvaluatorPolicyBinding",
    "EvaluatorTrust",
    "LifecycleStatus",
    "PublicClaimEvaluation",
    "PublicClaimEvaluationError",
    "PublicClaimEvaluationRejection",
    "PublicClaimEvaluationReport",
    "PublicClaimEvaluationRebuild",
    "PublicClaimEvaluationRow",
    "PublicClaimLifecycleStatus",
    "PublicClaimPolicy",
    "PublicClaimResult",
    "PublicClaimRule",
    "PublicClaimVerdict",
    "ResultLifecycle",
    "RootEqualityObservation",
    "SourceAvailabilityObservation",
    "SourceAvailabilityStatus",
    "assess_atom",
    "claim_evaluation_report_root",
    "evaluate_artifact_integrity_fact",
    "evaluate_authority_verification_fact",
    "evaluate_cnf_projection_fact",
    "evaluate_cnf_replay_dossier_fact",
    "evaluate_claim",
    "evaluate_manifest_root_fact",
    "evaluate_source_availability_fact",
    "evaluation_report",
    "rebuild_public_claim_evaluation_report",
    "manifest_rules",
    "rule_for_claim",
]
