"""Pinned human label-account boundary for the Finnish reliance pilot.

The existing occurrence, cue, and candidate accounts prove machine facts.  They
do not prove that the complete semantic target-label population has been seen.
This module materializes the one deliberately manual fact required by the
adjudicated pilot policy:

* a machine-built, content-addressed ledger classifies every numeral/citation
  cue in the exact ``2000/1021`` operative source unit;
* a detached Ed25519 attestation signs that fixed ledger and presentation root;
* a checker validates the signature against a caller-supplied,
  content-addressed key descriptor and emits evidence only.

Nothing here authorizes replay or mutation.  A later FI-local D2 verifier must
bind the result to the real candidate set, require an independently ratified
policy root, and issue explicit residual resolutions.  Cryptographic validity
under a supplied key does not establish policy admission, adjudicator identity,
or trusted human closure.  The account and signature are never themselves
replay authority.

Scaffold lifecycle (AGENTS.md §2.6a): bank the exact pilot account and its
falsifiers; stop before a generic attestation ontology or public schema; replace
this FI-local verifier when a ratified cross-frontend verifier owns the same
seam.  Until a key root is independently ratified, even a cryptographically
valid supplied-key result leaves trusted human closure explicitly unproved.
"""

import base64
import binascii
import datetime as dt
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, TypeAlias

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.promotion_chain_carriers.hashing import (
    JsonValue,
    canonical_json_bytes,
    content_address,
    is_content_hash,
)
from lawvm.core.text_instruction_scope import SourceUnitCharSpan
from lawvm.finland.pilot_target_cue_account import (
    FiPilotCueAccountRejection,
    FiPilotCueFamily,
    FiPilotMachineCueAccount,
)
from lawvm.finland.pilot_text_occurrence import (
    FI_PILOT_STRUCTURAL_LOCATOR,
    FI_PILOT_SUBSTITUTIONS_TEXT_HASH,
    FI_PILOT_TARGET_WORK_ID,
    FI_PILOT_XML_ROOT,
    FiPilotOccurrenceRejection,
    FiPilotOccurrenceScope,
)

_ENTRY_DOMAIN = "lawvm.fi.pilot.closed_label.entry.v1"
_ACCOUNT_DOMAIN = "lawvm.fi.pilot.closed_label.account.v1"
_PRESENTATION_DOMAIN = "lawvm.fi.pilot.closed_label.presentation.v1"
_POLICY_DOMAIN = "lawvm.fi.pilot.closed_label.trust_policy.v1"
_ATTESTATION_DOMAIN = "lawvm.fi.pilot.closed_label.attestation.v1"
_VERIFICATION_DOMAIN = "lawvm.fi.pilot.closed_label.verification.v1"

FI_PILOT_LABEL_ACCOUNT_RULE_ID = "fi.2000_1021.closed_target_label_account.v1"
FI_PILOT_LABEL_ATTESTATION_PROTOCOL_ID = (
    "lawvm.fi.pilot.closed_label_attestation.ed25519.v1"
)
FI_PILOT_LABEL_PRESENTATION_PROFILE = (
    "lawvm.fi.pilot.closed_label_plaintext_review.v1"
)
FI_PILOT_LABEL_ATTESTATION_STATEMENT = (
    "I reviewed the exact source-bound label account and attest that it "
    "classifies every numeral or statute-citation cue in the declared source "
    "unit exactly once, and that section 2 of target work 1995/283 is the sole "
    "operative target label for this instruction occurrence."
)
_PINNED_OCCURRENCE_ACCOUNT_ROOT = (
    "sha256:fd0f11e832390901b71704a755eb3d9b8a4619fc3bdfca4df03840ab41c33d2c"
)
_PINNED_CUE_ACCOUNT_ROOT = (
    "sha256:d15c10abe84ed58aab04684d8483d99b85175ccdcb6c49dd3f6d5415a66e6f65"
)
_PINNED_SOURCE_UNIT_ID = (
    "sha256:ba559eb0734c9e3eeefa8687d449448fff756dc83eda3a0019f6f95be0a05c12"
)
_PINNED_EXTRACTION_PROFILE = "fi_xml_enacting_substitutions_descendant_text:v1"
_PINNED_TARGET_WORK_HREF = "/akn/fi/act/statute/1995/283"
_PINNED_CUE_IDS = (
    "sha256:698a78c38006cdef7010fec98408eba835ad699e236e5b83240e5774406efe36",
    "sha256:f22314b1252fd1816863fcd2e30eeb9c3cde444e2f3586895ae64efb45894b43",
    "sha256:ddf09d637b37592f782ef59c4ae961ec2626de7819d79abf9667f3832e9d8053",
    "sha256:335db4a9f47ea0a4842664279214fa3d1e569570c278a55c20cc5c7258ca677a",
)

class FiPilotClosedLabelAccountError(ValueError):
    """A pilot label-account or attestation value is malformed."""


class FiPilotLabelDisposition(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    PENDING = "pending"
    BENIGN = "benign"


class FiPilotLabelAttestationVerdict(StrEnum):
    LABEL_ACCOUNT_OPEN = "label_account_open"
    LABEL_COMPLETE_HUMAN_ATTESTED = "label_complete_human_attested"


class FiPilotLabelVerificationStatus(StrEnum):
    ATTESTATION_MISSING = "attestation_missing"
    ATTESTATION_REJECTED = "attestation_rejected"
    SIGNATURE_VALID_UNDER_SUPPLIED_POLICY = (
        "signature_valid_under_supplied_policy"
    )


def _required(value: object, name: str) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise FiPilotClosedLabelAccountError(
            f"{name} must be exact non-empty stripped text"
        )
    return value


def _hash(value: object, name: str) -> str:
    text = _required(value, name)
    if not is_content_hash(text):
        raise FiPilotClosedLabelAccountError(
            f"{name} must be a canonical content address"
        )
    return text


def _exact_b64(value: object, name: str, *, decoded_len: int) -> str:
    text = _required(value, name)
    try:
        decoded = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise FiPilotClosedLabelAccountError(
            f"{name} must be canonical base64"
        ) from exc
    if len(decoded) != decoded_len or base64.b64encode(decoded).decode("ascii") != text:
        raise FiPilotClosedLabelAccountError(
            f"{name} must encode exactly {decoded_len} bytes"
        )
    return text


@dataclass(frozen=True, slots=True)
class FiPilotClosedLabelEntry:
    """One source-coordinate label candidate and its human-review disposition."""

    cue_id: str
    source_span: SourceUnitCharSpan
    surface: str
    disposition: FiPilotLabelDisposition
    reason: str
    target_work_id: str = ""
    target_address: tuple[tuple[str, str], ...] = ()
    entry_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.cue_id, "cue_id")
        if type(self.source_span) is not SourceUnitCharSpan:
            raise FiPilotClosedLabelAccountError(
                "source_span must be exactly SourceUnitCharSpan"
            )
        _required(self.surface, "surface")
        if type(self.disposition) is not FiPilotLabelDisposition:
            raise FiPilotClosedLabelAccountError(
                "disposition must be a registered FiPilotLabelDisposition"
            )
        _required(self.reason, "reason")
        if type(self.target_address) is not tuple:
            raise FiPilotClosedLabelAccountError("target_address must be an exact tuple")
        if self.disposition is FiPilotLabelDisposition.ACCEPTED:
            _required(self.target_work_id, "target_work_id")
            if not self.target_address:
                raise FiPilotClosedLabelAccountError(
                    "accepted entry requires a target_address"
                )
        elif self.target_work_id or self.target_address:
            raise FiPilotClosedLabelAccountError(
                "non-accepted entry may not carry a resolved target"
            )
        for row in self.target_address:
            if (
                type(row) is not tuple
                or len(row) != 2
                or any(type(value) is not str or not value for value in row)
            ):
                raise FiPilotClosedLabelAccountError(
                    "target_address rows must be exact non-empty text pairs"
                )
        object.__setattr__(self, "entry_id", self.recompute_id())

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "cue_id": self.cue_id,
            "source_span": self.source_span.to_canonical_dict(),
            "surface": self.surface,
            "disposition": self.disposition.value,
            "reason": self.reason,
            "target_work_id": self.target_work_id,
            "target_address": [list(row) for row in self.target_address],
        }

    def recompute_id(self) -> str:
        return content_address(_ENTRY_DOMAIN, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "entry_id": self.entry_id}


@dataclass(frozen=True, slots=True)
class FiPilotClosedLabelAccount:
    """Machine-materialized account whose fixed root is reviewed by a human."""

    occurrence_account_root: str
    cue_account_root: str
    source_unit_id: str
    raw_xml_root: str
    structural_locator: str
    extraction_profile: str
    quote_hash: str
    target_work_id: str
    target_work_href: str
    entries: tuple[FiPilotClosedLabelEntry, ...]
    account_root: str = field(init=False)
    presentation_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    proves_candidate_population_complete: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in (
            "occurrence_account_root",
            "cue_account_root",
            "source_unit_id",
            "raw_xml_root",
            "quote_hash",
        ):
            _hash(getattr(self, name), name)
        for name in (
            "structural_locator",
            "extraction_profile",
            "target_work_id",
            "target_work_href",
        ):
            _required(getattr(self, name), name)
        pinned_bindings = (
            (self.occurrence_account_root, _PINNED_OCCURRENCE_ACCOUNT_ROOT),
            (self.cue_account_root, _PINNED_CUE_ACCOUNT_ROOT),
            (self.source_unit_id, _PINNED_SOURCE_UNIT_ID),
            (self.raw_xml_root, FI_PILOT_XML_ROOT),
            (self.structural_locator, FI_PILOT_STRUCTURAL_LOCATOR),
            (self.extraction_profile, _PINNED_EXTRACTION_PROFILE),
            (self.quote_hash, FI_PILOT_SUBSTITUTIONS_TEXT_HASH),
            (self.target_work_id, FI_PILOT_TARGET_WORK_ID),
            (self.target_work_href, _PINNED_TARGET_WORK_HREF),
        )
        if any(actual != expected for actual, expected in pinned_bindings):
            raise FiPilotClosedLabelAccountError(
                "closed label account differs from the pinned pilot bindings"
            )
        if type(self.entries) is not tuple or not self.entries:
            raise FiPilotClosedLabelAccountError("entries must be a non-empty exact tuple")
        for entry in self.entries:
            if type(entry) is not FiPilotClosedLabelEntry:
                raise FiPilotClosedLabelAccountError(
                    "entries must contain exact FiPilotClosedLabelEntry values"
                )
            if entry.entry_id != entry.recompute_id():
                raise FiPilotClosedLabelAccountError("entry cached identity is stale")
        spans = tuple(
            (entry.source_span.start, entry.source_span.end) for entry in self.entries
        )
        if len(spans) != len(set(spans)):
            raise FiPilotClosedLabelAccountError("label account contains duplicate spans")
        if tuple(sorted(spans)) != spans:
            raise FiPilotClosedLabelAccountError(
                "label account entries must be in source order"
            )
        accepted = tuple(
            entry
            for entry in self.entries
            if entry.disposition is FiPilotLabelDisposition.ACCEPTED
        )
        if len(accepted) != 1:
            raise FiPilotClosedLabelAccountError(
                "pinned label account requires exactly one accepted target"
            )
        if (
            accepted[0].target_work_id != self.target_work_id
            or accepted[0].target_address != (("section", "2"),)
        ):
            raise FiPilotClosedLabelAccountError(
                "accepted target must be section 2 of the resolved target work"
            )
        actual_rows = tuple(
            (
                entry.cue_id,
                entry.source_span.start,
                entry.source_span.end,
                entry.surface,
                entry.disposition,
                entry.reason,
                entry.target_work_id,
                entry.target_address,
            )
            for entry in self.entries
        )
        expected_rows = tuple(
            (
                cue_id,
                start,
                end,
                surface,
                disposition,
                reason,
                (
                    FI_PILOT_TARGET_WORK_ID
                    if disposition is FiPilotLabelDisposition.ACCEPTED
                    else ""
                ),
                (
                    (("section", "2"),)
                    if disposition is FiPilotLabelDisposition.ACCEPTED
                    else ()
                ),
            )
            for cue_id, (start, end, surface, disposition, reason) in zip(
                _PINNED_CUE_IDS,
                _DECLARED_LABEL_ROWS,
                strict=True,
            )
        )
        if actual_rows != expected_rows:
            raise FiPilotClosedLabelAccountError(
                "closed label entries differ from the exact pinned declaration"
            )
        account_root = self.recompute_account_root()
        object.__setattr__(self, "account_root", account_root)
        object.__setattr__(
            self,
            "presentation_root",
            content_address(
                _PRESENTATION_DOMAIN,
                {
                    "account_root": account_root,
                    "presentation_profile": FI_PILOT_LABEL_PRESENTATION_PROFILE,
                    "quote_hash": self.quote_hash,
                    "ordered_entry_ids": [entry.entry_id for entry in self.entries],
                },
            ),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "rule_id": FI_PILOT_LABEL_ACCOUNT_RULE_ID,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "grants_execution_permit": False,
            "proves_candidate_population_complete": False,
            "effect_execution_authorization": False,
            "occurrence_account_root": self.occurrence_account_root,
            "cue_account_root": self.cue_account_root,
            "source_unit_id": self.source_unit_id,
            "raw_xml_root": self.raw_xml_root,
            "structural_locator": self.structural_locator,
            "extraction_profile": self.extraction_profile,
            "quote_hash": self.quote_hash,
            "target_work_id": self.target_work_id,
            "target_work_href": self.target_work_href,
            "entries": [entry.to_canonical_dict() for entry in self.entries],
        }

    def recompute_account_root(self) -> str:
        return content_address(_ACCOUNT_DOMAIN, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "account_root": self.account_root,
            "presentation_root": self.presentation_root,
        }


@dataclass(frozen=True, slots=True)
class FiPilotLabelTrustPolicy:
    """Caller-supplied key descriptor, not an admission of human identity."""

    policy_id: str
    profile_id: str
    adjudicator_id: str
    public_key_b64: str
    policy_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    establishes_trust: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in ("policy_id", "profile_id", "adjudicator_id"):
            _required(getattr(self, name), name)
        _exact_b64(self.public_key_b64, "public_key_b64", decoded_len=32)
        object.__setattr__(
            self,
            "policy_root",
            self.recompute_policy_root(),
        )

    def recompute_policy_root(self) -> str:
        return content_address(
            _POLICY_DOMAIN,
            {
                "policy_id": self.policy_id,
                "profile_id": self.profile_id,
                "adjudicator_id": self.adjudicator_id,
                "public_key_b64": self.public_key_b64,
                "protocol_id": FI_PILOT_LABEL_ATTESTATION_PROTOCOL_ID,
                "authority_plane": "evidence",
                "authorizes_mutation": False,
                "establishes_trust": False,
                "effect_execution_authorization": False,
            },
        )


@dataclass(frozen=True, slots=True)
class FiPilotClosedLabelAttestation:
    """Detached signature over one fixed account, presentation, and proposition."""

    account_root: str
    presentation_root: str
    trust_policy_root: str
    adjudicator_id: str
    verdict: FiPilotLabelAttestationVerdict
    statement: str
    signed_at: str
    challenge: str
    review_conditions: str
    signature_b64: str
    attestation_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    proves_candidate_population_complete: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in ("account_root", "presentation_root", "trust_policy_root"):
            _hash(getattr(self, name), name)
        for name in (
            "adjudicator_id",
            "statement",
            "signed_at",
            "challenge",
            "review_conditions",
        ):
            _required(getattr(self, name), name)
        if type(self.verdict) is not FiPilotLabelAttestationVerdict:
            raise FiPilotClosedLabelAccountError(
                "verdict must be a registered FiPilotLabelAttestationVerdict"
            )
        _exact_b64(self.signature_b64, "signature_b64", decoded_len=64)
        try:
            parsed = dt.datetime.fromisoformat(self.signed_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise FiPilotClosedLabelAccountError(
                "signed_at must be an ISO datetime"
            ) from exc
        if parsed.tzinfo is None or parsed.utcoffset() != dt.timedelta(0):
            raise FiPilotClosedLabelAccountError("signed_at must carry a UTC offset")
        object.__setattr__(
            self,
            "attestation_id",
            self.recompute_attestation_id(),
        )

    def _signed_body(self) -> dict[str, JsonValue]:
        return {
            "protocol_id": FI_PILOT_LABEL_ATTESTATION_PROTOCOL_ID,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "grants_execution_permit": False,
            "proves_candidate_population_complete": False,
            "effect_execution_authorization": False,
            "account_root": self.account_root,
            "presentation_root": self.presentation_root,
            "trust_policy_root": self.trust_policy_root,
            "adjudicator_id": self.adjudicator_id,
            "verdict": self.verdict.value,
            "statement": self.statement,
            "signed_at": self.signed_at,
            "challenge": self.challenge,
            "review_conditions": self.review_conditions,
        }

    def signing_payload(self) -> bytes:
        return canonical_json_bytes(self._signed_body())

    def _identity_body(self) -> dict[str, JsonValue]:
        return {**self._signed_body(), "signature_b64": self.signature_b64}

    def recompute_attestation_id(self) -> str:
        return content_address(_ATTESTATION_DOMAIN, self._identity_body())


@dataclass(frozen=True, slots=True)
class FiPilotLabelAttestationVerification:
    """Total result from live rebuilding and supplied-key signature checking.

    Construction of this carrier is not proof that the checker ran.  Any later
    promotion owner must call ``verify_fi_pilot_closed_label_attestation`` on
    the live account, key descriptor, and attestation rather than trusting a
    caller-supplied instance.
    """

    verification_status: FiPilotLabelVerificationStatus
    account_root: str
    trust_policy_root: str
    attestation_id: str
    reason_code: str
    reason: str
    verification_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    proves_candidate_population_complete: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    establishes_policy_admission: ClassVar[bool] = False
    establishes_adjudicator_identity: ClassVar[bool] = False
    establishes_trusted_human_closure: ClassVar[bool] = False
    requires_live_reverification_for_promotion: ClassVar[bool] = True

    def __post_init__(self) -> None:
        if type(self.verification_status) is not FiPilotLabelVerificationStatus:
            raise FiPilotClosedLabelAccountError(
                "verification_status must be a registered "
                "FiPilotLabelVerificationStatus"
            )
        _hash(self.account_root, "account_root")
        for name in ("reason_code", "reason"):
            _required(getattr(self, name), name)
        if self.trust_policy_root:
            _hash(self.trust_policy_root, "trust_policy_root")
        if self.attestation_id:
            _hash(self.attestation_id, "attestation_id")
        if (
            self.verification_status
            is FiPilotLabelVerificationStatus.SIGNATURE_VALID_UNDER_SUPPLIED_POLICY
        ):
            if not self.trust_policy_root or not self.attestation_id:
                raise FiPilotClosedLabelAccountError(
                    "signature-valid result requires policy and attestation roots"
                )
        object.__setattr__(
            self,
            "verification_root",
            self.recompute_verification_root(),
        )

    def recompute_verification_root(self) -> str:
        return content_address(
            _VERIFICATION_DOMAIN,
            {
                "authority_plane": "evidence",
                "authorizes_mutation": False,
                "grants_execution_permit": False,
                "proves_candidate_population_complete": False,
                "effect_execution_authorization": False,
                "establishes_policy_admission": False,
                "establishes_adjudicator_identity": False,
                "establishes_trusted_human_closure": False,
                "requires_live_reverification_for_promotion": True,
                "verification_status": self.verification_status.value,
                "account_root": self.account_root,
                "trust_policy_root": self.trust_policy_root,
                "attestation_id": self.attestation_id,
                "reason_code": self.reason_code,
                "reason": self.reason,
            },
        )

    @property
    def signature_valid_under_supplied_policy(self) -> bool:
        return (
            self.verification_status
            is FiPilotLabelVerificationStatus.SIGNATURE_VALID_UNDER_SUPPLIED_POLICY
        )


@dataclass(frozen=True, slots=True)
class FiPilotClosedLabelAccountRejection:
    code: str
    message: str
    source_snippet: str

    authorizes_mutation: ClassVar[bool] = False
    proves_candidate_population_complete: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _required(self.code, "code")
        _required(self.message, "message")
        if type(self.source_snippet) is not str or len(self.source_snippet) > 400:
            raise FiPilotClosedLabelAccountError(
                "source_snippet must be bounded exact text"
            )


FiPilotClosedLabelAccountResult: TypeAlias = (
    FiPilotClosedLabelAccount | FiPilotClosedLabelAccountRejection
)
FiPilotLabelAttestationVerificationResult: TypeAlias = (
    FiPilotLabelAttestationVerification | FiPilotClosedLabelAccountRejection
)


_DECLARED_LABEL_ROWS: tuple[
    tuple[int, int, str, FiPilotLabelDisposition, str], ...
] = (
    (84, 85, "3", FiPilotLabelDisposition.BENIGN, "calendar day"),
    (106, 110, "1995", FiPilotLabelDisposition.BENIGN, "citation/date year"),
    (
        155,
        163,
        "283/1995",
        FiPilotLabelDisposition.BENIGN,
        "target-work citation, not a provision label",
    ),
    (190, 191, "2", FiPilotLabelDisposition.ACCEPTED, "section before § marker"),
)


def build_fi_2000_1021_closed_label_account(
    occurrence_result: FiPilotOccurrenceScope | FiPilotOccurrenceRejection,
    cue_result: FiPilotMachineCueAccount | FiPilotCueAccountRejection,
) -> FiPilotClosedLabelAccountResult:
    """Build the fixed review ledger from the real occurrence and cue carriers."""

    snippet = (
        occurrence_result.source_unit.canonical_text[:400]
        if type(occurrence_result) is FiPilotOccurrenceScope
        else ""
    )
    try:
        if type(occurrence_result) is not FiPilotOccurrenceScope:
            raise FiPilotClosedLabelAccountError(
                "closed label account requires the exact pilot occurrence"
            )
        if not occurrence_result.supplied_occurrence_account_reconciled:
            raise FiPilotClosedLabelAccountError(
                "pilot occurrence failed live reconciliation"
            )
        if type(cue_result) is not FiPilotMachineCueAccount:
            raise FiPilotClosedLabelAccountError(
                "closed label account requires the machine cue account"
            )
        if not cue_result.supplied_machine_cue_inventory_reconciled:
            raise FiPilotClosedLabelAccountError(
                "machine cue account failed live reconciliation"
            )
        if (
            cue_result.source_scope_id != occurrence_result.occurrence_account_root
            or cue_result.source_unit_id != occurrence_result.source_unit.source_unit_id
            or cue_result.source_root != occurrence_result.extraction.raw_xml_root
            or cue_result.source_text_hash
            != occurrence_result.extraction.canonical_text_hash
        ):
            raise FiPilotClosedLabelAccountError(
                "cue account is not bound to the supplied occurrence"
            )
        relevant_cues = tuple(
            cue
            for cue in cue_result.cues
            if cue.family
            in {
                FiPilotCueFamily.NUMERAL_SURFACE,
                FiPilotCueFamily.DOCUMENT_CITATION_SURFACE,
            }
        )
        observed_rows = tuple(
            (
                cue.source_span.start,
                cue.source_span.end,
                cue.surface,
            )
            for cue in relevant_cues
        )
        declared_rows = tuple(row[:3] for row in _DECLARED_LABEL_ROWS)
        if observed_rows != declared_rows:
            raise FiPilotClosedLabelAccountError(
                "observed numeral/citation cue population differs from the pinned declaration"
            )
        entries = tuple(
            FiPilotClosedLabelEntry(
                cue_id=cue.cue_id,
                source_span=cue.source_span,
                surface=surface,
                disposition=disposition,
                reason=reason,
                target_work_id=(
                    FI_PILOT_TARGET_WORK_ID
                    if disposition is FiPilotLabelDisposition.ACCEPTED
                    else ""
                ),
                target_address=(
                    (("section", "2"),)
                    if disposition is FiPilotLabelDisposition.ACCEPTED
                    else ()
                ),
            )
            for cue, (_, _, surface, disposition, reason) in zip(
                relevant_cues,
                _DECLARED_LABEL_ROWS,
                strict=True,
            )
        )
        return FiPilotClosedLabelAccount(
            occurrence_account_root=occurrence_result.occurrence_account_root,
            cue_account_root=cue_result.cue_account_root,
            source_unit_id=occurrence_result.source_unit.source_unit_id,
            raw_xml_root=occurrence_result.extraction.raw_xml_root,
            structural_locator=occurrence_result.extraction.structural_locator,
            extraction_profile=occurrence_result.source_unit.extraction_profile,
            quote_hash=occurrence_result.extraction.canonical_text_hash,
            target_work_id=FI_PILOT_TARGET_WORK_ID,
            target_work_href="/akn/fi/act/statute/1995/283",
            entries=entries,
        )
    except (FiPilotClosedLabelAccountError, TypeError, ValueError) as exc:
        return FiPilotClosedLabelAccountRejection(
            code="fi_pilot_closed_label_account_rejected",
            message=str(exc)[:300],
            source_snippet=snippet,
        )


def _verification(
    *,
    verification_status: FiPilotLabelVerificationStatus,
    account: FiPilotClosedLabelAccount,
    policy: FiPilotLabelTrustPolicy | None,
    attestation: FiPilotClosedLabelAttestation | None,
    reason_code: str,
    reason: str,
) -> FiPilotLabelAttestationVerification:
    return FiPilotLabelAttestationVerification(
        verification_status=verification_status,
        account_root=account.recompute_account_root(),
        trust_policy_root=policy.policy_root if policy is not None else "",
        attestation_id=(
            attestation.attestation_id if attestation is not None else ""
        ),
        reason_code=reason_code,
        reason=reason,
    )


def verify_fi_pilot_closed_label_attestation(
    account: FiPilotClosedLabelAccount,
    policy: FiPilotLabelTrustPolicy | None,
    attestation: FiPilotClosedLabelAttestation | None,
) -> FiPilotLabelAttestationVerification:
    """Fresh-check bindings and test the signature under the supplied key.

    This function does not admit the key, identify the adjudicator, or close
    the human-review residual.  Those require a later independent policy-root
    admission boundary.
    """

    if type(account) is not FiPilotClosedLabelAccount:
        raise TypeError("account must be exactly FiPilotClosedLabelAccount")
    try:
        fresh = FiPilotClosedLabelAccount(
            occurrence_account_root=account.occurrence_account_root,
            cue_account_root=account.cue_account_root,
            source_unit_id=account.source_unit_id,
            raw_xml_root=account.raw_xml_root,
            structural_locator=account.structural_locator,
            extraction_profile=account.extraction_profile,
            quote_hash=account.quote_hash,
            target_work_id=account.target_work_id,
            target_work_href=account.target_work_href,
            entries=account.entries,
        )
    except (FiPilotClosedLabelAccountError, TypeError, ValueError) as exc:
        return _verification(
            verification_status=FiPilotLabelVerificationStatus.ATTESTATION_REJECTED,
            account=account,
            policy=policy,
            attestation=attestation,
            reason_code="fi_pilot_label_account_live_rebuild_failed",
            reason=str(exc)[:300],
        )
    if (
        account.account_root != fresh.account_root
        or account.presentation_root != fresh.presentation_root
    ):
        return _verification(
            verification_status=FiPilotLabelVerificationStatus.ATTESTATION_REJECTED,
            account=fresh,
            policy=policy,
            attestation=attestation,
            reason_code="fi_pilot_label_account_cached_root_stale",
            reason="supplied account roots differ from live reconstruction",
        )
    if (
        policy is not None
        and type(policy) is not FiPilotLabelTrustPolicy
    ) or (
        attestation is not None
        and type(attestation) is not FiPilotClosedLabelAttestation
    ):
        return _verification(
            verification_status=FiPilotLabelVerificationStatus.ATTESTATION_REJECTED,
            account=fresh,
            policy=None,
            attestation=None,
            reason_code="fi_pilot_label_attestation_wrong_runtime_type",
            reason="policy and attestation must use their exact registered carriers",
        )
    if (
        policy is not None
        and policy.policy_root != policy.recompute_policy_root()
    ):
        return _verification(
            verification_status=FiPilotLabelVerificationStatus.ATTESTATION_REJECTED,
            account=fresh,
            policy=policy,
            attestation=attestation,
            reason_code="fi_pilot_label_trust_policy_cached_root_stale",
            reason="supplied trust-policy root differs from live reconstruction",
        )
    if (
        attestation is not None
        and attestation.attestation_id != attestation.recompute_attestation_id()
    ):
        return _verification(
            verification_status=FiPilotLabelVerificationStatus.ATTESTATION_REJECTED,
            account=fresh,
            policy=policy,
            attestation=attestation,
            reason_code="fi_pilot_label_attestation_cached_root_stale",
            reason="supplied attestation identity differs from live reconstruction",
        )
    if policy is None or attestation is None:
        return _verification(
            verification_status=FiPilotLabelVerificationStatus.ATTESTATION_MISSING,
            account=fresh,
            policy=policy,
            attestation=attestation,
            reason_code="fi_pilot_human_target_cue_attestation_missing",
            reason=(
                "no supplied key descriptor and detached attestation were "
                "available for cryptographic checking"
            ),
        )
    expected_bindings = (
        (attestation.account_root, fresh.account_root),
        (attestation.presentation_root, fresh.presentation_root),
        (attestation.trust_policy_root, policy.policy_root),
        (attestation.adjudicator_id, policy.adjudicator_id),
        (attestation.statement, FI_PILOT_LABEL_ATTESTATION_STATEMENT),
    )
    if any(actual != expected for actual, expected in expected_bindings):
        return _verification(
            verification_status=FiPilotLabelVerificationStatus.ATTESTATION_REJECTED,
            account=fresh,
            policy=policy,
            attestation=attestation,
            reason_code="fi_pilot_label_attestation_binding_mismatch",
            reason="attestation does not bind the live account, policy, or exact proposition",
        )
    if (
        attestation.verdict
        is not FiPilotLabelAttestationVerdict.LABEL_COMPLETE_HUMAN_ATTESTED
    ):
        return _verification(
            verification_status=FiPilotLabelVerificationStatus.ATTESTATION_REJECTED,
            account=fresh,
            policy=policy,
            attestation=attestation,
            reason_code="fi_pilot_label_attestation_not_complete",
            reason="human verdict did not attest label-account completeness",
        )
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey,
        )
    except ImportError:
        return _verification(
            verification_status=FiPilotLabelVerificationStatus.ATTESTATION_REJECTED,
            account=fresh,
            policy=policy,
            attestation=attestation,
            reason_code="fi_pilot_label_signature_verifier_unavailable",
            reason="install the lawvm attestation extra to verify Ed25519 evidence",
        )
    public_key = base64.b64decode(policy.public_key_b64, validate=True)
    signature = base64.b64decode(attestation.signature_b64, validate=True)
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(
            signature,
            attestation.signing_payload(),
        )
    except (InvalidSignature, ValueError):
        return _verification(
            verification_status=FiPilotLabelVerificationStatus.ATTESTATION_REJECTED,
            account=fresh,
            policy=policy,
            attestation=attestation,
            reason_code="fi_pilot_label_signature_invalid",
            reason="Ed25519 signature is invalid under the supplied key",
        )
    return _verification(
        verification_status=(
            FiPilotLabelVerificationStatus.SIGNATURE_VALID_UNDER_SUPPLIED_POLICY
        ),
        account=fresh,
        policy=policy,
        attestation=attestation,
        reason_code="fi_pilot_label_signature_valid_under_supplied_policy",
        reason=(
            "Ed25519 signature is valid under the caller-supplied key; "
            "policy admission and adjudicator identity remain unproved"
        ),
    )


__all__ = [
    "FI_PILOT_LABEL_ACCOUNT_RULE_ID",
    "FI_PILOT_LABEL_ATTESTATION_PROTOCOL_ID",
    "FI_PILOT_LABEL_ATTESTATION_STATEMENT",
    "FI_PILOT_LABEL_PRESENTATION_PROFILE",
    "FiPilotClosedLabelAccount",
    "FiPilotClosedLabelAccountError",
    "FiPilotClosedLabelAccountRejection",
    "FiPilotClosedLabelAccountResult",
    "FiPilotClosedLabelAttestation",
    "FiPilotClosedLabelEntry",
    "FiPilotLabelAttestationVerdict",
    "FiPilotLabelAttestationVerification",
    "FiPilotLabelAttestationVerificationResult",
    "FiPilotLabelDisposition",
    "FiPilotLabelTrustPolicy",
    "FiPilotLabelVerificationStatus",
    "build_fi_2000_1021_closed_label_account",
    "verify_fi_pilot_closed_label_attestation",
]
