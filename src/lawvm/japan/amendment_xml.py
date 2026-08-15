"""Observation-only parser for Japanese Law XML amendment containers.

Some e-Gov XML manifestations expose ``AmendProvision`` or ``NewProvision``
containers.  They are useful source-language evidence and family census
inputs, but a consolidated/keeper XML is not by itself an enacted amendment
instruction.  This module therefore emits typed candidates and residuals with
``replay_authorized=False``; a later source-profile admission must still bind
an enacted manifestation and a temporal proof before lowering.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib

from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.stage_result import (
    AuthoritySurface,
    CoverageCertificate,
    EvidenceBundle,
    Residual,
    StageResult,
)
from lawvm.japan.law_xml import JPLawDocument, JPXmlNode


@dataclass(frozen=True, slots=True)
class JPXmlAmendmentCandidate:
    """One XML amendment container retained as a non-authorizing candidate."""

    candidate_id: str
    source_locator: str
    source_revision_id: str
    source_law_id: str
    source_path: tuple[int, ...]
    source_tag: str
    source_role: str
    target_work_text: str
    payload_text: str
    sentence_count: int
    action_family: str
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        values = (
            ("candidate_id", self.candidate_id),
            ("source_locator", self.source_locator),
            ("source_revision_id", self.source_revision_id),
            ("source_law_id", self.source_law_id),
            ("source_tag", self.source_tag),
            ("source_role", self.source_role),
            ("action_family", self.action_family),
        )
        for name, value in values:
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPXmlAmendmentCandidate.{name} must be non-empty text")
        if type(self.sentence_count) is not int or self.sentence_count < 0:
            raise ValueError("JPXmlAmendmentCandidate.sentence_count must be non-negative")
        if not isinstance(self.replay_authorized, bool):
            raise TypeError("JPXmlAmendmentCandidate.replay_authorized must be boolean")
        if self.replay_authorized:
            raise ValueError("XML amendment observations cannot authorize replay")
        object.__setattr__(self, "source_path", tuple(self.source_path))

    def as_dict(self) -> dict[str, object]:
        return {
            "candidate_id": self.candidate_id,
            "source_locator": self.source_locator,
            "source_revision_id": self.source_revision_id,
            "source_law_id": self.source_law_id,
            "source_path": list(self.source_path),
            "source_tag": self.source_tag,
            "source_role": self.source_role,
            "target_work_text": self.target_work_text,
            "payload_text": self.payload_text,
            "sentence_count": self.sentence_count,
            "action_family": self.action_family,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class JPXmlAmendmentParse:
    """Typed XML amendment candidates plus family-accounting metadata."""

    source_locator: str
    source_law_id: str
    candidates: tuple[JPXmlAmendmentCandidate, ...]
    scanned_container_count: int
    family_counts: tuple[tuple[str, int], ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "candidates", tuple(self.candidates))
        object.__setattr__(self, "family_counts", tuple(self.family_counts))
        if self.scanned_container_count < len(self.candidates):
            raise ValueError("scanned XML containers cannot be fewer than candidates")

    @property
    def replay_authorized(self) -> bool:
        return False

    def as_dict(self) -> dict[str, object]:
        return {
            "source_locator": self.source_locator,
            "source_law_id": self.source_law_id,
            "candidate_count": len(self.candidates),
            "scanned_container_count": self.scanned_container_count,
            "family_counts": {key: count for key, count in self.family_counts},
            "replay_authorized": self.replay_authorized,
            "candidates": [candidate.as_dict() for candidate in self.candidates],
        }


def parse_japanese_xml_amendments(
    document: JPLawDocument,
) -> StageResult[JPXmlAmendmentParse]:
    """Extract XML amendment containers without assigning legal effect.

    Candidate identity prefers a source ``eId``/``id`` discriminator and falls
    back to a content digest plus duplicate ordinal.  The XML path is retained
    as evidence only; it is not used as a durable legal identity.
    """
    containers: list[JPXmlNode] = []

    def visit(node: JPXmlNode) -> None:
        if node.role in {"amend_provision", "new_provision"}:
            containers.append(node)
        for child in node.children:
            visit(child)

    visit(document.root)
    seen: Counter[tuple[str, str]] = Counter()
    candidates: list[JPXmlAmendmentCandidate] = []
    residuals: list[Residual] = []
    for node in containers:
        attributes = node.attributes_dict()
        role = node.role
        source_tag = node.source_tag
        sentence_count = sum(
            1 for child in node.descendants() if child.role == "amend_provision_sentence"
        )
        payload_children = node.children
        has_payload = bool(sentence_count or payload_children)
        if not has_payload:
            residuals.append(
                Residual(
                    kind="japan_xml_amendment_payload_missing",
                    reason=(
                        "AmendProvision/NewProvision container has no typed payload "
                        "child; candidate is retained but cannot be lowered"
                    ),
                    scope=document.law_id,
                    source_unit_id=document.source_locator,
                    text=node.surface_text[:400],
                    blocking=True,
                )
            )
        discriminator = attributes.get("eId") or attributes.get("id") or ""
        identity_text = "|".join(
            (role, discriminator, node.surface_text)
        )
        digest = hashlib.sha256(identity_text.encode("utf-8")).hexdigest()[:24]
        key = (role, discriminator or digest)
        ordinal = seen[key]
        seen[key] += 1
        candidate_id = (
            f"jp-xml-amend:{document.law_id}:{document.revision_id.raw}:"
            f"{role}:{discriminator or digest}:{ordinal}"
        )
        candidates.append(
            JPXmlAmendmentCandidate(
                candidate_id=candidate_id,
                source_locator=document.source_locator,
                source_revision_id=document.revision_id.raw,
                source_law_id=document.law_id,
                source_path=node.source_path,
                source_tag=source_tag,
                source_role=role,
                target_work_text=(
                    attributes.get("AmendLawNum")
                    or attributes.get("AmendLawTitle")
                    or ""
                ),
                payload_text=node.surface_text,
                sentence_count=sentence_count,
                action_family=(
                    "xml_amend_provision"
                    if role == "amend_provision"
                    else "xml_new_provision"
                ),
            )
        )
    family_counts = tuple(
        sorted(Counter(candidate.action_family for candidate in candidates).items())
    )
    result = JPXmlAmendmentParse(
        source_locator=document.source_locator,
        source_law_id=document.law_id,
        candidates=tuple(candidates),
        scanned_container_count=len(containers),
        family_counts=family_counts,
    )
    witness = SourceWitness(
        source_role="egov_observed_revision_xml",
        artifact_id=document.law_id,
        source_unit_id=document.source_locator,
        locator=document.source_locator,
        version_id=document.revision_id.raw,
        source_lane="egov_revision_xml",
        digest=DigestWitness(
            digest_algorithm="sha256",
            digest=document.source_sha256,
        ),
        metadata={"phase": "xml_amendment_observation"},
    )
    total = len(containers)
    owned = total - len(residuals)
    return StageResult(
        value=result,
        evidence=EvidenceBundle(witnesses=(witness,)),
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_xml_amendment_containers",
            total=total,
            owned=max(0, owned),
            residual=len(residuals),
            totality_claimed=True,
        ),
        authority=AuthoritySurface(),
    )


__all__ = [
    "JPXmlAmendmentCandidate",
    "JPXmlAmendmentParse",
    "parse_japanese_xml_amendments",
]
