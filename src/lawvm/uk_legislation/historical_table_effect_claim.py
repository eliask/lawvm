"""Source-pinned admission for omitted historical UK table effects.

Some early affecting Acts are present in the archive, but their ``changes``
feed rows are absent.  This module admits only a small, typed table-effect
claim: the enacted XML must prove the named table target and one of the two
source constructions currently supported by this family (a structural row
payload or an inline quoted-text substitution).  The claim emits the ordinary
``UKEffectRecord``; the normal UK lowerer and replay machinery remain the sole
owners of operation semantics.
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
from lawvm.uk_legislation.effects import (
    UKSourceTableColumnRecovery,
    UKEffectRecord,
)
from lawvm.uk_legislation.historical_source_chain_claim import (
    _normalise_text,
    _source_commencement_date,
    _source_instruction_before_payload,
    _statute_id_from_uri,
)
from lawvm.uk_legislation.manual_claim_fields import uk_claim_string_field
from lawvm.uk_legislation.phase_discipline import UK_PHASE_EFFECT_METADATA_FRONTEND
from lawvm.uk_legislation.provision_extractor import extract_provision_element_from_bytes
from lawvm.uk_legislation.target_parser import _parse_affected_target
from lawvm.uk_legislation.table_selectors import (
    UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID,
    _uk_table_entry_row_insert_selector,
)
from lawvm.uk_legislation.xml_helpers import _tag, _text_content

HISTORICAL_TABLE_EFFECT_CLAIM_KIND = "historical_table_effect"
HISTORICAL_TABLE_EFFECT_PROOF_SEMANTIC = "historical_table_effect_claim"
CLAIM_VALIDATED_RULE_ID = "uk_historical_table_effect_claim_validated"
CLAIM_REJECTED_SCHEMA_RULE_ID = "uk_historical_table_effect_claim_rejected_schema"
CLAIM_REJECTED_SOURCE_MISSING_RULE_ID = (
    "uk_historical_table_effect_claim_rejected_source_missing"
)
CLAIM_REJECTED_SOURCE_HASH_RULE_ID = (
    "uk_historical_table_effect_claim_rejected_source_hash"
)
CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID = (
    "uk_historical_table_effect_claim_rejected_source_shape"
)
CLAIM_REJECTED_COMMENCEMENT_RULE_ID = (
    "uk_historical_table_effect_claim_rejected_commencement"
)
CLAIM_REJECTED_STATUTE_RULE_ID = "uk_historical_table_effect_claim_rejected_statute"
EFFECT_EMITTED_RULE_ID = "uk_historical_table_effect_effect_emitted"
WITHHELD_RULE_ID = "uk_historical_table_effect_withheld"
DUPLICATE_RULE_ID = "uk_historical_table_effect_duplicate_effect_rejected"
SOURCE_PARENT_TABLE_CONTEXT_RULE_ID = (
    "uk_historical_table_effect_source_parent_table_context"
)

_STATUTE_ID_RE = compile_classifier_regex(r"(?P<slug>[A-Za-z0-9-]+)/(?P<year>\d{4})/(?P<number>\d+)", classifier_id="uk_legislation.historical_table_effect_claim.statute_id_re", enable_prefilter=True)
_INLINE_SUBSTITUTION_RE = compile_classifier_regex(
    # Source text is normalized to one-space form before this recognizer is
    # called.  Literal spaces keep this single-string predicate bounded and
    # avoid nested whitespace quantifiers in the hot-path regex gate.
    r"\bfor (?:the words )?[\"“](?P<before>[^\"”]{1,300})[\"”]"
    r" (?:there shall be )?substituted "
    r"(?:the words )?[\"“](?P<after>[^\"”]{1,300})[\"”]",
    re.IGNORECASE,
    classifier_id="uk_legislation.historical_table_effect_claim.inline_substitution_re",
    enable_prefilter=True,
)
_INLINE_INSERTION_RE = compile_classifier_regex(
    r"(?:[\"“](?P<before_action>[^\"”]{1,300})[\"”]"
    r"\s+shall\s+be\s+(?:added|inserted)"
    r"|\bshall\s+be\s+(?:added|inserted)\b[^\"“]{0,120}"
    r"[\"“](?P<after_action>[^\"”]{1,300})[\"”])",
    re.IGNORECASE,
    classifier_id="uk_legislation.historical_table_effect_claim.inline_insertion_re",
    enable_prefilter=True,
)
_SUPPORTED_EFFECT_TYPES = frozenset(
    {
        "words inserted",
        "word inserted",
        "entry inserted",
        "entries inserted",
        "words substituted",
        "word substituted",
        "entry substituted",
        "table words inserted",
        "table word inserted",
        "table words added",
    }
)


def _class_for_statute(statute_id: str) -> str:
    slug = str(statute_id or "").split("/", 1)[0].lower()
    if slug == "ukpga":
        return "UnitedKingdomPublicGeneralAct"
    if slug == "uksi":
        return "UnitedKingdomStatutoryInstrument"
    return ""


@dataclass(frozen=True, slots=True)
class HistoricalTableEffectClaim:
    """One exact source-owned table mutation omitted from the effects feed."""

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
    source_table_column_recovery_rule_id: str = ""
    source_table_column_recovery: tuple[UKSourceTableColumnRecovery, ...] = ()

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
            "source_table_column_recovery_rule_id": (
                self.source_table_column_recovery_rule_id
            ),
            "source_table_column_recovery": [
                item.to_dict() for item in self.source_table_column_recovery
            ],
        }


@dataclass(frozen=True, slots=True)
class HistoricalTableEffectValidation:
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
class HistoricalTableEffectGateResult:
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
            "proof_semantic": HISTORICAL_TABLE_EFFECT_PROOF_SEMANTIC,
            "owner_phase": UK_PHASE_EFFECT_METADATA_FRONTEND,
        }


@dataclass(frozen=True, slots=True)
class HistoricalTableSourceWitness:
    """Typed source construction facts carried into claim validation."""

    construction: str
    table_count: int = 0
    row_count: int = 0
    nonempty_cell_count: int = 0
    inserted_text: str = ""
    inline_match: bool = False
    preimage_text: str = ""
    replacement_text: str = ""

    def to_detail(self) -> dict[str, Any]:
        return {
            "construction": self.construction,
            "table_count": self.table_count,
            "row_count": self.row_count,
            "nonempty_cell_count": self.nonempty_cell_count,
            "inserted_text": self.inserted_text,
            "inline_match": self.inline_match,
            "preimage_text": self.preimage_text,
            "replacement_text": self.replacement_text,
        }


def _strict_recovery_column(item: dict[str, Any], field_name: str) -> int:
    """Decode one persisted source/live column index without coercion."""

    value = item.get(field_name)
    # This JSON carrier crosses the evidence/overlay boundary. A numeric
    # string or boolean is not the typed source/live correspondence it claims
    # to be; converting either here would make a malformed authored row look
    # executable.
    if type(value) is not int:
        raise ValueError(
            f"source_table_column_recovery.{field_name} must be an integer"
        )
    return value


def claim_from_dict(row: Any) -> HistoricalTableEffectClaim:
    if not isinstance(row, Mapping):
        raise ValueError("historical table-effect claim row must be an object")
    raw_recovery = row.get("source_table_column_recovery")
    if raw_recovery in (None, "", []):
        recovery: tuple[UKSourceTableColumnRecovery, ...] = ()
    elif isinstance(raw_recovery, list):
        parsed_recovery: list[UKSourceTableColumnRecovery] = []
        for item in raw_recovery:
            if not isinstance(item, dict):
                raise ValueError(
                    "source_table_column_recovery entries must be objects"
                )

            try:
                parsed_recovery.append(
                    UKSourceTableColumnRecovery(
                        source_column=_strict_recovery_column(item, "source_column"),
                        live_column=_strict_recovery_column(item, "live_column"),
                    )
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(
                    "source_table_column_recovery entry is malformed: "
                    f"{exc}"
                ) from exc
        recovery = tuple(parsed_recovery)
    else:
        raise ValueError("source_table_column_recovery must be a list")
    return HistoricalTableEffectClaim(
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
        source_table_column_recovery_rule_id=uk_claim_string_field(
            row, "source_table_column_recovery_rule_id"
        ),
        source_table_column_recovery=recovery,
    )


def _base(claim: HistoricalTableEffectClaim) -> dict[str, Any]:
    return {
        "claim_id": claim.claim_id,
        "statute_id": claim.statute_id,
        "source_statute_id": claim.source_statute_id,
        "proof_semantic": HISTORICAL_TABLE_EFFECT_PROOF_SEMANTIC,
    }


def _schema_error(claim: HistoricalTableEffectClaim) -> str:
    if claim.claim_kind != HISTORICAL_TABLE_EFFECT_CLAIM_KIND:
        return f"unsupported claim_kind {claim.claim_kind!r}"
    for name, value in (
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
    ):
        if not str(value).strip():
            return f"missing {name}"
    for name, value in (
        ("statute_id", claim.statute_id),
        ("source_statute_id", claim.source_statute_id),
    ):
        if _STATUTE_ID_RE.fullmatch(value) is None:
            return f"{name} is not a statute identity"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", claim.effective_date) is None:
        return f"effective_date is not ISO date {claim.effective_date!r}"
    if re.fullmatch(r"[0-9a-fA-F]{64}", claim.source_sha256) is None:
        return "source_sha256 must be a 64-character hexadecimal digest"
    if claim.effect_type.strip().lower() not in _SUPPORTED_EFFECT_TYPES:
        return f"unsupported historical table effect_type {claim.effect_type!r}"
    recovery_rule_id = claim.source_table_column_recovery_rule_id.strip()
    if bool(recovery_rule_id) != bool(claim.source_table_column_recovery):
        return (
            "source table column recovery requires both a named rule and a "
            "non-empty correspondence"
        )
    if recovery_rule_id and recovery_rule_id != UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID:
        return f"unsupported source table column recovery rule {recovery_rule_id!r}"
    if recovery_rule_id:
        source_columns = tuple(
            item.source_column for item in claim.source_table_column_recovery
        )
        if source_columns != (1, 2):
            return (
                "source table column recovery currently requires the explicit "
                "first/second-column source construction"
            )
        if not claim.rationale.strip():
            return "source table column recovery requires a legal rationale"
    return ""


def _target_table_path(claim: HistoricalTableEffectClaim) -> tuple[tuple[str, str], ...]:
    try:
        address = _parse_affected_target(claim.affected_provisions)
    except (TypeError, ValueError):
        return ()
    if len(address.path) < 2 or address.path[0][0] != "section":
        return ()
    if address.path[-1][1].lower() != "table":
        return ()
    return tuple(address.path)


def _source_payload_witness(
    payload: ET._Element,
    *,
    source_selector: dict[str, Any] | None = None,
) -> HistoricalTableSourceWitness:
    """Return structural facts for a row payload or an inline patch."""

    # A small historical UK lane carries the quoted row on the provision's
    # own ``Text`` and puts the destination columns in sibling P3 clauses;
    # there is no BlockAmendment/list payload to inspect.  The canonical table
    # selector owns this exact construction and its two anchors.  Do not turn
    # arbitrary quoted prose into a row merely because it contains "inserted".
    direct_shape = str((source_selector or {}).get("source_payload_shape") or "")
    if (
        _tag(payload) != "BlockAmendment"
        and direct_shape
        in {
            "coordinated_first_second_columns_direct_text",
            "distinct_first_second_columns_direct_list_entry",
        }
    ):
        inserted_text = " ".join(
            str((source_selector or {}).get("inserted_text") or "").split()
        ).strip()
        selected_columns = tuple(
            int(index)
            for index in ((source_selector or {}).get("column_indices") or ())
        )
        if inserted_text and selected_columns == (1, 2):
            return HistoricalTableSourceWitness(
                construction="direct_table_entry_insert",
                row_count=1,
                nonempty_cell_count=2,
                inserted_text=inserted_text,
            )

    if _tag(payload) == "BlockAmendment":
        tables = tuple(
            node for node in payload.iter() if _tag(node).lower() == "table"
        )
        if len(tables) != 1:
            text = _normalise_text(_text_content(payload))
            if not tables and text:
                return HistoricalTableSourceWitness(
                    construction="structural_row_text",
                    table_count=0,
                    row_count=1,
                    nonempty_cell_count=1,
                    inserted_text=text,
                )
            return HistoricalTableSourceWitness(construction="structural_row", table_count=len(tables))
        rows = tuple(node for node in tables[0].iter() if _tag(node).lower() == "tr")
        nonempty_cells: list[str] = []
        for row in rows:
            for cell in row:
                if _tag(cell).lower() in {"td", "th"}:
                    text = _normalise_text(_text_content(cell))
                    if text:
                        nonempty_cells.append(text)
        return HistoricalTableSourceWitness(
            construction="structural_row",
            table_count=len(tables),
            row_count=len(rows),
            nonempty_cell_count=len(nonempty_cells),
            inserted_text=nonempty_cells[0] if len(nonempty_cells) == 1 else "",
        )
    text = _normalise_text(_text_content(payload))
    match = _INLINE_SUBSTITUTION_RE.search(text)
    if match is not None:
        return HistoricalTableSourceWitness(
            construction="inline_text_patch",
            inline_match=True,
            preimage_text=_normalise_text(match.group("before")),
            replacement_text=_normalise_text(match.group("after")),
        )
    insertion = _INLINE_INSERTION_RE.search(text)
    if insertion is not None:
        inserted_text = insertion.group("before_action") or insertion.group("after_action") or ""
        return HistoricalTableSourceWitness(
            construction="inline_row_insert",
            inline_match=True,
            inserted_text=_normalise_text(inserted_text),
        )
    return HistoricalTableSourceWitness(construction="inline_text_patch", inline_match=False)


@functools.lru_cache(maxsize=256)
def _section_mention_pattern(section_label: str) -> re.Pattern[str]:
    """Compile the ``section <label>`` mention matcher once per section label."""
    return compile_classifier_regex(
        rf"\bsection\s+{re.escape(section_label)}(?:\b|\()",
        re.IGNORECASE,
        classifier_id="uk_legislation.historical_table_effect_claim.section_mention_pattern",
        enable_prefilter=False,
    )


def _source_parent_table_context(
    payload: ET._Element,
    *,
    section_label: str,
) -> str:
    """Recover an explicit table target from a typed parent instruction.

    UK drafting often places the table-target sentence on a ``P2para`` and
    distributes the actual column mutation across child ``P3`` clauses.  The
    child remains the source owner of its payload; this helper only carries the
    nearest typed parent text as a target-context witness when the child itself
    does not repeat the section number.  It never broadens the claimed source
    provision or chooses a table from replay state.
    """

    section_re = _section_mention_pattern(section_label)
    for ancestor in payload.iterancestors():
        if _tag(ancestor).casefold() not in {
            "p1para",
            "p2para",
            "p3para",
            "p4para",
            "p5para",
            "p6para",
        }:
            continue
        text = _normalise_text(_text_content(ancestor))
        if text and "table" in text.casefold() and section_re.search(text):
            return text
    return ""


def validate_historical_table_effect_claim(
    claim: HistoricalTableEffectClaim,
    *,
    source_bytes: bytes | None,
    expected_statute_id: str | None = None,
) -> HistoricalTableEffectValidation:
    """Validate an authored claim against exact enacted source bytes."""

    base = _base(claim)
    schema_error = _schema_error(claim)
    if schema_error:
        return HistoricalTableEffectValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SCHEMA_RULE_ID,
            reason=schema_error,
            **base,
        )
    if expected_statute_id and claim.statute_id != expected_statute_id:
        return HistoricalTableEffectValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_STATUTE_RULE_ID,
            reason="claim statute_id does not match the compile target",
            detail={"expected_statute_id": expected_statute_id},
            **base,
        )
    target_path = _target_table_path(claim)
    if not target_path:
        return HistoricalTableEffectValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SCHEMA_RULE_ID,
            reason="affected_provisions must resolve to one section table target",
            detail={"affected_provisions": claim.affected_provisions[:300]},
            **base,
        )
    if source_bytes is None:
        return HistoricalTableEffectValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_MISSING_RULE_ID,
            reason="the affecting-act enacted XML is absent from the archive",
            **base,
        )
    digest = hashlib.sha256(source_bytes).hexdigest()
    if digest.lower() != claim.source_sha256.lower():
        return HistoricalTableEffectValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_HASH_RULE_ID,
            reason="source bytes do not match the claim's pinned SHA-256 digest",
            detail={"actual_sha256": digest, "expected_sha256": claim.source_sha256},
            **base,
        )
    try:
        root = parse_corpus_xml(source_bytes)
    except ET.XMLSyntaxError as exc:
        return HistoricalTableEffectValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="source XML could not be parsed for the claimed provision",
            detail={"parse_error": str(exc)[:300]},
            **base,
        )
    source_id = _statute_id_from_uri(root.get("IdURI") or root.get("DocumentURI") or "")
    if source_id != claim.source_statute_id.lower():
        return HistoricalTableEffectValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_STATUTE_RULE_ID,
            reason="source XML document identity does not match source_statute_id",
            detail={"source_document_id": source_id},
            **base,
        )
    payload = extract_provision_element_from_bytes(
        source_bytes, claim.source_provision, root=root
    )
    if payload is None:
        return HistoricalTableEffectValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="claimed source provision is absent from the source XML",
            detail={"source_provision": claim.source_provision},
            **base,
        )
    instruction = (
        _source_instruction_before_payload(payload)
        if _tag(payload) == "BlockAmendment"
        else _normalise_text(_text_content(payload))
    )
    source_snippet = _normalise_text(claim.source_snippet)
    if source_snippet not in instruction:
        return HistoricalTableEffectValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="source_snippet is not owned by the named source provision",
            detail={"instruction_preview": instruction[:500]},
            **base,
        )
    if claim.source_table_column_recovery_rule_id:
        instruction_folded = instruction.casefold()
        if "first column" not in instruction_folded or "second column" not in instruction_folded:
            return HistoricalTableEffectValidation(
                validated=False,
                rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
                reason=(
                    "source table column recovery requires the named first- and "
                    "second-column construction"
                ),
                detail={"instruction_preview": instruction[:500]},
                **base,
            )
    section_label = target_path[0][1]
    source_table_context = ""
    target_instruction = instruction
    if _section_mention_pattern(section_label).search(instruction) is None:
        source_table_context = _source_parent_table_context(
            payload,
            section_label=section_label,
        )
        if source_table_context:
            target_instruction = source_table_context
    if _section_mention_pattern(section_label).search(target_instruction) is None:
        return HistoricalTableEffectValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
            reason="source instruction does not name the claimed table section",
            detail={"section_label": section_label, "instruction_preview": instruction[:500]},
            **base,
        )
    source_selector: dict[str, Any] | None = None
    effect_type = claim.effect_type.strip().lower()
    if effect_type in {
        "words inserted",
        "word inserted",
        "entry inserted",
        "entries inserted",
        "table words inserted",
        "table word inserted",
        "table words added",
    }:
        # This is an observation-only parse during claim validation.  The
        # normal effect compiler invokes the same canonical recognizer before
        # any operation can be emitted; the claim validator merely carries its
        # source construction witness forward.
        source_selector = _uk_table_entry_row_insert_selector(
            target_ref=claim.affected_provisions,
            target=_parse_affected_target(claim.affected_provisions),
            # Preserve the source dash/quote surface for the canonical parser;
            # ``instruction`` is normalized for substring/target checks and
            # intentionally elides some punctuation in older XML lanes.
            extracted_text=_text_content(payload),
            extracted_el=payload,
            source_root=root,
            source_reference=claim.source_provision,
            source_title="",
        )
    witness = _source_payload_witness(payload, source_selector=source_selector)
    effect_type = claim.effect_type.strip().lower()
    if effect_type in {"words inserted", "word inserted", "entry inserted", "entries inserted", "table words inserted", "table word inserted", "table words added"}:
        structural_ok = (
            witness.construction in {"structural_row", "structural_row_text"}
            and witness.row_count == 1
            and witness.nonempty_cell_count == 1
            and bool(witness.inserted_text)
        )
        inline_ok = (
            witness.construction == "inline_row_insert"
            and witness.inline_match
            and bool(witness.inserted_text)
        )
        direct_ok = (
            witness.construction == "direct_table_entry_insert"
            and witness.row_count == 1
            and witness.nonempty_cell_count == 2
            and bool(witness.inserted_text)
            and str((source_selector or {}).get("selector_mode") or "")
            == "selected_columns_entry"
        )
        # If a non-BlockAmendment source resembles the coordinated direct
        # construction but the canonical parser did not prove its complete
        # first/second-column grammar, keep it as a typed source residual.  A
        # generic quoted-text match must not authorize a row effect.
        direct_candidate = (
            _tag(payload) != "BlockAmendment"
            and re.search(r"\bthe\s+entry\s+[“\"'‘]", instruction, re.I)
            is not None
            and re.search(r"\b(?:first|second)\s+column\b", instruction, re.I)
            is not None
        )
        if direct_candidate and not direct_ok:
            return HistoricalTableEffectValidation(
                validated=False,
                rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
                reason=(
                    "direct table-entry source must prove the canonical "
                    "coordinated first/second-column construction"
                ),
                detail={
                    **witness.to_detail(),
                    "source_selector": source_selector or {},
                },
                **base,
            )
        if not (structural_ok or inline_ok or direct_ok):
            return HistoricalTableEffectValidation(
                validated=False,
                rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
                reason="insert claim must prove exactly one structural table row with one text cell",
                detail=witness.to_detail(),
                **base,
            )
    else:
        if witness.construction != "inline_text_patch" or not witness.inline_match:
            return HistoricalTableEffectValidation(
                validated=False,
                rule_id=CLAIM_REJECTED_SOURCE_SHAPE_RULE_ID,
                reason="substitution claim must prove one quoted inline table text patch",
                detail=witness.to_detail(),
                **base,
            )
    full_text = _normalise_text(_text_content(root))
    commencement = _normalise_text(claim.commencement_snippet)
    if commencement not in full_text:
        return HistoricalTableEffectValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_COMMENCEMENT_RULE_ID,
            reason="commencement snippet is absent from the source XML",
            detail={"commencement_snippet": commencement[:300]},
            **base,
        )
    source_date = _source_commencement_date(commencement)
    if source_date != claim.effective_date:
        return HistoricalTableEffectValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_COMMENCEMENT_RULE_ID,
            reason="commencement witness does not resolve to effective_date",
            detail={"source_date": source_date, "effective_date": claim.effective_date},
            **base,
        )
    return HistoricalTableEffectValidation(
        validated=True,
        rule_id=CLAIM_VALIDATED_RULE_ID,
        reason="exact enacted bytes prove one named table effect and its commencement witness",
        detail={
            "source_sha256": digest,
            "source_provision": claim.source_provision,
            "affected_provisions": claim.affected_provisions,
            "table_target_path": "/".join(f"{kind}:{label}" for kind, label in target_path),
            "source_date": source_date,
            **(
                {
                    "source_selector": source_selector,
                    "source_construct_rule_id": str(
                        source_selector.get("source_construct_rule_id") or ""
                    ),
                    "source_payload_shape": str(
                        source_selector.get("source_payload_shape") or ""
                    ),
                    "selected_column_anchor_texts": tuple(
                        source_selector.get("selected_column_anchor_texts") or ()
                    ),
                    "selected_column_anchor_match_texts": tuple(
                        source_selector.get("selected_column_anchor_match_texts") or ()
                    ),
                }
                if source_selector is not None
                else {}
            ),
            **(
                {
                    "source_table_column_recovery_rule_id": (
                        claim.source_table_column_recovery_rule_id
                    ),
                    "source_table_column_recovery": tuple(
                        item.to_dict() for item in claim.source_table_column_recovery
                    ),
                }
                if claim.source_table_column_recovery_rule_id
                else {}
            ),
            **(
                {
                    "source_table_context_rule_id": SOURCE_PARENT_TABLE_CONTEXT_RULE_ID,
                    "source_table_context_text": source_table_context[:500],
                }
                if source_table_context
                else {}
            ),
            **witness.to_detail(),
        },
        **base,
    )


def build_historical_table_effect_effect(
    claim: HistoricalTableEffectClaim,
) -> UKEffectRecord:
    """Build the ordinary typed effect carrier after validation."""

    source_match = _STATUTE_ID_RE.fullmatch(claim.source_statute_id)
    affected_match = _STATUTE_ID_RE.fullmatch(claim.statute_id)
    if source_match is None or affected_match is None:
        raise ValueError("validated historical table effect has malformed statute identity")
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
        source_table_column_recovery_rule_id=(
            claim.source_table_column_recovery_rule_id
        ),
        source_table_column_recovery=claim.source_table_column_recovery,
    )


def gate_historical_table_effect_claim(
    claim: HistoricalTableEffectClaim,
    *,
    validated: bool,
    duplicate_effect: bool = False,
) -> HistoricalTableEffectGateResult:
    """Admit only validated, non-duplicate claims to the effect stream."""

    if duplicate_effect:
        return HistoricalTableEffectGateResult(
            claim_id=claim.claim_id,
            statute_id=claim.statute_id,
            source_statute_id=claim.source_statute_id,
            emitted=False,
            rule_id=DUPLICATE_RULE_ID,
            reason="claim effect_id already exists in the effect stream; duplicate withheld",
        )
    if not validated:
        return HistoricalTableEffectGateResult(
            claim_id=claim.claim_id,
            statute_id=claim.statute_id,
            source_statute_id=claim.source_statute_id,
            emitted=False,
            rule_id=WITHHELD_RULE_ID,
            reason="claim validation failed; no synthetic effect was admitted",
        )
    return HistoricalTableEffectGateResult(
        claim_id=claim.claim_id,
        statute_id=claim.statute_id,
        source_statute_id=claim.source_statute_id,
        emitted=True,
        rule_id=EFFECT_EMITTED_RULE_ID,
        reason="validated historical table effect admitted to the normal effect compiler",
    )
