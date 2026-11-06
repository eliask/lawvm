# ============================================================================
# Selected legal-state cut, per-locus selection (EXPERIMENTAL — NO PRODUCTION
# AUTHORITY).  Transcribes the first-profile locus relation of
# src/lawvm/core/selected_legal_state_cut.py (_select_locus and its
# independent restatement _check_locus):
#
#   * a candidate whose effective instant is after the query is
#     INACTIVE_BEFORE_QUERY (NOT_YET);
#   * an active candidate with an unavailable fact (temporary, expiry, scoped,
#     negative, ...) is UNAVAILABLE_FACT and makes the locus UNAVAILABLE;
#   * among the remaining eligible candidates the greatest effective instant
#     is the frontier; a frontier of one is ELIGIBLE_SELECTED (a base role
#     retains the base state, a snapshot role is the selected version), a
#     frontier of two or more is WITHHELD_CONFLICT at every member and the
#     locus is WITHHELD_AMBIGUOUS; every other eligible candidate is
#     SUPERSEDED_BY_EXPLICIT_RELATION;
#   * no eligible candidate makes the locus UNAVAILABLE.
#
# Instants are Nat codes ordered like the ISO dates production compares.
# `ok` is "no unavailable fact"; `base` is "base role".  Crosswalk reasons,
# facet loci and base-content mismatch are outside this model.
# ============================================================================

import Base

type Cand is Data:
  Cand{eff: Nat, ok: Bool, base: Bool}

type Disp is Data:
  Inactive{}
  Unavail{}
  Selected{}
  Withheld{}
  Superseded{}

type Out is Data:
  OSelected{}
  ORetain{}
  OWithheld{}
  OUnavail{}

def cnt(b: Bool, +n: Nat) -> Nat:
  match b:
    case True{}:
      (1n + n : Nat)
    case False{}:
      n

def nmax.go(le: Bool, +a: Nat, +b: Nat) -> Nat:
  match le:
    case True{}:
      b
    case False{}:
      a

def nmax(+a: Nat, +b: Nat) -> Nat:
  nmax.go(Nat.is_le(a, b), a, b)

# eligible: active at the query and no unavailable fact
def elig(+c: Cand, +q: Nat) -> Bool:
  match c:
    case Cand{+e, +ok, +b}:
      Nat.is_le(e, q) && ok

# eligible and on the frontier instant l
def hit(+c: Cand, +q: Nat, +l: Nat) -> Bool:
  match c:
    case Cand{+e, +ok, +b}:
      (Nat.is_le(e, q) && ok) && Nat.is_eq(e, l)

def latest.hit(h: Bool, +e: Nat, +m: Nat) -> Nat:
  match h:
    case True{}:
      nmax(e, m)
    case False{}:
      m

# greatest effective instant among eligible candidates (0n when none)
def latest(cs: +List<Cand>, +q: Nat) -> Nat:
  match cs:
    case Nil{}:
      0n
    case Con{+c, +t}:
      match c:
        case Cand{+e, +ok, +b}:
          latest.hit(Nat.is_le(e, q) && ok, e, latest(t, q))

# frontier size at instant l
def fc(cs: +List<Cand>, +q: Nat, +l: Nat) -> Nat:
  match cs:
    case Nil{}:
      0n
    case Con{+c, +t}:
      cnt(hit(c, q, l), fc(t, q, l))

# some active candidate has an unavailable fact
def anyun(cs: +List<Cand>, +q: Nat) -> Bool:
  match cs:
    case Nil{}:
      False{}
    case Con{+c, +t}:
      match c:
        case Cand{+e, +ok, +b}:
          (Nat.is_le(e, q) && Bool.not(ok)) || anyun(t, q)

# some frontier candidate has the base role
def fbase(cs: +List<Cand>, +q: Nat, +l: Nat) -> Bool:
  match cs:
    case Nil{}:
      False{}
    case Con{+c, +t}:
      match c:
        case Cand{+e, +ok, +b}:
          (hit(Cand{e, ok, b}, q, l) && b) || fbase(t, q, l)

def disp.eq(e: Bool, f1: Bool) -> Disp:
  match e:
    case True{}:
      match f1:
        case True{}:
          Selected{}
        case False{}:
          Withheld{}
    case False{}:
      Superseded{}

def disp.ok(ok: Bool, e: Bool, f1: Bool) -> Disp:
  match ok:
    case True{}:
      disp.eq(e, f1)
    case False{}:
      Unavail{}

def disp.act(a: Bool, ok: Bool, e: Bool, f1: Bool) -> Disp:
  match a:
    case True{}:
      disp.ok(ok, e, f1)
    case False{}:
      Inactive{}

# disposition of one candidate, for frontier instant l and "frontier is one" f1
def disp(+c: Cand, +q: Nat, +l: Nat, f1: Bool) -> Disp:
  match c:
    case Cand{+e, +ok, +b}:
      disp.act(Nat.is_le(e, q), ok, Nat.is_eq(e, l), f1)

def disps(cs: +List<Cand>, +q: Nat, +l: Nat, +f1: Bool) -> List<Disp>:
  match cs:
    case Nil{}:
      Nil{}
    case Con{+c, +t}:
      Con{disp(c, q, l, f1), disps(t, q, l, f1)}

def is_sel(d: Disp) -> Bool:
  match d:
    case Selected{}:
      True{}
    case _:
      False{}

# number of ELIGIBLE_SELECTED dispositions in a disposition list
def nseld(ds: List<Disp>) -> Nat:
  match ds:
    case Nil{}:
      0n
    case Con{d, t}:
      cnt(is_sel(d), nseld(t))

def one(+n: Nat) -> Bool:
  Nat.is_eq(n, 1n)

# the per-locus dispositions at query q
def at(+cs: +List<Cand>, +q: Nat) -> List<Disp>:
  disps(cs, q, latest(cs, q), one(fc(cs, q, latest(cs, q))))

def out.one(fb: Bool) -> Out:
  match fb:
    case True{}:
      ORetain{}
    case False{}:
      OSelected{}

def out.size(+f: Nat, fb: Bool) -> Out:
  match f:
    case 0n:
      OUnavail{}
    case 1n+k:
      match k:
        case 0n:
          out.one(fb)
        case 1n+j:
          OWithheld{}

def out.go(u: Bool, +f: Nat, fb: Bool) -> Out:
  match u:
    case True{}:
      OUnavail{}
    case False{}:
      out.size(f, fb)

# the locus outcome at query q
def out(+cs: +List<Cand>, +q: Nat) -> Out:
  out.go(anyun(cs, q), fc(cs, q, latest(cs, q)), fbase(cs, q, latest(cs, q)))

def gate(b: Bool, +n: Nat) -> Nat:
  match b:
    case True{}:
      n
    case False{}:
      0n

def dcode(d: Disp) -> Nat:
  match d:
    case Inactive{}:
      0n
    case Unavail{}:
      1n
    case Selected{}:
      2n
    case Withheld{}:
      3n
    case Superseded{}:
      4n

def ocode(o: Out) -> Nat:
  match o:
    case OSelected{}:
      0n
    case ORetain{}:
      1n
    case OWithheld{}:
      2n
    case OUnavail{}:
      3n

def dcodes(ds: List<Disp>) -> List<Nat>:
  match ds:
    case Nil{}:
      Nil{}
    case Con{d, t}:
      Con{dcode(d), dcodes(t)}

# a base state effective at 0n and one complete snapshot effective at 1n+n
def two(+n: Nat) -> +List<Cand>:
  Cand{0n, True{}, True{}} <> Cand{(1n + n : Nat), True{}, False{}} <> Nil{}
