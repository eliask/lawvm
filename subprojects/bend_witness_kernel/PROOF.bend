# ============================================================================
# PROOF.bend — machine-checked proofs of the LawVM kernel-model laws.
# `bend PROOF.bend` must print ALL PROOFS CHECK (and with --verdict the
# BendTT kernel rechecks every def outside Base as a valid proof).
#
# v2: Nat-keyed model — refl lemmas are provable, so the confinement
# family is attackable.  Filled here: refl lemmas, diff_self_empty,
# noop_rewrite; confinement laws follow below as developed.
# ============================================================================

import Base
import ./LAWS.bend as Laws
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
# Proof infrastructure
# ---------------------------------------------------------------------------

# disc(True) = Empty, disc(False) = Unit — the motive for refuting
# h : {False{} == True{}} by rewriting the Empty goal through disc(_).
def disc(b: Bool) -> Type:
  match b:
    case True{}:
      Empty
    case False{}:
      Unit

def ft_empty(h: {False{} == True{} : Bool}) -> Empty:
  %h : disc(_)
  Unit{}

def absurd(-A: Type, e: Empty) -> A:
  Empty.absurd(A, e)

# ---------------------------------------------------------------------------
# Gating laws: missing / ambiguous bindings cannot mutate; Written requires
# a Bound spine.  Case analyses on the closed bind result.
# ---------------------------------------------------------------------------

def mcw.go(+t: kernel.Tree, +d: kernel.Path(), +e: kernel.Edit, b: kernel.Bind,
           h: {kernel.btag_eq(kernel.bind_tag(b), kernel.BTMissing{}) == True{} : Bool}) -> {kernel.rtag_eq(kernel.result_tag(kernel.apply_edit.go(t, d, e, b)), kernel.RTMissing{}) == True{} : Bool}:
  match b:
    case kernel.BMissing{}:
      {==}
    case kernel.Bound{+sp, +n}:
      absurd({kernel.rtag_eq(kernel.result_tag(kernel.apply_edit.go(t, d, e, b)), kernel.RTMissing{}) == True{} : Bool}, ft_empty(h))
    case kernel.BAmbiguous{}:
      absurd({kernel.rtag_eq(kernel.result_tag(kernel.apply_edit.go(t, d, e, b)), kernel.RTMissing{}) == True{} : Bool}, ft_empty(h))

def Laws.missing_cannot_write(t, d, e, h):
  mcw.go(t, d, e, kernel.bind(t, d), h)

def acw.go(+t: kernel.Tree, +d: kernel.Path(), +e: kernel.Edit, b: kernel.Bind,
           h: {kernel.btag_eq(kernel.bind_tag(b), kernel.BTAmbiguous{}) == True{} : Bool}) -> {kernel.rtag_eq(kernel.result_tag(kernel.apply_edit.go(t, d, e, b)), kernel.RTAmbiguous{}) == True{} : Bool}:
  match b:
    case kernel.BAmbiguous{}:
      {==}
    case kernel.Bound{+sp, +n}:
      absurd({kernel.rtag_eq(kernel.result_tag(kernel.apply_edit.go(t, d, e, b)), kernel.RTAmbiguous{}) == True{} : Bool}, ft_empty(h))
    case kernel.BMissing{}:
      absurd({kernel.rtag_eq(kernel.result_tag(kernel.apply_edit.go(t, d, e, b)), kernel.RTAmbiguous{}) == True{} : Bool}, ft_empty(h))

def Laws.ambiguous_cannot_write(t, d, e, h):
  acw.go(t, d, e, kernel.bind(t, d), h)

def wrb.go(+t: kernel.Tree, +d: kernel.Path(), +e: kernel.Edit, b: kernel.Bind,
           h: {kernel.rtag_eq(kernel.result_tag(kernel.apply_edit.go(t, d, e, b)), kernel.RTWritten{}) == True{} : Bool}) -> {kernel.btag_eq(kernel.bind_tag(b), kernel.BTBound{}) == True{} : Bool}:
  match b:
    case kernel.Bound{+sp, +n}:
      {==}
    case kernel.BMissing{}:
      absurd({kernel.btag_eq(kernel.bind_tag(b), kernel.BTBound{}) == True{} : Bool}, ft_empty(h))
    case kernel.BAmbiguous{}:
      absurd({kernel.btag_eq(kernel.bind_tag(b), kernel.BTBound{}) == True{} : Bool}, ft_empty(h))

def Laws.written_requires_bound(t, d, e, h):
  wrb.go(t, d, e, kernel.bind(t, d), h)

# ---------------------------------------------------------------------------
# Nat arithmetic lemmas (proved by Nat induction, needed by the account
# conservation laws).
# ---------------------------------------------------------------------------

def nat_add_0(+a: Nat) -> {(a + 0n : Nat) == a : Nat}:
  match a:
    case 0n:
      {==}
    case 1n+p:
      Equal.cong(Nat, Nat, u => (1n + u : Nat), (p + 0n : Nat), p, nat_add_0(p))

def nat_add_succ_r(+a: Nat, +b: Nat) -> {(a + (1n + b) : Nat) == (1n + (a + b) : Nat) : Nat}:
  match a:
    case 0n:
      {==}
    case 1n+p:
      Equal.cong(Nat, Nat, u => (1n + u : Nat), (p + (1n + b) : Nat), (1n + (p + b) : Nat), nat_add_succ_r(p, b))

def nat_add_comm(+a: Nat, +b: Nat) -> {(a + b : Nat) == (b + a : Nat) : Nat}:
  match a:
    case 0n:
      Equal.sym(Nat, (b + 0n : Nat), b, nat_add_0(b))
    case 1n+p:
      Equal.trans(Nat, (1n + (p + b) : Nat), (1n + (b + p) : Nat), (b + (1n + p) : Nat),
                  Equal.cong(Nat, Nat, u => (1n + u : Nat), (p + b : Nat), (b + p : Nat), nat_add_comm(p, b)),
                  Equal.sym(Nat, (b + (1n + p) : Nat), (1n + (b + p) : Nat), nat_add_succ_r(b, p)))

# partition_total: (cov, un) accounts for every changed path exactly once.
# ---------------------------------------------------------------------------

def pt.step(hit: Bool, +h: kernel.Path(), cov: +List<kernel.Path()>, un: +List<kernel.Path()>, +lt: Nat,
            ih: {(kernel.paths_length(cov) + kernel.paths_length(un) : Nat) == lt : Nat}) -> {kernel.part_total(kernel.partition.fin(hit, h, cov, un)) == (1n + lt : Nat) : Nat}:
  match hit:
    case True{}:
      Equal.cong(Nat, Nat, u => (1n + u : Nat), (kernel.paths_length(cov) + kernel.paths_length(un) : Nat), lt, ih)
    case False{}:
      Equal.trans(Nat, (kernel.paths_length(cov) + (1n + kernel.paths_length(un) : Nat) : Nat), (1n + (kernel.paths_length(cov) + kernel.paths_length(un) : Nat) : Nat), (1n + lt : Nat),
                  nat_add_succ_r(kernel.paths_length(cov), kernel.paths_length(un)),
                  Equal.cong(Nat, Nat, u => (1n + u : Nat), (kernel.paths_length(cov) + kernel.paths_length(un) : Nat), lt, ih))

def pt.cons(r: kernel.PathPair, hit: Bool, +h: kernel.Path(), +t2: +List<kernel.Path()>,
            ih: {kernel.part_total(r) == kernel.paths_length(t2) : Nat}) -> {kernel.part_total(kernel.partition.put(hit, h, r)) == kernel.paths_length(h <> t2) : Nat}:
  match r:
    case kernel.PP{+cov, +un}:
      pt.step(hit, h, cov, un, kernel.paths_length(t2), ih)

def Laws.partition_total(ps, al):
  match ps:
    case Nil{}:
      {==}
    case Con{+h, +t}:
      pt.cons(kernel.partition(t, al), kernel.covered_by(h, al), h, t, Laws.partition_total(t, al))

# ---------------------------------------------------------------------------
# replay_total: the transition fold emits exactly one typed terminal per
# admitted op.  Needs length preservation through the reversing accumulator.
# ---------------------------------------------------------------------------

def rev_len(xs: +List<kernel.WriteResult>, +acc: +List<kernel.WriteResult>) -> {kernel.results_length(List.reverse.go(&2, kernel.WriteResult, xs, acc)) == (kernel.results_length(xs) + kernel.results_length(acc) : Nat) : Nat}:
  match xs:
    case Nil{}:
      {==}
    case Con{+h, +t}:
      Equal.trans(Nat,
                  kernel.results_length(List.reverse.go(&2, kernel.WriteResult, t, h <> acc)),
                  (kernel.results_length(t) + kernel.results_length(h <> acc) : Nat),
                  ((1n + kernel.results_length(t) : Nat) + kernel.results_length(acc) : Nat),
                  rev_len(t, h <> acc),
                  Equal.trans(Nat,
                              (kernel.results_length(t) + kernel.results_length(h <> acc) : Nat),
                              (1n + (kernel.results_length(t) + kernel.results_length(acc) : Nat) : Nat),
                              ((1n + kernel.results_length(t) : Nat) + kernel.results_length(acc) : Nat),
                              nat_add_succ_r(kernel.results_length(t), kernel.results_length(acc)),
                              {==}))

def reverse_len(+xs: +List<kernel.WriteResult>) -> {kernel.results_length(List.reverse(&2, kernel.WriteResult, xs)) == kernel.results_length(xs) : Nat}:
  Equal.trans(Nat,
              kernel.results_length(List.reverse(&2, kernel.WriteResult, xs)),
              (kernel.results_length(xs) + kernel.results_length(Nil{}) : Nat),
              kernel.results_length(xs),
              rev_len(xs, Nil{}),
              nat_add_0(kernel.results_length(xs)))

def rt.written(+rest: +List<kernel.ROp>, after: kernel.Tree, +o: kernel.WriteResult, +acc: +List<kernel.WriteResult>,
               ih: @t2: kernel.Tree -> @acc2: +List<kernel.WriteResult> ->
                    {kernel.replay_len(kernel.replay.go(rest, t2, acc2)) == (kernel.ops_length(rest) + kernel.results_length(acc2) : Nat) : Nat}) -> {kernel.replay_len(kernel.replay.go(rest, after, o <> acc)) == ((1n + kernel.ops_length(rest) : Nat) + kernel.results_length(acc) : Nat) : Nat}:
  Equal.trans(Nat,
              kernel.replay_len(kernel.replay.go(rest, after, o <> acc)),
              (kernel.ops_length(rest) + kernel.results_length(o <> acc) : Nat),
              ((1n + kernel.ops_length(rest) : Nat) + kernel.results_length(acc) : Nat),
              ih(after)(o <> acc),
              Equal.trans(Nat,
                          (kernel.ops_length(rest) + kernel.results_length(o <> acc) : Nat),
                          (1n + (kernel.ops_length(rest) + kernel.results_length(acc) : Nat) : Nat),
                          ((1n + kernel.ops_length(rest) : Nat) + kernel.results_length(acc) : Nat),
                          nat_add_succ_r(kernel.ops_length(rest), kernel.results_length(acc)),
                          {==}))

def rt.other(+rest: +List<kernel.ROp>, +t: kernel.Tree, +o: kernel.WriteResult, +acc: +List<kernel.WriteResult>,
             ih: @t2: kernel.Tree -> @acc2: +List<kernel.WriteResult> ->
                  {kernel.replay_len(kernel.replay.go(rest, t2, acc2)) == (kernel.ops_length(rest) + kernel.results_length(acc2) : Nat) : Nat}) -> {kernel.replay_len(kernel.replay.go(rest, t, o <> acc)) == ((1n + kernel.ops_length(rest) : Nat) + kernel.results_length(acc) : Nat) : Nat}:
  Equal.trans(Nat,
              kernel.replay_len(kernel.replay.go(rest, t, o <> acc)),
              (kernel.ops_length(rest) + kernel.results_length(o <> acc) : Nat),
              ((1n + kernel.ops_length(rest) : Nat) + kernel.results_length(acc) : Nat),
              ih(t)(o <> acc),
              Equal.trans(Nat,
                          (kernel.ops_length(rest) + kernel.results_length(o <> acc) : Nat),
                          (1n + (kernel.ops_length(rest) + kernel.results_length(acc) : Nat) : Nat),
                          ((1n + kernel.ops_length(rest) : Nat) + kernel.results_length(acc) : Nat),
                          nat_add_succ_r(kernel.ops_length(rest), kernel.results_length(acc)),
                          {==}))

def rt.out(o: kernel.WriteResult, +t: kernel.Tree, +rest: +List<kernel.ROp>, +acc: +List<kernel.WriteResult>,
           ih: @t2: kernel.Tree -> @acc2: +List<kernel.WriteResult> ->
                {kernel.replay_len(kernel.replay.go(rest, t2, acc2)) == (kernel.ops_length(rest) + kernel.results_length(acc2) : Nat) : Nat}) -> {kernel.replay_len(kernel.replay.out(o, t, u => kernel.replay.go(rest, u, o <> acc))) == ((1n + kernel.ops_length(rest) : Nat) + kernel.results_length(acc) : Nat) : Nat}:
  match o:
    case kernel.Written{+a, +b, +l, +ob, +cv, +un, +bl}:
      rt.written(rest, a, o, acc, ih)
    case kernel.Missing{+d2}:
      rt.other(rest, t, o, acc, ih)
    case kernel.Ambiguous{+d2}:
      rt.other(rest, t, o, acc, ih)
    case kernel.Rejected{+d2}:
      rt.other(rest, t, o, acc, ih)

def rt.ind(ops: +List<kernel.ROp>, +t: kernel.Tree, +acc: +List<kernel.WriteResult>) -> {kernel.replay_len(kernel.replay.go(ops, t, acc)) == (kernel.ops_length(ops) + kernel.results_length(acc) : Nat) : Nat}:
  match ops:
    case Nil{}:
      Equal.trans(Nat,
                  kernel.results_length(List.reverse(&2, kernel.WriteResult, acc)),
                  kernel.results_length(acc),
                  (kernel.ops_length(Nil{}) + kernel.results_length(acc) : Nat),
                  reverse_len(acc),
                  {==})
    case Con{+op, +rest}:
      match op:
        case kernel.ROp{+d, +e}:
          rt.out(kernel.apply_edit(t, d, e), t, rest, acc, t2 => a2 => rt.ind(rest, t2, a2))

def Laws.replay_total(t, ops):
  Equal.trans(Nat,
              kernel.replay_len(kernel.replay.go(ops, t, Nil{})),
              (kernel.ops_length(ops) + kernel.results_length(Nil{}) : Nat),
              kernel.ops_length(ops),
              rt.ind(ops, t, Nil{}),
              nat_add_0(kernel.ops_length(ops)))

# ---------------------------------------------------------------------------
# Reflexivity lemmas — Nat.is_eq is match-recursive
# (Nat.cmp), so {Nat.is_eq(x,x) == True} is provable by induction, unlike the
# v1 String.eq (Word.cmp builtin, stuck on open terms).
# ---------------------------------------------------------------------------

def nat_is_eq_refl(+x: Nat) -> {Nat.is_eq(x, x) == True{} : Bool}:
  match x:
    case 0n:
      {==}
    case 1n+p:
      nat_is_eq_refl(p)

def and_true(+a: Bool, +b: Bool, h1: {a == True{} : Bool}, h2: {b == True{} : Bool}) -> {(a && b) == True{} : Bool}:
  match a:
    case True{}:
      match b:
        case True{}:
          {==}
        case False{}:
          absurd({(a && b) == True{} : Bool}, ft_empty(h2))
    case False{}:
      absurd({(a && b) == True{} : Bool}, ft_empty(h1))

def step_eq_refl(+s: kernel.Step) -> {kernel.step_eq(s, s) == True{} : Bool}:
  match s:
    case kernel.Step{+k, +l}:
      and_true(Nat.is_eq(k, k), Nat.is_eq(l, l), nat_is_eq_refl(k), nat_is_eq_refl(l))

def keys_eq_refl(+ks: +List<kernel.Step>) -> {kernel.keys_eq(ks, ks) == True{} : Bool}:
  match ks:
    case Nil{}:
      {==}
    case Con{+h, +t}:
      and_true(kernel.step_eq(h, h), kernel.keys_eq(t, t), step_eq_refl(h), keys_eq_refl(t))

def attr_eq_refl(+a: kernel.Attr) -> {kernel.attr_eq(a, a) == True{} : Bool}:
  match a:
    case kernel.Attr{+k, +v}:
      and_true(Nat.is_eq(k, k), Nat.is_eq(v, v), nat_is_eq_refl(k), nat_is_eq_refl(v))

def attrs_eq_refl(+as: +List<kernel.Attr>) -> {kernel.attrs_eq(as, as) == True{} : Bool}:
  match as:
    case Nil{}:
      {==}
    case Con{+h, +t}:
      and_true(kernel.attr_eq(h, h), kernel.attrs_eq(t, t), attr_eq_refl(h), attrs_eq_refl(t))

def shape_eq_refl(+k: Nat, +l: Nat, +x: Nat, +a: +List<kernel.Attr>, +kids: kernel.Tree) -> {kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kids}) == True{} : Bool}:
  and_true(Nat.is_eq(k, k) && Nat.is_eq(l, l) && Nat.is_eq(x, x), kernel.attrs_eq(a, a),
           and_true(Nat.is_eq(k, k) && Nat.is_eq(l, l), Nat.is_eq(x, x),
                    and_true(Nat.is_eq(k, k), Nat.is_eq(l, l), nat_is_eq_refl(k), nat_is_eq_refl(l)),
                    nat_is_eq_refl(x)),
           attrs_eq_refl(a))

def node_eq_refl(+t: kernel.Tree) -> {kernel.node_eq(t, t) == True{} : Bool}:
  match t:
    case kernel.N{+k, +l, +x, +a, +kids}:
      and_true(Nat.is_eq(k, k) && Nat.is_eq(l, l) && Nat.is_eq(x, x) && kernel.attrs_eq(a, a), kernel.node_eq(kids, kids),
               and_true(Nat.is_eq(k, k) && Nat.is_eq(l, l) && Nat.is_eq(x, x), kernel.attrs_eq(a, a),
                        and_true(Nat.is_eq(k, k) && Nat.is_eq(l, l), Nat.is_eq(x, x),
                                 and_true(Nat.is_eq(k, k), Nat.is_eq(l, l), nat_is_eq_refl(k), nat_is_eq_refl(l)),
                                 nat_is_eq_refl(x)),
                        attrs_eq_refl(a)),
               node_eq_refl(kids))
    case kernel.K{+h, +tl}:
      and_true(kernel.node_eq(h, h), kernel.node_eq(tl, tl), node_eq_refl(h), node_eq_refl(tl))
    case kernel.E{}:
      {==}

# ---------------------------------------------------------------------------
# diff_self_empty: diff_from(t,t,b,d) == Nil for every tree, base and dup
# context.  Structural induction on t; computed scrutinees are passed
# eagerly into selector helpers (Bend bans matching on computed values).
# ---------------------------------------------------------------------------

def dse.pair(+nd: Nat, +pr: +List<kernel.Path()>, +rr: +List<kernel.Path()>,
             p_pr: {pr == Nil{} : +List<kernel.Path()>},
             p_rr: {rr == Nil{} : +List<kernel.Path()>}) -> {kernel.diff_from.pair(nd, pr, rr) == Nil{} : +List<kernel.Path()>}:
  match nd:
    case 0n:
      %Equal.sym(+List<kernel.Path()>, pr, Nil{}, p_pr) : {kernel.paths_append(_, rr) == Nil{} : +List<kernel.Path()>}
      p_rr
    case 1n+m:
      match m:
        case 0n:
          %Equal.sym(+List<kernel.Path()>, pr, Nil{}, p_pr) : {kernel.paths_append(_, rr) == Nil{} : +List<kernel.Path()>}
          p_rr
        case 1n+q:
          p_rr

def dse.dup(+hd: Bool, +ne: Bool, +gok: Bool, +b: kernel.Path(),
            +inil: +List<kernel.Path()>, +idup: +List<kernel.Path()>,
            p_ne: {ne == True{} : Bool},
            p_inil: {inil == Nil{} : +List<kernel.Path()>}) -> {kernel.diff_from.dup(hd, ne, gok, b, inil, idup) == Nil{} : +List<kernel.Path()>}:
  match hd:
    case True{}:
      match ne:
        case True{}:
          {==}
        case False{}:
          absurd({kernel.diff_from.dup(hd, ne, gok, b, inil, idup) == Nil{} : +List<kernel.Path()>}, ft_empty(p_ne))
    case False{}:
      p_inil

def dse.shape(+sh: Bool, +ke: Bool, +b: kernel.Path(), +dd: +List<kernel.Path()>,
              p_sh: {sh == True{} : Bool},
              p_ke: {ke == True{} : Bool},
              p_dd: {dd == Nil{} : +List<kernel.Path()>}) -> {kernel.diff_from.shape(sh, ke, b, dd) == Nil{} : +List<kernel.Path()>}:
  match sh:
    case True{}:
      match ke:
        case True{}:
          p_dd
        case False{}:
          absurd({kernel.diff_from.shape(sh, ke, b, dd) == Nil{} : +List<kernel.Path()>}, ft_empty(p_ke))
    case False{}:
      absurd({kernel.diff_from.shape(sh, ke, b, dd) == Nil{} : +List<kernel.Path()>}, ft_empty(p_sh))

def dse(t: kernel.Tree, +b: kernel.Path(), +d: +List<kernel.Step>) -> {kernel.diff_from(t, t, b, d) == Nil{} : +List<kernel.Path()>}:
  match t:
    case kernel.N{+k, +l, +x, +a, +kids}:
      dse.shape(kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kids}),
                kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kids)),
                b,
                kernel.diff_from.dup(kernel.keys_has_dup(kernel.kids_keys(kids)),
                                     kernel.node_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kids}),
                                     kernel.dup_pairs_ok(kids, kids, kernel.kids_keys(kids)),
                                     b,
                                     kernel.diff_from(kids, kids, b, Nil{}),
                                     kernel.diff_from(kids, kids, b, kernel.kids_keys(kids))),
                shape_eq_refl(k, l, x, a, kids),
                keys_eq_refl(kernel.kids_keys(kids)),
                dse.dup(kernel.keys_has_dup(kernel.kids_keys(kids)),
                        kernel.node_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kids}),
                        kernel.dup_pairs_ok(kids, kids, kernel.kids_keys(kids)),
                        b,
                        kernel.diff_from(kids, kids, b, Nil{}),
                        kernel.diff_from(kids, kids, b, kernel.kids_keys(kids)),
                        node_eq_refl(kernel.N{k, l, x, a, kids}),
                        dse(kids, b, Nil{})))
    case kernel.K{+h, +tl}:
      dse.pair(kernel.count_step(kernel.key_of(h), d),
               kernel.diff_from(h, h, kernel.steps_append(b, kernel.key_of(h) <> Nil{}), d),
               kernel.diff_from(tl, tl, b, d),
               dse(h, kernel.steps_append(b, kernel.key_of(h) <> Nil{}), d),
               dse(tl, b, d))
    case kernel.E{}:
      {==}

def Laws.diff_self_empty(t):
  dse(t, Nil{}, Nil{})

# ---------------------------------------------------------------------------
# noop_rewrite: {node_at(t,s) == Some{n}} -> {ws(t,s,Replace{n}) == t}.
# The proof follows the raw-key scan shared by node_at and ws.
# ---------------------------------------------------------------------------

# discriminator motive for {None{} == Some{n}} refutation
def mdisc(m: Maybe<&2, kernel.Tree>) -> Type:
  match m:
    case None{}:
      Unit
    case Some{+n}:
      Empty

def none_some_empty(+n: kernel.Tree, e: {None{} == Some{n} : Maybe<&2, kernel.Tree>}) -> Empty:
  %e : mdisc(_)
  Unit{}

# Some injectivity: {Some{a} == Some{b}} -> {a == b}
def unsm(+m: Maybe<&2, kernel.Tree>) -> kernel.Tree:
  match m:
    case Some{+n}:
      n
    case None{}:
      kernel.E{}

def some_inj(+a: kernel.Tree, +b: kernel.Tree,
             e: {Some{a} == Some{b} : Maybe<&2, kernel.Tree>}) -> {a == b : kernel.Tree}:
  %e : {a == unsm(_) : kernel.Tree}
  {==}

def nwr.deep(+tl: kernel.Tree, +hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
             +s: kernel.Path(), +h_: kernel.Step, +t_: kernel.Path(), +n: kernel.Tree,
             +r: Maybe<&2, kernel.Tree>,
             p: {kernel.node_at.deep(r, kernel.node_at(tl, s)) == Some{n} : Maybe<&2, kernel.Tree>},
             pr: {kernel.node_at(hkids, h_ <> t_) == r : Maybe<&2, kernel.Tree>},
             ih_kids: @p2: {kernel.node_at(hkids, h_ <> t_) == Some{n} : Maybe<&2, kernel.Tree>} -> {kernel.ws(hkids, h_ <> t_, kernel.Replace{n}) == hkids : kernel.Tree},
             ih_tl: @p2: {kernel.node_at(tl, s) == Some{n} : Maybe<&2, kernel.Tree>} -> {kernel.ws(tl, s, kernel.Replace{n}) == tl : kernel.Tree}) -> {kernel.ws.deep(tl, kernel.N{hk, hl, hx, ha, hkids}, kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, h_ <> t_, kernel.Replace{n}), kernel.ws(tl, s, kernel.Replace{n}), r) == kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl} : kernel.Tree}:
  match r:
    case Some{+n2}:
      Equal.cong(kernel.Tree, kernel.Tree, u => kernel.K{u, tl},
                 kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, h_ <> t_, kernel.Replace{n}), kernel.N{hk, hl, hx, ha, hkids},
                 Equal.cong(kernel.Tree, kernel.Tree, u => kernel.N{hk, hl, hx, ha, u},
                            kernel.ws(hkids, h_ <> t_, kernel.Replace{n}), hkids,
                            ih_kids(Equal.trans(Maybe<&2, kernel.Tree>, kernel.node_at(hkids, h_ <> t_), Some{n2}, Some{n},
                                                pr, Equal.cong(kernel.Tree, Maybe<&2, kernel.Tree>, u => Some{u}, n2, n, some_inj(n2, n, p))))))
    case None{}:
      Equal.cong(kernel.Tree, kernel.Tree, u => kernel.K{kernel.N{hk, hl, hx, ha, hkids}, u},
                 kernel.ws(tl, s, kernel.Replace{n}), tl, ih_tl(p))

def nwr.hit(+tl: kernel.Tree, +step: kernel.Step, +hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
            +hit: Bool, +rest: kernel.Path(), +n: kernel.Tree,
            p: {kernel.node_at.hit(hit, kernel.N{hk, hl, hx, ha, hkids}, rest, kernel.node_at(kernel.N{hk, hl, hx, ha, hkids}, rest), kernel.node_at(tl, step <> rest)) == Some{n} : Maybe<&2, kernel.Tree>},
            ih_kids: @p2: {kernel.node_at(hkids, rest) == Some{n} : Maybe<&2, kernel.Tree>} -> {kernel.ws(hkids, rest, kernel.Replace{n}) == hkids : kernel.Tree},
            ih_tl: @p2: {kernel.node_at(tl, step <> rest) == Some{n} : Maybe<&2, kernel.Tree>} -> {kernel.ws(tl, step <> rest, kernel.Replace{n}) == tl : kernel.Tree}) -> {kernel.ws.hit(tl, kernel.N{hk, hl, hx, ha, hkids}, hit, rest, kernel.Replace{n}, kernel.ws(tl, step <> rest, kernel.Replace{n}), kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, rest, kernel.Replace{n})) == kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl} : kernel.Tree}:
  match hit:
    case True{}:
      match rest:
        case Nil{}:
          %some_inj(kernel.N{hk, hl, hx, ha, hkids}, n, p) : {kernel.K{_, tl} == kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl} : kernel.Tree}
          {==}
        case Con{+h_, +t_}:
          nwr.deep(tl, hk, hl, hx, ha, hkids, step <> rest, h_, t_, n,
                   kernel.node_at(kernel.N{hk, hl, hx, ha, hkids}, h_ <> t_), p, {==}, ih_kids, ih_tl)
    case False{}:
      match rest:
        case Nil{}:
          Equal.cong(kernel.Tree, kernel.Tree, u => kernel.K{kernel.N{hk, hl, hx, ha, hkids}, u},
                     kernel.ws(tl, step <> rest, kernel.Replace{n}), tl, ih_tl(p))
        case Con{+h_, +t_}:
          Equal.cong(kernel.Tree, kernel.Tree, u => kernel.K{kernel.N{hk, hl, hx, ha, hkids}, u},
                     kernel.ws(tl, step <> rest, kernel.Replace{n}), tl, ih_tl(p))


def nwr(t: kernel.Tree, +s: kernel.Path(), +n: kernel.Tree,
        p: {kernel.node_at(t, s) == Some{n} : Maybe<&2, kernel.Tree>}) -> {kernel.ws(t, s, kernel.Replace{n}) == t : kernel.Tree}:
  match t:
    case kernel.N{+kind, +label, +text, +attrs, +kids}:
      match s:
        case Nil{}:
          %some_inj(kernel.N{kind, label, text, attrs, kids}, n, p) : {kernel.ws.node(kernel.N{kind, label, text, attrs, kids}, kernel.Replace{_}) == kernel.N{kind, label, text, attrs, kids} : kernel.Tree}
          {==}
        case Con{+h_, +t_}:
          Equal.cong(kernel.Tree, kernel.Tree, u => kernel.N{kind, label, text, attrs, u},
                     kernel.ws(kids, s, kernel.Replace{n}), kids, nwr(kids, s, n, p))
    case kernel.K{+h, +tl}:
      match h:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          match s:
            case Nil{}:
              absurd({kernel.ws(t, s, kernel.Replace{n}) == t : kernel.Tree}, none_some_empty(n, p))
            case Con{+step, +rest}:
              nwr.hit(tl, step, hk, hl, hx, ha, hkids,
                      kernel.step_raw_eq(hk, hl, step), rest, n, p,
                      p2 => nwr(hkids, rest, n, p2),
                      p2 => nwr(tl, step <> rest, n, p2))
        case kernel.K{+kh, +kt}:
          match s:
            case Nil{}:
              absurd({kernel.ws(t, s, kernel.Replace{n}) == t : kernel.Tree}, none_some_empty(n, p))
            case Con{+step, +rest}:
              Equal.cong(kernel.Tree, kernel.Tree, u => kernel.K{h, u},
                         kernel.ws(tl, s, kernel.Replace{n}), tl, nwr(tl, s, n, p))
        case kernel.E{}:
          match s:
            case Nil{}:
              absurd({kernel.ws(t, s, kernel.Replace{n}) == t : kernel.Tree}, none_some_empty(n, p))
            case Con{+step, +rest}:
              Equal.cong(kernel.Tree, kernel.Tree, u => kernel.K{h, u},
                         kernel.ws(tl, s, kernel.Replace{n}), tl, nwr(tl, s, n, p))
    case kernel.E{}:
      absurd({kernel.ws(t, s, kernel.Replace{n}) == t : kernel.Tree}, none_some_empty(n, p))

def Laws.noop_rewrite(t, s, n, p):
  nwr(t, s, n, p)

# ---------------------------------------------------------------------------
# Confinement infrastructure — reflect lemmas, path equality congruence,
# prefix transport, and membership analysis.
# ---------------------------------------------------------------------------

# Nat.is_eq reflection: {Nat.is_eq(a,b)==True} -> {a==b}
def nat_is_eq_eq(+a: Nat, +b: Nat, h: {Nat.is_eq(a, b) == True{} : Bool}) -> {a == b : Nat}:
  match a:
    case 0n:
      match b:
        case 0n:
          {==}
        case 1n+p:
          absurd({a == b : Nat}, ft_empty(h))
    case 1n+ap:
      match b:
        case 0n:
          absurd({a == b : Nat}, ft_empty(h))
        case 1n+bp:
          Equal.cong(Nat, Nat, u => (1n + u : Nat), ap, bp, nat_is_eq_eq(ap, bp, h))

# step_eq reflection and pieces
def and_l(+a: Bool, +b: Bool, h: {(a && b) == True{} : Bool}) -> {a == True{} : Bool}:
  match a:
    case True{}:
      {==}
    case False{}:
      absurd({a == True{} : Bool}, ft_empty(h))

def and_r(+a: Bool, +b: Bool, h: {(a && b) == True{} : Bool}) -> {b == True{} : Bool}:
  match a:
    case True{}:
      h
    case False{}:
      absurd({b == True{} : Bool}, ft_empty(h))

# path equality: reflect + congruence lemmas
def step_eq_eq(+a: kernel.Step, +b: kernel.Step, +h: {kernel.step_eq(a, b) == True{} : Bool}) -> {a == b : kernel.Step}:
  match a:
    case kernel.Step{+ak, +al}:
      match b:
        case kernel.Step{+bk, +bl}:
          Equal.trans(kernel.Step, kernel.Step{ak, al}, kernel.Step{ak, bl}, kernel.Step{bk, bl},
                      Equal.cong(Nat, kernel.Step, u => kernel.Step{ak, u}, al, bl,
                                 nat_is_eq_eq(al, bl, and_r(Nat.is_eq(ak, bk), Nat.is_eq(al, bl), h))),
                      Equal.cong(Nat, kernel.Step, u => kernel.Step{u, bl}, ak, bk,
                                 nat_is_eq_eq(ak, bk, and_l(Nat.is_eq(ak, bk), Nat.is_eq(al, bl), h))))

def path_eq_eq(+a: kernel.Path(), +b: kernel.Path(), +h: {kernel.path_eq(a, b) == True{} : Bool}) -> {a == b : kernel.Path()}:
  match a:
    case Nil{}:
      match b:
        case Nil{}:
          {==}
        case Con{+bh, +bt}:
          absurd({a == b : kernel.Path()}, ft_empty(h))
    case Con{+ah, +at}:
      match b:
        case Nil{}:
          absurd({a == b : kernel.Path()}, ft_empty(h))
        case Con{+bh, +bt}:
          %Equal.sym(kernel.Step, ah, bh, step_eq_eq(ah, bh, and_l(kernel.step_eq(ah, bh), kernel.path_eq(at, bt), h))) : {(_ <> at) == (bh <> bt) : kernel.Path()}
          %Equal.sym(kernel.Path(), at, bt, path_eq_eq(at, bt, and_r(kernel.step_eq(ah, bh), kernel.path_eq(at, bt), h))) : {(bh <> _) == (bh <> bt) : kernel.Path()}
          {==}

def path_eq_refl(+p: kernel.Path()) -> {kernel.path_eq(p, p) == True{} : Bool}:
  match p:
    case Nil{}:
      {==}
    case Con{+h, +t}:
      and_true(kernel.step_eq(h, h), kernel.path_eq(t, t), step_eq_refl(h), path_eq_refl(t))

# prefix_refl / prefix_extend / prefix_trans / prefix_respect
def prefix_refl(+p: kernel.Path()) -> {kernel.is_prefix(p, p) == True{} : Bool}:
  match p:
    case Nil{}:
      {==}
    case Con{+h, +t}:
      and_true(kernel.step_eq(h, h), kernel.is_prefix(t, t), step_eq_refl(h), prefix_refl(t))

def prefix_extend(+a: kernel.Path(), +x: kernel.Path()) -> {kernel.is_prefix(a, kernel.steps_append(a, x)) == True{} : Bool}:
  match a:
    case Nil{}:
      {==}
    case Con{+h, +t}:
      and_true(kernel.step_eq(h, h), kernel.is_prefix(t, kernel.steps_append(t, x)), step_eq_refl(h), prefix_extend(t, x))

def prefix_trans(+a: kernel.Path(), +b: kernel.Path(), +c: kernel.Path(),
                 +h1: {kernel.is_prefix(a, b) == True{} : Bool},
                 +h2: {kernel.is_prefix(b, c) == True{} : Bool}) -> {kernel.is_prefix(a, c) == True{} : Bool}:
  match a:
    case Nil{}:
      {==}
    case Con{+ah, +at}:
      match b:
        case Nil{}:
          absurd({kernel.is_prefix(a, c) == True{} : Bool}, ft_empty(h1))
        case Con{+bh, +bt}:
          match c:
            case Nil{}:
              absurd({kernel.is_prefix(a, c) == True{} : Bool}, ft_empty(h2))
            case Con{+ch, +ct}:
              and_true(kernel.step_eq(ah, ch), kernel.is_prefix(at, ct),
                       (%Equal.sym(kernel.Step, ah, bh, step_eq_eq(ah, bh, and_l(kernel.step_eq(ah, bh), kernel.is_prefix(at, bt), h1))) : {kernel.step_eq(_, ch) == True{} : Bool}
                        and_l(kernel.step_eq(bh, ch), kernel.is_prefix(bt, ct), h2)),
                       prefix_trans(at, bt, ct,
                                    and_r(kernel.step_eq(ah, bh), kernel.is_prefix(at, bt), h1),
                                    and_r(kernel.step_eq(bh, ch), kernel.is_prefix(bt, ct), h2)))

# prefix_respect: is_prefix(a,q) survives path-equal renaming of a.
def prefix_respect(+a: kernel.Path(), +a2: kernel.Path(), +q: kernel.Path(),
                   +h: {kernel.is_prefix(a, q) == True{} : Bool},
                   +e: {kernel.path_eq(a2, a) == True{} : Bool}) -> {kernel.is_prefix(a2, q) == True{} : Bool}:
  match a:
    case Nil{}:
      match a2:
        case Nil{}:
          {==}
        case Con{+x, +xs}:
          absurd({kernel.is_prefix(a2, q) == True{} : Bool}, ft_empty(e))
    case Con{+ah, +at}:
      match a2:
        case Nil{}:
          absurd({kernel.is_prefix(a2, q) == True{} : Bool}, ft_empty(e))
        case Con{+x, +xs}:
          match q:
            case Nil{}:
              absurd({kernel.is_prefix(a2, q) == True{} : Bool}, ft_empty(h))
            case Con{+qh, +qt}:
              and_true(kernel.step_eq(x, qh), kernel.is_prefix(xs, qt),
                       (%Equal.sym(kernel.Step, x, ah, step_eq_eq(x, ah, and_l(kernel.step_eq(x, ah), kernel.path_eq(xs, at), e))) : {kernel.step_eq(_, qh) == True{} : Bool}
                        and_l(kernel.step_eq(ah, qh), kernel.is_prefix(at, qt), h)),
                       prefix_respect(at, xs, qt,
                                      and_r(kernel.step_eq(ah, qh), kernel.is_prefix(at, qt), h),
                                      and_r(kernel.step_eq(x, ah), kernel.path_eq(xs, at), e)))

# path_eq cons/app congruence for prefix transport
def path_eq_cons(+x: kernel.Step, +x2: kernel.Step, +xs: kernel.Path(), +xs2: kernel.Path(),
                 h1: {kernel.step_eq(x, x2) == True{} : Bool},
                 h2: {kernel.path_eq(xs, xs2) == True{} : Bool}) -> {kernel.path_eq(x <> xs, x2 <> xs2) == True{} : Bool}:
  and_true(kernel.step_eq(x, x2), kernel.path_eq(xs, xs2), h1, h2)

def path_eq_app(+a: kernel.Path(), +a2: kernel.Path(), +c: kernel.Path(), +c2: kernel.Path(),
                +h1: {kernel.path_eq(a, a2) == True{} : Bool},
                +h2: {kernel.path_eq(c, c2) == True{} : Bool}) -> {kernel.path_eq(kernel.steps_append(a, c), kernel.steps_append(a2, c2)) == True{} : Bool}:
  match a:
    case Nil{}:
      match a2:
        case Nil{}:
          h2
        case Con{+x, +xs}:
          absurd({kernel.path_eq(kernel.steps_append(a, c), kernel.steps_append(a2, c2)) == True{} : Bool}, ft_empty(h1))
    case Con{+ah, +at}:
      match a2:
        case Nil{}:
          absurd({kernel.path_eq(kernel.steps_append(a, c), kernel.steps_append(a2, c2)) == True{} : Bool}, ft_empty(h1))
        case Con{+bh, +bt}:
          and_true(kernel.step_eq(ah, bh), kernel.path_eq(kernel.steps_append(at, c), kernel.steps_append(bt, c2)),
                   and_l(kernel.step_eq(ah, bh), kernel.path_eq(at, bt), h1),
                   path_eq_app(at, bt, c, c2, and_r(kernel.step_eq(ah, bh), kernel.path_eq(at, bt), h1), h2))

# membership analysis
def or_self_l(+a: Bool, +b: Bool, h: {a == True{} : Bool}) -> {(a || b) == True{} : Bool}:
  match a:
    case True{}:
      {==}
    case False{}:
      absurd({(a || b) == True{} : Bool}, ft_empty(h))

def or_self_r(+a: Bool, +b: Bool, h: {b == True{} : Bool}) -> {(a || b) == True{} : Bool}:
  match a:
    case True{}:
      {==}
    case False{}:
      match b:
        case True{}:
          {==}
        case False{}:
          absurd({(a || b) == True{} : Bool}, ft_empty(h))


# ---------------------------------------------------------------------------
# Confinement machinery (cont.)
# ---------------------------------------------------------------------------

def or_elim(-P: Type, +a: Bool, +b: Bool, +h: {(a || b) == True{} : Bool},
            l: {a == True{} : Bool} -> P, r: {b == True{} : Bool} -> P) -> P:
  match a:
    case True{}:
      l(h)
    case False{}:
      match b:
        case True{}:
          r(h)
        case False{}:
          absurd(P, ft_empty(h))

def mem_append(+q: kernel.Path(), +xs: +List<kernel.Path()>, +ys: +List<kernel.Path()>,
               +h: {kernel.mem_path(q, kernel.paths_append(xs, ys)) == True{} : Bool}) -> {(kernel.mem_path(q, xs) || kernel.mem_path(q, ys)) == True{} : Bool}:
  match xs:
    case Nil{}:
      or_self_r(kernel.mem_path(q, xs), kernel.mem_path(q, ys), h)
    case Con{+x, +xt}:
      or_elim({(kernel.mem_path(q, x <> xt) || kernel.mem_path(q, ys)) == True{} : Bool},
              kernel.path_eq(q, x), kernel.mem_path(q, kernel.paths_append(xt, ys)), h,
              pl => or_self_l(kernel.path_eq(q, x) || kernel.mem_path(q, xt), kernel.mem_path(q, ys),
                              or_self_l(kernel.path_eq(q, x), kernel.mem_path(q, xt), pl)),
              pr => or_elim({(kernel.mem_path(q, x <> xt) || kernel.mem_path(q, ys)) == True{} : Bool},
                            kernel.mem_path(q, xt), kernel.mem_path(q, ys), mem_append(q, xt, ys, pr),
                            p1 => or_self_l(kernel.path_eq(q, x) || kernel.mem_path(q, xt), kernel.mem_path(q, ys),
                                            or_self_r(kernel.path_eq(q, x), kernel.mem_path(q, xt), p1)),
                            p2 => or_self_r(kernel.path_eq(q, x) || kernel.mem_path(q, xt), kernel.mem_path(q, ys), p2)))

def mem_single(+q: kernel.Path(), +x: kernel.Path(),
               +h: {kernel.mem_path(q, x <> Nil{}) == True{} : Bool}) -> {kernel.path_eq(q, x) == True{} : Bool}:
  or_elim({kernel.path_eq(q, x) == True{} : Bool}, kernel.path_eq(q, x), False{}, h,
          pl => pl,
          pr => absurd({kernel.path_eq(q, x) == True{} : Bool}, ft_empty(pr)))

# nat <= lemmas for the dup-key count bound
def nat_le_0(+c: Nat) -> {Nat.is_le(0n, c) == True{} : Bool}:
  match c:
    case 0n:
      {==}
    case 1n+p:
      {==}

def nat_le_refl(+c: Nat) -> {Nat.is_le(c, c) == True{} : Bool}:
  match c:
    case 0n:
      {==}
    case 1n+p:
      nat_le_refl(p)

def nat_le_succ_self(+c: Nat) -> {Nat.is_le(c, (1n + c : Nat)) == True{} : Bool}:
  match c:
    case 0n:
      {==}
    case 1n+p:
      nat_le_succ_self(p)

def nat_le_trans(+a: Nat, +b: Nat, +c: Nat,
                 h1: {Nat.is_le(a, b) == True{} : Bool},
                 +h2: {Nat.is_le(b, c) == True{} : Bool}) -> {Nat.is_le(a, c) == True{} : Bool}:
  match a:
    case 0n:
      nat_le_0(c)
    case 1n+ap:
      match b:
        case 0n:
          absurd({Nat.is_le(a, c) == True{} : Bool}, ft_empty(h1))
        case 1n+bp:
          match c:
            case 0n:
              absurd({Nat.is_le(a, c) == True{} : Bool}, ft_empty(h2))
            case 1n+cp:
              nat_le_trans(ap, bp, cp, h1, h2)

# diff_extends: every observed path extends the base under which it was
# emitted.  Induction on the before-tree; computed scrutinees injected.
def dext.base(+base: kernel.Path(), +q: kernel.Path(), +x: Bool,
              +h: {kernel.mem_path(q, base <> Nil{}) == True{} : Bool}) -> {kernel.is_prefix(base, q) == True{} : Bool}:
  or_elim({kernel.is_prefix(base, q) == True{} : Bool}, kernel.path_eq(q, base), False{}, h,
          pl => (%Equal.sym(kernel.Path(), q, base, path_eq_eq(q, base, pl)) : {kernel.is_prefix(base, _) == True{} : Bool}
                 prefix_refl(base)),
          pr => absurd({kernel.is_prefix(base, q) == True{} : Bool}, ft_empty(pr)))

def dext.dup(+hd: Bool, +ne: Bool, +gok: Bool, +base: kernel.Path(), +q: kernel.Path(),
             +inil: +List<kernel.Path()>, +idup: +List<kernel.Path()>,
             +h: {kernel.mem_path(q, kernel.diff_from.dup(hd, ne, gok, base, inil, idup)) == True{} : Bool},
             il: {kernel.mem_path(q, inil) == True{} : Bool} -> {kernel.is_prefix(base, q) == True{} : Bool},
             dl: {kernel.mem_path(q, idup) == True{} : Bool} -> {kernel.is_prefix(base, q) == True{} : Bool}) -> {kernel.is_prefix(base, q) == True{} : Bool}:
  match hd:
    case True{}:
      match ne:
        case True{}:
          absurd({kernel.is_prefix(base, q) == True{} : Bool}, ft_empty(h))
        case False{}:
          match gok:
            case True{}:
              dl(h)
            case False{}:
              dext.base(base, q, kernel.path_eq(q, base), h)
    case False{}:
      il(h)

def dext.shape(+sh: Bool, +ke: Bool, +base: kernel.Path(), +q: kernel.Path(),
               +r: +List<kernel.Path()>,
               +h: {kernel.mem_path(q, kernel.diff_from.shape(sh, ke, base, r)) == True{} : Bool},
               rl: {kernel.mem_path(q, r) == True{} : Bool} -> {kernel.is_prefix(base, q) == True{} : Bool}) -> {kernel.is_prefix(base, q) == True{} : Bool}:
  match sh:
    case True{}:
      match ke:
        case True{}:
          rl(h)
        case False{}:
          dext.base(base, q, kernel.path_eq(q, base), h)
    case False{}:
      dext.base(base, q, kernel.path_eq(q, base), h)

def dext.nd(+nd: Nat, +b: kernel.Path(), +q: kernel.Path(),
            +pr: +List<kernel.Path()>, +rr: +List<kernel.Path()>,
            +h: {kernel.mem_path(q, kernel.diff_from.pair(nd, pr, rr)) == True{} : Bool},
            pl: {kernel.mem_path(q, pr) == True{} : Bool} -> {kernel.is_prefix(b, q) == True{} : Bool},
            rl: {kernel.mem_path(q, rr) == True{} : Bool} -> {kernel.is_prefix(b, q) == True{} : Bool}) -> {kernel.is_prefix(b, q) == True{} : Bool}:
  match nd:
    case 0n:
      or_elim({kernel.is_prefix(b, q) == True{} : Bool}, kernel.mem_path(q, pr), kernel.mem_path(q, rr),
              mem_append(q, pr, rr, h), pl, rl)
    case 1n+m:
      match m:
        case 0n:
          or_elim({kernel.is_prefix(b, q) == True{} : Bool}, kernel.mem_path(q, pr), kernel.mem_path(q, rr),
                  mem_append(q, pr, rr, h), pl, rl)
        case 1n+m2:
          rl(h)

def dext(+b2: kernel.Tree, +a2: kernel.Tree, +base: kernel.Path(), +d: +List<kernel.Step>, +q: kernel.Path(),
         +h: {kernel.mem_path(q, kernel.diff_from(b2, a2, base, d)) == True{} : Bool}) -> {kernel.is_prefix(base, q) == True{} : Bool}:
  match b2:
    case kernel.N{+bk, +bl, +bx, +ba, +bkids}:
      match a2:
        case kernel.N{+ak, +al, +ax, +aa, +akids}:
          dext.shape(kernel.shape_eq(b2, a2), kernel.keys_eq(kernel.kids_keys(bkids), kernel.kids_keys(akids)), base, q,
                     kernel.diff_from.dup(kernel.keys_has_dup(kernel.kids_keys(bkids)),
                                          kernel.node_eq(b2, a2),
                                          kernel.dup_pairs_ok(bkids, akids, kernel.kids_keys(bkids)),
                                          base,
                                          kernel.diff_from(bkids, akids, base, Nil{}),
                                          kernel.diff_from(bkids, akids, base, kernel.kids_keys(bkids))),
                     h,
                     r2 => dext.dup(kernel.keys_has_dup(kernel.kids_keys(bkids)),
                                    kernel.node_eq(b2, a2),
                                    kernel.dup_pairs_ok(bkids, akids, kernel.kids_keys(bkids)),
                                    base, q,
                                    kernel.diff_from(bkids, akids, base, Nil{}),
                                    kernel.diff_from(bkids, akids, base, kernel.kids_keys(bkids)),
                                    r2,
                                    pm => dext(bkids, akids, base, Nil{}, q, pm),
                                    pm => dext(bkids, akids, base, kernel.kids_keys(bkids), q, pm)))
        case kernel.K{+kh, +kt}:
          dext.base(base, q, kernel.path_eq(q, base), h)
        case kernel.E{}:
          dext.base(base, q, kernel.path_eq(q, base), h)
    case kernel.K{+bh, +bt}:
      match a2:
        case kernel.K{+ah, +at}:
          dext.nd(kernel.count_step(kernel.key_of(bh), d), base, q,
                  kernel.diff_from(bh, ah, kernel.steps_append(base, kernel.key_of(bh) <> Nil{}), d),
                  kernel.diff_from(bt, at, base, d), h,
                  pm => prefix_trans(base, kernel.steps_append(base, kernel.key_of(bh) <> Nil{}), q,
                                     prefix_extend(base, kernel.key_of(bh) <> Nil{}),
                                     dext(bh, ah, kernel.steps_append(base, kernel.key_of(bh) <> Nil{}), d, q, pm)),
                  pm => dext(bt, at, base, d, q, pm))
        case kernel.N{+ak, +al, +ax, +aa, +akids}:
          dext.base(base, q, kernel.path_eq(q, base), h)
        case kernel.E{}:
          dext.base(base, q, kernel.path_eq(q, base), h)
    case kernel.E{}:
      match a2:
        case kernel.E{}:
          absurd({kernel.is_prefix(base, q) == True{} : Bool}, ft_empty(h))
        case kernel.N{+ak, +al, +ax, +aa, +akids}:
          dext.base(base, q, kernel.path_eq(q, base), h)
        case kernel.K{+kh, +kt}:
          dext.base(base, q, kernel.path_eq(q, base), h)

# ---------------------------------------------------------------------------
# ws_keys: a spine write that still has >=2 steps to go preserves the child
# key sequence — the only place keys can change is the terminal ws.last.
# ---------------------------------------------------------------------------

def wskN(+tl: kernel.Tree, +hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
         +hit: Bool, +r: Maybe<&2, kernel.Tree>, +deepw: kernel.Tree, +tailw: kernel.Tree,
         +r0: kernel.Step, +rt: kernel.Path(), +e: kernel.Edit,
         pk: {kernel.step_eq(kernel.key_of(kernel.N{hk, hl, hx, ha, hkids}), kernel.key_of(deepw)) == True{} : Bool},
         ih_tl: {kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tailw)) == True{} : Bool}) -> {kernel.keys_eq(kernel.kids_keys(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}), kernel.kids_keys(kernel.ws.hit.deep(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, deepw, tailw, r))) == True{} : Bool}:
  match hit:
    case True{}:
      match r:
        case Some{+n2}:
          and_true(kernel.step_eq(kernel.key_of(kernel.N{hk, hl, hx, ha, hkids}), kernel.key_of(deepw)),
                   kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tl)),
                   pk, keys_eq_refl(kernel.kids_keys(tl)))
        case None{}:
          and_true(kernel.step_eq(kernel.key_of(kernel.N{hk, hl, hx, ha, hkids}), kernel.key_of(kernel.N{hk, hl, hx, ha, hkids})),
                   kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tailw)),
                   step_eq_refl(kernel.Step{hk, hl}), ih_tl)
    case False{}:
      and_true(kernel.step_eq(kernel.key_of(kernel.N{hk, hl, hx, ha, hkids}), kernel.key_of(kernel.N{hk, hl, hx, ha, hkids})),
               kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tailw)),
               step_eq_refl(kernel.Step{hk, hl}), ih_tl)

def wsk.other(+tl: kernel.Tree, +h: kernel.Tree, +tailw: kernel.Tree,
              ih_tl: {kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tailw)) == True{} : Bool}) -> {kernel.keys_eq(kernel.kids_keys(kernel.K{h, tl}), kernel.kids_keys(kernel.K{h, tailw})) == True{} : Bool}:
  and_true(kernel.step_eq(kernel.key_of(h), kernel.key_of(h)),
           kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tailw)),
           step_eq_refl(kernel.key_of(h)), ih_tl)

def ws_keys(+ks: kernel.Tree, +step: kernel.Step, +r0: kernel.Step, +rt: kernel.Path(), +e: kernel.Edit) -> {kernel.keys_eq(kernel.kids_keys(ks), kernel.kids_keys(kernel.ws(ks, step <> (r0 <> rt), e))) == True{} : Bool}:
  match ks:
    case kernel.K{+h, +tl}:
      match h:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          wskN(tl, hk, hl, hx, ha, hkids,
               kernel.step_raw_eq(hk, hl, step),
               kernel.node_at(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt),
               kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, e),
               kernel.ws(tl, step <> (r0 <> rt), e),
               r0, rt, e,
               step_eq_refl(kernel.Step{hk, hl}),
               ws_keys(tl, step, r0, rt, e))
        case kernel.K{+kh, +kt}:
          wsk.other(tl, h, kernel.ws(tl, step <> (r0 <> rt), e), ws_keys(tl, step, r0, rt, e))
        case kernel.E{}:
          wsk.other(tl, h, kernel.ws(tl, step <> (r0 <> rt), e), ws_keys(tl, step, r0, rt, e))
    case kernel.E{}:
      {==}
    case kernel.N{+k, +l, +x, +a, +kids}:
      {==}

# ---------------------------------------------------------------------------
# count_step_le: among well-formed children, the key-count of a step-matching
# key is bounded by the raw-match count.
# ---------------------------------------------------------------------------

def hit_step_eq(+hk: Nat, +hl: Nat, +step: kernel.Step,
                +h: {kernel.step_raw_eq(hk, hl, step) == True{} : Bool}) -> {kernel.step_eq(kernel.Step{hk, hl}, step) == True{} : Bool}:
  match step:
    case kernel.Step{+sk, +sl}:
      h

def csl.se(+ks: kernel.Tree, +h: kernel.Tree, +tl: kernel.Tree, +hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
           +kk: Nat, +kl: Nat, +sk: Nat, +sl: Nat, +se: Bool,
           +pk: {kernel.step_eq(kernel.Step{kk, kl}, kernel.Step{sk, sl}) == True{} : Bool},
           +wftl: {kernel.wf(tl) == True{} : Bool},
           +re: Bool,
           +pse: {se == kernel.step_eq(kernel.Step{kk, kl}, kernel.Step{hk, hl}) : Bool},
           +pre: {re == kernel.step_raw_eq(hk, hl, kernel.Step{sk, sl}) : Bool},
           +ih: {Nat.is_le(kernel.count_step(kernel.Step{kk, kl}, kernel.kids_keys(tl)), kernel.count_raw(tl, kernel.Step{sk, sl})) == True{} : Bool}) -> {Nat.is_le(kernel.count_step.hit(se, kernel.count_step(kernel.Step{kk, kl}, kernel.kids_keys(tl))), kernel.count_raw.hit(re, kernel.count_raw(tl, kernel.Step{sk, sl}))) == True{} : Bool}:
  match se:
    case True{}:
      match re:
        case True{}:
          ih
        case False{}:
          absurd({Nat.is_le(kernel.count_step.hit(se, kernel.count_step(kernel.Step{kk, kl}, kernel.kids_keys(tl))), kernel.count_raw.hit(re, kernel.count_raw(tl, kernel.Step{sk, sl}))) == True{} : Bool},
                ft_empty(Equal.trans(Bool, False{}, kernel.step_raw_eq(hk, hl, kernel.Step{sk, sl}), True{},
                                     pre,
                                     %step_eq_eq(kernel.Step{kk, kl}, kernel.Step{hk, hl}, Equal.sym(Bool, True{}, kernel.step_eq(kernel.Step{kk, kl}, kernel.Step{hk, hl}), pse)) : {kernel.step_eq(_, kernel.Step{sk, sl}) == True{} : Bool}
                                     pk)))
    case False{}:
      match re:
        case True{}:
          nat_le_trans(kernel.count_step(kernel.Step{kk, kl}, kernel.kids_keys(tl)), kernel.count_raw(tl, kernel.Step{sk, sl}), (1n + kernel.count_raw(tl, kernel.Step{sk, sl}) : Nat),
                       ih, nat_le_succ_self(kernel.count_raw(tl, kernel.Step{sk, sl})))
        case False{}:
          ih

def count_step_le(+ks: kernel.Tree, +k: kernel.Step, +step: kernel.Step,
                  +pwf: {kernel.wf(ks) == True{} : Bool},
                  +pk: {kernel.step_eq(k, step) == True{} : Bool}) -> {Nat.is_le(kernel.count_step(k, kernel.kids_keys(ks)), kernel.count_raw(ks, step)) == True{} : Bool}:
  match ks:
    case kernel.E{}:
      nat_le_0(kernel.count_raw(ks, step))
    case kernel.K{+h, +tl}:
      match h:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          match k:
            case kernel.Step{+kk, +kl}:
              match step:
                case kernel.Step{+sk, +sl}:
                  csl.se(ks, h, tl, hk, hl, hx, ha, hkids, kk, kl, sk, sl,
                         kernel.step_eq(kernel.Step{kk, kl}, kernel.Step{hk, hl}), pk,
                         and_r(kernel.is_N(h) && kernel.wf(h) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                         kernel.step_raw_eq(hk, hl, kernel.Step{sk, sl}),
                         {==}, {==},
                         count_step_le(tl, kernel.Step{kk, kl}, kernel.Step{sk, sl},
                                       and_r(kernel.is_N(h) && kernel.wf(h) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                       pk))
        case kernel.K{+kh, +kt}:
          absurd({Nat.is_le(kernel.count_step(k, kernel.kids_keys(ks)), kernel.count_raw(ks, step)) == True{} : Bool}, ft_empty(pwf))
        case kernel.E{}:
          absurd({Nat.is_le(kernel.count_step(k, kernel.kids_keys(ks)), kernel.count_raw(ks, step)) == True{} : Bool}, ft_empty(pwf))
    case kernel.N{+kn, +ln, +xn, +an, +kidsn}:
      nat_le_0(kernel.count_raw(ks, step))

# ---------------------------------------------------------------------------
# ws_dup_ok: under a unique raw match, the duplicate-key group check passes —
# every count>=2 child pair is byte-identical after the deep-descent write.
# ---------------------------------------------------------------------------

def dup_ok_one(+n: Nat, +eq: Bool, pe: {eq == True{} : Bool}) -> {kernel.dup_pairs_ok.one(n, eq) == True{} : Bool}:
  match n:
    case 0n:
      {==}
    case 1n+m:
      match m:
        case 0n:
          {==}
        case 1n+m2:
          pe

def dup_ok_refl(+x: kernel.Tree, +keys: +List<kernel.Step>) -> {kernel.dup_pairs_ok(x, x, keys) == True{} : Bool}:
  match x:
    case kernel.K{+h, +tl}:
      and_true(kernel.dup_pairs_ok.one(kernel.count_step(kernel.key_of(h), keys), kernel.node_eq(h, h)),
               kernel.dup_pairs_ok(tl, tl, keys),
               dup_ok_one(kernel.count_step(kernel.key_of(h), keys), kernel.node_eq(h, h), node_eq_refl(h)),
               dup_ok_refl(tl, keys))
    case kernel.N{+k, +l, +x2, +a, +kids}:
      {==}
    case kernel.E{}:
      {==}

def wdo.one(+cs: Nat, +eq: Bool,
            +ple: {Nat.is_le(cs, 1n) == True{} : Bool}) -> {kernel.dup_pairs_ok.one(cs, eq) == True{} : Bool}:
  match cs:
    case 0n:
      {==}
    case 1n+m:
      match m:
        case 0n:
          {==}
        case 1n+m2:
          absurd({kernel.dup_pairs_ok.one(cs, eq) == True{} : Bool}, ft_empty(ple))
# ---------------------------------------------------------------------------
# sapp lemmas + bool/step/path sym helpers for the confinement induction.
# ---------------------------------------------------------------------------

def sapp_nil(+b: kernel.Path()) -> {kernel.steps_append(b, Nil{}) == b : kernel.Path()}:
  match b:
    case Nil{}:
      {==}
    case Con{+h, +t}:
      Equal.cong(kernel.Path(), kernel.Path(), u => h <> u, kernel.steps_append(t, Nil{}), t, sapp_nil(t))

def sapp_snoc(+a: kernel.Path(), +k: kernel.Step, +c: kernel.Path()) -> {kernel.path_eq(kernel.steps_append(kernel.steps_append(a, k <> Nil{}), c), kernel.steps_append(a, k <> c)) == True{} : Bool}:
  match a:
    case Nil{}:
      path_eq_refl(k <> c)
    case Con{+h, +t}:
      and_true(kernel.step_eq(h, h),
               kernel.path_eq(kernel.steps_append(kernel.steps_append(t, k <> Nil{}), c), kernel.steps_append(t, k <> c)),
               step_eq_refl(h), sapp_snoc(t, k, c))

def step_eq_sym(+a: kernel.Step, +b: kernel.Step, +h: {kernel.step_eq(a, b) == True{} : Bool}) -> {kernel.step_eq(b, a) == True{} : Bool}:
  %step_eq_eq(a, b, h) : {kernel.step_eq(_, a) == True{} : Bool}
  step_eq_refl(a)

def path_eq_sym(+a: kernel.Path(), +b: kernel.Path(), +h: {kernel.path_eq(a, b) == True{} : Bool}) -> {kernel.path_eq(b, a) == True{} : Bool}:
  %path_eq_eq(a, b, h) : {kernel.path_eq(_, a) == True{} : Bool}
  path_eq_refl(a)

def not_true_false(+hd: Bool, +h: {Bool.not(hd) == True{} : Bool}) -> {hd == False{} : Bool}:
  match hd:
    case True{}:
      absurd({hd == False{} : Bool}, ft_empty(h))
    case False{}:
      {==}

def mem_nil_absurd(-P: Type, +q: kernel.Path(), +xs: +List<kernel.Path()>,
                   +pxs: {xs == Nil{} : +List<kernel.Path()>},
                   +h: {kernel.mem_path(q, xs) == True{} : Bool}) -> P:
  absurd(P, ft_empty(%pxs : {kernel.mem_path(q, _) == True{} : Bool}
                     h))

# ---------------------------------------------------------------------------
# confinement induction helpers: ==/path_eq transports, or-False splits,
# step-eq symmetries, ws_nohit (no raw match -> identity write), ws_keys_ins
# (terminal insert preserves key order), cf_tr (IH boundary transport).
# ---------------------------------------------------------------------------

def peq_of_eq(+a: kernel.Path(), +b: kernel.Path(), e: {a == b : kernel.Path()}) -> {kernel.path_eq(a, b) == True{} : Bool}:
  %e : {kernel.path_eq(a, _) == True{} : Bool}
  path_eq_refl(a)

def seq_of_eq(+a: kernel.Step, +b: kernel.Step, e: {a == b : kernel.Step}) -> {kernel.step_eq(a, b) == True{} : Bool}:
  %e : {kernel.step_eq(a, _) == True{} : Bool}
  step_eq_refl(a)

def path_eq_trans(+a: kernel.Path(), +b: kernel.Path(), +c: kernel.Path(),
                  +e1: {kernel.path_eq(a, b) == True{} : Bool},
                  +e2: {kernel.path_eq(b, c) == True{} : Bool}) -> {kernel.path_eq(a, c) == True{} : Bool}:
  peq_of_eq(a, c, Equal.trans(kernel.Path(), a, b, c, path_eq_eq(a, b, e1), path_eq_eq(b, c, e2)))

def or_false(+a: Bool, +b: Bool, ha: {a == False{} : Bool}, hb: {b == False{} : Bool}) -> {(a || b) == False{} : Bool}:
  match a:
    case True{}:
      absurd({(a || b) == False{} : Bool}, ft_empty(Equal.sym(Bool, True{}, False{}, ha)))
    case False{}:
      hb

def or_false_l(+a: Bool, +b: Bool, h: {(a || b) == False{} : Bool}) -> {a == False{} : Bool}:
  match a:
    case True{}:
      absurd({a == False{} : Bool}, ft_empty(Equal.sym(Bool, True{}, False{}, h)))
    case False{}:
      {==}

def or_false_r(+a: Bool, +b: Bool, h: {(a || b) == False{} : Bool}) -> {b == False{} : Bool}:
  match a:
    case True{}:
      absurd({b == False{} : Bool}, ft_empty(Equal.sym(Bool, True{}, False{}, h)))
    case False{}:
      match b:
        case True{}:
          absurd({b == False{} : Bool}, ft_empty(Equal.sym(Bool, True{}, False{}, h)))
        case False{}:
          {==}

# step_eq(b,a) cannot be True when step_eq(a,b) is False (symmetry on False).
def step_eq_fsym(+a: kernel.Step, +b: kernel.Step, +x: Bool,
                 +px: {kernel.step_eq(b, a) == x : Bool},
                 +h: {kernel.step_eq(a, b) == False{} : Bool}) -> {x == False{} : Bool}:
  match x:
    case True{}:
      absurd({x == False{} : Bool},
            ft_empty(Equal.trans(Bool, False{}, kernel.step_eq(a, b), True{},
                                 Equal.sym(Bool, kernel.step_eq(a, b), False{}, h),
                                 step_eq_sym(b, a, px))))
    case False{}:
      {==}

# step_eq(Step{hk,hl}, step)==False is literally step_raw_eq(hk,hl,step)==False.
def raw_of_eq_f(+hk: Nat, +hl: Nat, +step: kernel.Step,
                +h: {kernel.step_eq(kernel.Step{hk, hl}, step) == False{} : Bool}) -> {kernel.step_raw_eq(hk, hl, step) == False{} : Bool}:
  match step:
    case kernel.Step{+sk, +sl}:
      h

# seq_f2: step_eq(x2,x3) cannot hold when step_eq(x,x2) holds and step_eq(x,x3) fails.
def seq_f2(+x: kernel.Step, +x2: kernel.Step, +x3: kernel.Step, +e: Bool,
           +pe2: {kernel.step_eq(x2, x3) == e : Bool},
           +pe: {kernel.step_eq(x, x2) == True{} : Bool},
           +hf: {kernel.step_eq(x, x3) == False{} : Bool}) -> {e == False{} : Bool}:
  match e:
    case True{}:
      absurd({e == False{} : Bool},
            ft_empty(Equal.trans(Bool, False{}, kernel.step_eq(x, x3), True{},
                                 Equal.sym(Bool, kernel.step_eq(x, x3), False{}, hf),
                                 seq_of_eq(x, x3, Equal.trans(kernel.Step, x, x2, x3,
                                                              step_eq_eq(x, x2, pe),
                                                              step_eq_eq(x2, x3, pe2))))))
    case False{}:
      {==}

# mem_step_eq: membership is preserved under step-equal renaming.
def mem_step_eq(+x: kernel.Step, +x2: kernel.Step, +xs: +List<kernel.Step>,
                +pe: {kernel.step_eq(x, x2) == True{} : Bool},
                +h: {kernel.mem_step(x, xs) == False{} : Bool}) -> {kernel.mem_step(x2, xs) == False{} : Bool}:
  match xs:
    case Nil{}:
      {==}
    case Con{+hx, +tx}:
      or_false(kernel.step_eq(x2, hx), kernel.mem_step(x2, tx),
               seq_f2(x, x2, hx, kernel.step_eq(x2, hx), {==}, pe,
                      or_false_l(kernel.step_eq(x, hx), kernel.mem_step(x, tx), h)),
               mem_step_eq(x, x2, tx, pe,
                           or_false_r(kernel.step_eq(x, hx), kernel.mem_step(x, tx), h)))

# wsn.scan: one sibling element of ws_nohit — a non-matching N child is kept.
def wsn.scan(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
             +tl2: kernel.Tree, +st: kernel.Step, +rt: kernel.Path(), +e: kernel.Edit,
             +hit: Bool, +phit: {kernel.step_raw_eq(hk, hl, st) == hit : Bool},
             +pf: {kernel.step_raw_eq(hk, hl, st) == False{} : Bool},
             +tailw: kernel.Tree, +pwtl: {tailw == tl2 : kernel.Tree},
             +deepw: kernel.Tree)
          -> {kernel.ws.hit(tl2, kernel.N{hk, hl, hx, ha, hkids}, hit, rt, e, tailw, deepw) == kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl2} : kernel.Tree}:
  match rt:
    case Nil{}:
      match hit:
        case True{}:
          absurd({kernel.ws.hit(tl2, kernel.N{hk, hl, hx, ha, hkids}, hit, rt, e, tailw, deepw) == kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl2} : kernel.Tree},
                ft_empty(Equal.trans(Bool, False{}, kernel.step_raw_eq(hk, hl, st), True{},
                                     Equal.sym(Bool, kernel.step_raw_eq(hk, hl, st), False{}, pf),
                                     phit)))
        case False{}:
          Equal.cong(kernel.Tree, kernel.Tree, u => kernel.K{kernel.N{hk, hl, hx, ha, hkids}, u}, tailw, tl2, pwtl)
    case Con{+h_, +t_}:
      match hit:
        case True{}:
          absurd({kernel.ws.hit(tl2, kernel.N{hk, hl, hx, ha, hkids}, hit, rt, e, tailw, deepw) == kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl2} : kernel.Tree},
                ft_empty(Equal.trans(Bool, False{}, kernel.step_raw_eq(hk, hl, st), True{},
                                     Equal.sym(Bool, kernel.step_raw_eq(hk, hl, st), False{}, pf),
                                     phit)))
        case False{}:
          Equal.cong(kernel.Tree, kernel.Tree, u => kernel.K{kernel.N{hk, hl, hx, ha, hkids}, u}, tailw, tl2, pwtl)

# ws_nohit: when `st` raw-matches no sibling key, the spine scan writes
# nothing — ws(tl, st<>rt, e) is the identity.
def ws_nohit(+tl: kernel.Tree, +st: kernel.Step, +rt: kernel.Path(), +e: kernel.Edit,
             +pke: {kernel.is_KE(tl) == True{} : Bool},
             +pwf: {kernel.wf(tl) == True{} : Bool},
             +pnm: {kernel.mem_step(st, kernel.kids_keys(tl)) == False{} : Bool})
          -> {kernel.ws(tl, st <> rt, e) == tl : kernel.Tree}:
  match tl:
    case kernel.E{}:
      {==}
    case kernel.K{+h, +tl2}:
      match h:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          wsn.scan(hk, hl, hx, ha, hkids, tl2, st, rt, e,
                   kernel.step_raw_eq(hk, hl, st), {==},
                   raw_of_eq_f(hk, hl, st,
                               step_eq_fsym(st, kernel.Step{hk, hl}, kernel.step_eq(kernel.Step{hk, hl}, st), {==},
                                            or_false_l(kernel.step_eq(st, kernel.Step{hk, hl}), kernel.mem_step(st, kernel.kids_keys(tl2)), pnm))),
                   kernel.ws(tl2, st <> rt, e),
                   ws_nohit(tl2, st, rt, e,
                            and_r(kernel.is_N(h) && kernel.wf(h), kernel.is_KE(tl2),
                                  and_l(kernel.is_N(h) && kernel.wf(h) && kernel.is_KE(tl2), kernel.wf(tl2), pwf)),
                            and_r(kernel.is_N(h) && kernel.wf(h) && kernel.is_KE(tl2), kernel.wf(tl2), pwf),
                            or_false_r(kernel.step_eq(st, kernel.Step{hk, hl}), kernel.mem_step(st, kernel.kids_keys(tl2)), pnm)),
                   kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, rt, e))
        case kernel.K{+kh, +kt}:
          absurd({kernel.ws(tl, st <> rt, e) == tl : kernel.Tree}, ft_empty(and_l(kernel.is_N(h), kernel.wf(h), and_l(kernel.is_N(h) && kernel.wf(h), kernel.is_KE(tl2), and_l(kernel.is_N(h) && kernel.wf(h) && kernel.is_KE(tl2), kernel.wf(tl2), pwf)))))
        case kernel.E{}:
          absurd({kernel.ws(tl, st <> rt, e) == tl : kernel.Tree}, ft_empty(and_l(kernel.is_N(h), kernel.wf(h), and_l(kernel.is_N(h) && kernel.wf(h), kernel.is_KE(tl2), and_l(kernel.is_N(h) && kernel.wf(h) && kernel.is_KE(tl2), kernel.wf(tl2), pwf)))))
    case kernel.N{+k2, +l2, +x2, +a2, +kids2}:
      absurd({kernel.ws(tl, st <> rt, e) == tl : kernel.Tree}, ft_empty(pke))

def shape_eq_top(+k: Nat, +l: Nat, +x: Nat, +a: +List<kernel.Attr>, +ka: kernel.Tree, +kb: kernel.Tree) -> {kernel.shape_eq(kernel.N{k, l, x, a, ka}, kernel.N{k, l, x, a, kb}) == True{} : Bool}:
  and_true(Nat.is_eq(k, k) && Nat.is_eq(l, l) && Nat.is_eq(x, x), kernel.attrs_eq(a, a),
           and_true(Nat.is_eq(k, k) && Nat.is_eq(l, l), Nat.is_eq(x, x),
                    and_true(Nat.is_eq(k, k), Nat.is_eq(l, l), nat_is_eq_refl(k), nat_is_eq_refl(l)),
                    nat_is_eq_refl(x)),
           attrs_eq_refl(a))

# ---------------------------------------------------------------------------
# nspK_f / nspK_t: reduce the strengthened nodup_spine K-child premise through
# an injected step_raw_eq scrutinee.
# ---------------------------------------------------------------------------

def nspK_f(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
           +tl: kernel.Tree, +s: kernel.Path(), +rest: kernel.Path(), +step: kernel.Step,
           +phit: {kernel.step_raw_eq(hk, hl, step) == False{} : Bool},
           +pnsp: {kernel.nsp.hit(kernel.step_raw_eq(hk, hl, step), kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, rest), kernel.nodup_spine(tl, s)) == True{} : Bool})
        -> {kernel.nodup_spine(tl, s) == True{} : Bool}:
  Equal.trans(Bool,
              kernel.nodup_spine(tl, s),
              kernel.nsp.hit(kernel.step_raw_eq(hk, hl, step), kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, rest), kernel.nodup_spine(tl, s)),
              True{},
              Equal.sym(Bool,
                        kernel.nsp.hit(kernel.step_raw_eq(hk, hl, step), kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, rest), kernel.nodup_spine(tl, s)),
                        kernel.nsp.hit(False{}, kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, rest), kernel.nodup_spine(tl, s)),
                        Equal.cong(Bool, Bool, u => kernel.nsp.hit(u, kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, rest), kernel.nodup_spine(tl, s)),
                                   kernel.step_raw_eq(hk, hl, step), False{}, phit)),
              pnsp)

def nspK_t(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
           +tl: kernel.Tree, +s: kernel.Path(), +rest: kernel.Path(), +step: kernel.Step,
           +phit: {kernel.step_raw_eq(hk, hl, step) == True{} : Bool},
           +pnsp: {kernel.nsp.hit(kernel.step_raw_eq(hk, hl, step), kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, rest), kernel.nodup_spine(tl, s)) == True{} : Bool})
        -> {kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, rest) == True{} : Bool}:
  Equal.trans(Bool,
              kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, rest),
              kernel.nsp.hit(kernel.step_raw_eq(hk, hl, step), kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, rest), kernel.nodup_spine(tl, s)),
              True{},
              Equal.sym(Bool,
                        kernel.nsp.hit(kernel.step_raw_eq(hk, hl, step), kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, rest), kernel.nodup_spine(tl, s)),
                        kernel.nsp.hit(True{}, kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, rest), kernel.nodup_spine(tl, s)),
                        Equal.cong(Bool, Bool, u => kernel.nsp.hit(u, kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, rest), kernel.nodup_spine(tl, s)),
                                   kernel.step_raw_eq(hk, hl, step), True{}, phit)),
              pnsp)

# ---------------------------------------------------------------------------
# boundary transports: emitted base paths and deeper IH results mapped onto
# the declared boundary path.
# ---------------------------------------------------------------------------

def bnd_b(+b: kernel.Path(), +q: kernel.Path(),
          +ih: {kernel.is_prefix(b, q) == True{} : Bool}) -> {kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool}:
  prefix_respect(b, kernel.steps_append(b, Nil{}), q, ih,
                 peq_of_eq(kernel.steps_append(b, Nil{}), b, sapp_nil(b)))

def bnd_last(+b: kernel.Path(), +q: kernel.Path(),
             +h: {kernel.mem_path(q, b <> Nil{}) == True{} : Bool}) -> {kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool}:
  %Equal.sym(kernel.Path(), q, b, path_eq_eq(q, b, mem_single(q, b, h))) : {kernel.is_prefix(kernel.steps_append(b, Nil{}), _) == True{} : Bool}
  prefix_respect(b, kernel.steps_append(b, Nil{}), b, prefix_refl(b),
                 peq_of_eq(kernel.steps_append(b, Nil{}), b, sapp_nil(b)))

def bnd_deep(+b: kernel.Path(), +kh: kernel.Step, +q: kernel.Path(),
             +ih: {kernel.is_prefix(kernel.steps_append(b, kh <> Nil{}), q) == True{} : Bool}) -> {kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool}:
  bnd_b(b, q, prefix_trans(b, kernel.steps_append(b, kh <> Nil{}), q,
                           prefix_extend(b, kh <> Nil{}), ih))

def cf_tr(+b: kernel.Path(), +step: kernel.Step, +kh: kernel.Step, +x: kernel.Path(), +q: kernel.Path(),
          +pse: {kernel.step_eq(kh, step) == True{} : Bool},
          +ih: {kernel.is_prefix(kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x), q) == True{} : Bool})
       -> {kernel.is_prefix(kernel.steps_append(b, step <> x), q) == True{} : Bool}:
  prefix_respect(kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x),
                 kernel.steps_append(b, step <> x), q, ih,
                 path_eq_trans(kernel.steps_append(b, step <> x),
                               kernel.steps_append(b, kh <> x),
                               kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x),
                               path_eq_app(b, b, step <> x, kh <> x, path_eq_refl(b),
                                           path_eq_cons(step, kh, x, x, step_eq_sym(kh, step, pse), path_eq_refl(x))),
                               path_eq_sym(kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x),
                                           kernel.steps_append(b, kh <> x),
                                           sapp_snoc(b, kh, x))))

def cf_tr0(+b: kernel.Path(), +step: kernel.Step, +kh: kernel.Step, +q: kernel.Path(),
           +pse: {kernel.step_eq(kh, step) == True{} : Bool},
           +ih: {kernel.is_prefix(kernel.steps_append(b, kh <> Nil{}), q) == True{} : Bool})
        -> {kernel.is_prefix(kernel.steps_append(b, step <> Nil{}), q) == True{} : Bool}:
  cf_tr(b, step, kh, Nil{}, q, pse,
        prefix_respect(kernel.steps_append(b, kh <> Nil{}),
                       kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), Nil{}),
                       q, ih,
                       peq_of_eq(kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), Nil{}),
                                 kernel.steps_append(b, kh <> Nil{}),
                                 sapp_nil(kernel.steps_append(b, kh <> Nil{})))))

# ---------------------------------------------------------------------------
# cfK.miss: the non-hit sibling-scan step — head pair diffs to nothing (dse),
# the tail delegates to the IH.
# ---------------------------------------------------------------------------

def cfK.miss(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
             +tl: kernel.Tree, +b: kernel.Path(), +q: kernel.Path(),
             +tailw: kernel.Tree,
             -goal: Type,
             ih_tl: {kernel.mem_path(q, kernel.diff_from(tl, tailw, b, Nil{})) == True{} : Bool} -> goal,
             +h: {kernel.mem_path(q, kernel.diff_from(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tailw}, b, Nil{})) == True{} : Bool})
          -> goal:
  or_elim(goal,
          kernel.mem_path(q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{})),
          kernel.mem_path(q, kernel.diff_from(tl, tailw, b, Nil{})),
          mem_append(q,
                     kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}),
                     kernel.diff_from(tl, tailw, b, Nil{}), h),
          pa => mem_nil_absurd(goal, q,
                               kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}),
                               dse(kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}), pa),
          pb => ih_tl(pb))

# ---------------------------------------------------------------------------
# cfK.deepB: the hit sibling-scan step at a non-terminal spine level.
# after = ws.hit.deep(hit, tl, h, deepw, tailw, r).
# ---------------------------------------------------------------------------

def cfK.deepB(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
              +step: kernel.Step, +r0: kernel.Step, +rt: kernel.Path(), +e: kernel.Edit,
              +b: kernel.Path(), +q: kernel.Path(), +X: kernel.Path(),
              +hit: Bool, +phit: {kernel.step_raw_eq(hk, hl, step) == hit : Bool},
              +r: Maybe<&2, kernel.Tree>, +tl: kernel.Tree, +tailw: kernel.Tree, +deepw: kernel.Tree,
              +pwft: {kernel.wf(tl) == True{} : Bool},
              +pket: {kernel.is_KE(tl) == True{} : Bool},
              +phdm: {kernel.mem_step(kernel.Step{hk, hl}, kernel.kids_keys(tl)) == False{} : Bool},
              +pnspc: {kernel.nsp.hit(kernel.step_raw_eq(hk, hl, step), kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt), kernel.nodup_spine(tl, step <> (r0 <> rt))) == True{} : Bool},
              ptw: {kernel.step_raw_eq(hk, hl, step) == True{} : Bool} -> {tailw == tl : kernel.Tree},
              ih_h: {kernel.step_raw_eq(hk, hl, step) == True{} : Bool} ->
                    {kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt) == True{} : Bool} ->
                    {kernel.mem_path(q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, deepw, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{})) == True{} : Bool} ->
                    {kernel.is_prefix(kernel.steps_append(b, step <> X), q) == True{} : Bool},
              ih_tl: {kernel.nodup_spine(tl, step <> (r0 <> rt)) == True{} : Bool} ->
                     {kernel.mem_path(q, kernel.diff_from(tl, tailw, b, Nil{})) == True{} : Bool} ->
                     {kernel.is_prefix(kernel.steps_append(b, step <> X), q) == True{} : Bool},
              +h: {kernel.mem_path(q, kernel.diff_from(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, kernel.ws.hit.deep(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, deepw, tailw, r), b, Nil{})) == True{} : Bool})
           -> {kernel.is_prefix(kernel.steps_append(b, step <> X), q) == True{} : Bool}:
  match hit:
    case False{}:
      cfK.miss(hk, hl, hx, ha, hkids, tl, b, q, tailw,
               {kernel.is_prefix(kernel.steps_append(b, step <> X), q) == True{} : Bool},
               pb => ih_tl(nspK_f(hk, hl, hx, ha, hkids, tl, step <> (r0 <> rt), r0 <> rt, step, phit, pnspc), pb), h)
    case True{}:
      match r:
        case Some{+n2}:
          or_elim({kernel.is_prefix(kernel.steps_append(b, step <> X), q) == True{} : Bool},
                  kernel.mem_path(q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, deepw, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{})),
                  kernel.mem_path(q, kernel.diff_from(tl, tl, b, Nil{})),
                  mem_append(q,
                             kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, deepw, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}),
                             kernel.diff_from(tl, tl, b, Nil{}), h),
                  pa => ih_h(phit, nspK_t(hk, hl, hx, ha, hkids, tl, step <> (r0 <> rt), r0 <> rt, step, phit, pnspc), pa),
                  pb => mem_nil_absurd({kernel.is_prefix(kernel.steps_append(b, step <> X), q) == True{} : Bool}, q,
                                       kernel.diff_from(tl, tl, b, Nil{}), dse(tl, b, Nil{}), pb))
        case None{}:
          or_elim({kernel.is_prefix(kernel.steps_append(b, step <> X), q) == True{} : Bool},
                  kernel.mem_path(q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{})),
                  kernel.mem_path(q, kernel.diff_from(tl, tailw, b, Nil{})),
                  mem_append(q,
                             kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}),
                             kernel.diff_from(tl, tailw, b, Nil{}), h),
                  pa => mem_nil_absurd({kernel.is_prefix(kernel.steps_append(b, step <> X), q) == True{} : Bool}, q,
                                       kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}),
                                       dse(kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}), pa),
                  pb => mem_nil_absurd({kernel.is_prefix(kernel.steps_append(b, step <> X), q) == True{} : Bool}, q,
                                       kernel.diff_from(tl, tl, b, Nil{}), dse(tl, b, Nil{}),
                                       %ptw(phit)
                                         : {kernel.mem_path(q, kernel.diff_from(tl, _, b, Nil{})) == True{} : Bool}
                                        pb))

# ---------------------------------------------------------------------------
# cfK.lastR / lastRm / lastI: terminal spine step at the sibling scan —
# after = ws.hit.last(hit, tl, h, e, tailw).
# ---------------------------------------------------------------------------

def cfK.lastR(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
              +step: kernel.Step, +c: kernel.Tree, +b: kernel.Path(), +q: kernel.Path(),
              +hit: Bool, +phit: {kernel.step_raw_eq(hk, hl, step) == hit : Bool},
              +tl: kernel.Tree, +tailw: kernel.Tree,
              +pnspc: {kernel.nsp.hit(kernel.step_raw_eq(hk, hl, step), kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, Nil{}), kernel.nodup_spine(tl, step <> Nil{})) == True{} : Bool},
              ih_tl: {kernel.nodup_spine(tl, step <> Nil{}) == True{} : Bool} ->
                     {kernel.mem_path(q, kernel.diff_from(tl, tailw, b, Nil{})) == True{} : Bool} ->
                     {kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool},
              +h: {kernel.mem_path(q, kernel.diff_from(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, kernel.ws.hit.last(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, kernel.Replace{c}, tailw), b, Nil{})) == True{} : Bool})
           -> {kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool}:
  match hit:
    case False{}:
      cfK.miss(hk, hl, hx, ha, hkids, tl, b, q, tailw,
               {kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool},
               pb => ih_tl(nspK_f(hk, hl, hx, ha, hkids, tl, step <> Nil{}, Nil{}, step, phit, pnspc), pb), h)
    case True{}:
      or_elim({kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool},
              kernel.mem_path(q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{})),
              kernel.mem_path(q, kernel.diff_from(tl, tl, b, Nil{})),
              mem_append(q,
                         kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}),
                         kernel.diff_from(tl, tl, b, Nil{}), h),
              pa => bnd_deep(b, kernel.Step{hk, hl}, q, dext(kernel.N{hk, hl, hx, ha, hkids}, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}, q, pa)),
              pb => mem_nil_absurd({kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool}, q,
                                   kernel.diff_from(tl, tl, b, Nil{}), dse(tl, b, Nil{}), pb))

def cfK.lastRm(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
               +step: kernel.Step, +b: kernel.Path(), +q: kernel.Path(),
               +hit: Bool, +phit: {kernel.step_raw_eq(hk, hl, step) == hit : Bool},
               +tl: kernel.Tree, +tailw: kernel.Tree,
               +pnspc: {kernel.nsp.hit(kernel.step_raw_eq(hk, hl, step), kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, Nil{}), kernel.nodup_spine(tl, step <> Nil{})) == True{} : Bool},
               ih_tl: {kernel.nodup_spine(tl, step <> Nil{}) == True{} : Bool} ->
                      {kernel.mem_path(q, kernel.diff_from(tl, tailw, b, Nil{})) == True{} : Bool} ->
                      {kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool},
               +h: {kernel.mem_path(q, kernel.diff_from(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, kernel.ws.hit.last(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, kernel.Remove{}, tailw), b, Nil{})) == True{} : Bool})
            -> {kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool}:
  match hit:
    case False{}:
      cfK.miss(hk, hl, hx, ha, hkids, tl, b, q, tailw,
               {kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool},
               pb => ih_tl(nspK_f(hk, hl, hx, ha, hkids, tl, step <> Nil{}, Nil{}, step, phit, pnspc), pb), h)
    case True{}:
      match tl:
        case kernel.K{+h2, +tl2}:
          or_elim({kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool},
                  kernel.mem_path(q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, h2, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{})),
                  kernel.mem_path(q, kernel.diff_from(tl, tl2, b, Nil{})),
                  mem_append(q,
                             kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, h2, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}),
                             kernel.diff_from(tl, tl2, b, Nil{}), h),
                  pa => bnd_deep(b, kernel.Step{hk, hl}, q, dext(kernel.N{hk, hl, hx, ha, hkids}, h2, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}, q, pa)),
                  pb => bnd_b(b, q, dext(tl, tl2, b, Nil{}, q, pb)))
        case kernel.E{}:
          bnd_last(b, q, h)
        case kernel.N{+k2, +l2, +x2, +a2, +kids2}:
          bnd_last(b, q, h)

def cfK.lastI(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
              +step: kernel.Step, +al: Nat, +c: kernel.Tree, +b: kernel.Path(), +q: kernel.Path(),
              +hit: Bool, +phit: {kernel.step_raw_eq(hk, hl, step) == hit : Bool},
              +tl: kernel.Tree, +tailw: kernel.Tree,
              +pnspc: {kernel.nsp.hit(kernel.step_raw_eq(hk, hl, step), kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, Nil{}), kernel.nodup_spine(tl, step <> Nil{})) == True{} : Bool},
              ih_tl: {kernel.nodup_spine(tl, step <> Nil{}) == True{} : Bool} ->
                     {kernel.mem_path(q, kernel.diff_from(tl, tailw, b, Nil{})) == True{} : Bool} ->
                     {kernel.is_prefix(kernel.steps_append(b, step <> Nil{}), q) == True{} : Bool},
              +h: {kernel.mem_path(q, kernel.diff_from(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, kernel.ws.hit.last(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, kernel.InsertAfter{al, c}, tailw), b, Nil{})) == True{} : Bool})
           -> {kernel.is_prefix(kernel.steps_append(b, step <> Nil{}), q) == True{} : Bool}:
  match hit:
    case False{}:
      cfK.miss(hk, hl, hx, ha, hkids, tl, b, q, tailw,
               {kernel.is_prefix(kernel.steps_append(b, step <> Nil{}), q) == True{} : Bool},
               pb => ih_tl(nspK_f(hk, hl, hx, ha, hkids, tl, step <> Nil{}, Nil{}, step, phit, pnspc), pb), h)
    case True{}:
      or_elim({kernel.is_prefix(kernel.steps_append(b, step <> Nil{}), q) == True{} : Bool},
              kernel.mem_path(q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{})),
              kernel.mem_path(q, kernel.diff_from(tl, tl, b, Nil{})),
              mem_append(q,
                         kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}),
                         kernel.diff_from(tl, tl, b, Nil{}), h),
              pa => cf_tr0(b, step, kernel.Step{hk, hl}, q, hit_step_eq(hk, hl, step, phit),
                           dext(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}, q, pa)),
              pb => mem_nil_absurd({kernel.is_prefix(kernel.steps_append(b, step <> Nil{}), q) == True{} : Bool}, q,
                                   kernel.diff_from(tl, tl, b, Nil{}), dse(tl, b, Nil{}), pb))

# ---------------------------------------------------------------------------
# cfN.go: N-level descent — shape/keys/dup scrutinee casing, delegating to
# the kids IH through the inil channel.
# ---------------------------------------------------------------------------

def cfN.go(+k: Nat, +l: Nat, +x: Nat, +a: +List<kernel.Attr>, +kids: kernel.Tree, +wkids: kernel.Tree,
           +s: kernel.Path(), +b: kernel.Path(), +q: kernel.Path(), +bd: kernel.Path(),
           +sh: Bool, +ke: Bool, +hd: Bool,
           +pse: {kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, wkids}) == sh : Bool},
           +pshv: {kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, wkids}) == True{} : Bool},
           +pke: {kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(wkids)) == ke : Bool},
           +phde: {kernel.keys_has_dup(kernel.kids_keys(kids)) == hd : Bool},
           +phdv: {kernel.keys_has_dup(kernel.kids_keys(kids)) == False{} : Bool},
           +pwfk: {kernel.wf(kids) == True{} : Bool},
           +pnsk: {kernel.nodup_spine(kids, s) == True{} : Bool},
           ihk: {kernel.mem_path(q, kernel.diff_from(kids, wkids, b, Nil{})) == True{} : Bool} ->
                {kernel.is_prefix(kernel.steps_append(b, bd), q) == True{} : Bool},
           kf: {kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(wkids)) == False{} : Bool} ->
               {kernel.mem_path(q, b <> Nil{}) == True{} : Bool} ->
               {kernel.is_prefix(kernel.steps_append(b, bd), q) == True{} : Bool},
           +h: {kernel.mem_path(q, kernel.diff_from.shape(sh, ke, b, kernel.diff_from.dup(hd, kernel.node_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, wkids}), kernel.dup_pairs_ok(kids, wkids, kernel.kids_keys(kids)), b, kernel.diff_from(kids, wkids, b, Nil{}), kernel.diff_from(kids, wkids, b, kernel.kids_keys(kids))))) == True{} : Bool})
        -> {kernel.is_prefix(kernel.steps_append(b, bd), q) == True{} : Bool}:
  match sh:
    case False{}:
      absurd({kernel.is_prefix(kernel.steps_append(b, bd), q) == True{} : Bool},
            ft_empty(Equal.trans(Bool, False{}, kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, wkids}), True{},
                                 Equal.sym(Bool, kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, wkids}), False{}, pse),
                                 pshv)))
    case True{}:
      match ke:
        case False{}:
          kf(pke, h)
        case True{}:
          match hd:
            case False{}:
              ihk(h)
            case True{}:
              absurd({kernel.is_prefix(kernel.steps_append(b, bd), q) == True{} : Bool},
                    ft_empty(Equal.trans(Bool, False{}, kernel.keys_has_dup(kernel.kids_keys(kids)), True{},
                                         Equal.sym(Bool, kernel.keys_has_dup(kernel.kids_keys(kids)), False{}, phdv),
                                         phde)))

# ---------------------------------------------------------------------------
# cfR: confinement induction for Replace — every diff path emitted between t
# and ws(t,s,Replace{c}) extends base ++ parent(s).
# ---------------------------------------------------------------------------

def cfR(+t: kernel.Tree, +s: kernel.Path(), +c: kernel.Tree, +b: kernel.Path(), +q: kernel.Path(),
        +pwf: {kernel.wf(t) == True{} : Bool},
        +pnsp: {kernel.nodup_spine(t, s) == True{} : Bool},
        +h: {kernel.mem_path(q, kernel.diff_from(t, kernel.ws(t, s, kernel.Replace{c}), b, Nil{})) == True{} : Bool})
     -> {kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}:
  match t:
    case kernel.E{}:
      absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}, ft_empty(h))
    case kernel.N{+k, +l, +x, +a, +kids}:
      match s:
        case Nil{}:
          bnd_b(b, q, dext(kernel.N{k, l, x, a, kids}, c, b, Nil{}, q, h))
        case Con{+step, +rest}:
          match rest:
            case Nil{}:
              cfN.go(k, l, x, a, kids, kernel.ws(kids, s, kernel.Replace{c}), s, b, q, kernel.path_parent(s),
                     kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.Replace{c})}),
                     kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Replace{c}))),
                     kernel.keys_has_dup(kernel.kids_keys(kids)),
                     {==}, shape_eq_top(k, l, x, a, kids, kernel.ws(kids, s, kernel.Replace{c})),
                     {==}, {==},
                     not_true_false(kernel.keys_has_dup(kernel.kids_keys(kids)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp)),
                     and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                     and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp),
                     pm => cfR(kids, s, c, b, q,
                               and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                               and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp), pm),
                     pf2 => x2 => bnd_last(b, q, x2),
                     h)
            case Con{+r0, +rt}:
              cfN.go(k, l, x, a, kids, kernel.ws(kids, s, kernel.Replace{c}), s, b, q, kernel.path_parent(s),
                     kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.Replace{c})}),
                     kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Replace{c}))),
                     kernel.keys_has_dup(kernel.kids_keys(kids)),
                     {==}, shape_eq_top(k, l, x, a, kids, kernel.ws(kids, s, kernel.Replace{c})),
                     {==}, {==},
                     not_true_false(kernel.keys_has_dup(kernel.kids_keys(kids)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp)),
                     and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                     and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp),
                     pm => cfR(kids, s, c, b, q,
                               and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                               and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp), pm),
                     pf2 => x2 => absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool},
                                         ft_empty(Equal.trans(Bool, False{}, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Replace{c}))), True{},
                                                              Equal.sym(Bool, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Replace{c}))), False{}, pf2),
                                                              ws_keys(kids, step, r0, rt, kernel.Replace{c})))),
                     h)
    case kernel.K{+h2, +tl}:
      match h2:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          match s:
            case Nil{}:
              absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}, ft_empty(pnsp))
            case Con{+step, +rest}:
              match rest:
                case Nil{}:
                  cfK.lastR(hk, hl, hx, ha, hkids, step, c, b, q,
                            kernel.step_raw_eq(hk, hl, step), {==},
                            tl, kernel.ws(tl, s, kernel.Replace{c}),
                            and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp),
                            pns => pm => cfR(tl, s, c, b, q,
                                             and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                             pns, pm),
                            h)
                case Con{+r0, +rt}:
                  cfK.deepB(hk, hl, hx, ha, hkids, step, r0, rt, kernel.Replace{c}, b, q, kernel.path_parent(r0 <> rt),
                            kernel.step_raw_eq(hk, hl, step), {==},
                            kernel.node_at(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt),
                            tl, kernel.ws(tl, s, kernel.Replace{c}), kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, kernel.Replace{c}),
                            and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                            and_r(kernel.is_N(h2) && kernel.wf(h2), kernel.is_KE(tl), and_l(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf)),
                            or_false_l(kernel.mem_step(kernel.Step{hk, hl}, kernel.kids_keys(tl)), kernel.keys_has_dup(kernel.kids_keys(tl)),
                                       not_true_false(kernel.keys_has_dup(kernel.kids_keys(t)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp))),
                            and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp),
                            ph2 => ws_nohit(tl, step, r0 <> rt, kernel.Replace{c},
                                            and_r(kernel.is_N(h2) && kernel.wf(h2), kernel.is_KE(tl), and_l(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf)),
                                            and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                            mem_step_eq(kernel.Step{hk, hl}, step, kernel.kids_keys(tl),
                                                        hit_step_eq(hk, hl, step, ph2),
                                                        or_false_l(kernel.mem_step(kernel.Step{hk, hl}, kernel.kids_keys(tl)), kernel.keys_has_dup(kernel.kids_keys(tl)),
                                                                   not_true_false(kernel.keys_has_dup(kernel.kids_keys(t)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp))))),
                            ph2 => pns => pm => cf_tr(b, step, kernel.Step{hk, hl}, kernel.path_parent(r0 <> rt), q,
                                                      hit_step_eq(hk, hl, step, ph2),
                                                      cfR(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), q,
                                                          and_r(kernel.is_N(h2), kernel.wf(h2), and_l(kernel.is_N(h2) && kernel.wf(h2), kernel.is_KE(tl), and_l(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf))),
                                                          pns, pm)),
                            pns => pm => cfR(tl, s, c, b, q,
                                             and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                             pns, pm),
                            h)
        case kernel.K{+kh2, +kt2}:
          absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}, ft_empty(pwf))
        case kernel.E{}:
          absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}, ft_empty(pwf))

# ws_keys_ins: a terminal insert-after write preserves the child key sequence.
def wski.other(+h: kernel.Tree, +tl: kernel.Tree, +tailw: kernel.Tree,
               +ih: {kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tailw)) == True{} : Bool})
            -> {kernel.keys_eq(kernel.kids_keys(kernel.K{h, tl}), kernel.kids_keys(kernel.K{h, tailw})) == True{} : Bool}:
  and_true(kernel.step_eq(kernel.key_of(h), kernel.key_of(h)),
           kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tailw)),
           step_eq_refl(kernel.key_of(h)), ih)

def wski.hit(+tl: kernel.Tree, +hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
             +al: Nat, +c: kernel.Tree, +hit: Bool, +tailw: kernel.Tree,
             +ih: {kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tailw)) == True{} : Bool})
          -> {kernel.keys_eq(kernel.kids_keys(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}), kernel.kids_keys(kernel.ws.hit.last(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, kernel.InsertAfter{al, c}, tailw))) == True{} : Bool}:
  match hit:
    case True{}:
      and_true(kernel.step_eq(kernel.key_of(kernel.N{hk, hl, hx, ha, hkids}), kernel.key_of(kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c))),
               kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tl)),
               step_eq_refl(kernel.Step{hk, hl}),
               keys_eq_refl(kernel.kids_keys(tl)))
    case False{}:
      and_true(kernel.step_eq(kernel.Step{hk, hl}, kernel.Step{hk, hl}),
               kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tailw)),
               step_eq_refl(kernel.Step{hk, hl}), ih)

def ws_keys_ins(+ks: kernel.Tree, +step: kernel.Step, +al: Nat, +c: kernel.Tree) -> {kernel.keys_eq(kernel.kids_keys(ks), kernel.kids_keys(kernel.ws(ks, step <> Nil{}, kernel.InsertAfter{al, c}))) == True{} : Bool}:
  match ks:
    case kernel.K{+h, +tl}:
      match h:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          wski.hit(tl, hk, hl, hx, ha, hkids, al, c,
                   kernel.step_raw_eq(hk, hl, step),
                   kernel.ws(tl, step <> Nil{}, kernel.InsertAfter{al, c}),
                   ws_keys_ins(tl, step, al, c))
        case kernel.K{+kh, +kt}:
          wski.other(h, tl, kernel.ws(tl, step <> Nil{}, kernel.InsertAfter{al, c}), ws_keys_ins(tl, step, al, c))
        case kernel.E{}:
          wski.other(h, tl, kernel.ws(tl, step <> Nil{}, kernel.InsertAfter{al, c}), ws_keys_ins(tl, step, al, c))
    case kernel.E{}:
      {==}
    case kernel.N{+k, +l, +x, +a, +kids}:
      {==}

# ---------------------------------------------------------------------------
# cfRm: same induction for Remove.
# ---------------------------------------------------------------------------

def cfRm(+t: kernel.Tree, +s: kernel.Path(), +b: kernel.Path(), +q: kernel.Path(),
        +pwf: {kernel.wf(t) == True{} : Bool},
        +pnsp: {kernel.nodup_spine(t, s) == True{} : Bool},
        +h: {kernel.mem_path(q, kernel.diff_from(t, kernel.ws(t, s, kernel.Remove{}), b, Nil{})) == True{} : Bool})
     -> {kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}:
  match t:
    case kernel.E{}:
      absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}, ft_empty(h))
    case kernel.N{+k, +l, +x, +a, +kids}:
      match s:
        case Nil{}:
          mem_nil_absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}, q,
                         kernel.diff_from(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kids}, b, Nil{}),
                         dse(kernel.N{k, l, x, a, kids}, b, Nil{}), h)
        case Con{+step, +rest}:
          match rest:
            case Nil{}:
              cfN.go(k, l, x, a, kids, kernel.ws(kids, s, kernel.Remove{}), s, b, q, kernel.path_parent(s),
                     kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.Remove{})}),
                     kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Remove{}))),
                     kernel.keys_has_dup(kernel.kids_keys(kids)),
                     {==}, shape_eq_top(k, l, x, a, kids, kernel.ws(kids, s, kernel.Remove{})),
                     {==}, {==},
                     not_true_false(kernel.keys_has_dup(kernel.kids_keys(kids)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp)),
                     and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                     and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp),
                     pm => cfRm(kids, s, b, q,
                               and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                               and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp), pm),
                     pf2 => x2 => bnd_last(b, q, x2),
                     h)
            case Con{+r0, +rt}:
              cfN.go(k, l, x, a, kids, kernel.ws(kids, s, kernel.Remove{}), s, b, q, kernel.path_parent(s),
                     kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.Remove{})}),
                     kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Remove{}))),
                     kernel.keys_has_dup(kernel.kids_keys(kids)),
                     {==}, shape_eq_top(k, l, x, a, kids, kernel.ws(kids, s, kernel.Remove{})),
                     {==}, {==},
                     not_true_false(kernel.keys_has_dup(kernel.kids_keys(kids)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp)),
                     and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                     and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp),
                     pm => cfRm(kids, s, b, q,
                               and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                               and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp), pm),
                     pf2 => x2 => absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool},
                                         ft_empty(Equal.trans(Bool, False{}, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Remove{}))), True{},
                                                              Equal.sym(Bool, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Remove{}))), False{}, pf2),
                                                              ws_keys(kids, step, r0, rt, kernel.Remove{})))),
                     h)
    case kernel.K{+h2, +tl}:
      match h2:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          match s:
            case Nil{}:
              absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}, ft_empty(pnsp))
            case Con{+step, +rest}:
              match rest:
                case Nil{}:
                  cfK.lastRm(hk, hl, hx, ha, hkids, step, b, q,
                            kernel.step_raw_eq(hk, hl, step), {==},
                            tl, kernel.ws(tl, s, kernel.Remove{}),
                            and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp),
                            pns => pm => cfRm(tl, s, b, q,
                                             and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                             pns, pm),
                            h)
                case Con{+r0, +rt}:
                  cfK.deepB(hk, hl, hx, ha, hkids, step, r0, rt, kernel.Remove{}, b, q, kernel.path_parent(r0 <> rt),
                            kernel.step_raw_eq(hk, hl, step), {==},
                            kernel.node_at(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt),
                            tl, kernel.ws(tl, s, kernel.Remove{}), kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, kernel.Remove{}),
                            and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                            and_r(kernel.is_N(h2) && kernel.wf(h2), kernel.is_KE(tl), and_l(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf)),
                            or_false_l(kernel.mem_step(kernel.Step{hk, hl}, kernel.kids_keys(tl)), kernel.keys_has_dup(kernel.kids_keys(tl)),
                                       not_true_false(kernel.keys_has_dup(kernel.kids_keys(t)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp))),
                            and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp),
                            ph2 => ws_nohit(tl, step, r0 <> rt, kernel.Remove{},
                                            and_r(kernel.is_N(h2) && kernel.wf(h2), kernel.is_KE(tl), and_l(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf)),
                                            and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                            mem_step_eq(kernel.Step{hk, hl}, step, kernel.kids_keys(tl),
                                                        hit_step_eq(hk, hl, step, ph2),
                                                        or_false_l(kernel.mem_step(kernel.Step{hk, hl}, kernel.kids_keys(tl)), kernel.keys_has_dup(kernel.kids_keys(tl)),
                                                                   not_true_false(kernel.keys_has_dup(kernel.kids_keys(t)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp))))),
                            ph2 => pns => pm => cf_tr(b, step, kernel.Step{hk, hl}, kernel.path_parent(r0 <> rt), q,
                                                      hit_step_eq(hk, hl, step, ph2),
                                                      cfRm(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), q,
                                                          and_r(kernel.is_N(h2), kernel.wf(h2), and_l(kernel.is_N(h2) && kernel.wf(h2), kernel.is_KE(tl), and_l(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf))),
                                                          pns, pm)),
                            pns => pm => cfRm(tl, s, b, q,
                                             and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                             pns, pm),
                            h)
        case kernel.K{+kh2, +kt2}:
          absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}, ft_empty(pwf))
        case kernel.E{}:
          absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}, ft_empty(pwf))

# ---------------------------------------------------------------------------
# cfI: same induction for InsertAfter (boundary = s).
# ---------------------------------------------------------------------------

def cfI(+t: kernel.Tree, +s: kernel.Path(), +al: Nat, +c: kernel.Tree, +b: kernel.Path(), +q: kernel.Path(),
        +pwf: {kernel.wf(t) == True{} : Bool},
        +pnsp: {kernel.nodup_spine(t, s) == True{} : Bool},
        +h: {kernel.mem_path(q, kernel.diff_from(t, kernel.ws(t, s, kernel.InsertAfter{al, c}), b, Nil{})) == True{} : Bool})
     -> {kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}:
  match t:
    case kernel.E{}:
      absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}, ft_empty(h))
    case kernel.N{+k, +l, +x, +a, +kids}:
      match s:
        case Nil{}:
          bnd_b(b, q, dext(kernel.N{k, l, x, a, kids}, kernel.ws.insert(kernel.N{k, l, x, a, kids}, al, c), b, Nil{}, q, h))
        case Con{+step, +rest}:
          match rest:
            case Nil{}:
              cfN.go(k, l, x, a, kids, kernel.ws(kids, s, kernel.InsertAfter{al, c}), s, b, q, s,
                     kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.InsertAfter{al, c})}),
                     kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))),
                     kernel.keys_has_dup(kernel.kids_keys(kids)),
                     {==}, shape_eq_top(k, l, x, a, kids, kernel.ws(kids, s, kernel.InsertAfter{al, c})),
                     {==}, {==},
                     not_true_false(kernel.keys_has_dup(kernel.kids_keys(kids)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp)),
                     and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                     and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp),
                     pm => cfI(kids, s, al, c, b, q,
                               and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                               and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp), pm),
                     pf2 => x2 => absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool},
                                          ft_empty(Equal.trans(Bool, False{}, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))), True{},
                                                               Equal.sym(Bool, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))), False{}, pf2),
                                                               ws_keys_ins(kids, step, al, c)))),
                     h)
            case Con{+r0, +rt}:
              cfN.go(k, l, x, a, kids, kernel.ws(kids, s, kernel.InsertAfter{al, c}), s, b, q, s,
                     kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.InsertAfter{al, c})}),
                     kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))),
                     kernel.keys_has_dup(kernel.kids_keys(kids)),
                     {==}, shape_eq_top(k, l, x, a, kids, kernel.ws(kids, s, kernel.InsertAfter{al, c})),
                     {==}, {==},
                     not_true_false(kernel.keys_has_dup(kernel.kids_keys(kids)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp)),
                     and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                     and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp),
                     pm => cfI(kids, s, al, c, b, q,
                               and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                               and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp), pm),
                     pf2 => x2 => absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool},
                                         ft_empty(Equal.trans(Bool, False{}, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))), True{},
                                                              Equal.sym(Bool, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))), False{}, pf2),
                                                              ws_keys(kids, step, r0, rt, kernel.InsertAfter{al, c})))),
                     h)
    case kernel.K{+h2, +tl}:
      match h2:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          match s:
            case Nil{}:
              absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}, ft_empty(pnsp))
            case Con{+step, +rest}:
              match rest:
                case Nil{}:
                  cfK.lastI(hk, hl, hx, ha, hkids, step, al, c, b, q,
                            kernel.step_raw_eq(hk, hl, step), {==},
                            tl, kernel.ws(tl, s, kernel.InsertAfter{al, c}),
                            and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp),
                            pns => pm => cfI(tl, s, al, c, b, q,
                                             and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                             pns, pm),
                            h)
                case Con{+r0, +rt}:
                  cfK.deepB(hk, hl, hx, ha, hkids, step, r0, rt, kernel.InsertAfter{al, c}, b, q, r0 <> rt,
                            kernel.step_raw_eq(hk, hl, step), {==},
                            kernel.node_at(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt),
                            tl, kernel.ws(tl, s, kernel.InsertAfter{al, c}), kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, kernel.InsertAfter{al, c}),
                            and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                            and_r(kernel.is_N(h2) && kernel.wf(h2), kernel.is_KE(tl), and_l(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf)),
                            or_false_l(kernel.mem_step(kernel.Step{hk, hl}, kernel.kids_keys(tl)), kernel.keys_has_dup(kernel.kids_keys(tl)),
                                       not_true_false(kernel.keys_has_dup(kernel.kids_keys(t)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp))),
                            and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp),
                            ph2 => ws_nohit(tl, step, r0 <> rt, kernel.InsertAfter{al, c},
                                            and_r(kernel.is_N(h2) && kernel.wf(h2), kernel.is_KE(tl), and_l(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf)),
                                            and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                            mem_step_eq(kernel.Step{hk, hl}, step, kernel.kids_keys(tl),
                                                        hit_step_eq(hk, hl, step, ph2),
                                                        or_false_l(kernel.mem_step(kernel.Step{hk, hl}, kernel.kids_keys(tl)), kernel.keys_has_dup(kernel.kids_keys(tl)),
                                                                   not_true_false(kernel.keys_has_dup(kernel.kids_keys(t)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp))))),
                            ph2 => pns => pm => cf_tr(b, step, kernel.Step{hk, hl}, r0 <> rt, q,
                                                      hit_step_eq(hk, hl, step, ph2),
                                                      cfI(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, al, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), q,
                                                          and_r(kernel.is_N(h2), kernel.wf(h2), and_l(kernel.is_N(h2) && kernel.wf(h2), kernel.is_KE(tl), and_l(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf))),
                                                          pns, pm)),
                            pns => pm => cfI(tl, s, al, c, b, q,
                                             and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                             pns, pm),
                            h)
        case kernel.K{+kh2, +kt2}:
          absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}, ft_empty(pwf))
        case kernel.E{}:
          absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}, ft_empty(pwf))

# ---------------------------------------------------------------------------
# law fills: the unique_walk premise is documentation of the production
# resolvability profile; the machine-checked bound is wf + nodup_spine.
# ---------------------------------------------------------------------------

def Laws.confined_replace(t, s, c, q, pwf, puw, pnsp, h):
  cfR(t, s, c, Nil{}, q, pwf, pnsp, h)

def Laws.confined_remove(t, s, q, pwf, puw, pnsp, h):
  cfRm(t, s, Nil{}, q, pwf, pnsp, h)

def Laws.confined_insert(t, s, al, c, q, pwf, puw, pnsp, h):
  cfI(t, s, al, c, Nil{}, q, pwf, pnsp, h)

# ===========================================================================
# CONE CONFINEMENT (nodup_spine dropped): every emitted path q is COMPARABLE
# to the boundary B — is_prefix(q,B) || is_prefix(B,q).  Duplicate-key levels
# either collapse to their level base (an ancestor of B) or descend skipping
# unchanged duplicate groups; both stay inside the boundary cone.  This is
# strictly weaker per-emission than confined_* but covers arbitrary resolved
# spines including duplicate normalized sibling keys.
# ===========================================================================

def oc_base(+b: kernel.Path(), +bd: kernel.Path(), +q: kernel.Path(),
            +h: {kernel.mem_path(q, b <> Nil{}) == True{} : Bool})
         -> {(kernel.is_prefix(q, kernel.steps_append(b, bd)) || kernel.is_prefix(kernel.steps_append(b, bd), q)) == True{} : Bool}:
  or_self_l(kernel.is_prefix(q, kernel.steps_append(b, bd)),
            kernel.is_prefix(kernel.steps_append(b, bd), q),
            %Equal.sym(kernel.Path(), q, b, path_eq_eq(q, b, mem_single(q, b, h)))
              : {kernel.is_prefix(_, kernel.steps_append(b, bd)) == True{} : Bool}
            prefix_extend(b, bd))

# prefix_resp2: path_eq transport on the second (target) arg of is_prefix.
def prefix_resp2(+q: kernel.Path(), +a: kernel.Path(), +a2: kernel.Path(),
                 +h: {kernel.is_prefix(q, a) == True{} : Bool},
                 +e: {kernel.path_eq(a2, a) == True{} : Bool}) -> {kernel.is_prefix(q, a2) == True{} : Bool}:
  match q:
    case Nil{}:
      {==}
    case Con{+qh, +qt}:
      match a:
        case Nil{}:
          absurd({kernel.is_prefix(q, a2) == True{} : Bool}, ft_empty(h))
        case Con{+ah, +at}:
          match a2:
            case Nil{}:
              absurd({kernel.is_prefix(q, a2) == True{} : Bool}, ft_empty(e))
            case Con{+x, +xs}:
              and_true(kernel.step_eq(qh, x), kernel.is_prefix(qt, xs),
                       %Equal.sym(kernel.Step, qh, ah, step_eq_eq(qh, ah, and_l(kernel.step_eq(qh, ah), kernel.is_prefix(qt, at), h)))
                         : {kernel.step_eq(_, x) == True{} : Bool}
                       step_eq_sym(x, ah, and_l(kernel.step_eq(x, ah), kernel.path_eq(xs, at), e)),
                       prefix_resp2(qt, at, xs,
                                    and_r(kernel.step_eq(qh, ah), kernel.is_prefix(qt, at), h),
                                    and_r(kernel.step_eq(x, ah), kernel.path_eq(xs, at), e)))

# oc_tr: transport the child-level cone disjunction up one spine step.
def oc_tr(+b: kernel.Path(), +step: kernel.Step, +kh: kernel.Step, +x: kernel.Path(), +q: kernel.Path(),
          +pse: {kernel.step_eq(kh, step) == True{} : Bool},
          +ih: {(kernel.is_prefix(q, kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x)) || kernel.is_prefix(kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x), q)) == True{} : Bool})
       -> {(kernel.is_prefix(q, kernel.steps_append(b, step <> x)) || kernel.is_prefix(kernel.steps_append(b, step <> x), q)) == True{} : Bool}:
  or_elim({(kernel.is_prefix(q, kernel.steps_append(b, step <> x)) || kernel.is_prefix(kernel.steps_append(b, step <> x), q)) == True{} : Bool},
          kernel.is_prefix(q, kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x)),
          kernel.is_prefix(kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x), q), ih,
          pl => or_self_l(kernel.is_prefix(q, kernel.steps_append(b, step <> x)),
                          kernel.is_prefix(kernel.steps_append(b, step <> x), q),
                          prefix_resp2(q, kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x), kernel.steps_append(b, step <> x), pl,
                                       path_eq_trans(kernel.steps_append(b, step <> x),
                                                     kernel.steps_append(b, kh <> x),
                                                     kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x),
                                                     path_eq_app(b, b, step <> x, kh <> x, path_eq_refl(b),
                                                                 path_eq_cons(step, kh, x, x, step_eq_sym(kh, step, pse), path_eq_refl(x))),
                                                     path_eq_sym(kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x),
                                                                 kernel.steps_append(b, kh <> x),
                                                                 sapp_snoc(b, kh, x))))),
          pr => or_self_r(kernel.is_prefix(q, kernel.steps_append(b, step <> x)),
                          kernel.is_prefix(kernel.steps_append(b, step <> x), q),
                          prefix_respect(kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x),
                                         kernel.steps_append(b, step <> x), q, pr,
                                         path_eq_trans(kernel.steps_append(b, step <> x),
                                                       kernel.steps_append(b, kh <> x),
                                                       kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x),
                                                       path_eq_app(b, b, step <> x, kh <> x, path_eq_refl(b),
                                                                   path_eq_cons(step, kh, x, x, step_eq_sym(kh, step, pse), path_eq_refl(x))),
                                                       path_eq_sym(kernel.steps_append(kernel.steps_append(b, kh <> Nil{}), x),
                                                                   kernel.steps_append(b, kh <> x),
                                                                   sapp_snoc(b, kh, x))))))

# oc_deep: an emission under base ++ key is comparable to base ++ Nil boundary.
def oc_deep(+b: kernel.Path(), +key: kernel.Step, +q: kernel.Path(),
            +ih: {kernel.is_prefix(kernel.steps_append(b, key <> Nil{}), q) == True{} : Bool})
         -> {(kernel.is_prefix(q, kernel.steps_append(b, Nil{})) || kernel.is_prefix(kernel.steps_append(b, Nil{}), q)) == True{} : Bool}:
  or_self_r(kernel.is_prefix(q, kernel.steps_append(b, Nil{})),
            kernel.is_prefix(kernel.steps_append(b, Nil{}), q),
            prefix_respect(b, kernel.steps_append(b, Nil{}), q,
                           prefix_trans(b, kernel.steps_append(b, key <> Nil{}), q,
                                        prefix_extend(b, key <> Nil{}), ih),
                           peq_of_eq(kernel.steps_append(b, Nil{}), b, sapp_nil(b))))

# oc_any: any diff_from emission extends its base; comparable to base ++ Nil.
def oc_any(+b: kernel.Path(), +bt: kernel.Tree, +wt: kernel.Tree, +d: +List<kernel.Step>, +q: kernel.Path(),
           +pm: {kernel.mem_path(q, kernel.diff_from(bt, wt, b, d)) == True{} : Bool})
        -> {(kernel.is_prefix(q, kernel.steps_append(b, Nil{})) || kernel.is_prefix(kernel.steps_append(b, Nil{}), q)) == True{} : Bool}:
  or_self_r(kernel.is_prefix(q, kernel.steps_append(b, Nil{})),
            kernel.is_prefix(kernel.steps_append(b, Nil{}), q),
            prefix_respect(b, kernel.steps_append(b, Nil{}), q,
                           dext(bt, wt, b, d, q, pm),
                           peq_of_eq(kernel.steps_append(b, Nil{}), b, sapp_nil(b))))

# cfK.pairC: dispatch on the dup-skip count of the leading K-cell's pair diff.
def cfK.pairC(+nd: Nat, +inner_pair: +List<kernel.Path()>, +inner_rest: +List<kernel.Path()>,
              -goal: Type,
              +q: kernel.Path(),
              emit_p: {kernel.mem_path(q, inner_pair) == True{} : Bool} -> goal,
              emit_r: {kernel.mem_path(q, inner_rest) == True{} : Bool} -> goal,
              +h: {kernel.mem_path(q, kernel.diff_from.pair(nd, inner_pair, inner_rest)) == True{} : Bool}) -> goal:
  match nd:
    case 0n:
      or_elim(goal, kernel.mem_path(q, inner_pair), kernel.mem_path(q, inner_rest),
              mem_append(q, inner_pair, inner_rest, h), emit_p, emit_r)
    case 1n+m:
      match m:
        case 0n:
          or_elim(goal, kernel.mem_path(q, inner_pair), kernel.mem_path(q, inner_rest),
                  mem_append(q, inner_pair, inner_rest, h), emit_p, emit_r)
        case 1n+m2:
          emit_r(h)

# cfN.goc: N-level dispatch for the cone law — dup levels collapse to [base]
# (oc_base, an ancestor of the boundary) or descend under the dup-skip list.
def cfN.goc(+k: Nat, +l: Nat, +x: Nat, +a: +List<kernel.Attr>, +kids: kernel.Tree, +wkids: kernel.Tree,
            +b: kernel.Path(), +q: kernel.Path(), +bd: kernel.Path(),
            +sh: Bool, +ke: Bool, +hd: Bool, +ne: Bool, +gk: Bool,
            ihk_nil: {kernel.mem_path(q, kernel.diff_from(kids, wkids, b, Nil{})) == True{} : Bool} ->
                     {(kernel.is_prefix(q, kernel.steps_append(b, bd)) || kernel.is_prefix(kernel.steps_append(b, bd), q)) == True{} : Bool},
            ihk_dup: {kernel.mem_path(q, kernel.diff_from(kids, wkids, b, kernel.kids_keys(kids))) == True{} : Bool} ->
                     {(kernel.is_prefix(q, kernel.steps_append(b, bd)) || kernel.is_prefix(kernel.steps_append(b, bd), q)) == True{} : Bool},
            +h: {kernel.mem_path(q, kernel.diff_from.shape(sh, ke, b, kernel.diff_from.dup(hd, ne, gk, b, kernel.diff_from(kids, wkids, b, Nil{}), kernel.diff_from(kids, wkids, b, kernel.kids_keys(kids))))) == True{} : Bool})
         -> {(kernel.is_prefix(q, kernel.steps_append(b, bd)) || kernel.is_prefix(kernel.steps_append(b, bd), q)) == True{} : Bool}:
  match sh:
    case False{}:
      oc_base(b, bd, q, h)
    case True{}:
      match ke:
        case False{}:
          oc_base(b, bd, q, h)
        case True{}:
          match hd:
            case False{}:
              ihk_nil(h)
            case True{}:
              match ne:
                case True{}:
                  absurd({(kernel.is_prefix(q, kernel.steps_append(b, bd)) || kernel.is_prefix(kernel.steps_append(b, bd), q)) == True{} : Bool}, ft_empty(h))
                case False{}:
                  match gk:
                    case False{}:
                      oc_base(b, bd, q, h)
                    case True{}:
                      ihk_dup(h)

# cfK.lastC: terminal spine step, generic over the edit variant.
def cfK.lastC(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
              +step: kernel.Step, +b: kernel.Path(), +q: kernel.Path(), +d: +List<kernel.Step>,
              +hit: Bool, +phit: {kernel.step_raw_eq(hk, hl, step) == hit : Bool},
              +e: kernel.Edit,
              +tl: kernel.Tree, +tailw: kernel.Tree,
              -goal: Type,
              emit_pair: {kernel.step_raw_eq(hk, hl, step) == True{} : Bool} -> @w: kernel.Tree -> {kernel.mem_path(q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, w, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d)) == True{} : Bool} -> goal,
              emit_any: {kernel.mem_path(q, kernel.diff_from(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, tl, b, d)) == True{} : Bool} -> goal,
              ih_tl: {kernel.mem_path(q, kernel.diff_from(tl, tailw, b, d)) == True{} : Bool} -> goal,
              +h: {kernel.mem_path(q, kernel.diff_from(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, kernel.ws.hit.last(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, e, tailw), b, d)) == True{} : Bool}) -> goal:
  match hit:
    case False{}:
      cfK.pairC(kernel.count_step(kernel.Step{hk, hl}, d),
                kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d),
                kernel.diff_from(tl, tailw, b, d), goal, q,
                pa => mem_nil_absurd(goal, q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d),
                                     dse(kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d), pa),
                pb => ih_tl(pb), h)
    case True{}:
      match e:
        case kernel.Replace{+c}:
          cfK.pairC(kernel.count_step(kernel.Step{hk, hl}, d),
                    kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d),
                    kernel.diff_from(tl, tl, b, d), goal, q,
                    pa => emit_pair(phit, c, pa),
                    pb => mem_nil_absurd(goal, q, kernel.diff_from(tl, tl, b, d), dse(tl, b, d), pb), h)
        case kernel.Remove{}:
          emit_any(h)
        case kernel.InsertAfter{+al, +c}:
          cfK.pairC(kernel.count_step(kernel.Step{hk, hl}, d),
                    kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d),
                    kernel.diff_from(tl, tl, b, d), goal, q,
                    pa => emit_pair(phit, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), pa),
                    pb => mem_nil_absurd(goal, q, kernel.diff_from(tl, tl, b, d), dse(tl, b, d), pb), h)

# cfK.deepBc: hit sibling-scan step at a non-terminal spine level.
def cfK.deepBc(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
               +step: kernel.Step, +r0: kernel.Step, +rt: kernel.Path(), +e: kernel.Edit,
               +b: kernel.Path(), +q: kernel.Path(), +d: +List<kernel.Step>,
               +hit: Bool, +phit: {kernel.step_raw_eq(hk, hl, step) == hit : Bool},
               +r: Maybe<&2, kernel.Tree>, +tl: kernel.Tree, +tailw: kernel.Tree, +deepw: kernel.Tree,
               -goal: Type,
               ih_h: {kernel.step_raw_eq(hk, hl, step) == True{} : Bool} ->
                     {kernel.mem_path(q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, deepw, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d)) == True{} : Bool} -> goal,
               ih_tl: {kernel.mem_path(q, kernel.diff_from(tl, tailw, b, d)) == True{} : Bool} -> goal,
               +h: {kernel.mem_path(q, kernel.diff_from(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, kernel.ws.hit.deep(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, deepw, tailw, r), b, d)) == True{} : Bool}) -> goal:
  match hit:
    case False{}:
      cfK.pairC(kernel.count_step(kernel.Step{hk, hl}, d),
                kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d),
                kernel.diff_from(tl, tailw, b, d), goal, q,
                pa => mem_nil_absurd(goal, q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d),
                                     dse(kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d), pa),
                pb => ih_tl(pb), h)
    case True{}:
      match r:
        case Some{+n2}:
          cfK.pairC(kernel.count_step(kernel.Step{hk, hl}, d),
                    kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, deepw, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d),
                    kernel.diff_from(tl, tl, b, d), goal, q,
                    pa => ih_h(phit, pa),
                    pb => mem_nil_absurd(goal, q, kernel.diff_from(tl, tl, b, d), dse(tl, b, d), pb), h)
        case None{}:
          cfK.pairC(kernel.count_step(kernel.Step{hk, hl}, d),
                    kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d),
                    kernel.diff_from(tl, tailw, b, d), goal, q,
                    pa => mem_nil_absurd(goal, q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d),
                                         dse(kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d), pa),
                    pb => ih_tl(pb), h)

# cfK.lastCi: terminal spine step for InsertAfter (no tail-shift branch).
def cfK.lastCi(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
               +step: kernel.Step, +al: Nat, +c: kernel.Tree, +b: kernel.Path(), +q: kernel.Path(),
               +d: +List<kernel.Step>,
               +hit: Bool, +phit: {kernel.step_raw_eq(hk, hl, step) == hit : Bool},
               +tl: kernel.Tree, +tailw: kernel.Tree,
               -goal: Type,
               emit_pair: {kernel.step_raw_eq(hk, hl, step) == True{} : Bool} -> {kernel.mem_path(q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d)) == True{} : Bool} -> goal,
               ih_tl: {kernel.mem_path(q, kernel.diff_from(tl, tailw, b, d)) == True{} : Bool} -> goal,
               +h: {kernel.mem_path(q, kernel.diff_from(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, kernel.ws.hit.last(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, kernel.InsertAfter{al, c}, tailw), b, d)) == True{} : Bool}) -> goal:
  match hit:
    case False{}:
      cfK.pairC(kernel.count_step(kernel.Step{hk, hl}, d),
                kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d),
                kernel.diff_from(tl, tailw, b, d), goal, q,
                pa => mem_nil_absurd(goal, q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d),
                                     dse(kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d), pa),
                pb => ih_tl(pb), h)
    case True{}:
      cfK.pairC(kernel.count_step(kernel.Step{hk, hl}, d),
                kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d),
                kernel.diff_from(tl, tl, b, d), goal, q,
                pa => emit_pair(phit, pa),
                pb => mem_nil_absurd(goal, q, kernel.diff_from(tl, tl, b, d), dse(tl, b, d), pb), h)

# ---------------------------------------------------------------------------
# cfC: cone confinement for ws-driven edits — every emitted path is comparable
# to base ++ parent(spine).  No nodup_spine premise: duplicate-key levels
# collapse to ancestors (oc_base) or descend under the skip list (ihk_dup).
# ---------------------------------------------------------------------------

def cfC(+t: kernel.Tree, +s: kernel.Path(), +e: kernel.Edit, +b: kernel.Path(), +q: kernel.Path(),
        +d: +List<kernel.Step>,
        +pwf: {kernel.wf(t) == True{} : Bool},
        +h: {kernel.mem_path(q, kernel.diff_from(t, kernel.ws(t, s, e), b, d)) == True{} : Bool})
     -> {(kernel.is_prefix(q, kernel.steps_append(b, kernel.path_parent(s))) || kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q)) == True{} : Bool}:
  match t:
    case kernel.E{}:
      absurd({(kernel.is_prefix(q, kernel.steps_append(b, kernel.path_parent(s))) || kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q)) == True{} : Bool}, ft_empty(h))
    case kernel.N{+k, +l, +x, +a, +kids}:
      match s:
        case Nil{}:
          match e:
            case kernel.Replace{+c}:
              oc_any(b, kernel.N{k, l, x, a, kids}, c, d, q, h)
            case kernel.Remove{}:
              mem_nil_absurd({(kernel.is_prefix(q, kernel.steps_append(b, kernel.path_parent(s))) || kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q)) == True{} : Bool},
                             q, kernel.diff_from(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kids}, b, d),
                             dse(kernel.N{k, l, x, a, kids}, b, d), h)
            case kernel.InsertAfter{+al, +c}:
              oc_any(b, kernel.N{k, l, x, a, kids}, kernel.ws.insert(kernel.N{k, l, x, a, kids}, al, c), d, q, h)
        case Con{+step, +rest}:
          match rest:
            case Nil{}:
              cfN.goc(k, l, x, a, kids, kernel.ws(kids, s, e), b, q, kernel.path_parent(s),
                      kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, e)}),
                      kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, e))),
                      kernel.keys_has_dup(kernel.kids_keys(kids)),
                      kernel.node_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, e)}),
                      kernel.dup_pairs_ok(kids, kernel.ws(kids, s, e), kernel.kids_keys(kids)),
                      pm => cfC(kids, s, e, b, q, Nil{},
                                and_r(kernel.is_KE(kids), kernel.wf(kids), pwf), pm),
                      pm => cfC(kids, s, e, b, q, kernel.kids_keys(kids),
                                and_r(kernel.is_KE(kids), kernel.wf(kids), pwf), pm),
                      h)
            case Con{+r0, +rt}:
              cfN.goc(k, l, x, a, kids, kernel.ws(kids, s, e), b, q, kernel.path_parent(s),
                      kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, e)}),
                      kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, e))),
                      kernel.keys_has_dup(kernel.kids_keys(kids)),
                      kernel.node_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, e)}),
                      kernel.dup_pairs_ok(kids, kernel.ws(kids, s, e), kernel.kids_keys(kids)),
                      pm => cfC(kids, s, e, b, q, Nil{},
                                and_r(kernel.is_KE(kids), kernel.wf(kids), pwf), pm),
                      pm => cfC(kids, s, e, b, q, kernel.kids_keys(kids),
                                and_r(kernel.is_KE(kids), kernel.wf(kids), pwf), pm),
                      h)
    case kernel.K{+h2, +tl}:
      match h2:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          match s:
            case Nil{}:
              mem_nil_absurd({(kernel.is_prefix(q, kernel.steps_append(b, kernel.path_parent(s))) || kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q)) == True{} : Bool},
                             q, kernel.diff_from(kernel.K{h2, tl}, kernel.K{h2, tl}, b, d),
                             dse(kernel.K{h2, tl}, b, d), h)
            case Con{+step, +rest}:
              match rest:
                case Nil{}:
                  cfK.lastC(hk, hl, hx, ha, hkids, step, b, q, d,
                            kernel.step_raw_eq(hk, hl, step), {==}, e,
                            tl, kernel.ws(tl, s, e),
                            {(kernel.is_prefix(q, kernel.steps_append(b, kernel.path_parent(s))) || kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q)) == True{} : Bool},
                            ph => w => pm => oc_deep(b, kernel.Step{hk, hl}, q,
                                                     dext(kernel.N{hk, hl, hx, ha, hkids}, w, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d, q, pm)),
                            pm => oc_any(b, kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, tl, d, q, pm),
                            pm => cfC(tl, s, e, b, q, d,
                                      and_r(kernel.is_KE(hkids) && kernel.wf(hkids) && kernel.is_KE(tl), kernel.wf(tl), pwf), pm),
                            h)
                case Con{+r0, +rt}:
                  cfK.deepBc(hk, hl, hx, ha, hkids, step, r0, rt, e, b, q, d,
                             kernel.step_raw_eq(hk, hl, step), {==},
                             kernel.node_at(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt),
                             tl, kernel.ws(tl, s, e), kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, e),
                             {(kernel.is_prefix(q, kernel.steps_append(b, kernel.path_parent(s))) || kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q)) == True{} : Bool},
                             ph => pm => oc_tr(b, step, kernel.Step{hk, hl}, kernel.path_parent(r0 <> rt), q,
                                               hit_step_eq(hk, hl, step, ph),
                                               cfC(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, e, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), q, d,
                                                   and_l(kernel.is_KE(hkids) && kernel.wf(hkids), kernel.is_KE(tl), and_l(kernel.is_KE(hkids) && kernel.wf(hkids) && kernel.is_KE(tl), kernel.wf(tl), pwf)), pm)),
                             pm => cfC(tl, s, e, b, q, d,
                                       and_r(kernel.is_KE(hkids) && kernel.wf(hkids) && kernel.is_KE(tl), kernel.wf(tl), pwf), pm),
                             h)
        case kernel.K{+kh2, +kt2}:
          absurd({(kernel.is_prefix(q, kernel.steps_append(b, kernel.path_parent(s))) || kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q)) == True{} : Bool}, ft_empty(pwf))
        case kernel.E{}:
          absurd({(kernel.is_prefix(q, kernel.steps_append(b, kernel.path_parent(s))) || kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q)) == True{} : Bool}, ft_empty(pwf))

# ---------------------------------------------------------------------------
# cfCi: cone confinement for InsertAfter — boundary is the whole spine s
# (the insertion point path), not its parent.
# ---------------------------------------------------------------------------

def cfCi(+t: kernel.Tree, +s: kernel.Path(), +al: Nat, +c: kernel.Tree, +b: kernel.Path(), +q: kernel.Path(),
         +d: +List<kernel.Step>,
         +pwf: {kernel.wf(t) == True{} : Bool},
         +h: {kernel.mem_path(q, kernel.diff_from(t, kernel.ws(t, s, kernel.InsertAfter{al, c}), b, d)) == True{} : Bool})
      -> {(kernel.is_prefix(q, kernel.steps_append(b, s)) || kernel.is_prefix(kernel.steps_append(b, s), q)) == True{} : Bool}:
  match t:
    case kernel.E{}:
      absurd({(kernel.is_prefix(q, kernel.steps_append(b, s)) || kernel.is_prefix(kernel.steps_append(b, s), q)) == True{} : Bool}, ft_empty(h))
    case kernel.N{+k, +l, +x, +a, +kids}:
      match s:
        case Nil{}:
          oc_any(b, kernel.N{k, l, x, a, kids}, kernel.ws.insert(kernel.N{k, l, x, a, kids}, al, c), d, q, h)
        case Con{+step, +rest}:
          match rest:
            case Nil{}:
              cfN.goc(k, l, x, a, kids, kernel.ws(kids, s, kernel.InsertAfter{al, c}), b, q, s,
                      kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.InsertAfter{al, c})}),
                      kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))),
                      kernel.keys_has_dup(kernel.kids_keys(kids)),
                      kernel.node_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.InsertAfter{al, c})}),
                      kernel.dup_pairs_ok(kids, kernel.ws(kids, s, kernel.InsertAfter{al, c}), kernel.kids_keys(kids)),
                      pm => cfCi(kids, s, al, c, b, q, Nil{},
                                 and_r(kernel.is_KE(kids), kernel.wf(kids), pwf), pm),
                      pm => cfCi(kids, s, al, c, b, q, kernel.kids_keys(kids),
                                 and_r(kernel.is_KE(kids), kernel.wf(kids), pwf), pm),
                      h)
            case Con{+r0, +rt}:
              cfN.goc(k, l, x, a, kids, kernel.ws(kids, s, kernel.InsertAfter{al, c}), b, q, s,
                      kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.InsertAfter{al, c})}),
                      kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))),
                      kernel.keys_has_dup(kernel.kids_keys(kids)),
                      kernel.node_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.InsertAfter{al, c})}),
                      kernel.dup_pairs_ok(kids, kernel.ws(kids, s, kernel.InsertAfter{al, c}), kernel.kids_keys(kids)),
                      pm => cfCi(kids, s, al, c, b, q, Nil{},
                                 and_r(kernel.is_KE(kids), kernel.wf(kids), pwf), pm),
                      pm => cfCi(kids, s, al, c, b, q, kernel.kids_keys(kids),
                                 and_r(kernel.is_KE(kids), kernel.wf(kids), pwf), pm),
                      h)
    case kernel.K{+h2, +tl}:
      match h2:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          match s:
            case Nil{}:
              mem_nil_absurd({(kernel.is_prefix(q, kernel.steps_append(b, s)) || kernel.is_prefix(kernel.steps_append(b, s), q)) == True{} : Bool},
                             q, kernel.diff_from(kernel.K{h2, tl}, kernel.K{h2, tl}, b, d),
                             dse(kernel.K{h2, tl}, b, d), h)
            case Con{+step, +rest}:
              match rest:
                case Nil{}:
                  cfK.lastCi(hk, hl, hx, ha, hkids, step, al, c, b, q, d,
                             kernel.step_raw_eq(hk, hl, step), {==},
                             tl, kernel.ws(tl, s, kernel.InsertAfter{al, c}),
                             {(kernel.is_prefix(q, kernel.steps_append(b, s)) || kernel.is_prefix(kernel.steps_append(b, s), q)) == True{} : Bool},
                             ph => pm => or_self_r(kernel.is_prefix(q, kernel.steps_append(b, s)),
                                                   kernel.is_prefix(kernel.steps_append(b, s), q),
                                                   cf_tr0(b, step, kernel.Step{hk, hl}, q,
                                                          hit_step_eq(hk, hl, step, ph),
                                                          dext(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), d, q, pm))),
                             pm => cfCi(tl, s, al, c, b, q, d,
                                        and_r(kernel.is_KE(hkids) && kernel.wf(hkids) && kernel.is_KE(tl), kernel.wf(tl), pwf), pm),
                             h)
                case Con{+r0, +rt}:
                  cfK.deepBc(hk, hl, hx, ha, hkids, step, r0, rt, kernel.InsertAfter{al, c}, b, q, d,
                             kernel.step_raw_eq(hk, hl, step), {==},
                             kernel.node_at(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt),
                             tl, kernel.ws(tl, s, kernel.InsertAfter{al, c}), kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, kernel.InsertAfter{al, c}),
                             {(kernel.is_prefix(q, kernel.steps_append(b, s)) || kernel.is_prefix(kernel.steps_append(b, s), q)) == True{} : Bool},
                             ph => pm => oc_tr(b, step, kernel.Step{hk, hl}, r0 <> rt, q,
                                               hit_step_eq(hk, hl, step, ph),
                                               cfCi(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, al, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), q, d,
                                                    and_l(kernel.is_KE(hkids) && kernel.wf(hkids), kernel.is_KE(tl), and_l(kernel.is_KE(hkids) && kernel.wf(hkids) && kernel.is_KE(tl), kernel.wf(tl), pwf)), pm)),
                             pm => cfCi(tl, s, al, c, b, q, d,
                                        and_r(kernel.is_KE(hkids) && kernel.wf(hkids) && kernel.is_KE(tl), kernel.wf(tl), pwf), pm),
                             h)
        case kernel.K{+kh2, +kt2}:
          absurd({(kernel.is_prefix(q, kernel.steps_append(b, s)) || kernel.is_prefix(kernel.steps_append(b, s), q)) == True{} : Bool}, ft_empty(pwf))
        case kernel.E{}:
          absurd({(kernel.is_prefix(q, kernel.steps_append(b, s)) || kernel.is_prefix(kernel.steps_append(b, s), q)) == True{} : Bool}, ft_empty(pwf))

def Laws.confined_replace_cone(t, s, c, q, pwf, puw, h):
  cfC(t, s, kernel.Replace{c}, Nil{}, q, Nil{}, pwf, h)

def Laws.confined_remove_cone(t, s, q, pwf, puw, h):
  cfC(t, s, kernel.Remove{}, Nil{}, q, Nil{}, pwf, h)

def Laws.confined_insert_cone(t, s, al, c, q, pwf, puw, h):
  cfCi(t, s, al, c, Nil{}, q, Nil{}, pwf, h)

# ===========================================================================
# POSITIONAL CONFINEMENT: the exact positional report (diff_positional,
# no dup collapse) stays strictly inside the boundary under wf +
# unique_walk alone.  The conservative diff's ancestor is an over-report.
# Model-side claim only — no Python/legal actual-change equivalence.
# ===========================================================================

def pfx_base(+b: kernel.Path(), +q: kernel.Path(),
             +h: {kernel.mem_path(q, b <> Nil{}) == True{} : Bool})
          -> {kernel.is_prefix(b, q) == True{} : Bool}:
  %Equal.sym(kernel.Path(), q, b, path_eq_eq(q, b, mem_single(q, b, h)))
    : {kernel.is_prefix(b, _) == True{} : Bool}
  prefix_refl(b)

def dextE.shape(+sh: Bool, +ke: Bool, +base: kernel.Path(), +q: kernel.Path(),
                +inner: +List<kernel.Path()>,
                ih: {kernel.mem_path(q, inner) == True{} : Bool} -> {kernel.is_prefix(base, q) == True{} : Bool},
                +h: {kernel.mem_path(q, kernel.diff_from.shape(sh, ke, base, inner)) == True{} : Bool})
             -> {kernel.is_prefix(base, q) == True{} : Bool}:
  match sh:
    case False{}:
      pfx_base(base, q, h)
    case True{}:
      match ke:
        case False{}:
          pfx_base(base, q, h)
        case True{}:
          ih(h)

# dextE: every diff_positional emission extends its base path.
def dextE(+b2: kernel.Tree, +a2: kernel.Tree, +base: kernel.Path(), +q: kernel.Path(),
          +h: {kernel.mem_path(q, kernel.diff_positional(b2, a2, base)) == True{} : Bool})
       -> {kernel.is_prefix(base, q) == True{} : Bool}:
  match b2:
    case kernel.N{+k, +l, +x, +a, +kids}:
      match a2:
        case kernel.N{+k2, +l2, +x2, +a2, +kids2}:
          dextE.shape(kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k2, l2, x2, a2, kids2}),
                      kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kids2)),
                      base, q, kernel.diff_positional(kids, kids2, base),
                      pm => dextE(kids, kids2, base, q, pm), h)
        case kernel.K{+ah, +at}:
          pfx_base(base, q, h)
        case kernel.E{}:
          pfx_base(base, q, h)
    case kernel.K{+bh, +bt}:
      match a2:
        case kernel.K{+ah, +at}:
          or_elim({kernel.is_prefix(base, q) == True{} : Bool},
                  kernel.mem_path(q, kernel.diff_positional(bh, ah, kernel.steps_append(base, kernel.key_of(bh) <> Nil{}))),
                  kernel.mem_path(q, kernel.diff_positional(bt, at, base)),
                  mem_append(q, kernel.diff_positional(bh, ah, kernel.steps_append(base, kernel.key_of(bh) <> Nil{})),
                             kernel.diff_positional(bt, at, base), h),
                  pa => prefix_trans(base, kernel.steps_append(base, kernel.key_of(bh) <> Nil{}), q,
                                     prefix_extend(base, kernel.key_of(bh) <> Nil{}),
                                     dextE(bh, ah, kernel.steps_append(base, kernel.key_of(bh) <> Nil{}), q, pa)),
                  pb => dextE(bt, at, base, q, pb))
        case kernel.N{+k2, +l2, +x2, +a2, +kids2}:
          pfx_base(base, q, h)
        case kernel.E{}:
          pfx_base(base, q, h)
    case kernel.E{}:
      match a2:
        case kernel.E{}:
          absurd({kernel.is_prefix(base, q) == True{} : Bool}, ft_empty(h))
        case kernel.N{+k2, +l2, +x2, +a2, +kids2}:
          pfx_base(base, q, h)
        case kernel.K{+ah, +at}:
          pfx_base(base, q, h)

# bnd_eq: a [base] emission at a Nil-boundary satisfies prefix(ss(b,Nil), b).
def bnd_eq(+b: kernel.Path(), +q: kernel.Path(),
           +h: {kernel.mem_path(q, b <> Nil{}) == True{} : Bool})
        -> {kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool}:
  prefix_respect(b, kernel.steps_append(b, Nil{}), q, pfx_base(b, q, h),
                 peq_of_eq(kernel.steps_append(b, Nil{}), b, sapp_nil(b)))

# cfN.goE: N-level dispatch for diff_positional (no dup layer).
def cfN.goE(+k: Nat, +l: Nat, +x: Nat, +a: +List<kernel.Attr>, +kids: kernel.Tree, +wkids: kernel.Tree,
            +b: kernel.Path(), +q: kernel.Path(), +bd: kernel.Path(),
            +sh: Bool, +ke: Bool,
            +pse: {kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, wkids}) == sh : Bool},
            +pshv: {kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, wkids}) == True{} : Bool},
            +pke: {kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(wkids)) == ke : Bool},
            ihk: {kernel.mem_path(q, kernel.diff_positional(kids, wkids, b)) == True{} : Bool} ->
                 {kernel.is_prefix(kernel.steps_append(b, bd), q) == True{} : Bool},
            kf: {kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(wkids)) == False{} : Bool} ->
                {kernel.mem_path(q, b <> Nil{}) == True{} : Bool} ->
                {kernel.is_prefix(kernel.steps_append(b, bd), q) == True{} : Bool},
            +h: {kernel.mem_path(q, kernel.diff_from.shape(sh, ke, b, kernel.diff_positional(kids, wkids, b))) == True{} : Bool})
         -> {kernel.is_prefix(kernel.steps_append(b, bd), q) == True{} : Bool}:
  match sh:
    case False{}:
      absurd({kernel.is_prefix(kernel.steps_append(b, bd), q) == True{} : Bool},
            ft_empty(Equal.trans(Bool, False{}, kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, wkids}), True{},
                                 Equal.sym(Bool, kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, wkids}), False{}, pse),
                                 pshv)))
    case True{}:
      match ke:
        case False{}:
          kf(pke, h)
        case True{}:
          ihk(h)


def dseE.shape(+k: Nat, +l: Nat, +x: Nat, +a: +List<kernel.Attr>, +kids: kernel.Tree,
               +sh: Bool, +ke: Bool, +base: kernel.Path(), +inner: +List<kernel.Path()>,
               +psh: {kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kids}) == sh : Bool},
               +pke: {kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kids)) == ke : Bool},
               +pinner: {inner == Nil{} : +List<kernel.Path()>}) -> {kernel.diff_from.shape(sh, ke, base, inner) == Nil{} : +List<kernel.Path()>}:
  match sh:
    case False{}:
      absurd({kernel.diff_from.shape(sh, ke, base, inner) == Nil{} : +List<kernel.Path()>},
            ft_empty(Equal.trans(Bool, False{}, kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kids}), True{},
                                 Equal.sym(Bool, kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kids}), False{}, psh),
                                 shape_eq_top(k, l, x, a, kids, kids))))
    case True{}:
      match ke:
        case False{}:
          absurd({kernel.diff_from.shape(sh, ke, base, inner) == Nil{} : +List<kernel.Path()>},
                ft_empty(Equal.trans(Bool, False{}, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kids)), True{},
                                     Equal.sym(Bool, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kids)), False{}, pke),
                                     keys_eq_refl(kernel.kids_keys(kids)))))
        case True{}:
          pinner

def dseE.app(+a: +List<kernel.Path()>, +b: +List<kernel.Path()>,
             +pa: {a == Nil{} : +List<kernel.Path()>},
             +pb: {b == Nil{} : +List<kernel.Path()>}) -> {kernel.paths_append(a, b) == Nil{} : +List<kernel.Path()>}:
  %Equal.sym(+List<kernel.Path()>, a, Nil{}, pa) : {kernel.paths_append(_, b) == Nil{} : +List<kernel.Path()>}
  pb

def dseE(t: kernel.Tree, +b: kernel.Path()) -> {kernel.diff_positional(t, t, b) == Nil{} : +List<kernel.Path()>}:
  match t:
    case kernel.N{+k, +l, +x, +a, +kids}:
      dseE.shape(k, l, x, a, kids,
                 kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kids}),
                 kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kids)),
                 b, kernel.diff_positional(kids, kids, b),
                 {==}, {==},
                 dseE(kids, b))
    case kernel.K{+h2, +tl}:
      dseE.app(kernel.diff_positional(h2, h2, kernel.steps_append(b, kernel.key_of(h2) <> Nil{})),
               kernel.diff_positional(tl, tl, b),
               dseE(h2, kernel.steps_append(b, kernel.key_of(h2) <> Nil{})),
               dseE(tl, b))
    case kernel.E{}:
      {==}

# cfK.lastE: terminal spine step, generic edit, exact goal.
def cfK.lastE(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
              +step: kernel.Step, +b: kernel.Path(), +q: kernel.Path(),
              +hit: Bool, +phit: {kernel.step_raw_eq(hk, hl, step) == hit : Bool},
              +e: kernel.Edit,
              +tl: kernel.Tree, +tailw: kernel.Tree,
              -goal: Type,
              emit_pair: {kernel.step_raw_eq(hk, hl, step) == True{} : Bool} -> @w: kernel.Tree -> {kernel.mem_path(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, w, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}))) == True{} : Bool} -> goal,
              emit_any: {kernel.mem_path(q, kernel.diff_positional(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, tl, b)) == True{} : Bool} -> goal,
              ih_tl: {kernel.mem_path(q, kernel.diff_positional(tl, tailw, b)) == True{} : Bool} -> goal,
              +h: {kernel.mem_path(q, kernel.diff_positional(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, kernel.ws.hit.last(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, e, tailw), b)) == True{} : Bool}) -> goal:
  match hit:
    case False{}:
      or_elim(goal, kernel.mem_path(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}))),
              kernel.mem_path(q, kernel.diff_positional(tl, tailw, b)),
              mem_append(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})),
                         kernel.diff_positional(tl, tailw, b), h),
              pa => mem_nil_absurd(goal, q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})),
                                   dseE(kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})), pa),
              pb => ih_tl(pb))
    case True{}:
      match e:
        case kernel.Replace{+c}:
          or_elim(goal, kernel.mem_path(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}))),
                  kernel.mem_path(q, kernel.diff_positional(tl, tl, b)),
                  mem_append(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})),
                             kernel.diff_positional(tl, tl, b), h),
                  pa => emit_pair(phit, c, pa),
                  pb => mem_nil_absurd(goal, q, kernel.diff_positional(tl, tl, b), dseE(tl, b), pb))
        case kernel.Remove{}:
          emit_any(h)
        case kernel.InsertAfter{+al, +c}:
          or_elim(goal, kernel.mem_path(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}))),
                  kernel.mem_path(q, kernel.diff_positional(tl, tl, b)),
                  mem_append(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})),
                             kernel.diff_positional(tl, tl, b), h),
                  pa => emit_pair(phit, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), pa),
                  pb => mem_nil_absurd(goal, q, kernel.diff_positional(tl, tl, b), dseE(tl, b), pb))

# cfK.deepE: hit sibling-scan step at a non-terminal spine level.
def cfK.deepE(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
              +step: kernel.Step, +r0: kernel.Step, +rt: kernel.Path(), +e: kernel.Edit,
              +b: kernel.Path(), +q: kernel.Path(),
              +hit: Bool, +phit: {kernel.step_raw_eq(hk, hl, step) == hit : Bool},
              +r: Maybe<&2, kernel.Tree>, +tl: kernel.Tree, +tailw: kernel.Tree, +deepw: kernel.Tree,
              -goal: Type,
              ih_h: {kernel.step_raw_eq(hk, hl, step) == True{} : Bool} ->
                    {kernel.mem_path(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, deepw, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}))) == True{} : Bool} -> goal,
              ih_tl: {kernel.mem_path(q, kernel.diff_positional(tl, tailw, b)) == True{} : Bool} -> goal,
              +h: {kernel.mem_path(q, kernel.diff_positional(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, kernel.ws.hit.deep(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, deepw, tailw, r), b)) == True{} : Bool}) -> goal:
  match hit:
    case False{}:
      or_elim(goal, kernel.mem_path(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}))),
              kernel.mem_path(q, kernel.diff_positional(tl, tailw, b)),
              mem_append(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})),
                         kernel.diff_positional(tl, tailw, b), h),
              pa => mem_nil_absurd(goal, q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})),
                                   dseE(kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})), pa),
              pb => ih_tl(pb))
    case True{}:
      match r:
        case Some{+n2}:
          or_elim(goal, kernel.mem_path(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, deepw, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}))),
                  kernel.mem_path(q, kernel.diff_positional(tl, tl, b)),
                  mem_append(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, deepw, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})),
                             kernel.diff_positional(tl, tl, b), h),
                  pa => ih_h(phit, pa),
                  pb => mem_nil_absurd(goal, q, kernel.diff_positional(tl, tl, b), dseE(tl, b), pb))
        case None{}:
          or_elim(goal, kernel.mem_path(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}))),
                  kernel.mem_path(q, kernel.diff_positional(tl, tailw, b)),
                  mem_append(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})),
                             kernel.diff_positional(tl, tailw, b), h),
                  pa => mem_nil_absurd(goal, q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})),
                                       dseE(kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})), pa),
                  pb => ih_tl(pb))

def pfx_nil(+b: kernel.Path(), +q: kernel.Path(),
            +ih: {kernel.is_prefix(b, q) == True{} : Bool})
         -> {kernel.is_prefix(kernel.steps_append(b, Nil{}), q) == True{} : Bool}:
  prefix_respect(b, kernel.steps_append(b, Nil{}), q, ih,
                 peq_of_eq(kernel.steps_append(b, Nil{}), b, sapp_nil(b)))

# cfE: exact-report confinement — strict boundary, no nodup_spine needed.
def cfE(+t: kernel.Tree, +s: kernel.Path(), +e: kernel.Edit, +b: kernel.Path(), +q: kernel.Path(),
        +pwf: {kernel.wf(t) == True{} : Bool},
        +h: {kernel.mem_path(q, kernel.diff_positional(t, kernel.ws(t, s, e), b)) == True{} : Bool})
     -> {kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}:
  match t:
    case kernel.E{}:
      absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}, ft_empty(h))
    case kernel.N{+k, +l, +x, +a, +kids}:
      match s:
        case Nil{}:
          match e:
            case kernel.Replace{+c}:
              pfx_nil(b, q, dextE(kernel.N{k, l, x, a, kids}, c, b, q, h))
            case kernel.Remove{}:
              mem_nil_absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool},
                             q, kernel.diff_positional(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kids}, b),
                             dseE(kernel.N{k, l, x, a, kids}, b), h)
            case kernel.InsertAfter{+al, +c}:
              pfx_nil(b, q, dextE(kernel.N{k, l, x, a, kids}, kernel.ws.insert(kernel.N{k, l, x, a, kids}, al, c), b, q, h))
        case Con{+step, +rest}:
          match rest:
            case Nil{}:
              cfN.goE(k, l, x, a, kids, kernel.ws(kids, s, e), b, q, kernel.path_parent(s),
                      kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, e)}),
                      kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, e))),
                      {==}, shape_eq_top(k, l, x, a, kids, kernel.ws(kids, s, e)), {==},
                      pm => cfE(kids, s, e, b, q,
                                and_r(kernel.is_KE(kids), kernel.wf(kids), pwf), pm),
                      p2 => x2 => bnd_eq(b, q, x2),
                      h)
            case Con{+r0, +rt}:
              cfN.goE(k, l, x, a, kids, kernel.ws(kids, s, e), b, q, kernel.path_parent(s),
                      kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, e)}),
                      kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, e))),
                      {==}, shape_eq_top(k, l, x, a, kids, kernel.ws(kids, s, e)), {==},
                      pm => cfE(kids, s, e, b, q,
                                and_r(kernel.is_KE(kids), kernel.wf(kids), pwf), pm),
                      p2 => x2 => absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool},
                                         ft_empty(Equal.trans(Bool, False{}, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, e))), True{},
                                                              Equal.sym(Bool, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, e))), False{}, p2),
                                                              ws_keys(kids, step, r0, rt, e)))),
                      h)
    case kernel.K{+h2, +tl}:
      match h2:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          match s:
            case Nil{}:
              mem_nil_absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool},
                             q, kernel.diff_positional(kernel.K{h2, tl}, kernel.K{h2, tl}, b),
                             dseE(kernel.K{h2, tl}, b), h)
            case Con{+step, +rest}:
              match rest:
                case Nil{}:
                  cfK.lastE(hk, hl, hx, ha, hkids, step, b, q,
                            kernel.step_raw_eq(hk, hl, step), {==}, e,
                            tl, kernel.ws(tl, s, e),
                            {kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool},
                            ph => w => pm => bnd_deep(b, kernel.Step{hk, hl}, q,
                                                      dextE(kernel.N{hk, hl, hx, ha, hkids}, w, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), q, pm)),
                            pm => prefix_respect(b, kernel.steps_append(b, Nil{}), q,
                                                 dextE(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, tl, b, q, pm),
                                                 peq_of_eq(kernel.steps_append(b, Nil{}), b, sapp_nil(b))),
                            pm => cfE(tl, s, e, b, q,
                                      and_r(kernel.is_KE(hkids) && kernel.wf(hkids) && kernel.is_KE(tl), kernel.wf(tl), pwf), pm),
                            h)
                case Con{+r0, +rt}:
                  cfK.deepE(hk, hl, hx, ha, hkids, step, r0, rt, e, b, q,
                            kernel.step_raw_eq(hk, hl, step), {==},
                            kernel.node_at(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt),
                            tl, kernel.ws(tl, s, e), kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, e),
                            {kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool},
                            ph => pm => cf_tr(b, step, kernel.Step{hk, hl}, kernel.path_parent(r0 <> rt), q,
                                              hit_step_eq(hk, hl, step, ph),
                                              cfE(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, e, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), q,
                                                  and_l(kernel.is_KE(hkids) && kernel.wf(hkids), kernel.is_KE(tl), and_l(kernel.is_KE(hkids) && kernel.wf(hkids) && kernel.is_KE(tl), kernel.wf(tl), pwf)), pm)),
                            pm => cfE(tl, s, e, b, q,
                                      and_r(kernel.is_KE(hkids) && kernel.wf(hkids) && kernel.is_KE(tl), kernel.wf(tl), pwf), pm),
                            h)
        case kernel.K{+kh2, +kt2}:
          absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}, ft_empty(pwf))
        case kernel.E{}:
          absurd({kernel.is_prefix(kernel.steps_append(b, kernel.path_parent(s)), q) == True{} : Bool}, ft_empty(pwf))


# cfK.lastEi: terminal spine step for InsertAfter under diff_positional.
def cfK.lastEi(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
               +step: kernel.Step, +al: Nat, +c: kernel.Tree, +b: kernel.Path(), +q: kernel.Path(),
               +hit: Bool, +phit: {kernel.step_raw_eq(hk, hl, step) == hit : Bool},
               +tl: kernel.Tree, +tailw: kernel.Tree,
               -goal: Type,
               emit_pair: {kernel.step_raw_eq(hk, hl, step) == True{} : Bool} -> {kernel.mem_path(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}))) == True{} : Bool} -> goal,
               ih_tl: {kernel.mem_path(q, kernel.diff_positional(tl, tailw, b)) == True{} : Bool} -> goal,
               +h: {kernel.mem_path(q, kernel.diff_positional(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, kernel.ws.hit.last(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, kernel.InsertAfter{al, c}, tailw), b)) == True{} : Bool}) -> goal:
  match hit:
    case False{}:
      or_elim(goal, kernel.mem_path(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}))),
              kernel.mem_path(q, kernel.diff_positional(tl, tailw, b)),
              mem_append(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})),
                         kernel.diff_positional(tl, tailw, b), h),
              pa => mem_nil_absurd(goal, q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})),
                                   dseE(kernel.N{hk, hl, hx, ha, hkids}, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})), pa),
              pb => ih_tl(pb))
    case True{}:
      or_elim(goal, kernel.mem_path(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}))),
              kernel.mem_path(q, kernel.diff_positional(tl, tl, b)),
              mem_append(q, kernel.diff_positional(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{})),
                         kernel.diff_positional(tl, tl, b), h),
              pa => emit_pair(phit, pa),
              pb => mem_nil_absurd(goal, q, kernel.diff_positional(tl, tl, b), dseE(tl, b), pb))

# cfEi: exact-report confinement for InsertAfter — boundary is the spine s.
def cfEi(+t: kernel.Tree, +s: kernel.Path(), +al: Nat, +c: kernel.Tree, +b: kernel.Path(), +q: kernel.Path(),
         +pwf: {kernel.wf(t) == True{} : Bool},
         +h: {kernel.mem_path(q, kernel.diff_positional(t, kernel.ws(t, s, kernel.InsertAfter{al, c}), b)) == True{} : Bool})
      -> {kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}:
  match t:
    case kernel.E{}:
      absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}, ft_empty(h))
    case kernel.N{+k, +l, +x, +a, +kids}:
      match s:
        case Nil{}:
          pfx_nil(b, q, dextE(kernel.N{k, l, x, a, kids}, kernel.ws.insert(kernel.N{k, l, x, a, kids}, al, c), b, q, h))
        case Con{+step, +rest}:
          match rest:
            case Nil{}:
              cfN.goE(k, l, x, a, kids, kernel.ws(kids, s, kernel.InsertAfter{al, c}), b, q, s,
                      kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.InsertAfter{al, c})}),
                      kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))),
                      {==}, shape_eq_top(k, l, x, a, kids, kernel.ws(kids, s, kernel.InsertAfter{al, c})), {==},
                      pm => cfEi(kids, s, al, c, b, q,
                                 and_r(kernel.is_KE(kids), kernel.wf(kids), pwf), pm),
                      p2 => x2 => absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool},
                                         ft_empty(Equal.trans(Bool, False{}, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))), True{},
                                                              Equal.sym(Bool, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))), False{}, p2),
                                                              ws_keys_ins(kids, step, al, c)))),
                      h)
            case Con{+r0, +rt}:
              cfN.goE(k, l, x, a, kids, kernel.ws(kids, s, kernel.InsertAfter{al, c}), b, q, s,
                      kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.InsertAfter{al, c})}),
                      kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))),
                      {==}, shape_eq_top(k, l, x, a, kids, kernel.ws(kids, s, kernel.InsertAfter{al, c})), {==},
                      pm => cfEi(kids, s, al, c, b, q,
                                 and_r(kernel.is_KE(kids), kernel.wf(kids), pwf), pm),
                      p2 => x2 => absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool},
                                         ft_empty(Equal.trans(Bool, False{}, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))), True{},
                                                              Equal.sym(Bool, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.InsertAfter{al, c}))), False{}, p2),
                                                              ws_keys(kids, step, r0, rt, kernel.InsertAfter{al, c})))),
                      h)
    case kernel.K{+h2, +tl}:
      match h2:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          match s:
            case Nil{}:
              mem_nil_absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool},
                             q, kernel.diff_positional(kernel.K{h2, tl}, kernel.K{h2, tl}, b),
                             dseE(kernel.K{h2, tl}, b), h)
            case Con{+step, +rest}:
              match rest:
                case Nil{}:
                  cfK.lastEi(hk, hl, hx, ha, hkids, step, al, c, b, q,
                             kernel.step_raw_eq(hk, hl, step), {==},
                             tl, kernel.ws(tl, s, kernel.InsertAfter{al, c}),
                             {kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool},
                             ph => pm => cf_tr0(b, step, kernel.Step{hk, hl}, q,
                                                hit_step_eq(hk, hl, step, ph),
                                                dextE(kernel.N{hk, hl, hx, ha, hkids}, kernel.ws.insert(kernel.N{hk, hl, hx, ha, hkids}, al, c), kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), q, pm)),
                             pm => cfEi(tl, s, al, c, b, q,
                                       and_r(kernel.is_KE(hkids) && kernel.wf(hkids) && kernel.is_KE(tl), kernel.wf(tl), pwf), pm),
                            h)
                case Con{+r0, +rt}:
                  cfK.deepE(hk, hl, hx, ha, hkids, step, r0, rt, kernel.InsertAfter{al, c}, b, q,
                            kernel.step_raw_eq(hk, hl, step), {==},
                            kernel.node_at(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt),
                            tl, kernel.ws(tl, s, kernel.InsertAfter{al, c}), kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, kernel.InsertAfter{al, c}),
                            {kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool},
                            ph => pm => cf_tr(b, step, kernel.Step{hk, hl}, r0 <> rt, q,
                                              hit_step_eq(hk, hl, step, ph),
                                              cfEi(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, al, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), q,
                                                   and_l(kernel.is_KE(hkids) && kernel.wf(hkids), kernel.is_KE(tl), and_l(kernel.is_KE(hkids) && kernel.wf(hkids) && kernel.is_KE(tl), kernel.wf(tl), pwf)), pm)),
                            pm => cfEi(tl, s, al, c, b, q,
                                       and_r(kernel.is_KE(hkids) && kernel.wf(hkids) && kernel.is_KE(tl), kernel.wf(tl), pwf), pm),
                            h)
        case kernel.K{+kh2, +kt2}:
          absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}, ft_empty(pwf))
        case kernel.E{}:
          absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}, ft_empty(pwf))

def Laws.confined_replace_positional(t, s, c, q, pwf, puw, h):
  cfE(t, s, kernel.Replace{c}, Nil{}, q, pwf, h)

def Laws.confined_remove_positional(t, s, q, pwf, puw, h):
  cfE(t, s, kernel.Remove{}, Nil{}, q, pwf, h)

def Laws.confined_insert_positional(t, s, al, c, q, pwf, puw, h):
  cfEi(t, s, al, c, Nil{}, q, pwf, h)

# ===========================================================================
# Content-sensitive partition conservation: membership iff + disjointness.
# Bucket lemmas: cov-membership => in source and covered; un-membership =>
# in source and not covered.
# ===========================================================================





# covered_by respects path equality
def covered_by_resp(+q: kernel.Path(), +hd: kernel.Path(), +al: +List<kernel.Path>(),
                    +hit: Bool, +pe: {kernel.path_eq(q, hd) == True{} : Bool},
                    +phit: {kernel.covered_by(hd, al) == hit : Bool})
                 -> {kernel.covered_by(q, al) == hit : Bool}:
  %Equal.sym(kernel.Path(), q, hd, path_eq_eq(q, hd, pe)) : {kernel.covered_by(_, al) == hit : Bool}
  phit





def mem_cov_in.step(+hit: Bool, +q: kernel.Path(), +hd: kernel.Path(), +t: +List<kernel.Path()>, +al: +List<kernel.Path()>,
                    +r: kernel.PathPair,
                    +phit: {kernel.covered_by(hd, al) == hit : Bool},
                    ih: {kernel.mem_path(q, kernel.ppart.cov(r)) == True{} : Bool} -> {kernel.mem_path(q, t) == True{} : Bool},
                    +h: {kernel.mem_path(q, kernel.ppart.cov(kernel.partition.put(hit, hd, r))) == True{} : Bool})
                 -> {kernel.mem_path(q, hd <> t) == True{} : Bool}:
  match hit:
    case True{}:
      match r:
        case kernel.PP{+cov_t, +un_t}:
              or_elim({kernel.mem_path(q, hd <> t) == True{} : Bool},
                      kernel.path_eq(q, hd), kernel.mem_path(q, cov_t), h,
                      pl => or_self_l(kernel.path_eq(q, hd), kernel.mem_path(q, t), pl),
                      pr => or_self_r(kernel.path_eq(q, hd), kernel.mem_path(q, t), ih(pr)))
        
    case False{}:
      match r:
        case kernel.PP{+cov_t, +un_t}:
              or_self_r(kernel.path_eq(q, hd), kernel.mem_path(q, t), ih(h))
def mem_cov_in(+q: kernel.Path(), +xs: +List<kernel.Path()>, +al: +List<kernel.Path()>,
               +h: {kernel.mem_path(q, kernel.ppart.cov(kernel.partition(xs, al))) == True{} : Bool})
            -> {kernel.mem_path(q, xs) == True{} : Bool}:
  match xs:
    case Nil{}:
      absurd({kernel.mem_path(q, xs) == True{} : Bool}, ft_empty(h))
    case Con{+hd, +t}:
      mem_cov_in.step(kernel.covered_by(hd, al), q, hd, t, al,
                      kernel.partition(t, al),
                      {==}, pm => mem_cov_in(q, t, al, pm), h)

def mem_un_in.step(+hit: Bool, +q: kernel.Path(), +hd: kernel.Path(), +t: +List<kernel.Path()>, +al: +List<kernel.Path()>,
                    +r: kernel.PathPair,
                    +phit: {kernel.covered_by(hd, al) == hit : Bool},
                    ih: {kernel.mem_path(q, kernel.ppart.un(r)) == True{} : Bool} -> {kernel.mem_path(q, t) == True{} : Bool},
                    +h: {kernel.mem_path(q, kernel.ppart.un(kernel.partition.put(hit, hd, r))) == True{} : Bool})
                 -> {kernel.mem_path(q, hd <> t) == True{} : Bool}:
  match hit:
    case True{}:
      match r:
        case kernel.PP{+cov_t, +un_t}:
              or_self_r(kernel.path_eq(q, hd), kernel.mem_path(q, t), ih(h))
        
    case False{}:
      match r:
        case kernel.PP{+cov_t, +un_t}:
              or_elim({kernel.mem_path(q, hd <> t) == True{} : Bool},
                      kernel.path_eq(q, hd), kernel.mem_path(q, un_t), h,
                      pl => or_self_l(kernel.path_eq(q, hd), kernel.mem_path(q, t), pl),
                      pr => or_self_r(kernel.path_eq(q, hd), kernel.mem_path(q, t), ih(pr)))
def mem_un_in(+q: kernel.Path(), +xs: +List<kernel.Path()>, +al: +List<kernel.Path()>,
              +h: {kernel.mem_path(q, kernel.ppart.un(kernel.partition(xs, al))) == True{} : Bool})
           -> {kernel.mem_path(q, xs) == True{} : Bool}:
  match xs:
    case Nil{}:
      absurd({kernel.mem_path(q, xs) == True{} : Bool}, ft_empty(h))
    case Con{+hd, +t}:
      mem_un_in.step(kernel.covered_by(hd, al), q, hd, t, al,
                     kernel.partition(t, al),
                     {==}, pm => mem_un_in(q, t, al, pm), h)

def mem_cov_cov.step(+hit: Bool, +q: kernel.Path(), +hd: kernel.Path(), +t: +List<kernel.Path()>, +al: +List<kernel.Path()>,
                    +r: kernel.PathPair,
                    +phit: {kernel.covered_by(hd, al) == hit : Bool},
                    ih: {kernel.mem_path(q, kernel.ppart.cov(r)) == True{} : Bool} -> {kernel.covered_by(q, al) == True{} : Bool},
                    +h: {kernel.mem_path(q, kernel.ppart.cov(kernel.partition.put(hit, hd, r))) == True{} : Bool})
                 -> {kernel.covered_by(q, al) == True{} : Bool}:
  match hit:
    case True{}:
      match r:
        case kernel.PP{+cov_t, +un_t}:
              or_elim({kernel.covered_by(q, al) == True{} : Bool},
                      kernel.path_eq(q, hd), kernel.mem_path(q, cov_t), h,
                      pl => covered_by_resp(q, hd, al, True{}, pl, phit),
                      pr => ih(pr))
        
    case False{}:
      match r:
        case kernel.PP{+cov_t, +un_t}:
              ih(h)
def mem_cov_cov(+q: kernel.Path(), +xs: +List<kernel.Path()>, +al: +List<kernel.Path()>,
                +h: {kernel.mem_path(q, kernel.ppart.cov(kernel.partition(xs, al))) == True{} : Bool})
             -> {kernel.covered_by(q, al) == True{} : Bool}:
  match xs:
    case Nil{}:
      absurd({kernel.covered_by(q, al) == True{} : Bool}, ft_empty(h))
    case Con{+hd, +t}:
      mem_cov_cov.step(kernel.covered_by(hd, al), q, hd, t, al,
                       kernel.partition(t, al),
                       {==}, pm => mem_cov_cov(q, t, al, pm), h)

def mem_un_nocov.step(+hit: Bool, +q: kernel.Path(), +hd: kernel.Path(), +t: +List<kernel.Path()>, +al: +List<kernel.Path()>,
                    +r: kernel.PathPair,
                    +phit: {kernel.covered_by(hd, al) == hit : Bool},
                    ih: {kernel.mem_path(q, kernel.ppart.un(r)) == True{} : Bool} -> {kernel.covered_by(q, al) == False{} : Bool},
                    +h: {kernel.mem_path(q, kernel.ppart.un(kernel.partition.put(hit, hd, r))) == True{} : Bool})
                 -> {kernel.covered_by(q, al) == False{} : Bool}:
  match hit:
    case True{}:
      match r:
        case kernel.PP{+cov_t, +un_t}:
              ih(h)
        
    case False{}:
      match r:
        case kernel.PP{+cov_t, +un_t}:
              or_elim({kernel.covered_by(q, al) == False{} : Bool},
                      kernel.path_eq(q, hd), kernel.mem_path(q, un_t), h,
                      pl => covered_by_resp(q, hd, al, False{}, pl, phit),
                      pr => ih(pr))
def mem_un_nocov(+q: kernel.Path(), +xs: +List<kernel.Path()>, +al: +List<kernel.Path()>,
                 +h: {kernel.mem_path(q, kernel.ppart.un(kernel.partition(xs, al))) == True{} : Bool})
              -> {kernel.covered_by(q, al) == False{} : Bool}:
  match xs:
    case Nil{}:
      absurd({kernel.covered_by(q, al) == False{} : Bool}, ft_empty(h))
    case Con{+hd, +t}:
      mem_un_nocov.step(kernel.covered_by(hd, al), q, hd, t, al,
                        kernel.partition(t, al),
                        {==}, pm => mem_un_nocov(q, t, al, pm), h)



def eq_of_iff(+a: Bool, +b: Bool, f: {a == True{} : Bool} -> {b == True{} : Bool}, g: {b == True{} : Bool} -> {a == True{} : Bool}) -> {a == b : Bool}:
  match a:
    case True{}:
      match b:
        case True{}:
          {==}
        case False{}:
          absurd({a == b : Bool}, ft_empty(f({==})))
    case False{}:
      match b:
        case True{}:
          absurd({a == b : Bool}, ft_empty(g({==})))
        case False{}:
          {==}

def pmt.fwd.step(+hit: Bool, +q: kernel.Path(), +hd: kernel.Path(), +al: +List<kernel.Path()>, +r: kernel.PathPair,
                 +t: +List<kernel.Path()>,
                 +phit: {kernel.covered_by(hd, al) == hit : Bool},
                 ih: {kernel.mem_path(q, t) == True{} : Bool} -> {(kernel.mem_path(q, kernel.ppart.cov(r)) || kernel.mem_path(q, kernel.ppart.un(r))) == True{} : Bool},
                 +h: {kernel.mem_path(q, hd <> t) == True{} : Bool})
              -> {(kernel.mem_path(q, kernel.ppart.cov(kernel.partition.put(hit, hd, r))) || kernel.mem_path(q, kernel.ppart.un(kernel.partition.put(hit, hd, r)))) == True{} : Bool}:
  match hit:
    case True{}:
      match r:
        case kernel.PP{+cov_t, +un_t}:
          or_elim({(kernel.mem_path(q, hd <> cov_t) || kernel.mem_path(q, un_t)) == True{} : Bool},
                  kernel.path_eq(q, hd), kernel.mem_path(q, t), h,
                  pl => or_self_l(kernel.mem_path(q, hd <> cov_t), kernel.mem_path(q, un_t),
                                  or_self_l(kernel.path_eq(q, hd), kernel.mem_path(q, cov_t), pl)),
                  pr => or_elim({(kernel.mem_path(q, hd <> cov_t) || kernel.mem_path(q, un_t)) == True{} : Bool},
                                kernel.mem_path(q, cov_t), kernel.mem_path(q, un_t), ih(pr),
                                p1 => or_self_l(kernel.mem_path(q, hd <> cov_t), kernel.mem_path(q, un_t),
                                                or_self_r(kernel.path_eq(q, hd), kernel.mem_path(q, cov_t), p1)),
                                p2 => or_self_r(kernel.mem_path(q, hd <> cov_t), kernel.mem_path(q, un_t), p2)))
    case False{}:
      match r:
        case kernel.PP{+cov_t, +un_t}:
          or_elim({(kernel.mem_path(q, cov_t) || kernel.mem_path(q, hd <> un_t)) == True{} : Bool},
                  kernel.path_eq(q, hd), kernel.mem_path(q, t), h,
                  pl => or_self_r(kernel.mem_path(q, cov_t), kernel.mem_path(q, hd <> un_t),
                                  or_self_l(kernel.path_eq(q, hd), kernel.mem_path(q, un_t), pl)),
                  pr => or_elim({(kernel.mem_path(q, cov_t) || kernel.mem_path(q, hd <> un_t)) == True{} : Bool},
                                kernel.mem_path(q, cov_t), kernel.mem_path(q, un_t), ih(pr),
                                p1 => or_self_l(kernel.mem_path(q, cov_t), kernel.mem_path(q, hd <> un_t), p1),
                                p2 => or_self_r(kernel.mem_path(q, cov_t), kernel.mem_path(q, hd <> un_t),
                                                or_self_r(kernel.path_eq(q, hd), kernel.mem_path(q, un_t), p2))))

def pmt.fwd(+q: kernel.Path(), +ps: +List<kernel.Path()>, +al: +List<kernel.Path()>,
            +h: {kernel.mem_path(q, ps) == True{} : Bool})
         -> {(kernel.mem_path(q, kernel.ppart.cov(kernel.partition(ps, al))) || kernel.mem_path(q, kernel.ppart.un(kernel.partition(ps, al)))) == True{} : Bool}:
  match ps:
    case Nil{}:
      absurd({(kernel.mem_path(q, kernel.ppart.cov(kernel.partition(ps, al))) || kernel.mem_path(q, kernel.ppart.un(kernel.partition(ps, al)))) == True{} : Bool}, ft_empty(h))
    case Con{+hd, +t}:
      pmt.fwd.step(kernel.covered_by(hd, al), q, hd, al, kernel.partition(t, al), t,
                   {==}, pm => pmt.fwd(q, t, al, pm), h)

def pmt.bwd.step(+hit: Bool, +q: kernel.Path(), +hd: kernel.Path(), +al: +List<kernel.Path()>, +r: kernel.PathPair,
                 +t: +List<kernel.Path()>,
                 ih1: {(kernel.mem_path(q, kernel.ppart.cov(r)) || kernel.mem_path(q, kernel.ppart.un(r))) == True{} : Bool} -> {kernel.mem_path(q, t) == True{} : Bool},
                 ih2: {(kernel.mem_path(q, kernel.ppart.cov(r)) || kernel.mem_path(q, kernel.ppart.un(r))) == True{} : Bool} -> {kernel.mem_path(q, t) == True{} : Bool},
                 +h: {(kernel.mem_path(q, kernel.ppart.cov(kernel.partition.put(hit, hd, r))) || kernel.mem_path(q, kernel.ppart.un(kernel.partition.put(hit, hd, r)))) == True{} : Bool})
              -> {kernel.mem_path(q, hd <> t) == True{} : Bool}:
  match hit:
    case True{}:
      match r:
        case kernel.PP{+cov_t, +un_t}:
          or_elim({kernel.mem_path(q, hd <> t) == True{} : Bool},
                  kernel.mem_path(q, hd <> cov_t), kernel.mem_path(q, un_t), h,
                  pl => or_elim({kernel.mem_path(q, hd <> t) == True{} : Bool},
                                kernel.path_eq(q, hd), kernel.mem_path(q, cov_t), pl,
                                p1 => or_self_l(kernel.path_eq(q, hd), kernel.mem_path(q, t), p1),
                                p2 => or_self_r(kernel.path_eq(q, hd), kernel.mem_path(q, t),
                                                ih1(or_self_l(kernel.mem_path(q, cov_t), kernel.mem_path(q, un_t), p2)))),
                  pr => or_self_r(kernel.path_eq(q, hd), kernel.mem_path(q, t),
                                  ih2(or_self_r(kernel.mem_path(q, cov_t), kernel.mem_path(q, un_t), pr))))
    case False{}:
      match r:
        case kernel.PP{+cov_t, +un_t}:
          or_elim({kernel.mem_path(q, hd <> t) == True{} : Bool},
                  kernel.mem_path(q, cov_t), kernel.mem_path(q, hd <> un_t), h,
                  pl => or_self_r(kernel.path_eq(q, hd), kernel.mem_path(q, t),
                                  ih1(or_self_l(kernel.mem_path(q, cov_t), kernel.mem_path(q, un_t), pl))),
                  pr => or_elim({kernel.mem_path(q, hd <> t) == True{} : Bool},
                                kernel.path_eq(q, hd), kernel.mem_path(q, un_t), pr,
                                p1 => or_self_l(kernel.path_eq(q, hd), kernel.mem_path(q, t), p1),
                                p2 => or_self_r(kernel.path_eq(q, hd), kernel.mem_path(q, t),
                                                ih2(or_self_r(kernel.mem_path(q, cov_t), kernel.mem_path(q, un_t), p2)))))

def pmt.bwd(+q: kernel.Path(), +ps: +List<kernel.Path()>, +al: +List<kernel.Path()>,
            +h: {(kernel.mem_path(q, kernel.ppart.cov(kernel.partition(ps, al))) || kernel.mem_path(q, kernel.ppart.un(kernel.partition(ps, al)))) == True{} : Bool})
         -> {kernel.mem_path(q, ps) == True{} : Bool}:
  match ps:
    case Nil{}:
      or_elim({kernel.mem_path(q, ps) == True{} : Bool},
              kernel.mem_path(q, kernel.ppart.cov(kernel.partition(ps, al))), kernel.mem_path(q, kernel.ppart.un(kernel.partition(ps, al))), h,
              pl => absurd({kernel.mem_path(q, ps) == True{} : Bool}, ft_empty(pl)),
              pr => absurd({kernel.mem_path(q, ps) == True{} : Bool}, ft_empty(pr)))
    case Con{+hd, +t}:
      pmt.bwd.step(kernel.covered_by(hd, al), q, hd, al, kernel.partition(t, al), t,
                   pm => pmt.bwd(q, t, al, pm), pm => pmt.bwd(q, t, al, pm), h)

def Laws.partition_member_total(ps, al, q):
  eq_of_iff(kernel.mem_path(q, ps),
            (kernel.mem_path(q, kernel.ppart.cov(kernel.partition(ps, al))) || kernel.mem_path(q, kernel.ppart.un(kernel.partition(ps, al)))),
            h => pmt.fwd(q, ps, al, h), h => pmt.bwd(q, ps, al, h))

def pdj.go(+q: kernel.Path(), +ps: +List<kernel.Path()>, +al: +List<kernel.Path()>,
           +x: Bool,
           +px: {(kernel.mem_path(q, kernel.ppart.cov(kernel.partition(ps, al))) && kernel.mem_path(q, kernel.ppart.un(kernel.partition(ps, al)))) == x : Bool})
        -> {x == False{} : Bool}:
  match x:
    case False{}:
      {==}
    case True{}:
      absurd({x == False{} : Bool},
            ft_empty(Equal.trans(Bool, False{}, kernel.covered_by(q, al), True{},
                                 Equal.sym(Bool, kernel.covered_by(q, al), False{},
                                           mem_un_nocov(q, ps, al, and_r(kernel.mem_path(q, kernel.ppart.cov(kernel.partition(ps, al))), kernel.mem_path(q, kernel.ppart.un(kernel.partition(ps, al))), px))),
                                 mem_cov_cov(q, ps, al, and_l(kernel.mem_path(q, kernel.ppart.cov(kernel.partition(ps, al))), kernel.mem_path(q, kernel.ppart.un(kernel.partition(ps, al))), px)))))

def Laws.partition_disjoint(ps, al, q):
  pdj.go(q, ps, al,
         kernel.mem_path(q, kernel.ppart.cov(kernel.partition(ps, al))) && kernel.mem_path(q, kernel.ppart.un(kernel.partition(ps, al))),
         {==})

# ===========================================================================
# Occurrence-count partition conservation.
# plus_suc: (1 + (a + b)) == (a + (1 + b))  -- needed for the uncovered-head
# case where hd joins the unexplained bucket.
# ===========================================================================

def plus_suc(+a: Nat, +b: Nat) -> {(1n + (a + b) : Nat) == (a + (1n + b) : Nat) : Nat}:
  match a:
    case 0n:
      {==}
    case 1n+k:
      %Equal.sym(Nat, (1n + (k + b) : Nat), (k + (1n + b) : Nat), plus_suc(k, b)) : {(1n + _ : Nat) == ((1n + k) + (1n + b) : Nat) : Nat}
      {==}

# pc_head(pe, q, hd, xs) is defeq to count_path(q, hd <> xs) when
# pe = path_eq(q, hd); written through pe so match refines it.
def cps_resp(+pe: Bool, +q: kernel.Path(), +hd: kernel.Path(), +xs: +List<kernel.Path()>,
             +ppe: {kernel.path_eq(q, hd) == pe : Bool})
          -> {kernel.count_path.step(kernel.path_eq(q, hd), kernel.count_path(q, xs)) == kernel.count_path.step(pe, kernel.count_path(q, xs)) : Nat}:
  %Equal.sym(Bool, kernel.path_eq(q, hd), pe, ppe) : {kernel.count_path.step(_, kernel.count_path(q, xs)) == kernel.count_path.step(pe, kernel.count_path(q, xs)) : Nat}
  {==}

def pct.step(+hit: Bool, +pe: Bool, +q: kernel.Path(), +hd: kernel.Path(),
             +t: +List<kernel.Path()>, +al: +List<kernel.Path()>, +r: kernel.PathPair,
             +phit: {kernel.covered_by(hd, al) == hit : Bool},
             +ppe: {kernel.path_eq(q, hd) == pe : Bool},
             +ih: {kernel.count_path(q, t) == (kernel.count_path(q, kernel.ppart.cov(r)) + kernel.count_path(q, kernel.ppart.un(r)) : Nat) : Nat})
          -> {kernel.count_path.step(pe, kernel.count_path(q, t)) == (kernel.count_path(q, kernel.ppart.cov(kernel.partition.put(hit, hd, r))) + kernel.count_path(q, kernel.ppart.un(kernel.partition.put(hit, hd, r))) : Nat) : Nat}:
  match hit:
    case True{}:
      match pe:
        case True{}:
          match r:
            case kernel.PP{+cov_t, +un_t}:
              Equal.trans(Nat, kernel.count_path.step(pe, kernel.count_path(q, t)), Nat.add(kernel.count_path.step(pe, kernel.count_path(q, cov_t)), kernel.count_path(q, un_t)), Nat.add(kernel.count_path.step(kernel.path_eq(q, hd), kernel.count_path(q, cov_t)), kernel.count_path(q, un_t)), (%Equal.sym(Nat, kernel.count_path(q, t), (kernel.count_path(q, cov_t) + kernel.count_path(q, un_t) : Nat), ih) : {(1n + _ : Nat) == ((1n + kernel.count_path(q, cov_t)) + kernel.count_path(q, un_t) : Nat) : Nat} {==}), (%Equal.sym(Nat, kernel.count_path.step(kernel.path_eq(q, hd), kernel.count_path(q, cov_t)), kernel.count_path.step(pe, kernel.count_path(q, cov_t)), cps_resp(pe, q, hd, cov_t, ppe)) : {Nat.add(kernel.count_path.step(pe, kernel.count_path(q, cov_t)), kernel.count_path(q, un_t)) == Nat.add(_, kernel.count_path(q, un_t)) : Nat} {==}))
        case False{}:
          match r:
            case kernel.PP{+cov_t, +un_t}:
              Equal.trans(Nat, kernel.count_path.step(pe, kernel.count_path(q, t)), Nat.add(kernel.count_path.step(pe, kernel.count_path(q, cov_t)), kernel.count_path(q, un_t)), Nat.add(kernel.count_path.step(kernel.path_eq(q, hd), kernel.count_path(q, cov_t)), kernel.count_path(q, un_t)), ih, (%Equal.sym(Nat, kernel.count_path.step(kernel.path_eq(q, hd), kernel.count_path(q, cov_t)), kernel.count_path.step(pe, kernel.count_path(q, cov_t)), cps_resp(pe, q, hd, cov_t, ppe)) : {Nat.add(kernel.count_path.step(pe, kernel.count_path(q, cov_t)), kernel.count_path(q, un_t)) == Nat.add(_, kernel.count_path(q, un_t)) : Nat} {==}))
    case False{}:
      match pe:
        case True{}:
          match r:
            case kernel.PP{+cov_t, +un_t}:
              Equal.trans(Nat, kernel.count_path.step(pe, kernel.count_path(q, t)), Nat.add(kernel.count_path(q, cov_t), kernel.count_path.step(pe, kernel.count_path(q, un_t))), Nat.add(kernel.count_path(q, cov_t), kernel.count_path.step(kernel.path_eq(q, hd), kernel.count_path(q, un_t))), (%Equal.sym(Nat, kernel.count_path(q, t), (kernel.count_path(q, cov_t) + kernel.count_path(q, un_t) : Nat), ih) : {(1n + _ : Nat) == (kernel.count_path(q, cov_t) + (1n + kernel.count_path(q, un_t)) : Nat) : Nat} plus_suc(kernel.count_path(q, cov_t), kernel.count_path(q, un_t))), (%Equal.sym(Nat, kernel.count_path.step(kernel.path_eq(q, hd), kernel.count_path(q, un_t)), kernel.count_path.step(pe, kernel.count_path(q, un_t)), cps_resp(pe, q, hd, un_t, ppe)) : {Nat.add(kernel.count_path(q, cov_t), kernel.count_path.step(pe, kernel.count_path(q, un_t))) == Nat.add(kernel.count_path(q, cov_t), _) : Nat} {==}))
        case False{}:
          match r:
            case kernel.PP{+cov_t, +un_t}:
              Equal.trans(Nat, kernel.count_path.step(pe, kernel.count_path(q, t)), Nat.add(kernel.count_path(q, cov_t), kernel.count_path.step(pe, kernel.count_path(q, un_t))), Nat.add(kernel.count_path(q, cov_t), kernel.count_path.step(kernel.path_eq(q, hd), kernel.count_path(q, un_t))), ih, (%Equal.sym(Nat, kernel.count_path.step(kernel.path_eq(q, hd), kernel.count_path(q, un_t)), kernel.count_path.step(pe, kernel.count_path(q, un_t)), cps_resp(pe, q, hd, un_t, ppe)) : {Nat.add(kernel.count_path(q, cov_t), kernel.count_path.step(pe, kernel.count_path(q, un_t))) == Nat.add(kernel.count_path(q, cov_t), _) : Nat} {==}))

def Laws.partition_count_total(ps, al, q):
  match ps:
    case Nil{}:
      {==}
    case Con{+hd, +t}:
      pct.step(kernel.covered_by(hd, al), kernel.path_eq(q, hd), q, hd, t, al,
               kernel.partition(t, al), {==}, {==}, Laws.partition_count_total(t, al, q))

# ===========================================================================
# Content-sensitive replay: accumulator-reversal correctness.
# ===========================================================================

def rac.step(+o: kernel.WriteResult, +t: kernel.Tree, +d: kernel.Path(), +e: kernel.Edit,
             +rest: +List<kernel.ROp>, +acc: +List<kernel.WriteResult>,
             ih: {kernel.replay.go(rest, kernel.wres.next_tree(t, o), o <> acc) == kernel.ROut{kernel.rfinal(rest, kernel.wres.next_tree(t, o)), List.reverse.go(&2, kernel.WriteResult, o <> acc, kernel.apply_seq(rest, kernel.wres.next_tree(t, o)))} : kernel.ReplayOut})
          -> {kernel.replay.out(o, t, u => kernel.replay.go(rest, u, o <> acc)) == kernel.ROut{kernel.rfinal_o(o, t, rest), List.reverse.go(&2, kernel.WriteResult, acc, kernel.apply_seq_o(o, t, rest))} : kernel.ReplayOut}:
  match o:
    case kernel.Written{+after, +b, +l, +ob, +cv, +un, +bl}:
      ih
    case kernel.Missing{+d2}:
      ih
    case kernel.Ambiguous{+d2}:
      ih
    case kernel.Rejected{+d2}:
      ih

def rac(ops: +List<kernel.ROp>, +t: kernel.Tree, +acc: +List<kernel.WriteResult>)
     -> {kernel.replay.go(ops, t, acc) == kernel.ROut{kernel.rfinal(ops, t), List.reverse.go(&2, kernel.WriteResult, acc, kernel.apply_seq(ops, t))} : kernel.ReplayOut}:
  match ops:
    case Nil{}:
      {==}
    case Con{+op, +rest}:
      match op:
        case kernel.ROp{+d, +e}:
          rac.step(kernel.apply_edit(t, d, e), t, d, e, rest, acc,
                   rac(rest, kernel.wres.next_tree(t, kernel.apply_edit(t, d, e)), kernel.apply_edit(t, d, e) <> acc))

def Laws.replay_results_content(t, ops):
  %Equal.sym(kernel.ReplayOut, kernel.replay.go(ops, t, Nil{}), kernel.ROut{kernel.rfinal(ops, t), kernel.apply_seq(ops, t)}, rac(ops, t, Nil{}))
  : {kernel.rout.results(_) == kernel.apply_seq(ops, t) : +List<kernel.WriteResult>}
  {==}

def Laws.replay_tree_content(t, ops):
  %Equal.sym(kernel.ReplayOut, kernel.replay.go(ops, t, Nil{}), kernel.ROut{kernel.rfinal(ops, t), kernel.apply_seq(ops, t)}, rac(ops, t, Nil{}))
  : {kernel.rout.tree(_) == kernel.rfinal(ops, t) : kernel.Tree}
  {==}
# ---------------------------------------------------------------------------
# Encoding-boundary arithmetic — Nat lemmas for the Lbl class laws.
# ---------------------------------------------------------------------------

def nat_add_assoc(+a: Nat, +b: Nat, +c: Nat) -> {Nat.add(Nat.add(a, b), c) == Nat.add(a, Nat.add(b, c)) : Nat}:
  match a:
    case 0n:
      {==}
    case 1n+p:
      Equal.cong(Nat, Nat, u => (1n + u : Nat), Nat.add(Nat.add(p, b), c), Nat.add(p, Nat.add(b, c)), nat_add_assoc(p, b, c))

def add_swap(+a: Nat, +b: Nat, +c: Nat) -> {Nat.add(a, Nat.add(b, c)) == Nat.add(b, Nat.add(a, c)) : Nat}:
  Equal.trans(Nat, Nat.add(a, Nat.add(b, c)), Nat.add(Nat.add(a, b), c), Nat.add(b, Nat.add(a, c)),
              Equal.sym(Nat, Nat.add(Nat.add(a, b), c), Nat.add(a, Nat.add(b, c)), nat_add_assoc(a, b, c)),
              Equal.trans(Nat, Nat.add(Nat.add(a, b), c), Nat.add(Nat.add(b, a), c), Nat.add(b, Nat.add(a, c)),
                          Equal.cong(Nat, Nat, u => Nat.add(u, c), Nat.add(a, b), Nat.add(b, a), nat_add_comm(a, b)),
                          nat_add_assoc(b, a, c)))

def mul_succ(+a: Nat, +p: Nat) -> {Nat.mul(a, Nat.add(1n, p)) == Nat.add(a, Nat.mul(a, p)) : Nat}:
  match a:
    case 0n:
      {==}
    case 1n+q:
      Equal.cong(Nat, Nat, u => Nat.add(1n, u),
                 Nat.add(p, Nat.mul(q, Nat.add(1n, p))),
                 Nat.add(q, Nat.add(p, Nat.mul(q, p))),
                 Equal.trans(Nat, Nat.add(p, Nat.mul(q, Nat.add(1n, p))), Nat.add(p, Nat.add(q, Nat.mul(q, p))), Nat.add(q, Nat.add(p, Nat.mul(q, p))),
                             Equal.cong(Nat, Nat, u => Nat.add(p, u), Nat.mul(q, Nat.add(1n, p)), Nat.add(q, Nat.mul(q, p)), mul_succ(q, p)),
                             add_swap(p, q, Nat.mul(q, p))))

def nat_sub_0(+a: Nat) -> {Nat.sub(a, 0n) == a : Nat}:
  match a:
    case 0n:
      {==}
    case 1n+p:
      {==}

def sub_add_r(+a: Nat, +b: Nat) -> {Nat.sub(Nat.add(a, b), b) == a : Nat}:
  match b:
    case 0n:
      Equal.trans(Nat, Nat.sub(Nat.add(a, 0n), 0n), Nat.sub(a, 0n), a,
                  Equal.cong(Nat, Nat, u => Nat.sub(u, 0n), Nat.add(a, 0n), a, nat_add_0(a)),
                  nat_sub_0(a))
    case 1n+bp:
      Equal.trans(Nat, Nat.sub(Nat.add(a, Nat.add(1n, bp)), Nat.add(1n, bp)), Nat.sub(Nat.add(a, bp), bp), a,
                  Equal.cong(Nat, Nat, u => Nat.sub(u, Nat.add(1n, bp)), Nat.add(a, Nat.add(1n, bp)), Nat.add(1n, Nat.add(a, bp)), nat_add_succ_r(a, bp)),
                  sub_add_r(a, bp))

def le_succ(+a: Nat, +b: Nat,
            h: {Nat.is_le(a, b) == True{} : Bool}) -> {Nat.is_le(a, Nat.add(1n, b)) == True{} : Bool}:
  match a b:
    case 0n _:
      {==}
    case 1n+ap 0n:
      absurd({Nat.is_le(a, Nat.add(1n, b)) == True{} : Bool}, ft_empty(h))
    case 1n+ap 1n+bp:
      le_succ(ap, bp, h)

def le_add_r(+m: Nat, +r: Nat) -> {Nat.is_le(r, Nat.add(m, r)) == True{} : Bool}:
  match m:
    case 0n:
      nat_le_refl(r)
    case 1n+mp:
      le_succ(r, Nat.add(mp, r), le_add_r(mp, r))

def le_of_add_eq(+m: Nat, +r: Nat, h: {Nat.add(m, r) == 9n : Nat}) -> {Nat.is_le(r, 9n) == True{} : Bool}:
  %h : {Nat.is_le(r, _) == True{} : Bool}
  le_add_r(m, r)

def eq_le_succ(+b: Nat, +x: Nat, +Y: Nat,
               h: {Nat.is_le(x, b) == True{} : Bool}) -> {Nat.is_eq(x, Nat.add(Nat.add(1n, b), Y)) == False{} : Bool}:
  match b x:
    case 0n 0n:
      {==}
    case 0n 1n+xp:
      absurd({Nat.is_eq(x, Nat.add(Nat.add(1n, b), Y)) == False{} : Bool}, ft_empty(h))
    case 1n+bp 0n:
      {==}
    case 1n+bp 1n+xp:
      eq_le_succ(bp, xp, Y, h)

def eq_succ_le(+b: Nat, +x: Nat, +Y: Nat,
               h: {Nat.is_le(x, b) == True{} : Bool}) -> {Nat.is_eq(Nat.add(Nat.add(1n, b), Y), x) == False{} : Bool}:
  match b x:
    case 0n 0n:
      {==}
    case 0n 1n+xp:
      absurd({Nat.is_eq(Nat.add(Nat.add(1n, b), Y), x) == False{} : Bool}, ft_empty(h))
    case 1n+bp 0n:
      {==}
    case 1n+bp 1n+xp:
      eq_succ_le(bp, xp, Y, h)

def bool_iff(x: Bool, y: Bool,
             f: {x == True{} : Bool} -> {y == True{} : Bool},
             g: {y == True{} : Bool} -> {x == True{} : Bool}) -> {x == y : Bool}:
  match x:
    case True{}:
      Equal.sym(Bool, y, True{}, f({==}))
    case False{}:
      match y:
        case True{}:
          absurd({x == y : Bool}, ft_empty(g({==})))
        case False{}:
          {==}

def nat_eq_is_eq(+a: Nat, +b: Nat, h: {a == b : Nat}) -> {Nat.is_eq(a, b) == True{} : Bool}:
  %h : {Nat.is_eq(a, _) == True{} : Bool}
  nat_is_eq_refl(a)

def tf_empty(h: {True{} == False{} : Bool}) -> Empty:
  ft_empty(Equal.sym(Bool, True{}, False{}, h))

def and_false_l(+a: Bool, +b: Bool, h: {a == False{} : Bool}) -> {(a && b) == False{} : Bool}:
  match a:
    case True{}:
      absurd({(a && b) == False{} : Bool}, tf_empty(h))
    case False{}:
      {==}

def and_false_r(+a: Bool, +b: Bool, h: {b == False{} : Bool}) -> {(a && b) == False{} : Bool}:
  match a b:
    case True{} True{}:
      absurd({(a && b) == False{} : Bool}, tf_empty(h))
    case True{} False{}:
      {==}
    case False{} _:
      {==}

def add_one(+a: Nat) -> {Nat.add(a, 1n) == Nat.add(1n, a) : Nat}:
  Equal.trans(Nat, Nat.add(a, 1n), Nat.add(1n, Nat.add(a, 0n)), Nat.add(1n, a),
              nat_add_succ_r(a, 0n),
              Equal.cong(Nat, Nat, u => Nat.add(1n, u), Nat.add(a, 0n), a, nat_add_0(a)))

# ---------------------------------------------------------------------------
# divmod/10 arithmetic: the machine-checked basis for norm(enc(l)).
# ---------------------------------------------------------------------------

def dm_go_small(+n: Nat, +m: Nat, +d: Nat, +r: Nat,
                h: {Nat.is_le(n, m) == True{} : Bool}) -> {Nat.divmod.go(n, m, d, r) == (d, Nat.add(n, r)) : Nat & Nat}:
  match n m:
    case 0n _:
      {==}
    case 1n+np 0n:
      absurd({Nat.divmod.go(n, m, d, r) == (d, Nat.add(n, r)) : Nat & Nat}, ft_empty(h))
    case 1n+np 1n+mp:
      Equal.trans(Nat & Nat, Nat.divmod.go(Nat.add(1n, np), Nat.add(1n, mp), d, r), Nat.divmod.go(np, mp, d, Nat.add(1n, r)), (d, Nat.add(Nat.add(1n, np), r)),
                  {==},
                  Equal.trans(Nat & Nat, Nat.divmod.go(np, mp, d, Nat.add(1n, r)), (d, Nat.add(np, Nat.add(1n, r))), (d, Nat.add(Nat.add(1n, np), r)),
                              dm_go_small(np, mp, d, Nat.add(1n, r), h),
                              Equal.cong(Nat, Nat & Nat, u => (d, u), Nat.add(np, Nat.add(1n, r)), Nat.add(Nat.add(1n, np), r),
                                         Equal.trans(Nat, Nat.add(np, Nat.add(1n, r)), Nat.add(1n, Nat.add(np, r)), Nat.add(Nat.add(1n, np), r),
                                                     nat_add_succ_r(np, r), {==}))))

# Phase A: m+1 steps of go cycle the counter m to 0 and reset it to r+m.
def goA(+n: Nat, +m: Nat, +d: Nat, +r: Nat) -> {Nat.divmod.go(Nat.add(n, Nat.add(1n, m)), m, d, r) == Nat.divmod.go(n, Nat.add(r, m), Nat.add(d, 1n), 0n) : Nat & Nat}:
  match m:
    case 0n:
      Equal.trans(Nat & Nat,
                  Nat.divmod.go(Nat.add(n, 1n), 0n, d, r),
                  Nat.divmod.go(n, r, Nat.add(1n, d), 0n),
                  Nat.divmod.go(n, Nat.add(r, 0n), Nat.add(d, 1n), 0n),
                  Equal.trans(Nat & Nat,
                              Nat.divmod.go(Nat.add(n, 1n), 0n, d, r),
                              Nat.divmod.go(Nat.add(1n, n), 0n, d, r),
                              Nat.divmod.go(n, r, Nat.add(1n, d), 0n),
                              Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(u, 0n, d, r), Nat.add(n, 1n), Nat.add(1n, n), add_one(n)),
                              {==}),
                  Equal.trans(Nat & Nat,
                              Nat.divmod.go(n, r, Nat.add(1n, d), 0n),
                              Nat.divmod.go(n, r, Nat.add(d, 1n), 0n),
                              Nat.divmod.go(n, Nat.add(r, 0n), Nat.add(d, 1n), 0n),
                              Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(n, r, u, 0n), Nat.add(1n, d), Nat.add(d, 1n),
                                         Equal.sym(Nat, Nat.add(d, 1n), Nat.add(1n, d), add_one(d))),
                              Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(n, u, Nat.add(d, 1n), 0n), r, Nat.add(r, 0n), Equal.sym(Nat, Nat.add(r, 0n), r, nat_add_0(r)))))
    case 1n+mp:
      Equal.trans(Nat & Nat,
                  Nat.divmod.go(Nat.add(n, Nat.add(1n, Nat.add(1n, mp))), Nat.add(1n, mp), d, r),
                  Nat.divmod.go(Nat.add(n, Nat.add(1n, mp)), mp, d, Nat.add(1n, r)),
                  Nat.divmod.go(n, Nat.add(r, Nat.add(1n, mp)), Nat.add(d, 1n), 0n),
                  Equal.trans(Nat & Nat,
                              Nat.divmod.go(Nat.add(n, Nat.add(1n, Nat.add(1n, mp))), Nat.add(1n, mp), d, r),
                              Nat.divmod.go(Nat.add(1n, Nat.add(1n, Nat.add(n, mp))), Nat.add(1n, mp), d, r),
                              Nat.divmod.go(Nat.add(n, Nat.add(1n, mp)), mp, d, Nat.add(1n, r)),
                              Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(u, Nat.add(1n, mp), d, r),
                                         Nat.add(n, Nat.add(1n, Nat.add(1n, mp))), Nat.add(1n, Nat.add(1n, Nat.add(n, mp))),
                                         Equal.trans(Nat, Nat.add(n, Nat.add(1n, Nat.add(1n, mp))), Nat.add(1n, Nat.add(n, Nat.add(1n, mp))), Nat.add(1n, Nat.add(1n, Nat.add(n, mp))),
                                                     nat_add_succ_r(n, Nat.add(1n, mp)),
                                                     Equal.cong(Nat, Nat, u => Nat.add(1n, u), Nat.add(n, Nat.add(1n, mp)), Nat.add(1n, Nat.add(n, mp)), nat_add_succ_r(n, mp)))),
                              Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(u, mp, d, Nat.add(1n, r)),
                                         Nat.add(1n, Nat.add(n, mp)), Nat.add(n, Nat.add(1n, mp)),
                                         Equal.sym(Nat, Nat.add(n, Nat.add(1n, mp)), Nat.add(1n, Nat.add(n, mp)), nat_add_succ_r(n, mp)))),
                  Equal.trans(Nat & Nat,
                              Nat.divmod.go(Nat.add(n, Nat.add(1n, mp)), mp, d, Nat.add(1n, r)),
                              Nat.divmod.go(n, Nat.add(Nat.add(1n, r), mp), Nat.add(d, 1n), 0n),
                              Nat.divmod.go(n, Nat.add(r, Nat.add(1n, mp)), Nat.add(d, 1n), 0n),
                              goA(n, mp, d, Nat.add(1n, r)),
                              Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(n, u, Nat.add(d, 1n), 0n),
                                         Nat.add(Nat.add(1n, r), mp), Nat.add(r, Nat.add(1n, mp)),
                                         Equal.trans(Nat, Nat.add(Nat.add(1n, r), mp), Nat.add(1n, Nat.add(r, mp)), Nat.add(r, Nat.add(1n, mp)),
                                                     {==}, Equal.sym(Nat, Nat.add(r, Nat.add(1n, mp)), Nat.add(1n, Nat.add(r, mp)), nat_add_succ_r(r, mp))))))

# Phase B: r further steps restore r0 + r to the remainder counter.
def goB(+n: Nat, +m0: Nat, +r0: Nat, +r: Nat, +d: Nat,
        hle: {Nat.is_le(r, m0) == True{} : Bool}) -> {Nat.divmod.go(Nat.add(n, r), m0, d, r0) == Nat.divmod.go(n, Nat.sub(m0, r), d, Nat.add(r0, r)) : Nat & Nat}:
  match m0 r:
    case 0n 0n:
      Equal.trans(Nat & Nat, Nat.divmod.go(Nat.add(n, 0n), 0n, d, r0), Nat.divmod.go(n, 0n, d, r0), Nat.divmod.go(n, Nat.sub(0n, 0n), d, Nat.add(r0, 0n)),
                  Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(u, 0n, d, r0), Nat.add(n, 0n), n, nat_add_0(n)),
                  Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(n, 0n, d, u), r0, Nat.add(r0, 0n), Equal.sym(Nat, Nat.add(r0, 0n), r0, nat_add_0(r0))))
    case 0n 1n+rp:
      absurd({Nat.divmod.go(Nat.add(n, r), m0, d, r0) == Nat.divmod.go(n, Nat.sub(m0, r), d, Nat.add(r0, r)) : Nat & Nat}, ft_empty(hle))
    case 1n+m0p 0n:
      Equal.trans(Nat & Nat, Nat.divmod.go(Nat.add(n, 0n), m0, d, r0), Nat.divmod.go(n, m0, d, r0), Nat.divmod.go(n, Nat.sub(m0, 0n), d, Nat.add(r0, 0n)),
                  Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(u, m0, d, r0), Nat.add(n, 0n), n, nat_add_0(n)),
                  Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(n, m0, d, u), r0, Nat.add(r0, 0n), Equal.sym(Nat, Nat.add(r0, 0n), r0, nat_add_0(r0))))
    case 1n+m0p 1n+rp:
      Equal.trans(Nat & Nat,
                  Nat.divmod.go(Nat.add(n, Nat.add(1n, rp)), Nat.add(1n, m0p), d, r0),
                  Nat.divmod.go(Nat.add(n, rp), m0p, d, Nat.add(1n, r0)),
                  Nat.divmod.go(n, Nat.sub(m0, r), d, Nat.add(r0, r)),
                  Equal.trans(Nat & Nat,
                              Nat.divmod.go(Nat.add(n, Nat.add(1n, rp)), Nat.add(1n, m0p), d, r0),
                              Nat.divmod.go(Nat.add(1n, Nat.add(n, rp)), Nat.add(1n, m0p), d, r0),
                              Nat.divmod.go(Nat.add(n, rp), m0p, d, Nat.add(1n, r0)),
                              Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(u, Nat.add(1n, m0p), d, r0),
                                         Nat.add(n, Nat.add(1n, rp)), Nat.add(1n, Nat.add(n, rp)), nat_add_succ_r(n, rp)),
                              {==}),
                  Equal.trans(Nat & Nat,
                              Nat.divmod.go(Nat.add(n, rp), m0p, d, Nat.add(1n, r0)),
                              Nat.divmod.go(n, Nat.sub(m0p, rp), d, Nat.add(Nat.add(1n, r0), rp)),
                              Nat.divmod.go(n, Nat.sub(m0, r), d, Nat.add(r0, r)),
                              goB(n, m0p, Nat.add(1n, r0), rp, d, hle),
                              Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(n, Nat.sub(m0, r), d, u),
                                         Nat.add(Nat.add(1n, r0), rp), Nat.add(r0, Nat.add(1n, rp)),
                                         Equal.trans(Nat, Nat.add(Nat.add(1n, r0), rp), Nat.add(1n, Nat.add(r0, rp)), Nat.add(r0, Nat.add(1n, rp)),
                                                     {==}, Equal.sym(Nat, Nat.add(r0, Nat.add(1n, rp)), Nat.add(1n, Nat.add(r0, rp)), nat_add_succ_r(r0, rp))))))

# add(m,r) == 9 reshuffles n+10 into (n+r)+(m+1) for phase A (uses h once).
def add10_arith(+n: Nat, +m: Nat, +r: Nat,
                h: {Nat.add(m, r) == 9n : Nat}) -> {Nat.add(n, 10n) == Nat.add(Nat.add(n, r), Nat.add(1n, m)) : Nat}:
  Equal.trans(Nat, Nat.add(n, 10n), Nat.add(n, Nat.add(r, Nat.add(1n, m))), Nat.add(Nat.add(n, r), Nat.add(1n, m)),
              Equal.cong(Nat, Nat, u => Nat.add(n, u), 10n, Nat.add(r, Nat.add(1n, m)),
                         Equal.sym(Nat, Nat.add(r, Nat.add(1n, m)), 10n,
                                   Equal.trans(Nat, Nat.add(r, Nat.add(1n, m)), Nat.add(1n, Nat.add(r, m)), 10n,
                                               nat_add_succ_r(r, m),
                                               Equal.cong(Nat, Nat, u => Nat.add(1n, u), Nat.add(r, m), 9n,
                                                          Equal.trans(Nat, Nat.add(r, m), Nat.add(m, r), 9n, nat_add_comm(r, m), h))))),
              Equal.sym(Nat, Nat.add(Nat.add(n, r), Nat.add(1n, m)), Nat.add(n, Nat.add(r, Nat.add(1n, m))),
                        nat_add_assoc(n, r, Nat.add(1n, m))))

# The 10-step reduction: go(n+10, m, d, r) == go(n, m, d+1, r) when the
# cycle counter is r steps from reset (m + r == 9).  Uses h once.
def go10(+n: Nat, +m: Nat, +d: Nat, +r: Nat,
         h: {Nat.add(m, r) == 9n : Nat}) -> {Nat.divmod.go(Nat.add(n, 10n), m, d, r) == Nat.divmod.go(n, m, Nat.add(d, 1n), r) : Nat & Nat}:
  Equal.trans(Nat & Nat,
              Nat.divmod.go(Nat.add(n, 10n), m, d, r),
              Nat.divmod.go(Nat.add(Nat.add(n, r), Nat.add(1n, m)), m, d, r),
              Nat.divmod.go(n, m, Nat.add(d, 1n), r),
              Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(u, m, d, r),
                         Nat.add(n, 10n), Nat.add(Nat.add(n, r), Nat.add(1n, m)), add10_arith(n, m, r, h)),
              Equal.trans(Nat & Nat,
                          Nat.divmod.go(Nat.add(Nat.add(n, r), Nat.add(1n, m)), m, d, r),
                          Nat.divmod.go(Nat.add(n, r), Nat.add(r, m), Nat.add(d, 1n), 0n),
                          Nat.divmod.go(n, m, Nat.add(d, 1n), r),
                          goA(Nat.add(n, r), m, d, r),
                          Equal.trans(Nat & Nat,
                                      Nat.divmod.go(Nat.add(n, r), Nat.add(r, m), Nat.add(d, 1n), 0n),
                                      Nat.divmod.go(Nat.add(n, r), Nat.add(m, r), Nat.add(d, 1n), 0n),
                                      Nat.divmod.go(n, m, Nat.add(d, 1n), r),
                                      Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(Nat.add(n, r), u, Nat.add(d, 1n), 0n),
                                                 Nat.add(r, m), Nat.add(m, r), nat_add_comm(r, m)),
                                      Equal.trans(Nat & Nat,
                                                  Nat.divmod.go(Nat.add(n, r), Nat.add(m, r), Nat.add(d, 1n), 0n),
                                                  Nat.divmod.go(n, Nat.sub(Nat.add(m, r), r), Nat.add(d, 1n), Nat.add(0n, r)),
                                                  Nat.divmod.go(n, m, Nat.add(d, 1n), r),
                                                  goB(n, Nat.add(m, r), 0n, r, Nat.add(d, 1n), le_add_r(m, r)),
                                                  Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(n, u, Nat.add(d, 1n), r),
                                                             Nat.sub(Nat.add(m, r), r), m, sub_add_r(m, r))))))

# divmod(10*t + o, 10) == (d + t, o) for o <= 9 — the code-plane division.
def dm10_go(+t: Nat, +o: Nat, +d: Nat,
            h: {Nat.is_le(o, 9n) == True{} : Bool}) -> {Nat.divmod.go(Nat.add(Nat.mul(10n, t), o), 9n, d, 0n) == (Nat.add(d, t), o) : Nat & Nat}:
  match t:
    case 0n:
      Equal.trans(Nat & Nat,
                  Nat.divmod.go(Nat.add(Nat.mul(10n, 0n), o), 9n, d, 0n),
                  (d, Nat.add(o, 0n)),
                  (Nat.add(d, 0n), o),
                  dm_go_small(o, 9n, d, 0n, h),
                  Equal.trans(Nat & Nat, (d, Nat.add(o, 0n)), (d, o), (Nat.add(d, 0n), o),
                              Equal.cong(Nat, Nat & Nat, u => (d, u), Nat.add(o, 0n), o, nat_add_0(o)),
                              Equal.cong(Nat, Nat & Nat, u => (u, o), d, Nat.add(d, 0n), Equal.sym(Nat, Nat.add(d, 0n), d, nat_add_0(d)))))
    case 1n+tp:
      Equal.trans(Nat & Nat,
                  Nat.divmod.go(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), 9n, d, 0n),
                  Nat.divmod.go(Nat.add(Nat.add(Nat.mul(10n, tp), o), 10n), 9n, d, 0n),
                  (Nat.add(d, Nat.add(1n, tp)), o),
                  Equal.cong(Nat, Nat & Nat, u => Nat.divmod.go(u, 9n, d, 0n),
                             Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.add(Nat.mul(10n, tp), o), 10n),
                             Equal.trans(Nat, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.add(10n, Nat.mul(10n, tp)), o), Nat.add(Nat.add(Nat.mul(10n, tp), o), 10n),
                                         Equal.cong(Nat, Nat, u => Nat.add(u, o), Nat.mul(10n, Nat.add(1n, tp)), Nat.add(10n, Nat.mul(10n, tp)), mul_succ(10n, tp)),
                                         Equal.trans(Nat, Nat.add(Nat.add(10n, Nat.mul(10n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), Nat.add(Nat.add(Nat.mul(10n, tp), o), 10n),
                                                     nat_add_assoc(10n, Nat.mul(10n, tp), o),
                                                     nat_add_comm(10n, Nat.add(Nat.mul(10n, tp), o))))),
                  Equal.trans(Nat & Nat,
                              Nat.divmod.go(Nat.add(Nat.add(Nat.mul(10n, tp), o), 10n), 9n, d, 0n),
                              Nat.divmod.go(Nat.add(Nat.mul(10n, tp), o), 9n, Nat.add(d, 1n), 0n),
                              (Nat.add(d, Nat.add(1n, tp)), o),
                              go10(Nat.add(Nat.mul(10n, tp), o), 9n, d, 0n, {==}),
                              Equal.trans(Nat & Nat,
                                          Nat.divmod.go(Nat.add(Nat.mul(10n, tp), o), 9n, Nat.add(d, 1n), 0n),
                                          (Nat.add(Nat.add(d, 1n), tp), o),
                                          (Nat.add(d, Nat.add(1n, tp)), o),
                                          dm10_go(tp, o, Nat.add(d, 1n), h),
                                          Equal.cong(Nat, Nat & Nat, u => (u, o), Nat.add(Nat.add(d, 1n), tp), Nat.add(d, Nat.add(1n, tp)),
                                                     Equal.trans(Nat, Nat.add(Nat.add(d, 1n), tp), Nat.add(Nat.add(1n, d), tp), Nat.add(d, Nat.add(1n, tp)),
                                                                 Equal.cong(Nat, Nat, u => Nat.add(u, tp), Nat.add(d, 1n), Nat.add(1n, d), add_one(d)),
                                                                 Equal.sym(Nat, Nat.add(d, Nat.add(1n, tp)), Nat.add(Nat.add(1n, d), tp), Equal.trans(Nat, Nat.add(d, Nat.add(1n, tp)), Nat.add(1n, Nat.add(d, tp)), Nat.add(Nat.add(1n, d), tp), nat_add_succ_r(d, tp), {==})))))))

# div/mod projections and the small-dividend case.
def div10(+t: Nat, +o: Nat,
          h: {Nat.is_le(o, 9n) == True{} : Bool}) -> {Nat.div(Nat.add(Nat.mul(10n, t), o), 10n) == t : Nat}:
  Equal.trans(Nat, Nat.div(Nat.add(Nat.mul(10n, t), o), 10n), Pair.fst(Nat, Nat, (Nat.add(0n, t), o)), t,
              Equal.cong(Nat & Nat, Nat, u => Pair.fst(Nat, Nat, u),
                         Nat.divmod.go(Nat.add(Nat.mul(10n, t), o), 9n, 0n, 0n), (Nat.add(0n, t), o),
                         dm10_go(t, o, 0n, h)),
              {==})

def mod10(+t: Nat, +o: Nat,
          h: {Nat.is_le(o, 9n) == True{} : Bool}) -> {Nat.mod(Nat.add(Nat.mul(10n, t), o), 10n) == o : Nat}:
  Equal.trans(Nat, Nat.mod(Nat.add(Nat.mul(10n, t), o), 10n), Pair.snd(Nat, Nat, (Nat.add(0n, t), o)), o,
              Equal.cong(Nat & Nat, Nat, u => Pair.snd(Nat, Nat, u),
                         Nat.divmod.go(Nat.add(Nat.mul(10n, t), o), 9n, 0n, 0n), (Nat.add(0n, t), o),
                         dm10_go(t, o, 0n, h)),
              {==})

def mod_small(+n: Nat,
              h: {Nat.is_le(n, 9n) == True{} : Bool}) -> {Nat.mod(n, 10n) == n : Nat}:
  Equal.trans(Nat, Nat.mod(n, 10n), Pair.snd(Nat, Nat, (0n, Nat.add(n, 0n))), n,
              Equal.cong(Nat & Nat, Nat, u => Pair.snd(Nat, Nat, u),
                         Nat.divmod.go(n, 9n, 0n, 0n), (0n, Nat.add(n, 0n)),
                         dm_go_small(n, 9n, 0n, 0n, h)),
              nat_add_0(n))

def div_small(+n: Nat,
              h: {Nat.is_le(n, 9n) == True{} : Bool}) -> {Nat.div(n, 10n) == 0n : Nat}:
  Equal.trans(Nat, Nat.div(n, 10n), Pair.fst(Nat, Nat, (0n, Nat.add(n, 0n))), 0n,
              Equal.cong(Nat & Nat, Nat, u => Pair.fst(Nat, Nat, u),
                         Nat.divmod.go(n, 9n, 0n, 0n), (0n, Nat.add(n, 0n)),
                         dm_go_small(n, 9n, 0n, 0n, h)),
              {==})

def div10d(+d: Nat) -> {Nat.div(Nat.mul(10n, d), 10n) == d : Nat}:
  Equal.trans(Nat, Nat.div(Nat.mul(10n, d), 10n), Nat.div(Nat.add(Nat.mul(10n, d), 0n), 10n), d,
              Equal.cong(Nat, Nat, u => Nat.div(u, 10n), Nat.mul(10n, d), Nat.add(Nat.mul(10n, d), 0n), Equal.sym(Nat, Nat.add(Nat.mul(10n, d), 0n), Nat.mul(10n, d), nat_add_0(Nat.mul(10n, d)))),
              div10(d, 0n, {==}))

def mod10d(+d: Nat) -> {Nat.mod(Nat.mul(10n, d), 10n) == 0n : Nat}:
  Equal.trans(Nat, Nat.mod(Nat.mul(10n, d), 10n), Nat.mod(Nat.add(Nat.mul(10n, d), 0n), 10n), 0n,
              Equal.cong(Nat, Nat, u => Nat.mod(u, 10n), Nat.mul(10n, d), Nat.add(Nat.mul(10n, d), 0n), Equal.sym(Nat, Nat.add(Nat.mul(10n, d), 0n), Nat.mul(10n, d), nat_add_0(Nat.mul(10n, d)))),
              mod10(d, 0n, {==}))

# ---------------------------------------------------------------------------
# The Lbl class laws — proved by structural induction on the label digits,
# so the declared conflation classes match Nat.is_eq exactly (model-side).
# ---------------------------------------------------------------------------

def and_true_r(+a: Bool) -> {(a && True{}) == a : Bool}:
  match a:
    case True{}:
      {==}
    case False{}:
      {==}

def bool_eq_false(+x: Bool, +y: Bool,
                  hx: {x == False{} : Bool}, hy: {y == False{} : Bool}) -> {x == y : Bool}:
  Equal.trans(Bool, x, False{}, y, hx, Equal.sym(Bool, y, False{}, hy))

def is_eq_comm(+a: Nat, +b: Nat) -> {Nat.is_eq(a, b) == Nat.is_eq(b, a) : Bool}:
  match a b:
    case 0n 0n:
      {==}
    case 0n 1n+bp:
      {==}
    case 1n+ap 0n:
      {==}
    case 1n+ap 1n+bp:
      is_eq_comm(ap, bp)

# ---- enc_class_exact helpers ----------------------------------------------
# Each direction uses its hypothesis exactly once (Bend is affine).

# D1 x vs D2 (1+tp) o: code equality is False and the class test is False.
def ec_d1d2_gt(+x: Nat, +tp: Nat, +o: Nat,
               plx: {Nat.is_le(x, 9n) == True{} : Bool}) -> {Nat.is_eq(x, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o)) == (Nat.is_eq(Nat.add(1n, tp), 0n) && Nat.is_eq(x, o)) : Bool}:
  bool_eq_false(Nat.is_eq(x, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o)), Nat.is_eq(Nat.add(1n, tp), 0n) && Nat.is_eq(x, o),
                Equal.trans(Bool, Nat.is_eq(x, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o)), Nat.is_eq(x, Nat.add(10n, Nat.add(Nat.mul(10n, tp), o))), False{},
                            Equal.cong(Nat, Bool, u => Nat.is_eq(x, u), Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                       Equal.trans(Nat, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.add(10n, Nat.mul(10n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                                   Equal.cong(Nat, Nat, u => Nat.add(u, o), Nat.mul(10n, Nat.add(1n, tp)), Nat.add(10n, Nat.mul(10n, tp)), mul_succ(10n, tp)),
                                                   nat_add_assoc(10n, Nat.mul(10n, tp), o))),
                            eq_le_succ(9n, x, Nat.add(Nat.mul(10n, tp), o), plx)),
                and_false_l(Nat.is_eq(Nat.add(1n, tp), 0n), Nat.is_eq(x, o), {==}))

# D2 (1+tp) o vs D1 x: mirror.
def ec_d2d1_gt(+x: Nat, +tp: Nat, +o: Nat,
               plx: {Nat.is_le(x, 9n) == True{} : Bool}) -> {Nat.is_eq(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), x) == (Nat.is_eq(Nat.add(1n, tp), 0n) && Nat.is_eq(o, x)) : Bool}:
  bool_eq_false(Nat.is_eq(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), x), Nat.is_eq(Nat.add(1n, tp), 0n) && Nat.is_eq(o, x),
                Equal.trans(Bool, Nat.is_eq(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), x), Nat.is_eq(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), x), False{},
                            Equal.cong(Nat, Bool, u => Nat.is_eq(u, x), Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                       Equal.trans(Nat, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.add(10n, Nat.mul(10n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                                   Equal.cong(Nat, Nat, u => Nat.add(u, o), Nat.mul(10n, Nat.add(1n, tp)), Nat.add(10n, Nat.mul(10n, tp)), mul_succ(10n, tp)),
                                                   nat_add_assoc(10n, Nat.mul(10n, tp), o))),
                            eq_succ_le(9n, x, Nat.add(Nat.mul(10n, tp), o), plx)),
                and_false_l(Nat.is_eq(Nat.add(1n, tp), 0n), Nat.is_eq(o, x), {==}))

# D2 vs D2: induction on the tens digit.
def ec_d2d2(+t: Nat, +o: Nat, +t2: Nat, +o2: Nat,
            plo: {Nat.is_le(o, 9n) == True{} : Bool},
            plo2: {Nat.is_le(o2, 9n) == True{} : Bool}) -> {Nat.is_eq(Nat.add(Nat.mul(10n, t), o), Nat.add(Nat.mul(10n, t2), o2)) == (Nat.is_eq(t, t2) && Nat.is_eq(o, o2)) : Bool}:
  match t t2:
    case 0n 0n:
      {==}
    case 0n 1n+tp2:
      bool_eq_false(Nat.is_eq(o, Nat.add(Nat.mul(10n, Nat.add(1n, tp2)), o2)), Nat.is_eq(0n, Nat.add(1n, tp2)) && Nat.is_eq(o, o2),
                    Equal.trans(Bool, Nat.is_eq(o, Nat.add(Nat.mul(10n, Nat.add(1n, tp2)), o2)), Nat.is_eq(o, Nat.add(10n, Nat.add(Nat.mul(10n, tp2), o2))), False{},
                                Equal.cong(Nat, Bool, u => Nat.is_eq(o, u), Nat.add(Nat.mul(10n, Nat.add(1n, tp2)), o2), Nat.add(10n, Nat.add(Nat.mul(10n, tp2), o2)),
                                           Equal.trans(Nat, Nat.add(Nat.mul(10n, Nat.add(1n, tp2)), o2), Nat.add(Nat.add(10n, Nat.mul(10n, tp2)), o2), Nat.add(10n, Nat.add(Nat.mul(10n, tp2), o2)),
                                                       Equal.cong(Nat, Nat, u => Nat.add(u, o2), Nat.mul(10n, Nat.add(1n, tp2)), Nat.add(10n, Nat.mul(10n, tp2)), mul_succ(10n, tp2)),
                                                       nat_add_assoc(10n, Nat.mul(10n, tp2), o2))),
                                eq_le_succ(9n, o, Nat.add(Nat.mul(10n, tp2), o2), plo)),
                    and_false_l(Nat.is_eq(0n, Nat.add(1n, tp2)), Nat.is_eq(o, o2), {==}))
    case 1n+tp 0n:
      bool_eq_false(Nat.is_eq(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), o2), Nat.is_eq(Nat.add(1n, tp), 0n) && Nat.is_eq(o, o2),
                    Equal.trans(Bool, Nat.is_eq(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), o2), Nat.is_eq(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), o2), False{},
                                Equal.cong(Nat, Bool, u => Nat.is_eq(u, o2), Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                           Equal.trans(Nat, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.add(10n, Nat.mul(10n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                                       Equal.cong(Nat, Nat, u => Nat.add(u, o), Nat.mul(10n, Nat.add(1n, tp)), Nat.add(10n, Nat.mul(10n, tp)), mul_succ(10n, tp)),
                                                       nat_add_assoc(10n, Nat.mul(10n, tp), o))),
                                eq_succ_le(9n, o2, Nat.add(Nat.mul(10n, tp), o), plo2)),
                    and_false_l(Nat.is_eq(Nat.add(1n, tp), 0n), Nat.is_eq(o, o2), {==}))
    case 1n+tp 1n+tp2:
      Equal.trans(Bool,
                  Nat.is_eq(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.mul(10n, Nat.add(1n, tp2)), o2)),
                  Nat.is_eq(Nat.add(Nat.mul(10n, tp), o), Nat.add(Nat.mul(10n, tp2), o2)),
                  (Nat.is_eq(Nat.add(1n, tp), Nat.add(1n, tp2)) && Nat.is_eq(o, o2)),
                  Equal.trans(Bool,
                              Nat.is_eq(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.mul(10n, Nat.add(1n, tp2)), o2)),
                              Nat.is_eq(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), Nat.add(Nat.mul(10n, Nat.add(1n, tp2)), o2)),
                              Nat.is_eq(Nat.add(Nat.mul(10n, tp), o), Nat.add(Nat.mul(10n, tp2), o2)),
                              Equal.cong(Nat, Bool, u => Nat.is_eq(u, Nat.add(Nat.mul(10n, Nat.add(1n, tp2)), o2)),
                                         Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                         Equal.trans(Nat, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.add(10n, Nat.mul(10n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                                     Equal.cong(Nat, Nat, u => Nat.add(u, o), Nat.mul(10n, Nat.add(1n, tp)), Nat.add(10n, Nat.mul(10n, tp)), mul_succ(10n, tp)),
                                                     nat_add_assoc(10n, Nat.mul(10n, tp), o))),
                              Equal.trans(Bool,
                                          Nat.is_eq(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), Nat.add(Nat.mul(10n, Nat.add(1n, tp2)), o2)),
                                          Nat.is_eq(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), Nat.add(10n, Nat.add(Nat.mul(10n, tp2), o2))),
                                          Nat.is_eq(Nat.add(Nat.mul(10n, tp), o), Nat.add(Nat.mul(10n, tp2), o2)),
                                          Equal.cong(Nat, Bool, u => Nat.is_eq(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), u),
                                                     Nat.add(Nat.mul(10n, Nat.add(1n, tp2)), o2), Nat.add(10n, Nat.add(Nat.mul(10n, tp2), o2)),
                                                     Equal.trans(Nat, Nat.add(Nat.mul(10n, Nat.add(1n, tp2)), o2), Nat.add(Nat.add(10n, Nat.mul(10n, tp2)), o2), Nat.add(10n, Nat.add(Nat.mul(10n, tp2), o2)),
                                                                 Equal.cong(Nat, Nat, u => Nat.add(u, o2), Nat.mul(10n, Nat.add(1n, tp2)), Nat.add(10n, Nat.mul(10n, tp2)), mul_succ(10n, tp2)),
                                                                 nat_add_assoc(10n, Nat.mul(10n, tp2), o2))),
                                          {==})),
                  ec_d2d2(tp, o, tp2, o2, plo, plo2))

# DT vs DT: induction on the tens digit.
def ec_dtdt(+d: Nat, +d2: Nat) -> {Nat.is_eq(Nat.mul(10n, d), Nat.mul(10n, d2)) == Nat.is_eq(d, d2) : Bool}:
  match d d2:
    case 0n 0n:
      {==}
    case 0n 1n+dp2:
      bool_eq_false(Nat.is_eq(0n, Nat.mul(10n, Nat.add(1n, dp2))), Nat.is_eq(0n, Nat.add(1n, dp2)),
                    Equal.trans(Bool, Nat.is_eq(0n, Nat.mul(10n, Nat.add(1n, dp2))), Nat.is_eq(0n, Nat.add(10n, Nat.mul(10n, dp2))), False{},
                                Equal.cong(Nat, Bool, u => Nat.is_eq(0n, u), Nat.mul(10n, Nat.add(1n, dp2)), Nat.add(10n, Nat.mul(10n, dp2)), mul_succ(10n, dp2)),
                                eq_le_succ(9n, 0n, Nat.mul(10n, dp2), {==})),
                    {==})
    case 1n+dp 0n:
      bool_eq_false(Nat.is_eq(Nat.mul(10n, Nat.add(1n, dp)), 0n), Nat.is_eq(Nat.add(1n, dp), 0n),
                    Equal.trans(Bool, Nat.is_eq(Nat.mul(10n, Nat.add(1n, dp)), 0n), Nat.is_eq(Nat.add(10n, Nat.mul(10n, dp)), 0n), False{},
                                Equal.cong(Nat, Bool, u => Nat.is_eq(u, 0n), Nat.mul(10n, Nat.add(1n, dp)), Nat.add(10n, Nat.mul(10n, dp)), mul_succ(10n, dp)),
                                eq_succ_le(9n, 0n, Nat.mul(10n, dp), {==})),
                    {==})
    case 1n+dp 1n+dp2:
      Equal.trans(Bool,
                  Nat.is_eq(Nat.mul(10n, Nat.add(1n, dp)), Nat.mul(10n, Nat.add(1n, dp2))),
                  Nat.is_eq(Nat.mul(10n, dp), Nat.mul(10n, dp2)),
                  Nat.is_eq(Nat.add(1n, dp), Nat.add(1n, dp2)),
                  Equal.trans(Bool,
                              Nat.is_eq(Nat.mul(10n, Nat.add(1n, dp)), Nat.mul(10n, Nat.add(1n, dp2))),
                              Nat.is_eq(Nat.add(10n, Nat.mul(10n, dp)), Nat.mul(10n, Nat.add(1n, dp2))),
                              Nat.is_eq(Nat.mul(10n, dp), Nat.mul(10n, dp2)),
                              Equal.cong(Nat, Bool, u => Nat.is_eq(u, Nat.mul(10n, Nat.add(1n, dp2))), Nat.mul(10n, Nat.add(1n, dp)), Nat.add(10n, Nat.mul(10n, dp)), mul_succ(10n, dp)),
                              Equal.trans(Bool,
                                          Nat.is_eq(Nat.add(10n, Nat.mul(10n, dp)), Nat.mul(10n, Nat.add(1n, dp2))),
                                          Nat.is_eq(Nat.add(10n, Nat.mul(10n, dp)), Nat.add(10n, Nat.mul(10n, dp2))),
                                          Nat.is_eq(Nat.mul(10n, dp), Nat.mul(10n, dp2)),
                                          Equal.cong(Nat, Bool, u => Nat.is_eq(Nat.add(10n, Nat.mul(10n, dp)), u), Nat.mul(10n, Nat.add(1n, dp2)), Nat.add(10n, Nat.mul(10n, dp2)), mul_succ(10n, dp2)),
                                          {==})),
                  ec_dtdt(dp, dp2))

# D2 t o vs DT d: induction on t.
def ec_d2dt(+t: Nat, +o: Nat, +d: Nat,
            plo: {Nat.is_le(o, 9n) == True{} : Bool}) -> {Nat.is_eq(Nat.add(Nat.mul(10n, t), o), Nat.mul(10n, d)) == (Nat.is_eq(o, 0n) && Nat.is_eq(t, d)) : Bool}:
  match t d:
    case 0n 0n:
      Equal.trans(Bool, Nat.is_eq(o, 0n), (Nat.is_eq(o, 0n) && True{}), (Nat.is_eq(o, 0n) && Nat.is_eq(0n, 0n)),
                  Equal.sym(Bool, (Nat.is_eq(o, 0n) && True{}), Nat.is_eq(o, 0n), and_true_r(Nat.is_eq(o, 0n))),
                  {==})
    case 0n 1n+dp:
      bool_eq_false(Nat.is_eq(o, Nat.mul(10n, Nat.add(1n, dp))), (Nat.is_eq(o, 0n) && Nat.is_eq(0n, Nat.add(1n, dp))),
                    Equal.trans(Bool, Nat.is_eq(o, Nat.mul(10n, Nat.add(1n, dp))), Nat.is_eq(o, Nat.add(10n, Nat.mul(10n, dp))), False{},
                                Equal.cong(Nat, Bool, u => Nat.is_eq(o, u), Nat.mul(10n, Nat.add(1n, dp)), Nat.add(10n, Nat.mul(10n, dp)), mul_succ(10n, dp)),
                                eq_le_succ(9n, o, Nat.mul(10n, dp), plo)),
                    and_false_r(Nat.is_eq(o, 0n), Nat.is_eq(0n, Nat.add(1n, dp)), {==}))
    case 1n+tp 0n:
      bool_eq_false(Nat.is_eq(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), 0n), (Nat.is_eq(o, 0n) && Nat.is_eq(Nat.add(1n, tp), 0n)),
                    Equal.trans(Bool, Nat.is_eq(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), 0n), Nat.is_eq(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), 0n), False{},
                                Equal.cong(Nat, Bool, u => Nat.is_eq(u, 0n), Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                           Equal.trans(Nat, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.add(10n, Nat.mul(10n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                                       Equal.cong(Nat, Nat, u => Nat.add(u, o), Nat.mul(10n, Nat.add(1n, tp)), Nat.add(10n, Nat.mul(10n, tp)), mul_succ(10n, tp)),
                                                       nat_add_assoc(10n, Nat.mul(10n, tp), o))),
                                eq_succ_le(9n, 0n, Nat.add(Nat.mul(10n, tp), o), {==})),
                    and_false_r(Nat.is_eq(o, 0n), Nat.is_eq(Nat.add(1n, tp), 0n), {==}))
    case 1n+tp 1n+dp:
      Equal.trans(Bool,
                  Nat.is_eq(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.mul(10n, Nat.add(1n, dp))),
                  Nat.is_eq(Nat.add(Nat.mul(10n, tp), o), Nat.mul(10n, dp)),
                  (Nat.is_eq(o, 0n) && Nat.is_eq(Nat.add(1n, tp), Nat.add(1n, dp))),
                  Equal.trans(Bool,
                              Nat.is_eq(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.mul(10n, Nat.add(1n, dp))),
                              Nat.is_eq(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), Nat.mul(10n, Nat.add(1n, dp))),
                              Nat.is_eq(Nat.add(Nat.mul(10n, tp), o), Nat.mul(10n, dp)),
                              Equal.cong(Nat, Bool, u => Nat.is_eq(u, Nat.mul(10n, Nat.add(1n, dp))),
                                         Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                         Equal.trans(Nat, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.add(10n, Nat.mul(10n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                                     Equal.cong(Nat, Nat, u => Nat.add(u, o), Nat.mul(10n, Nat.add(1n, tp)), Nat.add(10n, Nat.mul(10n, tp)), mul_succ(10n, tp)),
                                                     nat_add_assoc(10n, Nat.mul(10n, tp), o))),
                              Equal.trans(Bool,
                                          Nat.is_eq(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), Nat.mul(10n, Nat.add(1n, dp))),
                                          Nat.is_eq(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), Nat.add(10n, Nat.mul(10n, dp))),
                                          Nat.is_eq(Nat.add(Nat.mul(10n, tp), o), Nat.mul(10n, dp)),
                                          Equal.cong(Nat, Bool, u => Nat.is_eq(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), u), Nat.mul(10n, Nat.add(1n, dp)), Nat.add(10n, Nat.mul(10n, dp)), mul_succ(10n, dp)),
                                          {==})),
                  ec_d2dt(tp, o, dp, plo))

# DT d vs D2 t o: induction on d (mirror of ec_d2dt).
def ec_dtd2(+d: Nat, +t: Nat, +o: Nat,
            plo: {Nat.is_le(o, 9n) == True{} : Bool}) -> {Nat.is_eq(Nat.mul(10n, d), Nat.add(Nat.mul(10n, t), o)) == (Nat.is_eq(o, 0n) && Nat.is_eq(d, t)) : Bool}:
  match d t:
    case 0n 0n:
      Equal.trans(Bool, Nat.is_eq(0n, o), (Nat.is_eq(o, 0n) && True{}), (Nat.is_eq(o, 0n) && Nat.is_eq(0n, 0n)),
                  Equal.trans(Bool, Nat.is_eq(0n, o), Nat.is_eq(o, 0n), (Nat.is_eq(o, 0n) && True{}),
                              is_eq_comm(0n, o), Equal.sym(Bool, (Nat.is_eq(o, 0n) && True{}), Nat.is_eq(o, 0n), and_true_r(Nat.is_eq(o, 0n)))),
                  {==})
    case 0n 1n+tp:
      bool_eq_false(Nat.is_eq(0n, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o)), (Nat.is_eq(o, 0n) && Nat.is_eq(0n, Nat.add(1n, tp))),
                    Equal.trans(Bool, Nat.is_eq(0n, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o)), Nat.is_eq(0n, Nat.add(10n, Nat.add(Nat.mul(10n, tp), o))), False{},
                                Equal.cong(Nat, Bool, u => Nat.is_eq(0n, u), Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                           Equal.trans(Nat, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.add(10n, Nat.mul(10n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                                       Equal.cong(Nat, Nat, u => Nat.add(u, o), Nat.mul(10n, Nat.add(1n, tp)), Nat.add(10n, Nat.mul(10n, tp)), mul_succ(10n, tp)),
                                                       nat_add_assoc(10n, Nat.mul(10n, tp), o))),
                                eq_le_succ(9n, 0n, Nat.add(Nat.mul(10n, tp), o), {==})),
                    and_false_r(Nat.is_eq(o, 0n), Nat.is_eq(0n, Nat.add(1n, tp)), {==}))
    case 1n+dp 0n:
      bool_eq_false(Nat.is_eq(Nat.mul(10n, Nat.add(1n, dp)), o), (Nat.is_eq(o, 0n) && Nat.is_eq(Nat.add(1n, dp), 0n)),
                    Equal.trans(Bool, Nat.is_eq(Nat.mul(10n, Nat.add(1n, dp)), o), Nat.is_eq(Nat.add(10n, Nat.mul(10n, dp)), o), False{},
                                Equal.cong(Nat, Bool, u => Nat.is_eq(u, o), Nat.mul(10n, Nat.add(1n, dp)), Nat.add(10n, Nat.mul(10n, dp)), mul_succ(10n, dp)),
                                eq_succ_le(9n, o, Nat.mul(10n, dp), plo)),
                    and_false_r(Nat.is_eq(o, 0n), Nat.is_eq(Nat.add(1n, dp), 0n), {==}))
    case 1n+dp 1n+tp:
      Equal.trans(Bool,
                  Nat.is_eq(Nat.mul(10n, Nat.add(1n, dp)), Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o)),
                  Nat.is_eq(Nat.mul(10n, dp), Nat.add(Nat.mul(10n, tp), o)),
                  (Nat.is_eq(o, 0n) && Nat.is_eq(Nat.add(1n, dp), Nat.add(1n, tp))),
                  Equal.trans(Bool,
                              Nat.is_eq(Nat.mul(10n, Nat.add(1n, dp)), Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o)),
                              Nat.is_eq(Nat.add(10n, Nat.mul(10n, dp)), Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o)),
                              Nat.is_eq(Nat.mul(10n, dp), Nat.add(Nat.mul(10n, tp), o)),
                              Equal.cong(Nat, Bool, u => Nat.is_eq(u, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o)), Nat.mul(10n, Nat.add(1n, dp)), Nat.add(10n, Nat.mul(10n, dp)), mul_succ(10n, dp)),
                              Equal.trans(Bool,
                                          Nat.is_eq(Nat.add(10n, Nat.mul(10n, dp)), Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o)),
                                          Nat.is_eq(Nat.add(10n, Nat.mul(10n, dp)), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o))),
                                          Nat.is_eq(Nat.mul(10n, dp), Nat.add(Nat.mul(10n, tp), o)),
                                          Equal.cong(Nat, Bool, u => Nat.is_eq(Nat.add(10n, Nat.mul(10n, dp)), u),
                                                     Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                                     Equal.trans(Nat, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.add(10n, Nat.mul(10n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                                                 Equal.cong(Nat, Nat, u => Nat.add(u, o), Nat.mul(10n, Nat.add(1n, tp)), Nat.add(10n, Nat.mul(10n, tp)), mul_succ(10n, tp)),
                                                                 nat_add_assoc(10n, Nat.mul(10n, tp), o))),
                                          {==})),
                  ec_dtd2(dp, tp, o, plo))

# D1 x vs DT d and DT d vs D1 x: match on the tens digit.
def ec_d1dt(+x: Nat, +d: Nat,
            plx: {Nat.is_le(x, 9n) == True{} : Bool}) -> {Nat.is_eq(x, Nat.mul(10n, d)) == (Nat.is_eq(x, 0n) && Nat.is_eq(d, 0n)) : Bool}:
  match d:
    case 0n:
      Equal.trans(Bool, Nat.is_eq(x, 0n), (Nat.is_eq(x, 0n) && True{}), (Nat.is_eq(x, 0n) && Nat.is_eq(0n, 0n)),
                  Equal.sym(Bool, (Nat.is_eq(x, 0n) && True{}), Nat.is_eq(x, 0n), and_true_r(Nat.is_eq(x, 0n))),
                  {==})
    case 1n+dp:
      bool_eq_false(Nat.is_eq(x, Nat.mul(10n, Nat.add(1n, dp))), (Nat.is_eq(x, 0n) && Nat.is_eq(Nat.add(1n, dp), 0n)),
                    Equal.trans(Bool, Nat.is_eq(x, Nat.mul(10n, Nat.add(1n, dp))), Nat.is_eq(x, Nat.add(10n, Nat.mul(10n, dp))), False{},
                                Equal.cong(Nat, Bool, u => Nat.is_eq(x, u), Nat.mul(10n, Nat.add(1n, dp)), Nat.add(10n, Nat.mul(10n, dp)), mul_succ(10n, dp)),
                                eq_le_succ(9n, x, Nat.mul(10n, dp), plx)),
                    and_false_r(Nat.is_eq(x, 0n), Nat.is_eq(Nat.add(1n, dp), 0n), {==}))

def ec_dtd1(+d: Nat, +x: Nat,
            plx: {Nat.is_le(x, 9n) == True{} : Bool}) -> {Nat.is_eq(Nat.mul(10n, d), x) == (Nat.is_eq(d, 0n) && Nat.is_eq(x, 0n)) : Bool}:
  match d:
    case 0n:
      Equal.trans(Bool, Nat.is_eq(0n, x), Nat.is_eq(x, 0n), (Nat.is_eq(0n, 0n) && Nat.is_eq(x, 0n)),
                  is_eq_comm(0n, x), {==})
    case 1n+dp:
      bool_eq_false(Nat.is_eq(Nat.mul(10n, Nat.add(1n, dp)), x), (Nat.is_eq(Nat.add(1n, dp), 0n) && Nat.is_eq(x, 0n)),
                    Equal.trans(Bool, Nat.is_eq(Nat.mul(10n, Nat.add(1n, dp)), x), Nat.is_eq(Nat.add(10n, Nat.mul(10n, dp)), x), False{},
                                Equal.cong(Nat, Bool, u => Nat.is_eq(u, x), Nat.mul(10n, Nat.add(1n, dp)), Nat.add(10n, Nat.mul(10n, dp)), mul_succ(10n, dp)),
                                eq_succ_le(9n, x, Nat.mul(10n, dp), plx)),
                    and_false_l(Nat.is_eq(Nat.add(1n, dp), 0n), Nat.is_eq(x, 0n), {==}))


def ec_d1d2(+x: Nat, +t: Nat, +o: Nat,
            plx: {Nat.is_le(x, 9n) == True{} : Bool}) -> {Nat.is_eq(x, Nat.add(Nat.mul(10n, t), o)) == (Nat.is_eq(t, 0n) && Nat.is_eq(x, o)) : Bool}:
  match t:
    case 0n:
      Equal.trans(Bool, Nat.is_eq(x, Nat.add(Nat.mul(10n, 0n), o)), Nat.is_eq(x, o), (Nat.is_eq(0n, 0n) && Nat.is_eq(x, o)),
                  {==}, {==})
    case 1n+tp:
      ec_d1d2_gt(x, tp, o, plx)

def ec_d2d1(+x: Nat, +t: Nat, +o: Nat,
            plx: {Nat.is_le(x, 9n) == True{} : Bool}) -> {Nat.is_eq(Nat.add(Nat.mul(10n, t), o), x) == (Nat.is_eq(t, 0n) && Nat.is_eq(o, x)) : Bool}:
  match t:
    case 0n:
      Equal.trans(Bool, Nat.is_eq(Nat.add(Nat.mul(10n, 0n), o), x), Nat.is_eq(o, x), (Nat.is_eq(0n, 0n) && Nat.is_eq(o, x)),
                  {==}, {==})
    case 1n+tp:
      ec_d2d1_gt(x, tp, o, plx)

def Laws.enc_class_exact(a, b, pa, pb):
  match a b:
    case kernel.D1{+x} kernel.D1{+y}:
      {==}
    case kernel.D1{+x} kernel.D2{+t, +o}:
      ec_d1d2(x, t, o, pa)
    case kernel.D2{+t, +o} kernel.D1{+x}:
      ec_d2d1(x, t, o, pb)
    case kernel.D2{+t, +o} kernel.D2{+t2, +o2}:
      ec_d2d2(t, o, t2, o2, and_r(Nat.is_le(t, 9n), Nat.is_le(o, 9n), pa), and_r(Nat.is_le(t2, 9n), Nat.is_le(o2, 9n), pb))
    case kernel.D1{+x} kernel.DT{+d}:
      ec_d1dt(x, d, pa)
    case kernel.DT{+d} kernel.D1{+x}:
      ec_dtd1(d, x, pb)
    case kernel.D2{+t, +o} kernel.DT{+d}:
      ec_d2dt(t, o, d, and_r(Nat.is_le(t, 9n), Nat.is_le(o, 9n), pa))
    case kernel.DT{+d} kernel.D2{+t, +o}:
      ec_dtd2(d, t, o, and_r(Nat.is_le(t, 9n), Nat.is_le(o, 9n), pb))
    case kernel.DT{+d} kernel.DT{+d2}:
      ec_dtdt(d, d2)


# ---- norm_code_exact --------------------------------------------------------
# fst of go ignores nothing: incrementing the quotient accumulator increments
# the returned quotient.
def fst_shift(+n: Nat, +m: Nat, +d: Nat, +r: Nat) -> {Pair.fst(Nat, Nat, Nat.divmod.go(n, m, Nat.add(d, 1n), r)) == Nat.add(1n, Pair.fst(Nat, Nat, Nat.divmod.go(n, m, d, r))) : Nat}:
  match n m:
    case 0n _:
      add_one(d)
    case 1n+np 0n:
      Equal.trans(Nat, Pair.fst(Nat, Nat, Nat.divmod.go(np, r, Nat.add(1n, Nat.add(d, 1n)), 0n)), Pair.fst(Nat, Nat, Nat.divmod.go(np, r, Nat.add(Nat.add(d, 1n), 1n), 0n)), Nat.add(1n, Pair.fst(Nat, Nat, Nat.divmod.go(np, r, Nat.add(1n, d), 0n))),
                  Equal.cong(Nat, Nat, u => Pair.fst(Nat, Nat, Nat.divmod.go(np, r, u, 0n)), Nat.add(1n, Nat.add(d, 1n)), Nat.add(Nat.add(d, 1n), 1n), Equal.sym(Nat, Nat.add(Nat.add(d, 1n), 1n), Nat.add(1n, Nat.add(d, 1n)), add_one(Nat.add(d, 1n)))),
                  Equal.trans(Nat, Pair.fst(Nat, Nat, Nat.divmod.go(np, r, Nat.add(Nat.add(d, 1n), 1n), 0n)), Nat.add(1n, Pair.fst(Nat, Nat, Nat.divmod.go(np, r, Nat.add(d, 1n), 0n))), Nat.add(1n, Pair.fst(Nat, Nat, Nat.divmod.go(np, r, Nat.add(1n, d), 0n))),
                              fst_shift(np, r, Nat.add(d, 1n), 0n),
                              Equal.cong(Nat, Nat, u => Nat.add(1n, Pair.fst(Nat, Nat, Nat.divmod.go(np, r, u, 0n))), Nat.add(d, 1n), Nat.add(1n, d), add_one(d))))
    case 1n+np 1n+mp:
      fst_shift(np, mp, d, Nat.add(1n, r))

# div(n+10, 10) == 1 + div(n, 10) via go10.
def div10_step(+n: Nat) -> {Nat.div(Nat.add(n, 10n), 10n) == Nat.add(1n, Nat.div(n, 10n)) : Nat}:
  Equal.trans(Nat, Nat.div(Nat.add(n, 10n), 10n), Pair.fst(Nat, Nat, Nat.divmod.go(n, 9n, Nat.add(0n, 1n), 0n)), Nat.add(1n, Nat.div(n, 10n)),
              Equal.cong(Nat & Nat, Nat, u => Pair.fst(Nat, Nat, u),
                         Nat.divmod.go(Nat.add(n, 10n), 9n, 0n, 0n), Nat.divmod.go(n, 9n, Nat.add(0n, 1n), 0n),
                         go10(n, 9n, 0n, 0n, {==})),
              fst_shift(n, 9n, 0n, 0n))

def div10_step_l(+n: Nat) -> {Nat.div(Nat.add(10n, n), 10n) == Nat.add(1n, Nat.div(n, 10n)) : Nat}:
  Equal.trans(Nat, Nat.div(Nat.add(10n, n), 10n), Nat.div(Nat.add(n, 10n), 10n), Nat.add(1n, Nat.div(n, 10n)),
              Equal.cong(Nat, Nat, u => Nat.div(u, 10n), Nat.add(10n, n), Nat.add(n, 10n), nat_add_comm(10n, n)),
              div10_step(n))

# sub(1+y, w) == 1 + sub(y, w) when w <= y (saturation does not trigger).
def sub_succ_ge(+w: Nat, +y: Nat,
                hle: {Nat.is_le(w, y) == True{} : Bool}) -> {Nat.sub(Nat.add(1n, y), w) == Nat.add(1n, Nat.sub(y, w)) : Nat}:
  match w y:
    case 0n _:
      Equal.trans(Nat, Nat.sub(Nat.add(1n, y), 0n), Nat.add(1n, y), Nat.add(1n, Nat.sub(y, 0n)),
                  {==},
                  Equal.cong(Nat, Nat, u => Nat.add(1n, u), y, Nat.sub(y, 0n), Equal.sym(Nat, Nat.sub(y, 0n), y, nat_sub_0(y))))
    case 1n+wp 0n:
      absurd({Nat.sub(Nat.add(1n, y), w) == Nat.add(1n, Nat.sub(y, w)) : Nat}, ft_empty(hle))
    case 1n+wp 1n+yp:
      sub_succ_ge(wp, yp, hle)

# m <= m + o
def le_self_add(+m: Nat, +o: Nat) -> {Nat.is_le(m, Nat.add(m, o)) == True{} : Bool}:
  Equal.trans(Bool, Nat.is_le(m, Nat.add(m, o)), Nat.is_le(m, Nat.add(o, m)), True{},
              Equal.cong(Nat, Bool, u => Nat.is_le(m, u), Nat.add(m, o), Nat.add(o, m), nat_add_comm(m, o)),
              le_add_r(o, m))

# 9*t <= 10*t (mul(10,t) reduces to add(t, mul(9,t))).
def le_9_10(+t: Nat) -> {Nat.is_le(Nat.mul(9n, t), Nat.mul(10n, t)) == True{} : Bool}:
  le_add_r(t, Nat.mul(9n, t))

# norm(add(mul(10,t),o)) == t + o for o <= 9 — induction on the tens digit.
def nce_d2(+t: Nat, +o: Nat,
           plo: {Nat.is_le(o, 9n) == True{} : Bool}) -> {kernel.norm(Nat.add(Nat.mul(10n, t), o)) == Nat.add(t, o) : Nat}:
  match t:
    case 0n:
      Equal.trans(Nat, kernel.norm(Nat.add(Nat.mul(10n, 0n), o)), Nat.sub(o, Nat.mul(9n, Nat.div(o, 10n))), o,
                  Equal.cong(Nat, Nat, u => Nat.sub(u, Nat.mul(9n, Nat.div(u, 10n))), Nat.add(Nat.mul(10n, 0n), o), o, {==}),
                  Equal.trans(Nat, Nat.sub(o, Nat.mul(9n, Nat.div(o, 10n))), Nat.sub(o, Nat.mul(9n, 0n)), o,
                              Equal.cong(Nat, Nat, u => Nat.sub(o, Nat.mul(9n, u)), Nat.div(o, 10n), 0n, div_small(o, plo)),
                              Equal.trans(Nat, Nat.sub(o, Nat.mul(9n, 0n)), Nat.sub(o, 0n), o,
                                          {==}, nat_sub_0(o))))
    case 1n+tp:
      Equal.trans(Nat,
                  kernel.norm(Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o)),
                  Nat.sub(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), Nat.mul(9n, Nat.div(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), 10n))),
                  Nat.add(Nat.add(1n, tp), o),
                  Equal.cong(Nat, Nat, u => Nat.sub(u, Nat.mul(9n, Nat.div(u, 10n))),
                             Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                             Equal.trans(Nat, Nat.add(Nat.mul(10n, Nat.add(1n, tp)), o), Nat.add(Nat.add(10n, Nat.mul(10n, tp)), o), Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)),
                                         Equal.cong(Nat, Nat, u => Nat.add(u, o), Nat.mul(10n, Nat.add(1n, tp)), Nat.add(10n, Nat.mul(10n, tp)), mul_succ(10n, tp)),
                                         nat_add_assoc(10n, Nat.mul(10n, tp), o))),
                  Equal.trans(Nat,
                              Nat.sub(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), Nat.mul(9n, Nat.div(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), 10n))),
                              Nat.sub(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), Nat.add(9n, Nat.mul(9n, tp))),
                              Nat.add(Nat.add(1n, tp), o),
                              Equal.cong(Nat, Nat, u => Nat.sub(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), u),
                                         Nat.mul(9n, Nat.div(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), 10n)), Nat.add(9n, Nat.mul(9n, tp)),
                                         Equal.trans(Nat, Nat.mul(9n, Nat.div(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), 10n)), Nat.mul(9n, Nat.add(1n, Nat.div(Nat.add(Nat.mul(10n, tp), o), 10n))), Nat.add(9n, Nat.mul(9n, tp)),
                                                     Equal.cong(Nat, Nat, u => Nat.mul(9n, u), Nat.div(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), 10n), Nat.add(1n, Nat.div(Nat.add(Nat.mul(10n, tp), o), 10n)),
                                                                div10_step_l(Nat.add(Nat.mul(10n, tp), o))),
                                                     Equal.trans(Nat, Nat.mul(9n, Nat.add(1n, Nat.div(Nat.add(Nat.mul(10n, tp), o), 10n))), Nat.mul(9n, Nat.add(1n, tp)), Nat.add(9n, Nat.mul(9n, tp)),
                                                                 Equal.cong(Nat, Nat, u => Nat.mul(9n, u), Nat.add(1n, Nat.div(Nat.add(Nat.mul(10n, tp), o), 10n)), Nat.add(1n, tp), Equal.cong(Nat, Nat, u => Nat.add(1n, u), Nat.div(Nat.add(Nat.mul(10n, tp), o), 10n), tp, div10(tp, o, plo))),
                                                                 mul_succ(9n, tp)))),
                              Equal.trans(Nat,
                                          Nat.sub(Nat.add(10n, Nat.add(Nat.mul(10n, tp), o)), Nat.add(9n, Nat.mul(9n, tp))),
                                          Nat.sub(Nat.add(1n, Nat.add(Nat.mul(10n, tp), o)), Nat.mul(9n, tp)),
                                          Nat.add(Nat.add(1n, tp), o),
                                          {==},
                                          Equal.trans(Nat,
                                                      Nat.sub(Nat.add(1n, Nat.add(Nat.mul(10n, tp), o)), Nat.mul(9n, tp)),
                                                      Nat.add(1n, Nat.sub(Nat.add(Nat.mul(10n, tp), o), Nat.mul(9n, tp))),
                                                      Nat.add(Nat.add(1n, tp), o),
                                                      sub_succ_ge(Nat.mul(9n, tp), Nat.add(Nat.mul(10n, tp), o),
                                                                  nat_le_trans(Nat.mul(9n, tp), Nat.mul(10n, tp), Nat.add(Nat.mul(10n, tp), o),
                                                                               le_9_10(tp), le_self_add(Nat.mul(10n, tp), o))),
                                                      Equal.cong(Nat, Nat, u => Nat.add(1n, u),
                                                                 Nat.sub(Nat.add(Nat.mul(10n, tp), o), Nat.mul(9n, tp)), Nat.add(tp, o),
                                                                 Equal.trans(Nat, Nat.sub(Nat.add(Nat.mul(10n, tp), o), Nat.mul(9n, tp)), Nat.sub(Nat.add(Nat.add(tp, o), Nat.mul(9n, tp)), Nat.mul(9n, tp)), Nat.add(tp, o),
                                                                             Equal.cong(Nat, Nat, u => Nat.sub(u, Nat.mul(9n, tp)), Nat.add(Nat.mul(10n, tp), o), Nat.add(Nat.add(tp, o), Nat.mul(9n, tp)),
                                                                                        Equal.trans(Nat, Nat.add(Nat.mul(10n, tp), o), Nat.add(Nat.add(tp, Nat.mul(9n, tp)), o), Nat.add(Nat.add(tp, o), Nat.mul(9n, tp)),
                                                                                                    {==},
                                                                                                    Equal.trans(Nat, Nat.add(Nat.add(tp, Nat.mul(9n, tp)), o), Nat.add(tp, Nat.add(Nat.mul(9n, tp), o)), Nat.add(Nat.add(tp, o), Nat.mul(9n, tp)),
                                                                                                                nat_add_assoc(tp, Nat.mul(9n, tp), o),
                                                                                                                Equal.trans(Nat, Nat.add(tp, Nat.add(Nat.mul(9n, tp), o)), Nat.add(tp, Nat.add(o, Nat.mul(9n, tp))), Nat.add(Nat.add(tp, o), Nat.mul(9n, tp)),
                                                                                                                            Equal.cong(Nat, Nat, u => Nat.add(tp, u), Nat.add(Nat.mul(9n, tp), o), Nat.add(o, Nat.mul(9n, tp)), nat_add_comm(Nat.mul(9n, tp), o)),
                                                                                                                            Equal.sym(Nat, Nat.add(Nat.add(tp, o), Nat.mul(9n, tp)), Nat.add(tp, Nat.add(o, Nat.mul(9n, tp))), nat_add_assoc(tp, o, Nat.mul(9n, tp))))))),
                                                                             sub_add_r(Nat.add(tp, o), Nat.mul(9n, tp))))))))

def Laws.norm_code_exact(l, pl):
  match l:
    case kernel.D1{+d}:
      Equal.trans(Nat, kernel.norm(d), Nat.sub(d, Nat.mul(9n, 0n)), d,
                  Equal.cong(Nat, Nat, u => Nat.sub(d, Nat.mul(9n, u)), Nat.div(d, 10n), 0n, div_small(d, pl)),
                  Equal.trans(Nat, Nat.sub(d, Nat.mul(9n, 0n)), Nat.sub(d, 0n), d,
                              {==}, nat_sub_0(d)))
    case kernel.D2{+t, +o}:
      nce_d2(t, o, and_r(Nat.is_le(t, 9n), Nat.is_le(o, 9n), pl))
    case kernel.DT{+d}:
      Equal.trans(Nat, kernel.norm(Nat.mul(10n, d)), Nat.sub(Nat.mul(10n, d), Nat.mul(9n, d)), d,
                  Equal.cong(Nat, Nat, u => Nat.sub(Nat.mul(10n, d), Nat.mul(9n, u)), Nat.div(Nat.mul(10n, d), 10n), d, div10d(d)),
                  Equal.trans(Nat, Nat.sub(Nat.mul(10n, d), Nat.mul(9n, d)), Nat.sub(Nat.add(d, Nat.mul(9n, d)), Nat.mul(9n, d)), d,
                              {==}, sub_add_r(d, Nat.mul(9n, d))))

# ---- norm_code_class --------------------------------------------------------

def ncc_tail(+a: kernel.Lbl, +b: kernel.Lbl) -> {Nat.is_eq(kernel.nl(a), kernel.nl(b)) == kernel.norm_class_eq(a, b) : Bool}:
  match a b:
    case kernel.D1{+x} kernel.D1{+y}:
      {==}
    case kernel.D1{+x} kernel.D2{+t, +o}:
      {==}
    case kernel.D2{+t, +o} kernel.D1{+x}:
      {==}
    case kernel.D2{+t, +o} kernel.D2{+t2, +o2}:
      {==}
    case kernel.D1{+x} kernel.DT{+d}:
      {==}
    case kernel.DT{+d} kernel.D1{+x}:
      {==}
    case kernel.D2{+t, +o} kernel.DT{+d}:
      {==}
    case kernel.DT{+d} kernel.D2{+t, +o}:
      {==}
    case kernel.DT{+d} kernel.DT{+d2}:
      {==}

def Laws.norm_code_class(a, b, pa, pb):
  Equal.trans(Bool,
              Nat.is_eq(kernel.norm(kernel.enc(a)), kernel.norm(kernel.enc(b))),
              Nat.is_eq(kernel.nl(a), kernel.nl(b)),
              kernel.norm_class_eq(a, b),
              Equal.trans(Bool,
                          Nat.is_eq(kernel.norm(kernel.enc(a)), kernel.norm(kernel.enc(b))),
                          Nat.is_eq(kernel.nl(a), kernel.norm(kernel.enc(b))),
                          Nat.is_eq(kernel.nl(a), kernel.nl(b)),
                          Equal.cong(Nat, Bool, u => Nat.is_eq(u, kernel.norm(kernel.enc(b))), kernel.norm(kernel.enc(a)), kernel.nl(a), Laws.norm_code_exact(a, pa)),
                          Equal.cong(Nat, Bool, u => Nat.is_eq(kernel.nl(a), u), kernel.norm(kernel.enc(b)), kernel.nl(b), Laws.norm_code_exact(b, pb))),
              ncc_tail(a, b))

# ===========================================================================
# TRANSITION PROTOCOL (seam.bend): derive_operation_outcome projection and
# the apply_op adoption decision.  Case analyses on the decision inputs;
# computed scrutinees are passed to helpers that match on them.
# ===========================================================================

def tp.clash(+x: Bool, e1: {x == False{} : Bool}, e2: {x == True{} : Bool}) -> Empty:
  ft_empty(Equal.trans(Bool, False{}, x, True{}, Equal.sym(Bool, x, False{}, e1), e2))

def tp.tf_empty(h: {True{} == False{} : Bool}) -> Empty:
  ft_empty(Equal.sym(Bool, True{}, False{}, h))

def tp.unl_na(nb: Bool, inv: Bool) -> {seam.is_applied(seam.d.unl(nb, inv)) == False{} : Bool}:
  match nb:
    case True{}:
      {==}
    case False{}:
      match inv:
        case True{}:
          {==}
        case False{}:
          {==}

def tp.unl_ni(nb: Bool) -> {seam.is_invalid(seam.d.unl(nb, False{})) == False{} : Bool}:
  match nb:
    case True{}:
      {==}
    case False{}:
      {==}

def tp.unl_nn(inv: Bool) -> {seam.is_noop(seam.d.unl(False{}, inv)) == False{} : Bool}:
  match inv:
    case True{}:
      {==}
    case False{}:
      {==}

def tp.landed_nn(codes: Bool) -> {seam.is_noop(seam.d.landed(False{}, codes)) == False{} : Bool}:
  match codes:
    case True{}:
      {==}
    case False{}:
      {==}

# derive_disp with lw == False is never APPLIED.
def tp.dd_na(+cw: Bool, +mca: Bool, +fcw: Bool, +codes: Bool, +rec: seam.Rec, +noop: Bool, +idr: Bool) -> {seam.is_applied(seam.derive_disp(False{}, cw, mca, fcw, codes, rec, noop, idr)) == False{} : Bool}:
  tp.unl_na(seam.d.nb(noop, cw, mca, fcw, codes, rec), seam.d.inv(fcw, idr, codes, rec, noop, cw, mca))

# skipped recovery, or no failed candidate write: never Invalid.
def tp.dd_ni_skip(+cw: Bool, +mca: Bool, +fcw: Bool, +codes: Bool, +noop: Bool, +idr: Bool) -> {seam.is_invalid(seam.derive_disp(False{}, cw, mca, fcw, codes, seam.RSkipped{}, noop, idr)) == False{} : Bool}:
  tp.unl_ni(seam.d.nb(noop, cw, mca, fcw, codes, seam.RSkipped{}))

def tp.dd_ni_nofcw(+cw: Bool, +mca: Bool, +codes: Bool, +noop: Bool, +idr: Bool) -> {seam.is_invalid(seam.derive_disp(False{}, cw, mca, False{}, codes, seam.NotInvoked{}, noop, idr)) == False{} : Bool}:
  tp.unl_ni(seam.d.nb(noop, cw, mca, False{}, codes, seam.NotInvoked{}))

def tp.dar(lw: Bool, +cw: Bool, +mca: Bool, +fcw: Bool, +codes: Bool, +rec: seam.Rec, +noop: Bool, +idr: Bool,
           h: {seam.is_applied(seam.derive_disp(lw, cw, mca, fcw, codes, rec, noop, idr)) == True{} : Bool}) -> {lw == True{} : Bool}:
  match lw:
    case True{}:
      {==}
    case False{}:
      absurd({False{} == True{} : Bool},
             tp.clash(seam.is_applied(seam.derive_disp(False{}, cw, mca, fcw, codes, rec, noop, idr)),
                      tp.dd_na(cw, mca, fcw, codes, rec, noop, idr), h))

def Laws.derive_applied_requires_landed(lw, cw, mca, fcw, codes, rec, noop, idr, h):
  tp.dar(lw, cw, mca, fcw, codes, rec, noop, idr, h)

def tp.dnr(lw: Bool, +cw: Bool, +mca: Bool, +fcw: Bool, +codes: Bool, +rec: seam.Rec, noop: Bool, +idr: Bool,
           h: {seam.is_noop(seam.derive_disp(lw, cw, mca, fcw, codes, rec, noop, idr)) == True{} : Bool}) -> {noop == True{} : Bool}:
  match lw noop:
    case True{} True{}:
      {==}
    case True{} False{}:
      absurd({False{} == True{} : Bool},
             tp.clash(seam.is_noop(seam.d.landed(False{}, codes)), tp.landed_nn(codes), h))
    case False{} True{}:
      {==}
    case False{} False{}:
      absurd({False{} == True{} : Bool},
             tp.clash(seam.is_noop(seam.d.unl(False{}, seam.d.inv(fcw, idr, codes, rec, False{}, cw, mca))),
                      tp.unl_nn(seam.d.inv(fcw, idr, codes, rec, False{}, cw, mca)), h))

def Laws.derive_noop_requires_declaration(lw, cw, mca, fcw, codes, rec, noop, idr, h):
  tp.dnr(lw, cw, mca, fcw, codes, rec, noop, idr, h)

def Laws.seam_failed_keeps_base(m, b, al, cand, mca, noop):
  {==}

# --- unlanded keeps base / landed is candidate -----------------------------

def tp.dec_unl(c: Bool, +b: kernel.Tree, +cand: kernel.Tree, +mca: Bool,
               h: {seam.sout.landed(seam.seam.decide(c, b, cand, mca)) == False{} : Bool}) -> {seam.sout.state(seam.seam.decide(c, b, cand, mca)) == b : kernel.Tree}:
  match c:
    case True{}:
      {==}
    case False{}:
      absurd({cand == b : kernel.Tree}, tp.tf_empty(h))

def tp.run_unl(+cw: Bool, +noop: Bool, +blk: Bool, +viol: Bool, +mca: Bool, +b: kernel.Tree, +cand: kernel.Tree,
               h: {seam.sout.landed(seam.seam.run(cw, noop, blk, viol, mca, b, cand)) == False{} : Bool}) -> {seam.sout.state(seam.seam.run(cw, noop, blk, viol, mca, b, cand)) == b : kernel.Tree}:
  match cw:
    case False{}:
      {==}
    case True{}:
      match noop:
        case True{}:
          {==}
        case False{}:
          tp.dec_unl(seam.seam.codes(blk, True{}, viol, mca, False{}), b, cand, mca, h)

def tp.seam_unl(+m: seam.Mode, +b: kernel.Tree, +al: +List<kernel.Path()>, +cand: kernel.Tree, +mca: Bool, +failed: Bool, +noop: Bool,
                h: {seam.sout.landed(seam.seam(m, b, al, cand, mca, failed, noop)) == False{} : Bool}) -> {seam.sout.state(seam.seam(m, b, al, cand, mca, failed, noop)) == b : kernel.Tree}:
  match failed:
    case True{}:
      {==}
    case False{}:
      tp.run_unl(seam.seam.cw(b, cand), noop, seam.is_block(m), seam.seam.viol(b, cand, al), mca, b, cand, h)

def Laws.seam_unlanded_keeps_base(m, b, al, cand, mca, failed, noop, h):
  tp.seam_unl(m, b, al, cand, mca, failed, noop, h)

def tp.dec_lic(c: Bool, +b: kernel.Tree, +cand: kernel.Tree, +mca: Bool,
               h: {seam.sout.landed(seam.seam.decide(c, b, cand, mca)) == True{} : Bool}) -> {seam.sout.state(seam.seam.decide(c, b, cand, mca)) == cand : kernel.Tree}:
  match c:
    case True{}:
      absurd({b == cand : kernel.Tree}, ft_empty(h))
    case False{}:
      {==}

def tp.run_lic(+cw: Bool, +noop: Bool, +blk: Bool, +viol: Bool, +mca: Bool, +b: kernel.Tree, +cand: kernel.Tree,
               h: {seam.sout.landed(seam.seam.run(cw, noop, blk, viol, mca, b, cand)) == True{} : Bool}) -> {seam.sout.state(seam.seam.run(cw, noop, blk, viol, mca, b, cand)) == cand : kernel.Tree}:
  match cw:
    case False{}:
      absurd({b == cand : kernel.Tree}, ft_empty(h))
    case True{}:
      match noop:
        case True{}:
          absurd({b == cand : kernel.Tree}, ft_empty(h))
        case False{}:
          tp.dec_lic(seam.seam.codes(blk, True{}, viol, mca, False{}), b, cand, mca, h)

def tp.seam_lic(+m: seam.Mode, +b: kernel.Tree, +al: +List<kernel.Path()>, +cand: kernel.Tree, +mca: Bool, +failed: Bool, +noop: Bool,
                h: {seam.sout.landed(seam.seam(m, b, al, cand, mca, failed, noop)) == True{} : Bool}) -> {seam.sout.state(seam.seam(m, b, al, cand, mca, failed, noop)) == cand : kernel.Tree}:
  match failed:
    case True{}:
      absurd({b == cand : kernel.Tree}, ft_empty(h))
    case False{}:
      tp.run_lic(seam.seam.cw(b, cand), noop, seam.is_block(m), seam.seam.viol(b, cand, al), mca, b, cand, h)

def Laws.seam_landed_is_candidate(m, b, al, cand, mca, failed, noop, h):
  tp.seam_lic(m, b, al, cand, mca, failed, noop, h)

# --- state and ledger agree --------------------------------------------------

def tp.dec_agree(c: Bool, +b: kernel.Tree, +cand: kernel.Tree, +mca: Bool) -> {seam.is_applied(seam.sout.disp(seam.seam.decide(c, b, cand, mca))) == seam.sout.landed(seam.seam.decide(c, b, cand, mca)) : Bool}:
  match c:
    case True{}:
      tp.dd_na(True{}, mca, False{}, True{}, seam.NotInvoked{}, False{}, False{})
    case False{}:
      {==}

def tp.run_agree(+cw: Bool, +noop: Bool, +blk: Bool, +viol: Bool, +mca: Bool, +b: kernel.Tree, +cand: kernel.Tree) -> {seam.is_applied(seam.sout.disp(seam.seam.run(cw, noop, blk, viol, mca, b, cand))) == seam.sout.landed(seam.seam.run(cw, noop, blk, viol, mca, b, cand)) : Bool}:
  match cw:
    case False{}:
      tp.dd_na(False{}, mca, False{}, seam.seam.codes(blk, False{}, viol, mca, noop), seam.NotInvoked{}, noop, False{})
    case True{}:
      match noop:
        case True{}:
          tp.dd_na(True{}, mca, False{}, seam.seam.codes(blk, True{}, viol, mca, True{}), seam.NotInvoked{}, True{}, False{})
        case False{}:
          tp.dec_agree(seam.seam.codes(blk, True{}, viol, mca, False{}), b, cand, mca)

def tp.seam_agree(+m: seam.Mode, +b: kernel.Tree, +al: +List<kernel.Path()>, +cand: kernel.Tree, +mca: Bool, +failed: Bool, +noop: Bool) -> {seam.is_applied(seam.sout.disp(seam.seam(m, b, al, cand, mca, failed, noop))) == seam.sout.landed(seam.seam(m, b, al, cand, mca, failed, noop)) : Bool}:
  match failed:
    case True{}:
      tp.dd_na(False{}, False{}, seam.seam.cw(b, cand), seam.seam.cw(b, cand), seam.RSkipped{}, noop, False{})
    case False{}:
      tp.run_agree(seam.seam.cw(b, cand), noop, seam.is_block(m), seam.seam.viol(b, cand, al), mca, b, cand)

def Laws.seam_state_ledger_agree(m, b, al, cand, mca, failed, noop):
  tp.seam_agree(m, b, al, cand, mca, failed, noop)

# --- outcome totality ---------------------------------------------------------

def tp.dec_total(c: Bool, +b: kernel.Tree, +cand: kernel.Tree, +mca: Bool) -> {seam.is_invalid(seam.sout.disp(seam.seam.decide(c, b, cand, mca))) == False{} : Bool}:
  match c:
    case True{}:
      tp.dd_ni_nofcw(True{}, mca, True{}, False{}, False{})
    case False{}:
      {==}

def tp.run_total(+cw: Bool, +noop: Bool, +blk: Bool, +viol: Bool, +mca: Bool, +b: kernel.Tree, +cand: kernel.Tree) -> {seam.is_invalid(seam.sout.disp(seam.seam.run(cw, noop, blk, viol, mca, b, cand))) == False{} : Bool}:
  match cw:
    case False{}:
      tp.dd_ni_nofcw(False{}, mca, seam.seam.codes(blk, False{}, viol, mca, noop), noop, False{})
    case True{}:
      match noop:
        case True{}:
          tp.dd_ni_nofcw(True{}, mca, seam.seam.codes(blk, True{}, viol, mca, True{}), True{}, False{})
        case False{}:
          tp.dec_total(seam.seam.codes(blk, True{}, viol, mca, False{}), b, cand, mca)

def tp.seam_total(+m: seam.Mode, +b: kernel.Tree, +al: +List<kernel.Path()>, +cand: kernel.Tree, +mca: Bool, +failed: Bool, +noop: Bool) -> {seam.is_invalid(seam.sout.disp(seam.seam(m, b, al, cand, mca, failed, noop))) == False{} : Bool}:
  match failed:
    case True{}:
      tp.dd_ni_skip(False{}, False{}, seam.seam.cw(b, cand), seam.seam.cw(b, cand), noop, False{})
    case False{}:
      tp.run_total(seam.seam.cw(b, cand), noop, seam.is_block(m), seam.seam.viol(b, cand, al), mca, b, cand)

def Laws.seam_outcome_total(m, b, al, cand, mca, failed, noop):
  tp.seam_total(m, b, al, cand, mca, failed, noop)

# --- block-mode footprint -------------------------------------------------------

def tp.pe_nil(xs: +List<kernel.Path()>, h: {kernel.paths_empty(xs) == True{} : Bool}) -> {xs == Nil{} : +List<kernel.Path()>}:
  match xs:
    case Nil{}:
      {==}
    case Con{+x, +t}:
      absurd({x <> t == Nil{} : +List<kernel.Path()>}, ft_empty(h))

def tp.notf(x: Bool, h: {Bool.not(x) == False{} : Bool}) -> {x == True{} : Bool}:
  match x:
    case True{}:
      {==}
    case False{}:
      absurd({False{} == True{} : Bool}, tp.tf_empty(h))

def tp.dec_fp(viol: Bool, mca: Bool, +b: kernel.Tree, +cand: kernel.Tree, +al: +List<kernel.Path()>,
              pv: {viol == Bool.not(kernel.paths_empty(kernel.ppart.un(kernel.partition(kernel.diff(b, cand), al)))) : Bool},
              h: {seam.sout.landed(seam.seam.decide(viol || Bool.not(mca), b, cand, mca)) == True{} : Bool})
           -> {kernel.ppart.un(kernel.partition(kernel.diff(b, seam.sout.state(seam.seam.decide(viol || Bool.not(mca), b, cand, mca))), al)) == Nil{} : +List<kernel.Path()>}:
  match viol mca:
    case True{} True{}:
      absurd({kernel.ppart.un(kernel.partition(kernel.diff(b, b), al)) == Nil{} : +List<kernel.Path()>}, ft_empty(h))
    case True{} False{}:
      absurd({kernel.ppart.un(kernel.partition(kernel.diff(b, b), al)) == Nil{} : +List<kernel.Path()>}, ft_empty(h))
    case False{} False{}:
      absurd({kernel.ppart.un(kernel.partition(kernel.diff(b, b), al)) == Nil{} : +List<kernel.Path()>}, ft_empty(h))
    case False{} True{}:
      tp.pe_nil(kernel.ppart.un(kernel.partition(kernel.diff(b, cand), al)),
                tp.notf(kernel.paths_empty(kernel.ppart.un(kernel.partition(kernel.diff(b, cand), al))),
                        Equal.sym(Bool, False{}, Bool.not(kernel.paths_empty(kernel.ppart.un(kernel.partition(kernel.diff(b, cand), al)))), pv)))

def tp.run_fp(+cw: Bool, +noop: Bool, +viol: Bool, +mca: Bool, +b: kernel.Tree, +cand: kernel.Tree, +al: +List<kernel.Path()>,
              pv: {viol == Bool.not(kernel.paths_empty(kernel.ppart.un(kernel.partition(kernel.diff(b, cand), al)))) : Bool},
              h: {seam.sout.landed(seam.seam.run(cw, noop, True{}, viol, mca, b, cand)) == True{} : Bool})
           -> {kernel.ppart.un(kernel.partition(kernel.diff(b, seam.sout.state(seam.seam.run(cw, noop, True{}, viol, mca, b, cand))), al)) == Nil{} : +List<kernel.Path()>}:
  match cw:
    case False{}:
      absurd({kernel.ppart.un(kernel.partition(kernel.diff(b, b), al)) == Nil{} : +List<kernel.Path()>}, ft_empty(h))
    case True{}:
      match noop:
        case True{}:
          absurd({kernel.ppart.un(kernel.partition(kernel.diff(b, b), al)) == Nil{} : +List<kernel.Path()>}, ft_empty(h))
        case False{}:
          tp.dec_fp(viol, mca, b, cand, al, pv, h)

def tp.seam_fp(m: seam.Mode, +b: kernel.Tree, +al: +List<kernel.Path()>, +cand: kernel.Tree, +mca: Bool, +failed: Bool, +noop: Bool,
               hb: {seam.is_block(m) == True{} : Bool},
               h: {seam.sout.landed(seam.seam(m, b, al, cand, mca, failed, noop)) == True{} : Bool})
            -> {kernel.ppart.un(kernel.partition(kernel.diff(b, seam.sout.state(seam.seam(m, b, al, cand, mca, failed, noop))), al)) == Nil{} : +List<kernel.Path()>}:
  match m:
    case seam.MBlock{}:
      match failed:
        case True{}:
          absurd({kernel.ppart.un(kernel.partition(kernel.diff(b, b), al)) == Nil{} : +List<kernel.Path()>}, ft_empty(h))
        case False{}:
          tp.run_fp(seam.seam.cw(b, cand), noop, seam.seam.viol(b, cand, al), mca, b, cand, al, {==}, h)
    case seam.MOff{}:
      absurd({kernel.ppart.un(kernel.partition(kernel.diff(b, seam.sout.state(seam.seam(seam.MOff{}, b, al, cand, mca, failed, noop))), al)) == Nil{} : +List<kernel.Path()>}, ft_empty(hb))
    case seam.MObserve{}:
      absurd({kernel.ppart.un(kernel.partition(kernel.diff(b, seam.sout.state(seam.seam(seam.MObserve{}, b, al, cand, mca, failed, noop))), al)) == Nil{} : +List<kernel.Path()>}, ft_empty(hb))

def Laws.seam_block_footprint(m, b, al, cand, mca, failed, noop, hb, h):
  tp.seam_fp(m, b, al, cand, mca, failed, noop, hb, h)

# --- MODEL-ONLY stale binding ---------------------------------------------------

def tp.stale(fresh: Bool, +m: seam.Mode, +b: kernel.Tree, +al: +List<kernel.Path()>, +cand: kernel.Tree, +mca: Bool, +failed: Bool, +noop: Bool,
             h: {seam.sout.landed(seam.seam_bound.go(fresh, m, b, al, cand, mca, failed, noop)) == True{} : Bool}) -> {fresh == True{} : Bool}:
  match fresh:
    case True{}:
      {==}
    case False{}:
      absurd({False{} == True{} : Bool}, ft_empty(h))

def Laws.seam_stale_not_adopted(m, b, al, pre, cand, mca, failed, noop, h):
  tp.stale(kernel.node_eq(pre, b), m, b, al, cand, mca, failed, noop, h)

# ===========================================================================
# MUTATION BOUNDARY (AGENTS §1.0) at the receipt: under the strict
# confinement premises the observed diff of a witnessed Remove / InsertAfter
# / key-changing Replace has NO unexplained path against the kernel's own
# allowed_prefixes.  Composition of the confined_* laws with partition.
# ===========================================================================

def mb.and_intro(+a: Bool, +b: Bool, ha: {a == True{} : Bool}, hb: {b == True{} : Bool}) -> {(a && b) == True{} : Bool}:
  match a:
    case True{}:
      hb
    case False{}:
      absurd({(a && b) == True{} : Bool}, ft_empty(ha))

# all_mem(xs, ys): every element of xs is a member of ys.
def mb.all_mem(xs: +List<kernel.Path()>, +ys: +List<kernel.Path()>) -> Bool:
  match xs:
    case Nil{}:
      True{}
    case Con{+h, +t}:
      kernel.mem_path(h, ys) && mb.all_mem(t, ys)

def mb.wk(xs: +List<kernel.Path()>, +y: kernel.Path(), +ys: +List<kernel.Path()>,
          +h: {mb.all_mem(xs, ys) == True{} : Bool}) -> {mb.all_mem(xs, y <> ys) == True{} : Bool}:
  match xs:
    case Nil{}:
      {==}
    case Con{+x, +xt}:
      mb.and_intro(kernel.mem_path(x, y <> ys), mb.all_mem(xt, y <> ys),
                   or_self_r(kernel.path_eq(x, y), kernel.mem_path(x, ys),
                             and_l(kernel.mem_path(x, ys), mb.all_mem(xt, ys), h)),
                   mb.wk(xt, y, ys, and_r(kernel.mem_path(x, ys), mb.all_mem(xt, ys), h)))

def mb.all_mem_refl(xs: +List<kernel.Path()>) -> {mb.all_mem(xs, xs) == True{} : Bool}:
  match xs:
    case Nil{}:
      {==}
    case Con{+h, +t}:
      mb.and_intro(kernel.mem_path(h, h <> t), mb.all_mem(t, h <> t),
                   or_self_l(kernel.path_eq(h, h), kernel.mem_path(h, t), path_eq_refl(h)),
                   mb.wk(t, h, t, mb.all_mem_refl(t)))

def mb.put_un(hit: Bool, +h: kernel.Path(), r: kernel.PathPair,
              ph: {hit == True{} : Bool},
              ih: {kernel.ppart.un(r) == Nil{} : +List<kernel.Path()>}) -> {kernel.ppart.un(kernel.partition.put(hit, h, r)) == Nil{} : +List<kernel.Path()>}:
  match hit:
    case True{}:
      match r:
        case kernel.PP{+cov, +un}:
          ih
    case False{}:
      absurd({kernel.ppart.un(kernel.partition.put(False{}, h, r)) == Nil{} : +List<kernel.Path()>}, ft_empty(ph))

# covered_by(q, [B]) from is_prefix(B, q).
def mb.cov1(+q: kernel.Path(), +b: kernel.Path(), h: {kernel.is_prefix(b, q) == True{} : Bool}) -> {kernel.covered_by(q, b <> Nil{}) == True{} : Bool}:
  or_self_l(kernel.is_prefix(b, q), kernel.covered_by(q, Nil{}), h)

def mb.rm(+t: kernel.Tree, +s: kernel.Path(),
          +pwf: {kernel.wf(t) == True{} : Bool},
          +puw: {kernel.unique_walk(t, s) == True{} : Bool},
          +pnsp: {kernel.nodup_spine(t, s) == True{} : Bool},
          xs: +List<kernel.Path()>,
          +hs: {mb.all_mem(xs, kernel.diff(t, kernel.ws(t, s, kernel.Remove{}))) == True{} : Bool})
       -> {kernel.ppart.un(kernel.partition(xs, kernel.path_parent(s) <> Nil{})) == Nil{} : +List<kernel.Path()>}:
  match xs:
    case Nil{}:
      {==}
    case Con{+h, +rest}:
      mb.put_un(kernel.covered_by(h, kernel.path_parent(s) <> Nil{}), h,
                kernel.partition(rest, kernel.path_parent(s) <> Nil{}),
                mb.cov1(h, kernel.path_parent(s),
                        Laws.confined_remove(t, s, h, pwf, puw, pnsp,
                                             and_l(kernel.mem_path(h, kernel.diff(t, kernel.ws(t, s, kernel.Remove{}))),
                                                   mb.all_mem(rest, kernel.diff(t, kernel.ws(t, s, kernel.Remove{}))), hs))),
                mb.rm(t, s, pwf, puw, pnsp, rest,
                      and_r(kernel.mem_path(h, kernel.diff(t, kernel.ws(t, s, kernel.Remove{}))),
                            mb.all_mem(rest, kernel.diff(t, kernel.ws(t, s, kernel.Remove{}))), hs)))

def Laws.boundary_remove_explained(t, s, pwf, puw, pnsp):
  mb.rm(t, s, pwf, puw, pnsp, kernel.diff(t, kernel.ws(t, s, kernel.Remove{})),
        mb.all_mem_refl(kernel.diff(t, kernel.ws(t, s, kernel.Remove{}))))

def mb.ins(+t: kernel.Tree, +s: kernel.Path(), +al: Nat, +c: kernel.Tree,
           +pwf: {kernel.wf(t) == True{} : Bool},
           +puw: {kernel.unique_walk(t, s) == True{} : Bool},
           +pnsp: {kernel.nodup_spine(t, s) == True{} : Bool},
           xs: +List<kernel.Path()>,
           +hs: {mb.all_mem(xs, kernel.diff(t, kernel.ws(t, s, kernel.InsertAfter{al, c}))) == True{} : Bool})
        -> {kernel.ppart.un(kernel.partition(xs, s <> Nil{})) == Nil{} : +List<kernel.Path()>}:
  match xs:
    case Nil{}:
      {==}
    case Con{+h, +rest}:
      mb.put_un(kernel.covered_by(h, s <> Nil{}), h,
                kernel.partition(rest, s <> Nil{}),
                mb.cov1(h, s,
                        Laws.confined_insert(t, s, al, c, h, pwf, puw, pnsp,
                                             and_l(kernel.mem_path(h, kernel.diff(t, kernel.ws(t, s, kernel.InsertAfter{al, c}))),
                                                   mb.all_mem(rest, kernel.diff(t, kernel.ws(t, s, kernel.InsertAfter{al, c}))), hs))),
                mb.ins(t, s, al, c, pwf, puw, pnsp, rest,
                       and_r(kernel.mem_path(h, kernel.diff(t, kernel.ws(t, s, kernel.InsertAfter{al, c}))),
                             mb.all_mem(rest, kernel.diff(t, kernel.ws(t, s, kernel.InsertAfter{al, c}))), hs)))

def Laws.boundary_insert_explained(t, s, al, c, pwf, puw, pnsp):
  mb.ins(t, s, al, c, pwf, puw, pnsp, kernel.diff(t, kernel.ws(t, s, kernel.InsertAfter{al, c})),
         mb.all_mem_refl(kernel.diff(t, kernel.ws(t, s, kernel.InsertAfter{al, c}))))

def mb.rp(+t: kernel.Tree, +s: kernel.Path(), +c: kernel.Tree,
          +pwf: {kernel.wf(t) == True{} : Bool},
          +puw: {kernel.unique_walk(t, s) == True{} : Bool},
          +pnsp: {kernel.nodup_spine(t, s) == True{} : Bool},
          xs: +List<kernel.Path()>,
          +hs: {mb.all_mem(xs, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))) == True{} : Bool})
       -> {kernel.ppart.un(kernel.partition(xs, kernel.path_parent(s) <> Nil{})) == Nil{} : +List<kernel.Path()>}:
  match xs:
    case Nil{}:
      {==}
    case Con{+h, +rest}:
      mb.put_un(kernel.covered_by(h, kernel.path_parent(s) <> Nil{}), h,
                kernel.partition(rest, kernel.path_parent(s) <> Nil{}),
                mb.cov1(h, kernel.path_parent(s),
                        Laws.confined_replace(t, s, c, h, pwf, puw, pnsp,
                                              and_l(kernel.mem_path(h, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))),
                                                    mb.all_mem(rest, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))), hs))),
                mb.rp(t, s, c, pwf, puw, pnsp, rest,
                      and_r(kernel.mem_path(h, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))),
                            mb.all_mem(rest, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))), hs)))

# allowed_prefixes.repl(s, sk) is [parent s] once sk is known False.
def mb.rekey(sk: Bool, +t: kernel.Tree, +s: kernel.Path(), +c: kernel.Tree,
             psk: {sk == False{} : Bool},
             h: {kernel.ppart.un(kernel.partition(kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})), kernel.path_parent(s) <> Nil{})) == Nil{} : +List<kernel.Path()>})
          -> {kernel.ppart.un(kernel.partition(kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})), kernel.allowed_prefixes.repl(s, sk))) == Nil{} : +List<kernel.Path()>}:
  match sk:
    case False{}:
      h
    case True{}:
      absurd({kernel.ppart.un(kernel.partition(kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})), s <> Nil{})) == Nil{} : +List<kernel.Path()>}, tp.tf_empty(psk))

def Laws.boundary_replace_rekey_explained(t, s, c, pwf, puw, pnsp, psk):
  mb.rekey(kernel.repl_same_key(c, s), t, s, c, psk,
           mb.rp(t, s, c, pwf, puw, pnsp, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})),
                 mb.all_mem_refl(kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})))))

# ---------------------------------------------------------------------------
# Selection / query (query.bend): index_lookup_agrees by structural
# induction (lookup distributes over index concatenation; a hit commutes
# with append), full_root_refines_v0 by simultaneous induction on node_eq.
# ---------------------------------------------------------------------------

def qy.hit_app(b: Bool, +p: kernel.Path(), +x: +List<kernel.Path()>, +y: +List<kernel.Path()>) -> {query.hit(b, p, kernel.paths_append(x, y)) == kernel.paths_append(query.hit(b, p, x), y) : +List<kernel.Path()>}:
  match b:
    case True{}:
      {==}
    case False{}:
      {==}

def qy.look_app(xs: +List<query.Ent>, +ys: +List<query.Ent>, +k: kernel.Step) -> {query.look(query.ents_append(xs, ys), k) == kernel.paths_append(query.look(xs, k), query.look(ys, k)) : +List<kernel.Path()>}:
  match xs:
    case Nil{}:
      {==}
    case Con{+e, +t}:
      match e:
        case query.Ent{+key, +p}:
          %Equal.sym(+List<kernel.Path()>, query.look(query.ents_append(t, ys), k), kernel.paths_append(query.look(t, k), query.look(ys, k)), qy.look_app(t, ys, k)) : {query.hit(kernel.step_eq(k, key), p, _) == kernel.paths_append(query.hit(kernel.step_eq(k, key), p, query.look(t, k)), query.look(ys, k)) : +List<kernel.Path()>}
          qy.hit_app(kernel.step_eq(k, key), p, query.look(t, k), query.look(ys, k))

def qy.agree(t: kernel.Tree, +base: kernel.Path(), +k: kernel.Step) -> {query.look(query.idx(t, base), k) == query.trav(t, base, k) : +List<kernel.Path()>}:
  match t:
    case kernel.N{+kind, +label, +text, +attrs, +kids}:
      qy.agree(kids, base, k)
    case kernel.K{+h, +tl}:
      %Equal.sym(+List<kernel.Path()>, query.look(query.ents_append(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), query.idx(tl, base)), k), kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), k), query.look(query.idx(tl, base), k)), qy.look_app(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), query.idx(tl, base), k)) : {query.hit(kernel.step_eq(k, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), _) == kernel.paths_append(query.hit(query.qmatch(k, h), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), query.trav(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), k)), query.trav(tl, base, k)) : +List<kernel.Path()>}
      %Equal.sym(+List<kernel.Path()>, query.hit(kernel.step_eq(k, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), k), query.look(query.idx(tl, base), k))), kernel.paths_append(query.hit(kernel.step_eq(k, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), k)), query.look(query.idx(tl, base), k)), qy.hit_app(kernel.step_eq(k, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), k), query.look(query.idx(tl, base), k))) : {_ == kernel.paths_append(query.hit(query.qmatch(k, h), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), query.trav(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), k)), query.trav(tl, base, k)) : +List<kernel.Path()>}
      %Equal.sym(+List<kernel.Path()>, query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), k), query.trav(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), k), qy.agree(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), k)) : {kernel.paths_append(query.hit(kernel.step_eq(k, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), _), query.look(query.idx(tl, base), k)) == kernel.paths_append(query.hit(query.qmatch(k, h), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), query.trav(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), k)), query.trav(tl, base, k)) : +List<kernel.Path()>}
      %Equal.sym(+List<kernel.Path()>, query.look(query.idx(tl, base), k), query.trav(tl, base, k), qy.agree(tl, base, k)) : {kernel.paths_append(query.hit(kernel.step_eq(k, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), query.trav(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), k)), _) == kernel.paths_append(query.hit(query.qmatch(k, h), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), query.trav(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), k)), query.trav(tl, base, k)) : +List<kernel.Path()>}
      {==}
    case kernel.E{}:
      {==}

def Laws.index_lookup_agrees(t, base, k):
  qy.agree(t, base, k)

def qy.refine(a: kernel.Tree, b: kernel.Tree, +h: {kernel.node_eq(a, b) == True{} : Bool}) -> {kernel.node_eq(query.erase(a), query.erase(b)) == True{} : Bool}:
  match a b:
    case kernel.N{+ak, +al, +ax, +aa, +akids} kernel.N{+bk, +bl, +bx, +ba, +bkids}:
      and_true((Nat.is_eq(ak, bk) && Nat.is_eq(al, bl)) && Nat.is_eq(ax, bx) && kernel.attrs_eq(Nil{}, Nil{}),
               kernel.node_eq(query.erase(akids), query.erase(bkids)),
               and_true((Nat.is_eq(ak, bk) && Nat.is_eq(al, bl)) && Nat.is_eq(ax, bx), kernel.attrs_eq(Nil{}, Nil{}),
                        and_l((Nat.is_eq(ak, bk) && Nat.is_eq(al, bl)) && Nat.is_eq(ax, bx), kernel.attrs_eq(aa, ba),
                              and_l((Nat.is_eq(ak, bk) && Nat.is_eq(al, bl)) && Nat.is_eq(ax, bx) && kernel.attrs_eq(aa, ba),
                                    kernel.node_eq(akids, bkids), h)),
                        {==}),
               qy.refine(akids, bkids,
                         and_r((Nat.is_eq(ak, bk) && Nat.is_eq(al, bl)) && Nat.is_eq(ax, bx) && kernel.attrs_eq(aa, ba),
                               kernel.node_eq(akids, bkids), h)))
    case kernel.K{+ah, +at} kernel.K{+bh, +bt}:
      and_true(kernel.node_eq(query.erase(ah), query.erase(bh)), kernel.node_eq(query.erase(at), query.erase(bt)),
               qy.refine(ah, bh, and_l(kernel.node_eq(ah, bh), kernel.node_eq(at, bt), h)),
               qy.refine(at, bt, and_r(kernel.node_eq(ah, bh), kernel.node_eq(at, bt), h)))
    case kernel.E{} kernel.E{}:
      {==}
    case kernel.N{+ak, +al, +ax, +aa, +akids} kernel.K{+bh, +bt}:
      h
    case kernel.N{+ak, +al, +ax, +aa, +akids} kernel.E{}:
      h
    case kernel.K{+ah, +at} kernel.N{+bk, +bl, +bx, +ba, +bkids}:
      h
    case kernel.K{+ah, +at} kernel.E{}:
      h
    case kernel.E{} kernel.N{+bk, +bl, +bx, +ba, +bkids}:
      h
    case kernel.E{} kernel.K{+bh, +bt}:
      h

def Laws.full_root_refines_v0(a, b, h):
  qy.refine(a, b, h)

def Laws.v0_conflates_restrict_start_date():
  {==}

# ---------------------------------------------------------------------------
# scoped_index_agrees.  S = scope entries, P = target entries of the index.
#   (A) filtering P by `anc` is the semantic scoped traversal (local induction);
#   (B) keep_scoped(P, S) == that filter, given pointwise
#       any_strict(S, p) <-> anc(ks, p):
#       sound    — every S entry's last step normalizes to ks (qs.LL), so a
#                  strict raw prefix in S is a matching strict ancestor;
#       complete — every matching strict ancestor's raw path is in S (qs.G,
#                  carrying the context invariant cov(S, base)).
# ---------------------------------------------------------------------------

def qs.filt(+ks: kernel.Step, ps: +List<kernel.Path()>) -> +List<kernel.Path()>:
  match ps:
    case Nil{}:
      Nil{}
    case Con{+p, +t}:
      query.hit(query.anc(ks, p), p, qs.filt(ks, t))

def qs.lng(+ks: kernel.Step, t: kernel.Path(), +h: kernel.Step) -> Bool:
  match t:
    case Nil{}:
      kernel.step_eq(ks, query.nstep(h))
    case Con{+h2, +t2}:
      qs.lng(ks, t2, h2)

def qs.last_norm(+ks: kernel.Step, q: kernel.Path()) -> Bool:
  match q:
    case Nil{}:
      False{}
    case Con{+h, +t}:
      qs.lng(ks, t, h)

def qs.all_last(+ks: kernel.Step, ss: +List<kernel.Path()>) -> Bool:
  match ss:
    case Nil{}:
      True{}
    case Con{+q, +t}:
      qs.last_norm(ks, q) && qs.all_last(ks, t)

def qs.all_imp(+ks: kernel.Step, +s: +List<kernel.Path()>, ps: +List<kernel.Path()>) -> Bool:
  match ps:
    case Nil{}:
      True{}
    case Con{+p, +t}:
      query.imp(query.anc(ks, p), query.any_strict(s, p)) && qs.all_imp(ks, s, t)

def qs.pre_in(ss: +List<kernel.Path()>, +b: kernel.Path()) -> Bool:
  match ss:
    case Nil{}:
      False{}
    case Con{+q, +t}:
      kernel.is_prefix(q, b) || qs.pre_in(t, b)

# Bool plumbing
def qs.imp_intro(+a: Bool, +b: Bool, f: {a == True{} : Bool} -> {b == True{} : Bool}) -> {query.imp(a, b) == True{} : Bool}:
  match a:
    case True{}:
      f({==})
    case False{}:
      {==}

def qs.imp_elim(+a: Bool, +b: Bool, h: {query.imp(a, b) == True{} : Bool}, ha: {a == True{} : Bool}) -> {b == True{} : Bool}:
  match a:
    case True{}:
      h
    case False{}:
      absurd({b == True{} : Bool}, ft_empty(ha))

def qs.bool_eq(+a: Bool, +b: Bool, h1: {query.imp(b, a) == True{} : Bool}, f: {a == True{} : Bool} -> {b == True{} : Bool}) -> {a == b : Bool}:
  match a:
    case True{}:
      Equal.sym(Bool, b, True{}, f({==}))
    case False{}:
      match b:
        case True{}:
          absurd({False{} == True{} : Bool}, ft_empty(h1))
        case False{}:
          {==}

def qs.or_false(+x: Bool) -> {(x || False{}) == x : Bool}:
  match x:
    case True{}:
      {==}
    case False{}:
      {==}

def qs.or_assoc(+x: Bool, +y: Bool, +z: Bool) -> {(x || (y || z)) == ((x || y) || z) : Bool}:
  match x:
    case True{}:
      {==}
    case False{}:
      {==}

# keep_scoped with no scopes is empty; scoped_or_empty is keep_scoped
def qs.keep_nil(ps: +List<kernel.Path()>) -> {query.keep_scoped(ps, Nil{}) == Nil{} : +List<kernel.Path()>}:
  match ps:
    case Nil{}:
      {==}
    case Con{+p, +t}:
      qs.keep_nil(t)

def qs.soe(ss: +List<kernel.Path()>, +ps: +List<kernel.Path()>) -> {query.scoped_or_empty(ss, ps) == query.keep_scoped(ps, ss) : +List<kernel.Path()>}:
  match ss:
    case Nil{}:
      Equal.sym(+List<kernel.Path()>, query.keep_scoped(ps, Nil{}), Nil{}, qs.keep_nil(ps))
    case Con{+h, +t}:
      {==}

# path-extension facts for p = base ++ [s]
def qs.lng_ext(+ks: kernel.Step, bt: kernel.Path(), +x: kernel.Step, +s: kernel.Step) -> {qs.lng(ks, kernel.steps_append(bt, s <> Nil{}), x) == kernel.step_eq(ks, query.nstep(s)) : Bool}:
  match bt:
    case Nil{}:
      {==}
    case Con{+c, +ct}:
      qs.lng_ext(ks, ct, c, s)

def qs.ln_ext(+ks: kernel.Step, base: kernel.Path(), +s: kernel.Step) -> {qs.last_norm(ks, kernel.steps_append(base, s <> Nil{})) == kernel.step_eq(ks, query.nstep(s)) : Bool}:
  match base:
    case Nil{}:
      {==}
    case Con{+b, +bt}:
      qs.lng_ext(ks, bt, b, s)

def qs.ancg_ext(+ks: kernel.Step, bt: kernel.Path(), +x: kernel.Step, +s: kernel.Step) -> {query.anc.go(ks, kernel.steps_append(bt, s <> Nil{}), x) == query.any_norm(ks, x <> bt) : Bool}:
  match bt:
    case Nil{}:
      {==}
    case Con{+c, +ct}:
      %Equal.sym(Bool, query.anc.go(ks, kernel.steps_append(ct, s <> Nil{}), c), query.any_norm(ks, c <> ct), qs.ancg_ext(ks, ct, c, s)) : {(kernel.step_eq(ks, query.nstep(x)) || _) == (kernel.step_eq(ks, query.nstep(x)) || query.any_norm(ks, c <> ct)) : Bool}
      {==}

def qs.anc_ext(+ks: kernel.Step, base: kernel.Path(), +s: kernel.Step) -> {query.anc(ks, kernel.steps_append(base, s <> Nil{})) == query.any_norm(ks, base) : Bool}:
  match base:
    case Nil{}:
      {==}
    case Con{+b, +bt}:
      qs.ancg_ext(ks, bt, b, s)

def qs.an_ext(+ks: kernel.Step, base: kernel.Path(), +s: kernel.Step) -> {query.any_norm(ks, kernel.steps_append(base, s <> Nil{})) == (query.any_norm(ks, base) || kernel.step_eq(ks, query.nstep(s))) : Bool}:
  match base:
    case Nil{}:
      qs.or_false(kernel.step_eq(ks, query.nstep(s)))
    case Con{+b, +bt}:
      %Equal.sym(Bool, query.any_norm(ks, kernel.steps_append(bt, s <> Nil{})), (query.any_norm(ks, bt) || kernel.step_eq(ks, query.nstep(s))), qs.an_ext(ks, bt, s)) : {(kernel.step_eq(ks, query.nstep(b)) || _) == ((kernel.step_eq(ks, query.nstep(b)) || query.any_norm(ks, bt)) || kernel.step_eq(ks, query.nstep(s))) : Bool}
      qs.or_assoc(kernel.step_eq(ks, query.nstep(b)), query.any_norm(ks, bt), kernel.step_eq(ks, query.nstep(s)))

def qs.nk(+h: kernel.Tree) -> {query.nkey(h) == query.nstep(kernel.key_of(h)) : kernel.Step}:
  match h:
    case kernel.N{+kind, +label, +text, +attrs, +kids}:
      {==}
    case kernel.K{+a, +b}:
      {==}
    case kernel.E{}:
      {==}

def qs.nk_back(+ks: kernel.Step, +h: kernel.Tree, r: {kernel.step_eq(ks, query.nstep(kernel.key_of(h))) == True{} : Bool}) -> {kernel.step_eq(ks, query.nkey(h)) == True{} : Bool}:
  %Equal.sym(kernel.Step, query.nkey(h), query.nstep(kernel.key_of(h)), qs.nk(h)) : {kernel.step_eq(ks, _) == True{} : Bool}
  r

def qs.nk_fwd(+ks: kernel.Step, +h: kernel.Tree, r: {kernel.step_eq(ks, query.nkey(h)) == True{} : Bool}) -> {kernel.step_eq(ks, query.nstep(kernel.key_of(h))) == True{} : Bool}:
  %qs.nk(h) : {kernel.step_eq(ks, _) == True{} : Bool}
  r

def qs.seq_tr(+ks: kernel.Step, +a: kernel.Step, +b: kernel.Step, e: {a == b : kernel.Step}, h: {kernel.step_eq(ks, query.nstep(a)) == True{} : Bool}) -> {kernel.step_eq(ks, query.nstep(b)) == True{} : Bool}:
  %e : {kernel.step_eq(ks, query.nstep(_)) == True{} : Bool}
  h

# soundness: a strict raw prefix whose last step normalizes to ks is a
# matching strict ancestor
def qs.spg(+ks: kernel.Step, qt: kernel.Path(), +qh: kernel.Step, pt: kernel.Path(), +ph: kernel.Step,
           hl: {qs.lng(ks, qt, qh) == True{} : Bool},
           +hp: {(kernel.step_eq(qh, ph) && query.strict_prefix(qt, pt)) == True{} : Bool}) -> {query.anc.go(ks, pt, ph) == True{} : Bool}:
  match qt:
    case Nil{}:
      match pt:
        case Nil{}:
          absurd({query.anc.go(ks, Nil{}, ph) == True{} : Bool}, ft_empty(and_r(kernel.step_eq(qh, ph), False{}, hp)))
        case Con{+p2, +pt2}:
          or_self_l(kernel.step_eq(ks, query.nstep(ph)), query.anc.go(ks, pt2, p2),
                    qs.seq_tr(ks, qh, ph, step_eq_eq(qh, ph, and_l(kernel.step_eq(qh, ph), True{}, hp)), hl))
    case Con{+q2, +qt2}:
      match pt:
        case Nil{}:
          absurd({query.anc.go(ks, Nil{}, ph) == True{} : Bool}, ft_empty(and_r(kernel.step_eq(qh, ph), False{}, hp)))
        case Con{+p2, +pt2}:
          or_self_r(kernel.step_eq(ks, query.nstep(ph)), query.anc.go(ks, pt2, p2),
                    qs.spg(ks, qt2, q2, pt2, p2, hl,
                           and_r(kernel.step_eq(qh, ph), kernel.step_eq(q2, p2) && query.strict_prefix(qt2, pt2), hp)))

def qs.sp_anc(+ks: kernel.Step, q: kernel.Path(), p: kernel.Path(),
              hl: {qs.last_norm(ks, q) == True{} : Bool},
              hp: {query.strict_prefix(q, p) == True{} : Bool}) -> {query.anc(ks, p) == True{} : Bool}:
  match q:
    case Nil{}:
      absurd({query.anc(ks, p) == True{} : Bool}, ft_empty(hl))
    case Con{+qh, +qt}:
      match p:
        case Nil{}:
          absurd({query.anc(ks, Nil{}) == True{} : Bool}, ft_empty(hp))
        case Con{+ph, +pt}:
          qs.spg(ks, qt, qh, pt, ph, hl, hp)

def qs.sound(+ks: kernel.Step, ss: +List<kernel.Path()>, +p: kernel.Path(),
             +hS: {qs.all_last(ks, ss) == True{} : Bool},
             +h: {query.any_strict(ss, p) == True{} : Bool}) -> {query.anc(ks, p) == True{} : Bool}:
  match ss:
    case Nil{}:
      absurd({query.anc(ks, p) == True{} : Bool}, ft_empty(h))
    case Con{+q, +st}:
      or_elim({query.anc(ks, p) == True{} : Bool}, query.strict_prefix(q, p), query.any_strict(st, p), h,
              l => qs.sp_anc(ks, q, p, and_l(qs.last_norm(ks, q), qs.all_last(ks, st), hS), l),
              r => qs.sound(ks, st, p, and_r(qs.last_norm(ks, q), qs.all_last(ks, st), hS), r))

# (B) keep_scoped is the anc-filter under pointwise agreement
def qs.B(+ks: kernel.Step, +ss: +List<kernel.Path()>, ps: +List<kernel.Path()>,
         +hS: {qs.all_last(ks, ss) == True{} : Bool},
         +hP: {qs.all_imp(ks, ss, ps) == True{} : Bool}) -> {query.keep_scoped(ps, ss) == qs.filt(ks, ps) : +List<kernel.Path()>}:
  match ps:
    case Nil{}:
      {==}
    case Con{+p, +t}:
      %Equal.sym(Bool, query.any_strict(ss, p), query.anc(ks, p), qs.bool_eq(query.any_strict(ss, p), query.anc(ks, p), and_l(query.imp(query.anc(ks, p), query.any_strict(ss, p)), qs.all_imp(ks, ss, t), hP), x => qs.sound(ks, ss, p, hS, x))) : {query.hit(_, p, query.keep_scoped(t, ss)) == query.hit(query.anc(ks, p), p, qs.filt(ks, t)) : +List<kernel.Path()>}
      %Equal.sym(+List<kernel.Path()>, query.keep_scoped(t, ss), qs.filt(ks, t), qs.B(ks, ss, t, hS, and_r(query.imp(query.anc(ks, p), query.any_strict(ss, p)), qs.all_imp(ks, ss, t), hP))) : {query.hit(query.anc(ks, p), p, _) == query.hit(query.anc(ks, p), p, qs.filt(ks, t)) : +List<kernel.Path()>}
      {==}

# (A) the anc-filter of the target entries is the semantic traversal
def qs.filt_hit(+ks: kernel.Step, b: Bool, +p: kernel.Path(), +r: +List<kernel.Path()>) -> {qs.filt(ks, query.hit(b, p, r)) == query.hit(b && query.anc(ks, p), p, qs.filt(ks, r)) : +List<kernel.Path()>}:
  match b:
    case True{}:
      {==}
    case False{}:
      {==}

def qs.filt_app(+ks: kernel.Step, xs: +List<kernel.Path()>, +ys: +List<kernel.Path()>) -> {qs.filt(ks, kernel.paths_append(xs, ys)) == kernel.paths_append(qs.filt(ks, xs), qs.filt(ks, ys)) : +List<kernel.Path()>}:
  match xs:
    case Nil{}:
      {==}
    case Con{+p, +t}:
      %Equal.sym(+List<kernel.Path()>, qs.filt(ks, kernel.paths_append(t, ys)), kernel.paths_append(qs.filt(ks, t), qs.filt(ks, ys)), qs.filt_app(ks, t, ys)) : {query.hit(query.anc(ks, p), p, _) == kernel.paths_append(query.hit(query.anc(ks, p), p, qs.filt(ks, t)), qs.filt(ks, ys)) : +List<kernel.Path()>}
      qy.hit_app(query.anc(ks, p), p, qs.filt(ks, t), qs.filt(ks, ys))

def qs.A(t: kernel.Tree, +base: kernel.Path(), +ks: kernel.Step, +kt: kernel.Step) -> {qs.filt(ks, query.look(query.idx(t, base), kt)) == query.trav_sc(t, base, ks, kt) : +List<kernel.Path()>}:
  match t:
    case kernel.N{+kind, +label, +text, +attrs, +kids}:
      qs.A(kids, base, ks, kt)
    case kernel.K{+h, +tl}:
      %Equal.sym(+List<kernel.Path()>, query.look(query.ents_append(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), query.idx(tl, base)), kt), kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt), query.look(query.idx(tl, base), kt)), qy.look_app(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), query.idx(tl, base), kt)) : {qs.filt(ks, query.hit(kernel.step_eq(kt, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), _)) == query.trav_sc(kernel.K{h, tl}, base, ks, kt) : +List<kernel.Path()>}
      %Equal.sym(+List<kernel.Path()>, qs.filt(ks, query.hit(kernel.step_eq(kt, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt), query.look(query.idx(tl, base), kt)))), query.hit(kernel.step_eq(kt, query.nkey(h)) && query.anc(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), qs.filt(ks, kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt), query.look(query.idx(tl, base), kt)))), qs.filt_hit(ks, kernel.step_eq(kt, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt), query.look(query.idx(tl, base), kt)))) : {_ == query.trav_sc(kernel.K{h, tl}, base, ks, kt) : +List<kernel.Path()>}
      %Equal.sym(+List<kernel.Path()>, qs.filt(ks, kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt), query.look(query.idx(tl, base), kt))), kernel.paths_append(qs.filt(ks, query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt)), qs.filt(ks, query.look(query.idx(tl, base), kt))), qs.filt_app(ks, query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt), query.look(query.idx(tl, base), kt))) : {query.hit(kernel.step_eq(kt, query.nkey(h)) && query.anc(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), _) == query.trav_sc(kernel.K{h, tl}, base, ks, kt) : +List<kernel.Path()>}
      %Equal.sym(+List<kernel.Path()>, query.hit(kernel.step_eq(kt, query.nkey(h)) && query.anc(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), kernel.paths_append(qs.filt(ks, query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt)), qs.filt(ks, query.look(query.idx(tl, base), kt)))), kernel.paths_append(query.hit(kernel.step_eq(kt, query.nkey(h)) && query.anc(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), qs.filt(ks, query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt))), qs.filt(ks, query.look(query.idx(tl, base), kt))), qy.hit_app(kernel.step_eq(kt, query.nkey(h)) && query.anc(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), qs.filt(ks, query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt)), qs.filt(ks, query.look(query.idx(tl, base), kt)))) : {_ == query.trav_sc(kernel.K{h, tl}, base, ks, kt) : +List<kernel.Path()>}
      %Equal.sym(+List<kernel.Path()>, qs.filt(ks, query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt)), query.trav_sc(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), ks, kt), qs.A(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), ks, kt)) : {kernel.paths_append(query.hit(kernel.step_eq(kt, query.nkey(h)) && query.anc(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), _), qs.filt(ks, query.look(query.idx(tl, base), kt))) == query.trav_sc(kernel.K{h, tl}, base, ks, kt) : +List<kernel.Path()>}
      %Equal.sym(+List<kernel.Path()>, qs.filt(ks, query.look(query.idx(tl, base), kt)), query.trav_sc(tl, base, ks, kt), qs.A(tl, base, ks, kt)) : {kernel.paths_append(query.hit(kernel.step_eq(kt, query.nkey(h)) && query.anc(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), query.trav_sc(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), ks, kt)), _) == query.trav_sc(kernel.K{h, tl}, base, ks, kt) : +List<kernel.Path()>}
      {==}
    case kernel.E{}:
      {==}

# soundness of the scope list: every entry's last step normalizes to ks
def qs.al_hit(+ks: kernel.Step, b: Bool, +p: kernel.Path(), +r: +List<kernel.Path()>,
              f: {b == True{} : Bool} -> {qs.last_norm(ks, p) == True{} : Bool},
              hr: {qs.all_last(ks, r) == True{} : Bool}) -> {qs.all_last(ks, query.hit(b, p, r)) == True{} : Bool}:
  match b:
    case True{}:
      and_true(qs.last_norm(ks, p), qs.all_last(ks, r), f({==}), hr)
    case False{}:
      hr

def qs.al_app(+ks: kernel.Step, xs: +List<kernel.Path()>, +ys: +List<kernel.Path()>,
              +hx: {qs.all_last(ks, xs) == True{} : Bool},
              hy: {qs.all_last(ks, ys) == True{} : Bool}) -> {qs.all_last(ks, kernel.paths_append(xs, ys)) == True{} : Bool}:
  match xs:
    case Nil{}:
      hy
    case Con{+q, +t}:
      and_true(qs.last_norm(ks, q), qs.all_last(ks, kernel.paths_append(t, ys)),
               and_l(qs.last_norm(ks, q), qs.all_last(ks, t), hx),
               qs.al_app(ks, t, ys, and_r(qs.last_norm(ks, q), qs.all_last(ks, t), hx), hy))

def qs.ln_of(+ks: kernel.Step, +h: kernel.Tree, +base: kernel.Path(),
             x: {kernel.step_eq(ks, query.nkey(h)) == True{} : Bool}) -> {qs.last_norm(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})) == True{} : Bool}:
  %Equal.sym(Bool, qs.last_norm(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kernel.step_eq(ks, query.nstep(kernel.key_of(h))), qs.ln_ext(ks, base, kernel.key_of(h))) : {_ == True{} : Bool}
  qs.nk_fwd(ks, h, x)

def qs.LL(t: kernel.Tree, +base: kernel.Path(), +ks: kernel.Step) -> {qs.all_last(ks, query.look(query.idx(t, base), ks)) == True{} : Bool}:
  match t:
    case kernel.N{+kind, +label, +text, +attrs, +kids}:
      qs.LL(kids, base, ks)
    case kernel.K{+h, +tl}:
      %Equal.sym(+List<kernel.Path()>, query.look(query.ents_append(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), query.idx(tl, base)), ks), kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), ks), query.look(query.idx(tl, base), ks)), qy.look_app(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), query.idx(tl, base), ks)) : {qs.all_last(ks, query.hit(kernel.step_eq(ks, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), _)) == True{} : Bool}
      qs.al_hit(ks, kernel.step_eq(ks, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}),
                kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), ks), query.look(query.idx(tl, base), ks)),
                x => qs.ln_of(ks, h, base, x),
                qs.al_app(ks, query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), ks), query.look(query.idx(tl, base), ks),
                          qs.LL(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), ks), qs.LL(tl, base, ks)))
    case kernel.E{}:
      {==}

# completeness helpers
def qs.am_hit_rest(b: Bool, +p: kernel.Path(), +r: +List<kernel.Path()>, +ss: +List<kernel.Path()>,
                   h: {mb.all_mem(query.hit(b, p, r), ss) == True{} : Bool}) -> {mb.all_mem(r, ss) == True{} : Bool}:
  match b:
    case True{}:
      and_r(kernel.mem_path(p, ss), mb.all_mem(r, ss), h)
    case False{}:
      h

def qs.am_hit_head(b: Bool, +p: kernel.Path(), +r: +List<kernel.Path()>, +ss: +List<kernel.Path()>,
                   h: {mb.all_mem(query.hit(b, p, r), ss) == True{} : Bool},
                   hb: {b == True{} : Bool}) -> {kernel.mem_path(p, ss) == True{} : Bool}:
  match b:
    case True{}:
      and_l(kernel.mem_path(p, ss), mb.all_mem(r, ss), h)
    case False{}:
      absurd({kernel.mem_path(p, ss) == True{} : Bool}, ft_empty(hb))

def qs.am_app_l(xs: +List<kernel.Path()>, +ys: +List<kernel.Path()>, +ss: +List<kernel.Path()>,
                +h: {mb.all_mem(kernel.paths_append(xs, ys), ss) == True{} : Bool}) -> {mb.all_mem(xs, ss) == True{} : Bool}:
  match xs:
    case Nil{}:
      {==}
    case Con{+p, +t}:
      and_true(kernel.mem_path(p, ss), mb.all_mem(t, ss),
               and_l(kernel.mem_path(p, ss), mb.all_mem(kernel.paths_append(t, ys), ss), h),
               qs.am_app_l(t, ys, ss, and_r(kernel.mem_path(p, ss), mb.all_mem(kernel.paths_append(t, ys), ss), h)))

def qs.am_app_r(xs: +List<kernel.Path()>, +ys: +List<kernel.Path()>, +ss: +List<kernel.Path()>,
                h: {mb.all_mem(kernel.paths_append(xs, ys), ss) == True{} : Bool}) -> {mb.all_mem(ys, ss) == True{} : Bool}:
  match xs:
    case Nil{}:
      h
    case Con{+p, +t}:
      qs.am_app_r(t, ys, ss, and_r(kernel.mem_path(p, ss), mb.all_mem(kernel.paths_append(t, ys), ss), h))

def qs.pre_of_peq(+x: kernel.Path(), +q: kernel.Path(), h: {kernel.path_eq(x, q) == True{} : Bool}) -> {kernel.is_prefix(q, x) == True{} : Bool}:
  %path_eq_eq(x, q, h) : {kernel.is_prefix(_, x) == True{} : Bool}
  prefix_refl(x)

def qs.mem_pre(+x: kernel.Path(), ss: +List<kernel.Path()>, +h: {kernel.mem_path(x, ss) == True{} : Bool}) -> {qs.pre_in(ss, x) == True{} : Bool}:
  match ss:
    case Nil{}:
      absurd({qs.pre_in(Nil{}, x) == True{} : Bool}, ft_empty(h))
    case Con{+q, +st}:
      or_elim({qs.pre_in(q <> st, x) == True{} : Bool}, kernel.path_eq(x, q), kernel.mem_path(x, st), h,
              l => or_self_l(kernel.is_prefix(q, x), qs.pre_in(st, x), qs.pre_of_peq(x, q, l)),
              r => or_self_r(kernel.is_prefix(q, x), qs.pre_in(st, x), qs.mem_pre(x, st, r)))

def qs.pre_ext(ss: +List<kernel.Path()>, +base: kernel.Path(), +x: kernel.Path(),
               +h: {qs.pre_in(ss, base) == True{} : Bool}) -> {qs.pre_in(ss, kernel.steps_append(base, x)) == True{} : Bool}:
  match ss:
    case Nil{}:
      absurd({qs.pre_in(Nil{}, kernel.steps_append(base, x)) == True{} : Bool}, ft_empty(h))
    case Con{+q, +st}:
      or_elim({qs.pre_in(q <> st, kernel.steps_append(base, x)) == True{} : Bool}, kernel.is_prefix(q, base), qs.pre_in(st, base), h,
              l => or_self_l(kernel.is_prefix(q, kernel.steps_append(base, x)), qs.pre_in(st, kernel.steps_append(base, x)),
                             prefix_trans(q, base, kernel.steps_append(base, x), l, prefix_extend(base, x))),
              r => or_self_r(kernel.is_prefix(q, kernel.steps_append(base, x)), qs.pre_in(st, kernel.steps_append(base, x)),
                             qs.pre_ext(st, base, x, r)))

def qs.pfx_strict(q: kernel.Path(), base: kernel.Path(), +s: kernel.Step,
                  +h: {kernel.is_prefix(q, base) == True{} : Bool}) -> {query.strict_prefix(q, kernel.steps_append(base, s <> Nil{})) == True{} : Bool}:
  match q:
    case Nil{}:
      match base:
        case Nil{}:
          {==}
        case Con{+bh, +bt}:
          {==}
    case Con{+qh, +qt}:
      match base:
        case Nil{}:
          absurd({query.strict_prefix(qh <> qt, s <> Nil{}) == True{} : Bool}, ft_empty(h))
        case Con{+bh, +bt}:
          and_true(kernel.step_eq(qh, bh), query.strict_prefix(qt, kernel.steps_append(bt, s <> Nil{})),
                   and_l(kernel.step_eq(qh, bh), kernel.is_prefix(qt, bt), h),
                   qs.pfx_strict(qt, bt, s, and_r(kernel.step_eq(qh, bh), kernel.is_prefix(qt, bt), h)))

def qs.pre_strict(ss: +List<kernel.Path()>, +base: kernel.Path(), +s: kernel.Step,
                  +h: {qs.pre_in(ss, base) == True{} : Bool}) -> {query.any_strict(ss, kernel.steps_append(base, s <> Nil{})) == True{} : Bool}:
  match ss:
    case Nil{}:
      absurd({query.any_strict(Nil{}, kernel.steps_append(base, s <> Nil{})) == True{} : Bool}, ft_empty(h))
    case Con{+q, +st}:
      or_elim({query.any_strict(q <> st, kernel.steps_append(base, s <> Nil{})) == True{} : Bool}, kernel.is_prefix(q, base), qs.pre_in(st, base), h,
              l => or_self_l(query.strict_prefix(q, kernel.steps_append(base, s <> Nil{})), query.any_strict(st, kernel.steps_append(base, s <> Nil{})),
                             qs.pfx_strict(q, base, s, l)),
              r => or_self_r(query.strict_prefix(q, kernel.steps_append(base, s <> Nil{})), query.any_strict(st, kernel.steps_append(base, s <> Nil{})),
                             qs.pre_strict(st, base, s, r)))

def qs.an_split(+ks: kernel.Step, +base: kernel.Path(), +s: kernel.Step,
                y: {query.any_norm(ks, kernel.steps_append(base, s <> Nil{})) == True{} : Bool}) -> {(query.any_norm(ks, base) || kernel.step_eq(ks, query.nstep(s))) == True{} : Bool}:
  %qs.an_ext(ks, base, s) : {_ == True{} : Bool}
  y

def qs.anc_to_an(+ks: kernel.Step, +base: kernel.Path(), +s: kernel.Step,
                 z: {query.anc(ks, kernel.steps_append(base, s <> Nil{})) == True{} : Bool}) -> {query.any_norm(ks, base) == True{} : Bool}:
  %qs.anc_ext(ks, base, s) : {_ == True{} : Bool}
  z

def qs.ai_hit(+ks: kernel.Step, +ss: +List<kernel.Path()>, b: Bool, +p: kernel.Path(), +r: +List<kernel.Path()>,
              g: {query.imp(query.anc(ks, p), query.any_strict(ss, p)) == True{} : Bool},
              hr: {qs.all_imp(ks, ss, r) == True{} : Bool}) -> {qs.all_imp(ks, ss, query.hit(b, p, r)) == True{} : Bool}:
  match b:
    case True{}:
      and_true(query.imp(query.anc(ks, p), query.any_strict(ss, p)), qs.all_imp(ks, ss, r), g, hr)
    case False{}:
      hr

def qs.ai_app(+ks: kernel.Step, +ss: +List<kernel.Path()>, xs: +List<kernel.Path()>, +ys: +List<kernel.Path()>,
              +hx: {qs.all_imp(ks, ss, xs) == True{} : Bool},
              hy: {qs.all_imp(ks, ss, ys) == True{} : Bool}) -> {qs.all_imp(ks, ss, kernel.paths_append(xs, ys)) == True{} : Bool}:
  match xs:
    case Nil{}:
      hy
    case Con{+p, +t}:
      and_true(query.imp(query.anc(ks, p), query.any_strict(ss, p)), qs.all_imp(ks, ss, kernel.paths_append(t, ys)),
               and_l(query.imp(query.anc(ks, p), query.any_strict(ss, p)), qs.all_imp(ks, ss, t), hx),
               qs.ai_app(ks, ss, t, ys, and_r(query.imp(query.anc(ks, p), query.any_strict(ss, p)), qs.all_imp(ks, ss, t), hx), hy))

# the scope-membership hypothesis at a K node, with look over the index split
def qs.hm_conv(+h: kernel.Tree, +tl: kernel.Tree, +base: kernel.Path(), +ss: +List<kernel.Path()>, +ks: kernel.Step,
               hm: {mb.all_mem(query.look(query.idx(kernel.K{h, tl}, base), ks), ss) == True{} : Bool})
            -> {mb.all_mem(query.hit(kernel.step_eq(ks, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), ks), query.look(query.idx(tl, base), ks))), ss) == True{} : Bool}:
  %qy.look_app(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), query.idx(tl, base), ks) : {mb.all_mem(query.hit(kernel.step_eq(ks, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), _), ss) == True{} : Bool}
  hm

# the context invariant extends from base to the child's path
def qs.cov_child(+h: kernel.Tree, +tl: kernel.Tree, +base: kernel.Path(), +ss: +List<kernel.Path()>, +ks: kernel.Step,
                 +hc: {query.imp(query.any_norm(ks, base), qs.pre_in(ss, base)) == True{} : Bool},
                 +hm: {mb.all_mem(query.look(query.idx(kernel.K{h, tl}, base), ks), ss) == True{} : Bool})
              -> {query.imp(query.any_norm(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), qs.pre_in(ss, kernel.steps_append(base, kernel.key_of(h) <> Nil{}))) == True{} : Bool}:
  qs.imp_intro(query.any_norm(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), qs.pre_in(ss, kernel.steps_append(base, kernel.key_of(h) <> Nil{})),
               y => or_elim({qs.pre_in(ss, kernel.steps_append(base, kernel.key_of(h) <> Nil{})) == True{} : Bool},
                            query.any_norm(ks, base), kernel.step_eq(ks, query.nstep(kernel.key_of(h))),
                            qs.an_split(ks, base, kernel.key_of(h), y),
                            l => qs.pre_ext(ss, base, kernel.key_of(h) <> Nil{}, qs.imp_elim(query.any_norm(ks, base), qs.pre_in(ss, base), hc, l)),
                            r => qs.mem_pre(kernel.steps_append(base, kernel.key_of(h) <> Nil{}), ss,
                                            qs.am_hit_head(kernel.step_eq(ks, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}),
                                                           kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), ks), query.look(query.idx(tl, base), ks)), ss,
                                                           qs.hm_conv(h, tl, base, ss, ks, hm), qs.nk_back(ks, h, r)))))

# the head target obligation at a K node
def qs.head_ok(+h: kernel.Tree, +base: kernel.Path(), +ss: +List<kernel.Path()>, +ks: kernel.Step,
               +hc: {query.imp(query.any_norm(ks, base), qs.pre_in(ss, base)) == True{} : Bool})
            -> {query.imp(query.anc(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), query.any_strict(ss, kernel.steps_append(base, kernel.key_of(h) <> Nil{}))) == True{} : Bool}:
  qs.imp_intro(query.anc(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), query.any_strict(ss, kernel.steps_append(base, kernel.key_of(h) <> Nil{})),
               z => qs.pre_strict(ss, base, kernel.key_of(h),
                                  qs.imp_elim(query.any_norm(ks, base), qs.pre_in(ss, base), hc, qs.anc_to_an(ks, base, kernel.key_of(h), z))))

def qs.G(t: kernel.Tree, +base: kernel.Path(), +ss: +List<kernel.Path()>, +ks: kernel.Step, +kt: kernel.Step,
         +hc: {query.imp(query.any_norm(ks, base), qs.pre_in(ss, base)) == True{} : Bool},
         +hm: {mb.all_mem(query.look(query.idx(t, base), ks), ss) == True{} : Bool}) -> {qs.all_imp(ks, ss, query.look(query.idx(t, base), kt)) == True{} : Bool}:
  match t:
    case kernel.N{+kind, +label, +text, +attrs, +kids}:
      qs.G(kids, base, ss, ks, kt, hc, hm)
    case kernel.K{+h, +tl}:
      %Equal.sym(+List<kernel.Path()>, query.look(query.ents_append(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), query.idx(tl, base)), kt), kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt), query.look(query.idx(tl, base), kt)), qy.look_app(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), query.idx(tl, base), kt)) : {qs.all_imp(ks, ss, query.hit(kernel.step_eq(kt, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}), _)) == True{} : Bool}
      qs.ai_hit(ks, ss, kernel.step_eq(kt, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}),
                kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt), query.look(query.idx(tl, base), kt)),
                qs.head_ok(h, base, ss, ks, hc),
                qs.ai_app(ks, ss, query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), kt), query.look(query.idx(tl, base), kt),
                          qs.G(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), ss, ks, kt,
                               qs.cov_child(h, tl, base, ss, ks, hc, hm),
                               qs.am_app_l(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), ks), query.look(query.idx(tl, base), ks), ss,
                                           qs.am_hit_rest(kernel.step_eq(ks, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}),
                                                          kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), ks), query.look(query.idx(tl, base), ks)), ss,
                                                          qs.hm_conv(h, tl, base, ss, ks, hm)))),
                          qs.G(tl, base, ss, ks, kt, hc,
                               qs.am_app_r(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), ks), query.look(query.idx(tl, base), ks), ss,
                                           qs.am_hit_rest(kernel.step_eq(ks, query.nkey(h)), kernel.steps_append(base, kernel.key_of(h) <> Nil{}),
                                                          kernel.paths_append(query.look(query.idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})), ks), query.look(query.idx(tl, base), ks)), ss,
                                                          qs.hm_conv(h, tl, base, ss, ks, hm))))))
    case kernel.E{}:
      {==}

def Laws.scoped_index_agrees(t, ks, kt):
  Equal.trans(+List<kernel.Path()>,
              query.look_scoped(query.idx(t, Nil{}), ks, kt),
              query.keep_scoped(query.look(query.idx(t, Nil{}), kt), query.look(query.idx(t, Nil{}), ks)),
              query.trav_sc(t, Nil{}, ks, kt),
              qs.soe(query.look(query.idx(t, Nil{}), ks), query.look(query.idx(t, Nil{}), kt)),
              Equal.trans(+List<kernel.Path()>,
                          query.keep_scoped(query.look(query.idx(t, Nil{}), kt), query.look(query.idx(t, Nil{}), ks)),
                          qs.filt(ks, query.look(query.idx(t, Nil{}), kt)),
                          query.trav_sc(t, Nil{}, ks, kt),
                          qs.B(ks, query.look(query.idx(t, Nil{}), ks), query.look(query.idx(t, Nil{}), kt),
                               qs.LL(t, Nil{}, ks),
                               qs.G(t, Nil{}, query.look(query.idx(t, Nil{}), ks), ks, kt, {==},
                                    mb.all_mem_refl(query.look(query.idx(t, Nil{}), ks)))),
                          qs.A(t, Nil{}, ks, kt)))

# ---------------------------------------------------------------------------
# Same-key Replace confinement: when the payload keeps the target's raw key,
# every emitted changed path extends base ++ spine (the target itself), not
# just its parent.  Same induction as cfR; the terminal level keeps the
# parent's child-key sequence (ws_keys_rs), so the parent never emits.
# ---------------------------------------------------------------------------

def wsks.hit(+tl: kernel.Tree, +hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
             +c: kernel.Tree, +step: kernel.Step, hit: Bool,
             +phit: {kernel.step_raw_eq(hk, hl, step) == hit : Bool},
             +pk: {kernel.step_eq(kernel.key_of(c), step) == True{} : Bool},
             +tailw: kernel.Tree,
             +ih: {kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tailw)) == True{} : Bool})
          -> {kernel.keys_eq(kernel.kids_keys(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}), kernel.kids_keys(kernel.ws.hit.last(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, kernel.Replace{c}, tailw))) == True{} : Bool}:
  match hit:
    case True{}:
      and_true(kernel.step_eq(kernel.Step{hk, hl}, kernel.key_of(c)),
               kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tl)),
               (%Equal.trans(kernel.Step, kernel.Step{hk, hl}, step, kernel.key_of(c), step_eq_eq(kernel.Step{hk, hl}, step, hit_step_eq(hk, hl, step, phit)), Equal.sym(kernel.Step, kernel.key_of(c), step, step_eq_eq(kernel.key_of(c), step, pk))) : {kernel.step_eq(kernel.Step{hk, hl}, _) == True{} : Bool}
                step_eq_refl(kernel.Step{hk, hl})),
               keys_eq_refl(kernel.kids_keys(tl)))
    case False{}:
      and_true(kernel.step_eq(kernel.Step{hk, hl}, kernel.Step{hk, hl}),
               kernel.keys_eq(kernel.kids_keys(tl), kernel.kids_keys(tailw)),
               step_eq_refl(kernel.Step{hk, hl}), ih)

def ws_keys_rs(+ks: kernel.Tree, +step: kernel.Step, +c: kernel.Tree,
               +pk: {kernel.step_eq(kernel.key_of(c), step) == True{} : Bool}) -> {kernel.keys_eq(kernel.kids_keys(ks), kernel.kids_keys(kernel.ws(ks, step <> Nil{}, kernel.Replace{c}))) == True{} : Bool}:
  match ks:
    case kernel.K{+h, +tl}:
      match h:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          wsks.hit(tl, hk, hl, hx, ha, hkids, c, step,
                   kernel.step_raw_eq(hk, hl, step), {==}, pk,
                   kernel.ws(tl, step <> Nil{}, kernel.Replace{c}),
                   ws_keys_rs(tl, step, c, pk))
        case kernel.K{+kh, +kt}:
          wski.other(h, tl, kernel.ws(tl, step <> Nil{}, kernel.Replace{c}), ws_keys_rs(tl, step, c, pk))
        case kernel.E{}:
          wski.other(h, tl, kernel.ws(tl, step <> Nil{}, kernel.Replace{c}), ws_keys_rs(tl, step, c, pk))
    case kernel.E{}:
      {==}
    case kernel.N{+k, +l, +x, +a, +kids}:
      {==}

def cfK.lastRs(+hk: Nat, +hl: Nat, +hx: Nat, +ha: +List<kernel.Attr>, +hkids: kernel.Tree,
               +step: kernel.Step, +c: kernel.Tree, +b: kernel.Path(), +q: kernel.Path(),
               +hit: Bool, +phit: {kernel.step_raw_eq(hk, hl, step) == hit : Bool},
               +tl: kernel.Tree, +tailw: kernel.Tree,
               +pnspc: {kernel.nsp.hit(kernel.step_raw_eq(hk, hl, step), kernel.nodup_spine(kernel.N{hk, hl, hx, ha, hkids}, Nil{}), kernel.nodup_spine(tl, step <> Nil{})) == True{} : Bool},
               ih_tl: {kernel.nodup_spine(tl, step <> Nil{}) == True{} : Bool} ->
                      {kernel.mem_path(q, kernel.diff_from(tl, tailw, b, Nil{})) == True{} : Bool} ->
                      {kernel.is_prefix(kernel.steps_append(b, step <> Nil{}), q) == True{} : Bool},
               +h: {kernel.mem_path(q, kernel.diff_from(kernel.K{kernel.N{hk, hl, hx, ha, hkids}, tl}, kernel.ws.hit.last(hit, tl, kernel.N{hk, hl, hx, ha, hkids}, kernel.Replace{c}, tailw), b, Nil{})) == True{} : Bool})
            -> {kernel.is_prefix(kernel.steps_append(b, step <> Nil{}), q) == True{} : Bool}:
  match hit:
    case False{}:
      cfK.miss(hk, hl, hx, ha, hkids, tl, b, q, tailw,
               {kernel.is_prefix(kernel.steps_append(b, step <> Nil{}), q) == True{} : Bool},
               pb => ih_tl(nspK_f(hk, hl, hx, ha, hkids, tl, step <> Nil{}, Nil{}, step, phit, pnspc), pb), h)
    case True{}:
      or_elim({kernel.is_prefix(kernel.steps_append(b, step <> Nil{}), q) == True{} : Bool},
              kernel.mem_path(q, kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{})),
              kernel.mem_path(q, kernel.diff_from(tl, tl, b, Nil{})),
              mem_append(q,
                         kernel.diff_from(kernel.N{hk, hl, hx, ha, hkids}, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}),
                         kernel.diff_from(tl, tl, b, Nil{}), h),
              pa => cf_tr0(b, step, kernel.Step{hk, hl}, q, hit_step_eq(hk, hl, step, phit),
                           dext(kernel.N{hk, hl, hx, ha, hkids}, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), Nil{}, q, pa)),
              pb => mem_nil_absurd({kernel.is_prefix(kernel.steps_append(b, step <> Nil{}), q) == True{} : Bool}, q,
                                   kernel.diff_from(tl, tl, b, Nil{}), dse(tl, b, Nil{}), pb))

def cfRs(+t: kernel.Tree, +s: kernel.Path(), +c: kernel.Tree, +b: kernel.Path(), +q: kernel.Path(),
         +pwf: {kernel.wf(t) == True{} : Bool},
         +pnsp: {kernel.nodup_spine(t, s) == True{} : Bool},
         +psk: {kernel.repl_same_key(c, s) == True{} : Bool},
         +h: {kernel.mem_path(q, kernel.diff_from(t, kernel.ws(t, s, kernel.Replace{c}), b, Nil{})) == True{} : Bool})
      -> {kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}:
  match t:
    case kernel.E{}:
      absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}, ft_empty(h))
    case kernel.N{+k, +l, +x, +a, +kids}:
      match s:
        case Nil{}:
          bnd_b(b, q, dext(kernel.N{k, l, x, a, kids}, c, b, Nil{}, q, h))
        case Con{+step, +rest}:
          match rest:
            case Nil{}:
              cfN.go(k, l, x, a, kids, kernel.ws(kids, s, kernel.Replace{c}), s, b, q, s,
                     kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.Replace{c})}),
                     kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Replace{c}))),
                     kernel.keys_has_dup(kernel.kids_keys(kids)),
                     {==}, shape_eq_top(k, l, x, a, kids, kernel.ws(kids, s, kernel.Replace{c})),
                     {==}, {==},
                     not_true_false(kernel.keys_has_dup(kernel.kids_keys(kids)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp)),
                     and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                     and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp),
                     pm => cfRs(kids, s, c, b, q,
                                and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                                and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp), psk, pm),
                     pf2 => x2 => absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool},
                                         ft_empty(Equal.trans(Bool, False{}, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Replace{c}))), True{},
                                                              Equal.sym(Bool, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Replace{c}))), False{}, pf2),
                                                              ws_keys_rs(kids, step, c, psk)))),
                     h)
            case Con{+r0, +rt}:
              cfN.go(k, l, x, a, kids, kernel.ws(kids, s, kernel.Replace{c}), s, b, q, s,
                     kernel.shape_eq(kernel.N{k, l, x, a, kids}, kernel.N{k, l, x, a, kernel.ws(kids, s, kernel.Replace{c})}),
                     kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Replace{c}))),
                     kernel.keys_has_dup(kernel.kids_keys(kids)),
                     {==}, shape_eq_top(k, l, x, a, kids, kernel.ws(kids, s, kernel.Replace{c})),
                     {==}, {==},
                     not_true_false(kernel.keys_has_dup(kernel.kids_keys(kids)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp)),
                     and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                     and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp),
                     pm => cfRs(kids, s, c, b, q,
                                and_r(kernel.is_KE(kids), kernel.wf(kids), pwf),
                                and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(kids))), kernel.nodup_spine(kids, s), pnsp), psk, pm),
                     pf2 => x2 => absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool},
                                         ft_empty(Equal.trans(Bool, False{}, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Replace{c}))), True{},
                                                              Equal.sym(Bool, kernel.keys_eq(kernel.kids_keys(kids), kernel.kids_keys(kernel.ws(kids, s, kernel.Replace{c}))), False{}, pf2),
                                                              ws_keys(kids, step, r0, rt, kernel.Replace{c})))),
                     h)
    case kernel.K{+h2, +tl}:
      match h2:
        case kernel.N{+hk, +hl, +hx, +ha, +hkids}:
          match s:
            case Nil{}:
              absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}, ft_empty(pnsp))
            case Con{+step, +rest}:
              match rest:
                case Nil{}:
                  cfK.lastRs(hk, hl, hx, ha, hkids, step, c, b, q,
                             kernel.step_raw_eq(hk, hl, step), {==},
                             tl, kernel.ws(tl, s, kernel.Replace{c}),
                             and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp),
                             pns => pm => cfRs(tl, s, c, b, q,
                                               and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                               pns, psk, pm),
                             h)
                case Con{+r0, +rt}:
                  cfK.deepB(hk, hl, hx, ha, hkids, step, r0, rt, kernel.Replace{c}, b, q, r0 <> rt,
                            kernel.step_raw_eq(hk, hl, step), {==},
                            kernel.node_at(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt),
                            tl, kernel.ws(tl, s, kernel.Replace{c}), kernel.ws(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, kernel.Replace{c}),
                            and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                            and_r(kernel.is_N(h2) && kernel.wf(h2), kernel.is_KE(tl), and_l(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf)),
                            or_false_l(kernel.mem_step(kernel.Step{hk, hl}, kernel.kids_keys(tl)), kernel.keys_has_dup(kernel.kids_keys(tl)),
                                       not_true_false(kernel.keys_has_dup(kernel.kids_keys(t)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp))),
                            and_r(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp),
                            ph2 => ws_nohit(tl, step, r0 <> rt, kernel.Replace{c},
                                            and_r(kernel.is_N(h2) && kernel.wf(h2), kernel.is_KE(tl), and_l(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf)),
                                            and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                            mem_step_eq(kernel.Step{hk, hl}, step, kernel.kids_keys(tl),
                                                        hit_step_eq(hk, hl, step, ph2),
                                                        or_false_l(kernel.mem_step(kernel.Step{hk, hl}, kernel.kids_keys(tl)), kernel.keys_has_dup(kernel.kids_keys(tl)),
                                                                   not_true_false(kernel.keys_has_dup(kernel.kids_keys(t)), and_l(Bool.not(kernel.keys_has_dup(kernel.kids_keys(t))), kernel.nsp.child(h2, step, rest, kernel.nodup_spine(tl, s), kernel.nodup_spine(h2, rest)), pnsp))))),
                            ph2 => pns => pm => cf_tr(b, step, kernel.Step{hk, hl}, r0 <> rt, q,
                                                      hit_step_eq(hk, hl, step, ph2),
                                                      cfRs(kernel.N{hk, hl, hx, ha, hkids}, r0 <> rt, c, kernel.steps_append(b, kernel.Step{hk, hl} <> Nil{}), q,
                                                           and_r(kernel.is_N(h2), kernel.wf(h2), and_l(kernel.is_N(h2) && kernel.wf(h2), kernel.is_KE(tl), and_l(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf))),
                                                           pns, psk, pm)),
                            pns => pm => cfRs(tl, s, c, b, q,
                                              and_r(kernel.is_N(h2) && kernel.wf(h2) && kernel.is_KE(tl), kernel.wf(tl), pwf),
                                              pns, psk, pm),
                            h)
        case kernel.K{+kh2, +kt2}:
          absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}, ft_empty(pwf))
        case kernel.E{}:
          absurd({kernel.is_prefix(kernel.steps_append(b, s), q) == True{} : Bool}, ft_empty(pwf))

def Laws.confined_replace_same_key(t, s, c, q, pwf, puw, pnsp, psk, h):
  cfRs(t, s, c, Nil{}, q, pwf, pnsp, psk, h)

def mb.rps(+t: kernel.Tree, +s: kernel.Path(), +c: kernel.Tree,
           +pwf: {kernel.wf(t) == True{} : Bool},
           +puw: {kernel.unique_walk(t, s) == True{} : Bool},
           +pnsp: {kernel.nodup_spine(t, s) == True{} : Bool},
           +psk: {kernel.repl_same_key(c, s) == True{} : Bool},
           xs: +List<kernel.Path()>,
           +hs: {mb.all_mem(xs, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))) == True{} : Bool})
        -> {kernel.ppart.un(kernel.partition(xs, s <> Nil{})) == Nil{} : +List<kernel.Path()>}:
  match xs:
    case Nil{}:
      {==}
    case Con{+h, +rest}:
      mb.put_un(kernel.covered_by(h, s <> Nil{}), h,
                kernel.partition(rest, s <> Nil{}),
                mb.cov1(h, s,
                        Laws.confined_replace_same_key(t, s, c, h, pwf, puw, pnsp, psk,
                                                       and_l(kernel.mem_path(h, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))),
                                                             mb.all_mem(rest, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))), hs))),
                mb.rps(t, s, c, pwf, puw, pnsp, psk, rest,
                       and_r(kernel.mem_path(h, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))),
                             mb.all_mem(rest, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c}))), hs)))

# allowed_prefixes.repl(s, sk) is [s] once sk is known True.
def mb.samekey(sk: Bool, +t: kernel.Tree, +s: kernel.Path(), +c: kernel.Tree,
               psk: {sk == True{} : Bool},
               h: {kernel.ppart.un(kernel.partition(kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})), s <> Nil{})) == Nil{} : +List<kernel.Path()>})
            -> {kernel.ppart.un(kernel.partition(kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})), kernel.allowed_prefixes.repl(s, sk))) == Nil{} : +List<kernel.Path()>}:
  match sk:
    case True{}:
      h
    case False{}:
      absurd({kernel.ppart.un(kernel.partition(kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})), kernel.path_parent(s) <> Nil{})) == Nil{} : +List<kernel.Path()>}, ft_empty(psk))

def mb.sk_all(+t: kernel.Tree, +s: kernel.Path(), +c: kernel.Tree,
              +pwf: {kernel.wf(t) == True{} : Bool},
              +puw: {kernel.unique_walk(t, s) == True{} : Bool},
              +pnsp: {kernel.nodup_spine(t, s) == True{} : Bool},
              +psk: {kernel.repl_same_key(c, s) == True{} : Bool})
           -> {kernel.ppart.un(kernel.partition(kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})), kernel.allowed_prefixes(kernel.Replace{c}, s))) == Nil{} : +List<kernel.Path()>}:
  mb.samekey(kernel.repl_same_key(c, s), t, s, c, psk,
             mb.rps(t, s, c, pwf, puw, pnsp, psk, kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})),
                    mb.all_mem_refl(kernel.diff(t, kernel.ws(t, s, kernel.Replace{c})))))

def Laws.boundary_replace_same_key_explained(t, s, c, pwf, puw, pnsp, psk):
  mb.sk_all(t, s, c, pwf, puw, pnsp, psk)

# ---------------------------------------------------------------------------
# Same-moment planning proofs (tq.*)
# ---------------------------------------------------------------------------

def tq.eq_sym(+a: Nat, +b: Nat) -> {Nat.is_eq(a, b) == Nat.is_eq(b, a) : Bool}:
  match a:
    case 0n:
      match b:
        case 0n:
          {==}
        case 1n+q:
          {==}
    case 1n+p:
      match b:
        case 0n:
          {==}
        case 1n+q:
          tq.eq_sym(p, q)

def tq.and_comm(+a: Bool, +b: Bool) -> {(a && b) == (b && a) : Bool}:
  match a:
    case True{}:
      match b:
        case True{}:
          {==}
        case False{}:
          {==}
    case False{}:
      match b:
        case True{}:
          {==}
        case False{}:
          {==}

def tq.and_false_r(+a: Bool) -> {(a && False{}) == False{} : Bool}:
  match a:
    case True{}:
      {==}
    case False{}:
      {==}

def tq.incompat_sym(+a: tm.Act, +b: tm.Act) -> {tm.incompat(a, b) == tm.incompat(b, a) : Bool}:
  match a:
    case tm.Repeal{}:
      match b:
        case tm.Repeal{}:
          {==}
        case tm.Replace{}:
          {==}
        case tm.Other{}:
          {==}
    case tm.Replace{}:
      match b:
        case tm.Repeal{}:
          {==}
        case tm.Replace{}:
          {==}
        case tm.Other{}:
          {==}
    case tm.Other{}:
      match b:
        case tm.Repeal{}:
          {==}
        case tm.Replace{}:
          {==}
        case tm.Other{}:
          {==}

def tq.sk_sym(+l: tm.Op, +r: tm.Op) -> {tm.same_key(l, r) == tm.same_key(r, l) : Bool}:
  %tq.eq_sym(tm.op.date(l), tm.op.date(r)) : {(Nat.is_eq(tm.op.date(l), tm.op.date(r)) && Nat.is_eq(tm.op.target(l), tm.op.target(r))) == (_ && Nat.is_eq(tm.op.target(r), tm.op.target(l))) : Bool}
  %tq.eq_sym(tm.op.target(l), tm.op.target(r)) : {(Nat.is_eq(tm.op.date(l), tm.op.date(r)) && Nat.is_eq(tm.op.target(l), tm.op.target(r))) == (Nat.is_eq(tm.op.date(l), tm.op.date(r)) && _) : Bool}
  {==}

def tq.an_sym(+l: tm.Op, +r: tm.Op) -> {tm.act_ne(l, r) == tm.act_ne(r, l) : Bool}:
  %tq.eq_sym(tm.op.act(l), tm.op.act(r)) : {Bool.not(Nat.is_eq(tm.op.act(l), tm.op.act(r))) == Bool.not(_) : Bool}
  {==}

def tq.conflict_sym(+l: tm.Op, +r: tm.Op) -> {tm.conflict(l, r) == tm.conflict(r, l) : Bool}:
  %tq.sk_sym(l, r) : {tm.conflict(l, r) == (((_ && tm.act_ne(r, l)) && tm.incompat(tm.op.kind(r), tm.op.kind(l))) && (tm.live(r) && tm.live(l))) : Bool}
  %tq.an_sym(l, r) : {tm.conflict(l, r) == (((tm.same_key(l, r) && _) && tm.incompat(tm.op.kind(r), tm.op.kind(l))) && (tm.live(r) && tm.live(l))) : Bool}
  %tq.incompat_sym(tm.op.kind(l), tm.op.kind(r)) : {tm.conflict(l, r) == (((tm.same_key(l, r) && tm.act_ne(l, r)) && _) && (tm.live(r) && tm.live(l))) : Bool}
  %tq.and_comm(tm.live(l), tm.live(r)) : {tm.conflict(l, r) == (((tm.same_key(l, r) && tm.act_ne(l, r)) && tm.incompat(tm.op.kind(l), tm.op.kind(r))) && _) : Bool}
  {==}

def Laws.conflict_symmetric(l, r):
  tq.conflict_sym(l, r)

def Laws.same_act_never_conflicts(l, r, h):
  %Equal.sym(Bool, Nat.is_eq(tm.op.act(l), tm.op.act(r)), True{}, h) : {(((tm.same_key(l, r) && Bool.not(_)) && tm.incompat(tm.op.kind(l), tm.op.kind(r))) && (tm.live(l) && tm.live(r))) == False{} : Bool}
  %Equal.sym(Bool, (tm.same_key(l, r) && False{}), False{}, tq.and_false_r(tm.same_key(l, r))) : {((_ && tm.incompat(tm.op.kind(l), tm.op.kind(r))) && (tm.live(l) && tm.live(r))) == False{} : Bool}
  {==}

def tq.both_eq.go(bx: Bool, +w: Nat, +x: Nat, +y: Nat,
                  +pbx: {Nat.is_eq(w, x) == bx : Bool},
                  +hne: {Nat.is_eq(x, y) == False{} : Bool}) -> {(bx && Nat.is_eq(w, y)) == False{} : Bool}:
  match bx:
    case False{}:
      {==}
    case True{}:
      %Equal.sym(Nat, w, x, nat_is_eq_eq(w, x, pbx)) : {Nat.is_eq(_, y) == False{} : Bool}
      hne

def tq.win_swap(a: Bool, b: Bool, +il: Nat, +ir: Nat,
                +hab: {(a && b) == False{} : Bool}) -> {tm.plan.win(a, b, il, ir) == tm.plan.win(b, a, ir, il) : tm.Plan}:
  match a:
    case True{}:
      match b:
        case True{}:
          absurd({tm.plan.win(True{}, True{}, il, ir) == tm.plan.win(True{}, True{}, ir, il) : tm.Plan}, ft_empty(Equal.sym(Bool, True{}, False{}, hab)))
        case False{}:
          {==}
    case False{}:
      match b:
        case True{}:
          {==}
        case False{}:
          {==}

def tq.act_ne_of(+l: tm.Op, +r: tm.Op, +h: {tm.conflict(l, r) == True{} : Bool}) -> {Nat.is_eq(tm.op.act(l), tm.op.act(r)) == False{} : Bool}:
  not_true_false(Nat.is_eq(tm.op.act(l), tm.op.act(r)),
                 and_r(tm.same_key(l, r), tm.act_ne(l, r),
                       and_l(tm.same_key(l, r) && tm.act_ne(l, r), tm.incompat(tm.op.kind(l), tm.op.kind(r)),
                             and_l((tm.same_key(l, r) && tm.act_ne(l, r)) && tm.incompat(tm.op.kind(l), tm.op.kind(r)), tm.live(l) && tm.live(r), h))))

def tq.pick_swap(c: Bool, +l: tm.Op, +r: tm.Op, +w: Nat,
                 +hc: {c == tm.conflict(l, r) : Bool}) -> {tm.plan.pick(c, l, r, w) == tm.plan.pick(c, r, l, w) : tm.Plan}:
  match c:
    case False{}:
      {==}
    case True{}:
      tq.win_swap(Nat.is_eq(w, tm.op.act(l)), Nat.is_eq(w, tm.op.act(r)), tm.op.id(l), tm.op.id(r),
                  tq.both_eq.go(Nat.is_eq(w, tm.op.act(l)), w, tm.op.act(l), tm.op.act(r), {==},
                                tq.act_ne_of(l, r, Equal.sym(Bool, True{}, tm.conflict(l, r), hc))))

def Laws.plan_order_independent(l, r, w):
  %tq.conflict_sym(l, r) : {tm.plan.pick(tm.conflict(l, r), l, r, w) == tm.plan.pick(_, r, l, w) : tm.Plan}
  tq.pick_swap(tm.conflict(l, r), l, r, w, {==})

def tq.zero_ne(+o: tm.Op, +h: {tm.live(o) == True{} : Bool}) -> {Nat.is_eq(0n, tm.op.act(o)) == False{} : Bool}:
  %tq.eq_sym(tm.op.act(o), 0n) : {_ == False{} : Bool}
  not_true_false(Nat.is_eq(tm.op.act(o), 0n),
                 and_r(tm.nz(tm.op.date(o)) && tm.nz(tm.op.target(o)), tm.nz(tm.op.act(o)), h))

def tq.win_ff(a: Bool, b: Bool, +il: Nat, +ir: Nat,
              +ha: {a == False{} : Bool}, +hb: {b == False{} : Bool}) -> {tm.plan.win(a, b, il, ir) == tm.Withheld{} : tm.Plan}:
  match a:
    case True{}:
      absurd({tm.plan.win(True{}, b, il, ir) == tm.Withheld{} : tm.Plan}, ft_empty(Equal.sym(Bool, True{}, False{}, ha)))
    case False{}:
      match b:
        case True{}:
          absurd({tm.plan.win(False{}, True{}, il, ir) == tm.Withheld{} : tm.Plan}, ft_empty(Equal.sym(Bool, True{}, False{}, hb)))
        case False{}:
          {==}

def tq.withheld(c: Bool, +l: tm.Op, +r: tm.Op,
                +hc: {c == tm.conflict(l, r) : Bool},
                +h: {tm.conflict(l, r) == True{} : Bool}) -> {tm.plan.pick(c, l, r, 0n) == tm.Withheld{} : tm.Plan}:
  match c:
    case False{}:
      absurd({tm.plan.pick(False{}, l, r, 0n) == tm.Withheld{} : tm.Plan}, ft_empty(Equal.trans(Bool, False{}, tm.conflict(l, r), True{}, hc, h)))
    case True{}:
      tq.win_ff(Nat.is_eq(0n, tm.op.act(l)), Nat.is_eq(0n, tm.op.act(r)), tm.op.id(l), tm.op.id(r),
                tq.zero_ne(l, and_l(tm.live(l), tm.live(r), and_r((tm.same_key(l, r) && tm.act_ne(l, r)) && tm.incompat(tm.op.kind(l), tm.op.kind(r)), tm.live(l) && tm.live(r), h))),
                tq.zero_ne(r, and_r(tm.live(l), tm.live(r), and_r((tm.same_key(l, r) && tm.act_ne(l, r)) && tm.incompat(tm.op.kind(l), tm.op.kind(r)), tm.live(l) && tm.live(r), h))))

def Laws.conflict_withheld_without_precedence(l, r, h):
  tq.withheld(tm.conflict(l, r), l, r, {==}, h)

def tq.wlast(+l: tm.Op, +r: tm.Op, +w: Nat,
             +hc: {tm.conflict(l, r) == True{} : Bool},
             +hw: {Nat.is_eq(w, tm.op.act(l)) == True{} : Bool}) -> {tm.plan2(l, r, w) == tm.Last{tm.op.id(l)} : tm.Plan}:
  %Equal.sym(Bool, tm.conflict(l, r), True{}, hc) : {tm.plan.pick(_, l, r, w) == tm.Last{tm.op.id(l)} : tm.Plan}
  %Equal.sym(Bool, Nat.is_eq(w, tm.op.act(l)), True{}, hw) : {tm.plan.win(_, Nat.is_eq(w, tm.op.act(r)), tm.op.id(l), tm.op.id(r)) == tm.Last{tm.op.id(l)} : tm.Plan}
  {==}

def Laws.precedence_winner_last(l, r, w, hc, hw):
  tq.wlast(l, r, w, hc, hw)

def tq.wnone(+l: tm.Op, +r: tm.Op, +w: Nat,
             +hc: {tm.conflict(l, r) == True{} : Bool},
             +hl: {Nat.is_eq(w, tm.op.act(l)) == False{} : Bool},
             +hr: {Nat.is_eq(w, tm.op.act(r)) == False{} : Bool}) -> {tm.plan2(l, r, w) == tm.Withheld{} : tm.Plan}:
  %Equal.sym(Bool, tm.conflict(l, r), True{}, hc) : {tm.plan.pick(_, l, r, w) == tm.Withheld{} : tm.Plan}
  %Equal.sym(Bool, Nat.is_eq(w, tm.op.act(l)), False{}, hl) : {tm.plan.win(_, Nat.is_eq(w, tm.op.act(r)), tm.op.id(l), tm.op.id(r)) == tm.Withheld{} : tm.Plan}
  %Equal.sym(Bool, Nat.is_eq(w, tm.op.act(r)), False{}, hr) : {tm.plan.win(False{}, _, tm.op.id(l), tm.op.id(r)) == tm.Withheld{} : tm.Plan}
  {==}

def Laws.precedence_nonparticipant_withheld(l, r, w, hc, hl, hr):
  tq.wnone(l, r, w, hc, hl, hr)

# ---------------------------------------------------------------------------
# Point-in-time selection proofs (pq.*)
# ---------------------------------------------------------------------------

def Laws.successor_on_instant(o, i):
  %Equal.sym(Bool, Nat.is_le(i, i), True{}, nat_le_refl(i)) : {pit.at_instant(_) == pit.Successor{} : pit.St}
  {==}

def Laws.not_yet_before_instant(o, i, a, h):
  %Equal.sym(Bool, Nat.is_le(i, a), False{}, h) : {pit.at_instant(_) == pit.NotYet{} : pit.St}
  {==}

def pq.ai_true(bl: Bool, h: {pit.is_successor(pit.at_instant(bl)) == True{} : Bool}) -> {bl == True{} : Bool}:
  match bl:
    case True{}:
      {==}
    case False{}:
      absurd({False{} == True{} : Bool}, ft_empty(h))

def pq.ai_succ(+i: Nat, +b: Nat, h: {Nat.is_le(i, b) == True{} : Bool}) -> {pit.is_successor(pit.at_instant(Nat.is_le(i, b))) == True{} : Bool}:
  %Equal.sym(Bool, Nat.is_le(i, b), True{}, h) : {pit.is_successor(pit.at_instant(_)) == True{} : Bool}
  {==}

def pq.uk_ns(b: Bool) -> {pit.is_successor(pit.unres_known(b)) == False{} : Bool}:
  match b:
    case True{}:
      {==}
    case False{}:
      {==}

def pq.unres_ns(+act: pit.Inst, +a: Nat) -> {pit.is_successor(pit.unres_at(act, a)) == False{} : Bool}:
  match act:
    case pit.Known{+t}:
      pq.uk_ns(Nat.is_le(t, a))
    case pit.Unknown{}:
      {==}

def Laws.successor_persists(f, a, b, h1, h2):
  match f:
    case pit.Excl{+o}:
      absurd({pit.is_successor(pit.status(pit.Excl{o}, b)) == True{} : Bool}, ft_empty(h1))
    case pit.Committed{+o, +i}:
      pq.ai_succ(i, b, nat_le_trans(i, a, b, pq.ai_true(Nat.is_le(i, a), h1), h2))
    case pit.Benign{+o, +i}:
      pq.ai_succ(i, b, nat_le_trans(i, a, b, pq.ai_true(Nat.is_le(i, a), h1), h2))
    case pit.Unres{+o, +act}:
      absurd({pit.is_successor(pit.status(pit.Unres{o, act}, b)) == True{} : Bool},
             ft_empty(Equal.trans(Bool, False{}, pit.is_successor(pit.unres_at(act, a)), True{},
                                  Equal.sym(Bool, pit.is_successor(pit.unres_at(act, a)), False{}, pq.unres_ns(act, a)), h1)))

def Laws.unresolved_never_successor(o, act, a):
  pq.unres_ns(act, a)

def Laws.unknown_activation_never_not_yet(o, a):
  {==}

def pq.le_flip(+x: Nat, +y: Nat, +hne: {Nat.is_eq(x, y) == False{} : Bool}) -> {Nat.is_le(x, y) == Bool.not(Nat.is_le(y, x)) : Bool}:
  match x:
    case 0n:
      match y:
        case 0n:
          absurd({Nat.is_le(0n, 0n) == Bool.not(Nat.is_le(0n, 0n)) : Bool}, ft_empty(Equal.sym(Bool, True{}, False{}, hne)))
        case 1n+q:
          {==}
    case 1n+p:
      match y:
        case 0n:
          {==}
        case 1n+q:
          pq.le_flip(p, q, hne)

def pq.go2(l1: Bool, l2: Bool, +a: pit.Fact, +b: pit.Fact,
           +h: {l1 == Bool.not(l2) : Bool}) -> {pit.select2.go(False{}, l1, a, b) == pit.select2.go(False{}, l2, b, a) : pit.Sel}:
  match l2:
    case True{}:
      %Equal.sym(Bool, l1, False{}, h) : {pit.select2.go(False{}, _, a, b) == pit.select2.go(False{}, True{}, b, a) : pit.Sel}
      {==}
    case False{}:
      %Equal.sym(Bool, l1, True{}, h) : {pit.select2.go(False{}, _, a, b) == pit.select2.go(False{}, False{}, b, a) : pit.Sel}
      {==}

def pq.sel_sw(e: Bool, +a: pit.Fact, +b: pit.Fact,
              +he: {e == Nat.is_eq(pit.order(a), pit.order(b)) : Bool})
           -> {pit.select2.go(e, Nat.is_le(pit.order(a), pit.order(b)), a, b) == pit.select2.go(e, Nat.is_le(pit.order(b), pit.order(a)), b, a) : pit.Sel}:
  match e:
    case True{}:
      {==}
    case False{}:
      pq.go2(Nat.is_le(pit.order(a), pit.order(b)), Nat.is_le(pit.order(b), pit.order(a)), a, b,
             pq.le_flip(pit.order(a), pit.order(b), Equal.sym(Bool, False{}, Nat.is_eq(pit.order(a), pit.order(b)), he)))

def Laws.select_order_independent(x, y):
  %tq.eq_sym(pit.order(x), pit.order(y)) : {pit.select2(x, y) == pit.select2.go(_, Nat.is_le(pit.order(y), pit.order(x)), y, x) : pit.Sel}
  pq.sel_sw(Nat.is_eq(pit.order(x), pit.order(y)), x, y, {==})

# ---------------------------------------------------------------------------
# Address-closed legal-state proofs (lq.*)
# ---------------------------------------------------------------------------

def lq.tr(+u: Nat, +v: Nat, +es: +List<ls.Entry>, e: {u == v : Nat},
          h: {ls.locus_ok(v, es) == True{} : Bool}) -> {ls.locus_ok(u, es) == True{} : Bool}:
  %Equal.sym(Nat, u, v, e) : {ls.locus_ok(_, es) == True{} : Bool}
  h

def lq.ok(us: +List<Nat>, +u: Nat, +es: +List<ls.Entry>,
          +hp: {ls.all_ok(us, es) == True{} : Bool},
          +hm: {ls.mem_nat(u, us) == True{} : Bool}) -> {ls.locus_ok(u, es) == True{} : Bool}:
  match us:
    case Nil{}:
      absurd({ls.locus_ok(u, es) == True{} : Bool}, ft_empty(hm))
    case Con{+v, +t}:
      or_elim({ls.locus_ok(u, es) == True{} : Bool}, Nat.is_eq(u, v), ls.mem_nat(u, t), hm,
              l => lq.tr(u, v, es, nat_is_eq_eq(u, v, l), and_l(ls.locus_ok(v, es), ls.all_ok(t, es), hp)),
              r => lq.ok(t, u, es, and_r(ls.locus_ok(v, es), ls.all_ok(t, es), hp), r))

def Laws.produced_locus_partitioned(us, es, u, h1, h2):
  lq.ok(us, u, es, and_l(ls.all_ok(us, es), ls.closed(es, us), h1), h2)

def lq.false_of(b: Bool, f: {b == True{} : Bool} -> Empty) -> {b == False{} : Bool}:
  match b:
    case True{}:
      absurd({True{} == False{} : Bool}, f({==}))
    case False{}:
      {==}

def lq.c0(+u: Nat, +es: +List<ls.Entry>, h: {ls.count(u, es) == 0n : Nat},
          x: {Nat.is_eq(ls.count(u, es), 1n) == True{} : Bool}) -> {False{} == True{} : Bool}:
  %h : {Nat.is_eq(_, 1n) == True{} : Bool}
  x

def Laws.missing_locus_not_produced(us, es, u, h1, h2):
  lq.false_of(ls.produced(us, es),
              p => ft_empty(lq.c0(u, es, h2,
                                  and_l(Nat.is_eq(ls.count(u, es), 1n), ls.all_decided(u, es),
                                        lq.ok(us, u, es, and_l(ls.all_ok(us, es), ls.closed(es, us), p), h1)))))

def Laws.unresolved_locus_not_produced(us, es, u, h1, h2):
  lq.false_of(ls.produced(us, es),
              p => ft_empty(Equal.trans(Bool, False{}, ls.all_decided(u, es), True{},
                                        Equal.sym(Bool, ls.all_decided(u, es), False{}, h2),
                                        and_r(Nat.is_eq(ls.count(u, es), 1n), ls.all_decided(u, es),
                                              lq.ok(us, u, es, and_l(ls.all_ok(us, es), ls.closed(es, us), p), h1)))))

def Laws.stray_entry_not_produced(us, es, h):
  lq.false_of(ls.produced(us, es),
              p => ft_empty(Equal.trans(Bool, False{}, ls.closed(es, us), True{},
                                        Equal.sym(Bool, ls.closed(es, us), False{}, h),
                                        and_r(ls.all_ok(us, es), ls.closed(es, us), p))))

def Laws.fragment_cannot_fill_full_slot(d):
  {==}

def Laws.fragment_fills_only_its_domain(d1, d2, h):
  nat_is_eq_eq(d1, d2, h)

# ---------------------------------------------------------------------------
# Selected legal-state cut proofs (cq.*)
# ---------------------------------------------------------------------------

def Laws.cut_inactive_before_instant(e, ok, b, q, l, f1, h):
  %Equal.sym(Bool, Nat.is_le(e, q), False{}, h) : {cut.disp.act(_, ok, Nat.is_eq(e, l), f1) == cut.Inactive{} : cut.Disp}
  {==}

def cq.sel_act(a: Bool, ok: Bool, ee: Bool, f1: Bool) -> {cut.is_sel(cut.disp.act(a, ok, ee, f1)) == (f1 && ((a && ok) && ee)) : Bool}:
  match a:
    case True{}:
      match ok:
        case True{}:
          match ee:
            case True{}:
              match f1:
                case True{}:
                  {==}
                case False{}:
                  {==}
            case False{}:
              match f1:
                case True{}:
                  {==}
                case False{}:
                  {==}
        case False{}:
          match f1:
            case True{}:
              {==}
            case False{}:
              {==}
    case False{}:
      match f1:
        case True{}:
          {==}
        case False{}:
          {==}

def cq.sel(+c: cut.Cand, +q: Nat, +l: Nat, +f1: Bool) -> {cut.is_sel(cut.disp(c, q, l, f1)) == (f1 && cut.hit(c, q, l)) : Bool}:
  match c:
    case cut.Cand{+e, +ok, +b}:
      cq.sel_act(Nat.is_le(e, q), ok, Nat.is_eq(e, l), f1)

def cq.cg(f1: Bool, +h: Bool, +n: Nat) -> {cut.cnt(f1 && h, cut.gate(f1, n)) == cut.gate(f1, cut.cnt(h, n)) : Nat}:
  match f1:
    case True{}:
      {==}
    case False{}:
      {==}

def cq.gate0(f1: Bool) -> {0n == cut.gate(f1, 0n) : Nat}:
  match f1:
    case True{}:
      {==}
    case False{}:
      {==}

# the selected count is the frontier size when the frontier is one, else 0
def cq.count(cs: +List<cut.Cand>, +q: Nat, +l: Nat, +f1: Bool) -> {cut.nseld(cut.disps(cs, q, l, f1)) == cut.gate(f1, cut.fc(cs, q, l)) : Nat}:
  match cs:
    case Nil{}:
      cq.gate0(f1)
    case Con{+c, +t}:
      %Equal.sym(Bool, cut.is_sel(cut.disp(c, q, l, f1)), f1 && cut.hit(c, q, l), cq.sel(c, q, l, f1)) : {cut.cnt(_, cut.nseld(cut.disps(t, q, l, f1))) == cut.gate(f1, cut.cnt(cut.hit(c, q, l), cut.fc(t, q, l))) : Nat}
      %Equal.sym(Nat, cut.nseld(cut.disps(t, q, l, f1)), cut.gate(f1, cut.fc(t, q, l)), cq.count(t, q, l, f1)) : {cut.cnt(f1 && cut.hit(c, q, l), _) == cut.gate(f1, cut.cnt(cut.hit(c, q, l), cut.fc(t, q, l))) : Nat}
      cq.cg(f1, cut.hit(c, q, l), cut.fc(t, q, l))

def cq.g1(+n: Nat) -> {Nat.is_le(cut.gate(cut.one(n), n), 1n) == True{} : Bool}:
  match n:
    case 0n:
      {==}
    case 1n+k:
      match k:
        case 0n:
          {==}
        case 1n+j:
          {==}

def Laws.cut_at_most_one_selected(cs, q):
  %Equal.sym(Nat, cut.nseld(cut.at(cs, q)), cut.gate(cut.one(cut.fc(cs, q, cut.latest(cs, q))), cut.fc(cs, q, cut.latest(cs, q))),
             cq.count(cs, q, cut.latest(cs, q), cut.one(cut.fc(cs, q, cut.latest(cs, q))))) : {Nat.is_le(_, 1n) == True{} : Bool}
  cq.g1(cut.fc(cs, q, cut.latest(cs, q)))

def cq.g2(+n: Nat, h: {Nat.is_le(2n, n) == True{} : Bool}) -> {cut.gate(cut.one(n), n) == 0n : Nat}:
  match n:
    case 0n:
      absurd({cut.gate(cut.one(0n), 0n) == 0n : Nat}, ft_empty(h))
    case 1n+k:
      match k:
        case 0n:
          absurd({cut.gate(cut.one(1n), 1n) == 0n : Nat}, ft_empty(h))
        case 1n+j:
          {==}

def Laws.cut_equal_rank_selects_none(cs, q, h):
  %Equal.sym(Nat, cut.nseld(cut.at(cs, q)), cut.gate(cut.one(cut.fc(cs, q, cut.latest(cs, q))), cut.fc(cs, q, cut.latest(cs, q))),
             cq.count(cs, q, cut.latest(cs, q), cut.one(cut.fc(cs, q, cut.latest(cs, q))))) : {_ == 0n : Nat}
  cq.g2(cut.fc(cs, q, cut.latest(cs, q)), h)

# --- base retained strictly before the snapshot instant ---------------------

def cq.r_anyun(+n: Nat, +q: Nat, +h: {Nat.is_le((1n + n : Nat), q) == False{} : Bool}) -> {cut.anyun(cut.two(n), q) == False{} : Bool}:
  %Equal.sym(Bool, Nat.is_le(0n, q), True{}, nat_le_0(q)) : {((_ && False{}) || ((Nat.is_le((1n + n : Nat), q) && False{}) || False{})) == False{} : Bool}
  %Equal.sym(Bool, Nat.is_le((1n + n : Nat), q), False{}, h) : {((True{} && False{}) || ((_ && False{}) || False{})) == False{} : Bool}
  {==}

def cq.r_latest(+n: Nat, +q: Nat, +h: {Nat.is_le((1n + n : Nat), q) == False{} : Bool}) -> {cut.latest(cut.two(n), q) == 0n : Nat}:
  %Equal.sym(Bool, Nat.is_le(0n, q), True{}, nat_le_0(q)) : {cut.latest.hit(_ && True{}, 0n, cut.latest.hit(Nat.is_le((1n + n : Nat), q) && True{}, (1n + n : Nat), 0n)) == 0n : Nat}
  %Equal.sym(Bool, Nat.is_le((1n + n : Nat), q), False{}, h) : {cut.latest.hit(True{} && True{}, 0n, cut.latest.hit(_ && True{}, (1n + n : Nat), 0n)) == 0n : Nat}
  {==}

def cq.r_fc(+n: Nat, +q: Nat, +h: {Nat.is_le((1n + n : Nat), q) == False{} : Bool}) -> {cut.fc(cut.two(n), q, 0n) == 1n : Nat}:
  %Equal.sym(Bool, Nat.is_le(0n, q), True{}, nat_le_0(q)) : {cut.cnt(((_ && True{}) && Nat.is_eq(0n, 0n)), cut.cnt(((Nat.is_le((1n + n : Nat), q) && True{}) && Nat.is_eq((1n + n : Nat), 0n)), 0n)) == 1n : Nat}
  %Equal.sym(Bool, Nat.is_le((1n + n : Nat), q), False{}, h) : {cut.cnt(((True{} && True{}) && Nat.is_eq(0n, 0n)), cut.cnt(((_ && True{}) && Nat.is_eq((1n + n : Nat), 0n)), 0n)) == 1n : Nat}
  {==}

def cq.r_fbase(+n: Nat, +q: Nat) -> {cut.fbase(cut.two(n), q, 0n) == True{} : Bool}:
  %Equal.sym(Bool, Nat.is_le(0n, q), True{}, nat_le_0(q)) : {((((_ && True{}) && Nat.is_eq(0n, 0n)) && True{}) || cut.fbase(cut.Cand{(1n + n : Nat), True{}, False{}} <> Nil{}, q, 0n)) == True{} : Bool}
  {==}

def cq.retain(+n: Nat, +q: Nat, +h: {Nat.is_le((1n + n : Nat), q) == False{} : Bool}) -> {cut.out(cut.two(n), q) == cut.ORetain{} : cut.Out}:
  %Equal.sym(Nat, cut.latest(cut.two(n), q), 0n, cq.r_latest(n, q, h)) : {cut.out.go(cut.anyun(cut.two(n), q), cut.fc(cut.two(n), q, _), cut.fbase(cut.two(n), q, _)) == cut.ORetain{} : cut.Out}
  %Equal.sym(Bool, cut.anyun(cut.two(n), q), False{}, cq.r_anyun(n, q, h)) : {cut.out.go(_, cut.fc(cut.two(n), q, 0n), cut.fbase(cut.two(n), q, 0n)) == cut.ORetain{} : cut.Out}
  %Equal.sym(Nat, cut.fc(cut.two(n), q, 0n), 1n, cq.r_fc(n, q, h)) : {cut.out.go(False{}, _, cut.fbase(cut.two(n), q, 0n)) == cut.ORetain{} : cut.Out}
  %Equal.sym(Bool, cut.fbase(cut.two(n), q, 0n), True{}, cq.r_fbase(n, q)) : {cut.out.go(False{}, 1n, _) == cut.ORetain{} : cut.Out}
  {==}

def Laws.cut_base_retained_before_instant(n, q, h):
  cq.retain(n, q, h)

# --- the snapshot is the selected successor on its instant ------------------

def cq.s_anyun(+n: Nat) -> {cut.anyun(cut.two(n), (1n + n : Nat)) == False{} : Bool}:
  %Equal.sym(Bool, Nat.is_le((1n + n : Nat), (1n + n : Nat)), True{}, nat_le_refl((1n + n : Nat))) : {((Nat.is_le(0n, (1n + n : Nat)) && False{}) || ((_ && False{}) || False{})) == False{} : Bool}
  {==}

def cq.s_latest(+n: Nat) -> {cut.latest(cut.two(n), (1n + n : Nat)) == (1n + n : Nat) : Nat}:
  %Equal.sym(Bool, Nat.is_le((1n + n : Nat), (1n + n : Nat)), True{}, nat_le_refl((1n + n : Nat))) : {cut.latest.hit(Nat.is_le(0n, (1n + n : Nat)) && True{}, 0n, cut.latest.hit(_ && True{}, (1n + n : Nat), 0n)) == (1n + n : Nat) : Nat}
  {==}

def cq.s_hit1(+n: Nat) -> {cut.hit(cut.Cand{(1n + n : Nat), True{}, False{}}, (1n + n : Nat), (1n + n : Nat)) == True{} : Bool}:
  %Equal.sym(Bool, Nat.is_le((1n + n : Nat), (1n + n : Nat)), True{}, nat_le_refl((1n + n : Nat))) : {((_ && True{}) && Nat.is_eq((1n + n : Nat), (1n + n : Nat))) == True{} : Bool}
  %Equal.sym(Bool, Nat.is_eq((1n + n : Nat), (1n + n : Nat)), True{}, nat_is_eq_refl((1n + n : Nat))) : {((True{} && True{}) && _) == True{} : Bool}
  {==}

def cq.s_fc(+n: Nat) -> {cut.fc(cut.two(n), (1n + n : Nat), (1n + n : Nat)) == 1n : Nat}:
  %Equal.sym(Bool, cut.hit(cut.Cand{(1n + n : Nat), True{}, False{}}, (1n + n : Nat), (1n + n : Nat)), True{}, cq.s_hit1(n)) : {cut.cnt(cut.hit(cut.Cand{0n, True{}, True{}}, (1n + n : Nat), (1n + n : Nat)), cut.cnt(_, 0n)) == 1n : Nat}
  {==}

def cq.s_fbase(+n: Nat) -> {cut.fbase(cut.two(n), (1n + n : Nat), (1n + n : Nat)) == False{} : Bool}:
  %Equal.sym(Bool, cut.hit(cut.Cand{(1n + n : Nat), True{}, False{}}, (1n + n : Nat), (1n + n : Nat)), True{}, cq.s_hit1(n)) : {((cut.hit(cut.Cand{0n, True{}, True{}}, (1n + n : Nat), (1n + n : Nat)) && True{}) || ((_ && False{}) || False{})) == False{} : Bool}
  {==}

def Laws.cut_successor_on_instant(n):
  %Equal.sym(Nat, cut.latest(cut.two(n), (1n + n : Nat)), (1n + n : Nat), cq.s_latest(n)) : {cut.out.go(cut.anyun(cut.two(n), (1n + n : Nat)), cut.fc(cut.two(n), (1n + n : Nat), _), cut.fbase(cut.two(n), (1n + n : Nat), _)) == cut.OSelected{} : cut.Out}
  %Equal.sym(Bool, cut.anyun(cut.two(n), (1n + n : Nat)), False{}, cq.s_anyun(n)) : {cut.out.go(_, cut.fc(cut.two(n), (1n + n : Nat), (1n + n : Nat)), cut.fbase(cut.two(n), (1n + n : Nat), (1n + n : Nat))) == cut.OSelected{} : cut.Out}
  %Equal.sym(Nat, cut.fc(cut.two(n), (1n + n : Nat), (1n + n : Nat)), 1n, cq.s_fc(n)) : {cut.out.go(False{}, _, cut.fbase(cut.two(n), (1n + n : Nat), (1n + n : Nat))) == cut.OSelected{} : cut.Out}
  %Equal.sym(Bool, cut.fbase(cut.two(n), (1n + n : Nat), (1n + n : Nat)), False{}, cq.s_fbase(n)) : {cut.out.go(False{}, 1n, _) == cut.OSelected{} : cut.Out}
  {==}

# ---------------------------------------------------------------------------
# Temporary activation and cessation proofs (rq.*)
# ---------------------------------------------------------------------------

# the base state is the background frontier of tw at every day
def rq.bg0(+e: Nat, +x: Nat, +s: Nat, +q: Nat) -> {rl.best(rl.tw(e, x, s), q, False{}) == rl.BOne{rl.V{0n, 0n, 0n, False{}, 0n}} : rl.Best}:
  %Equal.sym(Bool, Nat.is_le(0n, q), True{}, nat_le_0(q)) : {rl.step(_ && (Bool.not(_) || True{}), rl.BNone{}, rl.V{0n, 0n, 0n, False{}, 0n}) == rl.BOne{rl.V{0n, 0n, 0n, False{}, 0n}} : rl.Best}
  {==}

def rq.ov_ny(+e: Nat, +x: Nat, +s: Nat, +q: Nat, +h: {Nat.is_le(e, q) == False{} : Bool}) -> {rl.best(rl.tw(e, x, s), q, True{}) == rl.BNone{} : rl.Best}:
  %Equal.sym(Bool, Nat.is_le(e, q), False{}, h) : {rl.step(_ && (Bool.not(Nat.is_le(x, q)) || Nat.is_eq(x, 0n)), rl.BNone{}, rl.V{1n, e, x, True{}, s}) == rl.BNone{} : rl.Best}
  {==}

def rq.not_yet(+e: Nat, +x: Nat, +s: Nat, +q: Nat, +h: {Nat.is_le(e, q) == False{} : Bool}) -> {rl.sel(rl.tw(e, x, s), q) == rl.RPick{0n} : rl.R}:
  %Equal.sym(rl.Best, rl.best(rl.tw(e, x, s), q, True{}), rl.BNone{}, rq.ov_ny(e, x, s, q, h)) : {rl.sel.go(_, rl.best(rl.tw(e, x, s), q, False{})) == rl.RPick{0n} : rl.R}
  %Equal.sym(rl.Best, rl.best(rl.tw(e, x, s), q, False{}), rl.BOne{rl.V{0n, 0n, 0n, False{}, 0n}}, rq.bg0(e, x, s, q)) : {rl.sel.go(rl.BNone{}, _) == rl.RPick{0n} : rl.R}
  {==}

def Laws.temporary_not_yet_before_activation(e, x, s, q, h):
  rq.not_yet(e, x, s, q, h)

def rq.ov_in(+e: Nat, +x: Nat, +s: Nat, +q: Nat,
             +he: {Nat.is_le(e, q) == True{} : Bool},
             +hx: {Nat.is_le(x, q) == False{} : Bool}) -> {rl.best(rl.tw(e, x, s), q, True{}) == rl.BOne{rl.V{1n, e, x, True{}, s}} : rl.Best}:
  %Equal.sym(Bool, Nat.is_le(e, q), True{}, he) : {rl.step(_ && (Bool.not(Nat.is_le(x, q)) || Nat.is_eq(x, 0n)), rl.BNone{}, rl.V{1n, e, x, True{}, s}) == rl.BOne{rl.V{1n, e, x, True{}, s}} : rl.Best}
  %Equal.sym(Bool, Nat.is_le(x, q), False{}, hx) : {rl.step(True{} && (Bool.not(_) || Nat.is_eq(x, 0n)), rl.BNone{}, rl.V{1n, e, x, True{}, s}) == rl.BOne{rl.V{1n, e, x, True{}, s}} : rl.Best}
  {==}

# the base state (effective 0n) never supersedes the overlay
def rq.nosup(+e: Nat, +x: Nat, +s: Nat) -> {rl.supersedes(rl.V{1n, e, x, True{}, s}, rl.V{0n, 0n, 0n, False{}, 0n}) == False{} : Bool}:
  %Equal.sym(Bool, Nat.is_le(0n, e), True{}, nat_le_0(e)) : {(Bool.not(_) && rl.sup_rest(rl.V{1n, e, x, True{}, s}, rl.V{0n, 0n, 0n, False{}, 0n})) == False{} : Bool}
  {==}

def rq.window(+e: Nat, +x: Nat, +s: Nat, +q: Nat,
              +he: {Nat.is_le(e, q) == True{} : Bool},
              +hx: {Nat.is_le(x, q) == False{} : Bool}) -> {rl.sel(rl.tw(e, x, s), q) == rl.RPick{1n} : rl.R}:
  %Equal.sym(rl.Best, rl.best(rl.tw(e, x, s), q, True{}), rl.BOne{rl.V{1n, e, x, True{}, s}}, rq.ov_in(e, x, s, q, he, hx)) : {rl.sel.go(_, rl.best(rl.tw(e, x, s), q, False{})) == rl.RPick{1n} : rl.R}
  %Equal.sym(rl.Best, rl.best(rl.tw(e, x, s), q, False{}), rl.BOne{rl.V{0n, 0n, 0n, False{}, 0n}}, rq.bg0(e, x, s, q)) : {rl.sel.go(rl.BOne{rl.V{1n, e, x, True{}, s}}, _) == rl.RPick{1n} : rl.R}
  %Equal.sym(Bool, rl.supersedes(rl.V{1n, e, x, True{}, s}, rl.V{0n, 0n, 0n, False{}, 0n}), False{}, rq.nosup(e, x, s)) : {rl.sel.pick(_, rl.V{1n, e, x, True{}, s}, rl.V{0n, 0n, 0n, False{}, 0n}) == rl.RPick{1n} : rl.R}
  {==}

def Laws.temporary_governs_in_window(e, x, s, q, he, hx):
  rq.window(e, x, s, q, he, hx)

# --- cessation ---------------------------------------------------------------

def rq.andf(b: Bool) -> {(b && False{}) == False{} : Bool}:
  match b:
    case True{}:
      {==}
    case False{}:
      {==}

def rq.expired_in(+e: Nat, +x: Nat, +q: Nat,
                  +h: {(rl.nz(x) && Nat.is_le(x, q)) == True{} : Bool}) -> {(Nat.is_le(e, q) && (Bool.not(Nat.is_le(x, q)) || Nat.is_eq(x, 0n))) == False{} : Bool}:
  %Equal.sym(Bool, Nat.is_le(x, q), True{}, and_r(rl.nz(x), Nat.is_le(x, q), h)) : {(Nat.is_le(e, q) && (Bool.not(_) || Nat.is_eq(x, 0n))) == False{} : Bool}
  %Equal.sym(Bool, Nat.is_eq(x, 0n), False{}, not_true_false(Nat.is_eq(x, 0n), and_l(rl.nz(x), Nat.is_le(x, q), h))) : {(Nat.is_le(e, q) && (False{} || _)) == False{} : Bool}
  rq.andf(Nat.is_le(e, q))

# an expired temporary version (or a permanent one) is not in the overlay
def rq.excl(+v: rl.V, +q: Nat,
            +h: {(Bool.not(rl.v.temp(v)) || (rl.nz(rl.v.exp(v)) && Nat.is_le(rl.v.exp(v), q))) == True{} : Bool}) -> {(rl.v.temp(v) && rl.elig(v, q)) == False{} : Bool}:
  match v:
    case rl.V{+i, +e, +x, +t, +s}:
      match t:
        case False{}:
          {==}
        case True{}:
          rq.expired_in(e, x, q, h)

def rq.ov_none(vs: +List<rl.V>, +q: Nat, +acc: rl.Best,
               +h: {rl.all_expired(vs, q) == True{} : Bool}) -> {rl.best.go(vs, q, True{}, acc) == acc : rl.Best}:
  match vs:
    case Nil{}:
      {==}
    case Con{+v, +t}:
      %Equal.sym(Bool, rl.v.temp(v) && rl.elig(v, q), False{},
                 rq.excl(v, q, and_l(Bool.not(rl.v.temp(v)) || (rl.nz(rl.v.exp(v)) && Nat.is_le(rl.v.exp(v), q)), rl.all_expired(t, q), h))) : {rl.best.go(t, q, True{}, rl.step(_, acc, v)) == acc : rl.Best}
      rq.ov_none(t, q, acc, and_r(Bool.not(rl.v.temp(v)) || (rl.nz(rl.v.exp(v)) && Nat.is_le(rl.v.exp(v), q)), rl.all_expired(t, q), h))

def rq.cease(+vs: +List<rl.V>, +q: Nat, +h: {rl.all_expired(vs, q) == True{} : Bool}) -> {rl.sel(vs, q) == rl.bsel(vs, q) : rl.R}:
  %Equal.sym(rl.Best, rl.best(vs, q, True{}), rl.BNone{}, rq.ov_none(vs, q, rl.BNone{}, h)) : {rl.sel.go(_, rl.best(vs, q, False{})) == rl.bsel(vs, q) : rl.R}
  {==}

def Laws.cessation_is_background_selection(vs, q, h):
  rq.cease(vs, q, h)

# ---------------------------------------------------------------------------
# Sorted insertion proofs (iq.*)
# ---------------------------------------------------------------------------

def iq.len_go(b: Bool, +c: si.C, +t: +List<si.C>, +x: si.C,
              +ih: {si.len(si.ins(t, x)) == (1n + si.len(t) : Nat) : Nat}) -> {si.len(si.ins.go(b, c, t, x, si.ins(t, x))) == (1n + (1n + si.len(t) : Nat) : Nat) : Nat}:
  match b:
    case True{}:
      {==}
    case False{}:
      %Equal.sym(Nat, si.len(si.ins(t, x)), (1n + si.len(t) : Nat), ih) : {(1n + _ : Nat) == (1n + (1n + si.len(t) : Nat) : Nat) : Nat}
      {==}

def iq.len(cs: +List<si.C>, +x: si.C) -> {si.len(si.ins(cs, x)) == (1n + si.len(cs) : Nat) : Nat}:
  match cs:
    case Nil{}:
      {==}
    case Con{+c, +t}:
      iq.len_go(si.before(c, x), c, t, x, iq.len(t, x))

def Laws.ins_length(cs, x):
  iq.len(cs, x)

def iq.rm_self(+x: si.C, +r: +List<si.C>, +rest: +List<si.C>) -> {si.rm1.go(Nat.is_eq(si.c.id(x), si.c.id(x)), x, r, rest) == r : +List<si.C>}:
  %Equal.sym(Bool, Nat.is_eq(si.c.id(x), si.c.id(x)), True{}, nat_is_eq_refl(si.c.id(x))) : {si.rm1.go(_, x, r, rest) == r : +List<si.C>}
  {==}

def iq.cons_go(b: Bool, +c: si.C, +t: +List<si.C>, +x: si.C,
               +hc: {Nat.is_eq(si.c.id(c), si.c.id(x)) == False{} : Bool},
               +ih: {si.rm1(si.ins(t, x), si.c.id(x)) == t : +List<si.C>}) -> {si.rm1(si.ins.go(b, c, t, x, si.ins(t, x)), si.c.id(x)) == Con{c, t} : +List<si.C>}:
  match b:
    case True{}:
      iq.rm_self(x, Con{c, t}, si.rm1(Con{c, t}, si.c.id(x)))
    case False{}:
      %Equal.sym(Bool, Nat.is_eq(si.c.id(c), si.c.id(x)), False{}, hc) : {si.rm1.go(_, c, si.ins(t, x), si.rm1(si.ins(t, x), si.c.id(x))) == Con{c, t} : +List<si.C>}
      %Equal.sym(+List<si.C>, si.rm1(si.ins(t, x), si.c.id(x)), t, ih) : {Con{c, _} == Con{c, t} : +List<si.C>}
      {==}

def iq.cons(cs: +List<si.C>, +x: si.C, +h: {si.mem_id(cs, si.c.id(x)) == False{} : Bool}) -> {si.rm1(si.ins(cs, x), si.c.id(x)) == cs : +List<si.C>}:
  match cs:
    case Nil{}:
      iq.rm_self(x, Nil{}, si.rm1(Nil{}, si.c.id(x)))
    case Con{+c, +t}:
      iq.cons_go(si.before(c, x), c, t, x,
                 or_false_l(Nat.is_eq(si.c.id(c), si.c.id(x)), si.mem_id(t, si.c.id(x)), h),
                 iq.cons(t, x, or_false_r(Nat.is_eq(si.c.id(c), si.c.id(x)), si.mem_id(t, si.c.id(x)), h)))

def Laws.ins_conserves_siblings(cs, x, h):
  iq.cons(cs, x, h)

def iq.cnt0(xs: +List<si.C>, +i: Nat, +h: {si.mem_id(xs, i) == False{} : Bool}) -> {si.count_id(xs, i) == 0n : Nat}:
  match xs:
    case Nil{}:
      {==}
    case Con{+c, +t}:
      %Equal.sym(Bool, Nat.is_eq(si.c.id(c), i), False{}, or_false_l(Nat.is_eq(si.c.id(c), i), si.mem_id(t, i), h)) : {si.count_id.hit(_, si.count_id(t, i)) == 0n : Nat}
      iq.cnt0(t, i, or_false_r(Nat.is_eq(si.c.id(c), i), si.mem_id(t, i), h))

def iq.cnt_self(+x: si.C, +rest: +List<si.C>, +h: {si.mem_id(rest, si.c.id(x)) == False{} : Bool}) -> {si.count_id(Con{x, rest}, si.c.id(x)) == 1n : Nat}:
  %Equal.sym(Bool, Nat.is_eq(si.c.id(x), si.c.id(x)), True{}, nat_is_eq_refl(si.c.id(x))) : {si.count_id.hit(_, si.count_id(rest, si.c.id(x))) == 1n : Nat}
  %Equal.sym(Nat, si.count_id(rest, si.c.id(x)), 0n, iq.cnt0(rest, si.c.id(x), h)) : {si.count_id.hit(True{}, _) == 1n : Nat}
  {==}

def iq.once_go(b: Bool, +c: si.C, +t: +List<si.C>, +x: si.C,
               +h: {si.mem_id(Con{c, t}, si.c.id(x)) == False{} : Bool},
               +ih: {si.count_id(si.ins(t, x), si.c.id(x)) == 1n : Nat}) -> {si.count_id(si.ins.go(b, c, t, x, si.ins(t, x)), si.c.id(x)) == 1n : Nat}:
  match b:
    case True{}:
      iq.cnt_self(x, Con{c, t}, h)
    case False{}:
      %Equal.sym(Bool, Nat.is_eq(si.c.id(c), si.c.id(x)), False{}, or_false_l(Nat.is_eq(si.c.id(c), si.c.id(x)), si.mem_id(t, si.c.id(x)), h)) : {si.count_id.hit(_, si.count_id(si.ins(t, x), si.c.id(x))) == 1n : Nat}
      ih

def iq.once(cs: +List<si.C>, +x: si.C, +h: {si.mem_id(cs, si.c.id(x)) == False{} : Bool}) -> {si.count_id(si.ins(cs, x), si.c.id(x)) == 1n : Nat}:
  match cs:
    case Nil{}:
      iq.cnt_self(x, Nil{}, {==})
    case Con{+c, +t}:
      iq.once_go(si.before(c, x), c, t, x, h,
                 iq.once(t, x, or_false_r(Nat.is_eq(si.c.id(c), si.c.id(x)), si.mem_id(t, si.c.id(x)), h)))

def Laws.ins_lands_once(cs, x, h):
  iq.once(cs, x, h)

# --- insertion keeps a sorted kind run sorted --------------------------------

def iq.le_flip(+a: Nat, +b: Nat, +h: {Nat.is_le(a, b) == False{} : Bool}) -> {Nat.is_le(b, a) == True{} : Bool}:
  match a:
    case 0n:
      absurd({Nat.is_le(b, 0n) == True{} : Bool}, ft_empty(Equal.trans(Bool, False{}, Nat.is_le(0n, b), True{}, Equal.sym(Bool, Nat.is_le(0n, b), False{}, h), nat_le_0(b))))
    case 1n+p:
      match b:
        case 0n:
          nat_le_0((1n + p : Nat))
        case 1n+q:
          iq.le_flip(p, q, h)

def iq.w1(e: Bool, +m1: Nat, +m2: Nat, +y: Nat,
          +h12: {Nat.is_le(m1, m2) == True{} : Bool},
          +h: {(Bool.not(e) || Nat.is_le(m2, y)) == True{} : Bool}) -> {(Bool.not(e) || Nat.is_le(m1, y)) == True{} : Bool}:
  match e:
    case True{}:
      nat_le_trans(m1, m2, y, h12, h)
    case False{}:
      {==}

def iq.wk(+k: Nat, +m1: Nat, +m2: Nat, xs: +List<si.C>,
          +h12: {Nat.is_le(m1, m2) == True{} : Bool},
          +h: {si.all_ge(k, m2, xs) == True{} : Bool}) -> {si.all_ge(k, m1, xs) == True{} : Bool}:
  match xs:
    case Nil{}:
      {==}
    case Con{+c, +t}:
      and_true(Bool.not(Nat.is_eq(si.c.kind(c), k)) || Nat.is_le(m1, si.c.key(c)), si.all_ge(k, m1, t),
               iq.w1(Nat.is_eq(si.c.kind(c), k), m1, m2, si.c.key(c), h12,
                     and_l(Bool.not(Nat.is_eq(si.c.kind(c), k)) || Nat.is_le(m2, si.c.key(c)), si.all_ge(k, m2, t), h)),
               iq.wk(k, m1, m2, t, h12, and_r(Bool.not(Nat.is_eq(si.c.kind(c), k)) || Nat.is_le(m2, si.c.key(c)), si.all_ge(k, m2, t), h)))

def iq.gi_go(b: Bool, +k: Nat, +m: Nat, +c: si.C, +t: +List<si.C>, +x: si.C,
             +hx: {(Bool.not(Nat.is_eq(si.c.kind(x), k)) || Nat.is_le(m, si.c.key(x))) == True{} : Bool},
             +h: {si.all_ge(k, m, Con{c, t}) == True{} : Bool},
             +ih: {si.all_ge(k, m, si.ins(t, x)) == True{} : Bool}) -> {si.all_ge(k, m, si.ins.go(b, c, t, x, si.ins(t, x))) == True{} : Bool}:
  match b:
    case True{}:
      and_true(Bool.not(Nat.is_eq(si.c.kind(x), k)) || Nat.is_le(m, si.c.key(x)), si.all_ge(k, m, Con{c, t}), hx, h)
    case False{}:
      and_true(Bool.not(Nat.is_eq(si.c.kind(c), k)) || Nat.is_le(m, si.c.key(c)), si.all_ge(k, m, si.ins(t, x)),
               and_l(Bool.not(Nat.is_eq(si.c.kind(c), k)) || Nat.is_le(m, si.c.key(c)), si.all_ge(k, m, t), h), ih)

def iq.gi(+k: Nat, +m: Nat, cs: +List<si.C>, +x: si.C,
          +hx: {(Bool.not(Nat.is_eq(si.c.kind(x), k)) || Nat.is_le(m, si.c.key(x))) == True{} : Bool},
          +h: {si.all_ge(k, m, cs) == True{} : Bool}) -> {si.all_ge(k, m, si.ins(cs, x)) == True{} : Bool}:
  match cs:
    case Nil{}:
      and_true(Bool.not(Nat.is_eq(si.c.kind(x), k)) || Nat.is_le(m, si.c.key(x)), True{}, hx, {==})
    case Con{+c, +t}:
      iq.gi_go(si.before(c, x), k, m, c, t, x, hx, h,
               iq.gi(k, m, t, x, hx, and_r(Bool.not(Nat.is_eq(si.c.kind(c), k)) || Nat.is_le(m, si.c.key(c)), si.all_ge(k, m, t), h)))

def iq.or_nf(e: Bool, +a: Bool, +he: {e == True{} : Bool},
             +h: {(Bool.not(e) || a) == True{} : Bool}) -> {a == True{} : Bool}:
  match e:
    case True{}:
      h
    case False{}:
      absurd({a == True{} : Bool}, ft_empty(he))

def iq.nf(y: Bool, +h: {Bool.not(y) == False{} : Bool}) -> {y == True{} : Bool}:
  match y:
    case True{}:
      {==}
    case False{}:
      absurd({False{} == True{} : Bool}, ft_empty(Equal.sym(Bool, True{}, False{}, h)))

def iq.andl_t(a: Bool, +b: Bool, +ha: {a == True{} : Bool},
              +h: {(a && b) == False{} : Bool}) -> {b == False{} : Bool}:
  match a:
    case True{}:
      h
    case False{}:
      absurd({b == False{} : Bool}, ft_empty(ha))

def iq.eqk(+a: Nat, +b: Nat, +e: {a == b : Nat}) -> {Nat.is_eq(a, b) == True{} : Bool}:
  %Equal.sym(Nat, a, b, e) : {Nat.is_eq(_, b) == True{} : Bool}
  nat_is_eq_refl(b)

def iq.first_t1(+k: Nat, +c: si.C, +t: +List<si.C>, +x: si.C,
                +ekx: {si.c.kind(x) == k : Nat},
                +hb: {si.before(c, x) == True{} : Bool},
                +h: {si.sorted(k, Con{c, t}) == True{} : Bool}) -> {si.all_ge(k, si.c.key(x), Con{c, t}) == True{} : Bool}:
  and_true(Bool.not(Nat.is_eq(si.c.kind(c), k)) || Nat.is_le(si.c.key(x), si.c.key(c)), si.all_ge(k, si.c.key(x), t),
           or_self_r(Bool.not(Nat.is_eq(si.c.kind(c), k)), Nat.is_le(si.c.key(x), si.c.key(c)),
                     iq.le_flip(si.c.key(c), si.c.key(x),
                                not_true_false(Nat.is_le(si.c.key(c), si.c.key(x)),
                                               and_r(Nat.is_eq(si.c.kind(c), si.c.kind(x)), Bool.not(Nat.is_le(si.c.key(c), si.c.key(x))), hb)))),
           iq.wk(k, si.c.key(x), si.c.key(c), t,
                 iq.le_flip(si.c.key(c), si.c.key(x),
                            not_true_false(Nat.is_le(si.c.key(c), si.c.key(x)),
                                           and_r(Nat.is_eq(si.c.kind(c), si.c.kind(x)), Bool.not(Nat.is_le(si.c.key(c), si.c.key(x))), hb))),
                 iq.or_nf(Nat.is_eq(si.c.kind(c), k), si.all_ge(k, si.c.key(c), t),
                          iq.eqk(si.c.kind(c), k,
                                 Equal.trans(Nat, si.c.kind(c), si.c.kind(x), k,
                                             nat_is_eq_eq(si.c.kind(c), si.c.kind(x),
                                                          and_l(Nat.is_eq(si.c.kind(c), si.c.kind(x)), Bool.not(Nat.is_le(si.c.key(c), si.c.key(x))), hb)),
                                             ekx)),
                          and_l(Bool.not(Nat.is_eq(si.c.kind(c), k)) || si.all_ge(k, si.c.key(c), t), si.sorted(k, t), h))))

def iq.first_t(ex: Bool, +k: Nat, +c: si.C, +t: +List<si.C>, +x: si.C,
               +hex: {ex == Nat.is_eq(si.c.kind(x), k) : Bool},
               +hb: {si.before(c, x) == True{} : Bool},
               +h: {si.sorted(k, Con{c, t}) == True{} : Bool}) -> {(Bool.not(ex) || si.all_ge(k, si.c.key(x), Con{c, t})) == True{} : Bool}:
  match ex:
    case False{}:
      {==}
    case True{}:
      iq.first_t1(k, c, t, x,
                  nat_is_eq_eq(si.c.kind(x), k, Equal.sym(Bool, True{}, Nat.is_eq(si.c.kind(x), k), hex)), hb, h)

def iq.condx(ex: Bool, +k: Nat, +c: si.C, +x: si.C,
             +hex: {ex == Nat.is_eq(si.c.kind(x), k) : Bool},
             +ekc: {si.c.kind(c) == k : Nat},
             +hb: {si.before(c, x) == False{} : Bool}) -> {(Bool.not(ex) || Nat.is_le(si.c.key(c), si.c.key(x))) == True{} : Bool}:
  match ex:
    case False{}:
      {==}
    case True{}:
      iq.nf(Nat.is_le(si.c.key(c), si.c.key(x)),
            iq.andl_t(Nat.is_eq(si.c.kind(c), si.c.kind(x)), Bool.not(Nat.is_le(si.c.key(c), si.c.key(x))),
                      iq.eqk(si.c.kind(c), si.c.kind(x),
                             Equal.trans(Nat, si.c.kind(c), k, si.c.kind(x), ekc,
                                         Equal.sym(Nat, si.c.kind(x), k,
                                                   nat_is_eq_eq(si.c.kind(x), k, Equal.sym(Bool, True{}, Nat.is_eq(si.c.kind(x), k), hex))))),
                      hb))

def iq.first_f(ec: Bool, +k: Nat, +c: si.C, +t: +List<si.C>, +x: si.C,
               +hec: {ec == Nat.is_eq(si.c.kind(c), k) : Bool},
               +hb: {si.before(c, x) == False{} : Bool},
               +h: {si.sorted(k, Con{c, t}) == True{} : Bool}) -> {(Bool.not(ec) || si.all_ge(k, si.c.key(c), si.ins(t, x))) == True{} : Bool}:
  match ec:
    case False{}:
      {==}
    case True{}:
      iq.gi(k, si.c.key(c), t, x,
            iq.condx(Nat.is_eq(si.c.kind(x), k), k, c, x, {==},
                     nat_is_eq_eq(si.c.kind(c), k, Equal.sym(Bool, True{}, Nat.is_eq(si.c.kind(c), k), hec)), hb),
            iq.or_nf(Nat.is_eq(si.c.kind(c), k), si.all_ge(k, si.c.key(c), t),
                     Equal.sym(Bool, True{}, Nat.is_eq(si.c.kind(c), k), hec),
                     and_l(Bool.not(Nat.is_eq(si.c.kind(c), k)) || si.all_ge(k, si.c.key(c), t), si.sorted(k, t), h)))

def iq.srt_go(b: Bool, +k: Nat, +c: si.C, +t: +List<si.C>, +x: si.C,
              +hb: {b == si.before(c, x) : Bool},
              +h: {si.sorted(k, Con{c, t}) == True{} : Bool},
              +ih: {si.sorted(k, si.ins(t, x)) == True{} : Bool}) -> {si.sorted(k, si.ins.go(b, c, t, x, si.ins(t, x))) == True{} : Bool}:
  match b:
    case True{}:
      and_true(Bool.not(Nat.is_eq(si.c.kind(x), k)) || si.all_ge(k, si.c.key(x), Con{c, t}), si.sorted(k, Con{c, t}),
               iq.first_t(Nat.is_eq(si.c.kind(x), k), k, c, t, x, {==}, Equal.sym(Bool, True{}, si.before(c, x), hb), h), h)
    case False{}:
      and_true(Bool.not(Nat.is_eq(si.c.kind(c), k)) || si.all_ge(k, si.c.key(c), si.ins(t, x)), si.sorted(k, si.ins(t, x)),
               iq.first_f(Nat.is_eq(si.c.kind(c), k), k, c, t, x, {==}, Equal.sym(Bool, False{}, si.before(c, x), hb), h), ih)

def iq.srt(+k: Nat, cs: +List<si.C>, +x: si.C,
           +h: {si.sorted(k, cs) == True{} : Bool}) -> {si.sorted(k, si.ins(cs, x)) == True{} : Bool}:
  match cs:
    case Nil{}:
      and_true(Bool.not(Nat.is_eq(si.c.kind(x), k)) || True{}, True{},
               or_self_r(Bool.not(Nat.is_eq(si.c.kind(x), k)), True{}, {==}), {==})
    case Con{+c, +t}:
      iq.srt_go(si.before(c, x), k, c, t, x, {==}, h,
                iq.srt(k, t, x, and_r(Bool.not(Nat.is_eq(si.c.kind(c), k)) || si.all_ge(k, si.c.key(c), t), si.sorted(k, t), h)))

def Laws.ins_keeps_sorted(k, cs, x, h):
  iq.srt(k, cs, x, h)

# ---------------------------------------------------------------------------
# Migration lineage waves (lineage.bend; production differential against
# timeline.current_address_from_migration_events and provision_lineage).
# ---------------------------------------------------------------------------

def ln.leq_refl(+a: +List<Nat>) -> {lin.leq(a, a) == True{} : Bool}:
  match a:
    case Nil{}:
      {==}
    case Con{+x, +t}:
      and_true(Nat.is_eq(x, x), lin.leq(t, t), nat_is_eq_refl(x), ln.leq_refl(t))

def ln.leq_eq(+a: +List<Nat>, +b: +List<Nat>, +h: {lin.leq(a, b) == True{} : Bool}) -> {a == b : +List<Nat>}:
  match a b:
    case Con{+x, +xt} Con{+y, +yt}:
      %nat_is_eq_eq(x, y, and_l(Nat.is_eq(x, y), lin.leq(xt, yt), h)) : {Con{x, xt} == Con{_, yt} : +List<Nat>}
      %ln.leq_eq(xt, yt, and_r(Nat.is_eq(x, y), lin.leq(xt, yt), h)) : {Con{x, xt} == Con{x, _} : +List<Nat>}
      {==}
    case Nil{} Nil{}:
      {==}
    case Nil{} Con{+y, +yt}:
      absurd({Nil{} == Con{y, yt} : +List<Nat>}, ft_empty(h))
    case Con{+x, +xt} Nil{}:
      absurd({Con{x, xt} == Nil{} : +List<Nat>}, ft_empty(h))

def ln.eq_leq(+a: +List<Nat>, +b: +List<Nat>, +e: {a == b : +List<Nat>}) -> {lin.leq(a, b) == True{} : Bool}:
  %e : {lin.leq(a, _) == True{} : Bool}
  ln.leq_refl(a)

def ln.pre_refl(+a: +List<Nat>) -> {lin.is_pre(a, a) == True{} : Bool}:
  match a:
    case Nil{}:
      {==}
    case Con{+x, +t}:
      and_true(Nat.is_eq(x, x), lin.is_pre(t, t), nat_is_eq_refl(x), ln.pre_refl(t))

def ln.drop_self(+a: +List<Nat>) -> {lin.drop_pre(a, a) == Nil{} : +List<Nat>}:
  match a:
    case Nil{}:
      {==}
    case Con{+x, +t}:
      ln.drop_self(t)

def ln.app_nil(+b: +List<Nat>) -> {lin.app(b, Nil{}) == b : +List<Nat>}:
  match b:
    case Nil{}:
      {==}
    case Con{+x, +t}:
      Equal.cong(+List<Nat>, +List<Nat>, u => Con{x, u}, lin.app(t, Nil{}), t, ln.app_nil(t))

def ln.pre_nil(+r: +List<Nat>) -> {lin.is_pre(Nil{}, r) == True{} : Bool}:
  match r:
    case Nil{}:
      {==}
    case Con{+y, +yt}:
      {==}

def ln.drop_nil(+r: +List<Nat>) -> {lin.drop_pre(Nil{}, r) == r : +List<Nat>}:
  match r:
    case Nil{}:
      {==}
    case Con{+y, +yt}:
      {==}

def ln.pre_app(+f: +List<Nat>, +r: +List<Nat>) -> {lin.is_pre(f, lin.app(f, r)) == True{} : Bool}:
  match f:
    case Nil{}:
      ln.pre_nil(r)
    case Con{+x, +t}:
      and_true(Nat.is_eq(x, x), lin.is_pre(t, lin.app(t, r)), nat_is_eq_refl(x), ln.pre_app(t, r))

def ln.drop_app(+f: +List<Nat>, +r: +List<Nat>) -> {lin.drop_pre(f, lin.app(f, r)) == r : +List<Nat>}:
  match f:
    case Nil{}:
      ln.drop_nil(r)
    case Con{+x, +t}:
      ln.drop_app(t, r)

def ln.rebase_self(+a: +List<Nat>, +b: +List<Nat>) -> {lin.rebase(a, b, a) == b : +List<Nat>}:
  Equal.trans(+List<Nat>, lin.app(b, lin.drop_pre(a, a)), lin.app(b, Nil{}), b,
              Equal.cong(+List<Nat>, +List<Nat>, u => lin.app(b, u), lin.drop_pre(a, a), Nil{}, ln.drop_self(a)),
              ln.app_nil(b))

def ln.walk0(+n: Nat, +d: Nat, +s: +List<Nat>, +as_of: Nat) -> {lin.walk(n, d, lin.LAt{s}, Nil{}, as_of) == lin.LAt{s} : lin.Loc}:
  match n:
    case 0n:
      {==}
    case 1n+k:
      ln.walk0(k, (1n + d : Nat), s, as_of)

def Laws.lineage_no_events(s, as_of, days):
  ln.walk0(days, 1n, s, as_of)

def ln.skip(h: Bool, +es: +List<lin.Ev>, +cur: +List<Nat>, +d: Nat, +as_of: Nat, +acc: lin.Succ, +e: lin.Ev,
            +hf: {h == False{} : Bool}) -> {lin.wave.go(es, cur, d, as_of, lin.wave.step(h, acc, e, cur)) == lin.wave.go(es, cur, d, as_of, acc) : lin.Succ}:
  match h:
    case True{}:
      absurd({lin.wave.go(es, cur, d, as_of, lin.wave.step(True{}, acc, e, cur)) == lin.wave.go(es, cur, d, as_of, acc) : lin.Succ}, tf_empty(hf))
    case False{}:
      {==}

def ln.other_src(+f: Nat, +s: +List<Nat>, +t: +List<Nat>, +es: +List<lin.Ev>, +cur: +List<Nat>, +d: Nat, +as_of: Nat, +acc: lin.Succ,
                 +h: {lin.is_pre(s, cur) == False{} : Bool}) -> {lin.wave.go(Con{lin.Ev{f, s, t}, es}, cur, d, as_of, acc) == lin.wave.go(es, cur, d, as_of, acc) : lin.Succ}:
  ln.skip(lin.hits(lin.Ev{f, s, t}, cur, d, as_of), es, cur, d, as_of, acc, lin.Ev{f, s, t},
          and_false_l((Nat.is_eq(f, d) && lin.in_window(f, as_of)) && lin.is_pre(s, cur), Bool.not(lin.leq(lin.rebase(s, t, cur), cur)),
                      and_false_r(Nat.is_eq(f, d) && lin.in_window(f, as_of), lin.is_pre(s, cur), h)))

def Laws.wave_ignores_other_source(f, s, t, es, cur, d, as_of, acc, h):
  ln.other_src(f, s, t, es, cur, d, as_of, acc, h)

def Laws.wave_ignores_after_query(f, s, t, es, cur, d, as_of, acc, h0, hl):
  ln.skip(lin.hits(lin.Ev{f, s, t}, cur, d, as_of), es, cur, d, as_of, acc, lin.Ev{f, s, t},
          and_false_l((Nat.is_eq(f, d) && lin.in_window(f, as_of)) && lin.is_pre(s, cur), Bool.not(lin.leq(lin.rebase(s, t, cur), cur)),
                      and_false_l(Nat.is_eq(f, d) && lin.in_window(f, as_of), lin.is_pre(s, cur),
                                  and_false_r(Nat.is_eq(f, d), lin.in_window(f, as_of),
                                              or_false(Nat.is_eq(as_of, 0n), Nat.is_le(f, as_of), h0, hl)))))

def ln.same_sym(e1: Bool, e2: Bool, +a: +List<Nat>, +b: +List<Nat>,
                +h1: {lin.leq(b, a) == e1 : Bool}, +h2: {lin.leq(a, b) == e2 : Bool}) -> {lin.succ.same(e1, a) == lin.succ.same(e2, b) : lin.Succ}:
  match e1 e2:
    case True{} True{}:
      %ln.leq_eq(b, a, h1) : {lin.SOne{_} == lin.SOne{b} : lin.Succ}
      {==}
    case True{} False{}:
      absurd({lin.succ.same(True{}, a) == lin.succ.same(False{}, b) : lin.Succ},
             tf_empty(Equal.trans(Bool, True{}, lin.leq(a, b), False{},
                                  Equal.sym(Bool, lin.leq(a, b), True{}, ln.eq_leq(a, b, Equal.sym(+List<Nat>, b, a, ln.leq_eq(b, a, h1)))),
                                  h2)))
    case False{} True{}:
      absurd({lin.succ.same(False{}, a) == lin.succ.same(True{}, b) : lin.Succ},
             tf_empty(Equal.trans(Bool, True{}, lin.leq(b, a), False{},
                                  Equal.sym(Bool, lin.leq(b, a), True{}, ln.eq_leq(b, a, Equal.sym(+List<Nat>, a, b, ln.leq_eq(a, b, h2)))),
                                  h1)))
    case False{} False{}:
      {==}

def ln.one_comm(e1: Bool, e2: Bool, +a: +List<Nat>, +b: +List<Nat>, +c: +List<Nat>,
                +h1: {lin.leq(a, c) == e1 : Bool}, +h2: {lin.leq(b, c) == e2 : Bool}) ->
               {lin.succ.add(lin.succ.same(e1, c), b) == lin.succ.add(lin.succ.same(e2, c), a) : lin.Succ}:
  match e1 e2:
    case True{} True{}:
      %Equal.sym(Bool, lin.leq(b, c), True{}, h2) : {lin.succ.same(_, c) == lin.succ.same(lin.leq(a, c), c) : lin.Succ}
      %Equal.sym(Bool, lin.leq(a, c), True{}, h1) : {lin.succ.same(True{}, c) == lin.succ.same(_, c) : lin.Succ}
      {==}
    case True{} False{}:
      %Equal.sym(Bool, lin.leq(b, c), False{}, h2) : {lin.succ.same(_, c) == lin.SBranch{} : lin.Succ}
      {==}
    case False{} True{}:
      %Equal.sym(Bool, lin.leq(a, c), False{}, h1) : {lin.SBranch{} == lin.succ.same(_, c) : lin.Succ}
      {==}
    case False{} False{}:
      {==}

def ln.add_comm(+acc: lin.Succ, +a: +List<Nat>, +b: +List<Nat>) -> {lin.succ.add(lin.succ.add(acc, a), b) == lin.succ.add(lin.succ.add(acc, b), a) : lin.Succ}:
  match acc:
    case lin.SNone{}:
      ln.same_sym(lin.leq(b, a), lin.leq(a, b), a, b, {==}, {==})
    case lin.SOne{+c}:
      ln.one_comm(lin.leq(a, c), lin.leq(b, c), a, b, c, {==}, {==})
    case lin.SBranch{}:
      {==}

def ln.step_comm(h1: Bool, h2: Bool, +acc: lin.Succ, +e1: lin.Ev, +e2: lin.Ev, +cur: +List<Nat>) ->
                {lin.wave.step(h2, lin.wave.step(h1, acc, e1, cur), e2, cur) == lin.wave.step(h1, lin.wave.step(h2, acc, e2, cur), e1, cur) : lin.Succ}:
  match h1 h2:
    case True{} True{}:
      match e1 e2:
        case lin.Ev{+f1, +s1, +t1} lin.Ev{+f2, +s2, +t2}:
          ln.add_comm(acc, lin.rebase(s1, t1, cur), lin.rebase(s2, t2, cur))
    case True{} False{}:
      {==}
    case False{} True{}:
      {==}
    case False{} False{}:
      {==}

def Laws.wave_order_independent(e1, e2, es, cur, d, as_of, acc):
  %Equal.sym(lin.Succ,
             lin.wave.step(lin.hits(e2, cur, d, as_of), lin.wave.step(lin.hits(e1, cur, d, as_of), acc, e1, cur), e2, cur),
             lin.wave.step(lin.hits(e1, cur, d, as_of), lin.wave.step(lin.hits(e2, cur, d, as_of), acc, e2, cur), e1, cur),
             ln.step_comm(lin.hits(e1, cur, d, as_of), lin.hits(e2, cur, d, as_of), acc, e1, e2, cur)) :
    {lin.wave.go(es, cur, d, as_of, _) == lin.wave.go(es, cur, d, as_of, lin.wave.step(lin.hits(e1, cur, d, as_of), lin.wave.step(lin.hits(e2, cur, d, as_of), acc, e2, cur), e1, cur)) : lin.Succ}
  {==}

def ln.not_f(+x: Bool, +h: {x == False{} : Bool}) -> {Bool.not(x) == True{} : Bool}:
  match x:
    case True{}:
      absurd({Bool.not(True{}) == True{} : Bool}, tf_empty(h))
    case False{}:
      {==}

def ln.nb_self(+a: +List<Nat>, +b: +List<Nat>, +h: {lin.leq(b, a) == False{} : Bool}) -> {Bool.not(lin.leq(lin.rebase(a, b, a), a)) == True{} : Bool}:
  %Equal.sym(+List<Nat>, lin.rebase(a, b, a), b, ln.rebase_self(a, b)) : {Bool.not(lin.leq(_, a)) == True{} : Bool}
  ln.not_f(lin.leq(b, a), h)

def ln.hit_self(+d: Nat, +a: +List<Nat>, +b: +List<Nat>, +h: {lin.leq(b, a) == False{} : Bool}) -> {lin.hits(lin.Ev{d, a, b}, a, d, 0n) == True{} : Bool}:
  and_true((Nat.is_eq(d, d) && lin.in_window(d, 0n)) && lin.is_pre(a, a), Bool.not(lin.leq(lin.rebase(a, b, a), a)),
           and_true(Nat.is_eq(d, d) && lin.in_window(d, 0n), lin.is_pre(a, a),
                    and_true(Nat.is_eq(d, d), lin.in_window(d, 0n), nat_is_eq_refl(d), {==}),
                    ln.pre_refl(a)),
           ln.nb_self(a, b, h))

def Laws.same_wave_chain_stays(a, b, c, d, h, hp):
  %Equal.sym(Bool, lin.hits(lin.Ev{d, a, b}, a, d, 0n), True{}, ln.hit_self(d, a, b, h)) :
    {lin.toloc(lin.wave.go(Con{lin.Ev{d, b, c}, Nil{}}, a, d, 0n, lin.wave.step(_, lin.SNone{}, lin.Ev{d, a, b}, a)), a) == lin.LAt{b} : lin.Loc}
  %Equal.sym(+List<Nat>, lin.rebase(a, b, a), b, ln.rebase_self(a, b)) :
    {lin.toloc(lin.wave.go(Con{lin.Ev{d, b, c}, Nil{}}, a, d, 0n, lin.SOne{_}), a) == lin.LAt{b} : lin.Loc}
  %Equal.sym(lin.Succ, lin.wave.go(Con{lin.Ev{d, b, c}, Nil{}}, a, d, 0n, lin.SOne{b}), lin.SOne{b},
             ln.other_src(d, b, c, Nil{}, a, d, 0n, lin.SOne{b}, hp)) :
    {lin.toloc(_, a) == lin.LAt{b} : lin.Loc}
  {==}

def ln.nb_app(+f: +List<Nat>, +t: +List<Nat>, +r: +List<Nat>,
              +h: {lin.leq(lin.app(t, r), lin.app(f, r)) == False{} : Bool}) ->
             {Bool.not(lin.leq(lin.rebase(f, t, lin.app(f, r)), lin.app(f, r))) == True{} : Bool}:
  %Equal.sym(+List<Nat>, lin.drop_pre(f, lin.app(f, r)), r, ln.drop_app(f, r)) :
    {Bool.not(lin.leq(lin.app(t, _), lin.app(f, r))) == True{} : Bool}
  ln.not_f(lin.leq(lin.app(t, r), lin.app(f, r)), h)

def ln.hit_app(+d: Nat, +f: +List<Nat>, +t: +List<Nat>, +r: +List<Nat>,
               +h: {lin.leq(lin.app(t, r), lin.app(f, r)) == False{} : Bool}) -> {lin.hits(lin.Ev{d, f, t}, lin.app(f, r), d, 0n) == True{} : Bool}:
  and_true((Nat.is_eq(d, d) && lin.in_window(d, 0n)) && lin.is_pre(f, lin.app(f, r)), Bool.not(lin.leq(lin.rebase(f, t, lin.app(f, r)), lin.app(f, r))),
           and_true(Nat.is_eq(d, d) && lin.in_window(d, 0n), lin.is_pre(f, lin.app(f, r)),
                    and_true(Nat.is_eq(d, d), lin.in_window(d, 0n), nat_is_eq_refl(d), {==}),
                    ln.pre_app(f, r)),
           ln.nb_app(f, t, r, h))

def Laws.prefix_carries_descendant(f, t, r, d, h):
  %Equal.sym(Bool, lin.hits(lin.Ev{d, f, t}, lin.app(f, r), d, 0n), True{}, ln.hit_app(d, f, t, r, h)) :
    {lin.toloc(lin.wave.step(_, lin.SNone{}, lin.Ev{d, f, t}, lin.app(f, r)), lin.app(f, r)) == lin.LAt{lin.app(t, r)} : lin.Loc}
  %Equal.sym(+List<Nat>, lin.drop_pre(f, lin.app(f, r)), r, ln.drop_app(f, r)) :
    {lin.LAt{lin.app(t, _)} == lin.LAt{lin.app(t, r)} : lin.Loc}
  {==}

def ln.walkb(+n: Nat, +d: Nat, +es: +List<lin.Ev>, +as_of: Nat) -> {lin.walk(n, d, lin.LBranch{}, es, as_of) == lin.LBranch{} : lin.Loc}:
  match n:
    case 0n:
      {==}
    case 1n+k:
      ln.walkb(k, (1n + d : Nat), es, as_of)

def Laws.branch_is_terminal(n, d, cur, es, as_of, h):
  %Equal.sym(lin.Succ, lin.wave(es, cur, d, as_of), lin.SBranch{}, h) :
    {lin.walk(n, (1n + d : Nat), lin.toloc(_, cur), es, as_of) == lin.LBranch{} : lin.Loc}
  ln.walkb(n, (1n + d : Nat), es, as_of)

def ln.comp(+m: Nat, +n: Nat, +d: Nat, +l: lin.Loc, +es: +List<lin.Ev>, +as_of: Nat) ->
           {lin.walk((m + n : Nat), d, l, es, as_of) == lin.walk(n, (d + m : Nat), lin.walk(m, d, l, es, as_of), es, as_of) : lin.Loc}:
  match m:
    case 0n:
      %Equal.sym(Nat, (d + 0n : Nat), d, nat_add_0(d)) : {lin.walk(n, d, l, es, as_of) == lin.walk(n, _, l, es, as_of) : lin.Loc}
      {==}
    case 1n+k:
      %Equal.sym(Nat, (d + (1n + k) : Nat), (1n + (d + k) : Nat), nat_add_succ_r(d, k)) :
        {lin.walk((k + n : Nat), (1n + d : Nat), lin.adv(l, es, d, as_of), es, as_of) == lin.walk(n, _, lin.walk(k, (1n + d : Nat), lin.adv(l, es, d, as_of), es, as_of), es, as_of) : lin.Loc}
      ln.comp(k, n, (1n + d : Nat), lin.adv(l, es, d, as_of), es, as_of)

def Laws.lineage_waves_compose(m, n, d, l, es, as_of):
  ln.comp(m, n, d, l, es, as_of)

def ln.sw0(+n: Nat, +d: Nat, +s: +List<Nat>, +as_of: Nat) ->
          {lin.segs.walk(n, d, lin.SegAt{Con{lin.Win{s, 0n, 0n}, Nil{}}}, Nil{}, as_of) == lin.SegAt{Con{lin.Win{s, 0n, 0n}, Nil{}}} : lin.Segs}:
  match n:
    case 0n:
      {==}
    case 1n+k:
      ln.sw0(k, (1n + d : Nat), s, as_of)

def ln.napp_nil(+x: +List<Nat>) -> {lin.napp(x, Nil{}) == x : +List<Nat>}:
  match x:
    case Nil{}:
      {==}
    case Con{+y, +t}:
      Equal.cong(+List<Nat>, +List<Nat>, u => Con{y, u}, lin.napp(t, Nil{}), t, ln.napp_nil(t))

def Laws.provision_unmoved_keeps_history(s, tls, as_of, days):
  %Equal.sym(lin.Segs, lin.segs.walk(days, 1n, lin.SegAt{Con{lin.Win{s, 0n, 0n}, Nil{}}}, Nil{}, as_of),
             lin.SegAt{Con{lin.Win{s, 0n, 0n}, Nil{}}}, ln.sw0(days, 1n, s, as_of)) :
    {lin.plin.of(_, tls, as_of) == lin.PLVers{lin.vids(lin.tl_of(tls, s), 0n, 0n, as_of)} : lin.PL}
  Equal.cong(+List<Nat>, lin.PL, u => lin.PLVers{u},
             lin.napp(lin.vids(lin.tl_of(tls, s), 0n, 0n, as_of), Nil{}), lin.vids(lin.tl_of(tls, s), 0n, 0n, as_of),
             ln.napp_nil(lin.vids(lin.tl_of(tls, s), 0n, 0n, as_of)))

def Laws.move_date_repeal_stays_in_closed_window(d, i, inc, as_of, hi, ha):
  and_true((Nat.is_eq(as_of, 0n) || Nat.is_le(d, as_of)) && (Nat.is_eq(inc, 0n) || Nat.is_le(inc, d)),
           Nat.is_eq(d, 0n) || (Bool.not(Nat.is_le(d, d)) || (Nat.is_eq(d, d) && True{})),
           and_true(Nat.is_eq(as_of, 0n) || Nat.is_le(d, as_of), Nat.is_eq(inc, 0n) || Nat.is_le(inc, d),
                    ha, or_self_r(Nat.is_eq(inc, 0n), Nat.is_le(inc, d), hi)),
           or_self_r(Nat.is_eq(d, 0n), Bool.not(Nat.is_le(d, d)) || (Nat.is_eq(d, d) && True{}),
                     or_self_r(Bool.not(Nat.is_le(d, d)), Nat.is_eq(d, d) && True{},
                               and_true(Nat.is_eq(d, d), True{}, nat_is_eq_refl(d), {==}))))

def ln.nle(+d: Nat) -> {Bool.not(Nat.is_le(d, d)) == False{} : Bool}:
  %Equal.sym(Bool, Nat.is_le(d, d), True{}, nat_le_refl(d)) : {Bool.not(_) == False{} : Bool}
  {==}

def Laws.move_date_content_leaves_closed_window(d, i, inc, as_of, hd):
  and_false_r((Nat.is_eq(as_of, 0n) || Nat.is_le(d, as_of)) && (Nat.is_eq(inc, 0n) || Nat.is_le(inc, d)),
              Nat.is_eq(d, 0n) || (Bool.not(Nat.is_le(d, d)) || (Nat.is_eq(d, d) && False{})),
              or_false(Nat.is_eq(d, 0n), Bool.not(Nat.is_le(d, d)) || (Nat.is_eq(d, d) && False{}), hd,
                       or_false(Bool.not(Nat.is_le(d, d)), Nat.is_eq(d, d) && False{}, ln.nle(d),
                                and_false_r(Nat.is_eq(d, d), False{}, {==}))))

# ---------------------------------------------------------------------------
# n-ary same-moment buckets and winner_op_id (bucket.bend).
# ---------------------------------------------------------------------------

def bq.cg_add(e: Bool, +a: Nat, +b: Nat) -> {(bk.cnt.go(e, a) + b : Nat) == bk.cnt.go(e, (a + b : Nat)) : Nat}:
  match e:
    case True{}:
      {==}
    case False{}:
      {==}

def bq.cg_add_r(e: Bool, +a: Nat, +y: Nat) -> {(a + bk.cnt.go(e, y) : Nat) == bk.cnt.go(e, (a + y : Nat)) : Nat}:
  match e:
    case True{}:
      nat_add_succ_r(a, y)
    case False{}:
      {==}

def bq.cnt_app(+i: Nat, xs: +List<tm.Op>, +ys: +List<tm.Op>) -> {bk.cnt(i, bk.app(xs, ys)) == (bk.cnt(i, xs) + bk.cnt(i, ys) : Nat) : Nat}:
  match xs:
    case Nil{}:
      {==}
    case Con{+o, +t}:
      Equal.trans(Nat, bk.cnt.go(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, bk.app(t, ys))),
                  bk.cnt.go(Nat.is_eq(tm.op.id(o), i), (bk.cnt(i, t) + bk.cnt(i, ys) : Nat)),
                  (bk.cnt.go(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, t)) + bk.cnt(i, ys) : Nat),
                  Equal.cong(Nat, Nat, u => bk.cnt.go(Nat.is_eq(tm.op.id(o), i), u),
                             bk.cnt(i, bk.app(t, ys)), (bk.cnt(i, t) + bk.cnt(i, ys) : Nat), bq.cnt_app(i, t, ys)),
                  Equal.sym(Nat, (bk.cnt.go(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, t)) + bk.cnt(i, ys) : Nat),
                            bk.cnt.go(Nat.is_eq(tm.op.id(o), i), (bk.cnt(i, t) + bk.cnt(i, ys) : Nat)),
                            bq.cg_add(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, t), bk.cnt(i, ys))))

def bq.tail_step(+e: Bool, +a0: Nat, +y: Nat, +n: Nat,
                 +ih: {(a0 + y : Nat) == n : Nat}) -> {(a0 + bk.cnt.go(e, y) : Nat) == bk.cnt.go(e, n) : Nat}:
  Equal.trans(Nat, (a0 + bk.cnt.go(e, y) : Nat), bk.cnt.go(e, (a0 + y : Nat)), bk.cnt.go(e, n),
              bq.cg_add_r(e, a0, y),
              Equal.cong(Nat, Nat, u => bk.cnt.go(e, u), (a0 + y : Nat), n, ih))

def bq.split(a: Bool, e: Bool, +o: tm.Op, +i: Nat, +f0: +List<tm.Op>, +f1: +List<tm.Op>, +f2: +List<tm.Op>, +n: Nat,
             +ih: {(bk.cnt(i, f0) + (bk.cnt(i, f1) + bk.cnt(i, f2) : Nat) : Nat) == n : Nat}) ->
            {(bk.cnt(i, bk.parts.go(Nat.is_eq(bk.cls.of(a, e), 0n), o, f0)) + (bk.cnt(i, bk.parts.go(Nat.is_eq(bk.cls.of(a, e), 1n), o, f1)) + bk.cnt(i, bk.parts.go(Nat.is_eq(bk.cls.of(a, e), 2n), o, f2)) : Nat) : Nat) == bk.cnt.go(Nat.is_eq(tm.op.id(o), i), n) : Nat}:
  match a:
    case False{}:
      Equal.trans(Nat, (bk.cnt.go(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, f0)) + (bk.cnt(i, f1) + bk.cnt(i, f2) : Nat) : Nat),
                  bk.cnt.go(Nat.is_eq(tm.op.id(o), i), (bk.cnt(i, f0) + (bk.cnt(i, f1) + bk.cnt(i, f2) : Nat) : Nat)),
                  bk.cnt.go(Nat.is_eq(tm.op.id(o), i), n),
                  bq.cg_add(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, f0), (bk.cnt(i, f1) + bk.cnt(i, f2) : Nat)),
                  Equal.cong(Nat, Nat, u => bk.cnt.go(Nat.is_eq(tm.op.id(o), i), u),
                             (bk.cnt(i, f0) + (bk.cnt(i, f1) + bk.cnt(i, f2) : Nat) : Nat), n, ih))
    case True{}:
      match e:
        case False{}:
          Equal.trans(Nat, (bk.cnt(i, f0) + (bk.cnt.go(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, f1)) + bk.cnt(i, f2) : Nat) : Nat),
                      (bk.cnt(i, f0) + bk.cnt.go(Nat.is_eq(tm.op.id(o), i), (bk.cnt(i, f1) + bk.cnt(i, f2) : Nat)) : Nat),
                      bk.cnt.go(Nat.is_eq(tm.op.id(o), i), n),
                      Equal.cong(Nat, Nat, u => (bk.cnt(i, f0) + u : Nat),
                                 (bk.cnt.go(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, f1)) + bk.cnt(i, f2) : Nat),
                                 bk.cnt.go(Nat.is_eq(tm.op.id(o), i), (bk.cnt(i, f1) + bk.cnt(i, f2) : Nat)),
                                 bq.cg_add(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, f1), bk.cnt(i, f2))),
                      bq.tail_step(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, f0), (bk.cnt(i, f1) + bk.cnt(i, f2) : Nat), n, ih))
        case True{}:
          Equal.trans(Nat, (bk.cnt(i, f0) + (bk.cnt(i, f1) + bk.cnt.go(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, f2)) : Nat) : Nat),
                      (bk.cnt(i, f0) + bk.cnt.go(Nat.is_eq(tm.op.id(o), i), (bk.cnt(i, f1) + bk.cnt(i, f2) : Nat)) : Nat),
                      bk.cnt.go(Nat.is_eq(tm.op.id(o), i), n),
                      Equal.cong(Nat, Nat, u => (bk.cnt(i, f0) + u : Nat),
                                 (bk.cnt(i, f1) + bk.cnt.go(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, f2)) : Nat),
                                 bk.cnt.go(Nat.is_eq(tm.op.id(o), i), (bk.cnt(i, f1) + bk.cnt(i, f2) : Nat)),
                                 bq.cg_add_r(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, f1), bk.cnt(i, f2))),
                      bq.tail_step(Nat.is_eq(tm.op.id(o), i), bk.cnt(i, f0), (bk.cnt(i, f1) + bk.cnt(i, f2) : Nat), n, ih))

def bq.cons(ps: +List<tm.Op>, +w: Nat, +wo: Nat, +i: Nat) ->
           {(bk.cnt(i, bk.filt(ps, w, wo, 0n)) + (bk.cnt(i, bk.filt(ps, w, wo, 1n)) + bk.cnt(i, bk.filt(ps, w, wo, 2n)) : Nat) : Nat) == bk.cnt(i, ps) : Nat}:
  match ps:
    case Nil{}:
      {==}
    case Con{+o, +t}:
      bq.split(Nat.is_eq(tm.op.act(o), w), tm.nz(wo) && Nat.is_eq(tm.op.id(o), wo), o, i,
               bk.filt(t, w, wo, 0n), bk.filt(t, w, wo, 1n), bk.filt(t, w, wo, 2n), bk.cnt(i, t),
               bq.cons(t, w, wo, i))

def Laws.bucket_reorder_conserves(ps, w, wo, i):
  Equal.trans(Nat, bk.cnt(i, bk.reorder(ps, w, wo)),
              (bk.cnt(i, bk.filt(ps, w, wo, 0n)) + bk.cnt(i, bk.app(bk.filt(ps, w, wo, 1n), bk.filt(ps, w, wo, 2n))) : Nat),
              bk.cnt(i, ps),
              bq.cnt_app(i, bk.filt(ps, w, wo, 0n), bk.app(bk.filt(ps, w, wo, 1n), bk.filt(ps, w, wo, 2n))),
              Equal.trans(Nat, (bk.cnt(i, bk.filt(ps, w, wo, 0n)) + bk.cnt(i, bk.app(bk.filt(ps, w, wo, 1n), bk.filt(ps, w, wo, 2n))) : Nat),
                          (bk.cnt(i, bk.filt(ps, w, wo, 0n)) + (bk.cnt(i, bk.filt(ps, w, wo, 1n)) + bk.cnt(i, bk.filt(ps, w, wo, 2n)) : Nat) : Nat),
                          bk.cnt(i, ps),
                          Equal.cong(Nat, Nat, u => (bk.cnt(i, bk.filt(ps, w, wo, 0n)) + u : Nat),
                                     bk.cnt(i, bk.app(bk.filt(ps, w, wo, 1n), bk.filt(ps, w, wo, 2n))),
                                     (bk.cnt(i, bk.filt(ps, w, wo, 1n)) + bk.cnt(i, bk.filt(ps, w, wo, 2n)) : Nat),
                                     bq.cnt_app(i, bk.filt(ps, w, wo, 1n), bk.filt(ps, w, wo, 2n))),
                          bq.cons(ps, w, wo, i)))

def bq.last_app(xs: +List<tm.Op>, +ys: +List<tm.Op>, +d: Nat) -> {bk.last_id(bk.app(xs, ys), d) == bk.last_id(ys, bk.last_id(xs, d)) : Nat}:
  match xs:
    case Nil{}:
      {==}
    case Con{+o, +t}:
      bq.last_app(t, ys, tm.op.id(o))

def bq.all2_go(a: Bool, e: Bool, +o: tm.Op, +wo: Nat, +f2: +List<tm.Op>,
               +he: {(tm.nz(wo) && Nat.is_eq(tm.op.id(o), wo)) == e : Bool},
               +ih: {bk.all_id(f2, wo) == True{} : Bool}) -> {bk.all_id(bk.parts.go(Nat.is_eq(bk.cls.of(a, e), 2n), o, f2), wo) == True{} : Bool}:
  match a:
    case True{}:
      match e:
        case True{}:
          and_true(Nat.is_eq(tm.op.id(o), wo), bk.all_id(f2, wo), and_r(tm.nz(wo), Nat.is_eq(tm.op.id(o), wo), he), ih)
        case False{}:
          ih
    case False{}:
      ih

def bq.all2(ps: +List<tm.Op>, +w: Nat, +wo: Nat) -> {bk.all_id(bk.filt(ps, w, wo, 2n), wo) == True{} : Bool}:
  match ps:
    case Nil{}:
      {==}
    case Con{+o, +t}:
      bq.all2_go(Nat.is_eq(tm.op.act(o), w), tm.nz(wo) && Nat.is_eq(tm.op.id(o), wo), o, wo, bk.filt(t, w, wo, 2n),
                 {==}, bq.all2(t, w, wo))

def bq.ne_go(z: Bool, a: Bool, i: Bool, ht: Bool, +o: tm.Op, +f2: +List<tm.Op>,
             +hz: {z == True{} : Bool},
             +ih: {(Bool.not(ht) || bk.ne(f2)) == True{} : Bool}) ->
            {(Bool.not((a && i) || ht) || bk.ne(bk.parts.go(Nat.is_eq(bk.cls.of(a, z && i), 2n), o, f2))) == True{} : Bool}:
  match z:
    case False{}:
      absurd({(Bool.not((a && i) || ht) || bk.ne(bk.parts.go(Nat.is_eq(bk.cls.of(a, False{} && i), 2n), o, f2))) == True{} : Bool}, ft_empty(hz))
    case True{}:
      match a:
        case True{}:
          match i:
            case True{}:
              {==}
            case False{}:
              ih
        case False{}:
          ih

def bq.ne2(ps: +List<tm.Op>, +w: Nat, +wo: Nat, +hz: {tm.nz(wo) == True{} : Bool}) ->
          {(Bool.not(bk.has_op(w, wo, ps)) || bk.ne(bk.filt(ps, w, wo, 2n))) == True{} : Bool}:
  match ps:
    case Nil{}:
      {==}
    case Con{+o, +t}:
      bq.ne_go(tm.nz(wo), Nat.is_eq(tm.op.act(o), w), Nat.is_eq(tm.op.id(o), wo), bk.has_op(w, wo, t), o,
               bk.filt(t, w, wo, 2n), hz, bq.ne2(t, w, wo, hz))

def bq.imp(hb: Bool, nb: Bool, +h: {hb == True{} : Bool}, +p: {(Bool.not(hb) || nb) == True{} : Bool}) -> {nb == True{} : Bool}:
  match hb:
    case True{}:
      p
    case False{}:
      absurd({nb == True{} : Bool}, ft_empty(h))

def bq.last_all(xs: +List<tm.Op>, +d: Nat, +wo: Nat,
                +h1: {bk.all_id(xs, wo) == True{} : Bool},
                +h2: {Nat.is_eq(d, wo) == True{} : Bool}) -> {Nat.is_eq(bk.last_id(xs, d), wo) == True{} : Bool}:
  match xs:
    case Nil{}:
      h2
    case Con{+o, +t}:
      bq.last_all(t, tm.op.id(o), wo, and_r(Nat.is_eq(tm.op.id(o), wo), bk.all_id(t, wo), h1),
                  and_l(Nat.is_eq(tm.op.id(o), wo), bk.all_id(t, wo), h1))

def bq.last_ne(xs: +List<tm.Op>, +d: Nat, +wo: Nat,
               +h1: {bk.all_id(xs, wo) == True{} : Bool},
               +hne: {bk.ne(xs) == True{} : Bool}) -> {Nat.is_eq(bk.last_id(xs, d), wo) == True{} : Bool}:
  match xs:
    case Nil{}:
      absurd({Nat.is_eq(bk.last_id(Nil{}, d), wo) == True{} : Bool}, ft_empty(hne))
    case Con{+o, +t}:
      bq.last_all(t, tm.op.id(o), wo, and_r(Nat.is_eq(tm.op.id(o), wo), bk.all_id(t, wo), h1),
                  and_l(Nat.is_eq(tm.op.id(o), wo), bk.all_id(t, wo), h1))

def Laws.bucket_winner_op_last(ps, w, wo, hn, h):
  Equal.trans(Nat, bk.last_id(bk.reorder(ps, w, wo), 0n),
              bk.last_id(bk.app(bk.filt(ps, w, wo, 1n), bk.filt(ps, w, wo, 2n)), bk.last_id(bk.filt(ps, w, wo, 0n), 0n)),
              wo,
              bq.last_app(bk.filt(ps, w, wo, 0n), bk.app(bk.filt(ps, w, wo, 1n), bk.filt(ps, w, wo, 2n)), 0n),
              Equal.trans(Nat, bk.last_id(bk.app(bk.filt(ps, w, wo, 1n), bk.filt(ps, w, wo, 2n)), bk.last_id(bk.filt(ps, w, wo, 0n), 0n)),
                          bk.last_id(bk.filt(ps, w, wo, 2n), bk.last_id(bk.filt(ps, w, wo, 1n), bk.last_id(bk.filt(ps, w, wo, 0n), 0n))),
                          wo,
                          bq.last_app(bk.filt(ps, w, wo, 1n), bk.filt(ps, w, wo, 2n), bk.last_id(bk.filt(ps, w, wo, 0n), 0n)),
                          nat_is_eq_eq(bk.last_id(bk.filt(ps, w, wo, 2n), bk.last_id(bk.filt(ps, w, wo, 1n), bk.last_id(bk.filt(ps, w, wo, 0n), 0n))), wo,
                                       bq.last_ne(bk.filt(ps, w, wo, 2n), bk.last_id(bk.filt(ps, w, wo, 1n), bk.last_id(bk.filt(ps, w, wo, 0n), 0n)), wo,
                                                  bq.all2(ps, w, wo),
                                                  bq.imp(bk.has_op(w, wo, ps), bk.ne(bk.filt(ps, w, wo, 2n)), h, bq.ne2(ps, w, wo, hn))))))

def Laws.bucket_unbound_withholds(ops, w, wo, h):
  %Equal.sym(Bool, bk.binds(bk.parts(ops, ops), w, wo), False{}, h) :
    {bk.plan.go(_, ops, bk.parts(ops, ops), w, wo) == bk.keep(ops, ops) : List<Nat>}
  {==}

def bq.ok(fs: List<Bool>, xs: +List<tm.Op>, +rs: +List<tm.Op>) -> {bk.others(fs, bk.fill(fs, xs, rs)) == bk.keepf(fs, xs) : List<Nat>}:
  match fs xs:
    case Con{True{}, ft} Con{+o, +t}:
      bq.ok(ft, t, bk.rtail(rs))
    case Con{False{}, ft} Con{+o, +t}:
      Equal.cong(List<Nat>, List<Nat>, u => Con{tm.op.id(o), u}, bk.others(ft, bk.fill(ft, t, rs)), bk.keepf(ft, t), bq.ok(ft, t, rs))
    case Con{True{}, ft} Nil{}:
      {==}
    case Con{False{}, ft} Nil{}:
      {==}
    case Nil{} Con{+o, +t}:
      {==}
    case Nil{} Nil{}:
      {==}

def bq.kf(+all: +List<tm.Op>, xs: +List<tm.Op>) -> {bk.keepf(bk.flags(all, xs), xs) == bk.keep(all, xs) : List<Nat>}:
  match xs:
    case Nil{}:
      {==}
    case Con{+o, +t}:
      Equal.cong(List<Nat>, List<Nat>, u => bk.keep.go(bk.conf_any(o, all), o, u), bk.keepf(bk.flags(all, t), t), bk.keep(all, t), bq.kf(all, t))

def Laws.bucket_bound_keeps_others(ops, w, wo, h):
  %Equal.sym(Bool, bk.binds(bk.parts(ops, ops), w, wo), True{}, h) :
    {bk.others(bk.flags(ops, ops), bk.plan.go(_, ops, bk.parts(ops, ops), w, wo)) == bk.keep(ops, ops) : List<Nat>}
  Equal.trans(List<Nat>, bk.others(bk.flags(ops, ops), bk.fill(bk.flags(ops, ops), ops, bk.reorder(bk.parts(ops, ops), w, wo))),
              bk.keepf(bk.flags(ops, ops), ops), bk.keep(ops, ops),
              bq.ok(bk.flags(ops, ops), ops, bk.reorder(bk.parts(ops, ops), w, wo)),
              bq.kf(ops, ops))

# ---------------------------------------------------------------------------
# Several buckets and claims (bucket.bend mplan).
# ---------------------------------------------------------------------------

def Laws.duplicate_winner_op_never_binds(ps, w, wo, h0, h1):
  and_false_r(bk.has_act(w, ps), Nat.is_eq(wo, 0n) || (Nat.is_eq(bk.cnt(wo, ps), 1n) && bk.has_op(w, wo, ps)),
              or_false(Nat.is_eq(wo, 0n), Nat.is_eq(bk.cnt(wo, ps), 1n) && bk.has_op(w, wo, ps), h0,
                       and_false_l(Nat.is_eq(bk.cnt(wo, ps), 1n), bk.has_op(w, wo, ps), h1)))

def bm.skip(b: Bool, +r: bk.Res, +c: bk.Cl, +cs: +List<bk.Cl>, +all: +List<tm.Op>, +d: Nat, +t: Nat,
            +h: {b == False{} : Bool}) -> {bk.resolve(cs, all, d, t, bk.res.step(b, r, c)) == bk.resolve(cs, all, d, t, r) : bk.Res}:
  match b:
    case True{}:
      absurd({bk.resolve(cs, all, d, t, bk.res.step(True{}, r, c)) == bk.resolve(cs, all, d, t, r) : bk.Res}, tf_empty(h))
    case False{}:
      {==}

def Laws.claim_for_other_bucket_ignored(c, cs, all, d, t, r, h):
  bm.skip(bk.cl.at(c, d, t) && bk.valid(c, all), r, c, cs, all, d, t,
          and_false_l(bk.cl.at(c, d, t), bk.valid(c, all), h))

def bm.pair_eq(e: Bool, f: Bool, +a: Nat, +b: Nat, +w: Nat, +o: Nat,
               +he: {Nat.is_eq(a, w) == e : Bool}, +hf: {Nat.is_eq(b, o) == f : Bool},
               +ht: {(e && f) == True{} : Bool}) -> {bk.ROne{a, b} == bk.ROne{w, o} : bk.Res}:
  match e:
    case False{}:
      absurd({bk.ROne{a, b} == bk.ROne{w, o} : bk.Res}, ft_empty(ht))
    case True{}:
      match f:
        case False{}:
          absurd({bk.ROne{a, b} == bk.ROne{w, o} : bk.Res}, ft_empty(ht))
        case True{}:
          %nat_is_eq_eq(a, w, he) : {bk.ROne{a, b} == bk.ROne{_, o} : bk.Res}
          %nat_is_eq_eq(b, o, hf) : {bk.ROne{a, b} == bk.ROne{a, _} : bk.Res}
          {==}

def bm.and_sym(+a: Nat, +b: Nat, +w: Nat, +o: Nat,
               +h: {(Nat.is_eq(a, w) && Nat.is_eq(b, o)) == True{} : Bool}) -> {(Nat.is_eq(w, a) && Nat.is_eq(o, b)) == True{} : Bool}:
  and_true(Nat.is_eq(w, a), Nat.is_eq(o, b),
           nat_eq_is_eq(w, a, Equal.sym(Nat, a, w, nat_is_eq_eq(a, w, and_l(Nat.is_eq(a, w), Nat.is_eq(b, o), h)))),
           nat_eq_is_eq(o, b, Equal.sym(Nat, b, o, nat_is_eq_eq(b, o, and_r(Nat.is_eq(a, w), Nat.is_eq(b, o), h)))))

# res.same is symmetric for a fresh pair: ROne{w1,o1} + (w2,o2) == ROne{w2,o2} + (w1,o1)
def bm.same_sym(e1: Bool, e2: Bool, +w1: Nat, +o1: Nat, +w2: Nat, +o2: Nat,
                +h1: {(Nat.is_eq(w1, w2) && Nat.is_eq(o1, o2)) == e1 : Bool},
                +h2: {(Nat.is_eq(w2, w1) && Nat.is_eq(o2, o1)) == e2 : Bool}) ->
               {bk.res.same(e1, w1, o1) == bk.res.same(e2, w2, o2) : bk.Res}:
  match e1 e2:
    case True{} True{}:
      bm.pair_eq(Nat.is_eq(w1, w2), Nat.is_eq(o1, o2), w1, o1, w2, o2, {==}, {==}, h1)
    case True{} False{}:
      absurd({bk.res.same(True{}, w1, o1) == bk.res.same(False{}, w2, o2) : bk.Res},
             tf_empty(Equal.trans(Bool, True{}, Nat.is_eq(w2, w1) && Nat.is_eq(o2, o1), False{},
                                  Equal.sym(Bool, Nat.is_eq(w2, w1) && Nat.is_eq(o2, o1), True{}, bm.and_sym(w1, o1, w2, o2, h1)),
                                  h2)))
    case False{} True{}:
      absurd({bk.res.same(False{}, w1, o1) == bk.res.same(True{}, w2, o2) : bk.Res},
             tf_empty(Equal.trans(Bool, True{}, Nat.is_eq(w1, w2) && Nat.is_eq(o1, o2), False{},
                                  Equal.sym(Bool, Nat.is_eq(w1, w2) && Nat.is_eq(o1, o2), True{}, bm.and_sym(w2, o2, w1, o1, h2)),
                                  h1)))
    case False{} False{}:
      {==}

def bm.one_comm(e1: Bool, e2: Bool, +a: Nat, +b: Nat, +w1: Nat, +o1: Nat, +w2: Nat, +o2: Nat,
                +h1: {(Nat.is_eq(a, w1) && Nat.is_eq(b, o1)) == e1 : Bool},
                +h2: {(Nat.is_eq(a, w2) && Nat.is_eq(b, o2)) == e2 : Bool}) ->
               {bk.res.add(bk.res.same(e1, a, b), w2, o2) == bk.res.add(bk.res.same(e2, a, b), w1, o1) : bk.Res}:
  match e1 e2:
    case True{} True{}:
      %Equal.sym(Bool, Nat.is_eq(a, w2) && Nat.is_eq(b, o2), True{}, h2) :
        {bk.res.same(_, a, b) == bk.res.same(Nat.is_eq(a, w1) && Nat.is_eq(b, o1), a, b) : bk.Res}
      %Equal.sym(Bool, Nat.is_eq(a, w1) && Nat.is_eq(b, o1), True{}, h1) :
        {bk.res.same(True{}, a, b) == bk.res.same(_, a, b) : bk.Res}
      {==}
    case True{} False{}:
      %Equal.sym(Bool, Nat.is_eq(a, w2) && Nat.is_eq(b, o2), False{}, h2) :
        {bk.res.same(_, a, b) == bk.RMany{} : bk.Res}
      {==}
    case False{} True{}:
      %Equal.sym(Bool, Nat.is_eq(a, w1) && Nat.is_eq(b, o1), False{}, h1) :
        {bk.RMany{} == bk.res.same(_, a, b) : bk.Res}
      {==}
    case False{} False{}:
      {==}

def bm.add_comm(+r: bk.Res, +w1: Nat, +o1: Nat, +w2: Nat, +o2: Nat) ->
               {bk.res.add(bk.res.add(r, w1, o1), w2, o2) == bk.res.add(bk.res.add(r, w2, o2), w1, o1) : bk.Res}:
  match r:
    case bk.RNone{}:
      bm.same_sym(Nat.is_eq(w1, w2) && Nat.is_eq(o1, o2), Nat.is_eq(w2, w1) && Nat.is_eq(o2, o1), w1, o1, w2, o2, {==}, {==})
    case bk.ROne{+a, +b}:
      bm.one_comm(Nat.is_eq(a, w1) && Nat.is_eq(b, o1), Nat.is_eq(a, w2) && Nat.is_eq(b, o2), a, b, w1, o1, w2, o2, {==}, {==})
    case bk.RMany{}:
      {==}

def bm.step_comm(b1: Bool, b2: Bool, +r: bk.Res, +c1: bk.Cl, +c2: bk.Cl) ->
                {bk.res.step(b2, bk.res.step(b1, r, c1), c2) == bk.res.step(b1, bk.res.step(b2, r, c2), c1) : bk.Res}:
  match b1 b2:
    case True{} True{}:
      match c1 c2:
        case bk.Cl{+d1, +t1, +a1, +w1, +o1} bk.Cl{+d2, +t2, +a2, +w2, +o2}:
          bm.add_comm(r, w1, o1, w2, o2)
    case True{} False{}:
      {==}
    case False{} True{}:
      {==}
    case False{} False{}:
      {==}

def Laws.claim_order_independent(c1, c2, cs, all, d, t, r):
  %Equal.sym(bk.Res,
             bk.res.step(bk.cl.at(c2, d, t) && bk.valid(c2, all), bk.res.step(bk.cl.at(c1, d, t) && bk.valid(c1, all), r, c1), c2),
             bk.res.step(bk.cl.at(c1, d, t) && bk.valid(c1, all), bk.res.step(bk.cl.at(c2, d, t) && bk.valid(c2, all), r, c2), c1),
             bm.step_comm(bk.cl.at(c1, d, t) && bk.valid(c1, all), bk.cl.at(c2, d, t) && bk.valid(c2, all), r, c1, c2)) :
    {bk.resolve(cs, all, d, t, _) == bk.resolve(cs, all, d, t, bk.res.step(bk.cl.at(c1, d, t) && bk.valid(c1, all), bk.res.step(bk.cl.at(c2, d, t) && bk.valid(c2, all), r, c2), c1)) : bk.Res}
  {==}

def bm.many_step(b: Bool, +c: bk.Cl) -> {bk.res.step(b, bk.RMany{}, c) == bk.RMany{} : bk.Res}:
  match b:
    case True{}:
      match c:
        case bk.Cl{+cd, +ct, +acts, +w, +wo}:
          {==}
    case False{}:
      {==}

def bm.many(cs: +List<bk.Cl>, +all: +List<tm.Op>, +d: Nat, +t: Nat) -> {bk.resolve(cs, all, d, t, bk.RMany{}) == bk.RMany{} : bk.Res}:
  match cs:
    case Nil{}:
      {==}
    case Con{+c, +rest}:
      %Equal.sym(bk.Res, bk.res.step(bk.cl.at(c, d, t) && bk.valid(c, all), bk.RMany{}, c), bk.RMany{},
                 bm.many_step(bk.cl.at(c, d, t) && bk.valid(c, all), c)) :
        {bk.resolve(rest, all, d, t, _) == bk.RMany{} : bk.Res}
      bm.many(rest, all, d, t)

def Laws.disagreement_stays_unresolved(cs, all, d, t):
  bm.many(cs, all, d, t)

# ---------------------------------------------------------------------------
# Operation identity (bucket.bend uniq / mslot.id / mslot.tnt).
# ---------------------------------------------------------------------------

def bi.id_skip(u: Bool, +cs: +List<bk.Cl>, +all: +List<tm.Op>, +o: tm.Op, +before: +List<tm.Op>, +rest: +List<Nat>,
               +h: {u == False{} : Bool}) -> {bk.mslot.id(u, cs, all, o, before, rest) == rest : +List<Nat>}:
  match u:
    case True{}:
      absurd({bk.mslot.id(True{}, cs, all, o, before, rest) == rest : +List<Nat>}, tf_empty(h))
    case False{}:
      {==}

def Laws.ambiguous_identity_slot_withheld(o, t, cs, all, before, h):
  bi.id_skip(bk.uniq(o, all), cs, all, o, before, bk.mplan.go(t, cs, all, bk.snoc(before, o)), h)

def bi.tnt_skip(u: Bool, +cs: +List<bk.Cl>, +all: +List<tm.Op>, +o: tm.Op, +before: +List<tm.Op>, +rest: +List<Nat>,
                +h: {u == False{} : Bool}) -> {bk.mslot.tnt(u, cs, all, o, before, rest) == rest : +List<Nat>}:
  match u:
    case True{}:
      absurd({bk.mslot.tnt(True{}, cs, all, o, before, rest) == rest : +List<Nat>}, tf_empty(h))
    case False{}:
      {==}

def bi.part_skip(b: Bool, +cs: +List<bk.Cl>, +all: +List<tm.Op>, +o: tm.Op, +before: +List<tm.Op>, +rest: +List<Nat>,
                 +hc: {b == True{} : Bool},
                 +ht: {bk.all_uniq(bk.kparts(all, all, tm.op.date(o), tm.op.target(o)), all) == False{} : Bool}) ->
                {bk.mslot(b, cs, all, o, before, rest) == rest : +List<Nat>}:
  match b:
    case True{}:
      bi.tnt_skip(bk.all_uniq(bk.kparts(all, all, tm.op.date(o), tm.op.target(o)), all), cs, all, o, before, rest, ht)
    case False{}:
      absurd({bk.mslot(False{}, cs, all, o, before, rest) == rest : +List<Nat>}, ft_empty(hc))

def bi.slot_skip(u: Bool, +cs: +List<bk.Cl>, +all: +List<tm.Op>, +o: tm.Op, +before: +List<tm.Op>, +rest: +List<Nat>,
                 +hc: {bk.conf_any(o, all) == True{} : Bool},
                 +ht: {bk.all_uniq(bk.kparts(all, all, tm.op.date(o), tm.op.target(o)), all) == False{} : Bool}) ->
                {bk.mslot.id(u, cs, all, o, before, rest) == rest : +List<Nat>}:
  match u:
    case True{}:
      bi.part_skip(bk.conf_any(o, all), cs, all, o, before, rest, hc, ht)
    case False{}:
      {==}

def Laws.ambiguous_bucket_participant_withheld(o, t, cs, all, before, hc, ht):
  bi.slot_skip(bk.uniq(o, all), cs, all, o, before, bk.mplan.go(t, cs, all, bk.snoc(before, o)), hc, ht)
