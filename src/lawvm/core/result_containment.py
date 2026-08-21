"""Nominal result-containment waists for provisional replay products.

This module is the small RC1 boundary from the topological implementation
plan.  It deliberately sits *above* the existing phase, replay, and artifact
carriers; it does not parse source, choose operations, apply mutations, or
mint authority.  A :class:`ProvisionalReplay` is an evidence-bearing value
that may contain blockers and therefore cannot be presented as a checked or
clean reconstruction.

The checked side is intentionally only an input protocol for now.  The
operation-account checker and pack owners must supply the missing positive
constructor.  Keeping that constructor unavailable is safer than accepting a
``status="checked"`` string or a caller-carried boolean.
"""

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import ClassVar, Final, NoReturn

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.hashing import is_content_hash
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

RESULT_CONTAINMENT_SCHEMA: Final[str] = "lawvm.result_containment.v1"
PROVISIONAL_REPLAY_SCHEMA: Final[str] = "lawvm.provisional_replay.v1"
CHECKED_INPUT_SCHEMA: Final[str] = "lawvm.checked_reconstruction_input.v1"

_DOMAIN_CONTEXT = "result_containment.context.v1"
_DOMAIN_BLOCKER = "result_containment.blocker.v1"
_DOMAIN_BLOCKER_LEDGER = "result_containment.blocker_ledger.v1"
_DOMAIN_TRANSITION_ACCOUNT = "result_containment.transition_account.v1"
_DOMAIN_POLICY = "result_containment.execution_policy.v1"
_DOMAIN_PROFILE = "result_containment.assessment_profile.v1"
_DOMAIN_PROVISIONAL = "result_containment.provisional_replay.v1"
_DOMAIN_CHECKED_INPUT = "result_containment.checked_input.v1"


class ResultContainmentCode(StrEnum):
    """Stable diagnostics emitted by this nominal boundary."""

    ROOT_MISMATCH = "RC1.RESULT_ROOT_MISMATCH"
    CHECKED_CONSTRUCTOR_UNAVAILABLE = "RC1.CHECKED_CONSTRUCTOR_UNAVAILABLE"
    PROVISIONAL_NOT_CHECKED = "RC1.PROVISIONAL_NOT_CHECKED"


class ResultContainmentError(ValueError):
    """A result cannot cross the RC1 nominal boundary."""

    def __init__(self, code: ResultContainmentCode, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code.value}: {detail}")


def _token(value: JsonValue, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip() or "\x00" in value:
        raise ValueError(f"{field_name} must be non-empty canonical text")
    return value


def _bounded_text(value: JsonValue, field_name: str, *, limit: int) -> str:
    text = _token(value, field_name)
    if len(text) > limit:
        raise ValueError(f"{field_name} exceeds the {limit}-character evidence bound")
    return text


def _hash(value: JsonValue, field_name: str) -> str:
    if type(value) is not str or not is_content_hash(value):
        raise ValueError(f"{field_name} must be a sha256:<64-lower-hex> content hash")
    return value


def _optional_hash(value: JsonValue, field_name: str) -> str | None:
    if value is None:
        return None
    return _hash(value, field_name)


@dataclass(frozen=True, slots=True, match_args=False)
class ResultContext:
    """Exact context bound to a result, without inventing source identity."""

    jurisdiction: str
    work_id: str
    as_of: str
    source_bundle_root: str | None = None
    context_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "jurisdiction", _token(self.jurisdiction, "context.jurisdiction"))
        object.__setattr__(self, "work_id", _token(self.work_id, "context.work_id"))
        object.__setattr__(self, "as_of", _token(self.as_of, "context.as_of"))
        object.__setattr__(
            self,
            "source_bundle_root",
            _optional_hash(self.source_bundle_root, "context.source_bundle_root"),
        )
        object.__setattr__(self, "context_root", self.recompute_context_root())

    def with_fields(self, **changes: object) -> "ResultContext":
        """Named successor: patch init fields; recomputes context_root."""
        allowed = {"jurisdiction", "work_id", "as_of", "source_bundle_root"}
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "ResultContext.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": RESULT_CONTAINMENT_SCHEMA,
            "jurisdiction": self.jurisdiction,
            "work_id": self.work_id,
            "as_of": self.as_of,
            "source_bundle_root": self.source_bundle_root,
        }

    def recompute_context_root(self) -> str:
        return leaf_hash(_DOMAIN_CONTEXT, self._body())


@dataclass(frozen=True, slots=True, match_args=False)
class BlockerEntry:
    """One blocking fact retained in the provisional result ledger.

    ``source_excerpt`` is deliberately bounded so a source failure remains
    triageable without re-running extraction.  The carrier is intrinsically
    blocking; there is no status string that can downgrade it.
    """

    code: str
    stage: str
    detail: str
    subject_id: str = ""
    source_excerpt: str = ""
    entry_id: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _bounded_text(self.code, "blocker.code", limit=160))
        object.__setattr__(self, "stage", _bounded_text(self.stage, "blocker.stage", limit=160))
        object.__setattr__(self, "detail", _bounded_text(self.detail, "blocker.detail", limit=2000))
        object.__setattr__(self, "subject_id", _bounded_text(self.subject_id, "blocker.subject_id", limit=400) if self.subject_id else "")
        object.__setattr__(
            self,
            "source_excerpt",
            _bounded_text(self.source_excerpt, "blocker.source_excerpt", limit=400)
            if self.source_excerpt
            else "",
        )
        object.__setattr__(self, "entry_id", self.recompute_entry_id())

    def with_fields(self, **changes: object) -> "BlockerEntry":
        """Named successor: patch init fields; recomputes entry_id."""
        allowed = {"code", "stage", "detail", "subject_id", "source_excerpt"}
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "BlockerEntry.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": RESULT_CONTAINMENT_SCHEMA,
            "code": self.code,
            "stage": self.stage,
            "detail": self.detail,
            "subject_id": self.subject_id,
            "source_excerpt": self.source_excerpt,
            "blocking": True,
        }

    def recompute_entry_id(self) -> str:
        return leaf_hash(_DOMAIN_BLOCKER, self._body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "entry_id": self.entry_id}


@dataclass(frozen=True, slots=True, match_args=False)
class BlockerLedger:
    """Canonical, lossless collection of provisional blockers."""

    entries: tuple[BlockerEntry, ...] = ()
    ledger_root: str = field(init=False)

    def __post_init__(self) -> None:
        entries = tuple(self.entries)
        if any(type(entry) is not BlockerEntry for entry in entries):
            raise TypeError("BlockerLedger.entries must contain exact BlockerEntry values")
        ordered = tuple(sorted(entries, key=lambda entry: entry.entry_id))
        object.__setattr__(self, "entries", ordered)
        object.__setattr__(self, "ledger_root", self.recompute_ledger_root())

    def with_fields(self, **changes: object) -> "BlockerLedger":
        """Named successor: patch init fields; recomputes ledger_root."""
        allowed = {"entries"}
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "BlockerLedger.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def has_blockers(self) -> bool:
        return bool(self.entries)

    def recompute_ledger_root(self) -> str:
        body = {
            "schema": RESULT_CONTAINMENT_SCHEMA,
            "entries": [entry.to_canonical_dict() for entry in self.entries],
        }
        return leaf_hash(_DOMAIN_BLOCKER_LEDGER, body)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": RESULT_CONTAINMENT_SCHEMA,
            "entries": [entry.to_canonical_dict() for entry in self.entries],
            "ledger_root": self.ledger_root,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class TransitionAccountReference:
    """An owner-supplied transition/account root; never inferred here."""

    owner_id: str
    account_root: str
    reference_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "owner_id", _token(self.owner_id, "transition_account.owner_id"))
        object.__setattr__(self, "account_root", _hash(self.account_root, "transition_account.account_root"))
        object.__setattr__(self, "reference_root", self.recompute_reference_root())

    def with_fields(self, **changes: object) -> "TransitionAccountReference":
        """Named successor: patch init fields; recomputes reference_root."""
        allowed = {"owner_id", "account_root"}
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "TransitionAccountReference.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def recompute_reference_root(self) -> str:
        return leaf_hash(
            _DOMAIN_TRANSITION_ACCOUNT,
            {
                    "schema": RESULT_CONTAINMENT_SCHEMA,
                    "owner_id": self.owner_id,
                    "account_root": self.account_root,
                },
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": RESULT_CONTAINMENT_SCHEMA,
            "owner_id": self.owner_id,
            "account_root": self.account_root,
            "reference_root": self.reference_root,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class ProvisionalReplay:
    """Evidence-bearing replay value that is never a checked reconstruction."""

    context: ResultContext
    state: IRNode
    transition_account: TransitionAccountReference
    execution_policy_id: str
    assessment_profile_id: str
    evidence_root: str
    blockers: BlockerLedger = field(default_factory=BlockerLedger)
    state_root: str = field(init=False)
    execution_policy_root: str = field(init=False)
    assessment_profile_root: str = field(init=False)
    artifact_root: str = field(init=False)

    # Explicitly non-authoritative class facts.  They are not constructor
    # inputs and cannot be toggled by a caller-carried flag.
    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.context) is not ResultContext:
            raise TypeError("ProvisionalReplay.context must be ResultContext")
        if type(self.state) is not IRNode:
            raise TypeError("ProvisionalReplay.state must be an exact IRNode")
        if type(self.transition_account) is not TransitionAccountReference:
            raise TypeError("ProvisionalReplay.transition_account must be TransitionAccountReference")
        if type(self.blockers) is not BlockerLedger:
            raise TypeError("ProvisionalReplay.blockers must be BlockerLedger")
        object.__setattr__(self, "execution_policy_id", _token(self.execution_policy_id, "execution_policy_id"))
        object.__setattr__(self, "assessment_profile_id", _token(self.assessment_profile_id, "assessment_profile_id"))
        object.__setattr__(self, "evidence_root", _hash(self.evidence_root, "evidence_root"))
        object.__setattr__(self, "state_root", self.recompute_state_root())
        object.__setattr__(self, "execution_policy_root", self.recompute_execution_policy_root())
        object.__setattr__(self, "assessment_profile_root", self.recompute_assessment_profile_root())
        object.__setattr__(self, "artifact_root", self.recompute_artifact_root())

    def with_fields(self, **changes: object) -> "ProvisionalReplay":
        """Named successor: patch init fields; recomputes derived roots."""
        allowed = {
            "assessment_profile_id",
            "blockers",
            "context",
            "evidence_root",
            "execution_policy_id",
            "state",
            "transition_account",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "ProvisionalReplay.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def recompute_state_root(self) -> str:
        return leaf_hash(
            f"{_DOMAIN_PROVISIONAL}.state",
            self.state.to_jsonable_dict(),
        )

    def recompute_execution_policy_root(self) -> str:
        return leaf_hash(_DOMAIN_POLICY, {"id": self.execution_policy_id})

    def recompute_assessment_profile_root(self) -> str:
        return leaf_hash(_DOMAIN_PROFILE, {"id": self.assessment_profile_id})

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": PROVISIONAL_REPLAY_SCHEMA,
            "context_root": self.context.context_root,
            "state_root": self.state_root,
            "transition_account_root": self.transition_account.reference_root,
            "execution_policy_root": self.execution_policy_root,
            "assessment_profile_root": self.assessment_profile_root,
            "evidence_root": self.evidence_root,
            "blocker_ledger_root": self.blockers.ledger_root,
        }

    def recompute_artifact_root(self) -> str:
        return leaf_hash(_DOMAIN_PROVISIONAL, self._identity_body())

    @property
    def has_blockers(self) -> bool:
        return self.blockers.has_blockers

    def is_self_consistent(self) -> bool:
        return (
            self.context.context_root == self.context.recompute_context_root()
            and self.transition_account.reference_root
            == self.transition_account.recompute_reference_root()
            and self.blockers.ledger_root == self.blockers.recompute_ledger_root()
            and self.state_root == self.recompute_state_root()
            and self.execution_policy_root == self.recompute_execution_policy_root()
            and self.assessment_profile_root == self.recompute_assessment_profile_root()
            and self.artifact_root == self.recompute_artifact_root()
        )

    def require_self_consistent(self) -> None:
        if not self.is_self_consistent():
            raise ResultContainmentError(
                ResultContainmentCode.ROOT_MISMATCH,
                "provisional replay roots do not match their live typed payloads",
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "context": self.context._body(),
            "transition_account": self.transition_account.to_canonical_dict(),
            "execution_policy_id": self.execution_policy_id,
            "assessment_profile_id": self.assessment_profile_id,
            "evidence_root": self.evidence_root,
            "blockers": self.blockers.to_canonical_dict(),
            "state_root": self.state_root,
            "artifact_root": self.artifact_root,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CheckedReconstructionInput:
    """Exact input protocol reserved for the future CHECK/PACK owners.

    This is not a checked result and deliberately has no ``clean`` or
    ``certified`` field.  It records the roots a positive checker must consume
    once ALG-CHECK1/ALG-PACK1 own the admission decision.
    """

    state_root: str
    source_bundle_root: str
    transition_account_root: str
    checker_result_root: str
    checker_level: str
    capability_profile_root: str
    residual_root: str
    coverage_root: str
    input_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, 'state_root', _hash(self.state_root, "checked_input.state_root"))
        object.__setattr__(self, 'source_bundle_root', _hash(self.source_bundle_root, "checked_input.source_bundle_root"))
        object.__setattr__(self, 'transition_account_root', _hash(self.transition_account_root, "checked_input.transition_account_root"))
        object.__setattr__(self, 'checker_result_root', _hash(self.checker_result_root, "checked_input.checker_result_root"))
        object.__setattr__(self, 'capability_profile_root', _hash(self.capability_profile_root, "checked_input.capability_profile_root"))
        object.__setattr__(self, 'residual_root', _hash(self.residual_root, "checked_input.residual_root"))
        object.__setattr__(self, 'coverage_root', _hash(self.coverage_root, "checked_input.coverage_root"))
        object.__setattr__(self, "checker_level", _token(self.checker_level, "checked_input.checker_level"))
        object.__setattr__(self, "input_root", self.recompute_input_root())

    def with_fields(self, **changes: object) -> "CheckedReconstructionInput":
        """Named successor: patch init fields; recomputes input_root."""
        allowed = {
            "state_root",
            "source_bundle_root",
            "transition_account_root",
            "checker_result_root",
            "checker_level",
            "capability_profile_root",
            "residual_root",
            "coverage_root",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CheckedReconstructionInput.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def recompute_input_root(self) -> str:
        return leaf_hash(
            _DOMAIN_CHECKED_INPUT,
            {
                    "schema": CHECKED_INPUT_SCHEMA,
                    "state_root": self.state_root,
                    "source_bundle_root": self.source_bundle_root,
                    "transition_account_root": self.transition_account_root,
                    "checker_result_root": self.checker_result_root,
                    "checker_level": self.checker_level,
                    "capability_profile_root": self.capability_profile_root,
                    "residual_root": self.residual_root,
                    "coverage_root": self.coverage_root,
                },
        )


def construct_checked_reconstruction(
    value: ProvisionalReplay | CheckedReconstructionInput,
) -> NoReturn:
    """Refuse checked construction until CHECK/PACK own a positive path."""

    if type(value) is ProvisionalReplay:
        raise ResultContainmentError(
            ResultContainmentCode.PROVISIONAL_NOT_CHECKED,
            "a provisional replay carries evidence/blockers but is not a checked reconstruction",
        )
    if type(value) is CheckedReconstructionInput:
        raise ResultContainmentError(
            ResultContainmentCode.CHECKED_CONSTRUCTOR_UNAVAILABLE,
            "ALG-CHECK1/ALG-PACK1 must provide the checked admission constructor",
        )
    raise TypeError("checked construction requires the typed RC1 input protocol")


__all__ = [
    "BlockerEntry",
    "BlockerLedger",
    "CheckedReconstructionInput",
    "ProvisionalReplay",
    "RESULT_CONTAINMENT_SCHEMA",
    "ResultContainmentCode",
    "ResultContainmentError",
    "ResultContext",
    "TransitionAccountReference",
    "construct_checked_reconstruction",
]
