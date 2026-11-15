"""Owned claims for omitted historical table substitutions.

The UK effects feed does not contain every early amendment which established
the table later rows refer to.  This seam admits one deliberately narrow
case: an affecting Act's enacted XML must prove that a complete ``Table``
payload was substituted for the table in one named section.  The claim emits
only the normal typed effect carrier; the ordinary UK compiler still owns
lowering and replay.

This is intentionally separate from the whole-section substitution family.
The payload is a table projection inside a section, so treating it as a
generic section substitution would hide an action/granularity change.  A
non-table or ambiguous payload is rejected with a typed receipt.
"""

import hashlib
import json
import re
from lawvm.core.regex_safety import compile_classifier_regex
from collections.abc import Mapping
from dataclasses import dataclass, field, replace as dc_replace
from typing import Any

from lxml import etree as ET

from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.core.ir import LegalOperation
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.manual_claim_fields import uk_claim_string_field
from lawvm.uk_legislation.historical_source_chain_claim import (
    _normalise_text,
    _source_commencement_date,
    _source_instruction_before_payload,
    _statute_id_from_uri,
)
from lawvm.uk_legislation.phase_discipline import UK_PHASE_EFFECT_METADATA_FRONTEND
from lawvm.uk_legislation.provision_extractor import extract_provision_element_from_bytes
from lawvm.uk_legislation.provenance_notes import (
    NOTE_HISTORICAL_TABLE_REPLACE_SELECTOR,
)
from lawvm.uk_legislation.target_parser import _parse_affected_target
from lawvm.uk_legislation.uk_grafter import _parse_table as _parse_uk_table_payload
from lawvm.uk_legislation.xml_helpers import _tag, _text_content

HISTORICAL_TABLE_CHAIN_SUBSTITUTION_CLAIM_KIND = (
    "historical_table_chain_substitution"
)
HISTORICAL_TABLE_CHAIN_SUBSTITUTION_PROOF_SEMANTIC = (
    "historical_table_chain_substitution_claim"
)
CLAIM_VALIDATED_RULE_ID = "uk_historical_table_chain_substitution_claim_validated"
CLAIM_REJECTED_SCHEMA_RULE_ID = (
    "uk_historical_table_chain_substitution_claim_rejected_schema"
)
CLAIM_REJECTED_SOURCE_MISSING_RULE_ID = (
    "uk_historical_table_chain_substitution_claim_rejected_source_missing"
)
CLAIM_REJECTED_SOURCE_HASH_RULE_ID = (
    "uk_historical_table_chain_substitution_claim_rejected_source_hash"
)
CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID = (
    "uk_historical_table_chain_substitution_claim_rejected_source_shape"
)
CLAIM_REJECTED_COMMENCEMENT_RULE_ID = (
    "uk_historical_table_chain_substitution_claim_rejected_commencement"
)
CLAIM_REJECTED_COMMENCEMENT_SOURCE_RULE_ID = (
    "uk_historical_table_chain_substitution_claim_rejected_commencement_source"
)
CLAIM_REJECTED_STATUTE_RULE_ID = (
    "uk_historical_table_chain_substitution_claim_rejected_statute"
)
EFFECT_EMITTED_RULE_ID = "uk_historical_table_chain_substitution_effect_emitted"
WITHHELD_RULE_ID = "uk_historical_table_chain_substitution_withheld"
DUPLICATE_RULE_ID = (
    "uk_historical_table_chain_substitution_duplicate_effect_rejected"
)
HISTORICAL_TABLE_CHAIN_REPLAY_RULE_ID = (
    "uk_historical_table_chain_substitution_unique_descendant_replay"
)
HISTORICAL_TABLE_CHAIN_PAYLOAD_REJECTED_RULE_ID = (
    "uk_historical_table_chain_substitution_payload_preparation_rejected"
)

_STATUTE_ID_RE = compile_classifier_regex(
    r"(?P<slug>[A-Za-z0-9-]+)/(?P<year>\d{4})/(?P<number>\d+)",
    classifier_id="uk_legislation.historical_table_chain_claim.statute_id_re",
    enable_prefilter=True
)


def _class_for_statute(statute_id: str) -> str:
    slug = str(statute_id or "").split("/", 1)[0].lower()
    if slug == "ukpga":
        return "UnitedKingdomPublicGeneralAct"
    if slug == "uksi":
        return "UnitedKingdomStatutoryInstrument"
    return ""


@dataclass(frozen=True, slots=True)
class HistoricalTableChainSubstitutionClaim:
    """Source-pinned claim for one exact table substitution."""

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
    # The enactment date is a witness only for the date.  This second witness
    # proves that the named source provision was in force on that date.
    commencement_source_statute_id: str
    commencement_source_provision: str
    commencement_source_snippet: str
    commencement_source_sha256: str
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
            "effect_type": self.effect_type,
            "affected_provisions": self.affected_provisions,
            "effective_date": self.effective_date,
            "source_snippet": self.source_snippet,
            "commencement_snippet": self.commencement_snippet,
            "source_sha256": self.source_sha256,
            "commencement_source_statute_id": self.commencement_source_statute_id,
            "commencement_source_provision": self.commencement_source_provision,
            "commencement_source_snippet": self.commencement_source_snippet,
            "commencement_source_sha256": self.commencement_source_sha256,
            "rationale": self.rationale,
            "claimant": self.claimant,
            "claim_status": self.claim_status,
        }


@dataclass(frozen=True, slots=True)
class HistoricalTableChainSubstitutionValidation:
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
class HistoricalTableChainSubstitutionGateResult:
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
            "proof_semantic": HISTORICAL_TABLE_CHAIN_SUBSTITUTION_PROOF_SEMANTIC,
            "owner_phase": UK_PHASE_EFFECT_METADATA_FRONTEND,
        }


@dataclass(frozen=True, slots=True)
class HistoricalTableChainSubstitutionOperationPreparation:
    """Typed result of preparing a validated claim's structural table payload."""

    operations: tuple[LegalOperation, ...]
    prepared: bool
    rule_id: str
    reason: str
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "family": "historical_table_chain_substitution",
            "phase": "lower",
            "reason": self.reason,
            "blocking": not self.prepared,
            "strict_disposition": "proceed" if self.prepared else "block",
            "prepared": self.prepared,
            "operation_count": len(self.operations),
            **dict(self.detail),
        }


def claim_from_dict(
    row: Mapping[str, object],
) -> HistoricalTableChainSubstitutionClaim:
    if not isinstance(row, Mapping):
        raise ValueError("historical table-chain claim row must be an object")
    return HistoricalTableChainSubstitutionClaim(
        claim_id=uk_claim_string_field(row, "claim_id"),
        claim_kind=uk_claim_string_field(row, "claim_kind"),
        statute_id=uk_claim_string_field(row, "statute_id"),
        source_statute_id=uk_claim_string_field(row, "source_statute_id"),
        source_provision=uk_claim_string_field(row, "source_provision"),
        effect_type=uk_claim_string_field(row, "effect_type"),
        affected_provisions=uk_claim_string_field(row, "affected_provisions"),
        effective_date=uk_claim_string_field(row, "effective_date"),
        source_snippet=uk_claim_string_field(row, "source_snippet"),
        commencement_snippet=uk_claim_string_field(row, "commencement_snippet"),
        source_sha256=uk_claim_string_field(row, "source_sha256"),
        commencement_source_statute_id=uk_claim_string_field(
            row, "commencement_source_statute_id"
        ),
        commencement_source_provision=uk_claim_string_field(
            row, "commencement_source_provision"
        ),
        commencement_source_snippet=uk_claim_string_field(
            row, "commencement_source_snippet"
        ),
        commencement_source_sha256=uk_claim_string_field(
            row, "commencement_source_sha256"
        ),
        rationale=uk_claim_string_field(row, "rationale"),
        claimant=uk_claim_string_field(row, "claimant"),
        claim_status=uk_claim_string_field(row, "claim_status", default="proposed"),
    )


def _base(claim: HistoricalTableChainSubstitutionClaim) -> dict[str, Any]:
    return {
        "claim_id": claim.claim_id,
        "statute_id": claim.statute_id,
        "source_statute_id": claim.source_statute_id,
        "proof_semantic": HISTORICAL_TABLE_CHAIN_SUBSTITUTION_PROOF_SEMANTIC,
    }


def _schema_error(claim: HistoricalTableChainSubstitutionClaim) -> str:
    if claim.claim_kind != HISTORICAL_TABLE_CHAIN_SUBSTITUTION_CLAIM_KIND:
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
        ("commencement_source_statute_id", claim.commencement_source_statute_id),
        ("commencement_source_provision", claim.commencement_source_provision),
        ("commencement_source_snippet", claim.commencement_source_snippet),
        ("commencement_source_sha256", claim.commencement_source_sha256),
    )
    for name, value in required:
        if not str(value).strip():
            return f"missing {name}"
    if not re.fullmatch(r"[A-Za-z0-9-]+/\d{4}/\d+", claim.statute_id):
        return "statute_id is not a statute identity"
    if not re.fullmatch(r"[A-Za-z0-9-]+/\d{4}/\d+", claim.source_statute_id):
        return "source_statute_id is not a statute identity"
    if not re.fullmatch(
        r"[A-Za-z0-9-]+/\d{4}/\d+", claim.commencement_source_statute_id
    ):
        return "commencement_source_statute_id is not a statute identity"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", claim.effective_date):
        return f"effective_date is not ISO date {claim.effective_date!r}"
    for field_name, value in (
        ("source_sha256", claim.source_sha256),
        ("commencement_source_sha256", claim.commencement_source_sha256),
    ):
        if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
            return f"{field_name} must be a 64-character hexadecimal digest"
    if claim.effect_type.strip().lower() != "substituted":
        return "historical table-chain claims require effect_type='substituted'"
    return ""


def _target_section_label(claim: HistoricalTableChainSubstitutionClaim) -> str:
    try:
        address = _parse_affected_target(claim.affected_provisions)
    except (TypeError, ValueError):
        return ""
    if len(address.path) != 2 or address.path[0][0] != "section":
        return ""
    if address.path[1] != ("subsection", "table"):
        return ""
    return _normalise_text(address.path[0][1])


def _table_shape(payload: ET._Element) -> tuple[bool, dict[str, Any]]:
    tabular = [child for child in payload if _tag(child) == "Tabular"]
    if len(tabular) != 1:
        return False, {"tabular_count": len(tabular)}
    table_nodes = [child for child in tabular[0] if _tag(child) == "table"]
    if len(table_nodes) != 1:
        return False, {"table_count": len(table_nodes)}
    table = table_nodes[0]
    title_nodes = [child for child in tabular[0] if _tag(child) == "Title"]
    title = _normalise_text(_text_content(title_nodes[0])) if len(title_nodes) == 1 else ""
    sections = {_tag(child) for child in table}
    if "tbody" not in sections:
        return False, {"table_title": title, "table_children": sorted(sections)}
    return title.upper() == "TABLE", {
        "table_title": title,
        "table_children": sorted(sections),
        "tbody_rows": sum(1 for child in table if _tag(child) == "tbody" for _ in child),
    }


def _validate_commencement_source(
    claim: HistoricalTableChainSubstitutionClaim,
    *,
    commencement_source_bytes: bytes | None,
) -> tuple[bool, str, dict[str, Any]]:
    if commencement_source_bytes is None:
        return False, "commencement source bytes are absent from the archive", {}
    digest = hashlib.sha256(commencement_source_bytes).hexdigest()
    if digest.lower() != claim.commencement_source_sha256.lower():
        return (
            False,
            "commencement source bytes do not match the pinned SHA-256",
            {
                "actual_commencement_source_sha256": digest,
                "expected_commencement_source_sha256": claim.commencement_source_sha256,
            },
        )
    try:
        root = parse_corpus_xml(commencement_source_bytes)
    except ET.XMLSyntaxError as exc:
        return False, "commencement source XML could not be parsed", {"parse_error": str(exc)[:300]}
    source_id = _statute_id_from_uri(
        root.get("IdURI") or root.get("DocumentURI") or ""
    )
    if source_id != claim.commencement_source_statute_id.lower():
        return (
            False,
            "commencement source identity does not match the claim",
            {"commencement_source_document_id": source_id},
        )
    provision = extract_provision_element_from_bytes(
        commencement_source_bytes,
        claim.commencement_source_provision,
        root=root,
    )
    if provision is None:
        return (
            False,
            "commencement source provision is absent from the source XML",
            {"commencement_source_provision": claim.commencement_source_provision},
        )
    provision_text = _normalise_text(_text_content(provision))
    snippet = _normalise_text(claim.commencement_source_snippet)
    if snippet not in provision_text:
        return (
            False,
            "commencement source snippet is absent from the named provision",
            {"commencement_provision_preview": provision_text[:400]},
        )
    return True, "named commencement provision proves applicability", {
        "commencement_source_sha256": digest,
        "commencement_source_provision": claim.commencement_source_provision,
    }


def validate_historical_table_chain_substitution_claim(
    claim: HistoricalTableChainSubstitutionClaim,
    *,
    source_bytes: bytes | None,
    commencement_source_bytes: bytes | None = None,
    expected_statute_id: str | None = None,
) -> HistoricalTableChainSubstitutionValidation:
    """Validate one table claim against exact archived source bytes."""

    base = _base(claim)
    schema_error = _schema_error(claim)
    if schema_error:
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SCHEMA_RULE_ID,
            reason=schema_error,
            **base,
        )
    if expected_statute_id and claim.statute_id != expected_statute_id:
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_STATUTE_RULE_ID,
            reason="claim statute_id does not match the compile target",
            detail={"expected_statute_id": expected_statute_id},
            **base,
        )
    if source_bytes is None:
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_MISSING_RULE_ID,
            reason="the table-chain affecting-act XML is absent from the archive",
            **base,
        )
    digest = hashlib.sha256(source_bytes).hexdigest()
    if digest.lower() != claim.source_sha256.lower():
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_HASH_RULE_ID,
            reason="source bytes do not match the claim's pinned SHA-256 digest",
            detail={"actual_sha256": digest, "expected_sha256": claim.source_sha256},
            **base,
        )
    try:
        root = parse_corpus_xml(source_bytes)
    except ET.XMLSyntaxError as exc:
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="source XML could not be parsed for the claimed provision",
            detail={"parse_error": str(exc)[:300]},
            **base,
        )
    source_id = _statute_id_from_uri(
        root.get("IdURI") or root.get("DocumentURI") or ""
    )
    if source_id != claim.source_statute_id.lower():
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_STATUTE_RULE_ID,
            reason="source XML document identity does not match source_statute_id",
            detail={"source_document_id": source_id},
            **base,
        )
    target_label = _target_section_label(claim)
    if not target_label:
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SCHEMA_RULE_ID,
            reason="affected_provisions must resolve to one body section",
            detail={"affected_provisions": claim.affected_provisions[:300]},
            **base,
        )
    payload = extract_provision_element_from_bytes(
        source_bytes, claim.source_provision, root=root
    )
    if payload is None or _tag(payload) != "BlockAmendment":
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="claimed source provision has no structural table BlockAmendment",
            detail={"source_provision": claim.source_provision},
            **base,
        )
    instruction = _source_instruction_before_payload(payload)
    source_snippet = _normalise_text(claim.source_snippet)
    if source_snippet not in instruction:
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="source_snippet is not the instruction immediately owning the payload",
            detail={"instruction_preview": instruction[:500]},
            **base,
        )
    target_match = re.search(r"\btable\s+in\s+section\s+([0-9A-Za-z]+)", source_snippet, re.I)
    if target_match is None or _normalise_text(target_match.group(1)).lower() != target_label.lower():
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="source instruction does not name the claimed table section",
            detail={"target_label": target_label, "source_snippet": source_snippet[:400]},
            **base,
        )
    table_ok, table_detail = _table_shape(payload)
    if not table_ok:
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="source payload is not exactly one structural Table",
            detail=table_detail,
            **base,
        )
    commencement = _normalise_text(claim.commencement_snippet)
    full_text = _normalise_text(_text_content(root))
    if commencement not in full_text:
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_COMMENCEMENT_RULE_ID,
            reason="commencement snippet is absent from the source XML",
            detail={"commencement_snippet": commencement[:300]},
            **base,
        )
    source_date = _source_commencement_date(commencement)
    if source_date != claim.effective_date:
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_COMMENCEMENT_RULE_ID,
            reason="commencement witness does not resolve to effective_date",
            detail={"source_date": source_date, "effective_date": claim.effective_date},
            **base,
        )
    commencement_ok, commencement_reason, commencement_detail = (
        _validate_commencement_source(
            claim, commencement_source_bytes=commencement_source_bytes
        )
    )
    if not commencement_ok:
        return HistoricalTableChainSubstitutionValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_COMMENCEMENT_SOURCE_RULE_ID,
            reason=commencement_reason,
            detail=commencement_detail,
            **base,
        )
    return HistoricalTableChainSubstitutionValidation(
        validated=True,
        rule_id=CLAIM_VALIDATED_RULE_ID,
        reason=(
            "exact archived bytes prove one named section-table substitution, "
            "its structural table payload, and its commencement witness"
        ),
        detail={
            "source_sha256": digest,
            "source_provision": claim.source_provision,
            "affected_provisions": claim.affected_provisions,
            "table_target_section": target_label,
            "effective_date": claim.effective_date,
            "source_date": source_date,
            **table_detail,
            **commencement_detail,
        },
        **base,
    )


def prepare_historical_table_chain_substitution_operations(
    operations: list[LegalOperation],
    claim: HistoricalTableChainSubstitutionClaim,
    *,
    source_bytes: bytes | None,
) -> HistoricalTableChainSubstitutionOperationPreparation:
    """Prepare one admitted claim's payload for physical table replay.

    The ordinary UK lowerer intentionally represents a logical ``s. N Table``
    target as a subsection text payload.  That representation is unsafe for a
    source-owned *structural* table substitution: enacted XML commonly stores
    the table below a numbered subsection and transparent paragraph carrier.
    This seam parses the exact, already hash-validated source table into the
    canonical ``IRNodeKind.TABLE`` payload and carries a narrow selector for
    replay.  It never chooses a target from rendered/oracle text.
    """

    base_detail = {
        "claim_id": claim.claim_id,
        "source_statute_id": claim.source_statute_id,
        "source_provision": claim.source_provision,
        "affected_provisions": claim.affected_provisions,
    }
    if source_bytes is None:
        return HistoricalTableChainSubstitutionOperationPreparation(
            operations=tuple(),
            prepared=False,
            rule_id=HISTORICAL_TABLE_CHAIN_PAYLOAD_REJECTED_RULE_ID,
            reason="admitted claim source bytes are unavailable during lowering",
            detail=base_detail,
        )
    digest = hashlib.sha256(source_bytes).hexdigest()
    if digest.lower() != claim.source_sha256.lower():
        return HistoricalTableChainSubstitutionOperationPreparation(
            operations=tuple(),
            prepared=False,
            rule_id=HISTORICAL_TABLE_CHAIN_PAYLOAD_REJECTED_RULE_ID,
            reason="lowering source bytes do not match the admitted claim digest",
            detail={
                **base_detail,
                "actual_source_sha256": digest,
                "expected_source_sha256": claim.source_sha256,
            },
        )
    try:
        root = parse_corpus_xml(source_bytes)
    except ET.XMLSyntaxError as exc:
        return HistoricalTableChainSubstitutionOperationPreparation(
            operations=tuple(),
            prepared=False,
            rule_id=HISTORICAL_TABLE_CHAIN_PAYLOAD_REJECTED_RULE_ID,
            reason="admitted claim source XML failed its lowering parse",
            detail={**base_detail, "parse_error": str(exc)[:300]},
        )
    source_element = extract_provision_element_from_bytes(
        source_bytes,
        claim.source_provision,
        root=root,
    )
    if source_element is None or _tag(source_element) != "BlockAmendment":
        return HistoricalTableChainSubstitutionOperationPreparation(
            operations=tuple(),
            prepared=False,
            rule_id=HISTORICAL_TABLE_CHAIN_PAYLOAD_REJECTED_RULE_ID,
            reason="admitted claim source provision no longer exposes BlockAmendment",
            detail=base_detail,
        )
    table_elements = tuple(
        element
        for element in source_element.iter()
        if element is not source_element and _tag(element).lower() == "table"
    )
    if len(table_elements) != 1:
        return HistoricalTableChainSubstitutionOperationPreparation(
            operations=tuple(),
            prepared=False,
            rule_id=HISTORICAL_TABLE_CHAIN_PAYLOAD_REJECTED_RULE_ID,
            reason="admitted claim source payload does not expose exactly one table",
            detail={**base_detail, "table_count": len(table_elements)},
        )
    table_payload = _parse_uk_table_payload(
        table_elements[0],
        None,
        force_active=True,
    )
    if table_payload is None or table_payload.kind is not IRNodeKind.TABLE:
        return HistoricalTableChainSubstitutionOperationPreparation(
            operations=tuple(),
            prepared=False,
            rule_id=HISTORICAL_TABLE_CHAIN_PAYLOAD_REJECTED_RULE_ID,
            reason="admitted claim table could not be lowered to an IR TABLE",
            detail=base_detail,
        )
    row_count = sum(
        1 for child in table_payload.children if child.kind is IRNodeKind.ROW
    )
    if row_count == 0:
        return HistoricalTableChainSubstitutionOperationPreparation(
            operations=tuple(),
            prepared=False,
            rule_id=HISTORICAL_TABLE_CHAIN_PAYLOAD_REJECTED_RULE_ID,
            reason="admitted claim table has no lowerable rows",
            detail={**base_detail, "row_count": row_count},
        )
    target_section = _target_section_label(claim)
    expected_target = (
        ("section", target_section),
        ("subsection", "table"),
    )
    matching = tuple(
        operation
        for operation in operations
        if operation.action is StructuralAction.REPLACE
        and tuple(operation.target.path) == expected_target
    )
    if len(matching) != 1:
        return HistoricalTableChainSubstitutionOperationPreparation(
            operations=tuple(),
            prepared=False,
            rule_id=HISTORICAL_TABLE_CHAIN_PAYLOAD_REJECTED_RULE_ID,
            reason="ordinary lowering did not emit exactly one logical table replace",
            detail={
                **base_detail,
                "expected_target": "/".join(
                    f"{kind}:{label}" for kind, label in expected_target
                ),
                "matching_operation_count": len(matching),
                "ordinary_operation_count": len(operations),
            },
        )
    selector = {
        "rule_id": HISTORICAL_TABLE_CHAIN_REPLAY_RULE_ID,
        "claim_id": claim.claim_id,
        "source_statute_id": claim.source_statute_id,
        "source_provision": claim.source_provision,
        "section_label": target_section,
        "logical_target": claim.affected_provisions,
        "expected_table_count": 1,
        "source_sha256": digest,
        "row_count": row_count,
    }
    selector_note = (
        f"{NOTE_HISTORICAL_TABLE_REPLACE_SELECTOR}"
        f"{json.dumps(selector, ensure_ascii=False, sort_keys=True)}"
    )
    original_payload_attrs = dict(matching[0].payload.attrs) if matching[0].payload else {}
    payload_attrs = dict(table_payload.attrs)
    # Preserve the ordinary lowering's typed witness sidecar when replacing its
    # flat subsection payload with the canonical TABLE payload.  The authority
    # filter reads this carrier; dropping it would turn a source-backed claim
    # into an apparently witness-less operation and reject it in
    # ``source_text_only`` mode.
    if "rewrite_witness" in original_payload_attrs:
        payload_attrs["rewrite_witness"] = original_payload_attrs["rewrite_witness"]
    table_payload = dc_replace(table_payload, attrs=payload_attrs)
    prepared_operations = tuple(
        dc_replace(
            operation,
            payload=table_payload,
            provenance_tags=(*operation.provenance_tags, selector_note),
            witness_rule_id=HISTORICAL_TABLE_CHAIN_REPLAY_RULE_ID,
        )
        if operation is matching[0]
        else operation
        for operation in operations
    )
    return HistoricalTableChainSubstitutionOperationPreparation(
        operations=prepared_operations,
        prepared=True,
        rule_id=HISTORICAL_TABLE_CHAIN_REPLAY_RULE_ID,
        reason="exact pinned table payload prepared for unique physical descendant replay",
        detail={
            **base_detail,
            "source_sha256": digest,
            "section_label": target_section,
            "row_count": row_count,
            "logical_target": claim.affected_provisions,
        },
    )


def build_historical_table_chain_substitution_effect(
    claim: HistoricalTableChainSubstitutionClaim,
) -> UKEffectRecord:
    """Lower a validated table claim to the ordinary typed effect carrier."""

    source_match = _STATUTE_ID_RE.fullmatch(claim.source_statute_id)
    affected_match = _STATUTE_ID_RE.fullmatch(claim.statute_id)
    if source_match is None or affected_match is None:
        raise ValueError("validated table-chain claim has malformed statute identity")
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
        comments=claim.rationale,
    )


def gate_historical_table_chain_substitution_claim(
    claim: HistoricalTableChainSubstitutionClaim,
    *,
    validated: bool,
    duplicate_effect: bool = False,
) -> HistoricalTableChainSubstitutionGateResult:
    """Emit the typed admission receipt; replay consumes only admitted effects."""

    if duplicate_effect:
        return HistoricalTableChainSubstitutionGateResult(
            claim_id=claim.claim_id,
            statute_id=claim.statute_id,
            source_statute_id=claim.source_statute_id,
            emitted=False,
            rule_id=DUPLICATE_RULE_ID,
            reason="claim effect_id already exists in the effect stream; duplicate withheld",
        )
    if not validated:
        return HistoricalTableChainSubstitutionGateResult(
            claim_id=claim.claim_id,
            statute_id=claim.statute_id,
            source_statute_id=claim.source_statute_id,
            emitted=False,
            rule_id=WITHHELD_RULE_ID,
            reason="claim validation failed; no synthetic effect was admitted",
        )
    return HistoricalTableChainSubstitutionGateResult(
        claim_id=claim.claim_id,
        statute_id=claim.statute_id,
        source_statute_id=claim.source_statute_id,
        emitted=True,
        rule_id=EFFECT_EMITTED_RULE_ID,
        reason="validated table-chain claim admitted to the normal effect compiler",
    )
