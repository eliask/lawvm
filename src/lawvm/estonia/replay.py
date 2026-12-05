"""Estonia point-in-time amendment replay pipeline.

Public API:
  replay_ee_to_pit(base_id, as_of, archive, verbose) → EEPitResult

Full e2e flow:
  1. Fetch base act XML (by aktViide or local path)
  2. Read terviktekstiGrupiID → fetch redactions feed → select oracle for as_of
  3. Read muutmismarge → get all AmendmentRefs with effective dates
  4. Fetch + parse amendment ops (joustumine ≤ as_of only)
  5. Apply ops in chronological order via apply_ee_ops()
  6. Compare replayed state to RT oracle via verify_consistency()
  7. Return EEPitResult

All HTTP I/O goes through a Farchive (content-addressed archive).
"""
import sys
import re
import sqlite3
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.filter_result import FilterResult, RejectedItem, filter_result_from_parts
from lawvm.core.phase_result import Finding
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.replay_adjudication import CompileAdjudication, SourceAdjudication
from lawvm.core.ir import IRStatute, LegalAddress, LegalOperation, OperationSource, ProvisionTimeline, StructuralAction
from lawvm.core.semantic_types import legacy_text_action_value
from lawvm.core.replay_contracts import ReplaySummary
from lawvm.core.timeline import (
    compile_timelines_ex,
    materialize_pit_ex,
)
from lawvm.core.timeline_results import (
    MaterializationAccount,
    MaterializationUnavailableError,
    TimelineCheckedTransitionHistoryInputAccount,
    require_materialized_statute,
)
from lawvm.core.timeline_consistency import ingest_consolidated, verify_consistency
from lawvm.core.write_receipt import WriteReceipt
from lawvm.estonia.grafter import (
    EETimelineSnapshotCoalescenceAccount,
    EETimelineSnapshotEmission,
    _extract_intro_statute_fragment,
    _first_tavatekst_text,
    _normalize_num,
    _strict_title_match_para,
    _title_matches_para,
# Re-exported for the EE guard-liveness test helper
    # ``_patch_replay_for_crash_drill`` in ``tests/test_ee_guard_liveness.py``,
    # which monkeypatches this module-level reference to short-circuit the
    # apply step in upstream-crash drills. The production lane now routes
    # through ``apply_ee_ops_conserved``; this bare import is retained so the
    # test helper's ``setattr(ee_replay, "apply_ee_ops", ...)`` does not raise
    # ``AttributeError`` after the migration.
    apply_ee_ops,  # noqa: F401
    apply_ee_ops_conserved,
    coalesce_ee_timeline_snapshot_emissions,
    ee_timeline_snapshot_coalescence_findings,
    parse_ee_amendment_ops,
    parse_ee_statute,
)
from lawvm.estonia.peg import _attribute_generic_structural_ops, parse_html_op_items
from lawvm.estonia.archive_pair import ArchiveOnlyRtSources, EEArchivePairError
from lawvm.estonia.pair_planning import EEOraclePairPlan, plan_ee_oracle_pair
from lawvm.estonia.compare import irnode_to_ee_comparison_text, normalize_ee_comparison_text
from lawvm.estonia.snapshot_identity import (
    EESnapshotIdentityAccount,
    build_ee_snapshot_identity_account as _build_ee_snapshot_identity_account,
)
from lawvm.estonia.repeal_state_pilot import (
    EERepealStatePilot,
    build_ee_repeal_state_pilot_from_account as _build_ee_repeal_state_pilot_from_account,
)
from lawvm.estonia.source_binding_observation import (
    EERepealSourceBindingInput,
    EERepealSourceBindingReport,
    build_ee_source_binding_observation as _build_ee_source_binding_observation,
)
from lawvm.estonia.rt_source_access import fetch_rt_xml, open_rt_archive
from lawvm.estonia.rt_xml import AmendmentRef
from lawvm.core.quirks_disposition import QuirksDisposition

# Expected, non-fatal failure modes of a best-effort RT source fetch: the act
# does not resolve (fetch_rt_xml → RuntimeError "Failed to fetch: …"), or the
# Farchive is read-only and cannot cache a freshly-curled blob
# (sqlite3.OperationalError "attempt to write a readonly database", e.g.
# inspection/test contexts). Both mean "this amendment source is unavailable"
# and are recorded with a typed source-lane adjudication; any OTHER exception is
# an unexpected bug and must propagate (AGENTS.md §1.10).
_EE_AMENDMENT_FETCH_EXPECTED_ERRORS = (RuntimeError, sqlite3.OperationalError)

def _ee_ref_sort_key(ref) -> tuple[str, str, str]:
    return (ref.joustumine, ref.passed, ref.aktViide)


def _ee_xml_ns(root: ET.Element[str]) -> str:
    return root.tag.split("}")[0].strip("{")


def _ee_fetch_rt_xml_cached(
    akt_viide: str,
    archive: Any,
    successful_xml_cache: dict[str, bytes] | None,
) -> bytes:
    if successful_xml_cache is not None and akt_viide in successful_xml_cache:
        return successful_xml_cache[akt_viide]
    xml_bytes = fetch_rt_xml(akt_viide, archive)
    if successful_xml_cache is not None:
        successful_xml_cache[akt_viide] = xml_bytes
    return xml_bytes


def _ee_act_title_from_root(root: ET.Element[str]) -> str:
    """Read the act title from a root the caller already parsed."""
    ns = _ee_xml_ns(root)
    aktinimi = root.find(f"{{{ns}}}aktinimi")
    if aktinimi is None:
        return ""
    nimi = aktinimi.find(f"{{{ns}}}nimi")
    if nimi is None:
        return ""
    pealkiri = nimi.find(f"{{{ns}}}pealkiri")
    return (pealkiri.text or "").strip() if pealkiri is not None and pealkiri.text else ""


def _ee_extract_act_title(
    xml_bytes: bytes,
    *,
    akt_viide: str = "",
    adjudications_out: list[CompileAdjudication] | None = None,
) -> str:
    try:
        root = ET.fromstring(xml_bytes)
    # lawvm-failloud (AGENTS.md §1.10): the only genuinely-expected failure of
    # ET.fromstring on fetched RT source is ET.ParseError (malformed XML). The
    # prefilter records a typed parse-failed adjudication and conservatively
    # returns empty; any other exception is an unexpected bug and must propagate.
    except ET.ParseError as exc:
        _ee_emit_prefilter_parse_failed_adjudication(
            rule_id=_EE_EXTRACT_ACT_TITLE_PARSE_FAILED_RULE,
            failure=exc,
            akt_viide=akt_viide or "unknown",
            adjudications_out=adjudications_out,
            message=(
                "Estonia pending-amendment prefilter skipped act-title "
                "extraction because the fetched source XML failed to parse."
            ),
            reason="act_title_source_xml_parse_failed",
        )
        return ""
    return _ee_act_title_from_root(root)


_EE_MONTH_PREFIXES: tuple[tuple[str, int], ...] = (
    ("jaanuar", 1),
    ("veebruar", 2),
    ("märts", 3),
    ("aprill", 4),
    ("mai", 5),
    ("juuni", 6),
    ("juuli", 7),
    ("august", 8),
    ("septemb", 9),
    ("oktoob", 10),
    ("novemb", 11),
    ("detsemb", 12),
)


def _ee_month_number(raw_month: str) -> int | None:
    normalized = raw_month.strip().lower()
    if normalized.endswith("ni"):
        normalized = normalized[:-2]
    for prefix, number in _EE_MONTH_PREFIXES:
        if normalized.startswith(prefix):
            return number
    return None


def _ee_exclusive_date_after_until(year: str, day: str, month: str) -> str | None:
    month_number = _ee_month_number(month)
    if month_number is None:
        return None
    return (date(int(year), month_number, int(day)) + timedelta(days=1)).isoformat()


_EE_KEHTIB_KUNI_EXPIRY_RE = re.compile(
    r"§\s*("
    r"\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*"
    r")\s+l[oõ]ige\s+("
    r"\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*"
    r")\s+kehtib\s+kuni\s+(\d{4})\.\s*aasta\s+(\d{1,2})\.\s+([A-Za-zÕÄÖÜŠŽõäöüšž]+)",
    re.IGNORECASE,
)


def _derive_ee_temporal_expiry_events(
    ops: list[LegalOperation],
    *,
    target_statute: str,
) -> tuple[TemporalEvent, ...]:
    """Lower explicit ``kehtib kuni`` provision clauses into temporal expiry events."""
    events: list[TemporalEvent] = []
    seen: set[tuple[tuple[tuple[str, str], ...], str, str]] = set()
    for op in ops:
        payload_text = op.payload.text if op.payload is not None else ""
        source_text = op.source.raw_text if op.source is not None else ""
        witness_text = " ".join(part for part in (payload_text, source_text) if part)
        if "kehtib kuni" not in witness_text:
            continue
        for match in _EE_KEHTIB_KUNI_EXPIRY_RE.finditer(witness_text):
            section = _normalize_num(match.group(1))
            subsection = _normalize_num(match.group(2))
            expires = _ee_exclusive_date_after_until(
                match.group(3),
                match.group(4),
                match.group(5),
            )
            if expires is None:
                continue
            address = LegalAddress(path=(("section", section), ("subsection", subsection)))
            key = (address.path, expires, op.source.statute_id if op.source is not None else "")
            if key in seen:
                continue
            seen.add(key)
            event_source = op.source
            if event_source is not None:
                event_source = replace(event_source, expires=expires)
            events.append(
                TemporalEvent(
                    event_id=(
                        f"ee-expire-{section}-{subsection}-{expires}-"
                        f"{op.source.statute_id if op.source is not None else op.op_id}"
                    ),
                    kind="expire",
                    scope=TemporalScope(
                        target_statute=target_statute,
                        address_prefixes=(address,),
                        include_future_descendants=True,
                    ),
                    expires=expires,
                    source=event_source,
                    group_id=f"ee-expiry:{op.op_id}",
                )
            )
    return tuple(events)


def _unique_ee_refs(refs: tuple[AmendmentRef, ...] | list[AmendmentRef]) -> tuple[AmendmentRef, ...]:
    seen: set[tuple[str, str]] = set()
    unique: list[AmendmentRef] = []
    for ref in refs:
        key = (ref.aktViide, ref.joustumine)
        if key in seen:
            continue
        seen.add(key)
        unique.append(ref)
    return tuple(unique)


def _ee_suffix_address_matches(statute: IRStatute, suffix: LegalAddress) -> tuple[LegalAddress, ...]:
    matches: list[LegalAddress] = []
    suffix_len = len(suffix.path)
    if suffix_len == 0:
        return ()

    def _walk(node, path: tuple[tuple[str, str], ...]) -> None:
        for child in node.children:
            child_path = path + ((child.kind.value, child.label or ""),)
            if child_path[-suffix_len:] == suffix.path:
                matches.append(LegalAddress(path=child_path, special=suffix.special))
            _walk(child, child_path)

    _walk(statute.body, ())
    return tuple(matches)


def _resolve_ee_temporal_event_scopes(
    events: tuple[TemporalEvent, ...],
    statute: IRStatute,
) -> tuple[TemporalEvent, ...]:
    resolved_events: list[TemporalEvent] = []
    for event in events:
        resolved_prefixes: list[LegalAddress] = []
        for prefix in event.scope.address_prefixes:
            matches = _ee_suffix_address_matches(statute, prefix)
            if matches:
                resolved_prefixes.extend(matches)
            else:
                resolved_prefixes.append(prefix)
        if not resolved_prefixes:
            resolved_events.append(event)
            continue
        resolved_events.append(
            replace(
                event,
                scope=TemporalScope(
                    target_statute=event.scope.target_statute,
                    exact_addresses=event.scope.exact_addresses,
                    address_prefixes=tuple(resolved_prefixes),
                    predicates=event.scope.predicates,
                    include_future_descendants=event.scope.include_future_descendants,
                ),
            )
        )
    return tuple(resolved_events)


def _ee_target_matching_paragraph_numbers_from_root(
    root: ET.Element[str],
    target_title: str,
) -> set[str]:
    """Collect target-matching paragraph numbers from a root already parsed."""
    ns = _ee_xml_ns(root)
    matches: set[str] = set()
    for para in root.iter(f"{{{ns}}}paragrahv"):
        para_nr = para.findtext(f"{{{ns}}}paragrahvNr") or ""
        para_title = para.findtext(f"{{{ns}}}paragrahvPealkiri") or ""
        first_tava = _first_tavatekst_text(para, ns)
        stat_fragment = _extract_intro_statute_fragment(first_tava)
        if para_nr and (
            (para_title and _strict_title_match_para(target_title, para_title))
            or (not para_title and stat_fragment and _title_matches_para(target_title, stat_fragment))
        ):
            matches.add(para_nr.strip())
    return matches


def _ee_extract_target_matching_paragraph_numbers(
    xml_bytes: bytes,
    target_title: str,
    *,
    akt_viide: str = "",
    adjudications_out: list[CompileAdjudication] | None = None,
) -> set[str]:
    try:
        root = ET.fromstring(xml_bytes)
    # lawvm-failloud (AGENTS.md §1.10): only ET.ParseError (malformed RT XML) is
    # the genuinely-expected failure; the prefilter records a typed parse-failed
    # adjudication and conservatively returns empty. Other exceptions propagate.
    except ET.ParseError as exc:
        _ee_emit_prefilter_parse_failed_adjudication(
            rule_id=_EE_EXTRACT_TARGET_MATCHING_PARAGRAPHS_PARSE_FAILED_RULE,
            failure=exc,
            akt_viide=akt_viide or "unknown",
            adjudications_out=adjudications_out,
            message=(
                "Estonia cancelled-pending-ref prefilter skipped paragraph-"
                "matching extraction because the fetched source XML failed "
                "to parse."
            ),
            reason="target_matching_paragraphs_source_xml_parse_failed",
        )
        return set()
    return _ee_target_matching_paragraph_numbers_from_root(root, target_title)


def _ee_source_surface_may_target_title_from_root(
    root: ET.Element[str],
    target_title: str,
) -> bool:
    """Same surface check as the bytes wrapper, on a root already in hand."""
    if not target_title.strip():
        return False
    ns = _ee_xml_ns(root)
    act_title = _ee_act_title_from_root(root)
    if act_title and _title_matches_para(target_title, act_title):
        return True
    for para in root.iter(f"{{{ns}}}paragrahv"):
        para_title = para.findtext(f"{{{ns}}}paragrahvPealkiri") or ""
        first_tava = _first_tavatekst_text(para, ns)
        stat_fragment = _extract_intro_statute_fragment(first_tava)
        if para_title and (
            _strict_title_match_para(target_title, para_title)
            or _title_matches_para(target_title, para_title)
        ):
            return True
        if stat_fragment and _title_matches_para(target_title, stat_fragment):
            return True
        if first_tava and _title_matches_para(target_title, first_tava):
            return True
    body_text = " ".join(part.strip() for part in root.itertext() if part.strip())
    if body_text and _title_matches_para(target_title, body_text):
        return True
    return False


def _ee_source_surface_may_target_title(xml_bytes: bytes, target_title: str) -> bool:
    """Conservative prefilter for expensive source-targeted reparsing.

    A parse failure returns true: this helper may only skip clearly unrelated
    source surfaces, never hide uncertainty.
    """
    if not target_title.strip():
        return False
    try:
        root = ET.fromstring(xml_bytes)
    # lawvm-failloud (AGENTS.md §1.10): a malformed-XML ET.ParseError is the
    # expected failure; this conservative prefilter returns True (never hides
    # uncertainty — see docstring). Any other exception is an unexpected bug and
    # must propagate rather than be absorbed into a spurious "may target".
    except ET.ParseError:
        return True
    return _ee_source_surface_may_target_title_from_root(root, target_title)


def _ee_extract_repealed_source_paragraph_numbers(
    xml_bytes: bytes,
    amended_act_title: str,
    *,
    akt_viide: str = "",
    adjudications_out: list[CompileAdjudication] | None = None,
) -> set[str]:
    try:
        root = ET.fromstring(xml_bytes)
    # lawvm-failloud (AGENTS.md §1.10): only ET.ParseError (malformed RT XML) is
    # the genuinely-expected failure; the prefilter records a typed parse-failed
    # adjudication and conservatively returns empty. Other exceptions propagate.
    except ET.ParseError as exc:
        _ee_emit_prefilter_parse_failed_adjudication(
            rule_id=_EE_EXTRACT_REPEALED_SOURCE_PARAGRAPHS_PARSE_FAILED_RULE,
            failure=exc,
            akt_viide=akt_viide or "unknown",
            adjudications_out=adjudications_out,
            message=(
                "Estonia cancelled-pending-ref prefilter skipped repealed-section "
                "extraction because the fetched source XML failed to parse."
            ),
            reason="repealed_source_paragraphs_source_xml_parse_failed",
        )
        return set()
    return _ee_repealed_source_paragraph_numbers_from_root(root, amended_act_title)


# Nominative lõige does not contain the genitive stem lõik. Either form, or
# punkt, names a partial provision and does not extinguish the section.
_EE_PARTIAL_SOURCE_PROVISION_RE = compile_classifier_regex(
    r"\b(?:lõige|lõik|punkt)",
    re.IGNORECASE,
    classifier_id="estonia.replay.EE_PARTIAL_SOURCE_PROVISION_RE",
    enable_prefilter=True,
)


def _ee_repealed_source_paragraph_numbers_from_root(
    root: ET.Element[str],
    amended_act_title: str,
) -> set[str]:
    """Collect wholly repealed source paragraph numbers from a root already parsed.

    A subsection or point repeal is not evidence that the section is gone.
    """
    ns = _ee_xml_ns(root)
    repealed: set[str] = set()
    for para in root.iter(f"{{{ns}}}paragrahv"):
        para_title = (para.findtext(f"{{{ns}}}paragrahvPealkiri") or "").strip()
        first_tava = _first_tavatekst_text(para, ns)
        if not para_title or not first_tava:
            continue
        if not _strict_title_match_para(amended_act_title, para_title):
            continue
        if "jäetakse välja" not in first_tava.lower():
            continue
        prefix = first_tava.split("jäetakse välja", 1)[0]
        for sec_chunk in re.findall(r'§[^§]+', prefix):
            if _EE_PARTIAL_SOURCE_PROVISION_RE.search(sec_chunk):
                continue
            numbers = re.findall(r'\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*', sec_chunk)
            if not numbers:
                continue
            repealed.add(numbers[0].strip())
            for extra in numbers[1:]:
                repealed.add(extra.strip())
    return repealed


def _ee_extract_rewritten_source_paragraph_numbers(
    xml_bytes: bytes,
    amended_act_title: str,
    *,
    akt_viide: str = "",
    adjudications_out: list[CompileAdjudication] | None = None,
) -> set[str]:
    try:
        root = ET.fromstring(xml_bytes)
    # lawvm-failloud (AGENTS.md §1.10): only ET.ParseError (malformed RT XML) is
    # the genuinely-expected failure; the prefilter records a typed parse-failed
    # adjudication and conservatively returns empty. Other exceptions propagate.
    except ET.ParseError as exc:
        _ee_emit_prefilter_parse_failed_adjudication(
            rule_id=_EE_EXTRACT_REWRITTEN_SOURCE_PARAGRAPHS_PARSE_FAILED_RULE,
            failure=exc,
            akt_viide=akt_viide or "unknown",
            adjudications_out=adjudications_out,
            message=(
                "Estonia cancelled-pending-ref prefilter skipped rewritten-section "
                "extraction because the fetched source XML failed to parse."
            ),
            reason="rewritten_source_paragraphs_source_xml_parse_failed",
        )
        return set()
    return _ee_rewritten_source_paragraph_numbers_from_root(root, amended_act_title)


def _ee_rewritten_source_paragraph_numbers_from_root(
    root: ET.Element[str],
    amended_act_title: str,
) -> set[str]:
    """Collect rewritten source paragraph numbers from a root already parsed."""
    ns = _ee_xml_ns(root)
    rewritten: set[str] = set()
    for para in root.iter(f"{{{ns}}}paragrahv"):
        para_title = (para.findtext(f"{{{ns}}}paragrahvPealkiri") or "").strip()
        first_tava = _first_tavatekst_text(para, ns)
        if not para_title and not first_tava:
            continue
        if not _strict_title_match_para(amended_act_title, para_title or first_tava):
            continue
        texts: list[str] = []
        if first_tava:
            texts.append(first_tava)
        for st in para.iter(f"{{{ns}}}sisuTekst"):
            for hk in st.findall(f"{{{ns}}}HTMLKonteiner"):
                texts.extend(parse_html_op_items(hk.text or ""))
            for t in st.findall(f"{{{ns}}}tavatekst"):
                txt = " ".join(str(_t) for _t in t.itertext()).replace('\xa0', ' ')
                txt = re.sub(r'\s+', ' ', txt).strip()
                if txt:
                    texts.append(txt)
        for txt in texts:
            plain = re.sub(r'^\(?\d[\d\s_]*\)\s*', '', txt).strip()
            for match in re.finditer(
                r'\bparagrahvi\s+(\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)\b'
                r'(?:(?!\bparagrahvi\b).){0,120}\btekst(?:i)?\b'
                r'(?:(?!\bparagrahvi\b).){0,120}\bmuudetakse\b',
                plain,
                re.IGNORECASE | re.DOTALL,
            ):
                if _EE_PARTIAL_SOURCE_PROVISION_RE.search(match.group(0)):
                    continue
                rewritten.add(_normalize_num(match.group(1).strip()))
    return rewritten


_EE_CANCELLED_PENDING_REF_FILTER_RULE = "ee_cancelled_pending_amendment_ref_filtered"
_EE_CANCELLED_PENDING_REF_FETCH_FAILED_RULE = "ee_cancelled_pending_ref_source_fetch_failed"
_EE_CANCELLED_PENDING_REF_METADATA_PARSE_FAILED_RULE = "ee_cancelled_pending_ref_metadata_parse_failed"
_EE_REF_SLICE_OP_FILTER_RULE = "ee_ref_slice_operation_filtered"
_EE_AMENDMENT_SOURCE_FETCH_FAILED_RULE = "ee_amendment_source_fetch_failed"
_EE_AMENDMENT_PARSE_FAILED_RULE = "ee_amendment_parse_failed"
_EE_TEMPORAL_SOURCE_SCAN_FAILED_RULE = "ee_temporal_source_scan_failed"
_EE_PENDING_SOURCE_ACT_COMMENCEMENT_FETCH_FAILED_RULE = "ee_pending_source_act_commencement_source_fetch_failed"
_EE_PENDING_AMENDMENT_METAPASS_PARSE_FAILED_RULE = "ee_pending_amendment_metapass_parse_failed"
_EE_ORACLE_PARSE_FAILED_RULE = "ee_oracle_parse_failed"
_EE_CONSISTENCY_CHECK_FAILED_RULE = "ee_consistency_check_failed"
_EE_EXTRACT_ACT_TITLE_PARSE_FAILED_RULE = "ee_extract_act_title_parse_failed"
_EE_EXTRACT_TARGET_MATCHING_PARAGRAPHS_PARSE_FAILED_RULE = (
    "ee_extract_target_matching_paragraphs_parse_failed"
)
_EE_EXTRACT_REPEALED_SOURCE_PARAGRAPHS_PARSE_FAILED_RULE = (
    "ee_extract_repealed_source_paragraphs_parse_failed"
)
_EE_EXTRACT_REWRITTEN_SOURCE_PARAGRAPHS_PARSE_FAILED_RULE = (
    "ee_extract_rewritten_source_paragraphs_parse_failed"
)


def _ee_rt_xml_source_lane_detail(
    *,
    rule_id: str,
    phase: str,
    reason: str,
    akt_viide: str,
    attempt_status: str,
    selected_lane: str,
    selected: bool,
    blocking: bool = True,
) -> SourceLaneSelectionEvidence:
    """Build RT-XML source-lane selection as the shared typed carrier.

    Projection to diagnostic/JSON detail is the caller's job at the
    adjudication or wire nest — this function does not flatten the typed
    evidence.
    """

    locator = f"ee/{akt_viide}"
    return SourceLaneSelectionEvidence(
        rule_id=rule_id,
        phase=phase,
        reason=reason,
        selected_lane=selected_lane,
        selected_locator=locator if selected else "",
        attempts=(
            SourceLaneAttempt(
                lane="riigi_teataja_xml",
                locator=locator,
                lane_attempt_status=attempt_status,
            ),
        ),
        blocking=blocking,
        strict_disposition="block" if blocking else "record",
        quirks_disposition=QuirksDisposition.RECORD,
    )


def _nest_ee_rt_xml_source_lane_selection(
    evidence: SourceLaneSelectionEvidence,
) -> dict[str, Any]:
    """Flatten RT-XML source-lane evidence only when nesting into adjudication detail."""

    return evidence.to_diagnostic_detail()


def _ee_orchestration_adjudication(
    *,
    kind: str,
    message: str,
    source_statute: str,
    detail: dict[str, Any],
    phase: str,
    family: str,
    blocking: bool = False,
    op_id: str = "",
) -> CompileAdjudication:
    local_detail = dict(detail)
    reason = str(local_detail.pop("reason", "") or "")
    normalized_detail = diagnostic_detail(
        rule_id=kind,
        phase=phase,
        family=family,
        reason=reason,
        blocking=blocking,
        detail=local_detail,
    )
    return CompileAdjudication(
        kind=kind,
        message=message,
        source_statute=source_statute,
        op_id=op_id,
        blocking=blocking,
        phase=phase,
        detail=normalized_detail,
    )


def _ee_commencement_totality_probe_enabled() -> bool:
    """Default-off env gate for the EE commencement-effect totality probe (D7).

    Thin lazy indirection over
    ``estonia.per_op_audit_probe.commencement_totality_probe_enabled`` so the
    fold-exit reads the gate as one fact; default-off keeps production replay
    byte-identical with the probe disabled.
    """
    from lawvm.estonia.per_op_audit_probe import commencement_totality_probe_enabled

    return commencement_totality_probe_enabled()


def _ee_probe_commencement_effect_totality(
    *,
    ops: list[LegalOperation],
    temporal_events: tuple[TemporalEvent, ...],
    adjudications_out: list[CompileAdjudication],
    source_statute: str,
) -> None:
    """Project the core commencement-effect totality audit (D7) into the EE sink.

    Observation-only: delegates to the core-owned ``assert_effect_totality``
    (reused verbatim) via the EE probe module, which appends a non-blocking
    ``CompileAdjudication`` per op that reached compile-timelines without
    temporal authority or an owned pending classification. Never mutates state.
    """
    from lawvm.estonia.per_op_audit_probe import probe_ee_commencement_effect_totality

    probe_ee_commencement_effect_totality(
        ops,
        temporal_events,
        adjudications_out=adjudications_out,
        source_statute=source_statute,
    )


def _ee_emit_prefilter_parse_failed_adjudication(
    *,
    rule_id: str,
    failure: BaseException,
    akt_viide: str,
    adjudications_out: list[CompileAdjudication] | None,
    message: str,
    reason: str,
) -> None:
    """Append a non-blocking ``record`` adjudication for an XML-parse failure
    swallowed by a prefilter helper.

    Per AGENTS.md §1.10 / §1.8: prefilter helpers that wrap
    ``xml.etree.ElementTree.fromstring`` in a broad ``except Exception``
    must emit a typed diagnostic before their conservative empty return,
    not silently swallow. Prefilter helpers never widen scope (their
    empty result is a conservative skip), so the disposition is
    non-blocking ``record`` rather than ``block``.
    """
    if adjudications_out is None:
        return
    typed_source_lane = _ee_rt_xml_source_lane_detail(
        rule_id=rule_id,
        phase="parse",
        reason=reason,
        akt_viide=akt_viide,
        attempt_status="selected_parse_failed",
        selected_lane="riigi_teataja_xml",
        selected=True,
    )
    adjudications_out.append(
        _ee_orchestration_adjudication(
            kind=rule_id,
            message=message,
            source_statute=f"ee/{akt_viide}",
            detail={
                "ref_amendment": akt_viide,
                "reason": reason,
                "exception_type": type(failure).__name__,
                "exception": str(failure),
                "source_lane_selection": _nest_ee_rt_xml_source_lane_selection(
                    typed_source_lane
                ),
            },
            phase="parse",
            family="source_lane_failure",
            blocking=False,
        )
    )


def _ee_filter_cancelled_pending_refs(
    refs: list[AmendmentRef],
    *,
    target_title: str,
    archive: Any,
    adjudications_out: list[CompileAdjudication] | None = None,
    successful_xml_cache: dict[str, bytes] | None = None,
) -> FilterResult[AmendmentRef]:
    if len(refs) < 2 or not target_title:
        return filter_result_from_parts(accepted_items=tuple(refs))

    ref_roots: dict[str, ET.Element[str]] = {}
    ref_titles: dict[str, str] = {}
    target_sections: dict[str, set[str]] = {}
    for ref in refs:
        try:
            xml_bytes = _ee_fetch_rt_xml_cached(ref.aktViide, archive, successful_xml_cache)
        # lawvm-failloud (AGENTS.md §1.10): only an expected source-unavailable
        # fetch failure (_EE_AMENDMENT_FETCH_EXPECTED_ERRORS) is recorded here as
        # an incomplete source lane; the ref is conservatively retained. Other
        # exceptions are unexpected bugs and must propagate.
        except _EE_AMENDMENT_FETCH_EXPECTED_ERRORS as exc:
            if adjudications_out is not None:
                typed_source_lane = _ee_rt_xml_source_lane_detail(
                    rule_id=_EE_CANCELLED_PENDING_REF_FETCH_FAILED_RULE,
                    phase="acquisition",
                    reason="pending_ref_source_fetch_failed",
                    akt_viide=ref.aktViide,
                    attempt_status="fetch_failed",
                    selected_lane="no_source_lane_selected_fetch_failed",
                    selected=False,
                )
                adjudications_out.append(
                    _ee_orchestration_adjudication(
                        kind=_EE_CANCELLED_PENDING_REF_FETCH_FAILED_RULE,
                        message=(
                            "Could not fetch an Estonia pending-amendment source while "
                            "checking cancellation by same-commencement later acts; retaining "
                            "the reference and recording the incomplete source lane."
                        ),
                        source_statute=f"ee/{ref.aktViide}",
                        phase="acquisition",
                        family="pending_amendment_cancellation_filter",
                        blocking=True,
                        detail={
                            "ref_amendment": ref.aktViide,
                            "reason": "pending_ref_source_fetch_failed",
                            "exception_type": type(exc).__name__,
                            "source_lane_selection": _nest_ee_rt_xml_source_lane_selection(
                                typed_source_lane
                            ),
                        },
                    )
                )
            continue
        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError as exc:
            if adjudications_out is not None:
                adjudications_out.append(
                    _ee_orchestration_adjudication(
                        kind=_EE_CANCELLED_PENDING_REF_METADATA_PARSE_FAILED_RULE,
                        message=(
                            "Could not parse an Estonia pending-amendment source while "
                            "checking cancellation by same-commencement later acts; retaining "
                            "the reference and recording the incomplete metadata lane."
                        ),
                        source_statute=f"ee/{ref.aktViide}",
                        phase="metadata_extraction",
                        family="pending_amendment_cancellation_filter",
                        blocking=True,
                        detail={
                            "ref_amendment": ref.aktViide,
                            "reason": "pending_ref_metadata_parse_failed",
                            "exception_type": type(exc).__name__,
                            "error": str(exc),
                        },
                    )
                )
            continue
        ref_roots[ref.aktViide] = root
        ref_titles[ref.aktViide] = _ee_act_title_from_root(root)
        target_sections[ref.aktViide] = _ee_target_matching_paragraph_numbers_from_root(
            root,
            target_title,
        )

    # Identity is the amendment slice (act + effective date), not the act id.
    # A future slice's cancellation must not drop an earlier slice of the same act.
    # Whole-slice exclusion requires every target paragraph to be wholly repealed
    # or rewritten. A partial provision, or a proper subset of the paragraphs,
    # leaves the slice in force.
    cancelled: set[tuple[str, str]] = set()
    sorted_refs = sorted(refs, key=_ee_ref_sort_key)
    for idx, ref in enumerate(sorted_refs):
        target_paras = target_sections.get(ref.aktViide) or set()
        if not target_paras:
            continue
        ref_title = ref_titles.get(ref.aktViide, "")
        if not ref_title:
            continue
        slice_key = (ref.aktViide, ref.joustumine)
        for later in sorted_refs[idx + 1:]:
            if later.joustumine > ref.joustumine:
                break
            if (later.aktViide, later.joustumine) == slice_key:
                continue
            repealer_root = ref_roots.get(later.aktViide)
            if repealer_root is None:
                continue
            repealed_paras = _ee_repealed_source_paragraph_numbers_from_root(
                repealer_root,
                ref_title,
            )
            if target_paras and target_paras.issubset(repealed_paras):
                cancelled.add(slice_key)
                if adjudications_out is not None:
                    adjudications_out.append(
                        _ee_orchestration_adjudication(
                            kind=_EE_CANCELLED_PENDING_REF_FILTER_RULE,
                            message=(
                                "Filtered a pending Estonia amendment reference because a later "
                                "same-commencement source act repeals all target paragraphs before replay."
                            ),
                            source_statute=f"ee/{later.aktViide}",
                            phase="temporal",
                            family="pending_amendment_cancellation_filter",
                            detail={
                                "filtered_amendment": ref.aktViide,
                                "filtered_effective": ref.joustumine,
                                "filtering_amendment": later.aktViide,
                                "reason": "source_paragraphs_repealed_before_commencement",
                                "target_paragraphs": tuple(sorted(target_paras)),
                                "matched_paragraphs": tuple(sorted(repealed_paras)),
                                "target_title": target_title,
                                "source_act_title": ref_title,
                            },
                        )
                    )
                break
            rewritten_paras = _ee_rewritten_source_paragraph_numbers_from_root(
                repealer_root,
                ref_title,
            )
            if target_paras and target_paras.issubset(rewritten_paras):
                cancelled.add(slice_key)
                if adjudications_out is not None:
                    adjudications_out.append(
                        _ee_orchestration_adjudication(
                            kind=_EE_CANCELLED_PENDING_REF_FILTER_RULE,
                            message=(
                                "Filtered a pending Estonia amendment reference because a later "
                                "same-commencement source act rewrites all target paragraphs before replay."
                            ),
                            source_statute=f"ee/{later.aktViide}",
                            phase="temporal",
                            family="pending_amendment_cancellation_filter",
                            detail={
                                "filtered_amendment": ref.aktViide,
                                "filtered_effective": ref.joustumine,
                                "filtering_amendment": later.aktViide,
                                "reason": "source_paragraphs_rewritten_before_commencement",
                                "target_paragraphs": tuple(sorted(target_paras)),
                                "matched_paragraphs": tuple(sorted(rewritten_paras)),
                                "target_title": target_title,
                                "source_act_title": ref_title,
                            },
                        )
                    )
                break

    accepted = [ref for ref in refs if (ref.aktViide, ref.joustumine) not in cancelled]
    rejected = [
        RejectedItem(
            item=ref,
            reason=(
                "cancelled_pending_amendment: "
                f"{ref.aktViide}@{ref.joustumine} is cancelled by a later same-commencement source act"
            ),
            reason_code="cancelled_pending_amendment",
            blocking=False,
        )
        for ref in refs
        if (ref.aktViide, ref.joustumine) in cancelled
    ]
    return FilterResult(
        accepted_items=tuple(accepted),
        rejected_items=tuple(rejected),
    )


def _ee_filter_ops_for_ref_slice(
    ops: list[LegalOperation],
    *,
    ref: AmendmentRef,
    base_refs: tuple[AmendmentRef, ...],
    all_refs: tuple[AmendmentRef, ...] = (),
    as_of: str = "",
    adjudications_out: list[CompileAdjudication] | None = None,
) -> FilterResult[LegalOperation]:
    """Filter one act's ops to the executable slice owned by ``ref``.

    Earliest known slices may carry unsliced ops plus clause-local ops for the
    same date. Later slices may only carry clause-local ops that are explicitly
    tagged with that later effective date.
    """
    same_act_refs = tuple(
        candidate
        for candidate in (*base_refs, *all_refs)
        if candidate.aktViide == ref.aktViide and candidate.joustumine
    )
    has_earlier_slice = any(candidate.joustumine < ref.joustumine for candidate in same_act_refs)
    later_ref_dates = sorted({candidate.joustumine for candidate in same_act_refs if candidate.joustumine > ref.joustumine})
    next_later_ref_date = later_ref_dates[0] if later_ref_dates else ""
    any_local_slice_ops = any(
        op.source is not None and op.source.effective
        for op in ops
    )

    def _record_filtered_op(op: LegalOperation, reason: str, *, effective: str = "") -> None:
        if adjudications_out is None:
            return
        adjudications_out.append(
            _ee_orchestration_adjudication(
                kind=_EE_REF_SLICE_OP_FILTER_RULE,
                message="Filtered an Estonia operation outside the executable slice for this amendment reference.",
                source_statute=op.source.statute_id if op.source is not None else f"ee/{ref.aktViide}",
                op_id=op.op_id,
                phase="temporal",
                family="ref_slice_filter",
                detail={
                    "reason": reason,
                    "ref_amendment": ref.aktViide,
                    "ref_effective": ref.joustumine,
                    "op_effective": effective,
                    "next_later_ref_effective": next_later_ref_date,
                    "as_of": as_of,
                    "target": str(op.target),
                    "action": legacy_text_action_value(op),
                },
            )
        )

    if any_local_slice_ops:
        filtered_ops: list[LegalOperation] = []
        rejected_ops: list[RejectedItem[LegalOperation]] = []

        def _record_and_reject(op: LegalOperation, reason: str, *, effective: str = "") -> None:
            _record_filtered_op(op, reason, effective=effective)
            rejected_ops.append(
                RejectedItem(
                    item=op,
                    reason=f"{reason}: op effective {effective!r} outside ref slice {ref.joustumine!r}",
                    reason_code=reason,
                    blocking=False,
                )
            )

        for op in ops:
            effective = op.source.effective if op.source is not None else ""
            if not effective:
                if not has_earlier_slice:
                    filtered_ops.append(op)
                else:
                    _record_and_reject(op, "unsliced_op_after_earlier_same_act_slice", effective=effective)
                continue
            effective_window_date = effective
            if effective < ref.joustumine:
                if has_earlier_slice:
                    _record_and_reject(op, "op_effective_before_ref_after_earlier_same_act_slice", effective=effective)
                    continue
                effective_window_date = ref.joustumine
            if next_later_ref_date and effective_window_date >= next_later_ref_date:
                _record_and_reject(op, "op_effective_belongs_to_later_same_act_slice", effective=effective)
                continue
            if as_of and effective > as_of:
                _record_and_reject(op, "op_effective_after_requested_pit", effective=effective)
                continue
            filtered_ops.append(op)
        return FilterResult(
            accepted_items=tuple(filtered_ops),
            rejected_items=tuple(rejected_ops),
        )

    return filter_result_from_parts(accepted_items=ops)


_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE = "ee_pending_amendment_text_precompose"
_EE_PENDING_SOURCE_ACT_COMMENCEMENT_PRECOMPOSE_RULE = "ee_pending_source_act_commencement_precompose"


def _ee_old_format_tag_value(op: LegalOperation, prefix: str) -> str:
    for tag in op.provenance_tags:
        if tag.startswith(prefix):
            return tag[len(prefix) :].strip()
    return ""


def _ee_pending_patch_target_parts(op: LegalOperation) -> tuple[str, str] | None:
    section = ""
    item = ""
    for kind, label in op.target.path:
        if kind == "section":
            section = label
        elif kind == "item":
            item = label
    if not section or not item:
        return None
    return section, item


_EE_COMMENCEMENT_REPLACEMENT_ITEM_RE = re.compile(
    r"\bparagrahv(?:i)?\s+\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\s+muudetakse\s+ja\s+sõnastatakse",
    re.IGNORECASE,
)
_EE_COMMENCEMENT_YEAR_FIRST_RE = compile_classifier_regex(
    r"(\d{4})\.\s*aasta\s+(\d{1,2})\.\s*([A-Za-zÕÄÖÜŠŽõäöüšž]+)",
    re.IGNORECASE,
    classifier_id="estonia.replay.EE_COMMENCEMENT_YEAR_FIRST_RE",
    enable_prefilter=False,
)
_EE_COMMENCEMENT_DAY_FIRST_RE = compile_classifier_regex(
    r"(\d{1,2})\.\s*([A-Za-zÕÄÖÜŠŽõäöüšž]+)\s+(\d{4})\.\s*a",
    re.IGNORECASE,
    classifier_id="estonia.replay.EE_COMMENCEMENT_DAY_FIRST_RE",
    enable_prefilter=False,
)
# One left-to-right scan yields the union of both date orders. Neither date
# form can overlap another match of its own form, so the two independent
# finditer passes this replaces visited exactly these start positions. The
# zero-width lookaheads let the single scan also reach one form when it begins
# inside the other form's span (for example a day-first date sharing a
# year-first date's day and month).
_EE_COMMENCEMENT_DATE_RE = compile_classifier_regex(
    r"(?=(?:" + _EE_COMMENCEMENT_YEAR_FIRST_RE.pattern + r"))|(?=(?:"
    + _EE_COMMENCEMENT_DAY_FIRST_RE.pattern
    + r"))",
    re.IGNORECASE,
    classifier_id="ee.commencement_date_union",
)


def _ee_iso_from_year_day_month(year: str, day: str, month_token: str) -> str:
    month_number = _ee_month_number(month_token)
    if month_number is None:
        return ""
    return f"{int(year):04d}-{month_number:02d}-{int(day):02d}"


def _ee_source_act_commencement_replacement_dates_from_root(
    root: ET.Element[str],
    *,
    amended_act_title: str,
) -> tuple[str, ...]:
    """Absolute commencement dates this already-parsed act states.

    The returned tuple is a set sorted for stability. Document order is not a
    legal rank: two dates from one instrument are a same-date conflict.
    """
    later_title = _ee_act_title_from_root(root)
    if not _strict_title_match_para(amended_act_title, later_title):
        return ()
    ns = _ee_xml_ns(root)
    found: set[str] = set()
    for html_container in root.iter(f"{{{ns}}}HTMLKonteiner"):
        for item_text in parse_html_op_items(html_container.text or ""):
            item_lower = item_text.lower()
            if "seaduse jõustumine" not in item_lower or "jõustub" not in item_lower:
                continue
            if _EE_COMMENCEMENT_REPLACEMENT_ITEM_RE.search(item_text) is None:
                continue
            for match in _EE_COMMENCEMENT_DATE_RE.finditer(item_text):
                if match.group(1) is not None:
                    iso = _ee_iso_from_year_day_month(
                        match.group(1), match.group(2), match.group(3)
                    )
                else:
                    iso = _ee_iso_from_year_day_month(
                        match.group(6), match.group(4), match.group(5)
                    )
                if iso:
                    found.add(iso)
    return tuple(sorted(found))


@dataclass(frozen=True, slots=True)
class _EeCommencementComposition:
    """Composed commencement date, or a required wave that stayed ambiguous.

    ``unresolved`` is the eligibility decision. ``effective`` is set only when
    every required wave resolved to one date and at least one wave changed the
    original date. An unresolved wave leaves ``effective`` empty: failure to
    choose a date is not the previous date.
    """

    effective: str | None
    unresolved: bool


def _ee_compose_effective_commencement_replacements(
    *,
    original_effective: str,
    waves: dict[str, list[tuple[tuple[str, ...], AmendmentRef]]],
    earlier_akt: str,
    earlier_title: str,
    as_of: str,
    adjudications: list[CompileAdjudication],
) -> _EeCommencementComposition:
    """Compose commencement replacements in instrument-effective order.

    Each wave is one effective date already carried on the events. A wave that
    states two dates has no ordering premise (§1.7). That wave is not applied
    and later waves are not walked. The act is unresolved. The caller withholds
    it. A diagnostic written into ``adjudications`` is evidence only; an empty
    sink does not restore the previous effective date.
    """
    current = original_effective
    applied = False
    for instrument_effective in sorted(waves):
        stated: set[str] = set()
        instrument_ids: set[str] = set()
        for dates, later_ref in waves[instrument_effective]:
            stated.update(dates)
            instrument_ids.add(later_ref.aktViide)
        ordered_ids = tuple(sorted(instrument_ids))
        ordered_dates = tuple(sorted(stated))
        if len(ordered_dates) != 1:
            # Same-date conflict is ambiguity. Do not select ordered_dates[0].
            adjudications.append(
                _ee_orchestration_adjudication(
                    kind=_EE_PENDING_SOURCE_ACT_COMMENCEMENT_PRECOMPOSE_RULE,
                    message=(
                        "Refused an Estonia source act because commencement replacements "
                        "share an effective date and the events carry no ordering premise."
                    ),
                    source_statute=f"ee/{earlier_akt}",
                    phase="temporal",
                    family="pending_source_act_precomposition",
                    detail={
                        "earlier_amendment": earlier_akt,
                        "instrument_effective": instrument_effective,
                        "stated_dates": ordered_dates,
                        "instrument_amendments": ordered_ids,
                        "old_effective": current,
                        "as_of": as_of,
                        "amended_act_title": earlier_title,
                        "reason": "same_date_commencement_replacement_unresolved",
                    },
                )
            )
            return _EeCommencementComposition(effective=None, unresolved=True)
        replacement_date = ordered_dates[0]
        if replacement_date == current:
            continue
        applied = True
        later_amendment = ordered_ids[0] if len(ordered_ids) == 1 else ",".join(ordered_ids)
        adjudications.append(
            _ee_orchestration_adjudication(
                kind=_EE_PENDING_SOURCE_ACT_COMMENCEMENT_PRECOMPOSE_RULE,
                message=(
                    "Applied an explicit source-act commencement replacement before "
                    "deciding whether the pending source act is executable at this PIT date."
                ),
                source_statute=(
                    f"ee/{ordered_ids[0]}" if len(ordered_ids) == 1 else f"ee/{earlier_akt}"
                ),
                phase="temporal",
                family="pending_source_act_precomposition",
                detail={
                    "earlier_amendment": earlier_akt,
                    "later_amendment": later_amendment,
                    "old_effective": current,
                    "new_effective": replacement_date,
                    "as_of": as_of,
                    "amended_act_title": earlier_title,
                },
            )
        )
        current = replacement_date
    if not applied:
        return _EeCommencementComposition(effective=None, unresolved=False)
    return _EeCommencementComposition(effective=current, unresolved=False)


def _ee_precompose_pending_source_act_commencements(
    refs: tuple[AmendmentRef, ...],
    *,
    as_of: str,
    archive: Any,
    adjudications_out: list[CompileAdjudication] | None = None,
    successful_xml_cache: dict[str, bytes] | None = None,
) -> FilterResult[AmendmentRef]:
    """Apply source-backed commencement amendments to pending source-act refs.

    A required wave that states more than one commencement date is ambiguity
    (§1.7). The source act is refused on the rejected lane. That refusal does
    not depend on ``adjudications_out``: a missing sink still withholds the act.
    """
    if len(refs) < 2:
        return filter_result_from_parts(accepted_items=refs)

    root_by_ref: dict[str, ET.Element[str] | None] = {}
    title_by_ref: dict[str, str] = {}
    adjudications = adjudications_out if adjudications_out is not None else []
    for ref in refs:
        try:
            xml_bytes = _ee_fetch_rt_xml_cached(ref.aktViide, archive, successful_xml_cache)
        # lawvm-failloud (AGENTS.md §1.10): only an expected source-unavailable
        # fetch failure (_EE_AMENDMENT_FETCH_EXPECTED_ERRORS) is recorded here;
        # the amendment is skipped from precomposition. Other exceptions are
        # unexpected bugs and must propagate.
        except _EE_AMENDMENT_FETCH_EXPECTED_ERRORS as exc:
            typed_source_lane = _ee_rt_xml_source_lane_detail(
                rule_id=_EE_PENDING_SOURCE_ACT_COMMENCEMENT_FETCH_FAILED_RULE,
                phase="acquisition",
                reason="pending_source_act_commencement_source_fetch_failed",
                akt_viide=ref.aktViide,
                attempt_status="fetch_failed",
                selected_lane="no_source_lane_selected_fetch_failed",
                selected=False,
            )
            adjudications.append(
                _ee_orchestration_adjudication(
                    kind=_EE_PENDING_SOURCE_ACT_COMMENCEMENT_FETCH_FAILED_RULE,
                    message=(
                        "Estonia pending source-act commencement precomposition skipped "
                        "an amendment because its source XML could not be fetched."
                    ),
                    source_statute=f"ee/{ref.aktViide}",
                    phase="acquisition",
                    family="source_pathology",
                    blocking=True,
                    detail={
                        "amendment": ref.aktViide,
                        "effective": ref.joustumine,
                        "as_of": as_of,
                        "error": str(exc),
                        "source_lane_selection": _nest_ee_rt_xml_source_lane_selection(
                            typed_source_lane
                        ),
                    },
                )
            )
            continue
        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError as exc:
            root_by_ref[ref.aktViide] = None
            _ee_emit_prefilter_parse_failed_adjudication(
                rule_id=_EE_EXTRACT_ACT_TITLE_PARSE_FAILED_RULE,
                failure=exc,
                akt_viide=ref.aktViide,
                adjudications_out=adjudications,
                message=(
                    "Estonia pending-amendment prefilter skipped act-title "
                    "extraction because the fetched source XML failed to parse."
                ),
                reason="act_title_source_xml_parse_failed",
            )
            title_by_ref[ref.aktViide] = ""
            continue
        root_by_ref[ref.aktViide] = root
        title_by_ref[ref.aktViide] = _ee_act_title_from_root(root)

    refs_by_act: dict[str, list[AmendmentRef]] = {}
    for ref in refs:
        refs_by_act.setdefault(ref.aktViide, []).append(ref)

    final_effective: dict[str, str] = {}
    unresolved_acts: set[str] = set()
    for akt_viide, act_refs in refs_by_act.items():
        earlier_title = title_by_ref.get(akt_viide, "")
        if not earlier_title:
            continue
        passed_dates = [ref.passed for ref in act_refs if ref.passed]
        original_dates = [ref.joustumine for ref in act_refs if ref.joustumine]
        if not passed_dates or not original_dates:
            continue
        act_passed = min(passed_dates)
        original_effective = min(original_dates)
        waves: dict[str, list[tuple[tuple[str, ...], AmendmentRef]]] = {}
        for later_ref in refs:
            if later_ref.aktViide == akt_viide:
                continue
            if not later_ref.joustumine or not later_ref.passed:
                continue
            if later_ref.passed < act_passed:
                continue
            if as_of and later_ref.joustumine > as_of:
                continue
            later_root = root_by_ref.get(later_ref.aktViide)
            if later_root is None:
                continue
            stated_dates = _ee_source_act_commencement_replacement_dates_from_root(
                later_root,
                amended_act_title=earlier_title,
            )
            if not stated_dates:
                continue
            waves.setdefault(later_ref.joustumine, []).append((stated_dates, later_ref))
        if not waves:
            continue
        composed = _ee_compose_effective_commencement_replacements(
            original_effective=original_effective,
            waves=waves,
            earlier_akt=akt_viide,
            earlier_title=earlier_title,
            as_of=as_of,
            adjudications=adjudications,
        )
        if composed.unresolved:
            unresolved_acts.add(akt_viide)
            continue
        if composed.effective is not None:
            final_effective[akt_viide] = composed.effective

    updated_refs: list[AmendmentRef] = []
    rejected_refs: list[RejectedItem[AmendmentRef]] = []
    for ref in refs:
        if ref.aktViide in unresolved_acts:
            rejected_refs.append(
                RejectedItem(
                    item=ref,
                    reason=(
                        "same_date_commencement_replacement_unresolved: "
                        f"{ref.aktViide}@{ref.joustumine} has conflicting required "
                        "commencement replacements and no precedence rule"
                    ),
                    reason_code="same_date_commencement_replacement_unresolved",
                    blocking=True,
                )
            )
            continue
        replacement_date = final_effective.get(ref.aktViide)
        if replacement_date is None or replacement_date == ref.joustumine:
            updated_refs.append(ref)
            continue
        if replacement_date <= as_of:
            updated_refs.append(
                AmendmentRef(
                    aktViide=ref.aktViide,
                    passed=ref.passed,
                    joustumine=replacement_date,
                )
            )
    return FilterResult(
        accepted_items=tuple(sorted(updated_refs, key=_ee_ref_sort_key)),
        rejected_items=tuple(
            sorted(rejected_refs, key=lambda rejected: _ee_ref_sort_key(rejected.item))
        ),
    )


def _ee_precompose_pending_amendment_text_patches(
    ops: list[LegalOperation],
    *,
    refs: tuple[AmendmentRef, ...],
    amendment_xml_by_ref: dict[str, bytes],
) -> tuple[list[LegalOperation], tuple[CompileAdjudication, ...]]:
    """Apply explicit amendments to not-yet-live amendment payloads.

    Estonia sometimes amends a pending amendment act before that earlier act's
    own target-law mutation has taken effect. This pass composes source-backed
    text replacements against earlier old-format amendment items, final-target
    operations already owned by the earlier pending amendment, and sibling
    text replacements introduced on an already-owned final target.
    """
    updated_ops = list(ops)
    adjudications: list[CompileAdjudication] = []
    sorted_refs = tuple(sorted(refs, key=_ee_ref_sort_key))
    parsed_meta_ops: dict[tuple[str, str], tuple[LegalOperation, ...]] = {}
    title_by_ref: dict[str, str] = {}
    for ref in sorted_refs:
        xml_bytes = amendment_xml_by_ref.get(ref.aktViide)
        if xml_bytes is None:
            continue
        title_by_ref[ref.aktViide] = _ee_extract_act_title(
            xml_bytes,
            akt_viide=ref.aktViide,
            adjudications_out=adjudications,
        )
    surface_may_target_cache: dict[tuple[str, str], bool] = {}

    for later_index, later_ref in enumerate(sorted_refs):
        later_xml = amendment_xml_by_ref.get(later_ref.aktViide)
        if later_xml is None:
            continue
        for earlier_ref in sorted_refs[:later_index]:
            if earlier_ref.aktViide == later_ref.aktViide:
                continue
            earlier_xml = amendment_xml_by_ref.get(earlier_ref.aktViide)
            if earlier_xml is None:
                continue
            earlier_title = title_by_ref.get(earlier_ref.aktViide, "")
            if not earlier_title:
                continue
            surface_key = (later_ref.aktViide, earlier_title)
            if surface_key not in surface_may_target_cache:
                surface_may_target_cache[surface_key] = _ee_source_surface_may_target_title(
                    later_xml,
                    earlier_title,
                )
            if not surface_may_target_cache[surface_key]:
                continue
            meta_key = (later_ref.aktViide, earlier_title)
            if meta_key not in parsed_meta_ops:
                try:
                    parsed = parse_ee_amendment_ops(
                        later_xml,
                        f"ee/{later_ref.aktViide}",
                        target_title=earlier_title,
                        target_source_xml=earlier_xml,
                        ref_effective=later_ref.joustumine,
                        adjudications_out=adjudications,
                    )
                # lawvm-failloud (AGENTS.md §1.10 / §1.8): NOT a silent swallow.
                # During the pending-amendment metapass that re-reads future-oracle
                # amendments to live-update still-targeted text, parse_ee_amendment_ops
                # raises on any unsupported/unparseable amendment shape (ET.ParseError,
                # ValueError, …) — the genuinely-expected source pathology for this
                # best-effort precomposition. The broad catch is intentional: it emits a
                # distinct ee_pending_amendment_metapass_parse_failed adjudication
                # embedding exception_type + message (self-evidencing) before treating
                # the parse as empty, so the failure is accounted for rather than hidden
                # behind a bare ``parsed = []``. Same parse contract the blocking
                # acquisition path (above) records; here non-blocking because the
                # metapass is an optional text-patch refinement, not a load-bearing lane.
                # lawvm-failloud: named pending-amendment parse adjudication owns the source failure.
                except Exception as e:
                    parsed = []
                    typed_source_lane = _ee_rt_xml_source_lane_detail(
                        rule_id=_EE_PENDING_AMENDMENT_METAPASS_PARSE_FAILED_RULE,
                        phase="parse",
                        reason="metapass_parse_failed",
                        akt_viide=later_ref.aktViide,
                        attempt_status="selected_parse_failed",
                        selected_lane="riigi_teataja_xml",
                        selected=True,
                    )
                    adjudications.append(
                        _ee_orchestration_adjudication(
                            kind=_EE_PENDING_AMENDMENT_METAPASS_PARSE_FAILED_RULE,
                            message=(
                                "Estonia pending-amendment metapass skipped a "
                                "later amendment because operation parsing "
                                "failed during text-patch precomposition."
                            ),
                            source_statute=f"ee/{later_ref.aktViide}",
                            detail={
                                "ref_amendment": later_ref.aktViide,
                                "target_title": earlier_title,
                                "reason": "metapass_parse_failed",
                                "exception_type": type(e).__name__,
                                "exception": str(e),
                                "source_lane_selection": _nest_ee_rt_xml_source_lane_selection(
                                    typed_source_lane
                                ),
                            },
                            phase="parse",
                            family="source_lane_failure",
                            blocking=False,
                        )
                    )
                parsed_meta_ops[meta_key] = tuple(parsed)
            for meta_op in parsed_meta_ops[meta_key]:
                if meta_op.text_patch is None:
                    continue
                target_parts = _ee_pending_patch_target_parts(meta_op)
                match_text = meta_op.text_patch.selector.match_text
                replacement = meta_op.text_patch.replacement
                if not match_text or replacement is None:
                    continue
                patched_candidate = False
                if target_parts is not None:
                    target_section, target_item = target_parts
                    for index, candidate in enumerate(updated_ops):
                        if candidate.source is None or candidate.source.statute_id != f"ee/{earlier_ref.aktViide}":
                            continue
                        if _ee_old_format_tag_value(candidate, "old_format_amendment_section:") != target_section:
                            continue
                        if _ee_old_format_tag_value(candidate, "old_format_amendment_item:") != target_item:
                            continue
                        if candidate.payload is None or match_text not in candidate.payload.text:
                            continue
                        patched_payload = replace(
                            candidate.payload,
                            text=candidate.payload.text.replace(match_text, replacement),
                        )
                        patched_op = replace(
                            candidate,
                            payload=patched_payload,
                            witness_rule_id=_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE,
                            provenance_tags=(
                                *candidate.provenance_tags,
                                (
                                    f"{_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE}:"
                                    f"{later_ref.aktViide}:{target_section}:{target_item}"
                                ),
                            ),
                        )
                        updated_ops[index] = patched_op
                        adjudications.append(
                            _ee_orchestration_adjudication(
                                kind=_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE,
                                message=(
                                    "Applied source-backed text replacement to a pending "
                                    "amendment payload before replaying it into the target statute."
                                ),
                                source_statute=f"ee/{later_ref.aktViide}",
                                op_id=candidate.op_id,
                                phase="payload",
                                family="pending_amendment_precomposition",
                                detail={
                                    "earlier_amendment": earlier_ref.aktViide,
                                    "later_amendment": later_ref.aktViide,
                                    "amendment_section": target_section,
                                    "amendment_item": target_item,
                                    "match_text": match_text,
                                    "replacement": replacement,
                                },
                            )
                        )
                        patched_candidate = True
                        break
                    if patched_candidate:
                        continue
                for index, candidate in enumerate(updated_ops):
                    if candidate.source is None or candidate.source.statute_id != f"ee/{earlier_ref.aktViide}":
                        continue
                    if candidate.target != meta_op.target:
                        continue
                    if candidate.text_patch is None or candidate.payload is None:
                        continue
                    if candidate.text_patch.selector.match_text != match_text:
                        continue
                    patched_payload = replace(candidate.payload, text=replacement)
                    patched_patch = replace(candidate.text_patch, replacement=replacement)
                    patched_op = replace(
                        candidate,
                        payload=patched_payload,
                        text_patch=patched_patch,
                        witness_rule_id=_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE,
                        provenance_tags=(
                            *candidate.provenance_tags,
                            (
                                f"{_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE}:"
                                f"{later_ref.aktViide}:target:{str(candidate.target)}"
                            ),
                        ),
                    )
                    updated_ops[index] = patched_op
                    adjudications.append(
                        _ee_orchestration_adjudication(
                            kind=_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE,
                            message=(
                                "Applied source-backed text replacement to a pending "
                                "amendment payload by matching the final target address."
                            ),
                            source_statute=f"ee/{later_ref.aktViide}",
                            op_id=candidate.op_id,
                            phase="payload",
                            family="pending_amendment_precomposition",
                            detail={
                                "earlier_amendment": earlier_ref.aktViide,
                                "later_amendment": later_ref.aktViide,
                                "target": str(candidate.target),
                                "match_text": match_text,
                                "replacement": replacement,
                            },
                        )
                    )
                    patched_candidate = True
                    break
                if patched_candidate:
                    continue
                owns_same_final_target = any(
                    candidate.source is not None
                    and candidate.source.statute_id == f"ee/{earlier_ref.aktViide}"
                    and candidate.target == meta_op.target
                    and candidate.text_patch is not None
                    for candidate in updated_ops
                )
                if target_parts is None and meta_op.target.path and owns_same_final_target:
                    sequence = max((op.sequence for op in updated_ops), default=0) + 1
                    appended_op = replace(
                        meta_op,
                        sequence=sequence,
                        source=OperationSource(
                            statute_id=f"ee/{later_ref.aktViide}",
                            title=meta_op.source.title if meta_op.source else "",
                            enacted=later_ref.passed,
                            effective=later_ref.joustumine,
                            raw_text=meta_op.source.raw_text if meta_op.source else "",
                        ),
                        witness_rule_id=_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE,
                        provenance_tags=(
                            *meta_op.provenance_tags,
                            (
                                f"{_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE}:"
                                f"{later_ref.aktViide}:added-target:{str(meta_op.target)}"
                            ),
                        ),
                    )
                    updated_ops.append(appended_op)
                    adjudications.append(
                        _ee_orchestration_adjudication(
                            kind=_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE,
                            message=(
                                "Added a source-backed pending amendment text replacement "
                                "introduced by a later amendment to the amendment act."
                            ),
                            source_statute=f"ee/{later_ref.aktViide}",
                            op_id=appended_op.op_id,
                            phase="payload",
                            family="pending_amendment_precomposition",
                            detail={
                                "earlier_amendment": earlier_ref.aktViide,
                                "later_amendment": later_ref.aktViide,
                                "target": str(meta_op.target),
                                "match_text": match_text,
                                "replacement": replacement,
                                "mode": "added_final_target_op",
                            },
                        )
                    )
            for meta_op in parsed_meta_ops[meta_key]:
                if meta_op.action is not StructuralAction.REPLACE or meta_op.payload is None:
                    continue
                for index, candidate in enumerate(updated_ops):
                    if candidate.source is None or candidate.source.statute_id != f"ee/{earlier_ref.aktViide}":
                        continue
                    if candidate.action is not StructuralAction.REPLACE:
                        continue
                    if candidate.target != meta_op.target or candidate.payload is None:
                        continue
                    patched_op = replace(
                        candidate,
                        payload=meta_op.payload,
                        witness_rule_id=_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE,
                        provenance_tags=(
                            *candidate.provenance_tags,
                            (
                                f"{_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE}:"
                                f"{later_ref.aktViide}:target:{str(candidate.target)}"
                            ),
                        ),
                    )
                    updated_ops[index] = patched_op
                    adjudications.append(
                        _ee_orchestration_adjudication(
                            kind=_EE_PENDING_AMENDMENT_PRECOMPOSE_RULE,
                            message=(
                                "Applied source-backed replacement to a pending "
                                "amendment payload by matching the final target address."
                            ),
                            source_statute=f"ee/{later_ref.aktViide}",
                            op_id=candidate.op_id,
                            phase="payload",
                            family="pending_amendment_precomposition",
                            detail={
                                "earlier_amendment": earlier_ref.aktViide,
                                "later_amendment": later_ref.aktViide,
                                "target": str(candidate.target),
                            },
                        )
                    )
                    break
    return updated_ops, tuple(adjudications)


def _collapse_subdivision_in_timelines(timelines: dict[LegalAddress, Any]) -> dict[LegalAddress, Any]:
    """Re-key timelines so ``subdivision`` path segments are dropped.

    EE jaotis (subdivision) is an editorial wrapper: a new section inserted by
    an amendment is addressed at division level (chapter/division/section), but
    the consolidated oracle nests it under a subdivision. Both denote the same
    provision. Collapsing the subdivision segment for the consistency comparison
    makes section identity insensitive to whether a section sits inside a
    subdivision wrapper — matching ``section_key_from_path``, which already
    skips division/subdivision. Subdivision container nodes themselves carry no
    own comparison text once collapsed and fold into their parent division.
    """
    collapsed: dict[LegalAddress, Any] = {}
    for address, timeline in timelines.items():
        new_path = tuple((kind, label) for kind, label in address.path if kind != "subdivision")
        if new_path == address.path:
            collapsed[address] = timeline
            continue
        if not new_path:
            # A bare subdivision container collapses away entirely.
            continue
        new_address = LegalAddress(path=new_path)
        # Prefer an existing concrete (non-container) entry on collision.
        collapsed.setdefault(new_address, timeline)
    return collapsed


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------

@dataclass
class EEPitResult:
    """Result of a point-in-time Estonia amendment replay."""
    base_id: str
    as_of: str

    # Replayed state
    base_title: str = ""
    replayed: IRStatute | None = None
    n_ops: int = 0

    # Amendment discovery
    grupi_id: str | None = None
    amendments_total: list[str]  = field(default_factory=list)
    amendments_applied: list[str] = field(default_factory=list)
    amendments_skipped: list[str] = field(default_factory=list)
    amendments_failed: list[str]  = field(default_factory=list)

    # Oracle
    oracle: IRStatute | None = None
    oracle_id: str | None = None
    pair_plan: EEOraclePairPlan | None = None
    source_basis: str = ""
    comparison_class: str = ""
    source_adjudication: SourceAdjudication | None = None

    # Timelines (populated after timeline-primary flip)
    timelines: dict[LegalAddress, ProvisionTimeline] | None = None
    materialization_account: MaterializationAccount | None = None
    temporal_events: tuple[TemporalEvent, ...] = ()
    compiled_ops: tuple[LegalOperation, ...] = ()
    applied_snapshot_ops: tuple[LegalOperation, ...] = ()
    timeline_snapshot_coalescence_accounts: tuple[
        EETimelineSnapshotCoalescenceAccount, ...
    ] = ()
    timeline_snapshot_coalescence_findings: tuple[Finding, ...] = ()

    # Consistency check
    divergences: list[Any] = field(default_factory=list)
    n_mismatch: int = 0
    n_ops_missing: int = 0    # in oracle but not in replay
    n_con_missing: int = 0    # in replay but not in oracle

    # Error
    error: str | None = None

    # Optional replay-adjudication stream from operation application.
    adjudications: list[CompileAdjudication] = field(default_factory=list)

    # Typed apply-result conservation receipt (AGENTS.md §1.8 + §2.9
    # guard-liveness). Populated when the production apply lane routes
    # through ``apply_ee_ops_conserved``: partitions every input op into
    # ``accepted_items`` (its binding landed in ``replayed``) or
    # ``rejected_items`` (its replay skipped, with a typed ``RejectedItem``
    # witness carrying ``reason`` / ``reason_code`` / ``blocking``). Without
    # this field the conserved wrapper exists but is unreachable from
    # production — the §2.9 worst-class silent failure (a guard that exists
    # but is unreachable from the production lane).
    apply_filter_result: FilterResult[LegalOperation] | None = None

    # B-enforcement increment 4 (LS-03): the universal apply seam's OBSERVE-lane
    # findings drained from the production apply fold (``AppliedOp.observations``).
    # These are ADDITIVE, non-blocking observations (role=observation) — chiefly
    # the ``APPLY.RECOVERED_OP_OBSERVED`` / ``APPLY.OCCUPANCY_TRANSITION_OBSERVED``
    # witnesses — that NEVER entered the production ``adjudications`` /
    # ``apply_filter_result``, so the replayed tree + the partition stay
    # byte-identical regardless of this field. It is the corpus
    # occupancy-cleanliness MEASUREMENT carrier: a non-empty
    # ``OCCUPANCY_TRANSITION_OBSERVED`` count means EE's corpus contains invalid
    # occupancy transitions, so the LS-03 gate must stay OBSERVE (not block).
    seam_observations: list[Finding] = field(default_factory=list)

    # Per-op landed-write receipts from the production conserved apply lane.
    # This is additive evidence: it does not authorize replay, but keeps the
    # EE receipt producer reachable from the real replay result so certificate
    # and mutation-account consumers do not depend on an opt-in test sink.
    write_receipts: tuple[WriteReceipt, ...] = ()

    def to_replay_summary(self) -> ReplaySummary:
        """Project this EE-specific result onto the shared ``ReplaySummary``
        contract from ``core/replay_contracts.py``, giving downstream
        tooling (bench / frontier / cross-jurisdiction commands) a
        jurisdiction-agnostic output shape.

        Maps EE-specific fields (``grupi_id``, ``source_basis``,
        ``comparison_class``, etc.) into ``detail``; the core
        ``ReplaySummary`` fields (amendment_count, applied_count,
        divergence_count, consistent, etc.) are populated directly from
        the EE-parallel fields."""
        has_oracle = self.oracle is not None and self.error is None
        return ReplaySummary(
            jurisdiction="ee",
            base_id=self.base_id,
            as_of=self.as_of,
            title=self.base_title,
            replay_status="error" if self.error else "ok",
            error=self.error,
            oracle_id=self.oracle_id or "",
            source_id="",
            amendment_count=len(self.amendments_total),
            applied_count=len(self.amendments_applied),
            skipped_count=len(self.amendments_skipped),
            failed_count=len(self.amendments_failed),
            op_count=self.n_ops,
            consistent=(not bool(self.divergences)) if has_oracle else None,
            divergence_count=len(self.divergences) if has_oracle else None,
            steps=(),
            text_view=None,
            detail={
                "source_basis": self.source_basis,
                "comparison_class": self.comparison_class,
                "grupi_id": self.grupi_id or "",
                "n_mismatch": self.n_mismatch,
                "n_ops_missing": self.n_ops_missing,
                "n_con_missing": self.n_con_missing,
                "adjudication_count": len(self.adjudications),
            },
        )


def build_ee_snapshot_identity_account(
    *,
    pair_plan: EEOraclePairPlan,
    base_xml: bytes,
    oracle_xml: bytes,
    amendment_xml: bytes,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    observed_at: str = "2026-08-16T00:00:00Z",
) -> EESnapshotIdentityAccount:
    """Expose the bounded snapshot-identity producer on the EE production seam.

    The wrapper is an evidence-plane constructor only.  It does not alter the
    replay fold or grant any operation authority; callers explicitly choose to
    retain the resulting account and checker evidence.
    """

    return _build_ee_snapshot_identity_account(
        pair_plan=pair_plan,
        base_xml=base_xml,
        oracle_xml=oracle_xml,
        amendment_xml=amendment_xml,
        base_statute=base_statute,
        compiled_ops=compiled_ops,
        observed_at=observed_at,
    )


def build_ee_repeal_state_pilot(
    *,
    account: EESnapshotIdentityAccount,
    base_statute: IRStatute,
    compiled_ops: tuple[LegalOperation, ...],
    account_compiled_ops: tuple[LegalOperation, ...] | None = None,
) -> EERepealStatePilot:
    """Run the bounded structural-repeal state/root pilot on the EE seam.

    ``account_compiled_ops`` is required when ``compiled_ops`` is an explicit
    family subset of the checked source act; this keeps the X9 full operation
    population independently accounted for instead of silently filtering it.
    """

    return _build_ee_repeal_state_pilot_from_account(
        account=account,
        base_statute=base_statute,
        compiled_ops=compiled_ops,
        account_compiled_ops=account_compiled_ops,
    )


def observe_ee_source_bindings(
    observations: tuple[EERepealSourceBindingInput, ...],
    *,
    source_witnesses: tuple[str, ...],
) -> EERepealSourceBindingReport:
    """Expose total source-binding accounting on the EE production seam."""

    return _build_ee_source_binding_observation(
        observations,
        source_witnesses=source_witnesses,
    )


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def compile_and_materialize_ee_checked_history(
    replay_base: IRStatute,
    operations: list[LegalOperation],
    *,
    as_of: str,
    temporal_events: tuple[TemporalEvent, ...] = (),
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None,
):
    """Compile EE ops-first timelines and remat, forwarding compile-produced influence."""

    compiled = compile_timelines_ex(
        replay_base,
        list(operations),
        temporal_events=temporal_events,
        checked_transition_history_input=checked_transition_history_input,
    )
    materialization = materialize_pit_ex(
        dict(compiled.timelines),
        as_of=as_of,
        base=replay_base,
        admission_context=compiled.absence_admission_context,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    return compiled, materialization


def replay_ee_to_pit(
    base_id: str,
    as_of: str,
    archive: Any = None,
    verbose: bool = False,
    oracle_id: str | None = None,
    temporal_events: tuple[TemporalEvent, ...] = (),
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None,
) -> EEPitResult:
    """Full e2e Estonia PIT replay.

    Args:
        base_id:  Riigi Teataja aktViide (e.g. "113032019003") or local XML path.
        as_of:    Target date YYYY-MM-DD. Amendments effective on or before this
                  date are applied.
        archive:  Farchive instance (default: open riigiteataja_archive.db).
        verbose:  Print progress to stderr.
        oracle_id: Explicit oracle aktViide. If provided, skips redaction feed
                   lookup and uses this terviktekst directly as oracle.

    Returns:
        EEPitResult with replayed statute, oracle, divergence report, and metadata.
    """
    def _log(msg: str) -> None:
        if verbose:
            print(f"  {msg}", file=sys.stderr)

    _archive = archive or open_rt_archive()
    archive_only = isinstance(_archive, ArchiveOnlyRtSources)
    result = EEPitResult(base_id=base_id, as_of=as_of, temporal_events=temporal_events)

    # ── Step 1: Load base act ─────────────────────────────────────────────────
    _log(f"Loading base act {base_id}...")
    try:
        p = Path(base_id)
        if not archive_only and (p.suffix == ".xml" or "/" in base_id):
            base_xml = p.read_bytes()
        else:
            base_xml = fetch_rt_xml(base_id, _archive)
    # lawvm-failloud (AGENTS.md §1.10): NOT a silent swallow. Base acquisition
    # can fail by local file IO (OSError) or RT fetch (RuntimeError /
    # readonly-archive sqlite3.OperationalError); the broad catch is intentional
    # because it records a distinct, self-evidencing "Failed to load base: {e}"
    # banner that classify_ee_replayability maps to BASE_SOURCE_UNAVAILABLE.
    # lawvm-failloud: named base-acquisition failure is returned and classified.
    except Exception as e:
        result.error = f"Failed to load base: {e}"
        return result

    try:
        base = parse_ee_statute(base_xml, f"ee/{base_id}")
    # lawvm-failloud (AGENTS.md §1.10): NOT a silent swallow. parse_ee_statute
    # raises on any malformed/unsupported base XML (ET.ParseError, ValueError,
    # …); the broad catch records a distinct "Failed to parse base: {e}" banner
    # (exception embedded) that classify_ee_replayability maps to
    # BASE_SOURCE_PARSE_ERROR. The failure is recorded and classified, never
    # guessed past.
    # lawvm-failloud: named base-parse failure is returned and classified.
    except Exception as e:
        result.error = f"Failed to parse base: {e}"
        return result

    if archive_only and not base.body.children:
        raise EEArchivePairError(f"ee_archive_pair_missing_body: base edition {base_id}")

    result.base_title = base.title
    _log(f"Base: {base.title[:60]}")

    # ── Step 2: Discover oracle + plan the commensurable pair ─────────────────
    planning = plan_ee_oracle_pair(
        base_id=base_id,
        as_of=as_of,
        base_xml=base_xml,
        archive=_archive,
        oracle_id=oracle_id,
    )
    pair_plan = planning.plan
    result.pair_plan = pair_plan
    result.grupi_id = pair_plan.grupi_id
    result.oracle_id = pair_plan.oracle_id
    result.source_basis = pair_plan.source_basis.value
    result.comparison_class = pair_plan.comparison_class
    result.source_adjudication = pair_plan.source_adjudication

    if oracle_id:
        _log(f"Explicit oracle: {pair_plan.oracle_id}")
    elif pair_plan.grupi_id:
        _log(f"grupiId: {pair_plan.grupi_id}")
        _log(f"Oracle redaction: {pair_plan.oracle_id or '(none found for this date)'}")

    oracle_parse_adjudications: list[CompileAdjudication] = []
    if pair_plan.oracle_is_base:
        result.oracle = base
    elif planning.oracle_xml is not None and pair_plan.oracle_id is not None:
        try:
            result.oracle = parse_ee_statute(planning.oracle_xml, f"ee/{pair_plan.oracle_id}")
        # lawvm-failloud (AGENTS.md §1.10): the oracle is the comparison
        # reference; leaving result.oracle = None silently skips the entire
        # consistency check downstream (it is guarded on `result.oracle is not
        # None`), so a parse failure here must NOT be a verbose-only WARN. Record
        # a distinct, self-evidencing ee_oracle_parse_failed adjudication
        # embedding the oracle id, exception type/message, and a source snippet,
        # so a silently-uncompared replay is always accounted for. parse_ee_statute
        # raises on any malformed/unsupported oracle XML (ET.ParseError,
        # ValueError, …), all of which are this expected source-pathology lane.
        # lawvm-failloud: named oracle-parse adjudication blocks uncompared output.
        except Exception as e:
            _log(f"WARN: oracle parse failed: {e}")
            oracle_parse_adjudications.append(
                _ee_orchestration_adjudication(
                    kind=_EE_ORACLE_PARSE_FAILED_RULE,
                    message=(
                        "Estonia replay could not parse the RT oracle consolidation; "
                        "the consistency check against the oracle is skipped and the "
                        "result is left uncompared."
                    ),
                    source_statute=f"ee/{pair_plan.oracle_id}",
                    detail={
                        "oracle_id": pair_plan.oracle_id,
                        "reason": "oracle_source_xml_parse_failed",
                        "exception_type": type(e).__name__,
                        "exception": str(e),
                        "oracle_xml_head": planning.oracle_xml[:400].decode(
                            "utf-8", errors="replace"
                        ),
                    },
                    phase="parse",
                    family="source_lane_failure",
                    blocking=True,
                )
            )

    if archive_only:
        if result.oracle is None:
            raise EEArchivePairError(f"ee_oracle_parse_failed: comparison edition {oracle_id} could not be parsed")
        if not result.oracle.body.children:
            raise EEArchivePairError(f"ee_archive_pair_missing_body: comparison edition {oracle_id}")

    # ── Step 3: Amendment discovery ───────────────────────────────────────────
    _log(f"Base tekstiliik: {'terviktekst' if pair_plan.base_is_consolidated else 'algtekst'}")

    if pair_plan.base_is_consolidated and pair_plan.oracle_refs:
        _log(
            f"Terviktekst mode: {len(pair_plan.base_refs)} in base, "
            f"{len(pair_plan.oracle_refs)} in oracle, "
            f"{len(pair_plan.amendments_to_apply)} new amendments to apply "
            f"(joustumine <= {as_of})"
        )
    elif pair_plan.base_is_consolidated:
        _log(f"Terviktekst mode (no delta): base is the oracle for {as_of}, 0 new amendments")
    else:
        _log(
            f"algtekst mode: {len(pair_plan.amendments_to_apply)} of "
            f"{len(pair_plan.base_refs)} amendments apply by {as_of}"
        )

    result.amendments_total = [
        ref.aktViide
        for ref in (
            pair_plan.base_refs if pair_plan.base_is_consolidated else pair_plan.amendments_to_apply
        )
    ]
    cancellation_filter_adjudications: list[CompileAdjudication] = []
    successful_amendment_xml_cache: dict[str, bytes] = {}
    cancelled_pending_result = _ee_filter_cancelled_pending_refs(
        sorted(pair_plan.amendments_to_apply, key=_ee_ref_sort_key),
        target_title=base.title,
        archive=_archive,
        adjudications_out=cancellation_filter_adjudications,
        successful_xml_cache=successful_amendment_xml_cache,
    )
    to_apply = list(cancelled_pending_result.accepted_items)
    commencement_precomposition_adjudications: list[CompileAdjudication] = []
    commencement_precomposition_result = _ee_precompose_pending_source_act_commencements(
        tuple(to_apply),
        as_of=as_of,
        archive=_archive,
        adjudications_out=commencement_precomposition_adjudications,
        successful_xml_cache=successful_amendment_xml_cache,
    )
    to_apply = list(commencement_precomposition_result.accepted_items)
    to_skip = [
        ref for ref in pair_plan.base_refs if ref.aktViide not in {x.aktViide for x in to_apply}
    ]
    result.amendments_skipped = [r.aktViide for r in to_skip]
    _log(f"Apply: {len(to_apply)} | Skip: {len(to_skip)}")

    # ── Step 4: Fetch + parse ops ─────────────────────────────────────────────
    all_ops: list[LegalOperation] = []
    global_seq = 1
    amendment_xml_by_ref: dict[str, bytes] = {}
    slice_filter_adjudications: list[CompileAdjudication] = []
    source_lane_failure_adjudications: list[CompileAdjudication] = []

    for ref in sorted(to_apply, key=_ee_ref_sort_key):
        _log(f"  {ref.aktViide}  effective={ref.joustumine}...")
        try:
            amend_xml = _ee_fetch_rt_xml_cached(ref.aktViide, _archive, successful_amendment_xml_cache)
        # lawvm-failloud (AGENTS.md §1.10): only an expected source-unavailable
        # fetch failure (_EE_AMENDMENT_FETCH_EXPECTED_ERRORS) marks the amendment
        # failed and records a blocking source-lane adjudication. Other
        # exceptions are unexpected bugs and must propagate.
        except _EE_AMENDMENT_FETCH_EXPECTED_ERRORS as e:
            _log(f"    fetch failed: {e}")
            result.amendments_failed.append(ref.aktViide)
            typed_source_lane = _ee_rt_xml_source_lane_detail(
                rule_id=_EE_AMENDMENT_SOURCE_FETCH_FAILED_RULE,
                phase="acquisition",
                reason="amendment_source_fetch_failed",
                akt_viide=ref.aktViide,
                attempt_status="fetch_failed",
                selected_lane="no_source_lane_selected_fetch_failed",
                selected=False,
            )
            source_lane_failure_adjudications.append(
                _ee_orchestration_adjudication(
                    kind=_EE_AMENDMENT_SOURCE_FETCH_FAILED_RULE,
                    message="Estonia replay skipped amendment because source XML fetch failed.",
                    source_statute=f"ee/{ref.aktViide}",
                    detail={
                        "ref_amendment": ref.aktViide,
                        "reason": "amendment_source_fetch_failed",
                        "exception_type": type(e).__name__,
                        "exception": str(e),
                        "source_lane_selection": _nest_ee_rt_xml_source_lane_selection(
                            typed_source_lane
                        ),
                    },
                    phase="acquisition",
                    family="source_lane_failure",
                    blocking=True,
                )
            )
            continue
        amendment_xml_by_ref[ref.aktViide] = amend_xml

        try:
            same_act_refs = tuple(
                candidate
                for candidate in (*pair_plan.base_refs, *pair_plan.amendments_to_apply)
                if candidate.aktViide == ref.aktViide and candidate.joustumine
            )
            ops = parse_ee_amendment_ops(
                amend_xml,
                f"ee/{ref.aktViide}",
                target_title=base.title,
                target_statute=base,
                target_source_xml=base_xml,
                ref_effective=ref.joustumine,
                has_earlier_same_act_slice=any(
                    candidate.joustumine < ref.joustumine
                    for candidate in same_act_refs
                ),
                adjudications_out=slice_filter_adjudications,
            )
        # lawvm-failloud (AGENTS.md §1.10): NOT a silent swallow. parse_ee_amendment_ops
        # signals every unsupported/unparseable amendment shape by raising (ET.ParseError
        # for malformed XML, ValueError for an unsupported XML shape, etc.); each is the
        # genuinely-expected source-lane failure for this acquisition path. The broad
        # catch is intentional and §1.10-compliant because it emits a distinct, BLOCKING
        # ee_amendment_parse_failed adjudication that embeds exception_type + message
        # (self-evidencing) and marks the amendment failed — it never degrades to a
        # guessed/empty result. Contract pinned by
        # test_replay_ee_to_pit_adjudicates_amendment_parse_failure.
        # lawvm-failloud: named amendment-parse adjudication records a blocking source failure.
        except Exception as e:
            _log(f"    parse failed: {e}")
            result.amendments_failed.append(ref.aktViide)
            typed_source_lane = _ee_rt_xml_source_lane_detail(
                rule_id=_EE_AMENDMENT_PARSE_FAILED_RULE,
                phase="parse",
                reason="amendment_parse_failed",
                akt_viide=ref.aktViide,
                attempt_status="selected_parse_failed",
                selected_lane="riigi_teataja_xml",
                selected=True,
            )
            source_lane_failure_adjudications.append(
                _ee_orchestration_adjudication(
                    kind=_EE_AMENDMENT_PARSE_FAILED_RULE,
                    message="Estonia replay skipped amendment because operation parsing failed.",
                    source_statute=f"ee/{ref.aktViide}",
                    detail={
                        "ref_amendment": ref.aktViide,
                        "reason": "amendment_parse_failed",
                        "exception_type": type(e).__name__,
                        "exception": str(e),
                        "source_lane_selection": _nest_ee_rt_xml_source_lane_selection(
                            typed_source_lane
                        ),
                    },
                    phase="parse",
                    family="source_lane_failure",
                    blocking=True,
                )
            )
            continue
        ops = list(_ee_filter_ops_for_ref_slice(
            ops,
            ref=ref,
            base_refs=pair_plan.base_refs,
            all_refs=pair_plan.amendments_to_apply,
            as_of=as_of,
            adjudications_out=slice_filter_adjudications,
        ).accepted_items)

        # Stamp each op with provenance dates; renumber to global sequence
        ops = [
            replace(
                op,
                source=OperationSource(
                    statute_id=f"ee/{ref.aktViide}",
                    title=op.source.title if op.source else "",
                    enacted=ref.passed,
                    effective=(op.source.effective if op.source and op.source.effective else ref.joustumine),
                    raw_text=op.source.raw_text if op.source else "",
                ),
                sequence=global_seq + i,
                op_id=f"{op.op_id}-{global_seq + i}",
            )
            for i, op in enumerate(ops)
        ]
        global_seq += len(ops)
        all_ops.extend(ops)
        result.amendments_applied.append(ref.aktViide)
        _log(f"    {len(ops)} ops (total so far: {len(all_ops)})")

    precomposition_adjudications: tuple[CompileAdjudication, ...] = ()
    all_ops, precomposition_adjudications = _ee_precompose_pending_amendment_text_patches(
        all_ops,
        refs=tuple(to_apply),
        amendment_xml_by_ref=amendment_xml_by_ref,
    )
    if precomposition_adjudications:
        _log(f"Pending amendment precompositions: {len(precomposition_adjudications)}")

    # FINAL back-fill: attribute any GENERIC structural op (replace/insert/
    # repeal/text_replace minted directly from the amending act's content) that
    # every upstream parse/grafter/target-resolution pass left without a
    # witness_rule_id. ADDITIVE METADATA ONLY — never overwrites an existing id
    # and never changes op identity/payload/action/order, so materialization,
    # divergences, and consistency are byte-identical apart from the field.
    all_ops = _attribute_generic_structural_ops(all_ops)

    result.n_ops = len(all_ops)
    result.compiled_ops = tuple(all_ops)
    _log(f"Total ops: {len(all_ops)}")
    temporal_source_ops: list[LegalOperation] = list(all_ops)
    if pair_plan.base_is_consolidated and not to_apply:
        temporal_refs = _unique_ee_refs(
            [
                ref
                for ref in (*pair_plan.base_refs, *pair_plan.oracle_refs)
                if ref.joustumine and ref.joustumine <= as_of
            ]
        )
        applied_keys = {(ref.aktViide, ref.joustumine) for ref in to_apply}
        for ref in temporal_refs:
            if (ref.aktViide, ref.joustumine) in applied_keys:
                continue
            try:
                amend_xml = _ee_fetch_rt_xml_cached(ref.aktViide, _archive, successful_amendment_xml_cache)
                temporal_ops = parse_ee_amendment_ops(
                    amend_xml,
                    f"ee/{ref.aktViide}",
                    target_title=base.title,
                    target_statute=base,
                    target_source_xml=base_xml,
                    ref_effective=ref.joustumine,
                    has_earlier_same_act_slice=any(
                        candidate.aktViide == ref.aktViide
                        and candidate.joustumine
                        and candidate.joustumine < ref.joustumine
                        for candidate in temporal_refs
                    ),
                    adjudications_out=slice_filter_adjudications,
                )
            # lawvm-failloud (AGENTS.md §1.10): NOT a silent swallow. The temporal
            # source scan fetches then parses; its genuinely-expected failures are an
            # unavailable amendment source (fetch RuntimeError / readonly-archive
            # sqlite3.OperationalError) or any unsupported/unparseable amendment shape
            # that parse_ee_amendment_ops raises (ET.ParseError, ValueError, …). The
            # broad catch is intentional and §1.10-compliant because it emits a
            # distinct, BLOCKING ee_temporal_source_scan_failed adjudication embedding
            # exception_type + message; it never degrades to a guess. Contract pinned by
            # test_replay_ee_to_pit_adjudicates_temporal_source_scan_failure.
            # lawvm-failloud: named temporal-source adjudication records a blocking source failure.
            except Exception as e:
                if archive_only and isinstance(e, EEArchivePairError):
                    raise
                _log(f"    temporal scan failed for {ref.aktViide}: {e}")
                typed_source_lane = _ee_rt_xml_source_lane_detail(
                    rule_id=_EE_TEMPORAL_SOURCE_SCAN_FAILED_RULE,
                    phase="temporal",
                    reason="temporal_source_scan_failed",
                    akt_viide=ref.aktViide,
                    attempt_status="selected_scan_failed",
                    selected_lane="riigi_teataja_xml",
                    selected=True,
                )
                source_lane_failure_adjudications.append(
                    _ee_orchestration_adjudication(
                        kind=_EE_TEMPORAL_SOURCE_SCAN_FAILED_RULE,
                        message="Estonia replay skipped temporal source scan because source fetch or parsing failed.",
                        source_statute=f"ee/{ref.aktViide}",
                        detail={
                            "ref_amendment": ref.aktViide,
                            "reason": "temporal_source_scan_failed",
                            "exception_type": type(e).__name__,
                            "exception": str(e),
                            "source_lane_selection": _nest_ee_rt_xml_source_lane_selection(
                                typed_source_lane
                            ),
                        },
                        phase="temporal",
                        family="source_lane_failure",
                        blocking=True,
                    )
                )
                continue
            temporal_source_ops.extend(
                replace(
                    op,
                    source=OperationSource(
                        statute_id=f"ee/{ref.aktViide}",
                        title=op.source.title if op.source else "",
                        enacted=ref.passed,
                        effective=(op.source.effective if op.source and op.source.effective else ref.joustumine),
                        raw_text=op.source.raw_text if op.source else "",
                    ),
                )
                for op in temporal_ops
            )
    derived_temporal_events = _derive_ee_temporal_expiry_events(
        temporal_source_ops,
        target_statute=base.statute_id,
    )
    result.temporal_events = (*temporal_events, *derived_temporal_events)
    if derived_temporal_events:
        _log(f"Derived temporal expiry events: {len(derived_temporal_events)}")

    # ── Step 5: Apply ops ─────────────────────────────────────────────────────
    lo_ops_out: list[LegalOperation] = []
    write_receipts_out: list[WriteReceipt] = []
    # Pre-populate the production result's adjudication ledger with the
    # upstream-phase adjudications (oracle parse / cancellation filter /
    # commencement precomposition / slice filter / source-lane failure /
    # precomposition) BEFORE routing it through ``apply_ee_ops_conserved``.
    # Bare apply appends per-op skip + cross-act evidence in place via
    # ``_append_ee_replay_adjudication`` (``.append`` on the passed list —
    # never a re-bind); routing ``result.adjudications`` directly means a
    # mid-apply raise preserves BOTH the upstream-phase adjudications AND
    # bare-apply's partial witnesses on the caller's accumulator — the
    # §1.0 "evidence is not silently destroyed" contract. Mirrors the NO
    # production caller at ``norway/replay.py:487``
    # (``adjudications_out=result.adjudications``); closes the silent-failure
    # review HIGH #1 partial-loss hole (iter2 W2 closed the conserved-WRAPPER
    # propagate-on-raise; this threads the production caller's accumulator
    # through that wrapper so the wrapper's propagation contract is reached).
    result.adjudications = [
        *oracle_parse_adjudications,
        *cancellation_filter_adjudications,
        *commencement_precomposition_adjudications,
        *slice_filter_adjudications,
        *source_lane_failure_adjudications,
        *precomposition_adjudications,
    ]
    try:
        # Route production through the conserved wrapper (AGENTS.md §1.8 +
        # §2.9 guard-liveness). The bare ``apply_ee_ops`` returned only the
        # IRStatute and shuttled skip-evidence through ``adjudications_out``
        # side-effect; the conserved wrapper returns a typed ``EEApplyResult``
        # whose ``filter_result`` partitions ops into accepted /
        # RejectedItem witnesses (the §1.8 "no unsupported lane disappears"
        # contract). Without routing production here, the conserved wrapper
        # would be exercised only by tests — a §2.9 worst-class silent
        # failure (a guard that exists but is unreachable from production).
        apply_result = apply_ee_ops_conserved(
            base,
            all_ops,
            lo_ops_out=lo_ops_out,
            adjudications_out=result.adjudications,
            seam_observations_out=result.seam_observations,
            write_receipts_out=write_receipts_out,
        )
        result.replayed = apply_result.statute
        result.apply_filter_result = apply_result.filter_result
        result.write_receipts = tuple(write_receipts_out)
    # lawvm-failloud (AGENTS.md §1.10): NOT a silent swallow. An apply-stage
    # failure is recorded as a distinct, self-evidencing "Failed to apply ops:
    # {e}" banner (exception embedded) that classify_ee_replayability maps to
    # REPLAY_ERROR_OTHER; the broad catch is intentional because the failure is
    # surfaced and classified, never absorbed into a partial/guessed tree.
    # ``result.adjudications`` already carries the upstream-phase adjudications
    # AND bare-apply's partial witnesses (appended in place before the raise);
    # the conserved wrapper routes ``adjudications_out`` directly through bare
    # apply so partials persist (iter2 W2 propagation-on-raise fix). The typed
    # ``ee_replay_apply_raise`` orchestration adjudication appended below
    # embeds the exception truncated to a ~400 char ``clause_text`` snippet per
    # §1.10 so a downstream consumer can diagnose the apply raise without
    # re-running extraction (silent-failure review HIGH #1). The adjudication
    # is non-blocking — it is a WITNESS, not the gate. The blocking gate lives
    # on ``result.error`` (the EE/NO convention for apply-fold failure: it
    # short-circuits ``replay_ee_to_pit`` and ``classify_ee_replayability``
    # maps it to ``REPLAY_ERROR_OTHER``). Mirrors the EE conserved-wrapper's
    # ``RejectedItem.blocking=False`` witness pattern.
    # lawvm-failloud: named apply-raise adjudication preserves receipts and blocks replay.
    except Exception as e:
        # Preserve any receipt witnesses emitted before a mid-fold failure;
        # the apply adjudication ledger follows the same monotone rule.
        result.write_receipts = tuple(write_receipts_out)
        result.adjudications.append(
            _ee_orchestration_adjudication(
                kind="ee_replay_apply_raise",
                message=f"Estonia replay apply raised {type(e).__name__}: {e}",
                source_statute=base.statute_id,
                detail={
                    "reason": (
                        "apply_ee_ops_conserved raised mid-fold; partial "
                        "witnesses preserved on result.adjudications"
                    ),
                    "exception_type": type(e).__name__,
                    "exception": str(e),
                    # iter4 W1 M2 (silent-failure review M2): ``clause_text``
                    # currently carries the apply-raise exception string
                    # (``str(e)[:400]``), NOT the §1.10 source-text snippet.
                    # The per-op source_clause_extract extraction is deferred per
                    # task #50 — at the apply_raise catch site bare-apply has
                    # raised mid-fold without exposing the failing op's source
                    # span, so the only immediately-available diagnostic snippet
                    # IS the exception string. Once task #50 lands the per-op
                    # source_anchor sink through bare-apply's raise path, this
                    # will carry source text per §1.10 embed-snippet contract
                    # (mirrors the NO precedent at norway/replay.py no_replay_apply_raise).
                    "clause_text": str(e)[:400],
                },
                phase="replay",
                family="orchestration_failure",
                blocking=False,
            )
        )
        result.error = f"Failed to apply ops: {e}"
        return result

    result.applied_snapshot_ops = tuple(lo_ops_out)
    snapshot_coalescence = coalesce_ee_timeline_snapshot_emissions(
        tuple(
            EETimelineSnapshotEmission(operation=operation)
            for operation in lo_ops_out
        )
    )
    result.timeline_snapshot_coalescence_accounts = (
        snapshot_coalescence.accounts
    )
    result.timeline_snapshot_coalescence_findings = (
        ee_timeline_snapshot_coalescence_findings(
            snapshot_coalescence.accounts
        )
    )
    _log(f"Timeline snapshots emitted: {len(lo_ops_out)}")

    # ── Step 5b: Timeline-primary — compile timelines + materialize PIT ────
    # The replay tree (result.replayed) is internal machinery for address
    # resolution during compilation.  The output is timeline-derived.
    if result.replayed is not None:
        replay_base = result.replayed  # capture pre-PIT tree for base-template
        result.temporal_events = _resolve_ee_temporal_event_scopes(
            result.temporal_events,
            replay_base,
        )
        compiled_timelines, materialization = compile_and_materialize_ee_checked_history(
            replay_base,
            list(snapshot_coalescence.operations),
            as_of=as_of,
            temporal_events=result.temporal_events,
            checked_transition_history_input=checked_transition_history_input,
        )
        timelines = dict(compiled_timelines.timelines)
        try:
            pit = require_materialized_statute(
                materialization,
                consumer="estonia.replay_ee_to_pit",
                as_of=as_of,
                statute_id=replay_base.statute_id,
            )
        except MaterializationUnavailableError as exc:
            result.materialization_account = exc.account
            result.replayed = None
            result.error = f"Failed to materialize PIT: {exc}"
            return result
        result.materialization_account = materialization.account
        result.replayed = IRStatute(
            statute_id=replay_base.statute_id,
            title=replay_base.title,
            body=pit.body,
            supplements=replay_base.supplements,
            metadata=replay_base.metadata,
        )
        result.timelines = timelines
        _log("Timeline-primary PIT materialized")

        # §2.9 guard-liveness: EE is the first non-UK/non-FI consumer of the
        # core commencement-effect totality audit (LS-23 / D7). Default-OFF
        # observation-only probe — runs only when
        # ``LAWVM_EE_COMMENCEMENT_EFFECT_TOTALITY_PROBE=1``; reports any executed
        # op (the ``lo_ops_out`` snapshot stream that reached compile_timelines)
        # that is neither commenced by a typed temporal event nor classified
        # pending/unresolved, appending a non-blocking adjudication. With the
        # flag unset the call is skipped so production replay stays byte-identical.
        if _ee_commencement_totality_probe_enabled():
            _ee_probe_commencement_effect_totality(
                ops=lo_ops_out,
                temporal_events=result.temporal_events,
                adjudications_out=result.adjudications,
                source_statute=base.statute_id,
            )

    # ── Step 6: Consistency check ─────────────────────────────────────────────
    if archive_only and result.amendments_failed:
        failed = ", ".join(result.amendments_failed)
        raise EEArchivePairError(f"ee_archive_pair_failed_amendments: {failed}")
    if archive_only and result.replayed is None:
        raise EEArchivePairError("ee_archive_pair_no_replayed_body: comparison unavailable")
    if result.oracle is not None and result.replayed is not None:
        _log("Running verify_consistency...")
        try:
            replay_tl = _collapse_subdivision_in_timelines(
                ingest_consolidated(result.replayed, as_of="0000-00-00")
            )
            oracle_tl = _collapse_subdivision_in_timelines(
                ingest_consolidated(result.oracle, as_of="0000-00-00")
            )
            divs = verify_consistency(
                replay_tl,
                oracle_tl,
                as_of="0000-00-00",
                irnode_to_text=irnode_to_ee_comparison_text,
                text_normalizer=normalize_ee_comparison_text,
                missing_equals_empty=True,
            )
            result.divergences  = divs
            result.n_mismatch   = sum(1 for d in divs if d.divergence_type == "MISMATCH")
            result.n_ops_missing = sum(1 for d in divs if d.divergence_type == "OPS_MISSING")
            result.n_con_missing = sum(1 for d in divs if d.divergence_type == "CONSOLIDATED_MISSING")
        # lawvm-failloud (AGENTS.md §1.10): the consistency check IS the
        # verification step; a crash here would leave result.divergences unset,
        # making a replay that was never actually compared look divergence-free.
        # That must NOT be a verbose-only WARN — record a distinct,
        # self-evidencing ee_consistency_check_failed adjudication embedding the
        # oracle id and exception so an uncompared result is always accounted
        # for downstream.
        # lawvm-failloud: named consistency adjudication prevents an uncompared result.
        except Exception as e:
            if archive_only:
                raise EEArchivePairError(f"ee_consistency_check_failed: comparison edition {oracle_id}: {e}") from e
            _log(f"WARN: consistency check failed: {e}")
            result.adjudications = [
                *result.adjudications,
                _ee_orchestration_adjudication(
                    kind=_EE_CONSISTENCY_CHECK_FAILED_RULE,
                    message=(
                        "Estonia replay/oracle consistency check crashed; the "
                        "result is left uncompared (no divergences computed) and "
                        "must not be read as agreement."
                    ),
                    source_statute=result.oracle.statute_id,
                    detail={
                        "oracle_id": result.oracle_id or "",
                        "reason": "consistency_check_crashed",
                        "exception_type": type(e).__name__,
                        "exception": str(e),
                    },
                    phase="compare",
                    family="source_lane_failure",
                    blocking=True,
                ),
            ]

    return result
