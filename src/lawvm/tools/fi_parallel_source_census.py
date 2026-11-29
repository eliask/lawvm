"""``fi-parallel-source-census`` — FI↔SV parallel authentic-expression SOURCE census (Phase 0).

For every Finland-jurisdiction work, measure — **offline, against the cached
farchive only** — what authentic-language source (Finnish ``fin`` and Swedish
``swe``) is available and how the two expressions' source histories relate. This
is the read-only measurement that ``pro_on_fin_swe_dual_support_2026-08-07.md``
§10 prescribes *before any public schema is frozen*: it determines whether dual
replay is principally a parser project or first a source-acquisition project.

RELIANCE FRAMING (load-bearing — this is a Source-plane measurement, AGENTS.md §2.10):

* This emits **locators, integer counts, terminal cell statuses, and sha256
  hashes** — never statute payload text, never a correctness verdict.
* The headline is the **full census + pair arithmetic**. Pair availability is a
  *discovered fact reported inside*; it is NOT a "% bilingual" / "% of law"
  coverage gate (the census-as-gate anti-pattern), NOT parallel-expression
  corroboration authority (Phase 3+), and NOT semantic/text equivalence (Pro §9:
  structural address agreement ≠ semantic equivalence).
* ``v0`` is **offline-only** (determinism firewall). The live Finlex PIT lister
  is ``fin``-only; the absence of a live ``swe`` discovery path is recorded as a
  ``known_gap``. The v0 cell terminal taxonomy is ``available | missing``; the
  richer Pro taxonomy (``lawfully_not_required | keeper_missing | unreadable |
  …``) arrives with the Phase-1 work-kind→expected-language policy.

TOTAL ACCOUNTING (BL-SRC-01): the jsonl grain is one row per ``(work, language)``
cell, and every enumerated cell ends in a terminal status. Absence of a row never
means absence of a problem — a missing cell is an explicit ``missing`` row.
"""
import argparse
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from lawvm.corpus_store import resolve_data_path
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.finland.consolidated_artifacts import (
    build_versioned_consolidated_main_glob,
    extract_consolidated_xml_identity,
    parse_consolidated_locator,
)
from lawvm.tools.export_persistence import write_jsonl

SCHEMA = "fi_parallel_source_census.v0"
KIND = "lawvm.fi.parallel_source.census.v0"
LANGUAGES: tuple[str, ...] = ("fin", "swe")
DEFAULT_ARCHIVE = "finlex.farchive"
DEFAULT_OUT_DIR = resolve_data_path("fi", "evidence")
DEFAULT_ADDR_SAMPLE = 200

JSONL_NAME = "fi_parallel_source_census_v0.jsonl"
SUMMARY_NAME = "fi_parallel_source_summary_v0.json"

# finlex://sd/{year/num}/{lang}/main.xml  — original enacted expression.
_ORIGINAL_MAIN_RE = compile_classifier_regex(
    r"^finlex://sd/(?P<sid>\d{4}/[^/]+)/(?P<lang>fin|swe)/main\.xml$",
    classifier_id="lawvm.fi.parallel_source_census.original_main",
)
# finlex://sd/{sid}/{lang}/media/{filename} — original attachment media.
_ORIGINAL_MEDIA_RE = compile_classifier_regex(
    r"^finlex://sd/(?P<sid>\d{4}/[^/]+)/(?P<lang>fin|swe)/media/.+$",
    classifier_id="lawvm.fi.parallel_source_census.original_media",
)
_CORRIGENDUM_LANG_PREFIX = {"sk": "fin", "fs": "swe"}

class _ArchiveLike(Protocol):
    """The read-only farchive surface this census consumes (mirrors farchive.Farchive)."""

    def get(self, locator: str) -> bytes | None: ...
    def locators(self, pattern: str = "%") -> list[str]: ...
    def close(self) -> None: ...


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CellRow:
    """One totally-accounted ``(work, language)`` source cell (locators/counts/hashes; no text)."""

    schema: str
    work_id: str  # engine-canonical year/num, e.g. "2004/301"
    language: str  # "fin | swe"
    cell_status: str  # "available | missing"  (richer taxonomy arrives in Phase 1)
    original_status: str  # "available | missing"
    original_locator: str
    original_sha256: str  # "" when not read (non-sampled) or absent
    pit_versions: tuple[str, ...]  # sorted cached consolidated version tags
    pit_count: int
    attachment_count: int
    corrigendum_count: int
    date_consolidated_latest: str  # ISO "" when not read (non-sampled) / unknown
    addr_universe_hash: str  # "" when not sampled
    addr_universe_size: int


@dataclass
class Census:
    """Aggregate Phase-0 parallel-source census over the whole cached work universe."""

    cells: list[CellRow] = field(default_factory=list)
    works: tuple[str, ...] = ()
    summary: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Bulk source enumeration (cheap: locator bucketing, zero byte reads)
# ---------------------------------------------------------------------------


@dataclass
class _WorkBuckets:
    originals: dict[str, set[str]] = field(default_factory=lambda: {"fin": set(), "swe": set()})
    pits: dict[str, dict[str, set[str]]] = field(default_factory=lambda: {"fin": {}, "swe": {}})
    attachments: dict[str, Counter] = field(default_factory=lambda: {"fin": Counter(), "swe": Counter()})
    corrigenda: dict[str, Counter] = field(default_factory=lambda: {"fin": Counter(), "swe": Counter()})

    def work_universe(self) -> set[str]:
        sids: set[str] = set()
        for lang in LANGUAGES:
            sids |= self.originals[lang]
            sids |= set(self.pits[lang])
        return sids


def _bucket_sources(archive: _ArchiveLike) -> _WorkBuckets:
    """Enumerate all fin/swe source locators in bulk and bucket by (sid, lang).

    Eight ``locators()`` queries total — never one per work — so the cheap pass is
    O(locator-count) in memory, not O(works × queries).
    """
    buckets = _WorkBuckets()
    for lang in LANGUAGES:
        # Originals: finlex://sd/{sid}/{lang}/main.xml
        for loc in archive.locators(f"finlex://sd/%/{lang}/main.xml"):
            # lawvm-regex: owning_parser — bounded finlex://sd/.../main.xml locator; not prose
            m = _ORIGINAL_MAIN_RE.match(loc)
            if m and m.group("lang") == lang:
                buckets.originals[lang].add(m.group("sid"))
        # Consolidated PITs: finlex://sd-cons/{sid}/{lang}@{ver}/main.xml
        pit_glob = build_versioned_consolidated_main_glob(sid=None, lang=lang)
        for loc in archive.locators(pit_glob):
            parts = parse_consolidated_locator(loc)
            if parts is not None and parts.lang == lang and parts.rest == "main.xml":
                buckets.pits[lang].setdefault(parts.sid, set()).add(parts.version)
        # Original attachments: finlex://sd/{sid}/{lang}/media/{filename}
        for loc in archive.locators(f"finlex://sd/%/{lang}/media/%"):
            # lawvm-regex: owning_parser — bounded finlex://sd/.../media/... locator; not prose
            m = _ORIGINAL_MEDIA_RE.match(loc)
            if m and m.group("lang") == lang:
                buckets.attachments[lang][m.group("sid")] += 1
        # Consolidated corrigenda: finlex://sd-cons/{sid}/{lang}@{ver}/media/corrigenda/{sk|fs}*.pdf
        for loc in archive.locators(f"finlex://sd-cons/%/{lang}@%/media/corrigenda/%"):
            parts = parse_consolidated_locator(loc)
            if parts is None or parts.lang != lang:
                continue
            if not parts.rest.startswith("media/corrigenda/"):
                continue
            filename = parts.rest.split("/", 2)[-1]
            if _CORRIGENDUM_LANG_PREFIX.get(filename[:2].lower()) == lang:
                buckets.corrigenda[lang][parts.sid] += 1
    return buckets


def _cell_status(*, original_present: bool, pit_count: int) -> str:
    return "available" if (original_present or pit_count > 0) else "missing"


# ---------------------------------------------------------------------------
# Sampled byte-reading pass: original identity, neutral address universe, date skew
# ---------------------------------------------------------------------------


# Legal-unit kinds used for the structural skeleton (excludes ``body`` and
# presentation wrappers like ``hcontainer``): the canonical *legal* structure.
_LEGAL_ADDRESS_KINDS = frozenset(
    {"chapter", "part", "section", "subsection", "paragraph", "subparagraph", "block", "appendix", "schedule"}
)


def _fingerprint_node(node: Any) -> str:
    """Nested ``kind[child,...]`` shape over legal-unit kinds only (no labels/text)."""
    kids = ",".join(
        _fingerprint_node(child) for child in node.children if str(child.kind) in _LEGAL_ADDRESS_KINDS
    )
    return f"{node.kind}[{kids}]"


def _neutral_address_analysis(
    xml_bytes: bytes,
) -> tuple[frozenset[str] | None, str | None]:
    """Return ``(raw_label_universe, structural_fingerprint)`` from one neutral parse.

    Loads through the shared core (``xml_to_ir_node`` with NO Finland label
    postprocessor or source normalization) so Finnish and Swedish originals are
    processed identically.

    * ``raw_label_universe`` — the ``kind:label`` set from ``_iter_addressed_nodes``.
      WARNING: labels are RAW ``<num>`` text, so Swedish trailing ``.`` and
      ``luku``/``kap.`` conventions make otherwise-identical addresses differ; this
      is a weak, surface-contaminated signal reported only as a secondary metric.
    * ``structural_fingerprint`` — the legal-unit skeleton ignoring labels/text, the
      CLEAN v0 signal for "do the two trees share a structure". Label-level address
      equality needs the Phase-2/5 Swedish label normalizer and is not claimed here.

    Each is ``None`` on an unreadable tree (becomes a typed ``unreadable`` status).
    """
    import lxml.etree as etree

    from lawvm.tools.export_transition_graph import _iter_addressed_nodes
    from lawvm.xml_ingest import xml_to_ir_node
    from lawvm.finland.ingest_continuation_veto import fi_numbered_item_continuation_veto

    try:
        tree = etree.fromstring(xml_bytes)
    except etree.XMLSyntaxError:
        return None, None
    body_el = tree.find(".//{*}body")
    if body_el is None:
        body_el = tree
    ir = xml_to_ir_node(body_el, label_postprocessor=None, continuation_veto=fi_numbered_item_continuation_veto)
    universe = frozenset(addr for addr, _n in _iter_addressed_nodes(ir))
    return universe, _fingerprint_node(ir)


def _addr_hash(universe: frozenset[str]) -> str:
    return hashlib.sha256("\n".join(sorted(universe)).encode("utf-8")).hexdigest()[:16]


def _latest_shared_date_skew(
    archive: _ArchiveLike, sid: str, fin_versions: set[str], swe_versions: set[str]
) -> bool | None:
    """Compare ``dateConsolidated`` of the latest *shared* PIT across languages.

    Returns ``True`` if the two languages' latest-shared consolidated dates differ,
    ``False`` if they agree, ``None`` if there is no shared PIT or a payload is
    unreadable. Bounded to one shared version per sampled work.
    """
    shared = sorted(fin_versions & swe_versions)
    if not shared:
        return None
    version = shared[-1]
    dates: list[str] = []
    for lang in LANGUAGES:
        loc = (
            f"finlex://sd-cons/{sid}/{lang}@{version}/main.xml"
        )
        payload = archive.get(loc)
        if payload is None:
            return None
        identity = extract_consolidated_xml_identity(payload, preferred_lang=lang)
        dates.append(identity.date_consolidated.isoformat() if identity.date_consolidated else "")
    return dates[0] != dates[1]


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def _select_addr_sample(
    buckets: _WorkBuckets, works: list[str], addr_sample: int
) -> set[str]:
    """Deterministically choose up to ``addr_sample`` both-originals works.

    Sorted by sid for reproducibility; the heavy stress-test 2004/301 (Aliens Act)
    is force-included when present so it always carries a witness row.
    """
    eligible = sorted(sid for sid in works if sid in buckets.originals["fin"] and sid in buckets.originals["swe"])
    sample = set(eligible[:addr_sample])
    if "2004/301" in buckets.originals["fin"] and "2004/301" in buckets.originals["swe"]:
        sample.add("2004/301")
    return sample


def assess(
    archive: _ArchiveLike,
    *,
    limit: int | None = None,
    addr_sample: int = DEFAULT_ADDR_SAMPLE,
) -> Census:
    """Run the offline Phase-0 parallel-source census over a read-only archive."""
    buckets = _bucket_sources(archive)
    works = sorted(buckets.work_universe())
    if limit is not None:
        works = works[:limit]
    sample = _select_addr_sample(buckets, works, addr_sample) if addr_sample > 0 else set()

    cells: list[CellRow] = []
    # Per-work pair facts collected for the summary.
    pair_availability = Counter()
    pit_overlap_counts: list[int] = []
    attachment_asym = Counter()
    corrigendum_asym = Counter()
    addr_alignment = Counter()
    addr_examples: list[dict[str, Any]] = []
    date_skew_votes = Counter()
    date_skew_examples: list[dict[str, Any]] = []

    for sid in works:
        fin_orig = sid in buckets.originals["fin"]
        swe_orig = sid in buckets.originals["swe"]
        pair_availability[
            ("both" if fin_orig and swe_orig else "fin_only" if fin_orig else "swe_only" if swe_orig else "neither")
        ] += 1
        fin_pits = buckets.pits["fin"].get(sid, set())
        swe_pits = buckets.pits["swe"].get(sid, set())
        pit_overlap_counts.append(len(fin_pits & swe_pits))
        attachment_asym[_asym(buckets.attachments["fin"].get(sid, 0), buckets.attachments["swe"].get(sid, 0))] += 1
        corrigendum_asym[_asym(buckets.corrigenda["fin"].get(sid, 0), buckets.corrigenda["swe"].get(sid, 0))] += 1

        sampled = sid in sample
        per_lang_addr: dict[str, frozenset[str] | None] = {}
        per_lang_topology: dict[str, str | None] = {}
        for lang in LANGUAGES:
            original_present = sid in buckets.originals[lang]
            pit_versions = sorted(buckets.pits[lang].get(sid, set()))
            original_locator = (
                f"finlex://sd/{sid}/{lang}/main.xml" if original_present else ""
            )
            original_sha256 = ""
            date_latest = ""
            addr_hash = ""
            addr_size = 0
            if sampled and original_present:
                payload = archive.get(original_locator)
                if payload is not None:
                    original_sha256 = hashlib.sha256(payload).hexdigest()[:16]
                    universe, topology = _neutral_address_analysis(payload)
                    per_lang_addr[lang] = universe
                    per_lang_topology[lang] = topology
                    if universe is not None:
                        addr_hash = _addr_hash(universe)
                        addr_size = len(universe)
            cells.append(
                CellRow(
                    schema=SCHEMA,
                    work_id=sid,
                    language=lang,
                    cell_status=_cell_status(original_present=original_present, pit_count=len(pit_versions)),
                    original_status="available" if original_present else "missing",
                    original_locator=original_locator,
                    original_sha256=original_sha256,
                    pit_versions=tuple(pit_versions),
                    pit_count=len(pit_versions),
                    attachment_count=buckets.attachments[lang].get(sid, 0),
                    corrigendum_count=buckets.corrigenda[lang].get(sid, 0),
                    date_consolidated_latest=date_latest,
                    addr_universe_hash=addr_hash,
                    addr_universe_size=addr_size,
                )
            )

        if sampled:
            _record_addr_alignment(sid, per_lang_addr, per_lang_topology, addr_alignment, addr_examples)
            skew = _latest_shared_date_skew(archive, sid, fin_pits, swe_pits)
            if skew is not None:
                date_skew_votes["skewed" if skew else "aligned"] += 1
                if skew and len(date_skew_examples) < 12:
                    date_skew_examples.append({"work_id": sid, "basis": "latest_shared_pit_dateConsolidated"})

    summary = _build_summary(
        works=works,
        buckets=buckets,
        cells=cells,
        pair_availability=pair_availability,
        pit_overlap_counts=pit_overlap_counts,
        attachment_asym=attachment_asym,
        corrigendum_asym=corrigendum_asym,
        addr_alignment=addr_alignment,
        addr_examples=addr_examples,
        date_skew_votes=date_skew_votes,
        date_skew_examples=date_skew_examples,
        sampled_works=len(sample),
    )
    return Census(cells=cells, works=tuple(works), summary=summary)


def _asym(fin_count: int, swe_count: int) -> str:
    if fin_count and swe_count:
        return "both"
    if fin_count:
        return "fin_only"
    if swe_count:
        return "swe_only"
    return "neither"


def _record_addr_alignment(
    sid: str,
    per_lang_addr: dict[str, frozenset[str] | None],
    per_lang_topology: dict[str, str | None],
    addr_alignment: Counter,
    addr_examples: list[dict[str, Any]],
) -> None:
    # Primary signal: structural topology (legal-unit skeleton, label-agnostic).
    fin_top = per_lang_topology.get("fin")
    swe_top = per_lang_topology.get("swe")
    if fin_top is None or swe_top is None:
        addr_alignment["topology_unreadable"] += 1
    elif fin_top == swe_top:
        addr_alignment["topology_match"] += 1
    else:
        addr_alignment["topology_divergent"] += 1

    # Secondary signal: raw-label universe (surface artifacts dominate — Swedish
    # trailing ``.`` and ``luku``/``kap.`` make otherwise-identical labels differ).
    fin_addr = per_lang_addr.get("fin")
    swe_addr = per_lang_addr.get("swe")
    if fin_addr is None or swe_addr is None:
        addr_alignment["raw_label_unreadable"] += 1
        return
    if fin_addr == swe_addr:
        addr_alignment["raw_label_exact"] += 1
        return
    addr_alignment["raw_label_divergent"] += 1
    if len(addr_examples) < 12:
        addr_examples.append(
            {
                "work_id": sid,
                "fi_extra": sorted(fin_addr - swe_addr)[:8],
                "swe_extra": sorted(swe_addr - fin_addr)[:8],
                "note": "raw-label divergence; often surface convention, not structure — see topology_match",
            }
        )


def _pilot_recommendations(works: list[str], buckets: _WorkBuckets) -> dict[str, Any]:
    """Derive candidate pilot strata (Pro Q7) from the measured source picture."""
    both = [sid for sid in works if sid in buckets.originals["fin"] and sid in buckets.originals["swe"]]

    def pit_total(sid: str) -> int:
        return len(buckets.pits["fin"].get(sid, set())) + len(buckets.pits["swe"].get(sid, set()))

    never_amended = sorted(
        (sid for sid in both if 0 < pit_total(sid) <= 2),
        key=lambda s: (-int(s.split("/", 1)[0]), s),
    )
    simple = sorted((sid for sid in both if 3 <= pit_total(sid) <= 10), key=lambda s: (-int(s.split("/", 1)[0]), s))
    heavy = "2004/301" if "2004/301" in buckets.originals["fin"] and "2004/301" in buckets.originals["swe"] else (
        max(both, key=pit_total) if both else None
    )
    corrig_witness = next(
        (sid for sid in works if _asym(buckets.corrigenda["fin"].get(sid, 0), buckets.corrigenda["swe"].get(sid, 0)) in {"fin_only", "swe_only", "both"}),
        None,
    )
    return {
        "never_amended_modern": never_amended[0] if never_amended else None,
        "simple_amended": simple[0] if simple else None,
        "heavy_stress": heavy,
        "corrigendum_witness": corrig_witness,
        "note": "heuristic candidates derived from cached source shape; not curated",
    }


def _build_summary(
    *,
    works: list[str],
    buckets: _WorkBuckets,
    cells: list[CellRow],
    pair_availability: Counter,
    pit_overlap_counts: list[int],
    attachment_asym: Counter,
    corrigendum_asym: Counter,
    addr_alignment: Counter,
    addr_examples: list[dict[str, Any]],
    date_skew_votes: Counter,
    date_skew_examples: list[dict[str, Any]],
    sampled_works: int,
) -> dict[str, Any]:
    # Scope every aggregate to the assessed ``works`` set so a ``--limit`` slice
    # reports a self-consistent picture (not a mix of limited + corpus-wide).
    fin_pit_total = sum(len(buckets.pits["fin"].get(sid, set())) for sid in works)
    swe_pit_total = sum(len(buckets.pits["swe"].get(sid, set())) for sid in works)
    works_with_shared_pit = sum(1 for n in pit_overlap_counts if n > 0)
    return {
        "schema": SCHEMA,
        "kind": KIND,
        "generated_from": f"{DEFAULT_ARCHIVE} (offline cache; v0)",
        "work_count": len(works),
        "cell_count": len(cells),
        "languages": list(LANGUAGES),
        "pair_availability": {
            "both_originals": pair_availability["both"],
            "fin_only_original": pair_availability["fin_only"],
            "swe_only_original": pair_availability["swe_only"],
            "neither_original": pair_availability["neither"],
        },
        "pit_version_overlap": {
            "fin_pit_total": fin_pit_total,
            "swe_pit_total": swe_pit_total,
            "works_with_shared_pit": works_with_shared_pit,
            "median_shared_pit_per_work": _median(pit_overlap_counts),
        },
        "attachment_asymmetry": dict(attachment_asym),
        "corrigendum_asymmetry": dict(corrigendum_asym),
        "address_universe_alignment": {
            "sampled_works": sampled_works,
            "topology_match": addr_alignment["topology_match"],
            "topology_divergent": addr_alignment["topology_divergent"],
            "topology_unreadable": addr_alignment["topology_unreadable"],
            "raw_label_exact": addr_alignment["raw_label_exact"],
            "raw_label_divergent": addr_alignment["raw_label_divergent"],
            "examples": addr_examples,
            "note": (
                "topology_match is the clean label-agnostic structural signal (PRIMARY). "
                "raw_label_* is weak: Swedish trailing '.' and luku/kap. conventions make "
                "otherwise-identical addresses differ; label-level equality needs the Phase-2/5 "
                "Swedish label normalizer. Neutral core load, no FI normalization; sampled."
            ),
        },
        "consolidation_date_skew": {
            "sampled_with_shared_pit": sum(date_skew_votes.values()),
            "skewed": date_skew_votes["skewed"],
            "aligned": date_skew_votes["aligned"],
            "examples": date_skew_examples,
            "note": "latest shared PIT dateConsolidated; sampled only",
        },
        "draft_strata_recommendations": _pilot_recommendations(works, buckets),
        "known_gaps": [
            "v0 is offline-only: measures cached farchive content, not live Finlex.",
            "Live swe PIT discovery is not wired (finlex_api._extract_fin_pit_candidates_from_collection is fin-only).",
            "Amendment leading-clause/payload structural alignment (Q6) deferred to Phase 4+.",
            "Cell terminal taxonomy is available|missing in v0; lawfully_not_required|keeper_missing|unreadable|… arrive with the Phase-1 work-kind policy.",
            "address_universe_alignment and consolidation_date_skew are sampled, not corpus-total.",
        ],
    }


def _median(values: list[int]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    n = len(s)
    mid = n // 2
    return float(s[mid]) if n % 2 else (s[mid - 1] + s[mid]) / 2.0


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def _cell_to_dict(cell: CellRow) -> dict[str, Any]:
    return {
        "schema": cell.schema,
        "work_id": cell.work_id,
        "language": cell.language,
        "cell_status": cell.cell_status,
        "original_status": cell.original_status,
        "original_locator": cell.original_locator,
        "original_sha256": cell.original_sha256,
        "pit_versions": list(cell.pit_versions),
        "pit_count": cell.pit_count,
        "attachment_count": cell.attachment_count,
        "corrigendum_count": cell.corrigendum_count,
        "date_consolidated_latest": cell.date_consolidated_latest,
        "addr_universe_hash": cell.addr_universe_hash,
        "addr_universe_size": cell.addr_universe_size,
    }


def _emit(census: Census, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / JSONL_NAME
    summary_path = out_dir / SUMMARY_NAME
    rows = [_cell_to_dict(c) for c in census.cells]
    write_jsonl(jsonl_path, rows)
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(census.summary, handle, ensure_ascii=False, indent=2, sort_keys=True)
    return jsonl_path, summary_path


def census_headline(census: Census) -> str:
    s = census.summary
    pa = s["pair_availability"]
    po = s["pit_version_overlap"]
    aa = s["address_universe_alignment"]
    ds = s["consolidation_date_skew"]
    lines = [
        "FI↔SV parallel authentic-expression SOURCE census (Phase 0, offline v0)",
        "  Source-plane measurement: locators + counts + hashes + terminal statuses.",
        "  NOT a correctness/%-bilingual claim; NOT parallel-expression authority.",
        f"  works: {s['work_count']}   cells: {s['cell_count']}   languages: {', '.join(s['languages'])}",
        "  pair availability (original AKN):",
        f"    both: {pa['both_originals']}   fin-only: {pa['fin_only_original']}   "
        f"swe-only: {pa['swe_only_original']}   neither: {pa['neither_original']}",
        "  cached consolidated PIT versions:",
        f"    fin: {po['fin_pit_total']}   swe: {po['swe_pit_total']}   "
        f"works-with-shared-PIT: {po['works_with_shared_pit']}   "
        f"median shared/work: {po['median_shared_pit_per_work']}",
        f"  attachment asymmetry: {s['attachment_asymmetry']}",
        f"  corrigendum asymmetry: {s['corrigendum_asymmetry']}",
        "  address-universe alignment (sampled, neutral core load):",
        f"    topology: match {aa['topology_match']}   divergent {aa['topology_divergent']}   "
        f"unreadable {aa['topology_unreadable']}   (PRIMARY, label-agnostic)",
        f"    raw-label: exact {aa['raw_label_exact']}   divergent {aa['raw_label_divergent']}   "
        f"(weak — surface artifacts dominate)",
        "  consolidation-date skew (sampled, latest shared PIT):",
        f"    skewed: {ds['skewed']}   aligned: {ds['aligned']}",
        f"  pilot strata (heuristic): {s['draft_strata_recommendations']}",
        f"  known gaps: {len(s['known_gaps'])} (see summary json)",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI entry
# ---------------------------------------------------------------------------


def main(args: argparse.Namespace) -> int:
    from lawvm.corpus_store import open_corpus_archive

    archive_name = getattr(args, "archive", None) or DEFAULT_ARCHIVE
    out_dir = Path(getattr(args, "out_dir", None) or DEFAULT_OUT_DIR)
    limit = getattr(args, "limit", None)
    no_addr = bool(getattr(args, "no_addr", False))
    addr_sample = 0 if no_addr else int(getattr(args, "addr_sample", DEFAULT_ADDR_SAMPLE) or DEFAULT_ADDR_SAMPLE)
    emit_json = bool(getattr(args, "json", False))

    archive, _path, _rule = open_corpus_archive(archive_name)
    try:
        census = assess(archive, limit=limit, addr_sample=addr_sample)
    finally:
        archive.close()

    jsonl_path, summary_path = _emit(census, out_dir)
    if emit_json:
        print(json.dumps(census.summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(census_headline(census))
    print(f"  wrote {len(census.cells)} cell rows → {jsonl_path}")
    print(f"  wrote summary               → {summary_path}")
    return 0
