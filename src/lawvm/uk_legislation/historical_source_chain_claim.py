"""Owned claims for historical UK source-chain insertions.

The UK effects feed is not a complete history of every parent provision.  A
later amendment can therefore refer to a section that is absent from the
enacted base because the act which originally inserted that section is missing
from the archived feed.  This module is the deliberately narrow admission
seam for that gap.

A claim is *not* an alternate replay instruction.  It names an affecting-act
provision, pins the exact archived XML bytes, carries a commencement witness,
and is admitted only after the normal UK source extractor can prove that the
source provision contains one whole-section ``BlockAmendment`` payload.  The
ordinary effect compiler then lowers the resulting typed ``UKEffectRecord``;
the claim never constructs a ``LegalOperation`` itself.

The family admits one ordered run of inserted body sections when the source
payload proves that exact run.  A claim which does not fit that shape is
retained as a typed rejection rather than widened into a guessed parent or a
current/oracle projection.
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
from lawvm.uk_legislation.phase_discipline import UK_PHASE_EFFECT_METADATA_FRONTEND
from lawvm.uk_legislation.provision_extractor import extract_provision_element_from_bytes
from lawvm.uk_legislation.target_parser import (
    _parse_affected_target,
    _split_metadata_provisions,
)
from lawvm.uk_legislation.xml_helpers import _direct_structural_num, _tag, _text_content

HISTORICAL_SOURCE_CHAIN_INSERTION_CLAIM_KIND = (
    "historical_source_chain_insertion"
)
_CLAIM_KINDS = frozenset({HISTORICAL_SOURCE_CHAIN_INSERTION_CLAIM_KIND})

HISTORICAL_SOURCE_CHAIN_INSERTION_PROOF_SEMANTIC = (
    "historical_source_chain_insertion_claim"
)
CLAIM_VALIDATED_RULE_ID = "uk_historical_source_chain_insertion_claim_validated"
CLAIM_REJECTED_SCHEMA_RULE_ID = (
    "uk_historical_source_chain_insertion_claim_rejected_schema"
)
CLAIM_REJECTED_SOURCE_MISSING_RULE_ID = (
    "uk_historical_source_chain_insertion_claim_rejected_source_missing"
)
CLAIM_REJECTED_SOURCE_HASH_RULE_ID = (
    "uk_historical_source_chain_insertion_claim_rejected_source_hash"
)
CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID = (
    "uk_historical_source_chain_insertion_claim_rejected_source_shape"
)
CLAIM_REJECTED_COMMENCEMENT_RULE_ID = (
    "uk_historical_source_chain_insertion_claim_rejected_commencement"
)
CLAIM_REJECTED_COMMENCEMENT_SOURCE_RULE_ID = (
    "uk_historical_source_chain_insertion_claim_rejected_commencement_source"
)
CLAIM_REJECTED_STATUTE_RULE_ID = (
    "uk_historical_source_chain_insertion_claim_rejected_statute"
)
HISTORICAL_SOURCE_CHAIN_INSERTION_EFFECT_EMITTED_RULE_ID = (
    "uk_historical_source_chain_insertion_effect_emitted"
)
HISTORICAL_SOURCE_CHAIN_INSERTION_WITHHELD_RULE_ID = (
    "uk_historical_source_chain_insertion_withheld"
)
HISTORICAL_SOURCE_CHAIN_INSERTION_DUPLICATE_RULE_ID = (
    "uk_historical_source_chain_insertion_duplicate_effect_rejected"
)
HISTORICAL_SOURCE_CHAIN_TAX_YEAR_COMMENCEMENT_RULE_ID = (
    "uk_historical_source_chain_commencement_tax_year_start"
)

_STATUTE_ID_RE = compile_classifier_regex(r"(?P<slug>[A-Za-z0-9-]+)/(?P<year>\d{4})/(?P<number>\d+)", classifier_id="uk_legislation.historical_source_chain_claim.statute_id_re", enable_prefilter=True)
_DATE_WORD_RE = compile_classifier_regex(
    r"\b(?P<day>\d{1,2})(?:st|nd|rd|th)\s+"
    r"(?P<month>January|February|March|April|May|June|July|August|September|October|November|December)\s+"
    r"(?P<year>\d{4})\b",
    re.IGNORECASE,
    classifier_id="uk_legislation.historical_source_chain_claim.date_word_re",
    enable_prefilter=True,
)
_AFTER_DATE_WORD_RE = compile_classifier_regex(
    r"\bafter\s+(?P<day>\d{1,2})(?:st|nd|rd|th)\s+"
    r"(?P<month>January|February|March|April|May|June|July|August|September|October|November|December)\s+"
    r"(?P<year>\d{4})\b",
    re.IGNORECASE,
    classifier_id="uk_legislation.historical_source_chain_claim.after_date_word_re",
    enable_prefilter=True,
)
_TAX_YEAR_EFFECT_RE = compile_classifier_regex(
    r"\bhas\s+effect\s+as\s+respects\s+the\s+year\s+"
    r"(?P<year>\d{4})-(?:\d{2})\b",
    re.IGNORECASE,
    classifier_id="uk_legislation.historical_source_chain_claim.tax_year_effect_re",
    enable_prefilter=True,
)
_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}


def _normalise_text(value: str) -> str:
    return " ".join(str(value or "").replace("\u2014", " ").split()).strip()


def _statute_id_from_uri(uri: str) -> str:
    match = _STATUTE_ID_RE.search(str(uri or ""))
    if match is None:
        return ""
    return f"{match.group('slug').lower()}/{match.group('year')}/{match.group('number')}"


def _class_for_statute(statute_id: str) -> str:
    slug = str(statute_id or "").split("/", 1)[0].lower()
    if slug == "ukpga":
        return "UnitedKingdomPublicGeneralAct"
    if slug == "uksi":
        return "UnitedKingdomStatutoryInstrument"
    return ""


@dataclass(frozen=True, slots=True)
class HistoricalSourceChainInsertionClaim:
    """A source-pinned claim that a missing parent section was inserted."""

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
    rationale: str = ""
    claimant: str = ""
    claim_status: str = "proposed"
    # Some Acts delegate commencement to a later appointed-day order.  The
    # primary affecting-act bytes remain the authority for the mutation; the
    # optional secondary witness is authority only for the date, and is
    # admitted through the same hash/identity/provision gate.
    commencement_source_statute_id: str = ""
    commencement_source_provision: str = ""
    commencement_source_snippet: str = ""
    commencement_source_sha256: str = ""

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
            "rationale": self.rationale,
            "claimant": self.claimant,
            "claim_status": self.claim_status,
            "commencement_source_statute_id": self.commencement_source_statute_id,
            "commencement_source_provision": self.commencement_source_provision,
            "commencement_source_snippet": self.commencement_source_snippet,
            "commencement_source_sha256": self.commencement_source_sha256,
        }


@dataclass(frozen=True, slots=True)
class HistoricalSourceChainClaimValidation:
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
class HistoricalSourceChainGateResult:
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
            "proof_semantic": HISTORICAL_SOURCE_CHAIN_INSERTION_PROOF_SEMANTIC,
            "owner_phase": UK_PHASE_EFFECT_METADATA_FRONTEND,
        }


def claim_from_dict(row: Any) -> HistoricalSourceChainInsertionClaim:
    """Deserialize one row; validation remains a separate admission step."""

    if not isinstance(row, Mapping):
        raise ValueError("historical source-chain claim row must be an object")
    return HistoricalSourceChainInsertionClaim(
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
        rationale=uk_claim_string_field(row, "rationale"),
        claimant=uk_claim_string_field(row, "claimant"),
        claim_status=uk_claim_string_field(row, "claim_status", default="proposed"),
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
    )


def _base(claim: HistoricalSourceChainInsertionClaim) -> dict[str, Any]:
    return {
        "claim_id": claim.claim_id,
        "statute_id": claim.statute_id,
        "source_statute_id": claim.source_statute_id,
        "proof_semantic": HISTORICAL_SOURCE_CHAIN_INSERTION_PROOF_SEMANTIC,
    }


def _schema_error(claim: HistoricalSourceChainInsertionClaim) -> str:
    if claim.claim_kind not in _CLAIM_KINDS:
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
    if claim.effect_type.strip().lower() != "inserted":
        return "historical source-chain insertion claims require effect_type='inserted'"
    return ""


def _target_section_labels(
    claim: HistoricalSourceChainInsertionClaim,
) -> tuple[str, ...]:
    """Return the explicitly named ordered body-section targets.

    The effects feed uses comma-separated references for a few historical
    whole-section insertions.  Split and parse each reference independently;
    a malformed or non-section component rejects the claim rather than
    silently selecting the first target.
    """

    labels: list[str] = []
    references = _split_metadata_provisions(claim.affected_provisions)
    if not references:
        return ()
    for reference in references:
        try:
            address = _parse_affected_target(reference)
        except (TypeError, ValueError):
            return ()
        if not address.path or address.path[-1][0] != "section":
            return ()
        label = str(address.path[-1][1] or "").strip()
        if not label:
            return ()
        labels.append(label)
    return tuple(labels)


def _source_instruction_before_payload(payload: Any) -> str:
    parent = payload.getparent()
    if parent is None:
        return ""
    try:
        payload_index = parent.index(payload)
    except ValueError:
        return ""
    pieces: list[str] = []
    for child in list(parent)[:payload_index]:
        pieces.append(_text_content(child))
    # A malformed-but-parseable source may put the instruction in parent.text;
    # carrying it as a witness is safe, while the compiler still owns action
    # authorization.
    if parent.text:
        pieces.insert(0, parent.text)
    return _normalise_text(" ".join(pieces))


def _payload_section_labels(payload: Any) -> tuple[str, ...]:
    labels: list[str] = []
    for node in payload.iter():
        if _tag(node) != "P1":
            continue
        label = _direct_structural_num(node)
        if label:
            labels.append(_normalise_text(label))
    return tuple(labels)


def _source_commencement_date(text: str) -> str:
    after_match = _AFTER_DATE_WORD_RE.search(text)
    if after_match is not None:
        try:
            from datetime import date, timedelta

            base = date(
                int(after_match.group("year")),
                _MONTHS[after_match.group("month").lower()],
                int(after_match.group("day")),
            )
            return (base + timedelta(days=1)).isoformat()
        except (KeyError, TypeError, ValueError):
            return ""
    match = _DATE_WORD_RE.search(text)
    if match is None:
        tax_year_match = _TAX_YEAR_EFFECT_RE.search(text)
        if tax_year_match is None:
            return ""
        try:
            # UK income-tax years begin on 6 April.  This conversion is only
            # admitted for the typed statutory phrase above; a bare year or a
            # source/oracle date cannot authorize a replay start date.
            from datetime import date

            return date(int(tax_year_match.group("year")), 4, 6).isoformat()
        except (TypeError, ValueError):
            return ""
    try:
        month = _MONTHS[match.group("month").lower()]
        day = int(match.group("day"))
        year = int(match.group("year"))
        # Date construction is a strict calendar check, not a date guess.
        from datetime import date

        return date(year, month, day).isoformat()
    except (KeyError, TypeError, ValueError):
        return ""


def _secondary_commencement_schema_error(
    claim: HistoricalSourceChainInsertionClaim,
) -> str:
    fields = (
        claim.commencement_source_statute_id,
        claim.commencement_source_provision,
        claim.commencement_source_snippet,
        claim.commencement_source_sha256,
    )
    if not any(str(value).strip() for value in fields):
        return ""
    if not all(str(value).strip() for value in fields):
        return (
            "delegated commencement requires commencement_source_statute_id, "
            "commencement_source_provision, commencement_source_snippet, and "
            "commencement_source_sha256 together"
        )
    if not re.fullmatch(
        r"[A-Za-z0-9-]+/\d{4}/\d+", claim.commencement_source_statute_id
    ):
        return "commencement_source_statute_id is not a statute identity"
    if not re.fullmatch(r"[0-9a-fA-F]{64}", claim.commencement_source_sha256):
        return "commencement_source_sha256 must be a 64-character hexadecimal digest"
    return ""


def _source_provision_number(provision: str) -> str:
    match = re.search(r"(?:s(?:ection)?|art(?:icle)?|para(?:graph)?)\.?\s*([0-9]+)", provision, re.I)
    return match.group(1) if match is not None else ""


@functools.lru_cache(maxsize=256)
def _word_bounded_number_pattern(number: str) -> re.Pattern[str]:
    """Compile the word-bounded provision-number matcher once per number."""
    return compile_classifier_regex(
        rf"\b{re.escape(number)}\b",
        classifier_id="uk_legislation.historical_source_chain_claim.word_bounded_number_pattern",
        enable_prefilter=False,
    )


def _validate_secondary_commencement_witness(
    claim: HistoricalSourceChainInsertionClaim,
    *,
    commencement_source_bytes: bytes | None,
) -> tuple[bool, str, dict[str, Any]]:
    """Validate a delegated appointed-day source without granting mutation."""

    if commencement_source_bytes is None:
        return (
            False,
            "delegated commencement source bytes are absent from the archive",
            {},
        )
    digest = hashlib.sha256(commencement_source_bytes).hexdigest()
    if digest.lower() != claim.commencement_source_sha256.lower():
        return (
            False,
            "delegated commencement source bytes do not match the pinned SHA-256",
            {
                "actual_commencement_source_sha256": digest,
                "expected_commencement_source_sha256": claim.commencement_source_sha256,
            },
        )
    try:
        root = parse_corpus_xml(commencement_source_bytes)
    except ET.XMLSyntaxError as exc:
        return (
            False,
            "delegated commencement source XML could not be parsed",
            {"commencement_parse_error": str(exc)[:300]},
        )
    source_id = _statute_id_from_uri(
        root.get("IdURI") or root.get("DocumentURI") or ""
    )
    if source_id != claim.commencement_source_statute_id.lower():
        return (
            False,
            "delegated commencement source identity does not match the claim",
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
            "delegated commencement provision is absent from the source XML",
            {"commencement_source_provision": claim.commencement_source_provision},
        )
    provision_text = _normalise_text(_text_content(provision))
    snippet = _normalise_text(claim.commencement_source_snippet)
    if snippet not in provision_text:
        return (
            False,
            "delegated commencement snippet is absent from the named provision",
            {"commencement_provision_preview": provision_text[:400]},
        )
    source_year = str(claim.source_statute_id).split("/")[1]
    if source_year not in provision_text:
        return (
            False,
            "delegated commencement provision does not name the affecting-act year",
            {"source_year": source_year},
        )
    source_number = _source_provision_number(claim.source_provision)
    if source_number and not _word_bounded_number_pattern(source_number).search(provision_text):
        return (
            False,
            "delegated commencement provision does not name the affecting provision",
            {"source_provision_number": source_number},
        )
    commencement_date = _source_commencement_date(snippet)
    if commencement_date != claim.effective_date:
        return (
            False,
            "delegated commencement date does not equal effective_date",
            {
                "commencement_source_date": commencement_date,
                "effective_date": claim.effective_date,
            },
        )
    return (
        True,
        "delegated commencement witness proves the effective date",
        {"commencement_source_sha256": digest},
    )
def validate_historical_source_chain_insertion_claim(
    claim: HistoricalSourceChainInsertionClaim,
    *,
    source_bytes: bytes | None,
    commencement_source_bytes: bytes | None = None,
    expected_statute_id: str | None = None,
) -> HistoricalSourceChainClaimValidation:
    """Validate a source-chain claim against the exact archived source bytes."""

    base = _base(claim)
    schema_error = _schema_error(claim)
    if schema_error:
        return HistoricalSourceChainClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SCHEMA_RULE_ID,
            reason=schema_error,
            **base,
        )
    secondary_schema_error = _secondary_commencement_schema_error(claim)
    if secondary_schema_error:
        return HistoricalSourceChainClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SCHEMA_RULE_ID,
            reason=secondary_schema_error,
            **base,
        )
    if expected_statute_id and claim.statute_id != expected_statute_id:
        return HistoricalSourceChainClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_STATUTE_RULE_ID,
            reason="claim statute_id does not match the compile target",
            detail={"expected_statute_id": expected_statute_id},
            **base,
        )
    if source_bytes is None:
        return HistoricalSourceChainClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_MISSING_RULE_ID,
            reason="the source-chain affecting-act XML is absent from the archive",
            **base,
        )
    digest = hashlib.sha256(source_bytes).hexdigest()
    if digest.lower() != claim.source_sha256.lower():
        return HistoricalSourceChainClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_HASH_RULE_ID,
            reason="source bytes do not match the claim's pinned SHA-256 digest",
            detail={"actual_sha256": digest, "expected_sha256": claim.source_sha256},
            **base,
        )

    try:
        root = parse_corpus_xml(source_bytes)
    except ET.XMLSyntaxError as exc:
        # XML parse failures are a typed source residual.  Do not silently turn
        # them into a missing source or let a fallback source authorize replay.
        return HistoricalSourceChainClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="source XML could not be parsed for the claimed provision",
            detail={"parse_error": str(exc)[:300]},
            **base,
        )

    root_source_id = _statute_id_from_uri(root.get("IdURI") or root.get("DocumentURI") or "")
    if root_source_id != claim.source_statute_id.lower():
        return HistoricalSourceChainClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_STATUTE_RULE_ID,
            reason="source XML document identity does not match source_statute_id",
            detail={"source_document_id": root_source_id},
            **base,
        )

    target_labels = _target_section_labels(claim)
    if not target_labels:
        return HistoricalSourceChainClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SCHEMA_RULE_ID,
            reason="affected_provisions must resolve to one or more body sections",
            detail={"affected_provisions": claim.affected_provisions[:240]},
            **base,
        )
    payload = extract_provision_element_from_bytes(
        source_bytes, claim.source_provision, root=root
    )
    if payload is None or _tag(payload) not in {"BlockAmendment", "InlineAmendment"}:
        return HistoricalSourceChainClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="claimed source provision has no structural amendment payload",
            detail={"source_provision": claim.source_provision},
            **base,
        )
    payload_labels = _payload_section_labels(payload)
    if tuple(label.lower() for label in payload_labels) != tuple(
        label.lower() for label in target_labels
    ):
        return HistoricalSourceChainClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason=(
                "source payload is not exactly the ordered whole-section insertion "
                "run matching the claimed affected sections"
            ),
            detail={
                "payload_section_labels": payload_labels,
                "target_section_labels": target_labels,
            },
            **base,
        )
    instruction = _source_instruction_before_payload(payload)
    if _normalise_text(claim.source_snippet) not in instruction:
        return HistoricalSourceChainClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="source_snippet is not the instruction immediately owning the payload",
            detail={"instruction_preview": instruction[:400]},
            **base,
        )

    full_text = _normalise_text(_text_content(root))
    commencement = _normalise_text(claim.commencement_snippet)
    if commencement not in full_text:
        return HistoricalSourceChainClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_COMMENCEMENT_RULE_ID,
            reason="commencement_snippet is absent from the source XML",
            detail={"commencement_snippet": commencement[:300]},
            **base,
        )
    source_date = _source_commencement_date(commencement)
    commencement_detail: dict[str, Any] = {"source_date": source_date}
    if _TAX_YEAR_EFFECT_RE.search(commencement) is not None:
        commencement_detail["commencement_rule_id"] = (
            HISTORICAL_SOURCE_CHAIN_TAX_YEAR_COMMENCEMENT_RULE_ID
        )
    if source_date != claim.effective_date:
        if not claim.commencement_source_statute_id:
            return HistoricalSourceChainClaimValidation(
                validated=False,
                rule_id=CLAIM_REJECTED_COMMENCEMENT_RULE_ID,
                reason="commencement witness does not resolve to effective_date",
                detail={
                    "source_date": source_date,
                    "effective_date": claim.effective_date,
                },
                **base,
            )
        secondary_ok, secondary_reason, secondary_detail = (
            _validate_secondary_commencement_witness(
                claim,
                commencement_source_bytes=commencement_source_bytes,
            )
        )
        commencement_detail.update(secondary_detail)
        if not secondary_ok:
            return HistoricalSourceChainClaimValidation(
                validated=False,
                rule_id=CLAIM_REJECTED_COMMENCEMENT_SOURCE_RULE_ID,
                reason=secondary_reason,
                detail=commencement_detail,
                **base,
            )

    return HistoricalSourceChainClaimValidation(
        validated=True,
        rule_id=CLAIM_VALIDATED_RULE_ID,
        reason=(
            "exact archived affecting-act bytes prove the source provision, the "
            "ordered whole-section BlockAmendment payload run, and its "
            "commencement date"
        ),
        detail={
            "source_sha256": digest,
            "source_provision": claim.source_provision,
            "affected_provisions": claim.affected_provisions,
            "payload_section_labels": target_labels,
            "effective_date": claim.effective_date,
            **commencement_detail,
        },
        **base,
    )


def build_historical_source_chain_effect(
    claim: HistoricalSourceChainInsertionClaim,
) -> UKEffectRecord:
    """Lower a validated claim to the normal typed effect carrier."""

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
        comments=claim.rationale,
    )


def gate_historical_source_chain_insertion_claim(
    claim: HistoricalSourceChainInsertionClaim,
    *,
    validated: bool,
    duplicate_effect: bool = False,
) -> HistoricalSourceChainGateResult:
    """Emit the typed admission receipt; replay consumes only validated effects."""

    if duplicate_effect:
        return HistoricalSourceChainGateResult(
            claim_id=claim.claim_id,
            statute_id=claim.statute_id,
            source_statute_id=claim.source_statute_id,
            emitted=False,
            rule_id=HISTORICAL_SOURCE_CHAIN_INSERTION_DUPLICATE_RULE_ID,
            reason="claim effect_id already exists in the effect stream; duplicate withheld",
        )
    if not validated:
        return HistoricalSourceChainGateResult(
            claim_id=claim.claim_id,
            statute_id=claim.statute_id,
            source_statute_id=claim.source_statute_id,
            emitted=False,
            rule_id=HISTORICAL_SOURCE_CHAIN_INSERTION_WITHHELD_RULE_ID,
            reason="claim validation failed; no synthetic effect was admitted",
        )
    return HistoricalSourceChainGateResult(
        claim_id=claim.claim_id,
        statute_id=claim.statute_id,
        source_statute_id=claim.source_statute_id,
        emitted=True,
        rule_id=HISTORICAL_SOURCE_CHAIN_INSERTION_EFFECT_EMITTED_RULE_ID,
        reason="validated source-chain claim admitted to the normal effect compiler",
    )
