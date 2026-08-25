"""Claim-specific trusted-computing-base / common-cause manifest.

Internal evidence carrier for one sealed proposition: which codecs, hashes,
producer modules, checker modules, and shared dependencies must be trusted,
which components are diverse or verified, and where explicit common-cause
edges forbid treating producer/checker agreement as independent corroboration.

This module never authorizes mutation, never ratifies a public schema, and
never owns claim-composition status (premise ids are opaque string/hash
references only).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash

SCHEMA_COMPONENT: Final[str] = "lawvm.claim_tcb.component.internal.v0"
SCHEMA_COMMON_CAUSE_EDGE: Final[str] = "lawvm.claim_tcb.common_cause_edge.internal.v0"
SCHEMA_MANIFEST: Final[str] = "lawvm.claim_tcb.manifest.internal.v0"
SCHEMA_EVIDENCE_ATTACHMENT: Final[str] = (
    "lawvm.claim_tcb.evidence_attachment.internal.v0"
)

_DOMAIN_COMPONENT: Final[str] = "claim_tcb_component"
_DOMAIN_EDGE: Final[str] = "claim_tcb_common_cause_edge"
_DOMAIN_MANIFEST: Final[str] = "claim_tcb_manifest"
_DOMAIN_ATTACHMENT: Final[str] = "claim_tcb_evidence_attachment"

# Stable internal claim id for the neutral operation-account root (non-REPLACE).
# Opaque premise reference only — not a META-1 composition owner.
OPERATION_ACCOUNT_CLAIM_ID: Final[str] = (
    "lawvm.core.operation_account.neutral_transition.internal.v0"
)
OPERATION_ACCOUNT_PRODUCER_MODULE: Final[str] = "lawvm.core.operation_account"
OPERATION_ACCOUNT_CHECKER_MODULE: Final[str] = "lawvm.core.operation_account_checker"
SHARED_CANONICAL_JSON_MODULE: Final[str] = "lawvm.substrate.canonical_json"
SHARED_SEMANTIC_HASH_SYMBOL: Final[str] = (
    "lawvm.substrate.canonical_json.semantic_hash"
)


class ClaimTcbError(ValueError):
    """Malformed claim TCB / common-cause carrier."""


class ComponentTrustClass(StrEnum):
    """Per-component posture for one sealed claim (Pro TCB lattice)."""

    TRUSTED = "trusted"
    VERIFIED = "verified"
    DIVERSE = "diverse"
    SHARED_COMMON_CAUSE = "shared_common_cause"
    OUTSIDE_CLAIM = "outside_claim"


class DiversityStatus(StrEnum):
    """Aggregate diversity posture across producer vs checker toolchains."""

    UNASSESSED = "unassessed"
    NONE = "none"
    PARTIAL = "partial"
    FULL = "full"


def _text[T](value: T, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != nfc(value):
        raise ClaimTcbError(f"{field_name} must be canonical NFC text")
    if value != value.strip():
        raise ClaimTcbError(f"{field_name} must not carry surrounding whitespace")
    return value


def _hash[T](value: T, field_name: str) -> str:
    text = _text(value, field_name)
    if len(text) != 71 or not text.startswith("sha256:"):
        raise ClaimTcbError(f"{field_name} must be a sha256 content hash")
    try:
        int(text[7:], 16)
    except ValueError as exc:
        raise ClaimTcbError(f"{field_name} has non-hex digest text") from exc
    return text


def _sorted_unique_texts(
    values: Sequence[str], *, field_name: str
) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise ClaimTcbError(f"{field_name} must be a tuple")
    normalized = tuple(_text(item, f"{field_name}[{index}]") for index, item in enumerate(values))
    if len(set(normalized)) != len(normalized):
        raise ClaimTcbError(f"{field_name} must not contain duplicates")
    return tuple(sorted(normalized))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClaimTcbComponent:
    """One TCB component declared for a sealed claim."""

    component_id: str
    module_id: str
    trust_class: ComponentTrustClass
    role: str
    component_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "component_id", _text(self.component_id, "component_id")
        )
        object.__setattr__(self, "module_id", _text(self.module_id, "module_id"))
        if not isinstance(self.trust_class, ComponentTrustClass):
            raise ClaimTcbError("trust_class must be ComponentTrustClass")
        object.__setattr__(self, "role", _text(self.role, "role"))
        object.__setattr__(
            self, "component_root", leaf_hash(_DOMAIN_COMPONENT, self._body())
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_COMPONENT,
            "component_id": self.component_id,
            "module_id": self.module_id,
            "trust_class": self.trust_class.value,
            "role": self.role,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "component_root": self.component_root}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CommonCauseEdge:
    """Explicit producer↔checker common-cause edge via a shared dependency."""

    left_component_id: str
    right_component_id: str
    shared_dependency_id: str
    reason: str
    edge_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        left = _text(self.left_component_id, "left_component_id")
        right = _text(self.right_component_id, "right_component_id")
        if left == right:
            raise ClaimTcbError("common-cause edge endpoints must differ")
        # Canonical endpoint order so undirected edges hash stably.
        if left > right:
            left, right = right, left
        object.__setattr__(self, "left_component_id", left)
        object.__setattr__(self, "right_component_id", right)
        object.__setattr__(
            self,
            "shared_dependency_id",
            _text(self.shared_dependency_id, "shared_dependency_id"),
        )
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        object.__setattr__(self, "edge_root", leaf_hash(_DOMAIN_EDGE, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_COMMON_CAUSE_EDGE,
            "left_component_id": self.left_component_id,
            "right_component_id": self.right_component_id,
            "shared_dependency_id": self.shared_dependency_id,
            "reason": self.reason,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "edge_root": self.edge_root}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClaimTcbManifest:
    """Claim-specific TCB / common-cause account (evidence only)."""

    claim_id: str
    claim_predicate: str
    components: tuple[ClaimTcbComponent, ...]
    common_cause_edges: tuple[CommonCauseEdge, ...]
    trusted_codec_ids: tuple[str, ...]
    trusted_hash_ids: tuple[str, ...]
    producer_module_ids: tuple[str, ...]
    checker_module_ids: tuple[str, ...]
    shared_dependency_ids: tuple[str, ...]
    outside_claim_component_ids: tuple[str, ...]
    diversity_status: DiversityStatus
    premise_id_ref: str
    premise_digest: str | None = None
    manifest_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "claim_id", _text(self.claim_id, "claim_id"))
        object.__setattr__(
            self, "claim_predicate", _text(self.claim_predicate, "claim_predicate")
        )
        if type(self.components) is not tuple or not self.components:
            raise ClaimTcbError("components must be a non-empty tuple")
        if not all(isinstance(item, ClaimTcbComponent) for item in self.components):
            raise ClaimTcbError("components must contain ClaimTcbComponent only")
        component_ids = tuple(item.component_id for item in self.components)
        if len(set(component_ids)) != len(component_ids):
            raise ClaimTcbError("component_id values must be unique")
        ordered_components = tuple(
            sorted(self.components, key=lambda item: item.component_id)
        )
        object.__setattr__(self, "components", ordered_components)

        if type(self.common_cause_edges) is not tuple:
            raise ClaimTcbError("common_cause_edges must be a tuple")
        if not all(isinstance(item, CommonCauseEdge) for item in self.common_cause_edges):
            raise ClaimTcbError("common_cause_edges must contain CommonCauseEdge only")
        known = {item.component_id for item in ordered_components}
        for edge in self.common_cause_edges:
            if edge.left_component_id not in known or edge.right_component_id not in known:
                raise ClaimTcbError(
                    "common-cause edge endpoints must cite declared components"
                )
            if edge.shared_dependency_id not in self.shared_dependency_ids:
                raise ClaimTcbError(
                    "common-cause shared_dependency_id must appear in "
                    "shared_dependency_ids"
                )
        ordered_edges = tuple(
            sorted(
                self.common_cause_edges,
                key=lambda item: (
                    item.left_component_id,
                    item.right_component_id,
                    item.shared_dependency_id,
                ),
            )
        )
        object.__setattr__(self, "common_cause_edges", ordered_edges)

        object.__setattr__(
            self,
            "trusted_codec_ids",
            _sorted_unique_texts(self.trusted_codec_ids, field_name="trusted_codec_ids"),
        )
        object.__setattr__(
            self,
            "trusted_hash_ids",
            _sorted_unique_texts(self.trusted_hash_ids, field_name="trusted_hash_ids"),
        )
        object.__setattr__(
            self,
            "producer_module_ids",
            _sorted_unique_texts(
                self.producer_module_ids, field_name="producer_module_ids"
            ),
        )
        object.__setattr__(
            self,
            "checker_module_ids",
            _sorted_unique_texts(
                self.checker_module_ids, field_name="checker_module_ids"
            ),
        )
        object.__setattr__(
            self,
            "shared_dependency_ids",
            _sorted_unique_texts(
                self.shared_dependency_ids, field_name="shared_dependency_ids"
            ),
        )
        object.__setattr__(
            self,
            "outside_claim_component_ids",
            _sorted_unique_texts(
                self.outside_claim_component_ids,
                field_name="outside_claim_component_ids",
            ),
        )
        outside = set(self.outside_claim_component_ids)
        if not outside.issubset(known):
            raise ClaimTcbError(
                "outside_claim_component_ids must cite declared components"
            )
        if not isinstance(self.diversity_status, DiversityStatus):
            raise ClaimTcbError("diversity_status must be DiversityStatus")
        object.__setattr__(
            self, "premise_id_ref", _text(self.premise_id_ref, "premise_id_ref")
        )
        if self.premise_digest is not None:
            object.__setattr__(
                self, "premise_digest", _hash(self.premise_digest, "premise_digest")
            )
        object.__setattr__(
            self, "manifest_root", leaf_hash(_DOMAIN_MANIFEST, self._body())
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_MANIFEST,
            "claim_id": self.claim_id,
            "claim_predicate": self.claim_predicate,
            "components": [item.to_canonical_dict() for item in self.components],
            "common_cause_edges": [
                item.to_canonical_dict() for item in self.common_cause_edges
            ],
            "trusted_codec_ids": list(self.trusted_codec_ids),
            "trusted_hash_ids": list(self.trusted_hash_ids),
            "producer_module_ids": list(self.producer_module_ids),
            "checker_module_ids": list(self.checker_module_ids),
            "shared_dependency_ids": list(self.shared_dependency_ids),
            "outside_claim_component_ids": list(self.outside_claim_component_ids),
            "diversity_status": self.diversity_status.value,
            "premise_id_ref": self.premise_id_ref,
            "premise_digest": self.premise_digest,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "manifest_root": self.manifest_root}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClaimTcbEvidenceAttachment:
    """Evidence-only binding of a TCB manifest root to a claim/premise ref.

    Intended for public-reliance / assurance-case envelopes without minting
    mutation authority or owning claim-composition status.
    """

    claim_id: str
    premise_id_ref: str
    tcb_manifest_root: str
    premise_digest: str | None = None
    attachment_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "claim_id", _text(self.claim_id, "claim_id"))
        object.__setattr__(
            self, "premise_id_ref", _text(self.premise_id_ref, "premise_id_ref")
        )
        object.__setattr__(
            self,
            "tcb_manifest_root",
            _hash(self.tcb_manifest_root, "tcb_manifest_root"),
        )
        if self.premise_digest is not None:
            object.__setattr__(
                self, "premise_digest", _hash(self.premise_digest, "premise_digest")
            )
        object.__setattr__(
            self, "attachment_root", leaf_hash(_DOMAIN_ATTACHMENT, self._body())
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EVIDENCE_ATTACHMENT,
            "claim_id": self.claim_id,
            "premise_id_ref": self.premise_id_ref,
            "tcb_manifest_root": self.tcb_manifest_root,
            "premise_digest": self.premise_digest,
            "authorizes_mutation": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "attachment_root": self.attachment_root}


def producer_checker_common_cause_edges(
    manifest: ClaimTcbManifest,
) -> tuple[CommonCauseEdge, ...]:
    """Return common-cause edges that bridge a producer module to a checker module."""

    by_id = {item.component_id: item for item in manifest.components}
    producer_modules = set(manifest.producer_module_ids)
    checker_modules = set(manifest.checker_module_ids)
    bridging: list[CommonCauseEdge] = []
    for edge in manifest.common_cause_edges:
        left = by_id[edge.left_component_id]
        right = by_id[edge.right_component_id]
        left_is_producer = left.module_id in producer_modules
        right_is_producer = right.module_id in producer_modules
        left_is_checker = left.module_id in checker_modules
        right_is_checker = right.module_id in checker_modules
        if (left_is_producer and right_is_checker) or (
            right_is_producer and left_is_checker
        ):
            bridging.append(edge)
    return tuple(bridging)


def independent_corroboration_allowed(manifest: ClaimTcbManifest) -> bool:
    """Whether producer/checker agreement may count as independent corroboration.

    Any explicit producer↔checker common-cause edge defeats independence.
    Aggregate ``diversity_status`` of ``none`` / ``unassessed`` also refuses.
    """

    if manifest.authorizes_mutation is not False:
        raise ClaimTcbError("TCB manifest must never authorize mutation")
    if producer_checker_common_cause_edges(manifest):
        return False
    if manifest.diversity_status in {DiversityStatus.NONE, DiversityStatus.UNASSESSED}:
        return False
    return True


def attach_claim_tcb_evidence(
    manifest: ClaimTcbManifest,
) -> ClaimTcbEvidenceAttachment:
    """Bind a sealed TCB manifest root as non-authorizing evidence."""

    return ClaimTcbEvidenceAttachment(
        claim_id=manifest.claim_id,
        premise_id_ref=manifest.premise_id_ref,
        tcb_manifest_root=manifest.manifest_root,
        premise_digest=manifest.premise_digest,
    )


def build_operation_account_claim_tcb_manifest(
    *,
    premise_digest: str | None = None,
) -> ClaimTcbManifest:
    """TCB account for the neutral operation-account / ordinary-checker pair.

    Marks shared ``canonical_json`` / ``semantic_hash`` as ``shared_common_cause``
    between producer and checker — the classic common-cause surface.
    """

    producer = ClaimTcbComponent(
        component_id="producer.operation_account",
        module_id=OPERATION_ACCOUNT_PRODUCER_MODULE,
        trust_class=ComponentTrustClass.TRUSTED,
        role="producer",
    )
    checker = ClaimTcbComponent(
        component_id="checker.operation_account_ordinary",
        module_id=OPERATION_ACCOUNT_CHECKER_MODULE,
        trust_class=ComponentTrustClass.TRUSTED,
        role="ordinary_checker",
    )
    shared_codec = ClaimTcbComponent(
        component_id="shared.canonical_json",
        module_id=SHARED_CANONICAL_JSON_MODULE,
        trust_class=ComponentTrustClass.SHARED_COMMON_CAUSE,
        role="shared_codec",
    )
    shared_hash = ClaimTcbComponent(
        component_id="shared.semantic_hash",
        module_id=SHARED_SEMANTIC_HASH_SYMBOL,
        trust_class=ComponentTrustClass.SHARED_COMMON_CAUSE,
        role="shared_hash",
    )
    edges = (
        CommonCauseEdge(
            left_component_id=producer.component_id,
            right_component_id=checker.component_id,
            shared_dependency_id=shared_codec.component_id,
            reason=(
                "producer and ordinary checker both import "
                "lawvm.substrate.canonical_json; a corrupted canonicalizer can "
                "make both agree on a wrong account root"
            ),
        ),
        CommonCauseEdge(
            left_component_id=producer.component_id,
            right_component_id=checker.component_id,
            shared_dependency_id=shared_hash.component_id,
            reason=(
                "producer and ordinary checker both call semantic_hash for "
                "account-root commitment; shared hash is not diversity"
            ),
        ),
    )
    return ClaimTcbManifest(
        claim_id=OPERATION_ACCOUNT_CLAIM_ID,
        claim_predicate=(
            "neutral operation-account root reconstructs from typed operation, "
            "outcome, footprints, receipt, and audit evidence"
        ),
        components=(producer, checker, shared_codec, shared_hash),
        common_cause_edges=edges,
        trusted_codec_ids=(SHARED_CANONICAL_JSON_MODULE,),
        trusted_hash_ids=(SHARED_SEMANTIC_HASH_SYMBOL,),
        producer_module_ids=(OPERATION_ACCOUNT_PRODUCER_MODULE,),
        checker_module_ids=(OPERATION_ACCOUNT_CHECKER_MODULE,),
        shared_dependency_ids=(
            shared_codec.component_id,
            shared_hash.component_id,
        ),
        outside_claim_component_ids=(),
        diversity_status=DiversityStatus.NONE,
        premise_id_ref=OPERATION_ACCOUNT_CLAIM_ID,
        premise_digest=premise_digest,
    )
