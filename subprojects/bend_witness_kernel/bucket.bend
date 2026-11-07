# ============================================================================
# n-ary same-moment buckets and winner_op_id (EXPERIMENTAL — NO PRODUCTION
# AUTHORITY).  Extends temporal.bend from pairs to one (effective date,
# target) bucket of any size.  Transcribes:
#   * cross_act_same_moment.detected_same_moment_conflicts_from_ops: an op is a
#     participant when it conflicts (tm.conflict) with some op of the bucket;
#   * validate_same_moment_precedence_claim: a claim binds when its winner act
#     is a participant act and its winner_op_id is absent (0n) or the id of
#     exactly one participant, which belongs to that act;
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

# a claim (w, wo) binds the bucket's conflict: w is a participant act, and wo
# is absent or the id of exactly one participant, which belongs to act w
def binds(+ps: +List<tm.Op>, +w: Nat, +wo: Nat) -> Bool:
  has_act(w, ps) && (Nat.is_eq(wo, 0n) || (Nat.is_eq(cnt(wo, ps), 1n) && has_op(w, wo, ps)))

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

# ---------------------------------------------------------------------------
# Several buckets and several claims in one op list.
#   * a claim binds the conflict of its (date, target) bucket when its act set
#     equals the bucket's participant acts, its winner act is one of them, and
#     its winner_op_id is absent or the id of exactly one participant, which
#     belongs to the winner act (validate_same_moment_precedence_claim);
#   * a bucket is resolved when its binding claims name exactly one distinct
#     (winner act, winner_op_id) (validated_same_moment_precedence_resolutions);
#   * each resolved bucket reorders its own participants inside their own
#     slots; an unresolved bucket's participants are withheld;
#   * an op whose id is missing or shared is withheld, and so is every
#     participant of its bucket (identity section below).
# Output entries are op codes (id * 100 + act * 10 + kind), so two ops that
# share an op id stay distinguishable unless they are equal in every field.
# ---------------------------------------------------------------------------

type Cl is Data:
  Cl{date: Nat, target: Nat, acts: +List<Nat>, w: Nat, wo: Nat}

type Res is Data:
  RNone{}
  ROne{w: Nat, wo: Nat}
  RMany{}

def kcode(+k: tm.Act) -> Nat:
  match k:
    case tm.Repeal{}:
      1n
    case tm.Replace{}:
      2n
    case tm.Other{}:
      3n

def ocode(+o: tm.Op) -> Nat:
  ((100n * tm.op.id(o) : Nat) + ((10n * tm.op.act(o) : Nat) + kcode(tm.op.kind(o)) : Nat) : Nat)

def at_key(+o: tm.Op, +d: Nat, +t: Nat) -> Bool:
  Nat.is_eq(tm.op.date(o), d) && Nat.is_eq(tm.op.target(o), t)

# the participants of bucket (d, t) of `all` among xs, in order
def kparts(+all: +List<tm.Op>, xs: +List<tm.Op>, +d: Nat, +t: Nat) -> +List<tm.Op>:
  match xs:
    case Nil{}:
      Nil{}
    case Con{+o, +r}:
      parts.go(conf_any(o, all) && at_key(o, d, t), o, kparts(all, r, d, t))

def mem_nat(+x: Nat, ys: +List<Nat>) -> Bool:
  match ys:
    case Nil{}:
      False{}
    case Con{+y, +t}:
      Nat.is_eq(x, y) || mem_nat(x, t)

# every claimed act is a participant act
def acts_sub(xs: +List<Nat>, +ps: +List<tm.Op>) -> Bool:
  match xs:
    case Nil{}:
      True{}
    case Con{+x, +t}:
      has_act(x, ps) && acts_sub(t, ps)

# every participant act is claimed
def acts_cov(ps: +List<tm.Op>, +xs: +List<Nat>) -> Bool:
  match ps:
    case Nil{}:
      True{}
    case Con{+o, +t}:
      mem_nat(tm.op.act(o), xs) && acts_cov(t, xs)

def valid.of(+ps: +List<tm.Op>, +acts: +List<Nat>, +w: Nat, +wo: Nat) -> Bool:
  ((ne(ps) && acts_sub(acts, ps)) && acts_cov(ps, acts)) && binds(ps, w, wo)

def valid(+c: Cl, +all: +List<tm.Op>) -> Bool:
  match c:
    case Cl{+d, +t, +acts, +w, +wo}:
      valid.of(kparts(all, all, d, t), acts, w, wo)

def res.same(e: Bool, +w: Nat, +wo: Nat) -> Res:
  match e:
    case True{}:
      ROne{w, wo}
    case False{}:
      RMany{}

def res.add(+r: Res, +w: Nat, +wo: Nat) -> Res:
  match r:
    case RNone{}:
      ROne{w, wo}
    case ROne{+a, +b}:
      res.same(Nat.is_eq(a, w) && Nat.is_eq(b, wo), a, b)
    case RMany{}:
      RMany{}

def res.step(b: Bool, +r: Res, +c: Cl) -> Res:
  match b:
    case True{}:
      match c:
        case Cl{+d, +t, +acts, +w, +wo}:
          res.add(r, w, wo)
    case False{}:
      r

def cl.at(+c: Cl, +d: Nat, +t: Nat) -> Bool:
  match c:
    case Cl{+cd, +ct, +acts, +w, +wo}:
      Nat.is_eq(cd, d) && Nat.is_eq(ct, t)

# the resolution of bucket (d, t)
def resolve(cs: +List<Cl>, +all: +List<tm.Op>, +d: Nat, +t: Nat, +r: Res) -> Res:
  match cs:
    case Nil{}:
      r
    case Con{+c, +rest}:
      resolve(rest, all, d, t, res.step(cl.at(c, d, t) && valid(c, all), r, c))

def len(xs: +List<tm.Op>) -> Nat:
  match xs:
    case Nil{}:
      0n
    case Con{+o, +t}:
      (1n + len(t) : Nat)

def nth_code(xs: +List<tm.Op>, +j: Nat) -> Nat:
  match xs:
    case Nil{}:
      0n
    case Con{+o, +t}:
      match j:
        case 0n:
          ocode(o)
        case 1n+k:
          nth_code(t, k)

def mslot.res(+r: Res, +all: +List<tm.Op>, +o: tm.Op, +before: +List<tm.Op>, +rest: +List<Nat>) -> +List<Nat>:
  match r:
    case ROne{+w, +wo}:
      Con{nth_code(reorder(kparts(all, all, tm.op.date(o), tm.op.target(o)), w, wo),
                   len(kparts(all, before, tm.op.date(o), tm.op.target(o)))), rest}
    case RNone{}:
      rest
    case RMany{}:
      rest

# ---------------------------------------------------------------------------
# Operation identity (op_ordering._operation_identity_defects and
# _operation_identity_receipts).  An op's id is admissible when it is non-zero
# (0n models a missing op_id) and no other op of the list holds it.  An op
# with an inadmissible id is withheld.  So is every participant of a bucket
# that has such a participant: no claim binds that bucket.
# ---------------------------------------------------------------------------

def uniq(+o: tm.Op, +all: +List<tm.Op>) -> Bool:
  tm.nz(tm.op.id(o)) && Nat.is_eq(cnt(tm.op.id(o), all), 1n)

def all_uniq(ps: +List<tm.Op>, +all: +List<tm.Op>) -> Bool:
  match ps:
    case Nil{}:
      True{}
    case Con{+o, +t}:
      uniq(o, all) && all_uniq(t, all)

def mslot.tnt(u: Bool, +cs: +List<Cl>, +all: +List<tm.Op>, +o: tm.Op, +before: +List<tm.Op>, +rest: +List<Nat>) -> +List<Nat>:
  match u:
    case True{}:
      mslot.res(resolve(cs, all, tm.op.date(o), tm.op.target(o), RNone{}), all, o, before, rest)
    case False{}:
      rest

def mslot(b: Bool, +cs: +List<Cl>, +all: +List<tm.Op>, +o: tm.Op, +before: +List<tm.Op>, +rest: +List<Nat>) -> +List<Nat>:
  match b:
    case True{}:
      mslot.tnt(all_uniq(kparts(all, all, tm.op.date(o), tm.op.target(o)), all), cs, all, o, before, rest)
    case False{}:
      Con{ocode(o), rest}

def mslot.id(u: Bool, +cs: +List<Cl>, +all: +List<tm.Op>, +o: tm.Op, +before: +List<tm.Op>, +rest: +List<Nat>) -> +List<Nat>:
  match u:
    case True{}:
      mslot(conf_any(o, all), cs, all, o, before, rest)
    case False{}:
      rest

def snoc(xs: +List<tm.Op>, +o: tm.Op) -> +List<tm.Op>:
  match xs:
    case Nil{}:
      Con{o, Nil{}}
    case Con{+x, +t}:
      Con{x, snoc(t, o)}

def mplan.go(xs: +List<tm.Op>, +cs: +List<Cl>, +all: +List<tm.Op>, +before: +List<tm.Op>) -> +List<Nat>:
  match xs:
    case Nil{}:
      Nil{}
    case Con{+o, +t}:
      mslot.id(uniq(o, all), cs, all, o, before, mplan.go(t, cs, all, snoc(before, o)))

# the accepted op codes, in order, for an op list with any buckets and claims
def mplan(+ops: +List<tm.Op>, +cs: +List<Cl>) -> +List<Nat>:
  mplan.go(ops, cs, ops, Nil{})
