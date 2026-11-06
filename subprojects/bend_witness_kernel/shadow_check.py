#!/usr/bin/env python3
"""Opt-in shadow checker: Bend kernels recheck the decisions of real replays.

EXPERIMENTAL — EVIDENCE ONLY, NO AUTHORITY.  The checker runs real Finland
replays in-process (production on the host, through ``lv``) and observes,
with ``sys.setprofile``, every call to the production owners that have a
Bend kernel.  Observation is by code object, so it sees calls through every
import alias.  Nothing in ``src/`` is changed or wrapped.

For each observed decision the inputs and the production answer are encoded
as Nat records.  The pinned Bend binary recomputes the answer inside the
offline sandbox:

  owner (production)                                   kernel
  address_closed_profile_refusals                      legal_state.bend
  timeline_selection._select_active_version_after_scope_gate   rail.bend
  operation_calculus.derive_operation_outcome          seam.bend
  selected_legal_state_cut._select_locus               cut.bend
  op_ordering._admit_same_moment_conflicts             (census only)

Every decision is accounted: checked (model == production), or
out-of-profile with a named reason (an input the kernel does not model).
A checked disagreement fails the run.  A replay that refuses is reported
with its refusal; the decisions it made before refusing are still checked.

Usage (from the repository root):
    BEND=<pinned bend> lv uv run python subprojects/bend_witness_kernel/shadow_check.py \
        2023/127@2026-12-31 2024/716@2026-12-31
"""
import collections
import datetime as dt
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import diff_harness as D  # noqa: E402

D._load()

from lawvm.core import address_closed_legal_state as ACL  # noqa: E402
from lawvm.core import op_ordering  # noqa: E402
from lawvm.core import operation_calculus as OC  # noqa: E402
from lawvm.core import selected_legal_state_cut as SLC  # noqa: E402
from lawvm.core import timeline_selection as TS  # noqa: E402
from lawvm.core.ir import version_source_grouping_key  # noqa: E402

OWNERS = {
    ACL.address_closed_profile_refusals.__code__: "occupancy",
    TS._select_active_version_after_scope_gate.__code__: "selection",
    OC.derive_operation_outcome.__code__: "outcome",
    SLC._select_locus.__code__: "cut_locus",
    op_ordering._admit_same_moment_conflicts.__code__: "same_moment",
}
CAPTURE = {
    "occupancy": ("profile", "candidate"),
    "selection": ("timeline", "as_of", "query_type", "territory", "expires_as_of"),
    "outcome": ("operation", "identity", "candidate_write", "landed_write", "materializer_claimed_applied",
                "failed_candidate_write", "invariant_rejection_codes", "recovery_disposition", "no_op",
                "additional_residuals"),
    "cut_locus": ("row", "instant"),
    "same_moment": (),
}


class Recorder:
    """Records (owner, inputs, production answer) for every observed call."""

    def __init__(self):
        self.rows = []
        self._stack = []

    def __call__(self, frame, event, arg):
        owner = OWNERS.get(frame.f_code)
        if owner is None:
            return
        if event == "call":
            self._stack.append((frame, owner, {k: frame.f_locals.get(k) for k in CAPTURE[owner]}))
        elif event == "return" and self._stack and self._stack[-1][0] is frame:
            _, owner, inputs = self._stack.pop()
            self.rows.append((owner, inputs, arg))


# --- occupancy -> legal_state.bend -------------------------------------------

_POP = {ACL.AddressClosedRefusalFacet.ABSENT_LOCUS: "missing",
        ACL.AddressClosedRefusalFacet.OUTSIDE_LOCUS: "stray",
        ACL.AddressClosedRefusalFacet.REPEATED_LOCUS: "duplicate"}


def occupancy_term(inputs, answer, skip, corrupt=False):
    if answer is None:
        skip["production raised"] += 1
        return None
    ids = {}

    def code(locus_id):
        return ids.setdefault(locus_id, len(ids) + 1)

    us = [f"{code(l.locus_id)}n" for l in inputs["profile"].loci]
    es = [f"ls.Entry{{{code(l.locus_id)}n, ls.Pos{{}}}}" for l in inputs["candidate"].loci]
    got = {_POP[r.facet] for r in answer if r.facet in _POP}
    other = {r.facet for r in answer if r.facet not in _POP}
    ul, el = D._blst(us) if us else "Nil{}", D._blst(es) if es else "Nil{}"
    term = (f"beq(lmiss({ul}, {el}), {D._bbool(('missing' in got) != corrupt)}) && "
            f"beq(ls.closed({el}, {ul}), {D._bbool('stray' not in got)}) && "
            f"beq(ldup({ul}, {el}), {D._bbool('duplicate' in got)})")
    if not other:
        # population facets are the only refusals: produced iff none
        term += f" && beq(ls.produced({ul}, {el}), {D._bbool(not answer)})"
    else:
        skip["produced not compared: non-population facet " + ",".join(sorted(f.value for f in other))] += 1
    return "(" + term + ")"


# --- selection -> rail.bend ----------------------------------------------------

def _iso(s):
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return None


def selection_term(inputs, answer, skip, corrupt=False):
    tl, q = inputs["timeline"], inputs["as_of"]
    vs = list(tl.versions)
    reason = None
    if answer is None:
        reason = "production raised"
    elif inputs["query_type"] != "governing":
        reason = "query_type " + str(inputs["query_type"])
    elif inputs["territory"] is not None:
        reason = "territory query"
    elif inputs["expires_as_of"]:
        reason = "detached expiry horizon"
    elif any(v.applicability for v in vs):
        reason = "applicability"
    elif any(v.expires and (v.content is None or TS.content_is_repeal_placeholder(v.content)) for v in vs):
        reason = "expiring repeal placeholder"
    elif any(v.expires and _iso(v.expires) is None for v in vs):
        # production compares dates as strings; only an expiry needs calendar
        # arithmetic (its last in-force day), so only expiries must be ISO.
        reason = "non-ISO expiry"
    else:
        for rail in ("temporary", "permanent"):
            effs = [v.effective for v in vs if (v.variant_kind == "temporary") == (rail == "temporary")
                    and v.effective <= q and (not v.expires or v.expires > q)]
            # With distinct effective dates in each rail, production's
            # (effective, enacted) frontier key reduces to the effective date,
            # so enacted dates need no model field for a governing query.
            if len(effs) != len(set(effs)):
                reason = "equal-rank versions in one rail"
    if reason is not None:
        skip[reason] += 1
        return None
    days = {q} | {v.effective for v in vs}
    for v in vs:
        if v.expires:
            days |= {v.expires, (_iso(v.expires) - dt.timedelta(days=1)).isoformat()}
    rank = {d: i + 1 for i, d in enumerate(sorted(days))}
    srcs = {"": 0}
    mv = []
    for i, v in enumerate(vs):
        s = srcs.setdefault(version_source_grouping_key(v), len(srcs))
        mv.append(f"rl.V{{{i}n, {rank[v.effective]}n, {rank[v.expires] if v.expires else 0}n, "
                  f"{D._bbool(v.variant_kind == 'temporary')}, {s}n}}")
    if answer.selection_status == "absent":
        want = 0
    elif answer.selection_status == "selected":
        idx = [i for i, v in enumerate(vs) if v is answer.version]
        if not idx:
            skip["selected version not in the timeline"] += 1
            return None
        want = 2 + idx[0]
    else:
        want = 1
    return f"Nat.is_eq(rl.rcode(rl.sel({D._blst(mv) if mv else 'Nil{}'}, {rank[q]}n)), {want + 50 * corrupt}n)"


# --- outcome -> seam.bend --------------------------------------------------------

def outcome_term(inputs, answer, skip, corrupt=False):
    if inputs["additional_residuals"]:
        skip["additional residuals"] += 1
        return None
    rec = inputs["recovery_disposition"]
    if rec not in D._REC_SRC:
        skip["recovery disposition " + str(rec)] += 1
        return None
    idr = bool(inputs["identity"].residuals)
    a7 = (f"{D._bbool(inputs['landed_write'])}, {D._bbool(inputs['candidate_write'])}, "
          f"{D._bbool(inputs['materializer_claimed_applied'])}, {D._bbool(inputs['failed_candidate_write'])}, "
          f"{D._bbool(bool(inputs['invariant_rejection_codes']))}, {D._REC_SRC[rec]}, "
          f"{D._bbool(inputs['no_op'] is not None)}")
    if answer is None:   # production refused (the carrier requires a typed residual)
        return f"Nat.is_eq(seam.disp_code(seam.derive_disp({a7}, {D._bbool(idr)})), {9 if corrupt else 3}n)"
    d, s = D._DISP_CODE[answer.disposition.value] + 9 * corrupt, D._SUB_CODE[answer.subtype.value]
    return (f"(Nat.is_eq(seam.disp_code(seam.derive_disp({a7}, {D._bbool(idr)})), {d}n) && "
            f"Nat.is_eq(seam.sub_code(seam.derive_sub({a7})), {s}n))")


# --- per-locus cut selection -> cut.bend -------------------------------------------

_OC = {SLC.LocusOutcome.SELECTED_VERSION: 0, SLC.LocusOutcome.RETAIN_BASE_STATE: 1,
       SLC.LocusOutcome.WITHHELD_AMBIGUOUS: 2, SLC.LocusOutcome.UNAVAILABLE: 3}
_DC = {SLC.CandidateDisposition.INACTIVE_BEFORE_QUERY: 0, SLC.CandidateDisposition.UNAVAILABLE_FACT: 1,
       SLC.CandidateDisposition.ELIGIBLE_SELECTED: 2, SLC.CandidateDisposition.WITHHELD_CONFLICT: 3,
       SLC.CandidateDisposition.SUPERSEDED_BY_EXPLICIT_RELATION: 4}


def cut_term(inputs, answer, skip, corrupt=False):
    row, q = inputs["row"], inputs["instant"]
    reason = None
    if answer is None:
        reason = "production raised"
    elif row.address.special is not None:
        reason = "facet locus"
    elif row.crosswalk_reasons:
        reason = "crosswalk reason"
    elif any(c.role in SLC._BASE_ROLES and c.version.content != row.base_node for c in row.candidates):
        reason = "base content mismatch"
    if reason is not None:
        skip[reason] += 1
        return None
    days = sorted({q} | {c.version.effective for c in row.candidates})
    rank = {d: i + 1 for i, d in enumerate(days)}
    cs = [f"cut.Cand{{{rank[c.version.effective]}n, {D._bbool(not SLC._candidate_reasons(c))}, "
          f"{D._bbool(c.role in SLC._BASE_ROLES)}}}" for c in row.candidates]
    ds = [f"{_DC[c.disposition]}n" for c in answer.candidates]
    cl, dl = D._blst(cs) if cs else "Nil{}", D._blst(ds) if ds else "Nil{}"
    return (f"(Nat.is_eq(cut.ocode(cut.out({cl}, {rank[q]}n)), {_OC[answer.outcome] + 9 * corrupt}n) && "
            f"nleq(cut.dcodes(cut.at({cl}, {rank[q]}n)), {dl}))")


BUILDERS = {"occupancy": occupancy_term, "selection": selection_term, "outcome": outcome_term,
            "cut_locus": cut_term}
DEFS = {"occupancy": D._LS_DEFS, "cut_locus": D._CUT_DEFS}


def run_replay(parent, as_of, recorder):
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, call_replay_xml

    sys.setprofile(recorder)
    try:
        call_replay_xml(replay_xml, request=ReplayXmlRequest(parent_id=parent, mode="official_consolidation",
                                                             as_of=as_of, quiet=True),
                        sinks=ReplayXmlSinks(replay_meta_out={}))
        return "completed"
    except Exception as e:  # a refusal is reported, never hidden
        return f"refused: {type(e).__name__}: {str(e)[:160]}"
    finally:
        sys.setprofile(None)


def run_controlled(control, instant, recorder):
    """CONTROLLED, not a real replay: the selected-cut owner's own test subject
    (the real archived 2023/127 base with a controlled checked source and a
    test-asserted base origin), then compute_selected_legal_state at instant.
    It exercises the kernel owners that a real replay reaches only after the
    checked base origin exists."""
    repo = os.path.dirname(os.path.dirname(HERE))
    if repo not in sys.path:
        sys.path.insert(0, repo)
    import tests.test_selected_legal_state_cut as cut_tests

    sys.setprofile(recorder)
    try:
        subject = cut_tests._capture(control)
        outcome = SLC.compute_selected_legal_state(cut_tests._request(subject, instant))
        return f"controlled {control}: {type(outcome).__name__}"
    except Exception as e:
        return f"controlled {control} refused: {type(e).__name__}: {str(e)[:160]}"
    finally:
        sys.setprofile(None)


def check(rows):
    """Encode, recheck in Bend, and account every row.  Returns (ok, report lines)."""
    lines, ok = [], True
    by_owner = collections.defaultdict(list)
    for owner, inputs, answer in rows:
        by_owner[owner].append((inputs, answer))
    for owner in ("occupancy", "selection", "outcome", "cut_locus", "same_moment"):
        items = by_owner.get(owner, [])
        if owner not in BUILDERS:
            lines.append(f"  {owner}: {len(items)} decisions (census only, no kernel input)")
            continue
        skip, terms = collections.Counter(), []
        for inputs, answer in items:
            t = BUILDERS[owner](inputs, answer, skip)
            if t is not None:
                terms.append(t)
        agree = "n/a"
        if terms:
            bok, out = D._bend_eval(DEFS.get(owner, "") + D._bend_conj(terms, chunk=32))
            agree = "all agree" if bok else f"DISAGREEMENT ({out[:200]})"
            # negative control: the first checked decision with a corrupted
            # production answer must be refuted, or the comparison is vacuous.
            first = next((i, a) for i, a in items if BUILDERS[owner](i, a, collections.Counter()) is not None)
            bad = BUILDERS[owner](*first, collections.Counter(), corrupt=True)
            nok, nout = D._bend_eval(DEFS.get(owner, "") + D._bend_conj([bad]))
            refuted = (not nok) and "False{}" in nout
            agree += "; corrupted answer refuted" if refuted else "; NEGATIVE CONTROL NOT REFUTED"
            ok = ok and bok and refuted
        lines.append(f"  {owner}: {len(items)} decisions, {len(terms)} checked by Bend ({agree}), "
                     f"{sum(skip.values())} out of profile {dict(skip)}")
    return ok, lines


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    total_ok = True
    for spec in argv:
        parent, _, as_of = spec.partition("@")
        rec = Recorder()
        t0 = time.time()
        if parent.startswith("controlled:"):
            status = run_controlled(parent.split(":", 1)[1], as_of, rec)
        else:
            status = run_replay(parent, as_of, rec)
        ok, lines = check(rec.rows)
        total_ok = total_ok and ok
        print(f"{parent} @ {as_of}: replay {status} ({time.time() - t0:.1f}s); {len(rec.rows)} kernel-owner decisions")
        print("\n".join(lines))
    print("SHADOW CHECK " + ("PASS" if total_ok else "FAIL"))
    return 0 if total_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
