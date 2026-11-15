"""ProposalPackage + ConditionalBranch — "if enacted, then …" product carriers.

A draft bill (Finnish HE luonnos, a draft SI, a COM proposal) is not enacted
law: it is a CONDITIONAL overlay. Its operative core (the lakiehdotus) lowers to
candidate operations that WOULD apply *if* the proposal is enacted; its reasoning
(the perustelut) is a bound, non-operative interpretive attachment (in Finland,
esityöt / travaux préparatoires — authoritative for READING the op, never for
APPLYING it). This module is the jurisdiction-neutral product these lower into.

The one hard invariant (the review §9 authority-laundering countermeasure, and
the branch model): a proposal is NEVER ``effect_execution_authorization`` — a draft may not
mutate the enacted timeline. Only enactment flips that, via a different lane.

Discipline (AGENTS.md §1.9, §1.10): typed frozen carriers; the non-authorization
invariant is enforced in ``__post_init__``, not merely documented.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import override

from lawvm.core.source_document.anchors import SourceAnchor
from lawvm.core.source_document.ir import AssuranceTier, SourceDocumentNode
from lawvm.substrate.canonical_json import JsonValue

def _required_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    if not value:
        raise ValueError(f"{field_name} must be non-empty")
    return value


def _optional_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    return value


def _string_tuple(field_name: str, values: JsonValue) -> tuple[str, ...]:
    if isinstance(values, str) or not isinstance(values, tuple):
        raise TypeError(f"{field_name} must be a tuple of strings")
    if not all(isinstance(value, str) for value in values):
        raise TypeError(f"{field_name} must contain strings")
    return values


def _exact_bool(field_name: str, value: JsonValue) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{field_name} must be a bool")
    return value


class ProposalAuthorityStatus(Enum):
    """Lifecycle status of a proposal — rises from consultation draft to enacted.

    Only ``ENACTED`` may ever be replay-authorized (through the enactment lane,
    not this carrier). Every earlier status is a conditional overlay.
    """

    UNVERIFIED_SOURCE_CLAIM = "unverified_source_claim"
    """The supplied artifact describes a proposal, but lifecycle/authenticity is unverified."""
    CONSULTATION_DRAFT = "consultation_draft"
    """A lausuntokierros draft (HE luonnos) — the lowest, most tentative status."""
    MINISTRY_DRAFT = "ministry_draft"
    GOVERNMENT_BILL = "government_bill"
    """A formally-introduced HE (annettu eduskunnalle)."""
    COMMITTEE_AMENDED = "committee_amended"
    ENACTED = "enacted"
    WITHDRAWN = "withdrawn"

    @property
    def is_enacted(self) -> bool:
        return self is ProposalAuthorityStatus.ENACTED

    @override
    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CandidateOperation:
    """A single proposed operation — "if enacted, do this to that provision".

    A product-facing projection of the operation the deterministic johtolause
    parser (or an adjudicated extraction) recovered from the bill text. It names
    the target statute + provision, the action, and the new/replacement payload,
    and carries its ``assurance_tier`` (a lone deterministic parse is
    ``SINGLE_WITNESS``; a parse the LLM adjudication corroborates is
    ``MULTI_WITNESS_ADJUDICATED``). It is deliberately NOT a replay
    ``LegalOperation`` — it never executes; it describes a conditional effect.
    """

    action: str
    """``StructuralAction`` value: insert / replace / repeal / …"""
    target_statute_id: str
    """The amended statute, e.g. ``"603/2006"`` — empty if unresolved."""
    target_provision_ref: str
    """Human-readable provision locator, e.g. ``"4 §, 5 mom."``."""
    payload_text: str
    """The new / replacement provision text (empty for a repeal)."""
    source_anchor: SourceAnchor
    assurance_tier: AssuranceTier
    raw_johtolause: str = ""
    """Exact codepoint projection of the enacting clause rooted by ``source_anchor``."""

    def __post_init__(self) -> None:
        _required_string("CandidateOperation.action", self.action)
        _optional_string("CandidateOperation.target_statute_id", self.target_statute_id)
        _optional_string("CandidateOperation.target_provision_ref", self.target_provision_ref)
        _optional_string("CandidateOperation.payload_text", self.payload_text)
        _optional_string("CandidateOperation.raw_johtolause", self.raw_johtolause)
        if not isinstance(self.source_anchor, SourceAnchor):
            raise TypeError("CandidateOperation.source_anchor must be a SourceAnchor")
        if not isinstance(self.assurance_tier, AssuranceTier):
            raise TypeError("CandidateOperation.assurance_tier must be an AssuranceTier")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ConditionalBranch:
    """A non-authoritative overlay: "IF ``condition`` THEN ``candidate_ops`` apply".

    The "if enacted, then …" object. ``effect_execution_authorization`` is fixed ``False`` and
    enforced — a conditional branch may never mutate the enacted timeline.
    ``commencement`` is the voimaantulo as read (``""`` = unresolved: a draft's
    date is typically blank or "mahdollisimman pian").
    """

    branch_id: str
    condition: str
    """The activating condition, e.g. "HE VM045:00/2026 enacted as introduced"."""
    candidate_ops: tuple[CandidateOperation, ...]
    authority_status: ProposalAuthorityStatus
    effect_execution_authorization: bool = False
    commencement: str = ""

    def __post_init__(self) -> None:
        _required_string("ConditionalBranch.branch_id", self.branch_id)
        _required_string("ConditionalBranch.condition", self.condition)
        _optional_string("ConditionalBranch.commencement", self.commencement)
        if not isinstance(self.authority_status, ProposalAuthorityStatus):
            raise TypeError(
                "ConditionalBranch.authority_status must be a ProposalAuthorityStatus"
            )
        _exact_bool(
            "ConditionalBranch.effect_execution_authorization",
            self.effect_execution_authorization,
        )
        if self.effect_execution_authorization:
            raise ValueError(
                "ConditionalBranch.effect_execution_authorization must be False — a proposal may "
                "not mutate the enacted timeline (the review §9; the branch model). "
                "Enactment authorizes replay through a different lane, not here."
            )
        if not isinstance(self.candidate_ops, tuple):
            raise TypeError("ConditionalBranch.candidate_ops must be a tuple")
        if not all(isinstance(op, CandidateOperation) for op in self.candidate_ops):
            raise TypeError(
                "ConditionalBranch.candidate_ops must be a tuple of CandidateOperation"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProposalPackage:
    """A draft's operative branches + its bound interpretive-reasoning attachment.

    ``branches`` is the tuple of operative "if enacted" overlays — ONE per
    lakiehdotus law (a real HE proposes 1–44 laws, each with its own johtolause,
    target statute and voimaantulo). A single-law bill is a 1-tuple; a non-HE
    document is the empty tuple. ``reasoning_root`` is the perustelut subtree — a
    non-operative, source-anchored interpretive attachment (esityöt), bound to the
    branches but never lowered to an op. Together they answer "what would change,
    and why / with what expected effects".
    """

    proposal_id: str
    """Stable id, e.g. ``"fi:he:VM045:00/2026"``."""
    source_manifestation_digests: tuple[str, ...]
    branches: tuple[ConditionalBranch, ...]
    """One operative overlay per lakiehdotus law (empty for a non-HE document)."""
    reasoning_root: SourceDocumentNode
    """The perustelut (esityöt) subtree — interpretive attachment, non-operative."""
    authority_status: ProposalAuthorityStatus
    effect_execution_authorization: bool = False
    findings: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        _required_string("ProposalPackage.proposal_id", self.proposal_id)
        _string_tuple(
            "ProposalPackage.source_manifestation_digests",
            self.source_manifestation_digests,
        )
        _string_tuple("ProposalPackage.findings", self.findings)
        if not isinstance(self.authority_status, ProposalAuthorityStatus):
            raise TypeError(
                "ProposalPackage.authority_status must be a ProposalAuthorityStatus"
            )
        _exact_bool(
            "ProposalPackage.effect_execution_authorization",
            self.effect_execution_authorization,
        )
        if self.effect_execution_authorization:
            raise ValueError(
                "ProposalPackage.effect_execution_authorization must be False until the proposal "
                "is enacted (via the enactment lane, not this carrier)."
            )
        if not isinstance(self.branches, tuple):
            raise TypeError("ProposalPackage.branches must be a tuple")
        if not all(isinstance(b, ConditionalBranch) for b in self.branches):
            raise TypeError(
                "ProposalPackage.branches must be a tuple of ConditionalBranch"
            )
        if not isinstance(self.reasoning_root, SourceDocumentNode):
            raise TypeError("ProposalPackage.reasoning_root must be a SourceDocumentNode")
