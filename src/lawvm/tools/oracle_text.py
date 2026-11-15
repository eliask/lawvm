"""lawvm oracle-text — fetch oracle consolidated section text at a specific version.

Reads the Finnish consolidated oracle XML (sd-cons) from the archive at either
the current selected oracle version or at the version pinned to a specific
amendment, and prints the section text with optional subsection breakdown.

This covers the gap where farchive cat + hand-rolled regex was the only way to
inspect oracle section text at a specific consolidated version snapshot.

Usage:
    lawvm oracle-text 2017/530 --section section:2
    lawvm oracle-text 2017/530 --section section:2 --at-amendment 2020/959
    lawvm oracle-text 2017/530 --section section:2 --subsections
    lawvm oracle-text 2017/530 --section section:2 --at-amendment 2020/959 --json
    lawvm oracle-text 2017/530                          # list all section labels
"""

import datetime
import importlib
import json
import os
import re
import sys
from typing import Any

from lawvm.core.regex_safety import compile_classifier_regex

importlib.import_module("lawvm.finland.section_resolver")

# Once-per-process gate for Task-N discovery hint (stateless: no files, no session state).
_HINT_EMITTED: bool = False

# Snapshots older than this many years trigger the coverage caveat on stderr.
# Uses the cutoff date of the last-included amendment in the ingested oracle chain.
_STALE_SNAPSHOT_YEARS = 2

# The section number in a missed address. ``chapter:7/section:127`` is 127,
# not the chapter. ``sec_127`` and ``127 §`` use that same section number.
_NEARBY_SECTION_LABEL_RE = compile_classifier_regex(
    r"(?:section:|sec_)(\d{1,6})", re.IGNORECASE, classifier_id="oracle_text_nearby_section_label"
)
# Raw: the safety lint rejects the two whitespace runs around the optional
# letter. This is a bounded locator over a short CLI section filter that only
# ranks teaching-error suggestions, not a classifier over legal prose.
_NEARBY_SECTION_MARK_RE = re.compile(r"(\d{1,6})\s*[A-Za-z]?\s*§")
_NEARBY_NUMBER_RE = compile_classifier_regex(r"\d{1,6}", classifier_id="oracle_text_nearby_number")

def _amendment_id_to_version_tag(amendment_id: str) -> str:
    """Convert '2020/959' → '20200959' (YYYY + zero-padded 4-digit number)."""
    year, num = amendment_id.strip().split("/")
    return f"{year}{int(num):04d}"


def _el_to_text(el: Any) -> str:
    """Extract plain text from an lxml element."""
    from lxml import etree
    raw = etree.tostring(el, method="text", encoding="unicode")
    return re.sub(r"\s+", " ", raw).strip()


# --- Temporal labeling (opt-in, presentation-only) -------------------------
#
# Finlex consolidated (sd-cons) XML structurally marks amendment versions and
# editorial notes inside a <section>.  The default flattened `full_text` mixes
# in-force, soon-to-be-superseded, and future-in-force wording into one blob,
# which is ambiguous for a reader.  The `--temporal-labels` flag walks the
# section's direct children and emits labeled spans using ONLY structural
# signals already present in the source XML:
#
#   • <subsection finlex:originalVersion="@YYYYNNNN"
#                 finlex:originalVersionLabel="D.M.YYYY/NNN"> — a version-pinned
#     amended/added provision.  Whether it is already IN FORCE or ENTERS FORCE
#     in the future is decided by the "tulee voimaan <date>" date carried in the
#     adjacent editorial note (compared to today).
#   • <hcontainer name="noteAuthorial" finlex:outline="huomautus"> — an editorial
#     note (e.g. "L:lla 269/2026 muutettu 1 momentti tulee voimaan 1.6.2026.
#     Aiempi sanamuoto kuuluu:").
#   • a bare <subsection> (no version attrs) IMMEDIATELY following a note whose
#     text contains "Aiempi sanamuoto kuuluu" — the SUPERSEDED prior wording.
#
# This mirrors the structural model already used by
# tools/section_keys.py (_strip_inline_prior_wording_sibling /
# _is_oracle_version_shadow_section).  It is presentation-only: the default
# `full_text` output is untouched.

_FINLEX_NS = "http://data.finlex.fi/schema/finlex"
_FINLEX_ORIG_VERSION_ATTR = f"{{{_FINLEX_NS}}}originalVersion"
_FINLEX_ORIG_VERSION_LABEL_ATTR = f"{{{_FINLEX_NS}}}originalVersionLabel"
_AIEMPI_SANAMUOTO_RE = compile_classifier_regex(
    r"\bAiempi sanamuoto kuuluu\b",
    re.IGNORECASE,
    classifier_id="tools.oracle_text.AIEMPI_SANAMUOTO_RE",
    enable_prefilter=True,
)
# The entering-into-force date carried by the note. Finlex uses both the future
# form ("tulee voimaan 1.6.2026") and the past form ("tuli voimaan 1.1.2017")
# depending on when the consolidated snapshot was produced relative to that date.
_TULEE_VOIMAAN_DATE_RE = compile_classifier_regex(
    r"tul(?:ee|i) voimaan\s+(\d{1,2})\.(\d{1,2})\.(\d{4})",
    re.IGNORECASE,
    classifier_id="tools.oracle_text.TULEE_VOIMAAN_DATE_RE",
    enable_prefilter=True,
)
# A repeal-marker is editorial prose Finlex sometimes places directly in a
# <subsection>/<content> (NOT wrapped in <hcontainer name="noteAuthorial">) when
# a provision/momentti has been repealed: e.g.
#   "11 § on kumottu L:lla 5.12.2025/1159, joka tulee voimaan 1.5.2026.
#    Aiempi sanamuoto kuuluu:"  or
#   "4 momentti on kumottu L:lla 22.5.2026/380, joka tulee voimaan 1.7.2026."
# This is editorial metadata, never in-force legal text, so it must be labeled
# NOTE (and date-gated by its commencement), not CURRENT — otherwise oracle-L1
# leaks the marker prose as if it were current law.
# Discriminator vs substantive prose that merely mentions a repeal: a marker
# says "on kumottu L:lla <D.M.YYYY/NNN>" near the START of the span (optionally
# led by the repealed unit reference "N §" / "N momentti" / "tämä pykälä"), and
# the repealing act citation always carries a date. Substantive text instead
# says "on kumottu lailla / hallinto-oikeudessa / ..." mid-sentence, without a
# dated "L:lla D.M.YYYY/NNN" citation, so it does not match.
_REPEAL_MARKER_RE = re.compile(
    r"^\s*(?:\d+\s*(?:[a-zäöå])?\s*(?:§|moment(?:ti|tti))"
    r"|t[äa]m[äa]\s+(?:pykälä|laki|momentti))?"
    r"\s*.{0,40}?\bon\s+kumott[ua]\s+L:lla\s+\d{1,2}\.\d{1,2}\.\d{4}\s*/\s*\d+",
    re.IGNORECASE,
)


def _is_repeal_marker_text(text: str) -> bool:
    return bool(_REPEAL_MARKER_RE.search(text or ""))


def _local_tag(el: Any) -> str:
    from lxml import etree
    return etree.QName(el).localname


def _is_authorial_note(el: Any) -> bool:
    return _local_tag(el) == "hcontainer" and el.get("name") == "noteAuthorial"


def _note_introduces_prior_wording(note_el: Any) -> bool:
    return bool(_AIEMPI_SANAMUOTO_RE.search(_el_to_text(note_el)))


def _note_enters_force_date(note_el: Any) -> datetime.date | None:
    """Parse 'tulee voimaan D.M.YYYY' from a note, or None if absent/unparseable."""
    m = _TULEE_VOIMAAN_DATE_RE.search(_el_to_text(note_el))
    if not m:
        return None
    day, month, year = (int(g) for g in m.groups())
    try:
        return datetime.date(year, month, day)
    except ValueError:
        return None


def build_temporal_spans(
    section_el: Any, today: datetime.date | None = None
) -> list[dict[str, Any]]:
    """Walk a section's direct children → ordered, labeled temporal spans.

    Each span is a dict with keys:
      - label:   one of "IN_FORCE", "ENTERS_FORCE", "SUPERSEDED", "NOTE",
                 "CURRENT" (a bare in-force subsection with no temporal marker).
      - text:    the flattened text of the span.
      - version: finlex:originalVersionLabel for versioned subsections, else "".
      - enters_force_date: ISO date string for ENTERS_FORCE spans, else None.

    Structural-only: no semantic interpretation beyond the markers Finlex
    already encodes.  The most-recent note's "tulee voimaan" date is carried
    forward to label the version-pinned subsection that the note refers to.
    """
    if today is None:
        today = datetime.date.today()

    spans: list[dict[str, Any]] = []
    children = list(section_el)
    # In Finlex sd-cons, the editorial note ("... tulee voimaan <date>. Aiempi
    # sanamuoto kuuluu:") is placed AFTER the version-pinned subsection it
    # refers to and BEFORE the prior-wording subsection it introduces.  So a
    # versioned subsection's in-force/future status comes from the note that
    # immediately FOLLOWS it, while a SUPERSEDED bare subsection comes from the
    # note that immediately PRECEDES it.
    prior_wording_armed = False  # set by the immediately-preceding note
    # The commencement date of the note that armed prior_wording. When that date
    # is in the FUTURE (a not-yet-commenced change/repeal), the "prior wording"
    # is still the IN-FORCE law and must NOT be dropped as SUPERSEDED; only once
    # the change commences (date ≤ today) does the prior wording become
    # superseded. None means "treat as already commenced" (legacy behavior for
    # notes without a parseable date).
    prior_wording_arm_date: datetime.date | None = None
    # For ADDED ("lisätty N momentti tulee voimaan <date>") provisions the
    # controlling note PRECEDES the new subsection (there is no prior wording to
    # show afterwards), unlike CHANGED ("muutettu ... Aiempi sanamuoto kuuluu:")
    # provisions where it follows. Carry the most recent preceding note date as a
    # fallback so an added momentti is also correctly date-gated before/after its
    # commencement.
    pending_preceding_note_date: datetime.date | None = None

    def _following_note_enters_force(idx: int) -> datetime.date | None:
        """Date from the next authorial note before the next subsection, if any."""
        for j in range(idx + 1, len(children)):
            nxt = children[j]
            ntag = _local_tag(nxt)
            if _is_authorial_note(nxt):
                return _note_enters_force_date(nxt)
            if ntag == "subsection":
                break
        return None

    for i, child in enumerate(children):
        tag = _local_tag(child)
        if tag in ("num", "heading"):
            continue

        if _is_authorial_note(child):
            enters = _note_enters_force_date(child)
            spans.append(
                {
                    "label": "NOTE",
                    "text": _el_to_text(child),
                    "version": "",
                    "enters_force_date": enters.isoformat() if enters else None,
                }
            )
            prior_wording_armed = _note_introduces_prior_wording(child)
            prior_wording_arm_date = enters if prior_wording_armed else None
            # A note that does NOT introduce prior wording (e.g. "lisätty N
            # momentti tulee voimaan <date>") controls the FOLLOWING added
            # subsection; remember its date as the preceding-note fallback.
            pending_preceding_note_date = (
                enters if not prior_wording_armed else None
            )
            continue

        if tag == "subsection":
            version_label = child.get(_FINLEX_ORIG_VERSION_LABEL_ATTR) or ""
            has_version = bool(
                child.get(_FINLEX_ORIG_VERSION_ATTR) or version_label
            )
            text = _el_to_text(child)

            if not has_version and _is_repeal_marker_text(text):
                # A repeal-marker placed directly in a <subsection> (no
                # noteAuthorial wrapper). Treat it as an editorial NOTE — never
                # in-force law — and date-gate it by its commencement. If it ends
                # with "Aiempi sanamuoto kuuluu:", arm the following bare
                # subsection as the SUPERSEDED prior wording (still in force until
                # the repeal commences).
                enters = _note_enters_force_date(child)
                spans.append(
                    {
                        "label": "NOTE",
                        "text": text,
                        "version": "",
                        "enters_force_date": enters.isoformat() if enters else None,
                    }
                )
                prior_wording_armed = bool(_AIEMPI_SANAMUOTO_RE.search(text))
                prior_wording_arm_date = enters if prior_wording_armed else None
                pending_preceding_note_date = enters if not prior_wording_armed else None
                continue

            if not has_version and prior_wording_armed:
                # Bare subsection right after an "Aiempi sanamuoto kuuluu:" note.
                # If the arming change/repeal has NOT yet commenced (future date),
                # this "prior wording" is still the IN-FORCE law — keep it as
                # IN_FORCE and carry the commencement date so date-aware consumers
                # can drop it once the change takes effect. Only a past-commenced
                # (or undated) change makes the prior wording SUPERSEDED.
                if prior_wording_arm_date is not None and prior_wording_arm_date > today:
                    spans.append(
                        {
                            "label": "IN_FORCE",
                            "text": text,
                            "version": "",
                            "enters_force_date": None,
                        }
                    )
                else:
                    spans.append(
                        {
                            "label": "SUPERSEDED",
                            "text": text,
                            "version": "",
                            "enters_force_date": None,
                        }
                    )
                # The prior wording is a single subsection; disarm afterwards.
                prior_wording_armed = False
                prior_wording_arm_date = None
                continue

            if has_version:
                # In force vs future depends on the controlling note's date.
                # For a CHANGED momentti that note FOLLOWS the subsection; for an
                # ADDED momentti it PRECEDES it. Prefer the following note (the
                # canonical changed-provision shape), else fall back to the most
                # recent preceding non-prior-wording note.
                enters_force = _following_note_enters_force(i)
                if enters_force is None:
                    enters_force = pending_preceding_note_date
                if enters_force is not None and enters_force > today:
                    label = "ENTERS_FORCE"
                else:
                    label = "IN_FORCE"
                spans.append(
                    {
                        "label": label,
                        "text": text,
                        "version": version_label,
                        "enters_force_date": (
                            enters_force.isoformat()
                            if (label == "ENTERS_FORCE" and enters_force)
                            else None
                        ),
                    }
                )
            else:
                # Bare, in-force subsection with no temporal annotation.
                spans.append(
                    {
                        "label": "CURRENT",
                        "text": text,
                        "version": "",
                        "enters_force_date": None,
                    }
                )
            # A versioned/current subsection consumes any pending note context.
            prior_wording_armed = False
            prior_wording_arm_date = None
            pending_preceding_note_date = None
            continue

        # Any other child (rare): a <content>/<p> directly under <section>.
        other_text = _el_to_text(child)
        if _is_repeal_marker_text(other_text):
            # Section-level future-repeal overlay carried as bare content rather
            # than a noteAuthorial. Editorial metadata → NOTE, date-gated; arm
            # prior wording if it introduces "Aiempi sanamuoto kuuluu:".
            enters = _note_enters_force_date(child)
            spans.append(
                {
                    "label": "NOTE",
                    "text": other_text,
                    "version": "",
                    "enters_force_date": enters.isoformat() if enters else None,
                }
            )
            prior_wording_armed = bool(_AIEMPI_SANAMUOTO_RE.search(other_text))
            prior_wording_arm_date = enters if prior_wording_armed else None
            pending_preceding_note_date = enters if not prior_wording_armed else None
            continue
        # Otherwise pass through unlabeled as CURRENT.
        spans.append(
            {
                "label": "CURRENT",
                "text": other_text,
                "version": "",
                "enters_force_date": None,
            }
        )

    return spans


def _section_has_temporal_markers(spans: list[dict[str, Any]]) -> bool:
    """True if any span carries a temporal label beyond plain CURRENT text."""
    return any(s["label"] in ("IN_FORCE", "ENTERS_FORCE", "SUPERSEDED", "NOTE") for s in spans)


def load_oracle_section(
    statute_id: str,
    section_filter: str,
    at_amendment: str = "",
    lang: str = "fin",
) -> dict[str, Any]:
    """Load one consolidated oracle section element + provenance metadata.

    Reusable seam for the ``reconcile`` verb: it needs the raw section element so
    it can compute date-aware temporal spans (``build_temporal_spans(el, today=D)``)
    rather than the today-relative spans baked into ``build_oracle_text_bundle``.

    Returns a dict with keys:
      - found:        bool
      - section_el:   lxml element or None
      - locator:      consolidated oracle locator string
      - oracle_cutoff_date / oracle_version_amendment_id: provenance
      - error:        present only when found is False
    """
    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.consolidated_artifacts import build_consolidated_main_locator
    from lawvm.finland.corpus import get_consolidated_oracle_context
    from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
    from lxml import etree

    cs = get_corpus()
    oracle_cutoff_date: datetime.date | None = None
    oracle_version_amendment_id_resolved: str = ""

    if at_amendment:
        version_tag = _amendment_id_to_version_tag(at_amendment)
        locator = build_consolidated_main_locator(
            sid=statute_id, lang=lang, version_tag=version_tag
        )
    else:
        selector = ConsolidatedArtifactSelector.latest_cached_editorial()
        ctx = get_consolidated_oracle_context(statute_id, corpus=cs, selector=selector)
        locator = ctx.locator
        oracle_cutoff_date = ctx.cutoff_date
        oracle_version_amendment_id_resolved = ctx.oracle_version_amendment_id

    base = {
        "statute_id": statute_id,
        "locator": locator,
        "oracle_cutoff_date": (
            oracle_cutoff_date.isoformat() if oracle_cutoff_date else None
        ),
        "oracle_version_amendment_id": oracle_version_amendment_id_resolved or None,
    }

    oracle_bytes = cs.read_locator(locator)
    if oracle_bytes is None:
        return {**base, "found": False, "section_el": None,
                "error": f"oracle not found in archive: {locator!r}"}

    oracle_root = etree.fromstring(oracle_bytes)
    section_el = _find_section_el(oracle_root, section_filter)
    if section_el is None:
        return {**base, "found": False, "section_el": None,
                "error": f"section {section_filter!r} not found at this oracle version"}

    return {**base, "found": True, "section_el": section_el}


def _normalize_section_label(label: str) -> str:
    return re.sub(r"[\s§.*]", "", label).lower()


def _compact_section_label(label: str) -> str:
    return re.sub(r"^(\d+)\s+([A-Za-zÄÖÅäöå])$", r"\1\2", label)


def _num_text_to_canonical_selector(num_text: str) -> str:
    """Convert AKN num-text like '7 §' or '14 b §' to compact LawVM selectors."""
    # Strip trailing § (with optional surrounding whitespace) and any trailing dots/spaces
    label = re.sub(r"\s*§\s*$", "", num_text).strip().rstrip(".")
    label = _compact_section_label(label)
    return f"section:{label}" if label else ""


def _find_section_el(oracle_root: Any, section_filter: str) -> Any | None:
    """Delegate to the registered Finnish section resolver.

    The CLI is Finland-only by virtue of its corpus imports; the resolver
    implementation lives in finland/ and the jurisdiction-agnostic locator
    format lives in core/. Kept as a thin wrapper here for test continuity.

    If the input parses as a hierarchical locator, the resolver's verdict
    is authoritative — we do NOT fall through to raw num-text matching,
    because that would silently widen `section:3` to a deeply-nested
    section and `subsection:1` to whatever has `<num>1 §</num>`.

    Additional pre-processing (CLI-edge only, no semantics change):
    - Accept an exact eId match (e.g. 'chp_2__sec_7') directly.
    - Strip one wrapping parenthesis pair so '(7 §)' resolves like '7 §'.
    """
    if not section_filter:
        return None

    # Pre-processing: strip one wrapping paren pair
    stripped = section_filter.strip()
    if stripped.startswith("(") and stripped.endswith(")"):
        stripped = stripped[1:-1].strip()
    else:
        stripped = stripped

    from lawvm.core.locator import get_section_resolver, parse_locator_string
    resolver = get_section_resolver("fi")

    # Accept an exact eId match first (e.g. 'chp_2__sec_7v20221023')
    exact_by_eid = oracle_root.find(f'.//*[@eId="{stripped}"]')
    if exact_by_eid is not None:
        return exact_by_eid

    locator = parse_locator_string(stripped)
    if locator is not None:
        return resolver.resolve(oracle_root, locator)
    return resolver.resolve_raw(oracle_root, stripped)


def _collect_section_info(oracle_root: Any) -> list[dict[str, str]]:
    """Collect (canonical_selector, eid, num_text) for every <section> in the oracle XML.

    Returns list of dicts with keys: canonical, eid, num_text.
    canonical is the compact LawVM selector form, e.g. 'section:7a'.
    """
    items = []
    for sec in oracle_root.findall(".//{*}section"):
        eid = sec.get("eId") or ""
        num_el = sec.find(".//{*}num")
        num_text = (num_el.text or "").strip() if num_el is not None else ""
        canonical = _num_text_to_canonical_selector(num_text) if num_text else ""
        items.append({"canonical": canonical, "eid": eid, "num_text": num_text})
    return items


def _section_el_canonical_selector(section_el: Any) -> str:
    num_el = section_el.find(".//{*}num")
    num_text = (num_el.text or "").strip() if num_el is not None else ""
    return _num_text_to_canonical_selector(num_text) if num_text else ""


def _nearby_target_number(section_filter: str) -> int | None:
    """Return the section number a missed address is asking about.

    ``chapter:7/section:127`` and ``chp_7__sec_127`` ask about 127. The chapter
    number is not the section. A bare ``127 §`` uses the number before the mark.
    """
    labeled = _NEARBY_SECTION_LABEL_RE.search(section_filter)
    if labeled is not None:
        return int(labeled.group(1))
    marked = _NEARBY_SECTION_MARK_RE.search(section_filter)
    if marked is not None:
        return int(marked.group(1))
    numbers = [match.group(0) for match in _NEARBY_NUMBER_RE.finditer(section_filter)]
    if not numbers:
        return None
    return int(numbers[-1])


def _find_nearby_sections(
    section_info: list[dict[str, str]],
    section_filter: str,
    n: int = 4,
) -> list[str]:
    """Return up to n canonical selectors near section_filter (for teaching errors).

    The proximity number is the named section, not an earlier chapter number.
    A filter with no number falls back to the first few sections.
    """
    target_num = _nearby_target_number(section_filter)
    if target_num is not None:
        scored: list[tuple[int, str]] = []
        for info in section_info:
            canon = info["canonical"]
            if not canon:
                continue
            m2 = _NEARBY_NUMBER_RE.search(canon)
            if m2:
                dist = abs(int(m2.group(0)) - target_num)
                scored.append((dist, canon))
        if scored:
            scored.sort(key=lambda x: x[0])
            seen: list[str] = []
            for _, c in scored:
                if c not in seen:
                    seen.append(c)
                if len(seen) >= n:
                    break
            return seen

    # Fallback: return first n canonical selectors
    fallback = []
    for info in section_info:
        c = info["canonical"]
        if c and c not in fallback:
            fallback.append(c)
        if len(fallback) >= n:
            break
    return fallback


def build_oracle_text_bundle(
    statute_id: str,
    section_filter: str = "",
    at_amendment: str = "",
    lang: str = "fin",
    show_subsections: bool = False,
    temporal_labels: bool = False,
) -> dict[str, Any]:
    """Fetch oracle section text from the consolidated archive.

    Parameters
    ----------
    statute_id:
        Statute identifier, e.g. '2017/530'.
    section_filter:
        Section address, e.g. 'section:2'. If empty, lists all section labels.
    at_amendment:
        If given (e.g. '2020/959'), read the oracle at the consolidated version
        pinned to that amendment (version_tag = YYYYNNNN format).
        If empty, use the current selected oracle.
    lang:
        Language code (default 'fin').
    show_subsections:
        If True, include per-subsection text breakdown.
    temporal_labels:
        If True, include a `temporal_spans` breakdown that labels each span of
        the section as IN_FORCE / ENTERS_FORCE / SUPERSEDED / NOTE / CURRENT
        using the structural amendment-version markers in the source XML. The
        default flattened `full_text` is unchanged.
    """
    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.consolidated_artifacts import build_consolidated_main_locator
    from lawvm.finland.corpus import get_consolidated_oracle_context
    from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
    from lxml import etree

    cs = get_corpus()

    # oracle_cutoff_date and oracle_version_amendment_id are populated for the
    # default/latest snapshot path; for --at-amendment they remain None/"" because
    # the user pinned the version deliberately and the coverage caveat does not apply.
    oracle_cutoff_date: datetime.date | None = None
    oracle_version_amendment_id_resolved: str = ""

    if at_amendment:
        version_tag = _amendment_id_to_version_tag(at_amendment)
        locator = build_consolidated_main_locator(
            sid=statute_id, lang=lang, version_tag=version_tag
        )
    else:
        selector = ConsolidatedArtifactSelector.latest_cached_editorial()
        ctx = get_consolidated_oracle_context(statute_id, corpus=cs, selector=selector)
        locator = ctx.locator
        # Reuse the cutoff metadata already resolved by get_consolidated_oracle_context.
        # Source: src/lawvm/finland/corpus.py — ConsolidatedOracleContext.cutoff_date
        # and ConsolidatedOracleContext.oracle_version_amendment_id.
        oracle_cutoff_date = ctx.cutoff_date
        oracle_version_amendment_id_resolved = ctx.oracle_version_amendment_id

    oracle_bytes = cs.read_locator(locator)
    if oracle_bytes is None:
        raise SystemExit(f"oracle not found in archive: {locator!r}")

    oracle_root = etree.fromstring(oracle_bytes)

    # Coverage staleness: snapshot is stale if its cutoff date is more than
    # _STALE_SNAPSHOT_YEARS before today.  Only applies to the default/latest
    # snapshot (not when the caller pinned a version with --at-amendment).
    coverage_possibly_stale = False
    if oracle_cutoff_date is not None and not at_amendment:
        stale_threshold = datetime.date.today().replace(
            year=datetime.date.today().year - _STALE_SNAPSHOT_YEARS
        )
        coverage_possibly_stale = oracle_cutoff_date < stale_threshold

    # Shared coverage fields included in every bundle variant so machine consumers
    # can inspect them without special-casing per path.
    coverage_fields: dict[str, Any] = {
        "oracle_cutoff_date": oracle_cutoff_date.isoformat() if oracle_cutoff_date else None,
        "oracle_version_amendment_id": oracle_version_amendment_id_resolved or None,
        "coverage_possibly_stale": coverage_possibly_stale,
    }

    # No section filter → list all section labels and return
    if not section_filter:
        section_info = _collect_section_info(oracle_root)
        # Print the canonical selector (--section-accepted form) as the primary token,
        # with eId and raw num_text as metadata so a user/agent can copy the token directly.
        labels: list[str] = []
        for info in section_info:
            canon = info["canonical"]
            eid = info["eid"]
            num_text = info["num_text"]
            if canon:
                labels.append(f"{canon}  (eId={eid}, num={num_text})")
            elif eid:
                labels.append(f"(no-num)  (eId={eid})")
            else:
                labels.append(f"(no-num, no-eId)  num={num_text}")
        return {
            "statute_id": statute_id,
            "locator": locator,
            "at_amendment": at_amendment,
            "section_filter": "(none — listing sections)",
            "found": True,
            "section_labels": labels,
            "section_count": len(labels),
            "total_section_count": len(labels),
            "full_text": "",
            "subsections": [],
            **coverage_fields,
        }

    # Count all sections in this oracle (used by Task-N hint gate).
    total_section_count = len(oracle_root.findall(".//{*}section"))

    section_el = _find_section_el(oracle_root, section_filter)

    if section_el is None:
        section_info = _collect_section_info(oracle_root)
        nearby = _find_nearby_sections(section_info, section_filter)
        return {
            "statute_id": statute_id,
            "locator": locator,
            "at_amendment": at_amendment,
            "section_filter": section_filter,
            "found": False,
            "error": f"section {section_filter!r} not found at this oracle version",
            "nearby_sections": nearby,
            "total_section_count": total_section_count,
            "full_text": "",
            "subsections": [],
            **coverage_fields,
        }

    full_text = _el_to_text(section_el)
    resolved_section = _section_el_canonical_selector(section_el) or section_filter
    subsections: list[dict[str, Any]] = []
    if show_subsections:
        for i, ss in enumerate(section_el.findall(".//{*}subsection"), start=1):
            ss_text = _el_to_text(ss)
            hcontainers = ss.findall(".//{*}hcontainer")
            subsections.append({
                "index": i,
                "text": ss_text,
                "text_length": len(ss_text),
                "hcontainer_count": len(hcontainers),
            })

    temporal_spans: list[dict[str, Any]] = []
    section_has_temporal_markers = False
    if temporal_labels:
        temporal_spans = build_temporal_spans(section_el)
        section_has_temporal_markers = _section_has_temporal_markers(temporal_spans)

    return {
        "statute_id": statute_id,
        "locator": locator,
        "at_amendment": at_amendment,
        "section_filter": section_filter,
        "resolved_section": resolved_section,
        "found": True,
        "full_text": full_text,
        "full_text_length": len(full_text),
        "subsection_count": len(section_el.findall(".//{*}subsection")),
        "total_section_count": total_section_count,
        "subsections": subsections,
        "temporal_spans": temporal_spans,
        "section_has_temporal_markers": section_has_temporal_markers,
        **coverage_fields,
    }


def _format_temporal_span(span: dict[str, Any]) -> list[str]:
    """Render one temporal span as labeled, indented lines."""
    label = span.get("label", "")
    version = span.get("version") or ""
    enters = span.get("enters_force_date")
    text = span.get("text", "")

    if label == "IN_FORCE":
        header = f"[IN FORCE{f' — {version}' if version else ''}]"
    elif label == "ENTERS_FORCE":
        date_part = f" {enters}" if enters else ""
        header = f"[ENTERS FORCE{date_part}{f' — {version}' if version else ''}]"
    elif label == "SUPERSEDED":
        header = "[SUPERSEDED (aiempi sanamuoto)]"
    elif label == "NOTE":
        header = "[NOTE (editorial)]"
    else:  # CURRENT
        header = "[CURRENT]"

    return [f"  {header}", f"    {text}"]


def _format_text(bundle: dict[str, Any]) -> str:
    lines = [
        f"Statute  : {bundle['statute_id']}",
        f"Locator  : {bundle['locator']}",
    ]
    if bundle.get("at_amendment"):
        lines.append(f"Version  : @{_amendment_id_to_version_tag(bundle['at_amendment'])} (amendment {bundle['at_amendment']})")
    resolved_section = bundle.get("resolved_section") or bundle["section_filter"]
    lines.append(f"Section  : {resolved_section}")
    if resolved_section != bundle["section_filter"]:
        lines.append(f"Query    : {bundle['section_filter']}")

    # Listing mode
    section_labels = bundle.get("section_labels")
    if section_labels is not None:
        lines.append(f"\n{bundle['section_count']} sections in this oracle version:")
        for lbl in section_labels:
            lines.append(f"  {lbl}")
        return "\n".join(lines)

    if not bundle.get("found"):
        lines.append(f"\nERROR: {bundle.get('error', 'not found')}")
        nearby = bundle.get("nearby_sections", [])
        if nearby:
            lines.append(f"  nearby: {', '.join(nearby)}")
        return "\n".join(lines)

    lines.append(f"Subsections: {bundle.get('subsection_count', 0)}")
    lines.append(f"Text length: {bundle.get('full_text_length', 0)} chars")
    lines.append("")
    lines.append("Full text:")
    lines.append(f"  {bundle.get('full_text', '')}")

    temporal_spans = bundle.get("temporal_spans") or []
    if temporal_spans:
        lines.append("")
        if bundle.get("section_has_temporal_markers"):
            lines.append("Temporal breakdown (structural amendment-version markers):")
        else:
            lines.append(
                "Temporal breakdown (no amendment-version markers are present in "
                "this selected source; text is unsegmented):"
            )
        for span in temporal_spans:
            if bundle.get("section_has_temporal_markers"):
                lines.extend(_format_temporal_span(span))
            else:
                lines.extend(
                    [
                        "  [SELECTED SOURCE — UNSEGMENTED]",
                        f"    {span.get('text', '')}",
                    ]
                )

    for ss in bundle.get("subsections", []):
        lines.append(f"\nSubsection {ss['index']} ({ss['text_length']} chars):")
        lines.append(f"  {ss['text']}")

    return "\n".join(lines)


def main(args: Any) -> None:
    global _HINT_EMITTED

    bundle = build_oracle_text_bundle(
        statute_id=args.statute_id,
        section_filter=getattr(args, "section", "") or "",
        at_amendment=getattr(args, "at_amendment", "") or "",
        show_subsections=getattr(args, "subsections", False),
        temporal_labels=getattr(args, "temporal_labels", False),
    )
    if getattr(args, "json", False):
        print(json.dumps(bundle, ensure_ascii=False, indent=2, default=str))
        return
    # On not-found, emit the concise teaching error to stderr for agent/pipe
    # consumers while _format_text includes it in the human-readable stdout output.
    if not bundle.get("found") and bundle.get("nearby_sections"):
        nearby = bundle["nearby_sections"]
        statute_id_str = bundle.get("statute_id", "")
        section_filter_str = bundle.get("section_filter", "")
        print(
            f"hint: --section {section_filter_str!r} not found in {statute_id_str} "
            f"@{bundle.get('at_amendment') or 'latest'} — "
            f"nearby: {', '.join(nearby)}",
            file=sys.stderr,
        )
    print(_format_text(bundle))

    # Suppress all stderr hints/caveats when --no-hints or LAWVM_NO_HINTS=1.
    _no_hints = (
        getattr(args, "no_hints", False)
        or bool(os.environ.get("LAWVM_NO_HINTS", ""))
    )

    # Coverage staleness caveat — emitted to stderr when:
    #   • the default/latest snapshot is being used (not --at-amendment)
    #   • its cutoff date is more than _STALE_SNAPSHOT_YEARS years ago
    #   • hints are not suppressed
    # This is a COVERAGE statement (not a repeal claim): LawVM cannot confirm
    # what happened after the ingested chain's cutoff.
    at_amendment_used = bool(getattr(args, "at_amendment", ""))
    if (
        not _no_hints
        and not at_amendment_used
        and bundle.get("coverage_possibly_stale")
    ):
        cutoff_str = bundle.get("oracle_cutoff_date") or "unknown"
        last_amendment = bundle.get("oracle_version_amendment_id") or "unknown"
        print(
            f"note: consolidated snapshot reflects amendments through {cutoff_str} "
            f"(last: {last_amendment}). "
            f"LawVM cannot confirm amendments or repeals enacted after that date "
            f"— verify currency in Finlex.",
            file=sys.stderr,
        )

    # Task N: point-of-use discovery nudge — stateless, once-per-process,
    # never on JSON (handled above), suppressible.
    # Gates: section filter set, total_section_count > 12, not suppressed.
    section_filter_set = bool(getattr(args, "section", ""))
    total_count = bundle.get("total_section_count", 0)
    if (
        not _HINT_EMITTED
        and not _no_hints
        and section_filter_set
        and total_count > 12
    ):
        _HINT_EMITTED = True
        statute_id_str = bundle.get("statute_id", "")
        print(
            f"hint: searching a statute? "
            f"'refs --to {statute_id_str}' (who cites it) · "
            f"'topic --topic <kw>' (text) · 'sgrep' (structural).",
            file=sys.stderr,
        )
