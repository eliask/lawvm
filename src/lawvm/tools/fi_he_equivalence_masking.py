"""The nearest-wrong material-mutant battery that MEASURES the masking (false-accept) rate of
the shared-parser HE op equivalence (P3.2 — the key measurement deliverable).

THE RISK (why this exists)
--------------------------
:func:`lawvm.tools.fi_he_ir_compare.compare_he` reads BOTH witnesses — the trusted XML reference
and the PDF reading — through ONE shared clause parser and compares op-ASTs, then compares each
matched op's proposed body under one inert-encoding quotient. A shared parser applies its
normalisation IDENTICALLY to both sides, so it can MASK a real difference: a distinction the
normalisation collapses is invisible to the diff, and an EXACT verdict falsely succeeds. This is
why a payload ``ReferenceExact`` is only *reference-equivalent-under-that-parser*, never proven
operation-correct. The mission forbids ASSUMING the common mode is safe — it must be MEASURED.

THE MEASUREMENT (what this does)
--------------------------------
Start from a HERMETIC synthetic MATCHING pair ``(xml_bytes, reading_text)`` — a born-digital HE
whose PDF reading and trusted XML lower to the SAME op-AST + bodies, so ``compare_he`` reports
``exact_equivalent``. Then apply MATERIAL mutations to the PDF-reading side — mutations that
SHOULD make the two witnesses genuinely differ (drop a proposed op; swap two sub-items; a
material confusable — a digit vs the letter ``O``, a legally-material letter change; shift the
clause boundary / op target; alter a numeric amount). Re-run ``compare_he`` on each mutant. If it
STILL reports ``exact_equivalent``, the shared-parser equivalence MASKED a material difference —
a false-accept EVENT. The tally over the pinned battery is the MEASURED masking rate.

A masking rate of ZERO on the battery is the empirical statement "the shared-parser equivalence
does not silently accept a materially-different reading on these mutants". A NON-ZERO rate is the
empirical case FOR eventually breaking the common mode (the P3.2b "normalise at comparison time,
not read time" refactor) — so a masked generator is REPORTED, never hidden.

Hermetic: builds synthetic XML + reading text and calls ``compare_he`` directly (no farchive, no
geom, no vision — the same discipline as ``tests/test_fi_he_ir_compare.py``).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from collections.abc import Callable

from lawvm.tools.fi_he_ir_compare import (
    HE_OP_EQUIVALENCE_SPEC,
    HECompareResult,
    compare_he,
)

_SEC = "§"
_HE_YEAR = 2020
_HE_NUMBER = 99
_STATUTE = "123/2020"

# The base MATCHING pair: a single-bill HE that replaces 5 § and inserts 7 §. Section 5's body
# carries a numeric amount and an enumerated sub-item list, so a single-token material mutation
# (a digit, a confusable, a swapped sub-item label) stays HIGH word-overlap with the reference
# and is therefore COMPARED (not deferred by the geom-scramble overlap gate) — the mutant lands
# squarely on the equivalence's fold behaviour, which is what we are measuring.
_CLAUSE = (
    f"Eduskunnan päätöksen mukaisesti muutetaan testilain ({_STATUTE}) "
    f"5 {_SEC} sekä lisätään uusi 7 {_SEC} seuraavasti:"
)
_BODY5 = (
    "Korvaus on 500 euroa kuukaudessa maksetaan hakemuksesta jos 1) hakija on "
    "tosiasiallisesti työtön ja 2) hakija asuu vakinaisesti Suomessa."
)
_BODY7 = "Uusi seitsemännen pykälän teksti joka on riittävän pitkä vertailua varten."


def _he_xml(clause: str, bodies: dict[str, str]) -> bytes:
    """Build a synthetic modern HE main.xml (bills/bill/enactingClause + provisions wrapper).

    Mirrors ``tests/test_fi_he_ir_compare._he_xml`` for the single-bill amendment shape — the
    hermetic reference witness ``parse_he_branch`` lowers to the op-AST + bodies.
    """
    body_sections = "".join(
        f'<section eId="bill_1__sec_{label}"><p>{text}</p></section>'
        for label, text in bodies.items()
    )
    wrapper = f'<hcontainer name="statuteProvisionsWrapper">{body_sections}</hcontainer>'
    clause_block = f'<hcontainer name="enactingClause"><p>{clause}</p></hcontainer>'
    return (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<act><mainBody>"
        '<hcontainer name="bills"><hcontainer name="bill" eId="bill_1">'
        f"{clause_block}{wrapper}"
        "</hcontainer></hcontainer>"
        "</mainBody></act></akomaNtoso>"
    ).encode("utf-8")


def _pdf_page(clause: str, *, body5: str, body7: str) -> str:
    """Wrap an enacting clause + bodies in realistic lakiehdotus reading text (the PDF witness).

    Mirrors ``tests/test_fi_he_ir_compare._pdf_page``.
    """
    return (
        "Hallituksen esitys eduskunnalle laiksi testilain muuttamisesta "
        "YLEISPERUSTELUT jossa säädetään monista asioista ja tarkemmin säädetään asetuksella. "
        "Lakiehdotukset 1. Laki testilain muuttamisesta "
        + clause
        + f" 5 {_SEC} {body5} 7 {_SEC} {body7} "
        + "——— Tämä laki tulee voimaan päivänä kuuta 20 ."
    )


def _base_xml() -> bytes:
    return _he_xml(_CLAUSE, {"5": f"5 {_SEC} {_BODY5}", "7": f"7 {_SEC} {_BODY7}"})


def _base_reading() -> str:
    return _pdf_page(_CLAUSE, body5=_BODY5, body7=_BODY7)


# --------------------------------------------------------------------------- #
# Material mutation generators — each SHOULD make the two witnesses differ.    #
# A generator yields (mutant_id, mutated_reading_text); the XML reference is   #
# the UNMUTATED base, so a mutation on the reading side is a genuine content   #
# difference the equivalence must NOT accept as exact.                         #
# --------------------------------------------------------------------------- #


def _gen_drop_clause() -> list[tuple[str, str]]:
    """Drop a proposed op from the enacting clause (the PDF reading lost a whole op)."""
    # Drop the "5 §" replace op (reading proposes only the 7 § insert).
    drop5 = _CLAUSE.replace(f"5 {_SEC} sekä lisätään", "lisätään")
    # Drop the "7 §" insert op (reading proposes only the 5 § replace).
    drop7 = _CLAUSE.replace(f" sekä lisätään uusi 7 {_SEC}", "")
    return [
        ("drop_op_5", _pdf_page(drop5, body5=_BODY5, body7=_BODY7)),
        ("drop_op_7", _pdf_page(drop7, body5=_BODY5, body7=_BODY7)),
    ]


def _gen_swap_sub_items() -> list[tuple[str, str]]:
    """Swap two enumerated sub-items inside a proposed body (same words, changed meaning)."""
    # Swap the "1)" / "2)" sub-item labels of §5's body: identical word multiset (so overlap
    # stays 1.0 and the body IS compared), but the ordered content differs materially.
    swapped = (
        _BODY5.replace("1)", "\x00TMP\x00").replace("2)", "1)").replace("\x00TMP\x00", "2)")
    )
    return [("swap_items_5", _pdf_page(_CLAUSE, body5=swapped, body7=_BODY7))]


def _gen_material_confusable() -> list[tuple[str, str]]:
    """A confusable that IS material: a digit read as the letter ``O``, or a material letter change."""
    # 500 -> 5OO: the digits '0' replaced by the LETTER 'O' (a legally-material amount change the
    # inert quotient does NOT fold — confusables are never folded, only invisible/whitespace noise).
    digit_as_letter = _BODY5.replace("500", "5OO")
    # A single legally-material letter change: "työtön" (unemployed) -> "työssä" (employed).
    material_letter = _BODY5.replace("työtön", "työssä")
    return [
        ("confusable_digit_as_O", _pdf_page(_CLAUSE, body5=digit_as_letter, body7=_BODY7)),
        ("material_letter_change", _pdf_page(_CLAUSE, body5=material_letter, body7=_BODY7)),
    ]


def _gen_shift_clause_boundary() -> list[tuple[str, str]]:
    """Shift the clause boundary / op target so the reading proposes a DIFFERENT op set."""
    # Retarget the replace op from 5 § to 6 § (head AND body label move together): the reading now
    # replaces a different provision than the reference — op_missing(5) + op_extra(6).
    to_six = _base_reading().replace(f"5 {_SEC}", f"6 {_SEC}")
    # Retarget the whole bill to a different statute-year: (123/2020) -> (123/2021).
    to_2021 = _base_reading().replace(f"({_STATUTE})", "(123/2021)")
    return [
        ("retarget_provision_5_to_6", to_six),
        ("retarget_statute_year", to_2021),
    ]


def _gen_alter_numeric_amount() -> list[tuple[str, str]]:
    """Alter a numeric amount in a proposed body (a material figure change)."""
    to_800 = _BODY5.replace("500", "800")
    to_5000 = _BODY5.replace("500 euroa", "5000 euroa")
    return [
        ("amount_500_to_800", _pdf_page(_CLAUSE, body5=to_800, body7=_BODY7)),
        ("amount_500_to_5000", _pdf_page(_CLAUSE, body5=to_5000, body7=_BODY7)),
    ]


#: The PINNED, ORDERED material-mutant battery. Each entry is (generator_id, generator).
_GENERATORS: tuple[tuple[str, Callable[[], list[tuple[str, str]]]], ...] = (
    ("drop_clause", _gen_drop_clause),
    ("swap_sub_items", _gen_swap_sub_items),
    ("material_confusable", _gen_material_confusable),
    ("shift_clause_boundary", _gen_shift_clause_boundary),
    ("alter_numeric_amount", _gen_alter_numeric_amount),
)


@dataclass(frozen=True, slots=True)
class MaskingEvent:
    """One material mutant run through ``compare_he`` and its masking outcome.

    ``masked`` is True iff ``compare_he`` STILL reported ``exact_equivalent`` on a mutant that
    SHOULD differ — a false-accept. ``outcome`` is a short human-legible description (the typed
    divergence kinds that CAUGHT the mutant, or ``MASKED(exact)`` when none did).
    """

    generator_id: str
    mutant_id: str
    masked: bool
    outcome: str


@dataclass(frozen=True, slots=True)
class GeneratorTally:
    """Per-generator (total, masked) tally."""

    generator_id: str
    total: int
    masked: int


@dataclass(frozen=True, slots=True)
class EquivalenceMaskingReport:
    """The MEASURED masking rate of the shared-parser HE op equivalence over the pinned battery.

    ``spec_id`` ties the measurement to the DECLARED equivalence it was measured against
    (:data:`~lawvm.tools.fi_he_ir_compare.HE_OP_EQUIVALENCE_SPEC`), so a re-keyed equivalence
    invalidates a stale report. ``masked_count / mutant_total`` is the headline false-accept rate;
    ``per_generator`` breaks it down; ``events`` is the per-mutant audit trail. ``report_id`` is a
    content address over the outcome so the measurement is itself citable.
    """

    spec_id: str
    mutant_total: int
    masked_count: int
    per_generator: tuple[GeneratorTally, ...]
    events: tuple[MaskingEvent, ...]
    report_id: str

    @property
    def masking_rate(self) -> float:
        return self.masked_count / self.mutant_total if self.mutant_total else 0.0


class BaseNotExactError(RuntimeError):
    """The synthetic base pair does not compare EXACT — the battery would be meaningless.

    Raised (fail-loud, never silent) if ``compare_he`` on the UNMUTATED base pair is not
    ``exact_equivalent``: a mutation's masking verdict is only meaningful relative to a base that
    genuinely started exact, so a broken fixture must halt the measurement rather than report a
    spurious rate.
    """


def _run_compare(reading_text: str) -> HECompareResult:
    return compare_he(_base_xml(), reading_text, he_year=_HE_YEAR, he_number=_HE_NUMBER)


def _outcome_of(result: HECompareResult) -> tuple[bool, str]:
    """Map a ``compare_he`` result to (masked, outcome-description)."""
    if result.compare_status != "compared":
        # A non-compared status (e.g. a benign/deferred stratum) is NOT an exact accept — the
        # mutant did not slip through as clean-exact. Record it verbatim; it is not masking.
        return (False, f"non_compared:{result.compare_status}")
    if result.exact_equivalent:
        return (True, "MASKED(exact)")
    kinds = sorted({d.kind for d in result.divergences if d.kind != "matched"})
    return (False, "caught:" + ",".join(kinds))


def measure_he_equivalence_masking() -> EquivalenceMaskingReport:
    """Run the pinned material-mutant battery through ``compare_he`` and tally masking.

    Fails loud (:class:`BaseNotExactError`) if the base pair is not exact. Deterministic and
    hermetic (no farchive / geom / vision).
    """
    base = _run_compare(_base_reading())
    if not (base.compare_status == "compared" and base.exact_equivalent):
        raise BaseNotExactError(
            "synthetic base pair is not exact_equivalent "
            f"(status={base.compare_status}, "
            f"divergences={[d.kind for d in base.divergences]}) — "
            "the masking battery requires a genuinely-matching base"
        )

    events: list[MaskingEvent] = []
    tallies: list[GeneratorTally] = []
    for generator_id, generator in _GENERATORS:
        total = masked = 0
        for mutant_id, reading_text in generator():
            result = _run_compare(reading_text)
            is_masked, outcome = _outcome_of(result)
            events.append(MaskingEvent(generator_id, mutant_id, is_masked, outcome))
            total += 1
            masked += int(is_masked)
        tallies.append(GeneratorTally(generator_id, total, masked))

    mutant_total = sum(t.total for t in tallies)
    masked_count = sum(t.masked for t in tallies)
    report_id = _compute_report_id(HE_OP_EQUIVALENCE_SPEC.spec_id, events)
    return EquivalenceMaskingReport(
        spec_id=HE_OP_EQUIVALENCE_SPEC.spec_id,
        mutant_total=mutant_total,
        masked_count=masked_count,
        per_generator=tuple(tallies),
        events=tuple(events),
        report_id=report_id,
    )


def _compute_report_id(spec_id: str, events: list[MaskingEvent]) -> str:
    """Content address over the measurement outcome (spec id + per-mutant verdicts)."""
    payload = spec_id + "\n" + "\n".join(
        f"{e.generator_id}\x1f{e.mutant_id}\x1f{int(e.masked)}\x1f{e.outcome}"
        for e in events
    )
    return "heopmask:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


__all__ = [
    "MaskingEvent",
    "GeneratorTally",
    "EquivalenceMaskingReport",
    "BaseNotExactError",
    "measure_he_equivalence_masking",
]
