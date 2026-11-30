"""CTSF gate jurisdiction corpus scoring and PRIMARY CLI .

Anchor-manifest glue for FI/EE/UK/EU/NZ/SE/NO/US corpora. Pure diff logic lives in
``lawvm.core.ctsf_gate``; this module wires real corpora and exposes :func:`main`.
"""

import json
import logging
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from lawvm.contracts import WireValue
from lawvm.core.ctsf_corpus_cache import detach_count_score, memoize_default_corpus
from lawvm.core.ctsf_gate import (
    FAIL_FAMILIES,
    GATE_BASELINE_PATH,
    GATE_VERSION,
    GateResult,
    _load_baseline_residuals,
    _repo_root,
    emit_verdict_signals,
    format_report,
    load_baseline,
    residual_set_diff_gate,
)
from lawvm.core.ctsf_residual_report import RESIDUAL_VERDICT_FAMILIES

if TYPE_CHECKING:
    from farchive import Farchive

    from lawvm.estonia.replay import EEPitResult
    from lawvm.tools.ee_anchor_manifest import AnchorObservation, EEAnchorRef
    from lawvm.tools.op_diff import TargetDump

_LOG = logging.getLogger(__name__)

# Secondary fail-closed audit — the family-typing MIS-TYPING canary.
#
# The primary gate is a diff over the CTSF residual VERDICT (a family-count
# multiset). It fails only when a NEW ``replay_bug`` / ``unknown`` family count
# appears. That makes it blind to ONE failure mode: a genuine, materialized replay
# defect whose per-frontend classifier MIS-TYPED it into a non-failing family
# (e.g. NZ's old fail-open ``accepted_non_executable_frontier`` default, US's old
# ``oracle_suspect`` length-ratio launder, EU's old blanket ``manual_frontier``).
# Such a defect never increments a FAIL family, so it rides a benign family to a
# green gate — exactly the anti-slop hole this audit closes.
#
# The audit is INDEPENDENT of the classifier's ``family`` verdict: it re-derives
# billability from the residual's ``rule_id`` (the raw diagnostic of WHAT the
# kernel observed) via a canonical registry of rule ids whose evidence is a
# genuine, landed replay-direction defect. Any residual carrying such a rule id
# but typed into a NON-failing family is a mis-typing and is surfaced.
# ---------------------------------------------------------------------------

def canonical_billable_replay_defect_rule_ids() -> frozenset[str]:
    """Rule ids whose EVIDENCE is a genuine, materialized replay-direction defect.

    These MUST be typed into a FAIL family (``replay_bug`` / ``unknown``). The set
    is the INDEPENDENT witness the secondary family-typing audit uses — curated
    from the canonical owners across frontends and derived from the diagnostic
    (what the kernel observed), NOT from the classifier's family label. So a
    frontend classifier that mis-types one of these into a benign family is caught.
    Lazy-imported to avoid an import cycle with the jurisdiction kernels.
    """
    from lawvm.new_zealand.actual_replay import (
        NZ_ACTUAL_REPLAY_REFUSED_MATERIALIZED_SLICE_DIVERGES_RULE_ID,
        NZ_ACTUAL_REPLAY_REFUSED_OP_DRY_RUN_RESIDUAL_RULE_ID,
    )
    from lawvm.new_zealand.dry_run_oracle import (
        NZ_DRY_RUN_ORACLE_REPEAL_TARGET_DIVERGES_RULE_ID,
    )
    from lawvm.us_federal.dry_run import (
        US_DRY_RUN_RESIDUAL_OVER_MATERIALIZED_MIS_ROUTE_RULE_ID,
    )

    return frozenset(
        {
            # NZ actual-replay: a materialized mutation disagreed with the oracle.
            NZ_ACTUAL_REPLAY_REFUSED_OP_DRY_RUN_RESIDUAL_RULE_ID,
            NZ_ACTUAL_REPLAY_REFUSED_MATERIALIZED_SLICE_DIVERGES_RULE_ID,
            # NZ whole-tree: at a node we repealed, the oracle is NOT a tombstone.
            NZ_DRY_RUN_ORACLE_REPEAL_TARGET_DIVERGES_RULE_ID,
            # US: an over-materialized mis-route on an unchanged section.
            US_DRY_RUN_RESIDUAL_OVER_MATERIALIZED_MIS_ROUTE_RULE_ID,
        }
    )

# The REAL #183 touch-relation corpus — the gate's production corpus.
#
# An explicit, content-pinned list of FI statute ids. For each, the #183
# ``fi_anchor_manifest`` attribution engine scores every published-consolidation
# anchor over the statute's life and emits typed ``TouchObservation`` verdicts,
# which project 1:1 onto the CTSF residual families. This is the honest corpus the
# gate measures — real published consolidations, not synthetic pairs.
#
# The list is FROZEN in code (membership is content-pinned; no live enumeration) and
# curated to exercise every residual family the gate reasons over, INCLUDING the two
# billable FAIL families the honest metric exists to expose: the touch relation
# localizes a real ``replay_bug`` (persistent-post-touch divergence) and ``unknown``
# (untyped divergence) on ``1969/10``. Those are acknowledged in the frozen baseline
# as the current state — the gate FAILs on NEW ones vs it, never hides the standing
# ones. Selection is documented (which family each carries) so a reader can audit the
# coverage; a data refresh that moves the set is a preregistered event.
# ---------------------------------------------------------------------------


# Jurisdiction of the FI real corpus. FI was the first #183 touch-relation
# attribution engine (``fi_anchor_manifest``); EE (``ee_anchor_manifest``, #205), UK
# (``uk_anchor_manifest``, #205), and EU (``eu_anchor_manifest``, #204 — flipped to
# the REAL oracle-touch model over published sector-0 consolidations by #221, with a
# conserved-apply fallback lane for the one zero-consolidation base) each have their
# own analogue and participate as the SECOND / THIRD / FOURTH
# jurisdiction corpora below.
# See the current real-anchor corpus gate contract.
REAL_ANCHOR_JURISDICTION = "finland"

# The frozen, content-pinned statute-id corpus. Sorted, explicit — the corpus
# membership is part of the "frozen anchors" input the design mandates. Each entry
# is annotated with the residual family(ies) it contributes at freeze time so the
# coverage is auditable (counts live in the committed baseline, not here).
REAL_ANCHOR_CORPUS_SIDS: tuple[str, ...] = (
    "1966/258",   # oracle_editorial_pathology + temporal_mismatch (2 anchors, 22 obs)
    "1969/10",    # replay_bug(1) + unknown(2) + oracle_editorial_pathology(8) — the
    #               headline: real billable residuals the touch relation localizes
    "1978/734",   # temporal_mismatch (commensurability-suspect anchors)
    "1987/380",   # oracle_editorial_pathology + temporal_mismatch
    "1990/845",   # temporal_mismatch
    "1999/731",   # scored, clean (no observation) — carries a clean real sid
    "2000/812",   # oracle_editorial_pathology + temporal_mismatch (10 anchors)
    "2002/1248",  # temporal_mismatch
    "2011/1287",  # scored, clean — a second clean real sid
)


# ---------------------------------------------------------------------------
# The REAL #183 touch-relation corpus — ESTONIA .
#
# EE anchors are the published Riigi Teataja *terviktekst* versions of a statute
# family (``grupi_id``): a content-addressed consolidated-text snapshot at one
# effective date, exactly analogous to Finland's consolidation snapshots. For each
# grupi_id the ``ee_anchor_manifest`` attribution engine replays base→as_of per
# anchor and emits typed ``TouchObservation`` verdicts that project 1:1 onto the
# same CTSF residual families (via the shared ``_VERDICT_TO_FAMILY``). The gate
# diffs THAT set against the frozen EE baseline.
#
# This corpus is curated to be 0-BILLABLE (no replay_bug/unknown) — the honest
# steady state, mirroring the FI baseline. It DOES exercise the typed non-billable
# lane (``1055878`` carries ``oracle_editorial_pathology``). Two deep multi-amendment
# EE chains that once surfaced genuine replay text-preservation bugs (``1022254`` §2,
# ``1048615`` §1) were the #205 excluded defects; #208 FIXED both at the root (nested
# „…" quote handling in the EE amendment-instruction parser and the omnibus intro-
# fragment title matcher), proved byte-exact against the oracle across every window,
# and PROMOTED them into this frozen 0-billable corpus — the metric convicted, the
# fix cleared the conviction. See the maintained #208 deliverable report.
# ---------------------------------------------------------------------------

REAL_ANCHOR_EE_JURISDICTION = "estonia"

# The frozen, content-pinned EE grupi_id corpus (sorted, explicit — membership is
# part of the frozen input). Each is a real statute family with a genuine amendment
# chain that replays; annotated with the residual family it contributes at freeze.
REAL_ANCHOR_EE_CORPUS_SIDS: tuple[str, ...] = (
    "1000509",   # scored clean (1 window)
    "1000762",   # scored clean (1 window)
    "1002539",   # scored clean (1 window)
    "1010163",   # scored clean (1 window)
    "1010901",   # scored clean (1 window)
    "1022254",   # scored clean (2 windows) — was a genuine replay bug (#208): §2's
    #               inserted COFOG clause was truncated at a nested „…" quote; fixed
    #               in the EE amendment-instruction parser, now byte-matches oracle
    "1048615",   # scored clean (5 windows) — was a genuine replay bug (#208): the
    #               omnibus §14 „punktiga 18" list-item insert was orphaned because
    #               the target statute's own nested-quote title failed intro-fragment
    #               matching; fixed, all 5 windows now byte-match oracle
    "1053073",   # scored clean (2 windows — multi-anchor touch relation)
    "1055383",   # scored clean (1 window)
    "1055878",   # oracle_editorial_pathology(2) — the typed non-billable WARN lane
    "1057989",   # scored clean (2 windows — multi-anchor touch relation)
)

# The committed EE baseline artifact (frozen, sibling of the FI one).
GATE_EE_BASELINE_PATH = Path("tests/data/ctsf_gate_ee_residual_baseline.json")


# ---------------------------------------------------------------------------
# The REAL #183 touch-relation corpus — UNITED KINGDOM .
#
# A UK anchor is the genuine content-addressed replay WINDOW published per act:
# ``enacted`` (the statute as originally enacted — the replay base) → ``current`` (the
# single revised/consolidated in-force oracle — the as_of). UK does NOT publish an
# enumerable effective-date-addressed chain of consolidated versions (verified: 0
# dated PIT locators in the Farchive; the multiple observations of a ``/data.xml``
# locator are wall-clock CRAWL timestamps, not legal effective dates), so — unlike
# EE's multi-version terviktekst chain — each UK act is a 2-node replay chain
# (enacted, current). For each act the ``uk_anchor_manifest`` attribution engine
# replays enacted→current and emits typed ``TouchObservation`` verdicts that project
# 1:1 onto the same CTSF residual families (via the shared ``_VERDICT_TO_FAMILY``).
# The gate diffs THAT set against the frozen UK baseline.
#
# UK's per-key surface is eId PRESENCE (canonicalized + normalized via
# ``normalize_uk_replay_compare_eids``) — UK's own commensurable compare-eId surface,
# NOT byte-exact per-eId text (documented in uk_anchor_manifest: UK text is only an
# averaged ratio in uk-bench, never a per-key binary). This preserves the same-
# dimension-touch principle: a penalized eId (absent from replay) that replay TOUCHED
# (added/removed in the window) and left diverged is a candidate replay bug; one
# replay never touched is oracle-side.
#
# This corpus is curated 0-BILLABLE (no replay_bug/unknown) — the honest steady state,
# mirroring FI/EE. UK acts whose enacted→current replay surfaces GENUINE billable
# residuals (a replay-touched eId the oracle carries that replay drops) are
# DELIBERATELY EXCLUDED from the baseline: those are real defects to fix, not to freeze
# — leaving them convicting is the point of the metric. See the maintained
# deliverable report for the itemized excluded-bug list.
# ---------------------------------------------------------------------------

REAL_ANCHOR_UK_JURISDICTION = "united_kingdom"

# The frozen, content-pinned UK statute-id corpus (sorted, explicit — membership is
# part of the frozen input). Each is a real act with a genuine amendment chain that
# replays enacted→current 0-billable; annotated with the residual family it
# contributes at freeze time so the coverage is auditable.
REAL_ANCHOR_UK_CORPUS_SIDS: tuple[str, ...] = (
    "asp/2010/3",     # oracle_editorial_pathology(96) — Scottish act, WARN lane
    "nia/2000/4",     # oracle_editorial_pathology(11) — NI act, cross-type coverage
    "ukpga/1971/38",  # oracle_editorial_pathology(49)
    "ukpga/1990/10",  # oracle_editorial_pathology(59)
    "ukpga/2000/12",  # oracle_editorial_pathology(6)
    "ukpga/2010/10",  # oracle_editorial_pathology(13)
    "ukpga/2010/17",  # scored clean (perfect enacted→current replay, 0 obs)
    "ukpga/2012/14",  # oracle_editorial_pathology(64)
    "ukpga/2020/1",   # scored clean (perfect enacted→current replay, 0 obs)
)

# The committed UK baseline artifact (frozen, sibling of the FI/EE ones).
GATE_UK_BASELINE_PATH = Path("tests/data/ctsf_gate_uk_residual_baseline.json")


# ---------------------------------------------------------------------------
# The REAL touch-relation corpus — EUROPEAN UNION .
#
# EU joined the gate (#204) on a WEAKER surface than FI/EE/UK — the conserved
# apply fold's own invariant over single (amender, base) windows — because the EU
# Cellar Farchive then stored NO sector-0 consolidation and NO dated amendment
# DAG: there was no published oracle to diff against. #221 CLOSED that gap and
# FLIPPED EU onto the same oracle-touch surface FI/EE/UK/NZ use:
#
#   * ``scripts/acquire_eu_consolidations.py`` stored the 75 PUBLISHED dated
#     sector-0 consolidations of 8 of the 9 frozen bases offline
#     (``cellar://celex/{base}/{YYYYMMDD}/eng/fmx4``);
#   * the dated amendment DAG of those bases is frozen as a content-pinned edge
#     table in ``eu_anchor_manifest`` (``REAL_ANCHOR_EU_AMENDMENT_CLOSURE``);
#   * per stored consolidation ``(base, as_of)`` the MULTI-AMENDER PIT closure is
#     replayed (graft base → lower every amender effective by as_of → legal
#     ordering → conserved apply fold) and diffed per-article against the stored
#     consolidation; Finland's NEUTRAL ``attribute_divergences`` types every
#     divergence via the touch relation (the shared ``_VERDICT_TO_FAMILY``).
#
# The consolidation stays an EDITORIAL witness ("no legal value" — the
# ``eu_oracle_divergence`` honesty regime): divergences are TYPED, never repaired
# toward. Anchors whose closure window is not fully replayable (missing amender
# bytes / unlowered instructions / typed op-skips) are commensurability-marked so
# their divergences type ``temporal_mismatch`` — replay knows it under-applied,
# so no side is convicted there; each gap cause is ALSO a typed ``cnf_unsupported``
# / ``temporal_mismatch`` EU observation, so the capability/acquisition frontier
# is explicit in the residual set, never buried. Apply RAISEs and conservation
# violations stay BILLABLE (replay_bug / unknown) over the full closure replay.
#
# The metric earned its keep at the flip: the very first fully-covered window
# (32022R2309@20230216) convicted TWO genuine replay bugs the conserved-apply
# lane had scored "clean" — an omnibus cross-target misapplication (32023R0331's
# Regulation-356/2010 instruction landing in 2309's Article 4) and the quoted
# payload carrying its own "Article N" heading + the instruction's trailing
# period. All were fixed at ROOT (``fmx4_amendment_grammar``: foreign-target
# guard, heading strip, QUOT.END payload boundary), after which that window is
# byte-clean on the commensurable surface. The frozen baseline is 0-billable.
# ---------------------------------------------------------------------------

REAL_ANCHOR_EU_JURISDICTION = "european_union"

# The 8 oracle-touch bases (published consolidations stored) live in
# ``eu_anchor_manifest.REAL_ANCHOR_EU_ORACLE_BASES`` together with the frozen
# closure table; imported lazily inside ``score_eu_real_corpus`` (the manifest
# module imports replay machinery the gate's unit surface must not pay for).

# The conserved-apply FALLBACK lane — DOCUMENTED: ``32017R1576`` has ZERO
# published sector-0 consolidations (verified live at #221 acquisition), so no
# oracle-touch surface exists for it; its replay window keeps the #204
# conserved-apply invariant scoring. The other 9 #204 chains were SUPERSEDED by
# the oracle-touch surface (their bases' full multi-amender closures — a strict
# superset of those single windows — are now replayed per consolidation anchor,
# with the same apply-raise / conservation billables still enforced).
#
# DIRECTION CORRECTION (#221): #204 froze this window INVERTED
# (``("32014R0540", "32017R1576")`` — 540/2014 "amending" 2017/1576). Legally
# 2017/1576 amends 540/2014 (sound-level regulation), and the old lane's
# ``cnf_unsupported(1)`` was a FALSE-POSITIVE op (a substantive 540/2014 article
# mis-lowered as an amendment, then typed-skipped at apply) that the #221
# omnibus foreign-target guard now suppresses at lowering. The corrected window
# currently lowers 0 ops — 2017/1576 uses the multi-point single-article
# instruction shape ("Regulation (EU) No 540/2014 is amended as follows: (1) …")
# the grammar does not yet iterate — so it scores a typed, VISIBLE
# ``cnf_unsupported`` curation row (an ERROR-status chain is never a silent
# clean; see ``score_eu_real_corpus``).
REAL_ANCHOR_EU_CORPUS_CHAINS: tuple[tuple[str, str], ...] = (
    ("32017R1576", "32014R0540"),  # cnf_unsupported(1) — zero-op lowering gap row
)

# The committed EU baseline artifact (frozen, sibling of the FI/EE/UK ones).
GATE_EU_BASELINE_PATH = Path("tests/data/ctsf_gate_eu_residual_baseline.json")


@dataclass(frozen=True, slots=True)
class EUCorpusScore:
    """Diagnostics-preserving EU CTSF score.

    ``residuals`` is the historical gate input. ``typed_skip_bucket_counts`` is
    a diagnostics-only I1 account over EU typed-op skips; it never changes the
    residual-set diff gate semantics.
    """

    residuals: dict[str, dict[str, int]]
    typed_skip_bucket_counts: dict[str, dict[str, int]]


def _detach_eu_corpus_score(result: EUCorpusScore) -> EUCorpusScore:
    """Reconstruct both mutable diagnostic maps of the EU score carrier."""

    if type(result) is not EUCorpusScore:
        raise TypeError("EU corpus score must be exactly EUCorpusScore")
    return EUCorpusScore(
        residuals=detach_count_score(result.residuals),
        typed_skip_bucket_counts=detach_count_score(result.typed_skip_bucket_counts),
    )


def eu_anchor_corpus_available() -> bool:
    """True iff the EU Cellar Farchive backing the EU real corpus is present.

    Scoring the EU #204 corpus re-derives the replay-conservation residual per window
    via offline replay, which reads the EU Cellar Farchive. When it is absent (a
    corpus-free CI checkout) the EU real-corpus tests SKIP; the gate's unit surface
    stays corpus-free and always runs.
    """
    try:
        from lawvm.tools.eu_anchor_manifest import _default_db

        return _default_db().exists()
    # An availability PROBE: any archive-open failure legitimately means "corpus
    # absent" (tests skip; the CLI reports the frozen baseline).
    # lawvm-failloud: corpus-availability probe; absence is the answer, not an error
    except Exception:  # noqa: BLE001
        return False


def _eu_bucket_summary_dict(summaries: Iterable[Any]) -> dict[str, int]:
    """Project typed skip bucket summaries into a stable JSON/count shape."""
    return {
        str(summary.skip_bucket): int(summary.count)
        for summary in summaries
        if int(summary.count)
    }


@memoize_default_corpus(detach=_detach_eu_corpus_score)
def score_eu_real_corpus_account(
    chains: Iterable[tuple[str, str]] | None = None,
) -> EUCorpusScore:
    """Score the EU corpus into residuals plus diagnostics-only skip buckets.

    TWO lanes, one diffable set:

    * ORACLE-TOUCH (primary, #221): for each base in
      ``eu_anchor_manifest.REAL_ANCHOR_EU_ORACLE_BASES``, replay the multi-amender
      PIT closure against every STORED published consolidation and project the
      typed touch/gap observations into their CTSF residual families
      (``EUOracleAttribution.family_counts`` — FI's neutral verdict map for the
      touch relation, the EU verdict map for the closure-gap/billable extras).
      The sid is the base CELEX.
    * CONSERVED-APPLY FALLBACK (#204, documented): for each ``(amender, base)``
      in ``REAL_ANCHOR_EU_CORPUS_CHAINS`` (bases with ZERO published
      consolidations), score the apply-fold conservation invariant as before.
      The sid stays ``amender->base``.

    ``residuals`` preserves the same diffable ``{sid: {family: count}}`` shape
    as :func:`score_eu_real_corpus`. ``typed_skip_bucket_counts`` is a sibling
    diagnostics-only account over EU typed-op skips, keyed by the same sid and
    projected from typed evidence carriers rather than rendered strings.
    Deterministic in sid order. Reads the EU Cellar Farchive (offline replay);
    deterministic given the frozen corpus bytes + the frozen closure table.

    ``chains`` overrides the FALLBACK lane only (kept for the synthetic-set
    callers/tests); the oracle-touch bases are always scored.
    """
    from farchive import Farchive

    from lawvm.tools.eu_anchor_manifest import (
        _VERDICT_TO_FAMILY as _EU_VERDICT_TO_FAMILY,
        _default_db as _eu_default_db,
        EUChainRef,
        REAL_ANCHOR_EU_ORACLE_BASES,
        attribute_base_consolidations,
        attribute_chain,
        summarize_eu_typed_op_skip_buckets,
    )

    corpus = tuple(chains) if chains is not None else REAL_ANCHOR_EU_CORPUS_CHAINS
    # Open ONE archive handle for the whole corpus so each window's replay reuses it.
    archive = Farchive(str(_eu_default_db()), readonly=True)
    try:
        out: dict[str, dict[str, int]] = {}
        skip_buckets: dict[str, dict[str, int]] = {}
        for oracle_base in REAL_ANCHOR_EU_ORACLE_BASES:
            oracle_attr = attribute_base_consolidations(oracle_base, archive=archive)
            out[oracle_attr.sid] = oracle_attr.family_counts()
            buckets = _eu_bucket_summary_dict(oracle_attr.typed_skip_bucket_counts())
            if buckets:
                skip_buckets[oracle_attr.sid] = buckets
        for amender, base in corpus:
            attr = attribute_chain(EUChainRef(amender=amender, base=base), archive=archive)
            families: dict[str, int] = {}
            for obs in attr.observations:
                family = _EU_VERDICT_TO_FAMILY[obs.verdict]
                families[family] = families.get(family, 0) + 1
            if attr.status != "OK" and not attr.observations:
                # A window that could not replay at all (base not graftable /
                # amender not stored / zero ops lowered) must NEVER project to
                # an empty — clean-looking — row: it is a typed, visible
                # capability/curation gap (non-billable), not an agreement.
                families["cnf_unsupported"] = families.get("cnf_unsupported", 0) + 1
            out[attr.sid] = {fam: n for fam, n in sorted(families.items()) if n}
            buckets = _eu_bucket_summary_dict(
                summarize_eu_typed_op_skip_buckets(attr.observations)
            )
            if buckets:
                skip_buckets[attr.sid] = buckets
        return EUCorpusScore(
            residuals=dict(sorted(out.items())),
            typed_skip_bucket_counts=dict(sorted(skip_buckets.items())),
        )
    finally:
        archive.close()


def score_eu_real_corpus(
    chains: Iterable[tuple[str, str]] | None = None,
) -> dict[str, dict[str, int]]:
    """Score the EU corpus into the historical residual-set gate shape."""
    return score_eu_real_corpus_account(chains).residuals


def _eu_baseline_payload(
    residuals: dict[str, dict[str, int]],
    *,
    typed_skip_bucket_counts: dict[str, dict[str, int]] | None = None,
) -> dict[str, Any]:
    total = sum(
        count for families in residuals.values() for count in families.values()
    )
    from lawvm.tools.eu_anchor_manifest import REAL_ANCHOR_EU_ORACLE_BASES

    return {
        "_doc": (
            "CTSF residual-set-diff gate baseline — EUROPEAN UNION (#183/#204/#221). "
            "Frozen typed-residual set of the REAL EU corpus, keyed {sid: {family: "
            "count}} with only non-zero families retained. TWO lanes: (1) the #221 "
            "ORACLE-TOUCH lane (corpus_oracle_bases, sid = base CELEX) — per stored "
            "PUBLISHED sector-0 consolidation the multi-amender PIT closure is "
            "replayed offline and diffed per-article against the consolidation; "
            "Finland's neutral touch-relation calculus types every divergence "
            "(oracle_editorial_pathology / temporal_mismatch for commensurability-"
            "limited gap windows), closure acquisition/lowering gaps are explicit "
            "typed cnf_unsupported/temporal_mismatch rows, and apply RAISEs / "
            "conservation violations stay billable; (2) the #204 conserved-apply "
            "FALLBACK lane (corpus_chains, sid = amender->base) for the one base with "
            "ZERO published consolidations (32017R1576). The consolidation is an "
            "EDITORIAL witness (no legal value) — divergences are typed, never "
            "repaired toward. The gate FAILs iff a NEW replay_bug/unknown residual "
            "appears vs this set; WARNs on a typed non-billable move. This corpus is "
            "0-BILLABLE at freeze: the flip itself convicted two genuine replay bugs "
            "(omnibus cross-target misapplication + quoted-payload boundary defects "
            "on 32022R2309@20230216) which were fixed at root in "
            "fmx4_amendment_grammar before freezing. The EU amender-acquisition lane: "
            "the 3 truly-missing amenders + 34 wrong-manifestation-item stores (a DOC "
            "envelope / ANNEX member / TIFF stored in lieu of the ACT body) were "
            "durably re-acquired ACT-rooted via eu_acquire.resolve_act_body's sibling-"
            "DOC_N walk (scripts/acquire_eu_amenders.py); every newly-applied "
            "instruction was adjudicated — several windows moved TOWARD the oracle "
            "(temporal_mismatch dropped) and the rest surfaced as VISIBLE typed "
            "cnf_unsupported lowering gaps — keeping the corpus 0-BILLABLE (0 new "
            "replay_bug/unknown). 2026-07-08 EU payload-boundary repair: the "
            "32015R0340 Article 9 witness exposed that QUOT.S payload collection "
            "stopped at an inner quote around the defined term, dropping the "
            "operative definition tail for 32012R0923 Article 2 point 104. "
            "Matching the outer QUOT.START/QUOT.END pair fixed the deterministic "
            "payload loss (unknown returns to 0; 32012R0923 cnf_unsupported 23→10 "
            "and temporal_mismatch 36→35; corpus residual total 1043→1021) and "
            "persisted the non-gating typed_skip_bucket_counts census. 2026-07-08 "
            "EU ALINEA subparagraph-coordinate repair: the 32013R1022 → "
            "32010R1093 witness exposed that PARAG>ALINEA encoded legal "
            "subparagraphs as P/LIST/P/P blocks, so targets like "
            "article:1/paragraph:5/subparagraph:2 missed. The grafter now "
            "materializes those P/LIST/P groups as subparagraph coordinates when "
            "the post-list P is a new uppercase/digit-starting subparagraph, while "
            "lowercase post-list continuations remain flat (protecting 32022R2309 "
            "Articles 6/9). This closes 34 target_kind_label_absent skips "
            "(32010R1093 cnf_unsupported 117→83; corpus residual total "
            "1021→987) with billable residuals still 0. 2026-07-08 EU insert "
            "parent-prefix repair: the 32013R1022 → 32010R1093 witnesses "
            "32013R1022-1.11 and -1.24 showed that INSERT parent paths "
            "(article:8 and article:29/paragraph:2) existed under unnamed "
            "DIVISION wrappers, but exact body-root resolution rejected them as "
            "parent_unresolved/parent_scope_unresolved. INSERT now binds a "
            "unique requested parent suffix under its declared first scope, "
            "leaving unscoped lookalike hijacks rejected. This closes 62 more "
            "32010R1093 cnf_unsupported skips and moves 16 temporal mismatch "
            "rows toward the oracle (corpus residual total 987→905), billable "
            "residuals still 0. 2026-07-08 EU nested alpha point repair: the "
            "32016R1185 → 32012R0923 witness showed that 'points (a), (b) and "
            "(c) of point 90' lowered as top-level Article 2 points a/b/c, while "
            "the base FMX4 encoded those alpha children under numeric point 90. "
            "The grafter now materializes explicitly encoded nested alpha LIST "
            "children under their numeric point, and the NP grammar carries the "
            "'of point 90' parent context into the lowered target. This closes "
            "the remaining three 32012R0923 target_kind_label_absent skips "
            "(cnf_unsupported 10→7; corpus residual total 905→902), billable "
            "residuals still 0. 2026-07-08 EU point-of-article repeal repair: "
            "the 32011R0057 → 32009R0754 witness said 'Point (h) of Article 1 "
            "is deleted', but the broad whole-article repeal recognizer read "
            "the embedded Article 1 citation as the target and deleted the host "
            "article. The grammar now recognizes this source shape as a point "
            "repeal before whole-article repeal, preserving Article 1 for "
            "32012R1040 point j/k/l inserts and 32013R1182 point b/j repeals. "
            "This closes five 32009R0754 typed skips (cnf_unsupported 7→2; "
            "corpus residual total 902→897), billable residuals still 0. "
            "2026-07-08 EU paragraph-of-article replacement repair: the "
            "32011R1295 → 32009R1284 witness said 'Paragraph (1) of Article 4 "
            "is replaced', but the broad whole-article recognizer read the "
            "embedded Article 4 citation as the target and flattened the host "
            "article. The grammar now recognizes this source shape as a "
            "paragraph replacement before whole-article replacement, preserving "
            "Article 4 for 32013R0049 point g/h inserts. This closes two "
            "32009R1284 typed skips (cnf_unsupported 21→19; corpus residual "
            "total 897→895), billable residuals still 0. 2026-07-08 EU "
            "sole-annex target guard: the 32013R0517 → 32009R1284 witness said "
            "'The following Regulations are amended as set out in the Annex', "
            "which does not name a base-annex coordinate. The grammar now emits "
            "a typed annex_extraction_gap instead of minting an executable bare "
            "@supplements annex: target. This removes the empty_target_label "
            "typed skip (32009R1284 cnf_unsupported 19→18; corpus residual "
            "total 895→894), billable residuals still 0. 2026-07-08 EU "
            "annex-context insert root repair: the 32024R1143 → 32019R0787 "
            "witnesses insert points into Annex I, and lowering now roots "
            "annex-context NP insert targets in @supplements while replay "
            "resolves such inserts against the supplements tree when present. "
            "The frozen 32019R0787 bytes still lack Annex I, so the three "
            "skips remain non-billable cnf_unsupported but move from "
            "parent_unresolved to annex_lane_target_absent; corpus residual "
            "total remains 894, billable residuals still 0. 2026-07-08 EU "
            "quoted article-subtitle metadata repair: the 32013R1022 → "
            "32010R1093 witness exposed that quoted whole-article payloads "
            "included STI.ART subtitles (for example Articles 20a/49a/52a) in "
            "replay body text, while the EU grafter treats STI.ART like TI.ART "
            "as article metadata. Structural payload extraction now excludes "
            "STI.ART, moving 32010R1093 temporal_mismatch 546→431, with smaller "
            "same-family movements in 32008R0692 (70→69), 32012R0923 (35→28), "
            "and 32019R0787 (43→42); corpus residual total 894→770; billable "
            "residuals still 0 and typed-skip buckets unchanged. Regenerate "
            "with `uv run python "
            "-m lawvm.tools.ctsf_gate --update-eu-baseline` (needs the EU Cellar "
            "Farchive) after a legitimate, reviewed corpus/projection change — a "
            "preregistered predict-then-compare event, never a silent baseline move."
        ),
        "gate_version": GATE_VERSION,
        "jurisdiction": REAL_ANCHOR_EU_JURISDICTION,
        "corpus_oracle_bases": list(REAL_ANCHOR_EU_ORACLE_BASES),
        "corpus_chains": [list(c) for c in REAL_ANCHOR_EU_CORPUS_CHAINS],
        "families": list(RESIDUAL_VERDICT_FAMILIES),
        "fail_families": list(FAIL_FAMILIES),
        "total_residuals": total,
        "typed_skip_bucket_counts": typed_skip_bucket_counts or {},
        "residuals": residuals,
    }


def load_eu_baseline(path: Path | None = None) -> dict[str, dict[str, int]]:
    """Load the frozen EU typed-residual baseline ({sid: {family: count}})."""
    p = path if path is not None else _repo_root() / GATE_EU_BASELINE_PATH
    return _load_baseline_residuals(p, baseline_name="EU")


def write_eu_baseline(
    residuals: dict[str, dict[str, int]] | None = None, path: Path | None = None
) -> Path:
    """Write the frozen EU typed-residual baseline. Regeneration entrypoint.

    Defaults to snapshotting the REAL EU corpus (``score_eu_real_corpus()``). Reads
    the EU Cellar Farchive; pass ``residuals`` to write a precomputed set (corpus-free).
    """
    p = path if path is not None else _repo_root() / GATE_EU_BASELINE_PATH
    if residuals is None:
        score = score_eu_real_corpus_account()
        payload = _eu_baseline_payload(
            score.residuals,
            typed_skip_bucket_counts=score.typed_skip_bucket_counts,
        )
    else:
        payload = _eu_baseline_payload(residuals)
    p.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return p


def run_eu_gate_report(baseline_path: Path | None = None) -> GateResult:
    """Score the REAL EU corpus and diff it against the frozen EU baseline.

    Reads the EU Cellar Farchive (the EU corpus is scored via offline replay).
    Deterministic given the frozen corpus bytes. Returns the :class:`GateResult`; the
    fail-red enforcement lives in :func:`run_gate` / :func:`main` (which gate ALL four
    corpora).
    """
    current = score_eu_real_corpus()
    baseline = load_eu_baseline(baseline_path)
    return residual_set_diff_gate(current, baseline)


# ---------------------------------------------------------------------------
# The REAL touch-relation corpus — NEW ZEALAND .
#
# The NZ analogue of EE/UK: ``nz_anchor_manifest`` replays NZ's dated PIT
# archived-version chain and emits typed ``TouchObservation``s whose verdict projects
# into the shared CTSF residual family. The gate scores THAT set against the frozen NZ
# baseline — the same fail-red mechanism as FI/EE/UK/EU. The frozen NZ corpus is
# curated to a preregistered residual set (all non-billable ``temporal_mismatch``
# coverage-lag observations; 0 billable NZ replay bugs).
#
# Scoring lives in ``nz_anchor_manifest`` (``score_nz_real_corpus``); the corpus
# membership + jurisdiction + baseline path are frozen constants there. The gate
# imports them so the wiring is a thin, uniform mirror of the EU section.
# ---------------------------------------------------------------------------

from lawvm.tools.nz_anchor_manifest import (  # noqa: E402
    GATE_NZ_BASELINE_PATH,
    REAL_ANCHOR_NZ_CORPUS_SIDS,  # noqa: F401 — re-exported for parity with EU constants
    REAL_ANCHOR_NZ_JURISDICTION,  # noqa: F401 — re-exported for parity
    nz_anchor_corpus_available,
    score_nz_real_corpus,
)


def load_nz_baseline(path: Path | None = None) -> dict[str, dict[str, int]]:
    """Load the frozen NZ typed-residual baseline ({sid: {family: count}})."""
    p = path if path is not None else _repo_root() / GATE_NZ_BASELINE_PATH
    return _load_baseline_residuals(p, baseline_name="NZ")


def run_nz_gate_report(baseline_path: Path | None = None) -> GateResult:
    """Score the REAL NZ corpus and diff it against the frozen NZ baseline.

    Reads the NZ legislation Farchive (the NZ corpus is scored via dated-PIT replay).
    Deterministic given the frozen corpus bytes. Returns the :class:`GateResult`; the
    fail-red enforcement lives in :func:`run_gate` / :func:`main` (which gate ALL
    data-backed corpora).
    """
    current = score_nz_real_corpus()
    baseline = load_nz_baseline(baseline_path)
    return residual_set_diff_gate(current, baseline)


def _nz_baseline_payload(residuals: dict[str, dict[str, int]]) -> dict[str, Any]:
    total = sum(
        count for families in residuals.values() for count in families.values()
    )
    return {
        "_doc": (
            "CTSF residual-set-diff gate baseline — NEW ZEALAND (#183/#205). Frozen "
            "typed-residual set of the REAL NZ touch-relation anchor corpus "
            "(REAL_ANCHOR_NZ_CORPUS_SIDS), keyed {sid: {family: count}} with only "
            "non-zero families retained. A NZ anchor is one DATED archived consolidated "
            "snapshot (legislation.govt.nz publishes a dense dated PIT chain — the "
            "RICHEST anchor surface of any frontend); the chain replay carries a single "
            "evolving tree base->latest and each dated version is scored against its "
            "archived oracle. NZ chain replay is an EXPLICIT partial-coverage dry-run "
            "(replay_claims=False): a per-anchor oracle-vs-replay disagreement is "
            "COVERAGE LAG (a skipped/uncovered/pre-2007-baked op the oracle already "
            "reflects) unless NZ's authoritative op-LOCAL divergence detector convicts "
            "it (an oracle-present produced unit the on-or-after oracle contradicts). "
            "Coverage-lag anchors are commensurability-limited (oracle_suspect) so their "
            "divergences type to temporal_mismatch (non-billable); only an "
            "op-local-convicted, touched, persistent divergence is a replay_bug. The "
            "gate FAILs iff a NEW replay_bug/unknown residual appears vs this set; WARNs "
            "on a typed oracle/editorial/temporal move. This corpus is curated "
            "0-BILLABLE (the honest steady state); NZ acts whose chain replay surfaces a "
            "genuine op-local wrong-op are deliberately excluded (defects to fix, not to "
            "freeze). Regenerate with `uv run python -m lawvm.tools.ctsf_gate "
            "--update-nz-baseline` (needs the NZ Farchive) after a legitimate, reviewed "
            "corpus/projection change — a preregistered predict-then-compare event, "
            "never a silent baseline move."
        ),
        "gate_version": GATE_VERSION,
        "jurisdiction": REAL_ANCHOR_NZ_JURISDICTION,
        "corpus_sids": list(REAL_ANCHOR_NZ_CORPUS_SIDS),
        "families": list(RESIDUAL_VERDICT_FAMILIES),
        "fail_families": list(FAIL_FAMILIES),
        "total_residuals": total,
        "residuals": residuals,
    }


def write_nz_baseline(
    residuals: dict[str, dict[str, int]] | None = None, path: Path | None = None
) -> Path:
    """Write the frozen NZ typed-residual baseline. Regeneration entrypoint.

    Defaults to snapshotting the REAL NZ corpus (``score_nz_real_corpus()``). Reads the
    NZ legislation Farchive; pass ``residuals`` to write a precomputed set (corpus-free).
    """
    p = path if path is not None else _repo_root() / GATE_NZ_BASELINE_PATH
    payload = _nz_baseline_payload(
        residuals if residuals is not None else score_nz_real_corpus()
    )
    p.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return p


# ---------------------------------------------------------------------------
# The REAL touch-relation corpus — SWEDEN .
#
# The SE analogue of EE/UK: ``se_anchor_manifest`` replays SFS amendment windows and
# emits typed ``TouchObservation``s projected into the shared CTSF residual family. The
# gate scores THAT set against the frozen SE baseline (0-billable steady state). The SE
# manifest already owns its ``load_se_baseline`` / ``write_se_baseline`` (imported here
# for the gate's uniform report surface); the gate adds only the report + fold.
# ---------------------------------------------------------------------------

from lawvm.tools.se_anchor_manifest import (  # noqa: E402
    REAL_ANCHOR_SE_CORPUS_SIDS,  # noqa: F401 — re-exported for parity
    REAL_ANCHOR_SE_JURISDICTION,  # noqa: F401 — re-exported for parity
    GATE_SE_BASELINE_PATH,  # noqa: F401 — re-exported for parity
    load_se_baseline,
    score_se_real_corpus,  # noqa: F401 — re-exported for parity
    se_anchor_corpus_available,
    write_se_baseline,
)


def run_se_gate_report(baseline_path: Path | None = None) -> GateResult:
    """Score the REAL SE corpus and diff it against the frozen SE baseline.

    Reads the Sweden (SFS) Farchive. Deterministic given the frozen corpus bytes.
    Returns the shared :class:`GateResult`; fail-red enforcement lives in
    :func:`run_gate` / :func:`main`.
    """
    current = score_se_real_corpus()
    baseline = load_se_baseline(baseline_path)
    return residual_set_diff_gate(current, baseline)


# ---------------------------------------------------------------------------
# The REAL touch-relation corpus — NORWAY .
#
# The NO analogue of EE/UK: ``no_anchor_manifest`` replays Lovdata base→as_of windows
# and emits typed ``TouchObservation``s projected into the shared CTSF residual family
# (0-billable steady state). The NO manifest already owns its ``load_no_baseline`` /
# ``write_no_baseline`` AND a ``run_no_gate_report`` that returns the shared
# :class:`GateResult`; the gate re-exports them for a uniform report surface.
# ---------------------------------------------------------------------------

from lawvm.tools.no_anchor_manifest import (  # noqa: E402
    REAL_ANCHOR_NO_CORPUS_SIDS,  # noqa: F401 — re-exported for parity
    REAL_ANCHOR_NO_JURISDICTION,  # noqa: F401 — re-exported for parity
    GATE_NO_BASELINE_PATH,  # noqa: F401 — re-exported for parity
    load_no_baseline,  # noqa: F401 — re-exported for parity
    no_anchor_corpus_available,
    run_no_gate_report,
    score_no_real_corpus,  # noqa: F401 — re-exported for parity
    write_no_baseline,
)

# ---------------------------------------------------------------------------
# The REAL touch-relation corpus — UNITED STATES .
#
# The US analogue of NO/EE/UK: ``us_anchor_manifest`` replays OLRC adjacent-edition
# USC windows and projects the per-window dry-run disposition partition into the shared
# CTSF residual family (0-billable steady state). The US manifest already owns its
# ``load_us_baseline`` / ``write_us_baseline`` AND ``score_us_real_corpus`` (unlike
# NZ/SE, which needed the gate to add their baseline I/O), so the gate imports them
# as-is and only adds ``run_us_gate_report`` (mirroring ``run_nz_gate_report``). US
# keys its baseline by ``corpus_windows`` (adjacent-edition windows), not ``corpus_sids``.
# ---------------------------------------------------------------------------

from lawvm.tools.us_anchor_manifest import (  # noqa: E402
    REAL_ANCHOR_US_CORPUS_WINDOWS,  # noqa: F401 — re-exported for parity
    REAL_ANCHOR_US_JURISDICTION,  # noqa: F401 — re-exported for parity
    GATE_US_BASELINE_PATH,  # noqa: F401 — re-exported for parity
    load_us_baseline,
    score_us_real_corpus,
    us_anchor_corpus_available,
    write_us_baseline,
)


def run_us_gate_report(baseline_path: Path | None = None) -> GateResult:
    """Score the REAL US corpus and diff it against the frozen US baseline.

    Reads the US federal Farchive (the US corpus is scored via per-window offline
    dry-run replay). Deterministic given the frozen corpus bytes. Returns the
    :class:`GateResult`; the fail-red enforcement lives in :func:`run_gate` /
    :func:`main` (which gate ALL data-backed corpora).
    """
    current = score_us_real_corpus()
    baseline = load_us_baseline(baseline_path)
    return residual_set_diff_gate(current, baseline)


def ee_anchor_corpus_available() -> bool:
    """True iff the Riigi Teataja archive backing the EE real corpus is present.

    Scoring the EE #183 corpus re-derives the touch relation per anchor via EE
    replay, which reads the RT Farchive. When it is absent (a corpus-free CI
    checkout) the EE real-corpus tests SKIP; the gate's unit surface stays
    corpus-free and always runs.
    """
    try:
        from lawvm.estonia.fetch import open_rt_archive
        from lawvm.tools.ee_bench import _DEFAULT_DB

        if not _DEFAULT_DB.exists():
            return False
        archive = open_rt_archive(_DEFAULT_DB, readonly=True)
        archive.close()
        return True
    # An availability PROBE: any archive-open failure legitimately means "corpus
    # absent" (tests skip; the CLI reports the frozen baseline).
    # lawvm-failloud: corpus-availability probe; absence is the answer, not an error
    except Exception:  # noqa: BLE001
        return False


@dataclass(frozen=True, slots=True)
class _CoverageWindow:
    anchor: str
    population: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    coverage_status: Literal["checked", "unscorable", "unavailable"] = "checked"
    reason: str = ""

    def to_wire(self) -> dict[str, WireValue]:
        if self.coverage_status == "checked":
            return {
                "anchor": self.anchor,
                "coverage_status": "missing_amendments" if self.missing else "checked",
                "amending_acts": list(self.population),
            }
        return {"anchor": self.anchor, "coverage_status": self.coverage_status, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class _EECorpusScore:
    residuals: dict[str, dict[str, int]]
    coverage: tuple[_CoverageWindow, ...]

    def detached(self) -> "_EECorpusScore":
        return _EECorpusScore(detach_count_score(self.residuals), self.coverage)


def _checked_window(anchor: str, attempt: TargetDump) -> _CoverageWindow:
    if attempt.population_issue:
        return _CoverageWindow(anchor, coverage_status="unavailable", reason=attempt.population_issue)
    return _CoverageWindow(anchor, attempt.population, attempt.unaccounted())


def _score_ee_subject(
    sid: str, refs: Iterable[EEAnchorRef], archive: Farchive,
) -> tuple[dict[str, int], list[_CoverageWindow]]:
    from lawvm.tools.ee_anchor_manifest import (
        _VERDICT_TO_FAMILY as _EE_VERDICT_TO_FAMILY,
        _attribute_anchor_refs,
    )
    from lawvm.tools.op_diff import _ee_attempt_dump, _ee_listed_acts

    refs = tuple(refs)
    scorable = [ref for ref in refs if ref.scorable]
    base = scorable[0].akt_viide if scorable else ""
    coverage: list[_CoverageWindow] = []
    for ref in refs:
        if not ref.scorable:
            reason = (
                "The archived version has no statute body." if not ref.has_body
                else "The archived version has no placeable effective date."
            )
            anchor = f"{base}@{ref.as_of}@{ref.akt_viide}" if base else f"{sid}/{ref.akt_viide}"
            coverage.append(_CoverageWindow(anchor, coverage_status="unscorable", reason=reason))
    if len(scorable) < 2:
        coverage.append(_CoverageWindow(
            sid, coverage_status="unavailable", reason="Fewer than two scorable archived versions.",
        ))
        return {}, coverage

    declared = {(ref.as_of, ref.akt_viide) for ref in scorable[1:]}
    observed: dict[
        tuple[str | None, str], list[tuple[AnchorObservation, _CoverageWindow]]
    ] = defaultdict(list)

    def observe(ref: EEAnchorRef, attempt: EEPitResult, score: AnchorObservation) -> None:
        anchor = f"{base}@{ref.as_of}@{ref.akt_viide}"
        key = (ref.as_of, ref.akt_viide)
        plan = attempt.pair_plan
        if (
            key not in declared or ref.grupi_id != sid
            or attempt.error or plan is None or attempt.oracle is None
            or (attempt.base_id, attempt.as_of, attempt.oracle_id) != (base, ref.as_of, ref.akt_viide)
            or (plan.base_id, plan.as_of, plan.oracle_id) != (base, ref.as_of, ref.akt_viide)
            or plan.grupi_id != sid or plan.oracle_grupi_id != sid
        ):
            row = _CoverageWindow(
                anchor, coverage_status="unavailable",
                reason=attempt.error or "The replay could not bind the declared window.",
            )
        else:
            # The returned plan may have dropped the same source reference as the compiler.
            listed = _ee_listed_acts(base, ref.as_of, ref.akt_viide, archive)
            row = _checked_window(anchor, _ee_attempt_dump(anchor, listed, attempt))
        observed[key].append((score, row))

    attr = _attribute_anchor_refs(sid, scorable, archive=archive, observe_replay=observe)
    scores: dict[tuple[str | None, str], list[AnchorObservation]] = defaultdict(list)
    for scored in attr.anchors:
        scores[scored.as_of, scored.version_tag].append(scored)
    for ref in scorable[1:]:
        key = (ref.as_of, ref.akt_viide)
        candidates = scores.get(key, [])
        attempts = observed.get(key, [])
        anchor = f"{base}@{ref.as_of}@{ref.akt_viide}"
        if (attr.grupi_id, attr.base_id) != (sid, base):
            reason = "The scorer returned a different archive group or base."
        elif not candidates:
            reason = "The scorer returned no result for the declared window."
        elif len(candidates) != 1 or len(attempts) > 1:
            reason = "The scorer returned more than one result or replay for the declared window."
        elif candidates[0].status != "OK":
            reason = candidates[0].status
        elif len(attempts) == 1 and attempts[0][0] is candidates[0]:
            coverage.append(attempts[0][1])
            continue
        else:
            reason = "The score is missing its replay for the declared window."
        coverage.append(_CoverageWindow(anchor, coverage_status="unavailable", reason=reason))
    for as_of, oracle in dict.fromkeys((*scores, *observed)):
        if (as_of, oracle) not in declared:
            coverage.append(_CoverageWindow(
                f"{base}@{as_of}@{oracle}", coverage_status="unavailable",
                reason="The scorer returned a window outside the archive declaration.",
            ))

    families: dict[str, int] = {}
    for obs in attr.observations:
        family = _EE_VERDICT_TO_FAMILY[obs.verdict]
        families[family] = families.get(family, 0) + 1
    return dict(sorted(families.items())), coverage


@memoize_default_corpus(detach=_EECorpusScore.detached)
def _score_ee_corpus(sids: Iterable[str] | None = None) -> _EECorpusScore:
    from lawvm.tools.ee_anchor_manifest import _build_anchor_index
    from lawvm.tools.op_diff import _ee_archive

    corpus_sids = tuple(sids) if sids is not None else REAL_ANCHOR_EE_CORPUS_SIDS
    residuals: dict[str, dict[str, int]] = {}
    coverage: list[_CoverageWindow] = []
    with _ee_archive() as archive:
        # Keep the declared anchors and scoring attempts under one archive handle.
        index = _build_anchor_index(archive)
        for sid in corpus_sids:
            residuals[sid], windows = _score_ee_subject(sid, index.get(sid, ()), archive)
            coverage.extend(windows)
    return _EECorpusScore(dict(sorted(residuals.items())), tuple(coverage))


def score_ee_real_corpus(sids: Iterable[str] | None = None) -> dict[str, dict[str, int]]:
    """Score the declared Riigi Teataja anchor corpus into typed residual counts."""
    return _score_ee_corpus(sids).residuals


def real_anchor_corpus_available() -> bool:
    """True iff the Finlex corpus archive backing the real corpus is present.

    Scoring the real #183 corpus re-derives the touch relation per anchor via
    replay, which reads the Finlex archive. When it is absent (a corpus-free CI
    checkout) the real-corpus tests SKIP; the gate's unit surface (diff logic,
    synthetic corpus, baseline round-trip) is corpus-free and always runs.
    """
    try:
        from lawvm.finland.corpus import _archive_from_source, get_corpus

        return _archive_from_source(get_corpus()) is not None
    # An availability PROBE: any corpus-load failure legitimately means "corpus
    # absent" (tests skip; the CLI reports the frozen baseline) — a deliberate
    # boolean signal, not a swallowed failure.
    # lawvm-failloud: corpus-availability probe; absence is the answer, not an error
    except Exception:  # noqa: BLE001
        return False


@memoize_default_corpus(detach=detach_count_score)
def score_real_corpus(
    sids: Iterable[str] | None = None,
) -> dict[str, dict[str, int]]:
    """Score the real #183 touch-relation corpus into its typed-residual set.

    For each statute id, run the ``fi_anchor_manifest`` attribution engine over its
    published-consolidation anchors and project each emitted ``TouchObservation``
    into its CTSF residual family (the engine's own ``_VERDICT_TO_FAMILY``). Returns
    the same diffable ``{sid: {family: count}}`` shape as :func:`score_corpus`, with
    only non-zero families retained and a clean-but-scored statute present with an
    empty family map (so the diff still sees the sid). Deterministic in sid order.

    Reads the Finlex corpus archive (per-anchor replay). Deterministic given the
    frozen corpus bytes; NOT the wall-clock-free path — see the module docstring.
    """
    from lawvm.tools.fi_anchor_manifest import _VERDICT_TO_FAMILY, attribute_statute

    corpus_sids = tuple(sids) if sids is not None else REAL_ANCHOR_CORPUS_SIDS
    out: dict[str, dict[str, int]] = {}
    for sid in corpus_sids:
        attr = attribute_statute(sid)
        families: dict[str, int] = {}
        for obs in attr.observations:
            family = _VERDICT_TO_FAMILY[obs.verdict]
            families[family] = families.get(family, 0) + 1
        # Retain only non-zero families (mirrors residual_set); a scored-but-clean
        # statute lands with an empty map so the diff still carries the sid.
        out[sid] = {fam: n for fam, n in sorted(families.items()) if n}
    return dict(sorted(out.items()))


# ---------------------------------------------------------------------------
# The typed residual set — the diffable object. A per-(sid, family) count multiset
# over the corpus; the frozen baseline is a snapshot of it.
# ---------------------------------------------------------------------------


def _baseline_payload(residuals: dict[str, dict[str, int]]) -> dict[str, Any]:
    total = sum(
        count for families in residuals.values() for count in families.values()
    )
    return {
        "_doc": (
            "CTSF Phase-3 residual-set-diff gate baseline (#186/#183). Frozen typed-"
            "residual set of the REAL #183 FI touch-relation anchor corpus "
            "(REAL_ANCHOR_CORPUS_SIDS), keyed {sid: {family: count}} with only "
            "non-zero families retained. The gate FAILs iff a NEW replay_bug/unknown "
            "residual appears vs this set; WARNs on a typed oracle/editorial/state-"
            "index/temporal move. The frozen set carries zero standing "
            "replay_bug/unknown residuals; synthetic fail-red tests keep the "
            "billable lane live without normalizing a known defect into the baseline. "
            "Regenerate with `uv run python -m lawvm.tools.ctsf_gate "
            "--update-baseline` (needs the Finlex corpus) after a legitimate, "
            "reviewed corpus/projection change — a preregistered predict-then-compare "
            "event, never a silent baseline move."
        ),
        "gate_version": GATE_VERSION,
        "jurisdiction": REAL_ANCHOR_JURISDICTION,
        "corpus_sids": list(REAL_ANCHOR_CORPUS_SIDS),
        "families": list(RESIDUAL_VERDICT_FAMILIES),
        "fail_families": list(FAIL_FAMILIES),
        "total_residuals": total,
        "residuals": residuals,
    }


def write_baseline(
    residuals: dict[str, dict[str, int]] | None = None, path: Path | None = None
) -> Path:
    """Write the frozen typed-residual baseline. Regeneration entrypoint.

    Defaults to snapshotting the REAL #183 corpus (``score_real_corpus()``) — the
    honest production baseline. Reads the Finlex corpus; pass ``residuals`` to write
    a precomputed set (e.g. in a corpus-free context).
    """
    p = path if path is not None else _repo_root() / GATE_BASELINE_PATH
    payload = _baseline_payload(
        residuals if residuals is not None else score_real_corpus()
    )
    p.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return p


# ---------------------------------------------------------------------------
# Estonia baseline artifact  — a sibling of the FI one, same shape.
# ---------------------------------------------------------------------------


def _ee_baseline_payload(residuals: dict[str, dict[str, int]]) -> dict[str, Any]:
    total = sum(
        count for families in residuals.values() for count in families.values()
    )
    return {
        "_doc": (
            "CTSF residual-set-diff gate baseline — ESTONIA (#183/#205). Frozen typed-"
            "residual set of the REAL EE touch-relation anchor corpus "
            "(REAL_ANCHOR_EE_CORPUS_SIDS), keyed {sid: {family: count}} with only "
            "non-zero families retained. The gate FAILs iff a NEW replay_bug/unknown "
            "residual appears vs this set; WARNs on a typed oracle/editorial/temporal "
            "move. This corpus is curated 0-BILLABLE (the honest steady state); deep "
            "EE chains that surface genuine replay bugs are deliberately excluded "
            "(they are defects to fix, not to freeze). Regenerate with `uv run python "
            "-m lawvm.tools.ctsf_gate --update-ee-baseline` (needs the RT Farchive) "
            "after a legitimate, reviewed corpus/projection change — a preregistered "
            "predict-then-compare event, never a silent baseline move."
        ),
        "gate_version": GATE_VERSION,
        "jurisdiction": REAL_ANCHOR_EE_JURISDICTION,
        "corpus_sids": list(REAL_ANCHOR_EE_CORPUS_SIDS),
        "families": list(RESIDUAL_VERDICT_FAMILIES),
        "fail_families": list(FAIL_FAMILIES),
        "total_residuals": total,
        "residuals": residuals,
    }


def load_ee_baseline(path: Path | None = None) -> dict[str, dict[str, int]]:
    """Load the frozen EE typed-residual baseline ({sid: {family: count}})."""
    p = path if path is not None else _repo_root() / GATE_EE_BASELINE_PATH
    return _load_baseline_residuals(p, baseline_name="EE")


def write_ee_baseline(
    residuals: dict[str, dict[str, int]] | None = None, path: Path | None = None
) -> Path:
    """Write the frozen EE typed-residual baseline. Regeneration entrypoint.

    Defaults to snapshotting the REAL EE corpus (``score_ee_real_corpus()``). Reads
    the RT Farchive; pass ``residuals`` to write a precomputed set (corpus-free).
    """
    p = path if path is not None else _repo_root() / GATE_EE_BASELINE_PATH
    payload = _ee_baseline_payload(
        residuals if residuals is not None else score_ee_real_corpus()
    )
    p.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return p


def run_ee_gate_report(baseline_path: Path | None = None) -> GateResult:
    """Score the REAL EE corpus and diff it against the frozen EE baseline.

    Reads the RT Farchive (the EE corpus is scored via replay). Deterministic given
    the frozen corpus bytes. Returns the :class:`GateResult`; the fail-red
    enforcement lives in :func:`run_gate` / :func:`main` (which gate BOTH corpora).
    """
    current = score_ee_real_corpus()
    baseline = load_ee_baseline(baseline_path)
    return residual_set_diff_gate(current, baseline)


# ---------------------------------------------------------------------------
# United Kingdom corpus  — the third jurisdiction, same shape as EE.
# ---------------------------------------------------------------------------


def uk_anchor_corpus_available() -> bool:
    """True iff the legislation.gov.uk Farchive backing the UK real corpus is present.

    Scoring the UK #205 corpus re-derives the touch relation per act via UK
    enacted→current replay, which reads the UK Farchive. When it is absent (a
    corpus-free CI checkout) the UK real-corpus tests SKIP; the gate's unit surface
    stays corpus-free and always runs.
    """
    try:
        from farchive import Farchive

        from lawvm.tools.uk_anchor_manifest import _default_db

        path = _default_db()
        if not path.exists():
            return False
        archive = Farchive(str(path), readonly=True)
        archive.close()
        return True
    # An availability PROBE: any archive-open failure legitimately means "corpus
    # absent" (tests skip; the CLI reports the frozen baseline).
    # lawvm-failloud: corpus-availability probe; absence is the answer, not an error
    except Exception:  # noqa: BLE001
        return False


@memoize_default_corpus(detach=detach_count_score)
def score_uk_real_corpus(
    sids: Iterable[str] | None = None,
) -> dict[str, dict[str, int]]:
    """Score the UK #205 touch-relation corpus into its typed-residual set.

    For each act, run the ``uk_anchor_manifest`` attribution engine over its
    enacted→current replay window and project each ``TouchObservation`` into its CTSF
    residual family (the shared ``_VERDICT_TO_FAMILY``). Returns the same diffable
    ``{sid: {family: count}}`` shape as :func:`score_real_corpus`, only non-zero
    families retained, a clean-but-scored act present with an empty family map.
    Deterministic in sid order.

    Reads the UK Farchive (per-act UK replay). Deterministic given the frozen corpus
    bytes; NOT the wall-clock-free path — same as the FI/EE real corpora.
    """
    from farchive import Farchive

    from lawvm.tools.uk_anchor_manifest import (
        _VERDICT_TO_FAMILY as _UK_VERDICT_TO_FAMILY,
        _default_db as _uk_default_db,
        attribute_statute as uk_attribute_statute,
    )

    corpus_sids = tuple(sids) if sids is not None else REAL_ANCHOR_UK_CORPUS_SIDS
    # Open ONE archive handle for the whole corpus so each act's replay reuses it.
    archive = Farchive(str(_uk_default_db()), readonly=True)
    try:
        out: dict[str, dict[str, int]] = {}
        for sid in corpus_sids:
            attr = uk_attribute_statute(sid, archive=archive)
            families: dict[str, int] = {}
            for obs in attr.observations:
                family = _UK_VERDICT_TO_FAMILY[obs.verdict]
                families[family] = families.get(family, 0) + 1
            out[sid] = {fam: n for fam, n in sorted(families.items()) if n}
        return dict(sorted(out.items()))
    finally:
        archive.close()


def _uk_baseline_payload(residuals: dict[str, dict[str, int]]) -> dict[str, Any]:
    total = sum(
        count for families in residuals.values() for count in families.values()
    )
    return {
        "_doc": (
            "CTSF residual-set-diff gate baseline — UNITED KINGDOM (#183/#205). Frozen "
            "typed-residual set of the REAL UK touch-relation anchor corpus "
            "(REAL_ANCHOR_UK_CORPUS_SIDS), keyed {sid: {family: count}} with only "
            "non-zero families retained. A UK anchor is the enacted→current replay "
            "window (UK has no dated PIT chain — verified 0 dated PIT locators). The "
            "gate FAILs iff a NEW replay_bug/unknown residual appears vs this set; "
            "WARNs on a typed oracle/editorial/temporal move. This corpus is curated "
            "0-BILLABLE (the honest steady state); UK acts whose enacted→current "
            "replay surfaces genuine billable residuals are deliberately excluded "
            "(they are defects to fix, not to freeze). Regenerate with `uv run python "
            "-m lawvm.tools.ctsf_gate --update-uk-baseline` (needs the UK Farchive) "
            "after a legitimate, reviewed corpus/projection change — a preregistered "
            "predict-then-compare event, never a silent baseline move."
        ),
        "gate_version": GATE_VERSION,
        "jurisdiction": REAL_ANCHOR_UK_JURISDICTION,
        "corpus_sids": list(REAL_ANCHOR_UK_CORPUS_SIDS),
        "families": list(RESIDUAL_VERDICT_FAMILIES),
        "fail_families": list(FAIL_FAMILIES),
        "total_residuals": total,
        "residuals": residuals,
    }


def load_uk_baseline(path: Path | None = None) -> dict[str, dict[str, int]]:
    """Load the frozen UK typed-residual baseline ({sid: {family: count}})."""
    p = path if path is not None else _repo_root() / GATE_UK_BASELINE_PATH
    return _load_baseline_residuals(p, baseline_name="UK")


def write_uk_baseline(
    residuals: dict[str, dict[str, int]] | None = None, path: Path | None = None
) -> Path:
    """Write the frozen UK typed-residual baseline. Regeneration entrypoint.

    Defaults to snapshotting the REAL UK corpus (``score_uk_real_corpus()``). Reads
    the UK Farchive; pass ``residuals`` to write a precomputed set (corpus-free).
    """
    p = path if path is not None else _repo_root() / GATE_UK_BASELINE_PATH
    payload = _uk_baseline_payload(
        residuals if residuals is not None else score_uk_real_corpus()
    )
    p.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return p


def run_uk_gate_report(baseline_path: Path | None = None) -> GateResult:
    """Score the REAL UK corpus and diff it against the frozen UK baseline.

    Reads the UK Farchive (the UK corpus is scored via replay). Deterministic given
    the frozen corpus bytes. Returns the :class:`GateResult`; the fail-red enforcement
    lives in :func:`run_gate` / :func:`main` (which gate ALL three corpora).
    """
    current = score_uk_real_corpus()
    baseline = load_uk_baseline(baseline_path)
    return residual_set_diff_gate(current, baseline)

def run_gate_report(baseline_path: Path | None = None) -> GateResult:
    """Score the REAL #183 corpus and diff it against the frozen baseline.

    Reads the Finlex corpus (the real corpus is scored via replay). Deterministic
    given the frozen corpus bytes. Returns the :class:`GateResult`; the fail-red
    enforcement lives in :func:`run_gate` / :func:`main`.
    """
    current = score_real_corpus()
    baseline = load_baseline(baseline_path)
    return residual_set_diff_gate(current, baseline)


def run_gate(baseline_path: Path | None = None) -> int:
    """PRIMARY callable gate entry → exit code.

    Data-aware, MULTI-JURISDICTION: gates the FI #183 corpus, the EE #205 corpus, the
    UK #205 corpus, the EU #204 corpus, and the NZ / SE / NO #205 corpora — ALL
    data-backed jurisdictions. For each jurisdiction whose archive is
    PRESENT, score its real
    corpus, diff against the frozen baseline, emit the verdict signals, and fail red
    (1) on a new billable (``replay_bug``/``unknown``) residual or an unaccounted
    amending act. A
    jurisdiction whose archive is ABSENT SKIPS cleanly (its corpus is derived via
    replay), so data-less CI is never failed. The exit code is NONZERO iff ANY present
    jurisdiction FAILs.

    ``baseline_path`` overrides the FI baseline only (kept for back-compat with the FI
    callers/tests); the EE / UK baselines are always the committed sibling artifacts.
    """
    rc = 0
    if real_anchor_corpus_available():
        result = run_gate_report(baseline_path)
        emit_verdict_signals(result)
        if result.failed():
            rc = 1
    if ee_anchor_corpus_available():
        ee_result = run_ee_gate_report()
        emit_verdict_signals(ee_result)
        if ee_result.failed():
            rc = 1
    if uk_anchor_corpus_available():
        uk_result = run_uk_gate_report()
        emit_verdict_signals(uk_result)
        if uk_result.failed():
            rc = 1
    if eu_anchor_corpus_available():
        eu_result = run_eu_gate_report()
        emit_verdict_signals(eu_result)
        if eu_result.failed():
            rc = 1
    if nz_anchor_corpus_available():
        nz_result = run_nz_gate_report()
        emit_verdict_signals(nz_result)
        if nz_result.failed():
            rc = 1
    if se_anchor_corpus_available():
        se_result = run_se_gate_report()
        emit_verdict_signals(se_result)
        if se_result.failed():
            rc = 1
    if no_anchor_corpus_available():
        no_result = run_no_gate_report()
        emit_verdict_signals(no_result)
        if no_result.failed():
            rc = 1
    if us_anchor_corpus_available():
        us_result = run_us_gate_report()
        emit_verdict_signals(us_result)
        if us_result.failed():
            rc = 1
    return _fold_unaccounted_into_rc(rc, json_mode=True)


def main(argv: list[str] | None = None) -> int:
    """Exit 1 on a new billable residual or an unaccounted amending act.

    Each available corpus is scored independently. If Finlex is absent, report
    its frozen baseline and continue checking the other installed archives.
    The baseline update options explicitly replace a frozen residual baseline.
    """
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help="Rewrite the frozen CTSF gate residual baseline from the corpus.",
    )
    parser.add_argument(
        "--update-ee-baseline",
        action="store_true",
        help="Rewrite the frozen EE (#205) CTSF gate residual baseline from the "
        "Riigi Teataja corpus.",
    )
    parser.add_argument(
        "--update-uk-baseline",
        action="store_true",
        help="Rewrite the frozen UK (#205) CTSF gate residual baseline from the "
        "legislation.gov.uk corpus.",
    )
    parser.add_argument(
        "--update-eu-baseline",
        action="store_true",
        help="Rewrite the frozen EU (#204) CTSF gate residual baseline from the "
        "EU Cellar corpus.",
    )
    parser.add_argument(
        "--update-nz-baseline",
        action="store_true",
        help="Rewrite the frozen NZ (#205) CTSF gate residual baseline from the "
        "legislation.govt.nz corpus.",
    )
    parser.add_argument(
        "--update-se-baseline",
        action="store_true",
        help="Rewrite the frozen SE (#205) CTSF gate residual baseline from the "
        "Sweden (SFS) corpus.",
    )
    parser.add_argument(
        "--update-no-baseline",
        action="store_true",
        help="Rewrite the frozen NO (#205) CTSF gate residual baseline from the "
        "Norway (Lovdata) corpus.",
    )
    parser.add_argument(
        "--update-us-baseline",
        action="store_true",
        help="Rewrite the frozen US (#205) CTSF gate residual baseline from the "
        "US federal (OLRC USC) corpus.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the gate result as JSON instead of the human report.",
    )
    args = parser.parse_args(argv)

    if args.update_uk_baseline:
        if not uk_anchor_corpus_available():
            print(
                "Cannot regenerate the UK #205 baseline: the legislation.gov.uk "
                "Farchive is absent. Set LAWVM_CANONICAL_DATA_ROOT to a checkout with "
                "the UK corpus and retry."
            )
            return 0
        out = write_uk_baseline()
        print(f"Wrote CTSF gate UK residual baseline: {out}")
        return 0

    if args.update_eu_baseline:
        if not eu_anchor_corpus_available():
            print(
                "Cannot regenerate the EU #204 baseline: the EU Cellar Farchive is "
                "absent. Set LAWVM_CANONICAL_DATA_ROOT to a checkout with the EU corpus "
                "and retry."
            )
            return 0
        out = write_eu_baseline()
        print(f"Wrote CTSF gate EU residual baseline: {out}")
        return 0

    if args.update_nz_baseline:
        if not nz_anchor_corpus_available():
            print(
                "Cannot regenerate the NZ #205 baseline: the legislation.govt.nz "
                "Farchive is absent. Set LAWVM_CANONICAL_DATA_ROOT to a checkout with "
                "the NZ corpus and retry."
            )
            return 0
        out = write_nz_baseline()
        print(f"Wrote CTSF gate NZ residual baseline: {out}")
        return 0

    if args.update_se_baseline:
        if not se_anchor_corpus_available():
            print(
                "Cannot regenerate the SE #205 baseline: the Sweden (SFS) Farchive is "
                "absent. Set LAWVM_CANONICAL_DATA_ROOT to a checkout with the SE corpus "
                "and retry."
            )
            return 0
        out = write_se_baseline()
        print(f"Wrote CTSF gate SE residual baseline: {out}")
        return 0

    if args.update_no_baseline:
        if not no_anchor_corpus_available():
            print(
                "Cannot regenerate the NO #205 baseline: the Norway (Lovdata) Farchive "
                "is absent. Set LAWVM_CANONICAL_DATA_ROOT to a checkout with the NO "
                "corpus and retry."
            )
            return 0
        out = write_no_baseline()
        print(f"Wrote CTSF gate NO residual baseline: {out}")
        return 0

    if args.update_us_baseline:
        if not us_anchor_corpus_available():
            print(
                "Cannot regenerate the US #205 baseline: the US federal (OLRC USC) "
                "Farchive is absent. Set LAWVM_CANONICAL_DATA_ROOT to a checkout with "
                "the US corpus and retry."
            )
            return 0
        out = write_us_baseline()
        print(f"Wrote CTSF gate US residual baseline: {out}")
        return 0

    if args.update_ee_baseline:
        if not ee_anchor_corpus_available():
            print(
                "Cannot regenerate the EE #205 baseline: the Riigi Teataja Farchive "
                "is absent. Set LAWVM_CANONICAL_DATA_ROOT to a checkout with the EE "
                "corpus and retry."
            )
            return 0
        out = write_ee_baseline()
        print(f"Wrote CTSF gate EE residual baseline: {out}")
        return 0

    if args.update_baseline:
        if not real_anchor_corpus_available():
            print(
                "Cannot regenerate the real #183 baseline: the Finlex corpus archive "
                "is absent. Set LAWVM_CANONICAL_DATA_ROOT to a checkout with the FI "
                "corpus and retry."
            )
            return 0
        out = write_baseline()
        print(f"Wrote CTSF gate residual baseline: {out}")
        return 0

    fi_available = real_anchor_corpus_available()
    if fi_available:
        result = run_gate_report()
        emit_verdict_signals(result)
    else:
        baseline = load_baseline()
        result = residual_set_diff_gate(baseline, baseline)

    payload = result.to_dict() if args.json else None
    if payload is not None:
        if not fi_available:
            payload["note"] = "corpus_absent: skipped clean, reporting frozen baseline"
    else:
        print(format_report(result))
        if not fi_available:
            print(
                "  NOTE: Finlex corpus absent — PRIMARY gate SKIPPED clean; reporting "
                "the frozen baseline as the pinned state (fail-red runs where the "
                "corpus is present)."
            )

    rc = 1 if result.failed() else 0
    rc = _fold_ee_gate_into_rc(rc, json_mode=args.json)
    rc = _fold_uk_gate_into_rc(rc, json_mode=args.json)
    rc = _fold_eu_gate_into_rc(rc, json_mode=args.json)
    rc = _fold_nz_gate_into_rc(rc, json_mode=args.json)
    rc = _fold_se_gate_into_rc(rc, json_mode=args.json)
    rc = _fold_no_gate_into_rc(rc, json_mode=args.json)
    rc = _fold_us_gate_into_rc(rc, json_mode=args.json)
    rc = _fold_unaccounted_into_rc(rc, json_mode=args.json, json_report=payload)
    if payload is not None:
        payload["verdict_jurisdiction"] = REAL_ANCHOR_JURISDICTION
        payload["command_exit_code"] = rc
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    return rc


def _fold_ee_gate_into_rc(rc: int, *, json_mode: bool) -> int:
    """Gate the EE (#205) corpus and fold its verdict into the process exit code.

    Data-aware: an absent RT archive SKIPS the EE lane cleanly (returns ``rc``
    unchanged). When present, score the EE corpus, log its verdict, and raise ``rc``
    to 1 iff the EE gate FAILs (a new EE billable). Keeps FI and EE independent —
    either jurisdiction FAILing flips CI red.

    In HUMAN mode the EE verdict is printed as its own labelled section. In JSON mode
    it is NOT printed as a second blob (that would break the single-object stdout
    contract the FI JSON callers/tests rely on) — the verdict is still logged via
    ``emit_verdict_signals`` and folded into the exit code; the machine-readable EE
    result is available directly via :func:`run_ee_gate_report`.
    """
    if not ee_anchor_corpus_available():
        return rc
    ee_result = run_ee_gate_report()
    emit_verdict_signals(ee_result)
    if not json_mode:
        print("\n--- ESTONIA (#205) corpus ---")
        print(
            format_report(
                ee_result,
                corpus_label="the REAL #205 EE touch-relation anchor corpus",
            )
        )
    return 1 if ee_result.failed() else rc


def _fold_uk_gate_into_rc(rc: int, *, json_mode: bool) -> int:
    """Gate the UK (#205) corpus and fold its verdict into the process exit code.

    Data-aware: an absent UK Farchive SKIPS the UK lane cleanly (returns ``rc``
    unchanged). When present, score the UK corpus, log its verdict, and raise ``rc``
    to 1 iff the UK gate FAILs (a new UK billable). Keeps FI/EE/UK independent — any
    jurisdiction FAILing flips CI red.

    In HUMAN mode the UK verdict is printed as its own labelled section. In JSON mode
    it is NOT printed as a second blob (that would break the single-object stdout
    contract the FI JSON callers/tests rely on) — the verdict is still logged via
    ``emit_verdict_signals`` and folded into the exit code; the machine-readable UK
    result is available directly via :func:`run_uk_gate_report`.
    """
    if not uk_anchor_corpus_available():
        return rc
    uk_result = run_uk_gate_report()
    emit_verdict_signals(uk_result)
    if not json_mode:
        print("\n--- UNITED KINGDOM (#205) corpus ---")
        print(
            format_report(
                uk_result,
                corpus_label="the REAL #205 UK touch-relation anchor corpus",
            )
        )
    return 1 if uk_result.failed() else rc


def _fold_eu_gate_into_rc(rc: int, *, json_mode: bool) -> int:
    """Gate the EU (#204) corpus and fold its verdict into the process exit code.

    Data-aware: an absent EU Cellar Farchive SKIPS the EU lane cleanly (returns ``rc``
    unchanged). When present, score the EU corpus, log its verdict, and raise ``rc`` to
    1 iff the EU gate FAILs (a new EU billable — an apply RAISE or a conservation
    violation). Keeps FI/EE/UK/EU independent — any jurisdiction FAILing flips CI red.

    In HUMAN mode the EU verdict is printed as its own labelled section. In JSON mode it
    is NOT printed as a second blob (that would break the single-object stdout contract
    the FI JSON callers/tests rely on) — the verdict is still logged via
    ``emit_verdict_signals`` and folded into the exit code; the machine-readable EU
    result is available directly via :func:`run_eu_gate_report`.
    """
    if not eu_anchor_corpus_available():
        return rc
    eu_result = run_eu_gate_report()
    emit_verdict_signals(eu_result)
    if not json_mode:
        print("\n--- EUROPEAN UNION (#204/#221) corpus ---")
        print(
            format_report(
                eu_result,
                corpus_label=(
                    "the REAL #221 EU oracle-touch corpus "
                    "(+ #204 conserved-apply fallback)"
                ),
            )
        )
    return 1 if eu_result.failed() else rc


def _fold_nz_gate_into_rc(rc: int, *, json_mode: bool) -> int:
    """Gate the NZ (#205) corpus and fold its verdict into the process exit code.

    Data-aware: an absent NZ legislation Farchive SKIPS the NZ lane cleanly (returns
    ``rc`` unchanged). When present, score the NZ corpus, log its verdict, and raise
    ``rc`` to 1 iff the NZ gate FAILs (a new NZ billable). Keeps every jurisdiction
    independent — any one FAILing flips CI red. Human mode prints a labelled section;
    JSON mode logs the verdict + folds the exit code without a second stdout blob.
    """
    if not nz_anchor_corpus_available():
        return rc
    nz_result = run_nz_gate_report()
    emit_verdict_signals(nz_result)
    if not json_mode:
        print("\n--- NEW ZEALAND (#205) corpus ---")
        print(
            format_report(
                nz_result,
                corpus_label="the REAL #205 NZ touch-relation anchor corpus",
            )
        )
    return 1 if nz_result.failed() else rc


def _fold_se_gate_into_rc(rc: int, *, json_mode: bool) -> int:
    """Gate the SE (#205) corpus and fold its verdict into the process exit code.

    Data-aware: an absent Sweden Farchive SKIPS the SE lane cleanly. When present,
    score the SE corpus, log its verdict, and raise ``rc`` to 1 iff the SE gate FAILs.
    Human mode prints a labelled section; JSON mode logs + folds without a second blob.
    """
    if not se_anchor_corpus_available():
        return rc
    se_result = run_se_gate_report()
    emit_verdict_signals(se_result)
    if not json_mode:
        print("\n--- SWEDEN (#205) corpus ---")
        print(
            format_report(
                se_result,
                corpus_label="the REAL #205 SE touch-relation anchor corpus",
            )
        )
    return 1 if se_result.failed() else rc


def _fold_no_gate_into_rc(rc: int, *, json_mode: bool) -> int:
    """Gate the NO (#205) corpus and fold its verdict into the process exit code.

    Data-aware: an absent Norway Farchive SKIPS the NO lane cleanly. When present,
    score the NO corpus, log its verdict, and raise ``rc`` to 1 iff the NO gate FAILs.
    Human mode prints a labelled section; JSON mode logs + folds without a second blob.
    """
    if not no_anchor_corpus_available():
        return rc
    no_result = run_no_gate_report()
    emit_verdict_signals(no_result)
    if not json_mode:
        print("\n--- NORWAY (#205) corpus ---")
        print(
            format_report(
                no_result,
                corpus_label="the REAL #205 NO touch-relation anchor corpus",
            )
        )
    return 1 if no_result.failed() else rc


def _fold_us_gate_into_rc(rc: int, *, json_mode: bool) -> int:
    """Gate the US (#205) corpus and fold its verdict into the process exit code.

    Data-aware: an absent US federal Farchive SKIPS the US lane cleanly. When present,
    score the US corpus, log its verdict, and raise ``rc`` to 1 iff the US gate FAILs.
    Human mode prints a labelled section; JSON mode logs + folds without a second blob.
    This is the EIGHTH and final CTSF jurisdiction — its fold completes the honest metric.
    """
    if not us_anchor_corpus_available():
        return rc
    us_result = run_us_gate_report()
    emit_verdict_signals(us_result)
    if not json_mode:
        print("\n--- UNITED STATES (#205) corpus ---")
        print(
            format_report(
                us_result,
                corpus_label="the REAL #205 US touch-relation anchor corpus",
            )
        )
    return 1 if us_result.failed() else rc




# ---------------------------------------------------------------------------
# Unaccounted amendments.
#
# The residual-set diff compares replay text with the consolidation, so an
# amendment the parser drops leaves its units "untouched" and the difference is
# typed as an oracle-side residual. This check does not look at text. For each
# anchor statute it takes the amending acts from a list the parser does not
# produce (FI consolidation versions, the UK effects feed, NZ reprint endnotes,
# the EE consolidation's amendment list, the Lovdata amendment header, the EU
# Cellar ``amends`` closure; SE has no register, so the anchor act itself),
# compiles the statute through the frontend's production entry (the op_diff
# adapter), and reports every listed act that contributed neither an operation
# nor a typed residual to it; observation rows the compiler emits whatever
# happened do not count. Each one is a FAIL with no baseline: an act the
# compiler neither applied nor accounted for has no honest frozen state. A FI
# statute whose replay a typed whole-statute refusal withholds accounts for
# every listed amendment through that refusal.
# ---------------------------------------------------------------------------

UNACCOUNTED_AMENDMENT_RULE_ID = "ctsf.unaccounted_amendment"


@dataclass(frozen=True, slots=True)
class UnaccountedAmendment:
    """One listed amending act with no op and no typed residual for its anchor."""

    jurisdiction: str
    anchor: str
    amendment: str

    def line(self) -> str:
        return f"{self.anchor}: {self.amendment}"


def _eu_oracle_bases() -> tuple[str, ...]:
    from lawvm.tools.eu_anchor_manifest import REAL_ANCHOR_EU_ORACLE_BASES

    return tuple(REAL_ANCHOR_EU_ORACLE_BASES)


@dataclass(frozen=True, slots=True)
class _UnaccountedLane:
    frontend: str
    available: Callable[[], bool]
    anchors: Callable[[], tuple[str, ...]] | None


def _unaccounted_lanes() -> dict[str, _UnaccountedLane]:
    return {
        REAL_ANCHOR_JURISDICTION: _UnaccountedLane(
            "fi", real_anchor_corpus_available, lambda: REAL_ANCHOR_CORPUS_SIDS
        ),
        REAL_ANCHOR_EE_JURISDICTION: _UnaccountedLane(
            "ee", ee_anchor_corpus_available, None
        ),
        REAL_ANCHOR_UK_JURISDICTION: _UnaccountedLane(
            "uk", uk_anchor_corpus_available, lambda: REAL_ANCHOR_UK_CORPUS_SIDS
        ),
        REAL_ANCHOR_NZ_JURISDICTION: _UnaccountedLane(
            "nz", nz_anchor_corpus_available, lambda: REAL_ANCHOR_NZ_CORPUS_SIDS
        ),
        REAL_ANCHOR_NO_JURISDICTION: _UnaccountedLane(
            "no", no_anchor_corpus_available, lambda: REAL_ANCHOR_NO_CORPUS_SIDS
        ),
        REAL_ANCHOR_SE_JURISDICTION: _UnaccountedLane(
            "se", se_anchor_corpus_available, lambda: REAL_ANCHOR_SE_CORPUS_SIDS
        ),
        REAL_ANCHOR_EU_JURISDICTION: _UnaccountedLane(
            "eu", eu_anchor_corpus_available, _eu_oracle_bases
        ),
    }


def _coverage_windows(
    lane: _UnaccountedLane, anchors: Iterable[str] | None = None,
) -> tuple[_CoverageWindow, ...]:
    from lawvm.tools.op_diff import ADAPTERS

    if anchors is None:
        if lane.anchors is None:
            return _score_ee_corpus().coverage
        anchors = lane.anchors()
    adapter = ADAPTERS[lane.frontend]
    return tuple(_checked_window(anchor, adapter.dump(anchor)) for anchor in anchors)


def _missing_amendments(
    jurisdiction: str, windows: Iterable[_CoverageWindow],
) -> tuple[UnaccountedAmendment, ...]:
    return tuple(
        UnaccountedAmendment(jurisdiction, window.anchor, act)
        for window in windows
        for act in window.missing
    )


def unaccounted_amendments(
    jurisdiction: str, anchors: Iterable[str] | None = None,
) -> tuple[UnaccountedAmendment, ...]:
    """Listed amending acts that contributed no op and no typed residual to their checked anchor."""
    return _missing_amendments(
        jurisdiction, _coverage_windows(_unaccounted_lanes()[jurisdiction], anchors),
    )


def format_unaccounted_report(
    jurisdiction: str, found: Iterable[UnaccountedAmendment],
) -> str:
    rows = tuple(found)
    lines = [
        f"CTSF unaccounted-amendment check — {jurisdiction}",
        f"  verdict: {'FAIL' if rows else 'PASS'}",
    ]
    if rows:
        lines.append(
            f"  {UNACCOUNTED_AMENDMENT_RULE_ID}: listed amending acts with no op and no "
            "typed residual for the anchor:"
        )
        lines += [f"    {row.line()}" for row in rows]
    return "\n".join(lines)


def _fold_unaccounted_into_rc(
    rc: int, *, json_mode: bool, json_report: dict[str, WireValue] | None = None,
) -> int:
    """Expose the exact checked populations and any unavailable input."""
    missing: list[WireValue] = []
    coverage: dict[str, WireValue] = {}
    for jurisdiction, lane in _unaccounted_lanes().items():
        if not lane.available():
            if json_report is not None:
                coverage[jurisdiction] = {"coverage_status": "archive_unavailable", "anchors": []}
            elif not json_mode:
                print(f"\nCTSF amendment coverage — {jurisdiction}\n  Archive unavailable.")
            continue

        windows = _coverage_windows(lane)
        found = _missing_amendments(jurisdiction, windows)
        unavailable = [window for window in windows if window.coverage_status == "unavailable"]
        checked = sum(window.coverage_status == "checked" for window in windows)
        if found:
            _LOG.error(
                "CTSF gate FAIL (%s, %s): %s amending act(s) with no op and no typed residual: %s",
                jurisdiction, UNACCOUNTED_AMENDMENT_RULE_ID, len(found),
                ", ".join(row.line() for row in found),
            )
        if unavailable:
            _LOG.error(
                "CTSF gate incomplete (%s): %s",
                jurisdiction,
                "; ".join(f"{row.anchor}: {row.reason}" for row in unavailable),
            )
        if found or unavailable:
            rc = 1

        if json_report is not None:
            status = "incomplete" if unavailable else (
                "missing_amendments" if found else ("checked" if checked else "no_scorable_anchors")
            )
            coverage[jurisdiction] = {
                "coverage_status": status, "anchors": [window.to_wire() for window in windows],
            }
            missing.extend(
                {
                    "rule_id": UNACCOUNTED_AMENDMENT_RULE_ID,
                    "jurisdiction": row.jurisdiction,
                    "anchor": row.anchor,
                    "amendment": row.amendment,
                }
                for row in found
            )
        elif not json_mode:
            if checked and not unavailable:
                print("\n" + format_unaccounted_report(jurisdiction, found))
            else:
                print(f"\nCTSF amendment coverage — {jurisdiction}")
                print("  Incomplete." if unavailable else "  No anchors were checked.")
            if checked:
                print(f"  Checked {checked} anchor(s).")
            for window in windows:
                if window.coverage_status != "checked":
                    print(f"  {window.anchor}: {window.reason}")
            if unavailable and found:
                for row in found:
                    print(f"  {row.line()}")
    if json_report is not None:
        json_report["amendment_coverage"] = coverage
        json_report["unaccounted_amendments"] = missing
    return rc


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
