# ============================================================================
# n-ary same-moment buckets and winner_op_id (EXPERIMENTAL — NO PRODUCTION
# AUTHORITY).  Extends temporal.bend from pairs to one (effective date,
# target) bucket of any size.  Transcribes:
#   * cross_act_same_moment.detected_same_moment_conflicts_from_ops: an op is a
#     participant when it conflicts (tm.conflict) with some op of the bucket;
#   * validate_same_moment_precedence_claim: a claim binds when its winner act
#     is a participant act and its winner_op_id is absent (0n) or the id of a
#     participant of that act;
#   * op_ordering._admit_same_moment_conflicts: without a binding claim every
#     participant is withheld and the other ops keep their order; with one,
#     the participants are reordered inside their own slots as losers, then
#     winners, with winner_op_id last among the winners.
# Op ids are >= 1, so wo = 0n means "no winner_op_id".
# ============================================================================

import Base
import ./temporal.bend as tm

def app(xs: +List<tm.Op>, +ys: +List<tm.Op>) -> +List<tm.Op>:
  match xs:
    case Nil{}:
      ys
    case Con{+x, +t}:
      Con{x, app(t, ys)}

# o conflicts with some op of xs
def conf_any(+o: tm.Op, xs: +List<tm.Op>) -> Bool:
  match xs:
    case Nil{}:
      False{}
    case Con{+r, +t}:
      tm.conflict(o, r) || conf_any(o, t)

def parts.go(b: Bool, +o: tm.Op, +r: +List<tm.Op>) -> +List<tm.Op>:
  match b:
    case True{}:
      Con{o, r}
    case False{}:
      r

# the participants of bucket `all` among xs, in order
def parts(+all: +List<tm.Op>, xs: +List<tm.Op>) -> +List<tm.Op>:
  match xs:
    case Nil{}:
      Nil{}
    case Con{+o, +t}:
      parts.go(conf_any(o, all), o, parts(all, t))

def has_act(+w: Nat, ps: +List<tm.Op>) -> Bool:
  match ps:
    case Nil{}:
      False{}
    case Con{+o, +t}:
      Nat.is_eq(tm.op.act(o), w) || has_act(w, t)

def has_op(+w: Nat, +wo: Nat, ps: +List<tm.Op>) -> Bool:
  match ps:
    case Nil{}:
      False{}
    case Con{+o, +t}:
      (Nat.is_eq(tm.op.act(o), w) && Nat.is_eq(tm.op.id(o), wo)) || has_op(w, wo, t)

# a claim (w, wo) binds the bucket's conflict
def binds(+ps: +List<tm.Op>, +w: Nat, +wo: Nat) -> Bool:
  has_act(w, ps) && (Nat.is_eq(wo, 0n) || has_op(w, wo, ps))

# reorder class: 0 loser, 1 winner, 2 the named winner op
def cls.win(e: Bool) -> Nat:
  match e:
    case True{}:
      2n
    case False{}:
      1n

def cls.of(a: Bool, e: Bool) -> Nat:
  match a:
    case True{}:
      cls.win(e)
    case False{}:
      0n

def cls(+o: tm.Op, +w: Nat, +wo: Nat) -> Nat:
  cls.of(Nat.is_eq(tm.op.act(o), w), tm.nz(wo) && Nat.is_eq(tm.op.id(o), wo))

def filt(ps: +List<tm.Op>, +w: Nat, +wo: Nat, +k: Nat) -> +List<tm.Op>:
  match ps:
    case Nil{}:
      Nil{}
    case Con{+o, +t}:
      parts.go(Nat.is_eq(cls(o, w, wo), k), o, filt(t, w, wo, k))

# losers, then winners, then the named winner op
def reorder(+ps: +List<tm.Op>, +w: Nat, +wo: Nat) -> +List<tm.Op>:
  app(filt(ps, w, wo, 0n), app(filt(ps, w, wo, 1n), filt(ps, w, wo, 2n)))

def ids(xs: +List<tm.Op>) -> List<Nat>:
  match xs:
    case Nil{}:
      Nil{}
    case Con{+o, +t}:
      Con{tm.op.id(o), ids(t)}

# the ids of the non-participants of xs, in order (the withheld plan)
def keep.go(b: Bool, +o: tm.Op, r: List<Nat>) -> List<Nat>:
  match b:
    case True{}:
      r
    case False{}:
      Con{tm.op.id(o), r}

def keep(+all: +List<tm.Op>, xs: +List<tm.Op>) -> List<Nat>:
  match xs:
    case Nil{}:
      Nil{}
    case Con{+o, +t}:
      keep.go(conf_any(o, all), o, keep(all, t))

def rhead(+rs: +List<tm.Op>) -> Nat:
  match rs:
    case Nil{}:
      0n
    case Con{+r, +t}:
      tm.op.id(r)

def rtail(+rs: +List<tm.Op>) -> +List<tm.Op>:
  match rs:
    case Nil{}:
      Nil{}
    case Con{+r, +t}:
      t

def flags(+all: +List<tm.Op>, xs: +List<tm.Op>) -> List<Bool>:
  match xs:
    case Nil{}:
      Nil{}
    case Con{+o, +t}:
      Con{conf_any(o, all), flags(all, t)}

# participant slots (flag True) take the next reordered op; other slots keep
# their op.  A participant slot with no reordered op left gets 0n.
def fill(fs: List<Bool>, xs: +List<tm.Op>, +rs: +List<tm.Op>) -> List<Nat>:
  match fs xs:
    case Con{True{}, ft} Con{+o, +t}:
      Con{rhead(rs), fill(ft, t, rtail(rs))}
    case Con{False{}, ft} Con{+o, +t}:
      Con{tm.op.id(o), fill(ft, t, rs)}
    case _ _:
      Nil{}

def plan.go(b: Bool, +ops: +List<tm.Op>, +ps: +List<tm.Op>, +w: Nat, +wo: Nat) -> List<Nat>:
  match b:
    case True{}:
      fill(flags(ops, ops), ops, reorder(ps, w, wo))
    case False{}:
      keep(ops, ops)

# the accepted op ids, in order, for one bucket and one claim (w = 0n: none)
def plan(+ops: +List<tm.Op>, +w: Nat, +wo: Nat) -> List<Nat>:
  plan.go(binds(parts(ops, ops), w, wo), ops, parts(ops, ops), w, wo)

def cnt.go(e: Bool, +n: Nat) -> Nat:
  match e:
    case True{}:
      (1n + n : Nat)
    case False{}:
      n

def cnt(+i: Nat, xs: +List<tm.Op>) -> Nat:
  match xs:
    case Nil{}:
      0n
    case Con{+o, +t}:
      cnt.go(Nat.is_eq(tm.op.id(o), i), cnt(i, t))

def last_id(xs: +List<tm.Op>, +d: Nat) -> Nat:
  match xs:
    case Nil{}:
      d
    case Con{+o, +t}:
      last_id(t, tm.op.id(o))

def all_id(xs: +List<tm.Op>, +wo: Nat) -> Bool:
  match xs:
    case Nil{}:
      True{}
    case Con{+o, +t}:
      Nat.is_eq(tm.op.id(o), wo) && all_id(t, wo)

def ne(+xs: +List<tm.Op>) -> Bool:
  match xs:
    case Nil{}:
      False{}
    case Con{+o, +t}:
      True{}

# the withheld plan over explicit participation flags
def keepf(fs: List<Bool>, xs: +List<tm.Op>) -> List<Nat>:
  match fs xs:
    case Con{f, ft} Con{+o, +t}:
      keep.go(f, o, keepf(ft, t))
    case _ _:
      Nil{}

# the output entries at non-participant slots
def others(fs: List<Bool>, out: List<Nat>) -> List<Nat>:
  match fs out:
    case Con{True{}, ft} Con{x, xt}:
      others(ft, xt)
    case Con{False{}, ft} Con{x, xt}:
      Con{x, others(ft, xt)}
    case _ _:
      Nil{}
