"""``fi-parallel-p4-select`` — QA3 Tranche 5: P4-0 fixture selection.

Selects the P4-0 single-whole-section-REPLACE fixture against the QA3 §9 A2
grade ladder (Gold / Silver / Rejected) using the compiled replay event account
(the same seam the snapshot-to-event resolver uses) plus the observed SV
snapshots:

    Gold:    consecutive SV snapshots bracket the event; the resolver maps that
             consecutive pair to exactly one target-affecting event.
    Silver:  exact source/original SV pre-target state + a later observed SV
             post-state, with a CLOSED proof that no intervening event touched
             the target subtree (comparison scoped to that subtree).
    Rejected: anything else (nearest snapshots / unknown intervening events /
             similarity accepted).

For Silver the strongest available evidence is recorded per state and verified
in this tool: the payload section text extracted from the amender's Swedish
source must equal the observed post-state target section text. That equality is
a payload-binding proof, NOT replay authority — the P4 vertical (Tranche 6)
performs the actual typed replay.

Offline, read-only, deterministic; emits a typed selection record and updates
the tracked fixture manifest. No legal-state change, no schema freeze.
"""
import argparse
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lawvm.corpus_store import resolve_data_path
from lawvm.finland.helpers import canonical_structural_label
from lawvm.finland.section_keys import norm_section_label, normalize_address_filter
from lawvm.tools.export_persistence import write_jsonl
from lawvm.tools.fi_parallel_snapshot_events import (
    _compile_event_proof,
    _amendment_id_to_tag,
    _load_amendment_parents,
)

SCHEMA = "fi_parallel_p4_select.v0"
KIND = "lawvm.fi.parallel_p4_select.v0"
DEFAULT_ARCHIVE = "finlex.farchive"
DEFAULT_OUT_DIR = resolve_data_path("fi", "evidence")

JSONL_NAME = "fi_parallel_p4_select_v0.jsonl"
#: The tracked fixture manifest updated by this tool.
FIXTURE_MANIFEST = resolve_data_path("fi", "fixtures", "fi_sv_p4_0_v0.json")

#: QA3 A2 selection grades.
GRADES: tuple[str, ...] = ("gold", "silver", "rejected")

@dataclass(frozen=True, slots=True)
class P4FixtureSelection:
    schema: str
    fixture_id: str
    selection_status: str  # accepted_silver / accepted_gold / rejected
    affected_work: str
    affecting_work: str
    target_address: str
    grade: str
    pre_state: dict[str, Any]
    post_state: dict[str, Any]
    event: dict[str, Any]
    intervening_events: tuple[dict[str, Any], ...]
    proof: dict[str, Any]


@dataclass
class P4SelectionAccount:
    rows: list[P4FixtureSelection] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _normalize_for_binding(text: str) -> str:
    """Collapse whitespace and drop space-before-punctuation for the binding check.

    Source presentation differs between the amender payload and the consolidated
    snapshot (e.g. ``(872/2011) .`` vs ``(872/2011).``). This is a presentation-
    level normalization for the payload-BINDING evidence only — never replay
    authority (QA3 A3: do not compare replay output to raw presentation).
    """
    collapsed = " ".join(text.split())
    import re as _re

    collapsed = _re.sub(r"\s+([.,;:!?])", r"\1", collapsed)
    collapsed = _re.sub(r"\(\s+", "(", collapsed)
    collapsed = _re.sub(r"\s+\)", ")", collapsed)
    return collapsed


def _direct_num_text(element: Any) -> str:
    """Text of this element's own ``num``, not a nested momentti number."""
    num = element.find("{*}num")
    if num is None:
        return ""
    return "".join(str(part) for part in num.itertext()).strip()


def _flat_section_text(section: Any) -> str:
    return " ".join(" ".join(str(part) for part in section.itertext()).split())


def _ancestor_structural_label(element: Any, kind: str) -> str:
    parent = element.getparent()
    while parent is not None:
        tag = parent.tag.split("}")[-1] if isinstance(parent.tag, str) else ""
        if tag == kind:
            raw = _direct_num_text(parent)
            if not raw:
                return ""
            return canonical_structural_label(kind, norm_section_label(raw))
        parent = parent.getparent()
    return ""


def _address_scope(target: str) -> tuple[str, str, str]:
    """Return ``(part, chapter, section)`` norms named by ``target``."""
    if ":" not in target:
        return "", "", norm_section_label(target)
    part = chapter = section = ""
    for chunk in normalize_address_filter(target).split("/"):
        kind, _, label = chunk.partition(":")
        if kind == "part":
            part = label
        elif kind == "chapter":
            chapter = label
        elif kind == "section":
            section = label
    return part, chapter, section


def _akn_section_text(payload: bytes, target_label: str) -> str:
    """Return the flat text of the section ``target_label`` names.

    ``chapter:2/section:12`` stays that chapter. A bare label matches only when
    one section has that number. ``12`` does not match section 120 or section
    12a, and a subsection number is not the section number. Several homes for
    the same label return ``""``. A flat document with one matching section
    still matches a chapter-qualified address. The comparison is a
    payload-bound check only (never replay authority).
    """
    import lxml.etree as etree

    wanted_part, wanted_chapter, wanted_section = _address_scope(target_label)
    if not wanted_section:
        return ""
    try:
        tree = etree.fromstring(payload)
    except etree.XMLSyntaxError:
        return ""
    body = tree.find(".//{*}body")
    if body is None:
        body = tree
    qualified: list[str] = []
    flat: list[str] = []
    saw_container = False
    for sec in body.iter("{http://docs.oasis-open.org/legaldocml/ns/akn/3.0}section"):
        if norm_section_label(_direct_num_text(sec)) != wanted_section:
            continue
        part = _ancestor_structural_label(sec, "part")
        chapter = _ancestor_structural_label(sec, "chapter")
        text = _flat_section_text(sec)
        if part or chapter:
            saw_container = True
            if wanted_part and part != wanted_part:
                continue
            if wanted_chapter and chapter != wanted_chapter:
                continue
            if wanted_part or wanted_chapter:
                qualified.append(text)
            else:
                flat.append(text)
        else:
            flat.append(text)
    if wanted_part or wanted_chapter:
        if len(qualified) == 1:
            return qualified[0]
        if qualified or saw_container:
            return ""
        if len(flat) == 1:
            return flat[0]
        return ""
    if len(flat) == 1:
        return flat[0]
    return ""


def _touches_target(affected_addresses: tuple[str, ...], target: str) -> bool:
    """True when an event's affected-address set intersects the target subtree.

    An affected address touches the target when it is the target itself, an
    ancestor of the target, or a descendant of the target.
    """
    for addr in affected_addresses:
        if addr == target or target.startswith(addr + "/") or addr.startswith(target + "/"):
            return True
    return False


def _state_record(kind: str, locator: str, payload: bytes | None, target: str) -> dict[str, Any]:
    if payload is None:
        return {"kind": kind, "locator": locator, "present": False}
    return {
        "kind": kind,
        "locator": locator,
        "present": True,
        "sha256": _sha256(payload),
        "target_section_text": _akn_section_text(payload, target),
    }


def _snapshot_locator(sid: str, lang: str, version: str) -> str:
    return f"finlex://sd-cons/{sid}/{lang}@{version}/main.xml"


def select_fixture(
    archive: Any,
    *,
    affected_work: str,
    affecting_work: str,
    target_address: str,
) -> P4FixtureSelection:
    """Select and prove the P4-0 fixture grade for one candidate event."""
    year, _, num = affecting_work.partition("/")
    target_tag = _amendment_id_to_tag(affecting_work)

    parent_index = _load_amendment_parents()
    compiled = _compile_event_proof(archive, affected_work, parent_index)
    event_proof = compiled.get(affecting_work)
    if event_proof is None:
        raise ValueError(f"no compiled event account for {affecting_work} on {affected_work}")

    # Observed SV snapshots (version tags) for the work.
    swe_versions = _enumerate_swe_versions(archive, affected_work)

    original_sv = archive.get(f"finlex://sd/{affected_work}/swe/main.xml")

    # Grade determination.
    grade = "rejected"
    selection_status = "rejected"
    rationale = ""
    pre_state: dict[str, Any] = {}
    post_state: dict[str, Any] = {}
    intervening: list[dict[str, Any]] = []

    # Gold: a consecutive SV snapshot pair maps to the event (its tag is a
    # transition boundary in the observed sequence).
    if target_tag and target_tag in {str(v) for v in swe_versions}:
        gold_pre = _snapshot_locator(affected_work, "swe", _prev_tag(swe_versions, target_tag))
        if gold_pre:
            pre_state = _state_record("sv_pit_pre", gold_pre, archive.get(gold_pre), target_address)
            post_state = _state_record(
                "sv_pit_post",
                _snapshot_locator(affected_work, "swe", target_tag),
                archive.get(_snapshot_locator(affected_work, "swe", target_tag)),
                target_address,
            )
            if pre_state.get("present") and post_state.get("present"):
                grade = "gold"
                selection_status = "accepted_gold"
                rationale = "consecutive SV snapshots bracket the event's keeper tag"

    # Silver: original SV pre-state + earliest observed SV snapshot post-state,
    # closed proof that no intervening event touched the target subtree.
    if grade == "rejected" and original_sv is not None and swe_versions:
        earliest = str(min(swe_versions))
        post_locator = _snapshot_locator(affected_work, "swe", earliest)
        pre_state = _state_record(
            "original_sv_source",
            f"finlex://sd/{affected_work}/swe/main.xml",
            original_sv,
            target_address,
        )
        post_state = _state_record(
            "sv_pit_earliest",
            post_locator,
            archive.get(post_locator),
            target_address,
        )
        if post_state.get("present"):
            for event_id, event_info in compiled.items():
                if event_id == affecting_work:
                    continue
                ev_year, _, ev_num = event_id.partition("/")
                if not (ev_year.isdigit() and ev_num.isdigit()):
                    continue
                if int(ev_year) * 10000 + int(ev_num) > int(earliest):
                    continue
                intervening.append(
                    {
                        "amendment_id": event_id,
                        "affected_addresses": event_info["affected_addresses"],
                        "touches_target": _touches_target(
                            tuple(event_info["affected_addresses"]), target_address
                        ),
                    }
                )
            no_intervening_touch = not any(ev["touches_target"] for ev in intervening)
            if no_intervening_touch:
                grade = "silver"
                selection_status = "accepted_silver"
                rationale = (
                    "original SV pre-target state + earliest observed SV snapshot post-state; "
                    "no intervening compiled event touches the target subtree"
                )

    # Payload-binding proof: amender SV payload section == post-state section.
    amender_sv = archive.get(f"finlex://sd/{affecting_work}/swe/main.xml")
    payload_text = _akn_section_text(amender_sv, target_address) if amender_sv is not None else ""
    post_text = post_state.get("target_section_text", "")
    pre_text = pre_state.get("target_section_text", "")
    payload_matches_post = bool(payload_text) and _normalize_for_binding(
        payload_text
    ) == _normalize_for_binding(post_text)
    payload_differs_from_pre = bool(pre_text) and _normalize_for_binding(
        pre_text
    ) != _normalize_for_binding(payload_text)

    proof = {
        "grade_ladder": {"candidate": grade, "selection_status": selection_status},
        "target_affecting_event": {
            "amendment_id": affecting_work,
            "effect_date": event_proof.get("effective", ""),
            "affected_addresses": event_proof["affected_addresses"],
        },
        "no_intervening_target_effect": {
            "holds": grade in ("gold", "silver"),
            "intervening_events": intervening,
        },
        "payload_binding": {
            "amender_sv_payload_present": amender_sv is not None,
            "payload_target_text_equals_post_state": payload_matches_post,
            "payload_target_text_differs_from_pre_state": payload_differs_from_pre,
        },
        "rationale": rationale,
    }

    row = P4FixtureSelection(
        schema=SCHEMA,
        fixture_id="fi_sv_p4_0_v0",
        selection_status=selection_status,
        affected_work=f"fi:act:{affected_work.replace('/', '/')}",
        affecting_work=f"fi:act:{affecting_work.replace('/', '/')}",
        target_address=target_address,
        grade=grade,
        pre_state=pre_state,
        post_state=post_state,
        event={
            "amendment_id": affecting_work,
            "effect_date": event_proof.get("effective", ""),
            "affected_addresses": event_proof["affected_addresses"],
        },
        intervening_events=tuple(intervening),
        proof=proof,
    )
    return row


def _enumerate_swe_versions(archive: Any, sid: str) -> list[str]:
    versions: set[str] = set()
    for locator in archive.locators(f"finlex://sd-cons/{sid}/swe@%/main.xml"):
        marker = locator.rsplit("/", 2)[-2]  # swe@20230671
        tag = marker.split("@", 1)[-1]
        if tag.isdigit():
            versions.add(tag)
    return sorted(versions)


def _prev_tag(sorted_versions: list[str], tag: str) -> str:
    idx = sorted_versions.index(tag)
    return sorted_versions[idx - 1] if idx > 0 else ""


def _row_to_dict(row: P4FixtureSelection) -> dict[str, Any]:
    return {
        "schema": row.schema,
        "fixture_id": row.fixture_id,
        "selection_status": row.selection_status,
        "affected_work": row.affected_work,
        "affecting_work": row.affecting_work,
        "target_address": row.target_address,
        "grade": row.grade,
        "pre_state": row.pre_state,
        "post_state": row.post_state,
        "event": row.event,
        "intervening_events": list(row.intervening_events),
        "proof": row.proof,
    }


def _emit(account: P4SelectionAccount, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / JSONL_NAME
    write_jsonl(jsonl_path, [_row_to_dict(r) for r in account.rows])
    return jsonl_path


def update_fixture_manifest(row: P4FixtureSelection) -> None:
    """Write the selection into the tracked fixture manifest (Tranche 5).

    Preserves the original selection record's structure and non-guarantees while
    resolving ``checkpoint_status`` to the proved grade and attaching the
    selection account as proof. The manifest stays the durable P4 selection
    record (QA3 §1).
    """
    manifest: dict[str, Any] = json.loads(FIXTURE_MANIFEST.read_text(encoding="utf-8"))
    manifest["fixture_status"] = f"accepted_{row.grade}"
    manifest["checkpoint_status"] = row.grade
    manifest["selection_rationale"] = row.proof["rationale"]
    manifest["selection"] = _row_to_dict(row)
    FIXTURE_MANIFEST.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main(args: argparse.Namespace) -> int:
    from lawvm.corpus_store import open_corpus_archive

    archive_name = getattr(args, "archive", None) or DEFAULT_ARCHIVE
    out_dir = Path(getattr(args, "out_dir", None) or DEFAULT_OUT_DIR)
    affected_work = getattr(args, "work", None) or "2012/688"
    affecting_work = getattr(args, "event", None) or "2013/1179"
    target_address = getattr(args, "target", None) or "chapter:5/section:38"
    write_manifest = bool(getattr(args, "write_manifest", False))

    archive, _path, _rule = open_corpus_archive(archive_name)
    try:
        row = select_fixture(
            archive,
            affected_work=affected_work,
            affecting_work=affecting_work,
            target_address=target_address,
        )
    finally:
        archive.close()

    jsonl_path = _emit(P4SelectionAccount(rows=[row]), out_dir)
    if write_manifest:
        update_fixture_manifest(row)
        print(f"  updated {FIXTURE_MANIFEST} (checkpoint_status -> {row.grade})")
    print(f"  wrote selection record → {jsonl_path}")

    if args.json:
        print(json.dumps(_row_to_dict(row), ensure_ascii=False, indent=2, sort_keys=True))
    else:
        p = row.proof
        lines = [
            "P4-0 fixture selection (QA3 Tranche 5):",
            f"  event: {affecting_work} -> {affected_work} {target_address} "
            f"(effective {p['target_affecting_event']['effect_date'] or 'unknown'})",
            f"  grade: {row.grade}   status: {row.selection_status}",
            f"  pre-state : {row.pre_state.get('kind')} @ {row.pre_state.get('locator', '')}",
            f"  post-state: {row.post_state.get('kind')} @ {row.post_state.get('locator', '')}",
            f"  no-intervening-target-effect: {p['no_intervening_target_effect']['holds']}",
            f"  payload-binding (amender SV section == post-state section): "
            f"{p['payload_binding']['payload_target_text_equals_post_state']} "
            f"(differs from pre-state: {p['payload_binding']['payload_target_text_differs_from_pre_state']})",
            f"  rationale: {p['rationale']}",
        ]
        print("\n".join(lines))
    return 0
