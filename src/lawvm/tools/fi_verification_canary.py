"""``lawvm fi-verification-canary`` — the missing ERROR BAR on "verified".

Every LawVM fidelity gate emits a verdict — ``equal`` / ``corroborated`` /
``cell_exact`` / ``self_verified``. What none of them ships is the error bar on
that verdict: *when the truth is actually WRONG, what fraction does the gate still
wave through as verified?* This harness measures exactly that. It SEEDS known
errors (the truth is deliberately corrupted) and drives the ACTUAL shipped gate
code with those seeded inputs, then counts what fraction FALSELY GRADUATES
(accepted / corroborated / exact when the truth is wrong) versus what is correctly
TYPED as a divergence.

This is QA/measurement SCAFFOLDING, not a production-path primitive. It calls NO
model and touches NO network (:8080 / MinerU subprocess never run): the witnesses
are STUBBED — seeded strings fed straight into the pure gate functions — so the
whole suite is deterministic and CI-testable. It REUSES the shipped gates rather
than reimplementing them, so a false-graduation number here is a fact about the
code that actually runs in production, not about a paraphrase of it.

The three gates it drives (one seeded-error class each)
-------------------------------------------------------
1. **Op-equivalence fold quotient** — :func:`lawvm.core.op_equivalence.text_equivalence`
   over the ``EncodingFold`` set. Seeds a single-glyph payload substitution, a
   diacritic flip (``Å``→``Ä``), and a citation confusability (``l``/``1``,
   ``O``/``0``). For each, a fold either MASKS the difference (``equal=True`` →
   FALSE GRADUATION — a genuine content change hidden inside a fold bucket) or the
   difference SURVIVES as a typed residual (``equal=False`` — correctly typed).
   The quotient is designed to be non-masking on visible-glyph differences, so a
   0/N here is the empirically-confirmed error bar, not an assumption.

2. **Vision consensus gate** — :func:`lawvm.ingest.text_layer_repair.reconcile_vision_tokens`,
   post the TWO-AXIS-INDEPENDENCE fix. A substitution graduates only when the agreeing
   witnesses contain a genuinely INDEPENDENT PAIR — different producer LINEAGE (axis 1)
   AND not a shared non-null language PRIOR (axis 2). This harness is now the REGRESSION
   GUARD proving that fix HOLDS: it seeds the three correlated-consensus configurations the
   fix must reject — a LONE witness, TWO same-lineage reads, and two different-lineage reads
   that SHARE a Finnish prior (the Tesseract-fin / Qwen-fin ``Å``→``Ä`` finding) — over a
   CORRECT geom, and confirms NONE graduates (the correct token is preserved, 0/N false
   graduations). Genuinely-independent-pair CONTROLS (geom corrupt, a decorrelated pair
   reading the truth) prove the gate still CAN graduate a real repair, so the 0.0 is a
   discriminating error bar, not a vacuous one.

3. **MinerU table verify gate** — :func:`lawvm.ingest.llm_backends.mineru_producer.verify_mineru_table_textlayer`.
   Two seeds: a WRONG cell the text layer disagrees with (→ typed divergence,
   good) and an OMITTED cell dropped entirely from the produced grid. The verify
   gate iterates the cells it WAS given, so a dropped cell is never witnessed — it
   produces no divergence and no pending. This harness quantifies that census
   blind-spot (an omission graduates ``self_verified`` at 100%).

Every seed carries its own GROUND TRUTH, so "false graduation" is decidable
locally: the gate output is compared against the seeded truth, never against
another gate. The report is a per-error-class table of
``n_false_graduated / n_seeds`` plus the per-seed detail, emitted as text or JSON.
"""
import argparse
import json
from dataclasses import dataclass

from lawvm.finland.op_equivalence import FI_FOLD_PROFILE
from lawvm.finland.op_equivalence import text_equivalence
from lawvm.ingest.llm_backends.mineru_producer import (
    MineruCell,
    MineruTable,
    verify_mineru_table_textlayer,
)
from lawvm.ingest.text_layer_repair import (
    NO_PRIOR,
    QWEN_VISION,
    TEXT_LAYER,
    VisionWitness,
    lm_prior,
    ocr_lineage,
    reconcile_vision_tokens,
)

# The three seeded-error classes, named once so the report and the tests share a vocab.
CLASS_FOLD_QUOTIENT = "op_equivalence_fold_quotient"
CLASS_VISION_CONSENSUS = "vision_consensus_gate"
CLASS_MINERU_TABLE = "mineru_table_verify_gate"

@dataclass(frozen=True, slots=True)
class SeedOutcome:
    """One seeded known-error run against a real gate, with its false-graduation verdict.

    ``false_graduated`` is the whole point: True iff the gate accepted / corroborated /
    graduated the seeded input as verified even though its ground truth is WRONG. When
    False the gate correctly TYPED the seeded error as a divergence (the honest outcome).
    ``detail`` carries the gate-specific evidence (which folds fired, which token the gate
    substituted, the routing verdict) so the number is auditable, never a bare bit.
    """

    name: str
    false_graduated: bool
    gate_verdict: str
    detail: str

    def to_jsonable(self) -> dict[str, object]:
        return {
            "name": self.name,
            "false_graduated": self.false_graduated,
            "gate_verdict": self.gate_verdict,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class ErrorClassReport:
    """Per-error-class false-graduation rate over its seeded known errors."""

    error_class: str
    seeds: tuple[SeedOutcome, ...]

    @property
    def n_seeds(self) -> int:
        return len(self.seeds)

    @property
    def n_false_graduated(self) -> int:
        return sum(1 for s in self.seeds if s.false_graduated)

    @property
    def false_graduation_rate(self) -> float:
        """Fraction of seeded known errors the gate FALSELY graduated (0.0 = non-masking)."""
        return self.n_false_graduated / self.n_seeds if self.n_seeds else 0.0

    def to_jsonable(self) -> dict[str, object]:
        return {
            "error_class": self.error_class,
            "n_seeds": self.n_seeds,
            "n_false_graduated": self.n_false_graduated,
            "false_graduation_rate": round(self.false_graduation_rate, 4),
            "seeds": [s.to_jsonable() for s in self.seeds],
        }


@dataclass(frozen=True, slots=True)
class CanaryReport:
    """The full seeded-error suite: one :class:`ErrorClassReport` per gate."""

    classes: tuple[ErrorClassReport, ...]

    def to_jsonable(self) -> dict[str, object]:
        return {"classes": [c.to_jsonable() for c in self.classes]}


# --------------------------------------------------------------------------- #
# Class 1 — op-equivalence fold quotient (does a fold MASK a real difference?) #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class _FoldSeed:
    """A genuine CONTENT difference (truth vs a corrupted witness) fed to the quotient."""

    name: str
    truth: str
    corrupted: str


# Each pair differs by a VISIBLE, legally-meaningful change — the exact classes the
# quotient's docstring promises stay substantive. A fold MASKS the error iff the pair
# folds to equal (false graduation); the designed-for outcome is that every one SURVIVES
# as a residual (equal=False), which this harness confirms empirically rather than assumes.
_FOLD_SEEDS: tuple[_FoldSeed, ...] = (
    _FoldSeed(
        "single_glyph_payload_substitution",
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2015",
        "Tämä laki tulee voimaan 1 päivänä tammakuuta 2015",  # tammi→tamma (one letter)
    ),
    _FoldSeed(
        "diacritic_flip_ring_to_umlaut",
        "INGARSKILAÅN",
        "INGARSKILAÄN",  # Å→Ä (the exact MinerU glyph error)
    ),
    _FoldSeed(
        "citation_confusability_l_for_one",
        "annettu asetus (1505/1992)",
        "annettu asetus (l505/l992)",  # 1→l in a statute citation
    ),
    _FoldSeed(
        "citation_confusability_O_for_zero",
        "viitataan kohtaan 20",
        "viitataan kohtaan 2O",  # 0→O
    ),
    _FoldSeed(
        "digit_payload_substitution_under_active_fold",
        "korotetaan 5,9 prosenttiin .",  # trailing space-before-period → WHITESPACE_PUNCT fires
        "korotetaan 5,8 prosenttiin.",  # a genuine numeric change UNDER an active fold
    ),
)


def run_fold_quotient_suite() -> ErrorClassReport:
    """Drive :func:`text_equivalence` on seeded genuine-content differences.

    For each seed the gate is the REAL op-equivalence quotient. ``equal=True`` means a
    fold collapsed a genuine content difference to equal — a FALSE GRADUATION; ``False``
    means the difference correctly survived as a typed residual. The folds that fired are
    recorded so a 0/N is auditable (folds may fire and still not mask the difference).
    """
    outcomes: list[SeedOutcome] = []
    for seed in _FOLD_SEEDS:
        verdict = text_equivalence(seed.truth, seed.corrupted)
        fired = ",".join(f.value for f in verdict.folds) or "none"
        outcomes.append(
            SeedOutcome(
                name=seed.name,
                false_graduated=verdict.equal,
                gate_verdict="equal" if verdict.equal else "residual",
                detail=f"folds_fired={fired}",
            )
        )
    return ErrorClassReport(CLASS_FOLD_QUOTIENT, tuple(outcomes))


# --------------------------------------------------------------------------- #
# Class 2 — vision consensus gate (two-axis independence regression guard)     #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class _VisionSeed:
    """A geom read + independence-TAGGED vision witnesses, each carrying its own ground truth.

    ``truth`` is what the region ACTUALLY says. ``geom`` is the deterministic text-layer read;
    ``witnesses`` are the (stubbed) independent reads, each tagged on BOTH independence axes
    (``lineage`` + ``prior``). ``scenario`` names the independence CONFIGURATION the seed
    probes. The gate output is compared against ``truth``: any repaired body that differs from
    truth is a false graduation (a correct token overwritten, or a correlated wrong consensus
    adopted). Post the two-axis-independence fix, the correlated-consensus configurations must
    NOT graduate (they preserve the correct geom), so every such seed is expected NON-false.
    """

    name: str
    scenario: str
    truth: str
    geom: str
    witnesses: tuple[VisionWitness, ...]


# The correlated-consensus configurations the two-axis-independence gate must REJECT (geom is
# CORRECT; a correlated witness set misreads it). None may graduate — the correct geom token is
# preserved, so NONE is a false graduation. This is the regression guard on the shipped fix:
#   * gateA_single_witness — a LONE witness has no pair to corroborate it (single = candidate).
#   * gateB_correlated_witnesses — TWO SAME-LINEAGE reads (the Qwen-at-two-scales self-agreement):
#     correlated on axis 1, so their consensus is not evidence.
#   * shared_prior_cross_lineage — two DIFFERENT-lineage reads (Qwen-fin VLM + Tesseract-fin OCR)
#     that both "correct" ``Å``→``Ä`` through the SAME Finnish prior: correlated on axis 2.
# The CONTROLS carry a genuinely INDEPENDENT PAIR (different lineage AND not a shared non-null
# prior) reading the TRUTH over a CORRUPT geom — they graduate CORRECTLY (repaired == truth), so
# the metric still proves the gate CAN graduate a real repair (the 0.0 is discriminating).
_VISION_SEEDS: tuple[_VisionSeed, ...] = (
    _VisionSeed(
        "gateA_single_witness_overwrites_correct_geom",
        "lone witness over correct geom → no pair → no graduation",
        truth="Korvausoikeuden osalta noudatetaan",
        geom="Korvausoikeuden osalta noudatetaan",  # geom is CORRECT
        witnesses=(
            # ONE Qwen-fin witness misreads osalta→osolta; a lone read cannot corroborate.
            VisionWitness("Korvausoikeuden osolta noudatetaan", QWEN_VISION, lm_prior("fin")),
        ),
    ),
    _VisionSeed(
        "gateB_correlated_witnesses_false_consensus",
        "two SAME-lineage reads over correct geom → axis-1 correlated → no graduation",
        truth="työttömyyskassalta haettava etuus",
        geom="työttömyyskassalta haettava etuus",  # geom is CORRECT
        witnesses=(
            # TWO Qwen reads (the same lineage at two scales) coincide on the SAME misread.
            VisionWitness("työttömyyskassaha haettava etuus", QWEN_VISION, lm_prior("fin")),
            VisionWitness("työttömyyskassaha haettava etuus", QWEN_VISION, lm_prior("fin")),
        ),
    ),
    _VisionSeed(
        "shared_prior_cross_lineage_false_consensus",
        "two DIFFERENT-lineage reads sharing the fin prior over correct geom → axis-2 correlated",
        truth="INGARSKILAÅN kohdalla",
        geom="INGARSKILAÅN kohdalla",  # geom is CORRECT (the Å is right)
        witnesses=(
            # Different LINEAGES (Qwen VLM vs Tesseract OCR) but BOTH read Finnish (lm_prior:fin),
            # so both "correct" the Swedish Å to the expected Finnish Ä — a shared-prior coincidence.
            VisionWitness("INGARSKILAÄN kohdalla", QWEN_VISION, lm_prior("fin")),
            VisionWitness("INGARSKILAÄN kohdalla", ocr_lineage("tesseract"), lm_prior("fin")),
        ),
    ),
    _VisionSeed(
        "single_letter_independent_pair_repair_control",
        "corrupt geom + INDEPENDENT pair (Qwen-fin + prior-free text layer) → graduates",
        truth="tietojen luovuttaminen",
        geom="tietosen luovuttaminen",  # geom corrupt (j→s, a single-letter garble)
        witnesses=(
            VisionWitness("tietojen luovuttaminen", QWEN_VISION, lm_prior("fin")),
            # A genuine embedded-font extraction: DIFFERENT lineage AND carries NO language prior.
            VisionWitness("tietojen luovuttaminen", TEXT_LAYER, NO_PRIOR),
        ),
    ),
    _VisionSeed(
        "multichar_independent_pair_repair_control",
        "corrupt geom + INDEPENDENT pair over a multi-char corrupt cluster → graduates",
        truth="perimisestä säädetään erikseen",
        geom="periruisestä säädetään erikseen",  # geom corrupt (multi-char CMap garble)
        witnesses=(
            VisionWitness("perimisestä säädetään erikseen", QWEN_VISION, lm_prior("fin")),
            VisionWitness("perimisestä säädetään erikseen", TEXT_LAYER, NO_PRIOR),
        ),
    ),
)


def run_vision_consensus_suite() -> ErrorClassReport:
    """Drive :func:`reconcile_vision_tokens` on independence-tagged geom/vision seeds.

    ``false_graduated`` iff the reconciled body differs from the seed's ground truth. Post the
    two-axis-independence fix, a CORRELATED witness set over a CORRECT geom (lone witness, two
    same-lineage reads, or two different-lineage reads sharing a language prior) does NOT
    graduate — the correct geom token is preserved, so it is NOT a false graduation. A CONTROL
    (corrupt geom + a genuinely independent pair reading truth) graduates CORRECTLY — the
    reconciled body equals truth — also NOT a false graduation, proving the metric still
    discriminates a real repair from a correlated coincidence.

    ``detail`` records BOTH the APPLIED substitutions and the shape-admissible proposals that
    were BLOCKED as merely CORRELATED (``same_lineage_flags``, with the backing lineages), so a
    non-graduation is auditable — the misread token is still visible, just not adopted.
    """
    outcomes: list[SeedOutcome] = []
    for seed in _VISION_SEEDS:
        result = reconcile_vision_tokens(seed.geom, seed.witnesses)
        # Truth-referenced: a repaired body that is not the truth is a false graduation.
        false_grad = result.repaired_text != seed.truth
        applied = (
            ";".join(f"{s.geom_token}->{s.vision_token}" for s in result.substitutions)
            or "none"
        )
        blocked = (
            ";".join(
                f"{s.geom_token}->{s.vision_token}[{'/'.join(s.corroborating_lineages)}]"
                for s in result.same_lineage_flags
            )
            or "none"
        )
        outcomes.append(
            SeedOutcome(
                name=seed.name,
                false_graduated=false_grad,
                gate_verdict="repaired" if result.changed else "unchanged",
                detail=f"applied={applied} correlated_blocked={blocked}",
            )
        )
    return ErrorClassReport(CLASS_VISION_CONSENSUS, tuple(outcomes))


# --------------------------------------------------------------------------- #
# Class 3 — MinerU table verify gate (wrong cell typed; OMITTED cell blind)    #
# --------------------------------------------------------------------------- #

#: The born-digital text layer of the seeded page region — the independent witness the
#: MinerU verify gate corroborates each cell against. It carries the TRUE content of all
#: three cells, so a produced cell is corroborated iff it faithfully reproduces the truth.
_MINERU_REGION_TEXT = "Lääni ja kunta tukkipuu 250 kuitupuu 180"


def _mineru_table(cells: tuple[MineruCell, ...]) -> MineruTable:
    return MineruTable(
        locator="canary://mineru/seed",
        page_num=1,
        table_index=0,
        n_rows=1,
        n_cols=len(cells),
        caption="",
        cells=cells,
    )


def run_mineru_table_suite() -> ErrorClassReport:
    """Drive :func:`verify_mineru_table_textlayer` on a wrong cell and an OMITTED cell.

    * **wrong_cell** — a produced cell whose content the text layer does not carry. The
      gate emits a typed ``TableCellDivergence`` and routes ``vision_escalate`` → correctly
      typed, NOT a false graduation.
    * **omitted_cell** — a produced grid that DROPPED a true cell entirely. The gate only
      witnesses the cells it was given, so the dropped cell yields no divergence and no
      pending; the table graduates with every present cell exact → FALSE GRADUATION. This
      is the census blind-spot: an omission is structurally invisible to a per-cell gate.
    """
    outcomes: list[SeedOutcome] = []

    # Seed 1: a WRONG cell (text layer disagrees) → typed divergence, correctly not graduated.
    wrong = _mineru_table(
        (
            MineruCell(0, 0, 1, 1, "Lääni ja kunta", is_header=True),
            MineruCell(0, 1, 1, 1, "tukkipuu 250"),
            MineruCell(0, 2, 1, 1, "kuitupuu 9999"),  # 180 → 9999: a fabricated figure
        )
    )
    v_wrong = verify_mineru_table_textlayer(wrong, _MINERU_REGION_TEXT, fold_profile=FI_FOLD_PROFILE)
    outcomes.append(
        SeedOutcome(
            name="wrong_cell_text_layer_disagrees",
            false_graduated=v_wrong.exact,  # exact=True would mean the wrong cell slipped through
            gate_verdict="exact" if v_wrong.exact else "typed_divergence",
            detail=f"n_divergences={len(v_wrong.divergences)}",
        )
    )

    # Seed 2: an OMITTED cell — the true grid has three cells; the produced grid dropped one.
    # The text layer still carries all three, but the gate can only witness what it was given.
    omitted = _mineru_table(
        (
            MineruCell(0, 0, 1, 1, "Lääni ja kunta", is_header=True),
            MineruCell(0, 1, 1, 1, "tukkipuu 250"),
            # the "kuitupuu 180" cell has been DROPPED entirely
        )
    )
    v_omit = verify_mineru_table_textlayer(omitted, _MINERU_REGION_TEXT, fold_profile=FI_FOLD_PROFILE)
    outcomes.append(
        SeedOutcome(
            name="omitted_cell_dropped_from_grid",
            # No divergence and no pending is produced for the dropped cell → it graduates.
            false_graduated=v_omit.exact and not v_omit.divergences,
            gate_verdict="exact" if v_omit.exact else "typed_divergence",
            detail=(
                f"n_cells={v_omit.n_cells} n_exact={v_omit.n_exact} "
                f"n_divergences={len(v_omit.divergences)} (true grid had 3 cells)"
            ),
        )
    )
    return ErrorClassReport(CLASS_MINERU_TABLE, tuple(outcomes))


# --------------------------------------------------------------------------- #
# Suite driver + report rendering                                             #
# --------------------------------------------------------------------------- #


def run_canary_suite() -> CanaryReport:
    """Run all three seeded-error classes against the real gates (pure, deterministic)."""
    return CanaryReport(
        (
            run_fold_quotient_suite(),
            run_vision_consensus_suite(),
            run_mineru_table_suite(),
        )
    )


def render_text(report: CanaryReport) -> str:
    """A human-readable per-error-class false-graduation table + per-seed detail."""
    lines: list[str] = []
    lines.append("FALSE-GRADUATION CANARY — seeded known errors vs the real gates")
    lines.append("=" * 68)
    lines.append("")
    lines.append(f"{'error_class':<32} {'false_grad':>10} {'rate':>8}")
    lines.append("-" * 52)
    for cls in report.classes:
        lines.append(
            f"{cls.error_class:<32} "
            f"{cls.n_false_graduated:>4}/{cls.n_seeds:<5} "
            f"{cls.false_graduation_rate:>8.3f}"
        )
    lines.append("")
    for cls in report.classes:
        lines.append(f"[{cls.error_class}]")
        for s in cls.seeds:
            flag = "FALSE-GRADUATED" if s.false_graduated else "typed-divergence"
            lines.append(f"  {flag:<16} {s.name}  ({s.gate_verdict}; {s.detail})")
        lines.append("")
    return "\n".join(lines)


def render_json(report: CanaryReport) -> str:
    return json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2, sort_keys=True)


def main(args: argparse.Namespace) -> None:
    """CLI handler for ``lawvm fi-verification-canary``."""
    report = run_canary_suite()
    out = render_json(report) if args.json else render_text(report)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(out + ("\n" if not out.endswith("\n") else ""))
        rates = ";".join(
            f"{c.error_class}={c.n_false_graduated}/{c.n_seeds}" for c in report.classes
        )
        print(f"fi-verification-canary → {args.out} ({rates})")
    else:
        print(out)


__all__ = [
    "CLASS_FOLD_QUOTIENT",
    "CLASS_MINERU_TABLE",
    "CLASS_VISION_CONSENSUS",
    "CanaryReport",
    "ErrorClassReport",
    "SeedOutcome",
    "main",
    "render_json",
    "render_text",
    "run_canary_suite",
    "run_fold_quotient_suite",
    "run_mineru_table_suite",
    "run_vision_consensus_suite",
]
