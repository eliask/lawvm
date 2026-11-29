"""Finnish numbered-item continuation veto for XML→IR ingest (§2.3 firewall).

``xml_ingest._merge_split_numbered_paragraph_continuations`` folds a content-only
paragraph into the preceding numbered item when that item lacks terminal
punctuation.  In Finnish penal provisions the paragraph after the list often
opens with the sentencing predicate ("Joka … 1) …, 2) …, on tuomittava …"): it
governs the whole list and is the subsection's closing clause, not the tail of
the last item.  That is a fact about Finnish drafting, so the shared ingest no
longer knows it; Finland passes :func:`fi_numbered_item_continuation_veto` at its
ingest call sites and ingest witnesses every veto as
``SCAN.XML_INGEST_CONTINUATION_MERGE_VETO``.  The FI wrapUp hoist reads the same
predicate (:func:`opens_sentencing_clause`).
"""

import re

from lawvm.core.regex_safety import compile_classifier_regex

SENTENCING_CLAUSE_VETO_RULE_ID = "fi.xml_ingest.sentencing_clause_not_item_continuation.v1"

# lawvm-regex: fixed-shape opening of the Finnish sentencing predicate; a veto
# only keeps an already-separate source paragraph separate (mints no text).
_SENTENCING_START_RE = compile_classifier_regex(
    r"^\s*on tuomittava\b",
    re.IGNORECASE,
    classifier_id="finland.ingest_continuation_veto.sentencing_start",
)


def opens_sentencing_clause(text: str) -> bool:
    """True when ``text`` opens with the Finnish sentencing predicate."""
    return bool(_SENTENCING_START_RE.match(text))


def fi_numbered_item_continuation_veto(first_text: str) -> str | None:
    """Return the veto rule id when ``first_text`` opens a sentencing clause."""
    if opens_sentencing_clause(first_text):
        return SENTENCING_CLAUSE_VETO_RULE_ID
    return None


__all__ = [
    "SENTENCING_CLAUSE_VETO_RULE_ID",
    "fi_numbered_item_continuation_veto",
    "opens_sentencing_clause",
]
