# ============================================================================
# Temporary activation and cessation, two-rail PIT selection (EXPERIMENTAL —
# NO PRODUCTION AUTHORITY).  Transcribes the active-frontier decision of
# src/lawvm/core/timeline_selection.py (select_active_version_ex):
#
#   * a version is eligible at q when effective <= q and it has no expiry or
#     its exclusive expiry is after q;
#   * the overlay rail is the latest eligible temporary version, the
#     background rail the latest eligible permanent version;
#   * the overlay governs unless the background supersedes it: an
#     independently sourced later background version, or a later background
#     version effective on or after the overlay's last in-force day;
#   * otherwise the background governs; with neither, the address is absent.
#
# Cessation is not undo: once every temporary version has expired, the
# selection is exactly the background frontier at q, which keeps every
# permanent change made during the temporary window.
#
# Days are Nat codes; exp 0n is "no expiry"; src 0n is "no source".  Equal
# effective dates inside one rail are withheld (RAmb) — the differential
# domain has none, so that branch is model-only.  Territory, applicability,
# in-force enactment dates, repeal placeholders and the detached expiry
# horizon are outside the model.
# ============================================================================

import Base

type V is Data:
  V{id: Nat, eff: Nat, exp: Nat, temp: Bool, src: Nat}

type Best is Data:
  BNone{}
  BOne{v: V}
  BAmb{eff: Nat}

type R is Data:
  RAbsent{}
  RPick{id: Nat}
  RAmb{}

def v.id(+v: V) -> Nat:
  match v:
    case V{+i, +e, +x, +t, +s}:
      i

def v.eff(+v: V) -> Nat:
  match v:
    case V{+i, +e, +x, +t, +s}:
      e

def v.exp(+v: V) -> Nat:
  match v:
    case V{+i, +e, +x, +t, +s}:
      x

def v.temp(+v: V) -> Bool:
  match v:
    case V{+i, +e, +x, +t, +s}:
      t

def v.src(+v: V) -> Nat:
  match v:
    case V{+i, +e, +x, +t, +s}:
      s

def nz(+n: Nat) -> Bool:
  Bool.not(Nat.is_eq(n, 0n))

def gt(+a: Nat, +b: Nat) -> Bool:
  Bool.not(Nat.is_le(a, b))

# in force at q: effective <= q and (exclusive expiry after q, or none)
def elig(+v: V, +q: Nat) -> Bool:
  Nat.is_le(v.eff(v), q) && (gt(v.exp(v), q) || Nat.is_eq(v.exp(v), 0n))

# the version belongs to the rail (True: temporary overlay, False: background)
def rmatch(t: Bool, rail: Bool) -> Bool:
  match rail:
    case True{}:
      t
    case False{}:
      Bool.not(t)

def keep.cmp(gtr: Bool, eq: Bool, +acc: Best, +v: V) -> Best:
  match gtr:
    case True{}:
      BOne{v}
    case False{}:
      match eq:
        case True{}:
          BAmb{v.eff(v)}
        case False{}:
          acc

def keep(+acc: Best, +v: V) -> Best:
  match acc:
    case BNone{}:
      BOne{v}
    case BOne{+u}:
      keep.cmp(gt(v.eff(v), v.eff(u)), Nat.is_eq(v.eff(v), v.eff(u)), BOne{u}, v)
    case BAmb{+e}:
      keep.cmp(gt(v.eff(v), e), Nat.is_eq(v.eff(v), e), BAmb{e}, v)

def step(incl: Bool, +acc: Best, +v: V) -> Best:
  match incl:
    case True{}:
      keep(acc, v)
    case False{}:
      acc

def best.go(vs: +List<V>, +q: Nat, +rail: Bool, +acc: Best) -> Best:
  match vs:
    case Nil{}:
      acc
    case Con{+v, +t}:
      best.go(t, q, rail, step(rmatch(v.temp(v), rail) && elig(v, q), acc, v))

def best(+vs: +List<V>, +q: Nat, +rail: Bool) -> Best:
  best.go(vs, q, rail, BNone{})

# a later background version b supersedes the overlay o when it comes from
# an independent source, or takes effect on or after o's last in-force day
def sup_rest(+o: V, +b: V) -> Bool:
  ((nz(v.src(o)) && nz(v.src(b))) && Bool.not(Nat.is_eq(v.src(o), v.src(b)))) || (nz(v.exp(o)) && Nat.is_le(v.exp(o), (1n + v.eff(b) : Nat)))

def supersedes(+o: V, +b: V) -> Bool:
  gt(v.eff(b), v.eff(o)) && sup_rest(o, b)

def sel.pick(s: Bool, +o: V, +b: V) -> R:
  match s:
    case True{}:
      RPick{v.id(b)}
    case False{}:
      RPick{v.id(o)}

def sel.go(+ov: Best, +bg: Best) -> R:
  match ov:
    case BAmb{+e}:
      RAmb{}
    case BOne{+o}:
      match bg:
        case BOne{+b}:
          sel.pick(supersedes(o, b), o, b)
        case BNone{}:
          RPick{v.id(o)}
        case BAmb{+e}:
          RAmb{}
    case BNone{}:
      match bg:
        case BOne{+b}:
          RPick{v.id(b)}
        case BNone{}:
          RAbsent{}
        case BAmb{+e}:
          RAmb{}

# the active-frontier selection at q
def sel(+vs: +List<V>, +q: Nat) -> R:
  sel.go(best(vs, q, True{}), best(vs, q, False{}))

# the background-only selection at q (temporaries ignored)
def bsel(+vs: +List<V>, +q: Nat) -> R:
  sel.go(BNone{}, best(vs, q, False{}))

# every temporary version has an expiry on or before q
def all_expired(vs: +List<V>, +q: Nat) -> Bool:
  match vs:
    case Nil{}:
      True{}
    case Con{+v, +t}:
      (Bool.not(v.temp(v)) || (nz(v.exp(v)) && Nat.is_le(v.exp(v), q))) && all_expired(t, q)

def rcode(r: R) -> Nat:
  match r:
    case RAbsent{}:
      0n
    case RPick{i}:
      (2n + i : Nat)
    case RAmb{}:
      1n

# a base state at 0n and one temporary version [e, x) from source s
def tw(+e: Nat, +x: Nat, +s: Nat) -> +List<V>:
  V{0n, 0n, 0n, False{}, 0n} <> V{1n, e, x, True{}, s} <> Nil{}
