# ============================================================================
# Migration lineage waves (EXPERIMENTAL — NO PRODUCTION AUTHORITY).
# Transcribes src/lawvm/core/timeline_lineage.py::lineage_segments as used by
# core/timeline.py::current_address_from_migration_events (AGENTS §1.6):
#
#   * every effective date is one wave, ordered by date; events after the
#     query date are ignored;
#   * a wave is matched against the address held BEFORE the wave: a same-date
#     chain A -> B, B -> C leaves the occupant of A at B (no sequential
#     application inside a wave);
#   * two same-wave successors of one address that disagree are a branch
#     residual (LBranch), never an event-order choice;
#   * a later wave continues from the address reached so far.
#
# Addresses are Nat codes of exact one-step addresses (prefix rewriting of
# deeper addresses is not modeled).  Dates are Nat codes >= 1; as_of 0n means
# no query date.  The walk visits dates 1..days.
# ============================================================================

import Base

type Ev is Data:
  Ev{eff: Nat, src: Nat, dst: Nat}

type Succ is Data:
  SNone{}
  SOne{a: Nat}
  SBranch{}

type Loc is Data:
  LAt{a: Nat}
  LBranch{}

def succ.same(e: Bool, +b: Nat) -> Succ:
  match e:
    case True{}:
      SOne{b}
    case False{}:
      SBranch{}

def succ.add(+s: Succ, +a: Nat) -> Succ:
  match s:
    case SNone{}:
      SOne{a}
    case SOne{+b}:
      succ.same(Nat.is_eq(a, b), b)
    case SBranch{}:
      SBranch{}

def in_window(+eff: Nat, +as_of: Nat) -> Bool:
  Nat.is_eq(as_of, 0n) || Nat.is_le(eff, as_of)

# does the event move the address cur in wave d?
def hits(+e: Ev, +cur: Nat, +d: Nat, +as_of: Nat) -> Bool:
  match e:
    case Ev{+f, +s, +t}:
      ((Nat.is_eq(f, d) && in_window(f, as_of)) && Nat.is_eq(s, cur)) && Bool.not(Nat.is_eq(t, cur))

def wave.step(h: Bool, +acc: Succ, +e: Ev) -> Succ:
  match h:
    case True{}:
      match e:
        case Ev{+f, +s, +t}:
          succ.add(acc, t)
    case False{}:
      acc

def wave.go(es: +List<Ev>, +cur: Nat, +d: Nat, +as_of: Nat, +acc: Succ) -> Succ:
  match es:
    case Nil{}:
      acc
    case Con{+e, +t}:
      wave.go(t, cur, d, as_of, wave.step(hits(e, cur, d, as_of), acc, e))

# successors of cur in the wave of date d
def wave(+es: +List<Ev>, +cur: Nat, +d: Nat, +as_of: Nat) -> Succ:
  wave.go(es, cur, d, as_of, SNone{})

# the location after one wave: no successor keeps the address, one
# successor moves it, a branch is a residual that later waves keep
def toloc(+s: Succ, +cur: Nat) -> Loc:
  match s:
    case SNone{}:
      LAt{cur}
    case SOne{+a}:
      LAt{a}
    case SBranch{}:
      LBranch{}

def adv(+l: Loc, +es: +List<Ev>, +d: Nat, +as_of: Nat) -> Loc:
  match l:
    case LAt{+cur}:
      toloc(wave(es, cur, d, as_of), cur)
    case LBranch{}:
      LBranch{}

# visit n more dates starting at d
def walk(+n: Nat, +d: Nat, +l: Loc, +es: +List<Ev>, +as_of: Nat) -> Loc:
  match n:
    case 0n:
      l
    case 1n+k:
      walk(k, (1n + d : Nat), adv(l, es, d, as_of), es, as_of)

# the address the occupant of `start` holds after waves 1..days
def lineage(+start: Nat, +es: +List<Ev>, +as_of: Nat, +days: Nat) -> Loc:
  walk(days, 1n, LAt{start}, es, as_of)

def lcode(+l: Loc) -> Nat:
  match l:
    case LAt{+a}:
      (1n + a : Nat)
    case LBranch{}:
      0n
