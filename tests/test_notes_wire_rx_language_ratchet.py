"""Ratchet: tracked prose must NOT overstate what the 44 / wire REFERENCE_EXACT cells certify.

Sol ruling 2026-07-15: a wire ``reference_exact`` certifies ONLY declared-PDF-mapping
(``/ToUnicode``) payload byte-equality against the independently-lowered XML at the matched locus —
NOT the visible-PDF codepoints (K-22A), and NOT the complete operation tuple (action + target are
NOT on the wire; they are established only by LawVM's INTERNAL promotion). This ratchet FAILS if any
tracked Markdown sentence describes the 44 / wire RX cells as "visible PDF" exactness,
"operation-tuple" certification, or "full-document" / "whole-document" exactness.

Detection is SENTENCE-SCOPED + NEGATION-AWARE: a violation is a sentence that names the wire-RX
SUBJECT (``wire`` RX / ``the 44`` reference_exact / a wire ``reference_exact`` cell) AND an
overstatement PREDICATE (operation-tuple / visible-PDF / full/whole-document exactness) WITHOUT a
negation ("not" / "never" / "≠" / …). So the sanctioned disclaimer — "the 44 wire RX certify
declared-mapping payload equality — NOT the full operation tuple, NOT visible-PDF codepoints" — is
ALLOWED (it is negated), while a bare "the 44 wire RX certify the full operation tuple" FAILS.

The census (:file:`notes/SEQUENCE_A_HE_OP_CENSUS.md`) is additionally REQUIRED to carry the explicit
wire-projection-scope disclaimer, so the honest scope cannot be quietly deleted.
"""
import re
import subprocess
from pathlib import Path

# The wire-RX SUBJECT: a sentence is "about the wire RX cells" if it matches any of these.
_WIRE_SUBJECT_RE = re.compile(
    r"\bwire\b|\bthe\s+44\b|\b44\s+(?:discovered\s+|reliance-grade\s+)?"
    r"(?:wire\s+)?reference[_ ]exact\b",
    re.IGNORECASE,
)

# The OVERSTATEMENT predicates a wire RX cell must NOT be described with.
_OVERSTATEMENT_RES = {
    "operation-tuple certification": re.compile(r"operation[-\s]tuple", re.IGNORECASE),
    "visible-PDF exactness": re.compile(r"visible[-\s]pdf", re.IGNORECASE),
    "full/whole-document exactness": re.compile(
        r"(?:full|whole)[-\s]document(?:\s+\w+){0,3}\s+exact|exact(?:\w*)(?:\s+\w+){0,3}\s+"
        r"(?:full|whole)[-\s]document",
        re.IGNORECASE,
    ),
}

# A NEGATION anywhere in the sentence marks the predicate as DISCLAIMED (allowed).
_NEGATION_RE = re.compile(
    r"\b(?:not|never|no|non|neither|nor|isn't|aren't|doesn't|don't|without)\b|≠|⊄|⊅",
    re.IGNORECASE,
)

# Sentence splitter: break on . ! ? ONLY — NOT on em-dashes and NOT on soft-wrap newlines (a
# hard-wrapped Markdown sentence must stay whole so its trailing "— NOT the operation tuple / NOT
# visible-PDF codepoints" disclaimer is not orphaned onto a separate line from its subject clause).
_SENTENCE_SPLIT_RE = re.compile(r"[.!?]+")
_SOFT_WRAP_RE = re.compile(r"\s+")

# The exact wire-scope disclaimer the census MUST carry (byte-substring; keeps the honest scope).
_REQUIRED_CENSUS_DISCLAIMER = (
    "declared-PDF-mapping (/ToUnicode) payload byte-equality against the "
    "independently-lowered XML at the matched locus"
)
_CENSUS_REL = "notes/SEQUENCE_A_HE_OP_CENSUS.md"

def _tracked_markdown() -> tuple[Path, ...]:
    out = subprocess.check_output(("git", "ls-files", "*.md"), text=True)
    # Internal notes are deliberation material, not current public prose — Pro
    # reviews often quote overstatement predicates while describing the ratchet
    # itself, which must not fail the public-trust language gate.
    return tuple(
        Path(line)
        for line in out.splitlines()
        if line and Path(line).parts[0:1] != ("notes_internal",)
    )


def find_wire_rx_overstatements(text: str) -> list[str]:
    """Return a list of offending sentences (wire-RX subject + un-negated overstatement predicate)."""
    offences: list[str] = []
    flat = _SOFT_WRAP_RE.sub(" ", text)  # collapse soft wraps so a wrapped sentence stays whole
    for raw in _SENTENCE_SPLIT_RE.split(flat):
        sentence = raw.strip()
        if not sentence or not _WIRE_SUBJECT_RE.search(sentence):
            continue
        if _NEGATION_RE.search(sentence):
            continue  # a disclaimer / contrast — allowed
        for label, rx in _OVERSTATEMENT_RES.items():
            if rx.search(sentence):
                offences.append(f"[{label}] {sentence}")
    return offences


def test_no_tracked_prose_overstates_the_wire_rx() -> None:
    violations: list[str] = []
    for path in _tracked_markdown():
        text = path.read_text(encoding="utf-8")
        for offence in find_wire_rx_overstatements(text):
            violations.append(f"{path}: {offence}")
    assert violations == [], (
        "tracked prose describes the 44 / wire REFERENCE_EXACT cells as operation-tuple / "
        "visible-PDF / full-document exactness (a wire cell certifies declared-mapping payload "
        "byte-equality ONLY). State the honest scope, or negate the overstated predicate:\n"
        + "\n".join(violations)
    )


def test_census_carries_the_explicit_wire_projection_scope_disclaimer() -> None:
    census = Path(_CENSUS_REL)
    assert census.exists(), f"{_CENSUS_REL} missing"
    text = census.read_text(encoding="utf-8")
    assert _REQUIRED_CENSUS_DISCLAIMER in text, (
        f"{_CENSUS_REL} must carry the explicit wire-projection-scope disclaimer "
        f"({_REQUIRED_CENSUS_DISCLAIMER!r}) so the honest scope of the 44 cannot be quietly dropped"
    )
    # The census must also explicitly disclaim BOTH excluded scopes near the 44.
    assert "NOT visible-PDF codepoints" in text or "not visible-PDF codepoints" in text
    assert "NOT the full operation tuple" in text or "not the full operation tuple" in text


# --------------------------------------------------------------------------- #
# GUARD-LIVENESS: the detector fires on overstatements + tolerates disclaimers. #
# --------------------------------------------------------------------------- #


class TestDetectorLiveness:
    def test_bare_operation_tuple_claim_is_flagged(self) -> None:
        bad = "The 44 wire reference_exact cells certify the full operation tuple."
        assert find_wire_rx_overstatements(bad)

    def test_bare_visible_pdf_claim_is_flagged(self) -> None:
        bad = "Each wire RX is a visible-PDF codepoint exactness proof."
        assert find_wire_rx_overstatements(bad)

    def test_bare_full_document_claim_is_flagged(self) -> None:
        bad = "The 44 wire reference_exact cells are full-document exact readings."
        assert find_wire_rx_overstatements(bad)

    def test_negated_disclaimer_is_allowed(self) -> None:
        ok = (
            "The 44 wire reference_exact cells certify declared-mapping payload equality "
            "— NOT the full operation tuple, and NOT visible-PDF codepoints."
        )
        assert find_wire_rx_overstatements(ok) == []

    def test_non_wire_sentence_with_predicate_is_ignored(self) -> None:
        # 'whole-document' used OUTSIDE any wire-RX subject (e.g. an effective-date property) is fine.
        neutral = "The effective date is a whole-document property while parts may become exact."
        assert find_wire_rx_overstatements(neutral) == []

    def test_internal_promotion_operation_tuple_without_wire_subject_is_ignored(self) -> None:
        # Describing the INTERNAL promotion's operation tuple (no wire-RX subject) is legitimate.
        internal = (
            "The internal promotion checks the operation tuple (action, target, payload) under "
            "disjoint lineage."
        )
        assert find_wire_rx_overstatements(internal) == []
