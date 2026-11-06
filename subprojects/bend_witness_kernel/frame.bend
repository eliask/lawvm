# ============================================================================
# Same-wave migration frames (EXPERIMENTAL — NO PRODUCTION AUTHORITY).
#
# One wave = the migration events of one effective date.  Production has two
# occupant resolvers for a wave, and they read a nested wave (a container and
# something inside it relabelled on the same date) in different frames:
#
#   exact   core/timeline_lineage.py::lineage_segments (the relation behind
#           current_address_from_migration_events): every event whose source
#           is a prefix of the pre-wave address proposes a successor; more
#           than one distinct successor is LineageBranchAmbiguityError.  A
#           destination is read literally, in the POST-act frame.
#   prefix  core/timeline_lineage.py::
#           current_address_with_prefix_migrations_from_event_signatures:
#           same-source branch check, then the events matching the pre-wave
#           address applied one after another, most specific first, then an
#           ancestor pass that relabels the destination by same-wave events
#           on its containers.  A destination is read in the PRE-act frame.
#
# canon is the single resolver this module proposes: it computes both
# readings of the most specific event that moves the address and answers
# only when they agree.  When they differ it refuses with OFrame{p, q}
# (p = pre-act reading, q = post-act reading).  claim() states the
# relation canon has to the two production answers; diff_harness.py checks
# it bounded-exhaustively against production, not as a general theorem.
#
# Addresses are paths of Nat step codes as in lineage.bend; facets,
# ordinals, compartments and the FI label normalizer are not modeled.
# ============================================================================

import Base
import ./lineage.bend as lin

type Out is Data:
  OAt{a: +List<Nat>}
  # 1 = branch (LineageBranchAmbiguityError), 2 = cycle (LineageCycleError),
  # 3 = ValueError from replace_address_prefix (source no longer a prefix)
  ORef{why: Nat}
  # canon only: the two frame readings disagree
  OFrame{p: +List<Nat>, q: +List<Nat>}

# a set of paths (visited addresses of one wave)
type PS is Data:
  PNil{}
  PCon{h: +List<Nat>, t: PS}

# main-pass applications: source depth k and destination d
type Ap is Data:
  ANil{}
  ACon{k: Nat, d: +List<Nat>, t: Ap}

type St is Data:
  St{cur: +List<Nat>, vis: PS, ap: Ap}
  SRef{why: Nat}

def plen(xs: +List<Nat>) -> Nat:
  match xs:
    case Nil{}:
      0n
    case Con{+x, +t}:
      (1n + plen(t) : Nat)

def nsel(+c: Bool, +a: Nat, +b: Nat) -> Nat:
  match c:
    case True{}:
      b
    case False{}:
      a

def nmax(+a: Nat, +b: Nat) -> Nat:
  nsel(Nat.is_le(a, b), a, b)

def mem(+x: +List<Nat>, ps: PS) -> Bool:
  match ps:
    case PNil{}:
      False{}
    case PCon{+h, +t}:
      lin.leq(x, h) || mem(x, t)

def src(+e: lin.Ev) -> +List<Nat>:
  match e:
    case lin.Ev{+f, +s, +t}:
      s

def dst(+e: lin.Ev) -> +List<Nat>:
  match e:
    case lin.Ev{+f, +s, +t}:
      t

def mv(+e: lin.Ev, +cur: +List<Nat>) -> +List<Nat>:
  lin.rebase(src(e), dst(e), cur)

# ---------------------------------------------------------------- exact ----

def of_succ(+x: lin.Succ, +s: +List<Nat>) -> Out:
  match x:
    case lin.SNone{}:
      OAt{s}
    case lin.SOne{+a}:
      OAt{a}
    case lin.SBranch{}:
      ORef{1n}

def exact(+es: +List<lin.Ev>, +s: +List<Nat>) -> Out:
  of_succ(lin.wave(es, s, 1n, 0n), s)

# ----------------------------------------------------------- branch test ---
# Two events selected by the same predicate, with the same source, whose
# successors of frame f differ.  sel.* are the two selections production
# makes: m = applicable to the pre-wave address (incl. identity events),
# a = ancestor-pass candidates.

def sel_m(+e: lin.Ev, +s: +List<Nat>) -> Bool:
  lin.is_pre(src(e), s)

def in_allowed(+x: +List<Nat>, ap: Ap) -> Bool:
  match ap:
    case ANil{}:
      False{}
    case ACon{+k, +d, +t}:
      ((Nat.is_le(1n, plen(x)) && Bool.not(Nat.is_le(k, plen(x)))) && lin.is_pre(x, d)) || in_allowed(x, t)

def ap_max(ap: Ap) -> Nat:
  match ap:
    case ANil{}:
      0n
    case ACon{+k, +d, +t}:
      nmax(k, ap_max(t))

def sel_a(+e: lin.Ev, +c0: +List<Nat>, +ap: Ap) -> Bool:
  (Bool.not(Nat.is_le(ap_max(ap), plen(src(e)))) && in_allowed(src(e), ap)) && lin.is_pre(src(e), c0)

def sel(+mode: Nat, +e: lin.Ev, +f: +List<Nat>, +ap: Ap) -> Bool:
  match mode:
    case 0n:
      sel_m(e, f)
    case 1n+k:
      sel_a(e, f, ap)

def clash1(+mode: Nat, +e: lin.Ev, es: +List<lin.Ev>, +f: +List<Nat>, +ap: Ap) -> Bool:
  match es:
    case Nil{}:
      False{}
    case Con{+o, +t}:
      ((sel(mode, o, f, ap) && lin.leq(src(e), src(o))) && Bool.not(lin.leq(mv(e, f), mv(o, f)))) || clash1(mode, e, t, f, ap)

def clash(+mode: Nat, es: +List<lin.Ev>, +all: +List<lin.Ev>, +f: +List<Nat>, +ap: Ap) -> Bool:
  match es:
    case Nil{}:
      False{}
    case Con{+e, +t}:
      (sel(mode, e, f, ap) && clash1(mode, e, all, f, ap)) || clash(mode, t, all, f, ap)

# --------------------------------------------------------------- prefix ----

# _record_next_address: unchanged is skipped, a revisit is a cycle
def rec_go(+leq_cur: Bool, +seen: Bool, +nxt: +List<Nat>, +cur: +List<Nat>, +vis: PS, +ap: Ap, +k: Nat, +d: +List<Nat>) -> St:
  match leq_cur:
    case True{}:
      St{cur, vis, ap}
    case False{}:
      match seen:
        case True{}:
          SRef{2n}
        case False{}:
          St{nxt, PCon{nxt, vis}, ACon{k, d, ap}}

def rec(+nxt: +List<Nat>, +cur: +List<Nat>, +vis: PS, +ap: Ap, +k: Nat, +d: +List<Nat>) -> St:
  rec_go(lin.leq(nxt, cur), mem(nxt, vis), nxt, cur, vis, ap, k, d)

# main pass, one event: applicable to the wave start and still a prefix
def main_ev2(+pre: Bool, +e: lin.Ev, +cur: +List<Nat>, +vis: PS, +ap: Ap) -> St:
  match pre:
    case True{}:
      rec(mv(e, cur), cur, vis, ap, plen(src(e)), dst(e))
    case False{}:
      St{cur, vis, ap}

def main_ev(+take: Bool, +e: lin.Ev, +st: St) -> St:
  match take:
    case True{}:
      match st:
        case St{+cur, +vis, +ap}:
          main_ev2(lin.is_pre(src(e), cur), e, cur, vis, ap)
        case SRef{+w}:
          SRef{w}
    case False{}:
      st

def main_lvl(es: +List<lin.Ev>, +L: Nat, +s: +List<Nat>, +st: St) -> St:
  match es:
    case Nil{}:
      st
    case Con{+e, +t}:
      main_lvl(t, L, s, main_ev(Nat.is_eq(plen(src(e)), L) && lin.is_pre(src(e), s), e, st))

def main_go(+es: +List<lin.Ev>, +L: Nat, +s: +List<Nat>, +st: St) -> St:
  match L:
    case 0n:
      st
    case 1n+k:
      main_go(es, k, s, main_lvl(es, 1n+k, s, st))

# ancestor pass, one event: replace_address_prefix raises when an earlier
# ancestor relabel left the source no longer a prefix (ValueError, why 3)
def anc_ev2(+pre: Bool, +e: lin.Ev, +cur: +List<Nat>, +vis: PS, +ap: Ap) -> St:
  match pre:
    case True{}:
      rec(mv(e, cur), cur, vis, ap, 0n, Nil{})
    case False{}:
      SRef{3n}

def anc_ev(+take: Bool, +e: lin.Ev, +st: St) -> St:
  match take:
    case True{}:
      match st:
        case St{+cur, +vis, +ap}:
          anc_ev2(lin.is_pre(src(e), cur), e, cur, vis, ap)
        case SRef{+w}:
          SRef{w}
    case False{}:
      st

def anc_lvl(es: +List<lin.Ev>, +L: Nat, +c0: +List<Nat>, +ap0: Ap, +st: St) -> St:
  match es:
    case Nil{}:
      st
    case Con{+e, +t}:
      anc_lvl(t, L, c0, ap0, anc_ev(Nat.is_eq(plen(src(e)), L) && sel_a(e, c0, ap0), e, st))

def anc_go(+es: +List<lin.Ev>, +L: Nat, +c0: +List<Nat>, +ap0: Ap, +st: St) -> St:
  match L:
    case 0n:
      st
    case 1n+k:
      anc_go(es, k, c0, ap0, anc_lvl(es, 1n+k, c0, ap0, st))

def st_out(+st: St) -> Out:
  match st:
    case St{+cur, +vis, +ap}:
      OAt{cur}
    case SRef{+w}:
      ORef{w}

def anc_chk(+br: Bool, +es: +List<lin.Ev>, +D: Nat, +cur: +List<Nat>, +vis: PS, +ap: Ap) -> Out:
  match br:
    case True{}:
      ORef{1n}
    case False{}:
      st_out(anc_go(es, D, cur, ap, St{cur, vis, ap}))

def anc_has(+ap: Ap, +es: +List<lin.Ev>, +D: Nat, +cur: +List<Nat>, +vis: PS) -> Out:
  match ap:
    case ANil{}:
      OAt{cur}
    case ACon{+k, +d, +t}:
      anc_chk(clash(1n, es, es, cur, ACon{k, d, t}), es, D, cur, vis, ACon{k, d, t})

def anc_start(+es: +List<lin.Ev>, +D: Nat, +st: St) -> Out:
  match st:
    case St{+cur, +vis, +ap}:
      anc_has(ap, es, D, cur, vis)
    case SRef{+w}:
      ORef{w}

def prefix_chk(+br: Bool, +es: +List<lin.Ev>, +D: Nat, +s: +List<Nat>) -> Out:
  match br:
    case True{}:
      ORef{1n}
    case False{}:
      anc_start(es, D, main_go(es, D, s, St{s, PCon{s, PNil{}}, ANil{}}))

# D bounds the path depth of the events (levels D..1 are visited)
def prefix(+es: +List<lin.Ev>, +s: +List<Nat>, +D: Nat) -> Out:
  prefix_chk(clash(0n, es, es, s, ANil{}), es, D, s)

# ---------------------------------------------------------------- canon ----
# moves(e, x): e's source is a prefix of x and e changes x
def moves(+e: lin.Ev, +x: +List<Nat>) -> Bool:
  lin.is_pre(src(e), x) && Bool.not(lin.leq(mv(e, x), x))

# psel(c, a, b): b when c, else a
def psel(+c: Bool, +a: +List<Nat>, +b: +List<Nat>) -> +List<Nat>:
  match c:
    case True{}:
      b
    case False{}:
      a

# deepest source among the events that move x below depth lim (0 = none)
def deep(es: +List<lin.Ev>, +x: +List<Nat>, +lim: Nat) -> Nat:
  match es:
    case Nil{}:
      0n
    case Con{+e, +t}:
      nmax(nsel(moves(e, x) && Bool.not(Nat.is_le(lim, plen(src(e)))), 0n, plen(src(e))), deep(t, x, lim))

# successor of x by an event at depth k that moves x (after the branch
# check every such event gives the same successor)
def at_k(es: +List<lin.Ev>, +x: +List<Nat>, +k: Nat) -> +List<Nat>:
  match es:
    case Nil{}:
      x
    case Con{+e, +t}:
      psel(moves(e, x) && Nat.is_eq(plen(src(e)), k), at_k(t, x, k), mv(e, x))

# two events on the same source (a prefix of x, shallower than lim) that
# give x different successors; an identity event counts: a source said
# both to stay and to move is contradictory
def amb1(+e: lin.Ev, es: +List<lin.Ev>, +x: +List<Nat>, +lim: Nat) -> Bool:
  match es:
    case Nil{}:
      False{}
    case Con{+o, +t}:
      ((lin.is_pre(src(o), x) && lin.leq(src(e), src(o))) && Bool.not(lin.leq(mv(e, x), mv(o, x)))) || amb1(e, t, x, lim)

def amb(es: +List<lin.Ev>, +all: +List<lin.Ev>, +x: +List<Nat>, +lim: Nat) -> Bool:
  match es:
    case Nil{}:
      False{}
    case Con{+e, +t}:
      ((lin.is_pre(src(e), x) && Bool.not(Nat.is_le(lim, plen(src(e))))) && amb1(e, all, x, lim)) || amb(t, all, x, lim)

# pre-act reading: relabel q by the same-wave events on its containers,
# deepest first.  The candidates are the events that move q itself (fixed
# before any relabel, as production fixes them); a container that a deeper
# relabel already moved x out of no longer applies.
def pre_app(+b: Bool, +e: lin.Ev, +x: +List<Nat>) -> +List<Nat>:
  match b:
    case True{}:
      mv(e, x)
    case False{}:
      x

def pre_at(es: +List<lin.Ev>, +q: +List<Nat>, +x: +List<Nat>, +L: Nat) -> +List<Nat>:
  match es:
    case Nil{}:
      x
    case Con{+e, +t}:
      psel(moves(e, q) && Nat.is_eq(plen(src(e)), L), pre_at(t, q, x, L), pre_app(lin.is_pre(src(e), x), e, x))

def pre_go(+es: +List<lin.Ev>, +L: Nat, +q: +List<Nat>, +x: +List<Nat>) -> +List<Nat>:
  match L:
    case 0n:
      x
    case 1n+k:
      pre_go(es, k, q, pre_at(es, q, x, 1n+k))

def canon_rd2(+same: Bool, +p: +List<Nat>, +q: +List<Nat>) -> Out:
  match same:
    case True{}:
      OAt{q}
    case False{}:
      OFrame{p, q}

def canon_rd(+p: +List<Nat>, +q: +List<Nat>) -> Out:
  canon_rd2(lin.leq(p, q), p, q)

def canon_q(+br: Bool, +es: +List<lin.Ev>, +j: Nat, +q: +List<Nat>) -> Out:
  match br:
    case True{}:
      ORef{1n}
    case False{}:
      canon_rd(pre_go(es, j, q, q), q)

# k = depth of the most specific moving source, j = k - 1
def canon_k(+br: Bool, +es: +List<lin.Ev>, +s: +List<Nat>, +k: Nat, +j: Nat) -> Out:
  match br:
    case True{}:
      ORef{1n}
    case False{}:
      canon_q(amb(es, es, at_k(es, s, k), k), es, j, at_k(es, s, k))

def canon_go(+k: Nat, +es: +List<lin.Ev>, +s: +List<Nat>, +D: Nat) -> Out:
  match k:
    case 0n:
      OAt{s}
    case 1n+j:
      canon_k(amb(es, es, s, 1n+D), es, s, 1n+j, j)

# canon: the most specific event that moves s gives the post-act reading q;
# its relabel by the shallower same-wave events gives the pre-act reading p.
# A source with two destinations (an identity event included) is a branch;
# an identity event alone never moves.
def canon(+es: +List<lin.Ev>, +s: +List<Nat>, +D: Nat) -> Out:
  canon_go(deep(es, s, 1n+D), es, s, D)

# ---------------------------------------------------------------- claim ----
# Classify one row by the exact answer ex, the prefix answer px and canon cn:
#   1 both answer the same address and canon gives it
#   2 both refuse and canon refuses
#   3 canon refuses OFrame{p, q}; every production answer is one reading:
#     prefix answers p (or refuses) and exact answers q (or refuses)
#   4 exact answers, prefix refuses, canon gives the exact address
#   5 prefix answers, exact refuses, canon gives the prefix address
#   6 one refuses, canon refuses as a branch
#   9 anything else (a violation of the claim)
def is_ref(+o: Out) -> Bool:
  match o:
    case OAt{+a}:
      False{}
    case ORef{+w}:
      True{}
    case OFrame{+p, +q}:
      True{}

def is_at(+o: Out, +a: +List<Nat>) -> Bool:
  match o:
    case OAt{+b}:
      lin.leq(a, b)
    case ORef{+w}:
      False{}
    case OFrame{+p, +q}:
      False{}

def is_br(+o: Out) -> Bool:
  match o:
    case OAt{+a}:
      False{}
    case ORef{+w}:
      Nat.is_eq(w, 1n)
    case OFrame{+p, +q}:
      False{}

def at_or_ref(+o: Out, +a: +List<Nat>) -> Bool:
  is_ref(o) || is_at(o, a)

def pick(+b: Bool, +c: Nat) -> Nat:
  match b:
    case True{}:
      c
    case False{}:
      9n

def frame_ok(+cn: Out, +ex: Out, +px: Out) -> Bool:
  match cn:
    case OAt{+a}:
      False{}
    case ORef{+w}:
      False{}
    case OFrame{+p, +q}:
      (at_or_ref(px, p) && at_or_ref(ex, q)) && Bool.not(is_ref(ex) && is_ref(px))

def cls_aa(+same: Bool, +a: +List<Nat>, +ex: Out, +px: Out, +cn: Out) -> Nat:
  match same:
    case True{}:
      pick(is_at(cn, a), 1n)
    case False{}:
      pick(frame_ok(cn, ex, px), 3n)

# one production answer, one refusal: canon sides with the answer (code c),
# or refuses by frame (3) or as a branch (6)
def one_ref2(+fr_ok: Bool, +br: Bool) -> Nat:
  match fr_ok:
    case True{}:
      3n
    case False{}:
      pick(br, 6n)

def one_ref(+side: Bool, +c: Nat, +fr_ok: Bool, +br: Bool) -> Nat:
  match side:
    case True{}:
      c
    case False{}:
      one_ref2(fr_ok, br)

def cls_ar(+a: +List<Nat>, +ex: Out, +px: Out, +cn: Out) -> Nat:
  one_ref(is_at(cn, a), 4n, frame_ok(cn, ex, px), is_br(cn))

def cls_ra(+b: +List<Nat>, +ex: Out, +px: Out, +cn: Out) -> Nat:
  one_ref(is_at(cn, b), 5n, frame_ok(cn, ex, px), is_br(cn))

def cls_of(+ex: Out, +px: Out, +cn: Out) -> Nat:
  match ex px:
    case OAt{+a} OAt{+b}:
      cls_aa(lin.leq(a, b), a, OAt{a}, OAt{b}, cn)
    case OAt{+a} ORef{+w}:
      cls_ar(a, OAt{a}, ORef{w}, cn)
    case ORef{+w} OAt{+b}:
      cls_ra(b, ORef{w}, OAt{b}, cn)
    case ORef{+w} ORef{+v}:
      pick(is_ref(cn), 2n)
    case OAt{+a} OFrame{+p, +q}:
      9n
    case ORef{+w} OFrame{+p, +q}:
      9n
    case OFrame{+p, +q} OAt{+b}:
      9n
    case OFrame{+p, +q} ORef{+w}:
      9n
    case OFrame{+p, +q} OFrame{+r, +u}:
      9n

def cls(+es: +List<lin.Ev>, +s: +List<Nat>, +D: Nat) -> Nat:
  cls_of(exact(es, s), prefix(es, s, D), canon(es, s, D))

def ref_code(+w: Nat) -> Nat:
  match w:
    case 0n:
      0n
    case 1n+k:
      k

# a path of step codes 1..3 as one small Nat (Nat is unary: keep it small)
def pcode(xs: +List<Nat>) -> Nat:
  match xs:
    case Nil{}:
      0n
    case Con{+x, +t}:
      (x + (4n * pcode(t) : Nat) : Nat)

# Out as a Nat code, for the production differential:
# 0 branch, 1 cycle, 2 ValueError, 3 frame (canon only), else 10 + pcode
def ocode(+o: Out) -> Nat:
  match o:
    case OAt{+a}:
      (10n + pcode(a) : Nat)
    case ORef{+w}:
      ref_code(w)
    case OFrame{+p, +q}:
      3n

# one differential row: exact, prefix, canon codes, the claim class, and the
# claim class with exact (then prefix) in canon's place -- the controls that
# show the claim is not vacuous
def row(+es: +List<lin.Ev>, +s: +List<Nat>, +D: Nat, +rest: +List<Nat>) -> +List<Nat>:
  ocode(exact(es, s)) <> ocode(prefix(es, s, D)) <> ocode(canon(es, s, D)) <> cls(es, s, D) <> cls_of(exact(es, s), prefix(es, s, D), exact(es, s)) <> cls_of(exact(es, s), prefix(es, s, D), prefix(es, s, D)) <> rest
