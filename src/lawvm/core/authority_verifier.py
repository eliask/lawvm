"""Authority/finality shadow-comparator scaffold (model-only).

This module owns one deliberately small seam: a structural, non-authorising
comparison over a transition's supplied subject/state coordinates and generic
account observations.  It is **not** an independently qualified transition
account, verifier, permit, lease, state store, commit path, or public
finality/reliance schema.  Its unconditional, separately typed ``UNSUPPORTED``
prerequisite residuals keep the model from being promoted to authority until
the canonical transition-account, independent observation, dependency-head,
verifier-policy, and trusted-kernel owners exist.

The earlier exact-head/generation CAS, durable history publication, typed
stale-head, and crash-recovery model is banked in
``tests/fixtures/legal_state_commit_model``. Its tests exercise model helpers
over the maintained ``SemanticStreamStore`` substrate, but no maintained
production namespace-commit owner or production consumer is bound. This
scaffold must not grow a second commit path, mint portable execution
authorization, or treat a model report as current reliance.

The producer's account root is never accepted as the actual account.  The
shadow comparator reconstructs an observation account from
:class:`PrimitiveAccountObservation` values and computes diagnostic roots.  An
expected account may be supplied as a typed *scaffold* value, but it is not the
canonical account owner.  A report emitted by
:class:`IndependentTransitionVerifier` can never be ``VERIFIED``: it always
retains a blocking ``CANONICAL_ACCOUNT_OWNER_UNBOUND`` residual.  A policy
assessment is a separate evidence object, and its
:class:`~lawvm.core.execution_authorization.ExecutionAuthorization` projection
is permanently non-granting.  Only the explicit adapter to the existing
ephemeral apply-seam decision carrier can produce a phase-local decision; no
portable or reusable capability is created here.

The hard ``authorizes_mutation`` / ``replay_authorized`` constants keep this
scaffold from authorizing mutation. Admission remains blocked: the scaffold is
observation-only until a canonical-account adapter, independent verifier
identity/policy owner, and active-apply binding are ratified. Production
reservation consumption and namespace-store wiring, public finality, and
current reliance remain intentionally unbound here. The banked mechanism
model is evidence only; it is not a maintained production store owner or
qualification.

Scaffold controls: stop if a consumer asks this module to qualify an account,
mint an admission, or define a second account grammar; bank its adversarial
vectors for parity against the canonical owner; delete or privatize the
generic account carriers when that owner arrives.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, TypeVar

from lawvm.core.apply_seam import (
    PhaseLocalAdmissionDecision,
    PhaseLocalAdmissionRequest,
)
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.promotion_chain_carriers.hashing import is_content_hash
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.substrate.canonical_json import (
    JsonValue,
    canonical_json_bytes,
    nfc,
    semantic_hash,
)
from lawvm.substrate.roots import leaf_hash, map_root, seq_root, set_root

__all__ = [
    "ACCOUNT_CATEGORIES_SUPPORTED",
    "ACCOUNT_DISPOSITION_VALUES",
    "AUTHORITY_FOUNDATION_PROTOCOL_ID",
    "AUTHORITY_POLICY_QUALIFICATION_RULE_ID",
    "AuthorityAdmissionIssueCode",
    "AuthorityAdmissionRequest",
    "AuthorityAdmissionStatus",
    "AuthorityPolicy",
    "AuthorityPolicyQualification",
    "AuthorityPolicyQualificationIssueCode",
    "AuthorityPolicyQualificationResidual",
    "AuthorityPolicyQualificationStatus",
    "AuthorityPolicyAssessment",
    "AuthorityPolicyAssessmentIssueCode",
    "AuthorityPolicyAssessmentStatus",
    "AuthorityAuthorizationProjection",
    "AdmissionResidual",
    "AccountDisposition",
    "AccountLeaf",
    "ExactStateSnapshot",
    "ExpectedTransitionAccount",
    "IndependentTransitionVerifier",
    "IndependentVerifierInput",
    "IndependentVerificationReport",
    "PrimitiveAccountObservation",
    "PolicyAssessmentResidual",
    "SubjectSnapshot",
    "VerificationResidual",
    "VerificationIssueCode",
    "VerificationStatus",
    "assess_verification",
    "build_execution_authorization_projection",
    "evaluate_authority_admission",
    "qualify_authority_policy",
    "to_phase_local_admission_decision",
]


AUTHORITY_FOUNDATION_PROTOCOL_ID = (
    "lawvm.authority.independent_verifier.model.af2"
)
AUTHORITY_POLICY_QUALIFICATION_RULE_ID = (
    "lawvm.authority.policy_qualification.shape.af2"
)
_ACCOUNT_LEAF_DOMAIN = "lawvm.authority.transition_account_leaf.model.af1"
_ACCOUNT_ROOT_DOMAIN = "lawvm.authority.transition_account.model.af1"
_ACCOUNT_UNIVERSE_DOMAIN = "lawvm.authority.transition_account_universe.model.af1"
_SUBJECT_ROOT_DOMAIN = "lawvm.authority.subject.model.af1"
_STATE_ROOT_DOMAIN = "lawvm.authority.state.model.af1"
_STATE_HEAD_DOMAIN = "lawvm.authority.state_head.model.af1"
_INPUT_BINDING_DOMAIN = "lawvm.authority.verifier_input.model.af2"
_REPORT_DOMAIN = "lawvm.authority.verification_report.model.af2"
_POLICY_DOMAIN = "lawvm.authority.policy.model.af2"
_POLICY_QUALIFICATION_DOMAIN = "lawvm.authority.policy_qualification.model.af2"
_ASSESSMENT_DOMAIN = "lawvm.authority.policy_assessment.model.af2"
_ADMISSION_REQUEST_DOMAIN = "lawvm.authority.admission_request.model.af2"
_ADMISSION_DECISION_DOMAIN = "lawvm.authority.phase_local_admission_decision.model.af2"
_PROJECTION_RULE_ID = "lawvm.authority.execution_authorization_projection.af2"
_ADMISSION_RULE_ID = "lawvm.authority.phase_local_admission.exact_context.af2"

_MAX_TEXT = 400
_MAX_ITEMS = 100_000


class VerificationStatus(StrEnum):
    """Total, non-authorising independent-verifier outcomes."""

    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"
    UNSUPPORTED = "UNSUPPORTED"
    UNCHECKABLE = "UNCHECKABLE"


class VerificationIssueCode(StrEnum):
    """Blocking residual vocabulary owned by the independent verifier."""

    INPUT_SHAPE_INVALID = "INPUT_SHAPE_INVALID"
    EXPECTED_ACCOUNT_MISSING = "EXPECTED_ACCOUNT_MISSING"
    ACTUAL_ACCOUNT_MISSING = "ACTUAL_ACCOUNT_MISSING"
    EXPECTED_UNIVERSE_EMPTY = "EXPECTED_UNIVERSE_EMPTY"
    EXPECTED_UNIVERSE_MISMATCH = "EXPECTED_UNIVERSE_MISMATCH"
    DUPLICATE_OBSERVATION = "DUPLICATE_OBSERVATION"
    UNSUPPORTED_ACCOUNT_CATEGORY = "UNSUPPORTED_ACCOUNT_CATEGORY"
    ACCOUNT_GAP = "ACCOUNT_GAP"
    ACCOUNT_MISMATCH = "ACCOUNT_MISMATCH"
    EXPECTED_ACCOUNT_ROOT_MUTATED = "EXPECTED_ACCOUNT_ROOT_MUTATED"
    EXPECTED_ACCOUNT_UNIVERSE_ROOT_MUTATED = (
        "EXPECTED_ACCOUNT_UNIVERSE_ROOT_MUTATED"
    )
    EXPECTED_ACCOUNT_LEAF_ROOT_MUTATED = "EXPECTED_ACCOUNT_LEAF_ROOT_MUTATED"
    SUBJECT_ROOT_MUTATED = "SUBJECT_ROOT_MUTATED"
    SUBJECT_MISMATCH = "SUBJECT_MISMATCH"
    STATE_ROOT_MUTATED = "STATE_ROOT_MUTATED"
    STATE_NAMESPACE_MISMATCH = "STATE_NAMESPACE_MISMATCH"
    STATE_GENERATION_MISMATCH = "STATE_GENERATION_MISMATCH"
    STATE_PARENT_MISMATCH = "STATE_PARENT_MISMATCH"
    STATE_ROOT_MISMATCH = "STATE_ROOT_MISMATCH"
    NOOP_WITNESS_MISSING = "NOOP_WITNESS_MISSING"
    TOMBSTONE_WITNESS_MISSING = "TOMBSTONE_WITNESS_MISSING"
    PROTOCOL_MISMATCH = "PROTOCOL_MISMATCH"
    CANONICAL_PROPOSAL_ROOT_OWNER_UNBOUND = (
        "CANONICAL_PROPOSAL_ROOT_OWNER_UNBOUND"
    )
    EXECUTION_SUBJECT_OWNER_UNBOUND = "EXECUTION_SUBJECT_OWNER_UNBOUND"
    INDEPENDENT_BEFORE_STATE_OWNER_UNBOUND = (
        "INDEPENDENT_BEFORE_STATE_OWNER_UNBOUND"
    )
    CANONICAL_OPERATION_ACCOUNT_ADAPTER_UNBOUND = (
        "CANONICAL_OPERATION_ACCOUNT_ADAPTER_UNBOUND"
    )
    NEUTRAL_ACCOUNT_SCHEMA_UNRATIFIED = "NEUTRAL_ACCOUNT_SCHEMA_UNRATIFIED"
    INDEPENDENT_ACTUAL_ACCOUNT_OWNER_UNBOUND = (
        "INDEPENDENT_ACTUAL_ACCOUNT_OWNER_UNBOUND"
    )
    SOURCE_DEPENDENCY_CONTEXT_UNBOUND = (
        "SOURCE_DEPENDENCY_CONTEXT_UNBOUND"
    )
    SOURCE_ACCOUNT_ADMISSION_CONTEXT_UNQUALIFIED = (
        "SOURCE_ACCOUNT_ADMISSION_CONTEXT_UNQUALIFIED"
    )
    QUALIFICATION_MATRIX_INCOMPLETE = "QUALIFICATION_MATRIX_INCOMPLETE"
    CANONICAL_ACCOUNT_OWNER_UNBOUND = "CANONICAL_ACCOUNT_OWNER_UNBOUND"


class AccountDisposition(StrEnum):
    """Disposition carried by one account leaf/observation."""

    APPLIED = "applied"
    DECLARED_NOOP = "declared_noop"
    TOMBSTONE = "tombstone"
    REJECTED = "rejected"
    RESIDUAL = "residual"


ACCOUNT_DISPOSITION_VALUES = frozenset(item.value for item in AccountDisposition)

# These are the only account categories this small qualification profile can
# independently reconstruct.  Other categories remain typed residuals, rather
# than being silently treated as writes.
ACCOUNT_CATEGORIES_SUPPORTED = frozenset(
    {
        "operation",
        "write_receipt",
        "observed_write",
        "mutation_boundary",
        "coverage",
        "declared_noop",
        "tombstone",
        "rejected",
    }
)


class AuthorityPolicyAssessmentStatus(StrEnum):
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    UNCHECKABLE = "UNCHECKABLE"


class AuthorityPolicyQualificationStatus(StrEnum):
    """Structural policy-contract outcomes, never acceptance outcomes.

    ``STRUCTURALLY_VALID`` only means that this model can check the closed
    policy shape and its exact verifier/protocol coordinates.  It does not
    establish a deployment owner, trusted implementation registry, or an
    accepted policy for a kernel.
    """

    STRUCTURALLY_VALID = "STRUCTURALLY_VALID"
    BLOCKED = "BLOCKED"


class AuthorityPolicyQualificationIssueCode(StrEnum):
    """Typed policy-contract blockers owned by the AF2 model seam."""

    POLICY_SHAPE_INVALID = "POLICY_SHAPE_INVALID"
    POLICY_ROOT_MUTATED = "POLICY_ROOT_MUTATED"
    PROTOCOL_SET_NOT_CANONICAL = "PROTOCOL_SET_NOT_CANONICAL"
    VERIFIER_SET_DUPLICATED = "VERIFIER_SET_DUPLICATED"
    PROTOCOL_SET_DUPLICATED = "PROTOCOL_SET_DUPLICATED"
    VERIFIER_NOT_TRUSTED = "VERIFIER_NOT_TRUSTED"
    PROTOCOL_NOT_TRUSTED = "PROTOCOL_NOT_TRUSTED"


class AuthorityPolicyAssessmentIssueCode(StrEnum):
    REPORT_TAMPERED = "REPORT_TAMPERED"
    REPORT_BINDING_MISMATCH = "REPORT_BINDING_MISMATCH"
    VERIFICATION_NOT_VERIFIED = "VERIFICATION_NOT_VERIFIED"
    VERIFIER_NOT_TRUSTED = "VERIFIER_NOT_TRUSTED"
    PROTOCOL_NOT_TRUSTED = "PROTOCOL_NOT_TRUSTED"
    POLICY_ROOT_MUTATED = "POLICY_ROOT_MUTATED"
    POLICY_CONTRACT_UNQUALIFIED = "POLICY_CONTRACT_UNQUALIFIED"
    POLICY_OWNER_UNBOUND = "POLICY_OWNER_UNBOUND"


class AuthorityAdmissionStatus(StrEnum):
    ADMITTED = "ADMITTED"
    REJECTED = "REJECTED"
    UNCHECKABLE = "UNCHECKABLE"


class AuthorityAdmissionIssueCode(StrEnum):
    INPUT_RECHECK_FAILED = "INPUT_RECHECK_FAILED"
    REPORT_REPLACED = "REPORT_REPLACED"
    ASSESSMENT_REPLACED = "ASSESSMENT_REPLACED"
    AUTHORIZATION_PROJECTION_MISMATCH = "AUTHORIZATION_PROJECTION_MISMATCH"
    EXACT_SUBJECT_REQUIRED = "EXACT_SUBJECT_REQUIRED"
    EXACT_STATE_REQUIRED = "EXACT_STATE_REQUIRED"
    POLICY_ASSESSMENT_REQUIRED = "POLICY_ASSESSMENT_REQUIRED"
    VERIFIER_POLICY_OWNER_UNBOUND = "VERIFIER_POLICY_OWNER_UNBOUND"
    ACTIVE_APPLY_TRANSACTION_OWNER_UNBOUND = (
        "ACTIVE_APPLY_TRANSACTION_OWNER_UNBOUND"
    )
    CALLER_ADMISSION_CALLBACK_FORBIDDEN = "CALLER_ADMISSION_CALLBACK_FORBIDDEN"
    PORTABLE_AUTHORIZATION_CARRIER_FORBIDDEN = (
        "PORTABLE_AUTHORIZATION_CARRIER_FORBIDDEN"
    )
    TRUSTED_KERNEL_OWNER_UNRATIFIED = "TRUSTED_KERNEL_OWNER_UNRATIFIED"
    EXACT_HEAD_GENERATION_CAS_OWNER_UNBOUND = (
        "EXACT_HEAD_GENERATION_CAS_OWNER_UNBOUND"
    )
    NAMESPACE_ISOLATION_UNPROVED = "NAMESPACE_ISOLATION_UNPROVED"
    DURABLE_NAMESPACE_STORE_UNBOUND = "DURABLE_NAMESPACE_STORE_UNBOUND"
    CRASH_RECOVERY_CONTRACT_UNPROVED = "CRASH_RECOVERY_CONTRACT_UNPROVED"
    CURRENT_DEPENDENCY_RECHECK_OWNER_UNBOUND = (
        "CURRENT_DEPENDENCY_RECHECK_OWNER_UNBOUND"
    )
    HISTORY_RELIANCE_OWNER_UNBOUND = "HISTORY_RELIANCE_OWNER_UNBOUND"
    MODEL_ONLY_BRIDGE_BLOCKED = "MODEL_ONLY_BRIDGE_BLOCKED"


def _text(value, field_name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str")
    if value != nfc(value) or value != value.strip():
        raise ValueError(f"{field_name} must be stripped NFC text")
    if len(value) > _MAX_TEXT:
        raise ValueError(f"{field_name} exceeds {_MAX_TEXT} characters")
    if not allow_empty and not value:
        raise ValueError(f"{field_name} is required")
    return value


def _hash(value, field_name: str) -> str:
    text = _text(value, field_name)
    if not is_content_hash(text):
        raise ValueError(f"{field_name} must be a lowercase sha256 content hash")
    return text


def _token(value, field_name: str) -> str:
    text = _text(value, field_name)
    if any(char.isspace() for char in text):
        raise ValueError(f"{field_name} must not contain whitespace")
    return text


def _json_hash(value: JsonValue, field_name: str) -> str:
    try:
        canonical_json_bytes(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} is not canonical JSON evidence") from exc
    return semantic_hash(value)


def _tuple_of_exact_strings(value, field_name: str) -> tuple[str, ...]:
    if type(value) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple[str, ...]")
    if len(value) > _MAX_ITEMS:
        raise ValueError(f"{field_name} exceeds {_MAX_ITEMS} members")
    return tuple(_text(item, f"{field_name}[{index}]") for index, item in enumerate(value))


def _tuple_of_hashes(value, field_name: str) -> tuple[str, ...]:
    if type(value) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple[str, ...]")
    if len(value) > _MAX_ITEMS:
        raise ValueError(f"{field_name} exceeds {_MAX_ITEMS} members")
    return tuple(_hash(item, f"{field_name}[{index}]") for index, item in enumerate(value))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AccountLeaf:
    """One semantic account leaf, with its root derived locally.

    ``witness`` is observation-side evidence and intentionally does not enter
    the semantic leaf root.  This lets an independently observed write carry a
    source receipt without making producer-specific provenance part of account
    equality.  A missing no-op/tombstone witness is nevertheless a blocking
    verifier residual.
    """

    category: str
    key: str
    value_hash: str
    disposition: AccountDisposition = AccountDisposition.APPLIED
    ordinal: int = 0
    witness: str = ""
    leaf_hash: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        category = _token(self.category, "category")
        key = _token(self.key, "key")
        value_hash = _hash(self.value_hash, "value_hash")
        if type(self.disposition) is not AccountDisposition:
            raise TypeError("disposition must be exactly AccountDisposition")
        if type(self.ordinal) is not int or self.ordinal < 0:
            raise ValueError("ordinal must be a non-negative exact int")
        witness = _text(self.witness, "witness", allow_empty=True)
        object.__setattr__(self, "category", category)
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "value_hash", value_hash)
        object.__setattr__(self, "witness", witness)
        object.__setattr__(self, "leaf_hash", self.recompute_leaf_hash())

    def _body(self) -> dict[str, JsonValue]:
        return {
            "category": self.category,
            "key": self.key,
            "value_hash": self.value_hash,
            "disposition": self.disposition.value,
            "ordinal": self.ordinal,
        }

    def recompute_leaf_hash(self) -> str:
        return leaf_hash(_ACCOUNT_LEAF_DOMAIN, self._body())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PrimitiveAccountObservation:
    """A primitive, independently owned observation used to rebuild actual state.

    There is deliberately no ``account_root`` or ``actual_root`` field.  The
    verifier derives a leaf from this primitive and folds all leaves itself.
    ``source_id`` and ``witness`` identify the observation/evidence binding but
    are not semantic account content.  They are committed to
    ``observation_id``/the input binding so evidence replacement cannot be
    hidden behind an unchanged account leaf.
    """

    category: str
    key: str
    value: JsonValue
    source_id: str
    disposition: AccountDisposition = AccountDisposition.APPLIED
    ordinal: int = 0
    witness: str = ""
    observation_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        category = _token(self.category, "category")
        key = _token(self.key, "key")
        source_id = _token(self.source_id, "source_id")
        if type(self.disposition) is not AccountDisposition:
            raise TypeError("disposition must be exactly AccountDisposition")
        if type(self.ordinal) is not int or self.ordinal < 0:
            raise ValueError("ordinal must be a non-negative exact int")
        witness = _text(self.witness, "witness", allow_empty=True)
        value_hash = _json_hash(self.value, "account_observation")
        object.__setattr__(self, "category", category)
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "source_id", source_id)
        object.__setattr__(self, "witness", witness)
        object.__setattr__(
            self,
            "observation_id",
            leaf_hash(
                "lawvm.authority.account_observation.model.af1",
                {
                    "category": category,
                    "key": key,
                    "value_hash": value_hash,
                    "source_id": source_id,
                    "disposition": self.disposition.value,
                    "ordinal": self.ordinal,
                    "witness": witness,
                },
            ),
        )

    @property
    def value_hash(self) -> str:
        return _json_hash(self.value, "account_observation")

    def recompute_observation_id(self) -> str:
        """Recompute the identity after an adversarial nested-value mutation."""

        return leaf_hash(
            "lawvm.authority.account_observation.model.af1",
            {
                "category": self.category,
                "key": self.key,
                "value_hash": self.value_hash,
                "source_id": self.source_id,
                "disposition": self.disposition.value,
                "ordinal": self.ordinal,
                "witness": self.witness,
            },
        )

    def to_account_leaf(self) -> AccountLeaf:
        return AccountLeaf(
            category=self.category,
            key=self.key,
            value_hash=self.value_hash,
            disposition=self.disposition,
            ordinal=self.ordinal,
            witness=self.witness,
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExpectedTransitionAccount:
    """Typed expected account; root is always recomputed from its leaves.

    This is an expected value, not a validation result.  No caller-provided
    root is accepted by the constructor.  The cached root is retained only as
    a tamper-evident optimization and is checked by every verifier boundary.
    """

    leaves: tuple[AccountLeaf, ...]
    account_root: str = field(init=False)
    universe_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.leaves) is not tuple:
            raise TypeError("leaves must be exactly tuple[AccountLeaf, ...]")
        if len(self.leaves) > _MAX_ITEMS:
            raise ValueError(f"leaves exceeds {_MAX_ITEMS} members")
        if any(type(leaf) is not AccountLeaf for leaf in self.leaves):
            raise TypeError("leaves must contain exactly AccountLeaf values")
        keys = [(leaf.category, leaf.key) for leaf in self.leaves]
        if len(keys) != len(set(keys)):
            raise ValueError("expected account leaves must have unique category/key keys")
        object.__setattr__(self, "account_root", self.recompute_root())
        object.__setattr__(self, "universe_root", self.recompute_universe_root())

    def recompute_root(self) -> str:
        return seq_root(
            _ACCOUNT_ROOT_DOMAIN,
            [leaf.recompute_leaf_hash() for leaf in self.leaves],
        )

    def recompute_universe_root(self) -> str:
        keys = [leaf_hash(_ACCOUNT_UNIVERSE_DOMAIN, [leaf.category, leaf.key]) for leaf in self.leaves]
        return set_root(_ACCOUNT_UNIVERSE_DOMAIN, keys)

    def leaf_by_key(self) -> dict[tuple[str, str], AccountLeaf]:
        return {(leaf.category, leaf.key): leaf for leaf in self.leaves}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SubjectSnapshot:
    """Exact execution-subject snapshot with a derived root."""

    subject_id: str
    member_ids: tuple[str, ...]
    subject_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        subject_id = _token(self.subject_id, "subject_id")
        members = _tuple_of_exact_strings(self.member_ids, "member_ids")
        if not members:
            raise ValueError("member_ids must not be empty")
        if len(members) != len(set(members)):
            raise ValueError("member_ids must be distinct")
        object.__setattr__(self, "subject_id", subject_id)
        object.__setattr__(self, "member_ids", members)
        object.__setattr__(self, "subject_root", self.recompute_root())

    def recompute_root(self) -> str:
        return leaf_hash(
            _SUBJECT_ROOT_DOMAIN,
            {"subject_id": self.subject_id, "member_ids": list(self.member_ids)},
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExactStateSnapshot:
    """Exact state/head coordinate used for ABA-safe verification.

    The state root is derived from primitive keyed state units.  Generation and
    parent head are included in ``head_id``; equal state roots at different
    generations therefore remain distinct.
    """

    namespace_id: str
    generation: int
    state_units: tuple[tuple[str, str], ...]
    parent_head_id: str = ""
    parent_commit_id: str = ""
    state_root: str = field(init=False)
    head_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        namespace_id = _token(self.namespace_id, "namespace_id")
        if type(self.generation) is not int or self.generation < 0:
            raise ValueError("generation must be a non-negative exact int")
        if type(self.state_units) is not tuple:
            raise TypeError("state_units must be exactly tuple[(str, str), ...]")
        if len(self.state_units) > _MAX_ITEMS:
            raise ValueError(f"state_units exceeds {_MAX_ITEMS} members")
        normalized: list[tuple[str, str]] = []
        for index, unit in enumerate(self.state_units):
            if type(unit) is not tuple or len(unit) != 2:
                raise TypeError(f"state_units[{index}] must be a (key, value_hash) pair")
            key = _token(unit[0], f"state_units[{index}].key")
            value_hash = _hash(unit[1], f"state_units[{index}].value_hash")
            normalized.append((key, value_hash))
        if len(normalized) != len({key for key, _ in normalized}):
            raise ValueError("state_units keys must be unique")
        parent_head_id = _text(self.parent_head_id, "parent_head_id", allow_empty=True)
        parent_commit_id = _text(self.parent_commit_id, "parent_commit_id", allow_empty=True)
        if self.generation == 0 and (parent_head_id or parent_commit_id):
            raise ValueError("generation zero cannot carry a parent")
        if self.generation > 0 and not parent_head_id:
            raise ValueError("non-genesis state requires parent_head_id")
        if parent_head_id:
            _hash(parent_head_id, "parent_head_id")
        object.__setattr__(self, "namespace_id", namespace_id)
        object.__setattr__(self, "state_units", tuple(normalized))
        object.__setattr__(self, "parent_head_id", parent_head_id)
        object.__setattr__(self, "parent_commit_id", parent_commit_id)
        object.__setattr__(self, "state_root", self.recompute_state_root())
        object.__setattr__(self, "head_id", self.recompute_head_id())

    def recompute_state_root(self) -> str:
        return map_root(_STATE_ROOT_DOMAIN, dict(self.state_units))

    def _head_body(self) -> dict[str, JsonValue]:
        return {
            "namespace_id": self.namespace_id,
            "generation": self.generation,
            "state_root": self.recompute_state_root(),
            "parent_head_id": self.parent_head_id,
            "parent_commit_id": self.parent_commit_id,
        }

    def recompute_head_id(self) -> str:
        return leaf_hash(_STATE_HEAD_DOMAIN, self._head_body())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IndependentVerifierInput:
    """All exact-context inputs to one independent check.

    ``actual_observations`` is the only actual-account input.  In particular,
    this type has no actual account root, ``valid`` bit, confidence, or
    caller-supplied authorization field.
    """

    proposal_id: str
    verifier_id: str
    protocol_id: str
    expected_subject: SubjectSnapshot
    actual_subject: SubjectSnapshot
    expected_state: ExactStateSnapshot
    actual_state: ExactStateSnapshot
    expected_account: ExpectedTransitionAccount
    actual_observations: tuple[PrimitiveAccountObservation, ...]
    input_binding_root: str = field(init=False)

    model_only: ClassVar[bool] = True
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        proposal_id = _token(self.proposal_id, "proposal_id")
        verifier_id = _token(self.verifier_id, "verifier_id")
        protocol_id = _token(self.protocol_id, "protocol_id")
        for field_name, value, expected in (
            ("expected_subject", self.expected_subject, SubjectSnapshot),
            ("actual_subject", self.actual_subject, SubjectSnapshot),
            ("expected_state", self.expected_state, ExactStateSnapshot),
            ("actual_state", self.actual_state, ExactStateSnapshot),
            ("expected_account", self.expected_account, ExpectedTransitionAccount),
        ):
            if type(value) is not expected:
                raise TypeError(f"{field_name} must be exactly {expected.__name__}")
        if type(self.actual_observations) is not tuple:
            raise TypeError("actual_observations must be exactly tuple")
        if len(self.actual_observations) > _MAX_ITEMS:
            raise ValueError(f"actual_observations exceeds {_MAX_ITEMS} members")
        if any(type(item) is not PrimitiveAccountObservation for item in self.actual_observations):
            raise TypeError("actual_observations must contain PrimitiveAccountObservation values")
        object.__setattr__(self, "proposal_id", proposal_id)
        object.__setattr__(self, "verifier_id", verifier_id)
        object.__setattr__(self, "protocol_id", protocol_id)
        object.__setattr__(self, "input_binding_root", self.recompute_binding_root())

    def recompute_binding_root(self) -> str:
        return leaf_hash(
            _INPUT_BINDING_DOMAIN,
            {
                "proposal_id": self.proposal_id,
                "verifier_id": self.verifier_id,
                "protocol_id": self.protocol_id,
                "expected_subject_root": self.expected_subject.recompute_root(),
                "actual_subject_root": self.actual_subject.recompute_root(),
                "expected_state_head_id": self.expected_state.recompute_head_id(),
                "actual_state_head_id": self.actual_state.recompute_head_id(),
                "expected_account_root": self.expected_account.recompute_root(),
                "observation_ids": [
                    item.recompute_observation_id() for item in self.actual_observations
                ],
            },
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class VerificationResidual:
    code: VerificationIssueCode
    detail: str
    blocking: bool = True

    def __post_init__(self) -> None:
        if type(self.code) is not VerificationIssueCode:
            raise TypeError("verification residual code must be exact VerificationIssueCode")
        _text(self.detail, "verification residual detail")
        if type(self.blocking) is not bool:
            raise TypeError("verification residual blocking must be bool")
        if not self.blocking:
            raise ValueError("AF1/AF2 verification residuals are always blocking")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IndependentVerificationReport:
    """Independent-verifier report.  ``status`` is derived, never caller-set."""

    proposal_id: str
    input_binding_root: str
    protocol_id: str
    verifier_id: str
    expected_subject_root: str
    actual_subject_root: str
    expected_state_head_id: str
    actual_state_head_id: str
    expected_account_root: str
    actual_account_root: str | None
    expected_universe_root: str
    residuals: tuple[VerificationResidual, ...]
    status: VerificationStatus = field(init=False)
    report_root: str = field(init=False)

    model_only: ClassVar[bool] = True
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _token(self.proposal_id, "proposal_id")
        _hash(self.input_binding_root, "input_binding_root")
        _token(self.protocol_id, "protocol_id")
        _token(self.verifier_id, "verifier_id")
        _hash(self.expected_subject_root, "expected_subject_root")
        _hash(self.actual_subject_root, "actual_subject_root")
        _hash(self.expected_state_head_id, "expected_state_head_id")
        _hash(self.actual_state_head_id, "actual_state_head_id")
        _hash(self.expected_account_root, "expected_account_root")
        if self.actual_account_root is not None:
            _hash(self.actual_account_root, "actual_account_root")
        _hash(self.expected_universe_root, "expected_universe_root")
        if type(self.residuals) is not tuple:
            raise TypeError("residuals must be exactly tuple[VerificationResidual, ...]")
        if any(type(item) is not VerificationResidual for item in self.residuals):
            raise TypeError("residuals must contain VerificationResidual values")
        status = _verification_status(self.residuals)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "report_root", self.recompute_report_root())

    def _body(self) -> dict[str, JsonValue]:
        return {
            "proposal_id": self.proposal_id,
            "input_binding_root": self.input_binding_root,
            "protocol_id": self.protocol_id,
            "verifier_id": self.verifier_id,
            "expected_subject_root": self.expected_subject_root,
            "actual_subject_root": self.actual_subject_root,
            "expected_state_head_id": self.expected_state_head_id,
            "actual_state_head_id": self.actual_state_head_id,
            "expected_account_root": self.expected_account_root,
            "actual_account_root": self.actual_account_root,
            "expected_universe_root": self.expected_universe_root,
            "status": self.status.value,
            "residuals": [
                {"code": item.code.value, "detail": item.detail, "blocking": item.blocking}
                for item in self.residuals
            ],
        }

    def recompute_report_root(self) -> str:
        return leaf_hash(_REPORT_DOMAIN, self._body())

    @property
    def verified(self) -> bool:
        """Read-only convenience; it is never used as replay authority."""

        return self.status is VerificationStatus.VERIFIED


def _verification_status(residuals: tuple[VerificationResidual, ...]) -> VerificationStatus:
    if not residuals:
        return VerificationStatus.VERIFIED
    codes = {item.code for item in residuals}
    # This model never owns the canonical transition-account semantics.  Keep
    # all structural mismatch residuals for diagnostics, but do not label the
    # result as a normative rejection while that owner fuse is present.
    if codes.intersection(
        {
            VerificationIssueCode.CANONICAL_PROPOSAL_ROOT_OWNER_UNBOUND,
            VerificationIssueCode.EXECUTION_SUBJECT_OWNER_UNBOUND,
            VerificationIssueCode.INDEPENDENT_BEFORE_STATE_OWNER_UNBOUND,
            VerificationIssueCode.CANONICAL_OPERATION_ACCOUNT_ADAPTER_UNBOUND,
            VerificationIssueCode.NEUTRAL_ACCOUNT_SCHEMA_UNRATIFIED,
            VerificationIssueCode.INDEPENDENT_ACTUAL_ACCOUNT_OWNER_UNBOUND,
            VerificationIssueCode.SOURCE_DEPENDENCY_CONTEXT_UNBOUND,
            VerificationIssueCode.SOURCE_ACCOUNT_ADMISSION_CONTEXT_UNQUALIFIED,
            VerificationIssueCode.QUALIFICATION_MATRIX_INCOMPLETE,
            VerificationIssueCode.CANONICAL_ACCOUNT_OWNER_UNBOUND,
        }
    ):
        return VerificationStatus.UNSUPPORTED
    if VerificationIssueCode.UNSUPPORTED_ACCOUNT_CATEGORY in codes:
        return VerificationStatus.UNSUPPORTED
    if codes.intersection(
        {
            VerificationIssueCode.EXPECTED_ACCOUNT_MISSING,
            VerificationIssueCode.ACTUAL_ACCOUNT_MISSING,
            VerificationIssueCode.EXPECTED_UNIVERSE_EMPTY,
        }
    ):
        return VerificationStatus.UNCHECKABLE
    return VerificationStatus.REJECTED


def _residual(code: VerificationIssueCode, detail: str) -> VerificationResidual:
    return VerificationResidual(code=code, detail=detail[:_MAX_TEXT])


class IndependentTransitionVerifier:
    """Clean-room account/subject/state checker; no replay or storage calls."""

    protocol_id: str = AUTHORITY_FOUNDATION_PROTOCOL_ID
    model_only: ClassVar[bool] = True

    def __init__(self, protocol_id: str = AUTHORITY_FOUNDATION_PROTOCOL_ID) -> None:
        normalized = _token(protocol_id, "protocol_id")
        if normalized != AUTHORITY_FOUNDATION_PROTOCOL_ID:
            raise ValueError(
                "AF2 model verifier has one owner-controlled protocol; "
                "custom protocol identities are not admissible"
            )
        self.protocol_id = normalized

    def check(self, value: IndependentVerifierInput) -> IndependentVerificationReport:
        if type(value) is not IndependentVerifierInput:
            raise TypeError("value must be exactly IndependentVerifierInput")
        residuals: list[VerificationResidual] = []
        if value.protocol_id != self.protocol_id:
            residuals.append(
                _residual(
                    VerificationIssueCode.PROTOCOL_MISMATCH,
                    "verifier input protocol is not the protocol owned by this checker instance",
                )
            )

        expected_subject_root = value.expected_subject.recompute_root()
        actual_subject_root = value.actual_subject.recompute_root()
        if value.expected_subject.subject_root != expected_subject_root:
            residuals.append(_residual(VerificationIssueCode.SUBJECT_ROOT_MUTATED, "expected subject root is stale"))
        if value.actual_subject.subject_root != actual_subject_root:
            residuals.append(_residual(VerificationIssueCode.SUBJECT_ROOT_MUTATED, "actual subject root is stale"))
        if expected_subject_root != actual_subject_root:
            residuals.append(_residual(VerificationIssueCode.SUBJECT_MISMATCH, "exact execution subject roots differ"))

        expected_state_root = value.expected_state.recompute_state_root()
        actual_state_root = value.actual_state.recompute_state_root()
        expected_head_id = value.expected_state.recompute_head_id()
        actual_head_id = value.actual_state.recompute_head_id()
        if value.expected_state.state_root != expected_state_root or value.expected_state.head_id != expected_head_id:
            residuals.append(_residual(VerificationIssueCode.STATE_ROOT_MUTATED, "expected state/head root is stale"))
        if value.actual_state.state_root != actual_state_root or value.actual_state.head_id != actual_head_id:
            residuals.append(_residual(VerificationIssueCode.STATE_ROOT_MUTATED, "actual state/head root is stale"))
        if value.expected_state.namespace_id != value.actual_state.namespace_id:
            residuals.append(_residual(VerificationIssueCode.STATE_NAMESPACE_MISMATCH, "state namespaces differ"))
        if value.expected_state.generation != value.actual_state.generation:
            residuals.append(_residual(VerificationIssueCode.STATE_GENERATION_MISMATCH, "state generation differs (ABA is not accepted)"))
        if (
            value.expected_state.parent_head_id != value.actual_state.parent_head_id
            or value.expected_state.parent_commit_id != value.actual_state.parent_commit_id
        ):
            residuals.append(_residual(VerificationIssueCode.STATE_PARENT_MISMATCH, "state parent head differs"))
        if expected_state_root != actual_state_root:
            residuals.append(_residual(VerificationIssueCode.STATE_ROOT_MISMATCH, "exact before-state roots differ"))
        if expected_head_id != actual_head_id:
            residuals.append(_residual(VerificationIssueCode.STATE_ROOT_MISMATCH, "exact state-head identities differ"))

        expected_account_root = value.expected_account.recompute_root()
        if value.expected_account.account_root != expected_account_root:
            residuals.append(_residual(VerificationIssueCode.EXPECTED_ACCOUNT_ROOT_MUTATED, "expected account root is stale"))
        expected_universe_root = value.expected_account.recompute_universe_root()
        if value.expected_account.universe_root != expected_universe_root:
            residuals.append(
                _residual(
                    VerificationIssueCode.EXPECTED_ACCOUNT_UNIVERSE_ROOT_MUTATED,
                    "expected account universe root is stale",
                )
            )
        for leaf in value.expected_account.leaves:
            if leaf.leaf_hash != leaf.recompute_leaf_hash():
                residuals.append(
                    _residual(
                        VerificationIssueCode.EXPECTED_ACCOUNT_LEAF_ROOT_MUTATED,
                        f"expected account leaf root is stale at {(leaf.category, leaf.key)!r}",
                    )
                )
        expected_leaves = value.expected_account.leaf_by_key()
        if not expected_leaves:
            residuals.append(_residual(VerificationIssueCode.EXPECTED_UNIVERSE_EMPTY, "expected account universe is empty"))

        actual_leaves: list[AccountLeaf] = []
        actual_by_key: dict[tuple[str, str], AccountLeaf] = {}
        duplicate_keys: set[tuple[str, str]] = set()
        for observation in value.actual_observations:
            if observation.observation_id != observation.recompute_observation_id():
                residuals.append(
                    _residual(
                        VerificationIssueCode.INPUT_SHAPE_INVALID,
                        f"primitive observation {observation.observation_id!r} is stale",
                    )
                )
            key = (observation.category, observation.key)
            if key in actual_by_key:
                duplicate_keys.add(key)
            actual_leaf = observation.to_account_leaf()
            actual_leaves.append(actual_leaf)
            actual_by_key[key] = actual_leaf
            if observation.category not in ACCOUNT_CATEGORIES_SUPPORTED:
                residuals.append(
                    _residual(
                        VerificationIssueCode.UNSUPPORTED_ACCOUNT_CATEGORY,
                        f"unsupported account category {observation.category!r} at {observation.key!r}",
                    )
                )
            if observation.disposition in {AccountDisposition.RESIDUAL, AccountDisposition.REJECTED}:
                residuals.append(
                    _residual(
                        VerificationIssueCode.ACCOUNT_GAP,
                        f"blocking account residual {observation.disposition.value!r} at {observation.key!r}",
                    )
                )
            if observation.disposition is AccountDisposition.DECLARED_NOOP and not observation.witness:
                residuals.append(_residual(VerificationIssueCode.NOOP_WITNESS_MISSING, f"declared no-op {observation.key!r} has no witness"))
            if observation.disposition is AccountDisposition.TOMBSTONE and not observation.witness:
                residuals.append(_residual(VerificationIssueCode.TOMBSTONE_WITNESS_MISSING, f"tombstone {observation.key!r} has no witness"))
        for key in sorted(duplicate_keys):
            residuals.append(_residual(VerificationIssueCode.DUPLICATE_OBSERVATION, f"duplicate observed account key {key!r}"))
        if not actual_leaves:
            residuals.append(_residual(VerificationIssueCode.ACTUAL_ACCOUNT_MISSING, "actual account has no primitive observations"))

        expected_keys = set(expected_leaves)
        actual_keys = set(actual_by_key)
        missing = sorted(expected_keys - actual_keys)
        extra = sorted(actual_keys - expected_keys)
        if missing or extra or duplicate_keys:
            residuals.append(
                _residual(
                    VerificationIssueCode.EXPECTED_UNIVERSE_MISMATCH,
                    f"expected universe mismatch; missing={missing[:20]!r}, extra={extra[:20]!r}, duplicates={sorted(duplicate_keys)[:20]!r}",
                )
            )

        for key in sorted(expected_keys & actual_keys):
            expected_leaf = expected_leaves[key]
            actual_leaf = actual_by_key[key]
            if not _same_account_leaf_semantics(expected_leaf, actual_leaf):
                residuals.append(_residual(VerificationIssueCode.ACCOUNT_MISMATCH, f"account leaf differs at {key!r}"))
            if expected_leaf.disposition is AccountDisposition.DECLARED_NOOP and not any(
                item.key == expected_leaf.key and item.category == expected_leaf.category and item.witness
                for item in value.actual_observations
            ):
                residuals.append(_residual(VerificationIssueCode.NOOP_WITNESS_MISSING, f"expected no-op {key!r} lacks an observed witness"))
            if expected_leaf.disposition is AccountDisposition.TOMBSTONE and not any(
                item.key == expected_leaf.key and item.category == expected_leaf.category and item.witness
                for item in value.actual_observations
            ):
                residuals.append(_residual(VerificationIssueCode.TOMBSTONE_WITNESS_MISSING, f"expected tombstone {key!r} lacks an observed witness"))

        actual_account_root: str | None = None
        if actual_leaves and not duplicate_keys:
            actual_account_root = seq_root(
                _ACCOUNT_ROOT_DOMAIN,
                [leaf.recompute_leaf_hash() for leaf in actual_leaves],
            )
            if actual_account_root != expected_account_root:
                residuals.append(_residual(VerificationIssueCode.ACCOUNT_MISMATCH, "reconstructed actual account root differs"))

        # A stale input binding is itself a blocking root mutation.  It is
        # checked after all nested roots, so a caller cannot repair a changed
        # member/state by reusing the old cached input root.
        if value.input_binding_root != value.recompute_binding_root():
            residuals.append(_residual(VerificationIssueCode.INPUT_SHAPE_INVALID, "verifier input binding root is stale"))

        # The AF2 model does not own the canonical transition-account grammar
        # or an independently trusted expected-account constructor.  Preserve
        # the structural observations for diagnostics, but never report a
        # positive independent verification result from this parallel model.
        #
        # Keep each missing proof boundary separately typed.  The newer
        # operation-account checker still consumes a producer-composed
        # NeutralTransitionAccount; this model has no adapter to its result and
        # no owner that captures actual primitive observations.  Likewise the
        # source-account checker is evidence-only and no live source/status
        # head owner is bound here.  A generic owner fuse alone made these
        # independent prerequisites too easy to mistake for one store task.
        residuals.extend(
            (
                _residual(
                    VerificationIssueCode.CANONICAL_PROPOSAL_ROOT_OWNER_UNBOUND,
                    "proposal_id is a caller token; no canonical-operation owner reconstructs an exact proposal root for this verifier",
                ),
                _residual(
                    VerificationIssueCode.EXECUTION_SUBJECT_OWNER_UNBOUND,
                    "expected and actual SubjectSnapshot values are caller-carried and are not reconstructed from the canonical execution-subject owner",
                ),
                _residual(
                    VerificationIssueCode.INDEPENDENT_BEFORE_STATE_OWNER_UNBOUND,
                    "expected and actual before-state snapshots are caller-carried and are not observed from a namespace-head owner",
                ),
                _residual(
                    VerificationIssueCode.CANONICAL_OPERATION_ACCOUNT_ADAPTER_UNBOUND,
                    "no ratified adapter binds the canonical operation-account checker result to this exact verifier subject/state",
                ),
                _residual(
                    VerificationIssueCode.NEUTRAL_ACCOUNT_SCHEMA_UNRATIFIED,
                    "neutral account categories, ordering, exclusions, and cross-category constraints are not owner-ratified for admission",
                ),
                _residual(
                    VerificationIssueCode.INDEPENDENT_ACTUAL_ACCOUNT_OWNER_UNBOUND,
                    "actual transition observations are caller-carried model values rather than records captured by an independent execution owner",
                ),
                _residual(
                    VerificationIssueCode.SOURCE_DEPENDENCY_CONTEXT_UNBOUND,
                    "verifier input has no typed checked source/status dependency-head context",
                ),
                _residual(
                    VerificationIssueCode.SOURCE_ACCOUNT_ADMISSION_CONTEXT_UNQUALIFIED,
                    "the source checker does not yet qualify selected-policy currentness, availability, and dependency context for AF admission",
                ),
                _residual(
                    VerificationIssueCode.QUALIFICATION_MATRIX_INCOMPLETE,
                    "whole-node replace/insert/repeal, witnessed no-op/tombstone, ordered failure, and a heterogeneous frontend are not jointly qualified",
                ),
            )
        )
        residuals.append(
            _residual(
                VerificationIssueCode.CANONICAL_ACCOUNT_OWNER_UNBOUND,
                "canonical transition-account owner/validation receipt is not bound to this model; AF3 admission remains unavailable",
            )
        )

        unique_residuals = _dedupe_residuals(tuple(residuals))
        return IndependentVerificationReport(
            proposal_id=value.proposal_id,
            input_binding_root=value.recompute_binding_root(),
            protocol_id=value.protocol_id,
            verifier_id=value.verifier_id,
            expected_subject_root=expected_subject_root,
            actual_subject_root=actual_subject_root,
            expected_state_head_id=expected_head_id,
            actual_state_head_id=actual_head_id,
            expected_account_root=expected_account_root,
            actual_account_root=actual_account_root,
            expected_universe_root=expected_universe_root,
            residuals=unique_residuals,
        )


def _dedupe_residuals(values: tuple[VerificationResidual, ...]) -> tuple[VerificationResidual, ...]:
    seen: set[tuple[VerificationIssueCode, str]] = set()
    result: list[VerificationResidual] = []
    for value in values:
        key = (value.code, value.detail)
        if key not in seen:
            seen.add(key)
            result.append(value)
    return tuple(result)


def _same_account_leaf_semantics(left: AccountLeaf, right: AccountLeaf) -> bool:
    """Compare account content while keeping producer witness evidence separate."""

    return (
        left.category == right.category
        and left.key == right.key
        and left.value_hash == right.value_hash
        and left.disposition is right.disposition
        and left.ordinal == right.ordinal
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AuthorityPolicy:
    """Local acceptance policy; no grant, status service, or finality claim."""

    policy_id: str
    trusted_verifier_ids: tuple[str, ...]
    trusted_protocol_ids: tuple[str, ...] = (AUTHORITY_FOUNDATION_PROTOCOL_ID,)
    policy_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        policy_id = _token(self.policy_id, "policy_id")
        verifiers = _tuple_of_exact_strings(self.trusted_verifier_ids, "trusted_verifier_ids")
        protocols = _tuple_of_exact_strings(self.trusted_protocol_ids, "trusted_protocol_ids")
        if not verifiers:
            raise ValueError("trusted_verifier_ids must not be empty")
        if not protocols:
            raise ValueError("trusted_protocol_ids must not be empty")
        if len(verifiers) != len(set(verifiers)) or len(protocols) != len(set(protocols)):
            raise ValueError("policy trust lists must be distinct")
        object.__setattr__(self, "policy_id", policy_id)
        object.__setattr__(self, "trusted_verifier_ids", verifiers)
        object.__setattr__(self, "trusted_protocol_ids", protocols)
        object.__setattr__(self, "policy_root", self.recompute_root())

    def _body(self) -> dict[str, JsonValue]:
        return {
            "policy_id": self.policy_id,
            "trusted_verifier_ids": list(self.trusted_verifier_ids),
            "trusted_protocol_ids": list(self.trusted_protocol_ids),
        }

    def recompute_root(self) -> str:
        return leaf_hash(_POLICY_DOMAIN, self._body())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AuthorityPolicyQualificationResidual:
    """One structural policy-contract residual.

    The residual is deliberately separate from
    :class:`PolicyAssessmentResidual`: this seam can qualify the *shape* and
    exact coordinates of a policy, but it cannot decide whether a deployment
    owner accepts that policy.
    """

    code: AuthorityPolicyQualificationIssueCode
    detail: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not AuthorityPolicyQualificationIssueCode:
            raise TypeError(
                "policy qualification residual code must be exact "
                "AuthorityPolicyQualificationIssueCode"
            )
        _text(self.detail, "policy qualification residual detail")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AuthorityPolicyQualification:
    """Observation-only qualification of one AF2 acceptance-policy shape.

    A structurally valid result is useful evidence for the later owner, but it
    is not policy acceptance.  In particular, this carrier has no owner token,
    registry lookup, callback, capability, or replay authority.  The current
    model therefore continues to emit ``POLICY_OWNER_UNBOUND`` from the
    acceptance assessment even when this result has no structural residuals.
    """

    policy_root: str
    verifier_id: str
    protocol_id: str
    residuals: tuple[AuthorityPolicyQualificationResidual, ...]
    status: AuthorityPolicyQualificationStatus = field(init=False)
    qualification_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.policy_root, "policy_root")
        _token(self.verifier_id, "verifier_id")
        _token(self.protocol_id, "protocol_id")
        if type(self.residuals) is not tuple:
            raise TypeError("policy qualification residuals must be exactly tuple")
        if any(
            type(item) is not AuthorityPolicyQualificationResidual
            for item in self.residuals
        ):
            raise TypeError(
                "policy qualification residuals must contain exact typed values"
            )
        status = (
            AuthorityPolicyQualificationStatus.STRUCTURALLY_VALID
            if not self.residuals
            else AuthorityPolicyQualificationStatus.BLOCKED
        )
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "qualification_root", self.recompute_root())

    def _body(self) -> dict[str, JsonValue]:
        return {
            "rule_id": AUTHORITY_POLICY_QUALIFICATION_RULE_ID,
            "policy_root": self.policy_root,
            "verifier_id": self.verifier_id,
            "protocol_id": self.protocol_id,
            "status": self.status.value,
            "residuals": [
                {"code": item.code.value, "detail": item.detail}
                for item in self.residuals
            ],
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    def recompute_root(self) -> str:
        return leaf_hash(_POLICY_QUALIFICATION_DOMAIN, self._body())

    @property
    def structurally_valid(self) -> bool:
        """Whether the closed shape checks passed; never an acceptance bit."""

        return self.status is AuthorityPolicyQualificationStatus.STRUCTURALLY_VALID


def qualify_authority_policy(
    policy: AuthorityPolicy,
    *,
    verifier_id: str,
    protocol_id: str,
) -> AuthorityPolicyQualification:
    """Qualify policy shape and exact coordinates without accepting it.

    This is the AF2 acceptance-policy prerequisite.  The checker owns one
    protocol identity, so a policy that lists another protocol (or silently
    broadens the set) remains a typed structural blocker.  Trusted verifier
    membership is checked against the supplied policy, but the result remains
    structurally valid only: the deployment-owned verifier registry and policy
    acceptance boundary are intentionally absent.
    """

    if type(policy) is not AuthorityPolicy:
        raise TypeError("policy must be exactly AuthorityPolicy")
    _token(verifier_id, "verifier_id")
    _token(protocol_id, "protocol_id")
    residuals: list[AuthorityPolicyQualificationResidual] = []

    if policy.policy_root != policy.recompute_root():
        residuals.append(
            AuthorityPolicyQualificationResidual(
                code=AuthorityPolicyQualificationIssueCode.POLICY_ROOT_MUTATED,
                detail="policy root is stale relative to the policy fields",
            )
        )

    trusted_verifiers = policy.trusted_verifier_ids
    trusted_protocols = policy.trusted_protocol_ids
    if (
        type(policy.policy_id) is not str
        or not policy.policy_id
        or policy.policy_id != policy.policy_id.strip()
        or policy.policy_id != nfc(policy.policy_id)
    ):
        residuals.append(
            AuthorityPolicyQualificationResidual(
                code=AuthorityPolicyQualificationIssueCode.POLICY_SHAPE_INVALID,
                detail="policy_id must be stripped NFC text",
            )
        )
    if type(trusted_verifiers) is not tuple or any(
        type(item) is not str
        or not item
        or item != item.strip()
        or item != nfc(item)
        for item in trusted_verifiers
    ):
        residuals.append(
            AuthorityPolicyQualificationResidual(
                code=AuthorityPolicyQualificationIssueCode.POLICY_SHAPE_INVALID,
                detail="trusted_verifier_ids must be a tuple of stripped non-empty strings",
            )
        )
        trusted_verifiers = ()
    if type(trusted_protocols) is not tuple or any(
        type(item) is not str
        or not item
        or item != item.strip()
        or item != nfc(item)
        for item in trusted_protocols
    ):
        residuals.append(
            AuthorityPolicyQualificationResidual(
                code=AuthorityPolicyQualificationIssueCode.POLICY_SHAPE_INVALID,
                detail="trusted_protocol_ids must be a tuple of stripped non-empty strings",
            )
        )
        trusted_protocols = ()

    if len(trusted_verifiers) != len(set(trusted_verifiers)):
        residuals.append(
            AuthorityPolicyQualificationResidual(
                code=AuthorityPolicyQualificationIssueCode.VERIFIER_SET_DUPLICATED,
                detail="trusted_verifier_ids repeats an implementation identity",
            )
        )
    if len(trusted_protocols) != len(set(trusted_protocols)):
        residuals.append(
            AuthorityPolicyQualificationResidual(
                code=AuthorityPolicyQualificationIssueCode.PROTOCOL_SET_DUPLICATED,
                detail="trusted_protocol_ids repeats a protocol identity",
            )
        )
    if trusted_protocols != (AUTHORITY_FOUNDATION_PROTOCOL_ID,):
        residuals.append(
            AuthorityPolicyQualificationResidual(
                code=AuthorityPolicyQualificationIssueCode.PROTOCOL_SET_NOT_CANONICAL,
                detail="AF2 model policy must name exactly its checker-owned protocol",
            )
        )
    if verifier_id not in trusted_verifiers:
        residuals.append(
            AuthorityPolicyQualificationResidual(
                code=AuthorityPolicyQualificationIssueCode.VERIFIER_NOT_TRUSTED,
                detail=f"verifier {verifier_id!r} is not listed by the policy",
            )
        )
    if protocol_id != AUTHORITY_FOUNDATION_PROTOCOL_ID or protocol_id not in trusted_protocols:
        residuals.append(
            AuthorityPolicyQualificationResidual(
                code=AuthorityPolicyQualificationIssueCode.PROTOCOL_NOT_TRUSTED,
                detail=f"protocol {protocol_id!r} is not admitted by the policy",
            )
        )

    return AuthorityPolicyQualification(
        policy_root=policy.recompute_root(),
        verifier_id=verifier_id,
        protocol_id=protocol_id,
        residuals=_dedupe_policy_qualification_residuals(tuple(residuals)),
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PolicyAssessmentResidual:
    code: AuthorityPolicyAssessmentIssueCode
    detail: str

    def __post_init__(self) -> None:
        if type(self.code) is not AuthorityPolicyAssessmentIssueCode:
            raise TypeError("policy residual code must be exact AuthorityPolicyAssessmentIssueCode")
        _text(self.detail, "policy residual detail")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AuthorityPolicyAssessment:
    """Separate policy result; status is derived from typed residuals."""

    report_root: str
    policy_root: str
    verifier_id: str
    protocol_id: str
    residuals: tuple[PolicyAssessmentResidual, ...]
    policy_qualification: AuthorityPolicyQualification
    status: AuthorityPolicyAssessmentStatus = field(init=False)
    assessment_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.report_root, "report_root")
        _hash(self.policy_root, "policy_root")
        _token(self.verifier_id, "verifier_id")
        _token(self.protocol_id, "protocol_id")
        if type(self.policy_qualification) is not AuthorityPolicyQualification:
            raise TypeError(
                "policy_qualification must be exactly AuthorityPolicyQualification"
            )
        if (
            self.policy_qualification.qualification_root
            != self.policy_qualification.recompute_root()
        ):
            raise ValueError("policy qualification root is stale")
        if type(self.residuals) is not tuple:
            raise TypeError("policy residuals must be exactly tuple")
        if any(type(item) is not PolicyAssessmentResidual for item in self.residuals):
            raise TypeError("policy residuals must contain exact typed values")
        status = AuthorityPolicyAssessmentStatus.ACCEPTED if not self.residuals else AuthorityPolicyAssessmentStatus.REJECTED
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "assessment_root", self.recompute_root())

    def _body(self) -> dict[str, JsonValue]:
        return {
            "report_root": self.report_root,
            "policy_root": self.policy_root,
            "verifier_id": self.verifier_id,
            "protocol_id": self.protocol_id,
            "policy_qualification_root": self.policy_qualification.qualification_root,
            "status": self.status.value,
            "residuals": [{"code": item.code.value, "detail": item.detail} for item in self.residuals],
        }

    def recompute_root(self) -> str:
        return leaf_hash(_ASSESSMENT_DOMAIN, self._body())


def assess_verification(
    report: IndependentVerificationReport,
    value: IndependentVerifierInput,
    policy: AuthorityPolicy,
) -> AuthorityPolicyAssessment:
    """Assess a report under a separately supplied local policy.

    Every input is re-derived.  A caller-authored ``verified``/``accepted``
    field, confidence, or root is not consulted.
    """

    if type(report) is not IndependentVerificationReport:
        raise TypeError("report must be exactly IndependentVerificationReport")
    if type(value) is not IndependentVerifierInput:
        raise TypeError("value must be exactly IndependentVerifierInput")
    if type(policy) is not AuthorityPolicy:
        raise TypeError("policy must be exactly AuthorityPolicy")
    residuals: list[PolicyAssessmentResidual] = []
    policy_qualification = qualify_authority_policy(
        policy,
        verifier_id=value.verifier_id,
        protocol_id=value.protocol_id,
    )
    fresh_report = IndependentTransitionVerifier().check(value)
    if fresh_report.report_root != report.report_root:
        residuals.append(
            PolicyAssessmentResidual(
                code=AuthorityPolicyAssessmentIssueCode.REPORT_TAMPERED,
                detail="report does not equal the fresh independent check for this input",
            )
        )
    if report.report_root != report.recompute_report_root():
        residuals.append(
            PolicyAssessmentResidual(
                code=AuthorityPolicyAssessmentIssueCode.REPORT_TAMPERED,
                detail="verification report root is stale",
            )
        )
    if report.input_binding_root != value.recompute_binding_root():
        residuals.append(
            PolicyAssessmentResidual(
                code=AuthorityPolicyAssessmentIssueCode.REPORT_BINDING_MISMATCH,
                detail="report is not bound to this exact verifier input",
            )
        )
    if report.status is not VerificationStatus.VERIFIED:
        residuals.append(
            PolicyAssessmentResidual(
                code=AuthorityPolicyAssessmentIssueCode.VERIFICATION_NOT_VERIFIED,
                detail=f"verification status is {report.status.value}",
            )
        )
    if value.verifier_id not in policy.trusted_verifier_ids:
        residuals.append(
            PolicyAssessmentResidual(
                code=AuthorityPolicyAssessmentIssueCode.VERIFIER_NOT_TRUSTED,
                detail=f"verifier {value.verifier_id!r} is not trusted by policy",
            )
        )
    if value.protocol_id != AUTHORITY_FOUNDATION_PROTOCOL_ID or value.protocol_id not in policy.trusted_protocol_ids:
        residuals.append(
            PolicyAssessmentResidual(
                code=AuthorityPolicyAssessmentIssueCode.PROTOCOL_NOT_TRUSTED,
                detail=f"protocol {value.protocol_id!r} is not trusted by policy",
            )
        )
    if policy.policy_root != policy.recompute_root():
        residuals.append(
            PolicyAssessmentResidual(
                code=AuthorityPolicyAssessmentIssueCode.POLICY_ROOT_MUTATED,
                detail="policy root is stale",
            )
        )
    if not policy_qualification.structurally_valid:
        residuals.append(
            PolicyAssessmentResidual(
                code=AuthorityPolicyAssessmentIssueCode.POLICY_CONTRACT_UNQUALIFIED,
                detail=(
                    "policy qualification is blocked by: "
                    + ", ".join(
                        residual.code.value
                        for residual in policy_qualification.residuals
                    )
                ),
            )
        )
    residuals.append(
        PolicyAssessmentResidual(
            code=AuthorityPolicyAssessmentIssueCode.POLICY_OWNER_UNBOUND,
            detail="AuthorityPolicy is caller-constructed model evidence; no accepted local verifier-policy owner is bound",
        )
    )
    return AuthorityPolicyAssessment(
        report_root=report.recompute_report_root(),
        policy_root=policy.recompute_root(),
        verifier_id=value.verifier_id,
        protocol_id=value.protocol_id,
        residuals=tuple(residuals),
        policy_qualification=policy_qualification,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AuthorityAuthorizationProjection:
    """Non-granting projection into the shared authorization evidence carrier."""

    assessment_root: str
    execution_authorization: ExecutionAuthorization
    replay_authorized: bool = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.assessment_root, "assessment_root")
        if type(self.execution_authorization) is not ExecutionAuthorization:
            raise TypeError("execution_authorization must be exactly ExecutionAuthorization")
        if self.execution_authorization.assessment_verdict is AssessmentVerdict.SATISFIED:
            raise ValueError("authority foundation projection must remain non-granting")
        object.__setattr__(self, "replay_authorized", False)


def build_execution_authorization_projection(
    assessment: AuthorityPolicyAssessment,
) -> AuthorityAuthorizationProjection:
    """Project policy evidence without minting replay authority."""

    if type(assessment) is not AuthorityPolicyAssessment:
        raise TypeError("assessment must be exactly AuthorityPolicyAssessment")
    if assessment.assessment_root != assessment.recompute_root():
        raise ValueError("assessment root is stale")
    accepted = assessment.status is AuthorityPolicyAssessmentStatus.ACCEPTED
    required = (
        "phase_local_exact_subject_exact_state_admission",
        "independent_verifier_report",
        "authority_policy_assessment",
    )
    authorization = ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.UNSATISFIED,
        authorization_status=(
            "policy_assessment_accepted_non_authorizing" if accepted else "policy_assessment_rejected"
        ),
        authorization_rule_id=_PROJECTION_RULE_ID,
        owner_phase="authority_verifier.af2",
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.RECORD,
        validator_status=assessment.status.value,
        required_proofs=required,
        safe_default="record_evidence_and_require_phase_local_admission",
        forbidden_shortcuts=(
            "caller_supplied_actual_account_root",
            "caller_supplied_root_or_valid_bit",
            "execution_authorization_as_portable_permit",
            "policy_assessment_as_phase_local_admission",
        ),
        detail={
            "assessment_root": assessment.recompute_root(),
            "assessment_status": assessment.status.value,
            "model_only": True,
        },
    )
    return AuthorityAuthorizationProjection(
        assessment_root=assessment.recompute_root(),
        execution_authorization=authorization,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AuthorityAdmissionRequest:
    """Exact request presented to the phase-local admission owner."""

    verifier_input: IndependentVerifierInput
    report: IndependentVerificationReport
    policy: AuthorityPolicy
    assessment: AuthorityPolicyAssessment
    projection: AuthorityAuthorizationProjection
    request_binding_root: str = field(init=False)

    model_only: ClassVar[bool] = True
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name, value, expected in (
            ("verifier_input", self.verifier_input, IndependentVerifierInput),
            ("report", self.report, IndependentVerificationReport),
            ("policy", self.policy, AuthorityPolicy),
            ("assessment", self.assessment, AuthorityPolicyAssessment),
            ("projection", self.projection, AuthorityAuthorizationProjection),
        ):
            if type(value) is not expected:
                raise TypeError(f"{field_name} must be exactly {expected.__name__}")
        object.__setattr__(self, "request_binding_root", self.recompute_binding_root())

    def recompute_binding_root(self) -> str:
        return leaf_hash(
            _ADMISSION_REQUEST_DOMAIN,
            {
                "input_binding_root": self.verifier_input.recompute_binding_root(),
                "report_root": self.report.recompute_report_root(),
                "policy_root": self.policy.recompute_root(),
                "assessment_root": self.assessment.recompute_root(),
                "projection_assessment_root": self.projection.assessment_root,
            },
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AdmissionResidual:
    code: AuthorityAdmissionIssueCode
    detail: str

    def __post_init__(self) -> None:
        if type(self.code) is not AuthorityAdmissionIssueCode:
            raise TypeError("admission residual code must be exact AuthorityAdmissionIssueCode")
        _text(self.detail, "admission residual detail")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AuthorityAdmissionDecision:
    """A phase-local result, not a reusable permit or capability."""

    request_binding_root: str
    expected_subject_root: str
    actual_subject_root: str
    expected_state_head_id: str
    actual_state_head_id: str
    residuals: tuple[AdmissionResidual, ...]
    decision_root: str = field(init=False)
    status: AuthorityAdmissionStatus = field(init=False)

    model_only: ClassVar[bool] = True
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.request_binding_root, "request_binding_root")
        _hash(self.expected_subject_root, "expected_subject_root")
        _hash(self.actual_subject_root, "actual_subject_root")
        _hash(self.expected_state_head_id, "expected_state_head_id")
        _hash(self.actual_state_head_id, "actual_state_head_id")
        if type(self.residuals) is not tuple:
            raise TypeError("admission residuals must be exactly tuple")
        if any(type(item) is not AdmissionResidual for item in self.residuals):
            raise TypeError("admission residuals must contain exact typed values")
        status = AuthorityAdmissionStatus.ADMITTED if not self.residuals else AuthorityAdmissionStatus.REJECTED
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "decision_root", self.recompute_root())

    def recompute_root(self) -> str:
        return leaf_hash(
            _ADMISSION_DECISION_DOMAIN,
            {
                "request_binding_root": self.request_binding_root,
                "expected_subject_root": self.expected_subject_root,
                "actual_subject_root": self.actual_subject_root,
                "expected_state_head_id": self.expected_state_head_id,
                "actual_state_head_id": self.actual_state_head_id,
                "status": self.status.value,
                "residuals": [{"code": item.code.value, "detail": item.detail} for item in self.residuals],
            },
        )

    @property
    def admitted(self) -> bool:
        return self.status is AuthorityAdmissionStatus.ADMITTED


def evaluate_authority_admission(request: AuthorityAdmissionRequest) -> AuthorityAdmissionDecision:
    """Recheck evidence, but remain rejection-only until a trusted kernel exists.

    The model can report exact-coordinate/account mismatches, yet it cannot
    establish that this request is the active apply transaction or that its
    observations came from the canonical transition-account owner.  Therefore
    every AF2 result carries a blocking model-only residual and is never an
    admission grant.
    """

    if type(request) is not AuthorityAdmissionRequest:
        raise TypeError("request must be exactly AuthorityAdmissionRequest")
    residuals: list[AdmissionResidual] = []
    fresh_report = IndependentTransitionVerifier().check(request.verifier_input)
    fresh_assessment = assess_verification(fresh_report, request.verifier_input, request.policy)
    fresh_projection = build_execution_authorization_projection(fresh_assessment)
    if request.request_binding_root != request.recompute_binding_root():
        residuals.append(
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.INPUT_RECHECK_FAILED,
                detail="admission request binding root is stale",
            )
        )
    if fresh_report.report_root != request.report.report_root:
        residuals.append(
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.REPORT_REPLACED,
                detail="report changed at admission",
            )
        )
    if fresh_assessment.assessment_root != request.assessment.assessment_root:
        residuals.append(
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.ASSESSMENT_REPLACED,
                detail="policy assessment changed at admission",
            )
        )
    if fresh_projection != request.projection:
        residuals.append(
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.AUTHORIZATION_PROJECTION_MISMATCH,
                detail="authorization projection is not the fresh non-granting projection",
            )
        )
    if fresh_report.status is not VerificationStatus.VERIFIED:
        residuals.append(
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.EXACT_SUBJECT_REQUIRED,
                detail="fresh independent check did not prove exact subject/state",
            )
        )
    if fresh_assessment.status is not AuthorityPolicyAssessmentStatus.ACCEPTED:
        residuals.append(
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.POLICY_ASSESSMENT_REQUIRED,
                detail="fresh policy assessment is not accepted",
            )
        )
    if request.verifier_input.expected_subject.recompute_root() != request.verifier_input.actual_subject.recompute_root():
        residuals.append(
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.EXACT_SUBJECT_REQUIRED,
                detail="exact subject roots differ",
            )
        )
    if request.verifier_input.expected_state.recompute_head_id() != request.verifier_input.actual_state.recompute_head_id():
        residuals.append(
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.EXACT_STATE_REQUIRED,
                detail="exact state-head identities differ",
            )
        )
    residuals.extend(
        (
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.ACTIVE_APPLY_TRANSACTION_OWNER_UNBOUND,
                detail="no owner binds the verifier evidence to the active apply transaction before its first provisional write",
            ),
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.CALLER_ADMISSION_CALLBACK_FORBIDDEN,
                detail="a caller-supplied phase-local validator callback cannot own trusted-kernel admission",
            ),
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.PORTABLE_AUTHORIZATION_CARRIER_FORBIDDEN,
                detail="ExecutionAuthorization and other portable assessment carriers cannot authorize reservation or mutation",
            ),
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.TRUSTED_KERNEL_OWNER_UNRATIFIED,
                detail="the process-local reservation and admission owner has not been ratified",
            ),
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.VERIFIER_POLICY_OWNER_UNBOUND,
                detail="the accepted verifier and local admission policy have no owner-controlled registry",
            ),
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.EXACT_HEAD_GENERATION_CAS_OWNER_UNBOUND,
                detail=(
                    "no maintained production owner binds exact-head/generation CAS to "
                    "reservation and commit; the banked mechanism model is not that owner"
                ),
            ),
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.NAMESPACE_ISOLATION_UNPROVED,
                detail="provisional execution is not proved isolated from canonical namespace head and history views",
            ),
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.DURABLE_NAMESPACE_STORE_UNBOUND,
                detail=(
                    "no maintained production namespace-store owner binds crash-safe "
                    "head/history publication to this admission path"
                ),
            ),
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.CRASH_RECOVERY_CONTRACT_UNPROVED,
                detail=(
                    "the banked model witnesses do not prove a production old-or-new "
                    "recovery contract or bind reservation consumption into this path"
                ),
            ),
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.CURRENT_DEPENDENCY_RECHECK_OWNER_UNBOUND,
                detail="no owner rechecks live source/status/policy dependency heads at reservation, first write, and commit",
            ),
            AdmissionResidual(
                code=AuthorityAdmissionIssueCode.HISTORY_RELIANCE_OWNER_UNBOUND,
                detail="namespace history and current policy-scoped reliance have no separate query owners",
            ),
        )
    )
    residuals.append(
        AdmissionResidual(
            code=AuthorityAdmissionIssueCode.MODEL_ONLY_BRIDGE_BLOCKED,
            detail="AF3--AF6 remain blocked by the typed prerequisite residuals on this decision",
        )
    )
    return AuthorityAdmissionDecision(
        request_binding_root=request.recompute_binding_root(),
        expected_subject_root=request.verifier_input.expected_subject.recompute_root(),
        actual_subject_root=request.verifier_input.actual_subject.recompute_root(),
        expected_state_head_id=request.verifier_input.expected_state.recompute_head_id(),
        actual_state_head_id=request.verifier_input.actual_state.recompute_head_id(),
        residuals=_dedupe_admission_residuals(tuple(residuals)),
    )


StateT = TypeVar("StateT")


def to_phase_local_admission_decision(
    apply_request: PhaseLocalAdmissionRequest[StateT],
    authority_request: AuthorityAdmissionRequest,
) -> PhaseLocalAdmissionDecision[StateT]:
    """Return a rejection-only placeholder until the trusted kernel exists.

    AF0--AF2 deliberately has no owner that can bind a model-level verifier
    request to the *active* apply operation, before-state, candidate write, and
    live mutation-boundary proof.  Returning ``admitted=True`` here would turn
    caller-authored model data into a reusable apply decision.  Keep the seam
    visible for the future kernel, but make this foundation unable to admit any
    request.
    """

    if type(apply_request) is not PhaseLocalAdmissionRequest:
        raise TypeError("apply_request must be exactly PhaseLocalAdmissionRequest")
    result = evaluate_authority_admission(authority_request)
    residuals = [
        f"{residual.code.value}:{residual.detail}" for residual in result.residuals
    ]
    residuals.append(
        f"{AuthorityAdmissionIssueCode.MODEL_ONLY_BRIDGE_BLOCKED.value}:"
        "active apply binding and trusted-kernel admission owner are absent"
    )
    return PhaseLocalAdmissionDecision(
        request=apply_request,
        admitted=False,
        rule_id=_ADMISSION_RULE_ID,
        reason_code="authority_foundation_model_only_bridge_blocked",
        required_proofs=tuple(residuals),
    )


def _dedupe_admission_residuals(values: tuple[AdmissionResidual, ...]) -> tuple[AdmissionResidual, ...]:
    seen: set[tuple[AuthorityAdmissionIssueCode, str]] = set()
    result: list[AdmissionResidual] = []
    for value in values:
        key = (value.code, value.detail)
        if key not in seen:
            seen.add(key)
            result.append(value)
    return tuple(result)


def _dedupe_policy_qualification_residuals(
    values: tuple[AuthorityPolicyQualificationResidual, ...],
) -> tuple[AuthorityPolicyQualificationResidual, ...]:
    seen: set[tuple[AuthorityPolicyQualificationIssueCode, str]] = set()
    result: list[AuthorityPolicyQualificationResidual] = []
    for value in values:
        key = (value.code, value.detail)
        if key not in seen:
            seen.add(key)
            result.append(value)
    return tuple(result)
