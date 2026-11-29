"""``fi-parallel-address-align`` — BL-STRUCT-01 address-universe accounting (Phase 2 precursor).

For every Finland-jurisdiction work, produce a **typed address-alignment row**; for
works with both authentic-language originals (``fin`` + ``swe``), load BOTH through
the jurisdiction-neutral core loader and compare their canonical address universes
at three levels:

* **topology** — the label-agnostic legal-unit skeleton (``chapter[section[...]]``);
* **normalized labels** — the same skeleton compared AFTER a Finnish/Swedish label
  normalizer strips the surface conventions that otherwise make identical
  addresses differ (Swedish trailing ``.``, ``23kap.`` vs ``23luku``, ``1osa.`` vs
  ``1avdelningen``, Roman ``iv`` vs ``IV``, ``#eId`` collision artifacts).

This is the read-only measurement that ``pro_on_fin_swe_dual_support_2026-08-07.md``
§3.5 / §5 (BL-STRUCT-01) prescribe *before* building the Phase-4 Swedish payload
binder: the census (``fi-parallel-source-census``) measured source pairing and
*label-agnostic* topology (201/201 match in its sample); this tool asks whether the
**label-level** universes are bindable — i.e. whether ``fi:act:X/section:5`` maps
to ``sv:act:X/section:5`` by normalized label, or whether binding needs structural
position instead. The output IS the parallel-expression discrepancy ledger.

RELIANCE FRAMING (load-bearing — Source-plane measurement, AGENTS.md §2.10):

* This emits **locators, sha256 hashes, integer counts, and typed terminal
  statuses** — never statute payload text, never a correctness verdict.
* Alignment verdicts are a *discovered structural fact reported inside*; a work
  where fin/swe address universes diverge is a **discrepancy to journal and
  investigate**, not an error this tool fixes. No legal state is minted; the
  normalizer is surface analysis for measurement only and grants **no replay
  authority** (it will be promoted into the Finland frontend profile with a named
  family when Phase-2 production alignment needs it).
* Total accounting (BL-SRC-01 / BL-STRUCT-01): one row per work, every row ends in
  a terminal status, and the per-work partition ``fin = matched + fi_only``,
  ``swe = matched + swe_only`` is checked globally — no address silently drops.
* ``v0`` is **offline-only** (determinism firewall) and compares *original enacted*
  fin/swe expressions (the cleanest apples-to-apples; consolidated PITs follow in
  later phases).
"""
import argparse
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lawvm.corpus_store import resolve_data_path
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.finland.helpers import canonical_structural_label
from lawvm.tools.export_persistence import write_jsonl
from lawvm.tools.fi_parallel_source_census import _bucket_sources, _fingerprint_node

SCHEMA = "fi_parallel_address_align.v0"
KIND = "lawvm.fi.parallel_address_align.v0"
LANGUAGES: tuple[str, ...] = ("fin", "swe")
DEFAULT_ARCHIVE = "finlex.farchive"
DEFAULT_OUT_DIR = resolve_data_path("fi", "evidence")

JSONL_NAME = "fi_parallel_address_align_v0.jsonl"
SUMMARY_NAME = "fi_parallel_address_align_summary_v0.json"

#: Terminal alignment statuses. ``exact`` / ``divergent`` require both languages to
#: parse and share a topology; ``structural_divergent`` is a genuinely different
#: legal-unit skeleton (an extra/missing section or chapter in one expression);
#: ``normalization_collision`` means two distinct raw labels within one expression
#: normalize to the same value (or a label is duplicated) so the address universe is
#: NOT a bijection — it must never be reported ``exact`` (fail closed).
TERMINAL_STATUSES: tuple[str, ...] = (
    "exact",
    "divergent",
    "structural_divergent",
    "normalization_collision",
    "unreadable",
    "fin_original_only",
    "swe_original_only",
    "neither_original",
)

# ---------------------------------------------------------------------------
# Swedish/Finnish label normalizer (surface analysis only — NO replay authority)
# ---------------------------------------------------------------------------

#: Finnish/Swedish legal-unit suffix words that may directly follow an ordinal in a
#: structural label: ``1 luku`` / ``1 kap.`` / ``23luku`` / ``23kap.`` / ``1 osa`` /
#: ``1 avdelningen`` / ``1 liite`` / ``1 bilaga`` / ``1 §``. Longest words first so
#: ``avdelningen`` wins over ``avdelning`` inside the regex alternation.
_ORDINAL_SUFFIX_WORDS = (
    "luku",
    "avdelningen",
    "momentti",
    "avdelning",
    "paragraf",
    "pykälä",
    "pykala",
    "bilaga",
    "liite",
    "osasto",
    "punkt",
    "kohta",
    "kap",
    "mom",
    "osa",
    "del",
    "§",
)
#: Roman ordinals used by part labels in both languages (``i`` / ``IV`` / ``iiiosasto``).
_ROMAN_RE = compile_classifier_regex(
    r"^[ivxlcdm]+$",
    classifier_id="lawvm.fi.parallel_address_align.roman_ordinal",
)

def _strip_language_suffix(s: str) -> str:
    """Strip a trailing Finnish/Swedish legal-unit suffix word from a label.

    ``"1 luku"`` / ``"23kap"`` / ``"I OSA"`` -> ``"1"`` / ``"23"`` / ``"I"``.
    Implemented as an ``endswith`` loop over the suffix vocabulary instead of a
    single lazy-prefix + optional-suffix regex, which the classifier-regex lint
    rejects for a genuine backtracking risk on long non-matching labels (AGENTS.md §2.4).
    A bare suffix word (``"luku"`` alone) is left untouched — same as the old
    regex, which only stripped when a non-empty prefix remained.
    """
    lowered = s.lower()
    for word in _ORDINAL_SUFFIX_WORDS:
        if lowered.endswith(word):
            prefix = s[: -len(word)].rstrip(".,:;§").strip()
            return prefix if prefix else s
    return s


def _normalize_label(label: str, *, kind: str | None = None) -> str:
    """Normalize one raw ``<num>`` label to its cross-language canonical form.

    Handles the surface conventions that make otherwise-identical Finnish and
    Swedish addresses differ (empirically sampled from the finlex corpus):

    * ``section:1.`` (swe) -> ``section:1`` — trailing punctuation stripped;
    * ``chapter:23luku`` / ``chapter:23kap.`` -> ``chapter:23`` — language suffix
      words (with or without a separating space) stripped;
    * ``part:1osa.`` / ``part:1avdelningen`` -> ``part:1`` — ditto;
    * ``part:iosa(16.4.1987/411)`` -> ``part:I`` — a trailing parenthetical
      citation (``(day.month.year/actnum)``) that some consolidated part labels
      carry is stripped before the suffix word, then the Roman ordinal is folded;
    * ``part:iv`` / ``part:IV`` -> ``part:IV`` — Roman ordinals case-folded;
    * ``section:1#chp_1__sec_2`` -> ``section:1`` — the ``#eId`` disambiguation
      artifact appended by ``_iter_addressed_nodes`` for colliding siblings is an
      enumeration artifact, not a legal label, and is stripped for comparison.

    ONE-SIDED + IDEMPOTENT: a pure function of the raw label alone (never the
    sibling expression) with ``normalize(normalize(x)) == normalize(x)``.

    The result is used ONLY for the alignment measurement; it is not a legal label
    and grants no replay authority.
    """
    s = label.strip().split("#", 1)[0].rstrip(".,:;§").strip()
    # Trailing parenthetical citation carried by some consolidated part labels:
    # "I osa (16.4.1987/411)" -> "I osa" -> "I". Anchored on a leading digit so a
    # genuine parenthetical (e.g. an appendix title) is not silently elided.
    # lawvm-regex: owning_parser — bounded trailing parenthetical strip in a label token
    s = re.sub(r"\([0-9][0-9./-]*\)$", "", s).rstrip(".,:;§").strip()
    if not s:
        return s
    if kind in {"chapter", "part"}:
        # Structural comparison uses the same canonical FI waist as replay;
        # this tool must not grow a second LegalAddress grammar.
        s = canonical_structural_label(kind, s)
    else:
        s = _strip_language_suffix(s)
    # lawvm-regex: owning_parser — bounded Roman-ordinal label token (i/iv/...)
    if _ROMAN_RE.match(s) and not any(ch.isdigit() for ch in s):
        s = s.upper()
    return s


def _normalize_path(path: tuple[tuple[str, str], ...]) -> str:
    """Render a ``(kind, label)`` path with each label normalized.

    Normalization runs on the label directly (never by re-parsing a slash-joined
    address string), so labels that legitimately contain ``/`` or ``:`` — e.g. the
    citation-bearing part labels ``I osa (16.4.1987/411)`` seen in consolidated
    PITs — cannot corrupt the segment split.
    """
    out: list[str] = []
    for kind, label in path:
        norm = _normalize_label(label, kind=kind)
        out.append(f"{kind}:{norm}" if norm else f"{kind}:{label}")
    return "/".join(out)


def _iter_addressed_paths(ir_root: Any) -> list[tuple[tuple[str, str], ...]]:
    """Walk ``(kind, label)`` paths exactly like ``export_transition_graph._iter_addressed_nodes``.

    The tuple form is load-bearing: it lets normalization operate on labels without
    parsing the slash-joined address string, which is ambiguous when a label itself
    contains ``/`` (consolidated part labels carry ``(day.month.year/actnum)``).
    Replicates the same ``#eId`` collision disambiguation via ``_unique_child_label``.
    """
    from lawvm.substrate.transition_graph_replay import _unique_child_label

    paths: list[tuple[tuple[str, str], ...]] = []

    def _walk(
        node: Any,
        prefix: tuple[tuple[str, str], ...],
        used: dict[tuple[str, str], int] | None = None,
    ) -> None:
        sibling_uses = used if used is not None else {}
        for child in node.children:
            kind = str(child.kind)
            label = child.label or ""
            if label:
                display = _unique_child_label(child, kind, label, sibling_uses)
                path = prefix + ((kind, display),)
                paths.append(path)
                _walk(child, path)
            else:
                # Unlabeled wrappers are transparent for address scope.  Keep
                # the parent sibling ledger so the alignment universe follows
                # the exporter and cannot hide a duplicate behind a reset.
                _walk(child, prefix, sibling_uses)

    _walk(ir_root, ())
    return paths


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AlignRow:
    """One totally-accounted per-work alignment row (counts/hashes/verdicts; no text)."""

    schema: str
    work_id: str  # engine-canonical year/num, e.g. "2004/301"
    align_status: str  # terminal: TERMINAL_STATUSES
    topology_match: bool | None  # None for non-analyzable rows
    fin_universe_size: int
    swe_universe_size: int
    matched: int  # normalized addresses present in BOTH languages
    fi_only: int  # normalized addresses present only in fin
    swe_only: int  # normalized addresses present only in swe
    collision_fin: int  # normalized addresses duplicated/colliding within fin
    collision_swe: int  # normalized addresses duplicated/colliding within swe
    source_commensurate: bool | None  # FRBRlanguage matches locator lang; None when unanalyzable
    has_supplement_root: bool  # tree carries attachment/supplement components (v0 gap)
    fin_sha: str  # original main.xml sha256 ("" when absent/unread)
    swe_sha: str
    examples: tuple[str, ...]  # prefixed divergence samples ("fi_only:chapter:1/section:9")


@dataclass
class AlignmentAccount:
    """Aggregate BL-STRUCT-01 address-universe account over the work universe."""

    rows: list[AlignRow] = field(default_factory=list)
    works: tuple[str, ...] = ()
    summary: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Neutral per-language analysis (jurisdiction-neutral core load, no FI profile)
# ---------------------------------------------------------------------------


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _neutral_analysis(
    xml_bytes: bytes,
) -> tuple[list[str] | None, list[str] | None, str | None, str | None, bool]:
    """Return ``(raw, normalized, topology, frbr_language, has_supplement_root)``.

    Loads through the shared core (``xml_to_ir_node`` with NO Finland label
    postprocessor or source normalization) so Finnish and Swedish originals are
    processed identically. The address universes are returned as LISTS (not sets)
    so duplicate labels — which ``_iter_addressed_nodes`` disambiguates with
    ``#eId`` suffixes — survive for the collision check; the normalized list is
    what the fail-closed ``normalization_collision`` verdict consumes.

    ``frbr_language`` is the embedded ``FRBRlanguage`` (used for source-pair
    commensurability); ``has_supplement_root`` records whether the tree carries
    non-body components (``attachment``/``supplement``) that the body-only
    comparison does not cover — a quantified, documented v0 gap. Each component
    is ``None`` on an unreadable tree (becomes a typed ``unreadable`` row —
    never a crash).
    """
    import lxml.etree as etree

    from lawvm.xml_ingest import xml_to_ir_node
    from lawvm.finland.ingest_continuation_veto import fi_numbered_item_continuation_veto

    try:
        tree = etree.fromstring(xml_bytes)
    except etree.XMLSyntaxError:
        return None, None, None, None, False
    has_supplement = any(_local_name(el.tag) in ("attachment", "supplement") for el in tree.iter())
    frbr: str | None = None
    frbr_el = tree.find(".//{*}FRBRlanguage")
    if frbr_el is not None:
        frbr = frbr_el.get("language")
    body_el = tree.find(".//{*}body")
    if body_el is None:
        body_el = tree
    ir = xml_to_ir_node(body_el, label_postprocessor=None, continuation_veto=fi_numbered_item_continuation_veto)
    raw: list[str] = []
    normalized: list[str] = []
    for path in _iter_addressed_paths(ir):
        raw.append("/".join(f"{kind}:{label}" for kind, label in path))
        normalized.append(_normalize_path(path))
    return raw, normalized, _fingerprint_node(ir), frbr, has_supplement


def _normalized_collisions(normalized: list[str]) -> set[str]:
    """Addresses that appear more than once in one expression after normalization.

    Either two distinct raw labels collapsed to the same value, or a label is
    genuinely duplicated — in both cases the (raw → normalized) map is not
    invertible, so the work can never be an ``exact`` bijection.
    """
    counts = Counter(normalized)
    return {addr for addr, count in counts.items() if count > 1}


def _compare_pair(
    fin_norm: list[str],
    fin_topo: str | None,
    swe_norm: list[str],
    swe_topo: str | None,
) -> tuple[str, bool | None, int, int, int, set[str], set[str]]:
    """Symmetric fin/swe structural comparison.

    Returns ``(status, topology_match, matched, fi_only, swe_only,
    collision_fin, collision_swe)``. ``status`` precedence: structural divergence
    (the more severe structural fact) > normalization collision > divergent > exact.

    SYMMETRY (BL-SYM-01): swapping the arguments leaves ``status``/``matched``
    unchanged and swaps ``fi_only`` <-> ``swe_only`` (and the collision sets).
    Finnish is not the hidden oracle.
    """
    fin_set = set(fin_norm)
    swe_set = set(swe_norm)
    collision_fin = _normalized_collisions(fin_norm)
    collision_swe = _normalized_collisions(swe_norm)
    topology_match = fin_topo == swe_topo
    matched = len(fin_set & swe_set)
    fi_only = len(fin_set - swe_set)
    swe_only = len(swe_set - fin_set)
    if not topology_match:
        status = "structural_divergent"
    elif collision_fin or collision_swe:
        status = "normalization_collision"
    elif fin_set == swe_set:
        status = "exact"
    else:
        status = "divergent"
    return status, topology_match, matched, fi_only, swe_only, collision_fin, collision_swe


def _source_commensurability(fin_frbr: str | None, swe_frbr: str | None) -> bool | None:
    """Tri-state source-pair commensurability.

    ``True`` = both embedded ``FRBRlanguage`` values are present and match the
    locator language (fin/swe). ``False`` = at least one is present and wrong
    (a source-pair anomaly). ``None`` = unverifiable (FRBRlanguage absent).
    """
    if fin_frbr is None or swe_frbr is None:
        return None
    return fin_frbr == "fin" and swe_frbr == "swe"


def _sha16(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def _era(sid: str) -> str:
    return "modern" if int(sid.split("/", 1)[0]) >= 2000 else "historical"


def assess(
    archive: Any,
    *,
    limit: int | None = None,
    works: list[str] | None = None,
) -> AlignmentAccount:
    """Run the BL-STRUCT-01 address-universe alignment account over a read-only archive.

    ``works`` (optional) restricts the account to a caller-selected work subset
    (used by the corpus-gated smoke test to target both-originals works without
    paying for the full 92k-work enumeration); ``limit`` additionally truncates
    whichever universe is in effect.
    """
    buckets = _bucket_sources(archive)
    if works is None:
        works = sorted(buckets.work_universe())
    if limit is not None:
        works = list(works)[:limit]

    rows: list[AlignRow] = []
    status_counts = Counter()
    era_status: dict[str, Counter] = {"modern": Counter(), "historical": Counter()}
    commensurate_counts: Counter = Counter()
    supplement_count = 0
    divergence_examples: list[dict[str, Any]] = []
    structural_examples: list[dict[str, Any]] = []

    for sid in works:
        fin_present = sid in buckets.originals["fin"]
        swe_present = sid in buckets.originals["swe"]
        era = _era(sid)

        if not fin_present and not swe_present:
            status = "neither_original"
            status_counts[status] += 1
            era_status[era][status] += 1
            rows.append(
                AlignRow(
                    schema=SCHEMA, work_id=sid, align_status=status, topology_match=None,
                    fin_universe_size=0, swe_universe_size=0, matched=0, fi_only=0, swe_only=0,
                    collision_fin=0, collision_swe=0, source_commensurate=None,
                    has_supplement_root=False,
                    fin_sha="", swe_sha="", examples=(),
                )
            )
            continue
        if fin_present and not swe_present:
            status = "fin_original_only"
        elif swe_present and not fin_present:
            status = "swe_original_only"
        else:
            status = "both_original"  # placeholder; refined below

        if status != "both_original":
            status_counts[status] += 1
            era_status[era][status] += 1
            rows.append(
                AlignRow(
                    schema=SCHEMA, work_id=sid, align_status=status, topology_match=None,
                    fin_universe_size=0, swe_universe_size=0, matched=0, fi_only=0, swe_only=0,
                    collision_fin=0, collision_swe=0, source_commensurate=None,
                    has_supplement_root=False,
                    fin_sha=_sha16(archive.get(f"finlex://sd/{sid}/fin/main.xml")) if fin_present else "",
                    swe_sha=_sha16(archive.get(f"finlex://sd/{sid}/swe/main.xml")) if swe_present else "",
                    examples=(),
                )
            )
            continue

        fin_raw, fin_norm, fin_topo, fin_frbr, fin_sup = _neutral_analysis(
            archive.get(f"finlex://sd/{sid}/fin/main.xml")
        )
        swe_raw, swe_norm, swe_topo, swe_frbr, swe_sup = _neutral_analysis(
            archive.get(f"finlex://sd/{sid}/swe/main.xml")
        )
        fin_sha = _sha16(archive.get(f"finlex://sd/{sid}/fin/main.xml"))
        swe_sha = _sha16(archive.get(f"finlex://sd/{sid}/swe/main.xml"))

        if fin_norm is None or swe_norm is None:
            status = "unreadable"
            topology_match = None
            matched = fi_only = swe_only = 0
            collision_fin: set[str] = set()
            collision_swe: set[str] = set()
            examples: tuple[str, ...] = ()
            fi_only_sample: tuple[str, ...] = ()
            swe_only_sample: tuple[str, ...] = ()
        else:
            status, topology_match, matched, fi_only, swe_only, collision_fin, collision_swe = (
                _compare_pair(fin_norm, fin_topo, swe_norm, swe_topo)
            )
            fin_set = set(fin_norm)
            swe_set = set(swe_norm)
            examples = _row_examples(sid, fin_set, swe_set)
            fi_only_sample = tuple(sorted(fin_set - swe_set)[:8])
            swe_only_sample = tuple(sorted(swe_set - fin_set)[:8])

        source_commensurate = (
            None
            if fin_norm is None or swe_norm is None
            else _source_commensurability(fin_frbr, swe_frbr)
        )
        has_supplement = fin_sup or swe_sup
        if fin_norm is not None and swe_norm is not None:
            commensurate_counts[source_commensurate] += 1
        if has_supplement:
            supplement_count += 1

        status_counts[status] += 1
        era_status[era][status] += 1
        rows.append(
            AlignRow(
                schema=SCHEMA, work_id=sid, align_status=status, topology_match=topology_match,
                fin_universe_size=len(set(fin_norm)) if fin_norm is not None else 0,
                swe_universe_size=len(set(swe_norm)) if swe_norm is not None else 0,
                matched=matched, fi_only=fi_only, swe_only=swe_only,
                collision_fin=len(collision_fin), collision_swe=len(collision_swe),
                source_commensurate=source_commensurate,
                has_supplement_root=has_supplement,
                fin_sha=fin_sha, swe_sha=swe_sha, examples=examples,
            )
        )
        if status == "divergent" and len(divergence_examples) < 15:
            divergence_examples.append(
                {
                    "work_id": sid,
                    "era": era,
                    "fi_only": list(fi_only_sample),
                    "swe_only": list(swe_only_sample),
                }
            )
        elif status == "structural_divergent" and len(structural_examples) < 15:
            structural_examples.append(
                {
                    "work_id": sid,
                    "era": era,
                    "fi_only": list(fi_only_sample),
                    "swe_only": list(swe_only_sample),
                }
            )

    summary = _build_summary(
        works=works,
        status_counts=status_counts,
        era_status=era_status,
        commensurate_counts=commensurate_counts,
        supplement_count=supplement_count,
        divergence_examples=divergence_examples,
        structural_examples=structural_examples,
    )
    return AlignmentAccount(rows=rows, works=tuple(works), summary=summary)


def _row_examples(
    sid: str, fin_norm: set[str], swe_norm: set[str]
) -> tuple[str, ...]:
    fi_only = sorted(fin_norm - swe_norm)[:4]
    swe_only = sorted(swe_norm - fin_norm)[:4]
    return tuple(
        [f"fi_only:{a}" for a in fi_only] + [f"swe_only:{a}" for a in swe_only]
    )


# ---------------------------------------------------------------------------
# Summary + partition arithmetic
# ---------------------------------------------------------------------------


def _build_summary(
    *,
    works: list[str],
    status_counts: Counter,
    era_status: dict[str, Counter],
    commensurate_counts: Counter,
    supplement_count: int,
    divergence_examples: list[dict[str, Any]],
    structural_examples: list[dict[str, Any]],
) -> dict[str, Any]:
    analyzable = (
        status_counts["exact"]
        + status_counts["divergent"]
        + status_counts["structural_divergent"]
        + status_counts["normalization_collision"]
    )
    topology_matching = status_counts["exact"] + status_counts["divergent"] + status_counts["normalization_collision"]
    exact_rate = status_counts["exact"] / analyzable if analyzable else 0.0
    label_binding = (
        status_counts["exact"] / topology_matching if topology_matching else 0.0
    )
    # Zero-fill every terminal status so the summary schema is stable even when a
    # status never occurs (e.g. the full corpus has zero structural divergences).
    statuses = {status: status_counts.get(status, 0) for status in TERMINAL_STATUSES}
    by_era = {
        era: {status: counts.get(status, 0) for status in TERMINAL_STATUSES}
        for era, counts in sorted(era_status.items())
    }
    return {
        "schema": SCHEMA,
        "kind": KIND,
        "generated_from": f"{DEFAULT_ARCHIVE} (offline cache; v0)",
        "work_count": len(works),
        "row_count": sum(status_counts.values()),
        "statuses": statuses,
        "by_era": by_era,
        "rates": {
            "exact_of_analyzable": round(exact_rate, 4),
            "label_binding_compatible_of_topology_matching": round(label_binding, 4),
            "note": (
                "label_binding_compatible = exact/(exact+divergent+normalization_collision): the "
                "share of topology-identical works whose normalized label universes also match "
                "with no collision — the direct FI->SV label-binding rate a Phase-4 payload "
                "binder could use. Address-level coverage is reported separately."
            ),
        },
        "address_coverage": {
            "note": "matched/total per language over ALL analyzable rows (candidate-generation view).",
            "fin_matched_fraction": "computed by emitter from rows",
            "swe_matched_fraction": "computed by emitter from rows",
        },
        "source_commensurability": {
            "note": "FRBRlanguage must be present and match the locator language for a pair to be commensurate.",
            "commensurate": commensurate_counts[True],
            "mismatched": commensurate_counts[False],
            "unverifiable": commensurate_counts[None],
        },
        "supplement_root_gap": {
            "note": "works whose tree carries attachment/supplement components outside the compared body (v0 scope gap).",
            "works_with_supplement_root": supplement_count,
        },
        "partition_check": {
            "note": "BL-STRUCT-01: for every analyzable work, fin = matched + fi_only and swe = matched + swe_only; computed by the emitter.",
        },
        "divergence_examples": divergence_examples,
        "structural_divergence_examples": structural_examples,
        "known_gaps": [
            "v0 is offline-only and compares ORIGINAL enacted fin/swe expressions (not consolidated PITs).",
            "v0 compares the BODY-root label path only: facet, duplicate-label ordinals and non-body supplement roots are NOT compared (quantified in supplement_root_gap).",
            "The normalizer is one-sided and idempotent (tested), but per-label normalization witnesses (rule id + source address) are deferred to the production label-normalization family in the Finland frontend.",
            "Amendment-act leading-clause/payload alignment (the Phase-4 binding problem) is not measured here.",
            "Addresses are compared as normalized sets; within-work ordinal ordering/renumber parity is not checked.",
        ],
    }


def _aggregate_partition(rows: list[AlignRow]) -> dict[str, Any]:
    """Global partition arithmetic over all analyzable rows (BL-STRUCT-01)."""
    fin_total = sum(r.fin_universe_size for r in rows)
    swe_total = sum(r.swe_universe_size for r in rows)
    matched_total = sum(r.matched for r in rows)
    fi_only_total = sum(r.fi_only for r in rows)
    swe_only_total = sum(r.swe_only for r in rows)
    return {
        "fin_universe_total": fin_total,
        "swe_universe_total": swe_total,
        "matched_total": matched_total,
        "fi_only_total": fi_only_total,
        "swe_only_total": swe_only_total,
        "fin_matched_fraction": round(matched_total / fin_total, 4) if fin_total else 0.0,
        "swe_matched_fraction": round(matched_total / swe_total, 4) if swe_total else 0.0,
        "partition_holds": fin_total == matched_total + fi_only_total
        and swe_total == matched_total + swe_only_total,
    }


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def _row_to_dict(row: AlignRow) -> dict[str, Any]:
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
        "source_commensurate": row.source_commensurate,
        "has_supplement_root": row.has_supplement_root,
        "fin_sha": row.fin_sha,
        "swe_sha": row.swe_sha,
        "examples": list(row.examples),
    }


def _emit(account: AlignmentAccount, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / JSONL_NAME
    summary_path = out_dir / SUMMARY_NAME
    summary = dict(account.summary)
    pc = _aggregate_partition(account.rows)
    summary["partition_check"] = pc
    summary["address_coverage"] = {
        "note": "matched/total per language over ALL analyzable rows (candidate-generation view).",
        "fin_matched_fraction": pc["fin_matched_fraction"],
        "swe_matched_fraction": pc["swe_matched_fraction"],
    }
    rows = [_row_to_dict(r) for r in account.rows]
    write_jsonl(jsonl_path, rows)
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2, sort_keys=True)
    return jsonl_path, summary_path


def alignment_headline(account: AlignmentAccount) -> str:
    s = account.summary
    st = s["statuses"]
    rates = s["rates"]
    pc = _aggregate_partition(account.rows)
    cm = s["source_commensurability"]
    lines = [
        "FI↔SV address-universe alignment account (BL-STRUCT-01, offline v0)",
        "  Source-plane measurement: verdicts + counts + hashes. NOT a correctness claim.",
        f"  works: {s['work_count']}   rows: {s['row_count']}",
        "  per-work alignment (terminal statuses):",
        f"    exact: {st['exact']}   divergent: {st['divergent']}   structural_divergent: {st['structural_divergent']}",
        f"    normalization_collision: {st['normalization_collision']}   unreadable: {st['unreadable']}",
        f"    fin-only work: {st['fin_original_only']}   swe-only work: {st['swe_original_only']}   "
        f"neither-original work: {st['neither_original']}",
        "  rates:",
        f"    exact of analyzable: {rates['exact_of_analyzable']}",
        f"    label-binding-compatible of topology-matching: {rates['label_binding_compatible_of_topology_matching']}",
        "  address coverage (matched/total):",
        f"    fin: {pc['fin_matched_fraction']}   swe: {pc['swe_matched_fraction']}",
        f"    Finnish-only addresses: {pc['fi_only_total']}   Swedish-only addresses: {pc['swe_only_total']}",
        "  source commensurability (FRBRlanguage == locator lang):",
        f"    commensurate: {cm['commensurate']}   mismatched: {cm['mismatched']}",
        f"  supplement/attachment root gap: {s['supplement_root_gap']['works_with_supplement_root']} works",
        "  by era:",
        f"    modern (>=2000):  {s['by_era']['modern']}",
        f"    historical (<2000): {s['by_era']['historical']}",
        "  BL-STRUCT-01 partition:",
        f"    fin={pc['fin_universe_total']} swe={pc['swe_universe_total']} matched={pc['matched_total']} "
        f"fi_only={pc['fi_only_total']} swe_only={pc['swe_only_total']} holds={pc['partition_holds']}",
        f"  divergence examples: {len(s['divergence_examples'])}   "
        f"structural examples: {len(s['structural_divergence_examples'])} (see summary json)",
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
    emit_json = bool(getattr(args, "json", False))

    archive, _path, _rule = open_corpus_archive(archive_name)
    try:
        account = assess(archive, limit=limit)
    finally:
        archive.close()

    jsonl_path, summary_path = _emit(account, out_dir)
    if emit_json:
        summary = dict(account.summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(alignment_headline(account))
    print(f"  wrote {len(account.rows)} alignment rows → {jsonl_path}")
    print(f"  wrote summary                  → {summary_path}")
    return 0
