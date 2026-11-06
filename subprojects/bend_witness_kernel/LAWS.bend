# ============================================================================
# LAWS.bend — human-owned law statements for the LawVM structural kernel model
#
# EXPERIMENTAL MODEL — NO PRODUCTION AUTHORITY.  These laws quantify over the
# bounded Bend carriers in kernel.bend (immutable labeled trees, raw-key
# paths, closed transition results), not over LawVM's legal authority.
#
# Conventions:
#   bind(t,d)          -> Bound{spine,node} | BMissing | BAmbiguous    (§4.4)
#   apply_edit(t,d,e)  -> Written{...} | Missing{d} | Ambiguous{d}
#   ws(t,spine,e)      -> the raw-spine write (replace_at shape)
#   diff(t,after)      -> observed changed paths (raw keys, dup collapse)
#   unique_walk(t,s)   -> every spine step names exactly one raw sibling
#
# Each law is an open claim; PROOF.bend fills them via `def Laws.<name>`.
# ============================================================================

import Base
import ./kernel.bend as kernel
import ./seam.bend as seam
import ./query.bend as query
import ./temporal.bend as tm
import ./pit.bend as pit
import ./legal_state.bend as ls
import ./cut.bend as cut
import ./rail.bend as rl
import ./sorted_insert.bend as si
import ./lineage.bend as lin
import ./bucket.bend as bk

# ---------------------------------------------------------------------------
# Gating: unresolved or ambiguous bindings cannot mutate.  A typed terminal
# preserves the input state exactly (no successor), and a Written result is
# only reachable through a Bound spine.
# ---------------------------------------------------------------------------

law missing_cannot_write:
  for +t: kernel.Tree
  for +d: kernel.Path()
  for +e: kernel.Edit
  {kernel.btag_eq(kernel.bind_tag(kernel.bind(t, d)), kernel.BTMissing{}) == True{} : Bool} ->
  {kernel.rtag_eq(kernel.result_tag(kernel.apply_edit(t, d, e)), kernel.RTMissing{}) == True{} : Bool}

law ambiguous_cannot_write:
  for +t: kernel.Tree
  for +d: kernel.Path()
  for +e: kernel.Edit
  {kernel.btag_eq(kernel.bind_tag(kernel.bind(t, d)), kernel.BTAmbiguous{}) == True{} : Bool} ->
  {kernel.rtag_eq(kernel.result_tag(kernel.apply_edit(t, d, e)), kernel.RTAmbiguous{}) == True{} : Bool}

law written_requires_bound:
  for +t: kernel.Tree
  for +d: kernel.Path()
  for +e: kernel.Edit
  {kernel.rtag_eq(kernel.result_tag(kernel.apply_edit(t, d, e)), kernel.RTWritten{}) == True{} : Bool} ->
  {kernel.btag_eq(kernel.bind_tag(kernel.bind(t, d)), kernel.BTBound{}) == True{} : Bool}

# ---------------------------------------------------------------------------
# Conservation of the boundary account (§1.0, §3.3): every observed changed
# path lands in exactly one bucket — covered or unexplained.  Nothing is
# silently dropped.
# ---------------------------------------------------------------------------

# partition emits (cov, un); the two buckets account for every changed path
# exactly once — the residual account never drops or double-counts a change.
law partition_total:
  for +ps: +List<kernel.Path()>
  for +al: +List<kernel.Path()>
  {kernel.part_total(kernel.partition(ps, al)) == kernel.paths_length(ps) : Nat}

# ---------------------------------------------------------------------------
# Deterministic replay: the transition fold emits exactly one typed terminal
# per admitted op (§1.8 total account — nothing is skipped or duplicated).
# ---------------------------------------------------------------------------

law replay_total:
  for +t: kernel.Tree
  for +ops: +List<kernel.ROp>
  {kernel.replay_len(kernel.replay(t, ops)) == kernel.ops_length(ops) : Nat}

# ---------------------------------------------------------------------------
# Identity / determinism of the observed diff: diff(t,t) emits no paths —
# a write that lands nothing produces an empty footprint and the stage
# cannot invent changes.
# ---------------------------------------------------------------------------

law diff_self_empty:
  for +t: kernel.Tree
  {kernel.diff(t, t) == Nil{} : +List<kernel.Path()>}

# ---------------------------------------------------------------------------
# No-op write: replacing a resolvable raw target by itself leaves the tree
# exactly unchanged (the witnessed write is a pure rewrite, not a mutation
# with side effects).
# ---------------------------------------------------------------------------

law noop_rewrite:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +n: kernel.Tree
  {kernel.node_at(t, s) == Some{n} : Maybe<&2, kernel.Tree>} ->
  {kernel.ws(t, s, kernel.Replace{n}) == t : kernel.Tree}

# ---------------------------------------------------------------------------
# Confinement (§1.0): under a unique raw spine, a witnessed replace can only
# be observed inside the declared boundary.  Every emitted changed path q
# extends parent(spine); nothing outside the boundary is reported.
# ---------------------------------------------------------------------------

law confined_replace:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +c: kernel.Tree
  for +q: kernel.Path()
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.nodup_spine(t, s) == True{} : Bool} ->
  {kernel.mem_path(q, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))) == True{} : Bool} ->
  {kernel.is_prefix(kernel.path_parent(s), q) == True{} : Bool}

law confined_remove:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +q: kernel.Path()
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.nodup_spine(t, s) == True{} : Bool} ->
  {kernel.mem_path(q, kernel.diff(t, kernel.ws(t, s, kernel.Remove{}))) == True{} : Bool} ->
  {kernel.is_prefix(kernel.path_parent(s), q) == True{} : Bool}

law confined_insert:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +al: Nat
  for +c: kernel.Tree
  for +q: kernel.Path()
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.nodup_spine(t, s) == True{} : Bool} ->
  {kernel.mem_path(q, kernel.diff(t, kernel.ws(t, s, kernel.InsertAfter{al, c}))) == True{} : Bool} ->
  {kernel.is_prefix(s, q) == True{} : Bool}

# ---------------------------------------------------------------------------
# Cone confinement (§1.0, weakened per-emission, widened domain): WITHOUT
# nodup_spine, every emitted path is merely COMPARABLE to the boundary —
# q <= B or B <= q.  A duplicate-key level either collapses to its level base
# (an ancestor of B) or descends past unchanged dup-groups; neither escapes
# the boundary cone.  This covers arbitrary resolved legal texts, including
# duplicate sibling keys the strict laws exclude.
# ---------------------------------------------------------------------------

law confined_replace_cone:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +c: kernel.Tree
  for +q: kernel.Path()
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.mem_path(q, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))) == True{} : Bool} ->
  {(kernel.is_prefix(q, kernel.path_parent(s)) || kernel.is_prefix(kernel.path_parent(s), q)) == True{} : Bool}

law confined_remove_cone:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +q: kernel.Path()
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.mem_path(q, kernel.diff(t, kernel.ws(t, s, kernel.Remove{}))) == True{} : Bool} ->
  {(kernel.is_prefix(q, kernel.path_parent(s)) || kernel.is_prefix(kernel.path_parent(s), q)) == True{} : Bool}

law confined_insert_cone:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +al: Nat
  for +c: kernel.Tree
  for +q: kernel.Path()
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.mem_path(q, kernel.diff(t, kernel.ws(t, s, kernel.InsertAfter{al, c}))) == True{} : Bool} ->
  {(kernel.is_prefix(q, s) || kernel.is_prefix(s, q)) == True{} : Bool}

# ---------------------------------------------------------------------------
# Positional-report confinement (§1.0): diff_positional — the exact
# positional report, no duplicate collapse — extends the boundary under
# wf + unique_walk alone, no nodup_spine.  The conservative diff's
# ancestor is an over-report of the observed footprint; the positional
# report stays strictly inside.  MODEL-SIDE: this is not independently
# proven to equal Python/legal actual change.  Premises are executable.
# ---------------------------------------------------------------------------

law confined_replace_positional:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +c: kernel.Tree
  for +q: kernel.Path()
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.mem_path(q, kernel.diff_pos(t, kernel.ws(t, s, kernel.Replace{c}))) == True{} : Bool} ->
  {kernel.is_prefix(kernel.path_parent(s), q) == True{} : Bool}

law confined_remove_positional:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +q: kernel.Path()
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.mem_path(q, kernel.diff_pos(t, kernel.ws(t, s, kernel.Remove{}))) == True{} : Bool} ->
  {kernel.is_prefix(kernel.path_parent(s), q) == True{} : Bool}

law confined_insert_positional:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +al: Nat
  for +c: kernel.Tree
  for +q: kernel.Path()
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.mem_path(q, kernel.diff_pos(t, kernel.ws(t, s, kernel.InsertAfter{al, c}))) == True{} : Bool} ->
  {kernel.is_prefix(s, q) == True{} : Bool}

# ---------------------------------------------------------------------------
# Content-sensitive partition conservation (§1.0): the two buckets account
# for every input element exactly — every q in ps lands in cov or un (no
# loss, no spurious), and no q lands in both (no double-count).  This is
# strictly stronger than the landed partition_total count law and mirrors
# mutation_boundary.partition_changed_paths' covered/unexplained account.
# Premises are executable; model-side claim only.
# ---------------------------------------------------------------------------

law partition_member_total:
  for +ps: +List<kernel.Path()>
  for +al: +List<kernel.Path()>
  for +q: kernel.Path()
  {kernel.mem_path(q, ps) == (kernel.mem_path(q, kernel.ppart.cov(kernel.partition(ps, al))) || kernel.mem_path(q, kernel.ppart.un(kernel.partition(ps, al)))) : Bool}

law partition_disjoint:
  for +ps: +List<kernel.Path()>
  for +al: +List<kernel.Path()>
  for +q: kernel.Path()
  {(kernel.mem_path(q, kernel.ppart.cov(kernel.partition(ps, al))) && kernel.mem_path(q, kernel.ppart.un(kernel.partition(ps, al)))) == False{} : Bool}

# ---------------------------------------------------------------------------
# Occurrence-count conservation (reviewer-tightened): membership iff and
# disjointness do NOT capture multiplicity ([A,A,B] -> [A]/[B,B] satisfies
# both).  This law states exact per-element accounting: every occurrence of
# q in the input appears in exactly one bucket the same number of times.
# Bucket ORDERING is intentionally not stated here (unproved).
# ---------------------------------------------------------------------------

law partition_count_total:
  for +ps: +List<kernel.Path()>
  for +al: +List<kernel.Path()>
  for +q: kernel.Path()
  {kernel.count_path(q, ps) == (kernel.count_path(q, kernel.ppart.cov(kernel.partition(ps, al))) + kernel.count_path(q, kernel.ppart.un(kernel.partition(ps, al))) : Nat) : Nat}

# ---------------------------------------------------------------------------
# Content-sensitive transition/history: replay's emitted result list IS the
# sequential-application history (not merely the right length), and the
# final tree IS sequential application of the ops' edits.  Model-side only.
# ---------------------------------------------------------------------------

law replay_results_content:
  for +t: kernel.Tree
  for +ops: +List<kernel.ROp>
  {kernel.rout.results(kernel.replay(t, ops)) == kernel.apply_seq(ops, t) : +List<kernel.WriteResult>}

law replay_tree_content:
  for +t: kernel.Tree
  for +ops: +List<kernel.ROp>
  {kernel.rout.tree(kernel.replay(t, ops)) == kernel.rfinal(ops, t) : kernel.Tree}

# ---------------------------------------------------------------------------
# Encoding-boundary classes (production-bridge premise): the Nat label
# codes the model quantifies over are an encoding of a bounded source
# label plane (kernel.Lbl).  These laws pin the EXACT conflation classes
# of that encoding and of model normalization on encoded labels, so the
# differential bridge's faithfulness boundary is proved, not asserted.
#
#   enc_class_eq   = same code ("20" ~ "2.", "0d" ~ "d", "0" ~ "0.")
#   norm_class_eq  = same model normalization — digit-sum on 2-digit codes
#                    ("23" ~ "5", "23" ~ "32", "5." ~ "23", "55" ~ "64")
#
# Both classes are strictly coarser than production _norm on the same
# labels — these laws bound the model's blindness precisely; they are
# descriptive model facts, not legal or production equivalence.
# ---------------------------------------------------------------------------

law enc_class_exact:
  for +a: kernel.Lbl
  for +b: kernel.Lbl
  {kernel.lbl_ok(a) == True{} : Bool} ->
  {kernel.lbl_ok(b) == True{} : Bool} ->
  {Nat.is_eq(kernel.enc(a), kernel.enc(b)) == kernel.enc_class_eq(a, b) : Bool}

law norm_code_exact:
  for +l: kernel.Lbl
  {kernel.lbl_ok(l) == True{} : Bool} ->
  {kernel.norm(kernel.enc(l)) == kernel.nl(l) : Nat}

law norm_code_class:
  for +a: kernel.Lbl
  for +b: kernel.Lbl
  {kernel.lbl_ok(a) == True{} : Bool} ->
  {kernel.lbl_ok(b) == True{} : Bool} ->
  {Nat.is_eq(kernel.norm(kernel.enc(a)), kernel.norm(kernel.enc(b))) == kernel.norm_class_eq(a, b) : Bool}

# ---------------------------------------------------------------------------
# Transition protocol (design_simplification §3 "One actual transition";
# seam.bend models core apply_seam.apply_op + derive_operation_outcome).
# Bind -> execute in isolation -> check the actual footprint -> adopt the
# state and its outcome together, or keep the prestate.
# ---------------------------------------------------------------------------

# derive_operation_outcome: APPLIED is only reachable from a landed write.
law derive_applied_requires_landed:
  for +lw: Bool
  for +cw: Bool
  for +mca: Bool
  for +fcw: Bool
  for +codes: Bool
  for +rec: seam.Rec
  for +noop: Bool
  for +idr: Bool
  {seam.is_applied(seam.derive_disp(lw, cw, mca, fcw, codes, rec, noop, idr)) == True{} : Bool} ->
  {lw == True{} : Bool}

# Zero-output (DECLARED_NOOP) needs an explicit idempotent declaration: an
# unresolved no-write is never reported as a successful zero-output.
law derive_noop_requires_declaration:
  for +lw: Bool
  for +cw: Bool
  for +mca: Bool
  for +fcw: Bool
  for +codes: Bool
  for +rec: seam.Rec
  for +noop: Bool
  for +idr: Bool
  {seam.is_noop(seam.derive_disp(lw, cw, mca, fcw, codes, rec, noop, idr)) == True{} : Bool} ->
  {noop == True{} : Bool}

# No failed candidate becomes current.
law seam_failed_keeps_base:
  for +m: seam.Mode
  for +b: kernel.Tree
  for +al: +List<kernel.Path()>
  for +cand: kernel.Tree
  for +mca: Bool
  for +noop: Bool
  {seam.sout.state(seam.seam(m, b, al, cand, mca, True{}, noop)) == b : kernel.Tree}

# A candidate that does not land leaves the exact prestate current.
law seam_unlanded_keeps_base:
  for +m: seam.Mode
  for +b: kernel.Tree
  for +al: +List<kernel.Path()>
  for +cand: kernel.Tree
  for +mca: Bool
  for +failed: Bool
  for +noop: Bool
  {seam.sout.landed(seam.seam(m, b, al, cand, mca, failed, noop)) == False{} : Bool} ->
  {seam.sout.state(seam.seam(m, b, al, cand, mca, failed, noop)) == b : kernel.Tree}

# A landed write adopts exactly the checked candidate (no re-execution).
law seam_landed_is_candidate:
  for +m: seam.Mode
  for +b: kernel.Tree
  for +al: +List<kernel.Path()>
  for +cand: kernel.Tree
  for +mca: Bool
  for +failed: Bool
  for +noop: Bool
  {seam.sout.landed(seam.seam(m, b, al, cand, mca, failed, noop)) == True{} : Bool} ->
  {seam.sout.state(seam.seam(m, b, al, cand, mca, failed, noop)) == cand : kernel.Tree}

# State and ledger are adopted together: the outcome says APPLIED exactly
# when the state advanced.
law seam_state_ledger_agree:
  for +m: seam.Mode
  for +b: kernel.Tree
  for +al: +List<kernel.Path()>
  for +cand: kernel.Tree
  for +mca: Bool
  for +failed: Bool
  for +noop: Bool
  {seam.is_applied(seam.sout.disp(seam.seam(m, b, al, cand, mca, failed, noop))) == seam.sout.landed(seam.seam(m, b, al, cand, mca, failed, noop)) : Bool}

# Every seam attempt yields an outcome the production carrier accepts (a
# rejected outcome always carries a typed residual).
law seam_outcome_total:
  for +m: seam.Mode
  for +b: kernel.Tree
  for +al: +List<kernel.Path()>
  for +cand: kernel.Tree
  for +mca: Bool
  for +failed: Bool
  for +noop: Bool
  {seam.is_invalid(seam.sout.disp(seam.seam(m, b, al, cand, mca, failed, noop))) == False{} : Bool}

# Block mode: the adopted state's actual footprint is inside the declared
# allowed prefixes (AGENTS §1.0 at the adoption point).
law seam_block_footprint:
  for +m: seam.Mode
  for +b: kernel.Tree
  for +al: +List<kernel.Path()>
  for +cand: kernel.Tree
  for +mca: Bool
  for +failed: Bool
  for +noop: Bool
  {seam.is_block(m) == True{} : Bool} ->
  {seam.sout.landed(seam.seam(m, b, al, cand, mca, failed, noop)) == True{} : Bool} ->
  {kernel.ppart.un(kernel.partition(kernel.diff(b, seam.sout.state(seam.seam(m, b, al, cand, mca, failed, noop))), al)) == Nil{} : +List<kernel.Path()>}

# MODEL-ONLY: a candidate bound to a stale prestate never becomes current.
law seam_stale_not_adopted:
  for +m: seam.Mode
  for +b: kernel.Tree
  for +al: +List<kernel.Path()>
  for +pre: kernel.Tree
  for +cand: kernel.Tree
  for +mca: Bool
  for +failed: Bool
  for +noop: Bool
  {seam.sout.landed(seam.seam_bound(m, b, al, pre, cand, mca, failed, noop)) == True{} : Bool} ->
  {kernel.node_eq(pre, b) == True{} : Bool}

# ---------------------------------------------------------------------------
# Mutation boundary at the receipt (AGENTS §1.0): changed_paths ⊆
# target_region(op).  Under the strict confinement premises the observed
# diff of a witnessed write has NO unexplained path against the kernel's
# allowed_prefixes (mutation_boundary.operation_storage_boundary_prefixes:
# REPEAL/remove -> parent, INSERT -> container, key-changing REPLACE ->
# parent).  The same-key REPLACE case (allowed = the target itself) is an
# open frontier: confinement is only proved to the parent.
# ---------------------------------------------------------------------------

law boundary_remove_explained:
  for +t: kernel.Tree
  for +s: kernel.Path()
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.nodup_spine(t, s) == True{} : Bool} ->
  {kernel.ppart.un(kernel.partition(kernel.diff(t, kernel.ws(t, s, kernel.Remove{})), kernel.allowed_prefixes(kernel.Remove{}, s))) == Nil{} : +List<kernel.Path()>}

law boundary_insert_explained:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +al: Nat
  for +c: kernel.Tree
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.nodup_spine(t, s) == True{} : Bool} ->
  {kernel.ppart.un(kernel.partition(kernel.diff(t, kernel.ws(t, s, kernel.InsertAfter{al, c})), kernel.allowed_prefixes(kernel.InsertAfter{al, c}, s))) == Nil{} : +List<kernel.Path()>}

law boundary_replace_rekey_explained:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +c: kernel.Tree
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.nodup_spine(t, s) == True{} : Bool} ->
  {kernel.repl_same_key(c, s) == False{} : Bool} ->
  {kernel.ppart.un(kernel.partition(kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})), kernel.allowed_prefixes(kernel.Replace{c}, s))) == Nil{} : +List<kernel.Path()>}

# ---------------------------------------------------------------------------
# Selection / query (query.bend).  A derived label index is a cache: the
# answer read through a rebuilt index equals the traversal answer, for every
# tree, base path and normalized query key (unscoped find_all).
# ---------------------------------------------------------------------------

law index_lookup_agrees:
  for t: kernel.Tree
  for +base: kernel.Path()
  for +k: kernel.Step
  {query.look(query.idx(t, base), k) == query.trav(t, base, k) : +List<kernel.Path()>}

# Commitment strength.  Full-value identity implies attrs-blind (V0)
# identity; the converse fails on a RestrictStartDate-style attribute pair,
# so a root that commits attributes strictly refines the V0 structural hash.

law full_root_refines_v0:
  for a: kernel.Tree
  for b: kernel.Tree
  {kernel.node_eq(a, b) == True{} : Bool} ->
  {kernel.node_eq(query.erase(a), query.erase(b)) == True{} : Bool}

law v0_conflates_restrict_start_date:
  {query.v0_conflates(query.rsd_a(), query.rsd_b()) == True{} : Bool}

# Scoped selection: the index branch of find_all (targets whose raw path has
# a scope entry as a strict raw prefix) answers exactly the semantic scoped
# traversal (targets with a strict ancestor carrying the scope's normalized
# key), in pre-order with multiplicity.  This is the reference the production
# no-index scoped branch must meet (it does not: see README).

law scoped_index_agrees:
  for +t: kernel.Tree
  for +ks: kernel.Step
  for +kt: kernel.Step
  {query.look_scoped(query.idx(t, Nil{}), ks, kt) == query.trav_sc(t, Nil{}, ks, kt) : +List<kernel.Path()>}

# ---------------------------------------------------------------------------
# Same-key Replace (allowed prefix = the target itself).  When the payload
# keeps the target's raw key, every emitted changed path extends the target
# path, and the receipt has no unexplained path against [spine].
# ---------------------------------------------------------------------------

law confined_replace_same_key:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +c: kernel.Tree
  for +q: kernel.Path()
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.nodup_spine(t, s) == True{} : Bool} ->
  {kernel.repl_same_key(c, s) == True{} : Bool} ->
  {kernel.mem_path(q, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))) == True{} : Bool} ->
  {kernel.is_prefix(s, q) == True{} : Bool}

law boundary_replace_same_key_explained:
  for +t: kernel.Tree
  for +s: kernel.Path()
  for +c: kernel.Tree
  {kernel.wf(t) == True{} : Bool} ->
  {kernel.unique_walk(t, s) == True{} : Bool} ->
  {kernel.nodup_spine(t, s) == True{} : Bool} ->
  {kernel.repl_same_key(c, s) == True{} : Bool} ->
  {kernel.ppart.un(kernel.partition(kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})), kernel.allowed_prefixes(kernel.Replace{c}, s))) == Nil{} : +List<kernel.Path()>}

# ---------------------------------------------------------------------------
# Same-moment planning (temporal.bend; AGENTS §1.7).  Conflict detection is
# a symmetric relation, two ops of one act never conflict, the planner's
# outcome for a same-moment pair does not depend on input order, and a
# conflict without a validated precedence winner is withheld (never resolved
# by list order).
# ---------------------------------------------------------------------------

law conflict_symmetric:
  for +l: tm.Op
  for +r: tm.Op
  {tm.conflict(l, r) == tm.conflict(r, l) : Bool}

law same_act_never_conflicts:
  for +l: tm.Op
  for +r: tm.Op
  {Nat.is_eq(tm.op.act(l), tm.op.act(r)) == True{} : Bool} ->
  {tm.conflict(l, r) == False{} : Bool}

law plan_order_independent:
  for +l: tm.Op
  for +r: tm.Op
  for +w: Nat
  {tm.plan2(l, r, w) == tm.plan2(r, l, w) : tm.Plan}

law conflict_withheld_without_precedence:
  for +l: tm.Op
  for +r: tm.Op
  {tm.conflict(l, r) == True{} : Bool} ->
  {tm.plan2(l, r, 0n) == tm.Withheld{} : tm.Plan}

# The winner branch: a validated winner naming a participant's act makes that
# participant the final write; a "winner" that is neither participant's act
# authorizes nothing and the conflict stays withheld.
law precedence_winner_last:
  for +l: tm.Op
  for +r: tm.Op
  for +w: Nat
  {tm.conflict(l, r) == True{} : Bool} ->
  {Nat.is_eq(w, tm.op.act(l)) == True{} : Bool} ->
  {tm.plan2(l, r, w) == tm.Last{tm.op.id(l)} : tm.Plan}

law precedence_nonparticipant_withheld:
  for +l: tm.Op
  for +r: tm.Op
  for +w: Nat
  {tm.conflict(l, r) == True{} : Bool} ->
  {Nat.is_eq(w, tm.op.act(l)) == False{} : Bool} ->
  {Nat.is_eq(w, tm.op.act(r)) == False{} : Bool} ->
  {tm.plan2(l, r, w) == tm.Withheld{} : tm.Plan}

# ---------------------------------------------------------------------------
# Point-in-time selection (pit.bend; MODEL-ONLY).  A committed transition is
# the selected successor ON its instant, NOT_YET strictly before it, and a
# successor stays a successor at every later instant; an unresolved required
# effect is never a successor and an unknown activation never fabricates
# NOT_YET; selection between two owned facts does not depend on their order
# (equal source orders are ambiguous, never resolved by position).
# ---------------------------------------------------------------------------

law successor_on_instant:
  for +o: Nat
  for +i: Nat
  {pit.status(pit.Committed{o, i}, i) == pit.Successor{} : pit.St}

law not_yet_before_instant:
  for +o: Nat
  for +i: Nat
  for +a: Nat
  {Nat.is_le(i, a) == False{} : Bool} ->
  {pit.status(pit.Committed{o, i}, a) == pit.NotYet{} : pit.St}

law successor_persists:
  for +f: pit.Fact
  for +a: Nat
  for +b: Nat
  {pit.is_successor(pit.status(f, a)) == True{} : Bool} ->
  {Nat.is_le(a, b) == True{} : Bool} ->
  {pit.is_successor(pit.status(f, b)) == True{} : Bool}

law unresolved_never_successor:
  for +o: Nat
  for +act: pit.Inst
  for +a: Nat
  {pit.is_successor(pit.status(pit.Unres{o, act}, a)) == False{} : Bool}

law unknown_activation_never_not_yet:
  for +o: Nat
  for +a: Nat
  {pit.status(pit.Unres{o, pit.Unknown{}}, a) == pit.Unresolved{} : pit.St}

law select_order_independent:
  for +x: pit.Fact
  for +y: pit.Fact
  {pit.select2(x, y) == pit.select2(y, x) : pit.Sel}

# ---------------------------------------------------------------------------
# Address-closed legal-state value (legal_state.bend; MODEL-ONLY).  A
# produced state partitions its declared loci: each has exactly one decided
# entry.  A missing, unresolved or stray entry blocks production (never an
# invented negative), and a fragment cannot fill a complete-statute slot.
# ---------------------------------------------------------------------------

law produced_locus_partitioned:
  for +us: +List<Nat>
  for +es: +List<ls.Entry>
  for +u: Nat
  {ls.produced(us, es) == True{} : Bool} ->
  {ls.mem_nat(u, us) == True{} : Bool} ->
  {ls.locus_ok(u, es) == True{} : Bool}

law missing_locus_not_produced:
  for +us: +List<Nat>
  for +es: +List<ls.Entry>
  for +u: Nat
  {ls.mem_nat(u, us) == True{} : Bool} ->
  {ls.count(u, es) == 0n : Nat} ->
  {ls.produced(us, es) == False{} : Bool}

law unresolved_locus_not_produced:
  for +us: +List<Nat>
  for +es: +List<ls.Entry>
  for +u: Nat
  {ls.mem_nat(u, us) == True{} : Bool} ->
  {ls.all_decided(u, es) == False{} : Bool} ->
  {ls.produced(us, es) == False{} : Bool}

law stray_entry_not_produced:
  for +us: +List<Nat>
  for +es: +List<ls.Entry>
  {ls.closed(es, us) == False{} : Bool} ->
  {ls.produced(us, es) == False{} : Bool}

law fragment_cannot_fill_full_slot:
  for +d: Nat
  {ls.fills(ls.FullSlot{}, ls.Fragment{d}) == False{} : Bool}

law fragment_fills_only_its_domain:
  for +d1: Nat
  for +d2: Nat
  {ls.fills(ls.FragmentSlot{d1}, ls.Fragment{d2}) == True{} : Bool} ->
  {d1 == d2 : Nat}

# ---------------------------------------------------------------------------
# Selected legal-state cut, per-locus selection (cut.bend; production
# differential against selected_legal_state_cut._select_locus and
# _check_locus).  A candidate after the query instant is NOT_YET; a locus
# selects at most one candidate; an equal-rank frontier selects none (it is
# withheld, never resolved by position); a base state with one later complete
# snapshot is retained strictly before the snapshot instant and the snapshot
# is the selected successor ON that instant.
# ---------------------------------------------------------------------------

law cut_inactive_before_instant:
  for +e: Nat
  for +ok: Bool
  for +b: Bool
  for +q: Nat
  for +l: Nat
  for +f1: Bool
  {Nat.is_le(e, q) == False{} : Bool} ->
  {cut.disp(cut.Cand{e, ok, b}, q, l, f1) == cut.Inactive{} : cut.Disp}

law cut_at_most_one_selected:
  for +cs: +List<cut.Cand>
  for +q: Nat
  {Nat.is_le(cut.nseld(cut.at(cs, q)), 1n) == True{} : Bool}

law cut_equal_rank_selects_none:
  for +cs: +List<cut.Cand>
  for +q: Nat
  {Nat.is_le(2n, cut.fc(cs, q, cut.latest(cs, q))) == True{} : Bool} ->
  {cut.nseld(cut.at(cs, q)) == 0n : Nat}

law cut_base_retained_before_instant:
  for +n: Nat
  for +q: Nat
  {Nat.is_le((1n + n : Nat), q) == False{} : Bool} ->
  {cut.out(cut.two(n), q) == cut.ORetain{} : cut.Out}

law cut_successor_on_instant:
  for +n: Nat
  {cut.out(cut.two(n), (1n + n : Nat)) == cut.OSelected{} : cut.Out}

# ---------------------------------------------------------------------------
# Temporary activation and cessation (rail.bend; production differential
# against timeline_selection.select_active_version_ex).  A temporary version
# is not yet in force before its activation day and governs inside its
# window; once every temporary version has expired the selection is exactly
# the background (permanent) selection at that day.  Cessation closes the
# temporary assignment; it does not undo the history: every permanent change
# made during the window stays in the background frontier.
# ---------------------------------------------------------------------------

law temporary_not_yet_before_activation:
  for +e: Nat
  for +x: Nat
  for +s: Nat
  for +q: Nat
  {Nat.is_le(e, q) == False{} : Bool} ->
  {rl.sel(rl.tw(e, x, s), q) == rl.RPick{0n} : rl.R}

law temporary_governs_in_window:
  for +e: Nat
  for +x: Nat
  for +s: Nat
  for +q: Nat
  {Nat.is_le(e, q) == True{} : Bool} ->
  {Nat.is_le(x, q) == False{} : Bool} ->
  {rl.sel(rl.tw(e, x, s), q) == rl.RPick{1n} : rl.R}

law cessation_is_background_selection:
  for +vs: +List<rl.V>
  for +q: Nat
  {rl.all_expired(vs, q) == True{} : Bool} ->
  {rl.sel(vs, q) == rl.bsel(vs, q) : rl.R}

# ---------------------------------------------------------------------------
# Sorted insertion (sorted_insert.bend; production differential against
# tree_ops.insert_sorted and move_at_witnessed).  Insertion adds exactly one
# child, removing that child gives back the original sibling list (no other
# sibling is dropped, duplicated or reordered), the inserted identity occurs
# exactly once, and insertion keeps a sorted kind run sorted.
# ---------------------------------------------------------------------------

law ins_length:
  for +cs: +List<si.C>
  for +x: si.C
  {si.len(si.ins(cs, x)) == (1n + si.len(cs) : Nat) : Nat}

law ins_conserves_siblings:
  for +cs: +List<si.C>
  for +x: si.C
  {si.mem_id(cs, si.c.id(x)) == False{} : Bool} ->
  {si.rm1(si.ins(cs, x), si.c.id(x)) == cs : +List<si.C>}

law ins_lands_once:
  for +cs: +List<si.C>
  for +x: si.C
  {si.mem_id(cs, si.c.id(x)) == False{} : Bool} ->
  {si.count_id(si.ins(cs, x), si.c.id(x)) == 1n : Nat}

law ins_keeps_sorted:
  for +k: Nat
  for +cs: +List<si.C>
  for +x: si.C
  {si.sorted(k, cs) == True{} : Bool} ->
  {si.sorted(k, si.ins(cs, x)) == True{} : Bool}

# ---------------------------------------------------------------------------
# Migration lineage waves (lineage.bend; production differential against
# timeline.current_address_from_migration_events and
# timeline.provision_lineage).  One effective date is one wave matched
# against the address held before it.  An event applies when its source is a
# prefix of that address; the destination replaces the prefix, so a chapter
# renumber carries its sections.  Events whose source is not such a prefix,
# and events after the query date, do not touch the wave.  Inside a wave the
# event order is not a choice.  A same-date chain A -> B, B -> C leaves the
# occupant of A at B.  A branch is terminal, and later waves continue from
# the address reached so far.  provision_lineage keeps the history of an
# unmoved provision whole, keeps a repeal dated on the move date in the
# window it closes, and leaves a content version dated on the move date out
# of that window.
# ---------------------------------------------------------------------------

law lineage_no_events:
  for +s: +List<Nat>
  for +as_of: Nat
  for +days: Nat
  {lin.lineage(s, Nil{}, as_of, days) == lin.LAt{s} : lin.Loc}

law wave_ignores_other_source:
  for +f: Nat
  for +s: +List<Nat>
  for +t: +List<Nat>
  for +es: +List<lin.Ev>
  for +cur: +List<Nat>
  for +d: Nat
  for +as_of: Nat
  for +acc: lin.Succ
  {lin.is_pre(s, cur) == False{} : Bool} ->
  {lin.wave.go(Con{lin.Ev{f, s, t}, es}, cur, d, as_of, acc) == lin.wave.go(es, cur, d, as_of, acc) : lin.Succ}

law wave_ignores_after_query:
  for +f: Nat
  for +s: +List<Nat>
  for +t: +List<Nat>
  for +es: +List<lin.Ev>
  for +cur: +List<Nat>
  for +d: Nat
  for +as_of: Nat
  for +acc: lin.Succ
  {Nat.is_eq(as_of, 0n) == False{} : Bool} ->
  {Nat.is_le(f, as_of) == False{} : Bool} ->
  {lin.wave.go(Con{lin.Ev{f, s, t}, es}, cur, d, as_of, acc) == lin.wave.go(es, cur, d, as_of, acc) : lin.Succ}

law wave_order_independent:
  for +e1: lin.Ev
  for +e2: lin.Ev
  for +es: +List<lin.Ev>
  for +cur: +List<Nat>
  for +d: Nat
  for +as_of: Nat
  for +acc: lin.Succ
  {lin.wave.go(Con{e1, Con{e2, es}}, cur, d, as_of, acc) == lin.wave.go(Con{e2, Con{e1, es}}, cur, d, as_of, acc) : lin.Succ}

law same_wave_chain_stays:
  for +a: +List<Nat>
  for +b: +List<Nat>
  for +c: +List<Nat>
  for +d: Nat
  {lin.leq(b, a) == False{} : Bool} ->
  {lin.is_pre(b, a) == False{} : Bool} ->
  {lin.adv(lin.LAt{a}, Con{lin.Ev{d, a, b}, Con{lin.Ev{d, b, c}, Nil{}}}, d, 0n) == lin.LAt{b} : lin.Loc}

law prefix_carries_descendant:
  for +f: +List<Nat>
  for +t: +List<Nat>
  for +r: +List<Nat>
  for +d: Nat
  {lin.leq(lin.app(t, r), lin.app(f, r)) == False{} : Bool} ->
  {lin.adv(lin.LAt{lin.app(f, r)}, Con{lin.Ev{d, f, t}, Nil{}}, d, 0n) == lin.LAt{lin.app(t, r)} : lin.Loc}

law branch_is_terminal:
  for +n: Nat
  for +d: Nat
  for +cur: +List<Nat>
  for +es: +List<lin.Ev>
  for +as_of: Nat
  {lin.wave(es, cur, d, as_of) == lin.SBranch{} : lin.Succ} ->
  {lin.walk((1n + n : Nat), d, lin.LAt{cur}, es, as_of) == lin.LBranch{} : lin.Loc}

law lineage_waves_compose:
  for +m: Nat
  for +n: Nat
  for +d: Nat
  for +l: lin.Loc
  for +es: +List<lin.Ev>
  for +as_of: Nat
  {lin.walk((m + n : Nat), d, l, es, as_of) == lin.walk(n, (d + m : Nat), lin.walk(m, d, l, es, as_of), es, as_of) : lin.Loc}

law provision_unmoved_keeps_history:
  for +s: +List<Nat>
  for +tls: +List<lin.TL>
  for +as_of: Nat
  for +days: Nat
  {lin.plin(s, Nil{}, tls, as_of, days) == lin.PLVers{lin.vids(lin.tl_of(tls, s), 0n, 0n, as_of)} : lin.PL}

law move_date_repeal_stays_in_closed_window:
  for +d: Nat
  for +i: Nat
  for +inc: Nat
  for +as_of: Nat
  {Nat.is_le(inc, d) == True{} : Bool} ->
  {(Nat.is_eq(as_of, 0n) || Nat.is_le(d, as_of)) == True{} : Bool} ->
  {lin.belongs(lin.Ver{d, False{}, i}, inc, d, as_of) == True{} : Bool}

law move_date_content_leaves_closed_window:
  for +d: Nat
  for +i: Nat
  for +inc: Nat
  for +as_of: Nat
  {Nat.is_eq(d, 0n) == False{} : Bool} ->
  {lin.belongs(lin.Ver{d, True{}, i}, inc, d, as_of) == False{} : Bool}

# ---------------------------------------------------------------------------
# n-ary same-moment buckets and winner_op_id (bucket.bend; production
# differential against op_ordering.order_ops with real precedence claims).
# The reorder of a bound conflict conserves every participant.  A bound
# winner_op_id is the final write.  Without a binding claim every participant
# is withheld.  With one, the non-participant slots keep their own ops.
# ---------------------------------------------------------------------------

law bucket_reorder_conserves:
  for +ps: +List<tm.Op>
  for +w: Nat
  for +wo: Nat
  for +i: Nat
  {bk.cnt(i, bk.reorder(ps, w, wo)) == bk.cnt(i, ps) : Nat}

law bucket_winner_op_last:
  for +ps: +List<tm.Op>
  for +w: Nat
  for +wo: Nat
  {tm.nz(wo) == True{} : Bool} ->
  {bk.has_op(w, wo, ps) == True{} : Bool} ->
  {bk.last_id(bk.reorder(ps, w, wo), 0n) == wo : Nat}

law bucket_unbound_withholds:
  for +ops: +List<tm.Op>
  for +w: Nat
  for +wo: Nat
  {bk.binds(bk.parts(ops, ops), w, wo) == False{} : Bool} ->
  {bk.plan(ops, w, wo) == bk.keep(ops, ops) : List<Nat>}

law bucket_bound_keeps_others:
  for +ops: +List<tm.Op>
  for +w: Nat
  for +wo: Nat
  {bk.binds(bk.parts(ops, ops), w, wo) == True{} : Bool} ->
  {bk.others(bk.flags(ops, ops), bk.plan(ops, w, wo)) == bk.keep(ops, ops) : List<Nat>}

# ---------------------------------------------------------------------------
# Several buckets and claims (bucket.bend mplan; production differential
# against order_ops).  A winner_op_id that is not unique among the
# participants never binds.  Claims for another bucket do not touch a
# bucket's resolution.  Claim list order never chooses a winner, and once two
# binding claims disagree no further claim resolves the bucket.
# ---------------------------------------------------------------------------

law duplicate_winner_op_never_binds:
  for +ps: +List<tm.Op>
  for +w: Nat
  for +wo: Nat
  {Nat.is_eq(wo, 0n) == False{} : Bool} ->
  {Nat.is_eq(bk.cnt(wo, ps), 1n) == False{} : Bool} ->
  {bk.binds(ps, w, wo) == False{} : Bool}

law claim_for_other_bucket_ignored:
  for +c: bk.Cl
  for +cs: +List<bk.Cl>
  for +all: +List<tm.Op>
  for +d: Nat
  for +t: Nat
  for +r: bk.Res
  {bk.cl.at(c, d, t) == False{} : Bool} ->
  {bk.resolve(Con{c, cs}, all, d, t, r) == bk.resolve(cs, all, d, t, r) : bk.Res}

law claim_order_independent:
  for +c1: bk.Cl
  for +c2: bk.Cl
  for +cs: +List<bk.Cl>
  for +all: +List<tm.Op>
  for +d: Nat
  for +t: Nat
  for +r: bk.Res
  {bk.resolve(Con{c1, Con{c2, cs}}, all, d, t, r) == bk.resolve(Con{c2, Con{c1, cs}}, all, d, t, r) : bk.Res}

law disagreement_stays_unresolved:
  for +cs: +List<bk.Cl>
  for +all: +List<tm.Op>
  for +d: Nat
  for +t: Nat
  {bk.resolve(cs, all, d, t, bk.RMany{}) == bk.RMany{} : bk.Res}

# ---------------------------------------------------------------------------
# Operation identity (bucket.bend uniq / mslot.id / mslot.tnt; production
# differential against order_ops, part 2 of bucket_multi_differential).  An
# op whose id is missing (0n) or shared adds no accepted entry, and neither
# does a participant of a bucket that holds such an op.
# ---------------------------------------------------------------------------

law ambiguous_identity_slot_withheld:
  for +o: tm.Op
  for +t: +List<tm.Op>
  for +cs: +List<bk.Cl>
  for +all: +List<tm.Op>
  for +before: +List<tm.Op>
  {bk.uniq(o, all) == False{} : Bool} ->
  {bk.mplan.go(Con{o, t}, cs, all, before) == bk.mplan.go(t, cs, all, bk.snoc(before, o)) : +List<Nat>}

law ambiguous_bucket_participant_withheld:
  for +o: tm.Op
  for +t: +List<tm.Op>
  for +cs: +List<bk.Cl>
  for +all: +List<tm.Op>
  for +before: +List<tm.Op>
  {bk.conf_any(o, all) == True{} : Bool} ->
  {bk.all_uniq(bk.kparts(all, all, tm.op.date(o), tm.op.target(o)), all) == False{} : Bool} ->
  {bk.mplan.go(Con{o, t}, cs, all, before) == bk.mplan.go(t, cs, all, bk.snoc(before, o)) : +List<Nat>}
