"""``fi-parallel-fi-only`` — QA3 A6 (repaired) census: FI-only tags + FI-only amenders.

Repaired per the packet ruling (pro_on_fin_swe_packets_2026-08-08.md §1): the
prior version classified an FI-only tag as having a Swedish equivalent when some
Swedish snapshot had the SAME canonical state root. That was UNSOUND — the root
is built from ``structural_subtree_hash`` which hashes node kind, label, TEXT,
child order and tree shape, so a correct Finnish text never equals the
corresponding correct Swedish text. The old cross-language equality predicate
necessarily reported "no SV equivalent" for almost everything, and the
7,339 "legal boundaries" figure was not a valid measurement.

This census now records SEPARATE axes per FI-only tag, exactly as the ruling
prescribes (§1 Required replacement model), and makes NO cross-language
equivalence claim:

    A. Finnish same-expression temporal delta (same-language only)
         unchanged_tracked_state | changed_tracked_state | source_unavailable
       The predecessor is the immediately preceding FINNISH snapshot of the SAME
       work (never a Swedish snapshot, never the tag-union predecessor).
    B. Keeper-language pairing
         same_tag_sv_snapshot_present | same_tag_sv_snapshot_absent
       For an FI-only tag the same-tag SV snapshot is absent by definition; this
       is recorded as the pairing FACT, not as a semantic-equivalence claim.
    C. Event binding (candidate only — never proved)
         single_event_candidate | multiple_event_candidate |
         no_event_candidate | unresolved
       Under the PROVISIONAL numeric tag window (pre_tag < id <= post_tag),
       from the amendment-parents index.
    D. Swedish-expression expectation
         not_computed (the expected-expression policy is not yet legally seeded)
    E. Swedish realization/source status
         original_expression_present | archive_missing | not_computed
    F. Cross-expression relation
         not_computed (requires ParallelAddressBinding / canonical-effect
         correspondence, not root equality)

The corrected headline is therefore:

> "N FI-only tags carry a tracked Finnish state different from the prior tracked
> Finnish state, subject to a corrected same-language predecessor calculation.
> Whether an expected Swedish expression or corresponding keeper checkpoint is
> missing is not yet computed."

The 599-amender rows are likewise relabeled as "title-detected Finnish
amendment-act candidates without an archived Swedish original" — a triage
corpus, not the denominator of a global policy claim.
"""
import argparse
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lawvm.corpus_store import resolve_data_path
from lawvm.tools.export_persistence import write_jsonl
from lawvm.tools.fi_parallel_snapshot_events import (
    _semantic_state_root,
    _amendment_id_to_tag,
)
from lawvm.tools.fi_parallel_amendment_chain import _is_amendment_act
from lawvm.tools.fi_parallel_source_census import _bucket_sources

SCHEMA = "fi_parallel_fi_only.v1"
KIND = "lawvm.fi.parallel_fi_only.v1"
DEFAULT_ARCHIVE = "finlex.farchive"
DEFAULT_OUT_DIR = resolve_data_path("fi", "evidence")

JSONL_NAME = "fi_parallel_fi_only_v1.jsonl"
AMENDER_JSONL_NAME = "fi_parallel_fi_only_amenders_v1.jsonl"
SUMMARY_NAME = "fi_parallel_fi_only_summary_v1.json"

#: Amendment-parents index (source lane for the amendment chain).
AMENDMENT_PARENTS_CSV = resolve_data_path("finland", "amendment_parents.csv")

# Axis A (same-language temporal delta).
FI_DELTA_CHANGED = "changed_tracked_state"
FI_DELTA_UNCHANGED = "unchanged_tracked_state"
FI_DELTA_UNAVAILABLE = "source_unavailable"

# Axis B (keeper pairing — fact, not equivalence).
PAIRING_PRESENT = "same_tag_sv_snapshot_present"
PAIRING_ABSENT = "same_tag_sv_snapshot_absent"

# Axis C (event binding — candidate only).
EVENT_SINGLE = "single_event_candidate"
EVENT_MULTIPLE = "multiple_event_candidate"
EVENT_NONE = "no_event_candidate"
EVENT_UNRESOLVED = "unresolved"

# Axis E (SV realization/source status).
SV_ORIGINAL_PRESENT = "original_expression_present"
SV_ARCHIVE_MISSING = "archive_missing"

@dataclass(frozen=True, slots=True)
class FiOnlyTagRow:
    schema: str
    work_id: str
    version: str
    fi_delta: str  # axis A (same-language)
    fi_predecessor_version: str  # the preceding FINNISH snapshot ("" when none)
    keeper_pairing: str  # axis B (same-tag SV presence; fact)
    event_binding: str  # axis C (candidate)
    candidate_event_ids: tuple[str, ...]
    sv_expected: str  # axis D — not_computed
    sv_realization: str  # axis E — original present vs archive missing
    cross_expression_relation: str  # axis F — not_computed
    raw_source_sha256: str
    evidence_refs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FiOnlyAmenderRow:
    schema: str
    work_id: str
    year: str
    work_kind: str
    source_role: str  # title-detected amendment-act candidate
    archive_fi_source: bool
    archive_sv_source: bool
    frbr_language: str
    in_known_missing_sources: bool
    detection_scope: str


@dataclass
class FiOnlyAccount:
    tag_rows: list[FiOnlyTagRow] = field(default_factory=list)
    amender_rows: list[FiOnlyAmenderRow] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _pit_locator(sid: str, lang: str, version: str) -> str:
    return f"finlex://sd-cons/{sid}/{lang}@{version}/main.xml"


def _frbr_language(payload: bytes) -> str:
    import lxml.etree as etree

    try:
        tree = etree.fromstring(payload)
    except etree.XMLSyntaxError:
        return ""
    el = tree.find(".//{*}FRBRlanguage")
    return (el.get("language") or "") if el is not None else ""


def _load_amendment_parents() -> dict[str, tuple[str, ...]]:
    index: dict[str, list[str]] = {}
    if not AMENDMENT_PARENTS_CSV.exists():
        return {}
    for line in AMENDMENT_PARENTS_CSV.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("amendment_id"):
            continue
        amendment_id, _, parent_id = line.partition(",")
        amendment_id = amendment_id.strip()
        parent_id = parent_id.strip()
        if not (amendment_id and parent_id):
            continue
        index.setdefault(parent_id, []).append(amendment_id)
    return {sid: tuple(sorted(ids)) for sid, ids in index.items()}


def _event_candidates_in_window(
    amendment_ids: tuple[str, ...],
    post_tag: str,
    pre_tag: str,
) -> tuple[str, ...]:
    """PROVISIONAL numeric-window event candidates (pre_tag < id <= post_tag).

    This is the documented heuristic of the snapshot-to-event resolver — a
    candidate signal, never an observed event binding.
    """
    if not (pre_tag.isdigit() and post_tag.isdigit()):
        return ()
    lo, hi = int(pre_tag), int(post_tag)
    matched: list[str] = []
    for amendment_id in amendment_ids:
        year, _, num = amendment_id.partition("/")
        if not (year.isdigit() and num.isdigit()):
            continue
        if lo < int(year) * 10000 + int(num) <= hi:
            matched.append(amendment_id)
    return tuple(matched)


def _assess_tags(
    archive: Any,
    buckets: Any,
) -> list[FiOnlyTagRow]:
    parents = _load_amendment_parents()
    rows: list[FiOnlyTagRow] = []
    for sid in sorted(buckets.work_universe()):
        fin_versions = sorted(buckets.pits["fin"].get(sid, set()))
        swe_versions = set(buckets.pits["swe"].get(sid, set()))
        fi_only = sorted(set(fin_versions) - swe_versions)
        if not fi_only:
            continue

        # Axis A root computation: FINNISH snapshots ONLY (same-expression
        # comparison). No Swedish root is ever compared.
        fin_roots: dict[str, str] = {}
        for version in fin_versions:
            payload = archive.get(_pit_locator(sid, "fin", version))
            if payload is None:
                fin_roots[version] = ""
                continue
            root = _semantic_state_root(payload)
            fin_roots[version] = root[0] if root else ""

        amendment_ids = parents.get(sid, ())
        has_sv_original = sid in buckets.originals["swe"]

        for version in fi_only:
            payload = archive.get(_pit_locator(sid, "fin", version))
            raw_hash = _sha256(payload) if payload is not None else ""

            # Axis A: same-language predecessor (the preceding FINNISH snapshot).
            idx = fin_versions.index(version)
            fi_predecessor = fin_versions[idx - 1] if idx > 0 else ""
            current_root = fin_roots.get(version, "")
            if not current_root or payload is None:
                fi_delta = FI_DELTA_UNAVAILABLE
            elif fi_predecessor and fin_roots.get(fi_predecessor) == current_root:
                fi_delta = FI_DELTA_UNCHANGED
            else:
                fi_delta = FI_DELTA_CHANGED

            # Axis B: same-tag SV snapshot presence (fact).
            pairing = PAIRING_PRESENT if version in swe_versions else PAIRING_ABSENT

            # Axis C: event candidates in the PROVISIONAL numeric window.
            candidates = _event_candidates_in_window(
                amendment_ids, version, fi_predecessor or version
            )
            if not candidates:
                event_binding = EVENT_NONE
            elif len(candidates) == 1 and _amendment_id_to_tag(candidates[0]) == version:
                event_binding = EVENT_SINGLE
            elif len(candidates) == 1:
                event_binding = EVENT_SINGLE
            else:
                event_binding = EVENT_MULTIPLE

            rows.append(
                FiOnlyTagRow(
                    schema=SCHEMA,
                    work_id=sid,
                    version=version,
                    fi_delta=fi_delta,
                    fi_predecessor_version=fi_predecessor,
                    keeper_pairing=pairing,
                    event_binding=event_binding,
                    candidate_event_ids=candidates,
                    sv_expected="not_computed",
                    sv_realization=SV_ORIGINAL_PRESENT if has_sv_original else SV_ARCHIVE_MISSING,
                    cross_expression_relation="not_computed",
                    raw_source_sha256=raw_hash,
                    evidence_refs=(_pit_locator(sid, "fin", version),),
                )
            )
    return rows


def _assess_amenders(archive: Any, buckets: Any) -> list[FiOnlyAmenderRow]:
    from lawvm.finland.transparent_store import _KNOWN_MISSING_SOURCES

    rows: list[FiOnlyAmenderRow] = []
    for sid in sorted(buckets.work_universe()):
        if sid not in buckets.originals["fin"]:
            continue
        fin_payload = archive.get(f"finlex://sd/{sid}/fin/main.xml")
        if fin_payload is None:
            continue
        if not _is_amendment_act(fin_payload):
            continue
        has_sv = sid in buckets.originals["swe"]
        if has_sv:
            continue
        year = sid.split("/", 1)[0]
        rows.append(
            FiOnlyAmenderRow(
                schema=SCHEMA,
                work_id=sid,
                year=year,
                work_kind="act",
                source_role="title_detected_amendment_act_candidate",
                archive_fi_source=True,
                archive_sv_source=False,
                frbr_language=_frbr_language(fin_payload),
                in_known_missing_sources=sid in _KNOWN_MISSING_SOURCES,
                detection_scope=(
                    "detected via the Finnish docTitle 'muuttamisesta' signal; "
                    "not the denominator of a global policy claim"
                ),
            )
        )
    return rows


def assess(archive: Any, *, limit: int | None = None) -> FiOnlyAccount:
    if limit is not None and limit < 0:
        raise ValueError("limit must be non-negative")
    buckets = _bucket_sources(archive)
    tag_rows = _assess_tags(archive, buckets)
    if limit is not None:
        tag_rows = tag_rows[:limit]
    amender_rows = _assess_amenders(archive, buckets)

    summary = _build_summary(tag_rows, amender_rows)
    return FiOnlyAccount(tag_rows=tag_rows, amender_rows=amender_rows, summary=summary)


def _build_summary(
    tag_rows: list[FiOnlyTagRow],
    amender_rows: list[FiOnlyAmenderRow],
) -> dict[str, Any]:
    fi_delta = Counter(r.fi_delta for r in tag_rows)
    pairing = Counter(r.keeper_pairing for r in tag_rows)
    event_binding = Counter(r.event_binding for r in tag_rows)
    sv_realization = Counter(r.sv_realization for r in tag_rows)
    amender_years = Counter(r.year for r in amender_rows)

    changed_rows = [r for r in tag_rows if r.fi_delta == FI_DELTA_CHANGED]
    changed_with_sv_original = [
        r for r in changed_rows if r.sv_realization == SV_ORIGINAL_PRESENT
    ]

    return {
        "schema": SCHEMA,
        "kind": KIND,
        "generated_from": f"{DEFAULT_ARCHIVE} (offline cache; v1)",
        "fi_only_tags": {
            "rows": len(tag_rows),
            "axis_A_fi_same_expression_delta": dict(fi_delta),
            "axis_B_keeper_language_pairing": dict(pairing),
            "axis_C_event_binding_candidates": dict(event_binding),
            "axis_E_sv_realization": dict(sv_realization),
            "changed_tracked_state_with_sv_original_present": len(changed_with_sv_original),
            "headline": (
                f"{len(changed_rows)} FI-only tags carry a tracked Finnish state different "
                "from the prior tracked Finnish state, subject to a corrected same-language "
                "predecessor calculation. Whether an expected Swedish expression or "
                "corresponding keeper checkpoint is missing is NOT yet computed."
            ),
            "note": (
                "No cross-language state-root equality is used (the v0 equivalence test was "
                "unsound: structural_subtree_hash hashes text, so FI and SV roots of the "
                "corresponding states differ by language). Axis A compares FINNISH snapshots "
                "only; axis B records same-tag SV presence as a fact; axis C is a provisional "
                "numeric-window candidate, never an observed event binding; axes D and F are "
                "not_computed."
            ),
        },
        "fi_only_amenders": {
            "rows": len(amender_rows),
            "by_year": dict(sorted(amender_years.items())),
            "scope": (
                "title-detected Finnish amendment-act candidates without an archived Swedish "
                "original — a triage corpus, not the denominator of a global policy claim"
            ),
        },
        "known_gaps": [
            "Archive-only: live Finlex availability is not measured.",
            "Axis C event binding is candidate-only (provisional numeric window), never proved.",
            "Axis D (Swedish-expression expectation) and Axis F (cross-expression relation) are not_computed until policy/legal research lands.",
            "A changed tracked state is NOT claimed to be a legal-effect boundary (presentation/correction/repair changes are not separated).",
        ],
    }


def _tag_to_dict(row: FiOnlyTagRow) -> dict[str, Any]:
    return {
        "schema": row.schema,
        "work_id": row.work_id,
        "version": row.version,
        "fi_delta": row.fi_delta,
        "fi_predecessor_version": row.fi_predecessor_version,
        "keeper_pairing": row.keeper_pairing,
        "event_binding": row.event_binding,
        "candidate_event_ids": list(row.candidate_event_ids),
        "sv_expected": row.sv_expected,
        "sv_realization": row.sv_realization,
        "cross_expression_relation": row.cross_expression_relation,
        "raw_source_sha256": row.raw_source_sha256,
        "evidence_refs": list(row.evidence_refs),
    }


def _amender_to_dict(row: FiOnlyAmenderRow) -> dict[str, Any]:
    return {
        "schema": row.schema,
        "work_id": row.work_id,
        "year": row.year,
        "work_kind": row.work_kind,
        "source_role": row.source_role,
        "archive_fi_source": row.archive_fi_source,
        "archive_sv_source": row.archive_sv_source,
        "frbr_language": row.frbr_language,
        "in_known_missing_sources": row.in_known_missing_sources,
        "detection_scope": row.detection_scope,
    }


def _emit(account: FiOnlyAccount, out_dir: Path) -> tuple[Path, Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / JSONL_NAME
    amender_jsonl_path = out_dir / AMENDER_JSONL_NAME
    summary_path = out_dir / SUMMARY_NAME
    write_jsonl(jsonl_path, [_tag_to_dict(r) for r in account.tag_rows])
    write_jsonl(amender_jsonl_path, [_amender_to_dict(r) for r in account.amender_rows])
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(account.summary, handle, ensure_ascii=False, indent=2, sort_keys=True)
    return jsonl_path, amender_jsonl_path, summary_path


def fi_only_headline(account: FiOnlyAccount) -> str:
    s = account.summary
    tags = s["fi_only_tags"]
    amenders = s["fi_only_amenders"]
    lines = [
        "FI-only technical census (QA3 A6 repaired, offline v1)",
        f"  {tags['headline']}",
        f"  axis A (FI same-expression delta): {dict(tags['axis_A_fi_same_expression_delta'])}",
        f"  axis B (keeper pairing): {dict(tags['axis_B_keeper_language_pairing'])}",
        f"  axis C (event-binding candidates): {dict(tags['axis_C_event_binding_candidates'])}",
        f"  axis E (SV realization): {dict(tags['axis_E_sv_realization'])}",
        f"  changed-with-SV-original-present: {tags['changed_tracked_state_with_sv_original_present']}",
        "  FI-only amenders:",
        f"    rows: {amenders['rows']}   scope: {amenders['scope']}",
    ]
    return "\n".join(lines)


def main(args: argparse.Namespace) -> int:
    from lawvm.corpus_store import open_corpus_archive

    archive_name = getattr(args, "archive", None) or DEFAULT_ARCHIVE
    out_dir = Path(getattr(args, "out_dir", None) or DEFAULT_OUT_DIR)
    limit = getattr(args, "limit", None)
    emit_json = bool(getattr(args, "json", False))

    archive, _path, _rule = open_corpus_archive(archive_name)
    try:
        account = assess(archive, limit=limit)
    finally:
        archive.close()

    jsonl_path, amender_jsonl_path, summary_path = _emit(account, out_dir)
    if emit_json:
        print(json.dumps(account.summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(fi_only_headline(account))
    print(f"  wrote {len(account.tag_rows)} tag rows + {len(account.amender_rows)} amender rows → {jsonl_path}")
    print(f"  wrote amender rows                → {amender_jsonl_path}")
    print(f"  wrote summary                     → {summary_path}")
    return 0
