"""Owned source-chain claims for omitted whole-section substitutions.

The UK effects feed can omit an early substitution that introduced a run of
sections.  This seam admits only a source-pinned, exact multi-section
``BlockAmendment``; the resulting ``UKEffectRecord`` is still lowered by the
ordinary source compiler.  It is deliberately separate from the one-section
insertion claim so action-family intent cannot be silently rewritten.
"""

import functools
import hashlib
import re
from lawvm.core.regex_safety import compile_classifier_regex
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from lxml import etree as ET

from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.manual_claim_fields import uk_claim_string_field
from lawvm.uk_legislation.historical_source_chain_claim import (
    _normalise_text,
    _payload_section_labels,
    _source_commencement_date,
    _source_instruction_before_payload,
    _statute_id_from_uri,
)
from lawvm.uk_legislation.phase_discipline import UK_PHASE_EFFECT_METADATA_FRONTEND
from lawvm.uk_legislation.provision_extractor import extract_provision_element_from_bytes
from lawvm.uk_legislation.target_parser import _parse_affected_target, _split_metadata_provisions
from lawvm.uk_legislation.xml_helpers import _tag, _text_content

HISTORICAL_SOURCE_CHAIN_SUBSTITUTION_CLAIM_KIND = (
    "historical_source_chain_substitution"
)
HISTORICAL_SOURCE_CHAIN_SUBSTITUTION_PROOF_SEMANTIC = (
    "historical_source_chain_substitution_claim"
)
CLAIM_VALIDATED_RULE_ID = "uk_historical_source_chain_substitution_claim_validated"
CLAIM_REJECTED_SCHEMA_RULE_ID = (
    "uk_historical_source_chain_substitution_claim_rejected_schema"
)
CLAIM_REJECTED_SOURCE_MISSING_RULE_ID = (
    "uk_historical_source_chain_substitution_claim_rejected_source_missing"
)
CLAIM_REJECTED_SOURCE_HASH_RULE_ID = (
    "uk_historical_source_chain_substitution_claim_rejected_source_hash"
)
CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID = (
    "uk_historical_source_chain_substitution_claim_rejected_source_shape"
)
CLAIM_REJECTED_COMMENCEMENT_RULE_ID = (
    "uk_historical_source_chain_substitution_claim_rejected_commencement"
)
CLAIM_REJECTED_STATUTE_RULE_ID = (
    "uk_historical_source_chain_substitution_claim_rejected_statute"
)
EFFECT_EMITTED_RULE_ID = "uk_historical_source_chain_substitution_effect_emitted"
WITHHELD_RULE_ID = "uk_historical_source_chain_substitution_withheld"
DUPLICATE_RULE_ID = "uk_historical_source_chain_substitution_duplicate_effect_rejected"
PAYLOAD_LINK_RULE_ID = (
    "uk_historical_source_chain_substitution_schedule_payload_link_validated"
)

_STATUTE_ID_RE = compile_classifier_regex(r"(?P<slug>[A-Za-z0-9-]+)/(?P<year>\d{4})/(?P<number>\d+)", classifier_id="uk_legislation.historical_source_chain_substitution_claim.statute_id_re", enable_prefilter=True)


def _class_for_statute(statute_id: str) -> str:
    slug = str(statute_id or "").split("/", 1)[0].lower()
    if slug == "ukpga":
        return "UnitedKingdomPublicGeneralAct"
    if slug == "uksi":
        return "UnitedKingdomStatutoryInstrument"
    return ""


@dataclass(frozen=True, slots=True)
class HistoricalSourceChainSubstitutionClaim:
    """Source-pinned claim for one exact whole-section substitution run."""

    claim_id: str
    claim_kind: str
    statute_id: str
    source_statute_id: str
    source_provision: str
    effect_type: str
    affected_provisions: str
    effective_date: str
    source_snippet: str
    commencement_snippet: str
    source_sha256: str
    # Most substitutions carry their BlockAmendment directly under the named
    # source provision.  Older Acts sometimes put the instruction in one
    # section and the complete payload in a cited Schedule (for example FA
    # 1976 s.57 → Sch.6).  The explicit second reference keeps that source
    # linkage typed; it is never inferred from the target or current text.
    payload_provision: str = ""
    rationale: str = ""
    claimant: str = ""
    claim_status: str = "proposed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "claim_kind": self.claim_kind,
            "statute_id": self.statute_id,
            "source_statute_id": self.source_statute_id,
            "source_provision": self.source_provision,
            "payload_provision": self.payload_provision,
            "effect_type": self.effect_type,
            "affected_provisions": self.affected_provisions,
            "effective_date": self.effective_date,
            "source_snippet": self.source_snippet,
            "commencement_snippet": self.commencement_snippet,
            "source_sha256": self.source_sha256,
            "rationale": self.rationale,
            "claimant": self.claimant,
            "claim_status": self.claim_status,
        }


@dataclass(frozen=True, slots=True)
class HistoricalSourceChainSubstitutionValidation:
    claim_id: str
    statute_id: str
    source_statute_id: str
    validated: bool
    rule_id: str
    proof_semantic: str
    reason: str
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "claim_id": self.claim_id,
            "statute_id": self.statute_id,
            "source_statute_id": self.source_statute_id,
            "validated": self.validated,
            "rule_id": self.rule_id,
            "proof_semantic": self.proof_semantic,
            "reason": self.reason,
            "owner_phase": UK_PHASE_EFFECT_METADATA_FRONTEND,
        }
        for key in sorted(self.detail):
            row.setdefault(key, self.detail[key])
        return row


@dataclass(frozen=True, slots=True)
class HistoricalSourceChainSubstitutionGateResult:
    claim_id: str
    statute_id: str
    source_statute_id: str
    emitted: bool
    rule_id: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "statute_id": self.statute_id,
            "source_statute_id": self.source_statute_id,
            "emitted": self.emitted,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "proof_semantic": HISTORICAL_SOURCE_CHAIN_SUBSTITUTION_PROOF_SEMANTIC,
            "owner_phase": UK_PHASE_EFFECT_METADATA_FRONTEND,
        }


def claim_from_dict(row: Any) -> HistoricalSourceChainSubstitutionClaim:
    if not isinstance(row, Mapping):
        raise ValueError("historical source-chain substitution claim row must be an object")
    return HistoricalSourceChainSubstitutionClaim(
        claim_id=uk_claim_string_field(row, "claim_id"),
        claim_kind=uk_claim_string_field(row, "claim_kind"),
        statute_id=uk_claim_string_field(row, "statute_id"),
        source_statute_id=uk_claim_string_field(row, "source_statute_id"),
        source_provision=uk_claim_string_field(row, "source_provision"),
        payload_provision=uk_claim_string_field(row, "payload_provision"),
        effect_type=uk_claim_string_field(row, "effect_type"),
        affected_provisions=uk_claim_string_field(row, "affected_provisions"),
        effective_date=uk_claim_string_field(row, "effective_date"),
        source_snippet=uk_claim_string_field(row, "source_snippet"),
        commencement_snippet=uk_claim_string_field(row, "commencement_snippet"),
        source_sha256=uk_claim_string_field(row, "source_sha256"),
        rationale=uk_claim_string_field(row, "rationale"),
        claimant=uk_claim_string_field(row, "claimant"),
        claim_status=uk_claim_string_field(row, "claim_status", default="proposed"),
    )


def _base(claim: HistoricalSourceChainSubstitutionClaim) -> dict[str, Any]:
    return {
        "claim_id": claim.claim_id,
        "statute_id": claim.statute_id,
        "source_statute_id": claim.source_statute_id,
        "proof_semantic": HISTORICAL_SOURCE_CHAIN_SUBSTITUTION_PROOF_SEMANTIC,
    }


def _schema_error(claim: HistoricalSourceChainSubstitutionClaim) -> str:
    if claim.claim_kind != HISTORICAL_SOURCE_CHAIN_SUBSTITUTION_CLAIM_KIND:
        return f"unsupported claim_kind {claim.claim_kind!r}"
    required = (
        ("claim_id", claim.claim_id),
        ("statute_id", claim.statute_id),
        ("source_statute_id", claim.source_statute_id),
        ("source_provision", claim.source_provision),
        ("effect_type", claim.effect_type),
        ("affected_provisions", claim.affected_provisions),
        ("effective_date", claim.effective_date),
        ("source_snippet", claim.source_snippet),
        ("commencement_snippet", claim.commencement_snippet),
        ("source_sha256", claim.source_sha256),
    )
    for name, value in required:
        if not str(value).strip():
            return f"missing {name}"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", claim.effective_date):
        return f"effective_date is not ISO date {claim.effective_date!r}"
    if not re.fullmatch(r"[0-9a-fA-F]{64}", claim.source_sha256):
        return "source_sha256 must be a 64-character hexadecimal digest"
    if claim.effect_type.strip().lower() != "substituted":
        return "historical source-chain substitution claims require effect_type='substituted'"
    if _STATUTE_ID_RE.fullmatch(claim.source_statute_id) is None:
        return "source_statute_id is not a statute identity"
    if _STATUTE_ID_RE.fullmatch(claim.statute_id) is None:
        return "statute_id is not a statute identity"
    return ""


def _target_section_labels(claim: HistoricalSourceChainSubstitutionClaim) -> tuple[str, ...]:
    refs = _split_metadata_provisions(claim.affected_provisions)
    labels: list[str] = []
    for ref in refs:
        try:
            address = _parse_affected_target(ref)
        except (TypeError, ValueError):
            return ()
        if len(address.path) != 1 or address.path[0][0] != "section":
            return ()
        label = _normalise_text(address.path[0][1])
        if not label:
            return ()
        labels.append(label)
    return tuple(labels)


@functools.lru_cache(maxsize=256)
def _schedule_link_pattern(schedule_number: str) -> re.Pattern[str]:
    """Compile the ``set out in Schedule N`` citation matcher once per schedule number."""
    return compile_classifier_regex(
        rf"\b(?:set\s+out\s+in|contained\s+in|specified\s+in)\s+"
        rf"schedule\s*{re.escape(schedule_number)}\b",
        re.I,
        classifier_id="uk_legislation.historical_source_chain_substitution_claim.schedule_link_pattern",
        enable_prefilter=False,
    )


def validate_historical_source_chain_substitution_claim(
    claim: HistoricalSourceChainSubstitutionClaim,
    *,
    source_bytes: bytes | None,
    expected_statute_id: str | None = None,
) -> HistoricalSourceChainSubstitutionValidation:
    base = _base(claim)
    schema_error = _schema_error(claim)
    if schema_error:
        return HistoricalSourceChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SCHEMA_RULE_ID,
            reason=schema_error,
            **base,
        )
    if expected_statute_id and claim.statute_id != expected_statute_id:
        return HistoricalSourceChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_STATUTE_RULE_ID,
            reason="claim statute_id does not match the compile target",
            detail={"expected_statute_id": expected_statute_id},
            **base,
        )
    if source_bytes is None:
        return HistoricalSourceChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_MISSING_RULE_ID,
            reason="the source-chain affecting-act XML is absent from the archive",
            **base,
        )
    digest = hashlib.sha256(source_bytes).hexdigest()
    if digest.lower() != claim.source_sha256.lower():
        return HistoricalSourceChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_HASH_RULE_ID,
            reason="source bytes do not match the claim's pinned SHA-256 digest",
            detail={"actual_sha256": digest, "expected_sha256": claim.source_sha256},
            **base,
        )
    try:
        root = parse_corpus_xml(source_bytes)
    except ET.XMLSyntaxError as exc:
        return HistoricalSourceChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="source XML could not be parsed for the claimed provision",
            detail={"parse_error": str(exc)[:300]},
            **base,
        )
    source_id = _statute_id_from_uri(root.get("IdURI") or root.get("DocumentURI") or "")
    if source_id != claim.source_statute_id.lower():
        return HistoricalSourceChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_STATUTE_RULE_ID,
            reason="source XML document identity does not match source_statute_id",
            detail={"source_document_id": source_id},
            **base,
        )
    target_labels = _target_section_labels(claim)
    if not target_labels or len(set(label.lower() for label in target_labels)) != len(target_labels):
        return HistoricalSourceChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SCHEMA_RULE_ID,
            reason="affected_provisions must name a unique run of body sections",
            detail={"affected_provisions": claim.affected_provisions[:300]},
            **base,
        )
    instruction_element = extract_provision_element_from_bytes(
        source_bytes, claim.source_provision, root=root
    )
    payload = instruction_element
    payload_link_detail: dict[str, Any] = {}
    if claim.payload_provision:
        # A linked schedule payload is admitted only when the named source
        # provision itself carries the citation and the separately named
        # payload resolves to one structural BlockAmendment.  This is a
        # source-to-source proof, not a target/current-text lookup.
        if instruction_element is None:
            return HistoricalSourceChainSubstitutionValidation(
                validated=False,
                rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
                reason="source instruction provision is absent for linked payload",
                detail={"source_provision": claim.source_provision},
                **base,
            )
        instruction_text = _normalise_text(_text_content(instruction_element))
        payload_ref = _normalise_text(claim.payload_provision)
        payload_ref_match = re.fullmatch(r"sch(?:edule)?\.?\s*([0-9]+)", payload_ref, re.I)
        if payload_ref_match is None:
            return HistoricalSourceChainSubstitutionValidation(
                validated=False,
                rule_id=CLAIM_REJECTED_SCHEMA_RULE_ID,
                reason=(
                    "payload_provision must be an explicit Schedule reference "
                    "when source instruction and payload are separated"
                ),
                detail={"payload_provision": claim.payload_provision},
                **base,
            )
        schedule_number = payload_ref_match.group(1)
        schedule_link = _schedule_link_pattern(schedule_number).search(instruction_text)
        if schedule_link is None:
            return HistoricalSourceChainSubstitutionValidation(
                validated=False,
                rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
                reason=(
                    "source instruction does not cite the named Schedule payload"
                ),
                detail={
                    "source_provision": claim.source_provision,
                    "payload_provision": claim.payload_provision,
                    "instruction_preview": instruction_text[:400],
                },
                **base,
            )
        payload = extract_provision_element_from_bytes(
            source_bytes, claim.payload_provision, root=root
        )
        payload_link_detail = {
            "payload_link_rule_id": PAYLOAD_LINK_RULE_ID,
            "payload_provision": claim.payload_provision,
            "payload_link_witness": schedule_link.group(0),
        }
    if payload is None or _tag(payload) != "BlockAmendment":
        return HistoricalSourceChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="claimed source provision has no structural BlockAmendment payload",
            detail={"source_provision": claim.source_provision},
            **base,
        )
    payload_labels = _payload_section_labels(payload)
    if tuple(label.lower() for label in payload_labels) != tuple(
        label.lower() for label in target_labels
    ):
        return HistoricalSourceChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="source payload section labels do not exactly match affected_provisions",
            detail={"payload_section_labels": payload_labels, "target_labels": target_labels},
            **base,
        )
    instruction = (
        _normalise_text(_text_content(instruction_element))
        if claim.payload_provision and instruction_element is not None
        else _source_instruction_before_payload(payload)
    )
    if _normalise_text(claim.source_snippet) not in instruction:
        return HistoricalSourceChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="source_snippet is not the instruction immediately owning the payload",
            detail={"instruction_preview": instruction[:400]},
            **base,
        )
    commencement = _normalise_text(claim.commencement_snippet)
    full_text = _normalise_text(_text_content(root))
    if commencement not in full_text:
        return HistoricalSourceChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_COMMENCEMENT_RULE_ID,
            reason="commencement_snippet is absent from the source XML",
            detail={"commencement_snippet": commencement[:300]},
            **base,
        )
    source_date = _source_commencement_date(commencement)
    if source_date != claim.effective_date:
        return HistoricalSourceChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_COMMENCEMENT_RULE_ID,
            reason="commencement witness does not resolve to effective_date",
            detail={"source_date": source_date, "effective_date": claim.effective_date},
            **base,
        )
    return HistoricalSourceChainSubstitutionValidation(
        validated=True,
        rule_id=CLAIM_VALIDATED_RULE_ID,
        reason=(
            "exact archived affecting-act bytes prove the source provision, the "
            "ordered whole-section substitution payload, and its commencement date"
        ),
        detail={
            "source_sha256": digest,
            "source_provision": claim.source_provision,
            "affected_provisions": claim.affected_provisions,
            "payload_section_labels": payload_labels,
            "effective_date": claim.effective_date,
            "source_date": source_date,
            **payload_link_detail,
        },
        **base,
    )


def build_historical_source_chain_substitution_effect(
    claim: HistoricalSourceChainSubstitutionClaim,
) -> UKEffectRecord:
    source_match = _STATUTE_ID_RE.fullmatch(claim.source_statute_id)
    affected_match = _STATUTE_ID_RE.fullmatch(claim.statute_id)
    if source_match is None or affected_match is None:
        raise ValueError("validated source-chain claim has malformed statute identity")
    return UKEffectRecord(
        effect_id=claim.claim_id,
        effect_type=claim.effect_type,
        applied=True,
        requires_applied=False,
        modified=claim.effective_date,
        affected_uri=f"/id/{claim.statute_id}",
        affected_class=_class_for_statute(claim.statute_id),
        affected_year=affected_match.group("year"),
        affected_number=affected_match.group("number"),
        affected_provisions=claim.affected_provisions,
        affecting_uri=f"/id/{claim.source_statute_id}",
        affecting_class=_class_for_statute(claim.source_statute_id),
        affecting_year=source_match.group("year"),
        affecting_number=source_match.group("number"),
        affecting_provisions=claim.source_provision,
        affecting_title="",
        in_force_dates=[
            {"date": claim.effective_date, "applied": "true", "prospective": "false"}
        ],
        source_payload_provision=claim.payload_provision,
        comments=claim.rationale,
    )


def gate_historical_source_chain_substitution_claim(
    claim: HistoricalSourceChainSubstitutionClaim,
    *,
    validated: bool,
    duplicate_effect: bool = False,
) -> HistoricalSourceChainSubstitutionGateResult:
    if duplicate_effect:
        return HistoricalSourceChainSubstitutionGateResult(
            claim_id=claim.claim_id,
            statute_id=claim.statute_id,
            source_statute_id=claim.source_statute_id,
            emitted=False,
            rule_id=DUPLICATE_RULE_ID,
            reason="claim effect_id already exists in the effect stream; duplicate withheld",
        )
    if not validated:
        return HistoricalSourceChainSubstitutionGateResult(
            claim_id=claim.claim_id,
            statute_id=claim.statute_id,
            source_statute_id=claim.source_statute_id,
            emitted=False,
            rule_id=WITHHELD_RULE_ID,
            reason="claim validation failed; no synthetic effect was admitted",
        )
    return HistoricalSourceChainSubstitutionGateResult(
        claim_id=claim.claim_id,
        statute_id=claim.statute_id,
        source_statute_id=claim.source_statute_id,
        emitted=True,
        rule_id=EFFECT_EMITTED_RULE_ID,
        reason="validated source-chain substitution admitted to the normal effect compiler",
    )
