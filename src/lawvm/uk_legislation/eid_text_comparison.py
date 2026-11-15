"""UK EID text collection and replay-vs-oracle classification helpers."""

from typing import Any

from lawvm.core.regex_safety import compile_classifier_regex

_NONWORD_RE = compile_classifier_regex(r"[^\w\s]", classifier_id="uk_legislation.eid_text_comparison.nonword_re", enable_prefilter=False)
_WS_RE = compile_classifier_regex(r"\s+", classifier_id="uk_legislation.eid_text_comparison.ws_re", enable_prefilter=False)
_ISO_DATE_RE = compile_classifier_regex(
    r"\A\d{4}-\d{2}-\d{2}\Z",
    classifier_id="uk.structural_review.iso_date",
)


def _normalize_text(text: str) -> str:
    """Normalize text for apples-to-apples comparison with oracle text_map."""
    s = _NONWORD_RE.sub("", text.lower())
    return _WS_RE.sub(" ", s).strip()


def _compare_key(normalized_text: str) -> str:
    """Whitespace-insensitive equality key over already-normalized text.

    The replay IR text model (``irnode_to_text``) and the oracle XML
    ``_text_content`` tokenize word/number boundaries differently — e.g. a
    heading followed by a provision number renders as ``"enactment 1"`` on one
    side and ``"enactment1"`` on the other. Those spacing artifacts are not legal
    divergences, so the text-diff equality check ignores whitespace. Display
    still uses the readable (spaced) text.
    """
    return normalized_text.replace(" ", "")


# ---------------------------------------------------------------------------
# Walk replayed IRStatute to collect {eid: raw_text}
# ---------------------------------------------------------------------------

def _collect_replay_eid_texts(replayed_ir: Any) -> tuple[dict[str, str], set[str]]:
    """Walk replayed IRStatute body + supplements and collect {eid: raw_text}.

    Uses irnode_to_text so replay text and oracle text derive from the same
    text-extraction logic.
    """
    from lawvm.core.ir_helpers import irnode_to_text, is_zombie

    results: dict[str, str] = {}
    leaf_eids: set[str] = set()

    def _walk(node: Any) -> bool:
        """Return whether this subtree contains any EID-bearing node."""
        if is_zombie(node, pit_date=None):
            return False
        eid = node.attrs.get("eId") or node.attrs.get("id")
        child_has_eid = False
        for child in node.children:
            if _walk(child):
                child_has_eid = True
        if eid:
            results[eid] = irnode_to_text(node)
            # A node whose subtree holds no other EID is a text leaf: its
            # irnode_to_text is its own text, comparable to the oracle's
            # per-EID text_content. Container nodes concatenate their EID-bearing
            # descendants differently from the oracle XML walk, so their text
            # comparison is tokenization noise, not a legal divergence.
            if not child_has_eid:
                leaf_eids.add(eid)
            return True
        return child_has_eid

    _walk(replayed_ir.body)
    for schedule in replayed_ir.supplements:
        _walk(schedule)

    return results, leaf_eids


# ---------------------------------------------------------------------------
# Bucket helper (mirrors uk_misses._bucket_eid)
# ---------------------------------------------------------------------------

def _bucket_eid(eid: str) -> str:
    """Group an EID into its top-level structural container bucket."""
    parts = [p for p in str(eid or "").split("-") if p]
    if not parts:
        return eid
    type_idx: int | None = None
    for i, part in enumerate(parts):
        if part.isalpha():
            type_idx = i
            break
    if type_idx is None:
        return eid
    label_idx = type_idx + 1
    if label_idx >= len(parts):
        return parts[type_idx]
    return "-".join(parts[: label_idx + 1])


# ---------------------------------------------------------------------------
# EID classification
# ---------------------------------------------------------------------------

_CLASS_ONLY_REPLAY = "only_replay"
_CLASS_ONLY_ORACLE = "only_oracle"
_CLASS_TEXT_DIFF = "text_diff"
_CLASS_SAME = "same"

_SNIPPET_LEN = 160


def _snippet(text: str, length: int = _SNIPPET_LEN) -> str:
    text = " ".join(text.split())
    if len(text) <= length:
        return text
    return text[:length].rstrip() + "..."


def _build_norm_to_raw(raw_eids: set[str]) -> dict[str, str]:
    """Build {normalized_eid -> raw_eid} map using _normalize_uk_source_container_eid."""
    from lawvm.uk_legislation.source_adjudication import (
        _normalize_uk_source_container_eid,
    )
    norm_to_raw: dict[str, str] = {}
    for raw_eid in raw_eids:
        norm = _normalize_uk_source_container_eid(raw_eid)
        if norm and norm not in norm_to_raw:
            norm_to_raw[norm] = raw_eid
    return norm_to_raw


def _build_oracle_norm_text_map(
    text_map: dict[str, str],
) -> dict[str, str]:
    """Build {normalized_eid -> oracle_normalized_text} for oracle text lookup.

    ``text_map`` from ``extract_eid_map_bytes`` is keyed by raw oracle EIDs and
    values are already ``_normalize_text_for_grounding``-normalized text.  We
    re-key it by normalized EID so it lines up with the normalized compare sets.
    """
    from lawvm.uk_legislation.source_adjudication import (
        _normalize_uk_source_container_eid,
    )
    result: dict[str, str] = {}
    for raw_eid, norm_text in text_map.items():
        norm = _normalize_uk_source_container_eid(raw_eid)
        if norm and norm not in result:
            result[norm] = norm_text
    return result


def _build_oracle_retain_text_elided_norm_map(
    retain_text_elided_text_map: dict[str, str],
) -> dict[str, str]:
    """Build {normalized_eid -> retained-repeal-elided oracle text}.

    Parallel to ``_build_oracle_norm_text_map`` but over the comparison-only
    ``retain_text_elided_text_map`` from ``extract_eid_map_bytes`` (the oracle
    text with each ``<Repeal RetainText="true">`` retained phrase removed).
    Used so the comparison accepts EITHER the retained-included or the
    retained-elided form for an affected provision — neutralizing the 1-D
    consolidation artifact without changing replay.  See the grafter's
    ``_oracle_text_eliding_retained_repeals`` and the FI analogue
    ``fi_oracle_aiempi_sanamuoto_marker``.
    """
    from lawvm.uk_legislation.source_adjudication import (
        _normalize_uk_source_container_eid,
    )
    result: dict[str, str] = {}
    for raw_eid, norm_text in retain_text_elided_text_map.items():
        norm = _normalize_uk_source_container_eid(raw_eid)
        if norm and norm not in result:
            result[norm] = norm_text
    return result


def _classify_eids(
    replay_raw_texts: dict[str, str],
    oracle_norm_text_map: dict[str, str],
    replay_norm_set: frozenset[str],
    oracle_norm_set: frozenset[str],
    replay_norm_to_raw: dict[str, str],
    replay_leaf_eids: frozenset[str] = frozenset(),
    oracle_retain_text_elided_norm_map: dict[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Classify every EID in the union of normalized sets.

    Returns dict keyed by normalized EID with:
      kind: one of the _CLASS_* constants
      replay_text: raw replay text (may be empty for oracle-only)
      oracle_text: normalized oracle text (may be empty for replay-only)
    """
    result: dict[str, dict[str, Any]] = {}
    all_norm = replay_norm_set | oracle_norm_set

    for norm_eid in all_norm:
        in_replay = norm_eid in replay_norm_set
        in_oracle = norm_eid in oracle_norm_set
        raw_replay_eid = replay_norm_to_raw.get(norm_eid, norm_eid)
        replay_raw_text = replay_raw_texts.get(raw_replay_eid, "")
        oracle_norm_text = oracle_norm_text_map.get(norm_eid, "")

        if in_replay and not in_oracle:
            result[norm_eid] = {
                "kind": _CLASS_ONLY_REPLAY,
                "replay_text": replay_raw_text,
                "oracle_text": "",
            }
        elif in_oracle and not in_replay:
            result[norm_eid] = {
                "kind": _CLASS_ONLY_ORACLE,
                "replay_text": "",
                "oracle_text": oracle_norm_text,
            }
        else:
            replay_norm_text = _normalize_text(replay_raw_text)
            replay_key = _compare_key(replay_norm_text)
            texts_match = replay_key == _compare_key(oracle_norm_text)
            # presentation_cleanup: if the provision carries a
            # <Repeal RetainText="true"> retained phrase, also accept the
            # retained-elided oracle form.  The artifact makes the oracle text
            # ambiguous between repeal-applied and repeal-not-applied; replay
            # matching EITHER is not a divergence (the genuine partial-
            # commencement modeling is LawVM's own job, not the comparison's).
            if not texts_match and oracle_retain_text_elided_norm_map:
                elided_oracle = oracle_retain_text_elided_norm_map.get(norm_eid)
                if elided_oracle is not None and replay_key == _compare_key(elided_oracle):
                    texts_match = True
            # Only trust a text difference at a tree leaf: container nodes
            # concatenate their EID-bearing descendants differently from the
            # oracle XML walk, so a container "text_diff" is tokenization noise.
            is_leaf = raw_replay_eid in replay_leaf_eids
            if texts_match or not is_leaf:
                result[norm_eid] = {
                    "kind": _CLASS_SAME,
                    "replay_text": replay_raw_text,
                    "oracle_text": oracle_norm_text,
                }
            else:
                result[norm_eid] = {
                    "kind": _CLASS_TEXT_DIFF,
                    "replay_text": replay_raw_text,
                    "oracle_text": oracle_norm_text,
                }

    return result
