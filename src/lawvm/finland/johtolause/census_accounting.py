"""Full-accounting census split for the FI johtolause parser (Pro P0 #4).

The coarse swap-readiness census (``.tmp/validate_census.py``) sorts every
amendment johtolause into three buckets — 0-delta, declined, genuine-delta. That
is enough to track swap readiness but it is *not* full accounting: it does not
distinguish a decline that maps to a registered residue class from one that does
not (the closed-set guarantee), nor a genuine delta that is an intentional fix
from one that is an un-adjudicated parity miss.

This module turns the coarse census into the FIVE accounting buckets the "total
accounting, not total ownership" terminal state (Pro P0) requires. Every
eligible amendment johtolause lands in EXACTLY ONE bucket; a source or parser
failure before eligibility is a typed :class:`CensusResidual` carrying its
witness. The five buckets PARTITION the eligible denominator (their sum equals
the amendment-johtolause total), while residuals keep pre-denominator failures
visible rather than forcing them into a legal bucket.

The five buckets:

  1. ``grammar_owned_0delta`` — new parser owned it AND produced a byte-identical
     canonical model to the legacy parser. The ownership win.
  2. ``legacy_fallback_registered`` — new parser declined (raised ``OutOfScope``)
     and the generalized decline reason maps to a REGISTERED residue class via
     :func:`~...fallback_residue.classify_decline_reason`. Typed, accounted
     fallback.
  3. ``legacy_fallback_unregistered`` — new parser declined but the reason maps
     to NO registered class. MUST be 0: this is the closed-set guarantee wired
     end-to-end. Any occurrence is an un-accounted decline and a CI failure.
  4. ``genuine_delta_unclassified`` — new parser owned it but produced a
     DIFFERENT model than the legacy parser, and that difference is NOT (yet)
     adjudicated as an intentional correction. The parity-regression frontier.
  5. ``genuine_delta_adjudicated_fix`` — owned, differs from legacy, but the
     difference has been adjudicated as a DELIBERATE correction (the new parser
     is right, the legacy parser was wrong). For v0 there is no adjudication
     ledger, so this is 0; the bucket consults an (initially empty) adjudication
     set keyed by statute id, so a future ledger moves sids from
     ``unclassified`` -> ``adjudicated`` with no code change here.

This is a pure addition: it imports the corpus + parser lazily, changes no
parsing behavior, and is the accounting ledger over the swap boundary.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from lawvm.finland.johtolause.census_adjudication import (
    HUMAN_CORRECTED_OLD_WRONG,
    LEGACY_ADJUDICATED,
    NEW_BETTER_RECOVERY,
    OLD_EXACT_DUPLICATE_ONLY,
    PROVENANCE_ONLY_DELTA,
    SPAN_NORMALIZED,
    empty_sub_reason_counts,
    is_provenance_only_delta,
    is_old_exact_duplicate_only_delta,
    is_source_witnessed_additive_recovery,
    sub_reason_histogram,
)
from lawvm.finland.johtolause.fallback_residue import (
    classify_decline_reason,
    generalize_decline_reason,
)

# ---------------------------------------------------------------------------
# The five accounting buckets, in report order. Every amendment johtolause maps
# to exactly one of these ids.
# ---------------------------------------------------------------------------
CENSUS_ACCOUNTING_BUCKETS: tuple[str, ...] = (
    "grammar_owned_0delta",
    "legacy_fallback_registered",
    "legacy_fallback_unregistered",
    "genuine_delta_unclassified",
    "genuine_delta_adjudicated_fix",
)


@dataclass(frozen=True, slots=True)
class CensusResidual:
    """One eligible corpus unit that could not reach the five-way split.

    The five buckets intentionally retain their historical denominator (an
    amendment clause for which the legacy parser produced a verb group).  A
    source or legacy-parser failure is therefore not forced into a legal bucket;
    it is carried as an explicit typed residual with the source witness needed
    to repair the census boundary later.
    """

    statute_id: str
    stage: str
    reason_code: str
    detail: str
    source_snippet: str


# ---------------------------------------------------------------------------
# Adjudication ledger. Keyed by statute id; moves an owned genuine-delta clause
# from ``genuine_delta_unclassified`` into ``genuine_delta_adjudicated_fix`` —
# no code change in the classifier. ``census_accounting`` accepts an override so
# a test or a real ledger can inject its own set without mutating this default.
#
# These 33 sids are the ``adjudicated_parser_correction`` verdicts from the
# genuine-delta adjudication round (ledger:
# ). In each, the NEW
# johtolause parser is CORRECT and the OLD parser silently dropped content; the
# verdict authority (Pro ruling) is source-language reading + downstream replay
# effect, with Finlex/oracle supporting-only. Each entry carries its systematic
# class + a one-line evidence note so the accounting ledger is self-documenting.
#
# NOT included (``genuine_delta_unclassified`` = 1): the 1
# ``needs_source_verification`` {2002/723} (G_witness_span_only — replay-neutral
# span-attribution, undecidable now). The 3 former ``parity_bug`` verdicts
# {1995/551, 1991/1055, 1989/117} (E_lukuun_tilalle_collapse — NEW dropped a real
# inserted entity behind a scope-anchor-before-``uusi`` preamble) are now FIXED
# grammar-side (byte-identical to OLD) and are no longer genuine deltas.
#
# Systematic classes (mechanism -> why NEW is right):
#   A_kohta_special        named sub-qualifier ('X koskeva kohta', 'N ryhmän M
#                          kohta', 'M.N kohta', ...) NEW captures in
#                          sub_refs[0].special; OLD dropped it to '' (whole-§).
#   B_target_list_extend   coordinated target-list extension; OLD stopped early /
#                          merged, NEW keeps the full coordinated MUUTTAA/LISATA
#                          list.
#   C_desccoord_promote    '4 §:n A-C kohdat, D kohdan ...'; OLD flattened to
#                          bare 4 §, NEW promotes to SurfaceDescendantCoordination
#                          (residual deep kappale-tail still unmodelled, still
#                          strictly better than OLD).
#   D_provenance_overrun_old  OLD overran the 'sellaisina/näistä kuin ne ovat'
#                          provenance boundary, emitting spurious DUPLICATE
#                          targets re-derived from the tail; NEW stops at the
#                          boundary (duplicates would double-apply on replay).
#   F_phantom_node_old     OLD emitted a phantom empty-label trailing node; NEW
#                          emits the correct count.
# ---------------------------------------------------------------------------
FI_JOHTOLAUSE_GENUINE_DELTA_ADJUDICATED_FIXES_V0: frozenset[str] = frozenset(
    {
        # --- A_kohta_special (16): named sub-qualifier NEW captures, OLD dropped to ''
        "1955/7",  # '8 §:n 1 ryhmän f kohta' — OLD whole-§, NEW special='1 ryhmän f kohta'.
        "1989/1204",  # '15 §:n ... kohta' qualifier + MUUTTAA list 4->8 (A+B); OLD truncated.
        "1989/659",  # '10§:n Moottoriajoneuvorekisteriotetta koskeva kohta' — OLD dropped.
        "1989/754",  # '1§:n ... lääniä koskevan kohdan ... alakohdan' — OLD dropped.
        "1992/1397",  # three groups each name a 'X koskevan kohdan' sub-item; OLD dropped all.
        "2000/1040",  # '1 §:n Iisalmen käräjäoikeutta koskevan kohdan' — OLD dropped.
        "2000/684",  # '76 §:n I ryhmän 3 kohta' — OLD dropped sub-qualifier on 76 §.
        "2000/70",  # '2 §:n ... koskevat kohdat' (both groups) — OLD dropped both.
        "2001/1172",  # '1 §:n Tornion käräjäoikeutta koskeva kohta' — OLD dropped.
        "2002/543",  # '1 §:n 4.4 kohta' — OLD dropped, NEW special='4.4 kohta'.
        "2004/1133",  # '1 §:n Kauhavan käräjäoikeutta koskeva kohta' — OLD dropped.
        "2005/296",  # LISATA '3 §:n 11. kohta' — OLD dropped, NEW special='11. kohta'.
        "2008/618",  # '1 §:n Lahden käräjäoikeutta koskeva kohta' — OLD dropped.
        "2008/962",  # '22 §:n merkkejä 671―684 koskeva kohta' — OLD dropped.
        "2010/1385",  # '1 §:n Etelä-Savon käräjäoikeutta koskeva kohta' — OLD dropped.
        "2011/789",  # '1 §:n Ylivieska-Raahen käräjäoikeutta koskeva kohta' — OLD dropped.
        # --- B_target_list_extend (10): full coordinated target list NEW keeps, OLD stopped early
        "1957/299",  # '14 §:n vekseliä koskeva kohta, sekä 38, 45 ja 47 §'; OLD only 14 § (A+B).
        "1991/462",  # '1§:n ... koskevan kohdan ja 3§:n'; OLD only 1 § bare (A+B).
        "1992/316",  # MUUTTAA '17 §:n ... kohta, 18 §, 23 §'; OLD only 17 § bare (A+B).
        "1995/1282",  # MUUTTAA '13,14 §:n ... kohta, 15 §, 20 §...'; OLD only 13,14 bare (A+B).
        "2003/75",  # MUUTTAA list of 7; OLD only first 3 (A+B+C).
        "2003/917",  # '13,14 §:n ... koskevat kohdat ja 15 §'; OLD 13,14 bare (A+B).
        "2004/958",  # '13,14 §:n ... koskevat kohdat ja 15 §'; OLD 13,14 bare (A+B).
        "2006/908",  # LISATA 3 insertions; OLD captured 2, dropped 18 a § insertion.
        "2011/302",  # '16 §:n taulukon a kohta ja 18 §:n c kohta'; OLD stopped at 16 § bare (A+B).
        "2018/1311",  # '16 §:n merkkiä 317 ... ja 18 §:n merkkejä ...'; OLD only 16 § bare (A+B).
        # --- C_desccoord_promote (3): DescCoord(base, arms) NEW promotes, OLD flattened to bare §
        "1987/299",  # '4 §:n A-C kohdat, D kohdan ...'; OLD bare 4 §, NEW DescCoord.
        "1988/1073",  # same drafting pattern as 1987/299; OLD bare 4 §, NEW DescCoord.
        "1991/533",  # '4§:n A-C kohdat, D kohdan ...'; OLD bare 4 §, NEW DescCoord.
        # --- D_provenance_overrun_old (3): OLD emitted spurious DUPLICATEs past provenance boundary
        "1979/980",  # OLD nodes[5:7] = dup 44 §/DescCoord(45) re-derived from provenance tail.
        "1988/4",  # OLD 4th node = dup ScopeBlock CHAPTER 6 from 'näistä ...' provenance tail.
        "2008/559",  # OLD KUMOTA 4th node = dup 3 § from 'sellaisin kuin ne ovat ...' tail.
        # --- F_phantom_node_old (1): OLD emitted a phantom empty-label trailing node
        "2002/375",  # 'liitteet 1,5,6 ja 7' = 4 appendices; OLD emitted 5 (phantom empty-label).
    }
)


# ---------------------------------------------------------------------------
# Witness-span normalization (class G_witness_span_only). Distinct from the
# parser-correction ledger above: here NEW and OLD are STRUCTURALLY IDENTICAL
# (same labels/kinds/sub_targets/rule_ids/verb-group structure/ops) and replay is
# byte-identical — the ONLY difference is the per-node witness ``source_span``
# endpoint where one insertion node ends and the next begins. That is a
# replay-neutral span-attribution detail, so the clause is OWNED for swap
# purposes; it lands in ``genuine_delta_adjudicated_fix`` (bucket 5), not in
# ``unclassified``. A corpus-wide sweep (``compare_surface_models_structural``
# over every amendment johtolause) found EXACTLY ONE such clause, so this is a
# tight, audited allow-list — not a blanket tolerance. The diff harness'
# ``compare_surface_models_structural`` + its test pin the witness-span-only
# property, so a future STRUCTURAL divergence on this sid re-opens it.
# ---------------------------------------------------------------------------
FI_JOHTOLAUSE_GENUINE_DELTA_WITNESS_SPAN_NORMALIZED_V0: frozenset[str] = frozenset(
    {
        "2002/723",  # two adjacent LISATA insertion nodes' span boundaries differ
        #             (node[5].source_span[1] / node[6].source_span[0]); ops + replay
        #             identical. Only witness-span-only clause in the corpus.
    }
)


# ---------------------------------------------------------------------------
# Drop recovery (class H_both_parser_drop_recovery). These clauses were
# previously dropped by BOTH parsers (a shared silent-drop): NEW and OLD agreed
# on a lossy parse (typically a bare-chapter collapse or a dropped target behind
# an authority/heading anchor), so the clause sat in ``grammar_owned_0delta``
# (or in a registered decline). A targeted recognizer recovery now makes NEW
# capture the previously-dropped targets, so NEW diverges from the lossy OLD
# parse — NEW is strictly better (the recovered targets are named in the source
# and the totality predicate's drop flag clears). The clause is therefore an
# adjudicated correction and lands in ``genuine_delta_adjudicated_fix``, not in
# ``unclassified``. Evidence per sid: the recovery lane's regression test pins
# the dropped->recovered targets and the totality flag delta.
# ---------------------------------------------------------------------------
FI_JOHTOLAUSE_GENUINE_DELTA_DROP_RECOVERY_V0: frozenset[str] = frozenset(
    {
        # nimike chapter-heading recovery (`N luvun nimike` consumed as HEADING facet)
        "1937/249", "1948/626", "1958/150", "1960/362", "1969/323", "2004/1410",
        # labelled-subheading interspersed chapter list (`N luvun C väliotsikko, M-P §, ...`)
        "2003/1278", "2013/798", "2013/799", "2014/415",
        # bare-statute-name targets behind a leading `nojalla` authority basis
        "1957/230",  # legacy grabbed authority 99 §, dropped real 80/81 §
        "1987/1046",  # legacy grabbed authority 14 §, dropped real insert 4 a §
    }
)


# ---------------------------------------------------------------------------
# Insertion recovery (class I_insertion_recovery). These clauses carry a
# ``lisätään ... uusi X`` insertion that the legacy parser silently flattened or
# dropped: OLD modelled the insertion target as a plain ``SurfaceTargetRef`` (a
# bare reference, losing the alakohta/momentti/section being created) or omitted
# the LISATA verb group entirely. The johtolause insertion recognizers
# (``fi.insertion_alakohta_into_item`` / ``fi.insertion_section`` /
# ``fi.insertion_law_level_bare_section``) now make NEW emit the correct
# ``SurfaceInsertion`` node, so NEW diverges from the lossy OLD parse — NEW is
# strictly better (the inserted unit is named in the source and replays into the
# tree; the OLD reference parse would not create it). The clause is therefore an
# adjudicated correction and lands in ``genuine_delta_adjudicated_fix``, not in
# ``unclassified``. Verdict authority: source-language reading + replay effect
# (Finlex supporting-only). The recovery is replay-pinned: e.g. 2025/1253's
# ``1 kohtaan uusi c alakohta`` is materialization-tested to append sub-item ``c``
# under item 1 against the official consolidated text.
# ---------------------------------------------------------------------------
FI_JOHTOLAUSE_GENUINE_DELTA_INSERTION_RECOVERY_V0: frozenset[str] = frozenset(
    {
        "1976/672",  # 'lisätään lakiin uusi 3 a §' — OLD dropped the whole LISATA group;
        #             NEW emits SurfaceInsertion(3a §) (fi.insertion_law_level_bare_section).
        "2001/436",  # 'lisätään 1 §:n ... 6 kohtaan uusi c alakohta, uusi 4 a § ja 6 §:n ...
        #             uusi c alakohta' — OLD one bare ref (dropped 2 of 3 inserts + alakohta);
        #             NEW 3 SurfaceInsertion nodes (alakohta_into_item ×2 + section 4a).
        "2003/363",  # 'lisätään 1 §:n ... 13 kohtaan uusi c alakohta, 12 §:ään uusi 4 momentti
        #             ja uusi 20 a §' — OLD one bare ref; NEW 3 SurfaceInsertion nodes.
        "2014/650",  # 'lisätään ... 4 §:n 2 kohtaan uusi h alakohta' — OLD bare ref
        #             (item '2'); NEW SurfaceInsertion sub_target '2h'.
        "2014/692",  # 'lisätään ... 4 §:n 2 kohtaan ... uusi i alakohta' — OLD bare ref
        #             (item '2'); NEW SurfaceInsertion sub_target '2i'.
        "2018/387",  # LISATA tail '78 §:n 2 momentin 1 kohtaan uusi d alakohta' — OLD bare ref
        #             (item '1', dropped alakohta); NEW SurfaceInsertion sub_target '1d'.
        "2025/1253",  # 'lisätään 1 §:n 1 momentin 1 kohtaan uusi c alakohta' — OLD bare ref
        #             (item '1'); NEW SurfaceInsertion sub_target '1c' (replay-pinned).
    }
)


# ---------------------------------------------------------------------------
# Human-judged corrections (class C_new_replaces_wrong_old). The DISTINGUISHING
# property from the additive-recovery class (P2): NEW does NOT merely add on top
# of OLD — it REPLACES a wrong OLD node with a different one. A node replacement
# is a regression-or-correction ambiguity that only source-text reading resolves,
# so these CANNOT be soundly auto-detected and must stay a human sid-list. P2's
# preservation check correctly REJECTS each of these (NEW does not preserve the
# OLD node / adds a non-insertion verb group), routing them here rather than to
# new_better_recovery. Verdict authority: source-language reading.
# ---------------------------------------------------------------------------
FI_JOHTOLAUSE_GENUINE_DELTA_HUMAN_CORRECTIONS_V0: frozenset[str] = frozenset(
    {
        "1958/181",  # 'oikeudenkäymiskaaren 11 luvun 3 §:ään uusi 2 momentti' — OLD
        #            target = CHAPTER '11' (wrong; took the chapter container as the
        #            target, label '11'); NEW = SECTION '3' chapter='11' + momentti 2.
        #            NEW relabels OLD's node, so P2 rejects (not a preservation).
        "1958/182",  # 'oikeudenkäymiskaaren 10 luvun 7 §:ään uusi 2 momentti' — same
        #            shape: OLD CHAPTER '10', NEW SECTION '7' chapter='10' momentti 2.
        "2006/889",  # NEW recovers a whole SIIRTAA (jolloin-renumber) move group OLD
        #            missed entirely (16 § renumbered), AND expands the LISATA group;
        #            the move group has no johtolause source span, so P2 rejects the
        #            NEW-only verb group — a recovered move is a correction, not an add.
        "2011/322",  # same shape: NEW recovers a SIIRTAA move group (28 § renumbered)
        #            OLD missed, plus LISATA expansion; P2 rejects the NEW-only move.
    }
)


# ---------------------------------------------------------------------------
# Pinned baselines. A human bumps these deliberately when the split legitimately
# changes; the CI test fails on any un-bumped drift in the wrong direction.
# Measured live on the full canonical corpus at base 8aa37aee.
# ---------------------------------------------------------------------------
#: Floor on owned-and-byte-identical clauses. Ownership regression fails CI if
#: the live count drops below this. Moves with ownership: the corrigendum
#: authorialNote strip + E_lukuun_tilalle parity recovery raised it to 32974;
#: the both-parser drop-recovery round then moved 10 clauses out of byte-identical
#: ownership into adjudicated drop-recovery (NEW now better than the lossy OLD),
#: net landing at 32966.
FI_JOHTOLAUSE_GRAMMAR_OWNED_0DELTA_FLOOR: int = 32966

#: Ceiling on un-adjudicated owned genuine deltas. A NEW parity miss (an owned
#: clause that diverges from the legacy parser and is not adjudicated) pushes
#: this up and fails CI — the same parity guard the coarse census enforces, now
#: wired into the accounting partition.
#:
#: After the 2026-06-16 adjudication round, 33 of the 37 genuine deltas were
#: moved to ``genuine_delta_adjudicated_fix`` (see the ledger above). The 3
#: ``parity_bug`` verdicts {1995/551, 1991/1055, 1989/117} were then FIXED
#: grammar-side (E_lukuun_tilalle recovery), and the last one, 2002/723, was
#: adjudicated as a replay-neutral witness-span normalization (see
#: ``FI_JOHTOLAUSE_GENUINE_DELTA_WITNESS_SPAN_NORMALIZED_V0``). A later round then
#: added the insertion recognizers, which moved 5 more clauses out of the lossy
#: OLD parse into NEW-better insertion captures (class I_insertion_recovery, see
#: ``FI_JOHTOLAUSE_GENUINE_DELTA_INSERTION_RECOVERY_V0``); those are adjudicated,
#: not unclassified. Unclassified is 0: every genuine delta is accounted. Any NEW
#: parity miss pushes this above 0 and fails CI.
FI_JOHTOLAUSE_GENUINE_DELTA_UNCLASSIFIED_BASELINE: int = 0


def _generalize_delta_path(path: str) -> str:
    """Collapse an index-bearing delta path to its shape (``[3]`` -> ``[*]``)."""
    return re.sub(r"\[\d+\]", "[*]", path)


@dataclass(frozen=True)
class CensusAccountingResult:
    """Outcome of a full-accounting census split over the canonical corpus."""

    total_amendment_clauses: int
    #: bucket id -> count. Keys are exactly :data:`CENSUS_ACCOUNTING_BUCKETS`.
    buckets: dict[str, int]
    #: registered residue class_id -> count (refines ``legacy_fallback_registered``).
    legacy_class_counts: dict[str, int]
    #: generalized decline reasons mapping to no registered class (the
    #: ``legacy_fallback_unregistered`` membership; MUST be empty).
    unregistered_reasons: list[str]
    #: generalized genuine-delta shape -> count (refines the genuine-delta buckets).
    delta_shape_counts: dict[str, int]
    #: statute ids currently in ``genuine_delta_unclassified`` (the parity frontier).
    unclassified_delta_sids: list[str] = field(default_factory=list)
    #: adjudication sub-reason -> count (refines ``genuine_delta_adjudicated_fix``;
    #: the closed-five top-level contract is intact, but every adjudicated clause
    #: records WHY it was adjudicated so provenance noise and real corrections are
    #: not collapsed into one count). Keys are the closed
    #: :data:`ADJUDICATION_SUB_REASONS` set.
    adjudication_sub_reason_counts: dict[str, int] = field(
        default_factory=empty_sub_reason_counts
    )
    #: Corpus units excluded before the legacy denominator was established.
    #: These are visible residuals, never silent ``continue`` paths.
    residuals: tuple[CensusResidual, ...] = ()

    @property
    def partition_total(self) -> int:
        return sum(self.buckets.values())

    def is_partition(self) -> bool:
        """The five buckets sum to the amendment-johtolause total (no leak)."""
        return self.partition_total == self.total_amendment_clauses


def _adjudicate_legacy_sid(sid: str, adjudicated_fixes: frozenset[str]) -> str | None:
    """Return a sub-reason if ``sid`` is on any legacy/human sid-list, else None.

    Consulted as the layer BELOW the content predicates (Codex Q3): the four
    legacy sid-lists are kept as redundant-but-harmless transition guards (they
    still route to adjudicated), and the human corrections list catches the
    category-C cases the content predicates cannot soundly auto-detect.
    """
    if sid in FI_JOHTOLAUSE_GENUINE_DELTA_HUMAN_CORRECTIONS_V0:
        return HUMAN_CORRECTED_OLD_WRONG
    if sid in FI_JOHTOLAUSE_GENUINE_DELTA_WITNESS_SPAN_NORMALIZED_V0:
        return SPAN_NORMALIZED
    if (
        sid in adjudicated_fixes
        or sid in FI_JOHTOLAUSE_GENUINE_DELTA_DROP_RECOVERY_V0
        or sid in FI_JOHTOLAUSE_GENUINE_DELTA_INSERTION_RECOVERY_V0
    ):
        return LEGACY_ADJUDICATED
    return None


def census_accounting(
    limit: int = 0,
    *,
    adjudicated_fixes: frozenset[str] | None = None,
) -> CensusAccountingResult:
    """Split every amendment johtolause into the five accounting buckets.

    Runs the integrated grammar ``parse`` against the legacy ``surface_parse``
    over the full canonical corpus (or the first ``limit`` statute ids) on the
    identical filtered token stream, and classifies each in-scope clause into
    exactly one bucket. Requires the canonical Finlex corpus
    (``LAWVM_CANONICAL_DATA_ROOT``); imports the corpus + parser lazily so
    importing this module stays cheap.

    ``adjudicated_fixes`` overrides the (empty) v0 adjudication ledger: a clause
    that produces a genuine delta and whose sid is in this set lands in
    ``genuine_delta_adjudicated_fix`` instead of ``genuine_delta_unclassified``.
    """
    from farchive import Farchive

    from lawvm.finland.johtolause import surface_parse
    from lawvm.finland.johtolause.grammar import parser as new_parser
    from lawvm.finland.johtolause.grammar.diff import (
        compare_surface_models,
        parse_text_with,
    )
    from lawvm.finland.metadata import get_johtolause
    from lawvm.finland.transparent_store import TransparentCorpusStore
    from lawvm.tools.parse_bench import _archive_path

    if adjudicated_fixes is None:
        adjudicated_fixes = FI_JOHTOLAUSE_GENUINE_DELTA_ADJUDICATED_FIXES_V0

    store = TransparentCorpusStore(Farchive(_archive_path(), readonly=True))
    ids = store.list_statute_ids()
    if limit:
        ids = ids[:limit]

    counts: Counter[str] = Counter()
    legacy_class_counts: Counter[str] = Counter()
    unregistered_reasons: Counter[str] = Counter()
    delta_shape_counts: Counter[str] = Counter()
    sub_reason_counts: Counter[str] = Counter()
    unclassified_delta_sids: list[str] = []
    residuals: list[CensusResidual] = []
    total = 0

    def source_snippet(raw: bytes) -> str:
        return raw.decode("utf-8", errors="replace")[:400]

    for sid in ids:
        xb = store.read_source(sid) or store.read_amendment(sid)
        if not xb:
            continue
        try:
            johto = get_johtolause(xb) or ""
        except Exception as exc:
            residuals.append(
                CensusResidual(
                    statute_id=sid,
                    stage="johtolause_extraction",
                    reason_code="johtolause_extraction_failure",
                    detail=type(exc).__name__,
                    source_snippet=source_snippet(xb),
                )
            )
            continue
        if not johto:
            continue

        # Denominator: an amendment johtolause = OLD parser yields >= 1 verb group.
        try:
            old_model = parse_text_with(johto, surface_parse.parse)
        except Exception as exc:
            residuals.append(
                CensusResidual(
                    statute_id=sid,
                    stage="legacy_parser",
                    reason_code="legacy_parser_failure",
                    detail=type(exc).__name__,
                    source_snippet=johto[:400],
                )
            )
            continue
        if not old_model.verb_groups:
            continue
        total += 1

        # --- bucket 2/3: the new parser declined (clean fail-loud fallback) ----
        try:
            new_model = parse_text_with(johto, new_parser.parse)
        except new_parser.OutOfScope as exc:
            reason = generalize_decline_reason(str(exc))
            cid = classify_decline_reason(reason)
            if cid is None:
                counts["legacy_fallback_unregistered"] += 1
                unregistered_reasons[reason] += 1
            else:
                counts["legacy_fallback_registered"] += 1
                legacy_class_counts[cid] += 1
            continue
        except Exception as exc:  # noqa: BLE001  # lawvm-failloud: typed delta bucket
            # A non-decline crash is a genuine delta (the new parser did not
            # produce a comparable model), not a clean fallback. No NEW model
            # exists, so the content predicates cannot run — only the legacy/human
            # sid-lists can adjudicate it.
            shape = f"<crash:{type(exc).__name__}>"
            delta_shape_counts[shape] += 1
            sub = _adjudicate_legacy_sid(sid, adjudicated_fixes)
            if sub is not None:
                counts["genuine_delta_adjudicated_fix"] += 1
                sub_reason_counts[sub] += 1
            else:
                counts["genuine_delta_unclassified"] += 1
                unclassified_delta_sids.append(sid)
            continue

        # --- bucket 1/4/5: the new parser owned it ----------------------------
        report = compare_surface_models(old_model, new_model)
        if report.equal:
            counts["grammar_owned_0delta"] += 1
        else:
            shape = _generalize_delta_path(report.deltas[0].split(":", 1)[0])
            delta_shape_counts[shape] += 1
            # Layered adjudication (Codex Q3), most-specific first:
            #   grammar_owned_0delta (above) -> P1 -> P2 -> human sid-list ->
            #   legacy sid-lists -> unclassified.
            if is_provenance_only_delta(report.deltas):
                sub = PROVENANCE_ONLY_DELTA
            elif is_source_witnessed_additive_recovery(old_model, new_model):
                sub = NEW_BETTER_RECOVERY
            elif is_old_exact_duplicate_only_delta(old_model, new_model):
                sub = OLD_EXACT_DUPLICATE_ONLY
            else:
                sub = _adjudicate_legacy_sid(sid, adjudicated_fixes)
            if sub is not None:
                counts["genuine_delta_adjudicated_fix"] += 1
                sub_reason_counts[sub] += 1
            else:
                counts["genuine_delta_unclassified"] += 1
                unclassified_delta_sids.append(sid)

    # Materialize every bucket id (Counter omits zero-count keys) so the result
    # always carries the full closed set of five buckets.
    buckets = {b: counts.get(b, 0) for b in CENSUS_ACCOUNTING_BUCKETS}

    return CensusAccountingResult(
        total_amendment_clauses=total,
        buckets=buckets,
        legacy_class_counts=dict(legacy_class_counts),
        unregistered_reasons=sorted(unregistered_reasons),
        delta_shape_counts=dict(delta_shape_counts),
        unclassified_delta_sids=unclassified_delta_sids,
        adjudication_sub_reason_counts=sub_reason_histogram(sub_reason_counts),
        residuals=tuple(residuals),
    )


def format_accounting_report(result: CensusAccountingResult) -> str:
    """Render the five-bucket accounting scoreboard as human-readable text."""
    total = result.total_amendment_clauses

    def pct(n: int) -> str:
        return f"{100 * n / total:.2f}%" if total else "n/a"

    lines: list[str] = []
    lines.append("=" * 72)
    lines.append("FI JOHTOLAUSE FULL-ACCOUNTING CENSUS (five-bucket partition)")
    lines.append("=" * 72)
    lines.append(f"  total amendment johtolauses     : {total}")
    lines.append(f"  typed census residuals           : {len(result.residuals)}")
    lines.append("-" * 72)
    for b in CENSUS_ACCOUNTING_BUCKETS:
        n = result.buckets[b]
        lines.append(f"  {b:<32}: {n:6d}  ({pct(n)})")
    lines.append("-" * 72)
    lines.append(
        f"  partition sum                   : {result.partition_total:6d}  "
        f"(== total: {result.is_partition()})"
    )
    lines.append("")

    if result.legacy_class_counts:
        lines.append("-" * 72)
        lines.append("legacy_fallback_registered — by residue class")
        lines.append("-" * 72)
        for cid, n in sorted(
            result.legacy_class_counts.items(), key=lambda kv: -kv[1]
        ):
            lines.append(f"  {n:6d}  {cid}")
        lines.append("")

    if any(result.adjudication_sub_reason_counts.values()):
        lines.append("-" * 72)
        lines.append("genuine_delta_adjudicated_fix — by adjudication sub-reason")
        lines.append("-" * 72)
        for reason, n in sorted(
            result.adjudication_sub_reason_counts.items(), key=lambda kv: -kv[1]
        ):
            lines.append(f"  {n:6d}  {reason}")
        lines.append("")

    if result.delta_shape_counts:
        lines.append("-" * 72)
        lines.append("genuine-delta shapes (refines genuine_delta_* buckets)")
        lines.append("-" * 72)
        for shape, n in sorted(
            result.delta_shape_counts.items(), key=lambda kv: -kv[1]
        ):
            lines.append(f"  {n:6d}  {shape}")
        lines.append("")

    if result.unregistered_reasons:
        lines.append("-" * 72)
        lines.append("!! UNREGISTERED decline reasons (closed-set BREACH) !!")
        lines.append("-" * 72)
        for reason in result.unregistered_reasons:
            lines.append(f"  {reason}")
        lines.append("")

    return "\n".join(lines)


def main() -> None:
    import sys

    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    result = census_accounting(limit=limit)
    print(format_accounting_report(result))
    if not result.is_partition():
        raise SystemExit(
            f"PARTITION VIOLATION: buckets sum to {result.partition_total} "
            f"but total amendment clauses = {result.total_amendment_clauses}"
        )
    if result.buckets["legacy_fallback_unregistered"] != 0:
        raise SystemExit(
            "CLOSED-SET BREACH: legacy_fallback_unregistered != 0 "
            f"({result.buckets['legacy_fallback_unregistered']})"
        )


if __name__ == "__main__":
    main()
