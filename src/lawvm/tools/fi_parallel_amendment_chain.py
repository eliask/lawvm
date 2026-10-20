"""``fi-parallel-amendment-chain`` — amendment-chain binding census (QA1 4B, P4-feasibility predictor).

The originals aligner measures BASE-act address alignment; the PIT-pair census
measures consolidated history. Neither asks the question that actually predicts
whether the FI-derived Swedish replay (P4) can bind: **do the Swedish amending
acts exist, and do their payload provisions align to the Finnish ones?**

This census scans every work with a Finnish ORIGINAL for the amendment-act signal
for the amendment-act title signal the corpus actually carries
(``docTitle`` ending in ``… muuttamisesta``), and for each detected
amender measures:

1. **Swedish amending source present?** — does ``finlex://sd/{sid}/swe/main.xml``
   exist for the amender (or is it fin-only)?
2. **Payload alignment** — the amender's fin/sv section-level address-universe
   verdict (exact/divergent/structural_divergent/normalization_collision) via the
   SAME neutral machinery as the aligner. For an exactly-aligned amender, payload
   N fin ↔ payload N sv is uniquely bindable by normalized label; a divergent or
   collision verdict means the binder needs positional or version-aware addressing.
3. **Corrigendum / attachment involvement** from the source census.

SCOPE (honest partial of QA1 4B): this is the SOURCE-level predictor. It does NOT
measure commencement-source or target-source availability for each parsed
*operation* — those require the Finnish compiler's operation enumeration and stay
with the P4 vertical itself. The census is offline, read-only, deterministic, and
emits typed verdicts only — no replay authority, no legal-state change.
"""
import argparse
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lawvm.corpus_store import resolve_data_path
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.tools.export_persistence import write_jsonl
from lawvm.tools.fi_parallel_address_align import _compare_pair, _neutral_analysis
from lawvm.tools.fi_parallel_source_census import _bucket_sources

SCHEMA = "fi_parallel_amendment_chain.v0"
KIND = "lawvm.fi.parallel_amendment_chain.v0"
DEFAULT_ARCHIVE = "finlex.farchive"
DEFAULT_OUT_DIR = resolve_data_path("fi", "evidence")

JSONL_NAME = "fi_parallel_amendment_chain_v0.jsonl"
SUMMARY_NAME = "fi_parallel_amendment_chain_summary_v0.json"

#: Terminal statuses for a detected amendment act's fin/sv payload alignment.
TERMINAL_STATUSES: tuple[str, ...] = (
    "exact",
    "divergent",
    "structural_divergent",
    "normalization_collision",
    "unreadable",
    "amender_no_sv_original",
)

@dataclass(frozen=True, slots=True)
class AmendmentChainRow:
    """One totally-accounted row per detected amendment act."""

    schema: str
    work_id: str
    align_status: str  # TERMINAL_STATUSES
    topology_match: bool | None
    fin_universe_size: int
    swe_universe_size: int
    matched: int
    fi_only: int
    swe_only: int
    collision_fin: int
    collision_swe: int
    has_sv_original: bool
    corrigendum_count: int  # fin+swe corrigenda
    attachment_count: int  # fin+swe attachments


@dataclass
class AmendmentChainAccount:
    rows: list[AmendmentChainRow] = field(default_factory=list)
    works: tuple[str, ...] = ()
    summary: dict[str, Any] = field(default_factory=dict)


#: Amendment-act title signal. Finnish amendment acts are titled "Laki … muuttamisesta"
#: (Act amending …); the leading-clause formula present on ALL acts (generic enacting
#: clause, empty text) is NOT a discriminating signal.
_AMENDMENT_TITLE_RE = compile_classifier_regex(
    r"muuttamisesta",
    classifier_id="lawvm.fi.parallel_amendment_chain.amendment_title",
)


def _is_amendment_act(xml_bytes: bytes) -> bool:
    """True when the act's ``docTitle`` marks it as an amendment act.

    The generic ``formula[@name='enactingClause']`` is present on essentially every
    Finnish act and carries no text, so it cannot discriminate amenders. The
    ``docTitle`` pattern "… muuttamisesta" (Act amending …) is the reliable
    source-level signal. Unreadable payloads are False.
    """
    import lxml.etree as etree

    try:
        tree = etree.fromstring(xml_bytes)
    except etree.XMLSyntaxError:
        return False
    title_el = tree.find(".//{*}docTitle")
    if title_el is None:
        return False
    title = "".join(str(part) for part in title_el.itertext()).strip()
    # lawvm-regex: prefilter — docTitle 'muuttamisesta' routing into the amender detector; no legal-state authority
    return bool(_AMENDMENT_TITLE_RE.search(title))


def assess(
    archive: Any,
    *,
    limit: int | None = None,
    works: list[str] | None = None,
) -> AmendmentChainAccount:
    """Run the amendment-chain binding census over a read-only archive.

    ``works`` (optional) restricts the account to a caller-selected work subset
    (used by the corpus-gated smoke test to target fin-original works without
    paying for the full 92k-work enumeration); ``limit`` additionally truncates
    whichever universe is in effect.
    """
    buckets = _bucket_sources(archive)
    if works is None:
        works = sorted(buckets.work_universe())
    if limit is not None:
        works = list(works)[:limit]

    rows: list[AmendmentChainRow] = []
    status_counts = Counter()
    fin_originals_scanned = 0
    amendment_acts_detected = 0
    amenders_no_sv = 0
    corrigenda_involved = 0
    attachments_involved = 0
    divergence_examples: list[dict[str, Any]] = []

    for sid in works:
        if sid not in buckets.originals["fin"]:
            continue  # no Finnish original -> cannot detect the johtolause signal
        fin_payload = archive.get(f"finlex://sd/{sid}/fin/main.xml")
        if fin_payload is None:
            continue
        fin_originals_scanned += 1
        if not _is_amendment_act(fin_payload):
            continue  # not an amendment act
        amendment_acts_detected += 1

        has_sv = sid in buckets.originals["swe"]
        corrigenda = buckets.corrigenda["fin"].get(sid, 0) + buckets.corrigenda["swe"].get(sid, 0)
        attachments = buckets.attachments["fin"].get(sid, 0) + buckets.attachments["swe"].get(sid, 0)
        if corrigenda:
            corrigenda_involved += 1
        if attachments:
            attachments_involved += 1

        if not has_sv:
            status = "amender_no_sv_original"
            status_counts[status] += 1
            amenders_no_sv += 1
            rows.append(
                AmendmentChainRow(
                    schema=SCHEMA, work_id=sid, align_status=status, topology_match=None,
                    fin_universe_size=0, swe_universe_size=0, matched=0, fi_only=0, swe_only=0,
                    collision_fin=0, collision_swe=0, has_sv_original=False,
                    corrigendum_count=corrigenda, attachment_count=attachments,
                )
            )
            continue

        swe_payload = archive.get(f"finlex://sd/{sid}/swe/main.xml")
        _fr, fin_norm, fin_topo, _ff, _fs = _neutral_analysis(fin_payload)
        _sr, swe_norm, swe_topo, _sf, _ss = _neutral_analysis(swe_payload)
        if fin_norm is None or swe_norm is None:
            status = "unreadable"
            topology_match = None
            matched = fi_only = swe_only = 0
            coll_fin: set[str] = set()
            coll_swe: set[str] = set()
            fi_sample: tuple[str, ...] = ()
            swe_sample: tuple[str, ...] = ()
        else:
            status, topology_match, matched, fi_only, swe_only, coll_fin, coll_swe = (
                _compare_pair(fin_norm, fin_topo, swe_norm, swe_topo)
            )
            fin_set = set(fin_norm)
            swe_set = set(swe_norm)
            fi_sample = tuple(sorted(fin_set - swe_set)[:6])
            swe_sample = tuple(sorted(swe_set - fin_set)[:6])
        status_counts[status] += 1
        rows.append(
            AmendmentChainRow(
                schema=SCHEMA, work_id=sid, align_status=status, topology_match=topology_match,
                fin_universe_size=len(set(fin_norm)) if fin_norm is not None else 0,
                swe_universe_size=len(set(swe_norm)) if swe_norm is not None else 0,
                matched=matched, fi_only=fi_only, swe_only=swe_only,
                collision_fin=len(coll_fin), collision_swe=len(coll_swe),
                has_sv_original=True, corrigendum_count=corrigenda, attachment_count=attachments,
            )
        )
        if status in ("divergent", "structural_divergent", "normalization_collision") and len(divergence_examples) < 12:
            divergence_examples.append(
                {
                    "work_id": sid,
                    "align_status": status,
                    "fi_only": list(fi_sample),
                    "swe_only": list(swe_sample),
                }
            )

    summary = _build_summary(
        works=works,
        status_counts=status_counts,
        fin_originals_scanned=fin_originals_scanned,
        amendment_acts_detected=amendment_acts_detected,
        amenders_no_sv=amenders_no_sv,
        corrigenda_involved=corrigenda_involved,
        attachments_involved=attachments_involved,
        divergence_examples=divergence_examples,
    )
    return AmendmentChainAccount(rows=rows, works=tuple(works), summary=summary)


def _build_summary(
    *,
    works: list[str],
    status_counts: Counter,
    fin_originals_scanned: int,
    amendment_acts_detected: int,
    amenders_no_sv: int,
    corrigenda_involved: int,
    attachments_involved: int,
    divergence_examples: list[dict[str, Any]],
) -> dict[str, Any]:
    statuses = {status: status_counts.get(status, 0) for status in TERMINAL_STATUSES}
    with_sv = amendment_acts_detected - amenders_no_sv
    analyzable = sum(statuses[s] for s in ("exact", "divergent", "structural_divergent", "normalization_collision"))
    exact_rate = statuses["exact"] / analyzable if analyzable else 0.0
    return {
        "schema": SCHEMA,
        "kind": KIND,
        "generated_from": f"{DEFAULT_ARCHIVE} (offline cache; v0)",
        "work_count": len(works),
        "fin_originals_scanned": fin_originals_scanned,
        "amendment_acts_detected": amendment_acts_detected,
        "amenders_with_sv_original": with_sv,
        "amenders_without_sv_original": amenders_no_sv,
        "statuses": statuses,
        "rates": {
            "exact_of_analyzable_amenders": round(exact_rate, 4),
            "sv_source_availability": round(with_sv / amendment_acts_detected, 4) if amendment_acts_detected else 0.0,
            "note": (
                "exact_of_analyzable_amenders = the share of amenders-with-SV whose fin/sv "
                "payload structure is uniquely bindable by normalized label (P4 direct-binding "
                "rate for amendment acts). sv_source_availability = share of detected amenders "
                "that have a Swedish original at all."
            ),
        },
        "involvement": {
            "amenders_with_corrigenda": corrigenda_involved,
            "amenders_with_attachments": attachments_involved,
        },
        "divergence_examples": divergence_examples,
        "known_gaps": [
            "v0 measures the SOURCE-level predictor only: commencement-source and target-source "
            "availability per parsed OPERATION are not measured here (they require the Finnish "
            "compiler's operation enumeration and stay with the P4 vertical).",
            "Amendment-act detection uses the docTitle 'muuttamisesta' signal; an amender titled "
            "differently (e.g. a pure kumoamisesta repeal act) is not detected.",
            "Payload alignment is measured at the whole-amender address-universe level (section+); "
            "clause-by-clause payload text binding is the P4 vertical's job.",
        ],
    }


def _row_to_dict(row: AmendmentChainRow) -> dict[str, Any]:
    return {
        "schema": row.schema,
        "work_id": row.work_id,
        "align_status": row.align_status,
        "topology_match": row.topology_match,
        "fin_universe_size": row.fin_universe_size,
        "swe_universe_size": row.swe_universe_size,
        "matched": row.matched,
        "fi_only": row.fi_only,
        "swe_only": row.swe_only,
        "collision_fin": row.collision_fin,
        "collision_swe": row.collision_swe,
        "has_sv_original": row.has_sv_original,
        "corrigendum_count": row.corrigendum_count,
        "attachment_count": row.attachment_count,
    }


def _emit(account: AmendmentChainAccount, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / JSONL_NAME
    summary_path = out_dir / SUMMARY_NAME
    rows = [_row_to_dict(r) for r in account.rows]
    write_jsonl(jsonl_path, rows)
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(account.summary, handle, ensure_ascii=False, indent=2, sort_keys=True)
    return jsonl_path, summary_path


def amendment_chain_headline(account: AmendmentChainAccount) -> str:
    s = account.summary
    st = s["statuses"]
    lines = [
        "FI↔SV amendment-chain binding census (QA1 4B, offline v0)",
        "  Source-plane P4-feasibility predictor: do Swedish amenders exist and bind?",
        f"  works: {s['work_count']}   fin originals scanned: {s['fin_originals_scanned']}",
        f"  amendment acts detected: {s['amendment_acts_detected']}",
        f"    with SV original: {s['amenders_with_sv_original']}   without SV original: {s['amenders_without_sv_original']}",
        f"    sv_source_availability: {s['rates']['sv_source_availability']}",
        "  payload alignment of amenders-with-SV:",
        f"    exact: {st['exact']}   divergent: {st['divergent']}   structural_divergent: {st['structural_divergent']}",
        f"    normalization_collision: {st['normalization_collision']}   unreadable: {st['unreadable']}",
        f"    exact of analyzable amenders: {s['rates']['exact_of_analyzable_amenders']}",
        f"  involvement: corrigenda {s['involvement']['amenders_with_corrigenda']}   "
        f"attachments {s['involvement']['amenders_with_attachments']}",
        f"  divergence examples: {len(s['divergence_examples'])} (see summary json)",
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

    jsonl_path, summary_path = _emit(account, out_dir)
    if emit_json:
        print(json.dumps(account.summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(amendment_chain_headline(account))
    print(f"  wrote {len(account.rows)} amendment-chain rows → {jsonl_path}")
    print(f"  wrote summary                       → {summary_path}")
    return 0
